"""Where the runner's containers run.

The runner owns sessions and builds every Docker argument. A sandbox host is
the machine that runs those arguments: the runner's own Docker, or a fresh
Namespace VM for each session, as the server's operator chooses.
"""

from django.conf import settings

from secondshift.config.constants import SandboxHostName
from secondshift.runner.hosts.base import (
    RunnerConfigurationError,
    SameHost,
    SandboxHost,
    SandboxHosts,
)
from secondshift.runner.hosts.local import LocalHost

__all__ = [
    "LocalHost",
    "RunnerConfigurationError",
    "SameHost",
    "SandboxHost",
    "SandboxHosts",
    "get_host",
    "get_hosts",
]


def get_host() -> SandboxHost:
    """The runner's own Docker, for containers that serve every session."""
    return LocalHost()


def get_hosts() -> SandboxHosts:
    """Where this runner's sessions run, as its operator configured."""
    if settings.RUNNER_SANDBOX_HOST == SandboxHostName.NAMESPACE:
        from secondshift.runner.hosts.namespace import (  # noqa: PLC0415
            NamespaceHosts,
        )

        return NamespaceHosts()
    return SameHost(get_host())
