# Backend ownership

| App | Owns |
| --- | --- |
| `repositories` | Repository sources, revisions, mirrors and run snapshots |
| `jobs` | Manifest interpretation, syncing jobs from repositories, capability requests, grants, the execution plan, schedule registration |
| `triggers` | Job triggers, their secrets, the public endpoint that starts runs, received requests |
| `runs` | Tasks, runs, their events, agent execution, durable workflows, recovery, artifacts, retention, report delivery |
| `connections` | Connection lifecycle, encrypted credentials, OAuth sign-ins, GitHub source connections, adapters for MCP, HTTP APIs, models and webhooks, outbound HTTP rules |
| `runner` | The isolated service's sandbox sessions, runtime enforcement, command execution and its client |
| `fleet` | The registered runners, their state, keys and environments, the home runner of each login, which runner fits |
| `gateway` | Model proxy, run tokens, model usage |
| `mcp_server` | The `/mcp` endpoint, MCP tool adapters, tool call audit and rate limit |
| `workspaces` | Membership, workspace selection, authorization, API tokens and workspace settings |
| `core` | Account and application infrastructure, the dashboard overview |

Apps depend on each other in one direction: config, github, fleet,
workspaces, connections, repositories, jobs, gateway, runs, triggers, mcp_server, core. A
domain module imports only apps before its own. The HTTP and composition files
(`api.py` or an `api/` package, `schemas.py`, `serialization.py`, `admin.py`, `urls.py`, management
commands and MCP tools) may import any app. `core/tests/test_app_order.py`
checks this and lists the imports still to remove.

`fleet` never reads a run. `runs.runners` counts the runs on each runner and
pins a run to the one `fleet.selection` picks. The `Runner` and `LoginHome`
models keep the `runs` app label, because their tables, migrations and content
types were made there. A change to either adds a migration to `runs`.

`secondshift/github` is a plain package, not an app. It holds GitHub App
tokens and creation, the REST client, authenticated git and repository lookups. It
takes plain values and imports no Django apps. Its own ruff configuration
enforces that. `connections.github_app` finds the server's App, in the settings
or else in the database, and passes it in. `repositories.github.access` turns a repository and its source
connection into a token and a checked identity for each operation.

`secondshift/git` is a plain package, not an app. Every process runs git
through `git.commands`. It turns off system and global settings, hooks and the
file system monitor, and passes git only a small environment. A failure raises
`GitError`, whose message never holds git's own output. Callers turn it into
their own error. The package imports nothing else from SecondShift, so the
runner and the control plane may both use it. `core/tests/test_runner_boundary.py`
checks this.

`secondshift/docker` is a plain package, not an app. It answers the questions
several parts ask Docker: whether it runs and which image ID a tag names. A failure raises
`DockerError`. The runner still builds its sandbox command lines itself, next
to the checks that keep repository input out of them. Like `git`, the package
imports nothing else from SecondShift.

The runner sends every docker command through a sandbox host,
`runner.backends.SandboxHost`. A host is the machine the containers run on, and
`LocalHost` is the runner's own Docker. A host only chooses the OCI runtime
and runs the arguments it is given. `runner.containers` holds the container
names and the hardening every container gets, so they are the same whatever
the host. `runner/tests/test_backends.py` fails if a runner module runs docker
any other way.

A session's files stay on the runner. Before the sandbox starts, the runner
copies to its host only the folders the sandbox mounts: the workspace,
outputs, history, skill and pull request. The baseline that changes are compared with never
leaves the runner. When setup ends, and again at collection once the sandbox
has stopped, the runner copies the files back and compares them itself.
On `LocalHost` the sandbox mounts the runner's folders, so nothing is copied.
`runner/tests/test_host_files.py` covers this.

Each session gets its host from `runner.backends.SandboxHosts`, chosen by
`SECONDSHIFT_RUNNER_SANDBOX_BACKEND`. `SameHost` gives every session the
runner's own Docker. `NamespaceHosts` and `E2BHosts` give each session a
fresh VM. Each backend is a module in `runner/backends/`, listed in its
`BACKENDS` table. To add one, write a `SandboxHosts` that opens a host for a
session, finds it again and releases it, and a `SandboxHost` that runs docker
and copies folders. A host made for a session must expire on its own after the
lifetime it is given, in case the runner never releases it. Containers that
serve every session, like the egress and setup proxies, stay on the runner's
own Docker through `get_host()`. A host that can't reach them, like a VM, sets
`proxies_per_session`, and setup starts its proxy on the session's host.

