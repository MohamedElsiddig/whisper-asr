#!/bin/sh
# Tests for the macOS branch of scripts/install-helper-service.sh (G2-S0: the host helper as a LaunchAgent).
# POSIX sh; runs on macOS sh and in the app image (HELPER_UNAME_S=Darwin forces the branch on Linux).
#   sh scripts/test_install_helper_service.sh
# Everything is a scratch copy: its own ROOT (a recorder stub helper, so no real helper is started or stopped), its
# own HOME (the plist lands in <scratch>/Library/LaunchAgents) and a stub `launchctl` first on PATH, so the owner's
# launchd is never asked to bootstrap or boot out anything. `plutil -lint` runs on the scratch plist when present.
set -u
SRC=$(cd "$(dirname "$0")" && pwd)/install-helper-service.sh
T=$(mktemp -d "${TMPDIR:-/tmp}/helper-svc-test.XXXXXX")
T=$(cd "$T" && pwd)   # the installer resolves its ROOT with pwd; a TMPDIR ending in / would otherwise give //
cleanup() {  # the stub helpers are real `sleep`s: never leave one behind
  for f in "$T"/launchd/*.pid; do [ -f "$f" ] && kill "$(cat "$f")" 2>/dev/null; done
  rm -rf "$T"
}
trap cleanup EXIT
PASS=0; FAIL=0
ok() { PASS=$((PASS + 1)); echo "ok   $1"; }
bad() { FAIL=$((FAIL + 1)); echo "FAIL $1"; [ -n "${2:-}" ] && echo "     $2"; }
check() { if eval "$2"; then ok "$1"; else bad "$1" "${3:-}"; fi; }   # test code only: fixed expressions
has() { grep -q -- "$2" "$1" 2>/dev/null; }
count() { grep -c -- "$2" "$1" 2>/dev/null || true; }

# A repo path with a space and an ampersand: the plist must escape it and still name the right files.
REPO="$T/my repo & co"
HOME_S="$T/home"
BIN="$T/bin"
mkdir -p "$REPO/scripts" "$REPO/worker" "$HOME_S" "$BIN" "$T/launchd"
cp "$SRC" "$REPO/scripts/"
# Stub helper and stub launchctl share one fake world in $FAKE_LAUNCHD: adhoc.pid (a helper from `host-helper.sh
# start`), agent.pid (the one launchd started), loaded (the bootstrapped plist). Each "helper" is a real `sleep`, so
# "exactly one helper" is checked against live processes. Markers: no-start (the agent's run never comes up),
# stuck (stop does not stop it), no-adhoc (`start` cannot start one), fails (bootstrap fails N more times),
# sticky (bootout does not unload the agent), deny (the launcher is refused Documents access: state "denied", no
# helper), tcc (holds N: the launcher waits N s on the Documents prompt, then the helper starts).
# The launcher build is a stub too (HELPER_LAUNCHER_BUILD): $T/launcher.hash is its source hash, build-fails fails it.
cat > "$REPO/worker/host-helper.sh" <<'EOF'
#!/bin/sh
echo "helper $*" >> "${FAKE_HELPER_CALLS:?}"
W=${FAKE_LAUNCHD:?}
alive() { [ -f "$W/$1" ] && kill -0 "$(cat "$W/$1")" 2>/dev/null; }
case "$1" in
  status)
    if alive adhoc.pid; then echo "helper: running (pid $(cat "$W/adhoc.pid"))"
    elif alive agent.pid; then echo "helper: running (pid $(cat "$W/agent.pid"))"
    else echo "helper: stopped"; fi ;;
  stop)   # like the real stop: the pidfile goes even when the process does not (stuck keeps it in stuck.pid)
    if [ -f "$W/stuck" ]; then for f in adhoc.pid agent.pid; do [ -f "$W/$f" ] && mv "$W/$f" "$W/stuck.pid"; done; exit 0; fi
    for f in adhoc.pid agent.pid; do alive "$f" && kill "$(cat "$W/$f")"; rm -f "$W/$f"; done ;;
  start)
    [ -f "$W/no-adhoc" ] && exit 0
    alive adhoc.pid || alive agent.pid || { sleep 300 >/dev/null 2>&1 </dev/null & echo $! > "$W/adhoc.pid"; } ;;
  _action)   # an action runner: `ps` shows "sh <repo>/worker/host-helper.sh _action <id> <action>" like the real one
    trap 'kill $! 2>/dev/null; exit 0' TERM; sleep 300 & wait ;;
esac
exit 0
EOF
cat > "$BIN/launchctl" <<'EOF'
#!/bin/sh
echo "$*" >> "${FAKE_LAUNCHCTL_CALLS:?}"
W=${FAKE_LAUNCHD:?}
alive() { [ -f "$W/$1" ] && kill -0 "$(cat "$W/$1")" 2>/dev/null; }
case "$1" in
  print) [ -f "$W/loaded" ] || exit 113
    if alive agent.pid || alive job.pid; then echo "	state = running"; else echo "	state = not running"; fi
    alive agent.pid && echo "	pid = $(cat "$W/agent.pid")"; exit 0 ;;
  bootstrap)
    n=$(cat "$W/fails" 2>/dev/null || echo 0)
    if [ "$n" -gt 0 ]; then echo $((n - 1)) > "$W/fails"; echo "Bootstrap failed: 5: Input/output error" >&2; exit 5; fi
    [ -f "$W/loaded" ] && { echo "Bootstrap failed: 37: already loaded" >&2; exit 37; }
    cp "$3" "$W/loaded"
    S="$HOME/Library/Logs/whisper-asr/helper-launcher.state"; mkdir -p "${S%/*}"
    # RunAtLoad: the launcher, then the plist's `host-helper.sh run`, which refuses (exit 0) next to a live helper
    if [ -f "$W/deny" ]; then echo denied > "$S"
    elif [ -f "$W/end-at-once" ]; then cat "$W/end-at-once" > "$S"      # W3: "exited <rc>" / "stopped", no helper
    elif [ -f "$W/stale-exit" ]; then   # W3: an old instance's "exited 0" while launchd already runs the new job
      echo "exited 0" > "$S"; sleep 300 >/dev/null 2>&1 </dev/null & echo $! > "$W/job.pid"
      ( sleep 2; sleep 300 >/dev/null 2>&1 </dev/null & echo $! > "$W/agent.pid"; echo "running $!" > "$S" ) >/dev/null 2>&1 </dev/null &
    elif [ -f "$W/tcc" ]; then
      echo checking > "$S"
      ( sleep "$(cat "$W/tcc")"; [ -f "$W/loaded" ] || exit 0; alive adhoc.pid && { echo "exited 0" > "$S"; exit 0; }
        sleep 300 >/dev/null 2>&1 </dev/null & echo $! > "$W/agent.pid"; echo "running $!" > "$S" ) >/dev/null 2>&1 </dev/null &
    elif [ ! -f "$W/no-start" ] && ! alive adhoc.pid; then
      sleep 300 >/dev/null 2>&1 </dev/null & echo $! > "$W/agent.pid"; echo "running $!" > "$S"
    fi ;;
  bootout)
    [ -f "$W/loaded" ] || exit 3
    [ -f "$W/sticky" ] && { echo "Boot-out failed: 5: Input/output error" >&2; exit 5; }
    alive agent.pid && kill "$(cat "$W/agent.pid")"; alive job.pid && kill "$(cat "$W/job.pid")"
    rm -f "$W/loaded" "$W/agent.pid" "$W/job.pid" ;;
  kickstart)   # -k: kill the running instance, start it again
    [ -f "$W/loaded" ] || exit 113
    alive agent.pid && kill "$(cat "$W/agent.pid")"
    sleep 300 >/dev/null 2>&1 </dev/null & echo $! > "$W/agent.pid" ;;
  *) exit 64 ;;
esac
EOF
cat > "$T/fake-build.sh" <<'EOF'
#!/bin/sh
# stub dictate/mac/helper-launcher/build.sh: --print-hash | --out <dir> (a script "launcher", signed where codesign is)
H=$(cat "${FAKE_LAUNCHD:?}/../launcher.hash")
if [ "$1" = --print-hash ]; then [ -f "$FAKE_LAUNCHD/hash-fails" ] && exit 1; echo "$H"; exit 0; fi
echo "build $*" >> "$FAKE_LAUNCHD/../build.calls"
[ -f "$FAKE_LAUNCHD/build-fails" ] && { echo "build: swiftc not found" >&2; exit 1; }
[ -f "$FAKE_LAUNCHD/build-slow" ] && sleep 2
A="$2/Whisper ASR Helper.app"; rm -rf "$A"; mkdir -p "$A/Contents/MacOS" "$A/Contents/Resources"
printf '#!/bin/sh\nexit 0\n' > "$A/Contents/MacOS/WhisperASRHelper"; chmod +x "$A/Contents/MacOS/WhisperASRHelper"
echo "$H" > "$A/Contents/Resources/source-hash"
[ -f "$FAKE_LAUNCHD/build-bad" ] && touch "$A/Contents/Resources/bad"   # the stub codesign --verify refuses it
cat > "$A/Contents/Info.plist" <<'PL'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict><key>CFBundleIdentifier</key><string>local.whisper-asr.helper-launcher</string><key>CFBundleExecutable</key><string>WhisperASRHelper</string><key>CFBundlePackageType</key><string>APPL</string></dict></plist>
PL
if [ "${LAUNCHER_SIGN_ID:-}" != - ] && security find-identity -p codesigning 2>/dev/null | grep -q '"Whisper Dictate Local"'; then
  echo "Whisper Dictate Local" > "$A/Contents/Resources/fake-authority"   # read back by the stub codesign -dv
fi
if command -v codesign >/dev/null 2>&1; then codesign -s - --force "$A" 2>/dev/null || exit 1; fi
echo "build: ok — $A"
EOF
echo h1 > "$T/launcher.hash"
REAL_PS=$(command -v ps)
printf '#!/bin/sh\necho "ps $*" >> "%s"\nexec "%s" "$@"\n' "$T/ps.calls" "$REAL_PS" > "$BIN/ps"   # S-c: counts the installer's ps calls
chmod +x "$REPO/worker/host-helper.sh" "$BIN/launchctl" "$BIN/ps" "$T/fake-build.sh"
export FAKE_HELPER_CALLS="$T/helper.calls" FAKE_LAUNCHCTL_CALLS="$T/launchctl.calls" FAKE_LAUNCHD="$T/launchd"
unset HELPER_LAUNCHCTL
PLIST="$HOME_S/Library/LaunchAgents/local.whisper-asr.helper.plist"
LAPP="$HOME_S/Applications/Whisper ASR Helper.app"
LEXE="$LAPP/Contents/MacOS/WhisperASRHelper"
LSTATE="$HOME_S/Library/Logs/whisper-asr/helper-launcher.state"
DOMAIN="gui/$(id -u)"
reset_calls() { : > "$FAKE_HELPER_CALLS"; : > "$FAKE_LAUNCHCTL_CALLS"; }
WAIT_S=60
svc() {  # args...: the scratch installer as Darwin, the stub launchctl first on PATH
  env HELPER_UNAME_S=Darwin HELPER_HANDOVER_WAIT="$WAIT_S" HELPER_TCC_WAIT="${TCC_S:-120}" HELPER_LAUNCHER_BUILD="$T/fake-build.sh" \
    LAUNCHER_SIGN_ID="${SIGN_S--}" \
    PATH="$BIN:$PATH" HOME="$HOME_S" sh "$REPO/scripts/install-helper-service.sh" "$@"
}
line_of() { grep -n -- "$2" "$1" | head -n 1 | cut -d: -f1; }
pl() {  # key path -> value (plutil when the host has it, else a sed fallback for the simple string keys)
  if command -v plutil >/dev/null 2>&1; then plutil -extract "$1" raw -o - "$PLIST" 2>/dev/null; return; fi
  sed -n "/<key>$1<\/key>/{n;s/.*<string>\(.*\)<\/string>.*/\1/p;}" "$PLIST" | sed 's/&amp;/\&/g'
}

