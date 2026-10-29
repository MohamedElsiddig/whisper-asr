#!/bin/sh
# G2-S0b self-test for the helper launcher: builds it (ad-hoc, into a scratch dir) and runs the real binary against a
# fake repo whose worker/host-helper.sh is a scripted child. No TCC involved (the scratch dir is not a protected
# folder), nothing is installed, launchd and ~/Applications are never touched, HOME is scratch.
# Covers: argv/cwd/env/stdout of the child, exit-status passthrough, TERM/INT/HUP forwarding (and that the child can
# trap them: SIG_IGN is not inherited), a crash (signal) -> non-zero, a TERM while the access check blocks (a FIFO
# stands in for the TCC prompt), denied / missing / bad-argument paths -> exit 0 + state + log line.
#   sh dictate/mac/helper-launcher/test_launcher.sh      (macOS only; LAUNCHER_APP=<built .app> skips the build)
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
[ "$(uname -s)" = Darwin ] || { echo "helper-launcher: macOS only (skipped)"; exit 0; }
T=$(mktemp -d "${TMPDIR:-/tmp}/helper-launcher-test.XXXXXX"); T=$(cd "$T" && pwd)
LPIDS=""
cleanup() { for p in $LPIDS; do kill -9 "$p" 2>/dev/null; done; pkill -9 -f "$T/" 2>/dev/null; rm -rf "$T"; }
trap cleanup EXIT
PASS=0; FAIL=0
ok() { PASS=$((PASS + 1)); echo "ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL $1"; [ -n "${2:-}" ] && printf '     %s\n' "$2"; }
check() { if eval "$2"; then ok "$1"; else bad "$1" "${3:-}"; fi; }

if [ -n "${LAUNCHER_APP:-}" ]; then APP=$LAUNCHER_APP
else
  LAUNCHER_SIGN_ID=- sh "$HERE/build.sh" --out "$T/build" > "$T/build.out" 2>&1 || { cat "$T/build.out"; echo "FAIL build"; exit 1; }
  APP="$T/build/Whisper ASR Helper.app"
fi
EXE="$APP/Contents/MacOS/WhisperASRHelper"
check "build: bundle signed, verifies strictly" 'codesign --verify --strict "$APP" 2>/dev/null'
check "build: hardened runtime, bundle id local.whisper-asr.helper-launcher" \
  'codesign -dv "$APP" 2>&1 | grep -q "flags=.*runtime" && codesign -dv "$APP" 2>&1 | grep -q "^Identifier=local.whisper-asr.helper-launcher$"' \
  "$(codesign -dv "$APP" 2>&1)"
PL="$APP/Contents/Info.plist"
check "build: LSBackgroundOnly, LSUIElement and a Documents usage text" \
  '[ "$(plutil -extract LSBackgroundOnly raw -o - "$PL")" = true ] && [ "$(plutil -extract LSUIElement raw -o - "$PL")" = true ] && plutil -extract NSDocumentsFolderUsageDescription raw -o - "$PL" | grep -q Documents'
check "build: the sealed source hash is the one --print-hash reports" \
  '[ "$(cat "$APP/Contents/Resources/source-hash")" = "$(sh "$HERE/build.sh" --print-hash)" ]'

HOME_T="$T/home"; REPO="$T/repo dir"; mkdir -p "$HOME_T" "$REPO/worker"
STATE="$HOME_T/Library/Logs/whisper-asr/helper-launcher.state"
LLOG="$HOME_T/Library/Logs/whisper-asr/helper-launcher.log"
HLOG="$REPO/run/helper/helper.log"
# The fake helper: $REPO/mode says what to do. It writes "ready" only after its traps are set.
cat > "$REPO/worker/host-helper.sh" <<'EOF'
#!/bin/sh
D=$(cd "$(dirname "$0")/.." && pwd)
mode=$(cat "$D/mode")
{ echo "args=$*"; echo "pwd=$(pwd)"; echo "pid=$$"; echo "ppid=$PPID"; echo "home=$HOME"; echo "extra=${EXTRA_VAR:-}"; } > "$D/child.info"
echo "child stdout line"; echo "child stderr line" >&2
case "$mode" in
  exit*) exit "${mode#exit }" ;;
  traps)   # like host-helper.sh: TERM/INT -> 0, HUP -> 7 (to see the status pass through after a forward)
    trap 'echo TERM >> "$D/got"; exit 0' TERM; trap 'echo INT >> "$D/got"; exit 0' INT; trap 'echo HUP >> "$D/got"; exit 7' HUP
    touch "$D/ready"; while :; do sleep 0.1; done ;;
  notrap) touch "$D/ready"; exec sleep 300 ;;
  crash) kill -9 $$ ;;
