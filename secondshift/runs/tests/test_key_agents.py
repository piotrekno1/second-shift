"""Claude Code and Codex on a model provider's API key, instead of a login."""

import hashlib
import json
import uuid
from contextlib import nullcontext
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from django.db import IntegrityError, transaction
from django.utils import timezone

from secondshift.connections.models import Connection
from secondshift.connections.tests.factories import MODEL, connect_model
from secondshift.connections.tests.fixtures import offer_agents
from secondshift.fleet.models import Runner
from secondshift.fleet.registry import add_runner
from secondshift.gateway.dao import RecordedRequest, RequestTokens, spend_per_model
from secondshift.gateway.estimate import run_cost
from secondshift.gateway.metering import Usage
from secondshift.gateway.models import ModelUsage
from secondshift.gateway.pricing import request_cost, whole_run_cost
from secondshift.jobs.models import Job
from secondshift.jobs.planner import build_execution_plan
from secondshift.jobs.tests.factories import make_job
from secondshift.repositories.tests.factories import make_repository
from secondshift.runner.agent_credentials import decrypt_agent_auth
from secondshift.runner.tests.fakes import agent_runner
from secondshift.runner_protocol.sessions import RunnerProtocolError
from secondshift.runs.dao import with_model_usage
from secondshift.runs.execution import cli_agent
from secondshift.runs.execution.agent_broker import AgentAccessError, lease_run
from secondshift.runs.execution.agent_progress import record_progress
from secondshift.runs.execution.cli_agent import execute_cli_step
from secondshift.runs.models import AgentLease, Run, RunFailure
from secondshift.runs.runners import assign_runner, runner_for_login
from secondshift.runs.schemas import RunSchema
from secondshift.runs.serialization import serialize_run
from secondshift.runs.tests.factories import make_run
from secondshift.workspaces.dao import create_workspace
from secondshift.workspaces.tests.factories import make_user

pytestmark = pytest.mark.django_db

KEY = "sk-ant-api03-test-key"
USAGE = {
    "input_tokens": 1_000,
    "output_tokens": 2_000,
    "cache_read_input_tokens": 10_000,
    "cache_creation_input_tokens": 400,
}


@pytest.fixture(autouse=True)
def runner_files(settings: Any, tmp_path: Path) -> None:
    settings.STORAGES = {
        **settings.STORAGES,
        "run_artifacts": {"BACKEND": "django.core.files.storage.InMemoryStorage"},
    }
    settings.AGENT_AUTH_ROOT = tmp_path / "agent-auth"


@pytest.fixture
def key_run(db: None) -> Run:
    """A running job run on Claude Code, billed to the workspace's key."""
    offer_agents()
    workspace = create_workspace("Keys", "keys", make_user())
    connect_model(workspace, access_token=KEY, agent="claude_code")
    repository = make_repository(workspace, "example/keys", config_sha="a" * 40)
    job = make_job(repository, skill_path="SKILL.md", config_hash="abc")
    return make_run(
        job,
        commit_sha="a" * 40,
        started_at=timezone.now(),
        status=Run.Status.RUNNING,
        execution_plan=build_execution_plan(job).stored(),
    )


def answer(monkeypatch: pytest.MonkeyPatch, result: Any) -> list[dict[str, Any]]:
    runner, sent = agent_runner(result)
    monkeypatch.setattr(cli_agent, "runner_client_for", lambda run_id: runner)
    monkeypatch.setattr(cli_agent, "relaying", lambda *args: nullcontext())
    return sent


def shown(run: Run) -> RunSchema:
    return serialize_run(
        with_model_usage(Run.objects.select_related("job", "task__repository")).get(
            pk=run.pk
        )
    )


