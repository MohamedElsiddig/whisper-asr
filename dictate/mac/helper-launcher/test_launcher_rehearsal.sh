#!/bin/sh
# G2-S0b QA rehearsal: the REAL launcher (built ad-hoc into scratch) + the real worker/host-helper.sh in a scratch repo
# copy outside ~/Documents, a scratch HOME, a fake launchd (KeepAlive{SuccessfulExit=false}, 1 s throttle) and a fake
# launchctl. Covers what test_launcher.sh / test_helper_launchagent_e2e.sh do not: the helper's inherited fds (lsof),
# log rotation at 512 KB, state-file transitions, kill -9 of the child and of the launcher itself, INT/HUP with the
# real helper, missing-repo variants, and the installer with the real build.sh (hash-skip / rebuild / verify-fail).
# Never touches gui/<uid>, the real ~/Applications, ~/Library/LaunchAgents or ~/Library/Logs; only signals processes
# it started. Checks named "BUG:" reproduce open QA findings (they fail until fixed).
#   sh dictate/mac/helper-launcher/test_launcher_rehearsal.sh     (macOS only; LAUNCHER_APP=<built .app> skips the build)
set -u
[ "$(uname -s)" = Darwin ] || { echo "launcher rehearsal: macOS only (skipped)"; exit 0; }
HERE=$(cd "$(dirname "$0")" && pwd)
SRC=$(cd "$HERE/../../.." && pwd)
W=$(mktemp -d "${TMPDIR:-/tmp}/launcher-rehearsal.XXXXXX"); W=$(cd "$W" && pwd -P)
if [ -n "${LAUNCHER_APP:-}" ]; then APPSRC=$LAUNCHER_APP
else
  LAUNCHER_SIGN_ID=- sh "$HERE/build.sh" --out "$W/build" > "$W/build.out" 2>&1 || { cat "$W/build.out"; echo "FAIL build"; rm -rf "$W"; exit 1; }
  APPSRC="$W/build/Whisper ASR Helper.app"
