# Namespace

[README](../README.md) · [Sandbox backends](sandbox-backends.md) · [Runners](runners.md) · [Security model](security-model.md#remaining-risks)

A runner can run its command sandboxes on [Namespace](https://namespace.so)
instead of its own Docker. Each session gets a fresh VM, which the runner
destroys when the session ends. The VM keeps runs apart, so the runner's host
no longer runs repository code, and no host needs gVisor.

## Set it up

1. Create a Namespace workspace for SecondShift alone.
2. Create a token in it that can create and destroy instances.
3. Set the backend and the token in the runner's `runner.env`, then restart
   the runner:

```sh
SECONDSHIFT_RUNNER_SANDBOX_BACKEND=namespace
SECONDSHIFT_RUNNER_NAMESPACE_TOKEN=...
```

At startup the runner checks that Namespace accepts the token, and refuses to
start if it doesn't.

## How a session runs

The runner creates the VM when a session starts and talks to it over SSH.
Before the sandbox starts it copies the workspace, outputs, history and skill
folders to the VM. When the run ends it copies the workspace and outputs back,
and compares the changes itself. Starting a session takes about 10 seconds,
most of it creating the VM. Each command adds a round trip to the VM's region.

Each VM is created with:

- no network. Its egress policy blocks every address, and the sandbox runs
  with no network as well.
- a token that can do nothing in your Namespace workspace. A VM's token can
  otherwise create VMs and run commands in all of them.
- a deadline, `SECONDSHIFT_RUNNER_NAMESPACE_SESSION_MINUTES` after it starts.
  Namespace deletes the VM then, even if the runner never does.

Each VM carries its session's ID as a label. If the runner crashes after
creating a VM, it finds the VM by that label when the session stops.

## Limits

- Setup commands, Claude Code and Codex don't run on Namespace yet. A runner
  on Namespace offers no agents, and a run that needs setup commands fails.
- The VM's Docker pulls sandbox images itself, so they must be public or
  reachable from Namespace.
- Repository files and their changes pass through Namespace's machines while a
  run lasts.

## Settings

Set these in the runner's `runner.env`.

| Variable | Default | Sets |
| --- | --- | --- |
| `SECONDSHIFT_RUNNER_SANDBOX_BACKEND` | `docker` | `namespace` for this backend |
| `SECONDSHIFT_RUNNER_NAMESPACE_TOKEN` | Unset | Required. A token that can create and destroy instances. It is never logged or sent to a VM |
| `SECONDSHIFT_RUNNER_NAMESPACE_REGION` | `us` | The region for the API and the VMs |
| `SECONDSHIFT_RUNNER_NAMESPACE_CPUS` | `2` | CPUs for each VM |
| `SECONDSHIFT_RUNNER_NAMESPACE_MEMORY_MB` | `4096` | Memory for each VM, in whole GiB |
| `SECONDSHIFT_RUNNER_NAMESPACE_SESSION_MINUTES` | `150` | When Namespace deletes a VM the runner never destroyed. Longer than the longest run |

`SECONDSHIFT_RUNNER_RUNTIME` doesn't apply. The sandbox's own limits still
apply inside the VM. See [Sandbox and compute](sandbox.md#server-settings).
