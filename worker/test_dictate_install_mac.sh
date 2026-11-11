#!/bin/sh
# Tests for worker/dictate-install-mac.sh (P8 G2-S1), directly and through the real worker/host-helper.sh with its
# Darwin switch. macOS only (it uses the real plutil and osascript — pure computation, no Apple events); everything
# else is stubbed in a scratch dir: HOME (so ~/Library/LaunchAgents and ~/.local/state are scratch), the apps dir,
# the dictate/mac checkout (build.sh / install.sh are recorders), launchctl, open, ps and xcode-select. A test never
# touches ~/Applications, ~/Library/LaunchAgents, launchd or the owner's running Whisper Dictate: the fake ps only
# lists the fake app's own `sleep` processes, so a stop can never reach a real process.
#   sh worker/test_dictate_install_mac.sh      (make helper-test on a Mac)
set -u
if [ "$(uname -s)" != Darwin ]; then echo "dictate-install-mac: SKIPPED (macOS only: plutil/osascript)"; exit 0; fi
DIR=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$DIR/.." && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/dictate-install-mac.XXXXXX")
T=$(cd "$T" && pwd -P)
PASS=0; FAIL=0
REAL_AGENT="$HOME/Library/LaunchAgents/local.whisper-asr.dictate.plist"
REAL_HELPER_AGENT="$HOME/Library/LaunchAgents/local.whisper-asr.helper.plist"
REAL_APP="$HOME/Applications/Whisper Dictate.app"
REAL_AGENT_BEFORE=$(ls -l "$REAL_AGENT" 2>/dev/null || echo absent)
REAL_HELPER_AGENT_BEFORE=$(ls -l "$REAL_HELPER_AGENT" 2>/dev/null || echo absent)
REAL_APP_BEFORE=$(ls -ld "$REAL_APP" "$REAL_APP/Contents/Resources/source-hash" 2>/dev/null || echo absent)

kill_fakes() {
  [ -f "$T/ps.lines" ] || return 0
  while IFS= read -r l; do kill -KILL "${l%% *}" 2>/dev/null; done < "$T/ps.lines"
  return 0
}
cleanup_all() {
  [ -f "$T/repo/run/helper.pid" ] && kill "$(cat "$T/repo/run/helper.pid")" 2>/dev/null
  kill_fakes; sleep 0.2; rm -rf "$T"
}
trap cleanup_all EXIT

ok() { PASS=$((PASS + 1)); echo "ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL $1"; [ -n "${2:-}" ] && echo "     $2"; }
check() { if eval "$2"; then ok "$1"; else bad "$1" "${3:-}"; fi; }   # test code only: fixed expressions
has() { grep -q -- "$2" "$1" 2>/dev/null; }
wait_for() {  # seconds command...
  n=$(( $1 * 10 )); shift
  while [ "$n" -gt 0 ]; do "$@" && return 0; sleep 0.1; n=$((n - 1)); done; return 1
}
# JSON in the tests: JavaScript for Automation (ships with macOS) instead of the host's python3 (a Command Line Tools
# shim). `dumps` prints like Python's json.dumps(sort_keys=True, ensure_ascii=False), so the expectations read alike.
JSLIB='ObjC.import("Foundation");
function readText(p) { var s = $.NSString.stringWithContentsOfFileEncodingError(p, $.NSUTF8StringEncoding, null); return s.isNil() ? null : ObjC.unwrap(s); }
function readJSON(p) { return JSON.parse(readText(p)); }
function writeText(p, t) { $(t).writeToFileAtomicallyEncodingError(p, true, $.NSUTF8StringEncoding, null); }
function dumps(v) {
  if (v === null || v === undefined) return "null";
  if (Array.isArray(v)) return "[" + v.map(dumps).join(", ") + "]";
  if (typeof v === "object") return "{" + Object.keys(v).sort().map(function (k) { return JSON.stringify(k) + ": " + dumps(v[k]); }).join(", ") + "}";
  return JSON.stringify(v);
}'
js() { _code=$1; shift; /usr/bin/osascript -l JavaScript -e "$JSLIB
function run(argv) { $_code }" "$@" 2>/dev/null; }
jget() { js 'return dumps(new Function("d", "return (" + argv[1] + ");")(readJSON(argv[0])));' "$1" "$2"; }   # file js-expression-over-d
sget() { printf '%s' "$1" > "$T/sget.json"; jget "$T/sget.json" "$2"; }               # json-text js-expression

# --- scratch checkout, stubs --------------------------------------------------------------------------
mkdir -p "$T/repo/worker" "$T/bin" "$T/src" "$T/home" "$T/Apps" "$T/clt/usr/bin"
cp "$DIR/host-helper.sh" "$DIR/dictate-install-mac.sh" "$T/repo/worker/"
printf '#!/bin/sh\nexit 0\n' > "$T/repo/worker/stub-setup.sh"
cp "$ROOT/dictate/mac/dictate.conf.example" "$T/src/dictate.conf.example"
echo aaaa1111 > "$T/hash"; echo 202610300001 > "$T/buildno"; : > "$T/calls"
echo 0123456789abcdef0123456789abcdef01234567 > "$T/signid"

cat > "$T/src/build.sh" <<'EOF'
#!/bin/bash
# stub of dictate/mac/build.sh: --print-hash = the scratch hash; a build is recorded (fails on demand)
if [ "${1:-}" = --print-hash ]; then cat "$FAKE_T/hash"; exit 0; fi
if [ "${1:-}" = --print-sign-id ]; then
  echo "print-sign-id" >> "$FAKE_T/calls"
  [ "${DICTATE_SIGN_ID:-}" = - ] && { echo -; exit 0; }          # as the real build.sh: "-" forces ad-hoc
  [ -f "$FAKE_T/signid.fail" ] && { echo "build: no codesigning identity named \"X\" in the keychain (DICTATE_SIGN_ID)" >&2; exit 1; }
  echo "build: WARNING 2 identities are named \"Whisper Dictate Local\" (…); using $(cat "$FAKE_T/signid")" >&2
  cat "$FAKE_T/signid"; exit 0
fi
echo "build" >> "$FAKE_T/calls"
echo "deadline=${DICTATE_SIGN_DEADLINE_SEC:-<unset>}" >> "$FAKE_T/calls"
echo "build: DictateCore (12 files, Swift 6)"
if [ -f "$FAKE_T/build.fail" ]; then echo "build: error: cannot find 'Chord' in scope"; exit 1; fi
echo "build: built $FAKE_T/src/build.noindex/app/Whisper Dictate.app"
EOF
cat > "$T/src/install.sh" <<'EOF'
#!/bin/bash
# stub of dictate/mac/install.sh: puts a minimal bundle (our bundle id, the scratch hash) into DICTATE_APPS_DIR
echo "install $DICTATE_APPS_DIR" >> "$FAKE_T/calls"
if [ -f "$FAKE_T/install.fail" ]; then echo "ERROR install: the copy in $DICTATE_APPS_DIR does not verify (codesign --verify --strict); not changed" >&2; exit 1; fi
app="$DICTATE_APPS_DIR/Whisper Dictate.app"
rm -rf "$app"; mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
printf '#!/bin/sh\nexit 0\n' > "$app/Contents/MacOS/WhisperDictate"; chmod +x "$app/Contents/MacOS/WhisperDictate"
plutil -create xml1 "$app/Contents/Info.plist"
plutil -insert CFBundleIdentifier -string "${FAKE_BUNDLE_ID:-local.whisper-asr.dictate}" "$app/Contents/Info.plist"
plutil -insert CFBundleShortVersionString -string 0.1.0 "$app/Contents/Info.plist"
plutil -insert CFBundleVersion -string "$(cat "$FAKE_T/buildno")" "$app/Contents/Info.plist"
cat "$FAKE_T/hash" > "$app/Contents/Resources/source-hash"
echo "install: installed $app (Whisper Dictate 0.1.0)"
if pgrep -f "/Whisper Dictate.app/Contents/MacOS/WhisperDictate" >/dev/null 2>&1; then
  echo "install: a Whisper Dictate is running; quit it (menu → Quit) and open the new one: open \"$app\""
fi
EOF
cat > "$T/bin/launchctl" <<'EOF'
#!/bin/sh
echo "$*" >> "$FAKE_T/launchctl.calls"
case "$1" in
  print) [ -f "$FAKE_T/agent.loaded" ] ;;
  bootout) rm -f "$FAKE_T/agent.loaded" ;;
esac
EOF
cat > "$T/bin/open" <<'EOF'
#!/bin/sh
# fake LaunchServices: records the call; opening the app starts a `sleep` that the fake ps lists as the app
echo "$*" >> "$FAKE_T/open.calls"
case "$1" in
  */"Whisper Dictate.app")
    [ -f "$FAKE_T/open.fail" ] && exit 1
    [ -f "$FAKE_T/open.noapp" ] && exit 0
    if [ -f "$FAKE_T/ps.lines" ]; then        # LaunchServices activates a running app, it never starts a second
      while IFS= read -r l; do kill -0 "${l%% *}" 2>/dev/null && exit 0; done < "$FAKE_T/ps.lines"
    fi
    if [ -f "$FAKE_T/app.ignores-term" ]; then
      sh -c 'trap "" TERM; while :; do sleep 1; done' </dev/null >/dev/null 2>&1 &
    else
      sleep 300 </dev/null >/dev/null 2>&1 &
    fi
    echo "$! $1/Contents/MacOS/WhisperDictate" >> "$FAKE_T/ps.lines" ;;
