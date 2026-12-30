"""Run a job through Claude Code or Codex, in one step that never repeats.

The CLI runs on a person's subscription login or on the workspace's API key.
Both travel sealed to the runner, which gives them to the agent's container.
"""

import contextlib
import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from django.utils import timezone
from pydantic import ValidationError

from secondshift.agent.image.outcomes import (
    AgentOutcome,
    SpendLimit,
    cache_reads,
    fresh_input,
    usage_cost,
)
from secondshift.connections.agents import (
    AgentConnectionError,
    check_agent_connection,
    record_usage,
)
from secondshift.connections.credential_store import Secret, read_secret
from secondshift.connections.dao import get_connection
from secondshift.connections.model_providers import key_rejected
from secondshift.connections.models import AgentConnection, Connection
from secondshift.connections.usage_pauses import pause_problem
from secondshift.gateway.dao import record_agent_usage
from secondshift.gateway.pricing import agent_spend_limit
from secondshift.runner_protocol.client import HttpRunnerClient
from secondshift.runner_protocol.schemas import AgentInput
from secondshift.runs.dao import (
    add_event,
    agent_usage,
    create_lease,
    end_lease,
    get_run,
    run_has_lease,
)
from secondshift.runs.execution.agent_broker import (
    AgentAccessError,
    run_connection,
    run_model_key,
)
from secondshift.runs.execution.agent_relay import relaying
from secondshift.runs.execution.budgets import Budget, budget_failure
from secondshift.runs.execution.deadlines import run_deadline, timeout_failure
from secondshift.runs.execution.result import AgentResult
from secondshift.runs.execution.subagents import FINISHED, finish
from secondshift.runs.models import Run, RunFailure
from secondshift.runs.orchestration import durable
from secondshift.runs.reporting.failures import StageFailure
from secondshift.runs.runners import runner_client_for, runner_for_login

RUN_NOW_HINT = "Scheduled and triggered runs wait until then. Run now still tries."
FAILURE_SUMMARIES = {
    AgentOutcome.QUOTA_EXHAUSTED: "Subscription usage exhausted. Wait for your provider's allowance to reset, then start a new run.",
    AgentOutcome.RATE_LIMITED: "The provider limited requests for a moment. Start a new run in a few minutes.",
    AgentOutcome.CREDIT_EXHAUSTED: "The subscription's account is out of credit or at its spend cap. Add credit or raise the cap with the provider, then start a new run.",
    AgentOutcome.RECONNECT_REQUIRED: "Agent sign-in expired. Reconnect the subscription on Models, then start a new run.",
    AgentOutcome.MODEL_UNAVAILABLE: "The subscription cannot use the model chosen for it. Choose another model on Models, then start a new run.",
    AgentOutcome.SUBAGENT_REFUSED: "The agent ran a sub-agent this run does not allow, so it was stopped.",
    AgentOutcome.TOOLS_UNAVAILABLE: "The agent started without its tools, so it was stopped. Start a new run.",
    AgentOutcome.AGENT_STOPPED: "The agent's sandbox stopped before it finished, for example because it ran out of memory or was stopped. Start a new run.",
}
FAILURE_KINDS = {
    AgentOutcome.QUOTA_EXHAUSTED: RunFailure.MODEL_PROVIDER,
    AgentOutcome.RATE_LIMITED: RunFailure.MODEL_PROVIDER,
    AgentOutcome.CREDIT_EXHAUSTED: RunFailure.MODEL_PROVIDER,
    AgentOutcome.RECONNECT_REQUIRED: RunFailure.MODEL_PROVIDER,
    AgentOutcome.MODEL_UNAVAILABLE: RunFailure.MODEL_PROVIDER,
    AgentOutcome.TOOLS_UNAVAILABLE: RunFailure.RUNNER,
    AgentOutcome.AGENT_STOPPED: RunFailure.SANDBOX,
}
KEY_LIMITED = "The provider refused the API key because of its rate limit or credit. Check its limits and billing, then start a new run."
# The same stops, for a run on an API key.
KEY_FAILURE_SUMMARIES = {
    AgentOutcome.QUOTA_EXHAUSTED: KEY_LIMITED,
    AgentOutcome.RATE_LIMITED: KEY_LIMITED,
    AgentOutcome.CREDIT_EXHAUSTED: KEY_LIMITED,
    AgentOutcome.RECONNECT_REQUIRED: "The provider refused the API key. Update it on Models, then start a new run.",
    AgentOutcome.MODEL_UNAVAILABLE: "The API key cannot use the model chosen for it. Choose another model on Models, then start a new run.",
}
KEY_DEFAULT_FAILURE = (
    "The agent could not finish. Check the API key on Models before starting a new run."
)
DEFAULT_FAILURE = "The agent could not finish. Check its login and subscription usage before starting a new run."


