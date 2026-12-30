import logging
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from dbos import DBOS
from django.db import transaction
from django.utils import timezone

from secondshift.connections.agents import run_login_check
from secondshift.connections.dao import connection_binding, get_connection
from secondshift.connections.usage_pauses import pause_problem
from secondshift.connections.webhooks import deliver_webhook
from secondshift.jobs.dao import scheduled_job
from secondshift.jobs.readiness import execution_problems
from secondshift.jobs.scheduling import next_occurrence
from secondshift.repositories.dao import lock_repository
from secondshift.repositories.external_skills import skill_snapshot
from secondshift.repositories.github.access import github_access
from secondshift.repositories.models import Repository
from secondshift.repositories.sources import source_snapshot
from secondshift.runner_protocol.sandbox import SANDBOX_SKILL_DIR
from secondshift.runner_protocol.sessions import RunnerSessionSpec
from secondshift.runs.artifacts import read_output_excerpt, store_collection
from secondshift.runs.comment_delivery import comment_on_run_pull_request
from secondshift.runs.constants import (
    CHECK_AGENT_LOGIN_WORKFLOW,
    EVENT_PHASE,
    EXECUTE_RUN_WORKFLOW,
    RETRY_COMMENT_WORKFLOW,
    RETRY_HAND_BACK_WORKFLOW,
    RETRY_ISSUES_WORKFLOW,
    RETRY_NOTIFICATION_WORKFLOW,
    RETRY_PULL_REQUEST_WORKFLOW,
    SCHEDULED_JOB_WORKFLOW,
    RunPhase,
    RunSandbox,
    RunStart,
)
from secondshift.runs.dao import (
    add_event,
    add_session_cleanup,
    fail_notification_delivery,
    finish_delivery,
    get_run,
    leave_queue,
    notification_delivery,
    update_run,
)
from secondshift.runs.execution.budgets import Budget, budget_reached_message
from secondshift.runs.execution.connection_calls import (
    record_failure,
    record_success,
)
from secondshift.runs.execution.deadlines import (
    run_deadline,
    run_timeout_seconds,
    timeout_failure,
)
from secondshift.runs.execution.mcp_sessions import close_run_mcp_sessions
from secondshift.runs.execution.result import AgentResult
from secondshift.runs.execution.run import execute_agent_run
from secondshift.runs.hand_back_delivery import hand_back_run_issue
from secondshift.runs.history import pack_earlier_files
from secondshift.runs.issue_delivery import open_run_issues
from secondshift.runs.models import Run, RunDelivery, RunFailure
from secondshift.runs.orchestration import durable
from secondshift.runs.orchestration.admission import task_admission_problem
from secondshift.runs.orchestration.reconciliation import (
    WorkflowStatus,
    mark_run_terminal,
)
from secondshift.runs.publishing import publish_run
from secondshift.runs.pull_request import (
    conversation_message,
    pack_pull_request,
    packed_message,
)
from secondshift.runs.reporting.collection import collection_summary
from secondshift.runs.reporting.failures import (
    StageFailure,
    failure_metadata,
    setup_failure,
    setup_output_tail,
    stage_failure,
)
from secondshift.runs.reporting.notifications import (
    notification_targets,
    run_report_payload,
)
from secondshift.runs.runners import assign_runner, runner_client_for, runner_for_login
from secondshift.runs.services import create_scheduled_run
from secondshift.runs.stopping import require_unfinished, was_stopped
from secondshift.runs.transitions import RunStopped, finish_run, mark_running
from secondshift.runs.usage_waits import note_wait
from secondshift.workspaces.monthly_limit import monthly_limit_problem
from secondshift.workspaces.server_settings import isolation_label

logger = logging.getLogger(__name__)


@durable.step(name="secondshift.create_scheduled_run")
@transaction.atomic
def create_scheduled_run_step(scheduled_time: datetime, context: Any) -> int | None:
    job_id = int(context["job_id"])
    job = scheduled_job(job_id)
    if job is None:
        logger.info("skipping ineligible scheduled job %s", job_id)
        return None

    run = create_scheduled_run(job, scheduled_time, workflow_id=DBOS.workflow_id or "")
    job.next_run_at = next_occurrence(job, after=scheduled_time)
    job.save(update_fields=["next_run_at", "updated_at"])
    if run is None:
        logger.info(
            "skipped scheduled job %s: a run has not finished, or its "
            "subscription has no usage left",
            job_id,
        )
        return None
    return run.pk