fi
EXE="$APPSRC/Contents/MacOS/WhisperASRHelper"
case "$W" in "$HOME/Documents"*) echo "refusing: scratch inside Documents"; exit 1 ;; esac
R="$W/repo r"; HOME_R="$W/home"; BIN="$W/bin"; LD="$W/ld"
mkdir -p "$R/worker" "$HOME_R" "$BIN" "$LD"
(cd "$SRC" && tar -cf - scripts/install-helper-service.sh worker/*.sh dictate/mac/helper-launcher/build.sh \
  dictate/mac/helper-launcher/Sources) | tar -xf - -C "$R"
rm -f "$R/worker/dictate-install.sh"
HELPER="$R/worker/host-helper.sh"
LOGS="$HOME_R/Library/Logs/whisper-asr"; STATE="$LOGS/helper-launcher.state"; LLOG="$LOGS/helper-launcher.log"
HLOG="$R/run/helper/helper.log"
PASS=0; FAIL=0
ok() { PASS=$((PASS + 1)); echo "ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL $1"; [ -n "${2:-}" ] && printf '     %s\n' "$2"; }
check() { if eval "$2"; then ok "$1"; else bad "$1" "${3:-}"; fi; }
waitfor() { _i=0; while [ $_i -lt $(( $2 * 20 )) ]; do eval "$1" && return 0; sleep 0.05; _i=$((_i + 1)); done; return 1; }
# The owner's real helper may be running (it writes ~/Library/Logs/whisper-asr and helper-launcher.state on its own),
# and the real apps may be installed: snapshot only LaunchAgents + Applications, and compare whisper entries
# before/after (none NEW), instead of requiring none at all.
REAL_SNAP() { ls -lA "$HOME/Library/LaunchAgents" "$HOME/Applications" 2>/dev/null | cksum; }
REAL_WHISPER() { ls "$HOME/Library/LaunchAgents" "$HOME/Applications" 2>/dev/null | grep -i whisper | LC_ALL=C sort; }
REAL_BEFORE=$(REAL_SNAP)
REAL_WHISPER_BEFORE=$(REAL_WHISPER)

# fake launchd: KeepAlive{SuccessfulExit=false}, throttle 1 s; stops when $LD/unload exists
cat > "$LD/supervise.sh" <<'EOF'
#!/bin/sh
LD=$1; exe=$2; repo=$3; home=$4
while [ ! -f "$LD/unload" ]; do
  env -i PATH=/usr/bin:/bin:/usr/sbin:/sbin HOME="$home" "$exe" "$repo" >> "$LD/launchd.log" 2>&1 </dev/null &
  echo $! > "$LD/job.pid"; echo "spawn $!" >> "$LD/events"
  wait $!; rc=$?
  echo "exit $rc" >> "$LD/events"; rm -f "$LD/job.pid"
  [ "$rc" = 0 ] && break
  sleep 1
done
rm -f "$LD/sup.pid"
EOF
sup_start() {  # exe repo
  rm -f "$LD/unload"; : > "$LD/events"
  nohup /bin/sh "$LD/supervise.sh" "$LD" "$1" "$2" "$HOME_R" >/dev/null 2>&1 </dev/null & echo $! > "$LD/sup.pid"
}
sup_stop() { touch "$LD/unload"; j=$(cat "$LD/job.pid" 2>/dev/null); [ -n "$j" ] && kill -TERM "$j" 2>/dev/null
  waitfor '[ ! -f "$LD/sup.pid" ]' 10; }
job() { cat "$LD/job.pid" 2>/dev/null; }
child_of() { pgrep -P "$1" 2>/dev/null | head -n 1; }
helpers() {  # top-level helper processes only (not the helper's own forked subshells, e.g. `detect &`)
  ps -A -ww -o pid=,ppid=,command= | awk -v h="/bin/sh $HELPER run" 'index($0, h) && $0 !~ /awk/ { p[$1] = $2 } END { for (k in p) if (!(p[k] in p)) printf "%s ", k }'; }
nhelpers() { set -- $(helpers); echo $#; }
spawns() { grep -c '^spawn' "$LD/events" 2>/dev/null || echo 0; }
# state poller: records every distinct state the launcher writes
statelog() { : > "$W/states"; ( p=""; while [ -d "$W" ] && [ ! -f "$W/stop-poll" ]; do s=$(cat "$STATE" 2>/dev/null); [ "$s" != "$p" ] && { echo "$s" >> "$W/states"; p=$s; }; sleep 0.01; done ) & POLL=$!; }
statelog_end() { touch "$W/stop-poll"; wait "$POLL" 2>/dev/null; rm -f "$W/stop-poll"; ST=$(tr '\n' '|' < "$W/states" | sed -E 's/^(exited [0-9]+|stopped|missing|error)\|(checking|missing)/\2/'); }
cleanup() {
  touch "$LD/unload"
  for p in $(helpers); do kill -TERM "$p" 2>/dev/null; done
  for f in "$LD"/*.pid; do [ -f "$f" ] && kill "$(cat "$f")" 2>/dev/null; done
  [ -n "${POLL:-}" ] && kill "$POLL" 2>/dev/null
  pkill -f "$W/" 2>/dev/null; sleep 0.5; pkill -9 -f "$W/" 2>/dev/null
}
trap 'cleanup; rm -rf "$W"' EXIT

echo "== 1. start under the fake launchd"
statelog
sup_start "$EXE" "$R"
waitfor '[ "$(nhelpers)" = 1 ] && [ -s "$R/run/helper/alive" ]' 10
L=$(job); CH=$(child_of "$L")
check "start: one helper, the launcher's child, state 'running <child>'" \
  '[ "$(nhelpers)" = 1 ] && [ "$(helpers | tr -d " ")" = "$CH" ] && [ "$(cat "$STATE")" = "running $CH" ]' \
  "L=$L CH=$CH helpers=$(helpers) state=$(cat "$STATE" 2>/dev/null)"
check "start: helper cmdline is /bin/sh <repo>/worker/host-helper.sh run, cwd is the repo" \
  '[ "$(ps -p "$CH" -o command=)" = "/bin/sh $HELPER run" ] && [ "$(lsof -a -p "$CH" -d cwd -Fn | sed -n "s/^n//p")" = "$R" ]' \
  "$(ps -p "$CH" -o command=) cwd=$(lsof -a -p "$CH" -d cwd -Fn 2>/dev/null)"
check "start: helper log says started, launcher log says access ok" \
  'grep -q "helper: started (pid $CH" "$HLOG" && grep -q "Documents access ok" "$LLOG"'

echo "== 2. fd leak check"
lsof -p "$CH" -a -d 0-999 -F fn 2>/dev/null > "$W/child.fds"
FDS=$(awk '/^f/ {f=substr($0,2)} /^n/ {print f "=" substr($0,2)}' "$W/child.fds")
echo "$FDS" | sed 's/^/     child fd /'
ok_fds() {
  echo "$FDS" | while IFS= read -r l; do
    case "$l" in
      "0=/dev/null"|"1=$HLOG"|"2=$HLOG") ;;
      *"=$HELPER") ;;   # sh's own handle on the script it runs
      *) echo "unexpected $l"; return 1 ;;
    esac
  done
}
check "fd: the helper has only stdin=/dev/null, stdout/stderr=helper.log and its script (no launcher fds)" \
  'ok_fds >/dev/null && echo "$FDS" | grep -q "^0=/dev/null$" && echo "$FDS" | grep -q "^1=$HLOG$" && echo "$FDS" | grep -q "^2=$HLOG$"' \
  "$(ok_fds)"
check "fd: the helper holds nothing of the launcher's log/state, no kqueue/pipe/socket" \
  '! grep -q -e helper-launcher -e KQUEUE -e PIPE -e unix "$W/child.fds" && [ "$(lsof -p "$CH" -a -d 0-999 -F t 2>/dev/null | grep -c -e "^tKQUEUE" -e "^tPIPE" -e "^tunix")" = 0 ]'
lsof -p "$L" -a -d 0-999 -F fn 2>/dev/null > "$W/launcher.fds"
check "fd: the launcher keeps neither the probed helper script nor helper.log nor its own log open" \
  '! grep -qF -e "$HELPER" -e "$HLOG" -e "$LLOG" "$W/launcher.fds"' "$(cat "$W/launcher.fds")"
# a grandchild (the helper's action / detect) inherits nothing either: the worker it starts would keep logs open
GC=$(pgrep -P "$CH" | head -n 1)
[ -n "$GC" ] && echo "     (grandchild $GC: $(ps -p "$GC" -o command= 2>/dev/null))"

echo "== 3. TERM -> clean exit 0, no respawn"
kill -TERM "$L"
waitfor 'grep -q "^exit" "$LD/events"' 15
sleep 2.5
check "TERM: launcher exit 0, not respawned, helper gone, lock/pidfile/alive cleaned" \
  'grep -q "^exit 0$" "$LD/events" && [ "$(spawns)" = 1 ] && [ "$(nhelpers)" = 0 ] && [ ! -L "$R/run/helper.lock" ] && [ ! -e "$R/run/helper.pid" ] && [ ! -e "$R/run/helper/alive" ]' \
  "events=$(tr '\n' ' ' < "$LD/events") helpers=$(helpers)"
check "TERM: helper log says stopped; launcher log says forwarding 15 and status 0; state 'exited 0'" \
  'grep -q "helper: stopped" "$HLOG" && grep -q "forwarding signal 15 to the helper (pid $CH)" "$LLOG" && grep -q "the helper exited with status 0" "$LLOG" && [ "$(cat "$STATE")" = "exited 0" ]'
statelog_end
check "state transitions on a start/stop: [checking ->] running <pid> -> exited 0" '[ "$ST" = "checking|running $CH|exited 0|" ] || [ "$ST" = "running $CH|exited 0|" ]' "$ST"

echo "== 4. kill -9 the child -> launcher non-zero -> respawn"
sup_start "$EXE" "$R"
waitfor '[ "$(nhelpers)" = 1 ] && [ -s "$R/run/helper/alive" ]' 10
L=$(job); CH=$(child_of "$L")
statelog
kill -9 "$CH"
waitfor '[ "$(spawns)" = 2 ]' 10
check "kill -9 child: launcher exits 137 (128+9), the fake launchd respawns it" \
  'grep -q "^exit 137$" "$LD/events" && [ "$(spawns)" = 2 ] && grep -q "killed by signal 9; exiting 137" "$LLOG"' "$(tr '\n' ' ' < "$LD/events")"
waitfor '[ "$(nhelpers)" = 1 ] && [ "$(helpers | tr -d " ")" != "$CH" ]' 10
L2=$(job); CH2=$(child_of "$L2")
check "respawn: a new launcher + helper, it took over the dead owner's stale lock" \
  '[ "$L2" != "$L" ] && [ -n "$CH2" ] && [ "$(helpers | tr -d " ")" = "$CH2" ] && waitfor "[ \"\$(readlink \"$R/run/helper.lock\")\" = $CH2 ]" 8 && [ "$(cat "$STATE")" = "running $CH2" ]' \
  "L2=$L2 CH2=$CH2 helpers=$(helpers) lock=$(readlink "$R/run/helper.lock") state=$(cat "$STATE")"
statelog_end
check "state transitions on a crash: running <old> -> exited 137 -> checking -> running <new>" \
  'case "$ST" in *"exited 137|"*"running $CH2|") true ;; *) false ;; esac' "$ST"

echo "== 5. INT and HUP forwarding (the real helper)"
kill -INT "$L2"; waitfor '[ ! -f "$LD/sup.pid" ]' 15
check "INT: forwarded, the helper's trap stops it, launcher exits 0, no respawn" \
  '[ "$(tail -n 1 "$LD/events")" = "exit 0" ] && [ "$(nhelpers)" = 0 ] && grep -q "forwarding signal 2 to the helper (pid $CH2)" "$LLOG" && [ ! -L "$R/run/helper.lock" ]' \
  "$(tr '\n' ' ' < "$LD/events") $(helpers)"
sup_start "$EXE" "$R"
waitfor '[ "$(nhelpers)" = 1 ] && [ -s "$R/run/helper/alive" ]' 10
L=$(job); CH=$(child_of "$L")
kill -HUP "$L"; waitfor '[ ! -f "$LD/sup.pid" ]' 15
check "HUP: forwarded, the helper's HUP trap stops it cleanly: launcher 0, no respawn, lock released" \
  '[ "$(cat "$LD/events" | tr "\n" " ")" = "spawn $L exit 0 " ] && [ "$(nhelpers)" = 0 ] && grep -q "forwarding signal 1 to the helper (pid $CH)" "$LLOG" && [ ! -L "$R/run/helper.lock" ]' \
  "$(tr '\n' ' ' < "$LD/events") lock=$(readlink "$R/run/helper.lock" 2>/dev/null)"
ln -sfn 99998 "$R/run/helper.lock"   # a dead owner's lock (a crash) for the takeover check below
sup_start "$EXE" "$R"
waitfor '[ "$(nhelpers)" = 1 ] && [ -s "$R/run/helper/alive" ]' 10
check "after HUP: the next start takes the stale lock over" '[ "$(nhelpers)" = 1 ] && waitfor "[ \"\$(readlink \"$R/run/helper.lock\")\" = \"\$(helpers | tr -d \" \")\" ]" 5'
# TERM then INT in quick succession: the first forwarded signal decides
L=$(job); kill -TERM "$L"; kill -INT "$L"; waitfor '[ ! -f "$LD/sup.pid" ]' 15
check "TERM+INT back to back: exit 0, no respawn" '[ "$(tail -n 1 "$LD/events")" = "exit 0" ] && [ "$(spawns)" = 1 ] && [ "$(nhelpers)" = 0 ]' "$(tr '\n' ' ' < "$LD/events")"

echo "== 6. a direct crash of the helper by a signal the launcher did not forward"
sup_start "$EXE" "$R"
waitfor '[ "$(nhelpers)" = 1 ] && [ -s "$R/run/helper/alive" ]' 10
L=$(job); CH=$(child_of "$L")
kill -HUP "$CH"   # someone else HUPs the helper directly
waitfor 'grep -q "^exit" "$LD/events"' 10; sleep 1.5
check "HUP sent to the helper directly (not via the launcher): its trap exits 0 = a stop, no respawn" \
  '[ "$(tail -n 1 "$LD/events")" = "exit 0" ] && [ "$(spawns)" = 1 ] && [ "$(nhelpers)" = 0 ]' "$(tr '\n' ' ' < "$LD/events")"
waitfor '[ ! -f "$LD/sup.pid" ]' 10; waitfor '[ "$(nhelpers)" = 0 ]' 10

echo "== 7. kill -9 the launcher itself (observation: AbandonProcessGroup keeps the helper)"
sup_start "$EXE" "$R"
waitfor '[ "$(nhelpers)" = 1 ] && [ -s "$R/run/helper/alive" ]' 10
L=$(job); CH=$(child_of "$L")
kill -9 "$L"
waitfor '[ "$(spawns)" = 2 ] && grep -q "^exit 0$" "$LD/events"' 15
check "launcher SIGKILLed: respawned once; the new launcher's helper refuses next to the orphan (exit 0); still one helper" \
  'grep -q "^exit 137$" "$LD/events" && [ "$(spawns)" = 2 ] && [ "$(tail -n 1 "$LD/events")" = "exit 0" ] && [ "$(nhelpers)" = 1 ] && [ "$(helpers | tr -d " ")" = "$CH" ]' \
  "$(tr '\n' ' ' < "$LD/events") helpers=$(helpers)"
echo "     note: the orphan helper ($CH) now runs unsupervised (state: $(cat "$STATE"))"
kill -TERM "$CH"; waitfor '[ "$(nhelpers)" = 0 ]' 10

echo "== 8. a missing repo -> exit 0, state missing, no respawn"
mv "$R" "$W/moved"
statelog
sup_start "$EXE" "$R"; waitfor '[ ! -f "$LD/sup.pid" ]' 10
statelog_end
check "missing: exit 0 once, state 'missing', no respawn, nothing created in the old place" \
  '[ "$(tr "\n" " " < "$LD/events" | sed "s/spawn [0-9]*/spawn/")" = "spawn exit 0 " ] && [ "$(cat "$STATE")" = missing ] && [ ! -e "$R" ] && grep -q "missing: $R/worker/host-helper.sh does not exist" "$LLOG"' \
  "$(tr '\n' ' ' < "$LD/events") state=$(cat "$STATE")"
