#!/bin/sh
# Worker environment setup and lifecycle (P3.7). Used by the Makefile and by worker/host-helper.sh (decision 29):
#   sh worker/setup.sh setup         make setup-worker: venv + mlx-whisper + huggingface_hub (that venv only)
#   sh worker/setup.sh uninstall     make uninstall-worker: remove the app's venv (never ~/whisper-env)
#   sh worker/setup.sh check         is the env usable? (writes the status file the app reads)
#   sh worker/setup.sh python        print the interpreter the worker runs with
#   sh worker/setup.sh setup-parakeet      make setup-parakeet (P11 S1b): the Parakeet add-on, pinned and `--no-deps`, into
#                                    .worker-env/parakeet only (pip --target; the worker env is never modified)
#   sh worker/setup.sh uninstall-parakeet  make uninstall-parakeet: delete .worker-env/parakeet
#   sh worker/setup.sh up            make up (decision 27): decide whether to start the local worker. Prints one word
#                                    on stdout: start | app-only | none (prompts and messages go to stderr)
#   sh worker/setup.sh worker-start  make worker-start: start worker/worker.py under worker/supervisor.sh
#   sh worker/setup.sh worker-stop   make worker-stop
#   sh worker/setup.sh gpu-start     set up + start the CUDA worker (worker/cuda/docker-compose.yaml) on Linux.
#                                    Builds what is missing first: the whisper-asr:cuda base image (Dockerfile.base,
#                                    one time, ~10 min) and then the app image (whisper-asr-api:local, only when it
#                                    does not exist yet), then `compose up -d` + `compose ps`. Never runs `down`/`rm`.
#   sh worker/setup.sh gpu-stop      A76: `compose stop` of worker/cuda only (the container stays; never down, never -v).
#   sh worker/setup.sh gpu-restart   A76: gpu-stop, then gpu-start with `up -d --force-recreate` (re-reads .env + code).
# The host helper runs `setup` as separate steps (same functions):
#   check-python | create-env | install | use-existing | mode-set full|app-only | info (key=value lines)
# Setup mode (decision 27), remembered in .env as SETUP_MODE=full|app-only. MODE=full|app-only overrides it
# (`make up MODE=app-only`). With no usable env and no mode, an interactive `make up` asks:
#   [1] App + local GPU worker (offers make setup-worker, Y/n)   [2] App only (add a remote worker in System -> Workers)
# `make setup-worker` switches the mode to full.
# The env is .worker-env/ in the app folder when it exists, else the existing ~/whisper-env when present, else
# .worker-env/ (created by setup). REUSE_ENV=1 makes setup use ~/whisper-env, REUSE_ENV=0 always .worker-env/.
# Status file: run/worker-setup.json {"status": "ready"|"missing"|"app-only", "env", "reason", "checked_at"}; the app reads it
# through the read-only bind mount of run/ and shows "Worker not set up" when it says missing.
# Test hooks: DRY_RUN=1 prints the commands instead of running them (and writes no status); RUN_DIR, HOME,
# WORKER_ENV_DIR, SETUP_UNAME_S / SETUP_UNAME_M (platform), ENV_FILE (.env), SETUP_INTERACTIVE=1|0 (default: stdin
# is a tty), WORKER_PORT and WORKER_START_TRIES can be overridden.
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
RUN="${RUN_DIR:-$ROOT/run}"
STATUS="$RUN/worker-setup.json"
EXISTING="$HOME/whisper-env"
APP_ENV="${WORKER_ENV_DIR:-$ROOT/.worker-env}"
PKGS="mlx-whisper huggingface_hub"
# P11 S1b: the Parakeet add-on (parakeet-mlx and its pure-Python/wheel dependencies, versions measured in S0-M on
# Python 3.14). `--no-deps` keeps numpy/scipy/mlx/huggingface_hub the worker env's own: this list excludes them.
PARAKEET_DIR="${PARAKEET_ENV_DIR:-$APP_ENV/parakeet}"    # the same resolution worker.py uses
PARAKEET_REQ="$ROOT/worker/parakeet-requirements.txt"    # exact pins + sha256 of every wheel (--require-hashes)
DRY="${DRY_RUN:-0}"
ENVF="${ENV_FILE:-$ROOT/.env}"
PIDF="$RUN/worker.pid"
LOGF="$RUN/worker.log"

