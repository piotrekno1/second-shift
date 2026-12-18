from pathlib import Path
from typing import Any

from secondshift.runner.models import RunnerSession
from secondshift.runner_protocol.sessions import RunnerSessionSpec

SPEC = RunnerSessionSpec(
    run_id=7,
    session_key="7" * 32,
    repository="example/project",
    commit_sha="a" * 40,
    environment="python",
    source_sha256="d" * 64,
    time_limit_seconds=1800,
)
SESSION_ID = SPEC.session_id


def make_session(root: Path, **fields: Any) -> RunnerSession:
    """The active session SPEC started, with its workspace under root."""
    values: dict[str, Any] = {
        "session_id": SESSION_ID,
        "run_id": SPEC.run_id,
        "repository": SPEC.repository,
        "commit_sha": SPEC.commit_sha,
        "image": SPEC.environment,
        "source_sha256": SPEC.source_sha256,
        "container_name": f"secondshift-run-{SPEC.run_id}",
        "workspace_path": str(root / "sessions" / SESSION_ID / "workspace"),
        "status": RunnerSession.Status.ACTIVE,
    }
    return RunnerSession.objects.create(**(values | fields))
