#!/bin/bash
# Whisper Dictate (macOS) — REAL TLS end to end for the remote-server client (P8.1 item 6, plan §6 "TLS end to end").
# A throwaway nginx container on 127.0.0.1:<random> serves fixture certificate A, then B (another key), then A' (A's key
# re-issued with other SANs — scripts/tls.sh FORCE=1 — and a hostname-mismatch variant), proxying to a throwaway upstream
# container that records every request. The REAL DictateCore / DictateUI client (URLSessionTransport + TrustStore +
# CappedLoader challenge, AppClient, PairingClient, ConnectionMonitor, ServerTestRunner) is driven from
# dictate/mac/tls_e2e/TLSEndToEnd.swift, compiled with the same swiftc approach as test.sh. Checks: first contact, approve,
# certificate swap (zero bytes reach the upstream), re-approve, same-key re-issue, redirect not followed, Forget, 401 stops
# polling, 429 backs off, plain-http password blocked / Send Anyway per origin.
#
# Safe by construction: MemorySecretStore (no keychain; DICTATE_NO_LOGIN_KEYCHAIN=1), a scratch HOME and config path, never
# the owner's running app, dictate.conf, run/, the live containers or images. Containers are all named qa77b-* (+ network
# qa77b-net) and are removed on exit. Host stays clean: openssl / nginx / python run in Docker; only swiftc (CLT) runs here.
#   dictate/mac/test_tls.sh                  build, run, clean up
#   TLS_E2E_AUDIO=/path/to/recording …       the take to upload (default: the largest audio file in ~/Downloads, else 1 MB of noise)
#   NGINX_IMAGE=nginx:1.27-alpine  OPENSSL_IMAGE=python:3.13-slim  KEEP=1 (leave scratch dir and containers for inspection)
# Part of `make dictate-test` (after test_build.sh). It needs Docker: Docker down is a failure; SKIP_TLS_E2E=1 skips it
# (exit 0 with a "did not run" line) — the same rule as the Makefile's SKIP_LINUX=1.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
NGINX_IMAGE="${NGINX_IMAGE:-nginx:1.27-alpine}"
OPENSSL_IMAGE="${OPENSSL_IMAGE:-python:3.13-slim}"
NET=qa77b-net; UP=qa77b-up; OTHER=qa77b-other; TLS=qa77b-tls

# ── --swap NAME: called by the Swift runner to change what nginx presents (restart: new connections only, old ones die) ──
if [[ "${1:-}" == "--swap" ]]; then
  src="$TLS_E2E_DIR/certs/$2"
  [[ -s "$src/server.crt" && -s "$src/server.key" ]] || { echo "swap: no certificate $2" >&2; exit 1; }
  cp "$src/server.crt" "$TLS_E2E_DIR/live/server.crt"; cp "$src/server.key" "$TLS_E2E_DIR/live/server.key"
  docker restart "$TLS" >/dev/null
  for _ in $(seq 1 60); do curl -sk -m 2 "https://127.0.0.1:$TLS_E2E_PORT/__nginx_ok" 2>/dev/null | grep -q ok && exit 0; sleep 0.25; done
  echo "swap: nginx did not come back" >&2; exit 1
fi

if [[ "${SKIP_TLS_E2E:-}" == 1 ]]; then echo "test_tls: SKIP_TLS_E2E=1 — the TLS end-to-end test did not run"; exit 0; fi
command -v swiftc >/dev/null || { echo "test_tls: swiftc not found (xcode-select --install)" >&2; exit 1; }
if ! docker info >/dev/null 2>&1; then
  echo "test_tls: Docker is not running — start it, or SKIP_TLS_E2E=1 to skip the TLS end-to-end test" >&2; exit 1
fi

BUILD="$HERE/build.noindex/test_tls"
RUN="$BUILD/run.$$"
mkdir -p "$BUILD" "$RUN"/{certs,live,home}
cleanup() {
  local rc=$?
  if [[ "${KEEP:-}" == 1 ]]; then echo "test_tls: KEEP=1 — left $RUN and containers $TLS $UP $OTHER (network $NET)"; exit $rc; fi
  docker rm -f "$TLS" "$UP" "$OTHER" >/dev/null 2>&1 || true
  docker network rm "$NET" >/dev/null 2>&1 || true
  rm -rf "$RUN"
  exit $rc
}
trap cleanup EXIT INT TERM
docker rm -f "$TLS" "$UP" "$OTHER" >/dev/null 2>&1 || true
docker network rm "$NET" >/dev/null 2>&1 || true

freeport() { python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])'; }
openssl_in() { docker run --rm -u "$(id -u):$(id -g)" -v "$1:/w" -w /w "$OPENSSL_IMAGE" sh -c "$2"; }
# The key fingerprint clients pin, computed independently of scripts/tls.sh and of the Swift DER walker.
spki_of() { openssl_in "$1" 'openssl x509 -in server.crt -pubkey -noout | openssl pkey -pubin -outform DER | openssl dgst -sha256 -binary | openssl base64 -A'; }

