from typing import Any

from django.utils import timezone

from secondshift.jobs.models import Job
from secondshift.jobs.tests.plans import stored_plan
from secondshift.runs.constants import RunStart
from secondshift.runs.dao import create_task
from secondshift.runs.models import Run


def make_run(job: Job, **fields: Any) -> Run:
    """A scheduled run of this job with a ready plan. Fields override."""
    values: dict[str, Any] = {
        "started_by": RunStart.SCHEDULE,
        "scheduled_for": timezone.now(),
    }
    if "task" not in fields:
        values["task"] = create_task(repository=job.repository)
    if "execution_plan" not in fields:
        values["execution_plan"] = stored_plan()
    return Run.objects.create(job=job, **(values | fields))
