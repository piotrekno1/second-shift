"""Start the trigger requests that arrived while their job was busy."""

import logging

from django.db import transaction

from secondshift.jobs.dao import lock_job
from secondshift.runs.constants import RunStart
from secondshift.runs.dao import run_for_review
from secondshift.runs.inputs import RunRequest
from secondshift.runs.models import Run
from secondshift.runs.orchestration.dispatch import hand_off
from secondshift.runs.services import RunInProgress, RunRefused, admit_run
from secondshift.runs.usage_waits import job_is_held
from secondshift.triggers.dao import lock_waiting_request, requests_for_free_jobs
from secondshift.triggers.models import TriggerEvent
from secondshift.triggers.services import (
    HourlyLimitReached,
    RepeatedEvent,
    check_hourly_limit,
    refused_reason,
    run_source,
    settle,
    trigger_problem,
)

logger = logging.getLogger(__name__)


@transaction.atomic
def admit_waiting_request(waiting: TriggerEvent) -> Run | None:
    """Turn one waiting request into a run, after the checks a new one gets.

    It keeps waiting while the job is busy or the trigger is at its hourly cap.
    Any other refusal takes it out of the queue. The run and the request change
    together, so a crash neither loses the request nor starts it twice.
    """
    # The same order as a new request: the job first, then its queue.
    lock_job(waiting.trigger.job)
    event = lock_waiting_request(waiting.pk)
    if event is None:
        return None
    trigger = event.trigger
    if problem := trigger_problem(trigger):
        settle(event, TriggerEvent.Outcome.REFUSED, problem)
        return None

    def admit() -> None:
        # Someone may have reviewed the commit with Run now while it waited.
        if run_source(trigger) == RunStart.GITHUB_PULL_REQUEST and (
            earlier := run_for_review(trigger.job, event.repeat_key)
        ):
            raise RepeatedEvent(earlier)
        check_hourly_limit(trigger)

    try:
        run = admit_run(
            trigger.job,
            run_source(trigger),
            RunRequest(
                bytes(event.body or b""),
                repeat_key=event.repeat_key or None,
                subject=event.subject,
                occurred_at=event.occurred_at,
            ),
            admit=admit,
        )
    except (RunInProgress, HourlyLimitReached):
        return None
    except RepeatedEvent as error:
        settle(event, TriggerEvent.Outcome.IGNORED, str(error))
        return None
    except RunRefused as error:
        settle(event, TriggerEvent.Outcome.REFUSED, refused_reason(error))
        return None
    settle(event, TriggerEvent.Outcome.STARTED, run=run)
    return run


def start_waiting_requests() -> int:
    """Start waiting requests, oldest first, as far as each job has room and its
    subscription has usage."""
    started = 0
    for waiting in requests_for_free_jobs():
        # Asked each time, because the request before may be trying the same login.
        if job_is_held(waiting.trigger.job):
            continue
        try:
            run = admit_waiting_request(waiting)
        except Exception:
            # One broken request must not hold back the other jobs.
            logger.exception("Could not start waiting request %s", waiting.pk)
            continue
        if run is not None:
            hand_off(run)
            started += 1
    return started
