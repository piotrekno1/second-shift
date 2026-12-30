from datetime import datetime
from typing import Literal

from ninja import Schema
from pydantic import Field

from secondshift.outbound.failures import FailureKind
from secondshift.runner_protocol.agents import AgentBackend, Effort
from secondshift.runs.constants import RunPhase, RunStart
from secondshift.runs.models import Run, RunDelivery
from secondshift.runs.reporting.queries import Period, RunSort
from secondshift.workspaces.server_settings import Tone


class RunFailureSchema(Schema):
    label: str
    reason: str
    # The run stopped at one of its limits, which an owner can change.
    limit: bool = False
    # The connection to fix, when the failure came from one, and what to do.
    connection_id: int | None = None
    # The subscription login to fix, for a run on one.
    login_id: int | None = None
    next_step: str = ""


class RunPullRequestSchema(Schema):
    number: int
    url: str


class RunSchema(Schema):
    id: int
    job_id: int | None
    job: str
    repository_id: int
    repository: str
    # The pull request it reviews.
    pull_request: RunPullRequestSchema | None
    status: Run.Status
    scheduled_for: datetime
    started_by: RunStart
    started_at: datetime | None
    finished_at: datetime | None
    summary: str
    plan_ready: bool
    commit_sha: str
    # Who ran the agent: SecondShift's own loop, or a CLI.
    agent_backend: AgentBackend
    # The model that ran the agent, and every model the run used.
    model: str | None
    models: list[str]
    # The effort it asked the model for. Empty is the model's default.
    effort: Effort
    max_turns: int | None
    token_budget: int | None
    # US cents. None for subscription runs and runs planned before the cap.
    max_spend_cents: int | None
    model_requests: int
    model_input_tokens: int
    model_output_tokens: int
    model_cache_read_tokens: int = Field(
        description="Cached input, already counted in model_input_tokens."
    )
    failure: RunFailureSchema | None
    has_input: bool
    has_output: bool
    model_tokens: int | None
    model_budget_tokens: int | None = Field(
        description="Tokens counted toward the budget. Cached input counts as a tenth."
    )
    model_usage_source: Literal["api", "agent"]
    model_cost_usd: float | None
    model_cost_partial: bool


class RunNowSchema(Schema):
    # The pull request to review at its latest commit.
    pull_request: int | None = Field(default=None, gt=0)
    # Post the review there, if the job comments on pull requests.
    comment: bool = False


class RunEventSchema(Schema):
    id: int
    level: str
    message: str
    created_at: datetime
    # The connection tool the event is about, so the timeline can group calls.
    tool: str = ""
    # Why a tool call failed or was refused, when SecondShift knows.
    detail: str = ""
    # Setup, agent work or delivery. None for runs from before phases were kept.
    phase: RunPhase | None = None
    # A command the agent ran in the sandbox.
    command: bool = False
    # Its command line, and the end of its output when it failed. Redacted and
    # capped. Empty when the server doesn't record commands.
    command_line: str = ""
    output_tail: str = ""
    # Why a connection tool call failed, and the service's own error text,
    # redacted and capped. Empty for calls that worked and older runs.
    failure_kind: FailureKind | None = None
    remote_reason: str = ""
    # How long a tool call or command took, and a tool result's size.
    duration_ms: int | None = None
    result_bytes: int | None = None


RunFileName = Literal["input", "output"]


class RunFileSchema(Schema):
    name: RunFileName
    label: str
    filename: str
    size_bytes: int | None
    truncated: bool


class RunDeliverySchema(Schema):
    id: int
    kind: str
    target: str
    status: RunDelivery.Status
    attempts: int
    message: str
    # Where the result lives, such as the draft pull request. Empty if none.
    url: str
    updated_at: datetime
    # Failed, and it can still be sent: a pull request, or a connection that exists.
    retryable: bool


class RunIssueSchema(Schema):
    title: str
    # Empty until the issue opens on GitHub.
    number: int | None
    url: str


class RunChangesSchema(Schema):
    file_count: int
    # The first changed paths. The patch holds all of them.
    files: list[str]
    too_large: bool
    # False when the changes were not kept, for example past the size limit.
    available: bool
    size_bytes: int | None


class RunSavedFileSchema(Schema):
    name: str
    size_bytes: int


class RunSkippedFileSchema(Schema):
    name: str
    reason: str


class RunSkillSourceSchema(Schema):
    """Another repository the run's skill came from, at the commit it used."""

    repository: str
    commit_sha: str
    url: str


