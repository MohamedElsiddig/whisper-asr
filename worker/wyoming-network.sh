#!/bin/sh
# P10 MW3: the Wyoming network switch ("Let Home Assistant reach this machine", design #56b). Runs on the HOST,
# called by worker/host-helper.sh one step at a time (actions wyoming_network and wyoming_network_check). It writes
# the three .env keys that deploy/compose.wyoming.yml reads and recreates the app container, with a backup, a
# journal and a rollback, so a failed apply always ends on the settings that worked before.
#   sh worker/wyoming-network.sh step <preflight|save|restart|check>   one step (values from WN_MODE/WN_BIND/WN_PORTS)
#   sh worker/wyoming-network.sh recover      at helper start: finish or undo an interrupted apply; fall back to
#                                             127.0.0.1 when the saved address is no longer on this machine
#   sh worker/wyoming-network.sh interfaces   this machine's IPv4 addresses as a JSON array (host.json)
#   sh worker/wyoming-network.sh env-json     the .env's network keys as one JSON object (host.json wyoming_env)
# Inputs come from the environment only, never from the command line: WN_MODE (local|lan), WN_BIND (a dotted quad;
# 127.0.0.1 for local), WN_PORTS ("10310-10319"), WN_ID (the action id). Each is validated again here.
# The .env edit: uncommented COMPOSE_FILE=, WYOMING_BIND= and WYOMING_PORTS= lines (and this script's own comment
# line) are removed and one block is appended; every other line is kept byte for byte. APP_BIND and APP_HOST_PORT
# are never written. The recreate is `docker compose up -d --no-deps --no-build --pull never app`: the image that
# is already built, no other service (never the tts profile, never --build, down or --remove-orphans).
# Test hooks: ENV_FILE, RUN_DIR, WN_ROOT, WN_BACKUP, WN_DOCKER (the docker command), PATH (stub ip/ifconfig/route/
# networksetup/ss/lsof/curl), SETUP_UNAME_S, WN_HEALTH_TIMEOUT (90 s), WN_POLL_SEC (1), WN_RECOVER_WAIT (20 s).
set -u
LC_ALL=C

ROOT=${WN_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}
ENVF=${ENV_FILE:-$ROOT/.env}
RUN=${RUN_DIR:-$ROOT/run}
H="$RUN/helper"
JOURNAL="$H/wyoming-network.journal"
BACKUP=${WN_BACKUP:-$ROOT/.env.wyoming-backup}    # next to .env (same owner, 600), never under run/
DOCKER=${WN_DOCKER:-docker}
OS=${SETUP_UNAME_S:-$(uname -s)}
TIMEOUT=${WN_HEALTH_TIMEOUT:-90}
POLL=${WN_POLL_SEC:-1}
RECOVER_WAIT=${WN_RECOVER_WAIT:-20}
OVERRIDE=deploy/compose.wyoming.yml
BLOCK="# Network access (set from the console)"
DEFAULT_PORTS=10310-10319
# wyoming_listeners.RESERVED_PORTS; APP_HOST_PORT and LM_PROXY_PORT (default 10320) are added from .env, so the app
# (NetConfig.reserved_ports) and this script always reserve the same ports
RESERVED="9000 9001 10400 1234"
MAX_SPAN=128   # wyoming_listeners.MAX_PORT_SPAN (30 Oct: 100 -> 128, so 10200-10302 fits)
FALLBACK="$H/wyoming-fallback.json"   # written when recover fell back to 127.0.0.1 (the card explains it)
set -f                                # no globbing anywhere: COMPOSE_FILE entries and addresses are data
RENDER_DIR=""
cleanup_tmp() {  # this process's temp files, whatever way it ends
  rm -f "$ENVF.wn.$$" "$BACKUP.tmp.$$" "$JOURNAL.tmp.$$"
  if [ -n "$RENDER_DIR" ]; then rm -rf "$RENDER_DIR"; fi
}
trap cleanup_tmp EXIT
trap 'cleanup_tmp; exit 1' INT TERM HUP

fail() {  # code message: the helper shows the last ERROR line and records the ERROR_CODE
  echo "ERROR $2"; echo "ERROR_CODE $1"; exit 1
}

json_clean() { printf '%s' "$1" | tr -d '"\\' | tr -d '\000-\037'; }
jstr() { if [ -n "$1" ]; then printf '"%s"' "$(json_clean "$1")"; else printf null; fi; }

