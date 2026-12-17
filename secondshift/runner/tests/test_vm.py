"""What every backend with a fresh VM for each session does the same way."""

from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import pytest

from secondshift.agent.image.egress import ALLOWED_HOSTS, REGISTRY_HOSTS
from secondshift.runner.backends.base import RunnerConfigurationError
from secondshift.runner.backends.e2b import template_size
from secondshift.runner.backends.vm import (
    PROVIDER_DOMAINS,
    VmHost,
    VmHosts,
    session_containers,
    session_domains,
    vm_memory_gib,
)
from secondshift.runner.models import RunnerSession
from secondshift.runner_protocol.agents import AgentBackend
from secondshift.runner_protocol.sessions import RunnerProtocolError, RunnerSessionSpec

GIB = 1024**3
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


@dataclass
class FakeApi:
    """A provider of VMs that records what the runner asks of it."""

    calls: list[str] = field(default_factory=list)
    found: str | None = None
    refuse: bool = False

    def check(self) -> None:
        self.calls.append("check")
        if self.refuse:
            raise RunnerProtocolError("The provider refused the runner's key.")

    def create(self, spec: RunnerSessionSpec) -> str:
        self.calls.append(f"create {spec.session_id}")
        return "vm1"

    def create_check(self, name: str) -> str:
        self.calls.append("create check")
        return "check1"

    def find(self, session_id: str) -> str | None:
        self.calls.append(f"find {session_id}")
        return self.found

    def destroy(self, vm: str) -> None:
        self.calls.append(f"destroy {vm}")


class FakeHost(VmHost):
    """A VM's host that runs nothing: these tests only open and close VMs."""

    def __init__(self, vm: str) -> None:
        self.vm = vm

    def refuse(self, *arguments: Any, **options: Any) -> Any:
        raise AssertionError("These tests run nothing on a VM.")

    run = stream = start = put = get = read = discard = refuse


class FakeHosts(VmHosts):
    """A VM backend whose VMs need a wait, and leave something to forget."""

    @classmethod
    def isolation(cls) -> Any:
        return None

    def __init__(self, api: FakeApi) -> None:
        self.api = api

    def connect(self, vm: str) -> FakeHost:
        self.api.calls.append(f"connect {vm}")
        return FakeHost(vm)

    def wait_ready(self, vm: str) -> None:
        self.api.calls.append(f"wait {vm}")

    def forget(self, vm: str) -> None:
        self.api.calls.append(f"forget {vm}")


@pytest.fixture
def api() -> FakeApi:
    return FakeApi()


@pytest.fixture
def hosts(api: FakeApi) -> FakeHosts:
    return FakeHosts(api)


@pytest.fixture
def stored(tmp_path: Path) -> Iterator[RunnerSession]:
    yield RunnerSession.objects.create(
        session_id=SESSION_ID,
        run_id=7,
        repository="example/project",
        commit_sha="a" * 40,
        image="python",
        source_sha256="d" * 64,
        container_name="secondshift-run-7",
        workspace_path=str(tmp_path / "sessions" / SESSION_ID / "workspace"),
        status=RunnerSession.Status.ACTIVE,
    )


def recorded_vm() -> str:
    return RunnerSession.objects.get(session_id=SESSION_ID).host_instance


@pytest.mark.django_db
def test_a_session_gets_its_own_vm_once_and_records_it(
    hosts: FakeHosts, api: FakeApi, stored: RunnerSession
) -> None:
    host = hosts.open(SPEC)
    again = hosts.open(SPEC)

    assert isinstance(host, FakeHost) and host.vm == "vm1"
    assert isinstance(again, FakeHost) and again.vm == "vm1"
    assert recorded_vm() == "vm1"
    assert api.calls == [
        f"find {SESSION_ID}",
        f"create {SESSION_ID}",
        "wait vm1",
        "connect vm1",
        "wait vm1",
        "connect vm1",
    ]


@pytest.mark.django_db
def test_a_vm_from_a_start_that_crashed_is_found_again(
    hosts: FakeHosts, api: FakeApi, stored: RunnerSession
) -> None:
    api.found = "vm0"

    hosts.open(SPEC)

    assert f"create {SESSION_ID}" not in api.calls
    assert recorded_vm() == "vm0"


