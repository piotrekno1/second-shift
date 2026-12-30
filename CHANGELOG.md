# Changelog

What changed in each stable SecondShift release, newest first. Each
release's wheel and install steps are on
[GitHub releases](https://github.com/piotrekno1/second-shift/releases), which
also hold the notes for alphas, betas and release candidates.

## Unreleased

## 0.3.2

### Upgrade from 0.3.1

- Upgrade your runners together with the control plane. An older runner can't use
  **Effort**.
- To show reviews with a pull request's checks, change **Commit statuses** to **Read
  and write** on your GitHub App and accept it on each installation.
- If you set `SECONDSHIFT_CACHE_URL` to a `dbcache://` address, add
  `?max_entries=10000` to it.

### New

- Select one or more inline review findings and request one draft fix. Add
  `fix_with: default` to the review job to turn it on, or name your own fixing skill.
  GitHub threads show progress and the result, and failed attempts can be retried from
  the review.
  ([#792](https://github.com/piotrekno1/second-shift/pull/792))
- You can still ask for a fix after a push to the pull request. It starts from the
  newest commit. If someone pushes while a fix runs, the thread offers a retry.
  ([#802](https://github.com/piotrekno1/second-shift/pull/802))
- A fix for a review finding runs the review job's `setup` commands first, so it can
  run tests that need installed packages.
  ([#795](https://github.com/piotrekno1/second-shift/pull/795))
- **Models** warns you before you save a Claude Code or Codex subscription that
  running a team's jobs on a personal plan can break the provider's terms.
  ([#760](https://github.com/piotrekno1/second-shift/pull/760))
- The pull request review example says what has to happen for each problem to occur,
  and leaves out rare ones that do little harm. Copy the new version to use it.
  ([#769](https://github.com/piotrekno1/second-shift/pull/769))
- The pull request review example begins with whether something needs fixing before
  the merge. After the first review it says which problems are still open and adds
  only serious ones, and it points out code that is more complicated than it needs to
  be. Copy the new version to use it.
  ([#778](https://github.com/piotrekno1/second-shift/pull/778),
  [#779](https://github.com/piotrekno1/second-shift/pull/779))
- The CI failure, production error, ticket follow-up and Django performance examples
  read their previous report, so they lead with what changed.
  ([#769](https://github.com/piotrekno1/second-shift/pull/769))
- A run on Codex's default model shows which model that was, on its page and in run
  lists. **Models** shows it too after a check.
  ([#773](https://github.com/piotrekno1/second-shift/pull/773))
- **Runs**, **Overview** and a job's page show what each successful run reported,
  and link the pull request it reviewed. Search finds reviews by the pull
  request's number. Turns, budgets and the commit moved off the rows and stay on
  the run's page.
  ([#771](https://github.com/piotrekno1/second-shift/pull/771))
- The documentation drift example can fix clear drift in a draft pull request, and
  the code simplifier example can make its safest changes in one. While a draft is
  open, the next run only reports.
  ([#776](https://github.com/piotrekno1/second-shift/pull/776))
- Draft pull requests from those two examples have a title that says what changed.
  ([#783](https://github.com/piotrekno1/second-shift/pull/783))
- The documentation drift example reads a few guides closely in each run and saves
  which ones, so later runs cover the rest. Keep `history: 1` on the job.
  ([#783](https://github.com/piotrekno1/second-shift/pull/783))
- The pull request review example comments on the changed lines by default.
  ([#776](https://github.com/piotrekno1/second-shift/pull/776))
- A review that is posted on its pull request also shows with the pull request's
  checks, from the moment it waits. You can see that one is still coming before you
  merge. For an existing GitHub App, change **Commit statuses** to **Read and write**
  and accept it on each installation. Reviews work without it.
  ([#775](https://github.com/piotrekno1/second-shift/pull/775))
- Choose how hard the model works with **Effort** on **Models**, for API keys and
  subscriptions, and override it on a job's page. The run's page shows it. Update
  your runners before you set it.
  ([#774](https://github.com/piotrekno1/second-shift/pull/774))
- The pull request review example marks each problem **Must fix** or **Minor**. Copy
  the new version to use it.
  ([#780](https://github.com/piotrekno1/second-shift/pull/780))
- Pull requests, issues and comments from a job link the skill it used, so whoever
  reads them can find what to change. Pull requests and issues also name the job.
  ([#789](https://github.com/piotrekno1/second-shift/pull/789))
- The documentation drift example makes at most 10 edits in one draft, unless one
  wrong value appears in more places, and leaves the rest for later runs. It reports
  wording that presents or compares your product and doesn't edit it. Copy the new
  version to use it.
  ([#793](https://github.com/piotrekno1/second-shift/pull/793))
- See which version a server runs, and whether its worker, gateway and runners work,
  with `secondshift status` or at `/-/status/` as a superuser. `/-/health/` now also
  fails when the worker is down, so an uptime monitor on it alerts you then too.
  ([#794](https://github.com/piotrekno1/second-shift/pull/794))

### Fixed

- A commit counted as reviewed even when its review could not be posted. A new event
  for it, such as reopening the pull request, now reviews it again.
  ([#806](https://github.com/piotrekno1/second-shift/pull/806))
- Many sign-in attempts from several addresses could reset the limit on failed
  passwords. If you set `SECONDSHIFT_CACHE_URL` to a `dbcache://` address, add
  `?max_entries=10000` to it.
  ([#800](https://github.com/piotrekno1/second-shift/pull/800))
- A draft pull request kept the job's name as its title when the report had a sentence
  before its heading. It now takes the heading.
  ([#796](https://github.com/piotrekno1/second-shift/pull/796))
- Changing a model or its effort while a check runs no longer lets the old check's
  result count for the new settings.
  ([#777](https://github.com/piotrekno1/second-shift/pull/777))
- A pull request review that was canceled, or that failed before it started, said
  its comment was **Sending** for good. It now says why the comment was skipped,
  and so do older runs.
  ([#770](https://github.com/piotrekno1/second-shift/pull/770),
  [#772](https://github.com/piotrekno1/second-shift/pull/772))
- A run counted as succeeded when the model only wrote its tool calls as text and
  never made them. It now fails and says so. What the model wrote stays on the
  run's page.
  ([#770](https://github.com/piotrekno1/second-shift/pull/770))
- When you opened a local server from another device over plain HTTP, a run's
  page and the form for a new task did not load.
  ([#762](https://github.com/piotrekno1/second-shift/pull/762))
- Most copy buttons did nothing when you opened a local server from another
  device over plain HTTP. They now copy there too, and say so when the browser
  refuses.
  ([#761](https://github.com/piotrekno1/second-shift/pull/761))
- Double-clicking **Revoke…**, **Remove…** or **Remove repository…** confirmed it
  at once. It now waits for a separate click.
  ([#763](https://github.com/piotrekno1/second-shift/pull/763))
- Connection and model forms could be closed or switched while they were saving.
  The save still went through, and nothing said so. A form now stays open until
  its save ends.
  ([#764](https://github.com/piotrekno1/second-shift/pull/764))
- Some errors looked like plain text, such as when adding a repository failed, and
  screen readers did not read out several others. They are now red with an icon,
  and read out.
  ([#765](https://github.com/piotrekno1/second-shift/pull/765))
- The code simplifier example could not see which code changed in the last week. It
  now finds the commits through your GitHub connection, so approve its access to
  `list_commits` and `get_commit` when you copy the new version.
  ([#768](https://github.com/piotrekno1/second-shift/pull/768))

## 0.3.1

### New

- When a Claude Code or Codex subscription runs out of usage, its runs wait for
  the reset instead of failing. Scheduled jobs then run once, however many times
  they missed, and only the newest commit of a pull request is reviewed.
  **Models** and the failed run show when usage resets, and **Run now** still
  tries. Upgrade the runner together with the control plane, because an older
  one can't pass on the reset time.
  ([#742](https://github.com/piotrekno1/second-shift/pull/742), [#745](https://github.com/piotrekno1/second-shift/pull/745), [#200](https://github.com/piotrekno1/second-shift/issues/200))
- Pull request reviews read what was already said. The agent sees comments,
  reviews and threads from bots and from people who can push to the repository,
  and the thumbs up and down on its own earlier review. It is told not to repeat
  others, and to drop findings someone answered as intended.
  ([#743](https://github.com/piotrekno1/second-shift/pull/743))
- Pull request reviews can comment on the changed lines. Set
  `comment_on_pull_request: {inline: true}` in the job. A comment can offer its fix as
  a suggested change to commit on GitHub. A summary stays in the job's one comment,
  and `true` works as before.
  ([#744](https://github.com/piotrekno1/second-shift/pull/744))
- Docker Compose updates the databases by itself, so installs and updates no
  longer need migration commands. When you update, replace your Compose files
  with this release's, also on separate runner hosts. With an old file, keep
  running the migrations by hand.
  ([#752](https://github.com/piotrekno1/second-shift/pull/752))
- Back up and restore a Docker Compose server with `deploy/backup.sh` and
  `deploy/restore.sh`, with sandboxes on the server or on Namespace or E2B. They
  check the whole backup, and a restore refuses to run over existing data.
  Backups made with the earlier commands restore too.
  ([#753](https://github.com/piotrekno1/second-shift/pull/753), [#754](https://github.com/piotrekno1/second-shift/pull/754))
- Set up a Docker Compose server without filling in passwords by hand. The
  command that creates the env files now writes `compose.env` too, and
  `--storage filesystem` sets it up without an S3 bucket. It refuses a runner
  folder path or a `deploy/` folder that wouldn't work later.
  ([#755](https://github.com/piotrekno1/second-shift/pull/755), [#757](https://github.com/piotrekno1/second-shift/pull/757))

### Fixed

- A commit you review with **Run now** and post is no longer reviewed again when
  SecondShift notices the push.
  ([#746](https://github.com/piotrekno1/second-shift/pull/746))
- The backup steps for `compose.hosted.yaml` left out the runner's data, which can
  hold subscription logins. If you run that setup, take a new backup with
  `deploy/backup.sh`.
  ([#749](https://github.com/piotrekno1/second-shift/pull/749), [#753](https://github.com/piotrekno1/second-shift/pull/753))
- A restore that fails partway no longer goes on to start the server with a
  partial database.
  ([#750](https://github.com/piotrekno1/second-shift/pull/750), [#751](https://github.com/piotrekno1/second-shift/pull/751), [#753](https://github.com/piotrekno1/second-shift/pull/753))

## 0.3.0

### New

- Run jobs with Claude Code on an Anthropic API key, or Codex on an OpenAI one,
  without a subscription. Choose the **Agent** when you add or edit the key on
  **Models**. Runs show their cost. These agents get the key itself for the
  run, so use a separate key with a spend limit set at the provider. Codex
  reports usage only when it finishes, so token and spend limits can't stop it
  early. Upgrade the runner together with the control plane.
  ([#724](https://github.com/piotrekno1/second-shift/pull/724))
- Start jobs from GitHub App pull request events. The run gets the pull
  request's title, description, diff and changed files. Configure the App
  webhook and name the trigger in the job. Upgrade the runner together with
  the control plane. ([#675](https://github.com/piotrekno1/second-shift/pull/675), [#656](https://github.com/piotrekno1/second-shift/issues/656))
- Pull request jobs also work without a webhook. With a personal access token, or an
  App on `localhost`, the worker checks GitHub for new commits every few minutes.
  ([#729](https://github.com/piotrekno1/second-shift/pull/729), [#677](https://github.com/piotrekno1/second-shift/issues/677))
- Create the GitHub App from the dashboard. **Create GitHub App** fills in the
  addresses, permissions and webhook, and saves the credentials encrypted, with
  no environment variables and no restart. An App in the environment keeps
  working and wins. ([#676](https://github.com/piotrekno1/second-shift/issues/676))
- Post a review on its pull request. A job with `comment_on_pull_request: true`
  keeps one comment and updates it after each push. A review of an older commit
  is not posted. An owner turns on **GitHub writes** for the repository,
  and the GitHub App or token needs Pull requests write access. ([#656](https://github.com/piotrekno1/second-shift/issues/656))
- Copy a ready-made pull request review skill from the examples. It looks for bugs
  and broken project rules.
  ([#728](https://github.com/piotrekno1/second-shift/pull/728), [#725](https://github.com/piotrekno1/second-shift/issues/725))
- **Run now** on a pull request job asks for a pull request number and reviews its
  latest commit. The review stays in SecondShift unless you choose to post it.
  `run_job` over MCP takes `pull_request` and `comment`. ([#691](https://github.com/piotrekno1/second-shift/issues/691))
- A trigger request that arrives while its job is running now waits and starts
  when the job is free, instead of being refused. Each pull request waits with
  its latest commit, and a push stops the review of the commit before it. Set
  `max_parallel_runs` on a job to let its triggers run several at once. ([#163](https://github.com/piotrekno1/second-shift/issues/163), [#656](https://github.com/piotrekno1/second-shift/issues/656))
- Dashboard addresses include the workspace, as in `/w/acme/runs/12`, so a
  link opens in the right workspace. Each browser tab works in its own
  workspace: switching in one tab no longer moves the others. Run links in
  notifications and on GitHub include it too. Old links still work and open
  in the workspace you used last.

- Set a monthly limit on **Spend**. When this month's spend reaches it, runs on an
  API key stop starting until someone raises it or the month ends. It doesn't
  count runs on a subscription, models without a known price, or runs the server
  has already deleted. Runs already going finish, so spend can end a little over.
  ([#726](https://github.com/piotrekno1/second-shift/pull/726), [#83](https://github.com/piotrekno1/second-shift/issues/83))
- The access review marks each tool that may change data, so you see it before
  you approve a job.
  ([#731](https://github.com/piotrekno1/second-shift/pull/731))

### Changed

- Connections is one list. Each connection shows its binding, the jobs that
  use it, wait for approval or were denied, and one button for what to do next.
  Problems come first. Open a connection's name for its tools and earlier results.
  You can deny a job there too, and see which tools it asks for may change data.
- GitHub accounts and GitHub tools are in the same list as other connections. To
  let jobs use GitHub tools, choose **Add connection**, then **GitHub**.
- A failed connection says why: the credential was refused, the service could not
  be reached, it took too long, or it answered with an error.
- Choosing which tools jobs may use is now the last step of connecting an MCP
  server or HTTP API, with each tool's description shown.
- Jobs start active. Merging a job with a schedule or trigger is enough, with
  nothing to enable afterward, and GitHub repositories no longer start paused.
  **Runs cost money, so a merged schedule starts spending by itself.** Set a
  monthly limit on **Spend** to cap the total. ([#690](https://github.com/piotrekno1/second-shift/issues/690))
- **Pause job** and **Resume job** cover the schedule and every trigger. Triggers
  have no switch of their own. ([#690](https://github.com/piotrekno1/second-shift/issues/690))
- One repository setting, **GitHub writes**, replaces the separate ones for draft
  pull requests and issues. ([#690](https://github.com/piotrekno1/second-shift/issues/690))

Check these after you upgrade:

- **GitHub writes** is on only where draft pull requests and issues were both on.
  An owner turns it on for the other repositories.
- A job whose schedule was paused stays paused. If it also has a webhook, the
  webhook stops until you resume the job.
- A webhook that was turned off needs a new secret. Choose **Rotate secret**.
- For API clients: `POST /api/repositories/{id}/github-writes` replaces
  `/pull-requests` and `/issues`, and `/api/jobs/{id}/triggers/{kind}/enabled` is
  gone. Create a webhook with `/rotate`.

### Fixed

- Claude Code runs now stop at their token limit on time. Before, long replies
  were counted only once the run finished, so a run could go well past it.
  Upgrade the runner to get this.
  ([#724](https://github.com/piotrekno1/second-shift/pull/724))
- A Codex run that finishes over its token limit now keeps its report and
  succeeds. Codex reports usage only at the end, so failing it saved nothing.
  Upgrade the runner to get this.
  ([#724](https://github.com/piotrekno1/second-shift/pull/724))
- With several runners, a Claude Code or Codex run no longer goes to one that
  can't run it. ([#724](https://github.com/piotrekno1/second-shift/pull/724))
- A Claude Code run whose agent cannot reach its tools now fails and says so.
  Before, the agent carried on without them and the run could be marked as
  succeeded. Upgrade the runner to get this.
  ([#719](https://github.com/piotrekno1/second-shift/pull/719))
- The first agent run after `secondshift up` no longer starts before the agent
  proxy is ready, which could leave the agent without its tools.
  ([#719](https://github.com/piotrekno1/second-shift/pull/719))
- A repository added with a personal access token can move to the GitHub App.
  Connect the App and choose **Use the App** next to the repository. Its jobs,
  approvals and settings stay.
- The dashboard opens the workspace you used last, also after you sign out
  or on another device. Before, it went back to the first workspace you
  joined.
- Adding GitHub repositories adds them to the workspace you started from,
  even if you switch workspace before GitHub sends you back.
- On Connections, replacing a GitHub token can be cancelled, deleting a
  connection says so, and a row no longer shows its form and the disconnect
  question together.
- Connections shows whether each one works. A failed **Check tools** or
  **Check operations** stays after a reload, a run's failed call shows with a
  link to the run, and a connection nothing has tried says so. Disconnected
  connections no longer count as failing, and denied jobs no longer show as
  ready.
- Jobs removed from `.secondshift.yaml` no longer fill the jobs list and its
  counts. Find them under **Removed**. ([#707](https://github.com/piotrekno1/second-shift/pull/707), [#244](https://github.com/piotrekno1/second-shift/issues/244))
- On installs that use SQLite, tool calls running at the same time no longer fail
  with "database is locked". ([#706](https://github.com/piotrekno1/second-shift/pull/706))
- Connections no longer asks you to approve a job that needs another kind of
  connection under the same name. It shows the job as blocked and says what to
  change. ([#716](https://github.com/piotrekno1/second-shift/pull/716))
- A browser tab opened on Explore, Try or Account keeps its workspace when you
  switch workspace in another tab.
  ([#723](https://github.com/piotrekno1/second-shift/pull/723))
- When an issue hand-back fails to add its label, the approval label now stays.
  Before, a retry could remove an approval someone had added again.
  ([#723](https://github.com/piotrekno1/second-shift/pull/723))
- A pull request opened or updated after its job reached the hourly cap is now
  reviewed once the cap allows it. Before, it was refused and not reviewed until
  the next push. ([#734](https://github.com/piotrekno1/second-shift/pull/734))
- On a phone, **Deny** no longer covers the approval status in the access review.
  ([#731](https://github.com/piotrekno1/second-shift/pull/731))
- An API address that doesn't exist now answers 404. Before, it answered 200 with
  the dashboard page, so a client calling a removed address looked successful, or
  403 for a POST without a CSRF token.
  ([#737](https://github.com/piotrekno1/second-shift/pull/737), [#739](https://github.com/piotrekno1/second-shift/pull/739))
- A TLS connection through the agent or setup proxy must now name the allowed host
  it was opened to. Before, it could name another site on the same CDN and reach
  it. If you allow a private package index by IP address, switch both its URL and
  `--allow-host` to its host name before you upgrade. The proxy no longer starts
  with an address there. ([#732](https://github.com/piotrekno1/second-shift/pull/732), [#736](https://github.com/piotrekno1/second-shift/pull/736))

## 0.2.0

### New

- Deploy on Railway from a template. It sets up the web, gateway, worker,
  runner and PostgreSQL services, and runs each skill in a Namespace VM. See
  the [Railway guide](https://github.com/piotrekno1/second-shift/blob/v0.2.0/docs/railway.md). ([#640](https://github.com/piotrekno1/second-shift/pull/640), [#650](https://github.com/piotrekno1/second-shift/pull/650), [#651](https://github.com/piotrekno1/second-shift/pull/651))
- Run each skill in a fresh [Namespace](https://github.com/piotrekno1/second-shift/blob/v0.2.0/docs/sandbox-namespace.md) or
  [E2B](https://github.com/piotrekno1/second-shift/blob/v0.2.0/docs/sandbox-e2b.md) VM, with no Docker or gVisor on your server.
  ([#601](https://github.com/piotrekno1/second-shift/pull/601), [#609](https://github.com/piotrekno1/second-shift/pull/609), [#615](https://github.com/piotrekno1/second-shift/pull/615))
- Stop a queued or running task or job from the dashboard, the API or MCP.
  ([#602](https://github.com/piotrekno1/second-shift/pull/602))
- Cap the spend of each run on a priced API-key model, and see a monthly
  forecast on the Spend page. ([#623](https://github.com/piotrekno1/second-shift/pull/623), [#624](https://github.com/piotrekno1/second-shift/pull/624), [#630](https://github.com/piotrekno1/second-shift/pull/630))
- Run Claude Code and Codex without building an agent image. SecondShift
  pulls the images Docker publishes. ([#590](https://github.com/piotrekno1/second-shift/pull/590))
- Open a failed run to read its full error. ([#636](https://github.com/piotrekno1/second-shift/pull/636))

### Fixed

- A run's token budget now stops a run on an API key. It used to start from
  zero on every model request. ([#653](https://github.com/piotrekno1/second-shift/pull/653))
- A slow repository sync no longer delays runs and schedules
  ([#429](https://github.com/piotrekno1/second-shift/issues/429), [#618](https://github.com/piotrekno1/second-shift/pull/618)).
- A skill from the run's own repository can read the whole repository, not
  only its own folder. ([#595](https://github.com/piotrekno1/second-shift/pull/595))
- A connection revoked during an OAuth refresh stays revoked. ([#596](https://github.com/piotrekno1/second-shift/pull/596))
- Stopping a run while its sandbox starts no longer leaves the sandbox
  running. ([#596](https://github.com/piotrekno1/second-shift/pull/596))
- An expired session asks you to sign in again when you save, not only when
  you load a page. ([#635](https://github.com/piotrekno1/second-shift/pull/635))
- Repository, Runs, reports, Overview and Add repository fit on a 320 px
  screen. ([#607](https://github.com/piotrekno1/second-shift/pull/607))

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

## 0.1.0

The first stable release. It ships the same code as
[0.1.0rc7](https://github.com/piotrekno1/second-shift/releases/tag/v0.1.0rc7).
From here on, every upgrade migrates your database in place.

### Upgrade from rc7

- Take a backup and follow the usual
  [update steps](https://github.com/piotrekno1/second-shift/blob/main/docs/production-deployment.md#update-and-back-up).
  There are no database migrations or changes to the Compose files.
- For a local install from PyPI, run
  `uv tool install --force 'secondshift==0.1.0'`.
- If you are on a beta older than
  [0.1.0b17](https://github.com/piotrekno1/second-shift/releases/tag/v0.1.0b17),
  upgrade to beta 17 and run `migrate` before upgrading to 0.1.0. See the
  [rc1 upgrade notes](https://github.com/piotrekno1/second-shift/releases/tag/v0.1.0rc1).
- The container image now also updates `latest`.

### Known limitations

- A slow repository sync can delay task dispatch and schedule updates until
  the sync completes ([#429](https://github.com/piotrekno1/second-shift/issues/429)).

