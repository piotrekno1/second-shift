"""Posting a finished review on its pull request."""

from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from django.apps import apps
from django.db import connection
from django.utils import timezone

from secondshift.connections.models import Connection
from secondshift.connections.tests.factories import connect_model
from secondshift.github.authors import GitAuthor
from secondshift.github.errors import GitHubError
from secondshift.github.reviews import CommentsRefused, NewLineComment
from secondshift.github.tests.factories import configure_app
from secondshift.github.webhooks import GitHubPullRequest
from secondshift.jobs.models import Job
from secondshift.repositories.github import access
from secondshift.repositories.github.access import GitHubAccess
from secondshift.repositories.models import Repository
from secondshift.runs import comment_delivery, deliveries, services
from secondshift.runs.artifacts import store_run_text
from secondshift.runs.constants import RETRY_COMMENT_WORKFLOW, RunStart
from secondshift.runs.dao import save_submitted_review
from secondshift.runs.inputs import PullRequestPayload, RunRequest
from secondshift.runs.models import Run, RunDelivery
from secondshift.runs.orchestration import workflows
from secondshift.runs.services import start_manual_run, start_run
from secondshift.runs.stopping import cancel_run
from secondshift.runs.tests.test_collection import artifact_root  # noqa: F401
from secondshift.runs.tests.test_publishing import github_source, queue  # noqa: F401
from secondshift.runs.tests.test_workflows import execution_run
from secondshift.runs.transitions import finish_run
from secondshift.workspaces.dao import workspace_owner

FIRST_SHA = "b" * 40
SECOND_SHA = "c" * 40
REPORT = "Rename it in [a.py](/pull_request/files/src/a.py:3)."


def pull_request(head_sha: str, state: str = "open") -> GitHubPullRequest:
    return GitHubPullRequest.model_validate(
        {
            "user": {"login": "contributor"},
            "draft": False,
            "state": state,
            "updated_at": "2026-12-21T10:00:00Z",
            "base": {"ref": "main", "repo": {"id": 42}, "sha": "a" * 40},
            "head": {"ref": "fix", "repo": {"id": 42}, "sha": head_sha},
            "title": "Raise the price",
            "body": "Costs went up.",
        }
    )


class GitHub:
    """One open pull request, and the comments SecondShift leaves on it."""

    def __init__(self) -> None:
        self.state = pull_request(FIRST_SHA)
        self.comments: dict[int, str] = {}
        self.account = "secondshift-test[bot]"
        self.permissions: list[dict[str, str]] = []
        self.lose_reply = False
        self.reviews: list[tuple[str, list[NewLineComment]]] = []
        self.refuse_lines = False

    def access(self, repository: Repository, permissions: dict[str, str]) -> Any:
        self.permissions.append(permissions)
        return GitHubAccess(42, "current/project", "ghs_token", {})

    def read(self, token: str, full_name: str, number: int) -> GitHubPullRequest:
        assert (token, full_name, number) == ("ghs_token", "current/project", 7)
        return self.state

    def find(
        self, token: str, full_name: str, number: int, login: str, marker: str
    ) -> int | None:
        assert (number, login) == (7, self.account)
        found = (key for key, body in self.comments.items() if body.startswith(marker))
        return next(found, None)

    def add(self, token: str, full_name: str, number: int, body: str) -> str:
        key = len(self.comments) + 1
        self.comments[key] = body
        if self.lose_reply:
            raise GitHubError("GitHub could not be reached.")
        return url(key)

    def reviewed(
        self, token: str, full_name: str, number: int, login: str, marker: str
    ) -> bool:
        assert (number, login) == (7, self.account)
        return any(
            comment.body.startswith(marker)
            for _, comments in self.reviews
            for comment in comments
        )

    def review(
        self,
        token: str,
        full_name: str,
        number: int,
        commit_sha: str,
        comments: list[NewLineComment],
    ) -> None:
        if self.refuse_lines:
            raise CommentsRefused("GitHub refused the line comments: No.")
        self.reviews.append((commit_sha, comments))
        if self.lose_reply:
            raise GitHubError("GitHub could not be reached.")

    def edit(self, token: str, full_name: str, comment_id: int, body: str) -> str:
        self.comments[comment_id] = body
        return url(comment_id)


