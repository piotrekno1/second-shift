"""Set up job triggers, and start runs from the requests they receive.

The repository names the trigger, and pausing the job stops it. A webhook also
needs a URL and secret, created on the job page. GitHub pull requests use the
GitHub App's webhook.
"""

import logging
import secrets
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from secondshift.connections.github import usable_source
from secondshift.connections.github_app import github_app
from secondshift.connections.models import Connection
from secondshift.jobs.dao import lock_job
from secondshift.jobs.manifest import TriggerKind, WebhookManifest, duration_seconds
from secondshift.jobs.models import JOB_REMOVED, Job
from secondshift.runs.constants import RunStart
from secondshift.runs.dao import (
    active_run_about,
    active_subjects,
    run_for_repeat_key,
    started_run_count,
)
from secondshift.runs.inputs import RunRequest
from secondshift.runs.models import Run
from secondshift.runs.orchestration.dispatch import RunEnqueueFailed
from secondshift.runs.services import RunInProgress, RunNotReady, RunRefused, start_run
from secondshift.runs.stopping import cancel_run
from secondshift.runs.usage_waits import USAGE_AGAIN, job_is_held
from secondshift.triggers.dao import (
    add_event,
    add_waiting_request,
    has_recent_event,
    job_trigger,
    pull_request_trigger,
    save_webhook_secret,
    settle_waiting_request,
    waiting_request,
    waiting_request_count,
    waiting_subjects,
)
from secondshift.triggers.filters import (
    parse_body,
    repeat_key,
    skip_reason,
)
from secondshift.triggers.models import JobTrigger, TriggerEvent
from secondshift.triggers.verification import verify

logger = logging.getLogger(__name__)

# A failed sign-in is recorded at most this often, so guessing cannot flood
# the log.
UNAUTHORIZED_RECORD_SECONDS = 60

# Secret scanners can match trigger secrets by this prefix.
SECRET_PREFIX = "sst_"

ENQUEUE_RETRY_SECONDS = 60

JOB_PAUSED = "This job is paused."
# What a waiting request waits for.
JOB_FREE = "the job is free"


class TriggerError(Exception):
    pass


@dataclass(frozen=True)
class TriggerChange:
    trigger: JobTrigger
    # Only when a secret was just created or rotated. It is shown once.
    secret: str | None = None


@dataclass(frozen=True)
class TriggerRequest(RunRequest):
    """An accepted request, ready to start a run or wait for one."""

    # What people see the subject called on the job page.
    name: str = ""
    # Whether it makes a run about the same subject pointless, so that run stops.
    replaces_run: bool = False
    # Whether it waits when the trigger is at its hourly cap. For a sender that
    # would not send a refused request again.
    waits_at_cap: bool = False

    def describe(self, text: str) -> str:
        return f"{self.name}: {text}" if self.name else text


@dataclass(frozen=True)
class Received:
    """What a trigger request led to. status is the HTTP status to answer."""

    status: int
    detail: str
    run: Run | None = None
    retry_after: int | None = None


def new_secret() -> str:
    return SECRET_PREFIX + secrets.token_urlsafe(32)


def polls_github(connection: Connection) -> bool:
    """Whether the worker looks for pull requests, because no webhook reports them."""
    if connection.auth_strategy == Connection.AuthStrategy.API_KEY:
        return True
    app = github_app()
    return app is not None and not app.webhook_secret


def github_trigger_problem(job: Job) -> str | None:
    """Why pull requests cannot start this job, or None if they can."""
    connection = job.repository.github_connection
    if not job.repository.is_github or connection is None:
        return "GitHub pull request triggers need a repository connected to GitHub."
    if connection.workspace_id != job.workspace_id or not usable_source(connection):
        return "The repository's GitHub connection is disconnected. Reconnect it."
    if polls_github(connection):
        if settings.REPOSITORY_SYNC_INTERVAL_SECONDS <= 0:
            return (
                "This server gets no pull request events for the repository, and "
                "its automatic sync is off."
            )
        return None
    return "This server has no GitHub App." if github_app() is None else None


