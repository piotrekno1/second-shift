"""Sandboxes on Namespace: a fresh VM for each session, reached over SSH.

The runner creates the VM when a session starts and destroys it when the
session stops. The VM's deadline deletes it even if the runner never does.
Docker on the VM runs the same server-owned arguments as on the runner's own
machine, and the VM is the boundary between sessions.
"""

import base64
import math
import re
import shlex
import shutil
import subprocess
import tarfile
import time
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import IO, Any, BinaryIO

import httpx
from django.conf import settings

from secondshift.agent.image.egress import ALLOWED_HOSTS, REGISTRY_HOSTS
from secondshift.docker.commands import DEFAULT_TIMEOUT_SECONDS, DockerError
from secondshift.runner.dao import session_host_instance, set_session_host_instance
from secondshift.runner.hosts.base import (
    RunnerConfigurationError,
    SandboxHost,
    SandboxHosts,
    session_lifetime_seconds,
)
from secondshift.runner_protocol.sessions import RunnerProtocolError, RunnerSessionSpec

API_URL = "https://{region}.compute.namespaceapis.com"
COMPUTE = "/namespace.cloud.compute.v1beta.ComputeService/"
API_TIMEOUT_SECONDS = 60
SESSION_LABEL = "secondshift-session"
CHECK_LABEL = "secondshift-check"
# A login check takes about a minute. Namespace deletes its VM after this,
# even if the runner never does.
CHECK_VM_SECONDS = 15 * 60
# The VM's own token. Without an entry it gets the workspace's default
# workload permissions, which can create instances and run commands in every
# other one. An empty list counts as unset, so it grants one harmless action.
WORKLOAD_PERMISSIONS = [{"resourceType": "tenant", "actions": ["get"]}]
# BLOCK needs a rule. This name never resolves, so nothing on the VM gets out.
# Docker Hub pulls go through Namespace's mirror, which the policy doesn't
# cover. Every other registry is blocked too.
NO_EGRESS_DOMAINS = ("nothing.invalid",)
# The VM holds the session's sandbox, Docker and its own system. It gets the
# sandbox's CPUs, and its memory plus this much for the rest.
VM_EXTRA_MEMORY_GIB = 2
# Sizes every page of Namespace's docs accepts. The VM gets the smallest that
# fits, and never less memory in GiB than CPUs.
VM_CPUS = (2, 4, 8, 16, 32)
VM_MEMORY_GIB = (2, 4, 8, 16, 32, 64, 128, 256, 512)
# Docker's memory format, such as 2g or 512m.
DOCKER_MEMORY = re.compile(r"(\d+(?:\.\d+)?)([bkmg]?)", re.IGNORECASE)
DOCKER_MEMORY_UNITS = {"": 1, "b": 1, "k": 1024, "m": 1024**2, "g": 1024**3}
READY_TIMEOUT_SECONDS = 180
READY_POLL_SECONDS = 1
# Where the runner's folders go on the VM.
HOST_ROOT = "/srv/secondshift"
# Folders coming back from a VM were written by the sandbox.
MAX_FETCHED_BYTES = 4 * 1024**3
COPY_TIMEOUT_SECONDS = 600
# Namespace instance IDs are 13 characters. This leaves room to spare.
MAX_INSTANCE_ID_LENGTH = 32
# SSH's control socket is a Unix socket, whose whole path must fit in about
# 100 bytes. SSH runs in the VM's access folder and names it relative to that,
# so a long work folder path still fits.
CONTROL_SOCKET = "cm"
# Repeated SSH calls share one connection for this long after the last.
CONNECTION_PERSIST_SECONDS = 60
# Docker on a Namespace VM now and then fails a call with this gRPC error,
# most often a create. Trying once more works.
DOCKER_TRANSPORT_ERROR = "transport: SendHeader called multiple times"


@dataclass(frozen=True)
class SshAccess:
    user: str
    host: str
    port: int
    private_key: bytes
    host_keys: tuple[str, ...]


