#!/bin/sh
# G2-S0b: build "Whisper ASR Helper.app", the signed launcher the helper LaunchAgent runs (see Sources/main.swift).
# G1-S3: it carries the Whisper Dictate Voice-bars app icon (AppIcon.icns from the app's AppIcon.swift renderer).
# swiftc from the Command Line Tools only; Info.plist via plutil; signed with the login keychain's
# "Whisper Dictate Local" identity (so the Documents grant survives rebuilds), else ad-hoc with a warning; hardened
# runtime. Installs nothing and never launches the app: scripts/install-helper-service.sh copies it to
# ~/Applications (launchd must exec a binary outside the TCC-protected Documents folder).
#   sh dictate/mac/helper-launcher/build.sh [--out <dir>] [--force]   build <dir>/Whisper ASR Helper.app
#                                                                    (default dictate/mac/build.noindex; skipped when
#                                                                    its recorded source hash is current)
#   sh dictate/mac/helper-launcher/build.sh --print-hash             the source hash (the installer compares it)
# Env: LAUNCHER_SIGN_ID (a codesign identity; "-" forces ad-hoc, e.g. in tests).
set -eu

HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$(cd "$HERE/.." && pwd)/build.noindex
FORCE=0
PRINT_HASH=0
while [ $# -gt 0 ]; do
  case "$1" in
    --force) FORCE=1; shift ;;
    --print-hash) PRINT_HASH=1; shift ;;
    --out) [ -n "${2:-}" ] || { echo "build: --out needs a directory" >&2; exit 2; }
           mkdir -p "$2"; OUT=$(cd "$2" && pwd); shift 2 ;;
    *) echo "build: unknown argument $1 (use --out <dir>, --force, --print-hash)" >&2; exit 2 ;;
  esac
done

NAME="Whisper ASR Helper"
EXE_NAME="WhisperASRHelper"
BUNDLE_ID="local.whisper-asr.helper-launcher"
VERSION="1.0"
MIN_OS="14.0"
SRC="$HERE/Sources/main.swift"
# The app icon: the Whisper Dictate app's own renderer (AppIcon.swift) + a tiny tool, both build-time only. A copy of
# this folder without them (the installer rehearsals copy only build.sh + Sources/) builds without an icon.
ICON_SRC="$HERE/../Sources/WhisperDictate/AppIcon.swift"
ICON_TOOL="$HERE/IconTool/main.swift"
ICON=0; [ -f "$ICON_SRC" ] && [ -f "$ICON_TOOL" ] && ICON=1
if [ "$ICON" = 1 ]; then
  HASH=$(cat "$HERE/build.sh" "$SRC" "$ICON_SRC" "$ICON_TOOL" | shasum -a 256 | cut -d' ' -f1)
else
  HASH=$(cat "$HERE/build.sh" "$SRC" | shasum -a 256 | cut -d' ' -f1)
fi
if [ "$PRINT_HASH" = 1 ]; then echo "$HASH"; exit 0; fi

APP="$OUT/$NAME.app"
EXE="$APP/Contents/MacOS/$EXE_NAME"
STAMP="$APP/Contents/Resources/source-hash"
if [ "$FORCE" = 0 ] && [ -x "$EXE" ] && [ "$(cat "$STAMP" 2>/dev/null)" = "$HASH" ] \
    && codesign --verify --strict "$APP" 2>/dev/null; then
  echo "build: up to date ($HASH) — $APP"
  exit 0
fi

