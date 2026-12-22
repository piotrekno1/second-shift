from unittest.mock import Mock

import httpx
import pytest

from secondshift.github import issues
from secondshift.github.errors import GitHubError

URL = "https://github.com/owner/project/issues/12"


def reply(status: int, payload: object) -> httpx.Response:
    return httpx.Response(status, json=payload)


def test_an_issue_opens(monkeypatch: pytest.MonkeyPatch) -> None:
    send = Mock(return_value=reply(201, {"number": 12, "html_url": URL}))
    monkeypatch.setattr(issues, "send", send)
    opened = issues.open_issue("token", "owner/project", "Flaky test", "Details", [])
    assert opened == issues.Issue(12, URL)
    assert send.call_args.args[:2] == (
        "POST",
        "https://api.github.com/repos/owner/project/issues",
    )
    assert send.call_args.kwargs["json"] == {"title": "Flaky test", "body": "Details"}


def test_a_refused_issue_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        issues,
        "send",
        Mock(return_value=reply(403, {"message": "Resource not accessible"})),
    )
    with pytest.raises(GitHubError, match="Resource not accessible"):
        issues.open_issue("token", "owner/project", "Flaky test", "Details", [])


def test_a_search_finds_open_and_closed_issues(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    send = Mock(
        return_value=reply(
            200,
            {
                "items": [
                    {"number": 3, "html_url": URL, "title": "Flaky", "state": "closed"},
                    {"title": "No number"},
                ]
            },
        )
    )
    monkeypatch.setattr(issues, "send", send)
    found = issues.search_issues("token", "owner/project", "flaky test")
    assert found == [issues.FoundIssue(3, "Flaky", "closed", URL)]
    assert send.call_args.kwargs["params"]["q"] == (
        "repo:owner/project is:issue flaky test"
    )


def test_a_search_cannot_leave_the_repository(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    send = Mock(return_value=reply(200, {"items": []}))
    monkeypatch.setattr(issues, "send", send)
    issues.search_issues("token", "owner/project", 'leak OR repo:other/x "is:pr"')
    assert send.call_args.kwargs["params"]["q"] == (
        "repo:owner/project is:issue leak or repo other/x is pr"
    )


def test_a_refused_search_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        issues, "send", Mock(return_value=reply(403, {"message": "Forbidden"}))
    )
    with pytest.raises(GitHubError, match="Forbidden"):
        issues.search_issues("token", "owner/project", "flaky")


def test_labels_are_sent_when_given(monkeypatch: pytest.MonkeyPatch) -> None:
    send = Mock(return_value=reply(201, {"number": 12, "html_url": URL}))
    monkeypatch.setattr(issues, "send", send)
    issues.open_issue("token", "owner/project", "Flaky test", "", ["triage", "ci"])
    assert send.call_args.kwargs["json"]["labels"] == ["triage", "ci"]


MARKER = "<!-- review by job 5 -->"


def comment_by(login: str | None, comment_id: int, body: str) -> dict[str, object]:
    # GitHub names no user once the account is gone.
    user = {"login": login} if login else None
    return {"id": comment_id, "body": body, "user": user}


def test_only_the_accounts_own_comment_with_the_marker_is_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    comments = [
        # Anyone can copy the marker.
        comment_by("ada", 1, f"{MARKER}\nMine now"),
        comment_by(None, 2, f"{MARKER}\nGone"),
        comment_by("acme[bot]", 3, "<!-- review by job 51 -->\nAnother job"),
        # A report can quote another job's marker.
        comment_by("acme[bot]", 4, f"<!-- review by job 6 -->\n{MARKER}"),
        comment_by("acme[bot]", 5, f"{MARKER}\nThe review"),
    ]
    monkeypatch.setattr(issues, "paginated", Mock(return_value=comments))

    def found(login: str) -> int | None:
        return issues.own_comment("token", "owner/project", 7, login, MARKER)

    assert found("acme[bot]") == 5
    assert found("ada") == 1
    assert found("grace") is None


def test_a_comment_is_edited_in_place(monkeypatch: pytest.MonkeyPatch) -> None:
    send = Mock(return_value=reply(200, {"html_url": URL}))
    monkeypatch.setattr(issues, "send", send)

    assert issues.edit_comment("token", "owner/project", 5, "New") == URL
    assert send.call_args.args[:2] == (
        "PATCH",
        "https://api.github.com/repos/owner/project/issues/comments/5",
    )
    assert send.call_args.kwargs["json"] == {"body": "New"}


def test_a_refused_edit_says_why(monkeypatch: pytest.MonkeyPatch) -> None:
    refused = reply(403, {"message": "Resource not accessible"})
    monkeypatch.setattr(issues, "send", Mock(return_value=refused))

    with pytest.raises(GitHubError, match="Resource not accessible"):
        issues.edit_comment("token", "owner/project", 5, "New")
