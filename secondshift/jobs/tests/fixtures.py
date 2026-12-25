import pytest
from django.contrib.auth.models import User
from django.utils import timezone

from secondshift.connections.models import AgentConnection
from secondshift.fleet.models import Runner
from secondshift.jobs.planner import build_execution_plan
from secondshift.jobs.tests.factories import make_job
from secondshift.repositories.tests.factories import make_repository
from secondshift.runner_protocol.environments import RunnerEnvironments
from secondshift.runs.models import Run
from secondshift.runs.tests.factories import make_run
from secondshift.workspaces.models import Workspace


def offer_environments(environments: RunnerEnvironments, name: str = "default") -> None:
    """Register a runner that answered with these environments, as the
    worker's check would leave it.
    """
    Runner.objects.update_or_create(
        name=name,
        defaults={
            "url": f"https://{name}:8002",
            "token": f"{name}-token".ljust(32, "x"),
            "environments": sorted(environments.images),
            "images": environments.images,
            "default_environment": environments.default,
        },
    )


@pytest.fixture
def agent_run(
    agent_login: tuple[Workspace, AgentConnection, User],
) -> tuple[Run, User]:
    """A running job whose workspace default is a Claude Code login."""
    workspace, login, owner = agent_login
    workspace.default_agent_connection = login
    workspace.save(update_fields=["default_agent_connection"])
    repository = make_repository(workspace, "example/agents", config_sha="a" * 40)
    job = make_job(repository, skill_path="SKILL.md", config_hash="abc")
    run = make_run(
        job,
        commit_sha="a" * 40,
        started_at=timezone.now(),
        status=Run.Status.RUNNING,
        execution_plan=build_execution_plan(job).stored(),
    )
    return run, owner