class RunNotReadyError(RuntimeError):
    """The run's access plan was not ready, or a limit was reached.

    A RuntimeError, so its message, which SecondShift writes, shows in the summary.
    """


@durable.step(name="secondshift.mark_run_started")
@transaction.atomic
def mark_run_started_step(run_id: int) -> bool:
    """Start a queued run. Raises RunNotReadyError before any work is done.

    False when it should not run now: it was stopped, or waits for usage.
    """
    run = get_run(run_id, "task")
    if run.job_id is None:
        repository = lock_repository(run.task.repository_id)
        run.refresh_from_db()
        if problem := task_admission_problem(run, repository):
            mark_run_terminal(
                run.pk,
                Run.Status.FAILED,
                problem,
                workflow_status=WorkflowStatus.NOT_ADMITTED,
            )
            return False
    if run.status == Run.Status.RUNNING and run.dbos_workflow_id == DBOS.workflow_id:
        # The application commit may precede DBOS persisting this step's result.
        return True
    plan = run.plan
    if run.status == Run.Status.QUEUED and not plan.ready:
        # A scheduled tick creates the run even when the job lost its access.
        problems = execution_problems(run.repository, plan)
        raise RunNotReadyError(
            " ".join(problems) or "The frozen execution plan is not ready."
        )
    if (
        run.status == Run.Status.QUEUED
        and plan.model is not None
        and (problem := monthly_limit_problem(run.repository.workspace))
    ):
        # The limit was reached while the run waited in the queue.
        raise RunNotReadyError(problem)
    if (
        run.status == Run.Status.QUEUED
        and run.started_by != RunStart.MANUAL
        and pause_problem(run.agent_connection_id, plan.execution.model)
    ):
        # Usage ran out while the run was queued. The worker queues it again.
        leave_queue(run.pk)
        note_wait(run)
        return False
    started = mark_running(run_id, DBOS.workflow_id or run.dbos_workflow_id)
    if started:
        add_event(run_id, "Run started.")
    return bool(started)


@durable.step(name="secondshift.record_run_event")
def record_run_event_step(
    run_id: int, message: str, phase: RunPhase | None = None
) -> None:
    add_event(run_id, message, metadata={EVENT_PHASE: phase} if phase else None)


@durable.step(
    name="secondshift.prepare_source",
    retries_allowed=True,
    max_attempts=3,
)
def prepare_source_step(run_id: int) -> None:
    """Build the snapshot of the run's commit, fetching it if needed."""
    run = get_run(run_id, "job__repository", "task__repository")
    repository = run.repository
    if repository.source_type != Repository.SourceType.LOCAL:
        # Lost access stops the run here, even if the snapshot is cached.
        github_access(repository)
    snapshot = source_snapshot(repository, run.commit_sha)
    add_event(
        run.pk,
        f"Checked out the repository at {run.commit_sha[:12]} "
        f"({snapshot.size_bytes / (1024 * 1024):.1f} MiB compressed).",
    )
    job = run.plan.job
    if source := job.skill_source:
        skill_snapshot(
            repository.workspace_id,
            source.repository,
            job.skill_path,
            source.commit_sha,
        )
        add_event(
            run.pk,
            f"Fetched the skill {job.skill_path} from {source.repository} "
            f"at {source.commit_sha[:12]}. The sandbox reads it at "
            f"{SANDBOX_SKILL_DIR}.",
        )


