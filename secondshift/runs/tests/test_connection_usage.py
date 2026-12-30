from datetime import timedelta
from decimal import Decimal

import pytest
from django.test import Client

from secondshift.connections.models import Connection
from secondshift.gateway.models import ModelUsage
from secondshift.jobs.models import CapabilityRequest, JobGrant
from secondshift.runs.dao import save_connection_call
from secondshift.runs.models import ConnectionCall, Run, RunEvent
from secondshift.runs.reporting.connection_usage import connection_usage
from secondshift.runs.tests.test_health import NOW, add_run, add_usage
from secondshift.runs.tests.test_run_queries import make_job, make_workspace
from secondshift.workspaces.dao import workspace_owner


def make_connection(workspace: object, key: str, kind: str) -> Connection:
    return Connection.objects.create(
        workspace=workspace,
        provider=Connection.Provider.WEBHOOK,
        kind=kind,
        binding_key=key,
        display_name=key,
        auth_strategy=Connection.AuthStrategy.NONE,
    )


def grant(job: object, connection: Connection, status: str) -> None:
    capability = CapabilityRequest.objects.create(
        job=job, binding=connection.binding_key, kind="notification"
    )
    JobGrant.objects.create(
        capability_request=capability, connection=connection, status=status
    )


@pytest.mark.django_db
def test_usage_counts_approved_jobs_and_this_weeks_model_spend() -> None:
    workspace = make_workspace("team")
    alerts = make_connection(workspace, "alerts", Connection.Kind.NOTIFICATION)
    model = make_connection(workspace, "model", Connection.Kind.MODEL)
    unused = make_connection(workspace, "unused", Connection.Kind.NOTIFICATION)
    first, second = (
        make_job(workspace, "acme/api", "a"),
        make_job(workspace, "acme/api", "b"),
    )
    grant(first, alerts, JobGrant.Status.APPROVED)
    grant(second, alerts, JobGrant.Status.PENDING)
    run = add_run(first, Run.Status.SUCCEEDED, 60)
    old = add_run(first, Run.Status.SUCCEEDED, 60 * 24 * 10)
    add_usage(run, "0.0200", days_ago=0.1)
    add_usage(run, None, days_ago=0.1)
    add_usage(old, "5.0000", days_ago=10)
    ModelUsage.objects.update(connection=model)

    usage = connection_usage(workspace, now=NOW)

    assert usage[alerts.pk].jobs == 1 and usage[alerts.pk].last_used_at is None
    assert (
        usage[model.pk].runs_7d,
        usage[model.pk].spend_7d_usd,
        usage[model.pk].spend_partial,
    ) == (1, Decimal("0.0200"), True)
    assert usage[model.pk].last_used_at is not None
    assert unused.pk not in usage


@pytest.mark.django_db
def test_connections_api_includes_usage(client: Client) -> None:
    workspace = make_workspace("team")
    alerts = make_connection(workspace, "alerts", Connection.Kind.NOTIFICATION)
    grant(make_job(workspace, "acme/api", "a"), alerts, JobGrant.Status.APPROVED)
    client.force_login(workspace_owner(workspace))

    [body] = client.get("/api/connections").json()

    assert body["usage"] == {
        "jobs": 1,
        "runs_7d": 0,
        "spend_7d_usd": 0,
        "spend_partial": False,
        "last_used_at": None,
        "last_success": None,
        "last_failure": None,
        "tool_calls_30d": None,
    }


@pytest.mark.django_db
def test_usage_names_the_latest_working_and_failed_run() -> None:
    workspace = make_workspace("team")
    alerts = make_connection(workspace, "alerts", Connection.Kind.NOTIFICATION)
    job = make_job(workspace, "acme/api", "a")
    first = add_run(job, Run.Status.SUCCEEDED, 60)
    second = add_run(job, Run.Status.FAILED, 30)
    save_connection_call(first.pk, alerts.pk, True, "", NOW - timedelta(hours=2))
    save_connection_call(first.pk, alerts.pk, False, "Old", NOW - timedelta(hours=1))
    save_connection_call(second.pk, alerts.pk, False, "HTTP 404", NOW)

    usage = connection_usage(workspace, now=NOW)[alerts.pk]

    assert usage.last_success and usage.last_success.run_id == first.pk
    assert usage.last_failure and usage.last_failure.run_id == second.pk
    assert usage.last_failure.message == "HTTP 404"
    assert usage.last_failure.run_name == job.name
    # One row per outcome, however many calls there were.
    assert ConnectionCall.objects.count() == 2


