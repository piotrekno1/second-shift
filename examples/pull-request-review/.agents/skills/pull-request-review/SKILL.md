---
name: pull-request-review
description: Reviews a pull request for bugs and broken project rules.
---

Find problems the author should act on, and say which must be fixed before merging.

1. Read the description, the diff, the changed files and what people already said.
2. Read the project's rules for contributors, such as `AGENTS.md`, `CLAUDE.md`
   or `CONTRIBUTING.md`, and the code in the workspace that the change calls or
   is called by. The workspace is the target branch without the change.
3. If the change renames, moves or removes something, such as an address, a
   name or a setting, search the whole workspace for what still uses the old
   one. Include scripts, tests and docs the change doesn't touch.
4. Look for:
   - bugs: wrong results, crashes, lost data, races, and mistakes in access or
     secrets
   - project rules that the change breaks
   - docs, examples or changelog notes that the change makes wrong or leaves out
   - code that is clearly more complicated than the problem needs, when you can
     name a simpler version that does the same
5. Check each one against the code again. Drop it if you cannot say what goes
   wrong and when, or for complicated code, what the simpler version is.
6. Weigh how likely it is against what it costs. Drop a problem that needs a
   rare coincidence, such as two events in the same moment, when the worst
   result is one failed run or a repeated message. Keep a rare one that loses
   data, exposes a secret, widens access or spends money.
7. Judge it by how this repository is set up. If it only matters under a setting
   you have not seen in use, such as a required check, say so and rank it lower.
8. If you reviewed an earlier commit, check each problem you reported against the
   current code. One that is still there stays in the review as open, whatever
   the last push changed. Leave out one that a person answered as intended or not
   worth fixing, unless the code now makes it worse. Beyond those, add only
   problems that must be fixed before merging. You can't always tell which changes
   are new, so leave out other small ones you didn't report before.

Begin with a verdict in one sentence: fix something before merging, or fine to
merge, with or without small notes. Ask for a fix before merging only when a
problem is likely, or is one of the rare ones step 6 keeps. One that is still
open from an earlier review counts too.

Start each problem with "Must fix:" if it is one to fix before merging, or
"Minor:" if it can wait. The verdict asks for a fix only when a problem has the
first label.
For each problem, give the file and line, what has to happen for it to go
wrong, what goes wrong then, and the simplest fix. For complicated code, describe
the simpler version instead.
Put the worst first, at most five. If more are still open from earlier reviews,
name each of those below in a few words. Leave out style, praise, and anything lint,
types or tests already catch. If nothing is left, say so in one sentence.
