#!/bin/sh
# Whisper Dictate — Linux/Wayland half of P8 (owner 2026-10-23).
#
# Toggle dictation from a KDE/GNOME keyboard shortcut: press once to start recording, press the same
# shortcut again to stop. The audio is posted to the local app, the text is typed at the cursor with
# `wtype`, and the recording is deleted. This script has no key listener of its own, so it is always a
# toggle: on a machine set to Hold to talk the chord belongs to the running app (design #48), and a press
# that reaches this script instead says so on stderr and still works as a toggle.
#
#   dictate.sh              start / stop dictation (language auto-detected, text in the spoken language)
#   dictate.sh --translate  start / stop dictation into English (POST /v1/audio/translations)
#   dictate.sh --cancel     throw the current recording away (no request, nothing typed)
#
# The mode is fixed when the recording starts, so the second press only needs the plain command.
# Config: ~/.config/whisper-asr/dictate.conf (mode 0600 — see dictate.conf.example).
# Needs: pw-record (PipeWire), curl, python3, wtype (wl-copy as a fallback), notify-send if present.
# Nothing is installed and nothing runs in Docker.
#
# Exit codes: 0 ok · 1 usage/config/dependency · 2 recording · 3 app/HTTP · 4 nothing heard.
set -u
umask 077

PROG=$(basename "$0")
CONF=${XDG_CONFIG_HOME:-${HOME:-/tmp}/.config}/whisper-asr/dictate.conf
if [ -n "${XDG_RUNTIME_DIR:-}" ]; then RUNDIR=$XDG_RUNTIME_DIR/whisper-asr-dictate
else RUNDIR=/tmp/whisper-asr-dictate-$(id -u); fi   # per user, like dictate_core.runtime_dir()
STATEDIR=${XDG_STATE_HOME:-${HOME:-/tmp}/.local/state}/whisper-asr
LOG=$STATEDIR/dictate.log
WAV=$RUNDIR/rec.wav
STATE=$RUNDIR/rec.state
BODY=$RUNDIR/response.json
LOCK=

