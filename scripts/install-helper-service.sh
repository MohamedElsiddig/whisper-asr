#!/bin/sh
# Install / refresh the host helper as a **user service**, so it comes back after a reboot.
#
# The helper is a plain host process (worker/host-helper.sh); the app container has a restart policy but
# the helper does not. This writes ~/.config/systemd/user/whisper-asr-helper.service, enables it and starts
# it. No sudo, no system-wide install. On a machine without a user systemd it writes an XDG autostart
# entry instead (also no sudo). On macOS (G2-S0) it writes a per-user LaunchAgent,
# ~/Library/LaunchAgents/local.whisper-asr.helper.plist, and loads it with `launchctl bootstrap gui/<uid>`
# (RunAtLoad, restarted only after a crash; a clean exit, e.g. `make down`, stays down until the next login).
# G2-S0b: the repo is in ~/Documents, which TCC closes to a launchd-spawned /bin/sh (exit 78). So the agent runs
# "Whisper ASR Helper.app" (dictate/mac/helper-launcher, built + signed here, installed to ~/Applications when it
# changed), which is granted Documents access once (the macOS prompt; the owner clicks Allow) and runs
# `/bin/sh <repo>/worker/host-helper.sh run` as its child. Denied, or no launcher: an ad-hoc helper, as before.
#
#   sh scripts/install-helper-service.sh          install/enable/restart
#   sh scripts/install-helper-service.sh --status status of the unit (or the autostart file)
#   sh scripts/install-helper-service.sh --stop   stop it but keep it enabled for the next login
#   sh scripts/install-helper-service.sh --remove stop + disable + remove the unit/autostart entry
#                                                 (macOS: also the launcher app, unless --keep-launcher follows)
#
# Idempotent: safe to run from `make up` every time.
# Test hooks: HELPER_UNAME_S (pretend to be Darwin/Linux), HELPER_LAUNCHCTL (a stub launchctl),
# HELPER_HANDOVER_WAIT (seconds to wait for a running action before the restart; default 60),
# HELPER_LAUNCHER_BUILD (a stub launcher build.sh: `--print-hash`, `--out <dir>`), HELPER_APPS_DIR (default
# ~/Applications), HELPER_TCC_WAIT (seconds to wait for an answer to the Documents prompt; default 120).
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
SELF="$ROOT/scripts/install-helper-service.sh"
HELPER="$ROOT/worker/host-helper.sh"
UNIT_NAME="whisper-asr-helper.service"
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
UNIT="$UNIT_DIR/$UNIT_NAME"
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
AUTOSTART="$AUTOSTART_DIR/whisper-asr-helper.desktop"
MODE="${1:-install}"
UNAME_S="${HELPER_UNAME_S:-$(uname -s)}"
LAUNCHCTL="${HELPER_LAUNCHCTL:-launchctl}"
AGENT_LABEL="local.whisper-asr.helper"
AGENT_DIR="$HOME/Library/LaunchAgents"
AGENT="$AGENT_DIR/$AGENT_LABEL.plist"
HELPER_LOG="$ROOT/run/helper/helper.log"   # the same log `host-helper.sh start` (and the launcher's child) appends to
HANDOVER_WAIT="${HELPER_HANDOVER_WAIT:-60}"  # seconds an install waits for a running action before the restart
OPT="${2:-}"
LAUNCHER_NAME="Whisper ASR Helper"
APPS_DIR="${HELPER_APPS_DIR:-$HOME/Applications}"   # never Documents: launchd must exec a binary outside it
LAUNCHER_APP="$APPS_DIR/$LAUNCHER_NAME.app"
LAUNCHER_EXE="$LAUNCHER_APP/Contents/MacOS/WhisperASRHelper"
LAUNCHER_BUILD="${HELPER_LAUNCHER_BUILD:-$ROOT/dictate/mac/helper-launcher/build.sh}"
LAUNCHER_OUT="$ROOT/dictate/mac/build.noindex"
LAUNCHER_LOGS="$HOME/Library/Logs/whisper-asr"
LAUNCHER_LOG="$LAUNCHER_LOGS/helper-launcher.log"
LAUNCHER_STATE="$LAUNCHER_LOGS/helper-launcher.state"   # one line, written by the launcher (see its main.swift)
LAUNCHD_LOG="$LAUNCHER_LOGS/helper-launchd.log"
TCC_WAIT="${HELPER_TCC_WAIT:-120}"

