"""Read what people wrote on a pull request through the REST API."""

from datetime import datetime
from typing import Annotated, Any
from urllib.parse import quote

from pydantic import AliasPath, AwareDatetime, BaseModel, Field, ValidationError

from secondshift.github.errors import GitHubError, GitHubRateLimited
from secondshift.github.rest import (
    GITHUB_API_URL,
    RATE_LIMITED,
    paginated,
    parsed,
    rate_limited,
    reason,
    send,
)

TOO_MANY = "The pull request has too many comments to read."
WRITE_PERMISSIONS = {"admin", "write"}
# How GitHub names a thumbs up and a thumbs down.
VOTES = ("+1", "-1")
BOT_TYPE = "Bot"

VoteCount = Annotated[int, Field(ge=0)]


class Account(BaseModel):
    login: str
    type: str = ""

    @property
    def bot(self) -> bool:
        """Whether it is a GitHub App. Only GitHub sets this."""
        return self.type == BOT_TYPE


class Comment(BaseModel):
    """A comment on the pull request itself."""

    id: int
    # None once the account is deleted.
    user: Account | None = None
    association: str = Field(default="", validation_alias="author_association")
    body: str | None = None
    created_at: AwareDatetime
    updated_at: AwareDatetime
    votes_up: VoteCount = Field(
        default=0, validation_alias=AliasPath("reactions", "+1")
    )
    votes_down: VoteCount = Field(
        default=0, validation_alias=AliasPath("reactions", "-1")
    )


class LineComment(Comment):
    """A comment on a changed file. Replies name the thread's first comment."""

    path: str
    # None once later commits changed the line.
    line: int | None = None
    original_line: int | None = None
    # LEFT is the version before the change.
    side: str | None = None
    # "file" for a comment on the whole file, which never has a line.
    subject: str = Field(default="line", validation_alias="subject_type")
    reply_to: int | None = Field(default=None, validation_alias="in_reply_to_id")


class Review(BaseModel):
    """What someone wrote when they approved, or asked for changes."""

    user: Account | None = None
    association: str = Field(default="", validation_alias="author_association")
    body: str | None = None
    state: str
    # Missing while its author has not sent it yet.
    submitted_at: AwareDatetime | None = None


class Vote(BaseModel):
    user: Account | None = None
    content: str
    created_at: datetime


def listing[Item: BaseModel](
    model: type[Item], token: str, full_name: str, path: str
) -> list[Item]:
    items: list[Any] = paginated(
        f"{GITHUB_API_URL}/repos/{full_name}/{path}", token, None, TOO_MANY
    )
    try:
        return [model.model_validate(item) for item in items]
    except ValidationError:
        raise GitHubError("GitHub returned an invalid comment.") from None


def comments(token: str, full_name: str, number: int) -> list[Comment]:
    return listing(Comment, token, full_name, f"issues/{number}/comments")


def line_comments(token: str, full_name: str, number: int) -> list[LineComment]:
    return listing(LineComment, token, full_name, f"pulls/{number}/comments")


def reviews(token: str, full_name: str, number: int) -> list[Review]:
    return listing(Review, token, full_name, f"pulls/{number}/reviews")


def votes(token: str, full_name: str, comment: Comment) -> list[Vote]:
    """Each thumbs up and down on the comment."""
    if not comment.votes_up and not comment.votes_down:
        return []
    area = "pulls" if isinstance(comment, LineComment) else "issues"
    path = f"{area}/comments/{comment.id}/reactions"
    return [
        vote for vote in listing(Vote, token, full_name, path) if vote.content in VOTES
    ]


def can_write(token: str, full_name: str, login: str) -> bool:
    """Whether the person may push to the repository."""
    response = send(
        "GET",
        f"{GITHUB_API_URL}/repos/{full_name}/collaborators/"
        f"{quote(login, safe='')}/permission",
        token,
    )
    if rate_limited(response):
        raise GitHubRateLimited(RATE_LIMITED)
    if response.status_code == 404:
        return False
    payload = parsed(response)
    if response.status_code != 200 or not isinstance(payload, dict):
        raise GitHubError(f"GitHub did not say who can write here: {reason(response)}")
    return payload.get("permission") in WRITE_PERMISSIONS