@durable.step(
    name="secondshift.start_runner_session",
    retries_allowed=True,
    max_attempts=3,
)
def start_runner_session_step(run_id: int) -> str:
    run = get_run(run_id, "job__repository", "task__repository")
    plan = run.plan
    if plan.repository.config_sha != run.commit_sha:
        raise RuntimeError("The run commit does not match its execution plan.")
    require_unfinished(run.pk)
    snapshot = source_snapshot(run.repository, run.commit_sha)
    assign_runner(run.pk)
    with runner_client_for(run.pk) as client:
        client.upload_source(snapshot.sha256, snapshot.path)
        with tempfile.TemporaryDirectory(prefix="secondshift-inputs-") as folder:
            archive = Path(folder) / "history.tar.gz"
            history = pack_earlier_files(run, archive)
            if history is not None:
                client.upload_source(history.sha256, archive)
            archive = Path(folder) / "pull_request.tar.gz"
            pull_request = pack_pull_request(run, archive)
            if pull_request is not None:
                client.upload_source(pull_request.sha256, archive)
        if history is not None or pull_request is not None:
            inputs = run.inputs.model_copy(
                update={
                    "history_files": history.files if history else None,
                    "pull_request": pull_request.files if pull_request else None,
                }
            )
            update_run(run.pk, input_snapshot=inputs.stored())
        if pull_request is not None:
            add_event(run.pk, packed_message(pull_request.files))
        if conversation := run.inputs.conversation:
            add_event(
                run.pk,
                conversation_message(conversation),
                level="warning" if conversation.problem else "info",
            )
        skill_sha256 = ""
        if source := plan.job.skill_source:
            skill = skill_snapshot(
                run.repository.workspace_id,
                source.repository,
                plan.job.skill_path,
                source.commit_sha,
            )
            client.upload_source(skill.sha256, skill.path)
            skill_sha256 = skill.sha256
        started = client.start(
            RunnerSessionSpec(
                run_id=run.pk,
                session_key=run.runner_session_key.hex,
                repository=plan.repository.full_name,
                commit_sha=run.commit_sha,
                environment=plan.runner.environment,
                source_sha256=snapshot.sha256,
                collect_changes=plan.runner.collect_changes,
                history_sha256=history.sha256 if history is not None else "",
                skill_sha256=skill_sha256,
                pull_request_sha256=pull_request.sha256 if pull_request else "",
                setup=plan.runner.setup,
                time_limit_seconds=run_timeout_seconds(run),
                agent=plan.execution.backend,
            )
        )
        try:
            require_unfinished(run.pk)
        except RunStopped:
            # Stopped while the session started, maybe after the worker had
            # already tried to stop it.
            client.stop(started.session_id)
            raise
    # Recorded per run: the runner's own record changes with its backend.
    update_run(run.pk, sandbox_runtime=started.sandbox or RunSandbox.ISOLATED_RUNNER)
    message = "Sandbox started without network access."
    if started.sandbox:
        message += f" Isolation: {isolation_label(started.sandbox)}."
    add_event(run.pk, message)
    return started.session_id


@durable.step(
    name="secondshift.run_setup_command",
    retries_allowed=True,
    max_attempts=3,
)
def run_setup_step(run_id: int, session_id: str, index: int) -> str:
    """Run one setup command. Returns why it failed, or nothing.

    The runner keeps each result, so a retried step never runs it twice.
    """
    command = get_run(run_id).plan.runner.setup[index]
    with runner_client_for(run_id) as client:
        result = client.setup(session_id, index)
    failure = setup_failure(command, result)
    if not failure:
        add_event(
            run_id, f'Setup ran "{command}" with access to package registries only.'
        )
        return ""
    tail = setup_output_tail(result)
    add_event(
        run_id,
        f"Setup stopped: {failure}"
        + (f" Its output ends with:\n{tail}" if tail else ""),
        level="error",
    )
    return failure


def run_setup(run_id: int, session_id: str) -> None:
    """Install the job's dependencies before the agent starts."""
    for index in range(len(get_run(run_id).plan.runner.setup)):
        if failure := run_setup_step(run_id, session_id, index):
            raise RuntimeError(failure)


@durable.step(
    name="secondshift.collect_run_outputs",
    retries_allowed=True,
    max_attempts=3,
)
def collect_outputs_step(run_id: int, session_id: str) -> None:
    """Keep the agent's file changes and saved files before the sandbox goes."""
    run = get_run(run_id, "job", "task__repository")
    if run.status == Run.Status.CANCELED:
        # Someone stopped the run, so its sandbox and files are gone.
        return
    with tempfile.TemporaryDirectory(prefix="secondshift-collection-") as folder:
        archive = Path(folder) / "collection.tar.gz"
        with runner_client_for(run_id) as client:
            client.collect(session_id, archive)
        outputs = store_collection(run, archive)
    update_run(run_id, outputs=outputs.stored())
    if message := collection_summary(outputs):
        add_event(run_id, message)