# --- install: plist content ---
# The owner's Mac today: `make up` (no launchd branch yet) wrote the XDG entry and started an ad-hoc helper.
mkdir -p "$HOME_S/.config/autostart"; echo legacy > "$HOME_S/.config/autostart/whisper-asr-helper.desktop"
sh "$REPO/worker/host-helper.sh" start; ADHOC=$(cat "$FAKE_LAUNCHD/adhoc.pid")
mkdir -p "$REPO/run/helper/requests" "$REPO/run/helper/status"
echo '{"id": "queued-req-1", "action": "detect"}' > "$REPO/run/helper/requests/queued-req-1.json"
reset_calls
out=$(svc 2>&1); rc=$?
check "install: exits 0 and says where the agent is" '[ "$rc" = 0 ] && echo "$out" | grep -q "enabled as a LaunchAgent (local.whisper-asr.helper"' "rc=$rc out=$out"
check "install: plist written in the scratch HOME's LaunchAgents" '[ -f "$PLIST" ]'
if command -v plutil >/dev/null 2>&1; then
  check "install: plutil -lint accepts the plist" 'plutil -lint "$PLIST" >/dev/null' "$(plutil -lint "$PLIST" 2>&1)"
  check "install: Label" '[ "$(pl Label)" = local.whisper-asr.helper ]'
  check "install: ProgramArguments = the launcher in ~/Applications + the repo root (G2-S0b)" \
    '[ "$(pl ProgramArguments.0)" = "$LEXE" ] && [ "$(pl ProgramArguments.1)" = "$REPO" ] && ! pl ProgramArguments.2 >/dev/null' \
    "$(pl ProgramArguments.0) | $(pl ProgramArguments.1)"
  check "install: RunAtLoad true" '[ "$(pl RunAtLoad)" = true ]'
  check "install: KeepAlive only after a crash (SuccessfulExit false)" '[ "$(pl KeepAlive.SuccessfulExit)" = false ]'
  check "install: PATH has /usr/local/bin and /opt/homebrew/bin (docker)" \
    'p=":$(pl EnvironmentVariables.PATH):"; case "$p" in *:/usr/local/bin:*) ;; *) false ;; esac && case "$p" in *:/opt/homebrew/bin:*) ;; *) false ;; esac' \
    "$(pl EnvironmentVariables.PATH)"
  check "install: HOME is the user's" '[ "$(pl EnvironmentVariables.HOME)" = "$HOME_S" ]'
  check "install: Standard process type (no background QoS for the worker it starts)" '[ "$(pl ProcessType)" = Standard ]'
  check "install: AbandonProcessGroup (a helper restart never takes the worker it started down)" \
    '[ "$(pl AbandonProcessGroup)" = true ]'
