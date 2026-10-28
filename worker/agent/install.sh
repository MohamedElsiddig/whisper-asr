#!/bin/sh
# Whisper ASR — remote worker agent (#50 S1; design 50a/50b/50c/50g/50i, approved 2026-10-26).
#
# The app prints one command; this script is what that command runs on the OTHER machine. It never accepts a
# connection from the app: it calls back with a one-time code, gets a worker token issued by the app, installs
# and starts the worker, checks it locally, then tells the app where it is.
#
#   curl -fsSL http://<app>:8010/api/worker/install.sh | sh -s -- --code KITE-7M42 --app http://<app>:8010
#
# Flags:
#   --code CODE        the one-time code the app printed (single use, 30 minutes)
#   --app URL          the app's own URL (the address the app printed in the command)
#   --repo DIR         the checkout to install from (default: $PWD, then WHISPER_REPO, then ~/.whisper-asr)
#   --port N           host port for the worker (default 9000)
#   --image IMAGE      run a *published* worker image instead of the local one (`--image ghcr.io/you/
#                      whisper-asr-api:1.0`; env WORKER_IMAGE). It is written to the worker's `.env` as
#                      WORKER_IMAGE, pulled, and the container is started with --no-build. Required on a machine
#                      that has no `whisper-asr-api:local` and no `whisper-asr:cuda` to build it from.
#   --cuda-archs ARCHS the GPU compute capability to compile the built-in text model's kernels for
#                      (`89` Ada / RTX 40-series, `86` Ampere, `90` Hopper, `89;86` for two cards). When
#                      omitted it is read from the card itself, because the published image
#                      carries sm_89 kernels only — a non-Ada machine that builds its own image gets kernels
#                      that fit. It is written to the worker's `.env` as CUDA_ARCHS so a later rebuild here
#                      keeps the right one.
#   --allow-packages   let this script install its own missing system packages; without it the exact
#                      commands are printed and nothing outside the worker's folder is touched (50b)
#   --uninstall        stop and remove what this script created; models, data and transcripts are kept
#   --purge            with --uninstall: also delete the worker's model cache / job data / Python environment
#   --dry-run          print the commands instead of running them (it still pairs; it writes and starts nothing)
#   -h | --help
#
# What it does, in the app's six steps: checks the machine (Docker, compose plugin, NVIDIA driver >= 525, the
# container toolkit, disk, port on Linux; Python >= 3.9, disk, port on macOS), writes the issued token into the
# worker's config (mode 600), starts the worker, waits for it to answer /health with that token, asks it to
# download its model, probes it once more and reports `ready` with the address the app should use. Every phase
# and its last log lines go to POST <app>/api/worker/pair so the console shows live progress.
#
# Two rules about other people's workers (C1/W1, review 2026-10-28):
#   * It never adopts a worker's identity. The worker container/compose project is `whisper-asr-api` on port 9000;
#     on any other port the `.env` it writes names them `whisper-asr-api-<port>` / `whisper-asr-<port>`. If a
#     container with the default name already runs on a *different* port, the run stops and says so — it will
#     never recreate (and take the port from) the worker that is already there.
#   * It never truncates a `worker/cuda/.env` it did not write: an existing one is kept as `.env.bak` first.
#
# Honest limits, stated here because the console says them too:
#   * Plain HTTP on the LAN: the code and the worker token travel unencrypted. Nothing leaves your network.
#   * The local image `whisper-asr-api:local` is built from `whisper-asr:cuda`, which is not distributed, so a
#     fresh machine cannot build it. Pass `--image <published worker image>` there; without it the run only
#     works where one of the two local images already exists, and says so instead of failing halfway.
#   * Docker itself is never installed here (it is a daemon, not a package to slip in): the command is printed
#     and the run stops.
#   * macOS runs the native MLX worker on the CPU when there is no NVIDIA GPU: about 1x realtime, not
#     accelerator speed. This script does not pretend otherwise.
#   * The issued token is passed to curl as one header argument (`X-Worker-Token: …`), so `ps` on this machine can
#     see it for the length of that request. It is that machine's own token (never the app's WORKER_TOKEN), the
#     app never logs it, and `curl -K -` is the drop-in fix if a shared box makes that matter.
#
# Test hooks (used by worker/test_agent_install.sh; no user needs them):
#   AGENT_DRY_RUN=1                same as --dry-run
#   AGENT_UNAME_S / AGENT_UNAME_M  override `uname -s` / `uname -m`
#   AGENT_DF                       the `df` to ask for free space (a stub)
#   AGENT_PKG_CMD                  run this instead of the real package command (a recorder stub)
#   AGENT_ADVERTISE_URL            the URL reported to the app (default: this machine's LAN address)
#   AGENT_HEALTH_TRIES, AGENT_DOWNLOAD_TRIES, AGENT_SLEEP   polling budget / sleep (a fast test)
set -eu
LC_ALL=C   # this script only (parsing `docker info` / `df` / JSON; the worker keeps its own locale)

DEFAULT_PORT=9000
DEFAULT_WORKER_NAME=whisper-asr-api     # container_name / compose project of the worker in worker/cuda
MIN_DRIVER=525
MIN_DISK_MB=6144           # ~6 GB free: the worker image plus a model
HEALTH_TRIES=${AGENT_HEALTH_TRIES:-120}
DOWNLOAD_TRIES=${AGENT_DOWNLOAD_TRIES:-900}
SLEEP_SEC=${AGENT_SLEEP:-1}
PAIR_MAX_TIME=25           # seconds for one callback; `ready` gets 60 (the app verifies the worker first, W2)
UNINSTALL=0
PURGE=0
ALLOW_PACKAGES=0
DRY=${AGENT_DRY_RUN:-0}
CODE=""
APP=""
REPO=""
REPO_ARG=""
PORT="$DEFAULT_PORT"
DEFAULT_PUBLISHED_IMAGE=mohamedelsiddig/whisper-asr-cuda-worker:latest
IMAGE=${WORKER_IMAGE:-}    # #50 S3: a *published* worker image (empty = the local whisper-asr-api:local)
CUDA_ARCHS=""              # #50 S5: --cuda-archs only (never the ambient env, which a CUDA shell exports)
ARCHS=""                   # resolved value (this card's capability, or the 89 default)
IMAGE_REF_MAX=255          # a registry reference is far shorter; refuse a pasted blob before it reaches the .env
WORKER_NAME_TAKEN=0        # 1 when an existing worker container/identity already publishes $PORT (update in place)

