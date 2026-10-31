#!/usr/bin/env bash
# L-DR1 — verify DR-1 (LFM3-Audio speaks English: en_female / en_male, the "Speak EN (LFM3)" preset) and the
# owner rule "no TTS model is downloaded unless asked" on the live laptop app. Prints PASS/FAIL/SKIP/INFO lines and
# numbers only: never the spoken text, addresses or ids.
#
#   Needs bash 4.4+. Run from the repo root after the RV-DR1 deploy:
#     bash qa/laptop/verify-dr1.sh
#   QA_PASSWORD=<access password> if the app has one. The listener port defaults to an existing lfm3/en listener's,
#   else the speak_en_lfm3 preset's port from GET /api/wyoming (BUG-9: it follows WYOMING_PORTS; 10315 in the
#   default range); PORT_EN_LFM3 overrides it. KEEP=1 creates the listener as
#   "Speak EN (LFM3)" and leaves it in place for Home Assistant (default: a temporary "QA DR1 EN (LFM3)", removed in
#   the EXIT trap). An existing listener on that port is used as it is and never changed or removed.
#   WYOMING_BIND=<address> overrides the bind (default: the app container's own WYOMING_BIND, else 127.0.0.1).
#
# What it does: checks the LFM3 row lists en_female/en_male tagged `en` (Arabic voices unchanged) and the preset;
# records both voice-model download states; adds the English LFM3 listener (allowlist 127.0.0.1 + the bind address);
# then from inside the app container: `describe` lists only en_female + en_male, each voice speaks 24 kHz/16-bit/mono,
# an Arabic voice name falls back to the default; the row Test, both samples and /v1/audio/speech with en_male. It
# never downloads: with LFM3 absent every speech check must answer model_missing instead, and at the end both rows
# must show the same download state as at the start (nothing started). RESULT PASS only when no line starts with FAIL.
set -u
cd "$(dirname "$0")/../.." || exit 2
APP=whisper-asr-app-1
PORT=$(sed -n 's/^APP_HOST_PORT=//p' .env 2>/dev/null)
PORT=${PORT:-9000}
URL="http://127.0.0.1:$PORT"
LPORT=${PORT_EN_LFM3:-}
KEEP=${KEEP:-0}
LFM3=lfm3-audio-2b-q8
PARADEE=paradee-8m-v1.2
BIND=${WYOMING_BIND:-$(docker exec "$APP" printenv WYOMING_BIND 2>/dev/null || true)}
BIND=${BIND:-127.0.0.1}
AUTH=()
[ -n "${QA_PASSWORD:-}" ] && AUTH=(-u "qa:$QA_PASSWORD")
FAILS=0
CREATED=""

pass() { echo "PASS $*"; }
fail() { echo "FAIL $*"; FAILS=$((FAILS + 1)); }
skip() { echo "SKIP $*"; }
api() { curl -s "${AUTH[@]}" -H 'content-type: application/json' "$@"; }
py() { local code=$1; shift; docker exec -i "$APP" python -c "$code" "$@"; }
dl_state() {  # model id -> "state download_status"
  api "$URL/api/tts/models" | py 'import json,sys
m=[r for r in json.load(sys.stdin).get("models", []) if r["id"] == sys.argv[1]]
print((m[0]["state"] + " " + str((m[0].get("download") or {}).get("status"))) if m else "missing None")' "$1"
}
cleanup() {
  if [ -n "$CREATED" ] && [ "$KEEP" != 1 ]; then
    code=$(api -X DELETE -o /dev/null -w '%{http_code}' "$URL/api/wyoming/listeners/$CREATED")
    case "$code" in 2??) ;; *) fail "cleanup: QA listener not removed (HTTP $code) - delete it in the console" ;; esac
  fi
  CREATED=""
}
trap cleanup EXIT
trap 'cleanup; exit 130' INT TERM HUP

