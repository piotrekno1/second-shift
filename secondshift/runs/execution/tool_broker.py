"""Orchestrator-side calls to external tools. Only redacted inputs cross durable steps."""

import hashlib
import json
import time
from dataclasses import dataclass, replace
from typing import Any

from django.conf import settings
from jsonschema import ValidationError, validate

from secondshift.connections.errors import (
    ExternalRequestError,
    ExternalToolError,
    ToolArgumentError,
)
from secondshift.connections.external import Authorization, external_kind
from secondshift.connections.mcp.base import CustomMCPToolError
from secondshift.connections.models import Connection
from secondshift.jobs.argument_rules import ToolRuleViolation, apply_rules
from secondshift.jobs.tool_policy import AuthorizedTool, resolve_tool
from secondshift.outbound.failures import FailureKind, status_kind
from secondshift.repositories.github.scope import repository_ref
from secondshift.runs.constants import (
    EVENT_CONNECTION,
    EVENT_DURATION,
    EVENT_FAILURE_KIND,
    EVENT_NOT_SENT,
    EVENT_REASON,
    EVENT_REMOTE_REASON,
    EVENT_RESULT_BYTES,
    EVENT_TOOL,
)
from secondshift.runs.dao import add_event, get_run
from secondshift.runs.execution.connection_calls import (
    record_failure,
    record_request_error,
    record_success,
)
from secondshift.runs.execution.consent import approved_connection
from secondshift.runs.execution.mcp_sessions import RunMCPSessions
from secondshift.runs.execution.step_details import remote_reason
from secondshift.runs.execution.timing import elapsed_ms
from secondshift.runs.models import Run
from secondshift.runs.orchestration import durable


@dataclass(frozen=True)
class ExternalToolFailure:
    message: str
    remote_reason: str


def frozen_rules(run: Run, tool: AuthorizedTool) -> dict[str, Any]:
    """The owner's rules for this tool, as copied into the run's plan."""
    capability = run.plan.capability(tool.kind, str(tool.binding))
    return capability.tool_rules.get(str(tool.provider_tool), {})


def broker_connection(run: Run, name: str) -> Authorization:
    """Check the grant and the connection against the run's frozen plan."""
    tool = resolve_tool(run.plan, name)
    adapter = external_kind(tool.kind)
    capability = run.plan.capability(tool.kind, str(tool.binding))
    connection = approved_connection(run, capability, str(tool.provider_tool))
    if connection is None:
        raise ExternalToolError("Access to this tool is no longer approved.")
    try:
        return adapter.authorize(
            connection,
            capability.external or {},
            repository_ref(run.repository),
            str(tool.provider_tool),
        )
    except ExternalRequestError as error:
        # The sign-in could not be renewed.
        record_request_error(run.pk, connection.pk, error)
        raise


def schema_problem(error: ValidationError) -> str:
    """Where the arguments break the schema. Never repeats a value the model sent."""
    prefix = "The tool arguments do not match its schema"
    if error.validator in {"required", "additionalProperties"}:
        # These messages name properties only.
        return f"{prefix}: {error.message}."
    return f"{prefix}: {error.json_path} fails the {error.validator!s} rule."