def url(key: int) -> str:
    return f"https://github.com/current/project/pull/7#issuecomment-{key}"


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch, settings: Any) -> GitHub:
    configure_app(settings)
    fake = GitHub()
    monkeypatch.setattr(
        access, "app_author", lambda app, token: GitAuthor(f"{app.slug}[bot]", "")
    )
    monkeypatch.setattr(access, "token_author", lambda token: GitAuthor("ada", ""))
    monkeypatch.setattr(comment_delivery, "github_access", fake.access)
    monkeypatch.setattr(comment_delivery, "read_pull_request", fake.read)
    monkeypatch.setattr(comment_delivery, "own_comment", fake.find)
    monkeypatch.setattr(comment_delivery, "comment_on_issue", fake.add)
    monkeypatch.setattr(comment_delivery, "edit_comment", fake.edit)
    monkeypatch.setattr(comment_delivery, "has_own_line_comment", fake.reviewed)
    monkeypatch.setattr(comment_delivery, "post_review", fake.review)
    return fake


@pytest.fixture
def job(db: object, artifact_root: Path, monkeypatch: pytest.MonkeyPatch) -> Job:  # noqa: F811
    """An idle job that comments on pull requests, in a repository that lets it."""
    monkeypatch.setattr(services, "enqueue_run", lambda run: None)
    earlier = execution_run(db)
    Run.objects.filter(pk=earlier.pk).update(status=Run.Status.SUCCEEDED)
    Repository.objects.filter(pk=earlier.repository.pk).update(
        allow_github_writes=True, enabled=True
    )
    Job.objects.filter(pk=earlier.job_id).update(
        comment_on_pull_request=True, name="Product review"
    )
    job = Job.objects.select_related("repository__workspace").get(pk=earlier.job_id)
    connect_model(job.workspace)
    return job


def finished_review(job: Job, head_sha: str = FIRST_SHA, review: str = REPORT) -> Run:
    """A successful review of pull request 7, not delivered yet."""
    payload = PullRequestPayload(number=7, base_sha="a" * 40, head_sha=head_sha)
    request = RunRequest(payload.model_dump_json().encode(), subject="pull/7")
    run = start_run(job, RunStart.GITHUB_PULL_REQUEST, request)
    assert delivery(run).status == RunDelivery.Status.PENDING
    save_submitted_review(run.pk, review)
    run.status = Run.Status.SUCCEEDED
    run.finished_at = timezone.now()
    run.output_path = store_run_text(run, "Let me write the review.").path
    run.save()
    return run


def delivery(run: Run) -> RunDelivery:
    return RunDelivery.objects.get(run=run, kind=RunDelivery.Kind.COMMENT)


def test_a_review_is_posted_with_the_commit_it_is_about(
    job: Job, github: GitHub
) -> None:
    run = finished_review(job)

    workflows.comment_step(run.pk)

    [body] = github.comments.values()
    # A blank line follows the hidden marker, so the review is Markdown.
    assert body.startswith(f"<!-- review by job {job.pk} -->\n\n")
    assert body.endswith(
        f"\n\n<sub>Product review · {FIRST_SHA} · SecondShift run {run.pk} · "
        f"[skill](https://github.com/current/project/blob/{run.commit_sha}"
        "/.agents/skills/review/SKILL.md)</sub>"
    )
    # A sandbox path leads nowhere on GitHub.
    assert "Rename it in `src/a.py:3`." in body
    assert "Let me write" not in body
    # Only pull requests, never code or issues.
    assert github.permissions == [{"pull_requests": "write"}]
    done = delivery(run)
    assert (done.status, done.external_url) == ("delivered", url(1))
    assert done.target == "Pull request #7"
    assert done.message == "Commented on #7."


def test_the_next_commits_review_updates_the_same_comment(
    job: Job, github: GitHub
) -> None:
    workflows.comment_step(finished_review(job).pk)
    github.state = pull_request(SECOND_SHA)
    run = finished_review(job, SECOND_SHA, "All good now.")

    workflows.comment_step(run.pk)

    [body] = github.comments.values()
    assert SECOND_SHA in body
    assert FIRST_SHA not in body
    assert "All good now." in body
    assert delivery(run).message == "Updated the comment on #7."


def test_a_token_updates_its_owners_comment_without_an_app(
    job: Job, github: GitHub, settings: Any
) -> None:
    configure_app(settings, app_id="")
    github.account = "ada"
    first = finished_review(job)
    github_source(first, Connection.AuthStrategy.API_KEY)
    workflows.comment_step(first.pk)
    github.state = pull_request(SECOND_SHA)
    second = finished_review(job, SECOND_SHA)

    workflows.comment_step(second.pk)

    assert len(github.comments) == 1
    assert delivery(second).message == "Updated the comment on #7."


def test_a_lost_reply_does_not_post_twice(
    job: Job,
    github: GitHub,
    queue: Any,  # noqa: F811
) -> None:
    github.lose_reply = True
    run = finished_review(job)
    workflows.comment_step(run.pk)
    failed = delivery(run)
    assert failed.status == RunDelivery.Status.FAILED

    deliveries.retry_delivery(run, failed.pk)
    workflows.comment_step(run.pk)

    assert queue.enqueue.call_args.args[0]["workflow_name"] == RETRY_COMMENT_WORKFLOW
    assert len(github.comments) == 1
    assert delivery(run).status == RunDelivery.Status.DELIVERED
    assert delivery(run).attempts == 2


