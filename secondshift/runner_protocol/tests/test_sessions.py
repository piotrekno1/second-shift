import pytest

from secondshift.runner_protocol.sessions import (
    CommandRequest,
    RunnerSessionSpec,
)


def spec() -> RunnerSessionSpec:
    return RunnerSessionSpec(
        run_id=42,
        session_key="0123456789abcdef0123456789abcdef",
        repository="example/project",
        commit_sha="a" * 40,
        environment="default",
        source_sha256="d" * 64,
    )


@pytest.mark.parametrize(
    "cwd",
    [
        "/workspace",
        "/",
        "/etc",
        "/auth",
        "/skillset",
        "/skill/../etc",
        "../other",
        "src/../../other",
    ],
)
def test_command_working_directory_cannot_escape_workspace(cwd: str) -> None:
    with pytest.raises(ValueError, match="inside the workspace"):
        CommandRequest("call-1", ("pwd",), cwd=cwd)


@pytest.mark.parametrize("repository", ["project", "owner/..", "owner/./project"])
def test_repository_name_must_be_a_normalized_relative_path(repository: str) -> None:
    with pytest.raises(ValueError, match="normalized owner/name"):
        RunnerSessionSpec(
            run_id=42,
            session_key="0123456789abcdef0123456789abcdef",
            repository=repository,
            commit_sha="a" * 40,
            environment="default",
            source_sha256="d" * 64,
        )


@pytest.mark.parametrize("session_key", ["", "A" * 32, "0" * 31, "g" * 32])
def test_session_key_must_be_lowercase_hex(session_key: str) -> None:
    with pytest.raises(ValueError, match="session_key"):
        RunnerSessionSpec(
            run_id=42,
            session_key=session_key,
            repository="example/project",
            commit_sha="a" * 40,
            environment="default",
            source_sha256="d" * 64,
        )


@pytest.mark.parametrize("commit_sha", ["a" * 39, "a" * 41, "a" * 63, "A" * 40])
def test_commit_sha_must_be_a_full_sha1_or_sha256(commit_sha: str) -> None:
    with pytest.raises(ValueError, match="commit_sha"):
        RunnerSessionSpec(**{**spec().__dict__, "commit_sha": commit_sha})


def test_a_sha256_commit_is_accepted() -> None:
    assert RunnerSessionSpec(**{**spec().__dict__, "commit_sha": "a" * 64})


@pytest.mark.parametrize("skill_sha256", ["../x", "E" * 64, "e" * 63, "/etc"])
def test_a_skill_archive_must_be_named_by_its_sha256(skill_sha256: str) -> None:
    with pytest.raises(ValueError, match="skill_sha256"):
        RunnerSessionSpec(**{**spec().__dict__, "skill_sha256": skill_sha256})


@pytest.mark.parametrize("seconds", [0, -1, 86401])
def test_a_session_needs_a_sensible_time_limit(seconds: int) -> None:
    with pytest.raises(ValueError, match="time_limit_seconds"):
        RunnerSessionSpec(**{**spec().__dict__, "time_limit_seconds": seconds})


@pytest.mark.parametrize(
    "field", ["history_sha256", "skill_sha256", "pull_request_sha256"]
)
@pytest.mark.parametrize("sha256", ["../x", "E" * 64, "e" * 63])
def test_an_archive_must_be_named_by_its_sha256(field: str, sha256: str) -> None:
    with pytest.raises(ValueError, match=field):
        RunnerSessionSpec(**{**spec().__dict__, field: sha256})


@pytest.mark.parametrize(
    ("cwd", "workdir"),
    [
        (".", "/workspace"),
        ("src/app", "/workspace/src/app"),
        ("/skill", "/skill"),
        ("/skill/scripts", "/skill/scripts"),
        ("/history", "/history"),
        ("/outputs/charts", "/outputs/charts"),
    ],
)
def test_commands_start_in_the_workspace_or_a_sandbox_folder(
    cwd: str, workdir: str
) -> None:
    assert CommandRequest("call-1", ("pwd",), cwd=cwd).workdir == workdir
