import json
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from django.contrib.auth.models import AbstractUser
from django.test import Client

from secondshift.connections import model_providers
from secondshift.connections.models import Connection
from secondshift.connections.tests.factories import connect_model
from secondshift.connections.tests.fixtures import offer_agents
from secondshift.fleet.models import Runner
from secondshift.workspaces.dao import create_workspace
from secondshift.workspaces.models import Workspace
from secondshift.workspaces.tests.factories import make_user

KEY = "sk-provider-secret-key"


@pytest.fixture
def owner(db: object) -> tuple[AbstractUser, Workspace]:
    user = make_user()
    return user, create_workspace(name="Test", slug="test", owner=user)


def create(client: Client, **body: Any) -> Any:
    return client.post(
        "/api/connections/model",
        data=json.dumps({"api_key": KEY, **body}),
        content_type="application/json",
    )


@pytest.mark.django_db
def test_first_provider_becomes_default_and_key_is_never_returned(
    client: Client, owner: tuple[AbstractUser, Workspace]
) -> None:
    user, workspace = owner
    client.force_login(user)

    first = create(client, provider="anthropic", default_model="claude-opus-5-5")
    second = create(client, provider="openai")
    listed = client.get("/api/connections")

    assert first.status_code == 200
    assert first.json()["is_default"] is True
    assert first.json()["target"] == "api.anthropic.com"
    assert second.json()["is_default"] is False
    for response in (first, second, listed):
        assert KEY not in response.content.decode()

    switched = client.post(
        f"/api/connections/{second.json()['id']}/model",
        data=json.dumps({"is_default": True}),
        content_type="application/json",
    )
    assert switched.json()["is_default"] is True
    workspace.refresh_from_db()
    assert workspace.default_model_connection_id == second.json()["id"]
    unset = client.post(
        f"/api/connections/{second.json()['id']}/model",
        data=json.dumps({"is_default": False}),
        content_type="application/json",
    )
    assert unset.json()["is_default"] is False
    workspace.refresh_from_db()
    assert workspace.default_model_connection is None


@pytest.mark.django_db
def test_validation_rules(
    client: Client, settings: Any, owner: tuple[AbstractUser, Workspace]
) -> None:
    settings.OUTBOUND_ALLOW_LOCAL = False
    user, _ = owner
    client.force_login(user)

    no_key = create(client, provider="anthropic", api_key="")
    bad_default = create(
        client,
        provider="anthropic",
        allowed_models=["claude-sonnet-5-5"],
        default_model="claude-opus-5-5",
    )
    no_base = create(client, provider="openai_compatible")
    private_base = create(
        client, provider="openai_compatible", base_url="http://127.0.0.1:11434/v1"
    )

    assert no_key.status_code == 422
    assert bad_default.status_code == 422
    assert no_base.status_code == 422
    assert private_base.status_code == 422


@pytest.mark.django_db
def test_local_compatible_provider_in_development(
    client: Client, settings: Any, owner: tuple[AbstractUser, Workspace]
) -> None:
    settings.OUTBOUND_ALLOW_LOCAL = True
    user, _ = owner
    client.force_login(user)

    response = create(
        client,
        provider="openai_compatible",
        api_key="",
        base_url="http://localhost:11434/v1/",
    )

    assert response.status_code == 200
    saved = Connection.objects.get(pk=response.json()["id"])
    assert saved.endpoint_url == "http://localhost:11434/v1"
    assert saved.auth_strategy == Connection.AuthStrategy.NONE


@pytest.mark.django_db
def test_check_lists_models_and_flags_unavailable_allowed_ones(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    owner: tuple[AbstractUser, Workspace],
) -> None:
    user, _ = owner
    client.force_login(user)
    created = create(client, provider="anthropic", allowed_models=["claude-gone"])
    monkeypatch.setattr(
        model_providers,
        "list_anthropic_models",
        lambda connection: ["claude-opus-5-5", "claude-sonnet-5-5"],
    )

    response = client.post(f"/api/connections/{created.json()['id']}/test")

    assert response.json()["ok"] is False
    assert "claude-gone" in response.json()["message"]
    assert response.json()["models"] == ["claude-opus-5-5", "claude-sonnet-5-5"]
    listed = client.get("/api/connections").json()[0]
    assert listed["available_models"] == ["claude-opus-5-5", "claude-sonnet-5-5"]


