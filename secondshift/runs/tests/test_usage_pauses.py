"""A login whose plan ran out of usage is paused, so its runs don't start and fail."""

from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone

from secondshift.connections import agents as agent_logins
from secondshift.connections.agents import (
    check_agent_connection,
    record_usage,
    save_agent_connection,
    set_agent_model,
)
from secondshift.connections.models import AgentConnection
from secondshift.connections.tests.fixtures import TOKEN
from secondshift.connections.usage_pauses import (
    FIRST_WAIT,
    LONGEST_WAIT,
    is_paused,
    pause_login,
    pause_problem,
)
from secondshift.runner.tests.fakes import agent_runner
from secondshift.runs.constants import RunStart
from secondshift.runs.execution.cli_agent import execute_cli_step
from secondshift.runs.models import Run
from secondshift.runs.orchestration.workflows import (
    RunNotReadyError,
    mark_run_started_step,
)
from secondshift.runs.services import create_scheduled_run, start_manual_run
from secondshift.runs.tests.test_cli_execution import fake_runner

pytestmark = pytest.mark.django_db

Pause = Callable[[timedelta | None], AgentConnection]


@pytest.fixture(autouse=True)
def runner_settings(settings: Any, tmp_path: Path) -> None:
    settings.AGENT_AUTH_ROOT = tmp_path / "agent-auth"


@pytest.fixture(autouse=True)
def no_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("secondshift.runs.services.enqueue_run", lambda run: None)


@pytest.fixture
def login(agent_run: tuple[Run, User]) -> AgentConnection:
    return agent_run[0].job.workspace.default_agent_connection


@pytest.fixture
def pause(login: AgentConnection) -> Pause:
    """Report that usage ran out, with a reset time this far away or none."""

    def report(resets_in: timedelta | None) -> AgentConnection:
        resets_at = resets_in and int((timezone.now() + resets_in).timestamp())
        pause_login(login.pk, login.credential_key, login.default_model, resets_at)
        login.refresh_from_db()
        return login

    return report


def finish(run: Run) -> None:
    Run.objects.filter(pk=run.pk).update(status=Run.Status.FAILED)


def waiting_time(login: AgentConnection) -> timedelta:
    assert login.usage_paused_until and login.usage_ran_out_at
    return login.usage_paused_until - login.usage_ran_out_at


def end_pause(login: AgentConnection) -> None:
    """Move the pause into the past, as time does."""
    assert login.usage_paused_until and login.usage_ran_out_at
    back = login.usage_paused_until - timezone.now() + timedelta(seconds=1)
    login.usage_ran_out_at -= back
    login.usage_paused_until -= back
    login.save()


def test_the_run_that_uses_up_the_plan_pauses_its_login(
    agent_run: tuple[Run, User], login: AgentConnection, monkeypatch: pytest.MonkeyPatch
) -> None:
    resets = timezone.now().replace(microsecond=0) + timedelta(hours=3)
    fake_runner(
        monkeypatch,
        {"reason": "quota_exhausted", "resets_at": int(resets.timestamp())},
    )
    result = execute_cli_step(agent_run[0].pk, "run-1", "Read the skill")
    login.refresh_from_db()
    assert (login.usage_paused_until, login.usage_reset_known) == (resets, True)
    assert f"It resets on {resets.day} {resets:%b, %H:%M} UTC." in result["summary"]
    assert "Run now still tries" in result["summary"]


def test_a_rate_limit_or_missing_credit_does_not_pause(
    login: AgentConnection,
) -> None:
    for reason in ("rate_limited", "credit_exhausted", "agent_failed"):
        record_usage(login, login.default_model, reason, None, timezone.now())
        login.refresh_from_db()
        assert not is_paused(login)


def test_only_a_person_starts_runs_while_paused(
    agent_run: tuple[Run, User], pause: Pause
) -> None:
    run, _ = agent_run
    run.job.repository.enabled = True
    run.job.repository.save(update_fields=["enabled"])
    finish(run)
    login = pause(timedelta(hours=3))
    scheduled = create_scheduled_run(run.job, timezone.now())
    assert scheduled is not None
    with pytest.raises(RunNotReadyError, match=r"no usage left\. It resets on"):
        mark_run_started_step(scheduled.pk)
    for started_by in (RunStart.WEBHOOK, RunStart.GITHUB_PULL_REQUEST, RunStart.MCP):
        Run.objects.filter(pk=scheduled.pk).update(started_by=started_by)
        with pytest.raises(RunNotReadyError):
            mark_run_started_step(scheduled.pk)
    finish(scheduled)
    manual = start_manual_run(run.job)
    assert mark_run_started_step(manual.pk) is True
    finish(manual)
    end_pause(login)
    later = create_scheduled_run(run.job, timezone.now())
    assert later is not None
    assert mark_run_started_step(later.pk) is True


