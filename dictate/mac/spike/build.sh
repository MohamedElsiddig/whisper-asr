#!/bin/bash
# G1-S0 spike build: swiftc (Command Line Tools only) → "Whisper Dictate.app" in dictate/mac/build.noindex/,
# Info.plist via plutil, AppIcon.icns drawn by the binary itself (--render-app-icon) + /usr/bin/iconutil,
# ad-hoc signed (codesign -s -, hardened runtime + audio-input entitlement).
# Rebuilds only when the sources or this script change (each ad-hoc rebuild is a new cdhash for TCC);
# pass --force to rebuild anyway. --out <dir> builds elsewhere (e.g. next to a running copy, which must not be
# replaced in place). Installs nothing and never launches the app.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$(cd "$HERE/.." && pwd)/build.noindex"
FORCE=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --force) FORCE=1; shift ;;
    --out) [[ -n "${2:-}" ]] || { echo "build: --out needs a directory" >&2; exit 2; }
           mkdir -p "$2"; OUT="$(cd "$2" && pwd)"; shift 2 ;;
    *) echo "build: unknown argument $1 (use --force, --out <dir>)" >&2; exit 2 ;;
  esac
done
APP="$OUT/Whisper Dictate.app"
EXE="$APP/Contents/MacOS/WhisperDictate"
BUNDLE_ID="local.whisper-asr.dictate"
VERSION="0.0.1-spike"
MIN_OS="14.0"

command -v swiftc >/dev/null || { echo "build: swiftc not found (install the Command Line Tools: xcode-select --install)" >&2; exit 1; }

SOURCES=()
while IFS= read -r f; do SOURCES+=("$f"); done < <(find "$HERE/Sources" -name '*.swift' | LC_ALL=C sort)
HASH="$(cat "$0" "${SOURCES[@]}" | shasum -a 256 | cut -d' ' -f1)"
STAMP="$OUT/.source-hash"

if [[ $FORCE == 0 && -x "$EXE" && -f "$STAMP" && "$(cat "$STAMP")" == "$HASH" ]]; then
  echo "build: up to date ($HASH) — $APP (use --force to rebuild)"
  exit 0
fi

mkdir -p "$OUT"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"

swiftc -O -swift-version 5 -target "arm64-apple-macos$MIN_OS" -module-name WhisperDictate \
  -framework AppKit -framework AVFoundation -framework CoreAudio -framework Carbon \
  -framework ApplicationServices -framework SwiftUI -framework UserNotifications \
  "${SOURCES[@]}" -o "$EXE"

# App icon: the binary renders the Voice-bars tile offscreen (no window, no prompt) into an .iconset.
ICONSET="$("$EXE" --render-app-icon "$OUT")"
/usr/bin/iconutil -c icns -o "$APP/Contents/Resources/AppIcon.icns" "$ICONSET"

PL="$APP/Contents/Info.plist"
plutil -create xml1 "$PL"
plutil -insert CFBundleIdentifier -string "$BUNDLE_ID" "$PL"
plutil -insert CFBundleName -string "Whisper Dictate" "$PL"
plutil -insert CFBundleDisplayName -string "Whisper Dictate" "$PL"
plutil -insert CFBundleExecutable -string "WhisperDictate" "$PL"
plutil -insert CFBundleIconFile -string "AppIcon" "$PL"
plutil -insert CFBundlePackageType -string "APPL" "$PL"
plutil -insert CFBundleShortVersionString -string "$VERSION" "$PL"
plutil -insert CFBundleVersion -string "1" "$PL"
plutil -insert CFBundleInfoDictionaryVersion -string "6.0" "$PL"
plutil -insert LSMinimumSystemVersion -string "$MIN_OS" "$PL"
plutil -insert LSUIElement -bool true "$PL"
plutil -insert NSHighResolutionCapable -bool true "$PL"
plutil -insert NSMicrophoneUsageDescription -string "Whisper Dictate records your voice while you hold or toggle the dictation shortcut, and sends it to your own Whisper ASR app to type the text." "$PL"
plutil -lint "$PL" >/dev/null

ENT="$OUT/entitlements.plist"
plutil -create xml1 "$ENT"
plutil -insert 'com\.apple\.security\.device\.audio-input' -bool true "$ENT"

# Sign with the local "Whisper Dictate Local" identity when the login keychain has it (owner, 29 Oct): the
# designated requirement is then "bundle id + this certificate", so TCC grants survive rebuilds. Else ad-hoc.
SIGN_ID=$(security find-identity -p codesigning 2>/dev/null | awk '/"Whisper Dictate Local"/ {print $2; exit}')
if [ -n "$SIGN_ID" ]; then
  echo "build: signing with Whisper Dictate Local ($SIGN_ID)"
else
  SIGN_ID=-
  echo "build: no Whisper Dictate Local identity — ad-hoc signing (permissions reset on each rebuild)"
fi
codesign -s "$SIGN_ID" --force --options runtime --entitlements "$ENT" --identifier "$BUNDLE_ID" "$APP"
codesign --verify --strict "$APP"
echo "$HASH" > "$STAMP"

echo "build: ok — $APP"
echo "build: binary $(stat -f %z "$EXE") bytes, bundle $(du -sk "$APP" | cut -f1) KB, hash $HASH"
