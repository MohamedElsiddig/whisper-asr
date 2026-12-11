#!/bin/bash
# G1-S4: build "Whisper Dictate.app" (the real menu-bar app) from Sources/{DictateCore,DictateDevices,
# DictateTestSupport,WhisperDictate} with the Command Line Tools' swiftc only (Swift 6 language mode, static
# libraries linked into one self-contained executable), Info.plist via plutil, AppIcon.icns drawn by the binary
# (--render-app-icon) + /usr/bin/iconutil, hardened runtime + the audio-input entitlement, signed with the login
# keychain's "Whisper Dictate Local" identity (designated requirement = bundle id + that certificate, the same as
# the spike's, so the Microphone and Accessibility grants carry over), else ad-hoc with a warning.
# Output: dictate/mac/build.noindex/app/Whisper Dictate.app — never the spike's dictate/mac/build.noindex/Whisper Dictate.app.
# Installs nothing and never launches the app (install.sh copies it to ~/Applications).
#   dictate/mac/build.sh [--out <dir>] [--force]   skipped when the bundle's sealed source hash is current
#   dictate/mac/build.sh --print-hash              the source hash (install.sh / the installer compare it)
#   dictate/mac/build.sh --print-sign-id           the identity a build would sign with ("-" = ad-hoc), by the same
#                                                  pick rule (worker/dictate-install-mac.sh tests exactly that key)
# Env: DICTATE_SIGN_ID (a SHA-1 or identity name; "-" forces ad-hoc; default the "Whisper Dictate Local" identity,
#      pinned by SHA-1 — with several of that name, the one the installed app carries), DICTATE_SWIFTC (default
#      swiftc), DICTATE_ICONUTIL (default /usr/bin/iconutil), DICTATE_APPS_DIR (where the installed app is looked up),
#      DICTATE_SECURITY (default security; tests stub it), DICTATE_SIGN_DEADLINE_SEC (unset = no limit; the console
#      installer sets it: a codesign still waiting on an unanswered keychain dialog after that many seconds is
#      stopped and the build fails with the one-time fix instead of hanging the helper's action).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/build.noindex/app"
FORCE=0
PRINT_HASH=0
PRINT_SIGN=0
while [[ $# -gt 0 ]]; do
  case "$1" in
    --force) FORCE=1; shift ;;
    --print-hash) PRINT_HASH=1; shift ;;
    --print-sign-id) PRINT_SIGN=1; shift ;;
    --out) [[ -n "${2:-}" ]] || { echo "build: --out needs a directory" >&2; exit 2; }
           mkdir -p "$2"; OUT="$(cd "$2" && pwd)"; shift 2 ;;
    *) echo "build: unknown argument $1 (use --out <dir>, --force, --print-hash, --print-sign-id)" >&2; exit 2 ;;
  esac
done

NAME="Whisper Dictate"
EXE_NAME="WhisperDictate"
BUNDLE_ID="local.whisper-asr.dictate"        # = the spike's: TCC keys the grants on it (+ the certificate)
VERSION="0.3.0"                              # paired clients report mac/<this> (read from the bundle at run time)
MIN_OS="27.0"                                # macOS 27 APIs (AVAudioInputNode.withAudioUnit, throwing installTap)
SWIFTC="${DICTATE_SWIFTC:-swiftc}"
MODULES=(DictateCore DictateDevices DictateUI DictateTestSupport DictateConsole WhisperDictate)

