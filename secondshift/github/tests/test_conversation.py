from unittest.mock import Mock

import httpx
import pytest

from secondshift.github import conversation
from secondshift.github.errors import GitHubError, GitHubRateLimited

COMMENT = {
    "id": 5,
    "user": {"login": "ada", "type": "User"},
    "author_association": "MEMBER",
    "body": "Looks wrong",
    "created_at": "2026-12-21T10:00:00Z",
    "updated_at": "2026-12-21T10:00:00Z",
    "reactions": {"+1": 0, "-1": 1, "heart": 2},
}


def test_line_comments_keep_their_place(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = {
        **COMMENT,
        "path": "src/a.py",
        "line": None,
        "original_line": 12,
        "side": "RIGHT",
        "in_reply_to_id": 4,
    }
    paginated = Mock(return_value=[payload])
    monkeypatch.setattr(conversation, "paginated", paginated)

    [comment] = conversation.line_comments("token", "owner/project", 7)

    assert (comment.line, comment.original_line, comment.reply_to) == (None, 12, 4)
    assert (comment.votes_up, comment.votes_down) == (0, 1)
    assert paginated.call_args.args[0].endswith("/pulls/7/comments")


def test_votes_leave_out_other_reactions(monkeypatch: pytest.MonkeyPatch) -> None:
    stamp = "2026-12-21T11:00:00Z"
    paginated = Mock(
        return_value=[
            {"user": {"login": "ada"}, "content": content, "created_at": stamp}
            for content in ("-1", "heart")
        ]
    )
    monkeypatch.setattr(conversation, "paginated", paginated)
    comment = conversation.Comment.model_validate(COMMENT)

    [vote] = conversation.votes("token", "owner/project", comment)

    assert vote.content == "-1"
    assert paginated.call_args.args[0].endswith("/issues/comments/5/reactions")


def test_a_comment_nobody_voted_on_costs_no_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(conversation, "paginated", Mock(side_effect=AssertionError))
    comment = conversation.Comment.model_validate({**COMMENT, "reactions": {}})
    assert conversation.votes("token", "owner/project", comment) == []


@pytest.mark.parametrize(
    ("status", "permission", "expected"),
    [
        (200, "admin", True),
        (200, "write", True),
        (200, "read", False),
        (200, "none", False),
        (404, "", False),
    ],
)
def test_only_people_who_can_push_can_write(
    status: int, permission: str, expected: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    send = Mock(return_value=httpx.Response(status, json={"permission": permission}))
    monkeypatch.setattr(conversation, "send", send)
    assert conversation.can_write("token", "owner/project", "ada") is expected


@pytest.mark.parametrize(
    ("message", "error"),
    [("Forbidden", GitHubError), ("API rate limit exceeded", GitHubRateLimited)],
)
def test_an_unknown_permission_is_an_error(
    message: str, error: type[GitHubError], monkeypatch: pytest.MonkeyPatch
) -> None:
    response = httpx.Response(403, json={"message": message})
    monkeypatch.setattr(conversation, "send", Mock(return_value=response))
    with pytest.raises(error):
        conversation.can_write("token", "owner/project", "ada")
