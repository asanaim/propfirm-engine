#!/usr/bin/env bash
# Install pipridge on an empty Linux server (D-15.30). Run from the
# repository's folder, as a user who may run docker:
#
#   deploy/install.sh --site example.com --office office.example.com \
#     --auth auth.example.com --email ops@example.com
#
# First run: writes .env.prod with new random secrets (mode 600; keep a copy
# with the other production secrets: losing PROPFIRM_SECRETS_KEY makes the
# stored payment secrets unreadable), asks for the Twelve Data key, builds
# and starts the platform, sets up the sign-in server and checks every
# service. A later run keeps .env.prod and updates to the code checked out.
#
# Environment: TWELVE_DATA_API_KEY (else asked), PIPRIDGE_COMPOSE_EXTRA.
# --rehearsal: certificates from Caddy's own authority instead of Let's
# Encrypt, a placeholder price key, for a run without public DNS.
set -euo pipefail
cd "$(dirname "$0")/.."

site="" office="" auth="" email="" rehearsal=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --site) site="$2"; shift 2 ;;
    --office) office="$2"; shift 2 ;;
    --auth) auth="$2"; shift 2 ;;
    --email) email="$2"; shift 2 ;;
    --rehearsal) rehearsal=1; shift ;;
    *) echo "unknown option: $1" >&2; exit 2 ;;
  esac
done

say() { printf '\n== %s\n' "$*"; }
fail() { printf 'STOPPED: %s\n' "$*" >&2; exit 1; }
started=$(date +%s)

say "1/6 checks"
command -v docker >/dev/null || fail "Docker is not installed (https://docs.docker.com/engine/install/)"
docker compose version >/dev/null 2>&1 || fail "the Docker Compose plugin is missing"
docker info >/dev/null 2>&1 || fail "Docker is not running, or this user may not use it"
mem_kb=$(awk '/MemTotal/ {print $2}' /proc/meminfo)
(( mem_kb >= 3800000 )) || echo "warning: $((mem_kb / 1024)) MB of memory; 4 GB or more is advised"
free_kb=$(df -Pk . | awk 'NR==2 {print $4}')
(( free_kb >= 10000000 )) || echo "warning: $((free_kb / 1024 / 1024)) GB free on disk; 20 GB or more is advised"

say "2/6 settings (.env.prod)"
secret() { head -c 32 /dev/urandom | base64 | tr -d '\n'; }
word() { head -c 24 /dev/urandom | base64 | tr -d '\n/+='; }
if [[ ! -f .env.prod ]]; then
  [[ -n "$site" && -n "$office" && -n "$auth" && -n "$email" ]] \
    || fail "first run: give --site, --office, --auth and --email"
  key="${TWELVE_DATA_API_KEY:-}"
  if [[ -z "$key" && $rehearsal == 1 ]]; then key="rehearsal-no-prices"; fi
  if [[ -z "$key" ]]; then
    read -r -s -p "Twelve Data API key (not shown): " key
    echo
  fi
  [[ -n "$key" ]] || fail "a Twelve Data key is needed (prices; CLAUDE.md: no synthetic prices live)"
  umask 077
  {
    echo "# pipridge production settings, written $(date -u +%FT%TZ) by deploy/install.sh"
    echo "# Secrets: keep a copy with the firm's other production secrets."
    echo "SITE_DOMAIN=$site"
    echo "OFFICE_DOMAIN=$office"
    echo "AUTH_DOMAIN=$auth"
    echo "ACME_EMAIL=$email"
    if [[ $rehearsal == 1 ]]; then echo "EDGE_TLS=internal"; fi
    echo "POSTGRES_PASSWORD=$(word)"
    echo "KEYCLOAK_DB_PASSWORD=$(word)"
    echo "KEYCLOAK_ADMIN_PASSWORD=$(word)"
    echo "STAFF_IDP_CLIENT_SECRET=$(word)"
    echo "PROPFIRM_SECRETS_KEY=$(secret)"
    echo "TWELVE_DATA_API_KEY=$key"
    echo "PIPRIDGE_REVISION=$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
    echo "# the name on the sign-in pages (a new brand sets it here)"
    echo "SIGN_IN_NAME=pipridge"
    echo "# Email (SMTP) and the identity check (Didit): needed to sell, to"
    echo "# verify traders and to pay out. Fill in, then run deploy/install.sh again."
    echo "# SMTP_HOST="
    echo "# SMTP_PORT=587"
    echo "# SMTP_TLS=starttls"
    echo "# SMTP_USERNAME="
    echo "# SMTP_PASSWORD="
    echo "# MAIL_FROM="
    echo "# NEWS_ALERT_EMAILS="
    echo "# monitoring alerts (D-15.96), comma-separated; sent through the SMTP above;"
    echo "# empty: NEWS_ALERT_EMAILS, else ACME_EMAIL (D-15.97)"
    echo "# ALERT_EMAILS="
    echo "# a Healthchecks.io ping URL; it emails when the pings stop (deploy/README.md, 12)"
    echo "# HEARTBEAT_URL="
    echo "# the anchors in a write-once bucket (deploy/README.md, 13; D-15.100)"
    echo "# PROPFIRM_ANCHOR_S3_ENDPOINT=https://s3.<region>.backblazeb2.com"
    echo "# PROPFIRM_ANCHOR_S3_REGION=<region>"
    echo "# PROPFIRM_ANCHOR_S3_BUCKET="
    echo "# PROPFIRM_ANCHOR_S3_KEY="
    echo "# PROPFIRM_ANCHOR_S3_KEY_SECRET="
    echo "# offsite backup to Backblaze B2 (deploy/README.md, 6; D-15.99)"
    echo "# PGBACKREST_REPO1_TYPE=s3"
    echo "# PGBACKREST_REPO1_S3_ENDPOINT=s3.<region>.backblazeb2.com"
    echo "# PGBACKREST_REPO1_S3_REGION=<region>"
    echo "# PGBACKREST_REPO1_S3_BUCKET="
    echo "# PGBACKREST_REPO1_S3_KEY="
    echo "# PGBACKREST_REPO1_S3_KEY_SECRET="
    echo "# DIDIT_API_KEY="
    echo "# DIDIT_WORKFLOW_ID="
    echo "# DIDIT_WEBHOOK_SECRET="
  } > .env.prod
  echo "written .env.prod (600)"