@pytest.mark.django_db
def test_openai_check_reports_rejected_key(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    owner: tuple[AbstractUser, Workspace],
) -> None:
    user, _ = owner
    client.force_login(user)
    created = create(client, provider="openai")
    seen: list[dict[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append({"url": str(request.url)})
        return httpx.Response(401)

    monkeypatch.setattr(
        model_providers,
        "validate_outbound_url",
        lambda url, noun: url,
    )
    fake_client(monkeypatch, handle)

    response = client.post(f"/api/connections/{created.json()['id']}/test")

    assert seen[0]["url"] == "https://api.openai.com/v1/models"
    assert response.json() == {
        "ok": False,
        "status_code": None,
        "message": "The provider rejected the API key.",
        "models": [],
    }


@pytest.mark.django_db
def test_revoke_discards_key_and_keeps_the_choice(
    client: Client, owner: tuple[AbstractUser, Workspace]
) -> None:
    user, _ = owner
    client.force_login(user)
    created = create(client, provider="anthropic")

    revoked = client.post(f"/api/connections/{created.json()['id']}/revoke")
    rename_only = client.post(
        f"/api/connections/{created.json()['id']}/model",
        data=json.dumps({"display_name": "Renamed"}),
        content_type="application/json",
    )

    saved = Connection.objects.get(pk=created.json()["id"])
    # Runs stay pointed at it and report it as disconnected until it is fixed.
    assert revoked.json()["is_default"] is True
    assert saved.access_token == ""
    assert rename_only.status_code == 422


class FakeResponse:
    def __init__(self, status_code: int, body: Any) -> None:
        self.status_code = status_code
        self.body = body


def fake_client(
    monkeypatch: pytest.MonkeyPatch,
    handle: Callable[[httpx.Request], httpx.Response],
) -> None:
    monkeypatch.setattr(
        model_providers,
        "outbound_sync_client",
        lambda: httpx.Client(transport=httpx.MockTransport(handle)),
    )


def compatible_provider(
    client: Client, monkeypatch: pytest.MonkeyPatch, **body: Any
) -> int:
    # Creating validates the URL. Skip the DNS lookup in tests.
    monkeypatch.setattr(model_providers, "validate_outbound_url", lambda url, noun: url)
    return create(
        client,
        provider="openai_compatible",
        base_url="https://openrouter.ai/api/v1",
        **{"default_model": "anthropic/claude-haiku-5.5", **body},
    ).json()["id"]


def fake_provider(
    monkeypatch: pytest.MonkeyPatch, call: FakeResponse
) -> list[dict[str, Any]]:
    posts: list[dict[str, Any]] = []
    monkeypatch.setattr(model_providers, "validate_outbound_url", lambda url, noun: url)

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(
                200, json={"data": [{"id": "anthropic/claude-haiku-5.5"}]}
            )
        posts.append(
            {
                "url": str(request.url),
                "json": json.loads(request.content),
                "headers": request.headers,
            }
        )
        return httpx.Response(call.status_code, json=call.body)

    fake_client(monkeypatch, handle)
    return posts


@pytest.mark.django_db
def test_check_catches_a_key_that_lists_models_but_cannot_run_them(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    owner: tuple[AbstractUser, Workspace],
) -> None:
    # OpenRouter lets any key list models. Only a real call shows it is unusable.
    client.force_login(owner[0])
    connection_id = compatible_provider(client, monkeypatch)
    posts = fake_provider(
        monkeypatch,
        FakeResponse(401, {"error": {"message": "User not found.", "code": 401}}),
    )

    response = client.post(f"/api/connections/{connection_id}/test").json()

    assert response["ok"] is False
    assert response["message"] == (
        "The provider rejected the API key for model calls: User not found."
    )
    [call] = posts
    assert call["url"] == "https://openrouter.ai/api/v1/chat/completions"
    assert call["json"]["model"] == "anthropic/claude-haiku-5.5"
    assert call["json"]["max_tokens"] == 16
    assert call["headers"]["Authorization"] == f"Bearer {KEY}"
    listed = client.get("/api/connections").json()[0]
    assert listed["last_check"]["ok"] is False
    assert "User not found." in listed["last_check"]["message"]
    assert KEY not in json.dumps(listed)


@pytest.mark.django_db
def test_check_passes_when_the_default_model_answers(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    owner: tuple[AbstractUser, Workspace],
) -> None:
    client.force_login(owner[0])
    connection_id = compatible_provider(client, monkeypatch)
    fake_provider(monkeypatch, FakeResponse(200, {"choices": []}))

    response = client.post(f"/api/connections/{connection_id}/test").json()

    assert response["ok"] is True
    assert response["message"] == (
        "Connected. anthropic/claude-haiku-5.5 answered a test request."
    )


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("status", "body", "message"),
    [
        (402, {"error": {"message": "Insufficient credits"}}, "no credit"),
        (
            404,
            {"message": "No such model"},
            "does not offer anthropic/claude-haiku-5.5",
        ),
        (500, "not json", "failed with HTTP 500."),
    ],
)
def test_check_explains_failed_model_calls(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    owner: tuple[AbstractUser, Workspace],
    status: int,
    body: Any,
    message: str,
) -> None:
    client.force_login(owner[0])
    connection_id = compatible_provider(client, monkeypatch)
    fake_provider(monkeypatch, FakeResponse(status, body))

    response = client.post(f"/api/connections/{connection_id}/test").json()

    assert response["ok"] is False
    assert message in response["message"]


@pytest.mark.django_db
def test_openai_check_calls_the_responses_api(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    owner: tuple[AbstractUser, Workspace],
) -> None:
    client.force_login(owner[0])
    connection_id = create(
        client, provider="openai", default_model="anthropic/claude-haiku-5.5"
    ).json()["id"]
    posts = fake_provider(monkeypatch, FakeResponse(200, {}))

    client.post(f"/api/connections/{connection_id}/test")

    assert posts[0]["url"] == "https://api.openai.com/v1/responses"
    assert posts[0]["json"]["max_output_tokens"] == 16
    assert "reasoning" not in posts[0]["json"]


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("provider", "field", "value"),
    [
        ("openai", "reasoning", {"effort": "high"}),
        ("openrouter", "reasoning_effort", "high"),
    ],
)
def test_the_check_tries_the_chosen_effort(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    owner: tuple[AbstractUser, Workspace],
    provider: str,
    field: str,
    value: Any,
) -> None:
    client.force_login(owner[0])
    created = create(
        client, provider=provider, default_model="some-model", effort="high"
    ).json()
    posts = fake_provider(monkeypatch, FakeResponse(200, {}))

    client.post(f"/api/connections/{created['id']}/test")

    assert created["effort"] == "high"
    assert posts[0]["json"][field] == value


