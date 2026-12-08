"""Turn the Markdown an agent writes into Slack's message markup.

The run page renders a report as Markdown. Slack, and the Mattermost and
Discord /slack URLs, read their own markup instead, where `**bold**` shows its
asterisks and a fence's language name shows as the first line of the block.
"""

import re

# A fenced block, with the language name after the opening fence if any.
FENCE = re.compile(r"^```[^\n`]*\n(.*?)^```[ \t]*$", re.DOTALL | re.MULTILINE)
INLINE_CODE = re.compile(r"`[^`\n]+`")
HEADING = re.compile(r"^[ \t]{0,3}#{1,6}[ \t]+(.+?)[ \t]*#*[ \t]*$", re.MULTILINE)
BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*|__(?=\S)(.+?)(?<=\S)__")
STRIKE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")
LINK = re.compile(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)")
BULLET = re.compile(r"^([ \t]*)[-*+][ \t]+", re.MULTILINE)
RULE = re.compile(r"^[ \t]*([-*_])([ \t]*\1){2,}[ \t]*$", re.MULTILINE)
# Placeholders for code, which keeps its text as written.
HOLD = "\x00{}\x00"
HELD = re.compile("\x00(\\d+)\x00")


def slack_markup(text: str) -> str:
    """Bold, headings, links, bullets and fences as Slack shows them.

    Code, fenced or inline, is left as written. Single asterisks stay, since
    Slack reads them as bold, which is what a report written for Slack means.
    """
    held: list[str] = []

    def hold(value: str) -> str:
        held.append(value)
        return HOLD.format(len(held) - 1)

    # Slack shows a fence's language name as text, so the fence drops it.
    text = FENCE.sub(lambda match: hold(f"```\n{match.group(1)}```"), text)
    text = INLINE_CODE.sub(lambda match: hold(match.group(0)), text)
    text = RULE.sub("", text)
    text = HEADING.sub(lambda match: f"*{plain_bold(match.group(1))}*", text)
    text = BOLD.sub(lambda match: f"*{match.group(1) or match.group(2)}*", text)
    text = STRIKE.sub(r"~\1~", text)
    text = LINK.sub(lambda match: f"<{match.group(2)}|{link_label(match)}>", text)
    text = BULLET.sub(r"\1• ", text)
    return HELD.sub(lambda match: held[int(match.group(1))], text)


def plain_bold(heading: str) -> str:
    """A heading's text without its own bold, which the heading already is."""
    return heading.replace("**", "").replace("__", "")


def link_label(match: re.Match[str]) -> str:
    # | and > would end Slack's link syntax early.
    return re.sub(r"[|<>]", "", match.group(1)).strip() or match.group(2)
