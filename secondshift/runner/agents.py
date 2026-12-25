"""Server-owned agent containers. Repository command sessions stay offline."""

import fcntl
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path

from django.conf import settings

from secondshift.agent.image.outcomes import (
    AUTH_FILES,
    AgentConfig,
    AgentOutcome,
)
from secondshift.runner.agent_credentials import decrypt_agent_auth
from secondshift.runner.agent_images import (
    AGENT_IMAGES,
    WRAPPER_MOUNT,
    agents_configured,
    api_keys_supported,
    wrapper_folder,
)
from secondshift.runner.backends import SandboxHost, SandboxHosts, get_host, get_hosts
from secondshift.runner.containers import agent_name, sandbox_flags
from secondshift.runner.dao import get_session, is_session_active
from secondshift.runner.egress import (
    PROXY_IMAGE,
    AgentEgress,
    prepare_egress,
    session_egress,
)
from secondshift.runner.inbox import session_inbox
from secondshift.runner.relay import relaying
from secondshift.runner.services import DockerRunnerService
from secondshift.runner_protocol.agents import AGENT_BROKER_PATH, AgentBackend
from secondshift.runner_protocol.schemas import AgentCheckInput, AgentInput, AgentOutput
from secondshift.runner_protocol.sessions import CommandRequest, RunnerProtocolError

# A login check asks for one short answer, with no tools.
CHECK_PROMPT = "Reply with the single word OK."
CHECK_TOKEN_BUDGET = 50_000
CHECK_TIMEOUT_SECONDS = 20
# A check on a VM waits this long for a Codex run with the same login.
CHECK_LOGIN_WAIT_SECONDS = 60
LOGIN_POLL_SECONDS = 1
# The folders in a session, or a check, that go to its own host.
AGENT_PROXY_DIR = "agent-proxy"
AGENT_LOGIN_DIR = "agent-login"
INBOX_DIR = "inbox"
LOGIN_LOCK_DIR = "login-locks"
# A Codex login is a few kilobytes.
MAX_LOGIN_BYTES = 64 * 1024


def require_agent_configuration(backend: AgentBackend) -> str:
    """The pinned image the backend's CLI runs in."""
    hosts = get_hosts()
    if not agents_configured(hosts):
        raise RunnerProtocolError(
            "CLI agent execution is not configured on the runner."
        )
    if not hosts.proxies_per_session:
        get_host().verify_runtime()
    return AGENT_IMAGES[backend]


def agent_command(
    session_id: str,
    auth_path: Path | None,
    image: str,
    egress: AgentEgress,
    host: SandboxHost | None = None,
) -> list[str]:
    """The agent container's docker arguments, on the runner's own Docker
    unless a host is named. A run on an API key has no login to mount."""
    host = host or get_host()
    uid, gid = settings.RUNNER_SANDBOX_UID, settings.RUNNER_SANDBOX_GID
    # No resolver. Agents reach the proxy and the gateway by address, and the
    # proxy looks up provider names itself.
    return [
        "run",
        "--rm",
        "--interactive",
        "--name",
        agent_name(session_id),
        *sandbox_flags(host),
        # Internal, so the egress proxy is the only way out.
        f"--network={settings.AGENT_NETWORK}",
        *egress.flags(),
        f"--tmpfs=/tmp:rw,nosuid,size=256m,uid={uid},gid={gid}",
        *(login_flags(host, auth_path) if auth_path else ()),
        f"--mount=type=bind,src={host.path(wrapper_folder())},dst={WRAPPER_MOUNT},readonly",
        f"--env=PYTHONPATH={WRAPPER_MOUNT}",
        "--workdir=/tmp",
        "--env=HOME=/tmp",
        "--env=CLAUDE_CONFIG_DIR=/tmp/claude",
        "--env=DISABLE_AUTOUPDATER=1",
        "--log-driver=none",
        "--entrypoint=python3",
        image,
        "-m",
        "secondshift.agent.image.agent",
    ]


def login_flags(host: SandboxHost, auth_path: Path) -> list[str]:
    """The login, and the label that finds its containers when it is removed."""
    return [
        f"--mount=type=bind,src={host.path(auth_path)},dst=/auth",
        f"--label=secondshift.agent-credential={auth_path.name}",
    ]


