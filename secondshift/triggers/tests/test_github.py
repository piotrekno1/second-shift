import hashlib
import hmac
import json
from datetime import timedelta
from typing import Any

import pytest
from django.conf import LazySettings
from django.contrib.auth.models import AbstractUser
from django.http import HttpResponse
from django.test import Client
from django.utils import timezone

from secondshift.connections.models import Connection, GitHubApp
from secondshift.connections.tests.factories import connect_model
from secondshift.github.tests.factories import configure_app
from secondshift.jobs.manifest import TriggerKind
from secondshift.jobs.models import Job
from secondshift.jobs.tests.factories import make_job
from secondshift.repositories.tests.factories import make_repository
from secondshift.runs.artifacts import artifact_storage
from secondshift.runs.constants import RunStart
from secondshift.runs.models import Run, Task
from secondshift.runs.pull_request import reviewed_pull_request
from secondshift.runs.services import RunInProgress, start_run
from secondshift.triggers.dao import pull_request_trigger
from secondshift.triggers.models import JobTrigger, TriggerEvent
from secondshift.triggers.waiting import start_waiting_requests
from secondshift.workspaces.tests.factories import make_user, make_workspace

WEBHOOK_PATH = "/api/triggers/github"
WEBHOOK_SECRET = "github-test-secret"
BASE_SHA = "a" * 40
HEAD_SHA = "b" * 40
CONFIG_SHA = "c" * 40


@pytest.fixture
def owner(db: object) -> AbstractUser:
    return make_user()


@pytest.fixture
def review_job(owner: AbstractUser, settings: LazySettings) -> Job:
    configure_app(settings, slug="secondshift-review", webhook_secret=WEBHOOK_SECRET)
    workspace = make_workspace(owner=owner)
    connection = Connection.objects.create(
        workspace=workspace,
        provider=Connection.Provider.GITHUB,
        kind=Connection.Kind.SOURCE,
        auth_strategy=Connection.AuthStrategy.MANAGED,
        status=Connection.Status.CONNECTED,
        external_account_id="42",
    )
    repository = make_repository(
        workspace,
        enabled=True,
        external_id="123",
        config_sha=CONFIG_SHA,
        github_connection=connection,
    )
    connect_model(workspace)
    return make_job(repository, triggers=[TriggerKind.GITHUB_PULL_REQUEST])


@pytest.fixture
def review_trigger(review_job: Job) -> JobTrigger:
    """Exists already here, so tests can change its cap or read its events."""
    return pull_request_trigger(review_job)


@pytest.fixture
def event() -> dict[str, Any]:
    return {
        "action": "opened",
        "installation": {"id": 42},
        "repository": {"id": 123},
        "sender": {"login": "contributor"},
        "number": 7,
        "pull_request": {
            "user": {"login": "contributor"},
            "draft": False,
            "state": "open",
            "updated_at": "2026-12-21T10:00:00Z",
            "base": {"ref": "main", "repo": {"id": 123}, "sha": BASE_SHA},
            "head": {"ref": "proposal", "repo": {"id": 123}, "sha": HEAD_SHA},
            "title": "Raise the price",
            "body": "Costs went up.",
        },
    }


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    started: list[int] = []
    monkeypatch.setattr(
        "secondshift.runs.services.enqueue_run", lambda run: started.append(run.pk)
    )
    return started


def send(
    client: Client,
    event: dict[str, Any],
    *,
    secret: str = WEBHOOK_SECRET,
    delivery: str = "first-delivery",
    event_name: str = "pull_request",
) -> HttpResponse:
    body = json.dumps(event).encode()
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post(
        WEBHOOK_PATH,
        body,
        content_type="application/json",
        headers={
            "X-GitHub-Event": event_name,
            "X-GitHub-Delivery": delivery,
            "X-Hub-Signature-256": f"sha256={digest}",
        },
    )


