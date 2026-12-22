"""The server's one GitHub App, from its settings or created in the dashboard.

Read on every use, so an App created in the dashboard works in the web and
worker processes at once.
"""

from django.conf import settings

from secondshift.connections.dao import saved_github_app
from secondshift.github.app import AppCredentials


def settings_app() -> AppCredentials | None:
    app = AppCredentials(
        app_id=settings.GITHUB_APP_ID,
        slug=settings.GITHUB_APP_SLUG,
        client_id=settings.GITHUB_APP_CLIENT_ID,
        client_secret=settings.GITHUB_APP_CLIENT_SECRET,
        private_key=settings.GITHUB_APP_PRIVATE_KEY,
        webhook_secret=settings.GITHUB_APP_WEBHOOK_SECRET,
    )
    needed = (app.app_id, app.slug, app.client_id, app.client_secret, app.private_key)
    return app if all(needed) else None


def github_app() -> AppCredentials | None:
    """The App this server uses, or None. Settings win over a saved App."""
    if app := settings_app():
        return app
    saved = saved_github_app()
    return saved.credentials if saved else None


def configured() -> bool:
    return github_app() is not None
