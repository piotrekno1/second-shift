"""Set commit statuses through the REST API. GitHub lists them with the checks."""

from dataclasses import dataclass
from enum import StrEnum

from secondshift.github.errors import GitHubError
from secondshift.github.rest import GITHUB_API_URL, reason, send

# GitHub refuses longer ones.
MAX_CONTEXT_CHARS = 255
MAX_DESCRIPTION_CHARS = 140


class StatusRefused(GitHubError):
    """GitHub took no status for this commit, such as one that no longer exists."""


class CommitState(StrEnum):
    PENDING = "pending"
    SUCCESS = "success"
    ERROR = "error"


@dataclass(frozen=True)
class CommitStatus:
    state: CommitState
    description: str
    # Where its Details link leads. Empty for no link.
    url: str = ""


def post_status(
    token: str, full_name: str, commit_sha: str, context: str, status: CommitStatus
) -> None:
    """Set the commit's status under this name. It replaces the one before it."""
    created = send(
        "POST",
        f"{GITHUB_API_URL}/repos/{full_name}/statuses/{commit_sha}",
        token,
        json={
            "state": status.state,
            "context": context[:MAX_CONTEXT_CHARS],
            "description": status.description[:MAX_DESCRIPTION_CHARS],
            **({"target_url": status.url} if status.url else {}),
        },
    )
    if created.status_code == 422:
        raise StatusRefused(f"GitHub refused the commit status: {reason(created)}")
    if created.status_code != 201:
        raise GitHubError(f"GitHub did not set the commit status: {reason(created)}")
