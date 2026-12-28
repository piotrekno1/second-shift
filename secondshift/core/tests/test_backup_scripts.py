"""Run deploy/backup.sh and deploy/restore.sh against a fake Docker."""

import os
import shutil
import subprocess
import sys
import tarfile
from dataclasses import dataclass
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
SERVICES = "caddy web gateway worker runner"
SETUPS = ["production", "hosted"]
# The lines of `docker compose config` that say where a volume is.
STORAGE = """\
        source: artifacts
        target: /artifacts
volumes:
  artifacts:
    name: secondshift_artifacts"""


@dataclass
class Server:
    root: Path
    setup: str

    @property
    def checkout(self) -> Path:
        return self.root / "checkout"

    @property
    def env_file(self) -> Path:
        return self.checkout / "deploy" / self.setup / "compose.env"

    @property
    def runner_folder(self) -> Path:
        return self.root / "runner"

    def runner_mount(self) -> str:
        if not self.env_file.exists():
            return ""
        folder = self.env_file.read_text().partition("RUNNER_ROOT=")[2].strip()
        return f"bind {folder} {folder}"

    def volume(self, name: str) -> Path:
        return self.root / "docker" / "volumes" / f"secondshift_{name}"

    @property
    def runner_data(self) -> Path:
        return (
            self.runner_folder
            if self.setup == "production"
            else self.volume("runner_data")
        )

    def calls(self) -> list[str]:
        path = self.root / "docker" / "calls"
        return path.read_text().splitlines() if path.exists() else []

    def started(self) -> bool:
        return any(" up -d [" in call for call in self.calls())

    def run(
        self, script: str, *args: str, **env: str
    ) -> subprocess.CompletedProcess[str]:
        (self.root / "docker" / "calls").unlink(missing_ok=True)
        return subprocess.run(
            ["sh", str(self.checkout / "deploy" / script), *args],
            cwd=self.root,
            env={
                "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}",
                "FAKE_DOCKER": str(self.root / "docker"),
                "FAKE_DOCKER_RUNNING": f"postgres {SERVICES}",
                "FAKE_DOCKER_RUNNER_MOUNT": self.runner_mount(),
                "FAKE_DOCKER_BASE": STORAGE,
                "FAKE_DOCKER_EXTRA": STORAGE,
                **env,
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )

    def back_up(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        # Relative paths start from the folder the script is run in.
        return self.run(
            "backup.sh", "--to", "data", "--secrets-to", "secrets", *args, **env
        )

    def restore(self, **env: str) -> subprocess.CompletedProcess[str]:
        return self.run("restore.sh", str(self.data), str(self.secrets), **env)

    @property
    def data(self) -> Path:
        [folder] = (self.root / "data").iterdir()
        return folder

    @property
    def secrets(self) -> Path:
        [folder] = (self.root / "secrets").iterdir()
        return folder

    def lose(self) -> None:
        shutil.rmtree(self.root / "docker" / "volumes")
        shutil.rmtree(self.runner_folder, ignore_errors=True)
        for path in self.env_file.parent.glob("*.env"):
            path.unlink()


def make_server(root: Path, setup: str) -> Server:
    server = Server(root, setup)
    shutil.copytree(ROOT / "deploy", server.checkout / "deploy")
    for env in (server.checkout / "deploy").glob("*/*.env"):
        env.unlink()
    lines = ["ARTIFACT_STORAGE=filesystem"]
    if setup == "production":
        lines.append(f"RUNNER_ROOT={server.runner_folder}")
    server.env_file.write_text("\n".join(lines) + "\n")
    for role in ("web", "gateway", "worker", "runner"):
        (server.env_file.parent / f"{role}.env").write_text(f"KEY={role}\n")
    for name in ("postgres_data", "artifacts", "caddy_data", "caddy_config"):
        server.volume(name).mkdir(parents=True)
        (server.volume(name) / "file").write_text(name)
    for folder in ("agent-auth", "sessions"):
        (server.runner_data / folder).mkdir(parents=True)
        (server.runner_data / folder / "file").write_text(folder)
    docker = root / "bin" / "docker"
    docker.parent.mkdir()
    fake = Path(__file__).with_name("fake_docker.py")
    docker.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n')
    docker.chmod(0o755)
    return server


@pytest.fixture(params=SETUPS)
def server(request: pytest.FixtureRequest, tmp_path: Path) -> Server:
    return make_server(tmp_path, request.param)


@pytest.fixture
def production(tmp_path: Path) -> Server:
    return make_server(tmp_path, "production")


@pytest.fixture
def backed_up(server: Server) -> Server:
    result = server.back_up()
    assert result.returncode == 0, result.stderr
    return server


@pytest.fixture
def lost(backed_up: Server) -> Server:
    backed_up.lose()
    return backed_up


def test_a_backup_restores_onto_an_empty_server(lost: Server) -> None:
    result = lost.restore()
    assert result.returncode == 0, result.stderr
    assert (lost.runner_data / "agent-auth" / "file").read_text() == "agent-auth"
    assert not (lost.runner_data / "sessions").exists()
    assert (lost.volume("artifacts") / "file").read_text() == "artifacts"
    assert lost.env_file.exists()
    for database in ("secondshift", "secondshift_runner"):
        assert (lost.root / "docker" / f"{database}.restored").exists()
    assert lost.started()


def test_secrets_stay_out_of_the_data_backup(backed_up: Server) -> None:
    names = {path.name for path in backed_up.data.iterdir()}
    assert names == {
        "secondshift.dump",
        "secondshift_runner.dump",
        "artifacts.tgz",
        "caddy_data.tgz",
        "caddy_config.tgz",
        "backup-id",
    }
    assert backed_up.data.stat().st_mode & 0o077 == 0
    assert backed_up.secrets.stat().st_mode & 0o077 == 0


def test_a_backup_starts_only_what_was_running(server: Server) -> None:
    result = server.back_up(FAKE_DOCKER_RUNNING="postgres web caddy")
    assert result.returncode == 0, result.stderr
    [start] = [call for call in server.calls() if " start " in call]
    assert " start caddy web [" in start


def test_no_start_leaves_it_stopped(server: Server) -> None:
    result = server.back_up("--no-start")
    assert result.returncode == 0, result.stderr
    assert not any(" start " in call for call in server.calls())


def test_a_failed_backup_starts_again_and_is_not_kept_as_good(server: Server) -> None:
    result = server.back_up("--no-start", FAKE_DOCKER_FAIL="pg_dump")
    assert result.returncode != 0
    assert any(" start " in call for call in server.calls())
    assert server.data.name.endswith(".partial")
    assert server.secrets.name.endswith(".partial")


def test_a_damaged_dump_fails_the_backup(server: Server) -> None:
    result = server.back_up(FAKE_DOCKER_FAIL="pg_restore -f /dev/null")
    assert result.returncode != 0
    assert "is damaged" in result.stderr
    assert server.data.name.endswith(".partial")


@pytest.mark.parametrize(
    "change",
    [
        STORAGE.replace("secondshift_artifacts", "my_artifacts"),
        STORAGE.replace("source: artifacts", "source: mine"),
        STORAGE + "\n    driver_opts:\n      device: /live",
    ],
)
def test_a_compose_file_that_moves_the_data_is_refused(
    lost: Server, change: str
) -> None:
    result = lost.run(
        "restore.sh",
        "-f",
        "extra.yaml",
        str(lost.data),
        str(lost.secrets),
        FAKE_DOCKER_EXTRA=change,
    )
    assert result.returncode != 0
    assert "changes where SecondShift stores its data" in result.stderr
    assert "Nothing was restored" in result.stderr
    assert not lost.env_file.exists()

    assert lost.restore().returncode == 0
    result = lost.run("backup.sh", "-f", "extra.yaml", FAKE_DOCKER_EXTRA=change)
    assert result.returncode != 0
    assert "changes where SecondShift stores its data" in result.stderr
    assert not any(" stop " in call for call in lost.calls())


def test_a_compose_file_that_keeps_the_data_is_fine(server: Server) -> None:
    result = server.back_up(
        "-f", "extra.yaml", FAKE_DOCKER_EXTRA=f"{STORAGE}\n  other:\n    name: other"
    )
    assert result.returncode == 0, result.stderr


def test_a_missing_volume_stops_the_backup(server: Server) -> None:
    shutil.rmtree(server.volume("caddy_data"))
    result = server.back_up()
    assert result.returncode != 0
    assert "secondshift_caddy_data doesn't exist" in result.stderr
    assert not server.volume("caddy_data").exists()
    assert not any(" stop " in call for call in server.calls())


def test_only_one_backup_or_restore_runs_at_a_time(backed_up: Server) -> None:
    lock = backed_up.root / "docker" / "secondshift-backup-lock"
    assert not lock.exists()
    lock.touch()
    for result in (
        backed_up.run("backup.sh", "--to", "x", "--secrets-to", "y"),
        backed_up.restore(),
    ):
        assert result.returncode != 0
        assert "Another backup or restore may be running" in result.stderr
        # The other run still holds it.
        assert lock.exists()
        assert not any(call.startswith("compose") for call in backed_up.calls())


def test_a_failure_releases_the_lock(server: Server) -> None:
    assert server.back_up(FAKE_DOCKER_FAIL="pg_dump").returncode != 0
    assert not (server.root / "docker" / "secondshift-backup-lock").exists()


@pytest.mark.parametrize("mount", ["bind /old /old", "bind /old {}", "volume x {}"])
def test_a_runner_that_keeps_its_data_elsewhere_is_refused(
    production: Server, mount: str
) -> None:
    result = production.back_up(
        FAKE_DOCKER_RUNNER_MOUNT=mount.format(production.runner_folder)
    )
    assert result.returncode != 0
    assert "The runner doesn't use" in result.stderr
    assert not any(" stop " in call for call in production.calls())


def test_settings_compose_cannot_use_stop_the_restore(lost: Server) -> None:
    result = lost.restore(FAKE_DOCKER_FAIL="config --quiet")
    assert result.returncode != 0
    assert "Compose can't use the settings" in result.stderr
    assert "Nothing was restored" in result.stderr
    assert not lost.env_file.exists()


def test_a_backup_never_lands_in_an_older_one(server: Server) -> None:
    date = server.root / "bin" / "date"
    date.write_text("#!/bin/sh\necho 20261025-013000\n")
    date.chmod(0o755)
    assert server.back_up().returncode == 0
    before = sorted(server.data.iterdir())
    result = server.back_up()
    assert result.returncode != 0
    assert "already exists" in result.stderr
    assert sorted(server.data.iterdir()) == before
    assert not any(" stop " in call for call in server.calls())


def test_a_backup_needs_postgres(server: Server) -> None:
    result = server.back_up(FAKE_DOCKER_RUNNING=SERVICES)
    assert result.returncode != 0
    assert not any(" stop " in call for call in server.calls())


def test_a_restore_refuses_a_live_server(backed_up: Server) -> None:
    before = backed_up.env_file.read_text() + "# newer\n"
    backed_up.env_file.write_text(before)
    result = backed_up.restore()
    assert result.returncode != 0
    assert "secondshift_postgres_data already exists" in result.stderr
    assert "Nothing was restored" in result.stderr
    assert "down -v" not in result.stderr
    assert backed_up.env_file.read_text() == before


@pytest.mark.parametrize("name", ["artifacts", "caddy_config"])
def test_a_restore_refuses_any_leftover_volume(lost: Server, name: str) -> None:
    lost.volume(name).mkdir(parents=True)
    result = lost.restore()
    assert result.returncode != 0
    assert "Nothing was restored" in result.stderr
    assert not lost.env_file.exists()


def test_a_restore_stops_when_docker_is_unreachable(lost: Server) -> None:
    result = lost.restore(FAKE_DOCKER_FAIL="volume ls")
    assert result.returncode != 0
    assert "Nothing was restored" in result.stderr
    assert not lost.env_file.exists()


@pytest.mark.parametrize(
    "name", ["secondshift.dump", "secondshift_runner.dump", "artifacts.tgz"]
)
@pytest.mark.parametrize("damage", ["truncate", "delete"])
def test_a_restore_checks_the_whole_backup_first(
    lost: Server, name: str, damage: str
) -> None:
    path = lost.data / name
    if damage == "delete":
        path.unlink()
    else:
        path.write_bytes(path.read_bytes()[:-3])
    result = lost.restore()
    assert result.returncode != 0
    assert "Nothing was restored" in result.stderr
    assert not lost.env_file.exists()
    assert not lost.runner_folder.exists()


def test_a_restore_refuses_secrets_from_another_backup(lost: Server) -> None:
    (lost.secrets / "backup-id").write_text("another\n")
    result = lost.restore()
    assert result.returncode != 0
    assert "are from different backups" in result.stderr
    assert "Nothing was restored" in result.stderr
    (lost.secrets / "backup-id").unlink()
    assert lost.restore().returncode != 0


def test_a_backup_made_without_the_script_restores(lost: Server) -> None:
    (lost.data / "backup-id").unlink()
    (lost.secrets / "backup-id").unlink()
    result = lost.restore()
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("damage", ["truncate", "delete"])
def test_a_restore_needs_a_readable_config(lost: Server, damage: str) -> None:
    path = lost.secrets / "config.tgz"
    if damage == "delete":
        path.unlink()
    else:
        path.write_bytes(path.read_bytes()[:40])
    result = lost.restore()
    assert result.returncode != 0
    assert "Nothing was restored" in result.stderr


def test_a_partial_restore_says_what_to_clear(lost: Server) -> None:
    result = lost.restore(FAKE_DOCKER_FAIL="--exit-on-error")
    assert result.returncode != 0
    assert "stopped partway" in result.stderr
    # Only our volumes. The person's own Compose file can have others.
    assert "down -v" not in result.stderr
    assert "docker volume rm -f secondshift_postgres_data" in result.stderr
    assert (str(lost.runner_folder) in result.stderr) == (lost.setup == "production")
    assert not lost.started()


def test_a_failed_start_keeps_the_restored_data(lost: Server) -> None:
    # The last call, which starts every service.
    result = lost.restore(FAKE_DOCKER_FAIL="yaml up -d")
    # `up -d --wait postgres` fails first, so let that one through.
    assert "stopped partway" in result.stderr
    shutil.rmtree(lost.root / "docker" / "volumes", ignore_errors=True)
    shutil.rmtree(lost.runner_folder, ignore_errors=True)
    docker = lost.root / "bin" / "docker"
    docker.write_text(
        docker.read_text().replace(
            "exec ", 'case "$*" in *" up -d") exit 1 ;; esac\nexec '
        )
    )
    result = lost.restore()
    assert result.returncode != 0
    assert "Keep the data" in result.stderr
    assert "down -v" not in result.stderr


def test_a_restore_refuses_a_runner_folder_with_files(production: Server) -> None:
    assert production.back_up().returncode == 0
    production.lose()
    production.runner_folder.mkdir()
    login = production.runner_folder / "login"
    login.write_text("newer")
    result = production.restore()
    assert result.returncode != 0
    assert "isn't empty" in result.stderr
    assert login.read_text() == "newer"


@pytest.mark.skipif(os.geteuid() == 0, reason="root can read every folder")
def test_a_restore_refuses_a_runner_folder_it_cannot_reach(production: Server) -> None:
    parent = production.root / "parent"
    folder = parent / "runner"
    production.env_file.write_text(
        production.env_file.read_text().replace(
            str(production.runner_folder), str(folder)
        )
    )
    parent.mkdir()
    production.runner_folder.rename(folder)
    assert production.back_up().returncode == 0
    shutil.rmtree(production.root / "docker" / "volumes")
    parent.chmod(0o600)
    try:
        result = production.restore()
    finally:
        parent.chmod(0o700)
    assert result.returncode != 0
    assert "Nothing was restored" in result.stderr


@pytest.mark.parametrize("value", ["{} # local", '"{}"', "$HOME/x", "relative", ""])
def test_only_a_plain_runner_path_is_accepted(production: Server, value: str) -> None:
    production.env_file.write_text(
        f"RUNNER_ROOT={value.format(production.runner_folder)}\n"
    )
    result = production.back_up()
    assert result.returncode != 0
    assert "plain absolute path" in result.stderr
    assert production.calls() == []


def test_an_exported_setting_does_not_replace_the_file(production: Server) -> None:
    assert production.back_up(RUNNER_ROOT="/elsewhere").returncode == 0
    production.lose()
    assert production.restore(RUNNER_ROOT="/elsewhere").returncode == 0
    composed = [call for call in production.calls() if call.startswith("compose")]
    assert composed
    assert not any("/elsewhere" in call for call in composed)


def test_an_older_backup_with_the_runner_in_the_data_restores(
    production: Server,
) -> None:
    assert production.back_up().returncode == 0
    (production.secrets / "runner.tgz").rename(production.data / "runner.tgz")
    production.lose()
    result = production.restore()
    assert result.returncode == 0, result.stderr
    assert (production.runner_folder / "agent-auth" / "file").exists()


def test_a_symlinked_private_file_is_saved_with_its_contents(server: Server) -> None:
    web = server.env_file.parent / "web.env"
    target = server.root / "web.env"
    web.rename(target)
    web.symlink_to(target)
    assert server.back_up().returncode == 0
    with tarfile.open(server.secrets / "config.tgz") as archive:
        saved = archive.extractfile(f"deploy/{server.setup}/web.env")
        assert saved is not None
        assert saved.read() == b"KEY=web\n"


@pytest.mark.parametrize("role", ["web", "gateway", "worker", "runner"])
def test_a_backup_needs_every_private_file(server: Server, role: str) -> None:
    (server.env_file.parent / f"{role}.env").unlink()
    result = server.back_up()
    assert result.returncode != 0
    assert f"{role}.env is missing" in result.stderr
    assert server.calls() == []


def test_recovery_commands_keep_the_persons_compose_file(lost: Server) -> None:
    result = lost.run(
        "restore.sh",
        "-f",
        "my file.yaml",
        str(lost.data),
        str(lost.secrets),
        FAKE_DOCKER_FAIL="--exit-on-error",
    )
    assert result.returncode != 0
    assert f"-f '{lost.root / 'my file.yaml'}' down\n" in result.stderr


@pytest.mark.parametrize("setup", SETUPS)
def test_the_scripts_match_the_compose_files(setup: str) -> None:
    common = (ROOT / "deploy" / "common.sh").read_text()
    compose = yaml.safe_load((ROOT / f"compose.{setup}.yaml").read_text())
    image = compose["services"]["postgres"]["image"]
    assert f"POSTGRES_IMAGE={image}\n" in common
    covered = {"postgres_data", "artifacts", "caddy_data", "caddy_config"}
    if setup == "hosted":
        covered.add("runner_data")
    assert set(compose["volumes"]) == covered
