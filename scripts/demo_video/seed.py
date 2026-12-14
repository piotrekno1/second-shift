"""Fill an empty database with the demo incident the product video shows.

Acme's platform team runs an events pipeline. At 03:14 its consumer falls behind,
a Grafana alert calls the alert triage job's webhook, and the run traces the
lag to a compaction lock an OOM kill left behind. Every name is made up.

Run through `manage.py shell` so Django is set up first. make.py does this.
It prints the alert's time as an ISO timestamp on its last line, so the
recorder can set the browser's clock a few minutes after it.

With DEMO_AT set to a number of seconds, it seeds nothing and instead puts
the triage run back to that moment: still running, with only the steps it had
taken by then. The recorder shoots the run page at several moments this way.
"""

import json
import os
import zoneinfo
from datetime import datetime, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractUser
from django.utils import timezone

from secondshift.connections.models import Connection
from secondshift.gateway.models import ModelUsage
from secondshift.jobs.models import CapabilityRequest, Job, JobGrant
from secondshift.jobs.tests.plans import stored_plan
from secondshift.repositories.models import Repository
from secondshift.runs.constants import RunPhase, RunStart
from secondshift.runs.models import Run, RunDelivery, RunEvent, RunIssue, Task
from secondshift.triggers.models import JobTrigger, TriggerEvent
from secondshift.workspaces.dao import create_workspace
from secondshift.workspaces.models import Workspace

User = get_user_model()
ZONE = zoneinfo.ZoneInfo("Europe/Warsaw")
COMMIT = "8b41d0e" + "7" * 33
MODEL = "claude-sonnet-5-5"
LOGS = "ingest-logs"
METRICS = "ingest-metrics"


def alert_time() -> datetime:
    """The latest 03:14:07 local time that has already passed."""
    now = timezone.now().astimezone(ZONE)
    at = now.replace(hour=3, minute=14, second=7, microsecond=0)
    return at if at < now else at - timedelta(days=1)


ALERT = alert_time()

GRAFANA_TOOLS = [
    "list_datasources",
    "alerting_rules_read",
    "query_prometheus",
    "list_prometheus_metric_names",
    "query_loki_logs",
    "list_loki_label_names",
    "search_dashboards",
]
GRAFANA_WRITE_TOOLS = [
    "alerting_silence_create",
    "update_dashboard",
    "create_incident",
]
SENTRY_TOOLS = ["search_issues", "search_errors", "get_sentry_resource"]
DATASOURCE = {"datasourceUid": {"type": "allowed", "values": [METRICS, LOGS]}}
SCHEMA = {
    "inputSchema": {
        "type": "object",
        "properties": {
            "datasourceUid": {"type": "string"},
            "expr": {"type": "string"},
            "logql": {"type": "string"},
        },
    }
}

REPORT = """\
## What fired

**Consumer behind** for group `events-writer`, firing since 03:14 UTC+1. \
The group was 4,812 messages behind and growing.

## What each source showed

**Metrics.** Commit time p95 for the events table rose from 0.4 s at 22:30 \
to 6.8 s at 03:10. The table holds 1,412 snapshots, against about 300 on a \
normal night. `expire_snapshots_hourly` last succeeded at 22:00.

**Logs.** The expiry job failed at 23:00, 00:00, 01:00, 02:00 and 03:00 with \
the same line:

```
expire_snapshots_hourly failed: compaction lock held by worker-3 (attempt 3/3)
```

worker-3 on `app-2` was OOM-killed at 22:41 and never came back.

**Errors.** No new Sentry issues for the events service in the window.

## Likely cause

High confidence. The OOM kill left the compaction lock held. With the lock \
stuck, snapshot expiry cannot run, so every commit reads a longer history \
and the consumer cannot keep up. `ingest/compaction.py:88` takes the lock \
with no expiry, so nothing releases it when its holder dies.

## Not checked

Nothing. Metrics, logs and errors were all available.

## Next step

Release the lock held by worker-3, then run `expire_snapshots_hourly` once. \
Lag should fall within a few minutes. Give the lock a lease so this cannot \
recur.
"""

SUMMARY = (
    "An OOM kill on app-2 left the compaction lock held, so snapshot "
    "expiry stopped and the consumer fell behind."
)
SLACK_SUMMARY = (
    "Consumer behind (events-writer): an OOM kill at 22:41 left the compaction "
    "lock held, snapshot expiry has failed since 23:00, and commits slowed "
    "from 0.4 s to 6.8 s."
)


