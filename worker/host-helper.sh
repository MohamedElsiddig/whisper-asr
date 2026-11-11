#!/bin/sh
# Host helper (decision 29): lets the app (in Docker) detect this machine and set up / start / stop / remove the
# native worker. POSIX sh + tools that ship with macOS and Linux; nothing is installed for it.
#   sh worker/host-helper.sh start    make up / make dev: run in the background (pidfile run/helper.pid; idempotent)
#   sh worker/host-helper.sh stop     make down
#   sh worker/host-helper.sh status   make status
#   sh worker/host-helper.sh run      the loop itself (foreground)
# Protocol (files under run/helper/; the app writes requests/ through its only writable bind mount):
#   requests/<id>.json  {"id": "<id>", "action": "<action>", "reuse_env": true|false, "target": "<id>"}
#                       and, for the dictation actions (change 42i): "app_url", "shortcuts": {"dictate",
#                       "translate"}, "autostart", "remove_settings" and, for enable/set_shortcuts, "mode"
#                       ("hold"|"toggle": who owns the two shortcut chords — design #48 C2) and, for
#                       open_settings on macOS, "pane" ("microphone"|"accessibility"|"input_monitoring")
#                       and, for the two network actions (P10 MW3), "mode" ("local"|"lan"), "bind" (a dotted quad)
#                       and "ports" ("10310-10319"), each validated against a fixed pattern before anything runs
#   status/<id>.json    {id, action, status, steps: [{key, label, status}], error, started_at, finished_at,
#                       params, code}  (params: the network action's {mode, bind, ports}, else null; code: the
#                       failed step's ERROR_CODE line, e.g. rolled_back, else null)
#   logs/<id>.log       the action's output (the app shows its tail)
#   host.json           the detect result (at start and after every action);  alive: heartbeat, epoch seconds
#   gpu.state           A76 (Linux): the CUDA worker container, running / exited / absent (docker inspect, every 5 s)
#   tls.state           A76: on / off, the HTTPS proxy (compose service app-tls) is running (every 5 s)
#   dictate.json        change 42i: the installed/running/chords/autostart state of Whisper Dictate (at start,
#                       after every action and on every poll) — worker/dictate-install.sh derives it
#                       (worker/dictate-install-mac.sh on macOS: P8 G2-S1, its own step lists and labels below)
# Only the allowlisted actions run: detect setup start stop restart uninstall cancel start_gpu stop_gpu restart_gpu and the seven dictation
# actions dictate_enable dictate_turn_off dictate_uninstall dictate_shortcuts dictate_autostart dictate_open
# dictate_open_settings (the card's Open Keyboard Settings fallback), and the P10 MW3 network switch
# wyoming_network (save restart check) and its dry run wyoming_network_check (preflight), both done by
# worker/wyoming-network.sh. A running wyoming_network is never cancelled (a half-applied .env is worse); its
# journal is finished or undone at the next helper start (`wyoming-network.sh recover`).
# Ids match ^[a-z0-9-]{8,40}$ and must equal the file name. Request content is only matched against fixed
# patterns, never evaluated. One action runs at a time. The real work is done by worker/setup.sh (shared with
# the Makefile) and, for dictation, worker/dictate-install.sh (the container can never write ~/.local itself).
# Test hooks: RUN_DIR, HELPER_SETUP_SH (a stub setup.sh), HELPER_DICTATE_SH (a stub installer), HELPER_WN_SH (a stub
# wyoming-network.sh), HELPER_POLL_SEC,
# SETUP_UNAME_S, HOME (plus whatever worker/dictate-install.sh reads: DICTATE_SRC, DICTATE_KBUILDSYCOCA).
set -u
LC_ALL=C   # this shell only (not exported: the worker keeps the user locale)

ROOT=$(cd "$(dirname "$0")/.." && pwd)
SELF="$ROOT/worker/host-helper.sh"
[ -f "$SELF" ] || SELF="$0"
RUN="${RUN_DIR:-$ROOT/run}"
H="$RUN/helper"
REQ="$H/requests"
ST="$H/status"
LOGS="$H/logs"
PIDF="$RUN/helper.pid"
LOCK="$RUN/helper.lock"   # G2-S0: a symlink whose target is the owning pid (ln -s is atomic: one helper only)
SETUP="${HELPER_SETUP_SH:-$ROOT/worker/setup.sh}"
HOST_OS=${SETUP_UNAME_S:-$(uname -s)}
# P8 G2-S1: the Mac has its own installer (same CLI, step loop and status shape); the Linux one is never run there.
if [ -n "${HELPER_DICTATE_SH:-}" ]; then DICTATE=$HELPER_DICTATE_SH
elif [ "$HOST_OS" = Darwin ]; then DICTATE="$ROOT/worker/dictate-install-mac.sh"
else DICTATE="$ROOT/worker/dictate-install.sh"; fi
WN="${HELPER_WN_SH:-$ROOT/worker/wyoming-network.sh}"   # P10 MW3: the network switch's steps
POLL="${HELPER_POLL_SEC:-1}"
KEEP=30
MAX_REQ_BYTES=4096
REPOS="mlx-community/whisper-large-v3-turbo mlx-community/whisper-large-v3-mlx"

now_iso() { date -u +%Y-%m-%dT%H:%M:%SZ; }
log() { echo "$(date '+%Y-%m-%d %H:%M:%S') helper: $*"; }

clean() {  # text safe inside a JSON string: no quotes, backslashes or control characters
  printf '%s' "$1" | tr -d '"\\' | tr -d '\000-\037'
}

jstr() {  # JSON string or null
  if [ -n "$1" ]; then printf '"%s"' "$(clean "$1")"; else printf 'null'; fi
}

