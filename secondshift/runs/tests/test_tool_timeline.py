"""Each workspace tool call is one timeline line: what it did, never its output."""

from datetime import UTC, datetime
from typing import Any

import pytest
from django.contrib.auth.models import User
from pydantic_ai import RunContext, RunUsage
from pydantic_ai.models.test import TestModel

from secondshift.runner_protocol.sessions import CommandResult
from secondshift.runs.constants import EVENT_PHASE, RunPhase
from secondshift.runs.dao import add_event
from secondshift.runs.execution.workspace_tools import (
    WorkspaceToolDeps,
    edit_file,
    list_files,
    read_file,
    record_command,
    run_command,
    run_shell,
    search_text,
    shell_missing_program,
    write_file,
)
from secondshift.runs.models import Run, RunEvent
from secondshift.runs.serialization import serialize_run_detail

LATER = datetime(2100, 1, 1, tzinfo=UTC)


@pytest.fixture
def labels(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    sent: list[str] = []

    def execute(*args: Any) -> CommandResult:
        sent.append(args[6])
        return CommandResult(call_id=args[2], exit_code=0, output="")

    monkeypatch.setattr(
        "secondshift.runs.execution.workspace_tools.execute_runner_command_step",
        execute,
    )
    return sent


def test_each_tool_names_what_it_did_without_contents_or_arguments(
    labels: list[str],
) -> None:
    deps = WorkspaceToolDeps(
        run_id=1, session_id="run-1", max_output_chars=1_000, deadline=LATER
    )
    ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage(), tool_call_id="c1")

    list_files(ctx, "src")
    read_file(ctx, "src/app.py")
    read_file(ctx, "src/app.py", 10, 20)
    search_text(ctx, "API_KEY=", "src")
    run_command(ctx, ["/usr/bin/python3", "-c", "print('s3cret')"])
    run_shell(ctx, "curl -H 'Authorization: s3cret' example.com")
    write_file(ctx, "notes.md", "s3cret notes")
    write_file(ctx, "notes.md", "more", append=True)
    edit_file(ctx, "src/app.py", "old", "s3cret")
    read_file(ctx, "a/" * 200 + "deep.py")

    assert labels[:9] == [
        "Listed files in src",
        "Read src/app.py",
        "Read src/app.py, lines 10 to 20",
        "Searched src",
        "Ran python3",
        "Ran a shell command",
        "Wrote notes.md",
        "Appended to notes.md",
        "Edited src/app.py",
    ]
    assert len(labels[9]) == len("Read ") + 160
    assert labels[9].endswith("deep.py")
    assert not any("s3cret" in label or "API_KEY" in label for label in labels)


@pytest.mark.django_db
def test_a_retried_step_records_its_call_once(agent_run: tuple[Run, User]) -> None:
    run, _ = agent_run
    ok = CommandResult(call_id="c", exit_code=0, output="file contents")
    record_command(run.pk, "call-1", "Read README.md", ok)
    record_command(run.pk, "call-1", "Read README.md", ok)
    record_command(
        run.pk,
        "call-2",
        "Ran pytest",
        CommandResult(call_id="c", exit_code=1, output=""),
    )
    record_command(
        run.pk,
        "call-3",
        "Ran a shell command",
        CommandResult(call_id="c", exit_code=124, output="", timed_out=True),
    )

    events = list(RunEvent.objects.filter(run=run).order_by("pk"))
    assert [(event.message, event.level) for event in events] == [
        ("Read README.md", "info"),
        ("Ran pytest · exit 1", "info"),
        ("Ran a shell command · timed out", "warning"),
    ]
    assert "file contents" not in str([event.metadata for event in events])


