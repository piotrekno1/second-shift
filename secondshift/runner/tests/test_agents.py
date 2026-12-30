"""How the runner starts and checks agent containers."""

import json
import re
import subprocess
from pathlib import Path
from typing import Any, BinaryIO
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from secondshift.agent.image.claude.subagent_hook import WORKER
from secondshift.core.launcher import services
from secondshift.runner import agents
from secondshift.runner.agent_credentials import (
    decrypt_agent_auth,
    provisioning_public_key,
)
from secondshift.runner.agent_images import AGENT_IMAGES, WRAPPER_SOURCE, wrapper_folder
from secondshift.runner.agents import agent_command, require_agent_configuration
from secondshift.runner.backends import LocalHost
from secondshift.runner.containers import sandbox_flags
from secondshift.runner.egress import AgentEgress
from secondshift.runner.models import RunnerSession
from secondshift.runner.services import DockerRunnerService
from secondshift.runner.tests.fakes import answer_docker, stream_docker
from secondshift.runner_protocol.agents import AgentBackend
from secondshift.runner_protocol.client import agent_payload
from secondshift.runner_protocol.credentials import encrypt_agent_auth
from secondshift.runner_protocol.schemas import AgentCheckInput, AgentInput
from secondshift.runner_protocol.sessions import RunnerProtocolError

TOKEN = "sk-ant-oat01-test-subscription-token"


IMAGE = "example/ss-agent@sha256:" + "a" * 64
EGRESS = AgentEgress("172.30.0.3")


@pytest.fixture(autouse=True)
def proxy(monkeypatch: pytest.MonkeyPatch) -> None:
    """Runs here find the proxy without Docker. test_egress checks the real one."""
    monkeypatch.setattr(agents, "prepare_egress", lambda: EGRESS)


@pytest.fixture(autouse=True)
def work_root(settings: Any, tmp_path: Path) -> None:
    """The wrapper copy each agent command mounts goes here, not in the repo."""
    settings.RUNNER_WORK_ROOT = tmp_path / "work"


def test_agent_container_configuration_is_server_owned(
    settings: Any, tmp_path: Path
) -> None:
    settings.AGENT_NETWORK = "ss-agent-egress"
    settings.RUNNER_RUNTIME = "runsc"
    settings.RUNNER_WORK_ROOT = tmp_path
    command = agent_command("run-1", tmp_path / "auth", IMAGE, EGRESS)
    assert command[-3:] == [IMAGE, "-m", "secondshift.agent.image.agent"]
    # SecondShift's wrapper, mounted read-only into Docker's image.
    wrapper = wrapper_folder()
    assert f"--mount=type=bind,src={wrapper},dst=/opt/secondshift,readonly" in command
    assert "--env=PYTHONPATH=/opt/secondshift" in command
    assert "--network=ss-agent-egress" in command
    assert "--env=HTTPS_PROXY=http://172.30.0.3:3128" in command
    assert not any(arg.startswith("--add-host") for arg in command)
    assert "--runtime" in command and "runsc" in command
    assert "--read-only" in command and "--cap-drop=ALL" in command
    assert not any("/workspace" in arg or "docker.sock" in arg for arg in command)
    assert TOKEN not in str(command)
    values = {
        "backend": "claude_code",
        "credential_key": "a" * 32,
        "auth": TOKEN,
        "broker_token": "broker",
        "prompt": "read skill",
        "max_turns": 5,
        "token_budget": 1000,
        "timeout_seconds": 60,
    }
    assert TOKEN not in repr(AgentInput(**values))
    assert "auth" not in AgentInput(**values).model_dump()
    for option in (
        "image",
        "mounts",
        "network",
        "runtime",
        "argv",
        "broker_url",
        "resolv_conf",
        "proxy",
        "proxy_address",
        "env",
    ):
        with pytest.raises(ValidationError):
            AgentInput(**values, **{option: "evil"})
    # Effort becomes a CLI option, so only the known levels pass.
    for effort in ("max", "high --tools Bash", 'high"\nmodel = "other'):
        with pytest.raises(ValidationError):
            AgentInput(**values, effort=effort)


