#!/bin/sh
# Whisper Dictate installer (change 42i, P8 · dictation setup card). Runs on the HOST, called by
# worker/host-helper.sh one step at a time: the app's web server is in a container and can never write
# ~/.local, ~/.config/autostart or the KDE application menu itself.
#   sh worker/dictate-install.sh step <mode> <step>   one installer step (the helper's step loop)
#   sh worker/dictate-install.sh status               one JSON line for run/helper/dictate.json
#   sh worker/dictate-install.sh start [--settings]   start the installed app detached
#   sh worker/dictate-install.sh stop                 stop it
#   sh worker/dictate-install.sh layout               print the paths (debugging)
# Modes: enable | turn_off | uninstall | set_shortcuts | set_autostart | open | open_settings.
# Every step is idempotent and nothing already installed is rolled back when a step fails: the helper marks
# that step failed, leaves the later ones pending and shows the path in the action's error. Retry re-runs
# the whole action.
# The shortcuts are registered by writing X-KDE-Shortcuts into the .desktop entries and running
# kbuildsycoca6 (the mechanism the owner verified) — no kwriteconfig, no D-Bus, no session restart.
# KDE runs an entry's Exec line verbatim when its chord is pressed, so each chord needs its own entry:
# the dictate chord lives on the HIDDEN whisper-dictate-dictate.desktop whose Exec is `--toggle`, the translate
# chord on whisper-dictate-translate.desktop (`--translate`). The visible entry has no chord and no argument —
# it only opens/starts the tray app. (Before this, a pressed chord launched the app with no verb, so an instance
# that was already running logged "already running; no verb requested" and never started a take.)
# The chords are validated against a strict whitelist here and written from a fixed template; request
# content is never interpolated into a command.
# Test hooks: HOME / XDG_DATA_HOME / XDG_CONFIG_HOME / XDG_STATE_HOME isolate every write (a temp HOME keeps
# the owner's ~/.local, ~/.config and ~/.local/state untouched); DICTATE_SRC (default <repo>/dictate/linux) is
# what gets installed; DICTATE_KBUILDSYCOCA (default kbuildsycoca6) is the KDE menu cache refresher — always
# stub it in tests, never run the real one against a throwaway HOME; DICTATE_UMASK_PROBE=<path> (test)
# records the mode of each temp file while it is being written.
set -u
LC_ALL=C   # this shell only (paths and chord comparisons; the app keeps the user locale)

ROOT=$(cd "$(dirname "$0")/.." && pwd)
SRC="${DICTATE_SRC:-$ROOT/dictate/linux}"
[ -n "${HOME:-}" ] || { echo "HOME is not set" >&2; exit 2; }

BIN_DIR="$HOME/.local/bin"
BIN="$BIN_DIR/whisper-dictate"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
CONF_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
STATE_HOME="${XDG_STATE_HOME:-$HOME/.local/state}"
SHARE="$DATA_HOME/whisper-dictate"
APPS="$DATA_HOME/applications"
ENTRY="$APPS/whisper-dictate.desktop"                      # visible: opens the tray app, carries no chord
DENTRY="$APPS/whisper-dictate-dictate.desktop"             # hidden: the dictate chord -> --toggle
TENTRY="$APPS/whisper-dictate-translate.desktop"           # hidden: the translate chord -> --translate
AUTOSTART="$CONF_HOME/autostart/whisper-dictate.desktop"
CONF="$CONF_HOME/whisper-asr/dictate.conf"
CONF_EXAMPLE="$SRC/dictate.conf.example"
STATE="$STATE_HOME/whisper-asr"
RECORD="$STATE/installed.json"
PIDF="$STATE/dictate.pid"
LOGF="$STATE/dictate.log"
KDESYCO="${DICTATE_KBUILDSYCOCA:-kbuildsycoca6}"

CHORD_D=${DICTATE_CHORD_DICTATE:-}
CHORD_T=${DICTATE_CHORD_TRANSLATE:-}
APP_URL=${DICTATE_APP_URL:-}
WANT_AUTOSTART=${DICTATE_AUTOSTART:-1}
REMOVE_SETTINGS=${DICTATE_REMOVE_SETTINGS:-0}
DEFAULT_D="Meta+Alt+D"
DEFAULT_T="Meta+Alt+T"
# The languages the second dictation key may translate into (the GTK app's TRANSLATE_TARGET). One fixed
# allowlist, mirrored in the app's API; anything else is reported as `en` — this script never rewrites the
# config, it only reads it.
TRANSLATE_TARGETS="en ar fr es de it pt nl tr ru uk pl fa ur hi zh ja ko he sv id cs ro el vi th"
DEFAULT_TRANSLATE_TARGET=en
TRANSLATE_TARGET=$DEFAULT_TRANSLATE_TARGET
MODE=""; STEP=""

