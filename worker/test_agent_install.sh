#!/bin/sh
# Tests for worker/agent/install.sh (#50 S1, remote worker setup).
#
# Nothing here touches a real machine: `docker`, `curl`, `nvidia-smi`, `python3`, `df` and the package command
# are stubs on a controlled PATH, the "checkout" is a scratch folder and HOME/TMPDIR are inside the scratch dir.
# That makes every phase (checking → installing → starting → registering → downloading → testing → ready), the
# wrong-code path and `--allow-packages` off/on testable without a second machine.
#   sh worker/test_agent_install.sh
set -u
DIR=$(cd "$(dirname "$0")" && pwd)
SCRIPT="$DIR/agent/install.sh"
T=$(mktemp -d "${TMPDIR:-/tmp}/agent-install.XXXXXX")
PASS=0
FAIL=0
trap 'rm -rf "$T"' EXIT INT TERM
cd "$T" || exit 1

ok() { PASS=$((PASS + 1)); echo "ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL $1"; [ -n "${2:-}" ] && echo "     $2"; }
check() { if eval "$2"; then ok "$1"; else bad "$1" "${3:-}"; fi; }
has() { grep -q -- "$2" "$1" 2>/dev/null; }
# the phases, in the order the app's six steps require (registering is reported twice: once to say "waiting",
# once with the address it found)
WANT_PHASES="checking installing starting registering registering downloading testing ready"

mkdir -p "$T/tools" "$T/home" "$T/tmp"
for t in sh sed awk tr grep head tail cut mkdir rm mv cp cat mktemp date sleep hostname kill uname dirname chmod ls; do
  p=$(command -v "$t" 2>/dev/null || true)
  [ -n "$p" ] && ln -s "$p" "$T/tools/$t"
done

# --- stubs ----------------------------------------------------------------------------------------------------
mkdir -p "$T/stubs" "$T/full" "$T/nodocker" "$T/nogpu"
cat > "$T/stubs/curl" <<'EOF'
#!/bin/sh
out=""; data=""; url=""; hdrs=""; mt=""
while [ $# -gt 0 ]; do
  case "$1" in
    -o) out=$2; shift 2 ;;
    -w) shift 2 ;;
    -H) hdrs="$hdrs$2;"; shift 2 ;;
    --data) data=$2; shift 2 ;;
    --max-time) mt=$2; shift 2 ;;
    -sS) shift ;;
    *) url=$1; shift ;;
  esac
done
printf 'MAXTIME %s\n' "${mt:-none}" >> "${FAKE_CURL_LOG:-/dev/null}"
printf '%s|%s|%s\n' "$url" "$hdrs" "$data" >> "${FAKE_CURL_LOG:-/dev/null}"
status=200
case "$url" in
  */api/worker/pair)
    case "$hdrs" in
      *X-Worker-Token*)
        if [ "${FAKE_WRONG_TOKEN:-0}" = 1 ]; then
          status=401
          printf '{"error":"unknown pairing token"}' > "${out:-/dev/null}"
        else
          printf '{"verified":true,"phase":"starting"}' > "${out:-/dev/null}"
        fi ;;
      *)
        if [ "${FAKE_PAIR_STATUS:-200}" != 200 ]; then
          status=${FAKE_PAIR_STATUS:-200}
          printf '{"error":"%s"}' "${FAKE_PAIR_ERROR:-that pairing code is not valid}" > "${out:-/dev/null}"
        else
          : > "${FAKE_STATE:-/dev/null}/token_issued"
          printf '{"token":"tok-abc123","phase":"installing","poll_after_s":5}' > "${out:-/dev/null}"
        fi ;;
    esac ;;
  */health) printf '{"status":"ok","download":{"status":"done"},"models":[{"id":"large-v3-turbo","present":true}]}' > "${out:-/dev/null}" ;;
  */download) status=202; printf '{"download":{"status":"running"}}' > "${out:-/dev/null}" ;;
  */v1/models) printf '{"data":[{"id":"large-v3-turbo"}]}' > "${out:-/dev/null}" ;;
  *)
    # the free-port probe: only the ports listed in FAKE_BUSY_PORTS answer
    probe=$(printf '%s' "$url" | sed -n 's#^http://127\.0\.0\.1:\([0-9][0-9]*\)/$#\1#p')
    if [ -n "$probe" ]; then
      case " ${FAKE_BUSY_PORTS:-} " in
        *" $probe "*) status=200 ;;
        *) status=000 ;;
      esac
    else
      status=000
    fi ;;
esac
printf '%s' "$status"
EOF

