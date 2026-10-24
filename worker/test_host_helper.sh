#!/bin/sh
# Tests for worker/host-helper.sh (decision 29). POSIX sh only; everything runs in a scratch dir with a copy of the
# helper and a stub setup.sh, so nothing is installed and no real worker, env or .env is touched.
#   sh worker/test_host_helper.sh
set -u
SRC=$(cd "$(dirname "$0")" && pwd)/host-helper.sh
SETUP_SRC=$(cd "$(dirname "$SRC")" && pwd)/setup.sh
T=$(mktemp -d "${TMPDIR:-/tmp}/helper-test.XXXXXX")
PASS=0; FAIL=0
cleanup_all() {
  [ -f "$T/repo/run/helper.pid" ] && kill "$(cat "$T/repo/run/helper.pid")" 2>/dev/null
  sleep 0.3; rm -rf "$T"
}
trap cleanup_all EXIT

ok() { PASS=$((PASS + 1)); echo "ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL $1"; [ -n "${2:-}" ] && echo "     $2"; }
check() { if eval "$2"; then ok "$1"; else bad "$1" "${3:-}"; fi; }   # test code only: fixed expressions
wait_for() {  # seconds command...
  n=$(( $1 * 10 )); shift
  while [ "$n" -gt 0 ]; do "$@" && return 0; sleep 0.1; n=$((n - 1)); done; return 1
}
has() { grep -q -- "$2" "$1" 2>/dev/null; }

setup_repo() {
  rm -rf "$T/repo" "$T/home" "$T/calls"; mkdir -p "$T/repo/worker" "$T/home" "$T/bin"
  cp "$SRC" "$T/repo/worker/host-helper.sh"
  cat > "$T/repo/worker/stub-setup.sh" <<'EOF'
#!/bin/sh
# stub of worker/setup.sh: records calls; control files (the helper is already running): fail / slow = a command
# name to fail or to make sleep, existing = ~/whisper-env works
STUB_FAIL=$(cat "$STUB_ROOT/stub.fail" 2>/dev/null); STUB_SLOW=$(cat "$STUB_ROOT/stub.slow" 2>/dev/null)
[ -f "$STUB_ROOT/stub.existing" ] && STUB_EXISTING=1
echo "$*${REUSE_ENV:+ REUSE_ENV=$REUSE_ENV}" >> "$STUB_CALLS"
APP_ENV="$STUB_ROOT/.worker-env"
if [ "${STUB_SLOW:-}" = "$1" ]; then echo $$ > "$STUB_ROOT/slow.pid"; sleep 30; fi
if [ "${STUB_FAIL:-}" = "$1" ]; then echo "ERROR stub $1 broke"; exit 1; fi
case "$1" in
  info) echo "env=$APP_ENV"; echo "app_env=$APP_ENV"
        if [ -d "$APP_ENV" ]; then echo app_env_exists=1; else echo app_env_exists=0; fi
        echo "app_env_ok=0"; echo "existing_env=$HOME/whisper-env"
        echo "existing_found=${STUB_EXISTING:-0}"; echo "existing_ok=${STUB_EXISTING:-0}"
        echo "mode=full"; echo "worker_running=0"; echo "apple_silicon=1" ;;
  create-env) mkdir -p "$APP_ENV/bin" ;;
  uninstall) rm -rf "$APP_ENV"; echo "removed $APP_ENV" ;;
  gpu-start) exec sh "$REAL_SETUP" gpu-start ;;
esac
exit 0
EOF
  export STUB_CALLS="$T/calls" STUB_ROOT="$T/repo" REAL_SETUP="$SETUP_SRC" HOME="$T/home" HELPER_SETUP_SH="$T/repo/worker/stub-setup.sh"
  export HELPER_POLL_SEC=0.2
  unset RUN_DIR
  H="$T/repo/run/helper"
}

helper() { sh "$T/repo/worker/host-helper.sh" "$@"; }
request() {  # id json
  mkdir -p "$H/requests"; printf '%s' "$2" > "$H/requests/.$1.tmp"; mv "$H/requests/.$1.tmp" "$H/requests/$1.json"
}
status_is() { has "$H/status/$1.json" "\"status\": \"$2\", \"steps\""; }
done_any() { status_is "$1" done || status_is "$1" failed || status_is "$1" cancelled; }