def confirm_sign_in(run: Run, connection: AgentConnection) -> str:
    """Check the login before saying its sign-in expired.

    The run's reason comes from words in the CLI's last error, and a tool's
    error can contain them too. Only a real check marks the login refused,
    which stops its runs. If the check signs in, the run failed for another
    reason. The run's lock on the login has ended, so the check can take it.
    """
    try:
        check = check_agent_connection(connection, runner_for_login).last_check or {}
    except AgentConnectionError:
        # The check could not run. Keep the run's own reason.
        return AgentOutcome.RECONNECT_REQUIRED
    add_event(
        run.pk,
        "Checked the agent login after the run.",
        metadata={"reason": check.get("reason", "")},
    )
    found = check.get("reason")
    if found == AgentOutcome.COMPLETED:
        return AgentOutcome.AGENT_FAILED
    if found in (
        AgentOutcome.QUOTA_EXHAUSTED,
        AgentOutcome.RATE_LIMITED,
        AgentOutcome.CREDIT_EXHAUSTED,
        AgentOutcome.MODEL_UNAVAILABLE,
    ):
        return found
    # Refused, or a check that did not finish and so proves nothing.
    return AgentOutcome.RECONNECT_REQUIRED


def confirm_key_refused(run: Run, connection: Connection) -> str:
    """Check the key before saying the provider refused it, as for a login.

    The result is not saved on the connection, because a saved failure stops
    every run. A key replaced or disconnected during the run is not tried again.
    """
    try:
        current = run_model_key(run)
    except AgentAccessError:
        return AgentOutcome.AGENT_FAILED
    if read_secret(current, Secret.TOKEN) != read_secret(connection, Secret.TOKEN):
        return AgentOutcome.AGENT_FAILED
    rejected = key_rejected(current)
    add_event(
        run.pk, "Checked the API key after the run.", metadata={"rejected": rejected}
    )
    return AgentOutcome.RECONNECT_REQUIRED if rejected else AgentOutcome.AGENT_FAILED


@dataclass(frozen=True)
class LoginAccess:
    """The subscription login a run uses."""

    connection: AgentConnection
    # Empty means the CLI's default.
    model: str

    def sealed(self, client: HttpRunnerClient) -> dict[str, Any]:
        """What the CLI signs in with. Only the runner can read it."""
        return {
            "credential_key": self.connection.credential_key.hex,
            "auth": client.encrypted_auth(self.connection.auth_data),
            "model": self.model,
        }

    def confirm_refused(self, run: Run) -> str:
        return confirm_sign_in(run, self.connection)

    def record_spend(self, run: Run) -> None:
        """A login spends its plan's allowance, not dollars."""

    def record_outcome(self, started: datetime, reason: str, resets: int | None) -> str:
        """Pause or resume the login. Returns why it is paused, if it ran out."""
        record_usage(self.connection, self.model, reason, resets, started)
        if reason != AgentOutcome.QUOTA_EXHAUSTED:
            return ""
        return pause_problem(self.connection.pk, self.model)


@dataclass(frozen=True)
class KeyAccess:
    """The API key a run is billed to, with its model and prices."""

    connection: Connection
    model: str
    # None when the model has no known price.
    spend_limit: SpendLimit | None

    def sealed(self, client: HttpRunnerClient) -> dict[str, Any]:
        """What the CLI signs in with. Only the runner can read it."""
        key = read_secret(self.connection, Secret.TOKEN)
        return {
            "api_key": client.encrypted_auth(key),
            "model": self.model,
            "spend_limit": self.spend_limit,
        }

    def confirm_refused(self, run: Run) -> str:
        return confirm_key_refused(run, self.connection)

    def record_spend(self, run: Run) -> None:
        """Count the tokens the CLI reported, and their price, on the key."""
        reported = agent_usage(run.pk)
        if not reported:
            return
        cost = usage_cost(reported, self.spend_limit) if self.spend_limit else None
        record_agent_usage(
            run.pk,
            self.connection.pk,
            self.connection.provider,
            self.model,
            {
                "input_tokens": fresh_input(reported),
                "output_tokens": reported.get("output_tokens", 0),
                "cache_read_tokens": cache_reads(reported),
                "cache_write_tokens": reported.get("cache_creation_input_tokens", 0),
            },
            None if cost is None else Decimal(str(round(cost, 8))),
        )

    def record_outcome(self, started: datetime, reason: str, resets: int | None) -> str:
        """A key has no plan that runs out and resets."""
        return ""


def key_access(run: Run, connection: Connection) -> KeyAccess:
    model = run.plan.model.default_model if run.plan.model else ""
    cap = run.plan.agent.limits.max_spend_cents or 0
    return KeyAccess(connection, model, agent_spend_limit(connection, model, cap))


def run_access(run: Run) -> LoginAccess | KeyAccess:
    """What the run's CLI signs in with. Raises AgentAccessError once it is gone."""
    plan = run.plan
    if plan.execution.uses_login or plan.model is None:
        return LoginAccess(run_connection(run), plan.execution.model)
    connection = run_model_key(run)
    if connection.agent_backend != plan.execution.backend:
        # Its owner may have replaced the key, and was told it stays on the server.
        raise AgentAccessError(
            f"{connection.display_name} no longer runs "
            f"{plan.execution.backend.product}. Start a new run."
        )
    return key_access(run, connection)


