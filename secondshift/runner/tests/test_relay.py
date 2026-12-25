"""The runner keeps its agents' tool calls until the worker answers them."""

import base64
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote
from uuid import UUID

import pytest
from django.db import connection, connections
from django.test import Client
from django.utils import timezone

from secondshift.runner import dao, relay
from secondshift.runner.models import AgentCall, AgentRelay, RunnerSession
from secondshift.runner.relay import (
    answer_call,
    collect_calls,
    relaying,
    submit_call,
    wait_for_answer,
)
from secondshift.runner_protocol.agents import AGENT_BROKER_PATH
from secondshift.runner_protocol.relay import (
    MODEL_REPLY_SECONDS,
    RELAY_OFF,
    RelayedAnswer,
)

pytestmark = [pytest.mark.django_db, pytest.mark.urls("secondshift.runner.urls")]

RELAY_PORT = 8003
BROKER_TOKEN = "broker-token"
MODEL_TOKEN = "ssrt_model-token"
MESSAGES = "anthropic/v1/messages"
CALL = b'{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}'


@pytest.fixture
def relay_on(settings: Any, tmp_path: Path) -> str:
    settings.AGENT_RELAY_PORT = RELAY_PORT
    RunnerSession.objects.create(
        session_id="run-1",
        run_id=1,
        repository="example/agents",
        commit_sha="a" * 40,
        image="test",
        container_name="sandbox",
        workspace_path=str(tmp_path / "workspace"),
        status="active",
    )
    return settings.RUNNER_SERVICE_TOKEN


def agent_post(
    body: bytes,
    token: str = BROKER_TOKEN,
    port: int = RELAY_PORT,
    path: str = AGENT_BROKER_PATH,
    **headers: str,
) -> Any:
    return Client().post(
        f"/{path}",
        data=body,
        content_type="application/json",
        HTTP_AUTHORIZATION=f"Bearer {token}",
        SERVER_PORT=str(port),
        **headers,
    )


def api(service_token: str) -> dict[str, str]:
    return {"HTTP_AUTHORIZATION": f"Bearer {service_token}"}


