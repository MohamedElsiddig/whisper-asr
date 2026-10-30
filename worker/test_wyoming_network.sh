#!/bin/sh
# Tests for worker/wyoming-network.sh (P10 MW3, the Wyoming network switch). POSIX sh; everything runs in a scratch
# repo with a scratch .env and stubbed docker / ip / ifconfig / route / networksetup / ss / lsof / curl, so no real
# container, network setting or .env is touched. Run by worker/test_host_helper.sh (make helper-test).
#   sh worker/test_wyoming_network.sh
set -u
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
case "$*" in "port "*) if [ -f "$C/port-fail" ]; then exit 1; fi ;; esac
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
  "info") [ -f "$C/no-info" ] && exit 1; exit 0 ;;
  *" up -d "*)
    b=$(envval WYOMING_BIND "$WN_TEST_ENV")
    if [ -f "$C/up-hang-bind" ] && [ "$b" = "$(cat "$C/up-hang-bind")" ]; then echo $$ > "$C/up-hang.pid"; sleep 30; exit 0; fi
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
      i=${p%-*}; while [ "$i" -le "${p#*-}" ]; do
        echo "$i/tcp -> $b:$i"; [ "$b" = 0.0.0.0 ] && echo "$i/tcp -> [::]:$i"   # Docker's IPv6 twin
        i=$((i + 1)); done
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
    "$C/docker-down" "$C/live9000" "$C/no-container" "$C/rendered.env" "$C/no-info" "$C/up-hang-bind" "$C/port-fail"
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

# --- interfaces: Linux ---
reset
out=$(wn interfaces)
check "linux: one JSON array" 'printf "%s" "$out" | head -c 1 | grep -q "\[" && printf "%s" "$out" | tail -c 1 | grep -q "\]"' "$out"
check "linux: wl* is wifi and carries the default route" \
  'echo "$out" | grep -q "{\"address\": \"192.168.1.50\", \"iface\": \"wlp3s0\", \"kind\": \"wifi\", \"default\": true}"' "$out"