pick_env() {
  case "${REUSE_ENV:-}" in 1) echo "$EXISTING"; return ;; 0) echo "$APP_ENV"; return ;; esac
  if [ -x "$APP_ENV/bin/python" ]; then echo "$APP_ENV"
  elif [ -x "$EXISTING/bin/python" ]; then echo "$EXISTING"
  else echo "$APP_ENV"; fi
}

run() {
  if [ "$DRY" = 1 ]; then echo "+ $*"; else "$@"; fi
}

write_status() {  # status env reason
  if [ "$DRY" = 1 ]; then echo "(dry run) status would be: $1 ($3)"; return; fi
  mkdir -p "$RUN"
  printf '{"status": "%s", "env": "%s", "reason": "%s", "checked_at": "%s"}\n' \
    "$1" "$2" "$3" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$STATUS.tmp"
  mv "$STATUS.tmp" "$STATUS"
}

usable() {  # env -> 0 if the worker's imports work
  [ -x "$1/bin/python" ] && "$1/bin/python" -c "import mlx.core, mlx_whisper, huggingface_hub, numpy" >/dev/null 2>&1
}

apple_silicon() {
  [ "${SETUP_UNAME_S:-$(uname -s)}" = Darwin ] && [ "${SETUP_UNAME_M:-$(uname -m)}" = arm64 ]
}

linux() {
  [ "${SETUP_UNAME_S:-$(uname -s)}" = Linux ]
}

find_python() {  # the newest python3.x >= 3.10 on PATH (macOS's own /usr/bin/python3 is 3.9: too old for mlx)
  for c in python3.15 python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
    p=$(command -v "$c" 2>/dev/null || true)
    if [ -n "$p" ] && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then echo "$p"; return; fi
  done
}

mode_get() {  # the remembered SETUP_MODE ("" if none)
  if [ -f "$ENVF" ]; then sed -n 's/^SETUP_MODE=//p' "$ENVF" | tail -n 1; fi
}

mode_set() {  # mode: write SETUP_MODE into .env (in place, so its 600 permissions stay)
  [ "$(mode_get)" = "$1" ] && return 0
  if [ "$DRY" = 1 ]; then echo "(dry run) would set SETUP_MODE=$1 in $ENVF" >&2; return 0; fi
  ( umask 077; { grep -v '^SETUP_MODE=' "$ENVF" 2>/dev/null || true; echo "SETUP_MODE=$1"; } > "$ENVF.tmp" )
  cat "$ENVF.tmp" > "$ENVF"; rm -f "$ENVF.tmp"
  echo "remembered SETUP_MODE=$1 in $(basename "$ENVF")" >&2
}

interactive() {
  case "${SETUP_INTERACTIVE:-}" in 1) return 0 ;; 0) return 1 ;; esac
  [ -t 0 ]
}

app_only() {  # env
  write_status app-only "$1" "app-only mode"
  if linux; then
    echo "App-only mode: the native MLX worker is macOS-only; on Linux start the CUDA worker with:" >&2
    echo "  docker compose -f worker/cuda/docker-compose.yaml up -d" >&2
    echo "  then register it in System → Workers if needed." >&2
  else
    echo "App-only mode: no local worker is started. Add a remote worker (e.g. the laptop) in System → Workers." >&2
    echo "  (switch later with: make setup-worker && make up)" >&2
  fi
  echo app-only
}

steps() {
  if linux; then
    echo "The native MLX worker is macOS-only; on Linux the worker runs in Docker (CUDA)."
    echo "  1. Start the CUDA worker: docker compose -f worker/cuda/docker-compose.yaml up -d"
    echo "  2. Register it in System → Workers (or keep running the app only)."
    echo "  Or run the app without a local worker: make up MODE=app-only"
    return
  fi
  echo "The transcription worker is not set up on this Mac."
  echo "  1. Install Python 3.10+ if needed (python.org installer or brew install python; macOS's python3 is 3.9)."
  echo "  2. Run: make setup-worker   (one-time, ~2 min; installs mlx-whisper into $APP_ENV only)"
  echo "  3. Run: make up"
  echo "  Or run the app without a local worker: make up MODE=app-only"
}

