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
    # Whether the limits stop a run partway. False for Codex, which reports
    # its usage only once it finishes.
    enforced: bool
    # The subscription login's name. Empty for a model provider.
    login: str


class SpendEstimateSchema(Schema):
    """The typical and the highest of a job's recent runs, priced now."""

    runs: int
    model: str
    typical_tokens: int
    highest_tokens: int
    # None when the model has no known price.
    typical_usd: float | None
    highest_usd: float | None
