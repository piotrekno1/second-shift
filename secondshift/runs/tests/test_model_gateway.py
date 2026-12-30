import json
from typing import Any

import httpx2
import pytest
from pydantic_ai import Agent
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.models.openai import OpenAIChatModel, OpenAIResponsesModel

from secondshift.connections.models import Connection
from secondshift.connections.tests.factories import connect_model
from secondshift.gateway.tokens import authenticate
from secondshift.jobs.planner import build_execution_plan
from secondshift.jobs.tests.factories import make_job
from secondshift.repositories.tests.factories import make_repository
from secondshift.runner_protocol.agents import Effort
from secondshift.runs.execution.model_gateway import (
    ModelGatewayAccess,
    ModelGatewayConfigurationError,
    issue_model_gateway_access,
    pydantic_model,
)
from secondshift.runs.models import Run
from secondshift.runs.tests.factories import make_run
from secondshift.workspaces.tests.factories import make_workspace

PROVIDER_KEY = "sk-ant-provider-secret"


@pytest.fixture
def model_run(db, settings) -> Run:
    settings.MODEL_GATEWAY_URL = "http://gateway:8001/"
    workspace = make_workspace()
    repository = make_repository(workspace)
    job = make_job(repository, cron="0 9 * * 1", config_hash="abc")
    connect_model(
        workspace,
        auth_strategy=Connection.AuthStrategy.API_KEY,
        access_token=PROVIDER_KEY,
    )
    return make_run(
        job,
        status=Run.Status.RUNNING,
        commit_sha="abc",
        scheduled_for="2026-10-01T00:00:00Z",
        execution_plan=build_execution_plan(job).stored(),
    )


def test_plan_freezes_model_while_the_sandbox_remains_offline(model_run: Run) -> None:
    plan = model_run.execution_plan

    assert plan["model"]["family"] == "anthropic"
    assert plan["model"]["default_model"] == "claude-opus-5-5"
    assert plan["runner"]["network_policy"] == "none"
    assert PROVIDER_KEY not in str(plan)


def test_orchestrator_gets_run_scoped_gateway_access(model_run: Run) -> None:
    first = issue_model_gateway_access(model_run)
    access = issue_model_gateway_access(model_run)

    assert access.family == "anthropic"
    assert access.provider == Connection.Provider.ANTHROPIC
    assert access.model == "claude-opus-5-5"
    assert access.base_url == "http://gateway:8001/gateway/anthropic"
    assert access.token.startswith("ssrt_") and access.token != PROVIDER_KEY
    assert authenticate(access.token) is not None
    assert authenticate(first.token) is None


@pytest.mark.parametrize(
    ("provider", "expected_type"),
    [
        (Connection.Provider.ANTHROPIC, AnthropicModel),
        (Connection.Provider.OPENAI, OpenAIResponsesModel),
        (Connection.Provider.OPENAI_COMPATIBLE, OpenAIChatModel),
        (Connection.Provider.OPENROUTER, OpenAIChatModel),
    ],
)
def test_pydantic_model_uses_only_gateway_access(
    provider: str, expected_type: type
) -> None:
    access = ModelGatewayAccess(
        family="anthropic" if provider == Connection.Provider.ANTHROPIC else "openai",
        provider=provider,
        model="model-1",
        base_url="http://gateway.internal/v1",
        token="ssrt_test-token",
    )

    model = pydantic_model(access)

    assert isinstance(model, expected_type)
    assert "gateway.internal" in (model.base_url or "")
    assert "ssrt_test-token" not in repr(model)


@pytest.mark.parametrize(
    ("provider", "sent"),
    [
        (Connection.Provider.ANTHROPIC, {"output_config": {"effort": "xhigh"}}),
        (Connection.Provider.OPENAI, {"reasoning": {"effort": "xhigh"}}),
        (Connection.Provider.OPENAI_COMPATIBLE, {"reasoning_effort": "xhigh"}),
        (Connection.Provider.OPENROUTER, {"reasoning_effort": "xhigh"}),
    ],
)
def test_the_effort_is_sent_even_for_a_model_the_library_does_not_know(
    provider: str, sent: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    bodies: list[dict[str, Any]] = []

    async def refuse(
        self: httpx2.AsyncClient, request: httpx2.Request, **options: Any
    ) -> httpx2.Response:
        bodies.append(json.loads(request.content))
        return httpx2.Response(400, json={"error": {}}, request=request)

    # The HTTP client Pydantic AI and the provider SDKs use.
    monkeypatch.setattr(httpx2.AsyncClient, "send", refuse)
    access = ModelGatewayAccess(
        family="anthropic" if provider == Connection.Provider.ANTHROPIC else "openai",
        provider=provider,
        model="model-1",
        base_url="http://gateway.internal/v1",
        token="ssrt_test-token",
        effort=Effort.XHIGH,
    )

    with pytest.raises(ModelHTTPError):
        Agent(pydantic_model(access)).run_sync("Hello")

    assert sent.items() <= bodies[0].items()


def test_gateway_access_fails_closed_without_url(model_run: Run, settings) -> None:
    settings.MODEL_GATEWAY_URL = ""

    with pytest.raises(ModelGatewayConfigurationError, match="must be set"):
        issue_model_gateway_access(model_run)


def test_gateway_access_refuses_a_disconnected_provider(model_run: Run) -> None:
    Connection.objects.update(status=Connection.Status.REVOKED)

    with pytest.raises(ModelGatewayConfigurationError, match="no longer connected"):
        issue_model_gateway_access(model_run)
