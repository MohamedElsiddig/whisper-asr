#!/bin/sh
# Tests for scripts/verify-live.sh and the refusal guard of scripts/redeploy-app.sh.
# docker and curl are stubs; PATH holds only the stubs plus symlinks to the plain text tools the scripts use.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
BIN=$T/bin; mkdir -p "$BIN" "$T/root"
for t in sh awk sed grep sort cut head tail tr cat printf mktemp rm cp chmod dirname git sleep kill; do
  p=$(command -v "$t") && ln -s "$p" "$BIN/$t"
done
FAIL=0
ok()  { echo "ok   $1"; }
bad() { echo "FAIL $1"; FAIL=1; }

cat > "$T/config.yml" <<'Y'
name: whisper-asr
services:
  app:
    image: whisper-asr-app:latest
    environment:
      WYOMING_PUBLISHED: "1"
    ports:
      - mode: ingress
        host_ip: 0.0.0.0
        target: 9000
        published: "8010"
        protocol: tcp
      - mode: ingress
        host_ip: 0.0.0.0
        target: 10200
        published: "10200"
        protocol: tcp
      - mode: ingress
        host_ip: 0.0.0.0
        target: 10320
        published: "10320"
        protocol: tcp
    user: 1000:1000
  app-dev:
    ports:
      - target: 1
        published: "1"
Y
printf '9000/tcp -> 0.0.0.0:8010\n10200/tcp -> 0.0.0.0:10200\n10320/tcp -> 0.0.0.0:10320\n' > "$T/ports.all"
printf '9000/tcp -> 0.0.0.0:8010\n10200/tcp -> 0.0.0.0:10200\n' > "$T/ports.drift"
echo 'APP_HOST_PORT=8010' > "$T/root/.env"

cat > "$BIN/docker" <<'S'
#!/bin/sh
case "$1 $2" in
  "compose build") pwd > "$STUB_DIR/build.pwd"; sleep 2; exit 0 ;;
  "compose config") cat "$STUB_DIR/config.yml" ;;
  "port whisper-asr-app-1") cat "$STUB_DIR/$PORTS" ;;
  "compose ps") echo vol123 ;;
  "inspect -f")
    case "$3 $4" in
      *Health*) echo healthy ;;
      *State.Status*) echo "exited 0" ;;
      *Config.User*) echo "1000:1000" ;;
      *.Image*) echo "$RUN_IMG" ;;
    esac ;;
  "image inspect") echo sha256:good ;;
  *) echo "unexpected docker $*" >&2; exit 9 ;;
esac
S
cat > "$BIN/curl" <<'S'
#!/bin/sh
# health call (-o /dev/null): status only; the others: body, newline, status (as -w '\n%{http_code}')
for a in "$@"; do u=$a; done
case "$u" in
  */api/health) echo 200; exit 0 ;;
  */api/wyoming) body=${WY_BODY:-"{\"published\": $WY_PUB, \"listeners\": [{\"enabled\": true, \"port\": 10200}]}"}; code=${WY_CODE:-200} ;;
  */api/lm-proxy) body=${LM_BODY:-'{"enabled":true,"port":10320}'}; code=${LM_CODE:-200} ;;
esac
printf '%s\n%s\n' "$body" "$code"
S
chmod +x "$BIN/docker" "$BIN/curl"

run() { # ports, wyoming published, running image -> output in $T/out, rc in $RC
  env PATH=$BIN STUB_DIR=$T PORTS=$1 WY_PUB=$2 RUN_IMG=$3 VERIFY_ROOT=$T/root sh "$HERE/verify-live.sh" > "$T/out" 2>&1
  RC=$?
}
expect_fail() { # label, row name
  if [ "$RC" -ne 0 ] && grep -q "^FAIL  $2" "$T/out"; then ok "$1"; else bad "$1"; cat "$T/out"; fi
}

run ports.all true sha256:good
if [ "$RC" -eq 0 ] && ! grep -q '^FAIL' "$T/out" && grep -q 'verify-live: PASS' "$T/out"; then ok "all ports present: PASS"; else bad "all ports present: PASS"; cat "$T/out"; fi
run ports.drift true sha256:good
expect_fail "-f drift (10320 missing): FAIL" "published ports"
grep -q 'lm proxy port' "$T/out" && grep -q '^FAIL  lm proxy port' "$T/out" && ok "drift also fails the lm proxy row" || bad "lm proxy row"
run ports.all false sha256:good
expect_fail "published: false: FAIL" "wyoming published"
run ports.all true sha256:wrong
expect_fail "wrong image id: FAIL" "image is current"
if grep -Eqi 'token|key|secret' "$T/out"; then bad "output mentions secrets"; else ok "no secrets in output"; fi

