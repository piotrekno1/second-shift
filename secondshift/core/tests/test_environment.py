import os
from pathlib import Path

import pytest

from secondshift.config.app import select_settings
from secondshift.config.constants import (
    ENVIRONMENT_VAR,
    SETTINGS_MODULE_VAR,
    Environment,
)
from secondshift.config.first_run import default_runner_images, write_generated_env
from secondshift.core.tests.test_settings import load_settings

COMMON = {
    "SECONDSHIFT_SECRET_KEY": "test-server-signing-key",
    "SECONDSHIFT_ENCRYPTION_KEY": "x2Ce3x8qg2ZDiZ0T3W2WXZkCw5rN0p8D2kMlcV1Wq3E=",
    "SECONDSHIFT_DATABASE_URL": "sqlite:///:memory:",
}
WEB = {
    **COMMON,
    "SECONDSHIFT_PUBLIC_URL": "https://app.example",
    "SECONDSHIFT_RUNNER_RUNTIME": "runsc",
}
WORKER = {
    **WEB,
    "SECONDSHIFT_RUNNER_SERVICE_URL": "http://runner:8002",
    "SECONDSHIFT_MODEL_GATEWAY_URL": "http://gateway:8001",
    "SECONDSHIFT_RUNNER_SERVICE_TOKEN": "worker-runner-test-token-at-least-32-characters",
}


@pytest.mark.parametrize(
    ("role", "values"), [("web", WEB), ("gateway", COMMON), ("worker", WORKER)]
)
def test_production_roles_start_with_only_their_settings(
    tmp_path: Path, role: str, values: dict[str, str]
) -> None:
    result = load_settings(
        "secondshift.config.settings.production",
        tmp_path,
        SECONDSHIFT_ENV="production",
        SECONDSHIFT_SERVICE=role,
        **values,
    )
    assert result.returncode == 0, result.stderr