# ---- 1. the LFM3 row, the preset, Paradee still the English default
api "$URL/api/tts/models" | py 'import json,sys
rows={r["id"]: r for r in json.load(sys.stdin).get("models", [])}
l=rows.get("lfm3-audio-2b-q8") or {}
v=[(x["name"], x["languages"]) for x in l.get("voices") or []]
ok=v == [("ar_female", ["ar"]), ("ar_male", ["ar"]), ("en_female", ["en"]), ("en_male", ["en"])] and l.get("languages") == ["ar", "en"]
print(("PASS" if ok else "FAIL") + " lfm3 row voices=%s languages=%s" % (",".join(n for n, _ in v), l.get("languages")))
sys.exit(0 if ok else 1)' || FAILS=$((FAILS + 1))
api "$URL/api/wyoming" | py 'import json,sys
ov=json.load(sys.stdin)
p={x["key"]: x for x in ov.get("presets", [])}
e=p.get("speak_en_lfm3") or {}
# #65 shipped the console form (LFM3_EN_PRESET_READY = True): available=True, reason None; an app built before it
# still says False / console_update_pending, which is accepted so the script runs against either build
gate=(e.get("available"), e.get("reason")) in ((True, None), (False, "console_update_pending"))
ov_ports=ov.get("ports") or {}
in_range=lambda x: isinstance(x.get("port"), int) and ov_ports.get("from", 0) <= x["port"] <= ov_ports.get("to", -1) and x["port"] not in (ov.get("reserved_ports") or [])
# BUG-9: preset ports follow WYOMING_PORTS (10314/10315 in the default range), so check in range + distinct instead
ok=gate and in_range(e) and (e.get("name"), e.get("language"), e.get("engine"), e.get("voice")) == ("Speak EN (LFM3)", "en", "lfm3", "en_female")
en=p.get("speak_en") or {}
ok2=en.get("engine") == "paradee" and in_range(en) and en.get("port") != e.get("port")
print(("PASS" if ok else "FAIL") + " preset speak_en_lfm3 port=%s voice=%s available=%s reason=%s" % (e.get("port"), e.get("voice"), e.get("available"), e.get("reason")))
print(("PASS" if ok2 else "FAIL") + " Speak EN stays Paradee on %s" % en.get("port"))
sys.exit(0 if ok and ok2 else 1)' || FAILS=$((FAILS + 1))
read -r l_state l_dl <<<"$(dl_state $LFM3)"
read -r p_state p_dl <<<"$(dl_state $PARADEE)"
echo "INFO before: lfm3 state=$l_state download=$l_dl | paradee state=$p_state download=$p_dl"
HAVE=0; [ "$l_state" = present ] && HAVE=1
[ "$HAVE" = 1 ] || skip "LFM3 not on the worker: the speech checks expect model_missing (download it from the console or RV-MT DOWNLOAD_LFM3=1)"

# ---- 2. the listener on $LPORT (existing one used as is; else created from the preset's fields)
if [ -z "$LPORT" ]; then  # an existing lfm3/en listener's port, else the preset's (it follows WYOMING_PORTS)
  LPORT=$(api "$URL/api/wyoming" | py 'import json,sys
ov=json.load(sys.stdin)
l=[x["port"] for x in ov.get("listeners", []) if (x.get("engine"), x.get("language")) == ("lfm3", "en")]
p=[x["port"] for x in ov.get("presets", []) if x.get("key") == "speak_en_lfm3"]
print(min(l) if l else (p[0] if p else ""))' 2>/dev/null)
  [ -n "$LPORT" ] || { fail "no speak_en_lfm3 preset port in GET /api/wyoming (set PORT_EN_LFM3)"; echo "RESULT FAIL ($FAILS)"; exit 1; }
  echo "INFO listener port $LPORT (existing lfm3/en listener, else the speak_en_lfm3 preset)"
fi
abort() { fail "$*"; echo "INFO stopping: every later check needs a listening lfm3/en listener on $LPORT"; cleanup; echo "RESULT FAIL ($FAILS)"; exit 1; }
LID=$(api "$URL/api/wyoming" | py 'import json,sys
r=[l for l in json.load(sys.stdin).get("listeners", []) if l["port"] == int(sys.argv[1])]
print(" ".join([r[0]["id"], r[0]["engine"], r[0]["language"], r[0]["state"], str(r[0].get("reason"))]) if r else "-")' "$LPORT")
if [ "$LID" != "-" ]; then
  read -r LID eng lang state reason <<<"$LID"
  [ "$eng $lang" = "lfm3 en" ] || abort "port $LPORT is taken by a $eng/$lang listener"
  [ "$state" = listening ] || abort "existing listener on $LPORT is not listening: state=$state reason=$reason (enabled? allowlist on a LAN bind?)"
  pass "existing listener on $LPORT is lfm3/en and listening (used as is)"
else
  ALLOW='"127.0.0.1"'
  case "$BIND" in 127.*|::1|localhost|0.0.0.0|::) ;; *) ALLOW="$ALLOW,\"$BIND\"" ;; esac
  NAME="QA DR1 EN (LFM3)"; [ "$KEEP" = 1 ] && NAME="Speak EN (LFM3)"
  out=$(api -X POST "$URL/api/wyoming/listeners" -d "{\"type\":\"tts\",\"name\":\"$NAME\",\"port\":$LPORT,\"language\":\"en\",\"engine\":\"lfm3\",\"voice\":\"en_female\",\"allow\":[$ALLOW]}")
  read -r LID state voice <<<"$(echo "$out" | py 'import json,sys
o=json.load(sys.stdin); print(o.get("id","-"), o.get("state", o.get("code","?")), o.get("voice") or "-")')"
  [ "$LID" != "-" ] && CREATED=$LID
  [ "$state" = listening ] && [ "$voice" = en_female ] || abort "listener on $LPORT: state=$state voice=$voice"
  pass "listener lfm3/en on $LPORT listening voice=$voice"
fi

