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
  gpu-start|gpu-stop|gpu-restart) exec sh "$REAL_SETUP" "$1" ;;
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
# BUG-2 (GPU sharing): this host's name and IPv4 addresses (never loopback), as JSON the app can read
check "host.json names this host" 'has "$H/host.json" "\"hostname\": " && has "$H/host.json" "\"addresses\": \\["'
check "host.json addresses are dotted quads, no loopback" '! grep -q "\"addresses\": \[[^]]*127\." "$H/host.json" && sed -n "s/.*\"addresses\": \[\([^]]*\)\].*/\1/p" "$H/host.json" | grep -Eq "^(\"[0-9]+(\.[0-9]+){3}\"(,\"[0-9]+(\.[0-9]+){3}\")*)?$"'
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
  "inspect -f "*) cat "$FAKE_DOCKER_INSPECT" 2>/dev/null || exit 1 ;;
  "ps -q "*) cat "$FAKE_DOCKER_PS" 2>/dev/null ;;
esac
exit 0
EOF
chmod +x "$T/bin/docker"
: > "$T/docker.calls"
export FAKE_DOCKER_CALLS="$T/docker.calls" FAKE_DOCKER_INSPECT="$T/docker.inspect" FAKE_DOCKER_PS="$T/docker.ps"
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

# --- A76: stop_gpu / restart_gpu (compose stop, never down; restart = stop + up -d --force-recreate) ---
: > "$T/docker.calls"
request gpu-00003 '{"id":"gpu-00003","action":"stop_gpu"}'
wait_for 10 done_any gpu-00003
check "stop_gpu succeeds" 'status_is gpu-00003 done' "$(cat "$H/status/gpu-00003.json" 2>/dev/null)"
check "stop_gpu has the one step and its label" 'has "$H/status/gpu-00003.json" "\"key\": \"stop_gpu\", \"label\": \"Stopping GPU worker\", \"status\": \"done\""'
check "stop_gpu runs docker compose stop of worker/cuda only" 'grep -q "^compose -f .*worker/cuda/docker-compose.yaml stop$" "$T/docker.calls"' "$(cat "$T/docker.calls")"
check "stop_gpu never runs down, rm or -v" '! grep -Eq " down| rm |-v|--volumes" "$T/docker.calls"' "$(cat "$T/docker.calls")"
: > "$T/docker.calls"
request gpu-00004 '{"id":"gpu-00004","action":"restart_gpu"}'
wait_for 15 done_any gpu-00004
check "restart_gpu succeeds" 'status_is gpu-00004 done' "$(cat "$H/status/gpu-00004.json" 2>/dev/null)"
check "restart_gpu steps are stop_gpu then start_gpu" 'has "$H/status/gpu-00004.json" "\"key\": \"stop_gpu\".*\"key\": \"start_gpu\""'
check "restart_gpu stops, then recreates" 'grep -q "stop$" "$T/docker.calls" && grep -q "up -d --force-recreate$" "$T/docker.calls"' "$(cat "$T/docker.calls")"
check "restart_gpu never runs down, rm or -v" '! grep -Eq " down| rm |-v|--volumes" "$T/docker.calls"' "$(cat "$T/docker.calls")"
: > "$T/docker.calls"
request gpu-00005 '{"id":"gpu-00005","action":"start_gpu"}'
wait_for 10 done_any gpu-00005
check "a plain start_gpu is still not forced" '! grep -q "force-recreate" "$T/docker.calls"' "$(cat "$T/docker.calls")"
request mac-00001 '{"id":"mac-00001","action":"restart"}'
wait_for 10 done_any mac-00001
check "restart (the Mac's) is refused by a Linux helper" 'status_is mac-00001 failed && has "$H/status/mac-00001.json" "rejected: unknown action"' "$(cat "$H/status/mac-00001.json" 2>/dev/null)"

# --- A76: gpu.state (docker inspect, Linux) and tls.state (the HTTPS proxy), refreshed by the heartbeat ---
echo running > "$T/docker.inspect"; : > "$T/docker.ps"
rm -f "$H/gpu.state" "$H/tls.state"
check "gpu.state says running" 'wait_for 8 has "$H/gpu.state" running' "$(cat "$H/gpu.state" 2>/dev/null)"
check "tls.state says off with no proxy" 'has "$H/tls.state" off' "$(cat "$H/tls.state" 2>/dev/null)"
echo exited > "$T/docker.inspect"; echo abc123 > "$T/docker.ps"
check "gpu.state follows the container (exited)" 'wait_for 12 has "$H/gpu.state" exited' "$(cat "$H/gpu.state" 2>/dev/null)"
check "tls.state says on while the proxy runs" 'has "$H/tls.state" on' "$(cat "$H/tls.state" 2>/dev/null)"
rm -f "$T/docker.inspect"
check "gpu.state says absent when docker inspect finds nothing" 'wait_for 12 has "$H/gpu.state" absent' "$(cat "$H/gpu.state" 2>/dev/null)"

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

# --- scripts/install-helper-service.sh: the service inherits the session's display (P8 close-out) ---
# A systemd user service is not given DISPLAY/WAYLAND_DISPLAY, so a Start from the dictation card after a reboot
# found no window. The installer now imports them into the user manager's environment. Everything here is a
# scratch copy: its own ROOT (so its stub helper is the only helper it can start or stop), its own HOME (the unit
# is written there) and a recorder stubbed systemctl — the owner's user manager is never touched.
mkdir -p "$T/svcrepo/scripts" "$T/svcrepo/worker" "$T/svcbin" "$T/svchome"
cp "$(dirname "$SRC")/../scripts/install-helper-service.sh" "$T/svcrepo/scripts/"
cat > "$T/svcrepo/worker/host-helper.sh" <<'EOF'
#!/bin/sh
echo "helper $*" >> "${FAKE_HELPER_CALLS:?}"
exit 0
EOF
cat > "$T/svcbin/systemctl" <<'EOF'
#!/bin/sh
echo "$*" >> "${FAKE_SYSTEMCTL_CALLS:?}"
case "$*" in
  "--user import-environment"*) exit "${FAKE_IMPORT_RC:-0}" ;;
