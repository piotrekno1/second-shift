"""Person-owned CLI logins; only references enter job plans."""

import json
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from dbos import EnqueueOptions
from django.conf import settings
from django.contrib.auth.models import User
from django.db import transaction
from django.utils import timezone
from pydantic import ValidationError

from secondshift.agent.image.outcomes import MODEL_NAME, AgentOutcome
from secondshift.connections.dao import (
    clear_login_check,
    clear_usage_pause,
    count_cleanup_attempt,
    find_login,
    pending_cleanups,
    queue_cleanup,
    save_login_check,
)
from secondshift.connections.models import AgentConnection, AgentCredentialCleanup
from secondshift.connections.usage_pauses import (
    PAUSE_FIELDS,
    forget_pause,
    pause_login,
)
from secondshift.fleet.models import Runner
from secondshift.fleet.registry import agents_offered, registered_runners, runner_client
from secondshift.runner_protocol.agents import AgentBackend, Effort
from secondshift.runner_protocol.schemas import AgentCheckInput
from secondshift.runner_protocol.sessions import RunnerProtocolError
from secondshift.runs.constants import CHECK_AGENT_LOGIN_WORKFLOW
from secondshift.runs.orchestration.dbos_runtime import new_dbos_client
from secondshift.workspaces.dao import is_owner
from secondshift.workspaces.models import Workspace

logger = logging.getLogger(__name__)


class AgentConnectionError(ValueError):
    pass


# Finds the runner to check a login on, by its credential key. None when no
# runner can take the check now. Runs own this choice, since it counts them.
RunnerForLogin = Callable[[str], Runner | None]


@dataclass(frozen=True)
class ModelChoice:
    """A model a login's owner can pick by name. Any full model name works too."""

    value: str
    label: str
    description: str


def default_choice(product: str) -> ModelChoice:
    return ModelChoice("", "Default", f"{product} picks the model.")


# Claude Code turns each alias into the newest model of that family the plan
# includes. Codex has no aliases, and its models vary by plan.
MODEL_CHOICES: dict[str, tuple[ModelChoice, ...]] = {
    AgentBackend.CLAUDE_CODE: (
        default_choice("Claude Code"),
        ModelChoice(
            "opus",
            "Opus",
            "The newest Opus your plan includes. Most capable, and uses your "
            "allowance fastest.",
        ),
        ModelChoice(
            "sonnet",
            "Sonnet",
            "The newest Sonnet your plan includes. Balances capability and allowance.",
        ),
        ModelChoice(
            "haiku",
            "Haiku",
            "The newest Haiku your plan includes. Fastest, and uses the least "
            "allowance.",
        ),
    ),
    AgentBackend.CODEX: (default_choice("Codex"),),
}


def validate_agent_auth(backend: str, value: str) -> str:
    if backend == AgentBackend.CLAUDE_CODE:
        if not value.startswith("sk-ant-oat") or any(c.isspace() for c in value):
            raise AgentConnectionError(
                "Use a Claude Code subscription token from claude setup-token."
            )
        return value
    if backend != AgentBackend.CODEX:
        raise AgentConnectionError("Choose Claude Code or Codex.")
    try:
        auth = json.loads(value)
        tokens = auth["tokens"]
        if not isinstance(tokens, dict) or not all(
            isinstance(tokens.get(key), str) and tokens[key]
            for key in ("access_token", "refresh_token", "id_token", "account_id")
        ):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise AgentConnectionError(
            "Use the auth.json from a Codex ChatGPT login."
        ) from None
    # Never import configuration, endpoints, API keys, hooks, or MCP servers.
    return json.dumps(
        {
            "tokens": {
                key: tokens[key]
                for key in ("access_token", "refresh_token", "id_token", "account_id")
            },
            "last_refresh": auth.get("last_refresh"),
        }
    )


