"""Browser authorization verifies installations with the authorizing user's token."""

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpRequest, HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect
from django.views.decorators.http import require_GET

from secondshift.connections.github import link_installations
from secondshift.connections.github_app import github_app
from secondshift.github import installations
from secondshift.github.errors import GitHubError
from secondshift.repositories.github import state
from secondshift.repositories.github.app_setup import (
    APP_STATE_KEY,
    APP_STATE_SECONDS,
    callback_url,
    can_create_app,
    keep_created_app,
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
STATE_SECONDS = 600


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
    if not state.returned(request, APP_STATE_KEY, APP_STATE_SECONDS):
        return HttpResponseBadRequest(
            "Creating the GitHub App expired or does not match this session."
        )
    del request.session[APP_STATE_KEY]
    if not can_create_app(request):
        raise PermissionDenied("You can no longer create this server's GitHub App.")
    try:
        app = keep_created_app(request.GET.get("code", ""))
    except GitHubError as error:
        return HttpResponseBadRequest(str(error))
    # Straight on to installing it, which also picks the repositories.
    workspace = require(request, Action.ADD_GITHUB_REPOSITORIES)
    return redirect(
        installations.installation_url(app, state.start(request, STATE_KEY, workspace))
    )


@login_required
@require_GET
def github_callback(request: HttpRequest) -> HttpResponse:
    app = github_app()
    if app is None or not state.returned(request, STATE_KEY, STATE_SECONDS):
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
        return HttpResponseBadRequest(str(error))
    return redirect(added_from_github(workspace))


def added_from_github(workspace: Workspace) -> str:
    """The dashboard's Add repository page, back in the workspace."""
    return workspace_path(workspace.slug, "/repositories/new?source=github")