esac
exit 0
EOF
chmod +x "$T/svcrepo/worker/host-helper.sh" "$T/svcbin/systemctl"
export FAKE_HELPER_CALLS="$T/helper.calls" FAKE_SYSTEMCTL_CALLS="$T/systemctl.calls"
UNIT="$T/svchome/.config/systemd/user/whisper-asr-helper.service"
svc_install() {  # env-prefix...: the scratch installer, with the stub systemctl first on PATH
  "$@" HELPER_UNAME_S=Linux PATH="$T/svcbin:$PATH" HOME="$T/svchome" sh "$T/svcrepo/scripts/install-helper-service.sh"
}
: > "$T/systemctl.calls"; : > "$T/helper.calls"
out=$(svc_install env DISPLAY=:0 WAYLAND_DISPLAY=wayland-1 XDG_CURRENT_DESKTOP=KDE 2>&1); rc=$?
check "service: installs and starts the unit with a session present" \
  '[ "$rc" = 0 ] && [ -f "$UNIT" ] && has "$T/systemctl.calls" "^--user start whisper-asr-helper.service$"' "rc=$rc out=$out"
check "service: imports the session environment into the user manager" \
  'has "$T/systemctl.calls" "^--user import-environment DISPLAY WAYLAND_DISPLAY XDG_CURRENT_DESKTOP$"' "$(cat "$T/systemctl.calls")"
check "service: the import happens before the unit starts" \
  '[ "$(grep -n -- "--user import-environment" "$T/systemctl.calls" | cut -d: -f1)" -lt "$(grep -n -- "--user start whisper-asr-helper.service" "$T/systemctl.calls" | cut -d: -f1)" ]' \
  "$(cat "$T/systemctl.calls")"
check "service: the log says what was imported" 'echo "$out" | grep -q "imported DISPLAY WAYLAND_DISPLAY XDG_CURRENT_DESKTOP"'
check "service: the unit itself is unchanged (no display baked into it)" \
  '! has "$UNIT" "Environment=DISPLAY" && ! has "$UNIT" "Environment=WAYLAND_DISPLAY" && has "$UNIT" "^ExecStart=/bin/sh .*worker/host-helper.sh run$"'
# only DISPLAY set: only that name is imported (an absent variable is never sent as an empty one)
: > "$T/systemctl.calls"
svc_install env -u WAYLAND_DISPLAY -u XDG_CURRENT_DESKTOP DISPLAY=:1 >/dev/null 2>&1 || true
check "service: only the variables that exist are imported" \
  'has "$T/systemctl.calls" "^--user import-environment DISPLAY$" && ! has "$T/systemctl.calls" "WAYLAND_DISPLAY"' \
  "$(cat "$T/systemctl.calls")"
# no session at all (ssh, a tty, make up from a cron): no import, and the install still succeeds
: > "$T/systemctl.calls"; rm -f "$UNIT"
env -u DISPLAY -u WAYLAND_DISPLAY -u XDG_CURRENT_DESKTOP HELPER_UNAME_S=Linux PATH="$T/svcbin:$PATH" HOME="$T/svchome" \
  sh "$T/svcrepo/scripts/install-helper-service.sh" >"$T/svc.none" 2>&1; rc=$?
check "service: no session -> the install still succeeds" \
  '[ "$rc" = 0 ] && [ -f "$UNIT" ] && has "$T/systemctl.calls" "^--user start whisper-asr-helper.service$"' \
  "$(cat "$T/svc.none")"
check "service: no session -> nothing is imported, and the log says so" \
  '! has "$T/systemctl.calls" "import-environment" && has "$T/svc.none" "no session display to import"' \
  "$(cat "$T/systemctl.calls")"
# the import itself fails (a user manager that refuses it): the install must not fail with it
export FAKE_IMPORT_RC=1
out=$(svc_install env DISPLAY=:0 2>&1); rc=$?
unset FAKE_IMPORT_RC
check "service: a failing import never fails the install" \
  '[ "$rc" = 0 ] && [ -f "$UNIT" ] && has "$T/systemctl.calls" "^--user start whisper-asr-helper.service$" && echo "$out" | grep -q "could not import"' \
  "rc=$rc out=$out"

# --- design #48 C2: the shortcut mode rides through the helper to the installer ---
# The card sends "mode": "hold"|"toggle" on enable/set_shortcuts. The helper must pass it as environment (never as a
# command line), run the new `permission` step right after `packages`, and label it for the card. The installer is a
# recorder here, so nothing is installed and no real chords or groups are touched.
cat > "$T/repo/worker/stub-dictate.sh" <<'EOF'
#!/bin/sh
# The Linux installer's own status shape, trimmed: `shortcuts` is the shortcut in force (here the app's single
# key), `chords` the stored pair. The helper must publish both untouched.
[ "${1:-}" = status ] && { echo '{"installed": true, "shortcuts": {"dictate": "RightCtrl", "translate": "Meta+Alt+T"}, "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"}}'; exit 0; }
echo "$3 $2|mode=${DICTATE_SHORTCUT_MODE-<unset>}|chords=${DICTATE_CHORD_DICTATE-<unset>}/${DICTATE_CHORD_TRANSLATE-<unset>}" \
  >> "${FAKE_DICTATE_CALLS:?}"
exit 0
EOF
chmod +x "$T/repo/worker/stub-dictate.sh"
export FAKE_DICTATE_CALLS="$T/dictate.calls"
: > "$FAKE_DICTATE_CALLS"
helper stop >/dev/null 2>&1 || true
HELPER_DICTATE_SH="$T/repo/worker/stub-dictate.sh" helper start >/dev/null
wait_for 5 test -s "$H/alive"
wait_for 5 has "$H/dictate.json" '"shortcuts"'
check "dictate.json carries the installer's shortcut in force verbatim (a single key)" \
  'has "$H/dictate.json" "\"shortcuts\": {\"dictate\": \"RightCtrl\", \"translate\": \"Meta+Alt+T\"}"' \
  "$(cat "$H/dictate.json" 2>/dev/null)"
