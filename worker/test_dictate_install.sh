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
echo $$ > "$FAKE_APP_PIDF"
sleep 60
EOF
chmod +x "$T/src/whisper-dictate"
printf '# shared recorder/POST/vocabulary code\n' > "$T/src/dictate_core.py"
printf '#!/bin/sh\necho fake headless take\n' > "$T/src/dictate.sh"
chmod +x "$T/src/dictate.sh"
printf '<svg xmlns="http://www.w3.org/2000/svg"/>\n' > "$T/src/icons/whisper-dictate-idle-symbolic.svg"
cp "$ROOT/dictate/linux/dictate.conf.example" "$T/src/dictate.conf.example"
cat > "$T/bin/kbuildsycoca6" <<'EOF'
#!/bin/sh
echo "sycoca $*" >> "$FAKE_SYCOCA_CALLS"
EOF
chmod +x "$T/bin/kbuildsycoca6"

export HOME="$T/home"
export XDG_DATA_HOME="$T/home/.local/share" XDG_CONFIG_HOME="$T/home/.config" XDG_STATE_HOME="$T/home/.local/state"
export XDG_RUNTIME_DIR="$T/run"          # never the owner's /run/user/…: the real app's pid file lives there
mkdir -p "$T/run"
unset DISPLAY WAYLAND_DISPLAY            # nothing here may try to open a window
export HELPER_SETUP_SH="$T/repo/worker/stub-setup.sh" HELPER_DICTATE_SH="$T/repo/worker/dictate-install.sh"
export HELPER_POLL_SEC=0.2 DICTATE_SRC="$T/src" DICTATE_KBUILDSYCOCA="$T/bin/kbuildsycoca6"
export FAKE_APP_LOG="$T/app.log" FAKE_APP_PIDF="$T/app.pid" FAKE_SYCOCA_CALLS="$T/sycoca.calls"
unset RUN_DIR
: > "$FAKE_APP_LOG"; : > "$FAKE_SYCOCA_CALLS"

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
AUTOSTART="$HOME/.config/autostart/whisper-dictate.desktop"
CONF="$HOME/.config/whisper-asr/dictate.conf"

start_helper() { helper start >/dev/null; wait_for 5 test -s "$H/alive"; }
stop_helper() { helper stop >/dev/null; }
fresh_home() {  # a clean slate: no app, no config, no entries (the helper must be restarted for HOME to change)
  stop_helper
  kill_apps
  rm -rf "$T/home"
  mkdir -p "$T/home"
  : > "$FAKE_APP_LOG"; : > "$FAKE_SYCOCA_CALLS"
  start_helper
}

# =========================================================== enable (fresh HOME)
fresh_home
check "the state command writes nothing into a fresh HOME" '[ ! -e "$T/home/.local" ] && [ ! -e "$T/home/.config" ]' \
  "$(ls -a "$T/home" 2>/dev/null)"
check "dictate.json exists at helper start" '[ -s "$H/dictate.json" ] && has "$H/dictate.json" "\"installed\": false"'

act dictate-en01 dictate_enable ',"app_url":"http://127.0.0.1:8010","shortcuts":{"dictate":"Meta+Alt+D","translate":"Meta+Alt+T"},"autostart":true'
wait_for 15 done_any dictate-en01
check "enable: done" 'status_is dictate-en01 done' "$(cat "$H/status/dictate-en01.json" 2>/dev/null)"
check "enable: the five steps, in order, with the card's labels" \
  '[ "$(grep -o "\"key\": \"[a-z_]*\"" "$H/status/dictate-en01.json" | sed "s/\"key\": \"//; s/\"//" | tr "\n" " ")" = "app menu_entry shortcuts autostart start " ]' \
  "$(cat "$H/status/dictate-en01.json")"
check "enable: labels are the approved copy" 'has "$H/status/dictate-en01.json" "\"key\": \"app\", \"label\": \"Whisper Dictate app\"" && has "$H/status/dictate-en01.json" "\"key\": \"menu_entry\", \"label\": \"Application menu entry\""'
check "enable: app installed 0755 in ~/.local/bin" '[ -x "$APP_BIN" ] && [ -f "$SHARE/dictate_core.py" ] && [ -f "$SHARE/icons/whisper-dictate-idle-symbolic.svg" ]'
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
check "enable: dictate.json carries both chords" 'has "$H/dictate.json" "\"shortcuts\": {\"dictate\": \"Meta+Alt+D\", \"translate\": \"Meta+Alt+T\"}"'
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
check "set_shortcuts: one step only" '[ "$(grep -o "\"key\": \"[a-z_]*\"" "$H/status/dictate-sc01.json" | wc -l | tr -d " ")" = 1 ]'
check "set_shortcuts: all three entries rewritten, the visible one without a chord" \
  'has "$DENTRY" "^X-KDE-Shortcuts=Meta+Ctrl+9$" && has "$TENTRY" "^X-KDE-Shortcuts=Ctrl+Shift+F5$" && ! has "$ENTRY" "X-KDE-Shortcuts=" && has "$DENTRY" "^Exec=\"$APP_BIN\" --toggle$"'
