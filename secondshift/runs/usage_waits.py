"""Hold automatic runs while their login has no usage left.

Run now is never held, because a person may know the plan has usage again. The
other starts wait where they already would: a trigger's request in its job's
queue, an ad hoc task in its repository's, and a schedule on the job, as one
catch-up run. A run that was already queued steps back out of the queue.
"""

from collections.abc import Collection

from django.utils import timezone

from secondshift.connections.dao import logins_out_of_usage
from secondshift.connections.usage_pauses import is_paused
from secondshift.jobs.models import Job
from secondshift.runs.constants import RunStart
from secondshift.runs.dao import add_event_once, logins_with_dispatched_runs
from secondshift.runs.models import Run

USAGE_AGAIN = "the subscription has usage again"
WAITING_FOR_USAGE = f"Waiting until {USAGE_AGAIN}."


def held_logins() -> set[int]:
    """The logins whose automatic runs wait.

    Without a reset time, the end of a pause is a guess. Then one run at a time
    tries the login, so a wrong guess doesn't fail every waiting run.
    """
    held, untested = set(), set()
    for login in logins_out_of_usage():
        if is_paused(login):
            held.add(login.pk)
        elif not login.usage_reset_known:
            untested.add(login.pk)
    return held | logins_with_dispatched_runs(untested) if untested else held


def job_is_held(job: Job) -> bool:
    """Whether a run the job's schedule or a trigger starts now has to wait."""
    return job.workspace.default_agent_connection_id in held_logins()


def waits_for_usage(run: Run, held: Collection[int] | None = None) -> bool:
    """Whether the queued run waits for its login. Pass `held` to reuse it."""
    if (
        run.status != Run.Status.QUEUED
        or run.dbos_workflow_id
        or run.started_by == RunStart.MANUAL
        or run.agent_connection_id is None
        # A delayed task that is not due waits for its time, not for usage.
        or run.scheduled_for > timezone.now()
    ):
        return False
    return run.agent_connection_id in (held_logins() if held is None else held)


def note_wait(run: Run) -> None:
    add_event_once(run.pk, WAITING_FOR_USAGE, "warning")
