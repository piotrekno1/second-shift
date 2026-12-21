"""Admit signed GitHub App pull request events as runs of approved jobs."""

import hashlib
from collections.abc import Callable, Mapping

from django.conf import settings
from pydantic import ValidationError

from secondshift.github.authors import BOT_SUFFIX
from secondshift.jobs.manifest import TriggerKind
from secondshift.runs.dao import run_for_github_delivery
from secondshift.runs.services import RunRefused
from secondshift.triggers.dao import (
    github_pull_request_trigger_is_enabled,
    github_pull_request_triggers,
)
from secondshift.triggers.models import JobTrigger
from secondshift.triggers.schemas import (
    GitHubPullRequestEvent,
    GitHubWebhookReceivedSchema,
)
from secondshift.triggers.services import RepeatedEvent, check_hourly_limit, start
from secondshift.triggers.verification import SIGNATURE_PREFIX, same, signature

GITHUB_WEBHOOK_PATH = "/triggers/github"
EVENT_HEADER = "X-GitHub-Event"
SIGNATURE_HEADER = "X-Hub-Signature-256"
PULL_REQUEST_EVENT = "pull_request"
REVIEW_ACTIONS = frozenset({"opened", "reopened", "ready_for_review", "synchronize"})


def admission(
    trigger: JobTrigger, event: GitHubPullRequestEvent, key: str
) -> Callable[[], None]:
    def admit() -> None:
        # start_run repeats this after taking the job lock.
        if earlier := run_for_github_delivery(trigger.job, key):
            raise RepeatedEvent(earlier)
        if not github_pull_request_trigger_is_enabled(
            trigger.pk, event.installation_id, event.repository_id, event.branch
        ):
            raise RunRefused("This GitHub pull request trigger is no longer enabled.")
        trigger.job.refresh_from_db()
        if TriggerKind.GITHUB_PULL_REQUEST not in trigger.job.triggers:
            raise RunRefused(
                "The job no longer declares a GitHub pull request trigger."
            )
        check_hourly_limit(trigger)

    return admit


def receive_github(
    headers: Mapping[str, str], body: bytes
) -> tuple[int, GitHubWebhookReceivedSchema]:
    secret = settings.GITHUB_APP_WEBHOOK_SECRET
    given = headers.get(SIGNATURE_HEADER, "")
    if not secret or not same(given, SIGNATURE_PREFIX + signature(secret, body, None)):
        return 401, GitHubWebhookReceivedSchema(
            detail="Invalid GitHub webhook signature."
        )
    ignored = GitHubWebhookReceivedSchema(detail="No review runs started.")
    if headers.get(EVENT_HEADER) != PULL_REQUEST_EVENT:
        return 200, ignored
    try:
        event = GitHubPullRequestEvent.model_validate_json(body)
    except ValidationError:
        return 400, GitHubWebhookReceivedSchema(
            detail="Invalid GitHub pull request event."
        )

    own_bot = f"{settings.GITHUB_APP_SLUG}{BOT_SUFFIX}".casefold()
    if (
        event.action not in REVIEW_ACTIONS
        or event.draft
        or event.state != "open"
        or event.base_repository != event.repository_id
        or event.head_repository != event.repository_id
        or own_bot in {event.sender.casefold(), event.author.casefold()}
    ):
        return 200, ignored

    # GitHub signs the body. An unsigned delivery header cannot change this key.
    key = hashlib.sha256(body).hexdigest()
    payload = event.model_dump_json(include={"number", "base_sha", "head_sha"}).encode()
    results = [
        start(trigger, payload, key, admission(trigger, event, key))
        for trigger in github_pull_request_triggers(
            event.installation_id, event.repository_id, event.branch
        )
        if TriggerKind.GITHUB_PULL_REQUEST in trigger.job.triggers
    ]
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
    return 200, ignored
