"""Post a finished review on its pull request.

Each job keeps one comment per pull request and updates it with every review. A
job that asks for it also comments on the changed lines, and those stay.
This posts only what the agent submitted, so a retry needs no agent or sandbox.
The token is limited to this repository's pull requests. It never reaches the
sandbox or the model.
"""

import logging

from secondshift.connections.github import shows_attribution
from secondshift.github import credentials
from secondshift.github.errors import GitHubError
from secondshift.github.issues import comment_on_issue, edit_comment, own_comment
from secondshift.github.pulls import read_pull_request
from secondshift.github.reviews import (
    CommentsRefused,
    NewLineComment,
    has_own_line_comment,
    post_review,
)
from secondshift.repositories.github.access import (
    GitHubAccess,
    github_access,
    posting_account,
)
from secondshift.repositories.models import WRITES_NOT_ALLOWED, Repository
from secondshift.runs.conversation import (
    comment_marker,
    finding_marker,
    line_comment_marker,
)
from secondshift.runs.dao import create_delivery, finish_delivery, get_run, run_delivery
from secondshift.runs.inputs import PullRequestPayload
from secondshift.runs.line_comments import (
    LineComment,
    full_review,
    submitted_comments,
)
from secondshift.runs.links import repository_paths, run_reference, run_url, skill_link
from secondshift.runs.models import Run, RunDelivery
from secondshift.runs.pull_request import reviewed_pull_request
from secondshift.runs.reporting.collection import plural
from secondshift.runs.review_fix_delivery import reply_to_finding
from secondshift.workspaces.links import reachable_from_github

logger = logging.getLogger(__name__)

WRITE_HINT = (
    "Commenting needs Pull requests write permission on the GitHub App or token."
)


def record_pending_comment(run: Run) -> None:
    """Shown as pending from the start, and kept if posting fails."""
    if not run.plan.comment_on_pull_request:
        return
    if pull_request := reviewed_pull_request(run):
        create_delivery(
            run, RunDelivery.Kind.COMMENT, f"Pull request #{pull_request.number}"
        )


def skip_reason(run: Run, repository: Repository, review: str) -> str:
    """Why this run posts no comment, or an empty string if it should."""
    if not repository.is_github:
        return "Local repositories have no pull requests."
    if not repository.allow_github_writes:
        return WRITES_NOT_ALLOWED
    if run.status != Run.Status.SUCCEEDED:
        return "The run did not succeed."
    if not review:
        return "The agent submitted no review."
    return ""


def comment_body(run: Run, pull_request: PullRequestPayload, review: str) -> str:
    """The review, then one small line with the commit it is about and the run."""
    # GitHub shortens the commit and links it.
    footer = f"{run.display_name} · {pull_request.head_sha}"
    if shows_attribution(run.repository.github_connection):
        footer += f" · SecondShift {run_reference(run)}"
        if skill := skill_link(run):
            footer += f" · {skill}"
    return "\n\n".join((comment_marker(run), review, f"<sub>{footer}</sub>"))


def outdated(access: GitHubAccess, pull_request: PullRequestPayload) -> str:
    """Why the review no longer fits the pull request, or an empty string."""
    current = read_pull_request(access.token, access.full_name, pull_request.number)
    if current.state != "open":
        return "The pull request is no longer open."
    if current.head_sha != pull_request.head_sha:
        return "The pull request has newer commits than the reviewed one."
    return ""


def post_comment(
    access: GitHubAccess, run: Run, pull_request: PullRequestPayload, review: str
) -> tuple[str, str]:
    """Update the job's comment, or add it. Returns its URL and what happened.

    The comment is looked up on GitHub each time. One whose reply was lost is
    found there too, so a retry never posts it twice.
    """
    token, full_name, number = access.token, access.full_name, pull_request.number
    body = comment_body(run, pull_request, review)
    account = posting_account(run.repository, token)
    existing = own_comment(token, full_name, number, account.name, comment_marker(run))
    if existing is not None:
        url = edit_comment(token, full_name, existing, body)
        return url, f"Updated the comment on #{number}."
    url = comment_on_issue(token, full_name, number, body)
    return url, f"Commented on #{number}."