have_systemd() {
  command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1
}

write_unit() {
  mkdir -p "$UNIT_DIR"
  cat > "$UNIT.tmp.$$" <<EOF
[Unit]
Description=Whisper ASR host helper (This machine bridge for the app)
After=default.target

[Service]
Type=simple
WorkingDirectory=$ROOT
ExecStart=/bin/sh $HELPER run
Restart=on-failure
RestartSec=3
StartLimitIntervalSec=60
StartLimitBurst=5
Environment=PATH=/usr/local/bin:/usr/bin:/bin
Environment=HOME=$HOME

[Install]
WantedBy=default.target
EOF
  mv "$UNIT.tmp.$$" "$UNIT"
  systemctl --user daemon-reload
}

# The helper is a systemd *user* service, so it can start without the session's display variables (that is how a
# Start from the dictation card after a reboot ended up with no window). Importing them into the user manager's
# environment means a freshly (re)started helper already has them; worker/dictate-install.sh also discovers the
# session on its own, so this is the cheap first half, not the only half. No sudo, no root, no new unit setting:
# only the variables that exist in *this* process are imported, and a failure here never fails the install.
import_session_env() {
  _vars=""
  if [ -n "${DISPLAY:-}" ]; then _vars="DISPLAY"; fi
  if [ -n "${WAYLAND_DISPLAY:-}" ]; then _vars="${_vars:+$_vars }WAYLAND_DISPLAY"; fi
  if [ -n "${XDG_CURRENT_DESKTOP:-}" ]; then _vars="${_vars:+$_vars }XDG_CURRENT_DESKTOP"; fi
  if [ -z "$_vars" ]; then
    echo "host helper: no session display to import (the helper finds the session when it starts the app)"
    return 0
  fi
  # $_vars is deliberately unquoted: it is a fixed list of variable names, never user input.
  if systemctl --user import-environment $_vars >/dev/null 2>&1; then
    echo "host helper: imported $_vars into the user session (the helper can start the app after a reboot)"
  else
    echo "host helper: could not import $_vars (not fatal; the helper finds the session when it starts the app)"
  fi
  return 0
}

write_autostart() {
  mkdir -p "$AUTOSTART_DIR"
  # Escape single quotes for the sh -c argument (the repo path normally has none).
  _h=$(printf '%s' "$HELPER" | sed "s/'/'\\\\''/g")
  cat > "$AUTOSTART.tmp.$$" <<EOF
[Desktop Entry]
Type=Application
Name=Whisper ASR helper
Comment=Starts the host helper that lets the app manage this machine
Exec=/bin/sh -c 'sh '$_h' start'
Terminal=false
NoDisplay=true
X-GNOME-Autostart-enabled=true
EOF
  mv "$AUTOSTART.tmp.$$" "$AUTOSTART"
}

