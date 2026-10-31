#!/usr/bin/env bash
# L4 — verify MW1 + MW2 (Wyoming listeners) on the live laptop app. Prints PASS/FAIL lines and numbers only:
# never transcript text, addresses or job ids.
#
#   Needs bash 4.4+ (arrays, <<<, /dev/tcp; not sh-compatible). Run from the repo root after the RV entry's deploy:
#     bash qa/laptop/verify-mw2.sh [english.wav] [arabic.wav]
#   The clips (any format ffmpeg reads, ideally a short spoken command each) are sent to the listeners from inside
#   the app container. Without them a 2 s tone is sent (the transport is checked, not the model).
#   QA_PASSWORD=<access password> if the app has one. EN_PORT / AR_PORT default to the assist_en / assist_ar preset
#   ports from GET /api/wyoming (BUG-9: they follow WYOMING_PORTS; 10310 / 10312 in the default range).
#
# What it does: checks the :APP_HOST_PORT binding is unchanged and the Wyoming range is published; adds two
# temporary listeners "QA MW2 EN" (en, Turbo) and "QA MW2 AR" (ar, Large-v3) with keep_in_history on; checks
# `info` from the host (through Docker's publish: the loopback-gateway rule) and from inside the container; sends
# each clip once through the live worker; checks the History rows, the Throughput exclusion and that the
# recognised text never reaches `docker logs`; removes the listeners and the QA jobs again (in the EXIT trap, so an
# early failure cleans up too). Every check that prints a FAIL line also counts as a failure, and RESULT PASS is
# printed only when no line starting with FAIL was printed at all (the output is teed and counted at the end).
set -u
cd "$(dirname "$0")/../.." || exit 2
APP=whisper-asr-app-1
PORT=$(sed -n 's/^APP_HOST_PORT=//p' .env 2>/dev/null)
PORT=${PORT:-9000}
URL="http://127.0.0.1:$PORT"
EN_PORT=${EN_PORT:-}
AR_PORT=${AR_PORT:-}
AUTH=()
[ -n "${QA_PASSWORD:-}" ] && AUTH=(-u "qa:$QA_PASSWORD")
FAILS=0
STARTED=$(date -u +%Y-%m-%dT%H:%M:%S)
LIDS=()

pass() { echo "PASS $*"; }
fail() { echo "FAIL $*"; FAILS=$((FAILS + 1)); }
api() { curl -s "${AUTH[@]}" -H 'content-type: application/json' "$@"; }
# JSON is read inside the app container (nothing installed on the host)
py() { local code=$1; shift; docker exec -i "$APP" python -c "$code" "$@"; }

qa_job_ids() {  # the QA History jobs made since STARTED (ids only, never printed)
  api "$URL/api/jobs?since=$STARTED&limit=200" | py 'import json,sys
try: items=json.load(sys.stdin).get("items") or []
except ValueError: items=[]
for j in items:
    if j.get("source") == "homeassistant" and str(j.get("filename","")).startswith("Home Assistant · QA MW2"): print(j["id"])'
}

cleanup() {
  for lid in "${LIDS[@]}"; do api -X DELETE -o /dev/null "$URL/api/wyoming/listeners/$lid"; done
  qa_job_ids | while read -r jid; do [ -n "$jid" ] && api -X DELETE -o /dev/null "$URL/api/jobs/$jid"; done
  docker exec "$APP" rm -f /tmp/qa-mw2-heard /tmp/qa-mw2-en.raw /tmp/qa-mw2-ar.raw 2>/dev/null
}
main() {
trap cleanup EXIT

# ---- 1. bindings
app_bind=$(docker port "$APP" 9000/tcp 2>/dev/null | head -1)
case "$app_bind" in
  127.0.0.1:"$PORT"|0.0.0.0:"$PORT"|"[::]:$PORT") pass "app port 9000 -> host $PORT unchanged" ;;
  *) fail "app port 9000 binding unexpected (count $(docker port "$APP" 9000/tcp 2>/dev/null | wc -l))" ;;
esac
wy_range=$(docker exec "$APP" printenv WYOMING_PORTS 2>/dev/null); wy_range=${wy_range:-10310-10319}  # follows the range (BUG-9)
wy_ports=$(docker port "$APP" 2>/dev/null | awk -F/ -v r="$wy_range" 'BEGIN{split(r,a,"-")} $1+0>=a[1]+0 && $1+0<=a[2]+0 {n++} END{print n+0}')
[ "$wy_ports" -ge 2 ] && pass "wyoming ports published: $wy_ports" || fail "wyoming ports published: $wy_ports (COMPOSE_FILE override missing?)"