# --- output ---
# The helper turns the last line containing ERROR into the action's error text, so failures go out as
# "ERROR <what and where>" and nothing else prints that word.
note() { echo "$*"; }
die() { echo "ERROR $*" >&2; exit 1; }

pretty() {  # /home/you/.local/x -> ~/.local/x (the copy the card shows)
  case "$1" in
    "$HOME"/*) printf '~%s' "${1#"$HOME"}" ;;
    *) printf '%s' "$1" ;;
  esac
}

wrote_error() {  # path: the one sentence the card shows for any write failure
  echo "Couldn't write $(pretty "$1") — the folder is read-only. Nothing else was changed."
}

# --- files ---
ensure_dir() {
  mkdir -p "$1" 2>/dev/null && [ -w "$1" ] && return 0
  echo "ERROR $(wrote_error "$1")" >&2
  exit 1
}

write_text() {  # path mode content (atomic, one trailing newline)
  # umask 077 while the temp file exists: dictate.conf holds PASSWORD, so it must never be readable by others,
  # not even for the instant between creation and chmod. The final mode is set explicitly below.
  _old_mask=$(umask)
  umask 077
  _wt="$1.tmp.$$"                       # own name: sh has no `local`, and callers use _t for other things
  if ! printf '%s\n' "$3" > "$_wt" 2>/dev/null; then
    rm -f "$_wt" 2>/dev/null
    echo "ERROR $(wrote_error "$1")" >&2
    exit 1
  fi
  if [ -n "${DICTATE_UMASK_PROBE:-}" ]; then    # test hook: records the temp file's mode before any chmod
    ls -ld "$_wt" 2>/dev/null | cut -c1-10 > "$DICTATE_UMASK_PROBE" 2>/dev/null || true
  fi
  chmod "$2" "$_wt" 2>/dev/null || true
  if ! mv -f "$_wt" "$1" 2>/dev/null; then
    rm -f "$_wt" 2>/dev/null
    echo "ERROR $(wrote_error "$1")" >&2
    exit 1
  fi
  umask "$_old_mask"
  return 0
}

install_file() {  # src dst mode
  _wt="$2.tmp.$$"
  if ! cp "$1" "$_wt" 2>/dev/null; then rm -f "$_wt" 2>/dev/null; return 1; fi
  chmod "$3" "$_wt" 2>/dev/null || true
  if ! mv -f "$_wt" "$2" 2>/dev/null; then rm -f "$_wt" 2>/dev/null; return 1; fi
  return 0
}

jclean() { printf '%s' "$1" | tr -d '"\\' | tr -d '\000-\037'; }
jstr() { if [ -n "${1:-}" ]; then printf '"%s"' "$(jclean "$1")"; else printf null; fi; }
jbool() { if [ "$1" = 1 ]; then printf true; else printf false; fi; }

record_field() {  # key: a string value from the install record (version, app_url)
  [ -f "$RECORD" ] || return 0
  sed -n 's/.*"'"$1"'"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$RECORD" 2>/dev/null | head -n 1
}

record_version() {  # version of what is being installed; read from the source, never by running it
  if [ -f "$SRC/VERSION" ]; then sed -n '1p' "$SRC/VERSION" 2>/dev/null | tr -d ' '; return 0; fi
  _rv=$(sed -n "s/^__version__[[:space:]]*=[[:space:]]*['\"]\([^'\"]*\)['\"].*/\1/p" "$SRC/whisper-dictate" 2>/dev/null \
    | head -n 1)
  if [ -z "$_rv" ]; then
    _rv=$(sed -n "s/^VERSION[[:space:]]*=[[:space:]]*['\"]\([^'\"]*\)['\"].*/\1/p" "$SRC/whisper-dictate" 2>/dev/null \
      | head -n 1)
  fi
  printf '%s' "$_rv"
}