@durable.step(name="secondshift.record_collection_failure")
def record_collection_failure_step(run_id: int) -> None:
    add_event(
        run_id,
        "The run's file changes and saved files could not be collected.",
        level="warning",
    )


def collect_outputs(run_id: int, session_id: str) -> None:
    # The report is already stored, so a failure here never changes the outcome.
    try:
        collect_outputs_step(run_id, session_id)
    except Exception:
        logger.warning("could not collect outputs for run %s", run_id)
        record_collection_failure_step(run_id)


@durable.step(
    name="secondshift.stop_runner_session",
    retries_allowed=True,
    max_attempts=3,
)
def stop_runner_session_step(run_id: int, session_id: str) -> None:
    with runner_client_for(run_id) as client:
        client.stop(session_id)


@durable.step(name="secondshift.queue_session_cleanup")
def queue_session_cleanup_step(run_id: int, session_id: str) -> None:
    """Keep a session its runner did not stop. The worker's runner check stops
    it once that runner answers."""
    run = get_run(run_id)
    if run.runner_id is not None:
        add_session_cleanup(run_id, run.runner_id, session_id)


@durable.step(name="secondshift.record_stop_failure")
def record_stop_failure_step(run_id: int) -> None:
    add_event(
        run_id,
        "The runner did not stop the session. It will be stopped once the "
        "runner answers.",
        level="warning",
    )


def stop_finished_session(run_id: int, session_id: str) -> None:
    """Stop the session of a run whose agent has finished.

    The result is already in hand, so a failure here never changes the outcome.
    """
    try:
        stop_runner_session_step(run_id, session_id)
    except Exception:
        logger.exception("failed to stop runner session %s", session_id)
        queue_session_cleanup_step(run_id, session_id)
        record_stop_failure_step(run_id)


@durable.step(name="secondshift.close_mcp_sessions")
def close_mcp_sessions_step(run_id: int) -> None:
    close_run_mcp_sessions(run_id)


def close_mcp_sessions(run_id: int) -> None:
    """End the run's MCP sessions. A failure here never changes the run."""
    try:
        close_mcp_sessions_step(run_id)
    except Exception:
        logger.exception("could not end MCP sessions of run %s", run_id)


@durable.step(name="secondshift.finish_run")
@transaction.atomic
def finish_run_step(run_id: int, stored: dict[str, Any]) -> bool:
    """Record the result. True when someone had stopped the run, so it stays
    canceled and nothing is delivered."""
    result = AgentResult.model_validate(stored)
    status = Run.Status.SUCCEEDED if result.succeeded else Run.Status.FAILED
    fields: dict[str, object] = {"exit_code": result.exit_code}
    if output := result.output:
        fields |= {
            "output_path": output.path,
            "output_size_bytes": output.size_bytes,
            "output_sha256": output.sha256,
            "output_truncated": output.truncated,
            "output_excerpt": read_output_excerpt(output.path),
        }
    run = finish_run(
        run_id,
        status,
        result.summary,
        only_from={Run.Status.RUNNING},
        fields=fields,
        failure=result.failure,
        reason=result.reason,
    )
    if run is None:
        # A replay, or the run was stopped while it ran. Its result stands.
        logger.info("run %s had already finished", run_id)
        return was_stopped(run_id)
    if reached := result.details.get("budget_reached"):
        add_event(
            run.pk,
            budget_reached_message(Budget(reached)),
            level="warning",
            metadata=result.details,
        )
    add_event(
        run.pk,
        "Run succeeded. The report is stored as the run's output."
        if result.succeeded
        else result.summary,
        level="info" if result.succeeded else "error",
        metadata={**result.details, EVENT_PHASE: RunPhase.DELIVERY},
    )
    return False


class RetryableDeliveryError(Exception):
    pass


@durable.step(name="secondshift.notification_targets")
def notification_targets_step(run_id: int) -> list[int]:
    return notification_targets(get_run(run_id, "job"))