# ── fixture certificates ──────────────────────────────────────────────────────────────────────────────────────────────
echo "test_tls: making certificates (openssl in $OPENSSL_IMAGE)"
C="$RUN/certs"
mkdir -p "$C/A" "$C/B"
TLS_DIR="$C/A" sh "$ROOT/scripts/tls.sh" >"$RUN/tls-A.log" 2>&1 || { cat "$RUN/tls-A.log" >&2; exit 1; }
TLS_DIR="$C/B" sh "$ROOT/scripts/tls.sh" >"$RUN/tls-B.log" 2>&1 || { cat "$RUN/tls-B.log" >&2; exit 1; }
mkdir -p "$C/A2"; cp "$C/A/server.crt" "$C/A/server.key" "$C/A/tls.cnf" "$C/A2/"
TLS_DIR="$C/A2" FORCE=1 TLS_HOSTS="10.9.8.7 nas.invalid" sh "$ROOT/scripts/tls.sh" >"$RUN/tls-A2.log" 2>&1 || { cat "$RUN/tls-A2.log" >&2; exit 1; }
mkdir -p "$C/A3"; cp "$C/A/server.key" "$C/A3/"
openssl_in "$C/A3" 'openssl req -x509 -new -key server.key -sha256 -days 30 -subj "/CN=other-host" -addext "subjectAltName=DNS:nas.invalid" -out server.crt' >/dev/null 2>&1
SPKI_A=$(spki_of "$C/A"); SPKI_B=$(spki_of "$C/B"); SPKI_A2=$(spki_of "$C/A2"); SPKI_A3=$(spki_of "$C/A3")
[[ "$SPKI_A" != "$SPKI_B" ]] || { echo "test_tls: fixture error: A and B have the same key" >&2; exit 1; }
[[ "$SPKI_A" == "$SPKI_A2" && "$SPKI_A" == "$SPKI_A3" ]] || { echo "test_tls: fixture error: A' does not keep A's key (FORCE=1 must keep server.key)" >&2; exit 1; }
SAN_A=$(openssl_in "$C/A" 'openssl x509 -in server.crt -noout -ext subjectAltName | tail -n +2' | tr -d '\n'); SAN_A2=$(openssl_in "$C/A2" 'openssl x509 -in server.crt -noout -ext subjectAltName | tail -n +2' | tr -d '\n')
[[ "$SAN_A" != "$SAN_A2" ]] || { echo "test_tls: fixture error: A' has the same SANs as A" >&2; exit 1; }
echo "test_tls: A=$SPKI_A  B=$SPKI_B  (A' keeps A's key: SANs differ)"
cp "$C/A/server.crt" "$C/A/server.key" "$RUN/live/"

# ── containers ────────────────────────────────────────────────────────────────────────────────────────────────────────
docker network create "$NET" >/dev/null
UP_PORT=$(freeport); OTHER_PORT=$(freeport); TLS_PORT=$(freeport)
for spec in "$UP:$UP_PORT" "$OTHER:$OTHER_PORT"; do
  docker run -d --name "${spec%%:*}" --network "$NET" -p "127.0.0.1:${spec##*:}:8080" -v "$HERE/tls_e2e/upstream.py:/upstream.py:ro" \
    --memory 512m "$OPENSSL_IMAGE" python3 -I -B /upstream.py >/dev/null
done
docker run -d --name "$TLS" --network "$NET" -p "127.0.0.1:$TLS_PORT:443" -v "$HERE/tls_e2e/nginx.conf:/etc/nginx/nginx.conf:ro" \
  -v "$RUN/live:/certs:ro" --memory 256m "$NGINX_IMAGE" >/dev/null
for _ in $(seq 1 80); do
  curl -sk -m 2 "https://127.0.0.1:$TLS_PORT/__nginx_ok" 2>/dev/null | grep -q ok && curl -s -m 2 "http://127.0.0.1:$UP_PORT/__log" >/dev/null 2>&1 \
    && curl -s -m 2 "http://127.0.0.1:$OTHER_PORT/__log" >/dev/null 2>&1 && break
  sleep 0.25
done
curl -sk -m 2 "https://127.0.0.1:$TLS_PORT/__nginx_ok" | grep -q ok || { echo "test_tls: nginx did not start" >&2; docker logs "$TLS" >&2; exit 1; }
echo "test_tls: nginx 127.0.0.1:$TLS_PORT → $UP (control 127.0.0.1:$UP_PORT), other origin 127.0.0.1:$OTHER_PORT"

