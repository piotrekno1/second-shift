from secondshift.agent.image.outcomes import cache_reads, usage_budget
from secondshift.connections.usage_pauses import paused_until
from secondshift.fleet.dao import several_runners
from secondshift.github.urls import blob_url, pull_request_url
from secondshift.runs.constants import (
    COMMAND_CALL,
    EVENT_COMMAND_LINE,
    EVENT_DURATION,
    EVENT_FAILURE_KIND,
    EVENT_OUTPUT_TAIL,
    EVENT_PHASE,
    EVENT_REASON,
    EVENT_REMOTE_REASON,
    EVENT_RESULT_BYTES,
    EVENT_TOOL,
    MISSING_COMMAND,
    RunPhase,
    RunStart,
)
from secondshift.runs.dao import run_events
from secondshift.runs.deliveries import retryable
from secondshift.runs.models import Run, RunDelivery, RunEvent, RunFailure
from secondshift.runs.outputs import RunOutputs
from secondshift.runs.reporting.failures import (
    TOOL_RULE_NEXT_STEP,
    describe_failure,
    model_provider_next_step,
)
from secondshift.runs.scheduling import refusal as schedule_refusal
from secondshift.runs.schemas import (
    RunAccessNeedSchema,
    RunChangesSchema,
    RunDeliverySchema,
    RunDetailSchema,
    RunEventSchema,
    RunFailureSchema,
    RunFileName,
    RunFileSchema,
    RunIssueSchema,
    RunPullRequestSchema,
    RunSavedFileSchema,
    RunSchema,
    RunSkillSourceSchema,
    RunSkippedFileSchema,
    TaskSubmissionSchema,
)
from secondshift.runs.usage_waits import waits_for_usage
from secondshift.workspaces.limits import RunLimit


def run_failure(run: Run) -> RunFailureSchema | None:
    if run.status == Run.Status.CANCELED:
        return RunFailureSchema(
            label="Canceled", reason=run.summary or "The run was canceled."
        )
    if run.status != Run.Status.FAILED:
        return None
    view = describe_failure(run)
    connection_id, login_id, next_step = None, None, ""
    if run.failure == RunFailure.MODEL_PROVIDER and run.agent_connection_id:
        # The reason already says whether to reconnect or wait for usage.
        login_id = run.agent_connection_id
        next_step = "Open the run's subscription on Models."
    elif run.failure == RunFailure.MODEL_PROVIDER:
        model = run.plan.model
        connection_id = model.connection_id if model else None
        name = (model.connection_name if model else "") or "the model connection"
        if run.plan.execution.backend.runs_in_worker:
            next_step = model_provider_next_step(view.reason, name)
        else:
            # The reason already says what to do.
            next_step = f"Open {name} on Models."
    elif run.failure == RunFailure.TOOL_RULE:
        next_step = TOOL_RULE_NEXT_STEP
    return RunFailureSchema(
        label=view.label,
        reason=view.reason,
        limit=run.failure in (RunFailure.BUDGET, RunFailure.TIMEOUT),
        connection_id=connection_id,
        login_id=login_id,
        next_step=next_step,
    )


def run_pull_request(run: Run) -> RunPullRequestSchema | None:
    if run.started_by == RunStart.WEBHOOK or not run.repository.is_github:
        return None
    number = run.inputs.subject_pull_request
    if number is None:
        return None
    url = pull_request_url(run.repository.full_name, number)
    return RunPullRequestSchema(number=number, url=url)


def run_models(run: Run) -> list[str]:
    """The models that ran, the agent's own first.

    The built-in agent and its sub-agents call only the plan's model. A CLI's
    run keeps the ones it reported. One that reported none shows the model
    chosen for the key or login, if any.
    """
    plan = run.plan
    models = getattr(run, "agent_models", None)
    reported = not plan.execution.backend.runs_in_worker
    if reported and isinstance(models, list) and models:
        return [str(name) for name in models]
    model = plan.model.default_model if plan.model else plan.execution.model
    return [model] if model else []