else
  echo "note: no plutil here; checking the plist text instead"
  check "install: Label" 'has "$PLIST" "<string>local.whisper-asr.helper</string>"'
  check "install: ProgramArguments = the launcher in ~/Applications + the repo root (G2-S0b)" \
    'has "$PLIST" "<string>$LEXE</string>" && has "$PLIST" "<string>$T/my repo &amp; co</string>" && ! has "$PLIST" "<string>/bin/sh</string>" && ! has "$PLIST" "host-helper.sh"'
  check "install: RunAtLoad true" 'grep -A1 "<key>RunAtLoad</key>" "$PLIST" | grep -q "<true/>"'
  check "install: KeepAlive only after a crash (SuccessfulExit false)" 'grep -A1 "<key>SuccessfulExit</key>" "$PLIST" | grep -q "<false/>"'
  check "install: PATH has /usr/local/bin and /opt/homebrew/bin (docker)" \
    'grep -A1 "<key>PATH</key>" "$PLIST" | grep "/usr/local/bin" | grep -q "/opt/homebrew/bin"'
  check "install: Standard process type (no background QoS for the worker it starts)" \
    'grep -A1 "<key>ProcessType</key>" "$PLIST" | grep -q "<string>Standard</string>"'
  check "install: AbandonProcessGroup (a helper restart never takes the worker it started down)" \
    'grep -A1 "<key>AbandonProcessGroup</key>" "$PLIST" | grep -q "<true/>"'
fi
check "install: WorkingDirectory is HOME, not the (TCC-protected) repo" '[ "$(pl WorkingDirectory)" = "$HOME_S" ]' "$(pl WorkingDirectory)"
check "install: launchd's stdout and stderr go to ~/Library/Logs/whisper-asr/helper-launchd.log (outside Documents)" \
  '[ "$(pl StandardOutPath)" = "$HOME_S/Library/Logs/whisper-asr/helper-launchd.log" ] && [ "$(pl StandardErrorPath)" = "$HOME_S/Library/Logs/whisper-asr/helper-launchd.log" ] && [ -d "$HOME_S/Library/Logs/whisper-asr" ]'
check "install: the log directory exists before launchd opens the log" '[ -d "$REPO/run/helper" ]'
check "install: the repo path is XML-escaped (& -> &amp;)" 'has "$PLIST" "my repo &amp; co" && ! has "$PLIST" "my repo & co"'
check "launcher: built once and installed into ~/Applications (not Documents), with its source hash" \
  '[ -x "$LEXE" ] && [ "$(cat "$LAPP/Contents/Resources/source-hash")" = h1 ] && [ "$(grep -c "^build --out $REPO/dictate/mac/build.noindex$" "$T/build.calls")" = 1 ] && echo "$out" | grep -q "installed $LAPP"' \
  "$(cat "$T/build.calls" 2>/dev/null) | $out"
check "launcher: no temp copy left in ~/Applications" '[ "$(ls -A "$HOME_S/Applications")" = "Whisper ASR Helper.app" ]' "$(ls -A "$HOME_S/Applications")"
check "install: bootstrap gui/<uid> <plist>" 'has "$FAKE_LAUNCHCTL_CALLS" "^bootstrap $DOMAIN $PLIST$"' "$(cat "$FAKE_LAUNCHCTL_CALLS")"
check "install: nothing to boot out on a first install" '! has "$FAKE_LAUNCHCTL_CALLS" "^bootout"'
check "handover: the ad-hoc helper is stopped before the bootstrap" \
  'has "$FAKE_HELPER_CALLS" "^helper stop$" && [ "$(cat "$FAKE_LAUNCHCTL_CALLS" | grep -c "^bootstrap")" = 1 ] && echo "$out" | grep -q "stopped the running helper (pid $ADHOC)"' \
  "$out"
check "handover: the ad-hoc helper is gone and exactly one (the agent's) runs" \
  '! kill -0 "$ADHOC" 2>/dev/null && [ ! -f "$FAKE_LAUNCHD/adhoc.pid" ] && kill -0 "$(cat "$FAKE_LAUNCHD/agent.pid")" 2>/dev/null'
check "handover: a queued request stays on disk for the new helper" '[ -f "$REPO/run/helper/requests/queued-req-1.json" ]'
check "install: reports the helper the agent started" 'echo "$out" | grep -q "helper: running"'
check "install: the old (ignored) XDG autostart entry is removed" '[ ! -e "$HOME_S/.config/autostart/whisper-asr-helper.desktop" ]'
check "install: no systemd unit on a Mac" '[ ! -e "$HOME_S/.config/systemd/user/whisper-asr-helper.service" ]'
check "install: no temp file left behind" '[ -z "$(ls -A "$HOME_S/Library/LaunchAgents" | grep -v "^local.whisper-asr.helper.plist$")" ]'

