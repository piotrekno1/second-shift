import logging
import os
import shutil
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from django.conf import settings
from django.db import IntegrityError, transaction

from secondshift.runner.agent_images import AGENT_IMAGES, agents_configured
from secondshift.runner.backends import (
    RunnerConfigurationError,
    SandboxHost,
    SandboxHosts,
    get_hosts,
)
from secondshift.runner.collection import (
    BASELINE_DIR,
    collect,
    record_baseline,
    record_workspace_commit,
)
from secondshift.runner.containers import (
    agent_name,
    sandbox_flags,
    sandbox_name,
    setup_name,
)
from secondshift.runner.dao import (
    complete_command,
    create_command,
    create_session,
    finish_starting,
    get_session,
    lock_session,
    session_command,
    set_command_timeout,
)
from secondshift.runner.egress import PROXY_IMAGE
from secondshift.runner.models import RunnerCommand, RunnerSession
from secondshift.runner.sources import sweep_sources, unpack_source
from secondshift.runner_protocol.collection import OUTPUTS_DIR
from secondshift.runner_protocol.sandbox import (
    SANDBOX_HISTORY_DIR,
    SANDBOX_OUTPUTS_DIR,
    SANDBOX_PULL_REQUEST_DIR,
    SANDBOX_SKILL_DIR,
)
from secondshift.runner_protocol.sessions import (
    SETUP_CALL_PREFIX,
    CommandRequest,
    CommandResult,
    RunnerProtocolError,
    RunnerSessionSpec,
)

logger = logging.getLogger(__name__)

TRUNCATION_MARKER = b"\n[... command output truncated by SecondShift ...]\n"
# Beside the workspace: the files earlier runs of the job saved.
HISTORY_DIR = "history"
# Beside the workspace: a skill from another repository.
SKILL_DIR = "skill"
# Beside the workspace: the changes of the pull request the run reviews.
PULL_REQUEST_DIR = "pull_request"
WORKSPACE_DIR = "workspace"
# The session folders the command sandbox mounts, and so all that reaches its host.
MOUNTED_DIRS = (WORKSPACE_DIR, OUTPUTS_DIR, HISTORY_DIR, SKILL_DIR, PULL_REQUEST_DIR)
# A command past its limit gets this long to stop after timeout's TERM
# before timeout sends KILL.
COMMAND_KILL_AFTER_SECONDS = 5
# How long past a command's limit the runner waits for timeout to end it.
# After that the runner stops the whole sandbox.
COMMAND_STOP_GRACE_SECONDS = 10


def docker_reason(completed: subprocess.CompletedProcess[str]) -> str:
    """Docker's last line of output, for an error that says why it failed."""
    lines = (completed.stderr or completed.stdout or "").strip().splitlines()
    return lines[-1] if lines else "no output"


def support_images(hosts: SandboxHosts) -> list[str]:
    """The agents' images, and the proxies' when the runner starts them."""
    images = list(AGENT_IMAGES.values()) if agents_configured(hosts) else []
    if settings.AGENT_MANAGED_PROXY or settings.RUNNER_SETUP_MANAGED_PROXY:
        images.append(PROXY_IMAGE)
    return images


def enabled_images() -> list[str]:
    """The images this runner pulls and runs. Nothing else runs."""
    return list(dict.fromkeys(settings.RUNNER_ENVIRONMENTS.images.values()))


def runner_images(hosts: SandboxHosts) -> list[str]:
    """Every image the runner pulls or bakes into its sandboxes' template."""
    return list(dict.fromkeys([*enabled_images(), *support_images(hosts)]))


def ignore_missing(
    function: Callable[..., object], path: str, error: BaseException
) -> None:
    """For rmtree: a file that is already gone is fine."""
    if not isinstance(error, FileNotFoundError):
        raise error