# --- setup steps (make setup-worker runs them in a row; the host helper runs them one by one) ---
check_python() {  # env: OK if the env exists already or a Python 3.10+ can create it (prints what it found)
  env=$1
  if ! apple_silicon; then
    if linux; then
      echo "ERROR the MLX worker is macOS-only; on Linux use the CUDA worker instead."
      echo "      Start it with: docker compose -f worker/cuda/docker-compose.yaml up -d"
      write_status missing "$env" "MLX worker is macOS-only (Linux needs the CUDA worker)"; return 1
    fi
    echo "ERROR the MLX worker needs an Apple Silicon Mac (macOS, arm64)."
    write_status missing "$env" "not Apple Silicon"; return 1
  fi
  if [ "$env" = "$EXISTING" ] && [ "${REUSE_ENV:-}" = 1 ]; then
    if usable "$env"; then echo "using $env"; return 0; fi
    echo "ERROR $env has no working mlx_whisper"; return 1
  fi
  if [ -x "$env/bin/python" ]; then echo "env exists: $env"; return 0; fi
  py=$(find_python)
  if [ -z "$py" ]; then
    echo "ERROR Python 3.10+ is needed to create $env (mlx needs >= 3.10; macOS's python3 is 3.9)."
    echo "      Install it from python.org or with: brew install python"
    write_status missing "$env" "no Python 3.10+"; return 1
  fi
  echo "python: $py"
}

create_env() {  # env
  [ -x "$1/bin/python" ] && { echo "env exists: $1"; return 0; }
  py=$(find_python)
  [ -n "$py" ] || { echo "ERROR no Python 3.10+ found"; return 1; }
  run "$py" -m venv "$1"
}

install_env() {  # env: pip install into that env only, then check the imports
  env=$1
  if [ "$DRY" != 1 ] && usable "$env"; then
    echo "worker env already set up: $env"; write_status ready "$env" "ok"; mode_set full; return 0
  fi
  run "$env/bin/python" -m pip install --disable-pip-version-check $PKGS
  if [ "$DRY" = 1 ]; then write_status ready "$env" "dry run"; mode_set full; return 0; fi
  if usable "$env"; then write_status ready "$env" "ok"; mode_set full; echo "worker env ready: $env"
  else write_status missing "$env" "install finished but imports fail"; echo "ERROR imports still fail in $env"; return 1; fi
}

use_existing() {  # ~/whisper-env with a working mlx_whisper becomes the worker env
  if usable "$EXISTING"; then write_status ready "$EXISTING" "ok"; mode_set full; echo "worker env ready: $EXISTING"
  else echo "ERROR $EXISTING has no working mlx_whisper"; return 1; fi
}

# --- worker lifecycle (make worker-start / worker-stop; the host helper's start/stop) ---
worker_running() {
  [ -f "$PIDF" ] && kill -0 "$(cat "$PIDF")" 2>/dev/null
}

worker_start() {  # start the worker under worker/supervisor.sh (restarts it when it exits; pid = supervisor)
  if worker_running; then echo "worker already running (supervisor pid $(cat "$PIDF"))"; return 0; fi
  py="$(pick_env)/bin/python"
  mkdir -p "$RUN"
  (
    set -a; [ -f "$ENVF" ] && . "$ENVF"; set +a
    cd "$ROOT"
    SUPERVISOR_STOP="$RUN/worker.stop" nohup sh worker/supervisor.sh "$py" worker/worker.py >> "$LOGF" 2>&1 &
    echo $! > "$PIDF"
    port=${WORKER_PORT:-9001}
    printf "starting worker (first start imports mlx, up to ~60 s)"
    i=0
    while [ "$i" -lt "${WORKER_START_TRIES:-90}" ]; do
      i=$((i + 1))
      kill -0 "$(cat "$PIDF")" 2>/dev/null || { echo; echo "worker failed to start, see $LOGF"; tail -5 "$LOGF"; exit 1; }
      curl -fs -m 2 -H "X-Worker-Token: ${WORKER_TOKEN:-}" "http://127.0.0.1:$port/health" >/dev/null && {
        echo; echo "worker started (supervisor pid $(cat "$PIDF"), log $LOGF)"; exit 0; }
      printf .; sleep 1
    done
    echo; echo "ERROR worker did not answer /health after ${WORKER_START_TRIES:-90} s, see $LOGF"; exit 1
  )
}

