#!/bin/sh
# QA (independent verification, G2-S1): extra cases for worker/dictate-install-mac.sh that
# worker/test_dictate_install_mac.sh does not cover. macOS only (real plutil/osascript, pure computation);
# everything else is stubbed in a scratch HOME/apps dir. Never touches ~/Applications, ~/Library/LaunchAgents,
# launchd or a running Whisper Dictate (the fake ps only lists this script's own `sleep` processes).
#   sh worker/test_dictate_install_mac_qa.sh
# Cases marked [fixed] failed in the first QA round and pass since the G2-S1 fix round.
set -u
if [ "$(uname -s)" != Darwin ]; then echo "dictate-install-mac QA: SKIPPED (macOS only)"; exit 0; fi
DIR=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$DIR/.." && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/dictate-install-mac-qa.XXXXXX"); T=$(cd "$T" && pwd -P)
PASS=0; FAIL=0
cleanup_all() {
  [ -f "$T/ps.lines" ] && while IFS= read -r l; do kill -KILL "${l%% *}" 2>/dev/null; done < "$T/ps.lines"
  rm -rf "$T"
}
trap cleanup_all EXIT
ok() { PASS=$((PASS + 1)); echo "ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL $1"; [ -n "${2:-}" ] && echo "     $2"; }
check() { if eval "$2"; then ok "$1"; else bad "$1" "${3:-}"; fi; }
has() { grep -q -- "$2" "$1" 2>/dev/null; }
sget() { printf '%s' "$1" | python3 -I -c 'import json,sys; d=json.load(sys.stdin); print(json.dumps(eval(sys.argv[1], {"d": d}), sort_keys=True, ensure_ascii=False))' "$2" 2>/dev/null; }
jget() { python3 -I -c 'import json,sys; d=json.load(open(sys.argv[1])); print(json.dumps(eval(sys.argv[2], {"d": d}), sort_keys=True, ensure_ascii=False))' "$1" "$2" 2>/dev/null; }

