# Alternatives

[README](../README.md) · [Architecture](architecture.md) · [Security model](security-model.md)

SecondShift is built on a few ideas:

- **Repositories ask, owners set access rules.** A job asks for tools in Git. Limits,
  credentials and access live in SecondShift, where the people who govern
  usage control them. This follows
  [separation of duties](security-model.md#separation-of-duties) and OWASP's
  advice to [authorize outside the agent](security-model.md#owasp-excessive-agency).
- **The agent gets no service tokens.** A [broker](architecture.md#the-security-boundary)
  calls tools for it, and an owner can approve access per job, down to
  [arguments](security-model.md#tool-restrictions).
- **Your models, your machines.** Use an API key or a local model on a
  server you host. We recommend [personal subscriptions](agent-subscriptions.md)
  only for private workspaces you use alone.
- **Work goes where your team is.** GitHub, Slack, Linear, Sentry or any MCP
  server.

## How they compare

<div class="comparison">

| | SecondShift | GitHub Agentic Workflows | GitLab Duo Agent Platform | Harness Agents |
| --- | --- | --- | --- | --- |
| Runs on | <ul><li>AWS, GCP, Azure or on premises</li><li>Sandboxes there, or on Namespace or E2B</li></ul> | GitHub Actions runners | GitLab runners, hosted or your own | Harness Cloud, or your own Kubernetes |
| Models | <ul><li><strong>Any API key or local model</strong></li><li>Claude Code or Codex subscription (private use recommended)</li></ul> | <ul><li>Copilot</li><li>Your API key</li></ul> | <ul><li>GitLab's models</li><li>Self-hosted models</li><li>Claude Code or Codex, through GitLab</li></ul> | <ul><li>Harness's managed models</li><li>Your Anthropic, OpenAI or Copilot key</li></ul> |
| Other services | <ul><li>MCP servers</li><li>HTTP APIs</li></ul> | MCP servers | Approved MCP servers from GitLab's catalog | MCP servers |
| Agent holds credentials | A broker holds service tokens. CLI agents can receive model keys or logins | No, by design | A GitLab token limited to the lower of the user's and the agent's roles | Yes, a token limited to the pipeline's grants and the user's roles |
| Who approves access | **An owner sets allowed tools and can require per-job review down to arguments** | Whoever merges the workflow | A Maintainer who turns on the flow | Whoever edits the pipeline, within admin policies |
| Where limits and access are set | **By an owner in SecondShift** | In the workflow file | <ul><li>In the repository's agent config</li><li>In GitLab settings</li></ul> | <ul><li>In the pipeline</li><li>In OPA policies</li></ul> |
| Spend limits | Per run:<ul><li>Dollars</li><li>Tokens</li><li>Turns</li><li>Tool calls</li><li>Time</li></ul>Per month:<ul><li>Dollars</li></ul> | <ul><li>Dollars per run</li><li>Dollars per day</li></ul> | Credits per month:<ul><li>Per subscription</li><li>Per user</li></ul> | Turns |

</div>

<p class="comparison-checked">Checked against each product&rsquo;s docs in November 2026.</p>

Links: [GitHub Agentic Workflows](https://github.github.com/gh-aw/) ·
[GitLab Duo Agent Platform](https://docs.gitlab.com/user/duo_agent_platform/) ·
[Harness Agents](https://developer.harness.io/harness-platform/use-harness-ai/core-capabilities/in-your-pipelines/worker-agent)

Other tools people compare:

- [Claude Code in Actions](https://code.claude.com/docs/en/github-actions)
  runs the agent in your workflow with the job's secrets in reach. Whoever
  merges the workflow decides what it can access.
- [Claude Code scheduled tasks](https://code.claude.com/docs/en/routines) run
  in Anthropic's cloud and act as you. No one else approves what they reach.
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
