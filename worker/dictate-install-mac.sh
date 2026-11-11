#!/bin/sh
# Whisper Dictate installer for macOS (P8 G2-S1). Runs on the HOST, called by worker/host-helper.sh one step at a
# time — the same CLI and step-loop contract as the Linux worker/dictate-install.sh (which is not used on a Mac):
#   sh worker/dictate-install-mac.sh step <mode> <step>   one installer step (the helper's step loop)
#   sh worker/dictate-install-mac.sh status               one JSON line for run/helper/dictate.json
#   sh worker/dictate-install-mac.sh start                open the installed app (LaunchServices)
#   sh worker/dictate-install-mac.sh stop                 stop it
#   sh worker/dictate-install-mac.sh layout               print the paths (debugging)
# Modes: enable | turn_off | uninstall | set_shortcuts | set_autostart | open | open_settings.
# Steps (helper `steps_for` on Darwin, app host.py MAC_STEPS):
#   enable:        toolchain build app shortcuts autostart start permission
#   turn_off:      stop shortcuts autostart          uninstall: stop app shortcuts autostart settings
#   set_shortcuts: shortcuts   set_autostart: autostart   open: open_app   open_settings: open
#
# Rules this script keeps (owner, P8 plan + decisions #55e):
# - Never launches or quits the owner's app unless the action itself is Start / Open app / Turn off / Remove:
#   `status` only reads files and the process table, and the Launch at login agent is written, never bootstrapped
#   (RunAtLoad would launch the app now; launchd loads the plist at the next login).
# - Never triggers a TCC or "install developer tools" prompt itself: the app is only started through LaunchServices
#   (`open`), so its own Microphone/Accessibility requests are billed to the app, never to this script; the
#   permission state is read from the app's ~/.local/state/whisper-asr/permissions.json (only while its pid is the
#   running app), never probed; swiftc/python3 are never run unless the Command Line Tools are really there (their
#   /usr/bin shims would open the install dialog), and `xcode-select --install` is printed, never run. The one
#   prompt a build CAN raise is the keychain's "codesign wants to sign using key" for the Whisper Dictate Local
#   identity (not TCC): `build` first signs a scratch file under a deadline and stops with the one-time fix
#   (`make dictate` in Terminal → Always Allow) instead of hanging behind an unanswered dialog.
# - shortcuts.json is MERGED, never replaced (the app writes it too — Settings → Shortcuts, Shortcut Mode, the #59
#   single keys `RightMeta`/`Fn`/`RightAlt`): keys this script does not own are kept, and an Enable with no pair in
#   the request keeps the chords already in the file. An unchanged file is not rewritten.
# - The rebuild is skipped when the installed app's sealed source hash is the checkout's (an ad-hoc rebuild would
#   reset the TCC grants; dictate/mac/install.sh is the only thing that swaps the bundle, verified and atomically).
# - Only ~/Library/LaunchAgents/local.whisper-asr.dictate.plist is ever written or removed; the helper's own agent
#   (local.whisper-asr.helper) is never touched.
# Every step is idempotent; nothing already done is rolled back when a step fails (the helper marks it failed and
# shows the last "ERROR …" line). Retry re-runs the whole action.
# Test hooks (tests stub every one; a test never touches ~/Applications, ~/Library/LaunchAgents or launchd):
#   HOME / XDG_CONFIG_HOME / XDG_STATE_HOME   every file this script reads or writes
#   DICTATE_APPS_DIR      where the app is installed (default ~/Applications; install.sh/build.sh read it too)
#   DICTATE_MAC_SRC       the dictate/mac checkout (default <repo>/dictate/mac)
#   DICTATE_BUILD_SH / DICTATE_INSTALL_SH   the build and install scripts (default <src>/build.sh, <src>/install.sh)
#   DICTATE_LAUNCHCTL / DICTATE_OPEN / DICTATE_PGREP / DICTATE_PLUTIL / DICTATE_OSASCRIPT / DICTATE_XCODE_SELECT
#   DICTATE_CODESIGN / DICTATE_SIGN_CHECK_SEC (default 20) — the signing pre-check; DICTATE_SECURITY (read by
#   build.sh --print-sign-id); DICTATE_SIGN_DEADLINE_SEC (default 60, passed to build.sh: its own codesign phase gets
#   that deadline). Tests stub codesign and security, or a test could raise the keychain prompt on the owner's screen
#   DICTATE_SWIFTC (also build.sh's) / DICTATE_UNAME_M
#   DICTATE_START_WAIT_SEC (default 10) / DICTATE_STOP_WAIT_SEC (5) / DICTATE_PERMISSIONS_WAIT_SEC (5)
# Request values arrive as environment (worker/host-helper.sh): DICTATE_APP_URL, DICTATE_AUTOSTART,
# DICTATE_REMOVE_SETTINGS, DICTATE_SHORTCUT_MODE, DICTATE_CHORD_DICTATE / DICTATE_CHORD_TRANSLATE (only when the
# request carried a pair), DICTATE_SETTINGS_PANE (open_settings: microphone | accessibility | input_monitoring).
# Each is checked against a fixed whitelist here before it reaches a file; none is ever put into a command line.
set -u
LC_ALL=C   # this shell only

ROOT=$(cd "$(dirname "$0")/.." && pwd)
[ -n "${HOME:-}" ] || { echo "HOME is not set" >&2; exit 2; }

NAME="Whisper Dictate"
BUNDLE_ID="local.whisper-asr.dictate"
AGENT_LABEL="local.whisper-asr.dictate"        # never the helper's local.whisper-asr.helper
MAC_SRC="${DICTATE_MAC_SRC:-$ROOT/dictate/mac}"
BUILD_SH="${DICTATE_BUILD_SH:-$MAC_SRC/build.sh}"
INSTALL_SH="${DICTATE_INSTALL_SH:-$MAC_SRC/install.sh}"
APPS_DIR="${DICTATE_APPS_DIR:-$HOME/Applications}"
DEST="$APPS_DIR/$NAME.app"
EXE="$DEST/Contents/MacOS/WhisperDictate"
INSTALL_LOCK="$APPS_DIR/.$NAME.install.lock"   # dictate/mac/install.sh's lock
AGENTS_DIR="$HOME/Library/LaunchAgents"
AGENT="$AGENTS_DIR/$AGENT_LABEL.plist"
CONF_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
STATE_HOME="${XDG_STATE_HOME:-$HOME/.local/state}"
CONF="$CONF_HOME/whisper-asr/dictate.conf"
CONF_EXAMPLE="$MAC_SRC/dictate.conf.example"
STATE="$STATE_HOME/whisper-asr"
SHORTCUTS="$STATE/shortcuts.json"
PERMS="$STATE/permissions.json"
LOGF="$STATE/dictate.log"

LAUNCHCTL="${DICTATE_LAUNCHCTL:-launchctl}"
OPEN="${DICTATE_OPEN:-/usr/bin/open}"
PGREP="${DICTATE_PGREP:-pgrep}"
CODESIGN="${DICTATE_CODESIGN:-codesign}"
SIGN_CHECK_SEC="${DICTATE_SIGN_CHECK_SEC:-20}"
PLUTIL="${DICTATE_PLUTIL:-plutil}"
OSA="${DICTATE_OSASCRIPT:-/usr/bin/osascript}"
XCSELECT="${DICTATE_XCODE_SELECT:-xcode-select}"
START_WAIT="${DICTATE_START_WAIT_SEC:-10}"
STOP_WAIT="${DICTATE_STOP_WAIT_SEC:-5}"
PERM_WAIT="${DICTATE_PERMISSIONS_WAIT_SEC:-5}"

# Owner decision 4 (29 Oct): ⌃⌥D / ⌃⌥T on the Mac, stored in the Linux grammar (Meta = ⌘, Alt = ⌥).
DEFAULT_D="Ctrl+Alt+D"
DEFAULT_T="Ctrl+Alt+T"
DEFAULT_E="Ctrl+Alt+E"                   # P8.1 item 3: Edit selection (the app's Chord.defaultEdit)
DEFAULT_A="Ctrl+Alt+A"                   # P8.1 item 4: Ask assistant (the app's Chord.defaultAssistant)
DEFAULT_SHORTCUT_MODE=toggle
# The same sentence as app/src/whisper_app/host.py CHORD_CLASH and worker/dictate-install.sh.
CHORD_CLASH="That combination is already used by Dictate/Translate — choose another."
TRANSLATE_TARGETS="en ar fr es de it pt nl tr ru uk pl fa ur hi zh ja ko he sv id cs ro el vi th"
DEFAULT_TRANSLATE_TARGET=en

