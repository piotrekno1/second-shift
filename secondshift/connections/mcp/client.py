"""The shared MCP client. Provider details come from the provider registry."""

import json
import logging
import re
from datetime import timedelta
from importlib.metadata import version
from typing import Any

import anyio
from asgiref.sync import async_to_sync
from django.conf import settings
from django.db import IntegrityError, transaction
from jsonschema import Draft202012Validator
from mcp import ClientSession
from mcp.client.streamable_http import (
    MCP_PROTOCOL_VERSION,
    MCP_SESSION_ID,
    streamable_http_client,
)
from mcp.shared.exceptions import McpError

from secondshift.connections.checks import note_check, record_check
from secondshift.connections.credential_store import Secret, has_secret, read_secret
from secondshift.connections.dao import binding_taken, connected_mcp_connections
from secondshift.connections.errors import FailureKind
from secondshift.connections.mcp.base import (
    SOURCE_AUTH,
    CustomMCPToolError,
    MCPError,
    MCPProvider,
    MCPRequestError,
    MCPSessionExpired,
    MCPSessionRef,
    MCPSettings,
)
from secondshift.connections.mcp.oauth import fresh_connection
from secondshift.connections.mcp.providers import MCP_PROVIDERS, mcp_provider
from secondshift.connections.mcp.schemas import validate_tool_schema
from secondshift.connections.models import Connection
from secondshift.connections.outbound import (
    RESPONSE_MAX_BYTES,
    failure_kind,
    host_label,
    outbound_client,
    timed_out,
    took_too_long,
)
from secondshift.connections.services import ConnectionConflict
from secondshift.connections.tools import UnknownTools, store_tools
from secondshift.workspaces.models import Workspace

logger = logging.getLogger(__name__)

MCP_MAX_PAGES = 10
MCP_ERROR_REASON_MAX_CHARS = 500
# Custom servers keep every tool for the owner to choose from, up to this many.
MCP_MAX_OFFERED_TOOLS = 200
# The SDK turns a server's 404 for a session into an error with this code.
SESSION_TERMINATED_CODE = 32600
AUTH_STRATEGIES = {
    "token": Connection.AuthStrategy.API_KEY,
    "oauth": Connection.AuthStrategy.OAUTH,
    SOURCE_AUTH: Connection.AuthStrategy.MANAGED,
}


def validate_mcp_connection(connection: Connection) -> MCPProvider:
    """Fail closed unless the connection matches a built-in provider exactly."""
    provider = mcp_provider(connection.provider)
    if (
        connection.kind != Connection.Kind.MCP
        or connection.endpoint_url
        != provider.endpoint(provider.clean_settings(connection.settings))
        or connection.auth_strategy
        not in {AUTH_STRATEGIES[method] for method in provider.auth_methods}
        or connection.status != Connection.Status.CONNECTED
        or (not borrows_source(connection) and not has_secret(connection, Secret.TOKEN))
        or connection.token_expired
    ):
        raise MCPError(f"This {provider.label} MCP connection is unavailable.")
    return provider


def borrows_source(connection: Connection) -> bool:
    """The connection uses each repository's source token, and stores none."""
    return connection.auth_strategy == Connection.AuthStrategy.MANAGED


def request_secret(connection: Connection, provider: MCPProvider, token: str) -> str:
    """The token for one request. A connection that borrows a source passes
    the token it minted for the call."""
    secret = (
        token if borrows_source(connection) else read_secret(connection, Secret.TOKEN)
    )
    if not secret:
        raise MCPError(f"This {provider.label} MCP connection is unavailable.")
    return secret


def request_headers(
    provider: MCPProvider, secret: str, session: MCPSessionRef | None
) -> dict[str, str]:
    headers = {**provider.headers, "Authorization": f"{provider.auth_scheme} {secret}"}
    if session is not None and session.id:
        headers[MCP_SESSION_ID] = session.id
        headers[MCP_PROTOCOL_VERSION] = session.protocol_version
    return headers


def request_failed(
    provider: MCPProvider, kind: FailureKind = FailureKind.FAILED
) -> MCPRequestError:
    return MCPRequestError(
        f"{provider.label} MCP request failed. Check the token, permissions, "
        "and service availability.",
        kind,
    )


def call_error(error: Exception, provider: MCPProvider, resumed: bool) -> MCPError:
    """What a failed call tells the agent, without the server's own text."""
    if resumed and session_terminated(error):
        return MCPSessionExpired(f"The {provider.label} MCP session expired.")
    if timed_out(error):
        return MCPRequestError(took_too_long(provider.label), FailureKind.TIMEOUT)
    return request_failed(provider, failure_kind(error))


