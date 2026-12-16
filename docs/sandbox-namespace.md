# Namespace

[README](../README.md) · [Sandbox backends](sandbox-backends.md) · [Runners](runners.md) · [Security model](security-model.md#remaining-risks)

With this backend, the runner runs each session's sandbox on its own
[Namespace](https://namespace.so) VM and deletes the VM when the session ends.
Repository code runs on Namespace's machines instead of yours, and you don't
need gVisor.

## Set it up

1. Create a Namespace workspace just for SecondShift.
2. In it, create a token that can create and destroy instances.
3. Add the backend and the token to the runner's `runner.env`, then restart
   the runner:

```sh
SECONDSHIFT_RUNNER_SANDBOX_BACKEND=namespace
SECONDSHIFT_RUNNER_NAMESPACE_TOKEN=...
```

The runner checks the token when it starts, so a wrong one shows up right
away.

## What happens during a run

When a session starts, the runner creates a VM and connects to it over SSH. It
copies the repository and the other folders the run needs to the VM. When the
run ends, it copies the workspace and outputs back and works out the changes
on its own side.

Expect about 10 seconds to start a session, mostly spent creating the VM, and
a round trip to the VM's region for each command.

Each VM gets:

- no network.
- a token that can't do anything in your Namespace workspace. Namespace's
  default would let it create VMs and run commands in them.
- a deadline. Namespace deletes the VM
  `SECONDSHIFT_RUNNER_NAMESPACE_SESSION_MINUTES` after it starts, so nothing
  is left running if the runner goes down.

## Not supported yet

- Setup commands, Claude Code and Codex. A Namespace runner offers the
  built-in agent only, and a job with setup commands fails.
- Private sandbox images. The VM pulls images itself, so they must be public
  or reachable from Namespace.

## Settings

Set these in the runner's `runner.env`.

| Variable | Default | Sets |
| --- | --- | --- |
| `SECONDSHIFT_RUNNER_SANDBOX_BACKEND` | `docker` | `namespace` for this backend |
| `SECONDSHIFT_RUNNER_NAMESPACE_TOKEN` | Unset | Required. A token that can create and destroy instances. It stays on the runner |
| `SECONDSHIFT_RUNNER_NAMESPACE_REGION` | `us` | The region for the API and the VMs |
| `SECONDSHIFT_RUNNER_NAMESPACE_CPUS` | `2` | CPUs for each VM |
| `SECONDSHIFT_RUNNER_NAMESPACE_MEMORY_MB` | `4096` | Memory for each VM, in whole GiB |
| `SECONDSHIFT_RUNNER_NAMESPACE_SESSION_MINUTES` | `150` | How long a VM can live. Keep it longer than your longest run |

The sandbox limits in [Sandbox and compute](sandbox.md#server-settings) still
apply inside the VM.
