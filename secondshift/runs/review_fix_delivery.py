"""Check a fixing task's target and reply to its original review thread."""

import logging

from secondshift.github import credentials
from secondshift.github.conversation import line_comments
from secondshift.github.errors import GitHubError
from secondshift.github.pulls import read_pull_request
from secondshift.github.reviews import edit_review_comment, reply_to_comment
from secondshift.github.urls import pull_request_url
from secondshift.github.webhooks import GitHubPullRequest
from secondshift.repositories.github.access import github_access, posting_account
from secondshift.repositories.models import WRITES_NOT_ALLOWED, Repository
from secondshift.runs.dao import create_delivery, finish_delivery, run_delivery
from secondshift.runs.links import run_reference
from secondshift.runs.models import Run, RunDelivery

logger = logging.getLogger(__name__)


def fix_target(
    repository: Repository, number: int, head_sha: str, branch: str = ""
) -> GitHubPullRequest:
    access = github_access(repository, credentials.PULL_REQUESTS_READ)
    current = read_pull_request(access.token, access.full_name, number)
    if current.state != "open":
        raise GitHubError("The pull request is no longer open.")
    if current.head_sha != head_sha:
        raise GitHubError("The pull request changed. Use its newest review.")
    if (
        current.base_repository != access.repository_id
        or current.head_repository != access.repository_id
        or not current.head_branch
        or (branch and current.head_branch != branch)
    ):
        raise GitHubError(
            "Fixes are available only for the reviewed branch in this repository."
        )
    return current


def record_pending_fix_reply(run: Run) -> None:
    if fix := run.inputs.review_fix:
        create_delivery(
            run, RunDelivery.Kind.COMMENT, f"Review thread on #{fix.number}"
        )


def reply_body(run: Run) -> str:
    marker = f"<!-- secondshift-fix {run.pk} -->"
    draft = run_delivery(run, RunDelivery.Kind.PULL_REQUEST)
    if draft and draft.status == RunDelivery.Status.DELIVERED:
        outcome = f"Proposed a fix in [a draft pull request]({draft.external_url})."
    elif run.status != Run.Status.SUCCEEDED:
        outcome = "The fix run did not succeed."
    elif draft and draft.status == RunDelivery.Status.FAILED:
        outcome = "The fix ran, but its draft pull request could not be published."
    elif (
        run.collected
        and not run.collected.changes.path
        and not run.collected.changes.too_large
    ):
        outcome = "The fix run made no changes. Its report explains the result."
    else:
        outcome = "The fix run finished without a draft pull request."
    return f"{marker}\n\n{outcome} See {run_reference(run)} for the report and checks."


def reply_to_finding(run: Run) -> None:
    fix = run.inputs.review_fix
    delivery = run_delivery(run, RunDelivery.Kind.COMMENT)
    if fix is None or delivery is None:
        return
    body = reply_body(run)
    if delivery.status == RunDelivery.Status.DELIVERED and delivery.body == body:
        return
    if not run.repository.accepts_github_writes:
        finish_delivery(delivery, RunDelivery.Status.SKIPPED, WRITES_NOT_ALLOWED)
        return
    delivery.attempts += 1
    try:
        access = github_access(run.repository, credentials.PULL_REQUESTS_WRITE)
        account = posting_account(run.repository, access.token)
        marker = body.partition("\n")[0]
        # A retry after GitHub accepted a reply finds and updates that same reply.
        existing = next(
            (
                comment
                for comment in line_comments(access.token, access.full_name, fix.number)
                if comment.reply_to == fix.comment_id
                and comment.user is not None
                and comment.user.login == account.name
                and (comment.body or "").startswith(marker)
            ),
            None,
        )
        if existing:
            # Review comments have their own endpoint.
            edit_review_comment(access.token, access.full_name, existing.id, body)
            url = f"{pull_request_url(access.full_name, fix.number)}#discussion_r{existing.id}"
        else:
            url = reply_to_comment(
                access.token, access.full_name, fix.number, fix.comment_id, body
            )
        delivery.external_url = url
        delivery.body = body
        delivery.save(update_fields=["body"])
        finish_delivery(
            delivery, RunDelivery.Status.DELIVERED, "Replied to the review finding."
        )
    except GitHubError as error:
        finish_delivery(delivery, RunDelivery.Status.FAILED, str(error))
    except Exception:
        logger.exception("could not reply to the review finding for run %s", run.pk)
        finish_delivery(
            delivery, RunDelivery.Status.FAILED, "The reply could not be posted."
        )
