"""Sessions on E2B sandboxes: what the runner asks for, and what it accepts back."""

import io
import re
import select
import shlex
import socket
import subprocess
import tarfile
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest
from e2b import CommandExitException, CommandResult, SandboxException

from secondshift.agent.image.egress import ALLOWED_HOSTS, REGISTRY_HOSTS
from secondshift.docker.commands import DockerError
from secondshift.runner import setup
from secondshift.runner.backends import e2b, vm
from secondshift.runner.backends.base import RunnerConfigurationError
from secondshift.runner.backends.e2b import (
    E2BApi,
    E2BHost,
    E2BHosts,
    pull_script,
    template_size,
    template_tag,
)
from secondshift.runner.models import RunnerSession
from secondshift.runner.tests.test_namespace import VmDocker, tar_with
from secondshift.runner_protocol.sessions import RunnerProtocolError, RunnerSessionSpec

API_KEY = "e2b_secret-key"
SPEC = RunnerSessionSpec(
    run_id=7,
    session_key="7" * 32,
    repository="example/project",
    commit_sha="a" * 40,
    environment="python",
    source_sha256="d" * 64,
    time_limit_seconds=1800,
)
SESSION_ID = SPEC.session_id
IMAGES = ["python:3.13-slim@sha256:ab", "proxy@sha256:ef"]


@dataclass
class Listed:
    sandbox_id: str


@dataclass
class Build:
    tags: list[str]


@dataclass
class Page:
    items: list[Any]

    def next_items(self) -> list[Listed]:
        return self.items


@dataclass
class FakeSandboxApi:
    """Stands in for E2B's Sandbox class methods, and records each call."""

    calls: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    listed: list[Listed] = field(default_factory=list)
    builds: list[Build] = field(default_factory=list)
    refuse: Exception | None = None

    def call(self, method: str, **arguments: Any) -> None:
        self.calls.append((method, arguments))
        if self.refuse is not None:
            raise self.refuse

    def create(self, template: str, **arguments: Any) -> Any:
        self.call("create", template=template, **arguments)
        return Listed("sbx1")

    def list_sandboxes(self, **arguments: Any) -> Page:
        self.call("list", **arguments)
        return Page(self.listed)

    def list_builds(self, template: str, **arguments: Any) -> Page:
        self.call("list_builds", template=template, **arguments)
        return Page(self.builds)

    def connect(self, sandbox_id: str, **arguments: Any) -> str:
        self.call("connect", sandbox_id=sandbox_id, **arguments)
        return f"sandbox {sandbox_id}"

    def kill(self, sandbox_id: str, **arguments: Any) -> None:
        self.call("kill", sandbox_id=sandbox_id, **arguments)

    def methods(self) -> list[str]:
        return [method for method, _ in self.calls]


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeSandboxApi:
    api = FakeSandboxApi()
    monkeypatch.setattr(e2b.Sandbox, "create", api.create)
    monkeypatch.setattr(e2b.Sandbox, "list", api.list_sandboxes)
    monkeypatch.setattr(e2b.Sandbox, "connect", api.connect)
    monkeypatch.setattr(e2b.Sandbox, "kill", api.kill)
    monkeypatch.setattr(e2b.Template, "list_builds", api.list_builds)
    monkeypatch.setattr(e2b, "E2BHost", lambda sandbox: sandbox)
    return api


def session(tmp_path: Path, **fields: Any) -> RunnerSession:
    return RunnerSession.objects.create(
        session_id=SESSION_ID,
        run_id=7,
        repository="example/project",
        commit_sha="a" * 40,
        image="python",
        source_sha256="d" * 64,
        container_name="secondshift-run-7",
        workspace_path=str(tmp_path / "sessions" / SESSION_ID / "workspace"),
        status=RunnerSession.Status.ACTIVE,
        **fields,
    )


