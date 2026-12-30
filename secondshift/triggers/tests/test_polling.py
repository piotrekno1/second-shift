import hashlib
import hmac
import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import httpx
import pytest
from django.conf import LazySettings
from django.contrib.auth.models import AbstractUser
from django.test import Client
from django.utils import timezone

from secondshift.connections.models import Connection
from secondshift.connections.tests.factories import connect_model
from secondshift.github import rest
from secondshift.github.tests.factories import configure_app
from secondshift.github.webhooks import GitHubPullRequest
from secondshift.jobs.manifest import TriggerKind
from secondshift.jobs.models import Job
from secondshift.jobs.tests.factories import make_job
from secondshift.repositories.tests.factories import make_repository
from secondshift.runs.models import Run, RunDelivery
from secondshift.runs.services import start_manual_run
from secondshift.triggers.models import JobTrigger, TriggerEvent
from secondshift.triggers.polling import ALREADY_OPEN, find_pull_requests
from secondshift.triggers.waiting import start_waiting_requests
from secondshift.workspaces.tests.factories import make_user, make_workspace

SECRET = "github-test-secret"


class FakeGitHub:
    """Answers for one repository, from the open pull requests set here."""

    def __init__(self) -> None:
        self.pulls: dict[int, dict[str, Any]] = {}
        self.failure: httpx.Response | None = None
        self.listed = 0

    def open(self, number: int, letter: str, **changes: Any) -> dict[str, Any]:
        minute = len(self.pulls) + self.listed
        self.pulls[number] = {
            "number": number,
            "user": {"login": "contributor"},
            "draft": False,
            "state": "open",
            "updated_at": f"2026-12-21T10:{minute:02}:00Z",
            "base": {"ref": "main", "repo": {"id": 123}, "sha": "a" * 40},
            "head": {"ref": "work", "repo": {"id": 123}, "sha": letter * 40},
            "title": "Raise the price",
            "body": "Costs went up.",
            **changes,
        }
        return self.pulls[number]

    def answer(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/repositories/123":
            return httpx.Response(200, json={"id": 123, "full_name": "example/project"})
        assert request.url.path == "/repos/example/project/pulls"
        assert dict(request.url.params)["base"] == "main"
        self.listed += 1
        return self.failure or httpx.Response(200, json=list(self.pulls.values()))


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> FakeGitHub:
    fake = FakeGitHub()
    monkeypatch.setattr(
        rest,
        "client",
        lambda: httpx.Client(transport=httpx.MockTransport(fake.answer)),
    )
    return fake


@pytest.fixture(autouse=True)
def handed_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "secondshift.runs.orchestration.dispatch.queue_workflow",
        lambda run: f"workflow-{run.pk}",
    )


@pytest.fixture
def owner(db: object) -> AbstractUser:
    return make_user()


@pytest.fixture
def job(owner: AbstractUser) -> Job:
    """A review job of a repository added with a personal access token."""
    workspace = make_workspace(owner=owner)
    connection = Connection.objects.create(
        workspace=workspace,
        provider=Connection.Provider.GITHUB,
        kind=Connection.Kind.SOURCE,
        auth_strategy=Connection.AuthStrategy.API_KEY,
        status=Connection.Status.CONNECTED,
        access_token="github-token",
    )
    repository = make_repository(
        workspace,
        enabled=True,
        external_id="123",
        config_sha="c" * 40,
        github_connection=connection,
    )
    connect_model(workspace)
    return make_job(repository, triggers=[TriggerKind.GITHUB_PULL_REQUEST])


@pytest.fixture
def watched(job: Job, github: FakeGitHub) -> Job:
    """The job after its first look, which found nothing open."""
    assert find_pull_requests() == 0
    return job


def reviewed() -> list[str | None]:
    return [run.inputs.repeat_key for run in Run.objects.order_by("pk")]


def key(number: int, letter: str) -> str:
    return f"pull/{number}@{letter * 40}"


def finish_all() -> None:
    Run.objects.filter(status__in=Run.ACTIVE_STATUSES).update(
        status=Run.Status.SUCCEEDED, finished_at=timezone.now()
    )