def test_a_run_planned_on_the_earlier_model_is_not_held(
    agent_run: tuple[Run, User], pause: Pause, login: AgentConnection
) -> None:
    earlier = login.default_model
    job = agent_run[0].job
    job.repository.enabled = True
    job.repository.save(update_fields=["enabled"])
    finish(agent_run[0])
    run = create_scheduled_run(job, timezone.now())
    assert run is not None
    set_agent_model(login, "sonnet")
    login.refresh_from_db()
    login = pause(timedelta(hours=3))
    assert pause_problem(login.pk, "sonnet")
    assert pause_problem(login.pk, earlier) == ""
    assert mark_run_started_step(run.pk) is True


def test_waits_grow_while_the_provider_gives_no_reset_time(pause: Pause) -> None:
    waits = []
    for _ in range(5):
        login = pause(None)
        assert login.usage_reset_known is False
        waits.append(waiting_time(login))
        end_pause(login)
    assert waits == [
        FIRST_WAIT,
        FIRST_WAIT * 2,
        FIRST_WAIT * 4,
        LONGEST_WAIT,
        LONGEST_WAIT,
    ]


@pytest.mark.parametrize("resets_in", [timedelta(minutes=-5), timedelta(days=400)])
def test_an_impossible_reset_time_is_not_believed(
    pause: Pause, resets_in: timedelta
) -> None:
    login = pause(resets_in)
    assert login.usage_reset_known is False
    assert waiting_time(login) == FIRST_WAIT


def test_a_running_pause_keeps_the_latest_known_reset(pause: Pause) -> None:
    weekly = pause(timedelta(days=3)).usage_paused_until
    # Other runs that were already going fail with less to say.
    assert pause(None).usage_paused_until == weekly
    assert pause(timedelta(hours=2)).usage_paused_until == weekly


def test_a_known_reset_replaces_a_guess(pause: Pause) -> None:
    pause(None)
    login = pause(timedelta(minutes=10))
    assert login.usage_reset_known is True
    assert waiting_time(login) <= timedelta(minutes=10)


@pytest.mark.parametrize(("started_after", "paused"), [(True, False), (False, True)])
def test_only_work_started_since_ends_the_pause(
    pause: Pause, started_after: bool, paused: bool
) -> None:
    login = pause(timedelta(hours=3))
    assert login.usage_ran_out_at is not None
    offset = timedelta(minutes=1 if started_after else -1)
    record_usage(
        login, login.default_model, "completed", None, login.usage_ran_out_at + offset
    )
    login.refresh_from_db()
    assert is_paused(login) is paused


def test_a_run_from_before_the_latest_failure_does_not_end_the_pause(
    pause: Pause,
) -> None:
    pause(timedelta(hours=3))
    started = timezone.now()
    login = pause(timedelta(hours=2))
    record_usage(login, login.default_model, "completed", None, started)
    login.refresh_from_db()
    assert is_paused(login)


@pytest.mark.parametrize(
    ("answer", "paused"),
    [
        ({"reason": "completed", "succeeded": True}, False),
        ({"reason": "timed_out"}, True),
    ],
)
def test_a_check_that_works_ends_the_pause(
    pause: Pause, monkeypatch: pytest.MonkeyPatch, answer: dict[str, Any], paused: bool
) -> None:
    login = pause(timedelta(hours=3))
    runner, _ = agent_runner(answer)
    monkeypatch.setattr(agent_logins, "runner_client", lambda target: runner)
    check_agent_connection(login, lambda key: Mock())
    login.refresh_from_db()
    assert is_paused(login) is paused


def test_a_new_login_or_model_starts_without_the_pause(
    agent_run: tuple[Run, User], pause: Pause
) -> None:
    login = pause(timedelta(hours=3))
    set_agent_model(login, login.default_model)
    login.refresh_from_db()
    assert is_paused(login)
    set_agent_model(login, "sonnet")
    login.refresh_from_db()
    assert not is_paused(login)

    login = pause(timedelta(hours=3))
    old_key = login.credential_key
    workspace, owner = login.workspace, agent_run[1]
    save_agent_connection(workspace, owner, login.backend, "Personal", TOKEN, login)
    # A run still going on the old login says nothing about the new one.
    pause_login(login.pk, old_key, login.default_model, None)
    login.refresh_from_db()
    assert not is_paused(login)


def test_a_run_on_the_earlier_model_says_nothing_about_the_new_one(
    pause: Pause, login: AgentConnection
) -> None:
    earlier = login.default_model
    set_agent_model(login, "sonnet")
    record_usage(login, earlier, "quota_exhausted", None, timezone.now())
    login.refresh_from_db()
    assert not is_paused(login)
    login = pause(timedelta(hours=3))
    record_usage(login, earlier, "completed", None, timezone.now())
    login.refresh_from_db()
    assert is_paused(login)


def test_the_dashboard_hears_about_the_pause_until_it_ends(
    agent_run: tuple[Run, User], pause: Pause, client: Client
) -> None:
    client.force_login(agent_run[1])

    def shown() -> list[str | None]:
        listed = client.get("/api/agent-connections").json()[0]
        execution = client.get("/api/overview").json()["execution"]
        assert execution["problem"] == ""
        return [listed["usage_paused_until"], execution["paused_until"]]

    login = pause(timedelta(hours=3))
    for value in shown():
        assert value is not None
        assert datetime.fromisoformat(value) == login.usage_paused_until
    end_pause(login)
    assert shown() == [None, None]
