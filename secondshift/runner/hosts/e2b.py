"""Sandboxes on E2B: a fresh Firecracker VM for each session.

The runner creates the sandbox when a session starts and kills it when the
session stops. Its timeout kills it even if the runner never does. Docker in
the sandbox runs the same server-owned arguments as on the runner's own
machine, and the sandbox is the boundary between sessions. Every image is
baked into the sandbox's template, so a session pulls nothing.

E2B lets all traffic through to the DNS servers a sandbox may use, so a
sandbox gets none. Its firewall matches the names in TLS and HTTP requests, so
the runner resolves the few names its proxies reach and pins them.
"""

import io
import math
import os
import re
import shlex
import shutil
import socket
import subprocess
import tarfile
import tempfile
import threading
import uuid
from collections.abc import Buffer, Callable, Iterator, Sequence
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import IO, BinaryIO

from django.conf import settings
from e2b import (
    ALL_TRAFFIC,
    CommandExitException,
    CommandHandle,
    LogEntry,
    Sandbox,
    SandboxException,
    SandboxNetworkOpts,
    SandboxQuery,
    Template,
)

from secondshift.agent.image.egress import ALLOWED_HOSTS, REGISTRY_HOSTS
from secondshift.docker.commands import DEFAULT_TIMEOUT_SECONDS, DockerError
from secondshift.runner.dao import session_host_instance, set_session_host_instance
from secondshift.runner.hosts.base import (
    RunnerConfigurationError,
    SandboxHost,
    SandboxHosts,
    session_lifetime_seconds,
)
from secondshift.runner_protocol.environments import SandboxIsolation
from secondshift.runner_protocol.sessions import RunnerProtocolError, RunnerSessionSpec

SESSION_LABEL = "secondshift-session"
CHECK_LABEL = "secondshift-check"
# A login check takes about a minute. E2B kills its sandbox after this, even
# if the runner never does.
CHECK_SANDBOX_SECONDS = 15 * 60
# Docker in the sandbox needs root. The commands themselves are the runner's.
ROOT = "root"
# Where the runner's folders go in the sandbox, and their archives on the way.
HOST_ROOT = "/srv/secondshift"
TRANSFER_DIR = "/tmp"
# Folders coming back from a sandbox were written by the sandbox.
MAX_FETCHED_BYTES = 4 * 1024**3
COPY_TIMEOUT_SECONDS = 600
# E2B's sandbox IDs are about 20 lowercase letters and digits.
SANDBOX_ID = re.compile(r"[a-z0-9]{1,64}")
# E2B's idempotency keys: lowercase letters, digits and hyphens.
IDEMPOTENCY_KEY = re.compile(r"[a-z0-9-]{1,255}")
# The longest an error from E2B is kept, for the run's failure reason.
MAX_REASON_LENGTH = 200
# The template: Ubuntu with Docker, started with the sandbox.
TEMPLATE_UBUNTU = "24.04"
START_DOCKER = "sudo sh -c 'dockerd >/var/log/dockerd.log 2>&1 &'"
DOCKER_READY = "sudo docker info >/dev/null 2>&1"
# The sandbox holds the session's sandbox and agent containers, Docker and its
# own system. It gets the sandbox's CPUs, and both containers' memory plus this.
TEMPLATE_EXTRA_MEMORY_GIB = 2