def shown(client: Client, owner: AbstractUser, job: Job) -> dict[str, Any]:
    client.force_login(owner)
    [trigger] = client.get(f"/api/jobs/{job.pk}/triggers").json()
    return trigger


def test_pull_requests_open_at_the_first_look_wait_for_a_push(
    client: Client, owner: AbstractUser, job: Job, github: FakeGitHub
) -> None:
    github.open(7, "1")
    github.open(8, "2")
    assert find_pull_requests() == 0
    assert find_pull_requests() == 0
    trigger = shown(client, owner, job)
    assert (trigger["problem"], trigger["checked_every_seconds"]) == (None, 300)
    assert [event["reason"] for event in trigger["events"]] == [ALREADY_OPEN]

    github.open(8, "3")
    assert find_pull_requests() == 1
    assert reviewed() == [key(8, "3")]


def test_a_new_commit_starts_one_run_even_after_a_restart(
    watched: Job, github: FakeGitHub
) -> None:
    github.open(7, "1")
    assert find_pull_requests() == 1
    finish_all()
    assert find_pull_requests() == 0
    # A worker that stopped before it saved the commit finds the run instead.
    JobTrigger.objects.update(seen_commits={})
    assert find_pull_requests() == 0
    assert reviewed() == [key(7, "1")]


def test_a_push_replaces_the_review_of_the_commit_before_it(
    watched: Job, github: FakeGitHub
) -> None:
    github.open(7, "1")
    assert find_pull_requests() == 1
    # Of several pushes between two looks, only the last one is seen.
    github.open(7, "2")
    github.open(7, "3")
    find_pull_requests()
    assert Run.objects.get().status == Run.Status.CANCELED
    start_waiting_requests()
    assert reviewed() == [key(7, "1"), key(7, "3")]


@pytest.mark.parametrize(
    "changes",
    [
        {"draft": True},
        {"head": {"ref": "work", "repo": {"id": 999}, "sha": "1" * 40}},
        {"head": {"ref": "work", "repo": None, "sha": "1" * 40}},
    ],
)
def test_drafts_and_forks_are_not_reviewed(
    watched: Job, github: FakeGitHub, changes: dict[str, Any]
) -> None:
    github.open(7, "1", **changes)
    assert find_pull_requests() == 0
    assert reviewed() == []

    github.open(7, "1")
    assert find_pull_requests() == 1


def test_a_closed_pull_request_loses_its_waiting_review(
    watched: Job, github: FakeGitHub
) -> None:
    github.open(7, "1")
    github.open(8, "2")
    assert find_pull_requests() == 1
    assert TriggerEvent.objects.filter(outcome="waiting").count() == 1
    del github.pulls[8]
    find_pull_requests()
    assert not TriggerEvent.objects.filter(outcome="waiting").exists()
    finish_all()
    start_waiting_requests()
    assert reviewed() == [key(7, "1")]


def test_a_paused_job_does_not_catch_up_when_it_resumes(
    watched: Job, github: FakeGitHub
) -> None:
    Job.objects.update(enabled=False)
    github.open(7, "1")
    assert find_pull_requests() == 0
    Job.objects.update(enabled=True)
    assert find_pull_requests() == 0
    github.open(7, "2")
    assert find_pull_requests() == 1


