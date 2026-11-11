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
#   --port N           host port for the worker (default 9000 on Linux; on a Mac 9002, the LAN port: 9000 is the
#                      Mac app's own port and is never used)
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
#   --allow-from IP[,IP]  a Mac: also accept this app's token from these address(es), besides the address the app's
#                      host name resolves to (when the app connects to the Mac from another address)
#   --allow-packages   let this script install its own missing system packages; without it the exact
#                      commands are printed and nothing outside the worker's folder is touched (50b)
#   --uninstall        stop and remove what this script created; models, data and transcripts are kept
#   --purge            with --uninstall: also delete the worker's model cache / job data / Python environment
#   --dry-run          print the commands instead of running them (it still pairs; it writes and starts nothing)
#   -h | --help
#
# On a Mac (#50 S2): this Mac's own worker is never replaced, restarted or given a second copy. When it is already
# running, the agent PAIRS with it: it adds a per-app token (only its SHA-256 is stored, worker/paired_tokens.py) and
# the worker opens a second listener on the LAN port (9002) for paired apps only. 9001 and WORKER_TOKEN stay as
# they are; `--uninstall --app <url>` removes just that app's pairing.
#
# A Mac with NO worker (#50 S3): no repository and no GitHub are needed. The app serves a small bundle
# (GET /api/worker/bundle.tar.gz: worker.py, its helpers, the supervisor; only with the token this setup was issued).
# It is installed into ~/.whisper-asr with its own Python environment and run by a LaunchAgent
# (local.whisper-asr.worker: starts at login, restarts when it exits), then paired the same way. The worker listens
# on loopback only; the paired port (9002) is the only port open to the network.
#
# What it does, in the app's six steps: checks the machine (Docker, compose plugin, NVIDIA driver >= 525, the
# container toolkit, disk, port on Linux; an arm64 Python >= 3.10, disk, port on macOS), writes the issued token into the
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
#   * macOS: an Apple Silicon Mac (also under Rosetta) runs the native MLX worker on its GPU (Metal). An Intel Mac
#     cannot run it at all (MLX ships no Intel build), and the run says so instead of starting something slow.
#   * The bundle's SHA-256 header only detects a truncated or damaged download: it travels over the same plain HTTP
#     as the script itself (the same trust as `curl | sh`). Use the app's HTTPS address when that matters.
#   * The issued token is passed to curl as one header argument (`X-Worker-Token: …`), so `ps` on this machine can
#     see it for the length of that request. It is that machine's own token (never the app's WORKER_TOKEN), the
#     app never logs it, and `curl -K -` is the drop-in fix if a shared box makes that matter.
#
# Test hooks (used by worker/test_agent_install.sh; no user needs them):
#   AGENT_DRY_RUN=1                same as --dry-run
#   AGENT_UNAME_S / AGENT_UNAME_M  override `uname -s` / `uname -m`
#   AGENT_SYSCTL_ARM64             override `sysctl -n hw.optional.arm64` (1 = Apple Silicon under Rosetta)
#   AGENT_CPU_BRAND                override `sysctl -n machdep.cpu.brand_string` (the chip name the console shows)
#   AGENT_PS / AGENT_LSOF          the `ps` / `lsof` to ask about the worker process on 9001 (stubs)
#   AGENT_WORKER_PORT              the Mac worker's own port to look for (default 9001; never touched)
#   AGENT_WORKER_DATA_DIR          where paired-apps.json lives (default: the worker's own, from its .env)
#   AGENT_HOME_LAUNCHAGENTS        the LaunchAgents folder to read the helper's checkout from (default ~/Library/LaunchAgents)
#   AGENT_DSCACHEUTIL              the `dscacheutil` that resolves the app's host name to an address (a stub)
#   AGENT_SOCKETFILTERFW           the macOS firewall tool (a stub)
#   AGENT_LAUNCHCTL                the `launchctl` that loads the worker's LaunchAgent (a recorder stub)
#   AGENT_DF                       the `df` to ask for free space (a stub)
#   AGENT_PKG_CMD                  run this instead of the real package command (a recorder stub)
#   AGENT_ADVERTISE_URL            the URL reported to the app (default: this machine's LAN address)
#   AGENT_HEALTH_TRIES, AGENT_DOWNLOAD_TRIES, AGENT_SLEEP   polling budget / sleep (a fast test)
set -eu
LC_ALL=C   # this script only (parsing `docker info` / `df` / JSON; the worker keeps its own locale)