def provision_auth(request: AgentInput | AgentCheckInput) -> Path:
    """The login's directory, created on its first run or check.

    A login's runs share it, as terminals on a laptop share the CLI's home, so
    Codex's refreshed tokens reach every later run. It is built beside its
    final name and renamed into place, so runs starting together never see it
    half written.
    """
    root = settings.AGENT_AUTH_ROOT.resolve()
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = root / request.credential_key
    # Keys are random, server-issued, immutable per reconnect. No paths from repos.
    if not path.exists():
        auth = decrypt_agent_auth(request.auth.get_secret_value())
        staging = Path(tempfile.mkdtemp(dir=root, prefix=f".{request.credential_key}-"))
        target = staging / AUTH_FILES[request.backend]
        target.write_text(auth)
        target.chmod(0o600)
        uid, gid = settings.RUNNER_SANDBOX_UID, settings.RUNNER_SANDBOX_GID
        if os.geteuid() == 0:
            os.chown(target, uid, gid)
            os.chown(staging, uid, gid)
        try:
            staging.rename(path)
        except OSError:
            # Another run or check created it first.
            shutil.rmtree(staging)
    if path.is_symlink() or not path.is_dir():
        raise RunnerProtocolError("Invalid agent credential directory.")
    forget_cli_state(path)
    return path


def forget_cli_state(path: Path) -> None:
    """Keep only the login in its folder.

    Older releases ran Codex with this folder as its home, so its state,
    logs and memories from earlier runs may be here. Each run now has a home
    of its own.
    """
    logins = set(AUTH_FILES.values())
    for entry in path.iterdir():
        if entry.name in logins:
            continue
        if entry.is_dir() and not entry.is_symlink():
            shutil.rmtree(entry, ignore_errors=True)
        else:
            entry.unlink(missing_ok=True)


def execute_agent(session_id: str, request: AgentInput) -> AgentOutput:
    """Run the agent. Runs with the same login may run at once."""
    image = require_agent_configuration(request.backend)
    if not is_session_active(session_id):
        raise RunnerProtocolError("Unknown or inactive runner session.")
    hosts = get_hosts()
    if request.model_token.get_secret_value() and not api_keys_supported(hosts):
        raise RunnerProtocolError(
            "This runner's agents can't use an API key. Its agent broker URL "
            f"must end in /{AGENT_BROKER_PATH}."
        )
    if hosts.proxies_per_session:
        return execute_on_session_host(hosts, session_id, request, image)
    # Before the reservation, so a missing proxy leaves the run retryable.
    egress = prepare_egress()
    reserve_execution(DockerRunnerService(), session_id, request)
    auth_path = provision_auth(request) if request.credential_key else None
    configuration = run_configuration(request, settings.AGENT_BROKER_URL)
    with relaying(session_id, *relay_tokens(request)):
        return run_agent_container(
            agent_name(session_id),
            agent_command(session_id, auth_path, image, egress),
            configuration,
            request.timeout_seconds,
        )


def reserve_execution(
    service: DockerRunnerService, session_id: str, request: AgentInput
) -> None:
    """Reserve once, before starting the process: an ambiguous outcome is not
    retried."""
    reservation = CommandRequest(
        call_id="agent-execution",
        argv=(request.backend, request.credential_key or "api-key"),
    )
    if service.reserve_command(session_id, reservation) is not None:
        raise RunnerProtocolError("This agent execution cannot be repeated.")


def relay_tokens(request: AgentInput) -> tuple[str, str]:
    """The tokens the agent's tool calls and model calls carry."""
    return (
        request.broker_token.get_secret_value(),
        request.model_token.get_secret_value(),
    )


def run_configuration(request: AgentInput, broker_url: str) -> AgentConfig:
    configuration: AgentConfig = {
        "backend": request.backend,
        "broker_url": broker_url,
        "broker_token": request.broker_token.get_secret_value(),
        "prompt": request.prompt,
        "max_turns": request.max_turns,
        "token_budget": request.token_budget,
        "subagents": request.subagents if request.backend.starts_subagents else 0,
    }
    if request.model:
        configuration["model"] = request.model
    if token := request.model_token.get_secret_value():
        # Whatever answers tool calls, the gateway or the relay in its place,
        # answers model calls too.
        root = broker_url.removesuffix(AGENT_BROKER_PATH)
        configuration["model_url"] = root + request.backend.model_api
        configuration["model_token"] = token
    return configuration