def require_named(job: Job, kind: TriggerKind) -> None:
    if kind not in job.triggers:
        raise TriggerError(
            f"The job's configuration does not name a {kind} trigger. "
            f"Add triggers: [{kind}] to the job in .secondshift.yaml."
        )


def rotate_secret(job: Job, kind: TriggerKind) -> TriggerChange:
    """Give the webhook trigger a new secret, and a URL the first time.

    Requests signed with the old secret are refused.
    """
    if kind != TriggerKind.WEBHOOK:
        raise TriggerError("The GitHub App webhook secret is managed by the server.")
    require_named(job, kind)
    secret = new_secret()
    return TriggerChange(save_webhook_secret(job, secret), secret)


def set_runs_per_hour(job: Job, kind: TriggerKind, value: int | None) -> JobTrigger:
    """Set the trigger's hourly cap. None goes back to the server default."""
    require_named(job, kind)
    if kind == TriggerKind.GITHUB_PULL_REQUEST:
        trigger = pull_request_trigger(job)
    elif (existing := job_trigger(job, kind)) is None:
        raise TriggerError("Create the webhook's secret first.")
    else:
        trigger = existing
    ceiling = settings.TRIGGER_MAX_RUNS_PER_HOUR_CEILING
    if value is not None and value > ceiling:
        raise TriggerError(f"This server allows at most {ceiling} runs per hour.")
    trigger.max_runs_per_hour = value
    trigger.save(update_fields=["max_runs_per_hour", "updated_at"])
    return trigger


def record(
    trigger: JobTrigger, outcome: str, reason: str = "", run: Run | None = None
) -> None:
    """Keep the event, and only the newest few of each outcome for each trigger.

    Kept per outcome, so a flood of refusals never pushes out started runs.
    """
    add_event(trigger, outcome, reason[:500], run, settings.TRIGGER_EVENTS_KEPT)


def settle(
    event: TriggerEvent, outcome: str, reason: str = "", run: Run | None = None
) -> None:
    """Take a waiting request out of the queue and record what became of it."""
    settle_waiting_request(
        event, outcome, reason[:500], run, settings.TRIGGER_EVENTS_KEPT
    )


def refuse(trigger: JobTrigger, status: int, reason: str) -> Received:
    record(trigger, TriggerEvent.Outcome.REFUSED, reason)
    return Received(status, reason)


def ignore(trigger: JobTrigger, reason: str) -> Received:
    """Answer 2xx, so the sender does not retry a request the job skips."""
    record(trigger, TriggerEvent.Outcome.IGNORED, reason)
    return Received(200, reason)


def refuse_unauthorized(trigger: JobTrigger, reason: str) -> Received:
    since = timezone.now() - timedelta(seconds=UNAUTHORIZED_RECORD_SECONDS)
    if not has_recent_event(trigger, TriggerEvent.Outcome.REFUSED, reason, since):
        record(trigger, TriggerEvent.Outcome.REFUSED, reason)
    return Received(401, reason)


def runs_per_hour(trigger: JobTrigger | None) -> int:
    """The owner's cap or the server default, never above the server ceiling."""
    chosen = (trigger and trigger.max_runs_per_hour) or (
        settings.TRIGGER_MAX_RUNS_PER_HOUR
    )
    return min(chosen, settings.TRIGGER_MAX_RUNS_PER_HOUR_CEILING)


def earlier_run(job: Job, key: str, webhook: WebhookManifest) -> Run | None:
    """A run for the same event that is active or finished within the window."""
    since = timezone.now() - timedelta(seconds=duration_seconds(webhook.window))
    return run_for_repeat_key(job, key, since)


def repeat_reason(run: Run) -> str:
    return f"Repeat of the event that started run #{run.pk}."


def refused_reason(error: RunRefused) -> str:
    if isinstance(error, RunNotReady):
        return "The job is not ready: " + " ".join(error.problems)
    return str(error)


