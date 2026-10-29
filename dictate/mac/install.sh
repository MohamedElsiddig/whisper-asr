#!/bin/bash
# G1-S4: copy the built "Whisper Dictate.app" (build.sh) to ~/Applications atomically — the same pattern as the
# helper launcher's install_launcher (scripts/install-helper-service.sh): one install at a time (mkdir lock + pid),
# copy next to the target, verify the copy (codesign --verify --strict, bundle id, executable, same designated
# requirement as the build), then two renames; the old app is kept until the new one verifies in place, and put
# back if it does not (also when the script dies between the renames). An unchanged app is left alone.
# A certificate-signed install is never replaced by an ad-hoc build (that would reset the Microphone and
# Accessibility grants) unless DICTATE_ALLOW_ADHOC=1; a different certificate is installed with a warning.
# Never launches, quits or registers anything; a running copy keeps its old code until it is quit and reopened.
#   dictate/mac/install.sh            install dictate/mac/build.noindex/app/Whisper Dictate.app
# Env: DICTATE_APP_SRC (the bundle to install), DICTATE_APPS_DIR (default ~/Applications; tests use a temp dir),
#      DICTATE_ALLOW_ADHOC=1 (allow ad-hoc over certificate-signed), DICTATE_LOCK_WAIT (seconds, default 120).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
NAME="Whisper Dictate"
BUNDLE_ID="local.whisper-asr.dictate"
SRC="${DICTATE_APP_SRC:-$HERE/build.noindex/app/$NAME.app}"
APPS_DIR="${DICTATE_APPS_DIR:-$HOME/Applications}"
DEST="$APPS_DIR/$NAME.app"
LOCK="$APPS_DIR/.$NAME.install.lock"
LOCK_WAIT="${DICTATE_LOCK_WAIT:-120}"
[[ $# -eq 0 ]] || { echo "install: no arguments (env: DICTATE_APP_SRC, DICTATE_APPS_DIR, DICTATE_ALLOW_ADHOC)" >&2; exit 2; }
[[ "$LOCK_WAIT" =~ ^[0-9]+$ ]] || { echo "install: DICTATE_LOCK_WAIT must be a number of seconds" >&2; exit 2; }

# A bundle that may be installed or kept: signed and sealed, our bundle id, an executable.
verifies() {
  [[ -x "$1/Contents/MacOS/WhisperDictate" ]] || return 1
  [[ "$(plutil -extract CFBundleIdentifier raw -o - "$1/Contents/Info.plist" 2>/dev/null)" == "$BUNDLE_ID" ]] || return 1
  codesign --verify --strict "$1" 2>/dev/null
}
# Both print "" for anything that is not a signed bundle (never fail: set -e + pipefail would end the script).
requirement() { { codesign -d -r- "$1" 2>/dev/null || true; } | sed -n 's/^designated => //p'; }
leaf() { requirement "$1" | sed -n 's/.*certificate leaf = H"\([0-9a-fA-F]*\)".*/\1/p' | tr 'A-F' 'a-f'; }

tmp="$DEST.tmp.$$"; old="$DEST.old.$$"; locked=0
cleanup() {
  rm -rf "$tmp"
  # Failed or died between the two renames: the previous app goes back, never a missing one. $old is never
  # deleted here (only after a verified swap below), so a surprise at $DEST cannot cost the owner's app.
  if [[ -e "$old" && ! -e "$DEST" ]]; then
    mv "$old" "$DEST" && echo "install: the previous app is back at $DEST" >&2
  elif [[ -e "$old" ]]; then
    echo "install: the previous app was kept at $old" >&2
  fi
  [[ $locked == 1 && "$(cat "$LOCK/pid" 2>/dev/null)" == "$$" ]] && rm -rf "$LOCK"
  return 0
}
trap cleanup EXIT
trap 'exit 130' INT; trap 'exit 143' TERM

verifies "$SRC" || { echo "ERROR install: $SRC is missing or does not verify — run make dictate first" >&2; exit 1; }

mkdir -p "$APPS_DIR"
i=0
while ! mkdir "$LOCK" 2>/dev/null; do          # one install at a time; a dead holder's lock is taken over
  holder="$(cat "$LOCK/pid" 2>/dev/null || true)"
  if [[ -n "$holder" ]] && ! kill -0 "$holder" 2>/dev/null; then rm -rf "$LOCK"; continue; fi
  if [[ -z "$holder" && $i -ge 5 ]]; then rm -rf "$LOCK"; continue; fi   # its holder died before writing a pid
  [[ $i == 0 ]] && echo "install: another install is running (pid ${holder:-?}); waiting for it"
  i=$((i + 1))
  if [[ $i -ge $LOCK_WAIT ]]; then
    echo "ERROR install: another install (pid ${holder:-?}) still holds $LOCK after ${LOCK_WAIT}s" >&2
    exit 1
  fi
  sleep 1
done
echo $$ > "$LOCK/pid"; locked=1

want="$(cat "$SRC/Contents/Resources/source-hash" 2>/dev/null || true)"
if verifies "$DEST" && [[ -n "$want" && "$(cat "$DEST/Contents/Resources/source-hash" 2>/dev/null || true)" == "$want" ]] \
    && [[ "$(requirement "$DEST")" == "$(requirement "$SRC")" ]]; then
  echo "install: up to date — $DEST ($want)"
  exit 0
fi

# W1: keep the grants. An installed certificate-signed app is not replaced by an ad-hoc one.
have_leaf=""; [[ -e "$DEST" ]] && have_leaf="$(leaf "$DEST")"
new_leaf="$(leaf "$SRC")"
if [[ -n "$have_leaf" && -z "$new_leaf" ]]; then
  if [[ "${DICTATE_ALLOW_ADHOC:-}" != 1 ]]; then
    echo "ERROR install: $SRC is ad-hoc signed but the installed app is signed with a certificate;" \
      "installing it would make macOS forget the Microphone and Accessibility permissions." \
      "Rebuild with the Whisper Dictate Local identity (make dictate), or set DICTATE_ALLOW_ADHOC=1." >&2
    exit 1
  fi
  echo "install: WARNING DICTATE_ALLOW_ADHOC=1 — replacing a certificate-signed app with an ad-hoc one" >&2
elif [[ -n "$have_leaf" && -n "$new_leaf" && "$have_leaf" != "$new_leaf" ]]; then
  echo "install: WARNING the signing certificate changed ($have_leaf → $new_leaf): macOS asks for Microphone" \
    "and Accessibility again" >&2
fi

rm -rf "$tmp" "$old"
# ditto keeps the signature, extended attributes and resource forks exactly (cp -R is the fallback).
if command -v ditto >/dev/null 2>&1; then cp_cmd=(ditto); else cp_cmd=(cp -R); fi
"${cp_cmd[@]}" "$SRC" "$tmp" || { echo "ERROR install: could not copy $SRC to $APPS_DIR" >&2; exit 1; }
if ! verifies "$tmp" || [[ "$(requirement "$tmp")" != "$(requirement "$SRC")" ]]; then
  echo "ERROR install: the copy in $APPS_DIR does not verify (codesign --verify --strict); $DEST not changed" >&2
  exit 1
fi
if [[ -e "$DEST" ]] && ! mv "$DEST" "$old"; then
  echo "ERROR install: could not move the installed $DEST aside; not changed" >&2
  exit 1
fi
# mv into an existing directory would nest the new app inside it: the target must be gone here.
if [[ -e "$DEST" ]]; then
  echo "ERROR install: $DEST appeared during the install (another copy?); left it alone" >&2
  exit 1
fi
mv "$tmp" "$DEST" || { echo "ERROR install: could not move the new app into place" >&2; exit 1; }
if ! verifies "$DEST"; then
  rm -rf "$DEST"                                      # ours; cleanup puts the previous app back
  echo "ERROR install: $DEST did not verify after the swap; not installed" >&2
  exit 1
fi
rm -rf "$old"
echo "install: installed $DEST ($("$DEST/Contents/MacOS/WhisperDictate" --version))"
req="$(requirement "$DEST")"
echo "install: designated requirement: $req"
[[ "$req" == *"certificate leaf"* ]] || echo "install: WARNING ad-hoc signed — macOS asks for Microphone and Accessibility again" >&2
if pgrep -f "/$NAME.app/Contents/MacOS/WhisperDictate" >/dev/null 2>&1; then
  echo "install: a Whisper Dictate is running; quit it (menu → Quit) and open the new one: open \"$DEST\""
fi
