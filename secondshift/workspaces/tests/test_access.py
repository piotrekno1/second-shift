import json
import re
from datetime import timedelta
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractUser
from django.http import HttpRequest, HttpResponse
from django.test import Client, RequestFactory
from django.utils import timezone

from secondshift.jobs.models import Job
from secondshift.repositories.models import Repository
from secondshift.repositories.tests.factories import make_repository
from secondshift.workspaces.access import (
    ADMIN_ACTIONS,
    POLICY,
    WORKSPACE_HEADER,
    WORKSPACE_PARAMETER,
    AccessDenied,
    Action,
    Role,
    current_workspace,
    role_allows,
)
from secondshift.workspaces.dao import create_workspace
from secondshift.workspaces.models import Workspace, WorkspaceMembership
from secondshift.workspaces.tests.factories import make_user
from secondshift.workspaces.tokens import ApiTokenAuth, create_api_token


def post(
    client: Client,
    path: str,
    body: dict[str, object],
    headers: dict[str, str] | None = None,
    path_query: str = "",
) -> HttpResponse:
    return client.post(
        path + path_query,
        data=json.dumps(body),
        content_type="application/json",
        headers=headers,
    )


def job_in(workspace: Workspace) -> Job:
    repository = make_repository(
        workspace,
        f"local/{workspace.slug}",
        source_type=Repository.SourceType.LOCAL,
        local_path="/tmp/project",
        enabled=True,
    )
    return Job.objects.create(
        workspace=workspace,
        repository=repository,
        key="review",
        name="Review",
        skill_path=".agents/skills/review/SKILL.md",
        timezone="UTC",
    )


@pytest.fixture
def team(db: object) -> dict[str, object]:
    owner = make_user("owner")
    workspace = create_workspace("Team", "team", owner)
    people: dict[str, object] = {"workspace": workspace, "owner": owner}
    for role in (Role.ADMIN, Role.MEMBER):
        person = make_user(role)
        workspace.memberships.create(user=person, role=role)
        people[role] = person
    return people


def test_every_action_needs_a_role_and_members_can_only_view() -> None:
    assert set(POLICY) == set(Action)
    for action in Action:
        assert role_allows(Role.OWNER, action)
        assert role_allows(Role.ADMIN, action) is (action in ADMIN_ACTIONS)
        assert not role_allows(Role.MEMBER, action)
        assert not role_allows(None, action)


@pytest.mark.django_db
def test_me_reports_the_role_and_what_it_allows(
    client: Client, team: dict[str, object]
) -> None:
    client.force_login(team[Role.ADMIN])

    body = client.get("/api/me").json()

    assert body["workspace_slug"] == "team"
    assert body["role"] == "admin"
    assert set(body["permissions"]) == set(ADMIN_ACTIONS)


@pytest.mark.django_db
def test_admins_run_the_work_but_cannot_touch_credentials(
    client: Client, team: dict[str, object]
) -> None:
    client.force_login(team[Role.ADMIN])

    limits = post(client, "/api/settings/limits", {"max_turns": 10})
    webhook = post(
        client,
        "/api/connections/webhook",
        {"binding_key": "alerts", "url": "https://hooks.example.com/x"},
    )

    assert limits.status_code == 200
    assert limits.json()["can_edit_limits"] is True
    assert webhook.status_code == 403
    assert webhook.json()["detail"] == "Only workspace owners can add connections."


@pytest.mark.django_db
def test_objects_in_another_workspace_are_not_found(client: Client) -> None:
    person = make_user("person")
    create_workspace("Mine", "mine", person)
    theirs = job_in(create_workspace("Theirs", "theirs", make_user("stranger")))
    client.force_login(person)

    assert client.get(f"/api/jobs/{theirs.pk}").status_code == 404
    assert client.post(f"/api/jobs/{theirs.pk}/run").status_code == 404
    assert client.get(f"/api/repositories/{theirs.repository_id}").status_code == 404


def test_only_staff_are_offered_admin(client: Client, team: dict) -> None:
    owner = team["owner"]
    client.force_login(owner)
    assert client.get("/api/me").json()["can_use_admin"] is False

    owner.is_staff = True
    owner.save(update_fields=["is_staff"])

    assert client.get("/api/me").json()["can_use_admin"] is True


