#!/bin/bash
# G1-S4 review S6: build.sh's skip logic with a stubbed swiftc and iconutil, on a temp copy of build.sh + Sources
# (the real tree and dictate/mac/build.noindex are never touched). Ad-hoc signing (DICTATE_SIGN_ID=-), so no keychain.
# Covers: first build, unchanged → skipped (swiftc not run), a changed source → rebuilt, a tampered bundle →
# rebuilt, a bundle signed differently from what this build would use → rebuilt, --print-hash.
set -euo pipefail

T="$(mktemp -d "${TMPDIR:-/tmp}/wd-build-test.XXXXXX")"
trap 'rm -rf "$T"' EXIT
HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p "$T/mac" "$T/bin"
cp "$HERE/build.sh" "$T/mac/"
cp -R "$HERE/Sources" "$T/mac/Sources"
APP="$T/mac/build.noindex/app/Whisper Dictate.app"
CALLS="$T/swiftc.calls"

# swiftc stub: writes its -o output; the "executable" is a script that answers --render-app-icon and --version.
cat > "$T/bin/swiftc" <<'EOF'
#!/bin/sh
echo call >> "$STUB_CALLS"
out=""; while [ $# -gt 0 ]; do [ "$1" = -o ] && out="$2"; shift; done
case "$out" in
  *.a) : > "$out" ;;
  *) printf '#!/bin/sh\ncase "$1" in --render-app-icon) mkdir -p "$2/AppIcon.iconset"; echo "$2/AppIcon.iconset" ;; --version) echo "Whisper Dictate stub" ;; esac\n' > "$out"
     chmod +x "$out" ;;
esac
EOF
cat > "$T/bin/iconutil" <<'EOF'
#!/bin/sh
while [ $# -gt 0 ]; do [ "$1" = -o ] && : > "$2"; shift; done
EOF
chmod +x "$T/bin/swiftc" "$T/bin/iconutil"

pass=0; fail=0
ok() { if eval "$2"; then pass=$((pass + 1)); echo "  ok    $1"; else fail=$((fail + 1)); echo "  FAIL  $1"; sed 's/^/        /' "$T/out"; fi; }
build() {
  : > "$CALLS"
  STUB_CALLS="$CALLS" DICTATE_SWIFTC="$T/bin/swiftc" DICTATE_ICONUTIL="$T/bin/iconutil" DICTATE_SIGN_ID="${SIGN:--}" \
    DICTATE_APPS_DIR="$T/Applications" bash "$T/mac/build.sh" "$@" > "$T/out" 2>&1
}
calls() { wc -l < "$CALLS" | tr -d ' '; }

echo "build.sh"
ok "first build makes a signed bundle" 'build && codesign --verify --strict "$APP" && [[ $(calls) -eq 5 ]]'
ok "the bundle carries the source hash" '[[ "$(cat "$APP/Contents/Resources/source-hash")" == "$(build --print-hash && cat "$T/out")" ]]'
ok "unchanged → skipped, swiftc not run" 'build && grep -q "up to date" "$T/out" && [[ $(calls) -eq 0 ]]'

h1="$(build --print-hash && cat "$T/out")"
echo "// changed" >> "$T/mac/Sources/DictateCore/Log.swift"
ok "--print-hash follows the sources" '[[ "$(build --print-hash && cat "$T/out")" != "$h1" ]]'
ok "a changed source → rebuilt" 'build && ! grep -q "up to date" "$T/out" && [[ $(calls) -eq 5 ]]'

echo tampered >> "$APP/Contents/Resources/source-hash"
ok "a tampered bundle → rebuilt" 'build && ! grep -q "up to date" "$T/out" && codesign --verify --strict "$APP"'

# W1: the identity this build would use differs from the bundle's (ad-hoc here) → not up to date. The fake SHA-1
# is no real identity, so the rebuild then fails at codesign; only the decision is checked.
ok "signed differently → rebuilt" '! SIGN=0123456789abcdef0123456789abcdef01234567 build; grep -q "signed ad-hoc, want 0123456789abcdef0123456789abcdef01234567 — rebuilding" "$T/out"'
ok "an unknown identity name is an error" '! SIGN="No Such Identity" build && grep -q "no codesigning identity named" "$T/out"'
ok "unknown arguments are refused" '! build --nope && grep -q "unknown argument" "$T/out"'

echo "$pass passed, $fail failed"
[[ $fail -eq 0 ]]
