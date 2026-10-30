#!/usr/bin/env bash
# L-MT — verify stage MT (text-to-speech: Paradee EN in the tts-paradee companion, LFM3-Audio AR on the CUDA worker)
# on the live laptop app. Prints PASS/FAIL/SKIP/INFO lines and numbers only: never the spoken text, addresses or ids.
#
#   Needs bash 4.4+ (arrays, <<<, /dev/tcp; not sh-compatible). Run from the repo root after the RV entry's deploy:
#     bash qa/laptop/verify-mt.sh
#   QA_PASSWORD=<access password> if the app has one. EN_PORT / AR_PORT override 10318 / 10319 (free ports in the
#   range, so the owner's own Speak EN :10314 / Speak AR :10316 are never touched). DOWNLOAD_PARADEE=0 skips the
#   Paradee download when it is missing (default 1: 8.46 MB); DOWNLOAD_LFM3=1 downloads LFM3-Audio Q8_0 (2.42 GB)
#   when it is missing (default 0: the Arabic checks are then SKIPped). WYOMING_BIND=<address> overrides the bind
#   the range is published on (default: the app container's own WYOMING_BIND, else .env, else 127.0.0.1).
#
# What it does: checks the app's port binding, that tts-paradee runs with NO published port, the voice-model rows;
# downloads Paradee if missing; adds two temporary listeners "QA MT EN" (paradee) and "QA MT AR" (lfm3) with an
# allowlist (127.0.0.1 + the bind address: a LAN bind refuses an empty one; Docker's gateway is never trusted) and
# stops unless both are `listening`; checks `info` from the host on the bind address (SKIP when the bind was only
# guessed from .env and nothing answers there, or is a wildcard) and every voice from inside the app container
# (24 kHz/16-bit/mono, chunks <= 4096 bytes), a long text in parts, the over-cap refusal, the row Test + its WAV,
# the console sample (+ cache), /v1/audio/speech, the delete guard (409 model_in_use naming the listener, nothing
# deleted) and that a sentinel phrase never reaches `docker logs` of the app, the companion or the worker. The
# listeners are removed in the EXIT trap. Every check that prints FAIL also counts; RESULT PASS only when no line
# starts with FAIL.
set -u
cd "$(dirname "$0")/../.." || exit 2
APP=whisper-asr-app-1
PARADEE=$(docker ps --format '{{.Names}}' | grep -m1 'tts-paradee' || true)
WORKER=whisper-asr-api
PORT=$(sed -n 's/^APP_HOST_PORT=//p' .env 2>/dev/null)
PORT=${PORT:-9000}
URL="http://127.0.0.1:$PORT"
EN_PORT=${EN_PORT:-10318}
AR_PORT=${AR_PORT:-10319}
DOWNLOAD_PARADEE=${DOWNLOAD_PARADEE:-1}
DOWNLOAD_LFM3=${DOWNLOAD_LFM3:-0}
# The address the Wyoming range is published on: the caller's value, else what the running app was given, else .env
# (a guess: the app may not have been recreated since), else loopback. BIND_SRC = caller | container | dotenv | default.
PUBLISHED=$(docker exec "$APP" printenv WYOMING_PUBLISHED 2>/dev/null || true)
BIND=${WYOMING_BIND:-}; BIND_SRC=caller
[ -z "$BIND" ] && { BIND=$(docker exec "$APP" printenv WYOMING_BIND 2>/dev/null || true); BIND_SRC=container; }
[ -z "$BIND" ] && { BIND=$(sed -n 's/^[[:space:]]*WYOMING_BIND[[:space:]]*=//p' .env 2>/dev/null | tail -1 | tr -d '\r' |
  sed -e 's/[[:space:]]#.*$//' -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' | tr -d '"'"'"''); BIND_SRC=dotenv; }
[ -z "$BIND" ] && { BIND=127.0.0.1; BIND_SRC=default; }
BIND=${BIND#[}; BIND=${BIND%]}                       # [::1] -> ::1
AUTH=()
[ -n "${QA_PASSWORD:-}" ] && AUTH=(-u "qa:$QA_PASSWORD")
FAILS=0
STARTED=$(date -u +%Y-%m-%dT%H:%M:%S)
SENTINEL="qa-mt-sentinel-$RANDOM$RANDOM violet harbour"
LIDS=()
TMP=$(mktemp -d) || exit 2

pass() { echo "PASS $*"; }
fail() { echo "FAIL $*"; FAILS=$((FAILS + 1)); }
skip() { echo "SKIP $*"; }
api() { curl -s "${AUTH[@]}" -H 'content-type: application/json' "$@"; }
# JSON is read inside the app container (nothing installed on the host)
py() { local code=$1; shift; docker exec -i "$APP" python -c "$code" "$@"; }
field() { py 'import json,sys
try: o=json.load(sys.stdin)
except ValueError: o={}
for k in sys.argv[1].split("."): o=(o or {}).get(k) if isinstance(o, dict) else None
print("" if o is None else o)' "$1"; }
row_state() {  # model id -> "state reason"
  api "$URL/api/tts/models" | py 'import json,sys
m=[r for r in json.load(sys.stdin).get("models", []) if r["id"] == sys.argv[1]]
print((m[0]["state"] + " " + str(m[0]["reason"])) if m else "missing None")' "$1"
}

CLEANED=0
cleanup() {  # runs once: from EXIT, or from a signal (on_signal), never both
  [ "$CLEANED" = 1 ] && return 0
  CLEANED=1
  local lid code
  for lid in "${LIDS[@]}"; do
    code=$(api -X DELETE -o /dev/null -w '%{http_code}' "$URL/api/wyoming/listeners/$lid")
    case "$code" in 2??) ;; *) fail "cleanup: QA listener not removed (HTTP $code) - delete it in the console" ;; esac
  done
  docker exec "$APP" rm -f /tmp/qa-mt-sentinel 2>/dev/null
  rm -rf "$TMP"
}

# A fatal signal with only an EXIT trap leaves the signal pending: bash runs the trap but exits after its first
# $(...), so the second QA listener stayed enabled. Handle the signal itself: ignore repeats and a dead `tee`
# (SIGPIPE) while cleaning up, then exit with the signal's status.
on_signal() {
  trap '' TERM HUP INT PIPE
  cleanup
  trap - EXIT
  exit $((128 + $1))
}

main() {
trap cleanup EXIT
trap 'on_signal 1' HUP
trap 'on_signal 2' INT
trap 'on_signal 15' TERM

# ---- 1. bindings + the companion
app_bind=$(docker port "$APP" 9000/tcp 2>/dev/null | head -1)
case "$app_bind" in
  127.0.0.1:"$PORT"|0.0.0.0:"$PORT"|"[::]:$PORT") pass "app port 9000 -> host $PORT unchanged" ;;
  *) fail "app port 9000 binding unexpected (count $(docker port "$APP" 9000/tcp 2>/dev/null | wc -l))" ;;
esac
if [ -z "$PARADEE" ]; then fail "tts-paradee container not running"
else
  pass "tts-paradee running"
  n=$(docker port "$PARADEE" 2>/dev/null | wc -l)
  [ "$n" -eq 0 ] && pass "tts-paradee publishes no port" || fail "tts-paradee publishes $n port(s)"
  ro=$(docker inspect -f '{{.HostConfig.ReadonlyRootfs}}' "$PARADEE")
  [ "$ro" = true ] && pass "tts-paradee root filesystem read-only" || fail "tts-paradee root filesystem writable"
  size=$(docker image inspect -f '{{.Size}}' "$(docker inspect -f '{{.Image}}' "$PARADEE")")
  echo "INFO tts-paradee image bytes=$size"
fi
ov=$(api "$URL/api/wyoming")
echo "$ov" | py 'import json,sys
t=json.load(sys.stdin)["engines"]["tts"]
p,l=t["paradee"],t["lfm3"]
print("INFO engines paradee companion_up=%s model_present=%s loaded=%s | lfm3 available=%s model_present=%s loaded=%s vram_mb=%s reason=%s" % (
  p["companion_up"], p["model_present"], p["loaded"], l["available"], l["model_present"], l["loaded"], l["vram_mb"], l["reason"]))
sys.exit(0 if p["companion_up"] else 1)' && pass "companion reachable from the app" || fail "companion not reachable from the app"

# ---- 2. voice models (download Paradee if missing; LFM3 only when asked)
wait_present() {  # id seconds
  local i=0 st
  while [ "$i" -lt "$2" ]; do
    st=$(row_state "$1"); case "$st" in present*) echo "$i"; return 0 ;; failed*|absent*|unavailable*) [ "$i" -gt 2 ] && { echo "$i"; return 1; } ;; esac
    sleep 1; i=$((i + 1))
  done
  echo "$i"; return 1
}
read -r p_state _ <<<"$(row_state paradee-8m-v1.2)"
if [ "$p_state" != present ] && [ "$DOWNLOAD_PARADEE" = 1 ]; then
  code=$(api -o /dev/null -w '%{http_code}' -X POST "$URL/api/tts/models/paradee-8m-v1.2/download")
  [ "$code" = 202 ] && pass "paradee download started (202)" || fail "paradee download: HTTP $code"
  if secs=$(wait_present paradee-8m-v1.2 120); then pass "paradee downloaded + verified in ${secs}s"
  else fail "paradee not present after ${secs}s ($(row_state paradee-8m-v1.2 | cut -d' ' -f1))"; fi