valid_app_url() {  # what the card's app address may look like (same shape the app validates)
  case "${1:-}" in
    http://*|https://*) ;;
    *) return 1 ;;
  esac
  case "$1" in *[!abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.:/-]*) return 1 ;; esac
  [ "${#1}" -ge 10 ] && [ "${#1}" -le 80 ]
}

CMD_SEEN=""   # "|+cmd|" when found, "|-cmd|" when not: one lookup per command per process (W10)
have_cmd() {  # command name or path -> 0 when it can run; remembered for the rest of this process
  case "$CMD_SEEN" in
    *"|+$1|"*) return 0 ;;
    *"|-$1|"*) return 1 ;;
  esac
  if command -v "$1" >/dev/null 2>&1; then CMD_SEEN="$CMD_SEEN|+$1|"; return 0; fi
  CMD_SEEN="$CMD_SEEN|-$1|"
  return 1
}

trim() {  # value -> _trim (spaces and tabs, no fork: this runs on every status poll)
  _trim=$1
  while :; do
    case "$_trim" in
      " "*) _trim=${_trim#?} ;;
      "	"*) _trim=${_trim#?} ;;
      *) break ;;
    esac
  done
  while :; do
    case "$_trim" in
      *" ") _trim=${_trim%?} ;;
      *"	") _trim=${_trim%?} ;;
      *) break ;;
    esac
  done
}

read_conf_value() {  # key -> CONF_VALUE; returns 1 when the config file itself is missing or unreadable
  # Plain KEY=value, one pair of quotes and whitespace around the value tolerated. Read-only by design (the
  # owner's config is never rewritten here) and fork-free: this runs on every status poll.
  CONF_VALUE=""
  [ -f "$CONF" ] && [ -r "$CONF" ] || return 1
  _l=""; _val=""
  while IFS= read -r _l || [ -n "$_l" ]; do
    case "$_l" in "$1"*) ;; *) continue ;; esac
    _rest=${_l#"$1"}
    trim "$_rest"
    case "$_trim" in =*) _val=${_trim#=} ;; *) continue ;; esac
    trim "$_val"; _val=$_trim
    case "$_val" in
      \"*\") _val=${_val#\"}; _val=${_val%\"} ;;
      \'*\') _val=${_val#\'}; _val=${_val%\'} ;;
    esac
    trim "$_val"; _val=$_trim
  done < "$CONF"
  CONF_VALUE=$_val
  return 0
}

read_translate_target() {  # -> TRANSLATE_TARGET; missing file, missing key or an unknown code all report en
  TRANSLATE_TARGET=$DEFAULT_TRANSLATE_TARGET
  if read_conf_value TRANSLATE_TARGET && [ -n "$CONF_VALUE" ]; then
    case " $TRANSLATE_TARGETS " in *" $CONF_VALUE "*) TRANSLATE_TARGET=$CONF_VALUE ;; esac
  fi
  return 0
}

read_app_url() {  # -> APP_URL_EFFECTIVE: the config file is the truth (it is what the running app posts to)
  # The install record is only a fallback for a missing/unreadable config, and nothing is published when neither
  # has an address — the card must never show an address the app does not use.
  if read_conf_value APP_URL; then
    APP_URL_EFFECTIVE=$CONF_VALUE
  else
    APP_URL_EFFECTIVE=$(record_field app_url)
  fi
}

existing_chord() {  # entry: its X-KDE-Shortcuts value, empty when there is none
  [ -f "$1" ] || return 0
  sed -n 's/^X-KDE-Shortcuts=\(.*\)$/\1/p' "$1" 2>/dev/null | head -n 1
}

existing_dictate_chord() {  # -> the installed dictate chord; the hidden dictate entry is the truth
  # An install from before the hidden dictate entry carried the chord on the visible entry (which launched the app
  # with no verb, so a pressed shortcut typed nothing). Reading the visible entry second lets an upgrade keep the
  # owner's chord once, right before that entry is rewritten without one.
  _edc=$(existing_chord "$DENTRY")
  if valid_chord "$_edc"; then printf '%s' "$_edc"; return 0; fi
  existing_chord "$ENTRY"
}

chord_or() {  # requested existing-chord default -> the first usable chord
  if valid_chord "${1:-}"; then printf '%s' "$1"; return 0; fi
  if valid_chord "${2:-}"; then printf '%s' "$2"; return 0; fi
  printf '%s' "$3"
}

