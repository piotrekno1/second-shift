"""How agent containers reach the internet: only through the egress proxy.

Agents join an internal Docker network with no route out. The proxy is the
one container on that network that can also reach the internet. A server runs
it as its own service. On one machine the runner starts it itself and points
the gateway's host name at it. A session's own VM runs one beside its agent.
"""

import fcntl
import hashlib
import ipaddress
import json
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings

from secondshift.agent.image import egress as proxy
from secondshift.agent.image.egress import NOT_LISTENING, PROXY_PORT, START_SECONDS
from secondshift.docker.commands import DockerError
from secondshift.runner.backends import SandboxHost, get_host
from secondshift.runner.containers import sandbox_flags
from secondshift.runner_protocol.agents import HOST_ALIAS
from secondshift.runner_protocol.sessions import RunnerProtocolError

# One proxy per local instance, named for its gateway port, so two instances
# on one machine never replace each other's proxy.
LOCAL_PROXY_PREFIX = "secondshift-agent-proxy"
# Docker's default network. The local proxy reaches the internet and the
# Docker host through it.
EGRESS_NETWORK = "bridge"
CONFIG_LABEL = "secondshift.agent-proxy"
# A session's own host, such as a VM, runs one agent proxy.
SESSION_PROXY = LOCAL_PROXY_PREFIX
# The proxies the runner starts itself run in Docker's Python image, with the
# proxy's one file mounted. It is on Docker Hub, so a VM can pull it too. The
# default python sandbox's digest.
PROXY_IMAGE = (
    "python:3.13-slim@sha256:"
    "57b29a7c050c4e679e4bea572e14b3965cf4b5839de2da49d55e49ffc4024f39"
)
PROXY_MOUNT = "/proxy"
PROXY_FILE = Path(proxy.__file__)
# The wait inside the container, and time for Docker around it.
PROXY_WAIT_SECONDS = START_SECONDS + 10


@dataclass(frozen=True)
class AgentEgress:
    """Where an agent container sends its traffic."""

    proxy_address: str
    # Host names the agent resolves to the proxy, such as the local gateway.
    proxied_hosts: tuple[str, ...] = ()
    # Where the agent sends its tool calls. Empty means the configured one.
    broker_url: str = ""

    @property
    def broker(self) -> str:
        return self.broker_url or settings.AGENT_BROKER_URL

    def flags(self) -> list[str]:
        proxy = f"http://{self.proxy_address}:{PROXY_PORT}"
        broker_host = urlsplit(self.broker).hostname or ""
        return [
            *(f"--add-host={host}:{self.proxy_address}" for host in self.proxied_hosts),
            f"--env=HTTPS_PROXY={proxy}",
            f"--env=https_proxy={proxy}",
            # The broker is on the agent network itself, or forwarded by the proxy.
            f"--env=NO_PROXY={broker_host}",
            f"--env=no_proxy={broker_host}",
            # Claude Code's telemetry, error reports and update checks.
            "--env=CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1",
        ]


def proxy_program(
    host: SandboxHost, folder: Path, program: Path = PROXY_FILE
) -> list[str]:
    """Put the program, the proxy unless named, in the folder and on the host.
    Returns the docker arguments that run it, from the image on.
    """
    folder.mkdir(mode=0o755, parents=True, exist_ok=True)
    # The sandbox user reads it, whoever the runner runs as.
    folder.chmod(0o755)
    # Renamed into place. Runs start together, and a container of another run
    # may be reading the file.
    with tempfile.NamedTemporaryFile(dir=folder, delete=False) as staged:
        staged.write(program.read_bytes())
    Path(staged.name).chmod(0o644)
    Path(staged.name).replace(folder / program.name)
    host.put(folder)
    return [
        f"--mount=type=bind,src={host.path(folder)},dst={PROXY_MOUNT},readonly",
        "--entrypoint=python3",
        PROXY_IMAGE,
        f"{PROXY_MOUNT}/{program.name}",
    ]


def proxy_folder() -> Path:
    """Where the proxies on the runner's own Docker read their file from."""
    return settings.RUNNER_WORK_ROOT.resolve() / "proxy"


def require_internal_network(host: SandboxHost, network: str, create: bool) -> None:
    """Fail closed unless the network has no route out."""
    try:
        found = host.run("network", "inspect", "--format", "{{.Internal}}", network)
        if found.returncode and create:
            host.output("network", "create", "--internal", network)
            return
    except DockerError as error:
        raise RunnerProtocolError(
            f"The runner could not check the network {network}."
        ) from error
    if found.returncode:
        raise RunnerProtocolError(f"The network {network} does not exist.")
    if found.stdout.strip() != "true":
        raise RunnerProtocolError(
            f"The network {network} must be internal, so containers on it reach "
            "the internet only through the egress proxy."
        )


def is_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True


def prepare_egress() -> AgentEgress:
    """Check the network and find the proxy. Starts it on one machine."""
    if settings.AGENT_PROXY_ADDRESS:
        require_internal_network(get_host(), settings.AGENT_NETWORK, create=False)
        try:
            address = ipaddress.ip_address(settings.AGENT_PROXY_ADDRESS)
        except ValueError:
            raise RunnerProtocolError("The agent proxy address is invalid.") from None
        return AgentEgress(str(address))
    if not settings.AGENT_MANAGED_PROXY:
        raise RunnerProtocolError("The agent egress proxy is not configured.")
    broker = urlsplit(settings.AGENT_BROKER_URL)
    if not broker.hostname or broker.port is None:
        raise RunnerProtocolError("The agent broker URL needs a host name and port.")
    if is_address(broker.hostname):
        # The proxy stands in for the gateway's name. An address can't be.
        raise RunnerProtocolError("The local agent broker URL must use a host name.")
    command = local_proxy_command(broker.hostname, broker.port)
    with proxy_lock():
        require_internal_network(get_host(), settings.AGENT_NETWORK, create=True)
        address = ensure_local_proxy(
            get_host(), local_proxy_name(broker.port), command, settings.AGENT_NETWORK
        )
    return AgentEgress(address, (broker.hostname,))


