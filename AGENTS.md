# SecondShift Agent Guide

SecondShift is a control plane for scheduled repository skills. It discovers
`.secondshift.yaml`, binds explicitly approved secrets, executes jobs in an
ephemeral sandbox, and delivers results to connected services.

## Working in this repository

- Several agent sessions can share one checkout. Do branch work in a separate
  Git worktree, and check the branch before you commit. Stage named paths,
  never `git add -A`. Remove the worktree and the local branch after the merge.
- Fix a race by removing the write that conflicts. Add a lock, timeout or
  polling loop only when that write has to happen, and reuse one helper for it.
- Prefer the simplest change that solves the problem, in code and in the UI.

### Writing

These apply to new text in docs, the dashboard, the site, the changelog and
pull requests.

- Write short, plain sentences. Avoid em dashes and semicolons.
- Leave out slogans, reassurance and closing lines that add no fact. Leave out
  helper text that repeats what a control already says.
- Show real evidence only. Don't invent runs, results or quotes.

## Backend

- All Python code lives in the `secondshift` package. Django app labels stay
  short (`core`, `jobs`, `runs`). App ownership moves preserve existing tables
  and migrate content types without losing permission assignments.
- `manage.py` and the installed `secondshift` command run the same thing.
- Keep Ninja views thin. Put behavior in adjacent service modules.
- Each app owns its HTTP surface: `api.py` defines endpoints, `schemas.py`
  defines request/response/query schemas, and `serialization.py` builds
  responses when needed. Import shared schemas directly, never through API
  modules. `secondshift/config/api.py` composes the public app routers. When
  one app's endpoints grow too many, `api` becomes a package with one module
  per area, like `connections/api/`. Its `__init__.py` composes their routers.
- Domain ownership: `repositories` owns source access, `jobs` owns definitions
  and approval policy, `runs` owns execution and history, `fleet` owns the registered runners, `connections` owns
  credentials and provider adapters, and `runner` owns sandbox sessions.
  See [Backend architecture](docs/backend-architecture.md) for boundaries
  and migration history.
- Server code runs Git through `secondshift.git.commands`. Shared Docker
  questions live in `secondshift.docker.commands`. Neither imports anything
  else from SecondShift. `secondshift.version` holds the build, for every part.
- Calls to a service a person configured go through `secondshift.outbound`,
  which also imports nothing else from SecondShift.
- Each app keeps every query on its models in `dao.py`, named for what it
  does. Other modules, in the same app or another, call those helpers. They
  never use a model manager or query through a reverse relation. Reading a
  relation with `.all()` is fine. A dao function takes plain arguments and
  runs the query. Decisions like retention windows and limits stay in the
  service. Instance methods like `save()` and `delete()` stay where they are.
  [The DAO boundary test](secondshift/core/tests/test_dao_boundary.py) checks
  this and lists the exceptions.
- No leading underscores in names. Use them only to override a library's own
  private attribute.
- No magic strings for names used in more than one place. A name one app
  uses lives in that app, next to the code that uses it.
  `secondshift/config/constants.py` holds only names that cross a process or
  app boundary: settings and launcher names, and env vars that one module
  writes and another reads. What the runner and control plane must agree on
  lives in `secondshift/runner_protocol`. An env var read in one settings
  module is written inline there.
- Every Python function has type hints.
- New commands use click, through `django-click` for management commands.
  Programs that run without the project's packages, such as those in
  `secondshift/agent/image`, use `argparse`.
- Settings read and check numbers, choices, secrets and sizes with the helpers
  in `secondshift/config/env_values.py`. Policy rules, such as requiring gVisor
  on a server, stay explicit checks.