request dict-enable01 '{"id":"dict-enable01","action":"dictate_enable","mode":"hold","autostart":true}'
wait_for 10 done_any dict-enable01
check "mode: enable runs the seven steps, permission right after packages" \
  '[ "$(grep -o "\"key\": \"[a-z_]*\"" "$H/status/dict-enable01.json" | sed "s/\"key\": \"//; s/\"//" | tr "\n" " ")" = "packages permission app menu_entry shortcuts autostart start " ]' \
  "$(cat "$H/status/dict-enable01.json" 2>/dev/null)"
check "mode: the permission step is labelled Keyboard access" \
  'has "$H/status/dict-enable01.json" "\"key\": \"permission\", \"label\": \"Keyboard access\""'
check "mode: hold is handed to the installer as an environment variable" \
  'has "$FAKE_DICTATE_CALLS" "^permission enable|mode=hold|" && has "$FAKE_DICTATE_CALLS" "^shortcuts enable|mode=hold|"' \
  "$(cat "$FAKE_DICTATE_CALLS" 2>/dev/null)"
check "mode: enable without a pair exports no chord at all (the installer keeps the installed one)" \
  '! has "$FAKE_DICTATE_CALLS" "^shortcuts enable|mode=hold|chords=[^<]"' "$(cat "$FAKE_DICTATE_CALLS" 2>/dev/null)"
request dict-enable02 '{"id":"dict-enable02","action":"dictate_enable","shortcuts":{"dictate":"F9","translate":"Ctrl+F9"}}'
wait_for 10 done_any dict-enable02
check "mode: enable with a pair exports both chords (and no mode it was not given)" \
  'has "$FAKE_DICTATE_CALLS" "^shortcuts enable|mode=|chords=F9/Ctrl+F9$"' "$(cat "$FAKE_DICTATE_CALLS" 2>/dev/null)"
request dict-mode02 '{"id":"dict-mode02","action":"dictate_shortcuts","mode":"toggle"}'
wait_for 10 done_any dict-mode02
check "mode: a mode-only set_shortcuts is two steps and exports no chord" \
  '[ "$(grep -o "\"key\": \"[a-z_]*\"" "$H/status/dict-mode02.json" | sed "s/\"key\": \"//; s/\"//" | tr "\n" " ")" = "permission shortcuts " ] && has "$FAKE_DICTATE_CALLS" "^shortcuts set_shortcuts|mode=toggle|chords=<unset>/<unset>$"' \
  "$(cat "$H/status/dict-mode02.json" 2>/dev/null) $(cat "$FAKE_DICTATE_CALLS" 2>/dev/null)"
request dict-badmode1 '{"id":"dict-badmode1","action":"dictate_shortcuts","mode":"sideways","shortcuts":{"dictate":"F8","translate":"Ctrl+F8"}}'
wait_for 10 done_any dict-badmode1
check "mode: an unknown mode is ignored, never passed on" \
  'status_is dict-badmode1 done && has "$FAKE_DICTATE_CALLS" "^shortcuts set_shortcuts|mode=|chords=F8/Ctrl+F8$"' \
  "$(cat "$FAKE_DICTATE_CALLS" 2>/dev/null)"
helper stop >/dev/null
unset HELPER_DICTATE_SH

# --- P8 G2-S1: on macOS the helper runs worker/dictate-install-mac.sh with the Mac step lists and labels ---
# Both installers are recorders at their real paths in the scratch repo (no HELPER_DICTATE_SH), so this checks the
# platform switch itself. SETUP_UNAME_S pretends to be Darwin/Linux; nothing Mac-specific runs.
for which in dictate-install.sh dictate-install-mac.sh; do
  cat > "$T/repo/worker/$which" <<EOF
#!/bin/sh
[ "\${1:-}" = status ] && { echo '{"installed": false, "by": "$which"}'; exit 0; }
echo "$which \$3 \$2|pane=\${DICTATE_SETTINGS_PANE-<unset>}|chords=\${DICTATE_CHORD_DICTATE-<unset>}/\${DICTATE_CHORD_TRANSLATE-<unset>}" >> "\${FAKE_DICTATE_CALLS:?}"
exit 0
EOF
  chmod +x "$T/repo/worker/$which"
done
: > "$FAKE_DICTATE_CALLS"
SETUP_UNAME_S=Darwin helper start >/dev/null
wait_for 5 test -s "$H/alive"
wait_for 5 has "$H/dictate.json" '"by": "dictate-install-mac.sh"'
check "darwin: dictate.json comes from the Mac installer" 'has "$H/dictate.json" "\"by\": \"dictate-install-mac.sh\""' "$(cat "$H/dictate.json" 2>/dev/null)"
request mac-enable-01 '{"id":"mac-enable-01","action":"dictate_enable","autostart":true}'
wait_for 10 done_any mac-enable-01
check "darwin: enable runs the Mac steps in order" \
  '[ "$(grep -o "\"key\": \"[a-z_]*\"" "$H/status/mac-enable-01.json" | sed "s/\"key\": \"//; s/\"//" | tr "\n" " ")" = "toolchain build app shortcuts autostart start permission " ]' \
  "$(cat "$H/status/mac-enable-01.json" 2>/dev/null)"
check "darwin: the Mac labels (Command Line Tools, Build, Launch at login, Permissions)" \
  'has "$H/status/mac-enable-01.json" "\"key\": \"toolchain\", \"label\": \"Command Line Tools\"" && has "$H/status/mac-enable-01.json" "\"key\": \"build\", \"label\": \"Build\"" && has "$H/status/mac-enable-01.json" "\"key\": \"autostart\", \"label\": \"Launch at login\"" && has "$H/status/mac-enable-01.json" "\"key\": \"permission\", \"label\": \"Permissions\""'