jbool() { if [ "$1" = 1 ]; then printf true; else printf false; fi; }

put() {  # path content: atomic write
  printf '%s\n' "$2" > "$1.tmp.$$" && mv "$1.tmp.$$" "$1"
}

valid_id() {
  case "$1" in ""|*[!abcdefghijklmnopqrstuvwxyz0123456789-]*) return 1 ;; esac   # explicit: [a-z] can match A-Z in some locales
  [ "${#1}" -ge 8 ] && [ "${#1}" -le 40 ]
}

allowed() {
  case "$1" in
    stop_gpu|restart_gpu) [ "$HOST_OS" = Linux ] ;;       # A76: the CUDA container is a Linux thing
    restart) [ "$HOST_OS" = Darwin ] ;;                    # ... and the native worker restart is the Mac's
    detect|setup|start|stop|uninstall|cancel|start_gpu) return 0 ;;
    dictate_enable|dictate_turn_off|dictate_uninstall|dictate_shortcuts|dictate_autostart|dictate_open) return 0 ;;
    dictate_open_settings) return 0 ;;
    wyoming_network|wyoming_network_check) return 0 ;;
    *) return 1 ;;
  esac
}

dictate_mode() {  # action -> the mode worker/dictate-install.sh understands (empty: not a dictation action)
  case "$1" in
    dictate_enable) echo enable ;; dictate_turn_off) echo turn_off ;; dictate_uninstall) echo uninstall ;;
    dictate_shortcuts) echo set_shortcuts ;; dictate_autostart) echo set_autostart ;; dictate_open) echo open ;;
    dictate_open_settings) echo open_settings ;;
  esac
}

network_action() { case "$1" in wyoming_network|wyoming_network_check) return 0 ;; esac; return 1; }

# P10 MW3: the network request's three values. Fixed patterns only; wyoming-network.sh checks them again.
wn_ipv4() {
  case "$1" in ""|*[!0-9.]*) return 1 ;; esac
  printf '%s' "$1" | grep -Eq '^[0-9]{1,3}(\.[0-9]{1,3}){3}$' || return 1
  _ifs=$IFS; IFS=.; set -- $1; IFS=$_ifs
  for _o in "$@"; do case "$_o" in 0?*) return 1 ;; esac; [ "$_o" -le 255 ] || return 1; done
}

wn_invalid() {  # mode bind ports -> prints "code|message" for the first bad value; nothing when all are fine
  case "$1" in local|lan) ;; *) echo "bad_request|rejected: the mode must be local or lan"; return ;; esac
  if ! wn_ipv4 "$2"; then echo "bad_request|rejected: the address must be an IPv4 address"; return; fi
  if [ "$1" = local ] && [ "$2" != 127.0.0.1 ]; then echo "bad_request|rejected: local means 127.0.0.1"; return; fi
  case "$1:$2" in lan:127.*|lan:0.*) echo "bind_not_usable|rejected: $2 is not a network address"; return ;; esac
  case "$3" in ""|*[!0-9-]*) echo "bad_ports|rejected: the ports must look like 10310-10319"; return ;; esac
  printf '%s' "$3" | grep -Eq '^[0-9]{4,5}-[0-9]{4,5}$' || { echo "bad_ports|rejected: the ports must look like 10310-10319"; return; }
}

wn_params() {  # mode bind ports -> the status file's params (validated values only)
  printf '{"mode": "%s", "bind": "%s", "ports": "%s"}' "$1" "$2" "$3"
}

heartbeat() {  # alive = epoch seconds; worker.state = whether run/worker.pid is a live process (cheap, every poll)
  put "$H/alive" "$(date +%s)"
  _wp=$(cat "$RUN/worker.pid" 2>/dev/null)
  if [ -n "$_wp" ] && kill -0 "$_wp" 2>/dev/null; then put "$H/worker.state" running; else put "$H/worker.state" stopped; fi
  gpu_state
}

gpu_state() {  # A76, at most every 5 s (one throttle, two cheap docker reads):
               #   gpu.state (Linux) = running | exited | absent, the CUDA worker's container (docker inspect)
               #   tls.state (both)  = on | off, whether the HTTPS proxy (compose service app-tls) is running: it is
               #                       published on every interface, so the app counts it as "open on the network"
  _now=$(date +%s)
  [ $((_now - ${_GPU_SEC:-0})) -lt 5 ] && return 0
  _GPU_SEC=$_now
  _gs=absent; _ts=off
  if command -v docker >/dev/null 2>&1; then
    _to=""; command -v timeout >/dev/null 2>&1 && _to="timeout 4"     # a stuck daemon must not freeze the poll loop
    if [ "$HOST_OS" = Linux ]; then
      _gr=$($_to docker inspect -f '{{.State.Status}}' "${WORKER_NAME:-whisper-asr-api}" 2>/dev/null) || _gr=""
      case "$_gr" in running) _gs=running ;; "") _gs=absent ;; *) _gs=exited ;; esac
    fi
    _tr=$($_to docker ps -q --filter label=com.docker.compose.service=app-tls --filter status=running 2>/dev/null) || _tr=""
    [ -n "$_tr" ] && _ts=on
  fi
  [ "$HOST_OS" = Linux ] && put "$H/gpu.state" "$_gs"
  put "$H/tls.state" "$_ts"
}

