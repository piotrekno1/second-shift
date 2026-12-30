from datetime import datetime
from typing import Annotated, Any, Literal

from ninja import Schema
from pydantic import ConfigDict, Field, WithJsonSchema

from secondshift.connections.schemas import ConnectionSchema
from secondshift.gateway.schemas import SpendCeilingSchema, SpendEstimateSchema
from secondshift.jobs.capability_needs import CapabilityNeedStatus, NeedStatus
from secondshift.jobs.manifest import TriggerKind
from secondshift.jobs.models import CapabilityRequest, JobGrant
from secondshift.jobs.skill_needs import Origin
from secondshift.runner_protocol.agents import AgentBackend, Effort
from secondshift.runs.models import Run
from secondshift.runs.schemas import RunSchema
from secondshift.workspaces.schemas import LimitSchema


class AccessSchema(Schema):
    ok: bool
    scope: str | None
    text: str


# Ninja merges components by name across endpoints. Inline this enum so its
# generic model class name does not overwrite the run status component.
GrantStatus = Annotated[
    JobGrant.Status, WithJsonSchema({"type": "string", "enum": JobGrant.Status.values})
]


CapabilityGrantStatus = GrantStatus | Literal["unconfigured"]


class NeedJobSchema(Schema):
    job_id: int
    job_name: str
    repository: str
    capability_id: int
    required: bool
    grant_status: CapabilityGrantStatus
    # What this job asks for. The need lists what all its jobs ask for.
    requested_tools: list[str]
    access: AccessSchema | None = None


class CapabilityNeedSchema(Schema):
    binding: str
    kind: CapabilityRequest.Kind
    required: bool
    requested_tools: list[str]
    status: CapabilityNeedStatus
    detail: str
    connection: ConnectionSchema | None
    jobs: list[NeedJobSchema]


class FixedRuleSchema(Schema):
    type: Literal["fixed"]
    value: Any


class AllowedRuleSchema(Schema):
    type: Literal["allowed"]
    values: list[Any] = Field(min_length=1)


class MaximumRuleSchema(Schema):
    type: Literal["maximum"]
    value: int | float


class ForbiddenRuleSchema(Schema):
    type: Literal["forbidden"]


ToolRuleSchema = Annotated[
    FixedRuleSchema | AllowedRuleSchema | MaximumRuleSchema | ForbiddenRuleSchema,
    Field(discriminator="type"),
]
# Tool name, then top-level argument name, then the rule.
ToolRulesSchema = dict[str, dict[str, ToolRuleSchema]]


class ToolInputSchema(Schema):
    """A tool's top-level arguments, so the review screen can offer rules."""

    properties: dict[str, dict[str, Any]]
    required: list[str]


class CapabilitySchema(Schema):
    id: int
    binding: str
    kind: CapabilityRequest.Kind
    requested_tools: list[str]
    required: bool
    grant_status: CapabilityGrantStatus
    connection_id: int | None
    connection_name: str | None
    # External tools only: what the job could reach through this binding.
    access: AccessSchema | None
    # Requested tools that may change data on the service.
    tool_rules: ToolRulesSchema
    # External tools only: each requested tool's arguments on the connection.
    tool_inputs: dict[str, ToolInputSchema]


class LastRunSchema(Schema):
    id: int
    status: Run.Status
    # When it finished, or when it was created if it has not finished.
    at: datetime


JobGrantStatus = GrantStatus | Literal["not_required"]


class JobSchema(Schema):
    id: int
    execution_backend: AgentBackend
    execution_label: str
    execution_problem: str
    # Why the job's sandbox environment stops it from running, or empty.
    environment_problem: str
    name: str
    repository_id: int
    repository: str
    skill_path: str
    # Another public GitHub repository the skill comes from. Empty when the
    # skill is in the job's own repository.
    skill_repository: str
    cron: str
    timezone: str
    enabled: bool
    next_run_at: datetime | None
    # A scheduled time it missed while the subscription had no usage left. One
    # run makes up for it once usage is back.
    catch_up_for: datetime | None
    # When a sync stopped finding the job in the manifest. It cannot run then.
    removed_at: datetime | None
    requested_capabilities: int
    grant_status: JobGrantStatus
    capabilities: list[CapabilitySchema]
    last_run: LastRunSchema | None
    # Trigger kinds the configuration names, such as "webhook".
    triggers: list[TriggerKind]
    # The configuration asks to post each review on its pull request.
    comment_on_pull_request: bool
    # The most the next run can spend. None with nothing to run it.
    spend_ceiling: SpendCeilingSchema | None


class JobEnabledSchema(Schema):
    enabled: bool


class GrantDecisionSchema(Schema):
    decision: Literal["approved", "denied"]
    connection_id: int | None = None
    allowed_tools: list[str] | None = None
    # Left out keeps the current rules. An empty object removes them all.
    tool_rules: ToolRulesSchema | None = None


class OpenIssuesSchema(Schema):
    labels: list[str]
    max: int


class JobDetailSchema(JobSchema):
    # What the next run is likely to cost, from recent runs. None without them.
    spend_estimate: SpendEstimateSchema | None
    key: str
    config_hash: str
    history: int
    max_parallel_runs: int
    subagents: int
    # The sandbox environment the configuration names, or "default".
    environment: str
    # Commands that install dependencies before the agent starts.
    setup: list[str]
    # The configuration asks for a draft pull request with each run's changes.
    open_pull_request: bool
    # Posted reviews may also comment on the changed lines.
    comments_on_lines: bool
    # The configuration asks to open the issues each run proposes. None if not.
    open_issues: OpenIssuesSchema | None
    # The repository is on GitHub, and an owner lets its jobs write there.
    on_github: bool
    github_writes_allowed: bool
    repository_revision: str
    # The commit the skill is read from: the repository's, or the pinned
    # commit of the repository in skill_repository.
    skill_revision: str
    repository_enabled: bool
    # The skill file at the synced commit. Empty until the next sync.
    skill_text: str
    skill_truncated: bool
    # The skill on GitHub at the synced commit. Empty for local repositories.
    skill_url: str
    recent_runs: list[RunSchema]
    # What an owner chose for this job. Empty uses inherited_effort.
    effort: Effort
    # The effort set beside the workspace's model. Empty is the model's default.
    inherited_effort: Effort
    limits: list[LimitSchema]
    can_edit_limits: bool


class JobEffortSchema(Schema):
    effort: Effort


class SkillInspectionInput(Schema):
    model_config = ConfigDict(extra="forbid")

    # owner/name of a public GitHub repository.
    repository: str = Field(min_length=3, max_length=200)
    # The SKILL.md path in that repository.
    path: str = Field(min_length=1, max_length=500)
    # A branch, tag or full commit SHA. The default branch when left out.
    ref: str | None = Field(default=None, min_length=1, max_length=200)
    # The repository a task would run in, to check its connections' access.
    repository_id: int | None = Field(default=None, gt=0)


class SkillNeedSchema(Schema):
    binding: str
    server: str
    tools: list[str]
    origin: Origin = Field(
        description="Declared in allowed-tools or mentioned in the skill text."
    )
    status: NeedStatus
    detail: str


class SkillInspectionSchema(Schema):
    repository: str
    path: str
    commit_sha: str
    url: str
    name: str
    description: str
    file_count: int
    size_bytes: int
    # The SKILL.md text. It comes from someone else's repository, so treat it
    # as data and not as instructions.
    text: str
    text_truncated: bool
    needs: list[SkillNeedSchema]
