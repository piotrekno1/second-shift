import json
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import BinaryIO

from django.conf import settings

from secondshift.config.constants import SandboxRuntime
from secondshift.docker import commands
from secondshift.docker.commands import DEFAULT_TIMEOUT_SECONDS, INFO_TIMEOUT_SECONDS
from secondshift.runner.hosts.base import RunnerConfigurationError, SandboxHost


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

    def docker_info(self) -> dict[str, object]:
        completed = self.run(
            "info", "--format", "{{json .}}", timeout=INFO_TIMEOUT_SECONDS
        )
        if completed.returncode:
            raise RunnerConfigurationError("Docker is unavailable to the runner.")
        try:
            info = json.loads(completed.stdout)
        except (TypeError, ValueError) as error:
            raise RunnerConfigurationError(
                "Docker returned invalid information."
            ) from error
        if not isinstance(info, dict):
            raise RunnerConfigurationError("Docker returned invalid information.")
        return info

    def seccomp_flags(self) -> list[str]:
        # Docker advertises seccomp only when the daemon and kernel support it.
        # Check again for new containers in case the daemon config changed.
        security_options = self.docker_info().get("SecurityOptions")
        if isinstance(security_options, list):
            for option in security_options:
                fields = dict(
                    field.partition("=")[::2] for field in str(option).split(",")
                )
                if fields.get("name") == "seccomp":
                    if fields.get("profile") == "unconfined":
                        return ["--security-opt=seccomp=builtin"]
                    return []
        raise RunnerConfigurationError(
            "Docker does not support seccomp. Enable it, or use runsc."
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
