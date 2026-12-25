"""Calls from an agent on a session's VM.

The VM can't reach the runner. The runner starts the inbox on the VM, keeps
its input and output open over SSH or E2B's API, and hands each call it reads to the
relay, as if the agent had sent it to the relay port. See
secondshift.agent.image.inbox.
"""

import base64
import json
import logging
import select
import subprocess
import threading
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import IO

from django.db import DatabaseError, connections

from secondshift.agent.image import inbox as program
from secondshift.agent.image.inbox import INBOX_PORT
from secondshift.runner.backends import SandboxHost
from secondshift.runner.backends.base import HostProcess
from secondshift.runner.containers import sandbox_flags
from secondshift.runner.egress import container_address, proxy_program
from secondshift.runner.relay import WaitingCall, accept_call, finish_call
from secondshift.runner_protocol.agents import AGENT_BROKER_PATH
from secondshift.runner_protocol.relay import MAX_MODEL_CALL_BYTES, RelayedAnswer
from secondshift.runner_protocol.sessions import RunnerProtocolError

logger = logging.getLogger(__name__)

INBOX_NAME = "secondshift-inbox"
INBOX_FILE = Path(program.__file__)
READY_SECONDS = 60
# Base64 makes a call a third larger, and the line has a little more.
MAX_LINE_BYTES = MAX_MODEL_CALL_BYTES * 2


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
    """Hand each call to the relay, and wait for each answer in its own thread,
    until the inbox ends."""
    lock = threading.Lock()
    stdout, stdin = process.stdout, process.stdin
    if stdout is None or stdin is None:
        return
    try:
        while found := next_call(stdout):
            threading.Thread(
                target=answer_call, args=(stdin, lock, *found), daemon=True
            ).start()
    finally:
        # The thread's own database connection.
        connections.close_all()


def next_call(stdout: IO[bytes]) -> tuple[int, WaitingCall | RelayedAnswer] | None:
    """The inbox's next call, once the relay has it. None when the inbox ended.

    It returns without the call's body, which can be large.
    """
    while line := stdout.readline(MAX_LINE_BYTES):
        try:
            call = json.loads(line)
            call_id = int(call["id"])
            path = str(call["path"]).removeprefix("/")
            token = str(call["token"])
            headers = dict(call["headers"])
            body = base64.b64decode(call["body"])
        except (KeyError, TypeError, ValueError):
            continue
        try:
            return call_id, accept_call(path, token, body, headers)
        except DatabaseError:
            # Later calls may still get through.
            logger.exception("could not keep a call from the inbox")
            return call_id, RelayedAnswer(503, b"")
    return None


def answer_call(
    stdin: IO[bytes],
    lock: threading.Lock,
    call_id: int,
    accepted: WaitingCall | RelayedAnswer,
) -> None:
    try:
        answer = finish_call(accepted)
    finally:
        # The thread's own database connection.
        connections.close_all()
    line = {
        "id": call_id,
        "status": answer.status,
        "headers": answer.headers,
        "body": base64.b64encode(answer.body).decode(),
    }
    with lock, suppress(OSError, ValueError):
        stdin.write((json.dumps(line) + "\n").encode())
        stdin.flush()
