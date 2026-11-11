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
# Steps: packages permission app menu_entry shortcuts autostart start | stop | permission shortcuts | autostart |
# settings | open | open_settings (packages runs first, only for enable: the app needs its runtime components to
# start; permission follows it: Hold to talk needs the input group).
# Shortcut mode (design #48 stage C2): `toggle` is the default — KDE owns the two chords on the hidden entries.
# `hold` means the app's own /dev/input listener owns them instead: the hidden entries are written with no
# X-KDE-Shortcuts and KGlobalAccel lets go of the live grabs (clear_shortcuts, no sign-out). The mode and the
# chords live in ~/.local/state/whisper-asr/shortcuts.json (0600), written here only, never in dictate.conf: the
# web card runs in the container and cannot write host config, and a shell rewrite of the 0600 config (it holds
# PASSWORD) is risk with no gain. Hold is clamped twice: by keyboard access (hold_available: this user is in the
# `input` group and at least one /dev/input/event* opens and is a keyboard by the listener's own
# KEY_A/KEY_Z/KEY_ENTER rule), and by KGlobalAccel actually letting go — the live grabs are released and CONFIRMED
# before `hold` is written, because a chord owned by both KDE's `--toggle` and the listener would start two takes.
# When either clamp refuses, the install still succeeds as toggle and records what was asked (requested: hold), so
# the next Enable after a sign-in retries hold.
# Every step is idempotent and nothing already installed is rolled back when a step fails: the helper marks
# that step failed, leaves the later ones pending and shows the path in the action's error. Retry re-runs
# the whole action.
# The shortcuts are registered by writing X-KDE-Shortcuts into the .desktop entries and running
# kbuildsycoca6 (the mechanism the owner verified). That gives KDE the *default* for an entry, but a running
# KGlobalAccel keeps the keys it already holds — so a changed chord kept firing the old one until the session
# restarted (owner, 2026-10-27). The pair is therefore also pushed through KGlobalAccel's own D-Bus API
# (setShortcut, SetPresent|NoAutoloading: live grab + ~/.config/kglobalshortcutsrc) right after kbuildsycoca6;
# that part is best effort and only ever logs a note.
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
# stub it in tests, never run the real one against a throwaway HOME; DICTATE_DBUS_SEND (default dbus-send),
# DICTATE_KWRITECONFIG (default kwriteconfig6) and DICTATE_KREADCONFIG (default kreadconfig6) are the
# KGlobalAccel rebind's tools — always stub all three in tests, or a test would rewrite the owner's live
# shortcuts; DICTATE_KDE_SETTLE_SEC (test: wall-clock seconds a rebind keeps re-sending a chord while KGlobalAccel
# has not re-read a just-created entry, default 10); DICTATE_UMASK_PROBE=<path> (test)
# records the mode of each temp file while it is being written; DICTATE_PKG (package manager),
# DICTATE_PYTHON (the interpreter that must import gi/Gtk), DICTATE_PKEXEC (the graphical elevator) and
# DICTATE_PKG_DRY_RUN=1 (print the install command instead of running it) are the system-packages step's hooks —
# tests always stub the package manager and never run a real one. DICTATE_PKG and DICTATE_PKEXEC must each be a
# single word (no arguments in the value): the elevator is word-split when the install command is built (S6).
# The shortcut mode (design #48 C2) has its own hooks: DICTATE_SHORTCUT_MODE=hold|toggle is what the request asked
# for (empty = keep what shortcuts.json remembers, else toggle), DICTATE_INPUT_DIR is the folder with the event*
# devices (default /dev/input; a test never opens the owner's keyboards), DICTATE_USERMOD is the usermod the
# permission step runs (default: PATH, then /usr/sbin) and DICTATE_LISTENER_STOP_WAIT_SEC bounds the wait for the
# app to stop its listener before KDE takes the chords back (default 6). Tests stub `id` as well, so group
# membership is never this machine's.
# Starting the app also has hooks: DICTATE_LOGINCTL (the loginctl to ask — an empty value disables discovery) and
# DICTATE_X11_SOCKETS (the folder holding the X server sockets, default /tmp/.X11-unix; a socket is only used when
# this user owns it and something answers on it — DICTATE_PYTHON connects to it, xdotool is the fallback). Tests
# stub both; no test ever opens a display.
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
EENTRY="$APPS/whisper-dictate-edit.desktop"                # hidden (Press mode): the edit chord -> --edit
AENTRY="$APPS/whisper-dictate-assistant.desktop"           # hidden (Press mode): the assistant chord -> --assistant
AUTOSTART="$CONF_HOME/autostart/whisper-dictate.desktop"
CONF="$CONF_HOME/whisper-asr/dictate.conf"
CONF_EXAMPLE="$SRC/dictate.conf.example"
STATE="$STATE_HOME/whisper-asr"
RECORD="$STATE/installed.json"
PIDF="$STATE/dictate.pid"
LOGF="$STATE/dictate.log"
SHORTCUTS="$STATE/shortcuts.json"            # the mode + chords (design #48 C2): written here, read by the app
LISTENER="$STATE/listener.json"              # the app's key listener health (written by the app, read here)
INPUT_DIR="${DICTATE_INPUT_DIR:-/dev/input}" # test hook: where the event* devices are
KDESYCO="${DICTATE_KBUILDSYCOCA:-kbuildsycoca6}"
PYTHON="${DICTATE_PYTHON:-python3}"          # test hook: the interpreter that must import gi/Gtk (a stub in tests)
PKGCMD="${DICTATE_PKG:-}"                    # test hook: the package manager to use. ONE word (a name or a path):
                                             # the install command is word-split, so "apt-get -y" would silently
                                             # become two separate arguments (S6)
PKG_DRY_RUN="${DICTATE_PKG_DRY_RUN:-0}"      # test hook: 1 -> print the install command, run nothing

CHORD_D=${DICTATE_CHORD_DICTATE:-}
CHORD_T=${DICTATE_CHORD_TRANSLATE:-}
# A chord that was *sent* is validated as given, even an empty one (an explicit `"dictate": ""` must be refused,
# not quietly replaced by the installed chord). `${VAR+set}` is how `sh` tells "empty" from "not there".
if [ -n "${DICTATE_CHORD_DICTATE+set}" ]; then CHORD_D_SET=1; else CHORD_D_SET=0; fi
if [ -n "${DICTATE_CHORD_TRANSLATE+set}" ]; then CHORD_T_SET=1; else CHORD_T_SET=0; fi
APP_URL=${DICTATE_APP_URL:-}
WANT_AUTOSTART=${DICTATE_AUTOSTART:-1}
REMOVE_SETTINGS=${DICTATE_REMOVE_SETTINGS:-0}
DEFAULT_D="Meta+Alt+D"
DEFAULT_T="Meta+Alt+T"
DEFAULT_E="Meta+Alt+E"                       # P8.1 items 3/4: Press-mode entries the app's --register-keys also writes
DEFAULT_A="Meta+Alt+A"
# Design #48 C2: toggle is the default; hold is the app's own key listener. `requested` remembers what the owner
# asked for even when the session had to fall back (the input group only applies to a new login), so the next
# Enable after signing in gets hold without the owner setting it again.
DEFAULT_SHORTCUT_MODE=toggle
# How long a switch back to KDE waits for the app to stop its listener first (its own tick is 2 s). Bounded: the
# step must never sit in a wait loop. DICTATE_LISTENER_STOP_WAIT_SEC is a test hook.
LISTENER_STOP_WAIT_SEC=${DICTATE_LISTENER_STOP_WAIT_SEC:-6}
# Owner decision 2026-10-27 (A): the dictate and translate chords must differ. KDE keeps one grab per chord and
# silently drops the second registration, so an identical pair leaves one key dead with no error anywhere. The
# app answers this sentence as a 422 (app/src/whisper_app/host.py CHORD_CLASH) — keep the two copies identical.
CHORD_CLASH="That combination is already used by Dictate/Translate — choose another."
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
  if chord_grammar_ok "$_edc"; then printf '%s' "$_edc"; return 0; fi
  existing_chord "$ENTRY"
}

chord_or() {  # requested existing-chord default -> the first usable chord
  if valid_chord "${1:-}"; then printf '%s' "$1"; return 0; fi
  if valid_chord "${2:-}"; then printf '%s' "$2"; return 0; fi
  printf '%s' "$3"
}

# --- the shortcut mode + its state file (design #48 C2) ------------------------------------------------
# shortcuts.json is the one place the mode and the chords live; the app re-reads it every 2 s (its listener is
# started/stopped from it), so the file — not the request — is the truth once a step has written it.
state_field() {  # key -> its string value in shortcuts.json ("" when the file is absent, odd or has no such key)
  # One line, written below from a fixed template; a broken/truncated file must read as "nothing" (toggle), never
  # take a chord away from KDE with nothing in its place.
  [ -f "$SHORTCUTS" ] || return 0
  sed -n 's/.*"'"$1"'"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$SHORTCUTS" 2>/dev/null | head -n 1
}

published_chord() {  # entry stored-chord -> the chord in force: the entry's when valid, else the stored one (hold)
  # In hold mode the hidden entries deliberately carry no X-KDE-Shortcuts (the app's listener owns the keys), so
  # reading the entry alone publishes null for a chord that IS in force — the card then says "Not set" and a save
  # can never confirm. shortcuts.json is the only record of the pair in that mode (it is rewritten on every edit).
  # In Press mode the entries stay the truth: no chord on them means no key starts dictation, even though the file
  # still remembers the pair that turn_off took away. The stored chord is read from the file as JSON by
  # read_stored_shortcuts — never with state_field, whose greedy sed answers the single key once `single_keys`
  # sorts after `chords` (see read_stored_shortcuts).
  _pc=$(existing_chord "$1")
  if chord_grammar_ok "$_pc"; then printf '%s' "$_pc"; return 0; fi
  if [ "$(state_field mode)" = hold ]; then
    _pc=${2:-}
    if chord_grammar_ok "$_pc"; then printf '%s' "$_pc"; return 0; fi
  fi
  return 0                             # neither: jstr() publishes null
}

stored_extra_chord() {  # edit|assistant -> that action's chord in shortcuts.json ("" when absent, unreadable or not a chord)
  [ -f "$SHORTCUTS" ] || return 0
  _sec=$(python3 -I - "$SHORTCUTS" "$1" 2>/dev/null <<'PYEOF'
import json, sys

try:
    with open(sys.argv[1], encoding="utf-8") as f:
        data = json.load(f)
except (OSError, ValueError):
    data = None
group = data.get("chords") if isinstance(data, dict) else None
value = group.get(sys.argv[2]) if isinstance(group, dict) else None
sys.stdout.write(value.strip() if isinstance(value, str) and "\n" not in value else "")
PYEOF
)
  chord_grammar_ok "$_sec" && printf '%s' "$_sec"
  return 0
}

extra_chord() {  # edit|assistant entry default -> the chord in force, like Dictate's (owner, 11 Nov): the console's
  # request, else the entry's (KDE's editor), else the stored one, else the default
  case "$1" in edit) _xr=${DICTATE_CHORD_EDIT:-} ;; assistant) _xr=${DICTATE_CHORD_ASSISTANT:-} ;; *) _xr="" ;; esac
  _xc=$(chord_or "$_xr" "$(chord_or "$(existing_chord "$2")" "$(stored_extra_chord "$1")" "$3")" "$3")
  printf '%s' "$_xc"
}

# The app's own single keys and the chords it stores (L12 / #59). Both are nested objects of shortcuts.json, and
# neither may be read with `state_field`: that sed is greedy (the last match on the line wins) and the app writes
# the file with `json.dumps(..., sort_keys=True)`, which puts `single_keys` AFTER `chords` — so `state_field dictate`
# answers `RightCtrl` where the chord is meant (and the reverse before an unsorted write lands).
STORED_CHORD_D=""; STORED_CHORD_T=""; STORED_KEY_D=""; STORED_KEY_T=""
read_stored_shortcuts() {  # shortcuts.json's own chords + single keys -> STORED_* ("" when absent or unreadable)
  # One JSON read for all four values (`python3 -I -`, the convention merge_state_extras follows; never $PYTHON,
  # which is the GTK interpreter hook). A broken/truncated file reads as "nothing", exactly like state_field.
  # python3 is not an extra dependency: the app this installer installs is Python/GTK, and merge_state_extras
  # already needs it for every write.
  # The output is accepted only when it is EXACTLY the marker line, the four values and the end marker (QA, 31
  # Oct: a broken interpreter printed "not json at all" and it was published as a chord). Anything else falls back
  # to the pre-change read, and every value is then checked against the grammar it belongs to, so junk can never
  # reach the card.
  _rss_raw=$(python3 -I - "$SHORTCUTS" 2>/dev/null <<'PYEOF'
import json, sys

try:
    with open(sys.argv[1], encoding="utf-8") as f:
        data = json.load(f)
except (OSError, ValueError):
    data = None
if not isinstance(data, dict):
    data = {}
out = []
for name in ("chords", "single_keys"):
    group = data.get(name)
    for action in ("dictate", "translate"):
        value = group.get(action) if isinstance(group, dict) else None
        out.append(value.strip() if isinstance(value, str) else "")
sys.stdout.write("V1\n" + "\n".join(out) + "\nEND\n")
PYEOF
)
  STORED_CHORD_D=""; STORED_CHORD_T=""; STORED_KEY_D=""; STORED_KEY_T=""
  _rss_n=0; _rss_ok=0
  while IFS= read -r _rss_line; do
    _rss_n=$((_rss_n + 1))
    case "$_rss_n" in
      1) [ "$_rss_line" = "V1" ] || _rss_n=99 ;;      # not our output: every later line lands in the default
      2) STORED_CHORD_D=$_rss_line ;; 3) STORED_CHORD_T=$_rss_line ;;
      4) STORED_KEY_D=$_rss_line ;; 5) STORED_KEY_T=$_rss_line ;;
      6) [ "$_rss_line" = "END" ] && _rss_ok=1 ;;
      *) _rss_ok=0 ;;                                # a seventh line is not our output either
    esac
  done <<EOF
$_rss_raw
EOF
  if [ "$_rss_ok" != 1 ]; then
    # The pre-change read: the entries first (the caller's own), then state_field for the pair. A greedy sed cannot
    # see which object a `dictate` belongs to, so it is wrong once `single_keys` sorts after `chords` — but it is
    # the best a host with a broken python3 has, and it never invents a value.
    STORED_CHORD_D=$(state_field dictate); STORED_CHORD_T=$(state_field translate)
    STORED_KEY_D=""; STORED_KEY_T=""
  fi
  # Only a value this installer could have written may be published: a chord for the pair, one of the Linux single
  # keys (the file's own equivalent of the grammar) for `single_keys`. Anything else is dropped, so the caller falls
  # back to the entries and the card can never post junk back.
  chord_grammar_ok "$STORED_CHORD_D" || STORED_CHORD_D=""
  chord_grammar_ok "$STORED_CHORD_T" || STORED_CHORD_T=""
  STORED_KEY_D=$(single_key_canon "$STORED_KEY_D")
  STORED_KEY_T=$(single_key_canon "$STORED_KEY_T")
}