DEFAULT_PORT=9000          # Linux; a Mac's default is MAC_LAN_PORT (resolved once the OS is known)
MAC_LAN_PORT=9002          # a Mac: the app's own port is 9000 and its worker's is 9001, neither is ever used here
DEFAULT_WORKER_NAME=whisper-asr-api     # container_name / compose project of the worker in worker/cuda
MIN_DRIVER=525
MIN_DISK_MB=6144           # ~6 GB free: the worker image plus a model
HEALTH_TRIES=${AGENT_HEALTH_TRIES:-120}
DOWNLOAD_TRIES=${AGENT_DOWNLOAD_TRIES:-900}
SLEEP_SEC=${AGENT_SLEEP:-1}
PAIR_MAX_TIME=25           # seconds for one callback; `ready` gets 60 (the app verifies the worker first, W2)
WPORT=${AGENT_WORKER_PORT:-9001}   # a Mac: the app's own native worker (looked at, never changed)
BPORT=${AGENT_BUNDLE_PORT:-9011}   # a Mac: the loopback port of a worker THIS agent installs (never the owner's 9001)
NW_PORT=""                 # the loopback port the running worker was found on (WPORT or BPORT)
ALLOW_EXTRA=""             # --allow-from
NW_STATE=none              # none | worker | other, from find_native_worker
NW_REPO=""                 # the checkout the running Mac worker was started from
MAC_MODE=""                # pair (a worker is running here)
PT_SCRIPT=""               # worker/paired_tokens.py of that checkout
PT_DIR=""                  # its data folder when it is not the default
PT_LABEL=""
PAIR_ADDED=0
BUNDLE_DIR=""              # a Mac without a worker: where the bundle is installed (~/.whisper-asr)
BUNDLE_NEW_VERSION=""
BUNDLE_REFRESH=0           # 1 when the running worker is one this agent installed (re-run: update it if the app has newer files)
PLIST_LABEL=local.whisper-asr.worker
PAIR_TRIES=${AGENT_PAIR_TRIES:-20}   # the worker syncs its LAN listener every 5 s: about 20 s is enough
UNINSTALL=0
PURGE=0
ALLOW_PACKAGES=0
DRY=${AGENT_DRY_RUN:-0}
CODE=""
APP=""
REPO=""
REPO_ARG=""
PORT=""                    # default resolved after the OS is known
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
  --port N           host port for the worker (default 9000 on Linux, 9002 on a Mac). On Linux any other port
                     also gets its own container and compose project (whisper-asr-api-<port> / whisper-asr-<port>), so a worker already running
                     at :9000 is never adopted or replaced.
  --image IMAGE      run a published worker image instead of the local one, e.g.
                       --image ghcr.io/you/whisper-asr-api:1.0
                     It is written into the worker's .env (WORKER_IMAGE), pulled, and started with --no-build.
  --cuda-archs ARCHS build the built-in text model's kernels for this GPU: 89 (Ada, the default and the
                     published image), 86 (Ampere), 90 (Hopper), 89;86 (two cards). Read from the card when
                     omitted — the environment is deliberately not consulted.
                     A machine that has neither whisper-asr-api:local nor whisper-asr:cuda needs this: it
                     cannot build the local image. Also read from WORKER_IMAGE.
  --repo DIR         the checkout to install from, or on a Mac the checkout of the worker to pair with (default: the
                     running worker's, the helper's, $PWD, WHISPER_REPO, then ~/.whisper-asr)
  --allow-from IP[,IP]  on a Mac: also accept the app's paired token from these addresses (the pairing is locked to
                     the app's own address; use this when the app connects from another one)
  --allow-packages   install this script's own missing system packages (off by default: the exact commands are
                     printed and nothing outside the worker's folder is touched)
  --uninstall        stop and remove what this script created; models, data and transcripts are kept. On a Mac with
                     its own worker: only removes this app's pairing (needs --app); lists the paired apps without it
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
  pair_rollback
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
    --allow-from) [ $# -ge 2 ] || die "--allow-from needs a value"; ALLOW_EXTRA=$2; shift 2 ;;
    --allow-packages) ALLOW_PACKAGES=1; shift ;;
    --uninstall) UNINSTALL=1; shift ;;
    --purge) PURGE=1; shift ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown argument: $1 (try --help)" ;;
  esac
done
case "$PORT" in *[!0-9]*) die "--port must be a number, not '$PORT'" ;; esac
case "$ALLOW_EXTRA" in *[!0-9.,]*) die "--allow-from takes IPv4 addresses separated by commas, not '$ALLOW_EXTRA'" ;; esac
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
if [ -z "$PORT" ]; then
  if [ "$OS" = Darwin ]; then PORT=$MAC_LAN_PORT; else PORT=$DEFAULT_PORT; fi
fi
M_HOST=$( (hostname 2>/dev/null || uname -n 2>/dev/null || echo unknown) | head -n 1 | tr -cd 'A-Za-z0-9._-')
M_GPU=""
M_DOCKER=""
M_PY=""
M_PY_ARCH=""
MACHINE_JSON=""
LOGBUF=""
REPORT_URL=""
REPORT_PCT=""
PAIR_HTTP=""
PAIR_MSG=""
token=""
resume_token=""

has() { command -v "$1" >/dev/null 2>&1; }

mac_kind() {  # apple | intel. An Apple Silicon Mac whose shell runs under Rosetta reports x86_64 to `uname -m`.
  if [ "$ARCH" = arm64 ]; then echo apple; return 0; fi
  a64=${AGENT_SYSCTL_ARM64:-$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)}
  if [ "$a64" = 1 ]; then echo apple; else echo intel; fi
}

detect_machine() {
  if has docker; then M_DOCKER=$(docker --version 2>/dev/null | head -n 1 || true); fi
  if has python3; then M_PY=$(python3 -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])' 2>/dev/null || true); fi
  if has python3; then M_PY_ARCH=$(python3 -c 'import platform; print(platform.machine())' 2>/dev/null | head -n 1 || true); fi
  if [ "$OS" != Darwin ] && has nvidia-smi; then
    M_GPU=$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -n 1 || true)
  elif [ "$OS" = Darwin ] && [ "$(mac_kind)" = apple ]; then
    chip=${AGENT_CPU_BRAND:-$(sysctl -n machdep.cpu.brand_string 2>/dev/null | head -n 1 || true)}
    M_GPU="${chip:-Apple Silicon} (Metal)"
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

