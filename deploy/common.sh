# Shared by backup.sh and restore.sh, which run it from the checkout.
# shellcheck shell=sh

SERVICES="caddy web gateway worker runner"
ARCHIVE_IMAGE=alpine:3.22
# The same as the postgres service in the Compose files.
POSTGRES_IMAGE=postgres:18-bookworm

die() {
  echo "$*" >&2
  exit 1
}

# An absolute path, from the folder the person ran the script in.
absolute() {
  case "$1" in
  /*) echo "$1" ;;
  *) echo "$CALLER_DIR/$1" ;;
  esac
}

use_setup() {
  SETUP=$1
  ENV_FILE=deploy/$SETUP/compose.env
  DATA_VOLUMES="artifacts caddy_data caddy_config"
  ALL_VOLUMES="postgres_data $DATA_VOLUMES"
  if [ "$SETUP" = hosted ]; then ALL_VOLUMES="$ALL_VOLUMES runner_data"; fi
}

# One backup or restore at a time. A second one would start or stop services
# under the first.
LOCK=deploy/.backup-lock
locked=no
take_lock() {
  mkdir "$LOCK" 2>/dev/null ||
    die "Another backup or restore is running. If none is, remove $PWD/$LOCK."
  locked=yes
}

release_lock() {
  if [ "$locked" = yes ]; then rmdir "$LOCK"; fi
}

volume_exists() {
  found=$(docker volume ls -q --filter "name=^secondshift_$1\$") || exit 1
  [ -n "$found" ]
}

# Where Compose keeps our volumes, with the settings in folder $1.
storage_of() {
  folder=$1
  shift
  rendered=$(docker compose -p secondshift --project-directory "$folder" \
    --env-file "$folder/$ENV_FILE" -f "compose.$SETUP.yaml" "$@" config) || exit 1
  names=$(echo "$ALL_VOLUMES" | tr ' ' '|')
  echo "$rendered" | grep -E "^ +(source: ($names)|name: secondshift_($names))\$" | sort
}

# The scripts read and write the volumes by name, so a Compose file on top must
# not rename or replace them.
check_storage() {
  [ -n "$EXTRA_FILE" ] || return 0
  ours=$(storage_of "$1")
  merged=$(storage_of "$1" -f "$EXTRA_FILE")
  [ -n "$ours" ] || die "Couldn't read the volumes from docker compose config."
  [ "$ours" = "$merged" ] ||
    die "$EXTRA_FILE changes where SecondShift stores its data. These scripts can't back it up or restore it."
}

dc() {
  docker compose -p secondshift --env-file "$ENV_FILE" -f "compose.$SETUP.yaml" \
    ${EXTRA_FILE:+-f "$EXTRA_FILE"} "$@"
}

# Compose prefers the shell's variables to the env file. Drop the ones the file
# sets, so an exported RUNNER_ROOT or password can't replace the real one.
ignore_shell_settings() {
  for name in $(sed -n 's/^\([A-Za-z_][A-Za-z0-9_]*\)=.*/\1/p' "$1"); do
    unset "$name"
  done
}

# The runner folder from the compose.env on stdin. Only a plain path, because
# Compose would read quotes, comments and variables differently than we do.
runner_folder() {
  value=$(sed -n 's/^RUNNER_ROOT=//p' | tail -n 1)
  case "$value" in
  "" | / | [!/]* | *[!A-Za-z0-9/._-]*)
    die "RUNNER_ROOT in compose.env must be a plain absolute path, with no quotes, spaces or comments."
    ;;
  esac
  echo "$value"
}

pull_missing() {
  for image in "$@"; do
    docker image inspect "$image" >/dev/null 2>&1 || docker pull -q "$image" >/dev/null
  done
}

# Read a whole dump. Listing its contents would miss a truncated one.
check_dump() {
  docker run --rm -v "$1:/backup:ro" "$POSTGRES_IMAGE" \
    pg_restore -f /dev/null "/backup/$2" || die "$1/$2 is damaged."
}

check_archive() {
  tar -tzf "$1" >/dev/null || die "$1 is missing or damaged."
}
