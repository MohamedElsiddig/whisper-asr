#!/bin/sh
# Tests for worker/agent/install.sh (#50 S1, remote worker setup).
#
# Nothing here touches a real machine: `docker`, `curl`, `nvidia-smi`, `python3`, `df` and the package command
# are stubs on a controlled PATH, the "checkout" is a scratch folder and HOME/TMPDIR are inside the scratch dir.
# That makes every phase (checking → installing → starting → registering → downloading → testing → ready), the
# wrong-code path and `--allow-packages` off/on testable without a second machine.
# The macOS cases (S1-S3) use the same idea: stubs for curl, lsof, ps, launchctl, plutil, route, ipconfig, dscacheutil
# and socketfilterfw on a PATH of their own, a scratch HOME, and the REAL worker/paired_tokens.py (run through the
# python3 stub) so the tokens file the agent writes is the real one. `shasum` is linked in as well as `sha256sum`
# because install.sh prefers shasum on a Mac.
#   sh worker/test_agent_install.sh
set -u
DIR=$(cd "$(dirname "$0")" && pwd)
SCRIPT="$DIR/agent/install.sh"
T=$(mktemp -d "${TMPDIR:-/tmp}/agent-install.XXXXXX")
PASS=0
FAIL=0
REAL_PY=$(command -v python3)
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
for t in sh sed awk tr grep head tail cut mkdir rm mv cp cat mktemp date sleep hostname kill uname dirname chmod ls nohup wc tar gzip od id sha256sum shasum rmdir; do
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
    -D) dump=$2; shift 2 ;;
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
          if [ "${FAKE_UNVERIFIED:-0}" = 1 ]; then
            printf '{"verified":false,"phase":"starting"}' > "${out:-/dev/null}"
          else
            printf '{"verified":true,"phase":"starting"}' > "${out:-/dev/null}"
          fi
        fi ;;
      *)
        if [ "${FAKE_PAIR_STATUS:-200}" != 200 ]; then
          status=${FAKE_PAIR_STATUS:-200}
          printf '{"error":"%s"}' "${FAKE_PAIR_ERROR:-that pairing code is not valid}" > "${out:-/dev/null}"
        else
          : > "${FAKE_STATE:-/dev/null}/token_issued"
          printf '{"token":"tok-abc123-0123456789abcdefghij","phase":"installing","poll_after_s":5}' > "${out:-/dev/null}"
        fi ;;
    esac ;;
  */api/worker/bundle.tar.gz)
    # the app's worker bundle: FAKE_BUNDLE is the tarball, FAKE_BUNDLE_STATUS the answer, FAKE_BUNDLE_SHA a wrong hash
    status=${FAKE_BUNDLE_STATUS:-200}
    case "$hdrs" in *X-Worker-Token*) ;; *) status=401 ;; esac
    if [ "$status" = 200 ]; then
      cp "$FAKE_BUNDLE" "$out"
      sum=${FAKE_BUNDLE_SHA:-$(sha256sum "$FAKE_BUNDLE" | cut -d' ' -f1)}
      printf 'HTTP/1.1 200 OK\r\nX-Bundle-Sha256: %s\r\n\r\n' "$sum" > "$dump"
    else
      printf '{"error":"no"}' > "$out"
    fi ;;
  http://127.0.0.1:9011/health)
    # the worker THIS agent installed (its own loopback port): FAKE_NATIVE_B=worker
    case "${FAKE_MAC:-0}${FAKE_NATIVE_B:-}" in
      0*) printf '{"status":"ok","download":{"status":"done"},"models":[{"id":"large-v3-turbo","present":true}]}' > "${out:-/dev/null}" ;;
      1worker) status=401; printf '{"error": "missing or invalid X-Worker-Token"}' > "${out:-/dev/null}" ;;
      1other) status=401; printf '{"error": "nope"}' > "${out:-/dev/null}" ;;
      *) status=000 ;;
    esac ;;
  http://127.0.0.1:9001/health)
    # this Mac's own worker: FAKE_NATIVE=worker answers like worker.py without a token; other = a stranger; unset = nothing
    case "${FAKE_NATIVE:-}" in
      worker) status=401; printf '{"error": "missing or invalid X-Worker-Token"}' > "${out:-/dev/null}" ;;
      other) status=401; printf '{"error": "nope"}' > "${out:-/dev/null}" ;;
      http) status=200; printf '{}' > "${out:-/dev/null}" ;;
      *) status=000 ;;
    esac ;;
  http://127.0.0.1:9002/health)
    # the paired listener exists iff the tokens file has an entry (what the real worker does within 5 s);
    # FAKE_LAN_NEVER=1: it never opens (an old worker that still runs old code)
    if [ "${FAKE_LAN_NEVER:-0}" = 1 ] || ! grep -q sha256 "${FAKE_PAIRED_FILE:-/nonexistent}" 2>/dev/null; then
      status=000
    else
      tok=$(printf '%s' "$hdrs" | sed -n 's/.*X-Worker-Token: \([^;]*\);.*/\1/p')
      if [ -z "$tok" ]; then
        status=401; printf '{"error": "missing or invalid X-Worker-Token"}' > "${out:-/dev/null}"
      elif "$REAL_PY" -I -c 'import hashlib,sys; sys.exit(0 if hashlib.sha256(sys.argv[1].encode()).hexdigest() in open(sys.argv[2]).read() else 1)' "$tok" "$FAKE_PAIRED_FILE"; then
        printf '{"status":"ok","scope":"paired","download":{"status":"done"},"models":[{"id":"large-v3-turbo","present":true}]}' > "${out:-/dev/null}"
      else
        status=401; printf '{"error": "missing or invalid X-Worker-Token"}' > "${out:-/dev/null}"
      fi
    fi ;;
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
case "$*" in
  *paired_tokens.py*) printf '%s\n' "$*" >> "${FAKE_PY_LOG:-/dev/null}"; exec "$REAL_PY" "$@" ;;
  *platform.machine*) echo "${FAKE_PY_ARCH:-arm64}" ;;
  *) echo "${FAKE_PY:-3.11.9}" ;;