fi
read -r p_state _ <<<"$(row_state paradee-8m-v1.2)"
[ "$p_state" = present ] && pass "paradee row present" || fail "paradee row: $p_state"
read -r l_state l_reason <<<"$(row_state lfm3-audio-2b-q8)"
if [ "$l_state" != present ] && [ "$DOWNLOAD_LFM3" = 1 ]; then
  code=$(api -o /dev/null -w '%{http_code}' -X POST "$URL/api/tts/models/lfm3-audio-2b-q8/download")
  [ "$code" = 202 ] && pass "lfm3 download started (202)" || fail "lfm3 download: HTTP $code"
  if secs=$(wait_present lfm3-audio-2b-q8 1800); then pass "lfm3 downloaded + verified in ${secs}s"
  else fail "lfm3 not present after ${secs}s"; fi
  read -r l_state l_reason <<<"$(row_state lfm3-audio-2b-q8)"
fi
echo "INFO lfm3 row state=$l_state reason=$l_reason"
DO_AR=0
[ "$l_state" = present ] && DO_AR=1

# ---- 3. two temporary listeners (with an allowlist: a LAN bind refuses an empty one as needs_allowlist)
is_ip() { [[ "$1" =~ ^[0-9A-Fa-f:.]+$ ]] && [[ "$1" == *[.:]* ]]; }
# Only 127.0.0.1 + the bind address: the app never trusts Docker's gateway on a LAN bind (with MASQUERADE it would
# admit other containers, on Docker Desktop / rootless the whole LAN), and neither does this script.
ALLOW='"127.0.0.1"'
case "$BIND" in
  127.*|::1|localhost) ;;                                     # loopback: 127.0.0.1 covers the host
  0.0.0.0|::) ;;          # wildcard: host clients arrive as Docker's gateway (never trusted) -> step 4 SKIPs
  *) if is_ip "$BIND"; then ALLOW="$ALLOW,\"$BIND\""; else fail "WYOMING_BIND is not an IP address"; return 1; fi ;;
