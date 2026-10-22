#!/bin/sh
# Keeps the native worker running (started by `make up`; nothing installed, no launchd).
#   usage: worker/supervisor.sh <python> <worker.py>
#   env:   WORKER_PORT (9001), WORKER_TOKEN, SUPERVISOR_STOP (stop-file path; `make down` creates it)
# - restarts the worker whenever it exits (the app's watchdog asks it to exit via POST /shutdown)
# - kills it if /health fails 3 times in a row (10 s apart) after it has answered once (a wedged process)
PY=$1; W=$2
PORT=${WORKER_PORT:-9001}
STOP=${SUPERVISOR_STOP:-run/worker.stop}
rm -f "$STOP"
child=""
log() { echo "$(date '+%Y-%m-%d %H:%M:%S') supervisor: $*"; }
trap 'touch "$STOP"; [ -n "$child" ] && kill "$child" 2>/dev/null; exit 0' TERM INT
while [ ! -f "$STOP" ]; do
  "$PY" "$W" &
  child=$!
  log "worker started (pid $child, port $PORT)"
  seen=0; fails=0
  while kill -0 "$child" 2>/dev/null; do
    sleep 10 & wait $!
    kill -0 "$child" 2>/dev/null || break
    if curl -fs -m 5 -H "X-Worker-Token: $WORKER_TOKEN" "http://127.0.0.1:$PORT/health" >/dev/null 2>&1; then
      seen=1; fails=0
    elif [ "$seen" = 1 ]; then
      fails=$((fails + 1))
      if [ "$fails" -ge 3 ]; then
        log "/health failed 3x in a row; killing worker $child for a restart"
        kill -9 "$child" 2>/dev/null
      fi
    fi
  done
  wait "$child"; code=$?
  [ -f "$STOP" ] && break
  log "worker exited (code $code); restarting"
  sleep 1
done
log "stopped"
