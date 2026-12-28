"""Automatic runs wait while their login has no usage left, then start once."""

import json
from collections.abc import Callable
from datetime import datetime, timedelta
from types import SimpleNamespace
from typing import Any, cast

import pytest
from dbos import DBOSClient, SetWorkflowID
from django.contrib.auth.models import User
from django.test import Client
from django.utils import timezone

from secondshift.connections.models import AgentConnection
from secondshift.jobs.models import Job
from secondshift.jobs.tests.factories import make_job
from secondshift.runs.constants import RunStart
from secondshift.runs.dao import create_task
from secondshift.runs.inputs import RunRequest
from secondshift.runs.models import Run
from secondshift.runs.orchestration import dispatch, workflows
from secondshift.runs.orchestration.catch_up import start_catch_up_runs
from secondshift.runs.orchestration.dispatch import (
    dispatch_waiting_tasks,
    recover_unqueued_runs,
)
from secondshift.runs.orchestration.reconciliation import reconcile_terminal_workflows
from secondshift.runs.orchestration.workflows import (
    create_scheduled_run_step,
    execute_run_workflow,
    mark_run_started_step,
)
from secondshift.runs.services import RunInProgress, start_manual_run, start_run
from secondshift.runs.tests.test_reconciliation import FakeDBOSClient
from secondshift.runs.tests.test_subagent_replay import dbos  # noqa: F401
from secondshift.runs.usage_waits import WAITING_FOR_USAGE, waits_for_usage
from secondshift.triggers.dao import save_webhook_secret
from secondshift.triggers.models import TriggerEvent
from secondshift.triggers.services import (
    TriggerRequest,
    check_hourly_limit,
    start,
)
from secondshift.triggers.waiting import start_waiting_requests

pytestmark = pytest.mark.django_db

HOUR = timedelta(hours=1)


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The workflow IDs handed to the execution queue."""
    workflows: list[str] = []

    def queue_workflow(run: Run) -> str:
        workflows.append(run.queue_workflow_id)
        return run.queue_workflow_id

    monkeypatch.setattr(dispatch, "queue_workflow", queue_workflow)
    monkeypatch.setattr(dispatch, "UNQUEUED_GRACE_SECONDS", 0)
    return workflows


@pytest.fixture
def job(agent_run: tuple[Run, User], queued: list[str]) -> Job:
    """A scheduled webhook job on a login, with no run going."""
    run, _ = agent_run
    finish(run, Run.Status.FAILED)
    job = run.job
    job.repository.enabled = True
    job.repository.save(update_fields=["enabled"])
    job.cron = "0 * * * *"
    job.triggers = ["webhook"]
    job.save()
    return job


@pytest.fixture
def login(job: Job) -> AgentConnection:
    return job.workspace.default_agent_connection


def pause(
    login: AgentConnection, until: timedelta = 3 * HOUR, known: bool = True
) -> None:
    now = timezone.now()
    AgentConnection.objects.filter(pk=login.pk).update(
        usage_ran_out_at=now - 4 * HOUR,
        usage_paused_until=now + until,
        usage_reset_known=known,
    )


def reset(login: AgentConnection, known: bool = True) -> None:
    """The time the login was paused until has passed."""
    pause(login, -timedelta(seconds=1), known)


def works(login: AgentConnection) -> None:
    AgentConnection.objects.filter(pk=login.pk).update(
        usage_ran_out_at=None, usage_paused_until=None, usage_reset_known=False
    )


def finish(run: Run, status: str = Run.Status.SUCCEEDED) -> None:
    Run.objects.filter(pk=run.pk).update(status=status, finished_at=timezone.now())


def tick(job: Job, when: datetime) -> int | None:
    return create_scheduled_run_step.__wrapped__(when, {"job_id": job.pk})


def runs_of(job: Job) -> list[Run]:
    """The job's unfinished runs, oldest first."""
    active = Run.objects.filter(job=job, status__in=Run.ACTIVE_STATUSES)
    return list(active.order_by("pk"))


def test_missed_ticks_become_one_run_after_the_reset(
    job: Job, login: AgentConnection, queued: list[str]
) -> None:
    pause(login)
    now = timezone.now()
    slots = [now - 2 * HOUR, now - HOUR, now]
    assert [tick(job, slot) for slot in slots] == [None, None, None]
    assert start_catch_up_runs() == 0
    assert runs_of(job) == []

    reset(login)
    assert start_catch_up_runs() == 1
    (run,) = runs_of(job)
    assert (run.started_by, run.scheduled_for) == (RunStart.SCHEDULE, slots[-1])
    assert queued == [f"secondshift-run-{run.pk}"]
    assert run.events.filter(message__startswith="Started late").exists()
    # Neither another pass nor a replayed tick starts it again.
    assert start_catch_up_runs() == 0
    assert tick(job, slots[-1]) == run.pk
    assert len(runs_of(job)) == 1


def test_the_next_tick_after_the_reset_covers_the_missed_ones(
    job: Job, login: AgentConnection
) -> None:
    pause(login)
    now = timezone.now()
    tick(job, now - HOUR)
    reset(login)
    assert tick(job, now) is not None
    finish(runs_of(job)[0])
    assert start_catch_up_runs() == 0