# --- macOS: a per-user LaunchAgent (G2-S0) ---
xml_escape() { printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'; }

agent_path() {  # launchd starts agents with a bare PATH: this shell's PATH (absolute entries, each once), then the
  _p=""          # fixed list, so docker (/usr/local/bin or /opt/homebrew/bin) is found even from a bare `make up`
  _ifs=$IFS; IFS=:
  for _e in $PATH /usr/local/bin /opt/homebrew/bin /usr/bin /bin /usr/sbin /sbin; do
    case "$_e" in /*) ;; *) continue ;; esac            # "", ".", relative dirs: never in a login agent's PATH
    case ":$_p:" in *":$_e:"*) ;; *) _p="${_p:+$_p:}$_e" ;; esac
  done
  IFS=$_ifs
  printf '%s' "$_p"
}

launcher_verifies() {  # the installed bundle is intact (codesign when the host has it)
  [ -x "$LAUNCHER_EXE" ] || return 1
  command -v codesign >/dev/null 2>&1 || return 0
  codesign --verify --strict "$LAUNCHER_APP" 2>/dev/null
}

launcher_authority() {  # the installed bundle's signing authority ("" = ad-hoc, or no codesign to ask)
  command -v codesign >/dev/null 2>&1 || return 0
  codesign -dv "$LAUNCHER_APP" 2>&1 | sed -n 's/^Authority=//p' | head -n 1
}

identity_available() {  # the local signing identity build.sh would use now (LAUNCHER_SIGN_ID=- means ad-hoc)
  [ "${LAUNCHER_SIGN_ID:-}" = - ] && return 1
  command -v security >/dev/null 2>&1 || return 1
  security find-identity -p codesigning 2>/dev/null | grep -q '"Whisper Dictate Local"'
}

keep_installed_launcher() {  # after a failed update: 0 = the installed launcher still verifies and stays in use
  if launcher_verifies; then
    echo "WARNING host helper: keeping the installed $LAUNCHER_APP" >&2
    return 0
  fi
  return 1
}

install_launcher() {  # build + copy the launcher into $APPS_DIR when missing or changed; 1 = no usable launcher
  _want=$(sh "$LAUNCHER_BUILD" --print-hash 2>/dev/null) || _want=""
  _have=$(cat "$LAUNCHER_APP/Contents/Resources/source-hash" 2>/dev/null) || _have=""
  _force=""
  if launcher_verifies; then
    if [ -z "$_want" ]; then   # S2: the source hash is unknown: keep what works rather than rebuild on every run
      echo "WARNING host helper: cannot compute the launcher's source hash ($LAUNCHER_BUILD --print-hash);" \
        "keeping the installed $LAUNCHER_APP" >&2
      return 0
    fi
    # Unchanged: never rebuilt (with ad-hoc signing every rebuild would make macOS ask for Documents access again).
    # S2: except an ad-hoc launcher once the local identity exists: re-signed with it, the grant then survives rebuilds.
    if [ "$_want" = "$_have" ]; then
      if [ -n "$(launcher_authority)" ] || ! identity_available; then return 0; fi
      echo "host helper: re-signing $LAUNCHER_NAME.app with Whisper Dictate Local (it was ad-hoc signed)"
      _force="--force"
    fi
  fi
  # $_force is empty or the one fixed flag
  if ! _out=$(sh "$LAUNCHER_BUILD" --out "$LAUNCHER_OUT" $_force 2>&1) || [ ! -x "$LAUNCHER_OUT/$LAUNCHER_NAME.app/Contents/MacOS/WhisperASRHelper" ]; then
    printf '%s\n' "$_out" | tail -n 5 | sed 's/^/  /' >&2
    if launcher_verifies; then
      echo "WARNING host helper: could not rebuild $LAUNCHER_NAME.app; keeping the installed one ($LAUNCHER_APP)" >&2
      return 0
    fi
    echo "ERROR host helper: could not build $LAUNCHER_NAME.app ($LAUNCHER_BUILD)" >&2
    return 1
  fi
  printf '%s\n' "$_out" | sed 's/^/  /'
  mkdir -p "$APPS_DIR"
  _tmp="$LAUNCHER_APP.tmp.$$"; _old="$LAUNCHER_APP.old.$$"
  rm -rf "$_tmp" "$_old"
  if command -v ditto >/dev/null 2>&1; then _cp="ditto"; else _cp="cp -R"; fi
  # $_cp is one of two fixed commands. S1: the swap is two renames (the app is missing only between them, never
  # half-copied); a running launcher keeps its (renamed, then unlinked) files, so replacing it is safe.
  if ! $_cp "$LAUNCHER_OUT/$LAUNCHER_NAME.app" "$_tmp"; then
    rm -rf "$_tmp"
    echo "ERROR host helper: could not copy the launcher to $APPS_DIR" >&2
    keep_installed_launcher; return
  fi
  # I5: the new bundle must verify before it replaces anything (a broken one would be SIGKILLed at every login)
  if command -v codesign >/dev/null 2>&1 && ! codesign --verify --strict "$_tmp" 2>/dev/null; then
    rm -rf "$_tmp"
    echo "ERROR host helper: the new $LAUNCHER_NAME.app does not verify (codesign --verify --strict); not installed" >&2
    keep_installed_launcher; return
  fi
  if [ -e "$LAUNCHER_APP" ] && ! mv "$LAUNCHER_APP" "$_old"; then
    rm -rf "$_tmp"; echo "ERROR host helper: could not replace $LAUNCHER_APP" >&2
    keep_installed_launcher; return
  fi
  if ! mv "$_tmp" "$LAUNCHER_APP" || ! launcher_verifies; then   # the old one is kept until the new one verifies
    rm -rf "$LAUNCHER_APP" "$_tmp"; [ -e "$_old" ] && mv "$_old" "$LAUNCHER_APP"
    echo "ERROR host helper: could not install $LAUNCHER_APP, or it does not verify (codesign --verify --strict)" >&2
    keep_installed_launcher; return
  fi
  rm -rf "$_old"
  echo "host helper: installed $LAUNCHER_APP"
}

INSTALL_LOCK="$LAUNCHER_LOGS/.install.lock"   # S1: one install/remove at a time (a dir: mkdir is atomic)
release_install_lock() { [ "$(cat "$INSTALL_LOCK/pid" 2>/dev/null)" = "$$" ] && rm -rf "$INSTALL_LOCK"; return 0; }
take_install_lock() {  # waits for another install (bounded); a dead holder's lock is taken over
  mkdir -p "$LAUNCHER_LOGS"
  _i=0; _max=$((HANDOVER_WAIT + TCC_WAIT + 120)); _said=0
  while ! mkdir "$INSTALL_LOCK" 2>/dev/null; do
    _o=$(cat "$INSTALL_LOCK/pid" 2>/dev/null) || _o=""
    if [ -n "$_o" ] && ! kill -0 "$_o" 2>/dev/null; then rm -rf "$INSTALL_LOCK"; continue; fi
    if [ -z "$_o" ] && [ "$_i" -ge 5 ]; then rm -rf "$INSTALL_LOCK"; continue; fi   # holder died before its pid
    if [ "$_said" = 0 ]; then echo "host helper: another install is running (pid ${_o:-?}); waiting for it"; _said=1; fi
    _i=$((_i + 1))
    if [ "$_i" -ge "$_max" ]; then
      echo "ERROR host helper: another install (pid ${_o:-?}) still holds $INSTALL_LOCK after ${_max}s" >&2
      return 1
    fi
    sleep 1
  done
  echo $$ > "$INSTALL_LOCK/pid"
  trap release_install_lock EXIT
  trap 'exit 130' INT; trap 'exit 143' TERM
}

write_agent() {
  mkdir -p "$AGENT_DIR" "${HELPER_LOG%/*}" "$LAUNCHER_LOGS"
  _root=$(xml_escape "$ROOT"); _exe=$(xml_escape "$LAUNCHER_EXE"); _log=$(xml_escape "$LAUNCHD_LOG")
  _path=$(xml_escape "$(agent_path)"); _home=$(xml_escape "$HOME")
  _lang=""   # the helper's messages and the tools it runs keep the user's locale (launchd sets none)
  if [ -n "${LANG:-}" ]; then _lang="
    <key>LANG</key>
    <string>$(xml_escape "$LANG")</string>"; fi
  cat > "$AGENT.tmp.$$" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$AGENT_LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$_exe</string>
    <string>$_root</string>
  </array>
  <key>WorkingDirectory</key>
  <string>$_home</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key>
    <string>$_path</string>
    <key>HOME</key>
    <string>$_home</string>$_lang
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <dict>
    <key>SuccessfulExit</key>
    <false/>
  </dict>
  <key>ThrottleInterval</key>
  <integer>10</integer>
  <key>ProcessType</key>
  <string>Standard</string>
  <key>AbandonProcessGroup</key>
  <true/>
  <key>StandardOutPath</key>
  <string>$_log</string>
  <key>StandardErrorPath</key>
  <string>$_log</string>
</dict>
</plist>
EOF
  chmod 644 "$AGENT.tmp.$$"
  mv "$AGENT.tmp.$$" "$AGENT"
}

agent_domain() { echo "gui/$(id -u)"; }
agent_loaded() { "$LAUNCHCTL" print "$(agent_domain)/$AGENT_LABEL" >/dev/null 2>&1; }

agent_unload() {  # bootout when loaded (it TERMs the helper, which exits cleanly); 1 = it is still loaded
  _i=0
  while agent_loaded; do
    [ "$_i" -ge 5 ] && return 1
    "$LAUNCHCTL" bootout "$(agent_domain)/$AGENT_LABEL" >/dev/null 2>&1 || true
    _i=$((_i + 1))
    agent_loaded || return 0
    sleep 1
  done
  return 0
}

agent_load() {  # bootstrap, retried: right after a bootout launchd can briefly answer "Input/output error"
  _i=0
  while :; do
    if _err=$("$LAUNCHCTL" bootstrap "$(agent_domain)" "$AGENT" 2>&1); then return 0; fi
    agent_loaded && return 0                     # "already loaded" / a late I/O error after it did load
    _i=$((_i + 1))
    if [ "$_i" -ge 5 ]; then
      echo "ERROR host helper: launchctl bootstrap $(agent_domain) $AGENT failed: $_err" >&2
      return 1
    fi
    sleep 1
  done
}

agent_wait() {  # the helper the agent started: up to 10 s, or $TCC_WAIT while the Documents prompt is open
  _i=0; _limit=50; _asked=0      # 0.2 s ticks
  while [ "$_i" -lt "$_limit" ]; do
    if sh "$HELPER" status 2>/dev/null | grep -q "helper: running"; then
      sh "$HELPER" status
      return 0
    fi
    _st=$(cat "$LAUNCHER_STATE" 2>/dev/null) || _st=""
    case "$_st" in
      checking)   # the launcher is blocked in its first access to the repo: macOS shows the prompt
        if [ "$_asked" = 0 ] && [ "$_i" -ge 5 ]; then
          echo "macOS is asking for Documents access for Whisper ASR Helper — click Allow (waiting up to ${TCC_WAIT}s)"
          _asked=1; _limit=$((TCC_WAIT * 5))
        fi ;;
      denied|missing|error) agent_fallback "$_st"; return 0 ;;
      exited*|stopped)   # W3: final, unless launchd already runs the job again (a kickstart's old instance wrote it)
        if ! agent_job_running; then
          sh "$HELPER" status 2>/dev/null | grep -q "helper: running" && { sh "$HELPER" status; return 0; }
          agent_fallback "$_st"; return 0
        fi ;;
    esac
    _i=$((_i + 1)); sleep 0.2
  done
  if [ "$_asked" = 1 ]; then agent_fallback unanswered; else agent_fallback timeout; fi
}

agent_job_running() { "$LAUNCHCTL" print "$(agent_domain)/$AGENT_LABEL" 2>/dev/null | grep -q "state = running"; }

agent_fallback() {  # reason: no helper came up from the agent; this session gets an ad-hoc one (as before G2-S0)
  case "$1" in
    denied)
      echo "ERROR host helper: macOS denied Whisper ASR Helper access to the Documents folder (see $LAUNCHER_LOG)." \
        "Allow it in System Settings > Privacy & Security > Files & Folders > Whisper ASR Helper > Documents Folder," \
        "or add ~/Applications/Whisper ASR Helper.app under System Settings > Privacy & Security > Full Disk Access" \
        "(Files & Folders has no + button), or ask again: tccutil reset SystemPolicyDocumentsFolder" \
        "local.whisper-asr.helper-launcher; then run $SELF" >&2 ;;
    "exited 0"|stopped)
      echo "ERROR host helper: the LaunchAgent's helper ended at once (launcher state: $1; see $HELPER_LOG and" \
        "$LAUNCHER_LOG). A clean exit is not restarted: the LaunchAgent stays down until the next login" >&2 ;;
    exited*)
      echo "ERROR host helper: the LaunchAgent's helper exited with status ${1#exited }; see $HELPER_LOG and" \
        "$LAUNCHER_LOG (launchd retries it; this session uses an ad-hoc helper, the retry then defers to it)" >&2 ;;
    unanswered)
      echo "WARNING host helper: no answer to the Documents prompt after ${TCC_WAIT}s; if you click Allow later the" \
        "LaunchAgent's helper defers to this session's one and takes over at the next login" >&2 ;;
    timeout)
      echo "WARNING host helper: the LaunchAgent is loaded but not running; see $HELPER_LOG and $LAUNCHER_LOG" >&2 ;;
    *)
      echo "ERROR host helper: the launcher could not start the helper ($1; see $LAUNCHER_LOG)" >&2 ;;
  esac
  sh "$HELPER" start >/dev/null 2>&1 || true
  _p=$(helper_pid)
  if [ -n "$_p" ]; then
    echo "host helper: started an ad-hoc helper for this session instead (pid $_p; it does not survive a reboot)" >&2
  else
    echo "ERROR host helper: no helper is running; see $HELPER_LOG" >&2
  fi
}

helper_pid() {  # the running helper's pid (ad-hoc or the agent's), empty when none
  sh "$HELPER" status 2>/dev/null | sed -n 's/^helper: running (pid \([0-9][0-9]*\)).*/\1/p'
}

helper_busy() {  # a live helper is running an action: a status file says "running" AND its `_action` runner is
  [ -n "$(helper_pid)" ] || return 1    # alive (a crash leaves "running" behind). Queued requests stay on disk for
  _procs=""                             # the next helper. No ps: assume busy (the wait is bounded).
  for _f in "$ROOT/run/helper/status"/*.json; do
    [ -f "$_f" ] && grep -q '"status": "running", "steps"' "$_f" || continue
    if [ -z "$_procs" ]; then           # S-c: ps only once a "running" file was found
      _procs=$(ps -A -ww -o command= 2>/dev/null) || return 0
    fi
    _id=${_f##*/}; _id=${_id%.json}
    case "$_procs" in *"$HELPER _action $_id "*) return 0 ;; esac
  done
  return 1
}

