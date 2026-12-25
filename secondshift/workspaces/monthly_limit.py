"""The most a workspace spends on model API keys in a calendar month."""

from datetime import datetime, timedelta

from django.utils import timezone

from secondshift.workspaces.dao import workspace_spend
from secondshift.workspaces.models import Workspace


def month_bounds(now: datetime) -> tuple[datetime, datetime]:
    """The start of this calendar month and of the next, in local time."""
    start = timezone.localtime(now).replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )
    following = (start + timedelta(days=32)).replace(day=1)
    return start, following


def monthly_limit_problem(workspace: Workspace) -> str:
    """Why runs on an API key cannot start, or empty when they can.

    Runs already going are not stopped, so spend can end a little over.
    """
    limit = workspace.monthly_limit_cents
    if limit is None:
        return ""
    start, following = month_bounds(timezone.now())
    if workspace_spend(workspace.pk, start) * 100 < limit:
        return ""
    return (
        f"This workspace reached its ${limit / 100:,.2f} monthly limit. "
        f"Raise it on the Spend page or wait until {following:%B} {following.day}."
    )
