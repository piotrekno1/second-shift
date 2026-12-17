import json
import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, BinaryIO, Self
from unittest.mock import MagicMock

import httpx
import pytest

from secondshift.docker.commands import DEFAULT_TIMEOUT_SECONDS
from secondshift.runner.agent_credentials import provisioning_public_key
from secondshift.runner.backends import LocalHost
from secondshift.runner_protocol.client import HttpRunnerClient
from secondshift.runner_protocol.environments import RunnerEnvironments
from secondshift.runner_protocol.relay import RELAY_OFF


class ClosableFake:
    """Lets a fake runner client stand where callers write `with client:`."""

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        return None


def closable_mock() -> MagicMock:
    """A mock runner client that is its own context."""
    client = MagicMock()
    client.__enter__.return_value = client
    return client


def sandboxes(default: str, **others: str) -> RunnerEnvironments:
    """A runner's sandboxes: python, the default, on this image, and others."""
    return RunnerEnvironments(images={"python": default, **others}, default="python")


def agent_runner(
    result: dict[str, Any] | Exception,
) -> tuple[HttpRunnerClient, list[dict[str, Any]]]:
    """A real client whose runner gives out the provisioning key and answers
    every agent request with result. Also returns each request it was sent."""
    sent: list[dict[str, Any]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/agent/calls"):
            # A runner on this host doesn't relay agent calls.
            return httpx.Response(404, json={"error": RELAY_OFF})
        body = json.loads(request.content) if request.content else None
        sent.append({"method": request.method, "path": request.url.path, "json": body})
        if request.url.path == "/v1/agent-provisioning-key":
            return httpx.Response(200, json={"public_key": provisioning_public_key()})
        if isinstance(result, Exception):
            raise result
        return httpx.Response(200, json=result)

    client = HttpRunnerClient(
        "http://runner.test", "runner-token", transport=httpx.MockTransport(handle)
    )
    return client, sent


def answer_docker(
    monkeypatch: pytest.MonkeyPatch, answer: Callable[[list[str], float], Any]
) -> None:
    """Send each docker command on the runner's host to answer, not to Docker.

    answer gets the arguments after "docker" and the timeout.
    """

    def run(
        self: LocalHost, *arguments: str, timeout: float = DEFAULT_TIMEOUT_SECONDS
    ) -> Any:
        return answer(list(arguments), timeout)

    monkeypatch.setattr(LocalHost, "run", run)


def stream_docker(
    monkeypatch: pytest.MonkeyPatch,
    answer: Callable[[list[str], BinaryIO, float, bytes | None], int],
) -> None:
    """Send each streamed docker command on the runner's host to answer.

    answer gets the arguments after "docker", the output file, the timeout and
    the input, and returns the exit code.
    """

    def stream(
        self: LocalHost,
        arguments: Sequence[str],
        output: BinaryIO,
        timeout: float,
        stdin: bytes | None = None,
        keep_stderr: bool = True,
    ) -> int:
        return answer(list(arguments), output, timeout, stdin)

    monkeypatch.setattr(LocalHost, "stream", stream)


class RecordingHost(LocalHost):
    """A host whose folders live elsewhere. Records each copy and docker call.

    Folders map to /host plus their runner path. Docker answers every command
    with success, and says containers have stopped.
    """

    def __init__(self) -> None:
        self.steps: list[tuple[str, str]] = []

    def path(self, local: Path) -> str:
        return f"/host{local}"

    def put(self, local: Path) -> None:
        self.steps.append(("put", local.name))

    def get(self, local: Path) -> None:
        self.steps.append(("get", local.name))

    def discard(self, local: Path) -> None:
        self.steps.append(("discard", local.name))

    def run(
        self, *arguments: str, timeout: float = DEFAULT_TIMEOUT_SECONDS
    ) -> subprocess.CompletedProcess[str]:
        self.steps.append(("docker", arguments[0]))
        return subprocess.CompletedProcess(arguments, 0, "false\n", "")

    def runtime_flags(self) -> list[str]:
        return ["--runtime", "runsc"]