def test_a_sandbox_has_no_way_out_no_dns_and_no_way_in(fake: FakeSandboxApi) -> None:
    assert E2BApi(API_KEY, "tpl").create(SPEC) == "sbx1"

    ((method, arguments),) = fake.calls
    assert method == "create"
    assert arguments["template"] == "tpl"
    assert arguments["api_key"] == API_KEY
    assert arguments["network"] == {
        "deny_out": ["0.0.0.0/0"],
        "allow_public_traffic": False,
        "expose_localhost_ports": False,
    }
    assert arguments["metadata"] == {"secondshift-session": SESSION_ID}
    # The session's setup, run and margin, after which E2B kills it.
    assert arguments["timeout"] == 3600
    assert arguments["lifecycle"] == {"on_timeout": "kill"}
    assert arguments["idempotency_key"] == f"secondshift-session-{SESSION_ID}"


def test_a_sandbox_for_setup_reaches_only_the_registries_and_no_dns_server(
    fake: FakeSandboxApi,
) -> None:
    E2BApi(API_KEY, "tpl").create(replace(SPEC, setup=("npm ci",)))

    ((_, arguments),) = fake.calls
    network = arguments["network"]
    assert network["allow_out"] == list(REGISTRY_HOSTS)
    assert network["deny_out"] == ["0.0.0.0/0"]
    # Left out, E2B lets every packet to 8.8.8.8 through.
    assert network["dns_servers"] == []


def test_a_login_check_sandbox_reaches_only_the_providers(fake: FakeSandboxApi) -> None:
    E2BApi(API_KEY, "tpl").create_check("check-1")

    ((_, arguments),) = fake.calls
    assert arguments["network"]["allow_out"] == sorted(ALLOWED_HOSTS)
    assert arguments["network"]["dns_servers"] == []
    assert arguments["metadata"] == {"secondshift-check": "check-1"}
    assert arguments["timeout"] == 15 * 60


def test_a_refusal_gives_e2bs_reason_but_never_the_key(fake: FakeSandboxApi) -> None:
    fake.refuse = SandboxException(f"timeout over the plan's limit for {API_KEY}")

    with pytest.raises(RunnerProtocolError) as raised:
        E2BApi(API_KEY, "tpl").create(SPEC)

    assert "timeout over the plan's limit" in str(raised.value)
    assert API_KEY not in str(raised.value)


def test_a_runner_whose_key_e2b_refuses_does_not_start(fake: FakeSandboxApi) -> None:
    fake.refuse = SandboxException("401: invalid API key")

    with pytest.raises(RunnerConfigurationError, match="invalid API key"):
        E2BHosts(E2BApi(API_KEY, "tpl")).verify(IMAGES)


def test_a_runner_starts_on_a_template_built_with_its_images_and_size(
    fake: FakeSandboxApi,
) -> None:
    fake.builds = [Build([e2b.DEFAULT_TAG, template_tag(IMAGES)])]

    E2BHosts(E2BApi(API_KEY, "tpl")).verify(IMAGES)

    assert (
        "list_builds",
        {"template": "tpl", "tags": ["default"], "api_key": API_KEY},
    ) in fake.calls


@pytest.mark.parametrize(
    "change",
    [
        {"images": [*IMAGES, "node:24@sha256:cd"]},
        {"RUNNER_MEMORY": 4 * 1024**3},
        {"RUNNER_CPUS": 4},
    ],
)
def test_a_runner_does_not_start_on_a_template_built_with_other_images_or_size(
    fake: FakeSandboxApi, settings: Any, change: dict[str, Any]
) -> None:
    fake.builds = [Build([e2b.DEFAULT_TAG, template_tag(IMAGES)])]
    images = change.pop("images", IMAGES)
    for name, value in change.items():
        setattr(settings, name, value)

    with pytest.raises(RunnerConfigurationError, match="Build it with e2b_template"):
        E2BHosts(E2BApi(API_KEY, "tpl")).verify(images)


