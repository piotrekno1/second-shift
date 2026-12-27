"""Queries and writes on jobs, capability requests and grants."""

from collections.abc import Collection, Iterable
from datetime import datetime
from typing import Any

from django.db.models import Count, F, QuerySet

from secondshift.connections.models import Connection
from secondshift.jobs.manifest import TriggerKind
from secondshift.jobs.models import CapabilityRequest, Job, JobGrant
from secondshift.repositories.models import Repository
from secondshift.workspaces.models import Workspace

# Fields a grant review changes. Bulk updates save only these.
GRANT_REVIEW_FIELDS = [
    "connection",
    "status",
    "allowed_tools",
    "reviewed_by",
    "reviewed_at",
    "updated_at",
]


# Jobs


def create_job(**fields: Any) -> Job:
    return Job.objects.create(**fields)


def create_jobs(jobs: list[Job]) -> None:
    Job.objects.bulk_create(jobs)


def active_jobs(
    workspace_id: int, repository_id: int | None = None, enabled: bool | None = None
) -> QuerySet[Job]:
    """The workspace's jobs whose repository was not removed, with the repository."""
    jobs = Job.objects.filter(
        workspace_id=workspace_id, repository__removed_at__isnull=True
    ).select_related("repository")
    if repository_id is not None:
        jobs = jobs.filter(repository_id=repository_id)
    if enabled is not None:
        jobs = jobs.filter(enabled=enabled)
    return jobs


def current_jobs(
    workspace_id: int, repository_id: int | None = None, job_id: int | None = None
) -> QuerySet[Job]:
    """active_jobs without the jobs their repository's configuration removed."""
    jobs = active_jobs(workspace_id, repository_id).filter(removed_at__isnull=True)
    return jobs if job_id is None else jobs.filter(pk=job_id)


def active_jobs_with_grants(
    workspace_id: int, repository_id: int | None = None, enabled: bool | None = None
) -> QuerySet[Job]:
    """active_jobs with each capability request's grant and connection.

    Lists never return the skill preview, so it stays in the database.
    """
    return (
        active_jobs(workspace_id, repository_id, enabled)
        .defer("skill_text")
        .prefetch_related("capability_requests__grant__connection")
    )


def repository_job_count(repository_id: int) -> int:
    """How many jobs the repository's manifest still has."""
    return Job.objects.filter(
        repository_id=repository_id, removed_at__isnull=True
    ).count()


def enabled_job_count(workspace_id: int) -> int:
    return active_jobs(workspace_id, enabled=True).count()


def find_active_job(workspace: Workspace | None, job_id: int) -> Job | None:
    """The job, with its repository, workspace, requests, grants and connections."""
    return (
        Job.objects.select_related("repository", "workspace")
        .prefetch_related("capability_requests__grant__connection")
        .filter(pk=job_id, workspace=workspace, repository__removed_at__isnull=True)
        .first()
    )


def jobs_by_id(job_ids: Iterable[int]) -> dict[int, Job]:
    """The jobs with these ids, with their repositories."""
    return Job.objects.select_related("repository").in_bulk(list(job_ids))


def schedulable_jobs() -> QuerySet[Job]:
    """Enabled jobs with a schedule in enabled repositories, oldest first."""
    return (
        Job.objects.filter(enabled=True, repository__enabled=True)
        .exclude(cron="")
        .order_by("pk")
    )


def active_pull_request_jobs(**repository: Any) -> list[Job]:
    """The active jobs that review pull requests, with their GitHub repository.

    `repository` narrows them, with lookups that start at `repository__`.
    """
    jobs = Job.objects.filter(
        enabled=True,
        removed_at__isnull=True,
        workspace_id=F("repository__workspace_id"),
        repository__source_type=Repository.SourceType.GITHUB,
        repository__removed_at__isnull=True,
        repository__enabled=True,
        repository__github_connection__provider=Connection.Provider.GITHUB,
        repository__github_connection__kind=Connection.Kind.SOURCE,
        repository__github_connection__status=Connection.Status.CONNECTED,
        repository__github_connection__workspace_id=F("repository__workspace_id"),
        **repository,
    ).select_related("repository__github_connection")
    # SQLite cannot search a JSON list.
    return [job for job in jobs if TriggerKind.GITHUB_PULL_REQUEST in job.triggers]


def pull_request_jobs(
    installation_id: int, repository_id: int, branch: str
) -> list[Job]:
    """The active jobs that ask for this repository's pull request events."""
    return active_pull_request_jobs(
        repository__external_id=str(repository_id),
        repository__default_branch=branch,
        repository__github_connection__auth_strategy=Connection.AuthStrategy.MANAGED,
        repository__github_connection__external_account_id=str(installation_id),
    )


def scheduled_job(job_id: int) -> Job | None:
    """Lock an eligible job for the current transaction and load its repository."""
    return (
        schedulable_jobs()
        .filter(pk=job_id)
        .select_related("repository")
        .select_for_update(of=("self",))
        .first()
    )


def save_catch_up(job: Job, missed: datetime | None) -> None:
    """Remember the scheduled time to make up for, or None once it is done."""
    job.catch_up_for = missed
    job.save(update_fields=["catch_up_for"])


def jobs_to_catch_up() -> list[int]:
    """Scheduled jobs that missed a run, the longest wait first."""
    missed = schedulable_jobs().filter(catch_up_for__isnull=False)
    return list(missed.order_by("catch_up_for", "pk").values_list("pk", flat=True))