check "linux: en* is ethernet, not default" 'echo "$out" | grep -q "\"192.168.1.51\", \"iface\": \"enp4s0\", \"kind\": \"ethernet\", \"default\": false"' "$out"
for pair in 172.17.0.1:docker 172.18.0.1:docker 192.168.122.1:docker 100.100.1.2:vpn 10.8.0.2:vpn \
            169.254.10.20:link_local 10.0.0.5:other 100.64.0.9:vpn; do
  a=${pair%%:*}; k=${pair#*:}
  check "linux: $a is $k" 'echo "$out" | grep -q "\"address\": \"$a\", \"iface\": \"[^\"]*\", \"kind\": \"$k\""' "$out"
done
check "linux: loopback is left out" '! echo "$out" | grep -q "127.0.0.1"'

# --- interfaces: macOS ---
out=$(env SETUP_UNAME_S=Darwin sh "$WNS" interfaces)
check "darwin: en0 (Wi-Fi port) is wifi + default" \
  'echo "$out" | grep -q "{\"address\": \"192.168.1.50\", \"iface\": \"en0\", \"kind\": \"wifi\", \"default\": true}"' "$out"
check "darwin: en1 (Thunderbolt Ethernet port) is ethernet" 'echo "$out" | grep -q "\"192.168.1.52\", \"iface\": \"en1\", \"kind\": \"ethernet\""' "$out"
check "darwin: bridge* is docker, utun* vpn, 169.254 link_local, an unknown port other" \
  'echo "$out" | grep -q "\"iface\": \"bridge100\", \"kind\": \"docker\"" && echo "$out" | grep -q "\"iface\": \"utun4\", \"kind\": \"vpn\"" && echo "$out" | grep -q "\"iface\": \"en7\", \"kind\": \"link_local\"" && echo "$out" | grep -q "\"iface\": \"en9\", \"kind\": \"other\""' "$out"
check "darwin: loopback is left out" '! echo "$out" | grep -q "127.0.0.1"'

# --- env-json ---
reset
check "env-json without the override" '[ "$(wn env-json)" = "{\"override\": false, \"bind\": \"127.0.0.1\", \"ports\": null}" ]' "$(wn env-json)"

# --- a LAN apply: the .env edit ---
reset
apply lan 192.168.1.50 10310-10319 net-apply01
EXP="$T/expected.env"
printf '%s\n' '# Whisper ASR settings' 'WORKER_TOKEN=tok-0123456789abcdef' 'TZ=Asia/Dubai' \
  '#COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' 'SETUP_MODE=full' \
  '# Network access (set from the console)' 'COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' \
  'WYOMING_BIND=192.168.1.50' 'WYOMING_PORTS=10310-10319' > "$EXP"
check "apply: succeeds" '[ "$rc" = 0 ] && has "$T/out" "Home Assistant can reach 192.168.1.50:10310-10319"' "$(cat "$T/out")"
check "apply: .env is exactly the old lines (commented ones kept) + one block" 'cmp -s "$R/.env" "$EXP"' "$(diff "$EXP" "$R/.env")"
check "apply: .env stays 600" '[ "$(perm "$R/.env")" = "-rw-------" ]' "$(perm "$R/.env")"
check "apply: never writes APP_BIND or APP_HOST_PORT" '! grep -q "^APP_BIND\|^APP_HOST_PORT" "$R/.env"'
check "apply: the backup is the old .env, 600, next to .env (not under run/)" \
  'cmp -s "$R/.env.wyoming-backup" "$T/orig.env" && [ "$(perm "$R/.env.wyoming-backup")" = "-rw-------" ]'
check "apply: the journal is gone after the check" '[ ! -e "$R/run/helper/wyoming-network.journal" ]'
check "apply: one recreate, exactly up -d --no-deps --no-build --pull never app" \
  '[ "$(ups)" = 1 ] && grep " up -d " "$C/docker.calls" | grep -q "^compose --project-directory $R up -d --no-deps --no-build --pull never app|"' "$(cat "$C/docker.calls")"
check "apply: compose never sees the shell's COMPOSE_FILE / WYOMING_* (env -u)" \
  '! grep -v "^port \|^inspect \|^compose version|" "$C/docker.calls" | grep -v "COMPOSE_FILE=<unset>|WYOMING_BIND=<unset>|WYOMING_PORTS=<unset>|WYOMING_PUBLISHED=<unset>$" | grep -q .' "$(cat "$C/docker.calls")"
check "apply: never --build, --profile tts, down, --remove-orphans or another service" \
  '! grep -E -- " --build| --profile tts|tts-paradee| down| --remove-orphans| -v " "$C/docker.calls" | grep -q .' "$(cat "$C/docker.calls")"
check "apply: the :9000 guard rendered the new .env with -f for both files" \
  'has "$C/rendered.env" "^WYOMING_BIND=192.168.1.50$" && grep -q -- "-f $R/docker-compose.yml -f $R/deploy/compose.wyoming.yml config --format json" "$C/docker.calls"'
check "apply: the health check asked /v1/models on the live :9000" 'has "$C/curl.calls" "http://127.0.0.1:9000/v1/models"'
check "apply: app-tls is not touched when it is not running" '! has "$C/docker.calls" "restart app-tls"'
check "env-json after the apply" '[ "$(wn env-json)" = "{\"override\": true, \"bind\": \"192.168.1.50\", \"ports\": \"10310-10319\"}" ]' "$(wn env-json)"

# idempotent: the same values again -> already applied, nothing written or restarted
cp "$R/.env" "$T/applied.env"; : > "$C/docker.calls"; cp "$R/.env.wyoming-backup" "$T/backup.before"
apply lan 192.168.1.50 10310-10319 net-apply02
check "same settings again: already applied, no restart, .env byte-identical" \
  '[ "$rc" = 0 ] && has "$T/out" "already applied" && [ "$(ups)" = 0 ] && cmp -s "$R/.env" "$T/applied.env"' "$(cat "$T/out")"
check "same settings again: no new backup" 'cmp -s "$R/.env.wyoming-backup" "$T/backup.before"'

# Turn off = 127.0.0.1, the publish kept
: > "$C/docker.calls"
apply local 127.0.0.1 10310-10319 net-off0001
check "turn off: WYOMING_BIND=127.0.0.1, the override kept, one restart" \
  '[ "$rc" = 0 ] && has "$R/.env" "^WYOMING_BIND=127.0.0.1$" && has "$R/.env" "^COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml$" && [ "$(grep -c "^# Network access" "$R/.env")" = 1 ] && [ "$(ups)" = 1 ]' "$(cat "$R/.env")"

# app-tls running: restarted after the check (and only then)
reset; printf 'app\napp-tls\n' > "$C/services"
apply lan 192.168.1.50 10310-10319 net-tls0001
check "app-tls running: restarted with --profile tls" '[ "$rc" = 0 ] && has "$C/docker.calls" "^compose --project-directory $R --profile tls restart app-tls|"' "$(cat "$C/docker.calls")"

# --- COMPOSE_FILE handling ---
reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'COMPOSE_FILE=docker-compose.yml:extra.yml')"
apply lan 192.168.1.50 10310-10319 net-cf00001
check "COMPOSE_FILE: existing entries kept, the override added once at the end" \
  'has "$R/.env" "^COMPOSE_FILE=docker-compose.yml:extra.yml:deploy/compose.wyoming.yml$" && [ "$(grep -c "^COMPOSE_FILE=" "$R/.env")" = 1 ]' "$(cat "$R/.env")"
reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'COMPOSE_FILE=extra.yml:deploy/compose.wyoming.yml')"
apply lan 192.168.1.50 10310-10319 net-cf00002
check "COMPOSE_FILE: docker-compose.yml first, the override not doubled" \
  'has "$R/.env" "^COMPOSE_FILE=docker-compose.yml:extra.yml:deploy/compose.wyoming.yml$"' "$(cat "$R/.env")"
reset "$(printf '%s\n' 'COMPOSE_PATH_SEPARATOR=,' 'COMPOSE_FILE=docker-compose.yml,extra.yml')"
apply lan 192.168.1.50 10310-10319 net-cf00003
check "COMPOSE_FILE: COMPOSE_PATH_SEPARATOR is respected" \
  'has "$R/.env" "^COMPOSE_FILE=docker-compose.yml,extra.yml,deploy/compose.wyoming.yml$"' "$(cat "$R/.env")"

# --- refusals before any write ---
refused "an address that is not on this machine (a placeholder)" lan 192.168.1.99 10310-10319 bind_not_on_host
refused "a Docker bridge" lan 172.17.0.1 10310-10319 bind_not_usable
refused "a VPN (tailscale0)" lan 100.100.1.2 10310-10319 bind_not_usable
refused "a WireGuard address" lan 10.8.0.2 10310-10319 bind_not_usable
refused "0.0.0.0" lan 0.0.0.0 10310-10319 bind_not_usable
refused "an IPv6 address" lan "fe80::1" 10310-10319 bad_request
refused "an octet above 255" lan 256.1.1.1 10310-10319 bad_request
refused "a leading zero" lan 192.168.1.050 10310-10319 bad_request
refused "local with a LAN address" local 192.168.1.50 10310-10319 bad_request
refused "an unknown mode" world 192.168.1.50 10310-10319 bad_request
reset
apply lan "1.2.3.4;touch $T/pwned" 10310-10319 net-inject1
check "an injected address is refused and never run" '[ "$rc" = 1 ] && code_is bad_request && [ ! -e "$T/pwned" ] && unchanged'
apply lan 192.168.1.50 "10310-10319;touch $T/pwned2" net-inject2
check "injected ports are refused and never run" '[ "$rc" = 1 ] && code_is bad_ports && [ ! -e "$T/pwned2" ] && unchanged'
refused "ports below 1024" lan 192.168.1.50 1000-1010 bad_ports
refused "ports above 65535" lan 192.168.1.50 65530-65540 bad_ports
refused "from above to" lan 192.168.1.50 10319-10310 bad_ports
refused "more than 128 ports" lan 192.168.1.50 20000-20128 bad_ports
refused "a range holding 9000" lan 192.168.1.50 8995-9005 bad_ports
refused "a range holding the proxy port 10320" lan 192.168.1.50 10315-10325 bad_ports
reset
apply lan 192.168.1.50 10200-10219 net-10200001
check "30 Oct: a range from 10200 (HA's usual Wyoming ports) is accepted" '[ "$rc" = 0 ] && grep -qx "WYOMING_PORTS=10200-10219" "$R/.env"' "$(cat "$T/out")"
reset
apply lan 192.168.1.50 10200-10302 net-10200302
check "30 Oct: HA's 10200-10302 (103 ports, under the 128 cap; 10320 and 10400 outside) is accepted" '[ "$rc" = 0 ] && grep -qx "WYOMING_PORTS=10200-10302" "$R/.env"' "$(cat "$T/out")"
reset; echo "LISTEN 0 4096 0.0.0.0:10200 0.0.0.0:*" > "$C/ss"
apply lan 192.168.1.50 10200-10219 net-10200002
check "30 Oct: ...but a busy 10200 (an old Piper still running) is refused as port_in_use" '[ "$rc" = 1 ] && code_is port_in_use && has "$T/out" "port 10200 is already in use" && unchanged' "$(cat "$T/out")"
reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'LM_PROXY_PORT=10210')"
apply lan 192.168.1.50 10200-10219 net-10200003
check "30 Oct: a 10200 range holding LM_PROXY_PORT is refused" '[ "$rc" = 1 ] && code_is bad_ports && has "$T/out" "port 10210 is reserved" && unchanged' "$(cat "$T/out")"
reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'APP_HOST_PORT=8010')"
apply lan 192.168.1.50 8005-8015 net-apphost1
check "refused before writing: a range holding APP_HOST_PORT from .env" '[ "$rc" = 1 ] && code_is bad_ports && has "$T/out" "port 8010 is reserved" && unchanged' "$(cat "$T/out")"
reset; echo "LISTEN 0 4096 0.0.0.0:10312 0.0.0.0:*" > "$C/ss"
apply lan 192.168.1.50 10310-10319 net-busy0001
check "refused before writing: a busy port is named" '[ "$rc" = 1 ] && code_is port_in_use && has "$T/out" "port 10312 is already in use" && unchanged && [ "$(ups)" = 0 ]' "$(cat "$T/out")"
reset; printf '%s\n' "LISTEN 0 4096 192.168.1.50:10313 0.0.0.0:*" > "$C/ss"
apply lan 192.168.1.50 10310-10319 net-busy0002
check "refused: a port busy on the very address" '[ "$rc" = 1 ] && code_is port_in_use && has "$T/out" "port 10313"'
reset; printf '%s\n' "COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml" "WYOMING_BIND=127.0.0.1" > "$T/e"
reset "$(cat "$T/e")"; printf '%s\n' "LISTEN 0 4096 127.0.0.1:10311 0.0.0.0:*" "LISTEN 0 4096 192.168.1.51:10312 0.0.0.0:*" > "$C/ss"
apply lan 192.168.1.50 10310-10319 net-busy0003
check "ports our own app publishes now (and other addresses) are not a conflict" '[ "$rc" = 0 ]' "$(cat "$T/out")"
reset; SETUP_UNAME_S=Darwin; export SETUP_UNAME_S
printf 'COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME\nnc 4242 you 3u IPv4 0x1 0t0 TCP *:10314 (LISTEN)\n' > "$C/lsof"
apply lan 192.168.1.50 10310-10319 net-busymac1
check "darwin: a busy port from lsof is named" '[ "$rc" = 1 ] && code_is port_in_use && has "$T/out" "port 10314" && unchanged' "$(cat "$T/out")"
SETUP_UNAME_S=Linux; export SETUP_UNAME_S
reset; echo 0.0.0.0 > "$C/render-ip"
apply lan 192.168.1.50 10310-10319 net-9000001
check "refused before writing: the app's :9000 publish would change" '[ "$rc" = 1 ] && code_is app_port_would_change && unchanged && [ "$(ups)" = 0 ]' "$(cat "$T/out")"
reset; touch "$C/config-fail"
apply lan 192.168.1.50 10310-10319 net-cfgfail1
check "refused: compose can't render the new settings" '[ "$rc" = 1 ] && code_is compose_failed && unchanged'
reset; printf 'app-dev\nweb-dev\n' > "$C/services"
apply lan 192.168.1.50 10310-10319 net-dev00001
check "refused before writing: make dev is running" '[ "$rc" = 1 ] && code_is dev_mode && unchanged' "$(cat "$T/out")"
reset; touch "$C/docker-down"
apply lan 192.168.1.50 10310-10319 net-dock0001
check "refused: Docker is not running" '[ "$rc" = 1 ] && code_is docker_missing && unchanged'
reset
: > "$T/out"; env WN_DOCKER="$T/no-docker" WN_MODE=lan WN_BIND=192.168.1.50 WN_PORTS=10310-10319 WN_ID=net-nodock1 sh "$WNS" step save > "$T/out" 2>&1; rc=$?
check "refused: no docker at all" '[ "$rc" = 1 ] && code_is docker_missing && unchanged'

