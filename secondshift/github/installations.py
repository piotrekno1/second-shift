"""Find the App installations a person can use, through their own sign-in.

The person's token proves which installations they may link. It is used for
two requests and never stored.
"""

from dataclasses import dataclass
from urllib.parse import urlencode

from secondshift.config.constants import GITHUB_BASE_URL
from secondshift.github.app import AppCredentials
from secondshift.github.errors import GitHubError
from secondshift.github.rest import (
    GITHUB_API_URL,
    GITHUB_OAUTH_URL,
    paginated,
    request_json,
)


@dataclass(frozen=True)
class Installation:
    installation_id: str
    account: str


def authorization_url(app: AppCredentials, state: str, redirect_uri: str) -> str:
    return f"{GITHUB_OAUTH_URL}/authorize?" + urlencode(
        {
            "client_id": app.client_id,
            "state": state,
            "redirect_uri": redirect_uri,
        }
    )


def installation_url(app: AppCredentials, state: str) -> str:
    return f"{GITHUB_BASE_URL}/apps/{app.slug}/installations/new?" + urlencode(
        {"state": state}
    )


def user_token(app: AppCredentials, code: str, redirect_uri: str) -> str:
    data = request_json(
        "POST",
        f"{GITHUB_OAUTH_URL}/access_token",
        json={
            "client_id": app.client_id,
            "client_secret": app.client_secret,
            "code": code,
            "redirect_uri": redirect_uri,
        },
    )
    token = data.get("access_token")
    if not token:
        raise GitHubError("GitHub did not authorize this user.")
    return token


def user_installations(app: AppCredentials, token: str) -> list[Installation]:
    """This App's installations that the person can reach. Other apps are skipped."""
    listed = paginated(
        f"{GITHUB_API_URL}/user/installations",
        token,
        "installations",
        "You can reach too many GitHub App installations to list.",
    )
    return [
        Installation(str(item["id"]), item["account"]["login"])
        for item in listed
        if isinstance(item, dict) and str(item.get("app_id")) == app.app_id
    ]