publish_dictate() {  # change 42i: run/helper/dictate.json — the only channel the app has for the app's own state
  [ -f "$DICTATE" ] || return 0
  # The status script is a fresh process (pgrep/ps, command lookups, sed/tr/date), so the poll refreshes the file
  # at most every 5 s: the card re-fetches after every action and `finish` forces an immediate refresh, so 5 s is
  # only the "config edited by hand" latency. Without this the helper forked ~20 processes every second, forever.
  _now=$(date +%s)
  [ $((_now - ${_DICTATE_SEC:-0})) -lt 5 ] && return 0
  _DICTATE_SEC=$_now
  _json=$(sh "$DICTATE" status 2>/dev/null)
  case "$_json" in
    "{"*"}") ;;
    *) log "dictate state unreadable; dictate.json left as it was"; return 0 ;;
  esac
  # The second dictate key's target language is read from the owner's config by the installer. Older state (or a
  # status without that field) still publishes a default, so the card always has something to show.
  case "$_json" in
    *'"translate_target"'*) ;;
    *) _json="${_json%?}, \"translate_target\": \"en\"}" ;;   # %? drops the closing brace
  esac
  case "$_json" in
    *'"kde_settings"'*) ;;
    *) _json="${_json%?}, \"kde_settings\": false}" ;;         # absent: the card disables the link
  esac
  put "$H/dictate.json" "$_json"
}

mark_failed() {  # status-file message: a "running" status whose runner is gone becomes failed with that message
  grep -q '"status": "running", "steps"' "$1" 2>/dev/null || return 0
  sed -e 's/"status": "running", "steps"/"status": "failed", "steps"/' \
      -e 's/"status": "running"}/"status": "failed"}/g' \
      -e "s/\"error\": null/\"error\": \"$2\"/" "$1" > "$1.tmp.$$" && mv "$1.tmp.$$" "$1"
}

interrupted() {  # at start: actions a previous helper left running are failed (their runner is gone)
  for _f in "$ST"/*.json; do
    [ -f "$_f" ] && mark_failed "$_f" "interrupted (the host helper restarted)"
  done
}

children_of() {  # pid -> direct child pids (pgrep, else /proc)
  if command -v pgrep >/dev/null 2>&1; then pgrep -P "$1" 2>/dev/null; return 0; fi
  for f in /proc/[0-9]*/stat; do
    [ -r "$f" ] || continue
    pp=$(sed 's/.*) //' "$f" 2>/dev/null | cut -d' ' -f2)
    [ "$pp" = "$1" ] && { p=${f#/proc/}; echo "${p%/stat}"; }
  done
  return 0
}

kill_tree() {  # pid: the process and all its descendants
  for c in $(children_of "$1"); do kill_tree "$c"; done
  kill -TERM "$1" 2>/dev/null || true
}

kill_children() {  # pid: only its descendants (the action runner itself then records the cancel)
  for c in $(children_of "$1"); do kill_tree "$c"; done
}

# --- detect -> host.json ---
info_val() { printf '%s\n' "$INFO" | sed -n "s/^$1=//p" | head -n 1; }

model_present() {  # folder: config.json + a weights file (as worker.py checks)
  [ -f "$1/config.json" ] && { [ -f "$1/weights.safetensors" ] || [ -f "$1/weights.npz" ]; }
}

detect() {
  uname_s=${SETUP_UNAME_S:-$(uname -s)}
  os=""; chip=""; mem=""
  case "$uname_s" in
    Darwin)
      platform=darwin
      os="$(sw_vers -productName 2>/dev/null) $(sw_vers -productVersion 2>/dev/null)"
      chip=$(sysctl -n machdep.cpu.brand_string 2>/dev/null)
      mem=$(sysctl -n hw.memsize 2>/dev/null) ;;
    Linux)
      platform=linux
      [ -r /etc/os-release ] && os=$(sed -n 's/^PRETTY_NAME=//p' /etc/os-release | head -n 1)
      [ -r /proc/cpuinfo ] && chip=$(sed -n 's/^model name[[:space:]]*:[[:space:]]*//p' /proc/cpuinfo | head -n 1)
      [ -r /proc/meminfo ] && mem=$(awk '/^MemTotal:/ { printf "%d", $2 * 1024 }' /proc/meminfo) ;;
    *) platform="" ;;
  esac
  case "$mem" in ""|*[!0-9]*) mem=null ;; esac
  os=$(printf '%s' "$os" | sed 's/^ *//; s/ *$//')

  if [ -d "$HOME/.lmstudio" ]; then lms=1; root="$HOME/.lmstudio/models"
  else lms=0; root="$HOME/Library/Application Support/Whisper ASR/models"; fi
  present=""
  for repo in $REPOS; do
    model_present "$root/$repo" && present="$present${present:+,}\"$repo\""
  done

  INFO=$(sh "$SETUP" info 2>/dev/null)
  ex_path=$(info_val existing_env); ex_found=$(info_val existing_found); ex_ok=$(info_val existing_ok)
  if [ "$ex_found" = 1 ]; then existing="{\"path\": $(jstr "$ex_path"), \"ok\": $(jbool "$ex_ok")}"; else existing=null; fi

  gpu=null
  if [ "$platform" = linux ] && command -v nvidia-smi >/dev/null 2>&1; then
    name=$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -n 1)
    dg=0
    docker info --format '{{json .Runtimes}}' 2>/dev/null | grep -q nvidia && dg=1
    [ -n "$name" ] && gpu="{\"vendor\": \"nvidia\", \"name\": $(jstr "$name"), \"docker_gpu\": $(jbool $dg)}"
  fi

  # BUG-2 (GPU sharing): this host's own name and IPv4 addresses, so the app can tell that a worker registered by
  # its LAN name/IP is on this machine (gpu_share.domain_for). Loopback is left out; only dotted quads are kept.
  hn=$(hostname 2>/dev/null)
  case "$uname_s" in
    Darwin) ips=$(ifconfig 2>/dev/null | awk '/inet /{print $2}') ;;
    Linux) ips=$(ip -4 -o addr show 2>/dev/null | awk '{print $4}' | cut -d/ -f1)
           [ -n "$ips" ] || ips=$(hostname -I 2>/dev/null) ;;
    *) ips="" ;;
  esac
  addrs=""
  for _ip in $ips; do
    case "$_ip" in 127.*|*[!0-9.]*) ;; *.*.*.*) addrs="$addrs${addrs:+,}\"$_ip\"" ;; esac
  done

  # P10 MW3: every IPv4 address with its kind (wifi/ethernet/docker/vpn/link_local/other) and whether it carries the
  # default route, plus the network keys .env holds now (what the app runs with after its next restart)
  ifs_json="[]"; wenv=null
  if [ -f "$WN" ]; then
    ifs_json=$(sh "$WN" interfaces 2>/dev/null); case "$ifs_json" in "["*"]") ;; *) ifs_json="[]" ;; esac
    wenv=$(sh "$WN" env-json 2>/dev/null); case "$wenv" in "{"*"}") ;; *) wenv=null ;; esac
  fi

  put "$H/host.json" "{\"platform\": $(jstr "$platform"), \"os\": $(jstr "$os"), \"chip\": $(jstr "$chip"), \
\"memory_bytes\": $mem, \"lmstudio\": {\"found\": $(jbool $lms), \"path\": $(if [ $lms = 1 ]; then jstr "$root"; else printf null; fi)}, \
\"models_root\": $(jstr "$root"), \"models_present\": [$present], \"existing_env\": $existing, \
\"app_env\": {\"path\": $(jstr "$(info_val app_env)"), \"exists\": $(jbool "$(info_val app_env_exists)"), \"ok\": $(jbool "$(info_val app_env_ok)")}, \
\"env\": $(jstr "$(info_val env)"), \"mode\": $(jstr "$(info_val mode)"), \"worker_running\": $(jbool "$(info_val worker_running)"), \
\"apple_silicon\": $(jbool "$(info_val apple_silicon)"), \"gpu\": $gpu, \
\"hostname\": $(jstr "$hn"), \"addresses\": [$addrs], \"interfaces\": $ifs_json, \"wyoming_env\": $wenv, \
\"detected_at\": \"$(now_iso)\"}"
}

