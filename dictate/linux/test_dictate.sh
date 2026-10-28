#!/bin/sh
# Tests for dictate.sh — no microphone, no app, no Docker, no network: fake pw-record, wtype, wl-copy,
# curl and notify-send on PATH, fixtures for the app's replies.
#
#   sh dictate/linux/test_dictate.sh
#
# The script is the one the owner binds to a shortcut; these tests only prove the wiring
# (toggle, endpoint, fields, password, stale state, cancel, errors), never audio quality.
# KEEP=1 keeps the sandbox (fake bins + fixtures + log) for inspection after a failure.
set -u

HERE=$(cd "$(dirname "$0")" && pwd)
SCRIPT=$HERE/dictate.sh
[ -x "$SCRIPT" ] || { echo "dictate.sh is not executable"; exit 1; }

T=$(mktemp -d "${TMPDIR:-/tmp}/dictate-test.XXXXXX") || exit 1
BIN=$T/bin
BIN2=$T/bin-nowtype      # no wtype, wl-copy as the fallback
BIN3=$T/bin-notools      # neither wtype nor wl-copy
BIN4=$T/bin-norecord     # no pw-record
BIN5=$T/bin-stubborn     # a recorder that ignores SIGINT/TERM
TOOLS=$T/tools           # only the ordinary utilities the script needs (the host has pw-record/wtype)
mkdir -p "$BIN" "$BIN2" "$BIN3" "$BIN4" "$BIN5" "$TOOLS" "$T/run" "$T/cfg/whisper-asr" "$T/state" "$T/home"
chmod 700 "$T/run"
for t in sh basename dirname env sed grep tr head tail cat date mkdir rm cp mv wc stat sleep python3 dd; do
  ln -s "$(command -v "$t")" "$TOOLS/$t"
done

cleanup() {
  kill_recordings
  [ -n "${FWD:-}" ] && kill "$FWD" 2>/dev/null
  if [ "${KEEP:-0}" = 1 ]; then echo "sandbox kept: $T"; else rm -rf "$T"; fi
}
trap cleanup 0 1 2 15

kill_recordings() {
  d=$T/run/whisper-asr-dictate
  [ -f "$d/rec.state" ] || return 0
  wd=$(sed -n 's/^watchdog=//p' "$d/rec.state" 2>/dev/null)
  p=$(sed -n 's/^pid=//p' "$d/rec.state" 2>/dev/null)
  [ -n "${wd:-}" ] && kill "$wd" 2>/dev/null
  [ -n "${p:-}" ] && kill -9 "$p" 2>/dev/null
  return 0
}

# ------------------------------------------------------------------ fakes
# fake pw-record: makes a 16 KB "WAV", then stays alive until SIGINT/SIGTERM like the real one.
# (Python on purpose: a *shell* child started with & inherits SIGINT ignored, so a sh fake could never
# honour the stop; "bin-stubborn" below keeps that case and exercises the escalation instead.)
cat >"$BIN/pw-record" <<'EOF'
#!/usr/bin/env python3
import signal, sys, time
out = [a for a in sys.argv[1:] if not a.startswith("-")][-1]
with open(out, "wb") as f:
    f.write(b"RIFF" + b"WAVE" * 4096)          # 16 KB, above the "too short" check
signal.signal(signal.SIGINT, lambda *_: sys.exit(0))
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
while True:
    time.sleep(0.1)
EOF

cat >"$BIN-stubborn/pw-record" <<'EOF'
#!/bin/sh
# fake pw-record that ignores SIGINT/TERM (as a shell background child does): the script must escalate
out=
for a in "$@"; do
  case $a in -*) ;; *) out=$a ;; esac
done
dd if=/dev/zero of="$out" bs=1024 count=16 2>/dev/null
trap '' INT QUIT TERM
while :; do sleep 0.1; done
EOF

cat >"$BIN/wtype" <<'EOF'
#!/bin/sh
# fake wtype: records what would have been typed (stdin)
D=$(cd "$(dirname "$0")/.." && pwd)
cat >>"$D/typed.txt"
EOF

