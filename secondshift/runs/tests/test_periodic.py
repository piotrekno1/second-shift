import pytest

from secondshift.fleet.registry import sync_configured_runner
from secondshift.runs.management.commands.run_dbos_worker import (
    CREDENTIAL_CLEANUP_SECONDS,
    PRUNE_INTERVAL_SECONDS,
    SOURCE_CHECK_POLL_SECONDS,
    repository_tasks,
    worker_tasks,
)
from secondshift.runs.orchestration.periodic import PeriodicTask


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def test_a_task_runs_at_once_then_after_its_interval() -> None:
    clock, runs = Clock(), []
    task = PeriodicTask(
        "sync", every=300, run=lambda: runs.append(clock.now), clock=clock
    )

    task.run_if_due()
    clock.now += 299
    task.run_if_due()
    clock.now += 1
    task.run_if_due()

    assert runs == [1000.0, 1300.0]


def test_a_disabled_task_never_runs() -> None:
    runs: list[int] = []
    task = PeriodicTask(
        "sync", every=0, run=lambda: runs.append(1), enabled=lambda: False
    )

    task.run_if_due()

    assert runs == []


def test_a_failure_is_logged_and_waits_for_the_next_interval(
    caplog: pytest.LogCaptureFixture,
) -> None:
    clock, calls = Clock(), []

    def fail() -> None:
        calls.append(clock.now)
        raise RuntimeError("boom")

    task = PeriodicTask("prune", every=60, run=fail, clock=clock)

    task.run_if_due()
    task.run_if_due()

    assert calls == [1000.0]
    assert "periodic task 'prune' failed" in caplog.text


def test_a_failing_enabled_check_is_logged_and_tried_again(
    caplog: pytest.LogCaptureFixture,
) -> None:
    checks, runs = [], []

    def enabled() -> bool:
        checks.append(1)
        if len(checks) == 1:
            raise RuntimeError("database went away")
        return True

    task = PeriodicTask("sync", every=60, run=lambda: runs.append(1), enabled=enabled)

    task.run_if_due()
    task.run_if_due()

    assert "periodic task 'sync' failed" in caplog.text
    assert runs == [1]


def test_the_worker_syncs_repositories_only_when_the_server_does(
    settings: object,
) -> None:
    settings.LOCAL_REPOSITORIES_ENABLED = True  # type: ignore[attr-defined]
    settings.REPOSITORY_SYNC_INTERVAL_SECONDS = 300  # type: ignore[attr-defined]
    tasks = {task.name: task for task in repository_tasks()}

    assert tasks["find new commits"].every == 300
    assert tasks["find new commits"].enabled() is True
    assert tasks["run requested syncs"].every == 0
    assert tasks["look for pull requests"].every == 300

    settings.REPOSITORY_SYNC_INTERVAL_SECONDS = 0  # type: ignore[attr-defined]
    assert tasks["find new commits"].enabled() is False
    assert tasks["look for pull requests"].enabled() is False


def test_the_main_loop_leaves_repository_work_to_its_own_thread() -> None:
    tasks = {task.name: task for task in worker_tasks(client=object(), every_pass=15)}  # type: ignore[arg-type]

    assert tasks["prune runs"].every == PRUNE_INTERVAL_SECONDS
    assert tasks["check GitHub connections"].every == SOURCE_CHECK_POLL_SECONDS
    assert tasks["remove cached agent logins"].every == CREDENTIAL_CLEANUP_SECONDS
    assert not tasks.keys() & {task.name for task in repository_tasks()}


def test_the_worker_registers_the_configured_runner_first() -> None:
    tasks = worker_tasks(client=object(), every_pass=15)  # type: ignore[arg-type]

    assert tasks[0].name == "register the configured runner"
    assert tasks[0].run is sync_configured_runner
    assert tasks[0].due()
