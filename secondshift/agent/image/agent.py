"""Start Claude Code or Codex in the agent container and report the outcome.

The runner sends one JSON line on stdin. The CLI reaches SecondShift tools only
through the run's MCP broker over HTTP. Raw CLI events and stderr can contain
credentials or tool payloads, so only the final report and numeric usage leave
the container. Each CLI has its own package with its command, its event reader
and its config files.
"""

import contextlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from typing import IO, Any

from secondshift.agent.image.claude import command as claude
from secondshift.agent.image.claude import events as claude_events
from secondshift.agent.image.codex import command as codex
from secondshift.agent.image.codex import events as codex_events
from secondshift.agent.image.outcomes import (
    AgentConfig,
    AgentOutcome,
    Outcome,
    usage_budget,
    usage_cost,
)
from secondshift.agent.image.progress import Progress, snapshot

MAX_CONFIG_BYTES = 512 * 1024
MAX_EVENT_BYTES = 1024 * 1024


# The command and extra environment for one CLI.
Start = Callable[[AgentConfig], tuple[list[str], dict[str, str]]]
# Updates the outcome from one CLI event.
Read = Callable[[dict[str, Any], Outcome], None]
BACKENDS: dict[str, tuple[str, Start, Read]] = {
    "claude_code": (claude.BINARY, claude.start, claude_events.read),
    "codex": (codex.BINARY, codex.start, codex_events.read),
}


# Words in a CLI's last error that mean its login no longer works. Codex says
# "Your access token could not be refreshed ... Please sign in again" when its
# refresh token has expired, was used elsewhere, or the account signed out.
SIGN_IN_WORDS = (
    "401",
    "unauthorized",
    "authenticat",
    "oauth",
    "could not be refreshed",
    "sign in again",
    "invalid api key",
)
# How they say the account needs credit or a higher spend cap.
CREDIT_WORDS = (
    "credit balance",
    "out of credits",
    "out of usage",
    "spend cap",
    "spend limit",
    "quota",
)
# How they say too many requests came at once. Claude Code adds "not your usage
# limit", so these are checked before the usage limit.
RATE_WORDS = ("rate limit", "too many requests", "temporarily limiting requests")
# How they say the plan's usage ran out until it resets. Claude Code names the
# limit, as in "You've hit your 5-hour limit". Only a plan's limits are listed: a
# context limit says nothing about the login's other runs.
USAGE_LIMIT = re.compile(
    r"usage limit|hit your (?:[\w.-]+ ){0,3}"
    r"(?:5-hour|session|daily|weekly|monthly|opus|sonnet|haiku|fable) limit"
)


# How Claude Code and Codex say the login cannot use the chosen model.
MODEL_WORDS = (
    "selected model",
    "model is not supported",
    "model_not_found",
    "model not found",
)


def failure_reason(error: str) -> str:
    """A reason the control plane can explain, from the CLI's last error."""
    text = error.lower()
    if any(word in text for word in CREDIT_WORDS):
        return AgentOutcome.CREDIT_EXHAUSTED
    if any(word in text for word in RATE_WORDS):
        return AgentOutcome.RATE_LIMITED
    if USAGE_LIMIT.search(text):
        return AgentOutcome.QUOTA_EXHAUSTED
    if any(word in text for word in MODEL_WORDS):
        return AgentOutcome.MODEL_UNAVAILABLE
    if any(word in text for word in SIGN_IN_WORDS):
        return AgentOutcome.RECONNECT_REQUIRED
    return AgentOutcome.AGENT_FAILED


def refused_reason(outcome: Outcome) -> str:
    """Why the CLI failed. A reset time it gave beats the error's wording,
    unless the error is about the sign-in or the model."""
    reason = failure_reason(outcome.error)
    if outcome.resets_at is not None and reason not in (
        AgentOutcome.RECONNECT_REQUIRED,
        AgentOutcome.MODEL_UNAVAILABLE,
    ):
        return AgentOutcome.QUOTA_EXHAUSTED
    return reason


