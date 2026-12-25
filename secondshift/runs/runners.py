"""The runner each run is pinned to.

A run is pinned to one runner when its session starts, and every later call for
the run goes there. Placement picks an active runner in the default pool that
offers what the run needs and has room, preferring the one with the most
free sessions. Runners in other pools take no runs until pools are routed. The
runners themselves are in `fleet.registry`.
"""

import time
from collections.abc import Callable

from django.db import transaction
from django.utils import timezone

from secondshift.connections.dao import known_credential_keys
from secondshift.fleet import dao as fleet_dao
from secondshift.fleet.models import Runner
from secondshift.fleet.registry import (
    DEFAULT_POOL,
    DEFAULT_RUNNER,
    UNREACHABLE_SECONDS,
    RunnerRegistryError,
    configured_runner_address,
    ensure_configured_runner,
    runner_client,
)
from secondshift.fleet.selection import (
    choose_runner,
    login_candidates,
    offers,
    placement_problem,
)
from secondshift.runner_protocol.client import HttpRunnerClient, get_runner_client
from secondshift.runner_protocol.environments import DEFAULT_ENVIRONMENT
from secondshift.runner_protocol.sessions import RunnerProtocolError
from secondshift.runs import dao
from secondshift.runs.execution.deadlines import run_deadline
from secondshift.runs.models import Run
from secondshift.runs.transitions import RunStopped

# How long a run waits between looks for a runner with room.
CAPACITY_POLL_SECONDS = 5


def remove_logins_from(runner: Runner) -> bool:
    """Ask the runner to delete every login copy it could hold.

    True once it confirmed each one. Copies live only on the runner, so this
    is the last chance to remove them through SecondShift.
    """
    try:
        with runner_client(runner) as client:
            for key in sorted(known_credential_keys()):
                response = client.send("DELETE", f"/v1/agent-credentials/{key.hex}")
                if response.status_code != 204:
                    return False
    except RunnerProtocolError:
        return False
    return True


def remove_runner(name: str, force: bool = False) -> bool:
    """Forget a runner. True when it confirmed it deleted its login copies.

    A runner that does not confirm is kept, unless forced. Then its
    agent-auth directory has to be deleted on the host by hand.
    """
    if name == DEFAULT_RUNNER and configured_runner_address() is not None:
        raise RunnerRegistryError(
            "The default runner comes from SECONDSHIFT_RUNNER_SERVICE_URL. "
            "Unset it first, or drain the runner instead."
        )
    runner = fleet_dao.find_runner(name)
    if runner is None:
        raise RunnerRegistryError(f"There is no runner named {name}.")
    if dao.runner_has_unfinished_runs(runner.pk):
        raise RunnerRegistryError(
            f"Runner {name} has unfinished runs. Drain it and wait for them."
        )
    removed = remove_logins_from(runner)
    if not removed and not force:
        raise RunnerRegistryError(
            f"Runner {name} did not confirm it deleted its cached agent logins. "
            "Make it reachable and try again, or force the removal and delete "
            "its agent-auth directory yourself."
        )
    if not fleet_dao.delete_runner(name):
        raise RunnerRegistryError(f"There is no runner named {name}.")
    return removed


def try_assign_runner(
    run_id: int,
    environment: str,
    credential_key: str | None = None,
    agents: bool = False,
) -> Runner | None:
    """Pin the run to a runner with room. None when every one is full.

    The run row and the candidate runners stay locked while choosing, so two
    workers never both take a runner's last session, and a step that is
    retried after a crash finds the runner it saved.
    """
    with transaction.atomic():
        # PostgreSQL can't lock the nullable side of a join, so the runner
        # is loaded on its own.
        run = dao.lock_run(run_id)
        if run.runner_id is not None:
            return run.runner
        if run.status in Run.FINISHED_STATUSES:
            raise RunStopped("The run was stopped.")
        runners = fleet_dao.lock_runners_in(
            DEFAULT_POOL, Runner.State.ACTIVE, UNREACHABLE_SECONDS
        )
        candidates = login_candidates(runners, credential_key, environment, agents)
        counts = dao.unfinished_run_counts([runner.pk for runner in candidates])
        runner = choose_runner(candidates, counts, environment, agents)
        if runner is not None:
            dao.update_run(run_id, runner=runner)
            if credential_key:
                fleet_dao.set_login_home(credential_key, runner)
        return runner


def assign_runner(run_id: int, sleep: Callable[[float], None] = time.sleep) -> Runner:
    """The runner this run is pinned to, choosing one the first time.

    While every runner that could take it is full, draining or not answering,
    it waits, up to the run's time limit. It fails at once when no runner could
    ever take it.
    """
    run = dao.get_run(run_id, "runner")
    # A retried step keeps its runner, whatever has changed since.
    if run.runner is not None:
        return run.runner
    environment = run.plan.runner.environment
    credential_key = run.plan.execution.credential_key
    # Claude Code and Codex run on the runner, and not every runner has them.
    agents = not run.plan.execution.backend.runs_in_worker
    deadline = run_deadline(run)
    while True:
        if problem := placement_problem(environment, agents):
            raise RuntimeError(problem)
        if runner := try_assign_runner(run_id, environment, credential_key, agents):
            return runner
        if timezone.now() >= deadline:
            raise RuntimeError("No runner had room before the run's time limit.")
        dao.add_event_once(run_id, "Waiting for a runner with room.", "info")
        sleep(CAPACITY_POLL_SECONDS)


def runner_client_for(run_id: int) -> HttpRunnerClient:
    """A client for the runner this run is pinned to.

    A run that started before runners were registered has none, and keeps
    using the configured runner.
    """
    runner = dao.get_run(run_id, "runner").runner
    if runner is None:
        return get_runner_client()
    return runner_client(runner)


def runner_for_login(credential_key: str) -> Runner | None:
    """The runner to check a login on: its home, so the check sees the copy
    its runs use.

    A login with no active home gets the active default-pool runner with the
    most free sessions, which becomes its home. None when every one is full,
    draining, down or not answering.
    """
    ensure_configured_runner()
    with transaction.atomic():
        runners = fleet_dao.lock_runners_in(
            DEFAULT_POOL, Runner.State.ACTIVE, UNREACHABLE_SECONDS
        )
        home = fleet_dao.login_home(credential_key)
        for runner in runners:
            # A check is short, so the home takes it even when full.
            if (
                home is not None
                and runner.pk == home.runner_id
                and offers(runner, DEFAULT_ENVIRONMENT, agents=True)
            ):
                return runner
        counts = dao.unfinished_run_counts([runner.pk for runner in runners])
        chosen = choose_runner(runners, counts, DEFAULT_ENVIRONMENT, agents=True)
        if chosen is not None:
            fleet_dao.set_login_home(credential_key, chosen)
        return chosen
