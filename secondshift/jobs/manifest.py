import hashlib
import json
import re
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Annotated, ClassVar, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from croniter import CroniterBadDateError, croniter
from django.conf import settings
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import ErrorDetails

from secondshift.github.identity import GITHUB_REPOSITORY_PATTERN
from secondshift.runner_protocol.environments import ENVIRONMENT_NAME_PATTERN
from secondshift.runner_protocol.sandbox import COMMIT_SHA_PATTERN
from secondshift.runner_protocol.sessions import (
    MAX_SETUP_COMMAND_CHARS,
    MAX_SETUP_COMMANDS,
)

# Issues one run may open. A weekly review should file a few, not dozens.
MAX_RUN_ISSUES = 10
CRON_FIELDS = 5


def schedule_problem(cron: str) -> str | None:
    """Why the scheduler can't run this cron expression, or None when it can.

    croniter reads a sixth field as seconds at the end, and DBOS reads it as
    seconds at the start. One schedule DBOS rejects blocks them all.
    """
    if len(cron.split()) != CRON_FIELDS or not croniter.is_valid(cron):
        return "schedule must be a valid five-field cron expression"
    try:
        croniter(cron).get_next()
    except CroniterBadDateError:
        return "schedule never comes round, such as on 31 February"
    return None


class TriggerKind(StrEnum):
    """Events a repository may ask to start a job. Never a URL or a secret."""

    WEBHOOK = "webhook"
    GITHUB_PULL_REQUEST = "github_pull_request"


class CapabilityManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    binding: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=120)
    tools: list[str] = Field(min_length=1)
    required: bool = True

    @field_validator("tools")
    @classmethod
    def validate_tools(cls, values: list[str]) -> list[str]:
        if any(not value.strip() for value in values):
            raise ValueError("tool names cannot be empty")
        if len(values) != len(set(values)):
            raise ValueError("tool names must be unique within a binding")
        return values


class RequirementsManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mcps: list[CapabilityManifest] = Field(default_factory=list)
    apis: list[CapabilityManifest] = Field(default_factory=list)


class NotificationManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    binding: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=120)
    required: bool = True


# A dotted path to a field in a JSON body, such as "status" or "labels.team".
FieldPath = Annotated[
    str,
    Field(pattern=r"^[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*$", max_length=200),
]
DURATION = re.compile(r"^(\d+)([mhd])$")
DURATION_UNITS = {"m": 60, "h": 3600, "d": 86400}
REPEAT_WINDOW_MAX_SECONDS = 7 * 86400


def duration_seconds(value: str) -> int:
    """Seconds in a duration such as "30m", "1h" or "2d"."""
    match = DURATION.match(value)
    if match is None:
        raise ValueError("must be a number followed by m, h or d, such as 1h")
    return int(match.group(1)) * DURATION_UNITS[match.group(2)]


# Used when a job sets repeat_key without repeat_window.
REPEAT_WINDOW_DEFAULT = "1h"


class WebhookManifest(BaseModel):
    """Which webhook requests start a run. Field names are the sender's."""

    model_config = ConfigDict(extra="forbid")

    # Skip a request when every listed field has the listed value.
    skip_when: dict[FieldPath, str | int | float | bool] = Field(default_factory=dict)
    # Requests with the same value in this field are the same event.
    repeat_key: FieldPath | None = None
    # How long after its run a repeat is still skipped.
    repeat_window: str | None = None

    @field_validator("repeat_window")
    @classmethod
    def validate_repeat_window(cls, value: str | None) -> str | None:
        if value is None:
            return value
        seconds = duration_seconds(value)
        if not 0 < seconds <= REPEAT_WINDOW_MAX_SECONDS:
            raise ValueError("must be between 1m and 7d")
        return value

    @property
    def window(self) -> str:
        """How long repeats are skipped, as written in the manifest."""
        return self.repeat_window or REPEAT_WINDOW_DEFAULT

    @model_validator(mode="after")
    def validate_window_has_key(self) -> Self:
        if self.repeat_window is not None and self.repeat_key is None:
            raise ValueError("repeat_window needs a repeat_key")
        return self


