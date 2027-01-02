# Models

[README](../README.md) · [Agent subscriptions](agent-subscriptions.md) · [Control](control.md)

Every job in a workspace runs on one model connection, chosen by a workspace
owner on **Models**. It can be an API key, billed per use, or a person's Claude
Code or Codex subscription, which uses that plan's allowance. Switching it
changes the next run of every job. A repository cannot choose the model or the
provider.

![The Models page: an Anthropic API key that runs jobs, and two subscription logins](screenshots/control/models.png)

## API keys

Choose **Add API key**. Anthropic, OpenAI and OpenRouter need only the key. For
other providers with an OpenAI-compatible chat completions API, choose
**OpenAI-compatible** and enter the base URL and, if required, the key.

| Provider | Connection | Base URL |
| --- | --- | --- |
| Anthropic | Anthropic | Preset |
| OpenAI | OpenAI | Preset |
| OpenRouter | OpenRouter | Preset |
| Fireworks AI | OpenAI-compatible | `https://api.fireworks.ai/inference/v1` |
| Together AI | OpenAI-compatible | `https://api.together.xyz/v1` |
| Baseten | OpenAI-compatible | `https://inference.baseten.co/v1` |
| [CoreWeave Serverless Inference](https://wandb.ai/site/inference/) | OpenAI-compatible | `https://api.inference.wandb.ai/v1` |
| [Nebius Token Factory](https://dev.nebius.com/token-factory) | OpenAI-compatible | `https://api.tokenfactory.nebius.com/v1` |
| [Infron](https://infron.ai/docs/frameworks-and-integrations/openai-sdk) | OpenAI-compatible | `https://llm.onerouter.pro/v1` |

For **OpenAI-compatible** connections, SecondShift adds `/chat/completions`
to the base URL. Keep the full model ID in **Default model**, including
the vendor prefix, as in `qwen/qwen3.6-plus` on Infron.

Runs call tools, so choose a model that supports tool calling. The endpoint
must also return token usage in streaming responses, which per-run token
budgets need. If **Models** shows **No known price**, the built-in agent
still enforces the [token limit](spend.md#run-limits). SecondShift cannot
apply the per-run spend limit to that model.

Amazon SageMaker endpoints use AWS request signing, not an API key. Put an
OpenAI-compatible proxy such as LiteLLM in front of them.

The key is encrypted in the database. With the built-in agent, the model
gateway reads it for model calls and the control plane reads it for model
discovery. The agent, the sandbox and the model never see it. See [where secrets live](security-model.md#where-secrets-live).

### Agent

An Anthropic or OpenAI key also chooses the agent that runs jobs on it:

| Agent | Keys | |
| --- | --- | --- |
| Built-in | Any | The default. Resumes after a crash. Writes a partial report if it runs out of budget. |
| Claude Code | Anthropic | Doesn't resume after a crash. |
| Codex | OpenAI | Doesn't resume after a crash. Token and spend limits can't stop it early. |

Claude Code and Codex need a runner that [runs them](agent-subscriptions.md#the-agent-images).
Upgrade the runner together with the control plane before choosing one.

**These agents get the key itself.** The control plane seals it to the runner,
which hands it to the agent's container for the run and never writes it to
disk. The model has no tool that can read it, and repository commands run in
a separate sandbox without it. A flaw in the CLI, or a compromised runner,
could still expose it, and it works anywhere until you revoke it. Use a key
made only for SecondShift, with a spend limit set at the provider.

- **Limits.** The CLI reports its usage, and SecondShift prices it at list
  price. Claude Code stops soon after a run reaches its token or spend limit.
  Codex reports usage only when it finishes, so only its time and tool call
  limits stop it early.
- **Models.** SecondShift starts the CLI with the default model, and keeps
  Claude Code's own small requests on it. The gateway can't check these calls
  against **Allowed models**.
- **Check** tries the key and the model directly. It doesn't start the CLI.

### Default and allowed models

Each key has a **Default model**, which runs use, and an optional list of
**Allowed models**. When the list is set, the gateway refuses a call to any
other model. Leave it empty to allow any model the provider offers.

### Effort

**Effort** sets how hard the model works: **Low**, **Medium**, **High** or
**Extra high**. Higher effort takes longer and uses more tokens. **Default**
sends nothing, so the model's own default applies. Set it on an API key's form,
or under **Model** on a subscription's menu. An owner can choose another effort
for one job on the job's page. `.secondshift.yaml` cannot set it.

A run keeps the effort it was planned with, and its page shows it. Queued and
running runs don't change.

Not every model takes every level. The check after you save tries the effort
with the default model, so a level the provider refuses shows there. It isn't
repeated for a job's own effort. Some OpenAI-compatible servers, and Claude Code
with an older model, ignore a level they don't support and say nothing.

A runner older than the server refuses runs with an effort. Upgrade it first.

### Cost

Runs on an API key show their cost on the job page and in **Runs**, next to
their tokens. **Overview** totals the last seven days, and **Spend** shows this
month by job. Each run stops at its
[token and spend limits](spend.md#run-limits), $2.00 by default. Codex is the
[exception](#agent). Once the month's spend reaches the workspace's
[monthly limit](spend.md#monthly-limit), new runs on an API key don't start. Runs
already going finish, so the total can end above it. Costs are estimates, so set a
spending limit with the provider too.

## Subscriptions

We recommend **Add subscription** only for a private workspace you use alone.
Every job can use your plan’s allowance, including runs another admin starts.
For shared workspaces or production jobs, use an organization-managed API key
or a local model.

Claude Max, Ultra and Team plans include
[monthly API credits](agent-subscriptions.md#api-credits-in-claude-plans) that
an Anthropic API key can use.

Each login can cap how many runs use it a day. See
[Agent subscriptions](agent-subscriptions.md) for setup, plan terms and how
these runs are isolated.

## Keep data local

The model provider receives what a run sends it, including repository content
the agent reads. Running SecondShift on your own server does not change that.
Where content must stay with you, connect an OpenAI-compatible model you host
yourself, such as one served by vLLM or Ollama. A server calls only public
HTTPS addresses, so give the model one on infrastructure you control.
`secondshift up` on one machine also accepts a local address, such as
`http://localhost:11434/v1`.
