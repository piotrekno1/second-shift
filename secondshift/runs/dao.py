"""Queries and writes on runs, tasks, run events, deliveries, issues, hand-backs
and leases."""

from collections.abc import Collection, Iterable
from datetime import date, datetime
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import (
    Count,
    Exists,
    F,
    IntegerField,
    Max,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
)
from django.db.models.fields.json import KT
from django.db.models.functions import Cast, Coalesce, TruncDate

from secondshift.agent.image.outcomes import CACHE_READ_DIVISOR
from secondshift.connections.models import Connection
from secondshift.fleet.models import Runner
from secondshift.jobs.dao import current_jobs
from secondshift.jobs.execution_plan import ExecutionPlan
from secondshift.jobs.models import Job
from secondshift.runner_protocol.agents import AgentBackend
from secondshift.runs.constants import (
    AGENT_PROGRESS,
    COMMAND_CALL,
    EVENT_CONNECTION,
    EVENT_NOT_SENT,
    EVENT_OUTPUT_TAIL,
    EVENT_TOOL,
    RunStart,
)
from secondshift.runs.inputs import PULL_REQUEST_SUBJECT
from secondshift.runs.models import (
    AgentLease,
    ConnectionCall,
    Run,
    RunAccessNeed,
    RunDelivery,
    RunEvent,
    RunFailure,
    RunHandBack,
    RunIssue,
    RunMCPSession,
    SessionCleanup,
    Task,
)

# Runs the queue could not hand off. They never started, so they do not count
# as earlier or recent runs.
ENQUEUE_FAILED = Q(failure=RunFailure.NOT_QUEUED)
NEWEST_FIRST = ("-created_at", "-pk")


# Runs


def get_run(run_id: int, *related: str) -> Run:
    """The run with these relations loaded. Raises Run.DoesNotExist when missing."""
    return Run.objects.select_related(*related).get(pk=run_id)


def lock_run(run_id: int, *related: str) -> Run:
    """Lock the run for this transaction, with these relations loaded."""
    return Run.objects.select_for_update().select_related(*related).get(pk=run_id)


def lock_run_in(run_id: int, statuses: Collection[str]) -> Run | None:
    """Lock the run while it is in one of these statuses. None otherwise."""
    return (
        Run.objects.select_for_update().filter(pk=run_id, status__in=statuses).first()
    )


def create_run_record(**fields: Any) -> Run:
    """A run counts against its agent login only when its plan was ready."""
    plan = fields.get("execution_plan")
    if plan:
        typed = ExecutionPlan.model_validate(plan)
        if typed.ready:
            fields["agent_connection_id"] = typed.execution.connection_id
    return Run.objects.create(**fields)


def update_run(run_id: int, **fields: Any) -> None:
    """Save these fields on the run. Its status changes only in runs.transitions."""
    if "status" in fields:
        raise ValueError("Change a run's status through runs.transitions.")
    Run.objects.filter(pk=run_id).update(**fields)


def with_model_usage(runs: QuerySet[Run]) -> QuerySet[Run]:
    """Annotate each run with its model usage totals, and a login run's usage,
    models and turns: from its result, or while it runs, from its progress."""

    def latest(key: str) -> QuerySet[RunEvent]:
        """The run's agent events that have the key, last first."""
        return RunEvent.objects.filter(
            run_id=OuterRef("pk"),
            metadata__backend__in=[
                backend for backend in AgentBackend if not backend.runs_in_worker
            ],
            metadata__has_key=key,
        ).order_by("-pk")

    # A bare number is not JSON text to every database, so turns are cast.
    turns = latest("turns").annotate(value=Cast(KT("metadata__turns"), IntegerField()))
    return runs.annotate(
        agent_usage=Subquery(latest("usage").values("metadata__usage")[:1]),
        agent_models=Subquery(latest("models").values("metadata__models")[:1]),
        agent_turns=Subquery(turns.values("value")[:1], output_field=IntegerField()),
        model_tokens=Sum(
            F("model_usage__input_tokens")
            + F("model_usage__output_tokens")
            + F("model_usage__cache_read_tokens")
            + F("model_usage__cache_write_tokens")
        ),
        # Cached prompt tokens are still input the model read.
        model_input_tokens=Sum(
            F("model_usage__input_tokens")
            + F("model_usage__cache_read_tokens")
            + F("model_usage__cache_write_tokens")
        ),
        model_output_tokens=Sum("model_usage__output_tokens"),
        model_cache_read_tokens=Sum("model_usage__cache_read_tokens"),
        # The gateway's count, request by request: cache reads as a tenth,
        # rounded up. Integer division matches it exactly.
        model_budget_tokens=Sum(
            F("model_usage__input_tokens")
            + F("model_usage__output_tokens")
            + F("model_usage__cache_write_tokens")
            + (F("model_usage__cache_read_tokens") + CACHE_READ_DIVISOR - 1)
            / CACHE_READ_DIVISOR
        ),
        model_requests=Count("model_usage"),
        model_cost_usd=Sum("model_usage__cost_usd"),
        unpriced_requests=Count(
            "model_usage", filter=Q(model_usage__cost_usd__isnull=True)
        ),
    )


