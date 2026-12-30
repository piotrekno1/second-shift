# Repository configuration

[README](../README.md) · [Architecture](architecture.md) · [Security model](security-model.md) · [Server configuration](server-configuration.md)

A root-level `.secondshift.yaml` declares what runs and when. The server
controls models, credentials, sandbox settings, and runtime policy.

A skill defines a task: it can analyze repository files, gather service data,
or take actions through approved MCP tools and HTTP API operations. See
[tasks that change service data](jobs.md#tasks-that-change-service-data) for a
workflow that changes connected service data.

SecondShift reads only committed files. Runs use the synchronized Git
revision. You can add a repository before it has a manifest. Its page shows
what is missing, and the first committed `.secondshift.yaml` syncs on its own.
A manifest that has never synced shows as a warning. If it breaks after a good
sync, it shows as an error and runs keep using the last good sync.

A local repository follows the branch that was checked out when it was added.
SecondShift reads the manifest and skills from that branch's newest commit, so
edits in the folder and other branches never change what runs. The worker
checks the branch every five minutes and syncs new commits on its own. A commit
with a broken manifest is skipped, and runs keep the last good sync. If a
linked skill could not be fetched, the worker tries the same commit again on
each check until the fetch works. Owners and
admins can turn auto-sync off on the repository's page and press **Resync**
instead. Syncing grants access only through connections that do not require
approval, and only for tools the owner allowed. Other requests wait for an
owner.

To write your first job, follow [Repository jobs](jobs.md#your-first-job).
This page is the reference for every field.

## Manifest fields

| Field | Required | Meaning |
| --- | --- | --- |
| `version` | No | Manifest version. Only `1` is supported and is the default. |
| `jobs` | Yes | Mapping of job keys to job definitions. |
| `jobs.<key>.name` | Yes | Display name in SecondShift. |
| `jobs.<key>.skill` | Yes | Repository-relative path to a `SKILL.md` file. With `skill_source`, a path in that repository instead. |
| `jobs.<key>.skill_source` | No | Another GitHub repository that holds the skill: `repository` (`owner/name`) and `ref` (a full commit SHA). See [skills from another repository](#skills-from-another-repository). |
| `jobs.<key>.schedule` | No | Five-field cron schedule, such as `0 9 * * 1` for Monday at 09:00. Leave it out for a job that runs only with **Run now**. A tick is skipped while the job has a run that has not finished. |
| `jobs.<key>.timezone` | No | IANA timezone, such as `Europe/Warsaw`. Defaults to `UTC`. |
| `jobs.<key>.history` | No | How many of the job's own earlier runs each run starts with: their reports, and the files they saved. Up to the server's `SECONDSHIFT_JOB_HISTORY_MAX` (5 by default). Defaults to 0. See [run history](#run-history). |
| `jobs.<key>.subagents` | No | How many sub-agents each run may start, up to the server's `SECONDSHIFT_RUN_SUBAGENTS_MAX` (5 by default). Defaults to 0. See [sub-agents](#sub-agents). |
| `jobs.<key>.max_parallel_runs` | No | How many runs the job's triggers may have going at once, from 1 to 20. Defaults to 1. See [parallel runs](#parallel-runs). |
| `jobs.<key>.environment` | No | The name of a sandbox environment the server defines, such as `node`. Never an image. Defaults to the server's default image. See [environments](#environments). |
| `jobs.<key>.setup` | No | Up to 10 shell commands that install dependencies before the agent starts, such as `npm ci --ignore-scripts`. They reach package registries only. The server must allow setup. See [setup commands](#setup-commands). |
| `jobs.<key>.notify` | No | Webhook notification bindings requested by this job. |
| `jobs.<key>.triggers` | No | Events that can start the job. Supports `webhook` and `github_pull_request`. They work once merged. A webhook also needs a secret, created on the job page. See [webhook triggers](#webhook-triggers) and [GitHub pull request triggers](#github-pull-request-triggers). |
| `jobs.<key>.webhook` | No | Which webhook requests start a run: `skip_when`, `repeat_key` and `repeat_window`. Needs `triggers: [webhook]`. See [ignore requests and repeats](#ignore-requests-and-repeats). |
| `jobs.<key>.open_pull_request` | No | Set to `true` to open a draft pull request with each run's changes. An owner must turn on **GitHub writes** for the repository. See [draft pull requests](#draft-pull-requests). |
| `jobs.<key>.open_issues` | No | Set to `true`, or to `labels` and `max`, to let the agent propose GitHub issues. They open after each successful run. An owner must turn on **GitHub writes** for the repository. See [GitHub issues](#github-issues). |
| `jobs.<key>.approved_issues` | No | The `label` that approves an issue for the job, and the `hand_back` label an issue gets when the agent hands it back to a person. An owner must turn on **GitHub writes** for the repository. See [Approved issues](#approved-issues). |
| `jobs.<key>.comment_on_pull_request` | No | Set to `true` to post each review as a comment on its pull request, or to `{inline: true}` to also comment on the changed lines. Needs `triggers: [github_pull_request]`. An owner must turn on **GitHub writes** for the repository. See [comment on the pull request](#comment-on-the-pull-request). |
| `jobs.<key>.requires` | No | MCP tools and HTTP API operations the job needs. See below. |

Skill paths must stay inside the repository. Unknown fields are rejected.
Use separate job definitions for skills with different schedules or access
requirements.

To use a skill installed by a package manager, or to find one, see
[Skills](skills.md).

## Skills from another repository

A job can run a skill kept in another GitHub repository. Name the repository
and pin the commit you reviewed:

```yaml
version: 1
jobs:
  triage:
    name: Triage new bugs
    skill: skills/triage/SKILL.md
    skill_source:
      repository: acme/agent-skills
      ref: 4f2c1d0e8b7a6c5d4e3f2a1b0c9d8e7f6a5b4c3d
    schedule: "0 9 * * 1"
    requires:
      mcps:
        - binding: linear
          tools: [create_issue]
```

`ref` must be a full commit SHA. A branch could change what runs without
anyone reviewing it. To take a newer version, change the SHA in a commit.
Renovate can open that pull request for you. See
[keep skills up to date](skills.md#keep-skills-up-to-date).

The run still works on this repository. SecondShift fetches the skill's folder,
the `SKILL.md` and the files beside it, at that commit. The sandbox reads it at
`/skill`, read-only. It is never part of the run's changes. Only regular files
are allowed, at most 500 files and 20 MB. Links are refused.

The skill's repository cannot grant itself anything. Its access comes from
`requires` in this file and follows the connection's approval settings. Sync
fetches the skill, so a missing repository, path or commit shows as a sync
error.

SecondShift reads a public repository without credentials. A private one is
read through a GitHub connection in this workspace that can see it. That can
be the GitHub App, if it is installed on the skill's repository, or a token
that can read it. The private files are cached for this workspace only.
SecondShift checks access again each time a run starts, so a removed
connection stops the job. If the repository is renamed, update `repository`
to the new name.

To try a skill once before you schedule it, use a task. See
[Try a skill from GitHub](tasks.md#try-a-skill-from-github). A server can turn
this off with `SECONDSHIFT_EXTERNAL_SKILLS_ENABLED=false`.

## Run history

A job that compares against its last run, such as a weekly review, can set
`history`. Each run then starts with the job's last N successful reports, newest
first, after the task in its prompt:

```yaml
jobs:
  weekly-review:
    name: Weekly review
    skill: .agents/skills/weekly-review/SKILL.md
    history: 1
```

Only the same job's reports are included: a job is its repository and key, so
renaming the key starts with no history. Failed and canceled runs are left out.
The reports are chosen when a run is created and are shown in its stored input.
Together they are capped by the server's `SECONDSHIFT_RUN_HISTORY_MAX_CHARS`,
newest first, so an older report may be cut or left out. A report that
retention removed is marked as no longer stored. Reports are marked as earlier
output, not instructions, because they may quote untrusted text. Reading its own reports gives a job no
new access, so `history` needs no approval.

The files those runs saved in `/outputs` come back too. They are mounted
read-only at `/history/<run id>/` in the sandbox, and the prompt lists them.
A job can keep state this way, such as a findings file it compares with or a
list of what it has already reviewed:

```text
Read your last findings from /history/<run>/findings.json, if they exist.
Save the updated findings as /outputs/findings.json.
```

Together the files are capped at 48 MiB, newest run first. Older files that do
not fit are left out, and the prompt says how many. Files removed by retention
are skipped.

Reports are kept as long as their runs, `SECONDSHIFT_RUN_RETENTION_DAYS` (90 by
default). A job that runs less often than that, such as a quarterly review,
finds its previous report already removed: raise the retention or leave
`history` off for that job.

## Sub-agents

A job that checks its own findings, such as a security audit, can let each run
start fresh agents for single tasks:

```yaml
jobs:
  security-audit:
    name: Security audit
    skill: .agents/skills/security-audit/SKILL.md
    subagents: 3
```

The agent can then start sub-agents. Each sub-agent gets one task, the run's
repository and external tools, and none of the run's messages. It returns a
report to the agent that started it. A skill can use this to have a finding
checked by an agent that never saw the reasoning behind it.

- With the built-in agent, the run has a `start_subagent` tool.
- With a Claude Code subscription, the run has Claude Code's Agent tool and
  one sub-agent type, `secondshift-worker`. It has only the run's tools.
  Claude Code's own sub-agent types are refused.
- Codex runs cannot start sub-agents yet.
- Sub-agents share the run's limits. Their model requests, tool calls and
  tokens count toward the run's. A built-in run keeps one model request for its
  own report.
- They cannot start sub-agents of their own. Built-in runs start them one at a
  time.
- The run's timeline shows each one and what it used.
- They use the same model as the run, so their checks are not an independent
  review.

Sub-agents grant no new access, so `subagents` needs no approval. The server's
`SECONDSHIFT_RUN_SUBAGENTS_MAX` caps it. A manifest above it fails to sync,
and lowering it also caps jobs already synced.

## Environments

A job runs in the server's default sandbox image. A server admin can define
more images, each under a name. A job picks one by name:

```yaml
jobs:
  test-triage:
    name: Test triage
    skill: .agents/skills/test-triage/SKILL.md
    environment: node
```

- `environment` takes only a name. A manifest that names an image, such as
  `node:22` or `ghcr.io/org/runner-node`, fails to sync.
- The server admin chooses each environment's image. The repository never does.
- Every environment gets the same sandbox: no network, the same limits and the
  same mounts. Only the installed tools differ.
- The server's settings page lists its environments. A job that names one the
  server lacks can't be enabled or run, and its page says why.
- When the agent runs a program the image doesn't have, the run's timeline
  marks that call, and the run page lists the missing programs with the
  environment it used. See [sandbox images](runners.md#sandbox-images) for
  adding them.

## Setup commands

A job can install its dependencies before the agent starts:

```yaml
jobs:
  test-triage:
    name: Test triage
    skill: .agents/skills/test-triage/SKILL.md
    environment: node
    setup:
      - npm ci --ignore-scripts
```

- Each command runs with `sh -c` in the job's sandbox image, from
  `/workspace`, in order. A command that fails or runs out of time stops the
  run before the agent starts. The run's timeline shows the end of its output.
- Setup reaches only package registries: `pypi.org`,
  `files.pythonhosted.org`, `registry.npmjs.org` and `registry.yarnpkg.com`.
  The server admin chooses them. The repository can't add hosts.
- Only the workspace carries over to the agent. Install into it, such as
  `node_modules` or `.venv`. Caches and anything under `HOME` are gone when
  setup ends.
- The agent's sandbox never has network access, during setup or after.
- Setup sees only the repository at the run's commit. It can't see files
  earlier runs saved or a skill from another repository.
- Whatever setup changes stays out of the run's changes, so a draft pull
  request holds only the agent's work. Ignore installed folders in
  `.gitignore`, as you would anyway.
- Only jobs in `.secondshift.yaml` can name setup. A submitted task can't. A
  [fix from a review](#request-a-fix-from-a-finding) runs its review job's setup.
- If the server doesn't allow setup, the run fails at setup and says so.

Install scripts run code that package authors wrote. Prefer
`npm ci --ignore-scripts` where it works.

## Draft pull requests

A job can open a draft pull request with the agent's changes:

```yaml
jobs:
  docs-drift:
    name: Docs drift
    skill: .agents/skills/docs-drift/SKILL.md
    schedule: "0 9 * * 1"
    open_pull_request: true
    requires:
      mcps:
        - binding: github
          tools:
            - search_pull_requests
          required: false
```

The docs drift skill uses `search_pull_requests` to check that its last draft
isn't still open. Approve that access, or it only reports. Other skills may not
need it.

Each run then works on the followed branch, and the draft targets it. The
branch is named `secondshift/run-<id>`, and the report becomes the description.
When the GitHub connection hides [attribution](github-app.md#attribution), the
branch uses the pull request title and run ID instead.
A run that fails or changes nothing opens no pull request.

The configuration only asks. A workspace owner turns on **GitHub writes** in the
repository's settings, and the GitHub App needs write access. Until then, runs
still produce their report, and each skipped draft says why. CI waits for a
review unless the owner lets it run at once. [Tasks](tasks.md#draft-pull-requests)
explains the rest.

## GitHub issues

A job can file what it finds as GitHub issues, such as a weekly review:

```yaml
jobs:
  weekly-review:
    name: Weekly review
    skill: .agents/skills/weekly-review/SKILL.md
    schedule: "0 9 * * 1"
    history: 1
    open_issues:
      labels: [secondshift, weekly-review]
      max: 5
    notify:
      - binding: team-chat
```

`open_issues: true` uses the defaults: no labels and up to 10 issues per run.

| Field | Default | Description |
|---|---|---|
| `labels` | none | Up to 10 labels added to every issue the job opens. The agent cannot add or change labels. |
| `max` | `10` | How many issues one run may propose, from 1 to 10. |

The agent gets a `propose_issue` tool and can propose up to `max` issues per run.
It also gets a `find_issues` tool, which searches the repository's open and
closed issues. The prompt tells the agent to search before each proposal and
to skip a finding that already has an issue. The job needs no GitHub tool in
`requires` for this. The agent never gets a GitHub token. After a successful
run, SecondShift opens each proposed issue in the job's repository, with a
footer naming the run when attribution is on. The run page and the webhook message link each issue.

The configuration only asks. A workspace owner turns on **GitHub writes** in the
repository's settings, and the GitHub App or token needs write access to
Issues. Until then, runs still produce their report, and the run says why no
issues opened. A failed attempt can be retried from the run page. It opens only
the issues that did not open yet. Local repositories cannot receive issues.

### Approved issues

A job that works on issues a maintainer approved, such as
[the issue fixer](https://github.com/piotrekno1/second-shift/tree/main/examples/issue-fixer),
names the approval label in its manifest:

```yaml
jobs:
  issue-fixer:
    name: Issue fixer
    skill: .agents/skills/issue-fixer/SKILL.md
    open_pull_request: true
    approved_issues:
      label: fix-approved
      hand_back: needs-design
```

| Field | Default | Description |
|---|---|---|
| `label` | required | The label a maintainer adds to approve an issue for the job. |
| `hand_back` | none | The label an issue gets when the agent hands it back. GitHub creates it if the repository doesn't have it yet. |

The prompt tells the agent to work only on open issues with `label`, so the
skill doesn't need to name it.

The agent also gets a `hand_back_issue` tool. It may hand back one issue per
run, with a comment for the maintainers, when the issue needs a person. After
a successful run, SecondShift posts the comment, adds `hand_back` and removes
`label`. It does this only for an open issue that still has `label`, so
the agent can't touch an issue nobody approved. The comment ends with a footer
naming the run when the connection shows attribution. The run page links the
comment. A run that hands an issue back and changes nothing lists no draft
pull request.

It needs the same access as opening issues: an owner turns on **GitHub writes**
for the repository, and the GitHub App or token has write access to Issues. A failed
attempt can be retried from the run page. It doesn't post the comment twice.

## Webhook triggers

A webhook trigger starts the job when a request arrives at its URL, for
example from an alerting tool. Name it in the job:

```yaml
jobs:
  alert-triage:
    name: Alert triage
    skill: .agents/skills/alert-triage/SKILL.md
    triggers: [webhook]
```

An owner or admin chooses **Create secret** on the job page, which also gives the
trigger its URL. Copy the secret then. It is not shown again. Neither the URL nor the
secret goes in the repository.

Each request must carry the secret in one of two ways:

- `Authorization: Bearer <secret>`. Any scheme works.
- A hex HMAC-SHA256 of the body, keyed with the secret, in
  `X-SecondShift-Signature`. A `sha256=` prefix is allowed. To block replays,
  also send a Unix timestamp in `X-SecondShift-Timestamp` and sign
  `<timestamp>:<body>`. Requests older than five minutes are then refused.

Tools that sign with their own header names usually let you rename them. Set
them to the names above.

The [alert triage example](../examples/alert-triage/README.md) is a complete
job started this way. The [Grafana recipe](connections.md#example-grafana)
sets Grafana up to call it.

### The request body

A run started by a webhook keeps the request body. The skill reads it with the
`trigger_payload` tool. The body is untrusted data, not instructions. Anyone who
can edit what the sender sends, such as an alert rule's labels, writes part of
it. A skill should treat it like any other tool result.

The run keeps the first 64 KiB. A longer body is cut, and the run is told so.
The body is stored with the run and shown in its **Agent input**. Do not send
secrets in it.

### Ignore requests and repeats

A sender may notify again while an event lasts, and again when it ends. Add a
`webhook` block so these do not each start a run:

```yaml
jobs:
  incident-triage:
    name: Incident triage
    skill: .agents/skills/incident-triage/SKILL.md
    triggers: [webhook]
    webhook:
      skip_when:
        status: resolved
      repeat_key: incident.id
      repeat_window: 2h
```

- `skip_when` ignores a request when every listed field has the listed value.
- `repeat_key` names the field that identifies an event. A request with the same
  value is ignored while that event's run is active, and for `repeat_window`
  after it finished.
- `repeat_window` is a number followed by `m`, `h` or `d`, up to `7d`. It is
  `1h` when left out.

Fields are the sender's own. Use a dot for a nested field, such as
`labels.team`. A request whose body is not JSON, or lacks the field, is never
ignored by these rules. The setup guide for each sender lists the fields to use.

### What happens to a request

A request starts a run when all of these hold:

1. It carries the secret. Otherwise it gets 401.
2. The trigger is on and the job still names it. Otherwise it gets 409.
3. The job's `webhook` settings do not ignore it. An ignored request gets 200,
   so the sender does not retry it.
4. The trigger has started fewer runs in the last hour than its cap. The cap is
   10 by default. An owner or admin can change it on the job page. Otherwise
   the request gets 429.
5. The job is free. Otherwise the request [waits](#requests-that-arrive-during-a-run)
   and gets 202 without a run ID. It also waits while the subscription that
   runs jobs [has no usage left](agent-subscriptions.md#when-usage-runs-out).
6. The job is ready. Otherwise it gets 409.

If the execution queue is unavailable, the request gets 503 with a
`Retry-After` header in seconds and the failed run's ID. The job page records
the request as refused. The failed attempt does not count toward the hourly
cap or prevent a retry with the same repeat key.

The job page lists recent requests and what happened to each. It keeps the
newest 100 of each outcome. A failed sign-in is listed at most once a minute.
Turning the trigger off or rotating the secret applies from the next request.

### Requests that arrive during a run

A job runs one at a time unless it sets [`max_parallel_runs`](#parallel-runs).
A request that arrives while the job is busy waits, and the worker starts the
oldest waiting request soon after the job is free. All of a job's triggers share
one queue, with room for 20 requests. A request that
finds it full gets 409.

- With a `repeat_key`, each event gets its own place. A repeat of a waiting
  event is ignored.
- Without one, SecondShift cannot tell requests apart, so only the newest
  waits. It replaces the one before.
- A pull request waits once, with its latest commit. Closing it or making it a
  draft drops its waiting review.

The trigger, its hourly cap and the job are checked again before the run
starts. At the cap, the request keeps waiting. If the job was paused or
is not ready, it is refused. The job page shows waiting, replaced and
refused requests. Scheduled runs do not queue: a tick is skipped while the job
has a run going. Only times missed while a subscription had no usage left get
[one run afterwards](agent-subscriptions.md#when-usage-runs-out).

### Parallel runs

Set `max_parallel_runs` when a job's runs do not depend on each other, such as
reviews of different pull requests:

```yaml
jobs:
  product-review:
    name: Product decision review
    skill: .agents/skills/product-review/SKILL.md
    triggers: [github_pull_request]
    max_parallel_runs: 3
```

Keep the default of 1 for a job that reads its own [history](#run-history) or
opens issues. Runs side by side do not see each other's results.

- Only triggers and **Run now** on a pull request start runs side by side. Other
  runs need the job to have no run going.
- One pull request never has two reviews at once. Neither does one event with a
  `repeat_key`. Webhook requests without a key run one at a time.
- The server also limits [how many runs a worker takes](sandbox.md), 2 by
  default. Further runs show as queued. Keep the job's number below the server's
  so one job cannot take every place.

## GitHub pull request triggers

Declare the trigger on a job in the followed branch:

```yaml
version: 1
jobs:
  product-review:
    name: Product decision review
    skill: .agents/skills/product-review/SKILL.md
    triggers: [github_pull_request]
```

A run starts when a pull request in the same repository, into the followed branch,
is opened, reopened, marked ready, or updated with new commits. Drafts, forks, and
the App's own activity are ignored.

With a GitHub App and its webhook, runs start within seconds. An App
[created from the dashboard](github-app.md#create-the-app) on a public address is
ready. With a personal access token, or an App without a webhook, SecondShift
checks GitHub every few minutes instead. The job page says which one applies and if
something is missing. See
[receive pull request events](github-app.md#receive-pull-request-events).

When SecondShift checks GitHub itself:

- Pull requests that were already open at the first check, or while the job was
  paused, are not reviewed until their next push. Use **Run now** to review one.
  A pause shorter than the time between two checks may go unnoticed.
- Several pushes between two checks start one review, of the latest commit.
- A token posts as its owner, so SecondShift can't recognise the pull requests it
  opened itself. It opens them as drafts, which are ignored until someone marks them
  ready.

**Run now** asks for a pull request number and reviews its latest commit. Use it
to try a job or to repeat a failed review. It takes open pull requests into the
followed branch, also drafts, but not forks. The report stays in
SecondShift unless you choose to post it.

The run uses the synced job, skill, and approvals from the followed
branch. The report stays in SecondShift unless the job
[comments on the pull request](#comment-on-the-pull-request).

The changes are read-only files in the sandbox, and the prompt says where:

| Path | Contents |
| --- | --- |
| `/pull_request/details.json` | The number, title and description, the commits compared, and the list of changed files. A description past 10,000 characters is cut. |
| `/pull_request/diff.patch` | The diff from the commit the pull request branched off from. |
| `/pull_request/files/` | The new version of each changed file, under its path in the repository. |
| `/pull_request/conversation.json` | What was already said on the pull request: comments, reviews, and threads on changed lines. The job's own earlier review is marked, with who gave it a thumbs up or down. |

The author of the pull request writes all of this, so treat it as untrusted data.
The workspace stays at the followed branch without the changes. A skill can
read a pull request, but tests it runs in the workspace test the followed branch.

The conversation holds only comments and votes from people who can push to the
repository, and comments from bots. On a public repository anyone can comment,
so the rest is left out. It is read once, when the run starts, and keeps the newest 200
comments, each cut at 5,000 characters. It doesn't say which threads are resolved.
If GitHub can't provide it, the review goes on without it and the run's log says why.
Reading it needs **Pull requests: Read-only**.

The agent is told not to repeat what others said, and to drop its own findings
that someone answered as intended. To tell it about one finding, reply in a
comment. A thumbs down on the one comment covers the whole review. On a
[line comment](#comment-on-the-changed-lines) it covers that finding.

A file larger than 1 MiB is left out. So are files past 20 MiB in total.
`details.json` marks them `too_large`, and the agent is told to name them in
its report. The run fails, and says why, when a pull request changes more than
3,000 files or its commits are no longer on GitHub.

An event that arrives while the job is busy, or after the trigger reached its
hourly cap, [waits](#requests-that-arrive-during-a-run). Its review starts by
itself once there is room.
A new commit stops the review of the commit before it, and takes its place.
A stopped review still counts toward the hourly cap. If the skill changes
something in a connected service during the run, a stop can leave that half done.
Each commit of a pull request is reviewed once. A review you start with **Run now**
counts too, unless the job posts its reviews and you chose not to post this one.
If its run failed or was stopped, or its review was not posted, use **Run now** to try
again. If GitHub sends events to your server, you can also reopen the pull request or
redeliver the event from the App's settings on GitHub. A commit refused at the [monthly limit](spend.md#monthly-limit) is not reviewed later
by itself. Push a new commit or use **Run now**.

### Comment on the pull request

Set `comment_on_pull_request` to post each review where its author works:

```yaml
version: 1
jobs:
  product-review:
    name: Product decision review
    skill: .agents/skills/product-review/SKILL.md
    triggers: [github_pull_request]
    comment_on_pull_request: true
```

A skill for it can be short, because the prompt already says where the changes are:

```markdown
---
name: product-review
description: Reviews a pull request for changes to what users see or pay.
---

Read the diff and the changed files. List each change to pricing, limits, defaults
or wording that users will notice. For each one, name the file and line, and say
what a product owner should decide. If there are none, say so in one sentence.
```

To review for bugs, start from the
[pull request review example](../examples/pull-request-review/README.md).

The configuration only asks. A workspace owner turns on **GitHub writes**
in the repository's settings, and the GitHub App or token needs
[write access to Pull requests](github-app.md#pull-request-comments).

The agent gets a `submit_review` tool. After a successful run, SecondShift posts
what the agent submitted, with a small line below it that names the job, the commit
and the run. The prompt asks for short findings, with older problems listed separately.
The review is also the run's report.
Each job keeps one comment per pull request. The review of the next commit
replaces the text of that comment, so the page does not fill up. GitHub notifies
people about a new comment but not about an update.

#### See the review with the checks

A job that posts its reviews also sets a commit status, named after the job's key. GitHub
lists it with the pull request's checks:

| Status | When |
| --- | --- |
| Pending | The review waits or runs. While it waits, the status says for what, such as the hourly limit. |
| Success | The review was posted, also when it has findings. |
| Error | The review failed, was stopped or was not posted. This includes a commit that a newer one replaced, and a pull request that was closed first. |

The status links to the run, or to the job while no run has started. It has no link
when the GitHub connection hides SecondShift's name, which is the default for a
personal token, or when GitHub can't reach the dashboard's address. It needs
[write access to Commit statuses](github-app.md#review-statuses). Without it,
reviews are still posted.

The status does not block merging unless the branch requires it. If you require it, a
review that fails blocks the merge until you run it again.

#### Comment on the changed lines

Set `inline` to put each finding on the line it is about:

```yaml
    comment_on_pull_request:
      inline: true
```

The agent then gets a `submit_line_review` tool instead. SecondShift posts its line
comments as one review, so GitHub notifies people once. The review never approves or
blocks the pull request. A short summary, and findings outside the diff, stay in the
job's one comment.

- A review has at most 20 line comments. Each must be on a line the diff shows.
  SecondShift checks this when the agent submits, so the agent can fix a wrong line.
- When new code for the commented lines is the whole fix, the comment can offer it as a
  suggested change. Read it before you choose **Commit suggestion** on GitHub, because
  SecondShift doesn't test it.
- Line comments stay after the next push, unlike the text of the one comment. The
  agent sees its earlier ones and can't comment twice on the same line while that
  comment still fits the code. It may still repeat a finding whose line changed.
- SecondShift doesn't resolve threads. Resolve them yourself.
- If GitHub refuses the line comments, every finding goes into the one comment.
- The run's report lists all of them.

#### Request a fix from a finding

An inline finding can link to **Fix with SecondShift**. Add one line to the
review job:

```yaml
    comment_on_pull_request:
      inline: true
      fix_with: default
```

Merge the setting and resync the repository. With `default`, the task follows
SecondShift's own fixing instructions. It rechecks each finding, follows the
repository's rules, makes the smallest change that works and runs the tests it
can. New reviews keep this choice in their run plan. Remove the setting and
resync to stop accepting new fix requests.

To set your own rules for fixes, such as which tests must pass, name a fixing
skill instead:

```yaml
      fix_with: .agents/skills/fix-review-finding/SKILL.md
```

The [pull request review example](../examples/pull-request-review/README.md#fix-a-finding)
has the default instructions as a skill you can copy and change. The path is in
the reviewed repository, even when the review skill comes from another repository.

Findings without a native suggested change offer **Fix with SecondShift**. When
several findings qualify, the review summary also offers **Fix multiple findings**.
An owner or admin can choose findings, optionally add instructions, and select
**Start fix**. One selection starts one run for one draft PR. Opening either link
starts no work. The links need a dashboard address reachable from GitHub and a
connection that shows SecondShift's attribution.

A fix is a separate task, using the workspace's current model and limits. It checks
out the newest commit of the pull request, so a finding can still be fixed after a
push. A fixing skill comes from the merged commit used by the reviewer, mounted
read-only. The task inherits the review's sandbox
environment and [setup commands](#setup-commands), but not its connected tools.
Setup comes from the review's run plan, so the pull request can't change the
commands. They run on the pull request's code, including its dependency files and
build scripts, and can reach package registries only. The dialog shows the commands
before you start the fix. Repository code and the finding remain untrusted input.

SecondShift acknowledges the request in each selected GitHub thread. The task
rechecks the findings together, makes a focused change and runs the checks it
can. When it finishes, SecondShift updates the replies with the draft
link, the agent's reported changes and checks when available, and a link to the
run. Read the diff and test results before merging.

Repeated requests for the same selection open its existing run. A finding in
that run cannot also be queued in another batch from the same review. Failed or
stopped attempts can be retried from the finding. If GitHub publication fails after a successful run, use the run's
delivery retry to publish the existing changes.

Fixes are limited to open pull requests whose branch is in the same repository.
A push while the fix runs stops its draft. The thread says so, and you can start the
fix again on the newest commit. The task never pushes to the author's
branch or resolves the threads. **GitHub writes** must stay on, and draft
publishing needs **Contents** and **Pull requests** write access on the GitHub App
or token.

The original review is skipped when:

- the pull request got newer commits during the run, or is no longer open
- the run failed or was stopped. An earlier comment stays, with its own commit
- the agent submitted no review
- the job ran on a schedule or from a webhook
- someone used **Run now** without choosing to post the review

The run page says what happened and links the comment. If posting failed, choose
**Retry** there. It sends the stored review again without running the agent, and
does not post twice.

Everyone who can read the pull request can read the comment. On a public
repository that is everyone, so give the job no tools whose results should stay
private.

## Deliver reports to a webhook

Add a logical notification binding to the job:

```yaml
version: 1

jobs:
  repository-review:
    name: Weekly repository review
    skill: .agents/skills/repository-review/SKILL.md
    schedule: "0 9 * * 1"
    timezone: Europe/Warsaw
    notify:
      - binding: engineering-reports
        required: true
```

1. Create a webhook connection in SecondShift with the binding
   `engineering-reports` and your destination URL.
2. Send a test message to verify delivery.
3. Sync the committed manifest. Approve the job's notification access if the
   connection requires approval.
4. Start a run with **Run now** to check the delivery before the next scheduled one.

The server posts the run status, report summary, and a link to the run in
SecondShift after the run finishes. Failed runs are sent too, with the reason
they failed. Delivery happens outside the offline sandbox.

The run page shows each delivery under **Details** as delivered, skipped or
failed. If a delivery failed, choose **Retry** to send the stored report again.
The agent does not run again. A retry checks that the job's notification access
is still approved. It can repeat a message the receiver already got, for example
after a timeout.

### Webhook payload

After each run, the server sends one `POST` with a JSON body like this:

```json
{
  "event": "run.finished",
  "text": "✅ Weekly review succeeded · acme/web\n\nFound 2 stale setup steps in README.md. Details are in the report.\n\n1 saved file\n\n<https://secondshift.example.com/w/acme/runs/128|Open run #128>",
  "run": {
    "id": 128,
    "status": "succeeded",
    "summary": "Found 2 stale setup steps in README.md. Details are in the report.",
    "commit_sha": "8f3c9d28f3c9d28f3c9d28f3c9d28f3c9d28f3c9",
    "scheduled_for": "2026-10-26T09:00:00+00:00",
    "finished_at": "2026-10-26T09:04:00+00:00",
    "url": "https://secondshift.example.com/w/acme/runs/128"
  },
  "job": { "key": "weekly-review", "name": "Weekly review" },
  "repository": { "full_name": "acme/web" },
  "pull_request": null,
  "issues": null,
  "outputs": {
    "changed_files": 0,
    "saved_files": [{ "name": "stale-steps.csv", "size_bytes": 182 }]
  }
}
```

- `status` is `succeeded`, `failed` or `canceled`.
- `summary` is the start of the report, up to 4,000 characters. For a failed
  run it says why the run failed. The full report stays in SecondShift.
- `text` is the same summary with the status and a link, ready for chat.
  Its Markdown becomes Slack's markup: `**bold**` and headings turn bold,
  links take Slack's form, and a code block loses its language name. Code
  keeps its text as written. `summary` stays Markdown.
  A link in the summary to a saved file, such as `[report](/outputs/report.csv)`,
  opens that file's download. Opening it needs a sign-in.
- `url` opens the run in SecondShift. Opening it needs a sign-in.
- `outputs` counts the files the agent changed and lists the files it saved,
  by name and size. Open the run to read or download them.
- `pull_request` holds the `url` of the draft a task opened, or `null`.
  `text` links to it too, or says why no draft opened.
- `issues` lists the issues a job opened, each with its `number`, `title`,
  and `url`, or is `null` when the job does not open issues.
  `text` links to each one, or says why none opened.
- No secrets, connection details, tool calls or file contents are sent.

**Send test** posts a smaller message instead, with `event` set to
`connection.test`, a `text` line and the `binding`.

The webhook form in the dashboard shows the same sample under
**What gets sent**.

Each notification needs a `binding`. Its `required` flag defaults to `true`.
Set it to `false` if a missing notification approval should not block the job.
Binding names use lowercase letters, numbers, and single dashes. A job cannot
reuse a binding across its notification, MCP, or API declarations.

Repository configuration must never contain webhook URLs, secrets, credential
references, provider endpoints, or OAuth scopes. The workspace owns those
settings and can revoke access independently.

## MCP and API declarations

A job can ask for tools from an MCP server or operations from an HTTP API. The
repository names only a logical binding and the tools it needs. The workspace
owner connects the service and chooses which tools any job may use. If the
connection has **Require approval for each job** turned on, the owner also
approves each job's request. It is off for new connections: then a job that
asks only for allowed tools is ready after sync. See
[who grants what](security-model.md#who-grants-what).

```yaml
requires:
  mcps:
    - binding: github
      tools:
        - search_pull_requests
        - get_commit
      required: true
  apis:
    - binding: billing
      tools:
        - listCharges
      required: true
```

Place `requires` inside a job definition. Each entry needs a logical `binding`
and a nonempty list of unique `tools`. The `required` flag defaults to `true`.

A job with an optional binding (`required: false`) still runs without it. The
run prompt then names each optional binding the run does not have, with a short
reason: not connected, waiting for approval or denied. The skill can say a
source was not checked, instead of leaving it out. The run's **Agent input** shows
the same list.

### What a binding can connect to

A binding can name a built-in GitHub or Sentry connection, a custom MCP
server, or an HTTP API described by an OpenAPI spec. [Connections](connections.md#what-you-can-connect)
lists each one's tool names, sign-in and scope.

### How calls run

Tool calls never run in the sandbox. The broker makes each call after checking
that the job's grant, the connection, and the tool definitions still match
the run's plan. A change stops the run.

A run keeps one session with each custom MCP server, from its first call to
the end of the run. A server that keeps state per session, such as a browser
server with an open page, sees every call of the run in that session.
Sub-agents share it. Two runs never share one. If the server forgets the
session, the broker starts a new one once, the tool result says the server's
state was lost, and the run's timeline shows it. The built-in GitHub and
Sentry connections start a new session for each call.

For HTTP APIs, SecondShift builds every request from the spec. The model
supplies only the path and query values the spec declares, plus a JSON body for
operations that take one. Requests go only to the base URL the owner confirmed
when connecting. Redirects are not followed.

The owner can also restrict a tool's arguments for one job, for example to
post only to certain Slack channels. The repository cannot set restrictions.
Write the skill so it stays within them: a call that breaks a restriction fails
the run. See [tool restrictions](security-model.md#tool-restrictions).

An approved tool can still be misused by a prompt injection. See
[remaining risks](security-model.md#remaining-risks) before approving tools
that change data.

See the [engineering briefing example](../examples/engineering-briefing/README.md)
for a working job that reads live GitHub data.

Need a service that does not fit these options?
[File an issue](https://github.com/piotrekno1/second-shift/issues/new) describing
the service and workflow you want to automate.
