#!/usr/bin/env bash
# Home Assistant voice test (L11): one command that checks the whole Wyoming setup end to end. Docker only; nothing is
# installed on the host. Run it as `make ha-test` (see README "Testing Home Assistant voice").
#
#   scripts/ha_e2e.sh [options]                throwaway mode (default)
#   scripts/ha_e2e.sh --live [options]         read-only against the owner's real listeners
#
# Throwaway mode: a private network (haqa-net), a fresh data volume (haqa-data), a throwaway app (no published port),
# a throwaway TTS companion (Paradee + Supertonic, voice models mounted read-only) and a fake LM Studio. The app uses
# the LIVE worker (read-only: it only sends transcriptions) once it is idle, or a throwaway worker (--worker
# throwaway). The live :8010 app, its data, its listeners and its settings are never touched. Everything is removed
# on exit, also on failure or Ctrl-C (trap).
#
# Options (the rest goes to scripts/ha_e2e.py, see --help there):
#   --live                  test the real listeners from loopback (host network). No writes, no config changes.
#   --worker live|throwaway the worker the throwaway app talks to (default live)
#   --tree                  run the checkout's app/src instead of the code baked into the image
#   --force                 skip the "live worker is idle" gate
#   --json FILE             write the JSON report to FILE (also: --json - for stdout)
#   --keep                  do not remove the throwaway containers at the end (debugging). The throwaway volume holds
#                           the worker row (its token) until --down.
#   --p50 S / --p95 S       STT warm latency limits in seconds (defaults 0.5 / 0.9; env HA_E2E_P50 / HA_E2E_P95)
#   --down                  only remove leftovers of an earlier run and exit
# Exit code: 0 all checks passed (skips are fine), 1 a check failed, 2 the test could not run.
set -uo pipefail
cd "$(dirname "$0")/.."
REPO=$PWD
IMG=${APP_IMG:-whisper-asr-app:latest}
NET=haqa-net
LABEL=whisper-asr.ha-e2e
LIVE_WORKER=${LIVE_WORKER_CONTAINER:-whisper-asr-api}
APP_HOST_PORT=$(sed -n 's/^APP_HOST_PORT=//p' .env 2>/dev/null | head -1)
APP_HOST_PORT=${APP_HOST_PORT:-9000}
LIVE_APP=${LIVE_APP_URL:-http://127.0.0.1:$APP_HOST_PORT}

LIVE=0 WORKER=live TREE=0 FORCE=0 KEEP=0 DOWN=0 JSON_OUT="" PASS=()
while [ $# -gt 0 ]; do
  case "$1" in
    --live) LIVE=1 ;;
    --worker) WORKER=${2:-}; shift ;;
    --tree) TREE=1 ;;
    --force) FORCE=1 ;;
    --keep) KEEP=1 ;;
    --down) DOWN=1 ;;
    --json) JSON_OUT=${2:-}; shift ;;
    -h|--help) sed -n 2,28p "$0"; exit 0 ;;
    *) PASS+=("$1") ;;
  esac
  shift
done
case "$WORKER" in live|throwaway) ;; *) echo "ERROR --worker must be live or throwaway" >&2; exit 2 ;; esac
command -v docker >/dev/null || { echo "ERROR docker is not available" >&2; exit 2; }

cleanup() {
  [ "$KEEP" = 1 ] && [ "${1:-}" != force ] && { echo "(--keep: containers left; run scripts/ha_e2e.sh --down)"; return; }
  ids=$(docker ps -aq --filter "label=$LABEL" 2>/dev/null)
  [ -n "$ids" ] && docker rm -f $ids >/dev/null 2>&1
  # network and volume only when they carry the test label (never a same-named resource of something else)
  [ -n "$(docker network ls -q --filter "label=$LABEL" --filter "name=^$NET$")" ] && docker network rm $NET >/dev/null 2>&1
  [ -n "$(docker volume ls -q --filter "label=$LABEL" --filter "name=^haqa-data$")" ] && docker volume rm haqa-data >/dev/null 2>&1
  return 0
}
if [ "$DOWN" = 1 ]; then cleanup force; echo "removed the throwaway containers, network and volume"; exit 0; fi