helper_repo() {  # a Mac: the checkout the host helper's LaunchAgent was started with (works with the worker stopped)
  plist="${AGENT_HOME_LAUNCHAGENTS:-$HOME/Library/LaunchAgents}/local.whisper-asr.helper.plist"
  if [ -f "$plist" ] && has plutil; then plutil -extract ProgramArguments.1 raw -o - "$plist" 2>/dev/null || true; fi
}

detect_repo() {  # sets $REPO to a checkout that has the worker source; returns 1 when there is none
  for cand in "$REPO_ARG" "${WHISPER_REPO:-}" "$NW_REPO" "$(helper_repo)" "$PWD" "$HOME/.whisper-asr"; do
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
  if [ "$(mac_kind)" != apple ]; then
    fail "Intel Macs can't run the MLX worker — use an Apple Silicon Mac or a PC with an NVIDIA GPU."
  fi
  note "This Mac runs the worker on its GPU (Apple Silicon, MLX)."
  if [ "$PORT" = 9000 ]; then
    fail "Port 9000 is the Whisper ASR app's own port on a Mac — run the command again without --port (the default is $MAC_LAN_PORT) or pick another port."
  fi
  if [ "$PORT" = "$WPORT" ] || [ "$PORT" = "$BPORT" ]; then
    fail "Port $PORT is a worker's own loopback port — run the command again without --port (the default is $MAC_LAN_PORT) or pick another port."
  fi
  if [ -n "$IMAGE" ]; then
    note "--image is ignored on this Mac: the native worker runs from its own folder, not from an image"
  fi
  if [ -n "$CUDA_ARCHS" ]; then
    note "--cuda-archs is ignored on this Mac: the native worker uses Metal, not CUDA"
  fi
  find_native_worker
  case "$NW_STATE" in
    worker) check_mac_pair ;;
    other) fail "Port $NW_PORT is used by something that isn't a Whisper ASR worker — stop it, then run the command again." ;;
    *) check_mac_standalone ;;
  esac
}

find_other_checkout() {  # a checkout (or its worker .env) in an obvious place: pair with that worker instead of installing one
  for d in "$HOME"/Documents/*/ "$HOME"/Developer/*/ "$HOME"/Projects/*/ "$HOME"/Code/*/ "$HOME"/src/*/ "$HOME"/*/; do
    [ -d "$d" ] || continue
    d=${d%/}
    if app_checkout "$d"; then printf '%s' "$d"; return 0; fi
    if [ -f "$d/worker/worker.py" ] && [ ! -f "$d/.agent-installed" ] && grep -q '^WORKER_TOKEN=' "$d/.env" 2>/dev/null; then
      printf '%s' "$d"
      return 0
    fi
  done
  return 0
}

app_checkout() {  # dir: is it a Whisper ASR checkout (not the agent's own bundle)?
  [ -f "$1/Makefile" ] && [ -f "$1/worker/setup.sh" ] && [ -f "$1/worker/worker.py" ] && [ ! -f "$1/.agent-installed" ]
}

check_mac_standalone() {  # no worker answers on 9001
  if detect_repo && app_checkout "$REPO"; then
    fail "This Mac's own worker isn't running — start it with make worker-start in $REPO, then run the command again."
  fi
  other=$(find_other_checkout)
  if [ -n "$other" ]; then
    fail "Found a Whisper ASR checkout at $other whose worker isn't running — start it with make worker-start there, then run the command again to pair with it (this installer won't add a second worker next to it)."
  fi
  check_mac_python 10 arm64
  MAC_MODE=bundle
  BUNDLE_DIR="$HOME/.whisper-asr"
  if [ -e "$BUNDLE_DIR" ] && [ ! -f "$BUNDLE_DIR/.agent-installed" ] && [ -n "$(ls -A "$BUNDLE_DIR" 2>/dev/null)" ]; then
    fail "$BUNDLE_DIR already exists and wasn't created by this installer — move it away, then run the command again."
  fi
  require_disk "$HOME"
  case "$(lan_port_state)" in
    free) note "Port $PORT is free" ;;
    *) fail "Port $PORT is in use on this Mac — stop what is using it, or run the command again with --port <free port>." ;;
  esac
  PT_SCRIPT="$BUNDLE_DIR/worker/paired_tokens.py"
  PT_DIR="$BUNDLE_DIR/data"
  pairing_target
  note "No worker on this Mac: installing one into $BUNDLE_DIR (a LaunchAgent runs it; no repository needed)"
}

pairing_target() {  # the app's address (the pairing is locked to it) and the entry's label
  APP_IP=$(resolve_app_ip)
  if [ -z "$APP_IP" ] && [ -z "$ALLOW_EXTRA" ]; then
    fail "Couldn't work out the address of the app at $APP to lock the pairing to — use the app's IP address in the command (http://192.168.1.50:8010)."
  fi
  PT_LABEL="$(app_host) ($APP)"
}

sha256_of() {  # file
  if has shasum; then shasum -a 256 "$1" | cut -d' ' -f1
  elif has sha256sum; then sha256sum "$1" | cut -d' ' -f1
  else openssl dgst -sha256 "$1" | sed 's/.*= *//'; fi
}

