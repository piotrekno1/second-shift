"""Browser authorization verifies installations with the authorizing user's token."""

import logging
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse
from django.shortcuts import redirect
from django.views.decorators.http import require_GET

from secondshift.connections.github import link_installations
from secondshift.connections.github_app import github_app
from secondshift.github import installations
from secondshift.github.app_manifest import created_app
from secondshift.github.errors import GitHubError
from secondshift.repositories.github import state
from secondshift.repositories.github.app_setup import (
    APP_STATE_KEY,
    callback_url,
    keep_app,
)
from secondshift.workspaces.access import (
    AccessDenied,
    Action,
    WorkspaceNotFound,
    require,
)
from secondshift.workspaces.links import workspace_path
from secondshift.workspaces.models import Workspace

STATE_KEY = "secondshift.github_installation"
# Without a workspace, the dashboard opens it in the tab's own.
ADD_REPOSITORY_PAGE = "/repositories/new"

logger = logging.getLogger(__name__)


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
    app = github_app()
    if app is None:
        return redirect(added_from_github(workspace))
    new_state = state.start(request, STATE_KEY, workspace)
    if request.GET.get("install"):
        return redirect(installations.installation_url(app, new_state))
    return redirect(installations.authorization_url(app, new_state, callback_url()))


@login_required
@require_GET
def github_app_created(request: HttpRequest) -> HttpResponse:
    """GitHub sends the person here with a code for the App they just created."""
    if not state.returned(request, APP_STATE_KEY):
        return back_with(state.Problem.EXPIRED)
    del request.session[APP_STATE_KEY]
    try:
        workspace = require(request, Action.ADD_GITHUB_REPOSITORIES)
        app = created_app(request.GET.get("code", ""))
    except AccessDenied as error:
        raise PermissionDenied(str(error)) from error
    except GitHubError:
        return back_with(state.Problem.APP_NOT_CREATED)
    if not keep_app(app):
        return back_with(state.Problem.APP_EXISTS)
    # Straight on to installing it, which also picks the repositories.
    return redirect(
        installations.installation_url(app, state.start(request, STATE_KEY, workspace))
    )


@login_required
@require_GET
def github_callback(request: HttpRequest) -> HttpResponse:
    if request.GET.get("setup_action") == "request":
        # An organization's owner gets the request. Nothing is linked yet.
        return back_with(state.Problem.NEEDS_APPROVAL)
    app = github_app()
    if app is None or not state.returned(request, STATE_KEY):
        return back_with(state.Problem.EXPIRED)
    try:
        workspace = require(request, Action.ADD_GITHUB_REPOSITORIES)
    except AccessDenied as error:
        raise PermissionDenied(str(error)) from error
    if request.GET.get("error"):
        request.session.pop(STATE_KEY, None)
        return back_with(state.Problem.CANCELLED)
    code = request.GET.get("code", "")
    if not code:
        # Installations that already exist still require user authorization.
        return redirect(
            installations.authorization_url(app, request.GET["state"], callback_url())
        )
    request.session.pop(STATE_KEY, None)
    try:
        token = installations.user_token(app, code, callback_url())
        installed = installations.user_installations(app, token)
        if not link_installations(workspace, installed):
            new_state = state.start(request, STATE_KEY, workspace)
            return redirect(installations.installation_url(app, new_state))
    except GitHubError as error:
        # These messages never contain a code or token.
        logger.warning("connecting GitHub failed: %s", error)
        return back_with(state.Problem.FAILED)
    return redirect(added_from_github(workspace))


def added_from_github(workspace: Workspace) -> str:
    """The dashboard's Add repository page, back in the workspace."""
    return workspace_path(workspace.slug, f"{ADD_REPOSITORY_PAGE}?source=github")


def back_with(problem: state.Problem) -> HttpResponse:
    """The Add repository page, saying what went wrong on GitHub."""
    query = urlencode({"source": "github", "problem": problem})
    return redirect(f"{ADD_REPOSITORY_PAGE}?{query}")
