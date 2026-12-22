"""Ties a trip to GitHub and back to the session that started it."""

import secrets
import time

from django.http import HttpRequest

from secondshift.workspaces.access import select_workspace
from secondshift.workspaces.models import Workspace


def start(request: HttpRequest, key: str, workspace: Workspace) -> str:
    """Remember the trip and return the state GitHub sends back."""
    state = secrets.token_urlsafe(32)
    request.session[key] = {
        "state": state,
        "workspace": workspace.pk,
        "time": time.time(),
    }
    return state


def returned(request: HttpRequest, key: str, max_age: int) -> bool:
    """Whether this request ends the trip. Selects the workspace it started in.

    GitHub's redirect names no workspace, so the session does.
    """
    pending = request.session.get(key, {})
    state = request.GET.get("state", "")
    return bool(
        state
        and secrets.compare_digest(state.encode(), pending.get("state", "").encode())
        and time.time() - pending.get("time", 0) <= max_age
        and select_workspace(request, pending.get("workspace", 0)) is not None
    )
