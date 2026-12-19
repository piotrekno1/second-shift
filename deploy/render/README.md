# SecondShift on Render

The [Render Blueprint](../../render.yaml) is a prototype for the built-in agent
with a model API key and a Namespace runner. The [Compose deployment](../../docs/production-deployment.md)
is the baseline. Render uses the same pinned release image and its sandbox
image defaults. Only the web service is public. The runner has its own disk
and Postgres database. Web and worker share a private S3-compatible bucket.

## Deploy a test instance

1. Get a [Namespace runner token](../../docs/sandbox-namespace.md#set-it-up) and
   create a private S3-compatible bucket. Use a bucket credential that can
   list the bucket and read, write, and delete its objects.
2. In Render, create a **Blueprint** from a checkout or fork that contains the
   prototype branch. Select `render.yaml`. Review the paid services before
   applying. The Blueprint uses four services, two Postgres instances, and one
   runner disk in Oregon.
3. Enter the Namespace token on `secondshift-runner` and the S3 endpoint,
   bucket, region, and credentials on `secondshift-web` when prompted. Render
   shares the S3 values with the worker and generates the application keys
   and the separate runner service token. If your bucket requires path-style
   addressing, set `SECONDSHIFT_ARTIFACT_ADDRESSING_STYLE` to `path` on both
   `secondshift-web` and `secondshift-worker` in the Blueprint before applying.
4. Check `/-/health/` at the web service's `onrender.com` address. Check the
   web and runner deploy logs for successful migrations and the worker logs
   for `DBOS worker started`. If the worker started before fresh database
   migrations finished and exited, redeploy it after web is healthy.
5. In the web service's authenticated **Shell** tab, issue the first owner
   invite. Open the link it prints and finish signup. Keep the link private.

   ```sh
   python manage.py create_workspace SecondShift
   ```

## Verify the first Namespace run

1. In **Settings → Runners**, confirm the default runner is active and uses
   Namespace. In **Models**, connect a model API key.
2. Under **Repositories → Connect GitHub**, add a fine-grained PAT with
   read-only **Contents** permission and import a small test repository.
3. On the repository, open **New task → Write a task**. Enter `Run pwd in the
   command sandbox. Report the working directory and summarize README.md if it
   exists. Leave the repository unchanged.` Leave external tools and delivery
   disabled. Queue the task. Confirm it succeeds and open its report from
   **Runs** to verify the worker's upload and web's artifact read.

The gateway uses the model API path in this test. To test subscription agents
that read webhook payloads, configure a separate read-only bucket credential on
`secondshift-gateway` first.

For upgrades, use the matching release checkout. Update the image pin in both
`render.yaml` and the runner Dockerfile to match `deploy/hosted/compose.env.example`.
Keep the generated keys, databases, bucket, and runner disk.