# ── the Swift runner (same swiftc approach as test.sh; libraries built into build.noindex/test_tls/lib) ────────────────────
DEV="$(xcode-select -p 2>/dev/null || echo /Library/Developer/CommandLineTools)"
MIN_OS="27.0"; TARGET="arm64-apple-macos$MIN_OS"; [[ "$(uname -m)" == "x86_64" ]] && TARGET="x86_64-apple-macos$MIN_OS"
OUT="$BUILD/lib"; mkdir -p "$OUT"
COMMON=(-swift-version 6 -target "$TARGET" -parse-as-library -Onone -g)
FRAMEWORKS=(-framework AppKit -framework AVFoundation -framework CoreAudio -framework Carbon -framework ApplicationServices)
list() { find "$1" -name '*.swift' | LC_ALL=C sort; }
core=(); while IFS= read -r f; do core+=("$f"); done < <(list "$HERE/Sources/DictateCore")
devices=(); while IFS= read -r f; do devices+=("$f"); done < <(list "$HERE/Sources/DictateDevices")
ui=(); while IFS= read -r f; do ui+=("$f"); done < <(list "$HERE/Sources/DictateUI")
support=(); while IFS= read -r f; do support+=("$f"); done < <(list "$HERE/Sources/DictateTestSupport")
RUNNER="$OUT/TLSEndToEnd"
newest=$(find "$HERE/Sources" "$HERE/tls_e2e/TLSEndToEnd.swift" -name '*.swift' -newer "$RUNNER" 2>/dev/null | head -n 1 || true)
if [[ ! -x "$RUNNER" || -n "$newest" ]]; then
  echo "test_tls: building DictateCore, DictateDevices, DictateUI, DictateTestSupport and the runner (Swift 6)"
  exec 3>&1 4>&2; exec 1>"$BUILD/build.log" 2>&1; set +e
  (set -e
  swiftc "${COMMON[@]}" -enable-testing -module-name DictateCore -emit-library -emit-module -emit-module-path "$OUT/DictateCore.swiftmodule" \
    -Xlinker -install_name -Xlinker @rpath/libDictateCore.dylib "${core[@]}" -o "$OUT/libDictateCore.dylib"
  swiftc "${COMMON[@]}" -enable-testing -module-name DictateDevices -emit-library -emit-module -I "$OUT" -L "$OUT" -lDictateCore "${FRAMEWORKS[@]}" \
    -emit-module-path "$OUT/DictateDevices.swiftmodule" -Xlinker -install_name -Xlinker @rpath/libDictateDevices.dylib "${devices[@]}" -o "$OUT/libDictateDevices.dylib"
  swiftc "${COMMON[@]}" -enable-testing -module-name DictateUI -emit-library -emit-module -I "$OUT" -L "$OUT" -lDictateCore -lDictateDevices "${FRAMEWORKS[@]}" \
    -emit-module-path "$OUT/DictateUI.swiftmodule" -Xlinker -install_name -Xlinker @rpath/libDictateUI.dylib "${ui[@]}" -o "$OUT/libDictateUI.dylib"
  swiftc "${COMMON[@]}" -module-name DictateTestSupport -emit-library -emit-module -I "$OUT" -L "$OUT" -lDictateCore -lDictateDevices \
    -emit-module-path "$OUT/DictateTestSupport.swiftmodule" -Xlinker -install_name -Xlinker @rpath/libDictateTestSupport.dylib "${support[@]}" -o "$OUT/libDictateTestSupport.dylib"
  swiftc "${COMMON[@]}" -module-name TLSEndToEnd -I "$OUT" -L "$OUT" -lDictateCore -lDictateDevices -lDictateUI -lDictateTestSupport "${FRAMEWORKS[@]}" \
    -framework SwiftUI -Xlinker -rpath -Xlinker "$OUT" "$HERE/tls_e2e/TLSEndToEnd.swift" -o "$RUNNER"
  ); brc=$?; exec 1>&3 2>&4; set -e
  if [[ $brc -ne 0 ]]; then grep -E "error:" "$BUILD/build.log" | head -20 >&2; echo "test_tls: build failed (log: $BUILD/build.log)" >&2; rm -f "$RUNNER"; exit 1; fi
fi

AUDIO="${TLS_E2E_AUDIO:-}"
if [[ -z "$AUDIO" ]]; then
  AUDIO=$(find "$HOME/Downloads" -maxdepth 1 -type f \( -iname '*.m4a' -o -iname '*.wav' -o -iname '*.mp3' -o -iname '*.ogg' \) -size +100k -exec ls -S {} + 2>/dev/null | head -n 1 || true)
fi
if [[ -z "$AUDIO" ]]; then AUDIO="$RUN/noise.bin"; head -c 1048576 /dev/urandom >"$AUDIO"; echo "test_tls: no recording in ~/Downloads — uploading 1 MB of noise"; fi

echo "test_tls: running the client against real TLS"
rc=0
env HOME="$RUN/home" DICTATE_NO_LOGIN_KEYCHAIN=1 TLS_E2E_DIR="$RUN" TLS_E2E_PORT="$TLS_PORT" TLS_E2E_UP="$UP_PORT" TLS_E2E_OTHER="$OTHER_PORT" \
  TLS_E2E_SWAP="$HERE/test_tls.sh" TLS_E2E_SPKI_A="$SPKI_A" TLS_E2E_SPKI_B="$SPKI_B" TLS_E2E_AUDIO="$AUDIO" TLS_E2E_SCRATCH="$RUN" \
  "$RUNNER" || rc=$?
echo "test_tls: exit $rc"
exit $rc