cat >"$BIN/wl-copy" <<'EOF'
#!/bin/sh
# fake wl-copy: records the clipboard text
D=$(cd "$(dirname "$0")/.." && pwd)
cat >>"$D/clipboard.txt"
EOF

cat >"$BIN/notify-send" <<'EOF'
#!/bin/sh
# fake notify-send: records the arguments (title + body)
D=$(cd "$(dirname "$0")/.." && pwd)
printf '%s\n' "$*" >>"$D/notify.txt"
EOF

cat >"$BIN/curl" <<'EOF'
#!/bin/sh
# fake curl: logs the request, serves the fixtures. FAKE_CODE simulates the app's HTTP status,
# 000 = connection refused. $T/vocab_fail makes GET /api/vocabulary fail.
D=$(cd "$(dirname "$0")/.." && pwd)
out=
url=
while [ "$#" -gt 0 ]; do
  case $1 in
    -o) out=$2; shift 2; continue ;;
    -H) printf 'HEADER %s\n' "$2" >>"$D/curl.log"; shift 2; continue ;;
    -F) printf 'FIELD %s\n' "$2" >>"$D/curl.log"; shift 2; continue ;;
    -X | -m | -w) shift 2; continue ;;
    http://* | https://*) url=$1; shift; continue ;;
    *) shift; continue ;;
  esac
done
case $url in
  */api/vocabulary)
    if [ -f "$D/vocab_fail" ]; then
      printf '{"error":{"message":"boom"}}' >"$out"
      printf '500\n'
      exit 0
    fi
    cp "$D/vocab.json" "$out"
    printf '200\n'
    exit 0
    ;;
esac
printf '%s\n' "$url" >>"$D/urls.txt"
code=${FAKE_CODE:-200}
if [ "$code" = 000 ]; then
  printf 'curl: (7) Failed to connect to 127.0.0.1 port 8010\n' >&2
  printf '000\n'
  exit 7
fi
cp "$D/reply.json" "$out" 2>/dev/null
printf '%s\n' "$code"
EOF

chmod 755 "$BIN"/*
cp "$BIN/pw-record" "$BIN/curl" "$BIN/notify-send" "$BIN2/"; cp "$BIN/wl-copy" "$BIN2/"
cp "$BIN/pw-record" "$BIN/curl" "$BIN/notify-send" "$BIN3/"
cp "$BIN/wtype" "$BIN/curl" "$BIN/notify-send" "$BIN4/"   # no pw-record
for f in "$BIN"/*; do  # everything but the well-behaved recorder
  case ${f##*/} in pw-record) continue ;; esac
  cp "$f" "$BIN5/"
done
chmod 755 "$BIN5/pw-record"

# ------------------------------------------------------------------ helpers
reset() {
  kill_recordings
  rm -rf "$T/run"
  mkdir -p "$T/run/whisper-asr-dictate"
  chmod 700 "$T/run"
  : >"$T/typed.txt"
  : >"$T/clipboard.txt"
  : >"$T/notify.txt"
  : >"$T/curl.log"
  : >"$T/urls.txt"
  : >"$T/out"
  rm -f "$T/vocab_fail"
  write_config
  write_reply '{"text":"hello from dictation"}'
  write_vocab '{"on":true,"budget":550,"terms":[{"term":"Zubeida","enabled":true},{"term":"Hermes","enabled":true},{"term":"hidden","enabled":false}]}'
  TEST_PATH=$BIN
  FAKE_CODE=200
  export TEST_PATH FAKE_CODE
}

write_config() {  # $1.. overrides appended
  cfg=$T/cfg/whisper-asr/dictate.conf
  {
    printf 'APP_URL=http://127.0.0.1:8010\n'
    printf 'PASSWORD=\n'
    printf 'MODEL=large-v3-turbo\n'
    printf 'LANGUAGE=auto\n'
    printf 'MAX_SECONDS=300\n'
    for line in "$@"; do printf '%s\n' "$line"; done
  } >"$cfg"
  chmod 600 "$cfg"
}

