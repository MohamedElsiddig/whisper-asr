#!/bin/sh
# make verify-live: read-only check that the RUNNING app container matches what the active compose config says.
# Born from the 7-8 Nov incident: a redeploy with `docker compose -f <copy>` bypassed .env's COMPOSE_FILE, the Wyoming
# and LM Studio proxy ports were not published for ~12 h and /api/health stayed green. Prints a PASS/FAIL table and
# exits 1 on any FAIL. Never prints response bodies, tokens or keys.
# Test hooks: VERIFY_ROOT (repo root), APP_CONTAINER, APP_IMAGE_TAG.
set -u
ROOT=${VERIFY_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}
cd "$ROOT" || exit 2
APP=${APP_CONTAINER:-whisper-asr-app-1}

# Like compose: a variable exported in the shell wins over .env.
envfile() { sed -n "s/^$1=//p" .env 2>/dev/null | tail -n 1 | tr -d '"'"'"; }
envval() { eval "_v=\${$1:-}"; [ -n "$_v" ] && { printf '%s' "$_v"; return; }; envfile "$1"; }
http() { # url -> sets HCODE and HBODY (status read separately; the body is never printed)
  _o=$(curl -s --max-time 10 -w '\n%{http_code}' "$1" 2>/dev/null)
  HCODE=$(printf '%s\n' "$_o" | tail -n 1)
  HBODY=$(printf '%s\n' "$_o" | sed '$d')
}
FAILS=0
row() { # status name detail
  printf '%-5s %-26s %s\n' "$1" "$2" "$3"
  [ "$1" = FAIL ] && FAILS=$((FAILS + 1))
  return 0
}
check() { # name, rc, ok-detail, fail-detail
  if [ "$2" -eq 0 ]; then row PASS "$1" "$3"; else row FAIL "$1" "$4"; fi
}

APP_PORT=$(envval APP_HOST_PORT); APP_PORT=${APP_PORT:-9000}
WANT_UID=$(envval APP_UID); WANT_UID=${WANT_UID:-1000}
WANT_GID=$(envval APP_GID); WANT_GID=${WANT_GID:-1000}
BASE=http://127.0.0.1:$APP_PORT

# The active config, exactly as `docker compose up` would see it (honours COMPOSE_FILE from .env or the shell).
CFG=$(docker compose config 2>/dev/null); cfg_rc=$?
if [ "$cfg_rc" -ne 0 ] || [ -z "$CFG" ]; then
  row FAIL "compose config" "docker compose config failed"
  echo "verify-live: FAIL ($FAILS check(s))"; exit 1
fi
# The app service block only.
APPCFG=$(printf '%s\n' "$CFG" | awk '/^  app:/{f=1;next} f&&/^  [^ ]/{f=0} f')

# 1. container healthy + /api/health 200
health=$(docker inspect -f '{{.State.Health.Status}}' "$APP" 2>/dev/null)
[ "$health" = healthy ]; check "container healthy" $? "$APP healthy" "$APP is '${health:-missing}'"
code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$BASE/api/health" 2>/dev/null)
[ "$code" = 200 ]; check "/api/health" $? "200 on :$APP_PORT" "got '${code:-none}' on :$APP_PORT"

