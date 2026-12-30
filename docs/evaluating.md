# Evaluating SecondShift

[README](../README.md) · [Alternatives](comparisons.md) · [Security model](security-model.md) · [Control](control.md)

Before adopting an agent platform, most teams want to know four things: how
hard it is to move away, what data leaves their network, what an agent can
touch, and what it can spend. This page answers each and links to the details.

## No lock-in

SecondShift runs on your own server and needs no hosted service of ours.

- **License.** Apache 2.0. The server, dashboard, runner and agent wrapper are
  all in [the repository](https://github.com/piotrekno1/second-shift). Claude
  Code and Codex run in Docker's published images of them.
- **Jobs live in your repositories.** A job is an entry in
  `.secondshift.yaml` and a `SKILL.md` of plain Markdown instructions. Both
  stay in Git if you stop using SecondShift, and any other agent can read them.
- **Any model.** Use an Anthropic, OpenAI or OpenRouter key, any
  [OpenAI-compatible endpoint](models.md) or a local model. We recommend
  [personal subscriptions](agent-subscriptions.md) only for private workspaces
  you use alone.
  Switching providers doesn't touch the jobs.
- **Standard integrations.** Services connect over MCP or an OpenAPI 3 HTTP
  API, so there are no SecondShift plugins to write.
  [Connections](connections.md) has examples for Linear, Grafana and others.
- **Your database.** Runs, reports and settings live in your own SQLite or PostgreSQL database.
  Output files go to your disk or S3-compatible storage. Read runs and reports
  through the [MCP endpoint and API tokens](mcp.md).

## Private by default

SecondShift has no telemetry, so there is nothing to opt out of. The server
only calls what you set up: your model provider, GitHub, the services you
connect and the places you deliver reports to.

- Claude Code and Codex can reach only their provider's API and sign-in
  hosts. Claude Code also runs with its telemetry, error reports and update
  checks turned off.
- The dashboard serves its own fonts, so viewers' browsers do not contact
  Google to load them.
- Prompts and tool results go to the model provider you chose, under that
  provider's terms. To keep them on your network, use a
  [local model](models.md#keep-data-local).

## Agents stay contained

A run reaches three things: a sandbox, the model, and a broker for approved
tools. The [security model](security-model.md) covers each one.

- **Commands run in a sandbox without network access.** Each run gets a fresh
  container with no network, no credentials, a read-only root filesystem and
  capped memory, CPU and processes. A server isolates it with gVisor or a
  fresh VM, and refuses to start without that.
- **The agent never holds your service tokens.** Service tokens stay in the
  control plane. The agent asks a broker to call a tool, and the broker checks
  every call against the run's frozen plan.
- **Owners decide access.** A repository can ask for tools. Only a workspace
  owner chooses which tools a connection allows, approves a job's request, and
  can fix or limit the arguments a job may send. Owners can also let merging
  a change approve requests for allowed tools.
- **Changes go through review.** Code changes arrive as draft pull requests,
  pushed after the run by the control plane, not the agent. By default, CI
  doesn't run on them until a person has reviewed the patch.
- **Every call is on the record.** Each run's timeline lists the tools it
  called, how long each took, and any call a restriction blocked.

![A job's access review: Sentry tools fixed to one organization with a result limit, and a Linear request waiting for an owner's approval](screenshots/control/job-access-review.png)

The security model also lists the [remaining risks](security-model.md#remaining-risks).
The main one: an agent can misuse any tool an owner approved, within the
restrictions set on it. Approve read-only tools where you can.

## See and limit model spend

Runs on API-key models with known prices have a **$2 spend limit by default**.
Owners can configure the limit for the workspace and override it per job, up
to the server maximum. The request that crosses the limit can finish before
the run stops. Subscription runs and models without known prices use the other
[run limits](spend.md#run-limits) for model calls, tool calls, tokens and time.

A job shows what a run typically costs, based on recent runs, and warns when
a schedule change raises its projected monthly cost. The dashboard's **Spend**
page shows model spend so far this month and forecasts the full month's spend,
with a breakdown by repository and job.

![The Spend page shows this month's model spend and forecast, a daily comparison with last month, and estimated costs by repository and job.](screenshots/control/spend-page.png)

Webhook triggers have a cap on runs per hour, and subscription logins a cap on
runs per day. The worker runs two runs at once by default.

Owners and admins can also set a [monthly limit](spend.md#monthly-limit) for
the workspace. There is none until someone sets it. Once the month's spend
reaches it, new runs on an API key don't start. Runs already going finish, so
the total can end a little above it. Costs are estimates, so set a spending
limit with your model provider as well. See [Spend](spend.md) for all settings.

## Who does what

The server operator deploys SecondShift and sets the sandbox and the limit
maximums. A workspace owner connects services, approves access and sets
limits. Admins run and schedule approved jobs. Members can only look.
Repository contributors propose jobs and the access they need in a pull
request. See [roles](access.md#roles).

## Try it

1. [Run it locally](../README.md#quick-start) with `secondshift up`. It needs
   Docker and a model API key, a local model or a personal subscription.
2. Try a skill from [Explore](explore.md) on one of your repositories.
3. Read its run timeline and usage, then follow
   [Before you schedule a job](control.md#before-you-schedule-a-job).
4. [Deploy for your team](production-deployment.md) when you are ready.