CHORD_D=${DICTATE_CHORD_DICTATE:-}
CHORD_T=${DICTATE_CHORD_TRANSLATE:-}
if [ -n "${DICTATE_CHORD_DICTATE+set}" ]; then CHORD_D_SET=1; else CHORD_D_SET=0; fi
if [ -n "${DICTATE_CHORD_TRANSLATE+set}" ]; then CHORD_T_SET=1; else CHORD_T_SET=0; fi
APP_URL=${DICTATE_APP_URL:-}
WANT_AUTOSTART=${DICTATE_AUTOSTART:-1}
REMOVE_SETTINGS=${DICTATE_REMOVE_SETTINGS:-0}
MODE=""; STEP=""

# --- output ---
# The helper turns the last line containing ERROR into the action's error text: failures go out as
# "ERROR <what and where>" and nothing else prints that word.
note() { echo "$*"; }
die() { echo "ERROR $*" >&2; exit 1; }

pretty() {  # /Users/you/x -> ~/x (the copy the card shows)
  case "$1" in
    "$HOME"/*) printf '~%s' "${1#"$HOME"}" ;;
    *) printf '%s' "$1" ;;
  esac
}

wrote_error() { echo "Couldn't write $(pretty "$1") — the folder is read-only. Nothing else was changed."; }

ensure_dir() {
  mkdir -p "$1" 2>/dev/null && [ -w "$1" ] && return 0
  die "$(wrote_error "$1")"
}

ensure_state() {  # ~/.local/state/whisper-asr: created 0700 (the app's own files live there)
  [ -d "$STATE" ] || { mkdir -p "${STATE%/*}" 2>/dev/null; mkdir -m 700 "$STATE" 2>/dev/null; }
  ensure_dir "$STATE"
}

write_text() {  # path mode content (atomic, one trailing newline; never readable by others while written)
  _old_mask=$(umask)
  umask 077
  _wt="$1.tmp.$$"
  if ! printf '%s\n' "$3" > "$_wt" 2>/dev/null; then rm -f "$_wt" 2>/dev/null; die "$(wrote_error "$1")"; fi
  chmod "$2" "$_wt" 2>/dev/null || true
  if ! mv -f "$_wt" "$1" 2>/dev/null; then rm -f "$_wt" 2>/dev/null; die "$(wrote_error "$1")"; fi
  umask "$_old_mask"
  return 0
}

jclean() { printf '%s' "$1" | tr -d '"\\' | tr -d '\000-\037'; }
jstr() { if [ -n "${1:-}" ]; then printf '"%s"' "$(jclean "$1")"; else printf null; fi; }
jbool() { if [ "$1" = 1 ]; then printf true; else printf false; fi; }

xml_escape() { printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'; }

valid_app_url() {  # the same shape the app validates (APP_URL_RE)
  case "${1:-}" in http://*|https://*) ;; *) return 1 ;; esac
  case "$1" in *[!abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.:/-]*) return 1 ;; esac
  [ "${#1}" -ge 10 ] && [ "${#1}" -le 80 ]
}

# --- dictate.conf (read with the app's own parser, see JXA below; written only by the first-Enable seed) ---
seed_config() {  # only when there is no config yet: never overwrite PASSWORD / APP_URL / the owner's choices
  if [ -f "$CONF" ]; then
    chmod 600 "$CONF" 2>/dev/null || true
    note "kept the existing $(pretty "$CONF") (mode 0600)"
    return 0
  fi
  [ -f "$CONF_EXAMPLE" ] || die "Couldn't seed $(pretty "$CONF") — $(pretty "$CONF_EXAMPLE") is missing."
  ensure_dir "${CONF%/*}"
  _body=$(cat "$CONF_EXAMPLE")
  if [ -n "$APP_URL" ]; then
    _body=$(printf '%s\n' "$_body" | sed "s|^APP_URL=.*|APP_URL=$APP_URL|")
  fi
  write_text "$CONF" 0600 "$_body"
  note "seeded $(pretty "$CONF") (mode 0600)"
}

# --- the installed app ---
plist_value() {  # bundle key -> the Info.plist string ("" when absent)
  "$PLUTIL" -extract "$2" raw -o - "$1/Contents/Info.plist" 2>/dev/null || true
}

installed() {  # the app bundle is there: our bundle id and an executable (codesign is install.sh's job)
  [ -x "$EXE" ] && [ "$(plist_value "$DEST" CFBundleIdentifier)" = "$BUNDLE_ID" ]
}

installed_hash() { cat "$DEST/Contents/Resources/source-hash" 2>/dev/null || true; }

source_hash() {  # the checkout's source hash (build.sh --print-hash: shasum only, never swiftc)
  [ -f "$BUILD_SH" ] || return 0
  bash "$BUILD_SH" --print-hash 2>/dev/null | tail -n 1
}

app_current() {  # 0 when the installed app was built from exactly these sources (no rebuild, grants kept)
  installed || return 1
  _ih=$(installed_hash); _sh=$(source_hash)
  [ -n "$_ih" ] && [ "$_ih" = "$_sh" ]
}

re_escape() { printf '%s' "$1" | sed 's/[][\\.*^$+?(){}|]/\\&/g'; }
EXE_RE="^$(re_escape "$EXE")( |\$)"   # its own command line (a relaunch adds arguments), never a mention of it

app_pids() {  # the running installed app's pids: one pgrep (status runs every 5 s)
  "$PGREP" -f "$EXE_RE" 2>/dev/null || true
}

running_pid() { app_pids | head -n 1; }

# --- the Command Line Tools ---
toolchain_ok() {  # 0 when swiftc can run without the "install developer tools" dialog; sets TOOLCHAIN_WHY
  TOOLCHAIN_WHY=""
  if [ "${DICTATE_UNAME_M:-$(uname -m)}" != arm64 ]; then
    TOOLCHAIN_WHY="this Mac is ${DICTATE_UNAME_M:-$(uname -m)}; Whisper Dictate is built for Apple silicon only"
    return 1
  fi
  if [ -n "${DICTATE_SWIFTC:-}" ]; then
    command -v "$DICTATE_SWIFTC" >/dev/null 2>&1 && return 0
    TOOLCHAIN_WHY="$DICTATE_SWIFTC not found"
    return 1
  fi
  # Never `command -v swiftc`: /usr/bin/swiftc is a shim that exists without the tools and opens the install
  # dialog when run. The developer dir must really hold a swiftc.
  _dev=$("$XCSELECT" -p 2>/dev/null) || _dev=""
  if [ -n "$_dev" ] && { [ -x "$_dev/usr/bin/swiftc" ] || [ -x "$_dev/Toolchains/XcodeDefault.xctoolchain/usr/bin/swiftc" ]; }; then
    return 0
  fi
  TOOLCHAIN_WHY="the Command Line Tools are not installed — run xcode-select --install in Terminal, then Enable again"
  return 1
}

# --- shortcuts (macOS rules; host.py valid_chord(platform="darwin") and Chord.swift are the other copies) ---
# Grammar: the Linux one (1-4 of Meta Ctrl Alt Shift + one of A-Z 0-9 F1-F24 Print Pause ScrollLock; a lone F-key,
# Print, Pause or ScrollLock), plus the Mac rules: ⌥ or ⌥⇧ alone is refused by macOS 15+, a Mac keyboard has no
# F21–F24, ⇧ alone is typing, ⌘ / ⌘⇧ + a key is a standard Mac shortcut (⌘V is how the app pastes). The #59 single
# keys RightMeta / Fn / RightAlt are accepted (stored in that spelling).
single_key() {  # value -> SINGLE (canonical spelling); 1 when it is not a single key
  case "$(printf '%s' "${1:-}" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//' | tr 'A-Z' 'a-z')" in
    rightmeta) SINGLE=RightMeta ;; fn) SINGLE=Fn ;; rightalt) SINGLE=RightAlt ;;
    *) SINGLE=""; return 1 ;;
  esac
}

chord_grammar_ok() {
  _c=${1:-}
  [ -n "$_c" ] && [ "${#_c}" -le 40 ] || return 1
  case "$_c" in *[!abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789+]*) return 1 ;; esac
  _lc=$(printf '%s' "$_c" | tr 'A-Z' 'a-z')
  _old_ifs=$IFS; IFS=+; set -- $_lc; IFS=$_old_ifs
  [ $# -ge 1 ] && [ $# -le 5 ] || return 1
  _key=""; _mods=""
  for _part in "$@"; do
    [ -n "$_part" ] || return 1
    case "$_part" in
      meta|ctrl|alt|shift)
        [ -z "$_key" ] || return 1
        case " $_mods " in *" $_part "*) return 1 ;; esac
        _mods="$_mods $_part" ;;
      *)
        [ -z "$_key" ] || return 1
        if [ "${#_part}" = 1 ]; then
          case "$_part" in [abcdefghijklmnopqrstuvwxyz0123456789]) ;; *) return 1 ;; esac
        else
          case "$_part" in f[1-9]|f1[0-9]|f2[0-4]|print|pause|scrolllock) ;; *) return 1 ;; esac
        fi
        _key=$_part ;;
    esac
  done
  [ -n "$_key" ] || return 1
  [ -n "$_mods" ] && return 0
  case "$_key" in f[1-9]|f1[0-9]|f2[0-4]|print|pause|scrolllock) return 0 ;; esac
  return 1
}

chord_display() {  # chord -> ⌃⌥⇧⌘ + key (Apple order), e.g. ⌃⌥D
  _cd_l=$(printf '%s' "$1" | tr 'A-Z' 'a-z'); _cd_key=${_cd_l##*+}; _cd_out=""
  case "+$_cd_l+" in *+ctrl+*) _cd_out="$_cd_out⌃" ;; esac
  case "+$_cd_l+" in *+alt+*) _cd_out="$_cd_out⌥" ;; esac
  case "+$_cd_l+" in *+shift+*) _cd_out="$_cd_out⇧" ;; esac
  case "+$_cd_l+" in *+meta+*) _cd_out="$_cd_out⌘" ;; esac
  case "$_cd_key" in
    print) _cd_key=Print ;; pause) _cd_key=Pause ;; scrolllock) _cd_key=ScrollLock ;;
    *) _cd_key=$(printf '%s' "$_cd_key" | tr 'a-z' 'A-Z') ;;
  esac
  printf '%s%s' "$_cd_out" "$_cd_key"
}

mac_chord_refusal() {  # chord -> prints why the Mac refuses it and returns 0; 1 when it may be used
  single_key "$1" && return 1
  if ! chord_grammar_ok "$1"; then echo "invalid shortcut: $1"; return 0; fi
  _mr=$(printf '%s' "$1" | tr 'A-Z' 'a-z'); _mr_key=${_mr##*+}; _mr_mods=""
  for _m in ctrl alt shift meta; do case "+$_mr+" in *"+$_m+"*) _mr_mods="$_mr_mods $_m" ;; esac; done
  case "$_mr_key" in
    f2[1-4]) echo "$(chord_display "$1") isn't on a Mac keyboard — pick F1–F20."; return 0 ;;
  esac
  case "$_mr_mods" in
    " alt"|" alt shift") echo "$(chord_display "$1") is refused by macOS (⌥ or ⌥⇧ alone) — add ⌃ or ⌘."; return 0 ;;
  esac
  case "$_mr_key" in f[1-9]|f1[0-9]|f20|print|pause|scrolllock) return 1 ;; esac
  case "$_mr_mods" in
    " shift") echo "$(chord_display "$1") is how you type — add ⌃, ⌥ or ⌘."; return 0 ;;
    " meta")
      [ "$_mr_key" = v ] && { echo "⌘V is how Whisper Dictate pastes — pick another."; return 0; }
      echo "$(chord_display "$1") is a standard Mac shortcut — add ⌃ or ⌥."; return 0 ;;
    " shift meta") echo "$(chord_display "$1") is a standard Mac shortcut — add ⌃ or ⌥."; return 0 ;;
  esac
  return 1
}

mac_hotkey() {  # chord -> _hk: one Carbon hot key (folded; Print/ScrollLock/Pause are F13/F14/F15 on a Mac)
  if single_key "$1"; then _hk="single:$SINGLE"; return 0; fi
  _hl=$(printf '%s' "$1" | tr 'A-Z' 'a-z'); _hk_key=${_hl##*+}
  case "$_hk_key" in print) _hk_key=f13 ;; scrolllock) _hk_key=f14 ;; pause) _hk_key=f15 ;; esac
  _hk=""
  for _m in ctrl alt shift meta; do case "+$_hl+" in *"+$_m+"*) _hk="$_hk$_m+" ;; esac; done
  _hk="$_hk$_hk_key"
}

chords_clash() {  # a b -> 0 when both are the same hot key / the same single key
  mac_hotkey "$1"; _one=$_hk
  mac_hotkey "$2"; [ "$_one" = "$_hk" ]
}

storage_chord() {  # a valid chord or single key -> the spelling the Mac app stores (key upper-cased)
  if single_key "$1"; then printf '%s' "$SINGLE"; return 0; fi
  _sc_mods=${1%+*}; _sc_key=${1##*+}
  case "$(printf '%s' "$_sc_key" | tr 'A-Z' 'a-z')" in
    print) _sc_key=Print ;; pause) _sc_key=Pause ;; scrolllock) _sc_key=ScrollLock ;;
    *) _sc_key=$(printf '%s' "$_sc_key" | tr 'a-z' 'A-Z') ;;
  esac
  if [ "$_sc_mods" = "$1" ]; then printf '%s' "$_sc_key"; else printf '%s+%s' "$_sc_mods" "$_sc_key"; fi
}

# --- JSON and dictate.conf (macOS has no jq; /usr/bin/python3 is a Command Line Tools shim): JavaScript for
# Automation, pure computation (no Apple events, nothing addressed to another app, so no prompt). The script is fixed
# text; file paths and values are arguments. It mirrors the Mac app on purpose, so `status` reports what the app
# really uses: ShellConf (dictate.conf: `export`, `# comments` outside quotes, shlex quoting, last line wins),
# Chord.parse + hotKeyRefusal + KeyCodes (the app grammar: Space, Enter, arrows, punctuation, `Control`…), SingleKey,
# ShortcutsState.resolvedShortcuts (59e: a translate key equal to dictate falls back to ⌃⌥T) and CleanupMode/Style/
# Timeout. Chords come back JSON-encoded (any punctuation survives); other words are reduced to [A-Za-z0-9_ .-].
JXA='ObjC.import("Foundation");
function readText(p) {
  var s = $.NSString.stringWithContentsOfFileEncodingError(p, $.NSUTF8StringEncoding, null);
  return s.isNil() ? null : ObjC.unwrap(s);
}
function exists(p) { return $.NSFileManager.defaultManager.fileExistsAtPath(p); }
function readObj(p) {
  var t = readText(p);
  if (t === null) return {state: exists(p) ? "invalid" : "missing"};
  try { var o = JSON.parse(t); if (isObj(o)) return {state: "ok", obj: o}; } catch (e) {}
  return {state: "invalid"};
}
function isObj(v) { return v !== null && typeof v === "object" && !Array.isArray(v); }
function word(v) { return typeof v === "string" ? v.replace(/[^A-Za-z0-9_ .-]/g, "").slice(0, 40) : ""; }
/* P8.1 item 6 (console 77-3): APP_URL names another machine (ServerURL.isRemote: not 127.0.0.0/8, localhost, ::1). */
function remoteURL(u) {
  var m = /^https?:\/\/(\[[^\]]*\]|[^\/:?#]+)/i.exec(typeof u === "string" ? u.trim() : "");
  if (!m) return false;
  var h = m[1].toLowerCase().replace(/^\[|\]$/g, "");
  return !(h === "localhost" || h === "::1" || /^127\.\d{1,3}\.\d{1,3}\.\d{1,3}$/.test(h));
}
/* the remote object of permissions.json, as dictate.json publishes it: only true/false/null and the three auth words pass. */
function remoteJSON(r) {
  if (!isObj(r)) return "";
  var reach = r.reachable === true ? "true" : (r.reachable === false ? "false" : "null");
  var auth = ["key", "password", "open"].indexOf(r.auth) >= 0 ? JSON.stringify(r.auth) : "null";
  return "{\"reachable\": " + reach + ", \"auth\": " + auth + "}";
}
function plain(v) { return typeof v === "string" ? v.replace(/[\u0000-\u001f\u007f"\\]/g, "").slice(0, 80) : ""; }
/* ShellConf (dictate/mac/Sources/DictateCore/ShellConf.swift, Config.swift splitLines) */
var WS = "\t\n\u000b\f\r\u001c\u001d\u001e\u001f \u0085\u00a0\u1680\u2028\u2029\u202f\u205f\u3000\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a";
function isWS(c) { return WS.indexOf(c) >= 0; }
function trimPy(s) { var a = Array.from(s), i = 0, j = a.length; while (i < j && isWS(a[i])) i++; while (j > i && isWS(a[j - 1])) j--; return a.slice(i, j).join(""); }
function splitLines(t) { return t.split(/\r\n|[\n\r\u000b\f\u001c\u001d\u001e\u0085\u2028\u2029]/); }
function splitAssignment(line) {
  var s = Array.from(line), i = 0;
  function space(c) { return c !== "\n" && isWS(c); }
  while (i < s.length && space(s[i])) i++;
  var rest = s.slice(i).join("");
  if (rest.indexOf("export") === 0 && rest.length > 6 && space(rest.charAt(6))) {
    var r = Array.from(rest.slice(6)), k = 0; while (k < r.length && space(r[k])) k++; rest = r.slice(k).join("");
  }
  var eq = rest.indexOf("="); if (eq < 0) return null;
  var key = rest.slice(0, eq); if (!/^[A-Za-z_][A-Za-z0-9_]*$/.test(key)) return null;
  return [key, rest.slice(eq + 1)];
}
function stripComment(raw) {
  var q = null, prev = null, out = "", a = Array.from(raw);
  for (var i = 0; i < a.length; i++) {
    var c = a[i];
    if (q !== null) { if (c === q) q = null; }
    else if (c === "\u0027" || c === "\"") q = c;
    else if (c === "#" && (prev === null || prev === " " || prev === "\t")) return out;
    out += c; prev = c;
  }
  return out;
}
function shellValue(raw) {
  var text = trimPy(stripComment(raw)); if (!text) return "";
  var ch = Array.from(text), words = [], cur = "", inWord = false, i = 0;
  while (i < ch.length) {
    var c = ch[i];
    if (c === "\u0027") {
      inWord = true; var end = ch.indexOf("\u0027", i + 1); if (end < 0) return text;
      cur += ch.slice(i + 1, end).join(""); i = end + 1;
    } else if (c === "\"") {
      inWord = true; var j = i + 1, closed = false;
      while (j < ch.length) {
        var d = ch[j];
        if (d === "\"") { closed = true; break; }
        if (d === "\\" && j + 1 < ch.length && (ch[j + 1] === "\"" || ch[j + 1] === "\\")) { cur += ch[j + 1]; j += 2; continue; }
        cur += d; j++;
      }
      if (!closed) return text; i = j + 1;
    } else if (c === "\\") {
      if (i + 1 >= ch.length) return text; cur += ch[i + 1]; inWord = true; i += 2;
    } else if (c === " " || c === "\t" || c === "\r" || c === "\n") {
      if (inWord) { words.push(cur); cur = ""; inWord = false; } i++;
    } else { cur += c; inWord = true; i++; }
  }
  if (inWord) words.push(cur);
  return words.join(" ");
}
function readConf(p) {
  var t = readText(p); if (t === null) return null;
  var v = {}; splitLines(t).forEach(function (l) { var a = splitAssignment(l); if (a) v[a[0]] = shellValue(a[1]); });
  return v;
}
function parseBool(raw, def) {
  var t = trimPy(raw || "").toLowerCase();
  if (["1", "true", "yes", "on", "y", "enabled"].indexOf(t) >= 0) return true;
  if (["0", "false", "no", "off", "n", "disabled"].indexOf(t) >= 0) return false;
  return def;
}
function pyNumber(raw) {   /* Python float(): ASCII digits, single _ between digits; inf/nan refused (the Mac too) */
  var t = trimPy(raw || "");
  if (!/^[+-]?(\d+(_\d+)*(\.(\d+(_\d+)*)?)?|\.\d+(_\d+)*)([eE][+-]?\d+(_\d+)*)?$/.test(t)) return null;
  var n = Number(t.replace(/_/g, "")); return isFinite(n) ? n : null;
}
function roundEven(x) { var r = Math.round(x); return (Math.abs(x % 1) === 0.5 && r % 2 !== 0) ? r - 1 : r; }
function cleanup(v) {
  var m = trimPy(v.CLEANUP || "").toLowerCase();
  var mode = m === "translate-only" ? "translate-only" : (parseBool(m, false) ? "on" : "off");
  var st = trimPy(v.CLEANUP_STYLE || "").toLowerCase();
  var style = ["light", "standard", "formal"].indexOf(st) >= 0 ? st : "light";
  var n = pyNumber(v.CLEANUP_TIMEOUT_SEC), sec = n === null ? 15 : Math.min(120, Math.max(3, roundEven(n)));
  return {mode: mode, style: style, timeout_sec: sec};
}
/* Chord.swift grammar + parse + hotKeyRefusal, KeyCodes, SingleKey.swift */
var MODW = {meta: "Meta", "super": "Meta", win: "Meta", ctrl: "Ctrl", control: "Ctrl", alt: "Alt", shift: "Shift"};
var NAMED = ["space", "tab", "escape", "esc", "enter", "return", "backspace", "delete", "insert", "home", "end", "pageup",
  "pagedown", "up", "down", "left", "right", "print", "pause", "scrolllock", "menu", "capslock", "mediaplay", "medianext",
  "mediaprev", "mediastop", "volumeup", "volumedown", "mute"];
var ALIAS = {esc: "Escape", "return": "Enter", pageup: "PageUp", pagedown: "PageDown", space: "Space", up: "Up", down: "Down",
  left: "Left", right: "Right", tab: "Tab", backspace: "Backspace", "delete": "Delete", insert: "Insert", home: "Home",
  end: "End", print: "Print", pause: "Pause", menu: "Menu", scrolllock: "ScrollLock", capslock: "CapsLock", enter: "Enter",
  escape: "Escape"};
var CODES = {A: 0, S: 1, D: 2, F: 3, H: 4, G: 5, Z: 6, X: 7, C: 8, V: 9, B: 11, Q: 12, W: 13, E: 14, R: 15, Y: 16, T: 17,
  "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28, "0": 29, "]": 30,
  O: 31, U: 32, "[": 33, I: 34, P: 35, L: 37, J: 38, "\u0027": 39, K: 40, ";": 41, "\\": 42, ",": 43, "/": 44, N: 45,
  M: 46, ".": 47, "`": 50, Enter: 36, Tab: 48, Space: 49, Backspace: 51, Escape: 53, CapsLock: 57, Delete: 117,
  Home: 115, End: 119, PageUp: 116, PageDown: 121, Insert: 114, Left: 123, Right: 124, Down: 125, Up: 126,
  F1: 122, F2: 120, F3: 99, F4: 118, F5: 96, F6: 97, F7: 98, F8: 100, F9: 101, F10: 109, F11: 103, F12: 111, F13: 105,
  F14: 107, F15: 113, F16: 106, F17: 64, F18: 79, F19: 80, F20: 90, Print: 105, ScrollLock: 107, Pause: 113};
var SINGLE = ["RightMeta", "Fn", "RightAlt"];
function isF(k) { return /^[Ff]([1-9]|1[0-9]|2[0-4])$/.test(k); }
function isSolo(k) { return isF(k) || ["Print", "Pause", "ScrollLock"].indexOf(k) >= 0; }
function grammar(text) {
  if (!trimPy(text)) return null;
  var parts = text.split("+").map(trimPy); if (parts.some(function (p) { return !p; })) return null;
  var mods = [], key = null;
  for (var i = 0; i < parts.length; i++) {
    var p = parts[i], low = p.toLowerCase();
    if (MODW.hasOwnProperty(low)) { if (mods.indexOf(MODW[low]) < 0) mods.push(MODW[low]); continue; }
    if (key !== null) return null;
    var cps = Array.from(p);
    if (cps.length === 1 && (p === " " || !/[\p{C}\p{Z}]/u.test(p))) key = /\p{L}/u.test(p) ? p.toUpperCase() : p;
    else if (NAMED.indexOf(low) >= 0) key = ALIAS[low] || (p.charAt(0).toUpperCase() + p.slice(1).toLowerCase());
    else if (isF(p)) key = p.toUpperCase();
    else return null;
  }
  if (key === null) return null;
  if (!mods.length && !isSolo(key)) return null;
  return {mods: mods, key: key};
}
function parseMac(text) {      /* null = Chord.parse refuses it on a Mac */
  var g = grammar(text); if (!g) return null;
  var set = g.mods.slice().sort().join("+");
  if (set === "Alt" || set === "Alt+Shift") return null;
  if (!CODES.hasOwnProperty(g.key)) return null;
  return {spelling: g.mods.concat([g.key]).join("+"), mods: set, key: g.key, code: CODES[g.key]};
}
function refused(c) {           /* hotKeyRefusal: true = the app falls back to the default */
  if (isSolo(c.key)) return false;
  if (c.mods === "Shift") return true;
  return c.mods === "Meta" || c.mods === "Meta+Shift";
}
function singleKey(t) {
  var low = trimPy(t).toLowerCase();
  for (var i = 0; i < SINGLE.length; i++) if (SINGLE[i].toLowerCase() === low) return SINGLE[i];
  return null;
}
function shortcut(text, def) {  /* ShortcutsState.shortcut(_:) */
  if (typeof text === "string") {
    var s = singleKey(text); if (s) return {single: s, storage: s};
    var c = parseMac(text); if (c && !refused(c)) return {chord: c, storage: c.spelling};
  }
  var d = parseMac(def); return {chord: d, storage: d.spelling};
}
function clashes(a, b) {
  if (a.single || b.single) return !!a.single && a.single === b.single;
  return a.chord.code === b.chord.code && a.chord.mods === b.chord.mods;
}
function run(argv) {
  var out = [];
  if (argv[0] === "status") {   /* shortcuts permissions conf default-dictate default-translate default-edit default-assistant */
    var s = readObj(argv[1]); out.push("shortcuts=" + s.state);
    var o = s.state === "ok" ? s.obj : (s.state === "missing" ? {} : null);
    if (o !== null) {
      var c = isObj(o.chords) ? o.chords : {};
      var m = (typeof o.mode === "string" ? o.mode : "").toLowerCase();
      var d = shortcut(c.dictate, argv[4]), t = shortcut(c.translate, argv[5]), tr = t;
      if (clashes(t, d)) { tr = shortcut(null, argv[5]); if (clashes(tr, d)) tr = null; }
      /* P8.1 item 3 (ShortcutsState.resolvedShortcuts): edit falls back to its default when it is the key of another
         action, and has no key at all when even the default is taken. */
      var taken = tr ? [d, tr] : [d], e = shortcut(c.edit, argv[6]);
      function anyClash(x) { return taken.some(function (y) { return clashes(x, y); }); }
      if (anyClash(e)) { e = shortcut(null, argv[6]); if (anyClash(e)) e = null; }
      out.push("edit_json=" + (e ? JSON.stringify(e.storage) : "null"));
      /* P8.1 item 4: the fourth action resolves the same way, against the three before it */
      var taken4 = taken.concat(e ? [e] : []), as = shortcut(c.assistant, argv[7]);
      function anyClash4(x) { return taken4.some(function (y) { return clashes(x, y); }); }
      if (anyClash4(as)) { as = shortcut(null, argv[7]); if (anyClash4(as)) as = null; }
      out.push("assistant_json=" + (as ? JSON.stringify(as.storage) : "null"));
      out.push("mode=" + (m === "hold" || m === "toggle" ? m : ""), "dictate_json=" + JSON.stringify(d.storage),
               "translate_json=" + (tr ? JSON.stringify(tr.storage) : "null"), "dictate=" + plain(d.storage),
               "translate=" + (tr ? plain(tr.storage) : ""));
    }
    var p = readObj(argv[2]); out.push("permissions=" + p.state);
    if (p.state === "ok") {
      var q = p.obj;
      out.push("perm_pid=" + (typeof q.pid === "number" ? Math.floor(q.pid) : ""), "microphone=" + word(q.microphone),
               "accessibility=" + word(q.accessibility), "input_monitoring=" + word(q.input_monitoring),
               "restart_needed=" + (q.restart_needed === true ? 1 : 0));
      var rj = remoteJSON(q.remote); if (rj) out.push("remote_json=" + rj);
    }
    var v = readConf(argv[3]); out.push("conf=" + (v === null ? (exists(argv[3]) ? "invalid" : "missing") : "ok"));
    if (v !== null) {
      out.push("app_url_json=" + (v.APP_URL ? JSON.stringify(v.APP_URL) : "null"), "translate_target=" + word(v.TRANSLATE_TARGET || ""),
               "launch_at_login=" + (parseBool(v.LAUNCH_AT_LOGIN, true) ? 1 : 0), "cleanup_json=" + JSON.stringify(cleanup(v)),
               "preview=" + (parseBool(v.PREVIEW, true) ? 1 : 0),    /* P8.1 item 5: Show words while speaking */
               "app_remote=" + (remoteURL(v.APP_URL) ? 1 : 0));      /* P8.1 item 6: APP_URL is another machine */
    }
    return out.join("\n");
  }
  if (argv[0] === "conf") {     /* conf-path KEY -> the value the app reads (empty when absent); fails when unreadable */
    var cv = readConf(argv[1]); if (cv === null) throw new Error("no config");
    return cv.hasOwnProperty(argv[2]) ? cv[argv[2]] : "";
  }
  if (argv[0] === "merge") {   /* file mode dictate translate now default-dictate default-translate */
    var f = readObj(argv[1]), old = f.state === "ok" ? f.obj : {};
    var owned = ["mode", "requested", "chords", "hold_available", "written_at"], res = {};
    Object.keys(old).forEach(function (k) { if (owned.indexOf(k) < 0) res[k] = old[k]; });
    var oc = isObj(old.chords) ? old.chords : {}, ch = {};
    Object.keys(oc).forEach(function (k) { ch[k] = oc[k]; });
    function pick(arg, cur, def) { return arg ? arg : (typeof cur === "string" && cur.trim() ? cur : def); }
    ch.dictate = pick(argv[3], oc.dictate, argv[6]); ch.translate = pick(argv[4], oc.translate, argv[7]);
    var om = typeof old.mode === "string" ? old.mode.toLowerCase() : "";
    var mode = (argv[2] === "hold" || argv[2] === "toggle") ? argv[2] : ((om === "hold" || om === "toggle") ? om : "toggle");
    if (f.state === "ok" && old.mode === mode && old.requested === mode && old.hold_available === true &&
        oc.dictate === ch.dictate && oc.translate === ch.translate) return "unchanged";
    res.chords = ch; res.mode = mode; res.requested = mode; res.hold_available = true; res.written_at = Number(argv[5]);
    var sorted = {}; Object.keys(res).sort().forEach(function (k) { sorted[k] = res[k]; });
    return JSON.stringify(sorted);
  }
  throw new Error("unknown command");
}'

jxa() { "$OSA" -l JavaScript -e "$JXA" "$@" 2>/dev/null; }

read_state() {  # -> S_* (shortcuts.json as the app resolves it), P_* (permissions.json), C_* (dictate.conf); one call
  S_FILE=missing; S_MODE=""; S_DICTATE=""; S_TRANSLATE=""; S_DICTATE_JSON=null; S_TRANSLATE_JSON=null; S_EDIT_JSON=null; S_ASSISTANT_JSON=null
  P_FILE=missing; P_PID=""; P_MIC=""; P_AX=""; P_IM=""; P_RESTART=0
  C_FILE=missing; C_URL_JSON=null; C_TT=""; C_LAL=1; C_CLEANUP_JSON=null; C_PREVIEW=1; C_REMOTE=0; P_REMOTE_JSON=""
  _rs=$(jxa status "$SHORTCUTS" "$PERMS" "$CONF" "$DEFAULT_D" "$DEFAULT_T" "$DEFAULT_E" "$DEFAULT_A") \
    || { S_FILE=unreadable; P_FILE=unreadable; C_FILE=unreadable; return 0; }
  _nl='
'
  _old_ifs=$IFS; IFS=$_nl
  set -f                                   # a value with * or ? must never glob against the working directory
  for _kv in $_rs; do
    case "$_kv" in
      shortcuts=*) S_FILE=${_kv#*=} ;; mode=*) S_MODE=${_kv#*=} ;;
      dictate=*) S_DICTATE=${_kv#*=} ;; translate=*) S_TRANSLATE=${_kv#*=} ;;
      dictate_json=*) S_DICTATE_JSON=${_kv#*=} ;; translate_json=*) S_TRANSLATE_JSON=${_kv#*=} ;;
      edit_json=*) S_EDIT_JSON=${_kv#*=} ;; assistant_json=*) S_ASSISTANT_JSON=${_kv#*=} ;;
      permissions=*) P_FILE=${_kv#*=} ;; perm_pid=*) P_PID=${_kv#*=} ;;
      microphone=*) P_MIC=${_kv#*=} ;; accessibility=*) P_AX=${_kv#*=} ;; input_monitoring=*) P_IM=${_kv#*=} ;;
      restart_needed=*) P_RESTART=${_kv#*=} ;; remote_json=*) P_REMOTE_JSON=${_kv#*=} ;;
      conf=*) C_FILE=${_kv#*=} ;; app_url_json=*) C_URL_JSON=${_kv#*=} ;; translate_target=*) C_TT=${_kv#*=} ;;
      launch_at_login=*) C_LAL=${_kv#*=} ;; cleanup_json=*) C_CLEANUP_JSON=${_kv#*=} ;; preview=*) C_PREVIEW=${_kv#*=} ;;
      app_remote=*) C_REMOTE=${_kv#*=} ;;
    esac
  done
  set +f
  IFS=$_old_ifs
  case "$S_MODE" in hold|toggle) ;; *) S_MODE="" ;; esac
  case "$P_RESTART" in 1) ;; *) P_RESTART=0 ;; esac
  case "$C_LAL" in 0) ;; *) C_LAL=1 ;; esac
  case "$C_PREVIEW" in 0) ;; *) C_PREVIEW=1 ;; esac
  case "$C_REMOTE" in 1) ;; *) C_REMOTE=0 ;; esac
  case "$P_REMOTE_JSON" in '{"reachable": '*', "auth": '*'}') ;; *) P_REMOTE_JSON="" ;; esac
  json_ok "$S_DICTATE_JSON" || S_DICTATE_JSON=null
  json_ok "$S_TRANSLATE_JSON" || S_TRANSLATE_JSON=null
  json_ok "$S_EDIT_JSON" || S_EDIT_JSON=null
  json_ok "$S_ASSISTANT_JSON" || S_ASSISTANT_JSON=null
  json_ok "$C_URL_JSON" || C_URL_JSON=null
  case "$C_CLEANUP_JSON" in '{"mode":"'*'"}'|'{"mode":"'*'}') ;; *) C_CLEANUP_JSON=null ;; esac
  return 0
}

