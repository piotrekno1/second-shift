"""Server-owned GitHub App credentials and installation-scoped API access."""

import base64
import json
import time
from dataclasses import dataclass, field

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

from secondshift.config.constants import GITHUB_BASE_URL
from secondshift.github.errors import GitHubError
from secondshift.github.rest import GITHUB_API_URL, paginated, request_json


@dataclass(frozen=True)
class AppCredentials:
    """The server's GitHub App. Printing it shows no secret."""

    app_id: str
    slug: str
    client_id: str
    client_secret: str = field(repr=False)
    private_key: str = field(repr=False)
    # Empty when the App has no webhook.
    webhook_secret: str = field(default="", repr=False)


def encoded(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).rstrip(b"=").decode()


def app_token(app: AppCredentials) -> str:
    now = int(time.time())
    header = encoded(b'{"alg":"RS256","typ":"JWT"}')
    payload = encoded(
        json.dumps({"iat": now - 60, "exp": now + 540, "iss": app.app_id}).encode()
    )
    message = f"{header}.{payload}"
    try:
        key = serialization.load_pem_private_key(
            app.private_key.encode(), password=None
        )
        signature = key.sign(message.encode(), padding.PKCS1v15(), hashes.SHA256())
    except (ValueError, TypeError, AttributeError) as error:
        raise GitHubError("The server's GitHub App key is invalid.") from error
    return f"{message}.{encoded(signature)}"


def installation_token(
    app: AppCredentials,
    installation_id: str,
    repository_id: int | None = None,
    permissions: dict[str, str] | None = None,
) -> str:
    """A token that expires within an hour. Read-only unless permissions say more."""
    if not installation_id.isdecimal():
        raise GitHubError(
            "The saved GitHub App installation is not valid. Reconnect the GitHub App."
        )
    payload: dict[str, object] = {"permissions": permissions or {"contents": "read"}}
    if repository_id is not None:
        payload["repository_ids"] = [repository_id]
    data = request_json(
        "POST",
        f"{GITHUB_API_URL}/app/installations/{installation_id}/access_tokens",
        app_token(app),
        json=payload,
    )
    return data["token"]


def installation_repositories(app: AppCredentials, installation_id: str) -> list[dict]:
    return paginated(
        f"{GITHUB_API_URL}/installation/repositories",
        installation_token(app, installation_id),
        "repositories",
        "Installation has too many repositories to list.",
    )


@dataclass(frozen=True)
class InstallationDetails:
    """What the installation's owner granted, and where they change it."""

    permissions: dict[str, str]
    settings_url: str


def installation(app: AppCredentials, installation_id: str) -> InstallationDetails:
    if not installation_id.isdecimal():
        raise GitHubError(
            "The saved GitHub App installation is not valid. Reconnect the GitHub App."
        )
    data = request_json(
        "GET", f"{GITHUB_API_URL}/app/installations/{installation_id}", app_token(app)
    )
    permissions = data.get("permissions")
    url = data.get("html_url")
    return InstallationDetails(
        permissions if isinstance(permissions, dict) else {},
        url if isinstance(url, str) and url.startswith(GITHUB_BASE_URL) else "",
    )


def installation_permissions(
    app: AppCredentials, installation_id: str
) -> dict[str, str]:
    """What the installation's owner granted the App, such as {"actions": "read"}."""
    return installation(app, installation_id).permissions
