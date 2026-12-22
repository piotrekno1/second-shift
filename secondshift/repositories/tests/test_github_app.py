import subprocess
import time
from pathlib import Path
from typing import Any, NoReturn
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

import pytest
from django.contrib.auth import get_user_model
from django.db import DatabaseError, connection
from django.test import Client
from django.utils import timezone

from secondshift.connections.models import Connection
from secondshift.github import repos, rest
from secondshift.github.errors import GitHubError
from secondshift.github.tests.factories import configure_app
from secondshift.jobs import autosync, repository_sync
from secondshift.jobs.models import CapabilityRequest, Job, JobGrant
from secondshift.jobs.tests.factories import make_job
from secondshift.jobs.tests.test_external_skill_jobs import head, project
from secondshift.repositories.dao import requested_syncs
from secondshift.repositories.external_skills import SkillReader
from secondshift.repositories.github import sync as github_sync
from secondshift.repositories.github.access import github_access
from secondshift.repositories.github.views import STATE_KEY
from secondshift.repositories.mirrors import SYNCED_REF, mirror_path
from secondshift.repositories.models import Repository
from secondshift.repositories.tests.factories import make_repository
from secondshift.repositories.tests.fixtures import run_git
from secondshift.repositories.tests.github_fakes import fake_github
from secondshift.repositories.tests.test_autosync import sync_moved_repositories
from secondshift.repositories.tests.test_local import (
    commit_configuration,
    create_local_repository,
)
from secondshift.workspaces.access import WORKSPACE_HEADER, WORKSPACE_PARAMETER
from secondshift.workspaces.dao import create_workspace
from secondshift.workspaces.models import WorkspaceMembership
from secondshift.workspaces.tests.factories import make_user


def add_and_sync(
    workspace: Any, connection: Connection, repository_id: int, branch: str
) -> Repository:
    """Add a repository, then run the sync the worker would run."""
    repository = repository_sync.add_github_repository(
        workspace, connection, repository_id, branch
    )
    repository_sync.run_requested_syncs()
    repository.refresh_from_db()
    return repository


@pytest.fixture
def app_settings(settings: Any) -> Any:
    configure_app(settings)
    return settings


@pytest.fixture
def owner_client(workspace: Any) -> Any:
    client = Client()
    client.force_login(get_user_model().objects.get(username="owner"))
    return client


@pytest.fixture
def source_connection(workspace: Any, app_settings: Any) -> Any:
    return Connection.objects.create(
        workspace=workspace,
        provider=Connection.Provider.GITHUB,
        kind=Connection.Kind.SOURCE,
        auth_strategy=Connection.AuthStrategy.MANAGED,
        external_account_id="42",
        display_name="GitHub",
    )


EXPIRED_URL = "/repositories/new?source=github&problem=expired"


def test_start_is_owner_only_and_callback_rejects_forgery(
    owner_client: Any, workspace: Any, app_settings: Any
) -> None:
    response = owner_client.get("/github/connect/")
    assert response.status_code == 302
    state = parse_qs(urlparse(response.url).query)["state"][0]
    assert state
    forged = {"state": "forged", "installation_id": "999"}
    assert owner_client.get("/github/callback/", forged).url == EXPIRED_URL
    membership = workspace.memberships.get()
    membership.role = WorkspaceMembership.Role.ADMIN
    membership.save()
    assert owner_client.get("/github/connect/").status_code == 403


