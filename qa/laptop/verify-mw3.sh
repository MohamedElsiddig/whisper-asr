#!/usr/bin/env bash
# L5 — verify MW3 (the Wyoming network switch) on the live laptop app. Prints PASS/FAIL/INFO lines and numbers only:
# never addresses, interface names, job ids or keys (the chosen address is shown as "the recommended address").
#
#   Needs bash 4.4+, curl and the live app + host helper (make up). Run from the repo root in the deploy window:
#     bash qa/laptop/verify-mw3.sh [long-recording]
#   QA_PASSWORD=<access password> if the app has one. LAN_BIND=<address> picks another address than the
#   recommended one. With a recording (ideally > 60 s, any format ffmpeg reads) the "refused while a job runs" and
#   "wait and apply" checks run too; without one they are SKIPPED.
#
# What it does: reads the current network state; checks the address list (Docker/VPN greyed, one recommended); a
# dry run; four refusals that must not touch anything; an apply on the LAN address (the app is recreated, the
# range is bound on that address only, :APP_HOST_PORT unchanged, the other .env lines byte-identical); the same
# apply again (200, no restart); Turn off (127.0.0.1); then puts the ORIGINAL state back — through the API when it
# was local/lan, else by restoring the .env copy taken at the start (+ `up -d --no-deps --no-build app`). The restore
# is in the EXIT trap, so an early failure restores too. Every FAIL line is counted; RESULT PASS only when none.
set -u
cd "$(dirname "$0")/../.." || exit 2
APP=whisper-asr-app-1
PORT=$(sed -n 's/^APP_HOST_PORT=//p' .env 2>/dev/null | tail -n 1)
PORT=${PORT:-9000}
URL="http://127.0.0.1:$PORT"
AUTH=()
[ -n "${QA_PASSWORD:-}" ] && AUTH=(-u "qa:$QA_PASSWORD")
FAILS=0
CLIP=${1:-}
ENV_COPY=""
ORIG_MODE=""; ORIG_BIND=""; ORIG_FROM=""; ORIG_TO=""; ORIG_STATE=""
JOB_ID=""
CHANGED=0

pass() { echo "PASS $*"; }
fail() { echo "FAIL $*"; FAILS=$((FAILS + 1)); }
info() { echo "INFO $*"; }
api() { curl -s -m 15 "${AUTH[@]}" -H 'content-type: application/json' "$@"; }
code_of() { curl -s -m 15 -o /dev/null -w '%{http_code}' "${AUTH[@]}" -H 'content-type: application/json' "$@"; }
# JSON is read inside the app container (nothing installed on the host)
py() { local code=$1; shift; docker exec -i "$APP" python -c "$code" "$@"; }
field() {  # json-on-stdin key.path -> value ("" when absent)
  py 'import json,sys
v=json.load(sys.stdin)
for k in sys.argv[1].split("."):
    v = v.get(k) if isinstance(v, dict) else None
print("" if v is None else (json.dumps(v) if isinstance(v, (dict, list)) else v))' "$1"
}
others_sum() {  # .env without the network block: must never change
  grep -v -x -F '# Network access (set from the console)' .env | grep -v -E '^(COMPOSE_FILE|WYOMING_BIND|WYOMING_PORTS)=' |
    cksum | cut -d' ' -f1
}
app_id() { docker inspect -f '{{.Id}}' "$APP" 2>/dev/null | cut -c1-12; }
healthy() {  # seconds: wait for /v1/models 200/401
  local end=$(( $(date +%s) + $1 )) c
  while [ "$(date +%s)" -lt "$end" ]; do
    c=$(curl -s -m 3 -o /dev/null -w '%{http_code}' "$URL/v1/models" 2>/dev/null)
    case "$c" in 200|401) return 0 ;; esac
    sleep 1
  done
  return 1
}
wait_action() {  # id seconds -> prints the final status; tolerates the app being away while it is recreated
  local end=$(( $(date +%s) + $2 )) out st=""
  while [ "$(date +%s)" -lt "$end" ]; do
    out=$(api "$URL/api/host/actions/$1" 2>/dev/null)
    if [ -n "$out" ] && healthy 1; then
      st=$(echo "$out" | field status 2>/dev/null)
      case "$st" in done|failed|cancelled) echo "$st"; return 0 ;; esac
    fi
    sleep 1
  done
  echo "${st:-timeout}"
}
range_on() {  # address -> how many ports of the running range docker publishes on it
  local from to
  from=$(api "$URL/api/wyoming/network" | field ports.from); to=$(api "$URL/api/wyoming/network" | field ports.to)
  docker port "$APP" 2>/dev/null | awk -v a="$1" -v lo="$from" -v hi="$to" \
    '{ split($1, p, "/"); if (p[1] + 0 >= lo && p[1] + 0 <= hi && $3 == a ":" p[1]) n++ } END { print n + 0 }'
}
apply() {  # json -> sets LAST_CODE LAST_ID
  local out
  out=$(api -X POST "$URL/api/wyoming/network" -d "$1" -w '\n%{http_code}')
  LAST_CODE=$(echo "$out" | tail -n 1)
  LAST_ID=$(echo "$out" | sed '$d' | field id 2>/dev/null)
  LAST_ERR=$(echo "$out" | sed '$d' | field code 2>/dev/null)
}

