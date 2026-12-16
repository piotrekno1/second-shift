"""Agent subscriptions for `secondshift up`.

Agent containers call the model gateway on the host through Docker's host
alias. When the Docker daemon runs in a VM, as Docker Desktop, Colima, OrbStack
and Podman machines do, the VM forwards that alias to the host's loopback, so
the gateway stays private. Native Linux Docker reaches the host on the default
bridge's gateway address instead, which other machines cannot route to.
"""

import ipaddress
import socket
import sys

from secondshift.docker import commands
from secondshift.docker.commands import DockerError


class AgentSetupError(Exception):
    pass


def with_container_binds(binds: list[str]) -> list[str]:
    """Add the bridge address on native Linux Docker, so the egress proxy can
    reach the gateway. A daemon in a VM reaches loopback, so binds stay as they
    are.
    """
    host = container_gateway_host()
    if not host or not binds:
        return binds
    port = binds[0].rpartition(":")[2]
    return [*binds, f"{host}:{port}"]


def container_gateway_host() -> str | None:
    """Where the gateway must also listen for containers, if not loopback."""
    if sys.platform != "linux":
        return None
    try:
        gateways = commands.output(
            "network",
            "inspect",
            "bridge",
            "--format",
            "{{range .IPAM.Config}}{{.Gateway}} {{end}}",
            timeout=commands.INFO_TIMEOUT_SECONDS,
        )
    except DockerError as error:
        raise AgentSetupError("Couldn't find Docker's bridge address.") from error
    for value in gateways.split():
        try:
            address = ipaddress.ip_address(value)
        except ValueError:
            continue
        if address.version == 4 and address.is_private and not address.is_unspecified:
            # A bridge this host doesn't own sits in the daemon's VM, which
            # forwards the host alias to loopback.
            return str(address) if is_local_address(str(address)) else None
    raise AgentSetupError("Couldn't find Docker's bridge address.")


def is_local_address(address: str) -> bool:
    """Whether one of this host's interfaces has the address, so a server can
    listen on it."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        try:
            probe.bind((address, 0))
        except OSError:
            return False
    return True
