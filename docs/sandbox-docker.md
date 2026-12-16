# Docker and gVisor

[README](../README.md) · [Sandbox backends](sandbox-backends.md) · [Runners](runners.md) · [Deploy](production-deployment.md)

The default backend. The runner starts each sandbox on its own host's Docker,
and the sandbox mounts the runner's folders directly.

## gVisor

On a server, every sandbox runs under gVisor's
[`runsc` runtime](https://gvisor.dev/docs/user_guide/install/). gVisor gives
each sandbox its own kernel, which runs as an ordinary process. The host kernel
sees only the few calls gVisor makes. Install it on the runner's host and check
it works:

```bash
docker run --rm --runtime=runsc hello-world
```

A runner on a server refuses to start unless `SECONDSHIFT_RUNNER_RUNTIME` is
`runsc`, and refuses again if Docker has no `runsc` runtime registered. The
[Compose deployment](production-deployment.md) and
[added runners](runners.md#add-a-runner) set it for you.

Under gVisor, a command that runs out of memory ends the whole sandbox, and
the run fails with "The sandbox ran out of memory."

## Plain Docker

`secondshift up` runs sandboxes on plain Docker, so a trial needs nothing
besides Docker. Every system call a sandbox makes then reaches the host's
kernel. The runner narrows that with a seccomp profile, no capabilities and
`no-new-privileges`, and refuses to start if Docker reports no seccomp support.
Plain Docker is allowed only on one machine, in local and development mode.

## Settings

Set these in the runner's `runner.env`.

| Variable | Default | Sets |
| --- | --- | --- |
| `SECONDSHIFT_RUNNER_SANDBOX_BACKEND` | `docker` | This backend |
| `SECONDSHIFT_RUNNER_RUNTIME` | `runsc` | The Docker runtime for sandboxes. `docker` only on one machine |

The sandbox's limits and images are the same on every backend. See
[Sandbox and compute](sandbox.md#server-settings).
