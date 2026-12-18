import subprocess
from pathlib import Path
from typing import Any

import pytest
from django.contrib.auth.models import User

from secondshift.connections.tests.factories import connect_model
from secondshift.repositories.local import git
from secondshift.repositories.models import Repository
from secondshift.repositories.tests.factories import make_repository
from secondshift.workspaces.dao import create_workspace
from secondshift.workspaces.tests.factories import make_user

SKILL = ".agents/skills/review/SKILL.md"


@pytest.fixture
def owner() -> User:
    return make_user()


@pytest.fixture
def repository(owner: User, tmp_path: Path, settings: Any) -> Repository:
    root = tmp_path / "project"
    root.mkdir()
    subprocess.run(
        ["git", "init", "-b", "main", str(root)], check=True, capture_output=True
    )
    git(root, "config", "user.email", "test@example.com")
    git(root, "config", "user.name", "Test")
    (root / SKILL).parent.mkdir(parents=True)
    (root / SKILL).write_text("# Review\nWrite a useful report.")
    git(root, "add", ".")
    git(root, "commit", "-m", "Add skill")
    workspace = create_workspace("Test", "test", owner)
    connect_model(workspace)
    settings.LOCAL_REPOSITORIES_ENABLED = True
    settings.SOURCE_CACHE_ROOT = tmp_path / "source-cache"
    return make_repository(
        workspace,
        "local/project",
        source_type=Repository.SourceType.LOCAL,
        local_path=str(root),
        default_branch="main",
        enabled=True,
    )


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    ids: list[int] = []
    monkeypatch.setattr(
        "secondshift.runs.submissions.enqueue_run", lambda run: ids.append(run.pk)
    )
    return ids
