# Contributing to SecondShift

## Running from source

For the single-person local mode, install Python 3.13, uv, Node.js 24+, and
Docker, then run:

```bash
git clone https://github.com/piotrekno1/second-shift.git
cd second-shift
npm --prefix dashboard ci
npm --prefix dashboard run build
uv run secondshift up
```

For the development stack with live frontend updates, follow the setup below.

## Development

Requirements: Python 3.13, `uv`, Node.js 24+, Docker, and process-compose.

```bash
cp .env.example .env
uv sync
cd dashboard && npm install && cd ..
npm --prefix docs ci
process-compose up
```

Process-compose loads `.env` and selects development mode for its processes. Initialization
creates the control-plane keys and runner token before migrating the runner.
Startup also turns on agent subscriptions. The runner pulls Docker's Claude
Code and Codex images, pinned by digest, and mounts SecondShift's wrapper into
them. Agent containers join the internal
`secondshift-agents` network, and the runner starts an egress proxy beside them.
The proxy lets them reach only their provider, and passes
`host.docker.internal:8001` through to the gateway. The gateway listens on
loopback, which the proxy reaches when Docker runs in a VM, as with Docker
Desktop. With native Linux Docker it also listens on the Docker bridge address,
usually `172.17.0.1`.
Other machines can't reach either one. Add your login on Connections, and choose what runs jobs in Settings. See
[agent subscriptions](docs/agent-subscriptions.md) for details.

Gunicorn automatically loads the root `gunicorn.conf.py`, which delegates to
the shared service configuration in `secondshift/config/gunicorn.py`.
The supporting PostgreSQL and optional RustFS services are defined in
`compose.dev.yaml`; standalone Docker commands need
`docker compose -f compose.dev.yaml`.

The template contains the development overrides. See the
[environment reference](docs/environment-variables.md) for optional integrations,
email, logging, and sandbox settings. In dev and local mode, keys are generated in `SECONDSHIFT_DATA_DIR` (default `~/.secondshift`),
email defaults to terminal output, and plain Docker sandboxes are supported.

### Landing page and documentation

Process Compose serves the public site at <http://127.0.0.1:4321>. To run it
without the rest of the stack:

```bash
npm --prefix docs ci
npm --prefix docs run dev
```

The Markdown files in `docs/` are the source for the published guides. Restart
the docs dev server after editing one of those files so it regenerates the pages.
Run `npm --prefix docs run build` to check the production site.

second-shift.app shows the newest stable release, not `main`. Cloudflare Pages
serves it from the `site` branch and builds every other branch as a preview.
The `main` preview shows the docs for the next release. After a stable
version reaches PyPI, the release moves `site` to its tag. Prereleases leave
it where it is.

To fix the published docs before the next release, merge the fix into `main`
first. Then cherry-pick it onto `site`:

```bash
git fetch origin
git switch -c site-fix origin/site
git cherry-pick <commit>
git push origin site-fix:site
```

The next release replaces `site` with its tag, and the fix is already there.
To roll back, push an older stable tag:
`git push --force origin v0.2.0^{commit}:refs/heads/site`.

After changing the hero animation, the moon artwork or the static share card,
run `npm --prefix docs run export:share` and commit the regenerated
`docs/src/assets/og.mp4`. This renders the first three seconds of the hero's
`paintMoon` animation over `og.png` at 24 fps. It needs Chrome or Chromium
(set `CHROME` to the executable if needed) and FFmpeg with libx264 on your
PATH. No running site is required. The docs build copies the checked-in clip.

The dashboard screenshots in `docs/screenshots/control` and
`docs/screenshots/use` come from `scripts/docs_screenshots/run.sh`. It seeds a
throwaway database with the Acme workspace and photographs it in headless
Chrome. Run it after a UI change those screenshots show, or pass part of a
shot's name to retake only that one. Add new shots to `shots.json`.

To use the optional local RustFS service, uncomment its block in `.env`
(copied from `.env.example`):