usage() {
  # Written out here, not read back from `$0`: under `curl … | sh` the script's own path is not a file.
  cat <<'EOF'
Whisper ASR — remote worker agent (#50 S1)

Runs on the OTHER machine; the app prints the one-line command that starts it:

  curl -fsSL http://<app>:8010/api/worker/install.sh | sh -s -- --code KITE-7M42 --app http://<app>:8010

On a machine that has no whisper-asr-api:local (it cannot be built without whisper-asr:cuda), add the
published image — there is nothing to build there:

  curl -fsSL http://<app>:8010/api/worker/install.sh | sh -s -- --code KITE-7M42 --app http://<app>:8010 \
    --image ghcr.io/you/whisper-asr-api:1.0

Flags:
  --code CODE        the one-time code the app printed (single use, 30 minutes)
  --app URL          the app's own URL (the address the app printed in the command)
  --port N           host port for the worker (default 9000). Any other port also gets its own container and
                     compose project (whisper-asr-api-<port> / whisper-asr-<port>), so a worker already running
                     at :9000 is never adopted or replaced.
  --image IMAGE      run a published worker image instead of the local one, e.g.
                       --image ghcr.io/you/whisper-asr-api:1.0
                     It is written into the worker's .env (WORKER_IMAGE), pulled, and started with --no-build.
  --cuda-archs ARCHS build the built-in text model's kernels for this GPU: 89 (Ada, the default and the
                     published image), 86 (Ampere), 90 (Hopper), 89;86 (two cards). Read from the card when
                     omitted — the environment is deliberately not consulted.
                     A machine that has neither whisper-asr-api:local nor whisper-asr:cuda needs this: it
                     cannot build the local image. Also read from WORKER_IMAGE.
  --repo DIR         the checkout to install from (default: $PWD, WHISPER_REPO, then ~/.whisper-asr)
  --allow-packages   install this script's own missing system packages (off by default: the exact commands are
                     printed and nothing outside the worker's folder is touched)
  --uninstall        stop and remove what this script created; models, data and transcripts are kept
  --purge            with --uninstall: also delete the worker's model cache / job data / Python environment
  --dry-run          print the commands instead of running them (it still pairs; it writes and starts nothing)
  -h | --help

Every phase and the last log lines go to the app, so its window shows live progress.
EOF
}

# --- output ---------------------------------------------------------------------------------------------------
# One failure = ONE sentence (what happened + what to do). It is also reported to the app as the `failed` phase,
# so the console shows the same sentence instead of a timeout.
say() { printf '%s\n' "$*"; }
err() { printf 'ERROR %s\n' "$*" >&2; }
die() { err "$*"; exit 1; }          # no report: the pairing call itself failed
fail() {                             # report the failure (best effort), then exit non-zero
  f_msg=$1
  if [ "$STARTED" = 1 ] && [ "$REPORTING" = 0 ]; then
    REPORTING=1
    REPORT_URL=""
    REPORT_PCT=""
    build_body failed "$f_msg"
    post_pair >/dev/null 2>&1 || true
  fi
  die "$f_msg"
}
step() { say ""; say "== $*"; }

STARTED=0
REPORTING=0
TMPD=$(mktemp -d "${TMPDIR:-/tmp}/whisper-agent.XXXXXX")
RESP="$TMPD/pair.json"
RESPH="$TMPD/health.json"
ERRF="$TMPD/curl.err"
trap 'rm -rf "$TMPD"' EXIT INT TERM

esc() {  # one JSON string body: backslashes and quotes escaped, control characters dropped
  printf '%s' "$1" | sed -e 's/\\/\\\\/g' -e 's/"/\\"/g' | tr -d '\000-\037'
}

json_str() {  # key file: the first `"key": "value"` string in a JSON file (or "")
  sed -n 's/.*"'"$1"'"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$2" 2>/dev/null | head -n 1
}

# --- arguments ------------------------------------------------------------------------------------------------
while [ $# -gt 0 ]; do
  case "$1" in
    --code) [ $# -ge 2 ] || die "--code needs a value"; CODE=$2; shift 2 ;;
    --app) [ $# -ge 2 ] || die "--app needs a value"; APP=$2; shift 2 ;;
    --repo) [ $# -ge 2 ] || die "--repo needs a value"; REPO_ARG=$2; shift 2 ;;
    --port) [ $# -ge 2 ] || die "--port needs a value"; PORT=$2; shift 2 ;;
    --image) [ $# -ge 2 ] || die "--image needs a value"; IMAGE=$2; shift 2 ;;
    --cuda-archs) [ $# -ge 2 ] || die "--cuda-archs needs a value"; CUDA_ARCHS=$2; shift 2 ;;
    --allow-packages) ALLOW_PACKAGES=1; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    --purge) PURGE=1; shift ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown argument: $1 (try --help)" ;;
  esac
done
case "$PORT" in ''|*[!0-9]*) die "--port must be a number, not '$PORT'" ;; esac
# #50 S3: --image lands in the worker's `.env` (one KEY=value line) and on a compose command line, so it is
# validated here: registry/name/tag characters only, no quoting, no newline, no shell metacharacter. A bad value
# is echoed back with anything but those characters removed.
case "$IMAGE" in
  "") ;;
  *[!A-Za-z0-9._:/@-]*) bad_image=$(printf '%s' "$IMAGE" | tr -cd 'A-Za-z0-9._:/@-')
    die "--image must be an image reference like ghcr.io/you/whisper-asr-api:1.0, not '$bad_image'" ;;
  *[A-Za-z0-9]*) ;;
  *) die "--image needs a registry/repository name, not '$IMAGE'" ;;
esac
if [ "${#IMAGE}" -gt "$IMAGE_REF_MAX" ]; then
  die "--image is longer than $IMAGE_REF_MAX characters — that is not an image reference"