def find_workspace_run(workspace_id: int | None, run_id: int) -> Run | None:
    """The workspace's run with its job, task, submitter, repository and usage."""
    return (
        with_model_usage(
            Run.objects.select_related(
                "job__repository", "task__repository", "task__submitted_by"
            )
        )
        .filter(task__repository__workspace_id=workspace_id, pk=run_id)
        .first()
    )


def workspace_runs(workspace_id: int | None) -> QuerySet[Run]:
    """The workspace's job runs and ad hoc tasks."""
    return Run.objects.filter(task__repository__workspace_id=workspace_id)


def onboarding_run(workspace_id: int) -> Run | None:
    runs = workspace_runs(workspace_id).only("status")
    first_success = (
        runs.filter(status=Run.Status.SUCCEEDED).order_by("finished_at", "pk").first()
    )
    return first_success or runs.order_by("-created_at", "-pk").first()


def runs_by_id(run_ids: Iterable[int]) -> dict[int, Run]:
    return Run.objects.in_bulk(list(run_ids))


def job_runs_by_id(job_id: int, run_ids: Iterable[int]) -> dict[int, Run]:
    """These runs, only where they belong to the job."""
    return Run.objects.filter(job_id=job_id).in_bulk(list(run_ids))


def newest_job_runs(job: Job) -> QuerySet[Run]:
    """The job's runs with their repository, newest first."""
    return job.runs.select_related("job__repository").order_by(*NEWEST_FIRST)


def succeeded_run_ids(job: Job, count: int) -> list[int]:
    """The job's newest successful runs, newest first."""
    runs = Run.objects.filter(job=job, status=Run.Status.SUCCEEDED)
    return list(runs.order_by("-created_at").values_list("pk", flat=True)[:count])


def job_run_for_slot(job: Job, scheduled_for: datetime) -> Run | None:
    """The run already created for this scheduled time, if any."""
    return job.runs.filter(scheduled_for=scheduled_for).first()


def active_runs() -> QuerySet[Run]:
    """Runs that have not finished yet."""
    return Run.objects.filter(status__in=Run.ACTIVE_STATUSES)


def active_job_runs(job: Job) -> list[Run]:
    """The job's unfinished runs, newest first."""
    return list(active_runs().filter(job=job).order_by("-pk"))


def logins_with_dispatched_runs(login_ids: Collection[int]) -> set[int]:
    """Which of these logins have an unfinished run the queue already took."""
    runs = active_runs().filter(agent_connection_id__in=login_ids)
    dispatched = runs.exclude(dbos_workflow_id="").order_by()
    return set(dispatched.values_list("agent_connection_id", flat=True).distinct())


def save_queued_workflow(run: Run, workflow_id: str) -> bool:
    """Save the run's workflow, unless it left the queue since it was read."""
    unchanged = Run.objects.filter(pk=run.pk, usage_waits=run.usage_waits)
    return bool(unchanged.update(dbos_workflow_id=workflow_id))


def leave_queue(run_id: int) -> None:
    """Take a queued run back from the execution queue, to be queued again later."""
    Run.objects.filter(pk=run_id, status=Run.Status.QUEUED).update(
        dbos_workflow_id="", usage_waits=F("usage_waits") + 1
    )


def succeeded_since(job: Job, since: datetime) -> bool:
    """Whether a run of the whole job, not of one trigger request, succeeded."""
    return (
        Run.objects.filter(job=job, status=Run.Status.SUCCEEDED, finished_at__gte=since)
        .exclude(input_snapshot__has_key="subject")
        .exists()
    )


def held_runs(logins: Collection[int]) -> Q:
    """The runs that wait for one of these logins. Run now never waits."""
    return Q(agent_connection_id__in=logins) & ~Q(started_by=RunStart.MANUAL)


def latest_active_run(job: Job) -> Run | None:
    """The job's newest unfinished run, if it has one."""
    return active_runs().filter(job=job).order_by("-pk").first()


def active_run_about(job: Job, subject: str) -> Run | None:
    """The job's unfinished run that a request about this subject started."""
    return active_runs().filter(job=job, input_snapshot__subject=subject).first()


def active_subjects(job: Job) -> set[str]:
    """What the job's unfinished runs that triggers started are about."""
    runs = active_runs().filter(job=job, input_snapshot__has_key="subject")
    return set(runs.values_list("input_snapshot__subject", flat=True))


