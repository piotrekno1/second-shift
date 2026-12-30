"""What the agent image shares between its CLI backends, and why a run ended.

The agent image ships this file next to agent.py, so it may use only the
standard library. The control plane imports AgentOutcome from here too.
"""

import json
import re
import tomllib
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from string import Template
from typing import Any, NotRequired, TypedDict

# Container paths. Backends read them as outcomes.TMP and outcomes.AUTH, so
# tests can point both somewhere else.
TMP = Path("/tmp")
AUTH = Path("/auth")
MAX_REPORT_CHARS = 200_000
TOKEN_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_creation_input_tokens",
    "cache_read_input_tokens",
)
# A model name as providers spell it, such as claude-opus-5-5 or
# openai/gpt-5. Anything else a CLI reports, like Claude Code's <synthetic>,
# is not a model.
MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]{0,199}")
# A run rarely uses more than two: the agent's model and a small helper one.
MAX_MODELS = 10
# Cache reads cost about a tenth of fresh input on Anthropic and OpenAI, so
# they count as a tenth toward a run's token budget.
CACHE_READ_DIVISOR = 10


# The login file each CLI backend reads from AUTH, by backend name.
AUTH_FILES = {"claude_code": "claude-token", "codex": "auth.json"}


class SpendLimit(TypedDict):
    """The most a run on an API key may cost, and its model's list prices in
    USD per million tokens."""

    max_usd: float
    input: float
    output: float
    cache_read: float
    cache_write: float


class AgentConfig(TypedDict):
    """What the runner hands the agent image. A login check has no broker."""

    backend: str
    prompt: str
    max_turns: int
    token_budget: int
    broker_url: NotRequired[str]
    broker_token: NotRequired[str]
    # The most sub-agents the agent may start.
    subagents: NotRequired[int]
    # The model the owner chose. Absent means the CLI's default for the login.
    model: NotRequired[str]
    # How hard the model works, such as high. Absent means its own default.
    effort: NotRequired[str]
    # Set for a run billed to an API key, which has no login. Only the CLI's
    # own process gets it.
    api_key: NotRequired[str]
    spend_limit: NotRequired["SpendLimit"]


class AgentOutcome(StrEnum):
    COMPLETED = "completed"
    RECONNECT_REQUIRED = "reconnect_required"
    # The plan's usage ran out. It comes back at the next reset.
    QUOTA_EXHAUSTED = "quota_exhausted"
    # Too many requests at once. It passes within minutes.
    RATE_LIMITED = "rate_limited"
    # No credit left, or a spend cap reached. Someone has to act.
    CREDIT_EXHAUSTED = "credit_exhausted"
    MODEL_UNAVAILABLE = "model_unavailable"
    TIMED_OUT = "timed_out"
    TOKEN_BUDGET_EXHAUSTED = "token_budget_exhausted"
    SPEND_LIMIT_REACHED = "spend_limit_reached"
    TURN_BUDGET_EXHAUSTED = "turn_budget_exhausted"
    SUBAGENT_REFUSED = "subagent_refused"
    AGENT_OUTPUT_LIMIT = "agent_output_limit"
    INVALID_AGENT_OUTPUT = "invalid_agent_output"
    # The CLI started without the broker's tools.
    TOOLS_UNAVAILABLE = "tools_unavailable"
    AGENT_FAILED = "agent_failed"
    # The agent's container ended without a result, for example because it ran
    # out of memory or was stopped. The wrapper itself always exits cleanly.
    AGENT_STOPPED = "agent_stopped"