# ---- 2. overview
ov=$(api "$URL/api/wyoming")
echo "$ov" | py 'import json,sys
o=json.load(sys.stdin)
print("INFO overview ports=%d-%d published=%s peer_visible=%s platform=%s warnings=%d listeners=%d" % (
  o["ports"]["from"], o["ports"]["to"], o["published"], o["peer_visible"], o["platform"], len(o["warnings"]),
  len(o["listeners"])))' || fail "GET /api/wyoming"
stats_before=$(api "$URL/api/stats")
preset_port() {  # preset key -> its port in the overview (follows WYOMING_PORTS), empty when missing
  echo "$ov" | py 'import json,sys
print(next((p["port"] for p in json.load(sys.stdin).get("presets", []) if p.get("key") == sys.argv[1]), ""))' "$1" 2>/dev/null
}
EN_PORT=${EN_PORT:-$(preset_port assist_en)}
AR_PORT=${AR_PORT:-$(preset_port assist_ar)}
if [ -z "$EN_PORT" ] || [ -z "$AR_PORT" ]; then
  fail "no assist_en / assist_ar preset port in GET /api/wyoming (set EN_PORT / AR_PORT)"; echo "RESULT FAIL ($FAILS)"; exit 1
fi
echo "INFO listener ports $EN_PORT / $AR_PORT (assist_en / assist_ar presets unless overridden)"

# ---- 3. two temporary listeners
add() {  # name port language model
  api -X POST "$URL/api/wyoming/listeners" -d "{\"name\":\"$1\",\"port\":$2,\"language\":\"$3\",\"model\":\"$4\",\"keep_in_history\":true}"
}
for spec in "QA MW2 EN|$EN_PORT|en|turbo" "QA MW2 AR|$AR_PORT|ar|large-v3"; do
  IFS='|' read -r name port lang model <<<"$spec"
  out=$(add "$name" "$port" "$lang" "$model")
  read -r lid state <<<"$(echo "$out" | py 'import json,sys
o=json.load(sys.stdin); print(o.get("id",""), o.get("state", o.get("code","?")))')"
  if [ "$state" = listening ]; then pass "listener $lang on $port listening"; LIDS+=("$lid")
  else fail "listener $lang on $port: $state"; [ -n "$lid" ] && LIDS+=("$lid"); fi
done

# ---- 4. info from the host (Docker publish on loopback -> the gateway rule) and from inside
host_info() (   # a subshell: a refused connection cannot end the script
  exec 3<>"/dev/tcp/127.0.0.1/$1" 2>/dev/null || exit 1
  printf '{"type": "describe"}\n' >&3
  IFS= read -r -t 5 line <&3
  case "$line" in *'"type": "info"'*) exit 0 ;; esac
  exit 1
)
for p in "$EN_PORT" "$AR_PORT"; do
  host_info "$p" && pass "info from the host on $p" || fail "info from the host on $p"
done

# ---- 5. one utterance per listener through the live worker (from inside the container)
send_clip() {  # file lang -> container /tmp/qa-mw2-<lang>.raw (s16le 16 kHz mono)
  if [ -n "$1" ] && [ -f "$1" ]; then
    docker exec -i "$APP" sh -c "ffmpeg -nostdin -v error -i pipe:0 -t 30 -ac 1 -ar 16000 -f s16le /tmp/qa-mw2-$2.raw" <"$1"
  else
    docker exec "$APP" sh -c "ffmpeg -nostdin -v error -f lavfi -i sine=frequency=440:duration=2 -ac 1 -ar 16000 -f s16le /tmp/qa-mw2-$2.raw"
  fi
}
send_clip "${1:-}" en && send_clip "${2:-}" ar || fail "could not prepare the clips"
docker exec -i "$APP" python - "$EN_PORT" "$AR_PORT" <<'PY' || fail "utterance client (info languages / transcripts)"
import asyncio, json, sys, time
from whisper_app.wyoming import read_event, write_event

bad = []   # any FAIL printed below makes the client exit non-zero

async def one(port, lang):
    pcm = open(f"/tmp/qa-mw2-{lang}.raw", "rb").read()
    r, w = await asyncio.open_connection("127.0.0.1", port)
    await write_event(w, "describe")
    info = await read_event(r)
    langs = info.data["asr"][0]["models"][0]["languages"] if info and info.type == "info" else None
    print(("PASS" if langs == [lang] else "FAIL") + f" info languages on {port}: {langs}")
    if langs != [lang]:
        bad.append("info")
    fmt = {"rate": 16000, "width": 2, "channels": 1}
    t0 = time.monotonic()
    await write_event(w, "transcribe", {"language": lang})
    await write_event(w, "audio-start", fmt)
    for i in range(0, len(pcm), 32000):
        await write_event(w, "audio-chunk", fmt, pcm[i:i + 32000])
    await write_event(w, "audio-stop")
    ev = await asyncio.wait_for(read_event(r), 30)
    ms = round((time.monotonic() - t0) * 1000)
    w.close()
    if ev is not None and ev.type == "transcript":
        text = ev.data.get("text") or ""
        print(f"PASS transcript on {port}: chars={len(text)} audio_sec={len(pcm) / 32000:.2f} latency_ms={ms}")
        return text
    print(f"FAIL transcript on {port}: {ev.type if ev else 'none'} {ev.data.get('code') if ev else ''}")
    bad.append("transcript")
    return ""