# --- one action (runs in the background; writes its own status file) ---
label() {
  if [ "$HOST_OS" = Darwin ]; then        # P8 G2-S1: the Mac card's words (host.py MAC_LABELS)
    case "$1" in
      toolchain) echo "Command Line Tools"; return ;; build) echo "Build"; return ;;
      permission) echo "Permissions"; return ;; autostart) echo "Launch at login"; return ;;
      open) echo "Privacy & Security"; return ;;
    esac
  fi
  case "$1" in
    check_python) echo "Checking Python" ;; create_env) echo "Creating environment" ;;
    install) echo "Installing mlx-whisper" ;; start_worker) echo "Starting worker" ;;
    stop_worker) echo "Stopping worker" ;; remove_env) echo "Removing environment" ;;
    detect) echo "Detecting this machine" ;; start_gpu) echo "Starting GPU worker" ;;
    stop_gpu) echo "Stopping GPU worker" ;;
    # change 42i (dictation setup card): these labels are what the card renders, verbatim
    packages) echo "System packages" ;;
    permission) echo "Keyboard access" ;;
    app) echo "Whisper Dictate app" ;; menu_entry) echo "Application menu entry" ;;
    shortcuts) echo "Shortcuts" ;; autostart) echo "Autostart" ;;
    start) echo "Start" ;; stop) echo "Stop" ;; settings) echo "Settings" ;;
    open) echo "Keyboard settings" ;; open_app) echo "Open app" ;;
    # P10 MW3 (host.py LABELS; the same words on both platforms)
    save) echo "Saving settings" ;; restart) echo "Restarting the app" ;; check) echo "Checking the ports" ;;
    preflight) echo "Checking the settings" ;;
    *) echo "$1" ;;
  esac
}

steps_for() {
  if [ "$HOST_OS" = Darwin ]; then        # P8 G2-S1: worker/dictate-install-mac.sh (host.py MAC_STEPS)
    case "$1" in
      dictate_enable) echo "toolchain build app shortcuts autostart start permission"; return ;;
      dictate_turn_off) echo "stop shortcuts autostart"; return ;;
      dictate_uninstall) echo "stop app shortcuts autostart settings"; return ;;
      dictate_shortcuts) echo "shortcuts"; return ;;
    esac
  fi
  case "$1" in
    setup) echo "check_python create_env install start_worker" ;;
    start) echo "start_worker" ;; stop) echo "stop_worker" ;; restart) echo "stop_worker start_worker" ;; uninstall) echo "stop_worker remove_env" ;;
    detect) echo "detect" ;; start_gpu) echo "start_gpu" ;;
    stop_gpu) echo "stop_gpu" ;; restart_gpu) echo "stop_gpu start_gpu" ;;
    dictate_enable) echo "packages permission app menu_entry shortcuts autostart start" ;;
    dictate_turn_off) echo "stop shortcuts autostart" ;;
    dictate_uninstall) echo "stop app menu_entry shortcuts autostart settings" ;;
    dictate_shortcuts) echo "permission shortcuts" ;; dictate_autostart) echo "autostart" ;;
    dictate_open) echo "open_app" ;; dictate_open_settings) echo "open" ;;
    wyoming_network) echo "save restart check" ;; wyoming_network_check) echo "preflight" ;;
  esac
}

