# Sandbox backends

[README](../README.md) · [Runners](runners.md) · [Sandbox and compute](sandbox.md) · [Security model](security-model.md#remaining-risks)

A runner starts every sandbox a run needs. Its sandbox backend decides where
those sandboxes run and what keeps them apart. Each runner sets its own with
`SECONDSHIFT_RUNNER_SANDBOX_BACKEND`. A repository never picks one.

Every backend gives a run the same sandbox: a fresh container with no network,
no credentials, a read-only root filesystem, no Linux capabilities, an
unprivileged user and capped memory, CPU and processes.
[Sandbox and compute](sandbox.md#the-command-sandbox) covers it.

| | [Docker and gVisor](sandbox-docker.md) | [Namespace](sandbox-namespace.md) |
| --- | --- | --- |
| Setting | `docker`, the default | `namespace` |
| Where commands run | The runner's own host | A fresh Namespace VM for each session |
| What keeps runs apart | gVisor, a separate kernel for each sandbox | A separate VM for each session |
| What you install | Docker and gVisor | Nothing. You need a Namespace token |
| Setup commands | Yes | Not yet |
| Claude Code and Codex | Yes | Not yet |
| Extra time | None | About 10 seconds to start a session, and a round trip to the VM for each command |

Choose Docker and gVisor when you have a Linux host for the runner and your
jobs need setup commands, Claude Code or Codex. Choose Namespace when you want
no repository code on your own hosts, or can't install gVisor, and your jobs
use the built-in agent.

**Settings → Server** shows the isolation the runners report. When runners
differ, each runner's card shows its own.
