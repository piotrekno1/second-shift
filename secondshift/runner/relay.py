"""Calls from this runner's agents, kept until the worker answers them.

See secondshift.runner_protocol.relay. The runner checks the agent's token
and passes each call and its answer through without reading them.
"""

import hashlib
import time
from collections.abc import Callable, Collection, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from django.conf import settings
from django.db import transaction
from django.http import HttpRequest
from django.utils import timezone

from secondshift.runner import dao
from secondshift.runner.backends import hosts_class
from secondshift.runner_protocol.agents import AGENT_BROKER_PATH
from secondshift.runner_protocol.relay import (
    MAX_ANSWER_BYTES,
    MAX_CALL_BYTES,
    MAX_MODEL_CALL_BYTES,
    MODEL_ANSWER_HEADERS,
    MODEL_CALL_HEADERS,
    MODEL_PATHS,
    MODEL_PREFIX,
    MODEL_REPLY_SECONDS,
    NO_RETRY,
    RelayedAnswer,
    RelayedCall,
    only,
)

# How long an agent waits for the worker to answer one call.
ANSWER_WAIT_SECONDS = 600
# A little longer than the worker gives a model reply.
MODEL_ANSWER_WAIT_SECONDS = MODEL_REPLY_SECONDS + 60
# How often a waiting request looks for news.
POLL_SECONDS = 0.2
# Calls of each kind one agent may have waiting at once.
MAX_UNANSWERED_CALLS = 16


class RelayFull(Exception):
    pass


def relay_enabled() -> bool:
    """Whether this runner's agents send their calls through it.

    An agent on a session's own host, such as a Namespace VM, always does,
    over the runner's own connection to it, so that needs no port. Agents on
    Docker need the relay port.
    """
    return bool(settings.AGENT_RELAY_PORT) or hosts_class().proxies_per_session


def on_relay_port(request: HttpRequest) -> bool:
    """Whether the request came in on the relay port, which agents reach.

    The port is the listening socket's, not anything the caller sends.
    """
    return bool(settings.AGENT_RELAY_PORT) and request.META.get("SERVER_PORT") == str(
        settings.AGENT_RELAY_PORT
    )


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@contextmanager
def relaying(
    session_id: str, broker_token: str, model_token: str = ""
) -> Iterator[None]:
    """Accept the agent's calls while it runs. Nothing when the relay is off."""
    if not relay_enabled():
        yield
        return
    relay_id = dao.open_relay(
        session_id,
        token_hash(broker_token),
        token_hash(model_token) if model_token else None,
    )
    try:
        yield
    finally:
        # A call may be on its way in. Removing the relay waits for it, or the
        # new call would still point at the relay and the removal would fail.
        with transaction.atomic():
            dao.lock_relay(relay_id)
            dao.close_relay(relay_id)


def call_limit(path: str) -> int:
    """The largest body the relay takes at this path."""
    return MAX_CALL_BYTES if path == AGENT_BROKER_PATH else MAX_MODEL_CALL_BYTES


@dataclass(frozen=True)
class WaitingCall:
    """A call the runner took, and how long its agent waits for the answer."""

    id: UUID
    seconds: float
    # What the agent gets when no answer comes.
    timed_out: RelayedAnswer


def accept_call(
    path: str, token: str, body: bytes, headers: dict[str, str]
) -> WaitingCall | RelayedAnswer:
    """Keep an agent's call for the worker, or refuse it.

    `path` is the one the agent asked for, without its first slash or its
    query. This is apart from finish_call so that nothing holds the body,
    which can be large, while the agent waits.
    """
    model_path = ""
    if path != AGENT_BROKER_PATH:
        prefix, model_path = path[: len(MODEL_PREFIX)], path[len(MODEL_PREFIX) :]
        if prefix != MODEL_PREFIX or model_path not in MODEL_PATHS:
            return RelayedAnswer(404, b"")
    if len(body) > call_limit(path):
        return RelayedAnswer(413, b"")
    try:
        call_id = submit_call(token, body, model_path, headers)
    except RelayFull:
        return RelayedAnswer(429, b"")
    if call_id is None:
        return RelayedAnswer(401, b"", NO_RETRY)
    if model_path:
        # The provider may have been paid already, so the CLI must not repeat it.
        timed_out = RelayedAnswer(504, b"", NO_RETRY)
        return WaitingCall(call_id, MODEL_ANSWER_WAIT_SECONDS, timed_out)
    return WaitingCall(call_id, ANSWER_WAIT_SECONDS, RelayedAnswer(504, b""))


def finish_call(accepted: WaitingCall | RelayedAnswer) -> RelayedAnswer:
    """What the agent gets, once the worker has answered."""
    if isinstance(accepted, RelayedAnswer):
        return accepted
    return wait_for_answer(accepted.id, accepted.seconds) or accepted.timed_out


def submit_call(
    token: str,
    body: bytes,
    model_path: str = "",
    headers: dict[str, str] | None = None,
) -> UUID | None:
    """Keep a call for the worker. None when no running agent has this token.

    The broker's token is good only for tool calls, and the model gateway's
    only for model calls.
    """
    find = dao.relay_for_model_token if model_path else dao.relay_for_token
    relay = find(token_hash(token)) if token else None
    if relay is None:
        return None
    kept = only(MODEL_CALL_HEADERS, headers or {}) if model_path else {}
    # Calls that arrive together are counted one after another.
    with transaction.atomic():
        if not dao.lock_relay(relay.pk):
            return None
        waiting = dao.unanswered_call_count(relay.pk, for_model=bool(model_path))
        if waiting >= MAX_UNANSWERED_CALLS:
            raise RelayFull
        return dao.add_call(relay.pk, body, model_path, kept).pk


def wait_for_answer(
    call_id: UUID,
    timeout: float = ANSWER_WAIT_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> RelayedAnswer | None:
    """The worker's answer, or None when it doesn't come in time or the agent
    ended. The call is gone either way.
    """
    deadline = clock() + timeout
    while True:
        answered = dao.call_answered(call_id)
        if answered is None:
            return None
        if answered:
            call = dao.take_answer(call_id)
            if call is None or call.answer_status is None:
                return None
            return RelayedAnswer(
                call.answer_status, bytes(call.answer or b""), call.answer_headers
            )
        if clock() >= deadline:
            dao.delete_call(call_id)
            return None
        sleep(POLL_SECONDS)


def collect_calls(
    session_id: str,
    wait: float,
    held: Collection[UUID] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> list[RelayedCall]:
    """The session's new calls, waiting up to `wait` seconds for one.

    `held` names the model calls the worker is answering. See dao.take_calls.
    """
    deadline = clock() + wait
    while True:
        calls = dao.take_calls(session_id, MAX_MODEL_CALL_BYTES, held)
        if calls or clock() >= deadline:
            return [
                RelayedCall(
                    str(call.pk),
                    bytes(call.body),
                    call.model_path,
                    call.headers,
                    reply_seconds(call.created_at),
                )
                for call in calls
            ]
        sleep(POLL_SECONDS)


def reply_seconds(asked_at: datetime) -> float:
    """How long the worker has left for a reply to a model call."""
    return MODEL_REPLY_SECONDS - (timezone.now() - asked_at).total_seconds()


def answer_call(session_id: str, call_id: UUID, answer: RelayedAnswer) -> bool:
    if len(answer.body) > MAX_ANSWER_BYTES and dao.is_tool_call(call_id):
        raise ValueError("The answer is too large.")
    headers = only(MODEL_ANSWER_HEADERS, answer.headers)
    return dao.set_call_answer(session_id, call_id, answer.status, answer.body, headers)
