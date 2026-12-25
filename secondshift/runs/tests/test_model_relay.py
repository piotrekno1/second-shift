"""The worker passes a relayed model call to the gateway and the reply back."""

import threading
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from typing import Any

import anyio
import httpx
import pytest

from secondshift.runner_protocol.relay import RelayedAnswer, RelayedCall
from secondshift.runner_protocol.sessions import RunnerUnreachable
from secondshift.runs.execution import agent_relay, model_relay
from secondshift.runs.execution.model_relay import gateway_answer, model_calls

TOKEN = "ssrt_model"
CALL = RelayedCall(
    "call-1",
    b'{"model": "claude-sonnet-5-5"}',
    "anthropic/v1/messages",
    {"anthropic-beta": "one", "authorization": "Bearer someone-else"},
)


def ask(
    handle: Callable[[httpx.Request], httpx.Response], call: RelayedCall = CALL
) -> RelayedAnswer:
    async def answer() -> RelayedAnswer:
        transport = httpx.MockTransport(handle)
        async with httpx.AsyncClient(transport=transport) as http:
            return await gateway_answer(http, TOKEN, call)

    return anyio.run(answer)


def test_a_call_goes_to_the_gateway_with_the_worker_s_own_token(settings: Any) -> None:
    settings.MODEL_GATEWAY_URL = "http://gateway:8001/"
    seen: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        headers = {
            "content-type": "text/event-stream",
            "request-id": "req_1",
            "set-cookie": "a=b",
        }
        return httpx.Response(200, headers=headers, content=b"event: message_stop\n\n")

    answer = ask(handle)

    assert str(seen[0].url) == "http://gateway:8001/gateway/anthropic/v1/messages"
    assert seen[0].headers["authorization"] == f"Bearer {TOKEN}"
    assert seen[0].headers["anthropic-beta"] == "one"
    assert seen[0].content == CALL.body
    assert answer == RelayedAnswer(
        200,
        b"event: message_stop\n\n",
        {"content-type": "text/event-stream", "request-id": "req_1"},
    )


def test_the_gateway_s_refusal_keeps_its_word_on_retries() -> None:
    answer = ask(lambda _: httpx.Response(429, headers={"x-should-retry": "false"}))

    assert (answer.status, answer.headers) == (429, {"x-should-retry": "false"})


def test_only_the_model_apis_are_called() -> None:
    def never(request: httpx.Request) -> httpx.Response:
        raise AssertionError(request.url)

    call = RelayedCall("call-1", b"{}", "anthropic/v1/../../agent/mcp")

    assert ask(never, call).status == 404


async def endless() -> AsyncIterator[bytes]:
    while True:
        await anyio.sleep(0.01)
        yield b"x" * 100


def test_a_broken_reply_may_be_tried_again_but_not_a_long_or_large_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(request: httpx.Request) -> httpx.Response:
        raise httpx.RemoteProtocolError("closed")

    assert ask(broken) == RelayedAnswer(502, b"")

    final = {"x-should-retry": "false"}
    monkeypatch.setattr(model_relay, "MAX_MODEL_ANSWER_BYTES", 150)
    large = ask(lambda _: httpx.Response(200, content=endless()))
    assert large == RelayedAnswer(502, b"", final)
    monkeypatch.setattr(model_relay, "MAX_MODEL_ANSWER_BYTES", 1_000_000)
    late = replace(CALL, reply_seconds=0.05)
    slow = ask(lambda _: httpx.Response(200, content=endless()), late)
    assert slow == RelayedAnswer(504, b"", final)


def test_a_call_collected_too_late_is_never_paid_for() -> None:
    def never(request: httpx.Request) -> httpx.Response:
        raise AssertionError(request.url)

    answer = ask(never, replace(CALL, reply_seconds=-1))

    assert answer == RelayedAnswer(504, b"", {"x-should-retry": "false"})


class Runner:
    """Takes answers, after refusing the first few."""

    def __init__(self, failures: int = 0) -> None:
        self.failures = failures
        self.answers: list[tuple[str, RelayedAnswer]] = []
        self.done = threading.Event()

    def answer_agent_call(
        self, session_id: str, call_id: str, answer: RelayedAnswer
    ) -> None:
        if self.failures:
            self.failures -= 1
            raise RunnerUnreachable("The runner did not answer.")
        self.answers.append((call_id, answer))
        self.done.set()


