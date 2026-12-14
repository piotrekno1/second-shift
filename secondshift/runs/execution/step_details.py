"""What the timeline keeps of a step beyond its label: a sandbox command's
line and the end of a failed command's output, and a failed tool call's error
text from the service. All are redacted and capped before they are stored.
Tool call arguments and results are never kept."""

import re
import shlex
from pathlib import PurePosixPath

from secondshift.runner_protocol.sessions import CommandResult

# Long enough for a real command line, short enough for one timeline entry.
COMMAND_LINE_MAX_CHARS = 500
# The end of a failed command's output, where its error usually is.
OUTPUT_TAIL_LINES = 20
OUTPUT_TAIL_MAX_CHARS = 1500
# A run that fails over and over keeps the first ones, so its events stay small.
OUTPUT_TAILS_PER_RUN = 40
# A service's error message, not its data.
REMOTE_REASON_MAX_CHARS = 300

REDACTED = "[redacted]"
# A shell line shows its own text, not "bash -c '…'".
SHELLS = frozenset({"sh", "bash"})

# Token shapes that are secret on their own, wherever they appear.
SECRET_TOKENS = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)"
    r"|\bgh[pousr]_[A-Za-z0-9]{20,}"
    r"|\bgithub_pat_[A-Za-z0-9_]{20,}"
    r"|\bglpat-[A-Za-z0-9_-]{20,}"
    r"|\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{16,}"
    r"|\bxox[abposr]-[A-Za-z0-9-]{10,}"
    r"|\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"
    r"|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
    re.DOTALL,
)
# "Bearer abc…" and "Basic abc…" keep their scheme.
AUTH_SCHEME = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}")
# A password in a URL, as in https://user:password@host.
URL_PASSWORD = re.compile(r"(://[^/\s:@]+:)[^@\s/]+@")
# The value of anything named like a secret: password=…, "api_key": "…".
SECRET_ASSIGNMENT = re.compile(
    r"(?i)(\b[\w.-]*(?:password|passwd|secret|token|api[_-]?key|access[_-]?key"
    r"|private[_-]?key|credential|authorization)[\w.-]*[\"']?\s*[:=]\s*)"
    r"(\"[^\"\n]*\"|'[^'\n]*'|[^\s'\"&;,]+)"
)


def redact(text: str) -> str:
    """Hide what looks like a secret. Best effort: it can't know them all."""
    text = SECRET_TOKENS.sub(REDACTED, text)
    text = AUTH_SCHEME.sub(lambda match: f"{match.group(1)} {REDACTED}", text)
    text = URL_PASSWORD.sub(lambda match: f"{match.group(1)}{REDACTED}@", text)
    return SECRET_ASSIGNMENT.sub(lambda match: f"{match.group(1)}{REDACTED}", text)


def command_line(argv: list[str]) -> str:
    """The command as the agent wrote it: a shell line's own text, otherwise
    the quoted arguments. Redacted, then cut to its start."""
    shell = len(argv) > 2 and PurePosixPath(argv[0]).name in SHELLS and argv[1] == "-c"
    text = redact((argv[2] if shell else shlex.join(argv)).strip())
    if len(text) <= COMMAND_LINE_MAX_CHARS:
        return text
    return text[: COMMAND_LINE_MAX_CHARS - 1] + "…"


def failed(result: CommandResult) -> bool:
    return result.timed_out or result.exit_code != 0


def output_tail(output: str) -> str:
    """The last lines of a command's output, marked when cut. Redacted before
    it is cut, so a cut can't split a secret past the patterns."""
    lines = output.rstrip().splitlines()
    tail = redact("\n".join(lines[-OUTPUT_TAIL_LINES:]))
    cut = len(lines) > OUTPUT_TAIL_LINES
    if len(tail) > OUTPUT_TAIL_MAX_CHARS:
        tail = tail[-OUTPUT_TAIL_MAX_CHARS:]
        cut = True
    return f"…\n{tail}" if cut and tail else tail


def remote_reason(text: str) -> str:
    """A service's own error text, redacted, then cut to its start."""
    text = redact(" ".join(text.split()))
    if len(text) <= REMOTE_REASON_MAX_CHARS:
        return text
    return text[: REMOTE_REASON_MAX_CHARS - 1] + "…"