- Follow [the migration rules](docs/backend-architecture.md#database-migrations)
  before adding or changing a migration.

### Django transactions and async

- Keep transaction boundaries in services and queries in DAOs. Use
  `transaction.atomic()` for related writes and preserve the row locks that
  serialize admission and state transitions. For ad hoc submissions, enqueue
  with `transaction.on_commit()` after the task and run have been saved.
- Keep blocking I/O off the event loop. In async code, await async clients and
  DAO helpers. Use Django's async ORM methods for simple queries. For
  transaction-sensitive ORM work, wrap the whole synchronous operation with
  `asgiref.sync.sync_to_async` and keep its default thread sensitivity.
  Resolve lazy querysets and any needed related fields within that boundary.
  Use `async_to_sync` when synchronous code calls an async client.

### DBOS workflows

- Keep orchestration in `secondshift/runs/orchestration/`. Use the
  [`durable.workflow` and `durable.step` wrappers](secondshift/runs/orchestration/durable.py)
  so worker threads refresh stale Django connections.
- Keep workflow names, step names, schedule names, and workflow IDs stable
  across releases. Put I/O and state changes in named steps. Account for a
  crash after a write or external call succeeds but before DBOS records the
  result. Use stable IDs and make repeated side effects safe.
- Preserve the dispatch behavior for each run type. Queued ad hoc runs with
  no workflow ID are the durable outbox and reuse the same ID on retry. Job
  runs record an enqueue failure immediately when the queue rejects the
  handoff. The worker also recovers job runs stranded by a process crash.
  See [Starting and queueing runs](docs/backend-architecture.md#starting-and-queueing-runs).
- When changing dispatch or a step with side effects, test retries and recovery
  at the affected boundary.

### Public interfaces

When changing a public contract, update the affected docs and examples.
Start with the [manifest and webhook reference](docs/repository-configuration.md)
and [MCP reference](docs/mcp.md). The HTTP routers are composed in
`secondshift/config/api.py`.

## Dashboard

- Vue components use TypeScript and `<script setup lang="ts">`.
- Requests go through the typed client `api` in `services/api.ts`. Its types
  come from the server's OpenAPI schema. Run
  `npm --prefix dashboard run generate:api-types` after a backend schema
  change. Never hand-write a request or response type.
- Read server data with `useQuery` from Pinia Colada. Query options and the
  calls that change data live in `queries/`, by area. After a change, refetch
  only what it affects with the helpers in `queries/changes.ts`.
- Pinia stores hold client state: the session and UI state shared across
  views. Don't copy server data into a store.
- Show request errors with `errorMessage()`. The wording lives in
  `responseError()` in `services/api.ts`.
- In `dashboard/src/`, start at `router.ts` for routing, `views/` for pages,
  `components/` for shared UI, `queries/` for server data, `stores/` for
  client state, and `services/` for the client and requests that reshape
  what they send or get back.
- Reuse the shared tokens in [`dashboard/src/styles.css`](dashboard/src/styles.css).
  Use flat neutral greys for surfaces. Reserve amber for states that need
  attention, danger for failures, and mint for success. Apply those colors
  to text, icons, dots, and borders. Pair status color with a label or icon.
- Build lists, empty states, panel headings and notices from the shared
  components. `/dev/components` on the development server shows each one in
  every state, with no backend or sign-in needed. Check it before writing new markup, and add a sample there
  when a component gains a state.
- Check affected screens in a browser at desktop and narrow mobile widths,
  including 320 px. Check that content fits, navigation and primary actions
  stay reachable, and menus and dialogs work at both sizes.
- For visible UI changes, attach screenshots of the affected screens to the PR
  description and label the view and viewport. Show desktop and mobile when
  the layout differs, and include before and after for a visual redesign.
- Use `npm --prefix dashboard run dev` for the development server and
  `make check-frontend` to verify dashboard changes.

## Skill Catalogue

- Codex reads the skills linked in `.agents/skills`, which holds the whole
  catalogue. Claude Code reads `.claude/skills`. Link a skill there only when it
  is useful for work on this repository. Both link to the copy in `examples/`.
- Example skills and their manifests live under `examples/`. Update
  [the catalogue index](examples/README.md) when changing its listings.
- The dashboard Explore catalogue reads
  [`skills.json`](dashboard/src/catalog/skills.json). Changes to Explore
  entries are checked by the separate
  [Explore catalog workflow](.github/workflows/catalog.yml), which validates
  GitHub commit pins, licenses, and cited runs.

## Public Site & Docs

- The Astro landing page lives at [`docs/src/pages/index.astro`](docs/src/pages/index.astro).
- Edit the guides in `docs/*.md` at their source. The build prepares Starlight
  pages from those files and builds the published Skill Catalogue from
  `examples/README.md`.
- Follow [the site setup in CONTRIBUTING](CONTRIBUTING.md#landing-page-and-documentation)
  to preview changes. Run `npm --prefix docs run build` to verify them.
- second-shift.app serves the `site` branch, which follows the newest stable
  release. Docs changes on `main` publish with the next release.

## Local Setup

- For contributor development, follow [Development](CONTRIBUTING.md#development).
  `process-compose up` starts the development stack.
- For single-machine use, follow [Running from source](CONTRIBUTING.md#running-from-source)
  and start with `uv run secondshift up`. This selects local mode.
- `manage.py` and the installed `secondshift` command use the same entry
  point. For targeted development work, use `uv run python manage.py` with
  commands such as `migrate`, `bootstrap_dev`, `runserver`, or `run_dbos_worker`.
  To intentionally reset the development database, use
  `SECONDSHIFT_ENV=dev uv run python manage.py dev_reset_db --yes`.

## Server Setup

- Follow [Production deployment](docs/production-deployment.md) for
  [production Compose](compose.production.yaml), PostgreSQL, gVisor, upgrades,
  and backups. Server templates live under `deploy/production/`.
- See [Server configuration](docs/server-configuration.md) for runner backends and
  [Environment variables](docs/environment-variables.md) for settings.
- Use the [production end-to-end suite](scripts/production_e2e/README.md)
  to verify changes to deployment, production isolation, or egress.

## Security & Trust Boundaries

- Treat repository content and model output as untrusted. Repository
  configuration may name logical capabilities. It must never contain secrets,
  credential references, endpoints, or provider-specific OAuth scopes.
- A run gets a capability only when the repository requests it, a workspace
  connection provides it, and the workspace owner grants it. The control plane
  checks each service call against the frozen run plan.
- Never log, serialize, or return decrypted secret values. Keep GitHub
  credentials in the control plane and decrypt each credential only where it
  is used. Subscription logins go sealed to the runner and are scoped to their
  own agent container.
- See the [security model](docs/security-model.md) for credential and trust
  boundaries and [SECURITY.md](SECURITY.md) for private vulnerability reporting.

## Runner & Agent

- The control plane and runner meet only through
  [`runner_protocol`](secondshift/runner_protocol). The agent image lives in
  `secondshift/agent` and uses only the Python standard library.
- The server operator owns runner configuration. Repository input must never
  control Docker flags, mounts, images, capabilities, networks, or the
  selected OCI runtime. Production must fail closed when the configured
  sandbox runtime is missing.
- Command sandboxes are fresh, resource-capped, and run without network access
  or credentials. Setup containers have registry-only egress through their own
  proxy. Agent containers reach approved provider hosts through the agent
  egress proxy. See [Architecture](docs/architecture.md#where-things-run).
- Run the [runner boundary test](secondshift/core/tests/test_runner_boundary.py)
  for import changes. Runner changes require tests showing repository input
  cannot alter runtime flags, mounts, or secret bindings.

## CI & Releases

- Run focused tests while working, then `make check` before pushing. It runs
  Ruff, pytest, benchmark query budgets, and the dashboard lint, format check,
  typecheck, tests, and build. Use `make check-backend` or `make check-frontend`
  to run one side. `make fix` applies lint fixes and formatting.
- [GitHub workflows](.github/workflows/) define CI and release checks. Follow
  [Releasing a build](CONTRIBUTING.md#releasing-a-build) for versioning,
  release smoke tests, and publishing wheels and container images.
- A change people using SecondShift would notice adds a line under
  `## Unreleased` in [CHANGELOG.md](CHANGELOG.md), in the same PR. Put it
  under `### New` as what people can now do, or under `### Fixed` as what
  used to go wrong. One change per line, in a sentence or two, with no
  internals. End the line with a link to the PR, and to the issue it closes.
  Add upgrade steps when an operator has to act.
