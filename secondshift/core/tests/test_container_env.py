import re
import shutil
from pathlib import Path

import pytest
from click.testing import CliRunner
from cryptography.fernet import Fernet

from secondshift.config.container_env import (
    generate_environment,
    generate_runner_environment,
    main,
)

DEPLOY = Path(__file__).resolve().parents[3] / "deploy"


def read_env(path: Path) -> dict[str, str]:
    return dict(
        line.split("=", 1)
        for line in path.read_text().splitlines()
        if line and not line.startswith("#")
    )


def test_role_files_are_private_and_have_only_their_required_settings(
    tmp_path: Path,
) -> None:
    generate_environment("app.example", tmp_path)
    web = read_env(tmp_path / "web.env")
    gateway = read_env(tmp_path / "gateway.env")
    worker = read_env(tmp_path / "worker.env")
    runner = read_env(tmp_path / "runner.env")
    for role in ("web", "gateway", "worker", "runner"):
        assert (tmp_path / f"{role}.env").stat().st_mode & 0o777 == 0o600
        assert read_env(tmp_path / f"{role}.env")["SECONDSHIFT_SERVICE"] == role
    for name in (
        "SECONDSHIFT_SECRET_KEY",
        "SECONDSHIFT_ENCRYPTION_KEY",
        "SECONDSHIFT_DATABASE_URL",
    ):
        assert web[name] == gateway[name] == worker[name]
        assert name not in runner
    Fernet(web["SECONDSHIFT_ENCRYPTION_KEY"].encode())
    assert (
        web["SECONDSHIFT_PUBLIC_URL"]
        == worker["SECONDSHIFT_PUBLIC_URL"]
        == "https://app.example"
    )
    assert "SECONDSHIFT_PUBLIC_URL" not in gateway
    # The gateway's agent broker runs workspace tools for subscription runs.
    assert (
        web["SECONDSHIFT_RUNNER_SERVICE_TOKEN"]
        == gateway["SECONDSHIFT_RUNNER_SERVICE_TOKEN"]
        == worker["SECONDSHIFT_RUNNER_SERVICE_TOKEN"]
    )
    assert (
        web["SECONDSHIFT_RUNNER_SERVICE_URL"]
        == gateway["SECONDSHIFT_RUNNER_SERVICE_URL"]
        == worker["SECONDSHIFT_RUNNER_SERVICE_URL"]
    )
    assert (
        worker["SECONDSHIFT_RUNNER_SERVICE_TOKEN"]
        == runner["SECONDSHIFT_RUNNER_SERVICE_TOKEN"]
    )
    assert "SECONDSHIFT_MODEL_GATEWAY_URL" not in gateway
    assert runner["SECONDSHIFT_RUNNER_WORK_ROOT"] == str(tmp_path / "runner")
    # Only the runner names sandbox images.
    assert runner["SECONDSHIFT_SANDBOX_DEFAULT"] == "python"
    assert runner["SECONDSHIFT_SANDBOX_PYTHON"].startswith("python:3.13-slim@sha256:")
    assert "SECONDSHIFT_SANDBOX_PYTHON_NODE" in runner
    for values in (web, gateway, worker):
        assert not any(name.startswith("SECONDSHIFT_SANDBOX_") for name in values)


def test_a_runner_on_another_host_gets_only_its_own_file(tmp_path: Path) -> None:
    generate_runner_environment("Runner-B.example", tmp_path)
    assert [path.name for path in tmp_path.glob("*.env")] == ["runner.env"]
    runner = read_env(tmp_path / "runner.env")
    assert (tmp_path / "runner.env").stat().st_mode & 0o777 == 0o600
    assert runner["SECONDSHIFT_SERVICE"] == "runner"
    # Caddy passes on the runner's own hostname.
    assert runner["SECONDSHIFT_RUNNER_ALLOWED_HOSTS"] == "runner-b.example"
    assert len(runner["SECONDSHIFT_RUNNER_SERVICE_TOKEN"]) >= 32
    assert runner["SECONDSHIFT_RUNNER_RUNTIME"] == "runsc"
    assert "SECONDSHIFT_SANDBOX_PYTHON" in runner
    assert "SECONDSHIFT_ENCRYPTION_KEY" not in runner


@pytest.mark.parametrize("existing", ["web.env", "runner.env", ".env"])
def test_generator_does_not_rekey_existing_installations(
    tmp_path: Path, existing: str
) -> None:
    (tmp_path / existing).write_text("keep-existing-keys")
    with pytest.raises(FileExistsError, match="reuse"):
        generate_environment("app.example", tmp_path)
    assert (tmp_path / existing).read_text() == "keep-existing-keys"
    assert len(list(tmp_path.iterdir())) == 1


@pytest.mark.parametrize(
    "hostname",
    [
        "https://app.example",
        "app.example/path",
        "app.example:443",
        "user:secret@app.example",
        "app.example\nSECONDSHIFT_DEBUG=true",
    ],
)
def test_hostname_cannot_inject_urls_credentials_or_env_variables(
    tmp_path: Path, hostname: str
) -> None:
    with pytest.raises(ValueError, match="DNS hostname"):
        generate_environment(hostname, tmp_path)
    assert not list(tmp_path.iterdir())


def test_the_command_writes_the_files_once(tmp_path: Path) -> None:
    arguments = ["--hostname", "app.example", "--directory", str(tmp_path)]

    created = CliRunner().invoke(main, arguments)
    again = CliRunner().invoke(main, arguments)

    assert created.exit_code == 0, created.output
    assert "Created web.env, gateway.env, worker.env and runner.env." in created.output
    assert again.exit_code == 1
    assert "Configuration already exists" in again.output