# ---- 3. Wyoming from inside the app container (RUN_AT: only this run's ring entries are checked below)
RUN_AT=$(date -u +%Y-%m-%dT%H:%M:%S)
docker exec -i "$APP" python - "$LPORT" "$HAVE" <<'PY' || FAILS=$((FAILS + 1))
import asyncio, sys, time
from whisper_app.wyoming import read_event, write_event
bad = []
def out(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    bad.append(msg) if not ok else None
async def call(port, ev, data):
    r, w = await asyncio.open_connection("127.0.0.1", port)
    await write_event(w, ev, data)
    res = {"code": None, "fmt": None, "n": 0, "t0": time.monotonic(), "info": None}
    while True:
        e = await asyncio.wait_for(read_event(r), 120)
        if e is None: res["code"] = res["code"] or "closed"; break
        if e.type == "info": res["info"] = e.data; break
        if e.type == "audio-start": res["fmt"] = (e.data["rate"], e.data["width"], e.data["channels"])
        elif e.type == "audio-chunk": res["n"] += len(e.payload)
        elif e.type == "audio-stop": break
        elif e.type == "error": res["code"] = e.data.get("code"); break
    w.close()
    res["gen_ms"] = round((time.monotonic() - res["t0"]) * 1000)
    return res
async def main():
    port, have = int(sys.argv[1]), sys.argv[2] == "1"
    info = (await call(port, "describe", None))["info"] or {}
    tts = (info.get("tts") or [{}])[0]
    v = [(x["name"], x["languages"]) for x in tts.get("voices") or []]
    out(v == [("en_female", ["en"]), ("en_male", ["en"])], f"info on {port}: voices={','.join(n for n, _ in v)}")
    for voice in ("en_female", "en_male", "ar_male"):
        s = await call(port, "synthesize", {"text": "The kitchen light is on.", "voice": {"name": voice}})
        sec = round(s["n"] / 48000, 2)
        if have:
            out(s["code"] is None and s["fmt"] == (24000, 2, 1) and sec > 0.3,
                f"voice {voice}: audio_sec={sec} gen_ms={s['gen_ms']} error={s['code']}")
        else:
            out(s["code"] == "model_missing", f"voice {voice} without the model: error={s['code']}")
    sys.exit(1 if bad else 0)
asyncio.run(main())
PY
api "$URL/api/wyoming/listeners/$LID" | py 'import json,sys
row=json.load(sys.stdin)
mine=[e for e in (row.get("recent") or []) if (e.get("at") or "")[:19] >= sys.argv[1]
      and e.get("voice_source") in ("ha", "unknown")][::-1]            # oldest first, this run only
got=[(e.get("voice"), e.get("voice_source"), e.get("requested_voice")) for e in mine]
want=[("en_female", "ha", None), ("en_male", "ha", None), (row.get("voice"), "unknown", "ar_male")]
ok=got == want
print(("PASS" if ok else "FAIL") + " ring (this run) voices=%s default=%s" % ([g[:2] for g in got], row.get("voice")))
sys.exit(0 if ok else 1)' "$RUN_AT" || FAILS=$((FAILS + 1))

# ---- 4. row Test, samples, /v1/audio/speech
want=200; [ "$HAVE" = 1 ] || want=409
api -X POST "$URL/api/wyoming/listeners/$LID/test" | py 'import json,sys
o=json.load(sys.stdin); have=sys.argv[1] == "1"
ok=(o.get("ok") and o.get("voices") == ["en_female", "en_male"]) if have else o.get("error") == "model_missing"
print(("PASS" if ok else "FAIL") + " row Test: voice=%s audio_sec=%s gen_ms=%s first_audio_ms=%s error=%s" % (o.get("voice"), o.get("audio_sec"), o.get("gen_ms"), o.get("first_audio_ms"), o.get("error")))
sys.exit(0 if ok else 1)' "$HAVE" || FAILS=$((FAILS + 1))
for v in en_female en_male; do
  code=$(api -o /dev/null -w '%{http_code}' -X POST "$URL/api/tts/sample" -d "{\"model\":\"$LFM3\",\"voice\":\"$v\"}")
  [ "$code" = "$want" ] && pass "sample $v: HTTP $code" || fail "sample $v: HTTP $code (want $want)"
done
code=$(api -o /dev/null -w '%{http_code}' -X POST "$URL/v1/audio/speech" -d '{"model":"lfm3","input":"The front door is locked.","voice":"en_male"}')
[ "$code" = "$want" ] && pass "/v1/audio/speech lfm3 en_male: HTTP $code" || fail "/v1/audio/speech lfm3 en_male: HTTP $code (want $want)"

# ---- 5. nothing was downloaded on the way
read -r l2_state l2_dl <<<"$(dl_state $LFM3)"
read -r p2_state p2_dl <<<"$(dl_state $PARADEE)"
[ "$l2_state $l2_dl" = "$l_state $l_dl" ] && pass "no lfm3 download started (state=$l2_state download=$l2_dl)" || fail "lfm3 changed: $l_state/$l_dl -> $l2_state/$l2_dl"
[ "$p2_state $p2_dl" = "$p_state $p_dl" ] && pass "no paradee download started (state=$p2_state download=$p2_dl)" || fail "paradee changed: $p_state/$p_dl -> $p2_state/$p2_dl"

cleanup
[ "$FAILS" = 0 ] && echo "RESULT PASS" || echo "RESULT FAIL ($FAILS)"
[ "$FAILS" = 0 ]
