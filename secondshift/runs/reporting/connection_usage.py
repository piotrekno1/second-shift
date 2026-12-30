"""How each connection is used: by which jobs, and for model providers, at what cost."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

from django.utils import timezone

from secondshift.gateway.dao import usage_by_connection
from secondshift.jobs.dao import approved_jobs_per_connection
from secondshift.runs.dao import workspace_connection_calls
from secondshift.runs.models import ConnectionCall
from secondshift.runs.reporting.tool_calls import (
    RunCall,
    ToolCalls,
    connection_tool_calls,
)
from secondshift.workspaces.models import Workspace

WINDOW = timedelta(days=7)
TOOL_CALLS_WINDOW = timedelta(days=30)
# The window an agent login's run cap counts over.


@dataclass(frozen=True)
class ConnectionUsage:
    # Jobs with approved access through this connection.
    jobs: int = 0
    runs_7d: int = 0
    spend_7d_usd: Decimal = Decimal(0)
    # Some model calls had no known price, so spend is a lower bound.
    spend_partial: bool = False
    # Last model call.
    last_used_at: datetime | None = None
    # Services: the latest run call that worked, and the latest that failed.
    last_success: RunCall | None = None
    last_failure: RunCall | None = None
    # Services: what runs called over the last 30 days. Empty when nothing.
    tool_calls_30d: ToolCalls | None = None


def run_call(call: ConnectionCall) -> RunCall:
    return RunCall(
        at=call.at,
        message=call.message,
        run_id=call.run_id,
        run_name=call.run.display_name if call.run else "",
    )


def connection_usage(
    workspace: Workspace, now: datetime | None = None
) -> dict[int, ConnectionUsage]:
    now = now or timezone.now()
    jobs = approved_jobs_per_connection(workspace.pk)
    models = usage_by_connection(workspace.pk, now - WINDOW)
    tool_calls = connection_tool_calls(workspace.pk, now - TOOL_CALLS_WINDOW)
    calls = {
        (call.connection_id, call.ok): run_call(call)
        for call in workspace_connection_calls(workspace.pk)
    }
    usage: dict[int, ConnectionUsage] = {}
    called = tool_calls.keys() | {key[0] for key in calls}
    for connection_id in jobs.keys() | models.keys() | called:
        row = models.get(connection_id, {})
        usage[connection_id] = ConnectionUsage(
            jobs=jobs.get(connection_id, 0),
            runs_7d=row.get("runs", 0),
            spend_7d_usd=row.get("spend") or Decimal(0),
            spend_partial=row.get("unpriced", 0) > 0,
            last_used_at=row.get("last"),
            last_success=calls.get((connection_id, True)),
            last_failure=calls.get((connection_id, False)),
            tool_calls_30d=tool_calls.get(connection_id),
        )
    return usage
