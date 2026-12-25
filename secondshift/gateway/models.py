from decimal import Decimal

from django.db import models

from secondshift.connections.models import Connection


class RunToken(models.Model):
    """A per-run credential for the model gateway. Only its SHA-256 is stored."""

    run = models.ForeignKey("runs.Run", on_delete=models.CASCADE, related_name="tokens")
    connection = models.ForeignKey(
        Connection,
        on_delete=models.CASCADE,
        related_name="run_tokens",
    )
    token_hash = models.CharField(max_length=64, unique=True)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    budget_tokens = models.PositiveBigIntegerField()
    used_tokens = models.PositiveBigIntegerField(default=0)
    # The run's spend cap in US cents, or None for no cap.
    budget_cents = models.PositiveIntegerField(null=True, blank=True)
    # What priced requests have cost so far, in USD at list price.
    spent_usd = models.DecimalField(max_digits=14, decimal_places=8, default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Run {self.run_id} gateway token"

    # The run's usage across all of its tokens, from dao.active_tokens. Each
    # model request gets a new token, so the budgets are checked against these,
    # never against one token's counters.
    run_used_tokens: int
    run_spent_usd: Decimal

    @property
    def token_budget_reached(self) -> bool:
        return self.run_used_tokens >= self.budget_tokens

    @property
    def spend_cap_reached(self) -> bool:
        return (
            self.budget_cents is not None
            and self.run_spent_usd * 100 >= self.budget_cents
        )


class ModelUsage(models.Model):
    """What was called and what it cost in tokens: one gateway request, or a
    whole run of Claude Code or Codex on an API key."""

    run = models.ForeignKey(
        "runs.Run", on_delete=models.CASCADE, related_name="model_usage"
    )
    connection = models.ForeignKey(
        Connection,
        on_delete=models.SET_NULL,
        related_name="model_usage",
        null=True,
    )
    provider = models.CharField(max_length=24)
    model = models.CharField(max_length=200)
    status_code = models.PositiveSmallIntegerField()
    input_tokens = models.PositiveBigIntegerField(default=0)
    output_tokens = models.PositiveBigIntegerField(default=0)
    cache_read_tokens = models.PositiveBigIntegerField(default=0)
    cache_write_tokens = models.PositiveBigIntegerField(default=0)
    # USD at list price. Null when the model has no known price.
    cost_usd = models.DecimalField(
        max_digits=14, decimal_places=8, null=True, blank=True
    )
    # The CLI reported the run's total, so the number of requests is unknown.
    whole_run = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["created_at"], name="gateway_usage_created_at_idx")
        ]
        constraints = [
            # Two attempts at one run must not charge it twice.
            models.UniqueConstraint(
                fields=["run"],
                condition=models.Q(whole_run=True),
                name="gateway_usage_one_whole_run",
            )
        ]

    def __str__(self) -> str:
        return f"Run {self.run_id}: {self.model} ({self.status_code})"