cat > "$T/stubs/docker" <<'EOF'
#!/bin/sh
printf '%s\n' "$*" >> "${FAKE_DOCKER_LOG:-/dev/null}"
case "$1" in
  --version) echo "Docker version 26.1.0, build stub"; exit 0 ;;
  ps)
    # `docker ps -a --format '{{.Names}}|{{.Ports}}|{{.Label "com.docker.compose.project"}}'`
    if [ -n "${FAKE_PS:-}" ] && [ -f "$FAKE_PS" ]; then cat "$FAKE_PS"; fi
    exit 0 ;;
  info)
    case "$*" in
      *Runtimes*) echo '{"nvidia":{}}' ;;
    esac
    exit 0 ;;
  image)
    # FAKE_NO_IMAGE=1: a fresh machine — neither whisper-asr-api:local nor whisper-asr:cuda is present.
    if [ "${FAKE_NO_IMAGE:-0}" = 1 ]; then exit 1; fi
    # FAKE_NO_LOCAL=1: whisper-asr:cuda is there but the worker image is not, so the agent builds.
    if [ "${FAKE_NO_LOCAL:-0}" = 1 ]; then
      case "$*" in *whisper-asr-api:local*) exit 1 ;; esac
    fi
    exit 0 ;;
  compose)
    case "${2:-}" in
      version)
        if [ "${FAKE_COMPOSE_OK:-1}" = 0 ] && [ ! -f "${FAKE_STATE:-/tmp}/pkg_done" ]; then
          echo "docker: 'compose' is not a docker command." >&2
          exit 1
        fi
        echo "Docker Compose version v2.24.0" ;;
      up|down|build|pull) echo "compose ${2} (stub)" ;;
    esac
    exit 0 ;;
esac
exit 0
EOF

cat > "$T/stubs/nvidia-smi" <<'EOF'
#!/bin/sh
case "$*" in
  *driver_version*) echo "${FAKE_DRIVER:-535.104.05}" ;;
  *name*) echo "NVIDIA GeForce RTX 3060" ;;
  *compute_cap*) echo "${FAKE_COMPUTE_CAP-8.6}" ;;   # a 3060 is Ampere; COMPUTE_CAP="" fakes an old driver
esac
EOF

cat > "$T/stubs/python3" <<'EOF'
#!/bin/sh
echo "${FAKE_PY:-3.11.9}"
EOF

cat > "$T/stubs/df" <<'EOF'
#!/bin/sh
printf 'Filesystem 1024-blocks Used Available Capacity Mounted on\n'
printf '/dev/fake 100000000 1000 %s 1%% /\n' "${FAKE_FREE_KB:-52428800}"
EOF

cat > "$T/stubs/record-pkg" <<'EOF'
#!/bin/sh
printf '%s\n' "$*" >> "${FAKE_PKG_LOG:-/dev/null}"
: > "${FAKE_STATE:-/tmp}/pkg_done"
EOF
chmod +x "$T"/stubs/*
for s in curl nvidia-smi python3; do cp "$T/stubs/$s" "$T/full/$s"; cp "$T/stubs/$s" "$T/nodocker/$s"; done
for s in curl python3; do cp "$T/stubs/$s" "$T/nogpu/$s"; done   # nogpu: no nvidia-smi on PATH
cp "$T/stubs/docker" "$T/full/docker"; cp "$T/stubs/docker" "$T/nogpu/docker"
chmod +x "$T"/full/* "$T"/nodocker/* "$T"/nogpu/*

# --- scratch repo / state -------------------------------------------------------------------------------------
repo() {
  rm -rf "$T/repo"
  mkdir -p "$T/repo/worker/cuda/models" "$T/repo/worker/cuda/data"
  # The real file resolves the image from WORKER_IMAGE (#50 S3); the agent refuses --image without it.
  printf 'services:\n  whisper-asr-api:\n    image: ${WORKER_IMAGE:-whisper-asr-api:local}\n' \
    > "$T/repo/worker/cuda/docker-compose.yaml"
  : > "$T/repo/worker/cuda/Dockerfile.api"
  : > "$T/repo/worker/cuda/models/model.bin"
  : > "$T/repo/worker/cuda/data/jobs.jsonl"
}
new_state() {
  rm -rf "$T/state"
  mkdir -p "$T/state"
  : > "$T/curl.log"
  : > "$T/docker.log"
  rm -f "$T/pkg.log"
}
RUN_PATH="$T/full:$T/tools"
run_agent() {  # extra args...
  env PATH="$RUN_PATH" HOME="$T/home" TMPDIR="$T/tmp" \
    FAKE_STATE="$T/state" FAKE_CURL_LOG="$T/curl.log" FAKE_DOCKER_LOG="$T/docker.log" \
    FAKE_PKG_LOG="$T/pkg.log" FAKE_PS="${PS_FILE:-}" FAKE_BUSY_PORTS="${BUSY_PORTS:-}" \
    FAKE_NO_IMAGE="${NO_IMAGE:-0}" FAKE_NO_LOCAL="${NO_LOCAL:-0}" \
    AGENT_DF="$T/stubs/df" AGENT_PKG_CMD="${PKG_CMD:-}" \
    AGENT_ADVERTISE_URL="${ADVERTISE:-http://192.168.1.60:9000}" AGENT_SLEEP=0.01 \
    AGENT_HEALTH_TRIES=5 AGENT_DOWNLOAD_TRIES=5 FAKE_COMPUTE_CAP="${COMPUTE_CAP-8.6}" \
    sh "$SCRIPT" --app http://192.168.1.50:8010 "$@" 2>&1
}
phases() {  # the phase of every pair body, in call order
  sed -n 's/.*"phase":"\([a-z]*\)".*/\1/p' "$T/curl.log" | tr '\n' ' ' | sed 's/ $//'
}

