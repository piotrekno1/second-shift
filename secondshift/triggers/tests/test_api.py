import hashlib
import hmac
import json
import time
from collections.abc import Callable
from datetime import timedelta
from unittest.mock import Mock

import pytest
from django.conf import LazySettings
from django.contrib.auth.models import AbstractUser
from django.db import connection as database
from django.test import Client
from django.utils import timezone

from secondshift.connections.tests.factories import connect_model
from secondshift.jobs.models import JOB_REMOVED, CapabilityRequest, Job
from secondshift.jobs.tests.factories import make_job
from secondshift.repositories.models import Repository
from secondshift.repositories.tests.factories import make_repository
from secondshift.runs.artifacts import artifact_storage
from secondshift.runs.constants import RunStart
from secondshift.runs.inputs import RunRequest
from secondshift.runs.models import Run, Task
from secondshift.runs.orchestration.dispatch import recover_unqueued_runs
from secondshift.runs.services import start_run
from secondshift.triggers import services as trigger_services
from secondshift.triggers import waiting
from secondshift.triggers.filters import repeat_key
from secondshift.triggers.models import JobTrigger, TriggerEvent
from secondshift.triggers.verification import SIGNATURE_HEADER, TIMESTAMP_HEADER
from secondshift.triggers.waiting import start_waiting_requests
from secondshift.workspaces.dao import create_workspace
from secondshift.workspaces.models import WorkspaceMembership
from secondshift.workspaces.tests.factories import make_user

QUEUE_WORKFLOW = "secondshift.runs.orchestration.dispatch.queue_workflow"
ALERT = {"status": "firing", "alerts": [{"fingerprint": "abc"}]}


@pytest.fixture
def owner(db: object) -> AbstractUser:
    return make_user()


@pytest.fixture
def job(owner: AbstractUser) -> Job:
    workspace = create_workspace(name="Test", slug="test", owner=owner)
    repository = make_repository(workspace, enabled=True, config_sha="abc123")
    connect_model(workspace)
    return make_job(repository, "triage", triggers=["webhook"])


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    started: list[int] = []
    monkeypatch.setattr(
        "secondshift.runs.services.enqueue_run", lambda run: started.append(run.pk)
    )
    return started