# --- idempotent: a second install replaces the loaded agent instead of failing on "already loaded" ---
cp "$PLIST" "$T/plist.first"
reset_calls
out=$(svc 2>&1); rc=$?
check "reinstall: exits 0" '[ "$rc" = 0 ]' "rc=$rc out=$out"
check "reinstall: same plist" 'cmp -s "$PLIST" "$T/plist.first"'
check "reinstall: an unchanged launcher is not rebuilt or replaced (keeps the Documents grant)" \
  '[ "$(grep -c "^build" "$T/build.calls")" = 1 ] && ! echo "$out" | grep -q "installed $LAPP"' "$(cat "$T/build.calls")"
check "reinstall: boots the loaded agent out, then bootstraps it again" \
  '[ "$(count "$FAKE_LAUNCHCTL_CALLS" "^bootout $DOMAIN/local.whisper-asr.helper$")" = 1 ] && [ "$(count "$FAKE_LAUNCHCTL_CALLS" "^bootstrap ")" = 1 ] && [ "$(line_of "$FAKE_LAUNCHCTL_CALLS" "^bootout")" -lt "$(line_of "$FAKE_LAUNCHCTL_CALLS" "^bootstrap")" ]' \
  "$(cat "$FAKE_LAUNCHCTL_CALLS")"
check "reinstall: the agent is loaded once" '[ -f "$FAKE_LAUNCHD/loaded" ] && [ "$(ls "$HOME_S/Library/LaunchAgents" | wc -l | tr -d " ")" = 1 ]'

# --- bootstrap right after a bootout can fail briefly: retried, and a real failure fails the install ---
echo 2 > "$FAKE_LAUNCHD/fails"; reset_calls
out=$(svc 2>&1); rc=$?
check "retry: two transient bootstrap errors, then loaded" \
  '[ "$rc" = 0 ] && [ "$(count "$FAKE_LAUNCHCTL_CALLS" "^bootstrap ")" = 3 ] && [ -f "$FAKE_LAUNCHD/loaded" ]' "rc=$rc $(cat "$FAKE_LAUNCHCTL_CALLS")"
echo 99 > "$FAKE_LAUNCHD/fails"; reset_calls
out=$(svc 2>&1); rc=$?
rm -f "$FAKE_LAUNCHD/fails"
check "retry: a bootstrap that keeps failing is an ERROR with launchctl's error; an ad-hoc helper keeps make up going (W3)" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "ERROR host helper: launchctl bootstrap" && echo "$out" | grep -q "Input/output error" && [ "$(count "$FAKE_LAUNCHCTL_CALLS" "^bootstrap ")" = 5 ] && echo "$out" | grep -q "started an ad-hoc helper instead" && kill -0 "$(cat "$FAKE_LAUNCHD/adhoc.pid")" 2>/dev/null' \
  "rc=$rc out=$out"
sh "$REPO/worker/host-helper.sh" stop
echo 99 > "$FAKE_LAUNCHD/fails"; touch "$FAKE_LAUNCHD/no-adhoc"; reset_calls
out=$(svc 2>&1); rc=$?
rm -f "$FAKE_LAUNCHD/fails" "$FAKE_LAUNCHD/no-adhoc"
check "W3: no agent and no ad-hoc helper either: the install fails" \
  '[ "$rc" != 0 ] && echo "$out" | grep -q "no helper could be started" && [ -z "$(sh "$REPO/worker/host-helper.sh" status | grep running)" ]' \
  "rc=$rc out=$out"
svc >/dev/null 2>&1   # loaded again for the next cases

# --- the agent loads but the helper does not come up: said, not hidden, and this session gets an ad-hoc helper ---
touch "$FAKE_LAUNCHD/no-start"
out=$(svc 2>&1); rc=$?
rm -f "$FAKE_LAUNCHD/no-start"
check "slow start: a warning naming the logs, an ad-hoc helper for this session, install still 0" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "WARNING host helper: the LaunchAgent is loaded but not running; see $REPO/run/helper/helper.log" && echo "$out" | grep -q "started an ad-hoc helper for this session instead" && kill -0 "$(cat "$FAKE_LAUNCHD/adhoc.pid")" 2>/dev/null' \
  "rc=$rc out=$out"
sh "$REPO/worker/host-helper.sh" stop

# --- G2-S0b: the launcher and the Documents prompt ---
touch "$FAKE_LAUNCHD/deny"; reset_calls
out=$(svc 2>&1); rc=$?
rm -f "$FAKE_LAUNCHD/deny"
check "denied: ERROR with where to allow it, an ad-hoc helper instead, exit 0" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "ERROR host helper: macOS denied Whisper ASR Helper access to the Documents folder" && echo "$out" | grep -q "Files & Folders" && echo "$out" | grep -q "add ~/Applications/Whisper ASR Helper.app under System Settings > Privacy & Security > Full Disk Access" && echo "$out" | grep -q "tccutil reset SystemPolicyDocumentsFolder local.whisper-asr.helper-launcher" && kill -0 "$(cat "$FAKE_LAUNCHD/adhoc.pid")" 2>/dev/null && [ ! -f "$FAKE_LAUNCHD/agent.pid" ]' \
  "rc=$rc out=$out"
check "denied: answered at once (no waiting for the prompt)" '! echo "$out" | grep -q "click Allow"'
sh "$REPO/worker/host-helper.sh" stop
echo 12 > "$FAKE_LAUNCHD/tcc"; reset_calls
out=$(svc 2>&1); rc=$?
rm -f "$FAKE_LAUNCHD/tcc"
check "prompt: says click Allow, waits beyond the normal 10 s budget (Allow after 12 s), then the agent's helper runs (no fallback)" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "macOS is asking for Documents access for Whisper ASR Helper — click Allow" && echo "$out" | grep -q "helper: running (pid $(cat "$FAKE_LAUNCHD/agent.pid"))" && ! echo "$out" | grep -q "ad-hoc" && [ ! -f "$FAKE_LAUNCHD/adhoc.pid" ]' \
  "rc=$rc out=$out"
check "prompt: the message is printed once" '[ "$(echo "$out" | grep -c "click Allow")" = 1 ]' "$out"
echo 60 > "$FAKE_LAUNCHD/tcc"; reset_calls
TCC_S=3; out=$(svc 2>&1); rc=$?; TCC_S=120
rm -f "$FAKE_LAUNCHD/tcc"
check "prompt unanswered for HELPER_TCC_WAIT: a warning, then an ad-hoc helper, exit 0" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "no answer to the Documents prompt after 3s" && kill -0 "$(cat "$FAKE_LAUNCHD/adhoc.pid")" 2>/dev/null' \
  "rc=$rc out=$out"