env_get() {  # key -> its last uncommented value in .env (quotes removed), empty when absent
  [ -f "$ENVF" ] || return 0
  sed -n "s/^$1=//p" "$ENVF" | tail -n 1 | tr -d "\"'\r"
}

proxy_port() {  # LM_PROXY_PORT (stage MP): published by deploy/compose.wyoming.yml on the same bind
  _pp=$(env_get LM_PROXY_PORT); case "$_pp" in ""|*[!0-9]*) _pp=10320 ;; esac
  echo "$_pp"
}

# ---------------------------------------------------------------- validation (defence in depth: the app checked)
valid_ipv4() {
  case "$1" in ""|*[!0-9.]*) return 1 ;; esac
  printf '%s' "$1" | grep -Eq '^[0-9]{1,3}(\.[0-9]{1,3}){3}$' || return 1
  _ifs=$IFS; IFS=.; set -- $1; IFS=$_ifs
  for _o in "$@"; do
    case "$_o" in 0?*) return 1 ;; esac        # no leading zeros (010 is ambiguous)
    [ "$_o" -le 255 ] || return 1
  done
}

valid_inputs() {  # sets LO HI
  case "${WN_MODE:-}" in local|lan) ;; *) fail bad_request "the mode must be local or lan" ;; esac
  valid_ipv4 "${WN_BIND:-}" || fail bad_request "the address is not an IPv4 address"
  if [ "$WN_MODE" = local ]; then
    [ "$WN_BIND" = 127.0.0.1 ] || fail bad_request "this machine only means 127.0.0.1"
  else
    case "$WN_BIND" in 127.*|0.*|169.254.*|22[4-9].*|2[3-5][0-9].*)
      fail bind_not_usable "$WN_BIND can't be used for Home Assistant" ;; esac
  fi
  case "${WN_PORTS:-}" in ""|*[!0-9-]*) fail bad_ports "the ports must look like 10310-10319" ;; esac
  printf '%s' "$WN_PORTS" | grep -Eq '^[1-9][0-9]{3,4}-[1-9][0-9]{3,4}$' || fail bad_ports "the ports must look like 10310-10319"
  LO=${WN_PORTS%-*}; HI=${WN_PORTS#*-}
  if [ "$LO" -lt 1024 ] || [ "$HI" -gt 65535 ] || [ "$LO" -gt "$HI" ]; then
    fail bad_ports "the ports must be between 1024 and 65535, lowest first"
  fi
  [ $((HI - LO + 1)) -le "$MAX_SPAN" ] || fail bad_ports "at most $MAX_SPAN ports"
  _app=$(env_get APP_HOST_PORT); case "$_app" in ""|*[!0-9]*) _app=9000 ;; esac
  for _r in $RESERVED $_app $(proxy_port); do
    if [ "$_r" -ge "$LO" ] && [ "$_r" -le "$HI" ]; then fail bad_ports "port $_r is reserved"; fi
  done
}

# ---------------------------------------------------------------- interfaces
default_iface() {
  case "$OS" in
    Darwin) route -n get default 2>/dev/null | sed -n 's/^ *interface: *//p' | head -n 1 ;;
    *) ip -4 route show default 2>/dev/null | sed -n 's/.* dev \([^ ]*\).*/\1/p' | head -n 1 ;;
  esac
}

addr_lines() {  # "iface address" per IPv4 address
  case "$OS" in
    Darwin) ifconfig 2>/dev/null | awk '/^[^ \t]/ { i = $1; sub(/:$/, "", i) } /^[ \t]+inet / { print i, $2 }' ;;
    *) ip -4 -o addr show 2>/dev/null | awk '{ i = $2; sub(/@.*/, "", i); a = $4; sub(/\/.*/, "", a); print i, a }' ;;
  esac
}

HWPORTS=""
hwport_of() {  # macOS device -> its hardware port name ("Wi-Fi", "Ethernet", "Thunderbolt Bridge", ...)
  [ -n "$HWPORTS" ] || HWPORTS=$(networksetup -listallhardwareports 2>/dev/null |
    awk '/^Hardware Port:/ { sub(/^Hardware Port: */, ""); p = $0 } /^Device:/ { print $2 "\t" p }')
  [ -n "$HWPORTS" ] || HWPORTS="-"
  printf '%s\n' "$HWPORTS" | awk -F '\t' -v d="$1" '$1 == d { print $2; exit }'
}

