import json
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from asgiref.sync import async_to_sync
from django.db import DatabaseError
from django.db.models import F, QuerySet
from django.test import Client
from django.urls import Resolver404, resolve
from django.utils import timezone

from secondshift.connections.execution import choose_execution
from secondshift.connections.models import Connection
from secondshift.gateway.metering import (
    MAX_SSE_LINE_BYTES,
    StreamMeter,
    Usage,
    record_usage,
)
from secondshift.gateway.models import ModelUsage, RunToken
from secondshift.gateway.pricing import request_cost
from secondshift.gateway.proxy import (
    SPEND_CAP_MESSAGE,
    TOKEN_BUDGET_MESSAGE,
    upstream_client,
)
from secondshift.gateway.tokens import GatewayUnavailable, authenticate
from secondshift.gateway.views import model_gateway
from secondshift.jobs.tests.factories import make_job
from secondshift.jobs.tests.plans import MODEL, stored_plan
from secondshift.outbound.tests.test_client import refuse_private_answers
from secondshift.repositories.tests.factories import make_repository
from secondshift.runs.constants import RunStart
from secondshift.runs.dao import create_task
from secondshift.runs.execution.model_gateway import (
    issue_model_gateway_access,
    issue_run_token,
)
from secondshift.runs.models import Run
from secondshift.runs.orchestration.reconciliation import (
    WorkflowStatus,
    mark_run_terminal,
)
from secondshift.workspaces.dao import create_workspace, workspace_owner
from secondshift.workspaces.models import Workspace
from secondshift.workspaces.tests.factories import make_user

PROVIDER_KEY = "sk-ant-provider-secret"
pytestmark = pytest.mark.urls("secondshift.gateway.urls")


def fake_upstream(
    status_code: int = 200,
    body: bytes = b"{}",
    content_type: str = "application/json",
    chunks: list[bytes] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    async def stream() -> AsyncIterator[bytes]:
        for chunk in chunks or []:
            yield chunk

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            status_code,
            headers={"content-type": content_type, "request-id": "req_123"},
            content=stream() if chunks is not None else body,
        )

    return handler


def make_run(
    workspace: Workspace,
    status: str = Run.Status.RUNNING,
    allowed: list[str] | None = None,
    model: bool = True,
) -> Run:
    repository = make_repository(workspace, f"local/{workspace.slug}", config_sha="abc")
    job = make_job(repository, "health", cron="0 9 * * 1")
    return Run.objects.create(
        task=create_task(repository=job.repository),
        started_by=RunStart.SCHEDULE,
        execution_plan=stored_plan(
            model={**MODEL, "allowed_models": allowed or []} if model else None
        ),
        job=job,
        status=status,
        commit_sha="abc",
        scheduled_for=datetime(2026, 10, 1, tzinfo=UTC),
    )


def provider(
    workspace: Workspace,
    kind: str = Connection.Provider.ANTHROPIC,
    allowed: list[str] | None = None,
) -> Connection:
    connection = Connection.objects.create(
        workspace=workspace,
        provider=kind,
        kind=Connection.Kind.MODEL,
        display_name="Provider",
        auth_strategy=Connection.AuthStrategy.API_KEY,
        access_token=PROVIDER_KEY,
        allowed_models=allowed or [],
    )
    choose_execution(connection.workspace, model=connection)
    return connection


def capture_post(
    monkeypatch: pytest.MonkeyPatch,
    handler: Callable[[httpx.Request], httpx.Response],
) -> list[httpx.Request]:
    calls: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    monkeypatch.setattr(
        "secondshift.gateway.proxy.upstream_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(record)),
    )
    return calls


def drain(response: Any) -> bytes:
    async def collect() -> bytes:
        return b"".join([chunk async for chunk in response.streaming_content])

    return async_to_sync(collect)()


def post(client: Client, path: str, body: dict[str, Any], **headers: str) -> Any:
    return client.post(
        path,
        data=json.dumps(body),
        content_type="application/json",
        headers=headers,
    )


