"""The run limits of one job. See secondshift.workspaces.limits."""

from secondshift.connections.execution import ExecutionSelection
from secondshift.gateway.estimate import SpendEstimate, spend_estimate
from secondshift.gateway.pricing import CeilingKind, SpendCeiling, spend_ceiling
from secondshift.jobs.models import Job
from secondshift.runs.models import Run
from secondshift.workspaces.limits import (
    LimitView,
    RunLimit,
    capped,
    limit_views,
    workspace_value,
)
from secondshift.workspaces.models import Workspace


def job_value(job: Job, workspace: Workspace, limit: RunLimit) -> int:
    chosen = getattr(job, limit)
    if chosen is not None:
        return capped(limit, chosen)
    return workspace_value(workspace, limit)


def effective_limits(job: Job, workspace: Workspace) -> dict[str, int]:
    """The limits a run of this job in its workspace gets, for its execution plan."""
    return {str(limit): job_value(job, workspace, limit) for limit in RunLimit}


def job_spend_ceiling(
    job: Job, workspace: Workspace, execution: ExecutionSelection
) -> SpendCeiling | None:
    """The most the job's next run can spend, or None with nothing to run it."""
    budget = job_value(job, workspace, RunLimit.TOKEN_BUDGET)
    if execution.model is not None:
        return spend_ceiling(
            execution.model,
            execution.model.default_model,
            job_value(job, workspace, RunLimit.MAX_SPEND),
            budget,
        )
    if execution.connection is not None:
        return SpendCeiling(
            CeilingKind.SUBSCRIPTION,
            execution.connection.default_model,
            budget,
            login=execution.connection.display_name,
        )
    return None


def job_spend_estimate(job: Job, execution: ExecutionSelection) -> SpendEstimate | None:
    """What the job's next run is likely to cost, from its recent finished runs.

    None without a model provider. A subscription spends no dollars, and its
    runs leave no request records to price.
    """
    if execution.model is None:
        return None
    # A canceled run stopped early, so it would make runs look cheaper.
    finished = (Run.Status.SUCCEEDED, Run.Status.FAILED)
    return spend_estimate(
        job.pk, execution.model, execution.model.default_model, finished
    )


def job_limit_views(job: Job) -> list[LimitView]:
    return limit_views(job, lambda limit: workspace_value(job.workspace, limit))
