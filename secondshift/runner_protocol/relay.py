"""Agent calls relayed through the runner.

A runner on another host can't reach the gateway. Instead its agents send
their calls to the runner, which keeps them until the worker that runs the
agent collects them over its own connection to the runner, answers them, and
sends the answers back. The runner never reads the calls.

There are two kinds. Tool calls go to the agent broker. Model calls, from a
run on an API key, go to the model gateway. A model's reply is passed back
whole, once it is complete: nobody watches these runs live, and the CLIs wait.
"""

from dataclasses import dataclass, field

# What the agent broker accepts, and what the relay accepts in its place.
MAX_CALL_BYTES = 1024 * 1024
# Tool results are capped by the run's limits. This bounds what a runner
# stores for one answer.
MAX_ANSWER_BYTES = 8 * 1024 * 1024
# A model call holds the whole conversation. What the gateway accepts.
MAX_MODEL_CALL_BYTES = 32 * 1024 * 1024
MAX_MODEL_ANSWER_BYTES = 16 * 1024 * 1024
# How long the runner holds the worker's collection open while no call waits.
COLLECT_WAIT_SECONDS = 5
# How long the worker gives one model reply, start to end. Everything around it
# waits longer, so this one ends first: the runner by a minute, then a VM's
# inbox, the agent's proxy and the CLIs. Claude Code waits 30 minutes at most.
# The rest is for carrying a large call from a VM, which the runner can't time.
MODEL_REPLY_SECONDS = 25 * 60
# What a runner that doesn't relay answers, so the worker stops asking.
RELAY_OFF = "This runner does not relay agent calls."

# Where agents call models, below the gateway's own prefix. Nothing else is
# relayed, whatever path an agent asks for.
MODEL_PREFIX = "gateway/"
MODEL_PATHS = frozenset(
    {
        "anthropic/v1/messages",
        "anthropic/v1/messages/count_tokens",
        "openai/v1/responses",
    }
)
# The headers that pass through, in lower case. Never a token.
MODEL_CALL_HEADERS = ("accept", "anthropic-version", "anthropic-beta")
MODEL_ANSWER_HEADERS = (
    "content-type",
    "request-id",
    "x-request-id",
    "retry-after",
    "x-should-retry",
)
# Provider SDKs try again after most errors, unless an answer has this.
NO_RETRY = {"x-should-retry": "false"}


def only(names: tuple[str, ...], headers: dict[str, str]) -> dict[str, str]:
    """The named headers, in lower case, that are there."""
    lower = {name.lower(): value for name, value in headers.items()}
    return {name: lower[name] for name in names if name in lower}


@dataclass(frozen=True)
class RelayedCall:
    """One call an agent sent, as the runner keeps it."""

    id: str
    body: bytes
    # One of MODEL_PATHS. Empty for a tool call.
    model_path: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    # How much of MODEL_REPLY_SECONDS is left. The time runs from when the
    # agent asked, not from when the worker collected the call.
    reply_seconds: float = MODEL_REPLY_SECONDS


@dataclass(frozen=True)
class RelayedAnswer:
    """The gateway's HTTP answer to a call, passed back to the agent as is."""

    status: int
    body: bytes
    headers: dict[str, str] = field(default_factory=dict)