in_cgnat() {  # 100.64.0.0/10 (Tailscale and other carrier-grade NAT VPNs)
  case "$1" in 100.*) ;; *) return 1 ;; esac
  _b=${1#100.}; _b=${_b%%.*}
  [ "$_b" -ge 64 ] && [ "$_b" -le 127 ]
}

classify() {  # iface address -> wifi | ethernet | docker | vpn | link_local | other
  case "$2" in 169.254.*) echo link_local; return ;; esac
  if in_cgnat "$2"; then echo vpn; return; fi
  if [ "$OS" = Darwin ]; then
    case "$1" in
      utun*|ipsec*|ppp*|tun*|tap*|wg*|tailscale*|zt*) echo vpn; return ;;
      bridge*|vmnet*|docker*|vboxnet*) echo docker; return ;;
    esac
    case "$(hwport_of "$1")" in
      *Wi-Fi*|*AirPort*|*WLAN*) echo wifi ;;
      *Ethernet*|*LAN*) echo ethernet ;;
      *) echo other ;;
    esac
    return
  fi
  case "$1" in
    wl*) echo wifi ;;
    en*|eth*) echo ethernet ;;
    docker*|br-*|veth*|virbr*|cni*|podman*|flannel*|cali*|vboxnet*) echo docker ;;
    tun*|tap*|wg*|tailscale*|zt*|ppp*) echo vpn ;;
    *) echo other ;;
  esac
}

iface_table() {  # "iface address kind default(0|1)" per address; loopback left out
  _def=$(default_iface)
  [ "$OS" = Darwin ] && hwport_of none >/dev/null    # fill the cache once: the loop's subshells inherit it
  addr_lines | while read -r _i _a; do
    [ -n "$_a" ] || continue
    case "$_i" in lo|lo0) continue ;; esac
    case "$_a" in 127.*|0.*|255.255.255.255|22[4-9].*|23[0-9].*|24[0-9].*|25[0-5].*) continue ;; esac   # unicast only
    valid_ipv4 "$_a" || continue
    case "$_i" in ""|*[!A-Za-z0-9_.:-]*) continue ;; esac
    _d=0; [ "$_i" = "$_def" ] && _d=1
    echo "$_i $_a $(classify "$_i" "$_a") $_d"
  done
}

interfaces_json() {
  _out=""
  _tab=$(iface_table)
  while read -r _i _a _k _d; do
    [ -n "${_a:-}" ] || continue
    _df=false; [ "$_d" = 1 ] && _df=true
    _out="$_out${_out:+, }{\"address\": \"$_a\", \"iface\": $(jstr "$_i"), \"kind\": \"$_k\", \"default\": $_df}"
  done <<EOF
$_tab
EOF
  printf '[%s]\n' "$_out"
}

kind_of() {  # address -> its kind on this machine now ('' when it is not an address of this machine)
  iface_table | awk -v a="$1" '$2 == a { print $3; exit }'
}

override_on() { case "$(env_get COMPOSE_FILE)" in *"$OVERRIDE"*) return 0 ;; esac; return 1; }

env_json() {
  _ov=false; override_on && _ov=true
  printf '{"override": %s, "bind": %s, "ports": %s}\n' "$_ov" "$(jstr "$(env_get WYOMING_BIND)")" \
    "$(jstr "$(env_get WYOMING_PORTS)")"
}

# ---------------------------------------------------------------- docker
DOCKER_TMO=${WN_DOCKER_TIMEOUT:-30}   # seconds for one docker / compose call (a hung daemon must not hang the helper)
UP_TMO=${WN_UP_TIMEOUT:-300}          # seconds for the recreate itself

