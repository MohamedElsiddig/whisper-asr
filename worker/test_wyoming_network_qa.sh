#!/bin/sh
# QA (P10 MW3, independent verification): extra cases for worker/wyoming-network.sh that the main suite
# (test_wyoming_network.sh) does not cover — the 20 s bind-gone wait at recover, full Darwin applies, .env edge cases
# (no final newline, CRLF, look-alike keys, an old manual block, APP_BIND/APP_HOST_PORT kept, no temp files left),
# stale journals, the LM Studio proxy port on the new bind, reserved-port parity with the app, 0.0.0.0 never offered,
# and — when a real `docker compose` is available (the Mac host) — the :9000 guard with compose's real renderer.
# Same harness as the main suite (copied): a scratch repo/.env and stubbed docker/ip/ifconfig/ss/lsof/curl. The real
# docker is only ever asked `compose version` and `compose ... config` (read-only) on scratch files.
#   sh worker/test_wyoming_network_qa.sh
set -u
REAL_DOCKER=$(command -v docker 2>/dev/null || true)
SRC=$(cd "$(dirname "$0")" && pwd)/wyoming-network.sh
T=$(mktemp -d "${TMPDIR:-/tmp}/wn-test.XXXXXX")
trap 'rm -rf "$T"' EXIT
PASS=0; FAIL=0
ok() { PASS=$((PASS + 1)); echo "ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL $1"; [ -n "${2:-}" ] && echo "     $2"; }
check() { if eval "$2"; then ok "$1"; else bad "$1" "${3:-}"; fi; }   # test code only: fixed expressions
has() { grep -q -- "$2" "$1" 2>/dev/null; }
perm() { ls -l "$1" | cut -c1-10; }

R="$T/repo"; C="$T/ctl"; B="$T/bin"
mkdir -p "$R/worker" "$R/deploy" "$C" "$B"
cp "$SRC" "$R/worker/wyoming-network.sh"
: > "$R/docker-compose.yml"; : > "$R/deploy/compose.wyoming.yml"

# --- stubs ---
cat > "$B/docker" <<'EOF'
#!/bin/sh
C=$WN_TEST_CTL
echo "$*|COMPOSE_FILE=${COMPOSE_FILE-<unset>}|WYOMING_BIND=${WYOMING_BIND-<unset>}|WYOMING_PORTS=${WYOMING_PORTS-<unset>}|WYOMING_PUBLISHED=${WYOMING_PUBLISHED-<unset>}" >> "$C/docker.calls"
envval() { sed -n "s/^$1=//p" "$2" 2>/dev/null | tail -n 1; }
live9000() { cat "$C/live9000" 2>/dev/null || echo 127.0.0.1:9000; }
case "$*" in
  "compose version") [ -f "$C/no-compose" ] && exit 1; echo "Docker Compose version v2.29.0"; exit 0 ;;
  *" ps --status running --services") [ -f "$C/docker-down" ] && exit 1; cat "$C/services" 2>/dev/null; exit 0 ;;
  *" ps -a -q app") [ -f "$C/no-container" ] || echo cid123; exit 0 ;;
  *" ps -q app") [ -f "$C/app-down" ] || echo cid123; exit 0 ;;
  *" config --format json")
    prev=""; for a in "$@"; do [ "$prev" = --env-file ] && cp "$a" "$C/rendered.env"; prev=$a; done
    [ -f "$C/config-fail" ] && { echo "yaml: invalid" >&2; exit 1; }
    ip=$(cat "$C/render-ip" 2>/dev/null || echo 127.0.0.1)
    printf '{\n  "name": "whisper-asr",\n  "services": {\n    "app": {\n      "ports": [\n        {\n          "mode": "ingress",\n          "host_ip": "%s",\n          "target": 9000,\n          "published": "9000",\n          "protocol": "tcp"\n        },\n        {"mode": "ingress", "host_ip": "127.0.0.1", "target": 10310, "published": "10310", "protocol": "tcp"}\n      ]\n    }\n  }\n}\n' "$ip"
    exit 0 ;;
  *" up -d "*)
    b=$(envval WYOMING_BIND "$WN_TEST_ENV")
    if [ -f "$C/up-fail" ] || { [ -f "$C/up-fail-bind" ] && [ "$b" = "$(cat "$C/up-fail-bind")" ]; }; then
      echo "Error response from daemon: cannot assign requested address" >&2; exit 1
    fi
    cp "$WN_TEST_ENV" "$C/live.env"; rm -f "$C/app-down"; exit 0 ;;
  *" restart app-tls") exit 0 ;;
  "inspect -f "*) if [ -f "$C/not-running" ]; then echo false; else echo true; fi; exit 0 ;;
  "port cid123 9000") live9000; exit 0 ;;
  "port cid123")
    echo "9000/tcp -> $(live9000)"
    if grep -q '^COMPOSE_FILE=.*compose.wyoming' "$C/live.env" 2>/dev/null && [ ! -f "$C/ports-missing" ]; then
      b=$(envval WYOMING_BIND "$C/live.env"); p=$(envval WYOMING_PORTS "$C/live.env")
      [ -n "$b" ] || b=127.0.0.1; [ -n "$p" ] || p=10310-10319
      i=${p%-*}; while [ "$i" -le "${p#*-}" ]; do echo "$i/tcp -> $b:$i"; i=$((i + 1)); done
    fi
    exit 0 ;;
