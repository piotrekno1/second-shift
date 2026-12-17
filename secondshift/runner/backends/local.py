import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import BinaryIO

from django.conf import settings

from secondshift.config.constants import SandboxRuntime
from secondshift.docker import commands
from secondshift.docker.commands import DEFAULT_TIMEOUT_SECONDS
from secondshift.runner.backends.base import (
    RunnerConfigurationError,
    SameHost,
    SandboxHost,
)
from secondshift.runner_protocol.sessions import RunnerProtocolError


class LocalHost(SandboxHost):
    """The runner's own machine, through its Docker socket.

    Containers mount the runner's folders directly, so there is nothing to copy.
    """

    def path(self, local: Path) -> str:
        return str(local)

    def put(self, local: Path) -> None:
        return None

    def get(self, local: Path) -> None:
        return None

    def read(self, local: Path, limit: int) -> bytes:
        try:
            with local.open("rb") as stream:
                data = stream.read(limit + 1)
        except OSError as error:
            raise RunnerProtocolError("The runner could not read the file.") from error
        if len(data) > limit:
            raise RunnerProtocolError("The file is too large.")
        return data

    def discard(self, local: Path) -> None:
        return None

    def run(
        self, *arguments: str, timeout: float = DEFAULT_TIMEOUT_SECONDS
    ) -> subprocess.CompletedProcess[str]:
        return commands.run(*arguments, timeout=timeout)

    def stream(
        self,
        arguments: Sequence[str],
        output: BinaryIO,
        timeout: float,
        stdin: bytes | None = None,
        keep_stderr: bool = True,
    ) -> int:
        completed = subprocess.run(
            ["docker", *arguments],
            input=stdin,
            stdout=output,
            stderr=subprocess.STDOUT if keep_stderr else subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
        return completed.returncode

    def start(self, arguments: Sequence[str]) -> "subprocess.Popen[bytes]":
        return subprocess.Popen(
            ["docker", *arguments],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )

    def runtime_flags(self) -> list[str]:
        if settings.RUNNER_RUNTIME == SandboxRuntime.DOCKER:
            return self.seccomp_flags()
        return ["--runtime", settings.RUNNER_RUNTIME]

    def verify_runtime(self) -> None:
        if settings.RUNNER_RUNTIME == SandboxRuntime.DOCKER:
            self.seccomp_flags()
            return
        runtimes = self.docker_info().get("Runtimes")
        if not isinstance(runtimes, dict):
            raise RunnerConfigurationError("Docker returned an invalid runtime list.")
        if settings.RUNNER_RUNTIME not in runtimes:
            raise RunnerConfigurationError(
                f"Docker runtime {settings.RUNNER_RUNTIME} is not registered."
            )


class LocalHosts(SameHost):
    """Every session on the runner's own Docker."""

    def __init__(self) -> None:
        super().__init__(LocalHost())
