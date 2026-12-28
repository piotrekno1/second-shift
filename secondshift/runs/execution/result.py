"""What an agent produced, from either backend."""

from typing import Any, Self

from pydantic import BaseModel, ConfigDict

from secondshift.runs.artifacts import StoredOutput, store_run_text
from secondshift.runs.line_comments import submitted_report
from secondshift.runs.models import Run, RunFailure
from secondshift.runs.reporting.failures import StageFailure

# How much of a report a run keeps as its summary. Webhooks send the summary.
SUMMARY_MAX_CHARS = 4_000
FULL_REPORT_NOTE = "\n\n[The rest of the report is in the run.]"
# A summary cut earlier than this keeps the partial line instead.
SUMMARY_MIN_CUT = SUMMARY_MAX_CHARS // 2


def report_summary(report: str) -> str:
    """The report, or its start up to the last line break that fits."""
    if len(report) <= SUMMARY_MAX_CHARS:
        return report
    limit = SUMMARY_MAX_CHARS - len(FULL_REPORT_NOTE)
    start = report[:limit]
    cut = start.rfind("\n")
    if cut >= SUMMARY_MIN_CUT:
        start = start[:cut]
    return start.rstrip() + FULL_REPORT_NOTE


class AgentResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    succeeded: bool
    summary: str
    output: StoredOutput | None = None
    failure: RunFailure = RunFailure.OTHER
    reason: str = ""
    details: dict[str, Any] = {}

    @property
    def exit_code(self) -> int:
        return 0 if self.succeeded else 1

    @classmethod
    def success(
        cls, run: Run, report: str, details: dict[str, Any] | None = None
    ) -> Self:
        """A submitted review is the run's report, not the message after it."""
        report = submitted_report(run) or report
        return cls(
            succeeded=True,
            summary=report_summary(report),
            output=store_run_text(run, report),
            details=details or {},
        )

    @classmethod
    def stopped(
        cls,
        run: Run,
        failure: StageFailure,
        report: str = "",
        details: dict[str, Any] | None = None,
    ) -> Self:
        """A failed result that keeps whatever the agent wrote before it stopped."""
        return cls(
            succeeded=False,
            summary=failure.summary,
            output=store_run_text(run, report) if report else None,
            failure=failure.kind,
            reason=failure.reason,
            details={**(details or {}), "partial_report": bool(report)},
        )
