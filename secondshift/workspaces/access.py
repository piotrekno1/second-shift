"""Who may do what in a workspace.

Access comes only from WorkspaceMembership. Each request works in one
workspace. The dashboard names it in the WORKSPACE_HEADER, so each browser tab
keeps its own. A link the browser opens itself, like a download, names it in
the WORKSPACE_PARAMETER instead. A request that names neither works in the
person's most recently used workspace, or else the first one they joined.
Every check names an Action, and POLICY says which role it needs.

A request signed with an API token works in the token's workspace. It can
take only the actions its scope lists in TOKEN_ACTIONS, and only while its
creator's role still allows them.
"""

from datetime import timedelta
from enum import StrEnum

from django.db.models import QuerySet
from django.http import HttpRequest
from django.utils import timezone

from secondshift.workspaces.dao import (
    has_several_workspaces,
    last_used_membership,
    membership_by_slug,
    membership_in,
    memberships_for_user,
    touch_membership,
)
from secondshift.workspaces.models import ApiToken, Workspace, WorkspaceMembership

Role = WorkspaceMembership.Role

# Higher roles can do everything lower roles can.
ROLE_RANK = {Role.MEMBER: 1, Role.ADMIN: 2, Role.OWNER: 3}
# The workspace slug each dashboard request sends.
WORKSPACE_HEADER = "X-SecondShift-Workspace"
# The same in the URL, as ?workspace=<slug>, for links the browser opens itself.
WORKSPACE_PARAMETER = "workspace"
# How often a workspace's last use is written, at most.
LAST_USE_PRECISION = timedelta(minutes=1)
# The resolved membership is kept on the request under this name.
MEMBERSHIP_ATTRIBUTE = "secondshift_membership"
# The API token that signed the request, if any, is kept under this name.
API_TOKEN_ATTRIBUTE = "secondshift_api_token"


class Action(StrEnum):
    """Each value finishes the sentence "Only ... can"."""

    # Owners: credentials, approvals and the host's files.
    ADD_GITHUB_REPOSITORIES = "add GitHub repositories"
    ADD_LOCAL_REPOSITORIES = "add local repositories"
    VIEW_LOCAL_PATHS = "see local repository paths"
    ADD_CONNECTIONS = "add connections"
    ADD_MCP_CONNECTIONS = "add MCP connections"
    ADD_API_CONNECTIONS = "add API connections"
    ADD_MODEL_PROVIDERS = "add model providers"
    EDIT_CONNECTIONS = "edit connections"
    EDIT_MODEL_PROVIDERS = "edit model providers"
    DISCONNECT_CONNECTIONS = "disconnect connections"
    DELETE_CONNECTIONS = "delete connections"
    TEST_CONNECTIONS = "test connections"
    REVIEW_CAPABILITIES = "review capabilities"
    ALLOW_GITHUB_WRITES = "let jobs write to GitHub"
    INVITE_PEOPLE = "invite people"
    MANAGE_MEMBERS = "change roles or remove people"
    # Admins: running the work that owners approved.
    RESYNC_REPOSITORIES = "resync repositories"
    CHANGE_REPOSITORY_STATE = "change repository state"
    REMOVE_REPOSITORIES = "remove repositories"
    ENABLE_JOBS = "pause or resume jobs"
    RUN_JOBS = "run jobs"
    CHANGE_RUN_LIMITS = "change run limits"
    MANAGE_TRIGGERS = "manage job triggers"


ADMIN_ACTIONS = {
    Action.RESYNC_REPOSITORIES,
    Action.CHANGE_REPOSITORY_STATE,
    Action.REMOVE_REPOSITORIES,
    Action.ENABLE_JOBS,
    Action.RUN_JOBS,
    Action.CHANGE_RUN_LIMITS,
    Action.MANAGE_TRIGGERS,
}
# The lowest role allowed to take each action. Members can only view.
POLICY = {
    action: Role.ADMIN if action in ADMIN_ACTIONS else Role.OWNER for action in Action
}


# What each API token scope may change. Reading needs no action. Owner
# actions are never listed, so no token can grant access or touch credentials.
TOKEN_ACTIONS = {
    ApiToken.Scope.READ: frozenset[Action](),
    ApiToken.Scope.RUN: frozenset({Action.RUN_JOBS, Action.RESYNC_REPOSITORIES}),
}


