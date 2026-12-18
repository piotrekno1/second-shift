"""What a job's next run is likely to cost, from its recent runs."""

from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal
from statistics import median

from secondshift.connections.models import Connection
from secondshift.gateway.dao import RequestTokens, recent_request_usage
from secondshift.gateway.metering import Usage
from secondshift.gateway.pricing import request_cost

# How many of the job's newest runs the estimate reads.
ESTIMATE_RUNS = 10


@dataclass(frozen=True)
class SpendEstimate:
    """The typical and the highest of the job's recent runs, priced now.

    Each past request is priced again at the model the next run will use, so
    a job that changed models shows the new model's prices. Requests are
    priced one by one, because long-context price tiers depend on each
    request's size.
    """

    runs: int
    model: str
    # Counted as the token limit counts them.
    typical_tokens: int
    highest_tokens: int
    # None when the model has no known price.
    typical_usd: Decimal | None = None
    highest_usd: Decimal | None = None


def run_cost(
    connection: Connection, model: str, requests: list[RequestTokens]
) -> Decimal | None:
    total = Decimal(0)
    for tokens in requests:
        cost = request_cost(connection, model, Usage(*tokens))
        if cost is None:
            return None
        total += cost
    return total


def spend_estimate(
    job_id: int, connection: Connection, model: str, statuses: Collection[str]
) -> SpendEstimate | None:
    """The estimate from the job's newest finished runs, or None with no history."""
    history = recent_request_usage(job_id, statuses, ESTIMATE_RUNS)
    if not history:
        return None
    tokens = [
        sum(Usage(*request).budget_tokens for request in requests)
        for requests in history.values()
    ]
    costs = [run_cost(connection, model, requests) for requests in history.values()]
    priced = [cost for cost in costs if cost is not None]
    known = model != "" and len(priced) == len(costs)
    return SpendEstimate(
        runs=len(history),
        model=model,
        typical_tokens=round(median(tokens)),
        highest_tokens=max(tokens),
        typical_usd=median(priced) if known else None,
        highest_usd=max(priced) if known else None,
    )
