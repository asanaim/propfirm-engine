#!/usr/bin/env bash
# A backup of a running pipridge server (D-15.30): the anchors (the journal's
# and the audit trail's tamper evidence) first, then every database
# (pipridge's and Keycloak's logins), into backups/<UTC time>/. Anchors first:
# the databases then hold at least everything the anchors name.
#
#   deploy/backup.sh            # then copy the folder off the server
#
# Kept here 30 days, then deleted: the databases hold Twelve Data prices,
# which may be kept only 30 days after the subscription ends (CLAUDE.md;
# the outline's backup rule). Keep the offsite copies to the same limit.
#
# Not in the backup: Valkey (working queues, rebuilt), the edge's
# certificates (obtained again), .env.prod (keep it with the other secrets;
# a restore needs the same one).
set -euo pipefail
cd "$(dirname "$0")/.."
[[ -f .env.prod ]] || { echo "no .env.prod here" >&2; exit 1; }
compose=(docker compose --env-file .env.prod -f compose.yaml -f compose.live.yaml -f compose.prod.yaml)
if [[ -n "${PIPRIDGE_COMPOSE_EXTRA:-}" ]]; then compose+=(-f "$PIPRIDGE_COMPOSE_EXTRA"); fi
dir="backups/$(date -u +%Y%m%dT%H%M%SZ)"
umask 077
mkdir -p "$dir"
"${compose[@]}" exec -T engine tar -czf - -C /var/lib/propfirm . > "$dir/anchors.tar.gz"
"${compose[@]}" exec -T postgres pg_dumpall -U "${POSTGRES_USER:-propfirm}" | gzip > "$dir/databases.sql.gz"
git rev-parse --short HEAD > "$dir/revision" 2>/dev/null || echo unknown > "$dir/revision"
(cd "$dir" && sha256sum anchors.tar.gz databases.sql.gz revision > SHA256SUMS)
du -sh "$dir"
# backups/<UTC time> folders older than 30 days (names checked: nothing else)
find backups -mindepth 1 -maxdepth 1 -type d -name '20[0-9][0-9][01][0-9][0-3][0-9]T*Z' \
  -mtime +30 -print -exec rm -r -- {} +
echo "backup: $dir (copy it off this server)"
