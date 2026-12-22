"""GitHub source connections: how a workspace reaches its repositories."""

from secondshift.connections.credential_store import Secret, has_secret, read_secret
from secondshift.connections.dao import save_github_source
from secondshift.connections.github_app import configured, github_app
from secondshift.connections.models import Connection
from secondshift.github import credentials
from secondshift.github.errors import GitHubError
from secondshift.github.installations import Installation
from secondshift.github.tokens import inspect_token
from secondshift.workspaces.models import Workspace


def link_installations(
    workspace: Workspace, installations: list[Installation]
) -> list[Connection]:
    """Add or reconnect one source connection per App installation."""
    return [
        save_github_source(
            workspace,
            installation.installation_id,
            {
                "kind": Connection.Kind.SOURCE,
                "auth_strategy": Connection.AuthStrategy.MANAGED,
                "display_name": f"GitHub · {installation.account}",
                "status": Connection.Status.CONNECTED,
            },
        )
        for installation in installations
    ]


# Keeps token connections apart from installations, whose IDs are numbers.
TOKEN_ACCOUNT_PREFIX = "token:"


def connect_token_source(
    workspace: Workspace, token: str, replacing: Connection | None = None
) -> Connection:
    """Add a personal access token as a source, or replace the owner's last one.

    GitHub checks the token first. A token for the same GitHub account
    replaces the stored one, so its repositories keep working. When
    replacing a given connection, the token must belong to its account.
    """
    owner = inspect_token(token.strip())
    account_id = f"{TOKEN_ACCOUNT_PREFIX}{owner.login}"
    if replacing is not None and replacing.external_account_id != account_id:
        expected = replacing.external_account_id.removeprefix(TOKEN_ACCOUNT_PREFIX)
        raise GitHubError(
            f"This token belongs to {owner.login}. Use a token from {expected}."
        )
    return save_github_source(
        workspace,
        account_id,
        {
            "kind": Connection.Kind.SOURCE,
            "auth_strategy": Connection.AuthStrategy.API_KEY,
            "display_name": f"GitHub · {owner.login}",
            "access_token": token.strip(),
            "expires_at": owner.expires_at,
            "status": Connection.Status.CONNECTED,
        },
    )


def is_github_source(connection: Connection) -> bool:
    return (
        connection.provider == Connection.Provider.GITHUB
        and connection.kind == Connection.Kind.SOURCE
    )


def shows_attribution(connection: Connection | None) -> bool:
    """Whether what SecondShift publishes through this connection names it.

    On by default for the App, whose bot already shows SecondShift's work.
    Off by default for a personal token, which posts as a person who may
    not want to say which tools they use.
    """
    if connection is None or not is_github_source(connection):
        return True
    if connection.attribution is not None:
        return connection.attribution
    return connection.auth_strategy != Connection.AuthStrategy.API_KEY


def set_attribution(connection: Connection, attribution: bool) -> Connection:
    connection.attribution = attribution
    connection.save(update_fields=["attribution", "updated_at"])
    return connection


def usable_source(connection: Connection | None) -> bool:
    if not (
        connection
        and connection.provider == Connection.Provider.GITHUB
        and connection.kind == Connection.Kind.SOURCE
        and connection.status == Connection.Status.CONNECTED
    ):
        return False
    if connection.auth_strategy == Connection.AuthStrategy.MANAGED:
        return True
    return connection.auth_strategy == Connection.AuthStrategy.API_KEY and has_secret(
        connection, Secret.TOKEN
    )


def can_check(connection: Connection | None) -> bool:
    """App sources need the App on this server. Token sources need only themselves."""
    return usable_source(connection) and (
        connection.auth_strategy != Connection.AuthStrategy.MANAGED or configured()
    )


def connection_source(connection: Connection | None) -> credentials.Source:
    """The credential behind a source connection. Never returned to a client."""
    if not usable_source(connection):
        raise GitHubError("The GitHub connection is disconnected.")
    if connection.auth_strategy == Connection.AuthStrategy.MANAGED:
        app = github_app()
        if app is None:
            # Without the App's key, no installation token can be made.
            raise GitHubError(
                "This server has no GitHub App configured. "
                "Ask its operator to set one up."
            )
        return credentials.AppInstallation(app, connection.external_account_id)
    if connection.current_status == Connection.Status.EXPIRED:
        raise GitHubError("The GitHub token expired. Enter a new one.")
    return credentials.PersonalToken(read_secret(connection, Secret.TOKEN))
