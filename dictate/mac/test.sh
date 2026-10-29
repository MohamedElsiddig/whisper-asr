#!/bin/bash
# Whisper Dictate (macOS) — build DictateCore + its tests with the Command Line Tools' swiftc (Swift 6 language
# mode, strict concurrency) and run them with Swift Testing. Nothing is installed: Testing.framework and the
# testing macro plugin ship with the CLT. Output goes to dictate/mac/build/test/ (git-ignored).
# No microphone, no Accessibility, no display, no TCC prompt; the only network is 127.0.0.1 (in-process fake app).
#   dictate/mac/test.sh                 build + run every test
#   dictate/mac/test.sh --filter Take   only tests whose name matches (Swift Testing --filter)
#   REGEN=1 dictate/mac/test.sh         rewrite dictate/testdata/conf-mac-saved.conf from the current code
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/build/test"
MIN_OS="14.0"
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

core=(); while IFS= read -r f; do core+=("$f"); done < <(find "$HERE/Sources/DictateCore" -name '*.swift' | LC_ALL=C sort)
support=(); while IFS= read -r f; do support+=("$f"); done < <(find "$HERE/Sources/DictateTestSupport" -name '*.swift' | LC_ALL=C sort)
tests=(); while IFS= read -r f; do tests+=("$f"); done < <(find "$HERE/Tests/DictateCoreTests" -name '*.swift' | LC_ALL=C sort)

echo "test: building DictateCore (${#core[@]} files, Swift 6)"
swiftc "${COMMON[@]}" -enable-testing -module-name DictateCore -emit-library -emit-module \
  -emit-module-path "$OUT/DictateCore.swiftmodule" -Xlinker -install_name -Xlinker @rpath/libDictateCore.dylib \
  "${core[@]}" -o "$OUT/libDictateCore.dylib"

echo "test: building DictateTestSupport (${#support[@]} files)"
swiftc "${COMMON[@]}" -module-name DictateTestSupport -emit-library -emit-module -I "$OUT" -L "$OUT" -lDictateCore \
  -emit-module-path "$OUT/DictateTestSupport.swiftmodule" -Xlinker -install_name -Xlinker @rpath/libDictateTestSupport.dylib \
  "${support[@]}" -o "$OUT/libDictateTestSupport.dylib"

echo "test: building the test runner (${#tests[@]} files)"
swiftc "${COMMON[@]}" -module-name DictateCoreTests -I "$OUT" -L "$OUT" -lDictateCore -lDictateTestSupport \
  -F "$FW" -framework Testing -plugin-path "$PLUGINS" \
  -Xlinker -rpath -Xlinker "$OUT" -Xlinker -rpath -Xlinker "$FW" -Xlinker -rpath -Xlinker "$INTEROP" \
  "${tests[@]}" -o "$OUT/DictateCoreTests"

echo "test: running"
exec "$OUT/DictateCoreTests" "$@"
