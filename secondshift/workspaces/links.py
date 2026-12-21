"""Addresses of dashboard pages. A workspace's pages are under /w/<slug>/."""

from urllib.parse import quote

from django.conf import settings


def workspace_path(slug: str, page: str = "/") -> str:
    """Such as /w/acme/runs/12 for page /runs/12."""
    return f"/w/{quote(slug, safe='')}{page}"


def workspace_url(slug: str, page: str = "/") -> str:
    return settings.FRONTEND_URL.rstrip("/") + workspace_path(slug, page)