def test_a_run_that_could_not_be_queued_is_tried_again(
    watched: Job, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    def queue_down(run: Run) -> str:
        raise ConnectionError("queue down")

    github.open(7, "1")
    queue = "secondshift.runs.orchestration.dispatch.queue_workflow"
    monkeypatch.setattr(queue, queue_down)
    assert find_pull_requests() == 0
    monkeypatch.setattr(queue, lambda run: f"workflow-{run.pk}")
    assert find_pull_requests() == 1


def test_a_listing_that_is_cut_short_changes_nothing(
    watched: Job, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    github.open(7, "1")
    github.open(8, "2")
    assert find_pull_requests() == 1
    # Full pages up to the last one allowed, so there may be more.
    monkeypatch.setattr("secondshift.github.pulls.PAGE_SIZE", 1)
    monkeypatch.setattr("secondshift.github.pulls.MAX_PAGES", 1)
    del github.pulls[8]
    assert find_pull_requests() == 0
    assert TriggerEvent.objects.filter(outcome="waiting").count() == 1
    assert "too many" in JobTrigger.objects.get().check_error


def expire(connection: Connection, github: FakeGitHub) -> None:
    connection.expires_at = timezone.now() - timedelta(minutes=1)
    connection.save()


def answer_with(status: int, message: str) -> Callable[[Connection, FakeGitHub], None]:
    def fail(connection: Connection, github: FakeGitHub) -> None:
        github.failure = httpx.Response(status, json={"message": message})

    return fail


@pytest.mark.parametrize(
    ("fail", "reason"),
    [
        (
            answer_with(403, "Resource not accessible by personal access token"),
            "needs read access to Pull requests",
        ),
        (answer_with(403, "API rate limit exceeded for user."), "rate limit"),
        (expire, "token expired"),
    ],
)
def test_the_job_page_says_why_github_could_not_be_read(
    client: Client,
    owner: AbstractUser,
    watched: Job,
    github: FakeGitHub,
    fail: Callable[[Connection, FakeGitHub], None],
    reason: str,
) -> None:
    connection = watched.repository.github_connection
    assert connection is not None
    fail(connection, github)
    github.open(7, "1")
    assert find_pull_requests() == 0
    assert reason in shown(client, owner, watched)["problem"]

    # Once it works again, the pull request opened meanwhile is reviewed.
    github.failure = None
    connection.expires_at = None
    connection.save()
    assert find_pull_requests() == 1
    assert shown(client, owner, watched)["problem"] is None


def test_an_app_without_a_webhook_is_polled_and_shares_commits_with_events(
    client: Client,
    watched: Job,
    github: FakeGitHub,
    settings: LazySettings,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    Connection.objects.filter(pk=watched.repository.github_connection_id).update(
        auth_strategy=Connection.AuthStrategy.MANAGED, external_account_id="42"
    )
    monkeypatch.setattr(
        "secondshift.github.app.installation_token", lambda *args: "app-token"
    )
    configure_app(settings, slug="secondshift-review", webhook_secret="")
    github.open(6, "9", user={"login": "secondshift-review[bot]"})
    pull_request = github.open(7, "1")
    assert find_pull_requests() == 1
    finish_all()

    configure_app(settings, slug="secondshift-review", webhook_secret=SECRET)
    looks = github.listed
    assert find_pull_requests() == 0
    assert github.listed == looks

    event = {
        "action": "opened",
        "installation": {"id": 42},
        "repository": {"id": 123},
        "sender": {"login": "contributor"},
        "number": 7,
        "pull_request": pull_request,
    }
    body = json.dumps(event).encode()
    digest = hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    response = client.post(
        "/api/triggers/github",
        body,
        content_type="application/json",
        headers={
            "X-GitHub-Event": "pull_request",
            "X-Hub-Signature-256": f"sha256={digest}",
        },
    )
    assert response.status_code == 200, response.content
    assert reviewed() == [key(7, "1")]


def test_a_commit_found_at_the_hourly_cap_is_reviewed_later(
    watched: Job, github: FakeGitHub
) -> None:
    github.open(1, "1")
    assert find_pull_requests() == 1
    finish_all()
    JobTrigger.objects.update(max_runs_per_hour=1)

    github.open(2, "2")
    assert find_pull_requests() == 0
    assert find_pull_requests() == 0
    assert TriggerEvent.objects.filter(outcome="waiting").count() == 1
    assert start_waiting_requests() == 0

    Run.objects.update(created_at=timezone.now() - timedelta(hours=2))
    assert start_waiting_requests() == 1
    assert reviewed() == [key(1, "1"), key(2, "2")]


@pytest.mark.parametrize(
    ("posts", "comment", "again"),
    [(True, True, False), (True, False, True), (False, False, False)],
)
def test_a_review_someone_asked_for_counts_unless_it_was_not_posted(
    watched: Job,
    github: FakeGitHub,
    monkeypatch: pytest.MonkeyPatch,
    posts: bool,
    comment: bool,
    again: bool,
) -> None:
    Job.objects.filter(pk=watched.pk).update(comment_on_pull_request=posts)
    watched.refresh_from_db()
    opened = GitHubPullRequest.model_validate(github.open(7, "b"))
    monkeypatch.setattr(
        "secondshift.runs.services.read_pull_request", lambda *args: opened
    )
    start_manual_run(watched, pull_request=7, comment=comment)
    finish_all()

    assert find_pull_requests() == int(again)

    github.open(7, "c")
    finish_all()
    assert find_pull_requests() == 1


@pytest.mark.parametrize(
    ("status", "again"),
    [
        (RunDelivery.Status.PENDING, False),
        (RunDelivery.Status.RETRYING, False),
        (RunDelivery.Status.DELIVERED, False),
        (RunDelivery.Status.FAILED, True),
        (RunDelivery.Status.SKIPPED, True),
    ],
)
def test_a_review_that_was_not_posted_does_not_count(
    watched: Job,
    github: FakeGitHub,
    monkeypatch: pytest.MonkeyPatch,
    status: RunDelivery.Status,
    again: bool,
) -> None:
    Job.objects.filter(pk=watched.pk).update(comment_on_pull_request=True)
    watched.refresh_from_db()
    opened = GitHubPullRequest.model_validate(github.open(7, "b"))
    monkeypatch.setattr(
        "secondshift.runs.services.read_pull_request", lambda *args: opened
    )
    run = start_manual_run(watched, pull_request=7, comment=True)
    finish_all()
    # Only the comment decides, not the run's other deliveries.
    RunDelivery.objects.create(
        run=run,
        kind=RunDelivery.Kind.NOTIFICATION,
        status=RunDelivery.Status.FAILED,
    )
    comment = RunDelivery.objects.get(run=run, kind=RunDelivery.Kind.COMMENT)
    comment.status = status
    comment.save()

    assert find_pull_requests() == int(again)


def test_a_failed_review_someone_asked_for_does_not_count(
    watched: Job, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = GitHubPullRequest.model_validate(github.open(7, "b"))
    monkeypatch.setattr(
        "secondshift.runs.services.read_pull_request", lambda *args: opened
    )
    run = start_manual_run(watched, pull_request=7)
    Run.objects.filter(pk=run.pk).update(status=Run.Status.FAILED)

    assert find_pull_requests() == 1


@pytest.mark.parametrize("comment", [True, False])
def test_a_push_noticed_during_a_review_someone_asked_for(
    watched: Job, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch, comment: bool
) -> None:
    Job.objects.filter(pk=watched.pk).update(comment_on_pull_request=True)
    watched.refresh_from_db()
    opened = GitHubPullRequest.model_validate(github.open(7, "b"))
    monkeypatch.setattr(
        "secondshift.runs.services.read_pull_request", lambda *args: opened
    )
    run = start_manual_run(watched, pull_request=7, comment=comment)

    find_pull_requests()

    run.refresh_from_db()
    if comment:
        assert run.status in Run.ACTIVE_STATUSES
        assert not TriggerEvent.objects.filter(
            outcome=TriggerEvent.Outcome.WAITING
        ).exists()
    finish_all()
    assert start_waiting_requests() == int(not comment)


def test_a_waiting_review_is_dropped_once_someone_reviewed_its_commit(
    watched: Job, github: FakeGitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    opened = GitHubPullRequest.model_validate(github.open(7, "b"))
    monkeypatch.setattr(
        "secondshift.runs.services.read_pull_request", lambda *args: opened
    )
    JobTrigger.objects.update(max_runs_per_hour=1)
    github.open(8, "c")
    assert find_pull_requests() == 1
    finish_all()
    waiting = TriggerEvent.objects.get(outcome=TriggerEvent.Outcome.WAITING)
    assert waiting.repeat_key == key(8, "c")
    opened = GitHubPullRequest.model_validate(github.pulls[8])
    start_manual_run(watched, pull_request=8)
    finish_all()
    Run.objects.update(created_at=timezone.now() - timedelta(hours=2))

    assert start_waiting_requests() == 0

    waiting.refresh_from_db()
    assert waiting.outcome == TriggerEvent.Outcome.IGNORED
