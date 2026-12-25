"""The images Claude Code and Codex run in, and the code the runner adds.

Docker publishes an image of each CLI on Docker Hub. The runner pins each by
digest and mounts SecondShift's own wrapper into it, read-only. The wrapper
uses only the standard library, so the images need nothing else.
"""

import hashlib
import shutil
import tempfile
from pathlib import Path

from django.conf import settings

from secondshift.agent.image import outcomes
from secondshift.runner.backends import SandboxHosts
from secondshift.runner_protocol.agents import AGENT_BROKER_PATH, AgentBackend

# Docker's images, by their multi-arch index digest. To update one, run
# `docker buildx imagetools inspect sbx/claude-image` and copy its digest,
# then check a real run with that CLI.
AGENT_IMAGES = {
    AgentBackend.CLAUDE_CODE: (
        "sbx/claude-image@sha256:"
        "5d62eff53ccc9ba2af0ad9b84b221e310c87d41ec9142e5e32d53f1ce6f9f030"
    ),
    AgentBackend.CODEX: (
        "sbx/codex-image@sha256:"
        "3c03b4c04cd4ea0c26c0b6a88ad16c166a47002c9e6653248e2cd3ad76c3f069"
    ),
}
# The wrapper's package, secondshift.agent.image, from the runner's install.
WRAPPER_SOURCE = Path(outcomes.__file__).parent
WRAPPER_PACKAGE = Path("secondshift", "agent", "image")
# Where it is mounted in the agent container, as PYTHONPATH.
WRAPPER_MOUNT = "/opt/secondshift"


def agents_configured(hosts: SandboxHosts) -> bool:
    """Whether this runner can run Claude Code and Codex."""
    return hosts.proxies_per_session or bool(settings.AGENT_BROKER_URL)


def api_keys_supported(hosts: SandboxHosts) -> bool:
    """Whether the agents can run on an API key too.

    Their model calls go to the gateway's address, or the relay's in its
    place. On Docker it comes from the broker URL, so that must have the
    gateway's own path.
    """
    return hosts.proxies_per_session or settings.AGENT_BROKER_URL.endswith(
        f"/{AGENT_BROKER_PATH}"
    )


def wrapper_files() -> list[Path]:
    return sorted(
        path
        for path in WRAPPER_SOURCE.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    )


def wrapper_folder() -> Path:
    """A copy of the wrapper the agent containers mount, named for its content.

    It is built beside its final name and renamed into place, so runs starting
    together never see it half written. A new release gets its own folder.
    """
    digest = hashlib.sha256()
    for path in wrapper_files():
        digest.update(str(path.relative_to(WRAPPER_SOURCE)).encode() + b"\0")
        digest.update(path.read_bytes())
    root = settings.RUNNER_WORK_ROOT.resolve() / "agent-wrapper"
    folder = root / digest.hexdigest()[:16]
    if folder.is_dir():
        return folder
    root.mkdir(mode=0o755, parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(dir=root, prefix=".staging-"))
    for path in wrapper_files():
        target = staging / WRAPPER_PACKAGE / path.relative_to(WRAPPER_SOURCE)
        target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        # The sandbox user reads it, whoever the runner runs as.
        target.chmod(0o644)
    for directory in [staging, *(p for p in staging.rglob("*") if p.is_dir())]:
        directory.chmod(0o755)
    try:
        staging.rename(folder)
    except OSError:
        # Another run built it first.
        shutil.rmtree(staging)
    return folder
