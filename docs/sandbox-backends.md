# Sandbox backends

[README](../README.md) · [Runners](runners.md) · [Sandbox and compute](sandbox.md) · [Security model](security-model.md#remaining-risks)

A runner runs each job's commands in a sandbox. The sandbox backend decides
where that sandbox runs: on the runner's own host with Docker, or on a fresh
Namespace VM for each session. You set it for each runner with
`SECONDSHIFT_RUNNER_SANDBOX_BACKEND`.

Your jobs get the same sandbox either way: a fresh container with no network
and no credentials, and capped memory, CPU and processes.
[Sandbox and compute](sandbox.md#the-command-sandbox) has the details.

| | [Docker and gVisor](sandbox-docker.md) | [Namespace](sandbox-namespace.md) |
| --- | --- | --- |
| Setting | `docker`, the default | `namespace` |
| Where commands run | The runner's own host | A fresh Namespace VM for each session |
| What keeps runs apart | gVisor, a separate kernel for each sandbox | A separate VM for each session |
| What you install | Docker and gVisor | Nothing. You need a Namespace token |
| Setup commands | Yes | Yes |
| Sandbox images | Any registry | Docker Hub only |
| Claude Code and Codex | Yes | Not yet |
| Extra time | None | About 10 seconds to start a session, and a round trip to the VM for each command |

## Which one to pick

Pick Docker and gVisor if you have a Linux host for the runner, or your jobs
use Claude Code or Codex. It's the default, and the
[Compose deployment](production-deployment.md) sets it up for you.

Pick Namespace if you'd rather keep repository code off your own machines, or
can't install gVisor. For now it suits jobs that use the built-in agent.

To see what your runners use, open **Settings → Server**. Each runner's card
shows its own as well.
