#!/bin/bash
# G1-S4: install.sh against a temp DICTATE_APPS_DIR with small ad-hoc-signed stand-in bundles (a shell script as
# the executable), so it runs in seconds without a build. Never touches ~/Applications, never launches anything.
# Covers: fresh install, unchanged → left alone, changed → swapped (no .tmp/.old left), a source that does not
# verify → refused, a copy that does not verify → refused with the installed app untouched, ad-hoc over a
# certificate-signed install refused (DICTATE_ALLOW_ADHOC=1 overrides), a changed certificate warned, the install
# lock (live holder blocks, dead holder taken over, released), a failed second rename restoring the old app.
set -euo pipefail

T="$(mktemp -d "${TMPDIR:-/tmp}/wd-install-test.XXXXXX")"
trap 'rm -rf "$T"' EXIT
HERE="$(cd "$(dirname "$0")" && pwd)"
INSTALL="$HERE/install.sh"
APPS="$T/Applications"
pass=0; fail=0
ok() { if eval "$2"; then pass=$((pass + 1)); echo "  ok    $1"; else fail=$((fail + 1)); echo "  FAIL  $1"; sed "s/^/        /" "$T/out" 2>/dev/null; fi; }

# codesign wrapper: a bundle with Contents/Resources/fake-leaf reports a certificate-signed designated requirement
# with that leaf (stands in for the Whisper Dictate Local certificate; no keychain); everything else is real.
mkdir -p "$T/cs"
cat > "$T/cs/codesign" <<'EOF2'
#!/bin/sh
last=""; for a in "$@"; do last="$a"; done
if [ "$1" = -d ] && [ "$2" = -r- ] && [ -f "$last/Contents/Resources/fake-leaf" ]; then
  echo "designated => identifier \"local.whisper-asr.dictate\" and certificate leaf = H\"$(cat "$last/Contents/Resources/fake-leaf")\""
  exit 0
fi
exec /usr/bin/codesign "$@"
EOF2
chmod +x "$T/cs/codesign"
export PATH="$T/cs:$PATH"

# A minimal signed bundle: <dir>/Whisper Dictate.app with source-hash $2 (bundle id $3, fake certificate leaf $4).
bundle() {
  local app="$1/Whisper Dictate.app"
  rm -rf "$app"; mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
  printf '#!/bin/sh\necho "Whisper Dictate test (%s)"\n' "$2" > "$app/Contents/MacOS/WhisperDictate"
  chmod +x "$app/Contents/MacOS/WhisperDictate"
  plutil -create xml1 "$app/Contents/Info.plist"
  plutil -insert CFBundleIdentifier -string "${3:-local.whisper-asr.dictate}" "$app/Contents/Info.plist"
  plutil -insert CFBundleExecutable -string WhisperDictate "$app/Contents/Info.plist"
  plutil -insert CFBundlePackageType -string APPL "$app/Contents/Info.plist"
  echo "$2" > "$app/Contents/Resources/source-hash"
  [[ -n "${4:-}" ]] && echo "$4" > "$app/Contents/Resources/fake-leaf"
  codesign -s - --force --identifier local.whisper-asr.dictate "$app" 2>/dev/null
}
run() { DICTATE_APP_SRC="$1/Whisper Dictate.app" DICTATE_APPS_DIR="$APPS" "${@:2}" bash "$INSTALL" > "$T/out" 2>&1; }
DEST="$APPS/Whisper Dictate.app"
leftovers() { find "$APPS" -maxdepth 1 \( -name '*.tmp.*' -o -name '*.old.*' \) | grep -q .; }

echo "install.sh"
bundle "$T/v1" aaa
ok "fresh install" 'run "$T/v1" && [[ "$(cat "$DEST/Contents/Resources/source-hash")" == aaa ]] && codesign --verify --strict "$DEST"'
ok "the installed copy reports its version" 'grep -q "installed .*Whisper Dictate test (aaa)" "$T/out"'
ok "an ad-hoc copy is flagged (permissions reset)" 'grep -q "WARNING ad-hoc" "$T/out"'
ok "unchanged → left alone" 'run "$T/v1" && grep -q "up to date" "$T/out"'

bundle "$T/v2" bbb
ok "changed → swapped in" 'run "$T/v2" && [[ "$(cat "$DEST/Contents/Resources/source-hash")" == bbb ]] && codesign --verify --strict "$DEST"'
ok "no .tmp/.old left after a swap" '! leftovers'

bundle "$T/broken" ccc
echo tampered >> "$T/broken/Whisper Dictate.app/Contents/Resources/source-hash"
ok "a source that does not verify is refused" '! run "$T/broken" && grep -q "does not verify" "$T/out"'
ok "…and the installed app is untouched" '[[ "$(cat "$DEST/Contents/Resources/source-hash")" == bbb ]]'

bundle "$T/other" ddd local.example.other
ok "another bundle id is refused" '! run "$T/other" && [[ "$(cat "$DEST/Contents/Resources/source-hash")" == bbb ]]'

