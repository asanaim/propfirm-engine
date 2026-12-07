#!/bin/bash
# Keycloak setup run at every start (compose job `keycloak-theme`); safe to
# run again. 1. The pipridge sign-in themes. 2. Sign in with Google (rule
# AC26), only when GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are set: the
# "Continue with Google" button appears on the trader sign-in page; a
# Google sign-in still asks for the authenticator code (an OTP step after
# the Google step), so a second factor is never skipped. Unset both to
# switch the button off again.
set -euo pipefail
k=/opt/keycloak/bin/kcadm.sh
c=(--config /tmp/kcadm.config)
R=propfirm

# Keycloak reports ready before it finishes its first start (the realm
# import, the admin login) and answers 503 meanwhile: try for two minutes
for try in $(seq 1 60); do
  if $k config credentials "${c[@]}" --server http://keycloak:8080 --realm master \
    --user admin --password "$ADMIN_PASSWORD"; then
    break
  fi
  if [[ $try == 60 ]]; then echo "Keycloak did not accept the admin login" >&2; exit 1; fi
  sleep 2
done

# 1. themes
$k update "realms/$R" "${c[@]}" -s loginTheme=pipridge
bo=$($k get clients "${c[@]}" -r $R -q clientId=backoffice --fields id --format csv --noquotes)
$k update "clients/$bo" "${c[@]}" -r $R -s attributes.login_theme=pipridge-staff
echo "pipridge sign-in themes set"

# the outside sign-in used (Google) in the Office's tokens, claim `idp`: the
# API refuses an Office login that has one (audit pass 4, D06). Realms made
# before the realm file had the mapper get it here.
has_idp=$($k get "clients/$bo/protocol-mappers/models" "${c[@]}" -r $R --fields name --format csv --noquotes | grep -cx idp || true)
if [[ "$has_idp" == 0 ]]; then
  $k create "clients/$bo/protocol-mappers/models" "${c[@]}" -r $R -s name=idp \
    -s protocol=openid-connect -s protocolMapper=oidc-usersessionmodel-note-mapper \
    -s 'config."user.session.note"=identity_provider' -s 'config."claim.name"=idp' \
    -s 'config."jsonType.label"=String' -s 'config."access.token.claim"=true' \
    -s 'config."id.token.claim"=false' -s 'config."introspection.token.claim"=true'
  echo "Office tokens name the outside sign-in"
fi

# 2. production (compose.prod.yaml, D-15.30): the two web apps' real
# addresses, no development client, no demo logins, the leavers' service
# account's own secret. Development leaves all of it as the realm file has it.
if [[ "${PIPRIDGE_PRODUCTION:-0}" == "1" ]]; then
  : "${SITE_URL:?}" "${OFFICE_URL:?}" "${STAFF_IDP_CLIENT_SECRET:?}"
  for pair in "portal $SITE_URL" "backoffice $OFFICE_URL"; do
    set -- $pair
    id=$($k get clients "${c[@]}" -r $R -q clientId="$1" --fields id --format csv --noquotes)
    $k update "clients/$id" "${c[@]}" -r $R -s "redirectUris=[\"$2/*\"]" \
      -s "webOrigins=[\"$2\"]" -s "attributes.\"post.logout.redirect.uris\"=$2/*"
  done
  dev=$($k get clients "${c[@]}" -r $R -q clientId=dev-cli --fields id --format csv --noquotes)
  if [[ -n "$dev" ]]; then
    $k delete "clients/$dev" "${c[@]}" -r $R
  fi
  for demo in trader1@example.com trader2@example.com staff1@example.com admin1@example.com; do
    uid=$($k get users "${c[@]}" -r $R -q username="$demo" -q exact=true --fields id --format csv --noquotes)
    if [[ -n "$uid" ]]; then
      $k delete "users/$uid" "${c[@]}" -r $R
    fi
  done
  cut=$($k get clients "${c[@]}" -r $R -q clientId=staff-cutoff --fields id --format csv --noquotes)
  $k update "clients/$cut" "${c[@]}" -r $R -s "secret=$STAFF_IDP_CLIENT_SECRET"
  echo "production: addresses set, development client and demo logins removed"
  # sign-up only with a verified email (audit pass 4, D04): else anyone can
  # take a victim's address first and share the account once its owner
  # links Google. Verifying needs Keycloak to send email: without SMTP,
  # sign-up stays closed.
  if [[ -n "${SMTP_HOST:-}" && -n "${MAIL_FROM:-}" ]]; then
    # Keycloak keeps these as text: quoted, so kcadm sends strings
    smtp=(-s "smtpServer.host=$SMTP_HOST" -s "smtpServer.port=\"${SMTP_PORT:-587}\""
      -s "smtpServer.from=$MAIL_FROM" -s "smtpServer.fromDisplayName=pipridge")
    if [[ "${SMTP_TLS:-starttls}" == implicit ]]; then
      smtp+=(-s 'smtpServer.ssl="true"' -s 'smtpServer.starttls="false"')
    else
      smtp+=(-s 'smtpServer.ssl="false"' -s 'smtpServer.starttls="true"')
    fi
    if [[ -n "${SMTP_USERNAME:-}" ]]; then
      smtp+=(-s 'smtpServer.auth="true"' -s "smtpServer.user=$SMTP_USERNAME" -s "smtpServer.password=${SMTP_PASSWORD:-}")
    else
      smtp+=(-s 'smtpServer.auth="false"')
    fi
    $k update "realms/$R" "${c[@]}" "${smtp[@]}" -s verifyEmail=true -s registrationAllowed=true
    echo "production: sign-up open, email verified first"
  else
    $k update "realms/$R" "${c[@]}" -s verifyEmail=true -s registrationAllowed=false
    echo "production: sign-up CLOSED until SMTP_HOST and MAIL_FROM are set (.env.prod)" >&2
  fi
