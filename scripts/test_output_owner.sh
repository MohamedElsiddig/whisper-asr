#!/bin/sh
# Tests for scripts/output-owner.sh (BUG-13). Scratch HOME and .env only; the Docker repair tests run only when a
# docker CLI and the image are present and mount the scratch folder alone.   sh scripts/test_output_owner.sh
set -u
SRC=$(cd "$(dirname "$0")" && pwd)/output-owner.sh
T=$(mktemp -d "${TMPDIR:-/tmp}/output-owner-test.XXXXXX")
T=$(cd "$T" && pwd -P)
trap 'rm -rf "$T"' EXIT
PASS=0; FAIL=0; SKIP=0
check() { if eval "$2"; then PASS=$((PASS+1)); echo "ok   $1"; else FAIL=$((FAIL+1)); echo "FAIL $1"; fi; }
skip() { SKIP=$((SKIP+1)); echo "SKIPPED $1"; }
H="$T/home"
IMG=${FIX_IMAGE:-python:3.13-slim}
mkdir -p "$H"
# The script is Linux-only work (Docker Desktop hides ownership on a Mac): pretend Linux so the suite runs on both
# machines; the one Mac case below sets OWNER_UNAME=Darwin itself.
export OWNER_UNAME=${OWNER_UNAME:-Linux}

HOME="$H" OWNER_ENV_FILE="$T/env" sh "$SRC" init 2>/dev/null
check "init creates the folder as the user" '[ -d "$H/Downloads/whisper-asr" ] && [ "$(stat -c %u "$H/Downloads/whisper-asr" 2>/dev/null || stat -f %u "$H/Downloads/whisper-asr")" = "$(id -u)" ]'
if [ "$(id -u)" != 0 ]; then
  check "init writes APP_UID/APP_GID on Linux" 'grep -qx "APP_UID=$(id -u)" "$T/env" && grep -qx "APP_GID=$(id -g)" "$T/env"'
  printf 'APP_UID=4242\n' > "$T/env2"
  OWNER_ENV_FILE="$T/env2" HOME="$H" sh "$SRC" init 2>/dev/null
  check "init never overwrites an APP_UID the owner set" 'grep -qx "APP_UID=4242" "$T/env2" && [ "$(grep -c ^APP_UID= "$T/env2")" = 1 ]'
  printf 'WORKER_TOKEN=abc' > "$T/env4"      # no trailing newline
  OWNER_ENV_FILE="$T/env4" HOME="$H" sh "$SRC" init 2>/dev/null
  check "init keeps a last line without a newline intact" 'grep -qx "WORKER_TOKEN=abc" "$T/env4" && grep -qx "APP_UID=$(id -u)" "$T/env4"'
else
  skip "init/.env tests (running as root)"
fi
printf 'KEEP=1\n' > "$T/env3"; before=$(cksum < "$T/env3")
OWNER_ENV_FILE="$T/env3" OWNER_UNAME=Darwin HOME="$H" sh "$SRC" init
check "Mac: .env untouched (same content hash)" '[ "$(cksum < "$T/env3")" = "$before" ]'
mkdir -p "$H/Documents" "$H/.ssh" "$H/Downloads/other"
check "fix refuses /" '! sh "$SRC" fix / 2>/dev/null'
check "fix refuses /etc (even with --yes)" '! sh "$SRC" fix --yes /etc 2>/dev/null'
check "fix refuses \$HOME/Documents (even with --yes)" '! HOME="$H" sh "$SRC" fix --yes "$H/Documents" 2>/dev/null'
check "fix refuses \$HOME/.ssh (even with --yes)" '! HOME="$H" sh "$SRC" fix --yes "$H/.ssh" 2>/dev/null'
check "fix refuses \$HOME and \$HOME/Downloads" '! HOME="$H" sh "$SRC" fix --yes "$H" 2>/dev/null && ! HOME="$H" sh "$SRC" fix --yes "$H/Downloads" 2>/dev/null'
mkdir -p "$H/Documents/proj"
check "fix refuses a folder not named whisper-asr without --yes" '! HOME="$H" sh "$SRC" fix "$H/Documents/proj" 2>&1 | grep -q "^ok"'
mkdir -p "$H/Documents/whisper-asr"
check "fix refuses a whisper-asr folder elsewhere without --yes" '! HOME="$H" sh "$SRC" fix "$H/Documents/whisper-asr" 2>&1 | grep -q "^ok"'
check "fix refuses a missing folder" '! sh "$SRC" fix "$T/nope" 2>/dev/null'
check "usage on no argument" '! sh "$SRC" 2>/dev/null'

if [ "$(uname -s)" = Darwin ]; then
  skip "Docker repair tests (Docker Desktop on a Mac never creates root-owned files)"
elif command -v docker >/dev/null 2>&1 && docker image inspect "$IMG" >/dev/null 2>&1 && [ "$(id -u)" != 0 ]; then
  D="$H/Downloads/whisper-asr"
  docker run --rm --network none -v "$D:/w" "$IMG" sh -c 'mkdir -p /w/sub && echo x > /w/sub/f.html'
  check "scratch folder is root-owned before the repair" '[ -n "$(find "$D" ! -user "$(id -u)" 2>/dev/null)" ]'
  HOME="$H" sh "$SRC" fix "$D" >/dev/null
  check "fix chowns every folder and file to the user" '[ -z "$(find "$D" ! -user "$(id -u)" -o ! -group "$(id -g)")" ] && [ -f "$D/sub/f.html" ]'
  docker run --rm --network none -v "$H/Downloads/other:/w" "$IMG" sh -c 'echo x > /w/f'
  HOME="$H" sh "$SRC" fix --yes "$H/Downloads/other" >/dev/null
  check "fix --yes repairs another folder under home" '[ -z "$(find "$H/Downloads/other" ! -user "$(id -u)")" ]'
else
  skip "docker repair tests (no docker/image, or root)"
fi
echo "$PASS passed, $FAIL failed, $SKIP skipped"; [ "$FAIL" = 0 ]