# --- lifecycle ---
setup_repo
out=$(helper start)
check "start prints the pid" 'echo "$out" | grep -q "host helper started"'
check "pidfile in run/" '[ -s "$T/repo/run/helper.pid" ]'
out=$(helper start)
check "start is idempotent" 'echo "$out" | grep -q "already running"'
check "status says running" 'helper status | grep -q "helper: running"'
wait_for 5 test -s "$H/host.json"
check "host.json written at start" 'has "$H/host.json" "\"platform\""'
check "host.json is one JSON object" 'head -c 1 "$H/host.json" | grep -q "{" && tail -c 2 "$H/host.json" | grep -q "}"'
a1=$(cat "$H/alive"); sleep 1.3; a2=$(cat "$H/alive")
check "heartbeat is epoch seconds and advances" '[ "$a2" -gt 1700000000 ] && [ "$a2" -ge "$a1" ]'

# --- setup (new env) ---
request setup-0001 '{"id":"setup-0001","action":"setup","reuse_env":false}'
wait_for 10 done_any setup-0001
check "setup done" 'status_is setup-0001 done' "$(cat "$H/status/setup-0001.json" 2>/dev/null)"
check "setup steps in order" '[ "$(grep -v info "$T/calls" | tr "\n" "|")" = "check-python REUSE_ENV=0|create-env REUSE_ENV=0|install REUSE_ENV=0|worker-start|" ]' "$(cat "$T/calls")"
check "all 4 steps done" '[ "$(grep -o "\"status\": \"done\"}" "$H/status/setup-0001.json" | wc -l | tr -d " ")" = 4 ]'
check "step labels" 'has "$H/status/setup-0001.json" "\"key\": \"install\", \"label\": \"Installing mlx-whisper\""'
check "request file consumed" '[ ! -e "$H/requests/setup-0001.json" ]'
check "action log written" 'has "$H/logs/setup-0001.log" "Creating environment"'
check "host.json refreshed after the action" 'has "$H/host.json" "\"exists\": true"'

# --- setup reusing ~/whisper-env ---
: > "$T/calls"; touch "$T/repo/stub.existing"
request setup-0002 '{"id":"setup-0002","action":"setup","reuse_env":true}'
wait_for 10 done_any setup-0002
check "reuse: done" 'status_is setup-0002 done'
check "reuse: uses the existing env, creates nothing" '[ "$(grep -v info "$T/calls" | tr "\n" "|")" = "check-python REUSE_ENV=1|use-existing|worker-start|" ]' "$(cat "$T/calls")"
check "detect reports existing_env" 'has "$H/host.json" "\"existing_env\": {\"path\": \"$T/home/whisper-env\", \"ok\": true}"'
rm -f "$T/repo/stub.existing"

# --- validation and the allowlist ---
: > "$T/calls"
request bad-act-01 '{"id":"bad-act-01","action":"rm -rf /"}'
request inject-001 '{"id":"inject-001","action":"setup;touch '"$T"'/pwned"}'
request mismatch01 '{"id":"other-id-1","action":"detect"}'
request UPPER-CASE '{"id":"UPPER-CASE","action":"detect"}'
request short '{"id":"short","action":"detect"}'
ln -s /etc/hosts "$H/requests/link-00001.json"
big=$(awk 'BEGIN { for (i = 0; i < 5000; i++) printf "x" }')
request big-00001 "{\"id\":\"big-00001\",\"action\":\"detect\",\"pad\":\"$big\"}"
wait_for 5 test -f "$H/status/big-00001.json"
sleep 0.5
check "unknown action rejected" 'status_is bad-act-01 failed && has "$H/status/bad-act-01.json" "rejected: unknown action"'
check "injected action rejected, nothing ran" 'status_is inject-001 failed && [ ! -e "$T/pwned" ]'
check "id must match the file name" 'has "$H/status/mismatch01.json" "id does not match"'
check "bad ids are dropped without a status" '[ ! -e "$H/requests/UPPER-CASE.json" ] && [ ! -e "$H/status/UPPER-CASE.json" ] && [ ! -e "$H/requests/short.json" ]'
check "symlinked requests are ignored" '[ ! -e "$H/requests/link-00001.json" ] && [ ! -e "$H/status/link-00001.json" ]'
check "oversized requests are rejected" 'has "$H/status/big-00001.json" "too large"'
check "no setup step ran for rejected requests" '! grep -qv info "$T/calls"'