@pytest.mark.parametrize("backend", [AgentBackend.CLAUDE_CODE, AgentBackend.CODEX])
def test_each_cli_runs_in_its_pinned_image(
    settings: Any, monkeypatch: pytest.MonkeyPatch, backend: AgentBackend
) -> None:
    settings.AGENT_BROKER_URL = "http://gateway/mcp"
    verify = Mock()
    monkeypatch.setattr(LocalHost, "verify_runtime", verify)

    image = require_agent_configuration(backend)

    assert image == AGENT_IMAGES[backend]
    assert re.fullmatch(r"sbx/[a-z-]+@sha256:[0-9a-f]{64}", image)
    verify.assert_called_once()


def test_without_a_broker_url_no_agent_runs(settings: Any) -> None:
    settings.AGENT_BROKER_URL = ""

    with pytest.raises(RunnerProtocolError, match="not configured"):
        require_agent_configuration(AgentBackend.CLAUDE_CODE)


def test_the_wrapper_copy_holds_only_the_package_and_is_reused(
    settings: Any, tmp_path: Path
) -> None:
    settings.RUNNER_WORK_ROOT = tmp_path

    folder = wrapper_folder()

    package = folder / "secondshift" / "agent" / "image"
    assert (package / "agent.py").read_bytes() == (
        WRAPPER_SOURCE / "agent.py"
    ).read_bytes()
    assert not list(folder.rglob("__pycache__"))
    assert oct((package / "agent.py").stat().st_mode & 0o777) == "0o644"
    assert wrapper_folder() == folder


def test_agent_provisioning_encrypts_credentials_for_only_its_runner(
    settings: Any, tmp_path: Path
) -> None:
    settings.AGENT_AUTH_ROOT = tmp_path / "auth"
    envelope = encrypt_agent_auth(provisioning_public_key(), TOKEN)
    assert TOKEN not in envelope
    assert decrypt_agent_auth(envelope) == TOKEN
    settings.AGENT_AUTH_ROOT = tmp_path / "other-runner"
    with pytest.raises(RunnerProtocolError, match="encrypted"):
        decrypt_agent_auth(envelope)


@pytest.mark.django_db
def test_runner_cleans_agent_container_on_timeout(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: Any
) -> None:
    settings.AGENT_BROKER_URL = "http://gateway:8001/gateway/agent/mcp"
    settings.AGENT_AUTH_ROOT = tmp_path / "agent-auth"
    RunnerSession.objects.create(
        session_id="run-1",
        run_id=1,
        repository="example/agents",
        commit_sha="a" * 40,
        image="test",
        container_name="sandbox",
        workspace_path=str(tmp_path / "workspace"),
        status="active",
    )
    monkeypatch.setattr(agents, "require_agent_configuration", lambda backend: IMAGE)
    remove = Mock()
    monkeypatch.setattr(agents.DockerRunnerService, "remove_container", remove)

    def timeout(
        command: list[str], output: BinaryIO, seconds: float, stdin: bytes | None
    ) -> int:
        assert TOKEN not in str(command)
        assert stdin is not None and TOKEN not in stdin.decode()
        raise subprocess.TimeoutExpired(command, 1)

    stream_docker(monkeypatch, timeout)
    request = AgentInput(
        backend="claude_code",
        credential_key="a" * 32,
        auth=encrypt_agent_auth(provisioning_public_key(), TOKEN),
        broker_token="broker",
        prompt="Read skill",
        max_turns=5,
        token_budget=1000,
        timeout_seconds=1,
    )
    result = agents.execute_agent("run-1", request)
    assert result.reason == "timed_out"
    assert remove.call_args.args[1:] == ("secondshift-agent-run-1",)
    with pytest.raises(RunnerProtocolError, match="unknown"):
        agents.execute_agent("run-1", request)