write_action() {  # uses A_ID A_ACTION A_STATUS A_ERROR A_STEPS ("key=status ..."), A_STARTED, A_FINISHED,
                  # A_PARAMS (JSON or empty = null), A_CODE (empty = null)
  _steps=""
  for _kv in $A_STEPS; do                  # (sh variables are global: _-prefixed names here)
    _k=${_kv%%=*}; _s=${_kv#*=}
    _steps="$_steps${_steps:+, }{\"key\": \"$_k\", \"label\": \"$(label "$_k")\", \"status\": \"$_s\"}"
  done
  put "$ST/$A_ID.json" "{\"id\": \"$A_ID\", \"action\": $(jstr "$A_ACTION"), \"status\": \"$A_STATUS\", \
\"steps\": [$_steps], \"error\": $(jstr "$A_ERROR"), \"started_at\": $(jstr "$A_STARTED"), \
\"finished_at\": $(jstr "$A_FINISHED"), \"params\": ${A_PARAMS:-null}, \"code\": $(jstr "${A_CODE:-}")}"
}

set_step() {  # key status
  _new=""
  for _kv in $A_STEPS; do
    if [ "${_kv%%=*}" = "$1" ]; then _new="$_new $1=$2"; else _new="$_new $_kv"; fi
  done
  A_STEPS=$_new
}

step_cmd() {  # step reuse
  if network_action "$A_ACTION"; then      # P10 MW3: WN_MODE/WN_BIND/WN_PORTS are already in our environment
    WN_ID=$A_ID sh "$WN" step "$1"
    return $?
  fi
  _dm=$(dictate_mode "$A_ACTION")                 # change 42i: dictation steps live in their own installer
  if [ -n "$_dm" ]; then
    # `env` with one NAME=value argument each: the chords are only exported when the request carried them, so the
    # installer can tell "no pair" (keep the installed one) from "an empty pair" (refuse it).
    _step=$1
    set -- "DICTATE_APP_URL=$D_APP_URL" "DICTATE_AUTOSTART=$D_AUTOSTART" \
      "DICTATE_REMOVE_SETTINGS=$D_REMOVE_SETTINGS" "DICTATE_SHORTCUT_MODE=$D_MODE" "DICTATE_SETTINGS_PANE=$D_PANE"
    if [ "$D_CHORDS" = 1 ]; then
      set -- "$@" "DICTATE_CHORD_DICTATE=$D_CHORD_D" "DICTATE_CHORD_TRANSLATE=$D_CHORD_T"
      # P8.1 edit / assistant: optional, only when the console sent them (the installer validates every chord)
      [ -n "${D_CHORD_E:-}" ] && set -- "$@" "DICTATE_CHORD_EDIT=$D_CHORD_E"
      [ -n "${D_CHORD_A:-}" ] && set -- "$@" "DICTATE_CHORD_ASSISTANT=$D_CHORD_A"
    fi
    set -- "$@" sh "$DICTATE" step "$_dm" "$_step"
    env "$@"
    return $?
  fi
  case "$1" in
    check_python) REUSE_ENV=$2 sh "$SETUP" check-python ;;
    create_env) if [ "$2" = 1 ]; then echo "reusing the existing env"; else REUSE_ENV=0 sh "$SETUP" create-env; fi ;;
    install) if [ "$2" = 1 ]; then sh "$SETUP" use-existing; else REUSE_ENV=0 sh "$SETUP" install; fi ;;
    start_worker) sh "$SETUP" worker-start ;;
    stop_worker) sh "$SETUP" worker-stop ;;
    remove_env) sh "$SETUP" uninstall && sh "$SETUP" mode-set app-only ;;
    detect) detect && echo "detected" ;;
    start_gpu) if [ "$A_ACTION" = restart_gpu ]; then GPU_RECREATE=1 sh "$SETUP" gpu-start; else sh "$SETUP" gpu-start; fi ;;
    stop_gpu) sh "$SETUP" gpu-stop ;;
    *) return 1 ;;
  esac
}

finish() {  # status [error]
  A_STATUS=$1; A_ERROR=${2:-}
  detect >> "$LOG" 2>&1 || true            # host.json is fresh when the app sees the final status
  _DICTATE_SEC=""                          # force a refresh after a dictation action
  publish_dictate > /dev/null 2>&1 || true
  A_FINISHED=$(now_iso)
  write_action
}

run_action() {  # id action reuse
  A_ID=$1; A_ACTION=$2; reuse=$3; A_ERROR=""; A_FINISHED=""; A_STARTED=$(now_iso); A_CODE=""; A_PARAMS=""
  if network_action "$A_ACTION"; then A_PARAMS=$(wn_params "$WN_MODE" "$WN_BIND" "$WN_PORTS"); fi
  LOG="$LOGS/$A_ID.log"; FLAG="$ST/$A_ID.cancel"
  A_STEPS=""
  for k in $(steps_for "$A_ACTION"); do A_STEPS="$A_STEPS $k=pending"; done
  A_STATUS=running; write_action
  log "action $A_ID: $A_ACTION${reuse:+ (reuse_env=$reuse)}" >> "$LOG"
  created=0
  if [ "$A_ACTION" = setup ] && [ "$reuse" != 1 ]; then
    INFO=$(sh "$SETUP" info 2>/dev/null)
    [ "$(info_val app_env_exists)" = 1 ] || created=1
  fi
  for k in $(steps_for "$A_ACTION"); do
    if [ -f "$FLAG" ]; then cleanup "$created"; finish cancelled; return; fi
    set_step "$k" running; write_action
    echo "--- $(label "$k")" >> "$LOG"
    if step_cmd "$k" "$reuse" >> "$LOG" 2>&1; then
      set_step "$k" done; write_action
      continue
    fi
    set_step "$k" failed
    if [ -f "$FLAG" ]; then
      echo "--- cancelled" >> "$LOG"
      [ "$k" = start_worker ] && sh "$SETUP" worker-stop >> "$LOG" 2>&1
      cleanup "$created"; finish cancelled; return
    fi
    err=$(grep 'ERROR' "$LOG" | grep -v '^ERROR_CODE ' | tail -n 1 | sed 's/^.*ERROR:* *//')
    A_CODE=$(sed -n 's/^ERROR_CODE \([a-z_]*\)$/\1/p' "$LOG" | tail -n 1)
    cleanup "$created"
    finish failed "$(label "$k") failed${err:+: $err}"
    return
  done
  finish done
}