# Downloads the app's bundle into $TMPD/bundle (checked: hash, member paths and types). Nothing outside $TMPD changes.
fetch_bundle() {
  tgz="$TMPD/bundle.tgz"
  hdr="$TMPD/bundle.h"
  b_code=$(curl -sS --max-time 300 -o "$tgz" -D "$hdr" -w '%{http_code}' -H "X-Worker-Token: $token" \
    "$APP/api/worker/bundle.tar.gz" 2>"$ERRF") || b_code=000
  case "$b_code" in
    200) ;;
    000) fail "Couldn't download the worker files from $APP — is the app still reachable from this Mac? Then run the command again." ;;
    503) fail "This app build has no worker files to hand out — update the app, then print a new command." ;;
    *) fail "The app wouldn't hand out the worker files (HTTP $b_code) — print a new command in the app." ;;
  esac
  want=$(sed -n 's/^[Xx]-[Bb]undle-[Ss]ha256: *\([0-9a-f]*\).*/\1/p' "$hdr" | head -n 1)
  got=$(sha256_of "$tgz")
  # This only catches a truncated or damaged download (a LAN attacker could change both): see the header's HTTP note.
  if [ -z "$want" ] || [ "$want" != "$got" ]; then
    fail "The worker files didn't download completely (checksum mismatch) — run the command again."
  fi
  if tar -tzf "$tgz" 2>/dev/null | grep -Eq '(^/|(^|/)\.\.(/|$))'; then
    fail "The downloaded worker files hold an unsafe path — nothing was installed; print a new command in the app."
  fi
  if tar -tvzf "$tgz" 2>/dev/null | cut -c1 | grep -qv '^[-d]'; then
    fail "The downloaded worker files hold something other than plain files — nothing was installed; print a new command in the app."
  fi
  mkdir -p "$TMPD/bundle"
  tar -xzf "$tgz" -C "$TMPD/bundle" 2>/dev/null || fail "Couldn't unpack the downloaded worker files — run the command again."
  if [ ! -f "$TMPD/bundle/worker/worker.py" ] || [ ! -f "$TMPD/bundle/worker/paired_tokens.py" ] || [ ! -f "$TMPD/bundle/BUNDLE_VERSION" ]; then
    fail "The downloaded worker files are incomplete — print a new command in the app."
  fi
  BUNDLE_NEW_VERSION=$(head -n 1 "$TMPD/bundle/BUNDLE_VERSION" | tr -cd '0-9a-f')
}

