"""Browser authorization verifies installations with the authorizing user's token."""

import secrets
import time

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.http import require_GET

from secondshift.connections.github import link_installations
from secondshift.github import installations
from secondshift.github.app import configured
from secondshift.github.errors import GitHubError
from secondshift.workspaces.access import (
    AccessDenied,
    Action,
    WorkspaceNotFound,
    require,
    select_workspace,
)
from secondshift.workspaces.links import workspace_path
from secondshift.workspaces.models import Workspace

STATE_KEY = "secondshift.github_installation"


@login_required
@require_GET
def github_start(request: HttpRequest) -> HttpResponse:
    """The dashboard links here with ?workspace=<slug>, the workspace to add to."""
    try:
        workspace = require(request, Action.ADD_GITHUB_REPOSITORIES)
    except WorkspaceNotFound as error:
        raise Http404 from error
    except AccessDenied as error:
        raise PermissionDenied(str(error)) from error
    if not configured():
        return redirect(added_from_github(workspace))
    state = secrets.token_urlsafe(32)
    request.session[STATE_KEY] = {
        "state": state,
        "workspace": workspace.pk,
        "time": time.time(),
    }
    if request.GET.get("install"):
        return redirect(installations.installation_url(state))
    return redirect(installations.authorization_url(state, callback_url()))


@login_required
@require_GET
def github_callback(request: HttpRequest) -> HttpResponse:
    pending = request.session.get(STATE_KEY, {})
    state = request.GET.get("state", "")
    if (
        not state
        or not secrets.compare_digest(state, pending.get("state", ""))
        or time.time() - pending.get("time", 0) > 600
        # GitHub's redirect names no workspace: use the one the flow started in.
        or select_workspace(request, pending.get("workspace", 0)) is None
    ):
        return HttpResponseBadRequest(
            "GitHub authorization expired or does not match this workspace."
        )
    try:
        workspace = require(request, Action.ADD_GITHUB_REPOSITORIES)
    except AccessDenied as error:
        raise PermissionDenied(str(error)) from error
    if request.GET.get("setup_action") == "request":
        request.session.pop(STATE_KEY, None)
        return HttpResponseBadRequest(
            "Your organization must approve the GitHub App installation. Connect again after approval."
        )
    if request.GET.get("error"):
        request.session.pop(STATE_KEY, None)
        return HttpResponseBadRequest("GitHub authorization was cancelled.")
    code = request.GET.get("code", "")
    if not code:
        # Installations that already exist still require user authorization.
        return redirect(installations.authorization_url(state, callback_url()))
    request.session.pop(STATE_KEY, None)
    try:
        token = installations.user_token(code, callback_url())
        if not link_installations(workspace, installations.user_installations(token)):
            state = secrets.token_urlsafe(32)
            request.session[STATE_KEY] = {
                "state": state,
                "workspace": workspace.pk,
                "time": time.time(),
            }
            return redirect(installations.installation_url(state))
    except GitHubError as error:
        return HttpResponseBadRequest(str(error))
    return redirect(added_from_github(workspace))


def added_from_github(workspace: Workspace) -> str:
    """The dashboard's Add repository page, back in the workspace."""
    return workspace_path(workspace.slug, "/repositories/new?source=github")


def callback_url() -> str:
    return settings.FRONTEND_URL.rstrip("/") + reverse("github-callback")
