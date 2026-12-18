from secondshift.gateway.pricing import SpendCeiling
from secondshift.gateway.schemas import SpendCeilingSchema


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
        login=ceiling.login,
    )
