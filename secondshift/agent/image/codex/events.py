"""How to read Codex's JSON events into a run's outcome."""

import contextlib
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from secondshift.agent.image import outcomes
from secondshift.agent.image.outcomes import MAX_REPORT_CHARS, Outcome, numbers

# How Codex ends a usage limit error: "Try again at 3:36 PM." for a reset today,
# "or try again at Mar 20th, 2027 3:36 PM." for a later one.
RESET = re.compile(
    r"try again at (?:([A-Z][a-z]{2} \d{1,2})(?:st|nd|rd|th), (\d{4}) )?"
    r"(\d{1,2}:\d{2} [AP]M)",
    re.IGNORECASE,
)


def reset_time(message: str) -> int | None:
    """When usage resets, in Unix seconds. Codex writes it in the container's
    local time, which this process shares."""
    if not (found := RESET.search(message)):
        return None
    day, year, clock = found.groups()
    date = f"{day} {year}" if day else f"{datetime.now().astimezone():%b %d %Y}"
    try:
        reset = datetime.strptime(f"{date} {clock}", "%b %d %Y %I:%M %p").astimezone()
    except ValueError:
        return None
    return int(reset.timestamp())


def read_error(message: str, outcome: Outcome) -> None:
    outcome.error = message
    # A short rate limit can say when to try again too, but nothing resets then.
    limited = "usage limit" in message.lower()
    outcome.resets_at = reset_time(message) if limited else None


def model_file() -> Path:
    """Where model_hook.py notes the model Codex runs on."""
    return outcomes.TMP / "codex-model"


def read_model(outcome: Outcome) -> None:
    """The hook runs just before the first turn, so its file appears between
    events. Without it the run goes on and names no model."""
    if not outcome.models:
        with contextlib.suppress(OSError, UnicodeDecodeError):
            outcome.add_model(model_file().read_text())


def read(event: dict[str, Any], outcome: Outcome) -> None:
    read_model(outcome)
    match event:
        case {"type": "item.completed", "item": {"type": "agent_message"} as item}:
            outcome.report = str(item.get("text", ""))[:MAX_REPORT_CHARS]
        case {"type": "turn.completed"}:
            outcome.usage = numbers(event.get("usage") or {})
            outcome.finished = bool(outcome.report.strip())
        case {"type": "error"}:
            read_error(str(event.get("message", "")), outcome)
        case {"type": "turn.failed"}:
            read_error(str((event.get("error") or {}).get("message", "")), outcome)
