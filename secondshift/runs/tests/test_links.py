"""The run reference in what SecondShift leaves on GitHub."""

import pytest
from django.test import override_settings

from secondshift.repositories.models import Repository
from secondshift.runs.links import attribution_footer, run_url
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