class SkillSourceManifest(BaseModel):
    """Another public GitHub repository that holds the job's skill.

    The job's `skill` is then a path in that repository. Only the skill's
    folder reaches the run, read-only at /skill.
    """

    model_config = ConfigDict(extra="forbid")

    repository: str = Field(pattern=rf"^{GITHUB_REPOSITORY_PATTERN}$", max_length=200)
    # A job pins a full commit SHA. A one-off task may name a branch or tag,
    # or leave it out for the default branch.
    ref: str | None = Field(default=None, min_length=1, max_length=200)

    @property
    def pinned(self) -> bool:
        return self.ref is not None and bool(re.fullmatch(COMMIT_SHA_PATTERN, self.ref))


IssueLabel = Annotated[
    str, Field(min_length=1, max_length=50, pattern=r"^\S(?:.*\S)?$")
]


class OpenIssuesManifest(BaseModel):
    """Where SecondShift opens the issues a job's agent proposes, and how many."""

    model_config = ConfigDict(extra="forbid")

    # Added to every issue. The agent cannot choose labels.
    labels: list[IssueLabel] = Field(default_factory=list, max_length=10)
    max: int = Field(default=MAX_RUN_ISSUES, ge=1, le=MAX_RUN_ISSUES)

    @field_validator("labels")
    @classmethod
    def distinct_labels(cls, value: list[str]) -> list[str]:
        if len({label.casefold() for label in value}) != len(value):
            raise ValueError("list each label once")
        return value


# In fix_with, SecondShift's own fixing instructions instead of a repository
# skill. A skill path always ends in SKILL.md, so the two can't be confused.
DEFAULT_FIXER = "default"


class PullRequestCommentManifest(BaseModel):
    """How a job's review is posted on its pull request."""

    model_config = ConfigDict(extra="forbid")

    # Also comment on the changed lines, not only on the pull request.
    inline: bool = False
    # What fixes a finding once someone asks: default, or a skill's path.
    fix_with: str | None = Field(default=None, min_length=1, max_length=500)

    @model_validator(mode="after")
    def check_fixer(self) -> Self:
        if self.fix_with:
            if not self.inline:
                raise ValueError("fix_with needs inline: true")
            if self.fix_with != DEFAULT_FIXER:
                JobManifest.validate_skill_path(self.fix_with)
        return self


class ApprovedIssuesManifest(BaseModel):
    """The issues a maintainer approved for the job, by label.

    The agent works on open issues with label. It may hand one back per run.
    SecondShift then comments on it, removes label and adds hand_back, only if
    the issue still has label.
    """

    model_config = ConfigDict(extra="forbid")

    label: IssueLabel
    # Added when the agent hands an issue back. Left out, nothing is added.
    hand_back: IssueLabel | None = None

    @model_validator(mode="after")
    def different_labels(self) -> "ApprovedIssuesManifest":
        if self.hand_back and self.hand_back.casefold() == self.label.casefold():
            raise ValueError("hand_back must differ from label")
        return self


SetupCommand = Annotated[str, Field(min_length=1, max_length=MAX_SETUP_COMMAND_CHARS)]


class JobManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    # A saved job runs only a skill someone reviewed, so its source is pinned.
    pinned_sources: ClassVar[bool] = True

    name: str = Field(min_length=1, max_length=200)
    skill: str = Field(min_length=1, max_length=500)
    # Where the skill comes from, when it is not in this repository.
    skill_source: SkillSourceManifest | None = None
    # Without a schedule, the job runs only when started with Run now.
    schedule: str | None = Field(default=None, min_length=1, max_length=100)
    timezone: str = "UTC"
    # How many of the job's own earlier reports each run starts with.
    history: int = Field(default=0, ge=0)
    # How many sub-agents one run may start. They share the run's limits.
    subagents: int = Field(default=0, ge=0)
    # How many runs of the job its triggers may have going at once.
    max_parallel_runs: int = Field(default=1, ge=1, le=20)
    # A sandbox environment the server defines, such as node. Only its name:
    # the server chooses the image. Left out, the job runs on the default.
    environment: str | None = Field(default=None, max_length=200)
    # Shell commands that install dependencies before the agent starts, such
    # as npm ci. They reach package registries only, and only if the server
    # allows setup. The agent itself never has network access.
    setup: list[SetupCommand] = Field(
        default_factory=list, max_length=MAX_SETUP_COMMANDS
    )
    requires: RequirementsManifest = Field(default_factory=RequirementsManifest)
    notify: list[NotificationManifest] = Field(default_factory=list)
    # Events that may start the job. An owner still turns each one on.
    triggers: list[TriggerKind] = Field(default_factory=list)
    webhook: WebhookManifest | None = None
    # Open a draft pull request with the agent's changes. An owner still
    # allows pull requests for the repository.
    open_pull_request: bool = False
    # Open the issues the agent proposes. true uses the defaults. An owner
    # still allows issues for the repository.
    open_issues: OpenIssuesManifest | None = None
    # The issues a maintainer approved for the job, by label. The agent may
    # hand one back to a person per run. An owner still allows issues for the
    # repository.
    approved_issues: ApprovedIssuesManifest | None = None
    # Post each review's report as one comment on the pull request that
    # started it, or with inline, also as comments on the changed lines. An
    # owner still allows comments for the repository.
    comment_on_pull_request: bool | PullRequestCommentManifest = False

    @property
    def comments_on_lines(self) -> bool:
        setting = self.comment_on_pull_request
        return isinstance(setting, PullRequestCommentManifest) and setting.inline

    @property
    def fix_skill_path(self) -> str:
        setting = self.comment_on_pull_request
        if isinstance(setting, PullRequestCommentManifest) and setting.fix_with:
            return setting.fix_with
        return ""

    @field_validator("open_issues", mode="before")
    @classmethod
    def open_issues_short_form(cls, value: object) -> object:
        if value is True:
            return {}
        if value is False:
            return None
        return value

    @field_validator("skill")
    @classmethod
    def validate_skill_path(cls, value: str) -> str:
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError("skill must be a repository-relative path")
        if path.name != "SKILL.md":
            raise ValueError("skill must point to a SKILL.md file")
        return value

    @field_validator("triggers")
    @classmethod
    def validate_triggers(cls, values: list[TriggerKind]) -> list[TriggerKind]:
        if len(values) != len(set(values)):
            raise ValueError("triggers must be unique within a job")
        return values

    @field_validator("history")
    @classmethod
    def validate_history(cls, value: int) -> int:
        if value > settings.JOB_HISTORY_MAX:
            raise ValueError(
                f"history cannot be above {settings.JOB_HISTORY_MAX} on this server"
            )
        return value

    @field_validator("subagents")
    @classmethod
    def validate_subagents(cls, value: int) -> int:
        if value > settings.RUN_SUBAGENTS_MAX:
            raise ValueError(
                f"subagents cannot be above {settings.RUN_SUBAGENTS_MAX} on this server"
            )
        return value

    @field_validator("environment")
    @classmethod
    def validate_environment(cls, value: str | None) -> str | None:
        if value is None:
            return value
        if re.search(r"[/:@.]", value):
            raise ValueError(
                "environment takes the name of an environment the server "
                "defines, such as node, not an image"
            )
        if not re.fullmatch(ENVIRONMENT_NAME_PATTERN, value):
            raise ValueError(
                "environment must start with a lowercase letter and use only "
                "lowercase letters, digits and underscores"
            )
        return value

    @field_validator("setup")
    @classmethod
    def validate_setup(cls, value: list[str]) -> list[str]:
        if any(not command.strip() or "\0" in command for command in value):
            raise ValueError("each setup command must be a non-empty shell command")
        return value

    @field_validator("schedule")
    @classmethod
    def validate_schedule(cls, value: str | None) -> str | None:
        if value is not None and (problem := schedule_problem(value)):
            raise ValueError(problem)
        return value
        # croniter reads a sixth field as seconds at the end, and DBOS reads it
        # as seconds at the start. One schedule DBOS rejects blocks them all.
        if len(value.split()) != CRON_FIELDS or not croniter.is_valid(value):
            raise ValueError("schedule must be a valid five-field cron expression")
        try:
            croniter(value).get_next()
        except CroniterBadDateError:
            raise ValueError(
                "schedule never comes round, such as on 31 February"
            ) from None
        return value

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as error:
            raise ValueError("timezone must be an IANA timezone") from error
        return value

    @model_validator(mode="after")
    def validate_skill_source(self) -> Self:
        if self.skill_source is None:
            return self
        if self.skill is None:
            raise ValueError("skill_source needs a skill path in that repository")
        if self.pinned_sources and not self.skill_source.pinned:
            raise ValueError(
                "skill_source.ref must be a full commit SHA, so a sync never "
                "runs a skill nobody reviewed"
            )
        return self

    @model_validator(mode="after")
    def validate_webhook_is_a_trigger(self) -> Self:
        if self.webhook is not None and TriggerKind.WEBHOOK not in self.triggers:
            raise ValueError("webhook settings need triggers: [webhook]")
        return self

    @model_validator(mode="after")
    def validate_comment_has_a_pull_request(self) -> Self:
        if (
            self.comment_on_pull_request
            and TriggerKind.GITHUB_PULL_REQUEST not in self.triggers
        ):
            raise ValueError(
                "comment_on_pull_request needs triggers: [github_pull_request]"
            )
        return self

    @model_validator(mode="after")
    def validate_unique_bindings(self) -> Self:
        bindings = [
            item.binding
            for item in [*self.requires.mcps, *self.requires.apis, *self.notify]
        ]
        if len(bindings) != len(set(bindings)):
            raise ValueError("bindings must be unique within a job")
        return self


