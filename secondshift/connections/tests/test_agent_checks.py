from typing import Any

import pytest
from django.contrib.auth.models import User
from django.test import Client

from secondshift.connections import agents as agent_logins
from secondshift.connections.agents import save_agent_connection, set_agent_model
from secondshift.connections.execution import choose_execution, workspace_execution
from secondshift.connections.models import AgentConnection
from secondshift.connections.tests.fixtures import TOKEN
from secondshift.runner.tests.fakes import agent_runner
from secondshift.runner_protocol.agents import Effort
from secondshift.runner_protocol.sessions import RunnerProtocolError
from secondshift.runs.runners import runner_for_login
from secondshift.workspaces.models import Workspace, WorkspaceMembership
from secondshift.workspaces.tests.factories import make_user

pytestmark = [pytest.mark.django_db, pytest.mark.usefixtures("inline_login_checks")]


@pytest.fixture(autouse=True)
def runner_keys(settings: Any, tmp_path: Any) -> None:
    settings.AGENT_AUTH_ROOT = tmp_path / "agent-auth"


def fake_runner(
    monkeypatch: pytest.MonkeyPatch, result: dict[str, Any] | Exception
) -> list[dict[str, Any]]:
    runner, sent = agent_runner(result)
    monkeypatch.setattr(agent_logins, "runner_client", lambda target: runner)
    return sent


def check(client: Client, owner: User, login: AgentConnection) -> Any:
    client.force_login(owner)
    return client.post(f"/api/agent-connections/{login.pk}/check")


