#!/usr/bin/env bash
# L1c ASR probe: both request shapes against llama-server.
#   A) POST /v1/audio/transcriptions   multipart file (+ language)
#   B) POST /v1/chat/completions       input_audio content part + "Perform ASR."
# Writes JSONL to $OUT/asr.jsonl (outside the repo) and never prints transcript text.
#
# usage: ./asr.sh <warm-reps>
set -uo pipefail

BASE=${BASE:-http://127.0.0.1:10480}
CLIPS=${CLIPS:-$HOME/lfm3-spike/clips}
OUT=${OUT:-$HOME/lfm3-spike/out}
REPS=${1:-5}
JSONL="$OUT/asr.jsonl"
mkdir -p "$OUT"
: > "$JSONL"

# --- shape A: multipart /v1/audio/transcriptions -----------------------------
shape_transcriptions() {  # clip lang cold
  local clip=$1 lang=${2:-} cold=$3 t0 body hdr
  local args=(-sS -o "$OUT/.resp.json" -w '%{http_code} %{time_total}'
              -F "file=@$CLIPS/$clip.wav")
  [ -n "$lang" ] && args+=(-F "language=$lang")
  t0=$(date +%s.%N)
  hdr=$(curl "${args[@]}" "$BASE/v1/audio/transcriptions")
  local code=${hdr%% *} wall=${hdr##* }
  python3 - "$JSONL" "$clip" "transcriptions" "${lang:-auto}" "$cold" "$code" "$wall" "$OUT/.resp.json" <<'PY'
import json,sys
jsonl,clip,shape,lang,cold,code,wall,path = sys.argv[1:9]
raw=open(path,encoding='utf-8',errors='replace').read()
try: body=json.loads(raw)
except Exception: body={"_raw_head":raw[:200]}
text=body.get("text","") if isinstance(body,dict) else ""
rec=dict(clip=clip,shape=shape,lang=lang,cold=cold=="1",http=int(code),wall=float(wall),
         chars=len(text),words=len(text.split()),
         usage=body.get("usage"),finish_reason=body.get("finish_reason"),
         model=body.get("model"),task=body.get("task"),
         response_lang=body.get("language"),text=text)
open(jsonl,"a",encoding="utf-8").write(json.dumps(rec,ensure_ascii=False)+"\n")
print(f'{clip:9} {shape:15} lang={lang:4} cold={cold} http={code} wall={float(wall):.3f}s chars={len(text)} words={len(text.split())}')
PY
}

# --- shape B: chat completions with input_audio ------------------------------
shape_chat() {  # clip prompt cold [lang]
  local clip=$1 prompt=$2 cold=$3
  python3 - "$CLIPS/$clip.wav" "$prompt" "$OUT/.payload.json" <<'PY'
import base64,json,sys
wav,prompt,path=sys.argv[1:4]
b64=base64.b64encode(open(wav,'rb').read()).decode()
payload={"messages":[{"role":"user","content":[
    {"type":"input_audio","input_audio":{"data":b64}},
    {"type":"text","text":prompt}]}],"max_tokens":512,"temperature":0}
json.dump(payload,open(path,'w'))
PY
  local hdr code wall
  hdr=$(curl -sS -o "$OUT/.chat.json" -w '%{http_code} %{time_total}' \
        -H 'Content-Type: application/json' --data-binary @"$OUT/.payload.json" \
        "$BASE/v1/chat/completions")
  code=${hdr%% *}; wall=${hdr##* }
  python3 - "$JSONL" "$clip" "$cold" "$code" "$wall" "$OUT/.chat.json" <<'PY'
import json,sys
jsonl,clip,cold,code,wall,path=sys.argv[1:7]
raw=open(path,encoding='utf-8',errors='replace').read()
try: body=json.loads(raw)
except Exception: body={}
ch=(body.get("choices") or [{}])[0]
msg=ch.get("message") or {}
text=msg.get("content") or ""
usage=body.get("usage") or {}
rec=dict(clip=clip,shape="chat",lang="auto",cold=cold=="1",http=int(code),wall=float(wall),
         chars=len(text),words=len(text.split()),
         prompt_tokens=usage.get("prompt_tokens"),completion_tokens=usage.get("completion_tokens"),
         finish_reason=ch.get("finish_reason"),reasoning_chars=len(msg.get("reasoning_content") or ""),
         text=text)
open(jsonl,"a",encoding="utf-8").write(json.dumps(rec,ensure_ascii=False)+"\n")
print(f'{clip:9} {"chat":15} lang=auto cold={cold} http={code} wall={float(wall):.3f}s chars={len(text)} words={len(text.split())} finish={ch.get("finish_reason")}')
PY
}

PROMPT="Perform ASR."

# cold runs: restart the server so the measurement is genuinely post-load.
cold_run() {  # clip shape lang
  local clip=$1 shape=$2 lang=${3:-}
  "$(dirname "$0")/run-server.sh" 8192 >/dev/null
  for _ in $(seq 1 120); do
    [ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 1 "$BASE/health")" = "200" ] && break
    sleep 0.5
  done
  sleep 1
  if [ "$shape" = transcriptions ]; then shape_transcriptions "$clip" "$lang" 1
  else shape_chat "$clip" "$PROMPT" 1; fi
}

cold_run clip-01 transcriptions ""
cold_run clip-01 chat ""
cold_run clip-ar transcriptions ar
cold_run clip-ar chat ""

for clip in clip-01 clip-02 clip-03 clip-ar; do
  lang=""; [ "$clip" = clip-ar ] && lang=ar
  for r in $(seq 1 "$REPS"); do shape_transcriptions "$clip" "$lang" 0; done
done
for clip in clip-01 clip-02 clip-03 clip-ar; do
  for r in $(seq 1 "$REPS"); do shape_chat "$clip" "$PROMPT" 0; done
done
echo "wrote $JSONL ($(wc -l < "$JSONL") records)"