@pytest.mark.django_db
def test_anthropic_check_sends_one_small_message(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    owner: tuple[AbstractUser, Workspace],
) -> None:
    client.force_login(owner[0])
    connection_id = create(
        client,
        provider="anthropic",
        default_model="claude-haiku-5-5",
        effort="low",
    ).json()["id"]
    sent: list[dict[str, Any]] = []

    class FakeAnthropic:
        def __init__(self, **kwargs: Any) -> None:
            self.messages = SimpleNamespace(create=lambda **body: sent.append(body))

    monkeypatch.setattr(
        model_providers, "list_anthropic_models", lambda c: ["claude-haiku-5-5"]
    )
    monkeypatch.setattr(model_providers.anthropic, "Anthropic", FakeAnthropic)

    response = client.post(f"/api/connections/{connection_id}/test").json()

    assert response["ok"] is True
    assert sent[0]["model"] == "claude-haiku-5-5"
    assert sent[0]["max_tokens"] == 16
    assert sent[0]["output_config"] == {"effort": "low"}


@pytest.mark.django_db
def test_check_without_default_model_makes_no_call_and_edits_clear_old_results(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    owner: tuple[AbstractUser, Workspace],
) -> None:
    client.force_login(owner[0])
    connection_id = compatible_provider(client, monkeypatch, default_model="")
    posts = fake_provider(monkeypatch, FakeResponse(200, {}))

    response = client.post(f"/api/connections/{connection_id}/test").json()
    assert response["ok"] is True
    assert "Set a default model" in response["message"]
    assert posts == []

    client.post(
        f"/api/connections/{connection_id}/model",
        data=json.dumps({"default_model": "anthropic/claude-haiku-5.5"}),
        content_type="application/json",
    )
    assert client.get("/api/connections").json()[0]["last_check"] is None