sh "$REPO/worker/host-helper.sh" stop
TCC_S=x; out=$(svc 2>&1); rc=$?; TCC_S=120
check "a bad HELPER_TCC_WAIT is refused" '[ "$rc" = 2 ] && echo "$out" | grep -q "HELPER_TCC_WAIT must be a number"' "rc=$rc out=$out"
check "a stale launcher state is cleared before each bootstrap" \
  'echo checking > "$LSTATE"; svc >/dev/null 2>&1; [ "$(cut -d" " -f1 "$LSTATE")" = running ]' "$(cat "$LSTATE")"

# W3: the launcher already ended (exited <rc> / stopped): no waiting out the 10 s, the reason and rc are said
for st in "exited 0" "exited 3" stopped; do
  echo "$st" > "$FAKE_LAUNCHD/end-at-once"; reset_calls
  t0=$(date +%s); out=$(svc 2>&1); rc=$?; t1=$(date +%s)
  rm -f "$FAKE_LAUNCHD/end-at-once"
  case "$st" in
    "exited 3") want="exited with status 3" ;;
    *) want="the LaunchAgent stays down until the next login" ;;
  esac
  check "W3 $st: falls back at once (<5 s), says why, an ad-hoc helper runs" \
    '[ "$rc" = 0 ] && [ $((t1 - t0)) -lt 5 ] && echo "$out" | grep -q "$want" && kill -0 "$(cat "$FAKE_LAUNCHD/adhoc.pid")" 2>/dev/null' \
    "rc=$rc took=$((t1 - t0))s out=$out"
  sh "$REPO/worker/host-helper.sh" stop
done
touch "$FAKE_LAUNCHD/stale-exit"; reset_calls
out=$(svc 2>&1); rc=$?
rm -f "$FAKE_LAUNCHD/stale-exit"
check "W3: an 'exited 0' while launchd runs the job (an old instance's) is not final: the new helper is waited for" \
  '[ "$rc" = 0 ] && ! echo "$out" | grep -q "ad-hoc" && echo "$out" | grep -q "helper: running (pid $(cat "$FAKE_LAUNCHD/agent.pid"))"' "rc=$rc out=$out"

# S2: the source hash cannot be computed: the installed launcher is kept, not rebuilt on every run
touch "$FAKE_LAUNCHD/hash-fails"; : > "$T/build.calls"
out=$(svc 2>&1); rc=$?
rm -f "$FAKE_LAUNCHD/hash-fails"
check "S2: --print-hash fails: WARNING, the installed launcher is kept, no build" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "cannot compute the launcher.s source hash" && [ ! -s "$T/build.calls" ] && echo "$out" | grep -q "enabled as a LaunchAgent"' "rc=$rc out=$out"
# S2: an ad-hoc launcher is re-signed (rebuilt with --force) once the local identity exists; then left alone
SB="$T/sign-bin"; mkdir -p "$SB"
printf '#!/bin/sh\necho "  1) 0123ABCD \\"Whisper Dictate Local\\""\n' > "$SB/security"
cat > "$SB/codesign" <<'EOF'
#!/bin/sh
case "$1" in
  -dv) a=$(cat "$2/Contents/Resources/fake-authority" 2>/dev/null); [ -n "$a" ] && echo "Authority=$a" >&2; exit 0 ;;
  *) exit 0 ;;
esac
EOF
chmod +x "$SB/security" "$SB/codesign"
: > "$T/build.calls"
out=$(SIGN_S="" PATH="$SB:$PATH" svc 2>&1); rc=$?
check "S2: ad-hoc launcher + identity now available: re-signed (build --force), authority now the identity" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "re-signing Whisper ASR Helper.app with Whisper Dictate Local" && grep -q -- "--force" "$T/build.calls" && [ "$(cat "$LAPP/Contents/Resources/fake-authority")" = "Whisper Dictate Local" ]' \
  "rc=$rc out=$out calls=$(cat "$T/build.calls")"
: > "$T/build.calls"
out=$(SIGN_S="" PATH="$SB:$PATH" svc 2>&1); rc=$?
check "S2: identity-signed and unchanged: not rebuilt again" '[ "$rc" = 0 ] && [ ! -s "$T/build.calls" ]' "rc=$rc calls=$(cat "$T/build.calls")"

# S1: two installs at once (both see a changed launcher): serialised, one helper, an intact app, no leftovers
echo h9 > "$T/launcher.hash"; touch "$FAKE_LAUNCHD/build-slow"; : > "$T/build.calls"
svc > "$T/c1.out" 2>&1 & C1=$!
sleep 0.3
svc > "$T/c2.out" 2>&1 & C2=$!
wait "$C1"; r1=$?; wait "$C2"; r2=$?
rm -f "$FAKE_LAUNCHD/build-slow"
check "S1: concurrent installs both exit 0; the second waited for the first" \
  '[ "$r1" = 0 ] && [ "$r2" = 0 ] && grep -q "another install is running" "$T/c2.out"' "r1=$r1 r2=$r2 c1=$(cat "$T/c1.out") c2=$(cat "$T/c2.out")"
check "S1: one build, one intact launcher (h9), no .tmp/.old copies, no lock left, exactly one helper (the agent's)" \
  '[ "$(grep -c "^build" "$T/build.calls")" = 1 ] && [ "$(cat "$LAPP/Contents/Resources/source-hash")" = h9 ] && [ "$(ls -A "$HOME_S/Applications")" = "Whisper ASR Helper.app" ] && [ ! -e "$HOME_S/Library/Logs/whisper-asr/.install.lock" ] && kill -0 "$(cat "$FAKE_LAUNCHD/agent.pid")" 2>/dev/null && [ ! -f "$FAKE_LAUNCHD/adhoc.pid" ]' \
  "calls=$(cat "$T/build.calls") apps=$(ls -A "$HOME_S/Applications")"
mkdir -p "$HOME_S/Library/Logs/whisper-asr/.install.lock"; echo 999999 > "$HOME_S/Library/Logs/whisper-asr/.install.lock/pid"
out=$(svc 2>&1); rc=$?
check "S1: a dead installer's lock is taken over (no wait)" \
  '[ "$rc" = 0 ] && ! echo "$out" | grep -q "another install" && [ ! -e "$HOME_S/Library/Logs/whisper-asr/.install.lock" ]' "rc=$rc out=$out"