list() { find "$HERE/Sources/$1" -name '*.swift' | LC_ALL=C sort; }
SOURCES=()
for m in "${MODULES[@]}"; do while IFS= read -r f; do SOURCES+=("$f"); done < <(list "$m"); done
# The hash covers this script and every source (path + content), so a renamed or moved file rebuilds too.
HASH="$( { cat "$HERE/build.sh"; for f in "${SOURCES[@]}"; do echo "${f#"$HERE"/}"; cat "$f"; done; } | shasum -a 256 | cut -d' ' -f1)"
if [[ $PRINT_HASH == 1 ]]; then echo "$HASH"; exit 0; fi

APP="$OUT/$NAME.app"
EXE="$APP/Contents/MacOS/$EXE_NAME"
STAMP="$APP/Contents/Resources/source-hash"
INSTALLED="${DICTATE_APPS_DIR:-$HOME/Applications}/$NAME.app"
leaf() { { codesign -d -r- "$1" 2>/dev/null || true; } | sed -n 's/.*certificate leaf = H"\([0-9a-fA-F]*\)".*/\1/p' | tr 'A-F' 'a-f'; }

# The signing identity, pinned by its SHA-1 (codesign refuses an ambiguous name). SIGN_ID "-" = ad-hoc;
# WANT_LEAF = the certificate hash the bundle must carry ("" for ad-hoc).
SECURITY="${DICTATE_SECURITY:-security}"
identities() { "$SECURITY" find-identity -p codesigning 2>/dev/null | awk -v n="\"$1\"" 'index($0, n) {print tolower($2)}' | sort -u; }
SIGN_NOTE=""
if [[ "${DICTATE_SIGN_ID:-}" == "-" ]]; then
  SIGN_ID=-; SIGN_NOTE="ad-hoc signing (DICTATE_SIGN_ID=-)"
elif [[ "${DICTATE_SIGN_ID:-}" =~ ^[0-9a-fA-F]{40}$ ]]; then
  SIGN_ID="$(echo "$DICTATE_SIGN_ID" | tr 'A-F' 'a-f')"; SIGN_NOTE="signing with $SIGN_ID (DICTATE_SIGN_ID)"
else
  label="${DICTATE_SIGN_ID:-Whisper Dictate Local}"
  found=(); while IFS= read -r h; do [[ -n "$h" ]] && found+=("$h"); done < <(identities "$label")
  if [[ ${#found[@]} -eq 0 && -n "${DICTATE_SIGN_ID:-}" ]]; then
    echo "build: no codesigning identity named \"$label\" in the keychain (DICTATE_SIGN_ID)" >&2; exit 1
  elif [[ ${#found[@]} -eq 0 ]]; then
    SIGN_ID=-
    SIGN_NOTE="WARNING no \"Whisper Dictate Local\" identity in the login keychain — ad-hoc signing: macOS forgets the Microphone and Accessibility permissions on every rebuild"
  else
    SIGN_ID="${found[0]}"
    if [[ ${#found[@]} -gt 1 ]]; then
      # Several certificates with that name: keep the one the installed app (or the last build) carries.
      for pick in "$(leaf "$INSTALLED")" "$(leaf "$APP")"; do
        for h in "${found[@]}"; do [[ -n "$pick" && "$h" == "$pick" ]] && { SIGN_ID="$h"; break 2; }; done
      done
      echo "build: WARNING ${#found[@]} identities are named \"$label\" (${found[*]}); using $SIGN_ID" >&2
    fi
    SIGN_NOTE="signing with $label ($SIGN_ID)"
  fi
fi
WANT_LEAF=""; [[ "$SIGN_ID" != "-" ]] && WANT_LEAF="$SIGN_ID"
if [[ $PRINT_SIGN == 1 ]]; then echo "$SIGN_ID"; exit 0; fi

# Up to date = same sources AND signed the way this build would sign it (an ad-hoc bundle is re-signed once the
# identity exists; a different certificate is rebuilt), like the helper launcher's install_launcher.
if [[ $FORCE == 0 && -x "$EXE" && "$(cat "$STAMP" 2>/dev/null)" == "$HASH" ]] && codesign --verify --strict "$APP" 2>/dev/null; then
  have_leaf="$(leaf "$APP")"
  if [[ "$have_leaf" == "$WANT_LEAF" ]]; then
    echo "build: up to date ($HASH) — $APP (use --force to rebuild)"
    exit 0
  fi
  echo "build: sources unchanged but signed ${have_leaf:-ad-hoc}, want ${WANT_LEAF:-ad-hoc} — rebuilding"
fi

[[ "$(uname -m)" == arm64 ]] || { echo "build: this Mac is $(uname -m); Whisper Dictate is built for Apple silicon (arm64) only" >&2; exit 1; }
command -v "$SWIFTC" >/dev/null || { echo "build: swiftc not found (install the Command Line Tools: xcode-select --install)" >&2; exit 1; }

TARGET="arm64-apple-macos$MIN_OS"
WORK="$OUT/.work"
rm -rf "$WORK" "$APP"
mkdir -p "$WORK" "$APP/Contents/MacOS" "$APP/Contents/Resources"
COMMON=(-swift-version 6 -target "$TARGET" -parse-as-library -O -I "$WORK")
FRAMEWORKS=(-framework AppKit -framework AVFoundation -framework CoreAudio -framework Carbon
            -framework ApplicationServices -framework Network -framework SwiftUI -framework EventKit)

# Static libraries: one executable, no dylibs in the bundle to sign or to find at run time.
libs=()
for m in DictateCore DictateDevices DictateUI DictateTestSupport DictateConsole; do
  files=(); while IFS= read -r f; do files+=("$f"); done < <(list "$m")
  echo "build: $m (${#files[@]} files, Swift 6)"
  "$SWIFTC" "${COMMON[@]}" -module-name "$m" -emit-library -static -emit-module \
    -emit-module-path "$WORK/$m.swiftmodule" "${files[@]}" -o "$WORK/lib$m.a"
  libs+=("$WORK/lib$m.a")
done
files=(); while IFS= read -r f; do files+=("$f"); done < <(list WhisperDictate)
echo "build: $EXE_NAME (${#files[@]} files, Swift 6)"
"$SWIFTC" "${COMMON[@]}" -module-name "$EXE_NAME" "${FRAMEWORKS[@]}" "${files[@]}" "${libs[@]}" -o "$EXE"

# App icon: the binary renders the Voice-bars tile offscreen (no window, no status item, no prompt).
ICONSET="$("$EXE" --render-app-icon "$WORK")"
"${DICTATE_ICONUTIL:-/usr/bin/iconutil}" -c icns -o "$APP/Contents/Resources/AppIcon.icns" "$ICONSET"

PL="$APP/Contents/Info.plist"
plutil -create xml1 "$PL"
plutil -insert CFBundleIdentifier -string "$BUNDLE_ID" "$PL"
plutil -insert CFBundleName -string "$NAME" "$PL"
plutil -insert CFBundleDisplayName -string "$NAME" "$PL"
plutil -insert CFBundleExecutable -string "$EXE_NAME" "$PL"
plutil -insert CFBundleIconFile -string "AppIcon" "$PL"
plutil -insert CFBundlePackageType -string "APPL" "$PL"
plutil -insert CFBundleShortVersionString -string "$VERSION" "$PL"
# Build time as the build number: always above the spike's "1", so LaunchServices prefers this copy for
# `open -b` when both are registered.
plutil -insert CFBundleVersion -string "$(date -u +%Y%m%d%H%M)" "$PL"
plutil -insert CFBundleInfoDictionaryVersion -string "6.0" "$PL"
plutil -insert LSMinimumSystemVersion -string "$MIN_OS" "$PL"
plutil -insert LSUIElement -bool true "$PL"
plutil -insert NSHighResolutionCapable -bool true "$PL"
plutil -insert NSMicrophoneUsageDescription -string "Whisper Dictate records your voice while you hold or toggle the dictation shortcut, and sends it to your own Whisper ASR app to type the text." "$PL"
plutil -insert NSAudioCaptureUsageDescription -string "Whisper Dictate records the other side of a call you choose to record." "$PL"
plutil -insert NSCalendarsFullAccessUsageDescription -string "Whisper Dictate reads the event happening now to name your call recording." "$PL"
plutil -insert NSLocalNetworkUsageDescription -string "Whisper Dictate sends your dictation to the Whisper ASR server on your local network." "$PL"
# APP_URL may be plain http on the LAN (http://192.168.1.50:8010, http://gpu-laptop:8010); ATS stays on elsewhere.
plutil -insert NSAppTransportSecurity -dictionary "$PL"
plutil -insert NSAppTransportSecurity.NSAllowsLocalNetworking -bool true "$PL"
plutil -lint "$PL" >/dev/null
echo "$HASH" > "$STAMP"     # sealed by the signature below; install.sh reads it to skip an unchanged copy

ENT="$WORK/entitlements.plist"
plutil -create xml1 "$ENT"
plutil -insert 'com\.apple\.security\.device\.audio-input' -bool true "$ENT"
plutil -insert 'com\.apple\.security\.personal-information\.calendars' -bool true "$ENT"
plutil -lint "$ENT" >/dev/null

if [[ "$SIGN_NOTE" == WARNING* ]]; then echo "build: $SIGN_NOTE" >&2; else echo "build: $SIGN_NOTE"; fi
# From the console (DICTATE_SIGN_DEADLINE_SEC set), a keychain dialog nobody answers must not hang the build forever.
# "Allow" only covers one signature — the installer's pre-check may already have used it — so the fix is "Always Allow".
sign_app() {
  local deadline="${DICTATE_SIGN_DEADLINE_SEC:-}"
  if [[ -z "$deadline" ]]; then codesign "$@"; return; fi
  [[ "$deadline" =~ ^[0-9]+$ ]] || { echo "build: DICTATE_SIGN_DEADLINE_SEC must be a number of seconds" >&2; return 2; }
  codesign "$@" &
  local pid=$! ticks=0 rc=0
  while kill -0 "$pid" 2>/dev/null; do
    if [[ $ticks -ge $((deadline * 4)) ]]; then
      kill -TERM "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true
      echo "build: codesign waited ${deadline}s for the keychain — signing needs a one-time approval: run make dictate once in Terminal and choose Always Allow (not Allow) for the Whisper Dictate Local key" >&2
      return 124
    fi
    sleep 0.25; ticks=$((ticks + 1))
  done
  wait "$pid" || rc=$?
  return $rc
}
sign_app -s "$SIGN_ID" --force --options runtime --entitlements "$ENT" --identifier "$BUNDLE_ID" "$APP"
codesign --verify --strict "$APP"
rm -rf "$WORK"

echo "build: ok — $APP"
echo "build: $("$EXE" --version), binary $(stat -f %z "$EXE") bytes, bundle $(du -sk "$APP" | cut -f1) KB, hash $HASH"
codesign -d -r- "$APP" 2>/dev/null | sed -n 's/^designated => /build: designated requirement: /p'
