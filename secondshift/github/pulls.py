"""Open draft pull requests and read them through the REST API."""

import logging
from typing import Any

from pydantic import AliasPath, AwareDatetime, BaseModel, Field, ValidationError

from secondshift.github.errors import GitHubError, GitHubRateLimited
from secondshift.github.rest import (
    GITHUB_API_URL,
    MAX_PAGES,
    PAGE_SIZE,
    RATE_LIMITED,
    parsed,
    rate_limited,
    reason,
    send,
)
from secondshift.github.webhooks import GitHubPullRequest

logger = logging.getLogger(__name__)

# GitHub refuses a longer description.
MAX_BODY_CHARS = 60_000

READ_HINT = "The GitHub App or token needs read access to Pull requests."


def open_draft(
    token: str, full_name: str, title: str, head: str, base: str, body: str
) -> dict[str, Any]:
    """Open the draft, or find the one an earlier attempt opened."""
    url = f"{GITHUB_API_URL}/repos/{full_name}/pulls"
    created = send(
        "POST",
        url,
        token,
        json={
            "title": title,
            "head": head,
            "base": base,
            "body": body[:MAX_BODY_CHARS],
            "draft": True,
        },
    )
    if created.status_code == 201:
        return checked(parsed(created))
    owner = full_name.split("/", 1)[0]
    existing = send(
        "GET", url, token, params={"head": f"{owner}:{head}", "state": "all"}
    )
    found = parsed(existing) if existing.status_code == 200 else []
    if isinstance(found, list) and found:
        return checked(found[0])
    raise GitHubError(f"GitHub did not open the pull request: {reason(created)}")


def read_pull_request(token: str, full_name: str, number: int) -> GitHubPullRequest:
    response = send("GET", f"{GITHUB_API_URL}/repos/{full_name}/pulls/{number}", token)
    if response.status_code != 200:
        raise GitHubError(f"GitHub could not read the pull request: {reason(response)}")
    try:
        return GitHubPullRequest.model_validate(parsed(response))
    except ValidationError:
        raise GitHubError("GitHub returned an invalid pull request.") from None


def open_pull_requests(
    token: str, full_name: str, branch: str
) -> dict[int, GitHubPullRequest]:
    """The open pull requests into the branch, by number."""
    found: dict[int, GitHubPullRequest] = {}
    for page in range(1, MAX_PAGES + 1):
        response = send(
            "GET",
            f"{GITHUB_API_URL}/repos/{full_name}/pulls",
            token,
            params={
                "state": "open",
                "base": branch,
                "per_page": PAGE_SIZE,
                "page": page,
            },
        )
        if rate_limited(response):
            raise GitHubRateLimited(RATE_LIMITED)
        if response.status_code in {403, 404}:
            raise GitHubError(READ_HINT)
        listed = parsed(response)
        if response.status_code != 200 or not isinstance(listed, list):
            raise GitHubError(reason(response))
        for item in listed:
            try:
                found[item["number"]] = GitHubPullRequest.model_validate(item)
            except (KeyError, TypeError, ValidationError):
                # One odd entry must not hide the others.
                logger.warning("skipped an unreadable pull request of %s", full_name)
        if len(listed) < PAGE_SIZE:
            return found
    # A cut listing would make the missing ones look closed.
    raise GitHubError("This repository has too many open pull requests to list.")


def checked(payload: object) -> dict[str, Any]:
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("html_url"), str)
        or not isinstance(payload.get("number"), int)
    ):
        raise GitHubError("GitHub returned an invalid pull request.")
    return payload


class EarlierPullRequest(BaseModel):
    """A pull request found by its branch, open or not."""

    number: int
    html_url: str
    base_branch: str = Field(validation_alias=AliasPath("base", "ref"))
    created_at: AwareDatetime


def pull_requests_for_head(
    token: str, full_name: str, head: str
) -> list[EarlierPullRequest]:
    """The branch's pull requests, newest first, closed and merged ones too."""
    owner = full_name.split("/", 1)[0]
    response = send(
        "GET",
        f"{GITHUB_API_URL}/repos/{full_name}/pulls",
        token,
        params={"head": f"{owner}:{head}", "state": "all"},
    )
    found = parsed(response)
    if response.status_code != 200 or not isinstance(found, list):
        raise GitHubError(
            f"GitHub could not find the earlier pull request: {reason(response)}"
        )
    try:
        return [EarlierPullRequest.model_validate(item) for item in found]
    except ValidationError:
        raise GitHubError("GitHub returned an invalid pull request.") from None
