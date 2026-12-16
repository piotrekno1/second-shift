"""Queries and writes on runner sessions, their commands and relayed agent calls."""

from typing import Any
from uuid import UUID, uuid4

from django.db import transaction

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


def open_relay(session_id: str, token_hash: str) -> None:
    AgentRelay.objects.update_or_create(
        session_id=session_id, defaults={"token_hash": token_hash}
    )


def close_relay(session_id: str) -> None:
    """Remove the relay and every call it still holds."""
    AgentRelay.objects.filter(session_id=session_id).delete()


def relay_for_token(token_hash: str) -> AgentRelay | None:
    return AgentRelay.objects.filter(token_hash=token_hash).first()


def unanswered_call_count(relay_id: int) -> int:
    return AgentCall.objects.filter(relay_id=relay_id, answer_status=None).count()


def add_call(relay_id: int, body: bytes) -> AgentCall:
    return AgentCall.objects.create(id=uuid4(), relay_id=relay_id, body=body)


def find_call(call_id: UUID) -> AgentCall | None:
    return AgentCall.objects.filter(pk=call_id).first()


def delete_call(call_id: UUID) -> None:
    AgentCall.objects.filter(pk=call_id).delete()


def take_calls(session_id: str) -> list[AgentCall]:
    """The session's calls nobody has collected, marked collected."""
    with transaction.atomic():
        calls = list(
            AgentCall.objects.select_for_update()
            .filter(relay__session_id=session_id, collected=False)
            .order_by("created_at")
        )
        AgentCall.objects.filter(pk__in=[call.pk for call in calls]).update(
            collected=True
        )
    return calls


def set_call_answer(session_id: str, call_id: UUID, status: int, body: bytes) -> bool:
    """Store the answer to a collected call. False when it is gone or answered."""
    return bool(
        AgentCall.objects.filter(
            pk=call_id,
            relay__session_id=session_id,
            collected=True,
            answer_status=None,
        ).update(answer_status=status, answer=body)
    )