# --- start_gpu (P7): setup.sh gpu-start runs the vendored CUDA compose file ---
cat > "$T/bin/docker" <<'EOF'
#!/bin/sh
echo "$*" >> "$FAKE_DOCKER_CALLS"
case "$*" in
  "compose version") echo "Docker Compose version v2.29.0" ;;
  "compose -f "*" up -d") echo " Container whisper-asr-api  Started" ;;
  "compose -f "*" ps") echo "whisper-asr-api  whisper-asr-api:local  Up 2 seconds  0.0.0.0:9000->9000/tcp" ;;
esac
exit 0
EOF
chmod +x "$T/bin/docker"
: > "$T/docker.calls"
export FAKE_DOCKER_CALLS="$T/docker.calls"
helper stop >/dev/null
PATH="$T/bin:$PATH" helper start >/dev/null
request gpu-00001 '{"id":"gpu-00001","action":"start_gpu"}'
wait_for 10 done_any gpu-00001
check "start_gpu succeeds" 'status_is gpu-00001 done' "$(cat "$H/status/gpu-00001.json" 2>/dev/null)"
check "start_gpu calls setup.sh gpu-start" 'grep -q "^gpu-start$" "$T/calls"' "$(cat "$T/calls")"
check "start_gpu runs docker compose up -d" 'grep -q "compose -f .*worker/cuda/docker-compose.yaml up -d" "$T/docker.calls"' "$(cat "$T/docker.calls")"
check "start_gpu prints docker compose ps" 'grep -q "compose -f .*worker/cuda/docker-compose.yaml ps" "$T/docker.calls"' "$(cat "$T/docker.calls")"
check "start_gpu logs where the cache is expected" 'has "$H/logs/gpu-00001.log" "MODELS_DIR=./models DATA_DIR=./data"'
echo gpu-start > "$T/repo/stub.fail"
request gpu-00002 '{"id":"gpu-00002","action":"start_gpu"}'
wait_for 10 done_any gpu-00002
check "start_gpu failure uses the generic error path" 'status_is gpu-00002 failed && has "$H/status/gpu-00002.json" "Starting GPU worker failed: stub gpu-start broke"' "$(cat "$H/status/gpu-00002.json" 2>/dev/null)"
rm -f "$T/repo/stub.fail"

# --- a failing step ---
echo install > "$T/repo/stub.fail"
rm -rf "$T/repo/.worker-env"
request fail-0001 '{"id":"fail-0001","action":"setup"}'
wait_for 10 done_any fail-0001
check "failed setup" 'status_is fail-0001 failed'
check "error names the step and the reason" 'has "$H/status/fail-0001.json" "\"error\": \"Installing mlx-whisper failed: stub install broke\""'
check "failed step marked, later steps pending" 'has "$H/status/fail-0001.json" "\"key\": \"install\", \"label\": \"Installing mlx-whisper\", \"status\": \"failed\"" && has "$H/status/fail-0001.json" "\"key\": \"start_worker\", \"label\": \"Starting worker\", \"status\": \"pending\""'
check "an env this setup created is removed on failure" '[ ! -d "$T/repo/.worker-env" ]'
rm -f "$T/repo/stub.fail"

# --- cancel a running setup; one action at a time ---
echo create-env > "$T/repo/stub.slow"
: > "$T/calls"
request slow-0001 '{"id":"slow-0001","action":"setup"}'
wait_for 5 has "$H/status/slow-0001.json" '"key": "create_env", "label": "Creating environment", "status": "running"'
check "setup runs create_env" 'has "$H/status/slow-0001.json" "\"status\": \"running\""'
request busy-0001 '{"id":"busy-0001","action":"start"}'
wait_for 5 test -f "$H/status/busy-0001.json"
check "a second action is rejected while one runs" 'has "$H/status/busy-0001.json" "another action is running"'
request cancel-001 '{"id":"cancel-001","action":"cancel","target":"slow-0001"}'
wait_for 10 status_is slow-0001 cancelled
check "cancel stops the running setup" 'status_is slow-0001 cancelled' "$(cat "$H/status/slow-0001.json")"
sleep 0.3
check "the slow step's process was killed" '[ -s "$T/repo/slow.pid" ] && ! kill -0 "$(cat "$T/repo/slow.pid")" 2>/dev/null'
check "cancel removes the env this setup created" 'grep -q "^uninstall" "$T/calls" && [ ! -d "$T/repo/.worker-env" ]'
check "no worker started after cancel" '! grep -q worker-start "$T/calls"'
rm -f "$T/repo/stub.slow"