# --- the live worker must be idle before the GPU is used (throwaway app on the live worker, or --live) -------------
GATE_BLIND=""
gpu_idle() {
  if ! command -v nvidia-smi >/dev/null; then GATE_BLIND="$GATE_BLIND no-nvidia-smi"; return 0; fi
  local i u
  for i in 1 2 3; do
    u=$(nvidia-smi --query-gpu=utilization.gpu --format=csv,noheader,nounits 2>/dev/null | head -1 | tr -d ' ')
    case "$u" in ''|*[!0-9]*) GATE_BLIND="$GATE_BLIND gpu-unreadable"; return 0 ;; esac
    [ "$u" -gt 10 ] && { echo "GPU utilisation ${u}%"; return 1; }
    sleep 1
  done
  return 0
}
live_conns() {   # open connections on the live listeners (read-only GET); empty = unreachable / password
  curl -fsS -m 5 "$LIVE_APP/api/wyoming" 2>/dev/null | python3 -c "
import json,sys
try: d=json.load(sys.stdin); print(sum(int(l.get('connections') or 0) for l in d['listeners']))
except Exception: pass" 2>/dev/null
}
if [ "$LIVE" = 1 ] || [ "$WORKER" = live ]; then
  why=""
  if [ "$FORCE" != 1 ]; then why=$(gpu_idle) || { echo "ERROR the live worker is busy ($why). Run again when it is idle, or pass --force." >&2; exit 2; }; else gpu_idle >/dev/null; fi
  c=$(live_conns)
  if [ -z "$c" ]; then GATE_BLIND="$GATE_BLIND no-connection-count"
  elif [ "$c" != 0 ] && [ "$FORCE" != 1 ]; then
    echo "ERROR the live listeners have $c open connection(s) (Home Assistant is talking). Run again later or pass --force." >&2; exit 2
  fi
  if [ -n "$GATE_BLIND" ]; then
    echo "NOTE the idle check could not run completely:$GATE_BLIND (GPU load or live connections unknown)." >&2
    [ "$FORCE" = 1 ] || { echo "ERROR refusing to use the live worker blind. Pass --force to go ahead." >&2; exit 2; }
  fi
fi