check "darwin: every step went to dictate-install-mac.sh, none to the Linux installer" \
  'has "$FAKE_DICTATE_CALLS" "^dictate-install-mac.sh toolchain enable|" && has "$FAKE_DICTATE_CALLS" "^dictate-install-mac.sh permission enable|" && ! has "$FAKE_DICTATE_CALLS" "^dictate-install.sh "' \
  "$(cat "$FAKE_DICTATE_CALLS")"
for a in "dictate_turn_off:stop shortcuts autostart " "dictate_uninstall:stop app shortcuts autostart settings " \
         "dictate_shortcuts:shortcuts " "dictate_autostart:autostart " "dictate_open:open_app " "dictate_open_settings:open "; do
  act=${a%%:*}; want=${a#*:}; id="mac-$(echo "$act" | tr _ -)-1"
  request "$id" "{\"id\":\"$id\",\"action\":\"$act\",\"autostart\":false,\"shortcuts\":{\"dictate\":\"Ctrl+Alt+K\",\"translate\":\"Fn\"}}"
  wait_for 10 done_any "$id"
  check "darwin: $act steps are '$want'" \
    '[ "$(grep -o "\"key\": \"[a-z_]*\"" "$H/status/$id.json" | sed "s/\"key\": \"//; s/\"//" | tr "\n" " ")" = "$want" ]' "$(cat "$H/status/$id.json" 2>/dev/null)"
done
check "darwin: open_settings is labelled Privacy & Security" 'has "$H/status/mac-dictate-open-settings-1.json" "\"key\": \"open\", \"label\": \"Privacy & Security\""'
check "darwin: a Mac pair (single key included) reaches the installer as environment" \
  'has "$FAKE_DICTATE_CALLS" "^dictate-install-mac.sh shortcuts set_shortcuts|pane=|chords=Ctrl+Alt+K/Fn$"' "$(cat "$FAKE_DICTATE_CALLS")"
: > "$FAKE_DICTATE_CALLS"
request mac-pane-0001 '{"id":"mac-pane-0001","action":"dictate_open_settings","pane":"accessibility"}'
wait_for 10 done_any mac-pane-0001; sleep 0.5                      # one action at a time
request mac-pane-0002 '{"id":"mac-pane-0002","action":"dictate_open_settings","pane":"camera;touch '"$T"'/pwned-pane"}'
wait_for 10 done_any mac-pane-0002
check "darwin: a pane from the fixed list rides through as DICTATE_SETTINGS_PANE" \
  'has "$FAKE_DICTATE_CALLS" "^dictate-install-mac.sh open open_settings|pane=accessibility|"' "$(cat "$FAKE_DICTATE_CALLS")"
check "darwin: any other pane is dropped (empty), never run" \
  'status_is mac-pane-0002 done && [ ! -e "$T/pwned-pane" ] && [ "$(grep -c "|pane=|" "$FAKE_DICTATE_CALLS")" = 1 ]' "$(cat "$FAKE_DICTATE_CALLS") $(cat "$H/status/mac-pane-0002.json" 2>/dev/null)"
helper stop >/dev/null
: > "$FAKE_DICTATE_CALLS"
SETUP_UNAME_S=Linux helper start >/dev/null
wait_for 5 test -s "$H/alive"
request lin-enable-01 '{"id":"lin-enable-01","action":"dictate_enable"}'
wait_for 10 done_any lin-enable-01
check "linux: the Linux installer and its seven steps, labels unchanged" \
  '[ "$(grep -o "\"key\": \"[a-z_]*\"" "$H/status/lin-enable-01.json" | sed "s/\"key\": \"//; s/\"//" | tr "\n" " ")" = "packages permission app menu_entry shortcuts autostart start " ] && has "$H/status/lin-enable-01.json" "\"key\": \"permission\", \"label\": \"Keyboard access\"" && has "$H/status/lin-enable-01.json" "\"key\": \"autostart\", \"label\": \"Autostart\"" && ! has "$FAKE_DICTATE_CALLS" "dictate-install-mac.sh"' \
  "$(cat "$H/status/lin-enable-01.json" 2>/dev/null) $(cat "$FAKE_DICTATE_CALLS")"
helper stop >/dev/null
rm -f "$T/repo/worker/dictate-install.sh" "$T/repo/worker/dictate-install-mac.sh"

# --- G2-S0: one helper only (a LaunchAgent's `run` next to an ad-hoc `start`, or a lost pidfile) ---
# launchd restarts the agent only after a crash, so every refusal must exit 0 and leave the live helper alone.
setup_repo
helper start >/dev/null
wait_for 5 test -s "$H/alive"
p1=$(cat "$T/repo/run/helper.pid")
out=$(helper run 2>&1); rc=$?
check "second run (a LaunchAgent start next to make dev): refused, exit 0" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "already running (pid $p1)"' "rc=$rc out=$out"
check "second run: the live helper and its pidfile are untouched" \
  '[ "$(cat "$T/repo/run/helper.pid")" = "$p1" ] && kill -0 "$p1" 2>/dev/null'
rm -f "$T/repo/run/helper.pid"                       # the pidfile is gone, the loop is not
out=$(helper status 2>&1)
check "S-a: lost pidfile: status finds the helper through the lock" 'echo "$out" | grep -q "helper: running (pid $p1)"' "$out"
out=$(helper run 2>&1); rc=$?
check "lost pidfile: a second run is refused through the lock, exit 0" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "already running (pid $p1)"' "rc=$rc out=$out"
out=$(helper start 2>&1); rc=$?
check "lost pidfile: start refuses too and writes no pidfile for a process that is not there" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "already running (pid $p1)" && { [ ! -e "$T/repo/run/helper.pid" ] || [ "$(cat "$T/repo/run/helper.pid")" = "$p1" ]; }' "rc=$rc out=$out"
check "lost pidfile: the first helper is still the only one" 'kill -0 "$p1" 2>/dev/null'
rm -f "$T/repo/run/helper.pid"
check "S-a: the lock owner writes its pidfile again" 'wait_for 5 test -s "$T/repo/run/helper.pid" && [ "$(cat "$T/repo/run/helper.pid")" = "$p1" ]'
rm -f "$T/repo/run/helper.pid"
helper stop >/dev/null; wait_for 5 sh -c "! kill -0 $p1 2>/dev/null"
check "S-a: stop finds the helper through the lock when the pidfile is gone" '! kill -0 "$p1" 2>/dev/null'
# the heartbeat guard alone (no pidfile, no lock, e.g. an older helper without the lock): an advancing heartbeat
# refuses a second helper
( while :; do date +%s > "$H/alive"; sleep 0.3; done ) & hb=$!
sleep 0.5
out=$(helper run 2>&1); rc=$?
check "heartbeat guard: an advancing heartbeat without pidfile or lock refuses a second run, exit 0" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "heartbeat advances"' "rc=$rc out=$out"
out=$(helper start 2>&1); rc=$?
check "heartbeat guard: start refuses too and writes no pidfile" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "heartbeat advances" && [ ! -e "$T/repo/run/helper.pid" ]' "rc=$rc out=$out"
kill "$hb"; wait "$hb" 2>/dev/null; rm -f "$H/alive"
helper start >/dev/null; wait_for 5 test -s "$H/alive"; p1=$(cat "$T/repo/run/helper.pid")
kill -TERM "$p1" 2>/dev/null; wait_for 5 sh -c "! kill -0 $p1 2>/dev/null"
date +%s > "$H/alive"                               # a crash leaves a fresh but frozen heartbeat behind
out=$(helper start 2>&1)
check "frozen heartbeat (a crashed helper): start goes ahead" \
  'echo "$out" | grep -q "host helper started" && sleep 0.5 && helper status | grep -q "helper: running"' "$out"
helper stop >/dev/null
check "stop: the lock goes with the helper" '[ ! -L "$T/repo/run/helper.lock" ]'

# W1: a TERM while `run` is still in its guards (here: waiting on a fresh heartbeat) is a clean exit 0, not a crash
# that launchd's KeepAlive would respawn
setup_repo; mkdir -p "$H"; date +%s > "$H/alive"
exec_run() { exec sh "$T/repo/worker/host-helper.sh" run; }   # in ( ): $! is the helper itself, not a subshell
(exec_run) >/dev/null 2>&1 & rp=$!
sleep 0.7; kill -TERM "$rp"; wait "$rp"; rc=$?
check "W1: TERM during the start-up guards exits 0" '[ "$rc" = 0 ]' "rc=$rc"
check "W1: and leaves no pidfile or lock behind" '[ ! -e "$T/repo/run/helper.pid" ] && [ ! -L "$T/repo/run/helper.lock" ]'
(exec_run) >/dev/null 2>&1 & rp=$!
wait_for 5 test -L "$T/repo/run/helper.lock"; sleep 0.3; kill -TERM "$rp"; wait "$rp"; rc=$?
check "W1: TERM once the loop runs is the normal clean stop (exit 0, lock released)" \
  '[ "$rc" = 0 ] && [ ! -L "$T/repo/run/helper.lock" ]' "rc=$rc"

# S1: two `run`s at the same moment (launchd's RunAtLoad next to a make dev): exactly one keeps running
one_of_two() {  # round
  rm -f "$H/alive" "$T/repo/run/helper.pid" "$T/repo/run/helper.lock"
  (exec_run) > "$T/race.a" 2>&1 & ra=$!
  (exec_run) > "$T/race.b" 2>&1 & rb=$!
  sleep 1.5
  n=0; kill -0 "$ra" 2>/dev/null && n=$((n + 1)); kill -0 "$rb" 2>/dev/null && n=$((n + 1))
  if kill -0 "$ra" 2>/dev/null; then win=$ra; lose=$rb; lo="$T/race.b"; else win=$rb; lose=$ra; lo="$T/race.a"; fi
  wait "$lose"; lrc=$?
  check "S1 race $1: exactly one of two simultaneous runs survives" '[ "$n" = 1 ]' "alive=$n"
  check "S1 race $1: the loser refused with exit 0" '[ "$lrc" = 0 ] && grep -q "already running" "$lo"' "rc=$lrc $(cat "$lo")"
  check "S1 race $1: the lock and the pidfile name the survivor" \
    '[ "$(readlink "$T/repo/run/helper.lock")" = "$win" ] && [ "$(cat "$T/repo/run/helper.pid")" = "$win" ]'
  kill -TERM "$win" 2>/dev/null; wait "$win" 2>/dev/null
}
one_of_two 1; one_of_two 2; one_of_two 3

# S1: a loop whose lock is no longer its own leaves at its next iteration, exit 0, without touching the new owner's lock
rm -f "$H/alive"
(exec_run) >/dev/null 2>&1 & rp=$!
wait_for 5 test -L "$T/repo/run/helper.lock"
sh -c 'exit 0' & other=$!; wait "$other"
rm -f "$T/repo/run/helper.lock"; ln -s "$other" "$T/repo/run/helper.lock"
wait_for 5 sh -c "! kill -0 $rp 2>/dev/null"; alive_rp=$?
wait "$rp"; rc=$?
check "S1: a loop that lost its lock exits 0 before handling anything else" '[ "$alive_rp" = 0 ] && [ "$rc" = 0 ]' "rc=$rc"
check "S1: the new owner's lock is left alone" '[ "$(readlink "$T/repo/run/helper.lock")" = "$other" ]'
# ...and that lock now names a dead pid (the crash or reboot case): the next start takes it over
out=$(helper start 2>&1); sleep 0.5
check "S1: a dead owner's lock is taken over" \
  'echo "$out" | grep -q "host helper started" && [ "$(readlink "$T/repo/run/helper.lock")" = "$(cat "$T/repo/run/helper.pid")" ] && helper status | grep -q "helper: running"' \
  "$out"
helper stop >/dev/null

# N1: after a power loss the lock (and pidfile) can name the pid the new `run` happens to get at boot: that is not a
# live owner, it is us. The planted lock names the very pid that then execs into the helper.
rm -f "$H/alive" "$T/repo/run/helper.pid" "$T/repo/run/helper.lock"
( exec sh -c 'ln -s "$$" "$1"; exec sh "$2" run' _ "$T/repo/run/helper.lock" "$T/repo/worker/host-helper.sh" ) >"$T/n1.out" 2>&1 & rp=$!
wait_for 5 test -s "$H/alive"
check "N1: a stale lock with our own pid: the run proceeds as the helper" \
  'kill -0 "$rp" 2>/dev/null && [ "$(readlink "$T/repo/run/helper.lock")" = "$rp" ] && [ "$(cat "$T/repo/run/helper.pid")" = "$rp" ] && ! grep -q "already running" "$T/n1.out"' \
  "$(cat "$T/n1.out")"
kill -TERM "$rp"; wait "$rp"
rm -f "$H/alive"
( exec sh -c 'ln -s "$$" "$1"; echo "$$" > "$3"; exec sh "$2" run' _ "$T/repo/run/helper.lock" "$T/repo/worker/host-helper.sh" "$T/repo/run/helper.pid" ) >"$T/n1.out" 2>&1 & rp=$!
wait_for 5 test -s "$H/alive"
check "N1: a stale lock and pidfile both with our own pid: the run proceeds as the helper" \
  'kill -0 "$rp" 2>/dev/null && helper status | grep -q "helper: running (pid $rp)" && ! grep -q "already running" "$T/n1.out"' \
  "$(cat "$T/n1.out")"
kill -TERM "$rp"; wait "$rp"

# --- P10 MW3: the network actions (wyoming_network / wyoming_network_check) through a stub wyoming-network.sh ---
# The stub records each step, how the values arrived (environment, never the command line) and can be slowed or made
# to fail like a rollback. The real script has its own suite (test_wyoming_network.sh, run below).
setup_repo
export FAKE_WN_CTL="$T/wnctl"; mkdir -p "$FAKE_WN_CTL"; : > "$FAKE_WN_CTL/wn.calls"
cat > "$T/repo/worker/stub-wn.sh" <<'EOF'
#!/bin/sh
C=${FAKE_WN_CTL:?}
case "${1:-}" in
  interfaces) echo '[{"address": "192.168.1.50", "iface": "wlp3s0", "kind": "wifi", "default": true}]'; exit 0 ;;
  env-json) echo '{"override": true, "bind": "192.168.1.50", "ports": "10310-10319"}'; exit 0 ;;
  recover) echo "recover" >> "$C/wn.calls"; exit 0 ;;
