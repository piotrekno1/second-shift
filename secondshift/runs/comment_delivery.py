"""Post a finished review as one comment on its pull request.

Each job keeps one comment per pull request and updates it with every review.
This reads only what the run stored, so a retry needs no agent or sandbox. The
token is limited to this repository's pull requests. It never reaches the
sandbox or the model.
"""

import logging

from secondshift.connections.github import shows_attribution
from secondshift.connections.github_app import github_app
from secondshift.github import credentials
from secondshift.github.errors import GitHubError
from secondshift.github.issues import app_comment, comment_on_issue, edit_comment
from secondshift.github.pulls import read_pull_request
from secondshift.repositories.github.access import GitHubAccess, github_access
from secondshift.repositories.models import WRITES_NOT_ALLOWED, Repository
from secondshift.runs.artifacts import read_text
from secondshift.runs.dao import (
    create_delivery,
    finish_delivery,
    get_run,
    run_delivery,
)
from secondshift.runs.inputs import PullRequestPayload
from secondshift.runs.links import repository_paths, run_reference
from secondshift.runs.models import Run, RunDelivery
from secondshift.runs.pull_request import reviewed_pull_request

logger = logging.getLogger(__name__)

# Leaves room for the lines around the report in GitHub's comment limit.
MAX_REPORT_BYTES = 60_000
REPORT_CUT = "_The report was too long for a comment, so its end is missing._"
WRITE_HINT = "Commenting needs the GitHub App's Pull requests write permission."


def record_pending_comment(run: Run) -> None:
    """Shown as pending from the start, and kept if posting fails."""
    if not run.plan.comment_on_pull_request:
        return
    if pull_request := reviewed_pull_request(run):
        create_delivery(
            run, RunDelivery.Kind.COMMENT, f"Pull request #{pull_request.number}"
        )


def skip_reason(run: Run, repository: Repository) -> str:
    """Why this run posts no comment, or an empty string if it should."""
    if not repository.is_github:
        return "Local repositories have no pull requests."
    if not repository.allow_github_writes:
        return WRITES_NOT_ALLOWED
    if run.status != Run.Status.SUCCEEDED:
        return "The run did not succeed."
    if not run.has_output:
        return "The run has no report."
    return ""


def comment_marker(run: Run) -> str:
    """An invisible first line that says which job's comment this is."""
    return f"<!-- review by job {run.job_id} -->"


def comment_body(run: Run, pull_request: PullRequestPayload) -> str:
    """The report between the commit it is about and the run it came from."""
    report, cut = read_text(run.output_path, MAX_REPORT_BYTES)
    parts = [
        # GitHub shortens the commit and links it.
        f"{comment_marker(run)}\n**{run.display_name}** reviewed "
        f"{pull_request.head_sha}.",
        repository_paths(report).strip(),
    ]
    if cut:
        parts.append(REPORT_CUT)
    if shows_attribution(run.repository.github_connection):
        parts.append(f"---\n\nPosted by SecondShift from {run_reference(run)}.")
    return "\n\n".join(parts)


def outdated(access: GitHubAccess, pull_request: PullRequestPayload) -> str:
    """Why the review no longer fits the pull request, or an empty string."""
    current = read_pull_request(access.token, access.full_name, pull_request.number)
    if current.state != "open":
        return "The pull request is no longer open."
    if current.head_sha != pull_request.head_sha:
        return "The pull request has newer commits than the reviewed one."
    return ""


def post_comment(
    access: GitHubAccess, run: Run, pull_request: PullRequestPayload
) -> tuple[str, str]:
    """Update the job's comment, or add it. Returns its URL and what happened.

    The comment is looked up on GitHub each time. One whose reply was lost is
    found there too, so a retry never posts it twice.
    """
    app = github_app()
    if app is None:
        raise GitHubError("Commenting needs the server's GitHub App.")
    token, full_name, number = access.token, access.full_name, pull_request.number
    body = comment_body(run, pull_request)
    existing = app_comment(
        token, full_name, number, int(app.app_id), comment_marker(run)
    )
    if existing is not None:
        url = edit_comment(token, full_name, existing, body)
        return url, f"Updated the comment on #{number}."
    url = comment_on_issue(token, full_name, number, body)
    return url, f"Commented on #{number}."


def comment_on_run_pull_request(run_id: int) -> None:
    run = get_run(
        run_id,
        "job__repository__github_connection",
        "task__repository__github_connection",
    )
    delivery = run_delivery(run, RunDelivery.Kind.COMMENT)
    pull_request = reviewed_pull_request(run)
    if (
        delivery is None
        or pull_request is None
        or delivery.status == RunDelivery.Status.DELIVERED
    ):
        return
    if reason := skip_reason(run, run.repository):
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
        delivery.external_url, message = post_comment(access, run, pull_request)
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