def save_agent_connection(
    workspace: Workspace,
    owner: User,
    backend: str,
    display_name: str,
    auth: str,
    connection: AgentConnection | None = None,
) -> AgentConnection:
    if not agents_offered():
        raise AgentConnectionError(
            "No runner on this server runs Claude Code or Codex."
        )
    cleaned = validate_agent_auth(backend, auth.strip())
    if connection is None:
        connection = AgentConnection(workspace=workspace, owner=owner, backend=backend)
    if connection.workspace_id != workspace.pk or connection.owner_id != owner.pk:
        raise AgentConnectionError("Only the login's owner can reconnect it.")
    if connection.backend != backend:
        raise AgentConnectionError("The agent backend cannot change during reconnect.")
    connection.display_name = display_name.strip() or product_name(backend)
    connection.auth_data = cleaned
    connection.credential_key = uuid.uuid4()
    connection.connected = True
    # A check described the old login.
    connection.last_check = None
    connection.check_started_at = None
    forget_pause(connection)
    connection.full_clean()
    connection.save()
    return connection


def set_agent_model(
    connection: AgentConnection, model: str, effort: Effort | None = None
) -> AgentConnection:
    """Choose the model and effort the login's runs use.

    An empty model means the CLI's default. None keeps the current effort.
    """
    model = model.strip()
    if model and not MODEL_NAME.fullmatch(model):
        raise AgentConnectionError(
            "Use a model name such as sonnet or claude-sonnet-5-5, "
            "with letters, digits and . _ - : / only."
        )
    update = ["default_model", "effort", "updated_at"]
    if model != connection.default_model:
        # Some limits cover one model, so the new one may still have usage.
        forget_pause(connection)
        update += PAUSE_FIELDS
    connection.default_model = model
    if effort is not None:
        connection.effort = effort
    if (connection.last_check or {}).get("ok"):
        # A passed check proved the earlier choice. A refused sign-in still holds.
        connection.last_check = None
        update.append("last_check")
    connection.save(update_fields=update)
    return connection


def reconnect_agent_connection(
    connection: AgentConnection,
    owner: User,
    backend: str,
    display_name: str,
    auth: str,
) -> AgentConnection:
    validate_agent_auth(backend, auth.strip())
    if backend != connection.backend:
        raise AgentConnectionError("The agent backend cannot change during reconnect.")
    with transaction.atomic():
        # Saving the new login gives it a new key, so runs stop using the old one.
        cleanup = queue_cleanup(connection)
        connection = save_agent_connection(
            connection.workspace, owner, backend, display_name, auth, connection
        )
    remove_cached_credentials(cleanup)
    return connection


def disconnect_agent_connection(connection: AgentConnection) -> bool:
    """True when every runner's cached copy is gone too.

    False means some runner did not answer. The worker removes the rest later.
    """
    with transaction.atomic():
        connection.connected = False
        connection.auth_data = ""
        # Nothing to wait for. Its runs say that it is disconnected.
        forget_pause(connection)
        connection.save(
            update_fields=["connected", "auth_data", "updated_at", *PAUSE_FIELDS]
        )
        cleanup = queue_cleanup(connection)
    return remove_cached_credentials(cleanup)


def remove_from_runner(cleanup: AgentCredentialCleanup, runner: Runner) -> bool:
    """Ask one runner to remove its cached copy. True once it is gone."""
    try:
        with runner_client(runner) as client:
            response = client.send(
                "DELETE", f"/v1/agent-credentials/{cleanup.credential_key.hex}"
            )
    except RunnerProtocolError:
        return False
    return response.status_code == 204


def remove_cached_credentials(cleanup: AgentCredentialCleanup) -> bool:
    """Ask every runner to remove one cached login. True once all copies are gone.

    Any runner may hold a copy: the runs it took and the checks it ran cached
    one. A runner that is down is not asked, so a disconnect never waits on it,
    but the cleanup stays until it comes back and confirms.
    """
    runners = registered_runners()
    removed = set(cleanup.removed_from)
    for runner in runners:
        if runner.name in removed or runner.state == Runner.State.DOWN:
            continue
        if remove_from_runner(cleanup, runner):
            removed.add(runner.name)
    left = [runner.name for runner in runners if runner.name not in removed]
    if not left:
        cleanup.delete()
        return True
    count_cleanup_attempt(cleanup, sorted(removed))
    logger.warning(
        "runner(s) %s kept agent login %s; will retry", ", ".join(left), cleanup.pk
    )
    return False