class DockerRunnerService:
    """Container operations and ORM-backed idempotency for the runner service."""

    def __init__(self, hosts: SandboxHosts | None = None) -> None:
        self.hosts = hosts or get_hosts()

    def verify_configuration(self) -> None:
        settings.RUNNER_WORK_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
        sweep_sources()
        self.hosts.verify(runner_images(self.hosts))
        if self.hosts.shared is not None:
            self.ensure_image(self.hosts.shared)

    def ensure_image(self, host: SandboxHost) -> None:
        """Pull every image this runner uses at startup, so no run waits on it."""
        for image in runner_images(self.hosts):
            self.pull_image(host, image)

    def pull_image(self, host: SandboxHost, image: str) -> None:
        if not host.run("image", "inspect", image, timeout=15).returncode:
            return
        pulled = host.run("pull", image, timeout=600)
        if pulled.returncode:
            raise RunnerConfigurationError(
                f"Couldn't pull the image {image}: {docker_reason(pulled)}"
            )

    def start(self, spec: RunnerSessionSpec) -> str:
        image = settings.RUNNER_ENVIRONMENTS.image(spec.environment)
        if not image:
            raise RunnerProtocolError(
                f"This runner has no {spec.environment} environment."
            )
        session_id = spec.session_id
        container_name = sandbox_name(session_id)
        session_root = (settings.RUNNER_WORK_ROOT / "sessions" / session_id).resolve()
        self.require_owned_path(session_root)
        workspace = session_root / WORKSPACE_DIR

        with transaction.atomic():
            session = lock_session(session_id)
            if session is None:
                try:
                    session = create_session(
                        session_id=session_id,
                        run_id=spec.run_id,
                        repository=spec.repository,
                        commit_sha=spec.commit_sha,
                        image=image,
                        source_sha256=spec.source_sha256,
                        collect_changes=spec.collect_changes,
                        history_sha256=spec.history_sha256,
                        skill_sha256=spec.skill_sha256,
                        pull_request_sha256=spec.pull_request_sha256,
                        setup=list(spec.setup),
                        container_name=container_name,
                        workspace_path=str(workspace),
                    )
                except IntegrityError as error:
                    raise RunnerProtocolError(
                        "The run already has a runner session."
                    ) from error
            else:
                self.require_matching_spec(session, spec, image)
                if session.status == RunnerSession.Status.ACTIVE:
                    host = self.hosts.attach(session_id)
                    if not self.container_exists(host, container_name):
                        raise RunnerProtocolError(
                            "The recorded runner session has lost its container."
                        )
                    return session_id
                raise RunnerProtocolError(
                    "The previous session outcome is not reusable; it will not be repeated."
                )

        self.remove_workspace(session_root)
        workspace.mkdir(parents=True, mode=0o700)
        (session_root / OUTPUTS_DIR).mkdir(mode=0o700)
        (session_root / HISTORY_DIR).mkdir(mode=0o700)
        (session_root / SKILL_DIR).mkdir(mode=0o700)
        (session_root / PULL_REQUEST_DIR).mkdir(mode=0o700)
        host: SandboxHost | None = None
        try:
            host = self.hosts.open(spec)
            self.remove_container(host, container_name)
            self.prepare_sandbox(host, spec, image, container_name, workspace)
            set_command_timeout(session_id, self.has_timeout(host, container_name))
        except Exception:
            # Raise why the start failed, not why the cleanup did.
            try:
                if host is not None:
                    self.remove_container(host, container_name)
                self.hosts.close(session_id)
            except Exception:
                logger.exception("Could not release session %s's host", session_id)
            self.remove_workspace(session_root)
            finish_starting(session_id, RunnerSession.Status.ERROR)
            raise
        if not finish_starting(session_id, RunnerSession.Status.ACTIVE):
            # A stop came while the sandbox started, so remove what it missed.
            self.stop(session_id)
            raise RunnerProtocolError("The session was stopped while it started.")
        return session_id

    @staticmethod
    def has_timeout(host: SandboxHost, container_name: str) -> bool:
        """Whether the sandbox image can run a command under timeout."""
        probe = host.run("exec", container_name, "timeout", "1", "true")
        return probe.returncode == 0

    def prepare_sandbox(
        self,
        host: SandboxHost,
        spec: RunnerSessionSpec,
        image: str,
        container_name: str,
        workspace: Path,
    ) -> None:
        """Unpack the commit and the folders beside it, record the commit, and
        start the container."""
        unpack_source(spec.source_sha256, workspace)
        history = workspace.parent / HISTORY_DIR
        if spec.history_sha256:
            unpack_source(spec.history_sha256, history)
        skill = workspace.parent / SKILL_DIR
        if spec.skill_sha256:
            unpack_source(spec.skill_sha256, skill)
        pull_request = workspace.parent / PULL_REQUEST_DIR
        if spec.pull_request_sha256:
            unpack_source(spec.pull_request_sha256, pull_request)
        if spec.collect_changes:
            record_baseline(workspace.parent, workspace)
        record_workspace_commit(workspace, spec.repository, spec.commit_sha)
        self.prepare_workspace_permissions(workspace)
        self.prepare_workspace_permissions(workspace.parent / OUTPUTS_DIR)
        self.prepare_workspace_permissions(history)
        self.prepare_workspace_permissions(skill)
        self.prepare_workspace_permissions(pull_request)
        # A host with its own Docker, such as a VM, has not pulled it yet.
        self.pull_image(host, image)
        if self.hosts.proxies_per_session and not spec.agent.uses_model_api:
            # Its agent runs here too. Pulled now, so the run's time goes to it.
            self.pull_image(host, AGENT_IMAGES[spec.agent])
            self.pull_image(host, PROXY_IMAGE)
        for name in MOUNTED_DIRS:
            host.put(workspace.parent / name)
        completed = host.run(
            *self.create_command(host, image, container_name, workspace)
        )
        if completed.returncode:
            raise RunnerProtocolError(
                f"The runner could not create the sandbox: {docker_reason(completed)}"
            )
        completed = host.run("start", container_name)
        if completed.returncode:
            raise RunnerProtocolError(
                f"The runner could not start the sandbox: {docker_reason(completed)}"
            )

    def execute(self, session_id: str, request: CommandRequest) -> CommandResult:
        cached = self.reserve_command(session_id, request)
        if cached is not None:
            return cached
        session = get_session(session_id)
        host = self.hosts.attach(session_id)
        timeout = min(request.timeout_seconds, settings.RUNNER_COMMAND_TIMEOUT_SECONDS)
        argv = list(request.argv)
        runner_timeout = timeout
        if session.command_timeout:
            # timeout ends the command and its children inside the sandbox.
            # Stopping the sandbox would end the agent's whole run.
            argv = [
                "timeout",
                "-k",
                str(COMMAND_KILL_AFTER_SECONDS),
                str(timeout),
                *argv,
            ]
            runner_timeout = (
                timeout + COMMAND_KILL_AFTER_SECONDS + COMMAND_STOP_GRACE_SECONDS
            )
        command = [
            "exec",
            "--workdir",
            request.workdir,
            session.container_name,
            *argv,
        ]
        started = time.monotonic()
        result = self.run_captured(host, request.call_id, command, runner_timeout)
        # GNU timeout exits 124 or 137 and BusyBox with the signal's code, so
        # the time the command took is what shows that timeout ended it.
        ended_in_sandbox = bool(
            session.command_timeout
            and not result.timed_out
            and result.exit_code
            and time.monotonic() - started >= timeout
        )
        if ended_in_sandbox:
            result = replace(result, timed_out=True)
        complete_command(
            session,
            request.call_id,
            result.exit_code,
            result.output,
            result.timed_out,
        )
        if result.timed_out and not ended_in_sandbox:
            # The command outlived timeout, or the image has none.
            self.stop(session_id)
        elif result.exit_code:
            # gVisor ends the whole sandbox when it runs out of memory, so
            # later commands could never succeed. Docker sets OOMKilled at
            # once but reports the container running a little longer.
            if self.container_oom_killed(host, session.container_name):
                self.stop(session_id)
                raise RunnerProtocolError("The sandbox ran out of memory.")
            if not self.container_running(host, session.container_name):
                self.stop(session_id)
                raise RunnerProtocolError("The sandbox stopped unexpectedly.")
        return result

    def run_captured(
        self, host: SandboxHost, call_id: str, command: list[str], timeout: int
    ) -> CommandResult:
        """Run docker, keeping the start and end of long output."""
        output_descriptor, output_name = tempfile.mkstemp(
            dir=settings.RUNNER_WORK_ROOT, prefix="command-output-"
        )
        output_path = Path(output_name)
        timed_out = False
        exit_code: int | None = None
        try:
            with os.fdopen(output_descriptor, "wb") as output:
                try:
                    exit_code = host.stream(command, output, timeout)
                except subprocess.TimeoutExpired:
                    timed_out = True
            return CommandResult(
                call_id=call_id,
                exit_code=exit_code,
                output=self.read_output(output_path),
                timed_out=timed_out,
            )
        finally:
            output_path.unlink(missing_ok=True)

    def collect(self, session_id: str) -> Path:
        """Stop the sandbox and archive its changes and saved files.

        The sandbox stops first, so nothing changes the files while the runner
        reads them. Asking again returns the same archive.
        """
        try:
            session = get_session(session_id)
        except RunnerSession.DoesNotExist as error:
            raise RunnerProtocolError("Unknown runner session.") from error
        if session.status != RunnerSession.Status.ACTIVE:
            raise RunnerProtocolError("The session has ended, so its files are gone.")
        workspace = Path(session.workspace_path)
        session_root = workspace.parent.resolve()
        self.require_owned_path(session_root)
        host = self.hosts.attach(session_id)
        self.remove_container(host, agent_name(session_id))
        self.remove_container(host, setup_name(session_id))
        host.run("kill", session.container_name)
        if self.container_running(host, session.container_name):
            raise RunnerProtocolError("The runner could not stop the sandbox.")
        # The comparison runs here, against the baseline the host never had.
        if (session_root / BASELINE_DIR).is_dir():
            host.get(workspace)
        host.get(session_root / OUTPUTS_DIR)
        return collect(session_root, workspace)

    def stop(self, session_id: str) -> None:
        with transaction.atomic():
            session = lock_session(session_id)
            if session is None:
                return
            session.status = RunnerSession.Status.STOPPED
            session.save(update_fields=("status", "updated_at"))
            container_name = session.container_name
            workspace = Path(session.workspace_path)
        try:
            host: SandboxHost | None = self.hosts.attach(session_id)
        except RunnerProtocolError:
            # It never got a host.
            host = None
        if host is not None:
            self.remove_container(host, agent_name(session_id))
            self.remove_container(host, setup_name(session_id))
            self.remove_container(host, container_name)
            host.discard(workspace.parent)
        self.remove_workspace(workspace.parent)
        # Last, so a host that can't be released yet fails a stop that can
        # be repeated.
        self.hosts.close(session_id)

    def reserve_command(
        self, session_id: str, request: CommandRequest, setup: bool = False
    ) -> CommandResult | None:
        """Record a call before it runs, or return its earlier result.

        The agent's first call closes setup for good, so commands with network
        access never run once the agent could have read untrusted input.
        """
        if request.call_id.startswith(SETUP_CALL_PREFIX) != setup:
            raise RunnerProtocolError("Only setup commands may use setup call IDs.")
        with transaction.atomic():
            session = lock_session(session_id, active_only=True)
            if session is None:
                raise RunnerProtocolError("Unknown or inactive runner session.")
            if setup and session.setup_closed:
                raise RunnerProtocolError("Setup can't run once the agent has started.")
            if not setup and not session.setup_closed:
                session.setup_closed = True
                session.save(update_fields=("setup_closed", "updated_at"))
            command = session_command(session, request.call_id)
            if command is None:
                create_command(session, request.call_id, request.fingerprint)
                return None
            if command.fingerprint != request.fingerprint:
                raise RunnerProtocolError(
                    "A tool call ID was reused with different arguments."
                )
            if command.status != RunnerCommand.Status.COMPLETED:
                raise RunnerProtocolError(
                    "The previous execution outcome is unknown; it will not be repeated."
                )
            return CommandResult(
                call_id=command.call_id,
                exit_code=command.exit_code,
                output=command.output,
                timed_out=command.timed_out,
            )

    @staticmethod
    def require_matching_spec(
        session: RunnerSession, spec: RunnerSessionSpec, image: str
    ) -> None:
        recorded = (
            session.run_id,
            session.repository,
            session.commit_sha,
            session.image,
            session.source_sha256,
            session.collect_changes,
            session.history_sha256,
            session.skill_sha256,
            session.pull_request_sha256,
            tuple(session.setup),
        )
        requested = (
            spec.run_id,
            spec.repository,
            spec.commit_sha,
            image,
            spec.source_sha256,
            spec.collect_changes,
            spec.history_sha256,
            spec.skill_sha256,
            spec.pull_request_sha256,
            spec.setup,
        )
        if recorded != requested:
            raise RunnerProtocolError("The run already has a different session spec.")

    @staticmethod
    def create_command(
        host: SandboxHost, image: str, container_name: str, workspace: Path
    ) -> list[str]:
        """The docker create arguments for a session's command sandbox."""
        root = workspace.parent
        return [
            "create",
            "--name",
            container_name,
            *sandbox_flags(host),
            "--network=none",
            "--tmpfs=/tmp:rw,noexec,nosuid,size=256m",
            # Bind mounts are writable by default. Docker rejects a bare "rw" field.
            f"--mount=type=bind,src={host.path(workspace)},dst=/workspace",
            # Files the agent hands back. The runner collects them at the end.
            f"--mount=type=bind,src={host.path(root / OUTPUTS_DIR)},"
            f"dst={SANDBOX_OUTPUTS_DIR}",
            # Files earlier runs of the job saved. The sandbox can only read them.
            f"--mount=type=bind,src={host.path(root / HISTORY_DIR)},"
            f"dst={SANDBOX_HISTORY_DIR},readonly",
            # A skill from another repository. The sandbox can only read it,
            # and it is never part of the repository's changes.
            f"--mount=type=bind,src={host.path(root / SKILL_DIR)},"
            f"dst={SANDBOX_SKILL_DIR},readonly",
            # The pull request the run reviews. The sandbox can only read it.
            f"--mount=type=bind,src={host.path(root / PULL_REQUEST_DIR)},"
            f"dst={SANDBOX_PULL_REQUEST_DIR},readonly",
            "--workdir=/workspace",
            "--env=HOME=/tmp",
            # Skills that run Python must not leave bytecode in the repository.
            "--env=PYTHONDONTWRITEBYTECODE=1",
            # Docker Desktop shows bind-mounted files under another owner, and
            # git then refuses the workspace's repository. The agent owns every
            # file in the sandbox anyway, so git's ownership check adds nothing.
            "--env=GIT_CONFIG_COUNT=1",
            "--env=GIT_CONFIG_KEY_0=safe.directory",
            "--env=GIT_CONFIG_VALUE_0=/workspace",
            image,
            "sleep",
            "infinity",
        ]

    @staticmethod
    def prepare_workspace_permissions(workspace: Path) -> None:
        uid = settings.RUNNER_SANDBOX_UID
        gid = settings.RUNNER_SANDBOX_GID
        for root, directories, files in os.walk(workspace):
            for name in [*directories, *files]:
                os.chown(Path(root) / name, uid, gid, follow_symlinks=False)
        os.chown(workspace, uid, gid, follow_symlinks=False)

    @staticmethod
    def read_output(path: Path) -> str:
        limit = settings.RUNNER_COMMAND_OUTPUT_MAX_BYTES
        size = path.stat().st_size
        with path.open("rb") as stream:
            if size <= limit:
                content = stream.read()
            else:
                remaining = max(limit - len(TRUNCATION_MARKER), 0)
                head_size = remaining // 2
                tail_size = remaining - head_size
                head = stream.read(head_size)
                stream.seek(size - tail_size)
                content = head + TRUNCATION_MARKER + stream.read(tail_size)
        return content[:limit].decode(errors="replace")

    @staticmethod
    def container_exists(host: SandboxHost, name: str) -> bool:
        return host.run("inspect", name, timeout=10).returncode == 0

    @staticmethod
    def container_state(host: SandboxHost, name: str, field: str) -> bool:
        completed = host.run(
            "inspect", "--format", f"{{{{.State.{field}}}}}", name, timeout=10
        )
        return completed.returncode == 0 and completed.stdout.strip() == "true"

    def container_running(self, host: SandboxHost, name: str) -> bool:
        return self.container_state(host, name, "Running")

    def container_oom_killed(self, host: SandboxHost, name: str) -> bool:
        return self.container_state(host, name, "OOMKilled")

    @staticmethod
    def remove_container(host: SandboxHost, name: str) -> None:
        host.run("rm", "--force", name)

    def remove_workspace(self, path: Path) -> None:
        path = path.resolve()
        self.require_owned_path(path)
        # Two stops of one session can remove it at the same time.
        shutil.rmtree(path, onexc=ignore_missing)

    @staticmethod
    def require_owned_path(path: Path) -> None:
        sessions_root = (settings.RUNNER_WORK_ROOT / "sessions").resolve()
        if path == sessions_root or not path.is_relative_to(sessions_root):
            raise RunnerProtocolError("Runner workspace escaped its owned root.")


def get_runner_service() -> DockerRunnerService:
    return DockerRunnerService()