def test_launcher_passes_agent_settings_but_no_control_plane_keys(
    settings: Any,
) -> None:
    parent = {
        "SECONDSHIFT_AGENT_BROKER_URL": "http://gateway/mcp",
        "SECONDSHIFT_ENCRYPTION_KEY": "private-key",
    }
    processes = {
        process.name: process for process in services("127.0.0.1", 8000, parent)
    }
    assert (
        processes["runner"].env["SECONDSHIFT_AGENT_BROKER_URL"] == "http://gateway/mcp"
    )
    assert "SECONDSHIFT_ENCRYPTION_KEY" not in processes["runner"].env


CHECK = {
    "backend": "claude_code",
    "credential_key": "c" * 32,
}


def test_a_login_check_takes_no_prompt_or_container_options(
    settings: Any, tmp_path: Path
) -> None:
    settings.AGENT_AUTH_ROOT = tmp_path / "agent-auth"
    auth = encrypt_agent_auth(provisioning_public_key(), TOKEN)
    request = AgentCheckInput(**CHECK, auth=auth)
    assert TOKEN not in repr(request) and "auth" not in request.model_dump()
    for option in ("prompt", "max_turns", "image", "broker_url", "network", "argv"):
        with pytest.raises(ValidationError):
            AgentCheckInput(**CHECK, auth=auth, **{option: "evil"})


def test_runner_checks_a_login_with_a_fixed_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: Any
) -> None:
    settings.AGENT_AUTH_ROOT = tmp_path / "agent-auth"
    monkeypatch.setattr(agents, "require_agent_configuration", lambda backend: IMAGE)
    remove = Mock()
    monkeypatch.setattr(agents.DockerRunnerService, "remove_container", remove)
    seen: dict[str, Any] = {}

    def run(
        command: list[str], output: BinaryIO, seconds: float, stdin: bytes | None
    ) -> int:
        seen["command"] = command
        seen["config"] = json.loads(stdin or b"")
        assert seconds == agents.CHECK_TIMEOUT_SECONDS
        output.write(b'{"succeeded": true, "reason": "completed"}')
        return 0

    stream_docker(monkeypatch, run)
    request = AgentCheckInput(
        **CHECK, auth=encrypt_agent_auth(provisioning_public_key(), TOKEN)
    )
    assert agents.check_agent(request).reason == "completed"
    assert seen["config"] == {
        "backend": "claude_code",
        "prompt": agents.CHECK_PROMPT,
        "max_turns": 1,
        "token_budget": agents.CHECK_TOKEN_BUDGET,
    }
    assert TOKEN not in str(seen["command"])
    (_, name) = remove.call_args.args
    assert name.startswith(f"secondshift-agent-check-{'c' * 32}-")


@pytest.mark.parametrize(
    ("exit_code", "output", "reason"),
    [
        # Stopped, or killed for running out of memory.
        (137, b"", "agent_stopped"),
        (
            0,
            b'{"reason": "completed", "succeeded": true, "report": "Done"}',
            "completed",
        ),
        (0, b"not json", "invalid_agent_output"),
    ],
)
def test_a_stopped_agent_container_is_not_blamed_on_the_login(
    monkeypatch: pytest.MonkeyPatch, exit_code: int, output: bytes, reason: str
) -> None:
    monkeypatch.setattr(agents.DockerRunnerService, "remove_container", Mock())

    def run(
        command: list[str], stdout: BinaryIO, seconds: float, stdin: bytes | None
    ) -> int:
        stdout.write(output)
        return exit_code

    stream_docker(monkeypatch, run)

    result = agents.run_agent_container("agent", ["run"], {}, 10)

    assert result.reason == reason


def test_agent_and_command_sandboxes_get_the_same_hardening(
    settings: Any, tmp_path: Path
) -> None:
    settings.RUNNER_RUNTIME = "runsc"
    agent = agent_command("run-1", tmp_path / "auth", IMAGE, EGRESS)
    sandbox = DockerRunnerService.create_command(
        LocalHost(), "secondshift-runner:test", "secondshift-run-1", tmp_path / "ws"
    )

    hardening = sandbox_flags(LocalHost())
    assert f"--user={settings.RUNNER_SANDBOX_UID}:{settings.RUNNER_SANDBOX_GID}" in (
        hardening
    )
    for command in (agent, sandbox):
        start = command.index(hardening[0])
        assert command[start : start + len(hardening)] == hardening