fi

# 3. Google
FLOW="otp-after-social-sign-in"
has_google=$($k get identity-provider/instances "${c[@]}" -r $R --fields alias --format csv --noquotes | grep -cx google || true)
if [[ -z "${GOOGLE_CLIENT_ID:-}" || -z "${GOOGLE_CLIENT_SECRET:-}" ]]; then
  if [[ "$has_google" != 0 ]]; then
    $k update identity-provider/instances/google "${c[@]}" -r $R -s enabled=false
    echo "Google sign-in switched off (no keys set)"
  else
    echo "Google sign-in not set up (no keys set)"
  fi
  exit 0
fi

# the OTP step after a Google sign-in, recorded as "otp" in the token's amr;
# each part is checked on its own, so a run cut short is completed next time
if ! $k get authentication/flows "${c[@]}" -r $R --fields alias --format csv --noquotes | grep -qxF "$FLOW"; then
  $k create authentication/flows "${c[@]}" -r $R -s "alias=$FLOW" -s providerId=basic-flow \
    -s topLevel=true -s builtIn=false -s "description=Authenticator code after Google (AC26)"
fi
steps() { $k get "authentication/flows/$FLOW/executions" "${c[@]}" -r $R; }
if ! steps | grep -q '"providerId" : "auth-otp-form"'; then
  $k create "authentication/flows/$FLOW/executions/execution" "${c[@]}" -r $R -s provider=auth-otp-form
fi
ex=$($k get "authentication/flows/$FLOW/executions" "${c[@]}" -r $R --fields id --format csv --noquotes | head -1)
if ! steps | grep -q '"requirement" : "REQUIRED"'; then
  $k update "authentication/flows/$FLOW/executions" "${c[@]}" -r $R -b "{\"id\":\"$ex\",\"requirement\":\"REQUIRED\"}"
fi
if ! steps | grep -q '"authenticationConfig"'; then
  $k create "authentication/executions/$ex/config" "${c[@]}" -r $R -s alias=amr-otp-social \
    -s 'config."default.reference.value"=otp' -s 'config."default.reference.maxAge"=36000'
fi

settings=(-s enabled=true -s displayName=Google -s trustEmail=true
  -s "firstBrokerLoginFlowAlias=first broker login" -s "postBrokerLoginFlowAlias=$FLOW"
  -s "config.clientId=$GOOGLE_CLIENT_ID" -s "config.clientSecret=$GOOGLE_CLIENT_SECRET"
  -s config.syncMode=IMPORT -s config.defaultScope="openid profile email")
if [[ "$has_google" == 0 ]]; then
  $k create identity-provider/instances "${c[@]}" -r $R -s alias=google -s providerId=google "${settings[@]}"
else
  $k update identity-provider/instances/google "${c[@]}" -r $R "${settings[@]}"
fi
echo "Google sign-in on"
