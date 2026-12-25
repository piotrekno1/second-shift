"""Model spend this month, and what the month will cost at the current pace.

A job's forecast is the runs it should make, times what its recent runs cost
at today's prices (see secondshift.gateway.estimate). Scheduled runs come from
its schedule. Runs started any other way, by a webhook, Run now or MCP, are
counted from the last 30 days and assumed to keep their pace.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from typing import Any

from django.utils import timezone

from secondshift.connections.execution import ExecutionSelection, workspace_execution
from secondshift.gateway.dao import spend_per_day, spend_per_model, spend_per_run_job
from secondshift.gateway.pricing import CeilingKind
from secondshift.jobs.dao import current_jobs, jobs_by_id
from secondshift.jobs.limits import job_spend_ceiling, job_spend_estimates
from secondshift.jobs.models import Job
from secondshift.jobs.scheduling import occurrences
from secondshift.runs.dao import run_counts_per_job
from secondshift.workspaces.models import Workspace

# Runs started other than by the schedule are counted over this window.
PACE_WINDOW = timedelta(days=30)
# How long the dashboard compares a changed schedule with the one before.
SCHEDULE_CHANGE_SHOWN = timedelta(days=14)


class ForecastBasis(StrEnum):
    # Priced from the job's recent runs.
    RECENT = "recent"
    # No priced runs yet: only the most a run can spend is known.
    LIMIT = "limit"
    # No priced runs yet, and no limit stops the agent partway.
    UNCAPPED = "uncapped"
    # The model has no known price.
    UNPRICED = "unpriced"
    # Runs use a subscription login's allowance, not dollars.
    SUBSCRIPTION = "subscription"
    # Nothing will run it: removed, paused, or no runs expected.
    NONE = "none"


@dataclass(frozen=True)
class SpendScope:
    """The whole workspace, or one of its repositories or jobs."""

    repository_id: int | None = None
    job_id: int | None = None


@dataclass(frozen=True)
class JobForecast:
    job_id: int
    job: str
    repository_id: int
    repository: str
    # Turned off, or its repository is. A removed job is not paused.
    paused: bool
    # Its repository's configuration no longer has it.
    removed: bool
    spend_usd: Decimal
    # Runs on a model provider this month, and those with unpriced requests.
    priced_runs: int
    unpriced_runs: int
    subscription_runs: int
    basis: ForecastBasis
    # Runs expected in 30 days: from the schedule, and at the recent pace.
    scheduled_runs: float
    triggered_runs: float
    # A typical run at today's prices, for RECENT.
    typical_usd: Decimal | None
    # 30 days at this pace. For LIMIT, at the most each run can spend.
    monthly_usd: Decimal | None
    # The rest of this calendar month, at the same pace.
    rest_of_month_usd: Decimal | None
    # This month's spend, plus the rest of the month for RECENT. The jobs'
    # forecasts and ad hoc spend add up to the report's forecast.
    forecast_usd: Decimal
    # A sync changed the schedule lately: when, the schedule before, and 30
    # days of it at the same price per run as monthly_usd.
    schedule_changed_at: datetime | None = None
    previous_cron: str = ""
    previous_timezone: str = ""
    previous_monthly_usd: Decimal | None = None


@dataclass(frozen=True)
class RepositorySpend:
    repository_id: int
    repository: str
    spend_usd: Decimal
    forecast_usd: Decimal
    jobs: list[JobForecast] = field(default_factory=list)


@dataclass(frozen=True)
class ModelSpend:
    connection_id: int | None
    connection: str
    model: str
    spend_usd: Decimal
    runs: int
    requests: int
    unpriced_requests: int


@dataclass(frozen=True)
class DaySpend:
    day: date
    spend_usd: Decimal


@dataclass(frozen=True)
class SpendReport:
    month_start: datetime
    month_end: datetime
    previous_month_start: datetime
    spend_usd: Decimal
    # This month's spend plus the rest of the month at the current pace.
    forecast_usd: Decimal
    # Jobs with no priced runs yet, at the most each run can spend.
    at_limits_usd: Decimal
    at_limits_jobs: int
    unpriced_runs: int
    subscription_runs: int
    # Ad hoc tasks, which belong to no job.
    ad_hoc_spend_usd: Decimal
    ad_hoc_runs: int
    repositories: list[RepositorySpend]
    models: list[ModelSpend]
    # Each local day from the start of last month to today, zero without
    # spend.
    days: list[DaySpend] = field(default_factory=list)


def month_bounds(now: datetime) -> tuple[datetime, datetime]:
    """The start of this calendar month and of the next, in local time."""
    start = timezone.localtime(now).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    following = (start + timedelta(days=32)).replace(day=1)
    return start, following


def previous_month_start(month_start: datetime) -> datetime:
    return (month_start - timedelta(days=1)).replace(day=1)


def spend_by_day(
    workspace: Workspace, since: datetime, now: datetime, scope: SpendScope
) -> list[DaySpend]:
    """Spend per local day from since to today, oldest first."""
    spent = {
        row["day"]: money(row["spend"])
        for row in spend_per_day(workspace.pk, since, scope.repository_id, scope.job_id)
    }
    first = timezone.localdate(since)
    count = (timezone.localdate(now) - first).days + 1
    days = (first + timedelta(days=offset) for offset in range(count))
    return [DaySpend(day=day, spend_usd=spent.get(day, Decimal(0))) for day in days]


def runs_soon(job: Job, now: datetime, end: datetime) -> float:
    """Scheduled runs from now to end, if anything will start them."""
    if job.removed_at or not job.enabled or not job.repository.enabled:
        return 0
    return occurrences(job, now, end)


def money(value: Any) -> Decimal:
    return value if isinstance(value, Decimal) else Decimal(value or 0)


def previous_schedule(
    job: Job, now: datetime, triggered: float, per_run: Decimal | None
) -> dict[str, Any]:
    """The schedule a recent sync replaced, priced like the current one."""
    changed = job.schedule_changed_at
    if not changed or now - changed > SCHEDULE_CHANGE_SHOWN or job.removed_at:
        return {}
    before = Job(
        cron=job.previous_cron,
        timezone=job.previous_timezone or job.timezone,
        enabled=job.enabled,
        repository=job.repository,
    )
    runs = Decimal(runs_soon(before, now, now + PACE_WINDOW) + triggered)
    return {
        "schedule_changed_at": changed,
        "previous_cron": job.previous_cron,
        "previous_timezone": before.timezone,
        "previous_monthly_usd": None if per_run is None else per_run * runs,
    }


def forecast_job(
    job: Job,
    workspace: Workspace,
    spent: dict[str, Any],
    counts: dict[str, Any],
    typical: Decimal | None,
    execution: ExecutionSelection,
    now: datetime,
    month_end: datetime,
) -> JobForecast:
    scheduled = runs_soon(job, now, now + PACE_WINDOW)
    triggered = 0 if job.removed_at else counts.get("triggered", 0)
    rest = runs_soon(job, now, month_end) + triggered * (
        (month_end - now) / PACE_WINDOW
    )
    expected = Decimal(scheduled + triggered)
    left = Decimal(rest)
    ceiling = job_spend_ceiling(job, workspace, execution)
    monthly = rest_of_month = None
    # What one run costs, for pricing a schedule. None on a subscription.
    per_run = None
    if ceiling is not None and ceiling.kind != CeilingKind.SUBSCRIPTION:
        per_run = typical if typical is not None else ceiling.max_usd
    if job.removed_at or not expected or ceiling is None:
        basis = ForecastBasis.NONE
    elif ceiling.kind == CeilingKind.SUBSCRIPTION:
        basis = ForecastBasis.SUBSCRIPTION
    elif typical is not None:
        basis = ForecastBasis.RECENT
        monthly, rest_of_month = typical * expected, typical * left
    elif ceiling.max_usd is not None:
        basis = ForecastBasis.LIMIT
        monthly = ceiling.max_usd * expected
        rest_of_month = ceiling.max_usd * left
    elif not ceiling.enforced:
        basis = ForecastBasis.UNCAPPED
    else:
        basis = ForecastBasis.UNPRICED
    spend = money(spent.get("spend"))
    # Jobs at their limits stay out of the forecast: see at_limits_usd.
    still_to_come = rest_of_month if basis == ForecastBasis.RECENT else None
    return JobForecast(
        job_id=job.pk,
        job=job.name,
        repository_id=job.repository_id,
        repository=job.repository.display_name,
        paused=not job.removed_at and not (job.enabled and job.repository.enabled),
        removed=bool(job.removed_at),
        spend_usd=spend,
        priced_runs=spent.get("runs", 0),
        unpriced_runs=spent.get("unpriced_runs", 0),
        subscription_runs=counts.get("subscription_runs", 0),
        basis=basis,
        scheduled_runs=scheduled,
        triggered_runs=triggered,
        typical_usd=typical,
        monthly_usd=monthly,
        rest_of_month_usd=rest_of_month,
        forecast_usd=spend + (still_to_come or Decimal(0)),
        **previous_schedule(job, now, triggered, per_run),
    )


def spend_report(
    workspace: Workspace,
    now: datetime | None = None,
    scope: SpendScope | None = None,
) -> SpendReport:
    now = now or timezone.now()
    scope = scope or SpendScope()
    within = {"repository_id": scope.repository_id, "job_id": scope.job_id}
    month_start, month_end = month_bounds(now)
    last_month_start = previous_month_start(month_start)
    spent = {
        row["run__job_id"]: row
        for row in spend_per_run_job(workspace.pk, month_start, **within)
    }
    counts = {
        row["job_id"]: row
        for row in run_counts_per_job(
            workspace.pk, month_start, now - PACE_WINDOW, **within
        )
    }
    jobs = {job.pk: job for job in current_jobs(workspace.pk, **within)}
    # Jobs removed since still spent this month.
    gone = [job_id for job_id in spent if job_id is not None and job_id not in jobs]
    jobs.update(jobs_by_id(gone))
    execution = workspace_execution(workspace)
    estimates = job_spend_estimates(list(jobs), execution)
    forecasts = [
        forecast_job(
            job,
            workspace,
            spent.get(job.pk, {}),
            counts.get(job.pk, {}),
            estimate.typical_usd if (estimate := estimates.get(job.pk)) else None,
            execution,
            now,
            month_end,
        )
        for job in jobs.values()
    ]
    ad_hoc = spent.get(None, {})
    spend = sum((money(row.get("spend")) for row in spent.values()), Decimal(0))
    at_limits = [item for item in forecasts if item.basis == ForecastBasis.LIMIT]
    rest = sum((item.forecast_usd - item.spend_usd for item in forecasts), Decimal(0))
    return SpendReport(
        month_start=month_start,
        month_end=month_end,
        previous_month_start=last_month_start,
        spend_usd=spend,
        forecast_usd=spend + rest,
        at_limits_usd=sum(
            (item.rest_of_month_usd or Decimal(0) for item in at_limits), Decimal(0)
        ),
        at_limits_jobs=len(at_limits),
        unpriced_runs=sum(row.get("unpriced_runs", 0) for row in spent.values()),
        subscription_runs=sum(row["subscription_runs"] for row in counts.values()),
        ad_hoc_spend_usd=money(ad_hoc.get("spend")),
        ad_hoc_runs=counts.get(None, {}).get("runs", 0),
        repositories=by_repository(forecasts),
        models=by_model(workspace, month_start, scope),
        days=spend_by_day(workspace, last_month_start, now, scope),
    )


def by_repository(forecasts: list[JobForecast]) -> list[RepositorySpend]:
    """Repositories, then their jobs, by this month's forecast and then spend."""
    grouped: dict[int, list[JobForecast]] = defaultdict(list)
    for item in forecasts:
        grouped[item.repository_id].append(item)

    def weight(item: JobForecast | RepositorySpend) -> tuple[Decimal, Decimal]:
        return item.forecast_usd, item.spend_usd

    repositories = [
        RepositorySpend(
            repository_id=repository_id,
            repository=items[0].repository,
            spend_usd=sum((item.spend_usd for item in items), Decimal(0)),
            forecast_usd=sum((item.forecast_usd for item in items), Decimal(0)),
            jobs=sorted(items, key=weight, reverse=True),
        )
        for repository_id, items in grouped.items()
    ]
    return sorted(repositories, key=weight, reverse=True)


def by_model(
    workspace: Workspace, since: datetime, scope: SpendScope
) -> list[ModelSpend]:
    rows = [
        ModelSpend(
            connection_id=row["connection_id"],
            connection=row["connection__display_name"] or "Removed connection",
            model=row["model"],
            spend_usd=money(row["spend"]),
            runs=row["runs"],
            requests=row["requests"],
            unpriced_requests=row["unpriced"],
        )
        for row in spend_per_model(
            workspace.pk, since, scope.repository_id, scope.job_id
        )
    ]
    return sorted(rows, key=lambda row: (row.spend_usd, row.requests), reverse=True)