def option(argv: list[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def start(**fields: Any) -> dict[str, Any]:
    task = {
        "subagent_type": WORKER,
        "prompt": "Check it",
        "run_in_background": False,
    } | fields
    return {"hook_event_name": "PreToolUse", "tool_name": "Agent", "tool_input": task}


@pytest.mark.django_db
@pytest.mark.parametrize(("backend", "sent"), [("claude_code", 2), ("codex", 0)])
def test_the_runner_passes_subagents_only_to_claude_code(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    settings: Any,
    backend: str,
    sent: int,
) -> None:
    settings.AGENT_BROKER_URL = "http://gateway:8001/gateway/agent/mcp"
    settings.AGENT_AUTH_ROOT = tmp_path / "agent-auth"
    RunnerSession.objects.create(
        session_id="run-1",
        run_id=1,
        repository="example/agents",
        commit_sha="a" * 40,
        image="test",
        container_name="sandbox",
        workspace_path=str(tmp_path / "workspace"),
        status="active",
    )
    monkeypatch.setattr(agents, "require_agent_configuration", lambda backend: IMAGE)
    monkeypatch.setattr(
        agents.DockerRunnerService, "reserve_command", Mock(return_value=None)
    )
    launched = Mock(return_value=agents.AgentOutput())
    monkeypatch.setattr(agents, "run_agent_container", launched)

    agents.execute_agent(
        "run-1",
        AgentInput(
            backend=backend,
            credential_key="a" * 32,
            auth=encrypt_agent_auth(provisioning_public_key(), TOKEN),
            broker_token="broker",
            prompt="Read skill",
            max_turns=5,
            token_budget=1000,
            timeout_seconds=60,
            subagents=2,
        ),
    )

    assert launched.call_args.args[2]["subagents"] == sent


# The login's model


AGENT_VALUES: dict[str, Any] = {
    "backend": "claude_code",
    "credential_key": "a" * 32,
    "auth": TOKEN,
    "broker_token": "broker",
    "prompt": "read skill",
    "max_turns": 5,
    "token_budget": 1000,
    "timeout_seconds": 60,
}


@pytest.mark.parametrize(
    "model",
    [
        "--dangerously-skip-permissions",
        "-m",
        "sonnet --tools Bash",
        "opus\n",
        "<synthetic>",
        "x" * 201,
    ],
)
def test_a_model_name_can_never_become_a_cli_option(model: str) -> None:
    with pytest.raises(ValidationError):
        AgentInput(**AGENT_VALUES, model=model)
    with pytest.raises(ValidationError):
        AgentCheckInput(**CHECK, auth=TOKEN, model=model)


@pytest.mark.parametrize(
    "model", ["sonnet", "claude-sonnet-5-5", "claude-opus-5-5[1m]", "gpt-5.1-codex"]
)
def test_model_names_and_aliases_are_accepted(model: str) -> None:
    assert AgentInput(**AGENT_VALUES, model=model).model == model


def test_a_request_without_a_model_still_suits_older_runners() -> None:
    # Older runners refuse fields they do not know.
    assert "model" not in agent_payload(AgentInput(**AGENT_VALUES))
    assert "model" not in agent_payload(AgentCheckInput(**CHECK, auth=TOKEN))
    assert agent_payload(AgentInput(**AGENT_VALUES, model="opus"))["model"] == "opus"
    assert "effort" not in agent_payload(AgentInput(**AGENT_VALUES))
    assert "effort" not in agent_payload(AgentCheckInput(**CHECK, auth=TOKEN))
    assert agent_payload(AgentInput(**AGENT_VALUES, effort="low"))["effort"] == "low"


@pytest.mark.django_db
@pytest.mark.parametrize("model", ["", "opus"])
def test_the_runner_passes_the_chosen_model_only_when_there_is_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: Any, model: str
) -> None:
    settings.AGENT_BROKER_URL = "http://gateway:8001/gateway/agent/mcp"
    settings.AGENT_AUTH_ROOT = tmp_path / "agent-auth"
    RunnerSession.objects.create(
        session_id="run-1",
        run_id=1,
        repository="example/agents",
        commit_sha="a" * 40,
        image="test",
        container_name="sandbox",
        workspace_path=str(tmp_path / "workspace"),
        status="active",
    )
    monkeypatch.setattr(agents, "require_agent_configuration", lambda backend: IMAGE)
    monkeypatch.setattr(
        agents.DockerRunnerService, "reserve_command", Mock(return_value=None)
    )
    launched = Mock(return_value=agents.AgentOutput())
    monkeypatch.setattr(agents, "run_agent_container", launched)
    auth = encrypt_agent_auth(provisioning_public_key(), TOKEN)

    agents.execute_agent(
        "run-1", AgentInput(**(AGENT_VALUES | {"auth": auth}), model=model)
    )
    agents.check_agent(AgentCheckInput(**CHECK, auth=auth, model=model))

    for call in launched.call_args_list:
        configuration = call.args[2]
        assert configuration.get("model") == (model or None)
        # The model is data for the image, never part of the container command.
        assert model not in call.args[1] or not model


# Runs and checks sharing a login


def login_entries(root: Path) -> list[str]:
    """The login's folder, lock or staging copies, beside the runner's key."""
    return sorted(p.name for p in root.iterdir() if "c" * 32 in p.name)


def test_a_login_runs_several_agents_at_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: Any
) -> None:
    settings.AGENT_AUTH_ROOT = tmp_path / "agent-auth"
    monkeypatch.setattr(agents, "require_agent_configuration", lambda backend: IMAGE)
    monkeypatch.setattr(agents.DockerRunnerService, "remove_container", Mock())
    request = AgentCheckInput(
        **CHECK, auth=encrypt_agent_auth(provisioning_public_key(), TOKEN)
    )
    names: list[str] = []

    def run(
        command: list[str], output: BinaryIO, seconds: float, stdin: bytes | None
    ) -> int:
        names.append(command[command.index("--name") + 1])
        # A second check starts while the first is still running.
        if len(names) == 1:
            assert agents.check_agent(request).reason == "completed"
        output.write(b'{"succeeded": true, "reason": "completed"}')
        return 0

    stream_docker(monkeypatch, run)

    assert agents.check_agent(request).reason == "completed"
    # Each gets its own container, and both use the login's one folder.
    assert len(set(names)) == 2
    assert login_entries(settings.AGENT_AUTH_ROOT) == ["c" * 32]