# --- check only (wyoming_network_check): nothing is written ---
reset
: > "$T/out"; env WN_MODE=lan WN_BIND=192.168.1.50 WN_PORTS=10310-10319 WN_ID=net-check01 sh "$WNS" step preflight > "$T/out" 2>&1; rc=$?
check "check only: passes and writes nothing" \
  '[ "$rc" = 0 ] && unchanged && [ ! -e "$R/.env.wyoming-backup" ] && [ ! -e "$R/run/helper/wyoming-network.journal" ] && [ "$(ups)" = 0 ] && ! ls -a "$R" | grep -q "\.wn\."' "$(cat "$T/out")"
echo "LISTEN 0 4096 0.0.0.0:10310 0.0.0.0:*" > "$C/ss"
: > "$T/out"; env WN_MODE=lan WN_BIND=192.168.1.50 WN_PORTS=10310-10319 WN_ID=net-check02 sh "$WNS" step preflight > "$T/out" 2>&1; rc=$?
check "check only: reports a busy port" '[ "$rc" = 1 ] && code_is port_in_use && unchanged'

# --- rollbacks ---
reset; echo 192.168.1.50 > "$C/up-fail-bind"
apply lan 192.168.1.50 10310-10319 net-roll0001
check "compose up fails: .env restored byte-identical, the app recreated on it, rolled_back" \
  '[ "$rc" = 1 ] && code_is rolled_back && unchanged && [ "$(ups)" = 2 ] && cmp -s "$C/live.env" "$T/orig.env"' "rc=$rc $(cat "$T/out")"
