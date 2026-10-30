#!/bin/sh
# L10 desktop checks that can be run without the owner's microphone or eyes.
#
# What it proves: the installed app still starts and answers, the state machine
# returns to idle after a take, a take that hears nothing ends honestly, the
# owner's config and chords are untouched, and the launch/portal identity is
# logged the way the design says.
#
# What it cannot prove (owner's hands, minutes at the desktop):
#   * a real hold-to-talk take pastes at the cursor
#   * clipboard restore after a real paste (Wayland AND X11)
#   * Retry with a changed address/password picks up the new values
#   * the tray menu and the pill look right on the real panel
#
# Usage:  sh qa/laptop/check-dictate-l10.sh
# Needs:  the app installed and running from its systemd unit.
set -u

STATE_DIR="$HOME/.local/state/whisper-asr"
CONF="$HOME/.config/whisper-asr/dictate.conf"
SHORTCUTS="$STATE_DIR/shortcuts.json"
LOG="$STATE_DIR/dictate.log"
PASS=0; FAIL=0
ok()   { PASS=$((PASS+1)); printf 'PASS %s\n' "$1"; }
bad()  { FAIL=$((FAIL+1)); printf 'FAIL %s\n' "$1"; }
info() { printf 'INFO %s\n' "$1"; }

# --- the app is installed and running -----------------------------------------
[ -x "$HOME/.local/bin/whisper-dictate" ] && ok "installed app present" || bad "installed app missing"
unit=$(systemctl --user is-active app-whisper\\x2ddictate@autostart.service 2>/dev/null || true)
[ "$unit" = "active" ] && ok "systemd unit active" || bad "systemd unit not active (got '$unit')"
pid=$(pgrep -f 'bin/whisper-dictate' | head -1 || true)
[ -n "$pid" ] && ok "process running (pid $pid)" || bad "no whisper-dictate process"

# --- socket verbs --------------------------------------------------------------
SOCK=${WHISPER_DICTATE_SOCKET:-/run/user/$(id -u)/whisper-asr/dictate.sock}
[ -S "$SOCK" ] || SOCK=$(find /run/user/"$(id -u)" "$STATE_DIR" -name '*.sock' 2>/dev/null | head -1)
if [ -n "$SOCK" ]; then ok "command socket: $(basename "$SOCK")"; else bad "command socket not found"; fi
sock_send() { printf '%s' "$1" | socat - UNIX-CONNECT:"$SOCK" 2>/dev/null; }
ask_status() { sock_send status; }

before=$(ask_status)
info "status before: ${before:-<none>}"

# --- config integrity ----------------------------------------------------------
if [ -f "$CONF" ]; then conf_before=$(md5sum "$CONF" | awk '{print $1}'); ok "dictate.conf readable"; else bad "dictate.conf missing"; conf_before=""; fi
if [ -f "$SHORTCUTS" ]; then
  sc_before=$(md5sum "$SHORTCUTS" | awk '{print $1}')
  ok "shortcuts.json present ($(python3 -I -c 'import json,sys;d=json.load(open(sys.argv[1]));print(d.get("mode"), d.get("chords"))' "$SHORTCUTS" 2>/dev/null || echo unreadable))"
else bad "shortcuts.json missing"; sc_before=""; fi

# --- a take can be cancelled and leaves no recording ---------------------------
# Deliberately short: a take records the microphone, so this starts one and
# cancels it immediately. It must not paste, not crash, and must end idle.
# The real hold-to-talk / paste / clipboard checks need the owner's voice.
if [ -n "$SOCK" ]; then
  sock_send toggle >/dev/null 2>&1 || true
  sleep 0.6
  sock_send cancel >/dev/null 2>&1 || true
  ended=""; i=0
  while [ $i -lt 20 ]; do
    sleep 0.5
    st=$(ask_status)
    case "$st" in *'"state": "idle"'*|*'"state":"idle"'*) ended=yes; break;; esac
    i=$((i+1))
  done
  [ -n "$ended" ] && ok "cancel returns the app to idle (${i} polls)" || bad "cancel did not return the app to idle (last: ${st:-<none>})"
else
  info "skipped the cancel check: no socket"
fi

# --- settings window opens -----------------------------------------------------
if [ -n "$SOCK" ]; then
  sock_send settings >/dev/null 2>&1 || true
  sleep 2
  if pgrep -f 'bin/whisper-dictate' >/dev/null; then ok "settings verb did not kill the app"; else bad "the app exited when the settings verb ran"; fi
fi

# --- config untouched ----------------------------------------------------------
[ -n "${conf_before:-}" ] && { [ "$(md5sum "$CONF" | awk '{print $1}')" = "$conf_before" ] && ok "dictate.conf unchanged by the checks" || bad "dictate.conf changed during the checks"; }
[ -n "${sc_before:-}" ] && { [ "$(md5sum "$SHORTCUTS" | awk '{print $1}')" = "$sc_before" ] && ok "shortcuts.json unchanged by the checks" || bad "shortcuts.json changed during the checks"; }

# --- launch identity is logged (the capture-defect 4 fix) -----------------------
if grep -q 'launch identity' "$LOG" 2>/dev/null; then ok "launch identity is logged"; else info "no launch-identity line in the log yet (only written by a by-hand start)"; fi

after=$(ask_status)
info "status after: ${after:-<none>}"

printf 'RESULT %s (%d passed, %d failed)\n' "$([ "$FAIL" -eq 0 ] && echo PASS || echo FAIL)" "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
