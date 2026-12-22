"""Create the server's GitHub App from the dashboard."""

from django.conf import settings
from django.http import HttpRequest
from django.urls import reverse

from secondshift.connections.dao import save_github_app
from secondshift.connections.github_app import configured
from secondshift.github.app import AppCredentials
from secondshift.github.app_manifest import AppForm, app_form, created_app
from secondshift.github.errors import GitHubError
from secondshift.repositories.github import state
from secondshift.workspaces.access import Action, administers_server, permitted_actions
from secondshift.workspaces.links import reachable_from_github
from secondshift.workspaces.models import Workspace

APP_STATE_KEY = "secondshift.github_app"
# How long GitHub's code can be exchanged.
APP_STATE_SECONDS = 3600


def can_create_app(request: HttpRequest) -> bool:
    """The App serves every workspace, so creating it is up to who runs the server."""
    return (
        Action.ADD_GITHUB_REPOSITORIES in permitted_actions(request)
        and administers_server(request)
        and not configured()
    )


def public_url(name: str) -> str:
    return settings.FRONTEND_URL.rstrip("/") + reverse(name)


def callback_url() -> str:
    return public_url("github-callback")


def new_app_form(
    request: HttpRequest, workspace: Workspace, organization: str
) -> AppForm:
    webhook = reachable_from_github() and settings.FRONTEND_URL.startswith("https://")
    return app_form(
        workspace=workspace.name,
        origin=settings.FRONTEND_URL.rstrip("/"),
        callback_url=callback_url(),
        created_url=public_url("github-app-created"),
        webhook_url=(public_url("api-1.0:receive_github_webhook") if webhook else None),
        organization=organization,
        state=state.start(request, APP_STATE_KEY, workspace),
    )


def keep_created_app(code: str) -> AppCredentials:
    """Save the App behind GitHub's code. The server keeps only one."""
    app = created_app(code)
    if not save_github_app(app):
        raise GitHubError(
            "This server already has a GitHub App. "
            "Delete the one you just created on GitHub."
        )
    return app