@pytest.mark.django_db
def test_failed_check_suggests_the_listed_model_id(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    owner: tuple[AbstractUser, Workspace],
) -> None:
    # OpenRouter names models with a vendor prefix and dots.
    client.force_login(owner[0])
    connection_id = compatible_provider(
        client, monkeypatch, default_model="claude-haiku-5-5"
    )
    fake_provider(
        monkeypatch,
        FakeResponse(400, {"error": {"message": "not a valid model ID"}}),
    )

    response = client.post(f"/api/connections/{connection_id}/test").json()

    assert response["ok"] is False
    assert response["message"].endswith(
        "The provider lists it as anthropic/claude-haiku-5.5."
    )


def test_closest_model_ignores_unrelated_names() -> None:
    models = ["openai/gpt-5", "anthropic/claude-haiku-5.5"]

    assert model_providers.closest_model("Claude_Haiku_5.5", models) == (
        "anthropic/claude-haiku-5.5"
    )
    assert model_providers.closest_model("llama-3-70b", models) is None


@pytest.mark.django_db
def test_openrouter_has_fixed_endpoint(
    client: Client, owner: tuple[AbstractUser, Workspace]
) -> None:
    user, _ = owner
    client.force_login(user)
    response = create(client, provider="openrouter", base_url="https://example.com")
    assert response.status_code == 200
    connection = Connection.objects.get(pk=response.json()["id"])
    assert connection.endpoint_url == ""
    assert model_providers.base_url(connection) == "https://openrouter.ai/api/v1"
    assert model_providers.provider_family(connection) == "openai"


@pytest.mark.django_db
def test_discover_models_before_saving(
    client: Client, owner: tuple[AbstractUser, Workspace], monkeypatch: Any
) -> None:
    user, _ = owner
    client.force_login(user)
    monkeypatch.setattr(
        model_providers,
        "list_openai_models",
        lambda connection: ["vendor/model-b", "vendor/model-a"],
    )
    response = client.post(
        "/api/connections/model/models",
        data=json.dumps({"provider": "openrouter", "api_key": KEY}),
        content_type="application/json",
    )
    assert response.status_code == 200
    assert response.json() == ["vendor/model-a", "vendor/model-b"]
    assert KEY not in response.content.decode()
    assert not Connection.objects.filter(kind=Connection.Kind.MODEL).exists()


@pytest.mark.django_db
def test_discovery_preview_does_not_change_saved_credentials(
    client: Client, owner: tuple[AbstractUser, Workspace], monkeypatch: Any
) -> None:
    user, _ = owner
    client.force_login(user)
    saved = create(client, provider="openrouter").json()
    seen = []

    def models(connection: Connection) -> list[str]:
        seen.append(connection.access_token)
        return ["vendor/model"]

    monkeypatch.setattr(model_providers, "list_openai_models", models)
    response = client.post(
        f"/api/connections/{saved['id']}/model/models",
        data=json.dumps({"api_key": "replacement"}),
        content_type="application/json",
    )
    assert response.status_code == 200
    assert seen == ["replacement"]
    connection = Connection.objects.get(pk=saved["id"])
    assert connection.access_token == KEY
    assert "available_models" not in connection.metadata


