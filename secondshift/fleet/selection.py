"""Which runner fits, given what each offers and how many runs it has.

Nothing here reads a run. The caller counts the runs on each runner.
"""

import math

from secondshift.fleet import dao
from secondshift.fleet.models import Runner
from secondshift.fleet.registry import DEFAULT_POOL, ensure_configured_runner
from secondshift.runner_protocol.environments import DEFAULT_ENVIRONMENT


def offers(runner: Runner, environment: str, agents: bool = False) -> bool:
    """Whether the runner offers this environment, and Claude Code and Codex
    when the run needs them. Unknown counts as yes, so a runner that has not
    answered yet is not left out; it refuses what it lacks."""
    if agents and runner.agents is False:
        return False
    return (
        environment == DEFAULT_ENVIRONMENT
        or runner.environments is None
        or environment in runner.environments
    )


def free_sessions(runner: Runner, unfinished: int) -> float:
    if runner.max_sessions is None:
        return math.inf
    return runner.max_sessions - unfinished


def choose_runner(
    runners: list[Runner],
    counts: dict[int, int],
    environment: str,
    agents: bool = False,
) -> Runner | None:
    """The runner with the most free sessions that offers what the run needs.

    Ties go to the oldest runner. None when every such runner is full.
    """
    fitting = [
        runner
        for runner in runners
        if offers(runner, environment, agents)
        and free_sessions(runner, counts.get(runner.pk, 0)) > 0
    ]
    if not fitting:
        return None
    return min(
        fitting,
        key=lambda runner: (
            -free_sessions(runner, counts.get(runner.pk, 0)),
            runner.pk,
        ),
    )


def placement_problem(environment: str, agents: bool = False) -> str:
    """Why no runner could ever take this run, or nothing when one could.

    Waiting helps a runner that is full, draining or not answering, but not a
    missing one.
    """
    ensure_configured_runner()
    if not dao.all_runners():
        return (
            "No runner is registered. Set SECONDSHIFT_RUNNER_SERVICE_URL "
            "or add one with secondshift runners add."
        )
    pool = dao.runners_in_pool(DEFAULT_POOL)
    if not pool:
        return "No runner is in the default pool."
    if not any(offers(runner, environment) for runner in pool):
        return f"No runner offers the {environment} environment."
    if not any(offers(runner, environment, agents) for runner in pool):
        return (
            f"No runner with the {environment} environment can run Claude Code "
            "or Codex."
        )
    return ""


def login_candidates(
    active: list[Runner],
    credential_key: str | None,
    environment: str,
    agents: bool = False,
) -> list[Runner]:
    """The runners a run may go to, given the subscription login it uses.

    A login's runs go to its home runner while that runner is active,
    answering, and offers what the run needs. Otherwise the login moves, and
    the runner chosen becomes its home. Codex may then need a reconnect, since the old home kept
    the tokens it last refreshed.
    """
    if not credential_key:
        return active
    home = dao.login_home(credential_key)
    if home is None:
        return active
    homes = [runner for runner in active if runner.pk == home.runner_id]
    if homes and offers(homes[0], environment, agents):
        return homes
    return active