esac
exit 0
EOF
cat > "$B/curl" <<'EOF'
#!/bin/sh
C=$WN_TEST_CTL
echo "$*" >> "$C/curl.calls"
b=$(sed -n 's/^WYOMING_BIND=//p' "$C/live.env" 2>/dev/null | tail -n 1)
if [ -f "$C/sick-bind" ] && [ "$b" = "$(cat "$C/sick-bind")" ]; then printf 000; exit 7; fi
if [ -f "$C/http" ]; then cat "$C/http"; exit 0; fi
printf 200
EOF
for t in ip ss lsof ifconfig route networksetup; do
  cat > "$B/$t" <<EOF
#!/bin/sh
case "\$*" in
  "-4 route show default") cat "\$WN_TEST_CTL/ip-route" 2>/dev/null ;;
  "-4 -o addr show") cat "\$WN_TEST_CTL/ip-addr" 2>/dev/null ;;
  "-n get default") cat "\$WN_TEST_CTL/route" 2>/dev/null ;;
  *) cat "\$WN_TEST_CTL/$t" 2>/dev/null ;;
esac
EOF
done
chmod +x "$B"/*

cat > "$C/ip-addr" <<'EOF'
1: lo    inet 127.0.0.1/8 scope host lo\       valid_lft forever preferred_lft forever
2: wlp3s0    inet 192.168.1.50/24 brd 192.168.1.255 scope global dynamic noprefixroute wlp3s0\       valid_lft 85000sec
3: enp4s0    inet 192.168.1.51/24 brd 192.168.1.255 scope global enp4s0\       valid_lft forever
4: docker0    inet 172.17.0.1/16 brd 172.17.255.255 scope global docker0\       valid_lft forever
5: br-0a1b2c3d4e5f    inet 172.18.0.1/16 brd 172.18.255.255 scope global br-0a1b2c3d4e5f\       valid_lft forever
6: tailscale0    inet 100.100.1.2/32 scope global tailscale0\       valid_lft forever
7: wg0    inet 10.8.0.2/24 scope global wg0\       valid_lft forever
8: enp5s0    inet 169.254.10.20/16 brd 169.254.255.255 scope link enp5s0\       valid_lft forever
9: virbr0    inet 192.168.122.1/24 brd 192.168.122.255 scope global virbr0\       valid_lft forever
10: zz0    inet 10.0.0.5/24 scope global zz0\       valid_lft forever
11: eth1    inet 100.64.0.9/10 scope global eth1\       valid_lft forever
EOF
echo "default via 192.168.1.1 dev wlp3s0 proto dhcp src 192.168.1.50 metric 600" > "$C/ip-route"
printf 'lo0: flags=8049<UP,LOOPBACK,RUNNING,MULTICAST> mtu 16384\n\tinet 127.0.0.1 netmask 0xff000000\nen0: flags=8863<UP,BROADCAST,SMART,RUNNING,SIMPLEX,MULTICAST> mtu 1500\n\tether aa:bb:cc:dd:ee:ff\n\tinet 192.168.1.50 netmask 0xffffff00 broadcast 192.168.1.255\nen1: flags=8863<UP> mtu 1500\n\tinet 192.168.1.52 netmask 0xffffff00 broadcast 192.168.1.255\nbridge100: flags=8863<UP> mtu 1500\n\tinet 192.168.64.1 netmask 0xffffff00 broadcast 192.168.64.255\nutun4: flags=8051<UP> mtu 1280\n\tinet 100.101.102.103 --> 100.101.102.103 netmask 0xffffffff\nen7: flags=8863<UP> mtu 1500\n\tinet 169.254.3.4 netmask 0xffff0000 broadcast 169.254.255.255\nen9: flags=8863<UP> mtu 1500\n\tinet 10.1.2.3 netmask 0xffffff00\n' > "$C/ifconfig"
printf '   route to: default\ndestination: default\n       mask: default\n    gateway: 192.168.1.1\n  interface: en0\n      flags: <UP,GATEWAY,DONE,STATIC,PRCLONING>\n' > "$C/route"
printf 'Hardware Port: Wi-Fi\nDevice: en0\nEthernet Address: aa:bb:cc:dd:ee:ff\n\nHardware Port: Thunderbolt Ethernet Slot 1\nDevice: en1\nEthernet Address: aa:bb:cc:dd:ee:01\n\nHardware Port: Thunderbolt Bridge\nDevice: bridge0\nEthernet Address: N/A\n' > "$C/networksetup"

export WN_TEST_CTL="$C" WN_TEST_ENV="$R/.env" WN_ROOT="$R" ENV_FILE="$R/.env" RUN_DIR="$R/run"
export PATH="$B:$PATH" WN_HEALTH_TIMEOUT=1 WN_POLL_SEC=0.2 WN_RECOVER_WAIT=0 SETUP_UNAME_S=Linux
# the shell's own network values must never reach compose (it would read them before .env)
export COMPOSE_FILE=evil.yml WYOMING_BIND=6.6.6.6 WYOMING_PORTS=1-2 WYOMING_PUBLISHED=1
mkdir -p "$R/run/helper"

wn() { sh "$R/worker/wyoming-network.sh" "$@"; }
# a VAR=x prefix on a shell function sticks after the call in bash's sh mode (macOS /bin/sh): use env + sh
WNS="$R/worker/wyoming-network.sh"

ORIG='# Whisper ASR settings
WORKER_TOKEN=tok-0123456789abcdef
TZ=Asia/Dubai
#COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml
WYOMING_BIND=127.0.0.1
SETUP_MODE=full'

reset() {  # [.env content]: a fresh scratch .env, the app running on it, no journal/backup, empty call logs
  printf '%s\n' "${1:-$ORIG}" > "$R/.env"; chmod 600 "$R/.env"
  cp "$R/.env" "$T/orig.env"; cp "$R/.env" "$C/live.env"
  rm -f "$R/.env.wyoming-backup" "$R/run/helper/wyoming-network.journal" "$C"/up-fail* "$C/sick-bind" "$C/http" \
    "$C/app-down" "$C/not-running" "$C/ports-missing" "$C/render-ip" "$C/config-fail" "$C/no-compose" \
    "$C/docker-down" "$C/live9000" "$C/no-container" "$C/rendered.env"
  echo app > "$C/services"; : > "$C/ss"; : > "$C/lsof"; : > "$C/docker.calls"; : > "$C/curl.calls"
}

apply() {  # mode bind ports id: save, restart, check (stops at the first failure) -> $T/out, rc in $rc
  : > "$T/out"; rc=0
  for s in save restart check; do
    env WN_MODE="$1" WN_BIND="$2" WN_PORTS="$3" WN_ID="$4" sh "$WNS" step "$s" >> "$T/out" 2>&1 || { rc=1; return 0; }
  done
}

ups() { grep -c ' up -d ' "$C/docker.calls" | tr -d ' '; }
unchanged() { cmp -s "$R/.env" "$T/orig.env"; }
code_is() { grep -qx "ERROR_CODE $1" "$T/out"; }
refused() {  # name mode bind ports code: refused before any write
  reset; apply "$2" "$3" "$4" net-refuse1; want=$5
  check "refused before writing: $1 -> $5" \
    '[ "$rc" = 1 ] && code_is "$want" && unchanged && [ ! -e "$R/.env.wyoming-backup" ] && [ ! -e "$R/run/helper/wyoming-network.journal" ] && [ "$(ups)" = 0 ]' \
    "rc=$rc $(cat "$T/out")"
}

iflines() { cat "$C/ip-addr"; }
ORIG_IPADDR=$(cat "$C/ip-addr")
no_tmp() { ! ls -a "$R" | grep -q '\.wn\.' && ! ls -a "$R" | grep -q 'wyoming-backup\.tmp'; }

# ---------------------------------------------------------------- recover: the bind-gone wait (WN_RECOVER_WAIT)
GONE="$(printf '%s\n' 'WORKER_TOKEN=t' '# Network access (set from the console)' 'COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' 'WYOMING_BIND=192.168.1.77' 'WYOMING_PORTS=10310-10319')"
reset "$GONE"
s0=$(date +%s); out=$(env WN_RECOVER_WAIT=4 sh "$WNS" recover 2>&1); s1=$(date +%s)
check "recover: waits WN_RECOVER_WAIT (4 s here) before the fallback" \
  '[ $((s1 - s0)) -ge 4 ] && has "$R/.env" "^WYOMING_BIND=127.0.0.1$" && [ "$(ups)" = 1 ]' "took $((s1 - s0)) s; $out"
reset "$GONE"
( sleep 1; printf '%s\n' "12: enp9s0    inet 192.168.1.77/24 brd 192.168.1.255 scope global enp9s0" >> "$C/ip-addr" ) &
out=$(env WN_RECOVER_WAIT=6 sh "$WNS" recover 2>&1); wait
check "recover: the address coming back during the wait (slow DHCP at boot) -> no fallback, no restart" \
  'unchanged && [ "$(ups)" = 0 ]' "$out $(cat "$R/.env")"
printf '%s\n' "$ORIG_IPADDR" > "$C/ip-addr"
reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' 'WYOMING_BIND=127.0.0.1')"
s0=$(date +%s); out=$(env WN_RECOVER_WAIT=20 sh "$WNS" recover 2>&1); s1=$(date +%s)
check "recover: a 127.0.0.1 bind never waits" '[ $((s1 - s0)) -le 1 ] && unchanged && [ "$(ups)" = 0 ]' "$out"
reset "$(printf '%s\n' 'WORKER_TOKEN=t' '#COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' 'WYOMING_BIND=192.168.1.77')"
s0=$(date +%s); out=$(env WN_RECOVER_WAIT=20 sh "$WNS" recover 2>&1); s1=$(date +%s)
check "recover: no override in .env -> a stale WYOMING_BIND is left alone, no wait" \
  '[ $((s1 - s0)) -le 1 ] && unchanged && [ "$(ups)" = 0 ]' "$out"
reset "$GONE"; touch "$C/no-container"
out=$(env WN_RECOVER_WAIT=0 sh "$WNS" recover 2>&1)
check "recover: fallback without a container writes .env only, no temp file left" \
  'has "$R/.env" "^WYOMING_BIND=127.0.0.1$" && [ "$(ups)" = 0 ] && no_tmp && [ "$(grep -c "^WYOMING_BIND=" "$R/.env")" = 1 ]' "$out"
reset "$GONE"; touch "$C/up-fail"
out=$(env WN_RECOVER_WAIT=0 sh "$WNS" recover 2>&1); rrc=$?
check "recover: fallback when the app won't start says run make up (and the helper still starts: rc 0)" \
  '[ "$rrc" = 0 ] && echo "$out" | grep -q "run make up" && has "$R/.env" "^WYOMING_BIND=127.0.0.1$"' "rc=$rrc $out"

# ---------------------------------------------------------------- Darwin: whole applies
SETUP_UNAME_S=Darwin; export SETUP_UNAME_S
reset; apply lan 192.168.1.50 10310-10319 net-macok01
check "darwin: a LAN apply on en0 (Wi-Fi) succeeds end to end" \
  '[ "$rc" = 0 ] && has "$R/.env" "^WYOMING_BIND=192.168.1.50$" && [ "$(ups)" = 1 ]' "$(cat "$T/out")"
apply local 127.0.0.1 10310-10319 net-macoff1
check "darwin: Turn off -> 127.0.0.1, override kept" \
  '[ "$rc" = 0 ] && has "$R/.env" "^WYOMING_BIND=127.0.0.1$" && has "$R/.env" "compose.wyoming.yml"' "$(cat "$T/out")"
refused "darwin: bridge100 (Docker/VM)" lan 192.168.64.1 10310-10319 bind_not_usable
refused "darwin: utun4 (VPN)" lan 100.101.102.103 10310-10319 bind_not_usable
refused "darwin: link-local en7" lan 169.254.3.4 10310-10319 bind_not_usable
refused "darwin: not on this Mac" lan 192.168.1.99 10310-10319 bind_not_on_host
reset; printf 'COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\nnc 4242 you 3u IPv4 0x1 0t0 TCP 127.0.0.1:10311 (LISTEN)\n' > "$C/lsof"
apply lan 192.168.1.50 10310-10319 net-macbz01
check "darwin: a listener on 127.0.0.1 only does not block a LAN bind" '[ "$rc" = 0 ]' "$(cat "$T/out")"
reset; printf 'COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\nnc 4242 you 3u IPv4 0x1 0t0 TCP 127.0.0.1:10311 (LISTEN)\n' > "$C/lsof"
apply local 127.0.0.1 10310-10319 net-macbz02
check "darwin: ...but blocks a 127.0.0.1 bind" '[ "$rc" = 1 ] && code_is port_in_use && unchanged' "$(cat "$T/out")"
SETUP_UNAME_S=Linux; export SETUP_UNAME_S

# ---------------------------------------------------------------- .env edge cases
reset; printf 'WORKER_TOKEN=t\nAPP_BIND=0.0.0.0\nAPP_HOST_PORT=9005\nSETUP_MODE=full' > "$R/.env"; chmod 600 "$R/.env"
cp "$R/.env" "$T/orig.env"; cp "$R/.env" "$C/live.env"; echo 0.0.0.0:9005 > "$C/live9000"; echo 0.0.0.0 > "$C/render-ip"
sed -i.bak 's/"published": "9000"/"published": "9005"/' "$B/docker" 2>/dev/null; rm -f "$B/docker.bak"
apply lan 192.168.1.50 10310-10319 net-envnl01
check ".env without a final newline: last key kept intact, block on its own lines" \
  '[ "$rc" = 0 ] && grep -qx "SETUP_MODE=full" "$R/.env" && grep -qx "WYOMING_BIND=192.168.1.50" "$R/.env"' "$(cat "$T/out"; cat -A "$R/.env" 2>/dev/null || cat "$R/.env")"
check ".env: APP_BIND=0.0.0.0 and APP_HOST_PORT=9005 kept as they were (never rewritten)" \
  'grep -qx "APP_BIND=0.0.0.0" "$R/.env" && grep -qx "APP_HOST_PORT=9005" "$R/.env" && [ "$(grep -c "^APP_" "$R/.env")" = 2 ]'
sed -i.bak 's/"published": "9005"/"published": "9000"/' "$B/docker" 2>/dev/null; rm -f "$B/docker.bak"
CR=$(printf '\r')
reset "$(printf 'WORKER_TOKEN=t%s\nWYOMING_BIND=10.0.0.5%s\nTZ=Asia/Dubai%s' "$CR" "$CR" "$CR")"
apply lan 192.168.1.50 10310-10319 net-envcr01
check ".env with CRLF: the old WYOMING_BIND line is replaced, other CRLF lines kept byte for byte" \
  '[ "$rc" = 0 ] && [ "$(grep -c "^WYOMING_BIND=" "$R/.env")" = 1 ] && grep -q "^WORKER_TOKEN=t$CR\$" "$R/.env" && grep -q "^TZ=Asia/Dubai$CR\$" "$R/.env"' "$(od -c "$R/.env" | head -20)"
LOOK='WORKER_TOKEN=t
WYOMING_BIND_NOTE=keep-me
MY_COMPOSE_FILE=keep.yml
WYOMING_PORTS_OLD=1-2
WYOMING_LISTEN_HOST=0.0.0.0
# Network access (set from the console)
COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml
WYOMING_BIND=127.0.0.1
WYOMING_PORTS=10310-10319
COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml
WYOMING_PORTS=10310-10319
LAST=1'
reset "$LOOK"
apply lan 192.168.1.50 10320-10329 net-envlk01 2>/dev/null
apply lan 192.168.1.50 10330-10339 net-envlk02
check ".env: look-alike keys kept, duplicates of ours collapsed to one block, order of others kept" \
  '[ "$rc" = 0 ] && [ "$(grep -v -E "^(COMPOSE_FILE|WYOMING_BIND|WYOMING_PORTS)=|^# Network access" "$R/.env")" = "$(printf "%s\n" WORKER_TOKEN=t WYOMING_BIND_NOTE=keep-me MY_COMPOSE_FILE=keep.yml WYOMING_PORTS_OLD=1-2 WYOMING_LISTEN_HOST=0.0.0.0 LAST=1)" ] && [ "$(grep -c "^COMPOSE_FILE=" "$R/.env")" = 1 ] && [ "$(grep -c "^WYOMING_PORTS=" "$R/.env")" = 1 ] && [ "$(grep -c "^# Network access" "$R/.env")" = 1 ] && grep -qx "WYOMING_PORTS=10330-10339" "$R/.env"' \
  "$(cat "$T/out"; cat "$R/.env")"
check ".env: no temp file left after a good apply" 'no_tmp'
reset; echo 192.168.1.50 > "$C/up-fail-bind"; apply lan 192.168.1.50 10310-10319 net-envtm01
check ".env: no temp file left after a rollback" '[ "$rc" = 1 ] && no_tmp && unchanged'
reset; apply lan 192.168.1.50 1000-1010 net-envtm02
check ".env: no temp file left after a refusal" '[ "$rc" = 1 ] && no_tmp && unchanged'
reset; chmod 644 "$R/.env"; apply lan 192.168.1.50 10310-10319 net-envpm01
check ".env: a 644 .env ends 600 (written via a 600 temp + mv, never world-readable)" \
  '[ "$rc" = 0 ] && [ "$(perm "$R/.env")" = "-rw-------" ] && [ "$(perm "$R/.env.wyoming-backup")" = "-rw-------" ]'

# ---------------------------------------------------------------- journals
reset
printf '{"id": "net-older0001", "backup": "%s", "app_port": "127.0.0.1:9000"}\n' "$R/.env.wyoming-backup" > "$R/run/helper/wyoming-network.journal"
: > "$T/out"; env WN_MODE=lan WN_BIND=192.168.1.50 WN_PORTS=10310-10319 WN_ID=net-newer0001 sh "$WNS" step restart > "$T/out" 2>&1; rc=$?
check "journal: restart with another action's journal does nothing" '[ "$rc" = 0 ] && [ "$(ups)" = 0 ] && has "$T/out" "nothing changed"'
apply lan 192.168.1.50 10310-10319 net-newer0002
check "journal: a new apply takes over a stale journal and clears it" \
  '[ "$rc" = 0 ] && [ ! -e "$R/run/helper/wyoming-network.journal" ] && [ "$(ups)" = 1 ]' "$(cat "$T/out")"
reset; echo 127.0.0.1:9001 > "$C/live9000"
: > "$T/out"; env WN_MODE=lan WN_BIND=192.168.1.50 WN_PORTS=10310-10319 WN_ID=net-port0001 sh "$WNS" step save >> "$T/out" 2>&1
check "the :9000 guard: the live publish differing from the rendered one refuses before writing" \
  'code_is app_port_would_change && unchanged' "$(cat "$T/out")"

# ---------------------------------------------------------------- recover after an interrupted save (helper stopped)
reset
: > "$T/out"; env WN_MODE=lan WN_BIND=192.168.1.50 WN_PORTS=10310-10319 WN_ID=net-intr0001 sh "$WNS" step save > "$T/out" 2>&1
: > "$C/docker.calls"                       # killed here: .env + journal written, the app still runs the old .env
out=$(wn recover 2>&1)
check "BUG? recover after save-but-no-restart: .env and the running app agree afterwards (restored or recreated)" \
  'unchanged || [ "$(ups)" -ge 1 ]' "recover said: $out | .env WYOMING_BIND=$(sed -n "s/^WYOMING_BIND=//p" "$R/.env") live=$(sed -n "s/^WYOMING_BIND=//p" "$C/live.env") ups=$(ups)"

# ---------------------------------------------------------------- ports: the LM Studio proxy port and parity
reset; echo "LISTEN 0 4096 192.168.1.50:10320 0.0.0.0:*" > "$C/ss"
: > "$T/out"; env WN_MODE=lan WN_BIND=192.168.1.50 WN_PORTS=10310-10319 WN_ID=net-pxy0001 sh "$WNS" step preflight > "$T/out" 2>&1; rc=$?
check "BUG? preflight: the LM proxy port (LM_PROXY_PORT, published on the same bind) busy on the new bind is caught" \
  '[ "$rc" = 1 ] && code_is port_in_use' "rc=$rc (preflight passed; compose up would fail on :10320 and roll back) $(cat "$T/out")"
reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'LM_PROXY_PORT=10330')"
apply lan 192.168.1.50 10325-10334 net-pxy0002
check "a range holding a moved LM_PROXY_PORT (10330) is refused" '[ "$rc" = 1 ] && code_is bad_ports && has "$T/out" "port 10330"' "$(cat "$T/out")"
reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'LM_PROXY_PORT=10330')"
apply lan 192.168.1.50 10315-10324 net-pxy0003
check "PARITY? with LM_PROXY_PORT=10330 the app no longer reserves 10320; the helper should accept 10315-10324 too" \
  '[ "$rc" = 0 ]' "rc=$rc $(grep ERROR "$T/out")"

# ---------------------------------------------------------------- interfaces: 0.0.0.0 is never offered
printf '%s\n' "$ORIG_IPADDR" "13: eth2    inet 0.0.0.0/32 scope global eth2" > "$C/ip-addr"
out=$(wn interfaces)
check "interfaces: an interface showing 0.0.0.0 is left out" '! echo "$out" | grep -q "\"0.0.0.0\""' "$out"
printf '%s\n' "$ORIG_IPADDR" > "$C/ip-addr"
printf '%s\n' "$ORIG_IPADDR" "14: eth3    inet 192.168.1.60/24 scope global eth3" "15: eth3    inet 192.168.1.60/24 scope global secondary eth3" > "$C/ip-addr"
out=$(wn interfaces)
check "interfaces: a JSON array that parses (one row per line, no trailing comma)" \
  'printf "%s" "$out" | grep -q "^\[{.*}\]$" && ! printf "%s" "$out" | grep -q ", \]"' "$out"
printf '%s\n' "$ORIG_IPADDR" > "$C/ip-addr"

# ---------------------------------------------------------------- the :9000 guard with compose's real renderer
if [ -n "$REAL_DOCKER" ] && "$REAL_DOCKER" compose version >/dev/null 2>&1; then
  SRCROOT=$(cd "$(dirname "$SRC")/.." && pwd)
  cp "$SRCROOT/docker-compose.yml" "$R/docker-compose.yml"; cp "$SRCROOT/deploy/compose.wyoming.yml" "$R/deploy/compose.wyoming.yml"
  B2="$T/bin2"; mkdir -p "$B2"
  cat > "$B2/docker" <<EOW
#!/bin/sh
case "\$*" in
  "compose version"|*" config --format json") exec "$REAL_DOCKER" "\$@" ;;
esac
exec "$B/docker" "\$@"
EOW
  chmod +x "$B2/docker"
  realapply() { : > "$T/out"; env WN_DOCKER="$B2/docker" WN_MODE=lan WN_BIND=192.168.1.50 WN_PORTS=10310-10319 WN_ID=$1 sh "$WNS" step preflight > "$T/out" 2>&1; rc=$?; }
  reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'APP_IMAGE=whisper-asr-app:latest')"; realapply net-real0001
  check "real compose: a plain .env passes the :9000 guard (127.0.0.1:9000 stays)" '[ "$rc" = 0 ]' "$(cat "$T/out")"
  reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'APP_BIND=${WYOMING_BIND}')"; realapply net-real0002
  # compose's dotenv only interpolates from lines above; our block is always appended last, so this resolves empty
  check "real compose: APP_BIND=\${WYOMING_BIND} above our block resolves empty -> :9000 stays on 127.0.0.1 (guard agrees)" \
    '[ "$rc" = 0 ] && has "$T/out" "the app stays on 127.0.0.1:9000"' "$(cat "$T/out")"
  reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'APP_BIND=${WYOMING_BIND:-0.0.0.0}')"; realapply net-real0005
  check "real compose: APP_BIND=\${WYOMING_BIND:-0.0.0.0} (would publish :9000 on every address) is refused" \
    '[ "$rc" = 1 ] && code_is app_port_would_change && unchanged' "$(cat "$T/out")"
  reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'APP_HOST_PORT=${WYOMING_PORTS%%-*}')"; realapply net-real0003
  check "real compose: an APP_HOST_PORT that would change is refused (or compose can't read it)" \
    '[ "$rc" = 1 ] && unchanged' "$(cat "$T/out")"
  reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'APP_BIND=0.0.0.0')"; realapply net-real0004
  check "real compose: .env already says APP_BIND=0.0.0.0 while the app runs on 127.0.0.1 -> refused" \
    '[ "$rc" = 1 ] && code_is app_port_would_change' "$(cat "$T/out")"
else
  echo "skip real compose: no docker compose here (the Mac host runs these)"
fi

echo "wyoming-network QA: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