single_key_canon() {  # a stored single-key spelling -> the canonical key, or "" when Linux cannot hear it alone
  # Mirrors dictate_core.SINGLE_KEYS (Right Ctrl, Right Alt, Right Super): case and surrounding spaces are
  # tolerated (" rightctrl "). `Fn` never reaches Linux — this keyboard's firmware handles it — so it is not a
  # single key here, and anything else is ignored (the chord stands).
  trim "${1:-}"
  _skc=$(printf '%s' "$_trim" | tr 'A-Z' 'a-z')
  case "$_skc" in
    rightctrl) printf 'RightCtrl' ;;
    rightalt) printf 'RightAlt' ;;
    rightmeta) printf 'RightMeta' ;;
  esac
  return 0
}

requested_mode() {  # -> REQUESTED_MODE: the request, else what the file remembers, else the mode in force
  # This is the *intent* (`requested` in the file records it): an Enable honours it so a fallback is retried after
  # signing in. Whether a particular step may use it is `desired_mode`'s decision.
  REQUESTED_MODE=""
  case "${DICTATE_SHORTCUT_MODE:-}" in
    hold|toggle) REQUESTED_MODE=$DICTATE_SHORTCUT_MODE ;;
    "") ;;
    *) echo "ignoring an invalid shortcut mode from the request" >&2 ;;
  esac
  if [ -z "$REQUESTED_MODE" ]; then
    _rm=$(state_field requested)
    case "$_rm" in hold|toggle) REQUESTED_MODE=$_rm ;; esac
  fi
  if [ -z "$REQUESTED_MODE" ]; then
    _rm=$(state_field mode)                 # a file from before `requested` existed: its mode is the intent
    case "$_rm" in hold|toggle) REQUESTED_MODE=$_rm ;; esac
  fi
  [ -n "$REQUESTED_MODE" ] || REQUESTED_MODE=$DEFAULT_SHORTCUT_MODE
}

desired_mode() {  # -> REQUESTED_MODE: what this operation may actually install
  requested_mode
  if [ "${MODE:-}" = set_shortcuts ] && [ -z "${DICTATE_SHORTCUT_MODE:-}" ]; then
    # A chord edit is not a mode choice (owner-visible: changing the shortcut must not move the ownership of the
    # key). Keep the mode that is in force — not `requested`, which would silently switch a fallback install (or one
    # whose sign-out never happened) to hold behind the owner's back.
    _dm=$(state_field mode)
    case "$_dm" in hold|toggle) REQUESTED_MODE=$_dm ;; esac
  fi
}

input_devices_readable() {  # 0 when at least one event device opens and is a keyboard
  # The same heuristic the listener uses (`dictate_evdev`: KEY_A, KEY_Z and KEY_ENTER in EVIOCGBIT(EV_KEY)), so a
  # mouse-only grant does not report "keyboard access" — but done in ONE $PYTHON call for the folder (a POSIX
  # shell cannot call an ioctl, and one process per device would make every 5 s status poll expensive).
  # A device whose bits cannot be read (a plain file, an odd node) counts when it opens: the listener decides.
  _idn=$("$PYTHON" - "$INPUT_DIR" <<'PYEOF' 2>/dev/null
import array, fcntl, glob, os, sys

KEY_A, KEY_Z, KEY_ENTER = 30, 44, 28
SIZE = (0x2ff + 8) // 8                              # the key bitmap EVIOCGBIT(EV_KEY) fills
REQ = (2 << 30) | (SIZE << 16) | (0x45 << 8) | 0x21  # _IOC(_IOC_READ, 'E', 0x20 + EV_KEY, SIZE)


def keyboard(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        return False                                 # not readable for this user
    try:
        bits = array.array("B", [0] * SIZE)
        try:
            fcntl.ioctl(fd, REQ, bits, True)
        except OSError:
            return True                              # cannot tell: an openable event node is enough
        return all(bits[code // 8] & (1 << (code % 8)) for code in (KEY_A, KEY_Z, KEY_ENTER))
    finally:
        os.close(fd)


print(sum(1 for path in sorted(glob.glob(os.path.join(sys.argv[1], "event*"))) if keyboard(path)))
PYEOF
)
  case "${_idn:-}" in
    ''|*[!0-9]*)
      # No python or a broken probe: fall back to "an event device opens", the answer this check gave before.
      for _idv in "$INPUT_DIR"/event*; do
        [ -e "$_idv" ] || continue
        if ( : < "$_idv" ) 2>/dev/null; then return 0; fi
      done
      return 1 ;;
    0) return 1 ;;
    *) return 0 ;;
  esac
}

hold_available() {  # 0 when this user may read the keyboard: in the `input` group and an event keyboard opens
  # Memoised within one process: `status` asks once for the card and once for the file it writes, and the answer
  # cannot change while that process runs. Each installer step is its own process, so a new login is seen.
  case "${HOLD_PROBED:-}" in 1) return 0 ;; 0) return 1 ;; esac
  HOLD_PROBED=0
  # /dev/input/event* is 0660 root:input; the group is granted by the permission step and applies to a new login.
  _hag=$(id -nG 2>/dev/null)
  [ -n "$_hag" ] || _hag=$(id -Gn 2>/dev/null)
  case " ${_hag:-} " in *" input "*) ;; *) return 1 ;; esac
  input_devices_readable || return 1
  HOLD_PROBED=1
  return 0
}

effective_mode() {  # -> EFFECTIVE_MODE: what the entries and the file will actually say, clamped by access
  # No half-switched state: menu_entry and shortcuts both derive from this, so the entries and the listener can
  # never disagree about who owns the chords.
  desired_mode
  EFFECTIVE_MODE=$REQUESTED_MODE
  if [ "$EFFECTIVE_MODE" = hold ] && ! hold_available; then EFFECTIVE_MODE=toggle; fi
}

write_shortcuts_state() {  # mode dictate-chord translate-chord
  # 0600 and atomic (write_text). `requested` records what was asked, `mode` what was installed; `hold_available`
  # is measured here, so a card can explain a fallback without guessing. The file has other writers (the Mac app,
  # owner option A 29 Oct; the single-key fields of #59/L12): their top-level keys are merged back, never dropped.
  ensure_dir "$STATE"
  requested_mode
  _ws_hold=0; hold_available && _ws_hold=1
  # The app's own edit / assistant chords (P8.1) are kept when it stored them: this write must never drop them.
  _ws_x=""
  for _wsa in edit assistant; do
    # The console's new key (Hold mode has no entry to carry it), else the stored one; status reads the in-force
    # chord from the entries, so a KDE-editor change still shows in the console.
    _wsr=""; [ "$_wsa" = edit ] && _wsr=${DICTATE_CHORD_EDIT:-}; [ "$_wsa" = assistant ] && _wsr=${DICTATE_CHORD_ASSISTANT:-}
    _wsv=$(chord_or "$_wsr" "$(stored_extra_chord "$_wsa")" "")
    [ -n "$_wsv" ] && _ws_x="$_ws_x, \"$_wsa\": $(jstr "$_wsv")"
  done
  _ws_json="{\"mode\": $(jstr "$1"), \"requested\": $(jstr "$REQUESTED_MODE"), \"chords\": {\"dictate\": $(jstr "$2"), \"translate\": $(jstr "$3")$_ws_x}, \"hold_available\": $(jbool $_ws_hold), \"written_at\": $(date +%s)}"
  write_text "$SHORTCUTS" 0600 "$(merge_state_extras "$SHORTCUTS" "$_ws_json")"
}

merge_state_extras() {  # file owned-json -> owned-json with the file's unknown top-level keys kept (one line)
  # The keys this installer owns (mode, requested, chords, hold_available, written_at — the shape the Mac's
  # ShortcutsState also owns) are always the new ones; any other top-level key the file holds is kept as it was,
  # BEFORE the owned keys, so the one-line `state_field` reads (greedy sed: the last match wins) still find ours.
  # A missing, broken or non-object file has nothing to keep. No python3 (or an odd answer): the owned JSON alone,
  # which is what this function wrote before it merged. Shared vectors: dictate/testdata/shortcuts.json.
  if [ ! -s "$1" ]; then printf '%s' "$2"; return 0; fi
  _me=$(python3 -I - "$1" "$2" 2>/dev/null <<'PYEOF'
import json, sys
OWNED = ("mode", "requested", "chords", "hold_available", "written_at")
owned = sys.argv[2]
json.loads(owned)                                     # the template must be JSON, or nothing is merged
try:
    with open(sys.argv[1], encoding="utf-8") as f:
        old = json.load(f)
except (OSError, ValueError):
    old = None
extra = {k: v for k, v in old.items() if k not in OWNED} if isinstance(old, dict) else {}
if not extra:
    sys.stdout.write(owned)
else:
    sys.stdout.write("{" + json.dumps(extra, sort_keys=True)[1:-1] + ", " + owned[1:])
PYEOF
)
  case "$_me" in
    "{"*'"mode": '*'"written_at": '*"}") printf '%s' "$_me" ;;
    *) printf '%s' "$2" ;;
  esac
}

# --- shortcuts ---
# 1-4 modifiers from {Meta, Ctrl, Alt, Shift} (no duplicates) + exactly one final key ([A-Za-z0-9], F1-F24,
# Print, Pause or ScrollLock), at most 40 characters. A chord may also be a single *safe* key with no modifier at
# all: F1-F24, Print, Pause or ScrollLock. Those keys never type a character, so a solo press cannot leak text;
# letters, digits, Space/Enter/Tab and the modifiers themselves always need a modifier (owner, 2026-10-27).
# Anything else is refused before a file is written. The key is the **last** part: a modifier after it
# (`Print+Ctrl`, `D+Ctrl`) is refused, which is what the app's grammar says too.
# Matching is case-insensitive: the app accepts `f8`/`meta+alt+d` too, and a chord it 202s must never be refused
# here afterwards. The value is written into the entry exactly as given — the app sends the canonical spelling
# (`F8`, `Meta+Alt+D`) — and the Qt key lookup (qt_chord_int) folds case the same way, so a lowercase chord still
# binds live.
valid_chord() {  # chord -> 0 when it may be WRITTEN as a dictation shortcut: the grammar, and not a refused chord
  # Review W6: reading what is installed or published uses chord_grammar_ok only — a refused chord that is already
  # bound is reported as it is (status `refused`), never hidden; the refusal applies when something is written.
  chord_grammar_ok "${1:-}" || return 1
  chord_refusal "${1:-}" >/dev/null && return 1             # typing, our paste chord, an editing shortcut
  return 0
}

chord_grammar_ok() {
  _c=${1:-}
  [ -n "$_c" ] || return 1
  [ "${#_c}" -le 40 ] || return 1
  case "$_c" in *[!abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+]*) return 1 ;; esac
  _lc=$(printf '%s' "$_c" | tr 'A-Z' 'a-z')               # validate a folded copy; the chord itself is untouched
  _old_ifs=$IFS; IFS=+; set -- $_lc; IFS=$_old_ifs          # positional params are local to a function
  [ $# -ge 1 ] && [ $# -le 5 ] || return 1
  _key=""; _mods=""
  for _part in "$@"; do
    [ -n "$_part" ] || return 1                             # "Meta++", "+A"
    case "$_part" in
      meta|ctrl|alt|shift)
        [ -z "$_key" ] || return 1                          # "Print+Ctrl", "D+Ctrl": the key must be the last part
        case " $_mods " in *" $_part "*) return 1 ;; esac   # "Meta+Meta+A"
        _mods="$_mods $_part" ;;
      *)
        [ -z "$_key" ] || return 1                          # two final keys
        if [ "${#_part}" = 1 ]; then
          case "$_part" in
            [abcdefghijklmnopqrstuvwxyz0123456789]) ;;
            *) return 1 ;;
          esac
        else
          case "$_part" in
            f[1-9]|f1[0-9]|f2[0-4]|print|pause|scrolllock) ;;
            *) return 1 ;;
          esac
        fi
        _key=$_part ;;
    esac
  done
  [ -n "$_key" ] || return 1
  [ -n "$_mods" ] && return 0
  case "$_key" in                                          # no modifier: only a key that types nothing
    f[1-9]|f1[0-9]|f2[0-4]|print|pause|scrolllock) return 0 ;;
  esac
  return 1
}

chord_canonical() {  # folded chord -> the app's spelling, parts in the given order (`ctrl+shift+v` -> `Ctrl+Shift+V`)
  _cc_out=""
  _cc_old=$IFS; IFS=+
  for _cc_p in $1; do
    case "$_cc_p" in
      meta) _cc_p=Meta ;; ctrl) _cc_p=Ctrl ;; alt) _cc_p=Alt ;; shift) _cc_p=Shift ;;
      print) _cc_p=Print ;; pause) _cc_p=Pause ;; scrolllock) _cc_p=ScrollLock ;;
      *) _cc_p=$(printf '%s' "$_cc_p" | tr 'a-z' 'A-Z') ;;
    esac
    _cc_out="${_cc_out:+$_cc_out+}$_cc_p"
  done
  IFS=$_cc_old
  printf '%s' "$_cc_out"
}

chord_refusal() {  # chord -> prints why it may not be a dictation shortcut and returns 0; returns 1 when it may
  # Owner, 30 Oct (Linux = the Mac's Chord.hotKeyRefusal): a dictation key must never clash with typing, with the
  # paste chord this app presses (Ctrl+V; Shift+Insert needs a key this grammar never accepts) or with an
  # everyday editing shortcut. dictate_core.chord_refusal is the same rule, same sentences (dictate/testdata/
  # chords.json `refusals`). F1–F24, Print, Pause and ScrollLock stay allowed with any modifiers.
  _cr=$(printf '%s' "${1:-}" | tr 'A-Z' 'a-z')
  _cr_key=${_cr##*+}
  _cr_show=$(chord_canonical "$_cr")
  case "$_cr_key" in f[1-9]|f1[0-9]|f2[0-4]|print|pause|scrolllock) return 1 ;; esac
  _cr_mods=""
  for _cr_m in meta ctrl alt shift; do
    case "+$_cr+" in *"+$_cr_m+"*) _cr_mods="$_cr_mods $_cr_m" ;; esac
  done
  case "$_cr_mods" in
    " ctrl") [ "$_cr_key" = v ] && { echo "$_cr_show is how Whisper Dictate pastes — pick another."; return 0; } ;;
    " shift") echo "$_cr_show is how you type — add Ctrl, Alt or Meta."; return 0 ;;
  esac
  case "$_cr_key" in a|c|f|n|o|p|q|r|s|t|v|w|x|y|z) ;; *) return 1 ;; esac
  case "$_cr_mods" in
    " ctrl"|" ctrl shift") echo "$_cr_show is a standard editing shortcut — add Alt or Meta."; return 0 ;;
    " meta"|" meta shift") echo "$_cr_show is a standard editing shortcut — add Ctrl or Alt."; return 0 ;;
  esac
  return 1
}

