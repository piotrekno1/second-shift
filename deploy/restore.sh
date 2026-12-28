#!/bin/sh
# Restore a backup made by backup.sh. See "Update and back up" in
# docs/production-deployment.md.
set -eu
CALLER_DIR=$PWD
cd "$(dirname "$0")/.."
. deploy/common.sh

usage() {
  cat <<'USAGE'
Usage: deploy/restore.sh [-f FILE] DATA [SECRETS]

Restores a backup and starts SecondShift. It changes nothing if SecondShift
already has data on this server.

  DATA      The data backup, like /srv/secondshift-backups/20261027-082400
  SECRETS   Its secrets. Default: /srv/secondshift-secrets/ and the same name
  -f FILE   A Compose file you use on top of SecondShift's own.
USAGE
}

EXTRA_FILE=
while [ $# -gt 0 ]; do
  case "$1" in
  -f)
    [ $# -ge 2 ] || die "$1 needs a value."
    EXTRA_FILE=$(absolute "$2") && shift 2
    ;;
  -h | --help) usage && exit 0 ;;
  -*) usage >&2 && exit 2 ;;
  *) break ;;
  esac
done
if [ $# -lt 1 ] || [ $# -gt 2 ]; then usage >&2 && exit 2; fi
backup=$(absolute "${1%/}")
secrets=$(absolute "${2:-/srv/secondshift-secrets/$(basename "$backup")}")

settings=
stage=checking
finish() {
  code=$?
  trap - EXIT
  [ -z "$settings" ] || rm -rf "$settings"
  release_lock
  [ "$code" != 0 ] || exit 0
  echo >&2
  case "$stage" in
  checking)
    echo "Nothing was restored, and no data was changed." >&2
    ;;
  restoring)
    {
      echo "The restore stopped partway. Fix the cause above, clear what it restored, then run it again. In $PWD:"
      echo "  $(compose_command) down"
      # shellcheck disable=SC2086
      echo "  docker volume rm -f$(printf ' secondshift_%s' $ALL_VOLUMES)"
      [ -z "$RUNNER_FOLDER" ] || echo "  and empty $RUNNER_FOLDER"
    } >&2
    ;;
  starting)
    {
      echo "Your data is restored, but SecondShift didn't start. Keep the data: jobs may already be running."
      echo "Fix the cause above, then run, in $PWD:"
      echo "  $(compose_command) up -d"
    } >&2
    ;;
  esac
  exit "$code"
}
trap finish EXIT
trap 'exit 130' INT TERM

pull_missing "$ARCHIVE_IMAGE" "$POSTGRES_IMAGE"
take_lock

# Check everything before changing anything.
# Backups made without backup.sh have no ID in either folder.
if [ -f "$backup/backup-id" ] || [ -f "$secrets/backup-id" ]; then
  cmp -s "$backup/backup-id" "$secrets/backup-id" ||
    die "$backup and $secrets are from different backups."
fi
check_archive "$secrets/config.tgz"
contents=$(tar -tzf "$secrets/config.tgz")
if echo "$contents" | grep -x "deploy/production/compose.env" >/dev/null; then
  use_setup production
elif echo "$contents" | grep -x "deploy/hosted/compose.env" >/dev/null; then
  use_setup hosted
else
  die "$secrets/config.tgz has no compose.env."
fi

# Compose needs the backup's settings to say where the data goes. Read them from
# a private copy, because the checkout isn't touched yet.
umask 077
settings=$(mktemp -d)
tar -xzf "$secrets/config.tgz" -C "$settings"
for role in $ROLES; do
  [ -s "$settings/deploy/$SETUP/$role.env" ] || die "The backup has no $role.env."
done
ignore_shell_settings "$settings/$ENV_FILE"
if [ "$SETUP" = production ]; then
  RUNNER_FOLDER=$(runner_folder <"$settings/$ENV_FILE")
fi
compose_with "$settings" ${EXTRA_FILE:+-f "$EXTRA_FILE"} config --quiet ||
  die "Compose can't use the settings in this backup."
check_storage "$settings"
for volume in $ALL_VOLUMES; do
  if volume_exists "$volume"; then
    die "The volume secondshift_$volume already exists and may hold live data."
  fi
done

if [ "$SETUP" = production ]; then
  runner_archive=$secrets/runner.tgz
  # Backups made before subscription support kept this archive with the data.
  [ -f "$runner_archive" ] || runner_archive=$backup/runner.tgz
else
  runner_archive=$secrets/runner_data.tgz
fi
check_archive "$runner_archive"
for volume in $DATA_VOLUMES; do check_archive "$backup/$volume.tgz"; done
for database in secondshift secondshift_runner; do check_dump "$backup" "$database.dump"; done
# Last, because it creates the folder if there is none.
if [ "$SETUP" = production ]; then
  mkdir -p "$RUNNER_FOLDER"
  files=$(ls -A "$RUNNER_FOLDER")
  [ -z "$files" ] || die "$RUNNER_FOLDER isn't empty and may hold live data."
fi

echo "The backup is complete. Restoring."
stage=restoring
tar -xzf "$secrets/config.tgz"
if [ "$SETUP" = production ]; then tar -xzf "$runner_archive" -C "$RUNNER_FOLDER"; fi
dc up -d --wait postgres
for database in secondshift secondshift_runner; do
  dc exec -T postgres pg_restore -U postgres -d "$database" --no-owner \
    --role="$database" --exit-on-error <"$backup/$database.dump"
done
dc create web runner caddy
if [ "$SETUP" = hosted ]; then
  docker run --rm -v secondshift_runner_data:/volume -v "$secrets:/backup:ro" \
    "$ARCHIVE_IMAGE" tar -xzf /backup/runner_data.tgz -C /volume
fi
for volume in $DATA_VOLUMES; do
  docker run --rm -v "secondshift_$volume:/volume" -v "$backup:/backup:ro" \
    "$ARCHIVE_IMAGE" tar -xzf "/backup/$volume.tgz" -C /volume
done

echo "Data restored. Starting SecondShift."
stage=starting
dc up -d
echo "SecondShift is starting. Sign in and open an earlier run's report to check the restore."