async def main():
    heard = [await one(int(sys.argv[1]), "en"), await one(int(sys.argv[2]), "ar")]
    with open("/tmp/qa-mw2-heard", "w", encoding="utf-8") as f:     # only for the log check below
        json.dump([h for h in heard if len(h) >= 4], f)

asyncio.run(main())
sys.exit(1 if bad else 0)
PY

# ---- 6. History rows, Throughput exclusion (History needs real speech: a tone may be heard as nothing)
sleep 2
jobs=$(api "$URL/api/jobs?since=$STARTED&limit=50")
if [ -z "${1:-}" ] || [ -z "${2:-}" ]; then echo "SKIP history rows (no clips given)"; else
echo "$jobs" | py 'import json,sys
items=[j for j in json.load(sys.stdin)["items"] if j["source"] == "homeassistant" and j["filename"].startswith("Home Assistant · QA MW2")]
ok=[j for j in items if j["status"] == "done" and j["audio_available"] and j["segment_count"] == 1]
good=bool(items) and len(ok) == len(items)
print(("PASS" if good else "FAIL") + " history rows=%d done_with_audio_and_1_segment=%d" % (len(items), len(ok)))
sys.exit(0 if good else 1)' || fail "history rows"
fi
stats_after=$(api "$URL/api/stats")
recent=$(api "$URL/api/jobs?limit=200")
# Robust to other jobs finishing meanwhile: no QA job's (finished_at, speed_x) may be in the speed series, and the
# Throughput window may grow by at most the ordinary jobs that finished since STARTED.
printf '%s\n%s\n%s\n' "$stats_before" "$stats_after" "$recent" | py 'import json,sys
b,a,r=[json.loads(l) for l in sys.stdin.read().splitlines()[:3]]
items=r.get("items") or []
qa=[j for j in items if j["source"] == "homeassistant" and j["filename"].startswith("Home Assistant · QA MW2")]
others=[j for j in items if j["source"] != "homeassistant" and j["status"] == "done" and (j.get("finished_at") or "") >= sys.argv[1]]
series={(p["t"], p["speed_x"]) for p in a["speed_series"]}
in_series=sum(1 for j in qa if (j.get("finished_at"), j.get("speed_x")) in series)
grew=a["throughput"]["window_jobs"] - b["throughput"]["window_jobs"]
ok=in_series == 0 and grew <= len(others)
print(("PASS" if ok else "FAIL") + " throughput leaves QA jobs out: qa_jobs=%d in_series=%d window %s -> %s (other jobs finished=%d); today jobs %d -> %d" % (
  len(qa), in_series, b["throughput"]["window_jobs"], a["throughput"]["window_jobs"], len(others), b["today"]["jobs"], a["today"]["jobs"]))
sys.exit(0 if ok else 1)' "$STARTED" || fail "throughput check"

# ---- 7. the recognised text never reaches the logs
docker logs --since "${STARTED}Z" "$APP" 2>&1 | py 'import json,sys
try:
    heard=json.load(open("/tmp/qa-mw2-heard", encoding="utf-8"))
except (OSError, ValueError):
    print("FAIL logs: /tmp/qa-mw2-heard missing or unreadable (the utterance client did not finish)")
    sys.exit(1)
logs=sys.stdin.read()
done=logs.count("wyoming done")
leak=sum(1 for h in heard if h in logs)
print(("PASS" if not leak else "FAIL") + " logs: wyoming done lines=%d, texts checked=%d, leaked=%d" % (done, len(heard), leak))
sys.exit(1 if leak else 0)' || fail "log leak check"

# ---- 8. the listeners and the QA jobs are removed by the EXIT trap (also after an early failure)
[ "$FAILS" -eq 0 ]
}

# Final guard: RESULT PASS only if main exited 0 AND no output line starts with FAIL (a FAIL printed by a check that
# forgot to count itself still fails the run). main runs in the pipeline's subshell, so its EXIT trap cleans up there.
OUT=$(mktemp) || exit 2
main "$@" 2>&1 | tee "$OUT"
rc=${PIPESTATUS[0]}
nfail=$(grep -c '^FAIL' "$OUT")
rm -f "$OUT"
if [ "$rc" -eq 0 ] && [ "$nfail" -eq 0 ]; then echo "RESULT PASS"; exit 0; fi
echo "RESULT FAIL ($nfail FAIL lines, exit $rc)"
exit 1