def session_egress(host: SandboxHost, folder: Path) -> AgentEgress:
    """Start the agent proxy on a session's own host, such as a VM, and find it.

    The agent's tool calls go to the inbox beside it, so the proxy forwards
    nothing.
    """
    network = settings.AGENT_NETWORK
    require_internal_network(host, network, create=True)
    command = [
        *sandbox_flags(host),
        *host.proxy_flags(),
        f"--network={network}",
        *proxy_program(host, folder),
    ]
    return AgentEgress(ensure_local_proxy(host, SESSION_PROXY, command, network))


def local_proxy_command(gateway_host: str, gateway_port: int) -> list[str]:
    """The local proxy's docker create arguments. All of them are server-owned."""
    host = get_host()
    return [
        *sandbox_flags(host),
        # The gateway listens on the Docker host. Native Linux Docker needs it added.
        f"--add-host={HOST_ALIAS}:host-gateway",
        f"--network={settings.AGENT_NETWORK}",
        *proxy_program(host, proxy_folder()),
        f"--forward={gateway_port}:{gateway_host}:{gateway_port}",
    ]


@contextmanager
def proxy_lock() -> Iterator[None]:
    """Only one run starts or replaces a local proxy at a time."""
    settings.RUNNER_WORK_ROOT.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (settings.RUNNER_WORK_ROOT / "agent-proxy.lock").open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(stream, fcntl.LOCK_UN)


def config_hash(command: list[str]) -> str:
    """Labels the proxy, so a new image, gateway port or program replaces it.

    A running proxy keeps the code it started with, whatever its file holds now.
    """
    program = hashlib.sha256(PROXY_FILE.read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps([program, *command]).encode()).hexdigest()


def local_proxy_name(gateway_port: int) -> str:
    return f"{LOCAL_PROXY_PREFIX}-{gateway_port}"


def stop_local_proxy() -> None:
    """Remove this instance's proxy when its runner stops. Servers have none."""
    port = urlsplit(settings.AGENT_BROKER_URL).port
    if not settings.AGENT_MANAGED_PROXY or port is None:
        return
    # If Docker is gone too, the next start replaces any proxy left behind.
    with suppress(DockerError):
        get_host().run("rm", "--force", local_proxy_name(port))


def ensure_local_proxy(
    host: SandboxHost, name: str, command: list[str], network: str
) -> str:
    """Start the proxy on the host unless one with this exact configuration
    runs already.

    Returns its address on the internal network.
    """
    config = config_hash(command)
    try:
        state = host.run(
            "container",
            "inspect",
            "--format",
            f'{{{{.State.Running}}}} {{{{index .Config.Labels "{CONFIG_LABEL}"}}}}',
            name,
        )
        created = state.returncode != 0 or state.stdout.split() != ["true", config]
        if created:
            host.run("rm", "--force", name)
            host.output(
                "create",
                "--name",
                name,
                f"--label={CONFIG_LABEL}={config}",
                *command,
            )
            host.output("network", "connect", EGRESS_NETWORK, name)
            host.output("start", name)
        # A running one too: the runner may have died before it checked.
        wait_until_listening(host, name, created)
        return container_address(host, name, network)
    except DockerError as error:
        raise RunnerProtocolError(
            f"The runner could not start the egress proxy {name}: {error.reason}"
        ) from error
    except RunnerProtocolError as error:
        raise RunnerProtocolError(
            f"The runner could not start the egress proxy {name}."
        ) from error


def wait_until_listening(host: SandboxHost, name: str, created: bool) -> None:
    """Return once the proxy accepts connections, or fail.

    `docker start` returns before the program inside listens. An agent that
    connects in between is refused, and starts without its tools.

    A proxy that does not listen is removed, so the next run starts another.
    When Docker could not run the check, only a new one is: a proxy that was
    already running may be serving other runs.
    """
    program = f"{PROXY_MOUNT}/{PROXY_FILE.name}"
    failure = DockerError("The proxy did not start listening.")
    try:
        code = host.run(
            "exec", name, "python3", program, "--wait", timeout=PROXY_WAIT_SECONDS
        ).returncode
        if code not in (0, NOT_LISTENING):
            failure = DockerError("docker exec failed.")
    except DockerError as error:
        code, failure = None, error
    if code == 0:
        return
    if created or code == NOT_LISTENING:
        with suppress(DockerError):
            host.run("rm", "--force", name)
    raise failure


def container_address(host: SandboxHost, name: str, network: str) -> str:
    """A running container's address on one of its networks."""
    try:
        networks = json.loads(
            host.output(
                "container",
                "inspect",
                "--format",
                "{{json .NetworkSettings.Networks}}",
                name,
            )
        )
        return str(ipaddress.ip_address(networks[network]["IPAddress"]))
    except (DockerError, KeyError, TypeError, ValueError) as error:
        raise RunnerProtocolError(f"The runner could not find {name}.") from error
