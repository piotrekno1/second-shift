# Alternatives

[README](../README.md) · [Architecture](architecture.md) · [Security model](security-model.md)

SecondShift is built on a few ideas:

- **Repositories ask, owners approve.** A job asks for tools in Git. Limits,
  credentials and access live in SecondShift, where the people who govern
  usage control them. This follows
  [separation of duties](security-model.md#separation-of-duties) and OWASP's
  advice to [authorize outside the agent](security-model.md#owasp-excessive-agency).
- **The agent holds no keys.** A [broker](architecture.md#the-security-boundary)
  calls tools for it, and an owner approves each job's access, down to
  [arguments](security-model.md#tool-restrictions).
- **Your models, your machines.** Use any API key, a
  [Claude Code or Codex subscription](agent-subscriptions.md), or a local
  model, on a server you host.
- **Work goes where your team is.** GitHub, Slack, Linear, Sentry or any MCP
  server.

## How they compare

<div class="comparison">

| | SecondShift | GitHub Agentic Workflows | GitLab Duo Agent Platform | Claude Code in Actions | Claude Code scheduled tasks |
| --- | --- | --- | --- | --- | --- |
| Runs on | <ul><li>AWS</li><li>GCP</li><li>Azure</li><li>On premises</li></ul> | GitHub Actions runners | GitLab runners, hosted or your own | GitHub Actions runners | Anthropic's cloud |
| Models | <ul><li><strong>Any API key or local model</strong></li><li>Claude Code or Codex subscription</li></ul> | <ul><li>Copilot</li><li>Your API key</li></ul> | <ul><li>GitLab's models</li><li>Self-hosted models</li><li>Claude Code or Codex, through GitLab</li></ul> | <ul><li>Anthropic key</li><li>Claude subscription</li><li>Bedrock, Google Cloud or Foundry</li></ul> | Your Claude plan |
| Other services | <ul><li>MCP servers</li><li>HTTP APIs</li></ul> | MCP servers | Approved MCP servers from GitLab's catalog | MCP servers | Connectors |
| Agent holds credentials | No. A broker calls tools for it | No, by design | A GitLab token limited to the lower of the user's and the agent's roles | Yes, the job's secrets | Acts as you |
| Who approves access | **An owner, per job, down to arguments** | Whoever merges the workflow | A Maintainer who turns on the flow | Whoever merges the workflow | No one |
| Where limits and access are set | **By an owner in SecondShift** | In the workflow file | <ul><li>In the repository's agent config</li><li>In GitLab settings</li></ul> | In the workflow file | In your account |
| Spend limits | Per run:<ul><li>Tokens</li><li>Turns</li><li>Tool calls</li><li>Time</li></ul> | <ul><li>Dollars per run</li><li>Dollars per day</li></ul> | Credits per month:<ul><li>Per subscription</li><li>Per user</li></ul> | <ul><li>Turns</li><li>Time</li></ul> | Plan usage |

</div>

GitLab runs its own flows in a sandbox. Its docs say external agents, such as
Claude Code and Codex, do not get the same network isolation. SecondShift runs
every agent in the same [sandbox](sandbox.md). The table was checked against
each product's docs in November 2026.

Links: [GitHub Agentic Workflows](https://github.github.com/gh-aw/) ·
[GitLab Duo Agent Platform](https://docs.gitlab.com/user/duo_agent_platform/) ·
[Claude Code in Actions](https://code.claude.com/docs/en/github-actions) ·
[Scheduled tasks](https://code.claude.com/docs/en/routines)

Other tools people compare:

- [Harness Agents](https://developer.harness.io/harness-platform/use-harness-ai/core-capabilities/in-your-pipelines/worker-agent)
  add AI steps to a Harness pipeline. Pipeline RBAC and OPA policies govern them.
- [OpenCode](https://opencode.ai/docs/github/) is an open-source agent you run
  in CI or from cron. Its [permissions](https://github.com/anomalyco/opencode/blob/dev/SECURITY.md)
  are a prompt, not a sandbox.
- [Executor](https://executor.sh/docs) gives the agents you already run one MCP
  endpoint. It runs no agent itself.
- [Grok Bot](https://docs.x.ai/grok-bot/overview) does browser work with your
  logins on a hosted computer.
- [Hermes Agent](https://hermes-agent.nousresearch.com/docs) is a personal
  assistant you host.
- [Viktor](https://viktor.com/) takes work assigned from Slack or Teams.
- The [`skills` CLI](https://github.com/vercel-labs/skills) and
  [APM](https://microsoft.github.io/apm/) install skills into the agents you
  run yourself. They don't run them. SecondShift runs what they install. See
  [Skills](skills.md).