def test_a_crash_before_the_outcome_is_saved_does_not_post_twice(
    job: Job, github: GitHub
) -> None:
    run = finished_review(job)
    workflows.comment_step(run.pk)
    RunDelivery.objects.filter(run=run).update(status=RunDelivery.Status.PENDING)

    workflows.comment_step(run.pk)

    assert len(github.comments) == 1


@pytest.mark.parametrize(
    ("state", "reason"),
    [
        (
            pull_request(SECOND_SHA),
            "The pull request has newer commits than the reviewed one.",
        ),
        (
            pull_request(FIRST_SHA, state="closed"),
            "The pull request is no longer open.",
        ),
    ],
)
def test_an_outdated_review_is_not_posted(
    job: Job, github: GitHub, state: GitHubPullRequest, reason: str
) -> None:
    run = finished_review(job)
    github.state = state

    workflows.comment_step(run.pk)

    assert github.comments == {}
    assert (delivery(run).status, delivery(run).message) == ("skipped", reason)


def test_nothing_is_posted_without_an_owners_approval(job: Job, github: GitHub) -> None:
    run = finished_review(job)
    Repository.objects.update(allow_github_writes=False)

    workflows.comment_step(run.pk)

    assert github.permissions == []
    assert delivery(run).status == RunDelivery.Status.SKIPPED
    assert "not let jobs write to GitHub" in delivery(run).message


def test_a_failed_review_leaves_the_comment_alone(job: Job, github: GitHub) -> None:
    run = finished_review(job)
    Run.objects.filter(pk=run.pk).update(status=Run.Status.FAILED)

    workflows.comment_step(run.pk)

    assert github.comments == {}
    assert delivery(run).message == "The run did not succeed."


def test_a_canceled_review_no_longer_waits_to_comment(job: Job, github: GitHub) -> None:
    run = finished_review(job)
    Run.objects.filter(pk=run.pk).update(status=Run.Status.QUEUED)
    assert delivery(run).status == RunDelivery.Status.PENDING

    cancel_run(run, "Stopped because a newer commit replaced it.")

    assert github.comments == {}
    assert delivery(run).status == RunDelivery.Status.SKIPPED
    assert delivery(run).message == "The run was canceled."


def test_a_run_that_fails_before_it_starts_no_longer_waits_to_comment(
    job: Job, github: GitHub
) -> None:
    run = finished_review(job)
    Run.objects.filter(pk=run.pk).update(status=Run.Status.QUEUED)

    finish_run(run.pk, Run.Status.FAILED, "Not queued.")

    assert delivery(run).status == RunDelivery.Status.SKIPPED
    assert delivery(run).message == "The run did not succeed."


@pytest.mark.parametrize(
    ("status", "expected", "message"),
    [
        (Run.Status.CANCELED, "skipped", "The run was canceled."),
        # Such as a run the queue refused, which no worker ever delivers.
        (Run.Status.FAILED, "skipped", "The run did not succeed."),
        (Run.Status.RUNNING, "pending", ""),
        (Run.Status.SUCCEEDED, "pending", ""),
    ],
)
def test_the_upgrade_closes_comments_their_run_can_no_longer_post(
    job: Job, github: GitHub, status: str, expected: str, message: str
) -> None:
    run = finished_review(job)
    Run.objects.filter(pk=run.pk).update(status=status)
    migration = import_module("secondshift.runs.migrations.0010_skip_undelivered")

    migration.skip_undelivered(apps, SimpleNamespace(connection=connection))

    assert (delivery(run).status, delivery(run).message) == (expected, message)


