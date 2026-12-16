import re
import subprocess
from abc import ABC, abstractmethod
from collections.abc import Sequence
from typing import BinaryIO

from secondshift.docker.commands import (
    DEFAULT_TIMEOUT_SECONDS,
    IMAGE_ID_PATTERN,
    DockerError,
)


class RunnerConfigurationError(RuntimeError):
    pass


class SandboxHost(ABC):
    """A machine the runner starts its containers on, with Docker.

    The runner builds every Docker argument itself. A host only runs them, so
    the hardening is the same wherever a sandbox runs.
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
    def runtime_flags(self) -> list[str]:
        """The OCI runtime flags every sandbox container gets on this host."""

    @abstractmethod
    def verify_runtime(self) -> None:
        """Fail closed unless this host can run sandboxes as configured."""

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
