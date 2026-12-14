"""Errors shared by every kind of external tool (MCP servers, HTTP APIs)."""

from enum import StrEnum


class FailureKind(StrEnum):
    """Why a remote call failed, in the terms that point to a fix."""

    # The service answered, with an error. Usually the agent's input.
    TOOL_ERROR = "tool_error"
    # No answer within the tool call time limit.
    TIMEOUT = "timeout"
    # The service turned the credential down (HTTP 401 or 403).
    REFUSED = "refused"
    # The service could not be reached: DNS, connection or TLS.
    UNREACHABLE = "unreachable"
    FAILED = "failed"


class ExternalToolError(ValueError):
    """A policy or configuration failure. The message is safe to show."""


class ExternalRequestError(ExternalToolError):
    """A remote failure the agent may report as unavailable evidence.

    remote_reason is the service's own error text, with the credential
    replaced. It is untrusted and is shown only redacted and cut short.
    """

    def __init__(
        self,
        message: str,
        kind: FailureKind = FailureKind.FAILED,
        remote_reason: str = "",
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.remote_reason = remote_reason


class ToolArgumentError(ExternalToolError):
    """The model sent arguments the tool refuses. It may fix them and try again."""