wait_idle() {  # a restart TERMs the helper, which cancels its action: let a card action finish first (bounded)
  helper_busy || return 0
  echo "host helper: an action is running; waiting up to ${HANDOVER_WAIT}s for it to finish before the restart"
  _i=0
  while [ "$_i" -lt "$HANDOVER_WAIT" ]; do
    sleep 1; _i=$((_i + 1))
    helper_busy || return 0
  done
  return 1
}

stop_adhoc() {  # stop a helper started by `host-helper.sh start`; fail rather than let a second one start
  _old=$(helper_pid)
  [ -n "$_old" ] || return 0
  sh "$HELPER" stop >/dev/null 2>&1 || true
  _i=0
  while kill -0 "$_old" 2>/dev/null; do
    _i=$((_i + 1))
    if [ "$_i" -ge 20 ]; then
      echo "ERROR host helper: the running helper (pid $_old) did not stop; not starting a second one" >&2
      return 1
    fi
    sleep 0.5
  done
  echo "host helper: stopped the running helper (pid $_old); launchd takes over"
}

install_darwin() {
  if ! install_launcher; then
    # No usable launcher: a plist would only fail (launchd cannot run the helper from Documents itself), and an
    # existing one would exec a missing or broken launcher at every login. Remove that plist (no bootout: a running
    # helper keeps serving) and keep this session served by a helper (`start` is idempotent).
    _note="no LaunchAgent is written"
    if [ -f "$AGENT" ]; then rm -f "$AGENT"; _note="removed $AGENT (it would fail at the next login)"; fi
    sh "$HELPER" start >/dev/null 2>&1 || true
    if [ -n "$(helper_pid)" ]; then
      echo "ERROR host helper: no usable launcher, so $_note; a helper runs for this session (pid $(helper_pid))" \
        "but will not survive a reboot until $SELF succeeds" >&2
      return 0
    fi
    echo "ERROR host helper: no launcher and no helper could be started; see $HELPER_LOG" >&2
    return 1
  fi
  write_agent
  rm -f "$AUTOSTART" 2>/dev/null || true         # an older install on this Mac wrote the (ignored) XDG entry
  if ! wait_idle; then
    # Still busy: keep that helper. The plist is in place, so launchd starts the helper at the next login; loading
    # it now would only have its `run` refuse (exit 0) next to the busy one.
    echo "WARNING host helper: an action is still running; left the current helper (pid $(helper_pid)) alone." \
      "The LaunchAgent takes over at the next login, or run $SELF again when the action is done." >&2
    return 0
  fi
  if ! agent_unload; then                       # our own agent (a reinstall): bootout TERMs it, it exits cleanly
    # launchd would not let go of it: restart that job in place rather than stop its helper and leave none.
    echo "WARNING host helper: could not boot out the loaded agent; restarting it (launchctl kickstart -k)." \
      "The new plist applies at the next login." >&2
    rm -f "$LAUNCHER_STATE"
    "$LAUNCHCTL" kickstart -k "$(agent_domain)/$AGENT_LABEL" >/dev/null 2>&1 \
      || echo "WARNING host helper: launchctl kickstart -k $(agent_domain)/$AGENT_LABEL failed" >&2
    agent_wait
    return 0
  fi
  if ! stop_adhoc; then                         # an ad-hoc helper (make dev, an older make up): one helper only
    kill -0 "$_old" 2>/dev/null && return 0     # the old one still serves the app; make up goes on (ERROR above)
    return 1
  fi
  rm -f "$LAUNCHER_STATE"                      # only the state of the launcher this bootstrap starts counts
  if ! agent_load; then
    sh "$HELPER" start >/dev/null 2>&1 || true   # back to the state before: an ad-hoc helper for this session
    if [ -n "$(helper_pid)" ]; then
      echo "ERROR host helper: the LaunchAgent is written but not loaded; started an ad-hoc helper instead" \
        "(it will not survive a reboot until $SELF succeeds)" >&2
      return 0                                  # a helper runs: make up still starts the app and the worker
    fi
    echo "ERROR host helper: the LaunchAgent is not loaded and no helper could be started; see $HELPER_LOG" >&2
    return 1
  fi
  echo "host helper: enabled as a LaunchAgent ($AGENT_LABEL, $AGENT)"
  agent_wait
}