def add_call(
    run: Run,
    connection: Connection,
    tool: str,
    ok: bool = True,
    days_ago: float = 1,
    **details: object,
) -> None:
    event = RunEvent.objects.create(
        run=run,
        message=f"Tool: {tool}",
        metadata={"tool": tool, "connection_id": connection.pk, "ok": ok, **details},
    )
    RunEvent.objects.filter(pk=event.pk).update(
        created_at=NOW - timedelta(days=days_ago)
    )


@pytest.mark.django_db
def test_tool_calls_name_the_tools_that_failed_most() -> None:
    workspace = make_workspace("team")
    logs = make_connection(workspace, "logs", Connection.Kind.MCP)
    quiet = make_connection(workspace, "quiet", Connection.Kind.MCP)
    job = make_job(workspace, "acme/api", "a")
    first = add_run(job, Run.Status.SUCCEEDED, 60)
    second = add_run(job, Run.Status.SUCCEEDED, 30)
    add_call(first, logs, "mcp.logs.query")
    add_call(first, logs, "mcp.logs.query", ok=False, reason="Old")
    add_call(
        second,
        logs,
        "mcp.logs.query",
        ok=False,
        reason="The server could not complete this tool call.",
        remote_reason="parse error at line 1",
    )
    add_call(first, logs, "mcp.logs.list", ok=False, reason="Timed out")
    add_call(
        first, logs, "mcp.logs.delete", ok=False, not_sent=True, reason="Not allowed"
    )
    add_call(first, logs, "mcp.logs.labels")
    add_call(first, logs, "mcp.logs.labels", ok=False, days_ago=31, reason="Too old")
    add_call(first, quiet, "mcp.quiet.search")
    RunEvent.objects.create(run=first, message="x", metadata={"connection_id": 1})

    usage = connection_usage(workspace, now=NOW)

    calls = usage[logs.pk].tool_calls_30d
    assert calls and (calls.calls, calls.failed) == (5, 3)
    assert [
        (tool.name, tool.calls, tool.failed, tool.not_sent)
        for tool in calls.failing_tools
    ] == [("query", 3, 2, 0), ("list", 1, 1, 0), ("delete", 0, 0, 1)]
    latest = calls.failing_tools[0].last_failure
    # The service's own words, when they were kept.
    assert latest.message == "parse error at line 1"
    assert (latest.run_id, latest.run_name) == (second.pk, job.name)
    assert calls.failing_tools[1].last_failure.message == "Timed out"
    working = usage[quiet.pk].tool_calls_30d
    assert working and (working.calls, working.failing_tools) == (1, [])


@pytest.mark.django_db
def test_tool_calls_stay_in_their_workspace() -> None:
    mine, other = make_workspace("mine"), make_workspace("other")
    logs = make_connection(other, "logs", Connection.Kind.MCP)
    run = add_run(make_job(other, "acme/api", "a"), Run.Status.SUCCEEDED, 60)
    add_call(run, logs, "mcp.logs.query", ok=False, reason="No")

    assert connection_usage(mine, now=NOW) == {}
    assert logs.pk in connection_usage(other, now=NOW)


@pytest.mark.django_db
def test_connections_api_lists_failing_tools(client: Client) -> None:
    workspace = make_workspace("team")
    logs = make_connection(workspace, "logs", Connection.Kind.MCP)
    run = add_run(make_job(workspace, "acme/api", "a"), Run.Status.SUCCEEDED, 60)
    RunEvent.objects.create(
        run=run,
        message="x",
        metadata={
            "tool": "mcp.logs.query",
            "connection_id": logs.pk,
            "ok": False,
            "reason": "Timed out",
        },
    )
    client.force_login(workspace_owner(workspace))

    [body] = client.get("/api/connections").json()

    calls = body["usage"]["tool_calls_30d"]
    assert (calls["calls"], calls["failed"]) == (1, 1)
    [tool] = calls["failing_tools"]
    assert tool["name"] == "query"
    assert tool["last_failure"]["message"] == "Timed out"
    assert tool["last_failure"]["run_id"] == run.pk
