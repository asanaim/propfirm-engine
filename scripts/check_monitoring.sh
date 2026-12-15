#!/usr/bin/env bash
# Checks deploy/monitoring/ with the tools of the pinned releases (D-15.96):
# Prometheus's configuration and alert rules, the alert rule unit tests,
# and the Alertmanager configuration start.sh writes, with and without
# email settings. CI runs it; locally it needs network access to GitHub.
#
#   scripts/check_monitoring.sh
set -euo pipefail
cd "$(dirname "$0")/.."
PROM=3.17.0 PROM_SHA=9a73a05033c76ccec9dba2285eabdd897d347186908fa79417356f915fdb9427
AM=0.35.1 AM_SHA=626bb9ae4486e14044705a6d6a0394f2ad8e3bf40df918f18f15b3d3775aa069
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
fetch() { # name version sha
  local file="$1-$2.linux-amd64.tar.gz"
  curl -fsSL -o "$work/$file" "https://github.com/prometheus/$1/releases/download/v$2/$file"
  echo "$3  $work/$file" | sha256sum -c --quiet
  tar xzf "$work/$file" -C "$work"
}
fetch prometheus "$PROM" "$PROM_SHA"
fetch alertmanager "$AM" "$AM_SHA"
promtool="$work/prometheus-$PROM.linux-amd64/promtool"
amtool="$work/alertmanager-$AM.linux-amd64/amtool"

# the configuration names the rules by their path in the container
mkdir "$work/prom"
cp deploy/monitoring/alerts.yml "$work/prom/"
sed 's#/etc/prometheus/alerts.yml#alerts.yml#' deploy/monitoring/prometheus.yml > "$work/prom/prometheus.yml"
"$promtool" check config "$work/prom/prometheus.yml"
(cd deploy/monitoring && "$promtool" test rules alerts.test.yml)

render() { # file, then VAR=value ...
  local out="$1"; shift
  env -i PATH="$PATH" ALERTMANAGER_CONFIG="$out" ALERTMANAGER_BIN=true "$@" \
    sh deploy/monitoring/alertmanager/start.sh
  "$amtool" check-config "$out"
}
render "$work/am-none.yml"
render "$work/am-email.yml" SMTP_HOST=smtp.example.com SMTP_PORT=587 SMTP_TLS=starttls \
  SMTP_USERNAME=user "SMTP_PASSWORD=it's secret" MAIL_FROM=ops@example.com \
  "ALERT_EMAILS=a@example.com, b@example.com" HEARTBEAT_URL=https://hc-ping.com/00000000-0000-0000-0000-000000000000
grep -q "url: 'https://hc-ping.com/" "$work/am-email.yml"
# no ALERT_EMAILS: the operator's address (D-15.97)
render "$work/am-acme.yml" SMTP_HOST=smtp.example.com MAIL_FROM=ops@example.com ACME_EMAIL=owner@example.com
grep -q "to: 'owner@example.com'" "$work/am-acme.yml"
grep -q "auth_password: 'it''s secret'" "$work/am-email.yml"  # pragma: allowlist secret (a test value)
python3 -c 'import json, sys; json.load(open(sys.argv[1]))' deploy/monitoring/grafana/dashboards/pipridge.json
echo "monitoring configuration: ok"
