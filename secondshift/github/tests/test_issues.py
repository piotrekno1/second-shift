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


def app_reply(comment_id: int, app_id: int | None, body: str) -> dict[str, object]:
    app = {"id": app_id} if app_id else None
    return {"id": comment_id, "body": body, "performed_via_github_app": app}


def test_only_the_apps_own_comment_with_the_marker_is_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    comments = [
        # A person or another App can copy the marker.
        app_reply(1, None, f"{MARKER}\nMine now"),
        app_reply(2, 99, f"{MARKER}\nAnother App"),
        app_reply(3, 42, "<!-- review by job 51 -->\nAnother job"),
        # A report can quote another job's marker.
        app_reply(4, 42, f"<!-- review by job 6 -->\n{MARKER}"),
        app_reply(5, 42, f"{MARKER}\nThe review"),
    ]
    monkeypatch.setattr(issues, "paginated", Mock(return_value=comments))

    assert issues.app_comment("token", "owner/project", 7, 42, MARKER) == 5
    assert issues.app_comment("token", "owner/project", 7, 43, MARKER) is None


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
