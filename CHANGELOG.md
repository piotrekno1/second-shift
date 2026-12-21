# Changelog

What changed in each SecondShift release, newest first. Each release's
wheel and install steps are on
[GitHub releases](https://github.com/piotrekno1/second-shift/releases).

## Unreleased

## 0.2.0

- Run repository skills in fresh [Namespace](https://github.com/piotrekno1/second-shift/blob/v0.2.0/docs/sandbox-namespace.md) or
  [E2B](https://github.com/piotrekno1/second-shift/blob/v0.2.0/docs/sandbox-e2b.md) sandboxes. [Railway](https://github.com/piotrekno1/second-shift/blob/v0.2.0/docs/railway.md) uses one
  Namespace token and SSH over secure WebSockets.
- Stop queued and running tasks and jobs from the dashboard, API, or MCP.
- Set per-run spend limits for priced API-key models and review monthly
  forecasts. The gateway counts usage across all model requests in a run.
- Run Claude Code and Codex from Docker's published agent images.
- Explore skills, try them in a sandbox, and review their findings in the
  dashboard.

### Upgrade from 0.1.0

**Local installation.** Run `uv tool install --force 'secondshift==0.2.0'`
and start SecondShift with the existing data directory.

**Production Compose.** Follow [Update and back up](https://github.com/piotrekno1/second-shift/blob/v0.2.0/docs/production-deployment.md#update-and-back-up).
Back up both databases, artifacts, and private configuration before replacing
the Compose files with their `v0.2.0` copies. Keep the existing Compose
project name, volumes, environment files, and encryption key. Pin the
control plane and any separate runners to `0.2.0`, then run both migration
commands in the guide before bringing application services back up.

- Control-plane migrations add connection check state, spend accounting,
  job schedule history, and run sandbox metadata. The runner migration
  adds sandbox host-instance metadata. Keep application services stopped
  during the migration. If you need to roll back, restore the pre-upgrade
  backup with the release that created it.
- Replace `compose.production.yaml` and, on separate runner hosts,
  `compose.runner.yaml`. The updated files no longer use `AGENT_IMAGE`.
  Docker runners configured for subscription agents pull the Claude Code
  and Codex images at startup. Allow about 7 GB for the images and time for
  the first pull.
- Use at least 32 characters for `SECONDSHIFT_RUNNER_SERVICE_TOKEN`. If
  you need to replace a shorter token, update the runner and every service
  that uses it together. Set valid `SECONDSHIFT_RUNNER_CPUS` and
  `SECONDSHIFT_RUNNER_MEMORY` values on Docker runners.
- Priced API-key runs inherit a $2 per-run spend cap by default. Review
  workspace and job limits for runs that typically cost more.
- After starting the updated services, check health, open an earlier
  report, confirm existing schedules, and run a read-only task with a saved
  model connection.

**API and MCP clients.** Change `POST /api/runs/{id}/cancel` to
`POST /api/runs/{id}/stop`, and the MCP tool `cancel_task` to `stop_run`.

### Upgrade an existing 0.2.0 candidate deployment

For Compose, use the same backup and migration procedure and pin all
application images to `0.2.0`. RC6 already has the stable release's
migrations. If you moved to hosted sandboxes during the RC series, use
`compose.hosted.yaml` with the existing project name and the environment
files under `deploy/hosted`. Set `SANDBOX_BACKEND` to the backend you use.

For Railway, follow [Upgrades](https://github.com/piotrekno1/second-shift/blob/v0.2.0/docs/railway.md#upgrades). Projects on the
two-token setup must switch the runner to the combined token and WebSocket
transport. Projects already using the combined token can update the four
SecondShift image pins together.

## 0.2.0rc6

- Spend caps and token budgets now hold for API-key runs. A run gets a new
  gateway token for each model request, and the gateway used to check each
  token on its own, so a run could spend past its cap. The gateway now adds up
  every token the run has had. A run that reaches its cap stops as
  "Budget used up". Runs on a subscription login were not affected.

### Upgrade

- From RC5, follow the
  [production update steps](https://github.com/piotrekno1/second-shift/blob/v0.2.0rc6/docs/production-deployment.md#update-and-back-up)
  and set the image version to `0.2.0rc6`. RC6 adds no database migrations.
- On Railway, follow the [upgrade steps](https://github.com/piotrekno1/second-shift/blob/v0.2.0rc6/docs/railway.md#upgrades)
  from the `v0.2.0rc6` checkout. Coming from RC5, the image pin is the only
  change.
- For a local PyPI installation, run
  `uv tool install --force 'secondshift==0.2.0rc6'`.

## 0.2.0rc5

- Railway uses one Namespace token for VM management and SSH over secure
  WebSockets. The runner explicitly selects WebSockets on Railway. Other
  Namespace deployments default to direct SSH and can use a narrower token.
- The [Railway guide](https://github.com/piotrekno1/second-shift/blob/v0.2.0rc5/docs/railway.md)
  covers the deploy button, CLI setup, and token rotation.

### Upgrade

- From RC4, follow the
  [production update steps](https://github.com/piotrekno1/second-shift/blob/v0.2.0rc5/docs/production-deployment.md#update-and-back-up)
  and set the image version to `0.2.0rc5`. RC5 adds no database migrations.
- On Railway, follow the [one-token upgrade steps](https://github.com/piotrekno1/second-shift/blob/v0.2.0rc5/docs/railway.md#upgrades).
  Update the runner image, startup command, token, and transport setting
  together. Verify a task before revoking the previous tokens.
- For a local PyPI installation, run
  `uv tool install --force 'secondshift==0.2.0rc5'`.

## 0.2.0rc4

- The [Railway recipe](https://github.com/piotrekno1/second-shift/tree/v0.2.0rc4/.railway) deploys the web service,
  gateway, worker and Namespace runner with one Postgres instance. The
  control plane and runner use separate databases and logins. Reports go
  into a private bucket.
- The [Namespace runner](https://github.com/piotrekno1/second-shift/blob/v0.2.0rc4/docs/sandbox-namespace.md#ssh-over-secure-websockets)
  can use SSH over secure WebSockets on port 443. Set
  `SECONDSHIFT_RUNNER_NAMESPACE_INGRESS_TOKEN` on the runner to use this
  transport. We verified it on a Railway Full Trial using a runner built
  from source. The task ran in a Namespace VM, and we opened its report in
  the dashboard.
- The website now shows sandboxed skill trials and documents sandbox
  backends and model spend controls.

### Upgrade

- From RC3, follow the
  [production update steps](https://github.com/piotrekno1/second-shift/blob/v0.2.0rc4/docs/production-deployment.md#update-and-back-up)
  and set the image version to `0.2.0rc4`. RC4 adds no database migrations.
- The Railway recipe is for a fresh project. It does not migrate data from
  existing Railway projects with two Postgres instances.
- For a local PyPI installation, run
  `uv tool install --force 'secondshift==0.2.0rc4'`.

## 0.2.0rc3

This candidate carries forward the changes in 0.2.0rc2. The production smoke
test now accepts the sandbox-start event when it includes the isolation backend.
The earlier assertion stopped the RC2 release workflow before the PyPI upload.

### Upgrade

- From RC2, use the usual
  [production update steps](https://github.com/piotrekno1/second-shift/blob/v0.2.0rc3/docs/production-deployment.md#update-and-back-up)
  and set the image version to `0.2.0rc3`. RC3 adds no database migrations.
- From RC1, follow the
  [RC2 upgrade notes](https://github.com/piotrekno1/second-shift/blob/v0.2.0rc2/docs/releases/0.2.0rc2.md#upgrade-from-020rc1)
  for the four migrations, hosted Compose changes, and the new spend limit.
  Use the RC3 image pin for the upgrade.
- For a local PyPI installation, run
  `uv tool install --force 'secondshift==0.2.0rc3'`.

## 0.2.0rc2

This candidate adds per-run spend limits, a monthly spend forecast and a
single Compose deployment for Namespace and E2B. It also updates the
dashboard's lists and how they load data.

### Upgrade from 0.2.0rc1

- Back up PostgreSQL and follow the
  [production update steps](https://github.com/piotrekno1/second-shift/blob/v0.2.0rc2/docs/production-deployment.md#update-and-back-up).
  Update the image pin for the control plane and any separate runners.
- The control-plane migration step adds four migrations across `gateway`,
  `jobs`, and `workspaces` for spend accounting, spend limits, and previous
  job schedules. Keep the existing databases and private environment files.
- If you use `compose.namespace.yaml`, switch to `compose.hosted.yaml`,
  move the environment files from `deploy/namespace` to `deploy/hosted`,
  and set `SANDBOX_BACKEND=namespace` in the Compose environment file.
  Keep the existing Compose project name so it reuses its volumes.
  See [Sandbox backends](https://github.com/piotrekno1/second-shift/blob/v0.2.0rc2/docs/sandbox-backends.md).
- Runs on API-key models with known prices now inherit a **$2 per-run
  spend limit** by default. Review workspace and job limits for workloads
  that commonly cost more. Subscription logins and models without known
  prices still use their token, time, and call limits.
- For a local PyPI installation, run
  `uv tool install --force 'secondshift==0.2.0rc2'`.

### Spend and runs

- The gateway enforces the spend cap for priced models. The dashboard shows
  a run's cost against its cap and estimates typical cost from recent runs.
- **Spend** compares daily totals with last month and forecasts this month's
  spend from job schedules and recent costs. **Run limits** shows estimated
  monthly cost and warns when a schedule change raises it.
- Runs record the sandbox backend used. Repository syncs run on their own
  worker thread so a slow sync no longer holds up run dispatch and schedule
  processing. Webhook admission is checked again under the job lock.

### Dashboard and deployment

- The dashboard refetches only the relevant server data after an action.
  Connection setup confirmations remain visible, and expired sessions
  prompt users to sign in on writes as well as reads.
- Views share list rows, empty states, notices and menus. Run rows use a
  consistent two-line layout. Open a failed run to read its full error and
  model details.
- One hosted Compose file supports both Namespace and E2B. The updated
  quickstart walks through importing a repository and running a skill.

## 0.2.0rc1

This release candidate adds two sandbox backends that give each session its
own VM, [Namespace](https://github.com/piotrekno1/second-shift/blob/main/docs/sandbox-namespace.md)
and [E2B](https://github.com/piotrekno1/second-shift/blob/main/docs/sandbox-e2b.md).
Claude Code and Codex now run from images Docker publishes, so there is no
agent image to build. Queued and running runs can be stopped.

### Upgrade from 0.1.0

- Take a backup and follow the usual
  [update steps](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md#update-and-back-up).
  Replace `compose.production.yaml` (or `compose.runner.yaml` on a separate
  runner) with this release's copy.
- `migrate` applies three migrations: `connections.0003_agent_check_started_at`,
  `runner.0002_session_host_instance` and `runs.0003_runner_sandbox`.
- `AGENT_IMAGE` is gone. You can remove it from `compose.env`; it is ignored.
  Claude Code and Codex are on wherever the runner has an agent broker URL,
  which the Compose files always set.
- The runner pulls `sbx/claude-image` and `sbx/codex-image` at startup,
  about 7 GB together. Check the runner host has the disk for them. The first
  start after the upgrade takes as long as those pulls.
- A `SECONDSHIFT_RUNNER_SERVICE_TOKEN` shorter than 32 characters now stops
  every process that reads it. A bad `SECONDSHIFT_RUNNER_CPUS` or
  `SECONDSHIFT_RUNNER_MEMORY` now stops a Docker runner at startup. Each
  process lists every problem it finds.
- For a local install from PyPI, run
  `uv tool install --force 'secondshift==0.2.0rc1'`.

### Breaking changes

- `POST /api/runs/{id}/cancel` is now `POST /api/runs/{id}/stop`, and the MCP
  tool `cancel_task` is now `stop_run`. Update scripts and MCP clients that
  used them.
- `docker-compose.localdev.yml` is now `compose.dev.yaml`. Existing
  development volumes stay.

### Sandbox backends

- `SECONDSHIFT_RUNNER_SANDBOX_BACKEND=namespace` gives each session a fresh
  Namespace VM. Command sandboxes, setup commands, Claude Code and Codex all
  run on it. `compose.namespace.yaml` runs a whole server on one host with
  every sandbox on Namespace, with no Docker socket or gVisor on the host.
- `SECONDSHIFT_RUNNER_SANDBOX_BACKEND=e2b` gives each session a fresh E2B
  sandbox. The `e2b_template` command builds a template with every image the
  runner uses. The runner refuses to start on a template built for other
  images, CPUs or memory.
- On both, a VM reaches only the package registries during setup and the
  provider while an agent runs. The
  [backend comparison](https://github.com/piotrekno1/second-shift/blob/main/docs/sandbox-backends.md)
  lists what each one isolates.

### Runs

- **Stop** on the run page ends any queued or running run, tasks and jobs
  alike. Its sandbox is removed, and it ends as canceled with nothing
  delivered.
- A skill from the run's own repository now covers the whole repository, not
  only the folder the skill is stored in.
- A revoke during an OAuth refresh stays revoked, and a stop during a session
  start no longer leaves its sandbox running.

### Logins

- **Check** on a subscription login now runs in the background, and the page
  shows the result when it ends.

### Dashboard

- Five layouts that broke at 320 px now fit: Repository, Runs, reports and
  output files, Overview rows and Add repository.

### Known limitations

- A slow repository sync can delay task dispatch and schedule updates until
  the sync completes ([#429](https://github.com/piotrekno1/second-shift/issues/429)).

## 0.1.0

The first stable release. It ships the same code as
[0.1.0rc7](#010rc7).
From here on, every upgrade migrates your database in place.

### Upgrade from rc7

- Take a backup and follow the usual
  [update steps](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md#update-and-back-up).
  There are no database migrations or changes to the Compose files.
- For a local install from PyPI, run
  `uv tool install --force 'secondshift==0.1.0'`.
- If you are on a beta older than
  [0.1.0b17](#010b17),
  upgrade to beta 17 and run `migrate` before upgrading to 0.1.0. See the
  [rc1 upgrade notes](#010rc1).
- The container image now also updates `latest`.

### Known limitations

- A slow repository sync can delay task dispatch and schedule updates until
  the sync completes ([#429](https://github.com/piotrekno1/second-shift/issues/429)).

## 0.1.0rc7

This release candidate patches Django security issues and makes the run
page explain what each step ran and why it failed.

### Upgrade from rc6

- Take a backup and follow the usual
  [update steps](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md#update-and-back-up).
  There are no database migrations or changes to the Compose files.
- For a local install from PyPI, run
  `uv tool install --force 'secondshift==0.1.0rc7'`.
- If you are on a beta older than
  [0.1.0b17](#010b17),
  upgrade to beta 17 and run `migrate` before upgrading to rc7. See the
  [rc1 upgrade notes](#010rc1).

### Security

- Django 6.0.11 fixes the advisories published for 6.0.9, including SQL
  injection in `range` and `in` lookups involving percent signs.

### Runs

- The timeline is split into Setup, Agent work and Delivery, each with its
  time, counts and status. **Failures only** shows just the steps that went
  wrong. Runs from earlier releases keep the flat list.
- A command step shows the command it ran and, when it failed, the end of
  its output. A failed tool call names the connection, the tool, the kind of
  failure and the start of the service's error message.
- **Started by** names the person who pressed Run now or whose MCP client
  started the run. Schedules and webhooks still show the trigger.
- The run input is now **Agent input**. Its viewer opens on the task and
  trigger payload and folds the system instructions and the skill.

### Dashboard

- The Overview chart shows the last seven days by outcome, each beside the
  same weekday last week.
- Settings, Connections and Overview drop their explanatory lines.

### Skills

- New example skill and Explore entry: **Attacker review** lists up to ten
  exposures in a codebase, worst first, with the file, how it would be used
  and the fix.

### Known limitations

- A slow repository sync can delay task dispatch and schedule updates until
  the sync completes ([#429](https://github.com/piotrekno1/second-shift/issues/429)).

## 0.1.0rc6

This release candidate hardens plain-Docker sandboxes while keeping
`secondshift up` working when the daemon's default seccomp profile is unconfined.

### Upgrade from rc5

- Take a backup and follow the usual
  [update steps](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md#update-and-back-up).
  There are no database migrations or changes to the Compose files.
- For a local install from PyPI, run
  `uv tool install --force 'secondshift==0.1.0rc6'`.
- If you are on a beta older than
  [0.1.0b17](#010b17),
  upgrade to beta 17 and run `migrate` before upgrading to rc6. See the
  [rc1 upgrade notes](#010rc1).

### Runner

- Plain Docker uses the daemon's active seccomp profile, including a custom
  profile. When the daemon default is unconfined, SecondShift requests
  Docker's built-in profile for its own containers. A daemon with no seccomp
  support is refused. The local release smoke test passed on a Mac with an
  unconfined Docker Desktop default and confirmed a live seccomp filter in its
  job sandboxes.
- Production runners using gVisor continue to require a registered `runsc`
  runtime.

### Known limitations

- A slow repository sync can delay task dispatch and schedule updates until
  the sync completes ([#429](https://github.com/piotrekno1/second-shift/issues/429)).

## 0.1.0rc5

This is the fifth release candidate for SecondShift 0.1.0. Slow tool calls
get more time, and a run names the programs its sandbox lacks. Please run
it on your server and report anything that breaks.

### Upgrade from rc4

- Take a backup and follow the usual
  [update steps](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md#update-and-back-up).
  There are no Compose changes and no migrations.
- For local use, run `uv tool upgrade secondshift`.
- On a beta, upgrade to
  [0.1.0b17](#010b17)
  first, as the
  [rc1 notes](#010rc1)
  describe.

### Changes

- A job's calls to MCP servers and HTTP APIs get 30 seconds instead of 10.
  Search tools such as Sentry's `search_errors`, which turn a request into
  a query with a model before running it, often need longer than 10
  seconds over a week of data. Setup, sign-in, model providers and
  webhooks keep 10 seconds.
- A call that runs out of time says so: "Sentry took longer than 30
  seconds to answer. Try a narrower request." It used to say to check the
  token and permissions.
- When a shell line runs a program the sandbox image lacks, the run page
  names it under **Missing from the sandbox**, taken from the shell's
  "not found" message. Nothing else from the output is kept.

### Known limitations

- One slow repository sync still holds the worker's thread while it runs,
  so dispatch and schedule updates wait for it
  ([#429](https://github.com/piotrekno1/second-shift/issues/429)).

## 0.1.0rc4

This is the fourth release candidate for SecondShift 0.1.0. Reports read
properly in Slack, and a job's access review is easier to scan. Please run
it on your server and report anything that breaks.

### Upgrade from rc3

- Take a backup and follow the usual
  [update steps](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md#update-and-back-up).
  There are no Compose changes and no migrations.
- For local use, run `uv tool upgrade secondshift`.
- On a beta, upgrade to
  [0.1.0b17](#010b17)
  first, as the
  [rc1 notes](#010rc1)
  describe.

### Changes

- A webhook's chat `text` turns the report's Markdown into Slack's markup:
  `**bold**` and headings turn bold, links take Slack's form, bullets
  become •, and a code block no longer shows its language name as its
  first line. Code keeps its text as written. The payload's `summary`
  stays Markdown.
- "May change data" shows only on the connection form, where you choose
  the tools a connection offers. It no longer wraps or gets cut off on
  narrow screens. The job access review and its API no longer flag tools
  (`changing_tools` is gone from a job's capabilities).
- In a job's access review, a binding without a connection shows a
  **Set up connection** button in the picker's place and a Not connected
  status. Approve appears once a connection exists. A notification
  binding says it gets the report.

### Known limitations

- One slow repository sync still holds the worker's thread while it runs,
  so dispatch and schedule updates wait for it
  ([#429](https://github.com/piotrekno1/second-shift/issues/429)).

## 0.1.0rc3

This is the third release candidate for SecondShift 0.1.0. It fixes
`secondshift up` on Docker Desktop under WSL2, which stopped while starting
the model gateway. Please run it on your server and report anything that
breaks.

### Upgrade from rc2

- Take a backup and follow the usual
  [update steps](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md#update-and-back-up).
  There are no Compose changes and no migrations.
- For local use, run `uv tool upgrade secondshift`.
- On a beta, upgrade to
  [0.1.0b17](#010b17)
  first, as the
  [rc1 notes](#010rc1)
  describe.

### Fixes

- `secondshift up` starts on Docker Desktop under WSL2. It used to stop
  with "The gateway process stopped while starting", because it took
  Docker's `Docker Desktop (containerized)` for native Linux Docker and
  tried to listen on an address inside Docker's VM. The gateway now adds
  the Docker bridge address only when one of this host's interfaces has
  it. That also covers Colima, OrbStack and Podman machines, whose
  daemons run in a VM too.

### Documentation

- The site has a shared header and footer, and How it works shows a full
  example: an alert triage job, the access an owner approved, and the
  report it posted.
- A new [changelog](https://second-shift.app/docs/changelog/) collects
  these release notes, newest first.
- The site publishes `llms.txt`, `llms-full.txt` and `llms-small.txt` for
  coding agents.
- Under the install commands, a setup prompt for a coding agent installs
  SecondShift and drafts a first job. Sign-in, model keys and tokens stay
  with you.

### Known limitations

- One slow repository sync still holds the worker's thread while it runs,
  so dispatch and schedule updates wait for it
  ([#429](https://github.com/piotrekno1/second-shift/issues/429)).

## 0.1.0rc2

This is the second release candidate for SecondShift 0.1.0. It fixes
problems found after rc1 and simplifies how jobs open issues. Please run it
on your server and report anything that breaks.

### Upgrade from rc1

- Take a backup and follow the usual
  [update steps](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md#update-and-back-up).
  There are no Compose changes.
- `migrate` applies two small migrations in place: one adds a field to
  repositories, and one removes a field from run issues.
- On a beta, upgrade to
  [0.1.0b17](#010b17)
  first, as the
  [rc1 notes](#010rc1)
  describe.

### Changes to check

- The run API and the webhook payload no longer include
  `issues[].already_open`. SecondShift no longer looks for an open issue
  with the same title, so the field was always false. Update anything that
  reads it.

### Issues

- Jobs with `open_issues` get a `find_issues` tool. It searches the
  repository's open and closed issues, and the agent is told to search
  before each proposal and skip a finding that already has an issue. The
  job needs no GitHub tool in `requires` for this.
- SecondShift opens each issue the agent proposed. Before, it skipped a
  proposal when any open issue had the same title. A person's issue with
  that title stopped ours, and renaming ours made the next run open a
  duplicate.

### Fixes

- When a linked skill can't be fetched, for example because GitHub is
  down, the worker tries the same commit again on each check until the
  fetch works. Before, the repository kept the error until a new commit or
  a manual Resync.
- The worker runs one repository sync per pass. Before, it worked through
  every waiting sync first, so a backlog delayed task dispatch and schedule
  updates.

### Dashboard

- Motion in the dashboard is shorter and more consistent.

### Documentation

- A new Skills page explains vendoring skills and keeping `skill_source`
  pins current with Renovate.
- The landing page leads with what SecondShift does and where skills come
  from.
- The alternatives table adds Harness Agents and GitLab Duo Agent Platform.

### Known limitations

- One slow repository sync still holds the worker's thread while it runs,
  so dispatch and schedule updates wait for it
  ([#429](https://github.com/piotrekno1/second-shift/issues/429)).

## 0.1.0rc1

This is the release candidate for SecondShift 0.1.0, the first stable
release. Please run it on your server and report anything that breaks. If
nothing serious turns up, the same code ships as 0.1.0.

From this release on, every upgrade migrates your database in place. A
fresh database is no longer required between releases.

### Upgrade from beta 17

- Take a backup and follow the usual
  [update steps](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md#update-and-back-up).
  There are no Compose changes.
- The beta migrations are squashed into one per app. A beta 17 database
  already has them, so `migrate` has nothing to apply.
- On a beta before 17, upgrade to
  [0.1.0b17](#010b17)
  first and run `migrate`, then upgrade to this release. `migrate` refuses
  an older database and changes nothing.
- With `secondshift up` or a `pip` install, the same applies: upgrade from
  beta 17.

### Fixes

- A run whose agent finished keeps its report when the runner doesn't stop
  its session. Before, the run was marked as failed while finishing, its
  report was lost and result-based deliveries were skipped. Now the run
  finishes as usual, the timeline shows a warning, and the runner check
  stops the session once the runner answers.
- Adding a local repository whose path is too long to open now says so.
  Before, it returned a server error.

### Database

- New servers create their database with one migration per app instead of
  76. The old data backfills, which only older betas needed, are gone.

### Releases

- A release reaches PyPI only after the production smoke test passes on its
  container image.

### Documentation

- The docs are organized around Control, with screenshots.
- The security model maps to NIST and OWASP guidance, and
  says plainly which gaps remain.
- The alternatives page describes what SecondShift stands for, and its
  comparison table lists each tool's model options correctly.

### Known limitations

- A slow repository sync can delay task dispatch and schedule updates on
  the worker until the sync finishes
  ([#429](https://github.com/piotrekno1/second-shift/issues/429)).

## 0.1.0b17

### Upgrade from beta 16

- Take a backup and follow the usual
  [update steps](docs/production-deployment.md#update-and-back-up). There are
  no new migrations and no Compose changes.
- If you use Claude Code or Codex logins, rebuild the agent image after
  `dc pull`, as the update steps say. The new image reports a run's progress
  while it works. An older image keeps working, but its runs show usage only
  when they finish.
- With `secondshift up` or a `pip` install, nothing changes for you.

### Run timeline and usage

- **Every tool call is on the timeline**, for model API runs and subscription
  logins alike: "Read src/app.py", "Searched src", "Ran pytest · exit 1",
  "Edited notes.md". A line names the file or the program, never a command's
  arguments, a search's text, a file's contents or a tool's output. A
  time-out shows as a warning.
- **Subscription runs show usage while they work.** The agent image sends
  Claude Code's turns, token usage and models every ten seconds, and the run
  page shows "9/24 turns" next to its tokens. A run whose container stops
  before it reports keeps the last counts it sent, instead of showing usage
  as unavailable. Codex reports usage only when it finishes, so its token
  budget still can't stop it partway.
- The run list shows each run's agent and model, such as "Claude Code ·
  claude-opus-5-5 +1", including for failed runs.

### New task

- **Tools** and **Delivery** are separate sections, and each shows what is
  chosen while closed.
- Each connection is one row, such as "2 of 20", that opens on demand, with
  a search across every connection's tools.
- Tools the skill needs start selected and show as chips you can remove. A
  repository skill needs what this repository's jobs request for the same
  skill. Nothing else is selected for you.

### Connections

- Access an MCP server grants beyond what was requested is one line,
  "Broader access than requested", with its scopes behind a click. Access
  granted at sign-in is shown in grey, since whoever signed in chose it.
- If a later token refresh grants more than the sign-in did, the line turns
  amber, "Granted more access since you connected", and marks the new scopes
  until someone reconnects. Before, a refresh widened the grant silently.
  Existing connections take their baseline at their next refresh.

### Settings

- **Settings → Runners** (staff only) shows each runner as a card: its state,
  sessions and limit, environments with the default marked, whether it can
  run Claude Code and Codex, and a shortened key you can copy.
- **Settings → Server** starts with the sandbox and ends with deployment
  details. Environments are no longer listed again per runner.

### Fixes

- Servers that keep artifacts in S3 now store a run's file changes and saved
  files. Since collection was added, every such run noted that they "could
  not be collected".
- The MCP recipes said a sign-in is refused when the server grants more than
  was ticked. It is refused when the server grants less.

## 0.1.0b16

### Upgrade from beta 15

- Take a backup and follow the usual
  [update steps](docs/production-deployment.md#update-and-back-up). The release
  has twelve new migrations in `connections`, `runs` and `runner`. They run
  with the others, so the update needs no other database step.
- **Replace `compose.production.yaml` with this release's copy.** Agents
  no longer reach the gateway. Their tool calls go through the egress proxy
  to the runner, and the worker collects them from there. The gateway leaves
  the agents network, and a new internal `relay` network joins only the
  runner and the egress proxy. If you edited the Compose file, bring your
  edits over to the new one. `compose.env` needs no change. A leftover
  `AGENT_GATEWAY_ADDRESS` is ignored.
- If you use Claude Code or Codex logins, rebuild the agent image after
  `dc pull`, as the update steps say. The new image reports the models a run
  used and accepts a chosen model.
- With `secondshift up` or a `pip` install, nothing changes for you.

### Several runners

A control plane can now send runs to more than one runner, for example a
second machine with more memory or a different sandbox. See
[Runners](docs/runners.md#how-runs-are-placed).

- `compose.runner.yaml` runs a runner on another host, with its own
  PostgreSQL, egress proxy and Caddy for HTTPS. `secondshift runners add`
  registers it with its own token. `runners list`, `drain`, `activate` and
  `remove` manage the registry. The runner in `SECONDSHIFT_RUNNER_SERVICE_URL`
  stays registered as `default`.
- A run goes to an active runner that offers its environment and has a free
  session. The one with the most free sessions wins. A run stays on its
  runner until it ends.
- Each subscription login has a home runner, so Codex token refreshes stay
  in one copy. It moves only when that runner drains, goes down or lacks the
  environment. Removing a login removes its copy from every runner.
- Added runners must use HTTPS and a token no other runner has. The control
  plane pins each runner's provisioning key, so logins are sealed only to the
  runner it registered.
- The worker checks every runner. One that stops answering takes no new
  runs. After 10 minutes its runs fail as runner failures and name it.
  Sessions it missed are stopped once it answers again.
- **Settings → Runners** (staff only) shows each runner's state, its runs
  and session limit, its environments, whether it can run Claude Code and
  Codex, and its key fingerprint. Run details name the runner when there is
  more than one.
- `SECONDSHIFT_RUN_CONCURRENCY` caps runs across all runners, so raise it
  when you add one.

### Subscription logins

- **Choose a model.** A login's owner can pick **Default**, **Opus**,
  **Sonnet** or **Haiku** for Claude Code, or enter a full model name under
  **Other…**. Codex offers **Default** only. Runs use the model chosen when
  they were planned. Repository configuration never chooses it.
- **See which models ran.** The run page shows the models Claude Code
  reported, including the small model it uses for its own chores. A login's
  check names the model that answered. Codex reports none, so its runs show
  the chosen model.
- A plan that can't use the chosen model fails the check with "this plan
  cannot use opus", and runs point to **Models**. The login is not marked
  refused.
- **Jobs on one login run in parallel.** Before, a second job on a login that
  was already running failed. Each Codex run now keeps its own state and
  shares only the login file, so a token refresh reaches the other runs.

### Security

- Agents' tool calls reach the control plane only through the runner, on
  every server. Nothing on the agents network can reach the gateway, which
  holds model keys and has the database open.
- The model gateway checks each call against the models frozen into the
  run's plan. Before, editing a provider's model list changed what a running
  job could call.

### Smaller changes

- A run keeps one MCP session with each custom MCP connection, from its first
  call to its end, so servers that keep state per session, such as Playwright
  MCP, keep it between calls. If the server drops the session, the run starts
  a new one once and its timeline says so.
- The Overview checklist stays until the first run succeeds, including
  through failed or canceled attempts, and links to the run.
- The docs show how runners, the relay and the gateway fit together.

### Fixes

- A runner behind a proxy that answers 502, 503 or 504 now fails its runs as
  runner failures, not skill failures.

### For contributors

- Development needs uv 0.13.8 or newer. CI installs from the lockfile only,
  builds without build isolation, and waits seven days before taking a new
  dependency release.
- The dashboard's API types are generated from the OpenAPI schema.

## 0.1.0b15

This release fixes the container image. For what's new since beta 13, see
[0.1.0b14](#010b14).

### Upgrade from beta 14

- No manual steps and no migrations.
- If you run the container image with Compose, upgrade to this release. The
  beta 13 and beta 14 images stop on first start because they lack the
  default sandbox images file. A server set up before beta 13 keeps working,
  but upgrade it to this release, not to beta 13 or beta 14.
- If you installed with `pip` or run `secondshift up`, nothing changes for
  you. The package already had the file.

### Fixes

- The container image includes `secondshift/config/runner_images.env`,
  which first-run configuration reads.

## 0.1.0b14

### Upgrade from beta 13

- No manual steps. The release has one new migration, `runs.0017`, which
  runs with the others when you upgrade.

### Explore

Explore is a new page in the sidebar. It lists skills you can run once on
your own code, then schedule if you like the result. See
[Explore skills](docs/explore.md).

- Each card says what the skill does, who publishes it, and what it can
  change: a patch for your code, or the services it uses and whether it
  writes to them. Filter by what a skill is for, such as **Code review**, or
  by a product it works with, such as **Sentry** or **Django**.
- A skill's panel shows what you get, an excerpt from a run the SecondShift
  team did when there is one, what it can change, how often it is worth
  running, and the repository, pinned commit and license. Its address can be
  shared.
- **Try it on a repository** opens the task form for that skill on a
  repository you choose. If the skill needs a service that isn't connected,
  the button asks you to connect it first, and **Back to skill** returns you.
  Adding a repository on the way also brings you back.
- **Try from a link** runs any `SKILL.md` on GitHub once, without adding it
  to Explore.
- The list ships with SecondShift and is never fetched, so Explore works on
  installs without internet access. Every skill is pinned to a commit, and
  listed skills must be under MIT, Apache-2.0, BSD, ISC or CC-BY-4.0.
- After the first run, Overview points to Explore with **Try a skill**.

To suggest a skill, open a pull request that adds it to the catalog file, or
open an issue. See [suggest a skill](docs/explore.md#suggest-a-skill).

### Schedule a skill you tried

When a try succeeds, the run page asks whether to keep the skill running.
**Schedule it** opens a dialog that builds the job: its name, when it runs,
and where results go. The job pins the commit the run used.

- On a GitHub repository where an owner allows pull requests, **Open pull
  request** adds the job to `.secondshift.yaml` on the default branch as a
  draft pull request. The rest of the file stays as it was. A job with the
  same name is never overwritten, and asking twice opens one pull request.
- Anywhere else, **Copy** gives you the job to commit yourself.
- The job starts once it is merged and the repository syncs. An owner still
  approves any services it uses.

### Smaller changes

- The repository page shows the synced commit next to the branch, linked to
  GitHub, and when it last synced.
- Overview says a job **Needs connection** before it says it needs approval,
  and refreshes while a new repository syncs.
- The Overview card for coding agents says what they can do: check
  `.secondshift.yaml` before you push, start jobs and read run reports.
- A failed task scrolls its error into view.

### Fixes

- An interrupted model stream now ends with an error event, so an SDK no
  longer takes a partial answer as complete.
- Model usage and the run's token budget are recorded together. A failed
  write no longer leaves usage the budget didn't count.
- A backlog in one repository no longer holds back due tasks in others.
- A delivery retry that ended without saving an outcome is now marked
  failed, so it can be retried again. Before, it stayed **Retrying** for good.
- Adding a repository saves its first sync request with it, so a crash in
  between can't leave it with no jobs.
- A repository removed while it was syncing stays removed.
- The repository page refreshes its jobs when a sync finishes between two
  polls.
- Repository and job lists no longer load each job's skill text, and MCP
  `list_jobs` plans jobs without extra queries per job.
- Replacing a GitHub token checks it at once, so the Connections page no
  longer shows the old token's failure. Repositories whose sync failed sync
  again.
- A connection need shared by many jobs names the repositories that can't
  use it, and tells apart jobs with the same name.

## 0.1.0b13

### Upgrade from beta 12

- Rebuild the separate subscription agent image from this release and update
  `AGENT_IMAGE`. Its files moved from `secondshift/runner/agent_image` to
  `secondshift/agent/image`, and the runner now starts
  `secondshift.agent.image.agent`. A runner from this release cannot start an
  agent image built from beta 12. Build it with
  `dc run --rm --no-deps runner python -m secondshift.agent.build --tag secondshift-agent:production`,
  as in [subscription setup](docs/production-deployment.md#optional-subscription-agents).
  The image now installs its CLIs from a lockfile with checksums.
  Let subscription runs finish before upgrading.
- Subscription agents now reach the internet only through an egress proxy
  that allows their provider's hosts. On a server, the agent network becomes
  internal and Compose adds an `agent-proxy` service. Docker can't change an
  existing network, so remove it once with `dc down` before `dc up -d`. If
  `AGENT_SUBNET` isn't the default, set `AGENT_PROXY_ADDRESS` in `compose.env`
  to a free address inside it. `secondshift up` creates the internal
  `secondshift-agents` network and a `secondshift-agent-proxy-<gateway port>`
  container by itself. A runner that sets `SECONDSHIFT_AGENT_NETWORK=bridge` must remove
  it, because the runner refuses a network with a route out.
- `SECONDSHIFT_AGENT_RESOLV_CONF` is gone. Agents no longer look up names, so
  you can delete `agent-resolv.conf` from `RUNNER_ROOT`. A runner ignores the
  variable if it is still set.
- `secondshift up` builds the new agent image by itself. If it says it couldn't
  update the agent image and is using the last one built, subscription runs
  fail until a build succeeds.
- Sandbox images now come only from the runner's env, one per sandbox, as
  `SECONDSHIFT_SANDBOX_<NAME>`. `SECONDSHIFT_SANDBOX_DEFAULT` names the one
  jobs get when they name none. `SECONDSHIFT_RUNNER_IMAGE` is gone, and a
  runner that still has it refuses to start and says how to rename it.
  - On a server, add the defaults to an existing `runner.env` once, as in
    [production deployment](docs/production-deployment.md). To keep a custom
    image, name it `SECONDSHIFT_SANDBOX_<NAME>` and point
    `SECONDSHIFT_SANDBOX_DEFAULT` at that name.
  - A server now requires every sandbox image pinned by digest, the default
    included.
  - `secondshift up` adds the defaults to its `runner.env` by itself.
  - The web app, gateway and worker no longer read sandbox images. Delete
    `SECONDSHIFT_RUNNER_IMAGE` from their env files if you set it there.
- Each sandbox command now runs under `timeout`, so a command past its limit
  ends inside the sandbox and the agent can carry on. Every sandbox image
  needs a `timeout` command. Debian,
  Ubuntu and Alpine images have one. Without it, a command past its limit
  still stops the sandbox and ends the run.
- With PostgreSQL, the gateway now keeps a pool of database connections, up
  to `SECONDSHIFT_DB_POOL_MAX_SIZE` per process (default 20). The gateway and
  the runner ignore `SECONDSHIFT_DB_CONN_MAX_AGE_SECONDS`, and
  `SECONDSHIFT_RUNNER_DB_CONN_MAX_AGE_SECONDS` is gone. You can delete either
  from their env files.
- Sandboxes now allow 1024 processes, up from 256, and each command 300
  seconds, up from 120. Threads count as processes, and a project's full
  checks needed more. A server that set `SECONDSHIFT_RUNNER_PIDS_LIMIT` or
  `SECONDSHIFT_RUNNER_COMMAND_TIMEOUT_SECONDS` keeps its own values.
- Repository syncs now run in the worker. **Resync** and adding a repository
  return at once with `syncing: true`, and the page shows **Syncing…** until
  the worker finishes. A script that reads jobs right after either call should
  wait until `GET /api/repositories/{id}` shows `syncing: false`. The MCP
  `sync_repository` tool waits up to a minute and returns `syncing` if the
  sync is still running. Imports no longer need a longer web timeout.
- **Validate configuration** and `POST /api/repositories/{id}/validate` are
  gone. **Resync** runs the same check and applies the result. The
  repository's `validation` in `GET /api/repositories/{id}` shows what the
  last sync found.
- GitHub tools gain `search_issues`, `list_issues` and `issue_read`. The
  worker lists each GitHub and Sentry tools connection's tools again within an
  hour of starting, so jobs can request the new tools. To read issues, the
  GitHub App needs Issues read access, and a personal token needs Issues
  read. Filing issues needs read and write. Accept the App's new permission
  on each installation, or edit the token. Then run **Check access** on the
  GitHub connection.

### Review then fix

- Jobs can search, list and read issues in their own repository with
  `search_issues`, `list_issues` and `issue_read`. Search stays inside the
  job's repository, and sub-issues aren't read.
- A job that files issues and may call `search_issues` is told to look for an
  existing issue, open or closed, before proposing one.
- A new example, `examples/issue-fixer`, fixes one issue a maintainer labeled
  `fix-approved` per run and opens a draft pull request that closes it. It
  skips an issue that an open pull request already closes. It runs in the
  `python_node` sandbox, because its checks need Python and Node.
- SecondShift's own repository runs a monthly code review that files issues,
  and the issue fixer on weekdays.
- A draft pull request takes its title from the report's first `# ` heading,
  so a job that fixes a different issue each run gets a title for each. With
  attribution off, the branch is named after that title too. Reports without
  a heading keep the job's name.
- The agent is told which commit its sandbox holds, so reports name the
  repository's commit, not the sandbox's own.
- With **Mention SecondShift** on, draft commits name `secondshift-bot` as a
  co-author. GitHub then lists SecondShift among the repository's
  contributors once one merges. With it off, nothing names SecondShift.
- The fixer takes only fixes that are quick to review. It hands an issue back,
  with no pull request, when the fix needs a migration, changes more than
  about 80 lines or 3 files, changes concurrency or crash handling, or needs a
  design choice. Its report says why and suggests a plan.
- A job names the label that approves issues for it in `approved_issues`, with
  a `hand_back` label, so the skill doesn't name one. The agent can hand one
  approved issue back per run. SecondShift then comments on the issue with the
  agent's plan, removes the approval label and adds the `hand_back` label. It
  acts only on an open issue that still has the approval label. The run page
  shows **Handed back** and links the comment, with no skipped draft beside
  it. It needs **Allow issues** on the repository.
- A fixer draft opens with its risk, whether the checks passed, and where to
  look in the diff.
- Footers on drafts, issues and hand-backs link the run's page, or name it as
  "run 12" when the dashboard runs on localhost. They wrote "run #12", which
  GitHub linked to issue 12.
- Draft descriptions name files by their repository path. Links to sandbox
  paths, which led nowhere on GitHub, become plain paths.
- When CI waits for review, a draft's description says CI hasn't run on it.
- Jobs that propose issues start each one with how likely the problem is, what
  it costs, and how big the fix is.
- Close a fixer's draft and keep `fix-approved` to ask for another attempt.
  The fixer reads the closed draft's comments and reviews first and says what
  it does differently, so say there why you closed it. With no reason from a
  person, or after two closed drafts, it hands the issue back. The example
  now requests `pull_request_read`, which an owner approves once.

### Sandboxes

- A job picks a sandbox by name with `environment: <name>` in
  `.secondshift.yaml`. Jobs that name none get the default.
- New installs offer `python`, Docker's official `python:3.13-slim`, as the
  default, and `python_node`, with Python 3.13, Node 24, git and make, for
  jobs that run a project's full checks. Both are pinned by digest. Add a line
  to `runner.env` to offer another image, or remove one to stop offering it.
  A new release never changes the file. See
  [sandboxes](docs/runners.md#sandbox-images).
- Only the runner maps a name to an image. The web app and worker ask it which
  sandboxes exist, and a run sends just the name.
- Settings shows the default and each sandbox with its image and env var.
- A job that names a sandbox the runner doesn't offer can't be enabled or run.
  **Finish setup** on the repository and the job's page say so, and name the
  env var that adds it.
- When the runner's settings stop `secondshift up`, it now prints why, such as
  how to rename `SECONDSHIFT_RUNNER_IMAGE`. It used to say only "Couldn't
  prepare runner data".

### Fixes

- A command that ran past its limit stopped the whole sandbox and ended the
  run. Now only that command ends, and the agent gets a timed-out result.
- A new `SECONDSHIFT_RUN_CONCURRENCY` took effect only on the second worker
  restart. It now applies on the first.
- A Codex run whose login could no longer refresh its token failed with "The
  agent could not finish". It now says the sign-in expired and to reconnect
  the subscription. This lives in the agent image, which this release
  rebuilds anyway.
- The setup proxy closes a registry connection that sends nothing for 60
  seconds. A stalled download now fails setup in about a minute instead of
  hanging until the setup time limit. Change it with `--idle-seconds`.
- The gateway leaked a database connection for each request and held one for
  the length of every model stream. After many runs Postgres refused new
  clients. Connections now go back to the pool, and a stream holds none.
- A worker restarted during a run kept running next to the new one, and both
  ran the same run. The old worker now exits once it stops waiting. The run
  it was in fails with a clear reason and isn't run twice.
- A subscription run that failed for its login, such as an expired sign-in,
  now links to that login on **Models**.
- A schedule with a sixth field, or a date that never comes such as 31
  February, passed validation, but the scheduler can't run it. One such job
  stopped every job's schedule from syncing. Schedules now need exactly five
  fields and a next run. A stored job with a bad schedule is skipped with a
  warning, so the others still sync. `@daily` and similar names are refused.
- A job run saved by a process that stopped before queueing it stayed queued
  forever. The worker now queues it.
- Only 500 active runs were checked for an ended workflow, so a long backlog
  could hide older ones. Every active run is now checked.
- A notification retry that DBOS accepted went back to failed if closing the
  DBOS client failed, so a second retry could send it twice. It now stays
  retrying.
- A database error in a periodic task's enabled check stopped the worker's
  other periodic tasks. It's now logged, and the others carry on.
- After Postgres restarted, the worker kept its broken database connections
  and its steps failed until it restarted. It now replaces them before each
  step.
- A worker stopped while it was waiting on a lock, or in the middle of a git
  fetch, didn't exit. A second stop signal could deadlock it too. It then held
  the repository's mirror lock, and every later sync of that repository hung.
  The worker now stops at once.
- A local repository's page and settings fetched every linked skill on each
  request. With many linked skills a page took over 30 seconds to load. Now it
  reads only the branch head. Resuming a repository now checks what the last
  sync found instead of reading everything again.
- **Resync** and adding a repository ran the whole sync inside the web
  request. A sync with many linked skills took 40 seconds, held up other
  requests, and hung until the request timed out when another sync held the
  repository's lock. The worker now runs every sync, one at a time, and the
  page updates when it finishes.
- A sync asked GitHub about a linked skill's repository once per skill. It
  now asks once per repository, several at a time. A sync of 69 linked skills
  went from 36 seconds to 5.
- A GitHub repository whose first sync failed was removed again, with only
  an error message left. It now stays, and its page shows the problem, as a
  broken manifest already did.
- A cron tick already queued when a job's schedule was removed created a run
  and then failed. The worker later queued that run, so the job ran without a
  schedule. The tick now checks the schedule before creating anything.
- A worker that stopped right after skipping a cron tick, because the last
  run was still going, could run that tick anyway when it restarted, or
  record the skip twice. The restarted worker now finds the skip it already
  recorded.
- When an OpenAI model stopped at its output token limit, the gateway
  recorded no usage for that request. The run's token count and budget missed
  those tokens. The gateway now reads usage from incomplete responses too.
- Retrying a failed delivery failed on PostgreSQL with a database error. It
  now works.
- `secondshift up` said "Preparing the agent image. The first start takes a
  few minutes." on every restart. With an image already built, it now says
  "Checking the agent image."
- The Overview checklist marked "Choose what runs jobs" done once any model
  key or subscription was saved, even when none ran jobs. It now stays open
  until one is chosen.
- On Settings at tablet width, a long env var ran past its card and the page
  scrolled sideways. On a phone, card links such as "All jobs needing
  approval" wrapped beside the heading. Content no longer shifts sideways
  between short and long pages.
- The GitHub check said "Reaches all 2 repositories" and a job's spend said
  "across these 1 runs". They now say "both repositories" and "for this run".
- `secondshift --version` printed Django's version. It now prints
  SecondShift's.

## 0.1.0b12

This beta is the first on PyPI. Draft pull requests are now authored by the
account that publishes them, and each GitHub connection decides whether its
work names SecondShift. Setup is quieter, and `secondshift up` says which port
is taken.

### Install from PyPI

```bash
uv tool install --python 3.13 secondshift==0.1.0b12
secondshift up
```

The release workflow uploads the same tested wheel to PyPI with trusted
publishing, so no upload token is stored. The wheel stays on the GitHub release
too.

### Who GitHub work is from

- Draft pull request commits are authored by the account that pushes them. With
  the GitHub App that is the App's bot. With a personal access token it is the
  token's owner. Before, commits used a fixed `secondshift` noreply address,
  which GitHub credits to an unrelated account.
- The App's name comes from GitHub, not from
  `SECONDSHIFT_GITHUB_APP_SLUG`, so a renamed App keeps publishing.
- Each GitHub source connection has **Mention SecondShift** in its menu on
  **Connections**. It is on by default for the App and off for a personal
  token. When it is off, the branch is named after the job, and pull
  requests, issues and commits don't name SecondShift. See
  [Attribution](https://github.com/piotrekno1/second-shift/blob/main/docs/github-app.md#attribution).
- Existing token connections stop naming SecondShift until an owner turns the
  setting on.

### Setup

- While the Overview shows the setup checklist, the sidebar shows no notes.
  Afterwards Connections says "N to set up" for services never connected and
  "N failing" for broken ones.
- `secondshift up` checks the web, gateway and runner ports before it starts.
  When one is taken, it names the port and the setting that moves it. Before,
  it built everything and then said only that the runner stopped.
- In the model form, Enter picks the highlighted model. Before, it saved the
  form with no model chosen.

### Releases and security

- Each release, and a weekly schedule, deploys the published image with the
  production Compose file on a gVisor host and runs the full end-to-end test.
- GitHub Actions workflows are pinned by a lockfile and checked by zizmor.
- dnspython 2.9.2, opentelemetry-api 1.45.2 and Astro 7.4.7 clear four
  dependency advisories. None applied to how SecondShift uses them.

### Documentation

- The README and site lead with unattended jobs that never hold your service
  credentials, and say who SecondShift is for.
- [Alternatives](https://github.com/piotrekno1/second-shift/blob/main/docs/comparisons.md)
  compares SecondShift with GitHub Actions, Claude Code scheduled tasks and
  hosted agents in one table.
- [Agent subscriptions](https://github.com/piotrekno1/second-shift/blob/main/docs/agent-subscriptions.md#plan-terms)
  asks you to check your plan's terms and recommends an API key for team jobs
  in production.

## 0.1.0b11

This beta runs skills from other public GitHub repositories. You can try one
as a task, run a task again from its run page, and schedule a skill without
copying it into your repository. Runs can also say what access they were
missing. The dashboard has a calmer design and one page for adding
repositories.

### Skills from other repositories

![Trying a skill from GitHub: SecondShift pins it to a commit and shows what it asks for](https://raw.githubusercontent.com/piotrekno1/second-shift/pr-screenshots/release-0.1.0b11-try.png)

- New task has a **Skill from GitHub** tab. Paste a link to a `SKILL.md` in
  a public repository and press Check skill. SecondShift pins it to a commit
  and shows its description, size, text and the MCP tools it names, with
  whether this workspace has them. Nothing runs until you queue the task.
- A job can use a skill from another repository with `skill_source` in
  `.secondshift.yaml`. Name the repository and a branch, tag or commit. See
  [skills from another repository](docs/repository-configuration.md#skills-from-another-repository).
- The skill's folder is mounted read-only at `/skill`. It is fetched without
  credentials, pinned to a commit and checked by hash in the runner. Links in
  the skill's folder are refused. Commands still run without network, and the
  run still gets only the tools its plan allows.
- Coding agents can run these skills through the MCP `submit_task` tool.
- Operators can turn this off with `SECONDSHIFT_EXTERNAL_SKILLS_ENABLED=false`
  in web and worker.

### Run again and missing access

![A run page with Run again, Schedule this skill and the access the run asked for](https://raw.githubusercontent.com/piotrekno1/second-shift/pr-screenshots/release-0.1.0b11-run.png)

- A task's run page has **Run again**. It queues the same task with the same
  instructions, skill and tools. A branch, or a ref that no longer exists,
  resolves to its newest commit.
- **Schedule this skill** shows the `.secondshift.yaml` lines that turn a
  task's skill into a scheduled job.
- An agent can report access it needed and did not have. The run page lists
  it under "Access it asked for", and links to Connections. Nothing is
  granted by reporting it.

### Dashboard

- A calmer design with IBM Plex, quieter surfaces and the same row style in
  every list. A click on a row opens it, and buttons in the row do their own
  action.
- **Add repository** opens one page for GitHub and local folders. When GitHub
  refuses to list repositories, it says why and offers to reconnect.
- Jobs group under their repository, with Failing, Scheduled, Webhook, Manual
  and Removed filters. Schedules read like "Every 6 hours".
- The job page has the access review, so a reviewer approves it there. Run
  is disabled when an approved connection has expired or was disconnected.
- The Connections page splits GitHub into repository access and job tools.
- The Overview runs chart counts this week, with last week as gray totals.

### Fixes

- A job run's tool calls and notifications now check its connection the way
  ad hoc runs do. The connection must still be connected, and match the
  capability the run was planned with. Before, an expired connection or one
  whose binding changed after planning was still used.
- An API key or token past its expiry no longer approves a capability
  automatically or passes a run's access check. Before, only the dashboard
  and planning treated it as expired.
- An MCP sign-in now checks the person's role again when it finishes. Before,
  a person demoted during the sign-in could still add the connection.
- Errors from a local repository no longer include Git's own output, which
  could name folders on the server.
- A subscription agent that times out or runs out of budget now records the
  same failure as the built-in agent. Before, it showed as a general failure.
- `secondshift up` can start again right after it stops. Before, it could
  report the port as in use for about a minute.
- `secondshift up` now passes `SECONDSHIFT_AGENT_RESOLV_CONF` to the runner.
  Before, the local runner ignored it.
- A job removed from `.secondshift.yaml` no longer counts as ready to enable
  on its repository page. Before, "Enable jobs" tried to switch it on and
  failed.
- Overview's "Needs approval" list now shows the same jobs as the Jobs page
  filter and the sidebar count. Before, it also listed jobs whose access was
  denied.

### Upgrade from beta 10

Keep your data, private environment files and encryption keys. Install the new
wheel or pin `ghcr.io/piotrekno1/second-shift:0.1.0b11`, then follow the normal
[upgrade procedure](docs/production-deployment.md#update-and-back-up). Wait for
container publishing to finish before pulling the image. Beta releases do not
advance the stable `latest` tag.

- Let queued and running runs finish before upgrading. This release drops the
  code that let runs started by an older version finish after the upgrade.
- Upgrade the runner together with web, worker and gateway. The runner checks
  the new skill hash, so an old runner and a new control plane do not mix.
- With S3 storage and subscription agents, set `ARTIFACT_READ_ACCESS_KEY_ID`
  and `ARTIFACT_READ_SECRET_ACCESS_KEY` to a key that may only read. The
  gateway no longer falls back to the read/write key. Without it, a
  subscription agent cannot read the webhook payload that started its run.
- Rebuild the separate subscription agent image from this release and update
  `AGENT_IMAGE`. It reports timeouts and budget stops the new way. Keep the
  old image until active runs finish. See
  [subscription setup](docs/production-deployment.md#optional-subscription-agents).
- A runner started as root now runs command sandboxes as user 10001, like
  agent containers, unless `SECONDSHIFT_RUNNER_SANDBOX_UID` and `_GID` say
  otherwise. Before, its command sandboxes ran as root.
- A task submitted before the upgrade cannot be retried with the same
  idempotency key. The retry is refused as a different submission. Submit it
  with a new key instead.

Migrations run as part of the upgrade procedure. They:

- copy what older OAuth connections asked for into their saved sign-in
  details, and remove the unused secrets table.
- rewrite the execution plan of every earlier run in the current shape.
  Limits that older plans did not record take the server's current defaults.
- give every run a task in its repository. Tasks no longer copy the commit,
  inputs or time of their first run. Each run keeps its own.
- record why each earlier failed run failed, read from its summary.

For older alpha installations, follow the
[beta 1 upgrade instructions](#010b1). Fresh databases are still required.

### Validation scope

Automated tests use stand-ins for external services. Before this release, the
production end-to-end test deployed beta 10 on PostgreSQL with gVisor, upgraded
it to this release, then checked runs, a subscription agent's payload and
workspace tools, a restart and a restore. Skills from other repositories were
checked against a real public GitHub repository with a local model. Real
subscription logins, provider access, public HTTPS and production storage
permissions require checks on the target deployment.

## 0.1.0b10

This beta lets runs start sub-agents and gives long jobs room to work. Jobs can
read files their earlier runs saved. Several run, delivery and connection
states are now reported more accurately.

### Sub-agents and long jobs

- A job can set `subagents: N`. Its agent can then hand a task to a fresh
  sub-agent and get a report back. Sub-agents use the run's approved tools and
  nothing more. They cannot start their own sub-agents, and their usage counts
  toward the run's limits. This works for the built-in agent and Claude Code
  subscription runs. Codex runs still start none. The server caps the number
  with `SECONDSHIFT_RUN_SUBAGENTS_MAX` (default 5). See
  [sub-agents](docs/repository-configuration.md#sub-agents).
- A job with `history: N` now also gets the files its last N successful runs
  saved. They are mounted read-only at `/history/<run id>/`, so a job can keep
  state such as a findings file between runs.
- Owners can raise one job's limits further without a server change. The
  defaults do not change. The new maximums are 2 hours, 200 turns, 500 tool
  calls and 20 million tokens. Operators can lower them with the `_CEILING`
  variables. See [run limits](docs/server-configuration.md#run-limits).
- Cached input counts as a tenth of a token toward a run's token budget. Runs
  still report every token as the provider reported it, so cost is unchanged.
- Each run's prompt states its limits and start time, so the agent can plan
  its work.
- Claude Code runs check the token budget as each reply arrives, instead of
  only at the end.
- A new weekly security audit example verifies its findings with sub-agents.

### Runs and deliveries

- Run status changes go through one set of rules. A run canceled mid-run can no
  longer be marked succeeded.
- A scheduled run whose access was lost fails at start with "The run could not
  start", instead of a sandbox error after a checkout.
- A job removed from `.secondshift.yaml` shows as removed and cannot be started
  by Run now, the API or a webhook. Adding it back clears the mark, and the job
  stays off until someone turns it on.
- A job's next run is recomputed when its schedule changes or it is turned back
  on.
- A delivery that failed and is about to be sent again shows as Retrying, with
  the reason from the last attempt.
- A webhook that arrives while the run queue is unavailable gets 503 with
  `Retry-After: 60`. The failed attempt does not count toward the hourly cap.
- When a custom MCP tool rejects a call, the model sees the tool's reason, with
  the connection token masked.
- A subscription run whose agent sandbox stopped says so, instead of asking you
  to check the login.

### Connections and dashboard

- An expired GitHub personal access token shows as expired everywhere,
  including the Overview count of connections to fix.
- Disconnecting or reconnecting an agent login works while the runner is down.
  SecondShift retries removing the runner's cached copy every minute, and the
  Models page shows when a copy is still held.
- GitHub and local repositories report sync state with the same rules.
- Repository pause controls are easier to find, and job schedule actions are
  clearer.
- Overview spend and the runs list are faster with long usage history.

### Upgrade from beta 9

Keep your data, private environment files and encryption keys. Install the new
wheel or pin `ghcr.io/piotrekno1/second-shift:0.1.0b10`, then follow the normal
[upgrade procedure](docs/production-deployment.md#update-and-back-up). This release
adds database migrations, which run as part of that procedure. Wait for
container publishing to finish before pulling the image. Beta releases do not
advance the stable `latest` tag.

Rebuild the separate subscription agent image from this release and update
`AGENT_IMAGE` to use it. The image adds the Claude Code sub-agent hook and the
new budget rules. Keep the old image until active runs finish. The application
release does not publish this image. See
[subscription setup](docs/production-deployment.md#optional-subscription-agents).

Installations that set the `_CEILING` variables explicitly keep those values.
Remove them if you want the new maximums.

For older alpha installations, follow the
[beta 1 upgrade instructions](#010b1); fresh databases are still required.

### Validation scope

Automated tests use stand-ins for external services. Real subscription logins,
provider access, public HTTPS and production storage permissions require checks
on the target deployment. The release workflow builds and checks the wheel,
runs an installed-wheel smoke test, then publishes the prerelease and container.

## 0.1.0b9

This beta simplifies first-run setup and fixes workspace tools in subscription
runs. It also raises the default tool-call budget and improves dashboard
navigation.

### Setup and dashboard

- Overview shows the setup checklist until the first run. The first-run step has
  one instruction and one button; a coding agent is available as optional help
  during setup and from the account menu afterwards.
- People without owner access can see who can finish the model and GitHub setup
  steps. GitHub App and personal access token instructions explain which option
  to choose and what permissions are needed.
- API token creation opens with its explanation and confirmation. The account
  menu groups token management with the optional coding-agent setup.
- Sidebar notes explain Jobs and Models, and an empty Jobs page no longer shows
  a model warning. Run activity is compact, with a separate link for each run.
- Job and run detail pages keep wide content within their grids.

### Run fixes and limits

- Subscription runs can use workspace tools through the gateway. Codex waits
  for the tool broker to start and fails if it cannot connect, rather than
  continuing without tools.
- The default tool-call limit rises from 64 to 150. Owners can raise it to 200
  without changing server configuration. Existing workspace and job overrides
  still apply. Calls to connected services count towards this limit alongside
  file reads, searches and commands.
- Reporting timestamps use UTC with whole seconds, so services such as Grafana
  can accept timestamps copied into tool arguments.

### Upgrade from beta 8

Keep your data, private environment files and encryption keys. Install the new
wheel or pin `ghcr.io/piotrekno1/second-shift:0.1.0b9`, then follow the normal
[upgrade procedure](docs/production-deployment.md#update-and-back-up). This release adds
no database migrations. Wait for container publishing to finish before pulling
the image. Beta releases do not advance the stable `latest` tag.

**Subscription installations need a configuration update.** Copy
`SECONDSHIFT_RUNNER_SERVICE_URL` and `SECONDSHIFT_RUNNER_SERVICE_TOKEN` from
`worker.env` into `gateway.env`, retaining their existing values. These lines
were absent from gateway files generated by beta 8 and earlier. Recreate the
gateway with `dc up -d` after updating its environment. See
[subscription setup](docs/production-deployment.md#optional-subscription-agents)
for the commands. Without these settings, workspace tool calls fail with
"The approved tool could not complete."

Rebuild the separate subscription agent image from this release and update
`AGENT_IMAGE` to use it. Keep the old image until active runs finish. The
application release does not publish this image. Verify a subscription run that
reads a repository file and, if used, a webhook run that calls `trigger_payload`.
Existing installations with explicit tool-call defaults or ceilings keep those
values; update them if you want the new budgets.

For older alpha installations, follow the
[beta 1 upgrade instructions](#010b1); fresh databases are still required.

### Validation scope

Automated tests use stand-ins for external services. Real subscription logins,
provider access, public HTTPS and production storage permissions require checks
on the target deployment. The release workflow builds and checks the wheel,
runs an installed-wheel smoke test, then publishes the prerelease and container.

## 0.1.0b8

This beta can run jobs through a Claude Code or Codex subscription instead of
an API key. It adds one-off tasks, keeps the files a run saves, and can open
draft pull requests and GitHub issues. GitHub access now works with a
fine-grained personal access token, and new workspaces get a setup checklist.

### Claude Code and Codex subscriptions

- **Run jobs with a subscription.** Owners save a Claude Code or Codex login
  on **Models**. The CLI runs in a locked-down container with no shell, web
  search or other built-in tools. It reaches only the run's approved tools,
  through a run-scoped MCP endpoint (#177 to #182).
- **On by default in `secondshift up`.** The first start builds the agent image
  and takes a few minutes. Later starts use Docker's build cache.
  `secondshift up --no-agents` starts without subscriptions (#183, #184).
- **Run limit per login.** An owner can cap how many runs a login makes in a
  rolling 24 hours, so overnight jobs don't use up the day's allowance (#187).
- **Login checks.** A login is checked when it is saved. A run that fails with
  an expired sign-in checks the login again. Only a refused sign-in stops
  runs. A used-up allowance or a timeout does not (#196, #197).
- **Token usage.** Run lists and details show the usage the CLI reports. There
  is no dollar cost for subscription runs (#192).

Logins are encrypted at rest and never returned by the API. The login reaches
the runner sealed to its key, and never appears in container arguments,
environment variables or logs. See the
[agent subscriptions guide](https://github.com/piotrekno1/second-shift/blob/main/docs/agent-subscriptions.md).

### Models page

- **One place for what runs jobs.** API keys and subscription logins share the
  new **Models** page. The one in use is marked **Runs jobs**. Others offer
  **Use for jobs** or say why they can't (#190, #191).
- **Nothing changes on its own.** A new key or login is chosen only when
  nothing chosen can run jobs. A broken choice is never swapped for another
  key or login, so billing never moves without an owner (#179, #190).
- **Connections** now lists only what jobs ask for by name. **Settings** loses
  its "Run jobs with" panel.
- **Clearer refusals.** Run now and Enable say what is wrong, such as "The
  default model provider Anthropic has no model selected." Before, they always
  showed one fixed message. A provider with no model, or one that failed its
  last check, no longer starts runs that would fail (#175, #176).
- **Warnings cover every case.** The page warning now shows when nothing is
  set up yet, when a key is broken, and when a login is disconnected or at its
  run limit (#189).

### One-off tasks

- **New task.** On a repository page, write instructions or pick a committed
  skill. The task runs once on a pinned commit, without a saved job. The MCP
  server offers the same as `submit_task` (#193 to #195).
- **Queue and delay.** Tasks wait their turn, one at a time per repository. An
  optional start time delays a task without holding a worker. Queued tasks can
  be canceled from the dashboard, the API or MCP (#198).
- **Tasks guide.** A new guide covers written tasks, skills, tools, delivery,
  queue timing and MCP examples. The New task dialog links to it (#199).

`SECONDSHIFT_TASK_QUEUE_LIMIT` caps unfinished tasks per repository. The
default is 100. See the
[environment variables](https://github.com/piotrekno1/second-shift/blob/main/docs/environment-variables.md)
for the other queue settings.

### What a run leaves behind

- **Delivery records and retry.** The run page lists each notification with
  its status. A failed one can be retried. The stored report is sent again and
  the agent does not run again (#201).
- **Saved files.** The agent can save files in `/outputs`, such as CSV, JSON
  or images. The run page lists them for download. Notifications name them
  with their sizes, never their content (#202, #204).
- **Draft pull requests.** An owner can let a GitHub repository take draft
  pull requests. Then a task can ask for one, and a job can set
  `open_pull_request: true` in `.secondshift.yaml`. After the sandbox stops, the
  worker pushes `secondshift/run-<id>` and opens a draft. The commit carries
  `[skip ci]` unless the owner allows CI. A failed publish can be retried
  without running the agent again (#205 to #207, #209).
- **GitHub issues.** A job can set `open_issues` to file what it finds as
  issues, once an owner turns on **Issues** for the repository. The agent only
  proposes a title and a body. SecondShift opens them after the run, with a
  token limited to that repository's issues. It skips a title that is already
  open, and stops at the job's `max`, up to 10 per run (#218, #219).
- **Links to saved files.** Report links like `/outputs/report.csv` now
  download the file, on the run page and in webhook text (#214).
- **Why nothing opened.** The job page and webhook text say why no draft
  opened, for example because the repository is local. Local repositories
  keep changes as a download (#212).

Only runs that open a draft pull request keep a patch of their changes.
The model never gets GitHub write access for drafts or issues.
SecondShift never asks for GitHub's `workflows` permission, so changes to
workflow files are refused by GitHub.

### GitHub

- **Personal access tokens.** A fine-grained token now works everywhere the
  GitHub App does: import, sync, autosync, draft pull requests and GitHub MCP.
  Connect one on **Repositories**. Its expiry is read from GitHub and shown on
  Connections (#210).
- **GitHub tools use the repository's connection.** No separate token is
  stored for GitHub MCP. Each call gets a token for one repository (#210).
- **No GitHub App needed.** A server can use personal access tokens only, with
  no App settings or callback. The deployment guide covers it (#216).
- **Check access.** Each GitHub connection can check what sync, GitHub tools
  and draft pull requests can do. Each gap links to the GitHub page that fixes
  it. The worker checks once a day, and when a sync fails (#211).
- **One GitHub card.** Repository access, GitHub tools and sign-in show as one
  card on Connections (#211).

### Setup and local use

- **Setup checklist.** Until a job is on a schedule, Overview lists three
  steps: add your code, choose what runs jobs, turn on your first job. It
  shows only the current step's actions (#211, #212).
- **Connect your agent.** A new dialog in the account menu, on an empty
  Overview and on API tokens creates a token and shows the MCP setup for
  Claude Code, Codex, Cursor and other clients (#217).
- **Tool argument mistakes no longer fail runs.** When a tool refuses the
  model's arguments, the model gets the reason and can try again. The run gets
  a warning (#213).
- **Repositories without a valid `.secondshift.yaml`.** Import no longer
  fails. The repository is saved with no jobs, and its page says what to fix.
  Autosync picks up the first valid config on its own (#188).
- **Quieter `secondshift up`.** Service logs go to rotating files in the data
  folder. New commands: `secondshift logs` and `secondshift status`.
  `--debug` prints logs in the terminal. A second instance on the same data is
  refused (#185, #186).
- **Separate workflow database for SQLite.** Durable workflows now use
  `workflows.sqlite3` in the data folder. Sharing one SQLite file could
  deadlock when a run was queued. PostgreSQL installs are unchanged (#208).

### Upgrade compatibility

From beta 7, keep your existing data, private configuration and encryption
keys. Install the new wheel or update the pinned container image to
`ghcr.io/piotrekno1/second-shift:0.1.0b8`. Then run the normal migration
commands. Upgrade the web app and workers together.

This release adds migrations. They copy each workspace's default model key to
the new choice of what runs jobs, and record a task for each past run. No
reset is needed.

**SQLite installs, including `secondshift up`:** to keep queued runs and their
workflow history, stop SecondShift and copy the database before you start the
new version. Skip this if `workflows.sqlite3` already exists.

```bash
cd ~/.secondshift && sqlite3 secondshift.sqlite3 ".backup workflows.sqlite3"
```

Without the copy, past runs and reports stay. Only workflows that were queued
or running at shutdown are lost. If you set `SECONDSHIFT_WORKFLOW_DATABASE_URL`,
it is used as before. It must point to a different file from the application
database.

**GitHub App permissions.** Sync still needs only **Contents: Read-only**. For
new features, add these permissions in the App settings, then accept them on
each installation:

- GitHub tools: **Pull requests**, **Actions** and **Commit statuses:
  Read-only**.
- Draft pull requests: **Contents** and **Pull requests: Read and write**.
- Issues: **Issues: Read and write**.

Personal access tokens need the same permissions for the same features.

Until then, those features fail with a message that names the missing
permission. **Check access** on Connections shows what is missing. See
[GitHub repository access](https://github.com/piotrekno1/second-shift/blob/main/docs/github-app.md).

**Production Compose.** Keep your private env files and don't rerun the
environment generator. Model API jobs need no other change.

- **Subscriptions are opt-in.** Build the agent image from the same checkout,
  set `AGENT_IMAGE` in `compose.env` to its `sha256:` ID, and create the
  agent DNS file. The release does not publish this image. See
  [optional subscription agents](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md#optional-subscription-agents).
- **The gateway now reads artifacts.** It needs them for webhook payloads in
  subscription runs. With S3, set `ARTIFACT_READ_ACCESS_KEY_ID` and
  `ARTIFACT_READ_SECRET_ACCESS_KEY` to a read-only credential. If you don't,
  the gateway reuses the read and write credential.
- **Local artifact storage.** `ARTIFACT_STORAGE=filesystem` stores artifacts
  on a Compose volume instead of S3. Changing the backend does not move
  existing artifacts.
- **Backups.** The runner archive can now hold subscription logins, so the
  backup commands store it with the secret backups. Restore still finds
  archives in the old place.

**From older alpha builds, fresh databases are still required.** Follow the
[beta 1 upgrade instructions](#010b1).

### Limitations

The tests use stand-ins for GitHub, the model provider and S3. Subscription
runs were tested end to end with the real Claude Code CLI and a fake login,
not a working subscription. The production setup was tested under gVisor with
a test agent, not a real provider login. Draft pull requests were tested with
real git and a mocked GitHub API. Opening issues has not been tested against
GitHub. Real GitHub.com
and model providers, public HTTPS certificates, and production S3 permissions
still need checking on your own deployment. See the
[deployment guide](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md).

## 0.1.0b7

This beta fixes MCP sign-in for servers like Grafana Cloud and Wildedge. Links
people share, such as invites and sign-in links, no longer sit under `/-/`.
GitHub sign-in only shows when it is set up.

### MCP connections

- **Extra OAuth scopes.** Some servers grant more scopes than SecondShift asks
  for. Grafana Cloud adds `mcp:*` scopes even after read-only consent. Before,
  sign-in refused the grant and saved nothing. Now a grant is accepted when it
  has every scope SecondShift asked for. The connection shows a "Connected with
  additional permissions" warning that lists the extras. The stored token keeps
  all granted permissions. A grant that is missing a required scope is still
  refused (#173).
- **Refresh and reconnect.** A token refresh updates the granted scopes and
  the warning. If a refresh loses a required scope, the connection expires.
  Reconnecting asks for the original scopes, not the extras.
- **Local schema references.** Tool input schemas may now use `$ref` to
  definitions in the same schema, such as a nullable pagination cursor.
  Before, sign-in failed with "MCP schema references are not supported."
  External, missing and cyclic references are still refused. References are
  checked without network access, within depth and size limits (#172).

### New URLs

Only admin and health stay under `/-/` (#169).

| Before | After |
|---|---|
| `/-/invite/<token>/` | `/invite/<token>/` |
| `/-/sign-in/<token>/` | `/sign-in/<token>/` |
| `/-/github/connect/` | `/github/connect/` |
| `/-/github/callback/` | `/github/callback/` |

The old paths don't redirect. Invite and sign-in links made before the upgrade
stop working. Create new ones.

### GitHub sign-in

- The sign-in page shows GitHub only when `GITHUB_CLIENT_ID` and
  `GITHUB_CLIENT_SECRET` are both set. Before, the button showed on every
  install and led to a GitHub error page (#170).
- The button reads "Continue with GitHub" and shows the GitHub logo (#171).

### Upgrade compatibility

From beta 6, keep your existing data, private configuration and encryption
keys. Install the new wheel or update the pinned container image to
`ghcr.io/piotrekno1/second-shift:0.1.0b7`. Then run the normal migration
commands. This release adds no migrations.

**Update your GitHub App callback URL.** In the App settings on GitHub, change
it to `https://secondshift.example.com/github/callback/`, using your hostname.
For local development, use `http://localhost:5173/github/callback/`. Until you
do, connecting GitHub fails with a redirect URL error.

Existing MCP OAuth connections keep working. Their current scopes become the
required scopes until their next refresh or sign-in.

**From older alpha builds, fresh databases are still required.** Follow the
[beta 1 upgrade instructions](#010b1).

### Limitations

The tests use stand-ins for GitHub, the model provider and S3. The Grafana
Cloud scope warning was checked with a sample token grant, not a live
sign-in. Real GitHub.com and model providers, public HTTPS certificates, and
production S3 permissions still need checking on your own deployment. See the
[deployment guide](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md).

## 0.1.0b6

This beta lets a webhook start a job, for example when an alert fires. The run
can read the request body. Repeated and resolved alerts don't start new runs.
A Grafana recipe and a sample alert-triage skill show the whole setup.

### Webhook triggers

A job with `triggers: [webhook]` gets its own URL and secret on the job page.
The configuration never holds the URL or the secret (#158).

- A request passes with `Authorization: <scheme> <secret>`, or with an
  HMAC-SHA256 signature in `X-SecondShift-Signature`. With
  `X-SecondShift-Timestamp`, the signature covers the timestamp too, and old
  requests are refused.
- The secret is shown once, when the trigger is turned on or rotated.
- A refused request gets a reason, such as wrong credentials, a job that isn't
  ready, or a run still going. The job page lists recent requests.
- A job runs one at a time. Run now and triggers refuse while a run is active.
  A scheduled tick is skipped and noted on the active run.
- Each run shows what started it: schedule, manual or webhook.
- Owners and admins manage triggers. Members can see them.

See [Webhook triggers](https://github.com/piotrekno1/second-shift/blob/main/docs/repository-configuration.md#webhook-triggers).

### The request body reaches the run

A webhook run can read the request body with the `trigger_payload` tool. The
body is marked as untrusted data, like other tool results. The first 64 KiB is
stored with the run and shown on the Input tab. Senders should not put secrets
in it (#159).

### Fewer runs from noisy alerts

An optional `webhook` block in the job decides which requests to ignore (#160).

```yaml
webhook:
  skip_when:
    status: resolved
  repeat_key: groupKey
  repeat_window: 2h
```

- `skip_when` ignores a request when every listed field matches.
- `repeat_key` names the field that identifies an event. A repeat is ignored
  while its run is active, and for `repeat_window` after it ends.
- Ignored requests get 200, so senders don't retry them.
- Each trigger starts at most 10 runs an hour. Owners and admins can change
  this per trigger, up to a server ceiling.

### Included

- **Missing optional bindings.** The run prompt lists the optional bindings a
  run doesn't have, and why: not connected, waiting for approval, denied or
  not available. A report can tell a missing source from one that found
  nothing (#157).
- **Grafana recipe.** How to run `mcp-grafana` read-only, connect it, and point
  a Grafana contact point at a job. See
  [Example: Grafana](https://github.com/piotrekno1/second-shift/blob/main/docs/connections.md#example-grafana) (#161).
- **Alert-triage sample.** A skill that reads the alert, checks metrics, logs
  and errors around its start, and reports a likely cause. It was tested end
  to end with Grafana, Loki and Prometheus. See
  [examples/alert-triage](https://github.com/piotrekno1/second-shift/tree/main/examples/alert-triage) (#162).

### New settings

- `SECONDSHIFT_TRIGGER_MAX_RUNS_PER_HOUR` is the default hourly run limit for
  each trigger. Default 10.
- `SECONDSHIFT_TRIGGER_MAX_RUNS_PER_HOUR_CEILING` is the highest limit an owner
  can choose. Default 60.

A Grafana or other sender running in Docker may reach SecondShift at a host
name like `host.docker.internal`. Add it to `SECONDSHIFT_ALLOWED_HOSTS`.

### Upgrade compatibility

From beta 5, keep your existing data, private configuration and encryption
keys. Install the new wheel or update the pinned container image to
`ghcr.io/piotrekno1/second-shift:0.1.0b6`. Then run the normal migration
commands. This release adds five migrations:
`jobs.0005_job_triggers`, `jobs.0006_job_webhook`,
`runs.0002_run_started_by`, `triggers.0001_initial` and
`triggers.0002_ignored_events_and_hourly_limit`. They add a new app's tables
and columns with defaults. Existing jobs have no triggers, and their
configuration hashes don't change. Runs from before the upgrade don't record
what started them.

**From older alpha builds, fresh databases are still required.** Follow the
[beta 1 upgrade instructions](#010b1).

### Limitations

The tests use stand-ins for GitHub, the model provider and S3. Real GitHub.com
and model providers, public HTTPS certificates, and production S3 permissions
still need checking on your own deployment. See the
[deployment guide](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md).

## 0.1.0b5

This beta makes merging `.secondshift.yaml` enough to approve a job, when an
owner allows it. Owners can also limit the arguments a tool is called with.
The docs explain how to connect vendors' MCP servers, and the dashboard links
to the docs.

### Approval at merge

Each MCP, API and webhook connection has **Require approval for each job**.
When it is off, a job that asks only for tools allowed on the connection is
ready without an owner. The review of `.secondshift.yaml` is the approval
(#141).

- New connections start with approval off. Existing connections keep
  requiring approval after the upgrade.
- A request for a tool outside the connection's allowed list still waits for
  an owner. An owner's approval or denial is never overridden.
- Turning approval back on keeps existing grants. New and changed requests
  wait again.
- Only owners can change the setting.

Protect `.secondshift.yaml` with a CODEOWNERS entry if you turn approval off.
See [Who grants what](https://github.com/piotrekno1/second-shift/blob/main/docs/security-model.md#who-grants-what).

### Tool restrictions

In the access review, owners can limit how a job calls an approved MCP or API
tool. A rule applies to one top-level argument (#143).

- **Fixed:** the broker always sends this value. The model never sees the
  argument.
- **Allowed values:** the model must pick one of these.
- **Maximum:** a number can't go above this.
- **Forbidden:** the model may not send the argument.

The broker checks the rules before a call leaves SecondShift. A blocked call
fails the run under **Tool restriction**. If a connection's tools change and a
rule no longer fits, the job is blocked until an owner fixes it. Repository
configuration cannot set rules. See
[Securing MCP and API calls](https://github.com/piotrekno1/second-shift/blob/main/docs/security-model.md#securing-mcp-and-api-calls).

### Included

- **Vendor MCP servers.** A new guide shows how to connect an official MCP
  server, with a tested Linear example and notes on Atlassian, Datadog and
  Notion. See [Vendor MCP servers](https://github.com/piotrekno1/second-shift/blob/main/docs/connections.md) (#145).
- **Docs links.** The account menu links to the docs. The access review and
  credential forms link to the security model (#146).
- **One HTTP client.** The backend uses `httpx` for every call. Runner errors
  now say whether the runner could not be reached or did not answer in time
  (#144).
- **Docs site.** The docs and a landing page are at
  [second-shift.app](https://second-shift.app) (#119).

### Upgrade compatibility

From beta 4, keep your existing data, private configuration and encryption
keys. Install the new wheel or update the pinned container image to
`ghcr.io/piotrekno1/second-shift:0.1.0b5`. Then run the normal migration
commands. This release adds three migrations:
`connections.0003_require_approval`,
`connections.0004_new_connections_skip_approval` and
`jobs.0004_jobgrant_tool_rules`. They add columns with defaults. Existing
connections keep requiring approval, and existing grants have no tool
restrictions.

**From older alpha builds, fresh databases are still required.** Follow the
[beta 1 upgrade instructions](#010b1).

### Limitations

The tests use stand-ins for GitHub, the model provider and S3. Real GitHub.com
and model providers, public HTTPS certificates, and production S3 permissions
still need checking on your own deployment. See the
[deployment guide](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md).

## 0.1.0b4

This beta adds an MCP server, so coding agents can read jobs, runs and reports,
start approved jobs and check a `.secondshift.yaml` before it is committed. It
also changes how runs get their files. The runner no longer stores
repositories. It also shows a job's skill before you run it, and shows what a
webhook will receive.

### MCP server and API tokens

SecondShift serves an MCP server at `/mcp` over Streamable HTTP. Clients
authenticate with an API token. Create one from the account menu under
**API tokens**. The page gives a ready setup command for Claude Code.

- A token belongs to one person and works in one workspace.
- `read` tokens can use every read and manifest tool. `run` tokens can also
  start runs and sync repositories. Only admins and owners can create `run`
  tokens.
- Access is checked against the creator's current role on every request.
- Owner actions are never available to a token. These include approvals,
  connections, secrets, model providers, limits and members.
- Only a hash of each token is stored. Tokens start with `ss_` so secret
  scanners can find leaked ones.

See the [MCP guide](https://github.com/piotrekno1/second-shift/blob/main/docs/mcp.md) (#97, #99, #100, #102 to #106).

### Runs get a snapshot of their commit

Each sync used to send the runner the branch's full history, and the runner
never removed any of it. Its disk grew with every sync. Now the control plane
builds a snapshot of the run's commit and uploads it when the run starts. The
runner deletes it an hour after its last use (#116).

- Web and worker keep a Git mirror of each repository and a cache of
  snapshots. Both are caches. A missing commit is fetched from GitHub again.
- `SECONDSHIFT_SOURCE_CACHE_MAX_BYTES` limits the snapshot cache. The default
  is 2 GiB. `SECONDSHIFT_SOURCE_CACHE_ROOT` moves it.
- A repository's `.gitattributes` can no longer hide or change files in a run.
- A rerun of a commit that a force push removed from GitHub can fail once the
  cache no longer has it.

### Included

- **Skill preview.** The job page shows the skill from the synced commit as
  Markdown or raw text, with a link to the file on GitHub. The access review
  links to it. Jobs synced before this release show the skill after their
  next sync (#108).
- **Webhook preview.** The webhook form shows a sample of what gets sent and
  what never is. The Connections page shows each webhook's last delivery and
  says what is wrong and where to fix it (#109).
- **One run at a time.** Run now refuses while the job already has a queued or
  running run, and opens that run instead. Scheduled runs are unchanged (#101).
- **Shared cache.** Sign-in rate limits were counted per process and reset on
  restart. The cache is now a table in the application database by default.
  Set `SECONDSHIFT_CACHE_URL` to use Redis instead. Production refuses
  per-process caches (#98).
- **Plainer words.** The dashboard says "binding" everywhere, the same as the
  `binding:` key in `.secondshift.yaml` (#107).
- **Faster streaming.** Model responses with very long events no longer slow
  down the gateway. A benchmark suite guards these paths (#114).

### Upgrade compatibility

From beta 3, keep your existing data, private configuration and encryption
keys. Install the new wheel or update the pinned container image to
`ghcr.io/piotrekno1/second-shift:0.1.0b4`. Then run the normal migration
commands. This release adds four migrations: `jobs.0003_job_skill_text`,
`mcp_server.0001_initial`, `workspaces.0002_api_token` and
`runner.0002_session_source_sha256`. They add new tables and columns with defaults,
so existing data is unchanged. Migrating also creates the cache table.

The runner no longer reads `SECONDSHIFT_RUNNER_REPOSITORY_ROOT`. Remove it
from your configuration if you set it. After upgrading, you can delete
`RUNNER_ROOT/repositories` to free its disk. Nothing deletes it for you.

The production end-to-end test deployed beta 3, upgraded it to this release,
then restarted, backed up and restored it onto a wiped server. The release
smoke test now also uses the MCP server with read and run tokens.

**From older alpha builds, fresh databases are still required.** Follow the
[beta 1 upgrade instructions](#010b1).

### Limitations

The tests use stand-ins for GitHub, the model provider and S3. Real GitHub.com
and model providers, public HTTPS certificates, and production S3 permissions
still need checking on your own deployment. See the
[deployment guide](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md).

## 0.1.0b3

This beta redesigns the dashboard, lets a job read its own earlier reports, and
fixes a security issue with outbound requests. It also tightens sandbox memory
limits.

### Security update

Outbound requests now refuse link-local addresses (`169.254.0.0/16` and
`fe80::/10`), including the cloud metadata address. This holds even when local
addresses are allowed. Numeric forms such as decimal, hex, short IPv4 and
IPv4-mapped IPv6 are refused too, as are host names that resolve to a
link-local address. The check runs when a connection is saved and again when it
connects (#77). Upgrade beta 2 installations, especially on cloud hosts.

### Sandbox memory

The sandbox memory limit was too loose. Docker allowed a sandbox to swap as much
again as its memory limit, so a `2g` sandbox could use 4 GiB. Swap is now off.
When a sandbox runs out of memory under gVisor, the run fails with "The sandbox
ran out of memory." instead of leaving a dead session (#44).

### Included

- **Run history.** A job can set `history: N` in `.secondshift.yaml`. Each run
  then starts with that job's last N successful reports. Two optional server
  settings set the limits: `SECONDSHIFT_JOB_HISTORY_MAX` (default 5) and
  `SECONDSHIFT_RUN_HISTORY_MAX_CHARS` (default 65,536). See
  [run history](https://github.com/piotrekno1/second-shift/blob/main/docs/repository-configuration.md#run-history) (#66).
- **GitHub Actions.** The built-in GitHub connection reads Actions runs and job
  logs. The CI failures example uses it (#69).
- **Dashboard redesign.** Layered greys, line icons, a grouped sidebar with
  live status, compact lists, and an overview that compares this week with
  last week. Sign-in pages and the Django admin use the same palette.
- **Plainer errors.** Failed runs say what to do and link to the fix. Invalid
  `.secondshift.yaml` files and form errors read as plain sentences. Run buttons
  warn while the model key is broken. Unknown addresses show a not-found page.
- **Phones.** Larger buttons and 16px fields, so phones do not zoom in on forms.
- **Backup, restore and update.** The deployment guide has tested commands for
  them. A new end-to-end test checks the guide on a gVisor host (#45).

### Upgrade compatibility

From beta 2 or beta 1, keep your existing data, private configuration and
encryption keys. Install the new wheel or update the pinned container image to
`ghcr.io/piotrekno1/second-shift:0.1.0b3`. Then run the normal migration
commands. This release adds one migration, `jobs.0002_job_history`. It adds a
column with a default, so existing jobs are unchanged.

The production end-to-end test deployed beta 2, upgraded it to this release,
then restarted, backed up and restored it onto a wiped server.

**From older alpha builds, fresh databases are still required.** Follow the
[beta 1 upgrade instructions](#010b1).

### Limitations

The test uses stand-ins for GitHub, the model provider and S3. Real GitHub.com
and model providers, public HTTPS certificates, and production S3 permissions
still need checking on your own deployment. See the
[deployment guide](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md).

## 0.1.0b2

This beta updates the TLS certificate bundle and adds published service images.

### Security update

Require `certifi>=2026.10.19` and update the lockfile to a patched release. GitHub
Dependabot reported that the older bundle trusts emSign root CAs with compromised
intermediate CA keys. Upgrade beta 1 installations to beta 2 before deployment.

### Container deployment

The service image is published at
`ghcr.io/piotrekno1/second-shift:0.1.0b2` for Linux amd64 and arm64. Web, worker,
gateway, and runner use the same image with separate role configuration.
Production Compose now pulls the versioned image instead of building locally.
Beta releases do not advance the stable `latest` image tag.

The container publishing job runs after the wheel release. Wait for it to
finish before pulling a newly released version.

### Upgrade compatibility

From beta 1, retain your existing data, private configuration, and encryption
keys. Install the new wheel or update the pinned container image and follow the
normal migration commands. This release adds no database migrations.

**From older alpha builds, fresh databases are still required.** The migration
reset has no automated data conversion path. Stop and back up the installation,
then follow the detailed [beta 1 upgrade instructions](#010b1).
Repositories, connections, approvals, and schedules need to be configured again
when starting fresh.

The existing beta limitations still apply: target-host gVisor execution, a full
GitHub import and production job run, public HTTPS issuance, production S3
permissions, and backup restoration require deployment validation. See the
[deployment guide](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md).

## 0.1.0b1

The first beta adds GitHub App repository import and synchronization, a
production Compose example, and service-scoped container configuration.
This is a prerelease for broader testing, not a release candidate.

### Upgrade from alpha: fresh database required

Database migrations were reset to the current application structure, and the
legacy automations and integrations apps were removed. Existing alpha databases
cannot be upgraded in place with `migrate`. This release has no automated data
conversion path.

Stop SecondShift and back up the existing databases, private environment files,
and runner storage before upgrading. Keep the old version available if you need
to return to its data.

For an installed local build using the default data directory, move
`~/.secondshift` aside before starting the beta. It creates a fresh installation.
Configure repositories, connections, approvals, and schedules again.
Use the corresponding directory if you configured a different data location.

For a server deployment with an existing alpha database, provision fresh
application and runner databases and initialize them using the deployment guide.
Preserve the old databases and storage until the new deployment is verified.

### Included

- GitHub App authorization, repository and branch selection, pinned source
  imports, and polling for changes. Source access is separate from job MCP
  permissions and GitHub sign-in.
- A single-server Docker Compose deployment with Caddy HTTPS, separate
  PostgreSQL application and runner databases, private S3 artifacts, and gVisor.
- Separate environment files for web, worker, gateway, and runner services.
- A workspace switcher that matches the dashboard, shows membership roles,
  and clearly marks the current workspace.

### Validation and limitations

Local integration checks cover fresh PostgreSQL migrations, private S3 artifact
uploads and reads through RustFS, and HTTPS through Caddy's local CA. Release
checks build and install the wheel in a clean environment and exercise sandbox
execution, reports, and webhook delivery with a simulated model provider.

Full production execution under gVisor still requires a target-host test. Verify
one complete GitHub import and job run, the production bucket's permissions,
public certificate issuance, and backup restoration before enabling schedules.
GitHub sync uses polling. Bundles are limited to 64 MiB. Git LFS objects and
submodule contents are not downloaded. The Compose example uses a single server
and updates have downtime.

Setup guides: [GitHub App](https://github.com/piotrekno1/second-shift/blob/main/docs/github-app.md),
[production deployment](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md).
