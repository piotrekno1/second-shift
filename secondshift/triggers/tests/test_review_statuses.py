"""Showing a review as a commit status, from the queue to the posted comment."""

from datetime import timedelta
from typing import Any

import pytest
from django.conf import LazySettings
from django.test import Client
from django.utils import timezone

from secondshift.connections.models import Connection
from secondshift.github.errors import GitHubError
from secondshift.github.statuses import CommitStatus
from secondshift.github.webhooks import GitHubPullRequest
from secondshift.jobs.models import Job
from secondshift.repositories.github.access import GitHubAccess
from secondshift.repositories.models import Repository
from secondshift.runs.constants import RunStart
from secondshift.runs.dao import finish_delivery
from secondshift.runs.models import Run, RunDelivery
from secondshift.runs.services import start_run
from secondshift.runs.stopping import cancel_run
from secondshift.runs.transitions import finish_run, mark_running
from secondshift.triggers import review_statuses
from secondshift.triggers.github import pull_request_request
from secondshift.triggers.models import JobTrigger, ReviewStatus
from secondshift.triggers.review_statuses import post_review_statuses
from secondshift.triggers.tests.test_github import (  # noqa: F401
    HEAD_SHA,
    event,
    handed_off,
    owner,
    queued,
    review_job,
    review_trigger,
    revision,
    send,
)
from secondshift.triggers.waiting import start_waiting_requests

SECOND_SHA = "d" * 40


class GitHub:
    """The statuses each commit was given, in order."""

    def __init__(self) -> None:
        self.posted: list[tuple[str, str, str]] = []
        self.contexts: set[str] = set()
        self.urls: list[str] = []
        self.permissions: list[dict[str, str]] = []
        self.failure: str = ""
        self.refused_commit = ""
        self.tries = 0

    def access(
        self, repository: Repository, permissions: dict[str, str]
    ) -> GitHubAccess:
        self.permissions.append(permissions)
        return GitHubAccess(123, repository.full_name, "ghs_token", {})

    def post(
        self,
        token: str,
        full_name: str,
        commit_sha: str,
        context: str,
        status: CommitStatus,
    ) -> None:
        assert token == "ghs_token"
        self.tries += 1
        if self.failure:
            raise GitHubError(self.failure)
        if commit_sha == self.refused_commit:
            raise GitHubError("No commit found for SHA.")
        self.contexts.add(context)
        self.urls.append(status.url)
        self.posted.append((commit_sha, str(status.state), status.description))

    def news(self) -> list[tuple[str, str, str]]:
        """What the next pass posts."""
        before = len(self.posted)
        post_review_statuses()
        return self.posted[before:]


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch, settings: LazySettings) -> GitHub:
    settings.FRONTEND_URL = "https://shift.example.com"
    fake = GitHub()
    monkeypatch.setattr(review_statuses, "github_access", fake.access)
    monkeypatch.setattr(review_statuses, "post_status", fake.post)
    return fake


@pytest.fixture(autouse=True)
def commenting_job(review_job: Job, queued: list[int], handed_off: None) -> Job:  # noqa: F811
    review_job.comment_on_pull_request = True
    review_job.save(update_fields=["comment_on_pull_request"])
    Repository.objects.filter(pk=review_job.repository_id).update(
        allow_github_writes=True
    )
    return review_job


def only_run() -> Run:
    return Run.objects.get(status__in=Run.ACTIVE_STATUSES)


def finish(run: Run, status: str, delivery_status: str | None = None) -> RunDelivery:
    mark_running(run.pk, "workflow")
    finish_run(run.pk, status, "Done.")
    delivery = RunDelivery.objects.get(run=run)
    if delivery_status:
        finish_delivery(delivery, delivery_status, "Said so.")
    return delivery


def test_a_review_goes_from_waiting_to_posted(
    client: Client,
    review_trigger: JobTrigger,  # noqa: F811
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
) -> None:
    send(client, event)
    first = only_run()
    assert github.news() == [(HEAD_SHA, "pending", "Waiting to start")]
    assert github.news() == []
    mark_running(first.pk, "workflow")
    assert github.news() == [(HEAD_SHA, "pending", "Reviewing")]

    send(client, revision(event, 8, "d"))
    assert github.news() == [(SECOND_SHA, "pending", "Waiting for the job to be free")]

    delivery = finish(first, Run.Status.SUCCEEDED)
    assert github.news() == [(HEAD_SHA, "pending", "Posting the review")]
    finish_delivery(delivery, RunDelivery.Status.DELIVERED, "Commented on #7.")
    assert github.news() == [(HEAD_SHA, "success", "Review posted")]

    start_waiting_requests()
    second = only_run()
    assert github.news() == [(SECOND_SHA, "pending", "Waiting to start")]
    finish(second, Run.Status.SUCCEEDED, RunDelivery.Status.DELIVERED)
    assert github.news() == [(SECOND_SHA, "success", "Review posted")]
    assert github.news() == []

    # Only statuses, never code or pull requests.
    assert {tuple(item.items()) for item in github.permissions} == {
        (("statuses", "write"),)
    }
    [context] = github.contexts
    assert context == f"SecondShift / {review_trigger.job.key}"
    assert github.urls[0].endswith(f"/runs/{first.pk}")
    assert github.urls[2].endswith(f"/jobs/{review_trigger.job_id}")