def test_github_pr_starts_one_review_and_ignores_replay(
    client: Client,
    review_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
) -> None:
    response = send(client, event)

    assert response.status_code == 202, response.content
    [run_id] = response.json()["run_ids"]
    run = Run.objects.get(pk=run_id)
    assert run.job_id == review_trigger.job_id
    assert run.started_by == RunStart.GITHUB_PULL_REQUEST
    assert run.commit_sha == CONFIG_SHA
    assert run.inputs.payload is not None
    with artifact_storage().open(run.inputs.payload.path) as stored:
        assert json.load(stored) == {
            "number": 7,
            "title": "Raise the price",
            "description": "Costs went up.",
            "base_sha": BASE_SHA,
            "head_sha": HEAD_SHA,
        }

    # Replay still matches after the job is free and the generic repeat window
    # has elapsed. The unsigned delivery header does not affect deduplication.
    run.status = Run.Status.SUCCEEDED
    run.finished_at = timezone.now() - timedelta(days=2)
    run.save(update_fields=["status", "finished_at"])
    assert send(client, event).status_code == 200
    assert send(client, event, delivery="different-delivery-header").status_code == 200
    assert Run.objects.count() == Task.objects.count() == 1
    assert queued == [run_id]
    assert (
        TriggerEvent.objects.filter(outcome=TriggerEvent.Outcome.STARTED).count() == 1
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("installation", {"id": 99}),
        ("repository", {"id": 99}),
        ("sender", {"login": "secondshift-review[bot]"}),
        ("pull_request.draft", True),
        ("pull_request.base.ref", "releases"),
        ("pull_request.head.repo", {"id": 999}),
        ("action", "closed"),
    ],
)
def test_github_ignores_requests_outside_the_approved_trigger(
    client: Client,
    review_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
    field: str,
    value: object,
) -> None:
    parts = field.split(".")
    target = event
    for part in parts[:-1]:
        target = target[part]
    target[parts[-1]] = value
    assert send(client, event).status_code == 200
    assert not Run.objects.exists()
    assert queued == []


def test_github_rejects_an_invalid_signature(
    client: Client,
    review_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
) -> None:
    assert send(client, event, secret="wrong").status_code == 401
    assert not Run.objects.exists()
    assert queued == []


@pytest.mark.parametrize(
    ("event_name", "status"), [("pull_request", 400), ("ping", 200)]
)
def test_github_validates_only_pull_request_payloads(
    client: Client,
    review_trigger: JobTrigger,
    queued: list[int],
    event_name: str,
    status: int,
) -> None:
    response = send(client, {}, event_name=event_name)
    assert response.status_code == status
    assert queued == []


def test_github_rejects_an_oversized_webhook_body(
    client: Client,
    review_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
    settings: LazySettings,
) -> None:
    settings.TRIGGER_MAX_BODY_BYTES = 1
    response = send(client, event)
    assert response.status_code == 413
    assert response.json() == {
        "detail": "The request body is too large.",
        "run_ids": [],
    }
    assert queued == []


def test_github_trigger_cannot_be_called_through_the_generic_webhook(
    client: Client,
    review_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
) -> None:
    response = client.post(
        f"/api/triggers/{review_trigger.public_id}",
        event,
        content_type="application/json",
        headers={"Authorization": f"Bearer {WEBHOOK_SECRET}"},
    )
    assert response.status_code == 404
    assert queued == []


def test_github_redelivery_starts_a_run_after_the_queue_was_down(
    client: Client,
    review_trigger: JobTrigger,
    event: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def queue_down(run: Run) -> str:
        raise ConnectionError("queue down")

    queue = "secondshift.runs.orchestration.dispatch.queue_workflow"
    monkeypatch.setattr(queue, queue_down)
    assert send(client, event).status_code == 503

    monkeypatch.setattr(queue, lambda run: f"workflow-{run.pk}")
    response = send(client, event)
    assert response.status_code == 202, response.content
    [run_id] = response.json()["run_ids"]
    assert Run.objects.get(pk=run_id).status == Run.Status.QUEUED
    assert send(client, event).status_code == 200
    assert Run.objects.count() == 2


def revision(
    event: dict[str, Any], number: int, letter: str, minute: int = 1
) -> dict[str, Any]:
    """The pull request after a push, at this many minutes past ten."""
    pull_request = {
        **event["pull_request"],
        "head": {**event["pull_request"]["head"], "sha": letter * 40},
        "updated_at": f"2026-12-21T10:{minute:02}:00Z",
    }
    return {
        **event,
        "action": "synchronize",
        "number": number,
        "pull_request": pull_request,
    }


@pytest.fixture
def handed_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "secondshift.runs.orchestration.dispatch.queue_workflow",
        lambda run: f"workflow-{run.pk}",
    )


def active_keys() -> list[str | None]:
    runs = Run.objects.filter(status__in=Run.ACTIVE_STATUSES).order_by("pk")
    return [run.inputs.repeat_key for run in runs]


def finish_all() -> None:
    Run.objects.filter(status__in=Run.ACTIVE_STATUSES).update(
        status=Run.Status.SUCCEEDED, finished_at=timezone.now()
    )


def test_each_pull_request_waits_with_its_latest_revision(
    client: Client,
    review_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
    handed_off: None,
) -> None:
    assert send(client, event).status_code == 202
    for minute, (number, letter) in enumerate(((8, "1"), (9, "2"), (8, "3"))):
        response = send(client, revision(event, number, letter, minute))
        assert response.status_code == 202
        assert response.json() == {
            "detail": f"Pull request #{number}: Waiting until the job is free.",
            "run_ids": [],
        }
    replaced = TriggerEvent.objects.get(outcome=TriggerEvent.Outcome.SUPERSEDED)
    assert replaced.reason == "Pull request #8: Replaced by a newer request."

    reviewed = []
    for _ in range(3):
        finish_all()
        start_waiting_requests()
        reviewed += active_keys()
    assert reviewed == [f"pull/9@{'2' * 40}", f"pull/8@{'3' * 40}"]


