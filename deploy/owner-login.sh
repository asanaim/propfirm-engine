#!/usr/bin/env bash
# Make one owner's sign-in login (D-15.30) and print its Keycloak id, for
# STAFF_OWNERS in .env.prod. The owner signs in to the Office with the
# one-time password printed here, then must set their own password and an
# authenticator app; nobody else knows either.
#
#   deploy/owner-login.sh owner.a@example.com "Owner A"
set -euo pipefail
cd "$(dirname "$0")/.."
email="${1:?usage: deploy/owner-login.sh <email> "<full name>"}"
name="${2:?usage: deploy/owner-login.sh <email> "<full name>"}"
[[ -f .env.prod ]] || { echo "no .env.prod here: run deploy/install.sh first" >&2; exit 1; }
compose=(docker compose --env-file .env.prod -f compose.yaml -f compose.live.yaml -f compose.prod.yaml)
if [[ -n "${PIPRIDGE_COMPOSE_EXTRA:-}" ]]; then compose+=(-f "$PIPRIDGE_COMPOSE_EXTRA"); fi
admin=$(sed -n 's/^KEYCLOAK_ADMIN_PASSWORD=//p' .env.prod)
first="${name%% *}"
last="${name#* }"
once="$(head -c 18 /dev/urandom | base64 | tr -d '\n/+=')Aa1!"
# the script goes in on stdin: no secret on a command line
id=$("${compose[@]}" exec -T -e ADMIN="$admin" -e EMAIL="$email" -e FIRST="$first" \
  -e LAST="$last" -e ONCE="$once" keycloak bash -s <<'IN'
set -euo pipefail
k=/opt/keycloak/bin/kcadm.sh
c=(--config /tmp/owner-login.config)
$k config credentials "${c[@]}" --server http://localhost:8080 --realm master \
  --user admin --password "$ADMIN" >/dev/null 2>&1
id=$($k create users "${c[@]}" -r propfirm -i -s "username=$EMAIL" -s "email=$EMAIL" \
  -s emailVerified=true -s enabled=true -s "firstName=$FIRST" -s "lastName=$LAST" \
  -s 'requiredActions=["UPDATE_PASSWORD","CONFIGURE_TOTP"]')
$k set-password "${c[@]}" -r propfirm --userid "$id" --new-password "$ONCE" --temporary
rm -f /tmp/owner-login.config
echo "$id"
IN
)
echo "login:              $email"
echo "one-time password:  $once   (give it to the owner in person; it works once)"
echo "Keycloak id:        $id"
echo "add to .env.prod:   STAFF_OWNERS=<existing entries;>$id=$name"
echo "then run deploy/install.sh again"