@pytest.mark.django_db
def test_tokens_are_hashed_and_die_with_the_run(workspace: Workspace) -> None:
    run = make_run(workspace)
    token = issue_run_token(run, provider(workspace))

    stored = RunToken.objects.get(run=run)
    assert token not in stored.token_hash
    assert authenticate(token) is not None

    mark_run_terminal(
        run.pk, Run.Status.FAILED, "stopped", workflow_status=WorkflowStatus.ERROR
    )
    assert authenticate(token) is None


@pytest.mark.django_db
def test_expired_and_foreign_tokens_are_rejected(workspace: Workspace) -> None:
    run = make_run(workspace)
    token = issue_run_token(run, provider(workspace))
    RunToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
    assert authenticate(token) is None

    other_user = make_user("other")
    other = create_workspace(name="Other", slug="other", owner=other_user)
    with pytest.raises(GatewayUnavailable):
        issue_run_token(run, provider(other))


@pytest.mark.django_db
def test_gateway_injects_provider_key_and_meters_usage(
    client: Client, monkeypatch: pytest.MonkeyPatch, workspace: Workspace
) -> None:
    run = make_run(workspace)
    token = issue_run_token(run, provider(workspace))
    body = {
        "id": "msg_1",
        "usage": {
            "input_tokens": 100,
            "output_tokens": 20,
            "cache_read_input_tokens": 300,
            "cache_creation_input_tokens": 5,
        },
    }
    calls = capture_post(monkeypatch, fake_upstream(body=json.dumps(body).encode()))

    response = post(
        client,
        "/gateway/anthropic/v1/messages",
        {"model": "claude-opus-5-5", "max_tokens": 16000, "messages": []},
        **{"x-api-key": token, "anthropic-beta": "some-beta"},
    )

    assert response.status_code == 200
    assert response["request-id"] == "req_123"
    sent = calls[0]
    assert str(sent.url) == "https://api.anthropic.com/v1/messages"
    assert sent.headers["x-api-key"] == PROVIDER_KEY
    assert sent.headers["anthropic-version"] == "2023-06-01"
    assert sent.headers["anthropic-beta"] == "some-beta"
    assert token not in json.dumps(dict(sent.headers))
    usage = ModelUsage.objects.get(run=run)
    assert (usage.input_tokens, usage.output_tokens) == (100, 20)
    assert (usage.cache_read_tokens, usage.cache_write_tokens) == (300, 5)
    # The 300 cache reads count as 30 toward the budget.
    assert RunToken.objects.get(run=run).used_tokens == 155
    assert usage.cost_usd is not None and usage.cost_usd > 0


@pytest.mark.django_db
def test_gateway_enforces_auth_paths_models_and_budget(
    client: Client, monkeypatch: pytest.MonkeyPatch, workspace: Workspace
) -> None:
    run = make_run(workspace, allowed=["claude-sonnet-5-5"])
    connection = provider(workspace, allowed=["claude-sonnet-5-5"])
    token = issue_run_token(run, connection)
    # The run keeps the list it started with.
    connection.allowed_models = ["claude-sonnet-5-5", "claude-opus-5-5"]
    connection.save(update_fields=["allowed_models"])
    calls = capture_post(monkeypatch, fake_upstream())
    message = {"model": "claude-sonnet-5-5", "max_tokens": 10, "messages": []}

    unauthenticated = post(client, "/gateway/anthropic/v1/messages", message)
    wrong_family = post(
        client,
        "/gateway/openai/v1/chat/completions",
        message,
        authorization=f"Bearer {token}",
    )
    other_path = post(
        client, "/gateway/anthropic/v1/files", message, **{"x-api-key": token}
    )
    other_api = post(
        client, "/gateway/gemini/v1/messages", message, **{"x-api-key": token}
    )
    other_model = post(
        client,
        "/gateway/anthropic/v1/messages",
        {**message, "model": "claude-opus-5-5"},
        **{"x-api-key": token},
    )
    RunToken.objects.update(used_tokens=F("budget_tokens"))
    over_budget = post(
        client, "/gateway/anthropic/v1/messages", message, **{"x-api-key": token}
    )

    assert unauthenticated.status_code == 401
    assert unauthenticated.json()["error"]["type"] == "authentication_error"
    # Claude Code retries a 401 for minutes unless told not to.
    assert unauthenticated["x-should-retry"] == "false"
    assert wrong_family.status_code == 404
    assert other_path.status_code == 404
    assert other_api.status_code == 404
    assert other_model.status_code == 403
    assert over_budget.status_code == 429
    # The provider SDK must not retry a run that has used its budget.
    assert over_budget["x-should-retry"] == "false"
    assert calls == []


