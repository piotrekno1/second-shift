import json
import subprocess
from pathlib import Path
from typing import NoReturn

import pytest
from django.contrib.auth import get_user_model
from django.db import DatabaseError
from django.test import override_settings
from django.utils import timezone

from secondshift.jobs import repository_sync
from secondshift.jobs.repository_sync import (
    add_local_repository,
    attach_local_repository,
    run_requested_syncs,
)
from secondshift.repositories.dao import request_sync, requested_syncs
from secondshift.repositories.local import (
    LocalRepositoryError,
    local_directories,
)
from secondshift.repositories.models import Repository
from secondshift.repositories.serialization import validate_repository
from secondshift.repositories.tests.fixtures import run_git
from secondshift.workspaces.dao import create_workspace
from secondshift.workspaces.models import Workspace, WorkspaceMembership


def create_local_repository(path: Path) -> Path:
    path.mkdir()
    run_git(path, "init", "-b", "main")
    run_git(path, "config", "user.email", "test@secondshift.local")
    run_git(path, "config", "user.name", "SecondShift Test")
    return commit_configuration(path)


def commit_configuration(path: Path) -> Path:
    """Commit a manifest with one job and its skill. Returns the skill file."""
    skill = path / ".agents/skills/review/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("# Review\n")
    (path / ".secondshift.yaml").write_text(
        """
version: 1
jobs:
  review:
    name: Review
    skill: .agents/skills/review/SKILL.md
    schedule: "0 9 * * 1"
""".strip()
    )
    run_git(path, "add", ".secondshift.yaml", ".agents")
    run_git(path, "commit", "-m", "Add SecondShift configuration")
    return skill


def test_attach_local_repository_discovers_and_syncs_jobs(
    workspace: Workspace,
    tmp_path: Path,
) -> None:
    root = tmp_path / "project"
    create_local_repository(root)
    nested = root / ".agents/skills"

    repository = attach_local_repository(workspace, str(nested))

    assert repository.source_type == Repository.SourceType.LOCAL
    assert repository.local_path == str(root.resolve())
    assert repository.default_branch == "main"
    assert repository.config_sha
    assert repository.enabled is True
    assert repository.jobs.get().key == "review"


def test_edits_in_the_working_folder_are_ignored(
    workspace: Workspace,
    tmp_path: Path,
) -> None:
    root = tmp_path / "project"
    skill = create_local_repository(root)
    skill.write_text("# Uncommitted review\n")
    (root / ".secondshift.yaml").write_text("not: [valid")

    repository = attach_local_repository(workspace, str(root))

    job = repository.jobs.get()
    assert job.name == "Review"
    # The dashboard shows the committed skill, not the edited one.
    assert job.skill_text == "# Review"


def test_a_repository_follows_its_branch_not_the_checkout(
    workspace: Workspace,
    tmp_path: Path,
) -> None:
    root = tmp_path / "project"
    create_local_repository(root)
    repository = attach_local_repository(workspace, str(root))
    run_git(root, "checkout", "-b", "experiment")
    manifest = root / ".secondshift.yaml"
    manifest.write_text(manifest.read_text().replace("Review", "Experiment"))
    run_git(root, "commit", "-am", "Try something")

    resynced = attach_local_repository(workspace, str(root), "main")

    assert resynced.pk == repository.pk
    assert resynced.default_branch == "main"
    assert resynced.jobs.get().name == "Review"


def test_a_resync_keeps_a_disabled_repository_disabled(
    workspace: Workspace, tmp_path: Path
) -> None:
    root = tmp_path / "project"
    create_local_repository(root)
    repository = attach_local_repository(workspace, str(root))
    repository.enabled = False
    repository.save(update_fields=["enabled"])

    request_sync(repository.pk)
    run_requested_syncs()

    repository.refresh_from_db()
    assert repository.enabled is False


def test_a_skill_cannot_be_a_link(workspace: Workspace, tmp_path: Path) -> None:
    root = tmp_path / "project"
    skill = create_local_repository(root)
    skill.unlink()
    skill.symlink_to("/etc/hosts")
    run_git(root, "add", "-A")
    run_git(root, "commit", "-m", "Point the skill elsewhere")

    repository = attach_local_repository(workspace, str(root))

    assert "not a link" in repository.last_sync_error
    assert not repository.jobs.exists()


