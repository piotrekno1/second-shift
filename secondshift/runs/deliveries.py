"""Delivering a finished run's results again, without running the agent again."""

import logging
import uuid

from dbos import EnqueueOptions
from django.conf import settings
from django.db import transaction

from secondshift.runs.constants import (
    RETRY_COMMENT_WORKFLOW,
    RETRY_HAND_BACK_WORKFLOW,
    RETRY_ISSUES_WORKFLOW,
    RETRY_NOTIFICATION_WORKFLOW,
    RETRY_PULL_REQUEST_WORKFLOW,
)
from secondshift.runs.dao import add_event, lock_delivery
from secondshift.runs.models import Run, RunDelivery
from secondshift.runs.orchestration.dbos_runtime import new_dbos_client
from secondshift.runs.services import RunRefused

logger = logging.getLogger(__name__)


class DeliveryQueueUnavailable(Exception):
    pass


# What goes to GitHub needs no connection. The repository's own GitHub access
# sends it.
GITHUB_RETRY_WORKFLOWS: dict[str, str] = {
    RunDelivery.Kind.PULL_REQUEST: RETRY_PULL_REQUEST_WORKFLOW,
    RunDelivery.Kind.ISSUES: RETRY_ISSUES_WORKFLOW,
    RunDelivery.Kind.HAND_BACK: RETRY_HAND_BACK_WORKFLOW,
    RunDelivery.Kind.COMMENT: RETRY_COMMENT_WORKFLOW,
}


def retryable(delivery: RunDelivery) -> bool:
    return delivery.status == RunDelivery.Status.FAILED and (
        delivery.kind in GITHUB_RETRY_WORKFLOWS or delivery.connection_id is not None
    )


@transaction.atomic
def retry_delivery(run: Run, delivery_id: int) -> RunDelivery:
    """Queue a failed delivery again. Authorization is checked when it is sent."""
    delivery = lock_delivery(run, delivery_id)
    if delivery.status != RunDelivery.Status.FAILED:
        raise RunRefused("Only a failed delivery can be retried.")
    if not retryable(delivery):
        raise RunRefused("The connection for this delivery was removed.")
    delivery.status = RunDelivery.Status.RETRYING
    delivery.message = "Waiting to retry."
    # Enqueued inside the transaction, so a queue outage leaves it failed.
    if workflow := GITHUB_RETRY_WORKFLOWS.get(delivery.kind):
        add_event(run.pk, f"Retrying the {delivery.get_kind_display().lower()}.")
        name = f"{delivery.kind.replace('_', '-')}-{run.pk}"
        workflow_id = enqueue_retry(workflow, name, run.pk)
    else:
        add_event(run.pk, f"Retrying the notification to {delivery.target}.")
        name = f"{run.pk}-{delivery.connection_id}"
        workflow_id = enqueue_retry(
            RETRY_NOTIFICATION_WORKFLOW, name, run.pk, delivery.connection_id
        )
    delivery.retry_workflow_id = workflow_id
    delivery.save(
        update_fields=["status", "message", "retry_workflow_id", "updated_at"]
    )
    return delivery


def queue_fix_update(run_id: int, status: str) -> None:
    enqueue_retry(RETRY_COMMENT_WORKFLOW, f"fix-{run_id}", run_id, suffix=status)


def enqueue_retry(workflow: str, name: str, *args: int, suffix: str = "") -> str:
    suffix = suffix or uuid.uuid4().hex[:12]
    options: EnqueueOptions = {
        "workflow_name": workflow,
        "queue_name": settings.DBOS_QUEUE_NAME,
        # Each retry is its own workflow. A reused ID would return the old result.
        "workflow_id": f"secondshift-delivery-{name}-{suffix}",
        "application_name": settings.DBOS_APPLICATION_NAME,
    }
    try:
        client = new_dbos_client()
    except Exception as error:
        raise DeliveryQueueUnavailable from error
    try:
        return client.enqueue(options, *args).get_workflow_id()
    except Exception as error:
        raise DeliveryQueueUnavailable from error
    finally:
        # DBOS may have accepted the retry already. Raising here would roll
        # the delivery back to failed while the retry runs, and a second
        # retry would send it twice.
        try:
            client.destroy()
        except Exception:
            logger.warning("Could not close the queue client for %s", name)