class E2BApi:
    """The few E2B calls the runner makes, all with the runner's API key."""

    def __init__(self, api_key: str, template: str) -> None:
        self.api_key = api_key
        self.template = template

    def failed(self, action: str, error: Exception) -> RunnerProtocolError:
        """E2B's reason for refusing, such as a timeout over the plan's limit."""
        reason = str(error).replace(self.api_key, "***")[:MAX_REASON_LENGTH]
        return RunnerProtocolError(f"E2B could not {action}: {reason}")

    def check(self) -> None:
        try:
            Sandbox.list(limit=1, api_key=self.api_key).next_items()
        except Exception as error:
            raise self.failed("list sandboxes", error) from error

    def create(self, spec: RunnerSessionSpec) -> str:
        # Setup reaches the registries through its proxy in the sandbox, and
        # Claude Code or Codex their provider through theirs. The sandbox's own
        # policy is the second wall, and lasts the whole session.
        domains = [
            *(REGISTRY_HOSTS if spec.setup else ()),
            *(() if spec.agent.uses_model_api else sorted(ALLOWED_HOSTS)),
        ]
        return self.create_sandbox(
            SESSION_LABEL,
            spec.session_id,
            session_lifetime_seconds(spec),
            domains,
        )

    def create_check(self, name: str) -> str:
        """A sandbox for one login check, which reaches only the providers."""
        return self.create_sandbox(
            CHECK_LABEL, name, CHECK_SANDBOX_SECONDS, sorted(ALLOWED_HOSTS)
        )

    def create_sandbox(
        self, label: str, value: str, lifetime: int, domains: Sequence[str]
    ) -> str:
        key = f"{label}-{value}"
        try:
            sandbox = Sandbox.create(
                self.template,
                timeout=lifetime,
                metadata={label: value},
                network=network_options(domains),
                # The default, so a sandbox past its timeout is gone, not paused.
                lifecycle={"on_timeout": "kill"},
                idempotency_key=key if IDEMPOTENCY_KEY.fullmatch(key) else None,
                api_key=self.api_key,
            )
        except Exception as error:
            raise self.failed("create the session's sandbox", error) from error
        return sandbox.sandbox_id

    def find(self, session_id: str) -> str | None:
        """A live sandbox made for this session, by a start that didn't record it."""
        query = SandboxQuery(metadata={SESSION_LABEL: session_id})
        try:
            found = Sandbox.list(query=query, api_key=self.api_key).next_items()
        except Exception as error:
            raise self.failed("list sandboxes", error) from error
        return found[0].sandbox_id if found else None

    def connect(self, sandbox_id: str) -> Sandbox:
        if not SANDBOX_ID.fullmatch(sandbox_id):
            raise RunnerProtocolError("E2B returned an invalid sandbox ID.")
        try:
            # No timeout, which would move the sandbox's own.
            return Sandbox.connect(sandbox_id, api_key=self.api_key)
        except Exception as error:
            raise self.failed("reach the session's sandbox", error) from error

    def kill(self, sandbox_id: str) -> None:
        try:
            Sandbox.kill(sandbox_id, api_key=self.api_key)
        except Exception as error:
            raise self.failed("kill the session's sandbox", error) from error


def network_options(domains: Sequence[str]) -> SandboxNetworkOpts:
    """Everything blocked but these names, with no DNS server and no way in."""
    options: SandboxNetworkOpts = {
        "deny_out": [ALL_TRAFFIC],
        # Sandbox URLs need E2B's token, and nothing on loopback is served.
        "allow_public_traffic": False,
        "expose_localhost_ports": False,
    }
    if domains:
        options["allow_out"] = list(domains)
        # Left out, all traffic to 8.8.8.8 is allowed, DNS queries to any name
        # included.
        options["dns_servers"] = []
    return options


def pinned_hosts(names: Sequence[str]) -> list[str]:
    """--add-host flags for these names, resolved on the runner."""
    flags = []
    for name in names:
        try:
            found = socket.getaddrinfo(name, 443, socket.AF_INET, socket.SOCK_STREAM)
            address = found[0][4][0]
        except (OSError, IndexError) as error:
            raise RunnerProtocolError(
                f"The runner could not resolve {name}."
            ) from error
        flags.append(f"--add-host={name}:{address}")
    return flags


class CommandInput(io.RawIOBase):
    """Writes go to a command's input in the sandbox. Closing ends it."""

    def __init__(self, sandbox: Sandbox, pid: int) -> None:
        super().__init__()
        self.sandbox = sandbox
        self.pid = pid

    def writable(self) -> bool:
        return True

    def write(self, data: Buffer) -> int:
        if self.closed:
            raise ValueError("write to closed input")
        chunk = bytes(data)
        try:
            self.sandbox.commands.send_stdin(self.pid, chunk)
        except SandboxException as error:
            raise OSError("The sandbox's command has ended.") from error
        return len(chunk)

    def close(self) -> None:
        if not self.closed:
            with suppress(SandboxException):
                self.sandbox.commands.close_stdin(self.pid)
        super().close()


