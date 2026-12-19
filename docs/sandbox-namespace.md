# Namespace

[README](../README.md) · [Sandbox backends](sandbox-backends.md) · [Runners](runners.md) · [Security model](security-model.md#remaining-risks)

With this backend, the runner runs each session's sandbox on its own
[Namespace](https://namespace.so) VM and deletes the VM when the session ends.
Repository code runs on Namespace's machines instead of yours, and you don't
need gVisor.

## Set it up

1. Create a Namespace workspace just for SecondShift.
2. In it, create a token for the runner with
   `nsc`, Namespace's CLI:

   ```sh
   nsc token create --name secondshift-runner \
     --expires_in 365d \
     --grant '{"resource_type":"instance","resource_id":"*","actions":["create","destroy","get","list","ssh"]}' \
     --grant '{"resource_type":"tenant","resource_id":"*","actions":["get"]}' \
     -o json
   ```

   The token is the `bearer_token` in the output. The runner gives each VM
   permission to read the workspace and nothing more, so the token needs
   `tenant` `get` too. Without it, Namespace refuses every VM.
3. Add the backend and the token to the runner's `runner.env`, then restart
   the runner:

```sh
SECONDSHIFT_RUNNER_SANDBOX_BACKEND=namespace
SECONDSHIFT_RUNNER_NAMESPACE_TOKEN=...
```

The runner checks the token when it starts, so a wrong one shows up right
away. Before the token expires, create a new one and replace it.

## SSH over secure WebSockets

By default, the runner uses the direct SSH gateway. If outbound TCP port 22
times out, a runner built with WebSocket support can use Namespace's managed
SSH service over HTTPS (port 443). The original control token is still required.

Create a separate, short-lived token in the dedicated SecondShift workspace.
The [ingress access grant](https://namespace.so/docs/security/permissions)
covers exposed services on **every instance in that workspace**.

```sh
nsc token create --name secondshift-ingress --expires_in 7d \
  --grant '{"resource_type":"ingress","resource_id":"*","actions":["access"]}' \
  -o token
```

Store the result as `SECONDSHIFT_RUNNER_NAMESPACE_INGRESS_TOKEN` on the runner
only. Seal it in the hosting service and redeploy the runner. Replace the
credential before it expires or remove it to return to direct SSH.

The runner uses the VM-specific endpoint returned by Namespace, verifies TLS,
and pins the guest SSH host key obtained over that authenticated connection.
The direct gateway has a different host key. Neither transport grants the
command sandbox network access.

## Railway

On a verified Railway trial, the runner reached the Namespace API but
outbound SSH on port 22 timed out. With the managed WebSocket transport,
a read-only task ran inside a Namespace VM, reported the correct README
byte count and saved its report to a private bucket. The dashboard retrieved
the complete report and Namespace destroyed the VM.

We tested a runner built from source. The published 0.2.0rc3 image only
supports direct SSH. To repeat the test with published images, use the
[Railway guide](../.railway/README.md) once the recipe pins the next release
candidate with WebSocket support.

## A new server

[`compose.hosted.yaml`](../compose.hosted.yaml) runs SecondShift on one host
with every sandbox on Namespace. Follow
[A server with every sandbox on Namespace or E2B](sandbox-backends.md#a-server-with-every-sandbox-on-namespace-or-e2b)
with `SANDBOX_BACKEND=namespace`. After generating the env files, add the token
to `runner.env`:

```bash
echo "SECONDSHIFT_RUNNER_NAMESPACE_TOKEN=..." >> deploy/hosted/runner.env
```

Claude Code, Codex and setup commands then work with nothing more to set up.

## What happens during a run

When a session starts, the runner creates a VM and connects to it over SSH. It
copies the repository and the other folders the run needs to the VM. When the
run ends, it copies the workspace and outputs back and works out the changes
on its own side.

Expect about 10 seconds to start a session, mostly spent creating the VM, and
a round trip to the VM's region for each command.

Each VM gets:

- the smallest size that fits the sandbox. It has the sandbox's CPUs, and its
  memory plus 2 GiB for Docker and the VM's own system. A run with Claude Code
  or Codex gets the sandbox's memory twice, once for the agent. The default
  sandbox limits give 2 CPUs and 4 GiB, or 8 GiB with Claude Code or Codex.
  Change the size with [the sandbox limits](sandbox.md#server-settings).
- no network, apart from the package registries when the job has setup
  commands, and the provider when Claude Code or Codex runs the job. See
  [Setup commands](#setup-commands) and [Claude Code and Codex](#claude-code-and-codex).
- a token that can't do anything in your Namespace workspace. Namespace's
  default would let it create VMs and run commands in them.
- a deadline: the run's time limit, plus time for its setup commands and half
  an hour to spare. Namespace deletes the VM then, so nothing is left running
  if the runner goes down.

## Setup commands

[Setup commands](runners.md#setup-commands) work with nothing to configure.
The runner starts the setup proxy on the session's VM, and each command
reaches the package registries through it, as on Docker. The VM itself can
reach only those registries, for the whole session. The agent's sandbox stays
offline.

The proxy allows the default registries only. A private index doesn't work on
Namespace yet.

## Sandbox images

The VM pulls images from Docker Hub, through Namespace's mirror. It can't
reach any other registry, so every sandbox image must be on Docker Hub. The
default `python` and `python_node` images are.

## Claude Code and Codex

[Subscriptions](agent-subscriptions.md) run on the session's VM too, next to
its sandbox. There's nothing to set up for them. On the VM, the runner starts:

- the CLI in [Docker's image of it](agent-subscriptions.md#the-agent-images),
  pulled when the session starts.
- the egress proxy, which lets it reach only its provider.
- a small inbox for its tool calls. The VM can't reach the runner, so the
  runner keeps the inbox's input and output open over its SSH connection. It
  reads each call there, and the worker answers it as on any runner. Nothing
  on the VM listens for the runner, and the runner opens no port.

The runner copies the login to the VM for the run. Codex refreshes its login
now and then, so the runner copies a refreshed one back afterwards. Codex runs
with the same login take turns, so two VMs never refresh it at once. Claude
Code's runs don't wait.

A login check runs on a VM of its own, which reaches only the providers. It
takes about a minute, and the check runs in the background.

## Settings

Set these in the runner's `runner.env`.

| Variable | Default | Sets |
| --- | --- | --- |
| `SECONDSHIFT_RUNNER_SANDBOX_BACKEND` | `docker` | `namespace` for this backend |
| `SECONDSHIFT_RUNNER_NAMESPACE_TOKEN` | Unset | Required. A token that can create, reach and destroy instances. See [Set it up](#set-it-up). It stays on the runner |
| `SECONDSHIFT_RUNNER_NAMESPACE_REGION` | `us` | The region for the API and the VMs |
