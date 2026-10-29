#!/usr/bin/env bash
# L1c: run one llama.cpp server (LFM3-Audio) for the spike.
# - server-cuda-b11960 only (owner rule: no full-cuda pull)
# - model + mmproj mounted :ro (LM Studio's folder by default; F16 rebuild uses the spike folder)
# - -rea off requested; note it does NOT disable this model's thinking (see results.md)
# - bind 0.0.0.0 inside, publish 127.0.0.1 only (a container bound to 127.0.0.1 is unreachable through the publish)
#
# usage: ./run-server.sh [ctx_size]
#   MODEL_DIR / MODEL_FILE / MMPROJ_DIR / MMPROJ_FILE override the weights.
set -euo pipefail

CTX=${1:-8192}
NAME=lfm3-llamacpp-spike
IMAGE=ghcr.io/ggml-org/llama.cpp:server-cuda-b11960
MODEL_DIR=${MODEL_DIR:-$HOME/.lmstudio/models/LiquidAI/LFM3-Audio-2B-GGUF}
MODEL_FILE=${MODEL_FILE:-LFM3-Audio-2B-Q8_0.gguf}
MMPROJ_DIR=${MMPROJ_DIR:-$MODEL_DIR}
MMPROJ_FILE=${MMPROJ_FILE:-mmproj-LFM3-Audio-2B-F16.gguf}
CLIPS=${CLIPS:-$HOME/lfm3-spike/clips}
OUT=${OUT:-$HOME/lfm3-tts-out}
TAG=${TAG:-$MODEL_FILE}

# one model load at a time
docker rm -f "$NAME" >/dev/null 2>&1 || true
mkdir -p "$OUT"

mounts=(-v "$MODEL_DIR":/models:ro -v "$CLIPS":/clips:ro -v "$OUT":/out)
mmproj_path=/models/$MMPROJ_FILE
if [ "$MMPROJ_DIR" != "$MODEL_DIR" ]; then
  mounts+=(-v "$MMPROJ_DIR":/mmproj:ro)
  mmproj_path=/mmproj/$MMPROJ_FILE
fi

docker run --rm -d --name "$NAME" --gpus all --user "$(id -u):$(id -g)" \
  -p 127.0.0.1:10480:10480 \
  "${mounts[@]}" \
  --entrypoint /app/llama-server "$IMAGE" \
  -m "/models/$MODEL_FILE" -mm "$mmproj_path" \
  -c "$CTX" -ngl all -np 1 -rea off --host 0.0.0.0 --port 10480 --no-webui
echo "started $NAME ctx=$CTX weights=$TAG"
