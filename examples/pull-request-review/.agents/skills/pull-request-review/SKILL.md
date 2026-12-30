---
name: pull-request-review
description: Reviews a pull request for bugs and broken project rules.
---

Find problems the author should fix before merging.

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
5. Check each one against the code again. Drop it if you cannot say what goes
   wrong and when.
6. Weigh how likely it is against what it costs. Drop a problem that needs a
   rare coincidence, such as two events in the same moment, when the worst
   result is one failed run or a repeated message. Keep a rare one that loses
   data, exposes a secret, widens access or spends money.

For each problem, give the file and line, what has to happen for it to go
wrong, what goes wrong then, and how to fix it.
Put the worst first, at most five. Leave out style, praise, and anything lint,
types or tests already catch. If nothing is left, say so in one sentence.
