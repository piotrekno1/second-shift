from django.conf import settings
from django.http import HttpRequest
from django.utils import timezone
from ninja import Router
from ninja.security import django_auth

from secondshift.connections.dao import connected_count
from secondshift.connections.execution import execution_status
from secondshift.connections.github_app import configured as github_app_configured
from secondshift.core.schemas import (
    FailingJobSchema,
    OnboardingRunSchema,
    OverviewSchema,
    RunDaySchema,
    SpendReportSchema,
    UserSchema,
)
from secondshift.jobs.access import job_for_request
from secondshift.jobs.dao import enabled_job_count
from secondshift.repositories.access import repository_for_request
from secondshift.repositories.dao import active_repositories
from secondshift.repositories.github.app_setup import can_create_app
from secondshift.repositories.models import Repository
from secondshift.runs.dao import onboarding_run, run_counts_today
from secondshift.runs.reporting.health import (
    failing_jobs,
    runs_by_day,
    week_summary,
)
from secondshift.runs.reporting.spend import SpendScope, spend_report
from secondshift.workspaces.access import (
    current_membership,
    current_workspace,
    is_operator,
    permitted_actions,
)
from secondshift.workspaces.dao import has_own_token
from secondshift.workspaces.server_settings import (
    environment_label,
    sandbox_label,
)
from secondshift.workspaces.services import can_create_workspace

router = Router(auth=django_auth, tags=["core"])


@router.get("/me", response=UserSchema, auth=django_auth)
def me(request: HttpRequest) -> UserSchema:
    membership = current_membership(request)
    workspace = membership.workspace if membership else None
    return UserSchema(
        email=request.user.email or request.user.get_username(),
        workspace_name=workspace.name if workspace else None,
        workspace_slug=workspace.slug if workspace else None,
        role=membership.role if membership else None,
        permissions=permitted_actions(request),
        can_use_admin=is_operator(request),
        can_create_workspace=can_create_workspace(request.user),
        local_repositories_enabled=settings.LOCAL_REPOSITORIES_ENABLED,
        github_app_configured=github_app_configured(),
        can_create_github_app=can_create_app(request),
        environment=environment_label(),
        sandbox=sandbox_label(),
    )


@router.get("/overview", response=OverviewSchema, auth=django_auth)
def overview(request: HttpRequest) -> OverviewSchema:
    workspace = current_workspace(request)
    if not workspace:
        return OverviewSchema(
            repositories=0,
            local_repositories=0,
            enabled_jobs=0,
            runs_today=0,
            failed_runs=0,
            connected_services=0,
            execution=None,
        )
    today = timezone.localdate()
    repositories = active_repositories(workspace.pk)
    counts = run_counts_today(workspace.pk, today)
    week = week_summary(workspace)
    first_run = onboarding_run(workspace.pk)
    return OverviewSchema(
        repositories=repositories.count(),
        local_repositories=repositories.filter(
            source_type=Repository.SourceType.LOCAL
        ).count(),
        enabled_jobs=enabled_job_count(workspace.pk),
        onboarding_run=OnboardingRunSchema(
            id=first_run.pk,
            status=first_run.status,
        )
        if first_run
        else None,
        runs_today=counts["today"],
        failed_runs=counts["failed"],
        connected_services=connected_count(workspace.pk),
        failing_jobs=[
            FailingJobSchema(**vars(failing)) for failing in failing_jobs(workspace)
        ],
        runs_7d=week.runs,
        runs_previous_7d=week.previous_runs,
        finished_7d=week.finished,
        succeeded_7d=week.succeeded,
        spend_7d_usd=float(week.spend_usd),
        spend_previous_7d_usd=float(week.previous_spend_usd),
        spend_partial=week.spend_partial,
        run_days=[RunDaySchema(**vars(day)) for day in runs_by_day(workspace)],
        execution=execution_status(workspace),
        has_agent_token=has_own_token(request.user, workspace),
    )


@router.get("/spend", response=SpendReportSchema | None, auth=django_auth)
def spend(
    request: HttpRequest,
    repository_id: int | None = None,
    job_id: int | None = None,
) -> SpendReportSchema | None:
    """Model spend this month, by repository, job and model, with a forecast.

    For one repository or job when given.
    """
    workspace = current_workspace(request)
    if not workspace:
        return None
    if repository_id is not None:
        repository_for_request(request, repository_id)
    if job_id is not None:
        job_for_request(request, job_id)
    scope = SpendScope(repository_id=repository_id, job_id=job_id)
    return SpendReportSchema.model_validate(spend_report(workspace, scope=scope))