def test_a_repository_without_a_manifest_is_added_with_a_warning(
    workspace: Workspace,
    tmp_path: Path,
) -> None:
    root = tmp_path / "project"
    root.mkdir()
    run_git(root, "init", "-b", "main")
    run_git(root, "config", "user.email", "test@secondshift.local")
    run_git(root, "config", "user.name", "SecondShift Test")
    run_git(root, "commit", "--allow-empty", "-m", "Start")

    repository = attach_local_repository(workspace, str(root))

    assert repository.pk
    assert repository.config_sha == ""
    assert repository.checked_sha
    assert "no committed .secondshift.yaml" in repository.last_sync_error
    assert not repository.jobs.exists()
    assert validate_repository(repository).status == "warning"


def test_a_broken_manifest_keeps_the_jobs_from_the_last_good_sync(
    workspace: Workspace,
    tmp_path: Path,
) -> None:
    root = tmp_path / "project"
    create_local_repository(root)
    repository = attach_local_repository(workspace, str(root))
    good = repository.config_sha
    (root / ".secondshift.yaml").write_text("not: [valid")
    run_git(root, "commit", "-am", "Break the manifest")

    resynced = attach_local_repository(workspace, str(root))

    assert resynced.config_sha == good
    assert resynced.checked_sha != good
    assert resynced.jobs.get().name == "Review"
    assert "Invalid .secondshift.yaml" in resynced.last_sync_error
    assert validate_repository(resynced).status == "error"
    request_sync(resynced.pk)
    run_requested_syncs()
    resynced.refresh_from_db()
    assert "Invalid .secondshift.yaml" in resynced.last_sync_error


def test_attach_local_repository_rejects_non_repository(
    workspace: Workspace,
    tmp_path: Path,
) -> None:
    directory = tmp_path / "photos"
    directory.mkdir()

    with pytest.raises(LocalRepositoryError, match="not a Git repository"):
        attach_local_repository(workspace, str(directory))