def test_a_check_sends_only_the_sealed_login_and_keeps_no_cli_text(
    agent_login: tuple[Workspace, AgentConnection, User],
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, login, owner = agent_login
    sent = fake_runner(
        monkeypatch, {"reason": "completed", "report": "OK", "succeeded": True}
    )
    response = check(client, owner, login)
    assert response.status_code == 200
    last = response.json()["last_check"]
    assert (last["ok"], last["reason"]) == (True, "completed")
    assert last["message"] == "Signed in. Claude Code answered a test message."
    body = sent[-1]["json"]
    assert sent[-1]["path"] == "/v1/agent-checks"
    assert set(body) == {"backend", "credential_key", "auth"}
    assert TOKEN not in str(sent)
    assert "OK" not in str(AgentConnection.objects.get(pk=login.pk).last_check)


@pytest.mark.parametrize(
    ("reason", "ok", "blocks"),
    [
        ("quota_exhausted", True, False),
        ("rate_limited", True, False),
        ("credit_exhausted", False, False),
        ("reconnect_required", False, True),
        ("timed_out", False, False),
        ("something_new", False, False),
    ],
)
def test_only_a_refused_sign_in_stops_runs(
    agent_login: tuple[Workspace, AgentConnection, User],
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
    reason: str,
    ok: bool,
    blocks: bool,
) -> None:
    workspace, login, owner = agent_login
    choose_execution(workspace, login=login)
    fake_runner(monkeypatch, {"reason": reason, "succeeded": False})
    last = check(client, owner, login).json()["last_check"]
    assert last["ok"] is ok
    problem = workspace_execution(Workspace.objects.get(pk=workspace.pk)).problem
    assert bool(problem) is blocks
    if blocks:
        assert problem == (
            "The agent login Personal was refused at its last check. Reconnect it."
        )
        # Saving a new login clears the old result.
        save_agent_connection(workspace, owner, "claude_code", "Personal", TOKEN, login)
        assert not workspace_execution(Workspace.objects.get(pk=workspace.pk)).problem


def test_a_busy_runner_fails_the_check_but_not_the_login(
    agent_login: tuple[Workspace, AgentConnection, User],
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, login, owner = agent_login
    choose_execution(workspace, login=login)
    fake_runner(monkeypatch, RunnerProtocolError("busy"))
    body = check(client, owner, login).json()
    assert (body["last_check"]["ok"], body["checking"]) == (False, False)
    assert "Try again" in body["last_check"]["message"]
    assert not workspace_execution(Workspace.objects.get(pk=workspace.pk)).problem


def test_only_the_owner_checks_a_login(
    agent_login: tuple[Workspace, AgentConnection, User],
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, login, _ = agent_login
    sent = fake_runner(monkeypatch, {"reason": "completed"})
    other = make_user("other")
    WorkspaceMembership.objects.create(workspace=workspace, user=other, role="owner")
    assert check(client, other, login).status_code == 404
    admin = make_user("admin")
    WorkspaceMembership.objects.create(workspace=workspace, user=admin, role="admin")
    assert check(client, admin, login).status_code == 403
    assert sent == []


def test_a_login_too_large_for_the_runner_is_refused_cleanly(
    agent_login: tuple[Workspace, AgentConnection, User],
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, login, owner = agent_login
    login.auth_data = "x" * 70000
    login.save()
    sent = fake_runner(
        monkeypatch, {"reason": "completed", "report": "OK", "succeeded": True}
    )
    last = check(client, owner, login).json()["last_check"]
    assert last["ok"] is False
    assert "larger than the runner accepts" in last["message"]
    assert not [request for request in sent if request["path"] == "/v1/agent-checks"]


def test_a_check_runs_in_the_background_once_at_a_time(
    agent_login: tuple[Workspace, AgentConnection, User],
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, login, owner = agent_login
    queued: list[int] = []
    monkeypatch.setattr(agent_logins, "enqueue_login_check", queued.append)
    first = check(client, owner, login).json()
    second = check(client, owner, login).json()
    assert (first["checking"], second["checking"]) == (True, True)
    assert queued == [login.pk]

    # The worker's check ends it.
    fake_runner(monkeypatch, {"reason": "completed", "succeeded": True})
    agent_logins.run_login_check(login.pk, runner_for_login)
    stored = AgentConnection.objects.get(pk=login.pk)
    assert stored.check_started_at is None
    assert stored.last_check["ok"] is True


def test_a_check_of_a_replaced_login_is_dropped(
    agent_login: tuple[Workspace, AgentConnection, User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    workspace, login, owner = agent_login
    monkeypatch.setattr(agent_logins, "enqueue_login_check", lambda pk: None)
    agent_logins.start_login_check(login)

    def reconnect_meanwhile(target: Any) -> Any:
        save_agent_connection(workspace, owner, "claude_code", "Personal", TOKEN, login)
        return runner

    runner, _ = agent_runner({"reason": "reconnect_required", "succeeded": False})
    monkeypatch.setattr(agent_logins, "runner_client", reconnect_meanwhile)
    agent_logins.run_login_check(login.pk, runner_for_login)
    stored = AgentConnection.objects.get(pk=login.pk)
    assert (stored.last_check, stored.check_started_at) == (None, None)


@pytest.mark.parametrize(("model", "effort"), [("opus", "high"), ("sonnet", "low")])
def test_a_check_of_another_model_or_effort_is_dropped(
    agent_login: tuple[Workspace, AgentConnection, User],
    monkeypatch: pytest.MonkeyPatch,
    model: str,
    effort: str,
) -> None:
    _, login, _ = agent_login
    set_agent_model(login, "opus", Effort.LOW)
    monkeypatch.setattr(agent_logins, "enqueue_login_check", lambda pk: None)
    agent_logins.start_login_check(login)

    def change_meanwhile(target: Any) -> Any:
        set_agent_model(login, model, Effort(effort))
        return runner

    runner, _ = agent_runner({"reason": "completed", "succeeded": True})
    monkeypatch.setattr(agent_logins, "runner_client", change_meanwhile)
    agent_logins.run_login_check(login.pk, runner_for_login)
    stored = AgentConnection.objects.get(pk=login.pk)
    assert (stored.last_check, stored.check_started_at) == (None, None)


def test_a_check_after_a_run_does_not_pass_a_newer_effort(
    agent_login: tuple[Workspace, AgentConnection, User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, login, _ = agent_login
    during_run = AgentConnection.objects.get(pk=login.pk)
    set_agent_model(login, "", Effort.HIGH)
    fake_runner(monkeypatch, {"reason": "completed", "succeeded": True})

    checked = agent_logins.check_agent_connection(during_run, runner_for_login)

    # The run still learns the result. The login's new settings don't.
    assert checked.last_check["ok"] is True
    assert AgentConnection.objects.get(pk=login.pk).last_check is None


def test_a_check_after_a_run_does_not_end_the_background_one(
    agent_login: tuple[Workspace, AgentConnection, User],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, login, _ = agent_login
    monkeypatch.setattr(agent_logins, "enqueue_login_check", lambda pk: None)
    agent_logins.start_login_check(login)
    fake_runner(monkeypatch, {"reason": "completed", "succeeded": True})

    agent_logins.check_agent_connection(login, runner_for_login)

    stored = AgentConnection.objects.get(pk=login.pk)
    assert stored.last_check["ok"] is True
    assert agent_logins.is_checking(stored)


def test_a_queue_outage_refuses_the_check(
    agent_login: tuple[Workspace, AgentConnection, User],
    client: Client,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, login, owner = agent_login

    def down(connection_id: int) -> None:
        raise ConnectionError("queue down")

    monkeypatch.setattr(agent_logins, "enqueue_login_check", down)
    response = check(client, owner, login)
    assert response.status_code == 409
    assert "could not start the check" in response.json()["detail"]
    assert AgentConnection.objects.get(pk=login.pk).check_started_at is None
