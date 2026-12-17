"""What the backends with a fresh VM for each session share: Namespace and E2B.

The runner creates a session's VM when the session starts, records it, and
destroys it when the session stops. The VM carries the session's label, so a
start that crashed before recording it still finds it again, and so does a
stop. The VM's own deadline ends it even if the runner never does. Docker on
the VM runs the same server-owned arguments as on the runner's own machine,
and the VM is the boundary between sessions.
"""

import math
import tarfile
import uuid
from abc import abstractmethod
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Protocol

from django.conf import settings

from secondshift.agent.image.egress import ALLOWED_HOSTS, REGISTRY_HOSTS
from secondshift.runner.backends.base import (
    RunnerConfigurationError,
    SandboxHost,
    SandboxHosts,
)
from secondshift.runner.dao import session_host_instance, set_session_host_instance
from secondshift.runner_protocol.sessions import RunnerProtocolError, RunnerSessionSpec

SESSION_LABEL = "secondshift-session"
CHECK_LABEL = "secondshift-check"
# A login check takes about a minute. Its VM ends after this, even if the
# runner never ends it.
CHECK_VM_SECONDS = 15 * 60
# Claude Code's and Codex's providers. A login check reaches only these.
PROVIDER_DOMAINS = tuple(sorted(ALLOWED_HOSTS))
# Where the runner's folders go on a VM.
HOST_ROOT = "/srv/secondshift"
# Folders coming back from a VM were written by the sandbox.
MAX_FETCHED_BYTES = 4 * 1024**3
COPY_TIMEOUT_SECONDS = 600
# The VM holds the session's containers, Docker and its own system. It gets the
# sandbox's CPUs, and the containers' memory plus this much for the rest.
VM_EXTRA_MEMORY_GIB = 2
# The most containers with the sandbox's limits a session runs: the sandbox,
# and Claude Code or Codex beside it.
MAX_SESSION_CONTAINERS = 2


def session_domains(spec: RunnerSessionSpec) -> list[str]:
    """The names a session's VM may reach, for the whole session.

    Setup reaches the registries through its proxy on the VM, and Claude Code
    or Codex their provider through theirs. The VM's own policy is the second
    wall.
    """
    return [
        *(REGISTRY_HOSTS if spec.setup else ()),
        *(() if spec.agent.uses_model_api else PROVIDER_DOMAINS),
    ]


def session_containers(spec: RunnerSessionSpec) -> int:
    """Containers with the sandbox's limits: Claude Code or Codex add one."""
    return 1 if spec.agent.uses_model_api else MAX_SESSION_CONTAINERS


def vm_memory_gib(sandbox_memory_bytes: int, containers: int) -> int:
    """Whole GiB for this many containers, with Docker and the VM's system."""
    gib = sandbox_memory_bytes / 1024**3
    return math.ceil(gib * containers) + VM_EXTRA_MEMORY_GIB


def safe_member(member: tarfile.TarInfo, dest: str) -> tarfile.TarInfo | None:
    """The sandbox wrote these files. Leave out what the data filter refuses:
    links and paths that leave the folder, and devices. A virtualenv's link to
    its Python is one, and fails the whole copy otherwise.
    """
    try:
        return tarfile.data_filter(member, dest)
    except tarfile.FilterError:
        return None


class LimitedReader:
    """Fails once more than a limit of bytes has been read."""

    def __init__(self, stream: IO[bytes], limit: int) -> None:
        self.stream = stream
        self.remaining = limit

    def read(self, size: int = -1) -> bytes:
        data = self.stream.read(size)
        self.remaining -= len(data)
        if self.remaining < 0:
            raise OSError("The files from the VM are too large.")
        return data


class VmApi(Protocol):
    """The calls the runner makes to a provider of VMs."""

    def check(self) -> None:
        """Fail unless the runner's credentials work."""

    def create(self, spec: RunnerSessionSpec) -> str:
        """A new VM for the session, labelled with it. Returns its ID."""

    def create_check(self, name: str) -> str:
        """A new VM for one login check. Returns its ID."""

    def find(self, session_id: str) -> str | None:
        """A live VM labelled with this session, if there is one."""

    def destroy(self, vm: str) -> None:
        """End the VM."""


class VmHost(SandboxHost):
    """A session's VM, running plain Docker. The VM is the boundary."""

    runtime: list[str] | None = None

    def path(self, local: Path) -> str:
        root = settings.RUNNER_WORK_ROOT.resolve()
        if not local.is_relative_to(root):
            raise RunnerProtocolError("Only the runner's own folders reach a VM.")
        return f"{HOST_ROOT}/{local.relative_to(root).as_posix()}"

    def runtime_flags(self) -> list[str]:
        if self.runtime is None:
            self.runtime = self.seccomp_flags()
        return self.runtime

    def verify_runtime(self) -> None:
        self.runtime_flags()


class VmHosts(SandboxHosts):
    """A fresh VM for each session, and for each login check."""

    proxies_per_session = True
    api: VmApi

    @abstractmethod
    def connect(self, vm: str) -> SandboxHost:
        """The host on a VM that exists."""

    def wait_ready(self, vm: str) -> None:
        """Return once a new VM runs Docker. Some VMs do when they're created."""
        return None

    def forget(self, vm: str) -> None:
        """Remove what the runner kept to reach an ended VM."""
        return None

    def verify(self, images: Sequence[str]) -> None:
        try:
            self.api.check()
        except RunnerProtocolError as error:
            raise RunnerConfigurationError(str(error)) from error

    def open(self, spec: RunnerSessionSpec) -> SandboxHost:
        session_id = spec.session_id
        vm = session_host_instance(session_id)
        if not vm:
            # A start that failed after creating the VM left it labelled.
            vm = self.api.find(session_id) or self.api.create(spec)
            set_session_host_instance(session_id, vm)
        self.wait_ready(vm)
        return self.connect(vm)

    def attach(self, session_id: str) -> SandboxHost:
        vm = session_host_instance(session_id)
        if not vm:
            raise RunnerProtocolError("The session has no VM.")
        return self.connect(vm)

    def close(self, session_id: str) -> None:
        # A start that crashed before recording its VM left it labelled.
        vm = session_host_instance(session_id) or self.api.find(session_id)
        if not vm:
            return
        self.api.destroy(vm)
        self.forget(vm)

    @contextmanager
    def check_host(self) -> Iterator[SandboxHost]:
        vm = self.api.create_check(f"check-{uuid.uuid4().hex[:12]}")
        try:
            self.wait_ready(vm)
            yield self.connect(vm)
        finally:
            self.api.destroy(vm)
            self.forget(vm)
