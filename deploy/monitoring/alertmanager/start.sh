#!/bin/sh
# Alertmanager's settings from the environment (.env.prod), written at each
# start inside the container (D-15.96): the SMTP settings the platform's
# own email uses, and ALERT_EMAILS (comma-separated). Without them alerts
# are kept and shown in Grafana, and nothing is sent.
set -eu
q() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/''/g")"; }
out="${ALERTMANAGER_CONFIG:-/tmp/alertmanager.yml}"  # tests and CI set both
host="${SMTP_HOST:-}" from="${MAIL_FROM:-}" to="${ALERT_EMAILS:-}"
{
  echo "route:"
  echo "  receiver: email"
  echo "  group_by: [alertname]"
  echo "  group_wait: 30s"
  echo "  group_interval: 5m"
  echo "  repeat_interval: 4h"
  echo "  routes:"
  echo "    - matchers: ['severity=\"critical\"']"
  echo "      receiver: email"
  echo "      repeat_interval: 1h"
  echo "inhibit_rules:"
  echo "  - source_matchers: ['alertname=\"EngineDown\"']"
  echo "    target_matchers: ['alertname=~\"EngineStalled|PriceStale|DecisionsSlow|SymbolsFrozen\"']"
  echo "receivers:"
  echo "  - name: email"
  if [ -n "$host" ] && [ -n "$from" ] && [ -n "$to" ]; then
    case "${SMTP_TLS:-starttls}" in starttls) tls=true ;; *) tls=false ;; esac
    echo "    email_configs:"
    echo "      - to: $(q "$to")"
    echo "        from: $(q "$from")"
    echo "        smarthost: $(q "$host:${SMTP_PORT:-587}")"
    echo "        require_tls: $tls"
    echo "        send_resolved: true"
    if [ -n "${SMTP_USERNAME:-}" ]; then
      echo "        auth_username: $(q "$SMTP_USERNAME")"
      echo "        auth_password: $(q "${SMTP_PASSWORD:-}")"
    fi
  else
    echo "alertmanager: SMTP_HOST, MAIL_FROM or ALERT_EMAILS not set; no alert email is sent" >&2
  fi
} > "$out"
exec "${ALERTMANAGER_BIN:-/bin/alertmanager}" --config.file="$out" --storage.path=/alertmanager "$@"