# ============================================================ 1. the script itself
sh -n "$SCRIPT" 2>/dev/null; shn=$?
check "sh -n accepts the script" '[ "$shn" = 0 ]'
out=$(sh "$SCRIPT" --help 2>&1); rc=$?
check "--help prints the flags and exits 0" '[ "$rc" = 0 ] && printf "%s" "$out" | grep -q "Flags:"'
out=$(sh "$SCRIPT" --bogus 2>&1); rc=$?
check "an unknown flag is refused" '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "unknown argument"'
out=$(sh "$SCRIPT" --app http://192.168.1.50:8010 2>&1); rc=$?
check "a run without --code is refused" '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q -- "--code is required"'
out=$(sh "$SCRIPT" --app http://192.168.1.50:8010 --code X --app ftp://x 2>&1); rc=$?
check "a non-http(s) app URL is refused" '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "http(s) URL"'

# ============================================================ 2. the happy path
new_state
repo
out=$(run_agent --code KITE-7M42 --repo "$T/repo"); rc=$?
check "the Linux path finishes" '[ "$rc" = 0 ]' "$out"
check "it reports the six steps in order, then ready" '[ "$(phases)" = "$WANT_PHASES" ]' "$(phases)"
check "the last line names the worker URL" 'printf "%s" "$out" | grep -q "Worker ready: http://192.168.1.60:9000"' "$out"
check "the worker .env exists with the issued token" \
  'has "$T/repo/worker/cuda/.env" "WORKER_TOKEN=tok-abc123"' "$(cat "$T/repo/worker/cuda/.env" 2>/dev/null)"
check "the .env is mode 600" \
  '[ "$(ls -l "$T/repo/worker/cuda/.env" | cut -c1-10)" = "-rw-------" ]' \
  "$(ls -l "$T/repo/worker/cuda/.env" 2>/dev/null)"
check "the .env carries the port and the bind" \
  'has "$T/repo/worker/cuda/.env" "WORKER_PORT=9000" && has "$T/repo/worker/cuda/.env" "WHISPER_BIND=0.0.0.0"'
check "the token is never printed" '! printf "%s" "$out" | grep -q "tok-abc123"' "$out"
check "the code is never printed" '! printf "%s" "$out" | grep -q "KITE-7M42"' "$out"
check "the first callback carries the code and only the first" \
  '[ "$(grep -c "KITE-7M42" "$T/curl.log")" = 1 ] && grep "/api/worker/pair" "$T/curl.log" | head -n 1 | grep -q "KITE-7M42"'
check "later callbacks carry the issued token" \
  'tail -n 1 "$T/curl.log" | grep -q "X-Worker-Token: tok-abc123"'
check "the compose project is started once" \
  'has "$T/docker.log" "compose -f $T/repo/worker/cuda/docker-compose.yaml up -d"'
check "it asks the worker to download its model" 'has "$T/curl.log" "/download"'
check "it probes the worker's models with the token" 'has "$T/curl.log" "/v1/models"'
python3 - "$T/curl.log" <<'EOF'
import json, sys
for line in open(sys.argv[1]):
    parts = line.rstrip("\n").split("|", 2)
    if "/api/worker/pair" in parts[0] and parts[2].strip():
        json.loads(parts[2])
EOF
json_rc=$?
check "every callback body is valid JSON" '[ "$json_rc" = 0 ]'

# ============================================================ 3. a re-run keeps the token it was given
new_state
out=$(env PATH="$RUN_PATH" HOME="$T/home" TMPDIR="$T/tmp" FAKE_STATE="$T/state" \
  FAKE_CURL_LOG="$T/curl.log" FAKE_DOCKER_LOG="$T/docker.log" FAKE_PKG_LOG="$T/pkg.log" \
  FAKE_PAIR_STATUS=409 FAKE_PAIR_ERROR="that pairing code has already been used" \
  AGENT_DF="$T/stubs/df" AGENT_ADVERTISE_URL="http://192.168.1.60:9000" AGENT_SLEEP=0.01 \
  sh "$SCRIPT" --app http://192.168.1.50:8010 --code KITE-7M42 --repo "$T/repo" 2>&1); rc=$?
check "a re-run on an already paired machine continues with the stored token" \
  '[ "$rc" = 0 ] && printf "%s" "$out" | grep -q "keeping the worker token it already has"' "$out"
check "the re-run still ends ready" 'printf "%s" "$out" | grep -q "Worker ready"' "$out"

# ============================================================ 4. a wrong / used code stops, and stops early
new_state
repo
rm -f "$T/repo/worker/cuda/.env"
out=$(env PATH="$RUN_PATH" HOME="$T/home" TMPDIR="$T/tmp" FAKE_STATE="$T/state" \
  FAKE_CURL_LOG="$T/curl.log" FAKE_DOCKER_LOG="$T/docker.log" FAKE_PKG_LOG="$T/pkg.log" \
  FAKE_PAIR_STATUS=401 AGENT_DF="$T/stubs/df" AGENT_SLEEP=0.01 \
  sh "$SCRIPT" --app http://192.168.1.50:8010 --code WRNG-0000 --repo "$T/repo" 2>&1); rc=$?
check "a wrong code fails with one clear sentence" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "not valid"' "$out"
check "a wrong code writes no worker .env and starts nothing" \
  '[ ! -f "$T/repo/worker/cuda/.env" ] && ! has "$T/docker.log" "up -d"'

# ============================================================ 5. prerequisites are checked, not assumed
new_state
repo
RUN_PATH="$T/nodocker:$T/tools"
out=$(run_agent --code KITE-7M42 --repo "$T/repo"); rc=$?
check "no Docker: one sentence with the install command" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "Docker isn.t installed" && printf "%s" "$out" | grep -q "apt-get install -y docker.io"' "$out"
check "no Docker: it never claims the packages were installed" \
  '! printf "%s" "$out" | grep -q "Not installing system packages"'

RUN_PATH="$T/nogpu:$T/tools"
out=$(run_agent --code KITE-7M42 --repo "$T/repo"); rc=$?
check "no NVIDIA driver: one sentence saying so" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "No NVIDIA driver"' "$out"

RUN_PATH="$T/full:$T/tools"
out=$(env PATH="$RUN_PATH" HOME="$T/home" TMPDIR="$T/tmp" FAKE_STATE="$T/state" \
  FAKE_CURL_LOG="$T/curl.log" FAKE_DOCKER_LOG="$T/docker.log" FAKE_DRIVER=470.82.01 \
  AGENT_DF="$T/stubs/df" AGENT_SLEEP=0.01 \
  sh "$SCRIPT" --app http://192.168.1.50:8010 --code KITE-7M42 --repo "$T/repo" 2>&1); rc=$?
check "an old driver names the version and the floor" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "470.82.01" && printf "%s" "$out" | grep -q "525"' "$out"

new_state
BUSY_PORTS="9000"
out=$(env PATH="$RUN_PATH" HOME="$T/home" TMPDIR="$T/tmp" FAKE_STATE="$T/state" \
  FAKE_CURL_LOG="$T/curl.log" FAKE_DOCKER_LOG="$T/docker.log" FAKE_BUSY_PORTS="9000" \
  AGENT_DF="$T/stubs/df" AGENT_SLEEP=0.01 \
  sh "$SCRIPT" --app http://192.168.1.50:8010 --code KITE-7M42 --repo "$T/repo" 2>&1); rc=$?
check "a busy port names the port and the remedy" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "Port 9000 is already in use" && printf "%s" "$out" | grep -q -- "--port 9011"' "$out"
BUSY_PORTS=""

new_state
out=$(env PATH="$RUN_PATH" HOME="$T/home" TMPDIR="$T/tmp" FAKE_STATE="$T/state" \
  FAKE_CURL_LOG="$T/curl.log" FAKE_DOCKER_LOG="$T/docker.log" FAKE_FREE_KB=1048576 \
  AGENT_DF="$T/stubs/df" AGENT_SLEEP=0.01 \
  sh "$SCRIPT" --app http://192.168.1.50:8010 --code KITE-7M42 --repo "$T/repo" 2>&1); rc=$?
check "too little disk names the free space and the need" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "1 GB free" && printf "%s" "$out" | grep -q "6 GB"' "$out"

new_state
out=$(env PATH="$RUN_PATH" HOME="$T/home" TMPDIR="$T/tmp" FAKE_STATE="$T/state" \
  FAKE_CURL_LOG="$T/curl.log" FAKE_DOCKER_LOG="$T/docker.log" \
  AGENT_DF="$T/stubs/df" AGENT_SLEEP=0.01 \
  sh "$SCRIPT" --app http://192.168.1.50:8010 --code KITE-7M42 --repo "$T/elsewhere" 2>&1); rc=$?
check "no checkout: says so instead of failing halfway" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "No worker checkout found here"' "$out"

new_state
out=$(env PATH="$RUN_PATH" HOME="$T/home" TMPDIR="$T/tmp" FAKE_STATE="$T/state" \
  FAKE_CURL_LOG="$T/curl.log" FAKE_DOCKER_LOG="$T/docker.log" FAKE_COMPOSE_OK=0 \
  AGENT_DF="$T/stubs/df" AGENT_SLEEP=0.01 \
  sh "$SCRIPT" --app http://192.168.1.50:8010 --code KITE-7M42 --repo "$T/repo" 2>&1); rc=$?
check "--allow-packages off: the package command is printed, never run" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "Not installing system packages" && printf "%s" "$out" | grep -q "docker-compose-plugin" && [ ! -f "$T/pkg.log" ]' "$out"

new_state
PKG_CMD="$T/stubs/record-pkg"
out=$(env PATH="$RUN_PATH" HOME="$T/home" TMPDIR="$T/tmp" FAKE_STATE="$T/state" \
  FAKE_CURL_LOG="$T/curl.log" FAKE_DOCKER_LOG="$T/docker.log" FAKE_COMPOSE_OK=0 \
  FAKE_PKG_LOG="$T/pkg.log" AGENT_PKG_CMD="$PKG_CMD" AGENT_DF="$T/stubs/df" \
  AGENT_ADVERTISE_URL="http://192.168.1.60:9000" AGENT_SLEEP=0.01 \
  sh "$SCRIPT" --app http://192.168.1.50:8010 --code KITE-7M42 --repo "$T/repo" --allow-packages 2>&1); rc=$?
check "--allow-packages on: the package command runs once and the run finishes" \
  '[ "$rc" = 0 ] && has "$T/pkg.log" "docker-compose-plugin" && [ "$(grep -c docker-compose-plugin "$T/pkg.log")" = 1 ]' "$out"
PKG_CMD=""

# ============================================================ 6. macOS
new_state
out=$(env PATH="$RUN_PATH" HOME="$T/home" TMPDIR="$T/tmp" FAKE_STATE="$T/state" \
  FAKE_CURL_LOG="$T/curl.log" FAKE_DOCKER_LOG="$T/docker.log" FAKE_PY=3.8.10 \
  AGENT_UNAME_S=Darwin AGENT_DF="$T/stubs/df" AGENT_SLEEP=0.01 \
  sh "$SCRIPT" --app http://192.168.1.50:8010 --code KITE-7M42 --repo "$T/repo" 2>&1); rc=$?
check "a Mac with Python 3.8 is told to install 3.9+" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "3.8.10" && printf "%s" "$out" | grep -q "3.9"' "$out"

new_state
out=$(env PATH="$RUN_PATH" HOME="$T/home" TMPDIR="$T/tmp" FAKE_STATE="$T/state" \
  FAKE_CURL_LOG="$T/curl.log" FAKE_DOCKER_LOG="$T/docker.log" FAKE_PY=3.9.6 \
  AGENT_UNAME_S=Darwin AGENT_DF="$T/stubs/df" AGENT_SLEEP=0.01 \
  sh "$SCRIPT" --app http://192.168.1.50:8010 --code KITE-7M42 --repo "$T/repo" 2>&1); rc=$?
check "a Mac without the Python environment gets the two commands, not a silent pip run" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "python3 -m venv" && printf "%s" "$out" | grep -q "Not creating a Python environment"' "$out"
check "the Mac path states the honest CPU speed" 'printf "%s" "$out" | grep -q "1x realtime"' "$out"

# ============================================================ 7. --dry-run writes and starts nothing
new_state
repo
rm -f "$T/repo/worker/cuda/.env"
out=$(run_agent --code KITE-7M42 --repo "$T/repo" --dry-run); rc=$?
check "--dry-run completes and reports the same phases" '[ "$rc" = 0 ] && [ "$(phases)" = "$WANT_PHASES" ]' "$(phases)"
check "--dry-run writes no .env and starts no container" \
  '[ ! -f "$T/repo/worker/cuda/.env" ] && ! has "$T/docker.log" "up -d" && printf "%s" "$out" | grep -q "+ docker compose"'

# ============================================================ 8. --uninstall keeps the owner's data
new_state
repo
printf '# Written by the app'"'"'s worker agent (#50 S1) on 2026-10-28.\nWORKER_TOKEN=tok-abc123\n' \
  > "$T/repo/worker/cuda/.env"
out=$(run_agent --repo "$T/repo" --uninstall); rc=$?
check "--uninstall stops the worker and removes the .env it wrote" \
  '[ "$rc" = 0 ] && has "$T/docker.log" "compose -f $T/repo/worker/cuda/docker-compose.yaml down" && [ ! -f "$T/repo/worker/cuda/.env" ]' "$out"
check "--uninstall keeps the models and the job data" \
  '[ -f "$T/repo/worker/cuda/models/model.bin" ] && [ -f "$T/repo/worker/cuda/data/jobs.jsonl" ] && printf "%s" "$out" | grep -q "Kept the model cache"' "$out"
check "--uninstall without --code never pairs" '! has "$T/curl.log" "/api/worker/pair"'
check "--uninstall never claims to have changed anything else" 'printf "%s" "$out" | grep -q "Nothing else on this machine was changed"' "$out"

new_state
repo
out=$(run_agent --repo "$T/repo" --uninstall --purge); rc=$?
check "--uninstall --purge deletes the model cache only when asked" \
  '[ "$rc" = 0 ] && [ ! -d "$T/repo/worker/cuda/models" ] && printf "%s" "$out" | grep -q "Deleted the worker.s model cache"' "$out"

new_state
out=$(run_agent --repo "$T/nowhere" --uninstall); rc=$?
check "--uninstall with no checkout says there is nothing to do" \
  '[ "$rc" = 0 ] && printf "%s" "$out" | grep -q "nothing to remove"' "$out"

# ============================================================ 9. another worker already on this machine (C1)
new_state
repo
printf 'whisper-asr-api|0.0.0.0:9000->9000/tcp, [::]:9000->9000/tcp|whisper-asr-api\n' > "$T/ps.log"
PS_FILE="$T/ps.log"
out=$(run_agent --code KITE-7M42 --repo "$T/repo" --port 9011); rc=$?
PS_FILE=""
check "a worker already on 9000 is never replaced: --port 9011 is refused, naming both ports" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "already running" && printf "%s" "$out" | grep -q "9000" && printf "%s" "$out" | grep -q "9011"' "$out"
check "that refusal writes no .env and starts no container" \
  '[ ! -f "$T/repo/worker/cuda/.env" ] && ! has "$T/docker.log" "up -d"'

new_state
PS_FILE="$T/ps.log"
out=$(run_agent --code KITE-7M42 --repo "$T/repo" --port 9000); rc=$?
PS_FILE=""
check "the worker that is already here is updated in place on its own port" \
  '[ "$rc" = 0 ] && printf "%s" "$out" | grep -q "updated in place"' "$out"
check "the default port keeps the default container identity" \
  'has "$T/repo/worker/cuda/.env" "WORKER_NAME=whisper-asr-api" && has "$T/repo/worker/cuda/.env" "WORKER_PROJECT=whisper-asr-api"'

new_state
BUSY_PORTS="9000"
out=$(run_agent --code KITE-7M42 --repo "$T/repo" --port 9011); rc=$?
BUSY_PORTS=""
check "a non-default port gets its own container and compose project" \
  '[ "$rc" = 0 ] && has "$T/repo/worker/cuda/.env" "WORKER_NAME=whisper-asr-api-9011" && has "$T/repo/worker/cuda/.env" "WORKER_PROJECT=whisper-asr-9011"' \
  "$(cat "$T/repo/worker/cuda/.env" 2>/dev/null)"

# ============================================================ 10. an existing .env is never truncated (W1)
new_state
repo
printf 'WORKER_TOKEN=owner-token\nWORKER_PORT=9000\n' > "$T/repo/worker/cuda/.env"
out=$(run_agent --code KITE-7M42 --repo "$T/repo"); rc=$?
check "a .env the agent did not write is kept as .env.bak" \
  '[ "$rc" = 0 ] && [ -f "$T/repo/worker/cuda/.env.bak" ] && grep -q "owner-token" "$T/repo/worker/cuda/.env.bak" && printf "%s" "$out" | grep -q "as .env.bak"' "$out"
check "the issued token replaces it, and the old one is gone from .env" \
  'has "$T/repo/worker/cuda/.env" "WORKER_TOKEN=tok-abc123" && ! grep -q "owner-token" "$T/repo/worker/cuda/.env"'

# ============================================================ 11. the ready callback's longer budget (W2)
check "the ready callback allows 60 s: the app verifies the worker before answering" \
  'grep -q "^MAXTIME 60$" "$T/curl.log"' "$(grep -c "^MAXTIME 60$" "$T/curl.log" 2>/dev/null)"

# ============================================================ 12. a published image (#50 S3, --image)
new_state
repo
out=$(run_agent --code KITE-7M42 --repo "$T/repo" --image ghcr.io/example/whisper-asr-api:1.0.0); rc=$?
check "--image writes WORKER_IMAGE into the worker .env" \
  'has "$T/repo/worker/cuda/.env" "WORKER_IMAGE=ghcr.io/example/whisper-asr-api:1.0.0"' \
  "$(cat "$T/repo/worker/cuda/.env" 2>/dev/null)"
check "--image pulls the published image and starts it with --no-build" \
  '[ "$rc" = 0 ] && has "$T/docker.log" "compose -f $T/repo/worker/cuda/docker-compose.yaml pull whisper-asr-api" && has "$T/docker.log" "up -d --no-build"' \
  "$(cat "$T/docker.log" 2>/dev/null)"
check "--image never builds a local image" '! has "$T/docker.log" "build whisper-asr-api"' "$(cat "$T/docker.log")"
check "--image says the image is pulled, not built" 'printf "%s" "$out" | grep -q "pulled, not built here"' "$out"

# The same flag on a machine that has neither local image: pull works, nothing is built.
new_state
repo
NO_IMAGE=1
out=$(run_agent --code KITE-7M42 --repo "$T/repo" --image ghcr.io/example/whisper-asr-api:1.0.0); rc=$?
NO_IMAGE=0
check "a fresh machine with only --image finishes the install" '[ "$rc" = 0 ] && printf "%s" "$out" | grep -q "Worker ready"' "$out"

# Without --image nothing changes: the local default is used and nothing is pulled.
new_state
repo
out=$(run_agent --code KITE-7M42 --repo "$T/repo"); rc=$?
check "without --image no WORKER_IMAGE line is written" '! has "$T/repo/worker/cuda/.env" "WORKER_IMAGE"' \
  "$(cat "$T/repo/worker/cuda/.env" 2>/dev/null)"
check "without --image nothing is pulled and compose starts the local default without --no-build" \
  '[ "$rc" = 0 ] && ! has "$T/docker.log" "pull" && has "$T/docker.log" "up -d" && ! has "$T/docker.log" "--no-build"' \
  "$(cat "$T/docker.log" 2>/dev/null)"
check "without --image one line says a fresh machine can't build the local image" \
  'printf "%s" "$out" | grep -q "a fresh machine can.t build"' "$out"

# A fresh machine without --image is told what to do, and starts nothing.
new_state
repo
NO_IMAGE=1
out=$(run_agent --code KITE-7M42 --repo "$T/repo"); rc=$?
NO_IMAGE=0
check "no local image and no --image: pulls the published image" \
  '[ "$rc" = 0 ] && has "$T/docker.log" "pull whisper-asr-api" && has "$T/repo/worker/cuda/.env" "WORKER_IMAGE=mohamedelsiddig/whisper-asr-cuda-worker:latest"' "$out"
check "the published fallback never builds locally" '! has "$T/docker.log" " build" && has "$T/docker.log" "up -d --no-build"'

# WORKER_IMAGE is the env spelling of the same flag.
new_state
repo
out=$(env WORKER_IMAGE=ghcr.io/example/whisper-asr-api:2.0.0 PATH="$RUN_PATH" HOME="$T/home" TMPDIR="$T/tmp" \
  FAKE_STATE="$T/state" FAKE_CURL_LOG="$T/curl.log" FAKE_DOCKER_LOG="$T/docker.log" FAKE_PKG_LOG="$T/pkg.log" \
  AGENT_DF="$T/stubs/df" AGENT_ADVERTISE_URL="http://192.168.1.60:9000" AGENT_SLEEP=0.01 \
  sh "$SCRIPT" --app http://192.168.1.50:8010 --code KITE-7M42 --repo "$T/repo" 2>&1); rc=$?
check "WORKER_IMAGE in the environment works like --image" \
  '[ "$rc" = 0 ] && has "$T/repo/worker/cuda/.env" "WORKER_IMAGE=ghcr.io/example/whisper-asr-api:2.0.0"' \
  "$(cat "$T/repo/worker/cuda/.env" 2>/dev/null)"

# A stale checkout that does not read WORKER_IMAGE must not appear to accept --image.
new_state
repo
printf 'services:\n  whisper-asr-api:\n    image: whisper-asr-api:local\n' > "$T/repo/worker/cuda/docker-compose.yaml"
out=$(run_agent --code KITE-7M42 --repo "$T/repo" --image ghcr.io/example/whisper-asr-api:1.0.0); rc=$?
check "an old checkout refuses --image instead of starting the local image" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "too old for --image" && ! has "$T/docker.log" "pull"' "$out"

# A value that is not an image reference never reaches the .env or a compose command line.
new_state
repo
out=$(run_agent --code KITE-7M42 --repo "$T/repo" --image 'x;rm -rf /'); rc=$?
check "a bad --image is refused before anything is written" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "must be an image reference" && [ ! -f "$T/repo/worker/cuda/.env" ]' "$out"
check "the refusal never echoes the shell part back" '! printf "%s" "$out" | grep -q "rm -rf"'

# macOS runs the native worker: an image reference means nothing there.
new_state
out=$(env PATH="$RUN_PATH" HOME="$T/home" TMPDIR="$T/tmp" FAKE_STATE="$T/state" \
  FAKE_CURL_LOG="$T/curl.log" FAKE_DOCKER_LOG="$T/docker.log" FAKE_PY=3.9.6 \
  AGENT_UNAME_S=Darwin AGENT_DF="$T/stubs/df" AGENT_SLEEP=0.01 \
  sh "$SCRIPT" --app http://192.168.1.50:8010 --code KITE-7M42 --repo "$T/repo" \
    --image ghcr.io/example/whisper-asr-api:1.0.0 2>&1); rc=$?
check "on a Mac --image is reported as ignored, not silently used" \
  'printf "%s" "$out" | grep -q -- "--image is ignored on this Mac"' "$out"

# ============================================================ 13. --help works when piped (curl | sh)
out=$(cat "$SCRIPT" | sh -s -- --help 2>&1); rc=$?
check "--help works when the script arrives on stdin (curl | sh)" \
  '[ "$rc" = 0 ] && printf "%s" "$out" | grep -q "Flags:" && printf "%s" "$out" | grep -q -- "--allow-packages" && printf "%s" "$out" | grep -q -- "--image"' "$out"

# ============================================================ 14. #50 S5: the kernels' CUDA arch
# A machine with whisper-asr:cuda but no worker image builds one; the arch must come from the card, never a
# hard-coded 89 (the published image is the only Ada-only artefact and nothing is rebuilt here).
new_state
repo
NO_LOCAL=1
out=$(run_agent --code KITE-7M42 --repo "$T/repo"); rc=$?
NO_LOCAL=0
check "a local build carries the card's compute capability (8.6 -> 86) in the worker's .env" \
  '[ "$rc" = 0 ] && has "$T/docker.log" "build whisper-asr-api" && has "$T/repo/worker/cuda/.env" "CUDA_ARCHS=86"' \
  "$(cat "$T/repo/worker/cuda/.env" 2>/dev/null)"
check "the detected arch is reported to the console" \
  'printf "%s" "$out" | grep -q "CUDA arch: 86 (this card.s compute capability)"' "$out"

# --cuda-archs wins over the card (two kinds of card, or a driver that mis-reports).
new_state
repo
NO_LOCAL=1
out=$(run_agent --code KITE-7M42 --repo "$T/repo" --cuda-archs '89;86'); rc=$?
NO_LOCAL=0
check "--cuda-archs overrides the card and lands in the .env" \
  '[ "$rc" = 0 ] && has "$T/repo/worker/cuda/.env" "CUDA_ARCHS=89;86" && printf "%s" "$out" | grep -q "CUDA arch: 89;86"' \
  "$(cat "$T/repo/worker/cuda/.env" 2>/dev/null)"
out=$(run_agent --code KITE-7M42 --repo "$T/repo" --cuda-archs '89x'); rc=$?
check "a malformed --cuda-archs is refused, not passed to the build" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "digits and semicolons only"' "$out"
check "a refused --cuda-archs leaves no CUDA_ARCHS line behind" '! has "$T/repo/worker/cuda/.env" "CUDA_ARCHS=89x"'

# An old driver that cannot answer compute_cap keeps the Ada default and says so.
new_state
repo
NO_LOCAL=1
COMPUTE_CAP=""
out=$(run_agent --code KITE-7M42 --repo "$T/repo"); rc=$?
COMPUTE_CAP=8.6
NO_LOCAL=0
check "an unreadable compute capability falls back to 89 and says so" \
  '[ "$rc" = 0 ] && has "$T/repo/worker/cuda/.env" "CUDA_ARCHS=89" && printf "%s" "$out" | grep -q "could not be read"' "$out"

# A published image is sm_89 only: a non-Ada card is told the truth about what still works there.
new_state
repo
NO_IMAGE=1
out=$(run_agent --code KITE-7M42 --repo "$T/repo"); rc=$?
NO_IMAGE=0
check "a non-Ada card on the published image is told Built-in clean-up cannot load" \
  '[ "$rc" = 0 ] && printf "%s" "$out" | grep -q "published image has sm_89 kernels" && printf "%s" "$out" | grep -q "transcription works"' "$out"
check "the published image writes no CUDA_ARCHS line (nothing is built here)" \
  '! has "$T/repo/worker/cuda/.env" "CUDA_ARCHS"'
check "--help documents --cuda-archs" 'sh "$SCRIPT" --help 2>&1 | grep -q -- "--cuda-archs"'

# C1: the CUDA 12.4 build stage cannot compile every architecture — a Blackwell card must not turn a working
# Whisper-only install into a failing build.
new_state
repo
NO_LOCAL=1
COMPUTE_CAP="10.0"
out=$(run_agent --code KITE-7M42 --repo "$T/repo"); rc=$?
COMPUTE_CAP=8.6
NO_LOCAL=0
check "an architecture the CUDA 12.4 stage cannot build falls back to 89, not a broken build" \
  '[ "$rc" = 0 ] && has "$T/repo/worker/cuda/.env" "CUDA_ARCHS=89" && ! has "$T/repo/worker/cuda/.env" "CUDA_ARCHS=100"' \
  "$(cat "$T/repo/worker/cuda/.env" 2>/dev/null)"
check "the unbuildable card is told why clean-up cannot load" \
  'printf "%s" "$out" | grep -q "cannot compile for" && printf "%s" "$out" | grep -q "transcription still works"' "$out"
out=$(run_agent --code KITE-7M42 --repo "$T/repo" --cuda-archs 100); rc=$?
check "an explicitly unbuildable --cuda-archs is refused, naming what works" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "cannot be built by this image.s CUDA 12.4 stage"' "$out"
check "an assistant's ambient CUDA_ARCHS is not used (only the card or --cuda-archs)" '! has "$T/repo/worker/cuda/.env" "CUDA_ARCHS=100"'


echo ""
echo "agent install: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