worker_stop() {
  mkdir -p "$RUN"
  touch "$RUN/worker.stop"
  if worker_running; then
    pid=$(cat "$PIDF")
    pkill -TERM -P "$pid" 2>/dev/null || true
    kill "$pid" 2>/dev/null || true
    i=0
    while [ "$i" -lt 20 ] && kill -0 "$pid" 2>/dev/null; do i=$((i + 1)); sleep 0.5; done
    echo "worker stopped"
  fi
  rm -f "$PIDF"
}

gpu_start() {  # start the CUDA worker, building whatever is missing first (one click); never touches other projects
  compose="$ROOT/worker/cuda/docker-compose.yaml"
  ctx="$ROOT/worker/cuda"
  base="whisper-asr:cuda"
  app="whisper-asr-api:local"
  if [ ! -f "$compose" ]; then
    echo "ERROR $compose not found"; return 1
  fi
  if ! command -v docker >/dev/null 2>&1; then
    echo "ERROR docker is not installed (needed for the CUDA worker)"; return 1
  fi
  # #50 S0: the compose file lives in worker/cuda, so compose reads that folder's .env (there is none), not the
  # repo one. Pass the three values the worker needs from $ENVF explicitly, so a restart keeps the same token and
  # the same publish address: an empty WORKER_TOKEN would bring the worker up unauthenticated, and a lost
  # WORKER_HOST_BIND would publish the port on every interface again. A value already in the environment wins.
  token=$(sed -n 's/^WORKER_TOKEN=//p' "$ENVF" 2>/dev/null | tail -n 1 | tr -d '"')
  bind=$(sed -n 's/^WHISPER_BIND=//p' "$ENVF" 2>/dev/null | tail -n 1 | tr -d '"')
  host_bind=$(sed -n 's/^WORKER_HOST_BIND=//p' "$ENVF" 2>/dev/null | tail -n 1 | tr -d '"')
  [ -n "${WORKER_TOKEN:-}" ] || WORKER_TOKEN="$token"
  [ -n "${WHISPER_BIND:-}" ] || WHISPER_BIND="$bind"
  [ -n "${WORKER_HOST_BIND:-}" ] || WORKER_HOST_BIND="$host_bind"
  export WORKER_TOKEN WHISPER_BIND WORKER_HOST_BIND
  echo "CUDA worker cache: MODELS_DIR=${MODELS_DIR:-./models} DATA_DIR=${DATA_DIR:-./data} (relative to worker/cuda)"
  if [ "$DRY" = 1 ]; then
    echo "+ docker image inspect $base || docker build -t $base -f $ctx/Dockerfile.base $ctx  (base built once)"
    echo "+ docker image inspect $app || docker compose -f $compose build whisper-asr-api  (app built when missing)"
    echo "+ docker compose -f $compose up -d${GPU_RECREATE:+ --force-recreate}"
    echo "+ docker compose -f $compose ps"
    return 0
  fi
  if ! docker compose version >/dev/null 2>&1; then
    echo "ERROR docker compose is not available (needed for the CUDA worker)"; return 1
  fi
  # 1. Dockerfile.api does `FROM whisper-asr:cuda`, so that image must exist before compose can build anything.
  if docker image inspect "$base" >/dev/null 2>&1; then
    echo "CUDA base image present: $base"
  else
    echo "building the CUDA base image (one time): $base"
    if ! docker build -t "$base" -f "$ctx/Dockerfile.base" "$ctx"; then
      echo "ERROR could not build the CUDA base image $base (see the build output above)"; return 1
    fi
  fi
  # 2. The app image is incremental: only build it when it is missing, so a second click stays fast.
  if docker image inspect "$app" >/dev/null 2>&1; then
    echo "CUDA worker app image present: $app (skipping the build)"
  else
    echo "building the CUDA worker app image: $app"
    if ! docker compose -f "$compose" build whisper-asr-api; then
      echo "ERROR could not build the CUDA worker app image $app (see the build output above)"; return 1
    fi
  fi
  # 3. Start (or leave running) only this project's container.
  # A restart passes GPU_RECREATE=1: a forced recreate re-reads .env (token, binds) and the bind-mounted code,
  # which a plain `docker restart` would not.
  if ! docker compose -f "$compose" up -d ${GPU_RECREATE:+--force-recreate}; then
    echo "ERROR docker compose up -d failed for $compose"; return 1
  fi
  docker compose -f "$compose" ps || true
}

