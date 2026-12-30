# Environment variables

Set `SECONDSHIFT_ENV=production` when deploying a server.
For development or tests, use `dev`, `local` or `test`.

Set this variable before starting the process. A local `.env` file cannot
select the environment. Docker's `--env-file` does set it.

To generate the needed env files, run:

```bash
uv run python -m secondshift.config.container_env \
  --hostname secondshift.example.com --directory "$HOME/secondshift-server"
```

This creates four files in `$HOME/secondshift-server`, with production mode,
service names and keys already set. It refuses to overwrite existing files.
In a `deploy/` folder of the checkout, it also writes the `compose.env` for
[Docker Compose](production-deployment.md#prepare).

For local development setup and optional RustFS storage, see
[Contributing](../CONTRIBUTING.md#development).

## Edit the env files

| File | Service |
| --- | --- |
| `web.env` | Dashboard and sign-in |
| `gateway.env` | Internal model requests |
| `worker.env` | Scheduling and job execution |
| `runner.env` | Sandbox execution |

The tables below tell you which files need each setting. Keep the generated
keys and service-specific settings in their original files. After editing a
file, recreate its container to apply the changes. A restart does not reload it.

## Application and public address

| Variable | Services | Meaning and default |
| --- | --- | --- |
| `SECONDSHIFT_SECRET_KEY` | Web, gateway, worker | Required Django signing key. Keep the generated value identical in these three files. |
| `SECONDSHIFT_ENCRYPTION_KEY` | Web, gateway, worker | Required Fernet key for saved credentials. Keep the same value in all three and retain it in backups. |
| `SECONDSHIFT_DATABASE_URL` | Web, gateway, worker | Required shared application database. The generator uses `sqlite:////var/lib/secondshift/control.sqlite3`. For PostgreSQL, use `postgres://secondshift:password@db:5432/secondshift`. |
| `SECONDSHIFT_DB_POOL_MAX_SIZE` | Gateway | With PostgreSQL, the most database connections each gateway process keeps in its pool. Default `20`. A request holds one only while it reads or writes, not while a model answers. |
| `SECONDSHIFT_PUBLIC_URL` | Web, worker | Public HTTPS origin, e.g. `https://secondshift.example.com`. Used for sign-in callbacks and links in reports. No path, query, fragment or embedded credentials. Not needed by gateway. |
| `SECONDSHIFT_ALLOWED_HOSTS` | Web, gateway | Optional comma-separated hostnames, without schemes or ports. Web defaults to the public URL's hostname. The generated gateway file sets `secondshift-gateway`. |
| `SECONDSHIFT_CSRF_TRUSTED_ORIGINS` | Web | Optional extra browser origins, including `https://`. Defaults to the public URL. Normally leave unset. |
| `SECONDSHIFT_LOG_LEVEL` | All | Application log level, e.g. `INFO`, `WARNING` or `DEBUG`. Default `INFO`. |
| `SECONDSHIFT_DEBUG` | Web, gateway, worker | Default `false`. Production refuses `true`. Log verbosity is controlled separately. |
| `SECONDSHIFT_API_TOKEN_MAX_DAYS` | Web | The longest an API token can last. Its creator can choose a shorter time. Lowering it affects only new tokens. Default `90`. |
| `SECONDSHIFT_MCP_RATE_LIMIT` | Web | How many requests to `/mcp` one person can make per minute, across all their API tokens. The dashboard API is not limited by it. Default `300`. |
| `SECONDSHIFT_DATA_DIR` | All | Container-local persistent data directory. Image default `/var/lib/secondshift`. The generated runner file overrides it to the host-mounted runner directory. |

| `SECONDSHIFT_CACHE_URL` | Web, worker | Default `dbcache://secondshift_cache?max_entries=10000`. Also supported: Redis or Valkey, e.g. `redis://cache:6379/0`. |

Changing a database URL does not move existing data. For PostgreSQL, provision
a database and account, then put the same URL in web, gateway and worker before
initializing a fresh installation. Do not reuse that account for the runner.

## Background work and internal services

These settings belong in `worker.env`. The runner URL and token are also
needed by web for GitHub repository imports, and the token is shared with runner:

| Variable | Meaning and default |
| --- | --- |
| `SECONDSHIFT_RUN_CONCURRENCY` | Number of job runs this background-worker process can execute concurrently. Default `2`. It caps runs across all runners, so raise it when you add one. Independent of HTTP server process count. |
| `SECONDSHIFT_RUN_GLOBAL_CONCURRENCY` | Maximum runs executing across all workers sharing the execution queue. Default `0` leaves this unlimited, preserving the per-worker behavior. A positive limit also caps each worker to that number. Applies to scheduled, manual, webhook and ad hoc runs. Restart workers after changing it. |
| `SECONDSHIFT_TASK_QUEUE_LIMIT` | Maximum accepted unfinished ad hoc tasks per repository, including queued and running tasks. Default `100`; must be positive. Identical idempotent retries still return their original run when the queue is full. |
| `SECONDSHIFT_JOB_HISTORY_MAX` | The most earlier reports a job can ask for with `history`. A manifest above it fails to sync. Lowering it also caps jobs already synced. `0` turns history off. Default `5`. |
| `SECONDSHIFT_RUN_SUBAGENTS_MAX` | The most sub-agents one run may start, when its job sets `subagents`. A manifest above it fails to sync. Lowering it also caps jobs already synced. `0` turns sub-agents off. Default `5`. |
| `SECONDSHIFT_RECORD_STEP_DETAILS` | Set in worker and gateway. `true` by default. A run's timeline keeps each command the agent ran in the sandbox, the end of a failed command's output, and the start of a failed tool call's error message, all redacted and capped. Set `false` to keep only labels, exit codes and the kind of failure. See [Step details on the timeline](security-model.md#step-details-on-the-timeline). |
| `SECONDSHIFT_RUN_HISTORY_MAX_CHARS` | Total characters of a job's earlier reports a run starts with, when the job sets `history`. Newest first. What does not fit is cut or left out. Default `65536`. |
| `SECONDSHIFT_WORKFLOW_DATABASE_URL` | Optional DBOS workflow database URL, also needed by web when set. Defaults to `workflows.sqlite3` in `SECONDSHIFT_DATA_DIR` for SQLite; otherwise defaults to `SECONDSHIFT_DATABASE_URL`. Back it up consistently with the application database. |
| `SECONDSHIFT_RUNNER_SERVICE_URL` | Required private runner address. Generated value: `http://secondshift-runner:8002`. The worker keeps this runner registered as `default`. |
| `SECONDSHIFT_RUNNER_SERVICE_TOKEN` | Required auth token of at least 32 characters. Identical in web, gateway, worker and runner. Generated automatically. |
| `SECONDSHIFT_MODEL_GATEWAY_URL` | Required private model endpoint. Generated value: `http://secondshift-gateway:8001`. |

When upgrading an existing SQLite installation that stored DBOS tables in the
application database, stop all SecondShift services and use SQLite's backup
operation to copy that database to `SECONDSHIFT_DATA_DIR/workflows.sqlite3`
before restarting. This preserves queued workflows and their history; the copy
also contains unused application tables. Do not overwrite an existing workflow
database. Changing the URL alone does not migrate workflows. Explicit workflow
URLs remain unchanged, but must point to a different SQLite file from the
application database to avoid dispatch write-lock conflicts.

Other runners are not set by env vars. Register them with
`secondshift runners add`, each with its own token. See
[runners](runners.md#how-runs-are-placed).

Do not publish the gateway or runner ports. The web process needs the runner
URL/token for GitHub imports. It does not need the model gateway endpoint.
The gateway needs the runner URL/token to run workspace tools for subscription
runs. The generated web and gateway role files already contain their runner
configuration. Files generated by 0.1.0b8 or earlier lack it in `gateway.env`.

## Runner and sandboxes

Put these in `runner.env` unless the table names other services:

| Variable | Meaning and default |
| --- | --- |
| `SECONDSHIFT_RUNNER_ALLOWED_HOSTS` | Comma-separated runner hostnames. Generated value `secondshift-runner`. Separate from the dashboard/gateway hosts. |
| `SECONDSHIFT_RUNNER_DATABASE_URL` | Optional runner-only database. Defaults to SQLite in the runner work directory. Can use a separate PostgreSQL database/account. |
| `SECONDSHIFT_RUNNER_WORK_ROOT` | Persistent runner workspace and session directory. The generated absolute path must be mounted at the identical path on the Docker host. |
| `SECONDSHIFT_RUNNER_SANDBOX_BACKEND` | Where sandboxes run: `docker`, the runner's own Docker, or `namespace` or `e2b`, a fresh Namespace or E2B VM for each session. Default `docker`. See [Sandbox backends](sandbox-backends.md). |
| `SECONDSHIFT_RUNNER_RUNTIME` | With the `docker` backend, the Docker runtime for sandboxes. Default `runsc`, which a server requires. `docker` only on one machine. See [Docker and gVisor](sandbox-docker.md). |
| `SECONDSHIFT_RUNNER_NAMESPACE_TOKEN` | Required with the `namespace` backend. A Namespace token that can create, reach and destroy instances. It stays on the runner. See [Namespace](sandbox-namespace.md#set-it-up) for the command that creates it. |
| `SECONDSHIFT_RUNNER_NAMESPACE_TRANSPORT` | `ssh` (default) or [`websocket`](sandbox-namespace.md#ssh-over-secure-websockets) over port 443. WebSockets require the ingress grant on the same Namespace token. |
| `SECONDSHIFT_RUNNER_NAMESPACE_REGION` | Namespace region for the API and VMs. Default `us`. |
| `SECONDSHIFT_RUNNER_E2B_API_KEY` | Required with the `e2b` backend. An API key for the E2B team the sandboxes run in. It stays on the runner. See [E2B](sandbox-e2b.md#set-it-up). |
| `SECONDSHIFT_RUNNER_E2B_TEMPLATE` | The E2B template that the runner's `e2b_template` command builds and sessions start from. Default `secondshift-sandbox`. |
| `SECONDSHIFT_SANDBOX_<NAME>` | A sandbox image that jobs choose with `environment: <name>`, such as `SECONDSHIFT_SANDBOX_PYTHON_NODE` for `python_node`. Set one variable per sandbox. Runner only. Servers require an image pinned by digest. Generated `runner.env` files offer `python` and `python_node`. See [sandboxes](runners.md#sandbox-images). |
| `SECONDSHIFT_SANDBOX_DEFAULT` | Required. The sandbox for jobs that name no environment, such as `python`. Runner only. |
| `SECONDSHIFT_RUNNER_AGENT_RELAY_PORT` | Runner only. The runner also listens on this port, and its agents send their tool calls there, through the egress proxy's forward, for the worker to collect. Set `SECONDSHIFT_AGENT_BROKER_URL` to that forward. Both Compose files set it, so agents never reach the control plane. Empty by default, and agents call the gateway, as with `secondshift up`. A runner on Namespace or E2B needs neither this nor the broker URL. Its agents' calls come back over SSH or E2B's API. |
| `SECONDSHIFT_RUNNER_SETUP_PROXY_ADDRESS` | Runner-only address of the setup proxy, which lets [setup commands](repository-configuration.md#setup-commands) reach package registries. Empty on a server turns setup off. On one machine the runner starts its own proxy. See [setup commands](runners.md#setup-commands). |
| `SECONDSHIFT_RUNNER_SETUP_NETWORK` | Runner-only internal Docker network for setup containers. Default `secondshift-setup`. The runner refuses a network that isn't internal. On one machine it creates the network. |
| `SECONDSHIFT_RUNNER_SETUP_TIMEOUT_SECONDS` | Runner-only time limit for each setup command. Default `600`, at most `900`. |
| `SECONDSHIFT_RUNNER_MEMORY` | Runner only. Memory for each command sandbox, with no extra swap, in Docker's format, such as `2g` or `512m`. Default `2g`. See [Sandbox and compute](sandbox.md). |
| `SECONDSHIFT_RUNNER_CPUS` | Runner only. CPUs for each command sandbox. Default `2`. On [Namespace](sandbox-namespace.md) and [E2B](sandbox-e2b.md), this and the memory also size each VM. |
| `SECONDSHIFT_RUNNER_PIDS_LIMIT` | Runner only. Processes for each command sandbox. Default `1024`. |
| `SECONDSHIFT_RUNNER_COMMAND_TIMEOUT_SECONDS` | Runner only. Time limit for each command in a sandbox. Default `300`. The image needs a `timeout` command. |
| `SECONDSHIFT_RUNNER_SANDBOX_UID`, `SECONDSHIFT_RUNNER_SANDBOX_GID` | Identity inside command sandboxes. Image defaults `10001:10001`. Separate from the runner container's root user. |
| `SECONDSHIFT_EXTERNAL_SKILLS_ENABLED` | Set in web and worker. `true` by default. Lets tasks and jobs run skills from other GitHub repositories. The control plane fetches them over HTTPS from `github.com`. Public repositories are fetched without credentials. Private ones use a GitHub connection in the workspace that can read them. Set `false` to allow only skills committed to a run's own repository. |

Only the runner receives the Docker socket. It must not receive the application
volume or another service's env file. Repository manifests cannot override any
of these sandbox choices.

## GitHub App repository access

You need these only for an App you registered by hand. The dashboard can
[create the App](github-app.md#create-the-app) and keep its credentials in the
database. Settings win over it.

Set these together in **web and worker only**, or in the checkout's `.env` for
process-compose development. They are separate from GitHub sign-in. Without
them, owners can still connect repositories with a
[personal access token](github-app.md#use-a-personal-access-token). Follow the
[GitHub App setup guide](github-app.md) to register the App and configure the
callback.

| Variable | Meaning |
| --- | --- |
| `SECONDSHIFT_GITHUB_APP_ID` | Numeric App ID. |
| `SECONDSHIFT_GITHUB_APP_SLUG` | Slug from the App's public URL. |
| `SECONDSHIFT_GITHUB_APP_CLIENT_ID` | App OAuth client ID. |
| `SECONDSHIFT_GITHUB_APP_CLIENT_SECRET` | Generated App client secret. |
| `SECONDSHIFT_GITHUB_APP_PRIVATE_KEY` | Downloaded PEM contents. Accepts real newlines or literal `\n` escapes. |
| `SECONDSHIFT_GITHUB_APP_WEBHOOK_SECRET` | Optional on the web process. Shared with the GitHub App to authenticate incoming pull request events. |
| `SECONDSHIFT_REPOSITORY_SYNC_INTERVAL_SECONDS` | How often, in seconds, the worker checks repositories for new commits, and for pull requests [without a webhook](github-app.md#receive-pull-request-events). Default `300`. Set `0` to turn both off. |
| `SECONDSHIFT_SOURCE_CACHE_ROOT` | Where web and worker keep each repository's Git mirror and the snapshots runs get. Default `sources/` in the data directory. It is a cache. Deleting it only costs a fetch from GitHub. |
| `SECONDSHIFT_SOURCE_CACHE_MAX_BYTES` | Size limit for cached snapshots. Default 2 GiB. Past it, the least recently used snapshots are removed. Mirrors are not counted. |

Production rejects partial App configuration. Adding a repository and
**Resync** ask the worker for a sync and return at once. The worker fetches
from GitHub and reads the manifest and its skills, one repository at a time.
The repository page shows **Syncing…** until it finishes.

## GitHub sign-in

Set `GITHUB_CLIENT_ID` and `GITHUB_CLIENT_SECRET` in `web.env` (or `.env` for
local development) to enable GitHub sign-in through your OAuth application.
These are separate from GitHub connections configured in the dashboard.

## Email

Set these in `web.env` to send address confirmations and password resets:

```dotenv
SECONDSHIFT_EMAIL_URL=smtp+tls://user:password@mail.example.com:587
SECONDSHIFT_FROM_EMAIL=SecondShift <noreply@example.com>
```

| Variable | Meaning |
| --- | --- |
| `SECONDSHIFT_EMAIL_URL` | SMTP connection, including username, password, host and port. Use `smtp+tls://` for STARTTLS, commonly on port 587, or `smtp+ssl://` for implicit TLS, commonly on port 465. Unset by default, so production sends no email. |
| `SECONDSHIFT_FROM_EMAIL` | Sender address, optionally with a display name. Use an address approved by your mail provider. Default `webmaster@localhost`. |

These are the only email-specific environment variables. URL-encode special
characters in the SMTP username and password. Also set
[`SECONDSHIFT_PUBLIC_URL`](#application-and-public-address) to the public HTTPS
address so email links point to your server.

Recreate the web container, then request a password reset for an existing
account to check delivery. Without email configured, password resets are unavailable.

## Stored run files

Run files default to the shared filesystem volume. To use an existing private
S3 bucket, set the same backend, bucket and prefix in **web, worker and gateway**.
The gateway reads webhook payloads for subscription agents and can use a separate
read-only credential. The runner needs no artifact credentials:

```dotenv
SECONDSHIFT_ARTIFACT_STORAGE=s3
SECONDSHIFT_ARTIFACT_BUCKET=your-private-bucket
SECONDSHIFT_ARTIFACT_REGION=us-east-1
```

For an S3-compatible service, also set `SECONDSHIFT_ARTIFACT_ENDPOINT_URL` and,
if needed, `SECONDSHIFT_ARTIFACT_ADDRESSING_STYLE=path`. Supply
`SECONDSHIFT_ARTIFACT_ACCESS_KEY_ID` and `SECONDSHIFT_ARTIFACT_SECRET_ACCESS_KEY`,
or use the AWS credential chain (for example IAM roles). Bucket creation is
managed separately. Adding these variables does not upload existing local files.

For filesystem storage, set `SECONDSHIFT_ARTIFACT_STORAGE=filesystem` and
`SECONDSHIFT_ARTIFACT_ROOT` to the shared persistent directory. Web and worker
need write access; gateway needs read access. Never mount this store in agent
containers or repository command sandboxes.

## Server subscription agents

The production Compose example sets these from its server-owned env file:

| Variable | Meaning and default |
| --- | --- |
| `SECONDSHIFT_AGENT_BROKER_URL` | Agent-reachable run-scoped MCP URL: the egress proxy's forward to the runner's relay on a server, or the gateway with `secondshift up`. A runner on Docker needs it to run Claude Code and Codex. |
| `SECONDSHIFT_AGENT_NETWORK` | Internal Docker network for transient agent containers. Default `secondshift-agents`. The runner refuses a network that isn't internal. On one machine it creates the network. |
| `SECONDSHIFT_AGENT_PROXY_ADDRESS` | Runner-only address of the egress proxy on the agent network. Compose sets `172.30.0.3`. Empty on a server stops subscription runs. On one machine the runner starts its own proxy. |

Only operators configure these settings. Repository input cannot change images,
networks, the proxy or credentials. See the
[production guide](production-deployment.md#optional-subscription-agents).

## HTTP server

Set `SECONDSHIFT_SERVICE` to `web`, `gateway` or `runner`, then start the server:

```bash
SECONDSHIFT_ENV=production SECONDSHIFT_SERVICE=web uv run gunicorn \
  --config python:secondshift.config.gunicorn
```

Use the same command for each HTTP service, changing `SECONDSHIFT_SERVICE`.
Configure the application settings above before starting.
The background worker uses `uv run python manage.py run_dbos_worker` instead.

| Variable | Meaning and default |
| --- | --- |
| `SECONDSHIFT_HTTP_BIND` | Listen address. Default `0.0.0.0:8000`. Generated gateway and runner files override it to ports 8001 and 8002. |
| `SECONDSHIFT_HTTP_PROCESSES` | HTTP process count. Default 2. The generated runner file sets 1. Does not change job concurrency. |
| `SECONDSHIFT_HTTP_TIMEOUT_SECONDS` | HTTP server worker timeout. Default 30 seconds. |
| `SECONDSHIFT_HTTP_GRACEFUL_TIMEOUT_SECONDS` | HTTP shutdown grace. Default 30 seconds. The generated gateway file sets 600. |
| `SECONDSHIFT_HTTP_LOG_LEVEL` | HTTP server log level. Default `info`. |
| `SECONDSHIFT_HTTP_ACCESS_LOG` | Request log destination. Default `-` writes to stdout. An empty value disables request logs. |

These settings do not apply to the background worker. Its parallelism is set
by `SECONDSHIFT_RUN_CONCURRENCY` in `worker.env`.

Allow the process supervisor more time to stop the server than the configured
HTTP shutdown grace.

`secondshift up` and `process-compose` use this configuration with loopback
addresses for their local services. `secondshift up` also disables access logs,
uses warning-level server logs and runs one gateway process.

Set `SECONDSHIFT_HTTP_BIND` separately for each HTTP process. The local launcher
and process-compose set loopback listeners. If you change a gateway or runner
listener, set the matching service URL so the worker can reach it.

`secondshift up` reads the gateway and runner URLs from Django settings.
Its web address comes from `SECONDSHIFT_HTTP_BIND`, with explicit `--host`
and `--port` options taking precedence. `--port` moves only the web app. The
gateway and runner keep ports 8001 and 8002 unless you set
`SECONDSHIFT_MODEL_GATEWAY_URL` and `SECONDSHIFT_RUNNER_SERVICE_URL`.
`secondshift up` checks all three ports before it starts. Internal services
must use HTTP on `localhost` or `127.0.0.1`.

Public URLs can point through a proxy and do not set listen ports.
