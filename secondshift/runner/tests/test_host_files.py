"""Only the folders containers mount reach their host. The rest stays here."""

from pathlib import Path
from typing import Any

import pytest

from secondshift.runner import setup
from secondshift.runner.backends import SameHost, session_lifetime_seconds
from secondshift.runner.models import RunnerSession
from secondshift.runner.services import DockerRunnerService
from secondshift.runner.setup import run_setup, setup_command
from secondshift.runner.tests.fakes import RecordingHost, sandboxes
from secondshift.runner_protocol.sessions import CommandResult, RunnerSessionSpec

SPEC = RunnerSessionSpec(
    run_id=7,
    session_key="c" * 32,
    repository="example/project",
    commit_sha="a" * 40,
    environment="default",
    source_sha256="d" * 64,
    collect_changes=True,
)


@pytest.fixture
def host(settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    settings.RUNNER_WORK_ROOT = tmp_path
    settings.RUNNER_ENVIRONMENTS = sandboxes("secondshift-runner:test")
    monkeypatch.setattr(
        DockerRunnerService, "prepare_workspace_permissions", lambda *a, **k: None
    )
    monkeypatch.setattr(
        "secondshift.runner.services.unpack_source",
        lambda sha256, target: target.mkdir(parents=True, exist_ok=True),
    )
    recording = RecordingHost()
    monkeypatch.setattr(setup, "get_hosts", lambda: SameHost(recording))
    return recording


def started(host: RecordingHost) -> tuple[DockerRunnerService, Path]:
    service = DockerRunnerService(SameHost(host))
    service.start(SPEC)
    session = RunnerSession.objects.get(session_id=SPEC.session_id)
    return service, Path(session.workspace_path)


@pytest.mark.django_db
def test_a_session_sends_only_its_mounted_folders_to_the_host(
    host: RecordingHost,
) -> None:
    service, workspace = started(host)

    copied = [name for step, name in host.steps if step == "put"]
    assert copied == ["workspace", "outputs", "history", "skill", "pull_request"]
    # The baseline the changes are compared with exists, but stays here.
    assert (workspace.parent / "baseline.git").is_dir()
    # Every folder is copied before the sandbox is created from it.
    assert host.steps.index(("docker", "create")) > host.steps.index(("put", "skill"))
    create = service.create_command(host, "image", "box", workspace)
    mounts = [part for part in create if part.startswith("--mount")]
    assert all(",src=/host/" in mount for mount in mounts)
    assert len(mounts) == 5


@pytest.mark.django_db
def test_collection_fetches_files_once_the_sandbox_stopped(
    host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = started(host)[0]
    host.steps.clear()

    def collect(session_root: Path, files: Path) -> Path:
        host.steps.append(("collect", files.name))
        return session_root / "collection.tar.gz"

    monkeypatch.setattr("secondshift.runner.services.collect", collect)

    service.collect(SPEC.session_id)

    kill = host.steps.index(("docker", "kill"))
    assert host.steps[kill + 2 :] == [
        ("get", "workspace"),
        ("get", "outputs"),
        ("collect", "workspace"),
    ]


@pytest.mark.django_db
def test_without_changes_to_collect_only_the_outputs_come_back(
    host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    service = DockerRunnerService(SameHost(host))
    service.start(RunnerSessionSpec(**{**SPEC.__dict__, "collect_changes": False}))
    host.steps.clear()
    monkeypatch.setattr(
        "secondshift.runner.services.collect",
        lambda root, files: root / "collection.tar.gz",
    )

    service.collect(SPEC.session_id)

    assert [step for step in host.steps if step[0] == "get"] == [("get", "outputs")]


@pytest.mark.django_db
def test_stopping_a_session_removes_the_hosts_copy(host: RecordingHost) -> None:
    service, workspace = started(host)
    host.steps.clear()

    service.stop(SPEC.session_id)

    assert ("discard", workspace.parent.name) in host.steps
    assert not workspace.parent.exists()


@pytest.mark.django_db
def test_setup_mounts_the_hosts_workspace_and_brings_it_back_for_the_baseline(
    host: RecordingHost, monkeypatch: pytest.MonkeyPatch
) -> None:
    workspace = started(host)[1]
    RunnerSession.objects.filter(session_id=SPEC.session_id).update(setup=["npm ci"])
    session = RunnerSession.objects.get(session_id=SPEC.session_id)
    host.steps.clear()
    monkeypatch.setattr(setup, "setup_proxy_address", lambda: "172.31.0.3")
    monkeypatch.setattr(
        DockerRunnerService,
        "run_captured",
        lambda self, host, call_id, command, timeout: CommandResult(call_id, 0, "ok"),
    )
    monkeypatch.setattr(
        setup,
        "record_setup_baseline",
        lambda root, files: host.steps.append(("baseline", files.name)),
    )

    command = setup_command(host, session, "172.31.0.3", "npm ci")
    run_setup(SPEC.session_id, 0)

    assert f"--mount=type=bind,src=/host{workspace},dst=/workspace" in command
    assert host.steps[-2:] == [("get", "workspace"), ("baseline", "workspace")]


def test_a_session_lasts_its_setup_its_run_and_a_margin() -> None:
    spec = RunnerSessionSpec(
        run_id=1,
        session_key="a" * 32,
        repository="example/project",
        commit_sha="a" * 40,
        environment="python",
        source_sha256="b" * 64,
        setup=("npm ci", "make"),
        time_limit_seconds=600,
    )

    # Two setup commands of up to 15 minutes, the run's 10 and half an hour.
    assert session_lifetime_seconds(spec) == 2 * 900 + 600 + 1800