else
  sed -i "s/^PIPRIDGE_REVISION=.*/PIPRIDGE_REVISION=$(git rev-parse --short HEAD 2>/dev/null || echo unknown)/" .env.prod
  echo "kept .env.prod"
fi
# added by later versions: a server installed before keeps its file and
# gains the new secret
grep -q '^GRAFANA_ADMIN_PASSWORD=' .env.prod || echo "GRAFANA_ADMIN_PASSWORD=$(word)" >> .env.prod
# the offsite backups' encryption passphrase (D-15.99): without it no
# offsite backup can be read; keep it with the other secrets, off this server
grep -q '^PGBACKREST_REPO1_CIPHER_PASS=' .env.prod || echo "PGBACKREST_REPO1_CIPHER_PASS=$(word)$(word)" >> .env.prod
# the backups' times for monitoring (deploy/backup.sh, the database's WAL
# archive); made here so no container creates it as root; sticky, open to
# the database container's user
mkdir -p backups/metrics && chmod 1777 backups/metrics
compose=(docker compose --env-file .env.prod -f compose.yaml -f compose.live.yaml -f compose.prod.yaml)
# PIPRIDGE_COMPOSE_EXTRA: one more compose file, last (this host's own
# changes; the rehearsal's build settings)
if [[ -n "${PIPRIDGE_COMPOSE_EXTRA:-}" ]]; then compose+=(-f "$PIPRIDGE_COMPOSE_EXTRA"); fi
"${compose[@]}" --profile platform config --quiet || fail "the settings are incomplete (see above)"

say "3/6 build and start (several minutes the first time)"
# the anchors' write-once bucket (D-15.100), once configured: reachable,
# and refusing to delete a locked object, before the engine relies on it
if [[ -n "$(sed -n 's/^PROPFIRM_ANCHOR_S3_ENDPOINT=//p' .env.prod | tail -n 1)" ]]; then
  "${compose[@]}" --profile platform build engine
  "${compose[@]}" --profile platform run --rm --no-deps -T --entrypoint /opt/venv/bin/python engine \
    -m propfirm.journal.anchor_remote --check || fail "the anchor bucket failed its check (above)"
else
  echo "anchor bucket: off (PROPFIRM_ANCHOR_S3_ENDPOINT not set; deploy/README.md, section 13)"
fi
# everything but the edge: the sign-in server imports the development realm
# (demo logins, the dev-cli client), and nothing is public until step 4 has
# removed them (audit pass 4, D02). A failed step 4 stops here, edge closed.
inside=$("${compose[@]}" --profile platform config --services | grep -vx edge)
# shellcheck disable=SC2086  # one service name per word
"${compose[@]}" --profile platform up -d --build --wait --wait-timeout 600 $inside