esac
EOF
chmod +x "$REPO/worker/host-helper.sh"
run() {  # mode [env...]: run the launcher in the foreground, rc in $rc
  echo "$1" > "$REPO/mode"; shift
  rm -f "$REPO/got" "$REPO/ready" "$REPO/child.info"
  env -i HOME="$HOME_T" PATH=/usr/bin:/bin "$@" "$EXE" "$REPO" >/dev/null 2>&1; rc=$?
}
start_bg() {  # mode: launcher in the background ($L), waits until the child is ready
  echo "$1" > "$REPO/mode"; rm -f "$REPO/got" "$REPO/ready" "$REPO/child.info"
  env -i HOME="$HOME_T" PATH=/usr/bin:/bin "$EXE" "$REPO" >/dev/null 2>&1 & L=$!; LPIDS="$LPIDS $L"
  i=0; while [ ! -f "$REPO/ready" ] && [ $i -lt 100 ]; do sleep 0.05; i=$((i + 1)); done
}
info() { sed -n "s/^$1=//p" "$REPO/child.info"; }

run "exit 0" EXTRA_VAR=kept
check "exit 0: passed through" '[ "$rc" = 0 ]' "rc=$rc"
check "child: argv is <repo>/worker/host-helper.sh run, cwd is the repo" \
  '[ "$(info args)" = run ] && [ "$(info pwd)" = "$(cd "$REPO" && pwd -P)" ]' "$(cat "$REPO/child.info")"
check "child: the environment is inherited (HOME, other variables)" '[ "$(info home)" = "$HOME_T" ] && [ "$(info extra)" = kept ]'
check "child: stdout and stderr go to run/helper/helper.log" 'grep -q "child stdout line" "$HLOG" && grep -q "child stderr line" "$HLOG"'
check "state: exited 0; the log says access ok and names the child" \
  '[ "$(cat "$STATE")" = "exited 0" ] && grep -q "Documents access ok" "$LLOG" && grep -q "started the helper: /bin/sh $REPO/worker/host-helper.sh run (pid" "$LLOG"'
mkdir -p "$REPO/run/helper"; head -c 6000000 /dev/zero > "$HLOG"
run "exit 0"
check "S5: a helper.log over 5 MB is rotated to helper.log.1 before the child starts" \
  '[ "$(stat -f %z "$HLOG.1")" = 6000000 ] && [ "$(stat -f %z "$HLOG")" -lt 1000 ] && grep -q "child stdout line" "$HLOG" && grep -q "rotated" "$LLOG"'
run "exit 0"
check "S5: a small helper.log is appended to, not rotated" '[ "$(grep -c "child stdout line" "$HLOG")" = 2 ]'
run "exit 3"
check "exit 3: passed through (launchd's KeepAlive sees the helper's failure)" '[ "$rc" = 3 ] && [ "$(cat "$STATE")" = "exited 3" ]' "rc=$rc"
run crash
check "crash (SIGKILL, not forwarded): non-zero 137, so launchd restarts it" '[ "$rc" = 137 ]' "rc=$rc"

for s in TERM INT; do
  start_bg traps
  CH=$(info pid)
  check "$s: the child runs under the launcher (ppid) and the state names it" \
    '[ "$(info ppid)" = "$L" ] && [ "$(cat "$STATE")" = "running $CH" ]' "ppid=$(info ppid) L=$L state=$(cat "$STATE")"
  kill -"$s" "$L"; wait "$L"; rc=$?
  check "$s: forwarded, the child's own trap ran (not ignored), launcher exits 0" \
    '[ "$rc" = 0 ] && [ "$(cat "$REPO/got")" = "$s" ] && ! kill -0 "$CH" 2>/dev/null' "rc=$rc got=$(cat "$REPO/got" 2>/dev/null)"