def retry_credential_cleanups() -> int:
    """Remove the cached logins the runner kept earlier. Returns how many."""
    return sum(remove_cached_credentials(cleanup) for cleanup in pending_cleanups(100))


# What a check's outcome means for the login: whether it is fine, and what to say.
CHECK_RESULTS: dict[str, tuple[bool, str]] = {
    AgentOutcome.COMPLETED: (True, "Signed in. {answered} answered a test message."),
    AgentOutcome.QUOTA_EXHAUSTED: (
        True,
        "Signed in, but the plan's usage allowance is used up for now.",
    ),
    AgentOutcome.RATE_LIMITED: (
        True,
        "Signed in, but {product} is limiting requests right now. Check again "
        "in a few minutes.",
    ),
    AgentOutcome.CREDIT_EXHAUSTED: (
        False,
        "Signed in, but the account is out of credit or at its spend cap. Add "
        "credit or raise the cap with the provider.",
    ),
    AgentOutcome.RECONNECT_REQUIRED: (
        False,
        "{product} refused the sign-in. Get a new login and reconnect.",
    ),
    AgentOutcome.MODEL_UNAVAILABLE: (
        False,
        "Signed in, but this plan cannot use {model}. Choose another model, "
        "or leave it empty for {product}'s default.",
    ),
    AgentOutcome.TIMED_OUT: (
        False,
        "{product} did not answer in time. Check again later.",
    ),
}
CHECK_FAILED = (False, "{product} could not finish the check. Check again later.")
# A check runs for a few minutes at most. One still marked running after this
# was lost, and another may start.
CHECK_LOST_AFTER = timedelta(minutes=10)


def product_name(backend: str) -> str:
    return AgentBackend(backend).product


def check_agent_connection(
    connection: AgentConnection, runner_for_login: RunnerForLogin
) -> AgentConnection:
    """Send the login one fixed test message through the runner and keep the result.

    It uses a little of the plan's allowance. The runner returns only a reason,
    never the CLI's text, so nothing from the provider is stored.
    """
    connection.last_check = login_check(connection, runner_for_login)
    keep_login_check(connection, connection.last_check)
    return connection


def keep_login_check(connection: AgentConnection, result: dict[str, object]) -> None:
    """Save the result, unless the login, model or effort it tried has changed."""
    save_login_check(
        connection.pk,
        connection.credential_key,
        connection.default_model,
        connection.effort,
        result,
    )


def login_check(
    connection: AgentConnection, runner_for_login: RunnerForLogin
) -> dict[str, object]:
    """The check's result, as last_check keeps it. The caller saves it.

    Whether the plan has usage left is saved here, on the login that was checked.
    """
    if not connection.connected:
        raise AgentConnectionError("Reconnect this login before checking it.")
    runner = runner_for_login(str(connection.credential_key))
    if runner is None:
        raise AgentConnectionError(
            "No runner can check the login now. Try again in a moment."
        )
    started = timezone.now()
    with runner_client(runner) as client:
        try:
            check_input = AgentCheckInput(
                backend=connection.backend,
                credential_key=connection.credential_key.hex,
                auth=client.encrypted_auth(connection.auth_data),
                model=connection.default_model,
                effort=connection.effort,
            )
        except ValidationError:
            raise AgentConnectionError(
                "This login is larger than the runner accepts. Sign in again."
            ) from None
        try:
            result = client.check_agent(check_input)
        except RunnerProtocolError:
            raise AgentConnectionError(
                "The runner could not check the login now. Try again in a moment."
            ) from None
    reason = result.reason
    record_usage(
        connection, connection.default_model, reason, result.resets_at, started
    )
    ok, message = CHECK_RESULTS.get(reason, CHECK_FAILED)
    product = product_name(connection.backend)
    chosen = connection.default_model or product
    return {
        "ok": ok,
        "reason": reason if reason in CHECK_RESULTS else AgentOutcome.AGENT_FAILED,
        "message": message.format(
            product=product,
            model=chosen,
            # The model an alias or the default became, when the CLI says.
            answered=result.models[0] if result.models else chosen,
        ),
        # Names only, as the CLI reported them.
        "models": result.models,
        "checked_at": timezone.now().isoformat(),
    }


