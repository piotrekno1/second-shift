"""Names and hardening shared by every container the runner starts."""

from django.conf import settings

from secondshift.runner.backends import SandboxHost


def sandbox_name(session_id: str) -> str:
    return f"secondshift-{session_id}"


def agent_name(session_id: str) -> str:
    return f"secondshift-agent-{session_id}"


def setup_name(session_id: str) -> str:
    return f"secondshift-setup-{session_id}"


def sandbox_flags(host: SandboxHost) -> list[str]:
    """The runtime, hardening, limits and user every sandbox container gets.

    Callers add only their own mounts, network and temporary files.
    """
    return [
        *host.runtime_flags(),
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges:true",
        f"--pids-limit={settings.RUNNER_PIDS_LIMIT}",
        f"--memory={settings.RUNNER_MEMORY}b",
        # Docker otherwise lets the sandbox swap as much again as its memory.
        f"--memory-swap={settings.RUNNER_MEMORY}b",
        f"--cpus={settings.RUNNER_CPUS:g}",
        f"--user={settings.RUNNER_SANDBOX_UID}:{settings.RUNNER_SANDBOX_GID}",
    ]
