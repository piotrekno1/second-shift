from datetime import datetime

from ninja import Schema
from pydantic import Field

from secondshift.jobs.schemas import JobGrantStatus
from secondshift.repositories.models import Repository
from secondshift.repositories.status import ValidationStatus


class RepositorySchema(Schema):
    id: int
    full_name: str
    display_name: str
    default_branch: str
    enabled: bool
    job_count: int
    last_synced_at: datetime | None
    source_type: Repository.SourceType
    local_path: str | None
    revision: str
    # The GitHub source connection it syncs through. None for local folders.
    github_connection_id: int | None
    # A sync is waiting for the worker or running.
    syncing: bool


class LocalRepositoryCreateSchema(Schema):
    path: str = Field(min_length=1, max_length=1000)


class LocalRepositoryDirectorySchema(Schema):
    name: str
    path: str


class LocalRepositoryDirectoryListSchema(Schema):
    path: str
    parent: str | None
    directories: list[LocalRepositoryDirectorySchema]


class RepositoryEnabledSchema(Schema):
    enabled: bool


class RepositoryGitHubWritesSchema(Schema):
    allow: bool
    # Run CI on a draft pull request's first push.
    run_ci: bool = False


class RepositoryValidationSchema(Schema):
    status: ValidationStatus
    message: str
    current_revision: str | None
    synced_revision: str
    needs_sync: bool


class RepositoryJobSchema(Schema):
    id: int
    name: str
    skill_path: str
    cron: str
    timezone: str
    enabled: bool
    grant_status: JobGrantStatus
    removed_at: datetime | None


class RepositoryDetailSchema(RepositorySchema):
    config_path: str
    # The repository's choice, and whether this server syncs in the background.
    auto_sync: bool
    server_syncs: bool
    # GitHub repositories only. See RepositoryGitHubWritesSchema.
    allow_github_writes: bool
    pull_request_ci: bool
    validation: RepositoryValidationSchema
    jobs: list[RepositoryJobSchema]


class GitHubRepositoryCreateSchema(Schema):
    connection_id: int
    repository_id: int = Field(gt=0)
    branch: str = Field(default="", max_length=255)


class GitHubAvailableRepositorySchema(Schema):
    connection_id: int
    repository_id: int
    full_name: str
    default_branch: str


class GitHubAppCreateSchema(Schema):
    # Empty for the person's own account.
    organization: str = Field(default="", pattern=r"^[A-Za-z0-9-]{0,39}$")


class GitHubAppFormSchema(Schema):
    """What the browser posts to GitHub to propose the App."""

    url: str
    manifest: str


class GitHubAppStatusSchema(Schema):
    configured: bool
    error: str
    repositories: list[GitHubAvailableRepositorySchema]
