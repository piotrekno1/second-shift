"""Which agent runs a job, and how its container reaches the gateway."""

from enum import StrEnum
from urllib.parse import urlsplit

# How agent containers reach services on the Docker host.
HOST_ALIAS = "host.docker.internal"
# The gateway's MCP endpoint for subscription agents. compose.production.yaml
# spells it out too, and a test checks the two match.
AGENT_BROKER_PATH = "gateway/agent/mcp"


def local_agent_broker_url(gateway_url: str) -> str:
    """The gateway's agent broker, as agent containers on this host reach it."""
    port = urlsplit(gateway_url).port or 80
    return f"http://{HOST_ALIAS}:{port}/{AGENT_BROKER_PATH}"


class Effort(StrEnum):
    """How hard the model works on a run. Every agent takes these levels, under
    the same names. Some models offer more, which not every agent accepts."""

    # Nothing is sent, so the model's own default applies.
    DEFAULT = ""
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    XHIGH = "xhigh"


class AgentBackend(StrEnum):
    """Who runs the agent: SecondShift's own loop, or Claude Code or Codex."""

    # It does not say who pays: Claude Code and Codex run on a login or an API
    # key. A plan's and a selection's `uses_login` say which.

    PYDANTIC = "pydantic"
    CLAUDE_CODE = "claude_code"
    CODEX = "codex"

    @property
    def product(self) -> str:
        """Its name for people. Empty for SecondShift's own agent."""
        return {"claude_code": "Claude Code", "codex": "Codex"}.get(self, "")

    @property
    def runs_in_worker(self) -> bool:
        """The agent's loop runs in the worker. The CLIs run in a container of
        their own, on the runner."""
        return self is AgentBackend.PYDANTIC

    @property
    def starts_subagents(self) -> bool:
        """Runs can start sub-agents when the job allows them."""
        return self is not AgentBackend.CODEX

    @property
    def reports_usage_live(self) -> bool:
        """Token and spend limits can stop a run partway. Codex reports what it
        used only once it finishes."""
        return self is not AgentBackend.CODEX

    @property
    def limits_model_calls(self) -> bool:
        """Runs stop at the run's model-call limit."""
        return self is not AgentBackend.CODEX