run ports.all true sha256:good
env LM_CODE=401 PATH=$BIN STUB_DIR=$T PORTS=ports.all WY_PUB=true RUN_IMG=sha256:good VERIFY_ROOT=$T/root sh "$HERE/verify-live.sh" > "$T/out" 2>&1; RC=$?
expect_fail "401 on /api/lm-proxy: FAIL (not SKIP)" "lm proxy port"
env LM_BODY='{"enabled":false}' PATH=$BIN STUB_DIR=$T PORTS=ports.all WY_PUB=true RUN_IMG=sha256:good VERIFY_ROOT=$T/root sh "$HERE/verify-live.sh" > "$T/out" 2>&1; RC=$?
if [ "$RC" -eq 0 ] && grep -q '^SKIP  lm proxy port' "$T/out"; then ok "200 + enabled:false: SKIP, not a failure"; else bad "lm proxy SKIP"; cat "$T/out"; fi
# .env expects the overlay, the active config lacks it
echo 'COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' >> "$T/root/.env"
sed 's/WYOMING_PUBLISHED.*/X: 1/' "$T/config.yml" > "$T/config.yml.new"; cp "$T/config.yml" "$T/config.full"; cp "$T/config.yml.new" "$T/config.yml"
run ports.all true sha256:good
expect_fail "missing overlay (.env expects it): FAIL" "wyoming published"
sed -i '/^COMPOSE_FILE/d' "$T/root/.env"
# overlay not in .env either, but the API reports an enabled listener whose port is not on the container
run ports.drift true sha256:good
env WY_BODY='{"published":false,"listeners":[{"enabled":true,"port":10555}]}' PATH=$BIN STUB_DIR=$T PORTS=ports.all WY_PUB=x RUN_IMG=sha256:good VERIFY_ROOT=$T/root sh "$HERE/verify-live.sh" > "$T/out" 2>&1; RC=$?
expect_fail "enabled listener port not published: FAIL" "wyoming published"
cp "$T/config.full" "$T/config.yml"
# a config that lists no ports
cp "$T/config.yml" "$T/config.keep"; printf 'services:\n  app:\n    image: whisper-asr-app:latest\n' > "$T/config.yml"
run ports.all true sha256:good
expect_fail "no ports in config: FAIL" "published ports"
cp "$T/config.keep" "$T/config.yml"

# redeploy-app refuses when a compose file differs from HEAD, before touching docker
R=$T/repo; mkdir -p "$R/scripts"; cp "$HERE/redeploy-app.sh" "$R/scripts/"
( cd "$R" && git init -q && git config user.email t@t && git config user.name t \
  && echo 'services: {}' > docker-compose.yml && git add . && git commit -qm init && echo '# edit' >> docker-compose.yml )
PATH=$BIN:$PATH VERIFY_ROOT=$R sh "$R/scripts/redeploy-app.sh" > "$T/out" 2>&1; rc=$?
if [ "$rc" -ne 0 ] && grep -q 'differs from HEAD' "$T/out" && ! grep -q 'unexpected docker' "$T/out"; then ok "redeploy-app refuses a drifted compose file"; else bad "redeploy-app refusal"; cat "$T/out"; fi

# a TERM/INT during the build: exits 130, removes the worktree, nothing replaced so no rollback text
export BIN R; STUB_DIR=$T; export STUB_DIR; rm -f "$T/build.pwd"; git -C "$R" checkout -q docker-compose.yml; mkdir -p "$T/tmp"
( sh -c 'echo $$ > "$STUB_DIR/pid"; exec env PATH="$BIN" STUB_DIR="$STUB_DIR" PORTS=ports.all RUN_IMG=sha256:good TMPDIR="$STUB_DIR/tmp" VERIFY_ROOT="$R" sh "$R/scripts/redeploy-app.sh"' > "$T/out" 2>&1; echo $? > "$T/rc" ) &
n=0; while [ ! -f "$T/build.pwd" ] && [ "$n" -lt 50 ]; do sleep 1; n=$((n + 1)); done
kill -TERM "$(cat "$T/pid")" 2>/dev/null
wait
wt=$(cat "$T/build.pwd" 2>/dev/null)
if [ "$(cat "$T/rc" 2>/dev/null)" = 130 ] && [ -n "$wt" ] && [ ! -d "$wt" ]; then ok "TERM during build: exit 130, worktree removed"; else bad "TERM trap (rc=$(cat "$T/rc" 2>/dev/null))"; cat "$T/out"; fi

[ "$FAIL" -eq 0 ] && echo "verify-live tests: all passed" || { echo "verify-live tests: FAILED"; exit 1; }