# --- shortcuts ---
# modifiers from {Meta, Ctrl, Alt, Shift} (1-4, no duplicates) + exactly one final key
# ([A-Za-z0-9] or F1-F24), at most 40 characters. Anything else is refused before a file is written.
valid_chord() {
  _c=${1:-}
  [ -n "$_c" ] || return 1
  [ "${#_c}" -le 40 ] || return 1
  case "$_c" in *[!abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+]*) return 1 ;; esac
  _old_ifs=$IFS; IFS=+; set -- $_c; IFS=$_old_ifs          # positional params are local to a function
  [ $# -ge 2 ] && [ $# -le 5 ] || return 1
  _key=""; _mods=""
  for _part in "$@"; do
    [ -n "$_part" ] || return 1                             # "Meta++", "+A"
    case "$_part" in
      Meta|Ctrl|Alt|Shift)
        case " $_mods " in *" $_part "*) return 1 ;; esac   # "Meta+Meta+A"
        _mods="$_mods $_part" ;;
      *)
        [ -z "$_key" ] || return 1                          # two final keys
        if [ "${#_part}" = 1 ]; then
          case "$_part" in
            [abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789]) ;;
            *) return 1 ;;
          esac
        else
          case "$_part" in
            F[1-9]|F1[0-9]|F2[0-4]) ;;
            *) return 1 ;;
          esac
        fi
        _key=$_part ;;
    esac
  done
  [ -n "$_key" ] || return 1
  [ -n "$_mods" ] || return 1
  return 0
}

refresh_menu() {
  if ! have_cmd "$KDESYCO"; then
    note "kbuildsycoca6 not found: the entries are written, KDE reads them when it next refreshes the menu"
    return 0
  fi
  if "$KDESYCO" >/dev/null 2>&1; then note "kbuildsycoca6: menu cache refreshed"; else
    die "Couldn't register the shortcuts — kbuildsycoca6 failed. The entries are written."
  fi
}

# --- the three menu entries (fixed templates; chords are validated first) ---
entry_app() {  # the visible entry: opens/starts the tray app. No chord: KDE would run this Exec verbatim.
  printf '%s\n' \
    '[Desktop Entry]' \
    'Type=Application' \
    'Name=Whisper Dictate' \
    'Comment=Dictate anywhere on this desktop — press a shortcut, speak, the text is typed where you are.' \
    "Exec=\"$BIN\"" \
    'Icon=audio-input-microphone' \
    'Terminal=false' \
    'Categories=Utility;AudioVideo;' \
    'StartupWMClass=whisper-dictate' \
    'Actions=Settings;'
  printf '\n'
  printf '%s\n' '[Desktop Action Settings]' 'Name=Settings…' "Exec=\"$BIN\" --settings"
}

entry_dictate() {  # chord (hidden: KDE needs its own entry per chord, and pressing it must start a take)
  printf '%s\n' \
    '[Desktop Entry]' \
    'Type=Application' \
    'Name=Whisper Dictate — Dictate' \
    'Comment=Start or stop dictation and type the text where you are' \
    "Exec=\"$BIN\" --toggle" \
    'Icon=audio-input-microphone' \
    'Terminal=false' \
    'NoDisplay=true' \
    'StartupWMClass=whisper-dictate'
  if [ -n "${1:-}" ]; then printf 'X-KDE-Shortcuts=%s\n' "$1"; fi
}

entry_translate() {  # chord (hidden entry: KDE needs its own entry for the second chord)
  printf '%s\n' \
    '[Desktop Entry]' \
    'Type=Application' \
    'Name=Whisper Dictate — Translate' \
    'Comment=Dictate and type the translated text' \
    "Exec=\"$BIN\" --translate" \
    'Icon=audio-input-microphone' \
    'Terminal=false' \
    'NoDisplay=true' \
    'StartupWMClass=whisper-dictate'
  if [ -n "${1:-}" ]; then printf 'X-KDE-Shortcuts=%s\n' "$1"; fi
}

entry_autostart() {
  printf '%s\n' \
    '[Desktop Entry]' \
    'Type=Application' \
    'Name=Whisper Dictate' \
    "Exec=\"$BIN\"" \
    'Icon=audio-input-microphone' \
    'Terminal=false' \
    'StartupWMClass=whisper-dictate' \
    'X-GNOME-Autostart-enabled=true'
}

