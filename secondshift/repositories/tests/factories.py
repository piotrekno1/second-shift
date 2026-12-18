from typing import Any

from secondshift.repositories.models import Repository
from secondshift.workspaces.models import Workspace
from secondshift.workspaces.tests.factories import make_workspace


def make_repository(
    workspace: Workspace | None = None,
    full_name: str = "example/project",
    **fields: Any,
) -> Repository:
    """A repository row. Without a workspace, a new one named Test."""
    return Repository.objects.create(
        workspace=workspace or make_workspace(), full_name=full_name, **fields
    )
