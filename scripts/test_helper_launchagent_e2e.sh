#!/bin/sh
# G2-S0 end-to-end: the real scripts/install-helper-service.sh (Darwin branch) driving the real worker/host-helper.sh.
# scripts/test_install_helper_service.sh stubs the helper; this one stubs only launchd. Everything is scratch: a copy
# of scripts/ + worker/ (path with a space), its own HOME (so Library/LaunchAgents is scratch) and a fake launchctl
# (HELPER_LAUNCHCTL and first on PATH) that records calls and, on bootstrap, runs the plist's ProgramArguments
# (G2-S0b: the launcher + the repo root) under a KeepAlive{SuccessfulExit=false}-like supervisor with env -i PATH/HOME
# and the WorkingDirectory from the plist. On macOS the launcher is the real one (dictate/mac/helper-launcher, built
# ad-hoc into the scratch repo and installed into the scratch HOME's Applications), so its signal forwarding and exit
# status are what the fake launchd sees; elsewhere a stand-in that execs the helper. launchd is never asked anything
# and no helper outside the scratch copy is started, stopped or signalled.
# POSIX sh; macOS and the app image (HELPER_UNAME_S=Darwin there):   sh scripts/test_helper_launchagent_e2e.sh
set -u
REPO_SRC=$(cd "$(dirname "$0")/.." && pwd)
W=$(mktemp -d "${TMPDIR:-/tmp}/helper-e2e.XXXXXX"); W=$(cd "$W" && pwd)
R="$W/repo x"
HOME_R="$W/home"
LD="$W/launchd"
BIN="$W/bin"
mkdir -p "$R" "$HOME_R" "$LD" "$BIN"
(cd "$REPO_SRC" && tar -cf - scripts/install-helper-service.sh worker/*.sh dictate/mac/helper-launcher/build.sh \
  dictate/mac/helper-launcher/Sources) | tar -xf - -C "$R"
rm -f "$R/worker/dictate-install.sh"
# no worker/dictate-install.sh in the copy: publish_dictate is a no-op, nothing of the desktop is read
if [ "$(uname -s)" = Darwin ] && command -v swiftc >/dev/null 2>&1; then
  REAL_LAUNCHER=1; export LAUNCHER_SIGN_ID=-     # ad-hoc: never ask the login keychain from a test
else
  REAL_LAUNCHER=0
  [ "$(uname -s)" = Darwin ] || export HELPER_UNAME_S=Darwin
  # stand-in launcher (no swiftc here): the same state file, then exec the helper (so signals reach it directly)
  mkdir -p "$W/standin"
  cat > "$W/standin/build.sh" <<'EOF'
#!/bin/sh
[ "$1" = --print-hash ] && { echo standin-1; exit 0; }
A="$2/Whisper ASR Helper.app"; rm -rf "$A"; mkdir -p "$A/Contents/MacOS" "$A/Contents/Resources"
cat > "$A/Contents/MacOS/WhisperASRHelper" <<'L'
#!/bin/sh
S="$HOME/Library/Logs/whisper-asr/helper-launcher.state"; mkdir -p "${S%/*}"
[ -r "$1/worker/host-helper.sh" ] || { echo missing > "$S"; exit 0; }
cd "$1" || exit 0
mkdir -p run/helper; echo "running $$" > "$S"
exec /bin/sh "$1/worker/host-helper.sh" run >> "$1/run/helper/helper.log" 2>&1 </dev/null
L
chmod +x "$A/Contents/MacOS/WhisperASRHelper"; echo standin-1 > "$A/Contents/Resources/source-hash"
EOF
  export HELPER_LAUNCHER_BUILD="$W/standin/build.sh"
fi
perms() { stat -c %a "$1" 2>/dev/null || stat -f %Lp "$1"; }
sum() { cksum 2>/dev/null; }

PASS=0; FAIL=0
ok() { PASS=$((PASS + 1)); echo "ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL $1"; [ -n "${2:-}" ] && printf '     %s\n' "$2"; }
check() { if eval "$2"; then ok "$1"; else bad "$1" "${3:-}"; fi; }

cat > "$LD/supervise.sh" <<'EOF'
#!/bin/sh
# fake launchd job: RunAtLoad + KeepAlive{SuccessfulExit=false} + ThrottleInterval (1 s here)
W=$1; P="$W/loaded"
x() {  # plutil when present, else the plain <string> after the key / the n-th string of ProgramArguments
  if command -v plutil >/dev/null 2>&1; then plutil -extract "$1" raw -o - "$P"; return; fi
  case "$1" in
    ProgramArguments.*) awk -v n="${1#*.}" '/<key>ProgramArguments<\/key>/ {a=1; next} a && /<string>/ {
        if (i++ == n) { sub(/.*<string>/, ""); sub(/<\/string>.*/, ""); print; exit } }' "$P" ;;
    *) k=${1##*.}; sed -n "/<key>$k<\/key>/{n;s/.*<string>\(.*\)<\/string>.*/\1/p;}" "$P" ;;
  esac | sed -e 's/&lt;/</g' -e 's/&gt;/>/g' -e 's/&amp;/\&/g'
}
exe=$(x ProgramArguments.0); repo=$(x ProgramArguments.1); wd=$(x WorkingDirectory)
path=$(x EnvironmentVariables.PATH); home=$(x EnvironmentVariables.HOME); log=$(x StandardOutPath)
mkdir -p "${log%/*}"
while [ -f "$P" ]; do
  env -i PATH="$path" HOME="$home" /bin/sh -c 'cd "$1" && exec "$2" "$3"' _ "$wd" "$exe" "$repo" >> "$log" 2>&1 </dev/null &
  echo $! > "$W/job.pid"; echo "spawn $!" >> "$W/events"
  wait $!; rc=$?
  echo "$rc" > "$W/last"; echo "exit $rc" >> "$W/events"; rm -f "$W/job.pid"
  [ "$rc" = 0 ] && break
  sleep 1