def test_a_run_now_that_worked_covers_the_missed_ticks(
    job: Job, login: AgentConnection
) -> None:
    pause(login)
    tick(job, timezone.now())
    manual = start_manual_run(job)
    works(login)
    assert start_catch_up_runs() == 0
    finish(manual)
    assert start_catch_up_runs() == 0
    job.refresh_from_db()
    assert job.catch_up_for is None


@pytest.mark.parametrize("status", [Run.Status.FAILED, Run.Status.CANCELED])
def test_a_run_now_that_did_not_work_covers_nothing(
    job: Job, login: AgentConnection, status: str
) -> None:
    pause(login)
    tick(job, timezone.now())
    finish(start_manual_run(job), status)
    reset(login)
    assert start_catch_up_runs() == 1


def test_a_paused_job_does_not_catch_up_later(job: Job, login: AgentConnection) -> None:
    pause(login)
    tick(job, timezone.now())
    Job.objects.filter(pk=job.pk).update(enabled=False)
    assert start_catch_up_runs() == 0
    Job.objects.filter(pk=job.pk).update(enabled=True)
    reset(login)
    assert start_catch_up_runs() == 0


def test_a_model_key_chosen_meanwhile_ends_the_wait(
    job: Job, login: AgentConnection
) -> None:
    pause(login)
    tick(job, timezone.now())
    workspace = job.workspace
    workspace.default_agent_connection = None
    workspace.save(update_fields=["default_agent_connection"])
    assert start_catch_up_runs() == 1


def test_without_a_reset_time_one_run_tries_the_login_first(
    job: Job, login: AgentConnection
) -> None:
    other = make_job(job.repository, "other", cron="0 * * * *", enabled=True)
    pause(login, known=False)
    now = timezone.now()
    tick(job, now - HOUR)
    tick(other, now)
    reset(login, known=False)
    assert start_catch_up_runs() == 1
    assert (len(runs_of(job)), len(runs_of(other))) == (1, 0)
    assert start_catch_up_runs() == 0
    works(login)
    assert start_catch_up_runs() == 1
    assert len(runs_of(other)) == 1


def test_a_known_reset_starts_every_job(job: Job, login: AgentConnection) -> None:
    other = make_job(job.repository, "other", cron="0 * * * *", enabled=True)
    pause(login)
    now = timezone.now()
    tick(job, now - HOUR)
    tick(other, now)
    reset(login)
    assert start_catch_up_runs() == 2


def test_trigger_requests_wait_and_the_newest_wins(
    job: Job, login: AgentConnection
) -> None:
    trigger = save_webhook_secret(job, "secret")

    def receive(body: bytes, subject: str) -> int:
        request = TriggerRequest(body, subject=subject, name="Pull request #1")
        return start(trigger, request, lambda: check_hourly_limit(trigger)).status

    pause(login)
    assert [receive(b"old", "pull/1"), receive(b"new", "pull/1")] == [202, 202]
    assert runs_of(job) == []
    waiting = TriggerEvent.objects.get(outcome="waiting")
    assert waiting.reason == (
        "Pull request #1: Waiting until the subscription has usage again."
    )
    assert start_waiting_requests() == 0
    reset(login)
    assert start_waiting_requests() == 1
    (run,) = runs_of(job)
    assert run.inputs.payload is not None
    assert run.inputs.payload.size_bytes == len(b"new")


def test_a_run_already_queued_goes_back_and_starts_after_the_reset(
    job: Job, login: AgentConnection, queued: list[str]
) -> None:
    run = start_run(job, RunStart.WEBHOOK, RunRequest(b"{}", subject="a"))
    pause(login)
    assert mark_run_started_step(run.pk) is False
    run.refresh_from_db()
    assert (run.status, run.dbos_workflow_id) == (Run.Status.QUEUED, "")
    assert waits_for_usage(run)
    assert run.events.filter(message=WAITING_FOR_USAGE).count() == 1
    assert recover_unqueued_runs() == 0

    reset(login)
    assert recover_unqueued_runs() == 1
    # DBOS never runs a workflow ID twice, so it needs a new one.
    assert queued == [f"secondshift-run-{run.pk}", f"secondshift-run-{run.pk}-1"]
    assert mark_run_started_step(run.pk) is True


def test_run_now_goes_ahead_of_a_run_that_waits(
    job: Job, login: AgentConnection, queued: list[str]
) -> None:
    pause(login)
    waiting = start_manual_run(job, started_by=RunStart.MCP)
    assert (queued, waits_for_usage(waiting)) == ([], True)
    with pytest.raises(RunInProgress):
        start_manual_run(job, started_by=RunStart.MCP)

    manual = start_manual_run(job)
    assert mark_run_started_step(manual.pk) is True
    with pytest.raises(RunInProgress):
        start_manual_run(job)
    works(login)
    # The job runs one at a time.
    assert recover_unqueued_runs() == 0
    finish(manual)
    assert recover_unqueued_runs() == 1


