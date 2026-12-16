#!/usr/bin/env bash
# Release a new revision only after it replays the live journal identically
# (D-15.117; build plan step 7). Run on the production server, from the
# repository's folder, in place of `git pull && deploy/install.sh`:
#
#   git fetch && deploy/release.sh origin/main
#   deploy/release.sh --check-only <ref>     # the gate alone, no deploy
#
# 1. checks the revision out into its own folder (.release/<rev>), leaving the
#    running code as it is;
# 2. takes a backup (deploy/backup.sh) with the running code;
# 3. builds the revision's engine image under its own name (the running
#    images are not touched) and runs its release check against the live
#    database: the journal copied into a scratch schema, then the chain and
#    a full replay with the NEW code (python -m propfirm.service.release_check).
#    The live engine keeps running; the copy is dropped afterwards;
# 4. only when the replay is identical: checks the revision out here and
#    runs deploy/install.sh. Any difference, or a replay that is not
#    possible, stops before anything changes.
#
# Every run is logged in backups/releases.log (time, revision, outcome).
set -euo pipefail
cd "$(dirname "$0")/.."

check_only=0
ref=""
while [[ $# -gt 0 ]]; do
  case "$1" in
    --check-only) check_only=1; shift ;;
    -*) echo "unknown option: $1" >&2; exit 2 ;;
    *) ref="$1"; shift ;;
  esac
done
[[ -n "$ref" ]] || { echo "usage: deploy/release.sh [--check-only] <git revision>" >&2; exit 2; }

say() { printf '\n== %s\n' "$*"; }
fail() { printf 'STOPPED: %s\n' "$*" >&2; log "refused: $*"; exit 1; }
here=$(pwd)
mkdir -p backups
log() { printf '%s %s %s\n' "$(date -u +%FT%TZ)" "${short:-?}" "$*" >> "$here/backups/releases.log"; }

[[ -f .env.prod ]] || { echo "no .env.prod here: run deploy/install.sh first" >&2; exit 1; }
rev=$(git rev-parse --verify "${ref}^{commit}") || { echo "not a revision: $ref" >&2; exit 2; }
short=$(git rev-parse --short "$rev")
running=$(git rev-parse --short HEAD)
if [[ -n "$(git status --porcelain --untracked-files=no)" ]]; then
  fail "the checkout has local changes; a release needs a clean tree"
fi

files=(-f compose.yaml -f compose.live.yaml -f compose.prod.yaml)
if [[ -n "${PIPRIDGE_COMPOSE_EXTRA:-}" ]]; then files+=(-f "$PIPRIDGE_COMPOSE_EXTRA"); fi
live=(docker compose --env-file .env.prod "${files[@]}")

say "1/4 revision $short (running: $running)"
tree="$here/.release/$short"
cleanup() {
  git -C "$here" worktree remove --force "$tree" >/dev/null 2>&1 || true
  docker image rm -f pipridge-release-engine >/dev/null 2>&1 || true
}
trap cleanup EXIT
rm -rf "$tree"
git worktree add --detach "$tree" "$rev" >/dev/null

say "2/4 backup with the running code"
deploy/backup.sh

say "3/4 release check: the new code replays the live journal"
(cd "$tree" && docker compose -p pipridge-release --env-file "$here/.env.prod" "${files[@]}" \
  --profile platform build engine) || fail "the new engine image did not build"
pg=$("${live[@]}" ps -q postgres)
[[ -n "$pg" ]] || fail "the database is not running"
network=$(docker inspect -f '{{range $name, $_ := .NetworkSettings.Networks}}{{$name}} {{end}}' "$pg" | awk '{print $1}')
db_url=$("${live[@]}" --profile platform exec -T engine printenv DATABASE_URL) \
  || fail "the engine is not running (its database address is read from it)"
set +e
result=$(docker run --rm --network "$network" -e DATABASE_URL="$db_url" \
  --entrypoint /opt/venv/bin/python pipridge-release-engine -m propfirm.service.release_check)
status=$?
set -e
echo "$result"
[[ $status -eq 0 ]] || fail "the new code does not replay the journal identically: $result"
log "replays identically: $result"

if [[ $check_only == 1 ]]; then
  say "4/4 check only: nothing deployed"
  exit 0
fi

say "4/4 deploy"
git checkout --quiet --detach "$rev"
log "deploying (was $running)"
deploy/install.sh
log "deployed"
