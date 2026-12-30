---
name: code-simplifier
description: Review recently changed code for simplifications that keep behavior the same, such as duplicate lookups, loose types, dense one-liners, and stale comments. Makes the safest ones when the run opens a draft pull request.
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
documentation-only changes, generated files, and lockfiles. Change files only
as described under [Make the safest ones](#make-the-safest-ones), and never
change service state.

Find those commits with `list_commits`, using `since` and `until`, and read
every page. Judge from the messages which ones changed code, and fetch those
with `get_commit`. Keep at least half of the run's tool calls for reading the
workspace, and name the commits you skipped. In a checkout with full history,
use `git log` and `git show` instead, on any branch. A SecondShift workspace
holds the files as one new commit, so `git log` there says nothing about recent
work.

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

## Make the safest ones

Do this only when the prompt says that SecondShift opens a draft pull request
with your changes. Otherwise change no files and go to the report.

First look for an earlier draft with `search_pull_requests`, using
`is:pr is:open in:body "This draft comes from the code simplifier."`. Count only
one that has this sentence on a line of its own, and ignore one from a fork. If
one is open, or you can't search, change nothing. Report as usual and link the
open draft.

Make at most three of your suggestions, about 80 changed lines in total. Pick
those that help most and that existing tests cover.

- Fewer lines are not the goal. Leave out a change that swaps plain branches for
  conditional expressions, or that makes the reader work out which case applies.
- Leave out a change to a public API, a database model or migration, a setting,
  a stored or logged value, or anything about concurrency.
- Leave out code that enforces access, spending limits or the handling of
  secrets. A person should start those changes.
- Don't change a test to make it pass.
- Run the tests for the code before you change it and again after. If they fail
  after, undo that change. If they can't run, make no changes and say why.
- Then run the project's linter and type checks once, when they are installed.

Tests and tools can add, change or delete files, and all of that ends up in the
draft. Before your first test, run this from the repository root:

```sh
find . -type f -not -path './.git/*' | sort > /tmp/files-before
touch /tmp/started
```

Copy each file to a folder under `/tmp` before you first edit it. Before you
finish, check three things:

- Run the same `find` into `/tmp/files-after` and compare the lists with `diff`.
  Remove files the run left behind, except ones `.gitignore` covers.
- List changed files with
  `find . -type f -newer /tmp/started -not -path './.git/*'`, and compare each
  one you edited with its copy using `diff -u`. Undo any edit that isn't part of
  a suggestion you picked.
- If a check deleted a file, or changed one you have no copy of, you can't
  restore it. Name the file and the check right below the report's heading, so
  the reviewer can leave that change out.

## Report

When you changed files, the report becomes the pull request description. Start
it with a `# ` heading, which becomes the title. Say what you changed in a short,
plain sentence, such as `# Remove a repeated lookup when a run starts`. Don't
name this skill or count the changes. For each change, give the file and line, why it reads better, and why behavior stays
the same. Then give the tests you ran with their results, and list the
suggestions you left out in one line each. End with this line, unchanged, because
later runs search for it:

```text
This draft comes from the code simplifier.
```

Otherwise, for each suggestion, give the location, what to change, and why it
reads better. Group them by how much they help, and name any you checked and
rejected because they would change behavior.

Either way, state the window and the commits you covered. Return the review as
your final report.
