"""How the image starts each CLI: only the broker's tools, nothing else."""

import io
import json
import tomllib
from pathlib import Path
from typing import Any, get_args

import pytest

from secondshift.agent.image import agent, outcomes
from secondshift.agent.image.claude import command as claude
from secondshift.agent.image.claude.subagent_hook import WORKER
from secondshift.agent.image.codex import command as codex
from secondshift.runner_protocol.agents import AgentBackend
from secondshift.runner_protocol.schemas import AgentInput

TOKEN = "sk-ant-oat01-test-subscription-token"


BROKER = {
    "broker_url": "http://gateway:8001/gateway/agent/mcp",
    "broker_token": "broker-secret",
    "max_turns": 4,
}


def test_packaged_agents_disable_native_tools_and_use_only_the_broker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(outcomes, "TMP", tmp_path)
    monkeypatch.setattr(outcomes, "AUTH", tmp_path)
    (tmp_path / "claude-token").write_text(TOKEN)

    argv, env = claude.start(BROKER)
    assert argv[argv.index("--tools") + 1] == ""
    assert "--strict-mcp-config" in argv
    assert env == {"CLAUDE_CODE_OAUTH_TOKEN": TOKEN}
    assert TOKEN not in str(argv) and "broker-secret" not in str(argv)
    server = json.loads((tmp_path / "mcp.json").read_text())["mcpServers"]
    assert server == {
        "secondshift": {
            "type": "http",
            "url": BROKER["broker_url"],
            "headers": {"Authorization": "Bearer broker-secret"},
        }
    }

    argv, env = codex.start(BROKER)
    assert "--skip-git-repo-check" in argv
    assert env == {
        "CODEX_HOME": str(tmp_path / "codex"),
        "SECONDSHIFT_BROKER_TOKEN": "broker-secret",
    }
    config = (tmp_path / "codex" / "config.toml").read_text()
    parsed = tomllib.loads(config)
    assert parsed["approval_policy"] == "never"
    assert parsed["sandbox_mode"] == "read-only"
    assert parsed["mcp_servers"]["secondshift"]["default_tools_approval_mode"] == (
        "approve"
    )
    # A slow broker must not start the turn without tools, or the model reports
    # the tools as missing and the run still succeeds.
    assert parsed["mcp_servers"]["secondshift"]["required"] is True
    assert parsed["mcp_servers"]["secondshift"]["startup_timeout_sec"] == (
        codex.BROKER_STARTUP_TIMEOUT_SECONDS
    )
    assert parsed["features"]["incremental_tools"] is False
    # The model's own multi-agent setting overrides features.multi_agent.
    assert parsed["agents"]["enabled"] is False
    # The egress proxy refuses Codex's metrics host.
    assert parsed["otel"]["metrics_exporter"] == "none"
    for feature in (
        "shell_tool",
        "unified_exec",
        "js_repl",
        "code_mode",
        "multi_agent",
        "plugins",
        "apps",
        "computer_use",
    ):
        assert f"{feature} = false" in config
    assert 'web_search = "disabled"' in config
    assert f'url = "{BROKER["broker_url"]}"' in config
    assert 'bearer_token_env_var = "SECONDSHIFT_BROKER_TOKEN"' in config
    assert "broker-secret" not in config


