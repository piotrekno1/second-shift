"""The GitHub App tests use, as a value and as the server's settings."""

from dataclasses import asdict, replace
from typing import Any

from secondshift.github.app import AppCredentials

APP = AppCredentials(
    app_id="123",
    slug="secondshift-test",
    client_id="client",
    client_secret="secret",
    private_key="configured-key",
)


def configure_app(settings: Any, **changes: str) -> AppCredentials:
    """Give the server an App, as its environment would."""
    app = replace(APP, **changes)
    for name, value in asdict(app).items():
        setting = "ID" if name == "app_id" else name.upper()
        setattr(settings, f"GITHUB_APP_{setting}", value)
    return app