# I5: a new build that does not verify never replaces the installed launcher (stub codesign: "bad" = invalid)
VB="$T/verify-bin"; mkdir -p "$VB"
cat > "$VB/codesign" <<'EOF'
#!/bin/sh
for a; do b=$a; done
case "$1" in --verify) [ ! -e "$b/Contents/Resources/bad" ] ;; *) exit 0 ;; esac
EOF
chmod +x "$VB/codesign"
cp -R "$LAPP" "$T/lapp.before"; HB=$(cat "$LAPP/Contents/Resources/source-hash"); echo h5 > "$T/launcher.hash"; touch "$FAKE_LAUNCHD/build-bad"
out=$(PATH="$VB:$PATH" svc 2>&1); rc=$?
check "I5: the new build does not verify: ERROR, the installed launcher is kept (same hash, verifies), agent loaded" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "the new Whisper ASR Helper.app does not verify (codesign --verify --strict); not installed" && echo "$out" | grep -q "keeping the installed $LAPP" && [ "$(cat "$LAPP/Contents/Resources/source-hash")" = "$HB" ] && [ ! -e "$LAPP/Contents/Resources/bad" ] && [ -f "$PLIST" ] && echo "$out" | grep -q "enabled as a LaunchAgent"' \
  "rc=$rc out=$out"
check "I5: no .tmp/.old copies left" '[ "$(ls -A "$HOME_S/Applications")" = "Whisper ASR Helper.app" ]' "$(ls -A "$HOME_S/Applications")"
# no usable launcher at all (the installed one broken too) and an old plist: the plist goes, a helper serves
touch "$LAPP/Contents/Resources/bad"
out=$(PATH="$VB:$PATH" svc 2>&1); rc=$?
rm -f "$FAKE_LAUNCHD/build-bad"
check "I5: no usable launcher and an existing plist: the plist is removed (no failing exec at login), a helper runs" \
  '[ "$rc" = 0 ] && [ ! -e "$PLIST" ] && echo "$out" | grep -q "no usable launcher, so removed $PLIST (it would fail at the next login); a helper runs for this session" && [ -n "$(sh "$REPO/worker/host-helper.sh" status | grep running)" ]' \
  "rc=$rc out=$out"
"$BIN/launchctl" bootout "$DOMAIN/local.whisper-asr.helper" 2>/dev/null; sh "$REPO/worker/host-helper.sh" stop
rm -rf "$LAPP"; cp -R "$T/lapp.before" "$LAPP"; echo "$HB" > "$T/launcher.hash"
svc >/dev/null 2>&1

echo h2 > "$T/launcher.hash"; reset_calls; : > "$T/build.calls"
out=$(svc 2>&1); rc=$?
check "launcher changed (new source hash): rebuilt and replaced" \
  '[ "$rc" = 0 ] && [ "$(cat "$LAPP/Contents/Resources/source-hash")" = h2 ] && [ "$(grep -c "^build" "$T/build.calls")" = 1 ] && echo "$out" | grep -q "installed $LAPP"' "rc=$rc out=$out"
echo h3 > "$T/launcher.hash"; touch "$FAKE_LAUNCHD/build-fails"
out=$(svc 2>&1); rc=$?
check "rebuild fails with a launcher installed: WARNING, the old launcher is kept and used" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "WARNING host helper: could not rebuild Whisper ASR Helper.app; keeping the installed one" && [ "$(cat "$LAPP/Contents/Resources/source-hash")" = h2 ] && echo "$out" | grep -q "enabled as a LaunchAgent"' \
  "rc=$rc out=$out"
svc --remove >/dev/null 2>&1; reset_calls
out=$(svc 2>&1); rc=$?
check "no launcher and the build fails: ERROR, no plist, nothing bootstrapped, an ad-hoc helper, exit 0" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "ERROR host helper: could not build Whisper ASR Helper.app" && echo "$out" | grep -q "no usable launcher, so no LaunchAgent is written; a helper runs for this session" && [ ! -e "$PLIST" ] && ! has "$FAKE_LAUNCHCTL_CALLS" "^bootstrap" && kill -0 "$(cat "$FAKE_LAUNCHD/adhoc.pid")" 2>/dev/null' \
  "rc=$rc out=$out"
touch "$FAKE_LAUNCHD/no-adhoc"; sh "$REPO/worker/host-helper.sh" stop
out=$(svc 2>&1); rc=$?
rm -f "$FAKE_LAUNCHD/build-fails" "$FAKE_LAUNCHD/no-adhoc"
check "no launcher and no ad-hoc helper either: the install fails" '[ "$rc" != 0 ] && echo "$out" | grep -q "no launcher and no helper could be started"' "rc=$rc out=$out"
echo h1 > "$T/launcher.hash"
svc >/dev/null 2>&1   # launcher + agent back for the next cases

# --- one helper only: a busy helper finishes its action first; a stuck one blocks the bootstrap ---
# S-c: with no "running" status file the busy check never runs ps
svc --remove >/dev/null 2>&1; sh "$REPO/worker/host-helper.sh" start; : > "$T/ps.calls"
svc >/dev/null 2>&1
check "S-c: no running status file, no ps" '[ ! -s "$T/ps.calls" ]' "$(cat "$T/ps.calls")"
# busy = a "running" status file AND its live `_action` runner (S2); stale = the file only (a crashed runner)
stale() { echo '{"id": "busy-act-1", "action": "setup", "status": "running", "steps": [], "error": null}' > "$REPO/run/helper/status/busy-act-1.json"; }
busy() {
  stale
  sh "$REPO/worker/host-helper.sh" _action busy-act-1 setup 0 >/dev/null 2>&1 </dev/null & echo $! > "$FAKE_LAUNCHD/action.pid"
  sleep 0.3
}
idle() { kill "$(cat "$FAKE_LAUNCHD/action.pid" 2>/dev/null)" 2>/dev/null; rm -f "$FAKE_LAUNCHD/action.pid" "$REPO/run/helper/status/busy-act-1.json"; }
svc --remove >/dev/null 2>&1; sh "$REPO/worker/host-helper.sh" start; ADHOC=$(cat "$FAKE_LAUNCHD/adhoc.pid")
busy; (sleep 2; idle) & reset_calls; : > "$T/ps.calls"
WAIT_S=10; out=$(svc 2>&1); rc=$?
check "S-c: a running status file does run ps" '[ -s "$T/ps.calls" ]'
check "busy: waits for the running action, then hands over" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "an action is running; waiting up to 10s" && ! kill -0 "$ADHOC" 2>/dev/null && kill -0 "$(cat "$FAKE_LAUNCHD/agent.pid")" 2>/dev/null' \
  "rc=$rc out=$out"
