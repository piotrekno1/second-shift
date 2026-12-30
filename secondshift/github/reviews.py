"""Post a review with comments on changed lines through the REST API."""

from dataclasses import dataclass
from typing import Any

from secondshift.github.conversation import line_comments
from secondshift.github.errors import GitHubError
from secondshift.github.rest import GITHUB_API_URL, parsed, reason, send

# Comments without approving or asking for changes.
COMMENT_EVENT = "COMMENT"


class CommentsRefused(GitHubError):
    """GitHub took none of the comments, such as for a line outside the diff."""


@dataclass(frozen=True)
class NewLineComment:
    path: str
    line: int
    # LEFT is the version before the change, RIGHT the one after it.
    side: str
    body: str
    # The first line, when the comment is about several.
    start_line: int | None = None

    def payload(self) -> dict[str, Any]:
        payload = {
            "path": self.path,
            "line": self.line,
            "side": self.side,
            "body": self.body,
        }
        if self.start_line is not None:
            payload["start_line"] = self.start_line
            payload["start_side"] = self.side
        return payload


def post_review(
    token: str,
    full_name: str,
    number: int,
    commit_sha: str,
    comments: list[NewLineComment],
) -> None:
    """Post every comment as one review, so people get one notification.

    GitHub posts all of them or none. The review has no text of its own, which
    would be one more box on the pull request.
    """
    created = send(
        "POST",
        f"{GITHUB_API_URL}/repos/{full_name}/pulls/{number}/reviews",
        token,
        json={
            "commit_id": commit_sha,
            "event": COMMENT_EVENT,
            "comments": [comment.payload() for comment in comments],
        },
    )
    if created.status_code == 422:
        raise CommentsRefused(f"GitHub refused the line comments: {reason(created)}")
    if created.status_code != 200:
        raise GitHubError(f"GitHub did not add the line comments: {reason(created)}")


def has_own_line_comment(
    token: str, full_name: str, number: int, login: str, marker: str
) -> bool:
    """Whether this account already posted a line comment that starts with the marker."""
    return any(
        comment.user is not None
        and comment.user.login == login
        and (comment.body or "").startswith(marker)
        for comment in line_comments(token, full_name, number)
    )


def reply_to_comment(
    token: str, full_name: str, number: int, comment_id: int, body: str
) -> str:
    response = send(
        "POST",
        f"{GITHUB_API_URL}/repos/{full_name}/pulls/{number}/comments/{comment_id}/replies",
        token,
        json={"body": body},
    )
    if response.status_code != 201:
        raise GitHubError(f"GitHub did not add the reply: {reason(response)}")
    payload = parsed(response)
    if not isinstance(payload, dict) or not isinstance(payload.get("html_url"), str):
        raise GitHubError("GitHub returned an invalid reply.")
    return payload["html_url"]


def edit_review_comment(token: str, full_name: str, comment_id: int, body: str) -> None:
    response = send(
        "PATCH",
        f"{GITHUB_API_URL}/repos/{full_name}/pulls/comments/{comment_id}",
        token,
        json={"body": body},
    )
    if response.status_code != 200:
        raise GitHubError(f"GitHub did not update the reply: {reason(response)}")