fi
case "$APP" in
  "") [ "$UNINSTALL" = 1 ] || die "--app is required (the address the app printed in the command)" ;;
  http://*|https://*) APP=${APP%/} ;;
  *) die "--app must be an http(s) URL, not '$APP'" ;;
esac

# --- the machine ----------------------------------------------------------------------------------------------
OS=${AGENT_UNAME_S:-$(uname -s 2>/dev/null || echo unknown)}
ARCH=${AGENT_UNAME_M:-$(uname -m 2>/dev/null || echo unknown)}
M_HOST=$( (hostname 2>/dev/null || uname -n 2>/dev/null || echo unknown) | head -n 1 | tr -cd 'A-Za-z0-9._-')
M_GPU=""
M_DOCKER=""
M_PY=""
MACHINE_JSON=""
LOGBUF=""
REPORT_URL=""
REPORT_PCT=""
PAIR_HTTP=""
PAIR_MSG=""
token=""
resume_token=""

has() { command -v "$1" >/dev/null 2>&1; }

detect_machine() {
  if has docker; then M_DOCKER=$(docker --version 2>/dev/null | head -n 1 || true); fi
  if has python3; then M_PY=$(python3 -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null || true); fi
  if has nvidia-smi; then
    M_GPU=$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -n 1 || true)
  fi
  MACHINE_JSON=$(printf '{"hostname":"%s","os":"%s","arch":"%s","gpu":"%s","docker":"%s","python":"%s"}' \
    "$(esc "$M_HOST")" "$(esc "$OS")" "$(esc "$ARCH")" "$(esc "$M_GPU")" "$(esc "$M_DOCKER")" "$(esc "$M_PY")")
}

# #50 S5: the kernels a machine needs. `nvidia-smi --query-gpu=compute_cap` says "8.9" (Ada), "8.6" (Ampere),
# "9.0" (Hopper); the CUDA build wants "89"/"86"/"90". Several cards -> "89;86". Empty when the driver cannot
# answer (or `compute_cap` is too old), and the caller then keeps the Ada default.
#
# C1: the builder stage is `nvidia/cuda:12.4.0-devel`, which cannot compile every architecture — `sm_100`
# (Blackwell) would make `pip wheel` fail and turn a working Whisper-only install into a dead one. Only the
# list below is ever passed to the build; anything else is reported and the Ada default is kept.
CUDA_ARCHS_BUILDABLE="60 61 62 70 72 75 80 86 87 89 90"
CUDA_ARCHS_DETECTED=""     # set by detect_cuda_archs (never through `$( )`: that would be a subshell)
CUDA_ARCHS_REFUSED=""      # capabilities this stage cannot build, for the note the caller prints

detect_cuda_archs() {
  caps=$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>/dev/null | tr -d ' \r' || true)
  out=""
  CUDA_ARCHS_REFUSED=""
  for c in $caps; do
    case "$c" in
      [0-9]*.[0-9]*) d=$(printf '%s' "$c" | tr -d '.') ;;
      *) continue ;;
    esac
    case "$d" in ''|*[!0-9]*) continue ;; esac
    case ";$out;" in
      *";$d;"*) continue ;;
    esac
    case " $CUDA_ARCHS_BUILDABLE " in
      *" $d "*) if [ -z "$out" ]; then out="$d"; else out="$out;$d"; fi ;;
      *) CUDA_ARCHS_REFUSED="${CUDA_ARCHS_REFUSED:+$CUDA_ARCHS_REFUSED }$d" ;;
    esac
  done
  CUDA_ARCHS_DETECTED=$out
}

cuda_archs_list() {  # "89;86" -> "sm_89, sm_86" (what a sentence can say)
  printf '%s' "$1" | sed 's/;/ sm_/g; s/^/sm_/'
}

resolve_cuda_archs() {  # --cuda-archs > this card's capability > 89; also the sentence the console shows
  if [ -n "$CUDA_ARCHS" ]; then
    if ! printf '%s' "$CUDA_ARCHS" | grep -Eq '^[0-9]+(;[0-9]+)*$'; then
      die "--cuda-archs takes digits and semicolons only, like 89 or 89;86 (got '$CUDA_ARCHS')"
    fi
    for one in $(printf '%s' "$CUDA_ARCHS" | tr ';' ' '); do
      case " $CUDA_ARCHS_BUILDABLE " in
        *" $one "*) ;;
        *) die "--cuda-archs $one cannot be built by this image's CUDA 12.4 stage; use one of: $CUDA_ARCHS_BUILDABLE" ;;
      esac
    done
    ARCHS=$CUDA_ARCHS
    note "CUDA arch: $ARCHS (from --cuda-archs)"
    return 0
  fi
  detect_cuda_archs
  detected=$CUDA_ARCHS_DETECTED
  if [ -n "$detected" ]; then
    ARCHS=$detected
    note "CUDA arch: $ARCHS (this card's compute capability)"
    if [ -n "$CUDA_ARCHS_REFUSED" ]; then
      note "This machine also has sm_$CUDA_ARCHS_REFUSED, which the CUDA 12.4 build stage cannot compile for — the image is built for $(cuda_archs_list "$ARCHS") only."
    fi
    return 0
  fi
  ARCHS=89
  if [ -n "$CUDA_ARCHS_REFUSED" ]; then
    note "CUDA arch: 89 (this card is sm_$CUDA_ARCHS_REFUSED, which the CUDA 12.4 build stage cannot compile for — the built-in clean-up cannot load on it; transcription still works. Bumping the builder image in worker/cuda/Dockerfile.api to CUDA 12.8 is what would add support.)"
  else
    note "CUDA arch: 89 (the card's compute capability could not be read; that is the Ada / RTX 40-series default) — pass --cuda-archs if this GPU is another one"
  fi
}

