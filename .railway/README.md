# SecondShift on Railway

Railway hosts the web, gateway, worker, runner and PostgreSQL services.
Only `web` needs a public HTTPS domain. Reports live in a private bucket.
Namespace provides a fresh VM for each run.

We verified the [end-to-end test](#verified-trial-run) on a
[Railway Full Trial](https://docs.railway.com/pricing/free-plan) without a
paid upgrade. The regular Free plan allows only three services. Namespace
and model usage are billed separately.

**The tested setup requires the next release candidate (RC).** The recipe
currently pins 0.2.0rc3 through the [hosted Compose defaults](../deploy/hosted/compose.env.example).
That image only supports direct SSH to Namespace on TCP port 22, which timed
out on our trial. We tested the runner code in this PR using SSH over secure
WebSockets on port 443. To reproduce the test with published images, wait
until the shared image pin points to the next RC with this fix. Setting the
ingress token alone has no effect on 0.2.0rc3.

Postgres runs the [Compose initialization script](../deploy/production/init-postgres.sql)
on its first start. The control plane uses `secondshift` and the runner uses
`secondshift_runner`, each with its own database and login. Only Postgres
receives the administrator password. Use a fresh project for this test.
This configuration does not migrate data from an existing deployment with
two Postgres instances.

## Deploy the five services

1. Get a [Namespace runner token](../docs/sandbox-namespace.md#set-it-up).
   Install a recent [Railway CLI](https://docs.railway.com/cli) with `railway
   config` support and sign in. Create an empty Railway project for this test.
   With Node.js 22 or later, install the TypeScript SDK from the checkout root.
   The walkthrough was tested with Railway CLI 5.91.2 and SDK 3.26.0.

   ```sh
   npm install --no-save --package-lock=false railway@3.26.0
   ```

2. From the SecondShift checkout, link that project and create two empty
   services. Generate a Railway domain for `web` targeting port `8000`.

   ```sh
   railway link
   railway add --service web
   railway domain --service web --port 8000
   railway add --service runner
   ```

   In the Railway dashboard, add `SECONDSHIFT_RUNNER_NAMESPACE_TOKEN` to
   `runner`, seal it and click **Deploy Changes**. For WebSockets, also add
   and seal the [ingress token](../docs/sandbox-namespace.md#ssh-over-secure-websockets)
   as `SECONDSHIFT_RUNNER_NAMESPACE_INGRESS_TOKEN` on `runner` only. Rotate
   it before its seven-day expiry. The grant covers exposed services on all
   instances in the dedicated Namespace workspace.

3. Preview and apply the configuration. Railway generates the application
   keys, runner service token and three independent database passwords. It
   wires the database and bucket references. The artifact bucket and both
   500 MB volumes use Amsterdam (`ams`). Choose the region before the first
   apply. If you expand a volume later, update its size in the configuration
   before applying again.

   ```sh
   railway config plan --file .railway/railway.ts
   railway config apply --file .railway/railway.ts
   ```

4. Wait for `web` and `runner` to finish their migrations and deploy. Open
   `/-/health/` on the public web URL. Check that the database and cache
   report `OK` and that the worker logs show it listening on the `agent-runs`
   queue. The Railway deployment health check at `/-/health/up/` only
   confirms that the web process answers.
5. Issue a one-time owner invite in an authenticated Railway SSH session.
   If this is your first SSH connection, register your public key with
   `railway ssh keys add --key ~/.ssh/id_ed25519.pub` first. Open the private
   invite URL and finish signup within seven days. Reissue it with the same
   workspace name if it expires before being claimed.

   ```sh
   railway ssh --service web python manage.py create_workspace SecondShift
   ```

## Check the runner

Run `railway ssh --service web python manage.py runners list` and check that
the default runner is active and answering. Only running a task tests the
connection from that runner to a Namespace VM.

## First run

1. In **Models**, connect a provider API key for the built-in agent.
2. In **Repositories → Connect GitHub**, add a fine-grained token with
   read-only **Contents** permission. Import a branch with a committed
   `.secondshift.yaml` at its root. Wait for sync, enable the repository
   and leave its scheduled jobs disabled.
3. On the repository, open **New task → Write a task**. Leave external
   tools, delivery and pull requests off. Submit this request on a repository
   with a README.

   > Run `pwd` and `wc -c < README.md` in the command sandbox. Report the
   > working directory and byte count. Leave the repository unchanged.

4. In **Runs**, open the completed run and its **Report**. Check the sandbox
   event for Namespace and compare the reported byte count with
   `git cat-file -s <commit>:README.md` in a checkout of the same repository.
   Use the run's commit because the branch may have moved.

## Verified trial run

On December 19, 2026 (UTC), the built-in agent ran a read-only shell command
on a fresh Namespace VM using the WebSocket runner. It reported `/workspace`
and **4,714 bytes** for [README.md at commit 71bc506e79](https://github.com/piotrekno1/second-shift/blob/71bc506e79d04efd846c1296cd23ac0fa8c67b82/README.md).
The byte count matched Git. The sandbox had no network access.

The worker saved the report in the private Railway bucket. The web service
read back all 253 bytes and the SHA-256 checksum matched the run record.
Opening the report in Safari returned HTTP 200 for both the dashboard page
and the authenticated report request. Namespace confirmed VM destruction.

## Scope and upgrades

We tested the CLI deployment with a pre-release runner build. After the
next RC is published, update the shared image pin and repeat the first run
using the published image. A one-click Railway template still needs to be
created and tested in a fresh project. Subscription agents that read webhook
payloads need a separate read-only bucket key on the gateway.

When upgrading, preview the plan from the matching release checkout. The
configuration reads the image pin from the hosted Compose example and the
sandbox images from the shared runner defaults. Preserve the generated keys
and volumes.
