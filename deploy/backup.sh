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
# the anchor files grow while they are read (the engine and the auditor
# append whole lines): each is copied up to its last complete line, then the
# copies archived, so tar never reads a file that changes and no half line is
# kept (audit pass 4, D10)
"${compose[@]}" exec -T engine /opt/venv/bin/python -c '
import io, pathlib, sys, tarfile
out = tarfile.open(fileobj=sys.stdout.buffer, mode="w|gz")
for p in sorted(pathlib.Path("/var/lib/propfirm").iterdir()):
    if p.is_file():
        data = p.read_bytes()
        data = data[: data.rfind(b"\n") + 1]
        info = tarfile.TarInfo(p.name)
        info.size, info.mode, info.mtime = len(data), 0o600, int(p.stat().st_mtime)
        out.addfile(info, io.BytesIO(data))
out.close()
' > "$dir/anchors.tar.gz"
# the database login .env.prod names, as compose uses it (else propfirm)
user=$(sed -n 's/^POSTGRES_USER=//p' .env.prod | tail -n 1)
"${compose[@]}" exec -T postgres pg_dumpall -U "${user:-propfirm}" | gzip > "$dir/databases.sql.gz"
git rev-parse --short HEAD > "$dir/revision" 2>/dev/null || echo unknown > "$dir/revision"
(cd "$dir" && sha256sum anchors.tar.gz databases.sql.gz revision > SHA256SUMS)
du -sh "$dir"
# backups/<UTC time> folders older than 30 days (names checked: nothing else)
find backups -mindepth 1 -maxdepth 1 -type d -name '20[0-9][0-9][01][0-9][0-3][0-9]T*Z' \
  -mtime +30 -print -exec rm -r -- {} +
# for monitoring (D-15.96): the time of this backup, read by node-exporter
# (alert BackupMissing after 26 hours); written whole, then renamed
mkdir -p backups/metrics && chmod 755 backups/metrics
printf 'pipridge_backup_last_success_timestamp_seconds %s\n' "$(date +%s)" > backups/metrics/.backup.tmp
chmod 644 backups/metrics/.backup.tmp && mv backups/metrics/.backup.tmp backups/metrics/backup.prom
echo "backup: $dir (copy it off this server)"