json_ok() {  # value -> 0 for null or one JSON string on one line (what JSON.stringify of a string prints)
  case "$1" in null) return 0 ;; '"'*'"') ;; *) return 1 ;; esac
  case "$1" in *"
"*) return 1 ;; esac
  return 0
}

conf_bool() {  # key default(1|0) -> 0 = on; the app's ShellConf + parseBool (via JXA)
  _cb=$(jxa conf "$CONF" "$1") || { [ "$2" = 1 ]; return; }
  case "$(printf '%s' "$_cb" | sed 's/^[[:space:]]*//; s/[[:space:]]*$//' | tr 'A-Z' 'a-z')" in
    1|true|yes|on|y|enabled) return 0 ;;
    0|false|no|off|n|disabled) return 1 ;;
  esac
  [ "$2" = 1 ]
}

perm_word() {  # value -> granted | denied | not_determined | unknown
  case "$1" in granted|denied|not_determined) printf '%s' "$1" ;; *) printf unknown ;; esac
}

# --- steps ---
step_toolchain() {
  if app_current; then
    note "the installed app is current ($(installed_hash | cut -c1-12)); nothing to build"
    return 0
  fi
  toolchain_ok || die "Couldn't build Whisper Dictate — $TOOLCHAIN_WHY."
  note "Command Line Tools: $("$XCSELECT" -p 2>/dev/null || echo "${DICTATE_SWIFTC:-swiftc}")"
}