@pytest.mark.django_db
def test_a_person_without_a_workspace_can_do_nothing(client: Client) -> None:
    client.force_login(make_user("newcomer"))

    body = client.get("/api/me").json()

    assert body["workspace_slug"] is None
    assert body["role"] is None
    assert body["permissions"] == []
    assert body["can_use_admin"] is False
    assert client.get("/api/workspaces").json() == []
    assert post(client, "/api/settings/limits", {"max_turns": 5}).status_code == 403


@pytest.mark.django_db
def test_members_cannot_start_runs(client: Client, team: dict[str, object]) -> None:
    job = job_in(team["workspace"])  # type: ignore[arg-type]
    client.force_login(team[Role.MEMBER])

    response = client.post(f"/api/jobs/{job.pk}/run")

    assert response.status_code == 403
    assert response.json()["detail"] == (
        "Only workspace owners and admins can run jobs."
    )


@pytest.mark.django_db
def test_a_person_works_in_one_workspace_at_a_time(client: Client) -> None:
    person = make_user("person")
    first = create_workspace("First", "first", person)
    second = create_workspace("Second", "second", make_user("other"))
    second.memberships.create(user=person, role=Role.MEMBER)
    job_in(first)
    job_in(second)
    client.force_login(person)

    # The first workspace joined is the default.
    assert client.get("/api/me").json()["workspace_slug"] == "first"
    assert [repo["full_name"] for repo in client.get("/api/repositories").json()] == [
        "local/first"
    ]
    choices = client.get("/api/workspaces").json()
    assert [(item["slug"], item["role"], item["current"]) for item in choices] == [
        ("first", "owner", True),
        ("second", "member", False),
    ]

    chosen = post(client, "/api/workspaces/current", {"workspace_id": second.pk})

    assert chosen.status_code == 200
    assert (chosen.json()["slug"], chosen.json()["current"]) == ("second", True)
    me = client.get("/api/me").json()
    assert (me["workspace_slug"], me["role"], me["permissions"]) == (
        "second",
        "member",
        [],
    )
    assert [repo["full_name"] for repo in client.get("/api/repositories").json()] == [
        "local/second"
    ]
    # The role follows the workspace: the person owns First but not Second.
    assert post(client, "/api/settings/limits", {"max_turns": 5}).status_code == 403


@pytest.mark.django_db
def test_only_members_can_choose_a_workspace(client: Client) -> None:
    person = make_user("person")
    create_workspace("Mine", "mine", person)
    theirs = create_workspace("Theirs", "theirs", make_user("stranger"))
    client.force_login(person)

    response = post(client, "/api/workspaces/current", {"workspace_id": theirs.pk})

    assert response.status_code == 404
    assert client.get("/api/me").json()["workspace_slug"] == "mine"


@pytest.fixture
def two_workspaces(db: object) -> AbstractUser:
    """A person who owns First, joined first, and is a member of Second."""
    person = make_user("person")
    first = create_workspace("First", "first", person)
    second = create_workspace("Second", "second", make_user("other"))
    second.memberships.create(user=person, role=Role.MEMBER)
    job_in(first)
    job_in(second)
    return person


def repositories_in(client: Client, **headers: str) -> list[str]:
    response = client.get("/api/repositories", headers=headers)
    return [repository["full_name"] for repository in response.json()]


def test_each_request_works_in_the_workspace_it_names(
    client: Client, two_workspaces: AbstractUser
) -> None:
    client.force_login(two_workspaces)
    first = {WORKSPACE_HEADER: "first"}
    second = {WORKSPACE_HEADER: "second"}

    # Two tabs on one session, each in its own workspace.
    assert repositories_in(client, **second) == ["local/second"]
    assert repositories_in(client, **first) == ["local/first"]
    assert repositories_in(client, **second) == ["local/second"]
    me = client.get("/api/me", headers=second).json()
    assert (me["workspace_slug"], me["role"]) == ("second", "member")
    # The role follows the named workspace: the person owns First only.
    limits = {"max_turns": 5}
    assert post(client, "/api/settings/limits", limits, second).status_code == 403
    assert post(client, "/api/settings/limits", limits, first).status_code == 200
    # A link the browser opens itself names it in the URL.
    response = client.get("/api/repositories", {WORKSPACE_PARAMETER: "second"})
    assert [repository["full_name"] for repository in response.json()] == [
        "local/second"
    ]