def execute_on_session_host(
    hosts: SandboxHosts, session_id: str, request: AgentInput, image: str
) -> AgentOutput:
    """Run the agent on the session's own host, such as its VM.

    Its proxy and inbox run there too. The worker still answers its calls
    through the relay.
    """
    session = get_session(session_id)
    folder = Path(session.workspace_path).parent
    host = hosts.attach(session_id)
    with one_run_per_login(request, request.timeout_seconds / 2):
        # Before the reservation, so a missing proxy leaves the run retryable.
        egress = session_egress(host, folder / AGENT_PROXY_DIR)
        reserve_execution(DockerRunnerService(hosts), session_id, request)
        login = provision_auth(request) if request.credential_key else None
        copy = None
        if login:
            copy = copy_login(login, folder / AGENT_LOGIN_DIR, request.backend)
            host.put(copy)
        host.put(wrapper_folder())
        with (
            relaying(session_id, *relay_tokens(request)),
            session_inbox(host, folder / INBOX_DIR, settings.AGENT_NETWORK) as broker,
        ):
            output = run_agent_container(
                agent_name(session_id),
                agent_command(
                    session_id, copy, image, replace(egress, broker_url=broker), host
                ),
                run_configuration(request, broker),
                request.timeout_seconds,
                host,
            )
        if login and copy:
            keep_refreshed_login(host, copy, login, request.backend)
        return output


@contextmanager
def one_run_per_login(
    request: AgentInput | AgentCheckInput, wait_seconds: float
) -> Iterator[None]:
    """Codex runs on VMs take turns with a login.

    Each VM has a copy of the login. Codex refreshes it now and then, and the
    refresh replaces the old token, so two copies refreshing at once would
    break one of them. Claude Code's login never changes, and a run on an API
    key has none.
    """
    if request.backend != AgentBackend.CODEX or not request.credential_key:
        yield
        return
    folder = settings.RUNNER_WORK_ROOT / LOGIN_LOCK_DIR
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (folder / request.credential_key).open("a") as stream:
        deadline = time.monotonic() + wait_seconds
        while True:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise RunnerProtocolError(
                        "Another run is using this Codex login. Try again when it ends."
                    ) from None
                time.sleep(LOGIN_POLL_SECONDS)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def copy_login(login: Path, copy: Path, backend: AgentBackend) -> Path:
    """The login file alone, in a folder that goes to the VM."""
    shutil.rmtree(copy, ignore_errors=True)
    copy.mkdir(parents=True, mode=0o700)
    name = AUTH_FILES[backend]
    target = copy / name
    shutil.copyfile(login / name, target)
    target.chmod(0o600)
    if os.geteuid() == 0:
        uid, gid = settings.RUNNER_SANDBOX_UID, settings.RUNNER_SANDBOX_GID
        os.chown(target, uid, gid)
        os.chown(copy, uid, gid)
    return copy


def keep_refreshed_login(
    host: SandboxHost, copy: Path, login: Path, backend: AgentBackend
) -> None:
    """Bring back a login the CLI refreshed on the VM, so later runs use it.

    Only Codex refreshes its login. A file that isn't a login is ignored. The
    login is read, not copied into the session's folder, which a stop may be
    removing at the same time.
    """
    if backend != AgentBackend.CODEX:
        return
    name = AUTH_FILES[backend]
    try:
        refreshed = host.read(copy / name, MAX_LOGIN_BYTES)
    except RunnerProtocolError:
        return
    if refreshed == (login / name).read_bytes():
        return
    try:
        tokens = json.loads(refreshed).get("tokens")
    except (ValueError, AttributeError):
        return
    if not isinstance(tokens, dict):
        return
    staging = login / f".{name}.refreshed"
    staging.write_bytes(refreshed)
    staging.chmod(0o600)
    if os.geteuid() == 0:
        os.chown(staging, settings.RUNNER_SANDBOX_UID, settings.RUNNER_SANDBOX_GID)
    staging.replace(login / name)


