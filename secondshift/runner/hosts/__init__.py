"""Where the runner's containers run.

The runner owns sessions and builds every Docker argument. A sandbox host is
the machine that runs those arguments: the runner's own Docker, or a fresh
Namespace VM for each session, as the server's operator chooses.
"""

from django.conf import settings

from secondshift.config.constants import SandboxBackend, SandboxRuntime
from secondshift.runner.hosts.base import (
    RunnerConfigurationError,
    SameHost,
    SandboxHost,
    SandboxHosts,
    session_lifetime_seconds,
)
from secondshift.runner.hosts.local import LocalHost
from secondshift.runner_protocol.environments import SandboxIsolation

__all__ = [
    "LocalHost",
    "RunnerConfigurationError",
    "SameHost",
    "SandboxHost",
    "SandboxHosts",
    "get_host",
    "get_hosts",
    "sandbox_isolation",
    "session_lifetime_seconds",
]


def get_host() -> SandboxHost:
    """The runner's own Docker, for containers that serve every session."""
    return LocalHost()


def get_hosts() -> SandboxHosts:
    """Where this runner's sessions run, as its operator configured."""
    if settings.RUNNER_SANDBOX_BACKEND == SandboxBackend.NAMESPACE:
        from secondshift.runner.hosts.namespace import (  # noqa: PLC0415
            NamespaceHosts,
        )

        return NamespaceHosts()
    return SameHost(get_host())


def sandbox_isolation() -> SandboxIsolation:
    """What separates this runner's sandboxes, for the control plane to show."""
    if settings.RUNNER_SANDBOX_BACKEND == SandboxBackend.NAMESPACE:
        return SandboxIsolation.NAMESPACE
    if settings.RUNNER_RUNTIME == SandboxRuntime.GVISOR:
        return SandboxIsolation.GVISOR
    return SandboxIsolation.DOCKER
