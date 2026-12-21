"""What a pull request changes, read from the repository's Git mirror.

Git compares the commits instead of GitHub's API, which needs no further
permission and has its own size limits. The mirror has no checked-out files, so
Git never reads the pull request's own .gitattributes, and a pull request
cannot mark its files to be left out of the diff.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path

from secondshift.git import commands
from secondshift.repositories.github.access import github_access
from secondshift.repositories.github.sync import fetch_github_commit
from secondshift.repositories.mirrors import has_commit, locked_mirror
from secondshift.repositories.models import Repository
from secondshift.repositories.snapshots import (
    REGULAR_FILE_MODES,
    BlobReader,
    SnapshotError,
    run_git_bytes,
    tree_entries,
)

MIB = 1024 * 1024
MAX_CHANGED_FILES = 3000
# A file larger than this, before or after the change, is only named.
MAX_FILE_BYTES = MIB
# The diffs and new versions together. Files past it are only named.
MAX_CHANGES_BYTES = 20 * MIB
# Past this, comparing the files costs too much to try.
MAX_COMPARED_BYTES = 200 * MIB
# Git does not open files past the threshold, and shows them as binary.
DIFF_SETTINGS = (
    "-c",
    "core.quotePath=false",
    "-c",
    "diff.renameLimit=1000",
    "-c",
    f"core.bigFileThreshold={MAX_FILE_BYTES}",
)
DIFF_OPTIONS = ("--no-ext-diff", "--no-textconv", "--no-color", "--find-renames")
SECTION_START = re.compile(rb"^(?=diff --git )", re.MULTILINE)


class ChangeKind(StrEnum):
    ADDED = "added"
    MODIFIED = "modified"
    DELETED = "deleted"
    RENAMED = "renamed"
    # Such as a file replaced by a link.
    TYPE_CHANGED = "type_changed"


KINDS = {
    "A": ChangeKind.ADDED,
    "M": ChangeKind.MODIFIED,
    "D": ChangeKind.DELETED,
    "R": ChangeKind.RENAMED,
    "T": ChangeKind.TYPE_CHANGED,
}


@dataclass(frozen=True)
class Change:
    path: str
    kind: ChangeKind
    # Where a renamed file was before.
    previous_path: str | None = None


@dataclass(frozen=True)
class ChangedFile:
    change: Change
    diff: bytes = b""
    # The new version. None for a deleted file, a link or a submodule.
    content: bytes | None = None
    # Left out by a size limit, so there is no diff or content.
    too_large: bool = False


@dataclass(frozen=True)
class Changes:
    # The commit the pull request branched off from.
    compared_with: str
    files: tuple[ChangedFile, ...]


def pull_request_changes(
    repository: Repository, base_sha: str, head_sha: str, followed_sha: str
) -> Changes:
    """What head_sha changes since it branched off, fetching what is missing.

    base_sha is the target branch as the event reported it, and followed_sha is
    the same branch as SecondShift last synced it.
    """
    if repository.source_type == Repository.SourceType.LOCAL:
        raise SnapshotError("Only GitHub repositories have pull requests.")
    access = github_access(repository)
    with locked_mirror(repository.pk) as mirror:
        for commit_sha in (base_sha, head_sha, followed_sha):
            if not has_commit(mirror, commit_sha):
                fetch_github_commit(access, commit_sha, mirror)
        start = branch_point(mirror, base_sha, head_sha, followed_sha)
        return compare(mirror, start, head_sha)


def branch_point(git_dir: Path, base_sha: str, head_sha: str, followed_sha: str) -> str:
    """The newest target branch commit that the pull request already contains.

    GitHub can report a base older than the last merge of the target branch
    into the pull request. The followed commit then finds the later point. Once
    the pull request is merged, the followed commit contains all of it and
    would leave nothing to show, so only the reported base counts.
    """
    start = merge_base(git_dir, head_sha, base_sha, followed_sha)
    return start if start != head_sha else merge_base(git_dir, head_sha, base_sha)


def merge_base(git_dir: Path, commit_sha: str, *others: str) -> str:
    completed = commands.run(git_dir, "merge-base", commit_sha, *others)
    if completed.returncode:
        raise SnapshotError(
            "The pull request shares no history with its target branch."
        )
    return completed.stdout.decode().strip()


def compare(git_dir: Path, old_sha: str, new_sha: str) -> Changes:
    changes = list(changed_paths(git_dir, old_sha, new_sha))
    if len(changes) > MAX_CHANGED_FILES:
        raise SnapshotError(
            f"The pull request changes more than {MAX_CHANGED_FILES:,} files."
        )
    old = {entry.path: entry for entry in tree_entries(git_dir, old_sha)}
    new = {entry.path: entry for entry in tree_entries(git_dir, new_sha)}
    versions = [
        (old.get(change.previous_path or change.path), new.get(change.path))
        for change in changes
    ]
    sizes = [entry.size for pair in versions for entry in pair if entry]
    if sum(size for size in sizes if size <= MAX_FILE_BYTES) > MAX_COMPARED_BYTES:
        raise SnapshotError("The files the pull request changes are too large.")

    diffs = file_diffs(git_dir, old_sha, new_sha, changes)
    files = []
    remaining = MAX_CHANGES_BYTES
    with BlobReader(git_dir) as blobs:
        for change, pair, diff in zip(changes, versions, diffs, strict=True):
            after = pair[1]
            if after is not None and after.mode not in REGULAR_FILE_MODES:
                after = None
            cost = len(diff) + (after.size if after else 0)
            too_large = any(entry and entry.size > MAX_FILE_BYTES for entry in pair)
            if too_large or cost > remaining:
                files.append(ChangedFile(change, too_large=True))
                continue
            remaining -= cost
            content = blobs.read(after.object_id, after.size) if after else None
            files.append(ChangedFile(change, diff, content))
    return Changes(old_sha, tuple(files))


def changed_paths(git_dir: Path, old_sha: str, new_sha: str) -> Iterator[Change]:
    """The changed files, in the order Git prints their diffs."""
    output = run_git_bytes(
        git_dir, *DIFF_SETTINGS, "diff", *DIFF_OPTIONS, "--raw", "-z", old_sha, new_sha
    )
    fields = iter(output.decode("utf-8", errors="surrogateescape").split("\0"))
    for header in fields:
        if not header:
            continue
        # Such as ":100644 100644 <old> <new> R086". A rename has two paths.
        kind = KINDS[header.split()[-1][0]]
        path = next(fields)
        if kind == ChangeKind.RENAMED:
            yield Change(next(fields), kind, previous_path=path)
        else:
            yield Change(path, kind)


def file_diffs(
    git_dir: Path, old_sha: str, new_sha: str, changes: list[Change]
) -> list[bytes]:
    """Each file's part of the diff."""
    output = run_git_bytes(
        git_dir, *DIFF_SETTINGS, "diff", *DIFF_OPTIONS, "--patch", old_sha, new_sha
    )
    # Every line of a file's content starts with a space, + or -, so a file
    # cannot fake the start of another one.
    sections = iter([part for part in SECTION_START.split(output) if part])
    try:
        # A changed type is shown as one file removed and another one added.
        diffs = [
            next(sections)
            + (next(sections) if change.kind == ChangeKind.TYPE_CHANGED else b"")
            for change in changes
        ]
    except StopIteration:
        raise SnapshotError("Git could not compare the commits.") from None
    if next(sections, None) is not None:
        raise SnapshotError("Git could not compare the commits.")
    return diffs
