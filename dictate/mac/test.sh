#!/bin/bash
# Whisper Dictate (macOS) — build DictateCore, DictateDevices (AppKit/AVFoundation/CoreAudio/Carbon) and their
# tests with the Command Line Tools' swiftc (Swift 6 language mode, strict concurrency), run them with Swift
# Testing, then run the WhisperDictate binary's `--self-test` (device layer end to end with fakes). Nothing is
# installed: Testing.framework and the testing macro plugin ship with the CLT. Output goes to
# dictate/mac/build.noindex/test/ (git-ignored; never the spike's build.noindex/Whisper Dictate.app).
# No microphone, no Accessibility, no display, no hot key, no pasteboard, no TCC prompt; the only network is
# 127.0.0.1 (in-process fake app).
#   dictate/mac/test.sh                 build + run every test and the self-test
#   dictate/mac/test.sh --filter Take   only tests whose name matches (Swift Testing --filter; no self-test)
#   REGEN=1 dictate/mac/test.sh         rewrite dictate/testdata/conf-mac-saved.conf from the current code
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/build.noindex/test"
MIN_OS="27.0"                                                   # macOS 27 APIs (withAudioUnit, throwing installTap); same as build.sh
TARGET="arm64-apple-macos$MIN_OS"
[[ "$(uname -m)" == "x86_64" ]] && TARGET="x86_64-apple-macos$MIN_OS"

command -v swiftc >/dev/null || { echo "test: swiftc not found (install the Command Line Tools: xcode-select --install)" >&2; exit 1; }
DEV="$(xcode-select -p 2>/dev/null || echo /Library/Developer/CommandLineTools)"
FW="$DEV/Library/Developer/Frameworks"                         # Testing.framework (CLT layout)
[[ -d "$FW/Testing.framework" ]] || FW="$DEV/Platforms/MacOSX.platform/Developer/Library/Frameworks"   # Xcode layout
INTEROP="$DEV/Library/Developer/usr/lib"                       # lib_TestingInterop.dylib
[[ -d "$INTEROP" ]] || INTEROP="$DEV/Platforms/MacOSX.platform/Developer/usr/lib"
PLUGINS="$DEV/usr/lib/swift/host/plugins/testing"               # libTestingMacros.dylib
[[ -d "$PLUGINS" ]] || PLUGINS="$DEV/Toolchains/XcodeDefault.xctoolchain/usr/lib/swift/host/plugins/testing"
[[ -d "$FW/Testing.framework" ]] || { echo "test: Testing.framework not found under $DEV" >&2; exit 1; }

mkdir -p "$OUT"
COMMON=(-swift-version 6 -target "$TARGET" -parse-as-library -Onone -g)

FRAMEWORKS=(-framework AppKit -framework AVFoundation -framework CoreAudio -framework Carbon -framework ApplicationServices -framework EventKit)
APPFW=("${FRAMEWORKS[@]}" -framework SwiftUI)
list() { find "$1" -name '*.swift' | LC_ALL=C sort; }
core=(); while IFS= read -r f; do core+=("$f"); done < <(list "$HERE/Sources/DictateCore")
devices=(); while IFS= read -r f; do devices+=("$f"); done < <(list "$HERE/Sources/DictateDevices")
ui=(); while IFS= read -r f; do ui+=("$f"); done < <(list "$HERE/Sources/DictateUI")
console=(); while IFS= read -r f; do console+=("$f"); done < <(list "$HERE/Sources/DictateConsole")
support=(); while IFS= read -r f; do support+=("$f"); done < <(list "$HERE/Sources/DictateTestSupport")
tests=(); while IFS= read -r f; do tests+=("$f"); done < <(list "$HERE/Tests/DictateCoreTests")
ctests=(); while IFS= read -r f; do ctests+=("$f"); done < <(list "$HERE/Tests/DictateConsoleTests")
dtests=(); while IFS= read -r f; do dtests+=("$f"); done < <(list "$HERE/Tests/DictateDevicesTests")
uitests=(); while IFS= read -r f; do uitests+=("$f"); done < <(list "$HERE/Tests/DictateUITests")
app=(); while IFS= read -r f; do app+=("$f"); done < <(list "$HERE/Sources/WhisperDictate")

echo "test: building DictateCore (${#core[@]} files, Swift 6)"
swiftc "${COMMON[@]}" -enable-testing -module-name DictateCore -emit-library -emit-module \
  -emit-module-path "$OUT/DictateCore.swiftmodule" -Xlinker -install_name -Xlinker @rpath/libDictateCore.dylib \
  "${core[@]}" -o "$OUT/libDictateCore.dylib"