wait
svc --remove >/dev/null 2>&1; sh "$REPO/worker/host-helper.sh" start; ADHOC=$(cat "$FAKE_LAUNCHD/adhoc.pid")
busy; reset_calls
WAIT_S=1; out=$(svc 2>&1); rc=$?; WAIT_S=60
check "still busy: the running helper is left alone, nothing is bootstrapped, the plist waits for the next login" \
  '[ "$rc" = 0 ] && kill -0 "$ADHOC" 2>/dev/null && ! has "$FAKE_HELPER_CALLS" "^helper stop$" && ! has "$FAKE_LAUNCHCTL_CALLS" "^bootstrap" && [ -f "$PLIST" ] && echo "$out" | grep -q "WARNING host helper: an action is still running; left the current helper (pid $ADHOC) alone"' \
  "rc=$rc out=$out $(cat "$FAKE_LAUNCHCTL_CALLS")"
idle
touch "$FAKE_LAUNCHD/stuck"; reset_calls
out=$(svc 2>&1); rc=$?
rm -f "$FAKE_LAUNCHD/stuck"
check "stuck: a helper that does not stop is an ERROR, no second helper starts, the old one keeps serving (W3: exit 0)" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "ERROR host helper: the running helper (pid $ADHOC) did not stop" && ! has "$FAKE_LAUNCHCTL_CALLS" "^bootstrap" && [ ! -f "$FAKE_LAUNCHD/agent.pid" ] && kill -0 "$ADHOC" 2>/dev/null' \
  "rc=$rc out=$out"
check "S-b: the stuck case is judged by the old pid itself (its pidfile is already gone)" \
  '[ ! -f "$FAKE_LAUNCHD/adhoc.pid" ] && [ "$(cat "$FAKE_LAUNCHD/stuck.pid")" = "$ADHOC" ] && sh "$REPO/worker/host-helper.sh" status | grep -q stopped'
kill "$ADHOC"; rm -f "$FAKE_LAUNCHD/stuck.pid"
sh "$REPO/worker/host-helper.sh" start; ADHOC=$(cat "$FAKE_LAUNCHD/adhoc.pid")
stale; reset_calls
WAIT_S=10; out=$(svc 2>&1); rc=$?; WAIT_S=60
idle
check "S2: a running status file without a live runner (a crash) is not busy: no wait, handed over" \
  '[ "$rc" = 0 ] && ! echo "$out" | grep -q "waiting up to" && ! kill -0 "$ADHOC" 2>/dev/null && kill -0 "$(cat "$FAKE_LAUNCHD/agent.pid")" 2>/dev/null' \
  "rc=$rc out=$out"
svc --remove >/dev/null 2>&1; sh "$REPO/worker/host-helper.sh" start; ADHOC=$(cat "$FAKE_LAUNCHD/adhoc.pid")
echo 99 > "$FAKE_LAUNCHD/fails"; reset_calls
out=$(svc 2>&1); rc=$?
rm -f "$FAKE_LAUNCHD/fails"
check "bootstrap fails after the handover: an ad-hoc helper is started again (the state before), exit 0 (W3)" \
  '[ "$rc" = 0 ] && has "$FAKE_HELPER_CALLS" "^helper start$" && kill -0 "$(cat "$FAKE_LAUNCHD/adhoc.pid")" 2>/dev/null && echo "$out" | grep -q "ERROR host helper: the LaunchAgent is written but not loaded; started an ad-hoc helper instead"' \
  "rc=$rc out=$out"
sh "$REPO/worker/host-helper.sh" stop

# --- W2: launchd will not boot the agent out: kickstart -k it, never stop its helper and leave none ---
svc >/dev/null 2>&1; AGENT1=$(cat "$FAKE_LAUNCHD/agent.pid")
touch "$FAKE_LAUNCHD/sticky"; reset_calls
out=$(svc 2>&1); rc=$?
rm -f "$FAKE_LAUNCHD/sticky"
check "W2: a bootout that does not unload is retried, then the agent is restarted with kickstart -k" \
  '[ "$rc" = 0 ] && [ "$(count "$FAKE_LAUNCHCTL_CALLS" "^bootout ")" = 5 ] && has "$FAKE_LAUNCHCTL_CALLS" "^kickstart -k $DOMAIN/local.whisper-asr.helper$" && ! has "$FAKE_LAUNCHCTL_CALLS" "^bootstrap" && echo "$out" | grep -q "could not boot out the loaded agent"' \
  "rc=$rc out=$out $(cat "$FAKE_LAUNCHCTL_CALLS")"
check "W2: its helper was not stopped by the installer, and exactly one (restarted) helper runs" \
  '! has "$FAKE_HELPER_CALLS" "^helper stop$" && ! kill -0 "$AGENT1" 2>/dev/null && kill -0 "$(cat "$FAKE_LAUNCHD/agent.pid")" 2>/dev/null && [ ! -f "$FAKE_LAUNCHD/adhoc.pid" ] && echo "$out" | grep -q "helper: running"' \
  "out=$out"
WAIT_S=abc; out=$(svc 2>&1); rc=$?; WAIT_S=60
check "a bad HELPER_HANDOVER_WAIT is refused" '[ "$rc" = 2 ] && echo "$out" | grep -q "must be a number"' "rc=$rc out=$out"
svc >/dev/null 2>&1   # back to: agent loaded, its helper running

# --- S-d: --remove with an agent launchd will not let go of: said, and the plist still goes ---
touch "$FAKE_LAUNCHD/sticky"; reset_calls
out=$(svc --remove 2>&1); rc=$?
rm -f "$FAKE_LAUNCHD/sticky"
check "S-d: --remove warns when the agent stays loaded, still removes the plist, exit 0" \
  '[ "$rc" = 0 ] && echo "$out" | grep -q "WARNING host helper: the LaunchAgent is still loaded" && [ ! -e "$PLIST" ] && echo "$out" | grep -q "LaunchAgent removed"' \
  "rc=$rc out=$out"
"$BIN/launchctl" bootout "$DOMAIN/local.whisper-asr.helper" 2>/dev/null; svc >/dev/null 2>&1   # clean, loaded again

# --- --status ---
out=$(svc --status 2>&1)
check "status: loaded agent, its state and the helper" \
  'echo "$out" | grep -q "LaunchAgent: $PLIST (loaded)" && echo "$out" | grep -q "state = running" && echo "$out" | grep -q "helper: running"' "$out"
check "status: the launcher and its last state" 'echo "$out" | grep -q "launcher: $LAPP (last state: running "' "$out"

