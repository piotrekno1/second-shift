"""The runners the control plane can place runs on.

The operator registers runners with `secondshift runners`. The runner named by
SECONDSHIFT_RUNNER_SERVICE_URL and SECONDSHIFT_RUNNER_SERVICE_TOKEN is kept as
`default`, so an install with one runner needs no registration. Which run goes
where is up to `runs.runners`. See docs/proposals/multiple-runners.md for the
rollout.
"""

import hmac
import logging
from urllib.parse import urlsplit

from django.conf import settings
from django.db import IntegrityError
from django.utils.text import slugify

from secondshift.fleet import dao
from secondshift.fleet.models import Runner
from secondshift.runner_protocol.client import HttpRunnerClient
from secondshift.runner_protocol.credentials import key_fingerprint
from secondshift.runner_protocol.sessions import RunnerProtocolError

logger = logging.getLogger(__name__)

DEFAULT_RUNNER = "default"
DEFAULT_POOL = "default"
# The same minimum production settings require of the configured token.
MIN_TOKEN_LENGTH = 32
# After its checks have failed for this long, a runner takes no new runs, and
# logins whose home it is move. The worker checks every minute.
UNREACHABLE_SECONDS = 2 * 60


class RunnerRegistryError(ValueError):
    """A runner change the registry refused. The message is for the operator."""


def configured_runner_address() -> tuple[str, str] | None:
    """The URL and token in settings, or None when either is missing."""
    url = settings.RUNNER_SERVICE_URL.strip()
    token = settings.RUNNER_SERVICE_TOKEN
    if not url or not token:
        return None
    return url, token


def sync_configured_runner() -> Runner | None:
    """Keep the configured runner registered as `default`.

    Settings own its URL and token. The operator owns its state, pool and
    capacity, so a drain survives restarts.
    """
    address = configured_runner_address()
    if address is None:
        return None
    url, token = address
    return dao.upsert_runner_address(DEFAULT_RUNNER, url, token)


def ensure_configured_runner() -> None:
    """Register the configured runner if the worker has not yet.

    The worker registers it on its first pass. A run or a login may come
    first on a new install, or after an operator added another runner.
    """
    if dao.find_runner(DEFAULT_RUNNER) is None:
        sync_configured_runner()


def token_in_use(token: str) -> bool:
    """Whether another runner, or the configured one, has this token.

    Each runner gets its own, so one that is taken over can't call the others.
    """
    tokens = [runner.token for runner in dao.all_runners()]
    if address := configured_runner_address():
        tokens.append(address[1])
    return any(hmac.compare_digest(token.encode(), other.encode()) for other in tokens)


def check_runner_fields(
    name: str, url: str, token: str, pool: str, allow_http: bool = False
) -> None:
    if not name or slugify(name) != name:
        raise RunnerRegistryError(
            "A runner name uses lowercase letters, digits and hyphens."
        )
    if not pool or slugify(pool) != pool:
        raise RunnerRegistryError(
            "A pool name uses lowercase letters, digits and hyphens."
        )
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise RunnerRegistryError("A runner URL starts with https://.")
    # Its token, repository snapshots and command output cross the network.
    if parts.scheme == "http" and not allow_http:
        raise RunnerRegistryError(
            "A runner URL uses https://. Plain http:// sends the runner's token, "
            "repository files and command output unencrypted. Allow it only on "
            "a private network you trust."
        )
    if len(token) < MIN_TOKEN_LENGTH:
        raise RunnerRegistryError(
            f"A runner token has at least {MIN_TOKEN_LENGTH} characters."
        )


def add_runner(
    name: str,
    url: str,
    token: str,
    pool: str = DEFAULT_POOL,
    max_sessions: int | None = None,
    allow_http: bool = False,
) -> Runner:
    check_runner_fields(name, url, token, pool, allow_http)
    if max_sessions is not None and max_sessions < 1:
        raise RunnerRegistryError("A runner's session limit is at least 1.")
    if token_in_use(token):
        raise RunnerRegistryError(
            "Another runner has this token. Give each runner its own."
        )
    try:
        return dao.create_runner(name, url.rstrip("/"), token, pool, max_sessions)
    except IntegrityError:
        raise RunnerRegistryError(f"A runner named {name} exists.") from None


def change_runner_state(name: str, state: Runner.State) -> None:
    if not dao.set_runner_state(name, state):
        raise RunnerRegistryError(f"There is no runner named {name}.")


def runner_client(runner: Runner) -> HttpRunnerClient:
    """A client for this runner, with its own token and pinned key."""
    return HttpRunnerClient(
        base_url=runner.url,
        auth_token=runner.token,
        provisioning_key=runner.provisioning_key,
        first_key=lambda key: pin_first_key(runner, key),
    )


def pin_first_key(runner: Runner, key: str) -> str:
    """Pin this key if the runner has none yet, and return the one pinned.

    The worker's refresh usually pins it first. Whichever comes first wins,
    and the other is checked against it.
    """
    if dao.pin_provisioning_key(runner.pk, key):
        logger.info(
            "pinned runner %s provisioning key %s", runner.name, key_fingerprint(key)
        )
    return dao.pinned_provisioning_key(runner.pk)


def fingerprint(runner: Runner) -> str:
    """Its pinned key's fingerprint, or why there is none."""
    if not runner.provisioning_key:
        return "not pinned yet"
    return key_fingerprint(runner.provisioning_key)


def trust_current_key(name: str) -> tuple[str, str]:
    """Pin the key the runner answers with now. Returns the old and new
    fingerprints.

    For a runner whose key changed on purpose, such as after its agent-auth
    directory was replaced.
    """
    runner = dao.find_runner(name)
    if runner is None:
        raise RunnerRegistryError(f"There is no runner named {name}.")
    try:
        with runner_client(runner) as client:
            key = client.current_provisioning_key()
    except RunnerProtocolError as error:
        raise RunnerRegistryError(f"Runner {name} did not answer: {error}") from None
    old = fingerprint(runner)
    dao.replace_provisioning_key(runner.pk, key)
    return old, key_fingerprint(key)


def registered_runners() -> list[Runner]:
    """Every registered runner, the configured one included."""
    ensure_configured_runner()
    return dao.all_runners()


def agents_offered() -> bool:
    """Whether runs can use Claude Code and Codex. Each runner says whether it
    runs them at its health check."""
    return dao.runners_offer_agents()