write_reply() { printf '%s' "$1" >"$T/reply.json"; }
write_vocab() { printf '%s' "$1" >"$T/vocab.json"; }

dictate() {  # args...; run with the test sandbox around every XDG path
  PATH=${TEST_PATH:-$BIN}:$TOOLS \
    XDG_RUNTIME_DIR=$T/run XDG_CONFIG_HOME=$T/cfg XDG_STATE_HOME=$T/state HOME=$T/home \
    "$SCRIPT" "$@" >"$T/out" 2>&1
  RC=$?
}

recstate() {  # $1 key from the running state file
  sed -n "s/^$1=//p" "$T/run/whisper-asr-dictate/rec.state" 2>/dev/null | head -n 1
}

running() {
  p=$(recstate pid)
  case ${p:-} in '' | *[!0-9]*) return 1 ;; esac
  [ -d "/proc/$p" ] || return 1
  grep -q '^State:[[:space:]]*Z' "/proc/$p/status" 2>/dev/null && return 1
  return 0
}

PASS=0
FAIL=0
ok() { printf 'PASS  %s\n' "$1"; PASS=$((PASS + 1)); }
bad() { printf 'FAIL  %s\n' "$1"; FAIL=$((FAIL + 1)); }

expect() {  # label, actual, expected
  if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (got '$2', wanted '$3')"; fi
}

expect_has() {  # label, file, needle
  if grep -qF -- "$3" "$2" 2>/dev/null; then ok "$1"; else bad "$1 ('$3' not in ${2##*/})"; fi
}

expect_hasnt() {  # label, file, needle
  if grep -qF -- "$3" "$2" 2>/dev/null; then bad "$1 ('$3' found in ${2##*/})"; else ok "$1"; fi
}

expect_count() {  # label, file, needle, count
  n=$(grep -cF -- "$3" "$2" 2>/dev/null || true)
  expect "$1" "${n:-0}" "$4"
}

recorder_gone() {
  if running; then bad "$1 (pw-record still running)"; else ok "$1"; fi
}

files_left() {
  n=$(find "$T/run/whisper-asr-dictate" -type f 2>/dev/null | wc -l)
  expect "$1" "$n" "0"
}

LOG=$T/state/whisper-asr/dictate.log

echo "== toggle: start, stop, transcribe, type"
reset
dictate
expect "start exits 0" "$RC" "0"
expect "mode recorded as dictate" "$(recstate mode)" "dictate"
running && ok "pw-record is running after the first press" || bad "pw-record is not running after the first press"
expect_has "start notifies Listening" "$T/notify.txt" "Listening"
expect_count "start sends no request" "$T/urls.txt" "http" "0"
dictate
expect "stop exits 0" "$RC" "0"
expect_has "stop posts to transcriptions" "$T/urls.txt" "/v1/audio/transcriptions"
expect_has "model defaults to large-v3-turbo" "$T/curl.log" "FIELD model=large-v3-turbo"
expect_has "response_format=json" "$T/curl.log" "FIELD response_format=json"
expect_has "file field is the wav" "$T/curl.log" "FIELD file=@"
expect_count "language is omitted when auto" "$T/curl.log" "FIELD language=" "0"
expect "text typed at the cursor" "$(cat "$T/typed.txt")" "hello from dictation"
expect_has "Done notified" "$T/notify.txt" "Done"
expect_count "one request only" "$T/urls.txt" "http" "1"
files_left "recording cleaned up after typing"
recorder_gone "recorder stopped"
expect_hasnt "transcript is not written to the log" "$LOG" "hello from dictation"

echo "== --translate posts to /v1/audio/translations"
reset
dictate --translate
expect "translate start exits 0" "$RC" "0"
expect "mode recorded as translate" "$(recstate mode)" "translate"
dictate
expect "translate stop exits 0" "$RC" "0"
expect_has "stop posts to translations" "$T/urls.txt" "/v1/audio/translations"
expect_hasnt "translations only, no transcriptions" "$T/urls.txt" "/v1/audio/transcriptions"
expect "text typed" "$(cat "$T/typed.txt")" "hello from dictation"