def serialize_run(run: Run) -> RunSchema:
    # The gateway metered the run. Claude Code and Codex report their own usage.
    api = run.plan.execution.backend.runs_in_worker
    models = run_models(run)
    input_tokens = getattr(run, "model_input_tokens", None) or 0
    output_tokens = getattr(run, "model_output_tokens", None) or 0
    tokens = getattr(run, "model_tokens", None) or 0
    cached_tokens = getattr(run, "model_cache_read_tokens", None) or 0
    budget_tokens = getattr(run, "model_budget_tokens", None) or 0
    requests = getattr(run, "model_requests", None) or 0
    max_turns = run.plan.limit(RunLimit.MAX_TURNS) if api else None
    if not api:
        usage = getattr(run, "agent_usage", None) or {}
        # Codex input includes cached tokens. Claude reports cache input separately.
        input_tokens = sum(
            usage.get(key, 0)
            for key in (
                "input_tokens",
                "cache_creation_input_tokens",
                "cache_read_input_tokens",
            )
        )
        output_tokens = usage.get("output_tokens", 0)
        cached_tokens = cache_reads(usage)
        # The CLI may report no usage at all. Show that as unknown, not zero.
        tokens = input_tokens + output_tokens if usage else None
        budget_tokens = usage_budget(usage) if usage else None
        # Claude Code's replies, counted by the wrapper. Codex reports none, and
        # the one row that records a key run's cost is not a turn.
        requests = 0
        turns = getattr(run, "agent_turns", None)
        if isinstance(turns, int) and turns >= 0:
            requests = turns
            if run.plan.execution.backend.limits_model_calls:
                max_turns = run.plan.limit(RunLimit.MAX_TURNS)
    return RunSchema(
        id=run.id,
        job_id=run.job_id,
        job=run.display_name,
        repository_id=run.repository.pk,
        repository=run.repository.display_name,
        pull_request=run_pull_request(run),
        status=run.status,
        scheduled_for=run.scheduled_for,
        started_by=run.started_by,
        started_at=run.started_at,
        finished_at=run.finished_at,
        summary=run.summary,
        plan_ready=run.plan.ready,
        commit_sha=run.commit_sha,
        agent_backend=run.plan.execution.backend,
        model=models[0] if models else None,
        models=models,
        effort=run.plan.agent.effort,
        # Shown only when the turns are known. Codex reports none.
        max_turns=max_turns,
        token_budget=run.plan.limit(RunLimit.TOKEN_BUDGET),
        max_spend_cents=(
            None
            if run.plan.execution.uses_login
            else run.plan.agent.limits.max_spend_cents
        ),
        model_requests=requests,
        model_input_tokens=input_tokens,
        model_output_tokens=output_tokens,
        model_cache_read_tokens=cached_tokens,
        failure=run_failure(run),
        has_input=bool(run.input_path),
        has_output=run.has_output,
        model_tokens=tokens,
        model_budget_tokens=budget_tokens,
        model_usage_source="api" if api else "agent",
        model_cost_usd=(
            float(cost) if (cost := getattr(run, "model_cost_usd", None)) else None
        ),
        model_cost_partial=bool(getattr(run, "unpriced_requests", 0)),
    )


def run_file_path(run: Run, name: RunFileName) -> str:
    return run.input_path if name == "input" else run.output_path


def run_files(run: Run) -> list[RunFileSchema]:
    files: list[RunFileSchema] = []
    if run.input_path:
        files.append(
            RunFileSchema(
                name="input",
                label="Input",
                filename=f"run-{run.pk}-input.md",
                size_bytes=run.input_size_bytes,
                truncated=False,
            )
        )
    if run.has_output:
        files.append(
            RunFileSchema(
                name="output",
                label="Output",
                filename=f"run-{run.pk}-output.md",
                size_bytes=run.output_size_bytes,
                truncated=run.output_truncated,
            )
        )
    return files


def serialize_delivery(delivery: RunDelivery) -> RunDeliverySchema:
    return RunDeliverySchema(
        id=delivery.pk,
        kind=delivery.kind,
        target=delivery.target,
        status=delivery.status,
        attempts=delivery.attempts,
        message=delivery.message,
        url=delivery.external_url,
        updated_at=delivery.updated_at,
        retryable=retryable(delivery),
    )


def run_changes(run: Run) -> RunChangesSchema | None:
    changes = run.collected.changes if run.collected else None
    if changes is None or not changes.file_count:
        return None
    return RunChangesSchema(
        file_count=changes.file_count,
        files=list(changes.files),
        too_large=changes.too_large,
        available=bool(changes.path),
        size_bytes=changes.size_bytes,
    )


def saved_file_path(run: Run, name: str) -> str:
    """The stored path of one saved file, found by its exact name."""
    saved = run.collected.saved_file(name) if run.collected else None
    return saved.path if saved else ""


def runner_name(run: Run) -> str | None:
    """With one runner, every run is on it, so the name says nothing."""
    if run.runner_id is None or not several_runners():
        return None
    return run.runner.name if run.runner else None