cleanup() {  # created: remove a .worker-env/ that this setup created (cancel or failure)
  [ "$1" = 1 ] || return 0
  echo "--- removing the partly created environment" >> "$LOG"
  sh "$SETUP" uninstall >> "$LOG" 2>&1 || true
}

# --- requests ---
CUR_PID=""; CUR_ID=""; CUR_ACTION=""
# change 42i: the dictation payload of the action this process runs (set in the _action branch)
D_APP_URL=""; D_CHORD_D=""; D_CHORD_T=""; D_AUTOSTART=1; D_REMOVE_SETTINGS=0; D_MODE=""; D_CHORDS=0; D_PANE=""

reject() {  # id action error [code]
  A_ID=$1; A_ACTION=$2; A_STATUS=failed; A_ERROR=$3; A_STEPS=""; A_STARTED=$(now_iso); A_FINISHED=$A_STARTED
  A_PARAMS=""; A_CODE=${4:-}
  write_action
  log "rejected $1: $3"
}

handle() {  # file pass(cancel|other)
  f=$1; base=${f##*/}; id=${base%.json}
  if [ -L "$f" ] || [ ! -f "$f" ]; then rm -f "$f"; log "ignored $base (not a regular file)"; return; fi
  if ! valid_id "$id"; then rm -f "$f"; log "ignored $base (bad id)"; return; fi
  size=$(wc -c < "$f" | tr -d ' ')
  if [ "$size" -gt "$MAX_REQ_BYTES" ]; then rm -f "$f"; reject "$id" "" "rejected: request too large"; return; fi
  body=$(tr -d '\n\r' < "$f")
  field() { printf '%s' "$body" | sed -n 's/.*"'"$1"'"[[:space:]]*:[[:space:]]*"\([a-z0-9_-]*\)".*/\1/p' | head -n 1; }
  # change 42i: a dictation request carries a few free-form values. They are read out of the JSON and passed
  # to worker/dictate-install.sh as environment variables (never into a command line); that script validates
  # every one of them against a fixed whitelist before it writes a file.
  vfield() { printf '%s' "$body" | sed -n 's/.*"'"$1"'"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | head -n 1; }
  tfield() { printf '%s' "$body" | grep -q '"'"$1"'"[[:space:]]*:[[:space:]]*true' && echo 1 || echo 0; }
  action=$(field action); bid=$(field id)
  if [ "$2" = cancel ] && [ "$action" != cancel ]; then return; fi
  if [ "$2" = other ] && [ "$action" = cancel ]; then return; fi
  rm -f "$f"
  if [ "$bid" != "$id" ]; then reject "$id" "$action" "rejected: id does not match the file name"; return; fi
  if ! allowed "$action"; then reject "$id" "$action" "rejected: unknown action"; return; fi
  if [ "$action" = cancel ]; then
    target=$(field target)
    if ! valid_id "$target"; then log "cancel $id: bad target"; return; fi
    if [ -n "$CUR_ID" ] && [ "$target" = "$CUR_ID" ] && [ "$CUR_ACTION" = wyoming_network ]; then
      # P10 MW3: stopping a network change half way would leave .env and the app disagreeing; it runs to the end
      # (and rolls itself back when it fails)
      log "cancel $target ignored: a network change can't be stopped once it runs"
    elif [ -n "$CUR_ID" ] && [ "$target" = "$CUR_ID" ]; then
      log "cancel $target"; touch "$ST/$target.cancel"; kill_children "$CUR_PID"
    elif [ -f "$REQ/$target.json" ] && [ ! -L "$REQ/$target.json" ]; then     # still queued: drop it
      body=$(head -c "$MAX_REQ_BYTES" "$REQ/$target.json" | tr -d '\n\r')
      ta=$(field action); allowed "$ta" || ta=""
      rm -f "$REQ/$target.json"
      A_STEPS=""; for k in $(steps_for "$ta"); do A_STEPS="$A_STEPS $k=pending"; done
      A_ID=$target; A_ACTION=$ta; A_STATUS=cancelled; A_ERROR=""; A_STARTED=$(now_iso); A_FINISHED=$A_STARTED
      A_PARAMS=""; A_CODE=""
      write_action; log "cancel $target (was queued)"
    else
      log "cancel $target: not running"
    fi
    return
  fi
  if [ -n "$CUR_ID" ]; then reject "$id" "$action" "another action is running"; return; fi
  reuse=0
  printf '%s' "$body" | grep -q '"reuse_env"[[:space:]]*:[[:space:]]*true' && reuse=1
  d_app=""; d_chord_d=""; d_chord_t=""; d_auto=1; d_remove=0; d_mode=""; d_chords=0; d_pane=""; d_chord_e=""; d_chord_a=""
  if [ -n "$(dictate_mode "$action")" ]; then
    d_app=$(vfield app_url)
    d_chord_d=$(vfield dictate)
    d_chord_t=$(vfield translate)
    d_chord_e=$(vfield edit); d_chord_a=$(vfield assistant)
    # A pair is passed on only when the request carried one: an empty-but-set chord would otherwise read as "the
    # caller sent an empty pair" and be refused instead of falling back to the installed chords (design #48 C2's
    # mode-only edit relies on this).
    if printf '%s' "$body" | grep -q '"shortcuts"'; then d_chords=1; fi
    if printf '%s' "$body" | grep -q '"autostart"'; then d_auto=$(tfield autostart); fi
    d_remove=$(tfield remove_settings)
    # design #48 C2: who owns the chords. Only the two fixed words are accepted; anything else (a hand-written
    # request) is ignored, exactly like the installer ignores it, so the state file keeps what it had.
    case "$(vfield mode)" in hold|toggle) d_mode=$(vfield mode) ;; *) d_mode="" ;; esac
    # P8 G2-S1 (macOS): which Privacy & Security pane open_settings opens — three fixed words, else none
    case "$(vfield pane)" in microphone|accessibility|input_monitoring) d_pane=$(vfield pane) ;; *) d_pane="" ;; esac
  fi
  # P10 MW3: the network values ride to wyoming-network.sh as environment variables (never a command line), and only
  # after they matched the fixed patterns
  wn_mode=""; wn_bind=""; wn_ports=""; A_PARAMS=""; A_CODE=""
  if network_action "$action"; then
    wn_mode=$(vfield mode); wn_bind=$(vfield bind); wn_ports=$(vfield ports)
    bad=$(wn_invalid "$wn_mode" "$wn_bind" "$wn_ports")
    if [ -n "$bad" ]; then reject "$id" "$action" "${bad#*|}" "${bad%%|*}"; return; fi
    A_PARAMS=$(wn_params "$wn_mode" "$wn_bind" "$wn_ports")
  fi
  A_ID=$id; A_ACTION=$action; A_STATUS=running; A_ERROR=""; A_STARTED=$(now_iso); A_FINISHED=""; A_STEPS=""
  for k in $(steps_for "$action"); do A_STEPS="$A_STEPS $k=pending"; done
  write_action
  WN_MODE=$wn_mode WN_BIND=$wn_bind WN_PORTS=$wn_ports D_CHORD_E=$d_chord_e D_CHORD_A=$d_chord_a \
    sh "$SELF" _action "$id" "$action" "$reuse" "$d_app" "$d_chord_d" "$d_chord_t" "$d_auto" "$d_remove" "$d_mode" "$d_chords" "$d_pane" &
  CUR_PID=$!; CUR_ID=$id; CUR_ACTION=$action
  log "started $id: $action (pid $CUR_PID)"
}

