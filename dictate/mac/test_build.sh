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
cp "$HERE/build.sh" "$HERE/zip.sh" "$HERE/Read-me-first.txt" "$T/mac/"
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
ok "first build makes a signed bundle" 'build && codesign --verify --strict "$APP" && [[ $(calls) -eq 6 ]]'
ok "the bundle carries the source hash" '[[ "$(cat "$APP/Contents/Resources/source-hash")" == "$(build --print-hash && cat "$T/out")" ]]'
ok "unchanged → skipped, swiftc not run" 'build && grep -q "up to date" "$T/out" && [[ $(calls) -eq 0 ]]'

h1="$(build --print-hash && cat "$T/out")"
echo "// changed" >> "$T/mac/Sources/DictateCore/Log.swift"
ok "--print-hash follows the sources" '[[ "$(build --print-hash && cat "$T/out")" != "$h1" ]]'
ok "a changed source → rebuilt" 'build && ! grep -q "up to date" "$T/out" && [[ $(calls) -eq 6 ]]'

echo tampered >> "$APP/Contents/Resources/source-hash"
ok "a tampered bundle → rebuilt" 'build && ! grep -q "up to date" "$T/out" && codesign --verify --strict "$APP"'

# W1: the identity this build would use differs from the bundle's (ad-hoc here) → not up to date. The fake SHA-1
# is no real identity, so the rebuild then fails at codesign; only the decision is checked.
ok "signed differently → rebuilt" '! SIGN=0123456789abcdef0123456789abcdef01234567 build; grep -q "signed ad-hoc, want 0123456789abcdef0123456789abcdef01234567 — rebuilding" "$T/out"'
ok "an unknown identity name is an error" '! SIGN="No Such Identity" build && grep -q "no codesigning identity named" "$T/out"'
ok "unknown arguments are refused" '! build --nope && grep -q "unknown argument" "$T/out"'

# G2-S1 fix round: --print-sign-id (the console installer's pre-check signs with exactly this identity) and the
# codesign deadline. A stub `security` lists sample identities (no keychain is read); a codesign wrapper reports a
# certificate leaf for bundles carrying Contents/Resources/fake-leaf and can hang like an unanswered keychain dialog.
echo "build.sh (signing identity, deadline)"
cat > "$T/bin/security" <<'EOF'
#!/bin/sh
cat "$STUB_IDS" 2>/dev/null
echo "     n valid identities found"
EOF
mkdir -p "$T/cs"
cat > "$T/cs/codesign" <<'EOF'
#!/bin/sh
last=""; for a in "$@"; do last="$a"; done
if [ "$1" = -d ] && [ "$2" = -r- ] && [ -f "$last/Contents/Resources/fake-leaf" ]; then
  echo "designated => identifier \"local.whisper-asr.dictate\" and certificate leaf = H\"$(cat "$last/Contents/Resources/fake-leaf")\""
  exit 0
fi
if [ "$1" = -s ] && [ -f "$STUB_HANG" ]; then exec sleep 30; fi
exec /usr/bin/codesign "$@"
EOF
chmod +x "$T/bin/security" "$T/cs/codesign"
A=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa; B=bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
ids() { : > "$T/ids"; for h in "$@"; do echo "  1) $(echo "$h" | tr a-f A-F) \"Whisper Dictate Local\"" >> "$T/ids"; done; }
sid() {  # [SIGN] -> what --print-sign-id prints (stdout only); stderr in $T/err
  STUB_IDS="$T/ids" DICTATE_SECURITY="$T/bin/security" DICTATE_SIGN_ID="${SIGN:-}" DICTATE_APPS_DIR="$T/Applications" \
    PATH="$T/cs:$PATH" bash "$T/mac/build.sh" --print-sign-id 2> "$T/err"
}
ids; ok "--print-sign-id: no identity -> - (ad-hoc), no swiftc" '[[ "$(sid)" == - ]] && [[ $(calls) -eq 0 ]]'
ids "$A"; ok "--print-sign-id: one identity -> its SHA-1 (lower case), no warning" '[[ "$(sid)" == "$A" ]] && ! grep -q WARNING "$T/err"'
ids "$B" "$A"; ok "--print-sign-id: several of that name -> the first, with the duplicate warning" '[[ "$(sid)" == "$A" ]] && grep -q "WARNING 2 identities are named" "$T/err"'
mkdir -p "$T/Applications/Whisper Dictate.app/Contents/Resources"; echo "$B" > "$T/Applications/Whisper Dictate.app/Contents/Resources/fake-leaf"
ok "--print-sign-id: several -> the one the installed app carries (same rule as a build)" '[[ "$(sid)" == "$B" ]] && grep -q "using $B" "$T/err"'
rm -rf "$T/Applications"
ok "--print-sign-id: DICTATE_SIGN_ID=- -> -" '[[ "$(SIGN=- sid)" == - ]]'
ok "--print-sign-id: DICTATE_SIGN_ID=<SHA-1> -> that SHA-1, lower case" '[[ "$(SIGN=$(echo $B | tr a-f A-F) sid)" == "$B" ]]'
ok "--print-sign-id: an unknown identity name fails like a build would" '! SIGN="No Such Identity" sid >/dev/null && grep -q "no codesigning identity named" "$T/err"'

