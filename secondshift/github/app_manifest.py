"""Create a GitHub App from a manifest, so nobody fills in GitHub's form.

The person confirms the App on GitHub, which sends them back with a code. The
code is exchanged once for the App's credentials.
"""

import json
import secrets
from dataclasses import dataclass
from urllib.parse import quote, urlencode

from pydantic import BaseModel, ValidationError

from secondshift.config.constants import GITHUB_BASE_URL
from secondshift.github.app import AppCredentials
from secondshift.github.errors import GitHubError
from secondshift.github.rest import GITHUB_API_URL, request_json
from secondshift.github.webhooks import PULL_REQUEST_EVENT

# Everything SecondShift's features can use, so turning one on later never
# means editing the App. Each token still asks only for what its step needs.
# Workflows is left out on purpose: GitHub then refuses changes to them.
APP_PERMISSIONS = {
    "contents": "write",
    "pull_requests": "write",
    "issues": "write",
    "actions": "read",
    "statuses": "read",
}
# GitHub refuses longer names.
APP_NAME_LENGTH = 34
PRODUCT = "SecondShift"


@dataclass(frozen=True)
class AppForm:
    """What the browser posts to GitHub to propose the App. Holds no secret."""

    url: str
    manifest: str


class CreatedApp(BaseModel):
    """The part of GitHub's reply that SecondShift keeps."""

    id: int
    slug: str
    client_id: str
    client_secret: str
    pem: str
    webhook_secret: str | None = None


def app_name(workspace: str) -> str:
    """A name to start from, such as SecondShift Acme. It can be changed on GitHub.

    Names are unique across GitHub. A local install's workspace is itself
    called SecondShift, so that one gets a random ending instead.
    """
    if PRODUCT.lower() in workspace.lower():
        workspace = secrets.token_hex(3)
    return f"{PRODUCT} {workspace}"[:APP_NAME_LENGTH].strip()


def app_form(
    *,
    workspace: str,
    origin: str,
    callback_url: str,
    created_url: str,
    webhook_url: str | None,
    organization: str,
    state: str,
) -> AppForm:
    """Propose an App for the person's own account, or for an organization.

    Without webhook_url the App has no webhook. GitHub refuses addresses it
    cannot reach, such as localhost.
    """
    manifest: dict[str, object] = {
        "name": app_name(workspace),
        "url": origin,
        "redirect_url": created_url,
        "callback_urls": [callback_url],
        "request_oauth_on_install": True,
        "public": False,
        "default_permissions": APP_PERMISSIONS,
    }
    if webhook_url is not None:
        manifest["hook_attributes"] = {"url": webhook_url, "active": True}
        manifest["default_events"] = [PULL_REQUEST_EVENT]
    account = f"organizations/{quote(organization, safe='')}/" if organization else ""
    return AppForm(
        f"{GITHUB_BASE_URL}/{account}settings/apps/new?{urlencode({'state': state})}",
        json.dumps(manifest),
    )


def created_app(code: str) -> AppCredentials:
    """Exchange GitHub's one-time code for the new App's credentials."""
    try:
        reply = request_json(
            "POST",
            f"{GITHUB_API_URL}/app-manifests/{quote(code, safe='')}/conversions",
        )
        app = CreatedApp.model_validate(reply)
    except (GitHubError, ValidationError):
        # Both causes can hold the code or a credential, so neither is chained.
        raise GitHubError(
            "GitHub did not return the new App's credentials. If the App was "
            "created, delete it on GitHub, then try again."
        ) from None
    return AppCredentials(
        app_id=str(app.id),
        slug=app.slug,
        client_id=app.client_id,
        client_secret=app.client_secret,
        private_key=app.pem,
        webhook_secret=app.webhook_secret or "",
    )