def active_tasks(repository_id: int) -> QuerySet[Run]:
    """Unfinished ad hoc task runs in the repository."""
    return active_runs().filter(job__isnull=True, task__repository_id=repository_id)


def active_task_count(repository_id: int) -> int:
    return active_tasks(repository_id).count()


def has_dispatched_task(repository_id: int) -> bool:
    """Whether an unfinished task in the repository is already with the queue."""
    return active_tasks(repository_id).exclude(dbos_workflow_id="").exists()


def repository_task_run(repository_id: int, run_id: int) -> Run:
    """The repository's ad hoc task run, with its task."""
    return (
        Run.objects.select_related("task")
        .filter(job__isnull=True, task__repository_id=repository_id)
        .get(pk=run_id)
    )


def first_due_task(
    repository_id: int, now: datetime, held: Collection[int]
) -> Run | None:
    """The repository's oldest queued task that is due and not yet dispatched.

    Tasks on a held login stand aside, so they don't block one that can run.
    """
    return (
        Run.objects.filter(
            job__isnull=True,
            task__repository_id=repository_id,
            status=Run.Status.QUEUED,
            scheduled_for__lte=now,
            dbos_workflow_id="",
        )
        .exclude(held_runs(held))
        .order_by("scheduled_for", "created_at", "pk")
        .first()
    )


def unqueued_job_runs(
    created_before: datetime, limit: int, held: Collection[int]
) -> list[Run]:
    """Queued job runs the execution queue doesn't have, except on held logins."""
    return list(
        Run.objects.filter(
            job__isnull=False,
            status=Run.Status.QUEUED,
            dbos_workflow_id="",
            created_at__lte=created_before,
        )
        .exclude(held_runs(held))
        .select_related("job")
        .order_by("created_at", "pk")[:limit]
    )


def waiting_tasks(now: datetime, limit: int, held: Collection[int]) -> list[Run]:
    """The oldest due task in each repository with nothing dispatched.

    One task per repository, so a long backlog in one repository cannot use
    up the limit and hold back the others. Tasks on a held login stand aside.
    """
    due = Run.objects.filter(
        job__isnull=True,
        status=Run.Status.QUEUED,
        dbos_workflow_id="",
        scheduled_for__lte=now,
    ).exclude(held_runs(held))
    blocked = (
        active_runs()
        .filter(job__isnull=True, task__repository_id=OuterRef("task__repository_id"))
        .exclude(dbos_workflow_id="")
    )
    oldest = due.filter(task__repository_id=OuterRef("task__repository_id")).order_by(
        "scheduled_for", "created_at", "pk"
    )
    return list(
        due.filter(~Exists(blocked), pk=Subquery(oldest.values("pk")[:1]))
        .select_related("task")
        .order_by("scheduled_for", "created_at", "pk")[:limit]
    )


def active_workflows(after_id: int, limit: int) -> list[tuple[int, str]]:
    """Unfinished runs the queue accepted, as (run id, workflow id), by run id."""
    return list(
        active_runs()
        .exclude(dbos_workflow_id="")
        .filter(pk__gt=after_id)
        .order_by("pk")
        .values_list("pk", "dbos_workflow_id")[:limit]
    )


def runs_with_repeat_key(job: Job, key: str) -> QuerySet[Run]:
    return Run.objects.filter(job=job, input_snapshot__repeat_key=key)


def run_for_repeat_key(job: Job, key: str, finished_since: datetime) -> Run | None:
    """The job's newest run for this event that is active or finished since then."""
    return (
        runs_with_repeat_key(job, key)
        .filter(Q(status__in=Run.ACTIVE_STATUSES) | Q(finished_at__gte=finished_since))
        .exclude(ENQUEUE_FAILED)
        .order_by("-pk")
        .first()
    )


def run_for_review(job: Job, key: str) -> Run | None:
    """The run that reviewed this pull request commit, or is reviewing it.

    A failed or canceled run does not count, so another event for the commit
    can try again.
    """
    return (
        runs_with_repeat_key(job, key)
        .exclude(status__in=(Run.Status.FAILED, Run.Status.CANCELED))
        .first()
    )


def started_run_count(job: Job, started_by: str, since: datetime) -> int:
    """How many runs this source started for the job since then."""
    return (
        Run.objects.filter(job=job, started_by=started_by, created_at__gte=since)
        .exclude(ENQUEUE_FAILED)
        .count()
    )


def finished_runs_before(cutoff: datetime) -> list[Run]:
    """Finished runs that ended before the cutoff, with their jobs."""
    return list(
        Run.objects.filter(
            status__in=Run.FINISHED_STATUSES, finished_at__lt=cutoff
        ).select_related("job")
    )


