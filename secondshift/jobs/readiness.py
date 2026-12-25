"""Why a job cannot run yet, in plain words."""

from collections.abc import Iterable

from secondshift.fleet.environments import EnvironmentOffer, environment_offer
from secondshift.jobs.execution_plan import ExecutionPlan, PlanReason
from secondshift.jobs.models import Job
from secondshift.jobs.planner import build_execution_plan, workspace_planning
from secondshift.repositories.models import Repository
from secondshift.runner_protocol.environments import environment_variable
from secondshift.workspaces.models import Workspace

MISMATCH = "is approved for a connection that does not match"
REASON_TEXT = {
    PlanReason.NO_GRANT: "waits for an owner's approval",
    PlanReason.GRANT_PENDING: "waits for an owner's approval",
    PlanReason.GRANT_DENIED: "was denied by an owner",
    PlanReason.CONNECTION_MISSING: "has no approved connection",
    PlanReason.CONNECTION_EXPIRED: "uses a connection whose sign-in expired",
    PlanReason.CONNECTION_REVOKED: "uses a connection that was disconnected",
    PlanReason.CONNECTION_WORKSPACE_MISMATCH: MISMATCH,
    PlanReason.CONNECTION_KIND_MISMATCH: MISMATCH,
    PlanReason.CONNECTION_BINDING_MISMATCH: MISMATCH,
    PlanReason.TOOLS_NOT_GRANTED: "requests tools the owner did not approve",
    PlanReason.TOOLS_UNAVAILABLE: "requests tools the connection does not offer",
    PlanReason.TOOL_RULES_BROKEN: (
        "has tool restrictions that no longer fit the connection"
    ),
}
OTHER_REASON = "cannot reach what the job needs through its connection"


def environment_problem(name: str) -> str:
    """Why a job naming an environment the server lacks cannot run."""
    return (
        f"This server has no {name} environment. The server admin adds it by "
        f"setting {environment_variable(name)} to an image in a runner's "
        "runner.env and restarting that runner, or the job can name another "
        "environment in .secondshift.yaml."
    )


def execution_problems(
    repository: Repository,
    plan: ExecutionPlan,
    environments: EnvironmentOffer | None = None,
) -> list[str]:
    """`environments` is shared by every job in a list."""
    problems = []
    environments = environments or environment_offer()
    if not repository.accepts_runs:
        problems.append("The repository is disabled.")
    if not plan.execution.ready:
        problems.append(plan.execution.problem)
    if environments.missing(plan.runner.environment):
        problems.append(environment_problem(plan.runner.environment))
    for capability in plan.capabilities:
        if not capability.required or capability.authorized:
            continue
        texts = dict.fromkeys(
            REASON_TEXT.get(reason, OTHER_REASON) for reason in capability.reasons
        )
        problems.append(f"{capability.binding} {' and '.join(texts)}.")
    return problems


def readiness_problems(job: Job) -> list[str]:
    """Empty when Run now would start the job."""
    return execution_problems(job.repository, build_execution_plan(job))


def listed_readiness_problems(
    workspace: Workspace, jobs: Iterable[Job]
) -> list[tuple[Job, list[str]]]:
    """readiness_problems for each of the workspace's listed jobs.

    The jobs come with their requests, grants and connections prefetched.
    What every job shares is resolved once for the whole list.
    """
    shared = workspace_planning(workspace)
    return [
        (
            job,
            execution_problems(
                job.repository,
                build_execution_plan(
                    job,
                    workspace=workspace,
                    requests=job.capability_requests.all(),
                    shared=shared,
                ),
                shared.environments,
            ),
        )
        for job in jobs
    ]
