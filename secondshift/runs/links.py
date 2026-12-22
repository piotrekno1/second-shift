"""Links to a run's page, and what SecondShift does to text it puts on GitHub."""

import ipaddress
import re
from urllib.parse import urlsplit

from django.conf import settings

from secondshift.runner_protocol.sandbox import (
    SANDBOX_PULL_REQUEST_DIR,
    SANDBOX_WORKSPACE_DIR,
)
from secondshift.runs.models import Run
from secondshift.workspaces.links import workspace_url

# A Markdown link to a repository file in the sandbox, such as
# [a.py](/workspace/a.py:3).
SANDBOX_LINK = re.compile(
    r"\[([^\]\n]*)\]\("
    rf"(?:{re.escape(SANDBOX_WORKSPACE_DIR)}|{re.escape(SANDBOX_PULL_REQUEST_DIR)}/files)"
    r"/([^)\s]+)\)"
)


def run_url(run: Run) -> str:
    return workspace_url(run.task.repository.workspace.slug, f"/runs/{run.pk}")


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


def run_reference(run: Run) -> str:
    """The run as GitHub Markdown. Never "#N", which GitHub links to an issue."""
    name = f"run {run.pk}"
    return f"[{name}]({run_url(run)})" if reachable_from_github() else name


def attribution_footer(action: str, run: Run) -> str:
    """Such as "Opened by SecondShift from run 12 at 1a2b3c4d5e6f."."""
    return (
        f"{action} by SecondShift from {run_reference(run)} at {run.commit_sha[:12]}."
    )


def repository_paths(report: str) -> str:
    """Links to sandbox files as repository paths, such as `a.py:3`.

    Agents link the files they changed by their path in the sandbox. On
    GitHub such a link leads nowhere, and the diff shows the files anyway.
    Link text other than the file's name stays in front of the path.
    """

    def path(match: re.Match[str]) -> str:
        text, target = match[1].strip(), match[2]
        name = target.split(":")[0].rsplit("/", 1)[-1]
        return f"`{target}`" if text in ("", name, target) else f"{text} (`{target}`)"

    return SANDBOX_LINK.sub(path, report)
