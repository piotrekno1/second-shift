"""What a job's next run is likely to cost, from its recent runs."""

from collections.abc import Collection
from dataclasses import dataclass
from decimal import Decimal
from statistics import median

from secondshift.connections.models import Connection
from secondshift.gateway.dao import RecordedRequest, recent_requests
from secondshift.gateway.metering import Usage
from secondshift.gateway.pricing import request_cost, whole_run_cost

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
    connection: Connection, model: str, requests: list[RecordedRequest]
) -> Decimal | None:
    """The run's requests at this model's prices, or None with no known price.

    A request that already ran on this connection and model keeps the cost
    it recorded. The price list is the same, and it saves a lookup.
    """
    total = Decimal(0)
    for request in requests:
        same = request.connection_id == connection.pk and request.model == model
        if same and request.cost_usd is not None:
            cost: Decimal | None = request.cost_usd
        else:
            price = whole_run_cost if request.whole_run else request_cost
            cost = price(connection, model, Usage(*request.tokens))
        if cost is None:
            return None
        total += cost
    return total


def estimate(
    history: dict[int, list[RecordedRequest]], connection: Connection, model: str
) -> SpendEstimate:
    tokens = [
        sum(Usage(*request.tokens).budget_tokens for request in requests)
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


def spend_estimates(
    job_ids: Collection[int],
    connection: Connection,
    model: str,
    statuses: Collection[str],
) -> dict[int, SpendEstimate]:
    """Each job's estimate from its newest finished runs. Jobs with none are
    left out."""
    history = recent_requests(job_ids, statuses, ESTIMATE_RUNS)
    return {
        job_id: estimate(runs, connection, model) for job_id, runs in history.items()
    }


def spend_estimate(
    job_id: int, connection: Connection, model: str, statuses: Collection[str]
) -> SpendEstimate | None:
    """The estimate from the job's newest finished runs, or None with no history."""
    return spend_estimates([job_id], connection, model, statuses).get(job_id)
