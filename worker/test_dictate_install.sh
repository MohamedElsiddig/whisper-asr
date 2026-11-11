#!/bin/sh
# Tests for worker/dictate-install.sh (change 42i, P8 · dictation setup card), driven through the real
# worker/host-helper.sh like the app drives it. Everything runs in a scratch dir with a temp HOME and temp
# XDG dirs, a fake source tree in place of dictate/linux (the GTK app is another agent's stage) and a stub
# kbuildsycoca6, so nothing is installed and the owner's ~/.local, ~/.config and ~/.local/state are never
# touched. The real kbuildsycoca6 is never run against a throwaway HOME (it would rewrite the owner's KDE
# menu cache): DICTATE_KBUILDSYCOCA points at a recorder.
#   sh worker/test_dictate_install.sh        (also run at the end of sh worker/test_host_helper.sh)
set -u
DIR=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$DIR/.." && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/dictate-install.XXXXXX")
PASS=0; FAIL=0
H="$T/repo/run/helper"
BASEPATH=$PATH

kill_apps() {
  for p in $(pgrep -f -- "$T/home/.local/bin/whisper-dictate" 2>/dev/null); do kill -TERM "$p" 2>/dev/null; done
  sleep 0.2
  for p in $(pgrep -f -- "$T/home/.local/bin/whisper-dictate" 2>/dev/null); do kill -KILL "$p" 2>/dev/null; done
}
cleanup_all() {
  [ -f "$T/repo/run/helper.pid" ] && kill "$(cat "$T/repo/run/helper.pid")" 2>/dev/null
  kill_apps
  for p in ${XSOCK_PIDS:-}; do kill "$p" 2>/dev/null; done
  sleep 0.2
  rm -rf "$T"
}
trap cleanup_all EXIT

ok() { PASS=$((PASS + 1)); echo "ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL $1"; [ -n "${2:-}" ] && echo "     $2"; }
check() { if eval "$2"; then ok "$1"; else bad "$1" "${3:-}"; fi; }   # test code only: fixed expressions
wait_for() {  # seconds command...
  n=$(( $1 * 10 )); shift
  while [ "$n" -gt 0 ]; do "$@" && return 0; sleep 0.1; n=$((n - 1)); done; return 1
}
has() { grep -q -- "$2" "$1" 2>/dev/null; }
status_is() { has "$H/status/$1.json" "\"status\": \"$2\", \"steps\""; }
done_any() { status_is "$1" done || status_is "$1" failed || status_is "$1" cancelled; }
act() {  # id action json-extra (the request the app would write)
  mkdir -p "$H/requests"
  printf '{"id":"%s","action":"%s"%s}' "$1" "$2" "${3:-}" > "$H/requests/.$1.tmp"
  mv "$H/requests/.$1.tmp" "$H/requests/$1.json"
}
helper() { sh "$T/repo/worker/host-helper.sh" "$@"; }

# --- a scratch repo, a fake dictate/linux source, a stub setup.sh and a recording kbuildsycoca6 ---
mkdir -p "$T/repo/worker" "$T/bin" "$T/src/icons" "$T/home"
cp "$DIR/host-helper.sh" "$DIR/dictate-install.sh" "$T/repo/worker/"
printf '#!/bin/sh\nexit 0\n' > "$T/repo/worker/stub-setup.sh"
cat > "$T/src/whisper-dictate" <<'EOF'
#!/bin/sh
# fake Whisper Dictate: remembers how it was started, then stays alive like the GTK app does
VERSION="1.2"
echo "$*" >> "$FAKE_APP_LOG"
echo "DISPLAY=${DISPLAY:-}" >> "$FAKE_APP_ENV"
echo "WAYLAND_DISPLAY=${WAYLAND_DISPLAY:-}" >> "$FAKE_APP_ENV"
echo "XAUTHORITY=${XAUTHORITY:-}" >> "$FAKE_APP_ENV"
echo "XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-}" >> "$FAKE_APP_ENV"
echo $$ > "$FAKE_APP_PIDF"
sleep 60
EOF
chmod +x "$T/src/whisper-dictate"
printf '# shared recorder/POST/vocabulary code\n' > "$T/src/dictate_core.py"
printf '# KDE portal spike (optional module)\n' > "$T/src/paste_portal.py"
printf '# hold to talk: the /dev/input listener (optional module)\n' > "$T/src/dictate_evdev.py"
printf '#!/bin/sh\necho fake headless take\n' > "$T/src/dictate.sh"
chmod +x "$T/src/dictate.sh"
printf '<svg xmlns="http://www.w3.org/2000/svg"/>\n' > "$T/src/icons/whisper-dictate-idle-symbolic.svg"
cp "$ROOT/dictate/linux/dictate.conf.example" "$T/src/dictate.conf.example"
cat > "$T/bin/kbuildsycoca6" <<'EOF'
#!/bin/sh
echo "sycoca" >> "$FAKE_SEQ"
echo "sycoca $*" >> "$FAKE_SYCOCA_CALLS"
EOF
chmod +x "$T/bin/kbuildsycoca6"

# --- the KGlobalAccel rebind's tools (never the real ones: they would rewrite the owner's live shortcuts) ---
# The installer pushes a changed chord through KGlobalAccel's D-Bus API, because X-KDE-Shortcuts + kbuildsycoca6
# only set an entry's *default* and a running KGlobalAccel keeps the keys it already holds. Every stub appends one
# line to FAKE_SEQ, so a test can assert the exact sequence; setShortcut also remembers the key it was given so
# shortcutKeys can answer with it (the read-back).
cat > "$T/bin/dbus-send" <<'EOF'
#!/bin/sh
# Bus detection (read-only NameHasOwner): the answer is what tells a helper with no desktop variables that KDE is
# the session. FAKE_KDE_BUS=0 models a session bus with no KDE on it.
case "$*" in
  *NameHasOwner*)
    name=$(printf '%s' "$*" | sed -n 's/.*string:\([^ ]*\).*/\1/p')
    echo "dbus NameHasOwner $name" >> "${FAKE_SEQ:?}"
    case "${FAKE_KDE_BUS:-1}" in 0) echo "   boolean false" ;; *) echo "   boolean true" ;; esac
    exit 0 ;;
esac
method=$(printf '%s' "$*" | sed -n 's/.*org\.kde\.KGlobalAccel\.\([A-Za-z]*\).*/\1/p')
entry=$(printf '%s' "$*" | sed -n 's/.*array:string:\([^,]*\),.*/\1/p')
key=$(printf '%s' "$*" | sed -n 's/.*array:int32:\([0-9][0-9]*\).*/\1/p')
if [ -n "${key:-}" ]; then echo "dbus $method $entry $key" >> "${FAKE_SEQ:?}"
elif [ -n "${entry:-}" ]; then echo "dbus $method $entry" >> "${FAKE_SEQ:?}"
else echo "dbus $method" >> "${FAKE_SEQ:?}"; fi
case "$method" in
  setShortcut)
    # design #48 C2: the order record — what shortcuts.json says at the instant of the call, so a test can prove
    # `mode: hold` is never published before the release is confirmed.
    _mode=$(sed -n 's/.*"mode"[[:space:]]*:[[:space:]]*"\([a-z]*\)".*/\1/p' "${FAKE_SHORTCUTS:-/nonexistent}" 2>/dev/null | head -n 1)
    echo "$entry $key mode=${_mode:-none}" >> "${FAKE_ORDER:?}"
    # FAKE_DBUS_SET_RC models a KGlobalAccel that refuses the call (an error reply): the release cannot be confirmed.
    if [ "${FAKE_DBUS_SET_RC:-0}" != 0 ] && [ "${key:-0}" = 0 ]; then
      echo "Error org.freedesktop.DBus.Error.Failed: fake refusal" >&2
      exit "${FAKE_DBUS_SET_RC}"
    fi
    # FAKE_DBUS_SET_UNKNOWN=1 models the moment after a fresh install, when KGlobalAccel has not re-read the new
    # entries yet and answers NoSuchComponent (measured live on KWin 6.8.1): an action it does not know holds
    # nothing, so that must count as released.
    if [ "${FAKE_DBUS_SET_UNKNOWN:-0}" = 1 ] && [ "${key:-0}" = 0 ]; then
      echo "Error org.kde.kglobalaccel.NoSuchComponent: fake unknown action" >&2
      exit 1
    fi
    # FAKE_DBUS_SET_REFUSALS=n: the entry's action is not in KGlobalAccel's table yet, so the first n non-zero sets
    # are accepted with an empty reply and bind nothing — measured live on KWin 6.8.1 (2026-10-27) after turn_off
    # deleted the .desktop entries: no D-Bus error, no key, until KGlobalAccel had re-read the entries.
    # FAKE_DBUS_REFUSE_MATCH=regex: entries whose name matches never take a key (an extra KDE keeps dropping).
    if [ -n "${FAKE_DBUS_REFUSE_MATCH:-}" ] && [ "${key:-0}" != 0 ] && printf '%s' "$entry" | grep -Eq "$FAKE_DBUS_REFUSE_MATCH"; then
      : > "${FAKE_DBUS_KEYS:?}/$entry"
      printf '   array [\n   ]\n'
      exit 0
    fi
    _r=$(cat "${FAKE_DBUS_KEYS:?}/$entry.refusals" 2>/dev/null || echo 0)
    if [ "${FAKE_DBUS_SET_REFUSALS:-0}" -gt 0 ] && [ "${key:-0}" != 0 ] && [ "$_r" -lt "$FAKE_DBUS_SET_REFUSALS" ]; then
      printf '%s' "$((_r + 1))" > "$FAKE_DBUS_KEYS/$entry.refusals"
      : > "$FAKE_DBUS_KEYS/$entry"               # the action is not there: it holds no key at all
      printf '   array [\n   ]\n'
      exit 0
    fi
    held=""
    if [ "${key:-0}" != 0 ]; then
      held=$(grep -l "^${key}$" "${FAKE_DBUS_KEYS:?}"/* 2>/dev/null | grep -v "^$FAKE_DBUS_KEYS/$entry$" | head -n 1)
    fi
    if [ -n "$held" ]; then            # KGlobalAccel drops a key another entry still holds
      : > "$FAKE_DBUS_KEYS/$entry"
      printf '   array [\n   ]\n'
    else
      printf '%s' "$key" > "$FAKE_DBUS_KEYS/$entry"
      printf '   array [\n      int32 %s\n   ]\n' "$key"
    fi ;;
  shortcutKeys)
    _k=$(cat "${FAKE_DBUS_KEYS:?}/$entry" 2>/dev/null)
    [ -n "$_k" ] && printf '   array [\n      int32 %s\n   ]\n' "$_k" ;;
esac
exit 0
EOF
chmod +x "$T/bin/dbus-send"
cat > "$T/bin/kwriteconfig6" <<'EOF'
#!/bin/sh
groups=""; key=""; value=""; delete=0
while [ $# -gt 0 ]; do
  case "$1" in
    --group) groups="$groups${groups:+][}${2:-}"; shift 2 ;;
    --key) key=${2:-}; shift 2 ;;
    --delete) delete=1; shift ;;
    *) value=$1; shift ;;
  esac
done
if [ "$delete" = 1 ]; then echo "kwrite delete $groups" >> "${FAKE_SEQ:?}"
else echo "kwrite $key=$value $groups" >> "${FAKE_SEQ:?}"; fi
exit 0
EOF
chmod +x "$T/bin/kwriteconfig6"
cat > "$T/bin/kreadconfig6" <<'EOF'
#!/bin/sh
groups=""; key=""
while [ $# -gt 0 ]; do
  case "$1" in
    --group) groups="$groups${groups:+][}${2:-}"; shift 2 ;;
    --key) key=${2:-}; shift 2 ;;
    *) shift ;;
  esac
done
echo "kread $groups $key" >> "${FAKE_SEQ:?}"
line=$(grep -F "[$groups]" -A1 "${FAKE_KGSRC:?}" 2>/dev/null | sed -n 's/^_launch=//p' | head -n 1)
printf '%s\n' "${line:-none}"
EOF
chmod +x "$T/bin/kreadconfig6"

export HOME="$T/home"
export XDG_DATA_HOME="$T/home/.local/share" XDG_CONFIG_HOME="$T/home/.config" XDG_STATE_HOME="$T/home/.local/state"
export DICTATE_SYSTEMD_RUN=""            # never start a real systemd unit from a test (its own case sets a fake)
export XDG_RUNTIME_DIR="$T/run"          # never the owner's /run/user/…: the real app's pid file lives there
mkdir -p "$T/run"
# The rebind path only runs when a session bus looks reachable. Every tool it would talk to is a stub, so a
# dummy address is enough — the real session bus address is deliberately not inherited.
export DBUS_SESSION_BUS_ADDRESS="unix:path=$T/run/bus"
unset DISPLAY WAYLAND_DISPLAY XAUTHORITY   # nothing here may try to open a window or use the owner's X cookie
# The desktop is stated explicitly, so the suite does not depend on where it runs. Through the helper there are no
# desktop variables at all — that is the case the "helper env" blocks below recreate with `env -u`.
export XDG_CURRENT_DESKTOP=KDE

# --- the owner's graphical session: a stub loginctl, so no test ever asks the real one or touches a display ---
# worker/dictate-install.sh falls back to `loginctl` when its own environment has no DISPLAY/WAYLAND_DISPLAY (that
# is how the helper comes back from a reboot as a systemd user service). The stub answers from fixture files.
mkdir -p "$T/xsock"                      # empty: the host's real /tmp/.X11-unix must never leak into a test
cat > "$T/bin/loginctl" <<'EOF'
#!/bin/sh
# stub loginctl: every call is recorded; list-sessions and show-session answer from the fixture files
echo "$*" >> "${FAKE_LOGINCTL_CALLS:?}"
case "${1:-}" in
  list-sessions) cat "${FAKE_LOGINCTL_FIXTURE:?}.list" 2>/dev/null ;;
  show-session) cat "${FAKE_LOGINCTL_FIXTURE:?}.${2:-}" 2>/dev/null ;;
esac
exit 0
EOF
chmod +x "$T/bin/loginctl"
export DICTATE_LOGINCTL="$T/bin/loginctl" FAKE_LOGINCTL_CALLS="$T/loginctl.calls"
export FAKE_LOGINCTL_FIXTURE="$T/sessions" DICTATE_X11_SOCKETS="$T/xsock"
: > "$FAKE_LOGINCTL_CALLS"
session_fixture() {  # [type] [display] [active] [state]: what the stub loginctl reports for session 2
  printf ' 2 1000 %s seat0 tty2 user tty2 no -\n' "$(id -un)" > "$FAKE_LOGINCTL_FIXTURE.list"
  printf 'Name=%s\nType=%s\nActive=%s\nState=%s\nDisplay=%s\nRuntimePath=%s\n' \
    "$(id -un)" "${1-wayland}" "${3-yes}" "${4-active}" "${2-:0}" "$XDG_RUNTIME_DIR" > "$FAKE_LOGINCTL_FIXTURE.2"
}
session_fixture                          # default: an active wayland session on :0, like this machine's
export HELPER_SETUP_SH="$T/repo/worker/stub-setup.sh" HELPER_DICTATE_SH="$T/repo/worker/dictate-install.sh"
export HELPER_POLL_SEC=0.2 DICTATE_SRC="$T/src" DICTATE_KBUILDSYCOCA="$T/bin/kbuildsycoca6"
export DICTATE_DBUS_SEND="$T/bin/dbus-send" DICTATE_KWRITECONFIG="$T/bin/kwriteconfig6" \
  DICTATE_KREADCONFIG="$T/bin/kreadconfig6"
export FAKE_SEQ="$T/seq" FAKE_DBUS_KEYS="$T/dbus.keys" FAKE_KGSRC="$T/kglobalshortcutsrc"
export FAKE_ORDER="$T/dbus.order" FAKE_SHORTCUTS="$T/home/.local/state/whisper-asr/shortcuts.json"
: > "$FAKE_ORDER"
export FAKE_APP_LOG="$T/app.log" FAKE_APP_PIDF="$T/app.pid" FAKE_SYCOCA_CALLS="$T/sycoca.calls"
export FAKE_APP_ENV="$T/app.env"
unset RUN_DIR
mkdir -p "$FAKE_DBUS_KEYS"
: > "$FAKE_APP_LOG"; : > "$FAKE_SYCOCA_CALLS"; : > "$FAKE_APP_ENV"
: > "$FAKE_SEQ"; : > "$FAKE_KGSRC"

# --- nothing here may ever install a package ---
# Enable now starts with the system-packages step. Every package manager is a recorder stub that is FIRST on PATH
# (a real one is never reachable by name), and the step is dry-run for the whole file, so the helper-driven cases
# print the command instead of running it. Cases that do exercise a real run point the step at their own stub
# manager/elevator and set DICTATE_PKG_DRY_RUN=0 for that one call.
export DICTATE_PKG_DRY_RUN=1
mkdir -p "$T/pkg"
cat > "$T/pkg/manager" <<'EOF'
#!/bin/sh
echo "${0##*/} $*" >> "${FAKE_PKG_CALLS:?}"
exit "${FAKE_PKG_RC:-0}"
EOF
chmod +x "$T/pkg/manager"
for m in pacman apt-get dnf zypper; do cp "$T/pkg/manager" "$T/pkg/$m"; done
chmod +x "$T/pkg/pacman" "$T/pkg/apt-get" "$T/pkg/dnf" "$T/pkg/zypper"
export FAKE_PKG_CALLS="$T/pkg.calls"
: > "$FAKE_PKG_CALLS"
export PATH="$T/pkg:$BASEPATH"
check "package managers: every one resolves to the stub (a real one can never be run by this file)" \
  'for m in pacman apt-get dnf zypper; do [ "$(command -v "$m")" = "$T/pkg/$m" ] || exit 1; done' \
  "pacman=$(command -v pacman) apt-get=$(command -v apt-get) dnf=$(command -v dnf) zypper=$(command -v zypper)"
# a PATH of the shell tools the installer needs, so a component can be made absent without hiding /bin
mkdir -p "$T/tools"
for u in sh sed tr head cat cut date mkdir chmod mv cp rm ls sleep id wc grep tail uname dirname basename \
         timeout ps kill sort; do
  p=$(command -v "$u" 2>/dev/null) && ln -sf "$p" "$T/tools/$u"
done

# --- design #48 C2: a stub `id`, so group membership is a fixture and never this machine's ---
# The installer's hold mode needs the user in the `input` group; reading the owner's real groups would make the
# suite depend on the box it runs on. `-nG`/`-Gn` answer from FAKE_ID_GROUPS; everything else is the real id.
REAL_ID=$(command -v id)
cat > "$T/bin/id" <<EOF
#!/bin/sh
case "\${1:-}" in
  -nG|-Gn) cat "\${FAKE_ID_GROUPS:?}" 2>/dev/null ;;
  *) exec "$REAL_ID" "\$@" ;;
esac
EOF
chmod +x "$T/bin/id"
export FAKE_ID_GROUPS="$T/groups"
printf 'realuser wheel\n' > "$FAKE_ID_GROUPS"       # no `input`: hold is not available unless a case says so
# ... and an empty device folder, so nothing here ever opens the owner's keyboards
export DICTATE_INPUT_DIR="$T/input"
mkdir -p "$DICTATE_INPUT_DIR"
export PATH="$T/bin:$PATH"

cat > "$T/langcheck.py" <<'PYEOF'
"""The five dictation language lists must not drift (change 42i): same 26 codes, same English names."""
import ast
import pathlib
import re
import sys

root = pathlib.Path(sys.argv[1])


def py_assign(rel, name):
    tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise SystemExit(f"{rel}: no module-level {name}")


sh = (root / "worker/dictate-install.sh").read_text(encoding="utf-8")
m = re.search(r'^TRANSLATE_TARGETS="([^"]+)"', sh, re.M)
if not m:
    raise SystemExit("worker/dictate-install.sh: TRANSLATE_TARGETS not found")
sh_codes = m.group(1).split()
host_codes = list(py_assign("app/src/whisper_app/host.py", "TRANSLATE_TARGETS"))
api_names = py_assign("app/src/whisper_app/translate.py", "NAMES")
core_codes = list(py_assign("dictate/linux/dictate_core.py", "TRANSLATE_TARGETS"))
core_names = py_assign("dictate/linux/dictate_core.py", "TRANSLATE_TARGET_NAMES")
web = re.findall(r'\{\s*code:\s*"([a-z]{2})",\s*name:\s*"([^"]+)"\s*\}',
                 (root / "web/src/lib/dictate.ts").read_text(encoding="utf-8"))
web_codes = [c for c, _ in web]
web_names = dict(web)

problems = []
if len(sh_codes) != 26:
    problems.append(f"installer: {len(sh_codes)} codes, expected 26")
for label, codes in (("app host.py", host_codes), ("dictate_core.py", core_codes), ("web dictate.ts", web_codes)):
    if sorted(codes) != sorted(sh_codes):
        problems.append(f"{label}: codes differ from the installer ({sorted(set(codes) ^ set(sh_codes))})")
if api_names != core_names:
    problems.append(f"translate.py names differ: {sorted(set(api_names.items()) ^ set(core_names.items()))}")
if web_names != core_names:
    problems.append(f"dictate.ts names differ: {sorted(set(web_names.items()) ^ set(core_names.items()))}")
if sorted(api_names) != sorted(sh_codes):
    problems.append("translate.py has names for codes the installer does not allow (or is missing some)")
if problems:
    print("\n".join(problems))
    sys.exit(1)
print(f"{len(sh_codes)} codes and names agree in all five places")
PYEOF

APP_BIN="$HOME/.local/bin/whisper-dictate"
SHARE="$HOME/.local/share/whisper-dictate"
APPS="$HOME/.local/share/applications"
ENTRY="$APPS/whisper-dictate.desktop"
DENTRY="$APPS/whisper-dictate-dictate.desktop"
TENTRY="$APPS/whisper-dictate-translate.desktop"
EENTRY="$APPS/whisper-dictate-edit.desktop"
AENTRY="$APPS/whisper-dictate-assistant.desktop"
AUTOSTART="$HOME/.config/autostart/whisper-dictate.desktop"
CONF="$HOME/.config/whisper-asr/dictate.conf"

start_helper() { helper start >/dev/null; wait_for 5 test -s "$H/alive"; }
stop_helper() { helper stop >/dev/null; }
fresh_home() {  # a clean slate: no app, no config, no entries (the helper must be restarted for HOME to change)
  stop_helper
  kill_apps
  rm -rf "$T/home"
  mkdir -p "$T/home"
  : > "$FAKE_APP_LOG"; : > "$FAKE_SYCOCA_CALLS"; : > "$FAKE_APP_ENV"
  : > "$FAKE_SEQ"; : > "$FAKE_KGSRC"; : > "$FAKE_ORDER"
  rm -rf "$FAKE_DBUS_KEYS"; mkdir -p "$FAKE_DBUS_KEYS"
  start_helper
}

# =========================================================== enable (fresh HOME)
fresh_home
check "the state command writes nothing into a fresh HOME" '[ ! -e "$T/home/.local" ] && [ ! -e "$T/home/.config" ]' \
  "$(ls -a "$T/home" 2>/dev/null)"
wait_for 5 test -s "$H/dictate.json"
check "dictate.json exists at helper start" '[ -s "$H/dictate.json" ] && has "$H/dictate.json" "\"installed\": false"' \
  "$(cat "$H/dictate.json" 2>/dev/null) $(cat "$H/helper.log" 2>/dev/null | tail -3)"

act dictate-en01 dictate_enable ',"app_url":"http://127.0.0.1:8010","shortcuts":{"dictate":"Meta+Alt+D","translate":"Meta+Alt+T"},"autostart":true'
wait_for 15 done_any dictate-en01
check "enable: done" 'status_is dictate-en01 done' "$(cat "$H/status/dictate-en01.json" 2>/dev/null)"
check "enable: the seven steps, in order, with the card's labels" \
  '[ "$(grep -o "\"key\": \"[a-z_]*\"" "$H/status/dictate-en01.json" | sed "s/\"key\": \"//; s/\"//" | tr "\n" " ")" = "packages permission app menu_entry shortcuts autostart start " ]' \
  "$(cat "$H/status/dictate-en01.json")"
check "enable: labels are the approved copy" 'has "$H/status/dictate-en01.json" "\"key\": \"packages\", \"label\": \"System packages\"" && has "$H/status/dictate-en01.json" "\"key\": \"permission\", \"label\": \"Keyboard access\"" && has "$H/status/dictate-en01.json" "\"key\": \"app\", \"label\": \"Whisper Dictate app\"" && has "$H/status/dictate-en01.json" "\"key\": \"menu_entry\", \"label\": \"Application menu entry\""'
check "enable: the system-packages step ran (dry run here) and installed nothing" \
  'has "$H/logs/dictate-en01.log" "system packages: " && [ ! -s "$FAKE_PKG_CALLS" ]' \
  "log: $(sed -n "/system packages/p" "$H/logs/dictate-en01.log" 2>/dev/null); calls: $(cat "$FAKE_PKG_CALLS" 2>/dev/null)"
check "enable: app installed 0755 in ~/.local/bin" '[ -x "$APP_BIN" ] && [ -f "$SHARE/dictate_core.py" ] && [ -f "$SHARE/paste_portal.py" ] && [ -f "$SHARE/icons/whisper-dictate-idle-symbolic.svg" ]'
check "enable: the hold-to-talk listener module is installed beside the core (a missing one silently drops hold mode)" \
  '[ -f "$SHARE/dictate_evdev.py" ] && [ ! -x "$SHARE/dictate_evdev.py" ]' "$(ls -l "$SHARE" 2>/dev/null)"
check "enable: dictate.sh installed next to the app (the no-display fallback looks there)" '[ -x "$HOME/.local/bin/dictate.sh" ]' "$(ls -l "$HOME/.local/bin" 2>/dev/null)"
check "enable: three menu entries were written" '[ -f "$ENTRY" ] && [ -f "$DENTRY" ] && [ -f "$TENTRY" ]' "$(ls "$APPS" 2>/dev/null)"
check "enable: the visible entry opens the app and carries NO chord (a chord here launched the app with no verb)" \
  'has "$ENTRY" "^Exec=\"$APP_BIN\"$" && ! has "$ENTRY" "X-KDE-Shortcuts="' "$(cat "$ENTRY")"
check "enable: the hidden dictate entry runs --toggle and carries the dictate chord" \
  'has "$DENTRY" "^Exec=\"$APP_BIN\" --toggle$" && has "$DENTRY" "^X-KDE-Shortcuts=Meta+Alt+D$" && has "$DENTRY" "^NoDisplay=true$" && has "$DENTRY" "^StartupWMClass=whisper-dictate$"' \
  "$(cat "$DENTRY" 2>/dev/null)"
check "enable: the hidden translate entry carries the translate chord" \
  'has "$TENTRY" "^X-KDE-Shortcuts=Meta+Alt+T$" && has "$TENTRY" "^Exec=\"$APP_BIN\" --translate$" && has "$TENTRY" "^NoDisplay=true$"'
check "enable: the visible entry is not hidden" '! has "$ENTRY" "NoDisplay=true"'
check "enable: the hidden dictate entry has its own neutral comment" \
  'has "$DENTRY" "^Comment=Start or stop dictation and type the text where you are$"' "$(cat "$DENTRY" 2>/dev/null)"