```dotenv
COMPOSE_PROFILES=s3
SECONDSHIFT_ARTIFACT_STORAGE=s3
SECONDSHIFT_ARTIFACT_BUCKET=secondshift-artifacts
SECONDSHIFT_ARTIFACT_ENDPOINT_URL=http://localhost:9000
SECONDSHIFT_ARTIFACT_REGION=us-east-1
SECONDSHIFT_ARTIFACT_ACCESS_KEY_ID=secondshift
SECONDSHIFT_ARTIFACT_SECRET_ACCESS_KEY=secondshift-dev-secret
SECONDSHIFT_ARTIFACT_ADDRESSING_STYLE=path
```

Restart process-compose after changing the profile. Bootstrap creates the local
bucket. The RustFS console is at `http://localhost:9001/rustfs/console/`; sign in
with the development artifact access key and secret above.

### Releasing a build

A release is a new version on `main`. Use Python version notation: `0.1.0a1`
for an alpha, `0.1.0b1` for a beta, `0.1.0rc1` for a release candidate, or
`0.1.0` for a stable release.

A PR that changes what people using SecondShift see adds its notes under
`## Unreleased` in `CHANGELOG.md`. List what people can now do under
`### New` and what used to go wrong under `### Fixed`, one change per line.
End each line with a link to its PR, and to the issue it closes, if any.
The release only renames that section.

1. From a clean checkout, run:

   ```bash
   make release VERSION=0.1.0
   ```

   It opens a PR from `release-0.1.0` that sets the version in
   `pyproject.toml`, `uv.lock` and the three `deploy/*/compose.env.example`
   files. For a stable version it also renames `## Unreleased` in
   `CHANGELOG.md` to the version and adds an empty `## Unreleased` above it,
   and stops if there are no notes to release. A prerelease leaves the
   changelog as it is. Railway reads the image pin from the hosted Compose
   example. Keep deployment guides current when the minimum release changes.
2. Review and merge the PR. Merging it starts the release.

