"""Create the server's GitHub App from the dashboard."""

from django.conf import settings
from django.http import HttpRequest
from django.urls import reverse

from secondshift.connections.dao import save_github_app
from secondshift.connections.github_app import configured
from secondshift.github.app import AppCredentials
from secondshift.github.app_manifest import AppForm, app_form
from secondshift.repositories.github import state
from secondshift.workspaces.links import reachable_from_github
from secondshift.workspaces.models import Workspace

APP_STATE_KEY = "secondshift.github_app"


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


def keep_app(app: AppCredentials) -> bool:
    """Save a new App. False when the server already has one, as it keeps only one."""
    return not configured() and save_github_app(app)