check "compose up fails: the message says the previous settings were restored" \
  'grep "^ERROR " "$T/out" | tail -n 1 | grep -q "the previous settings were restored"' "$(cat "$T/out")"
check "compose up fails: the journal is cleared after a good rollback" '[ ! -e "$R/run/helper/wyoming-network.journal" ]'
reset; echo 192.168.1.50 > "$C/sick-bind"
apply lan 192.168.1.50 10310-10319 net-roll0002
check "the app never answers on the new settings: rolled back after the timeout" \
  '[ "$rc" = 1 ] && code_is rolled_back && unchanged && [ "$(ups)" = 2 ] && has "$T/out" "did not answer within 1 s"' "rc=$rc $(cat "$T/out")"
reset; touch "$C/ports-missing"
cp "$T/orig.env" "$T/o"; apply lan 192.168.1.50 10310-10319 net-roll0003
check "the ports are not published: rolled back" '[ "$rc" = 1 ] && code_is rolled_back && unchanged' "$(cat "$T/out")"
reset; touch "$C/up-fail"
apply lan 192.168.1.50 10310-10319 net-roll0004
check "the rollback fails too: rollback_failed, run make up, journal kept, .env restored" \
  '[ "$rc" = 1 ] && code_is rollback_failed && has "$T/out" "run make up" && [ -e "$R/run/helper/wyoming-network.journal" ] && unchanged' "rc=$rc $(cat "$T/out")"

# --- recovery at helper start ---
reset; apply lan 192.168.1.50 10310-10319 net-rec00001          # a good apply, then pretend it was interrupted
cp "$T/orig.env" "$R/.env.wyoming-backup"; chmod 600 "$R/.env.wyoming-backup"
printf '{"id": "net-rec00001", "backup": "%s", "app_port": "127.0.0.1:9000", "bind": "192.168.1.50", "ports": "10310-10319"}\n' "$R/.env.wyoming-backup" > "$R/run/helper/wyoming-network.journal"
: > "$C/docker.calls"
out=$(wn recover 2>&1)
check "recover: the app is healthy on the new settings -> journal cleared, nothing restored" \
  '[ ! -e "$R/run/helper/wyoming-network.journal" ] && has "$R/.env" "^WYOMING_BIND=192.168.1.50$" && [ "$(ups)" = 0 ]' "$out"
printf '{"id": "net-rec00001", "backup": "%s", "app_port": "127.0.0.1:9000", "bind": "192.168.1.50", "ports": "10310-10319"}\n' "$R/.env.wyoming-backup" > "$R/run/helper/wyoming-network.journal"
touch "$C/app-down"; : > "$C/docker.calls"
out=$(wn recover 2>&1)
check "recover: the app is down -> the backup is restored and the app started on it" \
  '[ ! -e "$R/run/helper/wyoming-network.journal" ] && cmp -s "$R/.env" "$T/orig.env" && [ "$(ups)" = 1 ]' "$out"
reset "$(printf '%s\n' 'WORKER_TOKEN=t' '# Network access (set from the console)' 'COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' 'WYOMING_BIND=192.168.1.77' 'WYOMING_PORTS=10310-10319')"
out=$(wn recover 2>&1)
check "recover: a saved address no longer on this machine falls back to 127.0.0.1 and restarts the app" \
  'has "$R/.env" "^WYOMING_BIND=127.0.0.1$" && has "$R/.env" "^WYOMING_PORTS=10310-10319$" && [ "$(ups)" = 1 ] && [ "$(perm "$R/.env")" = "-rw-------" ] && echo "$out" | grep -q "falls back to 127.0.0.1"' "$out $(cat "$R/.env")"
reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' 'WYOMING_BIND=192.168.1.77')"
touch "$C/no-container"
out=$(wn recover 2>&1)
check "recover: with no app container (make down) the .env falls back but nothing is started" \
  'has "$R/.env" "^WYOMING_BIND=127.0.0.1$" && [ "$(ups)" = 0 ]' "$out"
reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' 'WYOMING_BIND=192.168.1.50')"
out=$(wn recover 2>&1)
check "recover: an address still on this machine is left alone" 'unchanged && [ "$(ups)" = 0 ]' "$out"

