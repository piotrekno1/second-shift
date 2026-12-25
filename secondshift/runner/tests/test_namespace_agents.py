"""Claude Code and Codex on a session's own host, such as a Namespace VM."""

import json
import socket
import subprocess
import sys
import urllib.request
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, BinaryIO

import pytest

from secondshift.agent.image import inbox as program
from secondshift.agent.image.egress import ALLOWED_HOSTS, REGISTRY_HOSTS
from secondshift.runner import agents, inbox
from secondshift.runner.agent_credentials import provisioning_public_key
from secondshift.runner.agent_images import AGENT_IMAGES, agents_configured
from secondshift.runner.backends import SandboxHost, SandboxHosts, get_hosts
from secondshift.runner.backends.namespace import NamespaceHosts, VmShape, vm_shape
from secondshift.runner.egress import PROXY_IMAGE
from secondshift.runner.relay import relay_enabled
from secondshift.runner.schemas import SessionInput
from secondshift.runner.services import DockerRunnerService
from secondshift.runner.tests.factories import SESSION_ID, SPEC, make_session
from secondshift.runner.tests.fakes import RecordingHost
from secondshift.runner.tests.test_namespace import TOKEN, FakeNamespace
from secondshift.runner_protocol.agents import AGENT_BROKER_PATH, AgentBackend
from secondshift.runner_protocol.credentials import encrypt_agent_auth
from secondshift.runner_protocol.environments import SandboxIsolation
from secondshift.runner_protocol.relay import RelayedAnswer
from secondshift.runner_protocol.schemas import AgentCheckInput, AgentInput
from secondshift.runner_protocol.sessions import RunnerProtocolError, RunnerSessionSpec

NETWORK = "secondshift-agents"
INBOX_URL = "http://172.31.0.9:8001/gateway/agent/mcp"
CLAUDE_LOGIN = "sk-ant-oat01-test-subscription-token"
CODEX_LOGIN = json.dumps(
    {"auth_mode": "chatgpt", "tokens": {"access_token": "old", "refresh_token": "a"}}
)
REFRESHED = json.dumps(
    {"auth_mode": "chatgpt", "tokens": {"access_token": "new", "refresh_token": "b"}}
)
DONE = {"reason": "completed", "succeeded": True, "report": "Done."}