done
EOF
cat > "$BIN/launchctl" <<'EOF'
#!/bin/sh
W=${FAKE_LD:?}; echo "$*" >> "$W/calls"
L=local.whisper-asr.helper; D="gui/$(id -u)"
alive() { [ -f "$W/$1" ] && kill -0 "$(cat "$W/$1")" 2>/dev/null; }
term_job() { if alive job.pid; then j=$(cat "$W/job.pid"); kill -TERM "$j"; i=0; while kill -0 "$j" 2>/dev/null && [ $i -lt 100 ]; do sleep 0.1; i=$((i+1)); done; fi; }
case "$1" in
  print)
    [ "$2" = "$D/$L" ] && [ -f "$W/loaded" ] || { echo "Could not find service \"$L\" in domain" >&2; exit 113; }
    echo "$D/$L = {"
    if alive job.pid; then echo "	state = running"; echo "	pid = $(cat "$W/job.pid")"; else echo "	state = not running"; fi
    [ -f "$W/last" ] && echo "	last exit code = $(cat "$W/last")"
    echo "}" ;;
  bootstrap)
    [ "$2" = "$D" ] || exit 64
    if [ -f "$W/fail_bootstrap" ]; then echo "Bootstrap failed: 5: Input/output error" >&2; exit 5; fi
    [ -f "$W/loaded" ] && { echo "Bootstrap failed: 5: Input/output error" >&2; exit 5; }
    cp "$3" "$W/loaded"
    # no nohup (here or in kickstart): it would start the job with HUP ignored, and sh cannot trap an ignored signal
    /bin/sh "$W/supervise.sh" "$W" >/dev/null 2>&1 </dev/null & echo $! > "$W/sup.pid" ;;
  bootout)
    [ "$2" = "$D/$L" ] && [ -f "$W/loaded" ] || { echo "Boot-out failed: 3: No such process" >&2; exit 3; }
    rm -f "$W/loaded"; term_job
    i=0; while alive sup.pid && [ $i -lt 30 ]; do sleep 0.1; i=$((i+1)); done   # it records the exit, sees "not loaded", leaves
    alive sup.pid && kill "$(cat "$W/sup.pid")"; rm -f "$W/sup.pid" "$W/job.pid" ;;
  kickstart)
    [ -f "$W/loaded" ] || exit 113
    alive sup.pid && kill "$(cat "$W/sup.pid")"; term_job
    /bin/sh "$W/supervise.sh" "$W" >/dev/null 2>&1 </dev/null & echo $! > "$W/sup.pid" ;;
  *) echo "fake launchctl: refusing $*" >&2; exit 64 ;;