gpu_stop() {  # A76: stop the CUDA worker's container only. Never `down` (the container stays), never `-v`, never
              # another project: the compose file is worker/cuda's own.
  compose="$ROOT/worker/cuda/docker-compose.yaml"
  if [ ! -f "$compose" ]; then
    echo "ERROR $compose not found"; return 1
  fi
  if [ "$DRY" = 1 ]; then
    echo "+ docker compose -f $compose stop"
    return 0
  fi
  if ! command -v docker >/dev/null 2>&1 || ! docker compose version >/dev/null 2>&1; then
    echo "ERROR docker compose is not available (needed for the CUDA worker)"; return 1
  fi
  if ! docker compose -f "$compose" stop; then
    echo "ERROR docker compose stop failed for $compose"; return 1
  fi
  echo "CUDA worker stopped"
}

gpu_restart() {  # A76: stop, then start with a forced recreate
  gpu_stop || return 1
  GPU_RECREATE=1 gpu_start
}

info() {  # key=value lines for the host helper's detect
  env=$(pick_env)
  echo "env=$env"
  echo "app_env=$APP_ENV"
  if [ -d "$APP_ENV" ]; then echo "app_env_exists=1"; else echo "app_env_exists=0"; fi
  if usable "$APP_ENV"; then echo "app_env_ok=1"; else echo "app_env_ok=0"; fi
  echo "existing_env=$EXISTING"
  if [ -x "$EXISTING/bin/python" ]; then echo "existing_found=1"; else echo "existing_found=0"; fi
  if usable "$EXISTING"; then echo "existing_ok=1"; else echo "existing_ok=0"; fi
  echo "mode=$(mode_get)"
  if worker_running; then echo "worker_running=1"; else echo "worker_running=0"; fi
  if apple_silicon; then echo "apple_silicon=1"; else echo "apple_silicon=0"; fi
}

setup_parakeet() {  # install the add-on into $PARAKEET_DIR with the worker env's python (never into the env)
  env=$(pick_env)
  if ! apple_silicon; then echo "ERROR the Parakeet add-on is for the native MLX worker (Apple Silicon Mac)" >&2; return 1; fi
  if [ "$DRY" != 1 ] && ! usable "$env"; then
    echo "ERROR no usable worker env ($env); run make setup-worker first" >&2; return 1
  fi
  [ -f "$PARAKEET_REQ" ] || { echo "ERROR missing $PARAKEET_REQ" >&2; return 1; }
  echo "installing the Parakeet add-on into $PARAKEET_DIR (the worker env is not modified)"
  # A repair path: a half-installed or older overlay is removed first (only this folder), then reinstalled.
  case "$PARAKEET_DIR" in ""|/) echo "ERROR refusing to remove '$PARAKEET_DIR'" >&2; return 1 ;; esac
  [ ! -d "$PARAKEET_DIR" ] || run rm -rf "$PARAKEET_DIR"
  run "$env/bin/python" -m pip install --disable-pip-version-check --no-deps --only-binary=:all: --upgrade \
    --require-hashes --target "$PARAKEET_DIR" -r "$PARAKEET_REQ"
  echo "Parakeet add-on ready: $PARAKEET_DIR. The worker lists the model once its weights are on disk"
  echo "  (~/.lmstudio/models/mlx-community/parakeet-tdt-0.6b-v2); restart the worker to pick it up."
}

