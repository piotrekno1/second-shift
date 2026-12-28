#!/bin/sh
# Back up a Docker Compose deployment. See "Update and back up" in
# docs/production-deployment.md.
set -eu
CALLER_DIR=$PWD
cd "$(dirname "$0")/.."
. deploy/common.sh

usage() {
  cat <<'USAGE'
Usage: deploy/backup.sh [options]

Stops SecondShift, backs it up, checks the backup and starts it again.

  --to DIR          Data backups. Default: /srv/secondshift-backups
  --secrets-to DIR  Keys and logins, to store apart from the data.
                    Default: /srv/secondshift-secrets
  --no-start        Leave SecondShift stopped, to copy an S3 bucket.
  -f FILE           A Compose file you use on top of SecondShift's own.
USAGE
}

data_root=/srv/secondshift-backups
secrets_root=/srv/secondshift-secrets
start=yes
EXTRA_FILE=
while [ $# -gt 0 ]; do
  case "$1" in
  --to | --secrets-to | -f)
    [ $# -ge 2 ] || die "$1 needs a value."
    case "$1" in
    --to) data_root=$(absolute "$2") ;;
    --secrets-to) secrets_root=$(absolute "$2") ;;
    -f) EXTRA_FILE=$(absolute "$2") ;;
    esac
    shift 2
    ;;
  --no-start) start=no && shift ;;
  -h | --help) usage && exit 0 ;;
  *) usage >&2 && exit 2 ;;
  esac
done
[ "$data_root" != "$secrets_root" ] || die "Keep the secrets in a different folder from the data."

if [ -f deploy/production/compose.env ] && [ -f deploy/hosted/compose.env ]; then
  die "Both deploy/production and deploy/hosted have a compose.env. Move the one you don't use away."
elif [ -f deploy/production/compose.env ]; then
  use_setup production
  RUNNER_FOLDER=$(runner_folder <"$ENV_FILE")
  ls -A "$RUNNER_FOLDER" >/dev/null
elif [ -f deploy/hosted/compose.env ]; then
  use_setup hosted
else
  die "No compose.env in deploy/production or deploy/hosted."
fi
for role in $ROLES; do
  [ -s "deploy/$SETUP/$role.env" ] || die "deploy/$SETUP/$role.env is missing or empty."
done
ignore_shell_settings "$ENV_FILE"

backup=
stopped=no
finish() {
  code=$?
  trap - EXIT
  if [ "$code" != 0 ] && [ -n "$backup" ]; then
    echo "The backup failed. Don't use $backup or $secrets." >&2
  fi
  if [ "$stopped" = yes ] && [ -n "$running" ] && { [ "$start" = yes ] || [ "$code" != 0 ]; }; then
    echo "Starting SecondShift again."
    # Starts the same containers. `up` could apply an edited compose.env.
    # shellcheck disable=SC2086
    dc start $running || { echo "SecondShift didn't start. In $PWD, run: $(compose_command) up -d" >&2 && code=1; }
  fi
  release_lock
  exit "$code"
}
trap finish EXIT
trap 'exit 130' INT TERM

pull_missing "$ARCHIVE_IMAGE" "$POSTGRES_IMAGE"
take_lock
check_storage "$PWD"
for volume in $ALL_VOLUMES; do
  volume_exists "$volume" || die "The volume secondshift_$volume doesn't exist, so it can't be backed up."
done
if [ "$SETUP" = production ]; then
  # An edited RUNNER_ROOT applies only once the runner is recreated. Until then
  # its logins are still in the old folder.
  runner=$(dc ps -aq runner)
  [ -n "$runner" ] || die "The runner has no container, so its folder can't be checked. Start SecondShift first."
  mounts=$(docker inspect -f '{{range .Mounts}}{{println .Type .Source .Destination}}{{end}}' "$runner")
  echo "$mounts" | grep -Fx "bind $RUNNER_FOLDER $RUNNER_FOLDER" >/dev/null ||
    die "The runner doesn't use $RUNNER_FOLDER, the RUNNER_ROOT in compose.env. If you edited it, put the old value back, or move the data and run: $(compose_command) up -d"
fi
up=$(dc ps --status running --services)
running=
for service in $SERVICES; do
  if echo "$up" | grep -x "$service" >/dev/null; then running="$running $service"; fi
done
echo "$up" | grep -x postgres >/dev/null || die "PostgreSQL isn't running, so it can't be backed up."

umask 077
stamp=$(date -u +%Y%m%d-%H%M%S) # UTC, which never repeats an hour
for folder in "$data_root/$stamp" "$secrets_root/$stamp"; do
  [ ! -e "$folder" ] || die "$folder already exists."
done
# Renamed when complete, so a failed backup never looks like a good one.
backup=$data_root/$stamp.partial
secrets=$secrets_root/$stamp.partial
mkdir -p "$data_root" "$secrets_root"
mkdir "$backup" "$secrets"

echo "Stopping SecondShift."
stopped=yes
# shellcheck disable=SC2086
dc stop $SERVICES

echo "Backing up."
for database in secondshift secondshift_runner; do
  dc exec -T postgres pg_dump -U postgres -Fc "$database" >"$backup/$database.dump"
done
# -h saves the contents of symlinked files, not the links.
tar -chzf "$secrets/config.tgz" "deploy/$SETUP"
if [ "$SETUP" = production ]; then
  tar -czf "$secrets/runner.tgz" -C "$RUNNER_FOLDER" --exclude=./sessions .
else
  docker run --rm -v secondshift_runner_data:/volume:ro -v "$secrets:/backup" \
    "$ARCHIVE_IMAGE" tar -czf /backup/runner_data.tgz --exclude=./sessions -C /volume .
fi
for volume in $DATA_VOLUMES; do
  docker run --rm -v "secondshift_$volume:/volume:ro" -v "$backup:/backup" \
    "$ARCHIVE_IMAGE" tar -czf "/backup/$volume.tgz" -C /volume .
done

echo "Checking the backup."
for database in secondshift secondshift_runner; do check_dump "$backup" "$database.dump"; done
for archive in "$backup"/*.tgz "$secrets"/*.tgz; do check_archive "$archive"; done
# The same ID in both folders, so a restore can't mix two backups.
id=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')
echo "$id" >"$backup/backup-id"
echo "$id" >"$secrets/backup-id"
mv "$backup" "$data_root/$stamp"
mv "$secrets" "$secrets_root/$stamp"

echo "Data:    $data_root/$stamp"
echo "Secrets: $secrets_root/$stamp (store these apart from the data)"
storage=$(sed -n 's/^ARTIFACT_STORAGE=//p' "$ENV_FILE" | tail -n 1)
if [ "${storage:-s3}" = s3 ]; then
  echo "Your S3 bucket isn't in this backup. Copy it yourself, or rely on its versioning."
fi
if [ "$start" = no ]; then
  echo "SecondShift is stopped. To start it, in $PWD, run: $(compose_command) up -d"
fi
