#!/bin/sh
# BUG-13: ~/Downloads/whisper-asr (the app's generated documents) must be owned by the logged-in user on Linux, never
# root. Docker Desktop on the Mac hides ownership, so the Mac is left alone.
#
#   output-owner.sh init                 create the folder as you; write APP_UID / APP_GID to .env (Linux, once); warn
#                                        when the folder holds anything not owned by you
#   output-owner.sh fix [--yes] [DIR]    one-time repair: chown -R DIR to you, run in a small Docker container as root
#                                        over that one folder only (default ~/Downloads/whisper-asr); `ls -ln` after.
#                                        DIR must be strictly under your home; anything other than
#                                        ~/Downloads/whisper-asr needs --yes. Never your home, a direct child of it (Documents, .ssh ...),
#                                        ~/Downloads, anything under .ssh/.gnupg, or anything outside your home.
# Env: OWNER_ENV_FILE (default .env), OWNER_UNAME (test hook: pretend `uname -s`).
set -eu
ENV_FILE=${OWNER_ENV_FILE:-.env}
OUT=${HOME}/Downloads/whisper-asr
OS=${OWNER_UNAME:-$(uname -s)}
uid=$(id -u); gid=$(id -g)

set_env() {  # set_env KEY VALUE: add when absent; never overwrite what the owner set; one clean line only
  case "$2" in ''|*[!0-9]*) echo "ERROR $1 must be a number, got '$2'" >&2; exit 1 ;; esac
  grep -q "^$1=" "$ENV_FILE" 2>/dev/null && return 0
  # a last line without a newline would swallow the new key
  if [ -s "$ENV_FILE" ] && [ -n "$(tail -c1 "$ENV_FILE")" ]; then echo >> "$ENV_FILE"; fi
  printf '%s=%s\n' "$1" "$2" >> "$ENV_FILE"
}

foreign() {  # first entry under $1 (incl. itself) not owned by uid:gid
  find "$1" \( ! -user "$uid" -o ! -group "$gid" \) -print 2>/dev/null | head -n 1
}

refuse() { echo "ERROR refusing to touch $1: $2" >&2; exit 1; }

check_target() {  # check_target REALPATH YES
  home=$(cd "$HOME" && pwd -P)
  case "$1" in
    "$home"/*) ;;
    *) refuse "$1" "it is not inside your home folder" ;;
  esac
  rel=${1#"$home"/}
  top=${rel%%/*}
  case "$top" in .ssh|.gnupg|.config|.local|.cache) refuse "$1" "it is inside ~/$top" ;; esac
  [ "$rel" = "$top" ] && [ "$(basename "$1")" != whisper-asr ] && refuse "$1" "a folder directly in your home"
  [ "$rel" = Downloads ] && refuse "$1" "that is your Downloads folder"
  if [ "$1" != "$home/Downloads/whisper-asr" ] && [ "$2" != yes ]; then
    refuse "$1" "it is not ~/Downloads/whisper-asr; add --yes if you really mean this folder"
  fi
}

case "${1:-}" in
init)
  mkdir -p "$OUT"
  [ "$OS" = Darwin ] && exit 0
  [ "$uid" = 0 ] && { echo "note: running as root; APP_UID not set (the app keeps uid 1000)" >&2; exit 0; }
  [ -f "$ENV_FILE" ] || : > "$ENV_FILE"
  set_env APP_UID "$uid"; set_env APP_GID "$gid"
  have=$(sed -n 's/^APP_UID=//p' "$ENV_FILE" | tail -n 1 | tr -d "\"' ")
  [ "$have" = "$uid" ] || echo "warning: .env has APP_UID=$have but you are uid $uid; the folder may not be writable by the app" >&2
  if [ -n "$(foreign "$OUT")" ]; then
    echo "warning: $OUT has files not owned by you (root-owned?). Documents cannot be saved there until you run: make fix-output-owner" >&2
  fi ;;
fix)
  shift
  yes=no; dir=
  for a in "$@"; do
    case "$a" in --yes) yes=yes ;; '') ;; *) dir=$a ;; esac
  done
  [ "$OS" = Darwin ] && { echo "macOS: nothing to do (Docker Desktop hides ownership)"; exit 0; }
  dir=${dir:-$OUT}
  [ -d "$dir" ] || { echo "ERROR $dir is not a folder" >&2; exit 1; }
  real=$(cd "$dir" && pwd -P)
  [ "$uid" = 0 ] && { echo "ERROR run this as your normal user, not root" >&2; exit 1; }
  check_target "$real" "$yes"
  # Only the ownership capabilities, no network, read-only root, only this folder mounted.
  docker run --rm --network none --user 0:0 --cap-drop ALL --cap-add CHOWN --cap-add DAC_OVERRIDE --cap-add FOWNER \
    --security-opt no-new-privileges --read-only --pids-limit 64 \
    -v "$real:/fix" "${FIX_IMAGE:-python:3.13-slim}" chown -R "$uid:$gid" /fix
  ls -ln "$real"
  [ -z "$(foreign "$real")" ] || { echo "ERROR something under $real is still not owned by $uid:$gid" >&2; exit 1; }
  echo "ok: everything under $real is owned by $uid:$gid" ;;
*) echo "usage: $0 init | fix [--yes] [DIR]" >&2; exit 2 ;;
esac
