#!/usr/bin/env bash
# The production database image's continuous backup, end to end (D-15.99):
# build deploy/postgres, archive WAL and back up to a repository (a local
# folder standing in for Backblaze B2: the same pgBackRest, encrypted),
# lose the server, restore onto a new one from the repository alone, and
# find every committed row. Needs Docker; CI runs it.
#
#   scripts/check_pitr.sh
set -euo pipefail
cd "$(dirname "$0")/.."
tag=pipridge-postgres:check
run="pitr-check-$$"
docker build --progress=plain -t "$tag" deploy/postgres
work=$(mktemp -d)
mkdir -m 1777 "$work/metrics"
cleanup() {
  docker rm -f "$run-a" "$run-b" >/dev/null 2>&1 || true
  docker volume rm "$run-repo" "$run-data-a" "$run-data-b" >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT
docker volume create "$run-repo" >/dev/null
# the repository volume is the postgres user's (uid 70 in the Alpine image)
docker run --rm -v "$run-repo:/repo" --entrypoint chown "$tag" 70:70 /repo
env=(
  -e POSTGRES_USER=propfirm -e POSTGRES_PASSWORD=check -e POSTGRES_DB=propfirm
  -e PGBACKREST_STANZA=pipridge -e PGBACKREST_PG1_PATH=/var/lib/postgresql/18/docker
  -e PGBACKREST_PG1_USER=propfirm -e PGBACKREST_PG1_DATABASE=propfirm
  -e PGBACKREST_REPO1_TYPE=posix -e PGBACKREST_REPO1_PATH=/repo
  -e PGBACKREST_REPO1_CIPHER_TYPE=aes-256-cbc -e PGBACKREST_REPO1_CIPHER_PASS=check-passphrase-only
  -e PGBACKREST_REPO1_RETENTION_FULL_TYPE=time -e PGBACKREST_REPO1_RETENTION_FULL=21
  -e PGBACKREST_COMPRESS_TYPE=zst -e PGBACKREST_START_FAST=y -e PGBACKREST_LOG_LEVEL_FILE=off
)
server=(postgres -c archive_mode=on -c "archive_command=/usr/local/bin/pgbackrest-archive %p"
  -c archive_timeout=60)
ready() { # container [fresh]: a fresh one first runs its init on a temporary server
  for _ in $(seq 1 90); do
    if docker exec "$1" pg_isready -U propfirm -d propfirm -q 2>/dev/null; then
      [[ "${2:-}" != fresh ]] && return 0
      docker logs "$1" 2>&1 | grep -q "PostgreSQL init process complete" && return 0
    fi
    sleep 1
  done
  docker logs "$1"; return 1
}
sql() { docker exec "$1" psql -U propfirm -d propfirm -qtA "${@:2}"; }

docker run -d --name "$run-a" "${env[@]}" -v "$run-data-a:/var/lib/postgresql" \
  -v "$run-repo:/repo" -v "$work/metrics:/metrics" "$tag" "${server[@]}" >/dev/null
ready "$run-a" fresh
docker exec -u postgres "$run-a" pgbackrest stanza-create
docker exec -u postgres "$run-a" pgbackrest check
docker exec -u postgres "$run-a" pgbackrest backup --type=full
sql "$run-a" -c "create table t (i int)" -c "insert into t select generate_series(1, 100)" \
  -c "select pg_switch_wal()" >/dev/null
sql "$run-a" -c "insert into t select generate_series(101, 250)" >/dev/null
last=$(sql "$run-a" -c "select pg_walfile_name(pg_switch_wal())")
archived() { sql "$run-a" -c "select coalesce(last_archived_wal >= '$last', false) from pg_stat_archiver"; }
for _ in $(seq 1 60); do [[ "$(archived)" == t ]] && break; sleep 1; done
[[ "$(archived)" == t ]] \
  || { echo "segment $last was not archived" >&2; exit 1; }
grep -q '^pipridge_wal_archive_last_success_timestamp_seconds [0-9]*$' "$work/metrics/wal.prom"
# the server is lost: killed, its data gone
docker rm -f "$run-a" >/dev/null
docker volume rm "$run-data-a" >/dev/null

# a new server, from the repository alone (as deploy/restore-offsite.sh)
# a new volume is root's, as the image's own entrypoint finds it
docker run --rm "${env[@]}" -v "$run-data-b:/var/lib/postgresql" -v "$run-repo:/repo" \
  --entrypoint sh "$tag" -c 'mkdir -p "$PGBACKREST_PG1_PATH" && chown -R postgres:postgres /var/lib/postgresql \
    && chmod 700 "$PGBACKREST_PG1_PATH" && $(command -v gosu || command -v su-exec) postgres pgbackrest restore'
docker run -d --name "$run-b" "${env[@]}" -v "$run-data-b:/var/lib/postgresql" \
  -v "$run-repo:/repo" -v "$work/metrics:/metrics" "$tag" "${server[@]}" >/dev/null
ready "$run-b"
rows=$(sql "$run-b" -c "select count(*) from t")
[[ "$rows" == 250 ]] || { echo "restored $rows rows, expected 250" >&2; exit 1; }
docker exec -u postgres "$run-b" pgbackrest check
docker exec -u postgres "$run-b" pgbackrest backup --type=full
echo "point in time backup: ok (250 of 250 rows after losing the server)"
