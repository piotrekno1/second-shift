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


class AgentBackend(StrEnum):
    """Who runs the agent: SecondShift's own loop, or Claude Code or Codex."""

    # It does not say who pays. A plan's and a selection's `uses_login` do.

    PYDANTIC = "pydantic"
    CLAUDE_CODE = "claude_code"
    CODEX = "codex"

    @property
    def runs_in_worker(self) -> bool:
        """The agent's loop runs in the worker. The CLIs run in a container of
        their own, on the runner."""
        return self is AgentBackend.PYDANTIC

    @property
    def model_api(self) -> str:
        """The gateway path a CLI on an API key gets as its provider's address.
        Anthropic's client adds the version itself."""
        return {
            AgentBackend.CLAUDE_CODE: "gateway/anthropic",
            AgentBackend.CODEX: "gateway/openai/v1",
        }[self]

    @property
    def starts_subagents(self) -> bool:
        """Runs can start sub-agents when the job allows them."""
        return self is not AgentBackend.CODEX

    @property
    def limits_model_calls(self) -> bool:
        """Runs stop at the run's model-call limit."""
        return self is not AgentBackend.CODEX
