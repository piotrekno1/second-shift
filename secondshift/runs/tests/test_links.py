"""The run reference in what SecondShift leaves on GitHub."""

from typing import Any

import pytest
from django.test import override_settings

from secondshift.jobs.models import Job
from secondshift.jobs.tests.plans import stored_plan
from secondshift.repositories.models import Repository
from secondshift.runs.links import attribution_footer, run_footer, run_url, skill_link
from secondshift.runs.models import Run, Task
from secondshift.workspaces.models import Workspace


def run_at(pk: int) -> Run:
    repository = Repository(workspace=Workspace(slug="acme"))
    return Run(pk=pk, commit_sha="a" * 40, task=Task(repository=repository))


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:5173",
        "http://app.localhost",
        "http://127.0.0.1:8000",
        "http://[::1]:8000",
        "http://0.0.0.0:8000",
    ],
)
def test_a_dashboard_on_this_machine_is_named_not_linked(url: str) -> None:
    with override_settings(FRONTEND_URL=url):
        footer = attribution_footer("Opened", run_at(12))

    # "#12" would link to issue 12 on GitHub.
    assert footer == f"Opened by SecondShift from run 12 at {'a' * 12}."


@override_settings(FRONTEND_URL="https://secondshift.example.com/")
def test_a_reachable_dashboard_links_the_run() -> None:
    # The workspace is in the address, so the link opens in it.
    assert run_url(run_at(12)) == "https://secondshift.example.com/w/acme/runs/12"
    assert attribution_footer("Handed back", run_at(12)) == (
        "Handed back by SecondShift from "
        "[run 12](https://secondshift.example.com/w/acme/runs/12) at aaaaaaaaaaaa."
    )


def job_run(name: str = "Docs drift", source_type: str = "github", **job: Any) -> Run:
    repository = Repository(
        workspace=Workspace(slug="acme"), full_name="acme/web", source_type=source_type
    )
    return Run(
        pk=12,
        commit_sha="a" * 40,
        task=Task(repository=repository),
        job=Job(pk=3, name=name),
        execution_plan=stored_plan(job=job),
    )


def test_the_footer_links_the_skill_the_run_used() -> None:
    footer = run_footer("Opened", job_run(skill_path="skills/docs (v2)/SKILL.md"))

    assert footer.endswith(
        " Job: `Docs drift` ([skill](https://github.com/acme/web/blob/"
        f"{'a' * 40}/skills/docs%20%28v2%29/SKILL.md))."
    )


def test_a_shared_skill_links_its_own_repository() -> None:
    source = {"repository": "tools/skills", "commit_sha": "b" * 40}

    link = skill_link(job_run(skill_path="docs/SKILL.md", skill_source=source))

    url = f"https://github.com/tools/skills/blob/{'b' * 40}/docs/SKILL.md"
    assert link == f"[skill]({url})"


@pytest.mark.parametrize(
    "run",
    [job_run(skill_path=""), job_run(source_type="local")],
    ids=["written instructions", "local repository"],
)
def test_a_run_without_a_skill_on_github_links_none(run: Run) -> None:
    assert run_footer("Opened", run).endswith(" Job: `Docs drift`.")


def test_a_job_name_cannot_mention_or_link_anything() -> None:
    run = job_run("Ask `@acme/all`\n#12", skill_path="")

    assert run_footer("Opened", run).endswith(" Job: `Ask '@acme/all' #12`.")


def test_a_task_does_not_reveal_its_skill_or_name() -> None:
    source = {"repository": "acme/private-skills", "commit_sha": "b" * 40}
    run = job_run(skill_source=source)
    run.job = None

    assert skill_link(run) == ""
    assert run_footer("Opened", run) == attribution_footer("Opened", run)
