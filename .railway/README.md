# SecondShift on Railway

Railway hosts the web, gateway, worker, runner and PostgreSQL services.
Only `web` needs a public HTTPS domain. Reports live in a private bucket.
Namespace provides a fresh VM for each run.

The five services fit on a
[Railway trial](https://docs.railway.com/pricing/free-plan). The regular
Free plan allows three services. Namespace and model usage are billed
separately.

This setup uses SSH over secure WebSockets on port 443 because direct SSH
on port 22 timed out during our trial.

Postgres runs the [Compose initialization script](../deploy/production/init-postgres.sql)
on its first start. The control plane uses `secondshift` and the runner uses
`secondshift_runner`, each with its own database and login. Only Postgres
receives the administrator password. Use a fresh project for this test.
This configuration does not migrate data from an existing deployment with
two Postgres instances.

## Deploy from the Railway template

[![Deploy on Railway](https://railway.com/button.svg)](https://railway.com/new/template/tETDuG?utm_medium=integration&utm_source=button&utm_campaign=secondshift)

1. Create a [Namespace runner token](../docs/sandbox-namespace.md#set-it-up)
   and a separate [ingress token](../docs/sandbox-namespace.md#ssh-over-secure-websockets).
2. Click **Configure** under **runner** and enter the two tokens. Click
   **Save Config**, then **Deploy**. The template uses the published
   `0.2.0rc4` image and provisions the five services, two volumes, and a
   private report bucket.
3. Wait for all five services to come online. Seal both Namespace variables
   on the runner in Railway, then apply the changes.
4. Open `/-/health/` on the web service's public URL. Create your first owner
   invite from an authenticated [Railway SSH session](https://docs.railway.com/cli/ssh).

   ```sh
   railway link
   railway ssh --service web python manage.py create_workspace SecondShift
   ```

   Open the private invite URL and finish signup. Then follow [First run](#first-run).

## Deploy with the Railway CLI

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
   `runner`, seal it and click **Deploy Changes**. Add and seal the
   [ingress token](../docs/sandbox-namespace.md#ssh-over-secure-websockets)
   as `SECONDSHIFT_RUNNER_NAMESPACE_INGRESS_TOKEN` on `runner` only.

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

## What we verified

We deployed the template from scratch on a Railway trial using the published
`0.2.0rc4` image. A read-only task ran over WebSockets in a fresh Namespace VM
and reported `/workspace` and a README size of 4,714 bytes, which matched Git.
The dashboard's report endpoint returned the stored report from the private
Railway bucket, and its checksum matched the run record.

## Upgrades

Subscription agents that read webhook payloads need a separate read-only
bucket key on the gateway.

When upgrading, preview the plan from the matching release checkout. The
configuration reads the image pin from the hosted Compose example and the
sandbox images from the shared runner defaults. Preserve the generated keys
and volumes.