echo "== vocabulary becomes the prompt"
reset
dictate
dictate
expect_has "enabled terms only, app order" "$T/curl.log" "FIELD prompt=Names and terms: Zubeida, Hermes"
reset
write_vocab '{"on":false,"budget":550,"terms":[{"term":"Zubeida","enabled":true}]}'
dictate
dictate
expect_count "vocabulary off = no prompt field" "$T/curl.log" "FIELD prompt=" "0"
reset
: >"$T/vocab_fail"
dictate
dictate
expect "vocabulary failure still transcribes" "$RC" "0"
expect "text typed anyway" "$(cat "$T/typed.txt")" "hello from dictation"
expect_count "no prompt field on a failed vocabulary call" "$T/curl.log" "FIELD prompt=" "0"

echo "== password"
reset
write_config 'PASSWORD=s3cret'
dictate
dictate
expect_has "bearer header sent" "$T/curl.log" "HEADER Authorization: Bearer s3cret"
expect_hasnt "password never logged" "$LOG" "s3cret"
reset
dictate
dictate
expect_count "no header without a password" "$T/curl.log" "HEADER Authorization" "0"

echo "== stale state is discarded, then a fresh recording starts"
reset
kill_recordings
d=$T/run/whisper-asr-dictate
printf 'pid=999999\nmode=dictate\nstarted=%s\n' "$(date +%s)" >"$d/rec.state"
printf 'RIFF...' >"$d/rec.wav"
dictate
expect "stale press exits 0" "$RC" "0"
expect_has "stale take reported" "$T/notify.txt" "previous recording was lost"
expect "a new recording runs" "$(recstate mode)" "dictate"
running && ok "new pw-record is running" || bad "new pw-record is not running"
expect_count "the stale take is not posted" "$T/urls.txt" "http" "0"

echo "== --cancel"
reset
dictate
dictate --cancel
expect "cancel exits 0" "$RC" "0"
expect_count "cancel posts nothing" "$T/urls.txt" "http" "0"
expect "cancel types nothing" "$(cat "$T/typed.txt")" ""
expect_has "cancel is notified" "$T/notify.txt" "discarded"
files_left "cancel cleans up"
recorder_gone "cancel stops the recorder"

echo "== missing dependencies"
reset
TEST_PATH=$BIN4
dictate
expect "missing pw-record exits 1" "$RC" "1"
expect_has "missing pw-record is named" "$T/out" "missing pw-record"
reset
TEST_PATH=$BIN3
dictate
expect "no wtype and no wl-copy exits 1" "$RC" "1"
expect_has "typing dependency is named" "$T/out" "wtype"
expect_count "nothing is recorded without a way to type" "$T/notify.txt" "Listening" "0"
reset
dictate
TEST_PATH=$BIN2
dictate
expect "stop without wtype still exits 0" "$RC" "0"
expect "falls back to the clipboard" "$(cat "$T/clipboard.txt")" "hello from dictation"
expect_has "clipboard fallback is notified" "$T/notify.txt" "Copied"

echo "== app errors type nothing"
reset
write_reply '{"text":"   "}'
dictate
dictate
expect "empty transcript exits 4" "$RC" "4"
expect "empty transcript types nothing" "$(cat "$T/typed.txt")" ""
files_left "empty take cleaned up"
reset
FAKE_CODE=401
dictate
dictate
expect "401 exits 3" "$RC" "3"
expect_has "401 points at the password" "$T/out" "PASSWORD"
expect "401 types nothing" "$(cat "$T/typed.txt")" ""
reset
FAKE_CODE=000
dictate
dictate
expect "unreachable app exits 3" "$RC" "3"
expect_has "unreachable app is named" "$T/out" "cannot reach the app"
expect "unreachable app types nothing" "$(cat "$T/typed.txt")" ""
[ -f "$T/state/whisper-asr/failed.wav" ] && ok "the failed take is kept for a retry" || bad "the failed take was thrown away"
reset
FAKE_CODE=405
dictate --translate
dictate
expect "missing translations endpoint exits 3" "$RC" "3"
expect_has "missing translations endpoint is explained" "$T/out" "no /v1/audio/translations"
expect "nothing is typed" "$(cat "$T/typed.txt")" ""