check "missing: transitions checking -> missing" '[ "$ST" = "checking|missing|" ] || [ "$ST" = "missing|" ]' "$ST"
mkdir -p "$W/norepo/worker"   # repo exists but has no helper script
env -i HOME="$HOME_R" "$EXE" "$W/norepo/" >/dev/null 2>&1; rc=$?
check "repo without worker/host-helper.sh (trailing slash given): exit 0, missing, path normalized" \
  '[ "$rc" = 0 ] && [ "$(cat "$STATE")" = missing ] && grep -q "starting for $W/norepo; checking" "$LLOG"' "rc=$rc"
env -i HOME="$HOME_R" "$EXE" "/" >/dev/null 2>&1; rc=$?
check "repo '/': exit 0, missing" '[ "$rc" = 0 ] && [ "$(cat "$STATE")" = missing ]' "rc=$rc"
env -i HOME="$HOME_R" "$EXE" "$W/moved" extra >/dev/null 2>&1; rc=$?
check "two arguments: refused, exit 0, state error, no helper" '[ "$rc" = 0 ] && [ "$(cat "$STATE")" = error ] && [ "$(nhelpers)" = 0 ]' "rc=$rc"
env -i HOME="$HOME_R" "$EXE" "$(printf '%s\nx' "$W/moved")" >/dev/null 2>&1; rc=$?
check "a path with a newline: refused, exit 0, state error" '[ "$rc" = 0 ] && [ "$(cat "$STATE")" = error ]' "rc=$rc"
mv "$W/moved" "$R"
mkdir -p "$W/fileworker"; : > "$W/fileworker/worker"
env -i HOME="$HOME_R" "$EXE" "$W/fileworker" >/dev/null 2>&1; rc=$?
check "worker is a file (ENOTDIR): exit 0, missing" '[ "$rc" = 0 ] && [ "$(cat "$STATE")" = missing ]' "rc=$rc"
mkdir -p "$W/dirhelper/worker/host-helper.sh"
env -i HOME="$HOME_R" "$EXE" "$W/dirhelper" >/dev/null 2>&1; rc=$?
echo "     host-helper.sh is a directory: rc=$rc state=$(cat "$STATE")"
check "BUG: host-helper.sh is a directory: exit 0 (no respawn), not a crash" '[ "$rc" = 0 ]' "rc=$rc state=$(cat "$STATE")"