The [Railway template](https://railway.com/new/template/tETDuG) uses the
`latest` image, which only stable releases move, so a release needs no
template change. If a release changes a service's settings, such as the
runner's startup command, update the template by hand. The repository
doesn't store it.

The **Release** workflow runs when a push to `main` changes `pyproject.toml`.
If `v` plus the project version is already a tag, it stops there, so other
changes to that file release nothing. Otherwise it releases that commit. If
it fails before the GitHub release is published, merge the fix and run
**Release** on `main` from the Actions tab. A failure after that needs a new
version.

The workflow rejects versions outside Python version notation. It runs
backend and frontend checks, builds the dashboard and wheel, verifies bundled
assets, and runs the release smoke test. It then tags the commit and
publishes the wheel, installation instructions and the version's
`CHANGELOG.md` section to a GitHub release. A prerelease gets the Unreleased
section, so its notes cover everything since the last stable version.
GitHub adds the list of merged PRs. For a stable version it starts at the
previous stable release, and for a prerelease at the previous release. Alpha,
beta and release candidate versions become prereleases. Use a new version for
each build. Do not move published tags.

For a stable version, the release then moves the `site` branch to the tag,
which publishes second-shift.app. See
[Landing page and documentation](#landing-page-and-documentation).

After publishing the wheel release, the release workflow calls **Publish container
image**. It builds the exact tagged commit on native amd64 and arm64 runners,
checks the installed package and bundled dashboard, and publishes
`ghcr.io/piotrekno1/second-shift:VERSION`. Stable versions also update `latest`;
prereleases do not. Published version manifests must not be replaced.

The release workflow then runs **Production smoke test** on the published
image. Only when it passes does the workflow upload the same wheel to PyPI,
from the `pypi` environment with trusted publishing, so no PyPI token is
stored. PyPI never accepts the same version twice, so a broken image stops
the release before PyPI. Fix it and release a new version.

To add an image for an existing release, run **Publish container image** manually
on `main` with its release tag (for example `v0.1.0b1`). It verifies that the tag
belongs to `main`, matches the package version, and has a published GitHub release.
The workflow uses `GITHUB_TOKEN` with `packages: write`; no registry secret is
needed. After first publication, check the package's visibility in GitHub Packages
and set it to Public so deployments can pull anonymously.


The release smoke test installs the wheel into a clean environment outside the
checkout and starts `secondshift up` with its own data folder. A fake model
and a webhook receiver stand in for real services. It runs one skill that must
read a file in the sandbox and deliver its report, and one that the fake model
rejects, which must fail with a readable reason and still notify. It then
uses the MCP server with a read token and a run token, and checks that
missing, unknown and revoked tokens are refused. On failure it keeps the logs
in `smoke-diagnostics`. To run it locally, Docker must be
running:

```bash
npm --prefix dashboard run build
uv sync --locked --only-group build
uv build --wheel --no-build-isolation
uv run --no-project python scripts/release_smoke/run.py dist/*.whl
```

### Development environment

Open the dashboard at <http://localhost:5173> and Django admin at
<http://localhost:5173/-/admin/>. The development bootstrap creates
`admin@secondshift.local` with password `secondshift`. Override both through
`DEV_ADMIN_EMAIL` and `DEV_ADMIN_PASSWORD`. A normal startup creates only this
admin and an empty workspace. It creates no sample repositories, jobs or runs.

To replace the development database with credential-free sample data for UI
exploration, stop SecondShift processes, leave PostgreSQL running, and run:

```bash
SECONDSHIFT_ENV=dev uv run python manage.py dev_reset_db --yes
```

This deliberately drops and recreates the configured development database,
applies migrations, runs the base bootstrap, and then adds disabled demo jobs
and representative completed runs. Never use it for normal startup.

The development stack also starts the separate runner API on port 8002. When a
local-repository run starts, the worker builds a snapshot of the run's commit
from the repository folder and uploads it to the runner. The runner never
receives the repository's host path.

### Data folder

Without explicit settings, SecondShift keeps its state in `~/.secondshift`
(set `SECONDSHIFT_DATA_DIR` to move it):

| Path | Contents |
|---|---|
| `.env` | Settings, read after a checkout's `.env`. In development, the first start writes fresh keys here. Back it up: `SECONDSHIFT_ENCRYPTION_KEY` decrypts stored connection credentials |
| `runner.env` | The runner's token. The runner reads only this file |
| `secondshift.sqlite3` | The database, unless `SECONDSHIFT_DATABASE_URL` is set |
| `artifacts/`, `work/` | Run input and output files, and scratch space |
| `secondshift/runner/` | The runner's database, sandbox workspaces and Git mirrors |

The real environment wins over a checkout's `.env`, which wins over the data
folder's. Development generates keys through `secondshift/config/first_run.py`.
Production refuses to start until
`SECONDSHIFT_SECRET_KEY`, `SECONDSHIFT_ENCRYPTION_KEY` and
`SECONDSHIFT_RUNNER_SERVICE_TOKEN` are set, and `SECONDSHIFT_PUBLIC_URL` is an HTTPS
address.

In development, the Repositories page can attach a local Git repository by
path. SecondShift resolves its Git root and follows the checked-out branch. It
reads the root-level `.secondshift.yaml` and referenced `SKILL.md` files from
that branch's newest commit, records the revision, and synchronizes its jobs.
The worker syncs again when the branch moves
(`SECONDSHIFT_REPOSITORY_SYNC_INTERVAL_SECONDS`, 0 turns it off). The feature is enabled only by dev settings
and can be hidden with `SECONDSHIFT_LOCAL_REPOSITORIES_ENABLED=false`.

Repository cards use the human-readable directory name and link to a detail
view with the owner-visible local path, branch, synchronized and current
revisions, manifest health, discovered jobs, and grant state. Local owners can
validate, resync, enable or disable, and remove a source. Removal is soft: it
disables its jobs and hides the source while preserving historical runs.

DBOS stores durable workflow, queue, and schedule state in PostgreSQL. The
dedicated worker reconciles enabled Django jobs into DBOS schedules and resumes
interrupted runs from their last completed step. Workflow arguments contain
only database identifiers. Decrypted secrets never enter DBOS state.

## Verification

Run every check CI runs from the repository root:

```bash
make check            # or make check-backend, make check-frontend
```

`make fix` applies what the linters can fix and formats the Python and
dashboard code.

Use focused tests while making changes, then run the full checks before
submitting. Generate Django migrations with `makemigrations`. Do not hand-edit
them, except to fill in a new
[data migration](docs/backend-architecture.md#database-migrations).

First-party migrations have been reset to the current app structure. Databases
from before this reset cannot upgrade in place. Back them up and start with
fresh control-plane and runner databases; do not use `--fake-initial` to reuse
the old schema. For development, `dev_reset_db --yes` recreates the configured
development database. Reset a separately configured runner database as well.

Keep new schema changes incremental with generated migrations. A migration is
final once a release ships it, prereleases included, because people have
already applied it. Change the schema with a new migration instead of
regenerating a released one. Test fresh
migrations on PostgreSQL as well as SQLite, since SQLite can miss dependency
ordering problems. See [database migrations](docs/backend-architecture.md#database-migrations)
for the reset's compatibility boundary.

### Benchmarks

`secondshift/benchmarks` times the paths that grow with use. These are
manifest parsing, repository sync, stream metering in the model gateway, the
runs and overview endpoints, MCP tool calls and gateway token lookups. The
normal test run skips them.

```bash
# Time everything and print a table.
uv run pytest secondshift/benchmarks -o python_files='bench_*.py'

# Save a baseline, then compare a branch against it.
uv run pytest secondshift/benchmarks -o python_files='bench_*.py' --benchmark-autosave
uv run pytest secondshift/benchmarks -o python_files='bench_*.py' --benchmark-compare
```

Each database benchmark also has a query budget. Query counts do not depend
on the machine, so CI runs every benchmark once with `--benchmark-disable` and
fails when a change adds queries. If a change lowers a count, lower its
budget too. Timings come from the in-memory SQLite test database. Treat them
as relative numbers, not production latency.

## Installed builds and troubleshooting

If uv reports that its tool directory is missing from your `PATH`, run
`uv tool update-shell` and restart your terminal.

To upgrade an installed build, run:

```bash
uv tool upgrade secondshift
```

Each GitHub release also has the wheel, with installation commands in its
notes.

Alpha releases can replace their database migrations, so an upgrade between
alphas may not start on an existing `~/.secondshift`. Back up that folder
before upgrading. If the new version reports a migration error, stop it, move
`~/.secondshift` aside, and run `secondshift up` again to start fresh.
Connections and approvals then need to be set up again.

Local mode opens <http://127.0.0.1:8000> and signs you in with a one-time link.
The link is also printed in the terminal, works once, and expires after 15
minutes. Run `secondshift login` for a new one. Everything is kept in
`~/.secondshift`. Add `--port` to `secondshift up` to use another port.

To reach it from other machines, add `--host 0.0.0.0`. The first time, it asks
for an owner email and password because the network can now reach it.

Local mode is for one person on their own machine. It uses plain Docker and
can read Git repositories from disk. For a shared server, see
[Deploy](docs/production-deployment.md).

### Dependency integrity

Use uv 0.13.8 or newer. `uv.lock` pins runtime, development, build, and CI tool
artifacts with hashes. CI and `make check` reject stale lockfiles. Run `uv lock`
after changing dependencies and review its diff before merging.

New Python artifacts have a seven-day cooldown. For an urgent security update,
use a temporary, documented `[tool.uv.exclude-newer-package]` exception for that
package and remove it once the release has aged. A cooldown does not vet code.
Third-party source builds are disabled; supported environments need wheels.
SecondShift itself builds with the Hatchling environment installed from the lockfile,
without isolated build dependency resolution. Plain `uv sync` installs this build
group too. Run CI's workflow audit locally with:

```bash
uv run --locked --only-group zizmor --isolated zizmor --format github .
```
