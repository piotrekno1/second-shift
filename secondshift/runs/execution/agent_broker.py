"""Stateless MCP transport over the existing, run-scoped tool policy."""

import hashlib
import json
from typing import Any

from django.db import transaction
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from pydantic import ValidationError
from pydantic_ai import ModelRetry, RunContext, RunUsage, Tool, ToolFailed

from secondshift.agent.image.progress import PROGRESS_METHOD
from secondshift.connections.agents import usable_agent_connection
from secondshift.connections.dao import connected_model, find_agent_connection
from secondshift.connections.models import AgentConnection, Connection
from secondshift.runner_protocol.relay import MAX_CALL_BYTES
from secondshift.runs.artifacts import run_payload
from secondshift.runs.dao import active_lease, get_run, lock_lease
from secondshift.runs.execution.access_needs import access_tool
from secondshift.runs.execution.agent_progress import record_progress
from secondshift.runs.execution.deadlines import check_deadline, run_deadline
from secondshift.runs.execution.external_tools import external_tools
from secondshift.runs.execution.hand_back import hand_back_tool
from secondshift.runs.execution.issues import issue_limit, issue_tool, search_tool
from secondshift.runs.execution.payload import payload_tool
from secondshift.runs.execution.review import (
    comments_on_lines,
    line_review_tool,
    review_tool,
    submits_review,
)
from secondshift.runs.execution.workspace_tools import (
    MODEL_TOOL_NAMES,
    WorkspaceToolDeps,
    workspace_tools,
)
from secondshift.runs.models import AgentLease, Run

# Streamable HTTP MCP versions the broker speaks, newest first.
PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26")


class AgentAccessError(ValueError):
    pass


class MethodNotFound(ValueError):
    """Clients probe newer methods first and fall back when they are missing."""


def run_connection(run: Run) -> AgentConnection:
    plan = run.plan.execution
    connection = find_agent_connection(
        plan.connection_id,
        run.workspace_id,
        plan.owner_id,
        plan.credential_key,
        plan.backend,
    )
    if connection is None or not usable_agent_connection(connection, run.workspace_id):
        raise AgentAccessError(
            "The agent login is no longer available. Reconnect and start a new run."
        )
    return connection


def run_model_key(run: Run) -> Connection:
    """The model provider whose API key Claude Code or Codex runs on."""
    plan = run.plan.model
    connection = connected_model(run.workspace_id, plan.connection_id) if plan else None
    if connection is None:
        raise AgentAccessError(
            "The run's model provider is no longer connected. Reconnect it and "
            "start a new run."
        )
    return connection


def lease_run(lease: AgentLease) -> Run:
    run = get_run(lease.run_id, "job")
    if not lease.active or run.status != Run.Status.RUNNING:
        raise AgentAccessError("This agent run is no longer active.")
    check_deadline(run_deadline(run))
    if run.plan.execution.uses_login:
        run_connection(run)
    else:
        run_model_key(run)
    return run


def broker_tools(run: Run) -> dict[str, Tool[WorkspaceToolDeps]]:
    allowed = set(run.plan.agent.tools)
    local = {MODEL_TOOL_NAMES[name] for name in allowed if name in MODEL_TOOL_NAMES}
    tools = [tool for tool in workspace_tools() if tool.name in local]
    if run_payload(run):
        tools.append(payload_tool())
    if issue_limit(run.plan):
        tools.extend((issue_tool(), search_tool()))
    if run.plan.approved_issues:
        tools.append(hand_back_tool())
    if submits_review(run):
        tools.append(line_review_tool() if comments_on_lines(run) else review_tool())
    tools.append(access_tool())
    return {tool.name: tool for tool in (*tools, *external_tools(run))}


def invalid_arguments(error: ValidationError) -> str:
    problems = [
        f"{'.'.join(str(part) for part in item['loc']) or 'arguments'}: {item['msg']}"
        for item in error.errors(include_input=False)[:10]
    ]
    return "Invalid tool arguments. " + "; ".join(problems)


