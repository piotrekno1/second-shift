"""Where the runner's containers run.

The runner owns sessions and builds every Docker argument. A sandbox host is
the machine that runs those arguments. Today that is the runner's own machine.
"""

from secondshift.runner.hosts.base import RunnerConfigurationError, SandboxHost
from secondshift.runner.hosts.local import LocalHost

__all__ = ["LocalHost", "RunnerConfigurationError", "SandboxHost", "get_host"]


def get_host() -> SandboxHost:
    """The host this runner starts its containers on."""
    return LocalHost()