def test_a_login_folder_created_meanwhile_is_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: Any
) -> None:
    settings.AGENT_AUTH_ROOT = tmp_path / "agent-auth"
    request = AgentCheckInput(
        **CHECK, auth=encrypt_agent_auth(provisioning_public_key(), TOKEN)
    )
    original = Path.rename

    def another_run_wins(self: Path, target: Path) -> Path:
        # Another run renames its own copy into place first.
        target.mkdir()
        (target / "claude-token").write_text("theirs")
        return original(self, target)

    monkeypatch.setattr(Path, "rename", another_run_wins)

    path = agents.provision_auth(request)

    assert (path / "claude-token").read_text() == "theirs"
    assert login_entries(settings.AGENT_AUTH_ROOT) == ["c" * 32]


def test_removing_a_login_deletes_its_folder_and_old_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: Any
) -> None:
    settings.AGENT_AUTH_ROOT = tmp_path / "agent-auth"
    request = AgentCheckInput(
        **CHECK, auth=encrypt_agent_auth(provisioning_public_key(), TOKEN)
    )
    agents.provision_auth(request)
    (settings.AGENT_AUTH_ROOT / f"{'c' * 32}.lock").touch()
    answer_docker(
        monkeypatch,
        lambda command, timeout: subprocess.CompletedProcess(command, 0, ""),
    )

    agents.remove_agent_credentials("c" * 32)

    assert login_entries(settings.AGENT_AUTH_ROOT) == []