# --- the callback ---------------------------------------------------------------------------------------------
build_body() {  # phase detail -> $body (the code travels only until the app has issued a token)
  body="{\"phase\":\"$1\",\"detail\":\"$(esc "${2:-}")\""
  if [ -n "$REPORT_URL" ]; then body="$body,\"url\":\"$(esc "$REPORT_URL")\""; fi
  if [ -n "$REPORT_PCT" ]; then body="$body,\"pct\":$REPORT_PCT"; fi
  if [ -n "$LOGBUF" ]; then body="$body,\"log\":\"$LOGBUF\""; fi
  if [ -n "$MACHINE_JSON" ]; then body="$body,\"machine\":$MACHINE_JSON"; fi
  if [ -z "$token" ]; then body="$body,\"code\":\"$(esc "$CODE")\""; fi
  body="$body}"
}

post_pair() {  # $body -> $PAIR_HTTP / $PAIR_MSG; never prints the code or the token
  set -- -sS --max-time "$PAIR_MAX_TIME" -o "$RESP" -w '%{http_code}' -H 'Content-Type: application/json'
  if [ -n "$token" ]; then set -- "$@" -H "X-Worker-Token: $token"; fi
  set -- "$@" --data "$body"
  PAIR_HTTP=$(curl "$@" "$APP/api/worker/pair" 2>"$ERRF") || PAIR_HTTP=000
  PAIR_MSG=$(json_str error "$RESP")
}

app_msg() {  # the app's own message wins over our default sentence
  if [ -n "$PAIR_MSG" ]; then printf '%s' "$PAIR_MSG"; else printf '%s' "$1"; fi
}

pair_ok() {  # handle the status of the last post; dies with one sentence when it was not accepted
  case "$PAIR_HTTP" in
    200) return 0 ;;
    401) die "$(app_msg "That pairing code isn't valid any more — print a new command in the app.")" ;;
    409) die "$(app_msg "This setup can't continue — print a new command in the app.")" ;;
    429) die "This app is refusing pairing attempts from this machine for a minute — wait, then run the command again." ;;
    000) die "Can't reach this app at $APP — is it running, and is this machine on the same network?" ;;
    *) die "The app at $APP answered HTTP $PAIR_HTTP for the pairing call." ;;
  esac
}

report() {  # phase [detail] — a state change the console must show
  build_body "$1" "${2:-}"
  post_pair
  if [ "$PAIR_HTTP" = 409 ] && [ -z "$token" ] && [ -n "$resume_token" ] \
      && printf '%s' "$PAIR_MSG" | grep -qi 'already been used'; then
    # A re-run on a machine that is already paired: keep the token it was given (the code was consumed before).
    token=$resume_token
    say "This machine was paired with this app before — keeping the worker token it already has."
    build_body "$1" "${2:-}"
    post_pair
  fi
  pair_ok
  if [ -z "$token" ]; then
    token=$(json_str token "$RESP")
    [ -n "$token" ] || die "The app answered without issuing a worker token — print a new command in the app."
  fi
  STARTED=1
  LOGBUF=""
  REPORT_URL=""
  REPORT_PCT=""
}

tick() {  # phase [detail] — progress only: a network blip must not kill a long download, a cancel must
  build_body "$1" "${2:-}"
  post_pair
  case "$PAIR_HTTP" in
    200|000) ;;
    *) pair_ok ;;
  esac
  LOGBUF=""
  REPORT_URL=""
  REPORT_PCT=""
}

note() {  # one line: printed here and sent with the next report (the console's log tail)
  n_line=$(esc "$*")
  if [ -n "$LOGBUF" ]; then LOGBUF="$LOGBUF"'\n'"$n_line"; else LOGBUF="$n_line"; fi
  say "$*"
}

# --- shared helpers -------------------------------------------------------------------------------------------
free_mb() {  # path the worker will write to
  df_cmd=${AGENT_DF:-df}
  "$df_cmd" -Pk "$1" 2>/dev/null | awk 'NR==2 {print int($4 / 1024)}' || true
}

require_disk() {  # path
  mb=$(free_mb "$1")
  case "$mb" in ''|*[!0-9]*) note "Could not measure the free disk space in $1 — continuing"; return 0 ;; esac
  if [ "$mb" -lt "$MIN_DISK_MB" ]; then
    fail "That machine has $((mb / 1024)) GB free where the worker has to live; it needs about $((MIN_DISK_MB / 1024)) GB — free some space, then run the command again."
  fi
  note "Free disk: $((mb / 1024)) GB"
}

port_busy() {  # port: does something already answer on loopback there?
  p_code=$(curl -sS --max-time 2 -o /dev/null -w '%{http_code}' "http://127.0.0.1:$1/" 2>/dev/null) || p_code=000
  [ "$p_code" != 000 ]
}

require_port() {  # port
  if port_busy "$1"; then
    fail "Port $1 is already in use on that machine — stop what is using it, or run the command again with --port 9011."
  fi
  note "Port $1 is free"
}

detect_repo() {  # sets $REPO to a checkout that has the worker source; returns 1 when there is none
  for cand in "$REPO_ARG" "${WHISPER_REPO:-}" "$PWD" "$HOME/.whisper-asr"; do
    [ -n "$cand" ] || continue
    if [ -f "$cand/worker/cuda/docker-compose.yaml" ] || [ -f "$cand/worker/worker.py" ]; then
      REPO=$(cd "$cand" && pwd) || continue
      return 0
    fi
  done
  REPO=""
  return 1
}

identity_check() {  # C1: never adopt (or replace) the worker that already lives on this machine
  # Returns 0 when the default identity is free, or when the container that holds it already publishes THIS port
  # (then the run updates that worker in place — WORKER_NAME_TAKEN=1). Any other case stops with one sentence:
  # compose would otherwise recreate the existing container under a new port and take its own :9000 down.
  ps_file="$TMPD/ps.txt"
  docker ps -a --format '{{.Names}}|{{.Ports}}|{{.Label "com.docker.compose.project"}}' > "$ps_file" 2>/dev/null || true
  identity_name="${WORKER_NAME:-$DEFAULT_WORKER_NAME}"
  identity_project="${WORKER_PROJECT:-$DEFAULT_WORKER_NAME}"
  WORKER_NAME_TAKEN=0
  while IFS='|' read -r c_name c_ports c_project; do
    [ -n "$c_name" ] || continue
    if [ "$c_name" = "$identity_name" ] || { [ -n "$c_project" ] && [ "$c_project" = "$identity_project" ]; }; then
      case "$c_ports" in
        *":$PORT->"*) WORKER_NAME_TAKEN=1 ;;      # the worker already here, on the port we are asked for
        *)
          existing=$(printf '%s' "$c_ports" | sed -n 's/.*:\([0-9][0-9]*\)->[0-9][0-9]*\/tcp.*/\1/p' | head -n 1)
          fail "A worker container named $identity_name is already running on that machine (port ${existing:-unknown}) — starting this one on port $PORT would replace it: run the command again with --port ${existing:-$DEFAULT_PORT}, or stop that worker first."
          ;;
      esac
    fi
  done < "$ps_file"
}