def test_an_agent_call_is_answered_with_the_worker_s_answer(
    relay_on: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer = b'{"jsonrpc": "2.0", "id": 1, "result": {"tools": []}}'
    real_wait = relay.wait_for_answer

    def worker_answers(call_id: UUID, wait: float) -> RelayedAnswer | None:
        # What the worker does while the agent's request waits.
        collected = Client().get("/v1/sessions/run-1/agent/calls", **api(relay_on))
        [call] = collected.json()["calls"]
        assert base64.b64decode(call["body"]) == CALL
        stored = Client().post(
            f"/v1/sessions/run-1/agent/calls/{call['id']}?status=200",
            data=answer,
            content_type="application/octet-stream",
            **api(relay_on),
        )
        assert stored.status_code == 204
        return real_wait(call_id, timeout=1)

    monkeypatch.setattr(relay, "wait_for_answer", worker_answers)

    with relaying("run-1", BROKER_TOKEN):
        response = agent_post(CALL)

    assert response.status_code == 200
    assert response.content == answer
    assert not AgentCall.objects.exists()


def test_the_relay_is_served_only_on_its_port_and_only_when_on(
    relay_on: str, settings: Any
) -> None:
    with relaying("run-1", BROKER_TOKEN):
        assert agent_post(CALL, port=8002).status_code == 404
        settings.AGENT_RELAY_PORT = 0
        assert agent_post(CALL).status_code == 404


def test_the_runner_api_is_never_served_on_the_relay_port(relay_on: str) -> None:
    answer = Client().get(
        "/v1/environments", SERVER_PORT=str(RELAY_PORT), **api(relay_on)
    )

    assert answer.status_code == 401


def test_the_relay_refuses_a_wrong_token_and_an_oversized_call(
    relay_on: str,
) -> None:
    with relaying("run-1", BROKER_TOKEN):
        assert agent_post(CALL, token="other").status_code == 401
        assert agent_post(CALL, token="").status_code == 401
        assert agent_post(b"x" * (1024 * 1024 + 1)).status_code == 413
        assert (
            Client().get(f"/{AGENT_BROKER_PATH}", SERVER_PORT=str(RELAY_PORT))
        ).status_code == 405
    # Once the agent ends, its token is refused too.
    assert agent_post(CALL).status_code == 401
    assert not AgentCall.objects.exists()


def test_an_agent_has_only_a_few_calls_waiting(relay_on: str) -> None:
    with relaying("run-1", BROKER_TOKEN):
        for _ in range(relay.MAX_UNANSWERED_CALLS):
            submit_call(BROKER_TOKEN, CALL)

        assert agent_post(CALL).status_code == 429


def test_each_call_is_collected_once(relay_on: str) -> None:
    with relaying("run-1", BROKER_TOKEN):
        submit_call(BROKER_TOKEN, CALL)

        first = collect_calls("run-1", wait=0)
        again = collect_calls("run-1", wait=0)

    assert [call.body for call in first] == [CALL]
    assert again == []


def test_collecting_waits_for_a_call(relay_on: str) -> None:
    with relaying("run-1", BROKER_TOKEN):

        def agent_calls(seconds: float) -> None:
            submit_call(BROKER_TOKEN, CALL)

        calls = collect_calls("run-1", wait=5, sleep=agent_calls)

    assert [call.body for call in calls] == [CALL]


def test_an_unanswered_call_times_out_and_is_removed(relay_on: str) -> None:
    clock = [0.0]

    def later(seconds: float) -> None:
        clock[0] += 400

    with relaying("run-1", BROKER_TOKEN):
        call_id = submit_call(BROKER_TOKEN, CALL)

        assert call_id is not None
        assert wait_for_answer(call_id, sleep=later, clock=lambda: clock[0]) is None
        assert not AgentCall.objects.exists()


def test_an_answer_counts_only_for_a_collected_call_of_that_session(
    relay_on: str,
) -> None:
    with relaying("run-1", BROKER_TOKEN):
        call_id = submit_call(BROKER_TOKEN, CALL)
        assert call_id is not None
        reply = RelayedAnswer(200, b"{}")

        # Not collected yet.
        assert answer_call("run-1", call_id, reply) is False
        collect_calls("run-1", wait=0)
        assert answer_call("run-2", call_id, reply) is False
        assert answer_call("run-1", call_id, reply) is True
        # Answered once.
        assert answer_call("run-1", call_id, reply) is False


def test_an_answer_larger_than_the_runner_s_upload_limit_is_kept(
    relay_on: str,
) -> None:
    large = json.dumps({"result": "x" * 200_000}).encode()
    with relaying("run-1", BROKER_TOKEN):
        call_id = submit_call(BROKER_TOKEN, CALL)
        collect_calls("run-1", wait=0)

        stored = Client().post(
            f"/v1/sessions/run-1/agent/calls/{call_id}?status=200",
            data=large,
            content_type="application/octet-stream",
            **api(relay_on),
        )

        assert stored.status_code == 204
        assert call_id is not None
        answer = wait_for_answer(call_id, timeout=0)
        assert answer == RelayedAnswer(200, large)


def test_an_answer_for_a_call_that_is_gone_is_dropped(relay_on: str) -> None:
    stored = Client().post(
        "/v1/sessions/run-1/agent/calls/6f1c1c2e-8f43-4d5c-9a8e-3c0b7f0d2a11"
        "?status=200",
        data=b"{}",
        content_type="application/octet-stream",
        **api(relay_on),
    )

    assert stored.status_code == 204


def test_a_runner_that_does_not_relay_says_so(settings: Any) -> None:
    token = settings.RUNNER_SERVICE_TOKEN

    answer = Client().get("/v1/sessions/run-1/agent/calls", **api(token))

    assert answer.status_code == 404
    assert answer.json() == {"error": RELAY_OFF}


def test_the_relay_and_its_calls_end_with_the_agent(relay_on: str) -> None:
    with relaying("run-1", BROKER_TOKEN):
        submit_call(BROKER_TOKEN, CALL)
        assert AgentRelay.objects.exists()

    assert not AgentRelay.objects.exists()
    assert not AgentCall.objects.exists()


@pytest.mark.parametrize("backend", ["namespace", "e2b"])
def test_on_a_vm_per_session_the_relay_is_on_but_no_port_serves_it(
    settings: Any, backend: str
) -> None:
    settings.AGENT_RELAY_PORT = 0
    settings.RUNNER_SANDBOX_BACKEND = backend

    with relaying("run-1", BROKER_TOKEN):
        assert AgentRelay.objects.exists()
        assert agent_post(CALL).status_code == 404


def test_without_the_relay_an_agent_registers_nothing(settings: Any) -> None:
    settings.AGENT_RELAY_PORT = 0

    with relaying("run-1", BROKER_TOKEN):
        assert not AgentRelay.objects.exists()


# Model calls, from an agent that runs on an API key.


def test_a_model_call_and_its_answer_pass_through_whole(
    relay_on: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Larger than any tool call may be.
    prompt = b"x" * (2 * 1024 * 1024)
    reply = b"event: message_stop\ndata: {}\n\n"
    real_wait = relay.wait_for_answer

    def worker_answers(call_id: UUID, wait: float) -> RelayedAnswer | None:
        assert wait > MODEL_REPLY_SECONDS
        collected = Client().get(
            "/v1/sessions/run-1/agent/calls?held=", **api(relay_on)
        )
        [call] = collected.json()["calls"]
        assert base64.b64decode(call["body"]) == prompt
        assert call["model_path"] == MESSAGES
        # Neither the token nor a header the gateway has no use for.
        assert call["headers"] == {"anthropic-beta": "one,two"}
        headers = {"Content-Type": "text/event-stream", "Set-Cookie": "a=b"}
        stored = Client().post(
            f"/v1/sessions/run-1/agent/calls/{call['id']}"
            f"?status=200&headers={quote(json.dumps(headers))}",
            data=reply,
            content_type="application/octet-stream",
            **api(relay_on),
        )
        assert stored.status_code == 204
        return real_wait(call_id, timeout=1)

    monkeypatch.setattr(relay, "wait_for_answer", worker_answers)

    with relaying("run-1", BROKER_TOKEN, MODEL_TOKEN):
        assert MODEL_TOKEN not in str(AgentRelay.objects.values())
        response = agent_post(
            prompt,
            token=MODEL_TOKEN,
            path=f"gateway/{MESSAGES}?beta=true",
            HTTP_ANTHROPIC_BETA="one,two",
            HTTP_X_OTHER="dropped",
        )

    assert (response.status_code, response.content) == (200, reply)
    assert response["Content-Type"] == "text/event-stream"
    assert "Set-Cookie" not in response
    assert not AgentCall.objects.exists()


def test_each_token_is_good_only_for_its_own_calls(relay_on: str) -> None:
    model = f"gateway/{MESSAGES}"
    with relaying("run-1", BROKER_TOKEN, MODEL_TOKEN):
        assert agent_post(CALL, token=MODEL_TOKEN).status_code == 401
        refused = agent_post(CALL, token=BROKER_TOKEN, path=model)
        assert refused.status_code == 401
        # Claude Code tries again for minutes unless told not to.
        assert refused["x-should-retry"] == "false"
    # A run on a login has no model token, so it relays no model calls.
    with relaying("run-1", BROKER_TOKEN):
        assert agent_post(CALL, token=MODEL_TOKEN, path=model).status_code == 401
        assert agent_post(CALL, token="", path=model).status_code == 401
    assert not AgentCall.objects.exists()


@pytest.mark.parametrize(
    "path",
    [
        "gateway/anthropic/v1/files",
        "gateway/anthropic/v1/messages/",
        "gateway/anthropic/v1/../../agent/mcp",
        "gateway/openai/v1/models",
        "gateway/",
    ],
)
def test_only_the_model_apis_are_relayed(relay_on: str, path: str) -> None:
    with relaying("run-1", BROKER_TOKEN, MODEL_TOKEN):
        assert agent_post(CALL, token=MODEL_TOKEN, path=path).status_code == 404
    assert not AgentCall.objects.exists()


def test_an_oversized_model_call_is_refused(
    relay_on: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(relay, "MAX_MODEL_CALL_BYTES", 10)
    with relaying("run-1", BROKER_TOKEN, MODEL_TOKEN):
        response = agent_post(b"x" * 11, token=MODEL_TOKEN, path=f"gateway/{MESSAGES}")
    assert response.status_code == 413


def test_waiting_model_calls_leave_room_for_tool_calls(relay_on: str) -> None:
    with relaying("run-1", BROKER_TOKEN, MODEL_TOKEN):
        for _ in range(relay.MAX_UNANSWERED_CALLS):
            submit_call(MODEL_TOKEN, CALL, MESSAGES)
        with pytest.raises(relay.RelayFull):
            submit_call(MODEL_TOKEN, CALL, MESSAGES)

        assert submit_call(BROKER_TOKEN, CALL) is not None


def test_a_model_call_lost_on_its_way_is_handed_out_again(relay_on: str) -> None:
    with relaying("run-1", BROKER_TOKEN, MODEL_TOKEN):
        model_call = submit_call(MODEL_TOKEN, CALL, MESSAGES)
        submit_call(BROKER_TOKEN, CALL)
        assert model_call is not None
        assert len(collect_calls("run-1", wait=0, held=[])) == 2

        # The worker has it.
        assert collect_calls("run-1", wait=0, held=[model_call]) == []
        # The worker never got it. The tool call may have run, so it stays.
        [again] = collect_calls("run-1", wait=0, held=[])
        assert again.id == str(model_call)

        answer_call("run-1", model_call, RelayedAnswer(200, b"{}"))
        assert collect_calls("run-1", wait=0, held=[]) == []


def test_large_calls_are_collected_a_few_at_a_time(
    relay_on: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(relay, "MAX_MODEL_CALL_BYTES", 10)
    with relaying("run-1", BROKER_TOKEN, MODEL_TOKEN):
        for size in (6, 4, 11, 1):
            submit_call(MODEL_TOKEN, b"x" * size, MESSAGES)

        sizes = [
            [len(call.body) for call in collect_calls("run-1", wait=0)]
            for _ in range(4)
        ]

    # One over the limit still goes, alone.
    assert sizes == [[6, 4], [11], [1], []]


@pytest.mark.parametrize("headers", ["[]", "nope", '{"content-type": 1}'])
def test_answer_headers_must_be_names_and_text(relay_on: str, headers: str) -> None:
    stored = Client().post(
        "/v1/sessions/run-1/agent/calls/6f1c1c2e-8f43-4d5c-9a8e-3c0b7f0d2a11"
        f"?status=200&headers={quote(headers)}",
        data=b"{}",
        content_type="application/octet-stream",
        **api(relay_on),
    )
    assert stored.status_code == 422


def test_the_time_for_a_reply_runs_from_when_the_agent_asked(relay_on: str) -> None:
    with relaying("run-1", BROKER_TOKEN, MODEL_TOKEN):
        call_id = submit_call(MODEL_TOKEN, CALL, MESSAGES)
        AgentCall.objects.update(created_at=timezone.now() - timedelta(minutes=10))

        [call] = collect_calls("run-1", wait=0, held=[])

    assert call.id == str(call_id)
    left = MODEL_REPLY_SECONDS - 600
    assert left - 5 < call.reply_seconds <= left


def test_a_model_call_nobody_answered_is_not_repeated(
    relay_on: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(relay, "MODEL_ANSWER_WAIT_SECONDS", 0)
    with relaying("run-1", BROKER_TOKEN, MODEL_TOKEN):
        response = agent_post(CALL, token=MODEL_TOKEN, path=f"gateway/{MESSAGES}")

    assert (response.status_code, response["x-should-retry"]) == (504, "false")


def test_a_call_that_arrives_as_the_agent_ends_is_refused(
    relay_on: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    with relaying("run-1", BROKER_TOKEN):
        found = AgentRelay.objects.get()
    monkeypatch.setattr(relay.dao, "relay_for_token", lambda token_hash: found)

    assert submit_call(BROKER_TOKEN, CALL) is None


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(
    connection.vendor != "postgresql", reason="SQLite in memory has one connection."
)
def test_calls_that_arrive_together_stay_within_the_limit(relay_on: str) -> None:
    def submit(number: int) -> bool:
        try:
            return submit_call(MODEL_TOKEN, CALL, MESSAGES) is not None
        except relay.RelayFull:
            return False
        finally:
            connections.close_all()

    with (
        relaying("run-1", BROKER_TOKEN, MODEL_TOKEN),
        ThreadPoolExecutor(32) as pool,
    ):
        accepted = list(pool.map(submit, range(64)))

    assert sum(accepted) == relay.MAX_UNANSWERED_CALLS


def test_only_a_model_answer_may_be_larger_than_a_tool_s(
    relay_on: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(relay, "MAX_ANSWER_BYTES", 10)
    large = RelayedAnswer(200, b"x" * 11)
    with relaying("run-1", BROKER_TOKEN, MODEL_TOKEN):
        tool, model = (
            submit_call(BROKER_TOKEN, CALL),
            submit_call(MODEL_TOKEN, CALL, MESSAGES),
        )
        assert tool and model
        collect_calls("run-1", wait=0)

        with pytest.raises(ValueError, match="too large"):
            answer_call("run-1", tool, large)
        assert answer_call("run-1", model, large) is True
        # The worker may send it again after the agent took it. It is dropped,
        # so that the worker stops.
        dao.delete_call(model)
        assert answer_call("run-1", model, large) is False


@pytest.mark.django_db(transaction=True)
@pytest.mark.skipif(
    connection.vendor != "postgresql", reason="SQLite in memory has one connection."
)
def test_an_agent_can_end_while_it_sends_calls(relay_on: str) -> None:
    ended = threading.Event()

    def send() -> None:
        try:
            while not ended.is_set():
                with suppress(relay.RelayFull):
                    submit_call(BROKER_TOKEN, CALL)
        finally:
            connections.close_all()

    with ThreadPoolExecutor(8) as pool:
        senders = [pool.submit(send) for _ in range(8)]
        try:
            for _ in range(40):
                with relaying("run-1", BROKER_TOKEN):
                    time.sleep(0.005)
        finally:
            ended.set()

    for sender in senders:
        sender.result()
    assert not AgentRelay.objects.exists()
    assert not AgentCall.objects.exists()


def test_a_path_without_the_gateway_s_prefix_is_no_model_call(relay_on: str) -> None:
    """A VM's inbox passes any path on. It takes only the full ones for model
    calls, so the relay must too."""
    with relaying("run-1", BROKER_TOKEN, MODEL_TOKEN):
        for path in (MESSAGES, f"/gateway/{MESSAGES}", f"gateway/gateway/{MESSAGES}"):
            answer = relay.accept_call(path, MODEL_TOKEN, CALL, {})
            assert answer == RelayedAnswer(404, b"")
    assert not AgentCall.objects.exists()