@durable.step(name="secondshift.call_external_tool")
def call_external_tool_step(
    run_id: int, name: str, arguments: dict[str, Any], call_id: str
) -> dict[str, Any] | ExternalToolFailure:
    run = get_run(run_id, "job__repository", "task__repository")
    tool = resolve_tool(run.plan, name)
    authorization = broker_connection(run, name)
    # Every call of the run, sub-agents' too, joins one session per connection.
    authorization = replace(
        authorization,
        sessions=RunMCPSessions(run.pk, authorization.connection.pk, str(tool.binding)),
    )
    refused = {
        EVENT_TOOL: name,
        EVENT_CONNECTION: authorization.connection.pk,
        EVENT_NOT_SENT: True,
        "ok": False,
    }
    # Owner rules first. The provider's own scope rules run last, inside call,
    # so a restriction can never loosen them.
    try:
        arguments = apply_rules(name, frozen_rules(run, tool), arguments)
    except ToolRuleViolation as error:
        # The message names the property and the rule, never the value sent.
        add_event(
            run.pk,
            f"Tool blocked by a restriction: {name}",
            level="warning",
            metadata={**refused, EVENT_REASON: str(error)},
        )
        raise
    try:
        validate(arguments, authorization.definition["inputSchema"])
    except ValidationError as error:
        add_event(
            run.pk,
            f"Tool arguments refused: {name}",
            level="warning",
            metadata={**refused, EVENT_REASON: schema_problem(error)},
        )
        raise ToolArgumentError(schema_problem(error)) from None
    evidence = {
        EVENT_TOOL: name,
        EVENT_CONNECTION: authorization.connection.pk,
        "call_id": hashlib.sha256(call_id.encode()).hexdigest(),
    }
    started = time.monotonic()
    try:
        result = external_kind(tool.kind).call(
            authorization, str(tool.provider_tool), arguments
        )
    except ExternalToolError as error:
        # ExternalToolError messages are written to be shown. A service's own
        # error text is kept only redacted and capped, and only while the
        # server records step details.
        failure: dict[str, Any] = {EVENT_REASON: str(error)}
        if isinstance(error, ExternalRequestError):
            failure |= failure_details(error.kind, error.remote_reason)
            record_request_error(run.pk, authorization.connection.pk, error)
        add_event(
            run.pk,
            f"Tool failed: {name}",
            level="warning",
            metadata={
                **evidence,
                "ok": False,
                **failure,
                EVENT_DURATION: elapsed_ms(started),
            },
        )
        if isinstance(error, CustomMCPToolError):
            # Store the reason as a step result so DBOS treats it as tool data.
            return ExternalToolFailure(str(error), error.reason)
        raise
    # Never record arguments, credentials, or remote payloads in audit events.
    # An HTTP API's error status reaches the model as data, but the timeline
    # shows the call as failed, with the status and the start of its body.
    status = api_error_status(tool.kind, result)
    if not status:
        record_success(run.pk, authorization.connection.pk)
    elif status_kind(status) == FailureKind.REFUSED:
        record_failure(run.pk, authorization.connection.pk, http_error(status))
    add_event(
        run.pk,
        f"Tool failed: {name}" if status else f"Tool completed: {name}",
        level="warning" if status else "info",
        metadata={
            **evidence,
            "ok": not status,
            **(
                {
                    EVENT_REASON: http_error(status),
                    **failure_details(status_kind(status), api_error_body(result)),
                }
                if status
                else {}
            ),
            EVENT_RESULT_BYTES: len(json.dumps(result).encode()),
            EVENT_DURATION: elapsed_ms(started),
        },
    )
    limit = run.plan.agent.limits.max_tool_result_chars
    text = json.dumps(result)
    if len(text) > limit:
        return {"output": text[:limit], "output_truncated": True}
    return result


def http_error(status: int) -> str:
    return f"The service answered HTTP {status}."


def failure_details(kind: FailureKind, reason: str) -> dict[str, Any]:
    """The kind of failure, and the service's own text while the server
    records step details."""
    details: dict[str, Any] = {EVENT_FAILURE_KIND: kind}
    if settings.RECORD_STEP_DETAILS and reason.strip():
        details[EVENT_REMOTE_REASON] = remote_reason(reason)
    return details


def api_error_status(kind: str, result: Any) -> int:
    """An HTTP API call's error status, or 0 when it worked."""
    if kind != Connection.Kind.API or not isinstance(result, dict):
        return 0
    status = result.get("status")
    if result.get("ok") is False and isinstance(status, int):
        return status
    return 0


def api_error_body(result: dict[str, Any]) -> str:
    body = result.get("body", "")
    return body if isinstance(body, str) else json.dumps(body)
