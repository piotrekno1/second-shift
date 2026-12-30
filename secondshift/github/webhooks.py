"""Authenticate GitHub App webhook deliveries and read pull request events."""

import hmac
from collections.abc import Mapping
from typing import Annotated

from pydantic import AliasPath, AwareDatetime, BaseModel, Field, ValidationError

from secondshift.github.errors import GitHubError

EVENT_HEADER = "X-GitHub-Event"
SIGNATURE_HEADER = "X-Hub-Signature-256"
SIGNATURE_PREFIX = b"sha256="
PULL_REQUEST_EVENT = "pull_request"

GitHubId = Annotated[int, Field(gt=0, strict=True)]
GitHubCommit = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]


class InvalidWebhookSignature(GitHubError):
    """The request did not authenticate with the GitHub App webhook secret."""


class InvalidPullRequestEvent(GitHubError):
    """A signed pull request delivery did not match the event format."""


class GitHubPullRequest(BaseModel):
    """A pull request, as events and the REST API both describe it."""

    author: str = Field(validation_alias=AliasPath("user", "login"))
    draft: bool = Field(strict=True)
    title: str
    body: str | None = None
    state: str
    updated_at: AwareDatetime
    branch: str = Field(validation_alias=AliasPath("base", "ref"))
    base_repository: GitHubId = Field(validation_alias=AliasPath("base", "repo", "id"))
    head_repository: GitHubId | None = Field(
        default=None, validation_alias=AliasPath("head", "repo", "id")
    )
    base_sha: GitHubCommit = Field(validation_alias=AliasPath("base", "sha"))
    head_branch: str = Field(default="", validation_alias=AliasPath("head", "ref"))
    head_sha: GitHubCommit = Field(validation_alias=AliasPath("head", "sha"))


class GitHubPullRequestEvent(BaseModel):
    action: str
    installation_id: GitHubId = Field(validation_alias=AliasPath("installation", "id"))
    repository_id: GitHubId = Field(validation_alias=AliasPath("repository", "id"))
    sender: str = Field(validation_alias=AliasPath("sender", "login"))
    number: GitHubId
    pull_request: GitHubPullRequest


def valid_webhook_signature(given: str, body: bytes, secret: str) -> bool:
    if not secret or not given:
        return False
    digest = hmac.digest(secret.encode(), body, "sha256").hex().encode()
    return hmac.compare_digest(given.encode(), SIGNATURE_PREFIX + digest)


def parse_pull_request_webhook(
    headers: Mapping[str, str], body: bytes, *, secret: str
) -> GitHubPullRequestEvent | None:
    """Authenticate the raw delivery and return its PR event if it has one."""
    if not valid_webhook_signature(headers.get(SIGNATURE_HEADER, ""), body, secret):
        raise InvalidWebhookSignature("Invalid GitHub webhook signature.")
    if headers.get(EVENT_HEADER) != PULL_REQUEST_EVENT:
        return None
    try:
        return GitHubPullRequestEvent.model_validate_json(body)
    except ValidationError:
        raise InvalidPullRequestEvent("Invalid GitHub pull request event.") from None