def forget_unscheduled_catch_ups() -> None:
    """Drop the catch-up of each job that no longer runs on a schedule."""
    Job.objects.filter(catch_up_for__isnull=False).exclude(
        pk__in=schedulable_jobs().order_by().values("pk")
    ).update(catch_up_for=None)


def save_next_runs(jobs: list[Job]) -> None:
    Job.objects.bulk_update(jobs, ["next_run_at"])


def lock_job(job: Job) -> None:
    """Lock the job for this transaction, so two starts wait for each other."""
    Job.objects.select_for_update().filter(pk=job.pk).first()


def retire_missing_jobs(
    repository: Repository, keys: Collection[str], now: datetime
) -> None:
    """Mark removed the repository's jobs that are not in keys, and stop them."""
    repository.jobs.exclude(key__in=keys).filter(removed_at__isnull=True).update(
        enabled=False, next_run_at=None, removed_at=now
    )


def enabled_repository_jobs(repository: Repository) -> list[Job]:
    return list(repository.jobs.filter(enabled=True))


def repository_jobs_with_grants(repository: Repository) -> QuerySet[Job]:
    """The repository's jobs without their skill previews."""
    return repository.jobs.defer("skill_text").prefetch_related(
        "capability_requests__grant"
    )


# Capability requests


def create_capability_requests(requests: list[CapabilityRequest]) -> None:
    CapabilityRequest.objects.bulk_create(requests)


def delete_capability_requests(request_ids: list[int]) -> None:
    CapabilityRequest.objects.filter(pk__in=request_ids).delete()


def repository_requests(repository: Repository) -> QuerySet[CapabilityRequest]:
    """Every request of the repository's jobs, with its grant."""
    return CapabilityRequest.objects.filter(job__repository=repository).select_related(
        "grant"
    )


def job_requests(job: Job) -> QuerySet[CapabilityRequest]:
    return CapabilityRequest.objects.filter(job=job)


def job_requests_with_grants(job: Job) -> QuerySet[CapabilityRequest]:
    """The job's requests with their grants and granted connections."""
    return job.capability_requests.select_related("grant__connection")


def find_request(
    repository: Repository, job_key: str, binding: str, kind: str
) -> CapabilityRequest | None:
    """The request of the repository's job for this binding, with its grant."""
    return (
        CapabilityRequest.objects.filter(
            job__repository=repository, job__key=job_key, binding=binding, kind=kind
        )
        .select_related("grant")
        .first()
    )


def workspace_requests(workspace: Workspace) -> QuerySet[CapabilityRequest]:
    """Requests of the workspace's active jobs, by binding then job name."""
    return (
        CapabilityRequest.objects.filter(
            job__workspace=workspace, job__repository__removed_at__isnull=True
        )
        .select_related("job__repository", "grant")
        .order_by("binding", "job__name")
    )


def active_requests() -> QuerySet[CapabilityRequest]:
    """Requests of jobs whose repository was not removed, with grant and job."""
    return CapabilityRequest.objects.filter(
        job__repository__removed_at__isnull=True
    ).select_related("grant", "job__repository")


def repository_active_requests(repository: Repository) -> list[CapabilityRequest]:
    return list(active_requests().filter(job__repository=repository))


def binding_active_requests(workspace_id: int, binding: str) -> list[CapabilityRequest]:
    """The workspace's active requests for this binding."""
    return list(
        active_requests().filter(job__workspace_id=workspace_id, binding=binding)
    )


# Grants


def create_grants(grants: list[JobGrant]) -> None:
    JobGrant.objects.bulk_create(grants)


def save_grant_reviews(grants: list[JobGrant]) -> None:
    JobGrant.objects.bulk_update(grants, GRANT_REVIEW_FIELDS)


def find_grant(request: CapabilityRequest) -> JobGrant | None:
    return JobGrant.objects.filter(capability_request=request).first()


def approved_tool_grant(
    job: Job, kind: str, binding: str, connection_id: int | None
) -> JobGrant | None:
    """The job's approved grant for this binding and connection, if any."""
    return (
        JobGrant.objects.select_related("connection", "capability_request")
        .filter(
            capability_request__job=job,
            capability_request__kind=kind,
            capability_request__binding=binding,
            connection_id=connection_id,
            status=JobGrant.Status.APPROVED,
        )
        .first()
    )


def approved_jobs_per_connection(workspace_id: int) -> dict[int, int]:
    """How many jobs each of the workspace's connections is approved for."""
    return {
        row["connection_id"]: row["jobs"]
        for row in JobGrant.objects.filter(
            connection__workspace_id=workspace_id, status=JobGrant.Status.APPROVED
        )
        .values("connection_id")
        .annotate(jobs=Count("capability_request__job", distinct=True))
        .order_by()
    }


def reopen_github_mcp_grants(repository: Repository) -> None:
    """Send the repository's approved GitHub MCP grants back for review."""
    JobGrant.objects.filter(
        capability_request__job__repository=repository,
        capability_request__kind=Connection.Kind.MCP,
        connection__provider=Connection.Provider.GITHUB,
        status=JobGrant.Status.APPROVED,
    ).update(status=JobGrant.Status.PENDING, reviewed_by=None, reviewed_at=None)


def release_connection_grants(connection: Connection) -> None:
    """Return the connection's grants to pending, without a connection."""
    connection.job_grants.update(
        connection=None,
        status=JobGrant.Status.PENDING,
        allowed_tools=[],
        reviewed_by=None,
        reviewed_at=None,
    )
