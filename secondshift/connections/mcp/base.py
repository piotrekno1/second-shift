import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from secondshift.connections.access import AccessReason
from secondshift.connections.errors import (
    ExternalRequestError,
    ExternalToolError,
    ToolArgumentError,
)
from secondshift.connections.repository_ref import RepositoryRef
from secondshift.outbound.failures import FailureKind
from secondshift.workspaces.models import Workspace

MCPSettings = dict[str, str]
# The connection borrows each repository's own GitHub source instead of a token.
SOURCE_AUTH = "source"


class MCPError(ExternalToolError):
    pass


class MCPRequestError(MCPError, ExternalRequestError):
    """A remote failure the agent may report as unavailable evidence."""


class CustomMCPToolError(MCPRequestError):
    """A custom tool failure with a redacted reason for the model."""

    def __init__(self, message: str, reason: str) -> None:
        super().__init__(message, FailureKind.TOOL_ERROR, reason)
        self.reason = reason


class MCPSessionExpired(MCPRequestError):
    """The server no longer knows the session. A new one can be started."""


class MCPArgumentError(MCPError, ToolArgumentError):
    """Arguments outside the approved scope. The model may fix them."""


@dataclass(frozen=True)
class MCPSessionRef:
    """An MCP session a run keeps across tool calls.

    An empty id means the server keeps no sessions, so each call stands alone.
    The id lets anyone with the connection's token use the session. Never log
    or return it.
    """

    id: str
    protocol_version: str


@dataclass(frozen=True)
class MCPSetting:
    """A value the owner enters when connecting, such as a Sentry organization."""

    key: str
    label: str
    # Matched in full. Keep it to simple character classes so browsers agree.
    pattern: str
    required: bool = True
    help: str = ""
    placeholder: str = ""
    max_length: int = 64
    # Extra check after the pattern, such as an outbound URL check.
    validate: Callable[[str], str] | None = None


@dataclass(frozen=True)
class MCPProvider:
    """Everything SecondShift trusts about one built-in MCP server.

    The endpoint, tools and scoping rules are server-owned. Repository config
    and model output can never change them.
    """

    key: str
    label: str
    endpoint_url: str
    # Only these tools are discovered, approved, and called.
    tools: tuple[str, ...]
    # What a job may touch, such as "owner/repo". None means it cannot run.
    scope: Callable[[MCPSettings, RepositoryRef], str | None]
    # Forces model arguments into the approved scope, or raises MCPError.
    scope_arguments: Callable[[str, str, dict[str, Any]], dict[str, Any]]
    # Completes "These tools can read ...".
    describe_scope: Callable[[str], str]
    access_verb: str = "read"
    scope_label: str = "scope"
    missing_scope_reason: AccessReason = AccessReason.MCP_SCOPE_UNKNOWN
    missing_scope_message: str = "The repository has no scope for this provider."
    settings: tuple[MCPSetting, ...] = ()
    # Appended to endpoint_url, built only from validated settings.
    endpoint_path: Callable[[MCPSettings], str] = lambda settings: ""
    auth_scheme: str = "Bearer"
    # Fixed request headers, sent alongside the token.
    headers: dict[str, str] = field(default_factory=dict)
    # Rewrites a discovered tool's input schema so the model sees only the
    # arguments scope_arguments accepts. Applied before the schema is stored.
    narrow_schema: Callable[[str, dict[str, Any]], dict[str, Any]] = (
        lambda tool, schema: schema
    )
    # A safe message for a failed tool call, chosen by matching the remote
    # error text, or None to use the client's fallback.
    tool_error: Callable[[str, str], str | None] = lambda tool, text: None
    # Drop tools the server does not mark read-only.
    require_read_only_hint: bool = False
    # Custom servers: keep every tool and let the owner choose. Read-only
    # tools start selected.
    owner_selects_tools: bool = False
    # Keep one MCP session for a whole run, so a server that holds state per
    # session, such as a browser, sees every call of the run in one session.
    keeps_session: bool = False
    # "token" for a pasted bearer token, "oauth" for a browser sign-in,
    # SOURCE_AUTH for the token of the repository's source connection.
    auth_methods: tuple[str, ...] = ("token",)
    # SOURCE_AUTH only. A token for one repository, minted when a tool is called.
    source_token: Callable[[RepositoryRef], str] | None = None
    # SOURCE_AUTH only. A token for listing tools when the connection is saved.
    discovery_token: Callable[[Workspace], str] | None = None
    # SOURCE_AUTH only. Whether a repository has a source this can borrow.
    source_reachable: Callable[[RepositoryRef], bool] = lambda repository: False
    missing_source_message: str = "This repository has no source connection."
    token_pattern: str = r"\S+"
    token_hint: str = "Enter a token without whitespace."
    # Shown when an owner sets up a connection.
    description: str = ""
    default_binding: str = ""
    token_label: str = "Access token"
    setup_url: str = ""
    setup_help: str = ""

    def endpoint(self, settings: MCPSettings) -> str:
        return self.endpoint_url + self.endpoint_path(settings)

    def clean_settings(self, values: dict[str, str]) -> MCPSettings:
        """Keep only declared settings, each matching its pattern."""
        known = {setting.key for setting in self.settings}
        if set(values) - known:
            raise MCPError(f"{self.label} does not accept these settings.")
        cleaned: MCPSettings = {}
        for setting in self.settings:
            value = values.get(setting.key, "").strip()
            if not value:
                if setting.required:
                    raise MCPError(f"Enter the {setting.label.lower()}.")
                continue
            if len(value) > setting.max_length or not re.fullmatch(
                setting.pattern, value
            ):
                raise MCPError(f"The {setting.label.lower()} is not valid.")
            if setting.validate:
                value = setting.validate(value)
            cleaned[setting.key] = value
        return cleaned
