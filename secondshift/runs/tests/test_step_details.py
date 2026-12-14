"""What the timeline keeps of a step: a command's line, a failed command's
output and a failed tool call's reason, redacted and capped. Never file
contents or tool results."""

from typing import Any

import pytest
from django.contrib.auth.models import User
from pydantic_ai import RunContext, RunUsage
from pydantic_ai.models.test import TestModel

from secondshift.connections.errors import FailureKind
from secondshift.runner_protocol.sessions import CommandResult
from secondshift.runs.constants import EVENT_FAILURE_KIND, EVENT_REMOTE_REASON
from secondshift.runs.execution import workspace_tools
from secondshift.runs.execution.step_details import (
    COMMAND_LINE_MAX_CHARS,
    OUTPUT_TAIL_LINES,
    OUTPUT_TAILS_PER_RUN,
    REDACTED,
    REMOTE_REASON_MAX_CHARS,
    command_line,
    output_tail,
    redact,
    remote_reason,
)
from secondshift.runs.execution.tool_broker import (
    api_error_body,
    api_error_status,
    failure_details,
)
from secondshift.runs.execution.workspace_tools import (
    WorkspaceToolDeps,
    edit_file,
    record_command,
    run_command,
    run_shell,
    write_file,
)
from secondshift.runs.models import Run, RunEvent
from secondshift.runs.serialization import serialize_run_detail
from secondshift.runs.tests.test_tool_timeline import LATER


@pytest.mark.parametrize(
    "secret",
    [
        "ghp_" + "a" * 36,
        "github_pat_" + "b" * 40,
        "glpat-" + "c" * 20,
        "sk-ant-" + "d" * 30,
        "sk-proj-" + "e" * 30,
        "xoxb-1234567890-abcdefghij",
        "AKIA" + "F" * 16,
        "eyJhbGciOiJIUzI1.eyJzdWIiOiIxMjM0.SflKxwRJSMeKKF2QT4",
    ],
)
def test_known_token_shapes_are_redacted(secret: str) -> None:
    assert redact(f"curl -d {secret} x") == f"curl -d {REDACTED} x"


def test_secret_values_are_redacted_and_their_names_kept() -> None:
    text = redact(
        "Authorization: Bearer abcdefgh12345678 "
        "password=hunter22 'api_key': 'k-123' "
        "https://deploy:pa55word@example.com/x"
    )
    for secret in ("abcdefgh12345678", "hunter22", "k-123", "pa55word"):
        assert secret not in text
    assert "password=" in text
    assert "https://deploy:" in text


def test_a_private_key_is_redacted_whole() -> None:
    key = "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\nabc\n-----END RSA PRIVATE KEY-----"
    assert redact(f"echo '{key}'") == f"echo '{REDACTED}'"


def test_plain_text_is_left_alone() -> None:
    line = "jq '.data[] | .tokens' /outputs/cf.json | sort -n"
    assert redact(line) == line


def test_a_shell_line_shows_its_own_text() -> None:
    assert (
        command_line(["bash", "-c", "rg -n TODO src | head"]) == "rg -n TODO src | head"
    )
    assert command_line(["python3", "-c", "print(1)"]) == "python3 -c 'print(1)'"


def test_a_long_command_line_keeps_its_start() -> None:
    line = command_line(["bash", "-c", "x" * 2000])
    assert len(line) == COMMAND_LINE_MAX_CHARS
    assert line.endswith("…")


def test_the_tail_keeps_the_last_lines_and_says_it_was_cut() -> None:
    output = "\n".join(f"line {number}" for number in range(100))
    tail = output_tail(output)
    assert tail.startswith("…\n")
    assert tail.endswith("line 99")
    assert len(tail.splitlines()) == OUTPUT_TAIL_LINES + 1


def test_the_tail_is_redacted_before_it_is_cut() -> None:
    secret = "ghp_" + "z" * 36
    tail = output_tail("x" * 1490 + " " + secret)
    assert "zzzz" not in tail


def failed_run(exit_code: int = 2, output: str = "jq: error: null") -> CommandResult:
    return CommandResult(call_id="call", exit_code=exit_code, output=output)


@pytest.mark.django_db
def test_a_failed_command_keeps_its_line_and_output(
    agent_run: tuple[Run, User],
) -> None:
    run, _ = agent_run
    record_command(
        run.pk,
        "c1",
        "Ran a shell command",
        failed_run(),
        ["bash", "-c", "jq .a f"],
        5,
        True,
    )
    event = serialize_run_detail(run).events[-1]
    assert event.command_line == "jq .a f"
    assert event.output_tail == "jq: error: null"