def session_terminated(error: BaseException) -> bool:
    """Whether the server answered that it no longer knows the session."""
    if isinstance(error, McpError):
        return error.error.code == SESSION_TERMINATED_CODE
    if isinstance(error, BaseExceptionGroup):
        return any(session_terminated(inner) for inner in error.exceptions)
    return False


async def mcp_request(
    connection: Connection,
    tool: str | None = None,
    arguments: dict[str, Any] | None = None,
    token: str = "",
    session: MCPSessionRef | None = None,
) -> dict[str, Any]:
    """Redact the token and keep HTTP exception text inside this boundary.

    With a session that has an id, the call joins it. It skips initialize and
    leaves the session open for the next call. Without one, the call opens its
    own session and ends it.
    """
    provider = validate_mcp_connection(connection)
    secret = request_secret(connection, provider, token)
    resumed = session is not None and bool(session.id)
    try:
        with anyio.fail_after(settings.TOOL_CALL_TIMEOUT_SECONDS):
            async with (
                outbound_client(
                    request_headers(provider, secret, session),
                    settings.TOOL_CALL_TIMEOUT_SECONDS,
                ) as client,
                streamable_http_client(
                    connection.endpoint_url,
                    http_client=client,
                    terminate_on_close=not resumed,
                ) as (reader, writer, session_id),
                ClientSession(
                    reader,
                    writer,
                    read_timeout_seconds=timedelta(
                        seconds=settings.TOOL_CALL_TIMEOUT_SECONDS
                    ),
                ) as client_session,
            ):
                del session_id
                if not resumed:
                    await client_session.initialize()
                if tool is not None:
                    payload = await call_tool(client_session, tool, arguments)
                else:
                    payload = await offered_tools(client_session, provider)
    except Exception as error:
        # SDK exception groups can embed request headers or remote response
        # text, so only a message built here leaves.
        raise call_error(error, provider, resumed) from None
    if tool is not None and payload.get("isError"):
        # Raised outside the session so the catch-all above keeps its message.
        text = error_text(payload)
        reason = text.replace(secret, "[redacted]").strip()[:MCP_ERROR_REASON_MAX_CHARS]
        if message := provider.tool_error(tool, text):
            raise MCPRequestError(message, FailureKind.TOOL_ERROR, reason)
        message = f"{provider.label} could not complete this tool call."
        if provider.key == Connection.Provider.MCP and reason:
            raise CustomMCPToolError(message, reason)
        raise MCPRequestError(message, FailureKind.TOOL_ERROR, reason)
    encoded = json.dumps(payload)
    if len(encoded.encode()) > RESPONSE_MAX_BYTES:
        raise MCPError("The MCP result exceeded the size limit.")
    return json.loads(encoded.replace(secret, "[redacted]"))


async def open_mcp_session(connection: Connection, token: str = "") -> MCPSessionRef:
    """Start a session for later calls to join. The server may keep none."""
    provider = validate_mcp_connection(connection)
    secret = request_secret(connection, provider, token)
    try:
        with anyio.fail_after(settings.OUTBOUND_TIMEOUT_SECONDS):
            async with (
                outbound_client(request_headers(provider, secret, None)) as client,
                streamable_http_client(
                    connection.endpoint_url,
                    http_client=client,
                    terminate_on_close=False,
                ) as (reader, writer, session_id),
                ClientSession(
                    reader,
                    writer,
                    read_timeout_seconds=timedelta(
                        seconds=settings.OUTBOUND_TIMEOUT_SECONDS
                    ),
                ) as client_session,
            ):
                result = await client_session.initialize()
                return MCPSessionRef(session_id() or "", str(result.protocolVersion))
    except Exception:
        raise request_failed(provider) from None


async def close_mcp_session(
    connection: Connection, session: MCPSessionRef, token: str = ""
) -> None:
    """End a kept session. Best effort: a server that is gone ends it itself."""
    if not session.id:
        return
    try:
        provider = validate_mcp_connection(connection)
        secret = request_secret(connection, provider, token)
        with anyio.fail_after(settings.OUTBOUND_TIMEOUT_SECONDS):
            async with outbound_client(
                request_headers(provider, secret, session)
            ) as client:
                await client.delete(connection.endpoint_url)
    except Exception:
        logger.warning("Could not end an MCP session on connection %s.", connection.pk)


async def call_tool(
    session: ClientSession,
    tool: str,
    arguments: dict[str, Any] | None,
) -> dict[str, Any]:
    result = await session.call_tool(tool, arguments)
    return result.model_dump(mode="json", by_alias=True)


def error_text(payload: dict[str, Any]) -> str:
    """Collect text blocks from a remote error before applying provider policy."""
    return " ".join(
        str(item.get("text", ""))
        for item in payload.get("content", [])
        if isinstance(item, dict) and item.get("type") == "text"
    )


