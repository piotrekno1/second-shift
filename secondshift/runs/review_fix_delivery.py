"""Check a fixing task's target and reply to its original review thread."""

import logging

from django.db import transaction

from secondshift.github import credentials
from secondshift.github.conversation import LineComment, line_comments
from secondshift.github.errors import GitHubError
from secondshift.github.pulls import read_pull_request
from secondshift.github.reviews import edit_review_comment, reply_to_comment
from secondshift.github.urls import pull_request_url
from secondshift.github.webhooks import GitHubPullRequest
from secondshift.repositories.github.access import github_access, posting_account
from secondshift.repositories.models import WRITES_NOT_ALLOWED, Repository
from secondshift.runs.dao import (
    create_delivery,
    finish_delivery,
    lock_delivery,
    run_delivery,
)
from secondshift.runs.links import run_reference, run_url
from secondshift.runs.models import Run, RunDelivery
from secondshift.runs.reporting.collection import plural

logger = logging.getLogger(__name__)


def fix_target(
    repository: Repository, number: int, branch: str = ""
) -> GitHubPullRequest:
    """The pull request as it is now, if a fix can go to its branch."""
    access = github_access(repository, credentials.PULL_REQUESTS_READ)
    current = read_pull_request(access.token, access.full_name, number)
    if current.state != "open":
        raise GitHubError("The pull request is no longer open.")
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


def retryable(run: Run) -> bool:
    """Whether the same findings can get a new run.

    A run that made changes but skipped its draft, because of a push meanwhile,
    can't publish them any more. A draft that failed has its own retry.
    """
    if run.status in (Run.Status.FAILED, Run.Status.CANCELED):
        return True
    if run.status != Run.Status.SUCCEEDED or not run.collected:
        return False
    draft = run_delivery(run, RunDelivery.Kind.PULL_REQUEST)
    return bool(
        run.collected.changes.path
        and draft
        and draft.status == RunDelivery.Status.SKIPPED
    )


def agent_results(run: Run) -> str:
    """Quote bounded agent-reported results without enabling links or mentions."""
    lines = run.output_excerpt.splitlines()
    results = []
    for label in ("Changes:", "Checks:"):
        value = next(
            (
                line.strip().removeprefix(label).strip()
                for line in reversed(lines)
                if line.strip().startswith(label)
            ),
            "",
        )
        if not value:
            value = run.summary if label == "Changes:" else "No test results reported."
        text = " ".join(value.split()).replace("`", "'")[:300]
        if text:
            results.append(f"{label} `{text}`")
    return "  \n".join(results)


def reply_body(run: Run) -> str:
    fix = run.inputs.review_fix
    assert fix
    marker = f"<!-- secondshift-fix {run.pk} -->"
    draft = run_delivery(run, RunDelivery.Kind.PULL_REQUEST)
    if run.status in Run.ACTIVE_STATUSES or (
        run.status == Run.Status.SUCCEEDED
        and draft
        and draft.status == RunDelivery.Status.PENDING
    ):
        outcome = f"**Fix requested** for {plural(len(fix.positions), 'finding')}. Track {run_reference(run)}."
        return f"{marker}\n\n{outcome}"
    if draft and draft.status == RunDelivery.Status.DELIVERED:
        outcome = f"**[Review the draft]({draft.external_url})**"
        if run.collected:
            outcome += f" · {plural(run.collected.changes.file_count, 'file')} changed"
        outcome += f"\n\n{agent_results(run)}"
    elif retryable(run):
        url = (
            run_url(run).rsplit("/", 1)[0] + f"/{fix.review_id}?fix={fix.positions[0]}"
        )
        reason = (
            draft.message
            if draft and run.status == Run.Status.SUCCEEDED
            else f"Fix {run.status}."
        )
        outcome = f"{reason} [Review and retry]({url})"
    elif draft and draft.status == RunDelivery.Status.FAILED:
        outcome = (
            "The draft could not be published. Check the run to retry publication."
        )
    elif (
        run.collected
        and not run.collected.changes.path
        and not run.collected.changes.too_large
    ):
        outcome = "No changes proposed.\n\n" + agent_results(run)
    else:
        outcome = "The fix run finished without a draft pull request."
    return (
        f"{marker}\n\n{outcome}\n\nSee {run_reference(run)} for the report and checks."
    )


def update_reply(
    token: str,
    repository: str,
    number: int,
    parent: int,
    body: str,
    existing: LineComment | None,
) -> str:
    if existing is None:
        return reply_to_comment(token, repository, number, parent, body)
    if existing.body != body:
        edit_review_comment(token, repository, existing.id, body)
    return f"{pull_request_url(repository, number)}#discussion_r{existing.id}"


@transaction.atomic
def reply_to_finding(run: Run) -> None:
    fix = run.inputs.review_fix
    delivery = run_delivery(run, RunDelivery.Kind.COMMENT)
    if fix is None or delivery is None:
        return
    # The queued acknowledgement and final result can reach different workers.
    delivery = lock_delivery(run, delivery.pk)
    run.refresh_from_db()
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
        existing = {
            comment.reply_to: comment
            for comment in line_comments(access.token, access.full_name, fix.number)
            if comment.user is not None
            and comment.user.login == account.name
            and (comment.body or "").startswith(marker)
        }
        errors = []
        for parent in fix.comment_ids:
            try:
                delivery.external_url = update_reply(
                    access.token,
                    access.full_name,
                    fix.number,
                    parent,
                    body,
                    existing.get(parent),
                )
            except GitHubError as error:
                errors.append(str(error))
        if errors:
            raise GitHubError(errors[0])
        delivery.body = body
        delivery.save(update_fields=["body"])
        finish_delivery(
            delivery,
            RunDelivery.Status.DELIVERED,
            f"Updated {plural(len(fix.comment_ids), 'review thread')}.",
        )
    except GitHubError as error:
        finish_delivery(delivery, RunDelivery.Status.FAILED, str(error))
    except Exception:
        logger.exception("could not reply to the review finding for run %s", run.pk)
        finish_delivery(
            delivery, RunDelivery.Status.FAILED, "The reply could not be posted."
        )