# --- MW3 fix round ---
ap() { env WN_MODE=lan WN_BIND=192.168.1.50 WN_PORTS=10310-10319 WN_ID="$1" sh "$WNS" step "$2" > "$T/out" 2>&1; rc=$?; }
# W4: .env already differs from what the app runs -> refused, so a rollback can never restore an untested .env
reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' 'WYOMING_BIND=192.168.1.51')"
printf '%s\n' 'WORKER_TOKEN=t' 'COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' 'WYOMING_BIND=127.0.0.1' > "$C/live.env"
ap net-differs1 save
check "W4: .env differing from the running app is refused (env_differs_from_running), nothing written" \
  '[ "$rc" = 1 ] && code_is env_differs_from_running && unchanged && [ ! -e "$R/.env.wyoming-backup" ] && [ "$(ups)" = 0 ]' "$(cat "$T/out")"
# W5: killed after save, before the restart: recover puts the previous .env back (the app never ran the new one)
reset; ap net-saveonly save; : > "$C/docker.calls"
out=$(sh "$WNS" recover 2>&1)
check "W5: save-only then recover -> previous .env restored, no restart, journal gone" \
  'unchanged && [ "$(ups)" = 0 ] && [ ! -e "$R/run/helper/wyoming-network.journal" ] && echo "$out" | grep -q "never ran with"' "$out"
# W1: temp files: none after any outcome, stale ones removed at recover
reset; : > "$R/.env.wn.4242"; : > "$R/.env.wyoming-backup.tmp.4242"; : > "$R/run/helper/wyoming-network.journal.tmp.4242"
sh "$WNS" recover > /dev/null 2>&1
check "W1: recover removes stale .env.wn.* / backup / journal temp files" \
  '! ls -a "$R" | grep -q "\.wn\.\|wyoming-backup\.tmp" && ! ls -a "$R/run/helper" | grep -q "journal\.tmp"'
reset; echo 0.0.0.0 > "$C/render-ip"; ap net-tmpfail1 save
check "W1/S7: a refused preflight leaves no render folder or temp file" \
  '[ "$rc" = 1 ] && ! ls -a "$R" | grep -q "\.wn\." && ! ls "${TMPDIR:-/tmp}" | grep -q "^wyoming-network\.[A-Za-z0-9]*$"' "$(ls "${TMPDIR:-/tmp}")"
# S5: a symlinked .env is refused
reset; mv "$R/.env" "$R/real.env"; ln -s real.env "$R/.env"; ap net-symlink1 save
check "S5: a symlinked .env is refused (env_symlink) and stays a symlink" '[ "$rc" = 1 ] && code_is env_symlink && [ -L "$R/.env" ]' "$(cat "$T/out")"
rm -f "$R/.env"; mv "$R/real.env" "$R/.env"
# item 6: the LM Studio proxy port moves with the bind: checked for a conflict and reserved from .env
reset; echo "LISTEN 0 4096 0.0.0.0:10320 0.0.0.0:*" > "$C/ss"; ap net-proxy001 preflight
check "6: a busy LM_PROXY_PORT (default 10320) on the new bind is refused" '[ "$rc" = 1 ] && code_is port_in_use && has "$T/out" "port 10320"'
reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'LM_PROXY_PORT=10340')"; echo "LISTEN 0 4096 0.0.0.0:10340 0.0.0.0:*" > "$C/ss"; ap net-proxy002 preflight
check "6: ...and a moved LM_PROXY_PORT too" '[ "$rc" = 1 ] && has "$T/out" "port 10340"'
reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'LM_PROXY_PORT=10340')"
apply lan 192.168.1.50 10315-10324 net-proxy003
check "6: with LM_PROXY_PORT moved, 10320 is free for the range (app and helper agree)" '[ "$rc" = 0 ]' "$(cat "$T/out")"
# item 7: interfaces never offer 0.0.0.0, broadcast or multicast
printf '%s\n' "13: eth2    inet 0.0.0.0/32 scope global eth2" "14: eth3    inet 224.0.0.251/32 scope global eth3" \
  "15: eth4    inet 255.255.255.255/32 scope global eth4" "16: eth5    inet 240.0.0.1/4 scope global eth5" >> "$C/ip-addr"
out=$(sh "$WNS" interfaces)
check "7: 0.0.0.0, multicast, broadcast and 240/4 are never listed" \
  '! echo "$out" | grep -q "\"0\.0\.0\.0\"\|\"224\.\|\"255\.255\|\"240\." && echo "$out" | grep -q "192.168.1.50"' "$out"