def offered_tool(item: Any, provider: MCPProvider) -> dict[str, Any] | None:
    """A listed tool the provider lets jobs use, or None to skip it."""
    read_only = bool(item.annotations and item.annotations.readOnlyHint)
    allowed = provider.owner_selects_tools or item.name in provider.tools
    if not allowed or (provider.require_read_only_hint and not read_only):
        return None
    return {
        "description": item.description or item.name,
        "inputSchema": provider.narrow_schema(item.name, item.inputSchema),
        "readOnly": read_only,
    }


async def offered_tools(
    session: ClientSession, provider: MCPProvider
) -> dict[str, Any]:
    """Every usable tool, page by page, within the page and tool limits."""
    tools: dict[str, Any] = {}
    cursor = None
    for _ in range(MCP_MAX_PAGES):
        page = await session.list_tools(cursor=cursor)
        for item in page.tools:
            if (tool := offered_tool(item, provider)) is not None:
                tools[item.name] = tool
        if len(tools) > MCP_MAX_OFFERED_TOOLS:
            raise MCPError("The MCP server offers too many tools.")
        cursor = page.nextCursor
        if not cursor:
            break
    else:
        raise MCPError("MCP tool discovery exceeded the page limit.")
    if not tools:
        raise MCPError(f"{provider.label} exposed no supported tools.")
    return tools


def discovery_secret(connection: Connection, provider: MCPProvider) -> str:
    if not borrows_source(connection):
        return ""
    if provider.discovery_token is None:
        raise MCPError(f"{provider.label} needs its own token.")
    return provider.discovery_token(connection.workspace)


def discover_tools(connection: Connection) -> dict[str, Any]:
    fresh_connection(connection)
    provider = mcp_provider(connection.provider)
    tools = async_to_sync(mcp_request)(
        connection, token=discovery_secret(connection, provider)
    )
    for tool in tools.values():
        schema = tool["inputSchema"]
        validate_tool_schema(schema)
        try:
            Draft202012Validator.check_schema(schema)
        except Exception:
            raise MCPError("The MCP server returned an invalid tool schema.") from None
        if schema.get("type") != "object":
            raise MCPError("MCP tool arguments must be an object.")
    return tools


def connection_target(provider: MCPProvider, cleaned: MCPSettings) -> str:
    """A label safe to show: provider and scope, or just the host for custom servers."""
    if provider.owner_selects_tools:
        return host_label(provider.endpoint(cleaned))
    return " · ".join(
        part for part in (f"{provider.label} MCP", "/".join(cleaned.values())) if part
    )


def found_tools(tools: dict[str, Any]) -> str:
    """What a check that worked says."""
    return f"Found {len(tools)} {'tool' if len(tools) == 1 else 'tools'}."


def select_tools(
    connection: Connection,
    provider: MCPProvider,
    tools: dict[str, Any],
    selected: list[str] | None = None,
) -> None:
    """Built-in providers use every allowed tool. Custom servers let the owner choose."""
    try:
        store_tools(
            connection, tools, selected, owner_selects=provider.owner_selects_tools
        )
    except UnknownTools as error:
        raise MCPError("Choose tools from the server's list.") from error
    if not provider.owner_selects_tools:
        connection.metadata[TOOL_LIST_KEY] = tool_list(provider)


# Which built-in tool list a connection's stored tools came from.
TOOL_LIST_KEY = "tool_list"


def tool_list(provider: MCPProvider) -> str:
    """Changes when an upgrade can change what a built-in provider offers.

    The version covers new schema narrowing. The names cover tools added
    between releases.
    """
    return f"{version('secondshift')}:{','.join(sorted(provider.tools))}"


def refresh_built_in_tools() -> int:
    """List tools again for built-in connections saved by an older SecondShift.

    Without it, a tool added in an upgrade has no stored definition. Jobs that
    request it can't be reviewed or run until the owner tests the connection.
    """
    built_in = {
        key: provider
        for key, provider in MCP_PROVIDERS.items()
        if not provider.owner_selects_tools
    }
    refreshed = 0
    for connection in connected_mcp_connections(built_in):
        provider = built_in[connection.provider]
        if connection.metadata.get(TOOL_LIST_KEY) == tool_list(provider):
            continue
        try:
            recheck_mcp_connection(connection)
        except MCPError:
            logger.warning(
                "could not list tools again for connection %s", connection.pk
            )
            continue
        refreshed += 1
    if refreshed:
        logger.info("listed tools again for %s MCP connection(s)", refreshed)
    return refreshed


