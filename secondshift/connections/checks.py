"""The latest check or delivery result, shown on the Connections page."""

from django.utils import timezone

from secondshift.connections.models import LAST_CHECK_KEY, Connection


def note_check(
    connection: Connection, ok: bool, message: str, **details: object
) -> None:
    """Put the result on the connection. The caller saves it.

    details add to it, such as a source's per-feature access. Never secrets.
    """
    connection.metadata = {
        **connection.metadata,
        LAST_CHECK_KEY: {
            "ok": ok,
            "message": message,
            "checked_at": timezone.now().isoformat(),
            **details,
        },
    }


def forget_check(connection: Connection) -> None:
    """Drop a result that described an earlier credential or address. The caller
    saves it."""
    connection.metadata = {
        key: value
        for key, value in connection.metadata.items()
        if key != LAST_CHECK_KEY
    }


def record_check(
    connection: Connection, ok: bool, message: str, **details: object
) -> None:
    """Keep the latest result."""
    note_check(connection, ok, message, **details)
    connection.save(update_fields=["metadata", "updated_at"])