chord_key() {  # chord -> _chord_key: what KDE would actually grab (folded, modifiers in one fixed order)
  # KGlobalAccel matches a grab by the key plus the modifier bits: neither the case (`F8`/`f8`) nor the order of
  # the modifiers (`Ctrl+Meta+D`/`Meta+Ctrl+D`) tells two chords apart, so the comparison folds both. The chord
  # itself is never rewritten — only valid_chord's caller decides what is written.
  _ck=$(printf '%s' "${1:-}" | tr 'A-Z' 'a-z')
  _ck_key=${_ck##*+}
  _ck_mods=""
  for _ck_m in meta ctrl alt shift; do
    case "+$_ck+" in *"+$_ck_m+"*) _ck_mods="$_ck_mods+$_ck_m" ;; esac
  done
  _chord_key="${_ck_mods#+}"
  [ -z "$_chord_key" ] || _chord_key="$_chord_key+"
  _chord_key="$_chord_key$_ck_key"
}

chords_clash() {  # dictate-chord translate-chord -> 0 when both are the same shortcut
  # Owner decision 2026-10-27 (A). The app refuses an identical pair with a 422 before it writes a request; this
  # is the second lock, for a hand-written request that never went through the card or the API. Compared through
  # chord_key, so every spelling KDE cannot tell apart is caught, and only when both chords are present.
  [ -n "${1:-}" ] && [ -n "${2:-}" ] || return 1
  chord_key "$1"; _cc_one=$_chord_key
  chord_key "$2"; _cc_two=$_chord_key
  [ "$_cc_one" = "$_cc_two" ]
}

resolve_enable_pair() {  # -> PAIR_DICTATE, PAIR_TRANSLATE: the pair an `enable` would write
  # The request's chords, else what is already installed, else the defaults — exactly the resolution step_shortcuts
  # applies, kept in one place so the clash guard cannot check a different pair than the step that writes it.
  # In hold mode the hidden entries carry no chord, so the remembered pair in shortcuts.json is the only record of
  # the owner's chords: read it before the defaults, or a re-enable would silently reset them.
  PAIR_DICTATE=$CHORD_D
  PAIR_TRANSLATE=$CHORD_T
  [ -n "$PAIR_DICTATE" ] || PAIR_DICTATE=$(existing_dictate_chord)
  [ -n "$PAIR_TRANSLATE" ] || PAIR_TRANSLATE=$(existing_chord "$TENTRY")
  # The remembered pair is read as JSON, never with state_field: its greedy sed cannot tell which object a `dictate`
  # belongs to and answers the single key once the app writes `single_keys` after `chords` (review W3) — an Enable or
  # a turn_off would then replace a custom stored chord with the default. read_stored_shortcuts already checks each
  # value against the chord grammar.
  read_stored_shortcuts
  [ -n "$PAIR_DICTATE" ] || PAIR_DICTATE=$STORED_CHORD_D
  [ -n "$PAIR_TRANSLATE" ] || PAIR_TRANSLATE=$STORED_CHORD_T
  [ -n "$PAIR_DICTATE" ] || PAIR_DICTATE=$DEFAULT_D
  [ -n "$PAIR_TRANSLATE" ] || PAIR_TRANSLATE=$DEFAULT_T
}

refuse_requested_chords() {  # a chord the REQUEST carries that is refused stops here, before any entry is written
  if [ "$CHORD_D_SET" = 1 ] && chord_grammar_ok "$CHORD_D"; then
    _rrw=$(chord_refusal "$CHORD_D") && die "$_rrw"
  fi
  if [ "$CHORD_T_SET" = 1 ] && chord_grammar_ok "$CHORD_T"; then
    _rrw=$(chord_refusal "$CHORD_T") && die "$_rrw"
  fi
  return 0
}

refuse_enable_clash() {  # dictate-chord translate-chord: the pair lock for `enable`, before the first entry write
  # The helper runs enable's steps in order: packages → app → menu_entry → shortcuts. The lock in step_shortcuts
  # alone came too late: menu_entry had already written both hidden entries with the clashing pair when shortcuts
  # refused, so a failed Enable had changed the owner's install (QA, 2026-10-27). Refusing at the top of the
  # menu-entry step leaves every .desktop untouched, with no kbuildsycoca6 and no KGlobalAccel call.
  # An invalid chord is left to the step that owns that sentence (step_shortcuts -> "invalid shortcut: …").
  chord_grammar_ok "${1:-}" || return 0
  chord_grammar_ok "${2:-}" || return 0
  chords_clash "$1" "$2" && die "$CHORD_CLASH"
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

# --- the live KGlobalAccel registration ---------------------------------------------------------------
# Writing X-KDE-Shortcuts + kbuildsycoca6 gives KDE the default for an entry. A running KGlobalAccel keeps the
# keys it already holds, so a chord changed from the card kept firing the OLD one until the session restarted
# (owner, 2026-10-27). KGlobalAccel owns the grab table, so the pair is pushed through its D-Bus API:
#   setShortcut(<actionId>, <keys>, SetPresent|NoAutoloading = 6) -> live grab + the saved override
# Each new key is read back; one that KGlobalAccel dropped (a chord swap: the other entry still holds it) is set
# once more. Every function here is best effort: a missing tool, no session bus or a KDE that does not answer logs
# a note and never fails the step (the entries are already written, and a sign-in applies them anyway).
DBUS_SEND="${DICTATE_DBUS_SEND:-dbus-send}"
KWRITECONFIG="${DICTATE_KWRITECONFIG:-kwriteconfig6}"
KREADCONFIG="${DICTATE_KREADCONFIG:-kreadconfig6}"

kde_dbus() {  # method args...: one call on the owner's session bus (empty output is not an error)
  _kdb=$DBUS_SEND
  have_cmd "$_kdb" || return 1
  run_short 3 "$_kdb" --session --print-reply --dest=org.kde.kglobalaccel /kglobalaccel "$@" 2>/dev/null
}

kde_action_id() {  # entry-path -> the four actionId fields, as dbus-send's array:string argument
  # Only the first two fields (component unique, action unique) are matched; the entry's own Name= is passed as
  # the friendly pair so the call reads like the action it changes. The values must NOT be quoted: dbus-send keeps
  # the quotes as part of the string, which creates a second, disconnected component (measured live 2026-10-27).
  _kai_name=$(sed -n 's/^Name=//p' "$1" 2>/dev/null | head -n 1 | tr -d ',')
  [ -n "$_kai_name" ] || _kai_name=${1##*/}
  printf 'array:string:%s,_launch,%s,%s' "${1##*/}" "$_kai_name" "$_kai_name"
}

kde_override() {  # entry-path -> the chord kglobalshortcutsrc remembers for it ("" when there is none)
  have_cmd "$KREADCONFIG" || return 0
  # A [services][<entry>.desktop] group is *nested*: KConfig's CLI takes one --group per level ('services][x'
  # silently reads nothing, measured live 2026-10-27).
  _kao=$(run_short 2 "$KREADCONFIG" --file kglobalshortcutsrc \
    --group services --group "${1##*/}" --key _launch 2>/dev/null)
  case "${_kao:-}" in none) printf '' ;; *) printf '%s' "${_kao:-}" ;; esac
}

kde_forget() {  # entry-path: drop the remembered override so a stale chord cannot come back
  # Returns the tool's status: hold mode's confirmed release treats a failure here as a failure (a surviving
  # override would bring the chord back at the next sign-in, and its entry no longer carries it).
  have_cmd "$KWRITECONFIG" || return 1
  run_short 2 "$KWRITECONFIG" --file kglobalshortcutsrc \
    --group services --group "${1##*/}" --key _launch --delete >/dev/null 2>&1
}

kde_save() {  # entry-path chord: record the chord as the override, so `kreadconfig6` names what is in force
  # An absent `_launch` means "use the entry's X-KDE-Shortcuts", which is the same chord — but the owner checks
  # this key to see a change stuck, and KGlobalAccel itself writes it after a shortcut edit, so it is written.
  have_cmd "$KWRITECONFIG" || return 0
  run_short 2 "$KWRITECONFIG" --file kglobalshortcutsrc \
    --group services --group "${1##*/}" --key _launch "$2" >/dev/null 2>&1
  return 0
}

kde_set() {  # entry-path key-int: one setShortcut (flags 6 = SetPresent|NoAutoloading)
  # SetPresent puts the key into the current context, NoAutoloading makes it the live one and saves it — the pair
  # KGlobalAccel's own library sends (kglobalacceld.h SetShortcutFlag). flags 4 alone was not enough on 6.8.1.
  kde_dbus org.kde.KGlobalAccel.setShortcut "$(kde_action_id "$1")" "array:int32:$2" uint32:6 >/dev/null
}

kde_now() {  # entry-path -> the first key int KGlobalAccel reports for it (empty when it holds none)
  kde_dbus org.kde.KGlobalAccel.shortcutKeys "$(kde_action_id "$1")" 2>/dev/null \
    | sed -n 's/.*int32 \([0-9][0-9]*\).*/\1/p' | head -n 1
}

kde_erase() {  # entry-path: stop this entry firing at all (a pre-fix install kept a chord on it)
  # The .desktop file is deliberately NOT required: uninstall removes all three entries before its shortcuts step
  # runs, and the grab outlives its entry in KGlobalAccel — so Meta+Ctrl+D / Meta+Alt+T stayed held by components
  # that no longer existed until sign-out and could not be reused (found in review, 2026-10-27). The action id is
  # built from the fixed entry name (kde_action_id falls back to the basename), so the release works without it.
  # Only a registration that exists is released: a read never creates one. Best effort — `kde_release` is the
  # confirmed variant hold mode needs before it may claim the chords.
  if [ -n "$(kde_now "$1")" ]; then kde_set "$1" 0; fi
  kde_forget "$1"
}

kde_release() {  # entry-path: send the release unconditionally and confirm it; 0 only when nothing is held
  # Hold mode may only publish `hold` when KDE really let go: a chord held by both KGlobalAccel (its `--toggle`)
  # and the app's listener starts two takes and stops each other. So unlike kde_erase this always sends
  # setShortcut 0 — a wedged or just-restarted KGlobalAccel can report "no key" while it still holds the grab, so
  # the read alone is not proof — and it only returns 0 when the reply and the read-back agree.
  _kr_err="${TMPDIR:-/tmp}/dictate-release.$$"
  _kr_out=$(run_short 3 "$DBUS_SEND" --session --print-reply --dest=org.kde.kglobalaccel /kglobalaccel \
    org.kde.KGlobalAccel.setShortcut "$(kde_action_id "$1")" array:int32:0 uint32:6 2>"$_kr_err")
  _kr_rc=$?
  if [ "$_kr_rc" != 0 ]; then
    # An action KGlobalAccel does not know (a fresh install, an entry it has not re-read yet, an entry that was
    # just deleted) holds nothing: that is a release, not a failure — measured live on KWin 6.8.1, which answers
    # NoSuchComponent for a moment after the entries are rewritten. Anything else means "cannot tell", which for
    # hold mode has to mean "could not release".
    if grep -qE 'NoSuchComponent|UnknownMethod|UnknownObject|UnknownInterface' "$_kr_err" 2>/dev/null; then
      rm -f "$_kr_err" 2>/dev/null || true
      kde_forget "$1" || true
      return 0
    fi
    RELEASE_WHY=$(tail -n 1 "$_kr_err" 2>/dev/null | cut -c 1-120)
    RELEASE_WHY=${RELEASE_WHY:-"KGlobalAccel didn't answer the release (exit $_kr_rc)"}
    rm -f "$_kr_err" 2>/dev/null || true
    return 1
  fi
  rm -f "$_kr_err" 2>/dev/null || true
  # setShortcut returns `ai` (busctl introspect: setShortcut in as/ai/u -> ai). Any key other than 0 in the reply
  # means KGlobalAccel kept it; an empty array means it set nothing, which the read-back below settles.
  case "$_kr_out" in
    *"int32 0"*) ;;
    *"int32 "*) RELEASE_WHY="KGlobalAccel kept a key on ${1##*/}"; return 1 ;;
  esac
  _kr_now=$(kde_now "$1")
  case "${_kr_now:-}" in
    ""|0) ;;
    *) RELEASE_WHY="KGlobalAccel still reports key $_kr_now on ${1##*/}"; return 1 ;;
  esac
  if ! kde_forget "$1"; then
    RELEASE_WHY="couldn't forget the saved chord of ${1##*/}"
    return 1
  fi
  return 0
}

qt_chord_int() {  # chord -> the Qt key int KGlobalAccel stores (key code | modifier bits); 1 when unknown
  _qci=$1
  _qbits=0; _qkey=""
  _old_ifs=$IFS; IFS=+; set -- $_qci; IFS=$_old_ifs
  for _qp in "$@"; do
    # folded like valid_chord: a chord the app accepted (it canonicalises before sending, but `f8` may arrive from
    # a hand-run) must still bind live, not fall back to "KDE applies it at the next sign-in"
    _qpl=$(printf '%s' "$_qp" | tr 'A-Z' 'a-z')
    case "$_qpl" in
      meta) _qbits=$((_qbits | 268435456)) ;;
      ctrl) _qbits=$((_qbits | 67108864)) ;;
      alt) _qbits=$((_qbits | 134217728)) ;;
      shift) _qbits=$((_qbits | 33554432)) ;;
      *) _qkey=$_qpl ;;
    esac
  done
  case "$_qkey" in                     # (_qkey is folded) Qt key codes: a-z/0-9 are ASCII, F1 is 0x01000030
    a) _qcode=65 ;; b) _qcode=66 ;; c) _qcode=67 ;; d) _qcode=68 ;;
    e) _qcode=69 ;; f) _qcode=70 ;; g) _qcode=71 ;; h) _qcode=72 ;;
    i) _qcode=73 ;; j) _qcode=74 ;; k) _qcode=75 ;; l) _qcode=76 ;;
    m) _qcode=77 ;; n) _qcode=78 ;; o) _qcode=79 ;; p) _qcode=80 ;;
    q) _qcode=81 ;; r) _qcode=82 ;; s) _qcode=83 ;; t) _qcode=84 ;;
    u) _qcode=85 ;; v) _qcode=86 ;; w) _qcode=87 ;; x) _qcode=88 ;;
    y) _qcode=89 ;; z) _qcode=90 ;;
    0) _qcode=48 ;; 1) _qcode=49 ;; 2) _qcode=50 ;; 3) _qcode=51 ;; 4) _qcode=52 ;;
    5) _qcode=53 ;; 6) _qcode=54 ;; 7) _qcode=55 ;; 8) _qcode=56 ;; 9) _qcode=57 ;;
    f[1-9]|f1[0-9]|f2[0-4]) _qcode=$((16777264 + ${_qkey#f} - 1)) ;;
    print) _qcode=16777225 ;; pause) _qcode=16777224 ;; scrolllock) _qcode=16777254 ;;
    *) return 1 ;;
  esac
  printf '%s' $((_qbits | _qcode))
}