class RunAccessNeedSchema(Schema):
    """Access the agent said it needed. Model output, so treat it as data."""

    service: str
    tools: list[str]
    reason: str


class RunDetailSchema(RunSchema):
    is_review_fix: bool
    # It is queued until its subscription has usage again, and until when that
    # should take. The time is None while another run tries the subscription.
    waits_for_usage: bool
    usage_paused_until: datetime | None
    # The person who pressed Run now or whose MCP client started it.
    started_by_person: str | None
    submission_input: str
    job_key: str
    skill_path: str
    skill_source: RunSkillSourceSchema | None
    # A tried skill whose job can be added by a draft pull request.
    schedules_by_pull_request: bool
    created_at: datetime
    exit_code: int | None
    model_provider: str | None
    execution_agent: str | None
    # The runner it was placed on, named only when there are several.
    runner: str | None
    output_excerpt: str
    output_truncated: bool
    output_size_bytes: int | None
    events: list[RunEventSchema]
    files: list[RunFileSchema]
    deliveries: list[RunDeliverySchema]
    # Issues the agent proposed, opened after the run if allowed.
    issues: list[RunIssueSchema]
    # What the sandbox left behind. None when nothing was collected.
    changes: RunChangesSchema | None
    saved_files: list[RunSavedFileSchema]
    skipped_files: list[RunSkippedFileSchema]
    # Access the agent reported it needed and did not have.
    access_needs: list[RunAccessNeedSchema]
    # The sandbox environment the run used, and the programs its image lacked.
    environment: str
    missing_commands: list[str]
    # A shell line ran a program the image lacks. The shell didn't say which.
    shell_command_missing: bool


class RunListQuery(Schema):
    q: str = Field("", max_length=200)
    status: list[Run.Status] = []
    job_id: int | None = None
    repository_id: int | None = None
    period: Period | None = None
    sort: RunSort = "newest"
    page: int = Field(1, ge=1)
    page_size: int = Field(25, ge=1, le=100)


class RunPageSchema(Schema):
    items: list[RunSchema]
    count: int
    page: int
    page_size: int
    status_counts: dict[Run.Status, int]


class RunInProgressSchema(Schema):
    detail: str
    # The run that has not finished yet, so the client can follow it.
    run_id: int


class FixOptionSchema(Schema):
    position: int
    place: str
    body: str
    existing_run_id: int | None
    retryable: bool


class FindingSchema(Schema):
    findings: list[FixOptionSchema]
    number: int
    head_sha: str
    # Both empty when SecondShift's default instructions do the fixing.
    skill: str
    skill_url: str
    # The review job's setup, which runs on the pull request's code first.
    setup: list[str]
    model: str
    token_budget: int
    max_spend_cents: int | None
    existing_run_id: int | None
    retry_instructions: str = ""


class FixRequestSchema(Schema):
    positions: list[int] | None = Field(default=None, min_length=1, max_length=20)
    retry_run_id: int | None = Field(default=None, gt=0)
    instructions: str = Field(default="", max_length=2000)


class RunAgainSchema(Schema):
    # Reuse the key when retrying after a lost response.
    idempotency_key: str = Field(
        min_length=1, max_length=120, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$"
    )


class TaskSubmissionSchema(Schema):
    task_id: int
    run: RunSchema
    started: bool


class ScheduleSkillSchema(Schema):
    """The job the schedule dialog built for a skill someone tried."""

    name: str = Field(min_length=1, max_length=200)
    # Five-field cron, or none for a job that runs only when someone starts it.
    schedule: str | None = Field(default=None, min_length=1, max_length=100)
    timezone: str = Field(default="UTC", min_length=1, max_length=100)
    notify: list[str] = Field(default_factory=list, max_length=20)
    open_pull_request: bool = False
    open_issues: bool = False


class ScheduledSkillSchema(Schema):
    number: int
    url: str


class RunnerEnvironmentSchema(Schema):
    name: str
    # The image with a short digest. Empty until the runner lists its images.
    image: str
    # The variable that sets it on the runner.
    env: str
    default: bool


class RunnerSettingsSchema(Schema):
    """One runner on the settings page, for the people who run the server."""

    name: str
    state: str
    health: str
    tone: Tone
    running: int
    max_sessions: int | None
    environments: list[RunnerEnvironmentSchema] | None
    agents: bool | None
    # How it isolates sandboxes, in words.
    sandbox: str
    key_fingerprint: str
