from django.conf import settings
from django.http import HttpRequest
from django.shortcuts import get_object_or_404
from django.utils import timezone
from ninja import Query, Router, Status
from ninja.errors import HttpError
from ninja.security import django_auth

from secondshift.connections.dao import connected_github_sources
from secondshift.github.app import configured
from secondshift.github.errors import GitHubError
from secondshift.jobs.dao import (
    disable_repository_jobs,
    enabled_repository_jobs,
    repository_job_count,
)
from secondshift.jobs.repository_sync import (
    add_github_repository,
    add_local_repository,
)
from secondshift.jobs.scheduling import restart_schedules
from secondshift.repositories.access import repository_for_request
from secondshift.repositories.dao import (
    active_repositories_with_job_counts,
    request_sync,
)
from secondshift.repositories.github.sync import (
    GitHubRepositoryExistsError,
    available_github_sources,
    repository_branches,
)
from secondshift.repositories.local import (
    LocalRepositoryError,
    local_directories,
)
from secondshift.repositories.schemas import (
    GitHubAppStatusSchema,
    GitHubAvailableRepositorySchema,
    GitHubRepositoryCreateSchema,
    LocalRepositoryCreateSchema,
    LocalRepositoryDirectoryListSchema,
    LocalRepositoryDirectorySchema,
    RepositoryDetailSchema,
    RepositoryEnabledSchema,
    RepositoryIssuesSchema,
    RepositoryPullRequestCommentsSchema,
    RepositoryPullRequestsSchema,
    RepositorySchema,
)
from secondshift.repositories.serialization import (
    serialize_repository,
    serialize_repository_detail,
    validate_repository,
)
from secondshift.repositories.status import ValidationStatus
from secondshift.workspaces.access import (
    Action,
    current_workspace,
    require,
)

router = Router(auth=django_auth, tags=["repositories"])


@router.get("/repositories", response=list[RepositorySchema], auth=django_auth)
def repositories(request: HttpRequest) -> list[RepositorySchema]:
    workspace = current_workspace(request)
    if not workspace:
        return []
    queryset = active_repositories_with_job_counts(workspace.pk)
    return [serialize_repository(request, item, item.job_count) for item in queryset]


@router.post("/repositories/local", response=RepositorySchema, auth=django_auth)
def create_local_repository(
    request: HttpRequest,
    payload: LocalRepositoryCreateSchema,
) -> RepositorySchema:
    if not settings.LOCAL_REPOSITORIES_ENABLED:
        raise HttpError(404, "Local repositories are disabled.")
    workspace = require(request, Action.ADD_LOCAL_REPOSITORIES)
    try:
        repository = add_local_repository(workspace, payload.path)
    except LocalRepositoryError as error:
        raise HttpError(422, str(error)) from error
    return serialize_repository(
        request, repository, repository_job_count(repository.pk)
    )


@router.get(
    "/repositories/local/directories",
    response=LocalRepositoryDirectoryListSchema,
    auth=django_auth,
)
def local_repository_directories(
    request: HttpRequest,
    path: str = Query(""),
) -> LocalRepositoryDirectoryListSchema:
    if not settings.LOCAL_REPOSITORIES_ENABLED:
        raise HttpError(404, "Local repositories are disabled.")
    require(request, Action.ADD_LOCAL_REPOSITORIES)
    try:
        candidate, parent, directories = local_directories(path)
    except LocalRepositoryError as error:
        raise HttpError(422, str(error)) from error
    return LocalRepositoryDirectoryListSchema(
        path=str(candidate),
        parent=str(parent) if parent else None,
        directories=[
            LocalRepositoryDirectorySchema(name=item.name, path=str(item))
            for item in directories
        ],
    )


@router.get("/repositories/github/available", response=GitHubAppStatusSchema)
def available_github_repositories(request: HttpRequest) -> GitHubAppStatusSchema:
    workspace = require(request, Action.ADD_GITHUB_REPOSITORIES)
    available, errors = available_github_sources(workspace)
    return GitHubAppStatusSchema(
        configured=configured(),
        error=" ".join(errors),
        repositories=[GitHubAvailableRepositorySchema(**item) for item in available],
    )


@router.get(
    "/repositories/github/{connection_id}/{repository_id}/branches", response=list[str]
)
def github_branches(
    request: HttpRequest, connection_id: int, repository_id: int
) -> list[str]:
    workspace = require(request, Action.ADD_GITHUB_REPOSITORIES)
    connection = get_object_or_404(
        connected_github_sources(workspace.pk), pk=connection_id
    )
    try:
        return repository_branches(connection, repository_id)
    except GitHubError as error:
        raise HttpError(422, str(error)) from error


@router.post("/repositories/github", response=RepositorySchema)
def create_github_repository(
    request: HttpRequest, payload: GitHubRepositoryCreateSchema
) -> RepositorySchema:
    workspace = require(request, Action.ADD_GITHUB_REPOSITORIES)
    connection = get_object_or_404(
        connected_github_sources(workspace.pk), pk=payload.connection_id
    )
    try:
        repository = add_github_repository(
            workspace, connection, payload.repository_id, payload.branch
        )
    except GitHubRepositoryExistsError as error:
        raise HttpError(409, str(error)) from error
    except GitHubError as error:
        raise HttpError(422, str(error)) from error
    return serialize_repository(
        request, repository, repository_job_count(repository.pk)
    )