# --- running ---
cmd_is_app() {  # "cmd args..." -> 0 only for the installed app itself (never a process that merely mentions it)
  case "$1" in
    "$BIN"|"$BIN "*|*"python3 $BIN"|*"python3 $BIN "*|*"python $BIN"|*"python $BIN "*|*"/sh $BIN"|*"/sh $BIN "*|*"/dash $BIN"*|*"/bash $BIN"*) return 0 ;;
  esac
  return 1
}

pid_is_app() {  # pid -> read its own command line, so a stale or recycled pid is never treated as the app
  _pc=$(ps -o command= -p "${1:-0}" 2>/dev/null) || return 1
  cmd_is_app "$_pc"
}

running_pid() {  # echoes the app's pid; the pidfiles are the primary source, the process table the last resort
  # The GTK app writes $XDG_RUNTIME_DIR/whisper-asr/dictate.pid itself; our own $PIDF covers a started instance.
  # Both are validated against the process command line before anything is signalled.
  for _pf in "$PIDF" "${XDG_RUNTIME_DIR:-}/whisper-asr/dictate.pid"; do
    [ -n "$_pf" ] || continue
    [ -f "$_pf" ] || continue
    _p=$(cat "$_pf" 2>/dev/null)
    case "$_p" in ''|*[!0-9]*) continue ;; esac
    if kill -0 "$_p" 2>/dev/null && pid_is_app "$_p"; then printf '%s' "$_p"; return 0; fi
  done
  # Strict fallback: only the exact installed binary (optionally under a python/sh interpreter). A `vim`, `less`,
  # `grep` or `sleep` whose arguments merely mention the path is not the app and is never touched.
  _found=""
  while IFS= read -r _pl; do
    _pl=${_pl#"${_pl%%[! ]*}"}          # ps pads the pid column
    _pp=${_pl%% *}
    case "$_pp" in ''|*[!0-9]*) continue ;; esac
    [ "$_pp" = "$$" ] && continue
    if cmd_is_app "${_pl#* }"; then _found=$_pp; break; fi
  done <<EOF
$(ps -eo pid=,args= 2>/dev/null)
EOF
  [ -n "$_found" ] || return 1
  printf '%s' "$_found"
}

# --- steps ---
write_record() {
  ensure_dir "$STATE"
  _v=$(record_version)
  # The record remembers the address the app will actually use: an existing config wins over this request, so a
  # second `enable` from a different Host never makes the record disagree with dictate.conf.
  _u=$APP_URL
  if read_conf_value APP_URL && [ -n "$CONF_VALUE" ]; then _u=$CONF_VALUE; fi
  write_text "$RECORD" 0644 "{\"version\": $(jstr "$_v"), \"app_url\": $(jstr "$_u"), \"installed_at\": \"$(date -u +%Y-%m-%dT%H:%M:%SZ)\"}"
}

step_app() {
  if [ "$MODE" = uninstall ]; then
    if ! rm -f "$BIN" "$BIN_DIR/dictate.sh" 2>/dev/null; then
      die "Couldn't remove $(pretty "$BIN") — the folder is read-only. Nothing else was changed."
    fi
    if ! rm -rf "$SHARE" 2>/dev/null; then
      die "Couldn't remove $(pretty "$SHARE") — the folder is read-only. Nothing else was changed."
    fi
    note "removed the app"
    return 0
  fi
  if [ ! -f "$SRC/whisper-dictate" ]; then
    die "Couldn't install Whisper Dictate — $SRC/whisper-dictate is missing from this checkout."
  fi
  ensure_dir "$BIN_DIR"
  ensure_dir "$SHARE"
  install_file "$SRC/whisper-dictate" "$BIN" 0755 \
    || die "Couldn't write $(pretty "$BIN") — the folder is read-only. Nothing else was changed."
  if [ -f "$SRC/dictate.sh" ]; then          # the app's no-display fallback looks next to itself first
    install_file "$SRC/dictate.sh" "$BIN_DIR/dictate.sh" 0755 \
      || die "Couldn't write $(pretty "$BIN_DIR/dictate.sh") — the folder is read-only. Nothing else was changed."
  fi
  if [ -f "$SRC/dictate_core.py" ]; then
    install_file "$SRC/dictate_core.py" "$SHARE/dictate_core.py" 0644 \
      || die "Couldn't write $(pretty "$SHARE/dictate_core.py") — the folder is read-only. Nothing else was changed."
  fi
  if [ -d "$SRC/icons" ]; then
    ensure_dir "$SHARE/icons"
    for _f in "$SRC"/icons/*; do
      [ -f "$_f" ] || continue
      install_file "$_f" "$SHARE/icons/${_f##*/}" 0644 \
        || die "Couldn't write $(pretty "$SHARE/icons/${_f##*/}") — the folder is read-only. Nothing else was changed."
    done
  fi
  write_record
  note "installed $(pretty "$BIN")"
}