def test_web_derives_host_and_csrf_origin_from_public_url(tmp_path: Path) -> None:
    result = load_settings(
        "secondshift.config.settings.production",
        tmp_path,
        script="print(s.ALLOWED_HOSTS); print(s.CSRF_TRUSTED_ORIGINS)",
        SECONDSHIFT_ENV="production",
        SECONDSHIFT_SERVICE="web",
        **WEB,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["['app.example']", "['https://app.example']"]


def test_worker_requires_internal_endpoints_and_long_token_without_leaking_values(
    tmp_path: Path,
) -> None:
    result = load_settings(
        "secondshift.config.settings.production",
        tmp_path,
        SECONDSHIFT_ENV="production",
        SECONDSHIFT_SERVICE="worker",
        **WEB,
    )
    assert result.returncode != 0
    for name in (
        "SECONDSHIFT_RUNNER_SERVICE_URL",
        "SECONDSHIFT_MODEL_GATEWAY_URL",
        "SECONDSHIFT_RUNNER_SERVICE_TOKEN",
    ):
        assert name in result.stderr
    assert COMMON["SECONDSHIFT_SECRET_KEY"] not in result.stderr
    weak = {**WORKER, "SECONDSHIFT_RUNNER_SERVICE_TOKEN": "short-private-value"}
    result = load_settings(
        "secondshift.config.settings.production",
        tmp_path,
        SECONDSHIFT_ENV="production",
        SECONDSHIFT_SERVICE="worker",
        **weak,
    )
    assert result.returncode != 0
    assert "at least 32 characters" in result.stderr
    assert weak["SECONDSHIFT_RUNNER_SERVICE_TOKEN"] not in result.stderr


def test_runner_accepts_prefixed_settings_without_control_plane_keys(
    tmp_path: Path,
) -> None:
    database = tmp_path / "runner.sqlite3"
    result = load_settings(
        "secondshift.config.settings.runner",
        tmp_path,
        script="print(s.ALLOWED_HOSTS); print(s.DATABASES['default']['NAME']); print(hasattr(s, 'FIELD_ENCRYPTION_KEY'))",
        SECONDSHIFT_RUNNER_DATABASE_URL=f"sqlite:///{database}",
        SECONDSHIFT_RUNNER_ALLOWED_HOSTS="private-runner",
        SECONDSHIFT_RUNNER_SERVICE_TOKEN="t" * 32,
        SECONDSHIFT_SANDBOX_PYTHON="python:3.13-slim@sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc",
        SECONDSHIFT_SANDBOX_DEFAULT="python",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ["['private-runner']", str(database), "False"]


def test_the_runner_refuses_to_start_without_a_default_sandbox(
    tmp_path: Path,
) -> None:
    result = load_settings(
        "secondshift.config.settings.runner",
        tmp_path,
        SECONDSHIFT_RUNNER_SERVICE_TOKEN="t" * 32,
    )

    assert result.returncode != 0
    assert "Set SECONDSHIFT_SANDBOX_DEFAULT to the sandbox" in result.stderr


def test_the_runner_says_how_to_rename_an_old_image_setting(tmp_path: Path) -> None:
    result = load_settings(
        "secondshift.config.settings.runner",
        tmp_path,
        SECONDSHIFT_RUNNER_SERVICE_TOKEN="t" * 32,
        SECONDSHIFT_RUNNER_IMAGE="registry.example/mine:1",
    )

    assert result.returncode != 0
    assert "SECONDSHIFT_RUNNER_IMAGE is replaced" in result.stderr


@pytest.mark.parametrize(
    "url",
    [
        "https://",
        "https://app.example/path",
        "https://user:secret@app.example",
        "https://app.example?token=secret",
        "https://app.example:99999",
        "https://[broken",
    ],
)
def test_public_url_is_an_origin_and_errors_do_not_reveal_its_value(
    tmp_path: Path, url: str
) -> None:
    result = load_settings(
        "secondshift.config.settings.production",
        tmp_path,
        SECONDSHIFT_ENV="production",
        SECONDSHIFT_SERVICE="web",
        **{**WEB, "SECONDSHIFT_PUBLIC_URL": url},
    )
    assert result.returncode != 0
    assert "SECONDSHIFT_PUBLIC_URL must be" in result.stderr
    assert url not in result.stderr


def test_worker_concurrency_is_a_positive_job_count(tmp_path: Path) -> None:
    result = load_settings(
        "secondshift.config.settings.production",
        tmp_path,
        SECONDSHIFT_ENV="production",
        SECONDSHIFT_SERVICE="worker",
        SECONDSHIFT_RUN_CONCURRENCY="0",
        **WORKER,
    )
    assert result.returncode != 0
    assert "SECONDSHIFT_RUN_CONCURRENCY must be positive" in result.stderr


def test_old_secret_names_are_not_read(tmp_path: Path) -> None:
    old = {
        "DJANGO_SECRET_KEY": "old-signing-value",
        "FIELD_ENCRYPTION_KEY": COMMON["SECONDSHIFT_ENCRYPTION_KEY"],
        "DATABASE_URL": "sqlite:///:memory:",
        "FRONTEND_URL": "https://old.example",
    }
    result = load_settings(
        "secondshift.config.settings.production",
        tmp_path,
        SECONDSHIFT_ENV="production",
        SECONDSHIFT_RUNNER_RUNTIME="runsc",
        **old,
    )
    assert result.returncode != 0
    for name in (
        "SECONDSHIFT_SECRET_KEY",
        "SECONDSHIFT_ENCRYPTION_KEY",
        "SECONDSHIFT_DATABASE_URL",
        "SECONDSHIFT_PUBLIC_URL",
    ):
        assert name in result.stderr
    assert old["DJANGO_SECRET_KEY"] not in result.stderr


def test_old_environment_selector_is_not_used(monkeypatch: pytest.MonkeyPatch) -> None:

    monkeypatch.delenv(ENVIRONMENT_VAR, raising=False)
    monkeypatch.delenv(SETTINGS_MODULE_VAR, raising=False)
    monkeypatch.setenv("DJANGO_ENV", "production")
    select_settings(Environment.LOCAL)
    assert os.environ[ENVIRONMENT_VAR] == "local"


def test_generated_keyfile_uses_only_the_new_key_names(tmp_path: Path) -> None:

    write_generated_env(tmp_path)
    content = (tmp_path / ".env").read_text()
    assert "SECONDSHIFT_SECRET_KEY=" in content
    assert "SECONDSHIFT_ENCRYPTION_KEY=" in content
    assert "DJANGO_SECRET_KEY=" not in content
    assert "\nFIELD_ENCRYPTION_KEY=" not in content


def test_an_older_runner_env_gets_the_default_images_once(tmp_path: Path) -> None:
    write_generated_env(tmp_path)
    token = "SECONDSHIFT_RUNNER_SERVICE_TOKEN=" + "r" * 40 + "\n"
    # A runner.env from before images came only from env.
    (tmp_path / "runner.env").write_text(token)

    write_generated_env(tmp_path)
    write_generated_env(tmp_path)

    assert (tmp_path / "runner.env").read_text() == (
        token + "\n" + default_runner_images()
    )


def test_images_someone_set_are_never_touched(tmp_path: Path) -> None:
    write_generated_env(tmp_path)
    mine = (
        "SECONDSHIFT_RUNNER_SERVICE_TOKEN=" + "r" * 40 + "\n"
        "SECONDSHIFT_SANDBOX_DEFAULT=mine\n"
        "SECONDSHIFT_SANDBOX_MINE=registry.example/sandbox@sha256:" + "a" * 64 + "\n"
    )
    (tmp_path / "runner.env").write_text(mine)

    write_generated_env(tmp_path)

    assert (tmp_path / "runner.env").read_text() == mine


BACKEND = "print(s.RUNNER_SANDBOX_BACKEND)"
SANDBOX = {
    "SECONDSHIFT_RUNNER_SERVICE_TOKEN": "t" * 32,
    "SECONDSHIFT_SANDBOX_PYTHON": "python:3.13-slim@sha256:" + "c" * 64,
    "SECONDSHIFT_SANDBOX_DEFAULT": "python",
}


def test_a_server_runner_on_docker_requires_gvisor(tmp_path: Path) -> None:
    plain = load_settings(
        "secondshift.config.settings.runner",
        tmp_path / "server",
        script=BACKEND,
        SECONDSHIFT_RUNNER_RUNTIME="docker",
        **SANDBOX,
    )
    local = load_settings(
        "secondshift.config.settings.runner",
        tmp_path / "local",
        script=BACKEND,
        SECONDSHIFT_ENV="local",
        SECONDSHIFT_RUNNER_RUNTIME="docker",
        **SANDBOX,
    )

    assert plain.returncode != 0
    assert "must be runsc (gVisor) on a server" in plain.stderr
    assert local.returncode == 0, local.stderr


@pytest.mark.parametrize("transport", [None, "websocket", "invalid"])
def test_namespace_transport_is_explicit(tmp_path: Path, transport: str | None) -> None:
    options = {"SECONDSHIFT_RUNNER_NAMESPACE_TRANSPORT": transport} if transport else {}
    result = load_settings(
        "secondshift.config.settings.runner",
        tmp_path,
        script="print(s.RUNNER_NAMESPACE_TRANSPORT)",
        SECONDSHIFT_RUNNER_SANDBOX_BACKEND="namespace",
        SECONDSHIFT_RUNNER_NAMESPACE_TOKEN="ns-token",
        **SANDBOX,
        **options,
    )
    if transport == "invalid":
        assert result.returncode != 0
        assert "SECONDSHIFT_RUNNER_NAMESPACE_TRANSPORT must be one of" in result.stderr
    else:
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == (transport or "ssh")


def test_a_namespace_runner_needs_a_token_and_no_gvisor(tmp_path: Path) -> None:
    namespace = {
        **SANDBOX,
        "SECONDSHIFT_RUNNER_SANDBOX_BACKEND": "namespace",
        "SECONDSHIFT_RUNNER_RUNTIME": "docker",
    }
    missing = load_settings(
        "secondshift.config.settings.runner",
        tmp_path / "missing",
        script=BACKEND,
        **namespace,
    )
    ready = load_settings(
        "secondshift.config.settings.runner",
        tmp_path / "ready",
        script=BACKEND,
        SECONDSHIFT_RUNNER_NAMESPACE_TOKEN="ns-token",
        **namespace,
    )
    unknown = load_settings(
        "secondshift.config.settings.runner",
        tmp_path / "unknown",
        script=BACKEND,
        SECONDSHIFT_RUNNER_SANDBOX_BACKEND="local",
        **SANDBOX,
    )

    assert missing.returncode != 0
    assert "SECONDSHIFT_RUNNER_NAMESPACE_TOKEN must be set" in missing.stderr
    assert ready.returncode == 0, ready.stderr
    assert ready.stdout.strip() == "namespace"
    assert unknown.returncode != 0
    assert "SECONDSHIFT_RUNNER_SANDBOX_BACKEND must be one of" in unknown.stderr


def test_a_runner_lists_every_problem_and_checks_its_limits(tmp_path: Path) -> None:
    both = load_settings(
        "secondshift.config.settings.runner",
        tmp_path / "both",
        script=BACKEND,
        SECONDSHIFT_RUNNER_SANDBOX_BACKEND="namespace",
        **{**SANDBOX, "SECONDSHIFT_RUNNER_SERVICE_TOKEN": ""},
    )
    short = load_settings(
        "secondshift.config.settings.runner",
        tmp_path / "short",
        script=BACKEND,
        **{**SANDBOX, "SECONDSHIFT_RUNNER_SERVICE_TOKEN": "short"},
    )
    memory = load_settings(
        "secondshift.config.settings.runner",
        tmp_path / "memory",
        script=BACKEND,
        SECONDSHIFT_RUNNER_MEMORY="2 gigs",
        **SANDBOX,
    )

    assert both.returncode != 0
    assert "Runner settings are incomplete" in both.stderr
    assert "SECONDSHIFT_RUNNER_SERVICE_TOKEN must be set" in both.stderr
    assert "SECONDSHIFT_RUNNER_NAMESPACE_TOKEN must be set" in both.stderr
    assert short.returncode != 0
    assert "SERVICE_TOKEN must contain at least 32 characters" in short.stderr
    # On Docker too, a bad limit stops the runner, not its first sandbox.
    assert memory.returncode != 0
    assert "SECONDSHIFT_RUNNER_MEMORY must be a memory size" in memory.stderr


def test_an_e2b_runner_needs_a_key_and_no_gvisor(tmp_path: Path) -> None:
    e2b = {
        **SANDBOX,
        "SECONDSHIFT_RUNNER_SANDBOX_BACKEND": "e2b",
        "SECONDSHIFT_RUNNER_RUNTIME": "docker",
    }
    missing = load_settings(
        "secondshift.config.settings.runner",
        tmp_path / "missing",
        script=BACKEND,
        **e2b,
    )
    ready = load_settings(
        "secondshift.config.settings.runner",
        tmp_path / "ready",
        script=BACKEND,
        SECONDSHIFT_RUNNER_E2B_API_KEY="e2b-key",
        **e2b,
    )
    bad_template = load_settings(
        "secondshift.config.settings.runner",
        tmp_path / "template",
        script=BACKEND,
        SECONDSHIFT_RUNNER_E2B_API_KEY="e2b-key",
        SECONDSHIFT_RUNNER_E2B_TEMPLATE="Not A Template",
        **e2b,
    )

    assert missing.returncode != 0
    assert "SECONDSHIFT_RUNNER_E2B_API_KEY must be set" in missing.stderr
    assert ready.returncode == 0, ready.stderr
    assert ready.stdout.strip() == "e2b"
    assert bad_template.returncode != 0
    assert (
        "SECONDSHIFT_RUNNER_E2B_TEMPLATE must be an E2B template name"
        in bad_template.stderr
    )