class NamespaceApi:
    """The few Compute API calls the runner makes, as Connect JSON.

    Each needs one action on instances: CreateInstance create, DescribeInstance
    get, ListInstances list, GetSSHConfig ssh and DestroyInstance destroy. A
    new call needs its action in the token command in docs/sandbox-namespace.md.
    """

    def __init__(
        self, token: str, region: str, transport: httpx.BaseTransport | None = None
    ) -> None:
        self.client = httpx.Client(
            base_url=API_URL.format(region=region),
            headers={"Authorization": f"Bearer {token}"},
            timeout=API_TIMEOUT_SECONDS,
            transport=transport,
        )

    def call(self, method: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            response = self.client.post(COMPUTE + method, json=body)
        except httpx.HTTPError as error:
            raise RunnerProtocolError("Namespace could not be reached.") from error
        if response.status_code != httpx.codes.OK:
            raise RunnerProtocolError(
                f"Namespace refused {method} ({response.status_code})."
            )
        try:
            payload = response.json()
        except ValueError as error:
            raise RunnerProtocolError("Namespace returned invalid JSON.") from error
        if not isinstance(payload, dict):
            raise RunnerProtocolError("Namespace returned invalid JSON.")
        return payload

    def check(self) -> None:
        self.call("ListInstances", {"maxEntries": 1})

    def create(self, spec: RunnerSessionSpec) -> str:
        # Setup reaches the registries through its proxy on the VM, and Claude
        # Code or Codex their provider through theirs. The VM's own policy is
        # the second wall, and lasts the whole session.
        domains = [
            *(REGISTRY_HOSTS if spec.setup else ()),
            *(() if spec.agent.uses_model_api else sorted(ALLOWED_HOSTS)),
        ]
        # The agent's container gets the sandbox's limits too.
        containers = 1 if spec.agent.uses_model_api else 2
        return self.create_instance(
            SESSION_LABEL,
            spec.session_id,
            timedelta(seconds=session_lifetime_seconds(spec)),
            domains,
            containers,
        )

    def create_check(self, name: str) -> str:
        """A VM for one login check, which reaches only the providers."""
        return self.create_instance(
            CHECK_LABEL,
            name,
            timedelta(seconds=CHECK_VM_SECONDS),
            sorted(ALLOWED_HOSTS),
            1,
        )

    def create_instance(
        self,
        label: str,
        value: str,
        lifetime: timedelta,
        domains: Sequence[str],
        containers: int,
    ) -> str:
        deadline = datetime.now(UTC) + lifetime
        shape = vm_shape(settings.RUNNER_CPUS, settings.RUNNER_MEMORY, containers)
        payload = self.call(
            "CreateInstance",
            {
                "shape": {
                    "os": "linux",
                    "machineArch": "amd64",
                    "virtualCpu": shape.cpus,
                    "memoryMegabytes": shape.memory_gib * 1024,
                },
                "deadline": deadline.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "documentedPurpose": "SecondShift sandbox session",
                "labels": [{"name": label, "value": value}],
                "networkPolicy": {
                    "egress": egress_policy(domains or NO_EGRESS_DOMAINS)
                },
                "workloadPermissions": WORKLOAD_PERMISSIONS,
            },
        )
        return instance_id(payload.get("metadata"))

    def find(self, session_id: str) -> str | None:
        """A live VM made for this session, by a start that didn't record it."""
        payload = self.call(
            "ListInstances",
            {
                "labelFilter": [
                    {"name": SESSION_LABEL, "value": session_id, "op": "EQUAL"}
                ]
            },
        )
        for metadata in payload.get("instances") or []:
            if metadata.get("status") not in {"DESTROYED", "DESTROYING"}:
                return instance_id(metadata)
        return None

    def wait_ready(self, instance: str) -> None:
        limit = time.monotonic() + READY_TIMEOUT_SECONDS
        while time.monotonic() < limit:
            payload = self.call("DescribeInstance", {"instanceId": instance})
            metadata = payload.get("metadata") or {}
            if metadata.get("status") in {"DESTROYED", "DESTROYING"}:
                raise RunnerProtocolError("The session's VM was destroyed.")
            if metadata.get("readyAt"):
                return
            time.sleep(READY_POLL_SECONDS)
        raise RunnerProtocolError("The session's VM did not become ready.")

    def ssh_access(self, instance: str) -> SshAccess:
        payload = self.call("GetSSHConfig", {"instanceId": instance})
        endpoint = str(payload.get("endpoint") or "")
        host, _, port = endpoint.partition(":")
        keys = payload.get("sshHostKeys") or []
        if not host or not payload.get("sshPrivateKey") or not keys:
            raise RunnerProtocolError("Namespace returned no SSH access for the VM.")
        return SshAccess(
            user=str(payload.get("username") or ""),
            host=host,
            port=int(port or 22),
            private_key=decode_bytes(payload["sshPrivateKey"]),
            host_keys=tuple(decode_bytes(key).decode().strip() for key in keys),
        )

    def destroy(self, instance: str) -> None:
        self.call(
            "DestroyInstance",
            {"instanceId": instance, "reason": "SecondShift session ended"},
        )


@dataclass(frozen=True)
class VmShape:
    cpus: int
    memory_gib: int


def vm_shape(sandbox_cpus: str, sandbox_memory: str, containers: int = 1) -> VmShape:
    """The smallest VM that holds this many containers with these Docker
    limits. They share the CPUs."""
    try:
        cpus = math.ceil(float(sandbox_cpus))
    except ValueError as error:
        raise RunnerConfigurationError("SECONDSHIFT_RUNNER_CPUS is invalid") from error
    memory = DOCKER_MEMORY.fullmatch(sandbox_memory.strip())
    if cpus < 1 or memory is None:
        raise RunnerConfigurationError(
            "SECONDSHIFT_RUNNER_CPUS or SECONDSHIFT_RUNNER_MEMORY is invalid"
        )
    number, unit = memory.groups()
    gib = float(number) * DOCKER_MEMORY_UNITS[unit.lower()] / 1024**3
    needed = max(cpus, math.ceil(gib * containers) + VM_EXTRA_MEMORY_GIB)
    vm_cpus = next((size for size in VM_CPUS if size >= cpus), None)
    vm_memory = next((size for size in VM_MEMORY_GIB if size >= needed), None)
    if vm_cpus is None or vm_memory is None:
        raise RunnerConfigurationError(
            "No Namespace VM is large enough for the sandbox's CPU and memory limits"
        )
    return VmShape(vm_cpus, max(vm_memory, vm_cpus))


def egress_policy(domains: Sequence[str]) -> dict[str, Any]:
    """Everything blocked but these names."""
    return {
        "mode": "BLOCK",
        "rules": [{"op": "ALLOW", "matcher": {"matchDomains": list(domains)}}],
    }


def safe_member(member: tarfile.TarInfo, dest: str) -> tarfile.TarInfo | None:
    """The sandbox wrote these files. Leave out what the data filter refuses:
    links and paths that leave the folder, and devices. A virtualenv's link to
    its Python is one, and fails the whole copy otherwise.
    """
    try:
        return tarfile.data_filter(member, dest)
    except tarfile.FilterError:
        return None


def created_name(arguments: Sequence[str]) -> str | None:
    """The container a docker create names, if it is one."""
    if not arguments or arguments[0] != "create":
        return None
    for index, argument in enumerate(arguments):
        if argument == "--name" and index + 1 < len(arguments):
            return arguments[index + 1]
        if argument.startswith("--name="):
            return argument.removeprefix("--name=")
    return None


def decode_bytes(value: str) -> bytes:
    """Connect JSON sends bytes as base64."""
    return base64.b64decode(value)


def instance_id(metadata: object) -> str:
    if not isinstance(metadata, dict) or not metadata.get("instanceId"):
        raise RunnerProtocolError("Namespace returned no instance.")
    return str(metadata["instanceId"])


class NamespaceHost(SandboxHost):
    """One session's VM. Docker and file copies go over SSH."""

    def __init__(self, instance: str, access: Path) -> None:
        self.instance = instance
        self.access = access
        self.runtime: list[str] | None = None

    def ssh(self, *remote: str) -> list[str]:
        """SSH arguments that run one command on the VM, from the access folder.

        The VM's shell gets one string, so each word is quoted for it.
        """
        return [
            "ssh",
            "-F",
            str(self.access / "config"),
            "vm",
            "--",
            shlex.join(remote),
        ]

    def run(
        self, *arguments: str, timeout: float = DEFAULT_TIMEOUT_SECONDS
    ) -> subprocess.CompletedProcess[str]:
        completed = self.run_once(*arguments, timeout=timeout)
        if completed.returncode and DOCKER_TRANSPORT_ERROR in completed.stderr:
            if name := created_name(arguments):
                # The failed create may have left its container behind.
                self.run_once("rm", "--force", name)
            completed = self.run_once(*arguments, timeout=timeout)
        return completed

    def run_once(
        self, *arguments: str, timeout: float = DEFAULT_TIMEOUT_SECONDS
    ) -> subprocess.CompletedProcess[str]:
        command = arguments[0] if arguments else ""
        try:
            return subprocess.run(
                self.ssh("docker", *arguments),
                cwd=self.access,
                capture_output=True,
                text=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as error:
            raise DockerError(f"docker {command} timed out.") from error
        except OSError as error:
            raise DockerError("SSH isn't installed.", str(error)) from error

    def stream(
        self,
        arguments: Sequence[str],
        output: BinaryIO,
        timeout: float,
        stdin: bytes | None = None,
        keep_stderr: bool = True,
    ) -> int:
        completed = subprocess.run(
            self.ssh("docker", *arguments),
            cwd=self.access,
            input=stdin,
            stdout=output,
            stderr=subprocess.STDOUT if keep_stderr else subprocess.DEVNULL,
            timeout=timeout,
            check=False,
        )
        return completed.returncode

    def start(self, arguments: Sequence[str]) -> "subprocess.Popen[bytes]":
        return subprocess.Popen(
            self.ssh("docker", *arguments),
            cwd=self.access,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )

    def path(self, local: Path) -> str:
        root = settings.RUNNER_WORK_ROOT.resolve()
        if not local.is_relative_to(root):
            raise RunnerProtocolError("Only the runner's own folders reach a VM.")
        return f"{HOST_ROOT}/{local.relative_to(root).as_posix()}"

    def put(self, local: Path) -> None:
        remote = self.path(local)
        script = f"rm -rf {shlex.quote(remote)} && mkdir -p {shlex.quote(remote)}"
        command = self.ssh(
            "sh", "-c", f"{script} && tar -C {shlex.quote(remote)} -xf -"
        )
        with subprocess.Popen(
            command,
            cwd=self.access,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ) as process:
            if process.stdin is None:
                raise RunnerProtocolError("The runner could not copy files to the VM.")
            try:
                with tarfile.open(fileobj=process.stdin, mode="w|") as archive:
                    archive.add(local, arcname=".")
                process.stdin.close()
                process.wait(timeout=COPY_TIMEOUT_SECONDS)
            except (OSError, subprocess.TimeoutExpired) as error:
                process.kill()
                raise RunnerProtocolError(
                    "The runner could not copy files to the VM."
                ) from error
        if process.returncode:
            raise RunnerProtocolError("The runner could not copy files to the VM.")

    def get(self, local: Path) -> None:
        remote = self.path(local)
        if local.exists():
            shutil.rmtree(local)
        local.mkdir(parents=True, mode=0o700)
        with subprocess.Popen(
            self.ssh("tar", "-C", remote, "-cf", "-", "."),
            cwd=self.access,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        ) as process:
            if process.stdout is None:
                raise RunnerProtocolError(
                    "The runner could not copy files back from the VM."
                )
            try:
                with tarfile.open(
                    fileobj=LimitedReader(process.stdout, MAX_FETCHED_BYTES),
                    mode="r|",
                ) as archive:
                    archive.extractall(local, filter=safe_member)
                process.wait(timeout=COPY_TIMEOUT_SECONDS)
            except (OSError, tarfile.TarError, subprocess.TimeoutExpired) as error:
                process.kill()
                raise RunnerProtocolError(
                    "The runner could not copy files back from the VM."
                ) from error
        if process.returncode:
            raise RunnerProtocolError(
                "The runner could not copy files back from the VM."
            )

    def read(self, local: Path, limit: int) -> bytes:
        try:
            completed = subprocess.run(
                self.ssh("head", "-c", str(limit + 1), self.path(local)),
                cwd=self.access,
                capture_output=True,
                timeout=DEFAULT_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RunnerProtocolError(
                "The runner could not read a file on the VM."
            ) from error
        if completed.returncode or len(completed.stdout) > limit:
            raise RunnerProtocolError("The runner could not read a file on the VM.")
        return completed.stdout

    def discard(self, local: Path) -> None:
        subprocess.run(
            self.ssh("rm", "-rf", self.path(local)),
            cwd=self.access,
            capture_output=True,
            timeout=DEFAULT_TIMEOUT_SECONDS,
            check=False,
        )

    def runtime_flags(self) -> list[str]:
        # The VM runs plain Docker, and the VM is the boundary.
        if self.runtime is None:
            self.runtime = self.seccomp_flags()
        return self.runtime

    def verify_runtime(self) -> None:
        self.runtime_flags()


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


class NamespaceHosts(SandboxHosts):
    """A fresh Namespace VM for each session, and for each login check."""

    proxies_per_session = True

    def __init__(self, api: NamespaceApi | None = None) -> None:
        self.api = api or NamespaceApi(
            settings.RUNNER_NAMESPACE_TOKEN, settings.RUNNER_NAMESPACE_REGION
        )

    def verify(self) -> None:
        vm_shape(settings.RUNNER_CPUS, settings.RUNNER_MEMORY)
        try:
            self.api.check()
        except RunnerProtocolError as error:
            raise RunnerConfigurationError(str(error)) from error

    def open(self, spec: RunnerSessionSpec) -> SandboxHost:
        session_id = spec.session_id
        instance = session_host_instance(session_id)
        if not instance:
            # A start that failed after creating the VM left it labelled.
            instance = self.api.find(session_id) or self.api.create(spec)
            set_session_host_instance(session_id, instance)
        self.api.wait_ready(instance)
        return self.connect(instance)

    def attach(self, session_id: str) -> SandboxHost:
        instance = session_host_instance(session_id)
        if not instance:
            raise RunnerProtocolError("The session has no VM.")
        return self.connect(instance)

    def close(self, session_id: str) -> None:
        # A start that crashed before recording its VM left it labelled.
        instance = session_host_instance(session_id) or self.api.find(session_id)
        if not instance:
            return
        self.api.destroy(instance)
        shutil.rmtree(self.access_root() / instance, ignore_errors=True)

    @contextmanager
    def check_host(self) -> Iterator[SandboxHost]:
        instance = self.api.create_check(f"check-{uuid.uuid4().hex[:12]}")
        try:
            self.api.wait_ready(instance)
            yield self.connect(instance)
        finally:
            self.api.destroy(instance)
            shutil.rmtree(self.access_root() / instance, ignore_errors=True)

    def access_root(self) -> Path:
        return settings.RUNNER_WORK_ROOT.resolve() / "hosts"

    def connect(self, instance: str) -> NamespaceHost:
        if len(instance) > MAX_INSTANCE_ID_LENGTH or not instance.isalnum():
            raise RunnerProtocolError("Namespace returned an invalid instance ID.")
        access = self.access_root() / instance
        if not (access / "config").is_file():
            write_access(access, self.api.ssh_access(instance))
        return NamespaceHost(instance, access)


def write_access(access: Path, ssh: SshAccess) -> None:
    """The VM's key, host keys and an SSH config that names only them."""
    access.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = access / "key"
    key.touch(mode=0o600)
    key.write_bytes(ssh.private_key)
    known = ssh.host if ssh.port == 22 else f"[{ssh.host}]:{ssh.port}"
    (access / "known_hosts").write_text(
        "".join(f"{known} {line}\n" for line in ssh.host_keys)
    )
    for value in (ssh.user, ssh.host):
        if not value or any(char.isspace() or char in '"#%' for char in value):
            raise RunnerProtocolError("Namespace returned invalid SSH access.")
    config = access / "config"
    staging = access / "config.partial"
    staging.write_text(
        "\n".join(
            [
                "Host vm",
                f"  HostName {ssh.host}",
                f"  Port {ssh.port}",
                f"  User {ssh.user}",
                f"  IdentityFile {key}",
                "  IdentitiesOnly yes",
                f"  UserKnownHostsFile {access / 'known_hosts'}",
                "  GlobalKnownHostsFile /dev/null",
                "  StrictHostKeyChecking yes",
                "  BatchMode yes",
                "  ConnectTimeout 15",
                "  ControlMaster auto",
                f"  ControlPath {CONTROL_SOCKET}",
                f"  ControlPersist {CONNECTION_PERSIST_SECONDS}",
                "",
            ]
        )
    )
    # Renamed into place last, so a half-written folder is fetched again.
    staging.replace(config)