install_bundle_files() {  # $TMPD/bundle -> $BUNDLE_DIR (the worker's Python environment, .env and data are kept)
  if [ "$DRY" = 1 ]; then
    say "+ install the bundle into $BUNDLE_DIR (worker/, BUNDLE_VERSION; the .worker-env, .env and data stay)"
    return 0
  fi
  mkdir -p "$BUNDLE_DIR/run"
  rm -rf "$BUNDLE_DIR/worker"
  cp -R "$TMPD/bundle/worker" "$BUNDLE_DIR/worker"
  cp "$TMPD/bundle/BUNDLE_VERSION" "$BUNDLE_DIR/BUNDLE_VERSION"
  chmod +x "$BUNDLE_DIR"/worker/*.sh
  printf 'Installed by the Whisper ASR worker agent on %s\n' "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" > "$BUNDLE_DIR/.agent-installed"
  note "Installed the worker files (version $(printf '%s' "$BUNDLE_NEW_VERSION" | cut -c1-12)) into $BUNDLE_DIR"
}

write_bundle_env() {  # only when absent: a re-run keeps the worker's own local token
  env_file="$BUNDLE_DIR/.env"
  if [ -f "$env_file" ]; then return 0; fi
  if [ "$DRY" = 1 ]; then say "+ write $env_file (mode 600: a local WORKER_TOKEN, WORKER_PORT=$BPORT, WORKER_HOST=127.0.0.1)"; return 0; fi
  local_token=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
  # The local token is the supervisor's own /health check; it is never sent anywhere and is not the issued one.
  ( umask 077
    printf '# Written by the Whisper ASR worker agent. Keep it mode 600. Plain KEY=value lines, read by sed (never sourced: a path with a space is fine).\nWORKER_TOKEN=%s\nWORKER_PORT=%s\nWORKER_HOST=127.0.0.1\nWORKER_DATA_DIR=%s\n' \
      "$local_token" "$BPORT" "$BUNDLE_DIR/data" > "$env_file" )
  chmod 600 "$env_file" 2>/dev/null || true
  note "Wrote $env_file (mode 600)"
}

ensure_bundle_env() {  # the worker's own virtualenv; only --allow-packages creates it
  venv="$BUNDLE_DIR/.worker-env"
  if [ "$DRY" != 1 ] && [ -x "$venv/bin/python" ] \
      && "$venv/bin/python" -c 'import mlx.core, mlx_whisper, huggingface_hub, numpy' >/dev/null 2>&1; then
    note "Python environment: $venv"
    return 0
  fi
  setup_cmd="WORKER_ENV_DIR=$venv ENV_FILE=$BUNDLE_DIR/.env SETUP_UNAME_M=arm64 SETUP_INTERACTIVE=0 sh $BUNDLE_DIR/worker/setup.sh setup"
  if [ "$ALLOW_PACKAGES" != 1 ]; then
    say "Not creating a Python environment. Add --allow-packages to let this script do it, or run:"
    say "    $setup_cmd"
    fail "The worker's Python environment isn't set up on that Mac yet — run the command above (about 2 minutes), then run the command again."
  fi
  note "Creating the worker's Python environment (about 2 minutes: mlx-whisper)"
  if [ "$DRY" = 1 ]; then say "+ $setup_cmd"; return 0; fi
  # SETUP_UNAME_M=arm64: a Rosetta shell reports x86_64 to `uname -m`, but this Mac was already found to be arm64.
  if ! ( WORKER_ENV_DIR="$venv"; ENV_FILE="$BUNDLE_DIR/.env"; SETUP_UNAME_M=arm64; SETUP_INTERACTIVE=0
         export WORKER_ENV_DIR ENV_FILE SETUP_UNAME_M SETUP_INTERACTIVE
         sh "$BUNDLE_DIR/worker/setup.sh" setup ) >"$TMPD/setup.out" 2>&1; then
    fail "Setting up the worker's Python environment failed ($(tail -n 1 "$TMPD/setup.out" | tr -d '\r')) — see $BUNDLE_DIR/run/ and run the command again."
  fi
  note "Python environment ready: $venv"
}

plist_path() { printf '%s/%s.plist' "${AGENT_HOME_LAUNCHAGENTS:-$HOME/Library/LaunchAgents}" "$PLIST_LABEL"; }

xml_esc() { printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'; }

write_launch_agent() {
  plist=$(plist_path)
  if [ "$DRY" = 1 ]; then say "+ write $plist and launchctl bootstrap gui/$(id -u)"; return 0; fi
  mkdir -p "$(dirname "$plist")"
  # No token in the plist: the worker reads its own .env (mode 600) through run-worker.sh.
  cat > "$plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$PLIST_LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/sh</string>
    <string>$(xml_esc "$BUNDLE_DIR")/worker/run-worker.sh</string>
  </array>
  <key>WorkingDirectory</key><string>$(xml_esc "$BUNDLE_DIR")</string>
  <key>EnvironmentVariables</key>
  <dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string></dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$(xml_esc "$BUNDLE_DIR")/run/worker.log</string>
  <key>StandardErrorPath</key><string>$(xml_esc "$BUNDLE_DIR")/run/worker.log</string>
</dict>
</plist>
PLIST
  chmod 644 "$plist"
  lc=${AGENT_LAUNCHCTL:-launchctl}
  "$lc" bootout "gui/$(id -u)/$PLIST_LABEL" >/dev/null 2>&1 || true      # a re-run: unload the old one first
  if ! "$lc" bootstrap "gui/$(id -u)" "$plist" >"$TMPD/launchctl.out" 2>&1; then
    fail "launchd refused to load the worker ($(tail -n 1 "$TMPD/launchctl.out" | tr -d '\r')) — log in to this Mac's desktop session and run the command again."
  fi
  note "Worker started under launchd ($PLIST_LABEL; log: $BUNDLE_DIR/run/worker.log); it restarts after a reboot"
}

# A re-run on a Mac whose worker this agent installed: take the app's newer files if there are any, then pair.
bundle_refresh() {
  fetch_bundle
  cur=$(head -n 1 "$NW_REPO/BUNDLE_VERSION" 2>/dev/null | tr -cd '0-9a-f')
  if [ "$cur" = "$BUNDLE_NEW_VERSION" ]; then
    note "The worker files are up to date"
    return 0
  fi
  BUNDLE_DIR=$NW_REPO
  install_bundle_files
  if [ "$DRY" != 1 ]; then
    "${AGENT_LAUNCHCTL:-launchctl}" kickstart -k "gui/$(id -u)/$PLIST_LABEL" >/dev/null 2>&1 \
      || fail "Couldn't restart the worker after updating its files — run: launchctl kickstart -k gui/$(id -u)/$PLIST_LABEL, then run the command again."
    n=0
    while [ "$n" -lt "$HEALTH_TRIES" ]; do
      probe_unauth "$NW_PORT"
      if is_worker_401; then break; fi
      n=$((n + 1))
      sleep "$SLEEP_SEC"
    done
  fi
  note "Updated the worker files and restarted the worker"
}

# Looks only: is a worker listening on this Mac's worker port, and which checkout runs it? An unauthenticated
# /health answers 401 with worker.py's own sentence, so a stranger's service on the port is not taken for one.
probe_unauth() {  # port -> $P_CODE (the body is in $TMPD/probe.json)
  P_CODE=$(curl -sS --max-time 3 -o "$TMPD/probe.json" -w '%{http_code}' "http://127.0.0.1:$1/health" 2>/dev/null) || P_CODE=000
}

is_worker_401() {
  [ "$P_CODE" = 401 ] && grep -q 'missing or invalid X-Worker-Token' "$TMPD/probe.json" 2>/dev/null
}

find_native_worker() {  # sets NW_STATE (none|worker|other), NW_PORT and NW_REPO
  NW_STATE=none
  NW_REPO=""
  NW_PORT=""
  for try_port in "$WPORT" "$BPORT"; do
    probe_unauth "$try_port"
    if [ "$P_CODE" = 000 ]; then continue; fi
    NW_PORT=$try_port
    if ! is_worker_401; then NW_STATE=other; return 0; fi
    NW_STATE=worker
    break
  done
  if [ "$NW_STATE" != worker ]; then return 0; fi
  lsof_cmd=${AGENT_LSOF:-lsof}
  w_pid=$("$lsof_cmd" -nP -iTCP:"$NW_PORT" -sTCP:LISTEN -t 2>/dev/null | head -n 1 || true)
  cand=""
  if [ -n "$w_pid" ]; then
    w_cwd=$("$lsof_cmd" -a -p "$w_pid" -d cwd -Fn 2>/dev/null | sed -n 's/^n//p' | head -n 1 || true)
    w_cmd=$("${AGENT_PS:-ps}" -o command= -p "$w_pid" 2>/dev/null | head -n 1 || true)
    w_script=$(printf '%s' "$w_cmd" | sed -n 's#.* \([^ ]*worker\.py\)[[:space:]]*$#\1#p')
    case "$w_script" in
      /*) cand=${w_script%/worker/worker.py} ;;       # an absolute path names the checkout
      *) cand=$w_cwd ;;                              # `worker/worker.py` is relative to the checkout it runs in
    esac
  fi
  if [ -z "$cand" ] || [ ! -f "$cand/worker/worker.py" ]; then cand=$REPO_ARG; fi
  if [ -n "$cand" ] && [ -f "$cand/worker/worker.py" ]; then NW_REPO=$(cd "$cand" && pwd); fi
}

lan_port_state() {  # free | ours (a worker's paired listener already there) | other
  probe_unauth "$PORT"
  if [ "$P_CODE" = 000 ]; then echo free; elif is_worker_401; then echo ours; else echo other; fi
}

check_mac_pair() {  # a worker runs here: pair with it, never touch it
  MAC_MODE=pair
  if [ -z "$NW_REPO" ]; then
    fail "A Whisper ASR worker runs on this Mac (port $NW_PORT), but I can't tell which folder it was started from — run the command again with --repo <that folder>."
  fi
  note "Found this Mac's worker (checkout: $NW_REPO)"
  PT_SCRIPT="$NW_REPO/worker/paired_tokens.py"
  if ! grep -q PAIRED_TOKENS_VERSION "$NW_REPO/worker/worker.py" 2>/dev/null || [ ! -f "$PT_SCRIPT" ]; then
    fail "This Mac's worker is older than Mac pairing — update it (git pull, then make worker-stop worker-start in $NW_REPO), then run the command again."
  fi
  if [ -f "$NW_REPO/.agent-installed" ]; then BUNDLE_REFRESH=1; fi
  check_mac_python 9 any
  PT_DIR=${AGENT_WORKER_DATA_DIR:-$(sed -n 's/^WORKER_DATA_DIR=//p' "$NW_REPO/.env" 2>/dev/null | tail -n 1 | tr -d '"' || true)}
  case "$(lan_port_state)" in
    other) fail "Port $PORT is in use on this Mac by something that isn't this worker — stop it, or run the command again with --port <free port>." ;;
    ours) note "Port $PORT already answers as this worker's paired port" ;;
    *) note "Port $PORT is free" ;;
  esac
  pairing_target
  note "Pairing with the app at $APP_IP (this Mac's own app, token and port $NW_PORT stay untouched)"
}

check_mac_python() {  # min-minor (9 | 10) [arm64]: MLX needs a native arm64 Python 3.10+; the pairing helper only 3.9+
  need=$1
  py="${M_PY:-}"
  if [ -z "$py" ]; then
    install_packages "brew install python@3.12"
    fail "Python 3 isn't installed on that Mac — it needs Python 3.$need or newer: install it (brew install python@3.12), then run the command again."
  fi
  major=$(printf '%s' "$py" | cut -d. -f1)
  minor=$(printf '%s' "$py" | cut -d. -f2)
  if [ "$major" != 3 ] || [ -z "$minor" ] || [ "$minor" -lt "$need" ]; then
    install_packages "brew install python@3.12"
    fail "That Mac has Python $py — it needs 3.$need or newer: install 3.12 with brew install python@3.12, then run the command again."
  fi
  if [ "${2:-}" = arm64 ] && [ "$M_PY_ARCH" != arm64 ]; then
    fail "That Python is an Intel (Rosetta) build (${M_PY_ARCH:-unknown}) — MLX needs a native arm64 Python 3.10+: install one with brew install python@3.12, then run the command again."
  fi
  note "Python $py"
}

app_host() {  # the host part of --app
  printf '%s' "$APP" | sed -e 's#^[a-z]*://##' -e 's#[:/].*##'
}

resolve_app_ip() {  # the app's IPv4 address (the pairing is locked to it), or nothing
  a_host=$(app_host)
  case "$a_host" in
    [0-9]*.[0-9]*.[0-9]*.[0-9]*) printf '%s' "$a_host"; return 0 ;;
  esac
  a_ip=$("${AGENT_DSCACHEUTIL:-dscacheutil}" -q host -a name "$a_host" 2>/dev/null | sed -n 's/^ip_address: *//p' | head -n 1 || true)
  if [ -z "$a_ip" ]; then
    a_ip=$(curl -sS --max-time 5 -o /dev/null -w '%{remote_ip}' "$APP/api/worker/install.sh" 2>/dev/null || true)
  fi
  case "$a_ip" in
    [0-9]*.[0-9]*.[0-9]*.[0-9]*) printf '%s' "$a_ip" ;;
  esac
}