restore() {
  [ -n "$JOB_ID" ] && api -X DELETE -o /dev/null "$URL/api/jobs/$JOB_ID"
  api -X DELETE -o /dev/null "$URL/api/wyoming/network/pending"
  if [ "$CHANGED" = 1 ]; then
    local now_bind now_pub
    healthy 120
    now_bind=$(api "$URL/api/wyoming/network" | field bind); now_pub=$(api "$URL/api/wyoming/network" | field published)
    if [ "$ORIG_STATE" = unpublished ]; then
      echo "INFO restoring the original .env (the range was not published) and recreating the app"
      cat "$ENV_COPY" > .env
      env -u COMPOSE_FILE -u WYOMING_BIND -u WYOMING_PORTS -u WYOMING_PUBLISHED \
        docker compose up -d --no-deps --no-build --pull never app >/dev/null 2>&1
    elif [ "$now_bind" != "$ORIG_BIND" ] || [ "$now_pub" != True ]; then
      apply "{\"mode\":\"$ORIG_MODE\"$( [ "$ORIG_MODE" = lan ] && echo ",\"bind\":\"$ORIG_BIND\"" ),\"ports\":{\"from\":$ORIG_FROM,\"to\":$ORIG_TO}}"
      [ "$LAST_CODE" = 202 ] && wait_action "$LAST_ID" 180 >/dev/null
    fi
    healthy 120 || echo "FAIL the app did not come back after the restore — run make up"
  fi
  if [ -n "$ENV_COPY" ]; then
    if [ "$(grep -v -x -F '# Network access (set from the console)' "$ENV_COPY" | grep -v -E '^(COMPOSE_FILE|WYOMING_BIND|WYOMING_PORTS)=' | cksum | cut -d' ' -f1)" = "$(others_sum)" ]; then
      echo "PASS restore: the other .env lines are byte-identical to the start"
    else
      echo "FAIL restore: the other .env lines changed"
    fi
    rm -f "$ENV_COPY"
  fi
}

main() {
trap restore EXIT
ENV_COPY=$(mktemp "${TMPDIR:-/tmp}/verify-mw3.XXXXXX") && chmod 600 "$ENV_COPY" && cat .env > "$ENV_COPY" ||
  { fail "could not copy .env"; return; }
healthy 30 || { fail "the app does not answer on $URL"; return; }

# ---- 1. where we start
net=$(api "$URL/api/wyoming/network")
ORIG_STATE=$(echo "$net" | field state); ORIG_BIND=$(echo "$net" | field bind)
ORIG_FROM=$(echo "$net" | field ports.from); ORIG_TO=$(echo "$net" | field ports.to)
case "$ORIG_STATE" in
  local|unpublished) ORIG_MODE=local ;;
  lan) ORIG_MODE=lan ;;
  *) fail "start state is '$ORIG_STATE' (expected local, lan or unpublished): resolve it first"; return ;;
esac
info "start: state=$ORIG_STATE ports=$ORIG_FROM-$ORIG_TO helper_online=$(echo "$net" | field helper.online) platform=$(echo "$net" | field platform)"
[ "$(echo "$net" | field helper.online)" = True ] && pass "host helper online" || { fail "host helper offline (make up)"; return; }
[ "$(echo "$net" | field platform)" = linux ] && pass "platform linux (peer visible)" || fail "platform is not linux"
APP_BEFORE=$(app_id); PORT9000=$(docker port "$APP" 9000/tcp 2>/dev/null | head -n 1); SUM0=$(others_sum)

# ---- 2. the address list from the helper (real interfaces)
read -r n_all n_usable n_docker n_vpn n_greyed n_rec target <<<"$(echo "$net" | py 'import json,sys
a=json.load(sys.stdin)["addresses"]
rec=[x["address"] for x in a if x["recommended"]]
want=sys.argv[1] or (rec[0] if rec else "-")
print(len(a), sum(x["usable"] for x in a), sum(x["kind"]=="docker" for x in a), sum(x["kind"]=="vpn" for x in a),
      sum(not x["usable"] for x in a), len(rec), want)' "${LAN_BIND:-}")"