stop_helper() {
  if have_systemd; then
    systemctl --user stop "$UNIT_NAME" >/dev/null 2>&1 || true
  fi
  sh "$HELPER" stop >/dev/null 2>&1 || true
}

if [ "$UNAME_S" = Darwin ]; then
  case "$HANDOVER_WAIT" in ""|*[!0-9]*) echo "ERROR HELPER_HANDOVER_WAIT must be a number of seconds" >&2; exit 2 ;; esac
  case "$TCC_WAIT" in ""|*[!0-9]*) echo "ERROR HELPER_TCC_WAIT must be a number of seconds" >&2; exit 2 ;; esac
  case "$MODE $OPT" in
    "install "|"--status "|"--stop "|"--remove "|"--remove --keep-launcher") ;;
    *) echo "usage: $0 [--status|--stop|--remove [--keep-launcher]]" >&2; exit 2 ;;
  esac
  case "$MODE" in
    install) take_install_lock || exit 0; install_darwin ;;
    --status)
      if [ -f "$AGENT" ] && agent_loaded; then
        echo "LaunchAgent: $AGENT (loaded)"
        "$LAUNCHCTL" print "$(agent_domain)/$AGENT_LABEL" 2>&1 | grep -E '^[[:space:]]*(state|pid|last exit code) =' || true
      elif [ -f "$AGENT" ]; then
        echo "LaunchAgent: $AGENT (not loaded; it starts at the next login, or run $SELF)"
      else
        echo "host helper: not installed as a LaunchAgent (run $SELF)"
      fi
      if [ -x "$LAUNCHER_EXE" ]; then
        echo "launcher: $LAUNCHER_APP (last state: $(cat "$LAUNCHER_STATE" 2>/dev/null || echo none); log $LAUNCHER_LOG)"
      else
        echo "launcher: not installed ($LAUNCHER_APP)"
      fi
      sh "$HELPER" status
      ;;
    --stop)
      # A clean exit: KeepAlive only restarts after a crash, so the helper stays down until the next login.
      sh "$HELPER" stop >/dev/null 2>&1 || true
      echo "host helper: stopped (still enabled for the next login)"
      ;;
    --remove)
      take_install_lock || exit 1
      agent_unload || echo "WARNING host helper: the LaunchAgent is still loaded after 5 boot-outs;" \
        "removing its plist anyway (it is gone after the next logout)" >&2
      sh "$HELPER" stop >/dev/null 2>&1 || true
      rm -f "$AGENT" "$AUTOSTART"
      echo "host helper: LaunchAgent removed"
      if [ "$OPT" = --keep-launcher ]; then
        echo "host helper: kept $LAUNCHER_APP (--keep-launcher)"
      elif [ -e "$LAUNCHER_APP" ]; then
        rm -rf "$LAUNCHER_APP" "$LAUNCHER_STATE"
        echo "host helper: removed $LAUNCHER_APP (macOS keeps its Documents permission; to forget it:" \
          "tccutil reset SystemPolicyDocumentsFolder local.whisper-asr.helper-launcher)"
      fi
      ;;
  esac
  exit 0
