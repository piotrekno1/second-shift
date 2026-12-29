import os
import sys
from pathlib import Path
from typing import Any

import pytest

from secondshift.repositories import changes
from secondshift.repositories.changes import (
    ChangedFile,
    ChangeKind,
    Changes,
    branch_point,
    compare,
    pull_request_changes,
)
from secondshift.repositories.mirrors import mirror_path
from secondshift.repositories.models import Repository
from secondshift.repositories.snapshots import SnapshotError
from secondshift.repositories.tests.factories import make_repository
from secondshift.repositories.tests.test_sources import git


@pytest.fixture
def project(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "config", "user.email", "test@example.com")
    git(root, "config", "user.name", "Test")
    commit(
        root, {"price.py": "PRICE = 1\n", "old.py": "a\nb\nc\nd\n", "gone.py": "x\n"}
    )
    return root


def commit(root: Path, files: dict[str, str | bytes | None]) -> str:
    """Write or remove files and commit them. Returns the commit."""
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if content is None:
            path.unlink()
        else:
            path.write_bytes(content.encode() if isinstance(content, str) else content)
    git(root, "add", "--all")
    git(root, "commit", "--message", "change")
    return git(root, "rev-parse", "HEAD")


def head(root: Path) -> str:
    return git(root, "rev-parse", "HEAD")


def bare(root: Path) -> Path:
    """A copy without checked-out files, like the control plane's mirror."""
    target = root.parent / "mirror.git"
    git(root, "clone", "--quiet", "--bare", str(root), str(target))
    return target


def by_path(found: Changes) -> dict[str, ChangedFile]:
    return {file.change.path: file for file in found.files}


def test_each_kind_of_change_has_its_diff_and_new_version(project: Path) -> None:
    old = head(project)
    (project / "old.py").rename(project / "new name.py")
    (project / "price.py").unlink()
    (project / "price.py").symlink_to("new name.py")
    new = commit(
        project,
        {"gone.py": None, "logo.png": b"\x89PNG\0\1", "zażółć.txt": "diff --git a b\n"},
    )

    files = by_path(compare(bare(project), old, new))

    assert {path: file.change.kind for path, file in files.items()} == {
        "gone.py": ChangeKind.DELETED,
        "logo.png": ChangeKind.ADDED,
        "new name.py": ChangeKind.RENAMED,
        "price.py": ChangeKind.TYPE_CHANGED,
        "zażółć.txt": ChangeKind.ADDED,
    }
    assert files["gone.py"].content is None
    assert b"-x\n" in files["gone.py"].diff
    assert files["logo.png"].content == b"\x89PNG\0\1"
    assert b"Binary files" in files["logo.png"].diff
    assert files["new name.py"].change.previous_path == "old.py"
    # The link is only in the diff: once removed as a file, once added as a link.
    assert files["price.py"].content is None
    assert files["price.py"].diff.count(b"diff --git ") == 2
    assert "zażółć.txt".encode() in files["zażółć.txt"].diff
    assert files["zażółć.txt"].diff.count(b"\ndiff --git ") == 0


@pytest.mark.skipif(
    sys.platform == "darwin", reason="macOS refuses file names that are not UTF-8"
)
def test_a_file_name_that_is_not_utf8_is_kept(project: Path) -> None:
    old = head(project)
    (project / os.fsdecode(b"caf\xe9.txt")).write_text("x\n")
    new = commit(project, {})

    [file] = compare(bare(project), old, new).files

    assert os.fsencode(file.change.path) == b"caf\xe9.txt"
    assert file.content == b"x\n"


def test_a_pull_request_cannot_hide_its_files(project: Path) -> None:
    old = head(project)
    new = commit(
        project,
        {
            ".gitattributes": "* -diff export-ignore linguist-generated\n",
            "price.py": "PRICE = 2\n",
        },
    )

    files = by_path(compare(bare(project), old, new))

    assert b"+PRICE = 2" in files["price.py"].diff