esac
echo "INFO allowlist entries=$(echo "$ALLOW" | tr ',' '\n' | wc -l | tr -d ' ') bind_from=$BIND_SRC published=${PUBLISHED:-0}"
add() {  # name port engine
  api -X POST "$URL/api/wyoming/listeners" \
    -d "{\"type\":\"tts\",\"name\":\"$1\",\"port\":$2,\"engine\":\"$3\",\"allow\":[$ALLOW]}"
}
specs=("QA MT EN|$EN_PORT|paradee")
[ "$DO_AR" = 1 ] && specs+=("QA MT AR|$AR_PORT|lfm3") || skip "Arabic listener (LFM3 not present; DOWNLOAD_LFM3=1 to fetch it)"
for spec in "${specs[@]}"; do
  IFS='|' read -r name port engine <<<"$spec"
  out=$(add "$name" "$port" "$engine")
  read -r lid state reason model <<<"$(echo "$out" | py 'import json,sys
try: o=json.load(sys.stdin)
except ValueError: o={}
print(o.get("id","-"), o.get("state", o.get("code","?")), o.get("reason") or "-", o.get("model") or "-")')"
  [ "$lid" != "-" ] && LIDS+=("$lid")
  if [ "$state" = listening ]; then pass "listener $engine on $port listening (model $model)"
  else
    hint=""; [ "$reason" = needs_allowlist ] && hint=" (the allowlist was not applied)"
    fail "listener $engine on $port: state=$state reason=$reason$hint"
    echo "INFO stopping: every later check needs both QA listeners listening"
    return 1
  fi
