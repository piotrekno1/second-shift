"""Sessions on Namespace VMs: what the runner asks for, and what it accepts back."""

import io
import json
import shlex
import stat
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from secondshift.runner import agents, setup
from secondshift.runner.hosts import namespace
from secondshift.runner.hosts.base import RunnerConfigurationError
from secondshift.runner.hosts.namespace import (
    NamespaceApi,
    NamespaceHost,
    NamespaceHosts,
    SshAccess,
    VmShape,
    vm_shape,
    write_access,
)
from secondshift.runner.models import RunnerSession
from secondshift.runner_protocol.sessions import RunnerProtocolError

TOKEN = "nsct_secret-token"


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


def session(tmp_path: Path, **fields: Any) -> RunnerSession:
    return RunnerSession.objects.create(
        session_id="run-7",
        run_id=7,
        repository="example/project",
        commit_sha="a" * 40,
        image="python",
        source_sha256="d" * 64,
        container_name="secondshift-run-7",
        workspace_path=str(tmp_path / "sessions" / "run-7" / "workspace"),
        status=RunnerSession.Status.ACTIVE,
        **fields,
    )


@pytest.fixture
def hosts(settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    settings.RUNNER_WORK_ROOT = tmp_path
    fake = FakeNamespace()
    provider = NamespaceHosts(fake.api())
    monkeypatch.setattr(
        provider, "connect", lambda instance: NamespaceHost(instance, tmp_path)
    )
    return fake, provider


def test_every_vm_gets_a_token_that_can_do_nothing_and_no_way_out(
    settings: Any,
) -> None:
    settings.RUNNER_CPUS = "3"
    settings.RUNNER_MEMORY = "5g"
    fake = FakeNamespace()

    assert fake.api().create("run-7", 3600) == "vm1"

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
    assert body["labels"] == [{"name": "secondshift-session", "value": "run-7"}]
    deadline = datetime.fromisoformat(body["deadline"])
    assert abs(deadline - datetime.now(UTC) - timedelta(hours=1)) < timedelta(minutes=1)
    assert fake.headers == [f"Bearer {TOKEN}"]


@pytest.mark.parametrize(
    ("cpus", "memory", "shape"),
    [
        # The defaults: room for Docker and the VM's own system.
        ("2", "2g", VmShape(2, 4)),
        ("0.5", "512m", VmShape(2, 4)),
        ("1.5", "1536M", VmShape(2, 4)),
        ("3", "5g", VmShape(4, 8)),
        ("16", "2g", VmShape(16, 16)),
        ("2", "100g", VmShape(2, 128)),
    ],
)
def test_the_vm_is_sized_from_the_sandbox_limits(
    cpus: str, memory: str, shape: VmShape
) -> None:
    assert vm_shape(cpus, memory) == shape


@pytest.mark.parametrize(
    ("cpus", "memory"), [("lots", "2g"), ("0", "2g"), ("2", "2t"), ("64", "2g")]
)
def test_a_runner_with_sandbox_limits_no_vm_fits_does_not_start(
    cpus: str, memory: str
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


@pytest.mark.django_db
def test_a_session_gets_its_own_vm_and_records_it(hosts: Any, tmp_path: Path) -> None:
    fake, provider = hosts
    session(tmp_path)

    provider.open("run-7", 3600)
    provider.open("run-7", 3600)

    assert RunnerSession.objects.get().host_instance == "vm1"
    assert fake.methods().count("CreateInstance") == 1
    assert provider.attach("run-7").instance == "vm1"


@pytest.mark.django_db
def test_a_vm_from_a_start_that_crashed_is_found_again(
    hosts: Any, tmp_path: Path
) -> None:
    fake, provider = hosts
    fake.instances = [
        {"instanceId": "gone", "status": "DESTROYED"},
        {"instanceId": "vm0", "status": "RUNNING"},
    ]
    session(tmp_path)

    provider.open("run-7", 3600)

    assert "CreateInstance" not in fake.methods()
    _, listed = fake.calls[0]
    assert listed["labelFilter"] == [
        {"name": "secondshift-session", "value": "run-7", "op": "EQUAL"}
    ]
    assert RunnerSession.objects.get().host_instance == "vm0"


@pytest.mark.django_db
def test_a_vm_whose_start_crashed_before_recording_it_is_still_destroyed(
    hosts: Any, tmp_path: Path
) -> None:
    fake, provider = hosts
    fake.instances = [{"instanceId": "vm0", "status": "RUNNING"}]
    session(tmp_path)

    provider.close("run-7")

    assert fake.methods() == ["ListInstances", "DestroyInstance"]
    assert fake.calls[1][1]["instanceId"] == "vm0"


@pytest.mark.django_db
def test_closing_destroys_the_vm_once_and_a_session_without_one_has_no_host(
    hosts: Any, tmp_path: Path
) -> None:
    fake, provider = hosts
    session(tmp_path, host_instance="vm1")

    provider.close("run-7")
    RunnerSession.objects.update(host_instance="")
    provider.close("run-7")

    assert fake.methods() == ["DestroyInstance", "ListInstances"]
    assert fake.calls[0][1] == {
        "instanceId": "vm1",
        "reason": "SecondShift session ended",
    }
    with pytest.raises(RunnerProtocolError, match="no VM"):
        provider.attach("run-7")


def test_repository_words_reach_the_vm_as_words(tmp_path: Path) -> None:
    host = NamespaceHost("vm1", tmp_path)
    argv = ["exec", "box", "sh", "-c", "echo $HOME; rm -rf / && `id`", "'quoted'"]

    command = host.ssh("docker", *argv)

    assert command[:5] == ["ssh", "-F", str(tmp_path / "config"), "vm", "--"]
    # The VM's shell splits the one string back into exactly these words.
    assert shlex.split(command[5]) == ["docker", *argv]


def test_only_the_runners_own_folders_reach_a_vm(settings: Any, tmp_path: Path) -> None:
    settings.RUNNER_WORK_ROOT = tmp_path / "work"
    host = NamespaceHost("vm1", tmp_path)

    assert host.path(tmp_path / "work" / "sessions" / "s" / "workspace") == (
        "/srv/secondshift/sessions/s/workspace"
    )
    with pytest.raises(RunnerProtocolError):
        host.path(tmp_path / "elsewhere")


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
    monkeypatch.setattr(namespace, "HOST_ROOT", str(tmp_path / "vm"))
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

    with pytest.raises(RunnerProtocolError, match="copy files back"):
        vm.get(local)

    assert not (tmp_path / "outside").exists()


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


@pytest.mark.django_db
def test_vms_run_no_setup_or_cli_agents_yet(
    settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.RUNNER_SANDBOX_BACKEND = "namespace"
    settings.RUNNER_NAMESPACE_TOKEN = TOKEN
    settings.AGENT_IMAGE = "sha256:" + "a" * 64
    settings.AGENT_BROKER_URL = "http://gateway/mcp"
    session(tmp_path, setup=["npm ci"])
    monkeypatch.setattr(
        setup, "setup_proxy_address", lambda: pytest.fail("reached the proxy")
    )

    with pytest.raises(RunnerProtocolError, match="don't run setup commands"):
        setup.run_setup("run-7", 0)
    assert agents.agents_configured() is False
