from django.conf import settings

from secondshift.jobs.manifest import TriggerKind, WebhookManifest
from secondshift.jobs.models import Job
from secondshift.triggers.dao import recent_events
from secondshift.triggers.models import JobTrigger
from secondshift.triggers.schemas import (
    TriggerChangeSchema,
    TriggerEventSchema,
    TriggerSchema,
)
from secondshift.triggers.services import (
    TriggerChange,
    github_trigger_problem,
    polls_github,
    runs_per_hour,
)

# How many received requests the job page shows for each trigger.
EVENTS_SHOWN = 20


def trigger_url(trigger: JobTrigger) -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/api/triggers/{trigger.public_id}"


def grouped_events(trigger: JobTrigger) -> list[TriggerEventSchema]:
    """The newest requests, with repeats of the same outcome and reason folded
    into one row at their newest time. Rows for started runs stay apart.

    A burst of ignored repeats, even for several alerts at once, would
    otherwise push the runs they repeat out of view.
    """
    groups: list[TriggerEventSchema] = []
    folded: dict[tuple[str, str], TriggerEventSchema] = {}
    for event in recent_events(trigger, settings.TRIGGER_EVENTS_KEPT * 3):
        key = (event.outcome, event.reason)
        if event.run_id is None and key in folded:
            folded[key].count += 1
            continue
        if len(groups) == EVENTS_SHOWN:
            continue
        row = TriggerEventSchema(
            id=event.pk,
            outcome=event.outcome,
            reason=event.reason,
            run_id=event.run_id,
            received_at=event.received_at,
        )
        groups.append(row)
        if event.run_id is None:
            folded[key] = row
    return groups


def pull_request_problem(job: Job, trigger: JobTrigger | None) -> str | None:
    """What stops pull requests now, or what the worker's last look ran into."""
    if problem := github_trigger_problem(job):
        return problem
    # An error from before events arrived by webhook no longer matters.
    if trigger and check_interval(job) is not None:
        return trigger.check_error or None
    return None


def check_interval(job: Job) -> int | None:
    """How often the worker looks for pull requests. None when events arrive."""
    connection = job.repository.github_connection
    if connection is None or not polls_github(connection):
        return None
    return settings.REPOSITORY_SYNC_INTERVAL_SECONDS


def serialize_trigger(
    job: Job, kind: TriggerKind, trigger: JobTrigger | None
) -> TriggerSchema:
    events = grouped_events(trigger) if trigger else []
    uses_job_secret = kind == TriggerKind.WEBHOOK
    webhook_trigger = trigger if uses_job_secret else None
    webhook = (job.webhook_settings if uses_job_secret else None) or WebhookManifest()
    return TriggerSchema(
        kind=kind,
        declared=kind in job.triggers,
        problem=None if uses_job_secret else pull_request_problem(job, trigger),
        checked_every_seconds=None if uses_job_secret else check_interval(job),
        url=trigger_url(webhook_trigger) if webhook_trigger else None,
        secret_rotated_at=webhook_trigger.secret_rotated_at
        if webhook_trigger
        else None,
        events=events,
        runs_per_hour=runs_per_hour(trigger),
        custom_runs_per_hour=trigger.max_runs_per_hour if trigger else None,
        default_runs_per_hour=settings.TRIGGER_MAX_RUNS_PER_HOUR,
        max_runs_per_hour=settings.TRIGGER_MAX_RUNS_PER_HOUR_CEILING,
        skip_when=webhook.skip_when,
        repeat_key=webhook.repeat_key,
        repeat_window=webhook.window if webhook.repeat_key else None,
    )


def serialize_job_triggers(job: Job) -> list[TriggerSchema]:
    """Every trigger the job names, and any set up earlier that it no longer names."""
    existing = {TriggerKind(item.kind): item for item in job.job_triggers.all()}
    kinds = [TriggerKind(kind) for kind in job.triggers] + [
        kind for kind in existing if kind not in job.triggers
    ]
    return [serialize_trigger(job, kind, existing.get(kind)) for kind in kinds]


def serialize_change(job: Job, change: TriggerChange) -> TriggerChangeSchema:
    trigger = change.trigger
    return TriggerChangeSchema(
        trigger=serialize_trigger(job, TriggerKind(trigger.kind), trigger),
        secret=change.secret,
    )