class AccessDenied(Exception):
    pass


class WorkspaceNotFound(Exception):
    """The request named a workspace the person does not belong to."""


def role_allows(role: str | None, action: Action) -> bool:
    if role is None:
        return False
    return ROLE_RANK[Role(role)] >= ROLE_RANK[POLICY[action]]


def is_operator(request: HttpRequest) -> bool:
    """Staff run the server. Only they are shown its environment variables."""
    return bool(getattr(request.user, "is_staff", False))


def administers_server(request: HttpRequest) -> bool:
    """Staff, or the owner of the only workspace, who needs no staff account."""
    return is_operator(request) or (
        current_role(request) == Role.OWNER and not has_several_workspaces()
    )


def denial_message(action: Action) -> str:
    if POLICY[action] == Role.OWNER:
        return f"Only workspace owners can {action}."
    return f"Only workspace owners and admins can {action}."


def user_memberships(request: HttpRequest) -> QuerySet[WorkspaceMembership]:
    """The signed-in person's memberships, the first one joined first."""
    return memberships_for_user(request.user.pk)


def request_token(request: HttpRequest) -> ApiToken | None:
    return getattr(request, API_TOKEN_ATTRIBUTE, None)


def named_workspace(request: HttpRequest) -> str | None:
    """The slug the request names, from the header or else the URL."""
    slug = request.headers.get(WORKSPACE_HEADER) or request.GET.get(WORKSPACE_PARAMETER)
    return slug or None


def current_membership(request: HttpRequest) -> WorkspaceMembership | None:
    """The membership the request works in. Raises WorkspaceNotFound when it
    names a workspace the person is not in, rather than using another one."""
    if hasattr(request, MEMBERSHIP_ATTRIBUTE):
        return getattr(request, MEMBERSHIP_ATTRIBUTE)
    membership = None
    token = request_token(request)
    named = named_workspace(request)
    if token is not None:
        # A token works only in its own workspace.
        membership = membership_in(request.user.pk, token.workspace_id)
        if named is not None and (
            membership is None or membership.workspace.slug != named
        ):
            raise AccessDenied("This API token works only in its own workspace.")
    elif request.user.is_authenticated:
        if named is None:
            membership = last_used_membership(request.user.pk)
        else:
            membership = membership_by_slug(request.user.pk, named)
            if membership is None:
                raise WorkspaceNotFound(named)
            now = timezone.now()
            touch_membership(membership.pk, now, now - LAST_USE_PRECISION)
    setattr(request, MEMBERSHIP_ATTRIBUTE, membership)
    return membership


def current_workspace(request: HttpRequest) -> Workspace | None:
    membership = current_membership(request)
    return membership.workspace if membership else None


def current_role(request: HttpRequest) -> str | None:
    membership = current_membership(request)
    return membership.role if membership else None


def token_allows(request: HttpRequest, action: Action) -> bool:
    """True without a token. With one, whether its scope lists the action."""
    token = request_token(request)
    return token is None or action in TOKEN_ACTIONS[ApiToken.Scope(token.scope)]


def allows(request: HttpRequest, action: Action) -> bool:
    return token_allows(request, action) and role_allows(current_role(request), action)


def permitted_actions(request: HttpRequest) -> list[Action]:
    return [action for action in Action if allows(request, action)]


def require(request: HttpRequest, action: Action) -> Workspace:
    """The current workspace, when the person's role allows the action."""
    membership = current_membership(request)
    if membership is None or not allows(request, action):
        if not token_allows(request, action):
            raise AccessDenied(f"This API token cannot {action}.")
        raise AccessDenied(denial_message(action))
    return membership.workspace


def select_workspace(
    request: HttpRequest, workspace_id: int
) -> WorkspaceMembership | None:
    """Work in another of the person's workspaces for the rest of this request,
    and open it next time. None when not a member."""
    membership = membership_in(request.user.pk, workspace_id)
    if membership is None:
        return None
    touch_membership(membership.pk, timezone.now(), None)
    setattr(request, MEMBERSHIP_ATTRIBUTE, membership)
    return membership