# tmo seconds command...: run it in its own process group; past the limit TERM the whole group (the docker CLI's
# compose plugin and any grandchild holding our stdout go with it), KILL it after a 5 s grace, return 124. The
# ERROR line goes to stderr (the step log). Group via perl's setpgrp (macOS + Linux), else setsid, else the pid only
# (then a grandchild holding a $(dk …) pipe can still block it; perl is on both target platforms).
if command -v perl >/dev/null 2>&1; then PGRP=perl
elif command -v setsid >/dev/null 2>&1; then PGRP=setsid
else PGRP=""; fi
tmo() {
  _ts=$1; shift
  case "$PGRP" in
    perl) perl -e 'setpgrp(0, 0); exec { $ARGV[0] } @ARGV or exit 127' "$@" & ;;
    setsid) setsid "$@" & ;;
    *) "$@" & ;;
  esac
  _tp=$!; _tk=$_tp; [ -n "$PGRP" ] && _tk=-$_tp
  _ti=0; _tl=$((_ts * 10))
  while kill -0 "$_tp" 2>/dev/null; do
    if [ "$_ti" -ge "$_tl" ]; then
      echo "ERROR docker did not answer within $_ts s" >&2
      kill -TERM "$_tk" 2>/dev/null || kill -TERM "$_tp" 2>/dev/null   # the group may not exist yet
      _tg=0
      while [ "$_tg" -lt 50 ] && kill -0 "$_tk" 2>/dev/null; do sleep 0.1; _tg=$((_tg + 1)); done
      kill -KILL "$_tk" 2>/dev/null || kill -KILL "$_tp" 2>/dev/null
      wait "$_tp" 2>/dev/null
      return 124
    fi
    sleep 0.1; _ti=$((_ti + 1))
  done
  wait "$_tp"
}

dk() { tmo "$DOCKER_TMO" "$DOCKER" "$@"; }   # one plain docker call (port, inspect, info, version)

dc() {  # docker compose for this project; the shell's own network values never override .env
  (cd "$ROOT" && tmo "${DC_TMO:-$DOCKER_TMO}" env -u COMPOSE_FILE -u WYOMING_BIND -u WYOMING_PORTS \
    -u WYOMING_PUBLISHED "$DOCKER" compose --project-directory "$ROOT" "$@")
}

compose_up() {
  echo "+ docker compose up -d --no-deps --no-build --pull never app   (recreates the app from the image already built)"
  DC_TMO=$UP_TMO dc up -d --no-deps --no-build --pull never app || { echo "compose up failed or timed out"; return 1; }
}

app_cid() { dc ps -q app 2>/dev/null | head -n 1; }

live_9000() {  # the app's live :9000 publish, e.g. 127.0.0.1:9000 ('' when the app is not running)
  _c=$(app_cid); [ -n "$_c" ] || return 0
  dk port "$_c" 9000 2>/dev/null | grep -v '^\[' | head -n 1
}

own_ports() {  # the host ports the running app publishes now (they are ours, not a conflict)
  _c=$(app_cid); [ -n "$_c" ] || return 0
  dk port "$_c" 2>/dev/null | sed -n 's/.*:\([0-9][0-9]*\)$/\1/p' | tr '\n' ' '
}

compose_files() {  # the new COMPOSE_FILE: docker-compose.yml first, every other entry kept, the override once
  _sep=$(env_get COMPOSE_PATH_SEPARATOR); [ -n "$_sep" ] || _sep=${COMPOSE_PATH_SEPARATOR:-:}
  _cur=$(env_get COMPOSE_FILE)
  _out=docker-compose.yml; _seen=0
  # compose reads docker-compose.override.yml by itself only while COMPOSE_FILE is unset: keep it in the list
  if [ -z "$_cur" ] && [ -f "$ROOT/docker-compose.override.yml" ]; then _out="$_out${_sep}docker-compose.override.yml"; fi
  _ifs=$IFS; IFS=$_sep
  for _f in $_cur; do
    case "$_f" in
      ""|docker-compose.yml|./docker-compose.yml) ;;
      "$OVERRIDE"|"./$OVERRIDE") if [ "$_seen" = 0 ]; then _out="$_out$_sep$OVERRIDE"; _seen=1; fi ;;
      *) _out="$_out$_sep$_f" ;;
    esac
  done
  IFS=$_ifs
  [ "$_seen" = 1 ] || _out="$_out$_sep$OVERRIDE"
  printf '%s' "$_out"
}

render_env() {  # src dst bind ports: src without our keys + our block (umask 077)
  _cf=$(compose_files)
  ( umask 077
    { if [ -f "$1" ]; then
        grep -v -x -F "$BLOCK" "$1" | grep -v -E '^(COMPOSE_FILE|WYOMING_BIND|WYOMING_PORTS)=' || true
      fi
      printf '%s\n' "$BLOCK" "COMPOSE_FILE=$_cf" "WYOMING_BIND=$3" "WYOMING_PORTS=$4"
    } > "$2" )
}

