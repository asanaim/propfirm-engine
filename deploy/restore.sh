#!/usr/bin/env bash
# Restore a backup made by deploy/backup.sh onto an EMPTY server (D-15.30):
# a new server, or this one after `... down -v`. Needs the same .env.prod as
# the server the backup came from, and the code at the backup's revision.
#
#   deploy/restore.sh backups/20261205T120000Z
#
# Refuses when the databases already hold pipridge's data: a restore never
# overwrites a live record (CLAUDE.md: records are append-only).
set -euo pipefail
cd "$(dirname "$0")/.."
dir="${1:?usage: deploy/restore.sh <backup folder>}"
[[ -f .env.prod ]] || { echo "no .env.prod here: use the one the backup's server had" >&2; exit 1; }
(cd "$dir" && sha256sum -c --quiet SHA256SUMS) || { echo "the backup does not match its checksums" >&2; exit 1; }
compose=(docker compose --env-file .env.prod -f compose.yaml -f compose.live.yaml -f compose.prod.yaml)
if [[ -n "${PIPRIDGE_COMPOSE_EXTRA:-}" ]]; then compose+=(-f "$PIPRIDGE_COMPOSE_EXTRA"); fi
# the database login .env.prod names, as compose uses it (else propfirm)
user=$(sed -n 's/^POSTGRES_USER=//p' .env.prod | tail -n 1)
user="${user:-propfirm}"
db=$(sed -n 's/^POSTGRES_DB=//p' .env.prod | tail -n 1)
db="${db:-propfirm}"

"${compose[@]}" up -d --wait postgres
tables=$("${compose[@]}" exec -T postgres psql -U "$user" -d "$db" -tAc \
  "select count(*) from information_schema.tables where table_schema not in ('pg_catalog','information_schema')")
if [[ "$tables" != "0" ]]; then
  echo "STOPPED: the database already holds $tables tables; restore only onto an empty server" >&2
  exit 1
fi
# the empty server's first start made Keycloak's database and login
# (deploy/postgres-init.sh): the dump makes them again, so they go first
"${compose[@]}" exec -T postgres psql -q -U "$user" -d postgres -v ON_ERROR_STOP=1 \
  -c "drop database keycloak" -c "drop role keycloak"
# the dump's two expected complaints: the server's own superuser and its
# database exist already. Any other error stops the restore. Only those two
# statements are left out, never a line of table data (between COPY and \.):
# a stored text that reads like them is restored as it was (audit pass 4, D10)
gunzip -c "$dir/databases.sql.gz" \
  | awk -v u="$user" '
      copy { print; if ($0 == "\\.") copy = 0; next }
      /^COPY .* FROM stdin;$/ { copy = 1; print; next }
      $0 == "CREATE ROLE " u ";" { next }
      index($0, "CREATE DATABASE " u " ") == 1 { next }
      { print }' \
  | "${compose[@]}" exec -T postgres psql -q -U "$user" -d postgres -v ON_ERROR_STOP=1 >/dev/null
# through stdin: the backup folder is readable by its owner only
"${compose[@]}" --profile platform run --rm --no-deps -T --entrypoint tar engine \
  -xzf - -C /var/lib/propfirm < "$dir/anchors.tar.gz"
# the journal: chain intact, every record its restored anchors name
# unchanged, and a full replay identical to the record (python -m
# propfirm.service.verify; exits 1 on any difference)
"${compose[@]}" --profile platform run --rm --no-deps -T --entrypoint /opt/venv/bin/python engine \
  -m propfirm.service.verify | tee "$dir/verify-after-restore.json"
# the security audit trail: its chain and its restored anchors (audit pass 4, D10)
"${compose[@]}" --profile platform run --rm --no-deps -T --entrypoint /opt/venv/bin/python auditor \
  -m propfirm.audit.service --verify | tee "$dir/audit-verify-after-restore.txt"
echo "restored $dir; now: deploy/install.sh (starts and checks everything)"