A backend with a VM for each session builds on `runner.backends.vm`.
`VmHosts` records each session's VM, finds one a crashed start left behind by
its label, and destroys it when the session or a login check ends. The backend
supplies its provider's calls and how to reach a VM. `VmHost` keeps the
runner's folders under one root on the VM. The same module decides which hosts
a session's VM may reach and how much memory it needs, so every VM backend
agrees. `runner/tests/test_vm.py` covers these. `test_namespace_live.py` and
`test_e2b_live.py` run a whole session on a real VM when given credentials.

`secondshift/outbound` is a plain package, not an app. It is the HTTP client for
services a person configured, with the address checks that keep it off private
networks, and it names why a call failed. It imports nothing else from
SecondShift, so the checks can be read on their own.
`core/tests/test_runner_boundary.py` checks this.

`secondshift/runner_protocol` is a plain package, not an app. It holds what
the runner and the control plane agree on: session and command specs, agent
requests and results, agent backends, sandbox paths and size limits, the
layout of a collected archive, the gateway's agent broker path, the runner's
HTTP client, and encryption to the runner's provisioning key. It imports
neither side, so both settings modules can use it too. The runner imports no
control plane code. The control plane reaches the runner only through this
package. `core/tests/test_runner_boundary.py` checks this.

`secondshift/agent` is a plain package for the agent container, which runs a
subscription CLI for one run. `agent/image` holds the wrapper the runner
mounts into Docker's image of each CLI, pinned in `runner/agent_images.py`.
It uses only the standard library, so the images need nothing else. Each CLI has its own package, `image/claude` and `image/codex`, with
its command, its event reader and its config files. Config files are real
files. `outcomes.fill_template` puts each run value in as a JSON literal and
parses the result, so a value can never add a setting. The runner pulls and starts the image, and the control plane reads the
outcomes and usage it reports.

Each HTTP app uses `api.py` for endpoints, or an `api/` package with one module
per area, like `connections/api/`. `schemas.py` holds its contracts and
`serialization.py` for response builders. `config/api.py` composes the public
routers. Every query on an app's models lives in that app's `dao.py`.
`core/tests/test_dao_boundary.py` checks this.

## Jobs, tasks and runs

A job is a reusable definition synced from a repository. A task is one
assignment in a repository. A run is one attempt at a task. Every run has a
task, and every task belongs to a repository. A job run's task records who
started it. An ad hoc task also records its idempotency key and a fingerprint
of what was submitted, so a repeated submission finds its first run.

`Run.started_by` records what started a run: a schedule, a person, a webhook or
an MCP client.

`jobs.repository_sync` reads a repository's configuration at a revision and
reconciles its jobs and capability requests. Git work happens outside database
transactions.

## The execution plan

`jobs.execution_plan.ExecutionPlan` is the frozen policy for one run. The planner builds
it once from server-owned settings, grants and connections, and the run stores
it. Runs, brokers and pages read it through `Run.plan`. It never holds
credentials.

`build_execution_plan(job)` plans a saved job from its grants.
`build_skill_execution_plan(repository, definition, key=..., commit_sha=...)`
plans an ad hoc skill with the same compiler. It creates no jobs or grants, and
uses only connections that grant access without review. The caller resolves
the revision to a full commit SHA first.

## Skills from another repository

`repositories.external_skills` fetches a skill from another GitHub repository
and pins it to a commit. A public repository is fetched without credentials
into a shared cache. A private one is fetched with a token from the
workspace's GitHub connections, into a cache keyed by workspace. GitHub decides
which it is on every resolve and snapshot, never the cache. Its folder becomes a
snapshot of its own. A job's `skill_source` must name a full commit SHA. A
task may name a branch or tag, and submission pins it. The plan records the
source in `JobPlan.skill_source`. The run uploads the skill snapshot beside the
repository's, and the runner mounts it read-only at `/skill`.

`jobs.skill_needs` reads the MCP tools a skill names, for people to review
before a run. It grants nothing. During a run, the agent can record access it
needed with `report_missing_access`. Those land in `RunAccessNeed`.

## Starting and queueing runs

`runs.services.start_run` starts a job run now or from a trigger. It checks
readiness and refuses while `blocking_run` finds a run in the way. Triggers may
start up to the job's `max_parallel_runs`, one for each `RunRequest.subject`.
Any other start needs the job to be idle. Cron goes
through `create_scheduled_run`, which skips the tick while a run is active.