esac
EOF
chmod +x "$BIN/launchctl"
export FAKE_LD="$LD"
PLIST="$HOME_R/Library/LaunchAgents/local.whisper-asr.helper.plist"
HELPER="$R/worker/host-helper.sh"
svc() { env HOME="$HOME_R" HELPER_LAUNCHCTL="$BIN/launchctl" PATH="$BIN:$PATH" HELPER_HANDOVER_WAIT="${WAIT:-60}" \
  sh "$R/scripts/install-helper-service.sh" "$@"; }
hlp() { env HOME="$HOME_R" PATH="$BIN:$PATH" sh "$HELPER" "$@"; }
helpers() {  # top-level helper processes only (not the helper's own forked subshells, e.g. the start-up `detect &`)
  ps -A -ww -o pid=,ppid=,command= | awk -v h="$HELPER run" 'index($0, h) && $0 !~ /awk/ { p[$1] = $2 }
    END { for (k in p) if (!(p[k] in p)) print k }' | sort -n | tr '\n' ' '; }
nhelpers() { set -- $(helpers); echo $#; }
wait_n() { i=0; while [ $i -lt "$(( $2 * 10 ))" ]; do [ "$(nhelpers)" = "$1" ] && return 0; sleep 0.1; i=$((i+1)); done; return 1; }
job_pid() { cat "$LD/job.pid" 2>/dev/null; }
agent_pid() {  # the agent's helper: the job itself (stand-in: exec) or the launcher's `host-helper.sh run` child
  _j=$(job_pid); [ -n "$_j" ] || return 0
  if ps -p "$_j" -o command= 2>/dev/null | grep -qF "$HELPER run"; then echo "$_j"; return; fi
  ps -A -ww -o pid=,ppid=,command= | awk -v j="$_j" -v h="$HELPER run" '$2 == j && index($0, h) { print $1; exit }'
}
LAPP="$HOME_R/Applications/Whisper ASR Helper.app"
LSTATE="$HOME_R/Library/Logs/whisper-asr/helper-launcher.state"
reqdir="$R/run/helper/requests"; stdir="$R/run/helper/status"
status_of() { sed -n 's/.*"id": "[^"]*", "action": "[^"]*", "status": "\([a-z]*\)".*/\1/p' "$stdir/$1.json" 2>/dev/null; }
wait_status() { i=0; while [ $i -lt "$(( $3 * 10 ))" ]; do [ "$(status_of "$1")" = "$2" ] && return 0; sleep 0.1; i=$((i+1)); done; return 1; }
req() { mkdir -p "$reqdir"; printf '{"id": "%s", "action": "%s"}\n' "$1" "$2" > "$reqdir/$1.json.tmp"; mv "$reqdir/$1.json.tmp" "$reqdir/$1.json"; }
cleanup() {
  [ -f "$LD/loaded" ] && "$BIN/launchctl" bootout "gui/$(id -u)/local.whisper-asr.helper" >/dev/null 2>&1
  for p in $(helpers); do kill "$p" 2>/dev/null; done
  for f in "$LD"/*.pid; do [ -f "$f" ] && kill "$(cat "$f")" 2>/dev/null; done
}
trap 'cleanup; rm -rf "$W"' EXIT
REAL_LA_BEFORE=$(ls -la "$HOME/Library/LaunchAgents" 2>/dev/null | sum)
REAL_APPS_BEFORE=$(ls -A "$HOME/Applications" 2>/dev/null | sum)   # names only: ls -l shows the year for old dates

# 1. handover from an ad-hoc helper (POLL=4 so a request written after an iteration stays queued during the stop)
env HELPER_POLL_SEC=4 HOME="$HOME_R" sh "$HELPER" start >/dev/null
wait_n 1 5; ADHOC=$(helpers | tr -d ' ')
sleep 4.5                                   # past an iteration: the ad-hoc helper is now in its 4 s sleep
req queuedreq01 detect
out=$(svc 2>&1); rc=$?
AG=$(agent_pid)
check "handover: install rc 0, enabled as a LaunchAgent" '[ "$rc" = 0 ] && echo "$out" | grep -q "enabled as a LaunchAgent"' "rc=$rc $out"
check "handover: the ad-hoc helper ($ADHOC) is gone" '! kill -0 "$ADHOC" 2>/dev/null'
check "handover: exactly one helper, and it is the agent's job" 'wait_n 1 3 && [ "$(helpers | tr -d " ")" = "$AG" ]' "helpers=$(helpers) agent=$AG"
check "handover: the queued request is handled by the new helper (done)" 'wait_status queuedreq01 done 10' "status=$(status_of queuedreq01) $(ls "$reqdir" "$stdir" 2>&1)"
check "handover: plist is 0644 (and lints where plutil exists)" '[ "$(perms "$PLIST")" = 644 ] && { ! command -v plutil >/dev/null 2>&1 || plutil -lint "$PLIST" >/dev/null; }'
check "handover: pidfile and lock name the agent's helper" '[ "$(cat "$R/run/helper.pid")" = "$AG" ] && [ "$(readlink "$R/run/helper.lock")" = "$AG" ]'
check "launcher: installed in the scratch HOME's Applications; the plist runs it with the repo root, from HOME" \
  '[ -x "$LAPP/Contents/MacOS/WhisperASRHelper" ] && grep -q "<string>$LAPP/Contents/MacOS/WhisperASRHelper</string>" "$PLIST" && grep -A1 "<key>WorkingDirectory</key>" "$PLIST" | grep -q "<string>$HOME_R</string>"' \
  "$(cat "$PLIST")"
check "launcher: its state names the helper it runs; the helper writes run/helper/helper.log" \
  '{ [ "$(cat "$LSTATE")" = "running $AG" ] || [ "$REAL_LAUNCHER" = 0 ]; } && grep -q "helper: started (pid $AG" "$R/run/helper/helper.log"' \
  "state=$(cat "$LSTATE" 2>/dev/null) $(tail -3 "$R/run/helper/helper.log")"
if [ "$REAL_LAUNCHER" = 1 ]; then
  check "real launcher: the launchd job is the signed launcher, the helper is its child" \
    '[ "$(job_pid)" != "$AG" ] && ps -p "$(job_pid)" -o command= | grep -q "Whisper ASR Helper.app/Contents/MacOS/WhisperASRHelper $R" && codesign --verify --strict "$LAPP"' \
    "job=$(job_pid) helper=$AG $(ps -p "$(job_pid)" -o command= 2>/dev/null)"
fi

cp -R "$LAPP" "$W/launcher.saved"   # for case 11, after --remove has taken the launcher away

# 2. an ad-hoc start next to the agent's helper refuses; still one
out=$(hlp start 2>&1)
check "ad-hoc start next to the agent: refused, still one helper" 'echo "$out" | grep -q "already running" && sleep 1 && [ "$(nhelpers)" = 1 ]' "$out $(helpers)"

# 3. reinstall idempotent
cp "$PLIST" "$W/plist.1"; : > "$LD/calls"
out=$(svc 2>&1); rc=$?
AG2=$(agent_pid)
check "reinstall: rc 0, same plist, bootout before bootstrap" \
  '[ "$rc" = 0 ] && cmp -s "$PLIST" "$W/plist.1" && grep -n "" "$LD/calls" | grep -E "bootout|bootstrap" | head -2 | tr "\n" " " | grep -q "bootout.*bootstrap"' "rc=$rc $(cat "$LD/calls") $out"
check "reinstall: exactly one helper, a new pid" 'wait_n 1 3 && [ "$AG2" != "$AG" ] && [ "$(helpers | tr -d " ")" = "$AG2" ]' "helpers=$(helpers) old=$AG new=$AG2"
check "reinstall: the old agent helper exited 0 (no KeepAlive respawn loop)" 'grep -q "^exit 0$" "$LD/events"' "$(cat "$LD/events")"
for k in 1 2; do svc >/dev/null 2>&1; done
check "reinstall x2 more: still exactly one helper, one plist" 'wait_n 1 3 && [ "$(ls "$HOME_R/Library/LaunchAgents" | wc -l | tr -d " ")" = 1 ]' "$(helpers)"

# 4. --status
out=$(svc --status 2>&1)
check "--status: loaded, state running, helper running with the agent's pid" \
  'echo "$out" | grep -q "(loaded)" && echo "$out" | grep -q "state = running" && echo "$out" | grep -q "helper: running (pid $(agent_pid))"' "$out"

# 5. crash -> KeepAlive restarts, the restarted run takes over the stale lock and frozen heartbeat
AG=$(agent_pid); kill -9 "$AG"
check "crash: the launcher passes a non-zero status to launchd (128+9 with the real one)" \
  'sleep 0.5; if [ "$REAL_LAUNCHER" = 1 ]; then grep -q "^exit 137$" "$LD/events"; else grep -qE "^exit [1-9][0-9]*$" "$LD/events"; fi' "$(cat "$LD/events")"
check "crash: launchd restarts it, exactly one helper with a new pid" \
  'sleep 1.5; wait_n 1 10 && [ "$(helpers | tr -d " ")" != "$AG" ] && sleep 6 && [ "$(nhelpers)" = 1 ] && [ "$(readlink "$R/run/helper.lock")" = "$(agent_pid)" ]' \
  "helpers=$(helpers) events=$(tr '\n' ' ' < "$LD/events") log=$(tail -5 "$R/run/helper/helper.log")"

# 6. lost pidfile: status and --stop still find the helper (lock owner), and it stops cleanly
AG=$(agent_pid); rm -f "$R/run/helper.pid"
out=$(hlp status 2>&1)
check "lost pidfile: status still reports the running helper" 'echo "$out" | grep -q "helper: running (pid $AG)"' "$out"
rm -f "$R/run/helper.pid"; : > "$LD/events"
out=$(svc --stop 2>&1); rc=$?
check "lost pidfile: --stop stops it, rc 0" '[ "$rc" = 0 ] && wait_n 0 10' "rc=$rc $out $(helpers)"
check "--stop: clean exit 0, not respawned, agent still loaded, plist kept" \
  'sleep 2; [ "$(nhelpers)" = 0 ] && grep -q "^exit 0$" "$LD/events" && ! grep -q spawn "$LD/events" && [ -f "$LD/loaded" ] && [ -f "$PLIST" ]' "events=$(cat "$LD/events") $(helpers)"
check "--stop: no lock, pidfile or heartbeat left" '[ ! -L "$R/run/helper.lock" ] && [ ! -e "$R/run/helper.pid" ] && [ ! -e "$R/run/helper/alive" ]'
out=$(svc --status 2>&1)
check "--status after --stop: loaded, not running, last exit 0, helper stopped" \
  'echo "$out" | grep -q "state = not running" && echo "$out" | grep -q "last exit code = 0" && echo "$out" | grep -q "helper: stopped"' "$out"
out=$(svc 2>&1); rc=$?
check "install after --stop (make down; make up): one helper again" '[ "$rc" = 0 ] && wait_n 1 5' "rc=$rc $out"

# 6b. W1: a HUP to the job (logout, launchd) reaches the helper through the launcher: a clean stop, not a crash
AG=$(agent_pid); : > "$LD/events"
kill -HUP "$(job_pid)"
check "HUP: the helper exits cleanly (0), is not respawned, lock/pidfile/heartbeat cleaned" \
  'wait_n 0 10 && sleep 1.5 && grep -q "^exit 0$" "$LD/events" && ! grep -q spawn "$LD/events" && [ ! -L "$R/run/helper.lock" ] && [ ! -e "$R/run/helper.pid" ] && [ ! -e "$R/run/helper/alive" ]' \
  "events=$(cat "$LD/events") $(helpers) $(tail -3 "$R/run/helper/helper.log")"
check "HUP: the helper's own on_term ran (it logged stopped)" 'tail -3 "$R/run/helper/helper.log" | grep -q "helper: stopped"' "$(tail -3 "$R/run/helper/helper.log")"

# 7. a busy helper is waited for (its action finishes, not cancelled); then too-busy leaves it alone
svc --remove >/dev/null 2>&1; wait_n 0 5
cat > "$W/slow-setup.sh" <<'EOF'
#!/bin/sh
case "$1" in worker-start) sleep 6; echo started ;; info) echo app_env_exists=1 ;; esac
exit 0
EOF
env HELPER_SETUP_SH="$W/slow-setup.sh" HOME="$HOME_R" sh "$HELPER" start >/dev/null
wait_n 1 5; ADHOC=$(helpers | tr -d ' ')
req busyaction1 start; wait_status busyaction1 running 5
out=$(WAIT=30 svc 2>&1); rc=$?
check "busy: the installer waited for the running action" 'echo "$out" | grep -q "an action is running; waiting up to 30s"' "$out"
check "busy: the action finished (done, not cancelled)" '[ "$(status_of busyaction1)" = done ]' "status=$(status_of busyaction1)"
check "busy: then handed over; exactly one helper, the agent's" '[ "$rc" = 0 ] && ! kill -0 "$ADHOC" 2>/dev/null && wait_n 1 5 && [ "$(helpers | tr -d " ")" = "$(agent_pid)" ]' "rc=$rc $(helpers) $out"
svc --remove >/dev/null 2>&1; wait_n 0 5
env HELPER_SETUP_SH="$W/slow-setup.sh" HOME="$HOME_R" sh "$HELPER" start >/dev/null
wait_n 1 5; ADHOC=$(helpers | tr -d ' ')
req busyaction2 start; wait_status busyaction2 running 5; : > "$LD/calls"
out=$(WAIT=1 svc 2>&1); rc=$?
check "still busy: rc 0, warning, ad-hoc left alone, nothing bootstrapped, plist written" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "an action is still running" && kill -0 "$ADHOC" && ! grep -q bootstrap "$LD/calls" && [ -f "$PLIST" ]' "rc=$rc $out $(cat "$LD/calls")"
check "still busy: its action still completes" 'wait_status busyaction2 done 10' "status=$(status_of busyaction2)"
# a stale "running" status file from a crashed runner must not count as busy
printf '{"id": "staleaction1", "action": "setup", "status": "running", "steps": [], "error": null}\n' > "$stdir/staleaction1.json"
out=$(WAIT=30 svc 2>&1); rc=$?
check "stale running status (no live _action): no wait, handover" '[ "$rc" = 0 ] && ! echo "$out" | grep -q "waiting up to" && ! kill -0 "$ADHOC" 2>/dev/null && wait_n 1 5' "rc=$rc $out"

# 8. failure path: bootstrap keeps failing -> the ad-hoc helper is restored
svc --remove >/dev/null 2>&1; wait_n 0 5
hlp start >/dev/null; wait_n 1 5; ADHOC=$(helpers | tr -d ' ')
touch "$LD/fail_bootstrap"
out=$(svc 2>&1); rc=$?
rm -f "$LD/fail_bootstrap"
check "bootstrap fails: an ad-hoc helper is running again (exactly one), rc 0, ERROR said" \
  '[ "$rc" = 0 ] && wait_n 1 5 && [ "$(helpers | tr -d " ")" != "$ADHOC" ] && echo "$out" | grep -q "started an ad-hoc helper instead" && [ ! -f "$LD/loaded" ]' "rc=$rc $out $(helpers)"
out=$(svc 2>&1); rc=$?
check "and the next install hands that one over: one helper, the agent's" '[ "$rc" = 0 ] && wait_n 1 5 && [ "$(helpers | tr -d " ")" = "$(agent_pid)" ]' "rc=$rc $out"

# 9. --remove
out=$(svc --remove 2>&1); rc=$?
check "--remove: rc 0, no helper, not loaded, plist and launcher app gone" '[ "$rc" = 0 ] && wait_n 0 5 && [ ! -f "$LD/loaded" ] && [ ! -e "$PLIST" ] && [ ! -e "$LAPP" ]' "rc=$rc $out"
out=$(svc --remove 2>&1); rc=$?
check "--remove again: rc 0" '[ "$rc" = 0 ]'
out=$(svc --status 2>&1)
check "--status: not installed, helper stopped" 'echo "$out" | grep -q "not installed as a LaunchAgent" && echo "$out" | grep -q "helper: stopped"' "$out"

# 10. N1 reboot: a stale lock (and pidfile) naming the new run's own pid -> it starts
rm -f "$R/run/helper/alive"
env HOME="$HOME_R" sh -c 'ln -sfn $$ "$1/run/helper.lock"; echo $$ > "$1/run/helper.pid"; exec /bin/sh "$2" run' _ "$R" "$HELPER" >/dev/null 2>&1 &
NP=$!
check "N1: a lock naming our own pid is ours: the helper runs" 'sleep 2.5; kill -0 "$NP" 2>/dev/null && [ "$(helpers | tr -d " ")" = "$NP" ] && [ -s "$R/run/helper/alive" ]' "$(helpers) $(tail -3 "$R/run/helper/helper.log")"
hlp stop >/dev/null; wait_n 0 5
# stale lock naming a dead pid, a fresh-but-frozen heartbeat (power loss right after a beat)
ln -sfn 99999 "$R/run/helper.lock"; date +%s > "$R/run/helper/alive"
out=$(hlp start 2>&1)
check "reboot with a dead owner's lock + frozen heartbeat: start goes ahead, one helper" 'sleep 7; [ "$(nhelpers)" = 1 ]' "$out $(helpers)"
hlp stop >/dev/null; wait_n 0 5

# 11. W1: a bootout right after the bootstrap (TERM while `run` waits in its guards) is a clean exit 0
mkdir -p "$HOME_R/Library/LaunchAgents" "$HOME_R/Applications"; cp "$W/plist.1" "$PLIST"
cp -R "$W/launcher.saved" "$LAPP"
date +%s > "$R/run/helper/alive"           # fresh but frozen: `run` sits in heartbeat_live for up to 5 s
: > "$LD/events"
"$BIN/launchctl" bootstrap "gui/$(id -u)" "$PLIST" >/dev/null 2>&1
sleep 0.8
"$BIN/launchctl" bootout "gui/$(id -u)/local.whisper-asr.helper" >/dev/null 2>&1
check "W1: the job TERMed in its guards exited 0, nothing left running, no lock" \
  'wait_n 0 5 && grep -q "^exit 0$" "$LD/events" && ! grep -qE "^exit [1-9]" "$LD/events" && [ ! -L "$R/run/helper.lock" ]' "$(cat "$LD/events")"
rm -rf "$PLIST" "$R/run/helper/alive" "$LAPP"

# safety
check "safety: the real ~/Library/LaunchAgents listing unchanged" '[ "$(ls -la "$HOME/Library/LaunchAgents" 2>/dev/null | sum)" = "$REAL_LA_BEFORE" ]'
check "safety: the real ~/Applications listing unchanged" '[ "$(ls -A "$HOME/Applications" 2>/dev/null | sum)" = "$REAL_APPS_BEFORE" ]'

check "safety: the fake launchctl only ever saw gui/$(id -u) for our label" '! grep -v "local.whisper-asr.helper\|^bootstrap gui/$(id -u) " "$LD/calls" | grep -q .' "$(cat "$LD/calls")"
echo "helper-launchagent-e2e: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
