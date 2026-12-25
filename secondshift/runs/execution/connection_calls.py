"""Keep how a connection last worked for a run, and how it last failed."""

from django.utils import timezone

from secondshift.connections.errors import ExternalRequestError
from secondshift.outbound.failures import FailureKind
from secondshift.runs.dao import save_connection_call


def record_success(run_id: int, connection_id: int) -> None:
    save_connection_call(run_id, connection_id, True, "", timezone.now())


def record_failure(run_id: int, connection_id: int, message: str) -> None:
    save_connection_call(run_id, connection_id, False, message, timezone.now())


def record_request_error(
    run_id: int, connection_id: int, error: ExternalRequestError
) -> None:
    """Keep the failure when it is about the connection.

    A tool error is not: the service took the credential and answered, and
    usually objects to what the agent sent.
    """
    if error.kind != FailureKind.TOOL_ERROR:
        record_failure(run_id, connection_id, str(error))