esac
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

# ============================================================ 6. macOS (S1: the right message per CPU; S2: pairing)
# mac_agent: run the agent as a Mac. Extra env goes first (VAR=value ...), then the agent's own command.
mac_agent() {
  env FAKE_MAC=1 PATH="$MAC_PATH:$RUN_PATH" HOME="${MAC_HOME:-$T/home}" TMPDIR="$T/tmp" FAKE_STATE="$T/state" REAL_PY="$REAL_PY" \
    FAKE_CURL_LOG="$T/curl.log" FAKE_DOCKER_LOG="$T/docker.log" FAKE_PY_LOG="$T/py.log" \
    FAKE_BUSY_PORTS="${BUSY_PORTS:-}" FAKE_PAIRED_FILE="$T/wdata/paired-apps.json" \
    FAKE_BUNDLE="$T/bundle.tgz" FAKE_SETUP_LOG="$T/setup.log" AGENT_LAUNCHCTL="$T/macstubs/launchctl" \
    AGENT_UNAME_S=Darwin AGENT_UNAME_M="${MAC_M:-arm64}" AGENT_CPU_BRAND="Apple M2 Pro" \
    AGENT_WORKER_DATA_DIR="$T/wdata" AGENT_HOME_LAUNCHAGENTS="$T/agents" \
    AGENT_DF="$T/stubs/df" AGENT_SLEEP=0.01 AGENT_HEALTH_TRIES=5 AGENT_DOWNLOAD_TRIES=5 AGENT_PAIR_TRIES=4 \
    "$@" 2>&1
}
MAC_PATH="$T/macstubs"
mkdir -p "$T/macstubs" "$T/wdata"
MAC_RUN="sh $SCRIPT --app http://192.168.1.50:8010 --code KITE-7M42"
cat > "$T/macstubs/lsof" <<EOS
#!/bin/sh
case "\$*" in
  *-iTCP:*) echo 4242 ;;
  *-d\ cwd*) printf 'p4242\nfcwd\nn%s\n' "\${FAKE_LSOF_CWD:-$T/repo}" ;;
esac
EOS
cat > "$T/macstubs/ps" <<'EOS'
#!/bin/sh
echo "/Users/you/repo/.worker-env/bin/python worker/worker.py"
EOS
chmod +x "$T/macstubs/lsof" "$T/macstubs/ps"
# a checkout of the Mac app: a Makefile, setup.sh, a worker that can pair, and the owner's own .env (never touched)
mac_repo() {
  repo
  mkdir -p "$T/repo/worker"
  : > "$T/repo/Makefile"
  : > "$T/repo/worker/setup.sh"
  printf 'PAIRED_TOKENS_VERSION = 1\n' > "$T/repo/worker/worker.py"
  cp "$DIR/paired_tokens.py" "$T/repo/worker/paired_tokens.py"
  printf 'WORKER_TOKEN=OWNER-SECRET-0123456789\nWORKER_PORT=9001\n' > "$T/repo/.env"
  rm -rf "$T/wdata"
  mkdir -p "$T/wdata"
}
paired_entries() { "$REAL_PY" -I -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["apps"]))' "$T/wdata/paired-apps.json" 2>/dev/null || echo 0; }

# --- S1: CPU kinds and Python (no worker running, no checkout: the standalone branch) ---
mac_repo
rm -rf "$T/repo"
new_state
out=$(mac_agent FAKE_PY=3.8.10 $MAC_RUN); rc=$?
check "a Mac with Python 3.8 is told to install 3.10+" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "3.8.10" && printf "%s" "$out" | grep -q "3.10"' "$out"
new_state
out=$(mac_agent FAKE_PY=3.9.6 $MAC_RUN); rc=$?
check "Python 3.9 (macOS's own) is refused when MLX has to run: it needs 3.10" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "3.9.6" && printf "%s" "$out" | grep -q "3.10 or newer"' "$out"
new_state
out=$(mac_agent FAKE_PY_ARCH=x86_64 $MAC_RUN); rc=$?
check "an Intel (Rosetta) Python on an arm64 Mac is refused when MLX has to run, naming arm64" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "arm64" && printf "%s" "$out" | grep -q "Rosetta"' "$out"
check "an Apple Silicon Mac is told it runs on its GPU (MLX)" \
  'printf "%s" "$out" | grep -q "runs the worker on its GPU (Apple Silicon, MLX)"' "$out"
check "the Mac path never claims a CPU / 1x realtime worker" '! printf "%s" "$out" | grep -qi "1x realtime"' "$out"
check "the machine line reports the chip (Metal), not an empty GPU" 'has "$T/curl.log" "Apple M2 Pro (Metal)"'
MAC_M=x86_64
new_state
out=$(mac_agent AGENT_SYSCTL_ARM64=1 $MAC_RUN); rc=$?
check "a Rosetta shell on Apple Silicon (uname x86_64, sysctl arm64=1) is treated as Apple Silicon" \
  'printf "%s" "$out" | grep -q "runs the worker on its GPU"' "$out"
new_state
out=$(mac_agent AGENT_SYSCTL_ARM64=0 $MAC_RUN); rc=$?
MAC_M=arm64
check "an Intel Mac gets one clear sentence and a failed report" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "Intel Macs can.t run the MLX worker" && ! printf "%s" "$out" | grep -qi "realtime" && has "$T/curl.log" "\"phase\":\"failed\""' "$out"
check "an Intel Mac's run starts and pairs nothing" '[ "$(paired_entries)" = 0 ] && ! has "$T/docker.log" "up -d"'