# 2. every published port of the active config is published on the container
WANT=$(printf '%s\n' "$APPCFG" | awk '
  /^    ports:/ {p=1; next}
  p && /^    [^ -]/ {p=0}
  p && /^      - / {if (t != "" && s != "") print t ":" s; t=""; s=""}
  p && /target:/ {t=$NF}
  p && /published:/ {s=$NF; gsub(/"/, "", s)}
  END {if (t != "" && s != "") print t ":" s}' | sort -u)
HAVE=$(docker port "$APP" 2>/dev/null | sed -n 's#^\([0-9]*\)/[a-z]* -> .*:\([0-9]*\)$#\1:\2#p' | sort -u)
MISSING=$(printf '%s\n' "$WANT" | while read -r pr; do
  [ -n "$pr" ] && ! printf '%s\n' "$HAVE" | grep -qx "$pr" && printf '%s ' "${pr#*:}"; done)
nwant=$(printf '%s\n' "$WANT" | grep -c .)
if [ "$nwant" -eq 0 ]; then row FAIL "published ports" "config lists no ports"
else [ -z "$MISSING" ]; check "published ports" $? "$nwant of $nwant published" \
  "not published: $(printf '%s' "$MISSING" | cut -c1-120) (drift from COMPOSE_FILE? use make redeploy-app)"; fi

# 3. Wyoming. Never SKIP silently: a missing overlay must not hide the incident.
OVERLAY_ACTIVE=0; printf '%s\n' "$APPCFG" | grep -q 'WYOMING_PUBLISHED' && OVERLAY_ACTIVE=1
EXPECT_OVERLAY=0; envfile COMPOSE_FILE | grep -q wyoming && EXPECT_OVERLAY=1
http "$BASE/api/wyoming"
if [ "$EXPECT_OVERLAY" -eq 1 ] && [ "$OVERLAY_ACTIVE" -eq 0 ]; then
  row FAIL "wyoming published" ".env expects the wyoming overlay but the active COMPOSE_FILE lacks it"
elif [ "$HCODE" != 200 ]; then
  row FAIL "wyoming published" "/api/wyoming answered '${HCODE:-none}', not 200"
else
  LPORTS=$(printf '%s' "$HBODY" | tr ',{}' '\n\n\n' | awk '
    /"enabled": ?true/ {en=1} /"enabled": ?false/ {en=0}
    /"port": ?[0-9]+/ {if (en) {gsub(/[^0-9]/, ""); print}}')
  LMISS=$(for lp in $LPORTS; do printf '%s\n' "$HAVE" | grep -q ":$lp$" || printf '%s ' "$lp"; done)
  if [ -n "$LMISS" ]; then
    row FAIL "wyoming published" "enabled listener port(s) not on the container: $LMISS(overlay missing? use make redeploy-app)"
  elif [ "$OVERLAY_ACTIVE" -eq 1 ]; then
    printf '%s' "$HBODY" | grep -Eq '"published": ?true'
    check "wyoming published" $? "/api/wyoming published: true" "/api/wyoming does not report published: true"
  elif [ -n "$LPORTS" ]; then row FAIL "wyoming published" "listeners enabled but the overlay is not in the active config"
  else row SKIP "wyoming published" "200, no enabled listeners, overlay not in use"; fi
fi

# 4. LM Studio proxy: enabled -> its port must be published; only 200 + enabled:false may SKIP
http "$BASE/api/lm-proxy"
if [ "$HCODE" != 200 ]; then
  row FAIL "lm proxy port" "/api/lm-proxy answered '${HCODE:-none}', not 200"
elif printf '%s' "$HBODY" | grep -Eq '"enabled": ?true'; then
  pport=$(printf '%s' "$HBODY" | sed -n 's/.*"port": *\([0-9][0-9]*\).*/\1/p' | head -n 1)
  printf '%s\n' "$HAVE" | grep -q ":${pport:-x}$"
  check "lm proxy port" $? "enabled, :$pport published" "enabled but port '${pport:-?}' is not published"
elif printf '%s' "$HBODY" | grep -Eq '"enabled": ?false'; then row SKIP "lm proxy port" "200, proxy disabled"
else row FAIL "lm proxy port" "unreadable /api/lm-proxy answer"; fi

# 5. running image == the (freshly built) tag
TAG=${APP_IMAGE_TAG:-$(printf '%s\n' "$APPCFG" | sed -n 's/^    image: *//p' | head -n 1)}
run_img=$(docker inspect -f '{{.Image}}' "$APP" 2>/dev/null)
tag_img=$(docker image inspect -f '{{.Id}}' "$TAG" 2>/dev/null)
[ -n "$run_img" ] && [ "$run_img" = "$tag_img" ]
check "image is current" $? "$(printf '%s' "$run_img" | cut -c1-19)" "container ${run_img:-none} != $TAG ${tag_img:-none}"

# 6. runs as APP_UID:APP_GID
user=$(docker inspect -f '{{.Config.User}}' "$APP" 2>/dev/null)
[ "$user" = "$WANT_UID:$WANT_GID" ]; check "runs as APP_UID:APP_GID" $? "$user" "runs as '${user:-?}', want $WANT_UID:$WANT_GID"

# 7. volume-init exited 0
vid=$(docker compose ps -a -q volume-init 2>/dev/null | head -n 1)
vst=$([ -n "$vid" ] && docker inspect -f '{{.State.Status}} {{.State.ExitCode}}' "$vid" 2>/dev/null)
[ "$vst" = "exited 0" ]; check "volume-init exited 0" $? "exited 0" "state '${vst:-not found}'"

if [ "$FAILS" -eq 0 ]; then echo "verify-live: PASS"; exit 0; fi
echo "verify-live: FAIL ($FAILS check(s))"; exit 1