info "addresses: $n_all total, $n_usable usable, $n_docker docker, $n_vpn vpn, $n_greyed greyed, $n_rec recommended"
[ "$n_rec" = 1 ] && pass "exactly one recommended address" || fail "recommended addresses: $n_rec"
[ "$n_docker" -ge 1 ] && pass "the Docker bridge(s) are listed: $n_docker" || fail "no docker address listed (docker0 expected)"
[ "$(echo "$net" | py 'import json,sys
a=json.load(sys.stdin)["addresses"]; print(all(not x["usable"] for x in a if x["kind"] in ("docker","vpn","link_local")))')" = True ] &&
  pass "Docker/VPN/link-local are greyed" || fail "a Docker/VPN/link-local address is usable"
[ "$target" != - ] || { fail "no LAN address to apply"; return; }
docker_addr=$(echo "$net" | py 'import json,sys
a=[x["address"] for x in json.load(sys.stdin)["addresses"] if x["kind"]=="docker"]; print(a[0] if a else "")')

# ---- 3. refusals: nothing may change
for spec in "203.0.113.7|bind_not_detected" "0.0.0.0|invalid_bind" "${docker_addr:-172.17.0.1}|bind_not_usable"; do
  IFS='|' read -r b want <<<"$spec"
  apply "{\"mode\":\"lan\",\"bind\":\"$b\"}"
  [ "$LAST_CODE" = 422 ] && [ "$LAST_ERR" = "$want" ] && pass "refused: $want" || fail "expected 422 $want, got $LAST_CODE $LAST_ERR"
done
apply "{\"mode\":\"lan\",\"bind\":\"$target\",\"ports\":{\"from\":10315,\"to\":10324}}"
[ "$LAST_CODE" = 422 ] && [ "$LAST_ERR" = ports_reserved ] && pass "refused: ports_reserved (10320)" || fail "expected 422 ports_reserved, got $LAST_CODE $LAST_ERR"
[ "$(app_id)" = "$APP_BEFORE" ] && [ "$(others_sum)" = "$SUM0" ] && pass "refusals: app and .env untouched" || fail "a refusal changed the app or .env"

# ---- 4. dry run on the real interfaces
apply "{\"mode\":\"lan\",\"bind\":\"$target\",\"check_only\":true}"
if [ "$LAST_CODE" = 202 ]; then
  st=$(wait_action "$LAST_ID" 60)
  [ "$st" = done ] && pass "dry run done" || fail "dry run: $st ($(api "$URL/api/host/actions/$LAST_ID" | field code))"
else fail "dry run: HTTP $LAST_CODE $LAST_ERR"; fi
[ "$(app_id)" = "$APP_BEFORE" ] && cmp -s .env "$ENV_COPY" && pass "dry run: nothing written, no restart" || fail "dry run changed something"

# ---- 5. refused while a job runs; wait and apply (optional)
if [ -n "$CLIP" ] && [ -f "$CLIP" ]; then
  JOB_ID=$(curl -s -m 60 "${AUTH[@]}" -F "file=@$CLIP" "$URL/api/jobs" | field id)
  for _ in $(seq 1 60); do [ "$(api "$URL/api/wyoming/network" | field jobs_running)" -ge 1 ] 2>/dev/null && break; sleep 1; done
  apply "{\"mode\":\"lan\",\"bind\":\"$target\"}"
  [ "$LAST_CODE" = 409 ] && [ "$LAST_ERR" = jobs_running ] && pass "refused while a job runs" || fail "expected 409 jobs_running, got $LAST_CODE $LAST_ERR"
  apply "{\"mode\":\"lan\",\"bind\":\"$target\",\"wait\":true}"
  [ "$LAST_CODE" = 202 ] && [ "$(api "$URL/api/wyoming/network" | field state)" = pending ] && pass "wait and apply: pending" || fail "wait: HTTP $LAST_CODE"
  [ "$(code_of -X DELETE "$URL/api/wyoming/network/pending")" = 204 ] && pass "pending dropped (DELETE 204)" || fail "DELETE pending"
  api -X POST -o /dev/null "$URL/api/jobs/$JOB_ID/cancel"; api -X DELETE -o /dev/null "$URL/api/jobs/$JOB_ID"; JOB_ID=""
  for _ in $(seq 1 30); do [ "$(api "$URL/api/wyoming/network" | field jobs_running)" = 0 ] && break; sleep 1; done
else
  info "SKIPPED job-running checks (no recording given)"
fi

# ---- 6. the LAN apply
t0=$(date +%s); CHANGED=1
apply "{\"mode\":\"lan\",\"bind\":\"$target\",\"ports\":{\"from\":$ORIG_FROM,\"to\":$ORIG_TO}}"
if [ "$LAST_CODE" = 202 ]; then
  st=$(wait_action "$LAST_ID" 180); secs=$(( $(date +%s) - t0 ))
  [ "$st" = done ] && pass "LAN apply done in ${secs} s" || fail "LAN apply: $st code=$(api "$URL/api/host/actions/$LAST_ID" | field code) (${secs} s)"
elif [ "$LAST_CODE" = 200 ]; then
  info "already on the recommended address (200 changed:false); the apply step was a no-op"
else fail "LAN apply: HTTP $LAST_CODE $LAST_ERR"; fi
healthy 60 || fail "the app is not healthy after the LAN apply"
v=$(api "$URL/api/wyoming/network")
[ "$(echo "$v" | field state)" = lan ] && [ "$(echo "$v" | field bind)" = "$target" ] && pass "state lan on the chosen address" || fail "state after apply: $(echo "$v" | field state)"
span=$(( ORIG_TO - ORIG_FROM + 1 ))
on_target=$(range_on "$target"); on_lo=$(range_on 127.0.0.1); on_any=$(range_on 0.0.0.0)
[ "$on_target" = "$span" ] && [ "$on_lo" = 0 ] && [ "$on_any" = 0 ] && pass "range bound on the LAN address only: $on_target/$span" ||
  fail "range bindings: lan=$on_target loopback=$on_lo any=$on_any of $span"
[ "$(docker port "$APP" 9000/tcp 2>/dev/null | head -n 1)" = "$PORT9000" ] && pass ":9000 publish unchanged" || fail ":9000 publish changed"
[ "$(app_id)" != "$APP_BEFORE" ] && pass "the app container was recreated" || info "the app container id is unchanged (no-op apply)"
[ "$(others_sum)" = "$SUM0" ] && pass "the other .env lines are byte-identical" || fail "other .env lines changed"
if [ "$(grep -c '^APP_BIND=' .env)" = "$(grep -c '^APP_BIND=' "$ENV_COPY")" ]; then pass "APP_BIND not written"; else fail "APP_BIND lines changed in .env"; fi
[ "$(stat -c %a .env 2>/dev/null || stat -f %Lp .env)" = 600 ] && pass ".env is 600" || fail ".env mode is not 600"
v=$(api "$URL/api/wyoming/network")
[ -n "$(echo "$v" | field last_applied.at)" ] && pass "last_applied is shown after the app's own restart" || fail "last_applied missing"
info "LAN client check (owner): from the Pi run   nc -vz <this laptop's address> $ORIG_FROM   then a listener's Last requests shows the Pi's real address"

# ---- 7. the same again: nothing to do
apply "{\"mode\":\"lan\",\"bind\":\"$target\",\"ports\":{\"from\":$ORIG_FROM,\"to\":$ORIG_TO}}"
[ "$LAST_CODE" = 200 ] && pass "the same settings again: 200 changed:false" || fail "same settings again: HTTP $LAST_CODE"

# ---- 8. Turn off
t0=$(date +%s)
apply '{"mode":"local"}'
if [ "$LAST_CODE" = 202 ]; then
  st=$(wait_action "$LAST_ID" 180); secs=$(( $(date +%s) - t0 ))
  [ "$st" = done ] && pass "Turn off done in ${secs} s" || fail "Turn off: $st"
else fail "Turn off: HTTP $LAST_CODE $LAST_ERR"; fi
healthy 60 || fail "the app is not healthy after Turn off"
on_lo=$(range_on 127.0.0.1); on_target=$(range_on "$target")
[ "$on_lo" = "$span" ] && [ "$on_target" = 0 ] && pass "Turn off: range on 127.0.0.1 only ($on_lo/$span)" || fail "Turn off bindings: loopback=$on_lo lan=$on_target"
[ "$(api "$URL/api/wyoming/network" | field state)" = local ] && pass "state local" || fail "state after Turn off"
# ---- 9. the original state is put back by the EXIT trap (also after an early failure)
[ "$FAILS" -eq 0 ]
}

# Final guard: RESULT PASS only if main exited 0 AND no output line starts with FAIL (the restore in the EXIT trap
# prints into the same pipe, so its FAIL lines count too). main runs in the pipeline's subshell with its own trap.
OUT=$(mktemp) || exit 2
main "$@" 2>&1 | tee "$OUT"
rc=${PIPESTATUS[0]}
nfail=$(grep -c '^FAIL' "$OUT")
rm -f "$OUT"
if [ "$rc" -eq 0 ] && [ "$nfail" -eq 0 ]; then echo "RESULT PASS"; exit 0; fi
echo "RESULT FAIL ($nfail FAIL lines, exit $rc)"
exit 1