@transaction.atomic
def delete_runs(runs: list[Run]) -> None:
    """Delete the runs, and their tasks once no other attempt is left."""
    task_ids = {run.task_id for run in runs if run.task_id is not None}
    Run.objects.filter(pk__in=[run.pk for run in runs]).delete()
    # Never sweep unrelated assignments here.
    Task.objects.filter(pk__in=task_ids, runs__isnull=True).delete()


# Reporting


def run_counts(workspace_id: int, start: datetime, previous_start: datetime) -> dict:
    """Runs since `start`, finished and succeeded among them, and runs before."""
    recent = Q(created_at__gte=start)
    return workspace_runs(workspace_id).aggregate(
        runs=Count("pk", filter=recent),
        previous=Count(
            "pk", filter=Q(created_at__gte=previous_start, created_at__lt=start)
        ),
        finished=Count("pk", filter=recent & Q(status__in=Run.FINISHED_STATUSES)),
        succeeded=Count("pk", filter=recent & Q(status=Run.Status.SUCCEEDED)),
    )


def run_counts_per_job(
    workspace_id: int,
    month_start: datetime,
    window_start: datetime,
    repository_id: int | None = None,
    job_id: int | None = None,
) -> list[dict[str, Any]]:
    """Per job, with None for ad hoc tasks: runs this month, the subscription
    runs among them, and runs started other than by the schedule since
    `window_start`. For one repository or job when given."""
    month = Q(created_at__gte=month_start)
    # A run on an API key stores null. Plans from before logins have no key.
    login = "execution_plan__execution__connection_id"
    on_login = Q(**{f"{login}__isnull": False}) & ~Q(**{login: None})
    runs = workspace_runs(workspace_id)
    if repository_id is not None:
        runs = runs.filter(task__repository_id=repository_id)
    if job_id is not None:
        runs = runs.filter(job_id=job_id)
    return list(
        runs.filter(created_at__gte=min(month_start, window_start))
        .values("job_id")
        .annotate(
            runs=Count("pk", filter=month),
            subscription_runs=Count("pk", filter=month & on_login),
            triggered=Count(
                "pk",
                filter=Q(created_at__gte=window_start)
                & ~Q(started_by=RunStart.SCHEDULE),
            ),
        )
        .order_by()
    )


def run_counts_today(workspace_id: int, today: date) -> dict:
    """Runs created today, and failed runs at any time."""
    return workspace_runs(workspace_id).aggregate(
        today=Count("pk", filter=Q(created_at__date=today)),
        failed=Count("pk", filter=Q(status=Run.Status.FAILED)),
    )


def finished_runs_per_day(
    workspace_id: int, first: date, last: date
) -> list[dict[str, Any]]:
    """Finished runs per local day and status, as rows of day, status and count."""
    return list(
        workspace_runs(workspace_id)
        .filter(
            status__in=Run.FINISHED_STATUSES,
            created_at__date__gte=first,
            created_at__date__lte=last,
        )
        .annotate(day=TruncDate("created_at"))
        .values("day", "status")
        .annotate(count=Count("pk"))
        .order_by()
    )


def search_runs(runs: QuerySet[Run], q: str) -> QuerySet[Run]:
    """Runs whose job, repository, task name or summary contains the text."""
    q = q.strip()
    if not q:
        return runs
    match = (
        Q(job__name__icontains=q)
        | Q(job__key__icontains=q)
        | Q(task__repository__full_name__icontains=q)
        | Q(input_snapshot__name__icontains=q)
        | Q(summary__icontains=q)
    )
    # "#42" or "42" also finds run 42, and the reviews of pull request 42.
    if (number := q.removeprefix("#")).isdigit():
        match |= Q(pk=int(number))
        match |= Q(
            input_snapshot__subject=f"{PULL_REQUEST_SUBJECT}/{int(number)}"
        ) & ~Q(started_by=RunStart.WEBHOOK)
    return runs.filter(match)


