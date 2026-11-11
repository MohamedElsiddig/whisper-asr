#!/bin/sh
# make redeploy-app: the ONLY supported way to redeploy the app. Builds HEAD (never the dirty tree) in a throwaway
# git worktree, recreates the app with a plain `docker compose up -d --no-build app` (never `-f`, which would bypass
# .env's COMPOSE_FILE and drop the Wyoming/LM proxy ports), waits for healthy, then runs scripts/verify-live.sh.
# Env: BUILD_TIMEOUT (s, default 1800), HEALTH_TIMEOUT (s, default 180).
set -u
ROOT=${VERIFY_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}
cd "$ROOT" || exit 2
APP=${APP_CONTAINER:-whisper-asr-app-1}
die() { echo "redeploy-app: $*" >&2; exit 1; }
# item 6: compose bind-mounts ./run/tls/public (read-only); a missing host directory would be created root-owned
mkdir -p run/tls/public 2>/dev/null || true

# 1. refuse when HEAD's compose files differ from the working tree (the build uses HEAD's, `up` uses the tree's)
cf=$(sed -n 's/^COMPOSE_FILE=//p' .env 2>/dev/null | tail -n 1 | tr -d '"'"'")
cf=${COMPOSE_FILE:-${cf:-docker-compose.yml}}
for f in $(printf '%s' "$cf" | tr ':' ' '); do
  git ls-files --error-unmatch -- "$f" >/dev/null 2>&1 || die "refusing: compose file '$f' is not tracked by git"
  git diff --quiet HEAD -- "$f" || die "refusing: compose file '$f' differs from HEAD (commit or revert it first)"
done
COMMIT=$(git rev-parse --short HEAD) || die "not a git checkout"

# 2. clean worktree of HEAD
WT=$(mktemp -d "${TMPDIR:-/tmp}/whisper-redeploy.XXXXXX") || die "mktemp failed"
REPLACED=0; OK=0; OLD_IMG=""; TAG=""; DONE=0
cleanup() {
  [ "$DONE" -eq 1 ] && return 0; DONE=1
  git worktree remove --force "$WT" >/dev/null 2>&1 || rm -rf "$WT"; git worktree prune
  if [ "$REPLACED" -eq 1 ] && [ "$OK" -ne 1 ]; then
    echo "redeploy-app: THE LIVE APP HAS BEEN REPLACED and the deploy did not complete." >&2
    if [ -n "$OLD_IMG" ]; then
      echo "  rollback: docker tag $OLD_IMG ${TAG:-whisper-asr-app:latest} && docker compose up -d --no-build app" >&2
    else echo "  (no previous image id was recorded, no rollback command available)" >&2; fi
  fi
}
trap 'cleanup; exit 130' INT TERM
trap cleanup EXIT
# an override file is auto-loaded by `up` but is not in the HEAD worktree the image is built from
if [ -f docker-compose.override.yml ] && { ! git ls-files --error-unmatch -- docker-compose.override.yml >/dev/null 2>&1 \
     || ! git diff --quiet HEAD -- docker-compose.override.yml; }; then
  echo "redeploy-app: WARNING docker-compose.override.yml is untracked or modified; it applies to 'up' but not to the HEAD build" >&2
fi
git worktree add --detach "$WT" HEAD >/dev/null 2>&1 || die "git worktree add failed"
[ -f .env ] && { cp .env "$WT/.env"; chmod 600 "$WT/.env"; }   # build args (APP_UID/GID); removed with the worktree

# 3. build from the worktree, with a timeout
TMO=""
for t in timeout gtimeout; do command -v "$t" >/dev/null 2>&1 && { TMO=$t; break; }; done
[ -n "$TMO" ] || echo "redeploy-app: note: no timeout/gtimeout on this host, building without a time limit" >&2
echo "redeploy-app: building $COMMIT from a clean worktree"
(cd "$WT" && ${TMO:+$TMO "${BUILD_TIMEOUT:-1800}"} docker compose build app) || die "build failed or timed out"

OLD_IMG=$(docker inspect -f '{{.Image}}' "$APP" 2>/dev/null)
TAG=$(docker compose config 2>/dev/null | awk '/^  app:/{f=1;next} f&&/^  [^ ]/{f=0} f' | sed -n 's/^    image: *//p' | head -n 1)
# 4. recreate with the project's own compose config (honours .env COMPOSE_FILE)
REPLACED=1
docker compose up -d --no-build app || die "docker compose up failed"

# 5. wait for healthy
n=0; max=${HEALTH_TIMEOUT:-180}
while [ "$n" -lt "$max" ]; do
  [ "$(docker inspect -f '{{.State.Health.Status}}' "$APP" 2>/dev/null)" = healthy ] && break
  sleep 3; n=$((n + 3))
done
[ "$n" -lt "$max" ] || die "$APP not healthy after ${max}s"

# 6. verify, loudly
rc=0
sh "$ROOT/scripts/verify-live.sh" || rc=$?
echo "container: $(docker inspect -f '{{printf "%.12s" .Id}}' "$APP")  created: $(docker inspect -f '{{.Created}}' "$APP")  commit: $COMMIT"
if [ "$rc" -eq 0 ]; then OK=1; docker image prune -f >/dev/null
else echo "redeploy-app: not pruning images, the previous one is the rollback target" >&2; fi
cleanup
if [ "$rc" -ne 0 ]; then
  echo "################################################################" >&2
  echo "# redeploy-app: DEPLOY IS WRONG, verify-live FAILED. Do not report this as deployed. #" >&2
  echo "################################################################" >&2
  exit 1
fi
echo "redeploy-app: OK ($COMMIT live and verified)"