def test_the_key_goes_sealed_to_the_runner_with_its_model_and_spend_limit(
    key_run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = answer(monkeypatch, {"report": "Done", "succeeded": True, "usage": USAGE})

    result = execute_cli_step(key_run.pk, "run-1", "Read the skill")

    assert result["succeeded"] is True
    request = sent[-1]["json"]
    assert KEY not in json.dumps(sent)
    assert KEY not in json.dumps(key_run.execution_plan)
    assert decrypt_agent_auth(request["api_key"]) == KEY
    assert request["model"] == MODEL
    assert "auth" not in request and "credential_key" not in request
    limit = request["spend_limit"]
    cap = key_run.plan.agent.limits.max_spend_cents
    assert cap is not None and limit["max_usd"] == cap / 100
    assert 0 < limit["cache_read"] < limit["input"] < limit["output"]


def test_a_run_records_its_cost_on_the_key_once(
    key_run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = answer(monkeypatch, {"report": "Done", "succeeded": True, "usage": USAGE})
    execute_cli_step(key_run.pk, "run-1", "Read the skill")

    prices = sent[-1]["json"]["spend_limit"]
    cost = (
        1_000 * prices["input"]
        + 2_000 * prices["output"]
        + 10_000 * prices["cache_read"]
        + 400 * prices["cache_write"]
    ) / 1_000_000
    row = ModelUsage.objects.get(run=key_run)
    assert row.connection == key_run.job.workspace.default_model_connection
    assert row.cost_usd == Decimal(str(round(cost, 8)))
    response = shown(key_run)
    assert response.model_cost_usd == pytest.approx(cost)
    assert response.model_usage_source == "agent"
    assert response.model_tokens == 13_400
    assert response.max_spend_cents == key_run.plan.agent.limits.max_spend_cents
    assert response.model == MODEL

    # The step is repeated after a crash. It neither starts again nor counts twice.
    with pytest.raises(RuntimeError, match="interrupted"):
        execute_cli_step(key_run.pk, "run-1", "Read the skill")
    assert ModelUsage.objects.filter(run=key_run).count() == 1


def test_spend_reported_before_the_runner_vanished_still_counts(
    key_run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    record_progress(key_run, {"usage": USAGE, "turns": 2, "models": [MODEL]})
    answer(monkeypatch, RunnerProtocolError("gone"))
    with pytest.raises(RunnerProtocolError):
        execute_cli_step(key_run.pk, "run-1", "Read the skill")
    assert ModelUsage.objects.get(run=key_run).output_tokens == 2_000


def test_an_interrupted_run_counts_its_spend_after_the_key_is_disconnected(
    key_run: Run,
) -> None:
    record_progress(key_run, {"usage": USAGE, "turns": 2, "models": [MODEL]})
    AgentLease.objects.create(run=key_run, session_id="run-1", token_hash="a" * 64)
    Connection.objects.filter(pk=key_run.plan.model.connection_id).update(
        status=Connection.Status.REVOKED, agent=""
    )
    with pytest.raises(RuntimeError, match="interrupted"):
        execute_cli_step(key_run.pk, "run-1", "Read the skill")
    usage = ModelUsage.objects.get(run=key_run)
    assert usage.output_tokens == 2_000
    assert usage.cost_usd


def test_a_model_without_a_known_price_runs_without_a_spend_limit(
    key_run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("secondshift.gateway.pricing.list_price", lambda *args: None)
    sent = answer(monkeypatch, {"report": "Done", "succeeded": True, "usage": USAGE})
    execute_cli_step(key_run.pk, "run-1", "Read the skill")
    assert "spend_limit" not in sent[-1]["json"]
    assert ModelUsage.objects.get(run=key_run).cost_usd is None
    assert shown(key_run).model_cost_partial is True


@pytest.mark.parametrize(
    ("reason", "failure", "words"),
    [
        ("quota_exhausted", RunFailure.MODEL_PROVIDER, "limits and billing"),
        ("rate_limited", RunFailure.MODEL_PROVIDER, "limits and billing"),
        ("credit_exhausted", RunFailure.MODEL_PROVIDER, "limits and billing"),
        ("model_unavailable", RunFailure.MODEL_PROVIDER, "Choose another model"),
        ("spend_limit_reached", RunFailure.BUDGET, "model spend"),
        ("agent_failed", RunFailure.SKILL, "Check the API key"),
        ("tools_unavailable", RunFailure.RUNNER, "without its tools"),
    ],
)
def test_failures_talk_about_the_key_not_a_subscription(
    key_run: Run,
    monkeypatch: pytest.MonkeyPatch,
    reason: str,
    failure: RunFailure,
    words: str,
) -> None:
    answer(monkeypatch, {"reason": reason})
    result = execute_cli_step(key_run.pk, "run-1", "Read the skill")
    assert result["failure"] == failure
    assert words in result["summary"]
    assert "ubscription" not in result["summary"]


@pytest.mark.parametrize(
    ("rejected", "expected"),
    [(False, "could not finish"), (True, "refused the API key")],
)
def test_a_refused_key_is_checked_without_blocking_other_runs(
    key_run: Run, monkeypatch: pytest.MonkeyPatch, rejected: bool, expected: str
) -> None:
    monkeypatch.setattr(cli_agent, "key_rejected", lambda connection: rejected)
    answer(monkeypatch, {"reason": "reconnect_required"})
    result = execute_cli_step(key_run.pk, "run-1", "Read the skill")
    assert expected in result["summary"]
    connection = Connection.objects.get(pk=key_run.plan.model.connection_id)
    assert connection.last_check is None


@pytest.mark.parametrize("change", ["replaced", "disconnected"])
def test_a_key_changed_during_the_run_is_not_tried_again(
    key_run: Run, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    before = Connection.objects.get(pk=key_run.plan.model.connection_id)
    after = Connection.objects.get(pk=before.pk)
    if change == "replaced":
        after.access_token = "sk-replacement"
    else:
        after.status = Connection.Status.REVOKED
    after.save()
    tried: list[Connection] = []
    monkeypatch.setattr(cli_agent, "key_rejected", tried.append)
    assert cli_agent.confirm_key_refused(key_run, before) == "agent_failed"
    assert tried == []


def test_a_run_with_no_turn_count_shows_none(
    key_run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    answer(
        monkeypatch,
        {
            "report": "Done",
            "succeeded": True,
            "usage": {"input_tokens": 1000, "output_tokens": 100},
        },
    )
    execute_cli_step(key_run.pk, "run-1", "Read the skill")
    assert shown(key_run).model_requests == 0
    [row] = spend_per_model(key_run.workspace_id, key_run.created_at)
    assert (row["runs"], row["requests"]) == (1, 0)


def test_a_failed_run_links_to_its_provider(key_run: Run) -> None:
    key_run.status = Run.Status.FAILED
    key_run.failure = RunFailure.MODEL_PROVIDER
    key_run.failure_reason = "The provider refused the API key."
    key_run.save()
    failure = shown(key_run).failure
    assert failure is not None
    assert failure.login_id is None
    assert failure.connection_id == key_run.plan.model.connection_id
    assert failure.next_step == "Open Anthropic on Models."


def test_disconnecting_the_provider_cuts_off_the_agent(
    key_run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    lease = AgentLease.objects.create(
        run=key_run,
        session_id="run-1",
        token_hash=hashlib.sha256(b"broker-token").hexdigest(),
    )
    assert lease_run(lease).pk == key_run.pk
    Connection.objects.filter(pk=key_run.plan.model.connection_id).update(
        status=Connection.Status.REVOKED
    )
    with pytest.raises(AgentAccessError, match="no longer connected"):
        lease_run(lease)


def test_the_plan_names_the_agent_and_needs_a_runner_for_it(
    key_run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    execution = key_run.plan.execution
    assert execution.label == f"Claude Code · Anthropic · {MODEL}"
    assert execution.backend == "claude_code"
    assert not execution.uses_login
    monkeypatch.setattr(
        "secondshift.connections.execution.agents_offered", lambda: False
    )
    plan = build_execution_plan(Job.objects.get(pk=key_run.job_id))
    assert not plan.ready
    assert "Claude Code is not set up on this server" in plan.execution.problem


def test_a_queued_run_never_gets_the_key_once_its_owner_chose_the_built_in_agent(
    key_run: Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = answer(monkeypatch, {"report": "Done", "succeeded": True})
    Connection.objects.filter(pk=key_run.plan.model.connection_id).update(agent="")
    with pytest.raises(RuntimeError, match="no longer runs Claude Code"):
        execute_cli_step(key_run.pk, "run-1", "Read the skill")
    assert sent == []


def test_a_whole_run_is_repriced_at_the_rates_it_was_billed_at(key_run: Run) -> None:
    """Many short calls add up past a long-context tier that none of them reached."""
    openai = connect_model(
        key_run.job.workspace,
        provider="openai",
        allowed_models=[],
        default_model="gpt-5.4",
        metadata={"target": "api.openai.com"},
    )
    tokens = RequestTokens(3_000_000, 10_000, 0, 0)
    usage = Usage(*tokens)
    billed = whole_run_cost(openai, "gpt-5.4", usage)
    as_one_request = request_cost(openai, "gpt-5.4", usage)
    assert billed is not None and as_one_request is not None
    assert billed < as_one_request

    def cost(whole_run: bool) -> Decimal | None:
        row = RecordedRequest(None, "another-model", None, whole_run, tokens)
        return run_cost(openai, "gpt-5.4", [row])

    assert cost(whole_run=True) == billed
    assert cost(whole_run=False) == as_one_request


def test_a_key_run_goes_only_to_a_runner_with_the_agents(
    key_run: Run, settings: Any
) -> None:
    settings.RUNNER_SERVICE_URL = "http://runner-a:8002"
    settings.RUNNER_SERVICE_TOKEN = "t" * 32
    offer_agents()
    # No session limit, so it would win on room.
    without = add_runner("plain", "https://plain:8002", "p" * 32)
    Runner.objects.filter(pk=without.pk).update(agents=False)
    default = Runner.objects.exclude(pk=without.pk).get()
    Runner.objects.filter(pk=default.pk).update(max_sessions=5)

    assert assign_runner(key_run.pk) == default


def test_a_key_run_fails_at_once_when_no_runner_has_the_agents(
    key_run: Run, settings: Any
) -> None:
    settings.RUNNER_SERVICE_URL = "http://runner-a:8002"
    settings.RUNNER_SERVICE_TOKEN = "t" * 32
    offer_agents()
    Runner.objects.update(agents=False)
    with pytest.raises(RuntimeError, match="can run Claude Code or Codex"):
        assign_runner(key_run.pk)


def test_a_run_is_never_charged_twice(key_run: Run) -> None:
    usage = {"run": key_run, "model": MODEL, "status_code": 200, "whole_run": True}
    ModelUsage.objects.create(**usage)
    with pytest.raises(IntegrityError), transaction.atomic():
        ModelUsage.objects.create(**usage)
    # The gateway still records each of a run's requests.
    for _ in range(2):
        ModelUsage.objects.create(**usage | {"whole_run": False})


def test_a_login_check_leaves_a_home_that_lost_the_agents(
    db: None, settings: Any
) -> None:
    settings.RUNNER_SERVICE_URL = "http://runner-a:8002"
    settings.RUNNER_SERVICE_TOKEN = "t" * 32
    offer_agents()
    home = Runner.objects.get()
    login = uuid.uuid4().hex
    assert runner_for_login(login) == home
    capable = add_runner("capable", "https://capable:8002", "c" * 32)
    Runner.objects.filter(pk=home.pk).update(agents=False)
    assert runner_for_login(login) == capable
