# Sandbox backends

[README](../README.md) · [Runners](runners.md) · [Sandbox and compute](sandbox.md) · [Security model](security-model.md#remaining-risks)

A runner runs each job's commands in a sandbox. The sandbox backend decides
where that sandbox runs: on the runner's own host with Docker, or on a fresh
Namespace or E2B VM for each session. You set it for each runner with
`SECONDSHIFT_RUNNER_SANDBOX_BACKEND`.

Your jobs get the same sandbox either way: a fresh container with no network
and no credentials, and capped memory, CPU and processes.
[Sandbox and compute](sandbox.md#the-command-sandbox) has the details.

| | [Docker and gVisor](sandbox-docker.md) | [Namespace](sandbox-namespace.md) | [E2B](sandbox-e2b.md) |
| --- | --- | --- | --- |
| Setting | `docker`, the default | `namespace` | `e2b` |
| Where commands run | The runner's own host | A fresh Namespace VM for each session | A fresh E2B sandbox, a Firecracker VM, for each session |
| What keeps runs apart | gVisor, a separate kernel for each sandbox | A separate VM for each session | A separate VM for each session |
| What you install | Docker and gVisor | Nothing. You need a Namespace token | Nothing. You need an E2B API key, and build a template |
| Setup commands | Yes | Yes | Yes |
| Sandbox images | Any registry | Docker Hub only | Any registry, built into the template |
| Claude Code and Codex | Yes | Yes, with the runner's relay on | Yes, with the runner's relay on |
| Longest session | No limit | No limit | 1 hour on E2B's Hobby plan, 24 hours on Pro |
| Extra time | None | About 10 seconds to start a session, and a round trip to the VM for each command | About 5 seconds to start a session, and a round trip to E2B for each command |

## Which one to pick

Pick Docker and gVisor if you have a Linux host for the runner. It's the
default, and the [Compose deployment](production-deployment.md) sets it up for
you.

Pick Namespace or E2B if you'd rather keep repository code off your own
machines, or can't install gVisor. E2B starts sessions faster and takes images
from any registry, but caps how long a session lasts and needs its template
built again when the images change.

## A server with every sandbox on Namespace or E2B

[`compose.hosted.yaml`](../compose.hosted.yaml) runs SecondShift on one host
with every sandbox on Namespace or E2B. The host needs Docker with the Compose
plugin, but not gVisor. The runner gets no Docker socket and runs as the
image's own user.

Follow [Deploy with Docker Compose](production-deployment.md) with these
changes:

- Use `deploy/hosted` instead of `deploy/production`, and skip `RUNNER_ROOT`,
  the agent network and setup proxy settings. The example `compose.env` there
  has none of them.
- Set `SANDBOX_BACKEND` in `compose.env` to `namespace` or `e2b`. Compose
  refuses to start without it, and it overrides the backend in `runner.env`.
- Use this shortcut:

  ```bash
  dc() { docker compose -p secondshift --env-file deploy/hosted/compose.env -f compose.hosted.yaml "$@"; }
  ```

- After generating the env files, add the backend's credential to
  `deploy/hosted/runner.env`, as in [Namespace](sandbox-namespace.md#a-new-server)
  or [E2B](sandbox-e2b.md#a-new-server).
- Back up and restore with [the commands below](#back-up-and-restore). The
  update commands are the same.

| File | Sandboxes run on |
| --- | --- |
| [`compose.production.yaml`](../compose.production.yaml) | Docker and gVisor on the same host |
| [`compose.runner.yaml`](../compose.runner.yaml) | Docker and gVisor on [another host](runners.md) |
| [`compose.hosted.yaml`](../compose.hosted.yaml) | Namespace or E2B |

To see what your runners use, open **Settings → Server**. Each runner's card
shows its own as well.

### Back up and restore

These replace the backup and restore commands in
[Update and back up](production-deployment.md#update-and-back-up) for
`compose.hosted.yaml`. The rest of that section still applies, including how to
copy an S3 bucket and why to store the two folders apart. The runner's data is
in the `runner_data` volume here. It can contain subscription logins, so its
archive goes with the secrets.

Run from the checkout, with the `dc` shortcut above:

```bash
stamp=$(date +%Y%m%d-%H%M%S)
backup=/srv/secondshift-backups/$stamp
secrets=/srv/secondshift-secrets/$stamp  # store apart from the data backups
mkdir -p "$backup" "$secrets" && chmod 700 "$backup" "$secrets"
dc stop caddy web gateway worker runner
dc exec -T postgres pg_dump -U postgres -Fc secondshift > "$backup/secondshift.dump"
dc exec -T postgres pg_dump -U postgres -Fc secondshift_runner > "$backup/secondshift_runner.dump"
tar -czf "$secrets/config.tgz" deploy/hosted
docker run --rm -v secondshift_runner_data:/volume:ro -v "$secrets:/backup" \
  alpine:3.22 tar -czf /backup/runner_data.tgz --exclude=./sessions -C /volume .
for volume in artifacts caddy_data caddy_config; do
  docker run --rm -v "secondshift_$volume:/volume:ro" -v "$backup:/backup" \
    alpine:3.22 tar -czf "/backup/$volume.tgz" -C /volume .
done
```

For S3 storage, copy the bucket now, while the services are stopped. Then run
`dc up -d`.

To restore, use a checkout of the release that made the backup, on a new server
if you can. Keep the old one until you have checked the result. Restore the
bucket first if it was lost.

The commands refuse to run if SecondShift's volumes exist, because newer data,
such as subscription logins, would survive the restore. To reuse a server,
first copy its volumes and `deploy/hosted` somewhere safe. Then run
`dc down -v`, which deletes the volumes.

```bash
backup=/srv/secondshift-backups/20261027-082400   # the backup to restore
secrets=/srv/secondshift-secrets/20261027-082400  # its secrets
(
  set -e  # stop at the first error
  for volume in postgres_data runner_data artifacts caddy_data caddy_config; do
    found=$(docker volume ls -q --filter "name=^secondshift_$volume\$")
    if [ -n "$found" ]; then
      echo "secondshift_$volume already exists. Nothing was restored." >&2
      exit 1
    fi
  done
  echo "Checks passed. Restoring."
  tar -xzf "$secrets/config.tgz"
  dc up -d --wait postgres
  dc exec -T postgres pg_restore -U postgres -d secondshift --no-owner \
    --role=secondshift --exit-on-error < "$backup/secondshift.dump"
  dc exec -T postgres pg_restore -U postgres -d secondshift_runner --no-owner \
    --role=secondshift_runner --exit-on-error < "$backup/secondshift_runner.dump"
  dc create web runner caddy
  docker run --rm -v secondshift_runner_data:/volume -v "$secrets:/backup:ro" \
    alpine:3.22 tar -xzf /backup/runner_data.tgz -C /volume
  for volume in artifacts caddy_data caddy_config; do
    docker run --rm -v "secondshift_$volume:/volume" -v "$backup:/backup:ro" \
      alpine:3.22 tar -xzf "/backup/$volume.tgz" -C /volume
  done
  dc run --rm --no-deps web python manage.py migrate --noinput
  dc run --rm --no-deps runner python manage.py migrate --noinput \
    --settings=secondshift.config.settings.runner
  echo "Data restored. Starting SecondShift."
  dc up -d
)
```

If a command fails, the restore stops there. What to do depends on the last of
these lines it printed:

- **Neither.** Nothing was changed. Don't delete anything to get past the
  check, because the volumes may hold live data.
- **`Checks passed. Restoring.`** The volumes didn't exist before, so they hold only the partial
  restore. Fix the cause, run `dc down -v` and start again.
- **`Data restored. Starting SecondShift.`** Keep the data. SecondShift may
  already be running jobs, and restoring again could repeat what they did. Fix
  the cause and run `dc up -d` again.

Before you delete the old server or its data, sign in and open an earlier run's
report.