def test_large_files_are_named_but_left_out(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = head(project)
    big = "x\n" * (changes.MAX_FILE_BYTES // 2 + 1)
    new = commit(project, {"a_big.txt": big, "b.txt": "b\n", "c.txt": "c" * 500})
    monkeypatch.setattr(changes, "MAX_CHANGES_BYTES", 400)

    files = by_path(compare(bare(project), old, new))

    assert [path for path, file in files.items() if file.too_large] == [
        "a_big.txt",
        "c.txt",
    ]
    assert files["a_big.txt"].diff == b""
    assert files["a_big.txt"].content is None
    assert files["b.txt"].content == b"b\n"


@pytest.mark.parametrize("limit", ["MAX_CHANGED_FILES", "MAX_COMPARED_BYTES"])
def test_a_pull_request_past_the_limits_is_refused(
    project: Path, monkeypatch: pytest.MonkeyPatch, limit: str
) -> None:
    old = head(project)
    new = commit(project, {"a.txt": "a\n", "b.txt": "b\n"})
    monkeypatch.setattr(changes, limit, 1)

    with pytest.raises(SnapshotError, match="pull request changes"):
        compare(bare(project), old, new)


def test_work_the_branch_does_not_have_yet_is_not_shown_as_removed(
    project: Path,
) -> None:
    start = head(project)
    git(project, "switch", "--create", "proposal")
    proposal = commit(project, {"price.py": "PRICE = 2\n"})
    git(project, "switch", "main")
    main = commit(project, {"newer.py": "x\n"})

    assert branch_point(project, main, proposal, main) == start


def test_merged_in_target_work_is_not_part_of_the_pull_request(project: Path) -> None:
    reported = head(project)
    git(project, "switch", "--create", "proposal")
    commit(project, {"price.py": "PRICE = 2\n"})
    git(project, "switch", "main")
    main = commit(project, {"newer.py": "x\n"})
    git(project, "switch", "proposal")
    git(project, "merge", "--no-edit", "main")

    # GitHub still reports the older base. The synced commit corrects it.
    assert branch_point(project, reported, head(project), main) == main


def test_a_pull_request_merged_before_its_review_still_shows_its_changes(
    project: Path,
) -> None:
    reported = head(project)
    git(project, "switch", "--create", "proposal")
    proposal = commit(project, {"price.py": "PRICE = 2\n"})
    git(project, "switch", "main")
    git(project, "merge", "--no-ff", "--no-edit", "proposal")

    assert branch_point(project, reported, proposal, head(project)) == reported


def test_unrelated_history_is_refused(project: Path) -> None:
    main = head(project)
    git(project, "switch", "--orphan", "other")
    other = commit(project, {"a.txt": "a\n"})

    with pytest.raises(SnapshotError, match="shares no history"):
        branch_point(project, main, other, main)


@pytest.mark.django_db
def test_missing_commits_are_fetched_into_the_mirror(
    workspace: Any, project: Path, settings: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings.SOURCE_CACHE_ROOT = project.parent / "sources"
    repository = make_repository(workspace, "owner/project")
    base = head(project)
    git(project, "switch", "--create", "proposal")
    proposal = commit(project, {"price.py": "PRICE = 2\n"})
    fetched = []

    def fetch(access: object, commit_sha: str, mirror: Path) -> None:
        fetched.append(commit_sha)
        git(mirror, "fetch", "--quiet", str(project), commit_sha)

    monkeypatch.setattr(changes, "github_access", lambda repository: None)
    monkeypatch.setattr(changes, "fetch_github_commit", fetch)

    found = pull_request_changes(repository, base, proposal, base)
    again = pull_request_changes(repository, base, proposal, base)

    assert found == again
    assert fetched == [base, proposal]
    assert found.compared_with == base
    assert list(by_path(found)) == ["price.py"]
    assert mirror_path(repository.pk).is_dir()


@pytest.mark.django_db
def test_a_local_repository_has_no_pull_requests(workspace: Any) -> None:
    repository = make_repository(
        workspace, "local/project", source_type=Repository.SourceType.LOCAL
    )
    with pytest.raises(SnapshotError, match="Only GitHub"):
        pull_request_changes(repository, "a" * 40, "b" * 40, "a" * 40)
