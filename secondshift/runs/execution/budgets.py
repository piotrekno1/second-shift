"""Run budgets: model requests, tool calls, tokens and spend.

The agent sees when it has to finish. On its last allowed model request, or
once its tool calls are used up, its tools are hidden and it is told to write
the report with what it has. A run that still runs out keeps what the model
wrote so far as a partial report. So does a run that times out.
"""

import datetime
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.tools import ToolDefinition
from pydantic_ai.usage import RunUsage

from secondshift.gateway.proxy import SPEND_CAP_MESSAGE, TOKEN_BUDGET_MESSAGE
from secondshift.jobs.execution_plan import ExecutionPlan
from secondshift.runner_protocol.agents import AgentBackend
from secondshift.runs.models import RunFailure
from secondshift.runs.reporting.failures import StageFailure
from secondshift.workspaces.limits import RunLimit, raise_hint

BUDGET_HEADLINE = RunFailure.BUDGET.label
FINISH_INSTRUCTIONS = (
    "This run has reached its budget, so no tools are available. Write the final "
    "report now from what you have found. Say what you could not check."
)
PARTIAL_REPORT_NOTE = (
    "_The run stopped at one of its limits before the agent finished. "
    "This is what it wrote so far._"
)


class Budget(StrEnum):
    REQUESTS = "requests"
    TOOL_CALLS = "tool_calls"
    TOKENS = "tokens"
    SPEND = "spend"


@dataclass(frozen=True)
class BudgetLimit:
    label: str
    limit: RunLimit

    def amount(self, value: int) -> str:
        """The limit in words, e.g. "2,000,000 tokens" or "$2.00 of model spend"."""
        if self.limit == RunLimit.MAX_SPEND:
            return f"${value / 100:,.2f} of {self.label}"
        return f"{value:,} {self.label}"


BUDGET_LIMITS = {
    Budget.REQUESTS: BudgetLimit("model requests", RunLimit.MAX_TURNS),
    Budget.TOOL_CALLS: BudgetLimit("tool calls", RunLimit.MAX_TOOL_CALLS),
    Budget.TOKENS: BudgetLimit("tokens", RunLimit.TOKEN_BUDGET),
    Budget.SPEND: BudgetLimit("model spend", RunLimit.MAX_SPEND),
}
# The gateway's refusal for each budget it enforces.
REFUSALS = {
    TOKEN_BUDGET_MESSAGE: Budget.TOKENS,
    SPEND_CAP_MESSAGE: Budget.SPEND,
}


def spent_budget(context: RunContext[Any]) -> Budget | None:
    """The budget that leaves the agent no room for another tool round."""
    limits = context.usage_limits
    if limits is None:
        return None
    usage = context.usage
    # The request about to be made is not counted yet.
    if limits.request_limit is not None and usage.requests + 1 >= limits.request_limit:
        return Budget.REQUESTS
    if (
        limits.tool_calls_limit is not None
        and usage.tool_calls >= limits.tool_calls_limit
    ):
        return Budget.TOOL_CALLS
    return None


class FinishWithinBudget(AbstractCapability[Any]):
    """Hide the tools and ask for the report once the budget is spent."""

    async def prepare_tools(
        self, ctx: RunContext[Any], tool_defs: list[ToolDefinition]
    ) -> list[ToolDefinition]:
        return [] if spent_budget(ctx) else tool_defs

    def get_instructions(self) -> Any:
        def instructions(ctx: RunContext[Any]) -> str:
            return FINISH_INSTRUCTIONS if spent_budget(ctx) else ""

        return instructions


def reached_budget(
    usage: RunUsage, max_turns: int, max_tool_calls: int
) -> Budget | None:
    """The budget a finished run used in full, if any."""
    if usage.requests >= max_turns:
        return Budget.REQUESTS
    if usage.tool_calls >= max_tool_calls:
        return Budget.TOOL_CALLS
    return None


def exhausted_budget(messages: Sequence[ModelMessage], max_turns: int) -> Budget:
    """Which native limit stopped the run, from the messages it produced."""
    responses = sum(isinstance(message, ModelResponse) for message in messages)
    return Budget.REQUESTS if responses >= max_turns else Budget.TOOL_CALLS


def gateway_refusal(error: BaseException) -> Budget | None:
    """The budget the gateway refused a model request for, if it did."""
    if not isinstance(error, ModelHTTPError) or error.status_code != 429:
        return None
    body = str(error.body)
    return next(
        (budget for message, budget in REFUSALS.items() if message in body), None
    )


def budget_reason(budget: Budget, limit: int) -> str:
    spec = BUDGET_LIMITS[budget]
    return (
        f"Stopped at {spec.amount(limit)}, the run's limit. "
        f"{raise_hint(spec.limit, limit)}"
    )


def budget_reached_message(budget: Budget) -> str:
    return (
        f"The run used all its {BUDGET_LIMITS[budget].label}, so the agent "
        "wrote its report without further tool calls."
    )


def budget_failure(budget: Budget, limit: int) -> StageFailure:
    reason = budget_reason(budget, limit)
    return StageFailure(RunFailure.BUDGET, reason, f"{BUDGET_HEADLINE}: {reason}")


def partial_report(messages: Sequence[ModelMessage]) -> str:
    """What the model wrote and which tools it called before it was stopped."""
    texts: list[str] = []
    calls: Counter[str] = Counter()
    for message in messages:
        if not isinstance(message, ModelResponse):
            continue
        for part in message.parts:
            if isinstance(part, TextPart) and part.content.strip():
                texts.append(part.content.strip())
            elif isinstance(part, ToolCallPart):
                calls[part.tool_name] += 1
    if not texts and not calls:
        return ""
    sections = [PARTIAL_REPORT_NOTE, *texts]
    if calls:
        sections.append(
            "Tool calls made:\n"
            + "\n".join(f"- `{name}`: {count}" for name, count in calls.items())
        )
    return "\n\n".join(sections)


def limits_note(
    plan: ExecutionPlan, backend: AgentBackend, started_at: datetime.datetime | None
) -> str:
    """The prompt lines that tell the agent how much room the run has."""
    minutes = plan.limit(RunLimit.TIMEOUT_SECONDS) // 60
    limits = [
        f"{minutes} minutes",
        f"{plan.limit(RunLimit.MAX_TOOL_CALLS):,} tool calls",
    ]
    if backend.limits_model_calls:
        limits.append(f"{plan.limit(RunLimit.MAX_TURNS):,} model calls")
    start = ""
    if started_at is not None:
        start = started_at.astimezone(datetime.UTC).strftime(
            " It started at %H:%M:%S UTC."
        )
    return (
        f"This run's limits are {', '.join(limits[:-1])} and {limits[-1]}.{start} "
        "Sub-agents' tool calls count toward them. Plan the work to fit, and "
        "keep enough room to write your report."
    )