def turns(config: AgentConfig, outcome: Outcome) -> int | None:
    """Model replies so far, sub-agents' included. Codex reports none."""
    return len(outcome.replies) if config["backend"] == "claude_code" else None


def result(outcome: Outcome, exit_code: int) -> dict[str, Any]:
    if outcome.reason:
        reason = outcome.reason
    elif outcome.finished and exit_code == 0:
        reason = AgentOutcome.COMPLETED
    else:
        reason = refused_reason(outcome)
    succeeded = reason == AgentOutcome.COMPLETED
    return {
        # A failed CLI's text is an error message, never the run's report.
        "report": outcome.report if succeeded else "",
        "succeeded": succeeded,
        "reason": reason,
        "resets_at": outcome.resets_at
        if reason == AgentOutcome.QUOTA_EXHAUSTED
        else None,
        "usage": outcome.usage,
        # Only counts, in the order the sub-agents started.
        "subagents": list(outcome.subagents.values()),
        "models": outcome.models,
    }


def progress_for(config: AgentConfig) -> Progress | None:
    """Progress goes to the run's broker. A login check has none."""
    if not config.get("broker_url") or not config.get("broker_token"):
        return None
    return Progress(config["broker_url"], config["broker_token"])


def version(binary: str) -> str:
    try:
        found = subprocess.run(
            [binary, "--version"], capture_output=True, text=True, timeout=15
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return found.stdout.strip()[:100] or "unknown"


def read_events(
    stream: IO[bytes],
    config: AgentConfig,
    read: Read,
    outcome: Outcome,
    progress: Progress | None,
) -> None:
    """Read the CLI's events until it ends or a limit stops it."""
    while line := stream.readline(MAX_EVENT_BYTES + 1):
        if len(line) > MAX_EVENT_BYTES:
            outcome.reason = AgentOutcome.AGENT_OUTPUT_LIMIT
            return
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            read(event, outcome)
            if progress:
                progress.update(
                    snapshot(turns(config, outcome), outcome.usage, outcome.models)
                )
        if outcome.reason:
            return
        # A finished report is already paid for, so it is kept over any limit.
        if outcome.finished:
            continue
        if usage_budget(outcome.usage) >= int(config["token_budget"]):
            outcome.reason = AgentOutcome.TOKEN_BUDGET_EXHAUSTED
            return
        spend = config.get("spend_limit")
        if spend and usage_cost(outcome.usage, spend) >= spend["max_usd"]:
            outcome.reason = AgentOutcome.SPEND_LIMIT_REACHED
            return


def run(config: AgentConfig) -> dict[str, Any]:
    binary, start, read = BACKENDS[config["backend"]]
    argv, env = start(config)
    outcome = Outcome()
    if subagents := int(config.get("subagents", 0)):
        outcome.max_replies = int(config["max_turns"])
        outcome.max_subagents = subagents
    if config["backend"] == "claude_code" and config.get("broker_url"):
        # Codex refuses to start without the broker by itself.
        outcome.broker_tools = claude.BROKER_TOOL_PREFIX
    process = subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={**os.environ, **env},
    )
    assert process.stdin is not None and process.stdout is not None
    progress = progress_for(config)
    try:
        # A CLI that exits early closes its input. Its outcome says why.
        with contextlib.suppress(BrokenPipeError):
            process.stdin.write(config["prompt"].encode())
            process.stdin.close()
        read_events(process.stdout, config, read, outcome, progress)
        if not outcome.reason:
            # A CLI that hangs after its last event is killed below and fails.
            with contextlib.suppress(subprocess.TimeoutExpired):
                process.wait(timeout=15)
    finally:
        if progress:
            progress.close()
        if process.poll() is None:
            process.kill()
        exit_code = process.wait()
    return result(outcome, exit_code) | {
        "versions": {binary: version(binary)},
        "turns": turns(config, outcome),
    }


def main() -> None:
    os.umask(0o077)
    config = json.loads(sys.stdin.buffer.readline(MAX_CONFIG_BYTES))
    print(json.dumps(run(config)))


if __name__ == "__main__":
    main()