def test_a_push_stops_the_outdated_review_and_the_newest_commit_goes_next(
    client: Client,
    review_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
    handed_off: None,
) -> None:
    [first] = send(client, event).json()["run_ids"]
    # The cap must not leave the outdated review running either.
    JobTrigger.objects.update(max_runs_per_hour=1)
    assert send(client, revision(event, 7, "1", 1)).status_code == 202

    run = Run.objects.get(pk=first)
    assert run.status == Run.Status.CANCELED
    assert run.summary == "Stopped because a newer commit replaced it."
    assert send(client, revision(event, 7, "2", 2)).status_code == 202
    assert start_waiting_requests() == 0

    JobTrigger.objects.update(max_runs_per_hour=None)
    assert start_waiting_requests() == 1
    assert active_keys() == [f"pull/7@{'2' * 40}"]


def test_an_older_event_that_arrives_late_changes_nothing(
    client: Client,
    review_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
) -> None:
    send(client, revision(event, 7, "2", 2))
    assert send(client, revision(event, 7, "1", 1)).status_code == 200
    assert active_keys() == [f"pull/7@{'2' * 40}"]

    send(client, revision(event, 7, "4", 4))
    assert send(client, revision(event, 7, "3", 3)).status_code == 200
    waiting = TriggerEvent.objects.get(outcome=TriggerEvent.Outcome.WAITING)
    assert waiting.repeat_key == f"pull/7@{'4' * 40}"


def test_pull_requests_are_reviewed_side_by_side_up_to_the_job_limit(
    client: Client,
    review_job: Job,
    review_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
    handed_off: None,
) -> None:
    Job.objects.update(max_parallel_runs=2)
    send(client, event)
    # A push to a pull request under review does not hold back another one.
    send(client, revision(event, 7, "1", 1))
    assert start_waiting_requests() == 1
    send(client, revision(event, 8, "2"))
    assert active_keys() == [f"pull/7@{'1' * 40}", f"pull/8@{'2' * 40}"]

    assert send(client, revision(event, 9, "3")).json()["run_ids"] == []
    assert start_waiting_requests() == 0
    with pytest.raises(RunInProgress):
        start_run(Job.objects.get(pk=review_job.pk), RunStart.MANUAL)
    finish_all()
    assert start_waiting_requests() == 1


def test_a_newer_revision_replaces_the_waiting_one_at_the_hourly_cap(
    client: Client,
    review_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
) -> None:
    send(client, event)
    send(client, revision(event, 8, "1"))
    JobTrigger.objects.update(max_runs_per_hour=1)

    assert send(client, revision(event, 8, "2", 2)).status_code == 202
    waiting = TriggerEvent.objects.get(outcome=TriggerEvent.Outcome.WAITING)
    assert waiting.repeat_key == f"pull/8@{'2' * 40}"


def test_a_pull_request_at_the_hourly_cap_waits_and_is_reviewed_later(
    client: Client,
    review_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
    handed_off: None,
) -> None:
    JobTrigger.objects.update(max_runs_per_hour=1)
    send(client, event)
    finish_all()

    # The job is free, so only the cap holds this one back.
    response = send(client, revision(event, 8, "1"))
    assert response.status_code == 202
    assert response.json()["run_ids"] == []
    waiting = TriggerEvent.objects.get(outcome=TriggerEvent.Outcome.WAITING)
    assert waiting.reason == (
        "Pull request #8: Waiting until the hourly cap allows another run."
    )
    assert start_waiting_requests() == 0

    Run.objects.update(created_at=timezone.now() - timedelta(hours=2))
    assert start_waiting_requests() == 1
    assert active_keys() == [f"pull/8@{'1' * 40}"]


def test_going_back_to_a_reviewed_commit_drops_the_waiting_one(
    client: Client,
    review_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
    handed_off: None,
) -> None:
    JobTrigger.objects.update(max_runs_per_hour=1)
    reviewed = revision(event, 7, "1", 1)
    send(client, reviewed)
    finish_all()
    send(client, revision(event, 7, "2", 2))

    # GitHub sends the first event again, or one from the same second. The newer
    # commit still waits.
    assert send(client, reviewed).status_code == 200
    assert send(client, revision(event, 7, "1", 2)).status_code == 200
    waiting = TriggerEvent.objects.get(outcome=TriggerEvent.Outcome.WAITING)
    assert waiting.repeat_key == f"pull/7@{'2' * 40}"

    # A force-push goes back to the reviewed commit.
    assert send(client, revision(event, 7, "1", 3)).status_code == 200
    waiting.refresh_from_db()
    assert waiting.outcome == TriggerEvent.Outcome.SUPERSEDED
    JobTrigger.objects.update(max_runs_per_hour=None)
    assert start_waiting_requests() == 0
    assert Run.objects.count() == 1


