import hashlib
import hmac
import json
import time
from datetime import timedelta
from unittest.mock import Mock

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractUser
from django.db import connection as database
from django.test import Client
from django.utils import timezone

from secondshift.connections.execution import choose_execution
from secondshift.connections.models import Connection
from secondshift.jobs.models import JOB_REMOVED, CapabilityRequest, Job
from secondshift.repositories.models import Repository
from secondshift.runs.constants import RunStart
from secondshift.runs.models import Run, Task
from secondshift.runs.services import start_run
from secondshift.triggers import services as trigger_services
from secondshift.triggers.filters import repeat_key
from secondshift.triggers.models import JobTrigger, TriggerEvent
from secondshift.triggers.verification import SIGNATURE_HEADER, TIMESTAMP_HEADER
from secondshift.workspaces.dao import create_workspace
from secondshift.workspaces.models import WorkspaceMembership

ALERT = {"status": "firing", "alerts": [{"fingerprint": "abc"}]}


@pytest.fixture
def owner(db: object) -> AbstractUser:
    return get_user_model().objects.create_user(username="owner")


@pytest.fixture
def job(owner: AbstractUser) -> Job:
    workspace = create_workspace(name="Test", slug="test", owner=owner)
    repository = Repository.objects.create(
        workspace=workspace,
        full_name="example/project",
        enabled=True,
        config_sha="abc123",
    )
    model = Connection.objects.create(
        workspace=workspace,
        provider=Connection.Provider.ANTHROPIC,
        kind=Connection.Kind.MODEL,
        display_name="Anthropic",
        status=Connection.Status.CONNECTED,
        allowed_models=["claude-opus-5-5"],
        default_model="claude-opus-5-5",
    )
    choose_execution(model.workspace, model=model)
    return Job.objects.create(
        workspace=workspace,
        repository=repository,
        key="triage",
        name="Triage",
        skill_path=".agents/skills/triage/SKILL.md",
        config_hash="hash",
        triggers=["webhook"],
    )


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    started: list[int] = []
    monkeypatch.setattr(
        "secondshift.runs.services.enqueue_run", lambda run: started.append(run.pk)
    )
    return started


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


def test_second_request_while_a_run_is_active_is_refused(
    client: Client, owner: AbstractUser, job: Job, queued: list[int]
) -> None:
    change = turn_on(client, owner, job)
    first = send(client, path_of(change), str(change["secret"])).json()

    response = send(client, path_of(change), str(change["secret"]))

    assert response.status_code == 409
    assert f"Run #{first['run_id']}" in response.json()["detail"]
    assert len(queued) == 1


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
    assert sorted(outcomes) == ["refused", "refused", "refused", "started"]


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
    member = get_user_model().objects.create_user(username="member")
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
    stranger = get_user_model().objects.create_user(username="stranger")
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
    assert other.status_code == 409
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
        raced.append(start_run(job, RunStart.WEBHOOK, b"{}", key))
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
    member = get_user_model().objects.create_user(username="member")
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