sign_check() {  # 0 when build.sh's signing identity signs without an unanswered keychain dialog; else SIGN_WHY
  # The very identity build.sh will sign with (`build.sh --print-sign-id`: DICTATE_SIGN_ID, else the
  # "Whisper Dictate Local" certificate, the installed app's one when several share the name — its duplicate
  # warning goes to the action log). "-" = ad-hoc: no key, nothing to check. A failure (e.g. DICTATE_SIGN_ID names
  # no identity) is left to the build step, which fails with build.sh's own sentence.
  SIGN_WHY=""
  _sid=$(bash "$BUILD_SH" --print-sign-id) || return 0
  _sid=$(printf '%s' "$_sid" | tail -n 1)
  case "$_sid" in -|"") return 0 ;; esac
  printf '%s' "$_sid" | grep -Eq '^[0-9a-fA-F]{40}$' || return 0
  _sf=$(mktemp "${TMPDIR:-/tmp}/dictate-sign.XXXXXX") || { SIGN_WHY="no temp file"; return 1; }
  cp /usr/bin/true "$_sf" 2>/dev/null || { SIGN_WHY="no scratch binary"; return 1; }
  "$CODESIGN" -s "$_sid" --force "$_sf" >/dev/null 2>&1 &
  _sp=$!; _i=0
  while kill -0 "$_sp" 2>/dev/null; do
    if [ "$_i" -ge $((SIGN_CHECK_SEC * 4)) ]; then
      kill -TERM "$_sp" 2>/dev/null; wait "$_sp" 2>/dev/null
      SIGN_WHY="codesign waited ${SIGN_CHECK_SEC}s for the keychain"; return 1
    fi
    sleep 0.25; _i=$((_i + 1))
  done
  wait "$_sp"; _rc=$?
  [ "$_rc" = 0 ] || { SIGN_WHY="codesign could not use the key (status $_rc)"; return 1; }
  note "signing: the Whisper Dictate Local key is usable"
  return 0
}

