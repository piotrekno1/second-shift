import re
from pathlib import Path

import pytest

from secondshift.jobs.manifest import load_manifest

DRAFTING = ["docs-drift", "code-simplifier"]


@pytest.mark.parametrize("name", DRAFTING)
def test_a_skill_searches_for_the_title_its_draft_gets(name: str) -> None:
    """The report's heading titles the draft. Without a match, drafts pile up."""
    text = Path(f"examples/{name}/.agents/skills/{name}/SKILL.md").read_text()

    [searched] = re.findall(r'is:pr is:open in:title "([^"]+)"', text)
    assert f"heading `# {searched}`" in " ".join(text.split())


@pytest.mark.parametrize("name", DRAFTING)
def test_the_root_job_can_find_its_open_draft(name: str) -> None:
    job = load_manifest(Path(".secondshift.yaml")).jobs[name]

    assert job.open_pull_request
    [github] = job.requires.mcps
    assert "search_pull_requests" in github.tools


def test_the_quick_start_job_runs_without_github() -> None:
    """The README has people run docs-drift before they connect anything."""
    job = load_manifest(Path(".secondshift.yaml")).jobs["docs-drift"]

    assert not any(need.required for need in job.requires.mcps)
