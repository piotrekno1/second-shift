import logging
from datetime import timedelta

from dbos import EnqueueOptions
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from secondshift.repositories.dao import lock_repository
from secondshift.runs.constants import EXECUTE_RUN_WORKFLOW
from secondshift.runs.dao import (
    active_job_runs,
    add_event,
    add_event_once,
    first_due_task,
    has_dispatched_task,
    repository_task_run,
    save_queued_workflow,
    unqueued_job_runs,
    waiting_tasks,
)
from secondshift.runs.models import Run, RunFailure
from secondshift.runs.orchestration.admission import task_admission_problem
from secondshift.runs.orchestration.dbos_runtime import new_dbos_client
from secondshift.runs.orchestration.reconciliation import (
    WorkflowStatus,
    mark_run_terminal,
)
from secondshift.runs.transitions import finish_run
from secondshift.runs.usage_waits import held_logins, note_wait, waits_for_usage

logger = logging.getLogger(__name__)

DISPATCH_BATCH = 500

RUN_ENQUEUE_FAILED = "The durable workflow could not be enqueued."
# A start hands its run to the queue right after saving it. Older than this,
# the process that saved it has stopped before the handoff or its record.
UNQUEUED_GRACE_SECONDS = 60


class RunEnqueueFailed(Exception):
    """The workflow could not be queued and the run was marked failed."""

    def __init__(self, run: Run) -> None:
        super().__init__(RUN_ENQUEUE_FAILED)
        self.run = run


def enqueue_run(run: Run) -> str:
    if run.job_id is None:
        return enqueue_task(run)
    if waits_for_usage(run):
        # The worker queues it later, in recover_unqueued_runs.
        note_wait(run)
        return ""
    try:
        workflow_id = queue_workflow(run)
    except Exception as error:
        add_event(run.pk, RUN_ENQUEUE_FAILED, level="error")
        failed = finish_run(
            run.pk,
            Run.Status.FAILED,
            RUN_ENQUEUE_FAILED,
            only_from={Run.Status.QUEUED},
            failure=RunFailure.NOT_QUEUED,
        )
        if failed is not None:
            raise RunEnqueueFailed(failed) from error
        raise
    return record_workflow(run, workflow_id)


def queue_workflow(run: Run) -> str:
    """Hand the run to DBOS. Raises when DBOS refuses."""
    workflow_id = run.queue_workflow_id
    options: EnqueueOptions = {
        "workflow_name": EXECUTE_RUN_WORKFLOW,
        "queue_name": settings.DBOS_QUEUE_NAME,
        "workflow_id": workflow_id,
        "application_name": settings.DBOS_APPLICATION_NAME,
    }
    client = new_dbos_client()
    try:
        workflow_id = client.enqueue(options, run.pk).get_workflow_id()
    finally:
        try:
            client.destroy()
        except Exception:
            logger.warning("Could not close execution queue client for run %s", run.pk)
    return workflow_id


def record_workflow(run: Run, workflow_id: str) -> str:
    """Save that DBOS has the run. The run may already have gone back to wait for
    usage, and then stays without a workflow so the worker queues it again."""
    if save_queued_workflow(run, workflow_id):
        run.dbos_workflow_id = workflow_id
    else:
        run.refresh_from_db(fields=["dbos_workflow_id", "usage_waits"])
    return run.dbos_workflow_id


@transaction.atomic
def enqueue_task(run: Run) -> str:
    """Hand the oldest eligible task to DBOS, once per repository at a time.

    The repository lock covers the external handoff and its acknowledgement.
    It serializes submissions, worker retries and queued cancellations.
    """
    repository = lock_repository(run.task.repository_id)
    run = repository_task_run(repository.pk, run.pk)
    if run.status != Run.Status.QUEUED:
        return ""
    if run.dbos_workflow_id:
        return run.dbos_workflow_id
    if run.scheduled_for > timezone.now():
        return ""
    if problem := task_admission_problem(run, repository):
        mark_run_terminal(
            run.pk,
            Run.Status.FAILED,
            problem,
            workflow_status=WorkflowStatus.NOT_ADMITTED,
        )
        return ""
    held = held_logins()
    if waits_for_usage(run, held):
        note_wait(run)
        return ""
    if has_dispatched_task(repository.pk):
        return ""
    first = first_due_task(repository.pk, timezone.now(), held)
    if first is None or first.pk != run.pk:
        return ""
    try:
        return record_workflow(run, queue_workflow(run))
    except Exception:
        # The Run is the durable outbox. Retry with the same workflow ID,
        # including after a crash between DBOS accepting and our save.
        add_event_once(
            run.pk,
            "Waiting for the execution queue. The worker will retry automatically.",
            "warning",
        )
        return ""


def dispatch_waiting_tasks() -> int:
    """Recover committed submissions and advance the queue on each worker pass."""
    waiting = waiting_tasks(timezone.now(), DISPATCH_BATCH, held_logins())
    return sum(bool(enqueue_task(run)) for run in waiting)


def hand_off(run: Run) -> bool:
    """Queue a saved job run from the worker. False when the queue refuses.

    The run then stays queued without a workflow, and recover_unqueued_runs
    tries again.
    """
    try:
        record_workflow(run, queue_workflow(run))
    except Exception:
        logger.warning("Could not queue run %s yet", run.pk, exc_info=True)
        return False
    return True


def recover_unqueued_runs() -> int:
    """Hand the queue job runs that a stopped process saved but never queued,
    and the ones whose login has usage again.

    Such a run stays queued and blocks its job's next start. The workflow ID
    comes from the run, so a run the queue did accept gets its workflow back
    instead of a second one.
    """
    created_before = timezone.now() - timedelta(seconds=UNQUEUED_GRACE_SECONDS)
    recovered = 0
    for run in unqueued_job_runs(created_before, 500, held_logins()):
        # Looked up again, because the run before may be trying the same login.
        if waits_for_usage(run) or beside_a_manual_run(run):
            continue
        recovered += hand_off(run)
    return recovered


def beside_a_manual_run(run: Run) -> bool:
    """Run now may start while a run waits for usage. That run then waits for it
    too, so the job never has more runs going than it allows."""
    going = [item for item in active_job_runs(run.job) if item.dbos_workflow_id]
    return len(going) >= run.job.max_parallel_runs
