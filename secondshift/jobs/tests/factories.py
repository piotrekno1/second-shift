from typing import Any

from secondshift.jobs.models import Job
from secondshift.repositories.models import Repository
from secondshift.repositories.tests.factories import make_repository


def make_job(
    repository: Repository | None = None, key: str = "review", **fields: Any
) -> Job:
    """A job whose skill sits at the usual path for its key. Without a
    repository, a new one in a new workspace.
    """
    repository = repository or make_repository()
    values: dict[str, Any] = {
        "name": key.replace("-", " ").title(),
        "skill_path": f".agents/skills/{key}/SKILL.md",
        "config_hash": "hash",
    }
    return Job.objects.create(
        workspace=repository.workspace,
        repository=repository,
        key=key,
        **(values | fields),
    )
