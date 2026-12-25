"""Queries and writes on gateway tokens and model usage."""

from collections.abc import Collection
from datetime import datetime
from decimal import Decimal
from typing import Any, NamedTuple

from asgiref.sync import sync_to_async
from django.db import connection as database
from django.db import transaction
from django.db.models import Count, F, Max, OuterRef, Q, QuerySet, Subquery, Sum
from django.db.models.functions import TruncDate
from django.utils import timezone

from secondshift.connections.models import Connection
from secondshift.gateway.models import ModelUsage, RunToken


class RequestTokens(NamedTuple):
    input_tokens: int
    output_tokens: int
    cache_read_tokens: int
    cache_write_tokens: int


class RecordedRequest(NamedTuple):
    connection_id: int | None
    model: str
    # What it cost when it ran. None with no known price.
    cost_usd: Decimal | None
    # An agent's total for the run, not one request.
    whole_run: bool
    tokens: RequestTokens


def create_run_token(
    run_id: int,
    connection: Connection,
    token_hash: str,
    expires_at: datetime,
    budget_tokens: int,
    budget_cents: int | None,
) -> RunToken:
    """Store a run's gateway token by its hash."""
    return RunToken.objects.create(
        run_id=run_id,
        connection=connection,
        token_hash=token_hash,
        expires_at=expires_at,
        budget_tokens=budget_tokens,
        budget_cents=budget_cents,
    )


def revoke_run_tokens(run_id: int) -> int:
    """Revoke the run's tokens that are still live. Returns how many."""
    return RunToken.objects.filter(run_id=run_id, revoked_at__isnull=True).update(
        revoked_at=timezone.now()
    )


def active_tokens(token_hash: str) -> QuerySet[RunToken]:
    """Live tokens with this hash, for a connected model, with their run's
    usage so far.

    A run's tokens are revoked when it finishes, in the same transaction. A
    run also gets a new token for each model request, so the totals count
    every token the run has had, revoked ones included.
    """
    return (
        RunToken.objects.select_related(
            "connection", "run__job", "run__task__repository"
        )
        .filter(
            token_hash=token_hash,
            revoked_at__isnull=True,
            expires_at__gt=timezone.now(),
            connection__status=Connection.Status.CONNECTED,
            connection__kind=Connection.Kind.MODEL,
        )
        .annotate(
            run_used_tokens=run_total("used_tokens"),
            run_spent_usd=run_total("spent_usd"),
        )
    )


def run_total(field: str) -> Subquery:
    """The sum of one counter over every token of the outer token's run."""
    return Subquery(
        RunToken.objects.filter(run_id=OuterRef("run_id"))
        .order_by()
        .values("run_id")
        .annotate(total=Sum(field))
        .values("total")
    )


def active_token(token_hash: str) -> RunToken | None:
    return active_tokens(token_hash).first()


async def aactive_token(token_hash: str) -> RunToken | None:
    return await active_tokens(token_hash).afirst()


def record_model_usage(
    run_token: RunToken,
    provider: str,
    model: str,
    status_code: int,
    tokens: dict[str, int],
    cost_usd: Decimal | None,
    budget_tokens: int,
) -> ModelUsage:
    """Record one model request and count it on the token, toward its run's budgets.

    The writes commit together, so a failure between them cannot leave a
    usage row the budgets never counted. `tokens` holds input_tokens,
    output_tokens, cache_read_tokens and cache_write_tokens.
    """
    with transaction.atomic():
        usage = ModelUsage.objects.create(
            run_id=run_token.run_id,
            connection_id=run_token.connection_id,
            provider=provider,
            model=model,
            status_code=status_code,
            cost_usd=cost_usd,
            **tokens,
        )
        counted: dict[str, Any] = {}
        if budget_tokens:
            counted["used_tokens"] = F("used_tokens") + budget_tokens
        if cost_usd:
            counted["spent_usd"] = F("spent_usd") + cost_usd
        if counted:
            RunToken.objects.filter(pk=run_token.pk).update(**counted)
    return usage


def record_agent_usage(
    run_id: int,
    connection_id: int,
    provider: str,
    model: str,
    tokens: dict[str, int],
    cost_usd: Decimal | None,
) -> None:
    """Record what Claude Code or Codex used on an API key, as one row for the
    whole run. A step repeated after a crash records nothing more."""
    ModelUsage.objects.get_or_create(
        run_id=run_id,
        defaults={
            "connection_id": connection_id,
            "provider": provider,
            "model": model,
            "status_code": 200,
            "cost_usd": cost_usd,
            "whole_run": True,
            **tokens,
        },
    )


arecord_model_usage = sync_to_async(record_model_usage)


def usage_by_connection(
    workspace_id: int, since: datetime
) -> dict[int, dict[str, Any]]:
    """Per connection: runs, spend and unpriced requests since then, and last use."""
    recent = Q(created_at__gte=since)
    return {
        row["connection_id"]: row
        for row in ModelUsage.objects.filter(connection__workspace_id=workspace_id)
        .values("connection_id")
        .annotate(
            runs=Count("run_id", distinct=True, filter=recent),
            spend=Sum("cost_usd", filter=recent),
            unpriced=Count("pk", filter=recent & Q(cost_usd__isnull=True)),
            last=Max("created_at"),
        )
        .order_by()
    }