step_build() {
  if app_current; then
    note "skipped: the installed app is built from these sources (rebuilding would make macOS ask for the permissions again)"
    return 0
  fi
  [ -f "$BUILD_SH" ] || die "Couldn't build Whisper Dictate — $(pretty "$BUILD_SH") is missing from this checkout."
  toolchain_ok || die "Couldn't build Whisper Dictate — $TOOLCHAIN_WHY."
  _bt=""; _sf=""
  trap 'rm -f "$_sf" ${_bt:+"$_bt" "$_bt.rc"}' EXIT          # also on a cancel (the helper TERMs the step)
  trap 'exit 143' TERM; trap 'exit 130' INT
  sign_check || die "Couldn't build Whisper Dictate — signing needs a one-time approval ($SIGN_WHY): run make dictate once in Terminal and choose Always Allow (not Allow — Allow covers a single signature) when macOS asks to use the Whisper Dictate Local key (or Keychain Access → that key's private key → Access Control → add /usr/bin/codesign), then Enable again."
  # Streamed into the action log while it runs (a build takes minutes); the last line names a failure.
  _bt=$(mktemp "${TMPDIR:-/tmp}/dictate-build.XXXXXX") || die "Couldn't build Whisper Dictate — no temp file."
  ( DICTATE_SIGN_DEADLINE_SEC="${DICTATE_SIGN_DEADLINE_SEC:-60}" bash "$BUILD_SH" 2>&1; echo "$?" > "$_bt.rc" ) | tee "$_bt"
  _rc=$(cat "$_bt.rc" 2>/dev/null || echo 1)
  _last=$(grep -v '^[[:space:]]*$' "$_bt" 2>/dev/null | tail -n 1 | cut -c 1-300)
  rm -f "$_bt" "$_bt.rc"
  [ "$_rc" = 0 ] || die "Couldn't build Whisper Dictate — ${_last:-build.sh exited with status $_rc}"
}

