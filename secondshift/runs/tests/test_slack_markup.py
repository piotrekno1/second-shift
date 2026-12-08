import pytest

from secondshift.runs.reporting.slack_markup import slack_markup


@pytest.mark.parametrize(
    ("markdown", "slack"),
    [
        ("**Act**", "*Act*"),
        ("__Act__", "*Act*"),
        (
            "1. **Trace the timeouts** (open since Nov 4).",
            "1. *Trace the timeouts* (open since Nov 4).",
        ),
        ("## Weekly infra review", "*Weekly infra review*"),
        ("### **Act** ###", "*Act*"),
        ("~~fixed~~", "~fixed~"),
        (
            "See [the run](https://example.com/runs/2).",
            "See <https://example.com/runs/2|the run>.",
        ),
        ("- one\n  - two\n* three", "• one\n  • two\n• three"),
        # Already Slack markup: single asterisks mean bold there.
        ("*Act*", "*Act*"),
        ("p95 is 2 * 3 ms", "p95 is 2 * 3 ms"),
        ("a\n\n---\n\nb", "a\n\n\n\nb"),
    ],
)
def test_markdown_becomes_slack_markup(markdown: str, slack: str) -> None:
    assert slack_markup(markdown) == slack


def test_a_fence_drops_its_language_and_keeps_its_text() -> None:
    markdown = "Scorecard\n```text\n              This week   Prior week\n- **edge**   0   0\n```\nAfter"

    assert slack_markup(markdown) == (
        "Scorecard\n```\n              This week   Prior week\n- **edge**   0   0\n```\nAfter"
    )


def test_inline_code_keeps_its_text() -> None:
    assert (
        slack_markup("Run `**not bold**` and **bold**")
        == "Run `**not bold**` and *bold*"
    )


def test_relative_links_stay_markdown() -> None:
    assert slack_markup("[notes](docs/notes.md)") == "[notes](docs/notes.md)"