def owner() -> AbstractUser:
    return User.objects.create_user(
        username="shots",
        email="sam@acme.example",
        first_name="Sam",
        last_name="Okoro",
        is_staff=True,
    )


def connections(ws: Workspace) -> dict[str, Connection]:
    model = Connection.objects.create(
        workspace=ws,
        provider="anthropic",
        kind="model",
        display_name="Anthropic",
        auth_strategy="api_key",
        default_model=MODEL,
        allowed_models=[MODEL],
    )
    ws.default_model_connection = model
    ws.save()
    mcp = {"provider": "mcp", "kind": "mcp", "workspace": ws}
    return {
        "grafana": Connection.objects.create(
            **mcp,
            binding_key="grafana",
            display_name="Grafana",
            metadata={
                "settings": {"url": "https://grafana.acme.example/api/mcp"},
                "tools": dict.fromkeys(GRAFANA_TOOLS, SCHEMA),
            },
            auth_strategy="api_key",
            require_approval=True,
            available_tools=GRAFANA_TOOLS + GRAFANA_WRITE_TOOLS,
        ),
        "sentry": Connection.objects.create(
            **mcp,
            binding_key="sentry",
            display_name="Sentry",
            metadata={"settings": {"url": "https://mcp.sentry.dev/mcp"}},
            auth_strategy="oauth",
            require_approval=True,
            available_tools=[*SENTRY_TOOLS, "update_issue"],
        ),
        "slack": Connection.objects.create(
            workspace=ws,
            provider="webhook",
            kind="notification",
            binding_key="alerts-slack",
            display_name="Slack #incidents",
            auth_strategy="none",
            delivery_url="https://hooks.slack.example/T0/B0/x",
        ),
        "eng": Connection.objects.create(
            workspace=ws,
            provider="webhook",
            kind="notification",
            binding_key="engineering-reports",
            display_name="Slack #eng",
            auth_strategy="none",
            delivery_url="https://hooks.slack.example/T0/B1/y",
        ),
    }


def grant(
    job: Job, binding: str, kind: str, connection: Connection, **fields: object
) -> None:
    tools = fields.pop("tools", None) or []
    request = CapabilityRequest.objects.create(
        job=job,
        binding=binding,
        kind=kind,
        requested_tools=tools,
        required=False,
    )
    JobGrant.objects.create(
        capability_request=request,
        connection=connection,
        status="approved",
        allowed_tools=tools,
        reviewed_by=job.workspace.memberships.first().user,
        reviewed_at=ALERT - timedelta(days=9),
        **fields,
    )


def triage_job(repo: Repository, conns: dict[str, Connection]) -> Job:
    job = Job.objects.create(
        workspace=repo.workspace,
        repository=repo,
        key="alert-triage",
        name="Alert triage",
        skill_path=".agents/skills/alert-triage/SKILL.md",
        enabled=True,
        config_hash="h1",
        triggers=["webhook"],
        token_budget=2_000_000,
        timeout_seconds=900,
        skill_text="# Alert triage\n\nFind out why an alert fired, using "
        "read-only observability tools.\n",
    )
    grant(
        job,
        "grafana",
        "mcp",
        conns["grafana"],
        tools=GRAFANA_TOOLS,
        tool_rules={
            "query_prometheus": DATASOURCE,
            "query_loki_logs": DATASOURCE,
        },
    )
    grant(job, "sentry", "mcp", conns["sentry"], tools=SENTRY_TOOLS)
    grant(job, "alerts-slack", "notification", conns["slack"])
    return job


def make_run(
    job: Job,
    started: datetime,
    seconds: int,
    summary: str,
    started_by: RunStart = RunStart.WEBHOOK,
) -> Run:
    plan = stored_plan(
        execution={"backend": "pydantic", "label": "Model API", "model": MODEL},
        job={"key": job.key, "skill_path": job.skill_path},
        repository={"full_name": job.repository.full_name},
    )
    run = Run.objects.create(
        job=job,
        task=Task.objects.create(repository=job.repository),
        execution_plan=plan,
        started_by=started_by,
        status=Run.Status.SUCCEEDED,
        commit_sha=COMMIT,
        summary=summary,
        scheduled_for=started,
        started_at=started,
        finished_at=started + timedelta(seconds=seconds),
        sandbox_runtime="runsc",
    )
    Run.objects.filter(pk=run.pk).update(created_at=started - timedelta(seconds=2))
    return run


