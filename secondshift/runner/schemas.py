from ninja import Schema
from pydantic import ConfigDict, Field

from secondshift.runner_protocol.agents import AgentBackend
from secondshift.runner_protocol.sessions import (
    DEFAULT_RUN_SECONDS,
    MAX_RUN_SECONDS,
    MAX_SETUP_COMMANDS,
)


class StrictSchema(Schema):
    model_config = ConfigDict(extra="forbid")


class SessionInput(StrictSchema):
    run_id: int = Field(gt=0)
    session_key: str = Field(min_length=32, max_length=32)
    repository: str = Field(min_length=3, max_length=300)
    commit_sha: str = Field(min_length=40, max_length=64)
    environment: str = Field(min_length=1, max_length=40)
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    collect_changes: bool = False
    history_sha256: str = Field(default="", pattern=r"^(?:[0-9a-f]{64})?$")
    skill_sha256: str = Field(default="", pattern=r"^(?:[0-9a-f]{64})?$")
    pull_request_sha256: str = Field(default="", pattern=r"^(?:[0-9a-f]{64})?$")
    setup: list[str] = Field(default_factory=list, max_length=MAX_SETUP_COMMANDS)
    time_limit_seconds: int = Field(
        default=DEFAULT_RUN_SECONDS, ge=1, le=MAX_RUN_SECONDS
    )
    agent: AgentBackend = AgentBackend.PYDANTIC


class SessionOutput(Schema):
    session_id: str
    # How the runner isolated this session, a SandboxIsolation value.
    sandbox: str


class CommandInput(StrictSchema):
    call_id: str = Field(min_length=1, max_length=200)
    argv: list[str] = Field(min_length=1, max_length=256)
    cwd: str = Field(default=".", max_length=1000)
    timeout_seconds: int = Field(default=120, ge=1, le=900)


class CommandOutput(Schema):
    call_id: str
    exit_code: int | None
    output: str
    timed_out: bool
