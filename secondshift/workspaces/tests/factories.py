from typing import Any

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractUser

from secondshift.workspaces.dao import create_workspace
from secondshift.workspaces.models import Workspace, WorkspaceMembership


def make_user(username: str = "owner", **fields: Any) -> AbstractUser:
    return get_user_model().objects.create_user(username=username, **fields)


def make_workspace(
    owner: AbstractUser | None = None, name: str = "Test", slug: str = "test"
) -> Workspace:
    """A workspace with this owner. Without one, a new user named owner."""
    return create_workspace(name=name, slug=slug, owner=owner or make_user())


def add_member(
    workspace: Workspace,
    person: AbstractUser,
    role: str = WorkspaceMembership.Role.MEMBER,
) -> WorkspaceMembership:
    return WorkspaceMembership.objects.create(
        workspace=workspace, user=person, role=role
    )