def run_listing(
    workspace_id: int,
    *,
    q: str,
    statuses: Collection[str],
    job_id: int | None,
    repository_id: int | None,
    since: datetime | None,
    by_cost: bool,
    page: int,
    page_size: int,
) -> tuple[list[Run], int, int, dict[str, int]]:
    """One page of matching runs, with usage.

    Returns the runs, how many match, the page actually shown (the last one
    when `page` is past it), and counts per status before the status filter.
    """
    runs = workspace_runs(workspace_id)
    if job_id is not None:
        runs = runs.filter(job_id=job_id)
    if repository_id is not None:
        runs = runs.filter(task__repository_id=repository_id)
    if since is not None:
        runs = runs.filter(created_at__gte=since)
    runs = search_runs(runs, q)
    # Counts ignore the status filter, so each status chip shows what it would add.
    status_counts = {
        row["status"]: row["total"]
        for row in runs.order_by().values("status").annotate(total=Count("pk"))
    }
    if statuses:
        runs = runs.filter(status__in=statuses)
    count = runs.count()
    last_page = max((count + page_size - 1) // page_size, 1)
    page = min(page, last_page)
    start = (page - 1) * page_size
    page_slice = slice(start, start + page_size)
    related = ("job", "task__repository")
    if by_cost:
        # Cost comes from usage, so aggregate every run before taking the page.
        ordered = with_model_usage(runs.select_related(*related)).order_by(
            F("model_cost_usd").desc(nulls_last=True), *NEWEST_FIRST
        )[page_slice]
    else:
        # Take the page's run IDs first, then aggregate usage for those runs.
        page_ids = runs.order_by(*NEWEST_FIRST).values("pk")[page_slice]
        page_runs = Run.objects.filter(pk__in=Subquery(page_ids))
        ordered = with_model_usage(page_runs.select_related(*related)).order_by(
            *NEWEST_FIRST
        )
    return list(ordered), count, page, status_counts


# Tasks


def create_task(**fields: Any) -> Task:
    return Task.objects.create(**fields)


def find_submitted_task(repository_id: int, submission_key: str) -> Task | None:
    """The repository's task submitted with this idempotency key, if any."""
    return Task.objects.filter(
        repository_id=repository_id, submission_key=submission_key
    ).first()


def first_attempt(task: Task) -> Run | None:
    return task.runs.order_by("created_at", "pk").first()


# Run events


def add_event(
    run_id: int,
    message: str,
    *,
    level: str = "info",
    metadata: dict[str, Any] | None = None,
) -> RunEvent:
    """Add a line to the run's timeline."""
    return RunEvent.objects.create(
        run_id=run_id, message=message, level=level, metadata=metadata or {}
    )


def add_command_event(
    run_id: int,
    call_id: str,
    message: str,
    *,
    level: str = "info",
    metadata: dict[str, Any] | None = None,
) -> None:
    """Add a workspace tool call to the timeline once, however often its step
    runs."""
    RunEvent.objects.get_or_create(
        run_id=run_id,
        **{f"metadata__{COMMAND_CALL}": call_id},
        defaults={
            "message": message,
            "level": level,
            "metadata": {**(metadata or {}), COMMAND_CALL: call_id},
        },
    )


def output_tail_count(run_id: int) -> int:
    """How many of the run's events keep a failed command's output."""
    return RunEvent.objects.filter(
        run_id=run_id, metadata__has_key=EVENT_OUTPUT_TAIL
    ).count()


def save_agent_progress(run_id: int, message: str, metadata: dict[str, Any]) -> None:
    """Keep the run's one progress event up to date."""
    metadata = {**metadata, AGENT_PROGRESS: True}
    updated = RunEvent.objects.filter(
        run_id=run_id, metadata__has_key=AGENT_PROGRESS
    ).update(message=message, metadata=metadata)
    if not updated:
        RunEvent.objects.create(run_id=run_id, message=message, metadata=metadata)


def agent_usage(run_id: int) -> dict[str, int]:
    """The last token counts the run's CLI reported, if any."""
    event = (
        RunEvent.objects.filter(
            run_id=run_id,
            metadata__backend__in=[
                backend for backend in AgentBackend if not backend.runs_in_worker
            ],
            metadata__has_key="usage",
        )
        .order_by("-pk")
        .first()
    )
    return (event.metadata.get("usage") or {}) if event else {}


def has_scheduled_skip(job: Job, slot: str) -> bool:
    """Whether a run of this job already recorded an overlap skip for the slot."""
    return RunEvent.objects.filter(
        run__job=job, metadata__skipped_scheduled_for=slot
    ).exists()


def add_event_once(run_id: int, message: str, level: str) -> None:
    """Add a line to the run's timeline unless it is already there."""
    RunEvent.objects.get_or_create(
        run_id=run_id, message=message, defaults={"level": level}
    )


# Connection calls


def save_connection_call(
    run_id: int, connection_id: int, ok: bool, message: str, at: datetime
) -> None:
    """Replace the connection's latest call with this outcome."""
    ConnectionCall.objects.bulk_create(
        [
            ConnectionCall(
                run_id=run_id,
                connection_id=connection_id,
                ok=ok,
                message=message,
                at=at,
            )
        ],
        update_conflicts=True,
        unique_fields=["connection", "ok"],
        update_fields=["run", "message", "at"],
    )


def workspace_connection_calls(workspace_id: int) -> list[ConnectionCall]:
    """The latest working and failed call of each of the workspace's connections."""
    return list(
        ConnectionCall.objects.filter(connection__workspace_id=workspace_id)
        .select_related("run__job")
        # Only the run's name is shown.
        .defer("run__execution_plan", "run__outputs", "run__output_excerpt")
    )


def forget_connection_calls(connection_id: int) -> None:
    ConnectionCall.objects.filter(connection_id=connection_id).delete()


def tool_call_counts(workspace_id: int, since: datetime) -> list[dict[str, Any]]:
    """Calls of each connection's tools by the workspace's runs since then: how many
    were sent, failed and were not sent, and the event of the last failure."""
    not_sent = Q(metadata__has_key=EVENT_NOT_SENT)
    failed = Q(metadata__ok=False)
    return list(
        RunEvent.objects.filter(
            run__task__repository__workspace_id=workspace_id,
            created_at__gte=since,
            metadata__has_keys=[EVENT_TOOL, EVENT_CONNECTION],
        )
        .order_by()
        .values(
            connection=Cast(KT(f"metadata__{EVENT_CONNECTION}"), IntegerField()),
            tool=KT(f"metadata__{EVENT_TOOL}"),
        )
        .annotate(
            calls=Count("pk", filter=~not_sent),
            failed=Count("pk", filter=failed & ~not_sent),
            not_sent=Count("pk", filter=not_sent),
            last_failure=Max("pk", filter=failed),
        )
    )


def events_by_id(event_ids: Iterable[int]) -> dict[int, RunEvent]:
    """These events, with what a run's name needs."""
    return (
        RunEvent.objects.select_related("run__job")
        .defer("run__execution_plan", "run__outputs", "run__output_excerpt")
        .in_bulk(list(event_ids))
    )


# MCP sessions


def run_mcp_session(run_id: int, connection_id: int) -> RunMCPSession | None:
    return RunMCPSession.objects.filter(
        run_id=run_id, connection_id=connection_id
    ).first()


def create_run_mcp_session(
    run_id: int, connection_id: int, session_id: str, protocol_version: str
) -> RunMCPSession | None:
    """Save the session, or return None when the run already has one."""
    try:
        with transaction.atomic():
            return RunMCPSession.objects.create(
                run_id=run_id,
                connection_id=connection_id,
                session_id=session_id,
                protocol_version=protocol_version,
            )
    except IntegrityError:
        return None


def delete_run_mcp_session(run_id: int, connection_id: int, session_id: str) -> None:
    """Delete the session if it is still the one saved."""
    saved = run_mcp_session(run_id, connection_id)
    if saved is not None and saved.session_id == session_id:
        saved.delete()


def run_mcp_sessions(run_id: int) -> list[RunMCPSession]:
    return list(
        RunMCPSession.objects.filter(run_id=run_id).select_related("connection")
    )


def run_events(run: Run) -> QuerySet[RunEvent]:
    """The run's timeline, oldest first. A subscription agent's progress
    shows in the run's usage instead."""
    return run.events.exclude(metadata__has_key=AGENT_PROGRESS).order_by(
        "created_at", "pk"
    )


def subagent_start(run_id: int, marker: str, call_id: str) -> RunEvent | None:
    """The start already recorded for this sub-agent call, if any."""
    return RunEvent.objects.filter(
        run_id=run_id, metadata__subagent=marker, metadata__call_id=call_id
    ).first()


def subagent_event_count(run_id: int, marker: str) -> int:
    return RunEvent.objects.filter(run_id=run_id, metadata__subagent=marker).count()


def has_subagent_event(run_id: int, marker: str, call_id: str) -> bool:
    return RunEvent.objects.filter(
        run_id=run_id, metadata__subagent=marker, metadata__call_id=call_id
    ).exists()


# Deliveries


def create_delivery(run: Run, kind: str, target: str) -> RunDelivery:
    return RunDelivery.objects.create(run=run, kind=kind, target=target)


def run_delivery(run: Run, kind: str, delivered: bool = False) -> RunDelivery | None:
    """The run's delivery of this kind. With `delivered`, only a delivered one."""
    deliveries = run.deliveries.filter(kind=kind)
    if delivered:
        deliveries = deliveries.filter(status=RunDelivery.Status.DELIVERED)
    return deliveries.first()


def comment_deliveries() -> QuerySet[RunDelivery]:
    """Reviews for pull requests, without their text, with the run and its job."""
    return (
        RunDelivery.objects.filter(
            kind=RunDelivery.Kind.COMMENT, run__job__isnull=False
        )
        .select_related(
            "run__job__repository__github_connection",
            "run__job__repository__workspace",
            "run__task__repository__workspace",
        )
        .defer("body", "line_comments")
    )


def recent_comment_deliveries(since: datetime) -> list[RunDelivery]:
    """Reviews whose run is not finished, or whose delivery changed since then."""
    return list(
        comment_deliveries().filter(
            Q(run__status__in=Run.ACTIVE_STATUSES) | Q(updated_at__gte=since)
        )
    )


def review_deliveries(job: Job, commit_sha: str) -> list[RunDelivery]:
    """The job's reviews of one commit, newest run first. Two pull requests can
    share it."""
    return list(
        comment_deliveries()
        .filter(
            run__job=job, run__input_snapshot__repeat_key__endswith=f"@{commit_sha}"
        )
        .order_by("-run_id")
    )


def save_submitted_review(
    run_id: int, review: str, line_comments: list[dict[str, Any]] | None = None
) -> None:
    RunDelivery.objects.filter(run_id=run_id, kind=RunDelivery.Kind.COMMENT).update(
        body=review, line_comments=line_comments or []
    )


def skip_pending_deliveries(run_id: int, message: str, now: datetime) -> None:
    """Close the GitHub deliveries the run planned and never tried.

    A notification is only created when it is sent, and a failed run sends one.
    """
    RunDelivery.objects.filter(
        run_id=run_id, status=RunDelivery.Status.PENDING
    ).exclude(kind=RunDelivery.Kind.NOTIFICATION).update(
        status=RunDelivery.Status.SKIPPED, message=message, updated_at=now
    )


def lock_delivery(run: Run, delivery_id: int) -> RunDelivery:
    """Lock the run's delivery row. Raises when missing."""
    return RunDelivery.objects.select_for_update().get(pk=delivery_id, run=run)


def retrying_deliveries(after_id: int, limit: int) -> list[tuple[int, str]]:
    """Deliveries waiting on a retry someone asked for, as (id, workflow id)."""
    return list(
        RunDelivery.objects.filter(status=RunDelivery.Status.RETRYING, pk__gt=after_id)
        .exclude(retry_workflow_id="")
        .order_by("pk")
        .values_list("pk", "retry_workflow_id")[:limit]
    )


def lock_retrying_delivery(delivery_id: int, workflow_id: str) -> RunDelivery | None:
    """Lock the delivery if it still waits on this retry workflow."""
    return (
        RunDelivery.objects.select_for_update()
        .select_related("run")
        .filter(
            pk=delivery_id,
            status=RunDelivery.Status.RETRYING,
            retry_workflow_id=workflow_id,
        )
        .first()
    )


def notification_delivery(run: Run, connection: Connection) -> RunDelivery:
    """The run's notification delivery to this connection, created when missing."""
    delivery, _ = RunDelivery.objects.get_or_create(
        run=run,
        kind=RunDelivery.Kind.NOTIFICATION,
        connection=connection,
        defaults={"target": connection.binding_key or connection.display_name},
    )
    return delivery


def finish_delivery(
    delivery: RunDelivery, status: str, message: str, *, announce: bool = True
) -> None:
    """Save the delivery's outcome, and say it in the run's events."""
    delivery.status = status
    delivery.message = message
    delivery.save(
        update_fields=[
            "status",
            "message",
            "attempts",
            "status_code",
            "external_url",
            "updated_at",
        ]
    )
    if announce:
        add_event(
            delivery.run_id,
            f"{delivery.event_name}: {message}",
            level="warning" if status == RunDelivery.Status.FAILED else "info",
            metadata={
                "delivery_id": delivery.pk,
                "connection_id": delivery.connection_id,
                "status_code": delivery.status_code,
                "url": delivery.external_url,
            },
        )


def fail_notification_delivery(run_id: int, connection_id: int, now: datetime) -> None:
    """Mark the notification failed, unless it was delivered."""
    RunDelivery.objects.filter(
        run_id=run_id,
        kind=RunDelivery.Kind.NOTIFICATION,
        connection_id=connection_id,
    ).exclude(status=RunDelivery.Status.DELIVERED).update(
        status=RunDelivery.Status.FAILED, updated_at=now
    )


# Issues


def has_proposed_issues(run: Run) -> bool:
    return run.issues.exists()


def unopened_issues(run: Run) -> QuerySet[RunIssue]:
    return run.issues.filter(number__isnull=True)


def opened_issues(run: Run) -> list[RunIssue]:
    return list(run.issues.exclude(number__isnull=True))


def proposed_issue(run_id: int, call_id: str) -> bool:
    """Whether this tool call already proposed an issue."""
    return RunIssue.objects.filter(run_id=run_id, call_id=call_id).exists()


def proposed_issue_titles(run_id: int) -> list[str]:
    return list(RunIssue.objects.filter(run_id=run_id).values_list("title", flat=True))


def proposed_issue_count(run_id: int) -> int:
    return RunIssue.objects.filter(run_id=run_id).count()


def create_issue_proposal(run_id: int, call_id: str, title: str, body: str) -> RunIssue:
    return RunIssue.objects.create(
        run_id=run_id, call_id=call_id, title=title, body=body
    )


# Hand-backs


def run_hand_back(run_id: int) -> RunHandBack | None:
    return RunHandBack.objects.filter(run_id=run_id).first()


def create_hand_back(
    run_id: int, call_id: str, number: int, comment: str
) -> RunHandBack:
    return RunHandBack.objects.create(
        run_id=run_id, call_id=call_id, number=number, comment=comment
    )


# Access the agent needed


def access_need_for_call(run_id: int, call_id: str) -> RunAccessNeed | None:
    return RunAccessNeed.objects.filter(run_id=run_id, call_id=call_id).first()


def run_access_needs(run_id: int) -> list[RunAccessNeed]:
    return list(RunAccessNeed.objects.filter(run_id=run_id))


def create_access_need(
    run_id: int, call_id: str, service: str, tools: list[str], reason: str
) -> RunAccessNeed:
    return RunAccessNeed.objects.create(
        run_id=run_id, call_id=call_id, service=service, tools=tools, reason=reason
    )


def update_access_need_tools(need: RunAccessNeed, tools: list[str]) -> None:
    need.tools = tools
    need.save(update_fields=["tools"])


# Agent leases


def run_has_lease(run: Run) -> bool:
    return AgentLease.objects.filter(run=run).exists()


def create_lease(run: Run, token_hash: str, session_id: str) -> AgentLease:
    return AgentLease.objects.create(
        run=run, token_hash=token_hash, session_id=session_id
    )


def end_lease(lease_id: int) -> None:
    AgentLease.objects.filter(pk=lease_id).update(active=False)


def lock_lease(lease_id: int) -> AgentLease:
    return AgentLease.objects.select_for_update().get(pk=lease_id)


def active_lease(token_hash: str) -> AgentLease | None:
    return AgentLease.objects.filter(token_hash=token_hash, active=True).first()


def with_last_run(jobs: QuerySet[Job]) -> QuerySet[Job]:
    """Annotate each job with its newest run, so a list needs no query per job."""
    newest = Run.objects.filter(job=OuterRef("pk")).order_by("-created_at", "-pk")
    return jobs.annotate(
        last_run_id=Subquery(newest.values("pk")[:1]),
        last_run_status=Subquery(newest.values("status")[:1]),
        last_run_at=Subquery(
            newest.annotate(at=Coalesce("finished_at", "created_at")).values("at")[:1]
        ),
    )


def job_with_last_run(job_id: int) -> Job:
    return with_last_run(Job.objects.filter(pk=job_id)).get()


def jobs_whose_last_run_failed(workspace_id: int) -> list[Job]:
    """Current jobs whose newest finished run failed, by name.

    Each job gets `latest_run_id`.
    """
    latest = Run.objects.filter(
        job=OuterRef("pk"), status__in=Run.FINISHED_STATUSES
    ).order_by("-created_at", "-pk")
    return list(
        current_jobs(workspace_id)
        .annotate(
            latest_run_id=Subquery(latest.values("pk")[:1]),
            latest_status=Subquery(latest.values("status")[:1]),
        )
        .filter(latest_status=Run.Status.FAILED)
        .order_by("name")
    )


# Runners


def runner_has_unfinished_runs(runner_id: int) -> bool:
    return (
        Run.objects.filter(runner_id=runner_id)
        .exclude(status__in=Run.FINISHED_STATUSES)
        .exists()
    )


def unfinished_run_counts(runner_ids: Collection[int]) -> dict[int, int]:
    """How many unfinished runs are pinned to each of these runners."""
    rows = (
        Run.objects.filter(runner_id__in=runner_ids)
        .exclude(status__in=Run.FINISHED_STATUSES)
        .values("runner_id")
        .annotate(count=Count("pk"))
        .values_list("runner_id", "count")
    )
    return dict(rows)


def active_run_ids_on(runner_id: int) -> list[int]:
    return list(
        Run.objects.filter(runner_id=runner_id, status__in=Run.ACTIVE_STATUSES)
        .order_by("pk")
        .values_list("pk", flat=True)
    )


def add_session_cleanup(run_id: int, runner_id: int, session_id: str) -> None:
    SessionCleanup.objects.get_or_create(
        run_id=run_id, defaults={"runner_id": runner_id, "session_id": session_id}
    )


def stopped_run_session_cleanups() -> list[SessionCleanup]:
    """Sessions of canceled runs, on runners that are not down."""
    return list(
        SessionCleanup.objects.filter(run__status=Run.Status.CANCELED)
        .exclude(runner__state=Runner.State.DOWN)
        .select_related("runner")
    )


def session_cleanups_on(runner_id: int) -> list[SessionCleanup]:
    return list(SessionCleanup.objects.filter(runner_id=runner_id))