prune() {  # keep the newest $KEEP status files (and their logs)
  ls -1t "$ST" 2>/dev/null | grep '\.json$' | tail -n +$((KEEP + 1)) | while read -r n; do
    rm -f "$ST/$n" "$LOGS/${n%.json}.log" "$ST/${n%.json}.cancel"
  done
}

reap() {
  [ -n "$CUR_PID" ] || return 0
  kill -0 "$CUR_PID" 2>/dev/null && return 0
  wait "$CUR_PID" 2>/dev/null
  # MW3 delta W1: an action process that died without writing its final status (killed, crashed) must not stay
  # "running" forever (the app holds the job queue while a network apply runs)
  if grep -q '"status": "running", "steps"' "$ST/$CUR_ID.json" 2>/dev/null; then
    mark_failed "$ST/$CUR_ID.json" "the action stopped unexpectedly"
    log "finished $CUR_ID without a final status: marked failed"
  fi
  log "finished $CUR_ID"
  rm -f "$ST/$CUR_ID.cancel"
  CUR_PID=""; CUR_ID=""; CUR_ACTION=""
  prune
}

on_term() {
  if [ -n "${DETECT_PID:-}" ] && [ -f "$H/.detecting.$$" ]; then kill_tree "$DETECT_PID"; rm -f "$H/.detecting.$$"; fi
  if [ -n "$CUR_PID" ] && kill -0 "$CUR_PID" 2>/dev/null; then
    touch "$ST/$CUR_ID.cancel"; kill_children "$CUR_PID"
    i=0; while [ $i -lt 20 ] && kill -0 "$CUR_PID" 2>/dev/null; do i=$((i + 1)); sleep 0.25; done
  fi
  rm -f "$H/alive"
  [ "$(cat "$PIDF" 2>/dev/null)" = "$$" ] && rm -f "$PIDF"
  release_lock
  log "stopped"
  exit 0
}

owns_lock() { [ "$(readlink "$LOCK" 2>/dev/null)" = "$$" ]; }
release_lock() { if owns_lock; then rm -f "$LOCK"; fi; return 0; }

is_helper() {  # pid -> a live host-helper process
  case "$1" in ""|*[!0-9]*) return 1 ;; esac
  kill -0 "$1" 2>/dev/null || return 1
  if command -v ps >/dev/null 2>&1; then
    ps -p "$1" -o command= 2>/dev/null | grep -q host-helper || return 1
  fi
}

keep_lock() {  # S1, every iteration (and before the first heartbeat): still the owner, or leave before doing anything
  if ! owns_lock; then
    # A lock that names another pid means a takeover raced us: leave quietly, without touching its alive/pidfile.
    # A lock that is simply gone (a hand-cleaned run/) is taken back atomically; losing that race also means leave.
    if [ -L "$LOCK" ] || ! ln -s "$$" "$LOCK" 2>/dev/null; then
      log "the lock belongs to pid $(readlink "$LOCK" 2>/dev/null || echo none); exiting (one helper only)"
      [ "$(cat "$PIDF" 2>/dev/null)" = "$$" ] && rm -f "$PIDF"
      exit 0
    fi
  fi
  # S-a: the owner keeps the pidfile right, so `status` / `stop` find it even after the pidfile was lost
  [ "$(cat "$PIDF" 2>/dev/null)" = "$$" ] || echo $$ > "$PIDF"
}

