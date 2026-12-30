"""Creating the server's GitHub App from the dashboard."""

import json
from typing import Any
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from django.contrib.auth.models import AbstractUser
from django.db import connection as database
from django.test import Client

from secondshift.connections.github_app import github_app
from secondshift.connections.models import GitHubApp
from secondshift.github import rest
from secondshift.github.tests.factories import configure_app
from secondshift.repositories.github import state
from secondshift.triggers.tests.test_github import WEBHOOK_PATH
from secondshift.workspaces.models import Workspace, WorkspaceMembership
from secondshift.workspaces.tests.factories import make_user, make_workspace

FORM_PATH = "/api/repositories/github/app"
CREATED_PATH = "/github/app/created/"
SECRETS = ("the-client-secret", "the-private-key", "the-webhook-secret")
REPLY = {
    "id": 987,
    "slug": "secondshift-example",
    "client_id": "Iv1.created",
    "client_secret": SECRETS[0],
    "pem": SECRETS[1],
    "webhook_secret": SECRETS[2],
    "html_url": "https://github.com/apps/secondshift-example",
}


@pytest.fixture(autouse=True)
def server(settings: Any) -> None:
    """A public server without an App."""
    configure_app(settings, app_id="")
    settings.FRONTEND_URL = "https://secondshift.example.com"


@pytest.fixture
def owner(db: object) -> AbstractUser:
    return make_user()


@pytest.fixture
def workspace(owner: AbstractUser) -> Workspace:
    return make_workspace(owner=owner, name="Acme")


@pytest.fixture
def client(owner: AbstractUser, workspace: Workspace) -> Client:
    client = Client()
    client.force_login(owner)
    return client


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Mock:
    """GitHub's answer to the code exchange."""
    answer = Mock(return_value=httpx.Response(201, json=REPLY))
    monkeypatch.setattr(
        rest, "client", lambda: httpx.Client(transport=httpx.MockTransport(answer))
    )
    return answer


def propose(client: Client, organization: str = "") -> Any:
    return client.post(
        FORM_PATH, {"organization": organization}, content_type="application/json"
    )


def started(client: Client) -> str:
    """Start creating an App. Returns the state GitHub would send back."""
    return parse_qs(urlsplit(propose(client).json()["url"]).query)["state"][0]


def problem(response: Any) -> str | None:
    """Why GitHub's answer was refused, as the dashboard is told."""
    if response.status_code != 302:
        return None
    url = urlsplit(response.url)
    assert url.path == "/repositories/new"
    return parse_qs(url.query)["problem"][0]


def test_the_form_proposes_an_app_ready_for_every_feature(client: Client) -> None:
    form = propose(client).json()

    assert form["url"].startswith("https://github.com/settings/apps/new?state=")
    assert json.loads(form["manifest"]) == {
        "name": "SecondShift Acme",
        "url": "https://secondshift.example.com",
        "redirect_url": "https://secondshift.example.com/github/app/created/",
        "callback_urls": ["https://secondshift.example.com/github/callback/"],
        "request_oauth_on_install": True,
        "public": False,
        "default_permissions": {
            "contents": "write",
            "pull_requests": "write",
            "issues": "write",
            "actions": "read",
            "statuses": "write",
        },
        "hook_attributes": {
            "url": f"https://secondshift.example.com{WEBHOOK_PATH}",
            "active": True,
        },
        "default_events": ["pull_request"],
    }


@pytest.mark.parametrize("name", ["SecondShift", "x" * 200])
def test_the_suggested_name_is_one_github_takes(
    client: Client, workspace: Workspace, name: str
) -> None:
    workspace.name = name
    workspace.save()
    suggested = json.loads(propose(client).json()["manifest"])["name"]
    assert suggested.startswith("SecondShift ")
    assert suggested != "SecondShift SecondShift"
    assert len(suggested) <= 34


def test_an_organization_owns_the_app_when_named(client: Client) -> None:
    form = propose(client, "acme-corp").json()
    assert form["url"].startswith(
        "https://github.com/organizations/acme-corp/settings/apps/new?state="
    )
    assert propose(client, "acme/../evil").status_code == 422


@pytest.mark.parametrize(
    "url", ["http://localhost:5173", "https://127.0.0.1", "http://ss.example.com"]
)
def test_a_server_github_cannot_reach_gets_an_app_without_a_webhook(
    client: Client, settings: Any, url: str
) -> None:
    settings.FRONTEND_URL = url
    manifest = json.loads(propose(client).json()["manifest"])
    assert "hook_attributes" not in manifest
    assert "default_events" not in manifest


def test_a_created_app_is_saved_and_leads_to_its_installation(
    client: Client, github: Mock
) -> None:
    response = client.get(CREATED_PATH, {"state": started(client), "code": "a/b"})

    assert response.status_code == 302
    assert response.url.startswith(
        "https://github.com/apps/secondshift-example/installations/new?state="
    )
    [request] = [call.args[0] for call in github.call_args_list]
    assert request.url.raw_path == b"/app-manifests/a%2Fb/conversions"
    app = github_app()
    assert app is not None
    assert (app.app_id, app.slug, app.client_id) == (
        "987",
        "secondshift-example",
        "Iv1.created",
    )
    assert (app.client_secret, app.private_key, app.webhook_secret) == SECRETS


