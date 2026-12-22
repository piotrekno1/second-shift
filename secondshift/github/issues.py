"""Open issues, comment on them and change their labels through the REST API."""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

from secondshift.github.errors import GitHubError
from secondshift.github.rest import GITHUB_API_URL, paginated, parsed, reason, send

# GitHub refuses a longer title or body.
MAX_TITLE_CHARS = 256
MAX_BODY_CHARS = 65_000


@dataclass(frozen=True)
class Issue:
    number: int
    url: str


def same_title(left: str, right: str) -> bool:
    return " ".join(left.split()).casefold() == " ".join(right.split()).casefold()


# Enough to spot a duplicate without filling the model's context.
MAX_FOUND_ISSUES = 10
# Upper-case words that GitHub search reads as operators.
SEARCH_OPERATORS = {"OR", "AND", "NOT"}


@dataclass(frozen=True)
class FoundIssue:
    number: int
    title: str
    state: str
    url: str


def search_words(text: str) -> str:
    """Plain words, so a search cannot add a qualifier such as repo: or an OR."""
    words = re.sub(r'[:"]', " ", text).split()
    return " ".join(
        word.lower() if word in SEARCH_OPERATORS else word for word in words
    )


def search_issues(token: str, full_name: str, text: str) -> list[FoundIssue]:
    """Open and closed issues in one repository that match the words."""
    response = send(
        "GET",
        f"{GITHUB_API_URL}/search/issues",
        token,
        params={
            "q": f"repo:{full_name} is:issue {search_words(text)}",
            "per_page": MAX_FOUND_ISSUES,
        },
    )
    if response.status_code != 200:
        raise GitHubError(f"GitHub could not search issues: {reason(response)}")
    payload = parsed(response)
    items = payload.get("items") if isinstance(payload, dict) else None
    return [
        FoundIssue(
            number=item["number"],
            title=str(item.get("title", "")),
            state=str(item.get("state", "")),
            url=str(item.get("html_url", "")),
        )
        for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict) and isinstance(item.get("number"), int)
    ][:MAX_FOUND_ISSUES]


def open_issue(
    token: str, full_name: str, title: str, body: str, labels: list[str]
) -> Issue:
    payload: dict[str, Any] = {
        "title": title[:MAX_TITLE_CHARS],
        "body": body[:MAX_BODY_CHARS],
    }
    if labels:
        payload["labels"] = labels
    created = send(
        "POST", f"{GITHUB_API_URL}/repos/{full_name}/issues", token, json=payload
    )
    if created.status_code != 201:
        raise GitHubError(f"GitHub did not open the issue: {reason(created)}")
    return checked(parsed(created))


@dataclass(frozen=True)
class IssueState:
    open: bool
    labels: tuple[str, ...]
    # Pull requests are issues too in this API.
    pull_request: bool


def issue_url(full_name: str, number: int) -> str:
    return f"{GITHUB_API_URL}/repos/{full_name}/issues/{number}"


def issue_state(token: str, full_name: str, number: int) -> IssueState | None:
    """Whether the issue is open and its labels, or None if there is no such issue."""
    response = send("GET", issue_url(full_name, number), token)
    if response.status_code in (404, 410):
        return None
    if response.status_code != 200:
        raise GitHubError(f"GitHub could not read the issue: {reason(response)}")
    payload = parsed(response)
    if not isinstance(payload, dict):
        raise GitHubError("GitHub returned an invalid issue.")
    items = payload.get("labels")
    labels = [
        str(item["name"])
        for item in (items if isinstance(items, list) else [])
        if isinstance(item, dict) and item.get("name")
    ]
    return IssueState(
        open=payload.get("state") == "open",
        labels=tuple(labels),
        pull_request="pull_request" in payload,
    )


def comment_on_issue(token: str, full_name: str, number: int, body: str) -> str:
    """The new comment's URL."""
    created = send(
        "POST",
        f"{issue_url(full_name, number)}/comments",
        token,
        json={"body": body[:MAX_BODY_CHARS]},
    )
    if created.status_code != 201:
        raise GitHubError(f"GitHub did not add the comment: {reason(created)}")
    return comment_url(created)


def comment_url(response: httpx.Response) -> str:
    payload = parsed(response)
    url = payload.get("html_url") if isinstance(payload, dict) else None
    if not isinstance(url, str):
        raise GitHubError("GitHub returned an invalid comment.")
    return url


def app_comment(
    token: str, full_name: str, number: int, app_id: int, marker: str
) -> int | None:
    """The ID of the App's own comment that starts with the marker, if any.

    Anyone can write the marker, so GitHub's word on which App posted the
    comment decides.
    """
    comments = paginated(
        f"{issue_url(full_name, number)}/comments",
        token,
        None,
        "The pull request has too many comments to look for an earlier one.",
    )
    for comment in comments:
        if not isinstance(comment, dict):
            continue
        app = comment.get("performed_via_github_app")
        if (
            isinstance(app, dict)
            and app.get("id") == app_id
            and str(comment.get("body") or "").startswith(marker)
            and isinstance(comment.get("id"), int)
        ):
            return comment["id"]
    return None


def edit_comment(token: str, full_name: str, comment_id: int, body: str) -> str:
    """Replace the comment's text. Returns its URL."""
    edited = send(
        "PATCH",
        f"{GITHUB_API_URL}/repos/{full_name}/issues/comments/{comment_id}",
        token,
        json={"body": body[:MAX_BODY_CHARS]},
    )
    if edited.status_code != 200:
        raise GitHubError(f"GitHub did not update the comment: {reason(edited)}")
    return comment_url(edited)


def same_body(left: str, right: str) -> bool:
    return left.replace("\r\n", "\n").strip() == right.replace("\r\n", "\n").strip()


def find_comment(
    token: str, full_name: str, number: int, body: str, since: datetime
) -> str | None:
    """The URL of a comment with this body, posted or edited since then.

    A comment GitHub stored whose reply was lost is found here, so a retry
    doesn't post it again.
    """
    stamp = since.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    comments = paginated(
        f"{issue_url(full_name, number)}/comments?since={stamp}",
        token,
        None,
        "The issue has too many comments to check for an earlier one.",
    )
    for comment in comments:
        if not isinstance(comment, dict):
            continue
        url = comment.get("html_url")
        text = comment.get("body")
        if (
            isinstance(url, str)
            and isinstance(text, str)
            and same_body(text, body[:MAX_BODY_CHARS])
        ):
            return url
    return None


def remove_issue_label(token: str, full_name: str, number: int, label: str) -> None:
    """Remove a label. A label the issue doesn't have is already gone."""
    response = send(
        "DELETE",
        f"{issue_url(full_name, number)}/labels/{quote(label, safe='')}",
        token,
    )
    if response.status_code not in (200, 204, 404):
        raise GitHubError(f"GitHub did not remove the label: {reason(response)}")


def add_issue_labels(
    token: str, full_name: str, number: int, labels: list[str]
) -> None:
    """Add labels. GitHub creates a label the repository doesn't have yet."""
    response = send(
        "POST", f"{issue_url(full_name, number)}/labels", token, json={"labels": labels}
    )
    if response.status_code != 200:
        raise GitHubError(f"GitHub did not add the labels: {reason(response)}")


def checked(payload: Any) -> Issue:
    if (
        not isinstance(payload, dict)
        or not isinstance(payload.get("html_url"), str)
        or not isinstance(payload.get("number"), int)
    ):
        raise GitHubError("GitHub returned an invalid issue.")
    return Issue(payload["number"], payload["html_url"])