cmd="${1:-check}"
case "$cmd" in
  python)
    echo "$(pick_env)/bin/python" ;;
  check)
    env=$(pick_env)
    if usable "$env"; then write_status ready "$env" "ok"; echo "worker env ready: $env"
    else write_status missing "$env" "no usable Python env with mlx-whisper"; steps; exit 1; fi ;;
  up)
    want="${MODE:-}"
    case "$want" in ""|full|app-only) ;; *) echo "ERROR MODE must be full or app-only" >&2; exit 2 ;; esac
    saved=$(mode_get); mode="${want:-$saved}"; env=$(pick_env)
    if ! apple_silicon && linux; then
      mode_set app-only
      app_only "$env"
      exit 0
    fi
    if [ "$mode" = app-only ]; then mode_set app-only; app_only "$env"; exit 0; fi
    if usable "$env"; then
      mode_set full; write_status ready "$env" "ok"; echo "worker env ready: $env" >&2; echo start; exit 0
    fi
    if [ -z "$mode" ]; then
      if ! interactive; then
        write_status missing "$env" "no usable Python env with mlx-whisper"; steps >&2; echo none; exit 0
      fi
      { echo "No local worker environment was found. How do you want to run Whisper ASR?"
        echo "  [1] App + local GPU worker (this Mac, Apple Silicon)"
        echo "  [2] App only (use a remote worker, e.g. the laptop, added in System → Workers)"
        printf "Choose 1 or 2 [1]: "; } >&2
      read -r ans || ans=""
      case "$ans" in 2) mode_set app-only; app_only "$env"; exit 0 ;; ""|1) mode=full ;;
        *) echo "ERROR please answer 1 or 2" >&2; exit 2 ;; esac
    fi
    mode_set full
    if interactive; then
      printf "Run make setup-worker now (installs mlx-whisper into %s only)? [Y/n]: " "$env" >&2
      read -r yn || yn=""
      case "$yn" in ""|y|Y|yes|YES)
        if sh "$0" setup >&2; then echo start; else echo none; fi; exit 0 ;; esac
    fi
    write_status missing "$env" "no usable Python env with mlx-whisper"; steps >&2; echo none ;;
  setup)
    env=$(pick_env)
    check_python "$env" >/dev/null 2>&1 || { check_python "$env"; exit 1; }
    if [ "$env" = "$EXISTING" ] && [ "${REUSE_ENV:-}" = 1 ]; then use_existing; exit $?; fi
    if [ "$DRY" != 1 ] && usable "$env"; then install_env "$env"; exit $?; fi
    if [ ! -x "$env/bin/python" ]; then create_env "$env"; fi
    install_env "$env" ;;
  check-python)
    check_python "$(pick_env)" ;;
  create-env)
    create_env "$(pick_env)" ;;
  install)
    install_env "$(pick_env)" ;;
  use-existing)
    use_existing ;;
  mode-set)
    case "${2:-}" in full|app-only) mode_set "$2" ;; *) echo "usage: $0 mode-set full|app-only"; exit 2 ;; esac ;;
  info)
    info ;;
  worker-start)
    worker_start ;;
  worker-stop)
    worker_stop ;;
  gpu-start)
    gpu_start ;;
  gpu-stop)
    gpu_stop ;;
  gpu-restart)
    gpu_restart ;;
  setup-parakeet)
    setup_parakeet ;;
  uninstall-parakeet)
    if [ -d "$PARAKEET_DIR" ]; then run rm -rf "$PARAKEET_DIR"; echo "removed $PARAKEET_DIR"
    else echo "nothing to remove ($PARAKEET_DIR does not exist)"; fi ;;
  uninstall)
    if [ -d "$APP_ENV" ]; then run rm -rf "$APP_ENV"; echo "removed $APP_ENV"
    else echo "nothing to remove ($APP_ENV does not exist)"; fi
    if [ -x "$EXISTING/bin/python" ]; then
      echo "kept $EXISTING (not created by setup-worker)"
    else
      write_status missing "$APP_ENV" "uninstalled"
    fi ;;
  *)
    echo "usage: $0 setup|uninstall|setup-parakeet|uninstall-parakeet|check|python|up|worker-start|worker-stop|gpu-start|gpu-stop|gpu-restart|check-python|create-env|install|use-existing|mode-set|info"
    exit 2 ;;
esac