run() {  # print, then run (unless --dry-run)
  say "+ $*"
  if [ "$DRY" = 1 ]; then return 0; fi
  "$@"
}

install_packages() {  # commands...: printed, or run only with --allow-packages (owner decision 50b)
  if [ "$ALLOW_PACKAGES" != 1 ]; then
    say "Not installing system packages. Add --allow-packages to let this script do it, or run:"
    for c in "$@"; do say "    $c"; done
    return 0
  fi
  for c in "$@"; do
    if [ "$DRY" = 1 ]; then say "+ $c"; continue; fi
    say "+ $c"
    if [ -n "${AGENT_PKG_CMD:-}" ]; then
      $AGENT_PKG_CMD "$c" || return 1
    else
      sh -c "$c" || return 1
    fi
  done
  return 0
}

# --- Linux / NVIDIA -------------------------------------------------------------------------------------------
check_linux() {
  if ! has docker; then
    say "The worker runs in Docker. Install it on that machine with:"
    say "    sudo apt-get update && sudo apt-get install -y docker.io docker-compose-plugin"
    fail "Docker isn't installed on that machine — install Docker (and its compose plugin), then run the command again."
  fi
  note "${M_DOCKER:-Docker present}"
  if ! docker info >/dev/null 2>&1; then
    fail "Docker is installed on that machine but isn't running — start it (sudo systemctl start docker), then run the command again."
  fi
  if ! docker compose version >/dev/null 2>&1; then
    install_packages "sudo apt-get install -y docker-compose-plugin"
    if ! docker compose version >/dev/null 2>&1; then
      fail "Docker is there, but the compose plugin isn't — install docker-compose-plugin (or Docker Desktop), then run the command again."
    fi
  fi
  note "Compose: $(docker compose version 2>/dev/null | head -n 1)"

  if ! has nvidia-smi; then
    fail "No NVIDIA driver on that machine — the CUDA worker needs the GPU visible: install the driver and reboot, then run the command again."
  fi
  drv=$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null | head -n 1 | tr -d ' ')
  drv_major=${drv%%.*}
  case "$drv_major" in
    ''|*[!0-9]*) note "Could not read the NVIDIA driver version — continuing" ;;
    *) if [ "$drv_major" -lt "$MIN_DRIVER" ]; then
         fail "That NVIDIA driver is too old ($drv) — the worker needs $MIN_DRIVER or newer: update the driver, then run the command again."
       fi
       note "NVIDIA driver $drv" ;;
  esac

  if ! docker info --format '{{json .Runtimes}}' 2>/dev/null | grep -qi nvidia; then
    install_packages "sudo apt-get install -y nvidia-container-toolkit && sudo nvidia-ctk runtime configure --runtime=docker && sudo systemctl restart docker"
    if ! docker info --format '{{json .Runtimes}}' 2>/dev/null | grep -qi nvidia; then
      fail "The NVIDIA container toolkit is missing — without nvidia-container-toolkit Docker can't see the GPU: install it, then run the command again."
    fi
  fi
  note "Docker can see the GPU (nvidia runtime)"

  if ! detect_repo; then
    fail "No worker checkout found here — this stage needs one: clone or copy the repository onto that machine, then run the command from it (or pass --repo DIR)."
  fi
  if [ ! -f "$REPO/worker/cuda/docker-compose.yaml" ]; then
    fail "That checkout has no worker/cuda/docker-compose.yaml, so the CUDA worker can't be started from it — run the command from a full checkout of this repository."
  fi
  # #50 S3: `--image` is only honoured by a compose file that reads WORKER_IMAGE. On an older checkout the pull
  # would succeed and the container would still start the local image — say it here instead.
  if [ -n "$IMAGE" ] && ! grep -q 'WORKER_IMAGE' "$REPO/worker/cuda/docker-compose.yaml" 2>/dev/null; then
    fail "That checkout's worker/cuda/docker-compose.yaml is too old for --image (it never reads WORKER_IMAGE) — update the checkout (git pull), then run the command again."
  fi
  note "Checkout: $REPO"
  # A machine with neither the local tag nor the base image cannot build it: use the published image.
  if [ -z "$IMAGE" ] && ! image_present whisper-asr-api:local && ! image_present whisper-asr:cuda; then
    IMAGE=$DEFAULT_PUBLISHED_IMAGE
    note "No local whisper-asr-api:local or whisper-asr:cuda here — using the published image $IMAGE"
  fi
  identity_check
  require_disk "$REPO/worker/cuda"
  if [ "$WORKER_NAME_TAKEN" = 1 ]; then
    note "The worker already running here publishes port $PORT — it will be updated in place"
  else
    require_port "$PORT"
  fi
}

# --- macOS / native MLX ---------------------------------------------------------------------------------------
check_mac() {
  py="${M_PY:-}"
  if [ -z "$py" ]; then
    install_packages "brew install python@3.11"
    fail "Python 3 isn't installed on that Mac — the worker needs Python 3.9 or newer: install it (brew install python@3.11), then run the command again."
  fi
  major=$(printf '%s' "$py" | cut -d. -f1)
  minor=$(printf '%s' "$py" | cut -d. -f2)
  if [ "$major" != 3 ] || [ -z "$minor" ] || [ "$minor" -lt 9 ]; then
    install_packages "brew install python@3.11"
    fail "That Mac has Python $py — the worker needs 3.9 or newer: install 3.11 with brew install python@3.11, then run the command again."
  fi
  note "Python $py"
  note "This Mac has no NVIDIA GPU: the worker runs on the CPU and is much slower (about 1x realtime)."
  if [ -n "$IMAGE" ]; then
    note "--image is ignored on this Mac: the native worker runs from the checkout, not from an image"
  fi
  if [ -n "$CUDA_ARCHS" ]; then
    note "--cuda-archs is ignored on this Mac: the native worker uses Metal, not CUDA"
  fi
  if ! detect_repo; then
    fail "No worker checkout found here — this stage needs one: clone or copy the repository onto that Mac, then run the command again (or pass --repo DIR)."
  fi
  note "Checkout: $REPO"
  require_disk "$REPO"
  require_port "$PORT"
}

