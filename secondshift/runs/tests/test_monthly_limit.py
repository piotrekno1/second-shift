"""A workspace's monthly limit keeps new runs on an API key from starting."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.test import Client
from django.utils import timezone

from secondshift.connections.execution import (
    apply_model_default,
    choose_execution,
    execution_status,
)
from secondshift.connections.models import AgentConnection, Connection
from secondshift.connections.tests.fixtures import offer_agents
from secondshift.gateway.models import ModelUsage
from secondshift.jobs.models import Job
from secondshift.jobs.planner import build_execution_plan
from secondshift.jobs.tests.test_planner import create_job
from secondshift.runner_protocol.agents import AgentBackend
from secondshift.runs.models import Run
from secondshift.runs.orchestration.workflows import (
    RunNotReadyError,
    mark_run_started_step,
)
from secondshift.runs.reporting.spend import spend_report
from secondshift.runs.services import (
    RunNotReady,
    create_scheduled_run,
    start_manual_run,
)
from secondshift.runs.tests.factories import make_run
from secondshift.workspaces.dao import workspace_owner, workspace_spend
from secondshift.workspaces.models import Workspace, WorkspaceMembership
from secondshift.workspaces.monthly_limit import month_bounds, monthly_limit_problem
from secondshift.workspaces.tests.factories import make_user

pytestmark = pytest.mark.django_db
URL = "/api/settings/monthly-limit"


@pytest.fixture(autouse=True)
def no_queue(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("secondshift.runs.services.enqueue_run", lambda run: None)


@pytest.fixture
def job(db: object) -> Job:
    job = create_job(db)
    job.repository.enabled = True
    job.repository.save(update_fields=["enabled"])
    return job


def spend(job: Job, cost: str) -> ModelUsage:
    """A finished run this month that cost this much."""
    run = make_run(
        job,
        status=Run.Status.SUCCEEDED,
        execution_plan=build_execution_plan(job).stored(),
    )
    connection = Connection.objects.get(workspace=job.workspace, kind="model")
    return ModelUsage.objects.create(
        run=run,
        connection=connection,
        provider="anthropic",
        model=connection.default_model,
        status_code=200,
        input_tokens=1,
        output_tokens=1,
        cost_usd=Decimal(cost),
    )


def set_limit(job: Job, cents: int | None) -> None:
    job.workspace.monthly_limit_cents = cents
    job.workspace.save(update_fields=["monthly_limit_cents"])


def test_runs_start_below_the_limit_and_without_one(job: Job) -> None:
    spend(job, "4.99")
    assert monthly_limit_problem(job.workspace) == ""
    set_limit(job, 500)
    assert start_manual_run(job).plan.ready


def test_runs_are_refused_at_the_limit(job: Job) -> None:
    spend(job, "5.00")
    set_limit(job, 500)
    with pytest.raises(RunNotReady, match=r"reached its \$5\.00 monthly limit"):
        start_manual_run(job)
    set_limit(job, 600)
    assert start_manual_run(job).plan.ready


def test_it_counts_what_the_spend_page_shows(job: Job) -> None:
    for cost in ("1.25", "0.50"):
        spend(job, cost)
    # Spend stays counted after its connection is deleted.
    ModelUsage.objects.filter(cost_usd="0.50").update(connection=None)
    start, _ = month_bounds(timezone.now())
    total = workspace_spend(job.workspace_id, start)
    assert total == spend_report(job.workspace).spend_usd == Decimal("1.75")


def test_last_months_spend_does_not_count(job: Job) -> None:
    usage = spend(job, "5.00")
    start, _ = month_bounds(timezone.now())
    ModelUsage.objects.filter(pk=usage.pk).update(
        created_at=start - timedelta(seconds=1)
    )
    set_limit(job, 500)
    assert monthly_limit_problem(job.workspace) == ""


def test_another_workspaces_spend_does_not_count(job: Job) -> None:
    spend(job, "5.00")
    other = Workspace.objects.create(name="Other", slug="other", monthly_limit_cents=1)
    assert monthly_limit_problem(other) == ""


def test_a_scheduled_run_at_the_limit_fails_with_the_reason(job: Job) -> None:
    spend(job, "5.00")
    set_limit(job, 500)
    run = create_scheduled_run(job, timezone.now())
    assert run is not None
    with pytest.raises(RunNotReadyError, match="monthly limit"):
        mark_run_started_step(run.pk)


def test_a_queued_run_does_not_start_once_the_limit_is_reached(job: Job) -> None:
    set_limit(job, 500)
    run = start_manual_run(job)
    spend(job, "5.00")
    with pytest.raises(RunNotReadyError, match="monthly limit"):
        mark_run_started_step(run.pk)
    set_limit(job, None)
    assert mark_run_started_step(run.pk) is True


def test_runs_on_a_subscription_still_start(job: Job) -> None:
    offer_agents()
    spend(job, "5.00")
    set_limit(job, 500)
    login = AgentConnection.objects.create(
        workspace=job.workspace,
        owner=workspace_owner(job.workspace_id),
        backend=AgentBackend.CLAUDE_CODE,
        display_name="Login",
        auth_data="token",
    )
    choose_execution(job.workspace, login=login)
    run = start_manual_run(job)
    assert mark_run_started_step(run.pk) is True


def test_runs_of_claude_code_on_an_api_key_are_refused(job: Job) -> None:
    offer_agents()
    spend(job, "5.00")
    set_limit(job, 500)
    model = job.workspace.default_model_connection
    model.agent = AgentBackend.CLAUDE_CODE
    model.save(update_fields=["agent"])
    with pytest.raises(RunNotReady, match="monthly limit"):
        start_manual_run(job)


def test_the_limit_is_not_blamed_on_the_provider(job: Job) -> None:
    spend(job, "5.00")
    set_limit(job, 500)
    status = execution_status(job.workspace)
    assert status["monthly_limit_reached"] is True
    assert status["fix_connection_id"] is None
    # Nor does adding another key at the limit change what runs the jobs.
    chosen = job.workspace.default_model_connection
    added = Connection.objects.get(pk=chosen.pk)
    added.pk = None
    added.binding_key = "second"
    added.display_name = "Second"
    added.save()
    added.workspace = job.workspace
    apply_model_default(added, None)
    job.workspace.refresh_from_db()
    assert job.workspace.default_model_connection_id == chosen.pk


def test_owners_set_and_clear_the_limit(job: Job, client: Client) -> None:
    client.force_login(workspace_owner(job.workspace_id))

    def post(cents: int | None) -> int:
        return client.post(
            URL, {"monthly_limit_cents": cents}, content_type="application/json"
        ).status_code

    assert post(2_500) == 204
    assert client.get("/api/spend").json()["monthly_limit_cents"] == 2_500
    assert post(0) == 422
    assert post(None) == 204
    assert client.get("/api/spend").json()["monthly_limit_cents"] is None


def test_members_cannot_change_the_limit(job: Job, client: Client) -> None:
    member = make_user("limit-member")
    WorkspaceMembership.objects.create(
        workspace=job.workspace, user=member, role=WorkspaceMembership.Role.MEMBER
    )
    client.force_login(member)
    response = client.post(
        URL, {"monthly_limit_cents": 100}, content_type="application/json"
    )
    assert response.status_code == 403