def test_callback_links_only_verified_installations(
    owner_client: Any, workspace: Any, app_settings: Any, monkeypatch: Any
) -> None:
    owner_client.get("/github/connect/")
    state = owner_client.session[STATE_KEY]["state"]
    requests = Mock(
        side_effect=[
            {"access_token": "user-secret"},
            {
                "installations": [
                    {"id": 42, "app_id": 123, "account": {"login": "allowed"}},
                    {"id": 99, "app_id": 999, "account": {"login": "other-app"}},
                ]
            },
        ]
    )
    monkeypatch.setattr(rest, "request_payload", requests)
    result = owner_client.get(
        "/github/callback/",
        {"state": state, "code": "code", "installation_id": "666"},
    )
    assert result.status_code == 302
    connection = Connection.objects.get(workspace=workspace)
    assert connection.external_account_id == "42"
    assert connection.kind == Connection.Kind.SOURCE
    assert connection.access_token == ""
    again = owner_client.get("/github/callback/", {"state": state, "code": "code"})
    assert again.url == EXPIRED_URL


def test_callback_expiry_and_workspace_binding(
    owner_client: Any, workspace: Any, app_settings: Any
) -> None:
    owner_client.get("/github/connect/")
    session = owner_client.session
    pending = session[STATE_KEY]
    pending["time"] = time.time() - 3601
    session[STATE_KEY] = pending
    session.save()
    answer = {"state": pending["state"], "code": "code"}
    assert owner_client.get("/github/callback/", answer).url == EXPIRED_URL


def test_callback_adds_to_the_workspace_the_flow_started_in(
    owner_client: Any, workspace: Any, app_settings: Any, monkeypatch: Any
) -> None:
    owner = get_user_model().objects.get(username="owner")
    other = create_workspace("Other", "other", owner)
    owner_client.get("/github/connect/", {WORKSPACE_PARAMETER: other.slug})
    state = owner_client.session[STATE_KEY]["state"]
    # Another tab works in the first workspace meanwhile.
    owner_client.get("/api/me", headers={WORKSPACE_HEADER: workspace.slug})
    monkeypatch.setattr(
        rest,
        "request_payload",
        Mock(
            side_effect=[
                {"access_token": "user-secret"},
                {
                    "installations": [
                        {"id": 42, "app_id": 123, "account": {"login": "allowed"}}
                    ]
                },
            ]
        ),
    )

    result = owner_client.get("/github/callback/", {"state": state, "code": "code"})

    assert result.status_code == 302
    assert result.url == "/w/other/repositories/new?source=github"
    assert Connection.objects.get().workspace == other


def test_start_in_a_workspace_you_are_not_in_is_not_found(
    owner_client: Any, workspace: Any, app_settings: Any
) -> None:
    create_workspace("Theirs", "theirs", make_user("stranger"))
    response = owner_client.get("/github/connect/", {WORKSPACE_PARAMETER: "theirs"})
    assert response.status_code == 404


