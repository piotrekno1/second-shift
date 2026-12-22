"""Fetch GitHub source into the control plane's mirror. Tokens never leave it."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from secondshift.connections.dao import connected_github_sources
from secondshift.connections.github import can_check, connection_source
from secondshift.connections.models import Connection
from secondshift.github import credentials, repos
from secondshift.github.app import installation_repositories
from secondshift.github.errors import GitHubError
from secondshift.github.git import authenticated_git
from secondshift.github.identity import clone_url
from secondshift.repositories.dao import (
    lock_or_create_github_repository,
    lock_repository,
)
from secondshift.repositories.github.access import (
    GitHubAccess,
    connection_access,
    github_access,
)
from secondshift.repositories.mirrors import SYNCED_REF, locked_mirror
from secondshift.repositories.models import Repository
from secondshift.workspaces.models import Workspace


@dataclass(frozen=True)
class FetchedBranch:
    """The branch's newest commit, fetched into the mirror."""

    mirror: Path
    revision: str
    token: str

    def mark_synced(self) -> None:
        """Keep this commit's objects in the mirror."""
        authenticated_git(
            self.mirror, self.token, "update-ref", SYNCED_REF, self.revision
        )


@contextmanager
def fetched_branch(repository: Repository) -> Iterator[FetchedBranch]:
    """Fetch the branch and hold the mirror's lock until the caller is done.

    The fetch runs outside any database transaction.
    """
    access = github_access(repository)
    with locked_mirror(repository.pk) as mirror:
        authenticated_git(
            mirror,
            access.token,
            "fetch",
            "--no-tags",
            "--",
            access.clone_url,
            f"refs/heads/{repository.default_branch}",
        )
        revision = authenticated_git(mirror, access.token, "rev-parse", "FETCH_HEAD")
        yield FetchedBranch(mirror, revision, access.token)


def record_synced_revision(repository_id: int, revision: str) -> Repository | None:
    """Save a good sync of this commit. Call inside a transaction.

    None when the repository was removed during the sync. Its jobs stay as
    the removal left them.
    """
    locked = lock_repository(repository_id)
    if locked.removed_at is not None:
        return None
    locked.config_sha = revision
    locked.checked_sha = revision
    locked.last_sync_error = ""
    locked.retry_sync = False
    locked.save(
        update_fields=[
            "config_sha",
            "checked_sha",
            "last_sync_error",
            "retry_sync",
            "updated_at",
        ]
    )
    return locked


def fetch_github_commit(access: GitHubAccess, commit_sha: str, mirror: Path) -> None:
    """Fetch one commit by its SHA into the repository's mirror."""
    try:
        authenticated_git(
            mirror,
            access.token,
            "fetch",
            "--no-tags",
            "--",
            access.clone_url,
            commit_sha,
        )
    except GitHubError as error:
        raise GitHubError(
            f"The commit {commit_sha[:12]} is no longer available from GitHub."
        ) from error


class GitHubRepositoryExistsError(GitHubError):
    pass


def source_repositories(connection: Connection) -> list[dict]:
    """What a source connection can import, as GitHub lists it."""
    source = connection_source(connection)
    if isinstance(source, credentials.AppInstallation):
        return installation_repositories(source.app, source.installation_id)
    return repos.token_repositories(source.token)


def available_github_sources(
    workspace: Workspace,
) -> tuple[list[dict[str, object]], list[str]]:
    available = []
    errors = []
    for connection in connected_github_sources(workspace.pk):
        if not can_check(connection):
            continue
        try:
            repositories = source_repositories(connection)
        except GitHubError as error:
            errors.append(f"{connection.display_name}: {error}")
            continue
        for item in repositories:
            available.append(
                {
                    "connection_id": connection.pk,
                    "repository_id": item["id"],
                    "full_name": item["full_name"],
                    "default_branch": item["default_branch"],
                }
            )
    return available, errors


def save_attached_repository(
    workspace: Workspace,
    connection: Connection,
    repository_id: int,
    branch: str,
    metadata: dict,
) -> Repository:
    """The new or restored row, or the active one moved to another connection.

    Moving changes only how GitHub is reached. The branch, jobs, approvals and
    settings stay.
    """
    repository, created = lock_or_create_github_repository(
        workspace,
        metadata["full_name"],
        defaults={
            "source_type": Repository.SourceType.GITHUB,
            "github_connection": connection,
            "external_id": str(repository_id),
            "clone_url": clone_url(metadata["full_name"]),
            "default_branch": branch or metadata["default_branch"],
            "enabled": True,
        },
    )
    if created:
        return repository
    active = repository.removed_at is None
    if (
        not repository.is_github
        or repository.external_id != str(repository_id)
        or (active and repository.github_connection_id == connection.pk)
    ):
        raise GitHubRepositoryExistsError("This repository is already connected.")
    repository.github_connection = connection
    if active:
        repository.save(update_fields=["github_connection", "updated_at"])
        return repository
    repository.removed_at = None
    repository.enabled = True
    repository.default_branch = branch or metadata["default_branch"]
    repository.save()
    return repository


def repository_branches(connection: Connection, repository_id: int) -> list[str]:
    access = connection_access(connection, repository_id)
    return repos.branches(access.token, access.full_name)