render_9000() {  # env-file -> the app's :9000 publish compose would create with it ("host_ip:published")
  _sep=$(env_get COMPOSE_PATH_SEPARATOR); [ -n "$_sep" ] || _sep=${COMPOSE_PATH_SEPARATOR:-:}
  _cf=$(compose_files)
  _ifs=$IFS; IFS=$_sep; set -- $_cf; IFS=$_ifs           # split on the separator only (globbing is off)
  for _f do                                               # rebuild "$@" as -f <file> pairs, each one quoted
    shift
    case "$_f" in /*) ;; *) _f="$ROOT/$_f" ;; esac
    set -- "$@" -f "$_f"
  done
  _json=$(dc --env-file "$RENDER_ENV" "$@" config --format json 2>&1) || { echo "$_json" | tail -n 3 >&2; return 1; }
  printf '%s' "$_json" | tr -d ' \n\t\r' | tr '{}' '\n\n' | grep -E '"target":9000(,|$)' | head -n 1 |
    awk '{ ip = "0.0.0.0"; pub = ""
           if (match($0, /"host_ip":"[^"]*"/)) { ip = substr($0, RSTART + 11, RLENGTH - 12) }
           if (match($0, /"published":"?[0-9]+/)) { pub = substr($0, RSTART + 12, RLENGTH - 12); gsub(/"/, "", pub) }
           print ip ":" pub }'
}

listeners() {  # "address:port" of every listening TCP socket on this machine
  case "$OS" in
    Darwin) command -v lsof >/dev/null 2>&1 || { echo "note: lsof not found; free ports not checked" >&2; return 0; }
            lsof -nP -iTCP -sTCP:LISTEN 2>/dev/null | awk 'NR > 1 { print $9 }' ;;
    *) command -v ss >/dev/null 2>&1 || { echo "note: ss not found; free ports not checked" >&2; return 0; }
       ss -ltnH 2>/dev/null | awk '{ print $4 }' ;;
  esac
}

busy_port() {  # the first port of the range that something else listens on (on the bind or on every address)
  _own=" $(own_ports) "
  listeners | awk -v lo="$LO" -v hi="$HI" -v px="$(proxy_port)" -v bind="$WN_BIND" -v own="$_own" '
    { a = $0; p = a; sub(/.*:/, "", p); sub(/:[^:]*$/, "", a); gsub(/\[|\]/, "", a); sub(/%.*/, "", a)
      if (p !~ /^[0-9]+$/) next
      p += 0
      if ((p < lo || p > hi) && p != px + 0) next          # the range and the LM Studio proxy port
      if (index(own, " " p " ")) next
      if (a == bind || a == "0.0.0.0" || a == "*" || a == "::") { print p; exit } }'
}

http_code() {  # url -> the HTTP status ("000" when nothing answers)
  curl -s -o /dev/null -m 3 -w '%{http_code}' "$1" 2>/dev/null || true
}

app_answers() {  # the app is running and /v1/models answers 200 (or 401: a password is set)
  _c=$(app_cid); [ -n "$_c" ] || return 1
  [ "$(dk inspect -f '{{.State.Running}}' "$_c" 2>/dev/null)" = true ] || return 1
  _p=$(live_9000); [ -n "$_p" ] || return 1
  _h=${_p%:*}; [ "$_h" = 0.0.0.0 ] && _h=127.0.0.1
  case "$(http_code "http://$_h:${_p##*:}/v1/models")" in 200|401) return 0 ;; esac
  return 1
}

wait_healthy() {
  _end=$(( $(date +%s) + TIMEOUT ))
  while :; do
    app_answers && return 0
    [ "$(date +%s)" -lt "$_end" ] || return 1
    sleep "$POLL"
  done
}