esac
exit 0
EOF
cat > "$T/bin/pgrep" <<'EOF'
#!/bin/sh
# fake `pgrep -f REGEX`: matched against the fake app's live processes and two decoys (a pid that is not running,
# and a command that merely mentions the path) — never the real process table
[ "${1:-}" = -f ] || { echo "fake pgrep: unexpected $*" >&2; exit 2; }
{ [ -f "$FAKE_T/ps.lines" ] && cat "$FAKE_T/ps.lines"; echo "999999 $FAKE_T/Apps/Whisper Dictate.app/Contents/MacOS/WhisperDictate"
  echo "1 grep $FAKE_T/Apps/Whisper Dictate.app/Contents/MacOS/WhisperDictate"; } | while IFS= read -r l; do
  p=${l%% *}; c=${l#* }
  [ "$p" = 1 ] || kill -0 "$p" 2>/dev/null || continue
  printf '%s\n' "$c" | grep -Eq -- "$2" && echo "$p"
done | grep . || exit 1
EOF
cat > "$T/bin/security" <<'EOF'
#!/bin/sh
# fake keychain: one "Whisper Dictate Local" codesigning identity (sample hash)
echo "  1) 0123456789ABCDEF0123456789ABCDEF01234567 \"Whisper Dictate Local\""
echo "     1 valid identities found"
EOF
cat > "$T/bin/codesign" <<'EOF'
#!/bin/sh
# fake codesign for the signing pre-check: hangs like an unanswered keychain dialog, fails, or signs
echo "codesign $*" >> "$FAKE_T/calls"
[ -f "$FAKE_T/sign.hang" ] && exec sleep 30
[ -f "$FAKE_T/sign.fail" ] && exit 1
exit 0
EOF
cat > "$T/bin/xcode-select" <<'EOF'
#!/bin/sh
if [ -f "$FAKE_T/no-clt" ]; then echo "xcode-select: error: unable to get active developer directory" >&2; exit 2; fi
[ "${1:-}" = -p ] && echo "$FAKE_T/clt"
exit 0
EOF
printf '#!/bin/sh\ntouch "$FAKE_T/swiftc.ran"\n' > "$T/clt/usr/bin/swiftc"
chmod +x "$T/src/build.sh" "$T/src/install.sh" "$T/bin/"* "$T/clt/usr/bin/swiftc"

export FAKE_T="$T" HOME="$T/home"
export DICTATE_APPS_DIR="$T/Apps" DICTATE_MAC_SRC="$T/src" DICTATE_LAUNCHCTL="$T/bin/launchctl" \
  DICTATE_OPEN="$T/bin/open" DICTATE_PGREP="$T/bin/pgrep" DICTATE_SECURITY="$T/bin/security" DICTATE_CODESIGN="$T/bin/codesign" DICTATE_SIGN_CHECK_SEC=1 DICTATE_XCODE_SELECT="$T/bin/xcode-select" DICTATE_UNAME_M=arm64 \
  DICTATE_START_WAIT_SEC=2 DICTATE_STOP_WAIT_SEC=1 DICTATE_PERMISSIONS_WAIT_SEC=1
unset XDG_CONFIG_HOME XDG_STATE_HOME DICTATE_SWIFTC HELPER_DICTATE_SH DICTATE_SHORTCUT_MODE DICTATE_CHORD_DICTATE \
  DICTATE_CHORD_TRANSLATE DICTATE_AUTOSTART DICTATE_REMOVE_SETTINGS DICTATE_APP_URL DICTATE_SETTINGS_PANE 2>/dev/null

INST="$T/repo/worker/dictate-install-mac.sh"
inst() { sh "$INST" "$@" > "$T/out" 2>&1; }
# `VAR=x inst …` would leave VAR set afterwards (POSIX sh keeps assignments made for a function call): env instead
ienv() { env "$@" > "$T/out" 2>&1; }
APP="$T/Apps/Whisper Dictate.app"
EXE="$APP/Contents/MacOS/WhisperDictate"
ST="$T/home/.local/state/whisper-asr"
SC="$ST/shortcuts.json"
CONF="$T/home/.config/whisper-asr/dictate.conf"
AGENT="$T/home/Library/LaunchAgents/local.whisper-asr.dictate.plist"
HELPER_AGENT="$T/home/Library/LaunchAgents/local.whisper-asr.helper.plist"
status() { sh "$INST" status 2>/dev/null; }
sfield() { sget "$(status)" "$1"; }
app_pid() {
  [ -f "$T/ps.lines" ] || return 1
  while IFS= read -r l; do p=${l%% *}; kill -0 "$p" 2>/dev/null && { echo "$p"; return 0; }; done < "$T/ps.lines"
  return 1
}
perms() {  # pid microphone accessibility [restart_needed]
  mkdir -p "$ST"
  printf '{"accessibility":"%s","at":1793307335.7,"microphone":"%s","pid":%s,"post_event":"granted","restart_needed":%s}\n' \
    "$3" "$2" "$1" "${4:-false}" > "$ST/permissions.json"
}

echo "dictate-install-mac.sh"
check "the installer is POSIX sh (sh -n)" 'sh -n "$INST"'

# --- status before anything -------------------------------------------------------------------------
s=$(status)
check "status is one JSON object" '[ "$(sget "$s" "Array.isArray(d) ? 0 : typeof d")" = "\"object\"" ]' "$s"
check "not installed: installed/running/autostart false, shortcuts null, no permissions" \
  '[ "$(sget "$s" "[d[\"installed\"], d[\"running\"], d[\"autostart\"], d[\"shortcuts\"], d[\"permissions\"], d[\"version\"]]")" = "[false, false, false, {\"assistant\": null, \"dictate\": null, \"edit\": null, \"translate\": null}, null, null]" ]' "$s"
check "status: the Mac shape (no KDE, hold always possible, chords owned by nobody yet)" \
  '[ "$(sget "$s" "[d[\"kde_ok\"], d[\"kde_settings\"], d[\"hold_available\"], d[\"chords_owned\"], d[\"shortcut_mode\"], d[\"listener\"][\"state\"]]")" = "[false, false, true, \"none\", \"toggle\", \"off\"]" ]' "$s"
check "status: the Command Line Tools are found, Launch at login defaults to on" \
  '[ "$(sget "$s" "[d[\"toolchain\"], d[\"launch_at_login\"]]")" = "[true, true]" ]' "$s"
touch "$T/no-clt"
check "status: no Command Line Tools -> toolchain false" '[ "$(sfield "d[\"toolchain\"]")" = false ]'
check "status never runs swiftc (its /usr/bin shim would open the install dialog)" '[ ! -e "$T/swiftc.ran" ]'

# --- enable, step by step ------------------------------------------------------------------------------
inst step enable toolchain; rc=$?
check "toolchain: missing tools fail the step and print the command, never run it" \
  '[ "$rc" = 1 ] && has "$T/out" "ERROR .*xcode-select --install in Terminal" && ! has "$T/calls" build' "$(cat "$T/out")"
inst step enable build; rc=$?
check "build: refuses without the tools too (build.sh never starts)" '[ "$rc" = 1 ] && ! has "$T/calls" "^build$"' "$(cat "$T/out")"
rm -f "$T/no-clt"
ienv DICTATE_UNAME_M=x86_64 sh "$INST" step enable toolchain; rc=$?
check "toolchain: an Intel Mac is refused with the reason" '[ "$rc" = 1 ] && has "$T/out" "Apple silicon only"' "$(cat "$T/out")"
inst step enable toolchain; rc=$?
check "toolchain: found" '[ "$rc" = 0 ] && has "$T/out" "Command Line Tools: $T/clt"' "$(cat "$T/out")"
inst step enable build; rc=$?
check "build: runs build.sh when nothing is installed" '[ "$rc" = 0 ] && has "$T/calls" "^build$" && has "$T/out" "build: built"' "$(cat "$T/out")"
touch "$T/build.fail"; : > "$T/calls"
inst step enable build; rc=$?
check "build: a failed build names its last line" \
  '[ "$rc" = 1 ] && has "$T/out" "ERROR Couldn.t build Whisper Dictate — build: error: cannot find .Chord. in scope"' "$(cat "$T/out")"
rm -f "$T/build.fail"
check "build: the signing pre-check signed a scratch copy with the identity build.sh --print-sign-id named" \
  'has "$T/calls" "^print-sign-id$" && has "$T/calls" "^codesign -s 0123456789abcdef0123456789abcdef01234567 --force "'
check "build: build.sh runs with a deadline on its own codesign phase (60 s)" 'has "$T/calls" "^deadline=60$"'
check "build: build.sh's duplicate-identity warning reaches the action log" 'has "$T/out" "WARNING 2 identities are named"' "$(cat "$T/out")"
mkdir -p "$T/tmp"; echo fedcba9876543210fedcba9876543210fedcba98 > "$T/signid"; : > "$T/calls"
ienv TMPDIR="$T/tmp" DICTATE_SIGN_DEADLINE_SEC=7 sh "$INST" step enable build
check "build: the pre-check follows whichever identity build.sh picks; an explicit deadline is passed on" \
  'has "$T/calls" "^codesign -s fedcba9876543210fedcba9876543210fedcba98 --force " && has "$T/calls" "^deadline=7$"' "$(cat "$T/calls")"
echo 0123456789abcdef0123456789abcdef01234567 > "$T/signid"
mkdir -p "$T/tmp"; touch "$T/sign.hang"; : > "$T/calls"
ienv TMPDIR="$T/tmp" sh "$INST" step enable build; rc=$?
check "build: an unanswered keychain dialog stops the step with the one-time fix (Always Allow, not Allow), build.sh never starts" \
  '[ "$rc" = 1 ] && has "$T/out" "ERROR Couldn.t build Whisper Dictate — signing needs a one-time approval (codesign waited 1s for the keychain): run make dictate once in Terminal and choose Always Allow (not Allow — Allow covers a single signature)" && ! has "$T/calls" "^build$"' "$(cat "$T/out")"
check "build: no temp file is left behind (scratch binary, build log)" '[ -z "$(ls -A "$T/tmp")" ]' "$(ls -A "$T/tmp")"
rm -f "$T/sign.hang"; touch "$T/sign.fail"
ienv TMPDIR="$T/tmp" sh "$INST" step enable build; rc=$?
check "build: a key codesign cannot use is the same clear stop" '[ "$rc" = 1 ] && has "$T/out" "codesign could not use the key" && ! has "$T/calls" "^build$"' "$(cat "$T/out")"
touch "$T/sign.hang"
ienv TMPDIR="$T/tmp" DICTATE_SIGN_ID=- sh "$INST" step enable build; rc=$?
check "build: ad-hoc (DICTATE_SIGN_ID=-) needs no key, so no pre-check" '[ "$rc" = 0 ] && has "$T/calls" "^build$"' "$(cat "$T/out")"
echo - > "$T/signid"; : > "$T/calls"
ienv TMPDIR="$T/tmp" sh "$INST" step enable build; rc=$?
check "build: build.sh would sign ad-hoc (no identity) -> no pre-check" \
  '[ "$rc" = 0 ] && ! has "$T/calls" "^codesign" && has "$T/calls" "^build$"' "$(cat "$T/out")"
echo 0123456789abcdef0123456789abcdef01234567 > "$T/signid"; touch "$T/signid.fail"; : > "$T/calls"
ienv TMPDIR="$T/tmp" sh "$INST" step enable build; rc=$?
check "build: --print-sign-id failing is left to build.sh (no pre-check; the build runs and says why)" \
  '! has "$T/calls" "^codesign" && has "$T/calls" "^build$"' "$(cat "$T/out")"
rm -f "$T/signid.fail"
check "build: temp files are gone after a build too" '[ -z "$(ls -A "$T/tmp")" ]' "$(ls -A "$T/tmp")"
rm -f "$T/sign.hang" "$T/sign.fail"
ienv DICTATE_APP_URL="http://192.168.1.50:9000" sh "$INST" step enable app; rc=$?
check "app: install.sh puts the app into the apps dir" '[ "$rc" = 0 ] && [ -x "$EXE" ] && has "$T/calls" "^install $T/Apps$"' "$(cat "$T/out")"
check "app: dictate.conf is seeded once, 0600, with the request's app address" \
  '[ -f "$CONF" ] && [ "$(stat -f %Lp "$CONF")" = 600 ] && has "$CONF" "^APP_URL=http://192.168.1.50:9000$" && has "$CONF" "^LAUNCH_AT_LOGIN=on$"'
echo "PASSWORD=owner-secret" >> "$CONF"
ienv DICTATE_APP_URL="http://127.0.0.2:9000" sh "$INST" step enable app
check "app: an existing dictate.conf is never rewritten" 'has "$CONF" "^PASSWORD=owner-secret$" && has "$CONF" "^APP_URL=http://192.168.1.50:9000$" && has "$T/out" "kept the existing"' "$(cat "$T/out")"
DICTATE_APP_URL='http://x;rm -rf /' sh "$INST" step enable app > "$T/out" 2>&1
check "app: an invalid app address from a request is ignored" 'has "$T/out" "ignoring an invalid app_url"'
s=$(status)
check "status: installed, version + build number from Info.plist, address from dictate.conf" \
  '[ "$(sget "$s" "[d[\"installed\"], d[\"version\"], d[\"build\"], d[\"app_url\"]]")" = "[true, \"0.1.0\", \"202610300001\", \"http://192.168.1.50:9000\"]" ]' "$s"
check "status: installed with no shortcuts.json yet publishes the Mac defaults" \
  '[ "$(sget "$s" "d[\"shortcuts\"]")" = "{\"assistant\": \"Ctrl+Alt+A\", \"dictate\": \"Ctrl+Alt+D\", \"edit\": \"Ctrl+Alt+E\", \"translate\": \"Ctrl+Alt+T\"}" ]' "$s"

: > "$T/calls"
inst step enable toolchain
check "toolchain: the installed app is current -> nothing to build, tools not needed" 'has "$T/out" "nothing to build"' "$(cat "$T/out")"
touch "$T/no-clt"
inst step enable build; rc=$?
check "build: skipped when the installed app's source hash is the checkout's (grants kept), even without tools" \
  '[ "$rc" = 0 ] && has "$T/out" "skipped" && ! has "$T/calls" "^build$"' "$(cat "$T/out")"
rm -f "$T/no-clt"
inst step enable app
check "app: current -> install.sh is not run again" '! has "$T/calls" "^install" && has "$T/out" "up to date"' "$(cat "$T/out")"

inst step enable shortcuts; rc=$?
check "shortcuts: no file -> the Mac defaults, toggle, 0600" \
  '[ "$rc" = 0 ] && [ "$(jget "$SC" "[d[\"mode\"], d[\"requested\"], d[\"chords\"], d[\"hold_available\"]]")" = "[\"toggle\", \"toggle\", {\"dictate\": \"Ctrl+Alt+D\", \"translate\": \"Ctrl+Alt+T\"}, true]" ] && [ "$(stat -f %Lp "$SC")" = 600 ]' \
  "$(cat "$T/out") $(cat "$SC" 2>/dev/null)"
check "the state folder is created 0700" '[ "$(stat -f %Lp "$ST")" = 700 ]' "$(stat -f %Lp "$ST")"
before=$(stat -f "%i %m" "$SC"); sleep 1
inst step enable shortcuts
check "shortcuts: an unchanged file is not rewritten (same inode and mtime)" '[ "$(stat -f "%i %m" "$SC")" = "$before" ] && has "$T/out" "shortcuts kept"' "$(cat "$T/out")"

inst step enable autostart; rc=$?
check "autostart: the LaunchAgent plist is written and valid" \
  '[ "$rc" = 0 ] && plutil -lint "$AGENT" >/dev/null && [ "$(plutil -extract Label raw -o - "$AGENT")" = local.whisper-asr.dictate ]' "$(cat "$T/out")"
check "autostart: RunAtLoad, Aqua sessions only" \
  '[ "$(plutil -extract RunAtLoad raw -o - "$AGENT")" = true ] && [ "$(plutil -extract LimitLoadToSessionType raw -o - "$AGENT")" = Aqua ]'
check "autostart: written, never bootstrapped (RunAtLoad would launch the app now)" '! has "$T/launchctl.calls" bootstrap'
check "autostart: the agent opens the app by bundle id through LaunchServices" \
  '[ "$(plutil -extract ProgramArguments.0 raw -o - "$AGENT")" = /bin/sh ] && plutil -extract ProgramArguments.2 raw -o - "$AGENT" | grep -q "exec /usr/bin/open -b local.whisper-asr.dictate$" && [ "$(plutil -extract ProgramArguments.4 raw -o - "$AGENT")" = "$CONF" ]'
check "status: autostart true" '[ "$(sfield "d[\"autostart\"]")" = true ]'

# The login gate: the app's own Launch at login switch (LAUNCH_AT_LOGIN) still wins. Run the agent's real
# arguments with only /usr/bin/open swapped for a recorder.
gate=$(plutil -extract ProgramArguments.2 raw -o - "$AGENT" | sed "s|/usr/bin/open|$T/bin/open|")
run_gate() { : > "$T/open.calls"; /bin/sh -c "$gate" whisper-dictate-login "$1"; }
printf 'APP_URL=x\nLAUNCH_AT_LOGIN=on\n' > "$T/gate.conf"; run_gate "$T/gate.conf"
check "login gate: LAUNCH_AT_LOGIN=on opens the app" 'has "$T/open.calls" "^-b local.whisper-asr.dictate$"'
for v in off OFF '"off"' "'no'" ' false ' 0 disabled; do
  printf 'LAUNCH_AT_LOGIN=on\nLAUNCH_AT_LOGIN=%s\n' "$v" > "$T/gate.conf"; run_gate "$T/gate.conf"
  check "login gate: LAUNCH_AT_LOGIN=$v (last line wins) does not open the app" '[ ! -s "$T/open.calls" ]'
done
run_gate "$T/missing.conf"
check "login gate: no dictate.conf -> opens (the default is on)" 'has "$T/open.calls" "^-b local.whisper-asr.dictate$"'
printf '# LAUNCH_AT_LOGIN=off\n' > "$T/gate.conf"; run_gate "$T/gate.conf"
check "login gate: a comment is not a setting" 'has "$T/open.calls" "^-b local.whisper-asr.dictate$"'
for line in 'LAUNCH_AT_LOGIN=off # by hand' 'export LAUNCH_AT_LOGIN=off' "LAUNCH_AT_LOGIN='off'	# tab comment" '  export   LAUNCH_AT_LOGIN="OFF"'; do
  printf '%s\n' "$line" > "$T/gate.conf"; run_gate "$T/gate.conf"
  check "login gate (ShellConf): [$line] does not open the app" '[ ! -s "$T/open.calls" ]'
done
for line in 'LAUNCH_AT_LOGIN = off' 'XLAUNCH_AT_LOGIN=off' 'LAUNCH_AT_LOGIN=on#off'; do
  printf '%s\n' "$line" > "$T/gate.conf"; run_gate "$T/gate.conf"
  check "login gate (ShellConf): [$line] is not an off switch, opens" 'has "$T/open.calls" "^-b local.whisper-asr.dictate$"'
done
: > "$T/open.calls"

inst step enable start; rc=$?
p=$(app_pid)
check "start: opens the installed app through LaunchServices (by path) and waits for it" \
  '[ "$rc" = 0 ] && [ -n "$p" ] && has "$T/open.calls" "^$APP$" && has "$T/out" "started (pid $p)"' "$(cat "$T/out")"
check "status: running, the app owns the chords" '[ "$(sfield "[d[\"running\"], d[\"chords_owned\"]]")" = "[true, \"app\"]" ]'
inst step enable start
check "start: an app that already runs is not opened again" '[ "$(grep -c "Whisper Dictate.app$" "$T/open.calls")" = 1 ] && has "$T/out" "already running (pid $p)"' "$(cat "$T/out")"

inst step enable permission; rc=$?
check "permission: the app has not reported yet -> unknown, never a failure, never a probe" '[ "$rc" = 0 ] && has "$T/out" "unknown (the app hasn.t reported them yet)"' "$(cat "$T/out")"
perms 4242 granted granted
inst step enable permission
check "permission: a report from another pid (an earlier run) is not trusted" 'has "$T/out" "unknown"' "$(cat "$T/out")"
check "status: permissions null while the report is from another pid" '[ "$(sfield "d[\"permissions\"]")" = null ]'
perms "$p" granted denied
inst step enable permission
check "permission: the running app's report is shown, Accessibility missing explained" \
  'has "$T/out" "Microphone: granted · Accessibility: denied" && has "$T/out" "Privacy & Security → Accessibility"' "$(cat "$T/out")"
check "status: permissions from the running app" \
  '[ "$(sfield "d[\"permissions\"]")" = "{\"accessibility\": \"denied\", \"input_monitoring\": \"unknown\", \"microphone\": \"granted\", \"restart_needed\": false}" ]'
perms "$p" not_determined BANG true
check "status: odd permission words are reported as unknown; restart_needed passes" \
  '[ "$(sfield "d[\"permissions\"]")" = "{\"accessibility\": \"unknown\", \"input_monitoring\": \"unknown\", \"microphone\": \"not_determined\", \"restart_needed\": true}" ]'
printf '{"accessibility":"granted","input_monitoring":"denied","microphone":"granted","pid":%s,"restart_needed":false}\n' "$p" > "$ST/permissions.json"
check "status: input_monitoring from the running app (written once the app adds it)" \
  '[ "$(sfield "d[\"permissions\"][\"input_monitoring\"]")" = "\"denied\"" ]'
inst step enable permission
check "permission: denied Input Monitoring is explained" 'has "$T/out" "Input Monitoring isn.t allowed"' "$(cat "$T/out")"
printf '{"accessibility":"granted","input_monitoring":"BANG","microphone":"granted","pid":%s,"restart_needed":false}\n' "$p" > "$ST/permissions.json"
check "status: an odd input_monitoring word is unknown" '[ "$(sfield "d[\"permissions\"][\"input_monitoring\"]")" = "\"unknown\"" ]'

# --- an upgrade while the app runs: installed, never quit ---------------------------------------------
echo bbbb2222 > "$T/hash"; echo 202610300002 > "$T/buildno"; : > "$T/calls"
inst step enable build
inst step enable app; rc=$?
check "upgrade: a new source hash rebuilds and reinstalls" '[ "$rc" = 0 ] && has "$T/calls" "^build$" && has "$T/calls" "^install" && [ "$(cat "$APP/Contents/Resources/source-hash")" = bbbb2222 ]' "$(cat "$T/out")"
check "upgrade: the running app is left running, with a note to restart it" 'kill -0 "$p" 2>/dev/null && has "$T/out" "running the previous version (pid $p)"' "$(cat "$T/out")"
touch "$T/install.fail"; echo cccc3333 > "$T/hash"
inst step enable app; rc=$?
check "app: an install.sh failure fails the step with its reason" \
  '[ "$rc" = 1 ] && has "$T/out" "ERROR Couldn.t install Whisper Dictate — the copy in .* does not verify"' "$(cat "$T/out")"
rm -f "$T/install.fail"; echo bbbb2222 > "$T/hash"

# --- shortcuts.json: merge, never replace -----------------------------------------------------------
printf '%s\n' '{"chords":{"dictate":"RightMeta","translate":"Ctrl+Alt+T","note":"kept"},"hold_available":true,"mode":"hold","requested":"hold","single_key":{"dictate":"RightMeta"},"writer":"mac-app","version":2,"x":null,"written_at":1}' > "$SC"
chmod 600 "$SC"
inst step enable shortcuts
check "merge: Enable with no pair keeps the app's single key, mode and every other key (file untouched)" \
  'has "$T/out" "shortcuts kept" && [ "$(jget "$SC" "[d[\"chords\"], d[\"mode\"], d[\"writer\"], d[\"x\"]]")" = "[{\"dictate\": \"RightMeta\", \"note\": \"kept\", \"translate\": \"Ctrl+Alt+T\"}, \"hold\", \"mac-app\", null]" ]' \
  "$(cat "$T/out") $(cat "$SC")"
ienv DICTATE_SHORTCUT_MODE=toggle sh "$INST" step set_shortcuts shortcuts
check "merge: a mode-only change keeps the chords (single key too) and the foreign keys" \
  '[ "$(jget "$SC" "[d[\"mode\"], d[\"requested\"], d[\"chords\"][\"dictate\"], d[\"single_key\"], d[\"version\"], d[\"x\"], d[\"chords\"][\"note\"]]")" = "[\"toggle\", \"toggle\", \"RightMeta\", {\"dictate\": \"RightMeta\"}, 2, null, \"kept\"]" ]' \
  "$(cat "$SC")"
ienv DICTATE_CHORD_DICTATE="ctrl+alt+k" DICTATE_CHORD_TRANSLATE="fn" sh "$INST" step set_shortcuts shortcuts; rc=$?
check "merge: an explicit pair is stored in the Mac app's spelling, mode and foreign keys kept" \
  '[ "$rc" = 0 ] && [ "$(jget "$SC" "[d[\"chords\"][\"dictate\"], d[\"chords\"][\"translate\"], d[\"mode\"], d[\"writer\"]]")" = "[\"ctrl+alt+K\", \"Fn\", \"toggle\", \"mac-app\"]" ]' \
  "$(cat "$T/out") $(cat "$SC")"
check "merge: the file is one line, keys sorted (like the app writes it), 0600" \
  '[ "$(wc -l < "$SC" | tr -d " ")" = 1 ] && [ "$(stat -f %Lp "$SC")" = 600 ] && head -c 10 "$SC" | grep -q "^{\"chords\""'
s=$(status)
check "status: the stored chords (in the app's spelling) and the mode are published" \
  '[ "$(sget "$s" "[d[\"shortcuts\"], d[\"shortcut_mode\"]]")" = "[{\"assistant\": \"Ctrl+Alt+A\", \"dictate\": \"Ctrl+Alt+K\", \"edit\": \"Ctrl+Alt+E\", \"translate\": \"Fn\"}, \"toggle\"]" ]' "$s"

# shared vectors (dictate/testdata/shortcuts.json): every writer keeps the keys it does not own
n=$(js 'return readJSON(argv[0]).cases.length;' "$ROOT/dictate/testdata/shortcuts.json")
i=0
while [ "$i" -lt "$n" ]; do
  js 'var c = readJSON(argv[0]).cases[Number(argv[1])]; writeText(argv[2], c.hasOwnProperty("before_text") ? c.before_text : JSON.stringify(c.before)); return "";' \
    "$ROOT/dictate/testdata/shortcuts.json" "$i" "$SC" >/dev/null
  ienv DICTATE_CHORD_DICTATE="Ctrl+Alt+D" DICTATE_CHORD_TRANSLATE="Ctrl+Alt+T" DICTATE_SHORTCUT_MODE=toggle sh "$INST" step set_shortcuts shortcuts
  kept=$(js 'var f = readJSON(argv[0]), v = f.cases[Number(argv[1])], d = readJSON(argv[2]), x = {};
    Object.keys(d).forEach(function (k) { if (f.owned.indexOf(k) < 0) x[k] = d[k]; });
    return (dumps(x) === dumps(v.kept) && d.mode === "toggle" && d.chords.dictate === "Ctrl+Alt+D") ? "True" : "False";' \
    "$ROOT/dictate/testdata/shortcuts.json" "$i" "$SC")
  check "shared vector $i: the extra keys after a write are exactly \`kept\`" '[ "$kept" = True ]' "$kept $(cat "$SC")"
  i=$((i + 1))
done
printf '{"mode": "hold", "chords": {' > "$SC"
inst step enable shortcuts
check "merge: a broken file is said and written again from the defaults" \
  'has "$T/out" "was not valid JSON" && [ "$(jget "$SC" "[d[\"chords\"], d[\"mode\"]]")" = "[{\"dictate\": \"Ctrl+Alt+D\", \"translate\": \"Ctrl+Alt+T\"}, \"toggle\"]" ]' "$(cat "$T/out")"

# single keys (dictate/testdata/single-keys.json `spellings`): stored in their storage spelling
for sp in "Right Meta" LeftMeta RightCtrl; do
  ienv DICTATE_CHORD_DICTATE="$sp" DICTATE_CHORD_TRANSLATE="Ctrl+Alt+T" sh "$INST" step set_shortcuts shortcuts; rc=$?
  check "\"$sp\" is not a single key (single-keys.json spellings) and is refused" '[ "$rc" = 1 ] && has "$T/out" "invalid shortcut"' "$(cat "$T/out")"
done
for sp in RightMeta " rightmeta " RIGHTALT fn; do
  ienv DICTATE_CHORD_DICTATE="$sp" DICTATE_CHORD_TRANSLATE="Ctrl+Alt+T" sh "$INST" step set_shortcuts shortcuts; rc=$?
  want=$(js 'return readJSON(argv[0]).spellings.filter(function (s) { return s.text === argv[1]; })[0].single;' "$ROOT/dictate/testdata/single-keys.json" "$sp")
  check "single key \"$sp\" is stored as $want" '[ "$rc" = 0 ] && [ "$(jget "$SC" "d[\"chords\"][\"dictate\"]")" = "\"$want\"" ]' "$(cat "$T/out")"
done

# refusals: nothing is written
printf '%s\n' '{"chords":{"dictate":"Ctrl+Alt+D","translate":"Ctrl+Alt+T"},"hold_available":true,"mode":"toggle","requested":"toggle","written_at":1,"writer":"mac-app"}' > "$SC"
before=$(cat "$SC")
refused() {  # dictate translate expected-sentence
  ienv DICTATE_CHORD_DICTATE="$1" DICTATE_CHORD_TRANSLATE="$2" sh "$INST" step set_shortcuts shortcuts; rc=$?
  want=$3
  check "refused: $1 / $2" '[ "$rc" = 1 ] && has "$T/out" "ERROR $want" && [ "$(cat "$SC")" = "$before" ]' "$(cat "$T/out")"
}
refused "Alt+D" "Ctrl+Alt+T" "⌥D is refused by macOS (⌥ or ⌥⇧ alone) — add ⌃ or ⌘."
refused "Ctrl+Alt+T" "Shift+Alt+F8" "⌥⇧F8 is refused by macOS"
refused "Shift+D" "Ctrl+Alt+T" "⇧D is how you type — add ⌃, ⌥ or ⌘."
refused "Meta+V" "Ctrl+Alt+T" "⌘V is how Whisper Dictate pastes — pick another."
refused "Meta+Shift+C" "Ctrl+Alt+T" "⇧⌘C is a standard Mac shortcut — add ⌃ or ⌥."
refused "F24" "Ctrl+Alt+T" "F24 isn.t on a Mac keyboard"
refused "Meta++" "Ctrl+Alt+T" "invalid shortcut: Meta++"
refused "Ctrl+Alt+D;touch $T/pwned" "Ctrl+Alt+T" "invalid shortcut"
refused "" "Ctrl+Alt+T" "invalid shortcut"
refused "F13" "Print" "That combination is already used by Dictate/Translate — choose another."
refused "Ctrl+Alt+D" "Alt+Ctrl+d" "That combination is already used"
refused "RightMeta" "rightmeta" "That combination is already used"
check "nothing ran from a chord value" '[ ! -e "$T/pwned" ]'
ienv DICTATE_CHORD_DICTATE="Meta+Alt+D" DICTATE_CHORD_TRANSLATE="Ctrl+C" sh "$INST" step set_shortcuts shortcuts; rc=$?
check "allowed on a Mac: ⌥⌘D and ⌃C (Linux's paste/editing refusals do not apply)" '[ "$rc" = 0 ]' "$(cat "$T/out")"
ienv DICTATE_SHORTCUT_MODE=sideways sh "$INST" step set_shortcuts shortcuts; rc=$?
check "set_shortcuts with neither a pair nor a valid mode is refused" '[ "$rc" = 1 ] && has "$T/out" "ignoring an invalid shortcut mode" && has "$T/out" "ERROR set_shortcuts needs"' "$(cat "$T/out")"
printf '%s\n' '{"chords":{"dictate":"Meta+C","translate":"RightAlt"},"mode":"hold","requested":"hold","hold_available":true,"written_at":1}' > "$SC"
check "status: a chord the app refuses is published as the default it really uses; single keys as stored" \
  '[ "$(sfield "[d[\"shortcuts\"], d[\"shortcut_mode\"]]")" = "[{\"assistant\": \"Ctrl+Alt+A\", \"dictate\": \"Ctrl+Alt+D\", \"edit\": \"Ctrl+Alt+E\", \"translate\": \"RightAlt\"}, \"hold\"]" ]'
# The app's own grammar (Chord.parse): what it registers is published, spelled the way it stores it.
pub() {  # dictate translate -> the published pair
  js 'writeText(argv[0], JSON.stringify({chords: {dictate: argv[1], translate: argv[2]}, mode: "toggle", requested: "toggle", hold_available: true, written_at: 1})); return "";' "$SC" "$1" "$2" >/dev/null
  sfield 'd["shortcuts"]'
}
for c in "Ctrl+Alt+Space|Ctrl+Alt+Space" "control+alt+space|Ctrl+Alt+Space" "Super+Shift+F8|Meta+Shift+F8" "Ctrl+Alt+esc|Ctrl+Alt+Escape" \
         "Ctrl+Alt+/|Ctrl+Alt+/" "Ctrl+Alt+\\|Ctrl+Alt+\\" "Ctrl+Alt+'|Ctrl+Alt+'" "Ctrl+Alt+pageup|Ctrl+Alt+PageUp" "F8|F8" \
         "Ctrl+Alt+ض|Ctrl+Alt+D" "Ctrl+Alt+MediaPlay|Ctrl+Alt+D" "Alt+Space|Ctrl+Alt+D" "Meta+Space|Ctrl+Alt+D" "Shift+Left|Ctrl+Alt+D" \
         "F24|Ctrl+Alt+D" "Ctrl+Alt|Ctrl+Alt+D" "|Ctrl+Alt+D"; do
  raw=${c%%|*}; want=${c#*|}
  got=$(pub "$raw" "Ctrl+Alt+T")
  wantj=$(js 'return JSON.stringify(argv[0]);' "$want")
  check "status (app grammar): \"$raw\" is published as $want" '[ "$got" = "{\"assistant\": \"Ctrl+Alt+A\", \"dictate\": $wantj, \"edit\": \"Ctrl+Alt+E\", \"translate\": \"Ctrl+Alt+T\"}" ]' "got $got"
done
check "status (59e): a translate single key equal to dictate is published as ⌃⌥T" \
  '[ "$(pub RightMeta " rightmeta ")" = "{\"assistant\": \"Ctrl+Alt+A\", \"dictate\": \"RightMeta\", \"edit\": \"Ctrl+Alt+E\", \"translate\": \"Ctrl+Alt+T\"}" ]'
check "status: a translate chord that is dictate's hot key falls back to ⌃⌥T (Print = F13)" \
  '[ "$(pub F13 Print)" = "{\"assistant\": \"Ctrl+Alt+A\", \"dictate\": \"F13\", \"edit\": \"Ctrl+Alt+E\", \"translate\": \"Ctrl+Alt+T\"}" ]'
check "status: dictate set to ⌃⌥T and translate too -> translate has no key at all (null)" \
  '[ "$(pub Ctrl+Alt+T Ctrl+Alt+T)" = "{\"assistant\": \"Ctrl+Alt+A\", \"dictate\": \"Ctrl+Alt+T\", \"edit\": \"Ctrl+Alt+E\", \"translate\": null}" ]'
# P8.1 item 3: shortcuts.edit is published as the app resolves it (ShortcutsState.resolvedShortcuts).
pube() {  # dictate translate edit -> the published shortcuts
  js 'writeText(argv[0], JSON.stringify({chords: {dictate: argv[1], translate: argv[2], edit: argv[3]}, mode: "toggle", requested: "toggle", hold_available: true, written_at: 1})); return "";' "$SC" "$1" "$2" "$3" >/dev/null
  sfield 'd["shortcuts"]'
}
check "status (P8.1 edit): a stored edit chord or single key is published" \
  '[ "$(pube Ctrl+Alt+D Ctrl+Alt+T Ctrl+Alt+Space)" = "{\"assistant\": \"Ctrl+Alt+A\", \"dictate\": \"Ctrl+Alt+D\", \"edit\": \"Ctrl+Alt+Space\", \"translate\": \"Ctrl+Alt+T\"}" ] && [ "$(pube Ctrl+Alt+D Ctrl+Alt+T rightalt)" = "{\"assistant\": \"Ctrl+Alt+A\", \"dictate\": \"Ctrl+Alt+D\", \"edit\": \"RightAlt\", \"translate\": \"Ctrl+Alt+T\"}" ]'
check "status (P8.1 edit): an edit chord that is another key falls back to ⌃⌥E, and to null when even that is taken" \
  '[ "$(pube Ctrl+Alt+D Ctrl+Alt+T Ctrl+Alt+T)" = "{\"assistant\": \"Ctrl+Alt+A\", \"dictate\": \"Ctrl+Alt+D\", \"edit\": \"Ctrl+Alt+E\", \"translate\": \"Ctrl+Alt+T\"}" ] && [ "$(pube Ctrl+Alt+E Ctrl+Alt+T Ctrl+Alt+E)" = "{\"assistant\": \"Ctrl+Alt+A\", \"dictate\": \"Ctrl+Alt+E\", \"edit\": null, \"translate\": \"Ctrl+Alt+T\"}" ]'
# P8.1 item 4: shortcuts.assistant is published as the app resolves it, against the three keys before it.
pubea() {  # dictate translate edit assistant -> the published shortcuts
  js 'writeText(argv[0], JSON.stringify({chords: {dictate: argv[1], translate: argv[2], edit: argv[3], assistant: argv[4]}, mode: "toggle", requested: "toggle", hold_available: true, written_at: 1})); return "";' "$SC" "$1" "$2" "$3" "$4" >/dev/null
  sfield 'd["shortcuts"]'
}
check "status (P8.1 assistant): a stored assistant chord or single key is published" \
  '[ "$(pubea Ctrl+Alt+D Ctrl+Alt+T Ctrl+Alt+E Ctrl+Alt+Space)" = "{\"assistant\": \"Ctrl+Alt+Space\", \"dictate\": \"Ctrl+Alt+D\", \"edit\": \"Ctrl+Alt+E\", \"translate\": \"Ctrl+Alt+T\"}" ] && [ "$(pubea Ctrl+Alt+D Ctrl+Alt+T Ctrl+Alt+E rightalt)" = "{\"assistant\": \"RightAlt\", \"dictate\": \"Ctrl+Alt+D\", \"edit\": \"Ctrl+Alt+E\", \"translate\": \"Ctrl+Alt+T\"}" ]'
check "status (P8.1 assistant): an assistant chord that is another key falls back to ⌃⌥A, and to null when even that is taken" \
  '[ "$(pubea Ctrl+Alt+D Ctrl+Alt+T Ctrl+Alt+E Ctrl+Alt+E)" = "{\"assistant\": \"Ctrl+Alt+A\", \"dictate\": \"Ctrl+Alt+D\", \"edit\": \"Ctrl+Alt+E\", \"translate\": \"Ctrl+Alt+T\"}" ] && [ "$(pubea Ctrl+Alt+A Ctrl+Alt+T Ctrl+Alt+E Ctrl+Alt+A)" = "{\"assistant\": null, \"dictate\": \"Ctrl+Alt+A\", \"edit\": \"Ctrl+Alt+E\", \"translate\": \"Ctrl+Alt+T\"}" ]'
# Enable / Retry with what the card was shown can never overwrite a chord the app set.
pub RightMeta "Ctrl+Alt+Space" >/dev/null; before=$(cat "$SC"); sleep 1
inst step enable shortcuts
check "Enable/Retry without a pair keeps an app-set chord outside the console grammar (file untouched)" \
  '[ "$(cat "$SC")" = "$before" ] && has "$T/out" "shortcuts kept"' "$(cat "$T/out")"
pub RightMeta "Ctrl+Alt+T" >/dev/null; before=$(stat -f "%i %m" "$SC"); sleep 1
ienv DICTATE_CHORD_DICTATE="RightMeta" DICTATE_CHORD_TRANSLATE="Ctrl+Alt+T" sh "$INST" step enable shortcuts
check "Enable/Retry with the shown pair is a no-op (same inode and mtime)" '[ "$(stat -f "%i %m" "$SC")" = "$before" ] && has "$T/out" "shortcuts kept"' "$(cat "$T/out")"
printf '{"chords": {' > "$SC"
check "status: a shortcuts.json the app can't parse -> null chords (the app keeps what it had)" \
  '[ "$(sfield "d[\"shortcuts\"]")" = "{\"assistant\": null, \"dictate\": null, \"edit\": null, \"translate\": null}" ]'
pub Ctrl+Alt+D Ctrl+Alt+T >/dev/null; chmod 000 "$SC"
check "status: an unreadable shortcuts.json -> null chords" '[ "$(sfield "d[\"shortcuts\"]")" = "{\"assistant\": null, \"dictate\": null, \"edit\": null, \"translate\": null}" ]'
chmod 600 "$SC"
# dictate.conf is read with the app's ShellConf rules (dictate/testdata/conf.json shell_values) ...
cp "$CONF" "$T/conf.saved"
n=$(js 'return readJSON(argv[0]).shell_values.length;' "$ROOT/dictate/testdata/conf.json"); i=0; bad_sv=""
while [ "$i" -lt "$n" ]; do
  js 'var v = readJSON(argv[0]).shell_values[Number(argv[1])]; writeText(argv[2], "APP_URL=" + v.raw + "\n"); return "";' "$ROOT/dictate/testdata/conf.json" "$i" "$CONF" >/dev/null
  got=$(sh "$INST" conf APP_URL; echo x); got=${got%x}; got=${got%?}
  want=$(js 'return readJSON(argv[0]).shell_values[Number(argv[1])].value + "|";' "$ROOT/dictate/testdata/conf.json" "$i"); want=${want%|}
  [ "$got" = "$want" ] || bad_sv="$bad_sv [$i: got <$got> want <$want>]"
  i=$((i + 1))
done
check "conf: every conf.json shell_values vector reads like the app ($n)" '[ -z "$bad_sv" ]' "$bad_sv"
printf 'export TRANSLATE_TARGET=ar # mine\nLAUNCH_AT_LOGIN="off"\nAPP_URL=http://127.0.0.1:9000 # local\n' > "$CONF"
check "status: export, quotes and trailing comments in dictate.conf (translate_target, launch_at_login, app_url)" \
  '[ "$(sfield "[d[\"translate_target\"], d[\"launch_at_login\"], d[\"app_url\"]]")" = "[\"ar\", false, \"http://127.0.0.1:9000\"]" ]'
# ... and the clean-up block follows dictate/testdata/cleanup.json `config` (bad values -> the defaults)
n=$(js 'return readJSON(argv[0]).config.files.length;' "$ROOT/dictate/testdata/cleanup.json"); i=0; bad_cu=""
while [ "$i" -lt "$n" ]; do
  js 'var f = readJSON(argv[0]).config.files[Number(argv[1])]; writeText(argv[2], f.text); return "";' "$ROOT/dictate/testdata/cleanup.json" "$i" "$CONF" >/dev/null
  got=$(sfield 'd["cleanup"]')
  want=$(js 'var c = readJSON(argv[0]).config, e = c.files[Number(argv[1])].expect, d = c.defaults;
    function g(k) { return e.hasOwnProperty(k) ? e[k] : d[k]; }
    return dumps({mode: g("CLEANUP"), style: g("CLEANUP_STYLE"), timeout_sec: Number(g("CLEANUP_TIMEOUT_SEC"))});' "$ROOT/dictate/testdata/cleanup.json" "$i")
  [ "$got" = "$want" ] || bad_cu="$bad_cu [$i: got $got want $want]"
  i=$((i + 1))
done
check "status: cleanup = every cleanup.json config vector ($n)" '[ -z "$bad_cu" ]' "$bad_cu"
# P8.1 item 5: preview.enabled follows PREVIEW (default on; a bad value keeps the default, like every switch)
printf 'APP_URL=http://127.0.0.1:9000\n' > "$CONF"
check "status: no PREVIEW -> preview.enabled true" '[ "$(sfield "d[\"preview\"]")" = "{\"enabled\": true}" ]'
printf 'APP_URL=http://127.0.0.1:9000\nPREVIEW=off\n' > "$CONF"
check "status: PREVIEW=off -> preview.enabled false" '[ "$(sfield "d[\"preview\"]")" = "{\"enabled\": false}" ]'
printf 'APP_URL=http://127.0.0.1:9000\nPREVIEW=maybe\n' > "$CONF"
check "status: PREVIEW=maybe -> the default (true)" '[ "$(sfield "d[\"preview\"]")" = "{\"enabled\": true}" ]'
# P8.1 item 6 (console 77-3): `remote` — null for this Mac's own server; for another machine the running app's report
# from permissions.json (only for its pid, only true/false/null and key/password/open), else unknown.
check "status: APP_URL on this Mac -> remote null" '[ "$(sfield "d[\"remote\"]")" = null ]'
printf 'APP_URL=http://localhost:9000\n' > "$CONF"
check "status: localhost is this Mac too -> remote null" '[ "$(sfield "d[\"remote\"]")" = null ]'
printf 'APP_URL=https://gpu-laptop.local:8443\nAUTH=keychain\n' > "$CONF"
rp=$(app_pid || true)
printf '{"accessibility":"granted","microphone":"granted","pid":%s,"restart_needed":false,"remote":{"reachable":true,"auth":"key"}}\n' "${rp:-4242}" > "$ST/permissions.json"
if [ -n "$rp" ]; then
  check "status: remote APP_URL + the running app's report -> remote {reachable, auth}" \
    '[ "$(sfield "d[\"remote\"]")" = "{\"auth\": \"key\", \"reachable\": true}" ]' "$(status)"
  printf '{"pid":%s,"remote":{"reachable":"yes","auth":"wak_secret"}}\n' "$rp" > "$ST/permissions.json"
  check "status: odd remote values are dropped (reachable null, auth null), never echoed" \
    '[ "$(sfield "d[\"remote\"]")" = "{\"auth\": null, \"reachable\": null}" ] && ! status | grep -q wak_secret' "$(status)"
  printf '{"pid":%s,"remote":{"reachable":false,"auth":"password"}}\n' "$rp" > "$ST/permissions.json"
  check "status: an unreachable remote is published as reachable false" \
    '[ "$(sfield "d[\"remote\"]")" = "{\"auth\": \"password\", \"reachable\": false}" ]'
fi
printf '{"pid":4242,"remote":{"reachable":true,"auth":"key"}}\n' > "$ST/permissions.json"
check "status: remote APP_URL, report from another pid -> remote unknown (nulls)" \
  '[ "$(sfield "d[\"remote\"]")" = "{\"auth\": null, \"reachable\": null}" ]'
check "status: the other keys stay as they were with a remote APP_URL" \
  '[ "$(sfield "d[\"app_url\"]")" = "\"https://gpu-laptop.local:8443\"" ] && [ "$(sfield "d[\"preview\"]")" = "{\"enabled\": true}" ]'
rm -f "$CONF"
check "status: no dictate.conf -> cleanup null, launch_at_login default on, app_url null" \
  '[ "$(sfield "[d[\"cleanup\"], d[\"launch_at_login\"], d[\"app_url\"]]")" = "[null, true, null]" ]'
check "status: no dictate.conf -> preview.enabled true (the app's default)" '[ "$(sfield "d[\"preview\"]")" = "{\"enabled\": true}" ]'
cp "$T/conf.saved" "$CONF"; chmod 600 "$CONF"

# --- open / open_settings -------------------------------------------------------------------------
: > "$T/open.calls"
inst step open open_app; rc=$?
check "open: a running app is brought up, not started twice" '[ "$rc" = 0 ] && has "$T/out" "is running (pid $p)" && kill -0 "$p" && [ "$(app_pid)" = "$p" ]' "$(cat "$T/out")"
for pane in microphone accessibility input_monitoring; do
  : > "$T/open.calls"
  ienv DICTATE_SETTINGS_PANE=$pane sh "$INST" step open_settings open; rc=$?
  case $pane in microphone) a=Privacy_Microphone ;; accessibility) a=Privacy_Accessibility ;; *) a=Privacy_ListenEvent ;; esac
  check "open_settings: pane $pane opens $a" '[ "$rc" = 0 ] && has "$T/open.calls" "^x-apple.systempreferences:com.apple.preference.security?$a$"' "$(cat "$T/open.calls")"
done
perms "$p" denied granted
: > "$T/open.calls"; inst step open_settings open
check "open_settings: no pane -> the permission the running app reports missing" 'has "$T/open.calls" "?Privacy_Microphone$"' "$(cat "$T/open.calls")"
perms "$p" granted granted
: > "$T/open.calls"; ienv DICTATE_SETTINGS_PANE='camera;x' sh "$INST" step open_settings open
check "open_settings: an unknown pane is ignored -> Privacy & Security itself" \
  'has "$T/out" "ignoring an invalid settings pane" && has "$T/open.calls" "^x-apple.systempreferences:com.apple.preference.security$"' "$(cat "$T/open.calls")"

# --- turn_off: stop, keep the shortcuts, remove the agent; never touch the helper's agent -------------
printf 'helper agent (must stay)\n' > "$HELPER_AGENT"; helper_before=$(cat "$HELPER_AGENT")
touch "$T/agent.loaded"; : > "$T/launchctl.calls"
sc_before=$(cat "$SC")
inst step turn_off stop; rc=$?
check "turn_off/stop: the app is stopped" '[ "$rc" = 0 ] && ! kill -0 "$p" 2>/dev/null && has "$T/out" "stopped (pid $p)"' "$(cat "$T/out")"
inst step turn_off shortcuts
check "turn_off/shortcuts: shortcuts.json kept as it was" '[ "$(cat "$SC")" = "$sc_before" ] && has "$T/out" "kept"'
inst step turn_off autostart; rc=$?
check "turn_off/autostart: our agent is booted out and removed" \
  '[ "$rc" = 0 ] && [ ! -e "$AGENT" ] && has "$T/launchctl.calls" "^bootout gui/$(id -u)/local.whisper-asr.dictate$"' "$(cat "$T/launchctl.calls")"
check "turn_off: the helper's own agent is never touched" \
  '[ "$(cat "$HELPER_AGENT")" = "$helper_before" ] && ! has "$T/launchctl.calls" "whisper-asr.helper"'
inst step turn_off autostart
check "turn_off/autostart: idempotent (no agent, nothing loaded)" '[ $? = 0 ] && [ "$(grep -c bootout "$T/launchctl.calls")" = 1 ]'
inst step turn_off stop
check "stop: not running -> fine" 'has "$T/out" "not running"'
s=$(status)
check "status after turn_off: installed, not running, no autostart, nobody owns the chords, no permissions" \
  '[ "$(sget "$s" "[d[\"installed\"], d[\"running\"], d[\"autostart\"], d[\"chords_owned\"], d[\"permissions\"]]")" = "[true, false, false, \"none\", null]" ]' "$s"

# set_autostart on/off; the app's own switch is respected and said
ienv DICTATE_AUTOSTART=1 sh "$INST" step set_autostart autostart
check "set_autostart on: written" '[ -f "$AGENT" ] && ! has "$T/out" "switch is off"'
sed -i '' 's/^LAUNCH_AT_LOGIN=.*/LAUNCH_AT_LOGIN=off/' "$CONF"
ienv DICTATE_AUTOSTART=1 sh "$INST" step set_autostart autostart
check "set_autostart on while the app's switch is off: says so" 'has "$T/out" "own Launch at login switch is off"' "$(cat "$T/out")"
check "status: launch_at_login follows dictate.conf" '[ "$(sfield "[d[\"autostart\"], d[\"launch_at_login\"]]")" = "[true, false]" ]'
sed -i '' 's/^LAUNCH_AT_LOGIN=.*/LAUNCH_AT_LOGIN=on/' "$CONF"
ienv DICTATE_AUTOSTART=0 sh "$INST" step set_autostart autostart
check "set_autostart off: removed" '[ ! -e "$AGENT" ] && has "$T/out" "Launch at login off"'

# --- open when not running; start failures; a stubborn app --------------------------------------------
: > "$T/open.calls"
inst step open open_app; rc=$?
p=$(app_pid)
check "open: not running -> started through LaunchServices" '[ "$rc" = 0 ] && [ -n "$p" ] && has "$T/out" "started"' "$(cat "$T/out")"
inst stop >/dev/null
touch "$T/open.noapp"; mkdir -p "$ST"; printf 'launch pid=1\nfatal: something\n' > "$ST/dictate.log"
inst step enable start; rc=$?
check "start: an app that never appears fails with the end of its log" \
  '[ "$rc" = 1 ] && has "$T/out" "ERROR Couldn.t start Whisper Dictate — it isn.t running 2s after open.*fatal: something"' "$(cat "$T/out")"
rm -f "$T/open.noapp"; touch "$T/open.fail"
inst step enable start; rc=$?
check "start: open itself failing is an error" '[ "$rc" = 1 ] && has "$T/out" "ERROR Couldn.t start Whisper Dictate — open"' "$(cat "$T/out")"
rm -f "$T/open.fail"; touch "$T/app.ignores-term"
inst step enable start; p=$(app_pid)
inst step turn_off stop; rc=$?
check "stop: an app that ignores TERM is killed" '[ "$rc" = 0 ] && ! kill -0 "$p" 2>/dev/null' "$(cat "$T/out")"
rm -f "$T/app.ignores-term"

# --- uninstall ---------------------------------------------------------------------------------------
inst step enable start; p=$(app_pid)
ienv DICTATE_AUTOSTART=1 sh "$INST" step set_autostart autostart
perms "$p" granted granted
mkdir -p "$T/Apps/.Whisper Dictate.install.lock"; sleep 300 & lockpid=$!; echo "$lockpid" > "$T/Apps/.Whisper Dictate.install.lock/pid"
inst step uninstall stop
inst step uninstall app; rc=$?
check "uninstall/app: refused while an install holds the lock" '[ "$rc" = 1 ] && [ -x "$EXE" ] && has "$T/out" "an install (pid $lockpid) is running"' "$(cat "$T/out")"
kill "$lockpid"; wait "$lockpid" 2>/dev/null; rm -rf "$T/Apps/.Whisper Dictate.install.lock"
inst step uninstall app; rc=$?
check "uninstall/app: the app is removed" '[ "$rc" = 0 ] && [ ! -e "$APP" ]' "$(cat "$T/out")"
inst step uninstall shortcuts
check "uninstall/shortcuts: permissions.json goes, shortcuts.json stays with the settings" '[ ! -e "$ST/permissions.json" ] && [ -f "$SC" ]'
inst step uninstall autostart
check "uninstall/autostart: our agent is gone, the helper's stays" '[ ! -e "$AGENT" ] && [ "$(cat "$HELPER_AGENT")" = "$helper_before" ]'
ienv DICTATE_REMOVE_SETTINGS=0 sh "$INST" step uninstall settings
check "uninstall/settings (default): dictate.conf and shortcuts.json kept" '[ -f "$CONF" ] && [ -f "$SC" ] && has "$T/out" "settings kept"'
ienv DICTATE_REMOVE_SETTINGS=1 sh "$INST" step uninstall settings
check "uninstall/settings remove_settings: dictate.conf and the state folder removed" '[ ! -e "$CONF" ] && [ ! -e "$ST" ]'
inst step uninstall app
check "uninstall/app: idempotent" '[ $? = 0 ] && has "$T/out" "not installed"'
inst step open open_app; rc=$?
check "open: not installed -> the card's sentence" '[ "$rc" = 1 ] && has "$T/out" "ERROR Whisper Dictate isn.t installed — use Enable dictation first."'
s=$(status)
check "status after uninstall: nothing installed, nothing published as a chord" \
  '[ "$(sget "$s" "[d[\"installed\"], d[\"shortcuts\"], d[\"autostart\"]]")" = "[false, {\"assistant\": null, \"dictate\": null, \"edit\": null, \"translate\": null}, false]" ]' "$s"
FAKE_BUNDLE_ID=local.example.other sh "$T/src/install.sh" >/dev/null 2>&1
check "status: a bundle with another id is not 'installed'" '[ "$(sfield "d[\"installed\"]")" = false ]'
rm -rf "$APP"

check "modes and steps are whitelisted" '! sh "$INST" step reboot app >/dev/null 2>&1 && ! sh "$INST" step enable rm >/dev/null 2>&1'
check "swiftc was never run" '[ ! -e "$T/swiftc.ran" ]'

# --- end to end through the real helper (its Darwin switch picks this installer) -------------------------
echo "host-helper.sh → dictate-install-mac.sh (Darwin)"
H="$T/repo/run/helper"
helper() { SETUP_UNAME_S=Darwin HELPER_SETUP_SH="$T/repo/worker/stub-setup.sh" HELPER_POLL_SEC=0.2 sh "$T/repo/worker/host-helper.sh" "$@"; }
request() { mkdir -p "$H/requests"; printf '%s' "$2" > "$H/requests/.$1.tmp"; mv "$H/requests/.$1.tmp" "$H/requests/$1.json"; }
status_is() { has "$H/status/$1.json" "\"status\": \"$2\", \"steps\""; }
done_any() { status_is "$1" done || status_is "$1" failed || status_is "$1" cancelled; }
keys() { grep -o '"key": "[a-z_]*"' "$H/status/$1.json" | sed 's/"key": "//; s/"//' | tr '\n' ' '; }
echo dddd4444 > "$T/hash"; : > "$T/calls"; : > "$T/open.calls"; rm -f "$T/ps.lines"
helper start >/dev/null
wait_for 5 test -s "$H/alive"
request mac-enable01 '{"id":"mac-enable01","action":"dictate_enable","autostart":true,"mode":"hold","app_url":"http://127.0.0.1:9000"}'
wait_for 20 done_any mac-enable01
check "e2e enable: done" 'status_is mac-enable01 done' "$(cat "$H/status/mac-enable01.json" 2>/dev/null) $(tail -5 "$H/logs/mac-enable01.log" 2>/dev/null)"
check "e2e enable: the Mac steps, in order" '[ "$(keys mac-enable01)" = "toolchain build app shortcuts autostart start permission " ]' "$(keys mac-enable01)"
check "e2e enable: the Mac labels" \
  'has "$H/status/mac-enable01.json" "\"key\": \"toolchain\", \"label\": \"Command Line Tools\"" && has "$H/status/mac-enable01.json" "\"key\": \"autostart\", \"label\": \"Launch at login\"" && has "$H/status/mac-enable01.json" "\"key\": \"permission\", \"label\": \"Permissions\""'
check "e2e enable: built, installed, mode hold, agent written, app started" \
  'has "$T/calls" "^build$" && [ -x "$EXE" ] && [ "$(jget "$SC" "d[\"mode\"]")" = "\"hold\"" ] && [ -f "$AGENT" ] && [ -n "$(app_pid)" ] && has "$CONF" "^APP_URL=http://127.0.0.1:9000$"'
check "e2e: the step log is the action log" 'has "$H/logs/mac-enable01.log" "--- Command Line Tools" && has "$H/logs/mac-enable01.log" "build: built"'
wait_for 8 has "$H/dictate.json" '"installed": true'
check "e2e: dictate.json is the Mac status (published by the helper)" \
  'has "$H/dictate.json" "\"installed\": true" && has "$H/dictate.json" "\"build\": \"202610300002\"" && has "$H/dictate.json" "\"chords_owned\": \"app\""' "$(cat "$H/dictate.json" 2>/dev/null)"
request mac-sc0001 '{"id":"mac-sc0001","action":"dictate_shortcuts","shortcuts":{"dictate":"Alt+D","translate":"Ctrl+Alt+T"}}'
wait_for 10 done_any mac-sc0001
check "e2e set_shortcuts: one step; a refused chord fails it with the Mac sentence" \
  '[ "$(keys mac-sc0001)" = "shortcuts " ] && status_is mac-sc0001 failed && has "$H/status/mac-sc0001.json" "Shortcuts failed: ⌥D is refused by macOS"' "$(cat "$H/status/mac-sc0001.json")"
: > "$T/open.calls"
request mac-open0001 '{"id":"mac-open0001","action":"dictate_open_settings","pane":"accessibility"}'
wait_for 10 done_any mac-open0001
check "e2e open_settings: the pane rides through the helper" \
  'status_is mac-open0001 done && has "$H/status/mac-open0001.json" "\"label\": \"Privacy & Security\"" && has "$T/open.calls" "Privacy_Accessibility$"' "$(cat "$T/open.calls")"
request mac-open0002 '{"id":"mac-open0002","action":"dictate_open_settings","pane":"x;touch '"$T"'/pwned2"}'
wait_for 10 done_any mac-open0002
check "e2e open_settings: an unknown pane is dropped by the helper" '[ ! -e "$T/pwned2" ] && status_is mac-open0002 done'
p=$(app_pid)
request mac-off00001 '{"id":"mac-off00001","action":"dictate_turn_off"}'
wait_for 10 done_any mac-off00001
check "e2e turn_off: stop shortcuts autostart; the app is stopped, the agent removed" \
  'status_is mac-off00001 done && [ "$(keys mac-off00001)" = "stop shortcuts autostart " ] && ! kill -0 "$p" 2>/dev/null && [ ! -e "$AGENT" ]' "$(cat "$H/status/mac-off00001.json")"
request mac-rm000001 '{"id":"mac-rm000001","action":"dictate_uninstall","remove_settings":false}'
wait_for 10 done_any mac-rm000001
check "e2e uninstall: stop app shortcuts autostart settings; the app is gone, settings kept" \
  'status_is mac-rm000001 done && [ "$(keys mac-rm000001)" = "stop app shortcuts autostart settings " ] && [ ! -e "$APP" ] && [ -f "$CONF" ]' "$(cat "$H/status/mac-rm000001.json")"
helper stop >/dev/null

check "the owner's real LaunchAgents and installed app were never touched" \
  '[ "$(ls -l "$REAL_AGENT" 2>/dev/null || echo absent)" = "$REAL_AGENT_BEFORE" ] && [ "$(ls -l "$REAL_HELPER_AGENT" 2>/dev/null || echo absent)" = "$REAL_HELPER_AGENT_BEFORE" ] && [ "$(ls -ld "$REAL_APP" "$REAL_APP/Contents/Resources/source-hash" 2>/dev/null || echo absent)" = "$REAL_APP_BEFORE" ]'
echo "dictate-install-mac: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