done

# ---- 4. info from the host (/dev/tcp: Docker's publish on WYOMING_BIND)
case "$BIND" in localhost) DIAL=127.0.0.1 ;; *) DIAL=$BIND ;; esac
host_info() {  # port -> 0 info, 2 nothing accepts the connection (5 s), 1 connected but no info / tooling error
  timeout 5 bash -c 'exec 3<>"/dev/tcp/$1/$2" 2>/dev/null || exit 2
    printf "{\"type\": \"describe\"}\n" >&3
    IFS= read -r -t 3 line <&3
    case "$line" in *"\"type\": \"info\""*) exit 0 ;; esac
    exit 1' _ "$DIAL" "$1" 2>/dev/null                     # bash's connect error would print the address
  HI_RC=$?
  case $HI_RC in 0) return 0 ;; 2|124) return 2 ;; *) return 1 ;; esac   # 124 = connect timed out; 125-127 FAIL
}
case "$DIAL" in 127.*|::1) where=loopback ;; *) where="the bind address" ;; esac
rc=3
case "$BIND" in
  0.0.0.0|::) skip "info from the host on $EN_PORT: wildcard bind unsupported; the console writes one specific IP" ;;
  *) host_info "$EN_PORT"; rc=$? ;;
esac
case $rc in
  3) ;;
  0) pass "info from the host on $EN_PORT ($where)" ;;
  2) if [ "$BIND_SRC" = dotenv ]; then
       skip "info from the host on $EN_PORT: nothing accepts connections on $where, and the bind was only guessed from .env (app not recreated since? set WYOMING_BIND to the address the app publishes on)"
     else fail "info from the host on $EN_PORT: nothing accepts connections on $where (bind_from=$BIND_SRC published=${PUBLISHED:-0}; WYOMING publish missing?)"; fi ;;
  *) fail "info from the host on $EN_PORT ($where): no info reply, exit $HI_RC (1 = allowlist refused the host?; 125-127 = timeout/bash missing)" ;;
esac

# ---- 5. every voice, a long text, the cap — from inside the app container (sentinel text, never printed)
printf '%s' "$SENTINEL" | docker exec -i "$APP" sh -c 'cat > /tmp/qa-mt-sentinel'
docker exec -i "$APP" python - "$EN_PORT" "$AR_PORT" "$DO_AR" <<'PY' || fail "wyoming tts client"
import asyncio, sys, time
from whisper_app.wyoming import read_event, write_event

sentinel = open("/tmp/qa-mt-sentinel", encoding="utf-8").read()
bad = []