# S4: the binary is arm64-only (the owner's Macs are Apple silicon); say so rather than build something that won't run
[ "$(uname -m)" = arm64 ] || { echo "build: this Mac is $(uname -m); the launcher is built for Apple silicon (arm64) only" >&2; exit 1; }
command -v swiftc >/dev/null || { echo "build: swiftc not found (install the Command Line Tools: xcode-select --install)" >&2; exit 1; }
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
swiftc -O -swift-version 5 -target "arm64-apple-macos$MIN_OS" -module-name "$EXE_NAME" "$SRC" -o "$EXE"
WORK=""
trap 'if [ -n "$WORK" ]; then rm -rf "$WORK"; fi' EXIT     # the icon tool's scratch dir, also on a failed build
if [ "$ICON" = 1 ]; then
  WORK=$(mktemp -d "${TMPDIR:-/tmp}/helper-icon.XXXXXX")
  swiftc -O -swift-version 6 -target "arm64-apple-macos$MIN_OS" -parse-as-library -module-name IconTool \
    "$ICON_TOOL" "$ICON_SRC" -o "$WORK/IconTool"
  ICONSET=$("$WORK/IconTool" "$WORK")
  /usr/bin/iconutil -c icns -o "$APP/Contents/Resources/AppIcon.icns" "$ICONSET"
else
  echo "build: no icon renderer next to this copy (../Sources/WhisperDictate/AppIcon.swift) — building without an app icon"
fi

PL="$APP/Contents/Info.plist"
plutil -create xml1 "$PL"
plutil -insert CFBundleIdentifier -string "$BUNDLE_ID" "$PL"
plutil -insert CFBundleName -string "$NAME" "$PL"
plutil -insert CFBundleDisplayName -string "$NAME" "$PL"
plutil -insert CFBundleExecutable -string "$EXE_NAME" "$PL"
plutil -insert CFBundlePackageType -string "APPL" "$PL"
[ "$ICON" = 1 ] && plutil -insert CFBundleIconFile -string "AppIcon" "$PL"
plutil -insert CFBundleShortVersionString -string "$VERSION" "$PL"
plutil -insert CFBundleVersion -string "1" "$PL"
plutil -insert CFBundleInfoDictionaryVersion -string "6.0" "$PL"
plutil -insert LSMinimumSystemVersion -string "$MIN_OS" "$PL"
plutil -insert LSBackgroundOnly -bool true "$PL"
plutil -insert LSUIElement -bool true "$PL"
plutil -insert NSDocumentsFolderUsageDescription -string "Whisper ASR Helper starts the Whisper ASR host helper from your project folder in Documents at login, so the app can manage the local worker and dictation on this Mac. It reads only that folder." "$PL"
plutil -lint "$PL" >/dev/null
echo "$HASH" > "$STAMP"   # sealed by the signature below; the installer reads it to skip unchanged rebuilds

# The local identity keeps the designated requirement at "bundle id + this certificate", so the Documents grant
# survives rebuilds; ad-hoc signing is a new cdhash each build and macOS asks again (owner, 29 Oct: ad-hoc is OK).
SIGN_ID=${LAUNCHER_SIGN_ID:-$(security find-identity -p codesigning 2>/dev/null | awk '/"Whisper Dictate Local"/ {print $2; exit}')}
if [ -n "$SIGN_ID" ] && [ "$SIGN_ID" != "-" ]; then
  if [ -n "${LAUNCHER_SIGN_ID:-}" ]; then echo "build: signing with $SIGN_ID (LAUNCHER_SIGN_ID)"
  else echo "build: signing with Whisper Dictate Local ($SIGN_ID)"; fi
elif [ "${LAUNCHER_SIGN_ID:-}" = "-" ]; then
  echo "build: ad-hoc signing (LAUNCHER_SIGN_ID=-)"
else
  SIGN_ID=-
  echo "build: WARNING no \"Whisper Dictate Local\" identity in the login keychain — ad-hoc signing:" \
    "macOS forgets the Documents permission on every rebuild and asks again" >&2
fi
codesign -s "$SIGN_ID" --force --options runtime --identifier "$BUNDLE_ID" "$APP"
codesign --verify --strict "$APP"
echo "build: ok — $APP"
echo "build: binary $(stat -f %z "$EXE") bytes, hash $HASH"