check "set_shortcuts: dictate.json follows" 'has "$H/dictate.json" "\"dictate\": \"Meta+Ctrl+9\"" && has "$H/dictate.json" "\"translate\": \"Ctrl+Shift+F5\""'

# =========================================================== invalid chords never reach a file
check "invalid chords: the entries still hold the last good chords" 'has "$DENTRY" "^X-KDE-Shortcuts=Meta+Ctrl+9$" && ! has "$ENTRY" "X-KDE-Shortcuts="'
i=0
for ch in 'Super+Q' 'Meta+Meta+A' 'Meta++' 'Meta+A;rm -rf '"$T"'/pwned' 'Meta+F25'; do
  i=$((i + 1))
  id=$(printf 'dictate-bad%s' "$i")
  act "$id" dictate_shortcuts ',"shortcuts":{"dictate":"'"$ch"'","translate":"Meta+Alt+T"}'
  wait_for 15 done_any "$id"
  check "invalid chord refused: $ch" \
    "status_is $id failed && has \"\$H/status/$id.json\" 'invalid shortcut: $ch'" "$(cat "$H/status/$id.json" 2>/dev/null)"
done
act dictate-bad6 dictate_shortcuts ',"shortcuts":{"dictate":"","translate":"Meta+Alt+T"}'
wait_for 15 done_any dictate-bad6
check "invalid chord refused: empty" 'status_is dictate-bad6 failed && has "$H/status/dictate-bad6.json" "\"error\": \"Shortcuts failed: invalid shortcut: \""' "$(cat "$H/status/dictate-bad6.json")"
check "invalid chords: nothing was executed and no file was rewritten" \
  '[ ! -e "$T/pwned" ] && has "$DENTRY" "^X-KDE-Shortcuts=Meta+Ctrl+9$" && has "$TENTRY" "^X-KDE-Shortcuts=Ctrl+Shift+F5$"'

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
check "turn_off: dictate.json says stopped, no chords, no autostart" \
  'has "$H/dictate.json" "\"installed\": true" && has "$H/dictate.json" "\"running\": false" && has "$H/dictate.json" "\"autostart\": false" && has "$H/dictate.json" "\"shortcuts\": {\"dictate\": null, \"translate\": null}"' \
  "$(cat "$H/dictate.json")"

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
check "uninstall: the settings step says so" 'has "$H/logs/dictate-un01.log" "settings kept"'
check "uninstall: dictate.json says not installed, with no version" 'has "$H/dictate.json" "\"installed\": false" && has "$H/dictate.json" "\"version\": null" && has "$H/dictate.json" "\"running\": false"'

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
  'st | grep -q "\"shortcuts\": {\"dictate\": null, \"translate\": \"Meta+Alt+T\"}"' "$(st)"
act dictate-up01 dictate_enable ',"app_url":"http://127.0.0.1:8010"'
wait_for 15 done_any dictate-up01
check "upgrade: enable on a pre-fix install is done" 'status_is dictate-up01 done' "$(cat "$H/status/dictate-up01.json")"
check "upgrade: the owner's chord moved to the hidden dictate entry, the visible entry lost it" \
  'has "$DENTRY" "^X-KDE-Shortcuts=Meta+Ctrl+D$" && ! has "$ENTRY" "X-KDE-Shortcuts="' "$(cat "$ENTRY" 2>/dev/null)"
check "upgrade: the translate chord and its entry are kept" 'has "$TENTRY" "^X-KDE-Shortcuts=Meta+Alt+T$"'
check "upgrade: status now reports the dictate chord the shortcut actually runs" \
  'st | grep -q "\"shortcuts\": {\"dictate\": \"Meta+Ctrl+D\", \"translate\": \"Meta+Alt+T\"}"' "$(st)"
check "upgrade: the app was installed and started by the same action" '[ -x "$APP_BIN" ] && [ -n "$(pgrep -f -- "$APP_BIN")" ]'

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
: > "$T/kde.calls"
export PATH="$T/bin:$BASEPATH"
check "open_settings: the stub shadows the real systemsettings" \
  '[ "$(command -v systemsettings)" = "$T/bin/systemsettings" ]' "$(command -v systemsettings)"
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
  HOME="$T/home" PATH="$1" /bin/sh "$T/repo/worker/dictate-install.sh" step open_settings open
}
: > "$T/kde.calls"
check "open_settings: falls back to kcmshell6" 'kde_step "$T/bin6" && sleep 0.2 && has "$T/kde.calls" "^kcmshell6 kcm_keys$"'
: > "$T/kde.calls"
check "open_settings: falls back to systemsettings5" 'kde_step "$T/bin5" && sleep 0.2 && has "$T/kde.calls" "^systemsettings5 kcm_keys$"'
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

# =========================================================== the five language lists must not drift
lang_out=$(python3 "$T/langcheck.py" "$ROOT" 2>&1); lang_rc=$?
check "language lists: same 26 codes and names in installer/app/API/GTK/web" '[ "$lang_rc" = 0 ]' "$lang_out"

echo "dictate-install: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
