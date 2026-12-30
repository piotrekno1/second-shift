import json
import time
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.management import call_command
from django.test import Client

from secondshift.core import health
from secondshift.fleet.dao import (
    mark_runner_failing,
    set_runner_environments,
    set_runner_state,
)
from secondshift.fleet.models import Runner
from secondshift.fleet.registry import add_runner
from secondshift.version import build

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture(autouse=True)
def commit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECONDSHIFT_REVISION", "60ab18ab" + "0" * 32)
    cache.clear()


@pytest.fixture
def report(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    def send(gateway: int = 200, minutes_ago: int = 0) -> None:
        monkeypatch.setattr(
            health.httpx,
            "get",
            lambda url, **kwargs: httpx.Response(gateway),
        )
        now = time.time()
        with monkeypatch.context() as clock:
            clock.setattr(health.time, "time", lambda: now - minutes_ago * 60)
            health.report_worker()

    return send


def make_runner(name: str, runs: str) -> Runner:
    runner = add_runner(name, f"https://{name}.example", name * 40, "default", None)
    set_runner_environments(runner.pk, {}, "", None, "", runs)
    return runner


def status(capsys: pytest.CaptureFixture[str]) -> tuple[int, dict[str, Any]]:
    code = 0
    try:
        call_command("status", "--json")
    except SystemExit as stopped:
        code = int(stopped.code or 0)
    return code, json.loads(capsys.readouterr().out)


def test_public_health_covers_the_worker_and_hides_the_build(
    client: Client, report: Callable[..., None]
) -> None:
    assert client.get("/-/health/?format=json").status_code == 500

    report()
    response = client.get("/-/health/?format=json")
    assert response.status_code == 200
    assert build() not in response.text

    report(minutes_ago=14)
    response = client.get("/-/health/?format=json")
    assert response.status_code == 500
    assert "last reported 14 minutes ago" in response.text


def test_only_a_superuser_sees_the_status_page(
    client: Client, report: Callable[..., None]
) -> None:
    report()
    users = get_user_model().objects
    member = users.create_user("member", "member@example.com", "pass")
    operator = users.create_superuser("operator", "operator@example.com", "pass")

    assert client.get("/-/status/").headers["Location"].startswith("/-/admin/login/")
    client.force_login(member)
    assert client.get("/-/status/").status_code == 302
    client.force_login(operator)
    response = client.get("/-/status/")
    assert response.status_code == 200
    assert f"Build({build()})" in response.text


def test_status_shows_what_is_deployed(
    report: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    report()
    make_runner("main", build())
    make_runner("old", "0.3.1")
    make_runner("silent", "")

    code, checks = status(capsys)

    assert code == 0
    assert build().endswith("(60ab18ab)")
    assert checks["build"] == {"status": "ok", "detail": build()}
    assert checks["worker"] == {"status": "ok", "detail": build()}
    assert checks["gateway"]["status"] == "ok"
    # Another version is worth a look. It is not a failure.
    assert checks["runners"] == {
        "status": "warn",
        "detail": f"main {build()}; old 0.3.1, differs from this server; "
        "silent version unknown",
    }


def test_status_fails_when_a_service_is_down(
    report: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    report(gateway=500)
    mark_runner_failing(make_runner("main", build()).pk)

    code, checks = status(capsys)

    assert code == 1
    assert checks["gateway"]["status"] == "fail"
    assert checks["runners"]["status"] == "fail"
    assert checks["runners"]["detail"].startswith("Not answering: main.")
    assert checks["worker"]["status"] == "ok"


@pytest.mark.parametrize(
    ("state", "result"),
    [(Runner.State.DRAINING, "fail"), (Runner.State.DOWN, "ok")],
)
def test_a_draining_runner_must_still_answer(
    state: str,
    result: str,
    report: Callable[..., None],
    capsys: pytest.CaptureFixture[str],
) -> None:
    # It may still be finishing runs. One marked down is not expected to answer.
    report()
    mark_runner_failing(make_runner("main", build()).pk)
    set_runner_state("main", state)

    assert status(capsys)[1]["runners"]["status"] == result
