"""Admit signed GitHub App pull request events as runs of approved jobs."""

from collections.abc import Callable, Iterable, Mapping

from secondshift.connections.github_app import github_app
from secondshift.github.app import AppCredentials
from secondshift.github.authors import BOT_SUFFIX
from secondshift.github.webhooks import (
    GitHubPullRequest,
    GitHubPullRequestEvent,
    InvalidPullRequestEvent,
    InvalidWebhookSignature,
    parse_pull_request_webhook,
)
from secondshift.jobs.dao import pull_request_jobs
from secondshift.jobs.models import Job
from secondshift.runs.dao import run_for_review
from secondshift.runs.pull_request import review_request
from secondshift.runs.services import RunRefused
from secondshift.triggers.dao import (
    pull_request_trigger,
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


def own_bot(app: AppCredentials, login: str) -> bool:
    return login.casefold() == f"{app.slug}{BOT_SUFFIX}".casefold()


def ready_for_review(
    pull_request: GitHubPullRequest, repository_id: int, app: AppCredentials | None
) -> bool:
    """An open pull request from the repository itself that the App did not open."""
    return (
        not pull_request.draft
        and pull_request.state == "open"
        and pull_request.base_repository == repository_id
        and pull_request.head_repository == repository_id
        and not (app and own_bot(app, pull_request.author))
    )


def should_review(app: AppCredentials, event: GitHubPullRequestEvent) -> bool:
    """Whether the event makes a pull request ready for review."""
    return (
        event.action in REVIEW_ACTIONS
        and not own_bot(app, event.sender)
        and ready_for_review(event.pull_request, event.repository_id, app)
    )


def jobs_for(event: GitHubPullRequestEvent) -> list[Job]:
    return pull_request_jobs(
        event.installation_id, event.repository_id, event.pull_request.branch
    )


def pull_request_request(
    number: int, pull_request: GitHubPullRequest
) -> TriggerRequest:
    """What a run gets, and how the queue knows the pull request and its commit."""
    request = review_request(number, pull_request)
    return TriggerRequest(
        request.body,
        # One commit of a pull request, however many times it is reported.
        repeat_key=f"{request.subject}@{pull_request.head_sha}",
        subject=request.subject,
        occurred_at=request.occurred_at,
        name=f"Pull request #{number}",
        replaces_run=True,
        # GitHub and the worker's own checks report a commit once.
        waits_at_cap=True,
    )


def withdraw(waiting: TriggerEvent, number: int) -> None:
    """Drop a pull request's waiting review."""
    reason = (
        f"Pull request #{number}: Closed or made a draft before its review started."
    )
    settle(waiting, TriggerEvent.Outcome.IGNORED, reason)


def admission(
    trigger: JobTrigger,
    request: TriggerRequest,
    current_jobs: Callable[[], Iterable[Job]],
) -> Callable[[], None]:
    """current_jobs finds the jobs that take the pull request, again on each call."""

    def admit() -> None:
        # start_run repeats this after taking the job lock.
        key = request.repeat_key
        if key and (earlier := run_for_review(trigger.job, key)):
            raise RepeatedEvent(earlier)
        if trigger.job not in current_jobs():
            raise RunRefused("The job no longer takes this pull request's events.")
        trigger.job.refresh_from_db()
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
    """Check one App delivery and start or queue each active job that asks for it."""
    app = github_app()
    if app is None:
        return 401, GitHubWebhookReceivedSchema(detail="This server has no GitHub App.")
    try:
        event = parse_pull_request_webhook(headers, body, secret=app.webhook_secret)
    except InvalidWebhookSignature as error:
        return 401, GitHubWebhookReceivedSchema(detail=str(error))
    except InvalidPullRequestEvent as error:
        return 400, GitHubWebhookReceivedSchema(detail=str(error))
    if event is None:
        return 200, GitHubWebhookReceivedSchema(detail=NO_RUNS_STARTED)

    request = pull_request_request(event.number, event.pull_request)
    triggers = [pull_request_trigger(job) for job in jobs_for(event)]
    if event.action in WITHDRAW_ACTIONS:
        for trigger in triggers:
            if waiting := waiting_request(trigger, request.subject):
                withdraw(waiting, event.number)
    if not should_review(app, event):
        return 200, GitHubWebhookReceivedSchema(detail=NO_RUNS_STARTED)
    return combined_response(
        [
            start(
                trigger, request, admission(trigger, request, lambda: jobs_for(event))
            )
            for trigger in triggers
        ]
    )
