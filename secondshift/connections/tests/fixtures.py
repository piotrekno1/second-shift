import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import User

from secondshift.connections import agents
from secondshift.connections.agents import save_agent_connection
from secondshift.connections.models import AgentConnection
from secondshift.runs.models import Runner
from secondshift.runs.runners import DEFAULT_RUNNER, ensure_configured_runner
from secondshift.workspaces.dao import create_workspace
from secondshift.workspaces.models import Workspace

TOKEN = "sk-ant-oat01-test-subscription-token"
IMAGE = "example/ss-agent@sha256:" + "a" * 64


@pytest.fixture
def inline_login_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Login checks run right away, as the worker would run them."""
    monkeypatch.setattr(agents, "enqueue_login_check", agents.run_login_check)


def offer_agents() -> None:
    """The configured runner says it runs Claude Code and Codex."""
    ensure_configured_runner()
    Runner.objects.filter(name=DEFAULT_RUNNER).update(agents=True)


@pytest.fixture
def agent_login(db: None) -> tuple[Workspace, AgentConnection, User]:
    offer_agents()
    owner = get_user_model().objects.create_user(username="agent-owner")
    workspace = create_workspace(name="Agents", slug="agents", owner=owner)
    login = save_agent_connection(workspace, owner, "claude_code", "Personal", TOKEN)
    return workspace, login, owner
