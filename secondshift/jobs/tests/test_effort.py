"""How hard the model works: set beside the model, and overridden by a job."""

from typing import Any

import pytest
from django.test import Client
from pydantic import ValidationError

from secondshift.connections.models import Connection
from secondshift.jobs.execution_plan import AgentPlan
from secondshift.jobs.manifest import RepositoryManifest
from secondshift.jobs.models import Job
from secondshift.jobs.planner import build_execution_plan
from secondshift.jobs.tests.test_planner import create_job
from secondshift.runner_protocol.agents import Effort
from secondshift.runs.serialization import serialize_run
from secondshift.runs.tests.factories import make_run
from secondshift.workspaces.dao import workspace_owner
from secondshift.workspaces.models import WorkspaceMembership
from secondshift.workspaces.tests.factories import make_user


@pytest.fixture
def job(db: Any) -> Job:
    return create_job(db)


def choose_effort(client: Client, job: Job, effort: str) -> Any:
    return client.post(
        f"/api/jobs/{job.pk}/effort",
        {"effort": effort},
        content_type="application/json",
    )


def planned_effort(job: Job) -> Effort:
    return build_execution_plan(Job.objects.get(pk=job.pk)).agent.effort


def test_a_job_uses_the_models_effort_until_an_owner_overrides_it(
    client: Client, job: Job
) -> None:
    client.force_login(workspace_owner(job.workspace))
    assert planned_effort(job) == Effort.DEFAULT

    Connection.objects.filter(kind=Connection.Kind.MODEL).update(effort="medium")
    assert planned_effort(job) == Effort.MEDIUM

    detail = choose_effort(client, job, "xhigh").json()
    assert (detail["effort"], detail["inherited_effort"]) == ("xhigh", "medium")
    assert planned_effort(job) == Effort.XHIGH

    choose_effort(client, job, "")
    assert planned_effort(job) == Effort.MEDIUM


def test_a_run_keeps_and_shows_the_effort_it_was_planned_with(job: Job) -> None:
    job.effort = Effort.HIGH
    job.save()
    run = make_run(job, execution_plan=build_execution_plan(job).stored())
    job.effort = Effort.LOW
    job.save()

    run.refresh_from_db()

    assert serialize_run(run).effort == Effort.HIGH


def test_only_the_owner_changes_a_jobs_effort(client: Client, job: Job) -> None:
    member = make_user("member")
    WorkspaceMembership.objects.create(workspace=job.workspace, user=member)
    client.force_login(member)
    assert choose_effort(client, job, "high").status_code == 403

    client.force_login(workspace_owner(job.workspace))
    # Claude Code has a max level that the other agents lack.
    assert choose_effort(client, job, "max").status_code == 422
    job.refresh_from_db()
    assert job.effort == ""


def test_repository_config_cannot_set_effort() -> None:
    job = {"name": "Review", "skill": ".agents/skills/review/SKILL.md"}
    with pytest.raises(ValidationError, match="Extra inputs"):
        RepositoryManifest.model_validate(
            {"jobs": {"review": {**job, "effort": "xhigh"}}}
        )


def test_plans_from_before_effort_still_load(job: Job) -> None:
    stored = build_execution_plan(job).agent.model_dump(mode="json")
    del stored["effort"]

    assert AgentPlan.model_validate(stored).effort == Effort.DEFAULT


def test_the_job_page_keeps_the_inherited_effort_when_the_key_fails(
    client: Client, job: Job
) -> None:
    Connection.objects.filter(kind=Connection.Kind.MODEL).update(
        effort="high", status=Connection.Status.REVOKED
    )
    client.force_login(workspace_owner(job.workspace))

    detail = client.get(f"/api/jobs/{job.pk}").json()

    assert detail["execution_problem"]
    assert detail["inherited_effort"] == "high"
