# Docker and gVisor

[README](../README.md) · [Sandbox backends](sandbox-backends.md) · [Runners](runners.md) · [Deploy](production-deployment.md)

This is the default backend. The runner starts each sandbox with Docker on its
own host and mounts the job's folders straight into it, so nothing is copied.

## gVisor

On a server, sandboxes run under gVisor's
[`runsc` runtime](https://gvisor.dev/docs/user_guide/install/). gVisor gives
each sandbox its own kernel, which runs as an ordinary process, so code in the
sandbox barely touches the host's kernel.

Install it on the runner's host, then check that it works:

```bash
docker run --rm --runtime=runsc hello-world
```

The [Compose deployment](production-deployment.md) and
[added runners](runners.md#add-a-runner) already set
`SECONDSHIFT_RUNNER_RUNTIME=runsc`. If gVisor is missing, the runner tells you
at startup and doesn't start.

Under gVisor, a command that runs out of memory ends the whole sandbox, and
the run fails with "The sandbox ran out of memory."

## Plain Docker for a trial

`secondshift up` uses plain Docker, so trying SecondShift on your own machine
needs only Docker. Sandboxes then share your machine's kernel. The runner
still applies a seccomp profile, drops every capability and sets
`no-new-privileges`. Plain Docker is for one machine you trust. A server
needs gVisor.

## Settings

Set these in the runner's `runner.env`.

| Variable | Default | Sets |
| --- | --- | --- |
| `SECONDSHIFT_RUNNER_SANDBOX_BACKEND` | `docker` | This backend |
| `SECONDSHIFT_RUNNER_RUNTIME` | `runsc` | The Docker runtime for sandboxes. `docker` only on one machine |

Sandbox limits and images work the same on every backend. See
[Sandbox and compute](sandbox.md#server-settings).
