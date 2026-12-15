#!/usr/bin/env bash
# Restore the databases from the offsite repository (Backblaze B2 through
# pgBackRest, D-15.99) onto an EMPTY server: a new one, or this one after
# `docker compose ... down -v`. Needs the same .env.prod as the lost
# server (the B2 key and PGBACKREST_REPO1_CIPHER_PASS above all), and the
# code at a revision with the same database migrations.
#
#   deploy/restore-offsite.sh                      # to the last archived WAL
#   deploy/restore-offsite.sh backups/<UTC time>   # and that backup's anchors
#
# It restores to the end of the archive: everything up to about a minute
# before the loss. Not to an earlier moment: the engine refuses a journal
# older than its anchors (CLAUDE.md: records are append-only).
#
# The anchors (the journal's and the audit trail's tamper evidence) are not
# in the database. Give the latest backup folder copied off the server to
# restore them; without one the engine starts new anchors from the restored
# journal, and the evidence before the loss rests on that folder only.
set -euo pipefail
cd "$(dirname "$0")/.."
anchors="${1:-}"
[[ -f .env.prod ]] || { echo "no .env.prod here: use the lost server's" >&2; exit 1; }
[[ -n "$(sed -n 's/^PGBACKREST_REPO1_TYPE=//p' .env.prod | tail -n 1)" ]] \
  || { echo "PGBACKREST_REPO1_TYPE is not set in .env.prod: no offsite repository" >&2; exit 1; }
if [[ -n "$anchors" ]]; then
  (cd "$anchors" && sha256sum -c --quiet SHA256SUMS) || { echo "$anchors does not match its checksums" >&2; exit 1; }
fi
compose=(docker compose --env-file .env.prod -f compose.yaml -f compose.live.yaml -f compose.prod.yaml)
if [[ -n "${PIPRIDGE_COMPOSE_EXTRA:-}" ]]; then compose+=(-f "$PIPRIDGE_COMPOSE_EXTRA"); fi
mkdir -p backups/metrics && chmod 1777 backups/metrics

"${compose[@]}" build postgres
# never over a database: the restore runs only where there is none
# shellcheck disable=SC2016  # expanded inside the container
# as root, as the image's own entrypoint: a new volume is root's; the
# restore itself runs as the database's user
"${compose[@]}" run --rm --no-deps -T --entrypoint sh postgres -c '
  set -eu
  if [ -s "$PGBACKREST_PG1_PATH/PG_VERSION" ]; then
    echo "STOPPED: a database exists here; restore only onto an empty server" >&2
    exit 1
  fi
  mkdir -p "$PGBACKREST_PG1_PATH"
  chown -R postgres:postgres /var/lib/postgresql
  chmod 700 "$PGBACKREST_PG1_PATH"
  as=$(command -v gosu || command -v su-exec)  # whichever the image has
  "$as" postgres pgbackrest info
  "$as" postgres pgbackrest restore
'
# PostgreSQL replays the archive to its end, then opens
"${compose[@]}" up -d --wait --wait-timeout 1800 postgres
# a new timeline from here: a full backup starts its history
"${compose[@]}" exec -T -u postgres postgres pgbackrest check
"${compose[@]}" exec -T -u postgres postgres pgbackrest backup --type=full

if [[ -n "$anchors" ]]; then
  "${compose[@]}" --profile platform run --rm --no-deps -T --entrypoint tar engine \
    -xzf - -C /var/lib/propfirm < "$anchors/anchors.tar.gz"
fi
out="backups/restore-offsite-$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$out"
# the journal: chain intact, every record the anchors name unchanged, and a
# full replay identical to the record (exits 1 on any difference)
"${compose[@]}" --profile platform run --rm --no-deps -T --entrypoint /opt/venv/bin/python engine \
  -m propfirm.service.verify | tee "$out/verify-after-restore.json"
"${compose[@]}" --profile platform run --rm --no-deps -T --entrypoint /opt/venv/bin/python auditor \
  -m propfirm.audit.service --verify | tee "$out/audit-verify-after-restore.txt"
echo "restored from the offsite repository; now: deploy/install.sh (starts and checks everything)"