def test_a_reply_is_kept_and_paid_for_once_however_long_the_runner_is_away(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def reply(http: Any, token: str, call: RelayedCall) -> RelayedAnswer:
        paid.append(call.id)
        return RelayedAnswer(200, call.body)

    paid: list[str] = []
    monkeypatch.setattr(model_relay, "gateway_answer", reply)
    monkeypatch.setattr(model_relay, "SEND_RETRY_SECONDS", 0.01)
    monkeypatch.setattr(model_relay, "SEND_RETRY_MAX_SECONDS", 0.01)
    runner = Runner(failures=20)

    with model_calls(runner, "run-1", TOKEN) as calls:  # type: ignore[arg-type]
        calls.submit(CALL, 0)
        # The runner must not hand the call out again meanwhile.
        assert calls.held() == ["call-1"]
        assert runner.done.wait(5)

    assert paid == ["call-1"]
    assert runner.answers == [("call-1", RelayedAnswer(200, CALL.body))]
    assert calls.held() == []


def test_replies_still_on_their_way_end_with_the_agent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    waiting = threading.Barrier(3)
    cancelled: list[str] = []

    async def silent(http: Any, token: str, call: RelayedCall) -> RelayedAnswer:
        await anyio.to_thread.run_sync(waiting.wait, 5)
        try:
            await anyio.sleep(60)
        except anyio.get_cancelled_exc_class():
            cancelled.append(call.id)
            raise
        raise AssertionError

    monkeypatch.setattr(model_relay, "gateway_answer", silent)
    runner = Runner()

    with model_calls(runner, "run-1", TOKEN) as calls:  # type: ignore[arg-type]
        for number in ("a", "b"):
            calls.submit(RelayedCall(number, b"{}", CALL.model_path), 0)
        # Both are waiting at once.
        waiting.wait(5)
        assert sorted(calls.held()) == ["a", "b"]

    assert sorted(cancelled) == ["a", "b"]
    assert runner.answers == []


def test_a_waiting_model_call_does_not_hold_up_a_tool_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tool_answered = threading.Event()
    held: list[list[str] | None] = []

    async def after_the_tool(http: Any, token: str, call: RelayedCall) -> RelayedAnswer:
        assert await anyio.to_thread.run_sync(tool_answered.wait, 5)
        return RelayedAnswer(200, b"model")

    monkeypatch.setattr(model_relay, "gateway_answer", after_the_tool)
    monkeypatch.setattr(
        agent_relay, "relayed_answer", lambda lease, call: RelayedAnswer(200, b"tool")
    )
    stop = threading.Event()

    class RemoteRunner(Runner):
        batches = [[CALL], [RelayedCall("tool-1", b"{}")]]

        def __enter__(self) -> "RemoteRunner":
            return self

        def __exit__(self, *exc_info: object) -> None:
            return None

        def agent_calls(
            self, session_id: str, names: list[str] | None = None
        ) -> list[RelayedCall]:
            held.append(names)
            if self.batches:
                return self.batches.pop(0)
            if len(self.answers) == 2:
                stop.set()
            return []

        def answer_agent_call(
            self, session_id: str, call_id: str, answer: RelayedAnswer
        ) -> None:
            super().answer_agent_call(session_id, call_id, answer)
            if call_id == "tool-1":
                tool_answered.set()

    runner = RemoteRunner()
    agent_relay.relay_thread(lambda: runner, "run-1", None, stop, TOKEN)  # type: ignore[arg-type,return-value]

    assert [call_id for call_id, _ in runner.answers] == ["tool-1", "call-1"]
    # The runner is told which model calls not to hand out again.
    assert held[:2] == [[], ["call-1"]]


def test_model_calls_end_before_a_tool_that_is_still_running(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ended = threading.Event()
    both_running = threading.Barrier(3)

    async def silent(http: Any, token: str, call: RelayedCall) -> RelayedAnswer:
        await anyio.to_thread.run_sync(both_running.wait, 5)
        try:
            await anyio.sleep(60)
        finally:
            ended.set()
        raise AssertionError

    def slow_tool(lease: Any, call: RelayedCall) -> RelayedAnswer:
        both_running.wait(5)
        # Ends only once the model call has.
        return RelayedAnswer(200 if ended.wait(5) else 500, b"")

    monkeypatch.setattr(model_relay, "gateway_answer", silent)
    monkeypatch.setattr(agent_relay, "relayed_answer", slow_tool)
    stop = threading.Event()

    class EndingRunner(Runner):
        asked = 0

        def __enter__(self) -> "EndingRunner":
            return self

        def __exit__(self, *exc_info: object) -> None:
            return None

        def agent_calls(
            self, session_id: str, held: list[str] | None = None
        ) -> list[RelayedCall]:
            self.asked += 1
            if self.asked == 1:
                return [CALL, RelayedCall("tool-1", b"{}")]
            both_running.wait(5)
            # The agent ends while the runner hands out one more call.
            stop.set()
            return [RelayedCall("late", b"{}", CALL.model_path)]

    runner = EndingRunner()
    agent_relay.relay_thread(lambda: runner, "run-1", None, stop, TOKEN)  # type: ignore[arg-type,return-value]

    assert runner.answers == [("tool-1", RelayedAnswer(200, b""))]


def test_a_call_that_cannot_be_sent_gets_one_final_error() -> None:
    # HTTP headers are ASCII, and an agent may send anything.
    call = replace(CALL, headers={"accept": "caf\u00e9\u4e2d"})
    runner = Runner()

    with model_calls(runner, "run-1", TOKEN) as calls:  # type: ignore[arg-type]
        calls.submit(call, 0)
        assert runner.done.wait(5)

    final = {"x-should-retry": "false"}
    assert runner.answers == [("call-1", RelayedAnswer(500, b"", final))]


def test_time_spent_collecting_a_call_counts(monkeypatch: pytest.MonkeyPatch) -> None:
    left: list[float] = []

    async def reply(http: Any, token: str, call: RelayedCall) -> RelayedAnswer:
        left.append(call.reply_seconds)
        return RelayedAnswer(200, b"")

    monkeypatch.setattr(model_relay, "gateway_answer", reply)
    runner = Runner()

    with model_calls(runner, "run-1", TOKEN) as calls:  # type: ignore[arg-type]
        calls.submit(replace(CALL, reply_seconds=100), 40)
        assert runner.done.wait(5)

    assert left == [60]