check "enable: the hidden translate entry has a neutral comment (the target is configurable)" \
  'has "$TENTRY" "^Comment=Dictate and type the translated text$" && ! has "$TENTRY" "English"' "$(cat "$TENTRY")"
check "enable: all three menu entries are 0644" \
  '[ "$(ls -l "$ENTRY" | cut -c1-10)" = "-rw-r--r--" ] && [ "$(ls -l "$DENTRY" | cut -c1-10)" = "-rw-r--r--" ] && [ "$(ls -l "$TENTRY" | cut -c1-10)" = "-rw-r--r--" ]'
check "enable: the Settings action is a well-formed group" \
  'has "$ENTRY" "^\[Desktop Action Settings\]$" && has "$ENTRY" "^Name=Settings…$" && has "$ENTRY" "^Exec=\"$APP_BIN\" --settings$" && [ "$(grep -c "^$" "$ENTRY")" = 1 ]' \
  "$(cat "$ENTRY")"
check "enable: autostart written" '[ -f "$AUTOSTART" ] && has "$AUTOSTART" "^Exec=\"$APP_BIN\"$"'
check "enable: config seeded from the request, 0600" \
  '[ -f "$CONF" ] && has "$CONF" "^APP_URL=http://127.0.0.1:8010$" && [ "$(ls -l "$CONF" | cut -c1-10)" = "-rw-------" ]' \
  "$(cat "$CONF" 2>/dev/null)"
check "enable: kbuildsycoca6 ran" 'grep -q "^sycoca" "$FAKE_SYCOCA_CALLS"'
check "enable: the app was started" '[ -s "$FAKE_APP_PIDF" ] && kill -0 "$(cat "$FAKE_APP_PIDF")" 2>/dev/null'
check "enable: dictate.json reflects it" \
  'has "$H/dictate.json" "\"installed\": true" && has "$H/dictate.json" "\"running\": true" && has "$H/dictate.json" "\"autostart\": true" && has "$H/dictate.json" "\"version\": \"1.2\"" && has "$H/dictate.json" "\"app_url\": \"http://127.0.0.1:8010\"" && has "$H/dictate.json" "\"kde_ok\": true"' \
  "$(cat "$H/dictate.json" 2>/dev/null)"
check "enable: dictate.json carries both chords" 'has "$H/dictate.json" "\"shortcuts\": {\"dictate\": \"Meta+Alt+D\", \"translate\": \"Meta+Alt+T\"[^}]*}"'
# Regression (owner-reported bug, 2026-10-24): pressing the dictate chord showed the pill but typed nothing,
# because the chord sat on the visible entry whose Exec has no verb — the running app logged "already running;
# no verb requested" and never started a take.
check "shortcut regression: the visible entry has no X-KDE-Shortcuts while the hidden dictate entry has one" \
  '! has "$ENTRY" "^X-KDE-Shortcuts=" && has "$DENTRY" "^X-KDE-Shortcuts=Meta+Alt+D$"' \
  "visible: $(grep "^X-KDE-Shortcuts=" "$ENTRY" 2>/dev/null); hidden: $(grep "^X-KDE-Shortcuts=" "$DENTRY" 2>/dev/null)"
check "shortcut regression: the chorded entry's Exec starts a take (--toggle), not the bare app" \
  '[ "$(grep "^Exec=" "$DENTRY" | head -n 1)" = "Exec=\"$APP_BIN\" --toggle" ]' \
  "$(grep "^Exec=" "$DENTRY" 2>/dev/null)"
check "shortcut regression: only one entry carries each chord" \
  '[ "$(grep -l "^X-KDE-Shortcuts=Meta+Alt+D$" "$ENTRY" "$DENTRY" "$TENTRY" 2>/dev/null | wc -l | tr -d " ")" = 1 ]' \
  "$(grep -l "^X-KDE-Shortcuts=" "$ENTRY" "$DENTRY" "$TENTRY" 2>/dev/null)"

# =========================================================== enable again: idempotent, config untouched
printf 'PASSWORD=hunter2\n' >> "$CONF"
chmod 600 "$CONF"
entries_sum=$(cksum "$ENTRY" "$DENTRY" "$TENTRY" 2>/dev/null | tr -d ' \n')
act dictate-en02 dictate_enable ',"app_url":"http://127.0.0.1:8020","shortcuts":{"dictate":"Meta+Alt+D","translate":"Meta+Alt+T"},"autostart":true'
wait_for 15 done_any dictate-en02
check "enable again: done (idempotent)" 'status_is dictate-en02 done' "$(cat "$H/status/dictate-en02.json")"
check "enable again: the existing config is not overwritten" 'has "$CONF" "^PASSWORD=hunter2$" && has "$CONF" "^APP_URL=http://127.0.0.1:8010$"'
check "enable again: the three entries are identical to the first run (idempotent re-apply)" \
  '[ "$(cksum "$ENTRY" "$DENTRY" "$TENTRY" 2>/dev/null | tr -d " \n")" = "$entries_sum" ]' \
  "$(grep "^X-KDE-Shortcuts=" "$ENTRY" "$DENTRY" "$TENTRY" 2>/dev/null)"
check "enable again: the config stays 0600" '[ "$(ls -l "$CONF" | cut -c1-10)" = "-rw-------" ]'
check "enable again: the app is not started twice" '[ "$(pgrep -f -- "$APP_BIN" | wc -l | tr -d " ")" = 1 ]' "$(pgrep -f -- "$APP_BIN")"
check "enable again: the second start found it running" 'has "$H/logs/dictate-en02.log" "already running"'
check "enable again: the log says the config address is kept" \
  'has "$H/logs/dictate-en02.log" "the app keeps posting to http://127.0.0.1:8010" && has "$H/logs/dictate-en02.log" "the request asked for http://127.0.0.1:8020; the address in the config is kept"' \
  "$(cat "$H/logs/dictate-en02.log")"
check "enable again: the install record records the config address" \
  'has "$HOME/.local/state/whisper-asr/installed.json" "\"app_url\": \"http://127.0.0.1:8010\""' \
  "$(cat "$HOME/.local/state/whisper-asr/installed.json" 2>/dev/null)"
check "enable again: dictate.json publishes the config address" 'has "$H/dictate.json" "\"app_url\": \"http://127.0.0.1:8010\""' \
  "$(cat "$H/dictate.json")"

# =========================================================== change the chords
act dictate-sc01 dictate_shortcuts ',"shortcuts":{"dictate":"Meta+Ctrl+9","translate":"Ctrl+Shift+F5"}'
wait_for 15 done_any dictate-sc01
check "set_shortcuts: done" 'status_is dictate-sc01 done' "$(cat "$H/status/dictate-sc01.json")"
check "set_shortcuts: the permission step, then the shortcuts" \
  '[ "$(grep -o "\"key\": \"[a-z_]*\"" "$H/status/dictate-sc01.json" | tr "\n" " ")" = "\"key\": \"permission\" \"key\": \"shortcuts\" " ]' \
  "$(cat "$H/status/dictate-sc01.json")"
check "set_shortcuts: all three entries rewritten, the visible one without a chord" \
  'has "$DENTRY" "^X-KDE-Shortcuts=Meta+Ctrl+9$" && has "$TENTRY" "^X-KDE-Shortcuts=Ctrl+Shift+F5$" && ! has "$ENTRY" "X-KDE-Shortcuts=" && has "$DENTRY" "^Exec=\"$APP_BIN\" --toggle$"'
check "set_shortcuts: dictate.json follows" 'has "$H/dictate.json" "\"dictate\": \"Meta+Ctrl+9\"" && has "$H/dictate.json" "\"translate\": \"Ctrl+Shift+F5\""'


# =========================================================== invalid chords never reach a file
check "invalid chords: the entries still hold the last good chords" 'has "$DENTRY" "^X-KDE-Shortcuts=Meta+Ctrl+9$" && ! has "$ENTRY" "X-KDE-Shortcuts="'
i=0
# `Print+Ctrl` / `D+Ctrl` are refused too: a modifier belongs before the key, which is what the app's grammar says
# (its modifier half is matched case-sensitively against Meta/Ctrl/Alt/Shift), so both validators agree.
for ch in 'Super+Q' 'Meta+Meta+A' 'Meta++' 'Meta+A;rm -rf '"$T"'/pwned' 'Meta+F25' 'Print+Ctrl' 'D+Ctrl'; do
  i=$((i + 1))
  id=$(printf 'dictate-bad%s' "$i")
  act "$id" dictate_shortcuts ',"shortcuts":{"dictate":"'"$ch"'","translate":"Meta+Alt+T"}'
  wait_for 15 done_any "$id"
  check "invalid chord refused: $ch" \
    "status_is $id failed && has \"\$H/status/$id.json\" 'invalid shortcut: $ch'" "$(cat "$H/status/$id.json" 2>/dev/null)"
done
# (its own id: `dictate-bad6` is one of the loop's above now, and reusing an id lands mid-action)
act dictate-badempty dictate_shortcuts ',"shortcuts":{"dictate":"","translate":"Meta+Alt+T"}'
wait_for 15 done_any dictate-badempty
check "invalid chord refused: empty" 'status_is dictate-badempty failed && has "$H/status/dictate-badempty.json" "\"error\": \"Shortcuts failed: invalid shortcut: \""' "$(cat "$H/status/dictate-badempty.json")"

# A key on its own is a shortcut only when it types nothing: a letter or digit would type into the app the owner
# is in, and Space/Enter/Tab and the modifiers themselves are not shortcuts either (owner, 2026-10-27).
i=0
for ch in A a 1 Space Enter Tab Ctrl Shift F25; do
  i=$((i + 1))
  id=$(printf 'dictate-solo%s' "$i")
  act "$id" dictate_shortcuts ',"shortcuts":{"dictate":"'"$ch"'","translate":"Meta+Alt+T"}'
  wait_for 15 done_any "$id"
  check "solo-key refused: $ch" \
    "status_is $id failed && has \"\$H/status/$id.json\" 'invalid shortcut: $ch'" "$(cat "$H/status/$id.json" 2>/dev/null)"
done
check "solo-key refusals never rewrote an entry" 'has "$DENTRY" "^X-KDE-Shortcuts=Meta+Ctrl+9$"' \
  "$(grep "^X-KDE-Shortcuts=" "$DENTRY" 2>/dev/null)"
check "invalid chords: nothing was executed and no file was rewritten" \
  '[ ! -e "$T/pwned" ] && has "$DENTRY" "^X-KDE-Shortcuts=Meta+Ctrl+9$" && has "$TENTRY" "^X-KDE-Shortcuts=Ctrl+Shift+F5$"'

