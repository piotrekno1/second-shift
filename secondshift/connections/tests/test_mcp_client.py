import asyncio
from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest

from secondshift.connections.mcp import client
from secondshift.connections.mcp.base import MCPError
from secondshift.connections.mcp.client import (
    MCP_MAX_OFFERED_TOOLS,
    apply_credentials,
    offered_tool,
    offered_tools,
)
from secondshift.connections.mcp.custom import CUSTOM_MCP
from secondshift.connections.mcp.github import GITHUB_MCP
from secondshift.connections.models import Connection
from secondshift.connections.services import revoke_connection
from secondshift.workspaces.dao import create_workspace
from secondshift.workspaces.models import Workspace
from secondshift.workspaces.tests.factories import make_user


def tool(name: str, read_only: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        name=name,
        description=f"{name} tool",
        inputSchema={"type": "object"},
        annotations=SimpleNamespace(readOnlyHint=read_only),
    )


class Session:
    """Serves tools in pages. A page with a cursor says another one follows."""

    def __init__(self, pages: list[list[SimpleNamespace]], endless: bool = False):
        self.pages = pages
        self.endless = endless

    async def list_tools(self, cursor: str | None = None) -> SimpleNamespace:
        index = int(cursor or 0)
        has_more = self.endless or index + 1 < len(self.pages)
        return SimpleNamespace(
            tools=self.pages[index % len(self.pages)],
            nextCursor=str(index + 1) if has_more else None,
        )


def offered(session: Session, provider: Any = CUSTOM_MCP) -> dict[str, Any]:
    return asyncio.run(offered_tools(session, provider))  # type: ignore[arg-type]


def test_a_fixed_provider_offers_only_its_own_tools() -> None:
    allowed = next(iter(GITHUB_MCP.tools))

    assert offered_tool(tool(allowed), GITHUB_MCP) is not None
    assert offered_tool(tool("delete_repository"), GITHUB_MCP) is None
    # A custom server's owner chooses, so every tool is offered.
    assert offered_tool(tool("delete_repository", False), CUSTOM_MCP) == {
        "description": "delete_repository tool",
        "inputSchema": {"type": "object"},
        "readOnly": False,
    }


def test_a_provider_can_require_read_only_tools() -> None:
    strict = replace(CUSTOM_MCP, require_read_only_hint=True)

    assert offered_tool(tool("read", True), strict) is not None
    assert offered_tool(tool("write", False), strict) is None


def test_tools_are_collected_across_pages() -> None:
    tools = offered(Session([[tool("a")], [tool("b")]]))

    assert set(tools) == {"a", "b"}


@pytest.mark.parametrize(
    ("session", "message"),
    [
        (Session([[]]), "exposed no supported tools"),
        (Session([[tool("a")]], endless=True), "exceeded the page limit"),
        (
            Session([[tool(f"t{i}") for i in range(MCP_MAX_OFFERED_TOOLS + 1)]]),
            "offers too many tools",
        ),
    ],
)
def test_discovery_stops_at_its_limits(session: Session, message: str) -> None:
    with pytest.raises(MCPError, match=message):
        offered(session)


def test_a_signed_in_connection_changes_only_by_signing_in() -> None:
    connection = Connection(
        auth_strategy=Connection.AuthStrategy.OAUTH,
        status=Connection.Status.CONNECTED,
    )

    with pytest.raises(MCPError, match="Sign in again to change"):
        apply_credentials(connection, CUSTOM_MCP, "new-token", None, {})
    with pytest.raises(MCPError, match="Sign in again to change"):
        apply_credentials(connection, CUSTOM_MCP, None, {"url": "x"}, {"url": "y"})
    connection.status = Connection.Status.REVOKED
    with pytest.raises(MCPError, match="Sign in again to reconnect"):
        apply_credentials(connection, CUSTOM_MCP, None, None, {})


def test_a_revoked_token_connection_needs_a_new_token() -> None:
    connection = Connection(
        auth_strategy=Connection.AuthStrategy.API_KEY,
        status=Connection.Status.REVOKED,
        access_token="old",
    )

    with pytest.raises(MCPError, match="Enter a new token"):
        apply_credentials(connection, CUSTOM_MCP, None, None, {})
    apply_credentials(connection, CUSTOM_MCP, "fresh-token", None, {})
    assert connection.access_token == "fresh-token"


def saved_connection(
    workspace: Workspace, provider: str, metadata: dict[str, Any]
) -> Connection:
    return Connection.objects.create(
        workspace=workspace,
        provider=provider,
        kind=Connection.Kind.MCP,
        binding_key=provider,
        status=Connection.Status.CONNECTED,
        metadata=metadata,
    )


@pytest.mark.django_db
def test_built_in_tools_are_listed_again_after_an_upgrade(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = make_user("tools-owner")
    workspace = create_workspace(name="Tools", slug="tools", owner=owner)
    # Saved before an upgrade added a tool, so its list is missing one.
    old = saved_connection(workspace, Connection.Provider.GITHUB, {"tools": {}})
    custom = saved_connection(workspace, CUSTOM_MCP.key, {"tools": {}})
    offered = {
        name: {"description": name, "inputSchema": {"type": "object"}}
        for name in GITHUB_MCP.tools
    }
    listed: list[int] = []

    def discover(connection: Connection) -> dict[str, Any]:
        listed.append(connection.pk)
        return offered

    monkeypatch.setattr(client, "discover_tools", discover)

    assert client.refresh_built_in_tools() == 1
    old.refresh_from_db()
    assert set(old.tool_definitions) == set(GITHUB_MCP.tools)
    # Listed once. The next pass sees the current list and skips it.
    assert client.refresh_built_in_tools() == 0
    assert listed == [old.pk]
    custom.refresh_from_db()
    assert custom.tool_definitions == {}


@pytest.mark.django_db
def test_a_failed_listing_is_tried_again_later(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = make_user("tools-owner")
    workspace = create_workspace(name="Tools", slug="tools", owner=owner)
    connection = saved_connection(
        workspace, Connection.Provider.GITHUB, {"tools": {"kept": {}}}
    )

    def unavailable(connection: Connection) -> dict[str, Any]:
        raise MCPError("GitHub is unavailable.")

    monkeypatch.setattr(client, "discover_tools", unavailable)

    assert client.refresh_built_in_tools() == 0
    assert client.refresh_built_in_tools() == 0
    # The failure is kept with the connection, and its tools stay.
    connection.refresh_from_db()
    assert connection.last_check is not None
    assert connection.last_check["ok"] is False
    assert connection.last_check["message"] == "GitHub is unavailable."
    assert connection.tool_definitions == {"kept": {}}


@pytest.mark.django_db
def test_a_check_is_kept_until_the_connection_is_disconnected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    owner = make_user("tools-owner")
    workspace = create_workspace(name="Tools", slug="tools", owner=owner)
    connection = saved_connection(workspace, CUSTOM_MCP.key, {})
    offered = {"search": {"description": "Search", "inputSchema": {"type": "object"}}}
    monkeypatch.setattr(client, "discover_tools", lambda connection: offered)

    assert client.recheck_mcp_connection(connection) == "Found 1 tool."
    connection.refresh_from_db()
    assert connection.last_check is not None
    assert (connection.last_check["ok"], connection.last_check["message"]) == (
        True,
        "Found 1 tool.",
    )

    revoke_connection(connection)
    connection.refresh_from_db()
    assert connection.last_check is None
