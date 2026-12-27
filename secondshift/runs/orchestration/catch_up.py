"""Run once for the schedule times a job missed while its login had no usage."""

import logging

from django.db import transaction

from secondshift.jobs.dao import (
    forget_unscheduled_catch_ups,
    jobs_to_catch_up,
    save_catch_up,
    scheduled_job,
)
from secondshift.runs.dao import (
    add_event,
    job_run_for_slot,
    latest_active_run,
    succeeded_since,
)
from secondshift.runs.models import Run
from secondshift.runs.orchestration.dispatch import hand_off
from secondshift.runs.services import create_run
from secondshift.runs.usage_waits import job_is_held

logger = logging.getLogger(__name__)

CATCH_UP_EVENT = (
    "Started late, because the subscription had no usage left at the scheduled "
    "time. This one run covers every time the job missed."
)


@transaction.atomic
def admit_catch_up(job_id: int) -> Run | None:
    """Create the job's catch-up run once its login has usage and it is idle.

    A run that succeeded since the missed time already covers it.
    """
    job = scheduled_job(job_id)
    if job is None or job.catch_up_for is None or job_is_held(job):
        return None
    missed = job.catch_up_for
    if job_run_for_slot(job, missed) or succeeded_since(job, missed):
        save_catch_up(job, None)
        return None
    if latest_active_run(job):
        return None
    run = create_run(job, missed)
    add_event(run.pk, CATCH_UP_EVENT)
    save_catch_up(job, None)
    return run


def start_catch_up_runs() -> int:
    """Start the catch-up runs that no longer have to wait, oldest first."""
    # A job someone paused starts over, so it doesn't run for what it missed.
    forget_unscheduled_catch_ups()
    started = 0
    for job_id in jobs_to_catch_up():
        try:
            run = admit_catch_up(job_id)
        except Exception:
            # One broken job must not hold back the others.
            logger.exception("could not start the catch-up run of job %s", job_id)
            continue
        if run is not None:
            hand_off(run)
            started += 1
    return started