pt_run() {  # args...: the pairing helper of the Mac worker's checkout (stdlib only, isolated mode)
  if [ -n "$PT_DIR" ]; then
    python3 -I "$PT_SCRIPT" --data-dir "$PT_DIR" "$@"
  else
    python3 -I "$PT_SCRIPT" "$@"
  fi
}

pair_add() {
  if [ "$DRY" = 1 ]; then
    say "+ python3 -I $PT_SCRIPT add --label '$PT_LABEL' --allow-from $APP_IP${ALLOW_EXTRA:+,$ALLOW_EXTRA} --port $PORT   (token on stdin)"
    return 0
  fi
  set -- add --label "$PT_LABEL" --port "$PORT"
  for a_ip in $APP_IP $(printf '%s' "$ALLOW_EXTRA" | tr ',' ' '); do set -- "$@" --allow-from "$a_ip"; done
  # The issued token goes in on stdin: never in argv, so `ps` cannot show it.
  if ! printf '%s\n' "$token" | pt_run "$@" >"$TMPD/pt.out" 2>&1; then
    fail "Couldn't record the pairing on this Mac ($(tail -n 1 "$TMPD/pt.out" | tr -d '\r')) — nothing was changed."
  fi
  PAIR_ADDED=1
  note "Paired: only this app's token opens port $PORT (revoke it with: python3 $PT_SCRIPT revoke '$PT_LABEL')"
  fw=${AGENT_SOCKETFILTERFW:-/usr/libexec/ApplicationFirewall/socketfilterfw}
  if "$fw" --getglobalstate 2>/dev/null | grep -qi 'enabled'; then
    note "The macOS firewall is on: if macOS asks to allow incoming connections for Python, click Allow."
  fi
}

