"""The inbox on a session's VM: calls out on standard output, answers back in."""

import base64
import http.client
import io
import json
import socket
import threading
import time
import tracemalloc
from collections.abc import Iterator
from typing import Any

import pytest

from secondshift.agent.image import inbox
from secondshift.agent.image.claude import command as claude
from secondshift.agent.image.inbox import Inbox, handler_for
from secondshift.runner import relay as runner_relay
from secondshift.runner_protocol import relay
from secondshift.runner_protocol.agents import AGENT_BROKER_PATH


class Lines(io.StringIO):
    """Standard output that tells the test when a call goes out."""

    def __init__(self) -> None:
        super().__init__()
        self.written = threading.Event()

    def write(self, text: str) -> int:
        size = super().write(text)
        self.written.set()
        return size

    def calls(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.getvalue().splitlines()]


@pytest.fixture
def served() -> Iterator[tuple[Inbox, Lines, int]]:
    output = Lines()
    box = Inbox(output)
    server = inbox.Server(("127.0.0.1", 0), handler_for(box))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield box, output, server.server_address[1]
    box.release_all()
    server.shutdown()


def post(
    port: int,
    body: bytes,
    headers: dict[str, str] | None = None,
    path: str = "/gateway/agent/mcp",
) -> Any:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("POST", path, body, headers or {})
    return connection.getresponse()


def answer_when_asked(box: Inbox, output: Lines, status: int, body: bytes) -> None:
    def answer() -> None:
        output.written.wait(5)
        call = output.calls()[-1]
        reply = {"id": call["id"], "status": status, "body": base64.b64encode(body)}
        box.answer(json.dumps(reply | {"body": reply["body"].decode()}))

    threading.Thread(target=answer, daemon=True).start()


def test_limits_match_the_relay() -> None:
    assert inbox.MAX_CALL_BYTES == relay.MAX_CALL_BYTES
    assert inbox.MAX_MODEL_CALL_BYTES == relay.MAX_MODEL_CALL_BYTES
    assert not f"/{AGENT_BROKER_PATH}".startswith(inbox.MODEL_PATHS)
    for path in relay.MODEL_PATHS:
        assert f"/{relay.MODEL_PREFIX}{path}".startswith(inbox.MODEL_PATHS)
    # The runner limits each kind, and answers before the inbox gives up.
    assert inbox.MAX_WAITING_CALLS == 2 * runner_relay.MAX_UNANSWERED_CALLS
    cli_seconds = int(claude.MODEL_WAIT_MS) / 1000
    assert (
        runner_relay.MODEL_ANSWER_WAIT_SECONDS
        < inbox.MODEL_ANSWER_WAIT_SECONDS
        < cli_seconds
    )


def test_a_call_goes_out_with_its_token_and_its_answer_comes_back(
    served: tuple[Inbox, Lines, int],
) -> None:
    box, output, port = served
    answer_when_asked(box, output, 200, b'{"result": 1}')

    response = post(port, b'{"call": 1}', {"Authorization": "Bearer broker-token"})

    assert (response.status, response.read()) == (200, b'{"result": 1}')
    (call,) = output.calls()
    assert call["token"] == "broker-token"
    assert call["path"] == "/gateway/agent/mcp"
    assert "authorization" not in call["headers"]
    assert base64.b64decode(call["body"]) == b'{"call": 1}'


def test_a_chunked_call_is_read_whole(served: tuple[Inbox, Lines, int]) -> None:
    box, output, port = served
    answer_when_asked(box, output, 200, b"{}")
    with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
        client.sendall(
            b"POST /gateway/agent/mcp HTTP/1.1\r\nHost: x\r\n"
            b"Transfer-Encoding: chunked\r\n\r\n"
            b"5\r\nhello\r\n6\r\n world\r\n0\r\n\r\n"
        )
        assert client.recv(100).startswith(b"HTTP/1.1 200")
    assert base64.b64decode(output.calls()[0]["body"]) == b"hello world"


def test_only_posts_of_bounded_size_are_taken(served: tuple[Inbox, Lines, int]) -> None:
    _, output, port = served
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    connection.request("GET", "/gateway/agent/mcp")
    assert connection.getresponse().status == 405

    # The inbox refuses a call from its length alone, without reading it.
    with socket.create_connection(("127.0.0.1", port), timeout=5) as client:
        size = inbox.MAX_CALL_BYTES + 1
        client.sendall(
            f"POST / HTTP/1.1\r\nHost: x\r\nContent-Length: {size}\r\n\r\n".encode()
        )
        assert client.recv(100).startswith(b"HTTP/1.1 413")
    assert output.calls() == []


def test_an_answer_the_inbox_did_not_ask_for_is_dropped() -> None:
    box = Inbox(Lines())
    box.answer("not json")
    box.answer(json.dumps({"id": 99, "status": 200, "body": ""}))
    assert box.waiting == {}


def test_calls_end_when_the_runner_goes_away(
    served: tuple[Inbox, Lines, int],
) -> None:
    box, output, port = served

    def leave() -> None:
        output.written.wait(5)
        box.release_all()

    threading.Thread(target=leave, daemon=True).start()
    assert post(port, b"{}").status == 504


def test_too_many_waiting_calls_are_refused() -> None:
    box = Inbox(Lines())
    for number in range(inbox.MAX_WAITING_CALLS):
        box.waiting[number] = (threading.Event(), [])
    with pytest.raises(inbox.Refused) as refused:
        box.send("/gateway/agent/mcp", "token", {}, b"{}")
    assert refused.value.status == 429


def test_a_waiting_call_does_not_stay_in_memory(
    served: tuple[Inbox, Lines, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A VM has 1 GiB, and an agent may have sixteen calls of 32 MiB waiting."""
    box, output, port = served
    # Standard output keeps nothing in a real inbox either.
    monkeypatch.setattr(output, "write", lambda text: output.written.set() or len(text))
    size = 8 * 1024 * 1024
    body = b"x" * size
    tracemalloc.start()
    try:
        waiting = threading.Thread(
            target=lambda: post(port, body, path="/gateway/anthropic/v1/messages"),
            daemon=True,
        )
        waiting.start()
        assert output.written.wait(5)
        for _ in range(50):
            held = tracemalloc.get_traced_memory()[0]
            if held < size / 2:
                break
            time.sleep(0.1)
    finally:
        tracemalloc.stop()
    assert held < size / 2
    assert len(box.waiting) == 1


@pytest.mark.parametrize(
    ("path", "retry"),
    [("/gateway/anthropic/v1/messages", "false"), ("/gateway/agent/mcp", None)],
)
def test_a_model_call_whose_answer_was_lost_is_not_repeated(
    served: tuple[Inbox, Lines, int],
    monkeypatch: pytest.MonkeyPatch,
    path: str,
    retry: str | None,
) -> None:
    monkeypatch.setattr(inbox, "MODEL_ANSWER_WAIT_SECONDS", 0.05)
    monkeypatch.setattr(inbox, "ANSWER_WAIT_SECONDS", 0.05)

    response = post(served[2], b"{}", path=path)

    assert (response.status, response.headers["x-should-retry"]) == (504, retry)