@pytest.mark.django_db
def test_a_later_call_reaches_the_recorded_vm_and_only_that(
    hosts: FakeHosts, api: FakeApi, stored: RunnerSession
) -> None:
    with pytest.raises(RunnerProtocolError, match="no VM"):
        hosts.attach(SESSION_ID)
    hosts.open(SPEC)
    api.calls.clear()

    host = hosts.attach(SESSION_ID)

    assert isinstance(host, FakeHost) and host.vm == "vm1"
    assert api.calls == ["connect vm1"]


@pytest.mark.django_db
def test_closing_destroys_the_recorded_vm_and_forgets_it(
    hosts: FakeHosts, api: FakeApi, stored: RunnerSession
) -> None:
    hosts.open(SPEC)
    api.calls.clear()

    hosts.close(SESSION_ID)

    assert api.calls == ["destroy vm1", "forget vm1"]


@pytest.mark.django_db
def test_a_vm_whose_start_crashed_before_recording_it_is_still_destroyed(
    hosts: FakeHosts, api: FakeApi, stored: RunnerSession
) -> None:
    api.found = "vm0"
    hosts.close(SESSION_ID)
    api.found = None
    hosts.close(SESSION_ID)

    assert api.calls == [
        f"find {SESSION_ID}",
        "destroy vm0",
        "forget vm0",
        f"find {SESSION_ID}",
    ]


def test_a_login_check_vm_is_destroyed_when_the_check_ends(
    hosts: FakeHosts, api: FakeApi
) -> None:
    with pytest.raises(ValueError), hosts.check_host() as host:
        assert isinstance(host, FakeHost) and host.vm == "check1"
        raise ValueError

    assert api.calls == [
        "create check",
        "wait check1",
        "connect check1",
        "destroy check1",
        "forget check1",
    ]


def test_a_runner_whose_credentials_are_refused_does_not_start(
    hosts: FakeHosts, api: FakeApi
) -> None:
    api.refuse = True

    with pytest.raises(RunnerConfigurationError, match="refused the runner's key"):
        hosts.verify([])


def test_only_the_runners_own_folders_reach_a_vm(settings: Any, tmp_path: Path) -> None:
    settings.RUNNER_WORK_ROOT = tmp_path / "work"
    host = FakeHost("vm1")

    assert host.path(tmp_path / "work" / "sessions" / "s" / "workspace") == (
        "/srv/secondshift/sessions/s/workspace"
    )
    with pytest.raises(RunnerProtocolError, match="runner's own folders"):
        host.path(tmp_path / "elsewhere")


@pytest.mark.parametrize(
    ("setup", "agent", "domains", "containers"),
    [
        ((), AgentBackend.PYDANTIC, [], 1),
        (("pip install .",), AgentBackend.PYDANTIC, list(REGISTRY_HOSTS), 1),
        ((), AgentBackend.CLAUDE_CODE, sorted(ALLOWED_HOSTS), 2),
        (
            ("pip install .",),
            AgentBackend.CODEX,
            [*REGISTRY_HOSTS, *sorted(ALLOWED_HOSTS)],
            2,
        ),
    ],
)
def test_a_vm_reaches_what_its_session_needs_and_holds_its_containers(
    setup: tuple[str, ...],
    agent: AgentBackend,
    domains: list[str],
    containers: int,
) -> None:
    spec = replace(SPEC, setup=setup, agent=agent)

    assert session_domains(spec) == domains
    assert session_containers(spec) == containers
    assert list(PROVIDER_DOMAINS) == sorted(ALLOWED_HOSTS)


def test_namespace_and_e2b_size_their_vms_the_same_way(settings: Any) -> None:
    settings.RUNNER_CPUS = 2.0
    settings.RUNNER_MEMORY = 3 * GIB // 2

    # Two containers of 1.5 GiB, and 2 GiB for Docker and the system.
    assert vm_memory_gib(settings.RUNNER_MEMORY, 2) == 5
    assert template_size(settings.RUNNER_CPUS, settings.RUNNER_MEMORY) == (2, 5 * 1024)
