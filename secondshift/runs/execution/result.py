"""What an agent produced, from either backend."""

import re
from typing import Any, Self

from pydantic import BaseModel, ConfigDict

from secondshift.runs.artifacts import StoredOutput, store_run_text
from secondshift.runs.line_comments import submitted_report
from secondshift.runs.models import Run, RunFailure
from secondshift.runs.reporting.failures import STAGE_FAILURES, StageFailure

# How much of a report a run keeps as its summary. Webhooks send the summary.
SUMMARY_MAX_CHARS = 4_000
FULL_REPORT_NOTE = "\n\n[The rest of the report is in the run.]"
# A summary cut earlier than this keeps the partial line instead.
SUMMARY_MIN_CUT = SUMMARY_MAX_CHARS // 2

# How open models write a tool call as text when they get its format wrong:
# DeepSeek's, whose tags hold full-width bars, and the one Qwen and Hermes use.
WRITTEN_TOOL_CALLS = re.compile(
    r"<(\uff5cDSML\uff5c(?:tool|function)_calls|tool_calls?)>.*?</\1>", re.DOTALL
)
WRITTEN_TOOL_CALLS_REASON = (
    "The model wrote its tool calls as text instead of making them, so the work "
    "stopped there. Run it again, or choose another model."
)


def only_tool_calls(report: str) -> bool:
    """Whether the report is nothing but tool calls written as text.

    A report that says anything else counts as one, even if it quotes a call.
    """
    rest, found = WRITTEN_TOOL_CALLS.subn("", report)
    return found > 0 and not rest.strip()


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
    def finished(
        cls, run: Run, report: str, details: dict[str, Any] | None = None
    ) -> Self:
        """The result of an agent that ended by itself with this last message.

        A submitted review is the run's report, not the message after it.
        """
        report = submitted_report(run) or report
        if only_tool_calls(report):
            failure = StageFailure(
                RunFailure.SKILL,
                WRITTEN_TOOL_CALLS_REASON,
                f"{STAGE_FAILURES[RunFailure.SKILL]}: {WRITTEN_TOOL_CALLS_REASON}",
            )
            return cls.stopped(run, failure, report, details)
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