def trigger_problem(trigger: JobTrigger) -> str | None:
    """Why the trigger itself cannot start a run, whatever the request says."""
    job = trigger.job
    if job.repository.removed_at is not None:
        return "The job's repository was removed."
    if job.removed_at is not None:
        return JOB_REMOVED
    if not job.enabled:
        return JOB_PAUSED
    if trigger.kind not in job.triggers:
        return f"The job's configuration no longer names a {trigger.kind} trigger."
    if trigger.kind == TriggerKind.GITHUB_PULL_REQUEST:
        return github_trigger_problem(job)
    return None


class RepeatedEvent(RunRefused):
    """The request repeats the event that started an earlier run."""

    def __init__(self, run: Run) -> None:
        super().__init__(repeat_reason(run))
        self.run = run


class HourlyLimitReached(RunRefused):
    """The trigger already started as many runs as it may this hour."""


class MustWait(RunRefused):
    """The request can't start yet and goes in the queue."""

    def __init__(self, until: str) -> None:
        super().__init__(f"Waiting until {until}.")
        self.until = until


def check_turn(job: Job) -> None:
    """Raise MustWait unless a new request may start before the waiting ones."""
    if job_is_held(job):
        raise MustWait(USAGE_AGAIN)
    # Requests that only wait for a run about the same thing are not ahead.
    if waiting_subjects(job) - active_subjects(job):
        raise MustWait(JOB_FREE)


def run_source(trigger: JobTrigger) -> RunStart:
    if trigger.kind == TriggerKind.GITHUB_PULL_REQUEST:
        return RunStart.GITHUB_PULL_REQUEST
    return RunStart.WEBHOOK


def check_hourly_limit(trigger: JobTrigger) -> None:
    limit = runs_per_hour(trigger)
    started = started_run_count(
        trigger.job,
        run_source(trigger),
        timezone.now() - timedelta(hours=1),
    )
    if started >= limit:
        runs = "run" if limit == 1 else "runs"
        raise HourlyLimitReached(
            f"This trigger already started {limit} {runs} in the last hour."
        )


def admission(
    trigger: JobTrigger, key: str | None, webhook: WebhookManifest
) -> Callable[[], None]:
    """The repeat and hourly checks, which start_run repeats under the job lock.

    A request that passed them can wait for the lock while another run starts
    and finishes. Checking again under the lock counts that run.
    """

    def admit() -> None:
        if key is not None and (earlier := earlier_run(trigger.job, key, webhook)):
            raise RepeatedEvent(earlier)
        check_hourly_limit(trigger)

    return admit


def repeat_or_older(
    request: TriggerRequest, active: Run | None, waiting: TriggerEvent | None
) -> str | None:
    """Why the active run or the waiting request already covers this one."""
    key = request.repeat_key
    if active and key and active.inputs.repeat_key == key:
        return repeat_reason(active)
    if waiting and key and waiting.repeat_key == key:
        return "Repeat of a request that is already waiting."
    known = [active and active.inputs.occurred_at, waiting and waiting.occurred_at]
    if request.occurred_at and any(at and at > request.occurred_at for at in known):
        return request.describe("A newer event arrived first.")
    return None


def stop_replaced_run(run: Run) -> None:
    message = "Stopped because a newer commit replaced it."
    try:
        cancel_run(run, message, summary=message)
    except RunRefused:
        # It finished meanwhile.
        logger.info("run %s finished before it could be replaced", run.pk)


@transaction.atomic
def queue_request(trigger: JobTrigger, request: TriggerRequest, until: str) -> Received:
    """Keep the request until it may start. See waiting.start_waiting_requests."""
    lock_job(trigger.job)
    active = active_run_about(trigger.job, request.subject)
    waiting = waiting_request(trigger, request.subject)
    if reason := repeat_or_older(request, active, waiting):
        return ignore(trigger, reason)
    if waiting:
        reason = request.describe("Replaced by a newer request.")
        settle(waiting, TriggerEvent.Outcome.SUPERSEDED, reason)
    elif waiting_request_count(trigger.job) >= settings.TRIGGER_MAX_WAITING:
        reason = f"{settings.TRIGGER_MAX_WAITING} requests already wait for this job."
        return refuse(trigger, 409, request.describe(reason))
    if active and request.replaces_run:
        stop_replaced_run(active)
    reason = request.describe(f"Waiting until {until}.")
    add_waiting_request(trigger, reason, request)
    return Received(202, reason)


