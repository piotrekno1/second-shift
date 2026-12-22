"""How to read Codex's JSON events into a run's outcome."""

from typing import Any

from secondshift.agent.image.outcomes import MAX_REPORT_CHARS, Outcome, numbers


def read(event: dict[str, Any], outcome: Outcome) -> None:
    match event:
        case {"type": "item.completed", "item": {"type": "agent_message"} as item}:
            outcome.report = str(item.get("text", ""))[:MAX_REPORT_CHARS]
        case {"type": "turn.completed"}:
            outcome.usage = numbers(event.get("usage") or {})
            outcome.finished = bool(outcome.report.strip())
        case {"type": "error"}:
            outcome.error = str(event.get("message", ""))
        case {"type": "turn.failed"}:
            outcome.error = str((event.get("error") or {}).get("message", ""))