@pytest.mark.django_db
def test_gateway_stops_a_run_at_its_spend_cap(
    client: Client, monkeypatch: pytest.MonkeyPatch, workspace: Workspace
) -> None:
    run = make_run(workspace)
    token = issue_run_token(run, provider(workspace))
    # 20 cents a request at Opus prices, over a 10 cent cap.
    RunToken.objects.update(budget_cents=10)
    body = {"usage": {"input_tokens": 20_000, "output_tokens": 4_000}}
    calls = capture_post(monkeypatch, fake_upstream(body=json.dumps(body).encode()))
    message = {"model": "claude-opus-5-5", "max_tokens": 10, "messages": []}

    first = post(
        client, "/gateway/anthropic/v1/messages", message, **{"x-api-key": token}
    )
    second = post(
        client, "/gateway/anthropic/v1/messages", message, **{"x-api-key": token}
    )

    assert first.status_code == 200
    stored = authenticate(token)
    assert stored is not None
    assert stored.spent_usd == ModelUsage.objects.get(run=run).cost_usd
    assert stored.spend_cap_reached
    assert second.status_code == 429
    assert second.json()["error"]["message"] == "This run has reached its spend cap."
    assert second["x-should-retry"] == "false"
    assert len(calls) == 1


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("limits", "message"),
    [
        ({"max_spend_cents": 30}, SPEND_CAP_MESSAGE),
        ({"token_budget": 30_000}, TOKEN_BUDGET_MESSAGE),
    ],
)
def test_budgets_count_every_token_a_run_has_had(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    settings: Any,
    workspace: Workspace,
    limits: dict[str, int],
    message: str,
) -> None:
    settings.MODEL_GATEWAY_URL = "http://gateway:8001"
    connection = provider(workspace)
    run = make_run(workspace)
    run.execution_plan = stored_plan(
        model={**MODEL, "connection_id": connection.pk}, agent={"limits": limits}
    )
    run.save(update_fields=["execution_plan"])
    # 24,000 tokens and 20 cents a request at Opus prices.
    body = {"usage": {"input_tokens": 20_000, "output_tokens": 4_000}}
    calls = capture_post(monkeypatch, fake_upstream(body=json.dumps(body).encode()))
    message_body = {"model": "claude-opus-5-5", "max_tokens": 10, "messages": []}

    # The agent gets a new token for each model request, as a run does.
    answers = [
        post(
            client,
            "/gateway/anthropic/v1/messages",
            message_body,
            **{"x-api-key": issue_model_gateway_access(run).token},
        )
        for _ in range(3)
    ]

    assert [answer.status_code for answer in answers] == [200, 200, 429]
    assert answers[2].json()["error"]["message"] == message
    assert len(calls) == 2
    assert RunToken.objects.filter(run=run).count() == 3