kde_bind() {  # entry-path chord: set the live key, then record it so no previous chord can come back
  _kbi=$(qt_chord_int "$2") || { note "shortcuts: don't know the key for $2 — KDE applies it at the next sign-in"; return 0; }
  kde_set "$1" "$_kbi"
  kde_save "$1" "$2"
  return 0
}

kde_verify() {  # entry-path chord: read the key back, rebind (retrying briefly) until KGlobalAccel takes it
  _kvi=$(qt_chord_int "$2") || return 0
  # The deadline covers the whole read-back, not just the retries: a reachable-but-wedged KGlobalAccel makes every
  # call sit on its 3 s timeout, and a budget counted in passes would hold this step for minutes while every other
  # action 409s. Wall clock, per entry (the pair is verified one chord at a time).
  _kvstart=$(date +%s)
  # $3 (optional): an absolute deadline shared by several entries, so the edit/assistant extras together never wait
  # longer than one entry's budget (code review on 9782fc1: four budgets in a row could hold the step ~40 s).
  _kvdeadline=${3:-$(( _kvstart + ${DICTATE_KDE_SETTLE_SEC:-10} ))}
  [ "$(kde_now "$1")" = "$_kvi" ] && return 0
  # KGlobalAccel drops a key that still belongs to the other entry: swapping the two chords drops the first one on
  # the first pass, because the entry it moves away from has not been rebound yet. One second pass settles both.
  kde_bind "$1" "$2"
  _kvnow=$(kde_now "$1")
  # Still nothing at all: KGlobalAccel only dropped this action because its .desktop entry was (re)created, and a set
  # sent before it has re-read the menu cache is accepted with an empty reply (no error, nothing bound — measured
  # live on KWin 6.8.1, 2026-10-27: the action came back 2-5 s after the entries were rewritten). That is how the
  # ordinary turn_off → enable path ended at "applies at the next sign-in" while both steps said done. The chord is
  # re-sent every second, per entry, until KDE takes it or the deadline passes.
  _kvw=0
  while [ -z "$_kvnow" ] && [ "$(date +%s)" -lt "$_kvdeadline" ]; do
    _kvw=$((_kvw + 1))
    sleep 1
    kde_bind "$1" "$2"
    _kvnow=$(kde_now "$1")
  done
  if [ "$_kvnow" = "$_kvi" ]; then
    if [ "$_kvw" -gt 0 ]; then
      _kvsecs=$(( $(date +%s) - _kvstart ))
      note "shortcuts: ${1##*/} took $2 after ${_kvsecs}s (KGlobalAccel re-read the entry)"
    fi
    return 0
  fi
  note "shortcuts: KGlobalAccel reports ${_kvnow:-nothing} for ${1##*/} — $2 applies at the next sign-in"
  return 1
}

kde_rebind_available() {  # 0 when the live rebind can run; sets REBIND_WHY when it cannot
  REBIND_WHY=""
  if ! have_cmd "$DBUS_SEND"; then REBIND_WHY="dbus-send not found"; return 1; fi
  if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ ! -S "${XDG_RUNTIME_DIR:-/nonexistent}/bus" ]; then
    REBIND_WHY="no session bus"
    return 1
  fi
  if [ "$(desktop_family)" != kde ]; then REBIND_WHY="not a KDE session"; return 1; fi
  return 0
}

rebind_shortcuts() {  # dictate-chord translate-chord: make the pair live now (KDE only, best effort)
  if ! kde_rebind_available; then
    note "shortcuts: live rebind skipped ($REBIND_WHY) — the entries carry the new chords and KDE applies them at the next sign-in"
    # Whatever the reason, a remembered override must not survive: it would bring the OLD chord back at sign-in.
    if [ "$REBIND_WHY" != "not a KDE session" ]; then
      for _rbe in "$ENTRY" "$DENTRY" "$TENTRY" "$EENTRY" "$AENTRY"; do [ -f "$_rbe" ] && kde_forget "$_rbe"; done
    fi
    return 0
  fi
  if [ -n "$(kde_override "$ENTRY")" ]; then            # a pre-fix install kept the dictate chord there
    kde_erase "$ENTRY"
    note "shortcuts: dropped the old registration on $(pretty "$ENTRY")"
  fi
  kde_bind "$DENTRY" "$1"
  kde_bind "$TENTRY" "$2"
  [ -n "${XCHORD_E:-}" ] && kde_bind "$EENTRY" "$XCHORD_E"
  [ -n "${XCHORD_A:-}" ] && kde_bind "$AENTRY" "$XCHORD_A"
  # An extra left without a chord (it equalled Dictate/Translate's) must not keep KDE's remembered override, or the
  # old chord comes back at the next sign-in and fights the pair for the grab (code review on 9782fc1).
  if [ -z "${XCHORD_E:-}" ] && [ -f "$EENTRY" ]; then kde_forget "$EENTRY" || true; fi
  if [ -z "${XCHORD_A:-}" ] && [ -f "$AENTRY" ]; then kde_forget "$AENTRY" || true; fi
  _rbr=0; _rbx=0
  kde_verify "$DENTRY" "$1" || _rbr=1
  kde_verify "$TENTRY" "$2" || _rbr=1
  # The edit/assistant extras have their own flag (a late extra must not make the confirmed pair "apply at the
  # next sign-in") and one shared deadline.
  _rbxdl=$(( $(date +%s) + ${DICTATE_KDE_SETTLE_SEC:-10} ))
  [ -z "${XCHORD_E:-}" ] || kde_verify "$EENTRY" "$XCHORD_E" "$_rbxdl" || _rbx=1
  [ -z "${XCHORD_A:-}" ] || kde_verify "$AENTRY" "$XCHORD_A" "$_rbxdl" || _rbx=1
  # KGlobalAccel can rewrite its own `_launch` line a moment after each set; writing both last leaves the file
  # naming exactly the chord that is live and in the entry (measured live: a leftover `_launch=Ctrl+F8` survived).
  kde_save "$DENTRY" "$1"
  kde_save "$TENTRY" "$2"
  [ -z "${XCHORD_E:-}" ] || kde_save "$EENTRY" "$XCHORD_E"
  [ -z "${XCHORD_A:-}" ] || kde_save "$AENTRY" "$XCHORD_A"
  if [ "$_rbr" = 0 ]; then
    note "shortcuts: KGlobalAccel rebound ($1 · $2)"
  else
    note "shortcuts: the entries are written; KDE applies the chords at the next sign-in"
  fi
  if [ "$_rbx" = 1 ] && [ "$_rbr" = 0 ]; then
    note "shortcuts: Edit selection / Ask assistant apply at the next sign-in"
  fi
  return 0
}

clear_shortcuts() {  # release both chords; 0 only when the release is confirmed (see kde_release)
  # Returns 1 when the grabs could not be proven released: hold mode refuses to publish `hold` then, and
  # turn_off/uninstall say so instead of claiming the chords are free. "Not a KDE session" is success — nothing
  # grabs chords globally there.
  RELEASE_WHY=""
  if ! kde_rebind_available; then
    if [ "$REBIND_WHY" = "not a KDE session" ]; then
      note "shortcuts: not a KDE session — nothing holds the chords"
      return 0
    fi
    RELEASE_WHY=$REBIND_WHY
    note "shortcuts: the chords could not be released ($REBIND_WHY)"
    # The forgotten override is read from kglobalshortcutsrc by its fixed entry name, so the .desktop files are
    # not needed (uninstall removes them first) — a stale chord must not come back at the next sign-in.
    for _rbe in "$ENTRY" "$DENTRY" "$TENTRY" "$EENTRY" "$AENTRY"; do kde_forget "$_rbe"; done
    return 1
  fi
  if ! have_cmd "$KWRITECONFIG"; then
    RELEASE_WHY="kwriteconfig6 not found"
    note "shortcuts: the chords could not be released ($RELEASE_WHY)"
    return 1
  fi
  # The two hidden entries are the chord owners: their release is what has to be proven ("both entries"). The
  # visible one may still carry a pre-fix chord, so it is cleaned up too — best effort, never part of the
  # confirmation, because no chord is ever registered on it by this version.
  _cls_ok=0
  for _cle in "$DENTRY" "$TENTRY"; do
    kde_release "$_cle" || _cls_ok=1
  done
  kde_erase "$ENTRY"
  _cls_why=${RELEASE_WHY:-}
  for _cle in "$EENTRY" "$AENTRY"; do kde_release "$_cle" || true; done     # best effort: not part of the proof
  RELEASE_WHY=$_cls_why
  if [ "$_cls_ok" = 0 ]; then
    note "shortcuts: KGlobalAccel released the chords"
  else
    note "shortcuts: the chord release wasn't confirmed (${RELEASE_WHY:-unknown reason})"
  fi
  return "$_cls_ok"
}

wait_listener_stopped() {  # toggle direction: let the app stop its listener before KDE takes the chord back
  # The app stops its listener on its own 2 s tick, and rebind_shortcuts then gives the chord to KDE at once: a
  # press in that window would run `--toggle` on top of a live listener take. Bounded, and only when the app
  # really reports a running listener (listener_json is freshness-checked against that app's pid).
  listener_json
  case "$LISTENER_JSON" in *"\"state\": \"ready\""*) ;; *) return 0 ;; esac
  _wls_deadline=$(( $(date +%s) + LISTENER_STOP_WAIT_SEC ))
  while [ "$(date +%s)" -le "$_wls_deadline" ]; do
    sleep 0.25
    listener_json
    case "$LISTENER_JSON" in
      *"\"state\": \"ready\""*) ;;
      *) note "shortcuts: the app stopped its key listener; KDE can take the chords back"; return 0 ;;
    esac
  done
  note "shortcuts: the app still reports its key listener after ${LISTENER_STOP_WAIT_SEC}s — KDE takes the chords back anyway"
  return 1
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

entry_extra() {  # title comment verb chord (hidden Press-mode entry for the Edit / Assistant actions)
  printf '%s\n' \
    '[Desktop Entry]' \
    'Type=Application' \
    "Name=Whisper Dictate — $1" \
    "Comment=$2" \
    "Exec=\"$BIN\" $3" \
    'Icon=audio-input-microphone' \
    'Terminal=false' \
    'NoDisplay=true' \
    'StartupWMClass=whisper-dictate'
  if [ -n "${4:-}" ]; then printf 'X-KDE-Shortcuts=%s\n' "$4"; fi
}

write_extra_entries() {  # dictate-chord translate-chord: Press mode only. -> XCHORD_E / XCHORD_A (what was written)
  # A chord that equals another action's is left off: KGlobalAccel keeps one grab per chord (the app's own rule).
  XCHORD_E=$(extra_chord edit "$EENTRY" "$DEFAULT_E"); XCHORD_A=$(extra_chord assistant "$AENTRY" "$DEFAULT_A")
  [ "$XCHORD_E" = "$1" ] || [ "$XCHORD_E" = "$2" ] && XCHORD_E=""
  [ "$XCHORD_A" = "$1" ] || [ "$XCHORD_A" = "$2" ] || [ "$XCHORD_A" = "$XCHORD_E" ] && XCHORD_A=""
  write_text "$EENTRY" 0644 "$(entry_extra 'Edit selection' 'Edit the selected text by voice' --edit "$XCHORD_E")"
  write_text "$AENTRY" 0644 "$(entry_extra 'Ask assistant' 'Ask about your recordings' --assistant "$XCHORD_A")"
}

remove_extra_entries() {  # hold mode and turn off: the app's listener (or nobody) owns these keys
  XCHORD_E=""; XCHORD_A=""
  rm -f "$EENTRY" "$AENTRY" 2>/dev/null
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

# --- system packages (Enable dictation: install only what is missing) ---
# The owner asked for one click and no terminal, so Enable first checks every component the app needs and installs
# the missing ones with the distribution's own package manager, elevated by pkexec (graphical: it draws its own
# password window) or by passwordless sudo — never by prompting on a terminal. The package names come from the
# FIXED table below; no request content, no environment text and no user input ever reaches the command. A component
# is only installed when its check actually fails: a machine that has everything runs no package manager at all.
# The components are split (W3). Required — the app cannot record, draw or type without them: a recorder, a typing
# path (wtype or xdotool, at least one), GTK 3 and an AppIndicator typelib; if one of those cannot be installed the
# step FAILS with the exact command to run. Optional — notifications, the second typing path and KDE's menu-cache
# refresher: installing them is still attempted, but they never fail Enable. When only optional ones stay missing
# the step notes them and succeeds, so the later steps install the app, its menu entry, the shortcuts and Start.
PKG_COMPONENTS="recorder wtype xdotool notify gtk layershell kservice clipboard"

pkg_component_name() {  # component -> the owner-facing words used in errors
  case "$1" in
    recorder) printf 'recording (pw-record)' ;;
    wtype) printf 'typing (wtype)' ;;
    xdotool) printf 'typing fallback (xdotool)' ;;
    notify) printf 'notifications (notify-send)' ;;
    gtk) printf 'GTK 4 + libadwaita (python3-gobject)' ;;
    layershell) printf 'pill window (gtk4-layer-shell)' ;;
    kservice) printf 'KDE menu cache (kbuildsycoca6)' ;;
    clipboard) printf 'Wayland clipboard (wl-clipboard)' ;;
    *) printf '%s' "$1" ;;
  esac
}

pkg_component_names() {  # components... -> "a, b, c"
  _pn=""
  for _pnc in "$@"; do _pn="$_pn${_pn:+, }$(pkg_component_name "$_pnc")"; done
  printf '%s' "$_pn"
}

pkg_component_kind() {  # component -> required | optional (depends on what else is installed)
  # A typing PATH is required, not one specific tool: wtype (Wayland) or xdotool (X11/XWayland). When only one of
  # them is installed the other is still installed when it can be, but it never fails Enable (W3).
  case "$1" in
    wtype) if have_cmd xdotool; then printf optional; else printf required; fi ;;
    xdotool) if have_cmd wtype; then printf optional; else printf required; fi ;;
    notify|kservice|clipboard|layershell) printf optional ;;
    *) printf required ;;      # recorder, gtk: no recording and no window without them (the GTK 4 app draws its own tray)
  esac
}

pkg_is_required() { [ "$(pkg_component_kind "$1")" = required ]; }

layershell_ok() {  # the Gtk4LayerShell typelib the pill needs (without it the app falls back to notifications)
  "$PYTHON" - >/dev/null 2>&1 <<'PYEOF'
import gi
gi.require_version("Gtk4LayerShell", "1.0")
PYEOF
}

