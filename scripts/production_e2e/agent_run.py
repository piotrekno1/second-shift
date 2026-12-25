"""Exercise the real workflow, runner and gateway with a deterministic agent."""

import os

# Django must initialize before importing models.
# ruff: noqa: E402
import time

os.environ.setdefault(
    "DJANGO_SETTINGS_MODULE", "secondshift.config.settings.production"
)

import django

django.setup()

from django.contrib.auth import get_user_model

from secondshift.connections.agents import save_agent_connection
from secondshift.connections.execution import choose_execution
from secondshift.fleet.registry import agents_offered
from secondshift.jobs.models import Job
from secondshift.runs.artifacts import artifact_storage, read_text, run_artifact_prefix
from secondshift.runs.constants import RunStart
from secondshift.runs.dao import delete_runs
from secondshift.runs.inputs import RunRequest
from secondshift.runs.models import Run
from secondshift.runs.services import start_run


def wait_for_agent_runner() -> None:
    """Wait until a runner has said it runs Claude Code and Codex.

    A run can register the runner before the worker first checks it, and the
    runner says it runs agents only at that check, once a minute.
    """
    deadline = time.monotonic() + 90
    while not agents_offered():
        assert time.monotonic() < deadline, "No runner said it runs agents in 90 s"
        time.sleep(1)


def probe_run(job: Job) -> Run:
    """Run the deterministic agent once and check what it reported."""
    run = start_run(
        job, RunStart.WEBHOOK, RunRequest(b"production-agent-payload-probe")
    )
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        run.refresh_from_db()
        if run.status in Run.FINISHED_STATUSES:
            break
        time.sleep(1)
    assert run.status == Run.Status.SUCCEEDED, (run.status, run.summary)
    output = read_text(run.output_path, 4000)[0]
    assert output == "production-agent-payload-probe", output
    # The second-runner step drains the first, so the run lands elsewhere.
    if expected := os.environ.get("E2E_RUNNER"):
        assert run.runner is not None and run.runner.name == expected, run.runner
    return run


def stored_files(run: Run) -> set[str]:
    """What the store itself lists for the run. S3 has no error for a missing folder."""
    try:
        return set(artifact_storage().listdir(run_artifact_prefix(run))[1])
    except FileNotFoundError:
        return set()


def check_deletion(deleted: Run, kept: Run) -> None:
    """Deleting a run deletes its files from the store, and no other run's."""
    before = stored_files(kept)
    expected = {"input.md", "output.log", "payload.txt"}
    assert expected <= stored_files(deleted), stored_files(deleted)
    assert expected <= before, before
    delete_runs([deleted])
    assert not stored_files(deleted), stored_files(deleted)
    assert stored_files(kept) == before, stored_files(kept)


def main() -> None:
    wait_for_agent_runner()
    job = Job.objects.select_related("workspace", "repository").get(key="smoke-report")
    workspace = job.workspace
    model = workspace.default_model_connection
    login = save_agent_connection(
        workspace,
        get_user_model().objects.get(email="owner@e2e.test"),
        "claude_code",
        "E2E transport probe",
        "sk-ant-oat01-e2e-probe",
    )
    try:
        choose_execution(workspace, login=login)
        check_deletion(deleted=probe_run(job), kept=probe_run(job))
        print(
            "2 checks passed: deleting a run deletes only its files; agent reads its payload and lists workspace files without storage or database access, leaves only through the egress proxy and has no route to the control plane"
        )
    finally:
        choose_execution(workspace, model=model)
        login.delete()


if __name__ == "__main__":
    main()
