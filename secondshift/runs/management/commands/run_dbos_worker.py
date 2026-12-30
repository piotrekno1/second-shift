import logging
import os
import signal
import sys
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from types import FrameType

import djclick as click
from dbos import DBOS, DBOSClient
from django.conf import settings
from django.db import connections

from secondshift.connections.agents import retry_credential_cleanups
from secondshift.connections.mcp.client import refresh_built_in_tools
from secondshift.core.health import WORKER_REPORT_SECONDS, report_worker
from secondshift.fleet.registry import sync_configured_runner
from secondshift.jobs.autosync import request_moved_syncs, server_syncs
from secondshift.jobs.repository_sync import run_requested_syncs
from secondshift.mcp_server.audit import prune_tool_calls
from secondshift.repositories.github.check import check_due_sources
from secondshift.repositories.sources import prune_source_cache
from secondshift.runs.orchestration.catch_up import start_catch_up_runs
from secondshift.runs.orchestration.dbos_runtime import (
    launch_dbos_worker,
    new_dbos_client,
)
from secondshift.runs.orchestration.dispatch import (
    dispatch_waiting_tasks,
    recover_unqueued_runs,
)
from secondshift.runs.orchestration.durable import refresh_connections
from secondshift.runs.orchestration.periodic import PeriodicTask
from secondshift.runs.orchestration.reconciliation import (
    reconcile_delivery_retries,
    reconcile_terminal_workflows,
)
from secondshift.runs.orchestration.schedules import synchronize_schedules
from secondshift.runs.retention import prune_runs
from secondshift.runs.runner_health import (
    refresh_runners,
    stop_sessions_of_stopped_runs,
)
from secondshift.triggers.polling import find_pull_requests
from secondshift.triggers.review_statuses import post_review_statuses
from secondshift.triggers.waiting import start_waiting_requests

logger = logging.getLogger(__name__)

PRUNE_INTERVAL_SECONDS = 24 * 60 * 60
# How often to look for GitHub connections due for their daily check.
SOURCE_CHECK_POLL_SECONDS = 60 * 60
# How often to ask the runner again to remove logins it kept.
CREDENTIAL_CLEANUP_SECONDS = 60
# How often to register the configured runner again, should the first try fail.
RUNNER_SYNC_SECONDS = 60 * 60
# How often to check each runner: that it answers, and which environments it
# offers.
RUNNER_CHECK_SECONDS = 60
# How often to stop the sessions of runs someone stopped.
STOPPED_SESSION_SECONDS = 2
# How often to bring the reviews' commit statuses on GitHub up to date.
REVIEW_STATUS_SECONDS = 5
# How often each loop wakes. Requested syncs start within this, and the other
# tasks wait for their own interval.
TICK_SECONDS = 1


def remove_cached_logins() -> None:
    if removed := retry_credential_cleanups():
        logger.info("removed %s cached agent login(s) from the runners", removed)


def find_new_commits() -> None:
    if requested := request_moved_syncs():
        logger.info("found new commits in %s repository(s)", requested)


def run_syncs() -> None:
    if synced := run_requested_syncs():
        logger.info("synced %s repository(s)", synced)


def look_for_pull_requests() -> None:
    if started := find_pull_requests():
        logger.info("started %s review(s) of new commits", started)


def worker_tasks(client: DBOSClient, every_pass: float) -> list[PeriodicTask]:
    """What the worker repeats, in the order it runs them on each pass.

    `every_pass` is the interval of the tasks that keep runs moving.
    """

    def reconcile() -> None:
        if count := reconcile_terminal_workflows(client):
            logger.warning("reconciled %s run(s) from terminal DBOS workflows", count)
        if count := reconcile_delivery_retries(client):
            logger.warning("failed %s delivery retry(s) that stopped early", count)

    def schedules() -> None:
        logger.debug("synchronized %s DBOS schedule(s)", synchronize_schedules(client))

    def prune() -> None:
        logger.info("pruned %s run(s) past retention", prune_runs(client=client))
        logger.info("pruned %s MCP tool call(s) past retention", prune_tool_calls())
        cache = prune_source_cache()
        logger.info(
            "pruned %s snapshot(s) and %s mirror(s) from the source cache, %s bytes",
            cache.snapshots,
            cache.mirrors,
            cache.bytes,
        )

    def sources() -> None:
        if checked := check_due_sources():
            logger.info("checked %s GitHub connection(s)", checked)

    return [
        # Settings own the default runner's address. Running first keeps the
        # registry current after a restart that changed it.
        PeriodicTask(
            "register the configured runner",
            every=RUNNER_SYNC_SECONDS,
            run=sync_configured_runner,
        ),
        PeriodicTask("report", every=WORKER_REPORT_SECONDS, run=report_worker),
        # Placement sends a run only to a runner that answers and offers its
        # environment, pages read the environments it stores, logins are
        # sealed only to a runner's pinned key, and runs on a runner that
        # stopped answering fail.
        PeriodicTask(
            "refresh runners",
            every=RUNNER_CHECK_SECONDS,
            run=refresh_runners,
        ),
        PeriodicTask(
            "stop sessions of stopped runs",
            every=STOPPED_SESSION_SECONDS,
            run=stop_sessions_of_stopped_runs,
        ),
        PeriodicTask("reconcile runs", every=every_pass, run=reconcile),
        PeriodicTask(
            "dispatch waiting tasks", every=every_pass, run=dispatch_waiting_tasks
        ),
        PeriodicTask(
            "queue unqueued runs", every=every_pass, run=recover_unqueued_runs
        ),
        PeriodicTask(
            "start waiting trigger requests",
            every=every_pass,
            run=start_waiting_requests,
        ),
        PeriodicTask("start catch-up runs", every=every_pass, run=start_catch_up_runs),
        PeriodicTask("sync schedules", every=every_pass, run=schedules),
        PeriodicTask("prune runs", every=PRUNE_INTERVAL_SECONDS, run=prune),
        PeriodicTask(
            "check GitHub connections",
            every=SOURCE_CHECK_POLL_SECONDS,
            run=sources,
        ),
        PeriodicTask(
            "refresh built-in MCP tools",
            every=SOURCE_CHECK_POLL_SECONDS,
            run=refresh_built_in_tools,
        ),
        PeriodicTask(
            "remove cached agent logins",
            every=CREDENTIAL_CLEANUP_SECONDS,
            run=remove_cached_logins,
        ),
    ]


