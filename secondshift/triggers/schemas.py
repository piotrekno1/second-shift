from datetime import datetime
from typing import Annotated

from ninja import Schema
from pydantic import AliasPath, BaseModel, Field

from secondshift.jobs.manifest import TriggerKind
from secondshift.triggers.models import TriggerEvent


class TriggerEventSchema(Schema):
    id: int
    outcome: TriggerEvent.Outcome
    reason: str
    run_id: int | None
    received_at: datetime
    # Requests with the same outcome and reason share one row.
    # received_at is the newest of them.
    count: int = 1


class TriggerSchema(Schema):
    kind: TriggerKind
    # The repository's configuration names this trigger.
    declared: bool
    # Someone turned it on at least once.
    set_up: bool
    enabled: bool
    url: str | None
    secret_rotated_at: datetime | None
    events: list[TriggerEventSchema]
    # The cap that applies, the owner's own value if set, and the server's.
    runs_per_hour: int
    custom_runs_per_hour: int | None
    default_runs_per_hour: int
    max_runs_per_hour: int
    # From the repository's webhook settings. repeat_window includes the default.
    skip_when: dict[str, str | int | float | bool]
    repeat_key: str | None
    repeat_window: str | None


class TriggerChangeSchema(Schema):
    trigger: TriggerSchema
    # Only right after it was created or rotated. Never returned again.
    secret: str | None


class TriggerEnabledSchema(Schema):
    enabled: bool


class TriggerLimitSchema(Schema):
    # Empty goes back to the server default.
    runs_per_hour: int | None = Field(default=None, ge=1)


class TriggerReceivedSchema(Schema):
    detail: str
    run_id: int | None = None


class GitHubWebhookReceivedSchema(Schema):
    detail: str
    run_ids: list[int] = Field(default_factory=list)


GitHubId = Annotated[int, Field(gt=0, strict=True)]
GitHubCommit = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]


class GitHubPullRequestEvent(BaseModel):
    action: str
    installation_id: GitHubId = Field(validation_alias=AliasPath("installation", "id"))
    repository_id: GitHubId = Field(validation_alias=AliasPath("repository", "id"))
    sender: str = Field(validation_alias=AliasPath("sender", "login"))
    author: str = Field(validation_alias=AliasPath("pull_request", "user", "login"))
    number: GitHubId
    draft: bool = Field(
        validation_alias=AliasPath("pull_request", "draft"), strict=True
    )
    state: str = Field(validation_alias=AliasPath("pull_request", "state"))
    branch: str = Field(validation_alias=AliasPath("pull_request", "base", "ref"))
    base_repository: GitHubId = Field(
        validation_alias=AliasPath("pull_request", "base", "repo", "id")
    )
    head_repository: GitHubId | None = Field(
        default=None, validation_alias=AliasPath("pull_request", "head", "repo", "id")
    )
    base_sha: GitHubCommit = Field(
        validation_alias=AliasPath("pull_request", "base", "sha")
    )
    head_sha: GitHubCommit = Field(
        validation_alias=AliasPath("pull_request", "head", "sha")
    )
