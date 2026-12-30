from unittest.mock import Mock

import httpx
import pytest

from secondshift.github import pulls
from secondshift.github.errors import GitHubError


def test_a_pull_request_is_read_with_its_latest_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = {
        "user": {"login": "contributor"},
        "draft": False,
        "state": "closed",
        "updated_at": "2026-12-21T10:00:00Z",
        "base": {"ref": "main", "repo": {"id": 1}, "sha": "a" * 40},
        # GitHub sends no repository once a fork is deleted.
        "head": {"ref": "fix", "repo": None, "sha": "b" * 40},
        "title": "Fix it",
        "body": None,
    }
    send = Mock(return_value=httpx.Response(200, json=payload))
    monkeypatch.setattr(pulls, "send", send)

    pull_request = pulls.read_pull_request("token", "owner/project", 7)

    assert (pull_request.state, pull_request.head_sha) == ("closed", "b" * 40)
    assert pull_request.head_repository is None
    assert send.call_args.args[:2] == (
        "GET",
        "https://api.github.com/repos/owner/project/pulls/7",
    )


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(404, json={"message": "Not Found"}),
        httpx.Response(200, json={"state": "open"}),
        httpx.Response(200, json=[]),
    ],
)
def test_an_unreadable_pull_request_fails(
    response: httpx.Response, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pulls, "send", Mock(return_value=response))

    with pytest.raises(GitHubError):
        pulls.read_pull_request("token", "owner/project", 7)


def test_a_branchs_pull_requests_are_found_open_or_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    listed = {
        "number": 8,
        "html_url": "https://github.com/owner/project/pull/8",
        "state": "closed",
        "base": {"ref": "main"},
        "created_at": "2026-12-30T10:00:00Z",
    }
    send = Mock(return_value=httpx.Response(200, json=[listed]))
    monkeypatch.setattr(pulls, "send", send)

    [found] = pulls.pull_requests_for_head("token", "owner/project", "fix")

    assert (found.number, found.base_branch) == (8, "main")
    assert send.call_args.kwargs["params"] == {"head": "owner:fix", "state": "all"}
    send.return_value = httpx.Response(200, json=[])
    assert pulls.pull_requests_for_head("token", "owner/project", "fix") == []


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(403, json={"message": "No"}),
        httpx.Response(200, json={}),
        httpx.Response(200, json=[{"number": 8}]),
    ],
)
def test_an_unreadable_listing_fails(
    response: httpx.Response, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pulls, "send", Mock(return_value=response))

    with pytest.raises(GitHubError):
        pulls.pull_requests_for_head("token", "owner/project", "fix")