def repository_tasks() -> list[PeriodicTask]:
    """What the repository thread repeats, in order.

    A Git fetch, a mirror lock or a linked skill can take minutes. On their
    own thread they never hold back dispatch, schedule updates or recovery.
    One thread runs every sync, so a repository's syncs stay in order.
    """
    return [
        PeriodicTask(
            "find new commits",
            every=settings.REPOSITORY_SYNC_INTERVAL_SECONDS,
            run=find_new_commits,
            enabled=server_syncs,
        ),
        PeriodicTask(
            "look for pull requests",
            every=settings.REPOSITORY_SYNC_INTERVAL_SECONDS,
            run=look_for_pull_requests,
            enabled=server_syncs,
        ),
        # Resync, adding a repository and new commits all ask for a sync.
        PeriodicTask("run requested syncs", every=0, run=run_syncs),
    ]


def status_tasks() -> list[PeriodicTask]:
    """What the status thread repeats. Waiting for GitHub here never holds back
    dispatch, and a long Git fetch never holds back a status."""
    return [
        PeriodicTask(
            "post review statuses",
            every=REVIEW_STATUS_SECONDS,
            run=post_review_statuses,
        )
    ]


def run_until_stopped(tasks: list[PeriodicTask], stopped: threading.Event) -> None:
    """Repeat the tasks on this thread until `stopped` is set."""
    try:
        while not stopped.is_set():
            refresh_connections()
            for task in tasks:
                task.run_if_due()
            stopped.wait(TICK_SECONDS)
    finally:
        connections.close_all()


def start_thread(
    name: str, tasks: list[PeriodicTask], stopped: threading.Event
) -> threading.Thread:
    """Start these tasks beside the main loop.

    The thread is a daemon, so a fetch in flight never keeps a stopping
    worker alive. The OS drops the mirror's lock with the process, and a sync
    cut short is still requested, so the next worker runs it again.
    """
    thread = threading.Thread(
        target=run_until_stopped,
        args=(tasks, stopped),
        name=name,
        daemon=True,
    )
    thread.start()
    return thread


class StopWorker(BaseException):
    """Raised on the main thread by SIGTERM, so blocking work ends right away.

    It is a BaseException so periodic tasks that catch Exception can't keep it.
    """


def stop(signum: int, frame: FrameType | None) -> None:
    # A handler must not take a lock. Setting a threading.Event does, and a
    # second SIGTERM arriving inside that call deadlocked the worker, holding
    # a repository's mirror lock. process-compose and uv run both send one.
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    raise StopWorker


def end_running_workflows(before: set[threading.Thread]) -> None:
    """End the process if workflows still run after DBOS stopped waiting.

    Python would wait for their threads, which can take as long as a run.
    Meanwhile a new worker resumes the same workflows, so both would run
    them. DBOS keeps each finished step, so the next worker picks up from
    there.
    """
    left = [
        thread
        for thread in threading.enumerate()
        if thread.is_alive() and not thread.daemon and thread not in before
    ]
    if not left:
        return
    logger.warning(
        "Stopping with %d workflow threads still running. The next worker "
        "resumes their workflows.",
        len(left),
    )
    logging.shutdown()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(1 if sys.exc_info()[0] else 0)


@click.command()
@click.option("--sync-interval", type=int, default=15, show_default=True)
@click.option("--ready-file", type=click.Path(path_type=Path), hidden=True)
def command(sync_interval: int, ready_file: Path | None) -> None:
    """Run the DBOS worker and the tasks that keep runs and repositories moving."""
    before = set(threading.enumerate())
    stopped = threading.Event()
    # Each cleanup runs when the worker stops, last registered first, even if
    # one before it failed.
    with ExitStack() as cleanup:
        cleanup.callback(end_running_workflows, before)
        previous = signal.signal(signal.SIGTERM, stop)
        cleanup.callback(signal.signal, signal.SIGTERM, previous)
        cleanup.callback(DBOS.destroy, workflow_completion_timeout_sec=10)
        try:
            launch_dbos_worker()
            click.echo("DBOS worker started")
            client = new_dbos_client()
            cleanup.callback(client.destroy)
            tasks = worker_tasks(client, every_pass=sync_interval)
            cleanup.callback(stopped.set)
            start_thread("repository syncs", repository_tasks(), stopped)
            start_thread("review statuses", status_tasks(), stopped)
            if ready_file is not None:
                ready_file.touch(mode=0o600)
            while True:
                # The periodic tasks run on this thread, outside any request.
                refresh_connections()
                for task in tasks:
                    task.run_if_due()
                # Not stopped.wait: SIGTERM raises StopWorker here, and an
                # Event would take a lock that the raise could leave held.
                time.sleep(TICK_SECONDS)
        except (KeyboardInterrupt, StopWorker):
            click.echo("Stopping DBOS worker")