esac
echo "$1 $2|mode=${WN_MODE-<unset>}|bind=${WN_BIND-<unset>}|ports=${WN_PORTS-<unset>}|id=${WN_ID-<unset>}|argc=$#" >> "$C/wn.calls"
if [ "$(cat "$C/wn.slow" 2>/dev/null)" = "$2" ]; then
  echo $$ > "$C/wn.slow.pid"; i=0
  while [ $i -lt 100 ] && [ ! -f "$C/wn.go" ]; do sleep 0.1; i=$((i + 1)); done
fi
if [ "$(cat "$C/wn.die" 2>/dev/null)" = "$2" ]; then kill -KILL "$PPID"; exit 1; fi   # its runner dies mid-step
if [ "$(cat "$C/wn.fail" 2>/dev/null)" = "$2" ]; then
  echo "ERROR the app did not answer within 90 s — the previous settings were restored"; echo "ERROR_CODE rolled_back"
  exit 1
fi
exit 0
EOF
chmod +x "$T/repo/worker/stub-wn.sh"
export HELPER_WN_SH="$T/repo/worker/stub-wn.sh"
keys_of() { grep -o "\"key\": \"[a-z_]*\"" "$H/status/$1.json" | sed "s/\"key\": \"//; s/\"//" | tr "\n" " "; }
SETUP_UNAME_S=Linux helper start >/dev/null
wait_for 5 test -s "$H/host.json"
check "network: recover runs once at helper start" '[ "$(grep -c "^recover$" "$FAKE_WN_CTL/wn.calls")" = 1 ]' "$(cat "$FAKE_WN_CTL/wn.calls")"
check "network: host.json carries the interfaces and the .env's network keys" \
  'has "$H/host.json" "\"interfaces\": \[{\"address\": \"192.168.1.50\", \"iface\": \"wlp3s0\", \"kind\": \"wifi\", \"default\": true}\]" && has "$H/host.json" "\"wyoming_env\": {\"override\": true, \"bind\": \"192.168.1.50\", \"ports\": \"10310-10319\"}"' \
  "$(cat "$H/host.json")"