@pytest.mark.parametrize("action", ["closed", "converted_to_draft"])
def test_closing_a_pull_request_drops_its_waiting_review(
    client: Client,
    review_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
    action: str,
) -> None:
    send(client, event)
    later = revision(event, 8, "1")
    send(client, later)
    later["action"] = action
    later["pull_request"] |= {
        "state": "closed" if action == "closed" else "open",
        "draft": action == "converted_to_draft",
    }

    assert send(client, later).status_code == 200
    assert not TriggerEvent.objects.filter(
        outcome=TriggerEvent.Outcome.WAITING
    ).exists()


@pytest.mark.parametrize(
    ("status", "answer"), [(Run.Status.SUCCEEDED, 200), (Run.Status.FAILED, 202)]
)
def test_reopening_reviews_a_commit_again_only_if_its_run_failed(
    client: Client,
    review_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
    status: str,
    answer: int,
) -> None:
    send(client, event)
    Run.objects.update(status=status, finished_at=timezone.now())
    assert send(client, {**event, "action": "reopened"}).status_code == answer


@pytest.mark.parametrize(
    ("connection_fields", "webhook_secret", "reason"),
    [
        ({"status": Connection.Status.REVOKED}, WEBHOOK_SECRET, "disconnected"),
        ({}, "", "automatic sync is off"),
    ],
)
def test_github_trigger_says_why_events_cannot_reach_it(
    client: Client,
    owner: AbstractUser,
    review_job: Job,
    settings: LazySettings,
    connection_fields: dict[str, str],
    webhook_secret: str,
    reason: str,
) -> None:
    settings.GITHUB_APP_WEBHOOK_SECRET = webhook_secret
    settings.REPOSITORY_SYNC_INTERVAL_SECONDS = 0
    Connection.objects.filter(pk=review_job.repository.github_connection_id).update(
        **connection_fields
    )
    client.force_login(owner)
    [trigger] = client.get(f"/api/jobs/{review_job.pk}/triggers").json()
    assert reason in trigger["problem"]


def test_an_app_created_without_a_webhook_is_polled(
    client: Client, owner: AbstractUser, review_job: Job, settings: LazySettings
) -> None:
    settings.REPOSITORY_SYNC_INTERVAL_SECONDS = 300
    configure_app(settings, app_id="", webhook_secret=WEBHOOK_SECRET)
    GitHubApp.objects.create(pk=GitHubApp.ONLY_ID, app_id="1", slug="local")
    client.force_login(owner)
    [trigger] = client.get(f"/api/jobs/{review_job.pk}/triggers").json()
    # The environment's secret does not reach an App created in the dashboard.
    assert (trigger["problem"], trigger["checked_every_seconds"]) == (None, 300)


def test_a_pull_request_job_needs_no_setup(
    client: Client,
    owner: AbstractUser,
    review_job: Job,
    event: dict[str, Any],
    queued: list[int],
) -> None:
    client.force_login(owner)
    [trigger] = client.get(f"/api/jobs/{review_job.pk}/triggers").json()
    assert (trigger["problem"], trigger["url"]) == (None, None)

    assert send(client, event).status_code == 202
    assert len(queued) == 1


def test_a_paused_job_ignores_pull_requests(
    client: Client, review_job: Job, event: dict[str, Any], queued: list[int]
) -> None:
    Job.objects.filter(pk=review_job.pk).update(enabled=False)

    assert send(client, event).json()["run_ids"] == []
    assert queued == []


def test_the_hourly_cap_can_be_set_before_the_first_event(
    client: Client, owner: AbstractUser, review_job: Job
) -> None:
    client.force_login(owner)
    response = client.post(
        f"/api/jobs/{review_job.pk}/triggers/github_pull_request/limit",
        {"runs_per_hour": 3},
        content_type="application/json",
    )
    assert response.json()["runs_per_hour"] == 3


@pytest.mark.parametrize("description", [None, "\x00" * 60_000, "\U0001f600" * 60_000])
def test_any_description_leaves_a_readable_payload(
    client: Client,
    review_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
    description: str | None,
) -> None:
    event["pull_request"]["body"] = description

    [run_id] = send(client, event).json()["run_ids"]

    pull_request = reviewed_pull_request(Run.objects.get(pk=run_id))
    assert pull_request is not None
    assert pull_request.head_sha == HEAD_SHA
    assert pull_request.description.startswith((description or "")[:10_000])
    assert ("cut by SecondShift" in pull_request.description) == bool(description)
