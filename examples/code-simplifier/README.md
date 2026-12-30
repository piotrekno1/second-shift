# Code simplifier

Review the code changed in the last week for simplifications that keep
behavior the same. The skill looks for repeated lookups, loose types, dense
one-liners, and comments the code has outgrown. It reports each suggestion
with its location and reason, and can make the safest ones in a draft pull
request.

Copy this example's `.agents/skills/code-simplifier` directory into your
repository's `.agents/skills` and merge the sample `.secondshift.yaml` into
your root manifest. Commit the files, import or resync the repository in
SecondShift, and choose **Run now**. The sample runs every Friday. SecondShift
also declares this job in its own root manifest.

The job needs an agent or model connection to run. It finds the last week's
commits through the built-in GitHub connection, because a run's workspace holds
one commit without history. In **Connections**, add the **GitHub** MCP server
with capability name `github`, then approve the job's request for
`list_commits`, `get_commit` and `search_pull_requests`.

## Draft pull requests

The sample sets `open_pull_request: true`. Once an owner turns on **GitHub
writes** in the repository's settings, a run makes up to three changes, about 80
lines in total, and opens them as a draft. It changes only code whose tests it
can run, so add the [setup commands](../../docs/repository-configuration.md#setup-commands)
that install your project's dependencies. Without them it only reports. While
its last draft is open, a run only reports too. Remove `open_pull_request` to
never get drafts.

## Review something else

**Run now** always reviews the last seven days on the default branch. To review
something else, start a task with this skill, choose the revision in **Run
settings**, and name the files in its input. In a busy week the job picks
commits by their messages and names the ones it skipped.

The review method is by Sentry. This example includes an unmodified copy of
[Sentry's code simplifier skill](https://github.com/getsentry/skills/blob/e94f22214528d69899d09c627b3315ddc3544816/skills/code-simplifier/SKILL.md)
and its [Apache 2.0 license and copyright notice](.agents/skills/code-simplifier/references/LICENSE).
