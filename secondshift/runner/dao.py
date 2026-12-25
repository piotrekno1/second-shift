"""Queries and writes on runner sessions, their commands and relayed agent calls."""

from collections.abc import Collection
from typing import Any
from uuid import UUID, uuid4

from django.db import transaction
from django.db.models import Q

from secondshift.runner.models import (
    AgentCall,
    AgentRelay,
    RunnerCommand,
    RunnerSession,
)


def has_sessions() -> bool:
    """Whether any session exists. The health check uses it to reach the database."""
    return RunnerSession.objects.exists()


def get_session(session_id: str) -> RunnerSession:
    """The session. Raises RunnerSession.DoesNotExist when there is none."""
    return RunnerSession.objects.get(session_id=session_id)


def lock_session(session_id: str, active_only: bool = False) -> RunnerSession | None:
    """Lock the session for this transaction. None when it does not exist."""
    sessions = RunnerSession.objects.select_for_update().filter(session_id=session_id)
    if active_only:
        sessions = sessions.filter(status=RunnerSession.Status.ACTIVE)
    return sessions.first()


def is_session_active(session_id: str) -> bool:
    return RunnerSession.objects.filter(
        session_id=session_id, status=RunnerSession.Status.ACTIVE
    ).exists()


def create_session(**fields: Any) -> RunnerSession:
    """Record a new session. Raises IntegrityError when the run already has one."""
    return RunnerSession.objects.create(**fields)


def finish_starting(session_id: str, status: RunnerSession.Status) -> bool:
    """Move a starting session on. False when a stop came first."""
    return bool(
        RunnerSession.objects.filter(
            session_id=session_id, status=RunnerSession.Status.STARTING
        ).update(status=status)
    )


def set_command_timeout(session_id: str, available: bool) -> None:
    RunnerSession.objects.filter(session_id=session_id).update(
        command_timeout=available
    )


def session_host_instance(session_id: str) -> str:
    """The VM the session runs on, or empty when it has none."""
    return (
        RunnerSession.objects.filter(session_id=session_id)
        .values_list("host_instance", flat=True)
        .first()
        or ""
    )


def set_session_host_instance(session_id: str, instance: str) -> None:
    RunnerSession.objects.filter(session_id=session_id).update(host_instance=instance)


def session_command(session: RunnerSession, call_id: str) -> RunnerCommand | None:
    """The command already reserved for this call, if any."""
    return RunnerCommand.objects.filter(session=session, call_id=call_id).first()


def create_command(
    session: RunnerSession, call_id: str, fingerprint: str
) -> RunnerCommand:
    """Reserve a call before running it."""
    return RunnerCommand.objects.create(
        session=session, call_id=call_id, fingerprint=fingerprint
    )


def complete_command(
    session: RunnerSession, call_id: str, exit_code: int, output: str, timed_out: bool
) -> None:
    """Store the outcome of a reserved call."""
    RunnerCommand.objects.filter(session=session, call_id=call_id).update(
        status=RunnerCommand.Status.COMPLETED,
        exit_code=exit_code,
        output=output,
        timed_out=timed_out,
    )


def open_relay(session_id: str, token_hash: str, model_token_hash: str | None) -> int:
    relay, _ = AgentRelay.objects.update_or_create(
        session_id=session_id,
        defaults={"token_hash": token_hash, "model_token_hash": model_token_hash},
    )
    return relay.pk


def close_relay(relay_id: int) -> None:
    """Remove the relay and every call it still holds."""
    AgentRelay.objects.filter(pk=relay_id).delete()


def relay_for_token(token_hash: str) -> AgentRelay | None:
    return AgentRelay.objects.filter(token_hash=token_hash).first()


def relay_for_model_token(token_hash: str) -> AgentRelay | None:
    return AgentRelay.objects.filter(model_token_hash=token_hash).first()


def lock_relay(relay_id: int) -> bool:
    """Lock the relay for this transaction. False when the agent has ended."""
    relays = AgentRelay.objects.select_for_update().filter(pk=relay_id)
    return relays.first() is not None


def unanswered_call_count(relay_id: int, for_model: bool) -> int:
    """The agent's waiting model calls, or its waiting tool calls."""
    calls = AgentCall.objects.filter(relay_id=relay_id, answer_status=None)
    tool_call = Q(model_path="")
    return calls.filter(~tool_call if for_model else tool_call).count()


def add_call(
    relay_id: int, body: bytes, model_path: str, headers: dict[str, str]
) -> AgentCall:
    return AgentCall.objects.create(
        id=uuid4(),
        relay_id=relay_id,
        body=body,
        model_path=model_path,
        headers=headers,
    )


def is_tool_call(call_id: UUID) -> bool:
    """False for a model call, and for a call that is gone."""
    return AgentCall.objects.filter(pk=call_id, model_path="").exists()


def call_answered(call_id: UUID) -> bool | None:
    """Whether the call has its answer. None when it is gone.

    Asked several times a second, so it leaves the body, which can be large.
    """
    status = AgentCall.objects.filter(pk=call_id).values_list("answer_status").first()
    return None if status is None else status[0] is not None


def take_answer(call_id: UUID) -> AgentCall | None:
    """Remove the call and return it, without what the agent sent."""
    call = AgentCall.objects.filter(pk=call_id).defer("body").first()
    delete_call(call_id)
    return call


def delete_call(call_id: UUID) -> None:
    AgentCall.objects.filter(pk=call_id).delete()


def take_calls(
    session_id: str, max_bytes: int, held: Collection[UUID] | None = None
) -> list[AgentCall]:
    """The session's calls nobody has collected, marked collected.

    Stops after `max_bytes`, with at least one call. The rest wait for the
    next collection. With `held`, the model calls the worker already has, it
    also hands out again any other unanswered one, which was lost on its way.
    """
    due = Q(collected=False)
    if held is not None:
        due |= Q(answer_status=None) & ~Q(model_path="") & ~Q(pk__in=held)
    calls: list[AgentCall] = []
    with transaction.atomic():
        waiting = (
            AgentCall.objects.select_for_update()
            .filter(due, relay__session_id=session_id)
            .order_by("created_at")
            .values_list("pk", flat=True)
        )
        size = 0
        for pk in list(waiting):
            call = AgentCall.objects.get(pk=pk)
            size += len(call.body)
            if calls and size > max_bytes:
                break
            calls.append(call)
        AgentCall.objects.filter(pk__in=[call.pk for call in calls]).update(
            collected=True
        )
    return calls


def set_call_answer(
    session_id: str, call_id: UUID, status: int, body: bytes, headers: dict[str, str]
) -> bool:
    """Store the answer to a collected call. False when it is gone or answered."""
    return bool(
        AgentCall.objects.filter(
            pk=call_id,
            relay__session_id=session_id,
            collected=True,
            answer_status=None,
        ).update(answer_status=status, answer=body, answer_headers=headers)
    )