@pytest.mark.django_db
def test_a_program_the_image_lacks_is_a_warning_the_run_page_lists(
    agent_run: tuple[Run, User],
) -> None:
    run, _ = agent_run
    missing = CommandResult(call_id="c", exit_code=127, output="rg: not found")
    record_command(run.pk, "call-1", "Ran rg", missing, ["rg", "-n", "TODO"])
    record_command(run.pk, "call-2", "Ran git", missing, ["/usr/bin/git", "log"])
    record_command(run.pk, "call-3", "Ran rg", missing, ["rg", "x"])
    record_command(
        run.pk, "call-4", "Ran a shell command", missing, ["bash", "-c", "jq . a"]
    )
    record_command(
        run.pk,
        "call-5",
        "Ran tool.sh",
        CommandResult(call_id="c", exit_code=126, output=""),
        ["./tool.sh"],
    )

    events = list(RunEvent.objects.filter(run=run).order_by("pk"))
    assert [(event.message, event.level) for event in events] == [
        ("Ran rg · not in the sandbox image", "warning"),
        ("Ran git · not in the sandbox image", "warning"),
        ("Ran rg · not in the sandbox image", "warning"),
        (
            "Ran a shell command · a program it ran is not in the sandbox image",
            "warning",
        ),
        ("Ran tool.sh · could not start in the sandbox image", "warning"),
    ]
    detail = serialize_run_detail(run)
    assert detail.missing_commands == ["rg", "git"]
    assert detail.shell_command_missing is True
    assert detail.environment == "default"
    assert "not found" not in str([event.metadata for event in events])


@pytest.mark.parametrize(
    ("output", "program"),
    [
        ("bash: line 1: jq: command not found\n", "jq"),
        ("/bin/bash: jq: command not found", "jq"),
        ("x\nsh: 1: bc: not found\n", "bc"),
        ("sh: psql: not found", "psql"),
        ("/bin/sh: 3: /opt/tools/bin/duckdb: not found", "duckdb"),
        ("zsh:1: command not found: rg", "rg"),
        ("cat: missing.txt: No such file or directory", ""),
        ("", ""),
    ],
)
def test_a_shell_names_the_program_it_could_not_find(output: str, program: str) -> None:
    assert shell_missing_program(output) == program


@pytest.mark.django_db
def test_the_run_page_lists_a_program_a_shell_could_not_find(
    agent_run: tuple[Run, User],
) -> None:
    run, _ = agent_run
    record_command(
        run.pk,
        "call-1",
        "Ran a shell command",
        CommandResult(
            call_id="c",
            exit_code=127,
            output="secret line\nbash: line 1: jq: command not found",
        ),
        ["bash", "-c", "cat secrets | jq ."],
    )

    detail = serialize_run_detail(run)
    assert detail.missing_commands == ["jq"]
    assert detail.shell_command_missing is False
    assert "secret" not in str(RunEvent.objects.get(run=run).metadata)


@pytest.mark.django_db
def test_a_command_keeps_how_long_it_took(agent_run: tuple[Run, User]) -> None:
    run, _ = agent_run
    ok = CommandResult(call_id="call-1", exit_code=0, output="s3cret")
    record_command(run.pk, "call-1", "Read README.md", ok, ["cat", "README.md"], 840)

    event = serialize_run_detail(run).events[-1]
    assert event.duration_ms == 840
    assert event.command
    assert "s3cret" not in str(RunEvent.objects.get(run=run).metadata)


@pytest.mark.django_db
def test_events_fall_into_setup_agent_work_and_delivery(
    agent_run: tuple[Run, User],
) -> None:
    run, _ = agent_run
    for message, metadata in [
        ("Run started.", {}),
        ("Sandbox started without network access.", {}),
        ("Running the skill.", {EVENT_PHASE: RunPhase.AGENT}),
        ("Read README.md", {}),
        ("Run succeeded.", {EVENT_PHASE: RunPhase.DELIVERY}),
        ("Notification delivered.", {}),
    ]:
        add_event(run.pk, message, metadata=metadata)

    phases = [event.phase for event in serialize_run_detail(run).events]
    assert phases[-6:] == [
        RunPhase.SETUP,
        RunPhase.SETUP,
        RunPhase.AGENT,
        RunPhase.AGENT,
        RunPhase.DELIVERY,
        RunPhase.DELIVERY,
    ]


@pytest.mark.django_db
def test_a_run_from_before_phases_has_none(agent_run: tuple[Run, User]) -> None:
    run, _ = agent_run
    add_event(run.pk, "Run started.")
    add_event(run.pk, "Run succeeded.")

    assert {event.phase for event in serialize_run_detail(run).events} == {None}