def fix_links_enabled(run: Run) -> bool:
    return bool(
        run.plan.fix_skill_path
        and run.plan.comments_on_lines
        and shows_attribution(run.repository.github_connection)
        and reachable_from_github()
    )


def line_body(run: Run, comment: LineComment, position: int) -> str:
    marker = line_comment_marker(run)
    parts = [marker, comment.body]
    if comment.suggestion:
        parts.append(comment.suggestion)
    elif fix_links_enabled(run):
        parts[0] = finding_marker(run, position)
        link = f"[Fix with SecondShift]({run_url(run)}?fix={position})"
        parts.append(f"<sub>{link} · {skill_link(run)}</sub>")
    return "\n\n".join(parts)


def post_line_comments(
    access: GitHubAccess,
    run: Run,
    pull_request: PullRequestPayload,
    comments: list[LineComment],
) -> None:
    """Add the comments as one review. A retry finds the ones already there."""
    token, full_name, number = access.token, access.full_name, pull_request.number
    account = posting_account(run.repository, token)
    marker = line_comment_marker(run)
    if has_own_line_comment(token, full_name, number, account.name, marker):
        return
    post_review(
        token,
        full_name,
        number,
        pull_request.head_sha,
        [
            NewLineComment(
                path=comment.path,
                line=comment.line,
                side=comment.side,
                body=line_body(run, comment, position),
                start_line=(
                    comment.first_line if comment.first_line < comment.line else None
                ),
            )
            for position, comment in enumerate(comments, start=1)
        ],
    )


def post_submitted(
    access: GitHubAccess,
    run: Run,
    pull_request: PullRequestPayload,
    delivery: RunDelivery,
) -> tuple[str, str]:
    """Post the line comments, then the comment. Returns its URL and what happened."""
    # Suggested code stays exactly as the agent wrote it.
    review = repository_paths(delivery.body)
    comments = [
        comment.model_copy(update={"body": repository_paths(comment.body)})
        for comment in submitted_comments(delivery)
    ]
    if not comments:
        return post_comment(access, run, pull_request, review)
    try:
        post_line_comments(access, run, pull_request, comments)
    except CommentsRefused as error:
        # GitHub's own diff can differ a little. No finding may get lost.
        url, message = post_comment(
            access, run, pull_request, full_review(review, comments)
        )
        return url, f"{message} It holds every finding. {error}"
    eligible = [i for i, comment in enumerate(comments, 1) if not comment.suggestion]
    if len(eligible) > 1 and fix_links_enabled(run):
        review += f"\n\n[Fix multiple findings]({run_url(run)}?fix={eligible[0]}&all=1)"
    url, message = post_comment(access, run, pull_request, review)
    return url, f"{message} Added {plural(len(comments), 'line comment')}."


def comment_on_run_pull_request(run_id: int) -> None:
    run = get_run(
        run_id,
        "job__repository__github_connection",
        "task__repository__github_connection",
    )
    if run.inputs.review_fix:
        reply_to_finding(run)
        return
    delivery = run_delivery(run, RunDelivery.Kind.COMMENT)
    pull_request = reviewed_pull_request(run)
    if (
        delivery is None
        or pull_request is None
        or delivery.status == RunDelivery.Status.DELIVERED
    ):
        return
    if reason := skip_reason(run, run.repository, delivery.body):
        finish_delivery(delivery, RunDelivery.Status.SKIPPED, reason)
        return
    delivery.attempts += 1
    try:
        access = github_access(run.repository, credentials.PULL_REQUESTS_WRITE)
    except GitHubError as error:
        finish_delivery(delivery, RunDelivery.Status.FAILED, f"{error} {WRITE_HINT}")
        return
    try:
        if reason := outdated(access, pull_request):
            finish_delivery(delivery, RunDelivery.Status.SKIPPED, reason)
            return
        delivery.external_url, message = post_submitted(
            access, run, pull_request, delivery
        )
    except GitHubError as error:
        # These messages never contain the token.
        finish_delivery(delivery, RunDelivery.Status.FAILED, str(error))
        return
    except Exception:
        logger.exception("commenting for run %s failed", run_id)
        finish_delivery(
            delivery, RunDelivery.Status.FAILED, "Commenting failed unexpectedly."
        )
        return
    finish_delivery(delivery, RunDelivery.Status.DELIVERED, message)