step_menu_entry() {
  if [ "$MODE" = uninstall ]; then
    if ! rm -f "$ENTRY" "$DENTRY" "$TENTRY" 2>/dev/null; then
      die "Couldn't remove the menu entries in $(pretty "$APPS") — the folder is read-only. Nothing else was changed."
    fi
    note "removed $(pretty "$ENTRY"), $(pretty "$DENTRY") and $(pretty "$TENTRY")"
    return 0
  fi
  ensure_dir "$APPS"
  # Read the installed chords BEFORE the visible entry is rewritten: a pre-fix install kept the dictate chord there.
  _mcd=$(chord_or "$CHORD_D" "$(existing_dictate_chord)" "$DEFAULT_D")
  _mct=$(chord_or "$CHORD_T" "$(existing_chord "$TENTRY")" "$DEFAULT_T")
  write_text "$ENTRY" 0644 "$(entry_app)"
  write_text "$DENTRY" 0644 "$(entry_dictate "$_mcd")"
  write_text "$TENTRY" 0644 "$(entry_translate "$_mct")"
  note "wrote $(pretty "$ENTRY"), $(pretty "$DENTRY") and $(pretty "$TENTRY")"
}

step_shortcuts() {
  case "$MODE" in
    enable|set_shortcuts)
      _cd=$CHORD_D
      _ct=$CHORD_T
      if [ "$MODE" = enable ]; then                       # re-enable keeps whatever is installed
        [ -n "$_cd" ] || _cd=$(existing_dictate_chord)
        [ -n "$_ct" ] || _ct=$(existing_chord "$TENTRY")
        [ -n "$_cd" ] || _cd=$DEFAULT_D
        [ -n "$_ct" ] || _ct=$DEFAULT_T
      fi
      valid_chord "$_cd" || die "invalid shortcut: $_cd"
      valid_chord "$_ct" || die "invalid shortcut: $_ct"
      ensure_dir "$APPS"
      write_text "$ENTRY" 0644 "$(entry_app)"            # the visible entry never carries a chord
      write_text "$DENTRY" 0644 "$(entry_dictate "$_cd")"
      write_text "$TENTRY" 0644 "$(entry_translate "$_ct")"
      refresh_menu
      note "shortcuts: $_cd · $_ct" ;;
    turn_off)
      ensure_dir "$APPS"
      write_text "$ENTRY" 0644 "$(entry_app)"             # the app and its menu entry stay installed
      if ! rm -f "$DENTRY" "$TENTRY" 2>/dev/null; then
        die "Couldn't remove $(pretty "$DENTRY") or $(pretty "$TENTRY") — the folder is read-only. Nothing else was changed."
      fi
      refresh_menu
      note "chords cleared; the hidden dictate and translate entries were removed" ;;
    uninstall)
      if ! (rm -f "$ENTRY" "$DENTRY" "$TENTRY") 2>/dev/null; then
        die "Couldn't remove the menu entries in $(pretty "$APPS") — the folder is read-only."
      fi
      refresh_menu
      note "no shortcut registration left" ;;
    *)
      die "wrong step: shortcuts is not part of $MODE" ;;
  esac
}

step_autostart() {
  case "$MODE" in
    enable|set_autostart)
      if [ "$WANT_AUTOSTART" = 1 ]; then
        ensure_dir "${AUTOSTART%/*}"
        write_text "$AUTOSTART" 0644 "$(entry_autostart)"
        note "autostart on: $(pretty "$AUTOSTART")"
      elif ! rm -f "$AUTOSTART" 2>/dev/null; then
        die "Couldn't remove $(pretty "$AUTOSTART") — the folder is read-only. Nothing else was changed."
      else
        note "autostart off"
      fi ;;
    turn_off|uninstall)
      if ! rm -f "$AUTOSTART" 2>/dev/null; then
        die "Couldn't remove $(pretty "$AUTOSTART") — the folder is read-only. Nothing else was changed."
      fi
      note "autostart removed" ;;
    *)
      die "wrong step: autostart is not part of $MODE" ;;
  esac
}

