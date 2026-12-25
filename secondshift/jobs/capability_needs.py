from dataclasses import dataclass, field
from typing import Literal

from secondshift.connections.access import Access
from secondshift.connections.dao import connections_by_binding
from secondshift.connections.external import EXTERNAL_KINDS, external_access
from secondshift.connections.models import Connection
from secondshift.jobs.dao import workspace_requests
from secondshift.jobs.models import CapabilityRequest, JobGrant
from secondshift.repositories.github.scope import repository_ref
from secondshift.repositories.models import Repository
from secondshift.workspaces.models import Workspace

NeedStatus = Literal["missing", "unavailable", "needs_approval", "ready"]
# A job's binding can also be denied. A skill that is not a job yet has no grants.
CapabilityNeedStatus = NeedStatus | Literal["denied"]
STATUS_ORDER: dict[str, int] = {
    "missing": 0,
    "unavailable": 1,
    "needs_approval": 2,
    "denied": 3,
    "ready": 4,
}
KIND_NAMES: dict[str, str] = {
    Connection.Kind.SOURCE: "a repository source",
    Connection.Kind.MCP: "an MCP server",
    Connection.Kind.API: "an HTTP API",
    Connection.Kind.NOTIFICATION: "a notification webhook",
    Connection.Kind.MODEL: "a model provider",
}


@dataclass
class NeedJob:
    job_id: int
    job_name: str
    repository: str
    capability_id: int
    required: bool
    grant_status: str
    requested_tools: list[str]
    access: Access | None = None


@dataclass
class CapabilityNeed:
    binding: str
    kind: str
    required: bool
    requested_tools: list[str]
    status: CapabilityNeedStatus
    detail: str
    connection: Connection | None
    jobs: list[NeedJob] = field(default_factory=list)


def join_names(names: list[str]) -> str:
    """Such as "a", "a and b", or "a, b and c"."""
    if len(names) < 3:
        return " and ".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


def connection_problem(
    kind: str,
    connection: Connection | None,
    requested_tools: set[str],
    repositories: list[Repository],
) -> tuple[NeedStatus, str] | None:
    """Why a binding cannot be used yet, before anyone approves it."""
    if connection is None:
        return "missing", "No workspace connection uses this binding yet."
    if connection.kind != kind:
        return (
            "unavailable",
            f"The manifest asks for {KIND_NAMES[kind]} named "
            f"{connection.binding_key}, but {connection.display_name} already uses "
            f"that name and is {KIND_NAMES[connection.kind]}. Use another name in "
            "the manifest, or replace the connection.",
        )
    if (status := connection.current_status) != Connection.Status.CONNECTED:
        return (
            "unavailable",
            f"The connection is {Connection.Status(status).label.lower()}.",
        )
    if kind in EXTERNAL_KINDS:
        refused = {}
        for repository in repositories:
            access = external_access(connection, repository_ref(repository))
            if access and not access.ok:
                refused.setdefault(access.text, set()).add(repository.display_name)
        if refused:
            # Name the repositories, since the need covers jobs in several.
            text, names = next(iter(refused.items()))
            return (
                "unavailable",
                f"Jobs in {join_names(sorted(names))} can't use it. {text}",
            )
    missing_tools = requested_tools - set(connection.available_tools)
    if missing_tools:
        return (
            "unavailable",
            "The connection does not provide: " + ", ".join(sorted(missing_tools)),
        )
    return None


def need_status(
    kind: str,
    connection: Connection | None,
    requests: list[CapabilityRequest],
    requested_tools: set[str],
) -> tuple[CapabilityNeedStatus, str]:
    problem = connection_problem(
        kind,
        connection,
        requested_tools,
        [request.job.repository for request in requests],
    )
    if problem:
        return problem
    unapproved = [
        request
        for request in requests
        if getattr(request, "grant", None) is None
        or request.grant.status == JobGrant.Status.PENDING
    ]
    if unapproved:
        return "needs_approval", "Connected. Approve it for the jobs that use it."
    denied = [
        request.job.name
        for request in requests
        if request.grant.status == JobGrant.Status.DENIED
    ]
    if len(denied) == len(requests):
        return "denied", "Connected. Denied for every job that asks for it."
    if denied:
        return "ready", f"Connected. Denied for {join_names(denied)}."
    return "ready", "Connected and approved for every job."


def capability_needs(workspace: Workspace) -> list[CapabilityNeed]:
    """Group every capability requested by active jobs by its logical binding."""
    requests = workspace_requests(workspace)
    connections = connections_by_binding(workspace.pk)
    grouped: dict[tuple[str, str], list[CapabilityRequest]] = {}
    for request in requests:
        grouped.setdefault((request.binding, request.kind), []).append(request)

    needs: list[CapabilityNeed] = []
    for (binding, kind), items in grouped.items():
        connection = connections.get(binding)
        requested_tools = {tool for item in items for tool in item.requested_tools}
        status, detail = need_status(kind, connection, items, requested_tools)
        needs.append(
            CapabilityNeed(
                binding=binding,
                kind=kind,
                required=any(item.required for item in items),
                requested_tools=sorted(requested_tools),
                status=status,
                detail=detail,
                connection=connection,
                jobs=[
                    NeedJob(
                        job_id=item.job_id,
                        job_name=item.job.name,
                        repository=item.job.repository.display_name,
                        access=(
                            external_access(
                                connection, repository_ref(item.job.repository)
                            )
                            if connection and connection.kind == kind
                            else None
                        ),
                        capability_id=item.pk,
                        required=item.required,
                        requested_tools=sorted(item.requested_tools),
                        grant_status=(
                            item.grant.status
                            if getattr(item, "grant", None)
                            else "unconfigured"
                        ),
                    )
                    for item in items
                ],
            )
        )
    needs.sort(
        key=lambda need: (STATUS_ORDER[need.status], not need.required, need.binding)
    )
    return needs