request wn-apply-0001 '{"id":"wn-apply-0001","action":"wyoming_network","mode":"lan","bind":"192.168.1.50","ports":"10310-10319"}'
wait_for 10 done_any wn-apply-0001
check "network: an apply runs save, restart, check" 'status_is wn-apply-0001 done && [ "$(keys_of wn-apply-0001)" = "save restart check " ]' "$(cat "$H/status/wn-apply-0001.json" 2>/dev/null)"
check "network: the labels (host.py LABELS)" \
  'has "$H/status/wn-apply-0001.json" "\"key\": \"save\", \"label\": \"Saving settings\"" && has "$H/status/wn-apply-0001.json" "\"key\": \"restart\", \"label\": \"Restarting the app\"" && has "$H/status/wn-apply-0001.json" "\"key\": \"check\", \"label\": \"Checking the ports\""'
check "network: the status carries params and a null code" \
  'has "$H/status/wn-apply-0001.json" "\"params\": {\"mode\": \"lan\", \"bind\": \"192.168.1.50\", \"ports\": \"10310-10319\"}, \"code\": null}"' "$(cat "$H/status/wn-apply-0001.json")"
check "network: the values reach the script as environment only (argv is just step + key)" \
  'has "$FAKE_WN_CTL/wn.calls" "^step save|mode=lan|bind=192.168.1.50|ports=10310-10319|id=wn-apply-0001|argc=2$" && has "$FAKE_WN_CTL/wn.calls" "^step check|mode=lan|bind=192.168.1.50|ports=10310-10319|id=wn-apply-0001|argc=2$"' \
  "$(cat "$FAKE_WN_CTL/wn.calls")"