@pytest.mark.django_db
def test_an_unpriced_model_is_bounded_by_tokens_alone(workspace: Workspace) -> None:
    local = Connection.objects.create(
        workspace=workspace,
        provider=Connection.Provider.OPENAI_COMPATIBLE,
        kind=Connection.Kind.MODEL,
        display_name="Local",
        endpoint_url="http://localhost:11434/v1",
    )
    token = RunToken.objects.create(
        run=make_run(workspace),
        connection=local,
        token_hash="local",
        expires_at=timezone.now(),
        budget_tokens=1_000_000,
        budget_cents=10,
    )

    async_to_sync(record_usage)(
        token, "openai", "llama-local", 200, Usage(input_tokens=500_000)
    )

    token.refresh_from_db()
    assert token.used_tokens == 500_000
    assert token.spent_usd == 0


@pytest.mark.django_db
def test_gateway_refuses_a_run_planned_without_a_model(
    client: Client, monkeypatch: pytest.MonkeyPatch, workspace: Workspace
) -> None:
    token = issue_run_token(make_run(workspace, model=False), provider(workspace))
    calls = capture_post(monkeypatch, fake_upstream())

    response = post(
        client,
        "/gateway/anthropic/v1/messages",
        {"model": "claude-opus-5-5", "max_tokens": 10, "messages": []},
        **{"x-api-key": token},
    )

    assert response.status_code == 403
    assert calls == []


@pytest.mark.django_db
def test_gateway_refuses_bodies_it_cannot_check(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    settings: Any,
    workspace: Workspace,
) -> None:
    settings.GATEWAY_MAX_BODY_BYTES = 200
    token = issue_run_token(make_run(workspace), provider(workspace))
    calls = capture_post(monkeypatch, fake_upstream())
    path = "/gateway/anthropic/v1/messages"
    headers = {"HTTP_X_API_KEY": token}

    def send(body: bytes) -> Any:
        return client.post(path, data=body, content_type="application/json", **headers)

    too_large = send(json.dumps({"model": "m", "pad": "x" * 300}).encode())
    not_json = send(b"{not json")
    no_model = send(json.dumps({"messages": []}).encode())

    assert (too_large.status_code, too_large.json()["error"]["type"]) == (
        413,
        "request_too_large",
    )
    assert (not_json.status_code, not_json.json()["error"]["message"]) == (
        400,
        "The body must be JSON.",
    )
    assert (no_model.status_code, no_model.json()["error"]["message"]) == (
        400,
        "The request must name a model.",
    )
    assert calls == []


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("failure", "status", "message"),
    [
        (httpx.ConnectTimeout("slow"), 504, "The provider timed out."),
        (httpx.ConnectError("down"), 502, "The provider could not be reached."),
    ],
)
def test_provider_failures_become_gateway_errors(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    workspace: Workspace,
    failure: Exception,
    status: int,
    message: str,
) -> None:
    token = issue_run_token(make_run(workspace), provider(workspace))

    def fail(request: httpx.Request) -> httpx.Response:
        raise failure

    capture_post(monkeypatch, fail)
    response = post(
        client,
        "/gateway/anthropic/v1/messages",
        {"model": "claude-sonnet-5-5", "messages": []},
        **{"x-api-key": token},
    )

    assert (response.status_code, response.json()["error"]["message"]) == (
        status,
        message,
    )


@pytest.mark.django_db
def test_anthropic_stream_passes_through_and_is_metered(
    client: Client, monkeypatch: pytest.MonkeyPatch, workspace: Workspace
) -> None:
    run = make_run(workspace)
    token = issue_run_token(run, provider(workspace))
    stream = (
        b'event: message_start\ndata: {"type":"message_start","message":'
        b'{"usage":{"input_tokens":40,"output_tokens":1,"cache_read_input_tokens":7}}}\n\n'
        b'event: content_block_delta\ndata: {"type":"content_block_delta",'
        b'"delta":{"type":"text_delta","text":"hi"}}\n\n'
        b'event: message_delta\ndata: {"type":"message_delta",'
        b'"delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":12}}\n\n'
    )
    # Split mid-line to prove the meter buffers partial events.
    chunks = [stream[:50], stream[50:131], stream[131:]]
    capture_post(
        monkeypatch,
        fake_upstream(content_type="text/event-stream", chunks=chunks),
    )

    response = post(
        client,
        "/gateway/anthropic/v1/messages",
        {
            "model": "claude-opus-5-5",
            "max_tokens": 64000,
            "stream": True,
            "messages": [],
        },
        **{"x-api-key": token},
    )
    received = drain(response)

    assert received == stream
    usage = ModelUsage.objects.get(run=run)
    assert (usage.input_tokens, usage.output_tokens, usage.cache_read_tokens) == (
        40,
        12,
        7,
    )