def record_usage(
    connection: AgentConnection,
    model: str,
    reason: str,
    resets_at: int | None,
    started: datetime,
) -> None:
    """Pause the login when its usage ran out, and end the pause once it works.

    `model` is the one that did the work. It says nothing about another. Work that started before usage ran out proves nothing about it.
    """
    if reason == AgentOutcome.QUOTA_EXHAUSTED:
        pause_login(connection.pk, connection.credential_key, model, resets_at)
    elif reason == AgentOutcome.COMPLETED:
        clear_usage_pause(connection.pk, connection.credential_key, model, started)


def is_checking(connection: AgentConnection) -> bool:
    """A check runs now. One that started long ago was lost, say in a crash."""
    started = connection.check_started_at
    return started is not None and timezone.now() - started < CHECK_LOST_AFTER


def start_login_check(connection: AgentConnection) -> AgentConnection:
    """Check the login in the background. The result lands in last_check.

    A check can take a minute when the runner starts a VM for it, longer
    than a web request may last. A check already running is not repeated.
    """
    if not connection.connected:
        raise AgentConnectionError("Reconnect this login before checking it.")
    if is_checking(connection):
        return connection
    connection.check_started_at = timezone.now()
    connection.save(update_fields=["check_started_at"])
    try:
        enqueue_login_check(connection.pk)
    except Exception as error:
        clear_login_check(connection.pk)
        connection.check_started_at = None
        raise AgentConnectionError(
            "SecondShift could not start the check. Try again in a moment."
        ) from error
    return connection


def enqueue_login_check(connection_id: int) -> None:
    options: EnqueueOptions = {
        "workflow_name": CHECK_AGENT_LOGIN_WORKFLOW,
        "queue_name": settings.DBOS_QUEUE_NAME,
        "workflow_id": f"secondshift-login-check-{connection_id}-{uuid.uuid4().hex[:12]}",
        "application_name": settings.DBOS_APPLICATION_NAME,
    }
    client = new_dbos_client()
    try:
        client.enqueue(options, connection_id)
    finally:
        try:
            client.destroy()
        except Exception:
            logger.warning("Could not close the queue client for login checks")


def run_login_check(connection_id: int, runner_for_login: RunnerForLogin) -> None:
    """The background check. A login changed meanwhile keeps its new state."""
    connection = find_login(connection_id)
    if connection is None:
        return
    try:
        try:
            result = login_check(connection, runner_for_login)
        except AgentConnectionError as error:
            result = {
                "ok": False,
                "reason": AgentOutcome.AGENT_FAILED,
                "message": str(error),
                "models": [],
                "checked_at": timezone.now().isoformat(),
            }
        keep_login_check(connection, result)
    finally:
        # After the result, so a page that waits for the check finds it.
        clear_login_check(connection_id)


def sign_in_refused(connection: AgentConnection) -> bool:
    """The last check proved the login no longer works."""
    reason = (connection.last_check or {}).get("reason")
    return reason == AgentOutcome.RECONNECT_REQUIRED


def usable_agent_connection(connection: AgentConnection, workspace_id: int) -> bool:
    return bool(
        connection.connected
        and connection.workspace_id == workspace_id
        and connection.backend in (AgentBackend.CLAUDE_CODE, AgentBackend.CODEX)
        and is_owner(workspace_id, connection.owner_id)
    )
