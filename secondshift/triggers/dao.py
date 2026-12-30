"""Queries and writes on job triggers and the requests they receive."""

from datetime import datetime

from django.db import transaction
from django.db.models import Count, F, OuterRef, Q, QuerySet, Subquery
from django.db.models.functions import Coalesce
from django.utils import timezone

from secondshift.github.statuses import MAX_CONTEXT_CHARS, CommitState
from secondshift.jobs.manifest import TriggerKind
from secondshift.jobs.models import Job
from secondshift.runs.dao import active_runs
from secondshift.runs.inputs import RunRequest
from secondshift.runs.models import Run
from secondshift.triggers.models import JobTrigger, ReviewStatus, TriggerEvent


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


def pull_request_trigger(job: Job) -> JobTrigger:
    """The job's GitHub pull request trigger, created when it is first needed."""
    trigger, _ = JobTrigger.objects.get_or_create(
        job=job,
        kind=TriggerKind.GITHUB_PULL_REQUEST,
        # The GitHub App's webhook secret covers it, and looking needs none.
        defaults={"secret": "", "secret_rotated_at": timezone.now()},
    )
    return trigger


def save_webhook_secret(job: Job, secret: str) -> JobTrigger:
    """Set the webhook trigger's secret, creating the trigger the first time."""
    trigger, _ = JobTrigger.objects.update_or_create(
        job=job,
        kind=TriggerKind.WEBHOOK,
        defaults={"secret": secret, "secret_rotated_at": timezone.now()},
    )
    return trigger


def save_seen_commits(trigger: JobTrigger, commits: dict[str, str]) -> None:
    trigger.seen_commits = commits
    trigger.save(update_fields=["seen_commits"])


def forget_seen_commits(except_for: list[JobTrigger]) -> None:
    """Make the other triggers' next look a first one again."""
    JobTrigger.objects.filter(seen_commits__isnull=False).exclude(
        pk__in=[trigger.pk for trigger in except_for]
    ).update(seen_commits=None)


def save_check_error(triggers: list[JobTrigger], error: str) -> None:
    """Why the last look for pull requests failed. Empty after one that worked."""
    JobTrigger.objects.filter(pk__in=[trigger.pk for trigger in triggers]).exclude(
        check_error=error[:500]
    ).update(check_error=error[:500])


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
        .select_related("trigger__job__workspace")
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


def waiting_reviews() -> list[TriggerEvent]:
    """Pull request commits in the queue of a job that comments on them."""
    return list(
        waiting_requests()
        .filter(
            trigger__kind=TriggerKind.GITHUB_PULL_REQUEST,
            trigger__job__comment_on_pull_request=True,
        )
        .select_related(
            "trigger__job__workspace",
            "trigger__job__repository__workspace",
            "trigger__job__repository__github_connection",
        )
        .defer("body")
        .order_by("received_at", "pk")
    )


def unsettled_statuses() -> list[ReviewStatus]:
    """Statuses that GitHub shows as pending, or that could not be posted."""
    return list(
        ReviewStatus.objects.filter(
            Q(state__in=("", CommitState.PENDING)) | Q(retry_at__isnull=False)
        ).select_related(
            "job__workspace",
            "job__repository__workspace",
            "job__repository__github_connection",
        )
    )


def review_status(job: Job, repeat_key: str, context: str) -> ReviewStatus:
    """The commit's status, created under this name when it is first needed."""
    status, _ = ReviewStatus.objects.get_or_create(
        job=job,
        repeat_key=repeat_key,
        defaults={"context": context[:MAX_CONTEXT_CHARS]},
    )
    # The caller already loaded the job with its repository.
    status.job = job
    return status


def delete_review_statuses(job: Job, repeat_key: str) -> None:
    ReviewStatus.objects.filter(job=job, repeat_key=repeat_key).delete()


def forget_settled_statuses(before: datetime) -> None:
    """Drop the statuses whose final state was posted before this time."""
    ReviewStatus.objects.filter(
        state__in=(CommitState.SUCCESS, CommitState.ERROR),
        retry_at__isnull=True,
        updated_at__lt=before,
    ).delete()