echo "== 9. log rotation at 512 KB"
rm -f "$LLOG" "$LLOG.1"
head -c 524288 /dev/zero | tr '\0' x > "$LLOG"
env -i HOME="$HOME_R" "$EXE" "$W/none" >/dev/null 2>&1
check "exactly 512 KB: the first line still goes to the old file (rotates only above 512 KB), the next one rotates" \
  '[ "$(head -c 4 "$LLOG.1")" = xxxx ] && [ "$(grep -c "launcher\[" "$LLOG.1")" = 1 ] && [ "$(grep -c "launcher\[" "$LLOG")" -ge 1 ]' \
  "log1=$(wc -c < "$LLOG.1" 2>/dev/null) lines1=$(grep -c "launcher\[" "$LLOG.1" 2>/dev/null)"
rm -f "$LLOG.1"; head -c 524289 /dev/zero | tr '\0' x > "$LLOG"
env -i HOME="$HOME_R" "$EXE" "$W/none" >/dev/null 2>&1
check "above 512 KB: the next line rotates to .1; the new log is small and has the new lines" \
  '[ -f "$LLOG.1" ] && [ "$(wc -c < "$LLOG.1")" -gt 524288 ] && [ "$(wc -c < "$LLOG")" -lt 4096 ] && grep -q "missing: $W/none" "$LLOG"' \
  "log=$(wc -c < "$LLOG" 2>/dev/null) log1=$(wc -c < "$LLOG.1" 2>/dev/null)"
head -c 600000 /dev/zero | tr '\0' y > "$LLOG"; echo old > "$LLOG.1"
env -i HOME="$HOME_R" "$EXE" "$W/none" >/dev/null 2>&1
check "rotation keeps exactly one old generation (.1 replaced, no .2); total stays bounded (~1 MB)" \
  '[ ! -e "$LLOG.2" ] && grep -q "^yyyy" "$LLOG.1" && ! grep -q "^old$" "$LLOG.1" && [ $(( $(wc -c < "$LLOG") + $(wc -c < "$LLOG.1") )) -lt 1100000 ]'
check "rotation mid-run: a run that rotates on its first line keeps logging to the new file" \
  '[ "$(grep -c "launcher\[" "$LLOG")" -ge 2 ]' "$(cat "$LLOG")"
# a log the launcher cannot write must not stop it
rm -f "$LLOG" "$LLOG.1"; mkdir "$LLOG"
sup_start "$EXE" "$R"; waitfor '[ "$(nhelpers)" = 1 ]' 10
check "unwritable launcher log (a directory): the helper still starts" '[ "$(nhelpers)" = 1 ] && [ "$(cut -d" " -f1 "$STATE")" = running ]'
sup_stop; waitfor '[ "$(nhelpers)" = 0 ]' 10; rmdir "$LLOG"
check "no state temp files left behind" '[ -z "$(ls -A "$LOGS" | grep "\.tmp\.")" ]' "$(ls -A "$LOGS")"

echo "== 10. TERM while the access check blocks (FIFO = the TCC prompt)"
mv "$HELPER" "$W/helper.saved"; mkfifo "$HELPER"
statelog
sup_start "$EXE" "$R"; sleep 0.7
L=$(job); kill -TERM "$L"; waitfor '[ ! -f "$LD/sup.pid" ]' 10
statelog_end
check "blocked check + TERM: checking -> stopped, exit 0, no respawn" \
  '[ "$ST" = "checking|stopped|" ] && [ "$(tail -n 1 "$LD/events")" = "exit 0" ] && [ "$(spawns)" = 1 ]' "$ST $(tr '\n' ' ' < "$LD/events")"
rm -f "$HELPER"; mv "$W/helper.saved" "$HELPER"

echo "== 11. installer with the real build.sh: hash-skip / rebuild / verify-fail"
cat > "$BIN/launchctl" <<'EOF'
#!/bin/sh
LD=${FAKE_LD:?}; echo "$*" >> "$LD/calls"
case "$1" in
  print) [ -f "$LD/loaded" ] || exit 113; echo "	state = running" ;;
  bootstrap) [ "$2" = "gui/$(id -u)" ] || exit 64; [ -f "$LD/loaded" ] && exit 5; cp "$3" "$LD/loaded"
    exe=$(plutil -extract ProgramArguments.0 raw -o - "$3"); repo=$(plutil -extract ProgramArguments.1 raw -o - "$3")
    home=$(plutil -extract EnvironmentVariables.HOME raw -o - "$3")
    rm -f "$LD/unload"; : > "$LD/events"
    nohup /bin/sh "$LD/supervise.sh" "$LD" "$exe" "$repo" "$home" >/dev/null 2>&1 </dev/null & echo $! > "$LD/sup.pid" ;;
  bootout) [ -f "$LD/loaded" ] || exit 3; rm -f "$LD/loaded"; touch "$LD/unload"
    j=$(cat "$LD/job.pid" 2>/dev/null); [ -n "$j" ] && kill -TERM "$j" 2>/dev/null
    i=0; while [ -f "$LD/sup.pid" ] && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done ;;
  *) echo "fake launchctl: refusing $*" >&2; exit 64 ;;