A trigger request that finds the job busy becomes a waiting `TriggerEvent`. All
triggers of a job share this queue. `triggers.waiting.start_waiting_requests`
runs on each worker pass and starts the oldest requests that fit through
`runs.services.admit_run`. A pull request event also stops the run reviewing an
older commit of the same pull request. The run and the request change in one transaction. If
DBOS refuses the run, it stays queued and the worker hands it over again later.

`triggers.review_statuses` shows posted reviews as commit statuses. A worker thread
compares the queue and the runs with the last posted `ReviewStatus` and posts what
changed. It is the only writer, so triggers and runs never call GitHub for a status.

While a subscription login has no usage left, `runs.usage_waits` holds every
start except **Run now**. A trigger request waits as above, and an ad hoc task
stays in its repository's queue. A cron tick creates no run. It sets
`Job.catch_up_for`, and `runs.orchestration.catch_up` creates one run for it
later. A run that DBOS already has when usage runs out goes back to queued with
no workflow ID. The worker queues it again under a new one, counted in
`Run.usage_waits`, because DBOS runs an ID only once. When the provider gave no
reset time, one run at a time tries the login until one succeeds.

`runs.submissions.submit_skill` accepts an ad hoc task over HTTP or MCP. It
resolves the source, plans it and creates the task and its run in one
transaction. Ad hoc tasks queue per repository and run one at a time, oldest
first. A queued ad hoc run without a workflow ID is an outbox: the worker hands
it to DBOS on each pass, so a DBOS outage delays it instead of failing it. A job
run whose enqueue fails is marked failed at once.

## Running

A run's inputs beyond its plan are typed as `runs.inputs.RunInput`: an ad hoc
task's definition and input, a trigger's payload and repeat key, and the earlier
runs it reads. What the sandbox leaves behind is `runs.outputs.RunOutputs`. Read
them through `Run.inputs` and `Run.collected`.

`runs.execution.consent.approved_connection` decides whether a run may still
use a connection its plan names. A job's runs need the owner's grant. Ad hoc
runs need a connection that grants access without review. Tool calls and
notifications both ask it.

A failed run records a `RunFailure` kind and a reason. Pages and queries read
these fields. The summary is text for people.

`fleet.registry` holds the runners registered with `secondshift runners`. The
worker keeps the configured runner registered as `default`. The
`start_runner_session` step pins the run to a runner with `Run.runner` before
uploading anything, while it holds the run's row lock. A retried step finds the
saved runner and reaches it again. Every later call for the run, including
gateway tool calls, goes through `runner_client_for(run_id)`. A run with no
runner, which can only be one that started before the upgrade, uses the
configured runner.

Each subscription login is sealed to the provisioning key of the runner that
uses it, and that runner caches a copy. Any runner may hold one, from a run it
took or a check it ran. A disconnect or reconnect queues an
`AgentCredentialCleanup`, which asks every registered runner to remove its copy.
`removed_from` records the runners that confirmed. A runner that is down is not
asked until it comes back, but the cleanup stays until it confirms.

Each login has a home runner, `fleet.LoginHome`, set the first time a run or a
check uses it. Its runs and checks go only there while it is active and offers
the run's environment, and wait when it is full. Codex refreshes its tokens
into that runner's copy and the old refresh token stops working, so the home
keeps the only live copy. Its runs may run at once and share only the login
file. Each Codex run links its own temporary `CODEX_HOME` to it.
When the home drains, goes down or lacks the environment, the login moves, and
Codex may need a reconnect. A reconnect issues a new key, and so a new home.

Removing a runner first asks it to delete every login copy it could hold: each
login's current key and the replaced keys still waiting for cleanup. A runner
that can't confirm is kept unless the operator forces it, and then its
`agent-auth` directory has to be deleted on the host.

Placement chooses among the active runners in the `default` pool. Runners in
other pools take no runs until pools are routed. A runner qualifies when it
offers the run's environment and has fewer unfinished runs pinned to it than
its `max_sessions`. Among those, the one with the most free sessions wins. The
worker asks each runner for its environments every minute and stores their
names, images and default on its registry row. A runner that has never
answered may take any environment, and it refuses a session it can't run.
`fleet.environments` reads those rows, so job readiness and the settings page
never wait on a runner. An environment is missing only when no runner in the
`default` pool offers it, counting drained runners, since they may come back.
A list of jobs reads the runners once. Choosing locks the run and the candidate runners, always in the same
order, so two workers never both take a runner's last session. When every
runner that could take the run is full or draining, the step waits in short
transactions until the run's time limit. When no runner offers the run's
environment, the run fails at once. Placement stays inside
`start_runner_session` and never becomes a step of its own, because
workflows recover across releases and a new step would shift their step
numbers.