def spend_totals(runs: Q, start: datetime, previous_start: datetime) -> dict[str, Any]:
    """Spend since `start`, spend in the window before it, and unpriced requests.

    `runs` picks the usage by its run, with lookups that start at `run__`.
    """
    return ModelUsage.objects.filter(runs, created_at__gte=previous_start).aggregate(
        spend=Sum("cost_usd", filter=Q(created_at__gte=start)),
        previous=Sum("cost_usd", filter=Q(created_at__lt=start)),
        unpriced=Count("pk", filter=Q(created_at__gte=start, cost_usd__isnull=True)),
    )


def workspace_usage(
    workspace_id: int,
    since: datetime,
    repository_id: int | None = None,
    job_id: int | None = None,
) -> QuerySet[ModelUsage]:
    """The workspace's model requests since then, for one repository or job."""
    usage = ModelUsage.objects.filter(
        run__task__repository__workspace_id=workspace_id, created_at__gte=since
    )
    if repository_id is not None:
        usage = usage.filter(run__task__repository_id=repository_id)
    if job_id is not None:
        usage = usage.filter(run__job_id=job_id)
    return usage


def spend_per_run_job(
    workspace_id: int,
    since: datetime,
    repository_id: int | None = None,
    job_id: int | None = None,
) -> list[dict[str, Any]]:
    """Per job, with None for ad hoc tasks: spend, runs on the gateway, and
    runs with requests that had no known price, since then."""
    return list(
        workspace_usage(workspace_id, since, repository_id, job_id)
        .values("run__job_id")
        .annotate(
            spend=Sum("cost_usd"),
            runs=Count("run_id", distinct=True),
            unpriced_runs=Count(
                "run_id", distinct=True, filter=Q(cost_usd__isnull=True)
            ),
        )
        .order_by()
    )


def spend_per_model(
    workspace_id: int,
    since: datetime,
    repository_id: int | None = None,
    job_id: int | None = None,
) -> list[dict[str, Any]]:
    """Per connection and model since then: spend, runs, gateway requests and
    usage with no known price. A removed connection's id is None."""
    return list(
        workspace_usage(workspace_id, since, repository_id, job_id)
        .values("connection_id", "connection__display_name", "model")
        .annotate(
            spend=Sum("cost_usd"),
            runs=Count("run_id", distinct=True),
            requests=Count("pk", filter=Q(whole_run=False)),
            unpriced=Count("pk", filter=Q(cost_usd__isnull=True)),
        )
        .order_by()
    )


def spend_per_day(
    workspace_id: int,
    since: datetime,
    repository_id: int | None = None,
    job_id: int | None = None,
) -> list[dict[str, Any]]:
    """Spend per local day since then, as rows of day and spend. Days with
    no requests have no row."""
    return list(
        workspace_usage(workspace_id, since, repository_id, job_id)
        .annotate(day=TruncDate("created_at"))
        .values("day")
        .annotate(spend=Sum("cost_usd"))
        .order_by()
    )


def release_connection() -> None:
    """Give this thread's database connection back, or close it without a pool.

    Skipped inside a transaction, which must keep its connection.
    """
    if not database.in_atomic_block:
        database.close()


arelease_connection = sync_to_async(release_connection)


def recent_requests(
    job_ids: Collection[int], statuses: Collection[str], runs: int
) -> dict[int, dict[int, list[RecordedRequest]]]:
    """Each request in each job's newest runs that used the gateway and ended
    in one of these statuses: by job, then by run, newest run first."""
    newest: dict[int, list[int]] = {}
    pairs = (
        ModelUsage.objects.filter(run__job_id__in=job_ids, run__status__in=statuses)
        .values_list("run__job_id", "run_id")
        .distinct()
        .order_by("-run_id")
    )
    for job_id, run_id in pairs:
        chosen = newest.setdefault(job_id, [])
        if len(chosen) < runs:
            chosen.append(run_id)
    usage: dict[int, dict[int, list[RecordedRequest]]] = {
        job_id: {run_id: [] for run_id in run_ids} for job_id, run_ids in newest.items()
    }
    rows = ModelUsage.objects.filter(
        run_id__in=[run_id for run_ids in newest.values() for run_id in run_ids]
    ).values_list(
        "run__job_id",
        "run_id",
        "connection_id",
        "model",
        "cost_usd",
        "whole_run",
        "input_tokens",
        "output_tokens",
        "cache_read_tokens",
        "cache_write_tokens",
    )
    for (
        job_id,
        run_id,
        connection_id,
        model,
        cost,
        whole_run,
        *tokens,
    ) in rows.order_by():
        usage[job_id][run_id].append(
            RecordedRequest(
                connection_id, model, cost, whole_run, RequestTokens(*tokens)
            )
        )
    return usage