def test_a_runner_does_not_start_without_its_template(fake: FakeSandboxApi) -> None:
    with pytest.raises(RunnerConfigurationError, match="Build it with e2b_template"):
        E2BHosts(E2BApi(API_KEY, "tpl")).verify(IMAGES)


def test_the_tag_names_the_images_whatever_their_order() -> None:
    assert template_tag(IMAGES) == template_tag(IMAGES[::-1])
    assert re.fullmatch(r"fit-[0-9a-f]{16}", template_tag(IMAGES))


def test_a_sandbox_is_found_by_its_session_label(fake: FakeSandboxApi) -> None:
    fake.listed = [Listed("sbx0")]

    assert E2BApi(API_KEY, "tpl").find(SESSION_ID) == "sbx0"
    _, listed = fake.calls[0]
    assert listed["query"].metadata == {"secondshift-session": SESSION_ID}


def test_reaching_a_sandbox_leaves_its_timeout_alone(fake: FakeSandboxApi) -> None:
    E2BApi(API_KEY, "tpl").connect("sbx1")

    # Connecting with a timeout would move the sandbox's own.
    assert fake.calls == [("connect", {"sandbox_id": "sbx1", "api_key": API_KEY})]


def test_a_sandbox_id_from_e2b_must_look_like_one(fake: FakeSandboxApi) -> None:
    with pytest.raises(RunnerProtocolError, match="invalid sandbox ID"):
        E2BApi(API_KEY, "tpl").connect("../other")
    assert fake.calls == []


def test_a_login_check_sandbox_is_killed_when_the_check_ends(
    fake: FakeSandboxApi,
) -> None:
    hosts = E2BHosts(E2BApi(API_KEY, "tpl"))

    with pytest.raises(ValueError), hosts.check_host():
        raise ValueError

    assert fake.methods() == ["create", "connect", "kill"]


class FakeHandle:
    """A command in the sandbox: a local process, or a scripted answer."""

    def __init__(
        self,
        pid: int,
        process: "subprocess.Popen[bytes] | None" = None,
        answer: tuple[int, str, str] = (0, "", ""),
        hang: bool = False,
    ) -> None:
        self.pid = pid
        self.process = process
        self.answer = answer
        self.killed = threading.Event()
        self.hang = hang

    def wait(
        self,
        on_stdout: Callable[[str], None] | None = None,
        on_stderr: Callable[[str], None] | None = None,
    ) -> CommandResult[str]:
        if self.process is not None:
            assert self.process.stdout is not None
            for line in self.process.stdout:
                if on_stdout:
                    on_stdout(line.decode())
            code, stdout, stderr = self.process.wait(), "", ""
        else:
            if self.hang:
                self.killed.wait()
            code, stdout, stderr = self.answer
            if stdout and on_stdout:
                on_stdout(stdout)
            if stderr and on_stderr:
                on_stderr(stderr)
        if code:
            raise CommandExitException(stderr, stdout, code, None)
        return CommandResult(stderr, stdout, code, None)

    def kill(self) -> bool:
        self.killed.set()
        if self.process is not None:
            self.process.kill()
        return True