component_missing() {  # component -> 0 when it is NOT there (checked, never assumed)
  case "$1" in
    recorder) ! have_cmd pw-record ;;
    wtype) ! have_cmd wtype ;;
    xdotool) ! have_cmd xdotool ;;
    notify) ! have_cmd notify-send ;;
    gtk) ! "$PYTHON" -c 'import gi; gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")' >/dev/null 2>&1 ;;
    layershell) wayland_session || return 1; ! layershell_ok ;;
    kservice) [ "$(desktop_family)" = kde ] || return 1; ! have_cmd kbuildsycoca6 ;;
    # Wayland only: Edit selection reads the primary selection with wl-paste and the clipboard paths use wl-copy;
    # X11 uses xclip/xdotool instead. Optional — dictation still types without it (P8.1 item 3, LAPTOP-B 11 Nov).
    clipboard) wayland_session || return 1; ! have_cmd wl-paste ;;
    *) return 1 ;;
  esac
}

kde_on_the_bus() {  # 0 when KDE's own session services answer on the bus
  # A helper started as a systemd *user* service has none of XDG_CURRENT_DESKTOP / XDG_SESSION_DESKTOP /
  # DESKTOP_SESSION (measured: only PATH, XDG_RUNTIME_DIR and DBUS_SESSION_BUS_ADDRESS), so the env alone cannot
  # tell. Owner-reported 2026-10-27: the rebind was skipped silently, so a chord changed from the card never
  # applied. Read-only: NameHasOwner asks the bus name table only — it autostarts nothing, opens no dialog, so it
  # is safe from a unit test too.
  _kob=${DICTATE_DBUS_SEND:-dbus-send}
  have_cmd "$_kob" || return 1
  for _kob_name in org.kde.kglobalaccel org.kde.KWin; do
    if run_short 2 "$_kob" --session --print-reply --dest=org.freedesktop.DBus /org/freedesktop/DBus \
        org.freedesktop.DBus.NameHasOwner "string:$_kob_name" 2>/dev/null | grep -q "boolean true"; then
      return 0
    fi
  done
  return 1
}

wayland_session() {  # 0 on a Wayland session; the helper's systemd env has no session vars, so its socket counts too
  [ -n "${WAYLAND_DISPLAY:-}" ] && return 0
  case "${XDG_SESSION_TYPE:-}" in wayland) return 0 ;; x11|tty) return 1 ;; esac
  for _wls in "${XDG_RUNTIME_DIR:-/nonexistent}"/wayland-[0-9]*; do
    case "$_wls" in *.lock) continue ;; esac
    [ -S "$_wls" ] && return 0
  done
  return 1
}

desktop_family() {  # kde | other: only KDE adds a component (kbuildsycoca6 refreshes its menu cache)
  _df=${XDG_CURRENT_DESKTOP:-${XDG_SESSION_DESKTOP:-${DESKTOP_SESSION:-}}}
  _df=$(printf '%s' "$_df" | tr 'A-Z' 'a-z')
  case "$_df" in
    *kde*|*plasma*) printf kde ;;
    # A named other desktop (GNOME, XFCE…) is trusted; the bus is only asked when the env cannot tell at all,
    # which is exactly the helper's case.
    "") if kde_on_the_bus; then printf kde; else printf other; fi ;;
    *) printf other ;;
  esac
}

pkg_missing_split() {  # -> PKG_REQ_MISSING, PKG_OPT_MISSING: the missing components, space separated, in table order
  PKG_REQ_MISSING=""; PKG_OPT_MISSING=""
  for _pms in $PKG_COMPONENTS; do
    component_missing "$_pms" || continue
    if pkg_is_required "$_pms"; then
      PKG_REQ_MISSING="${PKG_REQ_MISSING}${PKG_REQ_MISSING:+ }$_pms"
    else
      PKG_OPT_MISSING="${PKG_OPT_MISSING}${PKG_OPT_MISSING:+ }$_pms"
    fi
  done
  return 0
}

pkg_optional_note() {  # line: what optional components stay missing — never a reason to fail Enable (W3)
  note "system packages: optional extras not installed: $(pkg_component_names $PKG_OPT_MISSING)"
  note "system packages: Enable continues — the app, its menu entry, the shortcuts and Start don't need them"
  if [ -n "${1:-}" ]; then note "system packages: to add them later, run: $1"; fi
  return 0
}

os_release_field() {  # KEY -> its value in /etc/os-release (quotes stripped); empty when unknown
  [ -r /etc/os-release ] || return 0
  sed -n "s/^$1=//p" /etc/os-release 2>/dev/null | head -n 1 | tr -d '"'
}

pkg_manager() {  # -> the package manager to use; 1 when none of the supported ones exists
  if [ -n "$PKGCMD" ]; then
    # The hook may be a name or a path; the rest of this file matches on the manager's name (pacman, apt-get…).
    if have_cmd "$PKGCMD"; then printf '%s' "${PKGCMD##*/}"; return 0; fi
    return 1
  fi
  # The distribution names itself in /etc/os-release; only a family that is really this machine's is preferred,
  # and a hinted manager that is not installed falls through to whatever is.
  _want=""
  for _oid in $(os_release_field ID) $(os_release_field ID_LIKE); do
    case "$_oid" in
      arch|archlinux|cachyos|endeavouros|manjaro|garuda|artix|arcolinux) _want=pacman ;;
      debian|ubuntu|linuxmint|mint|pop|elementary|raspbian|kali|neon|zorin|parrot|devuan|deepin) _want=apt-get ;;
      fedora|rhel|centos|rocky|almalinux|nobara|bazzite|ultramarine) _want=dnf ;;
      opensuse*|suse*|sles|slowroll|microos|tumbleweed) _want=zypper ;;
      *) continue ;;
    esac
    break
  done
  if [ -n "$_want" ] && have_cmd "$_want"; then printf '%s' "$_want"; return 0; fi
  for _want in pacman apt-get dnf zypper; do
    if have_cmd "$_want"; then printf '%s' "$_want"; return 0; fi
  done
  return 1
}

pkg_name() {  # component manager -> the distribution's package name(s): a fixed table, never an argument
  case "$1" in
    recorder) case "$2" in
        pacman) printf 'pipewire' ;; apt-get) printf 'pipewire-bin' ;;
        dnf) printf 'pipewire-utils' ;; zypper) printf 'pipewire-tools' ;;
      esac ;;
    wtype) printf 'wtype' ;;
    xdotool) printf 'xdotool' ;;
    notify) case "$2" in
        pacman) printf 'libnotify' ;; apt-get) printf 'libnotify-bin' ;;
        dnf) printf 'libnotify' ;; zypper) printf 'libnotify-tools' ;;
      esac ;;
    gtk) case "$2" in
        pacman) printf 'gtk4 libadwaita python-gobject' ;; apt-get) printf 'gir1.2-gtk-4.0 gir1.2-adw-1 python3-gi' ;;
        dnf) printf 'gtk4 libadwaita python3-gobject' ;;
        zypper) printf 'typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1 python3-gobject' ;;
      esac ;;
    layershell) case "$2" in
        pacman|dnf) printf 'gtk4-layer-shell' ;; apt-get) printf 'gir1.2-gtk4layershell-1.0' ;;
        zypper) printf 'typelib-1_0-Gtk4LayerShell-1_0' ;;
      esac ;;
    kservice) case "$2" in
        pacman) printf 'kservice' ;; apt-get) printf 'kservice' ;;
        dnf) printf 'kf6-kservice' ;; zypper) printf 'kservice' ;;
      esac ;;
    clipboard) printf 'wl-clipboard' ;;
  esac
}

pkg_line() {  # manager packages... -> the command exactly as the owner can copy it (always with sudo)
  _plm=$1; shift
  case "$_plm" in
    pacman) printf 'sudo pacman -S --needed --noconfirm %s' "$*" ;;
    apt-get) printf 'sudo apt-get install -y %s' "$*" ;;
    dnf) printf 'sudo dnf install -y %s' "$*" ;;
    zypper) printf 'sudo zypper --non-interactive install %s' "$*" ;;
    *) printf 'sudo %s install %s' "$_plm" "$*" ;;
  esac
}

pkg_graphical_session() {  # 0 when a pkexec password window can plausibly open from here
  [ -n "${DISPLAY:-}" ] && return 0
  [ -n "${WAYLAND_DISPLAY:-}" ] && return 0
  # A systemd user service does not always carry DISPLAY/WAYLAND_DISPLAY, but it does carry the session type (W4).
  case "$(printf '%s' "${XDG_SESSION_TYPE:-}" | tr 'A-Z' 'a-z')" in
    x11|wayland) return 0 ;;
  esac
  return 1
}

pkg_have_tty() {  # 0 when this process has a terminal someone could answer a password prompt on
  [ -t 0 ] || [ -t 1 ] || [ -t 2 ]
}

pkg_elevator_candidates() {  # -> PKG_ELEV_CANDIDATES: the ways to run the install as root, in the order to try
  # pkexec is preferred: it draws its own password window. It is used when a graphical session is visible, and also
  # when there is no terminal at all (the helper runs under nohup with /dev/null): there pkexec fails fast instead
  # of waiting for an answer that cannot come, and the next candidate is tried (W4). `sudo -n` is only added when
  # it can succeed without asking; a terminal prompt is never attempted. Empty: nothing can elevate.
  # DICTATE_PKEXEC is ONE word: it is word-split into the command (S6).
  PKG_ELEV_CANDIDATES=""
  if [ "$(id -u 2>/dev/null)" = 0 ]; then PKG_ELEV_CANDIDATES=root; return 0; fi
  _pec=${DICTATE_PKEXEC-pkexec}
  if [ -n "$_pec" ] && have_cmd "$_pec"; then
    if pkg_graphical_session || ! pkg_have_tty; then PKG_ELEV_CANDIDATES=pkexec; fi
  fi
  if have_cmd sudo && sudo -n true >/dev/null 2>&1; then
    PKG_ELEV_CANDIDATES="${PKG_ELEV_CANDIDATES}${PKG_ELEV_CANDIDATES:+ }sudo-n"
  fi
  [ -n "$PKG_ELEV_CANDIDATES" ]
}

pkg_elevator_words() {  # candidate -> the words that run the install as root (nothing when already root)
  case "$1" in
    pkexec) printf '%s' "${DICTATE_PKEXEC-pkexec}" ;;
    sudo-n) printf 'sudo -n' ;;
    *) : ;;
  esac
}

pkg_elevator_label() {  # candidate -> the words the step log uses for the path it chose
  case "$1" in
    root) printf 'root (this process is already root)' ;;
    pkexec) if pkg_graphical_session; then printf 'pkexec (graphical session)'
            else printf 'pkexec (no display or terminal; tried anyway)'; fi ;;
    sudo-n) printf 'sudo -n (passwordless)' ;;
    *) printf '%s' "$1" ;;
  esac
}

pkg_elevator_name() {  # candidate -> the short name used when an attempt fails
  case "$1" in
    root) printf 'root' ;;
    pkexec) printf 'pkexec' ;;
    sudo-n) printf 'sudo -n' ;;
    *) printf '%s' "$1" ;;
  esac
}

pkg_install() {  # elevator manager packages...: run the fixed install command, output in $PKG_OUT
  _ie=$1; _im=$2; shift 2
  PKG_OUT="${TMPDIR:-/tmp}/dictate-packages.$$"
  # $_ie is deliberately unquoted: "sudo -n" has to split into two words, and an empty elevator (already root)
  # must add nothing. Every other word is a fixed literal or a name from pkg_name(). This is also why the
  # DICTATE_PKEXEC / DICTATE_PKG hooks are single words: a value with a space would split into extra arguments (S6).
  case "$_im" in
    pacman) set -- $_ie pacman -S --needed --noconfirm "$@" ;;
    apt-get) set -- $_ie apt-get install -y "$@" ;;
    dnf) set -- $_ie dnf install -y "$@" ;;
    zypper) set -- $_ie zypper --non-interactive install "$@" ;;
    *) return 1 ;;
  esac
  if have_cmd timeout; then
    timeout 300 "$@" >"$PKG_OUT" 2>&1
  else
    "$@" >"$PKG_OUT" 2>&1
  fi
}

step_packages() {
  if [ "$MODE" != enable ]; then die "wrong step: packages is not part of $MODE"; fi
  pkg_missing_split
  if [ -z "$PKG_REQ_MISSING" ] && [ -z "$PKG_OPT_MISSING" ]; then
    note "system packages: everything already installed"
    return 0
  fi
  _mgr=$(pkg_manager)
  if [ -z "$_mgr" ]; then
    if [ -z "$PKG_REQ_MISSING" ]; then    # only extras: no package manager is not a reason to fail Enable
      note "system packages: no supported package manager (pacman, apt-get, dnf, zypper) was found"
      pkg_optional_note ""
      return 0
    fi
    die "Couldn't install what Whisper Dictate needs — no supported package manager (pacman, apt-get, dnf, zypper) was found. These are missing: $(pkg_component_names $PKG_REQ_MISSING)."
  fi
  # One fixed command for everything that is missing, in the table's order. A component with no known package name
  # is only fatal when it is required.
  _pkgs=""
  for _c in $PKG_COMPONENTS; do
    case " $PKG_REQ_MISSING $PKG_OPT_MISSING " in *" $_c "*) ;; *) continue ;; esac
    _names=$(pkg_name "$_c" "$_mgr")
    if [ -z "$_names" ]; then
      pkg_is_required "$_c" && die "Couldn't install what Whisper Dictate needs — no package name is known for $(pkg_component_names "$_c") on $_mgr."
      note "system packages: no $_mgr package is known for $(pkg_component_names "$_c"); leaving it out"
      continue
    fi
    for _p in $_names; do
      case " $_pkgs " in *" $_p "*) ;; *) _pkgs="$_pkgs${_pkgs:+ }$_p" ;; esac
    done
  done
  if [ -z "$_pkgs" ]; then               # nothing installable is left (all of it optional): Enable continues
    pkg_optional_note ""
    return 0
  fi
  _line=$(pkg_line "$_mgr" $_pkgs)
  if [ "$PKG_DRY_RUN" = 1 ]; then
    note "system packages: would run: $_line"
    return 0
  fi
  if ! pkg_elevator_candidates; then
    if [ -z "$PKG_REQ_MISSING" ]; then pkg_optional_note "$_line"; return 0; fi
    die "Couldn't install what Whisper Dictate needs — neither pkexec nor passwordless sudo can run the install without a password prompt. Missing: $(pkg_component_names $PKG_REQ_MISSING). Run this in a terminal: $_line"
  fi
  _ok=0; _rc=0
  for _cand in $PKG_ELEV_CANDIDATES; do
    _elev=$(pkg_elevator_words "$_cand")
    note "system packages: installing $_pkgs with $(pkg_elevator_label "$_cand")"
    if pkg_install "$_elev" "$_mgr" $_pkgs; then
      _ok=1
      rm -f "$PKG_OUT" 2>/dev/null || true
      break
    else
      _rc=$?
    fi
    _tail=$(tail -n 12 "$PKG_OUT" 2>/dev/null)
    rm -f "$PKG_OUT" 2>/dev/null || true
    if [ -n "$_tail" ]; then printf '%s\n' "$_tail"; fi   # the package manager's own stderr lands in the step log
    note "system packages: the install through $(pkg_elevator_name "$_cand") failed (exit $_rc)"
  done
  if [ "$_ok" != 1 ]; then
    if [ -z "$PKG_REQ_MISSING" ]; then pkg_optional_note "$_line"; return 0; fi
    die "Couldn't install what Whisper Dictate needs ($(pkg_component_names $PKG_REQ_MISSING)) — the installer exited with $_rc. Run this in a terminal: $_line"
  fi
  CMD_SEEN=""      # the checks above remembered "not found"; forget that before asking the same question again
  pkg_missing_split
  if [ -n "$PKG_REQ_MISSING" ]; then
    die "The packages were installed, but these are still missing: $(pkg_component_names $PKG_REQ_MISSING). Run this in a terminal: $_line"
  fi
  if [ -n "$PKG_OPT_MISSING" ]; then
    pkg_optional_note "$_line"
  else
    note "system packages: installed $_pkgs"
  fi
  return 0
}

