"""One whole session on a real Namespace VM. Skipped unless asked for.

It creates one small VM with a 15 minute deadline and destroys it at the end.
Set SECONDSHIFT_RUNNER_NAMESPACE_TRANSPORT=websocket for a token with ingress
access. Run it with a token file, such as one from `nsc auth generate-dev-token`:

    SECONDSHIFT_NAMESPACE_LIVE_TOKEN_FILE=/path/to/token \
        uv run pytest secondshift/runner/tests/test_namespace_live.py -s
"""

import hashlib
import io
import json
import os
import subprocess
import tarfile
import time
from pathlib import Path
from typing import Any

import httpx
import pytest

from secondshift.config.constants import AppEnv, NamespaceTransport
from secondshift.runner.backends import namespace
from secondshift.runner.backends.namespace import (
    API_URL,
    COMPUTE,
    NamespaceApi,
    NamespaceHosts,
)
from secondshift.runner.models import RunnerSession
from secondshift.runner.services import DockerRunnerService
from secondshift.runner.setup import run_setup
from secondshift.runner.sources import receive_source
from secondshift.runner.tests.fakes import sandboxes
from secondshift.runner_protocol.collection import OUTPUTS_DIR
from secondshift.runner_protocol.sessions import CommandRequest, RunnerSessionSpec

TOKEN_FILE = os.environ.get("SECONDSHIFT_NAMESPACE_LIVE_TOKEN_FILE", "")

pytestmark = pytest.mark.skipif(
    not TOKEN_FILE,
    reason="Set SECONDSHIFT_NAMESPACE_LIVE_TOKEN_FILE to run on Namespace.",
)


def source() -> tuple[str, bytes]:
    data = io.BytesIO()
    with tarfile.open(fileobj=data, mode="w:gz") as archive:
        content = b"before\n"
        info = tarfile.TarInfo("hello.txt")
        info.size = len(content)
        archive.addfile(info, io.BytesIO(content))
    payload = data.getvalue()
    return hashlib.sha256(payload).hexdigest(), payload


def lap(label: str, started: float) -> float:
    now = time.monotonic()
    print(f"{label}: {now - started:.1f}s")
    return now


@pytest.mark.django_db
def test_a_whole_session_runs_on_its_own_vm(
    settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = Path(TOKEN_FILE).read_text().strip()
    # Namespace deletes the VM after 15 minutes, if the test can't.
    monkeypatch.setattr(namespace, "session_lifetime_seconds", lambda spec: 15 * 60)
    settings.RUNNER_WORK_ROOT = tmp_path
    settings.RUNNER_SANDBOX_BACKEND = "namespace"
    settings.RUNNER_NAMESPACE_TOKEN = token
    settings.RUNNER_NAMESPACE_TRANSPORT = NamespaceTransport(
        os.environ.get(AppEnv.RUNNER_NAMESPACE_TRANSPORT, NamespaceTransport.SSH)
    )
    monkeypatch.setenv(AppEnv.RUNNER_NAMESPACE_TOKEN, token)
    settings.RUNNER_ENVIRONMENTS = sandboxes("python:3.13-slim")
    sha256, payload = source()
    receive_source(sha256, io.BytesIO(payload), len(payload))
    spec = RunnerSessionSpec(
        run_id=1,
        session_key=os.urandom(16).hex(),
        repository="example/project",
        commit_sha="a" * 40,
        environment="python",
        source_sha256=sha256,
        collect_changes=True,
        # Reaches a registry through the VM's own proxy, and nothing else.
        setup=(
            "pip download -q --no-deps -d .deps six && ls .deps && ! python3 -c "
            "\"import urllib.request as u; u.urlopen('https://example.com', timeout=5)\"",
        ),
    )
    api = NamespaceApi(token, settings.RUNNER_NAMESPACE_REGION)
    hosts = NamespaceHosts(api)
    service = DockerRunnerService(hosts)
    hosts.verify([])
    session_id = spec.session_id
    try:
        started = time.monotonic()
        service.start(spec)
        at = lap("start", started)
        instance = RunnerSession.objects.get().host_instance
        host = hosts.connect(instance)

        installed = run_setup(session_id, 0)
        at = lap("setup", at)
        assert installed.exit_code == 0, installed.output
        assert ".whl" in installed.output

        result = service.execute(
            session_id,
            CommandRequest(
                call_id="edit",
                argv=(
                    "sh",
                    "-c",
                    "cat hello.txt && echo after > hello.txt "
                    "&& echo report > /outputs/report.md && id -u",
                ),
            ),
        )
        at = lap("command", at)
        assert result.exit_code == 0, result.output
        assert result.output.splitlines() == [
            "before",
            str(settings.RUNNER_SANDBOX_UID),
        ]

        offline = service.execute(
            session_id,
            CommandRequest(
                call_id="net",
                argv=(
                    "python3",
                    "-c",
                    "import urllib.request; "
                    "urllib.request.urlopen('http://example.com', timeout=5)",
                ),
            ),
        )
        assert offline.exit_code != 0
        assert "Errno" in offline.output or "URLError" in offline.output

        # A file is read from the VM without a copy on the runner.
        report = (
            Path(RunnerSession.objects.get().workspace_path).parent
            / OUTPUTS_DIR
            / "report.md"
        )
        assert host.read(report, 100) == b"report\n"
        assert not report.exists()

        # The VM's own token can do nothing in the workspace.
        vm_token = subprocess.run(
            host.ssh("cat", "/var/run/nsc/token.json"),
            cwd=host.access,
            capture_output=True,
            timeout=60,
            check=True,
        ).stdout
        bearer = json.loads(vm_token)["bearer_token"]
        listed = httpx.post(
            API_URL.format(region=settings.RUNNER_NAMESPACE_REGION)
            + COMPUTE
            + "ListInstances",
            json={},
            headers={"Authorization": f"Bearer {bearer}"},
            timeout=30,
        )
        assert listed.status_code == httpx.codes.FORBIDDEN, listed.status_code

        at = time.monotonic()
        archive_path = service.collect(session_id)
        lap("collect", at)
        with tarfile.open(archive_path) as archive:
            names = archive.getnames()
            manifest = json.load(archive.extractfile("manifest.json"))
            patch = archive.extractfile("changes.patch").read().decode()
        assert manifest["changes"]["captured"], manifest
        assert "+after" in patch
        # Setup's installs are part of the baseline, not the agent's changes.
        assert ".deps" not in patch
        assert any(name.endswith("report.md") for name in names), names

        service.stop(session_id)
        assert api.find(session_id) is None
        assert not (tmp_path / "hosts" / instance).exists()
    finally:
        leftover = api.find(session_id)
        if leftover:
            api.destroy(leftover)