pair_rollback() {  # a failed run leaves no pairing behind (best effort)
  if [ "$PAIR_ADDED" = 1 ]; then
    PAIR_ADDED=0
    pt_run revoke "$PT_LABEL" >/dev/null 2>&1 || true
  fi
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

scan_addresses() {  # the address the app should use, best candidate first
  if [ -n "${AGENT_ADVERTISE_URL:-}" ]; then printf '%s\n' "${AGENT_ADVERTISE_URL%/}"; return 0; fi
  if [ -n "$APP" ] && has ip; then
    app_host=$(printf '%s' "$APP" | sed -e 's#^[a-z]*://##' -e 's#[:/].*##')
    src=$(ip route get "$app_host" 2>/dev/null | sed -n 's/.* src \([0-9.]*\).*/\1/p' | head -n 1)
    if [ -n "$src" ]; then printf 'http://%s:%s\n' "$src" "$PORT"; return 0; fi
  fi
  if [ "$OS" = Darwin ]; then
    # The interface that faces the app (`route -n get <app>`), not the first of en0..en2: Wi-Fi may be up while
    # Ethernet is the one that reaches the app.
    if [ -n "$APP" ] && has route; then
      app_host=$(printf '%s' "$APP" | sed -e 's#^[a-z]*://##' -e 's#[:/].*##')
      ifc=$(route -n get "$app_host" 2>/dev/null | sed -n 's/^ *interface: *//p' | head -n 1)
      if [ -n "$ifc" ]; then
        addr=$(ipconfig getifaddr "$ifc" 2>/dev/null || true)
        if [ -n "$addr" ]; then printf 'http://%s:%s\n' "$addr" "$PORT"; return 0; fi
      fi
    fi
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
  limit=$HEALTH_TRIES
  if [ "$MAC_MODE" = pair ] && [ "$PAIR_TRIES" -lt "$limit" ]; then limit=$PAIR_TRIES; fi
  n=0
  while [ "$n" -lt "$limit" ]; do
    if health_ok; then note "The worker answers /health with the issued token"; return 0; fi
    n=$((n + 1))
    if [ "$n" = 10 ]; then note "Still waiting for the worker to start (a fresh image pulls about 1.2 GB)"; fi
    sleep "$SLEEP_SEC"
  done
  if [ "$MAC_MODE" = bundle ]; then
    fail "The worker was installed but never answered on port $PORT — read $BUNDLE_DIR/run/worker.log on that Mac to see why."
  fi
  if [ "$OS" = Darwin ]; then
    fail "This Mac's worker never opened the paired port $PORT — if it was started before it was updated, restart it (make worker-stop worker-start in $NW_REPO); macOS may also be waiting for you to allow incoming connections for Python. Then print a new command in the app."
  fi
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
  if [ "$OS" = Darwin ]; then
    # The native worker has no /v1/models: its /health with the issued token is the probe.
    if ! health_ok; then
      fail "The worker is up but refused the paired token on port $PORT — something else may be answering there: stop it, or run the command again with --port <free port>."
    fi
    note "The worker answers /health with the paired token"
    return 0
  fi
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
    if [ "$MAC_MODE" = bundle ]; then
      report installing "Installing the worker files into $BUNDLE_DIR"
      fetch_bundle
      install_bundle_files
      write_bundle_env
      ensure_bundle_env
    else
      report installing "Pairing with this Mac's worker"
      if [ "$BUNDLE_REFRESH" = 1 ]; then bundle_refresh; fi
    fi
    pair_add
  fi

  step "Starting the worker"
  if [ "$OS" = Linux ]; then
    report starting "Starting the worker on port $PORT"
    start_linux
  elif [ "$MAC_MODE" = bundle ]; then
    report starting "Starting the worker under launchd"
    write_launch_agent
  else
    report starting "Opening the paired port $PORT on this Mac's worker"
    note "Nothing to start: this Mac's own worker opens port $PORT for paired apps by itself (within 5 seconds)"
  fi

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
    if [ "$OS" = Darwin ]; then
      fail "The app can't reach this worker at $url — the pairing is locked to ${APP_IP:-the app}${ALLOW_EXTRA:+,$ALLOW_EXTRA}, so if the app connects to this Mac from another address, run the command again with --allow-from <that address>; otherwise open port $PORT in this Mac's firewall and check both machines are on the same network."
    fi
    fail "$(app_msg "The app can't reach this worker at $url — open port $PORT on this machine's firewall, or check that both machines are on the same network.")"
  fi
  say ""
  say "Worker ready: $url"
  if [ "$MAC_MODE" = bundle ]; then
    say "It is in the app's list now. The worker lives in $BUNDLE_DIR and starts at every login."
    say "Remove it any time: run this script with --uninstall --app $APP"
  elif [ "$OS" = Darwin ]; then
    say "It is in the app's list now. This Mac's own app and worker were not changed."
    say "Remove this pairing any time: python3 $PT_SCRIPT revoke '$PT_LABEL'   (or run this script with --uninstall --app $APP)"
  else
    say "It is in the app's list now. Keep $REPO/worker/cuda — it holds the token and the model cache."
  fi
}

# --- uninstall ------------------------------------------------------------------------------------------------
uninstall_pairing() {  # a Mac: list the paired apps, or remove this app's entry
  PT_SCRIPT="${NW_REPO:-$REPO}/worker/paired_tokens.py"
  if [ ! -f "$PT_SCRIPT" ] || ! has python3; then
    say "No pairing helper found in ${NW_REPO:-$REPO}/worker — no paired apps to remove."
    return 0
  fi
  PT_DIR=${AGENT_WORKER_DATA_DIR:-$(sed -n 's/^WORKER_DATA_DIR=//p' "${NW_REPO:-$REPO}/.env" 2>/dev/null | tail -n 1 | tr -d '"' || true)}
  if [ -z "$APP" ]; then
    say "Paired apps on this Mac (add --app <the app's URL> to remove one):"
    pt_run list || true
    return 0
  fi
  PT_LABEL="$(app_host) ($APP)"
  if pt_run revoke "$PT_LABEL"; then say "Removed this app's pairing. The Mac's own worker was not stopped."; else say "That app wasn't paired here."; fi
}

uninstall_bundle() {  # the worker this agent installed into ~/.whisper-asr
  BUNDLE_DIR="$HOME/.whisper-asr"
  PT_SCRIPT="$BUNDLE_DIR/worker/paired_tokens.py"
  PT_DIR="$BUNDLE_DIR/data"
  if [ -z "$APP" ]; then
    say "Paired apps on this Mac (add --app <the app's URL> to remove one):"
    if has python3 && [ -f "$PT_SCRIPT" ]; then pt_run list || true; fi
    say "Nothing was removed."
    return 0
  fi
  PT_LABEL="$(app_host) ($APP)"
  if ! has python3 || [ ! -f "$PT_SCRIPT" ]; then
    say "Python 3 or the pairing helper is missing, so I can't tell which apps are paired. Nothing was removed."
    return 0
  fi
  if ! pt_run revoke "$PT_LABEL" >/dev/null 2>&1; then
    say "That app isn't paired here. Nothing was removed (the worker keeps running)."
    return 0
  fi
  say "Removed this app's pairing."
  left=$(pt_run list 2>/dev/null | sed -n 's/^\([0-9][0-9]*\) paired app.*/\1/p' | head -n 1)
  case "$left" in ''|*[!0-9]*) left=0 ;; esac
  if [ "$left" -gt 0 ]; then
    say "$left other app(s) are still paired, so the worker stays installed and running."
    return 0
  fi
  plist=$(plist_path)
  "${AGENT_LAUNCHCTL:-launchctl}" bootout "gui/$(id -u)/$PLIST_LABEL" >/dev/null 2>&1 || true
  rm -f "$plist"
  say "Stopped the worker and removed its LaunchAgent."
  rm -rf "$BUNDLE_DIR/worker" "$BUNDLE_DIR/.env" "$BUNDLE_DIR/BUNDLE_VERSION" "$BUNDLE_DIR/.agent-installed" "$BUNDLE_DIR/run"
  if [ "$PURGE" = 1 ]; then
    rm -rf "$BUNDLE_DIR/.worker-env" "$BUNDLE_DIR/data"
    say "Deleted the worker's Python environment and data folder (--purge). Models in ~/.lmstudio / ~/Library stay."
  else
    say "Kept the Python environment ($BUNDLE_DIR/.worker-env) and the data folder (add --purge to delete them). Models stay."
  fi
  rmdir "$BUNDLE_DIR" 2>/dev/null || true
  say "Done. Nothing else on this machine was changed."
}