def usage(run: Run, calls: int, cost: str) -> None:
    for _ in range(calls):
        call = ModelUsage.objects.create(
            run=run,
            provider="anthropic",
            model=MODEL,
            status_code=200,
            input_tokens=7200,
            output_tokens=850,
            cache_read_tokens=41000,
            cost_usd=Decimal(cost),
        )
        ModelUsage.objects.filter(pk=call.pk).update(created_at=run.started_at)


def add(
    run: Run, offset: float, message: str, level: str = "info", **meta: object
) -> None:
    created = RunEvent.objects.create(
        run=run, message=message, level=level, metadata=meta
    )
    RunEvent.objects.filter(pk=created.pk).update(
        created_at=run.started_at + timedelta(seconds=offset)
    )


# The agent's calls, in order: when, which tool, how long, how many bytes.
CALLS = [
    (14, "grafana.list_datasources", 310, 1900),
    (19, "grafana.alerting_rules_read", 420, 6100),
    (27, "grafana.query_prometheus", 880, 14200),
    (36, "grafana.query_prometheus", 760, 9800),
    (44, "grafana.list_prometheus_metric_names", 390, 4400),
    (52, "grafana.query_prometheus", 920, 12600),
    (63, "grafana.list_loki_label_names", 280, 1300),
    (71, "grafana.query_loki_logs", 1340, 22800),
]
LATER_CALLS = [
    (96, "grafana.query_loki_logs", 1180, 18400),
    (108, "grafana.query_prometheus", 810, 8800),
    (117, "sentry.search_issues", 1450, 3100),
    (125, "sentry.search_errors", 1220, 2700),
    (134, "grafana.query_loki_logs", 990, 7600),
]


def triage_run(job: Job, slack: Connection) -> Run:
    run = make_run(
        job,
        ALERT + timedelta(seconds=3),
        171,
        SUMMARY,
    )
    steps(run, slack)
    return run


def steps(run: Run, slack: Connection, until: float = float("inf")) -> None:
    """The run's events up to `until` seconds in, and its outcome if it got there."""
    finished = run.started_at + timedelta(seconds=171)
    done = until >= 171
    Run.objects.filter(pk=run.pk).update(
        status=Run.Status.SUCCEEDED if done else Run.Status.RUNNING,
        finished_at=finished if done else None,
        summary=SUMMARY if done else "",
        output_excerpt=REPORT if done else "",
        output_size_bytes=len(REPORT.encode()) if done else None,
    )
    RunEvent.objects.filter(run=run).delete()
    RunDelivery.objects.filter(run=run).delete()
    ModelUsage.objects.filter(run=run).delete()
    usage(run, 16 if done else 1 + int(until / 11), "0.012")
    requests(run, until)
    run.refresh_from_db()

    def event(offset: float, message: str, level: str = "info", **meta: object) -> None:
        if offset <= until:
            add(run, offset, message, level, **meta)

    def tool(offset: float, name: str, ms: int, size: int) -> None:
        full = f"mcp.{name}"
        event(
            offset,
            f"Tool completed: {full}",
            tool=full,
            ok=True,
            duration_ms=ms,
            result_bytes=size,
        )

    event(0, "Run started.")
    event(3, f"Checked out the repository at {COMMIT[:12]} (6.2 MiB compressed).")
    event(6, "Sandbox started without network access.")
    event(8, f"Running {run.plan.job.skill_path}.", phase=RunPhase.AGENT)
    for offset, name, ms, size in CALLS:
        tool(offset, name, ms, size)
    # The agent reached for another team's logs. The owner's rule stopped the
    # call before it left SecondShift.
    name = "mcp.grafana.query_loki_logs"
    event(
        84,
        f"Tool blocked by a restriction: {name}",
        level="warning",
        tool=name,
        ok=False,
        reason=f"{name}: `datasourceUid` must be one of the approved values.",
    )
    for offset, name, ms, size in LATER_CALLS:
        tool(offset, name, ms, size)
    event(
        163,
        "Run succeeded. The report is stored as the run's output.",
        phase=RunPhase.DELIVERY,
    )
    if not done:
        return
    delivered = RunDelivery.objects.create(
        run=run,
        kind=RunDelivery.Kind.NOTIFICATION,
        connection=slack,
        target=slack.display_name,
        status=RunDelivery.Status.DELIVERED,
        attempts=1,
        status_code=200,
        message=SLACK_SUMMARY,
    )
    RunDelivery.objects.filter(pk=delivered.pk).update(
        created_at=finished, updated_at=finished
    )


