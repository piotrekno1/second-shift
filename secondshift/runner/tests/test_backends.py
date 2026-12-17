"""Every docker command the runner sends goes through its sandbox host."""

import ast
import io
import subprocess
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, BinaryIO

import pytest

import secondshift.runner
from secondshift.config.constants import SandboxBackend
from secondshift.runner.backends import LocalHost, SandboxHosts, hosts_class
from secondshift.runner.containers import sandbox_flags
from secondshift.runner_protocol.environments import SandboxIsolation

RUNNER = Path(secondshift.runner.__file__).parent
BACKENDS = RUNNER / "backends"
SKIPPED = {"tests", "migrations"}


def runner_modules() -> Iterator[Path]:
    for path in sorted(RUNNER.rglob("*.py")):
        relative = path.relative_to(RUNNER)
        if SKIPPED.intersection(relative.parts) or path.is_relative_to(BACKENDS):
            continue
        yield path


def docker_calls(path: Path) -> Iterator[str]:
    """Where a module could run docker without its host."""
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Constant) and node.value == "docker":
            yield f"{path.name}:{node.lineno} names the docker command"
        elif isinstance(node, ast.ImportFrom):
            names = {alias.name for alias in node.names}
            if node.module == "secondshift.docker" and "commands" in names:
                yield f"{path.name}:{node.lineno} imports docker commands"
            # Its error only. Running docker belongs to the host.
            if node.module == "secondshift.docker.commands" and names - {"DockerError"}:
                yield f"{path.name}:{node.lineno} imports {sorted(names)}"
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "secondshift.docker.commands":
                    yield f"{path.name}:{node.lineno} imports docker commands"


def test_only_the_sandbox_host_runs_docker() -> None:
    found = [call for path in runner_modules() for call in docker_calls(path)]

    assert found == []


class OtherHost(LocalHost):
    """A host that brings its own runtime."""

    def runtime_flags(self) -> list[str]:
        return ["--runtime=other"]


def test_a_host_chooses_only_the_runtime(settings: Any) -> None:
    settings.RUNNER_RUNTIME = "runsc"
    local = sandbox_flags(LocalHost())
    other = sandbox_flags(OtherHost())

    assert local[:2] == ["--runtime", "runsc"]
    assert other[0] == "--runtime=other"
    # The hardening, limits and user are the runner's, whatever the host.
    assert local[2:] == other[1:]
    assert {"--read-only", "--cap-drop=ALL"} <= set(other)


def test_the_local_host_runs_docker_with_server_arguments(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}

    def run(command: Sequence[str], **kwargs: Any) -> subprocess.CompletedProcess:
        seen["command"] = list(command)
        seen.update(kwargs)
        kwargs["stdout"].write(b"done")
        return subprocess.CompletedProcess(command, 3)

    monkeypatch.setattr("secondshift.runner.backends.local.subprocess.run", run)
    output: BinaryIO = io.BytesIO()

    code = LocalHost().stream(
        ["exec", "box", "true"], output, 5, stdin=b"{}", keep_stderr=False
    )

    assert code == 3
    assert output.getvalue() == b"done"
    assert seen["command"] == ["docker", "exec", "box", "true"]
    assert seen["input"] == b"{}"
    assert seen["stderr"] == subprocess.DEVNULL
    assert seen["timeout"] == 5


@pytest.mark.parametrize("backend", list(SandboxBackend))
def test_every_backend_has_hosts_that_say_how_they_isolate(
    settings: Any, backend: SandboxBackend
) -> None:
    settings.RUNNER_SANDBOX_BACKEND = backend

    hosts = hosts_class()

    assert issubclass(hosts, SandboxHosts)
    assert hosts.isolation() in set(SandboxIsolation)
