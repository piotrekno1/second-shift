# Production end-to-end test

Tests the [single-server Compose deployment](../../docs/production-deployment.md)
on a disposable host with gVisor, without real GitHub, model or S3 accounts:

```bash
scripts/production_e2e/run.sh            # deploy the last release, upgrade to this tree
scripts/production_e2e/run.sh --keep     # keep the test host afterwards
scripts/production_e2e/run.sh --from ghcr.io/piotrekno1/second-shift:0.1.0b2
scripts/production_e2e/run.sh --image ghcr.io/piotrekno1/second-shift:VERSION
```

`--image` tests one published image as it is, with no build and no upgrade
step. Use a checkout of the same release, so the Compose file and the guide
match the image.

It needs Docker that can run privileged containers, and network access to pull
images and gVisor. A run takes about five minutes on a laptop and eight on a GitHub-hosted runner.
It ends with the images it tested, their digests, and `Passed.`

## In CI

`.github/workflows/production-smoke.yml` runs `--image` on a GitHub-hosted
runner. It checks out the release, so its own Compose file, guide and test match
the image. A fix to the test reaches this workflow with the next release. It runs:

- after `release.yml` publishes a release image,
- weekly against the newest release,
- by hand from the Actions tab, with an optional release tag.

The run summary shows the tested image and its digest. If a run fails,
`host.sh diagnostics` saves the step and service logs as the
`production-smoke-diagnostics` artifact, with every configured password, key,
token and secret replaced by `[redacted]`. The test host is removed either way.

## What it checks

1. A fresh deployment of `--from` (default: the release pinned in
   `deploy/production/compose.env.example`) by following the guide.
2. The first owner signs up from the invite, connects GitHub, imports a
   repository, connects a model provider and a webhook, approves and enables
   the jobs. A report runs in the gVisor sandbox at the pinned commit; a failing
   run shows a readable reason; both reach the webhook. A pushed commit is
   detected, resynced and run. Artifacts are in S3. The provider key and the
   GitHub tokens never appear in prompts, webhooks or artifacts.
3. The guide's backup, then its update commands to the image built from this
   working tree.
4. The runner pulls Docker's Claude Code and Codex images at startup, and each
   CLI starts in its image as an unprivileged user.
5. A deterministic agent runs under gVisor through the real workflow and MCP
   broker, reads its webhook payload from both S3 and local storage, and checks
   that artifact credentials, artifact mounts and database DNS are unavailable
   inside its container. In both storage modes, deleting one of two such runs
   deletes its stored files and keeps the other's. This checks transport and
   isolation, not real CLI or provider authentication.
6. After the upgrade, a full restart, and a restore of a backup onto a wiped
   server: password sign-in, run history, artifacts, saved credentials and new
   runs all work.
7. After deploying, upgrading and restoring, web, gateway, worker and runner
   all run the image under test. Its digest is recorded.
8. The edge and storage: plain HTTP only redirects to HTTPS, Caddy's
   certificate verifies against its own local CA and nothing else, and
   anonymous S3 listing and reads are refused.
9. After setup and after the restore: each database login is refused by the
   other database, and web and worker refuse to start without a required
   credential, without printing any secret.

10. A runner on a second gVisor host, from `compose.runner.yaml` with its own
    PostgreSQL, Caddy and egress proxy, set up and registered as the guide
    says. With the first runner drained, a report runs there and reaches the
    webhook, and the run names it. The deterministic agent runs there too, and
    its tool calls reach the worker through that runner's relay, since that
    host has no route to the gateway. The runner is then removed.

The backup and restore steps run `deploy/backup.sh` and `deploy/restore.sh`. The
update step runs the bash block of the guide's "Update and back up" section, so
the published commands are what is tested.

The final PAT-only stage removes App credentials from web and worker, connects
a fine-grained test token through the API, imports its repository, waits for
worker autosync, runs a job, and pushes a real branch before opening a draft PR
against the fake GitHub API. Real GitHub token approval and permission behavior
still need an operator smoke test.

## How it works

`run.sh` builds the image, starts a `docker:dind` host, installs a pinned gVisor
release and registers `runsc`, copies in the working tree and runs the steps
in `host.sh`. For the last step it starts a second such host on a shared Docker
network. `compose.runner-e2e.yaml` gives its Caddy a certificate from the test
CA, and the control plane's services resolve `runner-b.e2e.test` to it. Everything else runs in the app image, so there are no extra
dependencies:

- `compose.e2e.yaml` adds the test services to `compose.production.yaml`:
  RustFS for S3, Caddy with its internal CA, and `fake_services.py`.
- `fake_services.py` serves GitHub's API, OAuth and Git smart HTTP (through
  `git http-backend`), the release smoke test's fake model, and a webhook
  receiver. Docker DNS aliases send `api.github.com`, `github.com` and the test
  hosts to it.
- The test network uses an address range that counts as public, so
  production's public-HTTPS rules for model providers and webhooks apply
  unchanged. `gen_secrets.py` creates a test CA. `host.sh` adds it to a copy of
  the image's CA list and mounts that over the trusted certificates of web,
  gateway, worker and the driver. The image itself is unchanged, so the digest
  under test is the published one.
- `drive.py` uses the deployment over HTTPS like a browser and checks results.
  It trusts only Caddy's local root, which `host.sh` copies out before each
  drive.
- `s3_copy.py` stands in for the S3 provider's tools when backing up the bucket.

Not covered: real GitHub.com and model providers, Caddy's public
certificate issuance, and a read-only S3 key for the gateway. RustFS has one
key here, so the gateway reads with the application key.

If a step fails, the host is kept and the step's log is printed. See service
logs with `docker exec secondshift-e2e-host sh
/opt/secondshift/scripts/production_e2e/host.sh logs`, and remove the hosts with
`docker rm -f -v secondshift-e2e-host secondshift-e2e-runner-host` and
`docker network rm secondshift-e2e`.