esac
EOF
chmod +x "$BIN/launchctl"
export FAKE_LD="$LD"
svc() { env HOME="$HOME_R" LAUNCHER_SIGN_ID=- HELPER_LAUNCHCTL="$BIN/launchctl" PATH="$BIN:$PATH" HELPER_TCC_WAIT=20 "$@" \
  sh "$R/scripts/install-helper-service.sh"; }
LAPP="$HOME_R/Applications/Whisper ASR Helper.app"; LEXE="$LAPP/Contents/MacOS/WhisperASRHelper"
BAPP="$R/dictate/mac/build.noindex/Whisper ASR Helper.app"
cdh() { codesign -dvvv "$1" 2>&1 | sed -n 's/^CDHash=//p'; }
fstamp() { stat -f '%i %m' "$1"; }
out=$(svc 2>&1); rc=$?
check "I1 first install: builds with swiftc (ad-hoc), installs into the scratch Applications, agent's helper running" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "build: ok" && echo "$out" | grep -q "installed $LAPP" && codesign --verify --strict "$LAPP" && waitfor "[ \$(nhelpers) = 1 ]" 10 && echo "$out" | grep -q "helper: running"' \
  "rc=$rc out=$out"
check "I1: installed cdhash = the build output's; state 'running <pid>'" \
  '[ "$(cdh "$LAPP")" = "$(cdh "$BAPP")" ] && [ "$(cut -d" " -f1 "$STATE")" = running ]'
