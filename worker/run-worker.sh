#!/bin/sh
# launchd's entry point for a worker the setup agent installed (~/.whisper-asr; #50 S3). It is not used by the Mac
# app's own worker (that one starts through `make worker-start`).
#   ./.env (plain KEY=value lines, read with sed and never sourced, so a path with a space is fine):
#   WORKER_TOKEN (local, used only by the supervisor's /health check), WORKER_PORT, WORKER_HOST, WORKER_DATA_DIR.
#   Runs under worker/supervisor.sh: it restarts the worker when it exits and kills it when it wedges.
cd "$(dirname "$0")/.." || exit 1
mkdir -p run

envval() {  # KEY -> its last value in ./.env, one pair of surrounding double quotes removed
  sed -n "s/^$1=//p" ./.env 2>/dev/null | tail -n 1 | sed -e 's/^"\(.*\)"$/\1/'
}

WORKER_TOKEN=$(envval WORKER_TOKEN)
WORKER_PORT=$(envval WORKER_PORT)
WORKER_HOST=$(envval WORKER_HOST)
WORKER_DATA_DIR=$(envval WORKER_DATA_DIR)
for v in WORKER_PORT WORKER_HOST WORKER_DATA_DIR; do   # an empty value would override the worker's own default
  eval "[ -n \"\$$v\" ]" || unset "$v"
done
SUPERVISOR_STOP="$PWD/run/worker.stop"
export WORKER_TOKEN WORKER_PORT WORKER_HOST WORKER_DATA_DIR SUPERVISOR_STOP
exec sh worker/supervisor.sh "$PWD/.worker-env/bin/python" worker/worker.py
