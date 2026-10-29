#!/usr/bin/env bash
# L1c reference snapshot: transcribe the clips with the live worker's large-v3.
# Output goes to $HOME/lfm3-spike/ref/ — OUTSIDE the repo (transcripts are user content).
# Then unloads large-v3 so the GPU is free for the llama.cpp container.
set -euo pipefail

REPO=${REPO:-$HOME/Documents/whisper-asr}
WORKER=${WORKER:-http://127.0.0.1:9000}
CLIPS=${CLIPS:-$HOME/lfm3-spike/clips}
REF=${REF:-$HOME/lfm3-spike/ref}
MODEL=${MODEL:-large-v3}

set -a; . "$REPO/.env"; set +a
AUTH=(-H "X-Worker-Token: $WORKER_TOKEN")
mkdir -p "$REF"

for clip in clip-01 clip-02 clip-03 clip-ar; do
  f="$CLIPS/$clip.wav"
  [ -f "$f" ] || { echo "missing $f" >&2; exit 1; }
  t0=$(date +%s.%N)
  code=$(curl -sS -o "$REF/$clip.json" -w '%{http_code}' "${AUTH[@]}" \
    -F "file=@$f" -F "model=$MODEL" -F "response_format=json" \
    "$WORKER/v1/audio/transcriptions")
  t1=$(date +%s.%N)
  printf '%-10s http=%s wall=%.2fs bytes=%s\n' "$clip" "$code" "$(echo "$t1-$t0"|bc)" "$(stat -c%s "$REF/$clip.json")"
done

# Unload so the next phase measures llama.cpp alone.
curl -sS -X POST "${AUTH[@]}" "$WORKER/models/$MODEL/unload" -o "$REF/unload.json" -w 'unload http=%{http_code}\n' || true
sleep 2
nvidia-smi --query-gpu=memory.used --format=csv,noheader
