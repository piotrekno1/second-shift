from unittest.mock import Mock

import httpx
import pytest

from secondshift.github import pulls
from secondshift.github.errors import GitHubError


def test_a_pull_request_says_if_it_is_open_and_its_latest_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = {"state": "closed", "head": {"sha": "b" * 40}}
    send = Mock(return_value=httpx.Response(200, json=payload))
    monkeypatch.setattr(pulls, "send", send)

    state = pulls.pull_request_state("token", "owner/project", 7)

    assert state == pulls.PullRequestState(open=False, head_sha="b" * 40)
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
        pulls.pull_request_state("token", "owner/project", 7)
