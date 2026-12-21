"""Admit signed GitHub App pull request events as runs of approved jobs."""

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
from secondshift.runs.dao import run_for_review
from secondshift.runs.inputs import PullRequestPayload
from secondshift.runs.services import RunRefused
from secondshift.triggers.dao import (
    github_pull_request_trigger_is_enabled,
    github_pull_request_triggers,
    waiting_request,
)
from secondshift.triggers.models import JobTrigger, TriggerEvent
from secondshift.triggers.schemas import GitHubWebhookReceivedSchema
from secondshift.triggers.services import (
    Received,
    RepeatedEvent,
    TriggerRequest,
    check_hourly_limit,
    settle,
    start,
)

REVIEW_ACTIONS = frozenset({"opened", "reopened", "ready_for_review", "synchronize"})
# A review that still waits is no longer wanted after these.
WITHDRAW_ACTIONS = frozenset({"closed", "converted_to_draft"})
NO_RUNS_STARTED = "No review runs started."
# Keeps the whole payload under TRIGGER_PAYLOAD_MAX_BYTES, even when every
# character is escaped in JSON.
MAX_TITLE_CHARS = 256
MAX_DESCRIPTION_CHARS = 10_000
DESCRIPTION_CUT = "\n[... description cut by SecondShift ...]"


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


def review_key(event: GitHubPullRequestEvent) -> str:
    """One commit of a pull request, however many events report it."""
    return f"pull/{event.number}@{event.pull_request.head_sha}"


def shortened(description: str) -> str:
    if len(description) <= MAX_DESCRIPTION_CHARS:
        return description
    return description[:MAX_DESCRIPTION_CHARS] + DESCRIPTION_CUT


def review_request(event: GitHubPullRequestEvent) -> TriggerRequest:
    """What a run gets, and how the queue knows the pull request and its commit."""
    pull_request = event.pull_request
    payload = PullRequestPayload(
        number=event.number,
        title=pull_request.title[:MAX_TITLE_CHARS],
        description=shortened(pull_request.body or ""),
        base_sha=pull_request.base_sha,
        head_sha=pull_request.head_sha,
    )
    return TriggerRequest(
        payload.model_dump_json().encode(),
        repeat_key=review_key(event),
        subject=f"pull/{event.number}",
        occurred_at=pull_request.updated_at,
        name=f"Pull request #{event.number}",
        replaces_run=True,
    )


def withdraw(trigger: JobTrigger, request: TriggerRequest) -> None:
    """Drop the pull request's waiting review, if it has one."""
    if waiting := waiting_request(trigger, request.subject):
        reason = request.describe("Closed or made a draft before its review started.")
        settle(waiting, TriggerEvent.Outcome.IGNORED, reason)


def admission(trigger: JobTrigger, event: GitHubPullRequestEvent) -> Callable[[], None]:
    def admit() -> None:
        # start_run repeats this after taking the job lock.
        if earlier := run_for_review(trigger.job, review_key(event)):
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
    failed. Then any started run, then a queued review, then the first refusal.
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
    if waiting := next((result for result in results if result.status == 202), None):
        return 202, GitHubWebhookReceivedSchema(detail=waiting.detail)
    if refused := next((result for result in results if result.status != 200), None):
        return refused.status, GitHubWebhookReceivedSchema(detail=refused.detail)
    return 200, GitHubWebhookReceivedSchema(detail=NO_RUNS_STARTED)


def receive_github(
    headers: Mapping[str, str], body: bytes
) -> tuple[int, GitHubWebhookReceivedSchema]:
    """Check one App delivery and start or queue each job whose trigger it matches."""
    try:
        event = parse_pull_request_webhook(
            headers, body, secret=settings.GITHUB_APP_WEBHOOK_SECRET
        )
    except InvalidWebhookSignature as error:
        return 401, GitHubWebhookReceivedSchema(detail=str(error))
    except InvalidPullRequestEvent as error:
        return 400, GitHubWebhookReceivedSchema(detail=str(error))
    if event is None:
        return 200, GitHubWebhookReceivedSchema(detail=NO_RUNS_STARTED)

    request = review_request(event)
    triggers = github_pull_request_triggers(
        event.installation_id, event.repository_id, event.pull_request.branch
    )
    if event.action in WITHDRAW_ACTIONS:
        for trigger in triggers:
            withdraw(trigger, request)
    if not should_review(event):
        return 200, GitHubWebhookReceivedSchema(detail=NO_RUNS_STARTED)
    return combined_response(
        [
            start(trigger, request, admission(trigger, event))
            for trigger in triggers
            if TriggerKind.GITHUB_PULL_REQUEST in trigger.job.triggers
        ]
    )
