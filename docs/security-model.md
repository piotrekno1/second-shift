# Security model

[README](../README.md) · [Architecture](architecture.md) · [Control](control.md) · [Server configuration](server-configuration.md)

This page describes what a run can reach, where each secret lives, and the
risks that remain.

## Trust

| Party | Trusted | Why |
| --- | --- | --- |
| Server operator | Yes | Runs the servers, sets the sandbox image, runtime and limits. |
| Workspace owner | Yes | Connects services, chooses tools, approves jobs, decides who joins. |
| Workspace admin | Partly | Runs and schedules approved jobs, changes run limits. Cannot add connections or approve access. |
| Workspace member | Partly | Views jobs and runs. Can read trigger payloads stored with runs. |
| API token | Partly | Acts as its creator, at most `run` access. Never takes owner actions. |
| Repository content | No | Anyone who can merge to the repository controls it. |
| Model output | No | Repository content and tool results can steer it. |
| Tool results | No | They come from outside services. |

A merged change to `.secondshift.yaml` can request access. It cannot choose a
credential or endpoint, use a tool the owner did not allow, loosen a tool
restriction, or change the sandbox.

Whether a request also needs an owner's approval is set on each connection with
**Require approval for each job**. It is off for new connections. Then merge
rights on a connected repository are the gate: anyone who can merge can give a
job any of the connection's allowed tools. Connections created before this
setting existed keep requiring approval.

## What a run can reach

A run can use three things. Nothing else is reachable from it.