def test_the_hourly_limit_is_named(
    client: Client,
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
    settings: LazySettings,
) -> None:
    settings.TRIGGER_MAX_RUNS_PER_HOUR = 1
    send(client, event)
    finish(only_run(), Run.Status.SUCCEEDED, RunDelivery.Status.DELIVERED)
    send(client, revision(event, 8, "d"))

    assert (SECOND_SHA, "pending", "Waiting: hourly limit reached") in github.news()


def test_missing_usage_is_named(
    client: Client,
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("secondshift.triggers.services.job_is_held", lambda job: True)
    monkeypatch.setattr(review_statuses, "job_is_held", lambda job: True)
    send(client, event)

    assert github.news() == [(HEAD_SHA, "pending", "Waiting for usage")]


@pytest.mark.parametrize("action", ["closed", "converted_to_draft"])
def test_a_pull_request_closed_while_it_waits_was_not_reviewed(
    client: Client,
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
    action: str,
) -> None:
    send(client, event)
    waiting = revision(event, 8, "d")
    send(client, waiting)
    github.news()

    send(client, {**waiting, "action": action})

    assert github.news() == [(SECOND_SHA, "error", "Not reviewed")]
    assert github.news() == []


@pytest.mark.parametrize(
    ("run_status", "delivery_status", "expected"),
    [
        (Run.Status.FAILED, None, "Review did not finish"),
        (
            Run.Status.SUCCEEDED,
            RunDelivery.Status.FAILED,
            "Review was not posted",
        ),
        (
            Run.Status.SUCCEEDED,
            RunDelivery.Status.SKIPPED,
            "Review was not posted",
        ),
    ],
)
def test_a_review_that_went_wrong_is_an_error(
    client: Client,
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
    run_status: str,
    delivery_status: str | None,
    expected: str,
) -> None:
    send(client, event)
    finish(only_run(), run_status, delivery_status)

    assert github.news() == [(HEAD_SHA, "error", expected)]


def test_a_new_commit_closes_the_status_of_the_one_before(
    client: Client,
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
) -> None:
    send(client, event)
    github.news()

    send(client, revision(event, 7, "d"))
    news = github.news()

    assert (HEAD_SHA, "error", "Review did not finish") in news
    assert [item[1] for item in news if item[0] == SECOND_SHA] == ["pending"]


def test_retrying_the_comment_turns_an_error_into_a_success(
    client: Client,
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
) -> None:
    send(client, event)
    delivery = finish(only_run(), Run.Status.SUCCEEDED, RunDelivery.Status.FAILED)
    github.news()

    finish_delivery(delivery, RunDelivery.Status.DELIVERED, "Commented on #7.")

    assert github.news() == [(HEAD_SHA, "success", "Review posted")]


def test_a_later_failed_run_keeps_the_posted_review(
    client: Client,
    review_job: Job,  # noqa: F811
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
) -> None:
    send(client, event)
    finish(only_run(), Run.Status.SUCCEEDED, RunDelivery.Status.DELIVERED)
    github.news()

    again = start_run(
        review_job,
        RunStart.MANUAL,
        pull_request_request(
            7, GitHubPullRequest.model_validate(event["pull_request"])
        ),
    )
    assert github.news() == [(HEAD_SHA, "pending", "Waiting to start")]
    cancel_run(again, "Stopped.")

    assert github.news() == [(HEAD_SHA, "success", "Review posted")]


def test_a_status_lost_before_it_was_saved_is_posted_again(
    client: Client,
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    send(client, event)
    with monkeypatch.context() as crashing:

        def post_and_crash(*args: Any) -> None:
            github.post(*args)
            raise RuntimeError("The worker stopped.")

        crashing.setattr(review_statuses, "post_status", post_and_crash)
        with pytest.raises(RuntimeError):
            post_review_statuses()

    assert github.news() == [(HEAD_SHA, "pending", "Waiting to start")]
    assert ReviewStatus.objects.count() == 1


def test_a_missing_permission_is_tried_again_later(
    client: Client,
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
) -> None:
    github.failure = "Resource not accessible by integration"
    send(client, event)
    assert github.news() == []
    assert github.news() == []
    assert github.tries == 1
    # The review itself goes on.
    finish(only_run(), Run.Status.SUCCEEDED, RunDelivery.Status.DELIVERED)

    github.failure = ""
    ReviewStatus.objects.update(retry_at=timezone.now() - timedelta(seconds=1))
    # Found by its own row, however long ago the run ended.
    RunDelivery.objects.update(updated_at=timezone.now() - timedelta(days=1))
    assert github.news() == [(HEAD_SHA, "success", "Review posted")]
    assert ReviewStatus.objects.get().retry_at is None


def test_it_gives_up_after_two_days_of_failures(
    client: Client,
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
) -> None:
    github.failure = "Resource not accessible by integration"
    send(client, event)
    github.news()
    # Its review ended long ago, so only its own row still asks for it.
    finish(only_run(), Run.Status.SUCCEEDED, RunDelivery.Status.DELIVERED)
    past = timezone.now() - timedelta(days=3)
    RunDelivery.objects.update(updated_at=past)
    ReviewStatus.objects.update(created_at=past)
    github.news()
    assert not ReviewStatus.objects.exists()


@pytest.mark.parametrize("reason", ["no comments", "no writes"])
def test_nothing_is_posted_where_reviews_may_not_be(
    client: Client,
    review_job: Job,  # noqa: F811
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
    reason: str,
) -> None:
    if reason == "no comments":
        Job.objects.update(comment_on_pull_request=False)
    else:
        Repository.objects.update(allow_github_writes=False)
    send(client, event)
    send(client, revision(event, 8, "d"))

    assert github.news() == []
    assert github.permissions == []
    assert not ReviewStatus.objects.exists()


def test_a_connection_that_hides_secondshift_gets_a_plain_name(
    client: Client,
    review_job: Job,  # noqa: F811
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
) -> None:
    Connection.objects.filter(pk=review_job.repository.github_connection_id).update(
        attribution=False
    )
    send(client, event)
    github.news()

    assert github.contexts == {f"Review / {review_job.key}"}
    assert github.urls == [""]


def test_settled_statuses_are_forgotten_and_not_posted_again(
    client: Client,
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
) -> None:
    send(client, event)
    finish(only_run(), Run.Status.SUCCEEDED, RunDelivery.Status.DELIVERED)
    github.news()
    past = timezone.now() - timedelta(days=2)
    ReviewStatus.objects.update(updated_at=past)
    RunDelivery.objects.update(updated_at=past)

    assert github.news() == []
    assert not ReviewStatus.objects.exists()
    assert github.news() == []


def test_two_pull_requests_with_the_same_commit_share_one_status(
    client: Client,
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
) -> None:
    send(client, event)
    first = only_run()
    for number in (8, 9):
        send(client, revision(event, number, "d"))
    finish(first, Run.Status.SUCCEEDED, RunDelivery.Status.DELIVERED)
    assert (SECOND_SHA, "pending", "Waiting for the job to be free") in github.news()

    # One closes. The other still waits for its review.
    send(client, {**revision(event, 8, "d"), "action": "closed"})
    assert github.news() == []

    send(client, {**revision(event, 9, "d"), "action": "closed"})
    assert github.news() == [(SECOND_SHA, "error", "Not reviewed")]


def test_a_refused_commit_does_not_hold_back_the_others(
    client: Client,
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
) -> None:
    send(client, event)
    send(client, revision(event, 8, "d"))
    send(client, revision(event, 9, "e"))
    github.refused_commit = SECOND_SHA

    assert {item[0] for item in github.news()} == {HEAD_SHA, "e" * 40}
    failed = ReviewStatus.objects.get(retry_at__isnull=False)
    assert failed.commit_sha == SECOND_SHA


def test_a_review_still_being_posted_comes_before_an_earlier_one(
    client: Client,
    review_job: Job,  # noqa: F811
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
) -> None:
    send(client, event)
    finish(only_run(), Run.Status.SUCCEEDED, RunDelivery.Status.DELIVERED)
    github.news()

    pull_request = GitHubPullRequest.model_validate(event["pull_request"])
    again = start_run(
        review_job, RunStart.MANUAL, pull_request_request(8, pull_request)
    )
    delivery = finish(again, Run.Status.SUCCEEDED)
    assert github.news() == [(HEAD_SHA, "pending", "Posting the review")]
    finish_delivery(delivery, RunDelivery.Status.DELIVERED, "Commented on #8.")
    assert github.news() == [(HEAD_SHA, "success", "Review posted")]


def test_a_lost_reply_is_corrected_when_the_status_changes_back(
    client: Client,
    review_job: Job,  # noqa: F811
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
) -> None:
    send(client, event)
    finish(only_run(), Run.Status.SUCCEEDED, RunDelivery.Status.DELIVERED)
    github.news()
    pull_request = GitHubPullRequest.model_validate(event["pull_request"])
    again = start_run(
        review_job, RunStart.MANUAL, pull_request_request(7, pull_request)
    )
    # GitHub shows pending now, but its reply never arrived.
    github.failure = "GitHub could not be reached."
    github.news()
    cancel_run(again, "Stopped.")

    github.failure = ""
    ReviewStatus.objects.update(retry_at=None)
    assert github.news() == [(HEAD_SHA, "success", "Review posted")]


def test_a_status_catches_up_when_writes_are_allowed_again(
    client: Client,
    event: dict[str, Any],  # noqa: F811
    github: GitHub,
) -> None:
    send(client, event)
    waiting = revision(event, 8, "d")
    send(client, waiting)
    github.news()

    Repository.objects.update(allow_github_writes=False)
    send(client, {**waiting, "action": "closed"})
    assert github.news() == []

    Repository.objects.update(allow_github_writes=True)
    assert github.news() == [(SECOND_SHA, "error", "Not reviewed")]