do_uninstall() {
  if [ "$OS" = Darwin ] && [ -f "$HOME/.whisper-asr/.agent-installed" ]; then
    uninstall_bundle
    return 0
  fi
  if [ "$OS" = Darwin ]; then find_native_worker; fi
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
    # Pairing: remove only this app's entry (never stops or changes the Mac's own worker).
    uninstall_pairing
    # Only a worker THIS agent started (run/agent-worker.pid) is ever stopped. run/worker.pid is the Mac app's own
    # supervised worker: never read, never killed here.
    pidf="$REPO/run/agent-worker.pid"
    if [ -f "$pidf" ]; then
      w_pid=$(cat "$pidf" 2>/dev/null || true)
      case "$w_pid" in ''|*[!0-9]*) w_pid="" ;; esac
      w_cmd=""
      if [ -n "$w_pid" ]; then w_cmd=$("${AGENT_PS:-ps}" -o command= -p "$w_pid" 2>/dev/null || true); fi
      case "$w_cmd" in
        *worker.py*) kill "$w_pid" 2>/dev/null || true; say "Stopped the worker process this agent started." ;;
        *) say "The worker this agent started is no longer running." ;;
      esac
      rm -f "$pidf"
    else
      say "No worker started by this agent was found, so nothing was stopped (the Mac app's own worker is never touched)."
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
if [ "$OS" = Linux ] && detect_repo; then
  resume_token=$(sed -n 's/^WORKER_TOKEN=//p' "$REPO/worker/cuda/.env" 2>/dev/null | tail -n 1 | tr -d '"' || true)
fi
REPO=""

do_install