echo check > "$FAKE_WN_CTL/wn.fail"
request wn-apply-0002 '{"id":"wn-apply-0002","action":"wyoming_network","mode":"local","bind":"127.0.0.1","ports":"10310-10319"}'
wait_for 10 done_any wn-apply-0002
check "network: a failed check is failed with its ERROR_CODE and the script's message" \
  'status_is wn-apply-0002 failed && has "$H/status/wn-apply-0002.json" "\"code\": \"rolled_back\"" && has "$H/status/wn-apply-0002.json" "\"error\": \"Checking the ports failed: the app did not answer within 90 s — the previous settings were restored\""' \
  "$(cat "$H/status/wn-apply-0002.json" 2>/dev/null)"
rm -f "$FAKE_WN_CTL/wn.fail"
echo restart > "$FAKE_WN_CTL/wn.die"
request wn-died-0001 '{"id":"wn-died-0001","action":"wyoming_network","mode":"lan","bind":"192.168.1.50","ports":"10310-10319"}'
wait_for 10 done_any wn-died-0001
check "network: an action process that dies mid-step is marked failed by reap (never stuck running)" \
  'status_is wn-died-0001 failed && has "$H/status/wn-died-0001.json" "the action stopped unexpectedly" && has "$H/status/wn-died-0001.json" "\"key\": \"restart\", \"label\": \"Restarting the app\", \"status\": \"failed\"" && ! grep -q "\"status\": \"running\"" "$H/status/wn-died-0001.json"' "$(cat "$H/status/wn-died-0001.json" 2>/dev/null)"
rm -f "$FAKE_WN_CTL/wn.die"
request wn-check-0001 '{"id":"wn-check-0001","action":"wyoming_network_check","mode":"lan","bind":"192.168.1.50","ports":"10320-10329"}'
wait_for 10 done_any wn-check-0001
check "network: the dry run is one step, Checking the settings" \
  'status_is wn-check-0001 done && [ "$(keys_of wn-check-0001)" = "preflight " ] && has "$H/status/wn-check-0001.json" "\"key\": \"preflight\", \"label\": \"Checking the settings\""' \
  "$(cat "$H/status/wn-check-0001.json" 2>/dev/null)"
request wn-detect-01 '{"id":"wn-detect-01","action":"detect"}'
wait_for 10 done_any wn-detect-01
check "every other action's status carries params null and code null" \
  'status_is wn-detect-01 done && has "$H/status/wn-detect-01.json" "\"params\": null, \"code\": null}"' "$(cat "$H/status/wn-detect-01.json" 2>/dev/null)"
