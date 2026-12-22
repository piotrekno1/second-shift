"""Open draft pull requests and read them through the REST API."""

from typing import Any

from pydantic import ValidationError

from secondshift.github.errors import GitHubError
from secondshift.github.rest import GITHUB_API_URL, parsed, reason, send
from secondshift.github.webhooks import GitHubPullRequest

# GitHub refuses a longer description.
MAX_BODY_CHARS = 60_000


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


def checked(payload: object) -> dict[str, Any]:
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("html_url"), str)
        or not isinstance(payload.get("number"), int)
    ):
        raise GitHubError("GitHub returned an invalid pull request.")
    return payload
