"""How often each connection's tools fail in runs, counted from the runs' events."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from secondshift.runs.constants import EVENT_REASON, EVENT_REMOTE_REASON
from secondshift.runs.dao import events_by_id, tool_call_counts
from secondshift.runs.models import RunEvent

# How many tools a connection names. The ones that fail most come first.
FAILING_TOOLS = 5


@dataclass(frozen=True)
class RunCall:
    """A run's call through a connection."""

    at: datetime
    message: str
    # Empty once the run is deleted.
    run_id: int | None
    run_name: str


@dataclass(frozen=True)
class FailingTool:
    name: str
    # Calls that reached for the service, and those of them that failed.
    calls: int
    failed: int
    # Calls stopped before that, by an owner's rule or the tool's schema.
    not_sent: int
    last_failure: RunCall


@dataclass(frozen=True)
class ToolCalls:
    calls: int
    failed: int
    failing_tools: list[FailingTool]


def provider_tool(name: str) -> str:
    """The service's own name for a tool, such as search for mcp.errors.search."""
    return name.split(".", 2)[-1]


def failed_call(event: RunEvent) -> RunCall:
    """The service's own words when they were kept, as the run's timeline shows."""
    details = event.metadata
    return RunCall(
        at=event.created_at,
        message=details.get(EVENT_REMOTE_REASON) or details.get(EVENT_REASON, ""),
        run_id=event.run_id,
        run_name=event.run.display_name,
    )


def connection_tool_calls(workspace_id: int, since: datetime) -> dict[int, ToolCalls]:
    """The workspace's tool calls since then, by connection ID."""
    tools = defaultdict(list)
    for row in tool_call_counts(workspace_id, since):
        tools[row["connection"]].append(row)
    failing = {
        connection_id: sorted(
            (row for row in rows if row["last_failure"]),
            key=lambda row: (-row["failed"], -row["not_sent"], row["tool"]),
        )[:FAILING_TOOLS]
        for connection_id, rows in tools.items()
    }
    events = events_by_id(
        row["last_failure"] for rows in failing.values() for row in rows
    )
    return {
        connection_id: ToolCalls(
            calls=sum(row["calls"] for row in rows),
            failed=sum(row["failed"] for row in rows),
            failing_tools=[
                FailingTool(
                    name=provider_tool(row["tool"]),
                    calls=row["calls"],
                    failed=row["failed"],
                    not_sent=row["not_sent"],
                    last_failure=failed_call(events[row["last_failure"]]),
                )
                for row in failing[connection_id]
                # A run deleted since the count takes its events with it.
                if row["last_failure"] in events
            ],
        )
        for connection_id, rows in tools.items()
    }