touch "$T/hang"; echo "// deadline" >> "$T/mac/Sources/DictateCore/Log.swift"
start=$(date +%s)
ok "a codesign that waits on the keychain past DICTATE_SIGN_DEADLINE_SEC fails the build with the one-time fix" \
  '! STUB_HANG="$T/hang" DICTATE_SIGN_DEADLINE_SEC=1 PATH="$T/cs:$PATH" build && [[ "$(grep -v "^[[:space:]]*$" "$T/out" | tail -n 1)" == *"codesign waited 1s for the keychain"*"choose Always Allow (not Allow)"* ]]'
ok "…within seconds, not forever" '[[ $(( $(date +%s) - start )) -lt 25 ]]'
rm -f "$T/hang"
ok "with the deadline set and an answering keychain the build signs normally" 'DICTATE_SIGN_DEADLINE_SEC=5 build && codesign --verify --strict "$APP"'
ok "a bad DICTATE_SIGN_DEADLINE_SEC is refused" '! DICTATE_SIGN_DEADLINE_SEC=soon build --force && grep -q "must be a number of seconds" "$T/out"'

# P8.1 item 6 S6: Info.plist and `make dictate-zip` (zip.sh). The stub swiftc/iconutil again; the real keychain is
# never read or signed with (ad-hoc only, DICTATE_ALLOW_ADHOC=1 where a zip is wanted), so the signed-identity path
# is covered by the refusal rule and the codesign checks below, not by a signature from "Whisper Dictate Local".
echo "Info.plist + dictate-zip"
VER="$(sed -n 's/^VERSION="\([0-9.]*\)".*/\1/p' "$HERE/build.sh")"
build --force
ok "Info.plist has NSLocalNetworkUsageDescription" '[[ "$(plutil -extract NSLocalNetworkUsageDescription raw "$APP/Contents/Info.plist")" == *"local network"* ]]'
ok "Info.plist has the call-capture and calendar usage descriptions" \
  '[[ "$(plutil -extract NSAudioCaptureUsageDescription raw "$APP/Contents/Info.plist")" == *"other side of a call"* && "$(plutil -extract NSCalendarsFullAccessUsageDescription raw "$APP/Contents/Info.plist")" == *"event happening now"* ]]'
ok "Info.plist version is 0.3.0 (not the old 0.2.0), build = a timestamp" \
  '[[ "$VER" == 0.3.0 && "$(plutil -extract CFBundleShortVersionString raw "$APP/Contents/Info.plist")" == 0.3.0 && "$(plutil -extract CFBundleVersion raw "$APP/Contents/Info.plist")" =~ ^[0-9]{12}$ ]]'
zip_run() {
  : > "$CALLS"
  STUB_CALLS="$CALLS" DICTATE_SWIFTC="$T/bin/swiftc" DICTATE_ICONUTIL="$T/bin/iconutil" DICTATE_SIGN_ID="${SIGN:--}" \
    DICTATE_APPS_DIR="$T/Applications" DICTATE_DIST="$T/dist" bash "$T/mac/zip.sh" "$@" > "$T/out" 2>&1
}
ok "dictate-zip refuses an ad-hoc signature (DICTATE_SIGN_ID=-), builds nothing, writes no zip" \
  '! zip_run && grep -q "refusing an ad-hoc signature" "$T/out" && [[ $(calls) -eq 0 ]] && ! ls "$T"/dist/*.zip 2>/dev/null'
ok "…also when no identity exists and nothing is forced (the default pick)" \
  '! SIGN= STUB_IDS=/dev/null DICTATE_SECURITY="$T/bin/security" zip_run && grep -q "refusing an ad-hoc signature" "$T/out"'
ok "DICTATE_ALLOW_ADHOC=1 builds an ad-hoc zip with a warning" 'DICTATE_ALLOW_ADHOC=1 zip_run && grep -q "WARNING ad-hoc signed zip" "$T/out" && ls "$T"/dist/Whisper-Dictate-$VER-*.zip >/dev/null'
Z="$(ls "$T"/dist/Whisper-Dictate-*.zip | head -n 1)"
ok "the zip name carries version and build; .sha256 matches" '[[ "$Z" =~ Whisper-Dictate-0\.3\.0-[0-9]{12}\.zip$ ]] && (cd "$T/dist" && shasum -a 256 -c "$(basename "$Z").sha256" >/dev/null)'
mkdir -p "$T/unz"; ditto -x -k "$Z" "$T/unz"
UA="$(ls -d "$T"/unz/*/"Whisper Dictate.app")"
ok "the unzipped app keeps its signature (codesign --verify --strict)" 'codesign --verify --strict "$UA"'
ok "the zip holds only the app and Read me first.txt" '[[ "$(ls "$T"/unz/*/ | sort | tr "\n" "|")" == "Read me first.txt|Whisper Dictate.app|" ]] && grep -q "Open Anyway" "$T"/unz/*/"Read me first.txt"'
ok "no dictate.conf, key, token or real URL inside" \
  '! find "$T/unz" \( -name "*.conf" -o -name ".env" -o -name "*.p12" -o -name "*.pem" \) | grep -q . && ! grep -rIlE "https?://[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+|sk-[A-Za-z0-9]{10}|Bearer |AUTH=" "$T/unz"'
ok "the readme uses placeholder hosts only" '! grep -E "https?://" "$T"/unz/*/"Read me first.txt" | grep -v "gpu-laptop.local"'
rm -rf "$T/dist"

echo "$pass passed, $fail failed"
[[ $fail -eq 0 ]]