@pytest.mark.django_db
def test_openai_stream_requests_usage_and_splits_cached_tokens(
    client: Client, monkeypatch: pytest.MonkeyPatch, workspace: Workspace
) -> None:
    run = make_run(workspace)
    connection = provider(workspace, kind=Connection.Provider.OPENAI)
    token = issue_run_token(run, connection)
    stream = (
        b'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'
        b'data: {"choices":[],"usage":{"prompt_tokens":50,"completion_tokens":9,'
        b'"prompt_tokens_details":{"cached_tokens":30}}}\n\n'
        b"data: [DONE]\n\n"
    )
    calls = capture_post(
        monkeypatch, fake_upstream(content_type="text/event-stream", chunks=[stream])
    )

    response = post(
        client,
        "/gateway/openai/v1/chat/completions",
        {"model": "gpt-test", "stream": True, "messages": []},
        authorization=f"Bearer {token}",
    )
    drain(response)

    sent = calls[0]
    assert str(sent.url) == "https://api.openai.com/v1/chat/completions"
    assert sent.headers["Authorization"] == f"Bearer {PROVIDER_KEY}"
    assert json.loads(sent.content)["stream_options"] == {"include_usage": True}
    usage = ModelUsage.objects.get(run=run)
    assert (usage.input_tokens, usage.cache_read_tokens, usage.output_tokens) == (
        20,
        30,
        9,
    )


@pytest.mark.django_db
def test_openai_incomplete_responses_stream_is_metered(
    client: Client, monkeypatch: pytest.MonkeyPatch, workspace: Workspace
) -> None:
    run = make_run(workspace)
    token = issue_run_token(run, provider(workspace, kind=Connection.Provider.OPENAI))
    stream = (
        b'event: response.incomplete\ndata: {"type":"response.incomplete","response":'
        b'{"status":"incomplete","incomplete_details":{"reason":"max_output_tokens"},'
        b'"usage":{"input_tokens":50,"output_tokens":10,"total_tokens":60}}}\n\n'
    )
    capture_post(
        monkeypatch, fake_upstream(content_type="text/event-stream", chunks=[stream])
    )

    response = post(
        client,
        "/gateway/openai/v1/responses",
        {
            "model": "gpt-test",
            "stream": True,
            "input": "Hello",
            "max_output_tokens": 10,
        },
        authorization=f"Bearer {token}",
    )

    assert response.status_code == 200
    assert drain(response) == stream
    usage = ModelUsage.objects.get(run=run)
    assert (
        usage.input_tokens,
        usage.output_tokens,
        RunToken.objects.get(run=run).used_tokens,
    ) == (50, 10, 60)


def test_stream_meter_ignores_malformed_events() -> None:
    meter = StreamMeter("anthropic")
    meter.feed(b'data: not json\n\ndata: [1, 2]\n\ndata: {"type": "message_delta"}\n')
    assert meter.usage.total == 0


def test_stream_meter_reads_events_split_into_single_bytes() -> None:
    stream = (
        b'data: {"type":"message_start","message":{"usage":{"input_tokens":40}}}\n\n'
        b'data: {"type":"message_delta","usage":{"output_tokens":12}}\n\n'
    )
    meter = StreamMeter("anthropic")
    for index in range(len(stream)):
        meter.feed(stream[index : index + 1])
    assert (meter.usage.input_tokens, meter.usage.output_tokens) == (40, 12)