step_app() {
  if [ "$MODE" = uninstall ]; then
    if [ -d "$INSTALL_LOCK" ]; then
      _holder=$(cat "$INSTALL_LOCK/pid" 2>/dev/null || true)
      if [ -n "$_holder" ] && kill -0 "$_holder" 2>/dev/null; then
        die "Couldn't remove Whisper Dictate — an install (pid $_holder) is running; try again when it has finished."
      fi
    fi
    if [ -n "$(running_pid)" ]; then die "Couldn't remove Whisper Dictate — it is still running."; fi
    if [ ! -e "$DEST" ]; then note "not installed ($(pretty "$DEST"))"; return 0; fi
    rm -rf "$DEST" 2>/dev/null
    [ ! -e "$DEST" ] || die "Couldn't remove $(pretty "$DEST") — the folder is read-only. Nothing else was changed."
    note "removed $(pretty "$DEST")"
    return 0
  fi
  if app_current; then
    note "up to date — $(pretty "$DEST") ($(plist_value "$DEST" CFBundleShortVersionString) build $(plist_value "$DEST" CFBundleVersion))"
  else
    _was=$(running_pid)
    [ -f "$INSTALL_SH" ] || die "Couldn't install Whisper Dictate — $(pretty "$INSTALL_SH") is missing from this checkout."
    _io=$(DICTATE_APPS_DIR="$APPS_DIR" bash "$INSTALL_SH" 2>&1); _rc=$?
    printf '%s\n' "$_io" | grep -v '^install: a Whisper Dictate is running'
    if [ "$_rc" != 0 ]; then
      _why=$(printf '%s\n' "$_io" | grep 'ERROR' | tail -n 1 | sed 's/^.*ERROR[: ]*\(install: \)\{0,1\}//')
      die "Couldn't install Whisper Dictate — ${_why:-install.sh exited with status $_rc}"
    fi
    installed || die "Couldn't install Whisper Dictate — $(pretty "$DEST") is not there after the install."
    if [ -n "$_was" ]; then
      # Never quit the owner's app behind their back: the old copy keeps running until they restart it.
      note "Whisper Dictate is running the previous version (pid $_was) — quit it from its menu and open it again to use the new one"
    fi
  fi
  seed_config
}