def earlier_runs(job: Job) -> None:
    """A few quiet nights before, so the job has a history."""
    for days, hour, seconds, calls, summary in [
        (2, 14, 88, 9, "Disk low on app-1 matched the nightly backup. It cleared."),
        (4, 2, 140, 14, "Ingest 503s came from a broker restart. No action."),
        (
            6,
            11,
            96,
            10,
            "Certificate warning for status.acme.example: renewal already succeeded.",
        ),
        (9, 23, 152, 15, "PgBouncer waits followed a slow migration. Resolved."),
    ]:
        at = (ALERT - timedelta(days=days)).replace(hour=hour, minute=7)
        usage(make_run(job, at, seconds, summary), calls, "0.011")


def requests(run: Run, until: float) -> None:
    """The webhook requests Grafana had sent by then. It repeats a firing alert."""
    trigger = JobTrigger.objects.get(job=run.job)
    trigger.events.all().delete()
    for offset, outcome, reason, started in [
        (-2, "started", "", run),
        (58, "ignored", "Same alert as a run started 1 minute ago.", None),
        (238, "ignored", "Same alert as a run started 4 minutes ago.", None),
    ]:
        if offset > until:
            continue
        received = TriggerEvent.objects.create(
            trigger=trigger, outcome=outcome, reason=reason, run=started
        )
        TriggerEvent.objects.filter(pk=received.pk).update(
            received_at=run.started_at + timedelta(seconds=offset)
        )


# The rest of the night. Each job would be a separate product to buy: a
# security reviewer, a CI fixer, a standup bot. Here they are skills.
NIGHT_JOBS = [
    {
        "key": "security-regression",
        "name": "Security regression",
        "cron": "0 1 * * *",
        "skill": "Find security defects introduced by recent changes.",
    },
    {
        "key": "ci-failure-review",
        "name": "CI failures",
        "cron": "30 5 * * *",
        "skill": "Group recurring CI failures and fix the one that blocks most.",
    },
    {
        "key": "engineering-briefing",
        "name": "Engineering briefing",
        "cron": "0 7 * * 1-5",
        "skill": "Summarize shipped work, open blockers and what happened overnight.",
    },
]
# Jobs that did not run tonight, so the list shows the whole shift.
OTHER_JOBS = [
    ("attacker-review", "Attacker review", "0 2 8 * *", 6),
    ("docs-drift", "Documentation drift", "0 4 * * 1", 3),
    ("ticket-follow-up", "Ticket follow-up", "0 6 * * 1-5", 1),
    ("on-call-coverage", "On-call coverage", "0 9 * * 5", 4),
]

SECURITY_REPORT = """\
## Findings

**1. Exports skip the tenant check.** High. #413 replaced \
`Export.objects.get_for_tenant()` with `get()` in \
`ingest/api/exports.py:57`. Any signed-in user can download another \
tenant's export by its ID. Filed as #418.

**2. Broker token logged at debug level.** Medium. \
`ingest/clients/broker.py:112` logs request headers, `Authorization` \
included, when `LOG_LEVEL=debug`. Staging runs at debug. Filed as #419.

## Checked

14 merges since 01:00 yesterday. The other 12 change no access checks, \
queries, secrets or outbound requests.
"""
CI_REPORT = """\
## What fails

`test_export_csv` failed 9 of the last 40 runs on main. Every failure ran \
right after `test_export_filters` on the same worker.

## Cause

Both tests write to the shared `export_fixture/` directory, and \
`test_export_filters` leaves `filtered.csv` behind.

## Change

Draft #421 gives each test its own `tmp_path`. Both passed 50 runs in a \
row in random order.
"""
BRIEFING_REPORT = """\
## Shipped since Friday

14 pull requests merged, 9 of them in the events pipeline. The export filters are \
live for all tenants.

## Blocked

#405, the retention settings page, has waited 3 days for a review.

## Overnight

*Consumer behind* fired at 03:14. The triage traced it to a stale \
compaction lock (run #5). Two security findings were filed as #418 and \
#419. CI failures opened draft #421 for a flaky export test.
"""


