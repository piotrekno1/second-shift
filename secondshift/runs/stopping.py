"""Stopping a run that has not finished."""

from django.contrib.auth.models import User
from django.db import transaction

from secondshift.repositories.dao import lock_repository
from secondshift.runner_protocol.sessions import session_id_for
from secondshift.runs.dao import add_event, add_session_cleanup, get_run, lock_run
from secondshift.runs.models import Run
from secondshift.runs.services import RunRefused
from secondshift.runs.transitions import RunStopped, finish_run


def stop_run(run: Run, user: User) -> Run:
    """Cancel a queued or running run for a person."""
    return cancel_run(run, f"Stopped by {user.email or user.get_username()}.")


@transaction.atomic
def cancel_run(run: Run, event: str, summary: str = "") -> Run:
    """Cancel a queued or running run. Stopping a canceled run changes nothing.

    The worker stops the run's runner session, which removes its sandbox.
    """
    if run.job_id is None:
        # Queued tasks hold their repository's place in line.
        lock_repository(run.task.repository_id)
    run = lock_run(run.pk)
    if run.status == Run.Status.CANCELED:
        return run
    if run.status not in Run.ACTIVE_STATUSES:
        raise RunRefused("This run has already finished.")
    if not summary:
        summary = (
            "Stopped before it started."
            if run.status == Run.Status.QUEUED
            else "Stopped while it ran."
        )
    finish_run(run.pk, Run.Status.CANCELED, summary)
    add_event(run.pk, event)
    if run.runner_id is not None:
        session_id = session_id_for(run.pk, run.runner_session_key.hex)
        add_session_cleanup(run.pk, run.runner_id, session_id)
    run.refresh_from_db()
    return run


def require_unfinished(run_id: int) -> None:
    """Raise RunStopped when the run has ended, usually because someone stopped it."""
    if get_run(run_id).status in Run.FINISHED_STATUSES:
        raise RunStopped("The run was stopped.")


def was_stopped(run_id: int) -> bool:
    return get_run(run_id).status == Run.Status.CANCELED