Runners added with `secondshift runners add` need `https://` unless the operator
passes `--allow-http`, and each needs a token no other runner has. The configured
runner keeps its URL, since it shares the host's Docker network. Each runner's
public provisioning key is pinned at first contact in `Runner.provisioning_key`,
by the worker's refresh or by the first login sealed for it, whichever comes
first. `HttpRunnerClient.encrypted_auth` fetches the key on every seal and
refuses one that doesn't match. `secondshift runners trust-key` pins a runner's
new key after a deliberate change.

`runs/runner_health.py` checks every runner each minute, except those an
operator marked down. A runner that doesn't answer gets `Runner.failing_since`,
which clears at its next answer. The database stamps it and compares against
it with `Now()`, so the thresholds don't depend on which control-plane host
reads them, and the runner's clock is never used. Health never changes `state`, so a drained
runner that comes back stays drained. After two minutes of failing, placement
and login routing skip the runner, and logins whose home it is move. After ten,
its active runs fail with the `runner` failure and its sessions go into
`SessionCleanup`. The runner keeps a session until it is told to stop it, so
those are stopped when it answers again. A run's workflow may still be waiting
on the lost runner. When that call ends, the run has already finished and
`finish_run` changes nothing. Any step that can't reach its runner also fails
the run as `runner`, through `RunnerUnreachable`.

On a server, agents never reach the control plane. With
`SECONDSHIFT_RUNNER_AGENT_RELAY_PORT` set, as both Compose files do, they send
their tool calls to the runner instead, on that port only, and the runner keeps them in
`AgentCall` without reading them. On Namespace, the runner reads them from
the VM's inbox over SSH and needs no port. While `run_agent` blocks,
`runs.execution.agent_relay` runs a thread in the agent step that collects
them over the worker's own connection to the runner, answers up to four at
once with `broker_answer`, the function behind `agent_mcp`, and posts each
answer back.
A runner without the relay answers the first collection with 404, and the
thread ends. Nothing calls into the control plane.

The runs app has three internal packages:

- `execution`: agent construction, workspace and external tools, budget and
  deadline enforcement, model gateway access, consent checks at call time.
- `orchestration`: DBOS registration, dispatch, workflows, reconciliation and
  periodic worker tasks.
- `reporting`: failure summaries, health, connection usage and report payloads.

`runner_protocol.client` is the public client for sandbox operations and subscription
agent runs. Runtime flags, images, mounts and isolation stay with the runner
service. `sandbox_flags()` gives every sandbox container the same hardening and
user.

`runs.services.create_attempt` creates every run, for a job or an ad hoc task,
with the deliveries its plan promises shown as pending.

## Model providers

`connections.model_providers.MODEL_PROVIDERS` holds what each provider is: its
API family, default URL, and whether it routes other vendors' models. The
gateway serves each `ModelFamily` from the routes in `gateway.proxy.ROUTES`.

## Outbound HTTP

Calls to a service a person configured go through
`outbound.client.outbound_client` or `outbound_sync_client`. They connect
only to addresses checked at connect time, ignore proxy settings, follow no
redirects and bound the response size.

## Database migrations

The control plane and the runner have separate migration graphs and databases.
These rules cover both:

- Generate schema migrations with `makemigrations`. Don't edit them by hand.
- For a data migration, run `makemigrations --empty <app>`, then write its
  function in that file and call it with `migrations.RunPython`. The function
  gets its models from `apps.get_model`, as they were at that point, not from
  the app.
- A migration in any release, prereleases included, is final, because people
  have already applied it. Change the schema with a new one.
- Test new migrations on PostgreSQL as well as SQLite, which can miss
  dependency ordering problems.

To set up a new control-plane database, run `python manage.py migrate`. For the
runner, add its settings to `migrate` and `makemigrations`:

```bash
python manage.py migrate --settings=secondshift.config.settings.runner
```

0.1.0 squashed the whole beta history into `0001_release_0_1_0` per app.
`connections` has a second one, because it and `workspaces` refer to each
other. Each lists the migrations it replaces, so a database from 0.1.0b17
counts them as applied and a new database runs only these. For an earlier beta,
follow the
[0.1.0 upgrade steps](https://github.com/piotrekno1/second-shift/blob/main/CHANGELOG.md#010).
A database from an alpha can't upgrade.

DBOS workflow names, step names, schedule names and workflow IDs stay stable
across releases.