def completed(code: int = 0, stdout: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess([], code, stdout, "")


class AgentVm(RecordingHost):
    """A VM's Docker. It has no agent network or proxy yet, and every
    container it is asked about sits on the agent network."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, ...]] = []
        self.streamed: list[tuple[list[str], dict[str, Any]]] = []
        self.agent: Any = None

    def run(
        self, *arguments: str, timeout: float = 0
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append(arguments)
        if arguments[:2] == ("network", "inspect"):
            return completed(1)
        if arguments[-2:-1] == ("{{json .NetworkSettings.Networks}}",):
            return completed(0, json.dumps({NETWORK: {"IPAddress": "172.31.0.2"}}))
        if arguments[:2] == ("container", "inspect"):
            return completed(1)
        return completed()

    def stream(
        self,
        arguments: Sequence[str],
        output: BinaryIO,
        timeout: float,
        stdin: bytes | None = None,
        keep_stderr: bool = True,
    ) -> int:
        self.streamed.append((list(arguments), json.loads(stdin or b"{}")))
        if self.agent:
            self.agent()
        output.write(json.dumps(DONE).encode())
        return 0


class OwnHosts(SandboxHosts):
    """Each session and check on the one fake VM."""

    proxies_per_session = True

    @classmethod
    def isolation(cls) -> SandboxIsolation:
        return SandboxIsolation.NAMESPACE

    def __init__(self, vm: AgentVm) -> None:
        self.vm = vm
        self.checks = 0

    def verify(self, images: Sequence[str]) -> None:
        return None

    def open(self, spec: RunnerSessionSpec) -> SandboxHost:
        return self.vm

    def attach(self, session_id: str) -> SandboxHost:
        return self.vm

    def close(self, session_id: str) -> None:
        return None

    @contextmanager
    def check_host(self) -> Iterator[SandboxHost]:
        self.checks += 1
        yield self.vm


@pytest.fixture
def vm(settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> AgentVm:
    settings.RUNNER_WORK_ROOT = tmp_path / "work"
    settings.AGENT_AUTH_ROOT = tmp_path / "work" / "agent-auth"
    settings.AGENT_BROKER_URL = "http://172.30.0.3:8001/gateway/agent/mcp"
    settings.AGENT_RELAY_PORT = 8003
    settings.AGENT_NETWORK = NETWORK
    host = AgentVm()
    monkeypatch.setattr(agents, "get_hosts", lambda: OwnHosts(host))

    @contextmanager
    def fake_inbox(vm: SandboxHost, folder: Path, network: str) -> Iterator[str]:
        assert (vm, network) == (host, NETWORK)
        yield INBOX_URL

    monkeypatch.setattr(agents, "session_inbox", fake_inbox)
    return host


def run_input(backend: str, login: str, key: str) -> AgentInput:
    return AgentInput(
        backend=backend,
        credential_key=key * 32,
        auth=encrypt_agent_auth(provisioning_public_key(), login),
        broker_token="broker-token",
        prompt="Read the skill.",
        max_turns=5,
        token_budget=1000,
        timeout_seconds=60,
    )


@pytest.mark.django_db
def test_a_run_on_a_vm_has_its_proxy_inbox_and_login_there(
    vm: AgentVm, tmp_path: Path, settings: Any
) -> None:
    make_session(tmp_path / "work")
    session = tmp_path / "work" / "sessions" / SESSION_ID
    copy = session / "agent-login"
    login = settings.AGENT_AUTH_ROOT / ("b" * 32) / "auth.json"

    def refresh() -> None:
        # Codex refreshed its login on the VM.
        (copy / "auth.json").write_text(REFRESHED)

    vm.agent = refresh
    result = agents.execute_agent(SESSION_ID, run_input("codex", CODEX_LOGIN, "b"))

    assert result.reason == "completed"
    ((command, configuration),) = vm.streamed
    assert command[command.index("--entrypoint=python3") + 1] == AGENT_IMAGES["codex"]
    # The login, the wrapper and the proxy are the VM's copies.
    assert f"--mount=type=bind,src=/host{copy},dst=/auth" in command
    assert any(
        flag.endswith("dst=/opt/secondshift,readonly") and "=/host" in flag
        for flag in command
    )
    assert "--env=HTTPS_PROXY=http://172.31.0.2:3128" in command
    assert f"--network={NETWORK}" in command
    # Tool calls go to the inbox beside it, which the proxy doesn't carry.
    assert "--env=NO_PROXY=172.31.0.9" in command
    assert configuration["broker_url"] == INBOX_URL
    assert "broker-token" not in str(command)
    assert ("network", "create", "--internal", NETWORK) in vm.calls
    puts = [name for step, name in vm.steps if step == "put"]
    assert {"agent-proxy", "agent-login"} <= set(puts)
    # The refreshed login replaces the runner's, for the login's next run.
    assert login.read_text() == REFRESHED
    # It is read, so nothing writes into the session's folder once the agent
    # ends. A stop may be removing that folder.
    assert ("get", "agent-login") not in vm.steps
    assert (login.stat().st_mode & 0o777) == 0o600

    with pytest.raises(RunnerProtocolError, match="not be repeated"):
        agents.execute_agent(SESSION_ID, run_input("codex", CODEX_LOGIN, "b"))


@pytest.mark.django_db
def test_a_run_on_an_api_key_puts_no_login_on_the_vm(
    vm: AgentVm, tmp_path: Path, settings: Any
) -> None:
    make_session(tmp_path / "work")
    request = AgentInput(
        backend="codex",
        broker_token="broker-token",
        model_token="ssrt_model",
        model="gpt-5",
        prompt="Read the skill.",
        max_turns=5,
        token_budget=1000,
        timeout_seconds=60,
    )

    assert agents.execute_agent(SESSION_ID, request).reason == "completed"

    ((command, configuration),) = vm.streamed
    assert not any(
        "dst=/auth" in item or "agent-credential" in item for item in command
    )
    assert "ssrt_model" not in str(command)
    # Model calls go to the inbox, as tool calls do.
    root = INBOX_URL.removesuffix(AGENT_BROKER_PATH)
    assert configuration["model_url"] == f"{root}gateway/openai/v1"
    assert configuration["model_token"] == "ssrt_model"
    assert not settings.AGENT_AUTH_ROOT.exists()
    session = tmp_path / "work" / "sessions" / SESSION_ID
    assert not (session / "agent-login").exists()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("backend", "login", "written"),
    [
        # Claude Code's login never changes, so nothing comes back.
        ("claude_code", CLAUDE_LOGIN, "anything"),
        # What comes back must still be a Codex login.
        ("codex", CODEX_LOGIN, "not a login"),
        ("codex", CODEX_LOGIN, json.dumps({"tokens": "none"})),
        ("codex", CODEX_LOGIN, "x" * (agents.MAX_LOGIN_BYTES + 1)),
    ],
)
def test_only_a_refreshed_codex_login_comes_back_from_the_vm(
    vm: AgentVm, tmp_path: Path, settings: Any, backend: str, login: str, written: str
) -> None:
    make_session(tmp_path / "work")
    name = "auth.json" if backend == "codex" else "claude-token"
    copy = tmp_path / "work" / "sessions" / SESSION_ID / "agent-login" / name
    vm.agent = lambda: copy.write_text(written)

    agents.execute_agent(SESSION_ID, run_input(backend, login, "c"))

    assert (settings.AGENT_AUTH_ROOT / ("c" * 32) / name).read_text() == login


def test_codex_runs_on_vms_take_turns_with_a_login(
    settings: Any, tmp_path: Path
) -> None:
    settings.RUNNER_WORK_ROOT = tmp_path
    codex = AgentCheckInput(backend="codex", credential_key="e" * 32, auth="sealed")
    claude = AgentCheckInput(
        backend="claude_code", credential_key="e" * 32, auth="sealed"
    )

    with agents.one_run_per_login(codex, 0):
        with (
            pytest.raises(RunnerProtocolError, match="Another run is using"),
            agents.one_run_per_login(codex, 0),
        ):
            pass
        # Claude Code's login never changes, so its runs don't wait.
        with agents.one_run_per_login(claude, 0):
            pass
    with agents.one_run_per_login(codex, 0):
        pass


def test_a_check_on_a_vm_runs_there_and_leaves_nothing(
    vm: AgentVm, settings: Any
) -> None:
    request = AgentCheckInput(
        backend="claude_code",
        credential_key="f" * 32,
        auth=encrypt_agent_auth(provisioning_public_key(), CLAUDE_LOGIN),
    )

    result = agents.check_agent(request)

    assert result.reason == "completed"
    ((command, configuration),) = vm.streamed
    assert "broker_url" not in configuration
    assert any(
        flag.startswith("--mount=type=bind,src=/host") and flag.endswith("dst=/auth")
        for flag in command
    )
    assert (
        command[command.index("--entrypoint=python3") + 1]
        == AGENT_IMAGES["claude_code"]
    )
    # The check's folders on the runner are gone.
    checks = settings.RUNNER_WORK_ROOT.resolve() / "checks"
    assert not checks.exists() or not any(checks.iterdir())


# What the runner does with the calls the inbox hands it.


class InboxHost(RecordingHost):
    """Runs the real inbox program here, as a VM's Docker would."""

    def __init__(self, port: int) -> None:
        super().__init__()
        self.port = port
        self.started: list[list[str]] = []

    def start(self, arguments: Sequence[str]) -> "subprocess.Popen[bytes]":
        self.started.append(list(arguments))
        code = (
            f"import sys; sys.path.insert(0, {str(Path(program.__file__).parent)!r}); "
        )
        code += f"import inbox; inbox.main({self.port})"
        return subprocess.Popen(
            [sys.executable, "-I", "-c", code],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )

    def run(
        self, *arguments: str, timeout: float = 0
    ) -> subprocess.CompletedProcess[str]:
        self.steps.append(("docker", arguments[0]))
        if arguments[-2:-1] == ("{{json .NetworkSettings.Networks}}",):
            return completed(0, json.dumps({NETWORK: {"IPAddress": "172.31.0.9"}}))
        return completed()


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_the_inbox_passes_calls_to_the_relay_and_ends_with_the_block(
    settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.RUNNER_WORK_ROOT = tmp_path
    port = free_port()
    host = InboxHost(port)
    seen: list[tuple[str, str, bytes, str]] = []

    def relayed(
        path: str, token: str, body: bytes, headers: dict[str, str]
    ) -> RelayedAnswer:
        seen.append((path, token, body, headers.get("anthropic-beta", "")))
        kind = {"content-type": "text/event-stream"}
        return RelayedAnswer(200, b'{"result": "from the worker"}', kind)

    monkeypatch.setattr(inbox, "accept_call", relayed)

    with inbox.session_inbox(host, tmp_path / "inbox", NETWORK) as broker:
        assert broker == "http://172.31.0.9:8001/gateway/agent/mcp"
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/gateway/agent/mcp",
            data=b'{"call": 1}',
            headers={"Authorization": "Bearer broker-token"},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            assert response.read() == b'{"result": "from the worker"}'
        # A model call, larger than a tool call may be.
        prompt = b"x" * (2 * 1024 * 1024)
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/gateway/anthropic/v1/messages?beta=true",
            data=prompt,
            headers={"Authorization": "Bearer ssrt_model", "Anthropic-Beta": "one"},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            assert response.headers["Content-Type"] == "text/event-stream"

    assert seen == [
        (AGENT_BROKER_PATH, "broker-token", b'{"call": 1}', ""),
        ("gateway/anthropic/v1/messages", "ssrt_model", prompt, "one"),
    ]
    (command,) = host.started
    assert command[:4] == ["run", "--rm", "--interactive", "--name"]
    assert "--read-only" in command and f"--network={NETWORK}" in command
    assert command[-2:] == [PROXY_IMAGE, "/proxy/inbox.py"]
    assert (tmp_path / "inbox" / "inbox.py").read_bytes() == Path(
        program.__file__
    ).read_bytes()
    # Nothing answers once the block is over.
    with pytest.raises(OSError):
        urllib.request.urlopen(f"http://127.0.0.1:{port}/", data=b"{}", timeout=2)


def test_an_inbox_that_never_starts_fails_the_run(
    settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.RUNNER_WORK_ROOT = tmp_path
    monkeypatch.setattr(inbox, "READY_SECONDS", 1)

    class Silent(InboxHost):
        def start(self, arguments: Sequence[str]) -> "subprocess.Popen[bytes]":
            return subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
            )

    with (
        pytest.raises(RunnerProtocolError, match="inbox did not start"),
        inbox.session_inbox(Silent(0), tmp_path / "inbox", NETWORK),
    ):
        pass


# What the VM is made with.


def test_a_vm_for_a_cli_agent_reaches_its_providers_and_fits_two_containers(
    settings: Any,
) -> None:
    settings.RUNNER_CPUS = 2.0
    settings.RUNNER_MEMORY = 2 * 1024**3
    fake = FakeNamespace()

    fake.api().create(replace(SPEC, agent=AgentBackend.CODEX, setup=("npm ci",)))

    ((_, body),) = fake.calls
    (rule,) = body["networkPolicy"]["egress"]["rules"]
    assert rule["matcher"]["matchDomains"] == [*REGISTRY_HOSTS, *sorted(ALLOWED_HOSTS)]
    # The sandbox and the agent each get 2 GiB, plus 2 for Docker and the VM.
    assert (body["shape"]["virtualCpu"], body["shape"]["memoryMegabytes"]) == (2, 8192)


def test_a_vm_for_the_built_in_agent_still_reaches_nothing() -> None:
    fake = FakeNamespace()
    fake.api().create(SPEC)
    ((_, body),) = fake.calls
    (rule,) = body["networkPolicy"]["egress"]["rules"]
    assert rule["matcher"]["matchDomains"] == ["nothing.invalid"]


def test_vm_sizes_count_every_container() -> None:
    assert vm_shape(2, 2 * 1024**3, 2) == VmShape(2, 8)
    assert vm_shape(2, 512 * 1024**2, 2) == VmShape(2, 4)


def test_a_check_vm_reaches_only_the_providers_and_is_destroyed(
    settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.RUNNER_WORK_ROOT = tmp_path
    fake = FakeNamespace()
    hosts = NamespaceHosts(fake.api())
    monkeypatch.setattr(hosts, "connect", lambda instance: RecordingHost())

    with pytest.raises(RuntimeError, match="check failed"), hosts.check_host():
        raise RuntimeError("check failed")

    assert fake.methods() == ["CreateInstance", "DescribeInstance", "DestroyInstance"]
    body = fake.calls[0][1]
    assert body["labels"][0]["name"] == "secondshift-check"
    (rule,) = body["networkPolicy"]["egress"]["rules"]
    assert rule["matcher"]["matchDomains"] == sorted(ALLOWED_HOSTS)
    deadline = datetime.fromisoformat(body["deadline"])
    assert deadline - datetime.now(UTC) < timedelta(minutes=16)


@pytest.mark.django_db
def test_vms_run_cli_agents_with_no_relay_port_or_broker_url(settings: Any) -> None:
    settings.RUNNER_SANDBOX_BACKEND = "namespace"
    settings.RUNNER_NAMESPACE_TOKEN = TOKEN
    settings.AGENT_BROKER_URL = ""
    settings.AGENT_RELAY_PORT = 0
    assert agents_configured(get_hosts()) is True
    assert relay_enabled() is True


def test_a_session_for_a_cli_agent_pulls_its_images_at_start(
    settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pulled: list[str] = []
    monkeypatch.setattr(
        DockerRunnerService,
        "pull_image",
        lambda self, host, image: pulled.append(image),
    )
    service = DockerRunnerService(OwnHosts(AgentVm()))
    monkeypatch.setattr(agents, "get_hosts", lambda: service.hosts)
    for name in ("unpack_source", "record_workspace_commit"):
        monkeypatch.setattr(f"secondshift.runner.services.{name}", lambda *a: None)
    monkeypatch.setattr(service, "prepare_workspace_permissions", lambda path: None)
    workspace = tmp_path / "workspace"
    workspace.mkdir()

    service.prepare_sandbox(
        service.hosts.vm, replace(SPEC, agent="claude_code"), "python", "box", workspace
    )
    assert pulled == ["python", AGENT_IMAGES["claude_code"], PROXY_IMAGE]

    pulled.clear()
    service.prepare_sandbox(service.hosts.vm, SPEC, "python", "box", workspace)
    assert pulled == ["python"]


def test_the_session_spec_names_its_agent() -> None:
    payload = SessionInput(
        run_id=7,
        session_key="7" * 32,
        repository="example/project",
        commit_sha="a" * 40,
        environment="python",
        source_sha256="d" * 64,
        agent="codex",
    )
    spec = RunnerSessionSpec(**payload.model_dump())
    assert spec.agent is AgentBackend.CODEX
    with pytest.raises(ValueError):
        replace(SPEC, agent="something-else")
