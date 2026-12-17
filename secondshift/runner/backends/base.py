import json
import re
import subprocess
from abc import ABC, abstractmethod
from collections.abc import Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import IO, BinaryIO, Protocol

from django.conf import settings

from secondshift.config.constants import SandboxRuntime
from secondshift.docker.commands import (
    DEFAULT_TIMEOUT_SECONDS,
    IMAGE_ID_PATTERN,
    INFO_TIMEOUT_SECONDS,
    DockerError,
)
from secondshift.runner_protocol.environments import SandboxIsolation
from secondshift.runner_protocol.sessions import MAX_SETUP_SECONDS, RunnerSessionSpec

# Time a session needs past its run's limit: the last command in flight, and
# copying the files back.
SESSION_MARGIN_SECONDS = 30 * 60


class RunnerConfigurationError(RuntimeError):
    pass


def session_lifetime_seconds(spec: RunnerSessionSpec) -> int:
    """The longest a session can last: its setup, its run and a margin."""
    return (
        len(spec.setup) * MAX_SETUP_SECONDS
        + spec.time_limit_seconds
        + SESSION_MARGIN_SECONDS
    )


class HostProcess(Protocol):
    """A docker command the runner keeps talking to, like subprocess.Popen."""

    stdin: IO[bytes] | None
    stdout: IO[bytes] | None

    def wait(self, timeout: float | None = None) -> int: ...

    def kill(self) -> None: ...


class SandboxHost(ABC):
    """A machine the runner starts its containers on, with Docker.

    The runner builds every Docker argument itself. A host only runs them, so
    the hardening is the same wherever a sandbox runs.

    The runner keeps each session's files and copies to the host only the
    folders its containers mount. Anything else, such as the baseline the
    changes are compared with, never leaves the runner.
    """

    @abstractmethod
    def run(
        self, *arguments: str, timeout: float = DEFAULT_TIMEOUT_SECONDS
    ) -> subprocess.CompletedProcess[str]:
        """Run docker and capture its text output, whatever its exit code.

        Raises DockerError only when docker times out or cannot start.
        """

    @abstractmethod
    def stream(
        self,
        arguments: Sequence[str],
        output: BinaryIO,
        timeout: float,
        stdin: bytes | None = None,
        keep_stderr: bool = True,
    ) -> int:
        """Run docker with its output going to a file, and return its exit code.

        Standard error goes to the same file, or nowhere without keep_stderr.
        Raises subprocess.TimeoutExpired when docker outlives the timeout.
        """

    @abstractmethod
    def start(self, arguments: Sequence[str]) -> HostProcess:
        """Start docker and keep it running, with pipes to its input and output.

        For a container the runner talks to while it runs. Standard error
        goes nowhere. Its output is a real pipe, so callers can select() on it.
        """

    @abstractmethod
    def path(self, local: Path) -> str:
        """Where a runner folder is on this host, for a bind mount."""

    @abstractmethod
    def put(self, local: Path) -> None:
        """Copy a runner folder to this host, replacing the host's copy."""

    @abstractmethod
    def get(self, local: Path) -> None:
        """Copy a folder back from this host, replacing the runner's copy.

        Containers that use the folder must have stopped.
        """

    @abstractmethod
    def read(self, local: Path, limit: int) -> bytes:
        """A file from this host's copy of a runner folder, up to limit bytes.

        The runner's own copy stays as it is. Raises RunnerProtocolError when
        the file can't be read or is larger.
        """

    @abstractmethod
    def discard(self, local: Path) -> None:
        """Remove this host's copy of a runner folder, if it has one."""

    @abstractmethod
    def runtime_flags(self) -> list[str]:
        """The OCI runtime flags every sandbox container gets on this host."""

    @abstractmethod
    def verify_runtime(self) -> None:
        """Fail closed unless this host can run sandboxes as configured."""

    def proxy_flags(self) -> list[str]:
        """Docker flags for the egress proxies on this host.

        A host whose own network has no DNS pins the names they reach here.
        """
        return []

    def output(self, *arguments: str, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> str:
        """Docker's output, without the trailing newline. Raises DockerError."""
        result = self.run(*arguments, timeout=timeout)
        if result.returncode:
            command = arguments[0] if arguments else ""
            raise DockerError(f"docker {command} failed.", result.stderr or "")
        return result.stdout.strip()

    def resolve_image_id(self, image: str) -> str:
        """The immutable ID behind an image name on this host. Raises DockerError."""
        image_id = self.output("image", "inspect", "--format", "{{.Id}}", image)
        if not re.fullmatch(IMAGE_ID_PATTERN, image_id):
            raise DockerError("Docker did not return an immutable image ID.")
        return image_id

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


class SandboxHosts(ABC):
    """Gives each session the host its containers run on."""

    # Whether each session's host runs its own proxies and inbox. A VM can't
    # reach the ones on the runner's own Docker, or the broker URL.
    proxies_per_session = False
    # The one host every session uses, if there is one. Its images are pulled
    # when the runner starts.
    shared: SandboxHost | None = None

    @classmethod
    @abstractmethod
    def isolation(cls) -> SandboxIsolation:
        """What separates these sandboxes, for the control plane to show."""

    @abstractmethod
    def verify(self, images: Sequence[str]) -> None:
        """Fail closed at startup unless sessions can get a host with these images."""

    @abstractmethod
    def open(self, spec: RunnerSessionSpec) -> SandboxHost:
        """The session's host, made ready if it has none yet. Safe to repeat.

        A host made for the session must expire on its own after
        session_lifetime_seconds(spec), even if the runner never closes it.
        """

    @abstractmethod
    def attach(self, session_id: str) -> SandboxHost:
        """The host a started session runs on."""

    @abstractmethod
    def close(self, session_id: str) -> None:
        """Release the session's host, if it has one. Safe to repeat."""

    @abstractmethod
    def check_host(self) -> AbstractContextManager[SandboxHost]:
        """A host for one login check, released when the block ends."""


class SameHost(SandboxHosts):
    """Every session runs on one host, such as the runner's own Docker."""

    def __init__(self, host: SandboxHost) -> None:
        self.host = host
        self.shared = host

    @classmethod
    def isolation(cls) -> SandboxIsolation:
        if settings.RUNNER_RUNTIME == SandboxRuntime.GVISOR:
            return SandboxIsolation.GVISOR
        return SandboxIsolation.DOCKER

    def verify(self, images: Sequence[str]) -> None:
        self.host.verify_runtime()

    def open(self, spec: RunnerSessionSpec) -> SandboxHost:
        return self.host

    def attach(self, session_id: str) -> SandboxHost:
        return self.host

    def close(self, session_id: str) -> None:
        return None

    @contextmanager
    def check_host(self) -> Iterator[SandboxHost]:
        yield self.host
