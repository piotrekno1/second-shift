# Agent subscriptions

**We recommend using a personal Claude Code or Codex subscription only in
a private workspace that you alone use.** For shared workspaces or production
jobs, use an organization-managed API key or a [local model](models.md).

Only you can select your login, but once selected, **every job in the
workspace uses your allowance**. That includes runs started by another admin,
a schedule or a webhook. Hosting SecondShift on your own server doesn't change
who can trigger a run.

Before inviting anyone, switch to a shared model connection in **Models**
and check for queued runs. [Queued runs keep their original model](#what-runs-jobs).

![Models with an API key that runs jobs, Dana's Claude Code login capped at 20 runs in 24 hours, and Lee's Codex login](screenshots/use/subscription-run-limit.png)

Claude Code and Codex can also run on an
[Anthropic or OpenAI API key](models.md#agent), billed per use.

## Plan terms

SecondShift runs the official Claude Code or Codex CLI with the login you
add. The private-workspace recommendation is SecondShift guidance. SecondShift
doesn't enforce it. Check your provider's terms before connecting a personal
plan, even for your own use.

**If your use breaks those terms, your provider may restrict your account,
possibly without notice.** That risk is yours, including when a teammate's
job runs on your login.

### Claude Code automation

<strong class="subscription-warning">Use your personal Claude Code subscription only in a private workspace you use alone. Do not use it to run jobs for your team.</strong>

SecondShift passes the token you generate with `claude setup-token` to the
official Claude Code CLI through `CLAUDE_CODE_OAUTH_TOKEN`. Anthropic
[documents this method](https://code.claude.com/docs/en/authentication)
for CI pipelines, scripts and other environments without interactive browser
sign-in. It also documents [subscription authentication in GitHub Actions](https://code.claude.com/docs/en/github-actions).

Those examples cover unattended runs. They do not establish that Anthropic
approves SecondShift’s handling of subscription tokens. Review
[Anthropic’s credential rules](https://code.claude.com/docs/en/legal-and-compliance)
before connecting your account.

#### API credits in Claude plans

Claude Max, Ultra and Team plans include
[monthly API credits](https://support.claude.com/en/articles/17154008-monthly-api-credits-for-max-ultra-and-team-plans).
You claim them into a Claude Console organization. An API key from that
organization spends them first, so you can run jobs on an
[Anthropic API key](models.md#api-keys) instead of your login. The credits are
separate from your plan's usage limits and expire each billing cycle.
When they run out, calls stop or use credits you bought.
Check Anthropic's credit terms before using them for a team.

### Codex automation

<strong class="subscription-warning">Use your personal Codex login only in a private workspace you use alone. Do not use it to run jobs for your team.</strong>

SecondShift runs `codex exec` with the login you import from
`~/.codex/auth.json`. Treat that file like a password. Only connect it to
a SecondShift installation and runner you trust.

OpenAI recommends API keys for automation. Its [guide to maintaining Codex
account authentication in CI/CD](https://learn.chatgpt.com/docs/auth/ci-cd-auth)
describes keeping a copy of `auth.json` on a trusted runner and saving refreshed
credentials between jobs. For that workflow, OpenAI says:

> Do not use this workflow for public or open-source repositories.

SecondShift also retains refreshed credentials between runs. The control plane
[stores the login encrypted](#credentials) and seals it to the runner’s public
key for transfer. The runner mounts only that login’s credential directory in
the Codex container. Repository commands run in a [separate offline sandbox](#isolation)
with no access to the login. Codex requests tools through a broker that checks
each call against the job’s approved permissions.

The CI/CD guide does not address SecondShift specifically. If you’re unsure
whether your use fits that guidance, use an API key.

See [Codex authentication](https://developers.openai.com/codex/auth/) and
[OpenAI’s account sharing policy](https://help.openai.com/en/articles/10471989-openai-account-sharing-policy).

## The agent images

Docker publishes an image of each CLI on Docker Hub:
[`sbx/claude-image`](https://hub.docker.com/r/sbx/claude-image) and
[`sbx/codex-image`](https://hub.docker.com/r/sbx/codex-image). Each release of
SecondShift pins both by digest, and a Docker runner configured for these agents pulls missing images at startup.
Together they take about 7 GB. SecondShift's own code, a small wrapper that
starts the CLI and reports its result, is mounted into the container
read-only. A new release that pins newer images brings newer CLIs.

## Development

Run `process-compose up`. Dev mode turns on subscriptions for every service
with no settings.

Add your login on **Models → Add subscription**. If nothing chosen can
run jobs yet, that login starts running them. Models marks what runs them.

## Single machine

`secondshift up` turns subscriptions on by default. The first start downloads
the two agent images, about 7 GB together, so it can take a while on a slow
connection. Later starts reuse them.

To start without subscriptions:

```sh
secondshift up --no-agents
```

Agent containers join the internal `secondshift-agents` network, which has no
route out. The runner creates it and starts one proxy container from Docker's
Python image, named for the gateway port, such as `secondshift-agent-proxy-8001`. The proxy is the only
container on that network that can reach the internet and the Docker host.

- Agents reach their provider through the proxy. It allows only the provider
  hosts listed under [Isolation](#isolation). Run `docker logs
  secondshift-agent-proxy-8001` to see each tunnel it opened or refused.
- Agents reach the gateway at `host.docker.internal`. In the agent container
  that name points at the proxy, which passes the gateway's port through to
  the host.
- When Docker runs in a VM, as Docker Desktop, Colima, OrbStack and Podman
  machines do, the proxy reaches the host's loopback. The gateway stays on
  `127.0.0.1`.
- With native Linux Docker, the gateway also listens on the Docker bridge
  address, usually `172.17.0.1`. Other machines can't route to it.

A new release or gateway port replaces the proxy on the next run. The
runner removes its proxy when it stops. The network stays, since it costs
nothing and other local instances may share it.

The gateway never listens on every network for agents.

You don't need to set anything. To use another gateway address, set
`SECONDSHIFT_AGENT_BROKER_URL`. Its host name is allowed automatically.

## Logins

Owners add logins on **Models**.

- **Claude Code:** read the [private workspace guidance](#claude-code-automation)
  before running `claude setup-token` and pasting the token.
- **Codex:** read the [Codex automation guidance](#codex-automation) before
  connecting your login. Run `codex login` with file credential storage and paste the
  contents of `~/.codex/auth.json`. A login kept only in the OS keychain must be
  switched to file storage first. Only the token fields are kept. Settings,
  endpoints, API keys and MCP servers in the file are dropped.

SecondShift checks the token's format when you save it, then checks the login
itself. The runner starts the CLI in the agent container with no tools and asks
for a one-word reply. This uses a little of your plan. The check runs in the
background and usually takes a few seconds. Only the result is kept:
**Signed in**, or **Check failed** with a reason. **Check** on the login's
menu tries again.

- A refused sign-in stops runs until you reconnect the login.
- A used-up allowance [pauses the login](#when-usage-runs-out) until it resets.
- A check that did not finish does not stop runs.
- A run that fails as if signed out checks the login too. Only that check marks
  it refused. If the check signs in, the run reports a general failure instead,
  because the words came from somewhere else, such as a tool's error.

This version imports a login you already have. It has no browser or device-code
sign-in of its own.

## Model

A login runs the CLI's default model until its owner chooses another under
**Model** on the login's menu.

- **Claude Code** offers **Default**, **Opus**, **Sonnet** and **Haiku**. Opus,
  Sonnet and Haiku each mean the newest model of that family your plan
  includes, so the choice moves to a new version when one comes out.
- **Codex** offers **Default**.
- **Other…** takes a full model name, such as `claude-opus-5-5`, to pin one
  version. Runs fail if your plan doesn't offer it.

After a check, the login shows the model the choice became, such as
**Opus → claude-opus-5-5** or **Default model → gpt-6.3-astra**.

Runs planned after the change use the new model. Queued and running runs keep
the model they were planned with. Repository configuration never chooses a
model, and a name that could be read as a CLI option is refused.

Changing the model clears a passed check, because it tried the old model.
**Check** tries the new one. If your plan can't use the model, the check fails
with that reason and runs fail the same way, without stopping the login.

The same form sets the login's [effort](models.md#effort). Changing it also
clears a passed check.

A run's page shows the models it used. Claude Code reports them, including a
small model it uses for its own chores. Codex reports the model it started
with. Codex runs from before SecondShift recorded it show the model chosen for
the login, if any.

## What runs jobs

**Models** decides what runs every job in the workspace. It is either one model
provider, billed per use, or one subscription login. The one marked **Runs
jobs** is in use, and **Use for jobs** switches to another. There is no per-job
choice.

- New workspaces start with nothing chosen. Runs are refused until something is.
- A new model provider or login becomes the choice only when nothing chosen can
  run jobs. A broken one only fills an empty choice.
- Otherwise only an owner changes the choice. A choice that breaks never moves
  runs to another saved provider or login.
- If the chosen login is disconnected, runs are refused with the reason.
- If the chosen model provider is disconnected or fails its check, runs are
  refused with the reason.
- The list offers every model provider and your own logins. Only a login's owner
  can choose it. Choosing it lets every job in the workspace use it.
- Changes apply to new runs. Queued and past runs keep the choice they started
  with. Repository sync never changes it.

An expired or exhausted subscription fails the run. It never falls back to the
model API. Scheduled runs use the same choice.

### When usage runs out

The run that uses up the plan's allowance fails, and SecondShift pauses the
login until the allowance resets. **Models** and the run's page show when.

While the login is paused, runs wait instead of failing:

- **Scheduled jobs** run once after the reset, however many times they missed.
  If you start the job with **Run now** meanwhile and it succeeds, that covers
  them. Pausing the job drops the missed runs.
- **Webhooks and pull requests** wait in the job's
  [queue](repository-configuration.md#requests-that-arrive-during-a-run). Only
  the newest commit of a pull request is reviewed.
- **Tasks and jobs started over MCP** stay queued and start by themselves.
- **Run now** and tasks started in the dashboard still try, in case the plan has
  usage again.

The pause ends at the reset. It ends sooner when a run or **Check** succeeds, or
when the owner reconnects the login or changes its model.

Claude Code and Codex usually say when the allowance resets. If they don't, one
run tries again after an hour, then after longer waits of up to 6 hours while
usage is still out. The others start once it succeeds.

The run that ran out isn't started again, because it may already have changed
something. Start it yourself, or wait for the job's next run.

A short rate limit fails only its own run. An account out of credit or at its
spend cap doesn't reset by itself, so the run asks you to act and the login
isn't paused.

## Isolation

Each subscription run starts one agent container next to the run's offline
command sandbox. The container:

- runs as a non-root user with a read-only root filesystem, no capabilities,
  resource limits and the configured OCI runtime
- mounts only that login's credential directory. It gets no repository, Docker
  socket or host home.
- has the CLI's own shell, file, web search and other built-in tools turned off
- joins an internal Docker network with no route out. It reaches the internet
  only through the egress proxy, which opens HTTPS tunnels to
  `api.anthropic.com`, `api.openai.com`, `chatgpt.com` and `auth.openai.com`
  and nothing else.

The agent reaches the run's tools only through a run-scoped MCP broker. On a
server it sends each call to its runner, through the egress proxy, and the
worker collects it, answers and sends the answer back. With `secondshift up`
it calls the gateway on the same machine. These are the same workspace and
approved external tools a model API run gets. Workspace commands still run in the offline command sandbox.

Every broker request checks that the run is still active and within its
deadline, that the login is still connected, and that its owner is still a
workspace owner. Each tool call must be in the run's frozen plan and counts
against its tool call budget. A call the agent sends twice runs twice.

An agent that starts without the broker's tools is stopped, and its run fails.

An agent run is never restarted automatically after a worker or runner failure,
because it may already have changed external services. Start a new run to retry.

## Credentials

- The control plane stores logins encrypted.
- To start a run, it seals the login to the runner's public key. Only the runner
  can read it. The key is pinned the first time SecondShift reaches the runner,
  and a runner that answers with another key gets no login.
- The runner keeps each login's CLI files in its private `agent-auth` directory,
  as the CLIs do on a laptop. Protect that directory and its backups as secrets.
- Logins never appear in run plans, workflow arguments, results, Docker
  arguments or environment, container logs or API responses.
- Codex can refresh its login during a run. SecondShift sends each login's runs
  and checks to one runner, which keeps the only live copy. A login's runs run
  at the same time and share only that copy, so a refresh in one run reaches
  the others. Each run gets its own Codex home for state, logs and memories,
  which ends with the run. Claude Code tokens from `claude setup-token` don't
  refresh.
- Codex can't coordinate a refresh across sandboxes the way it does across
  terminals. If two runs refresh at the same moment, one may fail as signed
  out. Its login check then finds the refreshed login and keeps it connected.

Disconnecting blocks the broker at once. It then asks every runner to stop the
login's containers and delete its files. If a runner can't be reached, the
login stays disconnected and the worker keeps asking until it confirms. Leaving the
workspace or losing the owner role also blocks the broker. An agent that loses
access keeps going without tools until the run's time limit.

## Limits

Each login can have a run limit, set by its owner on **Models**. It caps
how many runs use the login in a rolling 24 hours. A run past the limit is
refused with the reason, and a scheduled run fails with it. Runs that were
refused before they started don't count. There is no limit by default.

- The broker enforces the tool call budget and the run deadline.
- Claude Code also gets the run's maximum turns. Codex has no equivalent
  setting, so the deadline and tool budget bound it.
- Claude Code runs can start sub-agents when the job sets `subagents`. Their
  model replies count toward the run's maximum turns, and their tool calls go
  through the same broker. A run that starts a sub-agent it may not is
  stopped. Codex runs cannot start sub-agents yet.
- Token budgets are checked when the CLI reports usage. Claude Code reports
  usage after each model reply, so a run stops soon after it passes the budget.
  Codex reports usage only when it finishes, so a run over the budget still
  succeeds and keeps its report. Use the model API when you need a
  strict token cap. Cached input counts as a tenth toward the budget, as it
  does for model API runs.
- Runs show CLI-reported token usage when available, including cached input.
  It updates every few seconds while the CLI works, and a run whose agent
  stops before it reports keeps the last counts it sent. Claude Code runs also
  show their turns against the run's maximum. Codex reports neither until it
  finishes. Missing usage is shown as unavailable. These counts do not measure
  remaining subscription allowance or dollar cost. Model API spend totals
  exclude them.
- Run events record usage and the CLI version. The timeline lists each tool
  call: the file read, written or searched, or the command the agent ran, and
  how long it took. A failed command also keeps the end of its output, and a
  failed tool call the start of the service's error, redacted and capped ([Step details on the timeline](security-model.md#step-details-on-the-timeline)).
  It never shows a file's contents or a tool's output.
- Raw CLI output and errors are discarded. A failed run keeps only a reason,
  such as an expired login or exhausted usage.

## Status

The full path was tested locally with Docker's default runtime and a fake
login. A run went through checkout, the sandbox, the runner and the agent
container, the CLI reached the broker, and the run failed with the expected
reconnect message. Real provider logins and gVisor have not been tested end to
end.

The [production Compose guide](production-deployment.md#optional-subscription-agents)
configures a single-runner server with shared artifact storage and an internal agent network linked to the runner through the proxy. The gateway reads payloads
from S3 or a read-only local artifact volume; agent containers receive neither
storage credentials nor the artifact volume. Back up runner login files with
server secrets.

Before hosted use, SecondShift still needs:

- support for more than one runner per login
- login checks on a schedule, not only when a login is saved
- a way to show remaining provider subscription allowance
