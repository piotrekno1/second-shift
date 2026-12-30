# Pull request review

Review each pull request for bugs and broken project rules. Each problem gets a
comment on the line it is about, marked **Must fix** or **Minor**, with when it
goes wrong and how to fix it. A small fix can come as a suggested change to commit
on GitHub. A summary in one comment begins by saying whether something needs fixing
before the merge, and is updated after each push. A review has at most five
problems. When it finds nothing, it says so in one sentence.

After the first review, it checks whether the problems it reported are fixed. It
adds only new ones that must be fixed before the merge.

The skill reads the changes, the code around them, and your rules for
contributors, such as `AGENTS.md`. It also points out code that is clearly more
complicated than it needs to be. It leaves out style and anything your linter or
tests already catch.

It also reads the comments on the pull request, so it doesn't repeat what others
said. If a finding is wrong or intended, say so in a comment, and the next
review is told to leave it out.

SecondShift reviews its own pull requests with this skill. Two of the points it
raised on [#726](https://github.com/piotrekno1/second-shift/pull/726), which
added a monthly spend limit:

> - `secondshift/workspaces/dao.py:42` — Pruning runs also deletes their
>   `ModelUsage` rows. With seven-day retention, a workspace that spends its
>   budget on the first can start spending again later that month.
> - `CHANGELOG.md:39` — The entry links only to issue #83. Add the PR #726 link
>   alongside it as required by `AGENTS.md`.

## Before you start

- The repository is connected to GitHub. How soon a review starts depends on the
  connection. See
  [receive pull request events](../../docs/github-app.md#receive-pull-request-events).
- To post comments, the GitHub App or token has **Pull requests: Read and
  write**. See
  [pull request comments](../../docs/github-app.md#pull-request-comments).

## Try it

1. Copy this example's `.agents/skills/pull-request-review` directory into your
   repository's `.agents/skills`.
2. Merge the sample `.secondshift.yaml` into your root manifest. If **GitHub
   writes** is already on for the repository, leave out
   `comment_on_pull_request` for now, or reviews are posted right away. Commit
   both to the branch SecondShift follows, usually `main`.
3. Connect a model provider or an agent subscription, and import or resync the
   repository in SecondShift.
4. Open the job, choose **Run now** and enter the number of an open pull
   request. Read the review before anything is posted.
5. When you like the result, an owner turns on **GitHub writes** in the
   repository's settings, or you add `comment_on_pull_request` back. From then
   on, reviews are posted as comments.

To keep every finding in the one comment instead, set `comment_on_pull_request`
to `true`. See
[comment on the changed lines](../../docs/repository-configuration.md#comment-on-the-changed-lines).

The job starts active. Once it is synced, new pull requests and pushes start a
review, also before **GitHub writes** is on. Those reviews stay in SecondShift.
Only pull requests into the branch SecondShift follows are reviewed. Drafts and
pull requests from forks are skipped.

## Fix a finding

Uncomment `fix_with: default` in the sample manifest, merge it and resync the
repository. New inline findings without a suggested change offer
**Fix with SecondShift**. You don't need a fixing skill.

An owner or admin opens the link, selects findings and confirms one run.
The task rechecks the selected problems, adds a regression test when possible and
reports the checks it ran. Changes become a draft PR against the reviewed branch.
The original threads show progress and link the draft and run. Review both before merging.

The task uses the workspace's current model and limits. It has no connected tools.
If the project's tests need installed packages, add
[setup commands](../../docs/repository-configuration.md#setup-commands) to the review
job. The fix runs them on the pull request's code first. Without them, the draft may
say the tests did not run. You can still fix a finding after a push. The fix starts from the newest commit. A push while it runs stops its draft, and you can start it again. See [request a fix from a finding](../../docs/repository-configuration.md#request-a-fix-from-a-finding).

To change how fixes are made, copy this example's
`.agents/skills/fix-review-finding` folder into your repository's `.agents/skills`
and edit it. It starts as the default instructions. Then name it in the manifest:

```yaml
      fix_with: .agents/skills/fix-review-finding/SKILL.md
```

## What it costs

Each push to an open pull request starts a review and stops the one before it.
On an API key, set a [monthly limit](../../docs/spend.md#monthly-limit). On a
subscription, set the login's
[runs per day](../../docs/agent-subscriptions.md#limits).

## Make it yours

Put rules in your `AGENTS.md`, where people and other agents see them too.
Change `SKILL.md` to look for something else, such as missing translations. The
new version applies once it is merged and synced. A pull request can't change
the skill that reviews it.

The agent reads the changes but can't run your tests against them. Keep CI for
that. See [GitHub pull request triggers](../../docs/repository-configuration.md#github-pull-request-triggers)
for what a run gets and when nothing is posted.