OUT_ARGS=()
if [ -n "$JSON_OUT" ] && [ "$JSON_OUT" != - ]; then
  case "$JSON_OUT" in /*) ;; *) JSON_OUT=$PWD/$JSON_OUT ;; esac
  : > "$JSON_OUT" || { echo "ERROR cannot write $JSON_OUT" >&2; exit 2; }
  OUT_ARGS=(--json /out/report.json); OUT_MOUNT=(-v "$JSON_OUT:/out/report.json")
else
  [ "$JSON_OUT" = - ] && OUT_ARGS=(--json -)
  OUT_MOUNT=()
fi
SRC_MOUNT=(); [ "$TREE" = 1 ] && SRC_MOUNT=(-v "$REPO/app/src:/app/src:ro")
CLIENT_COMMON=(--rm --user 1000:1000 -e PYTHONPATH=/app/src -e PYTHONDONTWRITEBYTECODE=1 "${SRC_MOUNT[@]}"
  -v "$REPO/scripts/ha_e2e.py:/ha/ha_e2e.py:ro" -v "$REPO/scripts/ha_e2e_data:/ha/ha_e2e_data:ro" --entrypoint python)

# --- --live: the client on the host network, against the real ports ----------------------------------------------
if [ "$LIVE" = 1 ]; then
  exec docker run "${CLIENT_COMMON[@]}" --network host "${OUT_MOUNT[@]}" "$IMG" /ha/ha_e2e.py --mode live \
    --app "$LIVE_APP" "${OUT_ARGS[@]}" "${PASS[@]}"
fi

# --- throwaway mode ------------------------------------------------------------------------------------------------
trap 'cleanup' EXIT
trap 'echo; echo "interrupted, cleaning up" >&2; exit 130' INT TERM HUP
cleanup force                                                    # leftovers of a run that was killed hard
docker image inspect "$IMG" >/dev/null 2>&1 || { echo "ERROR image $IMG not found (make up builds it)" >&2; exit 2; }
docker volume inspect whisper-asr_tts-models >/dev/null 2>&1 || { echo "ERROR the voice-model volume whisper-asr_tts-models is missing" >&2; exit 2; }
docker image inspect whisper-asr-tts-paradee:latest >/dev/null 2>&1 || { echo "ERROR image whisper-asr-tts-paradee:latest not found (make tts-up builds it)" >&2; exit 2; }

docker network create --label $LABEL=1 $NET >/dev/null || { echo "ERROR cannot create the network" >&2; exit 2; }
docker volume create --label $LABEL=1 haqa-data >/dev/null
docker run --rm -v haqa-data:/d --entrypoint chown "$IMG" -R 1000:1000 /d 2>/dev/null \
  || docker run --rm --user 0:0 -v haqa-data:/d --entrypoint chown "$IMG" -R 1000:1000 /d >/dev/null

# the worker: the live one (token read from its container, never printed) or a throwaway one
if [ "$WORKER" = live ]; then
  tok=$(docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$LIVE_WORKER" 2>/dev/null | sed -n 's/^WORKER_TOKEN=//p' | head -1)
  [ -n "$tok" ] || { echo "ERROR cannot find the live worker container ($LIVE_WORKER) or its token; use --worker throwaway" >&2; exit 2; }
  export HA_E2E_WORKER_TOKEN=$tok HA_E2E_WORKER_URL=http://host.docker.internal:9000/v1
  WORKER_HOST=(--add-host host.docker.internal:host-gateway)
else
  WIMG=$(sed -n 's/^WORKER_IMAGE=//p' .env 2>/dev/null | head -1); WIMG=${WIMG:-whisper-asr-api:local}
  export HA_E2E_WORKER_TOKEN=$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n') HA_E2E_WORKER_URL=http://haqa-worker:9000/v1
  WORKER_HOST=()
  docker run -d --name haqa-worker --label $LABEL=1 --network $NET --gpus all -e WORKER_TOKEN="$HA_E2E_WORKER_TOKEN" \
    -e WHISPER_MODEL=large-v3-turbo -e WHISPER_DEVICE=cuda -e WHISPER_COMPUTE=float16 -e WHISPER_MAX_LOADED=2 \
    -e WHISPER_MODEL_DIR=/models -e HF_HOME=/models -e DATA_DIR=/data -e PORT=9000 -e WHISPER_IDLE_UNLOAD_MIN=5 \
    -v "$REPO/worker/cuda/models:/models:ro" --tmpfs /data "$WIMG" >/dev/null \
    || { echo "ERROR cannot start the throwaway worker" >&2; exit 2; }
fi

docker run -d --name haqa-tts --label $LABEL=1 --network $NET --network-alias tts-paradee --read-only --tmpfs /tmp:exec,size=64m \
  --cap-drop ALL --security-opt no-new-privileges:true -e PARADEE_THREADS=4 -e SUPERTONIC_THREADS=2 \
  -v whisper-asr_tts-models:/tts-models:ro whisper-asr-tts-paradee:latest >/dev/null || { echo "ERROR cannot start the TTS companion" >&2; exit 2; }
docker run -d --name haqa-lm --label $LABEL=1 --network $NET --user 1000:1000 -e PYTHONDONTWRITEBYTECODE=1 \
  -v "$REPO/scripts/ha_e2e.py:/ha/ha_e2e.py:ro" --entrypoint python "$IMG" /ha/ha_e2e.py fake-lm --port 1234 >/dev/null \
  || { echo "ERROR cannot start the fake LM Studio" >&2; exit 2; }
# the app: its own volume and network, ports only inside haqa-net. No -e for the token other than by name (docker ps
# and the logs never show it). WORKER_URL/TOKEN seed the unused native row only; the real worker row is made by the client.
docker run -d --name haqa-app --label $LABEL=1 --network $NET --user 1000:1000 "${WORKER_HOST[@]}" "${SRC_MOUNT[@]}" \
  -v haqa-data:/data -v whisper-asr_tts-models:/tts-models:ro \
  -e DATA_DIR=/data -e OUTPUT_DIR=/tmp -e HOST_HOME=/home/x -e WORKER_TOKEN=haqa-unused-seed-token-00000000 \
  -e WYOMING_PORTS=18310-18319 -e WYOMING_BIND=127.0.0.1 -e LM_PROXY_PORT=18320 -e TTS_PARADEE_URL=http://tts-paradee:8080 \
  "$IMG" >/dev/null || { echo "ERROR cannot start the throwaway app" >&2; exit 2; }

docker run "${CLIENT_COMMON[@]}" --network $NET --label $LABEL=1 -e HA_E2E_WORKER_TOKEN -e HA_E2E_WORKER_URL \
  --add-host host.docker.internal:host-gateway "${OUT_MOUNT[@]}" "$IMG" /ha/ha_e2e.py --mode throwaway \
  --app http://haqa-app:9000 --listen-host haqa-app --lm-proxy-port 18320 --live-app "http://host.docker.internal:$APP_HOST_PORT" \
  --worker-kind "$WORKER" "${OUT_ARGS[@]}" "${PASS[@]}"
rc=$?
[ $rc -ge 2 ] && { echo "--- app log tail (levels only, no text) ---"; docker logs --tail 15 haqa-app 2>&1 | cut -c1-200; }
exit $rc
