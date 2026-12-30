# Sandbox backends

[README](../README.md) · [Runners](runners.md) · [Sandbox and compute](sandbox.md) · [Security model](security-model.md#remaining-risks)

A runner runs each job's commands in a sandbox. The sandbox backend decides
where that sandbox runs: on the runner's own host with Docker, or on a fresh
Namespace or E2B VM for each session. You set it for each runner with
`SECONDSHIFT_RUNNER_SANDBOX_BACKEND`.

Your jobs get the same sandbox either way: a fresh container with no network
and no credentials, and capped memory, CPU and processes.
[Sandbox and compute](sandbox.md#the-command-sandbox) has the details.

| | [Docker and gVisor](sandbox-docker.md) | [Namespace](sandbox-namespace.md) | [E2B](sandbox-e2b.md) |
| --- | --- | --- | --- |
| Setting | `docker`, the default | `namespace` | `e2b` |
| Where commands run | The runner's own host | A fresh Namespace VM for each session | A fresh E2B sandbox, a Firecracker VM, for each session |
| What keeps runs apart | gVisor, a separate kernel for each sandbox | A separate VM for each session | A separate VM for each session |
| What you install | Docker and gVisor | Nothing. You need a Namespace token | Nothing. You need an E2B API key, and build a template |
| Setup commands | Yes | Yes | Yes |
| Sandbox images | Any registry | Docker Hub only | Any registry, built into the template |
| Claude Code and Codex | Yes | Yes, relay enabled automatically | Yes, relay enabled automatically |
| Longest session | No backend limit | Run limit plus setup allowance and 30 minutes | 1 hour on E2B's Hobby plan, 24 hours on Pro |
| Extra time | None | About 10 seconds to start a session, and a round trip to the VM for each command | About 5 seconds to start a session, and a round trip to E2B for each command |

## Which one to pick

Pick Docker and gVisor if you have a Linux host for the runner. It's the
default, and the [Compose deployment](production-deployment.md) requires you to
install gVisor on the host.

Pick Namespace or E2B if you'd rather keep repository code off your own
machines, or can't install gVisor. E2B starts sessions faster and takes images
from any registry, but caps how long a session lasts and needs its template
built again when the images change.

## A server with every sandbox on Namespace or E2B

[`compose.hosted.yaml`](../compose.hosted.yaml) runs SecondShift on one host
with every sandbox on Namespace or E2B. The host needs Docker with the Compose
plugin, but not gVisor. The runner gets no Docker socket and runs as the
image's own user.

Follow [Deploy with Docker Compose](production-deployment.md) with these
changes:

- Use `deploy/hosted` instead of `deploy/production`, and skip gVisor, the runner
  folder, the agent network and setup proxy settings.
- Add `--sandbox-backend namespace` or `--sandbox-backend e2b` to the generator.
  It sets `SANDBOX_BACKEND` in `compose.env`, which overrides the backend in
  `runner.env`.
- Use this shortcut:

  ```bash
  dc() { docker compose -p secondshift --env-file deploy/hosted/compose.env -f compose.hosted.yaml "$@"; }
  ```

- After generating the env files, add the backend's credential to
  `deploy/hosted/runner.env`, as in [Namespace](sandbox-namespace.md#a-new-server)
  or [E2B](sandbox-e2b.md#a-new-server).

| File | Sandboxes run on |
| --- | --- |
| [`compose.production.yaml`](../compose.production.yaml) | Docker and gVisor on the same host |
| [`compose.runner.yaml`](../compose.runner.yaml) | Docker and gVisor on [another host](runners.md) |
| [`compose.hosted.yaml`](../compose.hosted.yaml) | Namespace or E2B |

To see what your runners use, open **Settings → Server**. Each runner's card
shows its own as well.
