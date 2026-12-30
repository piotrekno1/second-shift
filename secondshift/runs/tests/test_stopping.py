"""Stopping a run that is queued or running."""

from typing import Any

import pytest
from django.contrib.auth.models import User

from secondshift.fleet.models import Runner
from secondshift.fleet.registry import change_runner_state
from secondshift.runner_protocol.environments import RunnerEnvironments
from secondshift.runner_protocol.sessions import (
    RunnerProtocolError,
    RunnerSessionSpec,
    StartedSession,
    session_id_for,
)
from secondshift.runs.dao import run_events
from secondshift.runs.execution.result import AgentResult
from secondshift.runs.models import Run, SessionCleanup
from secondshift.runs.orchestration import workflows
from secondshift.runs.runner_health import stop_sessions_of_stopped_runs
from secondshift.runs.runners import try_assign_runner
from secondshift.runs.stopping import stop_run
from secondshift.runs.tests.test_runner_health import (
    FakeRunners,
    make_runner,
    pinned_running,
)
from secondshift.runs.tests.test_workflows import (
    SNAPSHOT,
    FakeRunnerClient,
    execution_run,
)
from secondshift.runs.transitions import RunStopped


@pytest.fixture
def run(db: None, settings: Any) -> Run:
    settings.RUNNER_SERVICE_URL = "http://runner-a:8002"
    settings.RUNNER_SERVICE_TOKEN = "t" * 32
    return execution_run(db)


@pytest.fixture
def owner(run: Run) -> User:
    return User.objects.get(username="owner")


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeRunners:
    runners = FakeRunners()
    monkeypatch.setattr("secondshift.runs.runner_health.runner_client", runners.client)
    return runners


def session_of(run: Run) -> str:
    return session_id_for(run.pk, run.runner_session_key.hex)


def test_a_queued_run_stops_without_a_session(run: Run, owner: User) -> None:
    stopped = stop_run(run, owner)

    assert stopped.status == Run.Status.CANCELED
    assert stopped.summary == "Stopped before it started."
    assert "Stopped by owner." in [event.message for event in run_events(run)]
    assert not SessionCleanup.objects.exists()
    # Stopping again changes nothing.
    assert stop_run(run, owner).status == Run.Status.CANCELED


def test_a_running_run_leaves_its_session_for_the_worker(
    run: Run, owner: User, fake: FakeRunners
) -> None:
    pinned_running(run, make_runner("runner-b"))

    stopped = stop_run(run, owner)

    assert stopped.status == Run.Status.CANCELED
    assert stopped.summary == "Stopped while it ran."
    fake.answers["runner-b"] = RunnerEnvironments(images={}, default="")
    assert stop_sessions_of_stopped_runs() == 1
    assert fake.stopped == [session_of(run)]
    assert not SessionCleanup.objects.exists()


def test_sessions_wait_while_their_runner_does_not_answer(
    run: Run, owner: User, fake: FakeRunners
) -> None:
    pinned_running(run, make_runner("runner-b"))
    stop_run(run, owner)

    # Not answering: the session waits for the next pass.
    assert stop_sessions_of_stopped_runs() == 0
    assert SessionCleanup.objects.exists()

    # Down: the runner check stops it once the runner is back.
    change_runner_state("runner-b", Runner.State.DOWN)
    fake.answers["runner-b"] = RunnerEnvironments(images={}, default="")
    assert stop_sessions_of_stopped_runs() == 0
    assert fake.stopped == []


def test_a_run_stopped_while_its_agent_works_ends_quietly(
    run: Run,
    owner: User,
    fake_stages: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pinned_running(run, make_runner("runner-b"))
    notified: list[int] = []

    def stopped_midway(run: Run, session_id: str) -> AgentResult:
        stop_run(run, owner)
        raise RunnerProtocolError("The session was stopped.")

    monkeypatch.setattr(workflows, "execute_agent_run", stopped_midway)
    monkeypatch.setattr(workflows, "notify", notified.append)

    workflows.execute_run(run.pk)

    run.refresh_from_db()
    assert run.status == Run.Status.CANCELED
    assert run.summary == "Stopped while it ran."
    assert fake_stages == [f"run-{run.pk}"]
    assert notified == []


def test_a_run_stopped_as_its_agent_finishes_delivers_nothing(
    run: Run,
    owner: User,
    fake_stages: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pinned_running(run, make_runner("runner-b"))
    notified: list[int] = []

    def finished_after_stop(run: Run, session_id: str) -> AgentResult:
        stop_run(run, owner)
        return AgentResult.finished(run, "All checks passed.")

    monkeypatch.setattr(workflows, "execute_agent_run", finished_after_stop)
    monkeypatch.setattr(workflows, "notify", notified.append)

    workflows.execute_run(run.pk)

    run.refresh_from_db()
    assert run.status == Run.Status.CANCELED
    assert notified == []


def test_a_stopped_run_does_not_collect_files(run: Run, owner: User) -> None:
    pinned_running(run, make_runner("runner-b"))
    stop_run(run, owner)

    # The sandbox is gone, so the runner is never asked.
    workflows.collect_outputs_step(run.pk, session_of(run))

    run.refresh_from_db()
    assert run.outputs == {}


class StoppedWhileStarting(FakeRunnerClient):
    """Someone stops the run while the runner starts its session."""

    def __init__(self, owner: User) -> None:
        super().__init__()
        self.owner = owner

    def start(self, spec: RunnerSessionSpec) -> StartedSession:
        started = super().start(spec)
        stop_run(Run.objects.get(pk=spec.run_id), self.owner)
        return started


def test_a_session_started_after_a_stop_is_stopped(
    run: Run, owner: User, monkeypatch: pytest.MonkeyPatch
) -> None:
    pinned_running(run, make_runner("runner-b"))
    client = StoppedWhileStarting(owner)
    monkeypatch.setattr(workflows, "runner_client_for", lambda run_id: client)
    monkeypatch.setattr(workflows, "source_snapshot", lambda *args: SNAPSHOT)

    with pytest.raises(RunStopped):
        workflows.start_runner_session_step(run.pk)

    assert client.stopped == [f"run-{run.pk}"]


def test_a_stopped_run_does_not_take_a_runner(run: Run, owner: User) -> None:
    make_runner("runner-b", environments=["node"])
    Run.objects.filter(pk=run.pk).update(status=Run.Status.RUNNING)
    stop_run(run, owner)

    with pytest.raises(RunStopped):
        try_assign_runner(run.pk, "node")

    run.refresh_from_db()
    assert run.runner is None