def test_missing_write_access_says_what_to_fix(
    job: Job, github: GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refused(repository: Repository, permissions: dict[str, str]) -> Any:
        raise GitHubError("GitHub access failed.")

    monkeypatch.setattr(comment_delivery, "github_access", refused)
    run = finished_review(job)

    workflows.comment_step(run.pk)

    assert delivery(run).status == RunDelivery.Status.FAILED
    assert "Pull requests write permission" in delivery(run).message


def test_only_a_submitted_review_is_posted(job: Job, github: GitHub) -> None:
    run = finished_review(job, review="")

    workflows.comment_step(run.pk)

    assert github.comments == {}
    assert (delivery(run).status, delivery(run).message) == (
        "skipped",
        "The agent submitted no review.",
    )


def test_without_attribution_nothing_names_secondshift(
    job: Job, github: GitHub
) -> None:
    run = finished_review(job)
    github_source(run, Connection.AuthStrategy.API_KEY)
    github.account = "ada"

    workflows.comment_step(run.pk)

    [body] = github.comments.values()
    assert "secondshift" not in body.casefold()
    assert FIRST_SHA in body


def test_a_review_is_posted_before_the_run_notifies(
    job: Job, monkeypatch: pytest.MonkeyPatch
) -> None:
    order: list[str] = []
    monkeypatch.setattr(workflows, "comment_step", lambda run_id: order.append("post"))
    monkeypatch.setattr(workflows, "notify", lambda run_id: order.append("notify"))

    workflows.deliver(finished_review(job).pk)

    assert order == ["post", "notify"]


def test_a_run_no_pull_request_started_posts_nothing(job: Job, github: GitHub) -> None:
    manual = start_manual_run(job)

    assert not manual.deliveries.filter(kind=RunDelivery.Kind.COMMENT).exists()
    comment_delivery.comment_on_run_pull_request(manual.pk)
    assert github.comments == {}


def test_the_job_and_run_pages_show_the_comment(
    client: Any, job: Job, github: GitHub
) -> None:
    run = finished_review(job)
    workflows.comment_step(run.pk)
    client.force_login(workspace_owner(job.workspace))

    page = client.get(f"/api/jobs/{job.pk}").json()
    detail = client.get(f"/api/runs/{run.pk}").json()

    assert page["comment_on_pull_request"] is True
    assert page["github_writes_allowed"] is True
    [shown] = [item for item in detail["deliveries"] if item["kind"] == "comment"]
    assert (shown["status"], shown["url"]) == ("delivered", url(1))


LINES = [
    {
        "path": "a.py",
        "line": 3,
        "body": "See [b.py](/workspace/b.py:4).",
        "replacement": "    price = 2  # [a.py](/workspace/a.py)\n",
    },
    {"path": "a.py", "line": 9, "start_line": 7, "removed": True, "body": "Needed."},
]


def line_review(job: Job, head_sha: str = FIRST_SHA) -> Run:
    run = finished_review(job, head_sha)
    save_submitted_review(run.pk, "Two bugs.", LINES)
    return run


def test_line_comments_are_one_review_beside_the_comment(
    job: Job, github: GitHub
) -> None:
    run = line_review(job)

    workflows.comment_step(run.pk)

    [(commit_sha, [first, second])] = github.reviews
    assert commit_sha == FIRST_SHA
    assert (first.line, first.side, first.start_line) == (3, "RIGHT", None)
    assert (second.line, second.side, second.start_line) == (9, "LEFT", 7)
    # The next review recognises its own threads by this.
    assert first.body.startswith(comment_delivery.comment_marker(run))
    assert first.body.endswith(
        "See `b.py:4`.\n\n```suggestion\n    price = 2  # [a.py](/workspace/a.py)\n```"
    )
    assert second.body.endswith("\n\nNeeded.")
    [comment] = github.comments.values()
    assert "Two bugs." in comment
    assert "Needed." not in comment
    assert delivery(run).message == "Commented on #7. Added 2 line comments."


def test_a_lost_reply_does_not_post_line_comments_twice(
    job: Job,
    github: GitHub,
    queue: Any,  # noqa: F811
) -> None:
    github.lose_reply = True
    run = line_review(job)
    workflows.comment_step(run.pk)
    failed = delivery(run)
    assert failed.status == RunDelivery.Status.FAILED

    github.lose_reply = False
    deliveries.retry_delivery(run, failed.pk)
    workflows.comment_step(run.pk)

    assert len(github.reviews) == 1
    assert len(github.comments) == 1
    assert delivery(run).status == RunDelivery.Status.DELIVERED


def test_the_next_review_adds_its_own_line_comments(job: Job, github: GitHub) -> None:
    workflows.comment_step(line_review(job).pk)
    github.state = pull_request(SECOND_SHA)

    workflows.comment_step(line_review(job, SECOND_SHA).pk)

    assert [commit_sha for commit_sha, _ in github.reviews] == [
        FIRST_SHA,
        SECOND_SHA,
    ]
    assert len(github.comments) == 1


def test_refused_line_comments_go_into_the_comment(job: Job, github: GitHub) -> None:
    github.refuse_lines = True
    run = line_review(job)

    workflows.comment_step(run.pk)

    [comment] = github.comments.values()
    assert "- `a.py:3`: See `b.py:4`." in comment
    # Only a line comment can offer a change to commit.
    assert "suggestion" not in comment
    assert "      price = 2  # [a.py](/workspace/a.py)\n  ```" in comment
    assert "- `a.py:7-9` (removed): Needed." in comment
    assert delivery(run).status == RunDelivery.Status.DELIVERED
    assert "It holds every finding." in delivery(run).message