sed -i.bak '/^1[3-6]: eth[2-5]/d' "$C/ip-addr"; rm -f "$C/ip-addr.bak"
# S2: the bind-gone fallback leaves a marker for the card; a later good apply clears it
reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' 'WYOMING_BIND=192.168.1.77')"
sh "$WNS" recover > /dev/null 2>&1
check "S2: fallback marker names the previous address" 'has "$R/run/helper/wyoming-fallback.json" "\"previous_bind\": \"192.168.1.77\""'
apply lan 192.168.1.50 10310-10319 net-fbclear1
check "S2: a good apply clears the fallback marker" '[ "$rc" = 0 ] && [ ! -e "$R/run/helper/wyoming-fallback.json" ]' "$(cat "$T/out")"
# S3: docker-compose.override.yml (read by compose only while COMPOSE_FILE is unset) stays in the list
reset; : > "$R/docker-compose.override.yml"
apply lan 192.168.1.50 10310-10319 net-overrd01
check "S3: docker-compose.override.yml is kept when COMPOSE_FILE was unset" \
  'has "$R/.env" "^COMPOSE_FILE=docker-compose.yml:docker-compose.override.yml:deploy/compose.wyoming.yml$"' "$(cat "$R/.env")"
rm -f "$R/docker-compose.override.yml"
# S4: compose file names are data: no globbing, each -f quoted
reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'COMPOSE_FILE=docker-compose.yml:extra*.yml')"; : > "$R/extra1.yml"; : > "$R/extra2.yml"
ap net-glob0001 preflight
check "S4: a COMPOSE_FILE entry with * reaches compose literally (one -f, not expanded)" \
  'grep -q -- "-f $R/extra\*.yml -f $R/deploy/compose.wyoming.yml config" "$C/docker.calls" && ! grep -q "extra1.yml" "$C/docker.calls"' "$(grep config "$C/docker.calls")"
rm -f "$R/extra1.yml" "$R/extra2.yml"

# --- MW3 delta review ---
# W1: a hung `docker compose up` is cut off (WN_UP_TIMEOUT) and rolled back instead of hanging the helper
reset; echo 192.168.1.50 > "$C/up-hang-bind"
export WN_UP_TIMEOUT=2; s0=$(date +%s); apply lan 192.168.1.50 10310-10319 net-hang0001; s1=$(date +%s); unset WN_UP_TIMEOUT
check "W1: a hung compose up times out and is rolled back" \
  '[ "$rc" = 1 ] && code_is rolled_back && unchanged && [ $((s1 - s0)) -lt 15 ] && ! kill -0 "$(cat "$C/up-hang.pid")" 2>/dev/null' \
  "took $((s1 - s0)) s $(cat "$T/out")"
# W2: a smaller range on the same bind is not "already live": the exact port set counts
reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' 'WYOMING_BIND=192.168.1.50' 'WYOMING_PORTS=10310-10319')"
env WN_MODE=lan WN_BIND=192.168.1.50 WN_PORTS=10310-10315 WN_ID=net-small001 sh "$WNS" step save > "$T/out" 2>&1
: > "$C/docker.calls"; out=$(sh "$WNS" recover 2>&1)
check "W2: live 10310-10319, saved 10310-10315, killed -> recover restores the old .env (not 'live')" \
  'unchanged && [ "$(ups)" = 0 ] && echo "$out" | grep -q "never ran with"' "$out"
reset "$(printf '%s\n' 'WORKER_TOKEN=t' 'COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' 'WYOMING_BIND=192.168.1.50' 'WYOMING_PORTS=10310-10315')"
printf '%s\n' 'COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' 'WYOMING_BIND=192.168.1.50' 'WYOMING_PORTS=10310-10319' > "$C/live.env"
ap net-small002 preflight
check "W2: .env 10310-10315 while the app publishes 10310-10319 -> env_differs_from_running" \
  '[ "$rc" = 1 ] && code_is env_differs_from_running' "$(cat "$T/out")"
# S1: no override in .env, but the app publishes Wyoming ports
reset; printf '%s\n' 'COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' > "$C/live.env"
ap net-noovr001 preflight
check "S1: .env publishes nothing but the app publishes a range -> env_differs_from_running" \
  '[ "$rc" = 1 ] && code_is env_differs_from_running && unchanged' "$(cat "$T/out")"
# S2: Docker down at recover: the journal waits for the next start, nothing restored
reset; apply lan 192.168.1.50 10310-10319 net-dkdown01
cp "$T/orig.env" "$R/.env.wyoming-backup"; cp "$R/.env" "$T/new.env"
printf '{"id": "net-dkdown01", "backup": "%s", "app_port": "127.0.0.1:9000", "bind": "192.168.1.50", "ports": "10310-10319"}\n' "$R/.env.wyoming-backup" > "$R/run/helper/wyoming-network.journal"
touch "$C/app-down" "$C/no-info"; : > "$C/docker.calls"
out=$(sh "$WNS" recover 2>&1)
check "S2: recover with Docker down keeps the journal and the .env, starts nothing" \
  '[ -e "$R/run/helper/wyoming-network.journal" ] && cmp -s "$R/.env" "$T/new.env" && [ "$(ups)" = 0 ] && echo "$out" | grep -q "Docker is not running"' "$out"

