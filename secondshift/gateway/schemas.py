from ninja import Schema

from secondshift.gateway.pricing import CeilingKind, CeilingLimit


class SpendCeilingSchema(Schema):
    """The most one run can spend, known before it starts."""

    kind: CeilingKind
    model: str
    token_budget: int
    # None unless the model has a known price.
    max_usd: float | None
    limited_by: CeilingLimit | None
    input_usd_per_million: float | None
    output_usd_per_million: float | None
    # The subscription login's name. Empty for a model provider.
    login: str