done
start_bg traps
kill -HUP "$L"; wait "$L"; rc=$?
check "HUP: forwarded, and the child's status (7) passes through" '[ "$rc" = 7 ] && [ "$(cat "$REPO/got")" = HUP ]' "rc=$rc"
start_bg notrap
CH=$(pgrep -P "$L")
kill -TERM "$L"; wait "$L"; rc=$?
check "TERM to a child without a trap: it dies of the forwarded TERM, which is a stop (0), not a crash" \
  '[ "$rc" = 0 ] && ! kill -0 "$CH" 2>/dev/null && grep -q "killed by signal 15; exiting 0" "$LLOG"' "rc=$rc"

# The access check blocks while the TCC prompt is open: a FIFO blocks open() the same way. A bootout then = TERM.
mv "$REPO/worker/host-helper.sh" "$T/helper.sh.saved"; mkfifo "$REPO/worker/host-helper.sh"
env -i HOME="$HOME_T" PATH=/usr/bin:/bin "$EXE" "$REPO" >/dev/null 2>&1 & L=$!; LPIDS="$LPIDS $L"
sleep 0.5
check "blocked in the access check: state is 'checking'" '[ "$(cat "$STATE")" = checking ] && kill -0 "$L"' "$(cat "$STATE")"
kill -TERM "$L"; wait "$L"; rc=$?
check "TERM while blocked: exit 0, state stopped, no child" '[ "$rc" = 0 ] && [ "$(cat "$STATE")" = stopped ] && grep -q "before the helper started" "$LLOG"' "rc=$rc"
rm -f "$REPO/worker/host-helper.sh"; mv "$T/helper.sh.saved" "$REPO/worker/host-helper.sh"

chmod 000 "$REPO/worker/host-helper.sh"
run "exit 5"
chmod 755 "$REPO/worker/host-helper.sh"
check "denied (no read access): exit 0, state denied, the log says how to allow it" \
  '[ "$rc" = 0 ] && [ "$(cat "$STATE")" = denied ] && grep -q "denied: no access to $REPO/worker/host-helper.sh" "$LLOG" && grep -q "Files & Folders" "$LLOG" && grep -q "Full Disk Access" "$LLOG" && [ ! -f "$REPO/child.info" ]' \
  "rc=$rc state=$(cat "$STATE")"
env -i HOME="$HOME_T" "$EXE" "$T/no such repo" >/dev/null 2>&1; rc=$?
check "missing repo: exit 0 (no respawn loop), state missing" '[ "$rc" = 0 ] && [ "$(cat "$STATE")" = missing ] && grep -q "does not exist" "$LLOG"' "rc=$rc"
mkdir -p "$T/dirrepo/worker/host-helper.sh"
env -i HOME="$HOME_T" "$EXE" "$T/dirrepo" >/dev/null 2>&1; rc=$?
check "host-helper.sh is a directory: exit 0 (no sh 126 respawn loop), state missing" \
  '[ "$rc" = 0 ] && [ "$(cat "$STATE")" = missing ] && grep -q "is not a regular file" "$LLOG"' "rc=$rc state=$(cat "$STATE")"
env -i HOME="$HOME_T" "$EXE" >/dev/null 2>&1; rc=$?
check "no argument: exit 0, state error" '[ "$rc" = 0 ] && [ "$(cat "$STATE")" = error ] && grep -q "usage: WhisperASRHelper" "$LLOG"' "rc=$rc"
env -i HOME="$HOME_T" "$EXE" "relative/repo" >/dev/null 2>&1; rc=$?
check "relative path: refused, exit 0" '[ "$rc" = 0 ] && [ "$(cat "$STATE")" = error ]' "rc=$rc"
check "the launcher never wrote outside the scratch HOME's Library/Logs" '[ "$(ls -A "$HOME_T")" = Library ] && [ "$(ls -A "$HOME_T/Library")" = Logs ]'

echo "helper-launcher: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