def tool_result(
    lease: AgentLease, name: str, arguments: dict[str, Any]
) -> dict[str, Any]:
    with transaction.atomic():
        lease = lock_lease(lease.pk)
        run = lease_run(lease)
        if lease.tool_calls >= run.plan.agent.limits.max_tool_calls:
            raise AgentAccessError("This run has used its tool call budget.")
        # Resolve and validate before counting the call.
        tool = broker_tools(run).get(name)
        if tool is None:
            raise AgentAccessError("This tool is not approved for the run.")
        try:
            validated = tool.function_schema.validator.validate_python(arguments)
        except ValidationError as error:
            # The model can fix its arguments. The values are left out, so a
            # long argument is not sent back.
            return {
                "content": [{"type": "text", "text": invalid_arguments(error)}],
                "isError": True,
            }
        lease.tool_calls += 1
        lease.save(update_fields=["tool_calls"])
    # The broker numbers calls itself. Clients restart their request IDs when
    # they reconnect, so those IDs cannot tell two calls apart.
    call_id = f"agent-{lease.pk}-{lease.tool_calls}"
    deps = WorkspaceToolDeps(
        run_id=run.pk,
        session_id=lease.session_id,
        max_output_chars=run.plan.agent.limits.max_tool_result_chars,
        deadline=run_deadline(run),
        allowed_tools=run.plan.agent.tools,
        payload=run_payload(run),
        issue_limit=issue_limit(run.plan),
        hand_back=run.plan.approved_issues is not None,
        review=submits_review(run),
        line_comments=comments_on_lines(run),
    )
    context = RunContext(deps=deps, model=None, usage=RunUsage(), tool_call_id=call_id)
    try:
        value = tool.function(context, **validated)
        return {
            "content": [{"type": "text", "text": json.dumps(value)}],
            "isError": False,
        }
    except (ModelRetry, ToolFailed) as error:
        # SecondShift wrote these for the agent, for example which argument to fix.
        return {"content": [{"type": "text", "text": error.message}], "isError": True}
    except Exception:
        # Provider exceptions can include request contents. Return no raw errors.
        return {
            "content": [
                {"type": "text", "text": "The approved tool could not complete."}
            ],
            "isError": True,
        }


def mcp_request(lease: AgentLease, message: dict[str, Any]) -> dict[str, Any] | None:
    run = lease_run(lease)
    method = message.get("method")
    if "id" not in message:
        return None
    if method == "initialize":
        requested = (message.get("params") or {}).get("protocolVersion")
        return {
            "protocolVersion": requested
            if requested in PROTOCOL_VERSIONS
            else PROTOCOL_VERSIONS[0],
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "secondshift-run", "version": "1.0"},
        }
    if method == "ping":
        return {}
    if method == PROGRESS_METHOD:
        # The wrapper's counts, not the model's. They change no tool budget.
        record_progress(run, message.get("params"))
        return {}
    if method == "tools/list":
        return {
            "tools": [
                {
                    "name": tool.name,
                    "description": tool.description or tool.name,
                    "inputSchema": tool.function_schema.json_schema,
                }
                for tool in broker_tools(run).values()
            ]
        }
    if method == "tools/call":
        params = message.get("params", {})
        arguments = params.get("arguments", {})
        if not isinstance(arguments, dict):
            raise AgentAccessError("Invalid tool arguments.")
        return tool_result(lease, str(params.get("name", "")), arguments)
    raise MethodNotFound(str(method))


def broker_answer(lease: AgentLease, body: bytes) -> tuple[int, dict[str, Any] | None]:
    """The HTTP status and JSON body that answer one MCP message, for the
    gateway's endpoint and for calls relayed through a runner alike.
    """
    if len(body) > MAX_CALL_BYTES:
        return 413, None
    message: dict[str, Any] = {}
    try:
        message = json.loads(body)
        if not isinstance(message, dict):
            return 400, None
        result = mcp_request(lease, message)
        if "id" not in message:
            return 202, None
        return 200, {"jsonrpc": "2.0", "id": message["id"], "result": result}
    except MethodNotFound:
        return 200, {
            "jsonrpc": "2.0",
            "id": message.get("id"),
            "error": {"code": -32601, "message": "Method not found."},
        }
    except Exception:
        return 200, {
            "jsonrpc": "2.0",
            "id": message.get("id"),
            "error": {
                "code": -32000,
                "message": "Agent access denied or tool request invalid.",
            },
        }


@csrf_exempt
def agent_mcp(request: HttpRequest) -> HttpResponse:
    if request.method != "POST":
        return HttpResponse(status=405)
    token = request.headers.get("Authorization", "").removeprefix("Bearer ")
    lease = active_lease(hashlib.sha256(token.encode()).hexdigest()) if token else None
    if lease is None:
        return HttpResponse(status=401)
    if len(request.body) > MAX_CALL_BYTES:
        return HttpResponse(status=413)
    status, payload = broker_answer(lease, request.body)
    if payload is None:
        return HttpResponse(status=status)
    return JsonResponse(payload, status=status)