echo "test: building DictateDevices (${#devices[@]} files, Swift 6)"
swiftc "${COMMON[@]}" -enable-testing -module-name DictateDevices -emit-library -emit-module -I "$OUT" -L "$OUT" -lDictateCore \
  "${FRAMEWORKS[@]}" -emit-module-path "$OUT/DictateDevices.swiftmodule" \
  -Xlinker -install_name -Xlinker @rpath/libDictateDevices.dylib "${devices[@]}" -o "$OUT/libDictateDevices.dylib"

echo "test: building DictateUI (${#ui[@]} files, Swift 6)"
swiftc "${COMMON[@]}" -enable-testing -module-name DictateUI -emit-library -emit-module -I "$OUT" -L "$OUT" -lDictateCore -lDictateDevices \
  "${FRAMEWORKS[@]}" -emit-module-path "$OUT/DictateUI.swiftmodule" \
  -Xlinker -install_name -Xlinker @rpath/libDictateUI.dylib "${ui[@]}" -o "$OUT/libDictateUI.dylib"

echo "test: building DictateTestSupport (${#support[@]} files)"
swiftc "${COMMON[@]}" -module-name DictateTestSupport -emit-library -emit-module -I "$OUT" -L "$OUT" -lDictateCore -lDictateDevices \
  -emit-module-path "$OUT/DictateTestSupport.swiftmodule" -Xlinker -install_name -Xlinker @rpath/libDictateTestSupport.dylib \
  "${support[@]}" -o "$OUT/libDictateTestSupport.dylib"

echo "test: building DictateConsole (${#console[@]} files)"
swiftc "${COMMON[@]}" -enable-testing -module-name DictateConsole -emit-library -emit-module -I "$OUT" -L "$OUT" -lDictateCore \
  -emit-module-path "$OUT/DictateConsole.swiftmodule" -Xlinker -install_name -Xlinker @rpath/libDictateConsole.dylib \
  "${console[@]}" -o "$OUT/libDictateConsole.dylib"

TESTING=(-F "$FW" -framework Testing -plugin-path "$PLUGINS"
         -Xlinker -rpath -Xlinker "$OUT" -Xlinker -rpath -Xlinker "$FW" -Xlinker -rpath -Xlinker "$INTEROP")

echo "test: building the core test runner (${#tests[@]} files)"
swiftc "${COMMON[@]}" -module-name DictateCoreTests -I "$OUT" -L "$OUT" -lDictateCore -lDictateTestSupport \
  "${TESTING[@]}" "${tests[@]}" -o "$OUT/DictateCoreTests"

echo "test: building the devices test runner (${#dtests[@]} files)"
swiftc "${COMMON[@]}" -module-name DictateDevicesTests -I "$OUT" -L "$OUT" -lDictateCore -lDictateDevices -lDictateTestSupport \
  "${FRAMEWORKS[@]}" "${TESTING[@]}" "${dtests[@]}" -o "$OUT/DictateDevicesTests"

echo "test: building the console test runner (${#ctests[@]} files)"
swiftc "${COMMON[@]}" -module-name DictateConsoleTests -I "$OUT" -L "$OUT" -lDictateCore -lDictateConsole -lDictateTestSupport \
  "${TESTING[@]}" "${ctests[@]}" -o "$OUT/DictateConsoleTests"

echo "test: building the UI test runner (${#uitests[@]} files)"
swiftc "${COMMON[@]}" -module-name DictateUITests -I "$OUT" -L "$OUT" -lDictateCore -lDictateDevices -lDictateUI -lDictateTestSupport \
  "${FRAMEWORKS[@]}" "${TESTING[@]}" "${uitests[@]}" -o "$OUT/DictateUITests"

echo "test: building WhisperDictate (${#app[@]} files: the app, --self-test, --render-ui)"
swiftc "${COMMON[@]}" -module-name WhisperDictate -I "$OUT" -L "$OUT" -lDictateCore -lDictateDevices -lDictateUI -lDictateTestSupport -lDictateConsole \
  "${APPFW[@]}" -Xlinker -rpath -Xlinker "$OUT" "${app[@]}" -o "$OUT/WhisperDictate"

# Swift Testing exits 69 when a --filter matches nothing in one runner; that is fine while filtering.
runner() { local rc=0; "$@" || rc=$?; [[ $rc -eq 0 || ( $rc -eq 69 && $# -gt 1 ) ]] || exit $rc; }
echo "test: running the core tests"
runner "$OUT/DictateCoreTests" "$@"
echo "test: running the devices tests"
runner "$OUT/DictateDevicesTests" "$@"
echo "test: running the console tests"
runner "$OUT/DictateConsoleTests" "$@"
echo "test: running the UI tests"
runner "$OUT/DictateUITests" "$@"
if [[ $# -eq 0 ]]; then
  echo "test: running WhisperDictate --self-test"
  "$OUT/WhisperDictate" --self-test
fi