fi

case "$MODE" in
  install)
    if have_systemd; then
      write_unit
      systemctl --user enable "$UNIT_NAME" >/dev/null
      # Before the start: the unit inherits the manager's environment, so this is what a fresh helper sees.
      import_session_env
      # Stop the ad-hoc helper first, then let the unit own it (one helper only).
      stop_helper
      systemctl --user start "$UNIT_NAME"
      rm -f "$AUTOSTART" 2>/dev/null || true
      echo "host helper: enabled as a user service ($UNIT_NAME)"
      systemctl --user --no-pager --lines=0 status "$UNIT_NAME" 2>/dev/null | head -3 || true
    else
      write_autostart
      sh "$HELPER" start >/dev/null 2>&1 || true
      echo "host helper: no user systemd; wrote the XDG autostart entry instead"
    fi
    ;;
  --status)
    if have_systemd && [ -f "$UNIT" ]; then
      systemctl --user --no-pager status "$UNIT_NAME" 2>&1 | head -12
    elif [ -f "$AUTOSTART" ]; then
      echo "autostart entry: $AUTOSTART"
    else
      echo "host helper: not installed as a service/autostart (run $SELF)"
    fi
    ;;
  --stop)
    stop_helper
    echo "host helper: stopped (still enabled for the next login)"
    ;;
  --remove)
    stop_helper
    if have_systemd; then
      systemctl --user disable "$UNIT_NAME" >/dev/null 2>&1 || true
    fi
    rm -f "$UNIT" "$AUTOSTART"
    if have_systemd; then systemctl --user daemon-reload; fi
    echo "host helper: service/autostart removed"
    ;;
  *)
    echo "usage: $0 [--status|--stop|--remove]" >&2
    exit 2
    ;;
esac
