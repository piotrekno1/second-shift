import ipaddress
import socket
from collections.abc import AsyncIterator, Iterable
from urllib.parse import urlsplit

import anyio
import httpcore
import httpx
from django.conf import settings
from mcp.shared.exceptions import McpError

from secondshift.connections.errors import FailureKind


class OutboundUrlError(ValueError):
    pass


def parse_address(address: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address:
    parsed = ipaddress.ip_address(address.split("%", 1)[0])
    if isinstance(parsed, ipaddress.IPv6Address) and parsed.ipv4_mapped:
        return parsed.ipv4_mapped
    return parsed


def public_address(address: str) -> bool:
    return parse_address(address).is_global


def link_local_address(address: str) -> bool:
    """Link-local hosts include cloud metadata services such as 169.254.169.254.

    These stay blocked even when local addresses are allowed, because they can
    hand out the host machine's own credentials.
    """
    return parse_address(address).is_link_local


def literal_address(host: str) -> str | None:
    """The IP address a host names directly, including the short numeric
    forms that resolvers accept, such as 2852039166 or 0xa9fea9fe."""
    host = host.strip("[]").split("%", 1)[0]
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass
    if not host or not all(char in "0123456789abcdefx." for char in host.lower()):
        return None
    try:
        return socket.inet_ntoa(socket.inet_aton(host))
    except OSError:
        return None


def resolves_to_link_local(host: str, port: int) -> bool:
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except (socket.gaierror, UnicodeError):
        return False
    return any(link_local_address(str(info[4][0])) for info in infos)


def validate_outbound_url(url: str, noun: str = "URL", resolve: bool = True) -> str:
    """Reject URLs the server must not call. Messages never echo the URL."""
    url = url.strip()
    # "Base URLs", not the "Base urls" that str.capitalize would give.
    plural = f"{noun[:1].upper()}{noun[1:]}s"
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as error:
        raise OutboundUrlError(f"Enter a valid {noun}.") from error
    allow_local = settings.OUTBOUND_ALLOW_LOCAL
    allowed_schemes = {"https", "http"} if allow_local else {"https"}
    if parts.scheme not in allowed_schemes:
        raise OutboundUrlError(
            f"{plural} must use HTTPS."
            if not allow_local
            else f"{plural} must use HTTP or HTTPS."
        )
    if not parts.hostname:
        raise OutboundUrlError(f"Enter a valid {noun}.")
    if parts.username or parts.password:
        raise OutboundUrlError(f"{plural} cannot contain a username or password.")
    literal = literal_address(parts.hostname)
    link_local = literal is not None and link_local_address(literal)
    if not link_local and allow_local and resolve:
        # Local mode skips the public-address check below, but names that
        # resolve to a metadata service are still refused.
        link_local = resolves_to_link_local(parts.hostname, port or 443)
    if link_local:
        raise OutboundUrlError(
            f"{plural} cannot point to a link-local address, such as a cloud "
            "metadata service."
        )
    if allow_local or not resolve:
        return url
    try:
        addresses = {
            info[4][0]
            for info in socket.getaddrinfo(
                parts.hostname, port or 443, proto=socket.IPPROTO_TCP
            )
        }
    except (socket.gaierror, UnicodeError) as error:
        raise OutboundUrlError(f"The {noun} host could not be resolved.") from error
    if not addresses or not all(public_address(item) for item in addresses):
        raise OutboundUrlError(f"{plural} must point to a public address.")
    return url


def host_label(url: str) -> str:
    """A redacted label safe to show: the host only, never the path or query."""
    parts = urlsplit(url)
    host = parts.hostname or "unknown host"
    return f"{host}:{parts.port}" if parts.port else host


def vetted_addresses(infos: Iterable[tuple[object, ...]]) -> list[str]:
    """The addresses from one DNS answer, if every one of them may be called."""
    addresses = list(dict.fromkeys(str(info[4][0]) for info in infos))  # type: ignore[index]
    if not addresses:
        raise httpcore.ConnectError("The host could not be resolved.")
    if any(link_local_address(address) for address in addresses):
        raise httpcore.ConnectError("The host resolves to a link-local address.")
    if not settings.OUTBOUND_ALLOW_LOCAL and not all(
        public_address(address) for address in addresses
    ):
        raise httpcore.ConnectError("The host does not resolve to a public address.")
    return addresses


class PinnedNetworkBackend(httpcore.AsyncNetworkBackend):
    """Connects only to addresses that pass the outbound check.

    The check and the connection use the same DNS answer, so a host cannot
    pass validation and then rebind to a private address. TLS still verifies
    the original hostname, which httpcore sends as SNI.
    """

    def __init__(self) -> None:
        self.inner = httpcore.AnyIOBackend()

    async def public_addresses(self, host: str, port: int) -> list[str]:
        try:
            infos = await anyio.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
        except (OSError, UnicodeError) as error:
            raise httpcore.ConnectError("The host could not be resolved.") from error
        return vetted_addresses(infos)

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        last_error: Exception | None = None
        for address in await self.public_addresses(host, port):
            try:
                return await self.inner.connect_tcp(
                    address,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as error:
                last_error = error
        assert last_error is not None
        raise last_error

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        raise httpcore.ConnectError("Unix sockets are not allowed.")

    async def sleep(self, seconds: float) -> None:
        await self.inner.sleep(seconds)


class PinnedSyncNetworkBackend(httpcore.NetworkBackend):
    """The blocking twin of PinnedNetworkBackend, for code that is not async."""

    def __init__(self) -> None:
        self.inner = httpcore.SyncBackend()

    def public_addresses(self, host: str, port: int) -> list[str]:
        try:
            infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
        except (OSError, UnicodeError) as error:
            raise httpcore.ConnectError("The host could not be resolved.") from error
        return vetted_addresses(infos)

    def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
        last_error: Exception | None = None
        for address in self.public_addresses(host, port):
            try:
                return self.inner.connect_tcp(
                    address,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as error:
                last_error = error
        assert last_error is not None
        raise last_error

    def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,
        socket_options: Iterable[httpcore.SOCKET_OPTION] | None = None,
    ) -> httpcore.NetworkStream:
        raise httpcore.ConnectError("Unix sockets are not allowed.")

    def sleep(self, seconds: float) -> None:
        self.inner.sleep(seconds)


class PinnedTransport(httpx.AsyncHTTPTransport):
    """An httpx transport that ignores proxy settings and pins vetted addresses."""

    def __init__(self, limits: httpx.Limits = httpx.Limits()) -> None:
        super().__init__(trust_env=False, limits=limits)
        # httpx has no public hook for the network backend. Swap the pool it
        # built for one that uses ours, with the same TLS and pool settings.
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=httpx.create_ssl_context(trust_env=False),
            max_connections=limits.max_connections,
            max_keepalive_connections=limits.max_keepalive_connections,
            keepalive_expiry=limits.keepalive_expiry,
            network_backend=PinnedNetworkBackend(),
        )


class PinnedSyncTransport(httpx.HTTPTransport):
    """The blocking twin of PinnedTransport."""

    def __init__(self, limits: httpx.Limits = httpx.Limits()) -> None:
        super().__init__(trust_env=False, limits=limits)
        self._pool = httpcore.ConnectionPool(
            ssl_context=httpx.create_ssl_context(trust_env=False),
            max_connections=limits.max_connections,
            max_keepalive_connections=limits.max_keepalive_connections,
            keepalive_expiry=limits.keepalive_expiry,
            network_backend=PinnedSyncNetworkBackend(),
        )


# The most a response from a configured service may send.
RESPONSE_MAX_BYTES = 2 * 1024 * 1024


class OutboundResponseError(Exception):
    """A response SecondShift will not read."""


class BoundedStream(httpx.AsyncByteStream):
    def __init__(self, inner: httpx.AsyncByteStream) -> None:
        self.inner = inner

    async def __aiter__(self) -> AsyncIterator[bytes]:
        size = 0
        async for chunk in self.inner:
            size += len(chunk)
            if size > RESPONSE_MAX_BYTES:
                raise OutboundResponseError("The response exceeded the size limit.")
            yield chunk

    async def aclose(self) -> None:
        await self.inner.aclose()


class BoundedTransport(PinnedTransport):
    """A pinned transport that refuses compressed and oversized responses."""

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await super().handle_async_request(request)
        if response.headers.get("content-encoding", "identity") != "identity":
            await response.aclose()
            raise OutboundResponseError("Compressed responses are not supported.")
        response.stream = BoundedStream(response.stream)
        return response


def outbound_client(
    headers: dict[str, str], timeout: float | None = None
) -> httpx.AsyncClient:
    """A client for a service a person configured. It connects only to vetted
    addresses, ignores proxy settings, follows no redirects and reads at most
    RESPONSE_MAX_BYTES. A job's tool call passes its own, longer timeout."""
    return httpx.AsyncClient(
        transport=BoundedTransport(),
        headers={**headers, "Accept-Encoding": "identity"},
        timeout=timeout or settings.OUTBOUND_TIMEOUT_SECONDS,
        follow_redirects=False,
        trust_env=False,
    )


def outbound_sync_client() -> httpx.Client:
    """The blocking client for a configured service, pinned the same way."""
    return httpx.Client(
        transport=PinnedSyncTransport(),
        timeout=settings.OUTBOUND_TIMEOUT_SECONDS,
        follow_redirects=False,
        trust_env=False,
    )


def timed_out(error: BaseException) -> bool:
    """Whether a call ended because the service took too long to answer."""
    if isinstance(error, TimeoutError | httpx.TimeoutException):
        return True
    if isinstance(error, McpError):
        return error.error.code == httpx.codes.REQUEST_TIMEOUT
    if isinstance(error, BaseExceptionGroup):
        return any(timed_out(inner) for inner in error.exceptions)
    return False


# HTTP statuses that mean the service turned the credential down.
REFUSED_STATUSES = frozenset({httpx.codes.UNAUTHORIZED, httpx.codes.FORBIDDEN})


def status_kind(status: int) -> FailureKind:
    """The kind of failure an HTTP error status stands for."""
    return FailureKind.REFUSED if status in REFUSED_STATUSES else FailureKind.TOOL_ERROR


def failure_kind(error: BaseException) -> FailureKind:
    """Why a call failed, read from the exception it ended with."""
    if timed_out(error):
        return FailureKind.TIMEOUT
    if isinstance(error, httpx.HTTPStatusError):
        return status_kind(error.response.status_code)
    if isinstance(error, httpx.ConnectError | httpx.RemoteProtocolError | OSError):
        return FailureKind.UNREACHABLE
    if isinstance(error, BaseExceptionGroup):
        kinds = {failure_kind(inner) for inner in error.exceptions}
        for kind in (FailureKind.REFUSED, FailureKind.UNREACHABLE):
            if kind in kinds:
                return kind
    return FailureKind.FAILED


def took_too_long(label: str) -> str:
    """Why a tool call failed when the service answered too slowly."""
    return (
        f"{label} took longer than {settings.TOOL_CALL_TIMEOUT_SECONDS} seconds "
        "to answer. Try a narrower request."
    )