# --- cancel a queued request (helper stopped, so nothing picks it up) ---
helper stop >/dev/null
request queued-01 '{"id":"queued-01","action":"setup"}'
request cancel-002 '{"id":"cancel-002","action":"cancel","target":"queued-01"}'
helper start >/dev/null
wait_for 5 status_is queued-01 cancelled
check "a queued request can be cancelled" 'status_is queued-01 cancelled && [ ! -e "$H/requests/queued-01.json" ]'

# --- worker.state, and actions left running by a previous helper ---
mkdir -p "$T/repo/run"; sleep 60 & wp=$!; echo $wp > "$T/repo/run/worker.pid"
wait_for 3 has "$H/worker.state" running
check "worker.state follows run/worker.pid" 'has "$H/worker.state" running'
kill $wp; wait $wp 2>/dev/null; rm -f "$T/repo/run/worker.pid"
wait_for 3 has "$H/worker.state" stopped
check "worker.state stopped" 'has "$H/worker.state" stopped'
helper stop >/dev/null
printf '%s\n' '{"id": "stale-0001", "action": "setup", "status": "running", "steps": [], "error": null, "started_at": null, "finished_at": null}' > "$H/status/stale-0001.json"
helper start >/dev/null
wait_for 5 status_is stale-0001 failed
check "a running action from a previous helper is marked failed" 'status_is stale-0001 failed && has "$H/status/stale-0001.json" "interrupted"'

# --- uninstall ---
: > "$T/calls"
request uninst-01 '{"id":"uninst-01","action":"uninstall"}'
wait_for 10 done_any uninst-01
check "uninstall: stop, remove env, app-only mode" '[ "$(grep -v info "$T/calls" | tr "\n" "|")" = "worker-stop|uninstall|mode-set app-only|" ]' "$(cat "$T/calls")"

# --- Linux + NVIDIA detect ---
helper stop >/dev/null
cat > "$T/bin/nvidia-smi" <<'EOF'
#!/bin/sh
echo "NVIDIA GeForce RTX 4070 Laptop GPU"
EOF
cat > "$T/bin/docker" <<'EOF'
#!/bin/sh
echo '{"io.containerd.runc.v2":{"path":"runc"},"nvidia":{"path":"nvidia-container-runtime"}}'
EOF
chmod +x "$T/bin/nvidia-smi" "$T/bin/docker"
rm -f "$H/host.json"
PATH="$T/bin:$PATH" SETUP_UNAME_S=Linux helper start >/dev/null
wait_for 5 test -s "$H/host.json"
check "linux platform" 'has "$H/host.json" "\"platform\": \"linux\""'
check "nvidia gpu + docker runtime" 'has "$H/host.json" "\"gpu\": {\"vendor\": \"nvidia\", \"name\": \"NVIDIA GeForce RTX 4070 Laptop GPU\", \"docker_gpu\": true}"' "$(cat "$H/host.json")"

# --- stop ---
out=$(helper stop)
check "stop" 'echo "$out" | grep -q "host helper stopped" && [ ! -e "$T/repo/run/helper.pid" ] && [ ! -e "$H/alive" ]'
check "stop when stopped" 'helper stop | grep -q "not running"'

# --- change 42i (dictation setup card): worker/dictate-install.sh, driven by this helper in its own temp HOME ---
# Its own script so the installer cases stay readable; it exits non-zero when anything fails.
if ! sh "$(dirname "$SRC")/test_dictate_install.sh"; then
  echo "dictate-install: FAILED (see above)"
  exit 1
fi

echo "host-helper: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