@durable.step(
    name="secondshift.deliver_run_notification",
    retries_allowed=True,
    max_attempts=3,
)
def deliver_run_notification_step(run_id: int, connection_id: int) -> None:
    # One step per target, so a retry never re-sends to targets that succeeded.
    run = get_run(run_id, "job__repository", "task__repository")
    connection = get_connection(connection_id)
    delivery = notification_delivery(run, connection)
    if delivery.status == RunDelivery.Status.DELIVERED:
        return
    # A grant revoked or a connection disconnected since planning stops delivery,
    # including when a failed delivery is retried later.
    if connection_id not in notification_targets(run):
        finish_delivery(
            delivery, RunDelivery.Status.SKIPPED, "No longer approved.", announce=False
        )
        return
    result = deliver_webhook(connection, run_report_payload(run))
    if result.ok:
        record_success(run.pk, connection_id)
    else:
        record_failure(run.pk, connection_id, result.message)
    delivery.attempts += 1
    delivery.status_code = result.status_code
    if result.retryable:
        finish_delivery(
            delivery, RunDelivery.Status.RETRYING, result.message, announce=False
        )
        raise RetryableDeliveryError(result.message)
    finish_delivery(
        delivery,
        RunDelivery.Status.DELIVERED if result.ok else RunDelivery.Status.FAILED,
        result.message,
    )


@durable.step(name="secondshift.record_notification_failure")
def record_notification_failure_step(run_id: int, connection_id: int) -> None:
    binding = connection_binding(connection_id)
    # The last attempt's message stays, since it says why delivery failed.
    fail_notification_delivery(run_id, connection_id, timezone.now())
    add_event(
        run_id,
        f"Notification to {binding or 'a connection'} failed after retries.",
        level="warning",
        metadata={"connection_id": connection_id},
    )


def deliver_notification(run_id: int, connection_id: int) -> None:
    try:
        deliver_run_notification_step(run_id, connection_id)
    except Exception:
        logger.warning(
            "notification for run %s to connection %s failed",
            run_id,
            connection_id,
        )
        record_notification_failure_step(run_id, connection_id)


@durable.step(name="secondshift.publish_pull_request")
def publish_pull_request_step(run_id: int) -> None:
    publish_run(run_id)


@durable.workflow(name=RETRY_PULL_REQUEST_WORKFLOW)
def retry_pull_request_workflow(run_id: int) -> None:
    publish_pull_request_step(run_id)


@durable.step(name="secondshift.open_issues")
def open_issues_step(run_id: int) -> None:
    open_run_issues(run_id)


@durable.workflow(name=RETRY_ISSUES_WORKFLOW)
def retry_issues_workflow(run_id: int) -> None:
    open_issues_step(run_id)


@durable.step(name="secondshift.hand_back")
def hand_back_step(run_id: int) -> None:
    hand_back_run_issue(run_id)


@durable.workflow(name=RETRY_HAND_BACK_WORKFLOW)
def retry_hand_back_workflow(run_id: int) -> None:
    hand_back_step(run_id)


@durable.step(name="secondshift.comment_on_pull_request")
def comment_step(run_id: int) -> None:
    comment_on_run_pull_request(run_id)


@durable.workflow(name=RETRY_COMMENT_WORKFLOW)
def retry_comment_workflow(run_id: int) -> None:
    comment_step(run_id)


def deliver(run_id: int) -> None:
    """Publish first, so the notification can link to the pull request and issues."""
    try:
        publish_pull_request_step(run_id)
    except Exception:
        logger.exception("could not publish run %s", run_id)
    try:
        open_issues_step(run_id)
    except Exception:
        logger.exception("could not open issues for run %s", run_id)
    try:
        hand_back_step(run_id)
    except Exception:
        logger.exception("could not hand back an issue for run %s", run_id)
    try:
        # Only runs that ask for it have this step, so a run that started
        # before the step existed keeps its step numbers.
        run = get_run(run_id)
        if run.plan.comment_on_pull_request or run.inputs.review_fix:
            comment_step(run_id)
    except Exception:
        logger.exception("could not comment for run %s", run_id)
    notify(run_id)