def finish(run: Run, report: str, calls: int, cost: str, events: list) -> None:
    Run.objects.filter(pk=run.pk).update(
        output_excerpt=report, output_size_bytes=len(report.encode())
    )
    usage(run, calls, cost)
    add(run, 0, "Run started.")
    add(run, 3, f"Checked out the repository at {COMMIT[:12]} (6.2 MiB compressed).")
    add(run, 6, "Sandbox started without network access.")
    add(run, 8, f"Running {run.plan.job.skill_path}.", phase=RunPhase.AGENT)
    for offset, message, meta in events:
        add(run, offset, message, **meta)
    seconds = (run.finished_at - run.started_at).total_seconds()
    add(
        run,
        seconds - 6,
        "Run succeeded. The report is stored as the run's output.",
        phase=RunPhase.DELIVERY,
    )


def delivered(run: Run, kind: str, target: str, **fields: object) -> None:
    delivery = RunDelivery.objects.create(
        run=run,
        kind=kind,
        target=target,
        status=RunDelivery.Status.DELIVERED,
        attempts=1,
        **fields,
    )
    RunDelivery.objects.filter(pk=delivery.pk).update(
        created_at=run.finished_at, updated_at=run.finished_at
    )


def tools(start: int, step: int, names: list[str]) -> list:
    return [
        (
            start + i * step,
            f"Tool completed: mcp.{name}",
            {
                "tool": f"mcp.{name}",
                "ok": True,
                "duration_ms": 640,
                "result_bytes": 5200,
            },
        )
        for i, name in enumerate(names)
    ]


def command(offset: int, line: str, label: str) -> tuple:
    return (
        offset,
        label,
        {
            "command_call": f"c{offset}",
            "command_line": line,
            "exit_code": 0,
            "timed_out": False,
            "duration_ms": 8400,
        },
    )


def night_runs(repo: Repository, conns: dict[str, Connection]) -> dict[str, Run]:
    jobs = {}
    for index, spec in enumerate(NIGHT_JOBS):
        hour, minute = int(spec["cron"].split()[1]), int(spec["cron"].split()[0])
        jobs[spec["key"]] = Job.objects.create(
            workspace=repo.workspace,
            repository=repo,
            key=spec["key"],
            name=spec["name"],
            skill_path=f".agents/skills/{spec['key']}/SKILL.md",
            cron=spec["cron"],
            timezone="Europe/Warsaw",
            enabled=True,
            config_hash=f"n{index}",
            next_run_at=ALERT.replace(hour=hour, minute=minute, second=0)
            + timedelta(days=1),
            skill_text=f"# {spec['name']}\n\n{spec['skill']}\n",
        )
    day = ALERT.replace(second=0)
    security = make_run(
        jobs["security-regression"],
        day.replace(hour=1, minute=0, second=4),
        372,
        "Two risky changes in yesterday's merges: exports skip the tenant check, "
        "and the broker token is logged at debug level.",
        RunStart.SCHEDULE,
    )
    finish(
        security,
        SECURITY_REPORT,
        22,
        "0.014",
        [
            *tools(20, 11, ["github.list_commits"] + ["github.get_commit"] * 14),
            command(210, "git log -p --since=yesterday -- ingest/api", "Ran git"),
            command(250, "rg -n 'get_for_tenant|objects.get' ingest/api", "Ran rg"),
            *tools(300, 15, ["sentry.search_issues", "sentry.search_errors"]),
        ],
    )
    delivered(
        security,
        RunDelivery.Kind.ISSUES,
        "acme/platform",
        message="Opened 2 issues.",
    )
    for number, title in [
        (418, "Exports skip the tenant check"),
        (419, "Broker token logged at debug level"),
    ]:
        RunIssue.objects.create(
            run=security,
            call_id=f"issue-{number}",
            title=title,
            number=number,
            url=f"https://github.com/acme/platform/issues/{number}",
        )

    ci = make_run(
        jobs["ci-failure-review"],
        day.replace(hour=5, minute=30, second=3),
        281,
        "test_export_csv depends on test order. Draft #421 gives each test its "
        "own directory.",
        RunStart.SCHEDULE,
    )
    finish(
        ci,
        CI_REPORT,
        12,
        "0.01",
        [
            *tools(16, 9, ["github.actions_list"] + ["github.get_job_logs"] * 9),
            command(120, "pytest tests/test_export.py -p no:randomly", "Ran pytest"),
            command(
                180, "pytest tests/test_export.py -p randomly --count 50", "Ran pytest"
            ),
        ],
    )
    delivered(
        ci,
        RunDelivery.Kind.PULL_REQUEST,
        "acme/platform into main",
        message="Opened draft #421 with changes to 2 files.",
        external_url="https://github.com/acme/platform/pull/421",
    )

    briefing = make_run(
        jobs["engineering-briefing"],
        day.replace(hour=7, minute=0, second=2),
        131,
        "14 pull requests shipped, #405 waits on review, and the overnight lag "
        "is traced to a stale lock.",
        RunStart.SCHEDULE,
    )
    finish(
        briefing,
        BRIEFING_REPORT,
        8,
        "0.01",
        tools(
            14,
            8,
            ["github.search_pull_requests"] * 3 + ["github.pull_request_read"] * 9,
        ),
    )
    delivered(
        briefing, RunDelivery.Kind.NOTIFICATION, "Slack #eng", connection=conns["eng"]
    )
    for job in jobs.values():
        when = (ALERT - timedelta(days=1)).replace(minute=12)
        usage(
            make_run(
                job, when, 190, "Nothing new since the last run.", RunStart.SCHEDULE
            ),
            6,
            "0.01",
        )
    return {"security": security, "ci": ci, "briefing": briefing}


