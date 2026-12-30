---
name: code-simplifier
description: Review recently changed code for simplifications that keep behavior the same, such as duplicate lookups, loose types, dense one-liners, and stale comments.
---

# Code simplifier

Read [Sentry's Code Simplifier](references/sentry-code-simplifier.md) next to
this skill and use it as the review method. The bundled reference comes from
[Sentry's upstream skill at a pinned revision](https://github.com/getsentry/skills/blob/e94f22214528d69899d09c627b3315ddc3544816/skills/code-simplifier/SKILL.md)
and is licensed under [Apache 2.0](references/LICENSE).

The reference lists TypeScript and React standards as an example. Use the
repository's own contributor guidance, such as `AGENTS.md` or `CLAUDE.md`,
in their place.

Review the code changed by recent commits. Use the scope in the request when
it gives one. Otherwise use the commits from the seven days before the
reporting time, or before now if there is none. Skip release commits,
documentation-only changes, generated files, and lockfiles. Review the
repository without changing source files or service state.

Find those commits with `list_commits`, using `since` and `until`, and read
every page. Judge from the messages which ones changed code, and fetch those
with `get_commit`. Keep at least half of the run's tool calls for reading the
workspace, and name the commits you skipped. In a checkout with full history,
use `git log` and `git show` instead, on any branch. A SecondShift workspace holds the files as
one new commit, so `git log` there says nothing about recent work.

`list_commits` covers only the default branch, which can be ahead of the
workspace. Suggest a change only for code you can read in the workspace. When
the request is about another branch and the checkout has no history, review the
files it names. If it names none, say in the report that it needs file paths,
and stop.

If you have neither, and the request names no files, say that you could not
find the recent changes, ask for file paths, and stop. Do not guess which code
is new.

Keep only suggestions that leave behavior unchanged and make the code easier
to read. Leave out style preferences the project's formatter or guidance
already settles. When a suggestion depends on a type, a caller, or a test,
check it in the code before you report it.

For each suggestion, give the location, what to change, and why it reads
better. Group them by how much they help, and name any you checked and
rejected because they would change behavior. State the window and the commits
you covered. Return the review as your final report.
