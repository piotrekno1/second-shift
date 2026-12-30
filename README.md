<h1 align="center">
  <a href="https://second-shift.app/">
    <picture>
      <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/piotrekno1/second-shift/main/docs/src/assets/readme-header-dark.svg">
      <img src="https://raw.githubusercontent.com/piotrekno1/second-shift/main/docs/src/assets/readme-header-light.svg" width="360" alt="SecondShift">
    </picture>
  </a>
</h1>

<p align="center"><strong>Give your skills a second shift.</strong></p>

<p align="center">
  <a href="https://github.com/piotrekno1/second-shift/actions/workflows/ci.yml"><img src="https://github.com/piotrekno1/second-shift/actions/workflows/ci.yml/badge.svg?branch=main" alt="CI status on main"></a>
  <a href="https://pypi.org/project/secondshift/"><img src="https://img.shields.io/pypi/v/secondshift" alt="PyPI version"></a>
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="examples/README.md">Skill catalog</a> ·
  <a href="docs/security-model.md">Security model</a> ·
  <a href="https://second-shift.app/docs/overview/">Docs</a>
</p>

**SecondShift turns personal agent skills into jobs your organization can approve, run and monitor.**

SecondShift is open source and self-hosted. Point `.secondshift.yaml` at your
`SKILL.md` in Git and run the job on demand, on a schedule or from a webhook.

Suppose Grafana wakes your team at 3 a.m. An alert starts your triage skill.
A workspace owner has approved access to the queue’s metrics. When the agent
asks for another team’s logs, SecondShift blocks that call. The investigation
continues, and the team gets a likely cause in Slack. In the morning, you can
[ask your coding agent for the saved report](docs/mcp.md) without repeating
the investigation.

[![Play the demo: a lock screen at 07:02 with five notifications from the night's jobs](https://raw.githubusercontent.com/piotrekno1/second-shift/main/docs/src/assets/demo-video.jpg)](https://github.com/user-attachments/assets/70105ec6-a9dd-4e13-8cf2-153f9d16a53d)

**One night, four jobs: two security issues filed, an alert traced to its cause, a flaky test fixed in a draft PR, and the team briefing in Slack.**

## Quick start

Prefer to run in the cloud? [Deploy on Railway](docs/railway.md) with Namespace VMs.

Start Docker and install [uv](https://docs.astral.sh/uv/getting-started/installation/).
Connect a model with an API key or [use a local model](docs/models.md).

```bash
uv tool install secondshift
secondshift up
```

1. Clone this repo with `git clone https://github.com/piotrekno1/second-shift.git`.
2. Open **Repositories**. If you already have repositories, choose **Add repository**
   to open the form. Under **Local folder**, enter the clone’s path and click **Add repository**.
3. In **Models**, connect your model. Then open **Jobs → Documentation drift**
   and click **Run now**.

To try another skill, open **Explore**. The catalog shows what each skill
produces, what it can access, and what it can change. For your own skill or
one from GitHub, see [one-off tasks](docs/tasks.md).

## Why use SecondShift alongside CI?

CI can already run a skill on a schedule. The harder question is who decides
what the agent can do once it starts.

In SecondShift, **the repository requests access and a workspace owner approves
it separately**. Merging a change to the job cannot grant it new tools.
SecondShift checks each call against the approved tools and argument limits,
keeps service credentials outside the sandbox and records tool calls and
token use. You can [set limits per run](docs/spend.md) and
[compare alternatives](docs/comparisons.md).

## A job in Git

This job runs the repository's documentation review every Monday at 08:00 UTC.

```yaml
version: 1
jobs:
  docs-drift:
    name: Documentation drift
    skill: examples/docs-drift/.agents/skills/docs-drift/SKILL.md
    schedule: "0 8 * * 1"
    timezone: UTC
```

A skill is a `SKILL.md` file with instructions for the agent. You can keep it
in your repo or reference a GitHub skill pinned to a commit. The
[configuration reference](docs/repository-configuration.md) covers webhook
triggers, requested tools, and delivery.

- **Access.** A workspace owner approves the model and tools. The broker
  checks each call against the job's approved access, including argument
  limits. Approving a write tool grants the agent that write capability.
- **Output.** Inspect the report, source commit, tool calls, and token
  usage in run history. Send reports to Slack or a webhook, or configure
  GitHub issues and draft PRs.
- **MCP.** Start approved jobs, submit tasks, or read reports from your
  coding agent. [Connect an MCP client](docs/mcp.md)

## Deploy and contribute

The [production deployment guide](docs/production-deployment.md) covers
Docker Compose, PostgreSQL, gVisor, and backups.

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/new/template/tETDuG?utm_medium=integration&utm_source=button&utm_campaign=secondshift)

The [Railway deployment guide](docs/railway.md) covers the Namespace
token and your first run.

[Architecture](docs/architecture.md) · [Changelog](CHANGELOG.md) ·
[Contributing](CONTRIBUTING.md)
