# E2B

[README](../README.md) · [Sandbox backends](sandbox-backends.md) · [Runners](runners.md) · [Security model](security-model.md#remaining-risks)

With this backend, the runner runs each session's sandbox in its own
[E2B](https://e2b.dev) sandbox, a Firecracker VM, and kills it when the session
ends. Repository code runs on E2B's machines instead of yours, and you don't
need gVisor.

## Set it up

1. Create an E2B team just for SecondShift, and an API key in it.
2. Add the backend and the key to the runner's `runner.env`:

   ```sh
   SECONDSHIFT_RUNNER_SANDBOX_BACKEND=e2b
   SECONDSHIFT_RUNNER_E2B_API_KEY=...
   ```

3. Build the template every sandbox starts from, with the runner's settings.
   With Compose, using the `dc` shortcut of your deployment:

   ```sh
   dc run --rm --no-deps runner python manage.py e2b_template \
     --settings=secondshift.config.settings.runner
   ```

   It installs Docker on Ubuntu and pulls every image the runner uses into
   it: the sandbox images, the proxy's, and Claude Code's and Codex's. A
   session's sandbox can't pull images, so build the template again after
   changing the sandbox images or limits, or upgrading SecondShift. The first
   build takes a few minutes.
4. Restart the runner.

When the runner starts, it checks the key and the template. Each build is
tagged with the images, CPUs and memory it was built for. A runner whose
template was built with others refuses to start until you build it again.

## A new server

[`compose.hosted.yaml`](../compose.hosted.yaml) runs SecondShift on one host
with every sandbox on E2B. Follow
[A server with every sandbox on Namespace or E2B](sandbox-backends.md#a-server-with-every-sandbox-on-namespace-or-e2b)
with `SANDBOX_BACKEND=e2b`. After generating the env files, add the key to
`runner.env` and build the template before starting the server:

```bash
echo "SECONDSHIFT_RUNNER_E2B_API_KEY=..." >> deploy/hosted/runner.env
dc run --rm --no-deps runner python manage.py e2b_template \
  --settings=secondshift.config.settings.runner
```

Claude Code, Codex and setup commands then work with nothing more to set up.

## What happens during a run

When a session starts, the runner creates a sandbox from the template. It
copies the repository and the other folders the run needs to the sandbox
through E2B's API. When the run ends, it copies the workspace and outputs back
and works out the changes on its own side.

Expect about 5 seconds to start a session, and a round trip to E2B for each
command.

Each sandbox gets:

- the template's size. It has the sandbox's CPUs, and twice its memory plus
  2 GiB, so Claude Code or Codex fit beside it. The default sandbox limits
  give 2 CPUs and 6 GiB. Change the size with
  [the sandbox limits](sandbox.md#server-settings), then build the template
  again.
- no network, apart from the package registries when the job has setup
  commands, and the provider when Claude Code or Codex runs the job.
- no DNS server. E2B lets all traffic through to a sandbox's DNS servers,
  which would let a DNS query carry data out. The runner looks up the few
  names the proxies reach and pins them in the proxies' containers.
- no way in. Its URLs need E2B's own token, and nothing on its loopback is
  served.
- a timeout: the run's time limit, plus time for its setup commands and half
  an hour to spare. E2B kills the sandbox then, so nothing is left running if
  the runner goes down. E2B's Hobby plan allows an hour at most, so a
  session there must fit in that. Pro allows 24 hours.

## Setup commands

[Setup commands](runners.md#setup-commands) work with nothing to configure.
The runner starts the setup proxy in the session's sandbox, and each command
reaches the package registries through it, as on Docker. The VM can reach those
registries throughout the session, plus provider hosts for Claude Code or Codex. The agent's sandbox
stays offline.

The proxy allows the default registries only.

## Claude Code and Codex

[Subscriptions](agent-subscriptions.md) run in the session's sandbox too, next
to its command sandbox, as on [Namespace](sandbox-namespace.md#claude-code-and-codex).
The runner starts the egress proxy, which lets the agent reach only its
provider, and a small inbox for its tool calls. The runner keeps the inbox's
input and output open through E2B's API. Nothing in the sandbox listens for
the runner, and the runner opens no port.

A login check runs in a sandbox of its own, which reaches only the providers.

## Settings

Set these in the runner's `runner.env`.

| Variable | Default | Sets |
| --- | --- | --- |
| `SECONDSHIFT_RUNNER_SANDBOX_BACKEND` | `docker` | `e2b` for this backend |
| `SECONDSHIFT_RUNNER_E2B_API_KEY` | Unset | Required. An API key for the E2B team. It stays on the runner |
| `SECONDSHIFT_RUNNER_E2B_TEMPLATE` | `secondshift-sandbox` | The template `e2b_template` builds and sessions start from |
