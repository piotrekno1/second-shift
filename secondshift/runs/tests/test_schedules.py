from secondshift.jobs.models import Job
from secondshift.jobs.tests.factories import make_job
from secondshift.repositories.tests.factories import make_repository
from secondshift.runs.orchestration.schedules import (
    schedule_name,
    synchronize_schedules,
)
from secondshift.workspaces.tests.factories import make_workspace


class FakeDBOSClient:
    def __init__(self) -> None:
        self.applied: list[dict[str, object]] = []
        self.deleted: list[str] = []
        self.destroyed = False

    def apply_schedules(self, schedules: list[dict[str, object]]) -> None:
        self.applied = schedules

    def list_schedules(self, **kwargs: object) -> list[dict[str, str]]:
        return [
            {"schedule_name": str(self.applied[0]["schedule_name"])},
            {"schedule_name": "secondshift-job-orphan"},
        ]

    def delete_schedule(self, name: str) -> None:
        self.deleted.append(name)

    def destroy(self) -> None:
        self.destroyed = True


def test_synchronize_schedules_applies_enabled_jobs_and_removes_orphans(
    db,
    monkeypatch,
) -> None:
    workspace = make_workspace()
    repository = make_repository(workspace, enabled=True)
    job = make_job(
        repository,
        cron="0 9 * * 1",
        timezone="Europe/Warsaw",
        config_hash="abc",
        enabled=True,
    )
    client = FakeDBOSClient()
    monkeypatch.setattr(
        "secondshift.runs.orchestration.schedules.new_dbos_client",
        lambda: client,
    )

    count = synchronize_schedules()

    assert count == 1
    assert client.applied[0]["schedule_name"] == schedule_name(job.pk)
    assert client.applied[0]["context"] == {"job_id": job.pk}
    assert client.applied[0]["cron_timezone"] == "Europe/Warsaw"
    assert client.deleted == ["secondshift-job-orphan"]
    assert client.destroyed is True


def test_synchronize_schedules_leaves_out_a_schedule_dbos_rejects(
    db,
    monkeypatch,
) -> None:
    # Saved before manifests required five fields. DBOS reads the sixth as
    # seconds at the start and rejects the whole batch.
    workspace = make_workspace()
    repository = make_repository(workspace, enabled=True)
    fields = {
        "workspace": workspace,
        "repository": repository,
        "skill_path": ".agents/skills/review/SKILL.md",
        "timezone": "UTC",
        "config_hash": "abc",
        "enabled": True,
    }
    good = Job.objects.create(key="good", name="Good", cron="0 9 * * 1", **fields)
    Job.objects.create(key="bad", name="Bad", cron="0 9 * * * 30", **fields)
    client = FakeDBOSClient()
    monkeypatch.setattr(
        "secondshift.runs.orchestration.schedules.new_dbos_client",
        lambda: client,
    )

    assert synchronize_schedules() == 1
    assert [item["schedule_name"] for item in client.applied] == [
        schedule_name(good.pk)
    ]