# --- install / start ------------------------------------------------------------------------------------------
write_linux_env() {  # the compose env, next to the compose file (that is where compose reads it)
  env_file="$REPO/worker/cuda/.env"
  # C1: a non-default port gets its OWN container and compose project. Without this, `compose up -d` on :9011
  # would reuse the default `whisper-asr-api` name and recreate (and take over) the worker already at :9000.
  if [ "$PORT" = "$DEFAULT_PORT" ]; then
    env_name="$DEFAULT_WORKER_NAME"
    env_project="$DEFAULT_WORKER_NAME"
  else
    env_name="$DEFAULT_WORKER_NAME-$PORT"
    env_project="whisper-asr-$PORT"
  fi
  content="# Written by the app's worker agent (#50 S1) on $(date -u '+%Y-%m-%dT%H:%M:%SZ').
# Holds the worker token the app issued to this machine: keep it mode 600, never commit it.
WORKER_TOKEN=$token
WORKER_PORT=$PORT
WORKER_NAME=$env_name
WORKER_PROJECT=$env_project"
  if [ -n "$IMAGE" ]; then
    # #50 S3: read by worker/cuda/docker-compose.yaml as `image: ${WORKER_IMAGE:-whisper-asr-api:local}`.
    content="$content
WORKER_IMAGE=$IMAGE"
  fi
  content="$content
# 0.0.0.0: the app reaches this worker from another machine (the token, not the bind, protects the port).
WHISPER_BIND=0.0.0.0
WORKER_HOST_BIND=0.0.0.0"
  if [ -z "$IMAGE" ] && [ -n "$ARCHS" ]; then
    # #50 S5: compose's build arg (docker-compose.yaml), so a rebuild here keeps kernels that fit this card.
    content="$content
CUDA_ARCHS=$ARCHS"
  fi
  if [ -f "$env_file" ] && ! grep -q "Written by the app's worker agent" "$env_file" 2>/dev/null; then
    # W1: never truncate a file this agent did not write.
    if [ "$DRY" = 1 ]; then
      say "+ cp -p $env_file $env_file.bak"
    elif ! cp -p "$env_file" "$env_file.bak" 2>/dev/null; then
      fail "Couldn't back up $env_file — check that the folder is writable. Nothing else was changed."
    fi
    note "Kept the existing $env_file as .env.bak (it was not written by this agent)"
  fi
  if [ "$DRY" = 1 ]; then
    if [ -n "$IMAGE" ]; then
      say "+ write $env_file (mode 600: WORKER_TOKEN=<issued>, WORKER_PORT=$PORT, WORKER_NAME=$env_name, WORKER_IMAGE=$IMAGE)"
    elif [ -n "$ARCHS" ]; then
      say "+ write $env_file (mode 600: WORKER_TOKEN=<issued>, WORKER_PORT=$PORT, WORKER_NAME=$env_name, CUDA_ARCHS=$ARCHS)"
    else
      say "+ write $env_file (mode 600: WORKER_TOKEN=<issued>, WORKER_PORT=$PORT, WORKER_NAME=$env_name)"
    fi
    return 0
  fi
  old_umask=$(umask)
  tmp_env="$env_file.tmp.$$"
  if ! ( umask 077; printf '%s\n' "$content" > "$tmp_env" ); then
    umask "$old_umask"
    rm -f "$tmp_env"
    fail "Couldn't write $env_file — check that the folder is writable and has space. Nothing else was changed."
  fi
  chmod 600 "$tmp_env" 2>/dev/null || true
  if ! mv "$tmp_env" "$env_file"; then
    umask "$old_umask"
    rm -f "$tmp_env"
    fail "Couldn't write $env_file — check that the folder is writable and has space. Nothing else was changed."
  fi
  umask "$old_umask"
  note "Wrote $env_file (mode 600, container $env_name)"
}

ensure_mac_env() {  # the native worker's virtualenv; only --allow-packages creates it
  venv="$REPO/.worker-env"
  if [ -x "$venv/bin/python" ]; then note "Python environment: $venv"; return 0; fi
  if [ "$ALLOW_PACKAGES" != 1 ]; then
    say "Not creating a Python environment. Add --allow-packages to let this script do it, or run:"
    say "    python3 -m venv $venv && $venv/bin/pip install mlx-whisper huggingface_hub"
    fail "The worker's Python environment isn't set up on that Mac yet — run the two commands above, then run the command again."
  fi
  run python3 -m venv "$venv"
  run "$venv/bin/pip" install --quiet mlx-whisper huggingface_hub
  note "Python environment: $venv"
}

worker_base() { printf 'http://127.0.0.1:%s' "$PORT"; }

health_ok() {  # the worker answers /health *with* the issued token
  h_code=$(curl -sS --max-time 5 -o "$RESPH" -w '%{http_code}' -H "X-Worker-Token: $token" \
    "$(worker_base)/health" 2>/dev/null) || h_code=000
  [ "$h_code" = 200 ]
}

image_present() {  # image-ref: is it already on this machine?
  docker image inspect "$1" >/dev/null 2>&1
}