def test_stream_meter_drops_an_oversized_line_and_keeps_reading() -> None:
    meter = StreamMeter("anthropic")
    meter.feed(b'data: {"text":"')
    meter.feed(b"x" * (MAX_SSE_LINE_BYTES + 1))
    meter.feed(b'"}\ndata: {"type":"message_delta","usage":{"output_tokens":3}}\n')
    assert meter.usage.output_tokens == 3


def test_gateway_is_served_only_by_the_gateway_process() -> None:
    assert resolve(
        "/gateway/anthropic/v1/messages", "secondshift.gateway.urls"
    ).func is (model_gateway)
    assert resolve(
        "/gateway/anthropic/v1/messages", "secondshift.config.urls"
    ).func is not (model_gateway)
    with pytest.raises(Resolver404):
        resolve("/api/runs", "secondshift.gateway.urls")


@pytest.mark.urls("secondshift.config.urls")
@pytest.mark.django_db
def test_cost_is_priced_per_provider_and_summed_per_run(
    client: Client, workspace: Workspace
) -> None:
    run = make_run(workspace)
    anthropic = provider(workspace)
    compatible = Connection.objects.create(
        workspace=workspace,
        provider=Connection.Provider.OPENAI_COMPATIBLE,
        kind=Connection.Kind.MODEL,
        display_name="Local",
        endpoint_url="http://localhost:11434/v1",
    )
    usage = Usage(input_tokens=1_000, output_tokens=100)

    assert request_cost(anthropic, "claude-opus-5-5", Usage()) == Decimal(0)
    priced = request_cost(anthropic, "claude-opus-5-5", usage)
    assert priced is not None and priced > 0
    assert request_cost(compatible, "llama-local", usage) is None

    for connection, model in ((anthropic, "claude-opus-5-5"), (compatible, "llama")):
        token = RunToken.objects.create(
            run=run,
            connection=connection,
            token_hash=model,
            expires_at=timezone.now(),
            budget_tokens=10_000,
        )
        async_to_sync(record_usage)(token, "anthropic", model, 200, usage)

    client.force_login(workspace_owner(workspace))
    listed = client.get("/api/runs").json()["items"][0]
    assert listed["model_tokens"] == 2_200
    assert listed["model_cost_usd"] == pytest.approx(float(priced))
    assert listed["model_cost_partial"] is True
    assert listed["model_requests"] == 2
    assert (listed["model_input_tokens"], listed["model_output_tokens"]) == (2_000, 200)