def check_agent(request: AgentCheckInput) -> AgentOutput:
    """Run the login's CLI once with a fixed prompt, no tools and no repository."""
    image = require_agent_configuration(request.backend)
    auth_path = provision_auth(request)
    name = f"check-{request.credential_key}-{uuid.uuid4().hex[:8]}"
    configuration: AgentConfig = {
        "backend": request.backend,
        "prompt": CHECK_PROMPT,
        "max_turns": 1,
        "token_budget": CHECK_TOKEN_BUDGET,
    }
    if request.model:
        configuration["model"] = request.model
    hosts = get_hosts()
    if hosts.proxies_per_session:
        return check_on_own_host(hosts, request, name, image, auth_path, configuration)
    return run_agent_container(
        agent_name(name),
        agent_command(name, auth_path, image, prepare_egress()),
        configuration,
        CHECK_TIMEOUT_SECONDS,
    )


def check_on_own_host(
    hosts: SandboxHosts,
    request: AgentCheckInput,
    name: str,
    image: str,
    login: Path,
    configuration: AgentConfig,
) -> AgentOutput:
    """A check on a host of its own, such as a VM made just for it."""
    folder = settings.RUNNER_WORK_ROOT.resolve() / "checks" / name
    try:
        with (
            one_run_per_login(request, CHECK_LOGIN_WAIT_SECONDS),
            hosts.check_host() as host,
        ):
            service = DockerRunnerService(hosts)
            service.pull_image(host, image)
            service.pull_image(host, PROXY_IMAGE)
            egress = session_egress(host, folder / AGENT_PROXY_DIR)
            copy = copy_login(login, folder / AGENT_LOGIN_DIR, request.backend)
            host.put(copy)
            host.put(wrapper_folder())
            output = run_agent_container(
                agent_name(name),
                agent_command(name, copy, image, egress, host),
                configuration,
                CHECK_TIMEOUT_SECONDS,
                host,
            )
            keep_refreshed_login(host, copy, login, request.backend)
            return output
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def run_agent_container(
    name: str,
    command: list[str],
    configuration: AgentConfig,
    timeout: int,
    host: SandboxHost | None = None,
) -> AgentOutput:
    # Auth and the broker token never appear in argv, Docker env, logs, or DBOS.
    host = host or get_host()
    with tempfile.TemporaryFile() as output:
        try:
            exit_code = host.stream(
                command,
                output,
                timeout,
                stdin=json.dumps(configuration).encode(),
                keep_stderr=False,
            )
            output.seek(0)
            data = output.read(settings.RUNNER_COMMAND_OUTPUT_MAX_BYTES + 1)
            if exit_code:
                return AgentOutput(reason=AgentOutcome.AGENT_STOPPED)
            if len(data) > settings.RUNNER_COMMAND_OUTPUT_MAX_BYTES:
                return AgentOutput(reason=AgentOutcome.AGENT_FAILED)
            try:
                return AgentOutput.model_validate_json(data)
            except ValueError:
                return AgentOutput(reason=AgentOutcome.INVALID_AGENT_OUTPUT)
        except subprocess.TimeoutExpired:
            return AgentOutput(reason=AgentOutcome.TIMED_OUT)
        finally:
            DockerRunnerService.remove_container(host, name)


def remove_agent_credentials(key: str) -> None:
    """Stop consumers before removing a disconnected login's CLI cache."""
    if not re.fullmatch(r"[0-9a-f]{32}", key):
        raise RunnerProtocolError("Invalid credential key.")
    host = get_host()
    listed = host.run(
        "ps",
        "--all",
        "--quiet",
        "--filter",
        f"label=secondshift.agent-credential={key}",
        timeout=15,
    )
    if listed.returncode:
        raise RunnerProtocolError("The runner could not revoke agent credentials.")
    for container in listed.stdout.splitlines():
        if not re.fullmatch(r"[0-9a-f]{12,64}", container):
            raise RunnerProtocolError(
                "Docker returned an invalid container identifier."
            )
        DockerRunnerService.remove_container(host, container)
    root = settings.AGENT_AUTH_ROOT.resolve()
    path = root / key
    if path.is_symlink():
        raise RunnerProtocolError("Invalid agent credential directory.")
    if path.exists():
        shutil.rmtree(path)
    # Left by releases that let a login run one job at a time.
    (root / f"{key}.lock").unlink(missing_ok=True)
