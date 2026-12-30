"""The hook that notes which model Codex runs on, and how the wrapper reads it."""

import json
import shlex
import subprocess
import tomllib
from pathlib import Path

import pytest

from secondshift.agent.image import agent, outcomes
from secondshift.agent.image.codex import command, events


@pytest.fixture
def hook(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The command Codex is configured to run, as it would run it."""
    monkeypatch.setattr(outcomes, "TMP", tmp_path)
    monkeypatch.setattr(outcomes, "AUTH", tmp_path)
    argv, _ = command.start({"max_turns": 1})
    # Without it Codex skips the hook, since nobody approved it.
    assert "--dangerously-bypass-hook-trust" in argv
    config = tomllib.loads((tmp_path / "codex" / "config.toml").read_text())
    [group] = config["hooks"]["SessionStart"]
    [handler] = group["hooks"]
    assert set(config["hooks"]) == {"SessionStart"}
    return shlex.split(handler["command"])


def run_hook(hook: list[str], text: str) -> None:
    done = subprocess.run(hook, input=text, capture_output=True, text=True, check=False)
    # Codex would add output to the model's context, and report a failure.
    assert (done.returncode, done.stdout, done.stderr) == (0, "", "")


def reported() -> list[str]:
    outcome = outcomes.Outcome()
    events.read({"type": "thread.started"}, outcome)
    events.read({"type": "turn.started"}, outcome)
    return agent.result(outcome, 0)["models"]


def test_a_codex_run_reports_the_model_codex_chose(hook: list[str]) -> None:
    assert reported() == []
    run_hook(
        hook, json.dumps({"hook_event_name": "SessionStart", "model": "gpt-6.3-astra"})
    )
    assert reported() == ["gpt-6.3-astra"]


@pytest.mark.parametrize(
    "text", ["", "not json", "[]", "{}", '{"model": null}', '{"model": "<not a name>"}']
)
def test_a_hook_without_a_usable_model_reports_none(hook: list[str], text: str) -> None:
    run_hook(hook, text)
    assert reported() == []