def test_a_login_folder_keeps_only_the_login(tmp_path: Path, settings: Any) -> None:
    settings.AGENT_AUTH_ROOT = tmp_path / "agent-auth"
    request = AgentCheckInput(
        **CHECK, auth=encrypt_agent_auth(provisioning_public_key(), TOKEN)
    )
    path = agents.provision_auth(request)
    # What older releases let Codex leave here, with the folder as its home.
    (path / "memories_1.sqlite").write_text("an earlier run")
    (path / "shell_snapshots").mkdir()
    (path / "shell_snapshots" / "one.sh").write_text("echo")

    agents.provision_auth(request)

    assert sorted(p.name for p in path.iterdir()) == ["claude-token"]


def test_the_runner_leaves_the_codex_home_to_the_image(
    tmp_path: Path, settings: Any
) -> None:
    command = agent_command("run-7", tmp_path, IMAGE, EGRESS)

    assert not any("CODEX_HOME" in part for part in command)


# Runs on an API key


KEY = "sk-ant-api03-test-key"
KEY_VALUES: dict[str, Any] = {
    name: value
    for name, value in AGENT_VALUES.items()
    if name not in ("credential_key", "auth")
} | {"model": "claude-sonnet-5-5"}
SPEND = {
    "max_usd": 2.0,
    "input": 3.0,
    "output": 15.0,
    "cache_read": 0.3,
    "cache_write": 3.75,
}


@pytest.mark.django_db
@pytest.mark.parametrize("backend", ["claude_code", "codex"])
def test_an_api_key_reaches_only_the_containers_input(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: Any, backend: str
) -> None:
    settings.AGENT_BROKER_URL = "http://gateway:8001/gateway/agent/mcp"
    settings.AGENT_AUTH_ROOT = tmp_path / "agent-auth"
    RunnerSession.objects.create(
        session_id="run-1",
        run_id=1,
        repository="example/agents",
        commit_sha="a" * 40,
        image="test",
        container_name="sandbox",
        workspace_path=str(tmp_path / "workspace"),
        status="active",
    )
    monkeypatch.setattr(agents, "require_agent_configuration", lambda backend: IMAGE)
    reserve = Mock(return_value=None)
    monkeypatch.setattr(agents.DockerRunnerService, "reserve_command", reserve)
    launched = Mock(return_value=agents.AgentOutput())
    monkeypatch.setattr(agents, "run_agent_container", launched)
    sealed = encrypt_agent_auth(provisioning_public_key(), KEY)

    agents.execute_agent(
        "run-1",
        AgentInput(
            **KEY_VALUES | {"backend": backend}, api_key=sealed, spend_limit=SPEND
        ),
    )

    _, command, configuration, _ = launched.call_args.args
    assert configuration["api_key"] == KEY
    assert configuration["spend_limit"] == SPEND
    assert KEY not in str(command) and "dst=/auth" not in str(command)
    assert "agent-credential" not in str(command)
    assert KEY not in str(reserve.call_args)
    for path in tmp_path.rglob("*"):
        assert not path.is_file() or KEY.encode() not in path.read_bytes()


def test_a_run_has_either_a_login_or_a_key() -> None:
    AgentInput(**KEY_VALUES, api_key=KEY)
    for values in (
        KEY_VALUES,
        KEY_VALUES | {"api_key": KEY, "model": ""},
        AGENT_VALUES | {"api_key": KEY, "model": "opus"},
        AGENT_VALUES | {"spend_limit": SPEND},
        {**AGENT_VALUES, "auth": ""},
    ):
        with pytest.raises(ValidationError):
            AgentInput(**values)


def test_requests_leave_out_what_older_runners_do_not_know() -> None:
    login = agent_payload(AgentInput(**AGENT_VALUES))
    assert login["auth"] == TOKEN and login["broker_token"] == "broker"
    assert not {"api_key", "spend_limit"} & login.keys()
    key = agent_payload(AgentInput(**KEY_VALUES, api_key=KEY))
    assert key["api_key"] == KEY
    assert not {"auth", "credential_key", "spend_limit"} & key.keys()


def test_the_effort_reaches_the_container_only_when_chosen() -> None:
    chosen = agents.run_configuration(AgentInput(**AGENT_VALUES, effort="high"))
    assert chosen["effort"] == "high"
    assert "effort" not in agents.run_configuration(AgentInput(**AGENT_VALUES))
