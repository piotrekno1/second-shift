from unittest.mock import Mock

import httpx
import pytest

from secondshift.github import reviews
from secondshift.github.conversation import LineComment
from secondshift.github.errors import GitHubError
from secondshift.github.reviews import CommentsRefused, NewLineComment

COMMENTS = [
    NewLineComment("a.py", 3, "RIGHT", "Null here."),
    NewLineComment("b.py", 9, "LEFT", "Still needed.", start_line=7),
]


def post() -> None:
    reviews.post_review("token", "owner/project", 7, "b" * 40, COMMENTS)


def test_all_comments_go_out_as_one_review(monkeypatch: pytest.MonkeyPatch) -> None:
    send = Mock(return_value=httpx.Response(200, json={"id": 1}))
    monkeypatch.setattr(reviews, "send", send)

    post()

    assert send.call_args.args[1].endswith("/repos/owner/project/pulls/7/reviews")
    assert send.call_args.kwargs["json"] == {
        "commit_id": "b" * 40,
        "event": "COMMENT",
        "comments": [
            {"path": "a.py", "line": 3, "side": "RIGHT", "body": "Null here."},
            {
                "path": "b.py",
                "line": 9,
                "side": "LEFT",
                "body": "Still needed.",
                "start_line": 7,
                "start_side": "LEFT",
            },
        ],
    }


@pytest.mark.parametrize(("status", "refused"), [(422, True), (403, False)])
def test_refused_lines_are_told_apart_from_other_errors(
    status: int, refused: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    response = httpx.Response(status, json={"message": "No"})
    monkeypatch.setattr(reviews, "send", Mock(return_value=response))
    with pytest.raises(GitHubError) as raised:
        post()
    assert isinstance(raised.value, CommentsRefused) is refused


@pytest.mark.parametrize(
    ("login", "body", "expected"),
    [("bot", "<m> x", True), ("ada", "<m> x", False), ("bot", "x <m>", False)],
)
def test_only_this_accounts_marked_comment_counts(
    login: str, body: str, expected: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    comment = LineComment.model_validate(
        {
            "id": 1,
            "user": {"login": login},
            "body": body,
            "path": "a.py",
            "created_at": "2026-12-21T10:00:00Z",
            "updated_at": "2026-12-21T10:00:00Z",
        }
    )
    monkeypatch.setattr(reviews, "line_comments", lambda *args: [comment])
    found = reviews.has_own_line_comment("token", "owner/project", 7, "bot", "<m>")
    assert found is expected


def test_thread_replies_use_the_review_comment_endpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = "https://github.com/owner/project/pull/7#discussion_r43"
    send = Mock(return_value=httpx.Response(201, json={"html_url": url}))
    monkeypatch.setattr(reviews, "send", send)
    assert (
        reviews.reply_to_comment("token", "owner/project", 7, 42, "Draft ready") == url
    )
    assert send.call_args.args[1].endswith("/pulls/7/comments/42/replies")
    assert send.call_args.kwargs["json"] == {"body": "Draft ready"}
    send.return_value = httpx.Response(200, json={})
    reviews.edit_review_comment("token", "owner/project", 43, "Draft updated")
    assert send.call_args.args[:2] == (
        "PATCH",
        "https://api.github.com/repos/owner/project/pulls/comments/43",
    )


@pytest.mark.parametrize("status", [403, 404, 422])
def test_thread_reply_errors_can_be_retried(
    status: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        reviews,
        "send",
        Mock(return_value=httpx.Response(status, json={"message": "Refused"})),
    )
    with pytest.raises(GitHubError):
        reviews.reply_to_comment("token", "owner/project", 7, 42, "Draft ready")
    with pytest.raises(GitHubError):
        reviews.edit_review_comment("token", "owner/project", 43, "Draft ready")
