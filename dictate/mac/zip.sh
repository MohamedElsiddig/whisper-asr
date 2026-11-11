#!/bin/bash
# P8.1 item 6 S6: `make dictate-zip` — build.sh, refuse an ad-hoc signature (an ad-hoc build makes macOS forget the
# Microphone/Accessibility/Input Monitoring grants at every update) unless DICTATE_ALLOW_ADHOC=1, verify the
# signature, then pack dist/Whisper-Dictate-<version>-<build>.zip (+ .sha256) with ditto (keeps the signature and
# resource forks). The zip holds only "Whisper Dictate.app" and "Read me first.txt": no config, key or URL.
# Env: DICTATE_ALLOW_ADHOC=1, DICTATE_DIST (output dir, default <repo>/dist), plus everything build.sh reads.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
DIST="${DICTATE_DIST:-$HERE/../../dist}"
NAME="Whisper Dictate"
APP="$HERE/build.noindex/app/$NAME.app"
die() { echo "dictate-zip: $*" >&2; exit 1; }

sid="$(bash "$HERE/build.sh" --print-sign-id)"
if [[ "$sid" == "-" && "${DICTATE_ALLOW_ADHOC:-}" != 1 ]]; then
  die "refusing an ad-hoc signature: create the \"Whisper Dictate Local\" certificate first (or DICTATE_ALLOW_ADHOC=1 for a test zip)"
fi

bash "$HERE/build.sh"
codesign --verify --strict "$APP" || die "the built app fails codesign --verify --strict"
details="$(codesign -dv "$APP" 2>&1 || true)"   # captured: grep -q would SIGPIPE codesign under pipefail
if [[ "$details" == *Signature=adhoc* ]]; then
  [[ "${DICTATE_ALLOW_ADHOC:-}" == 1 ]] || die "the built app is ad-hoc signed; refusing (DICTATE_ALLOW_ADHOC=1 to allow)"
  echo "dictate-zip: WARNING ad-hoc signed zip (DICTATE_ALLOW_ADHOC=1): permissions reset on every update" >&2
fi

VERSION="$(plutil -extract CFBundleShortVersionString raw "$APP/Contents/Info.plist")"
BUILD="$(plutil -extract CFBundleVersion raw "$APP/Contents/Info.plist")"
BASE="Whisper-Dictate-$VERSION-$BUILD"
mkdir -p "$DIST"
DIST="$(cd "$DIST" && pwd)"
STAGE="$(mktemp -d "${TMPDIR:-/tmp}/wd-zip.XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT
mkdir "$STAGE/$BASE"
ditto "$APP" "$STAGE/$BASE/$NAME.app"
cp "$HERE/Read-me-first.txt" "$STAGE/$BASE/Read me first.txt"
codesign --verify --strict "$STAGE/$BASE/$NAME.app" || die "the staged copy lost its signature"

rm -f "$DIST/$BASE.zip" "$DIST/$BASE.zip.sha256"
ditto -c -k --keepParent --sequesterRsrc "$STAGE/$BASE" "$DIST/$BASE.zip"
( cd "$DIST" && shasum -a 256 "$BASE.zip" > "$BASE.zip.sha256" )
echo "dictate-zip: ok — $DIST/$BASE.zip ($(stat -f %z "$DIST/$BASE.zip") bytes)"
cat "$DIST/$BASE.zip.sha256"
