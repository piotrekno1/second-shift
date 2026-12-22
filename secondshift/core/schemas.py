from datetime import date, datetime

from ninja import Schema

from secondshift.connections.schemas import ExecutionStatusSchema
from secondshift.runs.models import Run
from secondshift.runs.reporting.spend import ForecastBasis
from secondshift.workspaces.schemas import RoleName


class UserSchema(Schema):
    email: str
    workspace_name: str | None
    workspace_slug: str | None
    # The person's role in the current workspace and what it lets them do.
    role: RoleName | None
    permissions: list[str]
    # Django admin only lets staff in, so links to it are shown only to them.
    can_use_admin: bool
    can_create_workspace: bool
    local_repositories_enabled: bool
    # The server has a GitHub App, so repositories can come from GitHub.
    github_app_configured: bool = False
    # There is no App yet, and this person may create it for the server.
    can_create_github_app: bool = False
    environment: str = "Production"
    sandbox: str = "gVisor sandbox"


class FailingJobSchema(Schema):
    job_id: int
    job: str
    repository: str
    run_id: int
    failed_at: datetime | None
    label: str
    reason: str
    paused: bool = False


class JobForecastSchema(Schema):
    job_id: int
    job: str
    repository_id: int
    repository: str
    paused: bool
    removed: bool
    spend_usd: float
    priced_runs: int
    unpriced_runs: int
    subscription_runs: int
    basis: ForecastBasis
    # Runs expected in 30 days: from the schedule, and at the recent pace of
    # webhook, Run now and MCP runs.
    scheduled_runs: float
    triggered_runs: float
    typical_usd: float | None
    # 30 days at this pace. For "limit", at the most each run can spend.
    monthly_usd: float | None
    rest_of_month_usd: float | None
    # This month's spend, plus the rest of the month for "recent".
    forecast_usd: float
    # Set for 14 days after a sync changes the schedule: the schedule before,
    # and 30 days of it at the same price per run.
    schedule_changed_at: datetime | None
    previous_cron: str
    previous_timezone: str
    previous_monthly_usd: float | None


class RepositorySpendSchema(Schema):
    repository_id: int
    repository: str
    spend_usd: float
    # Its jobs' forecasts for this month.
    forecast_usd: float
    jobs: list[JobForecastSchema]


class ModelSpendSchema(Schema):
    # None once the connection was removed.
    connection_id: int | None
    connection: str
    model: str
    spend_usd: float
    runs: int
    requests: int
    unpriced_requests: int


class DaySpendSchema(Schema):
    day: date
    spend_usd: float


class SpendReportSchema(Schema):
    """Model spend this calendar month and the forecast for the whole month."""

    month_start: datetime
    month_end: datetime
    previous_month_start: datetime
    spend_usd: float
    forecast_usd: float
    # Jobs without priced runs, at the most each run can spend, for the rest
    # of the month. Not part of the forecast.
    at_limits_usd: float
    at_limits_jobs: int
    unpriced_runs: int
    subscription_runs: int
    ad_hoc_spend_usd: float
    ad_hoc_runs: int
    repositories: list[RepositorySpendSchema]
    models: list[ModelSpendSchema]
    # Each local day from the start of last month to today.
    days: list[DaySpendSchema]


class RunDaySchema(Schema):
    day: date
    succeeded: int
    failed: int
    canceled: int


class OnboardingRunSchema(Schema):
    id: int
    status: Run.Status


class OverviewSchema(Schema):
    repositories: int
    local_repositories: int
    enabled_jobs: int
    onboarding_run: OnboardingRunSchema | None = None
    runs_today: int
    failed_runs: int
    connected_services: int
    failing_jobs: list[FailingJobSchema] = []
    runs_7d: int = 0
    runs_previous_7d: int = 0
    finished_7d: int = 0
    succeeded_7d: int = 0
    spend_7d_usd: float = 0
    spend_previous_7d_usd: float = 0
    spend_partial: bool = False
    run_days: list[RunDaySchema] = []
    execution: ExecutionStatusSchema | None
    # Whether this person has a usable MCP token in this workspace.
    has_agent_token: bool = False