published_exactly() {  # bind lo hi: the app publishes exactly ports lo..hi on bind for Wyoming (no fewer, no other
  # port beside :9000 and the LM Studio proxy) and the proxy port, when published, on the same bind
  _c=$(app_cid); [ -n "$_c" ] || return 1
  _pub=$(dk port "$_c" 2>/dev/null)
  _px=$(proxy_port)
  _extra=$(printf '%s\n' "$_pub" | awk -v lo="$2" -v hi="$3" -v px="$_px" \
    '{ split($1, c, "/"); p = c[1] + 0; if ($1 == "" || p == 9000 || p == px + 0) next; if (p < lo || p > hi) print p }')
  [ -z "$_extra" ] || { echo "published outside $2-$3: $(echo $_extra)"; return 1; }
  _p=$2
  while [ "$_p" -le "$3" ]; do
    printf '%s\n' "$_pub" | grep -qxF "$_p/tcp -> $1:$_p" || { echo "not published: $1:$_p"; return 1; }
    _p=$((_p + 1))
  done
  if printf '%s\n' "$_pub" | grep -q "^$_px/tcp "; then
    printf '%s\n' "$_pub" | grep -qxF "$_px/tcp -> $1:$_px" || { echo "not published: $1:$_px"; return 1; }
  fi
}

ports_ok() { published_exactly "$WN_BIND" "$LO" "$HI"; }   # the apply's settings, exactly

env_matches_app() {  # the running app publishes what .env says now (else a rollback would restore an untested .env)
  _c=$(app_cid); [ -n "$_c" ] || return 0              # no app running: nothing to compare
  if ! override_on; then                                # .env publishes nothing: the app must publish no range either
    _x=$(dk port "$_c" 2>/dev/null | awk -v px="$(proxy_port)" \
      '{ split($1, c, "/"); p = c[1] + 0; if ($1 != "" && p != 9000 && p != px + 0) print p }')
    [ -z "$_x" ]; return
  fi
  _eb=$(env_get WYOMING_BIND); [ -n "$_eb" ] || _eb=127.0.0.1
  _ep=$(env_get WYOMING_PORTS); [ -n "$_ep" ] || _ep=$DEFAULT_PORTS
  _elo=${_ep%-*}; _ehi=${_ep#*-}
  case "$_elo:$_ehi" in *[!0-9:]*|:*|*:) return 1 ;; esac
  published_exactly "$_eb" "$_elo" "$_ehi" >/dev/null
}

running_services() { dc --profile dev --profile tls ps --status running --services 2>/dev/null; }

# ---------------------------------------------------------------- journal, backup, rollback
journal_field() { sed -n "s/.*\"$1\": \"\([^\"]*\)\".*/\1/p" "$JOURNAL" 2>/dev/null | head -n 1; }
journal_mine() { [ -f "$JOURNAL" ] && [ "$(journal_field id)" = "${WN_ID:-}" ]; }

write_journal() {  # snapshot
  mkdir -p "$H"
  printf '{"id": "%s", "backup": %s, "app_port": %s, "bind": "%s", "ports": "%s"}\n' "${WN_ID:-}" "$(jstr "$BACKUP")" \
    "$(jstr "$1")" "$WN_BIND" "$WN_PORTS" > "$JOURNAL.tmp.$$" && mv "$JOURNAL.tmp.$$" "$JOURNAL"
}

replace_env() {  # file: move it over .env as 600
  chmod 600 "$1" && mv "$1" "$ENVF"
}

restore_backup() {
  [ -f "$BACKUP" ] || { echo "no backup at $BACKUP"; return 1; }
  ( umask 077; cp "$BACKUP" "$ENVF.wn.$$" ) && replace_env "$ENVF.wn.$$"
}

rollback() {  # message (exits)
  echo "--- $1; restoring the previous settings"
  if restore_backup && compose_up && wait_healthy; then
    rm -f "$JOURNAL"
    echo "ERROR $1 — the previous settings were restored"; echo "ERROR_CODE rolled_back"; exit 1
  fi
  echo "ERROR $1, and the previous settings could not be restored — run make up"; echo "ERROR_CODE rollback_failed"
  exit 1
}