# --- MW3 final review ---
# 1. the timeout wrapper really ends the command: a grandchild holding stdout, a child ignoring TERM
s0=$(date +%s); out=$(sh "$WNS" _tmo 2 sh -c 'echo hi; sleep 20' 2>/dev/null); trc=$?; s1=$(date +%s)
check "tmo: a grandchild holding stdout is ended with its group (rc 124, output kept, ~2 s)" \
  '[ "$trc" = 124 ] && [ "$out" = hi ] && [ $((s1 - s0)) -le 5 ]' "rc=$trc out=$out took $((s1 - s0)) s"
s0=$(date +%s); err=$(sh "$WNS" _tmo 1 sh -c 'trap "" TERM; sleep 30' 2>&1 >/dev/null); trc=$?; s1=$(date +%s)
check "tmo: a TERM-ignoring child is KILLed after the 5 s grace, and the ERROR line reaches stderr" \
  '[ "$trc" = 124 ] && [ $((s1 - s0)) -le 9 ] && echo "$err" | grep -q "ERROR docker did not answer within 1 s"' \
  "rc=$trc took $((s1 - s0)) s err=$err"
s0=$(date +%s); out=$(sh "$WNS" _tmo 5 sh -c 'echo fast; exit 3'); trc=$?; s1=$(date +%s)
check "tmo: a quick command keeps its output and exit status, no wait" '[ "$trc" = 3 ] && [ "$out" = fast ] && [ $((s1 - s0)) -le 1 ]'
# 6. recover: when `docker port` fails, nothing is judged or restored; the journal waits
reset; apply lan 192.168.1.50 10310-10319 net-portf001
cp "$T/orig.env" "$R/.env.wyoming-backup"; cp "$R/.env" "$T/new.env"
printf '{"id": "net-portf001", "backup": "%s", "app_port": "127.0.0.1:9000", "bind": "192.168.1.50", "ports": "10310-10319"}\n' "$R/.env.wyoming-backup" > "$R/run/helper/wyoming-network.journal"
touch "$C/port-fail"; : > "$C/docker.calls"
out=$(sh "$WNS" recover 2>&1)
check "recover: docker port failing keeps the journal and the .env, starts nothing" \
  '[ -e "$R/run/helper/wyoming-network.journal" ] && cmp -s "$R/.env" "$T/new.env" && [ "$(ups)" = 0 ] && echo "$out" | grep -q "docker port failed"' "$out"
rm -f "$C/port-fail"

# --- a live 0.0.0.0 publish (WYOMING_BIND=0.0.0.0 set by hand): accepted as it is, and can be left ---
ALL="$(printf '%s\n' 'WORKER_TOKEN=t' 'COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml' 'WYOMING_BIND=0.0.0.0' 'WYOMING_PORTS=10310-10319')"
reset "$ALL"; out=$(sh "$WNS" recover 2>&1)
check "0.0.0.0: recover never treats it as a vanished address (no fallback, no restart)" \
  'unchanged && [ "$(ups)" = 0 ] && [ ! -e "$R/run/helper/wyoming-fallback.json" ]' "$out"
reset "$ALL"; ap net-all00001 preflight
check "0.0.0.0: a live 0.0.0.0 publish matches the 0.0.0.0 .env (no env_differs), its own ports are no conflict" \
  '[ "$rc" = 0 ]' "$(cat "$T/out")"
reset "$ALL"; apply lan 192.168.1.50 10310-10319 net-all00002
check "0.0.0.0: switching to one LAN address works (published exactly there afterwards)" \
  '[ "$rc" = 0 ] && has "$R/.env" "^WYOMING_BIND=192.168.1.50$"' "$(cat "$T/out")"
reset "$ALL"; apply local 127.0.0.1 10310-10319 net-all00003
check "0.0.0.0: switching back to this machine only works" '[ "$rc" = 0 ] && has "$R/.env" "^WYOMING_BIND=127.0.0.1$"' "$(cat "$T/out")"
reset "$ALL"; apply lan 0.0.0.0 10310-10319 net-all00004
check "0.0.0.0: never accepted as a new bind" '[ "$rc" = 1 ] && code_is bind_not_usable && unchanged'

echo "wyoming-network: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
