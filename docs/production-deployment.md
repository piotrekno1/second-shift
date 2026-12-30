# Deploy with Docker Compose

This single-server example runs SecondShift behind Caddy with HTTPS,
PostgreSQL and private artifact storage (S3 or a local persistent volume). It uses
[`compose.production.yaml`](../compose.production.yaml) on a Linux Docker host.

GitHub repositories are imported through a GitHub App, or a personal access
token. This example targets one
dedicated server and has downtime during updates. It does not provide high
availability.

Prefer to skip server setup? [Deploy on Railway](railway.md) with Namespace VMs.

Kubernetes isn't supported yet. If you'd use it,
[tell us about your setup](https://github.com/piotrekno1/second-shift/issues/748).

## Prepare

Install Docker Engine with the Compose plugin, Git, and gVisor's
[`runsc` runtime](https://gvisor.dev/docs/user_guide/install/). To run
sandboxes on Namespace VMs instead, without gVisor, see
[Namespace](sandbox-namespace.md#a-new-server). Point a DNS hostname at this server
and allow inbound TCP 80/443 (optionally UDP 443 for HTTP/3). Only Caddy
publishes ports. Run these commands on the Docker host, using Bash, from a
checkout of the version you intend to deploy:

```bash
docker run --rm --runtime=runsc hello-world
dc() { docker compose -p secondshift --env-file deploy/production/compose.env -f compose.production.yaml "$@"; }
image=$(sed -n 's/^SECONDSHIFT_IMAGE=//p' deploy/production/compose.env.example)
docker run --rm --user "$(id -u):$(id -g)" \
  -v "$PWD/deploy/production:$PWD/deploy/production" \
  -w "$PWD/deploy/production" "$image" \
  python -m secondshift.config.container_env --hostname secondshift.example.com
mkdir -p /srv/secondshift/runner
```

Use your own hostname. The first line checks gVisor, and `dc` is a shortcut for
the remaining commands. The generator writes private files to
`deploy/production`:

- `compose.env` has your hostname, new database passwords and the release to
  run, in `SECONDSHIFT_IMAGE`. The image supports Linux amd64 and arm64.
- `web.env`, `gateway.env`, `worker.env` and `runner.env` have each service's
  keys and settings. Compose replaces their SQLite defaults with PostgreSQL.

Generate them only once, and keep them for upgrades. The generator never
replaces a file.

The runner keeps its data in `/srv/secondshift/runner`. For another folder, add
`--runner-root` with its absolute path and create that one. The runner sees it
at the same path, because the host's Docker daemon mounts its sandbox
workspaces.

### Storage

Reports go to S3, or to a volume on this server.

**On this server.** Add `--storage filesystem` to the generator, or set
`ARTIFACT_STORAGE=filesystem` in `compose.env`. The S3 settings are then
ignored. Web and worker mount the `artifacts` volume, and the gateway mounts it
read-only.

**In S3.** Create a private bucket and set the `ARTIFACT_` lines in
`compose.env`:

- One credential with `s3:ListBucket` on the bucket and `s3:GetObject`,
  `s3:PutObject` and `s3:DeleteObject` on its objects, for web and worker.
- Another with only `s3:GetObject`, in `ARTIFACT_READ_ACCESS_KEY_ID` and
  `ARTIFACT_READ_SECRET_ACCESS_KEY`. The gateway uses it to read webhook
  payloads for subscription agents.
- For an S3-compatible provider, its HTTPS endpoint, and
  `ARTIFACT_ADDRESSING_STYLE=path` if it needs that.

Put values that contain `$` in single quotes. Use one kind of storage and keep
it, because changing it doesn't move existing reports. The runner and the agent
containers get neither the volume nor the S3 credentials.

### Optional settings

Optionally configure [email](environment-variables.md#email) and
[GitHub sign-in](environment-variables.md#github-sign-in) in `web.env`. Without email, password
reset messages cannot be sent.

## Optional subscription agents

For shared workspaces and production jobs, use an organization-managed API key
or a [local model](models.md). We recommend [personal subscriptions](agent-subscriptions.md)
only for private workspaces used by the subscriber alone.

Claude Code and Codex subscriptions work with nothing to build. The runner
runs each CLI in Docker's own image of it, which each release pins by digest,
and pulls any missing images when it starts. They take about 7 GB. See
[the agent images](agent-subscriptions.md#the-agent-images).

Agents need no DNS. They reach only the egress proxy, at a reserved address,
and the proxy looks up provider names itself. This also suits gVisor, which
can't use Docker's embedded DNS. Agents send their tool calls to the runner
through the proxy, which passes `RELAY_FORWARD_PORT` through to the runner's
relay, so nothing on the agents network reaches the control plane. Set
`AGENT_SUBNET` and `AGENT_PROXY_ADDRESS` together if the default
`172.30.0.0/24` and `172.30.0.3` overlap an existing host route. The address
must be inside the subnet. An `AGENT_GATEWAY_ADDRESS` from an earlier release
is no longer used.

Compose supplies the image to every role and the broker URL to the runner,
including existing installations whose private env files are retained. It
creates an internal network named by `AGENT_NETWORK` (default
`secondshift_agents`) for the agent containers. Only the egress proxy joins it
with them. The rest of SecondShift stays on the application network. Give each
installation on one Docker host a distinct agent network name.

The agent network is internal, so it has no route out. Agent containers send
tool calls through the proxy to the runner's relay. They reach the internet only
through the `agent-proxy` service at `AGENT_PROXY_ADDRESS` (default
`172.30.0.3`, inside `AGENT_SUBNET`). The proxy opens HTTPS tunnels only to
`api.anthropic.com`, `api.openai.com`, `chatgpt.com` and `auth.openai.com`, and
only to public addresses. It also joins the relay network to reach the runner and
a separate egress network for internet access. Run `dc logs agent-proxy` to see each
tunnel it opened or refused. The reason `server_name` means the client asked for
another site inside a tunnel to an allowed host. The runner refuses to start
agents when the agent network isn't internal or no proxy address is set. Built-in CLI tools are
disabled. Repository commands still run in the separate offline gVisor sandbox. Agents receive only their own
login or API key and a run token, never artifact credentials or an artifact directory.

## Setup commands

[Setup commands](repository-configuration.md#setup-commands) are off by
default. To turn them on, uncomment `COMPOSE_PROFILES=setup` and
`SETUP_PROXY_ADDRESS` in `deploy/production/compose.env`, then run
`dc up -d`. Compose starts the `setup-proxy` service on its own internal
network, named by `SETUP_NETWORK` (default `secondshift_setup`, subnet
`SETUP_SUBNET`). The proxy opens HTTPS tunnels only to package registries, and
joins one other network of its own to reach them. Setup containers join the
setup network only, never the agent network. Run `dc logs setup-proxy` to see
each tunnel it opened or refused.

The gateway runs workspace tools for subscription runs, so it needs the
runner URL and token. Files generated by this release already contain them.
For files generated by an earlier release, copy the two lines from `worker.env`
into `gateway.env` without changing them:

```bash
grep -E '^SECONDSHIFT_RUNNER_SERVICE_(URL|TOKEN)=' deploy/production/worker.env \
  >> deploy/production/gateway.env
```

Without them, every workspace tool call in a subscription run fails with "The
approved tool could not complete."

The runner reads its sandbox images only from `runner.env`. Files generated by
this release already contain them. For a file generated by an earlier release,
first remove any `SECONDSHIFT_RUNNER_IMAGE` line. To keep a custom image, add it
back as `SECONDSHIFT_SANDBOX_<NAME>` and point `SECONDSHIFT_SANDBOX_DEFAULT` at
that name after the step below. Then add the defaults once:

```bash
dc run --rm --no-deps runner python -c \
  "from secondshift.config.first_run import default_runner_images as d; print(d())" \
  >> deploy/production/runner.env
```

Without them, the runner refuses to start and says to set
`SECONDSHIFT_SANDBOX_DEFAULT`.

After changing `compose.env` or `gateway.env`, run `dc up -d`, then open
**Models** in a private test workspace and add your own subscription. Verify its login check and a run that reads a
repository file, including a webhook-triggered run that calls
`trigger_payload`. Real provider logins under gVisor require operator
validation; the automated deployment probe uses a deterministic test agent.
See [Agent subscriptions](agent-subscriptions.md) for credential ownership and
execution limits.

## Configure repository access

Choose a fine-grained personal access token (PAT) or a GitHub App. PAT-only
installations do not need any `SECONDSHIFT_GITHUB_APP_*` settings, OAuth callback,
or App registration. GitHub sign-in is separate and optional.

### Personal access token

On **Repositories → Connect GitHub**, paste a fine-grained PAT. Classic tokens
are refused. Use the **Create a fine-grained token on GitHub** link and select only the
repositories this workspace should access. The token needs:

- **Contents: Read-only** for import, checkout and automatic sync.
- **Pull requests**, **Issues**, **Actions** and **Commit statuses: Read-only** for
  GitHub tools. **Pull requests** also covers jobs that review pull requests.
- **Contents** and **Pull requests: Read and write** for draft pull requests.
  Do not grant **Workflows**.

Saving checks the token's identity. After importing, use the connection's
**Check** action to check repository reach and read permissions. PAT write
permissions are confirmed only when publishing a draft. A read-only token can
sync successfully while draft publishing fails.

Tokens are encrypted with the existing application encryption key and stored
in PostgreSQL. Web and worker already share that key; no PAT belongs in env
files, repository configuration or runner settings. Worker polling works
without App credentials and picks up newly added PAT connections without a
restart. Preserve the encryption key during upgrades and restores.

When a token expires or is revoked, choose **Replace token** on **Connections**
and provide a replacement from the same GitHub account. An organization may
require approval before a token can access its repositories. See the
[GitHub access guide](github-app.md#use-a-personal-access-token) for details.

### GitHub App

After the server starts, choose **Create GitHub App** on **Repositories →
Connect GitHub**. It [sets up the App](github-app.md#create-the-app), including
pull request events, and needs no env values. Its credentials are stored in
PostgreSQL, encrypted with the application encryption key.

To manage the credentials yourself instead, register a [GitHub App](github-app.md#register-the-app) with callback URL
`https://secondshift.example.com/github/callback/`, using your hostname.
Enable user authorization during installation, grant read-only repository
contents access, and disable webhooks.

Add the same five values to **both `web.env` and `worker.env`**:

```dotenv
SECONDSHIFT_GITHUB_APP_ID=123456
SECONDSHIFT_GITHUB_APP_SLUG=your-secondshift-app
SECONDSHIFT_GITHUB_APP_CLIENT_ID=Iv1.example
SECONDSHIFT_GITHUB_APP_CLIENT_SECRET=replace-with-client-secret
SECONDSHIFT_GITHUB_APP_PRIVATE_KEY="-----BEGIN RSA PRIVATE KEY-----\n...\n-----END RSA PRIVATE KEY-----"
```

Use the downloaded PEM contents with literal `\n` between lines for the key.
Keep these credentials out of `compose.env`, gateway and runner. GitHub sign-in
is optional and uses separate credentials. The generated web and worker files
already contain the matching private runner URL/token. Retain those values.
The generated HTTP timeouts allow synchronous imports. Caddy's default proxy
configuration imposes no response-header timeout.

## Start

```bash
dc config --quiet
dc up -d
dc ps
dc logs --tail 30 migrate migrate-runner worker runner caddy
dc exec web python manage.py create_workspace "My team"
```

The `migrate` and `migrate-runner` services set up the two databases, then exit.
Web and the gateway wait for `migrate`, the runner waits for `migrate-runner`,
and the worker needs both. If only `migrate-runner` fails, the site can open
but no jobs run.

Open the one-time owner link printed by the last command. Caddy obtains and
renews the HTTPS certificate automatically. Check the public service:

```bash
curl --fail https://secondshift.example.com/-/health/
```

It answers 500 until the worker first reports. Runner startup checks gVisor and
pulls any missing sandbox images, so its first start can take longer. Resolve startup
errors in the logs before using the deployment.

One PostgreSQL instance holds two databases, each owned by a separate login
role without superuser privileges. Web, gateway and worker share `secondshift`,
including DBOS workflow tables. The runner uses only `secondshift_runner`.
Neither login can connect to the other's database. The PostgreSQL administrator
password goes only to the database container. Splitting the application roles
into more databases would break their shared state.

Only the runner receives the Docker socket and runs as root. That socket gives
it control of the Docker host. Use a dedicated, trusted server.
It receives no application keys or S3 credentials. Command sandboxes still run
unprivileged under gVisor without network access.

Each sandbox is limited to 2 GiB of memory with no swap, 2 CPUs and 1024
processes. Threads count as processes. Change these with `SECONDSHIFT_RUNNER_MEMORY`,
`SECONDSHIFT_RUNNER_CPUS` and `SECONDSHIFT_RUNNER_PIDS_LIMIT` in `runner.env`.
Under gVisor, a command that exceeds the memory limit ends the whole sandbox,
and the run fails with "The sandbox ran out of memory."

## Check the server

See what is deployed and whether it works:

```bash
dc exec web secondshift status
```

```text
ok    build     0.4.0 (60ab18ab)
ok    database
ok    cache
ok    worker    0.4.0 (60ab18ab)
ok    gateway
warn  runners   default 0.4.0 (60ab18ab); eu-1 0.3.2 (f4265614), differs from this server
```

It exits 1 when something is down. A different version is only a warning. Add
`--json` for scripts. If web itself is down, look at `dc ps`, then run
`dc run --rm --no-deps web secondshift status`.

| URL | What it answers |
| --- | --- |
| `/-/health/up/` | Does the web process answer? |
| `/-/health/` | Do the database, cache and worker work? Point your uptime monitor here. |
| `/-/status/` | The same checks as `secondshift status`. Only for superusers. |

The health URLs are public and never show the version. Add `?format=json` or
`?format=openmetrics` for scripts and Prometheus. To open `/-/status/`, create a
superuser with `dc exec web secondshift createsuperuser`.

## Import and verify a job

As the workspace owner, open **Repositories → Connect GitHub** and either
connect a fine-grained PAT or authorize the App and grant repository access. Select its branch and import
it. The selected commit must include a valid `.secondshift.yaml` and referenced
skills. Connect the required model provider and services, review capabilities,
and start a manual run. Schedules in the manifest start once it syncs. See the
[GitHub App guide](github-app.md#connect-and-run) for the complete flow.

Confirm the run checks out the expected commit, finishes successfully, and its
report and artifacts are readable. Push a change and verify **Resync** imports
it. Active repositories with automatic sync are also polled by the worker
every five minutes.

The worker keeps a Git mirror of each repository and a size-limited cache of
run snapshots. Both are caches, rebuilt from GitHub when missing. The runner
keeps no repositories. It holds each run's files only while the run lasts.
The configured artifact store holds run inputs and outputs. PostgreSQL stores
metadata, job definitions and history.
A rerun of a commit that a force push removed from GitHub can fail once the
cache no longer has it.

## Runners

This Compose file runs one runner, registered as `default`. To add runners on
other hosts, drain one or remove one, see [Runners](runners.md).

## Update and back up

Back up both PostgreSQL databases, all private env files, the runner directory,
the S3 bucket, and Caddy's named volumes. Preserve the encryption key: saved
credentials cannot be recovered without it. Use PostgreSQL backup tools rather
than copying its live data volume.

The database dumps hold saved credentials encrypted with
`SECONDSHIFT_ENCRYPTION_KEY`, and sign-in passwords only as hashes.
`config.tgz` holds that key and the other server secrets unencrypted.
The runner archive can contain subscription logins and is also a secret backup.
Anyone with the database dumps and encryption key can read saved credentials,
so the backup keeps both secret archives in their own folder. Store
them separately from the data backups, for
example in your password manager or secret store. Without it, saved credentials
can't be restored. Keep the data backups private and off the server too: they
hold repository contents, run history and Caddy's TLS keys.

Run the backup from the checkout, as root:

```bash
deploy/backup.sh
```

It stops SecondShift, backs it up, checks that the backup is readable and
starts SecondShift again. PostgreSQL has to be running. Data goes to
`/srv/secondshift-backups/<date>-<time>` and secrets to
`/srv/secondshift-secrets/<date>-<time>`, in UTC. Change the folders with `--to` and
`--secrets-to`. A folder that ends in `.partial` is from a backup that failed.
Don't restore it. The script works with `compose.production.yaml` and
`compose.hosted.yaml`.

The backup doesn't include an S3 bucket. Rely on your provider's versioning or
replication, or copy it while SecondShift is stopped. Run
`deploy/backup.sh --no-start`, copy the bucket with your provider's tools (for
example `aws s3 sync s3://your-bucket /srv/secondshift-backups/s3`), then run
`dc up -d`.

To restore, use a new server if you can, and keep the old one until you have
checked the result. Install what [Prepare](#prepare) lists and get a checkout of
the release that made the backup. If that release has no `deploy/restore.sh`,
use the first one that does. The backup's own `compose.env` still picks the
version that runs. Copy the data and secrets folders to the server, and restore
the bucket first if it was lost. Then run, as root:

```bash
deploy/restore.sh /srv/secondshift-backups/20261027-082400 /srv/secondshift-secrets/20261027-082400
```

It checks the whole backup before it changes anything, and starts SecondShift
when the data is back. If it stops, it says what state the server is in and
what to do next.

It refuses to run if SecondShift's volumes exist or `RUNNER_ROOT` has files,
because they may hold live data. To reuse a server, first copy its volumes,
`RUNNER_ROOT` and the private env files somewhere safe. Then run `dc down -v`,
which deletes the volumes, and empty `RUNNER_ROOT`.

Sign in and open an earlier run's report to confirm the restore. Update to a
newer release only after it works.

If you start SecondShift with a Compose file of your own on top, pass it to
both scripts with `-f`. They refuse one that renames or replaces SecondShift's
volumes. They don't back up volumes or folders that your file adds.

Before upgrading an existing GitHub App installation to use new GitHub tools
or draft pull requests, update its permissions:

- GitHub tools need **Pull requests**, **Issues**, **Actions** and **Commit statuses:
  Read-only**.
- Draft publishing needs **Contents** and **Pull requests: Read and write**.
- Pull request comments need **Pull requests: Read and write**.
- Review statuses need **Commit statuses: Read and write**.
- Each installation owner must accept the App's changed permissions on GitHub.

Read-only sync needs no write permission. PAT users instead replace or update
their token with the permissions for the features they intend to use. Check
repository access and perform a draft publication after changing permissions;
a successful token save alone does not prove write access. Enable draft pull
requests in the repository settings and, for saved jobs, in the job definition.
GitHub credentials used for source access also serve GitHub tools and publishing;
no runner credential or extra deployment service is needed.

For an update, take a backup and check out the intended release, which can
change the Compose file. Set `SECONDSHIFT_IMAGE` in `compose.env` to that
release version (or digest), and run:

```bash
dc pull
dc stop caddy web gateway worker runner
dc up -d
```

`dc up -d` updates the databases before it starts the new version. Keep the
`dc stop` line, so the old version isn't using a database while it changes. If a
migration fails, the services that need it don't start. Read
`dc logs migrate migrate-runner`, fix the cause and run `dc up -d` again.

Retain private env files and encryption keys; do not rerun the environment
generator. Subscription runs also need the runner
URL and token in `gateway.env`; see
[optional subscription agents](#optional-subscription-agents). The existing PostgreSQL workflow
database remains shared; the separate SQLite workflow file applies only to
SQLite installations.

This update has downtime. Changing an env file also requires `dc up -d` to
recreate its container. PostgreSQL initialization runs only on an empty volume:
editing passwords in the env file does not rotate existing database passwords.
Keep the PostgreSQL major version fixed until you perform a database upgrade.
`dc down` retains named volumes. `dc down -v` deletes them.