# ---------------------------------------------------------------- steps
preflight() {  # every check that needs no write; sets LO HI SNAP
  valid_inputs
  if [ "$WN_MODE" = lan ]; then
    _k=$(kind_of "$WN_BIND")
    case "$_k" in
      "") fail bind_not_on_host "$WN_BIND is not an address of this machine any more" ;;
      docker|vpn|link_local) fail bind_not_usable "$WN_BIND is a $_k address; Home Assistant can't use it" ;;
    esac
  fi
  [ -f "$ENVF" ] || fail compose_failed "no .env in $ROOT (run make up once)"
  [ ! -L "$ENVF" ] || fail env_symlink ".env is a symbolic link; the console only edits a plain .env file"
  command -v "$DOCKER" >/dev/null 2>&1 || fail docker_missing "docker is not installed"
  dk compose version >/dev/null 2>&1 || fail docker_missing "docker compose is not available"
  _svc=$(running_services) || fail docker_missing "Docker is not running"
  if printf '%s\n' "$_svc" | grep -qx app-dev; then
    fail dev_mode "make dev is running; stop it (make up) before changing the network"
  fi
  env_matches_app || fail env_differs_from_running "the .env's network settings differ from what the app runs with \
now (edited by hand, or a restart never happened); restart the app (make up) first, then apply"
  _busy=$(busy_port)
  [ -z "$_busy" ] || fail port_in_use "port $_busy is already in use on $WN_BIND"
  RENDER_DIR=$(mktemp -d "${TMPDIR:-/tmp}/wyoming-network.XXXXXX") || fail compose_failed "no temp folder"
  RENDER_ENV="$RENDER_DIR/env"
  render_env "$ENVF" "$RENDER_ENV" "$WN_BIND" "$WN_PORTS"
  _new=$(render_9000); _rc=$?
  rm -rf "$RENDER_DIR"
  [ "$_rc" = 0 ] || fail compose_failed "docker compose could not read the new settings"
  SNAP=$(live_9000)
  if [ -n "$SNAP" ] && [ -n "$_new" ] && [ "$_new" != "$SNAP" ]; then
    fail app_port_would_change "the app's own port would change ($SNAP -> $_new); nothing was changed"
  fi
  [ -n "$SNAP" ] || SNAP=$_new
  echo "checked: $WN_BIND ports $LO-$HI are free, the app stays on ${SNAP:-its port}"
}

live_matches() {  # the running app already publishes this range on this bind
  app_answers && ports_ok >/dev/null
}

step_save() {
  preflight
  _tmp="$ENVF.wn.$$"
  render_env "$ENVF" "$_tmp" "$WN_BIND" "$WN_PORTS"
  if cmp -s "$_tmp" "$ENVF"; then
    if live_matches; then
      rm -f "$_tmp"; echo "already applied: .env and the running app match; nothing to restart"; return 0
    fi
    echo "the .env already has these settings but the app runs with others: restarting it"
  fi
  if ! { ( umask 077; cp "$ENVF" "$BACKUP.tmp.$$" ) && chmod 600 "$BACKUP.tmp.$$" && mv "$BACKUP.tmp.$$" "$BACKUP"; }; then
    rm -f "$_tmp" "$BACKUP.tmp.$$"; fail compose_failed "could not back up .env"
  fi
  write_journal "$SNAP" || { rm -f "$_tmp"; fail compose_failed "could not write the journal"; }
  if ! replace_env "$_tmp"; then
    rm -f "$_tmp" "$JOURNAL"; fail compose_failed "could not write .env"
  fi
  echo "saved: WYOMING_BIND=$WN_BIND WYOMING_PORTS=$WN_PORTS (COMPOSE_FILE includes $OVERRIDE; backup $BACKUP)"
}

step_restart() {
  valid_inputs
  journal_mine || { echo "nothing changed: no restart"; return 0; }
  compose_up || rollback "the app could not be recreated on the new settings (docker compose up failed)"
}

step_check() {
  valid_inputs
  journal_mine || { echo "nothing changed: the ports were already right"; return 0; }
  wait_healthy || rollback "the app did not answer within $TIMEOUT s"
  ports_ok || rollback "the ports are not published on $WN_BIND"
  _snap=$(journal_field app_port); _now=$(live_9000)
  if [ -n "$_snap" ] && [ "$_now" != "$_snap" ]; then rollback "the app's own port changed ($_snap -> $_now)"; fi
  if running_services | grep -qx app-tls; then
    echo "+ docker compose --profile tls restart app-tls"
    dc --profile tls restart app-tls || echo "note: app-tls could not be restarted; run make tls"
  fi
  rm -f "$JOURNAL" "$FALLBACK"
  echo "Home Assistant can reach $WN_BIND:$LO-$HI"
}

