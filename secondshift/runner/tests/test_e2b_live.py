"""One whole session on a real E2B sandbox. Skipped unless asked for.

It builds a small template, creates one sandbox with a 15 minute timeout and
kills it at the end. Run it with an API key file:

    SECONDSHIFT_E2B_LIVE_API_KEY_FILE=/path/to/key \\
        uv run pytest secondshift/runner/tests/test_e2b_live.py -s
"""

import hashlib
import io
import json
import os
import select
import tarfile
import tempfile
import time
from pathlib import Path
from typing import Any

import pytest

from secondshift.runner.backends import e2b
from secondshift.runner.backends.e2b import E2BApi, E2BHosts, build_template
from secondshift.runner.egress import PROXY_IMAGE
from secondshift.runner.models import RunnerSession
from secondshift.runner.services import DockerRunnerService
from secondshift.runner.setup import run_setup
from secondshift.runner.sources import receive_source
from secondshift.runner.tests.fakes import sandboxes
from secondshift.runner_protocol.collection import OUTPUTS_DIR
from secondshift.runner_protocol.sessions import CommandRequest, RunnerSessionSpec

KEY_FILE = os.environ.get("SECONDSHIFT_E2B_LIVE_API_KEY_FILE", "")
TEMPLATE = "secondshift-live-test"
IMAGE = "python:3.13-slim"
# Sends one DNS query for example.com to 8.8.8.8 and prints whether it came back.
DNS_PROBE = (
    "import socket\n"
    "s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(5)\n"
    "q = b'\\x12\\x34\\x01\\x00\\x00\\x01\\x00\\x00\\x00\\x00\\x00\\x00"
    "\\x07example\\x03com\\x00\\x00\\x01\\x00\\x01'\n"
    "s.sendto(q, ('8.8.8.8', 53))\n"
    "try:\n    s.recvfrom(512); print('ANSWERED')\n"
    "except OSError:\n    print('BLOCKED')\n"
)

pytestmark = pytest.mark.skipif(
    not KEY_FILE, reason="Set SECONDSHIFT_E2B_LIVE_API_KEY_FILE to run on E2B."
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
def test_a_whole_session_runs_on_its_own_sandbox(
    settings: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = Path(KEY_FILE).read_text().strip()
    # E2B kills the sandbox after 15 minutes, if the test can't.
    monkeypatch.setattr(e2b, "session_lifetime_seconds", lambda spec: 15 * 60)
    settings.RUNNER_WORK_ROOT = tmp_path
    settings.RUNNER_SANDBOX_BACKEND = "e2b"
    settings.RUNNER_E2B_API_KEY = key
    settings.RUNNER_E2B_TEMPLATE = TEMPLATE
    settings.RUNNER_ENVIRONMENTS = sandboxes(IMAGE)
    started = time.monotonic()
    build_template(key, TEMPLATE, [IMAGE, PROXY_IMAGE], lambda line: None)
    lap("template", started)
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
        # Reaches a registry through the sandbox's own proxy, and nothing else.
        setup=(
            "pip download -q --no-deps -d .deps six && ls .deps && ! python3 -c "
            "\"import urllib.request as u; u.urlopen('https://example.com', timeout=5)\"",
        ),
    )
    api = E2BApi(key, TEMPLATE)
    hosts = E2BHosts(api)
    service = DockerRunnerService(hosts)
    hosts.verify([IMAGE, PROXY_IMAGE])
    session_id = spec.session_id
    try:
        started = time.monotonic()
        service.start(spec)
        at = lap("start", started)
        host = hosts.attach(session_id)

        installed = run_setup(session_id, 0)
        at = lap("setup", at)
        assert installed.exit_code == 0, installed.output
        assert ".whl" in installed.output

        # The sandbox reaches the registries by name, but no DNS server.
        probe = host.run(
            "run", "--rm", "--network=host", IMAGE, "python3", "-c", DNS_PROBE
        )
        assert probe.stdout.strip() == "BLOCKED", probe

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

        # A file is read from the sandbox without a copy on the runner.
        report = (
            Path(RunnerSession.objects.get().workspace_path).parent
            / OUTPUTS_DIR
            / "report.md"
        )
        assert host.read(report, 100) == b"report\n"
        assert not report.exists()

        # The agent's configuration goes in on its input, never its command.
        with tempfile.TemporaryFile() as output:
            code = host.stream(
                ["run", "--rm", "--interactive", IMAGE, "cat"],
                output,
                60,
                stdin=b'{"prompt": "hi"}',
                keep_stderr=False,
            )
            output.seek(0)
            assert (code, output.read()) == (0, b'{"prompt": "hi"}')

        # The inbox's lines go both ways while it runs.
        process = host.start(["run", "--rm", "--interactive", IMAGE, "cat"])
        assert process.stdin is not None and process.stdout is not None
        for number in range(3):
            line = json.dumps({"id": number}).encode() + b"\n"
            process.stdin.write(line)
            process.stdin.flush()
            readable, _, _ = select.select([process.stdout], [], [], 30)
            assert readable
            assert process.stdout.readline() == line
        process.stdin.close()
        assert process.wait(timeout=30) == 0
        at = lap("pipes", at)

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
    finally:
        leftover = api.find(session_id)
        if leftover:
            api.destroy(leftover)