def other_jobs(repo: Repository) -> None:
    for index, (key, name, cron, days) in enumerate(OTHER_JOBS):
        job = Job.objects.create(
            workspace=repo.workspace,
            repository=repo,
            key=key,
            name=name,
            skill_path=f".agents/skills/{key}/SKILL.md",
            cron=cron,
            timezone="Europe/Warsaw",
            enabled=True,
            config_hash=f"o{index}",
            next_run_at=ALERT + timedelta(days=days),
        )
        when = (ALERT - timedelta(days=7 - days)).replace(hour=9, minute=4)
        usage(
            make_run(job, when, 240, "No new findings.", RunStart.SCHEDULE), 9, "0.012"
        )


def night_bill() -> list[dict]:
    """What each run of the night cost, from its model usage, for the receipt."""
    start = ALERT.replace(hour=0, minute=0, second=0)
    runs = Run.objects.filter(
        started_at__gte=start, started_at__lt=start + timedelta(hours=8)
    ).order_by("started_at")
    return [
        {
            "time": run.started_at.astimezone(ZONE).strftime("%H:%M"),
            "job": run.job.name,
            "cost": float(sum(u.cost_usd for u in run.model_usage.all())),
        }
        for run in runs
    ]


def main() -> None:
    user = owner()
    ws = create_workspace(name="Acme", slug="acme", owner=user)
    repo = Repository.objects.create(
        workspace=ws,
        full_name="acme/platform",
        default_branch="main",
        source_type="local",
        local_path="/srv/repos/platform",
        enabled=True,
        config_sha=COMMIT,
        last_synced_at=ALERT - timedelta(hours=5),
    )
    conns = connections(ws)
    job = triage_job(repo, conns)
    JobTrigger.objects.create(
        job=job,
        kind="webhook",
        secret="demo-secret",
        enabled=True,
        max_runs_per_hour=6,
        secret_rotated_at=ALERT - timedelta(days=9),
    )
    earlier_runs(job)
    run = triage_run(job, conns["slack"])
    night = night_runs(repo, conns)
    other_jobs(repo)
    # make.py reads these lines.
    runs = {"triage": run.pk} | {name: item.pk for name, item in night.items()}
    print("RUNS " + json.dumps(runs))
    print(f"JOB {job.pk}")
    print("BILL " + json.dumps(night_bill()))
    print(f"ALERT {ALERT.isoformat()}")


def rewind(seconds: float) -> None:
    run = Run.objects.get(job__key="alert-triage", started_at__gt=ALERT)
    slack = Connection.objects.get(binding_key="alerts-slack")
    steps(run, slack, seconds)
    print(f"Run #{run.pk} is at {seconds:g} seconds.")


if "DEMO_AT" in os.environ:
    rewind(float(os.environ["DEMO_AT"]))
else:
    main()