def notify(run_id: int) -> None:
    # Delivery problems are recorded on the run but never change its outcome.
    for connection_id in notification_targets_step(run_id):
        deliver_notification(run_id, connection_id)


# No retries: each check uses a little of the plan's allowance.
@durable.step(name="secondshift.check_agent_login")
def check_agent_login_step(connection_id: int) -> None:
    run_login_check(connection_id, runner_for_login)


@durable.workflow(name=CHECK_AGENT_LOGIN_WORKFLOW)
def check_agent_login_workflow(connection_id: int) -> None:
    check_agent_login_step(connection_id)


@durable.workflow(name=RETRY_NOTIFICATION_WORKFLOW)
def retry_notification_workflow(run_id: int, connection_id: int) -> None:
    deliver_notification(run_id, connection_id)


@durable.step(name="secondshift.fail_run")
def fail_run_step(
    run_id: int, summary: str, failure: str, reason: str, details: dict[str, object]
) -> bool:
    """Fail the run. True when someone had stopped it, so it stays canceled."""
    failed = mark_run_terminal(
        run_id,
        Run.Status.FAILED,
        summary,
        workflow_status=WorkflowStatus.ERROR,
        metadata=details,
        failure=RunFailure(failure),
        reason=reason,
    )
    return not failed and was_stopped(run_id)


@durable.step(name="secondshift.acknowledge_review_fix")
def acknowledge_review_fix_step(run_id: int) -> None:
    comment_on_run_pull_request(run_id)


def execute_run(run_id: int) -> None:
    session_id: str | None = None
    deadline: datetime | None = None
    timeout: StageFailure | None = None
    stage = RunFailure.STARTING
    try:
        if not mark_run_started_step(run_id):
            return
        if get_run(run_id).inputs.review_fix:
            # Recover a missed acknowledgement after the submission commit.
            acknowledge_review_fix_step(run_id)
        stage = RunFailure.CHECKOUT
        prepare_source_step(run_id)
        stage = RunFailure.SANDBOX
        session_id = start_runner_session_step(run_id)
        stage = RunFailure.SETUP
        run_setup(run_id, session_id)
        stage = RunFailure.SKILL
        run = get_run(run_id, "job")
        record_run_event_step(
            run_id,
            f"Running {run.plan.job.skill_path or 'the submitted task'}.",
            RunPhase.AGENT,
        )
        deadline = run_deadline(run)
        timeout = timeout_failure(run)
        result = execute_agent_run(run, session_id)
        stage = RunFailure.FINISHING
        close_mcp_sessions(run_id)
        collect_outputs(run_id, session_id)
        finished_session, session_id = session_id, None
        stop_finished_session(run_id, finished_session)
        stopped = finish_run_step(run_id, result.model_dump(mode="json"))
    except Exception as error:
        if session_id is not None:
            try:
                stop_runner_session_step(run_id, session_id)
            except Exception:
                logger.exception("failed to stop runner session %s", session_id)
                queue_session_cleanup_step(run_id, session_id)
        close_mcp_sessions(run_id)
        details = failure_metadata(stage, error)
        timed_out = deadline is not None and timezone.now() >= deadline
        if stage == RunFailure.SKILL and timeout is not None and timed_out:
            # The skill stopped after its time limit, so the error is the model
            # call or tool call that hit the deadline.
            failure = timeout
            details["timed_out"] = True
        else:
            failure = stage_failure(stage, error)
        if fail_run_step(
            run_id, failure.summary, failure.kind, failure.reason, details
        ):
            # Stopping the session ended the run's work. Its status stands.
            return
        # A failed run notifies too, so a scheduled job never fails silently.
        try:
            deliver(run_id)
        except Exception:
            logger.exception("could not notify about failed run %s", run_id)
        raise
    if not stopped:
        deliver(run_id)


@durable.workflow(name=EXECUTE_RUN_WORKFLOW)
def execute_run_workflow(run_id: int) -> None:
    execute_run(run_id)


@durable.workflow(name=SCHEDULED_JOB_WORKFLOW)
def scheduled_job_workflow(scheduled_time: datetime, context: Any) -> None:
    run_id = create_scheduled_run_step(scheduled_time, context)
    if run_id is not None:
        execute_run(run_id)
