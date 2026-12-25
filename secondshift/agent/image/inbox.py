"""Holds an agent's calls on its VM until the runner answers them.

A VM can't reach the runner, and the runner opens no port on the VM. So the
runner starts this program with `docker run -i` over its SSH connection and
keeps that connection open. The agent posts each call here as it would to
the runner's relay. This program writes the call to standard output as one
JSON line, and the runner writes the answer back to standard input. Nothing
on the VM can reach the runner's side: it is this process's own pipes.

It never reads the calls or checks the agent's token. The runner does both.
It writes one line when it listens, then one per call. When standard input
closes, the runner is done with the agent, and this program exits.

It uses only the standard library, so it runs in Docker's Python image.
"""

import base64
import json
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import IO

INBOX_PORT = 8001
# The relay's limits, so the agent sees the same answers on a VM.
MAX_CALL_BYTES = 1024 * 1024
MAX_MODEL_CALL_BYTES = 32 * 1024 * 1024
# Tool and model calls together. The runner limits each kind.
MAX_WAITING_CALLS = 32
ANSWER_WAIT_SECONDS = 600
# For a model call: longer than the runner waits, and shorter than the CLIs do.
MODEL_ANSWER_WAIT_SECONDS = 29 * 60 + 30
# The provider may have been paid already, so the CLI must not ask again.
NO_RETRY = {"x-should-retry": "false"}
# Where model calls go. Any other path gets the smaller limit.
MODEL_PATHS = ("/gateway/anthropic/", "/gateway/openai/")
CHUNK_LINE_LIMIT = 1024


# Status, body and headers.
Answer = tuple[int, bytes, dict[str, str]]


class Refused(Exception):
    """A call the inbox answers itself, with this status."""

    def __init__(self, status: int) -> None:
        super().__init__(status)
        self.status = status


class Inbox:
    """Calls waiting for an answer, by the number this program gave them."""

    def __init__(self, output: IO[str]) -> None:
        self.output = output
        self.lock = threading.Lock()
        self.next_id = 0
        self.waiting: dict[int, tuple[threading.Event, list[Answer]]] = {}

    def send(self, path: str, token: str, headers: dict[str, str], body: bytes) -> int:
        """Send the call to the runner. Refused when too many are waiting.

        This is apart from wait() so that nothing holds the body, which can be
        large, while the agent waits.
        """
        with self.lock:
            if len(self.waiting) >= MAX_WAITING_CALLS:
                raise Refused(429)
            self.next_id += 1
            call_id = self.next_id
            self.waiting[call_id] = (threading.Event(), [])
            line = {
                "id": call_id,
                "path": path,
                "headers": headers,
                "token": token,
                "body": base64.b64encode(body).decode(),
            }
            self.output.write(json.dumps(line) + "\n")
            self.output.flush()
        return call_id

    def wait(self, call_id: int, seconds: float) -> Answer | None:
        """The runner's answer to a call that was sent. None when none came."""
        event, answer = self.waiting[call_id]
        try:
            event.wait(seconds)
            return answer[0] if answer else None
        finally:
            with self.lock:
                self.waiting.pop(call_id, None)

    def answer(self, line: str) -> None:
        """One answer from the runner. Unknown or late answers are dropped."""
        try:
            message = json.loads(line)
            call_id = int(message["id"])
            status = int(message["status"])
            body = base64.b64decode(message["body"])
            headers = dict(message.get("headers") or {})
        except (KeyError, TypeError, ValueError):
            return
        with self.lock:
            found = self.waiting.get(call_id)
        if found is not None:
            event, answer = found
            answer.append((status, body, headers))
            event.set()

    def release_all(self) -> None:
        """The runner is gone. Every waiting call ends now."""
        with self.lock:
            for event, _ in self.waiting.values():
                event.set()


def read_body(handler: BaseHTTPRequestHandler) -> bytes:
    """The request body, with a length or in chunks."""
    model_call = handler.path.startswith(MODEL_PATHS)
    limit = MAX_MODEL_CALL_BYTES if model_call else MAX_CALL_BYTES
    if handler.headers.get("Transfer-Encoding", "").lower() == "chunked":
        body = bytearray()
        while True:
            size_line = handler.rfile.readline(CHUNK_LINE_LIMIT)
            size = int(size_line.split(b";", 1)[0].strip() or b"0", 16)
            if size == 0:
                # Trailers, then the empty line that ends them.
                while handler.rfile.readline(CHUNK_LINE_LIMIT) not in (
                    b"\r\n",
                    b"\n",
                    b"",
                ):
                    pass
                return bytes(body)
            if len(body) + size > limit:
                raise Refused(413)
            body += handler.rfile.read(size)
            handler.rfile.readline(CHUNK_LINE_LIMIT)
    length = int(handler.headers.get("Content-Length") or 0)
    if length > limit:
        raise Refused(413)
    return handler.rfile.read(length)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: object, client_address: object) -> None:
        # An agent that hangs up is no news, and calls stay unlogged.
        return


def handler_for(inbox: Inbox) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self) -> None:
            arrived = time.monotonic()
            model_call = self.path.startswith(MODEL_PATHS)
            limit = MODEL_ANSWER_WAIT_SECONDS if model_call else ANSWER_WAIT_SECONDS
            try:
                call_id = self.send_call()
            except Refused as refused:
                # The body may be unread, so the connection can't go on.
                self.reply(refused.status, b"", close=True)
                return
            except ValueError:
                self.reply(400, b"", close=True)
                return
            answer = inbox.wait(call_id, limit - (time.monotonic() - arrived))
            lost = (504, b"", NO_RETRY if model_call else {})
            status, body, headers = answer or lost
            self.reply(status, body, headers=headers)

        def send_call(self) -> int:
            token = self.headers.get("Authorization", "").removeprefix("Bearer ")
            # The runner picks the headers that go on. The token goes apart.
            headers = {
                name.lower(): value
                for name, value in self.headers.items()
                if name.lower() != "authorization"
            }
            path = self.path.split("?", 1)[0]
            return inbox.send(path, token, headers, read_body(self))

        def do_GET(self) -> None:
            self.reply(405, b"")

        do_DELETE = do_GET

        def reply(
            self,
            status: int,
            body: bytes,
            close: bool = False,
            headers: dict[str, str] | None = None,
        ) -> None:
            self.send_response(status)
            sent = {"content-type": "application/json"} | (headers or {})
            for name, value in sent.items():
                self.send_header(name, value)
            self.send_header("Content-Length", str(len(body)))
            if close:
                self.send_header("Connection", "close")
                self.close_connection = True
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            # Standard output is the runner's channel, and calls stay unlogged.
            return

    return Handler


def main(port: int = INBOX_PORT) -> None:
    inbox = Inbox(sys.stdout)
    server = Server(("0.0.0.0", port), handler_for(inbox))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    # The runner starts the agent once it reads this.
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        inbox.answer(line)
    inbox.release_all()
    server.shutdown()


if __name__ == "__main__":
    main()
