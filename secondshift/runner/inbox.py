"""Tool calls from an agent on a session's VM.

The VM can't reach the runner. The runner starts the inbox on the VM, keeps
its input and output open over SSH or E2B's API, and hands each call it reads to the
relay, as if the agent had sent it to the relay port. See
secondshift.agent.image.inbox.
"""

import base64
import json
import select
import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import IO
from uuid import UUID

from django.db import connections

from secondshift.agent.image import inbox as program
from secondshift.agent.image.inbox import INBOX_PORT
from secondshift.runner.backends import SandboxHost
from secondshift.runner.backends.base import HostProcess
from secondshift.runner.containers import sandbox_flags
from secondshift.runner.egress import container_address, proxy_program
from secondshift.runner.relay import RelayFull, submit_call, wait_for_answer
from secondshift.runner_protocol.agents import AGENT_BROKER_PATH
from secondshift.runner_protocol.relay import MAX_CALL_BYTES
from secondshift.runner_protocol.sessions import RunnerProtocolError

INBOX_NAME = "secondshift-inbox"
INBOX_FILE = Path(program.__file__)
READY_SECONDS = 60
# Base64 makes a call a third larger, and the line has a little more.
MAX_LINE_BYTES = MAX_CALL_BYTES * 2


def inbox_command(host: SandboxHost, folder: Path, network: str) -> list[str]:
    return [
        "run",
        "--rm",
        "--interactive",
        "--name",
        INBOX_NAME,
        *sandbox_flags(host),
        f"--network={network}",
        "--log-driver=none",
        *proxy_program(host, folder, INBOX_FILE),
    ]


@contextmanager
def session_inbox(host: SandboxHost, folder: Path, network: str) -> Iterator[str]:
    """Run the inbox on the host and relay its calls until the block ends.

    Yields the broker URL the agent sends its calls to.
    """
    host.run("rm", "--force", INBOX_NAME)
    process = host.start(inbox_command(host, folder, network))
    try:
        wait_until_ready(process)
        address = container_address(host, INBOX_NAME, network)
        pump = threading.Thread(target=relay_calls, args=(process,), daemon=True)
        pump.start()
        yield f"http://{address}:{INBOX_PORT}/{AGENT_BROKER_PATH}"
    finally:
        # The inbox ends when its input closes, and every waiting call with it.
        with suppress(OSError):
            if process.stdin:
                process.stdin.close()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
        host.run("rm", "--force", INBOX_NAME)


def wait_until_ready(process: HostProcess) -> None:
    stdout = process.stdout
    if stdout is None:
        raise RunnerProtocolError("The agent's inbox did not start.")
    readable, _, _ = select.select([stdout], [], [], READY_SECONDS)
    line = stdout.readline(MAX_LINE_BYTES) if readable else b""
    try:
        ready = json.loads(line).get("ready") is True
    except (ValueError, AttributeError):
        ready = False
    if not ready:
        raise RunnerProtocolError("The agent's inbox did not start.")


def relay_calls(process: HostProcess) -> None:
    """Hand each call to the relay, each in its own thread, until the inbox ends."""
    lock = threading.Lock()
    stdout, stdin = process.stdout, process.stdin
    if stdout is None or stdin is None:
        return
    while line := stdout.readline(MAX_LINE_BYTES):
        try:
            call = json.loads(line)
            call_id = int(call["id"])
            token = str(call["token"])
            body = base64.b64decode(call["body"])
        except (KeyError, TypeError, ValueError):
            continue
        threading.Thread(
            target=answer_call, args=(stdin, lock, call_id, token, body), daemon=True
        ).start()


def answer_call(
    stdin: IO[bytes],
    lock: threading.Lock,
    call_id: int,
    token: str,
    body: bytes,
) -> None:
    try:
        status, answer = relayed_answer(token, body)
    finally:
        # The thread's own database connection.
        connections.close_all()
    line = {"id": call_id, "status": status, "body": base64.b64encode(answer).decode()}
    with lock, suppress(OSError, ValueError):
        stdin.write((json.dumps(line) + "\n").encode())
        stdin.flush()


def relayed_answer(token: str, body: bytes) -> tuple[int, bytes]:
    """What the relay port would answer, with the same statuses."""
    if len(body) > MAX_CALL_BYTES:
        return 413, b""
    try:
        call_id: UUID | None = submit_call(token, body)
    except RelayFull:
        return 429, b""
    if call_id is None:
        return 401, b""
    answer = wait_for_answer(call_id)
    if answer is None:
        return 504, b""
    return answer.status, answer.body
