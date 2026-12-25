"""Why a call to a configured service failed."""

from enum import StrEnum

import httpx
from mcp.shared.exceptions import McpError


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