mkdir -p "$T/bin" "$T/src" "$T/Apps" "$T/clt/usr/bin"
cp "$ROOT/dictate/mac/dictate.conf.example" "$T/src/dictate.conf.example"
echo aaaa1111 > "$T/hash"; : > "$T/calls"
cat > "$T/src/build.sh" <<'EOF'
#!/bin/bash
if [ "${1:-}" = --print-hash ]; then echo "hash" >> "$FAKE_T/calls"; cat "$FAKE_T/hash"; exit 0; fi
if [ "${1:-}" = --print-sign-id ]; then echo 0123456789abcdef0123456789abcdef01234567; exit 0; fi
echo "build" >> "$FAKE_T/calls"
EOF
cat > "$T/src/install.sh" <<'EOF'
#!/bin/bash
echo "install" >> "$FAKE_T/calls"
app="$DICTATE_APPS_DIR/Whisper Dictate.app"
rm -rf "$app"; mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
printf '#!/bin/sh\nexit 0\n' > "$app/Contents/MacOS/WhisperDictate"; chmod +x "$app/Contents/MacOS/WhisperDictate"
plutil -create xml1 "$app/Contents/Info.plist"
plutil -insert CFBundleIdentifier -string local.whisper-asr.dictate "$app/Contents/Info.plist"
plutil -insert CFBundleShortVersionString -string 0.1.0 "$app/Contents/Info.plist"
plutil -insert CFBundleVersion -string 1 "$app/Contents/Info.plist"
cat "$FAKE_T/hash" > "$app/Contents/Resources/source-hash"
EOF
for t in launchctl open; do printf '#!/bin/sh\necho "%s $*" >> "$FAKE_T/calls"\n' "$t" > "$T/bin/$t"; done
cat > "$T/bin/ps" <<'EOF'
#!/bin/sh
[ -f "$FAKE_T/ps.lines" ] || exit 0
while IFS= read -r l; do kill -0 "${l%% *}" 2>/dev/null && printf ' %s\n' "$l"; done < "$FAKE_T/ps.lines"
exit 0
EOF
cat > "$T/bin/pgrep" <<'EOF'
#!/bin/sh
# fake `pgrep -f REGEX` over the fake process list (the installer finds the app with one pgrep since the fix round)
[ "${1:-}" = -f ] || exit 2
[ -f "$FAKE_T/ps.lines" ] || exit 1
while IFS= read -r l; do p=${l%% *}; c=${l#* }; kill -0 "$p" 2>/dev/null || continue
  printf '%s\n' "$c" | grep -Eq -- "$2" && echo "$p"; done < "$FAKE_T/ps.lines" | grep . || exit 1
EOF
printf '#!/bin/sh\necho "  1) 0123456789ABCDEF0123456789ABCDEF01234567 \\"Whisper Dictate Local\\""\n' > "$T/bin/security"
printf '#!/bin/sh\necho "codesign $*" >> "$FAKE_T/sign.calls"\nexit 0\n' > "$T/bin/codesign"
printf '#!/bin/sh\n[ "${1:-}" = -p ] && echo "$FAKE_T/clt"\nexit 0\n' > "$T/bin/xcode-select"
printf '#!/bin/sh\necho swiftc >> "$FAKE_T/calls"\n' > "$T/clt/usr/bin/swiftc"
chmod +x "$T/src/"*.sh "$T/bin/"* "$T/clt/usr/bin/swiftc"

export FAKE_T="$T" HOME="$T/home"
export DICTATE_APPS_DIR="$T/Apps" DICTATE_MAC_SRC="$T/src" DICTATE_LAUNCHCTL="$T/bin/launchctl" \
  DICTATE_OPEN="$T/bin/open" DICTATE_PS="$T/bin/ps" DICTATE_PGREP="$T/bin/pgrep" \
  DICTATE_SECURITY="$T/bin/security" DICTATE_CODESIGN="$T/bin/codesign" DICTATE_SIGN_CHECK_SEC=2 DICTATE_XCODE_SELECT="$T/bin/xcode-select" DICTATE_UNAME_M=arm64 \
  DICTATE_START_WAIT_SEC=1 DICTATE_STOP_WAIT_SEC=1 DICTATE_PERMISSIONS_WAIT_SEC=1
unset XDG_CONFIG_HOME XDG_STATE_HOME DICTATE_SWIFTC HELPER_DICTATE_SH DICTATE_SHORTCUT_MODE DICTATE_CHORD_DICTATE \
  DICTATE_CHORD_TRANSLATE DICTATE_AUTOSTART DICTATE_REMOVE_SETTINGS DICTATE_APP_URL DICTATE_SETTINGS_PANE 2>/dev/null
INST="$DIR/dictate-install-mac.sh"
ST="$HOME/.local/state/whisper-asr"; SC="$ST/shortcuts.json"; CONF="$HOME/.config/whisper-asr/dictate.conf"
APP="$T/Apps/Whisper Dictate.app"; EXE="$APP/Contents/MacOS/WhisperDictate"
AGENT="$HOME/Library/LaunchAgents/local.whisper-asr.dictate.plist"
status() { sh "$INST" status 2>/dev/null; }
ienv() { env "$@" > "$T/out" 2>&1; }
mkdir -p "$HOME"
echo "dictate-install-mac.sh — QA"

# --- status is read-only: no command with side effects, no file created -------------------------------------
: > "$T/calls"; touch "$T/mark"; sleep 1
s=$(status)
check "status (nothing installed): runs no build/install/open/launchctl/swiftc and creates no file under HOME" \
  '[ ! -s "$T/calls" ] && [ -z "$(find "$HOME" -newer "$T/mark" 2>/dev/null)" ]' "$(cat "$T/calls") $(find "$HOME" -newer "$T/mark")"
sh "$T/src/install.sh"; : > "$T/calls"; mkdir -p "$ST"
printf '%s\n' '{"chords":{"dictate":"Ctrl+Alt+D","translate":"Ctrl+Alt+T"},"hold_available":true,"mode":"toggle","requested":"toggle","written_at":1}' > "$SC"
sleep 1; touch "$T/mark"; sleep 1
s=$(status)
check "status (installed): no side effects either (not even build.sh --print-hash)" \
  '[ ! -s "$T/calls" ] && [ -z "$(find "$HOME" "$T/Apps" -newer "$T/mark" 2>/dev/null)" ]' "$(cat "$T/calls")"

# --- status publishes what the app really registers (Chord.parse accepts more keys than the console grammar) ---
for c in "Ctrl+Alt+Space" "Ctrl+Shift+Space" "Ctrl+Alt+Left" "Ctrl+Meta+Enter"; do
  printf '{"chords":{"dictate":"%s","translate":"Ctrl+Alt+T"},"hold_available":true,"mode":"toggle","requested":"toggle","written_at":1}\n' "$c" > "$SC"
  got=$(sget "$(status)" 'd["shortcuts"]["dictate"]')
  check "[fixed] status: an app-written $c (Chord.parse accepts it, the app registers it) is published as is, not as the default" \
    '[ "$got" = "\"$c\"" ]' "published $got"
done

# single-keys.json `files`: what the Mac listens for (the translate single key equal to dictate falls back to ⌃⌥T)
n=$(python3 -I -c 'import json,sys; print(len(json.load(open(sys.argv[1]))["files"]))' "$ROOT/dictate/testdata/single-keys.json")
i=0
while [ "$i" -lt "$n" ]; do
  python3 -I -c 'import json,sys; c=json.load(open(sys.argv[1]))["files"][int(sys.argv[2])]; open(sys.argv[3],"w").write(json.dumps({"mode":"toggle","requested":"toggle","hold_available":True,"written_at":1,"chords":c["chords"]}))' \
    "$ROOT/dictate/testdata/single-keys.json" "$i" "$SC"
  want=$(python3 -I -c '
import json,sys
c=json.load(open(sys.argv[1]))["files"][int(sys.argv[2])]["mac"]
disp={"Right ⌘":"RightMeta","Fn 🌐":"Fn","Right ⌥":"RightAlt","⌃⌥D":"Ctrl+Alt+D","⌃⌥T":"Ctrl+Alt+T"}
print(json.dumps({"dictate":disp[c["dictate"]],"translate":disp[c["translate"]],"edit":"Ctrl+Alt+E","assistant":"Ctrl+Alt+A"},sort_keys=True,ensure_ascii=False))   # edit / assistant: the defaults (these files set neither)' "$ROOT/dictate/testdata/single-keys.json" "$i")
  got=$(sget "$(status)" 'd["shortcuts"]')
  tag=""; [ "$i" = 2 ] && tag="[fixed] "
  check "${tag}single-keys.json files[$i]: status publishes what the Mac app listens for" '[ "$got" = "$want" ]' "want $want got $got"
  i=$((i + 1))
done

# --- shortcuts.json vectors 5 and 6 (broken / not an object) and foreign values kept byte-for-meaning ----------
for i in 5 6; do
  python3 -I -c 'import json,sys; c=json.load(open(sys.argv[1]))["cases"][int(sys.argv[2])]; open(sys.argv[3],"w").write(c["before_text"] if "before_text" in c else json.dumps(c["before"]))' \
    "$ROOT/dictate/testdata/shortcuts.json" "$i" "$SC"
  ienv DICTATE_CHORD_DICTATE="Ctrl+Alt+D" DICTATE_CHORD_TRANSLATE="Ctrl+Alt+T" DICTATE_SHORTCUT_MODE=toggle sh "$INST" step set_shortcuts shortcuts
  kept=$(python3 -I -c 'import json,sys; f=json.load(open(sys.argv[1])); v=f["cases"][int(sys.argv[2])]; d=json.load(open(sys.argv[3])); print({k: x for k, x in d.items() if k not in f["owned"]} == v["kept"] and d["mode"] == "toggle")' \
    "$ROOT/dictate/testdata/shortcuts.json" "$i" "$SC" 2>&1)
  check "shared vector $i: kept == \`kept\` after a write" '[ "$kept" = True ]' "$kept $(cat "$SC")"
done
printf '%s\n' '{"chords":{"dictate":"Ctrl+Alt+D","translate":"Ctrl+Alt+T","x":[1,{"y":"é"}]},"mode":"hold","requested":"hold","hold_available":true,"written_at":1,"note":"café ✓ 日本 \"q\" \\\\ %s %%","nested":{"a":[true,false,null,1.5,-2]}}' > "$SC"
ienv DICTATE_CHORD_DICTATE="RightAlt" DICTATE_CHORD_TRANSLATE="Ctrl+Alt+T" sh "$INST" step set_shortcuts shortcuts
check "merge: unicode, quotes, backslashes, % and nested foreign values survive exactly" \
  '[ "$(jget "$SC" "[d[\"note\"], d[\"nested\"], d[\"chords\"][\"x\"], d[\"chords\"][\"dictate\"], d[\"mode\"]]")" = "[\"café ✓ 日本 \\\"q\\\" \\\\\\\\ %s %%\", {\"a\": [true, false, null, 1.5, -2]}, [1, {\"y\": \"é\"}], \"RightAlt\", \"hold\"]" ]' \
  "$(cat "$T/out") $(cat "$SC")"
printf '%s\n' '{"mode":"hold"}' > "$SC"
ienv sh "$INST" step enable shortcuts
check "merge: Enable over a file with a mode but no chords keeps hold and fills the defaults" \
  '[ "$(jget "$SC" "[d[\"mode\"], d[\"chords\"]]")" = "[\"hold\", {\"dictate\": \"Ctrl+Alt+D\", \"translate\": \"Ctrl+Alt+T\"}]" ]' "$(cat "$SC")"
printf '%s\n' '{"chords":{"dictate":"Ctrl+Alt+D","translate":"Ctrl+Alt+T"},"hold_available":true,"mode":"toggle","requested":"toggle","written_at":1}' > "$SC"
chmod 644 "$SC"
ienv sh "$INST" step enable shortcuts
check "merge: an unchanged file is left alone (its mode too — note: 0644 stays 0644)" '[ "$(stat -f %Lp "$SC")" = 644 ] && has "$T/out" "shortcuts kept"'
chmod 600 "$SC"
# --- Launch at login: plist XML escaping, gate vs the app's ShellConf ---------------------------------------
H2="$T/h&<x>'q"; mkdir -p "$H2"
ienv HOME="$H2" DICTATE_AUTOSTART=1 sh "$INST" step set_autostart autostart
A2="$H2/Library/LaunchAgents/local.whisper-asr.dictate.plist"
check "agent: a HOME with & < > ' is escaped: valid plist, the conf path round-trips" \
  'plutil -lint "$A2" >/dev/null && [ "$(plutil -extract ProgramArguments.4 raw -o - "$A2")" = "$H2/.config/whisper-asr/dictate.conf" ]' "$(cat "$T/out")"
check "agent: written, never bootstrapped/loaded" '! has "$T/calls" "launchctl bootstrap" && ! has "$T/calls" "launchctl load"'
gate=$(plutil -extract ProgramArguments.2 raw -o - "$A2" | sed "s|/usr/bin/open|$T/bin/open|")
run_gate() { : > "$T/calls"; /bin/sh -c "$gate" whisper-dictate-login "$1"; }
printf 'LAUNCH_AT_LOGIN=off   # set by hand\n' > "$T/g.conf"; run_gate "$T/g.conf"
check "[fixed] login gate: LAUNCH_AT_LOGIN=off with a trailing comment (the app reads off) does not open the app" '[ ! -s "$T/calls" ]' "$(cat "$T/calls")"
printf 'export LAUNCH_AT_LOGIN=off\n' > "$T/g.conf"; run_gate "$T/g.conf"
check "[fixed] login gate: export LAUNCH_AT_LOGIN=off (the app's ShellConf accepts export) does not open the app" '[ ! -s "$T/calls" ]' "$(cat "$T/calls")"
mkdir -p "${CONF%/*}"; printf 'LAUNCH_AT_LOGIN=off # by hand\n' > "$CONF"
check "[fixed] status: launch_at_login false for LAUNCH_AT_LOGIN=off # comment" '[ "$(sget "$(status)" "d[\"launch_at_login\"]")" = false ]'
printf 'LAUNCH_AT_LOGIN=on\n' > "$CONF"

# --- process handling: only the exact executable; set_autostart never stops/starts the app ------------------
sleep 300 </dev/null >/dev/null 2>&1 & p1=$!
sleep 300 </dev/null >/dev/null 2>&1 & p2=$!
sleep 300 </dev/null >/dev/null 2>&1 & p3=$!
printf '%s %s\n%s %s.bak\n%s %s\n' "$p1" "$EXE" "$p2" "$EXE" "$p3" "/usr/bin/vim $EXE" > "$T/ps.lines"
: > "$T/calls"
ienv DICTATE_AUTOSTART=0 sh "$INST" step set_autostart autostart
ienv DICTATE_AUTOSTART=1 sh "$INST" step set_autostart autostart
check "set_autostart on/off never stops or opens the running app" 'kill -0 "$p1" && ! has "$T/calls" "^open"'
ienv sh "$INST" step set_shortcuts shortcuts 2>/dev/null; ienv DICTATE_SHORTCUT_MODE=hold sh "$INST" step set_shortcuts shortcuts
check "set_shortcuts never stops or opens the running app" 'kill -0 "$p1" && ! has "$T/calls" "^open"'
ienv sh "$INST" step enable start
check "enable/start with the app running: no second open" 'has "$T/out" "already running (pid $p1)" && ! has "$T/calls" "^open"'
ienv sh "$INST" step turn_off stop
check "stop: kills only the exact executable (not $EXE.bak, not an editor that mentions it)" \
  '! kill -0 "$p1" 2>/dev/null && kill -0 "$p2" && kill -0 "$p3"' "$(cat "$T/out")"
kill "$p2" "$p3" 2>/dev/null

# --- rebuild only when the hash differs, upgrade never quits -------------------------------------------------
: > "$T/calls"; ienv sh "$INST" step enable build; ienv sh "$INST" step enable app
check "same hash: no build, no install" '! has "$T/calls" "^build$" && ! has "$T/calls" "^install$"' "$(cat "$T/calls")"
rm -f "$APP/Contents/Resources/source-hash"; : > "$T/calls"
ienv sh "$INST" step enable build
check "installed app without a source-hash stamp: rebuilt (cannot prove it is current)" 'has "$T/calls" "^build$"'
sh "$T/src/install.sh"; echo "" > "$T/hash"; : > "$T/calls"
ienv sh "$INST" step enable build
check "empty checkout hash never counts as current" 'has "$T/calls" "^build$"'
echo aaaa1111 > "$T/hash"

# --- open_settings: a stale permissions.json (app not running) is not trusted -------------------------------
printf '{"pid": 999999, "microphone": "denied", "accessibility": "denied"}\n' > "$ST/permissions.json"; : > "$T/calls"
ienv sh "$INST" step open_settings open
check "open_settings: no pane, app not running -> Privacy & Security itself (stale report ignored)" \
  'has "$T/calls" "^open x-apple.systempreferences:com.apple.preference.security$"' "$(cat "$T/calls")"

# --- uninstall settings removal stays inside whisper-asr ---------------------------------------------------
mkdir -p "$HOME/.local/state/other-app"; echo keep > "$HOME/.local/state/other-app/f"
echo keep > "$HOME/.config/whisper-asr/other.conf"
ienv DICTATE_REMOVE_SETTINGS=1 sh "$INST" step uninstall settings
check "uninstall remove_settings: only dictate.conf + the whisper-asr state dir go" \
  '[ ! -e "$CONF" ] && [ ! -e "$ST" ] && [ -f "$HOME/.local/state/other-app/f" ] && [ -f "$HOME/.config/whisper-asr/other.conf" ]'

check "swiftc never ran" '! has "$T/calls" "^swiftc$"'
echo "dictate-install-mac QA: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
