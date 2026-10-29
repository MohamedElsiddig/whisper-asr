#!/bin/bash
# G1-S4 code review W1/W4: install.sh's signing guard and install lock, against a temp DICTATE_APPS_DIR with
# stand-in bundles (a shell script as the executable). A codesign wrapper reports a certificate-signed designated
# requirement for bundles carrying Contents/Resources/fake-leaf (no keychain); everything else is the real codesign.
# Never touches ~/Applications, never launches anything. (test_install.sh covers the basic paths and rollbacks.)
set -euo pipefail

T="$(mktemp -d "${TMPDIR:-/tmp}/wd-install-review.XXXXXX")"
trap 'rm -rf "$T"' EXIT
HERE="$(cd "$(dirname "$0")" && pwd)"
INSTALL="$HERE/install.sh"
APPS="$T/Applications"
DEST="$APPS/Whisper Dictate.app"
LOCK="$APPS/.Whisper Dictate.install.lock"
pass=0; fail=0
ok() { if eval "$2"; then pass=$((pass + 1)); echo "  ok    $1"; else fail=$((fail + 1)); echo "  FAIL  $1"; sed 's/^/        /' "$T/out"; fi; }

mkdir -p "$T/leafcs"
cat > "$T/leafcs/codesign" <<'EOF'
#!/bin/sh
last=""; for a in "$@"; do last="$a"; done
if [ "$1" = -d ] && [ "$2" = -r- ] && [ -f "$last/Contents/Resources/fake-leaf" ]; then
  echo "designated => identifier \"local.whisper-asr.dictate\" and certificate leaf = H\"$(cat "$last/Contents/Resources/fake-leaf")\""
  exit 0
fi
exec /usr/bin/codesign "$@"
EOF
chmod +x "$T/leafcs/codesign"
export PATH="$T/leafcs:$PATH"

# <dir>/Whisper Dictate.app with source-hash $2 and, when given, fake certificate leaf $3.
bundle() {
  local app="$1/Whisper Dictate.app"
  rm -rf "$app"; mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
  printf '#!/bin/sh\necho "Whisper Dictate test (%s)"\n' "$2" > "$app/Contents/MacOS/WhisperDictate"
  chmod +x "$app/Contents/MacOS/WhisperDictate"
  plutil -create xml1 "$app/Contents/Info.plist"
  plutil -insert CFBundleIdentifier -string local.whisper-asr.dictate "$app/Contents/Info.plist"
  plutil -insert CFBundleExecutable -string WhisperDictate "$app/Contents/Info.plist"
  plutil -insert CFBundlePackageType -string APPL "$app/Contents/Info.plist"
  echo "$2" > "$app/Contents/Resources/source-hash"
  [[ -n "${3:-}" ]] && echo "$3" > "$app/Contents/Resources/fake-leaf"
  codesign -s - --force --identifier local.whisper-asr.dictate "$app" 2>/dev/null
}
run() { DICTATE_APP_SRC="$1/Whisper Dictate.app" DICTATE_APPS_DIR="$APPS" "${@:2}" bash "$INSTALL" > "$T/out" 2>&1; }
installed() { cat "$DEST/Contents/Resources/source-hash"; }
leftovers() { find "$APPS" -maxdepth 1 \( -name '*.tmp.*' -o -name '*.old.*' \) | grep -q .; }
LEAF1=1111111111111111111111111111111111111111; LEAF2=2222222222222222222222222222222222222222

echo "install.sh (review W1: signing)"
bundle "$T/c1" c1 "$LEAF1"
ok "a certificate-signed build installs" 'run "$T/c1" && [[ "$(installed)" == c1 ]] && grep -q "certificate leaf" "$T/out"'
bundle "$T/adhoc" adhoc
ok "ad-hoc over certificate-signed is refused" '! run "$T/adhoc" && grep -q "DICTATE_ALLOW_ADHOC=1" "$T/out" && [[ "$(installed)" == c1 ]] && ! leftovers'
ok "…unless DICTATE_ALLOW_ADHOC=1 (with a warning)" 'run "$T/adhoc" env DICTATE_ALLOW_ADHOC=1 && grep -q "WARNING DICTATE_ALLOW_ADHOC" "$T/out" && [[ "$(installed)" == adhoc ]]'
ok "certificate-signed over ad-hoc is fine" 'run "$T/c1" && [[ "$(installed)" == c1 ]] && ! grep -q WARNING "$T/out"'
bundle "$T/c2" c2 "$LEAF2"
ok "a changed certificate installs with a warning" 'run "$T/c2" && grep -q "signing certificate changed" "$T/out" && [[ "$(installed)" == c2 ]]'

echo "install.sh (review W4: lock and swap)"
mkdir -p "$LOCK"; echo $$ > "$LOCK/pid"
bundle "$T/c3" c3 "$LEAF2"
ok "a live install lock blocks (bounded wait)" '! run "$T/c3" env DICTATE_LOCK_WAIT=1 && grep -q "still holds" "$T/out" && [[ "$(installed)" == c2 ]]'
ok "…and is not removed by the waiting install" '[[ "$(cat "$LOCK/pid")" == $$ ]]'
sh -c 'exit 0' & dead=$!; wait $dead
echo "$dead" > "$LOCK/pid"
ok "a dead holder's lock is taken over" 'run "$T/c3" && [[ "$(installed)" == c3 ]]'
ok "the lock is released after the install" '[[ ! -e "$LOCK" ]]'
ok "a bad DICTATE_LOCK_WAIT is refused" '! run "$T/c3" env DICTATE_LOCK_WAIT=soon && grep -q "number of seconds" "$T/out"'

# The second rename fails (dying between the renames looks the same to the EXIT trap): the old app comes back.
mkdir -p "$T/mvbin"
printf '#!/bin/sh\ncase "$1" in *.tmp.*) exit 1 ;; esac\nexec /bin/mv "$@"\n' > "$T/mvbin/mv"
chmod +x "$T/mvbin/mv"
bundle "$T/c4" c4 "$LEAF2"
ok "a failed second rename puts the previous app back" '! run "$T/c4" env PATH="$T/mvbin:$PATH" && grep -q "previous app is back" "$T/out" && [[ "$(installed)" == c3 ]] && codesign --verify --strict "$DEST"'
ok "…with nothing left behind and the lock released" '! leftovers && [[ ! -e "$LOCK" ]]'

# $DEST reappearing between the renames (another copy): never moved into, never deleted; the old app is kept.
cat > "$T/mvbin/mv" <<EOF
#!/bin/sh
/bin/mv "\$@" || exit 1
case "\$1" in "$DEST") mkdir -p "$DEST/Contents" && echo intruder > "$DEST/Contents/intruder" ;; esac
EOF
bundle "$T/c5" c5 "$LEAF2"
ok "a target that reappears is left alone (no nesting)" '! run "$T/c5" env PATH="$T/mvbin:$PATH" && grep -q "appeared during the install" "$T/out" && [[ -f "$DEST/Contents/intruder" && ! -e "$DEST/Whisper Dictate.app.tmp."* ]]'
ok "…and the previous app is kept beside it" 'ls -d "$APPS"/"Whisper Dictate.app.old."* >/dev/null 2>&1 && grep -q "previous app was kept" "$T/out"'

echo "$pass passed, $fail failed"
[[ $fail -eq 0 ]]