@pytest.mark.django_db
def test_a_key_runs_only_its_vendors_agent(
    client: Client, owner: tuple[AbstractUser, Workspace]
) -> None:
    user, _ = owner
    client.force_login(user)
    refused = create(client, provider="anthropic", agent="claude_code")
    assert refused.status_code == 422
    assert "No runner on this server runs Claude Code" in refused.content.decode()

    offer_agents()
    for provider, agent in (
        ("anthropic", "codex"),
        ("openai", "claude_code"),
        ("openrouter", "codex"),
        ("openai_compatible", "codex"),
    ):
        response = create(
            client, provider=provider, agent=agent, base_url="https://1.1.1.1/v1"
        )
        assert response.status_code == 422, provider
        assert "can't run this agent" in response.json()["detail"]
    assert not Connection.objects.exists()

    codex = create(client, provider="openai", agent="codex", default_model="gpt-5.4")
    assert codex.json()["agent"] == "codex"
    # Codex reports its usage too late for the limits to stop it.
    ceiling = codex.json()["run_ceiling"]
    assert (ceiling["enforced"], ceiling["max_usd"]) == (False, None)
    assert ceiling["output_usd_per_million"] > 0
    plain = create(client, provider="anthropic", default_model="claude-opus-5-5")
    assert plain.json()["agent"] == "pydantic"
    assert plain.json()["run_ceiling"]["enforced"] is True

    def edit(**body: Any) -> Any:
        return client.post(
            f"/api/connections/{codex.json()['id']}/model",
            data=json.dumps(body),
            content_type="application/json",
        )

    # An edit that doesn't name the agent keeps it.
    assert edit(display_name="Team").json()["agent"] == "codex"
    assert edit(default_model="--sandbox").status_code == 422
    # Without a runner for it, the key can still be edited or switched back.
    Runner.objects.update(agents=False)
    assert edit(display_name="Mine", agent="codex").status_code == 200
    assert edit(agent="pydantic").json()["agent"] == "pydantic"


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("status", "rejected"), [(401, True), (403, False), (500, False), (200, False)]
)
def test_only_a_refused_key_counts_as_rejected_and_nothing_is_saved(
    monkeypatch: pytest.MonkeyPatch,
    owner: tuple[AbstractUser, Workspace],
    status: int,
    rejected: bool,
) -> None:
    connection = connect_model(
        owner[1], provider="openai", metadata={"target": "api.openai.com"}
    )
    monkeypatch.setattr(model_providers, "validate_outbound_url", lambda url, noun: url)
    fake_client(
        monkeypatch,
        lambda request: httpx.Response(status, json={"data": [{"id": "m"}]}),
    )
    assert model_providers.key_rejected(connection) is rejected
    connection.refresh_from_db()
    assert connection.metadata == {"target": "api.openai.com"}


@pytest.mark.django_db
def test_an_unreachable_provider_does_not_make_the_key_rejected(
    monkeypatch: pytest.MonkeyPatch, owner: tuple[AbstractUser, Workspace]
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("slow")

    monkeypatch.setattr(model_providers, "validate_outbound_url", lambda url, noun: url)
    fake_client(monkeypatch, handle)
    assert not model_providers.key_rejected(connect_model(owner[1], provider="openai"))


@pytest.mark.django_db
def test_a_slow_check_does_not_replace_the_result_for_newer_settings(
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    owner: tuple[AbstractUser, Workspace],
) -> None:
    client.force_login(owner[0])
    connection_id = compatible_provider(client, monkeypatch, effort="xhigh")
    slow = Connection.objects.get(pk=connection_id)
    client.post(
        f"/api/connections/{connection_id}/model",
        data=json.dumps({"effort": "high"}),
        content_type="application/json",
    )
    fake_provider(monkeypatch, FakeResponse(200, {}))
    client.post(f"/api/connections/{connection_id}/test")

    fake_provider(monkeypatch, FakeResponse(400, {}))
    assert model_providers.check_model_connection(slow).ok is False

    stored = Connection.objects.get(pk=connection_id)
    assert stored.last_check["ok"] is True
    # A check moves no version, so the next one with these settings counts.
    assert model_providers.check_model_connection(stored).ok is False
    assert Connection.objects.get(pk=connection_id).failed_last_check
