# Attacker review

Read the whole codebase the way an attacker would, looking for six common
exposures: old endpoints that still answer, SQL built from strings, ways to
raise your own access or read another account's data, server-side URL
fetches, secrets saved in logs or prompts, and admin database keys used for a
user's request. The report lists at most ten findings, worst first, each with
the file and line, how it would be used, and the fix.

Before it reports something, the skill checks the project's trust model,
looks for a defense where the data enters, shows the risky input is actually
accepted, and leaves out things that are public by design. Expect a short
report. When nothing serious turns up, it says so.

The checklist comes from
[a post by GorvGoyl on X](https://x.com/GorvGoyl/status/2131991003372384578),
which suggested this prompt for reviewing a codebase as an attacker would.

It sits between the other security examples. The
[security regression review](../security-regression/README.md) looks only at
the last week's changes. The [security audit](../security-audit/README.md)
works through the codebase in depth over many runs. This one is a single
pass over the whole repository.

## Try it

1. Copy this example's `.agents/skills/attacker-review` directory into your
   repository's `.agents/skills`.
2. Merge the sample `.secondshift.yaml` into your root manifest and commit.
3. Connect a model provider or an agent subscription, and import or resync
   the repository in SecondShift.
4. Choose **Run now** and read the report. Then enable the schedule: the 8th
   of each month at 08:00 UTC.

The job needs no connections or approvals. It reads the repository and may
run small offline checks in the sandbox, such as calling one validator with
dummy data. It sets `history: 1`, so each run reads the previous report and
marks findings as new, still open or fixed.

SecondShift also declares this job in its own root manifest.