class Waiter:
    """Waits for a command in the sandbox on a thread of its own.

    E2B's client reads a command's output only while something waits for it.
    """

    def __init__(
        self,
        handle: CommandHandle,
        on_stdout: Callable[[str], None] | None,
        on_stderr: Callable[[str], None] | None,
        done: Callable[[], None] | None = None,
    ) -> None:
        self.handle = handle
        self.exit_code: int | None = None
        self.error: Exception | None = None
        self.thread = threading.Thread(
            target=self.wait, args=(on_stdout, on_stderr, done), daemon=True
        )
        self.thread.start()

    def wait(
        self,
        on_stdout: Callable[[str], None] | None,
        on_stderr: Callable[[str], None] | None,
        done: Callable[[], None] | None,
    ) -> None:
        try:
            self.exit_code = self.handle.wait(
                on_stdout=on_stdout, on_stderr=on_stderr
            ).exit_code
        except CommandExitException as error:
            self.exit_code = error.exit_code
        except Exception as error:  # raised again by result()
            self.error = error
        finally:
            if done is not None:
                done()

    def result(self, timeout: float | None, command: Sequence[str]) -> int:
        """The exit code. Kills the command if it outlives the timeout."""
        self.thread.join(timeout)
        if self.thread.is_alive():
            with suppress(SandboxException):
                self.handle.kill()
            raise subprocess.TimeoutExpired(list(command), timeout or 0)
        if self.error is not None or self.exit_code is None:
            raise RunnerProtocolError(
                "The session's sandbox could not be reached."
            ) from self.error
        return self.exit_code


class E2BProcess:
    """A docker command the runner keeps talking to, like subprocess.Popen.

    Its output goes through a real pipe, so the runner can select() on it.
    E2B's client decodes output as UTF-8, so only text comes through whole.
    """

    def __init__(self, sandbox: Sandbox, handle: CommandHandle) -> None:
        self.handle = handle
        read_end, self.write_end = os.pipe()
        self.stdout: IO[bytes] | None = os.fdopen(read_end, "rb")
        self.stdin: IO[bytes] | None = io.BufferedWriter(
            CommandInput(sandbox, handle.pid)
        )
        self.waiter = Waiter(handle, self.forward, None, self.end_output)

    def forward(self, chunk: str) -> None:
        with suppress(OSError):
            os.write(self.write_end, chunk.encode())

    def end_output(self) -> None:
        with suppress(OSError):
            os.close(self.write_end)

    def wait(self, timeout: float | None = None) -> int:
        self.waiter.thread.join(timeout)
        if self.waiter.thread.is_alive():
            raise subprocess.TimeoutExpired("docker", timeout or 0)
        return self.waiter.exit_code if self.waiter.exit_code is not None else -1

    def kill(self) -> None:
        with suppress(SandboxException):
            self.handle.kill()


