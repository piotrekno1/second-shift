# Code simplifier

Review the code changed in the last week for simplifications that keep
behavior the same. The skill looks for repeated lookups, loose types, dense
one-liners, and comments the code has outgrown. It reports each suggestion
with its location and reason, and does not change files.

Copy this example's `.agents/skills/code-simplifier` directory into your
repository's `.agents/skills` and merge the sample `.secondshift.yaml` into
your root manifest. Commit the files, import or resync the repository in
SecondShift, and choose **Run now**. The sample runs every Friday. SecondShift
also declares this job in its own root manifest.

The job needs an agent or model connection to run. It finds the last week's
commits through the built-in GitHub connection, because a run's workspace holds
one commit without history. In **Connections**, add the **GitHub** MCP server
with capability name `github`, then approve the job's request for `list_commits`
and `get_commit`.

**Run now** always reviews the last seven days. To review a different range,
start a task with this skill and name the commits or files in its input. Do the
same for another branch, because the job finds commits only on the default
branch. In a busy week the job reads the largest changes and names the commits
it skipped.

The review method is by Sentry. This example includes an unmodified copy of
[Sentry's code simplifier skill](https://github.com/getsentry/skills/blob/e94f22214528d69899d09c627b3315ddc3544816/skills/code-simplifier/SKILL.md)
and its [Apache 2.0 license and copyright notice](.agents/skills/code-simplifier/references/LICENSE).
