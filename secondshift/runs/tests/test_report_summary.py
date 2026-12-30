import pytest

from secondshift.runs.execution.result import (
    FULL_REPORT_NOTE,
    SUMMARY_MAX_CHARS,
    only_tool_calls,
    report_summary,
)


def test_short_report_is_kept_whole() -> None:
    report = "*Verdict:* nothing needs action.\n\n- All checks passed."

    assert report_summary(report) == report


def test_long_report_ends_at_a_line_break() -> None:
    line = "- " + "x" * 98
    report = "\n".join([line] * 60)

    summary = report_summary(report)

    assert len(summary) <= SUMMARY_MAX_CHARS
    assert summary.endswith(line + FULL_REPORT_NOTE)
    body = summary.removesuffix(FULL_REPORT_NOTE)
    assert all(part == line for part in body.split("\n"))


def test_report_without_late_line_breaks_is_cut_at_the_limit() -> None:
    report = "Intro\n" + "y" * (SUMMARY_MAX_CHARS * 2)

    summary = report_summary(report)

    assert len(summary) == SUMMARY_MAX_CHARS
    assert summary.startswith("Intro\nyyy")
    assert summary.endswith(FULL_REPORT_NOTE)


DEEPSEEK_CALL = (
    "<|DSML|tool_calls>\n"
    '<|DSML|invoke name="mcp_query_loki_logs">\n'
    '<|DSML|parameter name="queryType" string="true">instant</|DSML|parameter>\n'
    "</|DSML|invoke>\n"
    "</|DSML|tool_calls>"
    # DeepSeek's bars are full width.
).replace("|", "\uff5c")
QWEN_CALL = '<tool_call>\n{"name": "search", "arguments": {}}\n</tool_call>'


@pytest.mark.parametrize(
    "report", [DEEPSEEK_CALL, QWEN_CALL, f"\n{QWEN_CALL}\n{QWEN_CALL}\n"]
)
def test_tool_calls_written_as_text_are_no_report(report: str) -> None:
    assert only_tool_calls(report)


@pytest.mark.parametrize(
    "report",
    [
        "",
        "All checks passed.",
        f"The model printed this instead of calling the tool:\n\n{QWEN_CALL}",
        f"{QWEN_CALL}\n\nNo errors this week.",
        f"{QWEN_CALL} and then {QWEN_CALL}",
        f"```\n{DEEPSEEK_CALL}\n```",
    ],
)
def test_a_report_that_says_anything_else_is_kept(report: str) -> None:
    assert not only_tool_calls(report)