def test_git_errors_never_name_folders_on_this_machine(
    client, workspace: Workspace, tmp_path: Path
) -> None:
    # A worktree keeps its objects in the main checkout, and Git names that
    # folder when one of them is damaged.
    main = tmp_path / "private-main-checkout"
    create_local_repository(main)
    worktree = tmp_path / "project"
    run_git(main, "worktree", "add", "-b", "work", str(worktree))
    repository = attach_local_repository(workspace, str(worktree), "work")
    blob = subprocess.run(
        ["git", "-C", str(main), "rev-parse", "HEAD:.agents/skills/review/SKILL.md"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    damaged = main / ".git/objects" / blob[:2] / blob[2:]
    damaged.chmod(0o644)
    damaged.write_bytes(b"damaged")
    attach_local_repository(workspace, str(worktree), "work")
    member = get_user_model().objects.create_user(username="member")
    WorkspaceMembership.objects.create(workspace=workspace, user=member)
    client.force_login(member)

    response = client.get(f"/api/repositories/{repository.pk}")

    message = response.json()["validation"]["message"]
    assert message == "Git could not read .agents/skills/review/SKILL.md."
    assert str(tmp_path) not in message


@pytest.mark.django_db
@override_settings(LOCAL_REPOSITORIES_ENABLED=False)
def test_local_repository_api_is_hidden_when_disabled(client) -> None:
    user = get_user_model().objects.create_user(username="owner")
    create_workspace(name="Test", slug="test", owner=user)
    client.force_login(user)

    response = client.post(
        "/api/repositories/local",
        data=json.dumps({"path": "/tmp/project"}),
        content_type="application/json",
    )

    assert response.status_code == 404


@pytest.mark.django_db
@override_settings(LOCAL_REPOSITORIES_ENABLED=True)
def test_a_path_too_long_to_open_is_a_clear_error(client, tmp_path: Path) -> None:
    user = get_user_model().objects.create_user(username="owner")
    create_workspace(name="Test", slug="test", owner=user)
    client.force_login(user)

    response = client.post(
        "/api/repositories/local",
        data=json.dumps({"path": str(tmp_path / ("a" * 300))}),
        content_type="application/json",
    )

    assert response.status_code == 422
    assert "Unable to open the selected path." in response.content.decode()


@pytest.mark.django_db
@override_settings(LOCAL_REPOSITORIES_ENABLED=True)
def test_workspace_owner_can_attach_local_repository_through_api(
    client,
    tmp_path: Path,
) -> None:
    user = get_user_model().objects.create_user(username="owner")
    create_workspace(name="Test", slug="test", owner=user)
    root = tmp_path / "project"
    create_local_repository(root)
    client.force_login(user)

    response = client.post(
        "/api/repositories/local",
        data=json.dumps({"path": str(root)}),
        content_type="application/json",
    )

    assert response.status_code == 200
    assert response.json()["source_type"] == Repository.SourceType.LOCAL
    assert response.json()["display_name"] == "project"
    assert response.json()["local_path"] == str(root)
    # The worker reads the configuration after the response.
    assert response.json()["syncing"] is True
    assert response.json()["job_count"] == 0

    assert run_requested_syncs() == 1

    detail = client.get(f"/api/repositories/{response.json()['id']}")
    assert detail.status_code == 200
    assert detail.json()["validation"]["status"] == "valid"
    assert detail.json()["jobs"][0]["name"] == "Review"


@pytest.mark.django_db
@override_settings(LOCAL_REPOSITORIES_ENABLED=True)
def test_an_invalid_manifest_still_adds_the_repository(
    client,
    tmp_path: Path,
) -> None:
    user = get_user_model().objects.create_user(username="owner")
    create_workspace(name="Test", slug="test", owner=user)
    root = tmp_path / "project"
    create_local_repository(root)
    (root / ".secondshift.yaml").write_text(
        """
version: 1
jobs:
  review:
    name: Review
    skill: .agents/skills/review/SKILL.md
    schedule: "0 9 * * 1"
    secrets: [TOKEN]
""".strip()
    )
    run_git(root, "add", ".secondshift.yaml")
    run_git(root, "commit", "-m", "Add invalid configuration")
    client.force_login(user)

    response = client.post(
        "/api/repositories/local",
        data=json.dumps({"path": str(root)}),
        content_type="application/json",
    )

    assert response.status_code == 200
    run_requested_syncs()
    repository = Repository.objects.get(pk=response.json()["id"])
    assert "Invalid .secondshift.yaml" in repository.last_sync_error
    assert response.json()["revision"] == ""


def test_local_directories_lists_subdirectories_only(tmp_path: Path) -> None:
    root = tmp_path / "project"
    root.mkdir()
    (root / "photos").mkdir()
    (root / ".agents").mkdir()
    (root / "notes.txt").write_text("hello")

    candidate, parent, directories = local_directories(str(root))

    assert candidate == root.resolve()
    assert parent == tmp_path
    assert [item.name for item in directories] == [".agents", "photos"]


def test_local_directories_defaults_to_home(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))

    candidate, parent, _ = local_directories("")

    assert candidate == tmp_path.resolve()
    assert parent == tmp_path.parent


def test_local_directories_preserves_trailing_whitespace(tmp_path: Path) -> None:
    root = tmp_path / "project "
    root.mkdir()
    (root / "selected").mkdir()
    (tmp_path / "project").mkdir()

    candidate, _, directories = local_directories(str(root))

    assert candidate == root.resolve()
    assert [item.name for item in directories] == ["selected"]


def test_local_directories_rejects_missing_path(tmp_path: Path) -> None:
    with pytest.raises(LocalRepositoryError, match="not a directory"):
        local_directories(str(tmp_path / "missing"))


def test_local_directories_reports_inaccessible_path(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def denied(path: Path) -> NoReturn:
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(Path, "is_dir", denied)

    with pytest.raises(LocalRepositoryError, match="Unable to access"):
        local_directories(str(tmp_path))


def test_local_directories_reports_unreadable_entry(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    child = tmp_path / "child"
    child.mkdir()
    is_directory = Path.is_dir

    def inspect(path: Path) -> bool:
        if path == child:
            raise PermissionError(13, "Permission denied", str(path))
        return is_directory(path)

    monkeypatch.setattr(Path, "is_dir", inspect)

    with pytest.raises(LocalRepositoryError, match="Unable to read"):
        local_directories(str(tmp_path))


def test_local_directories_reports_unreadable_directory(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    def denied(path: Path) -> NoReturn:
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(Path, "iterdir", denied)

    with pytest.raises(LocalRepositoryError, match="Unable to read"):
        local_directories(str(tmp_path))


def test_local_directories_reports_invalid_path() -> None:
    with pytest.raises(LocalRepositoryError, match="Unable to open"):
        local_directories("\x00")


def test_local_directories_reports_null_parent_at_root() -> None:
    if Path("/").parent != Path("/"):
        pytest.skip("POSIX-only layout")

    _, parent, _ = local_directories("/")

    assert parent is None


@pytest.mark.django_db
@override_settings(LOCAL_REPOSITORIES_ENABLED=True)
def test_directories_api_lists_only_directories(client, tmp_path: Path) -> None:
    user = get_user_model().objects.create_user(username="owner")
    create_workspace(name="Test", slug="test", owner=user)
    client.force_login(user)
    root = tmp_path / "project"
    root.mkdir()
    (root / "photos").mkdir()
    (root / "notes.txt").write_text("hello")

    response = client.get(f"/api/repositories/local/directories?path={root}")

    assert response.status_code == 200
    assert response.json()["path"] == str(root)
    assert response.json()["parent"] == str(tmp_path)
    assert response.json()["directories"] == [
        {"name": "photos", "path": str(root / "photos")}
    ]


@pytest.mark.django_db
@override_settings(LOCAL_REPOSITORIES_ENABLED=True)
def test_directories_api_defaults_to_home(
    client,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    user = get_user_model().objects.create_user(username="owner")
    create_workspace(name="Test", slug="test", owner=user)
    client.force_login(user)
    monkeypatch.setenv("HOME", str(tmp_path))

    response = client.get("/api/repositories/local/directories")

    assert response.status_code == 200
    assert response.json()["path"] == str(tmp_path.resolve())


@pytest.mark.django_db
@override_settings(LOCAL_REPOSITORIES_ENABLED=True)
def test_directories_api_returns_controlled_error_for_overlong_component(
    client,
) -> None:
    user = get_user_model().objects.create_user(username="owner")
    create_workspace(name="Test", slug="test", owner=user)
    client.force_login(user)

    response = client.get(
        "/api/repositories/local/directories",
        {"path": "a" * 1001},
    )

    assert response.status_code == 422
    assert isinstance(response.json()["detail"], str)


@pytest.mark.django_db
@override_settings(LOCAL_REPOSITORIES_ENABLED=True)
def test_directories_api_accepts_navigable_paths_over_one_thousand_characters(
    client,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    user = get_user_model().objects.create_user(username="owner")
    create_workspace(name="Test", slug="test", owner=user)
    client.force_login(user)
    root = tmp_path / ("a" * 1001)

    def directories(raw_path: str) -> tuple[Path, Path | None, list[Path]]:
        assert raw_path == str(root)
        return root, tmp_path, []

    monkeypatch.setattr("secondshift.repositories.api.local_directories", directories)

    response = client.get(
        "/api/repositories/local/directories",
        {"path": str(root)},
    )

    assert response.status_code == 200
    assert response.json()["path"] == str(root)


@pytest.mark.django_db
@override_settings(LOCAL_REPOSITORIES_ENABLED=True)
@pytest.mark.parametrize(
    "role", [WorkspaceMembership.Role.MEMBER, WorkspaceMembership.Role.ADMIN]
)
def test_directories_api_hides_non_owner(
    client, role: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = get_user_model().objects.create_user(username="owner")
    workspace = create_workspace(name="Test", slug="test", owner=owner)
    member = get_user_model().objects.create_user(username="member")
    WorkspaceMembership.objects.create(workspace=workspace, user=member, role=role)

    def unexpected_access(raw_path: str) -> NoReturn:
        pytest.fail("Unauthorized directory requests must not access the filesystem")

    monkeypatch.setattr(
        "secondshift.repositories.api.local_directories", unexpected_access
    )
    client.force_login(member)

    response = client.get("/api/repositories/local/directories?path=")

    assert response.status_code == 403


@pytest.mark.django_db
@override_settings(LOCAL_REPOSITORIES_ENABLED=False)
def test_directories_api_is_hidden_when_disabled(client) -> None:
    user = get_user_model().objects.create_user(username="owner")
    create_workspace(name="Test", slug="test", owner=user)
    client.force_login(user)

    response = client.get("/api/repositories/local/directories?path=")

    assert response.status_code == 404


@pytest.mark.django_db
@override_settings(LOCAL_REPOSITORIES_ENABLED=True)
def test_directories_api_returns_validation_error_for_missing_path(
    client,
    tmp_path: Path,
) -> None:
    user = get_user_model().objects.create_user(username="owner")
    create_workspace(name="Test", slug="test", owner=user)
    client.force_login(user)

    response = client.get(
        f"/api/repositories/local/directories?path={tmp_path / 'missing'}",
    )

    assert response.status_code == 422
    assert "not a directory" in response.json()["detail"]


@pytest.mark.django_db
@override_settings(LOCAL_REPOSITORIES_ENABLED=True)
def test_resync_and_soft_remove_local_repository(client, tmp_path: Path) -> None:
    user = get_user_model().objects.create_user(username="owner")
    create_workspace(name="Test", slug="test", owner=user)
    root = tmp_path / "project"
    create_local_repository(root)
    client.force_login(user)
    created = client.post(
        "/api/repositories/local",
        data=json.dumps({"path": str(root)}),
        content_type="application/json",
    ).json()
    run_requested_syncs()
    repository = Repository.objects.get(pk=created["id"])
    previous_revision = repository.config_sha

    (root / ".secondshift.yaml").write_text(
        (root / ".secondshift.yaml").read_text().replace("Review", "Health review")
    )
    run_git(root, "add", ".secondshift.yaml")
    run_git(root, "commit", "-m", "Update job name")

    detail = client.get(f"/api/repositories/{repository.pk}")
    assert detail.json()["validation"]["needs_sync"] is True
    # Runs use the last good sync, so new commits do not block enabling.
    assert detail.json()["validation"]["status"] == "valid"
    enabled = client.post(
        f"/api/repositories/{repository.pk}/enabled",
        data=json.dumps({"enabled": True}),
        content_type="application/json",
    )
    assert enabled.status_code == 200
    requested = client.post(f"/api/repositories/{repository.pk}/resync")
    assert requested.status_code == 200
    assert requested.json()["syncing"] is True
    assert requested.json()["revision"] == previous_revision
    run_requested_syncs()
    resynced = client.get(f"/api/repositories/{repository.pk}")
    assert resynced.json()["syncing"] is False
    assert resynced.json()["revision"] != previous_revision
    assert resynced.json()["jobs"][0]["name"] == "Health review"

    repository.jobs.update(enabled=True)
    removed = client.delete(f"/api/repositories/{repository.pk}")
    assert removed.status_code == 204
    repository.refresh_from_db()
    assert repository.removed_at is not None
    assert repository.jobs.filter(enabled=True).count() == 0
    assert client.get("/api/repositories").json() == []


@pytest.mark.django_db
@override_settings(LOCAL_REPOSITORIES_ENABLED=True)
def test_resuming_uses_the_last_sync_and_reads_no_skills(
    client, workspace: Workspace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "project"
    create_local_repository(root)
    repository = attach_local_repository(workspace, str(root))
    (root / ".secondshift.yaml").write_text("not: [valid")
    run_git(root, "commit", "-am", "Break the manifest")
    attach_local_repository(workspace, str(root))
    Repository.objects.filter(pk=repository.pk).update(enabled=False)

    def read(*args: object) -> NoReturn:
        raise AssertionError("read the configuration")

    monkeypatch.setattr("secondshift.jobs.repository_sync.read_committed_config", read)
    client.force_login(workspace.memberships.get().user)
    path = f"/api/repositories/{repository.pk}/enabled"

    refused = client.post(path, {"enabled": True}, content_type="application/json")

    assert refused.status_code == 409
    assert "Invalid .secondshift.yaml" in refused.json()["detail"]


def fail_sync_request(row_id: int) -> NoReturn:
    raise DatabaseError("sync request failed")


@pytest.mark.parametrize("removed", [False, True])
def test_a_local_repository_is_added_only_with_its_sync_request(
    workspace: Workspace,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    removed: bool,
) -> None:
    root = tmp_path / "project"
    create_local_repository(root)
    if removed:
        existing = attach_local_repository(workspace, str(root))
        Repository.objects.filter(pk=existing.pk).update(
            enabled=False, removed_at=timezone.now()
        )
    request = repository_sync.request_sync
    monkeypatch.setattr(repository_sync, "request_sync", fail_sync_request)

    with pytest.raises(DatabaseError):
        add_local_repository(workspace, str(root))

    rows = Repository.objects.filter(workspace=workspace, local_path=str(root))
    assert [row.removed_at is not None for row in rows] == ([True] if removed else [])
    monkeypatch.setattr(repository_sync, "request_sync", request)

    added = add_local_repository(workspace, str(root))

    assert added.removed_at is None
    assert added.pk in [row.pk for row in requested_syncs(10)]