new_state
out=$(mac_agent $MAC_RUN --port 9000); rc=$?
check "--port 9000 (the app's own port) is refused on a Mac" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "app.s own port"' "$out"
out=$(mac_agent $MAC_RUN --port 9001); rc=$?
check "--port 9001 (the Mac worker's own port) is refused too" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "own loopback port"' "$out"

# --- S3: the bundle (a Mac with no worker and no checkout) ---
make_bundle() {  # out.tgz [version-word]: the files the app would serve, with a recorder for setup.sh
  b="$T/bundle-src"
  rm -rf "$b"
  mkdir -p "$b/worker/cuda"
  printf 'PAIRED_TOKENS_VERSION = 1\n# %s\n' "${2:-v1}" > "$b/worker/worker.py"
  cp "$DIR/paired_tokens.py" "$b/worker/paired_tokens.py"
  : > "$b/worker/cuda/idletimers.py"
  : > "$b/worker/parakeet-requirements.txt"
  printf '#!/bin/sh\nexit 0\n' > "$b/worker/supervisor.sh"
  printf '#!/bin/sh\nexit 0\n' > "$b/worker/run-worker.sh"
  cat > "$b/worker/setup.sh" <<'EOS'
#!/bin/sh
printf 'SETUP WORKER_ENV_DIR=%s ENV_FILE=%s UNAME_M=%s INTERACTIVE=%s ARGS=%s\n' "$WORKER_ENV_DIR" "$ENV_FILE" "$SETUP_UNAME_M" "$SETUP_INTERACTIVE" "$*" >> "$FAKE_SETUP_LOG"
mkdir -p "$WORKER_ENV_DIR/bin"
printf '#!/bin/sh\nexit 0\n' > "$WORKER_ENV_DIR/bin/python"
chmod +x "$WORKER_ENV_DIR/bin/python"
EOS
  chmod +x "$b"/worker/*.sh
  printf '%s' "${2:-v1}" | sha256sum | cut -d' ' -f1 > "$b/BUNDLE_VERSION"
  tar -czf "$1" -C "$b" BUNDLE_VERSION worker
}
bad_bundle() {  # out.tgz kind: a tarball an attacker (or a bug) could serve
  "$REAL_PY" -I - "$1" "$2" <<'EOS'
import io, sys, tarfile
out, kind = sys.argv[1:3]
with tarfile.open(out, "w:gz") as tar:
    for name, data in (("BUNDLE_VERSION", b"ab\n"), ("worker/worker.py", b"x"), ("worker/paired_tokens.py", b"x")):
        info = tarfile.TarInfo(name); info.size = len(data); tar.addfile(info, io.BytesIO(data))
    if kind == "dotdot":
        info = tarfile.TarInfo("../evil"); info.size = 1; tar.addfile(info, io.BytesIO(b"x"))
    elif kind == "absolute":
        info = tarfile.TarInfo("/tmp/evil"); info.size = 1; tar.addfile(info, io.BytesIO(b"x"))
    elif kind == "symlink":
        info = tarfile.TarInfo("worker/link"); info.type = tarfile.SYMTYPE; info.linkname = "/etc/passwd"; tar.addfile(info)
EOS
}
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >> "%s"\n' "$T/launchctl.log" > "$T/macstubs/launchctl"
chmod +x "$T/macstubs/launchctl"
bundle_home() { echo "$T/home/.whisper-asr"; }
# every bundle run: nothing on 9001, no checkout; the tokens file lives in the bundle's own data folder
bundle_agent() {
  mac_agent AGENT_WORKER_DATA_DIR= FAKE_PAIRED_FILE="$T/home/.whisper-asr/data/paired-apps.json" \
    AGENT_ADVERTISE_URL=http://192.168.1.60:9002 "$@"
}
bundle_entries() { "$REAL_PY" -I -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["apps"]))' "$T/home/.whisper-asr/data/paired-apps.json" 2>/dev/null || echo 0; }
fresh_home() { rm -rf "$T/home/.whisper-asr" "$T/home/Library" "$T/agents"; : > "$T/launchctl.log"; : > "$T/setup.log"; }

make_bundle "$T/bundle.tgz" v1
fresh_home
new_state
out=$(bundle_agent $MAC_RUN); rc=$?
check "no worker, no checkout, no --allow-packages: the files are installed, the commands are printed, nothing is started" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "Not creating a Python environment" && printf "%s" "$out" | grep -q "worker/setup.sh setup" && [ -f "$T/home/.whisper-asr/worker/worker.py" ] && [ ! -s "$T/launchctl.log" ] && [ ! -s "$T/setup.log" ] && [ "$(bundle_entries)" = 0 ]' "$out"
check "the bundle was fetched with the issued token" 'has "$T/curl.log" "/api/worker/bundle.tar.gz|X-Worker-Token: tok-abc123"'
check "the .env is mode 600 and holds a local token that is not the issued one" \
  '[ "$(ls -l "$T/home/.whisper-asr/.env" | cut -c1-10)" = "-rw-------" ] && has "$T/home/.whisper-asr/.env" "^WORKER_TOKEN=[0-9a-f]\{48\}$" && ! has "$T/home/.whisper-asr/.env" "tok-abc123" && has "$T/home/.whisper-asr/.env" "WORKER_HOST=127.0.0.1" && has "$T/home/.whisper-asr/.env" "WORKER_PORT=9011"'
check "the ownership marker is written" '[ -f "$T/home/.whisper-asr/.agent-installed" ] && [ -f "$T/home/.whisper-asr/BUNDLE_VERSION" ]'
check "the scripts are executable" '[ -x "$T/home/.whisper-asr/worker/run-worker.sh" ] && [ -x "$T/home/.whisper-asr/worker/supervisor.sh" ]'

fresh_home
new_state
: > "$T/py.log"
out=$(bundle_agent $MAC_RUN --allow-packages); rc=$?
check "--allow-packages: the bundle worker is installed, started under launchd and paired" \
  '[ "$rc" = 0 ] && printf "%s" "$out" | grep -q "Worker ready: http://192.168.1.60:9002" && printf "%s" "$out" | grep -q "starts at every login"' "$out"
check "the bundle run reports the six steps in order, then ready" '[ "$(phases)" = "$WANT_PHASES" ]' "$(phases)"
check "setup.sh runs once with its own env dir and .env, as arm64, never interactive" \
  '[ "$(grep -c SETUP "$T/setup.log")" = 1 ] && has "$T/setup.log" "WORKER_ENV_DIR=$T/home/.whisper-asr/.worker-env ENV_FILE=$T/home/.whisper-asr/.env UNAME_M=arm64 INTERACTIVE=0 ARGS=setup"' "$(cat "$T/setup.log")"
check "the LaunchAgent is written with the label, the run script and NO token" \
  'has "$T/agents/local.whisper-asr.worker.plist" "<string>local.whisper-asr.worker</string>" && has "$T/agents/local.whisper-asr.worker.plist" "$T/home/.whisper-asr/worker/run-worker.sh" && has "$T/agents/local.whisper-asr.worker.plist" "<key>KeepAlive</key><true/>" && ! has "$T/agents/local.whisper-asr.worker.plist" "WORKER_TOKEN" && ! has "$T/agents/local.whisper-asr.worker.plist" "tok-abc123" && ! grep -q "$(sed -n s/^WORKER_TOKEN=//p "$T/home/.whisper-asr/.env")" "$T/agents/local.whisper-asr.worker.plist"'
check "launchd: the old agent is booted out, the new one is bootstrapped into the user's gui domain" \
  'has "$T/launchctl.log" "^bootout gui/[0-9]*/local.whisper-asr.worker$" && has "$T/launchctl.log" "^bootstrap gui/[0-9]* $T/agents/local.whisper-asr.worker.plist$"' "$(cat "$T/launchctl.log")"
check "one paired entry, locked to the app, in the bundle's own data folder; the issued token is not on disk" \
  '[ "$(bundle_entries)" = 1 ] && has "$T/home/.whisper-asr/data/paired-apps.json" "192.168.1.50\"" && ! has "$T/home/.whisper-asr/data/paired-apps.json" "tok-abc123" && ! grep -rq "tok-abc123" "$T/home/.whisper-asr" "$T/agents"'
check "the issued token never appeared in argv" '! has "$T/py.log" "tok-abc123" && ! printf "%s" "$out" | grep -q "tok-abc123"'
check "the bundle run never probes the Mac app's port 9000" '! has "$T/curl.log" "127.0.0.1:9000"'

# a re-run on that Mac is the pair path (the worker answers on 9001): same version = no restart, still one entry
new_state
out=$(bundle_agent FAKE_NATIVE_B=worker FAKE_LSOF_CWD="$T/home/.whisper-asr" $MAC_RUN); rc=$?
check "a re-run finds the worker this agent installed, finds its files up to date, and does not restart it" \
  '[ "$rc" = 0 ] && printf "%s" "$out" | grep -q "up to date" && ! has "$T/launchctl.log" "kickstart" && [ "$(bundle_entries)" = 1 ]' "$out"
make_bundle "$T/bundle.tgz" v2
tok_before=$(sed -n 's/^WORKER_TOKEN=//p' "$T/home/.whisper-asr/.env")
new_state
out=$(bundle_agent FAKE_NATIVE_B=worker FAKE_LSOF_CWD="$T/home/.whisper-asr" $MAC_RUN); rc=$?
check "newer files from the app replace the old ones, restart the agent once, and keep .env and the environment" \
  '[ "$rc" = 0 ] && has "$T/home/.whisper-asr/worker/worker.py" "# v2" && has "$T/launchctl.log" "^kickstart -k gui/[0-9]*/local.whisper-asr.worker$" && [ "$(sed -n "s/^WORKER_TOKEN=//p" "$T/home/.whisper-asr/.env")" = "$tok_before" ] && [ -x "$T/home/.whisper-asr/.worker-env/bin/python" ] && [ "$(bundle_entries)" = 1 ]' "$out"
make_bundle "$T/bundle.tgz" v1

# a second app on the same bundle worker, then removing them one by one
new_state
bundle_agent FAKE_NATIVE_B=worker FAKE_LSOF_CWD="$T/home/.whisper-asr" sh "$SCRIPT" --app http://192.168.1.77:8010 --code KITE-3333 >/dev/null
check "a second app is paired next to the first on the bundle worker" '[ "$(bundle_entries)" = 2 ]'
: > "$T/launchctl.log"
out=$(bundle_agent sh "$SCRIPT" --uninstall --app http://192.168.1.77:8010); rc=$?
check "--uninstall --app with another app still paired removes only that entry and keeps the worker running" \
  '[ "$rc" = 0 ] && [ "$(bundle_entries)" = 1 ] && [ -f "$T/home/.whisper-asr/worker/worker.py" ] && ! has "$T/launchctl.log" "bootout" && printf "%s" "$out" | grep -q "still paired"' "$out"
out=$(bundle_agent sh "$SCRIPT" --uninstall); rc=$?
check "--uninstall without --app removes nothing" '[ "$rc" = 0 ] && [ "$(bundle_entries)" = 1 ] && printf "%s" "$out" | grep -q "Nothing was removed"' "$out"
out=$(bundle_agent sh "$SCRIPT" --uninstall --app http://192.168.1.50:8010); rc=$?
check "the last app removed: the agent is booted out, its plist and the files are gone, the environment is kept" \
  '[ "$rc" = 0 ] && has "$T/launchctl.log" "^bootout gui/[0-9]*/local.whisper-asr.worker$" && [ ! -f "$T/agents/local.whisper-asr.worker.plist" ] && [ ! -d "$T/home/.whisper-asr/worker" ] && [ ! -f "$T/home/.whisper-asr/.env" ] && [ ! -f "$T/home/.whisper-asr/.agent-installed" ] && [ -x "$T/home/.whisper-asr/.worker-env/bin/python" ]' "$out"
out=$(bundle_agent sh "$SCRIPT" --uninstall --app http://192.168.1.50:8010 --purge); rc=$?
check "an uninstall of a worker that is already gone is a no-op that touches nothing else" \
  '[ "$rc" = 0 ] && [ -x "$T/home/.whisper-asr/.worker-env/bin/python" ] && ! has "$T/launchctl.log" "bootout gui/0000"' "$out"
fresh_home
new_state
bundle_agent $MAC_RUN --allow-packages >/dev/null
out=$(bundle_agent sh "$SCRIPT" --uninstall --app http://192.168.1.50:8010 --purge); rc=$?
check "--purge also deletes the Python environment and the data folder" \
  '[ "$rc" = 0 ] && [ ! -d "$T/home/.whisper-asr" ]' "$out"

# W2: the bundle worker has its own loopback port (9011); the owner's 9001 is never taken
check "the bundle worker's .env names its own loopback port 9011, never the owner's 9001" \
  '! has "$T/home/.whisper-asr/.env" "WORKER_PORT=9001"' ""
fresh_home
new_state
out=$(bundle_agent FAKE_NATIVE_B=other $MAC_RUN --allow-packages); rc=$?
check "something else on 9011 stops the bundle install" '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "9011" && [ ! -d "$T/home/.whisper-asr" ]' "$out"
out=$(bundle_agent $MAC_RUN --port 9011 --allow-packages); rc=$?
check "--port 9011 (the bundle worker's loopback port) is refused" '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "loopback port"' "$out"
# a checkout lying around (worker stopped): pair with it, do not install a second worker
for where in Documents/proj-a projects-elsewhere; do
  fresh_home
  rm -rf "$T/home/Documents" "$T/home/projects-elsewhere"
  mkdir -p "$T/home/$where/worker"
  case "$where" in
    Documents/*) : > "$T/home/$where/Makefile"; : > "$T/home/$where/worker/setup.sh"; : > "$T/home/$where/worker/worker.py" ;;
    *) printf 'WORKER_TOKEN=abcdefabcdefabcdef\n' > "$T/home/$where/.env"; : > "$T/home/$where/worker/worker.py" ;;
  esac
  new_state
  out=$(bundle_agent $MAC_RUN --allow-packages); rc=$?
  check "a checkout in ~/$where (worker stopped): refused, told to start and pair it, nothing installed" \
    '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "Found a Whisper ASR checkout at" && printf "%s" "$out" | grep -q "make worker-start" && [ ! -d "$T/home/.whisper-asr" ]' "$out"
  rm -rf "$T/home/Documents" "$T/home/projects-elsewhere"
done

# W1: a home folder with a space (the .env is never sourced) and the REAL run-worker.sh
fresh_home
MAC_HOME="$T/home with space"
rm -rf "$MAC_HOME"
mkdir -p "$MAC_HOME"
new_state
out=$(mac_agent AGENT_WORKER_DATA_DIR= FAKE_PAIRED_FILE="$MAC_HOME/.whisper-asr/data/paired-apps.json" \
  AGENT_HOME_LAUNCHAGENTS="$MAC_HOME/agents" AGENT_ADVERTISE_URL=http://192.168.1.60:9002 $MAC_RUN --allow-packages); rc=$?
check "a home folder with a space installs, pairs and is ready" '[ "$rc" = 0 ] && printf "%s" "$out" | grep -q "Worker ready"' "$out"
check "the tokens file went to the data folder under that home" '[ -f "$MAC_HOME/.whisper-asr/data/paired-apps.json" ]'
cp "$DIR/run-worker.sh" "$MAC_HOME/.whisper-asr/worker/run-worker.sh"
cat > "$MAC_HOME/.whisper-asr/worker/supervisor.sh" <<'EOS'
#!/bin/sh
printf 'PY=%s|W=%s|TOKEN=%s|PORT=%s|HOST=%s|DATA=%s\n' "$1" "$2" "$WORKER_TOKEN" "$WORKER_PORT" "$WORKER_HOST" "$WORKER_DATA_DIR" > "$FAKE_SUP_LOG"
EOS
FAKE_SUP_LOG="$T/sup.log" sh "$MAC_HOME/.whisper-asr/worker/run-worker.sh"
check "run-worker.sh reads a .env whose paths hold a space and hands the worker the right variables" \
  'has "$T/sup.log" "DATA=$MAC_HOME/.whisper-asr/data|" || has "$T/sup.log" "DATA=$MAC_HOME/.whisper-asr/data$"' "$(cat "$T/sup.log")"
check "…the python is the bundle's own, the port is 9011, the host is loopback, the token is the local one" \
  'has "$T/sup.log" "PY=$MAC_HOME/.whisper-asr/.worker-env/bin/python" && has "$T/sup.log" "PORT=9011" && has "$T/sup.log" "HOST=127.0.0.1" && has "$T/sup.log" "TOKEN=[0-9a-f]\{48\}"' "$(cat "$T/sup.log")"
rm -rf "$MAC_HOME"
MAC_HOME=""
fresh_home

# W3: verified:false on a Mac says the pairing is locked, and --allow-from adds addresses
fresh_home
new_state
out=$(bundle_agent FAKE_UNVERIFIED=1 $MAC_RUN --allow-packages --allow-from 10.0.0.9,10.0.0.10); rc=$?
check "an app that can't reach the Mac: the message names the locked address and --allow-from" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "locked to 192.168.1.50,10.0.0.9,10.0.0.10" && printf "%s" "$out" | grep -q -- "--allow-from <that address>"' "$out"
check "…and the failed run's pairing is rolled back" '[ "$(bundle_entries)" = 0 ]'
fresh_home
new_state
out=$(bundle_agent $MAC_RUN --allow-packages --allow-from 10.0.0.9,10.0.0.10); rc=$?
check "--allow-from adds the extra addresses to the entry next to the app's own" \
  '[ "$rc" = 0 ] && has "$T/home/.whisper-asr/data/paired-apps.json" "192.168.1.50\"" && has "$T/home/.whisper-asr/data/paired-apps.json" "10.0.0.9\"" && has "$T/home/.whisper-asr/data/paired-apps.json" "10.0.0.10\""' "$out"
out=$(sh "$SCRIPT" --app http://192.168.1.50:8010 --code X --allow-from 'a;b' 2>&1); rc=$?
check "a malformed --allow-from is refused" '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "IPv4 addresses"' "$out"

# W4: --uninstall --app for an app that is not paired removes nothing, even when nobody else is paired
: > "$T/launchctl.log"
out=$(bundle_agent sh "$SCRIPT" --uninstall --app http://192.168.1.99:8010); rc=$?
check "uninstalling an app that wasn't paired keeps the worker (nothing removed)" \
  '[ "$rc" = 0 ] && printf "%s" "$out" | grep -q "Nothing was removed" && [ -d "$T/home/.whisper-asr/worker" ] && [ -f "$T/agents/local.whisper-asr.worker.plist" ] && ! has "$T/launchctl.log" "bootout"' "$out"
fresh_home

# a bundle the agent must refuse
for kind in dotdot absolute symlink; do
  fresh_home
  new_state
  bad_bundle "$T/bad.tgz" "$kind"
  out=$(bundle_agent FAKE_BUNDLE="$T/bad.tgz" $MAC_RUN --allow-packages); rc=$?
  check "a bundle with a $kind member is refused before anything is installed" \
    '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "nothing was installed" && [ ! -d "$T/home/.whisper-asr" ] && [ ! -s "$T/launchctl.log" ]' "$out"
done
fresh_home
new_state
out=$(bundle_agent FAKE_BUNDLE_SHA=0000 $MAC_RUN --allow-packages); rc=$?
check "a bundle whose hash doesn't match its header is refused" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "checksum mismatch" && [ ! -d "$T/home/.whisper-asr" ]' "$out"
for code in 401 503; do
  fresh_home
  new_state
  out=$(bundle_agent FAKE_BUNDLE_STATUS=$code $MAC_RUN --allow-packages); rc=$?
  check "the app answering $code for the bundle stops the run with one sentence, nothing installed" \
    '[ "$rc" != 0 ] && [ ! -d "$T/home/.whisper-asr" ] && has "$T/curl.log" "\"phase\":\"failed\""' "$out"
done
fresh_home
mkdir -p "$T/home/.whisper-asr"
: > "$T/home/.whisper-asr/something-of-the-owners"
new_state
out=$(bundle_agent $MAC_RUN --allow-packages); rc=$?
check "a ~/.whisper-asr this agent did not create is never written into" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "wasn.t created by this installer" && [ ! -d "$T/home/.whisper-asr/worker" ]' "$out"
fresh_home
new_state
out=$(bundle_agent $MAC_RUN --allow-packages --dry-run); rc=$?
check "--dry-run on a bundle Mac writes no files, no plist, and starts nothing" \
  '[ ! -d "$T/home/.whisper-asr/worker" ] && [ ! -f "$T/agents/local.whisper-asr.worker.plist" ] && [ ! -s "$T/launchctl.log" ] && [ ! -s "$T/setup.log" ]' "$out"
fresh_home

# --- S2: the worker is stopped but a checkout is there: tell, don't start ---
mac_repo
new_state
out=$(mac_agent $MAC_RUN --repo "$T/repo"); rc=$?
check "a stopped Mac worker with a checkout: told to run make worker-start, nothing started" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "make worker-start in $T/repo" && [ "$(paired_entries)" = 0 ] && ! has "$T/docker.log" "up -d"' "$out"
# the checkout is found from the helper's LaunchAgent when the command runs from somewhere else
mkdir -p "$T/agents" "$T/elsewhere"
: > "$T/agents/local.whisper-asr.helper.plist"
cat > "$T/macstubs/plutil" <<EOS
#!/bin/sh
echo "$T/repo"
EOS
chmod +x "$T/macstubs/plutil"
new_state
out=$(cd "$T/elsewhere" && mac_agent $MAC_RUN); rc=$?
check "the checkout is found from the helper's LaunchAgent, not only from \$PWD" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "make worker-start in $T/repo"' "$out"
rm -f "$T/macstubs/plutil" "$T/agents/local.whisper-asr.helper.plist"

# --- S2: pair mode ---
mac_repo
env_sum=$(cksum < "$T/repo/.env")
new_state
: > "$T/py.log"
out=$(mac_agent FAKE_NATIVE=worker AGENT_ADVERTISE_URL=http://192.168.1.60:9002 $MAC_RUN); rc=$?
check "pair mode finishes and names the paired address" \
  '[ "$rc" = 0 ] && printf "%s" "$out" | grep -q "Worker ready: http://192.168.1.60:9002"' "$out"
check "pair mode reports the six steps in order, then ready" '[ "$(phases)" = "$WANT_PHASES" ]' "$(phases)"
check "it says it found this Mac's worker and its checkout" \
  'printf "%s" "$out" | grep -q "Found this Mac.s worker (checkout: $T/repo)"' "$out"
check "one paired entry, locked to the app's address, labelled with the app" \
  '[ "$(paired_entries)" = 1 ] && has "$T/wdata/paired-apps.json" "192.168.1.50\"" && has "$T/wdata/paired-apps.json" "192.168.1.50 (http://192.168.1.50:8010)"' \
  "$(cat "$T/wdata/paired-apps.json" 2>/dev/null)"
check "the tokens file holds a hash, never the token; mode 600" \
  '! has "$T/wdata/paired-apps.json" "tok-abc123" && [ "$(ls -l "$T/wdata/paired-apps.json" | cut -c1-10)" = "-rw-------" ]'
check "the issued token went in on stdin, not in argv" \
  '[ -s "$T/py.log" ] && ! has "$T/py.log" "tok-abc123" && ! printf "%s" "$out" | grep -q "tok-abc123"' "$(cat "$T/py.log")"
check "this Mac's own .env is byte-identical" '[ "$(cksum < "$T/repo/.env")" = "$env_sum" ]'
check "pair mode starts, stops and builds nothing (no docker, no launchctl, no pid files)" \
  '! has "$T/docker.log" "up -d" && [ ! -d "$T/repo/run" ] && [ ! -d "$T/repo/.worker-env" ]'
check "the Mac's own app port 9000 is never probed; port 9001 is only ever asked for /health, with no token or body" \
  '! has "$T/curl.log" "127.0.0.1:9000" && ! grep "127.0.0.1:9001" "$T/curl.log" | grep -qv "/health||\$"' "$(grep 9001 "$T/curl.log")"
check "the worker gets the model download and the connection probe through the paired port" \
  'has "$T/curl.log" "127.0.0.1:9002/download" && has "$T/curl.log" "127.0.0.1:9002/health|X-Worker-Token: tok-abc123"'
check "the Mac wording never names docker compose or worker/cuda" \
  '! printf "%s" "$out" | grep -q "docker compose" && ! printf "%s" "$out" | grep -q "worker/cuda"' "$out"
check "the end tells how to remove the pairing" 'printf "%s" "$out" | grep -q "revoke"' "$out"

# a re-run from the same app replaces its entry: never a pile of stale tokens
new_state
out=$(mac_agent FAKE_NATIVE=worker AGENT_ADVERTISE_URL=http://192.168.1.60:9002 $MAC_RUN); rc=$?
check "a re-run from the same app still has exactly one entry" '[ "$rc" = 0 ] && [ "$(paired_entries)" = 1 ]' "$out"
# a second app is separate
new_state
out=$(mac_agent FAKE_NATIVE=worker AGENT_ADVERTISE_URL=http://192.168.1.60:9002 sh "$SCRIPT" --app http://192.168.1.77:8010 --code KITE-1111); rc=$?
check "a second app gets its own entry next to the first" '[ "$rc" = 0 ] && [ "$(paired_entries)" = 2 ]' "$out"

# the advertised address is the interface that faces the app
cat > "$T/macstubs/route" <<'EOS'
#!/bin/sh
printf '   route to: 192.168.1.50\ndestination: 192.168.1.50\n  interface: en7\n'
EOS
cat > "$T/macstubs/ipconfig" <<'EOS'
#!/bin/sh
case "$2" in en0) echo 10.0.0.5 ;; en7) echo 192.168.1.60 ;; esac
EOS
chmod +x "$T/macstubs/route" "$T/macstubs/ipconfig"
new_state
out=$(mac_agent FAKE_NATIVE=worker $MAC_RUN); rc=$?
check "the advertised address comes from the route's interface, not the first of en0..en2" \
  '[ "$rc" = 0 ] && printf "%s" "$out" | grep -q "Worker ready: http://192.168.1.60:9002" && ! printf "%s" "$out" | grep -q "10.0.0.5"' "$out"
rm -f "$T/macstubs/route" "$T/macstubs/ipconfig"

# the firewall hint
printf '#!/bin/sh\necho "Firewall is enabled. (State = 1)"\n' > "$T/macstubs/socketfilterfw"
chmod +x "$T/macstubs/socketfilterfw"
new_state
out=$(mac_agent FAKE_NATIVE=worker AGENT_SOCKETFILTERFW="$T/macstubs/socketfilterfw" AGENT_ADVERTISE_URL=http://192.168.1.60:9002 $MAC_RUN); rc=$?
check "with the macOS firewall on, one line says to click Allow" 'printf "%s" "$out" | grep -q "click Allow"' "$out"

# a hostname for the app: resolved to the address the pairing is locked to, or refused
mac_repo
new_state
cat > "$T/macstubs/dscacheutil" <<'EOS'
#!/bin/sh
printf 'name: app.local\nip_address: 192.168.1.50\n'
EOS
chmod +x "$T/macstubs/dscacheutil"
out=$(mac_agent FAKE_NATIVE=worker AGENT_DSCACHEUTIL="$T/macstubs/dscacheutil" AGENT_ADVERTISE_URL=http://192.168.1.60:9002 \
  sh "$SCRIPT" --app http://app.local:8010 --code KITE-7M42); rc=$?
check "a host name is resolved and the pairing is locked to that address" \
  '[ "$rc" = 0 ] && has "$T/wdata/paired-apps.json" "192.168.1.50\""' "$out"
mac_repo
new_state
printf '#!/bin/sh\nexit 0\n' > "$T/macstubs/dscacheutil"
out=$(mac_agent FAKE_NATIVE=worker AGENT_DSCACHEUTIL="$T/macstubs/dscacheutil" \
  sh "$SCRIPT" --app http://nowhere.invalid:8010 --code KITE-7M42); rc=$?
check "an app address that can't be resolved is refused (no unlocked pairing), nothing written" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "address of the app" && [ "$(paired_entries)" = 0 ]' "$out"
rm -f "$T/macstubs/dscacheutil"

# an old worker (no pairing support) and a stranger on the worker port
mac_repo
printf '# old worker\n' > "$T/repo/worker/worker.py"
new_state
out=$(mac_agent FAKE_NATIVE=worker $MAC_RUN); rc=$?
check "a worker that predates pairing: one 'update it' sentence, nothing written, nothing restarted" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "older than Mac pairing" && printf "%s" "$out" | grep -q "make worker-stop worker-start" && [ "$(paired_entries)" = 0 ]' "$out"
mac_repo
new_state
out=$(mac_agent FAKE_NATIVE=other $MAC_RUN); rc=$?
check "port 9001 answering as something else is refused, nothing written" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "isn.t a Whisper ASR worker" && [ "$(paired_entries)" = 0 ]' "$out"
new_state
out=$(mac_agent FAKE_NATIVE=worker FAKE_LSOF_CWD="$T/nowhere" $MAC_RUN); rc=$?
check "a worker whose checkout can't be identified: asks for --repo, writes nothing" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q -- "--repo" && [ "$(paired_entries)" = 0 ]' "$out"
new_state
out=$(mac_agent FAKE_NATIVE=worker FAKE_LSOF_CWD="$T/nowhere" AGENT_ADVERTISE_URL=http://192.168.1.60:9002 $MAC_RUN --repo "$T/repo"); rc=$?
check "--repo names the worker's checkout when it can't be found from the process" '[ "$rc" = 0 ] && printf "%s" "$out" | grep -q "Worker ready"' "$out"

# the worker is old code that never opens the paired port: the pairing is rolled back
mac_repo
new_state
out=$(mac_agent FAKE_NATIVE=worker FAKE_LAN_NEVER=1 $MAC_RUN); rc=$?
check "a worker that never opens the paired port: one sentence, and the pairing is rolled back" \
  '[ "$rc" != 0 ] && printf "%s" "$out" | grep -q "never opened the paired port" && [ "$(paired_entries)" = 0 ]' "$out"

# --dry-run pairs nothing on disk
mac_repo
new_state
out=$(mac_agent FAKE_NATIVE=worker FAKE_LAN_NEVER=1 AGENT_ADVERTISE_URL=http://192.168.1.60:9002 $MAC_RUN --dry-run); rc=$?
check "--dry-run on a Mac prints the pairing command and writes no tokens file" \
  'printf "%s" "$out" | grep -q "paired_tokens.py" && [ ! -f "$T/wdata/paired-apps.json" ]' "$out"

# --uninstall on a Mac with its own worker: removes only this app's pairing and never stops anything
mac_repo
new_state
mac_agent FAKE_NATIVE=worker AGENT_ADVERTISE_URL=http://192.168.1.60:9002 $MAC_RUN >/dev/null
mac_agent FAKE_NATIVE=worker AGENT_ADVERTISE_URL=http://192.168.1.60:9002 sh "$SCRIPT" --app http://192.168.1.77:8010 --code KITE-2222 >/dev/null
mkdir -p "$T/repo/run"
sleep 300 &
own=$!
printf '%s\n' "$own" > "$T/repo/run/worker.pid"
out=$(mac_agent FAKE_NATIVE=worker sh "$SCRIPT" --uninstall); rc=$?
check "--uninstall without --app lists the paired apps and removes nothing" \
  '[ "$rc" = 0 ] && [ "$(paired_entries)" = 2 ] && printf "%s" "$out" | grep -q "2 paired app"' "$out"
out=$(mac_agent FAKE_NATIVE=worker sh "$SCRIPT" --uninstall --app http://192.168.1.77:8010); rc=$?
check "--uninstall --app removes only that app's entry; the Mac's own worker keeps running" \
  '[ "$rc" = 0 ] && [ "$(paired_entries)" = 1 ] && ! has "$T/wdata/paired-apps.json" "192.168.1.77 " && kill -0 "$own" 2>/dev/null && [ -f "$T/repo/run/worker.pid" ]' "$out"
kill "$own" 2>/dev/null
rm -rf "$T/repo"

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

# a Mac: --uninstall never stops a worker this agent did not start
mkdir -p "$T/repo/run"
cat > "$T/macstubs/ps" <<'EOS'
#!/bin/sh
echo "/Users/you/repo/.worker-env/bin/python worker/worker.py"
EOS
chmod +x "$T/macstubs/ps"
sleep 300 &
own=$!
printf '%s\n' "$own" > "$T/repo/run/worker.pid"
new_state
out=$(mac_agent AGENT_PS="$T/macstubs/ps" sh "$SCRIPT" --uninstall --repo "$T/repo"); rc=$?
check "a Mac --uninstall with only the Mac app's own run/worker.pid kills nothing" \
  '[ "$rc" = 0 ] && kill -0 "$own" 2>/dev/null && [ -f "$T/repo/run/worker.pid" ] && printf "%s" "$out" | grep -q "own worker is never touched"' "$out"
sleep 300 &
mine=$!
printf '%s\n' "$mine" > "$T/repo/run/agent-worker.pid"
out=$(mac_agent AGENT_PS="$T/macstubs/ps" sh "$SCRIPT" --uninstall --repo "$T/repo"); rc=$?
sleep 0.3
check "a Mac --uninstall stops the worker the agent started (agent-worker.pid) and only that" \
  '[ "$rc" = 0 ] && ! kill -0 "$mine" 2>/dev/null && kill -0 "$own" 2>/dev/null && [ ! -f "$T/repo/run/agent-worker.pid" ] && [ -f "$T/repo/run/worker.pid" ]' "$out"
kill "$own" 2>/dev/null
kill "$mine" 2>/dev/null
rm -rf "$T/repo/run" "$T/macstubs/ps"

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
  FAKE_CURL_LOG="$T/curl.log" FAKE_DOCKER_LOG="$T/docker.log" \
  AGENT_UNAME_S=Darwin AGENT_UNAME_M=arm64 AGENT_DF="$T/stubs/df" AGENT_SLEEP=0.01 \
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