step_shortcuts() {
  case "$MODE" in
    enable|set_shortcuts)
      _mode=""
      case "${DICTATE_SHORTCUT_MODE:-}" in
        hold|toggle) _mode=$DICTATE_SHORTCUT_MODE ;;
        "") ;;
        *) echo "ignoring an invalid shortcut mode from the request" >&2 ;;
      esac
      _cd=""; _ct=""
      if [ "$CHORD_D_SET" = 1 ] && [ "$CHORD_T_SET" = 1 ]; then
        _why=$(mac_chord_refusal "$CHORD_D") && die "$_why"
        _why=$(mac_chord_refusal "$CHORD_T") && die "$_why"
        chords_clash "$CHORD_D" "$CHORD_T" && die "$CHORD_CLASH"
        _cd=$(storage_chord "$CHORD_D"); _ct=$(storage_chord "$CHORD_T")
      elif [ "$MODE" = set_shortcuts ] && [ -z "$_mode" ]; then
        die "set_shortcuts needs both shortcuts (dictate and translate) or a mode"
      fi
      ensure_state
      read_state
      if [ "$S_FILE" = unreadable ]; then
        die "Couldn't read $(pretty "$SHORTCUTS") (osascript failed) — nothing was changed."
      fi
      # The app may write the file at any moment: merge, then check it did not change underneath; else merge again.
      _try=0
      while :; do
        _snap=$({ cksum < "$SHORTCUTS"; } 2>/dev/null || echo none)
        _merged=$(jxa merge "$SHORTCUTS" "$_mode" "$_cd" "$_ct" "$(date +%s)" "$DEFAULT_D" "$DEFAULT_T") \
          || die "Couldn't merge $(pretty "$SHORTCUTS") (osascript failed) — nothing was changed."
        [ "$({ cksum < "$SHORTCUTS"; } 2>/dev/null || echo none)" = "$_snap" ] && break
        _try=$((_try + 1))
        [ "$_try" -lt 3 ] || die "Couldn't merge $(pretty "$SHORTCUTS") — it kept changing (Whisper Dictate is writing it); try again."
        read_state
      done
      case "$_merged" in
        unchanged) note "shortcuts kept: $(pretty "$SHORTCUTS") already says ${S_MODE:-toggle} · ${S_DICTATE} · ${S_TRANSLATE}" ;;
        "{"*'"chords":'*'"mode":'*"}")
          [ "$S_FILE" = invalid ] && note "$(pretty "$SHORTCUTS") was not valid JSON; written again from the defaults"
          write_text "$SHORTCUTS" 0600 "$_merged"
          read_state
          note "shortcuts: ${S_MODE} · ${S_DICTATE} · ${S_TRANSLATE} (other keys in the file kept; the app applies it within a second)" ;;
        *) die "Couldn't merge $(pretty "$SHORTCUTS") — unexpected output; nothing was changed." ;;
      esac ;;
    turn_off)
      note "shortcuts kept in $(pretty "$SHORTCUTS") for the next Enable (the app is stopped, so nothing holds the keys)" ;;
    uninstall)
      # permissions.json describes an app that is gone; shortcuts.json is the owner's choice (the app's Settings
      # write it) and stays with the settings unless `settings` removes them.
      rm -f "$PERMS" 2>/dev/null || die "Couldn't remove $(pretty "$PERMS") — the folder is read-only."
      note "no shortcut registration left (the shortcuts are kept with the settings)" ;;
    *) die "wrong step: shortcuts is not part of $MODE" ;;
  esac
}

# Launch at login. The agent runs a fixed /bin/sh gate (the app's own Settings switch, LAUNCH_AT_LOGIN in
# dictate.conf, still wins: off = do nothing; read like ShellConf: `export KEY=`, a trailing ` # comment`, quotes) and then LaunchServices opens the app by bundle id, so TCC bills the
# app itself. The plist is written only; launchd loads it at the next login (bootstrapping it now would launch the
# app through RunAtLoad).
LOGIN_GATE='v=""; if [ -r "$1" ]; then v=$(sed -n -e "s/^[[:space:]]*export[[:space:]][[:space:]]*LAUNCH_AT_LOGIN=//p" -e "s/^[[:space:]]*LAUNCH_AT_LOGIN=//p" "$1" | tail -n 1 | sed -e "s/^#.*//" -e "s/[[:space:]]#.*//" | tr -d "\"[:space:]'"'"'" | tr "[:upper:]" "[:lower:]"); fi; case "$v" in 0|false|no|off|n|disabled) exit 0 ;; esac; exec /usr/bin/open -b local.whisper-asr.dictate'

agent_xml() {
  cat <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$AGENT_LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/sh</string>
    <string>-c</string>
    <string>$(xml_escape "$LOGIN_GATE")</string>
    <string>whisper-dictate-login</string>
    <string>$(xml_escape "$CONF")</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>LimitLoadToSessionType</key>
  <string>Aqua</string>
  <key>ProcessType</key>
  <string>Interactive</string>
</dict>
</plist>
EOF
}

agent_present() { [ -f "$AGENT" ] && grep -qF "<string>$AGENT_LABEL</string>" "$AGENT" 2>/dev/null; }
agent_domain() { echo "gui/$(id -u)"; }

agent_remove() {
  # Boot out only our own label (a loaded login job has long exited: the app it opened is LaunchServices', so this
  # never quits the app). The helper's local.whisper-asr.helper is a different label and file.
  if "$LAUNCHCTL" print "$(agent_domain)/$AGENT_LABEL" >/dev/null 2>&1; then
    "$LAUNCHCTL" bootout "$(agent_domain)/$AGENT_LABEL" >/dev/null 2>&1 || true
  fi
  rm -f "$AGENT" 2>/dev/null || die "Couldn't remove $(pretty "$AGENT") — the folder is read-only. Nothing else was changed."
}

step_autostart() {
  case "$MODE" in
    enable|set_autostart)
      if [ "$WANT_AUTOSTART" = 1 ]; then
        ensure_dir "$AGENTS_DIR"
        write_text "$AGENT" 0644 "$(agent_xml)"
        note "Launch at login on: $(pretty "$AGENT") (from the next login)"
        conf_bool LAUNCH_AT_LOGIN 1 || note "note: Whisper Dictate's own Launch at login switch is off (LAUNCH_AT_LOGIN in $(pretty "$CONF")), so it still won't start until that is on"
      else
        agent_remove
        note "Launch at login off"
      fi ;;
    turn_off|uninstall)
      agent_remove
      note "Launch at login removed" ;;
    *) die "wrong step: autostart is not part of $MODE" ;;
  esac
}

open_app() {  # through LaunchServices (TCC bills the app, never this script); waits until the process is there
  installed || die "Whisper Dictate isn't installed — use Enable dictation first."
  _p=$(running_pid)
  if [ -n "$_p" ]; then note "already running (pid $_p)"; return 0; fi
  "$OPEN" "$DEST" >/dev/null 2>&1 || die "Couldn't start Whisper Dictate — open $(pretty "$DEST") failed."
  _i=0
  while [ "$_i" -lt $((START_WAIT * 4)) ]; do
    _p=$(running_pid)
    if [ -n "$_p" ]; then note "started (pid $_p)"; return 0; fi
    sleep 0.25; _i=$((_i + 1))
  done
  _tail="(no log yet)"
  [ -f "$LOGF" ] && _tail=$(tail -n 3 "$LOGF" 2>/dev/null | tr '\n' ' ' | cut -c 1-300)
  die "Couldn't start Whisper Dictate — it isn't running ${START_WAIT}s after open. Last lines of $(pretty "$LOGF"): $_tail"
}

step_start() { open_app; }

step_open_app() {
  installed || die "Whisper Dictate isn't installed — use Enable dictation first."
  _p=$(running_pid)
  if [ -n "$_p" ]; then
    "$OPEN" "$DEST" >/dev/null 2>&1 || die "Couldn't open Whisper Dictate — open $(pretty "$DEST") failed."
    note "Whisper Dictate is running (pid $_p) — it lives in the menu bar"
    return 0
  fi
  open_app
}

step_stop() {
  _ps=$(app_pids | tr '\n' ' ')
  if [ -z "$(printf '%s' "$_ps" | tr -d ' ')" ]; then note "not running"; return 0; fi
  for _p in $_ps; do kill -TERM "$_p" 2>/dev/null || true; done
  _i=0
  while [ "$_i" -lt $((STOP_WAIT * 4)) ] && [ -n "$(running_pid)" ]; do sleep 0.25; _i=$((_i + 1)); done
  for _p in $(app_pids); do kill -KILL "$_p" 2>/dev/null || true; done
  [ -n "$(app_pids)" ] && sleep 0.3
  _left=$(running_pid)
  [ -z "$_left" ] || die "Couldn't stop Whisper Dictate — pid $_left is still running."
  note "stopped (pid $(printf '%s' "$_ps" | sed 's/ *$//'))"
}

step_permission() {  # read-only: what the running app last wrote; never a probe (that would prompt)
  _p=$(running_pid)
  if [ -z "$_p" ]; then note "permissions: unknown (Whisper Dictate isn't running)"; return 0; fi
  _i=0
  while :; do
    read_state
    [ "$P_FILE" = ok ] && [ "$P_PID" = "$_p" ] && break
    [ "$_i" -ge $((PERM_WAIT * 4)) ] && { note "permissions: unknown (the app hasn't reported them yet)"; return 0; }
    sleep 0.25; _i=$((_i + 1))
  done
  _mic=$(perm_word "$P_MIC"); _ax=$(perm_word "$P_AX")
  note "Microphone: $_mic · Accessibility: $_ax"
  [ "$_mic" = granted ] || note "Microphone isn't allowed yet — Whisper Dictate asks for it itself, or allow it in System Settings → Privacy & Security → Microphone"
  [ "$_ax" = granted ] || note "Accessibility isn't allowed yet — without it the text is copied, not pasted (System Settings → Privacy & Security → Accessibility)"
  [ "$(perm_word "$P_IM")" = denied ] && note "Input Monitoring isn't allowed — a single-key shortcut needs it (System Settings → Privacy & Security → Input Monitoring)"
  [ "$P_RESTART" = 1 ] && note "Whisper Dictate needs a restart to finish (its menu offers it)"
  return 0
}

