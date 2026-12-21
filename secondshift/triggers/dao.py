"""Queries and writes on job triggers and the requests they receive."""

from datetime import datetime

from django.db import transaction
from django.db.models import Count, F, OuterRef, QuerySet, Subquery
from django.db.models.functions import Coalesce

from secondshift.connections.models import Connection
from secondshift.jobs.manifest import TriggerKind
from secondshift.jobs.models import Job
from secondshift.repositories.models import Repository
from secondshift.runs.dao import active_runs
from secondshift.runs.inputs import RunRequest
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
        trim_events(trigger, outcome, keep)


def trim_events(trigger: JobTrigger, outcome: str, keep: int) -> None:
    stale = (
        trigger.events.filter(outcome=outcome)
        .order_by("-received_at", "-pk")
        .values_list("pk", flat=True)[keep:]
    )
    TriggerEvent.objects.filter(pk__in=list(stale)).delete()


def waiting_requests() -> QuerySet[TriggerEvent]:
    return TriggerEvent.objects.filter(outcome=TriggerEvent.Outcome.WAITING)


def add_waiting_request(trigger: JobTrigger, reason: str, request: RunRequest) -> None:
    TriggerEvent.objects.create(
        trigger=trigger,
        outcome=TriggerEvent.Outcome.WAITING,
        reason=reason,
        subject=request.subject,
        repeat_key=request.repeat_key or "",
        occurred_at=request.occurred_at,
        body=request.body,
    )


def waiting_request(trigger: JobTrigger, subject: str) -> TriggerEvent | None:
    """The trigger's waiting request about this subject, if any."""
    return waiting_requests().filter(trigger=trigger, subject=subject).first()


def trigger_waiting_requests(trigger: JobTrigger) -> list[TriggerEvent]:
    return list(waiting_requests().filter(trigger=trigger).defer("body"))


def waiting_request_count(job: Job) -> int:
    """How many requests wait for the job, over all its triggers."""
    return waiting_requests().filter(trigger__job=job).count()


def waiting_subjects(job: Job) -> set[str]:
    """What the job's waiting requests are about, over all its triggers."""
    requests = waiting_requests().filter(trigger__job=job)
    return set(requests.values_list("subject", flat=True))


def requests_for_free_jobs() -> list[TriggerEvent]:
    """Waiting requests whose job may start another run, oldest first, without
    bodies."""
    active = (
        active_runs()
        .filter(job_id=OuterRef("trigger__job_id"))
        .order_by()
        .values("job_id")
        .annotate(count=Count("pk"))
        .values("count")
    )
    return list(
        waiting_requests()
        .annotate(active=Coalesce(Subquery(active), 0))
        .filter(active__lt=F("trigger__job__max_parallel_runs"))
        .select_related("trigger__job")
        .defer("body")
        .order_by("received_at", "pk")
    )


def lock_waiting_request(event_id: int) -> TriggerEvent | None:
    """Lock the request while it still waits, with its trigger, job and repository."""
    return (
        waiting_requests()
        .select_for_update(of=("self",))
        .select_related("trigger__job__repository")
        .filter(pk=event_id)
        .first()
    )


def settle_waiting_request(
    event: TriggerEvent, outcome: str, reason: str, run: Run | None, keep: int
) -> None:
    """Take a request out of the queue and record what became of it.

    Changes nothing when it no longer waits.
    """
    with transaction.atomic():
        waiting_requests().filter(pk=event.pk).update(
            outcome=outcome,
            reason=reason,
            run=run,
            subject="",
            repeat_key="",
            occurred_at=None,
            body=None,
        )
        trim_events(event.trigger, outcome, keep)


def has_recent_event(
    trigger: JobTrigger, outcome: str, reason: str, since: datetime
) -> bool:
    """Whether the trigger recorded this outcome and reason since then."""
    return trigger.events.filter(
        outcome=outcome, reason=reason, received_at__gte=since
    ).exists()


def recent_events(trigger: JobTrigger, limit: int) -> list[TriggerEvent]:
    """The trigger's newest requests, newest first."""
    return list(trigger.events.defer("body")[:limit])