def create_mcp_connection(
    workspace: Workspace,
    provider_key: str,
    binding_key: str,
    display_name: str,
    token: str,
    settings: dict[str, str] | None = None,
    auth: str = "token",
) -> Connection:
    """Save a connection with a pasted token, or one that borrows sources."""
    provider = mcp_provider(provider_key)
    if auth not in provider.auth_methods or auth not in {"token", SOURCE_AUTH}:
        raise MCPError(f"{provider.label} does not accept this kind of connection.")
    if auth == "token" and not re.fullmatch(provider.token_pattern, token):
        raise MCPError(provider.token_hint)
    if auth == SOURCE_AUTH and token:
        raise MCPError("This connection uses your GitHub connections, not a token.")
    cleaned = provider.clean_settings(settings or {})
    if binding_taken(workspace.pk, binding_key):
        raise ConnectionConflict("This binding already has a connection.")
    connection = Connection(
        workspace=workspace,
        provider=provider.key,
        kind=Connection.Kind.MCP,
        binding_key=binding_key,
        display_name=display_name.strip() or provider.label,
        endpoint_url=provider.endpoint(cleaned),
        auth_strategy=AUTH_STRATEGIES[auth],
        access_token=token if auth == "token" else "",
        metadata={"target": connection_target(provider, cleaned), "settings": cleaned},
    )
    offered = discover_tools(connection)
    select_tools(connection, provider, offered)
    note_check(connection, True, found_tools(offered))
    connection.full_clean()
    try:
        with transaction.atomic():
            connection.save()
    except IntegrityError:
        raise ConnectionConflict("This binding already has a connection.") from None
    return connection


def apply_credentials(
    connection: Connection,
    provider: MCPProvider,
    token: str | None,
    settings: dict[str, str] | None,
    current: dict[str, str],
) -> None:
    """Take a new token, or refuse when the edit needs one or a new sign-in."""
    if connection.auth_strategy == Connection.AuthStrategy.OAUTH:
        if token or (settings is not None and settings != current):
            raise MCPError("Sign in again to change the server or credentials.")
        if connection.status != Connection.Status.CONNECTED:
            raise MCPError("Sign in again to reconnect.")
    elif borrows_source(connection):
        if token:
            raise MCPError("This connection uses your GitHub connections, not a token.")
    elif token:
        if not re.fullmatch(provider.token_pattern, token):
            raise MCPError(provider.token_hint)
        connection.access_token = token
    elif connection.status == Connection.Status.REVOKED or not has_secret(
        connection, Secret.TOKEN
    ):
        raise MCPError("Enter a new token to reconnect.")


def update_mcp_connection(
    connection: Connection,
    display_name: str | None,
    token: str | None,
    settings: dict[str, str] | None,
    tools: list[str] | None = None,
) -> Connection:
    """Replace the token, scope, or tool choice, then rediscover before saving.

    A blank token keeps the current one, unless the connection was revoked.
    Signed-in connections change their token or server only by signing in again.
    """
    if connection.kind != Connection.Kind.MCP:
        raise ConnectionConflict("Only MCP connections can be edited here.")
    provider = mcp_provider(connection.provider)
    if tools is not None and not provider.owner_selects_tools:
        raise MCPError(f"{provider.label} tools are fixed by SecondShift.")
    current = connection.settings
    apply_credentials(connection, provider, token, settings, current)
    cleaned = provider.clean_settings(current if settings is None else settings)
    if display_name is not None:
        connection.display_name = display_name.strip() or provider.label
    connection.endpoint_url = provider.endpoint(cleaned)
    connection.status = Connection.Status.CONNECTED
    connection.metadata = {
        **connection.metadata,
        "target": connection_target(provider, cleaned),
        "settings": cleaned,
    }
    # Raises before saving, so a bad token or scope leaves the stored one alone.
    offered = discover_tools(connection)
    if tools is None and provider.owner_selects_tools:
        tools = [name for name in connection.available_tools if name in offered]
    select_tools(connection, provider, offered, tools)
    note_check(connection, True, found_tools(offered))
    connection.full_clean()
    connection.save()
    return connection


def recheck_mcp_connection(connection: Connection) -> str:
    """List the server's tools again and keep the chosen ones it still offers.

    The result is kept either way, so a failed check still shows after a reload.
    """
    provider = mcp_provider(connection.provider)
    try:
        tools = discover_tools(connection)
    except MCPError as error:
        record_check(connection, False, str(error))
        raise
    kept = [name for name in connection.available_tools if name in tools]
    select_tools(
        connection, provider, tools, kept if provider.owner_selects_tools else None
    )
    message = found_tools(tools)
    note_check(connection, True, message)
    connection.save(update_fields=["available_tools", "metadata", "updated_at"])
    return message