# --- keyboard access (Hold to talk needs the input group: design #48 C2) -----------------------------
# /dev/input/event* is 0660 root:input, so the app's listener can only read it when this user is in `input`. The
# card's Enable must not send the owner to a terminal, so this step asks once, through the same elevator the
# packages step uses, and is honest about when it takes effect: a group change applies to a NEW login. Nothing is
# granted when the owner chose Press to start and stop — those keys are never read.
usermod_cmd() {  # -> the usermod to run (test hook DICTATE_USERMOD); 1 when there is none
  if [ -n "${DICTATE_USERMOD:-}" ]; then printf '%s' "$DICTATE_USERMOD"; return 0; fi
  if have_cmd usermod; then command -v usermod; return 0; fi
  for _uc in /usr/sbin/usermod /sbin/usermod; do
    if [ -x "$_uc" ]; then printf '%s' "$_uc"; return 0; fi
  done
  return 1
}

grant_keyboard_access() {  # user: one attempt through the first elevator; 0 when it ran
  # One attempt only: a second password window for the same yes/no is a nuisance, and the card's wait budget has to
  # cover the worst case (the elevator gives up after 120 s). A failure is reported by step_permission.
  _ga_user=$1
  _ga_um=$(usermod_cmd) || return 1
  pkg_elevator_candidates || return 1
  _ga_cand=${PKG_ELEV_CANDIDATES%% *}
  _ga_elev=$(pkg_elevator_words "$_ga_cand")
  note "keyboard access: adding $_ga_user to the input group with $(pkg_elevator_label "$_ga_cand")"
  _ga_out="${TMPDIR:-/tmp}/dictate-permission.$$"
  # $_ga_elev is deliberately unquoted (see pkg_install): "sudo -n" has to split, and root adds nothing.
  run_short 120 $_ga_elev "$_ga_um" -aG input "$_ga_user" >"$_ga_out" 2>&1
  _ga_rc=$?
  if [ "$_ga_rc" = 0 ]; then
    rm -f "$_ga_out" 2>/dev/null || true
    return 0
  fi
  _ga_tail=$(tail -n 6 "$_ga_out" 2>/dev/null)
  rm -f "$_ga_out" 2>/dev/null || true
  if [ -n "$_ga_tail" ]; then printf '%s\n' "$_ga_tail"; fi      # the tool's own words land in the step log
  note "keyboard access: the attempt through $(pkg_elevator_name "$_ga_cand") failed (exit $_ga_rc)"
  return 1
}

step_permission() {  # enable/set_shortcuts: one honest answer about Hold to talk's keyboard access
  case "$MODE" in enable|set_shortcuts) ;; *) die "wrong step: permission is not part of $MODE" ;; esac
  requested_mode
  if hold_available; then
    note "keyboard access: yes — this user is in the input group and can read $(pretty "$INPUT_DIR")/event*, so Hold to talk works"
    return 0
  fi
  if [ "$REQUESTED_MODE" != hold ]; then
    note "keyboard access: not needed — Press to start and stop never reads the keyboard (only Hold to talk does)"
    return 0
  fi
  _pa_user=$(id -un 2>/dev/null)
  case "$_pa_user" in
    ""|*[!abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-]*)
      note "keyboard access: couldn't tell this user's name, so Hold to talk needs the input group by hand — Dictation uses Press to start and stop"
      return 0 ;;
  esac
  if ! usermod_cmd >/dev/null; then
    note "keyboard access: usermod isn't installed, so Hold to talk needs the input group by hand — Dictation uses Press to start and stop"
    return 0
  fi
  if grant_keyboard_access "$_pa_user"; then
    # Still not available in this process: the group applies to a new login. The entries and the file therefore say
    # toggle for now; `requested` keeps hold, so the next Enable after signing in gets it.
    note "keyboard access: granted — it applies at the next sign-in, so Dictation uses Press to start and stop until then"
    return 0
  fi
  note "keyboard access: not granted — Dictation uses Press to start and stop; Hold to talk needs this user in the input group (sudo usermod -aG input $_pa_user), then sign out and back in"
  return 0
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

kde_wayland_session() {  # 0 when this looks like KDE-on-Wayland, where the paste portal is the way in
  case "$(printf '%s' "${XDG_CURRENT_DESKTOP:-}" | tr 'A-Z' 'a-z')" in *kde*) ;; *) return 1 ;; esac
  [ -n "${WAYLAND_DISPLAY:-}" ] && return 0
  case "$(printf '%s' "${XDG_SESSION_TYPE:-}" | tr 'A-Z' 'a-z')" in wayland) return 0 ;; esac
  return 1
}

step_app() {
  if [ "$MODE" = uninstall ]; then
    # The KDE paste grant (design #45 45f) is a permission, not a setting: uninstall always drops the
    # token, even while dictate.conf stays (owner decision D8). KDE has no page for the grant, so the
    # exact command that revokes its own record is printed here.
    _token=0
    [ -e "$STATE/portal-token" ] && _token=1
    if [ "$_token" = 1 ] && ! rm -f "$STATE/portal-token" 2>/dev/null; then
      die "Couldn't remove $(pretty "$STATE/portal-token") — the folder is read-only. Nothing else was changed."
    fi
    if ! rm -f "$BIN" "$BIN_DIR/dictate.sh" 2>/dev/null; then
      die "Couldn't remove $(pretty "$BIN") — the folder is read-only. Nothing else was changed."
    fi
    if ! rm -rf "$SHARE" 2>/dev/null; then
      die "Couldn't remove $(pretty "$SHARE") — the folder is read-only. Nothing else was changed."
    fi
    note "removed the app"
    [ "$_token" = 1 ] && note "removed the KDE paste token from $(pretty "$STATE")"
    note "to revoke KDE's own record of the paste grant too: flatpak permission-remove remote-desktop \"\""
    return 0
  fi
  # The app is the GTK 4 one (owner, 11 Nov: "remove the gtk3 app"): its launcher becomes $BIN and finds
  # dictate_core.py + gtk4/dictate_gtk4 under $SHARE. shortcut: a checkout without it (the test fixture) still
  # installs the GTK 3 script; drop that branch when the fixture moves to GTK 4.
  _app_src="$SRC/whisper-dictate-gtk4"
  [ -f "$_app_src" ] || _app_src="$SRC/whisper-dictate"
  if [ ! -f "$_app_src" ]; then
    die "Couldn't install Whisper Dictate — $SRC/whisper-dictate-gtk4 is missing from this checkout."
  fi
  ensure_dir "$BIN_DIR"
  ensure_dir "$SHARE"
  install_file "$_app_src" "$BIN" 0755 \
    || die "Couldn't write $(pretty "$BIN") — the folder is read-only. Nothing else was changed."
  if [ -d "$SRC/gtk4/dictate_gtk4" ]; then
    # Built beside the live copy and swapped in only when complete: a failed find/copy never leaves the app without
    # its package, and no stale module from an older copy survives.
    _g4files=$(cd "$SRC/gtk4" && find dictate_gtk4 -name '*.py' -type f) || _g4files=""
    [ -n "$_g4files" ] || die "Couldn't install Whisper Dictate — $SRC/gtk4/dictate_gtk4 has no Python files."
    rm -rf "$SHARE/gtk4.new" 2>/dev/null
    for _f in $_g4files; do
      ensure_dir "$SHARE/gtk4.new/${_f%/*}"
      install_file "$SRC/gtk4/$_f" "$SHARE/gtk4.new/$_f" 0644 \
        || die "Couldn't write $(pretty "$SHARE/gtk4.new/$_f") — the folder is read-only. Nothing else was changed."
    done
    rm -rf "$SHARE/gtk4" 2>/dev/null
    mv "$SHARE/gtk4.new" "$SHARE/gtk4" || die "Couldn't put $(pretty "$SHARE/gtk4") in place."
  fi
  if [ -f "$SRC/dictate.sh" ]; then          # the app's no-display fallback looks next to itself first
    install_file "$SRC/dictate.sh" "$BIN_DIR/dictate.sh" 0755 \
      || die "Couldn't write $(pretty "$BIN_DIR/dictate.sh") — the folder is read-only. Nothing else was changed."
  fi
  if [ -f "$SRC/dictate_core.py" ]; then
    install_file "$SRC/dictate_core.py" "$SHARE/dictate_core.py" 0644 \
      || die "Couldn't write $(pretty "$SHARE/dictate_core.py") — the folder is read-only. Nothing else was changed."
  fi
  if [ -f "$SRC/paste_portal.py" ]; then   # the KDE paste backend + `--portal-test`; optional, app degrades
    install_file "$SRC/paste_portal.py" "$SHARE/paste_portal.py" 0644 \
      || die "Couldn't write $(pretty "$SHARE/paste_portal.py") — the folder is read-only. Nothing else was changed."
  fi
  if [ -f "$SRC/dictate_evdev.py" ]; then  # hold to talk: the /dev/input listener (design #48); optional too
    install_file "$SRC/dictate_evdev.py" "$SHARE/dictate_evdev.py" 0644 \
      || die "Couldn't write $(pretty "$SHARE/dictate_evdev.py") — the folder is read-only. Nothing else was changed."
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
  if [ -f "$SRC/paste_portal.py" ] && kde_wayland_session; then
    # Nothing to install: xdg-desktop-portal-kde ships with Plasma and KWin drives its own virtual
    # keyboard, so the paste needs no package and no /dev/uinput access.
    note "KDE paste: nothing to install (the Remote Desktop portal comes with Plasma)"
  fi
}

step_menu_entry() {
  if [ "$MODE" = uninstall ]; then
    if ! rm -f "$ENTRY" "$DENTRY" "$TENTRY" "$EENTRY" "$AENTRY" 2>/dev/null; then
      die "Couldn't remove the menu entries in $(pretty "$APPS") — the folder is read-only. Nothing else was changed."
    fi
    note "removed $(pretty "$ENTRY"), $(pretty "$DENTRY"), $(pretty "$TENTRY"), $(pretty "$EENTRY") and $(pretty "$AENTRY")"
    return 0
  fi
  # Owner decision 2026-10-27 (A): `enable` must refuse an identical pair before it writes a single entry. The
  # helper runs menu_entry before shortcuts, so the lock in that step alone left both hidden entries on disk with
  # the clashing pair (QA, 2026-10-27). Resolved the same way the shortcuts step resolves it.
  _me_hold=0
  if [ "$MODE" = enable ]; then
    effective_mode                              # hold -> the hidden entries carry no chord (the listener owns it)
    [ "$EFFECTIVE_MODE" = hold ] && _me_hold=1
    resolve_enable_pair
    refuse_requested_chords
    refuse_enable_clash "$PAIR_DICTATE" "$PAIR_TRANSLATE"
  fi
  ensure_dir "$APPS"
  # Read the installed chords BEFORE the visible entry is rewritten: a pre-fix install kept the dictate chord there.
  if [ "$_me_hold" = 1 ]; then
    _mcd=""; _mct=""                            # KDE must not fire a verb at all: the app reads the keys itself
  else
    _mcd=$(chord_or "$CHORD_D" "$(existing_dictate_chord)" "$DEFAULT_D")
    _mct=$(chord_or "$CHORD_T" "$(existing_chord "$TENTRY")" "$DEFAULT_T")
  fi
  write_text "$ENTRY" 0644 "$(entry_app)"
  write_text "$DENTRY" 0644 "$(entry_dictate "$_mcd")"
  write_text "$TENTRY" 0644 "$(entry_translate "$_mct")"
  note "wrote $(pretty "$ENTRY"), $(pretty "$DENTRY") and $(pretty "$TENTRY")"
  if [ "$_me_hold" = 1 ]; then
    remove_extra_entries
  else
    write_extra_entries "$_mcd" "$_mct"
    note "wrote $(pretty "$EENTRY") and $(pretty "$AENTRY")"
  fi
  if [ "$_me_hold" = 1 ]; then
    note "menu entries: no chord on the hidden entries — Hold to talk reads the keyboard itself"
  fi
}

