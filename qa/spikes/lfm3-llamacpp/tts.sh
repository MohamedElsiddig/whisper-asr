#!/usr/bin/env bash
# L1c TTS probe: POST /tts on llama-server. WAVs are saved for the owner to listen to.
#   EN + AR text  x  male/female voice  x  seed
# Reports per file: bytes, audio seconds, wall time, RTF, streamed TTFB, md5.
# Output dir defaults to ~/lfm3-tts-out (OUTSIDE the repo).
set -uo pipefail

BASE=${BASE:-http://127.0.0.1:10480}
OUT=${OUT:-$HOME/lfm3-tts-out}
SEED=${SEED:-424242}
JSONL="$OUT/tts.jsonl"
mkdir -p "$OUT"
[ -n "${RESET:-}" ] && : > "$JSONL"
[ -f "$JSONL" ] || : > "$JSONL"

EN=${EN_TEXT:-"The quick brown fox jumps over the lazy dog."}
AR=${AR_TEXT:-"مرحباً بك، هذا اختبار للصوت العربي في المساعد المحلي."}

tts_one() {  # tag lang voice text
  local tag=$1 lang=$2 voice=$3 text=$4
  local file="$OUT/tts-$tag.wav"
  python3 - "$text" "$voice" "$lang" "$SEED" "$OUT/.payload.json" <<'PY'
import json,sys
text,voice,lang,seed,path=sys.argv[1:6]
json.dump({"input":text,"voice":voice,"lang":lang,"seed":int(seed),
           "response_format":"wav","temperature":0}, open(path,'w'), ensure_ascii=False)
PY
  local hdr code wall
  hdr=$(curl -sS -o "$file" -w '%{http_code} %{time_total} %{size_download}' \
        -H 'Content-Type: application/json' --data-binary @"$OUT/.payload.json" "$BASE/tts")
  code=${hdr%% *}; rest=${hdr#* }; wall=${rest%% *}
  python3 - "$JSONL" "$tag" "$lang" "$voice" "$code" "$wall" "$file" <<'PY'
import hashlib,json,os,sys,wave
jsonl,tag,lang,voice,code,wall,path=sys.argv[1:8]
secs=None; rate=None; ch=None
try:
    with wave.open(path,'rb') as w:
        rate=w.getframerate(); ch=w.getnchannels()
        secs=w.getnframes()/float(rate)
except Exception:
    pass
size=os.path.getsize(path)
md5=hashlib.md5(open(path,'rb').read()).hexdigest()[:12]
rec=dict(kind="tts",tag=tag,lang=lang,voice=voice,http=int(code),wall=float(wall),
         bytes=size,audio_s=round(secs,3) if secs else None,rate=rate,channels=ch,
         rtf=round(float(wall)/secs,3) if secs else None,md5=md5)
open(jsonl,"a").write(json.dumps(rec)+"\n")
print(f'{tag:14} http={code} wall={float(wall):6.2f}s audio={rec["audio_s"]}s '
      f'rtf={rec["rtf"]} bytes={size} md5={md5}')
PY
}

tts_stream_one() {  # tag lang voice text   (stream:true -> time to first byte)
  local tag=$1 lang=$2 voice=$3 text=$4
  local file="$OUT/tts-$tag-stream.wav"
  python3 - "$BASE" "$OUT" "$tag" "$lang" "$voice" "$text" "$SEED" <<'PY'
import hashlib,http.client,json,os,sys,time,urllib.parse,wave
base,out,tag,lang,voice,text,seed=sys.argv[1:8]
u=urllib.parse.urlparse(base)
conn=http.client.HTTPConnection(u.hostname,u.port or 80,timeout=300)
payload=json.dumps({"input":text,"voice":voice,"lang":lang,"seed":int(seed),
                    "stream":True,"response_format":"wav"},ensure_ascii=False).encode()
t0=time.time()
conn.request("POST","/tts",body=payload,headers={"Content-Type":"application/json"})
r=conn.getresponse()
first=r.read(1024)          # first chunk = header + first audio frames
ttfb=time.time()-t0
buf=[first]
half_at=None
while True:
    chunk=r.read(16384)
    if not chunk: break
    buf.append(chunk)
    if half_at is None and sum(len(b) for b in buf) >= 44+24000:  # first 0.5 s of 24 kHz 16-bit mono
        half_at=time.time()-t0
data=b"".join(buf); wall=time.time()-t0
path=os.path.join(out,f"tts-{tag}-stream.wav")
open(path,"wb").write(data)
secs=None
try:
    with wave.open(path,"rb") as w:
        rate,ch = w.getframerate(), w.getnchannels()
    secs=max(0,len(data)-44)/float(rate*ch*2)   # byte-derived: streamed WAV headers carry bogus nframes
except Exception:
    secs=max(0,len(data)-44)/48000.0
rec=dict(kind="tts_stream",tag=tag,lang=lang,voice=voice,http=r.status,
         ttfb=round(ttfb,3),first_half_second=round(half_at,3) if half_at else None,wall=round(wall,3),bytes=len(data),
         audio_s=round(secs,3) if secs else None,
         md5=hashlib.md5(data).hexdigest()[:12])
open(os.path.join(out,"tts.jsonl"),"a").write(json.dumps(rec)+"\n")
print(f'{tag+"-stream":21} http={r.status} ttfb={rec["ttfb"]}s total={rec["wall"]}s '
      f'audio={rec["audio_s"]}s bytes={rec["bytes"]} half_s={rec.get("first_half_second")}s')
PY
}

for voice in male female; do
  tts_one "en-$voice" en "$voice" "$EN"
  tts_one "ar-$voice" ar "$voice" "$AR"
done
# second seed to show voice/seed behaviour, plus streamed TTFB
tts_one "en-male-s2" en male "$EN"
tts_stream_one "ar-female" ar female "$AR"
tts_stream_one "en-male" en male "$EN"

# unknown voice -> does it fall back silently?
tts_one "en-unknownvoice" en "robot" "$EN"

echo "wrote $JSONL"
ls -l "$OUT"/tts-*.wav 2>/dev/null | awk '{print $5, $9}'