reset
FAKE_CODE=503
write_reply '{"error":{"message":"transcription worker is offline"}}'
dictate
dictate
expect "worker offline exits 3" "$RC" "3"
expect_has "worker offline is explained" "$T/out" "no transcription worker online"
reset
FAKE_CODE=404
write_reply '{"error":{"message":"model_not_installed: large-v3"}}'
dictate --translate
dictate
expect "translations 404 exits 3" "$RC" "3"
expect_has "an app error on translations is shown, not the build gap" "$T/out" "model_not_installed"

echo "== config"
reset
write_config 'PASSWORD=abc'
chmod 644 "$T/cfg/whisper-asr/dictate.conf"
dictate
expect "group/world-readable config exits 1" "$RC" "1"
expect_has "config mode is explained" "$T/out" "group/world accessible"
expect_count "nothing is recorded with a bad config" "$T/notify.txt" "Listening" "0"
reset
write_config 'APP_URL=ftp://x'
dictate
expect "bad APP_URL exits 1" "$RC" "1"
expect_has "bad APP_URL is explained" "$T/out" "must start with http"
reset
write_config 'MAX_SECONDS=abc'
dictate
expect "bad MAX_SECONDS exits 1" "$RC" "1"
reset
dictate --nonsense
expect "unknown option exits 1" "$RC" "1"

reset
rm -f "$T/cfg/whisper-asr/dictate.conf"
dictate
dictate
expect "no config falls back to the defaults" "$RC" "0"
expect "defaults still transcribe and type" "$(cat "$T/typed.txt")" "hello from dictation"
reset
dictate --help
expect "--help exits 0" "$RC" "0"
expect_has "--help shows the usage" "$T/out" "usage:"

echo "== lock"
reset
mkdir -p "$T/run/whisper-asr-dictate/lock"
printf '%s\n' "$$" >"$T/run/whisper-asr-dictate/lock/pid"
dictate
expect "a held lock is benign" "$RC" "0"
expect_has "busy is notified" "$T/notify.txt" "Already running"
if [ -f "$T/run/whisper-asr-dictate/rec.state" ]; then bad "busy press started a recording"; else ok "busy press started no recording"; fi
rm -rf "$T/run/whisper-asr-dictate/lock"
reset
mkdir -p "$T/run/whisper-asr-dictate/lock"
printf '999999\n' >"$T/run/whisper-asr-dictate/lock/pid"
dictate
expect "a stale lock is broken" "$RC" "0"
expect "recording starts after a stale lock" "$(recstate mode)" "dictate"

echo "== a press is forwarded to the running app"
reset
mkdir -p "$T/run/whisper-asr"
cat >"$T/fakesock.py" <<'PY'
import os, socket, sys
path, log = sys.argv[1], sys.argv[2]
try:
    os.unlink(path)
except FileNotFoundError:
    pass
open(log, "a").close()
srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
srv.bind(path)
srv.listen(8)
while True:
    conn, _ = srv.accept()
    with conn:
        verb = conn.makefile("rb").readline().decode().strip()
        with open(log, "a") as f:
            f.write(verb + "\n")
        conn.sendall(b"ok\n")