step_shortcuts() {
  case "$MODE" in
    enable|set_shortcuts)
      effective_mode                                      # hold needs keyboard access; clamped here, once
      # A pair counts as "sent" only when both chords arrived (the helper exports neither when the request carried
      # no shortcuts): then it is validated as given, even an empty one. A mode-only request resolves the pair.
      _explicit=0
      if [ "$CHORD_D_SET" = 1 ] && [ "$CHORD_T_SET" = 1 ]; then _explicit=1; fi
      if [ "$MODE" = set_shortcuts ] && [ "$_explicit" = 1 ]; then
        _cd=$CHORD_D; _ct=$CHORD_T
      else
        # enable, or a mode-only set_shortcuts (the Settings row): the request, else the installed chords, else the
        # pair remembered in shortcuts.json (hold mode leaves none on the entries), else the defaults.
        resolve_enable_pair
        _cd=$PAIR_DICTATE; _ct=$PAIR_TRANSLATE
      fi
      chord_grammar_ok "$_cd" || die "invalid shortcut: $_cd"
      chord_grammar_ok "$_ct" || die "invalid shortcut: $_ct"
      # A refused chord the request asked for is refused; one that was only installed (an older build, KDE's own
      # editor) is replaced by the default on this write, and the step says so (review W6).
      if _why=$(chord_refusal "$_cd"); then
        if [ "$CHORD_D_SET" = 1 ] && [ "$_cd" = "$CHORD_D" ]; then die "$_why"; fi
        note "shortcuts: the installed dictate shortcut is refused — $_why Using $DEFAULT_D."
        _cd=$DEFAULT_D
      fi
      if _why=$(chord_refusal "$_ct"); then
        if [ "$CHORD_T_SET" = 1 ] && [ "$_ct" = "$CHORD_T" ]; then die "$_why"; fi
        note "shortcuts: the installed translate shortcut is refused — $_why Using $DEFAULT_T."
        _ct=$DEFAULT_T
      fi
      # Owner decision 2026-10-27 (A): two identical chords cannot both work — KGlobalAccel drops the second grab,
      # leaving one key dead with no error anywhere. Refused before a single entry is written, on the pair that is
      # about to be written (for enable that is the installed/default pair when the request carries none). `enable`
      # is guarded one step earlier too, in step_menu_entry, which runs before this one and writes the entries.
      # Hold mode keeps the lock: the listener cannot tell two identical chords apart either.
      chords_clash "$_cd" "$_ct" && die "$CHORD_CLASH"
      ensure_dir "$APPS"
      write_text "$ENTRY" 0644 "$(entry_app)"             # the visible entry never carries a chord
      if [ "$EFFECTIVE_MODE" = hold ]; then
        # One owner per chord, proven before anything is published: the release is confirmed first, and only then
        # do the chord-less entries and `mode: hold` go in. KDE's `--toggle` firing on top of the listener would
        # start two takes and stop each other, so a release that cannot be confirmed means toggle for this session
        # (the state folder is checked before the release, so a read-only folder cannot leave the chords released
        # and nothing published — "Nothing else was changed" has to stay true).
        ensure_dir "$STATE"
        _publish_hold=0
        if clear_shortcuts; then
          _publish_hold=1
          _hold_note="shortcuts: Hold to talk — KDE's chords released; Whisper Dictate reads $_cd · $_ct itself"
        elif [ "$(state_field mode)" = hold ]; then
          # Hold was already published, so KDE let go at that switch: a release that cannot be re-confirmed now
          # says nothing new, and handing the chords back to KDE would leave them dead until the next sign-in
          # (the live rebind that would re-bind them is exactly what this session cannot do). Stay hold.
          _publish_hold=1
          _hold_note="shortcuts: Hold to talk — the release couldn't be re-confirmed (${RELEASE_WHY:-unknown reason}), so the chords stay the app's; Whisper Dictate reads $_cd · $_ct itself"
        fi
        if [ "$_publish_hold" = 1 ]; then
          write_text "$DENTRY" 0644 "$(entry_dictate "")"
          write_text "$TENTRY" 0644 "$(entry_translate "")"
          remove_extra_entries                            # the listener owns edit/assistant too
          refresh_menu
          write_shortcuts_state hold "$_cd" "$_ct"
          note "$_hold_note"
        else
          # Honest fallback: the chords stay KDE's, with the pair on the entries again.
          write_text "$DENTRY" 0644 "$(entry_dictate "$_cd")"
          write_text "$TENTRY" 0644 "$(entry_translate "$_ct")"
          write_extra_entries "$_cd" "$_ct"
          refresh_menu
          rebind_shortcuts "$_cd" "$_ct"
          write_shortcuts_state toggle "$_cd" "$_ct"
          note "shortcuts: Hold to talk isn't available — KDE still holds the chords (${RELEASE_WHY:-unknown reason}), so Press to start and stop stays on ($_cd · $_ct)"
        fi
      else
        write_text "$DENTRY" 0644 "$(entry_dictate "$_cd")"
        write_text "$TENTRY" 0644 "$(entry_translate "$_ct")"
        write_extra_entries "$_cd" "$_ct"
        refresh_menu
        # The other direction: publish toggle first, so the app stops its listener, and only then hand the chord
        # back to KDE — its `--toggle` must never land on top of a live listener take.
        write_shortcuts_state toggle "$_cd" "$_ct"
        wait_listener_stopped
        rebind_shortcuts "$_cd" "$_ct"                    # live grab: a changed chord must work at once
        note "shortcuts: $_cd · $_ct"
      fi ;;
    turn_off)
      ensure_dir "$APPS"
      ensure_dir "$STATE"                                 # the file is written after the release: check it first
      resolve_enable_pair                                 # keep the pair for the next Enable (read before the rewrite)
      write_text "$ENTRY" 0644 "$(entry_app)"             # the app and its menu entry stay installed
      clear_shortcuts || true                             # let go of both grabs before the entries go (noted if not confirmed)
      if ! rm -f "$DENTRY" "$TENTRY" "$EENTRY" "$AENTRY" 2>/dev/null; then
        die "Couldn't remove $(pretty "$DENTRY") or $(pretty "$TENTRY") — the folder is read-only. Nothing else was changed."
      fi
      refresh_menu
      write_shortcuts_state toggle "$PAIR_DICTATE" "$PAIR_TRANSLATE"   # nothing owns the chords now
      note "chords cleared; the hidden dictate, translate, edit and assistant entries were removed" ;;
    uninstall)
      clear_shortcuts || true                             # best effort: uninstalling must still finish
      if ! (rm -f "$ENTRY" "$DENTRY" "$TENTRY" "$EENTRY" "$AENTRY") 2>/dev/null; then
        die "Couldn't remove the menu entries in $(pretty "$APPS") — the folder is read-only."
      fi
      refresh_menu
      # The mode/chords and the listener health describe an app that is gone; dictate.conf (the owner's settings)
      # stays unless `settings` is asked to remove it.
      if ! rm -f "$SHORTCUTS" "$LISTENER" 2>/dev/null; then
        die "Couldn't remove $(pretty "$SHORTCUTS") — the folder is read-only."
      fi
      note "no shortcut registration left" ;;
    *)
      die "wrong step: shortcuts is not part of $MODE" ;;
  esac
}

step_autostart() {
  # The first GTK 4 build's Settings wrote its own entry (Exec = the old launcher): it would start a broken or second
  # instance at sign-in. The installer's one entry replaces it everywhere.
  rm -f "${AUTOSTART%/*}/whisper-dictate-gtk4.desktop" 2>/dev/null || true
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

# --- the owner's graphical session ---
# The helper is a systemd *user* service (scripts/install-helper-service.sh), so after a reboot it can come back
# with no DISPLAY/WAYLAND_DISPLAY in its environment: the Start step then reported "no window yet (no display
# attached)" and the owner had to start the app by hand. These helpers find this user's own active graphical
# session (loginctl needs no privileges, nothing is installed, nothing runs as root) and hand the app the display
# it needs. A display this process already has always wins; discovery is only the fallback. The X socket is only
# trusted when it is **ours** and **answers** (a dead session's socket file stays behind), and a step that could
# not open a window says so instead of reporting success.
lc_run() {  # loginctl arguments...: a short timeout, so a stuck loginctl can never hang the helper's action loop
  _lc=${DICTATE_LOGINCTL-loginctl}
  if have_cmd timeout; then timeout 5 "$_lc" "$@" 2>/dev/null; else "$_lc" "$@" 2>/dev/null; fi
}

run_short() {  # seconds command...: run it under that deadline (no deadline when `timeout` is missing)
  _rs_secs=$1; shift
  if have_cmd timeout; then timeout "$_rs_secs" "$@"; else "$@"; fi
}

lc_field() {  # show-session output name -> value ("" when the session has no such property)
  printf '%s\n' "$1" | sed -n "s/^$2=//p" | head -n 1
}

x11_display_answers() {  # display socket -> 0 when an X server really answers there
  # A socket file outlives the X server that made it (a crashed session leaves /tmp/.X11-unix/X0 behind), so
  # existing is not enough. The probe is a real connect on that socket — $PYTHON is a hard dependency of the app
  # itself, so it is there wherever the app is; without it, xdotool asks the server itself. No way to probe ->
  # not usable (a display we cannot verify is not exported).
  if have_cmd "$PYTHON"; then
    run_short 5 "$PYTHON" -c 'import socket, sys
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.settimeout(2)
try:
    s.connect(sys.argv[1])
except OSError:
    raise SystemExit(1)' "$2" >/dev/null 2>&1 && return 0
    return 1
  fi
  if have_cmd xdotool; then
    run_short 3 xdotool getdisplaygeometry -display "$1" >/dev/null 2>&1 && return 0
  fi
  return 1
}

x11_socket_display() {  # -> :0 (the newest X server socket of OURS that answers): XWayland, where xdotool types
  # The folder holds one socket per X server or XWayland, including other users' (`:0` from a display manager
  # running as root, another person's session on a shared machine): only a socket this user owns is a candidate
  # at all, the newest first (the compositor's current one), and it has to answer before it is exported.
  # (The candidate list is word-split, so the folder may not contain spaces — it is /tmp/.X11-unix, or a test's.)
  _xl=""
  for _xs in "${DICTATE_X11_SOCKETS:-/tmp/.X11-unix}"/X*; do
    [ -S "$_xs" ] || continue
    [ -O "$_xs" ] || continue                       # not ours: a greeter's or another user's X server
    case "${_xs##*/X}" in ""|*[!0-9]*) continue ;; esac
    _new=""; _placed=0
    for _c in $_xl; do
      if [ "$_placed" = 0 ] && [ "$_xs" -nt "$_c" ]; then _new="$_new $_xs"; _placed=1; fi
      _new="$_new $_c"
    done
    [ "$_placed" = 1 ] || _new="$_new $_xs"
    _xl=$_new
  done
  for _c in $_xl; do
    if x11_display_answers ":${_c##*/X}" "$_c"; then printf ':%s' "${_c##*/X}"; return 0; fi
  done
  return 1
}

xauth_file() {  # runtime-dir -> this session's X cookie file ("" when there is none)
  # The app is an X11 client (GDK_BACKEND=x11, for the always-on-top pill), and an X11 connection without the
  # session's cookie is refused with "Authorization required, but no authorization protocol specified" — this is
  # how the first version of this fix failed live. KDE's XWayland keeps its cookie in the session's runtime dir;
  # the classic ~/.Xauthority is the fallback.
  if [ -n "${XAUTHORITY:-}" ]; then printf '%s' "$XAUTHORITY"; return 0; fi
  _xa=""
  if [ -n "${1:-}" ]; then
    for _x in "$1"/xauth_*; do
      [ -f "$_x" ] || continue
      if [ -z "$_xa" ] || [ "$_x" -nt "$_xa" ]; then _xa=$_x; fi
    done
  fi
  if [ -z "$_xa" ] && [ -f "$HOME/.Xauthority" ]; then _xa=$HOME/.Xauthority; fi
  if [ -n "$_xa" ]; then printf '%s' "$_xa"; fi
  return 0
}

session_find() {  # -> SESS_TYPE SESS_DISPLAY_RAW SESS_RUNTIME of this user's first active x11/wayland session
  SESS_TYPE=""; SESS_DISPLAY_RAW=""; SESS_RUNTIME=""
  _lc=${DICTATE_LOGINCTL-loginctl}
  [ -n "$_lc" ] || return 1                   # an empty value disables discovery (tests, a deliberately odd host)
  have_cmd "$_lc" || return 1
  _me=$(id -un 2>/dev/null) || return 1
  [ -n "$_me" ] || return 1
  for _sid in $(lc_run list-sessions --no-legend | sed -n 's/^[[:space:]]*\([0-9][0-9]*\)[[:space:]].*/\1/p'); do
    _info=$(lc_run show-session "$_sid" -p Name -p Type -p Active -p State -p Display -p RuntimePath)
    [ "$(lc_field "$_info" Name)" = "$_me" ] || continue      # this user's sessions only, never another user's
    _type=$(lc_field "$_info" Type)
    case "$_type" in x11|wayland) ;; *) continue ;; esac      # a tty/manager session can show no window
    [ "$(lc_field "$_info" Active)" = yes ] || continue
    case "$(lc_field "$_info" State)" in ""|active) ;; *) continue ;; esac
    SESS_TYPE=$_type
    SESS_DISPLAY_RAW=$(lc_field "$_info" Display)             # logind often leaves this empty (see below)
    SESS_RUNTIME=$(lc_field "$_info" RuntimePath)
    return 0
  done
  return 1
}

