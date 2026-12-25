"""Sessions on Namespace VMs: what the runner asks for, and what it accepts back."""

import io
import json
import shlex
import stat
import subprocess
import tarfile
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from secondshift.agent.image import egress
from secondshift.agent.image.egress import REGISTRY_HOSTS
from secondshift.config.constants import AppEnv, NamespaceTransport
from secondshift.runner import setup
from secondshift.runner.backends import namespace
from secondshift.runner.backends import vm as vm_backend
from secondshift.runner.backends.base import RunnerConfigurationError
from secondshift.runner.backends.namespace import (
    DOCKER_TRANSPORT_ERROR,
    NamespaceApi,
    NamespaceHost,
    NamespaceHosts,
    SshAccess,
    VmShape,
    vm_shape,
    write_access,
)
from secondshift.runner.egress import PROXY_IMAGE
from secondshift.runner.tests.factories import SESSION_ID, SPEC, make_session
from secondshift.runner.tests.fakes import RecordingHost
from secondshift.runner_protocol.sessions import RunnerProtocolError

TOKEN = "nsct_secret-token"
GIB = 1024**3


class FakeNamespace:
    """Answers the Compute API calls the runner makes and records them."""

    def __init__(self, instances: list[dict[str, Any]] | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.instances = instances or []
        self.headers: list[str] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        service, _, method = request.url.path.rpartition("/")
        assert str(request.url).startswith("https://us.compute.namespaceapis.com/")
        assert service == "/namespace.cloud.compute.v1beta.ComputeService"
        body = json.loads(request.content)
        self.calls.append((method, body))
        self.headers.append(request.headers["Authorization"])
        if method == "CreateInstance":
            return httpx.Response(200, json={"metadata": {"instanceId": "vm1"}})
        if method == "ListInstances":
            return httpx.Response(200, json={"instances": self.instances})
        if method == "DescribeInstance":
            return httpx.Response(
                200, json={"metadata": {"instanceId": "vm1", "readyAt": "now"}}
            )
        return httpx.Response(200, json={})

    def api(self) -> NamespaceApi:
        return NamespaceApi(TOKEN, "us", transport=httpx.MockTransport(self.handle))

    def methods(self) -> list[str]:
        return [method for method, _ in self.calls]


def test_every_vm_gets_a_token_that_can_do_nothing_and_no_way_out(
    settings: Any,
) -> None:
    settings.RUNNER_CPUS = 3.0
    settings.RUNNER_MEMORY = 5 * GIB
    fake = FakeNamespace()

    assert fake.api().create(SPEC) == "vm1"

    ((method, body),) = fake.calls
    assert method == "CreateInstance"
    # Left out or empty, the VM's token gets the workspace's defaults, which
    # can run commands in every other VM.
    assert body["workloadPermissions"] == [
        {"resourceType": "tenant", "actions": ["get"]}
    ]
    assert body["networkPolicy"] == {
        "egress": {
            "mode": "BLOCK",
            "rules": [
                {"op": "ALLOW", "matcher": {"matchDomains": ["nothing.invalid"]}}
            ],
        }
    }
    assert body["shape"] == {
        "os": "linux",
        "machineArch": "amd64",
        "virtualCpu": 4,
        "memoryMegabytes": 8192,
    }
    assert body["labels"] == [{"name": "secondshift-session", "value": SESSION_ID}]
    deadline = datetime.fromisoformat(body["deadline"])
    assert abs(deadline - datetime.now(UTC) - timedelta(hours=1)) < timedelta(minutes=1)
    assert fake.headers == [f"Bearer {TOKEN}"]


@pytest.mark.parametrize(
    ("cpus", "memory", "shape"),
    [
        # The defaults: room for Docker and the VM's own system.
        (2, 2 * GIB, VmShape(2, 4)),
        (0.5, 512 * 1024**2, VmShape(2, 4)),
        (1.5, 1536 * 1024**2, VmShape(2, 4)),
        (3, 5 * GIB, VmShape(4, 8)),
        (16, 2 * GIB, VmShape(16, 16)),
        (2, 100 * GIB, VmShape(2, 128)),
    ],
)
def test_the_vm_is_sized_from_the_sandbox_limits(
    cpus: float, memory: int, shape: VmShape
) -> None:
    assert vm_shape(cpus, memory) == shape


@pytest.mark.parametrize(("cpus", "memory"), [(2, 2048 * GIB), (64, 2 * GIB)])
def test_a_runner_with_sandbox_limits_no_vm_fits_does_not_start(
    cpus: float, memory: int
) -> None:
    with pytest.raises(RunnerConfigurationError):
        vm_shape(cpus, memory)


def test_a_refusal_names_the_call_but_never_the_token() -> None:
    api = NamespaceApi(
        TOKEN,
        "us",
        transport=httpx.MockTransport(lambda request: httpx.Response(403, text=TOKEN)),
    )

    with pytest.raises(RunnerProtocolError) as raised:
        api.destroy("vm1")

    assert "DestroyInstance (403)" in str(raised.value)
    assert TOKEN not in str(raised.value)


def test_a_vm_is_found_by_its_session_label_while_it_lives() -> None:
    fake = FakeNamespace(
        [
            {"instanceId": "gone", "status": "DESTROYED"},
            {"instanceId": "vm0", "status": "RUNNING"},
        ]
    )

    assert fake.api().find(SESSION_ID) == "vm0"
    _, listed = fake.calls[0]
    assert listed["labelFilter"] == [
        {"name": "secondshift-session", "value": SESSION_ID, "op": "EQUAL"}
    ]


def test_a_vm_is_destroyed_with_a_reason() -> None:
    fake = FakeNamespace()

    fake.api().destroy("vm1")

    assert fake.calls == [
        (
            "DestroyInstance",
            {"instanceId": "vm1", "reason": "SecondShift session ended"},
        )
    ]


def test_closing_a_session_removes_its_vms_ssh_access(
    settings: Any, tmp_path: Path
) -> None:
    settings.RUNNER_WORK_ROOT = tmp_path
    access = tmp_path / "hosts" / "vm1"
    access.mkdir(parents=True)

    NamespaceHosts(FakeNamespace().api()).forget("vm1")

    assert not access.exists()


def test_repository_words_reach_the_vm_as_words(tmp_path: Path) -> None:
    host = NamespaceHost("vm1", tmp_path)
    argv = ["exec", "box", "sh", "-c", "echo $HOME; rm -rf / && `id`", "'quoted'"]

    command = host.ssh("docker", *argv)

    assert command[:5] == ["ssh", "-F", str(tmp_path / "config"), "vm", "--"]
    # The VM's shell splits the one string back into exactly these words.
    assert shlex.split(command[5]) == ["docker", *argv]


def answer_ssh(
    monkeypatch: pytest.MonkeyPatch, answers: list[tuple[int, str]]
) -> list[list[str]]:
    """Answer each docker call over SSH in turn, and record its words."""
    calls: list[list[str]] = []

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(shlex.split(command[-1])[1:])
        code, stderr = answers.pop(0) if answers else (0, "")
        return subprocess.CompletedProcess(command, code, "", stderr)

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_a_create_dropped_by_the_vms_docker_is_tried_once_more(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = answer_ssh(monkeypatch, [(1, f"Error: {DOCKER_TRANSPORT_ERROR}\n")])

    completed = NamespaceHost("vm1", tmp_path).run("create", "--name", "box", "image")

    assert completed.returncode == 0
    assert calls == [
        ["create", "--name", "box", "image"],
        ["rm", "--force", "box"],
        ["create", "--name", "box", "image"],
    ]


def test_other_docker_failures_on_a_vm_are_not_repeated(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    calls = answer_ssh(monkeypatch, [(1, "Error: No such image: image\n")])
    host = NamespaceHost("vm1", tmp_path)

    assert host.run("create", "--name=box", "image").returncode == 1
    assert calls == [["create", "--name=box", "image"]]


def test_a_transport_error_twice_is_returned(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    error = (1, DOCKER_TRANSPORT_ERROR)
    calls = answer_ssh(monkeypatch, [error, error])

    assert NamespaceHost("vm1", tmp_path).run("start", "box").returncode == 1
    assert calls == [["start", "box"], ["start", "box"]]


def test_ssh_trusts_only_the_vms_own_host_keys(tmp_path: Path) -> None:
    access = tmp_path / "vm1"
    write_access(
        access,
        SshAccess(
            user="vm1",
            host="ssh.example.namespace.so",
            port=22,
            private_key=b"KEY",
            host_keys=("ecdsa-sha2-nistp256 AAAA",),
        ),
    )

    config = (access / "config").read_text()
    assert "StrictHostKeyChecking yes" in config
    assert "GlobalKnownHostsFile /dev/null" in config
    assert f"UserKnownHostsFile {access / 'known_hosts'}" in config
    assert (access / "known_hosts").read_text() == (
        "ssh.example.namespace.so ecdsa-sha2-nistp256 AAAA\n"
    )
    assert stat.S_IMODE((access / "key").stat().st_mode) == 0o600
    with pytest.raises(RunnerProtocolError, match="invalid SSH access"):
        write_access(
            access,
            SshAccess("vm1\n  ProxyCommand evil", "host", 22, b"KEY", ("key",)),
        )


class ShellHost(NamespaceHost):
    """A VM whose shell is this machine's, under a folder standing in for /."""

    def ssh(self, *remote: str) -> list[str]:
        return ["sh", "-c", shlex.join(remote)]


@pytest.fixture
def vm(settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    settings.RUNNER_WORK_ROOT = tmp_path / "work"
    monkeypatch.setattr(vm_backend, "HOST_ROOT", str(tmp_path / "vm"))
    return ShellHost("vm1", tmp_path)


def test_files_go_to_the_vm_and_come_back(vm: ShellHost, tmp_path: Path) -> None:
    local = tmp_path / "work" / "sessions" / "s" / "workspace"
    (local / "sub").mkdir(parents=True)
    (local / "sub" / "a.txt").write_text("hi")

    vm.put(local)
    remote = tmp_path / "vm" / "sessions" / "s" / "workspace"
    (remote / "sub" / "a.txt").write_text("changed in the sandbox")
    (remote / "new.txt").write_text("new")
    vm.get(local)

    assert (local / "sub" / "a.txt").read_text() == "changed in the sandbox"
    assert (local / "new.txt").read_text() == "new"


def test_a_file_on_the_vm_is_read_without_a_copy_on_the_runner(
    vm: ShellHost, tmp_path: Path
) -> None:
    local = tmp_path / "work" / "sessions" / "s" / "agent-login" / "auth.json"
    remote = tmp_path / "vm" / "sessions" / "s" / "agent-login" / "auth.json"
    remote.parent.mkdir(parents=True)
    remote.write_bytes(b"login")

    assert vm.read(local, 5) == b"login"
    assert not (tmp_path / "work" / "sessions").exists()
    with pytest.raises(RunnerProtocolError, match="could not read"):
        vm.read(local, 4)
    with pytest.raises(RunnerProtocolError, match="could not read"):
        vm.read(local.with_name("missing.json"), 5)


def tar_with(*members: tuple[tarfile.TarInfo, bytes]) -> bytes:
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w") as archive:
        for info, content in members:
            archive.addfile(info, io.BytesIO(content))
    return data.getvalue()


def test_files_from_a_vm_cannot_leave_their_folder(
    vm: ShellHost, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    link = tarfile.TarInfo("escape")
    link.type = tarfile.SYMTYPE
    link.linkname = str(tmp_path / "outside")
    through = tarfile.TarInfo("escape/owned.txt")
    through.size = 5
    archive = tmp_path / "evil.tar"
    archive.write_bytes(tar_with((link, b""), (through, b"owned")))
    monkeypatch.setattr(ShellHost, "ssh", lambda self, *remote: ["cat", str(archive)])
    local = tmp_path / "work" / "sessions" / "s" / "workspace"

    vm.get(local)

    assert not (tmp_path / "outside").exists()
    assert not (local / "escape").is_symlink()
    assert (local / "escape" / "owned.txt").read_text() == "owned"


def test_a_virtualenv_from_a_vm_copies_without_its_python_link(
    vm: ShellHost, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    python = tarfile.TarInfo(".venv/bin/python")
    python.type = tarfile.SYMTYPE
    python.linkname = "/usr/local/bin/python3"
    package = tarfile.TarInfo(".venv/lib/package.py")
    package.size = 4
    archive = tmp_path / "venv.tar"
    archive.write_bytes(tar_with((python, b""), (package, b"code")))
    monkeypatch.setattr(ShellHost, "ssh", lambda self, *remote: ["cat", str(archive)])
    local = tmp_path / "work" / "sessions" / "s" / "workspace"

    vm.get(local)

    assert (local / ".venv" / "lib" / "package.py").read_text() == "code"
    assert not (local / ".venv" / "bin" / "python").exists()


def test_files_from_a_vm_have_a_size_limit(
    vm: ShellHost, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    big = tarfile.TarInfo("big.bin")
    big.size = 4096
    archive = tmp_path / "big.tar"
    archive.write_bytes(tar_with((big, b"x" * 4096)))
    monkeypatch.setattr(ShellHost, "ssh", lambda self, *remote: ["cat", str(archive)])
    monkeypatch.setattr(namespace, "MAX_FETCHED_BYTES", 1024)

    with pytest.raises(RunnerProtocolError, match="copy files back"):
        vm.get(tmp_path / "work" / "sessions" / "s" / "workspace")


def test_a_vm_for_setup_reaches_only_the_package_registries() -> None:
    fake = FakeNamespace()

    fake.api().create(replace(SPEC, setup=("npm ci",)))

    ((_, body),) = fake.calls
    (rule,) = body["networkPolicy"]["egress"]["rules"]
    assert body["networkPolicy"]["egress"]["mode"] == "BLOCK"
    assert rule["matcher"]["matchDomains"] == list(REGISTRY_HOSTS)


class VmDocker(RecordingHost):
    """A VM's Docker with no setup network or proxy yet."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[tuple[str, ...]] = []

    def run(
        self, *arguments: str, timeout: float = 0
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append(arguments)
        if arguments[0] == "logs":
            return subprocess.CompletedProcess(arguments, 0, egress.STARTED_EVENT, "")
        missing = arguments[:2] in {("network", "inspect"), ("container", "inspect")}
        if arguments[-2:] == (
            "{{json .NetworkSettings.Networks}}",
            "secondshift-setup-proxy",
        ):
            networks = '{"secondshift-setup": {"IPAddress": "172.18.0.2"}}'
            return subprocess.CompletedProcess(arguments, 0, networks, "")
        return subprocess.CompletedProcess(arguments, 1 if missing else 0, "", "")


@pytest.mark.django_db
def test_setup_on_a_vm_goes_through_a_proxy_on_that_vm(
    settings: Any, tmp_path: Path
) -> None:
    settings.RUNNER_WORK_ROOT = tmp_path
    settings.RUNNER_SETUP_NETWORK = "secondshift-setup"
    host = VmDocker()
    record = make_session(tmp_path, setup=["npm ci"])
    Path(record.workspace_path).mkdir(parents=True)

    assert setup.session_setup_proxy_address(host, record) == "172.18.0.2"

    assert ("put", "proxy") in host.steps
    assert ("network", "create", "--internal", "secondshift-setup") in host.calls
    create = next(call for call in host.calls if call[0] == "create")
    assert "--network=secondshift-setup" in create
    assert "--read-only" in create
    assert PROXY_IMAGE in create
    assert create[-2:] == ("/proxy/egress.py", "--allow-registries")
    copied = Path(record.workspace_path).parent / "proxy" / "egress.py"
    assert copied.read_bytes() == Path(egress.__file__).read_bytes()


@pytest.mark.parametrize(
    "endpoint",
    [
        "ws://gate.iad3-a.nscluster.cloud/vm1/22",
        "wss://gate.iad3-a.nscluster.cloud.evil.example/vm1/22",
        "wss://gate.iad3-a.nscluster.cloud/vm2/22",
        "wss://gate.iad3-a.nscluster.cloud/vm1/22?other=1",
        "wss://gate.iad3-a.nscluster.cloud/vm1/22\nProxyCommand evil",
    ],
)
def test_namespace_ingress_rejects_other_destinations(endpoint: str) -> None:
    assert not namespace.valid_endpoint(endpoint, "vm1")


def test_namespace_service_pins_guest_key_without_exposing_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: Any
) -> None:
    endpoint = "wss://gate.iad3-a.nscluster.cloud/vm1/22"
    monkeypatch.setenv(AppEnv.RUNNER_NAMESPACE_TOKEN, TOKEN)
    settings.RUNNER_WORK_ROOT = tmp_path
    settings.RUNNER_NAMESPACE_TRANSPORT = NamespaceTransport.WEBSOCKET

    async def guest_key(command: list[str]) -> str:
        assert command[-2:] == ["vm1", endpoint]
        assert TOKEN not in " ".join(command)
        return "ssh-rsa guest"

    monkeypatch.setattr(namespace, "service_host_key", guest_key)
    api = FakeNamespace().api()
    monkeypatch.setattr(api, "ssh_endpoint", lambda vm: endpoint)
    monkeypatch.setattr(
        api,
        "ssh_access",
        lambda vm: SshAccess(vm, "gateway", 22, b"KEY", ("ssh-rsa direct",)),
    )
    host = NamespaceHosts(api).connect("vm1")
    config = (host.access / "config").read_text()
    assert "StrictHostKeyChecking yes" in config
    assert "ProxyCommand " in config
    assert TOKEN not in config
    assert (host.access / "known_hosts").read_text() == "gateway ssh-rsa guest\n"
    command = host.ssh("docker", "exec", "box", "echo", "ProxyCommand evil")
    assert shlex.split(command[-1])[-1] == "ProxyCommand evil"
    assert "evil" not in config


def test_namespace_uses_only_the_requested_vms_managed_ssh_service() -> None:
    endpoint = "wss://gate.iad3-a.nscluster.cloud/vm1/22"
    service = {
        "name": "ssh",
        "endpointKind": "PROXY_OVER_SECURE_WEBSOCKET",
        "endpoint": endpoint,
    }
    services = [dict(service, name="docker"), dict(service, endpointKind="HTTPS")]

    def describe(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/DescribeInstance")
        assert json.loads(request.content) == {"instanceId": "vm1"}
        return httpx.Response(200, json={"metadata": {"services": services}})

    api = NamespaceApi(TOKEN, "us", transport=httpx.MockTransport(describe))
    with pytest.raises(RunnerProtocolError, match="no secure SSH service"):
        api.ssh_endpoint("vm1")
    services.append(service)
    assert api.ssh_endpoint("vm1") == endpoint