def test_the_command_writes_only_runner_env_for_a_runner(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        main,
        ["--runner", "--hostname", "runner-b.example", "--directory", str(tmp_path)],
    )

    assert result.exit_code == 0, result.output
    assert sorted(path.name for path in tmp_path.glob("*.env")) == ["runner.env"]


def test_the_command_refuses_a_url_for_a_hostname(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        main, ["--hostname", "https://app.example", "--directory", str(tmp_path)]
    )

    assert result.exit_code == 1
    assert "Use a DNS hostname" in result.output
    assert not list(tmp_path.glob("*.env"))


def set_up(
    directory: Path, setup: str, *options: str, hostname: str = "App.example"
) -> tuple[int, str]:
    shutil.copy(DEPLOY / setup / "compose.env.example", directory)
    result = CliRunner().invoke(
        main, ["--hostname", hostname, "--directory", str(directory), *options]
    )
    return result.exit_code, result.output


@pytest.mark.parametrize(
    ("setup", "options", "domain"),
    [
        ("production", [], "DOMAIN"),
        ("hosted", [], "DOMAIN"),
        ("runner", ["--runner"], "RUNNER_DOMAIN"),
    ],
)
def test_a_compose_folder_gets_its_hostname_and_passwords(
    tmp_path: Path, setup: str, options: list[str], domain: str
) -> None:
    code, output = set_up(tmp_path, setup, *options)
    assert code == 0, output
    assert "Created compose.env" in output
    assert (tmp_path / "compose.env").stat().st_mode & 0o777 == 0o600
    values = read_env(tmp_path / "compose.env")
    example = read_env(tmp_path / "compose.env.example")
    assert values[domain] == "app.example"
    passwords = {name: v for name, v in values.items() if name.endswith("_PASSWORD")}
    assert passwords
    assert len(set(passwords.values())) == len(passwords)
    assert all(re.fullmatch(r"[0-9a-f]{64}", value) for value in passwords.values())
    # Nothing else changes, and no password is printed.
    assert {k: v for k, v in values.items() if k not in {domain, *passwords}} == {
        k: v for k, v in example.items() if k not in {domain, *passwords}
    }
    assert not any(value in output for value in passwords.values())


def test_options_fill_in_the_compose_settings(tmp_path: Path) -> None:
    code, output = set_up(
        tmp_path, "production", "--storage", "filesystem", "--runner-root", "/data/run"
    )
    assert code == 0, output
    assert "ARTIFACT_" not in output
    values = read_env(tmp_path / "compose.env")
    assert values["ARTIFACT_STORAGE"] == "filesystem"
    assert values["RUNNER_ROOT"] == "/data/run"


def test_the_sandbox_backend_is_set_for_hosted_only(tmp_path: Path) -> None:
    hosted, production = tmp_path / "hosted", tmp_path / "production"
    hosted.mkdir()
    production.mkdir()
    assert set_up(hosted, "hosted", "--sandbox-backend", "e2b")[0] == 0
    assert read_env(hosted / "compose.env")["SANDBOX_BACKEND"] == "e2b"
    code, output = set_up(production, "production", "--sandbox-backend", "e2b")
    assert code == 1
    assert "no SANDBOX_BACKEND setting" in output
    assert not list(production.glob("*.env"))


def test_an_existing_compose_env_is_kept(tmp_path: Path) -> None:
    (tmp_path / "compose.env").write_text("POSTGRES_PASSWORD=in-use\n")
    code, output = set_up(tmp_path, "production", "--storage", "filesystem")
    assert code == 1
    assert "there is a compose.env already" in output
    assert [path.name for path in tmp_path.glob("*.env")] == ["compose.env"]
    code, output = set_up(tmp_path, "production")
    assert code == 0, output
    assert "Created compose.env" not in output
    assert (tmp_path / "compose.env").read_text() == "POSTGRES_PASSWORD=in-use\n"


def test_no_compose_env_without_an_example(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        main, ["--hostname", "app.example", "--directory", str(tmp_path)]
    )
    assert result.exit_code == 0
    assert not (tmp_path / "compose.env").exists()


@pytest.mark.parametrize(
    ("setup", "options", "problem"),
    [
        ("runner", [], "Add --runner"),
        ("production", ["--runner"], "--runner is for the deploy/runner folder"),
    ],
)
def test_the_runner_option_must_match_the_folder(
    tmp_path: Path, setup: str, options: list[str], problem: str
) -> None:
    code, output = set_up(tmp_path, setup, *options)
    assert code == 1
    assert problem in output
    assert not list(tmp_path.glob("*.env"))


def test_a_runner_folder_is_known_by_its_first_line_too(tmp_path: Path) -> None:
    (tmp_path / "compose.env.example").write_text("RUNNER_DOMAIN=x\n")
    options = ["--hostname", "runner-b.example", "--directory", str(tmp_path)]
    assert "Add --runner" in CliRunner().invoke(main, options).output
    result = CliRunner().invoke(main, [*options, "--runner"])
    assert result.exit_code == 0, result.output
    assert read_env(tmp_path / "compose.env") == {"RUNNER_DOMAIN": "runner-b.example"}


@pytest.mark.parametrize(
    "folder",
    [
        "relative",
        "/",
        "/a b",
        "/a$b",
        "/a\nX=1",
        "",
        "/srv//runner",
        "/srv/runner/",
        "/srv/../runner",
        "/srv/./runner",
        "/..",
    ],
)
def test_the_runner_folder_must_be_a_plain_path(tmp_path: Path, folder: str) -> None:
    code, output = set_up(tmp_path, "production", "--runner-root", folder)
    assert code == 1
    assert "plain absolute path" in output
    assert not list(tmp_path.glob("*.env"))
