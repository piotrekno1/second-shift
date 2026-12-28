"""Pause a login while its plan has no usage left. runs.usage_waits holds its runs."""

import uuid
from datetime import UTC, datetime, timedelta

from django.db import transaction
from django.utils import timezone

from secondshift.connections.dao import find_login, lock_login
from secondshift.connections.models import AgentConnection

# How long to wait when the provider gives no reset time. It doubles each time
# usage is still out afterwards.
FIRST_WAIT = timedelta(hours=1)
LONGEST_WAIT = timedelta(hours=6)
# The longest plan window is a month. A later time is a misread one.
LONGEST_RESET = timedelta(days=35)
PAUSE_FIELDS = ["usage_ran_out_at", "usage_paused_until", "usage_reset_known"]


def is_paused(connection: AgentConnection) -> bool:
    until = connection.usage_paused_until
    return until is not None and until > timezone.now()


def plausible_reset(resets_at: int | None, now: datetime) -> datetime | None:
    """The reset time a runner reported, or None when it can't be right."""
    if resets_at is None:
        return None
    try:
        reset = datetime.fromtimestamp(resets_at, UTC)
    except (OverflowError, ValueError, OSError):
        return None
    return reset if now < reset <= now + LONGEST_RESET else None


def next_wait(connection: AgentConnection) -> timedelta:
    """How long to wait without a reset time: longer after a wait that didn't help."""
    began, until = connection.usage_ran_out_at, connection.usage_paused_until
    if began is None or until is None or connection.usage_reset_known:
        return FIRST_WAIT
    return min((until - began) * 2, LONGEST_WAIT)


@transaction.atomic
def pause_login(
    connection_id: int, credential_key: uuid.UUID, model: str, resets_at: int | None
) -> None:
    """Hold the login's runs until its usage resets.

    A login or model replaced since is left alone, because some limits cover
    one model.
    """
    connection = lock_login(connection_id, credential_key, model)
    if connection is None:
        return
    now = timezone.now()
    reset = plausible_reset(resets_at, now)
    if is_paused(connection) and (
        reset is None
        or (connection.usage_reset_known and reset <= connection.usage_paused_until)
    ):
        # Runs that were already going fail one after another. None knows more,
        # but one that started before this failure no longer ends the pause.
        # A guessed pause measures its next wait from when it began.
        if connection.usage_reset_known:
            connection.usage_ran_out_at = now
            connection.save(update_fields=["usage_ran_out_at"])
        return
    connection.usage_paused_until = reset or now + next_wait(connection)
    connection.usage_ran_out_at = now
    connection.usage_reset_known = reset is not None
    connection.save(update_fields=PAUSE_FIELDS)


def forget_pause(connection: AgentConnection) -> None:
    """The login or its model changed, so what ran out no longer applies.

    The caller saves the connection.
    """
    connection.usage_ran_out_at = None
    connection.usage_paused_until = None
    connection.usage_reset_known = False


def paused_until(connection_id: int | None) -> datetime | None:
    """When runs on this login may start again, or None when they can now."""
    connection = None if connection_id is None else find_login(connection_id)
    if connection is None or not is_paused(connection):
        return None
    return connection.usage_paused_until


def pause_problem(connection_id: int | None, model: str) -> str:
    """Why a run on this login waits, in words, or empty when it can start.

    `model` is the run's own. The pause is about the login's current one, and a
    run planned before someone changed it still uses the earlier model.
    """
    connection = None if connection_id is None else find_login(connection_id)
    if (
        connection is None
        or connection.default_model != model
        or not is_paused(connection)
    ):
        return ""
    until = timezone.localtime(connection.usage_paused_until)
    when = f"{until.day} {until:%b, %H:%M %Z}"
    name = connection.display_name
    if connection.usage_reset_known:
        return f"{name} has no usage left. It resets on {when}."
    return (
        f"{name} has no usage left, and the provider gave no reset "
        f"time. SecondShift tries again after {when}."
    )
