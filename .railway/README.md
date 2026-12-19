# SecondShift on Railway

This prototype uses the same pinned SecondShift release image as the
[Compose deployment](../docs/production-deployment.md). Railway runs the web,
gateway, worker, and runner services, one private Postgres service, a private
S3-compatible artifact bucket, and a persistent runner volume. Namespace runs
each job's sandbox. Only `web` needs a public HTTPS domain.

The first-run walkthrough uses the built-in agent and a model API key.
The five services fit the [Railway Full Trial](https://docs.railway.com/pricing/free-plan).
Check that your trial is active and verified. The Limited Trial restricts
outbound connections, which can prevent the runner from reaching Namespace
over SSH. After the trial, the regular Free plan allows only three services.
Namespace and model usage are billed separately.

Even a verified trial can time out on outbound TCP port 22. If the runner
times out inspecting a Docker image after Namespace creates the VM, check
the runner's network logs. For [SSH over secure WebSockets](../docs/sandbox-namespace.md#ssh-over-secure-websockets),
use a runner image built with that feature and seal
`SECONDSHIFT_RUNNER_NAMESPACE_INGRESS_TOKEN` on the runner. The stock
0.2.0rc3 image only supports direct SSH. Reapplying an older image can
undo a custom runner deployment.

Postgres runs the [Compose initialization script](../deploy/production/init-postgres.sql)
on its first start. The control plane uses `secondshift` and the runner uses
`secondshift_runner`, each with its own database and login. Only Postgres
receives the administrator password. Use a fresh project for this test.
Applying this configuration over the earlier two-service Postgres prototype
would not migrate either database.

## Deploy the prototype

1. Get a [Namespace runner token](../docs/sandbox-namespace.md#set-it-up).
   Install a recent [Railway CLI](https://docs.railway.com/cli) with `railway
   config` support and sign in. Create an empty Railway project for this test.
   With Node.js 22 or later, install the TypeScript SDK from the checkout root.
   The walkthrough was tested with Railway CLI 5.91.2 and SDK 3.26.0.

   ```sh
   npm install --no-save --package-lock=false railway@3.26.0
   ```

2. From the SecondShift checkout, link that project and create two empty
   services. On `web`, generate a Railway domain targeting port `8000`. Add
   `SECONDSHIFT_RUNNER_NAMESPACE_TOKEN` to `runner` using the Railway dashboard
   and seal it. Click **Deploy Changes** to commit the seal before previewing
   the plan. Use these commands to create the empty services and web domain.

   ```sh
   railway link
   railway add --service web
   railway domain --service web --port 8000
   railway add --service runner
   ```

3. Preview and apply the configuration. The public domain and Namespace token
   carry over from step 2. Railway generates the application keys and the
   runner service token, creates three independent database passwords, and
   wires the database and bucket references. The artifact bucket and both
   500 MB volumes use Amsterdam (`ams`). Choose the region before the first
   apply. If you expand a volume later, update its size in the configuration
   before applying again.

   ```sh
   railway config plan --file .railway/railway.ts
   railway config apply --file .railway/railway.ts
   ```

4. Wait for `web` and `runner` to finish their migrations and deploy. Open
   `/-/health/` on the public web URL and check that `worker` logs `DBOS worker
   started`. The Railway deployment health check at `/-/health/up/` only
   confirms that the web process answers.
5. Issue a one-time owner invite in an authenticated Railway SSH session.
   If this is your first SSH connection, register your public key with
   `railway ssh keys add --key ~/.ssh/id_ed25519.pub` first. Open the private
   invite URL and finish signup within seven days. Reissue it with the same
   workspace name if it expires before being claimed.

   ```sh
   railway ssh --service web python manage.py create_workspace SecondShift
   ```

## First run

1. In **Settings → Runners**, confirm the default runner is active and uses
   Namespace.
2. In **Models**, connect a provider API key. Under **Repositories → Connect
   GitHub**, add a fine-grained PAT with read-only **Contents** permission on a
   repository you can import. Use a public test repository or a small repository
   you are comfortable sending to the sandbox provider. Import a branch with a committed `.secondshift.yaml` at its root,
   wait for sync, then enable the repository. Leave scheduled jobs disabled.
3. On the repository, open **New task → Write a task**. Enter `Run pwd in the
   command sandbox. Report the working directory and summarize README.md if it
   exists. Leave the repository unchanged.` Leave external tools and delivery
   disabled. Queue the task and check that it succeeds and its report opens
   from **Runs**. The command checks sandbox execution. Opening the report
   also checks that the worker could upload it and the web service could read it.

## From prototype to a Deploy button

Once the flow passes in a fresh project, use it to create a Railway template
with the web domain, bucket, and service references included. Prompt for the
Namespace token on `runner` so users can skip the empty-service setup.
Exercise the button in a second project and check that each project generates
its own keys. Owner signup still uses the SSH command above. Model and
repository credentials are added in the dashboard.

The prototype wires bucket access to web and worker. Subscription agents that
read webhook payloads need the gateway configured with a separate read-only
bucket key before testing those runs.

To upgrade, use the matching release checkout and preview the plan. The Railway
configuration reads the image pin from the hosted Compose example and the
sandbox image pins from the shared runner defaults. Keep the existing generated
keys and volumes.