1. **The sandbox.** Commands run in a container started with `--network=none`,
   a read-only root filesystem, all Linux capabilities dropped, an unprivileged
   user, and limits on memory, CPU and processes. It holds a copy of the
   repository at the run's commit and no credentials. The runner's
   [sandbox backend](sandbox-backends.md) keeps it apart from other runs,
   with gVisor or a fresh VM for each session. When the agent finishes, the runner stops the
   sandbox. It then keeps the files the agent saved in `/outputs`. Links and
   other special files there are skipped. Runs that publish changes also keep
   the agent's file changes as a patch. The runner compares the workspace
   against a record of the commit kept outside the sandbox, so the agent cannot
   change it.

   Before the agent starts, a job's [setup commands](repository-configuration.md#setup-commands)
   may install dependencies, if the server allows setup. Each runs in its own
   container with the same flags, on an internal network whose only way out is
   a proxy for package registries. It sees only the repository at the run's
   commit, which whoever can merge already controls. No trigger payload, tool
   result or model output has entered the run yet, so no model can be steered
   while the network is open. The agent's first command closes setup for good.
   A registry also accepts uploads, so setup could publish repository content.
   The proxy checks the host name a connection asks for but can't see the
   request inside, and the CDN in front of PyPI can answer for other sites
   there. So setup could send that content to one of them too.
   That is content anyone who can merge can already read.

   A [fix from a review](repository-configuration.md#request-a-fix-from-a-finding)
   is the one run whose setup sees code that isn't merged. The commands come from
   the merged review job, but they run on the pull request's commit, so its author
   controls the dependency files and build scripts they use. That code runs in the
   setup container, with no credentials and only the package registries in reach.
   Fixes are refused for forks, so the author can already push to the repository
   and read it. An owner or admin sees the commands and confirms each fix.
2. **The model.** The built-in agent reaches the model provider only through
   the gateway. A run authenticates with its own token, which only works while
   that run is active. The gateway forwards only a fixed list of provider paths
   and cuts the run off once it reaches its token or spend limit. Claude Code and Codex
   run in an agent container on the runner instead. It reaches the provider
   with a person's login or an API key, through an egress proxy that allows only the
   provider's hosts. See [Agent subscriptions](agent-subscriptions.md).
3. **The tool broker.** Each MCP or API call is checked against the run's frozen
   execution plan, the job's grant, and the connection's allowed tools.
   Arguments must match the tool's schema and the owner's
   [tool restrictions](#tool-restrictions). Calls leave from the control
   plane, never from the sandbox or the agent container, and reach only public
   HTTPS addresses in production.

Webhook reports are sent after the run by the worker. The model does not choose
the destination or call the webhook.

Draft pull requests are published the same way. After the sandbox stops, the
worker applies the stored patch to the run's commit and pushes it with a
short-lived write token. The token never reaches the sandbox or the model. The
patch cannot hold a credential either, since none ever enter the sandbox.
Issues work the same way. The agent only proposes them through a tool, and the
worker opens them after the run with a token limited to the repository's
issues. A review's comment is posted by the worker too, with a token limited to
the repository's pull requests. It goes only to the pull request that started the
run, and the model cannot choose another. The commit status that shows the review
with the pull request's checks uses its own App token, limited to the repository's
commit statuses. A personal access token can't be narrowed, so there it is used with
all its permissions. Its text comes from SecondShift, never from the model.

## Where secrets live

All credentials are encrypted in the database with `SECONDSHIFT_ENCRYPTION_KEY`.

| Secret | During a run, decrypted by | Never reaches |
| --- | --- | --- |
| Model provider key, built-in agent | The gateway for model calls and the control plane for model discovery | The agent loop, the sandbox, the model |
| Model provider key, Claude Code or Codex | The control plane, to seal it for the runner. The runner, for its agent container. Not kept on disk | The sandbox, the model, plans, logs, API responses |
| MCP and API credentials | The control plane for connection checks and the broker for tool calls | The sandbox, the model, audit events |
| OAuth refresh tokens | The worker, when a token expires | The sandbox, the model |
| Webhook URL | The worker, when delivering | The sandbox, the model |
| GitHub App key and secrets | The web app and worker, to make short-lived tokens and check events | The sandbox, the model, API responses, the runner |
| Webhook trigger secret | The web app, to check a request | The sandbox, the model. Shown once |
| Gateway run token | Held by the built-in agent for one model call | The sandbox. Only its hash is stored |
| Subscription login | The control plane, to seal it for the runner. The runner, for its agent container | The sandbox, plans, logs, API responses |
| Broker run token | Held by the agent container for one run | The sandbox. Only its hash is stored |
| Runner service token | The web app, gateway and worker, for each call to that runner | The sandbox, the model, other runners |

The built-in agent and the broker run in the same worker process. The model
never receives MCP or API credentials, but no process boundary separates them
from the agent loop. The web app, gateway and worker also share the encryption
key, so a compromise of any of them exposes every stored credential. The runner
and the sandbox do not have the key. The runner does keep the login file of
each subscription login that has run on it. Runs that share a login share only
that file. Each Codex run's state, logs and memories end with the run.

Each runner has its own service token, and SecondShift refuses one that
another runner already uses, so a runner that is taken over can't call the
others. A runner added on another host needs `https://`, unless the operator
allows plain HTTP for a private network. Logins are sealed only to the
provisioning key pinned for a runner the first time SecondShift reaches it. A
runner that later answers with another key gets no login.

Audit events record the tool name and the connection, never the arguments,
credentials, or responses. A failed call can also keep the start of the
service's error message (see [Step details on the timeline](#step-details-on-the-timeline)).

### Step details on the timeline

A run's timeline keeps more than a label for two kinds of step, so you can
see what went wrong without rerunning the job:

- **Sandbox commands.** Each command the agent ran with `run_command` or
  `run_shell`. When a command fails, the end of its output too, where the
  error usually is. Reading, writing and editing files keep only the file
  name, never the content. Output of a command that succeeded is never kept.
- **Failed tool calls.** What kind of failure it was (the service returned an
  error, no answer in time, the credential was refused, or the service could
  not be reached), and the start of the service's own error message. A call
  that worked keeps no part of the response. An HTTP API call that answers
  with an error status is shown as failed.

- **What it can contain.** The sandbox has no credentials, so SecondShift's own
  secrets can't appear in a command. A command line is model output, and it
  can quote repository content or data the model got from a connected
  service. A failed command's output can show repository content. A service's
  error message can echo what the agent asked for. The connection's
  credential is removed from it before anything else happens.
- **Redaction.** Before saving, SecondShift replaces common token shapes (GitHub,
  GitLab, OpenAI, Anthropic, Slack and AWS keys, JWTs, `Bearer` and `Basic`
  values, private key blocks), passwords in URLs, and the value of anything
  named like a secret, such as `password=` or `api_key:`, with `[redacted]`.
  This is best effort. It can't recognise every secret.
- **Caps.** A command line keeps its first 500 characters. A failed command
  keeps its last 20 lines, at most 1,500 characters. A run keeps the output of
  its first 40 failed commands. A service's error message keeps its first 300
  characters.
- **Who sees it.** The same people who can see the run, in the dashboard and
  through the MCP `get_run` tool. It is never sent in notifications or
  delivered reports, and it is deleted with the run.
- **Turning it off.** Set `SECONDSHIFT_RECORD_STEP_DETAILS=false` in the worker
  and gateway. Runs after that keep a label, the exit code and the kind of
  failure, but no command line, output or error message.

## Who grants what

A tool becomes available to a run only when all of these hold:

- the job's committed configuration requests it, or a one-off task selects it,
- the owner allowed it on the connection,
- the owner approved the job's request, or the connection does not require
  approval,
- it was in the execution plan when the run started.

Without approval, a request is granted at sync when every tool it asks for is
allowed on the connection. A request for any other tool waits for an owner.
Turning approval back on keeps existing grants, and new or expanded requests wait
again. An owner's denial is never overridden.

Teams that turn approval off and want a specific reviewer can require one with
a `CODEOWNERS` entry for `.secondshift.yaml`:

```text
/.secondshift.yaml @your-org/platform-owners
```

Revoking a grant or a connection takes effect at the next tool call, and the
run fails. A run that requests a missing required grant fails before it starts.
Requesting more tools in the repository needs a new approval when the
connection requires one.

GitHub and Sentry offer only read tools that SecondShift allowlists, limited to
the job's repository or the chosen Sentry organization. For custom MCP servers
and HTTP APIs, the owner's tool choice and [tool restrictions](#tool-restrictions)
are the limit. The access review marks tools that may change data.

## Securing MCP and API calls

Every MCP or API call passes these layers, from the widest to the narrowest.
The owner or SecondShift sets each one. The repository sets none of them.

| Layer | Set by | What it limits |
| --- | --- | --- |
| Credential | Owner, when connecting | Everything the service lets the token do |
| Allowed tools | Owner, on the connection | Which tools any job may use |
| Job approval | Owner, when the connection requires it | Which of those tools this job gets |
| Tool restrictions | Owner, in the job's access review | Which argument values this job may send |
| Built-in scoping | SecondShift, for GitHub and Sentry | The job's repository, or the chosen Sentry organization |
| Broker checks | SecondShift, on every call | The run's frozen plan, the grant, and the tool's schema |

To secure a job that uses a tool that changes data, follow the steps in
[Services](services.md): use the narrowest credential, allow only the tools
jobs need, require approval, and restrict the arguments that pick a target.

### Tool restrictions

An owner can narrow how one job calls an approved tool: always send a fixed
value, allow only some values, cap a number, or refuse an argument. The model
sees the tool's schema with the restrictions applied, and the broker enforces
them. A call that breaks one never reaches the service, and the run fails with
a **Tool restriction** error. Restrictions are copied into each run's plan when
it starts, and `.secondshift.yaml` cannot set them. See
[restrict arguments](services.md#restrict-arguments) for the rules.

## Industry guidance

Security reviews often ask how an agent platform maps to published guidance.
This section maps SecondShift to three sources. It is a map, not a
certification.

### Separation of duties

[NIST SP 800-53](https://doi.org/10.6028/NIST.SP.800-53r5) control AC-5 asks
an organization to separate duties and set access to support that. ISO 27001
and SOC 2 ask for the same. In many agent tools, whoever merges the config also
grants the agent its access and secrets. GitHub notes that
[anyone with write access](https://docs.github.com/en/actions/reference/security/secure-use)
to a repository can read its Actions secrets.

SecondShift splits these roles. A repository requests tools. An owner
connects services, allows tools, approves jobs and restricts arguments. An
admin runs and schedules jobs but cannot grant access. See [Trust](#trust).
An owner can let merge rights grant a connection's allowed tools by turning
off **Require approval for each job**. Turning it back on makes new requests
wait again.

### OWASP Excessive Agency

[OWASP LLM06:2025](https://genai.owasp.org/llmrisk/llm062025-excessive-agency/)
lists ways to stop an agent from doing more than it should.

| OWASP mitigation | In SecondShift |
| --- | --- |
| Limit the tools an agent can call | A job gets only the tools it requests and an owner allows |
| Limit what each tool can do | [Tool restrictions](#tool-restrictions) fix, limit or refuse arguments |
| Avoid open-ended tools | The sandbox has no network. Commands cannot reach your services |
| Limit the tool's permissions | The owner ticks the scopes at sign-in. A wider grant is flagged on the connection |
| Authorize outside the model | The broker checks every call against the run's plan and grant |
| Human approval for high-impact actions | Draft pull requests and issues are applied after the run, and pull requests wait for review before CI runs. Write tools on MCP and API connections run at once |
| Rate limits and logging | Each run caps tool calls, turns, tokens and time. Audit events record each call |

### OWASP Top 10 for Agentic Applications

The [2026 list](https://genai.owasp.org/top-10-for-agentic-applications-2026/)
covers risks specific to agents. Two apply most to tool access.

[ASI02 Tool Misuse](https://genai.owasp.org/agentic-applications-2026/asi02-tool-misuse-and-exploitation/)
asks for a policy layer that checks each call and its arguments before it runs,
sandboxes with egress allowlists, and usage budgets. SecondShift has the
broker, the gVisor sandbox with its egress proxies, run limits, and a
[monthly limit](spend.md#monthly-limit) for the workspace.

[ASI03 Identity and Privilege Abuse](https://genai.owasp.org/agentic-applications-2026/asi03-identity-and-privilege-abuse/)
asks to check each privileged step with a central policy engine and to scope
credentials to one task. The broker is that engine. Each run gets its own
gateway and broker tokens, which stop working when it ends. Draft pull
requests and issues use short-lived tokens.

### Not covered yet

- Write tools on MCP and API connections run as soon as the agent calls
  them. [Staging chosen tools](https://github.com/piotrekno1/second-shift/issues/523)
  until a person approves them after the run is planned.
- Stored MCP and API credentials are long-lived. The agent never holds them,
  but a compromise of the control plane exposes them. Reading them from an
  [external credential manager](https://github.com/piotrekno1/second-shift/issues/60)
  is planned.
- Limits apply per run, and a workspace can have a
  [monthly limit](spend.md#monthly-limit) on spend. There are no rate limits per
  tool.
- Audit events live in the application database and follow run retention.
  [Exporting them to your own log system](https://github.com/piotrekno1/second-shift/issues/524)
  is planned.

## Remaining risks

- **On Docker, the sandbox runs on the host's kernel.** Under gVisor, the agent's system
  calls reach gVisor's own kernel, which runs as an ordinary process. The host
  kernel sees only the few calls gVisor itself makes. With plain Docker, every
  call the sandbox may make runs host kernel code, and a kernel bug it can
  reach takes over the host and every other run on it. A seccomp profile, dropped
  capabilities and `no-new-privileges` narrow what it can reach. The runner
  uses the daemon's seccomp profile when set and requests Docker's built-in
  profile when the daemon default is unconfined. It refuses to start if Docker
  reports no seccomp support. Use plain Docker only for trusted, single-tenant
  setups, and keep the host kernel patched either way.

- **A runner on [Namespace](sandbox-namespace.md) holds a Namespace token.** It can create and
  destroy VMs in your Namespace workspace. Use a workspace for SecondShift
  alone. Each VM gets a token limited to reading workspace metadata,
  restricted network access and a deadline. A VM for a job with setup commands can reach the package
  registries for the whole session, not only during setup. Its sandbox stays
  offline, so only code that escapes the sandbox onto the VM could use that.
  The same holds for the provider hosts on a VM whose job runs Claude Code or
  Codex. Namespace runs the VMs, so repository files and their changes pass
  through its machines while a run lasts. So does the run's subscription
  login or API key, which the runner sends to the VM for the run.

- **A runner on [E2B](sandbox-e2b.md) holds an E2B API key.** It can create,
  reach and kill every sandbox in your E2B team. Use a team for SecondShift
  alone. Each sandbox gets no network, no DNS server, no way in and a
  timeout. As on Namespace, a sandbox for a job with setup commands can reach
  the package registries for the whole session, and one whose job runs Claude
  Code or Codex the provider hosts. Its sandbox stays offline, so only code
  that escapes it onto the VM could use that. E2B runs the VMs, so repository
  files, their changes and the run's subscription login or API key pass through
  its machines while a run lasts.

- **Claude Code and Codex come from Docker's images.** The runner pins
  [`sbx/claude-image` and `sbx/codex-image`](agent-subscriptions.md#the-agent-images)
  by digest, so an image changes only with a SecondShift release. You trust
  Docker for what is in them. The agent container still runs as an
  unprivileged user, read-only, with no capabilities, under gVisor on a
  server, and reaches only its provider and the broker.

- **Approved tools can be misused.** A prompt injection in repository content,
  a tool result or a trigger payload can make the model call any approved tool with any arguments
  its schema and restrictions allow. An approved tool that changes data can be used to change
  data the job was not meant to touch.
- **Tool results can carry injected text.** Pull request text and CI job logs
  can be written by anyone who can open a pull request. GitHub masks the
  secrets it knows about in logs, but not values it was never told are secret.
- **Data can leave through approved tools.** The model can put repository
  content into an approved call, for example a search query, and send it to
  that service.
- **The model provider sees the context.** Repository content sent to the model
  leaves your environment unless you use a local provider.
- **Claude Code and Codex hold what they sign in with.** On an API key, the
  agent's container has the key itself during the run. The model has no tool
  that reads it. A flaw in the CLI or a compromised runner could expose it, and
  it then works anywhere until you revoke it. Use a separate key with a spend
  limit set at the provider, or keep the built-in agent, which never sees it.
- **Claude Code and Codex can reach their provider.** The agent container sits
  on an internal network with no route out. It reaches the gateway, and the
  internet only through the egress proxy. The proxy opens HTTPS tunnels only
  to `api.anthropic.com`, `api.openai.com`, `chatgpt.com` and
  `auth.openai.com`, and only to public addresses. The TLS connection inside
  must ask for the same host, so a tunnel can't be opened to one site and used
  to connect to another. The proxy decrypts nothing, so it can't see which site
  the request itself names. Refusing a request for another site on the same CDN
  is up to the provider. A prompt injection could still send data to the
  provider in a model request.
  The CLI's own shell, file and web tools are switched off, and the container holds only its login or key and a run token.
  Protect the runner's `agent-auth` directory and its backups as secrets.
- **The credential sets the reach.** For custom MCP servers and HTTP APIs,
  SecondShift cannot narrow what the credential itself can access. Use the
  narrowest token the service offers.

- **A webhook trigger starts runs for whoever holds its secret.** Each run uses
  tokens and the job's approved tools. Each trigger starts at most its hourly
  cap of runs, 10 by default. Rotate the secret if it may have leaked.
  Pausing the job refuses every request. A request signed without a timestamp header can be
  sent again later, so set the timestamp header when signing.
- **A pull request under review is untrusted text.** Its title, description and
  code can try to steer the agent, such as asking it to report no problems. The
  skill, setup commands and approvals come from the followed branch, so a pull
  request cannot change them. Give a review job only the tools it needs.
  Comments on the pull request reach the agent too, but only from bots and from
  people who can push to the repository. A bot that quotes strangers passes
  their text on.
- **A review comment is model output that others can read.** Text in a pull
  request can steer the report, including to repeat what the job's tools
  returned. Anyone who can read the pull request can read the comment. Do not
  let a job that comments use tools with private data, above all on a public
  repository. Pull requests from forks never start a run.
- **A trigger payload is stored with its run.** Anyone who can view the run
  can read it in the **Agent input**, and the model provider sees it. Keep
  secrets out of what the sender sends, such as alert labels and annotations.

- **A draft pull request is untrusted code.** A prompt injection can make the
  agent write a patch that steals secrets when CI runs it. So the first push
  skips CI, and a person must review the patch before checks run. An owner who
  lets CI run at once for a repository accepts that risk. The GitHub App lacks
  workflow write permission. Personal tokens retain their granted permissions.
  Other files CI runs, such as build scripts and tests, can still change.
- **An issue is model output.** Injected text can steer what the agent files,
  and anyone who can read the repository can read its issues. An issue only
  goes to the run's own repository, at most 10 per run, and names the run
  that opened it when attribution is on.

- **A skill from another repository is someone else's instructions.** Its
  author decides what the agent is told to do. SecondShift pins it to a
  commit, mounts its folder read-only beside the repository, and gives it no
  network and no tools beyond the task's or job's own. A job must pin a full
  commit SHA, so the skill changes only when someone commits a new one. Read a
  skill before you run it, and treat what it asks for as a request, not a
  grant.

Approve only the tools a job needs, restrict the arguments that pick a target,
and prefer read-only credentials.

## Adding a connection type

A new kind of connection must:

- keep its credential outside the sandbox and out of the model's context,
- make every call through the broker, checked against the frozen plan,
- let the owner choose which tools jobs may use,
- refuse endpoints, credentials or scopes from repository configuration,
- send outbound requests through the shared address check.