I_STAMP=$(fstamp "$LEXE"); B_STAMP=$(fstamp "$BAPP/Contents/MacOS/WhisperASRHelper"); CDH1=$(cdh "$LAPP")
sleep 1.1
out=$(svc 2>&1); rc=$?
check "I2 reinstall, unchanged source: no build at all, installed bundle untouched (same inode/mtime/cdhash)" \
  '[ "$rc" = 0 ] && ! echo "$out" | grep -q "^  build:" && ! echo "$out" | grep -q "installed $LAPP" && [ "$(fstamp "$LEXE")" = "$I_STAMP" ] && [ "$(fstamp "$BAPP/Contents/MacOS/WhisperASRHelper")" = "$B_STAMP" ] && [ "$(cdh "$LAPP")" = "$CDH1" ]' \
  "rc=$rc out=$out"
check "I2: still exactly one helper" 'waitfor "[ \$(nhelpers) = 1 ]" 10' "$(helpers)"
# tamper the installed bundle's sealed resource: hash still matches, but it no longer verifies
echo junk >> "$LAPP/Contents/Info.plist"
out=$(svc 2>&1); rc=$?
check "I3 installed bundle no longer verifies (same hash): replaced from the up-to-date build output, no recompile" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "build: up to date" && echo "$out" | grep -q "installed $LAPP" && codesign --verify --strict "$LAPP" && [ "$(cdh "$LAPP")" = "$CDH1" ]' \
  "rc=$rc out=$out"