PY
python3 "$T/fakesock.py" "$T/run/whisper-asr/dictate.sock" "$T/fwd.txt" &
FWD=$!
i=0
while [ ! -S "$T/run/whisper-asr/dictate.sock" ] && [ "$i" -lt 50 ]; do sleep 0.1; i=$((i + 1)); done
dictate
expect "a forwarded press exits 0" "$RC" "0"
expect "the toggle verb reached the app" "$(cat "$T/fwd.txt" 2>/dev/null)" "toggle"
if [ -f "$T/run/whisper-asr-dictate/rec.state" ]; then bad "the script recorded anyway"; else ok "no second recorder started"; fi
dictate --translate
expect "translate is forwarded too" "$(tail -n 1 "$T/fwd.txt" 2>/dev/null)" "translate"
mkdir -p "$T/run/whisper-asr-dictate/lock"
printf '%s\n' "$$" >"$T/run/whisper-asr-dictate/lock/pid"
dictate
expect "a press reaches the app even while the take lock is held" "$RC" "0"
expect_count "the app got a third press" "$T/fwd.txt" "toggle" "2"
expect_count "a forwarded press never says Already running" "$T/notify.txt" "Already running" "0"
rm -rf "$T/run/whisper-asr-dictate/lock"
kill "$FWD" 2>/dev/null
wait "$FWD" 2>/dev/null
FWD=
rm -f "$T/run/whisper-asr/dictate.sock"

echo "== a recorder that ignores SIGINT is escalated and the take still posts"
reset
TEST_PATH=$BIN5
dictate
TEST_PATH=$BIN
dictate
expect "stubborn recorder stop exits 0" "$RC" "0"
expect "stubborn recorder still transcribed" "$(cat "$T/typed.txt")" "hello from dictation"
expect_has "the escalation is logged" "$LOG" "killing it"
recorder_gone "the stubborn recorder was killed"

echo "== a fixed language is sent"
reset
write_config 'LANGUAGE=ar'
dictate
dictate
expect_has "LANGUAGE is forwarded" "$T/curl.log" "FIELD language=ar"

echo "== max duration stops by itself"
reset
write_config 'MAX_SECONDS=1'
dictate
expect "max-duration start exits 0" "$RC" "0"
sleep 2
expect "max duration types the text" "$(cat "$T/typed.txt")" "hello from dictation"
files_left "max duration cleans up"
recorder_gone "max duration stops the recorder"

echo "== hold mode: the app owns the chord, this script says so and stays a toggle (#48 C2)"
reset
mkdir -p "$T/state/whisper-asr"
printf '{"mode": "hold", "requested": "hold", "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"}, "hold_available": true, "written_at": 1}\n' \
  >"$T/state/whisper-asr/shortcuts.json"
PATH=$BIN:$TOOLS XDG_RUNTIME_DIR=$T/run XDG_CONFIG_HOME=$T/cfg XDG_STATE_HOME=$T/state HOME=$T/home \
  "$SCRIPT" >"$T/out" 2>"$T/err"
RC=$?
expect "hold mode: the press still starts a take" "$RC" "0"
expect_has "hold mode: stderr says the running app is needed" "$T/err" \
  "hold mode needs the running app; using a toggle take"
expect "hold mode: the note is the script's only extra output" "$(cat "$T/out")" ""
dictate
expect "hold mode: the toggle take completes" "$RC" "0"
expect "hold mode: the text is still typed" "$(cat "$T/typed.txt")" "hello from dictation"
rm -f "$T/state/whisper-asr/shortcuts.json"
reset
PATH=$BIN:$TOOLS XDG_RUNTIME_DIR=$T/run XDG_CONFIG_HOME=$T/cfg XDG_STATE_HOME=$T/state HOME=$T/home \
  "$SCRIPT" >"$T/out" 2>"$T/err"
expect "toggle mode: no hold note" "$(cat "$T/err")" ""
expect "toggle mode: the press starts as before" "$RC" "0"

echo "== dictate.conf.example stays sourceable and documents the new keys"
(
  # shellcheck disable=SC1090,SC1091
  . "$HERE/dictate.conf.example"
  printf '%s|%s|%s|%s\n' "$AUTO_STOP_SILENCE" "$SILENCE_SEC" "$SILENCE_RMS" "$SHOW_MIC_BUBBLE"
) >"$T/example.env" 2>"$T/example.err" && example_rc=0 || example_rc=$?
expect "the example config sources cleanly" "$example_rc" "0"
expect "the example carries the new defaults" "$(cat "$T/example.env")" "on|2.5|0.01|on"

echo
echo "== $PASS passed, $FAIL failed"
[ "$FAIL" -eq 0 ] || exit 1
exit 0