def test_a_waiting_task_does_not_block_one_a_person_started(
    agent_run: tuple[Run, User],
    job: Job,
    login: AgentConnection,
    make_task: Callable[..., Run],
) -> None:
    pause(login)
    automatic = make_task(RunStart.MCP)
    by_hand = make_task(RunStart.MANUAL)
    assert dispatch_waiting_tasks() == 1
    by_hand.refresh_from_db()
    assert by_hand.dbos_workflow_id
    finish(by_hand)
    assert dispatch_waiting_tasks() == 0
    reset(login)
    assert dispatch_waiting_tasks() == 1
    automatic.refresh_from_db()
    assert automatic.dbos_workflow_id


@pytest.fixture
def make_task(agent_run: tuple[Run, User], job: Job) -> Callable[..., Run]:
    def make(started_by: RunStart) -> Run:
        run, user = agent_run
        return Run.objects.create(
            task=create_task(repository=job.repository, submitted_by=user),
            started_by=started_by,
            commit_sha=run.commit_sha,
            scheduled_for=timezone.now(),
            execution_plan=run.execution_plan,
            agent_connection=job.workspace.default_agent_connection,
        )

    return make


def test_the_dashboard_says_what_waits_and_until_when(
    agent_run: tuple[Run, User], job: Job, login: AgentConnection, client: Client
) -> None:
    client.force_login(agent_run[1])
    pause(login)
    waiting = start_manual_run(job, started_by=RunStart.MCP)
    tick(job, timezone.now())

    def read(path: str) -> dict[str, Any]:
        response = client.get(path)
        assert response.status_code == 200, response.content
        return json.loads(response.content)

    run = read(f"/api/runs/{waiting.pk}")
    assert run["waits_for_usage"] is True
    login.refresh_from_db()
    assert login.usage_paused_until is not None
    until = datetime.fromisoformat(run["usage_paused_until"])
    assert abs(until - login.usage_paused_until) < timedelta(seconds=1)
    assert read(f"/api/jobs/{job.pk}")["catch_up_for"] is not None
    works(login)
    run = read(f"/api/runs/{waiting.pk}")
    assert (run["waits_for_usage"], run["usage_paused_until"]) == (False, None)


@pytest.mark.django_db(transaction=True)
def test_dbos_runs_a_run_that_went_back_to_the_queue(
    job: Job,
    login: AgentConnection,
    dbos: None,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def stop_here(run_id: int) -> None:
        raise RuntimeError("Far enough.")

    monkeypatch.setattr(workflows, "prepare_source_step", stop_here)
    monkeypatch.setattr(workflows, "deliver", lambda run_id: None)
    run = start_run(job, RunStart.WEBHOOK, RunRequest(b"{}", subject="a"))
    pause(login)
    with SetWorkflowID(run.dbos_workflow_id):
        execute_run_workflow(run.pk)
    run.refresh_from_db()
    assert (run.status, run.started_at) == (Run.Status.QUEUED, None)

    reset(login)
    assert recover_unqueued_runs() == 1
    run.refresh_from_db()
    with SetWorkflowID(run.dbos_workflow_id), pytest.raises(RuntimeError):
        execute_run_workflow(run.pk)
    run.refresh_from_db()
    assert run.started_at is not None


def test_a_queued_run_on_the_earlier_model_still_starts(
    job: Job, login: AgentConnection, queued: list[str]
) -> None:
    run_id = tick(job, timezone.now())
    assert run_id is not None
    AgentConnection.objects.filter(pk=login.pk).update(default_model="sonnet")
    pause(login)
    assert mark_run_started_step(run_id) is True


def test_reconciling_leaves_a_run_that_just_went_back_to_the_queue(
    job: Job, login: AgentConnection, queued: list[str]
) -> None:
    run = start_run(job, RunStart.WEBHOOK, RunRequest(b"{}", subject="a"))
    pause(login)

    class EndsMeanwhile(FakeDBOSClient):
        def list_workflows(self, **kwargs: Any) -> list[Any]:
            assert mark_run_started_step(run.pk) is False
            return super().list_workflows(**kwargs)

    ended = SimpleNamespace(workflow_id=run.dbos_workflow_id, status="SUCCESS")
    client = EndsMeanwhile([ended])
    assert reconcile_terminal_workflows(cast(DBOSClient, client)) == 0
    run.refresh_from_db()
    assert run.status == Run.Status.QUEUED


def test_a_run_that_goes_back_before_its_handoff_is_saved_is_queued_again(
    job: Job, login: AgentConnection, queued: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def starts_at_once(run: Run) -> str:
        pause(login)
        assert mark_run_started_step(run.pk) is False
        return run.queue_workflow_id

    with monkeypatch.context() as patch:
        patch.setattr(dispatch, "queue_workflow", starts_at_once)
        run = start_run(job, RunStart.WEBHOOK, RunRequest(b"{}", subject="a"))
    run.refresh_from_db()
    assert (run.dbos_workflow_id, run.usage_waits) == ("", 1)

    reset(login)
    assert recover_unqueued_runs() == 1
    assert queued == [f"secondshift-run-{run.pk}-1"]