@pytest.fixture
def handed_off(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The runs the worker gave the execution queue."""
    runs: list[int] = []

    def queue_workflow(run: Run) -> str:
        runs.append(run.pk)
        return f"workflow-{run.pk}"

    monkeypatch.setattr(QUEUE_WORKFLOW, queue_workflow)
    return runs


def outcomes(job: Job) -> list[str]:
    """What happened to each request, in the order they arrived."""
    events = TriggerEvent.objects.filter(trigger__job=job).order_by("pk")
    return list(events.values_list("outcome", flat=True))


def turn_on(client: Client, owner: AbstractUser, job: Job) -> dict[str, object]:
    client.force_login(owner)
    response = client.post(
        f"/api/jobs/{job.pk}/triggers/webhook/enabled",
        {"enabled": True},
        content_type="application/json",
    )
    assert response.status_code == 200, response.content
    client.logout()
    return response.json()


def path_of(change: dict[str, object]) -> str:
    url = str(change["trigger"]["url"])  # type: ignore[index]
    return url[url.index("/api/") :]


def send(client: Client, path: str, secret: str | None, body: object = ALERT) -> object:
    headers = {"Authorization": f"Bearer {secret}"} if secret else {}
    return client.post(
        path, json.dumps(body), content_type="application/json", headers=headers
    )


def test_turning_a_trigger_on_shows_its_secret_once(
    client: Client, owner: AbstractUser, job: Job
) -> None:
    change = turn_on(client, owner, job)

    secret = str(change["secret"])
    assert secret.startswith("sst_")
    client.force_login(owner)
    listed = client.get(f"/api/jobs/{job.pk}/triggers").json()
    assert listed[0]["enabled"] is True
    assert listed[0]["url"] == change["trigger"]["url"]  # type: ignore[index]
    assert secret not in json.dumps(listed)
    with database.cursor() as cursor:
        cursor.execute("SELECT secret FROM triggers_jobtrigger")
        assert secret not in cursor.fetchone()[0]
    # The URL holds a random id, not the job's.
    assert path_of(change) == f"/api/triggers/{JobTrigger.objects.get().public_id}"


def test_webhook_starts_one_run(
    client: Client, owner: AbstractUser, job: Job, queued: list[int]
) -> None:
    change = turn_on(client, owner, job)

    response = send(client, path_of(change), str(change["secret"]))

    assert response.status_code == 202
    run = Run.objects.get(pk=response.json()["run_id"])
    assert run.started_by == "webhook"
    assert queued == [run.pk]
    event = TriggerEvent.objects.get()
    assert (event.outcome, event.run_id) == ("started", run.pk)
    assert run.input_snapshot["payload"]["size_bytes"] == len(json.dumps(ALERT))


def test_signed_request_starts_a_run(
    client: Client, owner: AbstractUser, job: Job, queued: list[int]
) -> None:
    change = turn_on(client, owner, job)
    body = json.dumps(ALERT).encode()
    timestamp = str(int(time.time()))
    signature = hmac.new(
        str(change["secret"]).encode(), f"{timestamp}:".encode() + body, hashlib.sha256
    ).hexdigest()

    response = client.post(
        path_of(change),
        body,
        content_type="application/json",
        headers={
            SIGNATURE_HEADER: signature,
            TIMESTAMP_HEADER: timestamp,
        },
    )

    assert response.status_code == 202


@pytest.mark.parametrize("secret", [None, "sst_wrong"])
def test_missing_or_wrong_token_is_refused(
    client: Client, owner: AbstractUser, job: Job, queued: list[int], secret: str | None
) -> None:
    change = turn_on(client, owner, job)

    response = send(client, path_of(change), secret)

    assert response.status_code == 401
    assert queued == []
    assert TriggerEvent.objects.get().outcome == "refused"


def test_unknown_trigger_is_not_found(client: Client, job: Job) -> None:
    assert send(client, "/api/triggers/nothing-here", "sst_x").status_code == 404


def test_turned_off_trigger_is_refused(
    client: Client, owner: AbstractUser, job: Job, queued: list[int]
) -> None:
    change = turn_on(client, owner, job)
    client.force_login(owner)
    client.post(
        f"/api/jobs/{job.pk}/triggers/webhook/enabled",
        {"enabled": False},
        content_type="application/json",
    )
    client.logout()

    response = send(client, path_of(change), str(change["secret"]))

    assert response.status_code == 409
    assert response.json()["detail"] == "This trigger is turned off."
    assert queued == []


def test_rotating_the_secret_refuses_the_old_one(
    client: Client, owner: AbstractUser, job: Job, queued: list[int]
) -> None:
    change = turn_on(client, owner, job)
    client.force_login(owner)
    rotated = client.post(f"/api/jobs/{job.pk}/triggers/webhook/rotate").json()
    client.logout()

    assert rotated["secret"] != change["secret"]
    assert rotated["trigger"]["url"] == change["trigger"]["url"]  # type: ignore[index]
    assert send(client, path_of(change), str(change["secret"])).status_code == 401
    assert send(client, path_of(change), rotated["secret"]).status_code == 202


def test_job_that_is_not_ready_refuses_with_the_reason(
    client: Client, owner: AbstractUser, job: Job, queued: list[int]
) -> None:
    CapabilityRequest.objects.create(
        job=job,
        binding="grafana",
        kind=CapabilityRequest.Kind.MCP,
        requested_tools=["query_prometheus"],
    )
    change = turn_on(client, owner, job)

    response = send(client, path_of(change), str(change["secret"]))

    assert response.status_code == 409
    assert "grafana waits for an owner's approval" in response.json()["detail"]
    assert "grafana" in TriggerEvent.objects.get().reason
    assert queued == []


def test_request_during_a_run_waits_and_the_newest_one_starts_next(
    client: Client,
    owner: AbstractUser,
    job: Job,
    queued: list[int],
    handed_off: list[int],
) -> None:
    change = turn_on(client, owner, job)
    first = send(client, path_of(change), str(change["secret"])).json()

    response = send(client, path_of(change), str(change["secret"]))

    assert response.status_code == 202
    assert response.json() == {
        "detail": "Waiting until the job is free.",
        "run_id": None,
    }
    newest = {"status": "newest"}
    assert send(client, path_of(change), str(change["secret"]), newest).status_code == (
        202
    )
    assert outcomes(job) == ["started", "superseded", "waiting"]
    assert start_waiting_requests() == 0

    finish(first["run_id"], timedelta())
    assert start_waiting_requests() == 1
    assert start_waiting_requests() == 0

    assert outcomes(job) == ["started", "superseded", "started"]
    run = job.runs.order_by("-pk")[0]
    assert run.started_by == RunStart.WEBHOOK
    assert run.inputs.payload is not None
    with artifact_storage().open(run.inputs.payload.path) as stored:
        assert json.load(stored) == newest
    event = TriggerEvent.objects.get(run=run)
    assert (event.subject, event.repeat_key, event.body) == ("", "", None)
    assert handed_off == [run.pk]


def test_trigger_the_configuration_dropped_is_refused(
    client: Client, owner: AbstractUser, job: Job, queued: list[int]
) -> None:
    change = turn_on(client, owner, job)
    Job.objects.filter(pk=job.pk).update(triggers=[])

    response = send(client, path_of(change), str(change["secret"]))

    assert response.status_code == 409
    assert "no longer names" in response.json()["detail"]


def test_a_job_removed_from_the_manifest_is_refused(
    client: Client, owner: AbstractUser, job: Job, queued: list[int]
) -> None:
    change = turn_on(client, owner, job)
    Job.objects.filter(pk=job.pk).update(removed_at=timezone.now())

    response = send(client, path_of(change), str(change["secret"]))

    assert response.status_code == 409
    assert response.json()["detail"] == JOB_REMOVED
    assert queued == []


def test_disabled_repository_is_refused(
    client: Client, owner: AbstractUser, job: Job, queued: list[int]
) -> None:
    change = turn_on(client, owner, job)
    Repository.objects.filter(pk=job.repository_id).update(enabled=False)

    response = send(client, path_of(change), str(change["secret"]))

    assert response.status_code == 409
    assert queued == []


def test_large_body_is_refused(
    client: Client, owner: AbstractUser, job: Job, queued: list[int], settings
) -> None:
    settings.TRIGGER_MAX_BODY_BYTES = 100
    change = turn_on(client, owner, job)

    response = send(client, path_of(change), str(change["secret"]), {"a": "x" * 200})

    assert response.status_code == 413
    assert queued == []


def test_only_the_newest_events_of_each_outcome_are_kept(
    client: Client, owner: AbstractUser, job: Job, queued: list[int], settings
) -> None:
    settings.TRIGGER_EVENTS_KEPT = 3
    change = turn_on(client, owner, job)
    secret = str(change["secret"])
    send(client, path_of(change), secret)

    for _ in range(5):
        send(client, path_of(change), secret)

    outcomes = list(TriggerEvent.objects.values_list("outcome", flat=True))
    assert sorted(outcomes) == ["started", *["superseded"] * 3, "waiting"]


def test_failed_sign_ins_are_recorded_once_a_minute(
    client: Client, owner: AbstractUser, job: Job
) -> None:
    change = turn_on(client, owner, job)

    for _ in range(5):
        assert send(client, path_of(change), "sst_wrong").status_code == 401

    assert TriggerEvent.objects.count() == 1


def test_configuration_must_name_the_trigger(
    client: Client, owner: AbstractUser, job: Job
) -> None:
    Job.objects.filter(pk=job.pk).update(triggers=[])
    client.force_login(owner)

    response = client.post(
        f"/api/jobs/{job.pk}/triggers/webhook/enabled",
        {"enabled": True},
        content_type="application/json",
    )

    assert response.status_code == 409
    assert "triggers: [webhook]" in response.json()["detail"]
    assert not JobTrigger.objects.exists()


def test_members_cannot_manage_triggers(client: Client, job: Job) -> None:
    member = make_user("member")
    WorkspaceMembership.objects.create(
        workspace=job.workspace, user=member, role=WorkspaceMembership.Role.MEMBER
    )
    client.force_login(member)

    response = client.post(
        f"/api/jobs/{job.pk}/triggers/webhook/enabled",
        {"enabled": True},
        content_type="application/json",
    )

    assert response.status_code == 403
    assert not JobTrigger.objects.exists()


def test_another_workspace_cannot_see_or_change_triggers(
    client: Client, owner: AbstractUser, job: Job
) -> None:
    turn_on(client, owner, job)
    stranger = make_user("stranger")
    create_workspace(name="Other", slug="other", owner=stranger)
    client.force_login(stranger)

    assert client.get(f"/api/jobs/{job.pk}/triggers").status_code == 404
    assert client.post(f"/api/jobs/{job.pk}/triggers/webhook/rotate").status_code == 404


FIRING = {"status": "firing", "groupKey": "a", "alerts": [{"fingerprint": "x"}]}


def with_webhook(job: Job, **webhook: object) -> None:
    Job.objects.filter(pk=job.pk).update(webhook=webhook)


def finish(run_id: int, ago: timedelta) -> None:
    Run.objects.filter(pk=run_id).update(
        status=Run.Status.SUCCEEDED, finished_at=timezone.now() - ago
    )


def test_matching_skip_rule_is_ignored_with_200(
    client: Client, owner: AbstractUser, job: Job, queued: list[int]
) -> None:
    with_webhook(job, skip_when={"status": "resolved"})
    change = turn_on(client, owner, job)

    response = send(
        client, path_of(change), str(change["secret"]), {**FIRING, "status": "resolved"}
    )

    assert response.status_code == 200
    assert response.json()["detail"] == (
        "Skipped by the job's settings: status is resolved."
    )
    assert queued == []
    assert TriggerEvent.objects.get().outcome == "ignored"
    assert (
        send(client, path_of(change), str(change["secret"]), FIRING).status_code == 202
    )


def test_repeat_of_a_running_event_is_ignored(
    client: Client, owner: AbstractUser, job: Job, queued: list[int]
) -> None:
    with_webhook(job, repeat_key="groupKey")
    change = turn_on(client, owner, job)
    secret = str(change["secret"])
    first = send(client, path_of(change), secret, FIRING).json()

    for _ in range(19):
        response = send(client, path_of(change), secret, FIRING)
        assert response.status_code == 200
        assert f"started run #{first['run_id']}" in response.json()["detail"]

    assert len(queued) == 1
    other = send(client, path_of(change), secret, {**FIRING, "groupKey": "b"})
    assert other.status_code == 202
    task = Task.objects.get()
    assert task.runs.get().started_by == "webhook"
    assert task.submitted_by is None
    assert Run.objects.get(pk=first["run_id"]).task_id == task.pk


def test_webhook_can_retry_the_same_event_after_enqueue_failure(
    client: Client,
    owner: AbstractUser,
    job: Job,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_webhook(job, repeat_key="groupKey")
    change = turn_on(client, owner, job)
    JobTrigger.objects.filter(job=job).update(max_runs_per_hour=1)
    path, secret = path_of(change), str(change["secret"])
    queue = Mock()
    queue.enqueue.side_effect = OSError("Queue unavailable")
    monkeypatch.setattr(
        "secondshift.runs.orchestration.dispatch.new_dbos_client", lambda: queue
    )

    response = send(client, path, secret, FIRING)

    assert response.status_code == 503
    assert int(response["Retry-After"]) > 0
    failed = job.runs.get()
    assert failed.status == Run.Status.FAILED
    event = TriggerEvent.objects.get()
    assert event.outcome == TriggerEvent.Outcome.REFUSED
    assert event.run_id == failed.pk
    assert event.reason == "The run could not be queued."
    assert response.json() == {"detail": event.reason, "run_id": failed.pk}

    queue.enqueue.side_effect = None
    queue.enqueue.return_value.get_workflow_id.return_value = "recovered-workflow"
    retry = send(client, path, secret, FIRING)

    assert retry.status_code == 202
    assert "Retry-After" not in retry
    started = TriggerEvent.objects.get(outcome=TriggerEvent.Outcome.STARTED)
    assert started.run_id == retry.json()["run_id"] != failed.pk
    assert started.run.dbos_workflow_id == "recovered-workflow"


@pytest.mark.parametrize(
    ("ago", "status"), [(timedelta(minutes=50), 200), (timedelta(minutes=70), 202)]
)
def test_repeat_is_ignored_only_within_the_window(
    client: Client,
    owner: AbstractUser,
    job: Job,
    queued: list[int],
    ago: timedelta,
    status: int,
) -> None:
    with_webhook(job, repeat_key="groupKey", repeat_window="1h")
    change = turn_on(client, owner, job)
    secret = str(change["secret"])
    finish(send(client, path_of(change), secret, FIRING).json()["run_id"], ago)

    assert send(client, path_of(change), secret, FIRING).status_code == status


def test_body_without_the_repeat_key_is_not_collapsed(
    client: Client, owner: AbstractUser, job: Job, queued: list[int]
) -> None:
    with_webhook(job, repeat_key="groupKey")
    change = turn_on(client, owner, job)
    secret = str(change["secret"])
    finish(send(client, path_of(change), secret, ALERT).json()["run_id"], timedelta())

    assert send(client, path_of(change), secret, ALERT).status_code == 202


def test_hourly_cap_refuses_and_records(
    client: Client, owner: AbstractUser, job: Job, queued: list[int], settings
) -> None:
    settings.TRIGGER_MAX_RUNS_PER_HOUR = 2
    change = turn_on(client, owner, job)
    secret = str(change["secret"])
    for key in ("a", "b"):
        run_id = send(client, path_of(change), secret, {"groupKey": key}).json()[
            "run_id"
        ]
        finish(run_id, timedelta())

    response = send(client, path_of(change), secret, {"groupKey": "c"})

    assert response.status_code == 429
    assert response.json()["detail"] == (
        "This trigger already started 2 runs in the last hour."
    )
    assert TriggerEvent.objects.filter(outcome="refused").count() == 1


def race_for_the_lock(
    monkeypatch: pytest.MonkeyPatch, job: Job, key: str | None
) -> list[Run]:
    """Start and finish another webhook run before a request takes the job lock.

    The request has already passed the checks made before the lock, as it
    would when two deliveries overlap.
    """
    raced: list[Run] = []

    def late_start(*args: object, **kwargs: object) -> Run:
        raced.append(start_run(job, RunStart.WEBHOOK, RunRequest(b"{}", key)))
        finish(raced[0].pk, timedelta())
        return start_run(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(trigger_services, "start_run", late_start)
    return raced


def test_a_repeat_that_finished_while_waiting_for_the_lock_is_ignored(
    client: Client,
    owner: AbstractUser,
    job: Job,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with_webhook(job, repeat_key="groupKey")
    change = turn_on(client, owner, job)
    raced = race_for_the_lock(monkeypatch, job, repeat_key(FIRING, "groupKey"))

    response = send(client, path_of(change), str(change["secret"]), FIRING)

    assert response.status_code == 200
    assert response.json()["detail"] == (
        f"Repeat of the event that started run #{raced[0].pk}."
    )
    assert list(job.runs.all()) == raced
    assert TriggerEvent.objects.get().outcome == TriggerEvent.Outcome.IGNORED


def test_the_hourly_cap_counts_a_run_that_finished_while_waiting_for_the_lock(
    client: Client,
    owner: AbstractUser,
    job: Job,
    queued: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    change = turn_on(client, owner, job)
    JobTrigger.objects.filter(job=job).update(max_runs_per_hour=1)
    raced = race_for_the_lock(monkeypatch, job, None)

    response = send(client, path_of(change), str(change["secret"]), FIRING)

    assert response.status_code == 429
    assert response.json()["detail"] == (
        "This trigger already started 1 run in the last hour."
    )
    assert list(job.runs.all()) == raced
    assert TriggerEvent.objects.get().outcome == TriggerEvent.Outcome.REFUSED


def set_cap(client: Client, job: Job, value: int | None) -> object:
    return client.post(
        f"/api/jobs/{job.pk}/triggers/webhook/limit",
        {"runs_per_hour": value},
        content_type="application/json",
    )


def test_owner_sets_the_hourly_cap_up_to_the_ceiling(
    client: Client, owner: AbstractUser, job: Job, queued: list[int], settings
) -> None:
    settings.TRIGGER_MAX_RUNS_PER_HOUR_CEILING = 5
    change = turn_on(client, owner, job)
    client.force_login(owner)

    assert set_cap(client, job, 6).status_code == 409
    response = set_cap(client, job, 1)
    assert response.status_code == 200
    assert (
        response.json()["runs_per_hour"],
        response.json()["custom_runs_per_hour"],
    ) == (1, 1)

    client.logout()
    secret = str(change["secret"])
    finish(send(client, path_of(change), secret).json()["run_id"], timedelta())
    capped = send(client, path_of(change), secret)
    assert capped.status_code == 429
    assert capped.json()["detail"].endswith("started 1 run in the last hour.")

    client.force_login(owner)
    reset = set_cap(client, job, None).json()
    # The default of 10 is above this server's ceiling of 5.
    assert (reset["runs_per_hour"], reset["custom_runs_per_hour"]) == (5, None)


def test_members_cannot_change_the_hourly_cap(
    client: Client, owner: AbstractUser, job: Job
) -> None:
    turn_on(client, owner, job)
    member = make_user("member")
    WorkspaceMembership.objects.create(
        workspace=job.workspace, user=member, role=WorkspaceMembership.Role.MEMBER
    )
    client.force_login(member)

    assert set_cap(client, job, 1).status_code == 403
    assert JobTrigger.objects.get().max_runs_per_hour is None


def test_trigger_shows_the_repository_settings(
    client: Client, owner: AbstractUser, job: Job
) -> None:
    with_webhook(job, skip_when={"status": "resolved"}, repeat_key="groupKey")
    client.force_login(owner)

    trigger = client.get(f"/api/jobs/{job.pk}/triggers").json()[0]

    assert trigger["skip_when"] == {"status": "resolved"}
    assert (trigger["repeat_key"], trigger["repeat_window"]) == ("groupKey", "1h")


def test_lowering_the_ceiling_caps_an_owner_value(
    client: Client, owner: AbstractUser, job: Job, settings
) -> None:
    turn_on(client, owner, job)
    JobTrigger.objects.update(max_runs_per_hour=30)
    settings.TRIGGER_MAX_RUNS_PER_HOUR_CEILING = 5
    client.force_login(owner)

    trigger = client.get(f"/api/jobs/{job.pk}/triggers").json()[0]

    assert (trigger["runs_per_hour"], trigger["custom_runs_per_hour"]) == (5, 30)


def test_repeated_requests_share_one_row(
    client: Client, owner: AbstractUser, job: Job, queued: list[int]
) -> None:
    with_webhook(job, repeat_key="groupKey")
    change = turn_on(client, owner, job)
    secret = str(change["secret"])
    for _ in range(25):
        send(client, path_of(change), secret, FIRING)
    client.force_login(owner)

    events = client.get(f"/api/jobs/{job.pk}/triggers").json()[0]["events"]

    assert [(item["outcome"], item["count"]) for item in events] == [
        ("ignored", 24),
        ("started", 1),
    ]


def test_interleaved_repeats_of_several_events_still_fold(
    client: Client, owner: AbstractUser, job: Job, queued: list[int]
) -> None:
    with_webhook(job, repeat_key="groupKey")
    change = turn_on(client, owner, job)
    secret = str(change["secret"])
    first = send(client, path_of(change), secret, FIRING).json()["run_id"]
    finish(first, timedelta())
    second = send(client, path_of(change), secret, {**FIRING, "groupKey": "b"})
    finish(second.json()["run_id"], timedelta())
    for _ in range(10):
        send(client, path_of(change), secret, FIRING)
        send(client, path_of(change), secret, {**FIRING, "groupKey": "b"})
    client.force_login(owner)

    events = client.get(f"/api/jobs/{job.pk}/triggers").json()[0]["events"]

    assert [(item["outcome"], item["count"]) for item in events] == [
        ("ignored", 10),
        ("ignored", 10),
        ("started", 1),
        ("started", 1),
    ]


@pytest.fixture
def busy(
    client: Client, owner: AbstractUser, job: Job, queued: list[int]
) -> Callable[[str], object]:
    """A job with a webhook run going. Call it to send another event."""
    with_webhook(job, repeat_key="groupKey")
    change = turn_on(client, owner, job)

    def send_event(key: str) -> object:
        body = {**FIRING, "groupKey": key}
        return send(client, path_of(change), str(change["secret"]), body)

    assert send_event("first").status_code == 202
    return send_event


def free(job: Job) -> None:
    job.runs.filter(status__in=Run.ACTIVE_STATUSES).update(
        status=Run.Status.SUCCEEDED, finished_at=timezone.now()
    )


def test_different_events_wait_in_order_and_repeats_are_ignored(
    job: Job, busy: Callable[[str], object], handed_off: list[int]
) -> None:
    assert [busy(key).status_code for key in ("a", "b", "a")] == [202, 202, 200]
    assert outcomes(job) == ["started", "waiting", "waiting", "ignored"]

    for key in ("a", "b"):
        free(job)
        assert start_waiting_requests() == 1
        run = job.runs.order_by("-pk")[0]
        assert run.inputs.repeat_key == repeat_key({"groupKey": key}, "groupKey")
    free(job)
    assert start_waiting_requests() == 0


def test_a_new_request_goes_behind_the_waiting_ones(
    job: Job, busy: Callable[[str], object], handed_off: list[int]
) -> None:
    busy("a")
    free(job)

    assert busy("b").json()["run_id"] is None
    assert outcomes(job) == ["started", "waiting", "waiting"]


def test_a_full_queue_refuses(
    job: Job, busy: Callable[[str], object], settings: LazySettings
) -> None:
    settings.TRIGGER_MAX_WAITING = 1
    assert busy("a").status_code == 202
    refused = busy("b")
    assert refused.status_code == 409
    assert "already wait" in refused.json()["detail"]


def test_a_waiting_request_stays_until_the_hourly_cap_allows_it(
    job: Job, busy: Callable[[str], object], handed_off: list[int]
) -> None:
    busy("a")
    JobTrigger.objects.update(max_runs_per_hour=1)
    free(job)
    assert start_waiting_requests() == 0
    assert outcomes(job)[-1] == "waiting"

    job.runs.update(created_at=timezone.now() - timedelta(hours=2))
    assert start_waiting_requests() == 1


def test_turning_the_trigger_off_empties_its_queue(
    client: Client,
    owner: AbstractUser,
    job: Job,
    busy: Callable[[str], object],
    handed_off: list[int],
) -> None:
    busy("a")
    client.force_login(owner)
    for enabled in (False, True):
        response = client.post(
            f"/api/jobs/{job.pk}/triggers/webhook/enabled",
            {"enabled": enabled},
            content_type="application/json",
        )
        assert response.status_code == 200
    free(job)
    assert start_waiting_requests() == 0
    assert outcomes(job) == ["started", "refused"]


def test_waiting_requests_go_through_the_checks_again(
    job: Job, busy: Callable[[str], object], handed_off: list[int]
) -> None:
    busy("a")
    Job.objects.filter(pk=job.pk).update(triggers=[])
    free(job)
    assert start_waiting_requests() == 0
    assert "no longer names" in TriggerEvent.objects.get(outcome="refused").reason
    assert handed_off == []


def test_an_execution_queue_outage_does_not_lose_a_waiting_request(
    job: Job,
    busy: Callable[[str], object],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def queue_down(run: Run) -> str:
        raise ConnectionError("queue down")

    busy("a")
    free(job)
    monkeypatch.setattr(QUEUE_WORKFLOW, queue_down)
    start_waiting_requests()
    run = job.runs.order_by("-pk")[0]
    assert (run.status, run.dbos_workflow_id) == (Run.Status.QUEUED, "")

    monkeypatch.setattr(QUEUE_WORKFLOW, lambda run: f"workflow-{run.pk}")
    job.runs.filter(pk=run.pk).update(created_at=timezone.now() - timedelta(minutes=2))
    assert recover_unqueued_runs() == 1
    run.refresh_from_db()
    assert run.dbos_workflow_id == f"workflow-{run.pk}"


def test_a_crash_while_starting_keeps_the_request_waiting(
    job: Job,
    busy: Callable[[str], object],
    handed_off: list[int],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def crash(*args: object, **kwargs: object) -> None:
        raise RuntimeError("stopped")

    busy("a")
    free(job)
    with monkeypatch.context() as patched:
        patched.setattr(waiting, "settle", crash)
        assert start_waiting_requests() == 0
    assert job.runs.count() == 1
    assert outcomes(job)[-1] == "waiting"
    assert start_waiting_requests() == 1


def test_events_with_different_keys_run_side_by_side(
    client: Client, job: Job, busy: Callable[[str], object], queued: list[int]
) -> None:
    Job.objects.filter(pk=job.pk).update(max_parallel_runs=2)
    assert busy("a").json()["run_id"] == queued[1]
    assert busy("first").status_code == 200
    assert busy("b").json()["run_id"] is None


def test_requests_without_a_key_run_one_at_a_time(
    client: Client, owner: AbstractUser, job: Job, queued: list[int]
) -> None:
    Job.objects.filter(pk=job.pk).update(max_parallel_runs=2)
    change = turn_on(client, owner, job)
    for _ in range(2):
        send(client, path_of(change), str(change["secret"]))
    assert outcomes(job) == ["started", "waiting"]
    assert len(queued) == 1