step_settings() {
  if [ "$REMOVE_SETTINGS" = 1 ]; then
    rm -f "$CONF" 2>/dev/null || die "Couldn't remove $(pretty "$CONF") — the folder is read-only. Nothing else was changed."
    rm -rf "$STATE" 2>/dev/null || die "Couldn't remove $(pretty "$STATE") — the folder is read-only. Nothing else was changed."
    note "settings removed ($(pretty "$CONF"), $(pretty "$STATE"))"
  elif [ -f "$CONF" ]; then
    note "settings kept ($(pretty "$CONF"), $(pretty "$SHORTCUTS"))"
  else
    note "no settings to keep (there was no config)"
  fi
}

settings_url() {  # pane -> the fixed System Settings URL (never request text)
  _base="x-apple.systempreferences:com.apple.preference.security"
  case "$1" in
    microphone) printf '%s?Privacy_Microphone' "$_base" ;;
    accessibility) printf '%s?Privacy_Accessibility' "$_base" ;;
    input_monitoring) printf '%s?Privacy_ListenEvent' "$_base" ;;
    *) printf '%s' "$_base" ;;
  esac
}

step_open() {  # dictate_open_settings: System Settings → Privacy & Security, at the pane that is missing
  _pane=""
  case "${DICTATE_SETTINGS_PANE:-}" in
    microphone|accessibility|input_monitoring) _pane=$DICTATE_SETTINGS_PANE ;;
    "")
      read_state
      if [ "$P_FILE" = ok ] && [ -n "$P_PID" ] && [ "$P_PID" = "$(running_pid)" ]; then
        if [ "$(perm_word "$P_MIC")" != granted ]; then _pane=microphone
        elif [ "$(perm_word "$P_AX")" != granted ]; then _pane=accessibility; fi
      fi ;;
    *) echo "ignoring an invalid settings pane from the request" >&2 ;;
  esac
  "$OPEN" "$(settings_url "$_pane")" >/dev/null 2>&1 \
    || die "Couldn't open System Settings — open Privacy & Security yourself."
  note "opened System Settings → Privacy & Security${_pane:+ → $_pane}"
}

# --- status (run/helper/dictate.json): files and the process table only ---
status_json() {
  _inst=0; installed && _inst=1
  _ver=""; _build=""
  if [ "$_inst" = 1 ]; then
    _ver=$(plist_value "$DEST" CFBundleShortVersionString); _build=$(plist_value "$DEST" CFBundleVersion)
  fi
  _pid=$(running_pid); _run=0; [ -n "$_pid" ] && _run=1
  _auto=0; agent_present && _auto=1
  _tc=0; toolchain_ok && _tc=1
  read_state
  _tt=$DEFAULT_TRANSLATE_TARGET
  if [ -n "$C_TT" ]; then case " $TRANSLATE_TARGETS " in *" $C_TT "*) _tt=$C_TT ;; esac; fi
  _mode=${S_MODE:-$DEFAULT_SHORTCUT_MODE}
  # What the app registers (ShortcutsState): the file as the app resolves it; no file = the defaults once the app is
  # installed; a file that can't be read or parsed = unknown (the app keeps whatever it had), so null.
  _d=null; _t=null; _e=null; _a=null
  if [ "$S_FILE" = ok ] || { [ "$S_FILE" = missing ] && [ "$_inst" = 1 ]; }; then
    _d=$S_DICTATE_JSON; _t=$S_TRANSLATE_JSON; _e=$S_EDIT_JSON; _a=$S_ASSISTANT_JSON
  fi
  _owned=none; [ "$_run" = 1 ] && _owned=app
  _perm=null
  if [ "$_run" = 1 ] && [ "$P_FILE" = ok ] && [ "$P_PID" = "$_pid" ]; then
    _perm="{\"microphone\": \"$(perm_word "$P_MIC")\", \"accessibility\": \"$(perm_word "$P_AX")\", \"input_monitoring\": \"$(perm_word "$P_IM")\", \"restart_needed\": $(jbool "$P_RESTART")}"
  fi
  _cleanup=null; [ "$C_FILE" = ok ] && _cleanup=$C_CLEANUP_JSON
  # P8.1 item 5: PREVIEW (default on: no dictate.conf is the app's defaults); null when the file can't be read.
  _preview='{"enabled": true}'
  [ "$C_FILE" = ok ] && _preview="{\"enabled\": $(jbool "${C_PREVIEW:-1}")}"
  [ "$C_FILE" = invalid ] && _preview=null
  # P8.1 item 6 (console 77-3): only while APP_URL is another machine — the running app's own report
  # ({reachable, auth} from permissions.json, trusted only for its pid), else unknown; this Mac's own server: null.
  _remote=null
  if [ "$C_FILE" = ok ] && [ "$C_REMOTE" = 1 ]; then
    _remote='{"reachable": null, "auth": null}'
    if [ "$_run" = 1 ] && [ "$P_FILE" = ok ] && [ "$P_PID" = "$_pid" ] && [ -n "$P_REMOTE_JSON" ]; then _remote=$P_REMOTE_JSON; fi
  fi
  printf '{"installed": %s, "version": %s, "build": %s, "running": %s, "autostart": %s, "launch_at_login": %s, "shortcuts": {"dictate": %s, "translate": %s, "edit": %s, "assistant": %s}, "kde_ok": false, "kde_settings": false, "app_url": %s, "detected_at": "%s", "translate_target": "%s", "shortcut_mode": "%s", "hold_available": true, "chords_owned": "%s", "listener": {"state": "off", "devices": 0, "reason": "the Mac app registers its own shortcuts"}, "permissions": %s, "toolchain": %s, "cleanup": %s, "preview": %s, "remote": %s}\n' \
    "$(jbool $_inst)" "$(jstr "$_ver")" "$(jstr "$_build")" "$(jbool $_run)" "$(jbool $_auto)" "$(jbool "$C_LAL")" \
    "$_d" "$_t" "$_e" "$_a" "$C_URL_JSON" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$_tt" "$_mode" "$_owned" \
    "$_perm" "$(jbool $_tc)" "$_cleanup" "$_preview" "$_remote"
}

if [ -n "$APP_URL" ] && ! valid_app_url "$APP_URL"; then
  echo "ignoring an invalid app_url from the request" >&2
  APP_URL=""
fi
case "$WANT_AUTOSTART" in 0|1) ;; *) WANT_AUTOSTART=1 ;; esac
case "$REMOVE_SETTINGS" in 0|1) ;; *) REMOVE_SETTINGS=0 ;; esac

case "${1:-}" in
  step)
    MODE=${2:-}; STEP=${3:-}
    case "$MODE" in enable|turn_off|uninstall|set_shortcuts|set_autostart|open|open_settings) ;;
      *) echo "unknown mode: $MODE" >&2; exit 2 ;; esac
    case "$STEP" in
      toolchain) step_toolchain ;;
      build) step_build ;;
      app) step_app ;;
      shortcuts) step_shortcuts ;;
      autostart) step_autostart ;;
      start) step_start ;;
      permission) step_permission ;;
      stop) step_stop ;;
      settings) step_settings ;;
      open_app) step_open_app ;;
      open) step_open ;;
      *) echo "unknown step: $STEP" >&2; exit 2 ;;
    esac ;;
  status) status_json ;;
  conf)   # conf KEY: the value Whisper Dictate reads from dictate.conf (its ShellConf rules; debugging and tests)
    case "${2:-}" in [A-Z]*) ;; *) echo "usage: $0 conf KEY" >&2; exit 2 ;; esac
    jxa conf "$CONF" "$2" || { echo "no readable $(pretty "$CONF")" >&2; exit 1; } ;;
  start) open_app ;;
  stop) step_stop ;;
  layout)
    printf '%s\n' "app=$DEST" "agent=$AGENT" "config=$CONF" "state=$STATE" "shortcuts=$SHORTCUTS" \
      "permissions=$PERMS" "source=$MAC_SRC" "build=$BUILD_SH" "install=$INSTALL_SH" ;;
  *)
    echo "usage: $0 step <mode> <step> | status | start | stop | layout" >&2; exit 2 ;;
esac