class FakeCommands:
    """E2B's commands. Docker is answered by a script, anything else runs here."""

    def __init__(self, docker: Callable[[list[str]], Any]) -> None:
        self.docker = docker
        self.started: list[tuple[str, str | None, bool | None]] = []
        self.inputs: dict[int, list[bytes]] = {}
        self.closed: list[int] = []
        self.handles: dict[int, FakeHandle] = {}

    def run(
        self,
        command: str,
        background: bool = False,
        stdin: bool | None = None,
        user: str | None = None,
        timeout: float = 60,
    ) -> FakeHandle:
        assert background
        assert timeout == 0
        self.started.append((command, user, stdin))
        pid = len(self.started)
        words = shlex.split(command)
        answer = self.docker(words[1:]) if words[0] == "docker" else words
        if isinstance(answer, list):
            # A command to run here, such as tar or cat.
            process = subprocess.Popen(
                answer, stdin=subprocess.PIPE, stdout=subprocess.PIPE
            )
            handle = FakeHandle(pid, process)
        elif answer == "hang":
            handle = FakeHandle(pid, hang=True)
        else:
            handle = FakeHandle(pid, answer=answer)
        self.handles[pid] = handle
        return handle

    def send_stdin(self, pid: int, data: bytes) -> None:
        self.inputs.setdefault(pid, []).append(data)
        process = self.handles[pid].process
        if process is not None and process.stdin is not None:
            process.stdin.write(data)
            process.stdin.flush()

    def close_stdin(self, pid: int) -> None:
        self.closed.append(pid)
        process = self.handles[pid].process
        if process is not None and process.stdin is not None:
            process.stdin.close()


class FakeFiles:
    """E2B's files, on this machine's own paths."""

    def __init__(self) -> None:
        self.users: list[str | None] = []

    def write(self, path: str, data: Any, user: str | None = None) -> None:
        self.users.append(user)
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_bytes(data.read())

    def read(self, path: str, format: str, user: str | None = None) -> Iterator[bytes]:
        assert format == "stream"
        self.users.append(user)
        try:
            data = Path(path).read_bytes()
        except FileNotFoundError as error:
            raise SandboxException("file not found") from error
        return iter([data[:3], data[3:]])


class FakeSandbox:
    def __init__(self, docker: Callable[[list[str]], Any] = lambda words: (0, "", "")):
        self.commands = FakeCommands(docker)
        self.files = FakeFiles()


def test_repository_words_reach_the_sandbox_as_words_and_run_as_root() -> None:
    sandbox = FakeSandbox(lambda words: (0, "out", "err"))
    argv = ["exec", "box", "sh", "-c", "echo $HOME; rm -rf / && `id`", "'quoted'"]

    completed = E2BHost(sandbox).run(*argv)

    ((command, user, stdin),) = sandbox.commands.started
    # The sandbox's shell splits the one string back into exactly these words.
    assert shlex.split(command) == ["docker", *argv]
    assert user == "root"
    assert not stdin
    assert (completed.returncode, completed.stdout, completed.stderr) == (
        0,
        "out",
        "err",
    )


def test_a_failing_docker_command_returns_its_code_and_output() -> None:
    sandbox = FakeSandbox(lambda words: (125, "", "no such image"))

    completed = E2BHost(sandbox).run("create", "image")

    assert completed.returncode == 125
    assert completed.stderr == "no such image"


def test_a_docker_command_that_outlives_its_timeout_is_killed() -> None:
    sandbox = FakeSandbox(lambda words: "hang")

    with pytest.raises(DockerError, match="timed out"):
        E2BHost(sandbox).run("exec", "box", "sleep", "9", timeout=0.1)

    assert sandbox.commands.handles[1].killed.is_set()


def test_a_streamed_command_that_outlives_its_timeout_is_killed() -> None:
    sandbox = FakeSandbox(lambda words: "hang")

    with pytest.raises(subprocess.TimeoutExpired):
        E2BHost(sandbox).stream(["exec", "box", "sleep"], io.BytesIO(), 0.1)

    assert sandbox.commands.handles[1].killed.is_set()


def test_the_agents_input_never_reaches_its_command_line() -> None:
    sandbox = FakeSandbox(lambda words: (0, '{"result": 1}', "noise"))
    output = io.BytesIO()
    configuration = b'{"broker_token": "secret"}'

    code = E2BHost(sandbox).stream(
        ["run", "-i", "agent"], output, 60, stdin=configuration, keep_stderr=False
    )

    ((command, _, stdin),) = sandbox.commands.started
    assert stdin is True
    assert b"secret" not in command.encode()
    assert sandbox.commands.inputs[1] == [configuration]
    assert sandbox.commands.closed == [1]
    assert (code, output.getvalue()) == (0, b'{"result": 1}')


