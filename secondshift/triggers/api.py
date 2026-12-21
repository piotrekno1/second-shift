import logging

from django.conf import settings
from django.http import HttpRequest, HttpResponse
from ninja import Router, Status
from ninja.errors import HttpError
from ninja.security import django_auth

from secondshift.jobs.access import job_for_request
from secondshift.jobs.manifest import TriggerKind
from secondshift.triggers.dao import trigger_for_url
from secondshift.triggers.github import GITHUB_WEBHOOK_PATH, receive_github
from secondshift.triggers.schemas import (
    GitHubWebhookReceivedSchema,
    TriggerChangeSchema,
    TriggerEnabledSchema,
    TriggerLimitSchema,
    TriggerReceivedSchema,
    TriggerSchema,
)
from secondshift.triggers.serialization import (
    serialize_change,
    serialize_job_triggers,
    serialize_trigger,
)
from secondshift.triggers.services import (
    TriggerError,
    receive,
    rotate_secret,
    set_runs_per_hour,
    set_trigger_enabled,
)
from secondshift.workspaces.access import Action, require

logger = logging.getLogger(__name__)

router = Router(auth=django_auth, tags=["triggers"])


@router.get("/jobs/{job_id}/triggers", response=list[TriggerSchema])
def job_triggers(request: HttpRequest, job_id: int) -> list[TriggerSchema]:
    return serialize_job_triggers(job_for_request(request, job_id))


@router.post("/jobs/{job_id}/triggers/{kind}/enabled", response=TriggerChangeSchema)
def set_enabled(
    request: HttpRequest, job_id: int, kind: TriggerKind, payload: TriggerEnabledSchema
) -> TriggerChangeSchema:
    job = job_for_request(request, job_id)
    require(request, Action.MANAGE_TRIGGERS)
    try:
        change = set_trigger_enabled(job, kind, payload.enabled)
    except TriggerError as error:
        raise HttpError(409, str(error)) from error
    return serialize_change(job, change)


@router.post("/jobs/{job_id}/triggers/{kind}/rotate", response=TriggerChangeSchema)
def rotate(request: HttpRequest, job_id: int, kind: TriggerKind) -> TriggerChangeSchema:
    job = job_for_request(request, job_id)
    require(request, Action.MANAGE_TRIGGERS)
    try:
        change = rotate_secret(job, kind)
    except TriggerError as error:
        raise HttpError(409, str(error)) from error
    return serialize_change(job, change)


@router.post("/jobs/{job_id}/triggers/{kind}/limit", response=TriggerSchema)
def set_limit(
    request: HttpRequest, job_id: int, kind: TriggerKind, payload: TriggerLimitSchema
) -> TriggerSchema:
    job = job_for_request(request, job_id)
    require(request, Action.MANAGE_TRIGGERS)
    try:
        trigger = set_runs_per_hour(job, kind, payload.runs_per_hour)
    except TriggerError as error:
        raise HttpError(409, str(error)) from error
    return serialize_trigger(job, kind, trigger)


@router.post(
    GITHUB_WEBHOOK_PATH,
    auth=None,
    response={
        frozenset({200, 202, 400, 401, 409, 413, 429, 503}): GitHubWebhookReceivedSchema
    },
    include_in_schema=False,
)
def receive_github_webhook(request: HttpRequest) -> Status[GitHubWebhookReceivedSchema]:
    if (
        int(request.headers.get("Content-Length") or 0)
        > settings.TRIGGER_MAX_BODY_BYTES
    ):
        return Status(
            413, GitHubWebhookReceivedSchema(detail="The request body is too large.")
        )
    body = request.body
    if len(body) > settings.TRIGGER_MAX_BODY_BYTES:
        return Status(
            413, GitHubWebhookReceivedSchema(detail="The request body is too large.")
        )
    status, result = receive_github(request.headers, body)
    return Status(status, result)


@router.post(
    "/triggers/{public_id}",
    auth=None,
    response={
        frozenset({200, 202, 401, 409, 413, 429, 503}): TriggerReceivedSchema,
    },
    include_in_schema=False,
)
def receive_trigger(
    request: HttpRequest, response: HttpResponse, public_id: str
) -> Status[TriggerReceivedSchema]:
    """The public URL a webhook calls. Its secret is the only sign-in."""
    trigger = trigger_for_url(public_id)
    if trigger is None:
        raise HttpError(404, "Not found.")
    length = int(request.headers.get("Content-Length") or 0)
    if length > settings.TRIGGER_MAX_BODY_BYTES:
        return Status(
            413, TriggerReceivedSchema(detail="The request body is too large.")
        )
    body = request.body
    if len(body) > settings.TRIGGER_MAX_BODY_BYTES:
        return Status(
            413, TriggerReceivedSchema(detail="The request body is too large.")
        )
    received = receive(trigger, request.headers, body)
    if received.status != 202:
        logger.info("trigger %s did not start a run: %s", trigger.pk, received.detail)
    if received.retry_after is not None:
        response["Retry-After"] = str(received.retry_after)
    return Status(
        received.status,
        TriggerReceivedSchema(
            detail=received.detail,
            run_id=received.run.pk if received.run else None,
        ),
    )