session_display_env() {  # -> SESS_DISPLAY SESS_WAYLAND SESS_RUNTIME: the display an environment without one must add
  # 0 when there is something to fall back to (the three values may all be empty when this process already had a
  # display); 1 when this user has no active graphical session — the caller then fails honestly instead of
  # pretending it started something.
  SESS_DISPLAY=""; SESS_WAYLAND=""; SESS_RUNTIME=""
  if [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; then return 0; fi   # ours already: nothing to discover
  session_find || return 1
  _rt=${XDG_RUNTIME_DIR:-$SESS_RUNTIME}
  if [ -n "$SESS_DISPLAY_RAW" ]; then
    SESS_DISPLAY=$SESS_DISPLAY_RAW
  elif [ "$SESS_TYPE" = x11 ]; then
    SESS_DISPLAY=:0                          # an x11 session always has one; logind just did not report it
  elif _xd=$(x11_socket_display); then
    SESS_DISPLAY=$_xd                        # wayland: XWayland's socket, the only display xdotool can use
  fi
  if [ "$SESS_TYPE" = wayland ] && [ -n "$_rt" ]; then
    _wl=""
    for _w in "$_rt"/wayland-*; do
      [ -e "$_w" ] || continue
      case "$_w" in *.lock) continue ;; esac                    # wayland-1.lock is the lock file, not the socket
      if [ -z "$_wl" ] || [ "$_w" -nt "$_wl" ]; then _wl=$_w; fi  # newest: the compositor's current socket
    done
    if [ -n "$_wl" ]; then SESS_WAYLAND=${_wl##*/}; fi
  fi
  if [ -n "${XDG_RUNTIME_DIR:-}" ]; then SESS_RUNTIME=""; fi    # the helper's own is the truth
  [ -n "$SESS_DISPLAY$SESS_WAYLAND" ]
}

apply_session_env() {  # -> APPLIED_SESS (what was exported); 1 = no display to use (SESS_TYPE says why)
  # The helper is a systemd user service: it comes back after a reboot with no DISPLAY/WAYLAND_DISPLAY. Everything
  # that opens a window on the owner's desktop (the app, `systemsettings kcm_keys`, and whatever they spawn:
  # wtype, xdotool, notify-send) needs the same session display, so it is discovered and **exported** here, once.
  APPLIED_SESS=""
  session_display_env || return 1
  if [ -n "$SESS_DISPLAY" ]; then DISPLAY=$SESS_DISPLAY; export DISPLAY; APPLIED_SESS="DISPLAY=$SESS_DISPLAY"; fi
  if [ -n "$SESS_WAYLAND" ]; then
    WAYLAND_DISPLAY=$SESS_WAYLAND; export WAYLAND_DISPLAY
    APPLIED_SESS="${APPLIED_SESS:+$APPLIED_SESS }WAYLAND_DISPLAY=$SESS_WAYLAND"
  fi
  if [ -n "$SESS_RUNTIME" ]; then XDG_RUNTIME_DIR=$SESS_RUNTIME; export XDG_RUNTIME_DIR; fi
  if [ -n "$SESS_DISPLAY" ] && [ -z "${XAUTHORITY:-}" ]; then
    _xa=$(xauth_file "${XDG_RUNTIME_DIR:-$SESS_RUNTIME}")
    if [ -n "$_xa" ]; then
      XAUTHORITY=$_xa; export XAUTHORITY
      APPLIED_SESS="$APPLIED_SESS${APPLIED_SESS:+ }XAUTHORITY=$_xa"
    fi
  fi
  return 0
}

start_app() {
  if [ ! -x "$BIN" ]; then
    die "Couldn't start Whisper Dictate — $(pretty "$BIN") is not installed."
  fi
  _p=$(running_pid)
  if [ -n "$_p" ]; then
    if [ "$1" = settings ]; then
      # The card's Open app button is only shown while the app runs, so "already running" must not swallow the
      # request (QA, 31 Oct: the new single-key row says "Change it in Whisper Dictate → Settings" and nothing
      # opened). The app is a single instance: `--settings` is a verb forwarded over its own command socket and
      # the CLI exits — not a second app. A forward nobody answers is reported, never silently claimed.
      if "$BIN" --settings >>"$LOGF" 2>&1 </dev/null; then
        note "opened Settings in the running app (pid $_p)"
        return 0
      fi
      die "Couldn't open Whisper Dictate's Settings — the running app (pid $_p) didn't answer. Last lines of $(pretty "$LOGF"): $(log_tail)"
    fi
    note "already running (pid $_p)"; return 0
  fi
  # No display in this process? Ask logind for this user's active graphical session and start the app there.
  if ! apply_session_env; then
    if [ -n "$SESS_TYPE" ]; then
      die "Couldn't start Whisper Dictate — found the $SESS_TYPE session but not its display (no X socket and no wayland socket in ${XDG_RUNTIME_DIR:-the session runtime dir})."
    fi
    die "Couldn't start Whisper Dictate — no active graphical session found for $(id -un 2>/dev/null) (log in on this machine's desktop, then try again)."
  fi
  if [ -n "$APPLIED_SESS" ]; then
    note "no display in the helper's environment; using the active $SESS_TYPE session ($APPLIED_SESS)"
  fi
  ensure_dir "$STATE"
  _args=""
  if [ "$1" = settings ]; then _args="--settings"; fi
  # KDE files a GlobalShortcuts app under the systemd unit it runs in (11 Nov: started from a terminal, the shortcuts
  # landed under Konsole; from the helper they'd land under the helper). So the app gets its own app unit,
  # app-whisper\x2ddictate@….service — the same id KDE's autostart gives it — when a user manager is there.
  # Test hook: DICTATE_SYSTEMD_RUN ("" = never; the setsid path below).
  _srun=${DICTATE_SYSTEMD_RUN-systemd-run}
  if [ -n "$_srun" ] && have_cmd "$_srun" && run_short 3 systemctl --user show-environment >/dev/null 2>&1; then
    _unit="app-whisper\\x2ddictate@$(date +%s)$$.service"
    # One argv word per -E value (set --), so a path with a space or a glob character can't split the command.
    set -- --user --quiet --collect --unit="$_unit" -E "WD_LOG=$LOGF"
    for _v in DISPLAY WAYLAND_DISPLAY XDG_RUNTIME_DIR DBUS_SESSION_BUS_ADDRESS XDG_CURRENT_DESKTOP XDG_SESSION_TYPE \
        XDG_SESSION_DESKTOP DESKTOP_SESSION XDG_DATA_HOME XDG_CONFIG_HOME XDG_STATE_HOME HOME PATH LANG; do
      eval "_val=\${$_v-}"
      [ -n "$_val" ] && set -- "$@" -E "$_v=$_val"
    done
    set -- "$@" /bin/sh -c 'exec "$0" "$@" >>"$WD_LOG" 2>&1 </dev/null' "$BIN"
    [ -n "$_args" ] && set -- "$@" "$_args"
    if "$_srun" "$@" >>"$LOGF" 2>&1; then
      rm -f "$PIDF" 2>/dev/null || true              # systemd owns it; the app writes its own pid file
      sleep 1
      if run_short 3 systemctl --user is-active --quiet "$_unit" || [ -n "$(running_pid)" ]; then
        note "started (unit $_unit)"
        return 0
      fi
      die "Couldn't start Whisper Dictate — it exited at once. Last lines of $(pretty "$LOGF"): $(log_tail)"
    fi
    note "systemd-run refused the app unit; starting it directly"
  fi
  # Detached: its own session, no terminal; DISPLAY / WAYLAND_DISPLAY / XDG_RUNTIME_DIR are inherited (from above
  # when the helper had none) so the pill, the tray and the typing land in this session.
  if have_cmd setsid; then
    setsid "$BIN" $_args >>"$LOGF" 2>&1 </dev/null &
  else
    "$BIN" $_args >>"$LOGF" 2>&1 </dev/null &
  fi
  _pid=$!
  echo "$_pid" > "$PIDF" 2>/dev/null || true
  sleep 0.4
  if ! kill -0 "$_pid" 2>/dev/null && [ -z "$(running_pid)" ]; then
    # W1: a display was in place (this process's own, or the one just discovered), so "no display" cannot be the
    # explanation any more: the app really died at launch. Say so, with the end of its log — never the old
    # "no window yet (no display attached)" success.
    rm -f "$PIDF" 2>/dev/null || true
    die "Couldn't start Whisper Dictate — it exited at once. Last lines of $(pretty "$LOGF"): $(log_tail)"
  fi
  note "started (pid $_pid)"
}

log_tail() {  # -> the last 3 lines of the app's log (one line, for an ERROR message)
  if [ ! -f "$LOGF" ]; then printf '(no log yet)'; return 0; fi
  tail -n 3 "$LOGF" 2>/dev/null | tr '\n' ' ' | sed 's/  */ /g; s/ $//' | cut -c 1-400
}


step_start() { start_app ""; }

kde_settings_cmd() {  # the KDE shortcut editor, if this machine has one (test hook: DICTATE_KDE_SETTINGS)
  if [ -n "${DICTATE_KDE_SETTINGS+set}" ]; then printf '%s' "$DICTATE_KDE_SETTINGS"; return 0; fi
  for _c in systemsettings kcmshell6 systemsettings5; do
    if have_cmd "$_c"; then printf '%s' "$_c"; return 0; fi
  done
  return 0
}

step_open() {  # the card's manual fallback: KDE's own shortcut editor; spawned detached, then checked
  _kde=$(kde_settings_cmd)
  if [ -z "$_kde" ]; then
    die "Couldn't open the shortcut settings — systemsettings isn't installed."
  fi
  # W7: the helper comes back from a reboot without a display, and the editor is pointless to spawn into nothing
  # (it exited at once and the step still claimed it had opened). Same session discovery as Start.
  if ! apply_session_env; then
    if [ -n "$SESS_TYPE" ]; then
      die "Couldn't open the shortcut settings — found the $SESS_TYPE session but not its display (no X socket and no wayland socket in ${XDG_RUNTIME_DIR:-the session runtime dir}). Open System Settings → Shortcuts yourself."
    fi
    die "Couldn't open the shortcut settings — no active graphical session found for $(id -un 2>/dev/null). Open System Settings → Shortcuts yourself."
  fi
  # Detached: its own session, output discarded, and the step returns as soon as it is spawned (a settings
  # window stays open until the owner closes it). DISPLAY / WAYLAND_DISPLAY / XDG_RUNTIME_DIR were exported above.
  if have_cmd setsid; then
    setsid "$_kde" kcm_keys >/dev/null 2>&1 </dev/null &
  else
    "$_kde" kcm_keys >/dev/null 2>&1 </dev/null &
  fi
  _pid=$!
  sleep 0.4
  if ! kill -0 "$_pid" 2>/dev/null; then
    # Gone already: either it handed the window to a running instance (exit 0 — opened) or it failed to open a
    # window at all. Never claim success without asking.
    wait "$_pid" 2>/dev/null
    _rc=$?
    if [ "$_rc" != 0 ]; then
      die "Couldn't open the shortcut settings — $_kde kcm_keys exited with status $_rc (is a display available to the helper?). Open System Settings → Shortcuts yourself."
    fi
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
  # Design #48 C2: the mode in force (the file is the truth), whether hold is possible on this machine at all, and
  # who owns the two chords right now — the listener (hold), KDE (toggle, chorded hidden entry), or nobody (off).
  _smode=$(state_field mode)
  case "$_smode" in hold|toggle) ;; *) _smode=$DEFAULT_SHORTCUT_MODE ;; esac
  _hok=0; hold_available && _hok=1
  listener_json
  # `chords_owned: listener` only while the listener really reads the keyboard: in hold mode with a failed or
  # not-yet-started listener nobody owns the chords (KDE let go, this app isn't listening), and claiming otherwise
  # would tell the card a key works that does not.
  _owned=none
  if [ "$_smode" = hold ]; then
    case "$LISTENER_JSON" in
      *"\"state\": \"ready\""*) _owned=listener ;;
    esac
  elif chord_grammar_ok "$(existing_chord "$DENTRY")"; then
    _owned=kde
  fi
  # `shortcuts` is the shortcut in force: the chord, or the app's single key when one is set. A lone modifier is
  # never KDE's (KGlobalAccel cannot bind it), so the app's listener owns it in BOTH modes and the card must show
  # it — on the Mac the installer publishes the key in the same field, and the web renders both the same way. It
  # only replaces the chord while the two hidden entries exist (the turn_off gate): a turned-off app owns no key.
  # `chords` is additive: the card's editor posts a chord back, and the Linux API refuses a single key as one
  # (host.valid_chord("RightCtrl") is false -> 422), so the editor cannot reuse `shortcuts` once a key is in force.
  read_stored_shortcuts
  _pd=$(published_chord "$DENTRY" "$STORED_CHORD_D"); _pt=$(published_chord "$TENTRY" "$STORED_CHORD_T")
  # `chords` must follow what is INSTALLED: in Press mode an owner can change the chord in KDE's own editor (a
  # supported flow), and posting the stale file value back would silently revert his change (review W1). The file is
  # the fallback — `published_chord` already prefers it in hold mode (the entries carry no chord there), and
  # `turn_off` deletes the entries but keeps the pair for the next Enable, so `chords` still names it.
  _cd=${_pd:-$STORED_CHORD_D}; _ct=${_pt:-$STORED_CHORD_T}
  # P8.1 items 3/4: the Press-mode Edit / Assistant chords. In force = the entry's chord (none once the entry is gone
  # or in hold mode, where the listener owns the key and shortcuts.json is the record); `chords` = what is stored.
  _pe=$(existing_chord "$EENTRY"); chord_grammar_ok "$_pe" || _pe=""
  _pa=$(existing_chord "$AENTRY"); chord_grammar_ok "$_pa" || _pa=""
  _ce=$(extra_chord edit "$EENTRY" "$DEFAULT_E"); _ca=$(extra_chord assistant "$AENTRY" "$DEFAULT_A")
  if [ "$_smode" = hold ]; then _pe=$_ce; _pa=$_ca; fi
  # PREVIEW (P8.1 item 5): "Show words while speaking", default on; the app re-reads dictate.conf itself.
  _prev=true
  if read_conf_value PREVIEW; then
    case "$(printf '%s' "$CONF_VALUE" | tr 'A-Z' 'a-z')" in 0|off|false|no) _prev=false ;; esac
  fi
  _sd=$_pd; _st=$_pt
  if [ -f "$DENTRY" ] && [ -f "$TENTRY" ]; then
    _sk=$(single_key_canon "$STORED_KEY_D"); [ -n "$_sk" ] && _sd=$_sk
    _sk=$(single_key_canon "$STORED_KEY_T"); [ -n "$_sk" ] && _st=$_sk
  fi
  # Review W6: a published chord the app would refuse is still published as it is; `refused` says why, so the card
  # can ask the owner to pick another (the app's listener reads it as the default meanwhile). It reads the value in
  # force, so a single key (never refused) does not report the chord it replaced as a problem.
  _refused=""
  if _rw=$(chord_refusal "$_sd"); then _refused="\"dictate\": $(jstr "$_rw")"; fi
  if _rw=$(chord_refusal "$_st"); then _refused="${_refused:+$_refused, }\"translate\": $(jstr "$_rw")"; fi
  printf '{"installed": %s, "version": %s, "running": %s, "autostart": %s, "shortcuts": {"dictate": %s, "translate": %s, "edit": %s, "assistant": %s}, "chords": {"dictate": %s, "translate": %s, "edit": %s, "assistant": %s}, "preview": {"enabled": %s}, "refused": {%s}, "kde_ok": %s, "app_url": %s, "detected_at": "%s", "translate_target": "%s", "kde_settings": %s, "shortcut_mode": %s, "hold_available": %s, "chords_owned": %s, "listener": %s}\n' \
    "$(jbool $_inst)" "$(jstr "$_ver")" "$(jbool $_run)" "$(jbool $_auto)" \
    "$(jstr "$_sd")" "$(jstr "$_st")" "$(jstr "$_pe")" "$(jstr "$_pa")" "$(jstr "$_cd")" "$(jstr "$_ct")" \
    "$(jstr "$_ce")" "$(jstr "$_ca")" "$_prev" "$_refused" "$(jbool $_kde)" \
    "$(jstr "$APP_URL_EFFECTIVE")" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$TRANSLATE_TARGET" "$(jbool $_kdeset)" \
    "$(jstr "$_smode")" "$(jbool $_hok)" "$(jstr "$_owned")" "$LISTENER_JSON"
}

listener_json() {  # -> LISTENER_JSON: the app's listener health, only when it belongs to the app that is running
  # The app writes listener.json on every listener start/stop/failure; a record from an earlier run (or from a
  # process that is no longer there) must never be shown as if hold mode were live.
  LISTENER_JSON='{"state": "off", "devices": 0, "reason": "the app is not running"}'
  _lj_app=$(running_pid)
  [ -n "$_lj_app" ] || return 0
  if [ ! -f "$LISTENER" ]; then
    LISTENER_JSON='{"state": "off", "devices": 0, "reason": "the listener has not started yet"}'
    return 0
  fi
  _lj_pid=$(sed -n 's/.*"pid"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$LISTENER" 2>/dev/null | head -n 1)
  if [ "$_lj_pid" != "$_lj_app" ]; then
    LISTENER_JSON='{"state": "off", "devices": 0, "reason": "from an earlier run"}'
    return 0
  fi
  _lj_state=$(sed -n 's/.*"state"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$LISTENER" 2>/dev/null | head -n 1)
  case "$_lj_state" in ready|off|no-permission|failed) ;; *) _lj_state=off ;; esac
  _lj_dev=$(sed -n 's/.*"devices"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' "$LISTENER" 2>/dev/null | head -n 1)
  case "${_lj_dev:-}" in ''|*[!0-9]*) _lj_dev=0 ;; esac
  _lj_reason=$(sed -n 's/.*"reason"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$LISTENER" 2>/dev/null | head -n 1)
  LISTENER_JSON="{\"state\": $(jstr "$_lj_state"), \"devices\": $_lj_dev, \"reason\": $(jstr "$_lj_reason")}"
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
      packages) step_packages ;;
      permission) step_permission ;;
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
      "autostart=$AUTOSTART" "config=$CONF" "state=$STATE" "shortcuts=$SHORTCUTS" "listener=$LISTENER" \
      "input=$INPUT_DIR" "source=$SRC" "kbuildsycoca6=$KDESYCO" ;;
  *)
    echo "usage: $0 step <mode> <step> | status | start [--settings] | stop | layout" >&2; exit 2 ;;
esac