def test_a_login_check_has_no_tools_at_all(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(outcomes, "TMP", tmp_path)
    monkeypatch.setattr(outcomes, "AUTH", tmp_path)
    (tmp_path / "claude-token").write_text(TOKEN)
    check = {"max_turns": 1}

    argv, env = claude.start(check)
    assert "--strict-mcp-config" in argv and argv[argv.index("--tools") + 1] == ""
    assert "--mcp-config" not in argv and "--allowedTools" not in argv
    assert env == {"CLAUDE_CODE_OAUTH_TOKEN": TOKEN}
    assert not (tmp_path / "mcp.json").exists()

    argv, env = codex.start(check)
    assert env == {"CODEX_HOME": str(tmp_path / "codex")}
    parsed = tomllib.loads((tmp_path / "codex" / "config.toml").read_text())
    assert "mcp_servers" not in parsed
    assert parsed["features"]["shell_tool"] is False


def test_the_image_and_the_runner_name_the_same_cli_backends() -> None:
    cli_backends = {backend for backend in AgentBackend if not backend.runs_in_worker}
    accepted = set(get_args(AgentInput.model_fields["backend"].annotation))

    assert set(agent.BACKENDS) == set(outcomes.AUTH_FILES) == accepted == cli_backends


@pytest.fixture
def container(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(outcomes, "TMP", tmp_path)
    monkeypatch.setattr(outcomes, "AUTH", tmp_path)
    (tmp_path / "claude-token").write_text(TOKEN)
    return tmp_path


def option(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def test_a_run_with_subagents_gets_only_the_server_owned_worker(
    container: Path,
) -> None:
    argv, _ = claude.start(BROKER | {"subagents": 2})

    assert option(argv, "--tools") == "Task"
    # The worker is the only sub-agent type, and it has only the broker's tools.
    assert json.loads(option(argv, "--agents")) == {
        WORKER: {
            "description": "Does one task with this run's tools, starting fresh.",
            "prompt": claude.WORKER_PROMPT,
            "tools": ["mcp__secondshift__*"],
        }
    }
    hooks = json.loads(Path(option(argv, "--settings")).read_text())["hooks"]
    assert list(hooks) == ["PreToolUse"]
    [entry] = hooks["PreToolUse"]
    assert entry["matcher"] == "Task|Agent"
    command = entry["hooks"][0]["command"]
    assert str(claude.HOOK) in command and command.endswith(
        f" 2 {container / 'subagents'}"
    )
    # Repository settings and agents stay off.
    assert option(argv, "--setting-sources") == ""
    assert "broker-secret" not in str(argv)


@pytest.mark.parametrize(
    "config", [BROKER, BROKER | {"subagents": 0}, {"subagents": 3}]
)
def test_without_subagents_claude_has_no_tools_of_its_own(
    container: Path, config: dict[str, Any]
) -> None:
    # A login check has no broker, so it never gets sub-agents.
    argv, _ = claude.start(config | {"max_turns": 1})

    assert option(argv, "--tools") == ""
    assert "--agents" not in argv and "--settings" not in argv


def test_each_codex_run_has_its_own_home_sharing_only_the_login(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run_tmp, login = tmp_path / "tmp", tmp_path / "auth"
    run_tmp.mkdir()
    login.mkdir()
    monkeypatch.setattr(outcomes, "TMP", run_tmp)
    monkeypatch.setattr(outcomes, "AUTH", login)
    (login / "auth.json").write_text("{}")

    _, env = codex.start(BROKER)

    home = Path(env["CODEX_HOME"])
    assert home.parent == run_tmp
    # A refresh Codex writes through the link lands in the login's folder.
    (home / "auth.json").write_text('{"refreshed": true}')
    assert (login / "auth.json").read_text() == '{"refreshed": true}'
    # Its config and anything else it writes stay with this run.
    assert sorted(p.name for p in login.iterdir()) == ["auth.json"]
    # A second start in the same container keeps the link.
    codex.start(BROKER)
    assert (home / "auth.json").is_symlink()


@pytest.mark.parametrize("cli", [claude, codex])
def test_the_chosen_model_reaches_each_cli_as_one_option(
    container: Path, cli: Any
) -> None:
    argv, _ = cli.start({**BROKER, "model": "opus"})
    assert option(argv, "--model") == "opus"
    assert argv.count("--model") == 1

    argv, _ = cli.start(BROKER)
    assert "--model" not in argv

    # The runner refuses such names. The image refuses them again.
    with pytest.raises(ValueError):
        cli.start({**BROKER, "model": "--dangerously-skip-permissions"})


def test_the_chosen_effort_reaches_each_cli(container: Path) -> None:
    argv, _ = claude.start({**BROKER, "effort": "high"})
    assert option(argv, "--effort") == "high"
    argv, _ = codex.start({**BROKER, "effort": "high"})
    assert option(argv, "--config") == 'model_reasoning_effort="high"'

    assert "--effort" not in claude.start(BROKER)[0]
    assert "--config" not in codex.start(BROKER)[0]


def test_a_key_run_gives_the_cli_its_key_and_reads_no_login(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(outcomes, "TMP", tmp_path)
    monkeypatch.setattr(outcomes, "AUTH", tmp_path / "missing")
    config = BROKER | {"api_key": "sk-secret", "model": "claude-sonnet-5-5"}

    argv, env = claude.start(config)
    # Claude Code's own small requests stay on the model the key's owner chose.
    assert env == {
        "ANTHROPIC_API_KEY": "sk-secret",
        "ANTHROPIC_DEFAULT_HAIKU_MODEL": "claude-sonnet-5-5",
        "ANTHROPIC_DEFAULT_SONNET_MODEL": "claude-sonnet-5-5",
        "ANTHROPIC_DEFAULT_OPUS_MODEL": "claude-sonnet-5-5",
    }
    assert "sk-secret" not in str(argv)
    # The token and spend limits need each reply's final counts as they stream.
    assert "--include-partial-messages" in argv

    argv, env = codex.start(config)
    assert env["CODEX_API_KEY"] == "sk-secret"
    assert "sk-secret" not in str(argv)
    home = tmp_path / "codex"
    assert [path.name for path in home.iterdir()] == ["config.toml"]
    assert "sk-secret" not in (home / "config.toml").read_text()


PRICES = {
    "max_usd": 0.01,
    "input": 1.0,
    "output": 10.0,
    "cache_read": 0.1,
    "cache_write": 1.25,
}


def test_usage_costs_the_same_however_the_cli_counts_cached_input() -> None:
    claude_usage = {
        "input_tokens": 1_000,
        "cache_read_input_tokens": 10_000,
        "cache_creation_input_tokens": 800,
        "output_tokens": 100,
    }
    # 1,000 + 1,000 + 1,000 + 1,000 millionths of a dollar.
    assert outcomes.usage_cost(claude_usage, PRICES) == pytest.approx(0.004)
    codex_usage = {
        "input_tokens": 11_000,
        "cached_input_tokens": 10_000,
        "output_tokens": 100,
    }
    assert outcomes.usage_cost(codex_usage, PRICES) == pytest.approx(0.003)


def spend(events: list[dict[str, Any]], backend: str) -> outcomes.Outcome:
    outcome = outcomes.Outcome()
    config = {"backend": backend, "token_budget": 10**9, "spend_limit": PRICES}
    stream = io.BytesIO(b"".join(json.dumps(e).encode() + b"\n" for e in events))
    agent.read_events(stream, config, agent.BACKENDS[backend][2], outcome, None)
    return outcome


def test_the_spend_limit_stops_claude_code_partway() -> None:
    reply = {"type": "assistant", "message": {"usage": {"output_tokens": 600}}}
    replies = [
        reply | {"message": reply["message"] | {"id": f"reply-{number}"}}
        for number in range(3)
    ]
    outcome = spend(replies, "claude_code")
    assert outcome.reason == outcomes.AgentOutcome.SPEND_LIMIT_REACHED
    # The second reply reached a cent. The third was never read.
    assert outcome.usage == {"output_tokens": 1_200}


def test_a_finished_report_over_the_spend_limit_is_kept() -> None:
    outcome = spend(
        [
            {
                "type": "item.completed",
                "item": {"type": "agent_message", "text": "Report"},
            },
            {"type": "turn.completed", "usage": {"output_tokens": 5_000}},
        ],
        "codex",
    )
    assert (outcome.reason, outcome.finished) == ("", True)


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        # As the pinned CLIs word them.
        ("Invalid API key · Fix external API key", "reconnect_required"),
        (
            "unexpected status 401 Unauthorized: Incorrect API key provided",
            "reconnect_required",
        ),
        ("Credit balance is too low", "credit_exhausted"),
        ("You exceeded your current quota", "credit_exhausted"),
        ("Your workspace is out of credits. Add credits", "credit_exhausted"),
        ("You hit your spend cap set in your workspace.", "credit_exhausted"),
        ("You've hit your monthly spend limit", "credit_exhausted"),
        ("API Error: Rate limit reached", "rate_limited"),
        (
            "API Error: Server is temporarily limiting requests (not your usage limit)",
            "rate_limited",
        ),
        ("You've hit your 5-hour limit · resets 4:37pm (UTC)", "quota_exhausted"),
        (
            "exceeded retry limit, last status: 429 Too Many Requests",
            "rate_limited",
        ),
        ("You've hit your session limit · resets 3pm (UTC)", "quota_exhausted"),
        ("You've hit your Opus weekly limit", "quota_exhausted"),
        ("You've hit your context limit", "agent_failed"),
        ("You've hit your maximum output token limit", "agent_failed"),
        # Codex writes a curly apostrophe, and offers credits as a way on.
        (
            "You\u2019ve hit your usage limit. Visit https://chatgpt.com/settings/usage "
            "to purchase more credits or try again at 3:36 PM.",
            "quota_exhausted",
        ),
    ],
)
def test_key_errors_become_reasons(error: str, reason: str) -> None:
    assert agent.failure_reason(error) == reason