@pytest.mark.django_db
def test_a_command_that_worked_keeps_only_its_line(agent_run: tuple[Run, User]) -> None:
    run, _ = agent_run
    ok = CommandResult(call_id="c1", exit_code=0, output="private data")
    record_command(
        run.pk, "c1", "Ran a shell command", ok, ["bash", "-c", "cat x"], 5, True
    )
    event = serialize_run_detail(run).events[-1]
    assert event.command_line == "cat x"
    assert event.output_tail == ""
    assert "private data" not in str(RunEvent.objects.get(run=run).metadata)


@pytest.mark.django_db
def test_nothing_is_kept_when_the_server_does_not_record_commands(
    agent_run: tuple[Run, User], settings: Any
) -> None:
    settings.RECORD_STEP_DETAILS = False
    run, _ = agent_run
    record_command(
        run.pk,
        "c1",
        "Ran a shell command",
        failed_run(),
        ["bash", "-c", "jq .a f"],
        5,
        True,
    )
    event = serialize_run_detail(run).events[-1]
    assert (event.command_line, event.output_tail) == ("", "")


@pytest.mark.django_db
def test_a_run_keeps_a_bounded_number_of_outputs(agent_run: tuple[Run, User]) -> None:
    run, _ = agent_run
    for number in range(OUTPUT_TAILS_PER_RUN + 5):
        record_command(
            run.pk,
            f"c{number}",
            "Ran a shell command",
            failed_run(),
            ["bash", "-c", "false"],
            1,
            True,
        )
    events = serialize_run_detail(run).events
    assert sum(1 for event in events if event.output_tail) == OUTPUT_TAILS_PER_RUN
    assert all(event.command_line == "false" for event in events if event.command)


@pytest.fixture
def argvs(monkeypatch: pytest.MonkeyPatch) -> list[tuple[list[str], bool]]:
    sent: list[tuple[list[str], bool]] = []

    def execute(*args: Any) -> CommandResult:
        sent.append((args[3], args[7]))
        return CommandResult(call_id=args[2], exit_code=0, output="")

    monkeypatch.setattr(workspace_tools, "execute_runner_command_step", execute)
    return sent


def test_only_commands_the_agent_wrote_keep_their_line(
    argvs: list[tuple[list[str], bool]],
) -> None:
    deps = WorkspaceToolDeps(
        run_id=1, session_id="run-1", max_output_chars=1_000, deadline=LATER
    )
    ctx = RunContext(deps=deps, model=TestModel(), usage=RunUsage(), tool_call_id="c1")

    run_shell(ctx, "rg TODO")
    run_command(ctx, ["rg", "TODO"])
    write_file(ctx, "notes.md", "s3cret notes")
    edit_file(ctx, "notes.md", "s3cret", "other")

    assert [record for _, record in argvs] == [True, True, False, False]


def test_an_http_api_error_status_marks_the_call_failed() -> None:
    assert api_error_status("api", {"status": 404, "ok": False, "body": "x"}) == 404
    assert api_error_status("api", {"status": 200, "ok": True, "body": "x"}) == 0
    assert api_error_status("mcp", {"status": 404, "ok": False}) == 0
    assert api_error_body({"body": {"error": "not found"}}) == '{"error": "not found"}'


def test_a_failure_keeps_its_kind_and_the_services_reason(settings: Any) -> None:
    details = failure_details(FailureKind.TOOL_ERROR, 'Type  "Zone"\n not found')
    assert details == {
        EVENT_FAILURE_KIND: FailureKind.TOOL_ERROR,
        EVENT_REMOTE_REASON: 'Type "Zone" not found',
    }

    settings.RECORD_STEP_DETAILS = False
    assert failure_details(FailureKind.REFUSED, "bad token") == {
        EVENT_FAILURE_KIND: FailureKind.REFUSED
    }


def test_a_long_reason_keeps_its_start_and_is_redacted() -> None:
    reason = remote_reason("token=abc123 " + "x" * 1000)
    assert reason.startswith(f"token={REDACTED} x")
    assert len(reason) == REMOTE_REASON_MAX_CHARS


@pytest.mark.django_db
def test_a_non_zero_exit_that_printed_something_is_a_warning(
    agent_run: tuple[Run, User],
) -> None:
    run, _ = agent_run
    quiet = CommandResult(call_id="c1", exit_code=1, output="")
    loud = CommandResult(call_id="c2", exit_code=5, output="jq: error")
    record_command(run.pk, "c1", "Ran grep", quiet, ["grep", "x"])
    record_command(run.pk, "c2", "Ran jq", loud, ["jq", "x"])
    levels = [event.level for event in serialize_run_detail(run).events[-2:]]
    assert levels == ["info", "warning"]
