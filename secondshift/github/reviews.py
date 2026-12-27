"""Post a review with comments on changed lines through the REST API."""

from dataclasses import dataclass
from typing import Any

from secondshift.github.conversation import reviews
from secondshift.github.errors import GitHubError
from secondshift.github.rest import GITHUB_API_URL, reason, send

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
        several = (
            {"start_line": self.start_line, "start_side": self.side}
            if self.start_line is not None
            else {}
        )
        return {
            "path": self.path,
            "line": self.line,
            "side": self.side,
            "body": self.body,
            **several,
        }


def post_review(
    token: str,
    full_name: str,
    number: int,
    commit_sha: str,
    body: str,
    comments: list[NewLineComment],
) -> None:
    """Post every comment as one review, so people get one notification.

    GitHub posts all of them or none.
    """
    created = send(
        "POST",
        f"{GITHUB_API_URL}/repos/{full_name}/pulls/{number}/reviews",
        token,
        json={
            "commit_id": commit_sha,
            "event": COMMENT_EVENT,
            "body": body,
            "comments": [comment.payload() for comment in comments],
        },
    )
    if created.status_code == 422:
        raise CommentsRefused(f"GitHub refused the line comments: {reason(created)}")
    if created.status_code != 200:
        raise GitHubError(f"GitHub did not add the line comments: {reason(created)}")


def has_own_review(
    token: str, full_name: str, number: int, login: str, marker: str
) -> bool:
    """Whether this account already posted a review that starts with the marker."""
    return any(
        review.user is not None
        and review.user.login == login
        and (review.body or "").startswith(marker)
        for review in reviews(token, full_name, number)
    )
