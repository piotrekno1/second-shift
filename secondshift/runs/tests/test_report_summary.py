from secondshift.runs.execution.result import (
    FULL_REPORT_NOTE,
    SUMMARY_MAX_CHARS,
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