# ---------------------------------------------------------------- recovery at helper start
stale_temp() {  # temp files a killed apply left next to .env (nothing runs while the helper starts)
  find "$(dirname "$ENVF")" -maxdepth 1 -type f \( -name "$(basename "$ENVF").wn.*" -o \
    -name "$(basename "$BACKUP").tmp.*" \) -exec rm -f {} + 2>/dev/null
  find "$H" -maxdepth 1 -type f -name "$(basename "$JOURNAL").tmp.*" -exec rm -f {} + 2>/dev/null
  return 0
}

recover() {
  stale_temp
  if [ -L "$ENVF" ]; then echo "recover: .env is a symbolic link; nothing done"; return 0; fi
  _rc=$(app_cid)
  if [ -f "$JOURNAL" ] && [ -n "$_rc" ] && ! dk port "$_rc" >/dev/null 2>&1; then
    # docker can't say what the app publishes: judge nothing, change nothing; the next helper start tries again
    echo "recover: docker port failed; the interrupted network change is left for the next helper start"
  elif [ -f "$JOURNAL" ]; then
    WN_BIND=$(journal_field bind); WN_PORTS=$(journal_field ports)
    LO=${WN_PORTS%-*}; HI=${WN_PORTS#*-}
    _jok=0
    if valid_ipv4 "$WN_BIND" && printf '%s' "$WN_PORTS" | grep -Eq '^[1-9][0-9]{3,4}-[1-9][0-9]{3,4}$'; then _jok=1; fi
    if [ "$_jok" = 1 ] && app_answers && ports_ok >/dev/null; then
      rm -f "$JOURNAL"; echo "recover: an interrupted network change is live (ports published); journal cleared"
    elif app_answers; then
      # the app still runs the previous settings: .env may hold new ones it never ran with -> put the old .env back
      if restore_backup; then
        rm -f "$JOURNAL"; echo "recover: .env held settings the app never ran with; the previous .env was restored (no restart)"
      else
        echo "recover: could not restore the previous .env; run make up (journal kept)"
      fi
    elif ! dk info >/dev/null 2>&1; then
      # Docker itself is down (e.g. still starting at login): nothing can be judged; try again at the next start
      echo "recover: Docker is not running; the interrupted network change is left for the next helper start"
    elif restore_backup && compose_up; then
      rm -f "$JOURNAL"; echo "recover: an interrupted network change was undone (previous settings restored)"
    else
      echo "recover: could not restore the previous network settings; run make up (journal kept)"
    fi
  fi
  override_on || return 0
  _b=$(env_get WYOMING_BIND)
  # 127.0.0.1 and 0.0.0.0 (every address: set by hand, never offered by the console) are always "on this machine"
  case "$_b" in ""|127.0.0.1|0.0.0.0) return 0 ;; esac
  _w=0
  while [ -z "$(kind_of "$_b")" ]; do
    if [ "$_w" -ge "$RECOVER_WAIT" ]; then
      _p=$(env_get WYOMING_PORTS); [ -n "$_p" ] || _p=$DEFAULT_PORTS
      echo "recover: $_b is no longer an address of this machine; Home Assistant access falls back to 127.0.0.1"
      mkdir -p "$H"
      printf '{"previous_bind": %s, "ports": %s, "at": "%s"}\n' "$(jstr "$_b")" "$(jstr "$_p")" \
        "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$FALLBACK"
      render_env "$ENVF" "$ENVF.wn.$$" 127.0.0.1 "$_p" && replace_env "$ENVF.wn.$$" || { echo "recover: could not write .env"; return 1; }
      if [ -n "$(dc ps -a -q app 2>/dev/null)" ]; then compose_up || echo "recover: the app did not start; run make up"; fi
      return 0
    fi
    sleep 2; _w=$((_w + 2))
  done
}

case "${1:-}" in
  step)
    case "${2:-}" in
      preflight) preflight ;;
      save) step_save ;;
      restart) step_restart ;;
      check) step_check ;;
      *) echo "unknown step: ${2:-}" >&2; exit 2 ;;
    esac ;;
  recover) recover ;;
  _tmo) shift; tmo "$@" ;;                # tests only: the timeout wrapper on its own
  interfaces) interfaces_json ;;
  env-json) env_json ;;
  *) echo "usage: $0 step <preflight|save|restart|check> | recover | interfaces | env-json" >&2; exit 2 ;;
esac
