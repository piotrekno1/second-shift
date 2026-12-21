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

from secondshift.connections.models import Connection
from secondshift.connections.tests.factories import connect_model
from secondshift.jobs.manifest import TriggerKind
from secondshift.jobs.models import Job
from secondshift.jobs.tests.factories import make_job
from secondshift.repositories.tests.factories import make_repository
from secondshift.runs.artifacts import artifact_storage
from secondshift.runs.constants import RunStart
from secondshift.runs.models import Run, Task
from secondshift.triggers.models import JobTrigger, TriggerEvent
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
    settings.GITHUB_APP_WEBHOOK_SECRET = WEBHOOK_SECRET
    settings.GITHUB_APP_SLUG = "secondshift-review"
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
def enabled_trigger(client: Client, owner: AbstractUser, review_job: Job) -> JobTrigger:
    client.force_login(owner)
    response = client.post(
        f"/api/jobs/{review_job.pk}/triggers/{TriggerKind.GITHUB_PULL_REQUEST}/enabled",
        {"enabled": True},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    assert response.json()["secret"] is None
    assert response.json()["trigger"]["url"] is None
    client.logout()
    return JobTrigger.objects.get(job=review_job)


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
            "base": {"ref": "main", "repo": {"id": 123}, "sha": BASE_SHA},
            "head": {"ref": "proposal", "repo": {"id": 123}, "sha": HEAD_SHA},
            "body": "The original webhook text is not needed by the run.",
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
    enabled_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
) -> None:
    response = send(client, event)

    assert response.status_code == 202, response.content
    [run_id] = response.json()["run_ids"]
    run = Run.objects.get(pk=run_id)
    assert run.job_id == enabled_trigger.job_id
    assert run.started_by == RunStart.GITHUB_PULL_REQUEST
    assert run.commit_sha == CONFIG_SHA
    assert run.inputs.payload is not None
    with artifact_storage().open(run.inputs.payload.path) as stored:
        assert json.load(stored) == {
            "number": 7,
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
    enabled_trigger: JobTrigger,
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
    enabled_trigger: JobTrigger,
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
    enabled_trigger: JobTrigger,
    queued: list[int],
    event_name: str,
    status: int,
) -> None:
    response = send(client, {}, event_name=event_name)
    assert response.status_code == status
    assert queued == []


def test_github_rejects_an_oversized_webhook_body(
    client: Client,
    enabled_trigger: JobTrigger,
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
    enabled_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
) -> None:
    response = client.post(
        f"/api/triggers/{enabled_trigger.public_id}",
        event,
        content_type="application/json",
        headers={"Authorization": f"Bearer {WEBHOOK_SECRET}"},
    )
    assert response.status_code == 404
    assert queued == []


def test_github_redelivery_starts_a_run_after_the_queue_was_down(
    client: Client,
    enabled_trigger: JobTrigger,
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


def test_github_event_refused_during_a_run_can_be_redelivered(
    client: Client,
    enabled_trigger: JobTrigger,
    event: dict[str, Any],
    queued: list[int],
) -> None:
    assert send(client, event).status_code == 202
    later = {**event, "number": 8}
    assert send(client, later).status_code == 409
    assert TriggerEvent.objects.filter(outcome=TriggerEvent.Outcome.REFUSED).exists()

    Run.objects.update(status=Run.Status.SUCCEEDED, finished_at=timezone.now())
    assert send(client, later).status_code == 202
    assert len(queued) == 2


@pytest.mark.parametrize(
    ("connection_fields", "webhook_secret", "reason"),
    [
        (
            {"auth_strategy": Connection.AuthStrategy.API_KEY},
            WEBHOOK_SECRET,
            "personal access token",
        ),
        ({"status": Connection.Status.REVOKED}, WEBHOOK_SECRET, "disconnected"),
        ({}, "", "webhook secret"),
    ],
)
def test_github_trigger_says_why_it_cannot_be_turned_on(
    client: Client,
    owner: AbstractUser,
    review_job: Job,
    settings: LazySettings,
    connection_fields: dict[str, str],
    webhook_secret: str,
    reason: str,
) -> None:
    settings.GITHUB_APP_WEBHOOK_SECRET = webhook_secret
    Connection.objects.filter(pk=review_job.repository.github_connection_id).update(
        **connection_fields
    )
    client.force_login(owner)
    response = client.post(
        f"/api/jobs/{review_job.pk}/triggers/{TriggerKind.GITHUB_PULL_REQUEST}/enabled",
        {"enabled": True},
        content_type="application/json",
    )
    assert response.status_code == 409
    assert reason in response.json()["detail"]
    assert not JobTrigger.objects.exists()