take_lock() {  # atomic: exactly one `run` gets the lock; a dead owner's lock (crash, reboot) is taken over once
  mkdir -p "$RUN"
  ln -s "$$" "$LOCK" 2>/dev/null && return 0
  _o=$(readlink "$LOCK" 2>/dev/null)
  [ "$_o" = "$$" ] && return 0     # N1: a stale lock that names our own pid (power loss, pid reused at boot) is ours
  if is_helper "$_o"; then LOCK_OWNER=$_o; return 1; fi
  rm -f "$LOCK"
  ln -s "$$" "$LOCK" 2>/dev/null && return 0
  LOCK_OWNER=$(readlink "$LOCK" 2>/dev/null); return 1       # another `run` took it over in between
}

loop() {
  mkdir -p "$REQ" "$ST" "$LOGS"
  trap on_term TERM INT HUP
  log "started (pid $$, root $ROOT)"
  keep_lock
  interrupted
  # P10 MW3: an apply the previous helper left half done is finished or undone, and a saved address that is gone
  # from this machine falls back to 127.0.0.1 (else the app could not start on it)
  [ -f "$WN" ] && sh "$WN" recover >> "$H/helper.log" 2>&1
  heartbeat
  # the first detect runs in the background; on_term stops it (it shows as another `host-helper.sh run`). The marker
  # exists only while it runs, so a finished detect's pid (which the system may reuse) is never signalled.
  touch "$H/.detecting.$$"
  { detect > /dev/null 2>&1; rm -f "$H/.detecting.$$"; } &
  DETECT_PID=$!
  publish_dictate
  while :; do
    keep_lock
    heartbeat
    publish_dictate
    reap
    for f in "$REQ"/*.json; do [ -e "$f" ] || [ -L "$f" ] && handle "$f" cancel; done
    for f in "$REQ"/*.json; do [ -e "$f" ] || [ -L "$f" ] && handle "$f" other; done
    sleep "$POLL"
  done
}

running() {  # sets $pid: the pidfile's process when it is a live helper, else (S-a) the lock owner when it is one
  pid=$(cat "$PIDF" 2>/dev/null)
  is_helper "$pid" && return 0
  pid=$(readlink "$LOCK" 2>/dev/null)
  is_helper "$pid"
}

# G2-S0: a second guard for "one helper only". The pidfile can be lost or overwritten (a LaunchAgent and an ad-hoc
# `start` racing, a hand-deleted run/), so a heartbeat that is fresh *and still advancing* also means a live loop.
# A crashed helper leaves a stale value behind, which never changes, so this only waits when one is plausible.
heartbeat_live() {
  _a=$(cat "$H/alive" 2>/dev/null)
  case "$_a" in ""|*[!0-9]*) return 1 ;; esac
  [ $(( $(date +%s) - _a )) -le 3 ] || return 1
  _i=0
  while [ "$_i" -lt 20 ]; do               # up to 5 s: a busy loop iteration can take a few seconds
    sleep 0.25
    _b=$(cat "$H/alive" 2>/dev/null)
    [ -n "$_b" ] && [ "$_b" != "$_a" ] && return 0
    _i=$((_i + 1))
  done
  return 1
}

case "${1:-}" in
  start)
    mkdir -p "$REQ" "$ST" "$LOGS"
    if running; then echo "host helper already running (pid $pid)"; exit 0; fi
    if heartbeat_live; then echo "host helper already running (its heartbeat advances; $PIDF is stale)"; exit 0; fi
    nohup sh "$SELF" run >> "$H/helper.log" 2>&1 < /dev/null &
    echo $! > "$PIDF"
    echo "host helper started (pid $!)" ;;
  stop)
    if running; then
      kill -TERM "$pid" 2>/dev/null
      i=0; while [ $i -lt 40 ] && kill -0 "$pid" 2>/dev/null; do i=$((i + 1)); sleep 0.25; done
      rm -f "$PIDF"; echo "host helper stopped"
    else
      rm -f "$PIDF"; echo "host helper not running"
    fi ;;
  status)
    if running; then echo "helper: running (pid $pid)"; else echo "helper: stopped"; fi ;;
  run)
    # Refusals exit 0 on purpose: the LaunchAgent (KeepAlive on crash only) must not respawn a refused second helper.
    # W1: so does a TERM/INT/HUP during these guards (a bootout or `stop` right after the start); loop() replaces it.
    trap 'exit 0' TERM INT HUP
    if running && [ "$pid" != "$$" ]; then echo "host helper already running (pid $pid)"; exit 0; fi
    if heartbeat_live; then echo "host helper already running (its heartbeat advances; $PIDF is stale)"; exit 0; fi
    LOCK_OWNER=""
    if ! take_lock; then echo "host helper already running (pid ${LOCK_OWNER:-unknown} holds $LOCK)"; exit 0; fi
    trap 'release_lock; exit 0' TERM INT HUP
    echo $$ > "$PIDF"
    loop ;;
  _action)
    valid_id "${2:-}" && allowed "${3:-}" || exit 2
    WN_MODE=${WN_MODE:-}; WN_BIND=${WN_BIND:-}; WN_PORTS=${WN_PORTS:-}
    if network_action "$3" && [ -n "$(wn_invalid "$WN_MODE" "$WN_BIND" "$WN_PORTS")" ]; then exit 2; fi
    D_APP_URL=${5:-}; D_CHORD_D=${6:-}; D_CHORD_T=${7:-}; D_AUTOSTART=${8:-1}; D_REMOVE_SETTINGS=${9:-0}
    D_MODE=${10:-}; D_CHORDS=${11:-0}; D_PANE=${12:-}
    run_action "$2" "$3" "${4:-0}" ;;
  *)
    echo "usage: $0 start|stop|status|run"; exit 2 ;;
esac