def test_the_saved_apps_secrets_are_encrypted_and_never_shown(
    client: Client, github: Mock, owner: AbstractUser
) -> None:
    created = client.get(CREATED_PATH, {"state": started(client), "code": "code"})
    owner.is_staff = owner.is_superuser = True
    owner.save()
    saved = GitHubApp.objects.get()
    with database.cursor() as cursor:
        cursor.execute("SELECT * FROM connections_githubapp")
        stored = repr(cursor.fetchall())
    shown = [
        created.url,
        stored,
        repr(github_app()),
        client.get("/api/me").content.decode(),
        client.get(f"/-/admin/connections/githubapp/{saved.pk}/change/").content,
    ]
    assert b"secondshift-example" in shown[-1]
    assert not [text for text in shown for secret in SECRETS if secret in str(text)]


def test_events_and_new_sign_ins_use_the_saved_app_at_once(
    client: Client, github: Mock
) -> None:
    def send_unsigned() -> str:
        return Client().post(WEBHOOK_PATH, {}, "application/json").json()["detail"]

    assert send_unsigned() == "This server has no GitHub App."
    client.get(CREATED_PATH, {"state": started(client), "code": "code"})

    assert send_unsigned() == "Invalid GitHub webhook signature."
    assert "client_id=Iv1.created" in client.get("/github/connect/").url
    assert client.get("/api/me").json()["github_app_configured"] is True


@pytest.mark.parametrize("given", ["", "forged", "förged"])
def test_a_forged_state_is_refused(client: Client, github: Mock, given: str) -> None:
    started(client)
    response = client.get(CREATED_PATH, {"state": given, "code": "code"})
    assert problem(response) == "expired"
    github.assert_not_called()


def test_an_expired_state_is_refused(
    client: Client, github: Mock, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = started(client)
    later = state.time.time() + 3601
    monkeypatch.setattr(state.time, "time", lambda: later)
    response = client.get(CREATED_PATH, {"state": sent, "code": "c"})
    assert problem(response) == "expired"
    github.assert_not_called()


def test_a_code_works_once(client: Client, github: Mock) -> None:
    answer = {"state": started(client), "code": "code"}
    assert client.get(CREATED_PATH, answer).url.startswith("https://github.com/")
    assert problem(client.get(CREATED_PATH, answer)) == "expired"
    assert github.call_count == 1


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(404, json={"message": "Not Found"}),
        httpx.Response(201, json={**REPLY, "pem": None}),
    ],
)
def test_a_failed_exchange_saves_nothing_and_says_what_to_do(
    client: Client, github: Mock, reply: httpx.Response
) -> None:
    github.return_value = reply
    response = client.get(CREATED_PATH, {"state": started(client), "code": "code"})
    assert problem(response) == "app_not_created"
    assert "the-client-secret" not in response.url
    assert not GitHubApp.objects.exists()


def test_a_second_app_never_replaces_the_first(client: Client, github: Mock) -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        # Someone else's App is saved while GitHub answers.
        GitHubApp.objects.create(pk=GitHubApp.ONLY_ID, app_id="1", slug="first")
        return httpx.Response(201, json=REPLY)

    github.side_effect = answer
    response = client.get(CREATED_PATH, {"state": started(client), "code": "code"})

    assert problem(response) == "app_exists"
    assert GitHubApp.objects.get().slug == "first"


def test_the_environments_app_wins(client: Client, github: Mock, settings: Any) -> None:
    sent = started(client)
    GitHubApp.objects.create(pk=GitHubApp.ONLY_ID, app_id="1", slug="saved")
    app = github_app()
    assert app is not None and app.slug == "saved"

    given = configure_app(settings)

    assert github_app() == given
    assert propose(client).status_code == 409
    GitHubApp.objects.all().delete()
    response = client.get(CREATED_PATH, {"state": sent, "code": "code"})
    assert problem(response) == "app_exists"
    assert not GitHubApp.objects.exists()


def test_only_owners_create_the_app(
    client: Client, owner: AbstractUser, github: Mock
) -> None:
    sent = started(client)
    WorkspaceMembership.objects.filter(user=owner).update(role="admin")

    assert propose(client).status_code == 403
    # Losing the role after starting stops the App from being saved.
    response = client.get(CREATED_PATH, {"state": sent, "code": "code"})
    assert response.status_code == 403
    github.assert_not_called()


def test_an_app_without_a_webhook_says_events_cannot_arrive(
    client: Client, github: Mock
) -> None:
    github.return_value = httpx.Response(201, json={**REPLY, "webhook_secret": None})
    client.get(CREATED_PATH, {"state": started(client), "code": "code"})
    app = github_app()
    assert app is not None and app.webhook_secret == ""
    # An empty secret must never accept an unsigned event.
    assert Client().post(WEBHOOK_PATH, {}, "application/json").status_code == 401


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ({"error": "access_denied"}, "cancelled"),
        ({"setup_action": "request"}, "needs_approval"),
        ({"code": "refused"}, "failed"),
    ],
)
def test_a_failed_installation_returns_to_the_dashboard(
    client: Client, github: Mock, answer: dict[str, str], expected: str
) -> None:
    created = client.get(CREATED_PATH, {"state": started(client), "code": "code"})
    sent = parse_qs(urlsplit(created.url).query)["state"][0]
    github.return_value = httpx.Response(200, json={"error": "bad_verification_code"})

    response = client.get("/github/callback/", {"state": sent, **answer})

    assert problem(response) == expected


def test_an_approval_without_a_state_still_says_what_is_missing(client: Client) -> None:
    response = client.get("/github/callback/", {"setup_action": "request"})
    assert problem(response) == "needs_approval"
