"""Admit signed GitHub App pull request events as runs of approved jobs."""

import hashlib
from collections.abc import Callable, Mapping

from django.conf import settings

from secondshift.github.authors import BOT_SUFFIX
from secondshift.github.webhooks import (
    GitHubPullRequestEvent,
    InvalidPullRequestEvent,
    InvalidWebhookSignature,
    parse_pull_request_webhook,
)
from secondshift.jobs.manifest import TriggerKind
from secondshift.runs.dao import run_for_github_delivery
from secondshift.runs.services import RunRefused
from secondshift.triggers.dao import (
    github_pull_request_trigger_is_enabled,
    github_pull_request_triggers,
)
from secondshift.triggers.models import JobTrigger
from secondshift.triggers.schemas import (
    GitHubReviewPayload,
    GitHubWebhookReceivedSchema,
)
from secondshift.triggers.services import (
    Received,
    RepeatedEvent,
    check_hourly_limit,
    start,
)

REVIEW_ACTIONS = frozenset({"opened", "reopened", "ready_for_review", "synchronize"})
NO_RUNS_STARTED = "No review runs started."


def should_review(event: GitHubPullRequestEvent) -> bool:
    """Whether the event makes a same-repository pull request ready for review."""
    pull_request = event.pull_request
    own_bot = f"{settings.GITHUB_APP_SLUG}{BOT_SUFFIX}".casefold()
    return (
        event.action in REVIEW_ACTIONS
        and not pull_request.draft
        and pull_request.state == "open"
        and pull_request.base_repository == event.repository_id
        and pull_request.head_repository == event.repository_id
        and own_bot not in {event.sender.casefold(), pull_request.author.casefold()}
    )


def admission(
    trigger: JobTrigger, event: GitHubPullRequestEvent, delivery_key: str
) -> Callable[[], None]:
    def admit() -> None:
        # start_run repeats this after taking the job lock.
        if earlier := run_for_github_delivery(trigger.job, delivery_key):
            raise RepeatedEvent(earlier)
        if not github_pull_request_trigger_is_enabled(
            trigger.pk,
            event.installation_id,
            event.repository_id,
            event.pull_request.branch,
        ):
            raise RunRefused("This GitHub pull request trigger is no longer enabled.")
        trigger.job.refresh_from_db()
        if TriggerKind.GITHUB_PULL_REQUEST not in trigger.job.triggers:
            raise RunRefused(
                "The job no longer declares a GitHub pull request trigger."
            )
        check_hourly_limit(trigger)

    return admit


def combined_response(
    results: list[Received],
) -> tuple[int, GitHubWebhookReceivedSchema]:
    """One answer for every job the event reached.

    A run that could not be queued comes first, so GitHub shows the delivery as
    failed. Then any started run, then the first refusal.
    """
    run_ids = [
        result.run.pk for result in results if result.status == 202 and result.run
    ]
    if failed := next((result for result in results if result.status == 503), None):
        return 503, GitHubWebhookReceivedSchema(detail=failed.detail, run_ids=run_ids)
    if run_ids:
        return 202, GitHubWebhookReceivedSchema(
            detail="Review runs started.", run_ids=run_ids
        )
    if refused := next((result for result in results if result.status != 200), None):
        return refused.status, GitHubWebhookReceivedSchema(detail=refused.detail)
    return 200, GitHubWebhookReceivedSchema(detail=NO_RUNS_STARTED)


def receive_github(
    headers: Mapping[str, str], body: bytes
) -> tuple[int, GitHubWebhookReceivedSchema]:
    """Check one App delivery and start each job whose trigger it matches."""
    try:
        event = parse_pull_request_webhook(
            headers, body, secret=settings.GITHUB_APP_WEBHOOK_SECRET
        )
    except InvalidWebhookSignature as error:
        return 401, GitHubWebhookReceivedSchema(detail=str(error))
    except InvalidPullRequestEvent as error:
        return 400, GitHubWebhookReceivedSchema(detail=str(error))
    if event is None or not should_review(event):
        return 200, GitHubWebhookReceivedSchema(detail=NO_RUNS_STARTED)

    # GitHub signs the body. An unsigned delivery header cannot change this key.
    delivery_key = hashlib.sha256(body).hexdigest()
    pull_request = event.pull_request
    payload = GitHubReviewPayload(
        number=event.number,
        base_sha=pull_request.base_sha,
        head_sha=pull_request.head_sha,
    )
    content = payload.model_dump_json().encode()
    triggers = github_pull_request_triggers(
        event.installation_id, event.repository_id, pull_request.branch
    )
    return combined_response(
        [
            start(
                trigger, content, delivery_key, admission(trigger, event, delivery_key)
            )
            for trigger in triggers
            if TriggerKind.GITHUB_PULL_REQUEST in trigger.job.triggers
        ]
    )