def test_naming_a_workspace_you_are_not_in_is_not_found(
    client: Client, two_workspaces: AbstractUser
) -> None:
    create_workspace("Theirs", "theirs", make_user("stranger"))
    client.force_login(two_workspaces)

    for slug in ("theirs", "missing"):
        response = client.get("/api/repositories", headers={WORKSPACE_HEADER: slug})
        # Never another workspace's data instead.
        assert response.status_code == 404
        assert "not a member" in response.json()["detail"]
    response = post(
        client,
        "/api/settings/limits",
        {"max_turns": 5},
        {},
        path_query=f"?{WORKSPACE_PARAMETER}=theirs",
    )
    assert response.status_code == 404


def test_without_a_name_the_latest_workspace_used_opens(
    client: Client, two_workspaces: AbstractUser
) -> None:
    client.force_login(two_workspaces)

    # Nothing used yet: the first one joined.
    assert repositories_in(client) == ["local/first"]
    repositories_in(client, **{WORKSPACE_HEADER: "second"})
    assert repositories_in(client) == ["local/second"]

    # Signing in again, or on another device, keeps it.
    other_device = Client()
    other_device.force_login(two_workspaces)
    assert other_device.get("/api/me").json()["workspace_slug"] == "second"


def test_last_use_is_written_at_most_once_a_minute(
    client: Client, two_workspaces: AbstractUser
) -> None:
    client.force_login(two_workspaces)
    second = WorkspaceMembership.objects.get(
        user=two_workspaces, workspace__slug="second"
    )
    earlier = timezone.now() - timedelta(seconds=30)
    WorkspaceMembership.objects.filter(pk=second.pk).update(last_used_at=earlier)

    repositories_in(client, **{WORKSPACE_HEADER: "second"})
    second.refresh_from_db()
    assert second.last_used_at == earlier

    stale = timezone.now() - timedelta(minutes=2)
    WorkspaceMembership.objects.filter(pk=second.pk).update(last_used_at=stale)
    repositories_in(client, **{WORKSPACE_HEADER: "second"})
    second.refresh_from_db()
    assert second.last_used_at is not None and second.last_used_at > stale


def test_a_token_works_only_in_its_own_workspace(
    two_workspaces: AbstractUser,
) -> None:
    first = WorkspaceMembership.objects.get(
        user=two_workspaces, workspace__slug="first"
    )
    secret = create_api_token(first, "Laptop", "read", 30).secret

    def signed(**headers: str) -> HttpRequest:
        request = RequestFactory().post(
            "/mcp", HTTP_AUTHORIZATION=f"Bearer {secret}", headers=headers
        )
        request.user = get_user_model()()
        request.auth = ApiTokenAuth()(request)
        return request

    assert current_workspace(signed()).slug == "first"
    assert current_workspace(signed(**{WORKSPACE_HEADER: "first"})).slug == "first"
    with pytest.raises(AccessDenied):
        current_workspace(signed(**{WORKSPACE_HEADER: "second"}))


@pytest.mark.django_db
def test_leaving_the_chosen_workspace_falls_back_to_the_first(client: Client) -> None:
    person = make_user("person")
    create_workspace("Mine", "mine", person)
    other = create_workspace("Other", "other", make_user("other"))
    other.memberships.create(user=person, role=Role.ADMIN)
    client.force_login(person)
    post(client, "/api/workspaces/current", {"workspace_id": other.pk})

    WorkspaceMembership.objects.filter(workspace=other, user=person).delete()

    assert client.get("/api/me").json()["workspace_slug"] == "mine"


def test_the_dashboard_names_only_real_actions() -> None:
    # The dashboard hides controls by these names, so a typo would hide a
    # control from everyone.
    source = (
        Path(__file__).resolve().parents[3] / "dashboard/src/utils/permissions.ts"
    ).read_text()
    names = set(re.findall(r"^  \w+: '([^']+)',$", source, re.MULTILINE))

    assert names
    assert names <= {action.value for action in Action}