start_linux() {
  compose="$REPO/worker/cuda/docker-compose.yaml"
  if [ -n "$IMAGE" ]; then
    # #50 S3: a published image. Never build here: this machine may have no whisper-asr:cuda, and a compose build
    # would quietly replace the published image with a locally built one. Pull first (the image tag in the .env
    # is what compose resolves), then start without building.
    note "Image: $IMAGE (published — pulled, not built here)"
    # #50 S5: the published image carries sm_89 (Ada) kernels. Whisper runs on any NVIDIA card; the built-in
    # clean-up model does not, unless this machine builds its own image for its own capability.
    if [ -n "$ARCHS" ] && [ "$ARCHS" != 89 ]; then
      note "This machine's card is $(cuda_archs_list "$ARCHS") and the published image has sm_89 kernels: transcription works, but Built-in clean-up cannot load here. To get kernels for this GPU, build the worker image on a machine that has whisper-asr:cuda (worker/cuda/README.md) with CUDA_ARCHS=$ARCHS, then push or docker save it over."
    fi
    if ! run docker compose -f "$compose" pull whisper-asr-api; then
      fail "Couldn't pull the worker image $IMAGE — check the name and tag, and that this machine can reach its registry (docker login if it is private), then run the command again."
    fi
    run docker compose -f "$compose" up -d --no-build
    note "Container started from $IMAGE"
    return 0
  fi
  note "No --image given: this run uses whisper-asr-api:local, which a fresh machine can't build (it needs the undistributed whisper-asr:cuda) — pass --image <published worker image> there."
  if ! image_present whisper-asr-api:local; then
    if image_present whisper-asr:cuda; then
      note "Building the worker image (first run: several minutes)"
      run docker compose -f "$compose" build whisper-asr-api
    else
      fail "The worker image isn't on that machine and can't be built here — pass --image <published worker image> (or copy whisper-asr:cuda / whisper-asr-api:local over with docker save | docker load), then run the command again."
    fi
  fi
  run docker compose -f "$compose" up -d
  note "Container started"
}

start_mac() {
  venv="$REPO/.worker-env"
  log="$REPO/run/worker.log"
  if [ "$DRY" = 1 ]; then
    say "+ (background) WORKER_TOKEN=<issued> PORT=$PORT $venv/bin/python $REPO/worker/worker.py >> $log"
    return 0
  fi
  mkdir -p "$REPO/run"
  # The native worker checks X-Worker-Token on every route (worker/worker.py). The token is in its environment,
  # never in argv, so it cannot show up in `ps`.
  WORKER_TOKEN="$token" PORT="$PORT" nohup "$venv/bin/python" "$REPO/worker/worker.py" >> "$log" 2>&1 &
  echo $! > "$REPO/run/worker.pid"
  note "Worker started (log: $log)"
}

scan_addresses() {  # the address the app should use, best candidate first
  if [ -n "${AGENT_ADVERTISE_URL:-}" ]; then printf '%s\n' "${AGENT_ADVERTISE_URL%/}"; return 0; fi
  if [ -n "$APP" ] && has ip; then
    app_host=$(printf '%s' "$APP" | sed -e 's#^[a-z]*://##' -e 's#[:/].*##')
    src=$(ip route get "$app_host" 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -n 1)
    if [ -n "$src" ]; then printf 'http://%s:%s\n' "$src" "$PORT"; return 0; fi
  fi
  if [ "$OS" = Darwin ]; then
    for ifc in en0 en1 en2; do
      addr=$(ipconfig getifaddr "$ifc" 2>/dev/null || true)
      if [ -n "$addr" ]; then printf 'http://%s:%s\n' "$addr" "$PORT"; return 0; fi
    done
  else
    for addr in $(hostname -I 2>/dev/null || true); do
      case "$addr" in 127.*|::1|"") continue ;; esac
      printf 'http://%s:%s\n' "$addr" "$PORT"
      return 0
    done
  fi
  if [ -n "$M_HOST" ] && [ "$M_HOST" != unknown ]; then printf 'http://%s:%s\n' "$M_HOST" "$PORT"; return 0; fi
  return 1
}

wait_health() {
  n=0
  while [ "$n" -lt "$HEALTH_TRIES" ]; do
    if health_ok; then note "The worker answers /health with the issued token"; return 0; fi
    n=$((n + 1))
    if [ "$n" = 10 ]; then note "Still waiting for the worker to start (a fresh image pulls about 1.2 GB)"; fi
    sleep "$SLEEP_SEC"
  done
  fail "The worker was started, but it never answered on port $PORT — run 'docker compose -f $REPO/worker/cuda/docker-compose.yaml logs' on that machine to see why."
}

json_download() {  # file -> the inside of the `"download":{…}` object ("" when there is none)
  # The object's values are scalars only (status/model_id/bytes/total/error/started_at/finished_at), so
  # `[^{}]*` stops exactly at its closing brace. Isolating it first is what makes the field reads work:
  # `"download"[^{}]*"bytes"` can never cross the object's own `{` (D1, 2026-10-28).
  sed -n 's/.*"download"[[:space:]]*:[[:space:]]*{\([^{}]*\)}.*/\1/p' "$1" 2>/dev/null | tail -n 1
}

json_field_str() {  # key json-text -> the string value of `"key"` in that text
  printf '%s' "$2" | sed -n 's/.*"'"$1"'"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' | tail -n 1
}

json_field_num() {  # key json-text -> the number value of `"key"` in that text ("" when null/absent)
  printf '%s' "$2" | sed -n 's/.*"'"$1"'"[[:space:]]*:[[:space:]]*\([0-9][0-9]*\).*/\1/p' | tail -n 1
}

download_model() {
  d_code=$(curl -sS --max-time 10 -o "$TMPD/dl.json" -w '%{http_code}' -H "X-Worker-Token: $token" \
    -H 'Content-Type: application/json' -d '{}' "$(worker_base)/download" 2>/dev/null) || d_code=000
  case "$d_code" in
    200|202) note "The worker is downloading its model";;
    409) note "That model is already being downloaded";;
    *) note "The worker did not start a download (HTTP $d_code); the model downloads on first use"; return 0 ;;
  esac
  n=0
  while [ "$n" -lt "$DOWNLOAD_TRIES" ]; do
    health_ok || true
    dl=$(json_download "$RESPH")
    st=$(json_field_str status "$dl")
    case "$st" in
      done) note "Model ready"; return 0 ;;
      failed) note "The model download failed on the worker; it retries on first use"; return 0 ;;
      running)
        b=$(json_field_num bytes "$dl")
        t=$(json_field_num total "$dl")
        if [ -n "$b" ] && [ -n "$t" ] && [ "$t" -gt 0 ] 2>/dev/null; then
          REPORT_PCT=$((b * 100 / t))
          tick downloading "Model: $((b / 1048576)) MB of $((t / 1048576)) MB"
        elif [ -n "$b" ]; then
          tick downloading "Model: $((b / 1048576)) MB downloaded"
        fi
        ;;
    esac
    n=$((n + 1))
    sleep "$SLEEP_SEC"
  done
  note "The model is still downloading on the worker; it carries on in the background"
}