class E2BHost(SandboxHost):
    """One session's sandbox. Docker and file copies go through E2B's API."""

    def __init__(self, sandbox: Sandbox) -> None:
        self.sandbox = sandbox
        self.runtime: list[str] | None = None
        self.pins: list[str] | None = None

    def begin(self, command: Sequence[str], has_input: bool) -> CommandHandle:
        """Start a command as root. It gets one string, so each word is quoted."""
        try:
            return self.sandbox.commands.run(
                shlex.join(command),
                background=True,
                stdin=has_input,
                user=ROOT,
                # The runner keeps its own time.
                timeout=0,
            )
        except SandboxException as error:
            raise RunnerProtocolError(
                "The session's sandbox could not be reached."
            ) from error

    def execute(
        self,
        command: Sequence[str],
        timeout: float,
        stdin: bytes | None = None,
        on_stdout: Callable[[str], None] | None = None,
        on_stderr: Callable[[str], None] | None = None,
    ) -> int:
        handle = self.begin(command, stdin is not None)
        if stdin is not None:
            # The input never appears in the command line.
            stream = CommandInput(self.sandbox, handle.pid)
            try:
                stream.write(stdin)
            finally:
                stream.close()
        return Waiter(handle, on_stdout, on_stderr).result(timeout, command)

    def run(
        self, *arguments: str, timeout: float = DEFAULT_TIMEOUT_SECONDS
    ) -> subprocess.CompletedProcess[str]:
        command = arguments[0] if arguments else ""
        stdout: list[str] = []
        stderr: list[str] = []
        try:
            code = self.execute(
                ["docker", *arguments], timeout, None, stdout.append, stderr.append
            )
        except subprocess.TimeoutExpired as error:
            raise DockerError(f"docker {command} timed out.") from error
        except RunnerProtocolError as error:
            raise DockerError(
                f"docker {command} could not reach the sandbox."
            ) from error
        return subprocess.CompletedProcess(
            ["docker", *arguments], code, "".join(stdout), "".join(stderr)
        )

    def stream(
        self,
        arguments: Sequence[str],
        output: BinaryIO,
        timeout: float,
        stdin: bytes | None = None,
        keep_stderr: bool = True,
    ) -> int:
        def write(chunk: str) -> None:
            output.write(chunk.encode())

        return self.execute(
            ["docker", *arguments],
            timeout,
            stdin,
            write,
            write if keep_stderr else None,
        )

    def start(self, arguments: Sequence[str]) -> E2BProcess:
        return E2BProcess(self.sandbox, self.begin(["docker", *arguments], True))

    def shell(self, script: str, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> int:
        return self.execute(["sh", "-c", script], timeout)

    def path(self, local: Path) -> str:
        root = settings.RUNNER_WORK_ROOT.resolve()
        if not local.is_relative_to(root):
            raise RunnerProtocolError("Only the runner's own folders reach a sandbox.")
        return f"{HOST_ROOT}/{local.relative_to(root).as_posix()}"

    def put(self, local: Path) -> None:
        remote = shlex.quote(self.path(local))
        archive = f"{TRANSFER_DIR}/secondshift-{uuid.uuid4().hex}.tar"
        try:
            with tempfile.TemporaryFile() as data:
                with tarfile.open(fileobj=data, mode="w") as tar:
                    tar.add(local, arcname=".")
                data.seek(0)
                self.sandbox.files.write(archive, data, user=ROOT)
            code = self.shell(
                f"rm -rf {remote} && mkdir -p {remote} && "
                f"tar -C {remote} -xf {archive}; status=$?; rm -f {archive}; "
                "exit $status",
                COPY_TIMEOUT_SECONDS,
            )
        except (OSError, SandboxException, subprocess.TimeoutExpired) as error:
            raise RunnerProtocolError(
                "The runner could not copy files to the sandbox."
            ) from error
        if code:
            raise RunnerProtocolError("The runner could not copy files to the sandbox.")

    def get(self, local: Path) -> None:
        remote = shlex.quote(self.path(local))
        archive = f"{TRANSFER_DIR}/secondshift-{uuid.uuid4().hex}.tar"
        failed = "The runner could not copy files back from the sandbox."
        if local.exists():
            shutil.rmtree(local)
        local.mkdir(parents=True, mode=0o700)
        try:
            if self.shell(f"tar -C {remote} -cf {archive} .", COPY_TIMEOUT_SECONDS):
                raise RunnerProtocolError(failed)
            with tempfile.TemporaryFile() as data:
                copy_limited(self.download(archive), data, MAX_FETCHED_BYTES)
                data.seek(0)
                with tarfile.open(fileobj=data, mode="r") as tar:
                    tar.extractall(local, filter=safe_member)
        except (
            OSError,
            SandboxException,
            tarfile.TarError,
            subprocess.TimeoutExpired,
        ) as error:
            raise RunnerProtocolError(failed) from error
        finally:
            with suppress(RunnerProtocolError, subprocess.TimeoutExpired):
                self.shell(f"rm -f {archive}")

    def download(self, remote: str) -> Iterator[bytes]:
        return iter(self.sandbox.files.read(remote, format="stream", user=ROOT))

    def read(self, local: Path, limit: int) -> bytes:
        data = bytearray()
        try:
            for chunk in self.download(self.path(local)):
                data += chunk
                if len(data) > limit:
                    break
        except SandboxException as error:
            raise RunnerProtocolError(
                "The runner could not read a file in the sandbox."
            ) from error
        if len(data) > limit:
            raise RunnerProtocolError(
                "The runner could not read a file in the sandbox."
            )
        return bytes(data)

    def discard(self, local: Path) -> None:
        with suppress(RunnerProtocolError, subprocess.TimeoutExpired):
            self.shell(f"rm -rf {shlex.quote(self.path(local))}")

    def runtime_flags(self) -> list[str]:
        # The sandbox runs plain Docker, and the sandbox is the boundary.
        if self.runtime is None:
            self.runtime = self.seccomp_flags()
        return self.runtime

    def verify_runtime(self) -> None:
        self.runtime_flags()

    def proxy_flags(self) -> list[str]:
        # The sandbox has no DNS server, so the proxies get the names they reach.
        if self.pins is None:
            self.pins = pinned_hosts([*REGISTRY_HOSTS, *sorted(ALLOWED_HOSTS)])
        return self.pins


def copy_limited(chunks: Iterator[bytes], output: IO[bytes], limit: int) -> None:
    """Fails once more than limit bytes have come."""
    total = 0
    for chunk in chunks:
        total += len(chunk)
        if total > limit:
            raise OSError("The files from the sandbox are too large.")
        output.write(chunk)


def safe_member(member: tarfile.TarInfo, dest: str) -> tarfile.TarInfo | None:
    """The sandbox wrote these files. Leave out what the data filter refuses:
    links and paths that leave the folder, and devices.
    """
    try:
        return tarfile.data_filter(member, dest)
    except tarfile.FilterError:
        return None


def template_size(sandbox_cpus: float, sandbox_memory_bytes: int) -> tuple[int, int]:
    """CPUs and MiB for a sandbox that holds a sandbox and an agent container."""
    gib = sandbox_memory_bytes / 1024**3
    return math.ceil(sandbox_cpus), (
        math.ceil(gib * 2) + TEMPLATE_EXTRA_MEMORY_GIB
    ) * 1024


def pull_script(images: Sequence[str]) -> str:
    """Start Docker for the build step, pull every image, and stop it again."""
    pulls = " && ".join(shlex.join(["docker", "pull", image]) for image in images)
    script = (
        "dockerd >/var/log/dockerd.log 2>&1 & pid=$!; "
        "for i in $(seq 60); do docker info >/dev/null 2>&1 && break; sleep 1; done; "
        f"{pulls or 'true'}; status=$?; kill $pid; wait $pid; exit $status"
    )
    return f"sudo sh -c {shlex.quote(script)}"


def build_template(
    api_key: str, name: str, images: Sequence[str], log: Callable[[str], None]
) -> None:
    """Build the sandbox template, with Docker and these images in it."""
    cpus, memory_mb = template_size(settings.RUNNER_CPUS, settings.RUNNER_MEMORY)
    template = (
        Template()
        .from_ubuntu_image(TEMPLATE_UBUNTU)
        .apt_install(["docker.io"])
        .run_cmd(pull_script(images))
        .set_start_cmd(START_DOCKER, DOCKER_READY)
    )

    def on_log(entry: LogEntry) -> None:
        log(str(entry))

    Template.build(
        template,
        name,
        cpu_count=cpus,
        memory_mb=memory_mb,
        on_build_logs=on_log,
        api_key=api_key,
    )


class E2BHosts(SandboxHosts):
    """A fresh E2B sandbox for each session, and for each login check."""

    proxies_per_session = True

    @classmethod
    def isolation(cls) -> SandboxIsolation:
        return SandboxIsolation.E2B

    def __init__(self, api: E2BApi | None = None) -> None:
        self.api = api or E2BApi(
            settings.RUNNER_E2B_API_KEY, settings.RUNNER_E2B_TEMPLATE
        )

    def verify(self) -> None:
        try:
            self.api.check()
        except RunnerProtocolError as error:
            raise RunnerConfigurationError(str(error)) from error

    def open(self, spec: RunnerSessionSpec) -> SandboxHost:
        session_id = spec.session_id
        sandbox_id = session_host_instance(session_id)
        if not sandbox_id:
            # A start that failed after creating the sandbox left it labelled.
            sandbox_id = self.api.find(session_id) or self.api.create(spec)
            set_session_host_instance(session_id, sandbox_id)
        return E2BHost(self.api.connect(sandbox_id))

    def attach(self, session_id: str) -> SandboxHost:
        sandbox_id = session_host_instance(session_id)
        if not sandbox_id:
            raise RunnerProtocolError("The session has no sandbox.")
        return E2BHost(self.api.connect(sandbox_id))

    def close(self, session_id: str) -> None:
        # A start that crashed before recording its sandbox left it labelled.
        sandbox_id = session_host_instance(session_id) or self.api.find(session_id)
        if sandbox_id:
            self.api.kill(sandbox_id)

    @contextmanager
    def check_host(self) -> Iterator[SandboxHost]:
        sandbox_id = self.api.create_check(f"check-{uuid.uuid4().hex[:12]}")
        try:
            yield E2BHost(self.api.connect(sandbox_id))
        finally:
            self.api.kill(sandbox_id)