@transaction.atomic
def drop_outdated_request(trigger: JobTrigger, request: TriggerRequest) -> None:
    """Take an older waiting request about the same thing out of the queue.

    A pull request can go back to a commit that already has its review. The
    commit that waits is then no longer the one to review. It stays unless this
    request is surely newer, so a repeated event never drops a wanted review.
    """
    lock_job(trigger.job)
    waiting = waiting_request(trigger, request.subject)
    if waiting is None or not request.occurred_at or not waiting.occurred_at:
        return
    if request.occurred_at <= waiting.occurred_at:
        return
    reason = request.describe("Replaced by a commit that was already reviewed.")
    settle(waiting, TriggerEvent.Outcome.SUPERSEDED, reason)


def start(
    trigger: JobTrigger, request: TriggerRequest, admit: Callable[[], None]
) -> Received:
    """Start a run for the request, or queue it while the job is busy or its
    subscription has no usage left."""
    job = trigger.job

    def admit_in_turn() -> None:
        admit()
        check_turn(job)

    try:
        # Checked first without the lock, so a repeat or a capped trigger
        # answers before the job's state is looked at.
        admit_in_turn()
        run = start_run(job, run_source(trigger), request, admit=admit_in_turn)
    except RepeatedEvent as error:
        if request.replaces_run:
            drop_outdated_request(trigger, request)
        return ignore(trigger, str(error))
    except HourlyLimitReached as error:
        # Refusing a newer request would leave the outdated one to run instead.
        if request.waits_at_cap or waiting_request(trigger, request.subject):
            return queue_request(
                trigger, request, until="the hourly cap allows another run"
            )
        return refuse(trigger, 429, str(error))
    except MustWait as error:
        return queue_request(trigger, request, until=error.until)
    except RunInProgress:
        return queue_request(trigger, request, until=JOB_FREE)
    except RunRefused as error:
        return refuse(trigger, 409, refused_reason(error))
    except RunEnqueueFailed as error:
        reason = "The run could not be queued."
        record(trigger, TriggerEvent.Outcome.REFUSED, reason, run=error.run)
        return Received(503, reason, error.run, retry_after=ENQUEUE_RETRY_SECONDS)
    record(trigger, TriggerEvent.Outcome.STARTED, run=run)
    return Received(202, "Run started.", run)


def receive(trigger: JobTrigger, headers: Mapping[str, str], body: bytes) -> Received:
    """Check one request and start a run if everything allows it.

    In order: the secret, the trigger, the job's webhook settings (skip and
    repeats), the hourly cap, then the job itself.
    """
    verdict = verify(
        headers,
        body,
        trigger.secret,
        now=time.time(),
        max_age_seconds=settings.TRIGGER_SIGNATURE_MAX_AGE_SECONDS,
    )
    if not verdict.ok:
        return refuse_unauthorized(trigger, verdict.reason)
    if problem := trigger_problem(trigger):
        return refuse(trigger, 409, problem)
    declared = trigger.job.webhook_settings
    data = parse_body(body) if declared else None
    webhook = declared or WebhookManifest()
    if reason := skip_reason(data, webhook.skip_when):
        return ignore(trigger, reason)
    key = repeat_key(data, webhook.repeat_key)
    # Different events run and wait separately. Without a key they cannot be
    # told apart, so one runs at a time and only the newest waits.
    request = TriggerRequest(body, repeat_key=key, subject=key or "")
    return start(trigger, request, admission(trigger, key, webhook))
