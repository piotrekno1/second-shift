"""Addresses of dashboard pages. A workspace's pages are under /w/<slug>/."""

import ipaddress
from urllib.parse import quote, urlsplit

from django.conf import settings


def workspace_path(slug: str, page: str = "/") -> str:
    """Such as /w/acme/runs/12 for page /runs/12."""
    return f"/w/{quote(slug, safe='')}{page}"


def workspace_url(slug: str, page: str = "/") -> str:
    return settings.FRONTEND_URL.rstrip("/") + workspace_path(slug, page)


def reachable_from_github() -> bool:
    """False when the dashboard runs on this machine only, like localhost."""
    host = urlsplit(settings.FRONTEND_URL).hostname or ""
    if host == "localhost" or host.endswith(".localhost"):
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return True
    return not (address.is_loopback or address.is_unspecified)
