"""Holds an agent's tool calls on its VM until the runner answers them.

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
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import IO

INBOX_PORT = 8001
# The relay's limits, so the agent sees the same answers on a VM.
MAX_CALL_BYTES = 1024 * 1024
MAX_WAITING_CALLS = 16
ANSWER_WAIT_SECONDS = 600
CHUNK_LINE_LIMIT = 1024


class TooLarge(Exception):
    pass


class Inbox:
    """Calls waiting for an answer, by the number this program gave them."""

    def __init__(self, output: IO[str]) -> None:
        self.output = output
        self.lock = threading.Lock()
        self.next_id = 0
        self.waiting: dict[int, tuple[threading.Event, list[tuple[int, bytes]]]] = {}

    def ask(self, token: str, body: bytes) -> tuple[int, bytes]:
        """Send the call to the runner and wait for its answer."""
        event = threading.Event()
        answer: list[tuple[int, bytes]] = []
        with self.lock:
            if len(self.waiting) >= MAX_WAITING_CALLS:
                return 429, b""
            self.next_id += 1
            call_id = self.next_id
            self.waiting[call_id] = (event, answer)
            line = {
                "id": call_id,
                "token": token,
                "body": base64.b64encode(body).decode(),
            }
            self.output.write(json.dumps(line) + "\n")
            self.output.flush()
        try:
            if not event.wait(ANSWER_WAIT_SECONDS) or not answer:
                return 504, b""
            return answer[0]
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
        except (KeyError, TypeError, ValueError):
            return
        with self.lock:
            found = self.waiting.get(call_id)
        if found is not None:
            event, answer = found
            answer.append((status, body))
            event.set()

    def release_all(self) -> None:
        """The runner is gone. Every waiting call ends now."""
        with self.lock:
            for event, _ in self.waiting.values():
                event.set()


def read_body(handler: BaseHTTPRequestHandler) -> bytes:
    """The request body, with a length or in chunks."""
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
            if len(body) + size > MAX_CALL_BYTES:
                raise TooLarge
            body += handler.rfile.read(size)
            handler.rfile.readline(CHUNK_LINE_LIMIT)
    length = int(handler.headers.get("Content-Length") or 0)
    if length > MAX_CALL_BYTES:
        raise TooLarge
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
            token = self.headers.get("Authorization", "").removeprefix("Bearer ")
            try:
                body = read_body(self)
            except TooLarge:
                self.reply(413, b"", close=True)
                return
            except ValueError:
                self.reply(400, b"", close=True)
                return
            status, answer = inbox.ask(token, body)
            self.reply(status, answer)

        def do_GET(self) -> None:
            self.reply(405, b"")

        do_DELETE = do_GET

        def reply(self, status: int, body: bytes, close: bool = False) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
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