def test_upstream_client_refuses_a_private_answer_and_follows_no_redirects(
    settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.OUTBOUND_ALLOW_LOCAL = False
    connected = refuse_private_answers(monkeypatch)

    async def send() -> httpx.AsyncClient:
        client = upstream_client()
        with pytest.raises(httpx.ConnectError):
            await client.get("https://rebound.example/v1/messages")
        return client

    assert async_to_sync(send)().follow_redirects is False
    assert connected == []


@pytest.mark.urls("secondshift.config.urls")
@pytest.mark.django_db
def test_runs_count_budget_tokens_the_way_the_gateway_does(
    client: Client, workspace: Workspace
) -> None:
    run = make_run(workspace)
    issue_run_token(run, provider(workspace))
    run_token = RunToken.objects.select_related("connection").get(run=run)
    # Each request rounds its cache reads up to the next tenth.
    for usage in (
        Usage(input_tokens=10, output_tokens=2, cache_read_tokens=15),
        Usage(input_tokens=5, cache_read_tokens=5, cache_write_tokens=3),
    ):
        async_to_sync(record_usage)(
            run_token, "anthropic", "claude-opus-5-5", 200, usage
        )

    client.force_login(workspace_owner(workspace))
    listed = client.get("/api/runs").json()["items"][0]
    assert RunToken.objects.get(run=run).used_tokens == 12 + 2 + 8 + 1
    assert listed["model_budget_tokens"] == 23
    assert listed["model_cache_read_tokens"] == 20
    assert listed["model_tokens"] == 40


@pytest.mark.django_db
def test_the_database_connection_is_released_before_the_provider_answers(
    client: Client, monkeypatch: pytest.MonkeyPatch, workspace: Workspace
) -> None:
    # A stream can last minutes. Holding a pooled connection through each one
    # ran the pool dry under 40 parallel streams.
    run = make_run(workspace)
    token = issue_run_token(run, provider(workspace))
    order: list[str] = []

    async def release() -> None:
        order.append("released")

    def answer(request: httpx.Request) -> httpx.Response:
        order.append("provider called")
        return fake_upstream(
            content_type="text/event-stream", chunks=[b"data: {}\n\n"]
        )(request)

    monkeypatch.setattr("secondshift.gateway.proxy.arelease_connection", release)
    capture_post(monkeypatch, answer)

    drain(
        post(
            client,
            "/gateway/anthropic/v1/messages",
            {
                "model": "claude-opus-5-5",
                "max_tokens": 10,
                "stream": True,
                "messages": [],
            },
            **{"x-api-key": token},
        )
    )

    assert order == ["released", "provider called"]
    assert ModelUsage.objects.filter(run=run).exists()


@pytest.mark.django_db
def test_usage_and_budget_commit_together(
    monkeypatch: pytest.MonkeyPatch, workspace: Workspace
) -> None:
    run = make_run(workspace)
    issue_run_token(run, provider(workspace))
    run_token = RunToken.objects.select_related("connection").get(run=run)
    update = QuerySet.update

    def fail_on_budget(queryset: QuerySet[Any], **fields: Any) -> int:
        if queryset.model is RunToken:
            raise DatabaseError("budget write failed")
        return update(queryset, **fields)

    monkeypatch.setattr(QuerySet, "update", fail_on_budget)
    usage = Usage(input_tokens=10, output_tokens=2)

    with pytest.raises(DatabaseError):
        async_to_sync(record_usage)(
            run_token, "anthropic", "claude-opus-5-5", 200, usage
        )

    assert not ModelUsage.objects.filter(run=run).exists()
    assert RunToken.objects.get(run=run).used_tokens == 0


@pytest.mark.parametrize(
    ("kind", "path", "headers"),
    [
        (Connection.Provider.ANTHROPIC, "anthropic/v1/messages", "x-api-key"),
        (Connection.Provider.OPENAI, "openai/v1/responses", "authorization"),
    ],
)
def test_an_interrupted_stream_ends_with_an_error_event(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    workspace: Workspace,
    kind: str,
    path: str,
    headers: str,
) -> None:
    run = make_run(workspace)
    token = issue_run_token(run, provider(workspace, kind=kind))
    first = (
        b'event: message_start\ndata: {"type":"message_start","message":'
        b'{"usage":{"input_tokens":40,"output_tokens":1}}}\n\nevent: content'
    )
    closed: list[bool] = []

    class BrokenStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield first
            raise httpx.ReadError("connection reset")

        async def aclose(self) -> None:
            closed.append(True)

    capture_post(
        monkeypatch,
        lambda request: httpx.Response(
            200, headers={"content-type": "text/event-stream"}, stream=BrokenStream()
        ),
    )
    credential = token if headers == "x-api-key" else f"Bearer {token}"

    received = drain(
        post(
            client,
            f"/gateway/{path}",
            {"model": "model-test", "stream": True, "messages": []},
            **{headers: credential},
        )
    )

    assert received.startswith(first)
    tail = received[len(first) :]
    assert tail.startswith(b"\n\nevent: error\ndata: ")
    event = json.loads(tail.split(b"data: ", 1)[1])
    assert event["type"] == "error"
    assert event["error"]["message"] == "The provider stream was interrupted."
    assert closed == [True]
    assert ModelUsage.objects.filter(run=run).count() == 1