start_app() {
  if [ ! -x "$BIN" ]; then
    die "Couldn't start Whisper Dictate — $(pretty "$BIN") is not installed."
  fi
  _p=$(running_pid)
  if [ -n "$_p" ]; then note "already running (pid $_p)"; return 0; fi
  ensure_dir "$STATE"
  _args=""
  if [ "$1" = settings ]; then _args="--settings"; fi
  # Detached: its own session, no terminal; DISPLAY / WAYLAND_DISPLAY / XDG_RUNTIME_DIR are inherited so the
  # XWayland pill and the app's tray land in this session.
  if have_cmd setsid; then
    setsid "$BIN" $_args >>"$LOGF" 2>&1 </dev/null &
  else
    "$BIN" $_args >>"$LOGF" 2>&1 </dev/null &
  fi
  _pid=$!
  echo "$_pid" > "$PIDF" 2>/dev/null || true
  sleep 0.4
  if ! kill -0 "$_pid" 2>/dev/null && [ -z "$(running_pid)" ]; then
    # A headless host (no display the app can use) is not an install failure: it starts with the session.
    echo "note: the app exited immediately (no display?) — it will start with the session" >> "$LOGF"
    note "no window yet (no display attached); it will start with the session"
    rm -f "$PIDF" 2>/dev/null || true
    return 0
  fi
  note "started (pid $_pid)"
}

step_start() { start_app ""; }

kde_settings_cmd() {  # the KDE shortcut editor, if this machine has one (test hook: DICTATE_KDE_SETTINGS)
  if [ -n "${DICTATE_KDE_SETTINGS+set}" ]; then printf '%s' "$DICTATE_KDE_SETTINGS"; return 0; fi
  for _c in systemsettings kcmshell6 systemsettings5; do
    if have_cmd "$_c"; then printf '%s' "$_c"; return 0; fi
  done
  return 0
}

step_open() {  # the card's manual fallback: KDE's own shortcut editor, never waited for
  _kde=$(kde_settings_cmd)
  if [ -z "$_kde" ]; then
    die "Couldn't open the shortcut settings — systemsettings isn't installed."
  fi
  # Detached: its own session, output discarded, and the step returns as soon as it is spawned (a settings
  # window stays open until the owner closes it). DISPLAY / WAYLAND_DISPLAY / XDG_RUNTIME_DIR are inherited.
  if have_cmd setsid; then
    setsid "$_kde" kcm_keys >/dev/null 2>&1 </dev/null &
  else
    "$_kde" kcm_keys >/dev/null 2>&1 </dev/null &
  fi
  note "opened the keyboard shortcut settings ($_kde kcm_keys)"
}

step_stop() {
  _p=$(running_pid)
  if [ -z "$_p" ]; then note "not running"; rm -f "$PIDF" 2>/dev/null || true; return 0; fi
  kill -TERM "$_p" 2>/dev/null || true
  _i=0
  while [ "$_i" -lt 20 ] && kill -0 "$_p" 2>/dev/null; do _i=$((_i + 1)); sleep 0.25; done
  if kill -0 "$_p" 2>/dev/null; then
    kill -KILL "$_p" 2>/dev/null || true
    sleep 0.2
  fi
  if kill -0 "$_p" 2>/dev/null; then die "Couldn't stop Whisper Dictate — pid $_p is still running."; fi
  rm -f "$PIDF" 2>/dev/null || true
  note "stopped (pid $_p)"
}

step_settings() {
  if [ "$REMOVE_SETTINGS" = 1 ]; then
    if ! rm -f "$CONF" 2>/dev/null; then
      die "Couldn't remove $(pretty "$CONF") — the folder is read-only. Nothing else was changed."
    fi
    if ! rm -rf "$STATE" 2>/dev/null; then
      die "Couldn't remove $(pretty "$STATE") — the folder is read-only. Nothing else was changed."
    fi
    note "settings removed"
  else
    if [ -f "$CONF" ]; then
      note "settings kept ($(pretty "$CONF"))"
    else
      note "no settings to keep (there was no config)"
    fi
  fi
}

step_open_app() {  # dictate_open: the card's Open app button, with its own honest error
  if [ ! -x "$BIN" ]; then
    die "Whisper Dictate isn't installed — use Enable dictation first."
  fi
  start_app settings
}