# =========================================================== the two chords must differ
# Owner decision 2026-10-27 (A): KDE keeps one grab per chord and silently drops the second registration, so a
# pair the owner believes is set leaves one key dead. The app refuses it with a 422; the installer refuses it too,
# because a hand-written request never goes through the card or the app's API. Nothing may be written first.
CLASH_TEXT="That combination is already used by Dictate/Translate — choose another."
: > "$FAKE_SEQ"
_clash_before=$(cat "$DENTRY" "$TENTRY" "$ENTRY" 2>/dev/null)
for pair in "F8 F8" "F8 f8" "Print print" "Ctrl+Meta+D Meta+Ctrl+D"; do
  _c1=${pair%% *}; _c2=${pair##* }
  _id=$(printf '%s' "$pair" | tr ' +' '__')
  DICTATE_CHORD_DICTATE=$_c1 DICTATE_CHORD_TRANSLATE=$_c2 \
    sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/clash-$_id.txt" 2>&1
  _rc=$?
  check "clash refused: $_c1 vs $_c2" \
    '[ "$_rc" != 0 ] && has "$T/clash-'"$_id"'.txt" "ERROR '"$CLASH_TEXT"'"' "$(cat "$T/clash-$_id.txt")"
done
check "clash: no entry was written and the menu cache was not rebuilt" \
  '[ "$(cat "$DENTRY" "$TENTRY" "$ENTRY" 2>/dev/null)" = "$_clash_before" ] && ! has "$FAKE_SEQ" "sycoca"' \
  "$(grep -h "^X-KDE-Shortcuts=" "$DENTRY" "$TENTRY" 2>/dev/null) $(cat "$FAKE_SEQ" 2>/dev/null)"

# =========================================================== refused chords (owner, 30 Oct: Linux = the Mac's rule)
# Shift+key types, Ctrl+V is the app's own paste, Ctrl/Meta(+Shift) + an editing letter is an everyday shortcut:
# refused with the same sentence dictate_core.chord_refusal gives (dictate/testdata/chords.json `refusals`, the
# rows its grammar can carry), before any entry is written.
_ref_before=$(cat "$DENTRY" "$TENTRY" "$ENTRY" 2>/dev/null)
python3 -I -c 'import json, sys
for v in json.load(open(sys.argv[1], encoding="utf-8"))["refusals"]:
    if v["installer"]:
        print(v["text"] + "\t" + (v["linux"] or ""))' "$ROOT/dictate/testdata/chords.json" > "$T/refusals.tsv"
check "refusals: the shared vector has rows for the installer" '[ "$(wc -l < "$T/refusals.tsv")" -ge 10 ]' "$(cat "$T/refusals.tsv")"
_tab=$(printf '\t')
while IFS="$_tab" read -r _rc_chord _rc_why; do
  _rc_id=$(printf '%s' "$_rc_chord" | tr '+' '_')
  DICTATE_CHORD_DICTATE=$_rc_chord DICTATE_CHORD_TRANSLATE=Meta+Alt+T \
    sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/refuse-$_rc_id.txt" 2>&1
  _rc=$?
  if [ -n "$_rc_why" ]; then
    check "refused: $_rc_chord" '[ "$_rc" != 0 ] && [ "$(cat "$T/refuse-'"$_rc_id"'.txt")" = "ERROR $_rc_why" ] && [ "$(cat "$DENTRY" "$TENTRY" "$ENTRY" 2>/dev/null)" = "$_ref_before" ]' \
      "rc=$_rc $(cat "$T/refuse-$_rc_id.txt") $(grep -h "^X-KDE-Shortcuts=" "$DENTRY" "$TENTRY" 2>/dev/null)"
  else
    check "allowed: $_rc_chord" '[ "$_rc" = 0 ] && has "$DENTRY" "^X-KDE-Shortcuts='"$_rc_chord"'$"' \
      "rc=$_rc $(cat "$T/refuse-$_rc_id.txt")"
    DICTATE_CHORD_DICTATE=Meta+Ctrl+9 DICTATE_CHORD_TRANSLATE=Ctrl+Shift+F5 \
      sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > /dev/null 2>&1
  fi
done < "$T/refusals.tsv"
check "refusals: the entries are back on the earlier pair" '[ "$(cat "$DENTRY" "$TENTRY" "$ENTRY" 2>/dev/null)" = "$_ref_before" ]' \
  "$(grep -h "^X-KDE-Shortcuts=" "$DENTRY" "$TENTRY" 2>/dev/null)"
# QA cosmetic: the sentence names the chord in the app's spelling, whatever case the request used.
DICTATE_CHORD_DICTATE=ctrl+c DICTATE_CHORD_TRANSLATE=Meta+Alt+T \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/refuse-lower.txt" 2>&1
check "refused: a lower-case request is named in the app's spelling" \
  '[ "$(cat "$T/refuse-lower.txt")" = "ERROR Ctrl+C is a standard editing shortcut — add Alt or Meta." ]' "$(cat "$T/refuse-lower.txt")"
# Review W6: an INSTALLED refused chord (an older build, KDE's own editor) is read as it is — published, with the
# reason in `refused` — and only replaced when something is written (Enable: the default, with a note).
_w6_d=$(cat "$DENTRY")
sed 's/^X-KDE-Shortcuts=.*/X-KDE-Shortcuts=Ctrl+C/' "$DENTRY" > "$T/w6.entry" && cat "$T/w6.entry" > "$DENTRY"
sh "$T/repo/worker/dictate-install.sh" status > "$T/w6.status" 2>&1
check "W6: status publishes the installed refused chord and says why" \
  'has "$T/w6.status" "\"dictate\": \"Ctrl+C\"" && has "$T/w6.status" "\"refused\": {\"dictate\": \"Ctrl+C is a standard editing shortcut — add Alt or Meta.\"}"' \
  "$(cat "$T/w6.status")"
env -u DICTATE_CHORD_DICTATE -u DICTATE_CHORD_TRANSLATE \
  sh "$T/repo/worker/dictate-install.sh" step enable shortcuts > "$T/w6.enable" 2>&1
_w6_rc=$?
check "W6: an Enable replaces the installed refused chord with the default and says so" \
  '[ "$_w6_rc" = 0 ] && has "$DENTRY" "^X-KDE-Shortcuts=Meta+Alt+D$" && has "$T/w6.enable" "the installed dictate shortcut is refused"' \
  "rc=$_w6_rc $(cat "$T/w6.enable") $(grep "^X-KDE-Shortcuts=" "$DENTRY")"
sh "$T/repo/worker/dictate-install.sh" status > "$T/w6.status" 2>&1
check "W6: nothing refused once it is fixed" 'has "$T/w6.status" "\"refused\": {}"' "$(cat "$T/w6.status")"
DICTATE_CHORD_DICTATE=Meta+Ctrl+9 DICTATE_CHORD_TRANSLATE=Ctrl+Shift+F5 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > /dev/null 2>&1
check "W6: the entries are back on the earlier pair" '[ "$(cat "$DENTRY")" = "$_w6_d" ]' "$(cat "$DENTRY")"

# =========================================================== shortcuts.json keeps other writers' keys
# Owner option A (29 Oct): the Mac app (and the #59/L12 single-key fields) write shortcuts.json too, so a rewrite
# here merges: the keys this installer owns are new, every other top-level key is kept, and the file stays one line
# (dictate/testdata/shortcuts.json, the writer half; the reader half is in dictate/linux/test_shared_vectors.py).
_sc_file="$HOME/.local/state/whisper-asr/shortcuts.json"
shortcuts_field() {  # key: the installer's own one-line read (state_field), greedy — the last match on the line
  sed -n 's/.*"'"$1"'"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$_sc_file" 2>/dev/null | head -n 1
}
_sc_saved=$(cat "$_sc_file" 2>/dev/null)
mkdir -p "$(dirname "$_sc_file")"
python3 -I -c 'import json, sys
print(len(json.load(open(sys.argv[1], encoding="utf-8"))["cases"]))' "$ROOT/dictate/testdata/shortcuts.json" > "$T/sc.count"
_sc_i=0
while [ "$_sc_i" -lt "$(cat "$T/sc.count")" ]; do
  python3 -I -c 'import json, sys
v = json.load(open(sys.argv[1], encoding="utf-8"))["cases"][int(sys.argv[2])]
sys.stdout.write(v["before_text"] if "before_text" in v else json.dumps(v["before"]))' \
    "$ROOT/dictate/testdata/shortcuts.json" "$_sc_i" > "$_sc_file"
  DICTATE_CHORD_DICTATE=Meta+Ctrl+9 DICTATE_CHORD_TRANSLATE=Ctrl+Shift+F5 \
    sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/sc-$_sc_i.txt" 2>&1
  _sc_rc=$?
  _sc_out=$(python3 -I -c 'import json, sys
v = json.load(open(sys.argv[1], encoding="utf-8"))
case = v["cases"][int(sys.argv[2])]
text = open(sys.argv[3], encoding="utf-8").read()
data = json.loads(text)
owned = set(v["owned"])
extra = {k: x for k, x in data.items() if k not in owned}
problems = []
if text.count("\n") != 1: problems.append("not one line")
if extra != case["kept"]: problems.append("kept %r" % extra)
if not owned <= set(data): problems.append("owned keys missing")
if data.get("chords") != {"dictate": "Meta+Ctrl+9", "translate": "Ctrl+Shift+F5"}: problems.append("chords %r" % data.get("chords"))
print(case["name"] + ": " + ("; ".join(problems) or "ok"))' "$ROOT/dictate/testdata/shortcuts.json" "$_sc_i" "$_sc_file" 2>&1)
  check "shortcuts.json merge: $_sc_out" '[ "$_sc_rc" = 0 ] && case "$_sc_out" in *": ok") true ;; *) false ;; esac' \
    "rc=$_sc_rc $(cat "$T/sc-$_sc_i.txt") $(cat "$_sc_file")"
  check "shortcuts.json merge $_sc_i: the one-line field reads still find ours (never an extra's nested key)" \
    '[ "$(shortcuts_field dictate)" = "Meta+Ctrl+9" ] && [ "$(shortcuts_field mode)" = toggle ]' "$(cat "$_sc_file")"
  _sc_i=$((_sc_i + 1))
done
# QA (GS-6): without a python3 (or with one that answers nonsense) the write is the owned JSON alone, as before the
# merge existed — never a broken file, never a failed step.
mkdir -p "$T/nopy" "$T/oddpy"
printf '#!/bin/sh\nexit 127\n' > "$T/nopy/python3"
printf '#!/bin/sh\nprintf "not json"\n' > "$T/oddpy/python3"
chmod 755 "$T/nopy/python3" "$T/oddpy/python3"
for _qa_py in nopy oddpy; do
  printf '%s' '{"writer": "mac-app", "mode": "hold", "chords": {"dictate": "Meta+Alt+D"}}' > "$_sc_file"
  PATH="$T/$_qa_py:$PATH" DICTATE_CHORD_DICTATE=Meta+Ctrl+9 DICTATE_CHORD_TRANSLATE=Ctrl+Shift+F5 \
    sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/sc-$_qa_py.txt" 2>&1
  _qa_rc=$?
  _qa_out=$(python3 -I -c 'import json, sys
text = open(sys.argv[1], encoding="utf-8").read()
data = json.loads(text)
print("ok" if text.count("\n") == 1 and "writer" not in data and data["chords"] == {"dictate": "Meta+Ctrl+9",
      "translate": "Ctrl+Shift+F5"} and set(data) == {"mode", "requested", "chords", "hold_available", "written_at"}
      else "bad %r" % data)' "$_sc_file" 2>&1)
  check "shortcuts.json merge ($_qa_py): the owned JSON alone, one valid line" \
    '[ "$_qa_rc" = 0 ] && [ "$_qa_out" = ok ]' "rc=$_qa_rc $_qa_out $(cat "$T/sc-$_qa_py.txt") $(cat "$_sc_file")"
done
# QA (GS-6): a file that is valid JSON but very large or deeply nested still merges or falls back, never fails
python3 -I -c 'import json, sys
d = {"mode": "hold", "deep": {}}
cur = d["deep"]
for _ in range(50): cur["x"] = {}; cur = cur["x"]
d["big"] = "y" * 200000
open(sys.argv[1], "w").write(json.dumps(d))' "$_sc_file"
DICTATE_CHORD_DICTATE=Meta+Ctrl+9 DICTATE_CHORD_TRANSLATE=Ctrl+Shift+F5 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/sc-big.txt" 2>&1
_qa_rc=$?
_qa_out=$(python3 -I -c 'import json, sys
data = json.load(open(sys.argv[1], encoding="utf-8"))
print("ok" if len(data["big"]) == 200000 and "deep" in data and data["mode"] == "toggle" else "bad")' "$_sc_file" 2>&1)
check "shortcuts.json merge: a large, nested extra is kept and ours wins" '[ "$_qa_rc" = 0 ] && [ "$_qa_out" = ok ]' \
  "rc=$_qa_rc $_qa_out $(cat "$T/sc-big.txt")"
if [ -n "$_sc_saved" ]; then printf '%s\n' "$_sc_saved" > "$_sc_file"; else rm -f "$_sc_file"; fi
# enable takes the same lock, resolved on the pair the shortcuts step would write. Through the helper `enable`
# runs menu_entry **before** shortcuts, so the lock also sits at the top of the menu-entry step: without it both
# hidden entries were already on disk with the clashing pair when shortcuts refused (QA, 2026-10-27).
DICTATE_CHORD_DICTATE=F8 DICTATE_CHORD_TRANSLATE=F8 \
  sh "$T/repo/worker/dictate-install.sh" step enable shortcuts > "$T/clash-enable.txt" 2>&1
_rc=$?
check "clash: enable refuses an identical pair too" \
  '[ "$_rc" != 0 ] && has "$T/clash-enable.txt" "ERROR '"$CLASH_TEXT"'"' "$(cat "$T/clash-enable.txt")"
# The enable path's FIRST entry-writing step must refuse before it writes anything: no .desktop, no menu cache, no
# KGlobalAccel call. The pair is resolved from the request, else the installed chords, else the defaults.
_me_before=$(cksum "$DENTRY" "$TENTRY" "$ENTRY" 2>/dev/null | tr -d ' \n')
: > "$FAKE_SEQ"
DICTATE_CHORD_DICTATE=F8 DICTATE_CHORD_TRANSLATE=f8 \
  sh "$T/repo/worker/dictate-install.sh" step enable menu_entry > "$T/clash-menu.txt" 2>&1
_rc=$?
check "clash: enable's menu-entry step refuses the pair" \
  '[ "$_rc" != 0 ] && has "$T/clash-menu.txt" "ERROR '"$CLASH_TEXT"'"' "$(cat "$T/clash-menu.txt")"
check "clash: enable's menu-entry step wrote no entry, rebuilt no cache and made no D-Bus call" \
  '[ "$(cksum "$DENTRY" "$TENTRY" "$ENTRY" 2>/dev/null | tr -d " \n")" = "$_me_before" ] && [ ! -s "$FAKE_SEQ" ]' \
  "$(grep -h "^X-KDE-Shortcuts=" "$DENTRY" "$TENTRY" 2>/dev/null) $(cat "$FAKE_SEQ" 2>/dev/null)"
# ... and the installed pair is guarded too: a pre-fix install (or a hand-written step) whose entries already carry
# one chord twice is refused on an `enable` that carries no chords at all, because that is the pair it would keep.
sed -i 's/^X-KDE-Shortcuts=.*/X-KDE-Shortcuts=F8/' "$DENTRY"
sed -i 's/^X-KDE-Shortcuts=.*/X-KDE-Shortcuts=f8/' "$TENTRY"
_inst_before=$(cksum "$DENTRY" "$TENTRY" "$ENTRY" 2>/dev/null | tr -d ' \n')
: > "$FAKE_SEQ"
sh "$T/repo/worker/dictate-install.sh" step enable menu_entry > "$T/clash-installed.txt" 2>&1
_rc=$?
check "clash: enable whose installed entries already clash is refused (no request chords needed)" \
  '[ "$_rc" != 0 ] && has "$T/clash-installed.txt" "ERROR '"$CLASH_TEXT"'" && [ "$(cksum "$DENTRY" "$TENTRY" "$ENTRY" 2>/dev/null | tr -d " \n")" = "$_inst_before" ] && [ ! -s "$FAKE_SEQ" ]' \
  "$(cat "$T/clash-installed.txt") $(grep -h "^X-KDE-Shortcuts=" "$DENTRY" "$TENTRY" 2>/dev/null)"
# ... while a distinct pair still enables end to end through the helper (the guard refuses only the clash itself).
act dictate-clashok dictate_enable ',"shortcuts":{"dictate":"F10","translate":"Ctrl+F10"}'
wait_for 20 done_any dictate-clashok
check "clash: a distinct pair still enables end to end" \
  'status_is dictate-clashok done && has "$DENTRY" "^X-KDE-Shortcuts=F10$" && has "$TENTRY" "^X-KDE-Shortcuts=Ctrl+F10$"' \
  "$(cat "$H/status/dictate-clashok.json" 2>/dev/null) $(grep -h "^X-KDE-Shortcuts=" "$DENTRY" "$TENTRY" 2>/dev/null)"
# ... and two different chords still go through, unchanged
: > "$FAKE_SEQ"
DICTATE_CHORD_DICTATE=Meta+Ctrl+9 DICTATE_CHORD_TRANSLATE=Ctrl+Shift+F5 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/clash-ok.txt" 2>&1
_rc=$?
check "clash: two different chords still apply" \
  '[ "$_rc" = 0 ] && has "$DENTRY" "^X-KDE-Shortcuts=Meta+Ctrl+9$" && has "$TENTRY" "^X-KDE-Shortcuts=Ctrl+Shift+F5$"' \
  "$(cat "$T/clash-ok.txt") $(grep -h "^X-KDE-Shortcuts=" "$DENTRY" "$TENTRY" 2>/dev/null)"

# =========================================================== a new chord applies at once (KGlobalAccel rebind)
# Owner, 2026-10-27: a chord changed from the card only worked after a restart. X-KDE-Shortcuts + kbuildsycoca6
# only set the entry's *default* — the running KGlobalAccel keeps the keys it already holds. The installer now
# releases the old grabs, drops the remembered override (a pre-fix install kept the chord on the visible entry)
# and re-registers the pair through KGlobalAccel's own D-Bus API (setShortcut, flags 4 = NoAutoloading), then
# reads each key back. This case also covers the round trip Settings → request → .desktop → live grab for a
# *solo* F-key.
: > "$FAKE_SEQ"
printf '[services][whisper-dictate.desktop]\n_launch=Meta+Alt+D\n' > "$FAKE_KGSRC"   # a pre-fix install's leftover
printf '402653252' > "$FAKE_DBUS_KEYS/whisper-dictate.desktop"                        # ...and the grab it held
act dictate-rb01 dictate_shortcuts ',"shortcuts":{"dictate":"F8","translate":"Ctrl+F8"}'
wait_for 15 done_any dictate-rb01
check "rebind: set_shortcuts accepts a solo F8 and Ctrl+F8" 'status_is dictate-rb01 done' "$(cat "$H/status/dictate-rb01.json" 2>/dev/null)"
check "rebind: both entries carry the new chords" \
  'has "$DENTRY" "^X-KDE-Shortcuts=F8$" && has "$TENTRY" "^X-KDE-Shortcuts=Ctrl+F8$"' \
  "$(grep "^X-KDE-Shortcuts=" "$DENTRY" "$TENTRY" 2>/dev/null)"
cat > "$T/expected-seq" <<'EOF'
sycoca
kread services][whisper-dictate.desktop _launch
dbus shortcutKeys whisper-dictate.desktop
dbus setShortcut whisper-dictate.desktop 0
kwrite delete services][whisper-dictate.desktop
dbus setShortcut whisper-dictate-dictate.desktop 16777271
kwrite _launch=F8 services][whisper-dictate-dictate.desktop
dbus setShortcut whisper-dictate-translate.desktop 83886135
kwrite _launch=Ctrl+F8 services][whisper-dictate-translate.desktop
dbus setShortcut whisper-dictate-edit.desktop 402653253
kwrite _launch=Meta+Alt+E services][whisper-dictate-edit.desktop
dbus setShortcut whisper-dictate-assistant.desktop 402653249
kwrite _launch=Meta+Alt+A services][whisper-dictate-assistant.desktop
dbus shortcutKeys whisper-dictate-dictate.desktop
dbus shortcutKeys whisper-dictate-translate.desktop
dbus shortcutKeys whisper-dictate-edit.desktop
dbus shortcutKeys whisper-dictate-assistant.desktop
kwrite _launch=F8 services][whisper-dictate-dictate.desktop
kwrite _launch=Ctrl+F8 services][whisper-dictate-translate.desktop
kwrite _launch=Meta+Alt+E services][whisper-dictate-edit.desktop
kwrite _launch=Meta+Alt+A services][whisper-dictate-assistant.desktop
EOF
check "rebind: the exact sequence — menu cache, old-chord cleanup, new grabs, read-back" \
  '[ "$(cat "$FAKE_SEQ")" = "$(cat "$T/expected-seq")" ]' "$(cat "$FAKE_SEQ" 2>/dev/null)"
check "rebind: F8 is the Qt key 16777271 and Ctrl+F8 is 83886135 (the ints KGlobalAccel stores)" \
  'has "$FAKE_SEQ" "^dbus setShortcut whisper-dictate-dictate.desktop 16777271$" && has "$FAKE_SEQ" "^dbus setShortcut whisper-dictate-translate.desktop 83886135$"'
check "rebind: the step says it rebound" 'has "$H/logs/dictate-rb01.log" "shortcuts: KGlobalAccel rebound (F8 · Ctrl+F8)"' \
  "$(cat "$H/logs/dictate-rb01.log" 2>/dev/null)"
check "rebind: the stale visible-entry registration was dropped" \
  'has "$H/logs/dictate-rb01.log" "dropped the old registration"' "$(cat "$H/logs/dictate-rb01.log" 2>/dev/null)"

# Case: the app canonicalises before sending (`f8` -> `F8`), but the installer must never refuse a lower-case chord
# the app accepts — a 202 followed by a failed step is a card error. The value is written as given and the Qt key
# lookup folds case too, so the live grab still binds. Owner, 2026-10-27.
: > "$FAKE_SEQ"
DICTATE_CHORD_DICTATE=f8 DICTATE_CHORD_TRANSLATE=ctrl+f8 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/lower.txt" 2>&1
rc=$?
check "case: a lower-case f8 / ctrl+f8 is accepted, not refused" \
  '[ "$rc" = 0 ] && has "$T/lower.txt" "shortcuts: f8 · ctrl+f8"' "$(cat "$T/lower.txt")"
check "case: the lower-case chord is written exactly as it was given" 'has "$DENTRY" "^X-KDE-Shortcuts=f8$"' \
  "$(grep "^X-KDE-Shortcuts=" "$DENTRY" 2>/dev/null)"
check "case: the live grab resolves a lower-case chord to the same Qt int as F8" \
  '[ "$(cat "$FAKE_DBUS_KEYS/whisper-dictate-dictate.desktop" 2>/dev/null)" = 16777271 ]' \
  "$(cat "$FAKE_DBUS_KEYS/whisper-dictate-dictate.desktop" 2>/dev/null) $(cat "$FAKE_SEQ" 2>/dev/null)"
# ...and the spelling the app sends is the one that lands in the entries (KDE reads X-KDE-Shortcuts verbatim).
: > "$FAKE_SEQ"
DICTATE_CHORD_DICTATE=F8 DICTATE_CHORD_TRANSLATE=Ctrl+F8 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/canon.txt" 2>&1
rc=$?
check "case: the canonical F8 / Ctrl+F8 the app sends lands in the entries unchanged" \
  '[ "$rc" = 0 ] && has "$DENTRY" "^X-KDE-Shortcuts=F8$" && has "$TENTRY" "^X-KDE-Shortcuts=Ctrl+F8$"' \
  "$(grep "^X-KDE-Shortcuts=" "$DENTRY" "$TENTRY" 2>/dev/null)"

# Swapping the two chords: the first set clashes with the key the other entry still holds, KGlobalAccel drops it,
# and the read-back makes the installer set it again once the other entry has moved. D/T first, so the two chords
# really are the ones being swapped.
: > "$FAKE_SEQ"
act dictate-rb02 dictate_shortcuts ',"shortcuts":{"dictate":"Meta+Alt+D","translate":"Meta+Alt+T"}'
wait_for 15 done_any dictate-rb02
: > "$FAKE_SEQ"
act dictate-rb03 dictate_shortcuts ',"shortcuts":{"dictate":"Meta+Alt+T","translate":"Meta+Alt+D"}'
wait_for 15 done_any dictate-rb03
check "rebind: swapped chords both end up bound" \
  'status_is dictate-rb03 done && [ "$(cat "$FAKE_DBUS_KEYS/whisper-dictate-dictate.desktop")" = 402653268 ] && [ "$(cat "$FAKE_DBUS_KEYS/whisper-dictate-translate.desktop")" = 402653252 ]' \
  "$(ls "$FAKE_DBUS_KEYS" 2>/dev/null) $(cat "$FAKE_SEQ" 2>/dev/null)"
check "rebind: the swap retried the dropped key (two setShortcut calls for the dictate entry)" \
  '[ "$(grep -c "^dbus setShortcut whisper-dictate-dictate.desktop 402653268$" "$FAKE_SEQ")" = 2 ]' \
  "$(cat "$FAKE_SEQ")"
check "rebind: the step still reports the rebound, not a restart" \
  'has "$H/logs/dictate-rb03.log" "shortcuts: KGlobalAccel rebound (Meta+Alt+T · Meta+Alt+D)"' \
  "$(cat "$H/logs/dictate-rb03.log" 2>/dev/null)"

# The read-back disagrees → a note, never a failed step (a KDE that does not answer must not fail Enable).
: > "$FAKE_SEQ"
cat > "$T/bin/dbus-send-deaf" <<'EOF'
#!/bin/sh
echo "dbus deaf $*" >> "${FAKE_SEQ:?}"
exit 0                       # answers nothing at all: no int32 to read back
EOF
chmod +x "$T/bin/dbus-send-deaf"
DICTATE_DBUS_SEND="$T/bin/dbus-send-deaf" DICTATE_KDE_SETTLE_SEC=1 \
  DICTATE_CHORD_DICTATE=F9 DICTATE_CHORD_TRANSLATE=Ctrl+F9 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/deaf.txt" 2>&1
rc=$?
check "rebind: a KGlobalAccel that reports nothing is a note, not a failure" \
  '[ "$rc" = 0 ] && has "$T/deaf.txt" "shortcuts: KGlobalAccel reports nothing"' "$(cat "$T/deaf.txt")"
check "rebind: the entry still carries the chord when the read-back fails" 'has "$DENTRY" "^X-KDE-Shortcuts=F9$"' \
  "$(grep "^X-KDE-Shortcuts=" "$DENTRY" 2>/dev/null)"

# A missing tool only warns — the action still succeeds (the entries are written; a sign-in applies them).
: > "$FAKE_SEQ"
DICTATE_DBUS_SEND="$T/bin/no-such-dbus" DICTATE_CHORD_DICTATE=Print DICTATE_CHORD_TRANSLATE=Ctrl+F8 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/nodbus.txt" 2>&1
rc=$?
check "rebind: dbus-send missing → the step succeeds with a note" \
  '[ "$rc" = 0 ] && has "$T/nodbus.txt" "shortcuts: live rebind skipped (dbus-send not found)"' \
  "$(cat "$T/nodbus.txt")"
check "rebind: a solo Print is accepted and written" 'has "$DENTRY" "^X-KDE-Shortcuts=Print$"' \
  "$(grep "^X-KDE-Shortcuts=" "$DENTRY" 2>/dev/null)"
check "rebind: no D-Bus call was made without the tool" '! has "$FAKE_SEQ" "^dbus "' "$(cat "$FAKE_SEQ" 2>/dev/null)"

# The read-back path retries (W3, measured live on KWin 6.8.1, 2026-10-27): after turn_off deletes the .desktop
# entries KGlobalAccel drops their actions, and a setShortcut sent before it has re-read the entries is accepted
# with an EMPTY reply — no D-Bus error, nothing bound. That is why the ordinary turn_off → enable path ended at
# "applies at the next sign-in" with both steps green. The installer retries, bounded, so the chord really binds.
# The visible entry has no stale override here, so nothing is erased: the retry has to happen from kde_verify.
: > "$FAKE_KGSRC"
: > "$FAKE_SEQ"
FAKE_DBUS_SET_REFUSALS=2 DICTATE_KDE_SETTLE_SEC=5 \
  DICTATE_CHORD_DICTATE=F8 DICTATE_CHORD_TRANSLATE=Ctrl+F8 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/settle1.txt" 2>&1
rc=$?
check "rebind: a set KGlobalAccel silently dropped is retried until the chord binds" \
  '[ "$rc" = 0 ] && has "$T/settle1.txt" "took F8 after" && has "$T/settle1.txt" "shortcuts: KGlobalAccel rebound (F8 · Ctrl+F8)"' \
  "$(cat "$T/settle1.txt") $(cat "$FAKE_SEQ" 2>/dev/null)"
check "rebind: the retry really re-sent the set (more than the two plain passes)" \
  '[ "$(grep -c "^dbus setShortcut whisper-dictate-dictate.desktop 16777271$" "$FAKE_SEQ")" -ge 3 ]' \
  "$(cat "$FAKE_SEQ" 2>/dev/null)"
check "rebind: the retried pair is bound live" \
  '[ "$(cat "$FAKE_DBUS_KEYS/whisper-dictate-dictate.desktop")" = 16777271 ] && [ "$(cat "$FAKE_DBUS_KEYS/whisper-dictate-translate.desktop")" = 83886135 ]' \
  "$(cat "$FAKE_SEQ" 2>/dev/null)"
# A KDE that never takes the chord is still an honest note, never a failed step (no KDE process must be able to
# fail Enable): the entries carry the chords and KDE loads them at the next sign-in.
: > "$FAKE_SEQ"
FAKE_DBUS_SET_REFUSALS=99 DICTATE_KDE_SETTLE_SEC=2 \
  DICTATE_CHORD_DICTATE=F9 DICTATE_CHORD_TRANSLATE=Ctrl+F9 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/settle2.txt" 2>&1
rc=$?
check "rebind: a chord KGlobalAccel never takes is the honest next-sign-in note, not a failure" \
  '[ "$rc" = 0 ] && has "$T/settle2.txt" "shortcuts: KGlobalAccel reports nothing" && has "$DENTRY" "^X-KDE-Shortcuts=F9$"' \
  "$(cat "$T/settle2.txt")"

# The edit/assistant extras (Press mode) have their own flag and ONE shared deadline (code review on 9782fc1): an
# extra KDE never takes must not turn a confirmed Dictate/Translate pair into "applies at the next sign-in", and two
# failing extras must not wait two budgets.
: > "$FAKE_KGSRC"
: > "$FAKE_SEQ"
_t0=$(date +%s)
FAKE_DBUS_REFUSE_MATCH='whisper-dictate-(edit|assistant)' DICTATE_KDE_SETTLE_SEC=3 \
  DICTATE_CHORD_DICTATE=F8 DICTATE_CHORD_TRANSLATE=Ctrl+F8 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/extras.txt" 2>&1
rc=$?
_elapsed=$(( $(date +%s) - _t0 ))
if grep -q "whisper-dictate-edit" "$FAKE_SEQ"; then
  check "rebind: a failing extra keeps the confirmed pair live and gets its own note" \
    '[ "$rc" = 0 ] && has "$T/extras.txt" "shortcuts: KGlobalAccel rebound (F8 · Ctrl+F8)" && has "$T/extras.txt" "Edit selection / Ask assistant apply at the next sign-in" && ! has "$T/extras.txt" "the entries are written; KDE applies"' \
    "$(cat "$T/extras.txt")"
  check "rebind: the two failing extras share one deadline (well under two budgets)" \
    '[ "$_elapsed" -le 5 ]' "the step took ${_elapsed}s; $(cat "$T/extras.txt")"
else
  check "rebind: set_shortcuts in this mode binds the extras (test precondition)" 'false' "$(cat "$FAKE_SEQ")"
fi

# The settle budget is a wall-clock deadline, not a number of passes: a reachable-but-wedged KGlobalAccel makes every
# D-Bus call sit on its 3 s timeout, so counting passes could hold the shortcuts step for minutes while every other
# action 409s. The stub answers 2 s late and never binds: one pass over the pair then costs ~16 s (measured), while
# the old pass-count loop (3 passes) ran ~40 s and sent a burst of sets — the deadline stops it after the first pass.
cat > "$T/bin/dbus-send-slow" <<'EOF'
#!/bin/sh
# a KGlobalAccel that answers very late (and then answers nothing): calls are recorded like the fast stub's, so the
# test can count how many sets the step sent, then every call sleeps
method=$(printf '%s' "$*" | sed -n 's/.*org\.kde\.KGlobalAccel\.\([A-Za-z]*\).*/\1/p')
entry=$(printf '%s' "$*" | sed -n 's/.*array:string:\([^,]*\),.*/\1/p')
key=$(printf '%s' "$*" | sed -n 's/.*array:int32:\([0-9][0-9]*\).*/\1/p')
if [ -n "${key:-}" ]; then echo "dbus $method $entry $key" >> "${FAKE_SEQ:?}"
elif [ -n "${entry:-}" ]; then echo "dbus $method $entry" >> "${FAKE_SEQ:?}"
else echo "dbus $method" >> "${FAKE_SEQ:?}"; fi
sleep 2
exit 0
EOF
chmod +x "$T/bin/dbus-send-slow"
: > "$FAKE_SEQ"
_t0=$(date +%s)
DICTATE_DBUS_SEND="$T/bin/dbus-send-slow" DICTATE_KDE_SETTLE_SEC=3 \
  DICTATE_CHORD_DICTATE=F9 DICTATE_CHORD_TRANSLATE=Ctrl+F9 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/slow.txt" 2>&1
rc=$?
_elapsed=$(( $(date +%s) - _t0 ))
check "rebind: a wedged KGlobalAccel is cut off by the wall-clock deadline, not by a pass count" \
  '[ "$rc" = 0 ] && has "$T/slow.txt" "shortcuts: KGlobalAccel reports nothing" && [ "$_elapsed" -lt 45 ]' \
  "the step took ${_elapsed}s; $(cat "$T/slow.txt")"
check "rebind: the wedge sent no burst of sets (one pass per entry, not one per counted pass)" \
  '[ "$(grep -c "^dbus setShortcut whisper-dictate-dictate.desktop 16777272$" "$FAKE_SEQ")" -le 3 ]' \
  "$(cat "$FAKE_SEQ" 2>/dev/null)"

# A clean first-try bind must not log the retry line and must send exactly one set per entry: a regression that
# always loops (or always sends an extra pass) has to fail loudly.
: > "$FAKE_SEQ"
DICTATE_CHORD_DICTATE=F8 DICTATE_CHORD_TRANSLATE=Ctrl+F8 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/norety.txt" 2>&1
rc=$?
check "rebind: a clean bind retries zero times (no 'took … after' line, one set per entry)" \
  '[ "$rc" = 0 ] && has "$T/norety.txt" "shortcuts: KGlobalAccel rebound (F8 · Ctrl+F8)" && ! has "$T/norety.txt" "took " && [ "$(grep -c "^dbus setShortcut whisper-dictate-dictate.desktop 16777271$" "$FAKE_SEQ")" = 1 ]' \
  "$(cat "$T/norety.txt") $(cat "$FAKE_SEQ" 2>/dev/null)"
printf '[services][whisper-dictate.desktop]\n_launch=Meta+Alt+D\n' > "$FAKE_KGSRC"   # back to a pre-fix leftover

# No session bus (the helper is a user service and can come back without one): the chords still get written and the
# stale override is still dropped, so the new chord is what KDE loads at the next sign-in.
: > "$FAKE_SEQ"
DBUS_SESSION_BUS_ADDRESS= DICTATE_CHORD_DICTATE=F8 DICTATE_CHORD_TRANSLATE=Ctrl+F8 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/nobus.txt" 2>&1
rc=$?
check "rebind: no session bus → a note, no D-Bus call, the stale overrides dropped" \
  '[ "$rc" = 0 ] && has "$T/nobus.txt" "shortcuts: live rebind skipped (no session bus)" && ! has "$FAKE_SEQ" "^dbus " && [ "$(grep -c "^kwrite delete " "$FAKE_SEQ")" = 5 ]' \
  "$(cat "$T/nobus.txt") $(cat "$FAKE_SEQ" 2>/dev/null)"

# Not KDE: nothing is rebound (there is no KGlobalAccel to talk to), and the step says why instead of going quiet.
: > "$FAKE_SEQ"
XDG_CURRENT_DESKTOP=GNOME DICTATE_CHORD_DICTATE=F8 DICTATE_CHORD_TRANSLATE=Ctrl+F8 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/gnome2.txt" 2>&1
rc=$?
check "rebind: a named other desktop is skipped with the reason, and no D-Bus call is made" \
  '[ "$rc" = 0 ] && has "$T/gnome2.txt" "shortcuts: live rebind skipped (not a KDE session)" && ! has "$FAKE_SEQ" "^dbus "' \
  "$(cat "$T/gnome2.txt") $(cat "$FAKE_SEQ" 2>/dev/null)"

# The helper's own environment (owner-reported 2026-10-27): a systemd user service has NO desktop variables, only
# PATH, XDG_RUNTIME_DIR and DBUS_SESSION_BUS_ADDRESS. The KDE check used to read only XDG_CURRENT_DESKTOP, found
# nothing, skipped the rebind silently and the changed chord never applied. It now falls back to the session bus.
: > "$FAKE_SEQ"
env -u XDG_CURRENT_DESKTOP -u XDG_SESSION_DESKTOP -u DESKTOP_SESSION \
  DICTATE_CHORD_DICTATE=F8 DICTATE_CHORD_TRANSLATE=Ctrl+F8 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/helperenv.txt" 2>&1
rc=$?
check "helper env: no desktop variables at all → KDE is found on the bus and the rebind runs" \
  '[ "$rc" = 0 ] && has "$T/helperenv.txt" "shortcuts: KGlobalAccel rebound (F8 · Ctrl+F8)" && has "$FAKE_SEQ" "^dbus NameHasOwner org.kde.kglobalaccel$"' \
  "$(cat "$T/helperenv.txt") $(cat "$FAKE_SEQ" 2>/dev/null)"
check "helper env: the new chords really were pushed to KGlobalAccel" \
  'has "$FAKE_SEQ" "^dbus setShortcut whisper-dictate-dictate.desktop 16777271$" && has "$FAKE_SEQ" "^dbus setShortcut whisper-dictate-translate.desktop 83886135$"' \
  "$(cat "$FAKE_SEQ" 2>/dev/null)"

# Same environment, but the bus has no KDE on it: skipped, with the reason (never silent).
: > "$FAKE_SEQ"
env -u XDG_CURRENT_DESKTOP -u XDG_SESSION_DESKTOP -u DESKTOP_SESSION FAKE_KDE_BUS=0 \
  DICTATE_CHORD_DICTATE=F8 DICTATE_CHORD_TRANSLATE=Ctrl+F8 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/busgnome.txt" 2>&1
rc=$?
check "helper env: a bus without KDE is skipped with the reason" \
  '[ "$rc" = 0 ] && has "$T/busgnome.txt" "shortcuts: live rebind skipped (not a KDE session)" && ! has "$FAKE_SEQ" "^dbus setShortcut"' \
  "$(cat "$T/busgnome.txt") $(cat "$FAKE_SEQ" 2>/dev/null)"

# No desktop variables AND no bus: skipped with the bus reason (the old code said nothing at all here).
: > "$FAKE_SEQ"
env -u XDG_CURRENT_DESKTOP -u XDG_SESSION_DESKTOP -u DESKTOP_SESSION DBUS_SESSION_BUS_ADDRESS= \
  DICTATE_CHORD_DICTATE=F8 DICTATE_CHORD_TRANSLATE=Ctrl+F8 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/helpernobus.txt" 2>&1
rc=$?
check "helper env: no desktop variables and no bus → skipped with the bus reason" \
  '[ "$rc" = 0 ] && has "$T/helpernobus.txt" "shortcuts: live rebind skipped (no session bus)" && ! has "$FAKE_SEQ" "^dbus "' \
  "$(cat "$T/helpernobus.txt") $(cat "$FAKE_SEQ" 2>/dev/null)"

# =========================================================== the KDE paste needs no package (S4/#45)
# On KDE Wayland the Remote Desktop portal ships with Plasma and KWin drives its own virtual keyboard, so the
# Enable card's app step says so instead of leaving the owner wondering what to install. Plain X11/GNOME stays quiet.
XDG_CURRENT_DESKTOP=KDE WAYLAND_DISPLAY=wayland-1 sh "$T/repo/worker/dictate-install.sh" step enable app \
  > "$T/kde-note.txt" 2>&1
check "KDE Wayland: the app step says the paste needs no package" \
  'has "$T/kde-note.txt" "KDE paste: nothing to install"' "$(cat "$T/kde-note.txt")"
XDG_CURRENT_DESKTOP=GNOME sh "$T/repo/worker/dictate-install.sh" step enable app > "$T/gnome-note.txt" 2>&1
check "other desktops: no KDE note" '! has "$T/gnome-note.txt" "KDE paste"'

# =========================================================== the KDE paste token survives a turn-off
# Design #45 45f / owner decision D8: the grant is a permission in ~/.local/state/whisper-asr/portal-token
# (0600). Turning the feature off must not throw it away — only uninstall does.
mkdir -p "$HOME/.local/state/whisper-asr"
printf '{"version": 2, "restore_token": "fake", "persist_mode": 2}\n' > "$HOME/.local/state/whisper-asr/portal-token"
chmod 600 "$HOME/.local/state/whisper-asr/portal-token"

# =========================================================== turn off: app + menu entry stay, chords and autostart go
act dictate-to01 dictate_turn_off
wait_for 15 done_any dictate-to01
check "turn_off: done" 'status_is dictate-to01 done' "$(cat "$H/status/dictate-to01.json")"
check "turn_off: stop, shortcuts, autostart" \
  '[ "$(grep -o "\"key\": \"[a-z_]*\"" "$H/status/dictate-to01.json" | tr "\n" " ")" = "\"key\": \"stop\" \"key\": \"shortcuts\" \"key\": \"autostart\" " ]'
check "turn_off: the app is stopped" '[ -z "$(pgrep -f -- "$APP_BIN")" ]'
check "turn_off: the app and its visible entry stay installed" '[ -x "$APP_BIN" ] && [ -f "$ENTRY" ]'
check "turn_off: the visible entry no longer carries a chord" '! has "$ENTRY" "X-KDE-Shortcuts="'
check "turn_off: both hidden entries are gone (no chord can launch a verbless app)" '[ ! -e "$DENTRY" ] && [ ! -e "$TENTRY" ]'
check "turn_off: the visible entry still opens the app" 'has "$ENTRY" "^Exec=\"$APP_BIN\"$"' "$(cat "$ENTRY")"
check "turn_off: autostart is gone" '[ ! -e "$AUTOSTART" ]'
check "turn_off: the KDE paste token is kept (it is not a setting)" \
  '[ -f "$HOME/.local/state/whisper-asr/portal-token" ]'
check "turn_off: dictate.json says stopped, no chords, no autostart" \
  'has "$H/dictate.json" "\"installed\": true" && has "$H/dictate.json" "\"running\": false" && has "$H/dictate.json" "\"autostart\": false" && has "$H/dictate.json" "\"shortcuts\": {\"dictate\": null, \"translate\": null[^}]*}"' \
  "$(cat "$H/dictate.json")"

# =========================================================== turn_off → enable binds again (W3)
# Owner-visible: after turn_off the hidden entries are deleted and KGlobalAccel drops their actions, so the enable
# that follows could bind nothing and ended at "applies at the next sign-in" even though both steps said done
# (measured live on KWin 6.8.1, 2026-10-27). FAKE_DBUS_SET_REFUSALS=2 models the measured recovery: the first two
# sets are accepted with an empty reply and bind nothing, then the action is back.
rm -f "$FAKE_DBUS_KEYS"/*.refusals                 # a clean slate: the dropped action is the thing under test
: > "$FAKE_SEQ"
DICTATE_CHORD_DICTATE=Meta+Ctrl+D DICTATE_CHORD_TRANSLATE=Meta+Alt+T \
  sh "$T/repo/worker/dictate-install.sh" step enable shortcuts > "$T/redo1.txt" 2>&1
rc=$?
check "redo: the first enable binds both chords" \
  '[ "$rc" = 0 ] && [ "$(cat "$FAKE_DBUS_KEYS/whisper-dictate-dictate.desktop")" = 335544388 ] && [ "$(cat "$FAKE_DBUS_KEYS/whisper-dictate-translate.desktop")" = 402653268 ]' \
  "$(cat "$T/redo1.txt") $(cat "$FAKE_SEQ" 2>/dev/null)"
: > "$FAKE_SEQ"
DICTATE_CHORD_DICTATE=Meta+Ctrl+D DICTATE_CHORD_TRANSLATE=Meta+Alt+T \
  sh "$T/repo/worker/dictate-install.sh" step turn_off shortcuts > "$T/redo2.txt" 2>&1
rc=$?
check "redo: turn_off releases both grabs" \
  '[ "$rc" = 0 ] && has "$FAKE_SEQ" "^dbus setShortcut whisper-dictate-dictate.desktop 0$" && has "$FAKE_SEQ" "^dbus setShortcut whisper-dictate-translate.desktop 0$"' \
  "$(cat "$T/redo2.txt") $(cat "$FAKE_SEQ" 2>/dev/null)"
: > "$FAKE_SEQ"
FAKE_DBUS_SET_REFUSALS=2 DICTATE_KDE_SETTLE_SEC=5 \
  DICTATE_CHORD_DICTATE=Meta+Ctrl+D DICTATE_CHORD_TRANSLATE=Meta+Alt+T \
  sh "$T/repo/worker/dictate-install.sh" step enable shortcuts > "$T/redo3.txt" 2>&1
rc=$?
check "redo: the enable after a turn_off binds both live instead of deferring to the next sign-in" \
  '[ "$rc" = 0 ] && has "$T/redo3.txt" "shortcuts: KGlobalAccel rebound (Meta+Ctrl+D · Meta+Alt+T)" && [ "$(cat "$FAKE_DBUS_KEYS/whisper-dictate-dictate.desktop")" = 335544388 ] && [ "$(cat "$FAKE_DBUS_KEYS/whisper-dictate-translate.desktop")" = 402653268 ]' \
  "$(cat "$T/redo3.txt") $(cat "$FAKE_SEQ" 2>/dev/null)"
check "redo: it had to retry the set before the chords could stick" \
  'has "$T/redo3.txt" "took Meta+Ctrl+D after" && has "$T/redo3.txt" "took Meta+Alt+T after"' "$(cat "$T/redo3.txt")"
rm -f "$FAKE_DBUS_KEYS"/*.refusals                 # later cases assume KGlobalAccel takes a set at once

# =========================================================== autostart on/off
act dictate-au01 dictate_autostart ',"autostart":true'
wait_for 15 done_any dictate-au01
check "autostart on: written" 'status_is dictate-au01 done && [ -f "$AUTOSTART" ] && has "$H/dictate.json" "\"autostart\": true"'
act dictate-au02 dictate_autostart ',"autostart":false'
wait_for 15 done_any dictate-au02
check "autostart off: removed" 'status_is dictate-au02 done && [ ! -e "$AUTOSTART" ] && has "$H/dictate.json" "\"autostart\": false"'

# =========================================================== open (start with settings)
act dictate-op01 dictate_open
wait_for 15 done_any dictate-op01
check "open: the Open app step is done and the app runs" \
  'status_is dictate-op01 done && has "$H/status/dictate-op01.json" "\"key\": \"open_app\", \"label\": \"Open app\", \"status\": \"done\"" && [ -n "$(pgrep -f -- "$APP_BIN")" ]' \
  "$(cat "$H/status/dictate-op01.json")"
check "open: started with --settings" 'has "$FAKE_APP_LOG" "--settings"'
check "open: dictate.json says running" 'has "$H/dictate.json" "\"running\": true"'

# N1 (QA, 31 Oct): the card's Open app button is only rendered while the app runs, and `start_app settings` used to
# answer "already running" without forwarding anything — so the single-key row's "Change it in Whisper Dictate →
# Settings" opened nothing. The app is a single instance: `--settings` is a verb forwarded over its own socket.
cp "$APP_BIN" "$T/app.bin.orig"        # the suite's fake app (later cases assert its env log): restored below
inst() { HOME="$T/home" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" sh "$T/repo/worker/dictate-install.sh" "$@"; }
app_calls() { wc -l < "$FAKE_APP_LOG" | tr -d ' '; }
app_last() { tail -n 1 "$FAKE_APP_LOG" 2>/dev/null; }
inst stop >/dev/null 2>&1
cat > "$APP_BIN" <<'EOF'
#!/bin/sh
# argv recorder for the Open app cases: a plain start stays alive like the GTK app; --settings is the forward and
# exits (FAKE_EXIT_ON_SETTINGS=0 models the first launch, which keeps its window and stays; FAKE_FAIL_SETTINGS=1
# models a running app that does not answer the forward)
echo "$*" >> "$FAKE_APP_LOG"
if [ "${1:-}" = --settings ]; then
  [ "${FAKE_FAIL_SETTINGS:-0}" = 1 ] && exit 1
  [ "${FAKE_EXIT_ON_SETTINGS:-1}" = 1 ] && exit 0
fi
sleep 60
EOF
chmod +x "$APP_BIN"
: > "$FAKE_APP_LOG"
out=$(inst start 2>&1)
check "open: nothing running, a plain start launches the app with no verb" \
  'printf "%s\n" "$out" | grep -q "started (pid" && [ "$(app_calls)" = 1 ] && [ -z "$(app_last)" ] && [ -n "$(pgrep -f -- "$APP_BIN")" ]' \
  "out: $out log: $(cat "$FAKE_APP_LOG" 2>/dev/null)"
out=$(inst start 2>&1)
check "open: with the app running, a plain start still just notes it (no second launch)" \
  'printf "%s\n" "$out" | grep -q "already running (pid " && [ "$(app_calls)" = 1 ]' \
  "out: $out log: $(cat "$FAKE_APP_LOG" 2>/dev/null)"
: > "$FAKE_APP_LOG"
out=$(inst step open open_app 2>&1); rc=$?
check "open: with the app running, Open app forwards --settings to it (one argv, no second instance)" \
  '[ "$rc" = 0 ] && [ "$(app_calls)" = 1 ] && [ "$(app_last)" = "--settings" ] && printf "%s\n" "$out" | grep -q "opened Settings in the running app (pid " && [ "$(pgrep -f -- "$APP_BIN" | wc -l | tr -d " ")" = 1 ]' \
  "rc=$rc out=$out log: $(cat "$FAKE_APP_LOG" 2>/dev/null) pids: $(pgrep -af -- "$APP_BIN" 2>/dev/null)"
inst stop >/dev/null 2>&1
: > "$FAKE_APP_LOG"
out=$(env FAKE_EXIT_ON_SETTINGS=0 sh "$T/repo/worker/dictate-install.sh" step open open_app 2>&1); rc=$?
check "open: nothing running, Open app launches the app with --settings" \
  '[ "$rc" = 0 ] && [ "$(app_last)" = "--settings" ] && printf "%s\n" "$out" | grep -q "started (pid"' \
  "rc=$rc out=$out log: $(cat "$FAKE_APP_LOG" 2>/dev/null)"
out=$(env FAKE_FAIL_SETTINGS=1 sh "$T/repo/worker/dictate-install.sh" step open open_app 2>&1); rc=$?
check "open: a forward the running app does not answer fails honestly (never claims it opened)" \
  '[ "$rc" != 0 ] && printf "%s\n" "$out" | grep -q "Couldn.t open Whisper Dictate.s Settings" && ! printf "%s\n" "$out" | grep -q "opened Settings"' \
  "rc=$rc out=$out"
inst stop >/dev/null 2>&1
cp "$T/app.bin.orig" "$APP_BIN"        # later cases need the suite's fake app (its env log)

# =========================================================== uninstall keeps the settings by default
act dictate-un01 dictate_uninstall ',"remove_settings":false'
wait_for 15 done_any dictate-un01
check "uninstall: done" 'status_is dictate-un01 done' "$(cat "$H/status/dictate-un01.json")"
check "uninstall: six steps" '[ "$(grep -o "\"key\": \"[a-z_]*\"" "$H/status/dictate-un01.json" | wc -l | tr -d " ")" = 6 ]'
check "uninstall: app, dictate.sh, share dir and entries are gone" '[ ! -e "$APP_BIN" ] && [ ! -e "$HOME/.local/bin/dictate.sh" ] && [ ! -e "$SHARE" ] && [ ! -e "$ENTRY" ] && [ ! -e "$DENTRY" ] && [ ! -e "$TENTRY" ]'
check "uninstall: the menu entry step removed all three entries" \
  'has "$H/logs/dictate-un01.log" "removed ~/.local/share/applications/whisper-dictate.desktop" && has "$H/logs/dictate-un01.log" "whisper-dictate-dictate.desktop" && has "$H/logs/dictate-un01.log" "whisper-dictate-translate.desktop"' \
  "$(cat "$H/logs/dictate-un01.log")"
check "uninstall: autostart gone and the app stopped" '[ ! -e "$AUTOSTART" ] && [ -z "$(pgrep -f -- "$APP_BIN")" ]'
check "uninstall: the config is kept by default" '[ -f "$CONF" ] && has "$CONF" "^PASSWORD=hunter2$"'
check "uninstall: the KDE paste token is gone" '[ ! -e "$HOME/.local/state/whisper-asr/portal-token" ]'
check "uninstall: the exact revoke command is printed" \
  'has "$H/logs/dictate-un01.log" "flatpak permission-remove remote-desktop"'
check "uninstall: dictate.json says the app is gone while the state folder stays" \
  '[ -d "$HOME/.local/state/whisper-asr" ] && [ -f "$HOME/.local/state/whisper-asr/dictate.log" ]'
check "uninstall: the settings step says so" 'has "$H/logs/dictate-un01.log" "settings kept"'
check "uninstall: dictate.json says not installed, with no version" 'has "$H/dictate.json" "\"installed\": false" && has "$H/dictate.json" "\"version\": null" && has "$H/dictate.json" "\"running\": false"'

# =========================================================== uninstall releases the grabs of deleted entries (W2)
# Found in review (2026-10-27): the menu_entry step deletes all three .desktop files before the shortcuts step runs,
# and every release/forget was gated on that file existing — so Meta+Ctrl+D / Meta+Alt+T stayed grabbed by
# components that no longer existed until sign-out, and the owner could not reuse those chords. The action id is
# built from the fixed entry name, so the release has to work with the entries already gone.
: > "$FAKE_SEQ"
rm -f "$ENTRY" "$DENTRY" "$TENTRY"
printf '335544388' > "$FAKE_DBUS_KEYS/whisper-dictate-dictate.desktop"        # Meta+Ctrl+D still held...
printf '402653268' > "$FAKE_DBUS_KEYS/whisper-dictate-translate.desktop"      # ...and Meta+Alt+T
sh "$T/repo/worker/dictate-install.sh" step uninstall shortcuts > "$T/un-gone.txt" 2>&1
rc=$?
check "uninstall with the entries already gone: both grabs are released" \
  '[ "$rc" = 0 ] && has "$FAKE_SEQ" "^dbus setShortcut whisper-dictate-dictate.desktop 0$" && has "$FAKE_SEQ" "^dbus setShortcut whisper-dictate-translate.desktop 0$"' \
  "$(cat "$T/un-gone.txt") $(cat "$FAKE_SEQ" 2>/dev/null)"
check "uninstall with the entries already gone: both remembered chords are forgotten" \
  'has "$FAKE_SEQ" "^kwrite delete services\]\[whisper-dictate-dictate.desktop$" && has "$FAKE_SEQ" "^kwrite delete services\]\[whisper-dictate-translate.desktop$"' \
  "$(cat "$FAKE_SEQ" 2>/dev/null)"
check "uninstall with the entries already gone: KGlobalAccel is left with no grab of ours and the step says so" \
  'has "$T/un-gone.txt" "no shortcut registration left" && ! has "$FAKE_SEQ" "^dbus setShortcut whisper-dictate-dictate.desktop 335544388$"' \
  "$(cat "$T/un-gone.txt") $(cat "$FAKE_SEQ" 2>/dev/null)"
check "uninstall with the entries already gone: no grab is left behind" \
  '! has "$FAKE_DBUS_KEYS/whisper-dictate-dictate.desktop" "^335544388$" && ! has "$FAKE_DBUS_KEYS/whisper-dictate-translate.desktop" "^402653268$"'
# The same release path without a session bus: nothing can be released, but the remembered chords must still be
# forgotten (they are read from kglobalshortcutsrc by the fixed entry name — no .desktop file needed), or the next
# sign-in would bring the old chords back on components that were just uninstalled.
: > "$FAKE_SEQ"
DBUS_SESSION_BUS_ADDRESS= sh "$T/repo/worker/dictate-install.sh" step uninstall shortcuts > "$T/un-gone2.txt" 2>&1
rc=$?
check "uninstall with the entries gone and no bus: the overrides are still forgotten, no D-Bus call" \
  '[ "$rc" = 0 ] && has "$T/un-gone2.txt" "shortcuts: the chords could not be released (no session bus)" && ! has "$FAKE_SEQ" "^dbus " && [ "$(grep -c "^kwrite delete " "$FAKE_SEQ")" = 5 ]' \
  "$(cat "$T/un-gone2.txt") $(cat "$FAKE_SEQ" 2>/dev/null)"

# The token note is earned, not decorative: with no token the step must not claim it removed one, and
# the revoke command (the only way to drop KDE's own record) is still printed.
sh "$T/repo/worker/dictate-install.sh" step uninstall app > "$T/uninstall-no-token.txt" 2>&1
check "uninstall without a token: no false removal note, the revoke command stays" \
  '! has "$T/uninstall-no-token.txt" "KDE paste token" && has "$T/uninstall-no-token.txt" "flatpak permission-remove remote-desktop"' \
  "$(cat "$T/uninstall-no-token.txt")"

# =========================================================== uninstall with remove_settings
act dictate-en03 dictate_enable ',"app_url":"http://127.0.0.1:8010","shortcuts":{"dictate":"Meta+Alt+D","translate":"Meta+Alt+T"},"autostart":true'
wait_for 15 done_any dictate-en03
check "re-enable after uninstall: done, config reused" 'status_is dictate-en03 done && has "$CONF" "^PASSWORD=hunter2$" && [ -x "$APP_BIN" ]'
act dictate-un02 dictate_uninstall ',"remove_settings":true'
wait_for 15 done_any dictate-un02
check "uninstall with remove_settings: done" 'status_is dictate-un02 done' "$(cat "$H/status/dictate-un02.json")"
check "uninstall with remove_settings: config and state are gone" '[ ! -e "$CONF" ] && [ ! -e "$HOME/.local/state/whisper-asr" ]'
check "uninstall with remove_settings: the settings step says removed" 'has "$H/logs/dictate-un02.log" "settings removed"'

# =========================================================== Open app without the app: its own honest error (S6)
act dictate-op02 dictate_open
wait_for 15 done_any dictate-op02
check "open without the app: the Open app step fails, not Start" \
  'has "$H/status/dictate-op02.json" "\"key\": \"open_app\", \"label\": \"Open app\", \"status\": \"failed\"" && ! has "$H/status/dictate-op02.json" "\"key\": \"start\""' \
  "$(cat "$H/status/dictate-op02.json")"
check "open without the app: the error says what to do" \
  'status_is dictate-op02 failed && has "$H/status/dictate-op02.json" "Open app failed: Whisper Dictate isn'"'"'t installed — use Enable dictation first."' \
  "$(cat "$H/status/dictate-op02.json")"

# =========================================================== uninstall with no config: nothing claimed as kept (S5)
act dictate-un03 dictate_uninstall
wait_for 15 done_any dictate-un03
check "uninstall without a config: no settings claimed as kept" \
  'status_is dictate-un03 done && has "$H/logs/dictate-un03.log" "no settings to keep" && ! has "$H/logs/dictate-un03.log" "settings kept"' \
  "$(cat "$H/logs/dictate-un03.log")"

# =========================================================== a read-only applications folder fails one step only
fresh_home
mkdir -p "$APPS"; chmod 500 "$APPS"
act dictate-ro01 dictate_enable ',"app_url":"http://127.0.0.1:8010","shortcuts":{"dictate":"Meta+Alt+D","translate":"Meta+Alt+T"},"autostart":true'
wait_for 15 done_any dictate-ro01
ST="$H/status/dictate-ro01.json"
check "read-only applications: the action fails" 'status_is dictate-ro01 failed'
check "read-only applications: only menu_entry failed" \
  'has "$ST" "\"key\": \"app\", \"label\": \"Whisper Dictate app\", \"status\": \"done\"" && has "$ST" "\"key\": \"menu_entry\", \"label\": \"Application menu entry\", \"status\": \"failed\""'
check "read-only applications: later steps stay pending" \
  'has "$ST" "\"key\": \"shortcuts\", \"label\": \"Shortcuts\", \"status\": \"pending\"" && has "$ST" "\"key\": \"autostart\", \"label\": \"Autostart\", \"status\": \"pending\"" && has "$ST" "\"key\": \"start\", \"label\": \"Start\", \"status\": \"pending\""'
check "read-only applications: the error names the path and the reason" \
  'has "$ST" "Couldn'"'"'t write ~/.local/share/applications" && has "$ST" "read-only" && has "$ST" "Nothing else was changed"' \
  "$(cat "$ST")"
check "read-only applications: the app step's work is not rolled back" '[ -x "$APP_BIN" ] && [ -f "$SHARE/dictate_core.py" ]'
check "read-only applications: nothing was started, no autostart written" '[ ! -e "$AUTOSTART" ] && [ -z "$(pgrep -f -- "$APP_BIN")" ]'
chmod 700 "$APPS"

# =========================================================== system packages: Enable installs only what is missing
# The owner asked for one click and no terminal, so Enable first checks each component the app needs and installs
# the missing ones. Every case below runs the installer directly with a PATH of the shell tools plus exactly the
# stub components named, so a component is missing because nothing provides it — never because of what this machine
# happens to have. The package managers and the elevators (pkexec, sudo) are recorders: nothing is installed.
# The components are split (W3): a required one (recorder, a typing path — wtype or xdotool —, GTK 3, AppIndicator)
# that cannot be installed fails the step; an optional one (notifications, the second typing path, KDE's
# kbuildsycoca6) is noted and never fails Enable, so the later steps still install the app and its shortcuts.
cat > "$T/pkg/py" <<'EOF'
#!/bin/sh
# fake python3: `-c` is the GTK 4 + libadwaita check, `-` (stdin) is the Gtk4LayerShell typelib check
case "${1:-}" in
  -c) exit "${FAKE_PY_GTK:-0}" ;;
  -) cat >/dev/null; exit "${FAKE_PY_IND:-0}" ;;
esac
exit 0
EOF
cat > "$T/pkg/mgr" <<'EOF'
#!/bin/sh
echo "${0##*/} $*" >> "${FAKE_PKG_CALLS:?}"
if [ -n "${FAKE_PKG_CREATE:-}" ]; then            # pretend the package installed something: create a command
  printf '#!/bin/sh\nexit 0\n' > "$FAKE_PKG_CREATE"
  chmod +x "$FAKE_PKG_CREATE"
fi
exit "${FAKE_PKG_RC:-0}"
EOF
cat > "$T/pkg/pkexec" <<'EOF'
#!/bin/sh
echo "pkexec $*" >> "${FAKE_ELEV_CALLS:?}"
exec "$@"
EOF
cat > "$T/pkg/sudo" <<'EOF'
#!/bin/sh
echo "sudo $*" >> "${FAKE_ELEV_CALLS:?}"
if [ "${1:-}" = -n ] && [ "${2:-}" = true ]; then exit "${FAKE_SUDO_RC:-1}"; fi
[ "${1:-}" = -n ] && shift
exec "$@"
EOF
chmod +x "$T/pkg/py" "$T/pkg/mgr" "$T/pkg/pkexec" "$T/pkg/sudo"
: > "$FAKE_PKG_CALLS"; : > "$T/elev.calls"

pkg_case() {  # component...: a fresh stub PATH holding python3 and exactly these commands
  rm -rf "$T/stubs"; mkdir -p "$T/stubs"
  cp "$T/pkg/py" "$T/stubs/python3"
  for _c in "$@"; do printf '#!/bin/sh\nexit 0\n' > "$T/stubs/$_c"; done
  chmod +x "$T/stubs"/* 2>/dev/null
}
pkg_mgr() {  # manager: make that package manager available (a recorder)
  cp "$T/pkg/mgr" "$T/stubs/$1"
  chmod +x "$T/stubs/$1"
}
run_pkg_step() {  # env assignments... -> PKG_TEXT, PKG_RC (the packages step, in its own PATH and HOME)
  # stdin is /dev/null and the output a pipe, so the step never sees a terminal: which elevator it picks (W4) is
  # the same whether this file is run from a terminal or from a log, and a case that says "no elevator" really has
  # none (nothing that can elevate is on the restricted PATH).
  # "No desktop variable" must also mean "no way to tell": the rebind's bus fallback would otherwise find this
  # machine's real KDE through the inherited hook/bus and add kservice to every expectation.
  PKG_RC=0
  PKG_TEXT=$(env -u DISPLAY -u WAYLAND_DISPLAY -u XDG_CURRENT_DESKTOP -u XDG_SESSION_DESKTOP \
    -u DESKTOP_SESSION -u XDG_SESSION_TYPE -u DICTATE_DBUS_SEND DBUS_SESSION_BUS_ADDRESS= \
    XDG_RUNTIME_DIR="$T/norun" PATH="$T/stubs:$T/tools" HOME="$T/home" DICTATE_SRC="$T/src" \
    DICTATE_KBUILDSYCOCA="$T/bin/kbuildsycoca6" DICTATE_PYTHON="$T/stubs/python3" \
    "$@" /bin/sh "$T/repo/worker/dictate-install.sh" step enable packages 2>&1 < /dev/null) || PKG_RC=$?
}
dry_line() { printf '%s\n' "$PKG_TEXT" | sed -n 's/^system packages: would run: //p'; }

pkg_case pw-record wtype xdotool notify-send kbuildsycoca6
run_pkg_step
check "packages: a machine that has everything installs nothing (no package manager needed at all)" \
  '[ "$PKG_RC" = 0 ] && [ "$PKG_TEXT" = "system packages: everything already installed" ]' "$PKG_TEXT"

pkg_case pw-record xdotool notify-send
pkg_mgr pacman
: > "$FAKE_PKG_CALLS"
run_pkg_step DICTATE_PKG=pacman DICTATE_PKG_DRY_RUN=1
check "packages: only the missing component's package is named" \
  '[ "$PKG_RC" = 0 ] && [ "$(dry_line)" = "sudo pacman -S --needed --noconfirm wtype" ]' "$PKG_TEXT"
check "packages: the dry run runs nothing" '[ ! -s "$FAKE_PKG_CALLS" ]' "$(cat "$FAKE_PKG_CALLS")"

pkg_case pw-record wtype xdotool notify-send
pkg_mgr pacman
run_pkg_step DICTATE_PKG=pacman FAKE_PY_GTK=1
check "packages: missing GTK 4 / libadwaita -> gtk4 libadwaita python-gobject" \
  '[ "$(dry_line)" = "sudo pacman -S --needed --noconfirm gtk4 libadwaita python-gobject" ]' "$PKG_TEXT"
run_pkg_step DICTATE_PKG=pacman FAKE_PY_IND=1
check "packages: no AppIndicator any more (the GTK 4 app draws its own tray); X11 needs no layer-shell" \
  '[ "$PKG_TEXT" = "system packages: everything already installed" ]' "$PKG_TEXT"
cp "$T/pkg/py" "$T/stubs/wl-paste"; cp "$T/pkg/py" "$T/stubs/wl-copy"
run_pkg_step DICTATE_PKG=pacman FAKE_PY_IND=1 XDG_SESSION_TYPE=wayland
check "packages: on Wayland, a missing Gtk4LayerShell typelib adds gtk4-layer-shell (optional)" \
  '[ "$PKG_RC" = 0 ] && [ "$(dry_line)" = "sudo pacman -S --needed --noconfirm gtk4-layer-shell" ]' "$PKG_TEXT"

pkg_case pw-record wtype xdotool
pkg_mgr apt-get
run_pkg_step DICTATE_PKG=apt-get
check "packages: apt names (notify-send -> libnotify-bin)" \
  '[ "$(dry_line)" = "sudo apt-get install -y libnotify-bin" ]' "$PKG_TEXT"
pkg_case wtype xdotool
pkg_mgr dnf
run_pkg_step DICTATE_PKG=dnf
check "packages: dnf names, two packages in one command" \
  '[ "$(dry_line)" = "sudo dnf install -y pipewire-utils libnotify" ]' "$PKG_TEXT"
pkg_case pw-record wtype notify-send
pkg_mgr zypper
run_pkg_step DICTATE_PKG=zypper
check "packages: zypper names" '[ "$(dry_line)" = "sudo zypper --non-interactive install xdotool" ]' "$PKG_TEXT"
pkg_case pw-record notify-send                 # neither typing tool: the typing PATH itself is required
pkg_mgr dnf
run_pkg_step DICTATE_PKG=dnf
check "packages: no typing tool at all -> both are installed (the typing path is required)" \
  '[ "$(dry_line)" = "sudo dnf install -y wtype xdotool" ]' "$PKG_TEXT"

pkg_case pw-record wtype xdotool notify-send
pkg_mgr pacman
run_pkg_step DICTATE_PKG=pacman XDG_CURRENT_DESKTOP=KDE
check "packages: on KDE, a missing kbuildsycoca6 adds kservice" \
  '[ "$(dry_line)" = "sudo pacman -S --needed --noconfirm kservice" ]' "$PKG_TEXT"
run_pkg_step DICTATE_PKG=pacman XDG_CURRENT_DESKTOP=GNOME
check "packages: another desktop never installs kservice" \
  '[ "$PKG_TEXT" = "system packages: everything already installed" ]' "$PKG_TEXT"
pkg_case pw-record wtype xdotool notify-send kbuildsycoca6
run_pkg_step DICTATE_PKG=pacman XDG_CURRENT_DESKTOP=KDE
check "packages: KDE with kbuildsycoca6 installed installs nothing" \
  '[ "$PKG_TEXT" = "system packages: everything already installed" ]' "$PKG_TEXT"

pkg_case pw-record wtype xdotool notify-send
pkg_mgr pacman
run_pkg_step DICTATE_PKG=pacman XDG_SESSION_TYPE=wayland
check "packages: on Wayland, a missing wl-paste adds wl-clipboard (optional)" \
  '[ "$PKG_RC" = 0 ] && [ "$(dry_line)" = "sudo pacman -S --needed --noconfirm wl-clipboard" ]' "$PKG_TEXT"
run_pkg_step DICTATE_PKG=pacman XDG_SESSION_TYPE=x11
check "packages: X11 never installs wl-clipboard" \
  '[ "$PKG_TEXT" = "system packages: everything already installed" ]' "$PKG_TEXT"
pkg_case pw-record wtype xdotool notify-send wl-paste
run_pkg_step DICTATE_PKG=pacman XDG_SESSION_TYPE=wayland
check "packages: Wayland with wl-paste installed installs nothing" \
  '[ "$PKG_TEXT" = "system packages: everything already installed" ]' "$PKG_TEXT"

# a real run, with the package manager and pkexec both stubs: the manager "installs" wtype by creating it
pkg_case pw-record xdotool notify-send
pkg_mgr pacman
cp "$T/pkg/pkexec" "$T/stubs/pkexec"
: > "$FAKE_PKG_CALLS"; : > "$T/elev.calls"
run_pkg_step DICTATE_PKG=pacman DICTATE_PKG_DRY_RUN=0 DISPLAY=:99 DICTATE_PKEXEC="$T/stubs/pkexec" \
  FAKE_ELEV_CALLS="$T/elev.calls" FAKE_PKG_CREATE="$T/stubs/wtype"
check "packages: from a graphical session it installs through pkexec, then re-checks" \
  '[ "$PKG_RC" = 0 ] && [ "$(cat "$FAKE_PKG_CALLS")" = "pacman -S --needed --noconfirm wtype" ] && has "$T/elev.calls" "^pkexec pacman -S --needed --noconfirm wtype$" && printf "%s\n" "$PKG_TEXT" | grep -qx "system packages: installed wtype"' \
  "calls: $(cat "$FAKE_PKG_CALLS" 2>/dev/null); elev: $(cat "$T/elev.calls" 2>/dev/null); out: $PKG_TEXT"

# W4: the host helper runs under nohup with /dev/null, so it has no DISPLAY/WAYLAND_DISPLAY *and* no terminal.
# pkexec must still be tried (it fails fast there instead of hanging) rather than falling straight through to
# sudo or the manual command.
pkg_case pw-record xdotool notify-send
pkg_mgr pacman
cp "$T/pkg/pkexec" "$T/stubs/pkexec"
: > "$T/elev.calls"
run_pkg_step DICTATE_PKG=pacman DICTATE_PKG_DRY_RUN=0 DICTATE_PKEXEC="$T/stubs/pkexec" \
  FAKE_ELEV_CALLS="$T/elev.calls" FAKE_PKG_CREATE="$T/stubs/wtype"
check "packages: no display and no terminal -> pkexec is tried anyway (W4)" \
  '[ "$PKG_RC" = 0 ] && has "$T/elev.calls" "^pkexec pacman -S --needed --noconfirm wtype$" && printf "%s\n" "$PKG_TEXT" | grep -q "with pkexec (no display or terminal; tried anyway)"' \
  "elev: $(cat "$T/elev.calls" 2>/dev/null); out: $PKG_TEXT"

# and when that pkexec attempt fails (nothing to draw its window with), the step falls back to passwordless sudo
cat > "$T/pkg/pkexec-fail" <<'EOF'
#!/bin/sh
echo "pkexec $*" >> "${FAKE_ELEV_CALLS:?}"
exit 1
EOF
chmod +x "$T/pkg/pkexec-fail"
pkg_case pw-record xdotool notify-send
pkg_mgr pacman
cp "$T/pkg/sudo" "$T/stubs/sudo"
cp "$T/pkg/pkexec-fail" "$T/stubs/pkexec-fail"
: > "$T/elev.calls"
run_pkg_step DICTATE_PKG=pacman DICTATE_PKG_DRY_RUN=0 DICTATE_PKEXEC="$T/stubs/pkexec-fail" \
  FAKE_ELEV_CALLS="$T/elev.calls" FAKE_SUDO_RC=0 FAKE_PKG_CREATE="$T/stubs/wtype"
check "packages: a pkexec attempt that fails falls back to sudo -n (W4)" \
  '[ "$PKG_RC" = 0 ] && has "$T/elev.calls" "^pkexec pacman" && has "$T/elev.calls" "^sudo -n pacman -S --needed --noconfirm wtype$" && printf "%s\n" "$PKG_TEXT" | grep -q "the install through pkexec failed (exit 1)" && printf "%s\n" "$PKG_TEXT" | grep -qx "system packages: installed wtype"' \
  "elev: $(cat "$T/elev.calls" 2>/dev/null); out: $PKG_TEXT"

# a service may carry the session type but not DISPLAY: that alone is enough to prefer the graphical elevator
pkg_case pw-record xdotool notify-send
pkg_mgr pacman
cp "$T/pkg/pkexec" "$T/stubs/pkexec"
: > "$T/elev.calls"
run_pkg_step DICTATE_PKG=pacman DICTATE_PKG_DRY_RUN=0 XDG_SESSION_TYPE=wayland DICTATE_PKEXEC="$T/stubs/pkexec" \
  FAKE_ELEV_CALLS="$T/elev.calls" FAKE_PKG_CREATE="$T/stubs/wtype"
check "packages: XDG_SESSION_TYPE alone selects pkexec (a user service without DISPLAY) (W4)" \
  '[ "$PKG_RC" = 0 ] && printf "%s\n" "$PKG_TEXT" | grep -q "with pkexec (graphical session)"' "$PKG_TEXT"

# the re-check is honest: a REQUIRED component still missing after the manager "succeeded" fails the step
pkg_case xdotool notify-send                   # no pw-record: recording is required
pkg_mgr pacman
cp "$T/pkg/pkexec" "$T/stubs/pkexec"
run_pkg_step DICTATE_PKG=pacman DICTATE_PKG_DRY_RUN=0 DISPLAY=:99 DICTATE_PKEXEC="$T/stubs/pkexec" \
  FAKE_ELEV_CALLS="$T/elev.calls"               # the manager exits 0 but creates nothing
check "packages: a required component still missing after the install -> failed, with it named" \
  '[ "$PKG_RC" != 0 ] && printf "%s\n" "$PKG_TEXT" | grep -q "still missing: recording (pw-record)"' "$PKG_TEXT"

# the package manager's own stderr reaches the step log (the helper shows it in the action's log)
cp "$T/pkg/pkexec" "$T/stubs/pkexec"
run_pkg_step DICTATE_PKG=pacman DICTATE_PKG_DRY_RUN=0 DISPLAY=:99 DICTATE_PKEXEC="$T/stubs/pkexec" \
  FAKE_ELEV_CALLS="$T/elev.calls" FAKE_PKG_RC=1
check "packages: a failing installer is reported with its exit code and the copyable command" \
  '[ "$PKG_RC" != 0 ] && printf "%s\n" "$PKG_TEXT" | grep -q "the installer exited with 1" && printf "%s\n" "$PKG_TEXT" | grep -q "Run this in a terminal: sudo pacman -S --needed --noconfirm pipewire"' \
  "$PKG_TEXT"

# W3: optional components never fail Enable, whatever happens to their install. xdotool is optional here because
# wtype provides the typing path.
pkg_case pw-record wtype notify-send
pkg_mgr pacman
cp "$T/pkg/pkexec" "$T/stubs/pkexec"
run_pkg_step DICTATE_PKG=pacman DICTATE_PKG_DRY_RUN=0 DISPLAY=:99 DICTATE_PKEXEC="$T/stubs/pkexec" \
  FAKE_ELEV_CALLS="$T/elev.calls" FAKE_PKG_RC=1
check "packages: an optional install that fails -> noted, the step still succeeds (Enable continues)" \
  '[ "$PKG_RC" = 0 ] && printf "%s\n" "$PKG_TEXT" | grep -q "the install through pkexec failed (exit 1)" && printf "%s\n" "$PKG_TEXT" | grep -q "optional extras not installed: typing fallback (xdotool)"' \
  "$PKG_TEXT"
run_pkg_step DICTATE_PKG=pacman DICTATE_PKG_DRY_RUN=0 DISPLAY=:99 DICTATE_PKEXEC="$T/stubs/pkexec" \
  FAKE_ELEV_CALLS="$T/elev.calls"               # succeeds, but the optional component is still absent
check "packages: an optional extra still missing after a successful install -> done, not failed" \
  '[ "$PKG_RC" = 0 ] && printf "%s\n" "$PKG_TEXT" | grep -q "optional extras not installed: typing fallback (xdotool)" && ! printf "%s\n" "$PKG_TEXT" | grep -q "still missing:"' \
  "$PKG_TEXT"

# no display: passwordless sudo is used, and sudo is never allowed to prompt
pkg_case pw-record xdotool notify-send
pkg_mgr pacman
cp "$T/pkg/sudo" "$T/stubs/sudo"
: > "$T/elev.calls"
run_pkg_step DICTATE_PKG=pacman DICTATE_PKG_DRY_RUN=0 DICTATE_PKEXEC= FAKE_SUDO_RC=0 \
  FAKE_ELEV_CALLS="$T/elev.calls" FAKE_PKG_CREATE="$T/stubs/wtype"
check "packages: without a display it uses sudo -n (never an interactive prompt)" \
  '[ "$PKG_RC" = 0 ] && has "$T/elev.calls" "^sudo -n true$" && has "$T/elev.calls" "^sudo -n pacman -S --needed --noconfirm wtype$"' \
  "$(cat "$T/elev.calls" 2>/dev/null)"

# and when a REQUIRED component is missing and nothing can elevate without a prompt, the owner gets the exact
# command instead of a hang
pkg_case xdotool notify-send                  # no pw-record: recording is required
pkg_mgr pacman
cp "$T/pkg/sudo" "$T/stubs/sudo"
: > "$T/elev.calls"
run_pkg_step DICTATE_PKG=pacman DICTATE_PKG_DRY_RUN=0 DICTATE_PKEXEC= FAKE_SUDO_RC=1 \
  FAKE_ELEV_CALLS="$T/elev.calls"
check "packages: a required component missing and nothing can elevate -> failed with the exact command to run" \
  '[ "$PKG_RC" != 0 ] && printf "%s\n" "$PKG_TEXT" | grep -q "Run this in a terminal: sudo pacman -S --needed --noconfirm pipewire" && ! printf "%s\n" "$PKG_TEXT" | grep -q "system packages: installing"' \
  "$PKG_TEXT"

# W3: when only optional components are missing, nothing can elevate is not a failure — the step notes them and
# succeeds, so the helper goes on to install the app, its menu entry, the shortcuts and Start.
pkg_case pw-record wtype notify-send          # xdotool (the second typing path) is optional
pkg_mgr pacman
: > "$FAKE_PKG_CALLS"
run_pkg_step DICTATE_PKG=pacman DICTATE_PKG_DRY_RUN=0 DICTATE_PKEXEC=
check "packages: only optional components missing and nothing can elevate -> succeeds with a note (Enable continues)" \
  '[ "$PKG_RC" = 0 ] && printf "%s\n" "$PKG_TEXT" | grep -q "optional extras not installed: typing fallback (xdotool)" && printf "%s\n" "$PKG_TEXT" | grep -q "to add them later, run: sudo pacman -S --needed --noconfirm xdotool" && [ ! -s "$FAKE_PKG_CALLS" ]' \
  "out: $PKG_TEXT; calls: $(cat "$FAKE_PKG_CALLS" 2>/dev/null)"

# the same when there is no supported package manager at all: still not a failure for optional extras
pkg_case pw-record wtype notify-send
run_pkg_step DICTATE_PKG=no-such-manager
check "packages: only optional components missing and no package manager -> succeeds with a note" \
  '[ "$PKG_RC" = 0 ] && printf "%s\n" "$PKG_TEXT" | grep -q "optional extras not installed: typing fallback (xdotool)"' "$PKG_TEXT"

pkg_case pw-record wtype xdotool notify-send
run_pkg_step DICTATE_PKG=no-such-manager FAKE_PY_GTK=1
check "packages: no supported package manager -> fails honestly and names the components" \
  '[ "$PKG_RC" != 0 ] && printf "%s\n" "$PKG_TEXT" | grep -q "no supported package manager" && printf "%s\n" "$PKG_TEXT" | grep -q "GTK 4 + libadwaita"' \
  "$PKG_TEXT"

check "packages: the step exists only for enable (turn_off refuses it)" \
  '! HOME="$T/home" PATH="$T/stubs:$T/tools" DICTATE_PYTHON="$T/stubs/python3" /bin/sh "$T/repo/worker/dictate-install.sh" step turn_off packages' \
  "$(HOME="$T/home" PATH="$T/stubs:$T/tools" /bin/sh "$T/repo/worker/dictate-install.sh" step turn_off packages 2>&1)"


# =========================================================== shortcut mode: toggle vs hold (design #48 C2)
# Toggle stays the default: KDE owns the two chords on the hidden entries. Hold means the app's own /dev/input
# listener owns them instead, so the same step must write the hidden entries with NO X-KDE-Shortcuts and make
# KGlobalAccel let go of the live grabs (no sign-out), then record the mode and the chords in shortcuts.json
# (0600) — the only file the app reads. Hold is clamped by keyboard access: the user must be in the `input` group
# and an event device must open. Group membership comes from the stub `id` (above), the devices from
# DICTATE_INPUT_DIR, so neither depends on the machine this suite runs on.
STATE_FILE="$HOME/.local/state/whisper-asr/shortcuts.json"
shortcuts_mode_field() {  # key
  sed -n 's/.*"'"$1"'"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$STATE_FILE" 2>/dev/null | head -n 1
}
groups_with_input() { printf 'realuser wheel input\n' > "$FAKE_ID_GROUPS"; }
groups_without_input() { printf 'realuser wheel\n' > "$FAKE_ID_GROUPS"; }
device_readable() { printf 'event device\n' > "$DICTATE_INPUT_DIR/event0"; }
device_none() { rm -f "$DICTATE_INPUT_DIR"/* 2>/dev/null; true; }

cat > "$T/bin/usermod" <<'EOF'
#!/bin/sh
# stub usermod (design #48 C2): records the command; FAKE_USERMOD_RC models a refused/absent privilege
echo "usermod $*" >> "${FAKE_USERMOD_CALLS:?}"
exit "${FAKE_USERMOD_RC:-0}"
EOF
chmod +x "$T/bin/usermod"
# ... and a pkexec that runs the command (the usermod recorder), so no privileged tool is ever reached: a real
# `usermod -aG input` would change the owner's account, so both hooks stay stubbed for the whole file.
cp "$T/pkg/pkexec" "$T/bin/pkexec.sh"
export FAKE_USERMOD_CALLS="$T/usermod.calls" FAKE_ELEV_CALLS="$T/elev.calls"
export DICTATE_USERMOD="$T/bin/usermod" DICTATE_PKEXEC="$T/bin/pkexec.sh"
: > "$FAKE_USERMOD_CALLS"; : > "$FAKE_ELEV_CALLS"

fresh_home
groups_with_input
device_readable
: > "$FAKE_SEQ"
# A toggle install's grabs are what hold mode has to let go of: seed them (and their remembered chords), or the
# release has nothing to release and this case would pass by accident.
printf '402653252' > "$FAKE_DBUS_KEYS/whisper-dictate-dictate.desktop"
printf '402653268' > "$FAKE_DBUS_KEYS/whisper-dictate-translate.desktop"
printf '[services][whisper-dictate-dictate.desktop]\n_launch=Meta+Alt+D\n[services][whisper-dictate-translate.desktop]\n_launch=Meta+Alt+T\n' \
  > "$FAKE_KGSRC"
act dictate-hd01 dictate_enable ',"app_url":"http://127.0.0.1:8010","shortcuts":{"dictate":"Meta+Alt+D","translate":"Meta+Alt+T"},"autostart":true,"mode":"hold"'
wait_for 20 done_any dictate-hd01
check "hold: enable is done" 'status_is dictate-hd01 done' "$(cat "$H/status/dictate-hd01.json" 2>/dev/null)"
check "hold: the permission step reports the keyboard is readable" \
  'has "$H/logs/dictate-hd01.log" "keyboard access: yes"' "$(sed -n "/keyboard access/p" "$H/logs/dictate-hd01.log" 2>/dev/null)"
check "hold: the two hidden entries carry NO chord (the listener owns them)" \
  '[ -f "$DENTRY" ] && [ -f "$TENTRY" ] && ! has "$DENTRY" "X-KDE-Shortcuts=" && ! has "$TENTRY" "X-KDE-Shortcuts=" && ! has "$ENTRY" "X-KDE-Shortcuts="' \
  "$(cat "$DENTRY" "$TENTRY" 2>/dev/null)"
check "hold: no Edit / Assistant entries (P8.1: the app's listener owns those keys too)" \
  '[ ! -e "$EENTRY" ] && [ ! -e "$AENTRY" ]' "$(ls "$APPS" 2>/dev/null)"
check "hold: the hidden entries still start the two verbs" \
  'has "$DENTRY" "^Exec=\"$APP_BIN\" --toggle$" && has "$TENTRY" "^Exec=\"$APP_BIN\" --translate$"'
check "hold: KGlobalAccel let go of both grabs (no sign-out needed)" \
  'has "$FAKE_SEQ" "^dbus setShortcut whisper-dictate-dictate.desktop 0$" && has "$FAKE_SEQ" "^dbus setShortcut whisper-dictate-translate.desktop 0$" && has "$FAKE_SEQ" "^kwrite delete services\]\[whisper-dictate-dictate.desktop$" && has "$FAKE_SEQ" "^kwrite delete services\]\[whisper-dictate-translate.desktop$"' \
  "$(cat "$FAKE_SEQ" 2>/dev/null)"
check "hold: the step says who owns the chords" \
  'has "$H/logs/dictate-hd01.log" "shortcuts: Hold to talk — KDE'"'"'s chords released; Whisper Dictate reads Meta+Alt+D · Meta+Alt+T itself"' \
  "$(cat "$H/logs/dictate-hd01.log" 2>/dev/null)"
check "hold: shortcuts.json is 0600 and carries mode, requested, both chords and the access fact" \
  '[ "$(ls -l "$STATE_FILE" | cut -c1-10)" = "-rw-------" ] && [ "$(shortcuts_mode_field mode)" = hold ] && [ "$(shortcuts_mode_field requested)" = hold ] && [ "$(shortcuts_mode_field dictate)" = "Meta+Alt+D" ] && [ "$(shortcuts_mode_field translate)" = "Meta+Alt+T" ] && has "$STATE_FILE" "\"hold_available\": true"' \
  "$(cat "$STATE_FILE" 2>/dev/null) $(ls -l "$STATE_FILE" 2>/dev/null)"
check "hold: nothing was published before the release (no setShortcut saw mode=hold)" \
  '[ -s "$FAKE_ORDER" ] && ! has "$FAKE_ORDER" "mode=hold" && has "$FAKE_ORDER" "^whisper-dictate-dictate.desktop 0 mode=" && has "$FAKE_ORDER" "^whisper-dictate-translate.desktop 0 mode="' \
  "$(cat "$FAKE_ORDER" 2>/dev/null)"
check "hold: it is one line of JSON with a written_at" 'has "$STATE_FILE" "\"written_at\": " && [ "$(wc -l < "$STATE_FILE" | tr -d " ")" = 1 ]'
check "hold: dictate.json publishes the mode, the access fact and the listener" \
  'has "$H/dictate.json" "\"shortcut_mode\": \"hold\"" && has "$H/dictate.json" "\"hold_available\": true" && has "$H/dictate.json" "\"listener\": {\"state\": " ' \
  "$(cat "$H/dictate.json" 2>/dev/null)"
check "hold: chords_owned is nobody until the listener really runs (the fake app writes no listener.json)" \
  'has "$H/dictate.json" "\"chords_owned\": \"none\""' "$(cat "$H/dictate.json" 2>/dev/null)"
check "hold: dictate.json publishes the pair from shortcuts.json (the card must not say Not set)" \
  'has "$H/dictate.json" "\"shortcuts\": {\"dictate\": \"Meta+Alt+D\", \"translate\": \"Meta+Alt+T\"[^}]*}"' \
  "$(cat "$H/dictate.json" 2>/dev/null)"

# The listener's own file is only believed when it belongs to the app that is running right now.
APP_PID=$(cat "$FAKE_APP_PIDF" 2>/dev/null)
mkdir -p "$HOME/.local/state/whisper-asr"
printf '{"at": 1.0, "devices": 2, "pid": %s, "reason": "", "state": "ready"}\n' "${APP_PID:-0}" \
  > "$HOME/.local/state/whisper-asr/listener.json"
check "listener: a fresh ready record from the running app is published" \
  'sh "$T/repo/worker/dictate-install.sh" status | grep -q "\"listener\": {\"state\": \"ready\", \"devices\": 2, \"reason\": null}"' \
  "$(sh "$T/repo/worker/dictate-install.sh" status)"
check "listener: only a ready listener owns the chords in hold mode" \
  'sh "$T/repo/worker/dictate-install.sh" status | grep -q "\"chords_owned\": \"listener\""' \
  "$(sh "$T/repo/worker/dictate-install.sh" status)"
printf '{"at": 1.0, "devices": 2, "pid": 1, "reason": "from a crash", "state": "ready"}\n' \
  > "$HOME/.local/state/whisper-asr/listener.json"
check "listener: a record from another pid reads as off, never as ready" \
  'sh "$T/repo/worker/dictate-install.sh" status | grep -q "\"listener\": {\"state\": \"off\", \"devices\": 0, \"reason\": \"from an earlier run\"}"' \
  "$(sh "$T/repo/worker/dictate-install.sh" status)"
rm -f "$HOME/.local/state/whisper-asr/listener.json"
check "listener: no file at all reads as off with a reason" \
  'sh "$T/repo/worker/dictate-install.sh" status | grep -q "\"state\": \"off\", \"devices\": 0, \"reason\": \"the listener has not started yet\""' \
  "$(sh "$T/repo/worker/dictate-install.sh" status)"

# A chord-only edit is not a mode choice: while hold is in force it must stay hold (and keep the pair), and a
# toggle install that remembers `requested: hold` must not be switched to hold behind the owner's back.
act dictate-hd01b dictate_shortcuts ',"shortcuts":{"dictate":"Meta+Ctrl+8","translate":"Ctrl+Shift+F6"}'
wait_for 20 done_any dictate-hd01b
check "hold: a chord-only edit keeps the mode and the listener's ownership" \
  'status_is dictate-hd01b done && [ "$(shortcuts_mode_field mode)" = hold ] && [ "$(shortcuts_mode_field dictate)" = "Meta+Ctrl+8" ] && [ "$(shortcuts_mode_field translate)" = "Ctrl+Shift+F6" ] && ! has "$DENTRY" "X-KDE-Shortcuts=" && ! has "$TENTRY" "X-KDE-Shortcuts="' \
  "$(cat "$STATE_FILE" 2>/dev/null) $(grep -h "^X-KDE-Shortcuts=" "$DENTRY" "$TENTRY" 2>/dev/null)"
check "hold: the chord edit says the listener reads the new pair" \
  'has "$H/logs/dictate-hd01b.log" "Whisper Dictate reads Meta+Ctrl+8 · Ctrl+Shift+F6 itself"' \
  "$(cat "$H/logs/dictate-hd01b.log" 2>/dev/null)"
wait_for 5 has "$H/dictate.json" "\"dictate\": \"Meta+Ctrl+8\""
check "hold: after a chord edit dictate.json publishes the new pair (a save can confirm)" \
  'has "$H/dictate.json" "\"shortcuts\": {\"dictate\": \"Meta+Ctrl+8\", \"translate\": \"Ctrl+Shift+F6\"[^}]*}"' \
  "$(cat "$H/dictate.json" 2>/dev/null)"

# Already hold, and now the session bus is gone: KDE let go when hold was published, so a release that cannot be
# re-confirmed says nothing new — and sending the chords back to KDE would leave them dead until the next sign-in
# (the live rebind that would re-bind them is exactly what this session cannot do). Stay hold.
DBUS_SESSION_BUS_ADDRESS= DICTATE_CHORD_DICTATE=Meta+Ctrl+8 DICTATE_CHORD_TRANSLATE=Ctrl+Shift+F6 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/hold-nobus-edit.txt" 2>&1
_rc=$?
check "hold: a chord edit without a session bus stays hold (the release was confirmed before)" \
  '[ "$_rc" = 0 ] && [ "$(shortcuts_mode_field mode)" = hold ] && [ "$(shortcuts_mode_field dictate)" = "Meta+Ctrl+8" ] && has "$T/hold-nobus-edit.txt" "couldn'"'"'t be re-confirmed (no session bus), so the chords stay the app'"'"'s" && ! has "$DENTRY" "X-KDE-Shortcuts="' \
  "$(cat "$T/hold-nobus-edit.txt") $(cat "$STATE_FILE" 2>/dev/null)"

# hold -> toggle: the chords go back on the entries and KGlobalAccel takes them again; the mode-only request (the
# Settings row sends no chords) must keep the owner's pair.
: > "$FAKE_SEQ"
act dictate-hd02 dictate_shortcuts ',"mode":"toggle"'
wait_for 20 done_any dictate-hd02
check "hold -> toggle: done" 'status_is dictate-hd02 done' "$(cat "$H/status/dictate-hd02.json" 2>/dev/null)"
check "hold -> toggle: the entries carry the chords again" \
  'has "$DENTRY" "^X-KDE-Shortcuts=Meta+Ctrl+8$" && has "$TENTRY" "^X-KDE-Shortcuts=Ctrl+Shift+F6$"' \
  "$(grep -h "^X-KDE-Shortcuts=" "$DENTRY" "$TENTRY" 2>/dev/null)"
check "hold -> toggle: KGlobalAccel was handed both chords back" \
  'has "$FAKE_SEQ" "^dbus setShortcut whisper-dictate-dictate.desktop " && has "$FAKE_SEQ" "^dbus setShortcut whisper-dictate-translate.desktop "' \
  "$(cat "$FAKE_SEQ" 2>/dev/null)"
check "hold -> toggle: the file says toggle and the request is recorded as toggle" \
  '[ "$(shortcuts_mode_field mode)" = toggle ] && [ "$(shortcuts_mode_field requested)" = toggle ] && [ "$(shortcuts_mode_field dictate)" = "Meta+Ctrl+8" ]' \
  "$(cat "$STATE_FILE" 2>/dev/null)"
check "hold -> toggle: the mode-only request kept the chords (it never sent a pair)" \
  'has "$H/logs/dictate-hd02.log" "shortcuts: Meta+Ctrl+8 · Ctrl+Shift+F6"' "$(cat "$H/logs/dictate-hd02.log")"
check "toggle: chords_owned is KDE again" \
  'sh "$T/repo/worker/dictate-install.sh" status | grep -q "\"chords_owned\": \"kde\""' \
  "$(sh "$T/repo/worker/dictate-install.sh" status)"

# W1: KDE must not get the chord back while the listener is still taking it — the switch waits (bounded) for the
# app to report that its listener stopped, and only then rebinds. A listener that never stops is waited for once,
# with a note, and then the rebind goes ahead: the step can never sit in this wait.
APP_PID2=$(pgrep -f -- "$APP_BIN" | head -n 1)
mkdir -p "$HOME/.local/state/whisper-asr"
printf '{"at": 1.0, "devices": 1, "pid": %s, "reason": "", "state": "ready"}\n' "${APP_PID2:-0}" \
  > "$HOME/.local/state/whisper-asr/listener.json"
: > "$FAKE_SEQ"
DICTATE_LISTENER_STOP_WAIT_SEC=1 DICTATE_CHORD_DICTATE=Meta+Alt+D DICTATE_CHORD_TRANSLATE=Meta+Alt+T \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/toggle-wait.txt" 2>&1
check "toggle: a listener that is still ready is waited for, then the chords go back (with a note)" \
  'has "$T/toggle-wait.txt" "the app still reports its key listener after 1s — KDE takes the chords back anyway" && has "$T/toggle-wait.txt" "shortcuts: KGlobalAccel rebound" && has "$FAKE_SEQ" "^dbus setShortcut whisper-dictate-dictate.desktop " && has "$DENTRY" "^X-KDE-Shortcuts=Meta+Alt+D$"' \
  "$(cat "$T/toggle-wait.txt") $(cat "$FAKE_SEQ" 2>/dev/null)"
rm -f "$HOME/.local/state/whisper-asr/listener.json"

# No `input` group and hold asked for: one attempt through the elevator, honest fallback for this session, and the
# request is remembered so the next Enable after signing in gets hold.
fresh_home
groups_without_input
device_readable
: > "$FAKE_SEQ"; : > "$T/elev.calls"; : > "$FAKE_USERMOD_CALLS"
DICTATE_SHORTCUT_MODE=hold \
  sh "$T/repo/worker/dictate-install.sh" step enable permission > "$T/perm-fallback.txt" 2>&1 < /dev/null
_rc=$?
check "permission: hold requested without the input group -> one usermod through the elevator" \
  '[ "$_rc" = 0 ] && [ "$(cat "$FAKE_USERMOD_CALLS")" = "usermod -aG input '"$(id -un)"'" ] && has "$T/elev.calls" "^pkexec "' \
  "$(cat "$T/perm-fallback.txt" 2>/dev/null) $(cat "$FAKE_USERMOD_CALLS" 2>/dev/null) $(cat "$T/elev.calls" 2>/dev/null)"
check "permission: it says the group applies at the next sign-in" \
  'has "$T/perm-fallback.txt" "keyboard access: granted — it applies at the next sign-in"' "$(cat "$T/perm-fallback.txt")"

act dictate-hd03 dictate_enable ',"app_url":"http://127.0.0.1:8010","shortcuts":{"dictate":"Meta+Ctrl+9","translate":"Ctrl+Shift+F5"},"autostart":true,"mode":"hold"'
wait_for 20 done_any dictate-hd03
check "no input group: enable still succeeds (falls back to toggle)" 'status_is dictate-hd03 done' \
  "$(cat "$H/status/dictate-hd03.json" 2>/dev/null)"
check "no input group: the entries keep the chords, KDE owns them" \
  'has "$DENTRY" "^X-KDE-Shortcuts=Meta+Ctrl+9$" && has "$TENTRY" "^X-KDE-Shortcuts=Ctrl+Shift+F5$"' \
  "$(grep -h "^X-KDE-Shortcuts=" "$DENTRY" "$TENTRY" 2>/dev/null)"
check "no input group: the file says toggle, requested hold, access false" \
  '[ "$(shortcuts_mode_field mode)" = toggle ] && [ "$(shortcuts_mode_field requested)" = hold ] && has "$STATE_FILE" "\"hold_available\": false"' \
  "$(cat "$STATE_FILE" 2>/dev/null)"
check "no input group: the log says why and what it did" \
  'has "$H/logs/dictate-hd03.log" "keyboard access: granted — it applies at the next sign-in, so Dictation uses Press to start and stop until then"' \
  "$(sed -n "/keyboard access/p" "$H/logs/dictate-hd03.log" 2>/dev/null)"
check "no input group: nothing claims the listener owns the chords" \
  'sh "$T/repo/worker/dictate-install.sh" status | grep -q "\"shortcut_mode\": \"toggle\"" && sh "$T/repo/worker/dictate-install.sh" status | grep -q "\"chords_owned\": \"kde\""'

# Toggle asked for and no access: no usermod at all (those keys are never read).
: > "$FAKE_USERMOD_CALLS"
groups_without_input
DICTATE_SHORTCUT_MODE=toggle sh "$T/repo/worker/dictate-install.sh" step enable permission \
  > "$T/perm-toggle.txt" 2>&1 < /dev/null
check "permission: toggle never asks for the input group" \
  '[ ! -s "$FAKE_USERMOD_CALLS" ] && has "$T/perm-toggle.txt" "keyboard access: not needed"' \
  "$(cat "$T/perm-toggle.txt") $(cat "$FAKE_USERMOD_CALLS" 2>/dev/null)"

# A group that is granted but a machine with no readable device is still no access (both facts are required).
groups_with_input
device_none
DICTATE_SHORTCUT_MODE=hold DICTATE_USERMOD="$T/bin/usermod" sh "$T/repo/worker/dictate-install.sh" step enable permission \
  > "$T/perm-nodev.txt" 2>&1 < /dev/null
check "permission: the group alone is not access (no readable event device)" \
  'has "$T/perm-nodev.txt" "keyboard access:" && ! has "$T/perm-nodev.txt" "keyboard access: yes"' \
  "$(cat "$T/perm-nodev.txt")"

# The pair is still validated in hold mode: two identical chords are refused before anything is written.
device_readable
_before=$(cat "$STATE_FILE" 2>/dev/null)
DICTATE_SHORTCUT_MODE=hold DICTATE_CHORD_DICTATE=F8 DICTATE_CHORD_TRANSLATE=f8 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/hold-clash.txt" 2>&1
_rc=$?
check "hold: an identical pair is refused before the file changes" \
  '[ "$_rc" != 0 ] && has "$T/hold-clash.txt" "ERROR '"$CLASH_TEXT"'" && [ "$(cat "$STATE_FILE" 2>/dev/null)" = "$_before" ]' \
  "$(cat "$T/hold-clash.txt") $(cat "$STATE_FILE" 2>/dev/null)"

# turn_off from hold: nothing owns the chords afterwards, and the pair is kept for the next Enable.
act dictate-hd04 dictate_turn_off ',"mode":"hold"'
wait_for 20 done_any dictate-hd04
check "turn_off from hold: done" 'status_is dictate-hd04 done' "$(cat "$H/status/dictate-hd04.json" 2>/dev/null)"
check "turn_off from hold: the file says toggle and keeps the pair" \
  '[ "$(shortcuts_mode_field mode)" = toggle ] && [ "$(shortcuts_mode_field requested)" = hold ] && [ "$(shortcuts_mode_field dictate)" = "Meta+Ctrl+9" ] && [ "$(shortcuts_mode_field translate)" = "Ctrl+Shift+F5" ]' \
  "$(cat "$STATE_FILE" 2>/dev/null)"
check "turn_off from hold: the hidden entries are gone, so nobody owns the chords" \
  '[ ! -e "$DENTRY" ] && [ ! -e "$TENTRY" ] && sh "$T/repo/worker/dictate-install.sh" status | grep -q "\"chords_owned\": \"none\""'

# uninstall removes the file (a mode left behind would start a listener for an app that is gone).
act dictate-hd05 dictate_uninstall
wait_for 20 done_any dictate-hd05
check "uninstall: shortcuts.json is removed with the app" '[ ! -e "$STATE_FILE" ]' "$(ls "$HOME/.local/state/whisper-asr" 2>/dev/null)"
check "uninstall: status falls back to toggle with no owner" \
  'sh "$T/repo/worker/dictate-install.sh" status | grep -q "\"shortcut_mode\": \"toggle\"" && sh "$T/repo/worker/dictate-install.sh" status | grep -q "\"chords_owned\": \"none\""'
groups_without_input
device_none

# ---------------------------------------------------------- hold is published only on a confirmed release
# A chord owned by both KGlobalAccel (its `--toggle`) and the listener starts two takes that stop each other. A
# release that cannot be proven therefore means toggle for this session: the file says so, the entries keep the
# chords and the step says one honest sentence — never "chords released".
fresh_home
groups_with_input
device_readable
: > "$FAKE_ORDER"
DBUS_SESSION_BUS_ADDRESS= DICTATE_SHORTCUT_MODE=hold \
  DICTATE_CHORD_DICTATE=Meta+Alt+D DICTATE_CHORD_TRANSLATE=Meta+Alt+T \
  sh "$T/repo/worker/dictate-install.sh" step enable shortcuts > "$T/hold-nobus.txt" 2>&1
_rc=$?
check "hold without a session bus: the step succeeds but the mode is not published" \
  '[ "$_rc" = 0 ] && [ "$(shortcuts_mode_field mode)" = toggle ] && [ "$(shortcuts_mode_field requested)" = hold ]' \
  "$(cat "$T/hold-nobus.txt") $(cat "$STATE_FILE" 2>/dev/null)"
check "hold without a session bus: one honest sentence, never 'chords released'" \
  'has "$T/hold-nobus.txt" "KDE still holds the chords (no session bus)" && ! has "$T/hold-nobus.txt" "chords released"' \
  "$(cat "$T/hold-nobus.txt")"
check "hold without a session bus: KDE keeps the chords (the entries carry them again)" \
  'has "$DENTRY" "^X-KDE-Shortcuts=Meta+Alt+D$" && has "$TENTRY" "^X-KDE-Shortcuts=Meta+Alt+T$"' \
  "$(grep -h "^X-KDE-Shortcuts=" "$DENTRY" "$TENTRY" 2>/dev/null)"
check "hold without a session bus: nothing was published before the failure" \
  '[ ! -s "$FAKE_ORDER" ] || ! has "$FAKE_ORDER" "mode=hold"' "$(cat "$FAKE_ORDER" 2>/dev/null)"
check "hold without a session bus: the status reports toggle with KDE owning the chords" \
  'sh "$T/repo/worker/dictate-install.sh" status | grep -q "\"shortcut_mode\": \"toggle\"" && sh "$T/repo/worker/dictate-install.sh" status | grep -q "\"chords_owned\": \"kde\""'

# KGlobalAccel answers with an error (a wedged or restarting service): the same fallback, with its own reason.
: > "$FAKE_ORDER"
FAKE_DBUS_SET_RC=1 DICTATE_KDE_SETTLE_SEC=1 DICTATE_SHORTCUT_MODE=hold \
  DICTATE_CHORD_DICTATE=Meta+Alt+D DICTATE_CHORD_TRANSLATE=Meta+Alt+T \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/hold-refused.txt" 2>&1
check "hold: a release KGlobalAccel refuses is not published either" \
  '[ "$(shortcuts_mode_field mode)" = toggle ] && has "$T/hold-refused.txt" "the chord release wasn'"'"'t confirmed (Error org.freedesktop.DBus.Error.Failed: fake refusal)" && ! has "$T/hold-refused.txt" "chords released"' \
  "$(cat "$T/hold-refused.txt") $(cat "$STATE_FILE" 2>/dev/null)"
check "hold: nothing saw mode=hold at a KGlobalAccel call" \
  '[ ! -s "$FAKE_ORDER" ] || ! has "$FAKE_ORDER" "mode=hold"' "$(cat "$FAKE_ORDER" 2>/dev/null)"

# W3: a chord-only edit keeps the mode the file is in. The file here says toggle while remembering
# `requested: hold` — the old code honoured that and silently switched to hold on a chord change.
DICTATE_CHORD_DICTATE=Meta+Ctrl+7 DICTATE_CHORD_TRANSLATE=Ctrl+Shift+F7 \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/pair-only.txt" 2>&1
check "a chord-only edit keeps the file's mode (no switch to hold on a remembered request)" \
  '[ "$(shortcuts_mode_field mode)" = toggle ] && [ "$(shortcuts_mode_field requested)" = hold ] && has "$DENTRY" "^X-KDE-Shortcuts=Meta+Ctrl+7$" && has "$TENTRY" "^X-KDE-Shortcuts=Ctrl+Shift+F7$"' \
  "$(cat "$T/pair-only.txt") $(cat "$STATE_FILE" 2>/dev/null)"

# A fresh install: KGlobalAccel has not re-read the new entries yet and answers NoSuchComponent. An action it does
# not know holds nothing, so that is a release — not a reason to demote hold (measured live on KWin 6.8.1).
fresh_home
groups_with_input
device_readable
: > "$FAKE_SEQ"
FAKE_DBUS_SET_UNKNOWN=1 DICTATE_SHORTCUT_MODE=hold \
  DICTATE_CHORD_DICTATE=Meta+Alt+D DICTATE_CHORD_TRANSLATE=Meta+Alt+T \
  sh "$T/repo/worker/dictate-install.sh" step enable shortcuts > "$T/hold-unknown.txt" 2>&1
_rc=$?
check "hold: an action KGlobalAccel does not know yet counts as released" \
  '[ "$_rc" = 0 ] && [ "$(shortcuts_mode_field mode)" = hold ] && has "$T/hold-unknown.txt" "KDE'"'"'s chords released"' \
  "$(cat "$T/hold-unknown.txt") $(cat "$STATE_FILE" 2>/dev/null)"

# Not a KDE session at all: nothing grabs chords globally, so there is nothing to release and hold is published.
fresh_home
groups_with_input
device_readable
XDG_CURRENT_DESKTOP=GNOME DICTATE_SHORTCUT_MODE=hold \
  DICTATE_CHORD_DICTATE=Meta+Alt+D DICTATE_CHORD_TRANSLATE=Meta+Alt+T \
  sh "$T/repo/worker/dictate-install.sh" step enable shortcuts > "$T/hold-gnome.txt" 2>&1
check "hold on a non-KDE desktop: nothing holds the chords, so hold is published" \
  '[ "$(shortcuts_mode_field mode)" = hold ] && has "$T/hold-gnome.txt" "not a KDE session — nothing holds the chords" && has "$T/hold-gnome.txt" "chords released"' \
  "$(cat "$T/hold-gnome.txt") $(cat "$STATE_FILE" 2>/dev/null)"

# The device check uses the listener's own "is it a keyboard" rule (KEY_A/KEY_Z/KEY_ENTER), so a readable mouse is
# not keyboard access either.
printf '#!/bin/sh\ncat >/dev/null; echo 0\n' > "$T/bin/py-nokeys"
chmod +x "$T/bin/py-nokeys"
check "permission: an openable device that is not a keyboard is not access" \
  'DICTATE_PYTHON="$T/bin/py-nokeys" sh "$T/repo/worker/dictate-install.sh" status | grep -q "\"hold_available\": false"' \
  "$(DICTATE_PYTHON="$T/bin/py-nokeys" sh "$T/repo/worker/dictate-install.sh" status)"
check "permission: the real probe still sees this suite's readable device" \
  'sh "$T/repo/worker/dictate-install.sh" status | grep -q "\"hold_available\": true"'

# ============================================ the shortcut in force: a single key (L12 / #59, owner 31 Oct)
# The Linux dictation key may be a lone modifier (the owner's Right Ctrl), which KGlobalAccel cannot bind — the
# app's own /dev/input listener owns it in BOTH modes. The app writes it in shortcuts.json's `single_keys` (a
# top-level key the installer merges back, never one it owns), so `status` must publish the key in force as
# `shortcuts` (the field the Mac installer already fills that way) and the stored pair as `chords` (the card's
# editor posts a chord back, and the Linux API refuses a single key as one). Display/publish only: this section
# writes nothing outside the suite's temp HOME.
sk_status() { sh "$T/repo/worker/dictate-install.sh" status; }
sk_write() {  # mode single-keys-json: rewrite shortcuts.json the way the app does (sort_keys -> single_keys LAST)
  python3 -I - "$STATE_FILE" "$1" "$2" <<'PYEOF'
import json, sys

path, mode, singles = sys.argv[1], sys.argv[2], sys.argv[3]
with open(path, encoding="utf-8") as f:
    data = json.load(f)
data["mode"] = mode
data["single_keys"] = json.loads(singles)
with open(path, "w", encoding="utf-8") as f:
    f.write(json.dumps(data, sort_keys=True) + "\n")
PYEOF
}
sk_write_first() {  # mode single-keys-json: the LIVE file's order (merge_state_extras: extras BEFORE the owned keys)
  python3 -I - "$STATE_FILE" "$1" "$2" <<'PYEOF'
import json, sys

path, mode, singles = sys.argv[1], sys.argv[2], sys.argv[3]
with open(path, encoding="utf-8") as f:
    data = json.load(f)
data["mode"] = mode
data["single_keys"] = json.loads(singles)
order = ("single_keys", "mode", "requested", "chords", "hold_available", "written_at")
out = {key: data[key] for key in order if key in data}
out.update({key: value for key, value in data.items() if key not in out})
with open(path, "w", encoding="utf-8") as f:
    f.write(json.dumps(out) + "\n")
PYEOF
}
sk_order() {  # first|after: is "single_keys" written AFTER "chords" in the one-line file (the app's sort_keys order)?
  printf '%s' "$(cat "$STATE_FILE")" | sed 's/"single_keys".*//' > "$T/sk.before"
  printf '%s' "$(cat "$STATE_FILE")" | sed 's/"chords".*//' > "$T/sk.chords"
  if [ "$(wc -c < "$T/sk.before")" -gt "$(wc -c < "$T/sk.chords")" ]; then printf after; else printf first; fi
}

fresh_home
groups_with_input
device_readable
: > "$FAKE_SEQ"
DICTATE_SHORTCUT_MODE=hold DICTATE_CHORD_DICTATE=Meta+Alt+D DICTATE_CHORD_TRANSLATE=Meta+Alt+T \
  sh "$T/repo/worker/dictate-install.sh" step enable shortcuts > "$T/sk-hold.txt" 2>&1
_rc=$?
check "single key: a hold install is the starting point (chordless entries, the pair in shortcuts.json)" \
  '[ "$_rc" = 0 ] && [ -f "$DENTRY" ] && [ -f "$TENTRY" ] && ! has "$DENTRY" "X-KDE-Shortcuts=" && [ "$(shortcuts_mode_field mode)" = hold ] && [ "$(shortcuts_mode_field dictate)" = "Meta+Alt+D" ]' \
  "$(cat "$T/sk-hold.txt") $(cat "$STATE_FILE" 2>/dev/null)"

sk_write hold '{"dictate": "RightCtrl"}'
check "single key: the fixture is the app's own write (single_keys after chords: the greedy-sed trap)" \
  '[ "$(sk_order)" = after ]' "$(cat "$STATE_FILE" 2>/dev/null)"
check "single key: shortcuts publishes the key in force, chords the stored chord" \
  'sk_status | grep -q "\"shortcuts\": {\"dictate\": \"RightCtrl\", \"translate\": \"Meta+Alt+T\"[^}]*}, \"chords\": {\"dictate\": \"Meta+Alt+D\", \"translate\": \"Meta+Alt+T\"[^}]*}"' \
  "$(sk_status)"
check "single key: a lone key is not reported as a refused chord" \
  'sk_status | grep -q "\"refused\": {}"' "$(sk_status)"

# N5 (QA, 31 Oct): the owner's LIVE file is the mirror image — merge_state_extras writes unknown keys
# (`single_keys`) BEFORE the owned ones, and that is the order the reported bug came from. Both must answer the same.
sk_write_first hold '{"dictate": "RightCtrl"}'
check "single key: the live file's order (single_keys first) gives the same answer" \
  '[ "$(sk_order)" = first ] && sk_status | grep -q "\"shortcuts\": {\"dictate\": \"RightCtrl\", \"translate\": \"Meta+Alt+T\"[^}]*}, \"chords\": {\"dictate\": \"Meta+Alt+D\", \"translate\": \"Meta+Alt+T\"[^}]*}"' \
  "$(cat "$STATE_FILE" 2>/dev/null) $(sk_status)"

# N3 (QA, 31 Oct): an interpreter that prints anything but the expected values must never reach the JSON. The
# suite's own `$T/oddpy/python3` (the shortcuts.json-merge QA stub) prints "not json".
sk_bad_status() { PATH="$T/oddpy:$PATH" sh "$T/repo/worker/dictate-install.sh" status; }
check "single key: a broken python3 publishes no junk (the pair falls back to the file's own chord)" \
  'sk_bad_status | grep -q "\"shortcuts\": {\"dictate\": \"Meta+Alt+D\", \"translate\": \"Meta+Alt+T\"[^}]*}, \"chords\": {\"dictate\": \"Meta+Alt+D\", \"translate\": \"Meta+Alt+T\"[^}]*}" && ! sk_bad_status | grep -q "not json"' \
  "$(sk_bad_status)"
# ... and in the app's sorted order the greedy fallback cannot see the dictate pair at all: the known degradation is
# a null value (never junk, and Right Ctrl still dictates — the app reads the file itself). Only reachable with a
# broken python3, which this installer already requires for the app it installs and for merge_state_extras.
sk_write hold '{"dictate": "RightCtrl"}'
check "single key: broken python3 in the sorted order publishes null, never junk (known degradation)" \
  'sk_bad_status | grep -q "\"shortcuts\": {\"dictate\": null, \"translate\": \"Meta+Alt+T\"[^}]*}, \"chords\": {\"dictate\": null, \"translate\": \"Meta+Alt+T\"[^}]*}" && ! sk_bad_status | grep -q "not json"' \
  "$(sk_bad_status)"

sk_write hold '{"dictate": "RightCtrl", "translate": "RightAlt"}'
check "single key: both rows (each key in force, each stored chord kept)" \
  'sk_status | grep -q "\"shortcuts\": {\"dictate\": \"RightCtrl\", \"translate\": \"RightAlt\"[^}]*}, \"chords\": {\"dictate\": \"Meta+Alt+D\", \"translate\": \"Meta+Alt+T\"[^}]*}"' \
  "$(sk_status)"

# Press mode keeps the same answer: a lone key is read by the listener in both modes (KDE cannot bind it), so
# the key is in force there too — while the hidden entries carry the chords again.
DICTATE_SHORTCUT_MODE=toggle sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts \
  > "$T/sk-toggle.txt" 2>&1
check "single key: Press mode publishes it too, and the entries carry the chords" \
  '[ "$(shortcuts_mode_field mode)" = toggle ] && has "$DENTRY" "^X-KDE-Shortcuts=Meta+Alt+D$" && sk_status | grep -q "\"shortcuts\": {\"dictate\": \"RightCtrl\", \"translate\": \"RightAlt\"[^}]*}, \"chords\": {\"dictate\": \"Meta+Alt+D\", \"translate\": \"Meta+Alt+T\"[^}]*}"' \
  "$(cat "$T/sk-toggle.txt") $(sk_status)"

# W1 (review, 31 Oct): in Press mode the installed entry is the truth — an owner who changes the chord in KDE's own
# editor (a supported flow) must not have the card's next save post the stale file value back and revert him.
sk_write toggle '{}'                        # a plain Press install: no single key in force
cp "$DENTRY" "$T/sk.entry.bak"
sed 's/^X-KDE-Shortcuts=.*/X-KDE-Shortcuts=Meta+Alt+K/' "$DENTRY" > "$T/sk.entry" && cat "$T/sk.entry" > "$DENTRY"
check "single key: Press mode publishes the entry's chord in chords, not the stale file value (W1)" \
  'sk_status | grep -q "\"shortcuts\": {\"dictate\": \"Meta+Alt+K\", \"translate\": \"Meta+Alt+T\"[^}]*}, \"chords\": {\"dictate\": \"Meta+Alt+K\", \"translate\": \"Meta+Alt+T\"[^}]*}"' \
  "$(grep "^X-KDE-Shortcuts=" "$DENTRY" "$TENTRY" 2>/dev/null) $(sk_status)"
cp "$T/sk.entry.bak" "$DENTRY"

sk_write toggle '{"dictate": " rightctrl "}'
check "single key: case and surrounding spaces normalise (\" rightctrl \" -> RightCtrl)" \
  'sk_status | grep -q "\"shortcuts\": {\"dictate\": \"RightCtrl\""' "$(sk_status)"
sk_write toggle '{"dictate": "Fn", "translate": "ControlKey"}'
check "single key: Fn and anything else are not Linux single keys — the chords stand" \
  'sk_status | grep -q "\"shortcuts\": {\"dictate\": \"Meta+Alt+D\", \"translate\": \"Meta+Alt+T\"[^}]*}"' "$(sk_status)"

# turn_off: the hidden entries go, so no key is in force — but the pair stays in the file for the next Enable,
# and `chords` must still name it (that is what the editor shows and the next save posts back).
DICTATE_SHORTCUT_MODE=toggle sh "$T/repo/worker/dictate-install.sh" step turn_off shortcuts > "$T/sk-off.txt" 2>&1
check "single key: turn_off publishes no shortcut (a dead key is never shown) and keeps the stored chords" \
  '[ ! -e "$DENTRY" ] && [ ! -e "$TENTRY" ] && sk_status | grep -q "\"shortcuts\": {\"dictate\": null, \"translate\": null[^}]*}, \"chords\": {\"dictate\": \"Meta+Alt+D\", \"translate\": \"Meta+Alt+T\"[^}]*}"' \
  "$(cat "$T/sk-off.txt") $(sk_status)"

# The installer's own refusal rule must not treat a lone modifier as a bad chord: it is not a chord at all, and
# `refused` above already proves the published status is quiet — this pins the function itself.
sk_refusal() {  # chord -> the installer's own chord_refusal in a throwaway shell (no script body runs)
  sh -c '
    eval "$(sed -n "/^chord_canonical() {/,/^}/p" "$1")"
    eval "$(sed -n "/^chord_refusal() {/,/^}/p" "$1")"
    chord_refusal "$2"
  ' _ "$T/repo/worker/dictate-install.sh" "$1"
}
check "single key: chord_refusal does not refuse RightCtrl (nothing types it)" \
  '! sk_refusal RightCtrl' "$(sk_refusal RightCtrl)"
check "single key: ... while the paste chord is still refused" \
  'sk_refusal Ctrl+V | grep -q "is how Whisper Dictate pastes"' "$(sk_refusal Ctrl+V)"

# W3 (review, 31 Oct): an Enable (or a turn_off) that carries no chords must keep a custom stored pair in BOTH file
# orders — state_field answered the single key once `single_keys` sorted after `chords`, and the pair silently fell
# to the default (Meta+Shift+F9 -> Meta+Alt+D) behind the owner's back.
state_chord() {  # action -> the chord shortcuts.json stores (read as JSON: the greedy sed answers the single key)
  python3 -I -c 'import json, sys
print(json.load(open(sys.argv[1], encoding="utf-8")).get("chords", {}).get(sys.argv[2]) or "")' "$STATE_FILE" "$1"
}
fresh_home
groups_with_input
device_readable
: > "$FAKE_SEQ"
DICTATE_SHORTCUT_MODE=hold DICTATE_CHORD_DICTATE=Meta+Shift+F9 DICTATE_CHORD_TRANSLATE=Ctrl+Shift+F9 \
  sh "$T/repo/worker/dictate-install.sh" step enable shortcuts > "$T/sk-pair-seed.txt" 2>&1
check "single key: a custom pair is installed (the W3 starting point)" \
  '[ "$(state_chord dictate)" = "Meta+Shift+F9" ] && [ "$(state_chord translate)" = "Ctrl+Shift+F9" ]' \
  "$(cat "$STATE_FILE" 2>/dev/null)"
for _sk_ord in after first; do
  if [ "$_sk_ord" = after ]; then
    sk_write hold '{"dictate": "RightCtrl"}'
  else
    sk_write_first hold '{"dictate": "RightCtrl"}'
  fi
  env -u DICTATE_CHORD_DICTATE -u DICTATE_CHORD_TRANSLATE DICTATE_SHORTCUT_MODE=hold \
    sh "$T/repo/worker/dictate-install.sh" step enable shortcuts > "$T/sk-pair-$_sk_ord.txt" 2>&1
  _rc=$?
  check "single key: an Enable keeps the custom pair with single_keys $_sk_ord chords (W3)" \
    '[ "$_rc" = 0 ] && [ "$(state_chord dictate)" = "Meta+Shift+F9" ] && [ "$(state_chord translate)" = "Ctrl+Shift+F9" ] && has "$T/sk-pair-'"$_sk_ord"'.txt" "Meta+Shift+F9 · Ctrl+Shift+F9"' \
    "rc=$_rc $(cat "$T/sk-pair-$_sk_ord.txt") $(cat "$STATE_FILE" 2>/dev/null)"
done

# =========================================================== TRANSLATE_TARGET (read-only state, change 42i)
# The second dictate key's target language lives in the owner's config; the card shows the name for this code.
fresh_home
st() { HOME="$T/home" DICTATE_SRC="$T/src" DICTATE_KBUILDSYCOCA="$T/bin/kbuildsycoca6" \
        sh "$T/repo/worker/dictate-install.sh" status; }
check "translate_target: no config at all -> en" 'st | grep -q "\"translate_target\": \"en\""' "$(st)"
mkdir -p "$(dirname "$CONF")"
printf 'MODEL=large-v3-turbo\n' > "$CONF"
check "translate_target: config without the key -> en" 'st | grep -q "\"translate_target\": \"en\""' "$(st)"
printf 'MODEL=large-v3-turbo\nTRANSLATE_TARGET=ar\n' > "$CONF"
check "translate_target: read from the config (ar)" 'st | grep -q "\"translate_target\": \"ar\""' "$(st)"
printf 'TRANSLATE_TARGET = " fr "\n' > "$CONF"
check "translate_target: quotes and whitespace tolerated (fr)" 'st | grep -q "\"translate_target\": \"fr\""' "$(st)"
printf "TRANSLATE_TARGET='de'\n" > "$CONF"
check "translate_target: single quotes tolerated (de)" 'st | grep -q "\"translate_target\": \"de\""' "$(st)"
printf 'TRANSLATE_TARGET=xx\n' > "$CONF"
check "translate_target: an unknown code falls back to en" 'st | grep -q "\"translate_target\": \"en\""' "$(st)"
printf 'TRANSLATE_TARGET=AR\n' > "$CONF"
check "translate_target: an upper-case code falls back to en" 'st | grep -q "\"translate_target\": \"en\""' "$(st)"
printf 'TRANSLATE_TARGET=ar\n' > "$CONF"
check "translate_target: status is read-only (the config is untouched)" '[ "$(cat "$CONF")" = "TRANSLATE_TARGET=ar" ]' "$(cat "$CONF")"
wait_for 12 has "$H/dictate.json" '"translate_target": "ar"'
check "translate_target: dictate.json follows the config without an action" \
  'has "$H/dictate.json" "\"translate_target\": \"ar\""' "$(cat "$H/dictate.json")"

# =========================================================== an unknown dictation action is still rejected
act dictate-bogus1 dictate_enable_v2
wait_for 5 test -f "$H/status/dictate-bogus1.json"
check "unknown dictation action rejected, nothing ran" 'status_is dictate-bogus1 failed && has "$H/status/dictate-bogus1.json" "rejected: unknown action"'

# =========================================================== app_url: the config file is the truth (W3)
fresh_home
act dictate-url01 dictate_enable ',"app_url":"http://127.0.0.1:8010","shortcuts":{"dictate":"Meta+Alt+D","translate":"Meta+Alt+T"},"autostart":true'
wait_for 15 done_any dictate-url01
check "app_url: seeded from the request" 'has "$CONF" "^APP_URL=http://127.0.0.1:8010$" && has "$H/dictate.json" "\"app_url\": \"http://127.0.0.1:8010\""' "$(cat "$H/dictate.json")"
# the owner edits the address in the config — that is what the running app reads from now on
grep -v '^APP_URL=' "$CONF" > "$CONF.tmp" && printf 'APP_URL=http://192.168.1.50:8011\n' >> "$CONF.tmp" && mv "$CONF.tmp" "$CONF"
check "app_url: status follows the config" 'st | grep -q "\"app_url\": \"http://192.168.1.50:8011\""' "$(st)"
wait_for 12 has "$H/dictate.json" '"app_url": "http://192.168.1.50:8011"'
check "app_url: dictate.json follows the config without an action" 'has "$H/dictate.json" "\"app_url\": \"http://192.168.1.50:8011\""' "$(cat "$H/dictate.json")"
# a second enable from a different Host (the QA repro) must not rewrite or misreport the address
act dictate-url02 dictate_enable ',"app_url":"http://10.0.0.9:9000","shortcuts":{"dictate":"Meta+Alt+D","translate":"Meta+Alt+T"},"autostart":true'
wait_for 15 done_any dictate-url02
check "app_url: a second enable keeps the config address" \
  'status_is dictate-url02 done && has "$CONF" "^APP_URL=http://192.168.1.50:8011$" && has "$H/dictate.json" "\"app_url\": \"http://192.168.1.50:8011\""' \
  "$(cat "$H/dictate.json")"
check "app_url: the second enable's log says the address is kept" \
  'has "$H/logs/dictate-url02.log" "the app keeps posting to http://192.168.1.50:8011" && has "$H/logs/dictate-url02.log" "10.0.0.9:9000"' \
  "$(cat "$H/logs/dictate-url02.log")"
check "app_url: the install record follows the config" \
  'has "$HOME/.local/state/whisper-asr/installed.json" "\"app_url\": \"http://192.168.1.50:8011\""' \
  "$(cat "$HOME/.local/state/whisper-asr/installed.json" 2>/dev/null)"
# fallback chain: no config -> the install record; neither -> null
mv "$CONF" "$CONF.moved"
check "app_url: falls back to the install record when the config is gone" 'st | grep -q "\"app_url\": \"http://192.168.1.50:8011\""' "$(st)"
rm -f "$HOME/.local/state/whisper-asr/installed.json"
check "app_url: null when neither exists" 'st | grep -q "\"app_url\": null"' "$(st)"

# =========================================================== app_url: an https address is never downgraded (bug B)
# The owner runs the console at https://app.local (Caddy terminates TLS and forwards over plain HTTP), so the app
# sends app_url=https://app.local. That address is seeded into dictate.conf on a first Enable and must then survive
# every later action and every status poll — it is what Whisper Dictate posts to and what Settings shows.
fresh_home
act dictate-tls01 dictate_enable ',"app_url":"https://app.local","shortcuts":{"dictate":"Meta+Alt+D","translate":"Meta+Alt+T"},"autostart":true'
wait_for 15 done_any dictate-tls01
check "app_url: a fresh enable on an https page seeds https" \
  'status_is dictate-tls01 done && has "$CONF" "^APP_URL=https://app.local$" && has "$HOME/.local/state/whisper-asr/installed.json" "\"app_url\": \"https://app.local\"" && has "$H/dictate.json" "\"app_url\": \"https://app.local\""' \
  "$(cat "$CONF" 2>/dev/null) $(cat "$H/dictate.json" 2>/dev/null)"
# A later Enable from a plain-http page (the Docker bridge address) is the downgrade path: it must keep the config.
act dictate-tls02 dictate_enable ',"app_url":"http://192.168.1.50:8010","shortcuts":{"dictate":"Meta+Alt+D","translate":"Meta+Alt+T"},"autostart":true'
wait_for 15 done_any dictate-tls02
check "app_url: a second enable from an http page keeps the https config" \
  'status_is dictate-tls02 done && has "$CONF" "^APP_URL=https://app.local$"' "$(cat "$CONF" 2>/dev/null)"
check "app_url: the install record takes the config's scheme, not the request's" \
  'has "$HOME/.local/state/whisper-asr/installed.json" "\"app_url\": \"https://app.local\""' \
  "$(cat "$HOME/.local/state/whisper-asr/installed.json" 2>/dev/null)"
check "app_url: status and dictate.json still report https (the config wins)" \
  'st | grep -q "\"app_url\": \"https://app.local\"" && has "$H/dictate.json" "\"app_url\": \"https://app.local\""' \
  "$(st)"
check "app_url: the second enable's log names the address it kept" \
  'has "$H/logs/dictate-tls02.log" "the app keeps posting to https://app.local" && has "$H/logs/dictate-tls02.log" "192.168.1.50:8010"' \
  "$(cat "$H/logs/dictate-tls02.log" 2>/dev/null)"
# set_shortcuts / set_autostart rewrite the desktop entries only: the address is not theirs to change
act dictate-tls03 dictate_shortcuts ',"shortcuts":{"dictate":"Meta+Ctrl+D","translate":"Meta+Alt+Y"}'
wait_for 15 done_any dictate-tls03
act dictate-tls04 dictate_autostart ',"autostart":false'
wait_for 15 done_any dictate-tls04
check "app_url: set_shortcuts and set_autostart leave https in the config and the record" \
  'status_is dictate-tls03 done && status_is dictate-tls04 done && has "$CONF" "^APP_URL=https://app.local$" && has "$HOME/.local/state/whisper-asr/installed.json" "\"app_url\": \"https://app.local\""' \
  "$(cat "$CONF" 2>/dev/null) $(cat "$HOME/.local/state/whisper-asr/installed.json" 2>/dev/null)"
# the owner types a new address in Whisper Dictate → Settings (a config edit): the card must follow the config,
# never the address an earlier Enable recorded
grep -v '^APP_URL=' "$CONF" > "$CONF.tmp" && printf 'APP_URL=https://stt.example:8443\n' >> "$CONF.tmp" && mv "$CONF.tmp" "$CONF"
check "app_url: a saved address is reported immediately, scheme and all" \
  'st | grep -q "\"app_url\": \"https://stt.example:8443\""' "$(st)"
wait_for 12 has "$H/dictate.json" '"app_url": "https://stt.example:8443"'
check "app_url: dictate.json follows a Settings save without an action" \
  'has "$H/dictate.json" "\"app_url\": \"https://stt.example:8443\""' "$(cat "$H/dictate.json" 2>/dev/null)"

# =========================================================== upgrading a pre-fix install (chord on the visible entry)
# Before this fix the dictate chord lived on the visible entry, whose Exec has no verb — so an existing install has
# to migrate: the chord moves to the hidden dictate entry and the visible entry loses it, without losing the chord.
fresh_home
mkdir -p "$APPS"
printf '%s\n' '[Desktop Entry]' 'Type=Application' 'Name=Whisper Dictate' "Exec=\"$APP_BIN\"" \
  'X-KDE-Shortcuts=Meta+Ctrl+D' 'Actions=Settings;' > "$ENTRY"
printf '%s\n' '[Desktop Entry]' 'Type=Application' 'Name=Whisper Dictate — Translate' \
  "Exec=\"$APP_BIN\" --translate" 'NoDisplay=true' 'X-KDE-Shortcuts=Meta+Alt+T' > "$TENTRY"
check "upgrade: status does not present the visible entry's chord as a working dictate chord" \
  'st | grep -q "\"shortcuts\": {\"dictate\": null, \"translate\": \"Meta+Alt+T\"[^}]*}"' "$(st)"
act dictate-up01 dictate_enable ',"app_url":"http://127.0.0.1:8010"'
wait_for 15 done_any dictate-up01
check "upgrade: enable on a pre-fix install is done" 'status_is dictate-up01 done' "$(cat "$H/status/dictate-up01.json")"
check "upgrade: the owner's chord moved to the hidden dictate entry, the visible entry lost it" \
  'has "$DENTRY" "^X-KDE-Shortcuts=Meta+Ctrl+D$" && ! has "$ENTRY" "X-KDE-Shortcuts="' "$(cat "$ENTRY" 2>/dev/null)"
check "upgrade: the translate chord and its entry are kept" 'has "$TENTRY" "^X-KDE-Shortcuts=Meta+Alt+T$"'
check "upgrade: status now reports the dictate chord the shortcut actually runs" \
  'st | grep -q "\"shortcuts\": {\"dictate\": \"Meta+Ctrl+D\", \"translate\": \"Meta+Alt+T\"[^}]*}"' "$(st)"
check "upgrade: the app was installed and started by the same action" '[ -x "$APP_BIN" ] && [ -n "$(pgrep -f -- "$APP_BIN")" ]'

# =========================================================== the published chords (hold mode has none on the entries)
# In hold mode the hidden entries deliberately carry no X-KDE-Shortcuts (the app's listener owns the keys), so the
# status published the entry's chord alone reported null for a chord that IS in force: the card showed "Not set" and
# a chord save could never confirm. shortcuts.json is the record then; a valid chord on the entry still wins.
chord_pair() { st | sed -n 's/.*"shortcuts": \({[^}]*}\).*/\1/p' | sed 's/, "edit": [^,]*, "assistant": [^}]*//'; }
chords_are() { [ "$(chord_pair)" = "{\"dictate\": \"$1\", \"translate\": \"$2\"}" ]; }
chords_are_none() { [ "$(chord_pair)" = '{"dictate": null, "translate": null}' ]; }
fresh_home
mkdir -p "$APPS"
printf '%s\n' '[Desktop Entry]' 'Type=Application' 'Name=Whisper Dictate' "Exec=\"$APP_BIN\" --toggle" 'NoDisplay=true' > "$DENTRY"
printf '%s\n' '[Desktop Entry]' 'Type=Application' 'Name=Whisper Dictate — Translate' \
  "Exec=\"$APP_BIN\" --translate" 'NoDisplay=true' > "$TENTRY"
mkdir -p "${STATE_FILE%/*}"
printf '{"mode": "hold", "requested": "hold", "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"}, "hold_available": true, "written_at": 1}\n' \
  > "$STATE_FILE"
check "chords: hold mode publishes the pair from shortcuts.json (the entries carry none)" \
  'chords_are "Meta+Alt+D" "Meta+Alt+T"' "$(st)"
printf '%s\n' '[Desktop Entry]' 'Type=Application' 'Name=Whisper Dictate' "Exec=\"$APP_BIN\" --toggle" \
  'NoDisplay=true' 'X-KDE-Shortcuts=Ctrl+Alt+K' > "$DENTRY"
printf '%s\n' '[Desktop Entry]' 'Type=Application' 'Name=Whisper Dictate — Translate' \
  "Exec=\"$APP_BIN\" --translate" 'NoDisplay=true' 'X-KDE-Shortcuts=Ctrl+Alt+Y' > "$TENTRY"
printf '{"mode": "toggle", "requested": "toggle", "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"}, "hold_available": true, "written_at": 1}\n' \
  > "$STATE_FILE"
check "chords: a valid chord on the entry wins over the state file (the entry is what KDE runs)" \
  'chords_are "Ctrl+Alt+K" "Ctrl+Alt+Y"' "$(st)"
# turn_off: the entries lose their chords and shortcuts.json still remembers the pair. Nothing owns a key, so the
# file must not be presented as one of them (the card would offer a chord that starts nothing).
printf '%s\n' '[Desktop Entry]' 'Type=Application' 'Name=Whisper Dictate' "Exec=\"$APP_BIN\" --toggle" \
  'NoDisplay=true' > "$DENTRY"
printf '%s\n' '[Desktop Entry]' 'Type=Application' 'Name=Whisper Dictate — Translate' \
  "Exec=\"$APP_BIN\" --translate" 'NoDisplay=true' > "$TENTRY"
check "chords: in Press mode an empty entry stays null even when the file remembers the pair (nothing owns it)" \
  'chords_are_none' "$(st)"
rm -f "$DENTRY" "$TENTRY" "$STATE_FILE"
check "chords: neither an entry nor a state file -> null (never a guessed chord)" \
  'chords_are_none' "$(st)"
printf '{"mode": "hold", "requested": "hold", "chords": {"dictate": "not a chord!", "translate": "Meta+Alt+T"}, "hold_available": true, "written_at": 1}\n' \
  > "$STATE_FILE"
check "chords: an invalid chord in the state file is not published (null), the valid one still is" \
  '[ "$(chord_pair)" = "{\"dictate\": null, \"translate\": \"Meta+Alt+T\"}" ]' "$(st)"
rm -f "$STATE_FILE"

# =========================================================== Open Keyboard Settings (kde_settings, change 42i)
# The card's manual fallback opens KDE's shortcut editor. Never the owner's real systemsettings: stubs on PATH
# record argv and sleep, which also proves the step does not wait for the window to close.
mkdir -p "$T/bin" "$T/bin6" "$T/bin5" "$T/kde"
cat > "$T/kde/systemsettings" <<EOF
#!/bin/sh
echo "\${0##*/} \$*" >> "$T/kde.calls"
sleep 5
EOF
chmod +x "$T/kde/systemsettings"
cp "$T/kde/systemsettings" "$T/bin/systemsettings"
cp "$T/kde/systemsettings" "$T/bin6/kcmshell6"
cp "$T/kde/systemsettings" "$T/bin5/systemsettings5"
chmod +x "$T/bin/systemsettings" "$T/bin6/kcmshell6" "$T/bin5/systemsettings5"
# The fallback cases run with a PATH holding ONLY one stub dir. dirname must be in it too: the installer resolves
# its own repo root with `dirname "$0"`, so without it ROOT silently becomes "/" and a missing DICTATE_SRC would
# point at the wrong source tree (S1).
for _kd in "$T/bin6" "$T/bin5"; do ln -sf "$(command -v dirname)" "$_kd/dirname"; done
: > "$T/kde.calls"
export PATH="$T/bin:$BASEPATH"
check "open_settings: the stub shadows the real systemsettings" \
  '[ "$(command -v systemsettings)" = "$T/bin/systemsettings" ]' "$(command -v systemsettings)"
check "open_settings: the restricted PATH still resolves the installer's repo root (dirname is there) (S1)" \
  '[ "$(env -u DICTATE_SRC HOME="$T/home" PATH="$T/bin6" /bin/sh "$T/repo/worker/dictate-install.sh" layout | sed -n "s/^source=//p")" = "$T/repo/dictate/linux" ]' \
  "$(env -u DICTATE_SRC HOME="$T/home" PATH="$T/bin6" /bin/sh "$T/repo/worker/dictate-install.sh" layout 2>&1)"
fresh_home
act dictate-kde01 dictate_open_settings
wait_for 15 done_any dictate-kde01
check "open_settings: done" 'status_is dictate-kde01 done' "$(cat "$H/status/dictate-kde01.json")"
check "open_settings: one step, labelled Keyboard settings" \
  'has "$H/status/dictate-kde01.json" "\"key\": \"open\", \"label\": \"Keyboard settings\", \"status\": \"done\"" && [ "$(grep -o "\"key\": \"[a-z_]*\"" "$H/status/dictate-kde01.json" | wc -l | tr -d " ")" = 1 ]' \
  "$(cat "$H/status/dictate-kde01.json")"
check "open_settings: systemsettings called with kcm_keys" 'has "$T/kde.calls" "^systemsettings kcm_keys$"' "$(cat "$T/kde.calls")"
check "open_settings: kde_settings is published true" 'has "$H/dictate.json" "\"kde_settings\": true"' "$(cat "$H/dictate.json")"
# the first installed one wins: systemsettings, then kcmshell6, then systemsettings5. Run directly with a PATH
# that holds ONLY the one stub — the real binaries must be unreachable (a running helper keeps its own PATH).
kde_step() {  # dir
  # DISPLAY: this case is about which editor is chosen; the session discovery it needs is covered by the start cases
  HOME="$T/home" DISPLAY=:0 PATH="$1" /bin/sh "$T/repo/worker/dictate-install.sh" step open_settings open
}
: > "$T/kde.calls"
check "open_settings: falls back to kcmshell6" 'kde_step "$T/bin6" && sleep 0.2 && has "$T/kde.calls" "^kcmshell6 kcm_keys$"'
: > "$T/kde.calls"
check "open_settings: falls back to systemsettings5" 'kde_step "$T/bin5" && sleep 0.2 && has "$T/kde.calls" "^systemsettings5 kcm_keys$"'
# W7: the helper comes back from a reboot without DISPLAY. The editor needs the session's display too, and a step
# that could not open anything must say so instead of claiming it did.
cat > "$T/kde/session-editor" <<EOF
#!/bin/sh
printf 'DISPLAY=%s\nWAYLAND_DISPLAY=%s\n' "\${DISPLAY:-}" "\${WAYLAND_DISPLAY:-}" >> "$T/kde.env"
exit "\${FAKE_KDE_RC:-0}"
EOF
chmod +x "$T/kde/session-editor"
session_fixture wayland :0
open_stop() { HOME="$T/home" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" stop >/dev/null 2>&1; }
: > "$T/kde.env"
open_stop
out=$(env -u DISPLAY -u WAYLAND_DISPLAY HOME="$T/home" DICTATE_SRC="$T/src" \
  DICTATE_KDE_SETTINGS="$T/kde/session-editor" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" \
  /bin/sh "$T/repo/worker/dictate-install.sh" step open_settings open 2>&1); rc=$?
check "open_settings: no DISPLAY + an active session -> the editor is opened on the session's display" \
  '[ "$rc" = 0 ] && printf "%s\n" "$out" | grep -q "opened the keyboard shortcut settings" && has "$T/kde.env" "^DISPLAY=:0$"' \
  "rc=$rc out=$out env=$(cat "$T/kde.env" 2>/dev/null)"
: > "$T/kde.env"
open_stop
out=$(env -u DISPLAY -u WAYLAND_DISPLAY FAKE_KDE_RC=3 HOME="$T/home" DICTATE_SRC="$T/src" \
  DICTATE_KDE_SETTINGS="$T/kde/session-editor" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" \
  /bin/sh "$T/repo/worker/dictate-install.sh" step open_settings open 2>&1); rc=$?
check "open_settings: an editor that exits at once is a failure, not a claim that it opened" \
  '[ "$rc" != 0 ] && printf "%s\n" "$out" | grep -q "exited with status 3" && ! printf "%s\n" "$out" | grep -q "opened the keyboard shortcut settings"' \
  "rc=$rc out=$out"
: > "$T/kde.env"
printf '' > "$FAKE_LOGINCTL_FIXTURE.list"
open_stop
out=$(env -u DISPLAY -u WAYLAND_DISPLAY HOME="$T/home" DICTATE_SRC="$T/src" \
  DICTATE_KDE_SETTINGS="$T/kde/session-editor" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" \
  /bin/sh "$T/repo/worker/dictate-install.sh" step open_settings open 2>&1); rc=$?
check "open_settings: no active session -> fails honestly and spawns nothing" \
  '[ "$rc" != 0 ] && printf "%s\n" "$out" | grep -q "no active graphical session found" && [ ! -s "$T/kde.env" ]' \
  "rc=$rc out=$out"
session_fixture
check "open_settings: an unknown mode is refused" '! HOME="$T/home" /bin/sh "$T/repo/worker/dictate-install.sh" step bogus open'
# no editor installed: the step fails and says exactly why (through the helper's error path)
stop_helper
export DICTATE_KDE_SETTINGS=""
export PATH="$BASEPATH"
start_helper
act dictate-kde04 dictate_open_settings
wait_for 15 done_any dictate-kde04
check "open_settings: no editor -> failed with the exact message" \
  'status_is dictate-kde04 failed && has "$H/status/dictate-kde04.json" "Keyboard settings failed: Couldn'"'"'t open the shortcut settings — systemsettings isn'"'"'t installed."' \
  "$(cat "$H/status/dictate-kde04.json")"
check "open_settings: kde_settings is published false" 'has "$H/dictate.json" "\"kde_settings\": false"' "$(cat "$H/dictate.json")"
check "open_settings: nothing else changed by the failure" '[ ! -e "$APP_BIN" ] && [ ! -e "$ENTRY" ]'
unset DICTATE_KDE_SETTINGS

# =========================================================== the config is never world-readable while written (W6)
fresh_home
( umask 000; HOME="$T/home" DICTATE_SRC="$T/src" DICTATE_KBUILDSYCOCA="$T/bin/kbuildsycoca6" \
    DICTATE_CHORD_DICTATE='Meta+Alt+D' DICTATE_CHORD_TRANSLATE='Meta+Alt+T' \
    DICTATE_APP_URL='http://127.0.0.1:8010' DICTATE_UMASK_PROBE="$T/umask.probe" \
    /bin/sh "$T/repo/worker/dictate-install.sh" step enable app >/dev/null )
check "config: the temp file is 0600 while being written (even with umask 000)" \
  '[ "$(cat "$T/umask.probe" 2>/dev/null)" = "-rw-------" ]' "$(cat "$T/umask.probe" 2>/dev/null)"
check "config: the final mode is 0600" '[ "$(ls -l "$CONF" | cut -c1-10)" = "-rw-------" ]' "$(ls -l "$CONF" 2>/dev/null)"

# =========================================================== a bystander mentioning the path is never signalled (W7)
mkdir -p "$HOME/.local/bin" "$HOME/.local/state/whisper-asr" "$XDG_RUNTIME_DIR/whisper-asr"
: > "$APP_BIN"                                   # so the decoy has a real file to hold open
tail -f "$APP_BIN" >/dev/null 2>&1 &
decoy=$!
sleep 0.3
app_gone() { [ -z "$(ps -eo args= | grep -F "$APP_BIN" | grep -v "grep -F" | grep -v "^tail -f")" ]; }
echo "$decoy" > "$HOME/.local/state/whisper-asr/dictate.pid"        # our pidfile points at the bystander
check "stop: our pidfile pointing at a bystander is not trusted" \
  'HOME="$T/home" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" stop | grep -q "not running" && kill -0 "$decoy" 2>/dev/null' \
  "$(ps -o command= -p "$decoy" 2>/dev/null)"
echo "$decoy" > "$XDG_RUNTIME_DIR/whisper-asr/dictate.pid"           # the app's own runtime pidfile too
check "stop: the app's runtime pidfile pointing at a bystander is not trusted" \
  'HOME="$T/home" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" stop | grep -q "not running" && kill -0 "$decoy" 2>/dev/null' \
  "$(ps -o command= -p "$decoy" 2>/dev/null)"
check "stop: the bystander survived both stops" 'kill -0 "$decoy" 2>/dev/null'
kill -TERM "$decoy" 2>/dev/null; wait "$decoy" 2>/dev/null || true
rm -f "$HOME/.local/state/whisper-asr/dictate.pid" "$XDG_RUNTIME_DIR/whisper-asr/dictate.pid"
# the real app is still found from the process table when no pidfile says where it is
HOME="$T/home" DICTATE_SRC="$T/src" DICTATE_KBUILDSYCOCA="$T/bin/kbuildsycoca6" \
  DICTATE_CHORD_DICTATE='Meta+Alt+D' DICTATE_CHORD_TRANSLATE='Meta+Alt+T' /bin/sh "$T/repo/worker/dictate-install.sh" step enable app >/dev/null
check "start: the app starts" \
  'HOME="$T/home" DICTATE_SRC="$T/src" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" start | grep -q "started (pid" && ! app_gone'
rm -f "$HOME/.local/state/whisper-asr/dictate.pid"  # force the process-table fallback
check "stop: finds and stops the app without its pidfile" \
  'HOME="$T/home" DICTATE_SRC="$T/src" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" stop | grep -q "stopped (pid" && app_gone' \
  "$(ps -eo args= | grep -F "$APP_BIN" | grep -v "grep -F")"

# =========================================================== Start from a helper that has no display (P8 close-out)
# The helper runs as a systemd *user* service, so after a reboot it has no DISPLAY/WAYLAND_DISPLAY: Start used to
# report "no window yet (no display attached)" and the owner had to launch the app by hand. It now asks loginctl for
# this user's own active session. Nothing real is opened here: loginctl is the stub above and "the app" is the fake
# one installed by the previous cases, which records the display it was handed.
start_step() {  # command...: the installer's start, with the app stopped first (usually `env -u … sh … start`)
  HOME="$T/home" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" stop >/dev/null 2>&1
  : > "$FAKE_APP_ENV"; : > "$FAKE_LOGINCTL_CALLS"
  "$@"
}
# (a) no DISPLAY, and loginctl reports an active wayland session whose Display is :0
session_fixture wayland :0
out=$(start_step env -u DISPLAY -u WAYLAND_DISPLAY HOME="$T/home" DICTATE_SRC="$T/src" \
  XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" start 2>&1)
check "start: no DISPLAY + an active session -> the app is launched on the session's display" \
  'printf "%s\n" "$out" | grep -q "started (pid" && has "$FAKE_APP_ENV" "^DISPLAY=:0$" && ! app_gone' \
  "out: $out | env: $(cat "$FAKE_APP_ENV" 2>/dev/null)"
check "start: the log names the discovered session (the card shows the log tail)" \
  'printf "%s\n" "$out" | grep -q "using the active wayland session (DISPLAY=:0"' "$out"
check "start: discovery went through loginctl, only for this user" \
  'has "$FAKE_LOGINCTL_CALLS" "^list-sessions --no-legend$" && has "$FAKE_LOGINCTL_CALLS" "^show-session 2 "'
# (b) no active session at all: an honest failure, and nothing was launched
printf '' > "$FAKE_LOGINCTL_FIXTURE.list"
out=$(start_step env -u DISPLAY -u WAYLAND_DISPLAY HOME="$T/home" DICTATE_SRC="$T/src" \
  XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" start 2>&1); rc=$?
check "start: no active session -> fails with the honest message" \
  '[ "$rc" != 0 ] && printf "%s\n" "$out" | grep -q "no active graphical session found"' "rc=$rc out=$out"
check "start: no active session -> nothing was launched" 'app_gone && [ ! -s "$FAKE_APP_ENV" ]'
# (c) a DISPLAY this process already has always wins over discovery
session_fixture wayland :0
out=$(start_step env -u WAYLAND_DISPLAY DISPLAY=:9 HOME="$T/home" DICTATE_SRC="$T/src" \
  XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" start 2>&1)
check "start: an inherited DISPLAY wins over the discovered session" \
  'printf "%s\n" "$out" | grep -q "started (pid" && has "$FAKE_APP_ENV" "^DISPLAY=:9$" && ! has "$FAKE_APP_ENV" "^DISPLAY=:0$"' \
  "env: $(cat "$FAKE_APP_ENV" 2>/dev/null)"
check "start: nothing is discovered when a display is already there" '! has "$FAKE_LOGINCTL_CALLS" "list-sessions"'
# (d) wayland session without Display: WAYLAND_DISPLAY comes from the newest wayland-* socket in its runtime dir
session_fixture wayland ""
: > "$T/run/wayland-9"; sleep 0.05; : > "$T/run/wayland-1"; : > "$T/run/wayland-1.lock"
out=$(start_step env -u DISPLAY -u WAYLAND_DISPLAY HOME="$T/home" DICTATE_SRC="$T/src" \
  XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" start 2>&1)
check "start: WAYLAND_DISPLAY is the newest wayland-* socket in the session's runtime dir" \
  'has "$FAKE_APP_ENV" "^WAYLAND_DISPLAY=wayland-1$" && ! has "$FAKE_APP_ENV" "wayland-9" && ! has "$FAKE_APP_ENV" "\.lock"' \
  "env: $(cat "$FAKE_APP_ENV" 2>/dev/null)"
check "start: a wayland session with no X socket gets no made-up DISPLAY" 'has "$FAKE_APP_ENV" "^DISPLAY=$"'
rm -f "$T/run/wayland-9" "$T/run/wayland-1" "$T/run/wayland-1.lock"
# (e) wayland with XWayland running: DISPLAY comes from the X socket (typing falls back to xdotool, which needs it)
# The listener must outlive the check: a socket file left by a process that has exited is the stale case below.
XSOCK_PIDS=""
xsock_up() {  # path: a live X-like socket (a background listener; nothing speaks the X protocol on it)
  python3 -c 'import socket, sys, time
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.bind(sys.argv[1]); s.listen(16)
time.sleep(300)' "$1" &
  XSOCK_PIDS="$XSOCK_PIDS $!"
  wait_for 5 test -S "$1"
}
xsock_stale() {  # path: the file a dead X server leaves behind (bound once, nothing listening now)
  python3 -c 'import socket, sys
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.bind(sys.argv[1])' "$1"
}
session_fixture wayland ""
xsock_up "$T/xsock/X0"
out=$(start_step env -u DISPLAY -u WAYLAND_DISPLAY HOME="$T/home" DICTATE_SRC="$T/src" \
  XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" start 2>&1)
check "start: a wayland session with XWayland also gets DISPLAY=:0 (xdotool typing needs it)" \
  'has "$FAKE_APP_ENV" "^DISPLAY=:0$"' "env: $(cat "$FAKE_APP_ENV" 2>/dev/null) out: $out"
rm -f "$T/xsock/X0"
# W2: a socket file outlives the X server that made it — a stale one must not be exported
xsock_stale "$T/xsock/X0"
out=$(start_step env -u DISPLAY -u WAYLAND_DISPLAY HOME="$T/home" DICTATE_SRC="$T/src" \
  XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" start 2>&1)
check "start: a stale X socket nothing answers on is not exported" \
  '! has "$FAKE_APP_ENV" "^DISPLAY=:" && printf "%s\n" "$out" | grep -q "found the wayland session but not its display"' \
  "env: $(cat "$FAKE_APP_ENV" 2>/dev/null) out: $out"
rm -f "$T/xsock/X0"
# W2: the newest answering socket wins, never the alphabetically first one
xsock_up "$T/xsock/X0"
sleep 0.05
xsock_up "$T/xsock/X4"
out=$(start_step env -u DISPLAY -u WAYLAND_DISPLAY HOME="$T/home" DICTATE_SRC="$T/src" \
  XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" start 2>&1)
check "start: the newest X socket is the display (not the alphabetically first one)" \
  'has "$FAKE_APP_ENV" "^DISPLAY=:4$"' "env: $(cat "$FAKE_APP_ENV" 2>/dev/null) out: $out"
rm -f "$T/xsock/X4"
sleep 0.05
xsock_stale "$T/xsock/X7"                    # newer than :0, and dead
out=$(start_step env -u DISPLAY -u WAYLAND_DISPLAY HOME="$T/home" DICTATE_SRC="$T/src" \
  XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" start 2>&1)
check "start: a newer dead socket falls back to the one that answers" \
  'has "$FAKE_APP_ENV" "^DISPLAY=:0$"' "env: $(cat "$FAKE_APP_ENV" 2>/dev/null) out: $out"
rm -f "$T/xsock/X7"
# W2: with nothing able to verify the socket (no python, no xdotool) the display is not guessed
out=$(start_step env -u DISPLAY -u WAYLAND_DISPLAY HOME="$T/home" DICTATE_SRC="$T/src" \
  DICTATE_PYTHON=/nonexistent/python3 PATH="$T/tools" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" \
  /bin/sh "$T/repo/worker/dictate-install.sh" start 2>&1)
check "start: an unverifiable X socket is not exported (Wayland-only, no invented DISPLAY)" \
  '! has "$FAKE_APP_ENV" "^DISPLAY=:" && printf "%s\n" "$out" | grep -q "found the wayland session but not its display"' \
  "env: $(cat "$FAKE_APP_ENV" 2>/dev/null) out: $out"
rm -f "$T/xsock/X0"
# (f) the X cookie: without it an X11 client is refused ("Authorization required"), which is how the first version
# of this fix failed live — the app forces GDK_BACKEND=x11 for its always-on-top pill.
session_fixture wayland :0
: > "$T/run/xauth_kde"
out=$(start_step env -u DISPLAY -u WAYLAND_DISPLAY HOME="$T/home" DICTATE_SRC="$T/src" \
  XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" start 2>&1)
check "start: the session's X cookie is handed to the app" \
  'has "$FAKE_APP_ENV" "^XAUTHORITY=$T/run/xauth_kde$"' "env: $(cat "$FAKE_APP_ENV" 2>/dev/null)"
check "start: the log shows the cookie it used" \
  'printf "%s\n" "$out" | grep -q "XAUTHORITY=$T/run/xauth_kde"' "$out"
rm -f "$T/run/xauth_kde"
: > "$T/home/.Xauthority"
out=$(start_step env -u DISPLAY -u WAYLAND_DISPLAY HOME="$T/home" DICTATE_SRC="$T/src" \
  XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" start 2>&1)
check "start: ~/.Xauthority is the fallback when the runtime dir has no cookie" \
  'has "$FAKE_APP_ENV" "^XAUTHORITY=$T/home/.Xauthority$"' "env: $(cat "$FAKE_APP_ENV" 2>/dev/null)"
rm -f "$T/home/.Xauthority"
# an inherited XAUTHORITY is never replaced by the discovered one
: > "$T/run/xauth_kde"
out=$(start_step env -u DISPLAY -u WAYLAND_DISPLAY XAUTHORITY=/some/where/xauth HOME="$T/home" DICTATE_SRC="$T/src" \
  XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" start 2>&1)
check "start: an inherited XAUTHORITY wins over the session's cookie" \
  'has "$FAKE_APP_ENV" "^XAUTHORITY=/some/where/xauth$"' "env: $(cat "$FAKE_APP_ENV" 2>/dev/null)"
rm -f "$T/run/xauth_kde"
# W1: a display WAS found (this process's own or the discovered one), so "no display" cannot be the explanation —
# the app really died at launch. The step must fail with the end of its log, never report the old lenient success.
cp "$APP_BIN" "$T/app.bin.bak"
cat > "$APP_BIN" <<EOF
#!/bin/sh
echo "fatal: cannot open the display" >&2
exit 1
EOF
chmod +x "$APP_BIN"
: > "$HOME/.local/state/whisper-asr/dictate.log"
out=$(start_step env -u DISPLAY -u WAYLAND_DISPLAY HOME="$T/home" DICTATE_SRC="$T/src" \
  XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" start 2>&1); rc=$?
check "start: an app that dies at launch is an honest failure, with its log tail" \
  '[ "$rc" != 0 ] && printf "%s\n" "$out" | grep -q "exited at once" && printf "%s\n" "$out" | grep -q "cannot open the display"' \
  "rc=$rc out=$out"
check "start: that failure never claims a window or a session start" \
  '! printf "%s\n" "$out" | grep -q "no window yet" && ! printf "%s\n" "$out" | grep -qE "(^| )started \(pid"' "$out"
cp "$T/app.bin.bak" "$APP_BIN"
HOME="$T/home" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" stop >/dev/null 2>&1
session_fixture                          # the later cases use the default session again

# =========================================================== an installer that does not publish the field yet
# Defensive: the helper appends the default so the card always has a code to render, even against older state.
stop_helper
cat > "$T/old-status.sh" <<'EOF'
#!/bin/sh
case "${1:-}" in
  status) printf '{"installed": false, "version": null, "running": false, "autostart": false, "shortcuts": {"dictate": null, "translate": null}, "kde_ok": false, "app_url": null, "detected_at": "2026-10-24T10:00:00Z"}\n' ;;
esac
EOF
rm -f "$H/dictate.json"
export HELPER_DICTATE_SH="$T/old-status.sh"
start_helper
wait_for 12 has "$H/dictate.json" '"translate_target": "en"'
check "state without the field still publishes translate_target en" \
  'has "$H/dictate.json" "\"translate_target\": \"en\"" && head -c 1 "$H/dictate.json" | grep -q "{" && tail -c 2 "$H/dictate.json" | grep -q "}"' \
  "$(cat "$H/dictate.json" 2>/dev/null)"

stop_helper
export HELPER_DICTATE_SH="$T/repo/worker/dictate-install.sh"

# =========================================================== P8.1: Edit / Assistant entries, published chords, preview
fresh_home
act dictate-x01 dictate_enable ',"app_url":"http://127.0.0.1:8010","shortcuts":{"dictate":"Meta+Alt+D","translate":"Meta+Alt+T"},"autostart":true'
wait_for 15 done_any dictate-x01
check "p8.1 enable: done" 'status_is dictate-x01 done' "$(cat "$H/status/dictate-x01.json" 2>/dev/null)"
check "p8.1 enable: the Edit entry runs --edit on Meta+Alt+E (hidden)" \
  'has "$EENTRY" "^Exec=\"$APP_BIN\" --edit$" && has "$EENTRY" "^X-KDE-Shortcuts=Meta+Alt+E$" && has "$EENTRY" "^NoDisplay=true$"' "$(cat "$EENTRY" 2>/dev/null)"
check "p8.1 enable: the Assistant entry runs --assistant on Meta+Alt+A (hidden)" \
  'has "$AENTRY" "^Exec=\"$APP_BIN\" --assistant$" && has "$AENTRY" "^X-KDE-Shortcuts=Meta+Alt+A$" && has "$AENTRY" "^NoDisplay=true$"' "$(cat "$AENTRY" 2>/dev/null)"
check "p8.1 enable: dictate.json publishes the four shortcuts and chords, and preview on" \
  'has "$H/dictate.json" "\"shortcuts\": {\"dictate\": \"Meta+Alt+D\", \"translate\": \"Meta+Alt+T\", \"edit\": \"Meta+Alt+E\", \"assistant\": \"Meta+Alt+A\"}" && has "$H/dictate.json" "\"chords\": {\"dictate\": \"Meta+Alt+D\", \"translate\": \"Meta+Alt+T\", \"edit\": \"Meta+Alt+E\", \"assistant\": \"Meta+Alt+A\"}" && has "$H/dictate.json" "\"preview\": {\"enabled\": true}"' \
  "$(cat "$H/dictate.json" 2>/dev/null)"
check "p8.1 enable: the extra chords were bound live like the pair" \
  'has "$FAKE_SEQ" "^dbus setShortcut whisper-dictate-edit.desktop 402653253$" && has "$FAKE_SEQ" "^dbus setShortcut whisper-dictate-assistant.desktop 402653249$"' "$(cat "$FAKE_SEQ" 2>/dev/null)"
# KDE's own editor (a supported flow) changes the chord on the entry: a later write keeps it.
sed -i 's/^X-KDE-Shortcuts=Meta+Alt+E$/X-KDE-Shortcuts=Ctrl+Alt+Q/' "$EENTRY"
DICTATE_SHORTCUT_MODE=toggle sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/x-keep.txt" 2>&1
check "p8.1 set_shortcuts: a chord changed in KDE's editor is kept, not reset to the default" \
  'has "$EENTRY" "^X-KDE-Shortcuts=Ctrl+Alt+Q$" && has "$AENTRY" "^X-KDE-Shortcuts=Meta+Alt+A$"' "$(cat "$T/x-keep.txt") $(cat "$EENTRY")"
check "p8.1 set_shortcuts: a chord changed in KDE's editor is what the console reads (like Dictate's)" \
  'sh "$T/repo/worker/dictate-install.sh" status | grep -q "\"edit\": \"Ctrl+Alt+Q\""' "$(sh "$T/repo/worker/dictate-install.sh" status)"
# The app's own stored chords for the two actions survive an installer write of shortcuts.json.
printf '{"mode": "toggle", "requested": "toggle", "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T", "edit": "Meta+Alt+9", "assistant": "Meta+Alt+8"}, "hold_available": false, "written_at": 1}\n' > "$HOME/.local/state/whisper-asr/shortcuts.json"
rm -f "$EENTRY" "$AENTRY"
DICTATE_SHORTCUT_MODE=toggle sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/x-store.txt" 2>&1
check "p8.1 set_shortcuts: the stored edit / assistant chords are used and written back" \
  'has "$EENTRY" "^X-KDE-Shortcuts=Meta+Alt+9$" && has "$AENTRY" "^X-KDE-Shortcuts=Meta+Alt+8$" && has "$HOME/.local/state/whisper-asr/shortcuts.json" "\"edit\": \"Meta+Alt+9\""' \
  "$(cat "$T/x-store.txt") $(cat "$HOME/.local/state/whisper-asr/shortcuts.json")"
# An edit chord equal to Dictate's is left off the entry AND its remembered KDE override is dropped (code review on
# 9782fc1), so the old chord cannot come back at sign-in and fight the pair.
printf '{"mode": "toggle", "requested": "toggle", "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T", "edit": "Meta+Alt+D", "assistant": "Meta+Alt+8"}, "hold_available": false, "written_at": 1}\n' > "$HOME/.local/state/whisper-asr/shortcuts.json"
rm -f "$EENTRY" "$AENTRY"; : > "$FAKE_SEQ"
DICTATE_SHORTCUT_MODE=toggle DICTATE_CHORD_DICTATE=Meta+Alt+D DICTATE_CHORD_TRANSLATE=Meta+Alt+T \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/x-conflict.txt" 2>&1
check "p8.1 set_shortcuts: an edit chord equal to Dictate's is left off (E == D)" \
  '! has "$EENTRY" "^X-KDE-Shortcuts=" && has "$AENTRY" "^X-KDE-Shortcuts=Meta+Alt+8$" && ! has "$FAKE_SEQ" "setShortcut whisper-dictate-edit.desktop [1-9]"' \
  "$(cat "$T/x-conflict.txt") $(cat "$EENTRY") $(cat "$FAKE_SEQ")"
check "p8.1 set_shortcuts: the cleared extra's remembered KDE override is forgotten" \
  'has "$FAKE_SEQ" "^kwrite delete services\]\[whisper-dictate-edit.desktop$" && ! has "$FAKE_SEQ" "^kwrite delete services\]\[whisper-dictate-assistant.desktop$"' \
  "$(cat "$FAKE_SEQ")"
# A malformed stored chord is never written: the default stands in.
printf '{"mode": "toggle", "requested": "toggle", "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T", "edit": "Meta+Alt+", "assistant": "rm -rf /"}, "hold_available": false, "written_at": 1}\n' > "$HOME/.local/state/whisper-asr/shortcuts.json"
rm -f "$EENTRY" "$AENTRY"
DICTATE_SHORTCUT_MODE=toggle DICTATE_CHORD_DICTATE=Meta+Alt+D DICTATE_CHORD_TRANSLATE=Meta+Alt+T \
  sh "$T/repo/worker/dictate-install.sh" step set_shortcuts shortcuts > "$T/x-bad.txt" 2>&1
check "p8.1 set_shortcuts: malformed stored edit / assistant chords fall back to the defaults" \
  'has "$EENTRY" "^X-KDE-Shortcuts=Meta+Alt+E$" && has "$AENTRY" "^X-KDE-Shortcuts=Meta+Alt+A$"' \
  "$(cat "$T/x-bad.txt") $(cat "$EENTRY") $(cat "$AENTRY")"
printf 'PREVIEW=off\n' >> "$CONF"
check "p8.1 status: PREVIEW=off in dictate.conf publishes preview.enabled false" \
  'sh "$T/repo/worker/dictate-install.sh" status | grep -q "\"preview\": {\"enabled\": false}"' "$(sh "$T/repo/worker/dictate-install.sh" status)"
# The console's own Edit / Assistant keys reach KDE through the helper, like the Dictate pair (owner, 11 Nov).
act dictate-x05 dictate_shortcuts ',"shortcuts":{"dictate":"Meta+Alt+D","translate":"Meta+Alt+T","edit":"Meta+Alt+7","assistant":"Meta+Alt+6"},"mode":"toggle"'
wait_for 15 done_any dictate-x05
check "p8.1 console: set_shortcuts with edit / assistant is done" 'status_is dictate-x05 done' "$(cat "$H/status/dictate-x05.json" 2>/dev/null)"
check "p8.1 console: the Edit / Assistant entries take the console's keys" \
  'has "$EENTRY" "^X-KDE-Shortcuts=Meta+Alt+7$" && has "$AENTRY" "^X-KDE-Shortcuts=Meta+Alt+6$"' "$(cat "$EENTRY" "$AENTRY" 2>/dev/null)"
check "p8.1 console: the state the console reads names them" \
  'has "$HOME/.local/state/whisper-asr/shortcuts.json" "\"edit\": \"Meta+Alt+7\"" && has "$HOME/.local/state/whisper-asr/shortcuts.json" "\"assistant\": \"Meta+Alt+6\""' \
  "$(cat "$HOME/.local/state/whisper-asr/shortcuts.json")"
act dictate-x02 dictate_turn_off
wait_for 15 done_any dictate-x02
check "p8.1 turn_off: the Edit and Assistant entries are gone" '[ ! -e "$EENTRY" ] && [ ! -e "$AENTRY" ]' "$(ls "$APPS" 2>/dev/null)"
act dictate-x03 dictate_enable ',"app_url":"http://127.0.0.1:8010","autostart":true'
wait_for 15 done_any dictate-x03
check "p8.1 re-enable: the entries are back" '[ -f "$EENTRY" ] && [ -f "$AENTRY" ]' "$(ls "$APPS" 2>/dev/null)"
act dictate-x04 dictate_uninstall
wait_for 15 done_any dictate-x04
check "p8.1 uninstall: no Edit or Assistant entry is left" '[ ! -e "$EENTRY" ] && [ ! -e "$AENTRY" ]' "$(ls "$APPS" 2>/dev/null)"

# =========================================================== the GTK 4 app is what gets installed (owner, 11 Nov)
G4="$T/src-gtk4"
rm -rf "$G4"; cp -R "$T/src" "$G4"; mkdir -p "$G4/gtk4/dictate_gtk4/ui"
printf '#!/usr/bin/env python3\n# gtk4 launcher\n' > "$G4/whisper-dictate-gtk4"
: > "$G4/gtk4/dictate_gtk4/__init__.py"; : > "$G4/gtk4/dictate_gtk4/ui/window.py"
mkdir -p "$SHARE/gtk4/dictate_gtk4"; : > "$SHARE/gtk4/dictate_gtk4/stale.py"
DICTATE_SRC="$G4" sh "$T/repo/worker/dictate-install.sh" step enable app > "$T/g4.txt" 2>&1
check "gtk4: the GTK 4 launcher becomes the installed app" \
  'has "$APP_BIN" "^# gtk4 launcher$" && [ -x "$APP_BIN" ]' "$(cat "$T/g4.txt"; head -2 "$APP_BIN")"
check "gtk4: its package is copied under the share folder, a stale module removed" \
  '[ -f "$SHARE/gtk4/dictate_gtk4/__init__.py" ] && [ -f "$SHARE/gtk4/dictate_gtk4/ui/window.py" ] && [ ! -e "$SHARE/gtk4/dictate_gtk4/stale.py" ]' \
  "$(find "$SHARE/gtk4" 2>/dev/null)"
sh "$T/repo/worker/dictate-install.sh" step enable app > /dev/null 2>&1      # put the fixture app back

# Start runs the app in its own app unit (KDE files its portal shortcuts under that id), never a terminal's.
printf '%s\n' '#!/bin/sh' 'echo "systemd-run $*" >> "$T_SRUN_LOG"; printf "arg:%s\\n" "$@" >> "$T_SRUN_LOG"' \
  'while [ $# -gt 0 ]; do case "$1" in -E) shift 2 ;; --*) shift ;; *) break ;; esac; done' \
  '"$@" &' 'exit 0' > "$T/bin/systemd-run"
printf '%s\n' '#!/bin/sh' 'exit 0' > "$T/bin/systemctl"
chmod +x "$T/bin/systemd-run" "$T/bin/systemctl"
HOME="$T/home" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" stop >/dev/null 2>&1
: > "$T/srun.log"
PATH="$T/bin:$PATH" T_SRUN_LOG="$T/srun.log" DICTATE_SYSTEMD_RUN="$T/bin/systemd-run" LANG="a b*" \
  sh "$T/repo/worker/dictate-install.sh" start > "$T/srun.txt" 2>&1
rc=$?
check "start: the app runs in its own app-whisper\\x2ddictate@ unit" \
  '[ "$rc" = 0 ] && grep -qF -- "--unit=app-whisper\\x2ddictate@" "$T/srun.log" && has "$T/srun.txt" "started (unit app-whisper"' \
  "$(cat "$T/srun.txt") $(cat "$T/srun.log")"
check "start: a value with a space or a glob character stays one -E word" \
  'grep -qxF "arg:LANG=a b*" "$T/srun.log"' "$(cat "$T/srun.log")"
HOME="$T/home" XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR" /bin/sh "$T/repo/worker/dictate-install.sh" stop >/dev/null 2>&1
rm -f "$T/bin/systemctl"

# A source with an empty GTK 4 package fails the step and leaves the installed package in place (review on 6070461).
DICTATE_SRC="$G4" sh "$T/repo/worker/dictate-install.sh" step enable app > /dev/null 2>&1
mkdir -p "$T/src-empty"; cp -R "$G4/." "$T/src-empty/"; find "$T/src-empty/gtk4/dictate_gtk4" -name '*.py' -delete
DICTATE_SRC="$T/src-empty" sh "$T/repo/worker/dictate-install.sh" step enable app > "$T/g4e.txt" 2>&1
rc=$?
check "gtk4: an empty package is refused and the installed one survives" \
  '[ "$rc" != 0 ] && [ -f "$SHARE/gtk4/dictate_gtk4/__init__.py" ] && [ ! -e "$SHARE/gtk4.new" ]' "$(cat "$T/g4e.txt"; find "$SHARE/gtk4" 2>/dev/null)"
sh "$T/repo/worker/dictate-install.sh" step enable app > /dev/null 2>&1      # put the fixture app back

# The first GTK 4 build's own autostart entry is removed (it would start a second, broken instance at sign-in).
mkdir -p "$HOME/.config/autostart"; printf '[Desktop Entry]\nExec=whisper-dictate-gtk4\n' > "$HOME/.config/autostart/whisper-dictate-gtk4.desktop"
DICTATE_AUTOSTART=1 sh "$T/repo/worker/dictate-install.sh" step enable autostart > /dev/null 2>&1
check "autostart: the old whisper-dictate-gtk4.desktop entry is removed on enable" \
  '[ ! -e "$HOME/.config/autostart/whisper-dictate-gtk4.desktop" ] && [ -f "$HOME/.config/autostart/whisper-dictate.desktop" ]' "$(ls "$HOME/.config/autostart")"

# =========================================================== the five language lists must not drift
lang_out=$(python3 "$T/langcheck.py" "$ROOT" 2>&1); lang_rc=$?
check "language lists: same 26 codes and names in installer/app/API/GTK/web" '[ "$lang_rc" = 0 ]' "$lang_out"

echo "dictate-install: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