def test_available_repositories_enforces_workspace(
    owner_client: Any, source_connection: Any, app_settings: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(
        "secondshift.repositories.github.sync.installation_repositories",
        lambda app, installation: [
            {"id": 7, "full_name": "owner/project", "default_branch": "main"}
        ],
    )
    result = owner_client.get("/api/repositories/github/available")
    assert result.status_code == 200
    assert result.json()["repositories"] == [
        {
            "connection_id": source_connection.pk,
            "repository_id": 7,
            "full_name": "owner/project",
            "default_branch": "main",
        }
    ]


def synced_ref(mirror: Path) -> str:
    return subprocess.check_output(
        ["git", "-C", str(mirror), "rev-parse", SYNCED_REF], text=True
    ).strip()


def test_sync_fetches_into_the_mirror_before_advancing_jobs(
    workspace: Any,
    source_connection: Any,
    tmp_path: Any,
    monkeypatch: Any,
    settings: Any,
) -> None:
    source = tmp_path / "source"
    create_local_repository(source)
    repository = make_repository(
        workspace, "owner/project", github_connection=source_connection, external_id="7"
    )
    fake_github(monkeypatch)
    original = github_sync.authenticated_git
    reachable = True

    def local_fetch(root: Path, token: str, *arguments: str) -> str:
        if "fetch" in arguments and not reachable:
            raise GitHubError("Could not fetch the GitHub repository and branch.")
        arguments = tuple(
            str(source)
            if argument == "https://github.com/owner/project.git"
            else argument
            for argument in arguments
        )
        return original(root, token, *arguments)

    monkeypatch.setattr(github_sync, "authenticated_git", local_fetch)
    settings.SOURCE_CACHE_ROOT = tmp_path / "sources"
    synced = repository_sync.sync_github_repository(repository)
    assert synced.config_sha
    assert synced.last_synced_at
    assert synced.jobs.get().key == "review"
    assert synced.enabled is False
    mirror = mirror_path(repository.pk)
    assert synced_ref(mirror) == synced.config_sha
    assert "github-secret" not in (mirror / "config").read_text()

    run_git(source, "commit", "--allow-empty", "-m", "new commit")
    synced = repository_sync.sync_github_repository(synced)
    assert synced_ref(mirror) == synced.config_sha

    old_revision = synced.config_sha
    run_git(source, "commit", "--allow-empty", "-m", "unreachable commit")
    reachable = False
    with pytest.raises(GitHubError):
        repository_sync.sync_github_repository(synced)
    synced.refresh_from_db()
    assert synced.config_sha == old_revision


def fetch_from_local_source(
    monkeypatch: Any, source: Path, settings: Any, tmp_path: Path
) -> None:
    """Point GitHub fetches for owner/project at a local repository."""
    fake_github(monkeypatch)
    original = github_sync.authenticated_git

    def local_fetch(root: Path, token: str, *arguments: str) -> str:
        arguments = tuple(
            str(source)
            if argument == "https://github.com/owner/project.git"
            else argument
            for argument in arguments
        )
        return original(root, token, *arguments)

    monkeypatch.setattr(github_sync, "authenticated_git", local_fetch)
    settings.SOURCE_CACHE_ROOT = tmp_path / "sources"


def test_import_without_a_manifest_keeps_the_repository(
    workspace: Any,
    source_connection: Any,
    tmp_path: Any,
    monkeypatch: Any,
    settings: Any,
) -> None:
    source = tmp_path / "source"
    source.mkdir()
    run_git(source, "init", "-b", "main")
    run_git(source, "config", "user.email", "test@secondshift.local")
    run_git(source, "config", "user.name", "SecondShift Test")
    run_git(source, "commit", "--allow-empty", "-m", "Start")
    fetch_from_local_source(monkeypatch, source, settings, tmp_path)

    repository = add_and_sync(workspace, source_connection, 7, "")

    assert repository.pk
    assert repository.config_sha == ""
    assert repository.checked_sha
    assert "no committed .secondshift.yaml" in repository.last_sync_error
    assert not repository.jobs.exists()
    # Active, so its jobs start once a manifest is merged.
    assert repository.enabled is True


def test_autosync_picks_up_the_first_manifest_of_a_disabled_repository(
    workspace: Any,
    source_connection: Any,
    app_settings: Any,
    tmp_path: Any,
    monkeypatch: Any,
    settings: Any,
) -> None:
    source = tmp_path / "source"
    source.mkdir()
    run_git(source, "init", "-b", "main")
    run_git(source, "config", "user.email", "test@secondshift.local")
    run_git(source, "config", "user.name", "SecondShift Test")
    run_git(source, "commit", "--allow-empty", "-m", "Start")
    fetch_from_local_source(monkeypatch, source, settings, tmp_path)
    repository = make_repository(
        workspace, "owner/project", github_connection=source_connection, external_id="7"
    )
    repository_sync.sync_github_repository(repository)
    monkeypatch.setattr(
        repos,
        "branch_head",
        lambda *args: subprocess.check_output(
            ["git", "-C", str(source), "rev-parse", "main"], text=True
        ).strip(),
    )
    fetches = Mock(wraps=repository_sync.sync_repository)
    monkeypatch.setattr(repository_sync, "sync_repository", fetches)

    # The commit without a manifest was already read, so it is not fetched again.
    assert sync_moved_repositories() == 0
    assert fetches.call_count == 0

    commit_configuration(source)
    assert sync_moved_repositories() == 1
    repository.refresh_from_db()
    assert repository.config_sha
    assert repository.last_sync_error == ""
    assert repository.jobs.get().key == "review"
    assert repository.enabled is False


def test_autosync_retries_a_linked_skill_on_an_unchanged_commit(
    workspace: Any,
    source_connection: Any,
    app_settings: Any,
    vendor: Path,
    tmp_path: Path,
    monkeypatch: Any,
    settings: Any,
) -> None:
    source = project(tmp_path, head(vendor))
    fetch_from_local_source(monkeypatch, source, settings, tmp_path)
    monkeypatch.setattr(
        repository_sync,
        "skill_readers",
        lambda workspace_id, names: {name: SkillReader(name) for name in names},
    )
    monkeypatch.setattr(repos, "branch_head", lambda *args: head(source))
    served = tmp_path / "github" / "vendor" / "skills.git"
    hidden = tmp_path / "unreachable.git"
    served.rename(hidden)
    repository = make_repository(
        workspace, "owner/project", github_connection=source_connection, external_id="7"
    )

    repository = repository_sync.sync_github_repository(repository)

    assert "Could not fetch" in repository.last_sync_error
    assert repository.retry_sync
    assert repository.checked_sha == head(source)
    assert repository.config_sha == ""

    hidden.rename(served)
    assert sync_moved_repositories() == 1
    repository.refresh_from_db()
    assert repository.last_sync_error == ""
    assert not repository.retry_sync
    assert repository.config_sha == head(source)
    assert repository.jobs.get().key == "triage"


def test_revoked_connection_blocks_sync(workspace: Any, source_connection: Any) -> None:
    source_connection.status = Connection.Status.REVOKED
    source_connection.save()
    repository = make_repository(
        workspace, "owner/project", github_connection=source_connection, external_id="7"
    )
    with pytest.raises(GitHubError, match="disconnected"):
        repository_sync.sync_github_repository(repository)


def test_failed_poll_is_visible_and_retains_last_revision(
    workspace: Any, source_connection: Any, app_settings: Any, monkeypatch: Any
) -> None:
    repository = make_repository(
        workspace,
        "owner/project",
        github_connection=source_connection,
        external_id="7",
        config_sha="a" * 40,
        enabled=True,
    )
    fake_github(monkeypatch)
    monkeypatch.setattr(repos, "branch_head", lambda *args: "b" * 40)

    def fail_sync(repository: Any) -> None:
        raise GitHubError("The committed manifest is invalid.")

    monkeypatch.setattr(repository_sync, "sync_repository", fail_sync)
    assert sync_moved_repositories() == 0
    repository.refresh_from_db()
    assert repository.config_sha == "a" * 40
    assert repository.last_sync_error == "The committed manifest is invalid."


def test_import_rejects_another_workspaces_connection(
    owner_client: Any, source_connection: Any
) -> None:
    user = make_user("other")
    other = create_workspace(name="Other", slug="other", owner=user)
    source_connection.workspace = other
    source_connection.save()
    response = owner_client.post(
        "/api/repositories/github",
        {"connection_id": source_connection.pk, "repository_id": 7},
        content_type="application/json",
    )
    assert response.status_code == 404


def test_repository_list_names_its_github_connection(
    owner_client: Any, workspace: Any, source_connection: Any
) -> None:
    make_repository(
        workspace, "owner/project", github_connection=source_connection, external_id="7"
    )
    listed = owner_client.get("/api/repositories").json()
    assert [item["github_connection_id"] for item in listed] == [source_connection.pk]


def test_repository_rename_does_not_reuse_existing_scope(
    workspace: Any, source_connection: Any, monkeypatch: Any
) -> None:
    repository = make_repository(
        workspace, "owner/project", github_connection=source_connection, external_id="7"
    )
    fake_github(monkeypatch, full_name="another/project")
    with pytest.raises(GitHubError, match="renamed"):
        github_access(repository)


def test_new_user_is_sent_to_install_after_authorization(
    owner_client: Any, workspace: Any, app_settings: Any, monkeypatch: Any
) -> None:
    response = owner_client.get("/github/connect/")
    assert response.url.startswith("https://github.com/login/oauth/authorize?")
    state = owner_client.session[STATE_KEY]["state"]
    monkeypatch.setattr(
        rest,
        "request_payload",
        Mock(side_effect=[{"access_token": "user-secret"}, {"installations": []}]),
    )
    response = owner_client.get("/github/callback/", {"state": state, "code": "code"})
    assert response.url.startswith(
        "https://github.com/apps/secondshift-test/installations/new?"
    )
    assert owner_client.session[STATE_KEY]["state"] != state


def test_failed_installation_still_offers_reconnection(
    owner_client: Any, source_connection: Any, app_settings: Any, monkeypatch: Any
) -> None:
    monkeypatch.setattr(
        github_sync,
        "installation_repositories",
        Mock(side_effect=GitHubError("Access revoked.")),
    )
    response = owner_client.get("/api/repositories/github/available")
    assert response.status_code == 200
    assert response.json()["configured"] is True
    assert response.json()["error"]


def test_branch_endpoint_enforces_workspace_access(
    owner_client: Any, source_connection: Any, monkeypatch: Any
) -> None:
    branches = Mock(return_value=["main", "release"])
    monkeypatch.setattr("secondshift.repositories.api.repository_branches", branches)
    url = f"/api/repositories/github/{source_connection.pk}/7/branches"
    response = owner_client.get(url)
    assert response.status_code == 200
    assert response.json() == ["main", "release"]
    branches.assert_called_once_with(source_connection, 7)
    user = make_user("branch-outsider")
    other = create_workspace(name="Other", slug="branch-other", owner=user)
    source_connection.workspace = other
    source_connection.save()
    assert owner_client.get(url).status_code == 404
    assert branches.call_count == 1


@pytest.mark.django_db
def test_session_says_whether_the_github_app_is_configured(
    owner_client: Any, settings: Any
) -> None:
    settings.GITHUB_APP_ID = ""
    assert owner_client.get("/api/me").json()["github_app_configured"] is False


@pytest.mark.django_db
def test_session_reports_the_github_app_without_calling_github(
    owner_client: Any, app_settings: Any
) -> None:
    with patch(
        "secondshift.github.rest.client",
        side_effect=AssertionError("The session must not call GitHub."),
    ):
        body = owner_client.get("/api/me").json()
    assert body["github_app_configured"] is True


@pytest.fixture
def github_metadata(monkeypatch: Any) -> None:
    fake_github(monkeypatch)


def test_adding_a_repository_syncs_outside_a_transaction(
    workspace: Any, source_connection: Any, github_metadata: None, monkeypatch: Any
) -> None:
    outer = len(connection.atomic_blocks)
    depths = []

    def sync(repository: Repository) -> Repository:
        depths.append(len(connection.atomic_blocks))
        return repository

    monkeypatch.setattr(repository_sync, "sync_github_repository", sync)

    add_and_sync(workspace, source_connection, 7, "")

    assert depths == [outer]


def test_a_failed_first_sync_keeps_the_repository_with_the_problem(
    workspace: Any, source_connection: Any, github_metadata: None, monkeypatch: Any
) -> None:
    def fail(repository: Repository) -> Repository:
        raise GitHubError("Could not fetch the GitHub repository and branch.")

    monkeypatch.setattr(repository_sync, "sync_github_repository", fail)

    repository = add_and_sync(workspace, source_connection, 7, "")

    assert repository.sync_requested_at is None
    assert repository.last_sync_error == (
        "Could not fetch the GitHub repository and branch."
    )
    assert repository.config_sha == ""


def test_an_autosync_check_mints_one_token_per_repository(
    workspace: Any, source_connection: Any, app_settings: Any, monkeypatch: Any
) -> None:
    make_repository(
        workspace,
        "owner/project",
        github_connection=source_connection,
        external_id="7",
        checked_sha="a" * 40,
    )
    tokens = fake_github(monkeypatch)
    heads = Mock(return_value="a" * 40)
    monkeypatch.setattr(repos, "branch_head", heads)

    assert sync_moved_repositories() == 0

    assert tokens.call_count == 1
    assert heads.call_args.args[0] == "github-secret"


@pytest.fixture
def token_connection(workspace: Any) -> Connection:
    return Connection.objects.create(
        workspace=workspace,
        provider=Connection.Provider.GITHUB,
        kind=Connection.Kind.SOURCE,
        auth_strategy=Connection.AuthStrategy.API_KEY,
        external_account_id="token:someone",
        display_name="GitHub · someone",
        access_token="github_pat_" + "a" * 40,
    )


def test_a_token_lists_its_repositories_without_the_app(
    owner_client: Any, token_connection: Connection, settings: Any, monkeypatch: Any
) -> None:
    settings.GITHUB_APP_ID = ""
    listing = Mock(
        return_value=[{"id": 7, "full_name": "owner/project", "default_branch": "main"}]
    )
    monkeypatch.setattr(repos, "token_repositories", listing)

    result = owner_client.get("/api/repositories/github/available").json()

    assert result["configured"] is False
    assert result["repositories"] == [
        {
            "connection_id": token_connection.pk,
            "repository_id": 7,
            "full_name": "owner/project",
            "default_branch": "main",
        }
    ]
    listing.assert_called_once_with(token_connection.access_token)


def test_a_token_lists_branches_with_its_own_token(
    owner_client: Any, token_connection: Connection, monkeypatch: Any
) -> None:
    monkeypatch.setattr(
        repos,
        "repository",
        lambda token, repository_id: {"id": repository_id, "full_name": "owner/x"},
    )
    branches = Mock(return_value=["main"])
    monkeypatch.setattr(repos, "branches", branches)

    url = f"/api/repositories/github/{token_connection.pk}/7/branches"
    assert owner_client.get(url).json() == ["main"]
    branches.assert_called_once_with(token_connection.access_token, "owner/x")


def test_a_repository_imported_with_a_token_syncs_with_it(
    workspace: Any,
    token_connection: Connection,
    tmp_path: Any,
    monkeypatch: Any,
    settings: Any,
) -> None:
    source = tmp_path / "source"
    create_local_repository(source)
    monkeypatch.setattr(
        repos,
        "repository",
        lambda token, repository_id: {
            "id": repository_id,
            "full_name": "owner/project",
            "default_branch": "main",
        },
    )
    seen = []
    original = github_sync.authenticated_git

    def local_fetch(root: Path, token: str, *arguments: str) -> str:
        seen.append(token)
        arguments = tuple(
            str(source)
            if argument == "https://github.com/owner/project.git"
            else argument
            for argument in arguments
        )
        return original(root, token, *arguments)

    monkeypatch.setattr(github_sync, "authenticated_git", local_fetch)
    settings.SOURCE_CACHE_ROOT = tmp_path / "sources"

    repository = add_and_sync(workspace, token_connection, 7, "")

    assert repository.github_connection == token_connection
    assert repository.config_sha
    assert set(seen) == {token_connection.access_token}


def test_a_token_source_turns_on_autosync_without_the_app(
    token_connection: Connection, settings: Any
) -> None:
    settings.GITHUB_APP_ID = ""
    settings.LOCAL_REPOSITORIES_ENABLED = False
    settings.REPOSITORY_SYNC_INTERVAL_SECONDS = 60
    assert autosync.server_syncs() is True
    token_connection.status = Connection.Status.REVOKED
    token_connection.save()
    assert autosync.server_syncs() is False


def test_autosync_checks_token_repositories_and_skips_app_ones_without_the_app(
    workspace: Any,
    source_connection: Any,
    token_connection: Connection,
    settings: Any,
    monkeypatch: Any,
) -> None:
    settings.GITHUB_APP_ID = ""
    for source, name in ((source_connection, "app"), (token_connection, "pat")):
        make_repository(
            workspace,
            f"owner/{name}",
            github_connection=source,
            external_id=str(len(name)),
            checked_sha="a" * 40,
        )
    monkeypatch.setattr(
        repos,
        "repository",
        lambda token, repository_id: {
            "id": repository_id,
            "full_name": "owner/pat",
        },
    )
    heads = Mock(return_value="a" * 40)
    monkeypatch.setattr(repos, "branch_head", heads)

    sync_moved_repositories()

    [call] = heads.call_args_list
    assert call.args[0] == token_connection.access_token
    assert not Repository.objects.exclude(last_sync_error="").exists()


def test_unconfigured_app_opens_token_setup(
    owner_client: Any, workspace: Any, settings: Any
) -> None:
    settings.GITHUB_APP_ID = ""
    response = owner_client.get("/github/connect/")
    assert response.status_code == 302
    assert response.url == f"/w/{workspace.slug}/repositories/new?source=github"
    assert STATE_KEY not in owner_client.session


def add_job(repository: Repository) -> Job:
    return make_job(repository, "health", cron="0 9 * * 1", enabled=True)


def test_deleting_a_github_source_removes_its_repositories_but_keeps_them(
    workspace: Any, source_connection: Any, owner_client: Any
) -> None:
    active = make_repository(
        workspace,
        "owner/project",
        github_connection=source_connection,
        external_id="7",
        enabled=True,
    )
    removed_at = timezone.now()
    removed = make_repository(
        workspace,
        "owner/old",
        github_connection=source_connection,
        external_id="8",
        removed_at=removed_at,
    )
    job = add_job(active)

    response = owner_client.delete(f"/api/connections/{source_connection.pk}")

    assert response.status_code == 204
    assert not Connection.objects.filter(pk=source_connection.pk).exists()
    active.refresh_from_db()
    assert active.removed_at is not None
    assert active.enabled is False
    assert active.github_connection is None
    removed.refresh_from_db()
    assert removed.removed_at == removed_at
    assert removed.github_connection is None
    job.refresh_from_db()
    assert job.enabled is False


def test_a_repository_added_again_after_its_source_was_deleted_keeps_its_history(
    workspace: Any,
    source_connection: Any,
    owner_client: Any,
    github_metadata: None,
    monkeypatch: Any,
) -> None:
    repository = make_repository(
        workspace,
        "owner/project",
        github_connection=source_connection,
        external_id="7",
        enabled=True,
    )
    job = add_job(repository)
    capability = CapabilityRequest.objects.create(
        job=job, binding="engineering-alerts", kind="notification"
    )
    webhook = Connection.objects.create(
        workspace=workspace,
        provider=Connection.Provider.WEBHOOK,
        kind=Connection.Kind.NOTIFICATION,
        display_name="Alerts",
    )
    grant = JobGrant.objects.create(
        capability_request=capability,
        connection=webhook,
        status=JobGrant.Status.APPROVED,
    )
    assert (
        owner_client.delete(f"/api/connections/{source_connection.pk}").status_code
        == 204
    )
    reconnected = Connection.objects.create(
        workspace=workspace,
        provider=Connection.Provider.GITHUB,
        kind=Connection.Kind.SOURCE,
        auth_strategy=Connection.AuthStrategy.MANAGED,
        external_account_id="43",
        display_name="GitHub",
    )
    monkeypatch.setattr(repository_sync, "sync_github_repository", lambda row: row)

    restored = add_and_sync(workspace, reconnected, 7, "")

    assert restored.pk == repository.pk
    assert restored.removed_at is None
    assert restored.github_connection == reconnected
    assert list(restored.jobs.all()) == [job]
    grant.refresh_from_db()
    assert grant.status == JobGrant.Status.APPROVED
    assert grant.connection == webhook


def test_a_repository_added_with_a_token_moves_to_the_app(
    workspace: Any,
    source_connection: Any,
    owner_client: Any,
    github_metadata: None,
) -> None:
    token = Connection.objects.create(
        workspace=workspace,
        provider=Connection.Provider.GITHUB,
        kind=Connection.Kind.SOURCE,
        auth_strategy=Connection.AuthStrategy.API_KEY,
        external_account_id="token:ada",
        display_name="GitHub · ada",
    )
    repository = make_repository(
        workspace,
        "owner/project",
        github_connection=token,
        external_id="7",
        default_branch="release",
        enabled=False,
        allow_github_writes=True,
    )
    job = add_job(repository)

    def add(repository_id: int) -> int:
        payload = {
            "connection_id": source_connection.pk,
            "repository_id": repository_id,
            "branch": "main",
        }
        return owner_client.post(
            "/api/repositories/github", payload, content_type="application/json"
        ).status_code

    # Another repository that took over the name is not the same one.
    assert add(8) == 409
    assert add(7) == 200

    repository.refresh_from_db()
    assert repository.github_connection == source_connection
    assert repository.sync_requested_at is not None
    # Only the connection changed, so a paused repository stays paused.
    assert repository.default_branch == "release"
    assert repository.enabled is False
    assert repository.allow_github_writes is True
    job.refresh_from_db()
    assert job.removed_at is None
    # There is nothing left to move.
    assert add(7) == 409


def test_a_github_sync_leaves_a_repository_removed_during_it_alone(
    workspace: Any,
    source_connection: Any,
    tmp_path: Any,
    monkeypatch: Any,
    settings: Any,
) -> None:
    source = tmp_path / "source"
    create_local_repository(source)
    repository = make_repository(
        workspace, "owner/project", github_connection=source_connection, external_id="7"
    )
    fetch_from_local_source(monkeypatch, source, settings, tmp_path)
    read = repository_sync.read_committed_config

    def read_then_remove(*args: Any) -> Any:
        config = read(*args)
        Repository.objects.filter(pk=repository.pk).update(
            enabled=False, removed_at=timezone.now()
        )
        return config

    monkeypatch.setattr(repository_sync, "read_committed_config", read_then_remove)

    synced = repository_sync.sync_github_repository(repository)

    assert synced.removed_at is not None
    assert synced.config_sha == ""
    assert not synced.jobs.exists()


def fail_sync_request(row_id: int) -> NoReturn:
    raise DatabaseError("sync request failed")


@pytest.mark.parametrize("removed", [False, True])
def test_a_github_repository_is_added_only_with_its_sync_request(
    workspace: Any,
    source_connection: Any,
    github_metadata: None,
    monkeypatch: Any,
    removed: bool,
) -> None:
    removed_at = timezone.now() if removed else None
    if removed:
        make_repository(
            workspace,
            "owner/project",
            github_connection=source_connection,
            external_id="7",
            removed_at=removed_at,
        )
    request = repository_sync.request_sync
    monkeypatch.setattr(repository_sync, "request_sync", fail_sync_request)

    with pytest.raises(DatabaseError):
        repository_sync.add_github_repository(workspace, source_connection, 7, "")

    rows = list(Repository.objects.filter(workspace=workspace, external_id="7"))
    assert [row.removed_at for row in rows] == ([removed_at] if removed else [])
    monkeypatch.setattr(repository_sync, "request_sync", request)

    added = repository_sync.add_github_repository(workspace, source_connection, 7, "")

    assert added.pk in [row.pk for row in requested_syncs(10)]