def record_interrupted_spend(run: Run) -> None:
    """Count what a stopped run used, even if its key was disconnected since."""
    plan = run.plan
    if plan.execution.uses_login or plan.model is None:
        return
    with contextlib.suppress(Connection.DoesNotExist):
        connection = get_connection(plan.model.connection_id)
        key_access(run, connection).record_spend(run)


def outcome_failure(run: Run, outcome: str, paused: str = "") -> StageFailure:
    """The same failure the built-in agent records for the same stop.

    `paused` says until when the login is paused, if the run used its usage up.
    """
    if outcome == AgentOutcome.TIMED_OUT:
        return timeout_failure(run)
    limits = run.plan.agent.limits
    if outcome == AgentOutcome.TOKEN_BUDGET_EXHAUSTED:
        return budget_failure(Budget.TOKENS, limits.token_budget)
    if outcome == AgentOutcome.TURN_BUDGET_EXHAUSTED:
        return budget_failure(Budget.REQUESTS, limits.max_turns)
    if outcome == AgentOutcome.SPEND_LIMIT_REACHED:
        return budget_failure(Budget.SPEND, limits.max_spend_cents or 0)
    summary = FAILURE_SUMMARIES.get(outcome, DEFAULT_FAILURE)
    if not run.plan.execution.uses_login:
        summary = KEY_FAILURE_SUMMARIES.get(
            outcome, FAILURE_SUMMARIES.get(outcome, KEY_DEFAULT_FAILURE)
        )
    if paused:
        summary = f"{paused} {RUN_NOW_HINT}"
    return StageFailure(FAILURE_KINDS.get(outcome, RunFailure.SKILL), summary, summary)


def record_subagents(run: Run, subagents: list[dict[str, int]]) -> None:
    """One timeline event for each sub-agent, as the built-in agent records.

    The CLI reports only counts, after it ends, so there is no start event.
    """
    for number, used in enumerate(subagents, start=1):
        finish(
            run.pk,
            f"cli-{number}",
            number,
            FINISHED if used.get("finished") else "stopped",
            int(used.get("requests", 0)),
            int(used.get("tool_calls", 0)),
        )


@durable.step(name="secondshift.execute_cli_agent")
def execute_cli_step(run_id: int, session_id: str, prompt: str) -> dict[str, Any]:
    run = get_run(run_id, "job")
    # A lease means an earlier attempt started the agent before the worker
    # stopped. It may already have changed external services.
    if run_has_lease(run):
        record_interrupted_spend(run)
        raise RuntimeError(
            "The agent was interrupted. It is not started again, because it may "
            "already have changed external services. Start a new run."
        )
    try:
        access = run_access(run)
    except AgentAccessError as error:
        # Run summaries show RuntimeError messages. This one names the fix.
        raise RuntimeError(str(error)) from None
    remaining = int((run_deadline(run) - timezone.now()).total_seconds())
    if remaining < 1:
        raise RuntimeError("The run reached its time limit.")
    started = timezone.now()
    token = secrets.token_urlsafe(40)
    lease = create_lease(run, hashlib.sha256(token.encode()).hexdigest(), session_id)
    backend = run.plan.execution.backend
    limits = run.plan.agent.limits
    try:
        with runner_client_for(run_id) as client:
            try:
                agent_input = AgentInput(
                    backend=backend,
                    broker_token=token,
                    prompt=prompt,
                    max_turns=limits.max_turns,
                    token_budget=limits.token_budget,
                    timeout_seconds=remaining,
                    subagents=run.plan.agent.subagents,
                    effort=run.plan.agent.effort,
                    **access.sealed(client),
                )
            except ValidationError:
                # The message would repeat the prompt, so it is not shown.
                raise RuntimeError(
                    "The agent's input is larger than the runner accepts."
                ) from None
            # A runner on another host relays the agent's tool calls.
            with relaying(lambda: runner_client_for(run_id), session_id, lease):
                result = client.run_agent(session_id, agent_input)
    except BaseException:
        # The agent may have spent money before the runner stopped answering.
        access.record_spend(run)
        raise
    finally:
        end_lease(lease.pk)
    report = result.report.strip()
    succeeded = result.succeeded and bool(report)
    reason = result.reason
    if reason == AgentOutcome.RECONNECT_REQUIRED:
        reason = access.confirm_refused(run)
    paused = access.record_outcome(started, reason, result.resets_at)
    record_subagents(run, result.subagents)
    # A count the CLI didn't report is left out, so the run keeps the last
    # one its progress sent before the agent stopped.
    counts = {
        name: value
        for name, value in (
            ("usage", result.usage),
            ("models", result.models),
            ("turns", result.turns),
        )
        if value or (name == "turns" and value is not None)
    }
    add_event(
        run.pk,
        "Agent execution finished.",
        metadata={
            "backend": backend,
            "reason": reason,
            "versions": result.versions,
            **counts,
        },
    )
    access.record_spend(run)
    details = {"backend": backend, "reason": reason, "usage": result.usage}
    if succeeded:
        agent_result = AgentResult.finished(run, report, details)
    else:
        agent_result = AgentResult.stopped(
            run, outcome_failure(run, reason, paused), details=details
        )
    return agent_result.model_dump(mode="json")
