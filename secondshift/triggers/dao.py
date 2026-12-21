"""Queries and writes on job triggers and the requests they receive."""

from datetime import datetime

from django.db import transaction
from django.db.models import F, QuerySet

from secondshift.connections.models import Connection
from secondshift.jobs.manifest import TriggerKind
from secondshift.jobs.models import Job
from secondshift.repositories.models import Repository
from secondshift.runs.models import Run
from secondshift.triggers.models import JobTrigger, TriggerEvent


def trigger_for_url(public_id: str) -> JobTrigger | None:
    """The trigger behind a public webhook URL, with its job and repository."""
    return (
        JobTrigger.objects.select_related("job__repository")
        .filter(public_id=public_id, kind=TriggerKind.WEBHOOK)
        .first()
    )


def job_trigger(job: Job, kind: str) -> JobTrigger | None:
    """The job's trigger of this kind, if it was ever set up."""
    return JobTrigger.objects.filter(job=job, kind=kind).first()


def github_pull_request_trigger_query(
    installation_id: int, repository_id: int, branch: str
) -> QuerySet[JobTrigger]:
    return JobTrigger.objects.filter(
        kind=TriggerKind.GITHUB_PULL_REQUEST,
        enabled=True,
        job__removed_at__isnull=True,
        job__workspace_id=F("job__repository__workspace_id"),
        job__repository__source_type=Repository.SourceType.GITHUB,
        job__repository__removed_at__isnull=True,
        job__repository__enabled=True,
        job__repository__external_id=str(repository_id),
        job__repository__default_branch=branch,
        job__repository__github_connection__provider=Connection.Provider.GITHUB,
        job__repository__github_connection__kind=Connection.Kind.SOURCE,
        job__repository__github_connection__auth_strategy=Connection.AuthStrategy.MANAGED,
        job__repository__github_connection__status=Connection.Status.CONNECTED,
        job__repository__github_connection__external_account_id=str(installation_id),
        job__repository__github_connection__workspace_id=F(
            "job__repository__workspace_id"
        ),
    ).select_related("job__repository")


def github_pull_request_triggers(
    installation_id: int, repository_id: int, branch: str
) -> list[JobTrigger]:
    return list(
        github_pull_request_trigger_query(installation_id, repository_id, branch)
    )


def github_pull_request_trigger_is_enabled(
    trigger_id: int, installation_id: int, repository_id: int, branch: str
) -> bool:
    return (
        github_pull_request_trigger_query(installation_id, repository_id, branch)
        .filter(pk=trigger_id)
        .exists()
    )


def create_trigger(
    job: Job, kind: str, secret: str, secret_rotated_at: datetime
) -> JobTrigger:
    """Set up an enabled trigger with its first secret."""
    return JobTrigger.objects.create(
        job=job,
        kind=kind,
        secret=secret,
        enabled=True,
        secret_rotated_at=secret_rotated_at,
    )


def add_event(
    trigger: JobTrigger, outcome: str, reason: str, run: Run | None, keep: int
) -> None:
    """Record a request, keeping only the newest `keep` events of its outcome."""
    with transaction.atomic():
        TriggerEvent.objects.create(
            trigger=trigger, outcome=outcome, reason=reason, run=run
        )
        stale = (
            trigger.events.filter(outcome=outcome)
            .order_by("-received_at", "-pk")
            .values_list("pk", flat=True)[keep:]
        )
        TriggerEvent.objects.filter(pk__in=list(stale)).delete()


def has_recent_event(
    trigger: JobTrigger, outcome: str, reason: str, since: datetime
) -> bool:
    """Whether the trigger recorded this outcome and reason since then."""
    return trigger.events.filter(
        outcome=outcome, reason=reason, received_at__gte=since
    ).exists()


def recent_events(trigger: JobTrigger, limit: int) -> list[TriggerEvent]:
    """The trigger's newest requests, newest first."""
    return list(trigger.events.all()[:limit])