echo "// qa change" >> "$R/dictate/mac/helper-launcher/Sources/main.swift"
NEWH=$(sh "$R/dictate/mac/helper-launcher/build.sh" --print-hash)
out=$(svc 2>&1); rc=$?
check "I4 source changed: recompiled and replaced; installed source-hash is the new one" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "build: ok" && echo "$out" | grep -q "installed $LAPP" && [ "$(cat "$LAPP/Contents/Resources/source-hash")" = "$NEWH" ] && codesign --verify --strict "$LAPP" && waitfor "[ \$(nhelpers) = 1 ]" 10' \
  "rc=$rc out=$out"
check "I4: no temp copy left in Applications" '[ "$(ls -A "$HOME_R/Applications")" = "Whisper ASR Helper.app" ]' "$(ls -A "$HOME_R/Applications")"
# a build that produces a bundle which does not verify (corrupted code page after signing)
cat > "$W/bad-build.sh" <<EOF
#!/bin/sh
[ "\$1" = --print-hash ] && { echo bad-hash; exit 0; }
sh "$R/dictate/mac/helper-launcher/build.sh" --force "\$@" || exit 1
E="\$2/Whisper ASR Helper.app/Contents/MacOS/WhisperASRHelper"
printf 'Z' | dd of="\$E" bs=1 seek=20000 conv=notrunc 2>/dev/null
EOF
out=$(svc HELPER_LAUNCHER_BUILD="$W/bad-build.sh" 2>&1); rc=$?
check "I5 built bundle does not verify after the copy: ERROR said, no new bootstrap, a helper still serves" \
  'echo "$out" | grep -q "does not verify (codesign --verify --strict)" && [ "$(nhelpers)" = 1 ]' "rc=$rc out=$out"
echo "     I5: rc=$rc; plist still present: $([ -f "$HOME_R/Library/LaunchAgents/local.whisper-asr.helper.plist" ] && echo yes || echo no);" \
  "installed bundle verifies: $(codesign --verify --strict "$LAPP" >/dev/null 2>&1 && echo yes || echo no)"
env -i HOME="$W/h2" "$LEXE" "$W/none" >/dev/null 2>&1; brc=$?
echo "     I5: running the installed (broken) launcher directly: rc=$brc"
check "BUG: I5: the broken bundle is not left as what the plist will exec at the next login" \
  'codesign --verify --strict "$LAPP" >/dev/null 2>&1 || [ ! -f "$HOME_R/Library/LaunchAgents/local.whisper-asr.helper.plist" ]' \
  "plist points at $LEXE, which does not verify and exits $brc when run"
out=$(svc 2>&1); rc=$?
# (I5 fixed: the broken build never replaced the good launcher, so there is nothing to repair here)
check "I6 next normal install: the launcher I5 kept (verifies, current hash) is used as is, not reinstalled" \
  '[ "$rc" = 0 ] && codesign --verify --strict "$LAPP" && ! echo "$out" | grep -q "installed $LAPP" && waitfor "[ \$(nhelpers) = 1 ]" 10' "rc=$rc out=$out"
# I5's bad build is still the build output (it fails its own verify): rebuild it, so I9 starts from a current one
LAUNCHER_SIGN_ID=- sh "$R/dictate/mac/helper-launcher/build.sh" --out "$R/dictate/mac/build.noindex" >/dev/null 2>&1
cat > "$W/fail-build.sh" <<'EOF'
#!/bin/sh
[ "$1" = --print-hash ] && { echo other-hash; exit 0; }
echo "build: swiftc not found" >&2; exit 1
EOF
S_STAMP=$(fstamp "$LEXE")
out=$(svc HELPER_LAUNCHER_BUILD="$W/fail-build.sh" 2>&1); rc=$?
check "I7 rebuild fails with a verifying launcher installed: WARNING, kept untouched, agent reloaded with it" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "keeping the installed one" && [ "$(fstamp "$LEXE")" = "$S_STAMP" ] && echo "$out" | grep -q "enabled as a LaunchAgent" && waitfor "[ \$(nhelpers) = 1 ]" 10' \
  "rc=$rc out=$out"
out=$(env HOME="$HOME_R" HELPER_LAUNCHCTL="$BIN/launchctl" PATH="$BIN:$PATH" sh "$R/scripts/install-helper-service.sh" --remove 2>&1)
check "I8 --remove: no helper, launcher app and plist gone" \
  'waitfor "[ \$(nhelpers) = 0 ]" 10 && [ ! -e "$LAPP" ] && [ ! -e "$HOME_R/Library/LaunchAgents/local.whisper-asr.helper.plist" ]' "$out"
