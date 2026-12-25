"""Request cost from genai-prices' bundled price tables (no network lookups)."""

import logging
from dataclasses import dataclass
from decimal import Decimal
from enum import StrEnum
from typing import TYPE_CHECKING

import genai_prices

from secondshift.agent.image.outcomes import SpendLimit
from secondshift.connections.model_providers import base_url, model_provider
from secondshift.connections.models import Connection

if TYPE_CHECKING:
    from secondshift.gateway.metering import Usage

logger = logging.getLogger(__name__)

# Rates are read from this many tokens, below the long-context price tiers.
RATE_SAMPLE_TOKENS = 100_000


def list_price(
    connection: Connection, model: str, usage: genai_prices.Usage
) -> Decimal | None:
    """The price of this usage in USD, or None when the model has no known price."""
    if model_provider(connection.provider).router:
        lookup: dict[str, str] = {"provider_api_url": base_url(connection)}
    else:
        lookup = {"provider_id": connection.provider}
    try:
        return genai_prices.calc_price(usage, model, **lookup).total_price
    except (LookupError, ValueError):
        logger.info("no price for model %s on connection %s", model, connection.pk)
        return None


def request_cost(connection: Connection, model: str, usage: "Usage") -> Decimal | None:
    """Price one request in USD, or None when the model has no known price."""
    if not usage.total:
        return Decimal(0)
    # genai-prices counts cache reads and writes inside input_tokens.
    priced = genai_prices.Usage(
        input_tokens=usage.input_tokens
        + usage.cache_read_tokens
        + usage.cache_write_tokens,
        output_tokens=usage.output_tokens,
        cache_read_tokens=usage.cache_read_tokens,
        cache_write_tokens=usage.cache_write_tokens,
    )
    return list_price(connection, model, priced)


@dataclass(frozen=True)
class ModelRates:
    """List prices in USD per million tokens."""

    input_usd: Decimal
    output_usd: Decimal


def model_rates(connection: Connection, model: str) -> ModelRates | None:
    """The model's input and output prices, or None when it has no known price."""
    scale = Decimal(1_000_000 // RATE_SAMPLE_TOKENS)
    inputs = list_price(
        connection, model, genai_prices.Usage(input_tokens=RATE_SAMPLE_TOKENS)
    )
    outputs = list_price(
        connection, model, genai_prices.Usage(output_tokens=RATE_SAMPLE_TOKENS)
    )
    if inputs is None or outputs is None:
        return None
    return ModelRates(input_usd=inputs * scale, output_usd=outputs * scale)


class CeilingKind(StrEnum):
    # The model has a price, so a run has a most it can spend.
    PRICED = "priced"
    # No known price: only the token budget bounds a run.
    UNPRICED = "unpriced"
    # A subscription login spends its allowance, not dollars.
    SUBSCRIPTION = "subscription"


class CeilingLimit(StrEnum):
    SPEND = "spend"
    TOKENS = "tokens"


@dataclass(frozen=True)
class SpendCeiling:
    """The most one run can spend, known before it starts."""

    kind: CeilingKind
    model: str
    token_budget: int
    # None when no price is known, or no limit stops a run partway.
    max_usd: Decimal | None = None
    # Which limit stops the run first.
    limited_by: CeilingLimit | None = None
    rates: ModelRates | None = None
    # Whether the limits stop a run partway. Codex reports its usage too late.
    enforced: bool = True
    # The subscription login's name, for a subscription run.
    login: str = ""


def spend_ceiling(
    connection: Connection, model: str, cap_cents: int, token_budget: int
) -> SpendCeiling:
    """The lower of the spend cap and the token budget at the dearest rate.

    No token costs more than its share of the budget at that rate: cached
    input counts a tenth and costs about a tenth. So the run cannot spend more
    than this, apart from the request that crosses a limit. An agent that
    reports its usage too late can, so its ceiling has prices and no maximum.
    """
    enforced = connection.agent_backend.reports_usage_live
    rates = model_rates(connection, model) if model else None
    if rates is None:
        return SpendCeiling(
            CeilingKind.UNPRICED, model, token_budget, enforced=enforced
        )
    if not enforced:
        return SpendCeiling(
            CeilingKind.PRICED, model, token_budget, rates=rates, enforced=False
        )
    cap = Decimal(cap_cents) / 100
    dearest = max(rates.input_usd, rates.output_usd)
    tokens = dearest * token_budget / 1_000_000
    if tokens < cap:
        return SpendCeiling(
            CeilingKind.PRICED,
            model,
            token_budget,
            tokens,
            CeilingLimit.TOKENS,
            rates,
        )
    return SpendCeiling(
        CeilingKind.PRICED,
        model,
        token_budget,
        cap,
        CeilingLimit.SPEND,
        rates,
    )


def agent_rates(connection: Connection, model: str) -> dict[str, Decimal] | None:
    """USD per million tokens of each kind, or None without a known price.

    These are the rates below the long-context tiers, because an agent the
    gateway doesn't meter reports a whole run's tokens, not each request's.
    """
    sample = RATE_SAMPLE_TOKENS
    # genai-prices counts cache reads and writes inside input_tokens.
    prices = {
        "input": genai_prices.Usage(input_tokens=sample),
        "output": genai_prices.Usage(output_tokens=sample),
        "cache_read": genai_prices.Usage(input_tokens=sample, cache_read_tokens=sample),
        "cache_write": genai_prices.Usage(
            input_tokens=sample, cache_write_tokens=sample
        ),
    }
    rates: dict[str, Decimal] = {}
    for name, usage in prices.items():
        price = list_price(connection, model, usage)
        if price is None:
            return None
        rates[name] = price * 1_000_000 / sample
    return rates


def agent_spend_limit(
    connection: Connection, model: str, cap_cents: int
) -> SpendLimit | None:
    """The spend cap and the model's rates, for the agent to stop itself at."""
    rates = agent_rates(connection, model)
    if rates is None:
        return None
    return SpendLimit(
        max_usd=cap_cents / 100,
        input=float(rates["input"]),
        output=float(rates["output"]),
        cache_read=float(rates["cache_read"]),
        cache_write=float(rates["cache_write"]),
    )


def whole_run_cost(
    connection: Connection, model: str, usage: "Usage"
) -> Decimal | None:
    """Price a run whose agent reported only its total, as it was billed."""
    rates = agent_rates(connection, model)
    if rates is None:
        return None
    return (
        usage.input_tokens * rates["input"]
        + usage.output_tokens * rates["output"]
        + usage.cache_read_tokens * rates["cache_read"]
        + usage.cache_write_tokens * rates["cache_write"]
    ) / 1_000_000