def test_a_long_running_command_talks_through_a_pipe_the_runner_can_select() -> None:
    sandbox = FakeSandbox(lambda words: ["cat"])

    process = E2BHost(sandbox).start(["run", "-i", "inbox"])

    assert process.stdin is not None and process.stdout is not None
    process.stdin.write(b'{"id": 1}\n')
    process.stdin.flush()
    readable, _, _ = select.select([process.stdout], [], [], 10)
    assert readable
    assert process.stdout.readline() == b'{"id": 1}\n'
    process.stdin.close()
    assert process.wait(timeout=10) == 0
    # The inbox ends with its input, and its output with it.
    assert process.stdout.read() == b""
    assert sandbox.commands.closed == [1]


@pytest.fixture
def sandbox_files(
    settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> E2BHost:
    """A sandbox whose shell and files are this machine's, under tmp_path."""
    settings.RUNNER_WORK_ROOT = tmp_path / "work"
    monkeypatch.setattr(vm, "HOST_ROOT", str(tmp_path / "vm"))
    monkeypatch.setattr(e2b, "TRANSFER_DIR", str(tmp_path / "vm-tmp"))
    (tmp_path / "vm-tmp").mkdir()
    return E2BHost(FakeSandbox())


def test_files_go_to_the_sandbox_and_come_back(
    sandbox_files: E2BHost, tmp_path: Path
) -> None:
    local = tmp_path / "work" / "sessions" / "s" / "workspace"
    (local / "sub").mkdir(parents=True)
    (local / "sub" / "a.txt").write_text("hi")

    sandbox_files.put(local)
    remote = tmp_path / "vm" / "sessions" / "s" / "workspace"
    assert (remote / "sub" / "a.txt").read_text() == "hi"
    (remote / "sub" / "a.txt").write_text("changed in the sandbox")
    (remote / "new.txt").write_text("new")
    sandbox_files.get(local)

    assert (local / "sub" / "a.txt").read_text() == "changed in the sandbox"
    assert (local / "new.txt").read_text() == "new"
    # The archives on the way are gone.
    assert list((tmp_path / "vm-tmp").iterdir()) == []
    assert set(sandbox_files.sandbox.files.users) == {"root"}


def test_a_file_in_the_sandbox_is_read_without_a_copy_on_the_runner(
    sandbox_files: E2BHost, tmp_path: Path
) -> None:
    local = tmp_path / "work" / "sessions" / "s" / "agent-login" / "auth.json"
    remote = tmp_path / "vm" / "sessions" / "s" / "agent-login" / "auth.json"
    remote.parent.mkdir(parents=True)
    remote.write_bytes(b"login")

    assert sandbox_files.read(local, 5) == b"login"
    assert not (tmp_path / "work" / "sessions").exists()
    with pytest.raises(RunnerProtocolError, match="could not read"):
        sandbox_files.read(local, 4)
    with pytest.raises(RunnerProtocolError, match="could not read"):
        sandbox_files.read(local.with_name("missing.json"), 5)


def fetch_archive(host: E2BHost, data: bytes, monkeypatch: pytest.MonkeyPatch) -> None:
    """The sandbox's tar answers with these bytes."""
    monkeypatch.setattr(E2BHost, "shell", lambda self, script, timeout=0: 0)
    monkeypatch.setattr(E2BHost, "download", lambda self, remote: iter([data]))


def test_files_from_a_sandbox_cannot_leave_their_folder(
    sandbox_files: E2BHost, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = tarfile.TarInfo("escape")
    link.type = tarfile.SYMTYPE
    link.linkname = str(tmp_path / "outside")
    through = tarfile.TarInfo("escape/owned.txt")
    through.size = 5
    fetch_archive(
        sandbox_files, tar_with((link, b""), (through, b"owned")), monkeypatch
    )
    local = tmp_path / "work" / "sessions" / "s" / "workspace"

    sandbox_files.get(local)

    assert not (tmp_path / "outside").exists()
    assert not (local / "escape").is_symlink()
    assert (local / "escape" / "owned.txt").read_text() == "owned"


def test_files_from_a_sandbox_have_a_size_limit(
    sandbox_files: E2BHost, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big = tarfile.TarInfo("big.bin")
    big.size = 4096
    fetch_archive(sandbox_files, tar_with((big, b"x" * 4096)), monkeypatch)
    monkeypatch.setattr(e2b, "MAX_FETCHED_BYTES", 1024)

    with pytest.raises(RunnerProtocolError, match="copy files back"):
        sandbox_files.get(tmp_path / "work" / "sessions" / "s" / "workspace")


def answer_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    def getaddrinfo(name: str, port: int, family: int, kind: int) -> list[Any]:
        assert family == socket.AF_INET
        return [(family, kind, 6, "", (f"192.0.2.{len(name)}", port))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


def test_the_proxies_get_their_names_pinned_by_the_runner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answer_dns(monkeypatch)

    flags = E2BHost(FakeSandbox()).proxy_flags()

    names = [*REGISTRY_HOSTS, *sorted(ALLOWED_HOSTS)]
    assert flags == [f"--add-host={name}:192.0.2.{len(name)}" for name in names]


def test_a_name_the_runner_cannot_resolve_fails_the_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def getaddrinfo(*arguments: Any) -> list[Any]:
        raise socket.gaierror("no such name")

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)

    with pytest.raises(RunnerProtocolError, match=r"could not resolve pypi\.org"):
        E2BHost(FakeSandbox()).proxy_flags()


class SandboxDocker(VmDocker):
    """A sandbox's Docker, whose proxies need their names pinned."""

    def proxy_flags(self) -> list[str]:
        return ["--add-host=pypi.org:192.0.2.1"]


@pytest.mark.django_db
def test_setup_in_a_sandbox_goes_through_a_proxy_with_pinned_names(
    settings: Any, tmp_path: Path
) -> None:
    settings.RUNNER_WORK_ROOT = tmp_path
    settings.RUNNER_SETUP_NETWORK = "secondshift-setup"
    host = SandboxDocker()
    record = session(tmp_path, setup=["npm ci"])
    Path(record.workspace_path).mkdir(parents=True)

    setup.session_setup_proxy_address(host, record)

    create = next(call for call in host.calls if call[0] == "create")
    assert "--add-host=pypi.org:192.0.2.1" in create
    assert "--read-only" in create
    assert create[-1] == "--allow-registries"


@pytest.mark.parametrize(
    ("cpus", "memory", "size"),
    [
        (2, 2 * 1024**3, (2, 6144)),
        (0.5, 512 * 1024**2, (1, 3072)),
        (4, 3 * 1024**3, (4, 8192)),
    ],
)
def test_the_template_holds_a_sandbox_and_an_agent_container(
    cpus: float, memory: int, size: tuple[int, int]
) -> None:
    assert template_size(cpus, memory) == size


def test_every_image_is_pulled_into_the_template_or_the_build_fails() -> None:
    script = pull_script(["python:3.13-slim@sha256:ab", "evil; rm -rf /"])

    words = shlex.split(script)
    assert words[:3] == ["sudo", "sh", "-c"]
    inner = words[3]
    assert "docker pull python:3.13-slim@sha256:ab && docker pull 'evil; rm -rf /'" in (
        inner
    )
    assert inner.endswith("exit $status")


def test_a_build_is_tagged_with_what_the_runner_checks_at_startup(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    built: dict[str, Any] = {}
    monkeypatch.setattr(
        e2b.Template, "build", lambda template, name, **options: built.update(options)
    )

    e2b.build_template(API_KEY, "tpl", IMAGES, lambda line: None)

    assert built["tags"] == ["default", template_tag(IMAGES)]