class TaskManifest(JobManifest):
    """One-off work may supply instructions instead of a committed skill."""

    pinned_sources: ClassVar[bool] = False

    skill: str | None = Field(default=None, min_length=1, max_length=500)  # type: ignore[assignment]

    @field_validator("skill")
    @classmethod
    def validate_skill_path(cls, value: str | None) -> str | None:
        return JobManifest.validate_skill_path(value) if value is not None else None

    @field_validator("setup")
    @classmethod
    def validate_no_setup(cls, value: list[str]) -> list[str]:
        # Setup gets network access because only merged configuration names
        # it. A submitted task comes from a client, so it gets none.
        if value:
            raise ValueError(
                "setup is only for jobs in .secondshift.yaml, not submitted tasks"
            )
        return value


class RepositoryManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = 1
    jobs: dict[str, JobManifest]

    @field_validator("version")
    @classmethod
    def validate_version(cls, value: int) -> int:
        if value != 1:
            raise ValueError("only manifest version 1 is supported")
        return value


def load_manifest(path: Path) -> RepositoryManifest:
    return parse_manifest(path.read_text())


def parse_manifest(text: str) -> RepositoryManifest:
    raw = yaml.safe_load(text)
    if not isinstance(raw, dict):
        raise ManifestError("The file must be a mapping.")
    try:
        return RepositoryManifest.model_validate(raw)
    except ValidationError as error:
        raise ManifestError(describe_errors(error)) from error


class ManifestError(ValueError):
    """A manifest problem, worded for the person who wrote the file."""


def describe_errors(error: ValidationError) -> str:
    unknown = [
        field_path(item) for item in error.errors() if item["type"] == "extra_forbidden"
    ]
    problems = [
        describe_error(item)
        for item in error.errors()
        if item["type"] != "extra_forbidden"
    ]
    if unknown:
        label = "Unknown field" if len(unknown) == 1 else "Unknown fields"
        problems.append(
            f"{label}: {', '.join(unknown)}. Check the spelling, or update "
            "SecondShift if the file was written for a newer version."
        )
    return " ".join(problems)


def describe_error(item: ErrorDetails) -> str:
    path = field_path(item)
    if item["type"] == "missing":
        return f"{path} is required."
    message = item["msg"].removeprefix("Value error, ").rstrip(".")
    message = message[:1].lower() + message[1:]
    return f"{path}: {message}." if path else f"{message[:1].upper()}{message[1:]}."


def field_path(item: ErrorDetails) -> str:
    return ".".join(str(part) for part in item["loc"])


def skill_key(job: JobManifest) -> str:
    """Names the job's skill file among those a sync reads."""
    if source := job.skill_source:
        return f"{source.repository}@{source.ref}:{job.skill}"
    return job.skill


def manifest_hash(job: JobManifest) -> str:
    data = job.model_dump()
    if isinstance(data["comment_on_pull_request"], dict) and not job.fix_skill_path:
        del data["comment_on_pull_request"]["fix_with"]
    if data["skill_source"] is None:
        # Jobs written before skill sources keep the hash they had.
        del data["skill_source"]
    if data["environment"] is None:
        # Jobs written before environments keep the hash they had.
        del data["environment"]
    if not data["setup"]:
        # Jobs written before setup keep the hash they had.
        del data["setup"]
    canonical = json.dumps(data, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()