seed_config() {  # only when there is no config yet: never overwrite PASSWORD / MODEL / LANGUAGE / MAX_SECONDS
  if [ -f "$CONF" ]; then
    chmod 600 "$CONF" 2>/dev/null || true
    _keep=""
    if read_conf_value APP_URL && [ -n "$CONF_VALUE" ]; then
      _keep=" — the app keeps posting to $CONF_VALUE"
      if [ -n "$APP_URL" ] && [ "$APP_URL" != "$CONF_VALUE" ]; then
        _keep="$_keep (the request asked for $APP_URL; the address in the config is kept)"
      fi
    fi
    note "kept the existing $(pretty "$CONF")${_keep} (mode 0600)"
    return 0
  fi
  [ -f "$CONF_EXAMPLE" ] || die "Couldn't seed $(pretty "$CONF") — $CONF_EXAMPLE is missing."
  ensure_dir "${CONF%/*}"
  _body=$(cat "$CONF_EXAMPLE")
  if [ -n "$APP_URL" ]; then
    _body=$(printf '%s\n' "$_body" | sed "s|^APP_URL=.*|APP_URL=$APP_URL|")
  fi
  write_text "$CONF" 0600 "$_body"
  note "seeded $(pretty "$CONF") (mode 0600)"
}

# --- status (run/helper/dictate.json) ---
status_json() {
  _inst=0
  if [ -x "$BIN" ] && [ -f "$ENTRY" ]; then _inst=1; fi
  _run=0
  if [ -n "$(running_pid)" ]; then _run=1; fi
  _auto=0
  if [ -f "$AUTOSTART" ]; then _auto=1; fi
  _kde=0
  if have_cmd "$KDESYCO"; then _kde=1; fi
  _kdeset=0
  if [ -n "$(kde_settings_cmd)" ]; then _kdeset=1; fi
  _ver=$(record_field version)
  [ "$_inst" = 1 ] || _ver=""          # a kept install record is not a claim that the app is installed
  read_translate_target                # read-only: the second dictate key's target language
  read_app_url                         # config truth: the address the running app actually posts to
  printf '{"installed": %s, "version": %s, "running": %s, "autostart": %s, "shortcuts": {"dictate": %s, "translate": %s}, "kde_ok": %s, "app_url": %s, "detected_at": "%s", "translate_target": "%s", "kde_settings": %s}\n' \
    "$(jbool $_inst)" "$(jstr "$_ver")" "$(jbool $_run)" "$(jbool $_auto)" \
    "$(jstr "$(existing_chord "$DENTRY")")" "$(jstr "$(existing_chord "$TENTRY")")" "$(jbool $_kde)" \
    "$(jstr "$APP_URL_EFFECTIVE")" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$TRANSLATE_TARGET" "$(jbool $_kdeset)"
}

# An address the app derived from its own Host header must look like one before it reaches the config.
if [ -n "$APP_URL" ] && ! valid_app_url "$APP_URL"; then
  echo "ignoring an invalid app_url from the request" >&2
  APP_URL=""
fi

case "${1:-}" in
  step)
    MODE=${2:-}; STEP=${3:-}
    case "$MODE" in enable|turn_off|uninstall|set_shortcuts|set_autostart|open|open_settings) ;;
      *) echo "unknown mode: $MODE" >&2; exit 2 ;; esac
    case "$STEP" in
      app) step_app ;;
      menu_entry) step_menu_entry ;;
      shortcuts) step_shortcuts ;;
      autostart) step_autostart ;;
      start) step_start ;;
      open_app) step_open_app ;;
      stop) step_stop ;;
      settings) step_settings ;;
      open) step_open ;;
      *) echo "unknown step: $STEP" >&2; exit 2 ;;
    esac
    if [ "$MODE" = enable ] && [ "$STEP" = app ]; then seed_config; fi ;;
  status) status_json ;;
  start) if [ "${2:-}" = --settings ]; then start_app settings; else start_app ""; fi ;;
  stop) step_stop ;;
  layout)
    printf '%s\n' "bin=$BIN" "share=$SHARE" "entry=$ENTRY" "dictate_entry=$DENTRY" "translate_entry=$TENTRY" \
      "autostart=$AUTOSTART" "config=$CONF" "state=$STATE" "source=$SRC" "kbuildsycoca6=$KDESYCO" ;;
  *)
    echo "usage: $0 step <mode> <step> | status | start [--settings] | stop | layout" >&2; exit 2 ;;
esac