@router.get(
    "/repositories/{repository_id}",
    response=RepositoryDetailSchema,
    auth=django_auth,
)
def repository_detail(
    request: HttpRequest,
    repository_id: int,
) -> RepositoryDetailSchema:
    repository = repository_for_request(request, repository_id)
    return serialize_repository_detail(request, repository)


@router.post(
    "/repositories/{repository_id}/resync",
    response=RepositoryDetailSchema,
    auth=django_auth,
)
def resync_repository(
    request: HttpRequest,
    repository_id: int,
) -> RepositoryDetailSchema:
    """Ask the worker to sync. The response shows the repository as syncing."""
    repository = repository_for_request(request, repository_id)
    require(request, Action.RESYNC_REPOSITORIES)
    request_sync(repository.pk)
    repository.refresh_from_db()
    return serialize_repository_detail(request, repository)


@router.post(
    "/repositories/{repository_id}/enabled",
    response=RepositoryDetailSchema,
    auth=django_auth,
)
def set_repository_enabled(
    request: HttpRequest,
    repository_id: int,
    payload: RepositoryEnabledSchema,
) -> RepositoryDetailSchema:
    repository = repository_for_request(request, repository_id)
    require(request, Action.CHANGE_REPOSITORY_STATE)
    if payload.enabled:
        validation = validate_repository(repository)
        if validation.status != ValidationStatus.VALID:
            raise HttpError(409, validation.message)
    turned_on = payload.enabled and not repository.enabled
    repository.enabled = payload.enabled
    repository.save(update_fields=["enabled", "updated_at"])
    if turned_on:
        restart_schedules(enabled_repository_jobs(repository))
    return serialize_repository_detail(request, repository)


@router.post(
    "/repositories/{repository_id}/auto-sync",
    response=RepositoryDetailSchema,
    auth=django_auth,
)
def set_repository_auto_sync(
    request: HttpRequest,
    repository_id: int,
    payload: RepositoryEnabledSchema,
) -> RepositoryDetailSchema:
    repository = repository_for_request(request, repository_id)
    require(request, Action.CHANGE_REPOSITORY_STATE)
    repository.auto_sync = payload.enabled
    repository.save(update_fields=["auto_sync", "updated_at"])
    return serialize_repository_detail(request, repository)


@router.post(
    "/repositories/{repository_id}/pull-requests",
    response=RepositoryDetailSchema,
    auth=django_auth,
)
def set_repository_pull_requests(
    request: HttpRequest,
    repository_id: int,
    payload: RepositoryPullRequestsSchema,
) -> RepositoryDetailSchema:
    """Let tasks open draft pull requests here, and choose whether CI runs."""
    repository = repository_for_request(request, repository_id)
    require(request, Action.ALLOW_PULL_REQUESTS)
    if payload.allow and not repository.is_github:
        raise HttpError(409, "Only GitHub repositories can receive pull requests.")
    repository.allow_pull_requests = payload.allow
    repository.pull_request_ci = payload.allow and payload.run_ci
    repository.save(
        update_fields=["allow_pull_requests", "pull_request_ci", "updated_at"]
    )
    return serialize_repository_detail(request, repository)


@router.post(
    "/repositories/{repository_id}/issues",
    response=RepositoryDetailSchema,
    auth=django_auth,
)
def set_repository_issues(
    request: HttpRequest,
    repository_id: int,
    payload: RepositoryIssuesSchema,
) -> RepositoryDetailSchema:
    """Let jobs open the issues their agent proposes."""
    repository = repository_for_request(request, repository_id)
    require(request, Action.ALLOW_ISSUES)
    if payload.allow and not repository.is_github:
        raise HttpError(409, "Only GitHub repositories can receive issues.")
    repository.allow_issues = payload.allow
    repository.save(update_fields=["allow_issues", "updated_at"])
    return serialize_repository_detail(request, repository)


@router.post(
    "/repositories/{repository_id}/pull-request-comments",
    response=RepositoryDetailSchema,
    auth=django_auth,
)
def set_repository_pull_request_comments(
    request: HttpRequest,
    repository_id: int,
    payload: RepositoryPullRequestCommentsSchema,
) -> RepositoryDetailSchema:
    """Let jobs post their review on the pull request it is about."""
    repository = repository_for_request(request, repository_id)
    require(request, Action.ALLOW_PULL_REQUEST_COMMENTS)
    if payload.allow and not repository.is_github:
        raise HttpError(409, "Only GitHub repositories have pull requests.")
    repository.allow_pull_request_comments = payload.allow
    repository.save(update_fields=["allow_pull_request_comments", "updated_at"])
    return serialize_repository_detail(request, repository)


@router.delete(
    "/repositories/{repository_id}",
    response={204: None},
    auth=django_auth,
)
def remove_repository(request: HttpRequest, repository_id: int) -> Status[None]:
    repository = repository_for_request(request, repository_id)
    require(request, Action.REMOVE_REPOSITORIES)
    repository.enabled = False
    repository.removed_at = timezone.now()
    repository.save(update_fields=["enabled", "removed_at", "updated_at"])
    disable_repository_jobs(repository)
    return Status(204, None)