def out(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        bad.append(msg)

async def describe(port):
    r, w = await asyncio.open_connection("127.0.0.1", port)
    await write_event(w, "describe")
    ev = await read_event(r)
    w.close()
    tts = (ev.data.get("tts") or []) if ev is not None and ev.type == "info" else []
    return tts[0] if tts else None

async def speak(port, text, voice):
    r, w = await asyncio.open_connection("127.0.0.1", port)
    t0 = time.monotonic(); first = None; n = 0; chunks = 0; biggest = 0; fmt = None; code = None
    await write_event(w, "synthesize", {"text": text, **({"voice": {"name": voice}} if voice else {})})
    while True:
        ev = await asyncio.wait_for(read_event(r), 120)
        if ev is None:
            code = "closed"; break
        if ev.type == "audio-start":
            first = round((time.monotonic() - t0) * 1000); fmt = (ev.data["rate"], ev.data["width"], ev.data["channels"])
        elif ev.type == "audio-chunk":
            n += len(ev.payload); chunks += 1; biggest = max(biggest, len(ev.payload))
        elif ev.type == "audio-stop":
            break
        elif ev.type == "error":
            code = ev.data.get("code"); break
    w.close()
    return {"code": code, "fmt": fmt, "audio_sec": round(n / 48000, 2), "gen_ms": round((time.monotonic() - t0) * 1000),
            "first_ms": first, "chunks": chunks, "biggest": biggest}

async def main():
    en, ar, do_ar = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3] == "1"
    groups = [(en, ["af_heart", "am_puck", "bm_fable", "bf_isabella"], f"The kitchen light is on. {sentinel}.")]
    if do_ar:
        groups.append((ar, ["ar_female", "ar_male"], f"ضوء المطبخ مُضاء. {sentinel}."))
    for port, voices, text in groups:
        prog = await describe(port)
        names = [v["name"] for v in (prog or {}).get("voices", [])]
        out(names == voices and all(v.get("installed") and v.get("attribution") and v.get("version") is not None
                                     for v in prog["voices"]),
            f"info on {port}: voices={len(names)} streaming={prog.get('supports_synthesize_streaming') if prog else None}")
        for v in voices:
            s = await speak(port, text, v)
            ok = s["code"] is None and s["fmt"] == (24000, 2, 1) and s["biggest"] <= 4096 and s["audio_sec"] > 0.3
            out(ok, f"voice {v}: audio_sec={s['audio_sec']} gen_ms={s['gen_ms']} first_audio_ms={s['first_ms']} "
                    f"chunks={s['chunks']} max_chunk={s['biggest']} error={s['code']}")
    s = await speak(en, " ".join([f"Sentence {i} of the long answer, {sentinel}." for i in range(40)]), None)
    out(s["code"] is None and s["audio_sec"] > 10, f"long text ({40} sentences): audio_sec={s['audio_sec']} "
        f"gen_ms={s['gen_ms']} first_audio_ms={s['first_ms']}")
    s = await speak(en, "x" * 5001, None)
    out(s["code"] == "text_too_long", f"over the cap: error={s['code']}")
    s = await speak(en, "   ", None)
    out(s["code"] is None and s["audio_sec"] == 0, f"empty text: start+stop audio_sec={s['audio_sec']}")
    sys.exit(1 if bad else 0)

asyncio.run(main())
PY

# ---- 6. the ring (never text), the row Test + WAV, the sample + cache, /v1/audio/speech
[ "${#LIDS[@]}" -gt 0 ] || { fail "no listener to check"; return 1; }
api "$URL/api/wyoming/listeners/${LIDS[0]}" | py 'import json,sys
r=json.load(sys.stdin).get("recent") or []
s=open("/tmp/qa-mt-sentinel").read()
keys=sorted(set().union(*[set(e) for e in r])) if r else []
leak=sum(1 for e in r if s in json.dumps(e, ensure_ascii=False))
print(("PASS" if r and not leak and "text" not in keys and "heard" not in keys else "FAIL") + " ring entries=%d leaked=%d parts_max=%s" % (len(r), leak, max([e.get("parts") or 0 for e in r] or [0])))
sys.exit(0 if r and not leak else 1)' || fail "ring check"
for lid in "${LIDS[@]}"; do
  t=$(api -X POST "$URL/api/wyoming/listeners/$lid/test")
  echo "$t" | py 'import json,sys
o=json.load(sys.stdin)
print(("PASS" if o.get("ok") else "FAIL") + " row Test: voice=%s audio_sec=%s gen_ms=%s first_audio_ms=%s parts=%s error=%s" % (
  o.get("voice"), o.get("audio_sec"), o.get("gen_ms"), o.get("first_audio_ms"), o.get("parts"), o.get("error")))
sys.exit(0 if o.get("ok") else 1)' || fail "row Test"
  code=$(api -o "$TMP/test.wav" -w '%{http_code}' "$URL/api/wyoming/listeners/$lid/test.wav")
  [ "$code" = 200 ] && [ "$(head -c 4 "$TMP/test.wav")" = RIFF ] && pass "test.wav served ($(wc -c <"$TMP/test.wav") bytes)" || fail "test.wav: HTTP $code"