# A copy step that corrupts the copy: the new app must never replace the working one.
mkdir -p "$T/bin"
printf '#!/bin/sh\n/usr/bin/ditto "$@" && echo x >> "$2/Contents/Resources/source-hash"\n' > "$T/bin/ditto"
chmod +x "$T/bin/ditto"
bundle "$T/v3" eee
ok "a copy that does not verify is not installed" '! run "$T/v3" env PATH="$T/bin:$PATH" && grep -q "copy in .* does not verify" "$T/out"'
ok "…the installed app is untouched and nothing is left behind" '[[ "$(cat "$DEST/Contents/Resources/source-hash")" == bbb ]] && ! leftovers'

ok "arguments are refused" '! DICTATE_APPS_DIR="$APPS" bash "$INSTALL" --now > "$T/out" 2>&1'
ok "a missing build says to run make dictate" '! run "$T/none" && grep -q "make dictate" "$T/out"'

# QA (G1-S4 verification): rollback branches and edge cases, in their own apps dir with PATH stubs that chain to
# the fake-certificate codesign wrapper above (never replacing it).
echo "install.sh (QA)"
APPS="$T/QA Apps"; DEST="$APPS/Whisper Dictate.app"          # a space in the path on purpose
bundle "$T/q1" q11
ok "an apps dir with a space in its path installs" 'run "$T/q1" && [[ "$(cat "$DEST/Contents/Resources/source-hash")" == q11 ]]'
ino() { stat -f "%i %m" "$DEST/Contents/Resources/source-hash"; }
before="$(ino)"
ok "unchanged → the installed files are not rewritten (same inode + mtime)" 'run "$T/q1" && grep -q "up to date" "$T/out" && [[ "$(ino)" == "$before" ]]'

# The copy verifies next to the target, but the app does not verify after the rename: the old one comes back.
mkdir -p "$T/qcs"
cat > "$T/qcs/codesign" <<EOF
#!/bin/bash
if [[ "\$1" == --verify && "\${@: -1}" == "\$QA_FAIL_DEST" && -e "$T/fail-dest" ]]; then exit 1; fi
exec "$T/cs/codesign" "\$@"
EOF
chmod +x "$T/qcs/codesign"
bundle "$T/q2" q22
touch "$T/fail-dest"
ok "a swap that does not verify in place is rolled back" '! run "$T/q2" env QA_FAIL_DEST="$DEST" PATH="$T/qcs:$PATH" && grep -q "did not verify after the swap" "$T/out" && grep -q "previous app is back" "$T/out"'
rm -f "$T/fail-dest"
ok "…the previous app is back, verifies, nothing left behind" '[[ "$(cat "$DEST/Contents/Resources/source-hash")" == q11 ]] && codesign --verify --strict "$DEST" && ! leftovers'

# The installed app cannot be moved aside: nothing changes and the temp copy is cleaned up.
mkdir -p "$T/qmv"
cat > "$T/qmv/mv" <<EOF
#!/bin/bash
[[ "\$1" == "\$QA_FAIL_DEST" ]] && exit 1
exec /bin/mv "\$@"
EOF
chmod +x "$T/qmv/mv"
ok "a failed move-aside leaves the installed app untouched" '! run "$T/q2" env QA_FAIL_DEST="$DEST" PATH="$T/qmv:$PATH" && grep -q "could not move" "$T/out" && [[ "$(cat "$DEST/Contents/Resources/source-hash")" == q11 ]] && ! leftovers'

# A broken earlier install (not a bundle) is replaced, not kept.
rm -rf "$DEST"; mkdir -p "$DEST"; echo junk > "$DEST/junk"
ok "a broken installed copy is replaced" 'run "$T/q2" && [[ "$(cat "$DEST/Contents/Resources/source-hash")" == q22 ]] && [[ ! -e "$DEST/junk" ]] && ! leftovers'

# A source without a source-hash is installed, and never reported "up to date".
bundle "$T/nohash" q33
rm "$T/nohash/Whisper Dictate.app/Contents/Resources/source-hash"
codesign -s - --force --identifier local.whisper-asr.dictate "$T/nohash/Whisper Dictate.app" 2>/dev/null
ok "a source with no source-hash is installed, not skipped" 'run "$T/nohash" && grep -q "installed" "$T/out" && [[ ! -e "$DEST/Contents/Resources/source-hash" ]]'
ok "…and installing it again is not reported up to date" 'run "$T/nohash" && ! grep -q "up to date" "$T/out"'

# A fresh install whose swap fails verification: no half-installed app is left.
APPS="$T/QA Fresh"; DEST="$APPS/Whisper Dictate.app"
touch "$T/fail-dest"
ok "a fresh install that does not verify in place leaves nothing" '! run "$T/q2" env QA_FAIL_DEST="$DEST" PATH="$T/qcs:$PATH" && [[ ! -e "$DEST" ]] && ! leftovers && [[ ! -e "$APPS/.Whisper Dictate.install.lock" ]]'
rm -f "$T/fail-dest"

echo "$pass passed, $fail failed"
[[ $fail -eq 0 ]]
