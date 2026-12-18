from datetime import datetime
from zoneinfo import ZoneInfo

from croniter import croniter
from django.utils import timezone

from secondshift.jobs.dao import save_next_runs
from secondshift.jobs.models import Job


def next_occurrence(job: Job, after: datetime | None = None) -> datetime:
    base = after or timezone.now()
    local_base = base.astimezone(ZoneInfo(job.timezone))
    next_local = croniter(job.cron, local_base).get_next(datetime)
    return next_local.astimezone(ZoneInfo("UTC"))


def restart_schedules(jobs: list[Job]) -> None:
    """Set the next run from now for jobs whose schedule was off.

    A job keeps its old next run while it is off. That time is in the past
    when the job turns back on.
    """
    for job in jobs:
        job.next_run_at = next_occurrence(job) if job.cron else None
    save_next_runs(jobs)


# Past this many, count a sample and scale it, so an every-minute cron stays quick.
COUNTED_OCCURRENCES = 2_000


def occurrences(job: Job, start: datetime, end: datetime) -> float:
    """How many times the job's schedule fires from start to end."""
    if not job.cron or end <= start:
        return 0
    zone = ZoneInfo(job.timezone)
    times = croniter(job.cron, start.astimezone(zone))
    count = 0
    while count < COUNTED_OCCURRENCES:
        if times.get_next(datetime) > end:
            return count
        count += 1
    reached = times.get_current(datetime)
    return count * (end - start) / (reached - start)