done
sample() {  # model voice -> "http secs gen_ms bytes"
  api -D "$TMP/h" -o "$TMP/s.wav" -w '%{http_code}' -X POST "$URL/api/tts/sample" -d "{\"model\":\"$1\",\"voice\":\"$2\"}" >"$TMP/code"
  echo "$(cat "$TMP/code") $(tr -d '\r' <"$TMP/h" | sed -n 's/^[Xx]-[Aa]udio-[Ss]ec: //p') $(tr -d '\r' <"$TMP/h" | sed -n 's/^[Xx]-[Gg]en-[Mm]s: //p') $(wc -c <"$TMP/s.wav")"
}
read -r c1 a1 g1 b1 <<<"$(sample paradee-8m-v1.2 bm_fable)"
[ "$c1" = 200 ] && [ "$(head -c 4 "$TMP/s.wav")" = RIFF ] && pass "sample bm_fable: audio_sec=$a1 gen_ms=$g1 bytes=$b1" || fail "sample: HTTP $c1"
read -r c2 _ g2 b2 <<<"$(sample paradee-8m-v1.2 bm_fable)"
[ "$c2" = 200 ] && [ "$b2" = "$b1" ] && [ "$g2" = "$g1" ] && pass "sample cache hit (same bytes, same gen_ms)" || fail "sample cache: HTTP $c2 bytes $b1/$b2"
if [ "$DO_AR" = 1 ]; then
  read -r c3 a3 g3 _ <<<"$(sample lfm3-audio-2b-q8 ar_male)"
  [ "$c3" = 200 ] && pass "sample ar_male: audio_sec=$a3 gen_ms=$g3" || fail "sample ar_male: HTTP $c3"
fi
body=$(docker exec "$APP" python -c 'import json; print(json.dumps({"model":"paradee","input":"The front door is locked. "+open("/tmp/qa-mt-sentinel").read(),"voice":"am_puck"}))')
code=$(api -o "$TMP/speech.wav" -w '%{http_code}' -X POST "$URL/v1/audio/speech" -d "$body")
[ "$code" = 200 ] && [ "$(head -c 4 "$TMP/speech.wav")" = RIFF ] && pass "/v1/audio/speech wav ($(wc -c <"$TMP/speech.wav") bytes)" || fail "/v1/audio/speech: HTTP $code"

# ---- 7. the delete guard (no force: nothing is deleted)
d=$(api -X DELETE "$URL/api/tts/models/paradee-8m-v1.2")
echo "$d" | py 'import json,sys
o=json.load(sys.stdin)
names=[l["name"] for l in o.get("listeners") or []]
ok=o.get("code") == "model_in_use" and "QA MT EN" in names
print(("PASS" if ok else "FAIL") + " delete guard: code=%s listeners=%d message_names_listener=%s" % (o.get("code"), len(names), "QA MT EN" in (o.get("error") or "")))
sys.exit(0 if ok else 1)' || fail "delete guard"
read -r p_state _ <<<"$(row_state paradee-8m-v1.2)"
[ "$p_state" = present ] && pass "paradee still present after the guarded delete" || fail "paradee row after guarded delete: $p_state"

# ---- 8. the sentinel never reaches a log
for c in "$APP" "$PARADEE" "$WORKER"; do
  [ -z "$c" ] && continue
  docker inspect "$c" >/dev/null 2>&1 || { skip "logs of $c (not running)"; continue; }
  n=$(docker logs --since "${STARTED}Z" "$c" 2>&1 | grep -c -F "$SENTINEL")
  [ "$n" -eq 0 ] && pass "logs of $c: sentinel lines=0" || fail "logs of $c: sentinel lines=$n"
done
done_lines=$(docker logs --since "${STARTED}Z" "$APP" 2>&1 | grep -c 'wyoming tts done')
echo "INFO app 'wyoming tts done' lines=$done_lines"

[ "$FAILS" -eq 0 ]
}

OUT=$(mktemp) || exit 2
trap 'rm -f "$OUT"' EXIT
trap 'exit 129' HUP; trap 'exit 130' INT; trap 'exit 143' TERM   # main's own traps delete the listeners
main "$@" 2>&1 | tee "$OUT"
rc=${PIPESTATUS[0]}
nfail=$(grep -c '^FAIL' "$OUT")
rm -f "$OUT"
if [ "$rc" -eq 0 ] && [ "$nfail" -eq 0 ]; then echo "RESULT PASS"; exit 0; fi
echo "RESULT FAIL ($nfail)"
exit 1
