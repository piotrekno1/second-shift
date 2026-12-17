"""Where the runner's containers run.

The runner owns sessions and builds every Docker argument. A sandbox host is
the machine that runs those arguments: the runner's own Docker, or a fresh
Namespace or E2B VM for each session, as the server's operator chooses.
"""

from django.conf import settings
from django.utils.module_loading import import_string

from secondshift.config.constants import SandboxBackend
from secondshift.runner.backends.base import (
    RunnerConfigurationError,
    SameHost,
    SandboxHost,
    SandboxHosts,
    session_lifetime_seconds,
)
from secondshift.runner.backends.local import LocalHost
from secondshift.runner_protocol.environments import SandboxIsolation

__all__ = [
    "LocalHost",
    "RunnerConfigurationError",
    "SameHost",
    "SandboxHost",
    "SandboxHosts",
    "get_host",
    "get_hosts",
    "hosts_class",
    "sandbox_isolation",
    "session_lifetime_seconds",
]

# Each backend's hosts. A backend is imported only when chosen, with its client.
BACKENDS = {
    SandboxBackend.DOCKER: "secondshift.runner.backends.local.LocalHosts",
    SandboxBackend.NAMESPACE: "secondshift.runner.backends.namespace.NamespaceHosts",
    SandboxBackend.E2B: "secondshift.runner.backends.e2b.E2BHosts",
}


def get_host() -> SandboxHost:
    """The runner's own Docker, for containers that serve every session."""
    return LocalHost()


def hosts_class() -> type[SandboxHosts]:
    """The hosts of the backend this runner's operator configured."""
    return import_string(BACKENDS[settings.RUNNER_SANDBOX_BACKEND])


def get_hosts() -> SandboxHosts:
    """Where this runner's sessions run."""
    return hosts_class()()


def sandbox_isolation() -> SandboxIsolation:
    """What separates this runner's sandboxes, for the control plane to show."""
    return hosts_class().isolation()