def missing_commands(events: list[RunEvent]) -> tuple[list[str], bool]:
    """Programs the sandbox image lacked, and whether a shell line hit one."""
    named: list[str] = []
    shell = False
    for event in events:
        if MISSING_COMMAND not in event.metadata:
            continue
        if name := event.metadata[MISSING_COMMAND]:
            if name not in named:
                named.append(name)
        else:
            shell = True
    return named, shell


def serialize_run_detail(run: Run) -> RunDetailSchema:
    model = run.plan.model
    outputs = run.collected or RunOutputs()
    events = list(run_events(run))
    missing, shell_missing = missing_commands(events)
    waits = waits_for_usage(run)
    return RunDetailSchema(
        **serialize_run(run).model_dump(),
        waits_for_usage=waits,
        usage_paused_until=paused_until(run.agent_connection_id) if waits else None,
        started_by_person=started_by_person(run),
        submission_input=run.inputs.submission_input,
        is_review_fix=run.inputs.review_fix is not None,
        job_key=run.job_key,
        skill_path=run.plan.job.skill_path,
        skill_source=run_skill_source(run),
        schedules_by_pull_request=not schedule_refusal(run),
        created_at=run.created_at,
        exit_code=run.exit_code,
        model_provider=model.connection_name if model else None,
        execution_agent=run.plan.execution.label or None,
        runner=runner_name(run),
        output_excerpt=run.output_excerpt,
        output_truncated=run.output_truncated,
        output_size_bytes=run.output_size_bytes,
        events=[
            RunEventSchema(
                id=event.id,
                level=event.level,
                message=event.message,
                created_at=event.created_at,
                tool=event.metadata.get(EVENT_TOOL, ""),
                detail=event.metadata.get(EVENT_REASON, "")
                if event.metadata.get(EVENT_TOOL)
                else "",
                phase=phase,
                command=COMMAND_CALL in event.metadata,
                command_line=event.metadata.get(EVENT_COMMAND_LINE, ""),
                output_tail=event.metadata.get(EVENT_OUTPUT_TAIL, ""),
                failure_kind=event.metadata.get(EVENT_FAILURE_KIND),
                remote_reason=event.metadata.get(EVENT_REMOTE_REASON, ""),
                duration_ms=event.metadata.get(EVENT_DURATION),
                result_bytes=event.metadata.get(EVENT_RESULT_BYTES),
            )
            for event, phase in zip(events, event_phases(events), strict=True)
        ],
        files=run_files(run),
        deliveries=[serialize_delivery(item) for item in run.deliveries.all()],
        issues=[
            RunIssueSchema(
                title=issue.title,
                number=issue.number,
                url=issue.url,
            )
            for issue in run.issues.all()
        ],
        changes=run_changes(run),
        saved_files=[
            RunSavedFileSchema(name=item.name, size_bytes=item.size_bytes)
            for item in outputs.files
        ],
        skipped_files=[
            RunSkippedFileSchema(name=item.name, reason=item.reason)
            for item in outputs.skipped
        ],
        access_needs=[
            RunAccessNeedSchema(
                service=need.service, tools=list(need.tools), reason=need.reason
            )
            for need in run.access_needs.all()
        ],
        environment=run.plan.runner.environment,
        missing_commands=missing,
        shell_command_missing=shell_missing,
    )


def started_by_person(run: Run) -> str | None:
    """Who started the run by hand, by email or username. None for a schedule or webhook."""
    user = run.task.submitted_by
    if user is None:
        return None
    return user.email or user.get_username()


def event_phases(events: list[RunEvent]) -> list[RunPhase | None]:
    """The phase of each event. A run starts in setup, and an event that opens
    a phase moves it on. Runs from before phases were marked get none."""
    if not any(EVENT_PHASE in event.metadata for event in events):
        return [None] * len(events)
    phase = RunPhase.SETUP
    phases: list[RunPhase | None] = []
    for event in events:
        phase = RunPhase(event.metadata.get(EVENT_PHASE, phase))
        phases.append(phase)
    return phases


def run_skill_source(run: Run) -> RunSkillSourceSchema | None:
    job = run.plan.job
    if (source := job.skill_source) is None:
        return None
    return RunSkillSourceSchema(
        repository=source.repository,
        commit_sha=source.commit_sha,
        url=blob_url(source.repository, source.commit_sha, job.skill_path),
    )


def serialize_submission(run: Run, started: bool) -> TaskSubmissionSchema:
    return TaskSubmissionSchema(
        task_id=run.task_id, run=serialize_run(run), started=started
    )
