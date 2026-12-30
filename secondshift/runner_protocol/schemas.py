"""Agent requests the control plane sends the runner, and what comes back.

The control plane sends only fixed agent choices, never Docker options.
"""

from typing import Annotated, Literal, Self

from ninja import Schema
from pydantic import ConfigDict, Field, SecretStr, model_validator

from secondshift.agent.image.outcomes import MAX_MODELS, MODEL_NAME, AgentOutcome
from secondshift.runner_protocol.agents import AgentBackend, Effort

# Empty, or a model name. Never an option the CLI would read as its own.
MODEL_FIELD = Field(default="", pattern=f"^(?:{MODEL_NAME.pattern})?$")


class AgentSpendLimit(Schema):
    """The most a run may cost, and its model's list prices in USD per million
    tokens. The agent wrapper stops the run once its usage costs that much."""

    model_config = ConfigDict(extra="forbid")
    max_usd: float = Field(gt=0)
    input: float = Field(ge=0)
    output: float = Field(ge=0)
    cache_read: float = Field(ge=0)
    cache_write: float = Field(ge=0)


class AgentInput(Schema):
    model_config = ConfigDict(extra="forbid")
    backend: Literal[AgentBackend.CLAUDE_CODE, AgentBackend.CODEX]
    # A run uses a subscription login or an API key, each sealed to the runner.
    # The runner keeps a login's files, and never writes an API key to disk.
    credential_key: str = Field(default="", pattern=r"^(?:[0-9a-f]{32})?$")
    auth: SecretStr = Field(default=SecretStr(""), max_length=64000, exclude=True)
    api_key: SecretStr = Field(default=SecretStr(""), max_length=8000, exclude=True)
    # Only for a run on an API key whose model has a known price.
    spend_limit: AgentSpendLimit | None = None
    broker_token: SecretStr = Field(max_length=200, exclude=True)
    prompt: str = Field(max_length=250000)
    max_turns: int = Field(ge=1, le=10000)
    token_budget: int = Field(ge=1)
    timeout_seconds: int = Field(ge=1, le=86400)
    # The most sub-agents the agent may start. Only Claude Code can so far.
    subagents: int = Field(default=0, ge=0, le=100)
    # The model the owner chose. Empty means the CLI's default for the login.
    model: str = MODEL_FIELD
    effort: Effort = Effort.DEFAULT

    @model_validator(mode="after")
    def one_way_to_pay(self) -> Self:
        login = (bool(self.credential_key), bool(self.auth.get_secret_value()))
        if self.api_key.get_secret_value():
            if any(login) or not self.model:
                raise ValueError("A run on an API key names a model and no login.")
        elif not all(login) or self.spend_limit:
            raise ValueError("The run needs a login or an API key.")
        return self


class AgentCheckInput(Schema):
    """A login check. The runner owns the prompt and every limit."""

    model_config = ConfigDict(extra="forbid")
    backend: Literal[AgentBackend.CLAUDE_CODE, AgentBackend.CODEX]
    credential_key: str = Field(pattern=r"^[0-9a-f]{32}$")
    auth: SecretStr = Field(max_length=64000, exclude=True)
    model: str = MODEL_FIELD
    effort: Effort = Effort.DEFAULT


class AgentOutput(Schema):
    report: str = ""
    succeeded: bool = False
    reason: str = AgentOutcome.AGENT_FAILED
    # When the plan's usage resets, in Unix seconds, if the CLI said. Older
    # runners send none.
    resets_at: int | None = None
    usage: dict[str, int] = Field(default_factory=dict)
    # Each sub-agent's model requests and tool calls, in the order they started.
    subagents: list[dict[str, int]] = Field(default_factory=list, max_length=100)
    versions: dict[str, str] = Field(default_factory=dict)
    # Model replies, sub-agents' included. Codex and older runners send none.
    turns: int | None = Field(default=None, ge=0)
    # The models the CLI reported, the agent's own first. Older runners send none.
    models: list[Annotated[str, Field(pattern=f"^{MODEL_NAME.pattern}$")]] = Field(
        default_factory=list, max_length=MAX_MODELS
    )