out=$(svc 2>&1); rc=$?
check "I9 install after --remove with the build output still current: copied without a recompile" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "build: up to date" && echo "$out" | grep -q "installed $LAPP" && waitfor "[ \$(nhelpers) = 1 ]" 10' "rc=$rc out=$out"
echo "== 12. concurrent installs (make up twice at once)"
echo "// qa change 2" >> "$R/dictate/mac/helper-launcher/Sources/main.swift"   # both see a changed launcher
svc > "$W/c1.out" 2>&1 & C1=$!
svc > "$W/c2.out" 2>&1 & C2=$!
wait "$C1"; rc1=$?; wait "$C2"; rc2=$?
check "concurrent: both installs exit 0, one of them waited for the other" \
  '[ "$rc1" = 0 ] && [ "$rc2" = 0 ] && cat "$W/c1.out" "$W/c2.out" | grep -q "another install is running"' \
  "rc1=$rc1 rc2=$rc2 $(cat "$W/c1.out" "$W/c2.out")"
check "concurrent: exactly one helper, one plist, a verifying launcher with the new hash, no .tmp/.old copies" \
  'waitfor "[ \$(nhelpers) = 1 ]" 10 && [ "$(ls -A "$HOME_R/Library/LaunchAgents")" = local.whisper-asr.helper.plist ] && codesign --verify --strict "$LAPP" && [ "$(cat "$LAPP/Contents/Resources/source-hash")" = "$(sh "$R/dictate/mac/helper-launcher/build.sh" --print-hash)" ] && [ "$(ls -A "$HOME_R/Applications")" = "Whisper ASR Helper.app" ]' \
  "helpers=$(helpers) agents=$(ls -A "$HOME_R/Library/LaunchAgents") apps=$(ls -A "$HOME_R/Applications")"
check "concurrent: the launcher was compiled once (the second install found it current)" \
  '[ "$(cat "$W/c1.out" "$W/c2.out" | grep -c "build: ok")" = 1 ]' "$(cat "$W/c1.out" "$W/c2.out" | grep build:)"
check "concurrent: the install lock is released" '[ ! -e "$LOGS/.install.lock" ]' "$(ls -A "$LOGS")"
mkdir -p "$LOGS/.install.lock"; echo 99997 > "$LOGS/.install.lock/pid"   # a dead holder (a killed make up)
out=$(svc 2>&1); rc=$?
check "stale install lock of a dead pid: taken over at once, install goes on" \
  '[ "$rc" = 0 ] && ! echo "$out" | grep -q "another install is running" && [ ! -e "$LOGS/.install.lock" ] && waitfor "[ \$(nhelpers) = 1 ]" 10' "rc=$rc $out"
svc > "$W/c3.out" 2>&1 & C3=$!
sleep 0.3
out=$(env HOME="$HOME_R" HELPER_LAUNCHCTL="$BIN/launchctl" PATH="$BIN:$PATH" sh "$R/scripts/install-helper-service.sh" --remove 2>&1); rrc=$?
wait "$C3"; rc3=$?
check "install + --remove at once: serialized, both 0, the end state is consistent (removed, or installed and running)" \
  '[ "$rc3" = 0 ] && [ "$rrc" = 0 ] && waitfor "{ [ ! -e \"$HOME_R/Library/LaunchAgents/local.whisper-asr.helper.plist\" ] && [ \$(nhelpers) = 0 ]; } || { [ -f \"$HOME_R/Library/LaunchAgents/local.whisper-asr.helper.plist\" ] && [ \$(nhelpers) = 1 ]; }" 10' \
  "rc3=$rc3 rrc=$rrc $(cat "$W/c3.out") | $out | helpers=$(helpers)"
env HOME="$HOME_R" HELPER_LAUNCHCTL="$BIN/launchctl" PATH="$BIN:$PATH" sh "$R/scripts/install-helper-service.sh" --remove >/dev/null 2>&1
waitfor '[ "$(nhelpers) " = "0 " ]' 10

echo "== safety"
check "safety: the fake launchctl only saw our label / gui domain" \
  '! grep -v -e "local.whisper-asr.helper" -e "^bootstrap gui/$(id -u) " "$LD/calls" | grep -q .' "$(cat "$LD/calls")"
check "safety: real ~/Library/LaunchAgents and ~/Applications unchanged" '[ "$(REAL_SNAP)" = "$REAL_BEFORE" ]'
check "safety: no NEW whisper entries in the real LaunchAgents / Applications" \
  '[ "$(REAL_WHISPER)" = "$REAL_WHISPER_BEFORE" ]' "before: $REAL_WHISPER_BEFORE | after: $(REAL_WHISPER)"
check "safety: no helper of this scratch repo left running" '[ "$(nhelpers)" = 0 ]' "$(helpers)"
echo "rehearsal: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