# --- --stop: the helper stops, the agent stays (next login) ---
reset_calls
out=$(svc --stop 2>&1); rc=$?
check "stop: stops the helper, keeps the agent for the next login" \
  '[ "$rc" = 0 ] && has "$FAKE_HELPER_CALLS" "^helper stop$" && ! has "$FAKE_LAUNCHCTL_CALLS" "^bootout" && [ -f "$PLIST" ] && echo "$out" | grep -q "still enabled for the next login"' \
  "rc=$rc out=$out $(cat "$FAKE_LAUNCHCTL_CALLS")"

# --- --remove: bootout + plist removed; a second remove is a no-op ---
reset_calls
out=$(svc --remove 2>&1); rc=$?
check "remove: boots the agent out and deletes the plist" \
  '[ "$rc" = 0 ] && has "$FAKE_LAUNCHCTL_CALLS" "^bootout $DOMAIN/local.whisper-asr.helper$" && [ ! -e "$PLIST" ] && [ ! -f "$FAKE_LAUNCHD/loaded" ] && has "$FAKE_HELPER_CALLS" "^helper stop$"' \
  "rc=$rc out=$out $(cat "$FAKE_LAUNCHCTL_CALLS")"
check "remove: the launcher app (and its state) are removed too" \
  '[ ! -e "$LAPP" ] && [ ! -e "$LSTATE" ] && echo "$out" | grep -q "removed $LAPP" && echo "$out" | grep -q "tccutil reset SystemPolicyDocumentsFolder local.whisper-asr.helper-launcher"' "$out"
reset_calls
out=$(svc --remove 2>&1); rc=$?
check "remove again: no-op, no bootout of an agent that is not loaded" \
  '[ "$rc" = 0 ] && ! has "$FAKE_LAUNCHCTL_CALLS" "^bootout" && echo "$out" | grep -q "LaunchAgent removed"' "rc=$rc out=$out"
out=$(svc --status 2>&1)
check "status: not installed" 'echo "$out" | grep -q "not installed as a LaunchAgent"' "$out"
out=$(svc --bogus 2>&1); rc=$?
check "usage on an unknown flag" '[ "$rc" = 2 ] && echo "$out" | grep -q usage'
svc >/dev/null 2>&1
out=$(svc --remove --keep-launcher 2>&1); rc=$?
check "remove --keep-launcher: the agent goes, the launcher stays" \
  '[ "$rc" = 0 ] && [ ! -e "$PLIST" ] && [ -x "$LEXE" ] && echo "$out" | grep -q "kept $LAPP (--keep-launcher)"' "rc=$rc out=$out"
out=$(svc --status 2>&1)
check "status without the agent: the kept launcher is still listed" 'echo "$out" | grep -q "launcher: $LAPP"' "$out"
for a in "--stop --keep-launcher" "--remove --bogus" "install extra"; do
  out=$(svc $a 2>&1); rc=$?
  check "usage: refuses \"$a\" (changes nothing)" '[ "$rc" = 2 ] && echo "$out" | grep -q "usage:.*--keep-launcher" && [ -x "$LEXE" ]' "rc=$rc out=$out"
done
svc --remove >/dev/null 2>&1

# --- W4: the plist PATH is this shell's PATH (absolute, each once) + the fixed list; LANG is copied when set; S4: 0644 ---
mkdir -p "$T/tools bin"
env HELPER_UNAME_S=Darwin HELPER_LAUNCHER_BUILD="$T/fake-build.sh" LANG=de_DE.UTF-8 PATH="$BIN:$T/tools bin:relative/dir::.:/usr/bin:$BIN:$PATH" HOME="$HOME_S" \
  sh "$REPO/scripts/install-helper-service.sh" >/dev/null 2>&1
P=$(grep -A1 "<key>PATH</key>" "$PLIST" | sed -n 's#.*<string>\(.*\)</string>.*#\1#p')
check "W4: PATH starts with the installer's own absolute entries, in order" \
  'case "$P" in "$BIN:$T/tools bin:/usr/bin:"*) true ;; *) false ;; esac' "$P"
check "W4: no relative or empty entries" \
  '! echo ":$P:" | grep -q -e ":relative/dir:" -e "::" -e ":\.:"' "$P"
fixed_in_path() { for d in /usr/local/bin /opt/homebrew/bin /usr/bin /bin /usr/sbin /sbin; do echo ":$P:" | grep -q ":$d:" || return 1; done; }
check "W4: every entry once, the fixed list included" \
  '[ "$(echo "$P" | tr : "\n" | sort | uniq -d | wc -l | tr -d " ")" = 0 ] && fixed_in_path' "$P"
check "W4: LANG is copied into the agent's environment" \
  'grep -A1 "<key>LANG</key>" "$PLIST" | grep -q "<string>de_DE.UTF-8</string>"'
env -u LANG HELPER_UNAME_S=Darwin HELPER_LAUNCHER_BUILD="$T/fake-build.sh" PATH="$BIN:$PATH" HOME="$HOME_S" sh "$REPO/scripts/install-helper-service.sh" >/dev/null 2>&1
check "W4: no LANG key when LANG is unset" '! has "$PLIST" "<key>LANG</key>"'
if command -v plutil >/dev/null 2>&1; then
  check "W4: the plist still lints" 'plutil -lint "$PLIST" >/dev/null' "$(plutil -lint "$PLIST" 2>&1)"
fi
check "S4: the plist is 0644 (readable by launchd, writable only by the user)" \
  '[ "$(ls -l "$PLIST" | cut -c1-10)" = "-rw-r--r--" ]' "$(ls -l "$PLIST")"
(umask 077; svc >/dev/null 2>&1)
check "S4: 0644 even under umask 077" '[ "$(ls -l "$PLIST" | cut -c1-10)" = "-rw-r--r--" ]' "$(ls -l "$PLIST")"
svc --remove >/dev/null 2>&1

# --- Linux keeps its own path: no plist, launchctl never called ---
reset_calls
printf '#!/bin/sh\nexit 1\n' > "$BIN/systemctl"; chmod +x "$BIN/systemctl"     # no user systemd
env HELPER_UNAME_S=Linux PATH="$BIN:$PATH" HOME="$HOME_S" sh "$REPO/scripts/install-helper-service.sh" >/dev/null 2>&1; rc=$?
check "linux: XDG autostart as before, no LaunchAgent, no launchctl" \
  '[ "$rc" = 0 ] && [ -f "$HOME_S/.config/autostart/whisper-asr-helper.desktop" ] && [ ! -e "$PLIST" ] && [ ! -s "$FAKE_LAUNCHCTL_CALLS" ]'

echo "install-helper-service: $PASS passed, $FAIL failed"
[ "$FAIL" = 0 ]