# bad fields: rejected by the helper itself, nothing runs
: > "$FAKE_WN_CTL/wn.calls"
wnn=0
for spec in 'bad-mode|world|192.168.1.50|10310-10319|bad_request' \
            'inject-bind|lan|1.2.3.4;touch PWNED|10310-10319|bad_request' \
            'ipv6-bind|lan|fe80::1|10310-10319|bad_request' \
            'octet-bind|lan|192.168.1.256|10310-10319|bad_request' \
            'local-lan|local|192.168.1.50|10310-10319|bad_request' \
            'any-bind|lan|0.0.0.0|10310-10319|bind_not_usable' \
            'loop-lan|lan|127.0.0.1|10310-10319|bind_not_usable' \
            'bad-ports|lan|192.168.1.50|10310|bad_ports' \
            'inject-ports|lan|192.168.1.50|10310-10319;touch PWNED|bad_ports'; do
  wnn=$((wnn + 1)); name=${spec%%|*}; rest=${spec#*|}   # (wait_for owns $n)
  m=${rest%%|*}; rest=${rest#*|}; b=${rest%%|*}; rest=${rest#*|}; p=${rest%%|*}; code=${rest#*|}
  b=$(printf '%s' "$b" | sed "s#PWNED#$T/pwned-wn#"); p=$(printf '%s' "$p" | sed "s#PWNED#$T/pwned-wn#")
  id="wn-bad-000$wnn"
  request "$id" "{\"id\":\"$id\",\"action\":\"wyoming_network\",\"mode\":\"$m\",\"bind\":\"$b\",\"ports\":\"$p\"}"
  wait_for 5 test -f "$H/status/$id.json"
  check "network: refused before running ($name -> $code)" \
    'status_is "$id" failed && has "$H/status/$id.json" "\"code\": \"$code\"" && has "$H/status/$id.json" "rejected: " && has "$H/status/$id.json" "\"steps\": \[\]"' \
    "$(cat "$H/status/$id.json" 2>/dev/null)"
done
sleep 0.5
check "network: no step ran for a refused request, nothing was injected" '! grep -q "^step " "$FAKE_WN_CTL/wn.calls" && [ ! -e "$T/pwned-wn" ]' "$(cat "$FAKE_WN_CTL/wn.calls")"
# a running apply ignores cancel; a queued one is dropped
echo restart > "$FAKE_WN_CTL/wn.slow"; rm -f "$FAKE_WN_CTL/wn.go"
request wn-slow-0001 '{"id":"wn-slow-0001","action":"wyoming_network","mode":"lan","bind":"192.168.1.50","ports":"10310-10319"}'
wait_for 5 has "$H/status/wn-slow-0001.json" '"key": "restart", "label": "Restarting the app", "status": "running"'
request wn-cancel-01 '{"id":"wn-cancel-01","action":"cancel","target":"wn-slow-0001"}'
wait_for 5 sh -c "! test -e '$H/requests/wn-cancel-01.json'"; sleep 0.5
check "network: cancel of a running apply is ignored (logged), the step keeps running" \
  'status_is wn-slow-0001 running && [ ! -e "$H/status/wn-slow-0001.cancel" ] && kill -0 "$(cat "$FAKE_WN_CTL/wn.slow.pid")" 2>/dev/null && has "$H/helper.log" "cancel wn-slow-0001 ignored"' \
  "$(cat "$H/status/wn-slow-0001.json")"
touch "$FAKE_WN_CTL/wn.go"
wait_for 10 done_any wn-slow-0001
check "network: ...and finishes normally" 'status_is wn-slow-0001 done' "$(cat "$H/status/wn-slow-0001.json")"
rm -f "$FAKE_WN_CTL/wn.slow" "$FAKE_WN_CTL/wn.go"
helper stop >/dev/null
request wn-queued-01 '{"id":"wn-queued-01","action":"wyoming_network","mode":"lan","bind":"192.168.1.50","ports":"10310-10319"}'
request wn-cancel-02 '{"id":"wn-cancel-02","action":"cancel","target":"wn-queued-01"}'
SETUP_UNAME_S=Linux helper start >/dev/null
wait_for 5 status_is wn-queued-01 cancelled
check "network: a queued apply can be cancelled" 'status_is wn-queued-01 cancelled && [ ! -e "$H/requests/wn-queued-01.json" ] && ! grep -q "id=wn-queued-01" "$FAKE_WN_CTL/wn.calls"'
helper stop >/dev/null
# the Darwin branch: the same steps and labels
SETUP_UNAME_S=Darwin helper start >/dev/null
wait_for 5 test -s "$H/alive"
request wn-mac-00001 '{"id":"wn-mac-00001","action":"wyoming_network","mode":"lan","bind":"192.168.1.50","ports":"10310-10319"}'
wait_for 10 done_any wn-mac-00001
check "darwin: the network apply has the same steps and labels" \
  'status_is wn-mac-00001 done && [ "$(keys_of wn-mac-00001)" = "save restart check " ] && has "$H/status/wn-mac-00001.json" "\"key\": \"save\", \"label\": \"Saving settings\"" && has "$H/status/wn-mac-00001.json" "\"key\": \"check\", \"label\": \"Checking the ports\""' \
  "$(cat "$H/status/wn-mac-00001.json" 2>/dev/null)"
request wn-mac-00002 '{"id":"wn-mac-00002","action":"wyoming_network_check","mode":"local","bind":"127.0.0.1","ports":"10310-10319"}'
wait_for 10 done_any wn-mac-00002
check "darwin: the dry run is Checking the settings" 'has "$H/status/wn-mac-00002.json" "\"key\": \"preflight\", \"label\": \"Checking the settings\""'
helper stop >/dev/null
unset HELPER_WN_SH
# parity with the app (host.py renders queued steps itself, so the words must be the same)
HOSTPY="$(dirname "$SRC")/../app/src/whisper_app/host.py"
for kv in "save:Saving settings" "restart:Restarting the app" "check:Checking the ports" "preflight:Checking the settings"; do
  k=${kv%%:*}; v=${kv#*:}
  check "parity: host.py labels $k \"$v\"" 'grep -q "\"$k\": \"$v\"" "$HOSTPY" && grep -q "$k) echo \"$v\"" "$SRC"'
done
check "parity: host.py NETWORK step lists" \
  'grep -q "\"wyoming_network\": (\"save\", \"restart\", \"check\")" "$HOSTPY" && grep -q "\"wyoming_network_check\": (\"preflight\",)" "$HOSTPY" && grep -q "wyoming_network) echo \"save restart check\"" "$SRC"'

# --- change 42i (dictation setup card): worker/dictate-install.sh, driven by this helper in its own temp HOME ---
# Its own script so the installer cases stay readable; it exits non-zero when anything fails.
SUITES_OK=1
# The installer is Linux desktop code (pkexec/sudo, X sockets, a non-root user): `make helper-test` on the Mac sets
# HELPER_TEST_SKIP_DICTATE=1 and says so; the laptop runs it.
if [ "${HELPER_TEST_SKIP_DICTATE:-}" = 1 ]; then
  echo "dictate-install: SKIPPED (HELPER_TEST_SKIP_DICTATE=1 — Linux-only, run on the laptop)"
elif ! sh "$(dirname "$SRC")/test_dictate_install.sh"; then
  echo "dictate-install: FAILED (see above)"; SUITES_OK=0
fi
# P8 G2-S1: the macOS dictation installer (real plutil/osascript, so macOS only; it says SKIPPED elsewhere)
if ! sh "$(dirname "$SRC")/test_dictate_install_mac.sh"; then
  echo "dictate-install-mac: FAILED (see above)"; SUITES_OK=0
fi
# P10 MW3: the network switch's own script (stubbed docker/ip/ifconfig/ss/lsof/curl, a scratch .env)
if ! sh "$(dirname "$SRC")/test_wyoming_network.sh"; then
  echo "wyoming-network: FAILED (see above)"; SUITES_OK=0
fi
# ...and QA's independent cases for it (real `docker compose config` only where docker exists: the Mac host)
if ! sh "$(dirname "$SRC")/test_wyoming_network_qa.sh"; then
  echo "wyoming-network QA: FAILED (see above)"; SUITES_OK=0
fi
# G2-S0: the helper's installer (scripts/install-helper-service.sh: systemd / XDG / the macOS LaunchAgent, all stubbed)
if ! sh "$(dirname "$SRC")/../scripts/test_install_helper_service.sh"; then
  echo "install-helper-service: FAILED (see above)"; SUITES_OK=0
fi

echo "host-helper: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ] && [ "$SUITES_OK" = 1 ]
