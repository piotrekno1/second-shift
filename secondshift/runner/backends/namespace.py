"""Sandboxes on Namespace: a fresh VM for each session, reached over SSH.

What every VM backend shares is in secondshift.runner.backends.vm. The VM's
deadline deletes it even if the runner never does.
"""

import asyncio
import base64
import math
import shlex
import shutil
import subprocess
import sys
import tarfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

import asyncssh
import httpx
from django.conf import settings

from secondshift.config.constants import NamespaceTransport
from secondshift.docker.commands import DEFAULT_TIMEOUT_SECONDS, DockerError
from secondshift.runner.backends.base import (
    RunnerConfigurationError,
    session_lifetime_seconds,
)
from secondshift.runner.backends.namespace_ssh import valid_endpoint
from secondshift.runner.backends.vm import (
    CHECK_LABEL,
    CHECK_VM_SECONDS,
    COPY_TIMEOUT_SECONDS,
    MAX_FETCHED_BYTES,
    PROVIDER_DOMAINS,
    SESSION_LABEL,
    LimitedReader,
    VmHost,
    VmHosts,
    safe_member,
    session_containers,
    session_domains,
    vm_memory_gib,
)
from secondshift.runner_protocol.environments import SandboxIsolation
from secondshift.runner_protocol.sessions import RunnerProtocolError, RunnerSessionSpec

API_URL = "https://{region}.compute.namespaceapis.com"
COMPUTE = "/namespace.cloud.compute.v1beta.ComputeService/"
API_TIMEOUT_SECONDS = 60
# The VM's own token. Without an entry it gets the workspace's default
# workload permissions, which can create instances and run commands in every
# other one. An empty list counts as unset, so it grants one harmless action.
WORKLOAD_PERMISSIONS = [{"resourceType": "tenant", "actions": ["get"]}]
# BLOCK needs a rule. This name never resolves, so nothing on the VM gets out.
# Docker Hub pulls go through Namespace's mirror, which the policy doesn't
# cover. Every other registry is blocked too.
NO_EGRESS_DOMAINS = ("nothing.invalid",)
# Sizes every page of Namespace's docs accepts. The VM gets the smallest that
# fits, and never less memory in GiB than CPUs.
VM_CPUS = (2, 4, 8, 16, 32)
VM_MEMORY_GIB = (2, 4, 8, 16, 32, 64, 128, 256, 512)
READY_TIMEOUT_SECONDS = 180
READY_POLL_SECONDS = 1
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
        return self.create_instance(
            SESSION_LABEL,
            spec.session_id,
            timedelta(seconds=session_lifetime_seconds(spec)),
            session_domains(spec),
            session_containers(spec),
        )

    def create_check(self, name: str) -> str:
        """A VM for one login check, which reaches only the providers."""
        return self.create_instance(
            CHECK_LABEL,
            name,
            timedelta(seconds=CHECK_VM_SECONDS),
            PROVIDER_DOMAINS,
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

    def ssh_endpoint(self, instance: str) -> str:
        metadata = self.call("DescribeInstance", {"instanceId": instance})["metadata"]
        for service in metadata.get("services", []):
            endpoint = service.get("endpoint", "")
            if (
                service.get("name") == "ssh"
                and service.get("endpointKind") == "PROXY_OVER_SECURE_WEBSOCKET"
                and valid_endpoint(endpoint, instance)
            ):
                return endpoint
        raise RunnerProtocolError("Namespace returned no secure SSH service endpoint.")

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


def vm_shape(
    sandbox_cpus: float, sandbox_memory_bytes: int, containers: int = 1
) -> VmShape:
    """The smallest VM that holds this many containers with these Docker
    limits. They share the CPUs."""
    cpus = math.ceil(sandbox_cpus)
    needed = max(cpus, vm_memory_gib(sandbox_memory_bytes, containers))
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


class NamespaceHost(VmHost):
    """One session's VM. Docker and file copies go over SSH."""

    def __init__(self, instance: str, access: Path) -> None:
        self.instance = instance
        self.access = access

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


class NamespaceHosts(VmHosts):
    """A fresh Namespace VM for each session, and for each login check."""

    @classmethod
    def isolation(cls) -> SandboxIsolation:
        return SandboxIsolation.NAMESPACE

    def __init__(self, api: NamespaceApi | None = None) -> None:
        self.api = api or NamespaceApi(
            settings.RUNNER_NAMESPACE_TOKEN, settings.RUNNER_NAMESPACE_REGION
        )

    def verify(self, images: Sequence[str]) -> None:
        vm_shape(settings.RUNNER_CPUS, settings.RUNNER_MEMORY)
        super().verify(images)

    def wait_ready(self, vm: str) -> None:
        self.api.wait_ready(vm)

    def forget(self, vm: str) -> None:
        shutil.rmtree(self.access_root() / vm, ignore_errors=True)

    def access_root(self) -> Path:
        return settings.RUNNER_WORK_ROOT.resolve() / "hosts"

    def connect(self, vm: str) -> NamespaceHost:
        if len(vm) > MAX_INSTANCE_ID_LENGTH or not vm.isalnum():
            raise RunnerProtocolError("Namespace returned an invalid instance ID.")
        access = self.access_root() / vm
        if not (access / "config").is_file():
            endpoint = (
                self.api.ssh_endpoint(vm)
                if settings.RUNNER_NAMESPACE_TRANSPORT == NamespaceTransport.WEBSOCKET
                else ""
            )
            write_access(access, self.api.ssh_access(vm), vm, endpoint)
        return NamespaceHost(vm, access)


async def service_host_key(command: list[str]) -> str:
    # The TLS-authenticated, VM-specific service presents the guest's key.
    # GetSSHConfig pins the direct regional gateway, a different SSH server.
    async with asyncio.timeout(12):
        key = await asyncssh.get_server_host_key(
            "vm", port=22, config=None, proxy_command=command
        )
    if key is None:
        raise RunnerProtocolError("Namespace SSH service returned no host key.")
    return key.export_public_key().decode().strip()


def write_access(
    access: Path, ssh: SshAccess, instance: str = "", endpoint: str = ""
) -> None:
    """The VM's key, host keys and an SSH config that names only them."""
    access.mkdir(parents=True, exist_ok=True, mode=0o700)
    key = access / "key"
    key.touch(mode=0o600)
    key.write_bytes(ssh.private_key)
    transport = []
    host_keys = ssh.host_keys
    if endpoint:
        if not valid_endpoint(endpoint, instance):
            raise RunnerProtocolError("Invalid Namespace SSH service endpoint.")
        command = [
            sys.executable,
            "-I",
            "-m",
            "secondshift.runner.backends.namespace_ssh",
            instance,
            endpoint,
        ]
        host_keys = (asyncio.run(service_host_key(command)),)
        transport.append("  ProxyCommand " + shlex.join(command))
    known = ssh.host if ssh.port == 22 else f"[{ssh.host}]:{ssh.port}"
    (access / "known_hosts").write_text(
        "".join(f"{known} {line}\n" for line in host_keys)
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
                *transport,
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
