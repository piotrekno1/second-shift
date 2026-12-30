from unittest.mock import Mock

import httpx
import pytest

from secondshift.github import statuses
from secondshift.github.errors import GitHubError
from secondshift.github.statuses import CommitState, CommitStatus, StatusRefused


def post(status: CommitStatus) -> None:
    statuses.post_status("token", "owner/project", "b" * 40, "Review", status)


def test_a_status_is_set_on_the_commit(monkeypatch: pytest.MonkeyPatch) -> None:
    send = Mock(return_value=httpx.Response(201, json={"id": 1}))
    monkeypatch.setattr(statuses, "send", send)

    post(CommitStatus(CommitState.PENDING, "x" * 200, "https://example.com/runs/1"))
    post(CommitStatus(CommitState.SUCCESS, "Review posted"))

    first, second = send.call_args_list
    assert first.args[1].endswith(f"/repos/owner/project/statuses/{'b' * 40}")
    assert first.kwargs["json"] == {
        "state": "pending",
        "context": "Review",
        "description": "x" * 140,
        "target_url": "https://example.com/runs/1",
    }
    assert "target_url" not in second.kwargs["json"]


@pytest.mark.parametrize(("code", "one_commit"), [(422, True), (403, False)])
def test_a_refused_status_says_why(
    code: int, one_commit: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    refused = httpx.Response(code, json={"message": "Resource not accessible"})
    monkeypatch.setattr(statuses, "send", Mock(return_value=refused))
    with pytest.raises(GitHubError, match="Resource not accessible") as raised:
        post(CommitStatus(CommitState.SUCCESS, "Review posted"))
    assert isinstance(raised.value, StatusRefused) is one_commit