# offsite backup (D-15.99), once configured: the repository's stanza
# (made once, checked after), WAL archiving checked, and a first full
# backup if there is none yet
if [[ -n "$(sed -n 's/^PGBACKREST_REPO1_TYPE=//p' .env.prod | tail -n 1)" ]]; then
  pgb=("${compose[@]}" exec -T -u postgres postgres pgbackrest)
  "${pgb[@]}" stanza-create
  "${pgb[@]}" check
  if "${pgb[@]}" info | grep -q "no valid backups"; then "${pgb[@]}" backup --type=full; fi
  echo "offsite backup: on"
else
  echo "offsite backup: off (PGBACKREST_REPO1_TYPE not set; deploy/README.md, section 6)"
fi

say "4/6 sign-in server"
"${compose[@]}" --profile platform --profile setup run --rm keycloak-theme
"${compose[@]}" --profile platform up -d --build --wait --wait-timeout 600 edge

say "5/6 checks"
# read, not sourced: a value may hold spaces (STAFF_OWNERS's names)
val() { sed -n "s/^$1=//p" .env.prod | tail -n 1; }
SITE_DOMAIN=$(val SITE_DOMAIN) OFFICE_DOMAIN=$(val OFFICE_DOMAIN)
AUTH_DOMAIN=$(val AUTH_DOMAIN) EDGE_TLS=$(val EDGE_TLS)
command -v curl >/dev/null || fail "curl is needed for the checks"
# through the edge on this server, with each public name (a rehearsal's
# certificates come from Caddy's own authority: not checked)
insecure=(); [[ "${EDGE_TLS:-}" == internal ]] && insecure=(-k)
ok=1
check() { # name url
  local host
  host=$(printf '%s' "$2" | sed -E 's#https://([^/]+).*#\1#')
  if curl -fsS --noproxy "*" "${insecure[@]}" --max-time 20 --resolve "$host:443:127.0.0.1" -o /dev/null "$2"; then
    echo "ok    $1"
  else
    echo "FAIL  $1 ($2)"; ok=0
  fi
}
check "site" "https://$SITE_DOMAIN/"
check "API" "https://$SITE_DOMAIN/api/health"
check "sign-in" "https://$AUTH_DOMAIN/realms/propfirm/.well-known/openid-configuration"
# the Office answers 403 to addresses outside OFFICE_ALLOW, this server's own
# included once the list is narrowed to the staff's: answering is enough here
office=$(curl -sS --noproxy "*" "${insecure[@]}" --max-time 20 \
  --resolve "$OFFICE_DOMAIN:443:127.0.0.1" -o /dev/null -w '%{http_code}' "https://$OFFICE_DOMAIN/" || true)
case "$office" in
  200) echo "ok    Office" ;;
  403) echo "ok    Office (answering; this server is outside OFFICE_ALLOW)" ;;
  *) echo "FAIL  Office (https://$OFFICE_DOMAIN/: ${office:-no answer})"; ok=0 ;;
esac
running=$("${compose[@]}" --profile platform ps --status running --format '{{.Service}}' | sort -u | tr '\n' ' ')
echo "running: $running"
for s in postgres valkey keycloak api engine projector scheduler router twelvedata auditor portal backoffice edge \
  prometheus alertmanager node-exporter grafana; do
  [[ " $running " == *" $s "* ]] || { echo "FAIL  $s is not running"; ok=0; }
done

say "6/6 done in $(( $(date +%s) - started )) s"
if [[ $ok == 1 ]]; then
  echo "Site:    https://$SITE_DOMAIN"
  echo "Office:  https://$OFFICE_DOMAIN"
  echo "Sign-in: https://$AUTH_DOMAIN"
  echo "Monitoring: ssh -L 3000:localhost:3000 <server>, then http://localhost:3000"
  echo "  (admin, GRAFANA_ADMIN_PASSWORD in .env.prod); alerts to ALERT_EMAILS or ACME_EMAIL"
  grep -q '^HEARTBEAT_URL=.' .env.prod || echo "  HEARTBEAT_URL is not set: a host down sends no alert (deploy/README.md, 12)"
  echo "Next: create the two owners' logins (deploy/README.md, \"First owners\")."
else
  fail "a check failed: '${compose[*]} logs <service>' shows why"
fi