# the script calls itself for the max-duration stop; keep an absolute path for that
SELF=$0
case $SELF in
  /*) ;;
  *) SELF=$(cd "$(dirname "$0")" 2>/dev/null && pwd)/$(basename "$0") ;;
esac

# Config defaults (a config file overrides any of these; see dictate.conf.example).
APP_URL=http://127.0.0.1:8010
PASSWORD=
MODEL=large-v3-turbo
LANGUAGE=auto
MAX_SECONDS=300
CLEANUP=off             # GS-6 clean-up (off | on | translate-only); the rules are dictate_core.py's
CLEANUP_STYLE=light
CLEANUP_TIMEOUT_SEC=15

REQUEST_TIMEOUT=180     # the app waits for the job, so this is a whole-transcription timeout

MODE=dictate
CANCEL=0
AUTO=0                  # internal: the max-duration watchdog stops the recording

# ------------------------------------------------------------------ helpers
log() {  # diagnostics only: never the transcript, never the password
  [ -d "$STATEDIR" ] || mkdir -p "$STATEDIR" 2>/dev/null || return 0
  printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*" >>"$LOG" 2>/dev/null || true
}

say() {  # desktop notification; optional tool, never a failure
  command -v notify-send >/dev/null 2>&1 || return 0
  notify-send -a "Whisper Dictate" -t "${2:-3000}" "Dictation" "$1" >/dev/null 2>&1 || true
  return 0
}

fail() {  # $1 exit code, $2... message; never types anything
  code=$1
  shift
  log "error($code): $*"
  say "Failed: $*" 6000
  printf '%s: %s\n' "$PROG" "$*" >&2
  exit "$code"
}

usage() {
  cat <<EOF
usage: $PROG [--translate] [--cancel]

  (no option)   start recording; run it again to stop, transcribe and type at the cursor
  --translate   the same, but English translation (/v1/audio/translations)
  --cancel      discard the current recording without sending it

config: $CONF (mode 0600, see dictate.conf.example)
EOF
}

need() {  # $1 command, $2 how to get it
  command -v "$1" >/dev/null 2>&1 || fail 1 "missing $1 — $2"
}

# ------------------------------------------------------------------ config
load_config() {
  [ -f "$CONF" ] || { log "no config at $CONF; using defaults"; return 0; }

  # The file holds the access password: refuse anything group/world accessible.
  mode=$(stat -c %a "$CONF" 2>/dev/null || echo "")
  case $mode in
    '' | *[!0-7]*) fail 1 "cannot read the mode of $CONF (stat failed)" ;;
  esac
  if [ $((0$mode & 077)) -ne 0 ]; then
    fail 1 "config $CONF is group/world accessible (mode $mode) — run: chmod 600 $CONF"
  fi

  # shellcheck disable=SC1090  # the owner's own config
  . "$CONF"

  case $APP_URL in
    http://* | https://*) ;;
    *) fail 1 "APP_URL in $CONF must start with http:// or https://" ;;
  esac
  APP_URL=${APP_URL%/}
  case $LANGUAGE in
    '' | *[!a-z]*) fail 1 "LANGUAGE in $CONF must be a language code or auto" ;;
  esac
  case $MAX_SECONDS in
    '' | *[!0-9]*) fail 1 "MAX_SECONDS in $CONF must be a number of seconds (0 = no limit)" ;;
  esac
  [ -n "$MODEL" ] || fail 1 "MODEL in $CONF must not be empty"
  log "config loaded ($CONF)"
}

# ------------------------------------------------------------------ state
state_get() {  # $1 key
  sed -n "s/^$1=//p" "$STATE" 2>/dev/null | head -n 1
}

state_clear() {
  wd=$(state_get watchdog)
  # Under --stop-auto this process *is* the watchdog (see stop_recorder).
  if [ "$AUTO" != 1 ] && [ -n "${wd:-}" ]; then kill "$wd" 2>/dev/null; fi
  rm -f "$STATE" "$WAV" "$BODY" "$RUNDIR/vocab.json" "$RUNDIR/curl.err" "$RUNDIR/rec.out" "$RUNDIR/text.txt" \
    "$RUNDIR/cleanup.req" "$RUNDIR/cleanup.json" "$RUNDIR/cleaned.txt" "$RUNDIR/auth.h"
}

is_recorder() {  # $1 pid — guard against pid reuse after a crash
  [ -r "/proc/$1/cmdline" ] || return 1
  tr '\0' ' ' <"/proc/$1/cmdline" 2>/dev/null | grep -q 'pw-record'
}

proc_alive() {  # $1 pid; a zombie counts as dead (its parent may never reap it)
  [ -d "/proc/$1" ] || return 1
  grep -q '^State:[[:space:]]*Z' "/proc/$1/status" 2>/dev/null && return 1
  return 0
}

recording_alive() {
  p=$(state_get pid)
  case ${p:-} in '' | *[!0-9]*) return 1 ;; esac
  proc_alive "$p" || return 1
  is_recorder "$p"
}

# ------------------------------------------------------------------ lock
take_lock() {
  LOCK=$RUNDIR/lock
  if mkdir "$LOCK" 2>/dev/null; then
    printf '%s\n' "$$" >"$LOCK/pid"
    return 0
  fi
  # Somebody holds it: still running (busy), or left behind by a killed script.
  holder=
  i=0
  while [ "$i" -lt 20 ]; do
    holder=$(cat "$LOCK/pid" 2>/dev/null || true)
    [ -n "$holder" ] && break
    sleep 0.1
    i=$((i + 1))
  done
  if [ -n "$holder" ] && proc_alive "$holder"; then
    log "busy (lock held by pid $holder); ignoring this press"
    say "Already running"
    exit 0
  fi
  log "removing a stale lock (pid ${holder:-unknown})"
  rm -rf "$LOCK"
  mkdir "$LOCK" 2>/dev/null || fail 1 "cannot take the lock $LOCK"
  printf '%s\n' "$$" >"$LOCK/pid"
}

release_lock() {
  [ -n "$LOCK" ] && rm -rf "$LOCK" 2>/dev/null
  LOCK=
}
trap release_lock 0 1 2 15

# ------------------------------------------------------------------ recording
start_recording() {
  need pw-record "it comes with PipeWire"
  need curl "needed to reach the app"
  need python3 "needed to read the app's reply"
  command -v wtype >/dev/null 2>&1 || command -v wl-copy >/dev/null 2>&1 ||
    fail 1 "missing wtype (and wl-copy) — nothing could type the text"

  rm -f "$STATE" "$WAV" "$BODY" "$RUNDIR/curl.err"
  # 16 kHz mono s16 WAV: exactly what the app wants, no conversion needed.
  pw-record --rate 16000 --channels 1 --format s16 "$WAV" >"$RUNDIR/rec.out" 2>&1 &
  rp=$!
  sleep 0.3       # give it a moment to fail (no PipeWire / no microphone)
  if ! proc_alive "$rp"; then
    err=$(tail -n 1 "$RUNDIR/rec.out" 2>/dev/null)
    rm -f "$WAV"
    fail 2 "pw-record stopped immediately${err:+: $err}"
  fi

  {
    printf 'pid=%s\n' "$rp"
    printf 'mode=%s\n' "$MODE"
    printf 'started=%s\n' "$(date +%s)"
  } >"$STATE"

  # Max duration: a tiny watchdog stops the recording like a second key press would.
  if [ "$MAX_SECONDS" -gt 0 ]; then
    (
      trap '' HUP
      trap - 0                 # never touch the caller's lock from here
      LOCK=
      n=0
      while [ "$n" -lt "$MAX_SECONDS" ]; do
        sleep 1
        n=$((n + 1))
        [ "$(sed -n 's/^pid=//p' "$STATE" 2>/dev/null | head -n 1)" = "$rp" ] || exit 0
      done
      exec sh "$SELF" --stop-auto
    ) >/dev/null 2>&1 &
    printf 'watchdog=%s\n' "$!" >>"$STATE"
  fi

  if [ "$MODE" = translate ]; then
    say "Listening… (English)"
  else
    say "Listening…"
  fi
  log "recording started (pid $rp, mode $MODE, max ${MAX_SECONDS}s)"
}

stop_recorder() {  # SIGINT first (pw-record flushes the WAV), then escalate
  p=$(state_get pid)
  wd=$(state_get watchdog)
  # The max-duration watchdog is this very process when it calls us: never signal ourselves.
  if [ "$AUTO" != 1 ] && [ -n "${wd:-}" ]; then kill "$wd" 2>/dev/null; fi
  case ${p:-} in '' | *[!0-9]*) return 0 ;; esac
  kill -INT "$p" 2>/dev/null
  i=0
  while [ "$i" -lt 20 ]; do          # 2 s: pw-record closes the file on SIGINT
    proc_alive "$p" || return 0
    sleep 0.1
    i=$((i + 1))
  done
  log "pw-record ignored SIGINT; sending TERM"
  kill -TERM "$p" 2>/dev/null
  i=0
  while [ "$i" -lt 5 ]; do
    proc_alive "$p" || return 0
    sleep 0.1
    i=$((i + 1))
  done
  log "pw-record ignored TERM; killing it (the WAV header may be incomplete)"
  kill -KILL "$p" 2>/dev/null
  return 0
}

# ------------------------------------------------------------------ app
err_message() {  # $1 body file -> the app's error message, one line
  python3 - "$1" <<'PY' 2>/dev/null || true
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    sys.exit(0)
e = d.get("error") if isinstance(d, dict) else None
if isinstance(e, dict):
    print((e.get("message") or e.get("code") or "").strip())
elif isinstance(e, str):
    print(e.strip())
PY
}

auth_file() {  # -> the path of a 0600 header file holding the bearer (empty when there is no password)
  # The password never goes on a command line (`ps` shows every argv to other users); curl reads `-H @file`.
  [ -n "$PASSWORD" ] || return 0
  _af=$RUNDIR/auth.h
  ( umask 077; printf 'Authorization: Bearer %s\n' "$PASSWORD" > "$_af" ) || return 0
  printf '%s' "$_af"
}

vocabulary_prompt() {  # the saved terms, in the same shape the app would send; empty on any failure
  v=$RUNDIR/vocab.json
  a=$(auth_file)
  if [ -n "$a" ]; then
    code=$(curl -sS -m 10 -o "$v" -w '%{http_code}' -H "@$a" \
      "$APP_URL/api/vocabulary" 2>/dev/null)
  else
    code=$(curl -sS -m 10 -o "$v" -w '%{http_code}' "$APP_URL/api/vocabulary" 2>/dev/null)
  fi
  [ "${code:-000}" = 200 ] || { log "vocabulary: HTTP ${code:-000}; sending no prompt"; return 0; }
  python3 - "$v" <<'PY' 2>/dev/null || true
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    sys.exit(0)
if not isinstance(d, dict) or not d.get("on", True):
    sys.exit(0)
budget = d.get("budget")
if not isinstance(budget, int) or budget <= 0:
    budget = 550
block = ""                      # whole terms only, in the app's prompt order
for t in d.get("terms") or []:
    if not isinstance(t, dict) or not t.get("enabled", True):
        continue
    text = " ".join(str(t.get("term") or "").split())
    if not text:
        continue
    sep = ", " if block else "Names and terms: "
    if len(block) + len(sep) + len(text) > budget:
        break
    block += sep + text
sys.stdout.write(block)
PY
}

post_audio() {  # $1 endpoint -> sets CODE to the HTTP status (000 = unreachable)
  PROMPT=$(vocabulary_prompt)
  set -- -sS -m "$REQUEST_TIMEOUT" -o "$BODY" -w '%{http_code}' -X POST "$APP_URL$1" \
    -F "file=@$WAV;type=audio/wav" -F "model=$MODEL" -F "response_format=json"
  if [ "$LANGUAGE" != auto ] && [ -n "$LANGUAGE" ]; then
    set -- "$@" -F "language=$LANGUAGE"
  fi
  if [ -n "$PROMPT" ]; then
    set -- "$@" -F "prompt=$PROMPT"
  fi
  a=$(auth_file)
  if [ -n "$a" ]; then
    set -- "$@" -H "@$a"
  fi
  CODE=$(curl "$@" 2>"$RUNDIR/curl.err")
  [ -n "${CODE:-}" ] || CODE=000
}

type_text() {  # $1 text — 0 typed/copied, 1 nothing could
  if command -v wtype >/dev/null 2>&1; then
    printf '%s' "$1" | wtype - >/dev/null 2>&1 && return 0
    log "wtype failed; falling back to the clipboard"
  fi
  if command -v wl-copy >/dev/null 2>&1; then
    printf '%s' "$1" | wl-copy >/dev/null 2>&1 || return 1
    say "Copied — press Ctrl+V to paste"
    log "typed via the clipboard (wl-copy)"
    return 0
  fi
  return 1
}

# ------------------------------------------------------------------ clean-up + dictionary guard (GS-6)
# The rules live in dictate_core.py (shared with the app, dictate/testdata/cleanup.json): this script finds it next
# to itself (the repo) or where the installer puts it, and only does the HTTP with curl. Without it a take is typed
# as spoken, as before, and the log says why. Never logs the text.
core_dir() {
  for d in "$(dirname "$SELF")" "${XDG_DATA_HOME:-${HOME:-/tmp}/.local/share}/whisper-dictate"; do
    [ -f "$d/dictate_core.py" ] && { printf '%s' "$d"; return 0; }
  done
  return 1
}

core_py() {  # code args... — run python with dictate_core imported as `c` (the text arrives in $RUNDIR/text.txt)
  _cd=$(core_dir) || return 3
  _pycode=$1; shift
  python3 -I -c "import sys; sys.path.insert(0, sys.argv[1]); import dictate_core as c
$_pycode" "$_cd" "$@" 2>/dev/null
}

is_dictionary_echo() {  # transcript -> 0 when it is only the dictionary list (always on, even with clean-up off)
  [ -n "${PROMPT:-}" ] || return 1
  printf '%s' "$1" > "$RUNDIR/text.txt"
  core_py 'sys.exit(0 if c.is_vocabulary_echo(open(sys.argv[3], encoding="utf-8").read(), sys.argv[2]) else 1)' \
    "$PROMPT" "$RUNDIR/text.txt"
}

clean_up() {  # mode transcript -> CLEAN_TEXT (what to type) and CLEAN_KIND (cleaned|guarded|dictionary-echo|fallback|skip)
  CLEAN_TEXT=$2; CLEAN_KIND=skip; CLEAN_LINE=
  printf '%s' "$2" > "$RUNDIR/text.txt"
  _plan=$(core_py 'm = c.normalise_cleanup_mode(sys.argv[2])
if not c.cleanup_applies(m, sys.argv[3]): sys.exit(1)
lang = "en" if sys.argv[3] == "translate" else (None if sys.argv[5] in ("", "auto") else sys.argv[5])
t = c.parse_cleanup_timeout(sys.argv[6])
open(sys.argv[7], "wb").write(c.cleanup_body(open(sys.argv[4], encoding="utf-8").read(), sys.argv[8], lang, t))
print(t + int(c.CLEANUP_CLIENT_SLACK))' "$CLEANUP" "$1" "$RUNDIR/text.txt" "$LANGUAGE" "$CLEANUP_TIMEOUT_SEC" \
    "$RUNDIR/cleanup.req" "$CLEANUP_STYLE")
  case $? in
    0) ;;
    3) log "clean-up: dictate_core.py not found — typing the text as spoken"; return 0 ;;
    *) return 0 ;;
  esac
  set -- -sS -m "$_plan" -o "$RUNDIR/cleanup.json" -w '%{http_code}' -X POST "$APP_URL/v1/text/cleanup" \
    -H "Content-Type: application/json" --data-binary "@$RUNDIR/cleanup.req"
  a=$(auth_file)
  [ -n "$a" ] && set -- "$@" -H "@$a"
  _code=$(curl "$@" 2>"$RUNDIR/curl.err"); _rc=$?
  [ -n "${_code:-}" ] || _code=000
  [ -f "$RUNDIR/cleanup.json" ] || : > "$RUNDIR/cleanup.json"
  _out=$(core_py 'code, rc = int(sys.argv[2]), int(sys.argv[3])
if code == 0:
    r = c.classify_cleanup_transport("timed out" if rc == 28 else "connection refused")
else:
    r = c.classify_cleanup(code, open(sys.argv[4], "rb").read())
if r.kind in ("cleaned", "guarded"):
    open(sys.argv[5], "w", encoding="utf-8").write(r.text)
print(r.kind + "\t" + (c.cleanup_pill_line(r.fallback, r.reason) if r.kind == "fallback" else r.reason))' \
    "$_code" "$_rc" "$RUNDIR/cleanup.json" "$RUNDIR/cleaned.txt")
  CLEAN_KIND=${_out%%"	"*}; CLEAN_LINE=${_out#*"	"}
  log "POST /v1/text/cleanup -> HTTP $_code ($CLEAN_KIND)"
  case $CLEAN_KIND in
    cleaned | guarded) CLEAN_TEXT=$(cat "$RUNDIR/cleaned.txt") ;;
    dictionary-echo) ;;
    *) CLEAN_KIND=fallback; [ -n "$CLEAN_LINE" ] || CLEAN_LINE="the app didn't answer"
       log "clean-up: $CLEAN_LINE — typing the text as spoken" ;;
  esac
  rm -f "$RUNDIR/cleanup.req" "$RUNDIR/cleanup.json" "$RUNDIR/cleaned.txt"
  return 0
}

keep_failed_audio() {  # the take would be lost otherwise; keep it for a manual retry
  [ -s "$WAV" ] || return 0
  [ -d "$STATEDIR" ] || mkdir -p "$STATEDIR" 2>/dev/null || return 0
  cp "$WAV" "$STATEDIR/failed.wav" 2>/dev/null && log "saved the failed take to $STATEDIR/failed.wav"
  return 0
}

stop_and_send() {
  mode=$(state_get mode)
  started=$(state_get started)
  [ -n "${mode:-}" ] || mode=dictate
  stop_recorder

  secs=0
  case ${started:-} in
    '' | *[!0-9]*) ;;
    *) now=$(date +%s); secs=$((now - started)) ;;
  esac
  log "recording stopped after ${secs}s (mode $mode)"

  if [ ! -s "$WAV" ]; then
    state_clear
    fail 2 "no audio was recorded (is the microphone available?)"
  fi
  size=$(wc -c <"$WAV" 2>/dev/null || echo 0)
  if [ "$size" -lt 3200 ]; then
    state_clear
    fail 4 "that was too short — press the key, speak, then press it again"
  fi

  if [ "$mode" = translate ]; then
    endpoint=/v1/audio/translations
  else
    endpoint=/v1/audio/transcriptions
  fi
  post_audio "$endpoint"
  log "POST $endpoint -> HTTP $CODE (${secs}s, ${size} bytes, mode $mode)"

  case $CODE in
    200) ;;
    000)
      keep_failed_audio
      reason=$(tail -n 1 "$RUNDIR/curl.err" 2>/dev/null)
      state_clear
      fail 3 "cannot reach the app at $APP_URL${reason:+ ($reason)} — is it running? (make status)"
      ;;
    401)
      keep_failed_audio
      state_clear
      fail 3 "the app rejected the password — set PASSWORD in $CONF (chmod 600)"
      ;;
    503)
      keep_failed_audio
      msg=$(err_message "$BODY")
      state_clear
      fail 3 "the app has no transcription worker online${msg:+ ($msg)} — is the GPU worker up? (make status)"
      ;;
    404 | 405)
      msg=$(err_message "$BODY")
      # Until the P8 backend adds /v1/audio/translations, the app answers a bare 405 for it.
      if [ "$endpoint" = /v1/audio/translations ]; then
        case $msg in
          "" | "Method Not Allowed" | "Not Found" | "Not Found.")
            keep_failed_audio
            state_clear
            fail 3 "this app build has no /v1/audio/translations yet — use the plain dictation key for now"
            ;;
        esac
      fi
      keep_failed_audio
      state_clear
      fail 3 "the app returned HTTP $CODE${msg:+: $msg}"
      ;;
    *)
      keep_failed_audio
      msg=$(err_message "$BODY")
      state_clear
      fail 3 "the app returned HTTP $CODE${msg:+: $msg}"
      ;;
  esac

  text=$(python3 - "$BODY" <<'PY' 2>/dev/null
import json, sys
try:
    d = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    sys.exit(2)
t = d.get("text") if isinstance(d, dict) else None
if not isinstance(t, str):
    sys.exit(3)
print(" ".join(t.split()))
PY
  )
  case $? in
    0) ;;
    *)
      keep_failed_audio
      state_clear
      fail 3 "the app's reply had no text (unexpected response)"
      ;;
  esac

  if [ -z "$text" ]; then
    state_clear
    fail 4 "nothing was heard — press the key, speak, then press it again"
  fi

  # GS-6: a transcript that is only the dictionary list is never typed (always on, even with clean-up off).
  if is_dictionary_echo "$text"; then
    state_clear
    fail 4 "Heard only your dictionary words — nothing to paste"
  fi
  clean_up "$mode" "$text"
  if [ "$CLEAN_KIND" = dictionary-echo ]; then
    state_clear
    fail 4 "Heard only your dictionary words — nothing to paste"
  fi
  text=$CLEAN_TEXT

  if ! type_text "$text"; then
    keep_failed_audio
    state_clear
    fail 3 "could not type the text (no wtype, and wl-copy failed) — the take is in $STATEDIR/failed.wav"
  fi
  state_clear
  # S8: said only once the words really went in.
  [ "$CLEAN_KIND" = fallback ] && say "Pasted as spoken — $CLEAN_LINE"
  say "Done"
  log "typed ${#text} characters"
}

# ------------------------------------------------------------------ main
for arg in "$@"; do
  case $arg in
    --translate) MODE=translate ;;
    --cancel) CANCEL=1 ;;
    --stop-auto) AUTO=1 ;;    # internal: the max-duration watchdog
    -h | --help) usage; exit 0 ;;
    *) usage >&2; fail 1 "unknown option: $arg" ;;
  esac
done

mkdir -p "$RUNDIR" 2>/dev/null || fail 1 "cannot create $RUNDIR"
# The take folder must be ours: a real directory (not a symlink) owned by this user, then 0700.
{ [ -d "$RUNDIR" ] && [ ! -L "$RUNDIR" ] && [ -O "$RUNDIR" ]; } || fail 1 "$RUNDIR is not a private folder of this user"
chmod 700 "$RUNDIR" 2>/dev/null || fail 1 "cannot make $RUNDIR private"

# The GUI app (whisper-dictate) owns the take when it is running: forward the press to its socket
# instead of starting a second recorder. When nobody answers, everything below is unchanged.
if [ -n "${XDG_RUNTIME_DIR:-}" ]; then APPSOCK=$XDG_RUNTIME_DIR/whisper-asr/dictate.sock
else APPSOCK=/tmp/whisper-asr-$(id -u)/dictate.sock; fi   # dictate_core.app_runtime_dir()
forward_to_app() {  # $1 verb; 0 when the running app answered
  [ -S "$APPSOCK" ] || return 1
  appdir=$(dirname "$APPSOCK")    # only a socket in our own real folder is the app's
  { [ ! -L "$appdir" ] && [ -O "$appdir" ]; } || return 1
  command -v python3 >/dev/null 2>&1 || return 1
  python3 - "$APPSOCK" "$1" <<'PY' >/dev/null 2>&1
import socket, sys
sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
sock.settimeout(2.0)
sock.connect(sys.argv[1])
sock.sendall((sys.argv[2] + "\n").encode())
sys.exit(0 if sock.recv(512) else 1)
PY
}

if [ "$AUTO" = 0 ]; then
  case $CANCEL:$MODE in
    1:*) verb=cancel ;;
    *:translate) verb=translate ;;
    *) verb=toggle ;;
  esac
  if forward_to_app "$verb"; then
    log "forwarded the press ($verb) to the running app"
    exit 0
  fi
fi

# Design #48 C2: in hold mode the listening app owns the chords, so a press this script sees means the app
# is not running: hold cannot work here. It stays a toggle, and says so once (stderr, never the transcript).
# The state file is read, never written; no new config key, no new exit code.
shortcut_mode() {
  f=${XDG_STATE_HOME:-${HOME:-/tmp}/.local/state}/whisper-asr/shortcuts.json
  [ -f "$f" ] || return 0
  sed -n 's/.*"mode"[[:space:]]*:[[:space:]]*"\([a-z]*\)".*/\1/p' "$f" 2>/dev/null | head -n 1
}
if [ "$AUTO" = 0 ] && [ "$CANCEL" = 0 ] && [ "$(shortcut_mode)" = hold ]; then
  echo "hold mode needs the running app; using a toggle take" >&2
fi

take_lock
load_config

if [ "$AUTO" = 1 ]; then
  recording_alive || exit 0
  say "Stopped at the ${MAX_SECONDS}s limit" 4000
  log "max duration reached; stopping"
  stop_and_send      # its errors are shown normally: the owner pressed nothing, so tell them
  exit 0
fi

if recording_alive; then
  if [ "$CANCEL" = 1 ]; then
    stop_recorder
    state_clear
    say "Recording discarded"
    log "cancelled"
    exit 0
  fi
  stop_and_send
  exit 0
fi

# Nothing is recording. A state file left behind means the previous script died: say so, then start.
stale=0
if [ -f "$STATE" ] || [ -f "$WAV" ]; then
  log "stale state found; discarding the previous recording"
  state_clear
  stale=1
fi

if [ "$CANCEL" = 1 ]; then
  say "Nothing to cancel"
  exit 0
fi

[ "$stale" = 1 ] && say "The previous recording was lost" 4000

start_recording
exit 0
