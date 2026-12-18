from datetime import timedelta

import pytest
from django.test import Client
from django.utils import timezone

from secondshift.jobs.tests.factories import make_job
from secondshift.repositories.models import Repository
from secondshift.repositories.schemas import RepositoryValidationSchema
from secondshift.repositories.tests.factories import make_repository
from secondshift.workspaces.dao import workspace_owner
from secondshift.workspaces.models import Workspace


def valid(repository: Repository) -> RepositoryValidationSchema:
    return RepositoryValidationSchema(
        status="valid",
        message="Repository synchronized.",
        current_revision=repository.config_sha,
        synced_revision=repository.config_sha,
        needs_sync=False,
    )


def test_turning_a_repository_back_on_moves_its_next_runs_to_the_future(
    client: Client, workspace: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("secondshift.repositories.api.validate_repository", valid)
    monkeypatch.setattr(
        "secondshift.repositories.serialization.validate_repository", valid
    )
    repository = make_repository(workspace, "acme/web", config_sha="a" * 40)
    stale = timezone.now() - timedelta(days=30)
    job = make_job(repository, cron="0 9 * * 1", enabled=True, next_run_at=stale)
    client.force_login(workspace_owner(workspace))

    response = client.post(
        f"/api/repositories/{repository.pk}/enabled",
        {"enabled": True},
        content_type="application/json",
    )

    assert response.status_code == 200
    job.refresh_from_db()
    assert job.next_run_at > timezone.now()