@dataclass
class Outcome:
    report: str = ""
    usage: dict[str, int] = field(default_factory=dict)
    # The CLI gave a final answer.
    finished: bool = False
    # Set when a limit stopped the CLI early.
    reason: str = ""
    # The last error the CLI reported, used to explain a failure.
    error: str = ""
    # When the plan's usage resets, in Unix seconds. Set only while the CLI says
    # that usage ran out.
    resets_at: int | None = None
    # Token usage of each model reply so far, by message ID.
    replies: dict[str, dict[str, int]] = field(default_factory=dict)
    # The message streaming now, by the sub-agent it belongs to. None is the agent.
    streaming: dict[Any, str] = field(default_factory=dict)
    # Set for runs with sub-agents: the most model replies, theirs included,
    # and the most sub-agents.
    max_replies: int | None = None
    max_subagents: int = 0
    # Whether each sub-agent start the agent asked for is allowed, by tool call.
    starts: dict[str, bool] = field(default_factory=dict)
    # The model replies and tool calls of each sub-agent that ran, in order.
    subagents: dict[str, dict[str, int]] = field(default_factory=dict)
    # Tool calls already counted, by ID. One call can arrive more than once.
    tool_calls: set[str] = field(default_factory=set)
    # The models that answered, the agent's own first.
    models: list[str] = field(default_factory=list)
    # What the broker's tool names start with, for a run that needs them.
    # Emptied once the CLI lists one. Empty too when there is no broker, or the
    # CLI requires its tools itself.
    broker_tools: str = ""

    def add_model(self, name: Any) -> None:
        if (
            isinstance(name, str)
            and MODEL_NAME.fullmatch(name)
            and name not in self.models
            and len(self.models) < MAX_MODELS
        ):
            self.models.append(name)


def model_options(config: AgentConfig) -> list[str]:
    """The CLI's --model option, when the login's owner chose a model.

    The runner checked the name already. Checking it again here keeps a name
    that looks like an option from ever reaching the CLI's argv.
    """
    model = config.get("model")
    if not model:
        return []
    if not MODEL_NAME.fullmatch(model):
        raise ValueError("The model name is not valid.")
    return ["--model", model]


def numbers(values: dict[str, Any]) -> dict[str, int]:
    return {
        key: value
        for key, value in values.items()
        if isinstance(value, int) and not isinstance(value, bool)
    }


def private_file(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(0o600)


def fill_template(path: Path, **values: object) -> str:
    """A config file from this image, with each $name replaced by its value.

    Each value goes in as a JSON literal, which TOML reads the same way. The
    result must parse, so a value can never add a setting of its own.
    """
    text = Template(path.read_text()).substitute(
        {name: json.dumps(value) for name, value in values.items()}
    )
    if path.suffix == ".json":
        json.loads(text)
    elif path.suffix == ".toml":
        tomllib.loads(text)
    return text


def budget_count(fresh: int, cached: int) -> int:
    """Tokens counted toward a run's budget. Cache reads count as a tenth,
    rounded up."""
    return fresh + (cached + CACHE_READ_DIVISOR - 1) // CACHE_READ_DIVISOR


def cache_reads(usage: dict[str, int]) -> int:
    """Cached input from CLI usage. Claude Code and Codex name it differently."""
    return usage.get("cache_read_input_tokens", 0) + usage.get("cached_input_tokens", 0)


def fresh_input(usage: dict[str, int]) -> int:
    """Input no cache held. Codex counts cached input inside its input tokens."""
    return max(usage.get("input_tokens", 0) - usage.get("cached_input_tokens", 0), 0)


def usage_cost(usage: dict[str, int], prices: SpendLimit) -> float:
    """What CLI usage costs in USD at these prices."""
    return (
        fresh_input(usage) * prices["input"]
        + usage.get("output_tokens", 0) * prices["output"]
        + cache_reads(usage) * prices["cache_read"]
        + usage.get("cache_creation_input_tokens", 0) * prices["cache_write"]
    ) / 1_000_000


def usage_budget(usage: dict[str, int]) -> int:
    """Tokens counted toward a run's budget, from CLI usage."""
    fresh = (
        fresh_input(usage)
        + usage.get("output_tokens", 0)
        + usage.get("cache_creation_input_tokens", 0)
    )
    return budget_count(fresh, cache_reads(usage))
