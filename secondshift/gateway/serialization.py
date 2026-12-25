from decimal import Decimal

from secondshift.gateway.estimate import SpendEstimate
from secondshift.gateway.pricing import SpendCeiling
from secondshift.gateway.schemas import SpendCeilingSchema, SpendEstimateSchema


def serialize_ceiling(ceiling: SpendCeiling) -> SpendCeilingSchema:
    rates = ceiling.rates
    return SpendCeilingSchema(
        kind=ceiling.kind,
        model=ceiling.model,
        token_budget=ceiling.token_budget,
        max_usd=None if ceiling.max_usd is None else float(ceiling.max_usd),
        limited_by=ceiling.limited_by,
        input_usd_per_million=float(rates.input_usd) if rates else None,
        output_usd_per_million=float(rates.output_usd) if rates else None,
        enforced=ceiling.enforced,
        login=ceiling.login,
    )


def dollars(value: Decimal | None) -> float | None:
    return None if value is None else float(value)


def serialize_estimate(estimate: SpendEstimate) -> SpendEstimateSchema:
    return SpendEstimateSchema(
        runs=estimate.runs,
        model=estimate.model,
        typical_tokens=estimate.typical_tokens,
        highest_tokens=estimate.highest_tokens,
        typical_usd=dollars(estimate.typical_usd),
        highest_usd=dollars(estimate.highest_usd),
    )
