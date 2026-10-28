#!/bin/sh
# Independent QA for worker/agent/install.sh (#50 S1) — added 2026-10-28.
#
# test_agent_install.sh stubs /health with `"download":{"status":"done"}`, so the download loop always ends on
# its first pass and the progress-tick code is never exercised. These checks run the real loop against the
# download shape the real CUDA worker returns (`{"download":{"status":"running","model_id":…,"bytes":…,"total":…}}`,
# see worker/cuda/server.py -> DOWNLOAD.snapshot()).
#
#   sh worker/test_agent_install_qa.sh
set -u
DIR=$(cd "$(dirname "$0")" && pwd)
SCRIPT="$DIR/agent/install.sh"
T=$(mktemp -d "${TMPDIR:-/tmp}/agent-qa.XXXXXX")
PASS=0; FAIL=0
trap 'rm -rf "$T"' EXIT INT TERM
cd "$T" || exit 1
ok()  { PASS=$((PASS + 1)); echo "ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL $1"; [ -n "${2:-}" ] && echo "     $2"; }
check() { if eval "$2"; then ok "$1"; else bad "$1" "${3:-}"; fi; }

mkdir -p "$T/tools" "$T/stubs" "$T/home" "$T/repo/worker/cuda"
touch "$T/repo/worker/cuda/docker-compose.yaml"
for t in sh sed awk tr grep head tail cut mkdir rm cat mktemp date sleep hostname kill uname dirname chmod ls; do
  p=$(command -v "$t" 2>/dev/null || true); [ -n "$p" ] && ln -s "$p" "$T/tools/$t"
done

# curl stub: 5 health polls report a running download in the worker's real shape; pair bodies are recorded.
cat > "$T/stubs/curl" <<'EOF'
#!/bin/sh
out=""; url=""; data=""; prev=""
for a in "$@"; do
  case "$prev" in -o) out=$a ;; --data) data=$a ;; esac
  case "$a" in http://*|https://*) url=$a ;; esac
  prev=$a
done
case "$url" in
  */api/worker/pair)
    printf '%s\n' "$data" >> "$QA_BODIES"
    if printf '%s' "$@" | grep -q 'X-Worker-Token'; then
      printf '{"verified":true,"phase":"downloading"}' > "${out:-/dev/null}"
    else
      printf '{"token":"tok-qa","phase":"installing"}' > "${out:-/dev/null}"
    fi
    printf 200 ;;
  */health)
    n=$(cat "$QA_N" 2>/dev/null || echo 0); n=$((n + 1)); echo "$n" > "$QA_N"
    printf '%s' '{"status":"ok","download":{"status":"running","model_id":"large-v3-turbo","bytes":524288000,"total":1572864000,"error":null}}' > "${out:-/dev/null}"
    printf 200 ;;
  */download) printf '{"download":{"status":"running"}}' > "${out:-/dev/null}"; printf 202 ;;
  */v1/models) printf '{"data":[{"id":"large-v3-turbo"}]}' > "${out:-/dev/null}"; printf 200 ;;
  *) printf 000 ;;
esac
EOF
cat > "$T/stubs/docker" <<'EOF'
#!/bin/sh
case "$*" in
  "--version") echo "Docker version 27.0.0" ;;
  info*Runtimes*) echo '{"nvidia":{}}' ;;
  info*) exit 0 ;;
  "compose version") echo "Docker Compose version v2.29.0" ;;
  "image inspect"*) exit 0 ;;
  *) exit 0 ;;
esac
EOF
cat > "$T/stubs/nvidia-smi" <<'EOF'
#!/bin/sh
case "$*" in *driver_version*) echo "550.54.14" ;; *) echo "QA GPU" ;; esac
EOF
chmod +x "$T/stubs/"*
: > "$T/bodies.log"; : > "$T/hdrs.log"; echo 0 > "$T/n"

run_agent() {  # extra args: ticks budget
  : > "$T/bodies.log"; echo 0 > "$T/n"
  PATH="$T/stubs:$T/tools" HOME="$T/home" TMPDIR="$T" QA_BODIES="$T/bodies.log" QA_HDRS="$T/hdrs.log" \
    QA_N="$T/n" AGENT_SLEEP=0.01 AGENT_DOWNLOAD_TRIES="${1:-5}" AGENT_ADVERTISE_URL=http://192.168.1.60:9000 \
    sh "$SCRIPT" --code KITE-7M42 --app http://127.0.0.1:8098 --repo "$T/repo" --port 9000 --dry-run 2>&1
}

OUT=$(run_agent 5)
echo "$OUT" > "$T/out1.log"
check "the download loop really polled /health more than once" '[ "$(cat "$T/n")" -gt 1 ]' "$(cat "$T/n")"
check "healthy download progress reaches the app (pct or MB in a callback)" \
      'grep -q "\"pct\"\|MB of" "$T/bodies.log"' "$(wc -l < "$T/bodies.log") callback(s), none carried progress"

OUT=$(run_agent 40)
echo "$OUT" > "$T/out2.log"
POSTS=$(wc -l < "$T/bodies.log" 2>/dev/null); [ -n "$POSTS" ] || POSTS=0
# W1: only code-carrying callbacks count against the app's per-address limit (token ticks are exempt), so
# "under the limit" means exactly that: one install sends its code once, however long it ticks.
CODE_POSTS=$(grep -c '"code"' "$T/bodies.log" 2>/dev/null); [ -n "$CODE_POSTS" ] || CODE_POSTS=0
check "one install stays under the app's 30/min pairing limit" '[ "$CODE_POSTS" -lt 30 ]' \
      "$POSTS callbacks, $CODE_POSTS carrying the code"
check "a long download finishes instead of dying on the limiter" 'grep -q "Worker ready" "$T/out2.log"' \
      "$(tail -n 3 "$T/out2.log" 2>/dev/null)"

printf '\nagent install QA: %d passed, %d failed\n' "$PASS" "$FAIL"
[ "$FAIL" = 0 ]
