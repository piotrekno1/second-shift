"""How to start Claude Code with only the run's broker and the files beside it."""

import shlex
import sys
from pathlib import Path

from secondshift.agent.image import outcomes
from secondshift.agent.image.claude.subagent_hook import AGENT_TOOLS, WORKER
from secondshift.agent.image.outcomes import (
    AUTH_FILES,
    AgentConfig,
    fill_template,
    private_file,
)

BINARY = "claude"
HERE = Path(__file__).parent
HOOK = HERE / "subagent_hook.py"
WORKER_PROMPT = (HERE / "worker_prompt.md").read_text()
# The broker's name in Claude Code's MCP config, and the tools it serves.
SERVER = "secondshift"
BROKER_TOOL_PREFIX = f"mcp__{SERVER}__"
BROKER_TOOLS = f"{BROKER_TOOL_PREFIX}*"
MODEL_TIERS = ("HAIKU", "SONNET", "OPUS")


def subagent_options(limit: int) -> list[str]:
    """The Agent tool, one server-owned worker with only the broker's tools,
    and the hook that refuses any other start."""
    agents = fill_template(
        HERE / "agents.json", worker=WORKER, prompt=WORKER_PROMPT, tools=BROKER_TOOLS
    )
    command = shlex.join(
        [sys.executable, str(HOOK), str(limit), str(outcomes.TMP / "subagents")]
    )
    settings = fill_template(
        HERE / "settings.json", matcher="|".join(AGENT_TOOLS), command=command
    )
    private_file(outcomes.TMP / "settings.json", settings)
    return ["--agents", agents, "--settings", str(outcomes.TMP / "settings.json")]


def model_access(config: AgentConfig) -> dict[str, str]:
    """What the CLI signs in with: the run's API key, or its login."""
    if not config.get("api_key"):
        token = (outcomes.AUTH / AUTH_FILES["claude_code"]).read_text().strip()
        return {"CLAUDE_CODE_OAUTH_TOKEN": token}
    # Aliases and Claude Code's own small requests stay on the chosen model,
    # since the key's owner may not allow others.
    model = config["model"]
    return {"ANTHROPIC_API_KEY": config["api_key"]} | {
        f"ANTHROPIC_DEFAULT_{tier}_MODEL": model for tier in MODEL_TIERS
    }


def start(config: AgentConfig) -> tuple[list[str], dict[str, str]]:
    """Claude Code with no built-in tools and only the run's broker.

    A run with sub-agents also gets the Agent tool. A login check has no
    broker, so it has no tools at all.
    """
    subagents = int(config.get("subagents", 0)) if config.get("broker_url") else 0
    argv = [
        BINARY,
        "--print",
        "--verbose",
        "--output-format",
        "stream-json",
        # Replies name their output tokens only as they start. The stream has
        # the final counts, which the token and spend limits need.
        "--include-partial-messages",
        "--tools",
        AGENT_TOOLS[0] if subagents else "",
        "--strict-mcp-config",
    ]
    if subagents:
        argv += subagent_options(subagents)
    if config.get("broker_url"):
        servers = fill_template(
            HERE / "mcp.json",
            server=SERVER,
            url=config["broker_url"],
            authorization=f"Bearer {config['broker_token']}",
        )
        private_file(outcomes.TMP / "mcp.json", servers)
        argv += [
            "--mcp-config",
            str(outcomes.TMP / "mcp.json"),
            "--allowedTools",
            BROKER_TOOLS,
        ]
    argv += [
        "--max-turns",
        str(config["max_turns"]),
        "--setting-sources",
        "",
        "--no-session-persistence",
        *outcomes.model_options(config),
    ]
    if effort := config.get("effort"):
        argv += ["--effort", effort]
    return argv, model_access(config)
