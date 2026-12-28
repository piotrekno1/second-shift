from enum import StrEnum
from typing import Literal

from dbos import DBOSClient
from django.conf import settings
from django.db import transaction

from secondshift.runs.constants import EVENT_PHASE, RunPhase
from secondshift.runs.dao import (
    active_workflows,
    add_event,
    finish_delivery,
    lock_retrying_delivery,
    lock_run_in,
    retrying_deliveries,
)
from secondshift.runs.models import Run, RunDelivery, RunFailure
from secondshift.runs.transitions import finish_run


class WorkflowStatus(StrEnum):
    """DBOS workflow statuses, plus the one recorded before DBOS starts a run."""

    ERROR = "ERROR"
    MAX_RECOVERY_ATTEMPTS_EXCEEDED = "MAX_RECOVERY_ATTEMPTS_EXCEEDED"
    CANCELLED = "CANCELLED"
    SUCCESS = "SUCCESS"
    NOT_ADMITTED = "NOT_ADMITTED"


TERMINAL_WORKFLOW_STATUSES = {
    WorkflowStatus.ERROR,
    WorkflowStatus.MAX_RECOVERY_ATTEMPTS_EXCEEDED,
    WorkflowStatus.CANCELLED,
    WorkflowStatus.SUCCESS,
}


@transaction.atomic
def mark_run_terminal(
    run_id: int,
    status: Literal["failed", "canceled"],
    summary: str,
    *,
    workflow_status: WorkflowStatus,
    metadata: dict[str, object] | None = None,
    failure: RunFailure = RunFailure.OTHER,
    reason: str = "",
) -> bool:
    run = finish_run(run_id, status, summary, failure=failure, reason=reason)
    if run is None:
        return False
    add_event(
        run.pk,
        summary,
        level="error" if status == Run.Status.FAILED else "info",
        metadata={
            **(metadata or {}),
            "workflow_status": workflow_status,
            EVENT_PHASE: RunPhase.DELIVERY,
        },
    )
    return True


RECONCILE_BATCH = 500


def reconcile_terminal_workflows(client: DBOSClient) -> int:
    """Finish runs whose workflow has ended, checking every active run.

    The runs go in batches by id, so a long backlog can't hide older ones.
    """
    reconciled = 0
    after_id = 0
    while batch := active_workflows(after_id, RECONCILE_BATCH):
        reconciled += reconcile_batch(client, batch)
        after_id = batch[-1][0]
    return reconciled


def reconcile_batch(client: DBOSClient, pending_runs: list[tuple[int, str]]) -> int:
    workflows = client.list_workflows(
        workflow_ids=[workflow_id for _, workflow_id in pending_runs],
        application_name=settings.DBOS_APPLICATION_NAME,
        load_input=False,
        load_output=False,
    )
    run_ids = {workflow_id: run_id for run_id, workflow_id in pending_runs}
    reconciled = 0
    for workflow in workflows:
        if workflow.status not in TERMINAL_WORKFLOW_STATUSES:
            continue
        run_id = run_ids.get(workflow.workflow_id)
        if run_id is None:
            continue
        if workflow.status == WorkflowStatus.CANCELLED:
            status = Run.Status.CANCELED
            summary = "The durable workflow was canceled before the run completed."
        elif workflow.status == WorkflowStatus.SUCCESS:
            status = Run.Status.FAILED
            summary = "The workflow completed without persisting a terminal run result."
        else:
            status = Run.Status.FAILED
            summary = "The durable workflow failed before the run completed."
        reconciled += int(
            finish_ended_run(
                run_id, workflow.workflow_id, status, summary, workflow.status
            )
        )
    return reconciled


@transaction.atomic
def finish_ended_run(
    run_id: int,
    workflow_id: str,
    status: Literal["failed", "canceled"],
    summary: str,
    workflow_status: WorkflowStatus,
) -> bool:
    # The lock checks the workflow again, because the run may have gone back to
    # wait for usage since the batch was read.
    run = lock_run_in(run_id, Run.ACTIVE_STATUSES)
    if run is None or run.dbos_workflow_id != workflow_id:
        return False
    return mark_run_terminal(run_id, status, summary, workflow_status=workflow_status)


RETRY_STOPPED_MESSAGE = "The retry stopped before it finished. Try it again."


def reconcile_delivery_retries(client: DBOSClient) -> int:
    """Fail retried deliveries whose retry workflow ended without an outcome.

    Such a delivery would stay retrying, and only a failed one can be retried.
    """
    reconciled = 0
    after_id = 0
    while batch := retrying_deliveries(after_id, RECONCILE_BATCH):
        reconciled += reconcile_retry_batch(client, batch)
        after_id = batch[-1][0]
    return reconciled


def reconcile_retry_batch(client: DBOSClient, pending: list[tuple[int, str]]) -> int:
    workflows = client.list_workflows(
        workflow_ids=[workflow_id for _, workflow_id in pending],
        application_name=settings.DBOS_APPLICATION_NAME,
        load_input=False,
        load_output=False,
    )
    ended = {
        workflow.workflow_id
        for workflow in workflows
        if workflow.status in TERMINAL_WORKFLOW_STATUSES
    }
    return sum(
        fail_stopped_retry(delivery_id, workflow_id)
        for delivery_id, workflow_id in pending
        if workflow_id in ended
    )


@transaction.atomic
def fail_stopped_retry(delivery_id: int, workflow_id: str) -> bool:
    # The lock checks the workflow again, so an outcome the retry saved or a
    # newer retry is left alone.
    delivery = lock_retrying_delivery(delivery_id, workflow_id)
    if delivery is None:
        return False
    finish_delivery(delivery, RunDelivery.Status.FAILED, RETRY_STOPPED_MESSAGE)
    return True
