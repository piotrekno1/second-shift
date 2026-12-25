"""Pass an agent's relayed model calls to the model gateway.

An agent on an API key can't reach the gateway from another host, so its
model calls come through the runner like its tool calls. The gateway does
everything it does for the built-in agent: it checks the run's token, its
model and its budgets, adds the provider's key and counts the usage. This
module only carries the call there and the whole reply back.

Replies can take many minutes, so they run apart from the tool calls, on an
event loop of their own. When the agent ends, the ones left are cancelled.
"""

import logging
from collections.abc import Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from dataclasses import replace

import anyio
import anyio.to_thread
import httpx
from anyio.from_thread import BlockingPortal, start_blocking_portal
from django.conf import settings

from secondshift.runner_protocol.client import HttpRunnerClient
from secondshift.runner_protocol.relay import (
    MAX_MODEL_ANSWER_BYTES,
    MODEL_ANSWER_HEADERS,
    MODEL_CALL_HEADERS,
    MODEL_PATHS,
    MODEL_PREFIX,
    NO_RETRY,
    RelayedAnswer,
    RelayedCall,
    only,
)

logger = logging.getLogger(__name__)

# How long to wait before sending a reply again. It doubles up to the maximum.
SEND_RETRY_SECONDS = 1.0
SEND_RETRY_MAX_SECONDS = 15.0
# The gateway gives up on a silent provider first, and says so.
GATEWAY_TIMEOUT = httpx.Timeout(30, read=settings.GATEWAY_READ_TIMEOUT_SECONDS + 30)


async def gateway_answer(
    http: httpx.AsyncClient, token: str, call: RelayedCall
) -> RelayedAnswer:
    """The gateway's whole answer to a model call.

    The token is the worker's own copy. The runner only checked that the
    agent has the same one.
    """
    if call.model_path not in MODEL_PATHS:
        return RelayedAnswer(404, b"", NO_RETRY)
    if call.reply_seconds <= 0:
        # The agent is about to give up, so a reply would be paid for in vain.
        return RelayedAnswer(504, b"", NO_RETRY)
    url = f"{settings.MODEL_GATEWAY_URL.rstrip('/')}/{MODEL_PREFIX}{call.model_path}"
    headers = only(MODEL_CALL_HEADERS, call.headers) | {
        "authorization": f"Bearer {token}",
        "content-type": "application/json",
    }
    body = bytearray()
    try:
        with anyio.fail_after(call.reply_seconds):
            async with http.stream(
                "POST", url, content=call.body, headers=headers
            ) as reply:
                async for chunk in reply.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_MODEL_ANSWER_BYTES:
                        logger.warning("the reply to %s is too large", call.id)
                        return RelayedAnswer(502, b"", NO_RETRY)
                kept = only(MODEL_ANSWER_HEADERS, dict(reply.headers))
                return RelayedAnswer(reply.status_code, bytes(body), kept)
    except TimeoutError:
        # Asking again would take as long, and cost as much.
        logger.warning("the reply to %s took too long", call.id)
        return RelayedAnswer(504, b"", NO_RETRY)
    except httpx.HTTPError as error:
        # The CLI tries again.
        logger.warning("model call %s failed: %s", call.id, type(error).__name__)
        return RelayedAnswer(502, b"")


class ModelCalls:
    """The model calls of one agent that are being answered."""

    def __init__(
        self,
        portal: BlockingPortal,
        http: httpx.AsyncClient,
        client: HttpRunnerClient,
        session_id: str,
        token: str,
    ) -> None:
        self.portal = portal
        self.http = http
        self.client = client
        self.session_id = session_id
        self.token = token
        self.answering: dict[str, Future[None]] = {}

    def held(self) -> list[str]:
        """The calls the runner should not hand out again."""
        return list(self.answering.copy())

    def submit(self, call: RelayedCall, collected_in: float) -> None:
        """Answer the call. Collecting it took this many seconds of its time."""
        call = replace(call, reply_seconds=call.reply_seconds - collected_in)
        task = self.portal.start_task_soon(self.answer, call)
        self.answering[call.id] = task
        task.add_done_callback(lambda _: self.answering.pop(call.id, None))

    def cancel(self) -> None:
        for task in list(self.answering.copy().values()):
            task.cancel()

    async def answer(self, call: RelayedCall) -> None:
        try:
            answer = await gateway_answer(self.http, self.token, call)
        except Exception:
            # Without an answer, the runner would hand the call out again.
            logger.exception("model call %s failed", call.id)
            answer = RelayedAnswer(500, b"", NO_RETRY)
        await self.send(call.id, answer)

    async def send(self, call_id: str, answer: RelayedAnswer) -> None:
        """Keep trying until the runner takes the answer, or the agent ends.

        The answer is paid for, and the runner asks for a dropped one again.
        It takes answers it no longer waits for too, so this ends.
        """
        wait = SEND_RETRY_SECONDS
        while True:
            try:
                await anyio.to_thread.run_sync(
                    self.client.answer_agent_call, self.session_id, call_id, answer
                )
                return
            except Exception as error:
                logger.warning("could not answer model call %s: %s", call_id, error)
                await anyio.sleep(wait)
                wait = min(wait * 2, SEND_RETRY_MAX_SECONDS)


@contextmanager
def model_calls(
    client: HttpRunnerClient, session_id: str, token: str
) -> Iterator[ModelCalls]:
    """Answer the agent's model calls until the block ends, then cancel the rest.

    A cancelled call closes its connection to the gateway, which still counts
    what the provider had sent.
    """
    with (
        start_blocking_portal() as portal,
        portal.wrap_async_context_manager(
            httpx.AsyncClient(timeout=GATEWAY_TIMEOUT)
        ) as http,
    ):
        calls = ModelCalls(portal, http, client, session_id, token)
        try:
            yield calls
        finally:
            calls.cancel()