test_connection() {
  t_code=$(curl -sS --max-time 10 -o "$TMPD/models.json" -w '%{http_code}' -H "X-Worker-Token: $token" \
    "$(worker_base)/v1/models" 2>/dev/null) || t_code=000
  if [ "$t_code" != 200 ]; then
    fail "The worker is up but refused a token-authenticated request (HTTP $t_code) — check that WORKER_TOKEN in $REPO/worker/cuda/.env is the issued one."
  fi
  first_model=$(sed -n 's/.*"id"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$TMPD/models.json" | head -n 1)
  if [ -n "$first_model" ]; then
    note "The worker lists its models (default: $first_model)"
  else
    note "The worker answered /v1/models"
  fi
}

# --- macOS vs Linux -------------------------------------------------------------------------------------------
do_install() {
  detect_machine
  say "Whisper ASR — remote worker agent"
  say "App: $APP"
  say "Target: $OS $ARCH"
  step "Checking the machine"
  report checking "Checking the machine"

  case "$OS" in
    Linux) check_linux ;;
    Darwin) check_mac ;;
    *) fail "That machine runs $OS — the worker needs Linux with an NVIDIA GPU, or macOS." ;;
  esac

  step "Installing the worker"
  if [ "$OS" = Linux ]; then
    # #50 S5: before the settings, so CUDA_ARCHS lands in the .env the build reads.
    resolve_cuda_archs
    report installing "Writing the worker's settings"
    write_linux_env
  else
    report installing "Preparing the Python environment"
    ensure_mac_env
  fi

  step "Starting the worker"
  report starting "Starting the worker on port $PORT"
  if [ "$OS" = Linux ]; then start_linux; else start_mac; fi

  step "Reaching it from this machine"
  report registering "Waiting for the worker to answer on port $PORT"
  wait_health
  url=$(scan_addresses || true)
  if [ -z "$url" ]; then
    fail "Couldn't work out an address for this machine that the app can reach — run the command again with AGENT_ADVERTISE_URL=http://<ip>:$PORT."
  fi
  REPORT_URL=$url
  report registering "Reachable at $url"

  step "Downloading the model"
  report downloading "Downloading the model"
  download_model

  step "Testing the connection"
  report testing "Probing the worker with the issued token"
  test_connection

  REPORT_URL=$url
  # W2: this answer waits for the app's own verification of the worker (two probes, up to 12 s each), so it gets a
  # longer budget than a plain phase report — the agent must not report "can't reach this app" while the app is
  # still verifying.
  PAIR_MAX_TIME=60
  report ready "Online at $url"
  # The app probes the worker from its own side; `verified: false` means it could not reach it.
  if grep -q '"verified"[[:space:]]*:[[:space:]]*false' "$RESP" 2>/dev/null; then
    fail "$(app_msg "The app can't reach this worker at $url — open port $PORT on this machine's firewall, or check that both machines are on the same network.")"
  fi
  say ""
  say "Worker ready: $url"
  say "It is in the app's list now. Keep $REPO/worker/cuda — it holds the token and the model cache."
}

# --- uninstall ------------------------------------------------------------------------------------------------
do_uninstall() {
  if ! detect_repo; then
    say "No worker checkout found in $PWD or ~/.whisper-asr — nothing to remove."
    return 0
  fi
  if [ "$OS" = Linux ]; then
    compose="$REPO/worker/cuda/docker-compose.yaml"
    have_image=0
    if has docker; then
      image_present whisper-asr-api:local && have_image=1
      if [ "$have_image" = 0 ] && [ -n "$IMAGE" ]; then image_present "$IMAGE" && have_image=1; fi
    fi
    if [ "$have_image" = 1 ]; then
      run docker compose -f "$compose" down || say "Couldn't stop the container; remove it by hand if it is still up."
    fi
    env_file="$REPO/worker/cuda/.env"
    if [ -f "$env_file" ] && grep -q "Written by the app's worker agent" "$env_file" 2>/dev/null; then
      rm -f "$env_file"
      say "Removed $env_file."
    fi
    if [ "$PURGE" = 1 ]; then
      rm -rf "$REPO/worker/cuda/models" "$REPO/worker/cuda/data"
      say "Deleted the worker's model cache and job data (--purge)."
    else
      say "Kept the model cache and job data in $REPO/worker/cuda (add --purge to delete them)."
    fi
  else
    if [ -f "$REPO/run/worker.pid" ]; then
      w_pid=$(cat "$REPO/run/worker.pid" 2>/dev/null || true)
      if [ -n "$w_pid" ] && kill -0 "$w_pid" 2>/dev/null; then kill "$w_pid" 2>/dev/null || true; fi
      rm -f "$REPO/run/worker.pid"
      say "Stopped the worker process."
    fi
    if [ "$PURGE" = 1 ]; then
      rm -rf "$REPO/.worker-env"
      say "Deleted the worker's Python environment (--purge). Models in ~/Library stay."
    else
      say "Kept the Python environment at $REPO/.worker-env (add --purge to delete it). Models in ~/Library stay."
    fi
  fi
  say "Done. Nothing else on this machine was changed."
}

# --- main -----------------------------------------------------------------------------------------------------
detect_machine
if [ "$UNINSTALL" = 1 ]; then
  do_uninstall
  exit 0
fi

[ -n "$CODE" ] || die "--code is required (the code the app printed next to the command)"
resume_token=""
if detect_repo; then
  resume_token=$(sed -n 's/^WORKER_TOKEN=//p' "$REPO/worker/cuda/.env" 2>/dev/null | tail -n 1 | tr -d '"' || true)
fi
REPO=""

do_install
