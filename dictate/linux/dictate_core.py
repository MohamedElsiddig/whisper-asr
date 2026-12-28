"""Whisper Dictate (Linux) — the shared engine behind the floating app and the headless script.

Deliberately **no PyGObject import here**: `--self-test`, the unit tests and the headless fallback must
run without a display, and `dictate.sh` shares the same config file, log and exit codes.

Every path is derived from the environment at call time (`HOME`, `XDG_*`), so tests can point the whole
engine at a sandbox without guesswork. Nothing in this module installs packages, records without a
recorder binary on `PATH`, or writes the transcript or the password to the log.

Exit codes (unchanged from `dictate.sh`):
0 ok · 1 usage/config/dependency · 2 recording · 3 app/HTTP · 4 nothing heard.
"""
from __future__ import annotations

import array
import contextlib
import dataclasses
import datetime
import http.client
import io
import json
import math
import os
import re
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid

APP_NAME = "Whisper Dictate"
VERSION = "1.0.0"

EXIT_OK = 0
EXIT_USAGE = 1
EXIT_RECORDING = 2
EXIT_APP = 3
EXIT_NOTHING = 4

DEFAULTS = {
    "APP_URL": "http://127.0.0.1:8010",
    "PASSWORD": "",
    "MODEL": "large-v3-turbo",
    "LANGUAGE": "auto",
    "MAX_SECONDS": 300,
    "TRANSLATE_TARGET": "en",
    "AUTO_STOP_SILENCE": "on",
    "SILENCE_SEC": "2.5",
    "SILENCE_RMS": "0.01",
    "SHOW_MIC_BUBBLE": "on",
    # P8 GS-6 clean-up (shared with the Mac, dictate/testdata/cleanup.json): off until the owner turns it on.
    "CLEANUP": "off",
    "CLEANUP_STYLE": "light",
    "CLEANUP_TIMEOUT_SEC": "15",
    "PASTE_PORTAL": "auto",
    "PASTE_CHORD": "ctrl+v",
}
KNOWN_KEYS = tuple(DEFAULTS)
# Read but never written by `Config.save`: put the owner's clipboard back after a paste (#62f now has the GTK
# switch that writes it). A missing key means on, like the Mac's default.
READ_ONLY_KEYS = ("RESTORE_CLIPBOARD", "EDIT_TIMEOUT_SEC")    # P8.1 item 3: the edit's deadline, conf only
# Platform keys the Linux side reads but `Config.save` does not own, so the shared conf writers keep the exact key
# set the Mac suite checks byte for byte (dictate/testdata/conf-linux-saved.conf):
#   MIC_DEVICE   the PipeWire node.name a take records from (empty = the system default), #62d;
#   RESTORE_CLIPBOARD (above).
# Both are written by the GTK app itself (`write_config_key` in whisper-dictate), which preserves every other line.
PLATFORM_KEYS = ("MIC_DEVICE", "PREVIEW") + READ_ONLY_KEYS     # PREVIEW: P8.1 item 5, Settings → Recording
MIC_DEVICE_CHARS = 256
# The profile suffix PipeWire puts on a source's description; the picker drops it (`Built-in Audio Analog Stereo`
# → `Built-in Audio`), as design #62d draws it.
SOURCE_PROFILE_SUFFIXES = (" Analog Stereo", " Digital Stereo", " Analog Mono", " Digital Mono",
                           " Stereo", " Mono")
CLEANUP_MODES = ("off", "on", "translate-only")
# P8.1 item 2: casual, plain (rules only, no text model) and auto (Per app: the server picks the tone for the app the
# take goes into). An unknown value is still light; `off` is not a client style (dictate/testdata/tones.json).
CLEANUP_STYLES = ("light", "standard", "formal", "casual", "plain", "auto")
CLEANUP_STYLE_TITLES = {"auto": "Per app", "light": "Light", "standard": "Standard", "formal": "Formal",
                        "casual": "Casual", "plain": "Plain"}
DEFAULT_CLEANUP_MODE = "off"
DEFAULT_CLEANUP_STYLE = "light"
NEW_SETUP_CLEANUP_STYLE = "auto"   # no dictate.conf yet = Per app; a file without the key keeps light
DEFAULT_CLEANUP_TIMEOUT = 15
CLEANUP_TIMEOUT_RANGE = (3, 120)
CLEANUP_CLIENT_SLACK = 2.0     # the client waits this much longer than the server's own deadline
# The KDE paste (design #45, P8): whether the RemoteDesktop portal may paste for us, and the chord it
# presses. Both are config values, so an older config simply keeps the defaults.
PASTE_PORTALS = ("auto", "off")
PASTE_CHORDS = ("ctrl+v", "shift+insert")
DEFAULT_PASTE_PORTAL = "auto"
DEFAULT_PASTE_CHORD = "ctrl+v"
REQUEST_TIMEOUT = 180          # the app waits for the job, so this covers a whole transcription
VOCAB_TIMEOUT = 10
HEALTH_TIMEOUT = 5
MIN_WAV_BYTES = 3200           # below this the take is "too short", as in dictate.sh
DEFAULT_SILENCE_SEC = 2.5      # quiet this long, after speech, stops and transcribes the take
DEFAULT_SILENCE_RMS = 0.01     # 16-bit RMS below this counts as silence (~-40 dBFS)

# The idle mic bubble. A theme that gives the box no surface (transparent background) gets a fixed
# dark disc with a light glyph, so the mic stays readable on a light and on a dark theme.
BUBBLE_FALLBACK_DISC = (0.11, 0.11, 0.12)
BUBBLE_FALLBACK_GLYPH = (0.97, 0.97, 0.98)
BUBBLE_SURFACE_MIN_ALPHA = 0.5
BUBBLE_MIN_CONTRAST = 3.0      # below this the theme's surface/glyph pair is not readable

# The target the second shortcut translates into. This tuple must stay identical to the server's
# allowlist (P8 translate targets); English names are carried locally so the picker needs no network.
TRANSLATE_TARGETS = ("en", "ar", "fr", "es", "de", "it", "pt", "nl", "tr", "ru", "uk", "pl", "fa",
                     "ur", "hi", "zh", "ja", "ko", "he", "sv", "id", "cs", "ro", "el", "vi", "th")
TRANSLATE_TARGET_NAMES = {
    "en": "English", "ar": "Arabic", "fr": "French", "es": "Spanish", "de": "German",
    "it": "Italian", "pt": "Portuguese", "nl": "Dutch", "tr": "Turkish", "ru": "Russian",
    "uk": "Ukrainian", "pl": "Polish", "fa": "Persian", "ur": "Urdu", "hi": "Hindi",
    "zh": "Chinese", "ja": "Japanese", "ko": "Korean", "he": "Hebrew", "sv": "Swedish",
    "id": "Indonesian", "cs": "Czech", "ro": "Romanian", "el": "Greek", "vi": "Vietnamese",
    "th": "Thai",
}
DEFAULT_TRANSLATE_TARGET = "en"


def translate_target_name(code: str) -> str:
    """The English name of a target code; unknown codes read as English (never crash)."""
    return TRANSLATE_TARGET_NAMES.get(str(code or "").strip().lower(),
                                      TRANSLATE_TARGET_NAMES[DEFAULT_TRANSLATE_TARGET])


def translate_target_display_name(code: str) -> str:
    """The row label for a code: its English name, else the code itself (never a KeyError)."""
    code = str(code or "").strip().lower()
    return (TRANSLATE_TARGET_NAMES.get(code) or code.upper()
            or TRANSLATE_TARGET_NAMES[DEFAULT_TRANSLATE_TARGET])


def translate_targets_ordered() -> list[tuple[str, str]]:
    """(code, English name) for the picker: every allowlist code, English first then alphabetical.

    Built from `TRANSLATE_TARGETS`, not from the names table, so a code added without its English
    name still gets a row instead of raising KeyError in the picker (review W4).
    """
    rest = sorted(((code, translate_target_display_name(code)) for code in TRANSLATE_TARGETS
                   if code != DEFAULT_TRANSLATE_TARGET), key=lambda pair: pair[1])
    return [(DEFAULT_TRANSLATE_TARGET,
             translate_target_display_name(DEFAULT_TRANSLATE_TARGET))] + rest

CONFIG_HEADER = (
    "# Whisper Dictate — Linux. Read by both the app and dictate.sh.\n"
    "# Keep the mode 0600: it may hold the app's access password.\n"
    "\n"
    "# Where the app listens (no trailing slash).\n"
)


# --------------------------------------------------------------------------- paths
def _home() -> str:
    return os.environ.get("HOME") or os.path.expanduser("~") or "/tmp"


def _xdg(var: str, default: str) -> str:
    value = os.environ.get(var)
    return value if value else os.path.join(_home(), default)


def config_path() -> str:
    return os.path.join(_xdg("XDG_CONFIG_HOME", ".config"), "whisper-asr", "dictate.conf")


def runtime_dir() -> str:
    """The take directory dictate.sh already uses (WAV, recorder output, take lock). Without XDG_RUNTIME_DIR the
    fallback is per user (`/tmp/whisper-asr-dictate-<uid>`), never one shared `/tmp` name."""
    base = os.environ.get("XDG_RUNTIME_DIR")
    return os.path.join(base, "whisper-asr-dictate") if base else f"/tmp/whisper-asr-dictate-{os.getuid()}"


def app_runtime_dir() -> str:
    """The app's own runtime dir: command socket + pid file (shared by every entry point); per user without
    XDG_RUNTIME_DIR (`/tmp/whisper-asr-<uid>`)."""
    base = os.environ.get("XDG_RUNTIME_DIR")
    return os.path.join(base, "whisper-asr") if base else f"/tmp/whisper-asr-{os.getuid()}"


def private_dir(path: str) -> str:
    """Create `path` 0700 if needed, then refuse it unless it is a real directory (not a symlink) owned by this user
    with no group/world bits — a `/tmp` name someone else made first is never written into. Raises OSError."""
    os.makedirs(path, mode=0o700, exist_ok=True)
    info = os.lstat(path)
    if not stat.S_ISDIR(info.st_mode):
        raise OSError(f"{path} is not a directory")
    if info.st_uid != os.getuid():
        raise OSError(f"{path} belongs to another user")
    if stat.S_IMODE(info.st_mode) & 0o077:
        os.chmod(path, 0o700)                    # our own real directory with a loose mode: tighten it
        if stat.S_IMODE(os.lstat(path).st_mode) & 0o077:
            raise OSError(f"{path} is open to other users and could not be made private")
    return path


def write_private_file(directory: str, prefix: str, suffix: str, data: bytes) -> str:
    """A new 0600 file with a random name in a checked private dir (O_CREAT|O_EXCL|O_NOFOLLOW: never an existing
    file or a planted symlink). Returns its path; raises OSError."""
    private_dir(directory)
    path = os.path.join(directory, f"{prefix}{uuid.uuid4().hex}{suffix}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(path)
        raise
    return path


def state_dir() -> str:
    return os.path.join(_xdg("XDG_STATE_HOME", ".local/state"), "whisper-asr")


def log_path() -> str:
    return os.path.join(state_dir(), "dictate.log")


def failed_wav_path() -> str:
    return os.path.join(state_dir(), "failed.wav")


def data_dir() -> str:
    """Where the installer puts the app's siblings: dictate_core.py, icons/."""
    base = os.environ.get("XDG_DATA_HOME") or os.path.join(_home(), ".local", "share")
    return os.path.join(base, "whisper-dictate")


def socket_path() -> str:
    return os.path.join(app_runtime_dir(), "dictate.sock")


def pid_path() -> str:
    return os.path.join(app_runtime_dir(), "dictate.pid")


def _ensure_dir(path: str, mode: int = 0o700) -> None:
    if path:
        os.makedirs(path, mode=mode, exist_ok=True)


# --------------------------------------------------------------------------- log / notifications
def log(message: str, *, secret: str | None = None, path: str | None = None) -> None:
    """Append one diagnostics line. Never called with a transcript; `secret` is scrubbed anyway."""
    text = str(message).replace("\n", " ")
    if secret:
        text = text.replace(secret, "***")
    target = path or log_path()
    try:
        _ensure_dir(os.path.dirname(target))
        with open(target, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {text}\n")
    except OSError:
        pass


def notifications_available() -> bool:
    return shutil.which("notify-send") is not None


def notify(body: str, timeout_ms: int = 3000, *, title: str = "Dictation",
           logger=log) -> bool:
    """The script's toast shape: `notify-send -a "Whisper Dictate" -t N "Dictation" <body>`."""
    exe = shutil.which("notify-send")
    if not exe:
        logger("notify-send missing; notification skipped")
        return False
    try:
        subprocess.run([exe, "-a", APP_NAME, "-t", str(int(timeout_ms)), title, str(body)],
                       timeout=10, capture_output=True, check=False)
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        logger(f"notify-send failed: {exc.__class__.__name__}")
        return False


# --------------------------------------------------------------------------- config
class ConfigError(Exception):
    """A config that must stop the take (exit code 1), with the script's wording."""

    exit_code = EXIT_USAGE


_ASSIGN_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")
_SAFE_VALUE_RE = re.compile(r"^[A-Za-z0-9_@%+=:,./-]*$")


def shell_quote(value: str) -> str:
    text = "" if value is None else str(value)
    if _SAFE_VALUE_RE.match(text):
        return text
    return "'" + text.replace("'", "'\\''") + "'"


def _strip_shell_comment(raw: str) -> str:
    """Drop a `#` comment only where the shell would: at the start of a word, outside quotes."""
    quote = None
    index = 0
    while index < len(raw):
        char = raw[index]
        if quote:
            if char == quote:
                quote = None
        elif char in ("'", '"'):
            quote = char
        elif char == "#" and (index == 0 or raw[index - 1] in " \t"):
            return raw[:index]
        index += 1
    return raw


def shell_value(raw: str) -> str:
    """Read a shell assignment's value the way `dictate.sh` sourcing the file would."""
    text = _strip_shell_comment(raw).strip()
    if not text:
        return ""
    try:
        parts = shlex.split(text)
    except ValueError:
        return text
    return " ".join(parts)


def read_config_lines(path: str) -> list[str]:
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().splitlines()
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc.strerror or exc}") from exc


_TRUE_WORDS = {"1", "true", "yes", "on", "y", "enabled"}
_FALSE_WORDS = {"0", "false", "no", "off", "n", "disabled"}


def parse_bool(raw, default: bool = True) -> bool:
    """`on`/`1`/`true`/`yes` → True, `off`/`0`/`false`/`no` → False, empty/unknown → default."""
    text = str(raw if raw is not None else "").strip().lower()
    if text in _TRUE_WORDS:
        return True
    if text in _FALSE_WORDS:
        return False
    return default


def bool_value(flag: bool) -> str:
    """What a boolean is written as in dictate.conf: `on` / `off`."""
    return "on" if flag else "off"


def normalise_paste_portal(raw) -> str:
    """`auto`/`off`, with the usual spellings folded in. Anything else means auto, and never raises.

    A config written by another build (or a typo) must not stop dictation: the KDE paste is an
    improvement to *how* the text arrives, not a dependency of a take.
    """
    text = str(raw if raw is not None else "").strip().lower()
    if text in PASTE_PORTALS:
        return text
    if text in _FALSE_WORDS:
        return "off"
    if text and text not in _TRUE_WORDS:
        log(f"PASTE_PORTAL {raw!r} is not auto or off; using {DEFAULT_PASTE_PORTAL}")
    return DEFAULT_PASTE_PORTAL


def normalise_paste_chord(raw) -> str:
    """`ctrl+v` or `shift+insert`; anything else logs and falls back to Ctrl+V (never a ConfigError)."""
    text = str(raw if raw is not None else "").strip().lower().replace(" ", "")
    if text in PASTE_CHORDS:
        return text
    if text:
        log(f"PASTE_CHORD {raw!r} is not one of {', '.join(PASTE_CHORDS)}; using "
            f"{DEFAULT_PASTE_CHORD}")
    return DEFAULT_PASTE_CHORD


def normalise_cleanup_mode(raw) -> str:
    """`CLEANUP`: `translate-only`, or any on/off word (`yes`, `1`, `false`, …); anything else is off."""
    text = str(raw if raw is not None else "").strip().lower()
    if text == "translate-only":
        return text
    return "on" if parse_bool(text, False) else "off"


def normalise_cleanup_style(raw) -> str:
    """`CLEANUP_STYLE`: light | standard | formal (any case); anything else is light."""
    text = str(raw if raw is not None else "").strip().lower()
    return text if text in CLEANUP_STYLES else DEFAULT_CLEANUP_STYLE


def parse_cleanup_timeout(raw) -> int:
    """`CLEANUP_TIMEOUT_SEC`: Python `float()`, rounded half-to-even, clamped to 3–120; not a number is 15."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_CLEANUP_TIMEOUT
    if value != value or value in (float("inf"), float("-inf")):
        return DEFAULT_CLEANUP_TIMEOUT
    low, high = CLEANUP_TIMEOUT_RANGE
    return int(min(high, max(low, round(value))))


def normalise_mic_device(raw) -> str:
    """`MIC_DEVICE`: a PipeWire `node.name`, trimmed, without control characters; `""` = the system default.

    A device name never stops dictation: an unplugged (or renamed) node simply falls back to the default when the
    take starts, and the picker says so. Control characters are dropped so the value can always be handed to
    `pw-record` as one argument and written to a shell-style config file.
    """
    text = str(raw if raw is not None else "")
    text = "".join(char for char in text if char >= " ").strip()
    return text[:MIC_DEVICE_CHARS]


def cleanup_applies(mode: str, take_mode: str) -> bool:
    """Does a take of `take_mode` (dictate | translate) get cleaned up under CLEANUP=`mode`?"""
    mode = normalise_cleanup_mode(mode)
    if mode == "on":
        return True
    return mode == "translate-only" and take_mode == "translate"


@dataclasses.dataclass
class Config:
    app_url: str = DEFAULTS["APP_URL"]
    password: str = DEFAULTS["PASSWORD"]
    model: str = DEFAULTS["MODEL"]
    language: str = DEFAULTS["LANGUAGE"]
    max_seconds: int = DEFAULTS["MAX_SECONDS"]
    translate_target: str = DEFAULT_TRANSLATE_TARGET
    auto_stop_silence: bool = True         # stop once speech has been followed by `silence_sec` quiet
    silence_sec: float = DEFAULT_SILENCE_SEC
    silence_rms: float = DEFAULT_SILENCE_RMS
    show_mic_bubble: bool = True           # the idle hold-to-dictate bubble at the bottom
    paste_portal: str = DEFAULT_PASTE_PORTAL   # auto | off: may the KDE portal paste for us?
    paste_chord: str = DEFAULT_PASTE_CHORD     # ctrl+v | shift+insert
    cleanup: str = DEFAULT_CLEANUP_MODE        # off | on | translate-only (GS-6)
    cleanup_style: str = DEFAULT_CLEANUP_STYLE  # light | standard | formal
    cleanup_timeout_sec: int = DEFAULT_CLEANUP_TIMEOUT   # 3–120, the server's deadline (client waits +2 s)
    restore_clipboard: bool = True             # RESTORE_CLIPBOARD, read only (see READ_ONLY_KEYS)
    mic_device: str = ""                        # MIC_DEVICE: PipeWire node.name; empty = system default (#62d)
    edit_timeout_sec: int = 30                  # EDIT_TIMEOUT_SEC (P8.1 item 3), 3–120; the client waits +2 s
    preview: bool = True                        # PREVIEW (P8.1 item 5): words in the pill while speaking
    exists: bool = False

    # -- reading -----------------------------------------------------------------
    @classmethod
    def load(cls, path: str | None = None) -> "Config":
        path = path or config_path()
        if not os.path.exists(path):
            return cls(exists=False, cleanup_style=NEW_SETUP_CLEANUP_STYLE)
        try:
            mode = stat.S_IMODE(os.stat(path).st_mode)
        except OSError as exc:
            raise ConfigError(f"cannot read the mode of {path} (stat failed): {exc.strerror}") from exc
        if mode & 0o077:
            raise ConfigError(
                f"config {path} is group/world accessible (mode {mode:o}) — run: chmod 600 {path}")
        values = dict(DEFAULTS)
        values["RESTORE_CLIPBOARD"] = "on"
        for key in PLATFORM_KEYS:             # read, but not part of the shared key set `save()` writes
            values.setdefault(key, "")
        for line in read_config_lines(path):
            match = _ASSIGN_RE.match(line)
            if match and match.group(1) in values:
                values[match.group(1)] = shell_value(match.group(2))
        cfg = cls(app_url=values["APP_URL"], password=values["PASSWORD"], model=values["MODEL"],
                  language=values["LANGUAGE"], max_seconds=values["MAX_SECONDS"],
                  translate_target=values["TRANSLATE_TARGET"],
                  auto_stop_silence=parse_bool(values["AUTO_STOP_SILENCE"], True),
                  silence_sec=values["SILENCE_SEC"], silence_rms=values["SILENCE_RMS"],
                  show_mic_bubble=parse_bool(values["SHOW_MIC_BUBBLE"], True),
                  paste_portal=values["PASTE_PORTAL"], paste_chord=values["PASTE_CHORD"],
                  cleanup=values["CLEANUP"], cleanup_style=values["CLEANUP_STYLE"],
                  cleanup_timeout_sec=parse_cleanup_timeout(values["CLEANUP_TIMEOUT_SEC"]),
                  restore_clipboard=parse_bool(values["RESTORE_CLIPBOARD"], True),
                  mic_device=str(values.get("MIC_DEVICE") or ""),
                  edit_timeout_sec=parse_edit_timeout(values.get("EDIT_TIMEOUT_SEC")),
                  preview=parse_bool(values.get("PREVIEW"), True),
                  exists=True)
        cfg.validate()
        return cfg

    # -- validation --------------------------------------------------------------
    def validate(self) -> "Config":
        self.app_url = str(self.app_url or "").strip()
        if not self.app_url.startswith(("http://", "https://")):
            raise ConfigError(f"APP_URL in {config_path()} must start with http:// or https://")
        self.app_url = self.app_url.rstrip("/")
        self.password = str(self.password or "")
        self.model = str(self.model or "").strip()
        if not self.model:
            raise ConfigError(f"MODEL in {config_path()} must not be empty")
        self.language = str(self.language or "auto").strip().lower()
        if not re.fullmatch(r"[a-z]+", self.language or ""):
            raise ConfigError(f"LANGUAGE in {config_path()} must be a language code or auto")
        try:
            self.max_seconds = int(self.max_seconds)
        except (TypeError, ValueError):
            raise ConfigError(
                f"MAX_SECONDS in {config_path()} must be a number of seconds (0 = no limit)") from None
        if self.max_seconds < 0:
            raise ConfigError(f"MAX_SECONDS in {config_path()} must not be negative")
        raw_target = str(self.translate_target or "").strip().lower()
        if raw_target and raw_target not in TRANSLATE_TARGETS:
            # A config from another build (or a typo) must never block dictation: fall back, say so.
            log(f"TRANSLATE_TARGET {self.translate_target!r} is not supported; using "
                f"{DEFAULT_TRANSLATE_TARGET}")
            raw_target = DEFAULT_TRANSLATE_TARGET
        self.translate_target = raw_target or DEFAULT_TRANSLATE_TARGET
        self.auto_stop_silence = parse_bool(self.auto_stop_silence, True)
        self.show_mic_bubble = parse_bool(self.show_mic_bubble, True)
        self.paste_portal = normalise_paste_portal(self.paste_portal)
        self.paste_chord = normalise_paste_chord(self.paste_chord)
        # Bad clean-up values never stop a take: they fall back to off / light / 15 (and are saved that way).
        self.cleanup = normalise_cleanup_mode(self.cleanup)
        self.cleanup_style = normalise_cleanup_style(self.cleanup_style)
        self.cleanup_timeout_sec = parse_cleanup_timeout(self.cleanup_timeout_sec)
        self.restore_clipboard = parse_bool(self.restore_clipboard, True)
        # MIC_DEVICE never blocks a take: a node name with whitespace/control characters is trimmed to something
        # pw-record can take as one argument, and anything else is kept as written (it may simply be unplugged).
        self.mic_device = normalise_mic_device(self.mic_device)
        self.edit_timeout_sec = parse_edit_timeout(self.edit_timeout_sec)
        self.preview = parse_bool(self.preview, True)
        try:
            self.silence_sec = float(self.silence_sec)
        except (TypeError, ValueError):
            raise ConfigError(
                f"SILENCE_SEC in {config_path()} must be a number of seconds (0 = never stop)") from None
        if self.silence_sec < 0:
            raise ConfigError(f"SILENCE_SEC in {config_path()} must not be negative")
        try:
            self.silence_rms = float(self.silence_rms)
        except (TypeError, ValueError):
            raise ConfigError(
                f"SILENCE_RMS in {config_path()} must be a level between 0 and 1") from None
        if not 0 < self.silence_rms <= 1:
            raise ConfigError(f"SILENCE_RMS in {config_path()} must be above 0 and at most 1")
        return self

    def endpoint(self, mode: str = "dictate") -> str:
        return "/v1/audio/translations" if mode == "translate" else "/v1/audio/transcriptions"

    def host_port(self) -> str:
        return self.app_url.split("://", 1)[-1]

    # -- writing -----------------------------------------------------------------
    def save(self, path: str | None = None) -> None:
        """Atomic write (same dir + os.replace), mode 0600, unknown keys and comments kept."""
        path = path or config_path()
        directory = os.path.dirname(path) or "."
        _ensure_dir(directory)
        values = {
            "APP_URL": self.app_url,
            "PASSWORD": self.password,
            "MODEL": self.model,
            "LANGUAGE": self.language,
            "MAX_SECONDS": str(int(self.max_seconds)),
            "TRANSLATE_TARGET": self.translate_target,
            "AUTO_STOP_SILENCE": bool_value(self.auto_stop_silence),
            "SILENCE_SEC": f"{float(self.silence_sec):g}",
            "SILENCE_RMS": f"{float(self.silence_rms):g}",
            "SHOW_MIC_BUBBLE": bool_value(self.show_mic_bubble),
            "CLEANUP": normalise_cleanup_mode(self.cleanup),
            "CLEANUP_STYLE": normalise_cleanup_style(self.cleanup_style),
            "CLEANUP_TIMEOUT_SEC": str(parse_cleanup_timeout(self.cleanup_timeout_sec)),
            "PASTE_PORTAL": self.paste_portal,
            "PASTE_CHORD": self.paste_chord,
        }
        lines = read_config_lines(path)
        if not lines:
            lines = CONFIG_HEADER.splitlines()
        out: list[str] = []
        seen: set[str] = set()
        for line in lines:
            match = _ASSIGN_RE.match(line)
            if match and match.group(1) in values:
                key = match.group(1)
                seen.add(key)
                out.append(f"{key}={shell_quote(values[key])}")
            else:
                out.append(line)
        missing = [key for key in KNOWN_KEYS if key not in seen]
        if missing:
            if out and out[-1].strip():
                out.append("")
            out.extend(f"{key}={shell_quote(values[key])}" for key in missing)
        text = "\n".join(out).rstrip("\n") + "\n"

        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".dictate.conf.", suffix=".tmp")
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        with contextlib.suppress(OSError):
            dir_fd = os.open(directory, os.O_DIRECTORY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        self.exists = True


# --------------------------------------------------------------------------- shortcuts
_MODIFIERS = {"meta": "Meta", "super": "Meta", "win": "Meta", "ctrl": "Ctrl", "control": "Ctrl",
              "alt": "Alt", "shift": "Shift"}
_NAMED_KEYS = {
    "space", "tab", "escape", "esc", "enter", "return", "backspace", "delete", "insert", "home", "end",
    "pageup", "pagedown", "up", "down", "left", "right", "print", "pause", "scrolllock", "menu", "capslock",
    "mediaplay", "medianext", "mediaprev", "mediastop", "volumeup", "volumedown", "mute",
}
_KEY_ALIASES = {"esc": "Escape", "return": "Enter", "pageup": "PageUp", "pagedown": "PageDown",
                "space": "Space", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
                "tab": "Tab", "backspace": "Backspace", "delete": "Delete", "insert": "Insert",
                "home": "Home", "end": "End", "print": "Print", "pause": "Pause", "menu": "Menu",
                "scrolllock": "ScrollLock", "capslock": "CapsLock", "enter": "Enter", "escape": "Escape"}
_FN_KEY_RE = re.compile(r"^F([1-9]|1\d|2[0-4])$", re.IGNORECASE)
# Keys that are safe on their own: they never type a character, so pressing one cannot leak text into the
# app the owner is in, and none of them is used to write anything. Letters and digits always need a modifier
# (a bare `D` would type a `D`), and so do Space/Enter/Tab and the modifiers themselves (owner, 2026-10-27).
_SOLO_KEYS = {"Print", "Pause", "ScrollLock"}


def is_solo_key(key: str) -> bool:
    """True when this key may be a whole shortcut: F1–F24, Print, Pause or ScrollLock."""
    return bool(_FN_KEY_RE.match(key)) or key in _SOLO_KEYS


# --------------------------------------------------------------------------- single keys (#59 / L12)
# The owner (30 Oct): Linux gets the Mac's single-key shortcut with the keys this laptop can hear alone —
# Right Ctrl (the default) and Right Alt. Stored exactly like the Mac's (`chords.dictate = "RightCtrl"`,
# shared vectors dictate/testdata/single-keys.json), written by this app in shortcuts.json's `single_keys`
# object because the installer owns `chords`. Read trimmed and case-insensitive; the canonical spelling is
# the one written back.
SINGLE_KEY_LABELS = {"RightCtrl": "Right Ctrl", "RightAlt": "Right Alt", "RightMeta": "Right Super",
                     "Fn": "Fn"}
# What this Linux app can hear on its own, in the order the Settings menu lists them (`is_single_key` only
# accepts these; `Fn` and `RightMeta` are handled below).
SINGLE_KEYS = ("RightCtrl", "RightAlt", "RightMeta")
DEFAULT_SINGLE_KEY = "RightCtrl"
# The order the ▾ menu offers: Right Ctrl first (the owner's default), then Right Alt; Right Super is the
# Mac's recommended key but Plasma opens the Application Launcher on a lone Super tap, so it stays hidden
# (the L12 step-1 probe, #62).
SINGLE_KEY_CHOICES = ("RightCtrl", "RightAlt")
# A single key this app cannot use alone, with the honest reason (never a crash, never a silent default).
SINGLE_KEY_REFUSALS = {
    "Fn": "Fn never reaches Linux — this keyboard's firmware handles it, so the kernel never sends it. "
          "Pick Right Ctrl or Right Alt.",
}
# Why a key this app *can* hear is not offered by the Settings menu (#62c's caveats).
SINGLE_KEY_CAVEATS = {
    "RightMeta": "Right Super is hidden: Plasma opens the Application Launcher on a lone Super tap.",
    "Fn": "Fn is hidden: the key never reaches Linux — this keyboard's firmware handles it.",
}
# A key this app can hear but does not offer, found in shortcuts.json (the Mac writes `RightMeta` there): it is
# honoured like any other single key, and the log says what that costs instead of staying silent (L12 review, S1).
SINGLE_KEY_HONOURED = {
    "RightMeta": "Right Super is the shortcut: a lone tap also opens the Plasma Application Launcher, because "
                 "Plasma owns Super. Pick Right Ctrl or Right Alt in Settings if that gets in the way.",
}


def single_key(text) -> str | None:
    """The canonical single key for a stored spelling (`RightCtrl`, ` rightalt `, `RIGHTMETA`), else None."""
    if not isinstance(text, str):
        return None
    word = text.strip().lower()
    if not word:
        return None
    for name in SINGLE_KEY_LABELS:
        if name.lower() == word:
            return name
    return None


def is_single_key(text) -> bool:
    """True for the single keys this app can hear on its own (a lone modifier)."""
    return single_key(text) in SINGLE_KEYS


def single_key_refusal(text) -> str | None:
    """The reason a lone key this platform cannot use alone is refused (`Fn` on Linux), else None."""
    if not isinstance(text, str):
        return None
    word = text.strip().lower()
    for name, why in SINGLE_KEY_REFUSALS.items():
        if name.lower() == word:
            return why
    return None


def shortcut_display(text) -> str:
    """How a shortcut is shown to the owner: a chord as written, a single key as `Right Ctrl`."""
    lone = single_key(text)
    return SINGLE_KEY_LABELS.get(lone, str(text)) if lone is not None else str(text)


def log_single_key_honoured(logger, action: str, lone: str) -> None:
    """A specific single key read from the file: say once what it costs (`RightSuper`'s launcher), like `Fn`.

    Called from the two places `shortcuts.json` is read, so a hand-edited or Mac-written key is never honoured
    in silence (L12 review, S1).
    """
    sentence = SINGLE_KEY_HONOURED.get(lone)
    if sentence is not None:
        logger(f"shortcuts: the {action} single key is {shortcut_display(lone)} — {sentence}")


def file_chords(path: str | None = None) -> dict:
    """The `chords` object exactly as `shortcuts.json` holds it — no merge, no fallback, no single keys.

    `read_shortcuts_state` answers "what is in force": it merges `single_keys` into `chords` and falls back to
    the default. The Settings row that offers *the key combination* needs the raw value instead, or a saved
    single key makes the row read "Key combination · Right Ctrl" while picking it goes back to `Meta+Ctrl+D`
    (L12 review, W3).
    """
    target = path or shortcuts_state_path()
    try:
        with open(target, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, UnicodeDecodeError):
        return {}
    if not isinstance(data, dict):
        return {}
    chords = data.get("chords")
    if not isinstance(chords, dict):
        return {}
    return {name: text for name, text in chords.items()
            if isinstance(name, str) and isinstance(text, str) and text.strip()}


def single_key_conflict(key: str, taken_by: str = "dictate") -> str:
    """`Right Ctrl is already the Dictate key — pick another.` (the Mac's 59e sentence)."""
    who = "Translate" if str(taken_by) == "translate" else "Dictate"
    return f"{SINGLE_KEY_LABELS.get(key, key)} is already the {who} key — pick another."


def parse_chord(text: str) -> tuple[str, ...]:
    """Validate `Meta+Alt+D`, a solo `F8`, or a single key (`RightCtrl`): modifiers (or none) and exactly one key."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("a shortcut needs a key")
    stripped = text.strip()
    lone = single_key(stripped)
    if lone is not None and lone in SINGLE_KEYS:
        # One lone key is a whole shortcut: `parse_chord("RightCtrl") == ("RightCtrl",)`, so every reader
        # (the listener, the display, the clash rule) treats it like any other shortcut.
        return (lone,)
    refusal = single_key_refusal(stripped)
    if refusal is not None:
        raise ValueError(refusal)
    parts = [part.strip() for part in stripped.split("+")]
    if any(not part for part in parts):
        raise ValueError(f"not a shortcut: {text!r}")
    mods: list[str] = []
    key: str | None = None
    for part in parts:
        low = part.lower()
        if low in _MODIFIERS:
            mod = _MODIFIERS[low]
            if mod not in mods:
                mods.append(mod)
            continue
        if key is not None:
            raise ValueError(f"not a shortcut: {text!r} (one key only)")
        if len(part) == 1 and part.isprintable():
            key = part.upper() if part.isalpha() else part
        elif low in _NAMED_KEYS:
            key = _KEY_ALIASES.get(low, part[:1].upper() + part[1:].lower())
        elif _FN_KEY_RE.match(part):
            key = part.upper()
        else:
            raise ValueError(f"not a shortcut: {text!r} (unknown modifier or key {part!r})")
    if key is None:
        raise ValueError(f"not a shortcut: {text!r} (needs a key)")
    if not mods:
        if not is_solo_key(key):
            raise ValueError(
                f"not a shortcut: {text!r} (a letter, digit, Space, Enter or Tab needs Meta, Ctrl, Alt or "
                "Shift; only F1–F24, Print, Pause and ScrollLock work alone)")
        return (key,)
    return tuple(mods + [key])


def validate_chord(text: str) -> bool:
    try:
        parse_chord(text)
    except ValueError:
        return False
    return True


def format_chord(chord) -> str:
    return "+".join(chord)


# Owner, 30 Oct (Linux parity with the Mac's `Chord.hotKeyRefusal`): a dictation key must never clash with typing,
# with the paste chords this app presses itself (PASTE_CHORDS) or with the everyday editing shortcuts. The keys
# that are safe alone (F1–F24, Print, Pause, ScrollLock) stay allowed with any modifiers. Shared vectors:
# dictate/testdata/chords.json `refusals`.
EDITING_KEYS = frozenset("ACFNOPQRSTVWXYZ")
_PASTE_CHORD_SPELLING = {"ctrl+v": ("Ctrl", "V"), "shift+insert": ("Shift", "Insert")}


def chord_refusal(chord) -> str | None:
    """Why a parsed chord may not be a dictation shortcut (one sentence for the owner), or None when it may."""
    parts = tuple(chord or ())
    if not parts:
        return None
    key, mods = parts[-1], frozenset(parts[:-1])
    if is_solo_key(key):
        return None
    shown = format_chord(parts)
    for spelled in _PASTE_CHORD_SPELLING.values():
        if mods == frozenset(spelled[:-1]) and key == spelled[-1]:
            return f"{shown} is how Whisper Dictate pastes — pick another."
    if mods == {"Shift"}:
        return f"{shown} is how you type — add Ctrl, Alt or Meta."
    if key in EDITING_KEYS:
        if "Ctrl" in mods and mods <= {"Ctrl", "Shift"}:
            return f"{shown} is a standard editing shortcut — add Alt or Meta."
        if "Meta" in mods and mods <= {"Meta", "Shift"}:
            return f"{shown} is a standard editing shortcut — add Ctrl or Alt."
    return None


def chord_key(text: str) -> tuple:
    """What two spellings of one shortcut share: the modifier set and the key (`alt+meta+d` = `Meta+Alt+D`)."""
    try:
        parts = parse_chord(text)
    except ValueError:
        return ("", str(text).strip().lower())
    return (frozenset(parts[:-1]), parts[-1])


def refusal_for_text(text: str) -> str | None:
    """`chord_refusal` for a chord as written; a chord the grammar refuses is not this rule's business (None).

    The one exception is a lone key this platform cannot hear (`Fn` on Linux): its refusal is a sentence of
    its own, and it is the reason `read_shortcuts_state` logs instead of guessing.
    """
    try:
        return chord_refusal(parse_chord(text))
    except ValueError:
        return single_key_refusal(text)


# --------------------------------------------------------------------------- shortcut state (C1)
# What `worker/dictate-install.sh` writes when the owner does not choose a chord; the probe falls
# back to these so it works before the first Enable dictation. The installer is the source of truth.
DEFAULT_SHORTCUTS = {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"}
SHORTCUT_MODES = ("toggle", "hold")


def shortcuts_state_path() -> str:
    """`~/.local/state/whisper-asr/shortcuts.json`: the shortcut mode and chords (written by the installer)."""
    return os.path.join(state_dir(), "shortcuts.json")


def listener_state_path() -> str:
    """`~/.local/state/whisper-asr/listener.json`: the key listener's health, for the dictation card."""
    return os.path.join(state_dir(), "listener.json")


def _atomic_write(path: str, text: str) -> None:
    """Same-dir temp file, 0600, fsync, os.replace — the shape `Config.save` already uses."""
    directory = os.path.dirname(path) or "."
    _ensure_dir(directory)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=f".{os.path.basename(path)}.", suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    with contextlib.suppress(OSError):
        dir_fd = os.open(directory, os.O_DIRECTORY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)


_LOGGED_ONCE: set[str] = set()


def _log_once(message: str) -> None:
    """A line from a 2 s poll: written the first time only, so a standing problem never floods the log."""
    _log_once_to(log, message)


def _log_once_to(logger, message: str) -> None:
    if message in _LOGGED_ONCE:
        return
    _LOGGED_ONCE.add(message)
    logger(message)


def read_shortcuts_state(path: str | None = None) -> dict:
    """The shortcut mode and chords; absent, unreadable or half-written means `toggle`.

    The file is `{mode, requested, chords: {dictate, translate}, hold_available, written_at}` plus this app's
    own `single_keys: {dictate, translate}` (L12), written by the installer and by `write_single_keys`. Every
    field is normalised here because this runs from a 2 s poll: a broken file must never take the chord away
    from KDE and leave nothing in its place. `chords` is the shortcut in force for each action — a single key
    included — and `single_keys` says which of them are lone keys (the Settings menu's own value).
    """
    state = {"mode": "toggle", "requested": "toggle", "chords": {}, "hold_available": False,
             "written_at": 0.0, "single_keys": {}}
    target = path or shortcuts_state_path()
    try:
        with open(target, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, UnicodeDecodeError):
        return state
    if not isinstance(data, dict):
        return state
    mode = str(data.get("mode") or "").lower()
    if mode in SHORTCUT_MODES:
        state["mode"] = mode
    requested = str(data.get("requested") or "").lower()
    state["requested"] = requested if requested in SHORTCUT_MODES else state["mode"]
    kept = {}
    chords = data.get("chords")
    if isinstance(chords, dict):
        fallbacks: set[str] = set()
        for name, text in chords.items():
            if not isinstance(name, str):
                continue
            if not isinstance(text, str):
                if text is None:
                    continue                      # no chord for this key (the installer writes null)
                text = repr(text)                 # QA: a number/list/object is unreadable -> the default below
            if not text.strip():
                continue
            lone = single_key(text)
            if lone is not None and lone in SINGLE_KEYS:
                kept[name] = lone                 # the Mac's spelling for a single key (#59 / L12)
                log_single_key_honoured(_log_once, name, lone)
                continue
            why = refusal_for_text(text)
            if why is None and not validate_chord(text):
                # Not a chord this app can listen for: a lone key it cannot hear (`Fn`) or a typo. Like the
                # Mac: the default chord, and the reason in the log.
                why = "not a shortcut this Linux app can use yet"
            if why is not None:
                # Like the Mac: a refused chord (hand-edited, or from an older build) falls back to the default.
                fallback = all_default_shortcuts().get(name)
                _log_once(f"shortcuts: the {name} shortcut {text} is refused ({why}) — using "
                          f"{fallback or 'none'}")
                if fallback:
                    fallbacks.add(name)
                    kept[name] = fallback
                continue
            kept[name] = text
        for name in fallbacks:                   # a default the other key already uses would be one shortcut
            others = {chord_key(t) for n, t in kept.items() if n != name and n not in fallbacks}
            if chord_key(kept[name]) in others:
                del kept[name]
    # This app's own single-key choice, which outlives an installer rewrite of `chords` (it is a top-level
    # key the installer merges back untouched). `write_single_keys` is its only writer.
    singles = data.get("single_keys")
    if isinstance(singles, dict):
        for name, text in singles.items():
            if not isinstance(name, str):
                continue
            lone = single_key(text)
            if lone is not None and lone in SINGLE_KEYS:
                kept[name] = lone
                log_single_key_honoured(_log_once, name, lone)
                continue
            why = single_key_refusal(text)
            if why is not None:
                _log_once(f"shortcuts: the {name} single key {text} is refused ({why})")
    # One key cannot be both actions: the second one falls back to its own default (the Mac's 59e rule).
    if "dictate" in kept:
        for name in [n for n in kept if n != "dictate"
                     and chord_key(kept[n]) == chord_key(kept["dictate"])]:
            fallback = all_default_shortcuts().get(name)
            shown = shortcut_display(kept[name])
            _log_once(f"shortcuts: {shown} is already the dictate shortcut — using {fallback or 'none'} "
                      f"for {name}")
            if fallback and chord_key(fallback) != chord_key(kept["dictate"]):
                kept[name] = fallback
            else:
                del kept[name]
    state["chords"] = kept
    state["single_keys"] = {name: text for name, text in kept.items()
                            if single_key(text) in SINGLE_KEYS}
    state["hold_available"] = bool(data.get("hold_available"))
    try:
        state["written_at"] = float(data.get("written_at") or 0.0)
    except (TypeError, ValueError):
        state["written_at"] = 0.0
    return state


def write_single_keys(choices, path: str | None = None) -> str:
    """Save this app's single-key choices (`{"dictate": "RightCtrl", "translate": ""}`); returns the path.

    The installer owns `mode`/`requested`/`chords`/`hold_available`/`written_at`; this app owns the
    `single_keys` object, which the installer's `merge_state_extras` keeps as an unknown top-level key — so a
    single key survives an Enable, a Retry or a KDE chord edit. An empty/unknown value clears that action's
    single key (the chord stands). A file this app cannot parse is refused, never overwritten: it may hold the
    installer's own state. 0600, atomic, one line like the installer writes.
    """
    target = path or shortcuts_state_path()
    wanted = {}
    for name in ("dictate", "translate"):
        value = single_key((choices or {}).get(name))
        if value is not None and value in SINGLE_KEYS:
            wanted[name] = value
    raw = ""
    try:
        with open(target, encoding="utf-8") as f:
            raw = f.read()
    except FileNotFoundError:
        raw = ""
    except OSError as exc:
        raise ValueError(f"cannot read {os.path.basename(target)} ({exc.strerror or exc})") from exc
    data = {}
    if raw.strip():
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            raise ValueError(f"{os.path.basename(target)} is not readable JSON — fix or remove it "
                             "first") from None
        if not isinstance(data, dict):
            raise ValueError(f"{os.path.basename(target)} is not a JSON object — fix or remove it first")
    data = dict(data)
    chords = data.get("chords")
    if isinstance(chords, dict):
        # A single key someone else wrote into the chord slot (the Mac's spelling) would otherwise win over a
        # cleared choice here: put that action back on its default chord.
        chords = dict(chords)
        cleared = False
        for name, fallback in DEFAULT_SHORTCUTS.items():
            if name not in wanted and is_single_key(chords.get(name)):
                chords[name] = fallback
                cleared = True
        if cleared:
            data["chords"] = chords
    if wanted:
        data["single_keys"] = wanted
    else:
        data.pop("single_keys", None)
    _atomic_write(target, json.dumps(data, sort_keys=True) + "\n")
    return target


def write_listener_state(fields, path: str | None = None) -> str:
    """Write `listener.json` (0600, atomic): `state`, `devices`, `reason`, `pid`, `at`."""
    target = path or listener_state_path()
    given = dict(fields or {})
    state = str(given.get("state") or "off")
    if state not in ("off", "ready", "no-permission", "failed"):
        raise ValueError(f"not a listener state: {state!r}")
    try:
        devices = max(0, int(given.get("devices") or 0))
    except (TypeError, ValueError):
        devices = 0
    try:
        pid = int(given.get("pid") or 0)
    except (TypeError, ValueError):
        pid = 0
    try:
        at = float(given["at"]) if "at" in given else time.time()
    except (TypeError, ValueError):
        at = time.time()
    data = {"state": state, "devices": devices, "reason": " ".join(str(given.get("reason") or "").split())[:300],
            "pid": pid, "at": at}
    _atomic_write(target, json.dumps(data, sort_keys=True) + "\n")
    return target


DICTATE_ACTION_PATH = "/api/dictate/listener"


def post_dictate_action(payload, config: "Config | None" = None, path: str = DICTATE_ACTION_PATH,
                        timeout: int = HEALTH_TIMEOUT, logger=log) -> bool:
    """POST one small JSON report about the listener to the app (the native app → server link).

    The route and its storage belong to C2 (the dictation card); hold mode works without it, so a
    missed report is one log line, never something the owner has to see.
    """
    try:
        config = config or Config.load()
    except ConfigError as exc:
        logger(f"dictate: cannot report the listener state ({exc})")
        return False
    body = json.dumps(dict(payload or {})).encode("utf-8")
    request = urllib.request.Request(config.app_url + path, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Accept", "application/json")
    if config.password:
        request.add_header("Authorization", f"Bearer {config.password}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 200))
    except urllib.error.HTTPError as exc:
        with contextlib.suppress(Exception):
            exc.close()
        logger(f"dictate: the app refused the listener report (HTTP {exc.code})")
        return False
    except (urllib.error.URLError, http.client.HTTPException, OSError, TimeoutError) as exc:
        logger(f"dictate: the app didn't answer the listener report ({exc.__class__.__name__})")
        return False
    if not 200 <= status < 300:
        logger(f"dictate: the app refused the listener report (HTTP {status})")
        return False
    return True


# --------------------------------------------------------------------------- processes / lock
def pid_alive(pid) -> bool:
    """A zombie counts as dead: its parent may never reap it."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0 or not os.path.isdir(f"/proc/{pid}"):
        return False
    try:
        with open(f"/proc/{pid}/status", encoding="utf-8", errors="replace") as f:
            for line in f:
                if line.startswith("State:"):
                    return "Z" not in line.split()[1:2]
    except OSError:
        return True
    return True


def read_pid(path: str | None = None) -> int | None:
    try:
        with open(path or pid_path(), encoding="utf-8") as f:
            return int(f.read().strip() or 0) or None
    except (OSError, ValueError):
        return None


def write_pid(path: str | None = None) -> None:
    target = path or pid_path()
    directory = os.path.dirname(target)
    private_dir(directory)
    fd, tmp = tempfile.mkstemp(dir=directory, prefix=".dictate.pid.", suffix=".tmp")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(f"{os.getpid()}\n")
        os.replace(tmp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


def remove_pid(path: str | None = None) -> None:
    with contextlib.suppress(OSError):
        os.unlink(path or pid_path())


class TakeLock:
    """The lock dictate.sh already uses, so a script and the app can never record at once."""

    def __init__(self, path: str | None = None, logger=log):
        self.path = path or os.path.join(runtime_dir(), "lock")
        self._logger = logger
        self._held = False

    @property
    def held(self) -> bool:
        return self._held

    def _create(self) -> bool:
        try:
            os.mkdir(self.path, 0o700)
        except FileExistsError:
            return False
        except OSError as exc:
            self._logger(f"cannot take the lock {self.path}: {exc.strerror}")
            return False
        try:
            with open(os.path.join(self.path, "pid"), "w", encoding="utf-8") as f:
                f.write(f"{os.getpid()}\n")
        except OSError:
            return False
        self._held = True
        return True

    def acquire(self) -> bool:
        try:
            private_dir(os.path.dirname(self.path))       # never a lock in someone else's (or a shared) folder
        except OSError as exc:
            self._logger(f"cannot take the lock: {exc}")
            return False
        if self._create():
            return True
        holder = None
        for _ in range(20):                      # a just-taken lock may not have its pid yet
            holder = read_pid(os.path.join(self.path, "pid"))
            if holder:
                break
            time.sleep(0.1)
        if holder and pid_alive(holder):
            self._logger(f"busy (lock held by pid {holder}); ignoring this press")
            return False
        self._logger(f"removing a stale lock (pid {holder or 'unknown'})")
        shutil.rmtree(self.path, ignore_errors=True)
        return self._create()

    def release(self) -> None:
        if self._held:
            shutil.rmtree(self.path, ignore_errors=True)
        self._held = False


# --------------------------------------------------------------------------- recording
class MissingTool(Exception):
    """A dependency is absent: exit code 1."""


class RecorderError(Exception):
    """pw-record could not record: exit code 2."""


class Recorder:
    def __init__(self, wav: str | None = None, logger=log, target: str | None = None,
                 extra_args: tuple = (), guard: bool = False):
        self.logger = logger
        self.extra_args = tuple(extra_args)          # P5 S10: `-P node.dont-reconnect=true` and friends
        self.guard = guard                           # P5 S10: setpriv --pdeathsig INT, so a crash never leaves it recording
        self.target = normalise_mic_device(target)   # MIC_DEVICE: `pw-record --target`, "" = system default
        self.wav_path = wav or os.path.join(runtime_dir(), "rec.wav")
        self._proc: subprocess.Popen | None = None
        self._out = None
        self._out_path = os.path.splitext(self.wav_path)[0] + ".out"      # rec.wav -> rec.out; one per call stream
        self.started_mono = 0.0
        self.started_wall = 0

    def start(self) -> None:
        exe = shutil.which("pw-record")
        if not exe:
            raise MissingTool("missing pw-record — it comes with PipeWire")
        try:
            private_dir(os.path.dirname(self.wav_path))   # the take's audio only ever lands in a private folder
        except OSError as exc:
            raise RecorderError(f"the take folder is not private: {exc}") from exc
        with contextlib.suppress(OSError):
            os.unlink(self.wav_path)
        try:
            self._out = os.fdopen(os.open(self._out_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb")
            command = [exe, "--format=s16", "--rate=16000", "--channels=1"]
            if self.target:
                command += ["--target", self.target]
            command += [*self.extra_args, self.wav_path]
            setpriv = shutil.which("setpriv") if self.guard else None
            if setpriv:
                command = [setpriv, "--pdeathsig", "INT", *command]
            self._proc = subprocess.Popen(command, stdout=self._out, stderr=subprocess.STDOUT,
                                          umask=0o077 if self.guard else -1)   # call files are born 0600
        except OSError as exc:
            self._close_out()
            raise RecorderError(f"pw-record could not start: {exc.strerror or exc}") from exc
        time.sleep(0.3)                          # give it a moment to fail (no PipeWire / no mic)
        if self._proc.poll() is not None:
            detail = self._output_tail()
            with contextlib.suppress(OSError):
                os.unlink(self.wav_path)
            self._close_out()
            raise RecorderError("pw-record didn't start" + (f": {detail}" if detail else ""))
        self.started_mono = time.monotonic()
        self.started_wall = int(time.time())
        self.logger(f"recording started (pid {self._proc.pid}, {os.path.basename(self.wav_path)}"
                    f"{', target ' + self.target if self.target else ''})")

    def _output_tail(self) -> str:
        try:
            with open(self._out_path, "rb") as f:
                lines = f.read().decode("utf-8", "replace").strip().splitlines()
            return lines[-1] if lines else ""
        except OSError:
            return ""

    def _close_out(self) -> None:
        if self._out is not None:
            with contextlib.suppress(OSError):
                self._out.close()
        self._out = None

    def elapsed(self) -> float:
        if not self.started_mono:
            return 0.0
        return max(0.0, time.monotonic() - self.started_mono)

    def _wait(self, seconds: float, proc: subprocess.Popen | None = None) -> bool:
        proc = proc if proc is not None else self._proc
        if proc is None:
            return True
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                return True
            time.sleep(0.1)
        return proc.poll() is not None

    def stop(self) -> None:
        """SIGINT (pw-record flushes the WAV), then TERM, then KILL — as dictate.sh does."""
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        if proc.poll() is None:
            with contextlib.suppress(OSError):
                proc.send_signal(2)              # SIGINT
            if not self._wait(2.0, proc):
                self.logger("pw-record ignored SIGINT; sending TERM")
                with contextlib.suppress(OSError):
                    proc.terminate()
                if not self._wait(0.5, proc):
                    self.logger("pw-record ignored TERM; killing it (the WAV header may be incomplete)")
                    with contextlib.suppress(OSError):
                        proc.kill()
                    self._wait(0.5, proc)
        self._close_out()

    @property
    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None


# --------------------------------------------------------------------------- level meter
MIN_BAR = 6
MAX_BAR = 22
_LEVEL_GAIN = 6.0


def _read_wav_tail(path: str, samples: int) -> array.array:
    try:
        size = os.path.getsize(path)
    except OSError:
        return array.array("h")
    if size <= 44:
        return array.array("h")
    start = max(44, size - max(1, int(samples)) * 2)
    if start % 2:
        start += 1
    try:
        with open(path, "rb") as f:
            f.seek(start)
            raw = f.read(size - start)
    except OSError:
        return array.array("h")
    if len(raw) % 2:
        raw = raw[:-1]
    data = array.array("h")
    data.frombytes(raw)
    if sys.byteorder == "big":
        data.byteswap()
    return data


def bar_height(rms: float) -> int:
    """A 16-bit RMS value (0..1) -> a bar height between 6 and 22 px."""
    value = min(1.0, max(0.0, float(rms)) * _LEVEL_GAIN)
    return MIN_BAR + int(round((MAX_BAR - MIN_BAR) * value))


def heights_from_samples(samples, bars: int = 5) -> list[int]:
    if not samples:
        return [MIN_BAR] * bars
    chunk = max(1, len(samples) // bars)
    heights = []
    for i in range(bars):
        part = samples[i * chunk:(i + 1) * chunk]
        heights.append(bar_height(rms_from_samples(part)))
    return heights


def rms_from_samples(samples) -> float:
    """The 0..1 RMS level of 16-bit samples (0.0 when there are none)."""
    if not samples:
        return 0.0
    return (sum(float(s) * float(s) for s in samples) / len(samples)) ** 0.5 / 32768.0


def wav_levels(path: str, bars: int = 5, window: int = 960) -> list[int]:
    """Five bar heights from the WAV tail; safe on a half-written file."""
    return heights_from_samples(_read_wav_tail(path, window), bars)


def wav_meter(path: str, bars: int = 5, window: int = 960) -> tuple[list[int], float]:
    """(bar heights, RMS 0..1) from one read of the WAV tail — the feed the auto-stop uses too."""
    samples = _read_wav_tail(path, window)
    return heights_from_samples(samples, bars), rms_from_samples(samples)


# --------------------------------------------------------------------------- silence auto-stop
class SilenceTracker:
    """Decides when a take has been quiet long enough to stop and transcribe.

    Nothing is decided before speech has been heard once: a silent room, a muted microphone or a
    take started by mistake must never end by itself. Once speech has been heard, `seconds` of
    levels below `threshold` stop the take; any level at or above it restarts the wait. The caller
    owns the clock (`now` is a monotonic reading in seconds), so the sequence is easy to test.
    """

    def __init__(self, threshold: float = DEFAULT_SILENCE_RMS, seconds: float = DEFAULT_SILENCE_SEC):
        self.threshold = float(threshold)
        self.seconds = float(seconds)
        self.speech_started = False
        self.fired = False
        self._quiet_since: float | None = None

    def reset(self) -> None:
        self.speech_started = False
        self.fired = False
        self._quiet_since = None

    def quiet_elapsed(self, now: float) -> float | None:
        """How long the take has been quiet, or None while it is not counting.

        The pill draws this as `quiet 1.2 s` while the auto-stop waits (design #45 45d), so it needs
        the tracker's own clock and not a second one beside it. The caller owns `now`, as with
        `update()`; the value stops at `seconds`, the point where `update()` fires.
        """
        if self._quiet_since is None:
            return None
        return max(0.0, min(float(now) - self._quiet_since, self.seconds))

    def update(self, now: float, rms: float) -> bool:
        """Feed one level reading; True the first time the take has been quiet long enough."""
        if self.fired or self.seconds <= 0:
            return False
        if float(rms or 0.0) >= self.threshold:
            self.speech_started = True
            self._quiet_since = None
            return False
        if not self.speech_started:
            return False
        if self._quiet_since is None:
            self._quiet_since = float(now)
            return False
        if float(now) - self._quiet_since < self.seconds:
            return False
        self.fired = True
        return True


# --------------------------------------------------------------------------- HTTP
@dataclasses.dataclass
class PostResult:
    status: str                  # ok | empty | no_text | unauthorized | http_error | unreachable | local_error
    reason: str = ""             # ok | empty | no-text | unauthorized | worker-offline | no-endpoint | http-error | unreachable | local
    code: int | None = None
    text: str = ""
    message: str = ""
    dictation_id: str = ""       # P8.1: the `X-Dictation-Id` the app answered with ("" = no history entry)


def _error_message(payload: bytes) -> str:
    try:
        data = json.loads(payload.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        return ""
    if not isinstance(data, dict):
        return ""
    err = data.get("error")
    if isinstance(err, dict):
        return str(err.get("message") or err.get("code") or "").strip()
    if isinstance(err, str):
        return err.strip()
    detail = data.get("detail")
    return detail.strip() if isinstance(detail, str) else ""


def _multipart(fields: list[tuple[str, str]], filename: str, audio: bytes) -> tuple[str, bytes]:
    boundary = "----whisperdictate" + uuid.uuid4().hex
    body = bytearray()
    for name, value in fields:
        body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
                 f"{value}\r\n").encode("utf-8")
    body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
             f"filename=\"{filename}\"\r\nContent-Type: audio/wav\r\n\r\n").encode("utf-8")
    body += audio
    body += f"\r\n--{boundary}--\r\n".encode("utf-8")
    return boundary, bytes(body)


def _unauthorized_message() -> str:
    return f"the app rejected the password — set PASSWORD in {config_path()} (chmod 600)"


def post_audio(config: Config, wav_path: str, mode: str = "dictate", prompt: str = "",
               timeout: int = REQUEST_TIMEOUT, headers: dict | None = None) -> PostResult:
    """POST the WAV the way dictate.sh does (urllib only): multipart, Bearer only when set.

    `headers` (P8.1 item 1): the take's `X-Dictation-*` headers. The answer's `X-Dictation-Id` (success or error)
    comes back as `PostResult.dictation_id`; without one there is no history entry and nothing is reported.
    """
    return _post_audio(config, wav_path, mode, prompt, timeout, headers)


def _post_audio(config: Config, wav_path: str, mode: str, prompt: str, timeout: int,
                headers: dict | None) -> PostResult:
    endpoint = config.endpoint(mode)
    url = config.app_url + endpoint
    try:
        with open(wav_path, "rb") as f:
            audio = f.read()
    except OSError as exc:
        return PostResult("local_error", "local", None, "",
                          f"the recording could not be read: {exc.strerror or exc}")
    fields = [("model", config.model), ("response_format", "json")]
    if config.language and config.language != "auto":
        fields.append(("language", config.language))
    if prompt:
        fields.append(("prompt", prompt))
    boundary, body = _multipart(fields, os.path.basename(wav_path), audio)
    request = urllib.request.Request(url, data=body, method="POST")
    request.add_header("Content-Type", f"multipart/form-data; boundary={boundary}")
    request.add_header("Accept", "application/json")
    if config.password:
        request.add_header("Authorization", f"Bearer {config.password}")
    for name, value in (headers or {}).items():
        request.add_header(name, value)

    answered = ""
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 200))
            answered = answered_dictation_id(response.headers) or ""
            payload = response.read(4 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        answered = answered_dictation_id(exc.headers) or ""
        try:
            payload = exc.read(1024 * 1024)
        except Exception:                        # the body is optional detail, never a blocker
            payload = b""
        finally:
            with contextlib.suppress(Exception):
                exc.close()
    except (urllib.error.URLError, http.client.HTTPException, OSError, TimeoutError) as exc:
        reason = getattr(exc, "reason", None) or exc
        detail = str(reason).strip()
        message = f"cannot reach the app at {config.app_url}"
        if detail:
            message += f" ({detail})"
        message += " — is it running? (make status)"
        return PostResult("unreachable", "unreachable", None, "", message)

    result = _audio_answer(status, payload, mode)
    result.dictation_id = answered
    return result


def _audio_answer(status: int, payload: bytes, mode: str) -> PostResult:
    """An audio route's answer, classified (the dictation id is attached by the caller)."""
    if status == 200:
        try:
            data = json.loads(payload.decode("utf-8", "replace"))
        except (ValueError, UnicodeDecodeError):
            data = None
        text = data.get("text") if isinstance(data, dict) else None
        if not isinstance(text, str):
            return PostResult("no_text", "no-text", status, "",
                              "the app's reply had no text (unexpected response)")
        text = " ".join(text.split())
        if not text:
            return PostResult("empty", "empty", status, "",
                              "nothing was heard — press the key, speak, then press it again")
        return PostResult("ok", "ok", status, text, "")

    message = _error_message(payload)
    if status == 401:
        return PostResult("unauthorized", "unauthorized", status, "", _unauthorized_message())
    if status == 503:
        text = "the app has no transcription worker online"
        if message:
            text += f" ({message})"
        text += " — is the GPU worker up? (make status)"
        return PostResult("http_error", "worker-offline", status, "", text)
    if status in (404, 405) and mode == "translate" and message in (
            "", "Method Not Allowed", "Not Found", "Not Found."):
        return PostResult("http_error", "no-endpoint", status, "",
                          "this app build has no /v1/audio/translations yet — use the plain "
                          "dictation key for now")
    text = f"the app returned HTTP {status}"
    if message:
        text += f": {message}"
    return PostResult("http_error", "http-error", status, "", text)


def fetch_vocabulary_prompt(config: Config, timeout: int = VOCAB_TIMEOUT) -> str:
    """The saved terms in the shape the app itself sends (`Names and terms: …`), capped by budget."""
    url = config.app_url + "/api/vocabulary"
    request = urllib.request.Request(url)
    if config.password:
        request.add_header("Authorization", f"Bearer {config.password}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if int(getattr(response, "status", 200)) != 200:
                return ""
            data = json.loads(response.read(1024 * 1024).decode("utf-8", "replace"))
    except urllib.error.HTTPError as exc:
        with contextlib.suppress(Exception):
            exc.close()
        log(f"vocabulary unavailable (HTTP {exc.code}); sending no prompt")
        return ""
    except (urllib.error.URLError, http.client.HTTPException, OSError, ValueError, TimeoutError):
        log("vocabulary unavailable; sending no prompt")
        return ""
    if not isinstance(data, dict) or not data.get("on", True):
        return ""
    budget = data.get("budget")
    if not isinstance(budget, int) or budget <= 0:
        budget = 550
    block = ""
    for term in data.get("terms") or []:
        if not isinstance(term, dict) or not term.get("enabled", True):
            continue
        text = " ".join(str(term.get("term") or "").split())
        if not text:
            continue
        separator = ", " if block else "Names and terms: "
        if len(block) + len(separator) + len(text) > budget:
            break
        block += separator + text
    return block


TEXT_TRANSLATE_PATH = "/v1/text/translate"


@dataclasses.dataclass
class TranslateResult:
    ok: bool
    text: str = ""
    code: int | None = None
    error: str = ""              # the server's own message, or a short local explanation
    skipped: bool = False        # source == target: nothing translated, so nothing cleaned either


def translate_text(config: Config, text: str, target: str, source: str | None = None,
                   timeout: int = REQUEST_TIMEOUT, style: str | None = None,
                   headers: dict | None = None) -> TranslateResult:
    """POST /v1/text/translate — used when the target is not English (the server has the terms).

    `style` (GS-6): the take's clean-up style rides on the translation (one model call); None sends no style, so
    the request is byte-identical to before.
    """
    payload = {"text": text, "target": target, "source": source}
    if style:
        payload["style"] = normalise_cleanup_style(style)
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(config.app_url + TEXT_TRANSLATE_PATH, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Accept", "application/json")
    if config.password:
        request.add_header("Authorization", f"Bearer {config.password}")
    for name, value in (headers or {}).items():      # P8.1: X-Dictation-Id (+ the app labels with style auto)
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 200))
            payload = response.read(1024 * 1024)
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
        try:
            payload = exc.read(1024 * 1024)
        except Exception:
            payload = b""
        finally:
            with contextlib.suppress(Exception):
                exc.close()
        message = _error_message(payload)
        return TranslateResult(False, code=status,
                               error=message or f"the app answered HTTP {status}")
    except (urllib.error.URLError, http.client.HTTPException, OSError, TimeoutError):
        return TranslateResult(False, error="the app didn't answer")
    if status != 200:
        return TranslateResult(False, code=status,
                               error=_error_message(payload) or f"the app answered HTTP {status}")
    try:
        data = json.loads(payload.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        data = None
    translated = data.get("text") if isinstance(data, dict) else None
    if not isinstance(translated, str) or not translated.strip():
        return TranslateResult(False, code=status, error="the app returned no text")
    return TranslateResult(True, text=" ".join(translated.split()), code=status,
                           skipped=bool(data.get("skipped")) if isinstance(data, dict) else False)


def translate_error_message(error: str) -> str:
    """The owner-facing copy: `Couldn't translate — <server reason>` (never doubled)."""
    detail = " ".join(str(error or "").split()) or "the app didn't answer"
    if detail.lower().startswith("couldn't translate"):
        return detail
    return f"Couldn't translate — {detail}"


# --------------------------------------------------------------------------- clean-up (P8 GS-6)
# The Linux half of the Mac's `Cleanup.swift` (design #58, owner decisions 29 Oct): on any clean-up failure the
# transcript is pasted AS SPOKEN and the pill says why; Retry clean-up copies, never pastes twice. Shared vectors:
# dictate/testdata/cleanup.json. Nothing here logs or returns the dictated text in an error.
CLEANUP_PATH = "/v1/text/cleanup"
TEXT_MODEL_PATH = "/api/textmodel"
GPU_SHARE_PATH = "/api/gpu-share"
GPU_POLICIES = ("off", "smart", "always")
VOCABULARY_PREFIX = "Names and terms: "
ECHO_MIN_TERMS = 3
ECHO_SHARE = 0.7
_WORD_RE = re.compile(r"\w+")


@dataclasses.dataclass
class CleanupResult:
    """What `POST /v1/text/cleanup` came to.

    kind: `cleaned` (paste `text`) · `guarded` (a server guard returned the input: paste it silently, `reason`
    goes to the log) · `dictionary-echo` (422: nothing is pasted) · `fallback` (paste the transcript as spoken;
    `fallback` = too-slow | no-text-model | failed, `reason` = why it failed, never the dictated text) ·
    `as-spoken` (the owner chose As spoken while it ran) · `dropped` (a new take cancelled a Retry clean-up).
    """
    kind: str
    text: str = ""
    reason: str = ""
    fallback: str = ""
    model: str = ""
    code: str = ""                # the app's error code (`bad_style`, …), never a text
    status: int = 0               # the HTTP status (0 = no answer)


def cleanup_fallback_line(fallback: str, reason: str = "") -> str:
    """The pill/tooltip wording for a fallback (the Mac's `fallbackLine`)."""
    if fallback == "too-slow":
        return "Clean-up took too long"
    if fallback == "no-text-model":
        return "No text model — set one in System → Text model"
    return f"Couldn't clean up: {' '.join(str(reason or '').split())}"


def cleanup_pill_line(fallback: str, reason: str = "") -> str:
    """The pill's own line 2 for a fallback: the reason alone, capitalised (the title says "as spoken")."""
    if fallback in ("too-slow", "no-text-model"):
        return cleanup_fallback_line(fallback)
    text = " ".join(str(reason or "").split())
    return text[:1].upper() + text[1:]


def cleanup_log_message(fallback: str, reason: str = "") -> str:
    """The plan's lower-case wording for the log (the Mac's `CleanupFallback.message`)."""
    if fallback == "too-slow":
        return "clean-up took too long"
    if fallback == "no-text-model":
        return "no text model — set one in System → Text model"
    return f"couldn't clean up: {reason}"


def _cleanup_reason(detail: str, status: int) -> str:
    """`Couldn't clean up — <reason>` → `<reason>`; empty → `the app answered HTTP n`."""
    text = " ".join(str(detail or "").split())
    if not text:
        return f"the app answered HTTP {status}"
    for prefix in ("Couldn't clean up — ", "Couldn't clean up: ", "Couldn't clean up - "):
        if text.startswith(prefix) and text[len(prefix):]:
            return text[len(prefix):]
    return text


def classify_cleanup(status: int, payload: bytes | None) -> CleanupResult:
    """The answer, classified (plan §4.1 / API-CONTRACT "Dictation clean-up")."""
    try:
        data = json.loads((payload or b"").decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        data = None
    data = data if isinstance(data, dict) else {}
    code = data.get("code") if isinstance(data.get("code"), str) else ""
    if status == 200:
        text = data.get("text")
        if not isinstance(text, str) or not text.strip():
            return CleanupResult("fallback", fallback="failed", reason="the app returned no text")
        text = text.strip()                       # a dictation keeps its line breaks (a cleaned list)
        if data.get("cleaned") is False:
            reason = data.get("reason")
            return CleanupResult("guarded", text=text,
                                 reason=reason.strip() if isinstance(reason, str) and reason.strip() else "guard")
        model = data.get("model")
        return CleanupResult("cleaned", text=text, model=model if isinstance(model, str) else "")
    if status == 422 and code == "dictionary_echo":
        return CleanupResult("dictionary-echo")
    if status == 409 and code in ("no_text_model", ""):
        return CleanupResult("fallback", fallback="no-text-model")
    if status == 504:
        return CleanupResult("fallback", fallback="too-slow")
    if status == 401:
        return CleanupResult("fallback", fallback="failed", reason="the app rejected the password")
    if status in (404, 405):
        return CleanupResult("fallback", fallback="failed", reason="this app build has no clean-up yet")
    return CleanupResult("fallback", fallback="failed",
                         reason=_cleanup_reason(_error_message(payload or b""), status), code=code, status=status)


def classify_cleanup_transport(error: str) -> CleanupResult:
    """No HTTP answer: a timeout is "too slow", anything else "the app didn't answer"."""
    if "timed out" in str(error or "").lower():
        return CleanupResult("fallback", fallback="too-slow", code="client-timeout")
    return CleanupResult("fallback", fallback="failed", reason="the app didn't answer")


def is_bad_style(status: int, code: str = "", detail: str = "") -> bool:
    """An older app refusing a P8.1 style (`422 bad_style`, or a 422 that names the style)."""
    if code == "bad_style":
        return True
    return int(status or 0) == 422 and "style" in str(detail or "").lower()


def cleanup_body(text: str, style: str, language: str | None, timeout_sec: int) -> bytes:
    """`{text, style, language?, timeout_sec}`; `auto`/empty language is not sent."""
    payload = {"text": text, "style": normalise_cleanup_style(style),
               "timeout_sec": parse_cleanup_timeout(timeout_sec)}
    if language and language != "auto":
        payload["language"] = language
    return json.dumps(payload, sort_keys=True).encode("utf-8")


def _cleanup_request(config: Config, body: bytes, wait: float, headers: dict | None = None) -> CleanupResult:
    request = urllib.request.Request(config.app_url + CLEANUP_PATH, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Accept", "application/json")
    if config.password:
        request.add_header("Authorization", f"Bearer {config.password}")
    for name, value in (headers or {}).items():      # P8.1: X-Dictation-Id (+ the app labels with style auto)
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=max(0.1, wait)) as response:
            return classify_cleanup(int(getattr(response, "status", 200)), response.read(1024 * 1024))
    except urllib.error.HTTPError as exc:
        try:
            payload = exc.read(1024 * 1024)
        except Exception:                        # the body is optional detail
            payload = b""
        finally:
            with contextlib.suppress(Exception):
                exc.close()
        return classify_cleanup(int(exc.code), payload)
    except (TimeoutError, socket.timeout):
        return classify_cleanup_transport("timed out")
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        if isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason or ""):
            return classify_cleanup_transport("timed out")
        return classify_cleanup_transport(str(reason or exc))
    except (http.client.HTTPException, OSError) as exc:
        return classify_cleanup_transport(exc.__class__.__name__)


class CleanupCall:
    """One clean-up request that the first of (the answer, the deadline, `stop()`) ends.

    The request runs on a daemon thread; `wait()` blocks the caller (the GUI's worker thread) for at most
    `CLEANUP_TIMEOUT_SEC + 2` s. `stop(kind)` — As spoken, or a new take dropping a Retry clean-up — returns at
    once from `wait()`; a late answer is ignored.
    """

    def __init__(self, config: Config, text: str, style: str, language: str | None, timeout_sec: int,
                 *, deadline: float | None = None, request=None, headers: dict | None = None):
        self.wait_seconds = (float(deadline) if deadline is not None
                             else parse_cleanup_timeout(timeout_sec) + CLEANUP_CLIENT_SLACK)
        self._body = cleanup_body(text, style, language, timeout_sec)
        self._config = config
        self._request = request or _cleanup_request
        self._headers = dict(headers or {})
        self.started = 0.0                        # P8.1: when the request went out (the report's cleanup.sec)
        self.client_timeout = False               # P8.1: the client gave up with no answer from the app
        self._done = threading.Event()
        self._lock = threading.Lock()
        self._result: CleanupResult | None = None

    def _finish(self, result: CleanupResult) -> bool:
        with self._lock:
            if self._result is not None:
                return False
            self._result = result
        self._done.set()
        return True

    def stop(self, kind: str = "as-spoken") -> bool:
        """End the wait now (`as-spoken` or `dropped`). False when it had already ended."""
        return self._finish(CleanupResult(kind))

    def wait(self) -> CleanupResult:
        def run():
            try:
                if self._headers and self._request is _cleanup_request:
                    result = self._request(self._config, self._body, self.wait_seconds, self._headers)
                else:
                    result = self._request(self._config, self._body, self.wait_seconds)
            except Exception as exc:              # never lose the take to a client bug: paste as spoken
                result = CleanupResult("fallback", fallback="failed",
                                       reason=f"the clean-up failed ({exc.__class__.__name__})")
            self._finish(result)

        if self._done.is_set():
            return self._result                   # QA-3: stopped before it started — nothing is sent
        self.started = time.monotonic()
        threading.Thread(target=run, daemon=True, name="dictate-cleanup").start()
        if not self._done.wait(self.wait_seconds):
            if self._finish(CleanupResult("fallback", fallback="too-slow")):
                self.client_timeout = True        # the deadline won: the app never answered
        return self._result


def cleanup_text(config: Config, text: str, style: str, language: str | None, timeout_sec: int,
                 *, deadline: float | None = None) -> CleanupResult:
    """POST /v1/text/cleanup and wait at most `timeout_sec + 2` s. Never raises: every failure is a fallback."""
    return CleanupCall(config, text, style, language, timeout_sec, deadline=deadline).wait()


def vocabulary_words(text: str) -> list[str]:
    """Python `re.findall(r"\\w+", text.casefold())` — the server's own word rule."""
    return _WORD_RE.findall(str(text or "").casefold())


def vocabulary_terms(prompt: str) -> list[str]:
    """The terms of a prompt we sent (`Names and terms: A, B, C`)."""
    prompt = str(prompt or "")
    if not prompt.startswith(VOCABULARY_PREFIX):
        return []
    return [term for term in prompt[len(VOCABULARY_PREFIX):].split(", ") if vocabulary_words(term)]


def is_vocabulary_echo(text: str, prompt: str) -> bool:
    """True when `text` is the dictionary recited back (the server's `vocabulary_echo`, always on in the client):
    ≥ 3 terms appear, terms + the lead-in cover ≥ 70 % of the words, and it reads as a list (`,` or `،`)."""
    terms = vocabulary_terms(prompt)
    text = str(text or "")
    if not text or not terms or ("," not in text and "،" not in text):
        return False
    words = vocabulary_words(text)
    if not words:
        return False
    phrases = [(vocabulary_words(term), True) for term in terms] + [(vocabulary_words(VOCABULARY_PREFIX), False)]
    vocab = {word for phrase, _ in phrases for word in phrase}
    if sum(1 for word in words if word in vocab) / len(words) < ECHO_SHARE:
        return False                              # cheap bound first: ordinary dictation stops here
    covered = [False] * len(words)
    matched = 0
    for phrase, is_term in phrases:
        size = len(phrase)
        if not size or size > len(words):
            continue
        hit = False
        for start in range(len(words) - size + 1):
            if words[start:start + size] == phrase:
                hit = True
                for index in range(start, start + size):
                    covered[index] = True
        if hit and is_term:
            matched += 1
    return matched >= ECHO_MIN_TERMS and sum(covered) / len(words) >= ECHO_SHARE


def _app_get_json(config: Config, path: str, timeout: int = HEALTH_TIMEOUT, *, method: str = "GET",
                  body: dict | None = None) -> tuple[int, object]:
    """(status, JSON body) for a small app call; status 0 = no answer. Never raises."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(config.app_url + path, data=data, method=method)
    request.add_header("Accept", "application/json")
    if data is not None:
        request.add_header("Content-Type", "application/json")
    if config.password:
        request.add_header("Authorization", f"Bearer {config.password}")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, payload = int(getattr(response, "status", 200)), response.read(1024 * 1024)
    except urllib.error.HTTPError as exc:
        with contextlib.suppress(Exception):
            exc.close()
        return int(exc.code), None
    except (urllib.error.URLError, http.client.HTTPException, OSError, TimeoutError):
        return 0, None
    try:
        return status, json.loads(payload.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        return status, None


TEXT_MODEL_SOURCES = {"lmstudio": "LM Studio", "ollama": "Ollama", "builtin": "Built-in", "cloud": "Cloud"}


def text_model_status_from(data) -> dict:
    """`GET /api/textmodel` reduced to what Settings → Clean up shows: {state: ready|no-model|cloud, …}."""
    data = data if isinstance(data, dict) else {}
    source = str(data.get("source") or "")
    if source == "cloud":
        return {"state": "cloud"}
    model = str(data.get("model") or "")
    builtin = data.get("builtin")
    if source == "builtin" and isinstance(builtin, dict) and isinstance(builtin.get("model"), str):
        model = builtin["model"]
    if not data.get("ready") or not model:
        return {"state": "no-model", "reason": str(data.get("reason") or "")}
    return {"state": "ready", "model": model, "source": TEXT_MODEL_SOURCES.get(source, source)}


def text_model_status(config: Config) -> dict:
    """Settings → Clean up's read-only text model row (never calls a model). `unknown` when it can't be read."""
    status, data = _app_get_json(config, TEXT_MODEL_PATH)
    if status == 0:
        return {"state": "unknown", "reason": "the app didn't answer"}
    if status == 401:
        return {"state": "unknown", "reason": "wrong password"}
    if status != 200 or not isinstance(data, dict):
        return {"state": "unknown", "reason": f"the app answered HTTP {status}"}
    return text_model_status_from(data)


def gpu_policy(config: Config) -> str | None:
    """GET /api/gpu-share → off | smart | always (None when it could not be read). Not a dictate.conf key."""
    status, data = _app_get_json(config, GPU_SHARE_PATH)
    policy = data.get("policy") if status == 200 and isinstance(data, dict) else None
    return policy if policy in GPU_POLICIES else None


def set_gpu_policy(config: Config, policy: str) -> str:
    """PUT /api/gpu-share {policy}: the policy the app now has, `wrong-password` or `failed`."""
    if policy not in GPU_POLICIES:
        raise ValueError(f"not a GPU sharing policy: {policy!r}")
    status, data = _app_get_json(config, GPU_SHARE_PATH, method="PUT", body={"policy": policy})
    if status == 401:
        return "wrong-password"
    answer = data.get("policy") if status == 200 and isinstance(data, dict) else None
    return answer if answer in GPU_POLICIES else "failed"


def test_connection(config: Config, timeout: int = HEALTH_TIMEOUT) -> dict:
    """The Settings window's Test: `Connected · model · 96 ms`, wrong password, or unreachable."""
    url = config.app_url + "/api/health"
    request = urllib.request.Request(url)
    request.add_header("Accept", "application/json")
    if config.password:
        request.add_header("Authorization", f"Bearer {config.password}")
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read(1024 * 1024)
    except urllib.error.HTTPError as exc:
        with contextlib.suppress(Exception):
            exc.close()
        if int(exc.code) == 401:
            return {"ok": False, "reason": "password",
                    "message": "Wrong password — the app answered 401."}
        return {"ok": False, "reason": "http", "message": f"The app answered HTTP {exc.code}."}
    except (urllib.error.URLError, http.client.HTTPException, OSError, TimeoutError):
        return {"ok": False, "reason": "unreachable", "message": f"Can't reach {config.app_url}"}
    elapsed_ms = int((time.monotonic() - started) * 1000)
    try:
        data = json.loads(payload.decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        data = {}
    worker = data.get("worker") if isinstance(data, dict) else None
    model = None
    if isinstance(worker, dict):
        model = worker.get("loaded_model") or worker.get("model")
    return {"ok": True, "reason": "ok", "model": model or config.model, "ms": elapsed_ms,
            "message": ""}


# --------------------------------------------------------------------------- typing
TYPING_TIMEOUT = 30              # wtype / wl-copy: one take's text is small
XDOTOOL_TIMEOUT = 60             # xdotool types at `--delay 1`, so a long take needs longer


def is_latin_text(text: str) -> bool:
    """True for ASCII/Latin text. xdotool types X11 keysyms, so Arabic/CJK would come out mangled."""
    return str(text or "").isascii()


def _run_typer(argv: list[str], *, text: str | None = None,
               timeout: int = TYPING_TIMEOUT) -> tuple[bool, str]:
    """Run one typing helper: (ok, why not — its first stderr line, or the exit status)."""
    kwargs: dict = {"timeout": timeout, "capture_output": True, "check": False}
    if text is None:
        kwargs["stdin"] = subprocess.DEVNULL        # never let a helper wait on our stdin
    else:
        kwargs["input"] = text.encode("utf-8")
    try:
        done = subprocess.run(argv, **kwargs)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, exc.__class__.__name__
    if done.returncode == 0:
        return True, ""
    lines = (done.stderr or b"").decode("utf-8", "replace").strip().splitlines()
    return False, (lines[0].strip()[:120] if lines else f"exit {done.returncode}")


def _xdotool() -> str | None:
    """xdotool needs an X11 display: it reaches an XWayland window, never a native Wayland one."""
    if not os.environ.get("DISPLAY"):
        return None
    return shutil.which("xdotool")


def _set_clipboard(text: str, clipboard, logger) -> str:
    """Put the text on the clipboard: the app's GTK one first, then wl-copy. '' when both failed."""
    if clipboard is not None:
        try:
            if clipboard(text):
                return "Gtk"
        except Exception:                        # a broken clipboard must never lose the take
            logger("the Gtk clipboard fallback failed")
    wl_copy = shutil.which("wl-copy")
    if wl_copy:
        # wl-copy forks a child that keeps serving the selection and inherits stdout/stderr: captured pipes never
        # reach EOF, so run() sat out the whole 30 s timeout on every take (KDE, 11 Nov). Nothing is captured here.
        try:
            done = subprocess.run([wl_copy], input=text.encode("utf-8"), stdout=subprocess.DEVNULL,
                                  stderr=subprocess.DEVNULL, timeout=TYPING_TIMEOUT, check=False)
            why = "" if done.returncode == 0 else f"exit {done.returncode}"
        except (OSError, subprocess.SubprocessError) as exc:
            why = exc.__class__.__name__
        if not why:
            return "wl-copy"
        logger(f"wl-copy failed ({why})", secret=text)
    return ""


def set_clipboard(text: str, clipboard=None, logger=log) -> str:
    """The clipboard half of a delivery, on its own: `Gtk`, `wl-copy` or "".

    Public because the KDE portal path needs it in a specific order: the text goes on the clipboard
    on the GTK thread (D2: it stays there), and only then does a worker thread press the chord.
    """
    return _set_clipboard(text, clipboard, logger)


def _paste_tail(text: str, source: str, logger) -> str:
    """The clipboard tail of the chain: an xdotool Ctrl+V when it can reach the window, else `copied`."""
    xdotool = _xdotool()
    if xdotool:
        ok, why = _run_typer([xdotool, "key", "--clearmodifiers", "ctrl+v"])
        if ok:
            logger(f"pasted via the clipboard ({source}) with an xdotool Ctrl+V")
            return "pasted"
        logger(f"xdotool ctrl+v failed ({why}); the text stays on the clipboard", secret=text)
    logger(f"copied via the clipboard ({source})")
    return "copied"


# --------------------------------------------------------------------------- clipboard restore (owner, 30 Oct)
# Like the Mac (RESTORE_CLIPBOARD): when the text went in through the clipboard and a paste chord, the owner's
# previous clipboard is put back a moment later — only if the clipboard still holds our text (nothing else changed
# it meanwhile). Text left for the owner's own Ctrl+V (copied / portal denied) is never restored over. A clipboard
# that cannot be read is unknown, never "empty": it is never cleared. A password manager's entry is never copied
# into this process. Never logs clipboard contents, only type names and counts.
#
# The delay is LONGER than the Mac's 0.4 s on purpose (review W4): a synthetic Ctrl+V on Linux reaches the target
# app later — XWayland, and the KDE portal's chord goes through the compositor — and the app reads the clipboard
# only when it handles the key. Restoring too early would paste the OWNER's old clipboard. 1.0 s after the
# clipboard + xdotool chain, 1.5 s after a portal press.
CLIPBOARD_RESTORE_DELAY = 1.0
CLIPBOARD_RESTORE_DELAY_PORTAL = 1.5
CLIPBOARD_TOOL_TIMEOUT = 2.0
CLIPBOARD_MAX_BYTES = 16 * 1024 * 1024
CLIPBOARD_SNAPSHOT_TTL = 60.0     # a snapshot no delivery used within this long is taken again, never reused
_TEXT_TYPES = ("text/plain;charset=utf-8", "text/plain", "UTF8_STRING", "STRING", "TEXT")


@dataclasses.dataclass
class ClipboardSnapshot:
    """What was on the clipboard: (type, bytes) pairs in preference order; [] = it was empty. `private`: a
    password manager marked it (x-kde-passwordManagerHint) — nothing was read and nothing is restored."""
    entries: list
    private: bool = False


def is_password_manager_entry(types) -> bool:
    """KDE's (and KeePassXC's) marker for a secret on the clipboard: `x-kde-passwordManagerHint`."""
    return any("passwordmanagerhint" in str(t).lower() for t in types or ())


def preserved_type(types) -> str | None:
    """The one representation the command-line tools can put back (wl-copy/xclip offer one type per call):
    text first (it is what a paste of the owner's words needs), else an image, else the first MIME type."""
    offered = [str(t).strip() for t in types or () if str(t).strip()]
    for wanted in _TEXT_TYPES:
        if wanted in offered:
            return wanted
    for name in offered:
        if name.startswith("image/"):
            return name
    for name in offered:
        if "/" in name and not name.startswith(("x-special/", "application/x-kde")):
            return name
    return None


class SystemClipboard:
    """The session clipboard through wl-paste/wl-copy (Wayland) or xclip (X11). Every call is bounded (2 s), so a
    clipboard owner that does not answer can never hang a take; every failure is None/False, never an exception.
    Do not call it from the GTK main loop while this app may own the clipboard (GTK would have to answer)."""

    def __init__(self, run=None, which=shutil.which, environ=None):
        self._run = run or subprocess.run
        self._which = which
        self._env = os.environ if environ is None else environ

    def _tool(self) -> str:
        if self._env.get("WAYLAND_DISPLAY") and self._which("wl-paste") and self._which("wl-copy"):
            return "wl"
        if self._env.get("DISPLAY") and self._which("xclip"):
            return "x"
        return ""

    def available(self) -> bool:
        return bool(self._tool())

    def _read(self, argv) -> tuple[int, bytes]:
        try:
            done = self._run(argv, stdin=subprocess.DEVNULL, capture_output=True,
                             timeout=CLIPBOARD_TOOL_TIMEOUT, check=False)
        except (OSError, subprocess.SubprocessError):
            return -1, b""
        return done.returncode, done.stdout or b""

    def _write(self, argv, data: bytes) -> bool:
        try:
            # xclip stays behind to serve the selection: never wait on its stdout.
            done = self._run(argv, input=data, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             timeout=CLIPBOARD_TOOL_TIMEOUT, check=False)
        except (OSError, subprocess.SubprocessError):
            return False
        return done.returncode == 0

    def types(self) -> list[str] | None:
        tool = self._tool()
        if tool == "wl":
            code, out = self._read(["wl-paste", "--list-types"])
        elif tool == "x":
            code, out = self._read(["xclip", "-selection", "clipboard", "-o", "-t", "TARGETS"])
        else:
            return None
        if code != 0:
            # QA-1: a timeout, a missing tool or "Nothing is copied" all look alike here, so the answer is
            # "unknown" — never "empty", which would make the restore clear the owner's clipboard.
            return None
        return out.decode("utf-8", "replace").split()

    def snapshot(self) -> ClipboardSnapshot | None:
        types = self.types()
        if types is None:
            return None
        if is_password_manager_entry(types):
            return ClipboardSnapshot([], private=True)     # never read a secret into this process
        chosen = preserved_type(types)
        if chosen is None:
            return None
        if self._tool() == "wl":
            code, data = self._read(["wl-paste", "--no-newline", "--type", chosen])
        else:
            code, data = self._read(["xclip", "-selection", "clipboard", "-o", "-t", chosen])
        if code != 0 or len(data) > CLIPBOARD_MAX_BYTES:
            return None
        return ClipboardSnapshot([(chosen, data)])

    def text(self) -> str | None:
        tool = self._tool()
        if tool == "wl":
            code, out = self._read(["wl-paste", "--no-newline"])
        elif tool == "x":
            code, out = self._read(["xclip", "-selection", "clipboard", "-o"])
        else:
            return None
        return out.decode("utf-8", "replace") if code == 0 else None

    def restore(self, snapshot: ClipboardSnapshot) -> bool:
        tool = self._tool()
        if not tool:
            return False
        if not snapshot.entries:
            if tool == "wl":
                return self._write(["wl-copy", "--clear"], b"")
            return self._write(["xclip", "-selection", "clipboard", "-i"], b"")
        mime, data = snapshot.entries[0]
        if tool == "wl":
            return self._write(["wl-copy", "--type", mime], data)
        return self._write(["xclip", "-selection", "clipboard", "-t", mime, "-i"], data)


def _start_timer(seconds: float, function) -> object:
    timer = threading.Timer(seconds, function)
    timer.daemon = True
    timer.start()
    return timer


class ClipboardKeeper:
    """Snapshot before our text goes on the clipboard, put the owner's back after a paste.

    `prepare()` before the write (idempotent until the delivery ends), then `pasted(text)` (restore in 0.4 s if
    the clipboard still holds `text`) or `left()` (the text stays for the owner's own paste: nothing restored).
    `cancel()` when the app copies something on purpose (Copy, Retry clean-up): a pending restore must never
    overwrite it. A paste while a restore is pending keeps the owner's snapshot (it is still the right one).
    `main_thread_guard` (the GUI sets it): a `prepare()` on the main thread — the GTK loop, which may have to
    answer the clipboard read itself — takes no snapshot, so that delivery is simply not restored.
    """

    def __init__(self, clipboard=None, *, delay: float = CLIPBOARD_RESTORE_DELAY,
                 portal_delay: float = CLIPBOARD_RESTORE_DELAY_PORTAL, logger=log, schedule=_start_timer,
                 main_thread_guard: bool = False):
        self.clipboard = clipboard if clipboard is not None else SystemClipboard()
        self.delay = delay
        self.portal_delay = portal_delay
        self.main_thread_guard = main_thread_guard
        self.log = logger
        self._schedule = schedule
        self._lock = threading.Lock()
        self._saved: ClipboardSnapshot | None = None
        self._prepared = False
        self._prepared_at = 0.0
        self._ours = ""
        self._timer = None
        self._token = 0

    @property
    def pending(self) -> bool:
        return self._timer is not None

    def prepare(self) -> None:
        if self.main_thread_guard and threading.current_thread() is threading.main_thread():
            if self._prepared and time.monotonic() - self._prepared_at < CLIPBOARD_SNAPSHOT_TTL:
                return                            # a worker thread already took it (no lock: never wait here)
            if self._lock.acquire(blocking=False):    # an older pending snapshot is not this paste's: drop it
                try:
                    self._saved = None
                    self._cancel_timer()
                finally:
                    self._lock.release()
            _log_once_to(self.log, "paste: the clipboard was not read on the GTK loop — this paste is not restored")
            return
        with self._lock:
            if self._prepared and time.monotonic() - self._prepared_at < CLIPBOARD_SNAPSHOT_TTL:
                return
            pending, ours, saved = self._timer is not None, self._ours, self._saved
            self._cancel_timer()
        if pending and saved is not None and self.clipboard.text() == ours:
            kept = saved                          # our last paste still holds it: the owner's items are these
        else:
            kept = self.clipboard.snapshot()
            if kept is None:
                self.log("paste: could not read the clipboard — it will not be restored")
            elif kept.private:
                self.log("paste: not restoring a password-manager entry")
                kept = None
        with self._lock:
            self._saved, self._prepared, self._prepared_at = kept, True, time.monotonic()

    def pasted(self, text: str, *, portal: bool = False) -> None:
        with self._lock:
            self._prepared = False
            if self._saved is None:
                return
            self._ours = text
            self._token += 1
            token = self._token
            delay = self.portal_delay if portal else self.delay
            self._timer = self._schedule(delay, lambda: self._finish(token))

    def left(self) -> None:
        with self._lock:
            self._prepared = False
            self._saved = None
            self._cancel_timer()

    def cancel(self) -> None:
        self.left()

    def _cancel_timer(self) -> None:
        timer, self._timer = self._timer, None
        self._token += 1
        if timer is not None and hasattr(timer, "cancel"):
            timer.cancel()

    def _finish(self, token: int) -> None:
        with self._lock:
            if token != self._token or self._saved is None:
                return
            saved, ours = self._saved, self._ours
        current = self.clipboard.text()
        with self._lock:
            # S3: a new paste, prepare or Copy while the clipboard was being read takes over — never restore then.
            if token != self._token:
                return
            if current != ours:
                self._saved, self._timer = None, None
                self._token += 1
                self.log("paste: clipboard changed meanwhile — not restoring")
                return
        # Outside the lock (the GTK loop's Copy must never wait on a subprocess). The timer marker stays set until
        # it is done, so a prepare() meanwhile still counts as "pending" and keeps the owner's snapshot.
        restored = self.clipboard.restore(saved)
        with self._lock:
            if token == self._token:
                self._saved, self._timer = None, None
                self._token += 1
        if restored:
            self.log(f"paste: clipboard restored ({len(saved.entries)} item(s))")
        else:
            self.log("paste: could not restore the clipboard")


def type_text(text: str, clipboard=None, logger=log, keeper: ClipboardKeeper | None = None) -> str | None:
    """Put the text at the cursor: `wtype`, then `xdotool`, then the clipboard (+ an xdotool Ctrl+V).

    KWin does not implement `zwp_virtual_keyboard_v1`, so `wtype` fails on KDE Wayland with
    "Compositor does not support the virtual keyboard protocol" (owner's log, 24 Oct). Then:
    `xdotool type` for ASCII when `DISPLAY` is set (an XWayland target accepts it), else the
    clipboard and an `xdotool key ctrl+v`, else the clipboard alone for a manual paste.

    Returns 'typed' (wtype or xdotool typed it), 'pasted' (on the clipboard and Ctrl+V was sent),
    'copied' (only on the clipboard) or None when nothing worked. Never logs the text.

    This is the chain without the Remote Desktop portal; `portal_deliver` puts the portal in front of
    it, which is what a KDE Wayland session uses (a native Wayland window ignores the X11 Ctrl+V).
    `keeper` (owner, 30 Oct): when the clipboard path pastes, the owner's previous clipboard comes back.
    """
    if not text:
        return None

    wtype = shutil.which("wtype")
    if wtype:
        ok, why = _run_typer([wtype, "-"], text=text)
        if ok:
            if keeper is not None:
                keeper.left()                    # typed: the clipboard was never touched
            return "typed"
        logger(f"wtype failed ({why}); trying xdotool", secret=text)
    else:
        logger("wtype is not installed; trying xdotool")

    xdotool = _xdotool()
    if xdotool and is_latin_text(text):
        ok, why = _run_typer([xdotool, "type", "--clearmodifiers", "--delay", "1", "--", text],
                             timeout=XDOTOOL_TIMEOUT)
        if ok:
            logger("typed via xdotool")
            if keeper is not None:
                keeper.left()
            return "typed"
        logger(f"xdotool type failed ({why}); trying the clipboard", secret=text)
    elif xdotool:
        logger("the text is not Latin — xdotool can't type it; trying the clipboard")

    if keeper is not None:
        keeper.prepare()
    source = _set_clipboard(text, clipboard, logger)
    if not source:
        if keeper is not None:
            keeper.left()
        return None
    how = _paste_tail(text, source, logger)
    if keeper is not None:
        keeper.pasted(text) if how == "pasted" else keeper.left()
    return how


def portal_deliver(text: str, press, *, copied: str = "", clipboard=None,
                   pattern: str = DEFAULT_PASTE_CHORD, settle: float = 0.0,
                   logger=log, keeper: ClipboardKeeper | None = None) -> str | None:
    """The KDE portal delivery: clipboard first, then only the chord through the portal.

    `press(pattern)` presses one chord (`pasted`/`denied`/`lost`/`unavailable`/`timeout`) and never
    types the text: the transcript is never synthesized as keysyms, so Arabic and CJK arrive intact.
    `copied` is where an earlier `set_clipboard()` put the text (the GUI does that on the GTK thread);
    without it the text is put on the clipboard here (wl-copy).

    Returns 'portal-pasted', 'portal-denied' (the dialog said no — the text is on the clipboard), or
    the ordinary chain's 'pasted'/'copied', or None when nothing could hold the text. A lost, timed-out
    or unavailable portal falls back to the clipboard chain, so a take is never lost to the portal.

    Blocking by design (the chord budget is 5 s): a GUI calls this on a worker thread, never on the
    GTK main loop.
    """
    if not text:
        return None
    if keeper is not None and not copied:
        keeper.prepare()                         # the GUI prepares before its own clipboard write
    how = _portal_deliver(text, press, copied=copied, clipboard=clipboard, pattern=pattern,
                          settle=settle, logger=logger)
    if keeper is not None:
        if how in ("portal-pasted", "pasted"):
            keeper.pasted(text, portal=how == "portal-pasted")
        else:
            keeper.left()
    return how


def _portal_deliver(text: str, press, *, copied: str, clipboard, pattern: str, settle: float,
                    logger) -> str | None:
    source = copied or set_clipboard(text, clipboard, logger)
    if not source:
        logger("portal paste skipped: the text could not be put on the clipboard")
        return None
    name = normalise_paste_chord(pattern)
    if settle and settle > 0:
        # A consent dialog just closed: give the compositor a moment to focus the target field again.
        logger(f"portal: waiting {settle:.1f} s for the focus to settle after the consent dialog")
        time.sleep(float(settle))
    try:
        outcome = press(name)
    except Exception as exc:                     # a broken worker must never lose the take
        logger(f"portal paste failed ({exc.__class__.__name__}); falling back to the clipboard")
        outcome = "unavailable"
    if outcome == "pasted":
        logger(f"pasted {len(text)} characters via the KDE portal ({name})", secret=text)
        return "portal-pasted"
    if outcome == "denied":
        logger(f"the portal denied the paste ({name}); {len(text)} characters stayed on the "
               "clipboard", secret=text)
        return "portal-denied"
    logger(f"portal paste {outcome or 'failed'}; falling back to the clipboard chain", secret=text)
    return _paste_tail(text, source, logger)


def keep_failed_audio(wav_path: str | None) -> str | None:
    """Keep the take for a manual retry; never overwrite with an empty file."""
    if not wav_path:
        return None
    try:
        if os.path.getsize(wav_path) <= 0:
            return None
    except OSError:
        return None
    target = failed_wav_path()
    if os.path.abspath(wav_path) == os.path.abspath(target):
        return target
    try:
        _ensure_dir(os.path.dirname(target))
        shutil.copyfile(wav_path, target)
        os.chmod(target, 0o600)                  # P8.1: the kept take is the owner's voice — 0600, like failed.json
        log(f"saved the failed take to {target}")
        return target
    except OSError:
        return None


# --------------------------------------------------------------------------- P8.1 item 1: dictation history
# docs/API-CONTRACT.md "P8.1 — Dictation history" (Linux task) and the Mac's Dictations.swift. Every take gets an id
# (`X-Dictation-Id`, a UUID v4 made at listening and reused by Retry). The app answers with the id it stored (it may
# be its own when ours was refused); only then is the take's outcome reported (fire and forget, 2 s) — no header in
# the answer = history off or an older app, and nothing changes. Shared vectors: dictate/testdata/dictation.json.
# Nothing here logs or returns a dictated text: lengths, codes and outcomes only.
CLIENT_NAME = "linux"
DICTATIONS_PATH = "/v1/dictations"
DICTATION_REPORT_TIMEOUT = 2.0
RECENT_DICTATIONS_LIMIT = 5
RECENT_LINE_LIMIT = 48
APP_ID_LIMIT = 200
APP_NAME_LIMIT = 120
APP_CATEGORY_LIMIT = 80
REPORT_ERROR_LIMIT = 300
TAKE_MODES = ("dictate", "translate", "edit", "assistant")
DICTATION_HISTORY_PAGE = "/#/dictation"                  # the console's Dictation page (#72-1 B)
DICTATION_SETTINGS_PAGE = "/#/system?tab=dictation"      # the Keep dictation history switch (#72-2)
_DICTATION_ID_RE = re.compile(r"[A-Za-z0-9_-]{8,64}")
_CLIENT_VERSION_RE = re.compile(r"[A-Za-z0-9._+-]{1,32}")
_BIDI_CONTROLS = {chr(c) for c in list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A))}


def is_dictation_id(value) -> bool:
    """`[A-Za-z0-9_-]{8,64}` — the contract's id rule (ASCII only)."""
    return isinstance(value, str) and value.isascii() and _DICTATION_ID_RE.fullmatch(value) is not None


def new_dictation_id() -> str:
    """A take's id: a UUID v4, lower case (36 characters)."""
    return str(uuid.uuid4())


def answered_dictation_id(headers) -> str | None:
    """The `X-Dictation-Id` an answer carried (any header case), when it is a valid id; None = no history entry."""
    if headers is None:
        return None
    value = None
    getter = getattr(headers, "get", None)
    if getter is not None:
        value = getter("X-Dictation-Id")
        if value is None and isinstance(headers, dict):
            for key, item in headers.items():
                if str(key).lower() == "x-dictation-id":
                    value = item
                    break
    value = str(value or "").strip()
    return value if is_dictation_id(value) else None


def client_header(version: str = VERSION, name: str = CLIENT_NAME) -> str:
    """`linux/<version>`: the version as the contract allows it (≤ 32 of `[A-Za-z0-9._+-]`), else `dev`."""
    text = str(version or "")
    return f"{name}/{text if _CLIENT_VERSION_RE.fullmatch(text) else 'dev'}"


_CATEGORY_KEEP_RE = re.compile(r"[^A-Za-z0-9;._ -]")


def category_header(text, limit: int = 80) -> str | None:
    """`X-Dictation-App-Category` on Linux: the `.desktop` `Categories=` string sent RAW (`Development;IDE;`), only
    `A-Z a-z 0-9 ; . _ - space` kept, at most `limit` characters. The server normalises it (lower case, its own
    character set); a percent-encoded value would never match its mapping. None when nothing is left."""
    if not isinstance(text, str):
        return None
    clean = _CATEGORY_KEEP_RE.sub("", text).strip()[:max(0, int(limit))].strip()
    return clean or None


def label_header(text, limit: int) -> str | None:
    """A label header value (app id / name / category): control characters dropped, trimmed, cut to `limit` code
    points, percent-encoded UTF-8 (only `A-Z a-z 0-9 - . _ ~` kept as they are). None when nothing is left."""
    if not isinstance(text, str):
        return None
    clean = "".join(ch for ch in text if unicodedata.category(ch) != "Cc").strip()
    if not clean:
        return None
    return urllib.parse.quote(clean[:max(0, int(limit))], safe="-._~")


@dataclasses.dataclass(frozen=True)
class DictationApp:
    """The app a take goes into (labels only). `site` is a key of `SITES` matched HERE from a browser's window
    title (P8.1 item 2); the title itself is never kept, logged or sent."""
    id: str | None = None
    name: str | None = None
    category: str | None = None
    site: str | None = None


def app_headers(app: "DictationApp | None") -> dict:
    """`X-Dictation-App-Id` / `-App-Name` / `-App-Category` (encoded labels) and `X-Dictation-Site` (a fixed key)."""
    out: dict = {}
    if app is None:
        return out
    for header, value, limit in (("X-Dictation-App-Id", app.id, APP_ID_LIMIT),
                                 ("X-Dictation-App-Name", app.name, APP_NAME_LIMIT)):
        encoded = label_header(value, limit)
        if encoded:
            out[header] = encoded
    category = category_header(app.category, APP_CATEGORY_LIMIT)     # raw (QA B1): the server matches tokens
    if category:
        out["X-Dictation-App-Category"] = category
    if app.site and app.site in SITE_KEYS:
        out["X-Dictation-Site"] = app.site
    return out


def audio_headers(dictation_id: str, mode: str, target: str | None = None,
                  app: "DictationApp | None" = None, version: str = VERSION) -> dict:
    """The headers of `/v1/audio/transcriptions` and `/v1/audio/translations` for one take."""
    if not is_dictation_id(dictation_id):
        return {}
    mode = mode if mode in TAKE_MODES else "dictate"
    out = {"X-Dictation-Id": dictation_id, "X-Dictation-Client": client_header(version), "X-Dictation-Mode": mode}
    if mode == "translate" and target:
        out["X-Dictation-Target"] = str(target)
    out.update(app_headers(app))
    return out


def text_headers(dictation_id: str | None, app: "DictationApp | None" = None) -> dict:
    """`/v1/text/*`: `X-Dictation-Id` (+ the app labels when the style is auto, and on `/v1/text/edit`)."""
    out = {"X-Dictation-Id": dictation_id} if is_dictation_id(dictation_id) else {}
    out.update(app_headers(app))
    return out


def _round1(value) -> float:
    """Half away from zero, like the Mac's `(v * 10).rounded() / 10` (Python's round is half to even)."""
    return math.floor(max(0.0, float(value)) * 10 + 0.5) / 10


def report_body(*, paste: str | None = None, via: str | None = None, reason: str | None = None,
                error: str | None = None, delivered: str | None = None, cleanup: str | None = None,
                cleanup_sec: float | None = None, total_sec: float | None = None, edit: str | None = None,
                edit_via: str | None = None, assistant: str | None = None) -> dict:
    """`POST /v1/dictations/{id}/report`'s body: only the fields given (the server merges reports)."""
    body: dict = {}
    if paste:
        item = {"status": paste}
        if via:
            item["via"] = via
        if reason:
            item["reason"] = reason
        if error:
            item["error"] = str(error)[:REPORT_ERROR_LIMIT]
        body["paste"] = item
    if edit or edit_via:
        body["edit"] = {k: v for k, v in (("status", edit), ("via", edit_via)) if v}
    if assistant:
        body["assistant"] = {"outcome": assistant}
    if delivered:
        body["delivered"] = delivered
    if cleanup:
        item = {"status": cleanup}
        if cleanup_sec is not None:
            item["sec"] = _round1(cleanup_sec)
        body["cleanup"] = item
    if total_sec is not None:
        body["total_sec"] = _round1(total_sec)
    return body


def delivery_report(outcome: str, typed_via: str = "", *, delivered: str = "spoken", error: str = "",
                    as_spoken: bool = False, cleanup_timeout: bool = False, cleanup_sec: float | None = None,
                    total_sec: float | None = None, copy_reason: str | None = "access",
                    edit_status: str | None = None) -> dict | None:
    """The contract's Linux mapping (task 3): a finished take's outcome → the report body, or None (no report).

    typed → pasted/typed · Ctrl+V (xdotool) → pasted/ctrl-v · the KDE portal → pasted/portal · the portal dialog said
    no → denied/portal · only on the clipboard → copied/clipboard (+ why) · nothing could hold it → failed + error.
    A failure before a transcript exists sends nothing (the app recorded it already).
    """
    raw = outcome.endswith("-raw")
    base = outcome[:-4] if raw else outcome
    if base in ("done-typed", "done-pasted", "done-edited"):
        via = {"typed": "typed", "portal": "portal"}.get(typed_via, "ctrl-v")
        body = report_body(paste="pasted", via=via, delivered=delivered)
    elif outcome == "paste-denied":
        body = report_body(paste="denied", via="portal", delivered=delivered)
    elif base in ("done-copied", "done-edit-copied"):
        body = report_body(paste="copied", via="clipboard", reason=copy_reason, delivered=delivered)
    elif outcome == "done-cleaned-copied":
        body = report_body(paste="copied", via="clipboard", delivered="cleaned")
    elif outcome == "typing-failed":
        body = report_body(paste="failed", error=error or "paste failed")
    else:
        return None
    if raw and cleanup_timeout:
        body["cleanup"] = report_body(cleanup="client-timeout", cleanup_sec=cleanup_sec)["cleanup"]
    elif not raw and as_spoken and base in ("done-typed", "done-pasted", "done-copied", "paste-denied"):
        body["cleanup"] = {"status": "as-spoken"}
    if edit_status:
        body["edit"] = {"status": edit_status}
    if total_sec is not None:
        body["total_sec"] = _round1(total_sec)
    return body


def send_dictation_report(config: Config, dictation_id: str, body: dict,
                          timeout: float = DICTATION_REPORT_TIMEOUT) -> int:
    """POST /v1/dictations/{id}/report (2 s). The HTTP status, or 0 for no answer. Never raises, never logs a text."""
    if not is_dictation_id(dictation_id) or not body:
        return 0
    answer = app_call(config, "POST", f"{DICTATIONS_PATH}/{dictation_id}/report", json_body=body, timeout=timeout)
    return answer.status


def report_async(config: Config, dictation_id: str, body: dict, logger=log) -> "threading.Thread | None":
    """Fire and forget on a daemon thread: a slow or failing report never touches the take."""
    if not is_dictation_id(dictation_id) or not body:
        return None

    def run():
        status = send_dictation_report(config, dictation_id, body)
        logger(f"report: {', '.join(sorted(body))} -> {'HTTP ' + str(status) if status else 'no answer'}")

    thread = threading.Thread(target=run, daemon=True, name="dictate-report")
    thread.start()
    return thread


# -- a small call that never raises (every P8.1 route) -----------------------------------------------------------
@dataclasses.dataclass
class AppAnswer:
    status: int                   # 0 = no answer
    body: bytes = b""
    headers: dict = dataclasses.field(default_factory=dict)   # lower-case names
    error: str = ""               # "" · "timeout" · "unreachable"

    def json(self):
        try:
            return json.loads(self.body.decode("utf-8", "replace"))
        except (ValueError, UnicodeDecodeError):
            return None


def app_call(config: Config, method: str, path: str, *, json_body=None, data: bytes | io.BufferedReader | None = None,
             content_type: str = "", headers: dict | None = None, timeout: float = HEALTH_TIMEOUT,
             limit: int = 4 * 1024 * 1024) -> AppAnswer:
    """One request to the app (Bearer when set). Never raises; never logs the body."""
    if json_body is not None:
        data = json.dumps(json_body, sort_keys=True).encode("utf-8")
        content_type = content_type or "application/json"
    request = urllib.request.Request(config.app_url + path, data=data, method=method)
    request.add_header("Accept", "application/json")
    if content_type:
        request.add_header("Content-Type", content_type)
    if config.password:
        request.add_header("Authorization", f"Bearer {config.password}")
    for name, value in (headers or {}).items():
        request.add_header(name, value)
    try:
        with urllib.request.urlopen(request, timeout=max(0.1, float(timeout))) as response:
            return AppAnswer(int(getattr(response, "status", 200)), response.read(limit),
                             {k.lower(): v for k, v in response.headers.items()})
    except urllib.error.HTTPError as exc:
        try:
            payload = exc.read(1024 * 1024)
        except Exception:                        # the body is optional detail
            payload = b""
        finally:
            with contextlib.suppress(Exception):
                exc.close()
        found = {k.lower(): v for k, v in (exc.headers.items() if exc.headers is not None else [])}
        return AppAnswer(int(exc.code), payload, found)
    except (TimeoutError, socket.timeout):
        return AppAnswer(0, error="timeout")
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", None)
        timed = isinstance(reason, (TimeoutError, socket.timeout)) or "timed out" in str(reason or "")
        return AppAnswer(0, error="timeout" if timed else "unreachable")
    except (http.client.HTTPException, OSError, ValueError):
        return AppAnswer(0, error="unreachable")


def answer_code(data) -> str:
    """An error answer's `code`: top level (`{error, code, detail}`) or under `error` (the OpenAI shape)."""
    if not isinstance(data, dict):
        return ""
    if isinstance(data.get("code"), str) and data["code"]:
        return data["code"]
    err = data.get("error")
    if isinstance(err, dict) and isinstance(err.get("code"), str):
        return err["code"]
    return ""


def answer_detail(data) -> str:
    """An error answer's human sentence (`detail`, `error`, or `error.message`), one line."""
    if not isinstance(data, dict):
        return ""
    for value in (data.get("detail"), data.get("error"),
                  (data.get("error") or {}).get("message") if isinstance(data.get("error"), dict) else None):
        if isinstance(value, str) and value.strip():
            return " ".join(value.split())
    return ""


# -- the failed take on disk (owner answer 6: one take, 0600, replaced by the next failure) ----------------------
def failed_meta_path() -> str:
    """`~/.local/state/whisper-asr/failed.json` `{id, mode, target?}`, next to failed.wav."""
    return os.path.join(state_dir(), "failed.json")


def save_failed_meta(dictation_id: str, mode: str, target: str | None = None) -> bool:
    """Pair the kept failed.wav with its take's id, so a Retry after a restart re-sends the SAME id."""
    if not is_dictation_id(dictation_id):
        return False
    meta = {"id": dictation_id, "mode": mode if mode in TAKE_MODES else "dictate"}
    if target:
        meta["target"] = str(target)
    try:
        _atomic_write(failed_meta_path(), json.dumps(meta, sort_keys=True))
        return True
    except OSError:
        return False


def drop_failed_meta() -> None:
    with contextlib.suppress(OSError):
        os.unlink(failed_meta_path())


def load_failed_take() -> dict | None:
    """The kept take `{id, mode, target, wav}`, or None (none, unreadable, or the two files don't belong together)."""
    try:
        with open(failed_meta_path(), encoding="utf-8") as handle:
            meta = json.load(handle)
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(meta, dict) or not is_dictation_id(meta.get("id")):
        return None
    wav = failed_wav_path()
    try:
        if os.path.getsize(wav) <= 44:
            return None
    except OSError:
        return None
    mode = meta.get("mode") if meta.get("mode") in TAKE_MODES else "dictate"
    target = meta.get("target") if isinstance(meta.get("target"), str) else None
    return {"id": meta["id"], "mode": mode, "target": target, "wav": wav}


def clear_failed_take() -> None:
    """A Retry delivered the take: the kept audio and its id go."""
    for path in (failed_wav_path(), failed_meta_path()):
        with contextlib.suppress(OSError):
            os.unlink(path)


# -- Recent dictations (the tray submenu; #72-4 adapted — W5: the tray carries no transcript text) ---------------
def _parse_iso(text) -> "datetime.datetime | None":
    if not isinstance(text, str) or not text:
        return None
    value = text.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        stamp = datetime.datetime.fromisoformat(value)
    except ValueError:
        return None
    return stamp if stamp.tzinfo is not None else stamp.replace(tzinfo=datetime.timezone.utc)


def recent_item(obj) -> dict | None:
    """One `Dictation` reduced to what the menu needs (the text stays in this process's memory only)."""
    if not isinstance(obj, dict) or not isinstance(obj.get("id"), str):
        return None
    text = obj.get("text") if isinstance(obj.get("text"), dict) else {}
    copy = text.get("copy") if isinstance(text.get("copy"), str) and text.get("copy").strip() else None
    app = obj.get("app") if isinstance(obj.get("app"), dict) else {}
    name = app.get("name") if isinstance(app.get("name"), str) and app.get("name") else None
    steps = obj.get("steps") if isinstance(obj.get("steps"), dict) else {}
    transcribe = steps.get("transcribe") if isinstance(steps.get("transcribe"), dict) else {}
    code = transcribe.get("code") if transcribe.get("status") == "failed" else None
    status = obj.get("status") if obj.get("status") in ("running", "ok", "partial", "failed") else (
        "failed" if copy is None else "ok")
    command = text.get("command") if isinstance(text.get("command"), str) and text.get("command").strip() else None
    return {"id": obj["id"], "created_at": _parse_iso(obj.get("created_at")), "status": status, "copy": copy,
            "client": obj.get("client") if isinstance(obj.get("client"), str) else "other", "app_name": name,
            "failure_code": code if isinstance(code, str) else None,
            "mode": obj.get("mode") if isinstance(obj.get("mode"), str) else None, "command": command}


def classify_dictations(status: int, data) -> dict:
    """`GET /v1/dictations` → `{kind: list, items, keep_history}` · `{kind: unreachable}` · `{kind: failed, message}`."""
    if status == 0:
        return {"kind": "unreachable"}
    if status != 200:
        if status == 401:
            return {"kind": "failed", "message": "wrong password"}
        if status in (404, 405):
            return {"kind": "failed", "message": "this Whisper ASR has no dictation history yet"}
        return {"kind": "failed", "message": f"the app answered HTTP {status}"}
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return {"kind": "failed", "message": "the app's answer had no list"}
    keep = data.get("keep_history")
    items = [item for item in (recent_item(o) for o in data["items"]) if item is not None]
    return {"kind": "list", "items": items, "keep_history": keep if isinstance(keep, bool) else True}


def fetch_recent_dictations(config: Config, limit: int = RECENT_DICTATIONS_LIMIT) -> dict:
    """`GET /v1/dictations?limit=5` (blocking: call it off the GTK loop)."""
    answer = app_call(config, "GET", f"{DICTATIONS_PATH}?limit={max(1, min(20, int(limit)))}")
    return classify_dictations(answer.status, answer.json())


def strip_bidi(text: str) -> str:
    """Drop the bidi embeddings / overrides / isolates a server text could carry."""
    return "".join(ch for ch in str(text or "") if ch not in _BIDI_CONTROLS)


def one_line(text: str, limit: int) -> str:
    """Whitespace collapsed to one line (bidi controls dropped), cut at `limit` characters with `…`."""
    flat = " ".join(strip_bidi(text).split())
    if len(flat) <= limit:
        return flat
    return flat[:max(0, limit - 1)].rstrip() + "…"


def _is_rtl_char(ch: str) -> bool:
    code = ord(ch)
    return (0x0590 <= code <= 0x08FF or 0xFB1D <= code <= 0xFDFF or 0xFE70 <= code <= 0xFEFF
            or 0x10800 <= code <= 0x10FFF or 0x1E800 <= code <= 0x1EFFF)


def is_rtl_start(text: str) -> bool:
    """The first strong letter is Hebrew / Arabic (Syriac, Thaana, N'Ko and the presentation forms included)."""
    for ch in str(text or ""):
        if _is_rtl_char(ch):
            return True
        if ch.isalpha():
            return False
    return False


def recent_row(item: dict, tz=None) -> dict:
    """The Mac's `RecentDictationsMenu.row`: time (local 24 h), one line, app, failed/running, rtl, label."""
    stamp = item.get("created_at")
    time_text = stamp.astimezone(tz).strftime("%H:%M") if stamp is not None else "--:--"
    name = strip_bidi(item.get("app_name") or "") or None
    app = name or ("Linux" if item.get("client") == "linux" else None)
    running = item.get("status") == "running" and item.get("copy") is None
    failed = not running and item.get("copy") is None
    reason = (item.get("failure_code") or "failed").replace("_", " ")
    if running:
        line = "Transcribing…"
    elif failed:
        line = f"No text — {reason}"
    elif item.get("mode") == "assistant" and item.get("command"):
        line = "? " + one_line(f"“{item['command']}”", RECENT_LINE_LIMIT - 2)
    else:
        line = one_line(item.get("copy") or "", RECENT_LINE_LIMIT)
    if failed:
        label = f"{time_text}, failed, {reason}"
    elif running:
        label = f"{time_text}{', ' + app if app else ''}, transcribing"
    else:
        label = f"{time_text}{', ' + app if app else ''}, {line}, copy"
    return {"id": item.get("id"), "time": time_text, "line": line, "app": app, "failed": failed,
            "running": running, "rtl": not failed and not running and is_rtl_start(line), "label": label}


def recent_tray_label(row: dict) -> str:
    """The tray row WITHOUT the dictated words (W5: the dbusmenu is readable by every process in the session):
    `13:21 · Mail · Copy`, `12:37 · Failed — worker offline`, `18:14 · TextEdit · Transcribing…`."""
    head = row["time"] + (f" · {row['app']}" if row.get("app") else "")
    if row.get("failed"):
        return f"{row['time']} · Failed — {row['line'].split(' — ', 1)[-1]}"
    if row.get("running"):
        return f"{head} · Transcribing…"
    return f"{head} · Copy"


def recent_menu(state: dict | None, tz=None) -> list:
    """The submenu's entries for a fetch state (`None` = loading): `(kind, …)` tuples the tray draws.

    kinds: `note` (text, error) · `row` (row dict) · `action` (`history` | `turn-on` | `try-again`, label) · `sep`.
    """
    history = ("action", "history", "Open Dictation History…")
    if state is None:
        return [("note", "Loading…", False), ("sep",), history]
    kind = state.get("kind")
    if kind == "unreachable":
        return [("note", "Can't reach Whisper ASR", True), ("action", "try-again", "Try Again")]
    if kind != "list":
        return [("note", "Couldn't load dictations", True), ("action", "try-again", "Try Again")]
    if not state.get("keep_history", True):
        return [("note", "Dictation history is off", False), ("action", "turn-on", "Turn On in Whisper ASR…")]
    items = list(state.get("items") or [])[:RECENT_DICTATIONS_LIMIT]
    if not items:
        return [("note", "No dictations yet", False), ("sep",), history]
    return ([("note", "Click to copy", False)] + [("row", recent_row(item, tz)) for item in items]
            + [("sep",), history])


def recent_copy_pill(row: dict) -> str:
    """The pill after a click: `Copied · Mail 13:21`."""
    return "Copied · " + " ".join(part for part in (row.get("app"), row.get("time")) if part)


# --------------------------------------------------------------------------- P8.1 item 2: tone per app
# docs/API-CONTRACT.md "P8.1 — Tone per app" + "Category auto-detect", the Mac's SiteHint.swift, design #73. The
# client sends `style: auto` and the app the take goes into; the SERVER picks the tone. On Linux the app is the
# focused window, found per desktop (each piece small and isolated, LAPTOP-B checks them on KDE):
#   KDE Plasma Wayland — a one-shot KWin script over D-Bus (the GTK app runs it; the script text is built here),
#   X11 — `xprop` (_NET_ACTIVE_WINDOW → WM_CLASS / _NET_WM_NAME), else `xdotool getactivewindow`,
#   GNOME Wayland / anything else — no app (the server's default tone).
# The window's `.desktop` file gives the name and `Categories=` (X-Dictation-App-Category). For a known browser the
# window title is matched HERE against the fixed site list (dictate/testdata/tones.json) and only the key is sent;
# the title is never kept, logged, stored or sent.
SITES = (
    {"key": "gmail", "name": "Gmail", "category": "email", "tails": ("gmail",), "tail_prefix": None,
     "bar_head": False},
    {"key": "outlook", "name": "Outlook", "category": "email", "tails": ("outlook", "outlook (pwa)"),
     "tail_prefix": None, "bar_head": False},
    {"key": "slack", "name": "Slack", "category": "chat", "tails": ("slack",), "tail_prefix": None, "bar_head": False},
    {"key": "whatsapp", "name": "WhatsApp", "category": "chat", "tails": ("whatsapp", "whatsapp web"),
     "tail_prefix": None, "bar_head": False},
    {"key": "teams", "name": "Teams", "category": "chat", "tails": (), "tail_prefix": "microsoft teams",
     "bar_head": False},
    {"key": "discord", "name": "Discord", "category": "chat", "tails": ("discord",), "tail_prefix": None,
     "bar_head": True},
)
SITE_KEYS = frozenset(site["key"] for site in SITES)
# The browsers a title is read for (desktop-file ids and WM classes, compared case-insensitively). The server's own
# Linux browser ids (dictation_tones.py) plus the common packagings; dictate/testdata/tones.json `browsers.linux`.
LINUX_BROWSERS = ("firefox", "org.mozilla.firefox", "firefox-esr", "firefox_firefox", "navigator", "librewolf",
                  "google-chrome", "com.google.chrome", "chromium", "chromium-browser", "org.chromium.chromium",
                  "brave-browser", "com.brave.browser", "microsoft-edge", "com.microsoft.edge", "vivaldi-stable",
                  "opera")
_LINUX_BROWSER_SET = frozenset(LINUX_BROWSERS)
_BROWSER_TITLE_NAMES = frozenset((
    "google chrome", "chrome", "chromium", "mozilla firefox", "firefox", "firefox developer edition",
    "firefox nightly", "safari", "microsoft edge", "edge", "brave", "brave browser", "arc", "vivaldi", "librewolf"))
_TITLE_SEPARATORS = (" - ", " – ", " — ", " | ", " · ")
_TITLE_MARKER_RE = re.compile(r"^(\(\d+\+?\)|\[\d+\+?\]|[•*!])\s*")
_TITLE_MORE_RE = re.compile(r"\s+and \d+ more pages?$", re.IGNORECASE)
TONE_PER_APP_PAGE = "/#/system?tab=text&sec=tone-per-app"    # the console's Tone per app section (#73-1 A)


def is_linux_browser(app_id) -> bool:
    return isinstance(app_id, str) and app_id.strip().lower() in _LINUX_BROWSER_SET


def _title_normalise(text: str) -> str:
    """Format and control characters dropped (Edge's zero-width space), white space collapsed."""
    kept = "".join(ch for ch in str(text or "") if unicodedata.category(ch) not in ("Cf", "Cc"))
    return " ".join(kept.split())


def _title_split(text: str) -> tuple[list, str | None]:
    """The title's parts and the separator after the first one."""
    parts, first, rest = [], None, text
    while True:
        best = None
        for sep in _TITLE_SEPARATORS:
            at = rest.find(sep)
            if at >= 0 and (best is None or at < best[0]):
                best = (at, sep)
        if best is None:
            break
        parts.append(rest[:best[0]])
        if first is None:
            first = best[1]
        rest = rest[best[0] + len(best[1]):]
    parts.append(rest)
    return [p.strip() for p in parts if p.strip()], first


def _title_clean(part: str) -> str:
    """A part without unread counts and markers (`(3) `, `[2] `, `• `, `* `, `! `) and Edge's `and 3 more pages`."""
    text = part
    while True:
        cut = _TITLE_MARKER_RE.sub("", text, count=1)
        if cut == text:
            break
        text = cut
    return _TITLE_MORE_RE.sub("", text).strip()


def site_from_title(title) -> str | None:
    """The site key a browser window title points at, or None (the Mac's `SiteHint.match`, same vectors)."""
    if not isinstance(title, str):
        return None
    parts, first_sep = _title_split(_title_normalise(title))
    if not parts:
        return None
    segs = [_title_clean(p) for p in parts]
    dropped = False
    while len(segs) > 1 and segs[-1].lower() in _BROWSER_TITLE_NAMES:
        segs.pop()
        dropped = True
    candidates = [segs[-1].lower()]
    if dropped and len(segs) >= 3:
        candidates.append(segs[-2].lower())            # `… - Profile` after a dropped browser name
    for site in SITES:
        for cand in candidates:
            if cand in site["tails"] or (site["tail_prefix"] and cand.startswith(site["tail_prefix"])):
                return site["key"]
        if site["bar_head"] and len(segs) >= 2 and first_sep == " | " and segs[0].lower() in site["tails"]:
            return site["key"]
    return None


def site_for_window(app_id, resource_class, title) -> str | None:
    """A site key only for a known browser window; anything else never gets one."""
    if not (is_linux_browser(app_id) or is_linux_browser(resource_class)):
        return None
    return site_from_title(title)


def cleanup_style_title(style: str) -> str:
    """`Per app` · `Light` · … (tones.json `config.titles`)."""
    return CLEANUP_STYLE_TITLES.get(normalise_cleanup_style(style), "Light")


# -- the focused window (the desktop pieces are small and isolated; LAPTOP-B tests them on KDE) ---------------
ACTIVE_WINDOW_TIMEOUT = 0.6       # the whole lookup's budget: a take never waits on it
KWIN_SCRIPT_NAME = "whisper-dictate-active-window"
KWIN_REPORT_PATH = "/com/whisperasr/Dictate/ActiveWindow"
KWIN_REPORT_IFACE = "com.whisperasr.Dictate.ActiveWindow"
KWIN_REPORT_XML = (f"<node><interface name='{KWIN_REPORT_IFACE}'><method name='Report'>"
                   "<arg type='s' name='token' direction='in'/><arg type='s' name='resourceClass' direction='in'/>"
                   "<arg type='s' name='desktopFileName' direction='in'/><arg type='s' name='caption' direction='in'/>"
                   "</method></interface></node>")
_DESKTOP_SCAN_LIMIT = 4000


def active_window_backend(environ=None) -> str:
    """`kwin` (Plasma Wayland) · `x11` (an X11 session) · `none` (GNOME Wayland and the rest: no app, default tone)."""
    env = os.environ if environ is None else environ
    session = str(env.get("XDG_SESSION_TYPE") or "").lower()
    wayland = session == "wayland" or (not session and bool(env.get("WAYLAND_DISPLAY")))
    names = ":".join(str(env.get(key) or "") for key in ("XDG_CURRENT_DESKTOP", "XDG_SESSION_DESKTOP",
                                                          "DESKTOP_SESSION")).lower()
    if wayland:
        return "kwin" if ("kde" in names or "plasma" in names) else "none"
    if session == "x11" or env.get("DISPLAY"):
        return "x11"
    return "none"


def kwin_active_window_script(service: str, token: str, browsers=LINUX_BROWSERS) -> str:
    """The one-shot KWin script: report the active window's class, desktop file and — only for a known browser —
    its caption back to this app over D-Bus (`callDBus`). Plasma 6 `workspace.activeWindow`, Plasma 5
    `workspace.activeClient`. Every value is a JSON literal, so nothing can break out of the script."""
    return (
        "(function () {\n"
        f"  var service = {json.dumps(service)}, token = {json.dumps(token)};\n"
        f"  var browsers = {json.dumps([b.lower() for b in browsers])};\n"
        "  var w = null;\n"
        "  try { w = workspace.activeWindow; } catch (e) { w = null; }\n"
        "  if (!w) { try { w = workspace.activeClient; } catch (e) { w = null; } }\n"
        "  var cls = w ? String(w.resourceClass || '') : '';\n"
        "  var desk = w ? String(w.desktopFileName || '') : '';\n"
        "  var browser = browsers.indexOf(cls.toLowerCase()) >= 0 || browsers.indexOf(desk.toLowerCase()) >= 0;\n"
        "  var caption = (w && browser) ? String(w.caption || '') : '';\n"
        f"  callDBus(service, {json.dumps(KWIN_REPORT_PATH)}, {json.dumps(KWIN_REPORT_IFACE)}, 'Report',\n"
        "           token, cls, desk, caption);\n"
        "})();\n")


def parse_desktop_entry(text: str) -> dict:
    """`[Desktop Entry]`'s Name (unlocalised), Categories, StartupWMClass and NoDisplay; other groups ignored."""
    out: dict = {}
    group = ""
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            group = line[1:-1]
            continue
        if group != "Desktop Entry" or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if key in ("Name", "Categories", "StartupWMClass", "NoDisplay") and key not in out:
            out[key] = value
    return out


def desktop_dirs(environ=None) -> list:
    """`applications/` under XDG_DATA_HOME, XDG_DATA_DIRS and the two flatpak export trees, de-duplicated."""
    env = os.environ if environ is None else environ
    home = env.get("XDG_DATA_HOME") or os.path.join(env.get("HOME") or _home(), ".local", "share")
    dirs = [home] + [d for d in str(env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d]
    dirs += [os.path.join(home, "flatpak", "exports", "share"), "/var/lib/flatpak/exports/share"]
    seen, out = set(), []
    for base in dirs:
        path = os.path.join(base, "applications")
        if path not in seen:
            seen.add(path)
            out.append(path)
    return out


def find_desktop_entry(desktop_file: str = "", resource_class: str = "", dirs=None) -> str | None:
    """The `.desktop` file of a window: by its desktop-file name, its class (as is and lower case), else the first
    file whose StartupWMClass is the class. None when there is none (the category is then not sent)."""
    dirs = desktop_dirs() if dirs is None else dirs
    names = []
    for name in (desktop_file, resource_class, str(resource_class or "").lower()):
        name = str(name or "").strip()
        if not name or "/" in name:
            continue
        # An app id may itself end in ".desktop" (Telegram: org.telegram.desktop → org.telegram.desktop.desktop),
        # so the suffix is always added first; a name already carrying it is tried as is after that.
        for candidate in (name + ".desktop", name) if name.endswith(".desktop") else (name + ".desktop",):
            if candidate not in names:
                names.append(candidate)
    for directory in dirs:
        try:
            present = set(os.listdir(directory))          # exact names, also on a case-insensitive file system
        except OSError:
            continue
        for name in names:
            path = os.path.join(directory, name)
            if name in present and os.path.isfile(path):
                return path
    wanted = str(resource_class or "").strip().lower()
    if not wanted:
        return None
    found = _desktop_by_wmclass(wanted, dirs)
    if found is not None:
        return found
    # Last: a reverse-DNS Wayland app id whose package ships a short file name (LM Studio reports
    # ai.elementlabs.lmstudio, its file is lmstudio.desktop with StartupWMClass=LM-Studio — measured on KDE, 11 Nov).
    short = wanted.rsplit(".", 1)[-1] if wanted.count(".") >= 2 else ""
    if short:
        for directory in dirs:
            path = os.path.join(directory, short + ".desktop")
            try:
                if (short + ".desktop") in os.listdir(directory) and os.path.isfile(path):
                    return path
            except OSError:
                continue
    return None


def _desktop_by_wmclass(wanted: str, dirs) -> str | None:
    """The first `.desktop` file whose StartupWMClass is `wanted` (lower case), within the scan limit."""
    scanned = 0
    for directory in dirs:
        try:
            entries = sorted(os.listdir(directory))
        except OSError:
            continue
        for entry in entries:
            if not entry.endswith(".desktop"):
                continue
            scanned += 1
            if scanned > _DESKTOP_SCAN_LIMIT:
                return None
            path = os.path.join(directory, entry)
            try:
                with open(path, encoding="utf-8", errors="replace") as handle:
                    info = parse_desktop_entry(handle.read(64 * 1024))
            except OSError:
                continue
            if str(info.get("StartupWMClass") or "").strip().lower() == wanted:
                return path
    return None


def window_app(resource_class: str = "", desktop_file: str = "", title: str = "", dirs=None) -> "DictationApp | None":
    """The take's app from a window's class / desktop-file name (+ its title, used only for a browser's site key).

    id = the desktop-file name, else the `.desktop` file found for the class, else the class itself; name and
    Categories come from the `.desktop` file. None when nothing at all is known."""
    cls = str(resource_class or "").strip()
    raw_desk = str(desktop_file or "").strip()
    desk = raw_desk[:-len(".desktop")] if raw_desk.endswith(".desktop") else raw_desk
    if not cls and not desk:
        return None
    path = find_desktop_entry(raw_desk, cls, dirs)
    if path is not None and raw_desk != desk and os.path.basename(path) == raw_desk + ".desktop":
        desk = raw_desk                                    # the id itself ends in ".desktop" (Telegram)
    info: dict = {}
    if path is not None:
        try:
            with open(path, encoding="utf-8", errors="replace") as handle:
                info = parse_desktop_entry(handle.read(64 * 1024))
        except OSError:
            info = {}
    app_id = desk or (os.path.basename(path)[:-len(".desktop")] if path else "") or cls
    name = info.get("Name") or None
    category = info.get("Categories") or None
    return DictationApp(id=app_id, name=name, category=category, site=site_for_window(app_id, cls, title))


def parse_xprop_active(text: str) -> str | None:
    """`_NET_ACTIVE_WINDOW(WINDOW): window id # 0x3a00007` → `0x3a00007` (None for 0x0 / nothing)."""
    match = re.search(r"#\s*(0x[0-9a-fA-F]+)", str(text or ""))
    if not match or int(match.group(1), 16) == 0:
        return None
    return match.group(1)


def parse_xprop_window(text: str) -> tuple[str, str]:
    """(class, title) from `xprop -id … WM_CLASS _NET_WM_NAME`: WM_CLASS's second string, the UTF-8 name."""
    cls, title = "", ""
    for line in str(text or "").splitlines():
        if line.startswith("WM_CLASS"):
            names = re.findall(r'"((?:[^"\\]|\\.)*)"', line)
            if names:
                cls = names[-1]
        elif line.startswith("_NET_WM_NAME"):
            found = re.search(r'=\s*"((?:[^"\\]|\\.)*)"', line)
            if found:
                title = found.group(1).replace('\\"', '"').replace("\\\\", "\\")
    return cls, title


def x11_active_window(run=None, which=shutil.which) -> tuple[str, str] | None:
    """(class, title) of the X11 focused window, or None. `xprop` first, then `xdotool` (class only).
    Bounded (2 s per call); the title is returned for the browser check only and never logged."""
    run = run or subprocess.run

    def call(argv):
        try:
            done = run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=2.0, check=False)
        except (OSError, subprocess.SubprocessError):
            return None
        if done.returncode != 0:
            return None
        return (done.stdout or b"").decode("utf-8", "replace")

    if which("xprop"):
        window = parse_xprop_active(call(["xprop", "-root", "_NET_ACTIVE_WINDOW"]) or "")
        if window:
            props = call(["xprop", "-id", window, "WM_CLASS", "_NET_WM_NAME"])
            if props:
                cls, title = parse_xprop_window(props)
                if cls:
                    return cls, title
    if which("xdotool"):
        out = call(["xdotool", "getactivewindow", "getwindowclassname"])
        if out and out.strip():
            return out.strip(), ""
    return None


# --------------------------------------------------------------------------- P8.1 item 3: edit by voice
# docs/API-CONTRACT.md "P8.1 — Edit by voice" (Linux task), the Mac's Edit.swift, design #74. Select text, press
# Meta+Alt+E, say how to change it. The selection is the PRIMARY selection (`wl-paste --primary`, X11
# `xclip -selection primary -o`, 2 s each; no Ctrl+C fallback, owner Q4); the instruction is transcribed with
# `X-Dictation-Mode: edit` and `POST /v1/text/edit` rewrites the selection. The result is pasted over the selection
# only when it is verified — the same text still selected in the same app, and the app is not copy-only (terminals,
# dictate/testdata/edit.json) — else it is copied. Nothing here logs, stores or returns the selection in an error.
EDIT_PATH = "/v1/text/edit"
EDIT_TIMEOUT_DEFAULT = 30
EDIT_TIMEOUT_RANGE = (3, 120)
EDIT_CLIENT_SLACK = 2.0
EDIT_MAX_TEXT_CHARS = 20000
EDIT_MAX_INSTRUCTION_CHARS = 500
EDIT_PREVIEW_CHARS = 30
EDIT_SELECTION_TIMEOUT = 2.0
# How the selection was read, for the report's `edit.via`: the primary selection. The server's EDIT_VIA gains
# `primary` in backend-dev's matching commit (before it, an older app answers this report 422 — fire and forget).
EDIT_VIA = "primary"
# Copy-only apps (a pasted line break could run a command): dictate/testdata/edit.json `copy_only.linux`.
EDIT_COPY_ONLY = ("org.kde.konsole", "konsole", "org.gnome.Terminal", "gnome-terminal-server", "kitty", "Alacritty",
                  "org.alacritty", "org.wezfurlong.wezterm", "wezterm", "hyper", "tabby", "rio")
_EDIT_COPY_ONLY_SET = frozenset(app.casefold() for app in EDIT_COPY_ONLY)
EDIT_OPS = {"formal": "Formal", "casual": "Casual", "shorter": "Shorter", "longer": "Longer", "grammar": "Fix grammar",
            "bullets": "Bullet points", "translate": "Translate", "cleanup": "Clean up", "free": "Your words"}
EDIT_COPY_REASONS = {"terminal": "terminal", "moved": "moved", "read-only": "readonly", "access": "access"}


def parse_edit_timeout(raw) -> int:
    """EDIT_TIMEOUT_SEC: Python `float()`, rounded half-to-even, clamped to 3–120; not a number = 30."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return EDIT_TIMEOUT_DEFAULT
    if value != value or value in (float("inf"), float("-inf")):
        return EDIT_TIMEOUT_DEFAULT
    low, high = EDIT_TIMEOUT_RANGE
    return int(min(high, max(low, round(value))))


def is_copy_only_app(app_id) -> bool:
    """Terminals: the edit's result is copied, never pasted (compared case-insensitively)."""
    return isinstance(app_id, str) and app_id.strip().casefold() in _EDIT_COPY_ONLY_SET


def shorten_instruction(text: str) -> str:
    """Over 500 code points: cut at the last word boundary within the cap (one long word: at the cap)."""
    text = str(text or "")
    if len(text) <= EDIT_MAX_INSTRUCTION_CHARS:
        return text
    head = text[:EDIT_MAX_INSTRUCTION_CHARS]
    if text[EDIT_MAX_INSTRUCTION_CHARS].isspace():
        return head.strip()
    space = max((i for i, ch in enumerate(head) if ch.isspace()), default=-1)
    return head if space < 0 else head[:space].strip()


def is_empty_selection(text) -> bool:
    return not str(text or "").strip()


def selection_too_long(text) -> bool:
    return len(str(text or "")) > EDIT_MAX_TEXT_CHARS


def selection_preview(text: str) -> str:
    """The listening pill's `“hey can u send me the file by…”` (whitespace collapsed, at most 30 characters)."""
    flat = " ".join(str(text or "").split())
    if len(flat) <= EDIT_PREVIEW_CHARS:
        return f"“{flat}”"
    return f"“{flat[:EDIT_PREVIEW_CHARS].rstrip()}…”"


def edit_op_word(op) -> str | None:
    return EDIT_OPS.get(op) if isinstance(op, str) else None


def edit_reason_words(reason: str, op: str | None = None) -> str:
    """Why the text was not changed — the pill's line 2 (#74-3)."""
    if reason == "guard:length":
        if op == "shorter":
            return "Rewrite wasn't shorter"
        if op == "longer":
            return "Rewrite wasn't longer"
        return "Changed the length too much"
    return {"guard:language": "Changed the language", "guard:code": "Changed code", "guard:list": "Wasn't a list",
            "guard:echo": "Echoed the instruction", "guard:empty": "Answered nothing",
            "unchanged": "The model changed nothing", "tone:off": "Clean-up is off for this app",
            "tone:plain-unchanged": "Nothing to clean up"}.get(reason, "Text unchanged")


@dataclasses.dataclass
class EditResult:
    """What `POST /v1/text/edit` came to. kind: edited · unchanged · not_an_edit · too_slow · failed.
    `rejected` = the refused rewrite (`rejected_text`), only for the pill's Result (copy, never paste)."""
    kind: str
    text: str = ""
    op: str | None = None
    reason: str = ""
    rejected: str | None = None
    code: str = ""
    detail: str = ""
    model: str = ""
    answered: bool = True


def classify_edit(status: int, payload: bytes | None) -> EditResult:
    """The answer, classified (`{error, code, detail}` errors; the Mac's `classifyEdit`, edit.json `answers`)."""
    try:
        data = json.loads((payload or b"").decode("utf-8", "replace"))
    except (ValueError, UnicodeDecodeError):
        data = None
    data = data if isinstance(data, dict) else {}
    code = answer_code(data)
    op = data.get("op") if isinstance(data.get("op"), str) else None
    if status == 200:
        text = data.get("text")
        if not isinstance(text, str):
            return EditResult("failed", detail="the app returned no text")
        if data.get("edited") is not True:
            reason = data.get("reason") if isinstance(data.get("reason"), str) and data.get("reason") else "unchanged"
            rejected = data.get("rejected_text")
            rejected = rejected if isinstance(rejected, str) and rejected.strip() and reason != "guard:empty" else None
            return EditResult("unchanged", op=op, reason=reason, rejected=rejected)
        if is_empty_selection(text):
            return EditResult("unchanged", op=op, reason="guard:empty")
        model = data.get("model") if isinstance(data.get("model"), str) else ""
        return EditResult("edited", text=text, op=op, model=model)
    if status == 422 and code == "not_an_edit":
        return EditResult("not_an_edit")
    if status == 409 and code in ("no_text_model", ""):
        return EditResult("failed", code="no_text_model", detail="no text model")
    if status == 504:
        return EditResult("too_slow")
    if status == 401:
        return EditResult("failed", code="unauthorized", detail="the app rejected the password")
    if status in (404, 405):
        return EditResult("failed", code="no_edit_endpoint", detail="this app build has no edit by voice yet")
    detail = answer_detail(data)
    return EditResult("failed", code=code, detail=detail or f"the app answered HTTP {status}")


def edit_body(text: str, instruction: str, timeout_sec: int) -> bytes:
    """`{text, instruction, timeout_sec}` — the selection exactly as selected."""
    return json.dumps({"text": text, "instruction": instruction, "timeout_sec": parse_edit_timeout(timeout_sec)},
                      sort_keys=True).encode("utf-8")


def _edit_request(config: Config, body: bytes, wait: float, headers: dict) -> EditResult:
    answer = app_call(config, "POST", EDIT_PATH, data=body, content_type="application/json", headers=headers,
                      timeout=wait)
    if answer.status == 0:
        result = EditResult("too_slow" if answer.error == "timeout" else "failed",
                            detail="" if answer.error == "timeout" else "the app didn't answer")
        result.answered = False
        return result
    return classify_edit(answer.status, answer.body)


class EditCall:
    """One `/v1/text/edit` that the first of (the answer, `EDIT_TIMEOUT_SEC + 2` s, `stop()`) ends. Like CleanupCall:
    a daemon thread, a late answer ignored. `request(config, body, wait, headers)` is the HTTP half (tests fake it)."""

    def __init__(self, config: Config, text: str, instruction: str, timeout_sec: int, *, headers: dict | None = None,
                 deadline: float | None = None, request=None):
        self.wait_seconds = (float(deadline) if deadline is not None
                             else parse_edit_timeout(timeout_sec) + EDIT_CLIENT_SLACK)
        self._config = config
        self._body = edit_body(text, instruction, timeout_sec)
        self._headers = dict(headers or {})
        self._request = request or _edit_request
        self._done = threading.Event()
        self._lock = threading.Lock()
        self._result: EditResult | None = None
        self.started = 0.0

    def _finish(self, result: EditResult) -> bool:
        with self._lock:
            if self._result is not None:
                return False
            self._result = result
        self._done.set()
        return True

    def stop(self) -> bool:
        stopped = EditResult("failed", detail="cancelled")
        stopped.answered = False
        return self._finish(stopped)

    def wait(self) -> EditResult:
        def run():
            try:
                result = self._request(self._config, self._body, self.wait_seconds, self._headers)
            except Exception as exc:              # a client bug never loses the document: nothing is pasted
                result = EditResult("failed", detail=f"the edit failed ({exc.__class__.__name__})")
            self._finish(result)

        if self._done.is_set():
            return self._result
        self.started = time.monotonic()
        threading.Thread(target=run, daemon=True, name="dictate-edit").start()
        if not self._done.wait(self.wait_seconds):
            late = EditResult("too_slow")
            late.answered = False
            self._finish(late)
        return self._result


@dataclasses.dataclass
class SelectionRead:
    """What reading the primary selection came to. kind: found · empty · secure (a password manager's entry) ·
    too-long · unavailable (no wl-paste / xclip, or no display). `text` is memory only, never logged."""
    kind: str
    text: str = ""
    why: str = ""


def read_primary_selection(environ=None, run=None, which=shutil.which) -> SelectionRead:
    """The highlighted text (Wayland `wl-paste --primary`, X11 `xclip -selection primary -o`), 2 s per call.

    Password fields do not export the primary selection in GTK or Qt; an entry a password manager marked
    (`x-kde-passwordManagerHint`) is refused without reading it. A stale primary (text no longer highlighted) is a
    known limit: the pill shows the first words so the owner can press Escape.
    """
    env = os.environ if environ is None else environ
    run = run or subprocess.run

    def call(argv):
        try:
            done = run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=EDIT_SELECTION_TIMEOUT,
                       check=False)
        except (OSError, subprocess.SubprocessError):
            return None
        return done

    if env.get("WAYLAND_DISPLAY") and which("wl-paste"):
        listing = call(["wl-paste", "--primary", "--list-types"])
        if listing is not None and listing.returncode == 0 and is_password_manager_entry(
                (listing.stdout or b"").decode("utf-8", "replace").split()):
            return SelectionRead("secure")
        done = call(["wl-paste", "--primary", "--no-newline", "--type", "text"])
    elif env.get("DISPLAY") and which("xclip"):
        listing = call(["xclip", "-selection", "primary", "-o", "-t", "TARGETS"])
        if listing is not None and listing.returncode == 0 and is_password_manager_entry(
                (listing.stdout or b"").decode("utf-8", "replace").split()):
            return SelectionRead("secure")
        done = call(["xclip", "-selection", "primary", "-o"])
    else:
        return SelectionRead("unavailable", why="no wl-paste (Wayland) or xclip (X11)")
    if done is None:
        return SelectionRead("unavailable", why="the selection could not be read in time")
    text = (done.stdout or b"").decode("utf-8", "replace") if done.returncode == 0 else ""
    if is_empty_selection(text):
        return SelectionRead("empty")
    if selection_too_long(text):
        return SelectionRead("too-long")
    return SelectionRead("found", text=text)


# -- the extra shortcuts (P8.1 items 3–4): KDE entries for Press mode -------------------------------------------
# Hold mode: the app's own key listener owns every chord in shortcuts.json (defaults below). Press mode: KDE owns the
# chords through hidden `.desktop` entries — the installer writes those for Dictate and Translate only, so the
# GTK app can add the two new ones itself (`whisper-dictate --register-keys`): same template, `X-KDE-Shortcuts`,
# `kbuildsycoca6`; KDE reads them at the next sign-in (or bind the commands in System Settings → Shortcuts).
ACTION_DEFAULTS = {"edit": "Meta+Alt+E", "assistant": "Meta+Alt+A"}
ACTION_VERBS = {"edit": "--edit", "assistant": "--assistant"}
ACTION_TITLES = {"edit": ("Edit selection", "Edit the selected text by voice"),
                 "assistant": ("Ask assistant", "Ask about your recordings")}


def all_default_shortcuts() -> dict:
    return {**DEFAULT_SHORTCUTS, **ACTION_DEFAULTS}


def action_chords(state: dict | None) -> dict:
    """Every action's shortcut in force: shortcuts.json's chords, else the defaults (a default that is already
    another action's shortcut is dropped — one key is never two actions)."""
    chords = dict((state or {}).get("chords") or {})
    out = {}
    for name, default in all_default_shortcuts().items():
        text = chords.get(name)
        out[name] = text if isinstance(text, str) and text.strip() else default
    taken = {}
    for name in list(out):
        key = chord_key(out[name])
        if key in taken:
            del out[name]
        else:
            taken[key] = name
    return out


def extra_entry_path(action: str, environ=None) -> str:
    env = os.environ if environ is None else environ
    base = env.get("XDG_DATA_HOME") or os.path.join(env.get("HOME") or _home(), ".local", "share")
    return os.path.join(base, "applications", f"whisper-dictate-{action}.desktop")


def extra_entry_text(action: str, binary: str, chord: str | None) -> str:
    """The hidden entry for one extra action (the installer's own template, `Exec="<bin>" --edit`)."""
    title, comment = ACTION_TITLES[action]
    lines = ["[Desktop Entry]", "Type=Application", f"Name=Whisper Dictate — {title}", f"Comment={comment}",
             f'Exec="{binary}" {ACTION_VERBS[action]}', "Icon=audio-input-microphone", "Terminal=false",
             "NoDisplay=true", "StartupWMClass=whisper-dictate"]
    if chord and validate_chord(chord) and single_key(chord) is None:
        lines.append(f"X-KDE-Shortcuts={chord}")
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- P8.1 item 4: the assistant key
# docs/API-CONTRACT.md "P8.1 — Assistant key" (Linux task), the Mac's Assistant.swift, design #75 (A). Press
# Meta+Alt+A, ask about your recordings. The command is transcribed (`X-Dictation-Mode: assistant`, language auto, no
# clean-up), sent to `POST /v1/assistant`; a `202 running` task is polled every second, confirm / choose cards are
# answered with single-use tokens, and the answer is SHOWN — never typed or pasted. The client opens only the console
# paths the server built (`/#/…` under APP_URL). Nothing here logs the command or the answer (lengths, intent, status).
ASSISTANT_PATH = "/v1/assistant"
ASSISTANT_CONFIRM_PATH = "/v1/assistant/confirm"
SPEECH_PATH = "/v1/audio/speech"
ASSISTANT_SETTINGS_PAGE = "/#/system?tab=machines&sec=assistant"     # the Assistant tile (#75-3 A)
ASSISTANT_WAIT_SEC = 20.0
ASSISTANT_TIMEOUT_SEC = 120.0
ASSISTANT_CLIENT_SLACK = 5.0
ASSISTANT_POLL_SEC = 1.0
ASSISTANT_ANSWER_DWELL = 30.0
ASSISTANT_NOTICE_DWELL = 8.0
ASSISTANT_TOKEN_SEC = 120.0
ASSISTANT_RETURN_GUARD = 0.6      # a Return this soon after the card showed is a stray key from the app you were in
ASSISTANT_STATUSES = ("done", "running", "confirm", "choose", "refused", "failed", "cancelled")
ASSISTANT_OUTCOMES = ("copied", "opened", "spoken", "confirmed", "declined", "dismissed", "client-timeout")
_TASK_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,128}")


def text_direction(text: str) -> str:
    """`rtl` when the first STRONG letter is Arabic / Hebrew (digits, spaces, punctuation skipped), else `ltr`
    (dictate/testdata/preview.json `direction`; the assistant's answer and the preview words use it)."""
    for ch in str(text or ""):
        if unicodedata.category(ch) in ("Lu", "Ll", "Lt", "Lm", "Lo"):
            return "rtl" if _is_rtl_char(ch) else "ltr"
    return "ltr"


def assistant_command(heard: str) -> str:
    """The command as sent: whitespace collapsed, cut at a word boundary to the server's 500 characters."""
    return shorten_instruction(" ".join(str(heard or "").split()))


def assistant_open_url(app_url: str, path) -> str | None:
    """Only what the server built: a console path `/#/…` (no scheme, host, `..`, backslash, `//`, whitespace or
    control character), under APP_URL's own scheme, host and port. None = refused (never opened)."""
    if not isinstance(path, str) or not path.startswith("/#/") or len(path) > 512:
        return None
    if ".." in path or "\\" in path or "//" in path[1:]:
        return None
    if any(ch.isspace() or unicodedata.category(ch) in ("Cc", "Cf") for ch in path):
        return None
    try:
        base = urllib.parse.urlsplit(str(app_url or ""))
    except ValueError:
        return None
    if base.scheme not in ("http", "https") or not base.hostname:
        return None
    full = str(app_url).rstrip("/") + path
    try:
        parsed = urllib.parse.urlsplit(full)
        same = (parsed.scheme, parsed.hostname, parsed.port) == (base.scheme, base.hostname, base.port)
    except ValueError:
        return None
    return full if same else None


@dataclasses.dataclass
class AssistantReply:
    """`AssistantReply` (the ask, the poll, the confirm and the cancel all answer it). Memory only, never logged."""
    id: str
    status: str
    intent: str | None = None
    source: str | None = None
    understood: str | None = None
    answer: str | None = None
    lang: str | None = None
    truncated: bool = False
    sources: list = dataclasses.field(default_factory=list)       # [{title, t, path}]
    actions: list = dataclasses.field(default_factory=list)       # [{kind, label, text?/path?}] (known kinds only)
    progress: dict | None = None                                  # {step, done, total}
    confirm: dict | None = None                                   # {token, prompt, expires_sec}
    choices: list = dataclasses.field(default_factory=list)       # [{token, label}] ≤ 3
    speech: dict = dataclasses.field(default_factory=lambda: {"available": False, "model": None, "voice": None,
                                                               "reason": "no_voice"})
    speak: bool = False
    error_code: str | None = None
    error_detail: str | None = None
    model: str | None = None
    engine: str | None = None
    cloud: bool = False
    provider: str | None = None
    sec: float | None = None

    @property
    def copy_text(self) -> str | None:
        """What Copy copies: the copy action's text, else a done answer."""
        for action in self.actions:
            if action["kind"] == "copy" and action.get("text"):
                return action["text"]
        if self.status == "done" and self.answer:
            return self.answer
        return None

    @property
    def open_action(self) -> dict | None:
        return next((a for a in self.actions if a["kind"] == "open"), None)

    @property
    def has_speak(self) -> bool:
        return any(a["kind"] == "speak" for a in self.actions)

    @property
    def rtl(self) -> bool:
        if self.lang == "ar":
            return True
        return text_direction(self.answer or self.understood or "") == "rtl"


def _text(value) -> str | None:
    return value if isinstance(value, str) and value else None


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def parse_assistant_reply(data) -> AssistantReply | None:
    """A reply object, or None (no id, or an unknown status). Unknown action kinds are dropped."""
    if not isinstance(data, dict) or not _text(data.get("id")) or data.get("status") not in ASSISTANT_STATUSES:
        return None
    reply = AssistantReply(id=data["id"], status=data["status"], intent=_text(data.get("intent")),
                           source=_text(data.get("source")), understood=_text(data.get("understood")))
    answer = data.get("answer")
    if isinstance(answer, dict) and isinstance(answer.get("text"), str):
        reply.answer, reply.lang = answer["text"], _text(answer.get("lang"))
        reply.truncated = bool(answer.get("truncated"))
    for source in data.get("sources") or []:
        if isinstance(source, dict) and _text(source.get("path")):
            reply.sources.append({"title": _text(source.get("title")) or "Recording", "t": _number(source.get("t")),
                                  "path": source["path"]})
    for action in data.get("actions") or []:
        if not isinstance(action, dict):
            continue
        kind, label = action.get("kind"), _text(action.get("label"))
        if kind == "copy" and isinstance(action.get("text"), str):
            reply.actions.append({"kind": "copy", "label": label or "Copy", "text": action["text"]})
        elif kind == "open" and _text(action.get("path")):
            reply.actions.append({"kind": "open", "label": label or "Open", "path": action["path"]})
        elif kind == "speak":
            reply.actions.append({"kind": "speak", "label": label or "Read aloud"})
    progress = data.get("progress")
    if isinstance(progress, dict):
        reply.progress = {"step": _text(progress.get("step")) or "", "done": int(_number(progress.get("done")) or 0),
                          "total": int(_number(progress.get("total")) or 0)}
    confirm = data.get("confirm")
    if isinstance(confirm, dict) and _text(confirm.get("token")):
        reply.confirm = {"token": confirm["token"], "prompt": _text(confirm.get("prompt")) or "",
                         "expires_sec": _number(confirm.get("expires_sec")) or ASSISTANT_TOKEN_SEC}
    for choice in data.get("choices") or []:
        if isinstance(choice, dict) and _text(choice.get("token")):
            reply.choices.append({"token": choice["token"], "label": _text(choice.get("label")) or "Recording"})
    reply.choices = reply.choices[:3]
    speech = data.get("speech")
    if isinstance(speech, dict):
        reply.speech = {"available": bool(speech.get("available")), "model": _text(speech.get("model")),
                        "voice": _text(speech.get("voice")), "reason": _text(speech.get("reason"))}
    reply.speak = data.get("speak") is True
    error = data.get("error")
    if isinstance(error, dict):
        reply.error_code, reply.error_detail = _text(error.get("code")), _text(error.get("detail"))
    reply.model, reply.engine = _text(data.get("model")), _text(data.get("engine"))
    reply.cloud = data.get("cloud") is True or reply.engine == "cloud"
    reply.provider, reply.sec = _text(data.get("provider")), _number(data.get("sec"))
    return reply


def classify_assistant(status: int, data, error: str = "") -> dict:
    """`{kind: reply, reply}` (200 / 202) or `{kind: failed, code, detail, answered}`."""
    if status == 0:
        return {"kind": "failed", "code": "timeout" if error == "timeout" else "unreachable",
                "detail": "the app didn't answer", "answered": False}
    if status in (200, 202):
        reply = parse_assistant_reply(data)
        if reply is not None:
            return {"kind": "reply", "reply": reply}
        return {"kind": "failed", "code": "bad_reply", "detail": "the app's answer was not a reply", "answered": True}
    code = answer_code(data)
    if status == 401:
        return {"kind": "failed", "code": "unauthorized", "detail": "the app rejected the password", "answered": True}
    if status in (404, 405) and not code:
        return {"kind": "failed", "code": "no_assistant_endpoint", "detail": "this app build has no assistant yet",
                "answered": True}
    detail = answer_detail(data)
    return {"kind": "failed", "code": code or f"http_{status}",
            "detail": detail or f"the app answered HTTP {status}", "answered": True}


def assistant_body(text: str, *, speak: bool = False, language: str | None = None,
                   wait_sec: float = ASSISTANT_WAIT_SEC, timeout_sec: float = ASSISTANT_TIMEOUT_SEC) -> dict:
    body = {"text": text, "speak": bool(speak), "wait_sec": wait_sec, "timeout_sec": timeout_sec}
    if language in ("auto", "en", "ar"):
        body["language"] = language
    return body


def assistant_task_ok(task_id) -> bool:
    return isinstance(task_id, str) and task_id.isascii() and _TASK_ID_RE.fullmatch(task_id) is not None


def assistant_call(config: Config, method: str, path: str, *, body=None, dictation_id: str | None = None,
                   app: "DictationApp | None" = None, timeout: float = ASSISTANT_WAIT_SEC + 10) -> dict:
    """One assistant request (`X-Dictation-Id` on every call of the take, the app labels on the ask)."""
    answer = app_call(config, method, path, json_body=body, headers=text_headers(dictation_id, app),
                      timeout=timeout)
    return classify_assistant(answer.status, answer.json(), answer.error)


def fetch_speech(config: Config, text: str, model: str, voice: str | None = None,
                 timeout: float = REQUEST_TIMEOUT) -> bytes | None:
    """`POST /v1/audio/speech` → WAV bytes for Read aloud; None when the app refused or did not answer."""
    body = {"model": model, "input": text, "response_format": "wav"}
    if voice:
        body["voice"] = voice
    answer = app_call(config, "POST", SPEECH_PATH, json_body=body, headers={"Accept": "audio/wav"},
                      timeout=timeout, limit=64 * 1024 * 1024)
    return answer.body if answer.status == 200 and len(answer.body) > 44 else None


class AssistantSession:
    """One question: the ask, the 1 s poll of a running task, confirm / choose / cancel — on daemon threads, every
    update handed to `on_update(update)` in order (the GUI wraps it in `GLib.idle_add`). A generation counter drops
    every answer that belongs to a step the user already moved past; the client deadline is `timeout_sec + 5 s`
    from the ask (then `{kind: failed, code: client_timeout}`). `call(method, path, body, timeout)` is the HTTP half
    (tests fake it)."""

    def __init__(self, config: Config, dictation_id: str | None, app: "DictationApp | None" = None, on_update=None,
                 *, wait_sec: float = ASSISTANT_WAIT_SEC, timeout_sec: float = ASSISTANT_TIMEOUT_SEC,
                 poll_sec: float = ASSISTANT_POLL_SEC, deadline: float | None = None, call=None, logger=log):
        self.config, self.dictation_id, self.app = config, dictation_id, app
        self.on_update = on_update or (lambda update: None)
        self.wait_sec, self.timeout_sec, self.poll_sec = wait_sec, timeout_sec, poll_sec
        self.deadline_sec = deadline if deadline is not None else timeout_sec + ASSISTANT_CLIENT_SLACK
        self._call = call or self._http
        self.log = logger
        self._lock = threading.Lock()
        self._generation = 0
        self._ends_at = 0.0
        self.task_id: str | None = None
        self.last: dict | None = None
        self.closed = False

    def _http(self, method, path, body, timeout):
        app = self.app if path == ASSISTANT_PATH else None
        return assistant_call(self.config, method, path, body=body, dictation_id=self.dictation_id, app=app,
                              timeout=timeout)

    def _next(self) -> int:
        with self._lock:
            self._generation += 1
            return self._generation

    def _current(self, generation: int) -> bool:
        with self._lock:
            return generation == self._generation and not self.closed

    def _emit(self, generation: int, update: dict) -> bool:
        if not self._current(generation):
            return False
        reply = update.get("reply")
        if reply is not None:
            self.task_id = reply.id
        self.last = update
        if update["kind"] == "reply":
            self.log(f"assistant: {reply.status}{' ' + reply.intent if reply.intent else ''}"
                     f"{' (' + reply.source + ')' if reply.source else ''}"
                     f"{', ' + str(len(reply.answer)) + ' characters' if reply.answer else ''}"
                     f"{', ' + reply.error_code if reply.error_code else ''}")
        else:
            self.log(f"assistant: failed ({update['code']})")
        self.on_update(update)
        return True

    def _run(self, generation: int, method: str, path: str, body) -> None:
        update = self._call(method, path, body, self.wait_sec + 10)
        if not self._emit(generation, update):
            return
        while update["kind"] == "reply" and update["reply"].status == "running":
            if time.monotonic() >= self._ends_at:
                self._emit(generation, {"kind": "failed", "code": "client_timeout",
                                        "detail": "the answer took too long", "answered": False})
                return
            time.sleep(self.poll_sec)
            if not self._current(generation):
                return
            task = update["reply"].id
            if not assistant_task_ok(task):
                self._emit(generation, {"kind": "failed", "code": "not_found", "detail": "bad task id",
                                        "answered": False})
                return
            update = self._call("GET", f"{ASSISTANT_PATH}/{task}", None, 10)
            if not self._emit(generation, update):
                return

    def _start(self, method: str, path: str, body) -> None:
        generation = self._next()
        threading.Thread(target=self._run, args=(generation, method, path, body), daemon=True,
                         name="dictate-assistant").start()

    def ask(self, text: str, *, speak: bool = False, language: str | None = "auto") -> None:
        self._ends_at = time.monotonic() + self.deadline_sec
        self._start("POST", ASSISTANT_PATH, assistant_body(text, speak=speak, language=language,
                                                            wait_sec=self.wait_sec, timeout_sec=self.timeout_sec))

    def answer(self, token: str, accept: bool) -> None:
        """Go / Cancel on a confirm card, or a picked choice (`accept=True` with the choice's token)."""
        self._ends_at = time.monotonic() + self.deadline_sec
        self._start("POST", ASSISTANT_CONFIRM_PATH, {"token": token, "accept": bool(accept),
                                                     "wait_sec": self.wait_sec})

    def cancel(self) -> bool:
        """× / Escape while it runs: stop listening to it and ask the app to cancel the task (fire and forget)."""
        self._next()
        task = self.task_id
        if not assistant_task_ok(task):
            return False
        threading.Thread(target=lambda: self._call("POST", f"{ASSISTANT_PATH}/{task}/cancel", {}, 10),
                         daemon=True, name="dictate-assistant-cancel").start()
        return True

    def close(self) -> None:
        """A new take replaced it, or the card was dismissed: no update reaches the GUI any more."""
        with self._lock:
            self._generation += 1
            self.closed = True


# --------------------------------------------------------------------------- P8.1 item 5: the streaming preview
# docs/API-CONTRACT.md "P8.1 — Streaming preview" (Linux task), the Mac's Preview.swift, design #76 (A). While a take
# listens, the new samples of rec.wav (pw-record's growing file, read past its header from the last offset) go to
# `/v1/dictations/{take}/preview/audio` every ~0.4 s on a worker thread; the words that come back are shown in the
# pill only — never pasted, copied, logged or stored. The preview can never change a take: the recorder, the final
# upload (byte-identical with the preview on or off), the clean-up and the paste read nothing from here, and the first
# error just stops it (`busy` is not an error). PREVIEW=on|off in dictate.conf (default on); the console's master
# switch answers the open with `409 preview_off` (then: no preview, no note). Shared rules: testdata/preview.json.
PREVIEW_PUSH_SEC = 0.4
PREVIEW_PUSH_DEADLINE = 2.0
PREVIEW_OPEN_DEADLINE = 3.0
PREVIEW_PAUSED_AFTER = 5.0
PREVIEW_RATE = 16000
PREVIEW_MAX_PUSH_SAMPLES = 5 * PREVIEW_RATE
PREVIEW_MAX_PROMPT = 2000
PREVIEW_PILL_CHARS = 72
PREVIEW_STATUS_PATH = "/v1/dictations/preview/status"
PREVIEW_MODES = ("dictate", "translate", "edit")


def preview_direction(text: str) -> str:
    """The paragraph direction: the first STRONG character (preview.json `direction`)."""
    return text_direction(text)


def preview_tail(text: str, limit: int) -> str:
    """Whitespace collapsed; longer than `limit`: `…` plus the last whole words that fit in `limit` characters in
    total (the ellipsis counts 1); a single word longer than that is cut from its start (preview.json `tail`)."""
    flat = " ".join(str(text or "").split())
    if len(flat) <= limit:
        return flat
    budget = max(0, limit - 1)
    kept = ""
    for word in reversed(flat.split(" ")):
        candidate = word if not kept else f"{word} {kept}"
        if len(candidate) > budget:
            break
        kept = candidate
    if not kept:
        last = flat.split(" ")[-1]
        kept = last[-budget:] if budget else ""
    return "…" + kept


def preview_should_apply(shown: int, answer: int) -> bool:
    """Only an answer newer than the one shown (preview.json `seq`)."""
    return int(answer) > int(shown)


def preview_split(stable: str, tentative: str, limit: int = PREVIEW_PILL_CHARS) -> tuple[str, str]:
    """The shown tail split back into its settled and still-changing parts."""
    settled, changing = " ".join(str(stable or "").split()), " ".join(str(tentative or "").split())
    shown = preview_tail(" ".join(p for p in (settled, changing) if p), limit)
    if not changing:
        return shown, ""
    if shown.endswith(changing) and len(shown) > len(changing):
        head = shown[:-len(changing)].rstrip(" ")
        return head, changing
    return "", shown


class PreviewTracker:
    """The client rules on the answers: newest `seq` only, `busy` is not an error, 5 s of busy pauses, the first
    error stops the preview for good (this take). `snapshot()` is what the pill draws:
    `{state: off|waiting|live|paused|failed, reason, stable, tentative, seq}`."""

    def __init__(self):
        self.state, self.reason = "waiting", ""
        self.stable = self.tentative = ""
        self.seq = 0
        self._busy_since: float | None = None

    @property
    def stopped(self) -> bool:
        return self.state in ("off", "failed")

    def snapshot(self) -> dict:
        return {"state": self.state, "reason": self.reason, "stable": self.stable, "tentative": self.tentative,
                "seq": self.seq}

    def answer(self, answer: dict, now: float) -> bool:
        if self.stopped:
            return False
        before = self.snapshot()
        if preview_should_apply(self.seq, answer.get("seq", 0)):
            self.seq = int(answer["seq"])
            self.stable, self.tentative = answer.get("stable") or "", answer.get("tentative") or ""
        if answer.get("busy"):
            if self._busy_since is None:
                self._busy_since = now
        else:
            self._busy_since = None
        paused = self._busy_since is not None and now - self._busy_since >= PREVIEW_PAUSED_AFTER
        words = bool(" ".join(self.stable.split()) or " ".join(self.tentative.split()))
        self.state = "paused" if paused else ("live" if words else "waiting")
        return self.snapshot() != before

    def fail(self, reason: str) -> bool:
        if self.stopped:
            return False
        self.state, self.reason = "failed", str(reason or "failed")
        self.stable = self.tentative = ""
        return True

    def off(self) -> bool:
        if self.stopped:
            return False
        self.state, self.reason = "off", ""
        self.stable = self.tentative = ""
        return True


def wav_data_offset(header: bytes) -> int | None:
    """Where a WAV's sample data starts (after the `data` chunk header), or None while it is not written yet."""
    if len(header) < 12 or header[:4] != b"RIFF" or header[8:12] != b"WAVE":
        return None
    position = 12
    while position + 8 <= len(header):
        chunk, size = header[position:position + 4], int.from_bytes(header[position + 4:position + 8], "little")
        if chunk == b"data":
            return position + 8
        if size <= 0 or size > 1 << 20:          # a streaming header's placeholder: never skip past the data
            return None
        position += 8 + size + (size & 1)
    return None


def wav_samples_since(path: str, offset: int, limit: int = PREVIEW_MAX_PUSH_SAMPLES) -> tuple[int, bytes] | None:
    """A COPY of the take's s16le samples from sample `offset` on (at most `limit`), read past the header of the
    growing rec.wav. `(offset, b"")` = nothing new yet; None = the file is gone (the take ended)."""
    try:
        with open(path, "rb") as handle:
            header = handle.read(4096)
            start = wav_data_offset(header)
            if start is None:
                return max(0, int(offset)), b""
            handle.seek(start + max(0, int(offset)) * 2)
            data = handle.read(max(0, int(limit)) * 2)
    except OSError:
        return None
    if len(data) % 2:
        data = data[:-1]
    return max(0, int(offset)), data


def preview_open_body(model: str, language: str, prompt: str, mode: str) -> dict:
    body = {"model": model, "language": language if language in ("ar", "en", "auto") else "auto",
            "mode": mode if mode in PREVIEW_MODES else "dictate"}
    prompt = str(prompt or "").strip()
    if prompt and len(prompt) <= PREVIEW_MAX_PROMPT:
        body["prompt"] = prompt
    return body


def _preview_reason(data) -> str:
    if not isinstance(data, dict):
        return ""
    if isinstance(data.get("reason"), str) and data["reason"]:
        return data["reason"]
    error = data.get("error")
    if isinstance(error, dict) and isinstance(error.get("reason"), str):
        return error["reason"]
    return ""


def classify_preview_open(status: int, data) -> tuple:
    """`(opened, push_ms|None)` · `(off,)` (the console switch, or an app without the preview) · `(refused, reason)`."""
    if status in (200, 201):
        if isinstance(data, dict) and data.get("preview") == "on":
            push = data.get("push_ms")
            return ("opened", int(push) if isinstance(push, int) and not isinstance(push, bool) else None)
        return ("refused", "bad_answer")
    reason, code = _preview_reason(data), answer_code(data)
    if status == 409 and reason == "preview_off":
        return ("off",)
    if status in (404, 405) and not code:
        return ("off",)                           # an older app
    if status == 409 and reason:
        return ("refused", reason)
    if status == 401:
        return ("refused", "password")
    if status == 503:
        return ("refused", "offline")
    if status == 0:
        return ("refused", "unreachable")
    return ("refused", code or f"http-{status}")


def classify_preview_push(status: int, data) -> tuple:
    """`(answer, {seq, stable, tentative, language, busy})` or `(failed, code)`."""
    if status != 200:
        return ("failed", answer_code(data) or ("unreachable" if status == 0 else f"http-{status}"))
    seq = data.get("seq") if isinstance(data, dict) else None
    if not isinstance(seq, int) or isinstance(seq, bool):
        return ("failed", "bad_answer")
    return ("answer", {"seq": seq, "stable": data.get("stable") if isinstance(data.get("stable"), str) else "",
                       "tentative": data.get("tentative") if isinstance(data.get("tentative"), str) else "",
                       "language": data.get("language") if isinstance(data.get("language"), str) else None,
                       "busy": data.get("busy") is True})


def preview_master(config: Config) -> dict | None:
    """`GET /v1/dictations/preview/status` → `{enabled, push_ms}` (the console's switch); None = unknown."""
    answer = app_call(config, "GET", PREVIEW_STATUS_PATH)
    data = answer.json()
    if answer.status != 200 or not isinstance(data, dict) or not isinstance(data.get("enabled"), bool):
        return None
    push = data.get("push_ms")
    return {"enabled": data["enabled"], "push_ms": push if isinstance(push, int) else None}


class PreviewStreamer:
    """One take's preview: open, push the new samples every `push_ms`, apply the answers, close. A daemon thread;
    `on_update(snapshot)` is called with each changed snapshot, in order (the GUI wraps it in `GLib.idle_add`).
    `stop()` never waits: the `DELETE` follows on its own thread whenever a session may exist.

    `call(method, path, json_body, data, timeout)` is the HTTP half (tests fake it); `source(offset)` gives the
    samples since `offset` (`wav_samples_since` on rec.wav by default). Never logs a word."""

    def __init__(self, config: Config, take_id: str, *, headers: dict | None = None, mode: str = "dictate",
                 wav: str | None = None, source=None, on_update=None, call=None, logger=log,
                 interval: float = PREVIEW_PUSH_SEC, push_deadline: float = PREVIEW_PUSH_DEADLINE,
                 open_deadline: float = PREVIEW_OPEN_DEADLINE, prompt_loader=None, use_server_interval: bool = True,
                 clock=time.monotonic, app_ready: "threading.Event | None" = None, app_wait: float = 0.8):
        self.config, self.take_id, self.mode = config, take_id, mode
        # `headers` may be a callable: built when the open is sent, so the take's app (looked up at the press, on
        # another thread) is in them — the streamer waits at most `app_wait` s for `app_ready` first.
        self._headers = headers
        self.app_ready, self.app_wait = app_ready, app_wait
        self.source = source or (lambda offset: wav_samples_since(wav, offset))
        self.on_update = on_update or (lambda snapshot: None)
        self._call = call or self._http
        self.log = logger
        self.interval, self.push_deadline, self.open_deadline = interval, push_deadline, open_deadline
        self.use_server_interval = use_server_interval
        self.prompt_loader = prompt_loader or (lambda: fetch_vocabulary_prompt(config))
        self.clock = clock
        self.tracker = PreviewTracker()
        self.pushes = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._closer: threading.Thread | None = None
        self._may_exist = False
        self._lock = threading.Lock()

    @property
    def path(self) -> str:
        return f"{DICTATIONS_PATH}/{self.take_id}/preview"

    @property
    def headers(self) -> dict:
        value = self._headers() if callable(self._headers) else self._headers
        return dict(value or {})

    def _http(self, method, path, json_body, data, timeout):
        if data is not None:
            answer = app_call(self.config, method, path, data=data, content_type="audio/L16; rate=16000",
                              timeout=timeout)
        else:
            answer = app_call(self.config, method, path, json_body=json_body, headers=self.headers, timeout=timeout)
        return answer.status, answer.json()

    def start(self) -> bool:
        if not is_dictation_id(self.take_id) or self._thread is not None:
            return False
        self._thread = threading.Thread(target=self._run, daemon=True, name="dictate-preview")
        self._thread.start()
        return True

    def stop(self) -> None:
        """Release, cancel or Escape: the loop ends now; the close follows by itself (fire and forget)."""
        self._stop.set()
        with self._lock:
            if self._may_exist and self._closer is None:
                self._may_exist = False
                self._closer = threading.Thread(target=self._close, daemon=True, name="dictate-preview-close")
                self._closer.start()

    def join(self, timeout: float = 5.0) -> None:
        """Tests: wait for the loop and its close."""
        if self._thread is not None:
            self._thread.join(timeout)
        if self._closer is not None:
            self._closer.join(timeout)

    def _close(self) -> None:
        with contextlib.suppress(Exception):
            self._call("DELETE", self.path, None, None, 2.0)

    def _emit(self) -> None:
        if not self._stop.is_set():
            self.on_update(self.tracker.snapshot())

    def _run(self) -> None:
        try:
            prompt = self.prompt_loader()
        except Exception:                         # noqa: BLE001 — the preview goes without the vocabulary
            prompt = ""
        if self._stop.is_set():
            return
        if self.app_ready is not None and not self.app_ready.wait(max(0.0, self.app_wait)):
            self.log("preview: the app lookup did not finish in time — the preview opens without the app labels")
        if self._stop.is_set():
            return
        body = preview_open_body(self.config.model, self.config.language, prompt, self.mode)
        with self._lock:
            self._may_exist = True                # an open that times out may still have made a session
        try:
            status, data = self._call("POST", self.path, body, None, self.open_deadline)
        except Exception:                         # noqa: BLE001
            status, data = 0, None
        opened = classify_preview_open(status, data)
        if opened[0] != "opened":
            with self._lock:
                self._may_exist = opened[0] == "refused" and opened[1] in ("unreachable",)
            if opened[0] == "off":
                self.log("preview: off (the console switch, or this app has no preview)")
                self.tracker.off()
            else:
                self.log(f"preview: unavailable ({opened[1]}) — the take records as usual")
                self.tracker.fail(opened[1])
            self._emit()
            if self._stop.is_set():
                self.stop()
            return
        interval = self.interval
        if self.use_server_interval and opened[1] and 100 <= opened[1] <= 5000:
            interval = opened[1] / 1000.0
        self.log(f"preview: opened (push every {int(round(interval * 1000))} ms)")
        self._emit()
        offset = 0
        while not self._stop.wait(interval):
            chunk = self.source(offset)
            if chunk is None:
                break                             # the recording ended
            at, data = chunk
            if not data:
                continue                          # nothing new (the app refuses an empty push)
            try:
                status, answer = self._call("POST", f"{self.path}/audio?offset={at}", None, data,
                                            self.push_deadline)
            except Exception:                     # noqa: BLE001
                status, answer = 0, None
            if self._stop.is_set():
                break
            kind, value = classify_preview_push(status, answer)
            if kind == "failed":
                if value == "preview_not_found":
                    with self._lock:
                        self._may_exist = False
                self.log(f"preview: stopped ({value}) — the take goes on")
                self.tracker.fail(value)
                self._emit()
                break
            offset = at + len(data) // 2
            self.pushes += 1
            if self.tracker.answer(value, self.clock()):
                self._emit()
        self.stop()


# --------------------------------------------------------------------------- take engine
@dataclasses.dataclass
class Result:
    outcome: str
    exit_code: int = EXIT_OK
    message: str = ""
    text: str = ""
    transcript: str = ""         # the original transcript, kept when only the translation failed
    typed_via: str = ""
    duration: float = 0.0
    kept_wav: str | None = None
    post: PostResult | None = None
    cleaned: bool = False        # GS-6: the text is the text model's clean-up (or a styled translation)
    cleanup_model: str = ""      # the text model that cleaned it, when the reply said
    fallback: str = ""           # too-slow | no-text-model | failed: the clean-up failed, the text is AS SPOKEN
    fallback_reason: str = ""    # why (`failed` only); never the dictated text
    # P8.1 item 3 (edit by voice): the result replaces a selection. `copy_reason` (terminal · moved · access) = it
    # was copied instead; `rejected` = a refused rewrite (copy only); `code` = the app's error code.
    edit: bool = False
    copy_reason: str = ""
    edit_op: str | None = None
    rejected: str | None = None
    code: str = ""


# GS-6: the result states of a clean-up (`-raw` = the transcript went in as spoken after a failed clean-up).
RAW_OUTCOMES = ("done-typed-raw", "done-pasted-raw", "done-copied-raw")
# Failures whose audio is kept in failed.wav for the pill's Retry.
AUDIO_RETRY_OUTCOMES = ("app-unreachable", "wrong-password", "worker-offline", "no-translate", "http-error")
# P8.1 item 3: an edit's end states. `edit-timeout` / `edit-failed` can re-run the edit (Retry); the others end there.
EDIT_OUTCOMES = ("done-edited", "done-edit-copied", "edit-unchanged", "edit-not-an-edit", "edit-timeout",
                 "edit-failed", "edit-no-selection", "edit-secure", "edit-too-long", "edit-no-tool")
EDIT_REFUSALS = {"empty": "edit-no-selection", "secure": "edit-secure", "too-long": "edit-too-long",
                 "unavailable": "edit-no-tool"}
DICTIONARY_ECHO_MESSAGE = "Heard only your dictionary words — nothing to paste"


_ERROR_OUTCOMES = {
    "unreachable": "app-unreachable",
    "unauthorized": "wrong-password",
    "worker-offline": "worker-offline",
    "no-endpoint": "no-translate",
    "http-error": "http-error",
    "no-text": "http-error",
    "local": "recorder-failed",
}


class TakeEngine:
    """One take: start -> listening -> finish (POST) -> deliver (type). Synchronous on purpose.

    The GUI drives it from a worker thread for `finish` and the main loop for `deliver`; the tests and
    `--self-test` drive it directly. `history` is the state sequence, which is what the tests assert.
    """

    def __init__(self, config: Config, *, mode: str = "dictate", logger=log, notifier=notify,
                 clipboard=None, wav: str | None = None, lock: TakeLock | None = None,
                 keeper: ClipboardKeeper | None = None, cleanup_deadline: float | None = None,
                 cleanup_request=None, config_loader=None, reporter=None, app: "DictationApp | None" = None):
        # The take's settings, frozen when the engine is made (one engine per take). Only a Retry swaps in the
        # CURRENT APP_URL and PASSWORD (owner 55b, option B); language, model, mode and target stay the take's.
        self.config = config
        self.mode = mode if mode in TAKE_MODES else "dictate"
        self.log = logger
        self.notify = notifier
        self.clipboard = clipboard
        self.state = "idle"
        self.history: list[str] = []
        self._recorder: Recorder | None = None
        self._lock = lock or TakeLock(logger=logger)
        self._wav = wav
        self._frozen = 0.0
        self._last_mode = self.mode
        self.target = config.translate_target     # frozen when the take starts, like the mode
        self.last_transcript = ""                 # kept so a failed translation can be retried
        self.keeper = keeper                      # puts the owner's clipboard back after a paste
        self.cleanup_deadline = cleanup_deadline  # tests: the client wait (None = CLEANUP_TIMEOUT_SEC + 2 s)
        self._cleanup_request = cleanup_request   # tests: the HTTP half of a clean-up call
        self._config_loader = config_loader or Config.load
        self.kept_text: Result | None = None      # ready text a failed paste could not deliver (Retry re-pastes)
        self.kept_raw = ""                        # the transcript pasted as spoken, for Retry clean-up
        self.raw_fallback = ""                    # … and why it was (too-slow | no-text-model | failed)
        self.raw_reason = ""
        self.cleanup_language: str | None = None  # the language the clean-up was sent with (Retry sends it again)
        self.cleanup_retrying = False             # a Retry clean-up runs (no As spoken: the text is typed)
        self._retry_from = ""                     # the as-spoken state a Retry clean-up started from
        self._call: CleanupCall | None = None
        self._stop_lock = threading.Lock()        # guards _call / _pending_stop / _cleanup_open across threads
        self._pending_stop = ""                   # As spoken / drop pressed before the call existed (QA-4)
        self._cleanup_open = False                # between `cleaning-up` and the end of the wait
        self._kept_audio = False
        self._retrying_audio = False              # a retry is re-sending failed.wav (W5)
        self._retrying_kept = False               # a retry is re-pasting kept text (W5)                  # this take's failure kept its audio in failed.wav
        # P8.1 item 1 (dictation history): the take's id, the id the app answered with (only then is the outcome
        # reported), and what the report needs. `reporter(config, id, body)` replaces the fire-and-forget POST in
        # tests. `app` (item 2) is the window the take goes into: labels only, set by the GUI at the press.
        self.dictation_id = ""
        self.answered_id = ""
        self.app = app
        self.reporter = reporter
        self._adopted = False                     # a failed take kept on disk by an earlier run (failed.json)
        self._ended_at = 0.0                      # the take's end (the report's total_sec)
        self._as_spoken = False                   # As spoken was chosen during the clean-up
        self._cleanup_timeout = False             # the client gave up on the clean-up with no answer
        self._cleanup_sec: float | None = None
        # P8.1 item 3 (edit by voice): the selection read at the press (memory only), the spoken instruction, and
        # `edit_verifier(selection, app) -> None | "terminal" | "moved"` — the GUI's check right before a paste.
        self.selection = ""
        self.selection_state = ""                 # "" · reading · found · empty · secure · too-long · unavailable
        self._selection_ready = threading.Event()
        self.instruction = ""
        self.edit_verifier = None
        self.edit_deadline: float | None = None   # tests: the client wait (None = EDIT_TIMEOUT_SEC + 2 s)
        self.edit_request = None                  # tests: the HTTP half of /v1/text/edit
        self._edit_call: EditCall | None = None
        self._edit_client_timeout = False
        self.last_edit: Result | None = None      # the finished edit (Original / Result buttons)
        # P8.1 item 5: the take's preview streamer (never read by the upload, the clean-up or the paste).
        self.preview: PreviewStreamer | None = None
        self._app_ready = threading.Event()       # set once the press's app lookup is done (found or not)

    # -- introspection -----------------------------------------------------------
    @property
    def wav_path(self) -> str:
        return self._wav or os.path.join(runtime_dir(), "rec.wav")

    def elapsed(self) -> float:
        if self.state == "listening" and self._recorder is not None:
            return self._recorder.elapsed()
        return self._frozen

    def limit_hit(self) -> bool:
        return (self.state == "listening" and self.config.max_seconds > 0
                and self.elapsed() >= self.config.max_seconds)

    @property
    def cleanup_applies(self) -> bool:
        """Does this take get a clean-up (its frozen CLEANUP and mode)? Never an edit or an assistant command."""
        if self._last_mode in ("edit", "assistant"):
            return False
        return cleanup_applies(self.config.cleanup, self._last_mode)

    @property
    def can_retry(self) -> bool:
        """A failed take that Retry can still finish (owner B2: the tray's Retry Last Take and the pill's "Settings
        changed" offer): its audio is kept, or its transcript can be translated again, or its text pasted again."""
        if self.state == "typing-failed" and self.kept_text is not None:
            return True
        if self.state == "translate-failed":
            return bool(self.last_transcript)
        if self.state in ("edit-timeout", "edit-failed"):
            return bool(self.selection and self.instruction)
        if self.state in AUDIO_RETRY_OUTCOMES or self.state == "typing-failed" or (
                self._adopted and self.state == "idle"):
            return self._kept_audio and os.path.exists(failed_wav_path())
        return False

    @property
    def can_retry_cleanup(self) -> bool:
        """The pill's Retry on `Pasted as spoken`: clean the kept transcript again and copy it."""
        return self.state in RAW_OUTCOMES and bool(self.kept_raw)

    def retry_offer(self, new_config: Config) -> bool:
        """B2 rule (the GTK pill offer is DESIGN first, L10): after Settings saved a changed APP_URL or PASSWORD,
        offer "Settings changed — Retry the last take?" while a retryable failed take exists."""
        changed = (str(new_config.app_url).rstrip("/"), new_config.password) != (
            self.config.app_url, self.config.password)
        return changed and self.can_retry

    def refresh_connection(self, current: Config | None = None) -> bool:
        """Give the frozen take the CURRENT APP_URL and PASSWORD (dictate.conf re-read now), nothing else.
        A config that does not load keeps what the take had. True when either changed."""
        if current is None:
            try:
                current = self._config_loader()
            except ConfigError as exc:
                self.log(f"retry: {exc} — using the settings already loaded")
                return False
            if not current.exists:
                return False
        if (current.app_url, current.password) == (self.config.app_url, self.config.password):
            return False
        self.log("retry: the app address or password changed since the take — using the current ones")
        self.config = dataclasses.replace(self.config, app_url=current.app_url, password=current.password)
        return True

    # -- state -------------------------------------------------------------------
    def _transition(self, name: str) -> None:
        self.history.append(name)
        self.state = "idle" if name == "cancelled" else name
        if name == "typing" and self.keeper is not None:
            # Off the GTK main loop (finish and the clean-up run on a worker thread): read the owner's clipboard
            # now, before any of our text goes on it.
            self.keeper.prepare()

    def _cleanup(self) -> None:
        for path in (self.wav_path, os.path.join(runtime_dir(), "rec.out")):
            with contextlib.suppress(OSError):
                os.unlink(path)

    def _release(self) -> None:
        self._lock.release()

    # -- recording ---------------------------------------------------------------
    def start(self, mode: str | None = None) -> Result | None:
        if mode:
            self.mode = mode if mode in TAKE_MODES else "dictate"
        if self.state == "listening":
            return Result("busy", EXIT_OK, "already listening")
        self.history = []
        self._last_mode = self.mode
        self._frozen = 0.0
        self.target = self.config.translate_target
        self.last_transcript = ""
        self.dictation_id = new_dictation_id()    # P8.1: one id per take, reused by every Retry of it
        self._app_ready.clear()
        self.answered_id = ""
        self._adopted = False
        self._as_spoken = self._cleanup_timeout = False
        self._cleanup_sec = None
        self.selection, self.instruction, self._edit_client_timeout = "", "", False
        self.selection_state = "reading" if self.mode == "edit" else ""
        self._selection_ready.clear()
        if not self._lock.acquire():
            self._transition("busy")
            self.notify("Already running")
            return Result("busy", EXIT_OK, "another dictation is already running")
        recorder = Recorder(self._wav, logger=self.log, target=self.config.mic_device)
        try:
            recorder.start()
        except MissingTool as exc:
            self._release()
            self._transition("config-error")
            self.log(f"error(1): {exc}")
            return Result("config-error", EXIT_USAGE, str(exc))
        except RecorderError as exc:
            self._release()
            self._transition("recorder-failed")
            self.log(f"error(2): {exc}")
            return Result("recorder-failed", EXIT_RECORDING, str(exc))
        self._recorder = recorder
        self._transition("listening")
        return None

    # -- P8.1 item 5: the streaming preview ------------------------------------------------------------------------
    def start_preview(self, on_update=None, **streamer) -> bool:
        """Stream this take's audio to the preview (PREVIEW on, a listening dictate / translate / edit take). The
        words go to `on_update` only; nothing the take does later reads them."""
        if (self.state != "listening" or not self.config.preview or self._last_mode not in PREVIEW_MODES
                or self.preview is not None):
            return False
        target = self.target if self._last_mode == "translate" else None
        streamer.setdefault("app_ready", self._app_ready)
        self.preview = PreviewStreamer(self.config, self.dictation_id, mode=self._last_mode, wav=self.wav_path,
                                       headers=lambda: audio_headers(self.dictation_id, self._last_mode, target,
                                                                     self.app),
                                       on_update=on_update, logger=self.log, **streamer)
        return self.preview.start()

    def stop_preview(self) -> None:
        """Release, cancel, Escape: the preview stops at once (its close runs on its own thread)."""
        streamer = self.preview
        if streamer is not None:
            streamer.stop()
            self.log(f"preview: closed after {streamer.pushes} push(es)")

    def cancel(self) -> bool:
        if self.state != "listening":
            return False
        self.stop_preview()
        self._stop_recorder()
        self._cleanup()
        self._release()
        self._transition("cancelled")
        self.notify("Recording discarded")
        self.log("cancelled")
        return True

    def _stop_recorder(self) -> None:
        recorder, self._recorder = self._recorder, None
        if recorder is not None:
            self._frozen = recorder.elapsed()
            recorder.stop()

    # -- finish / deliver --------------------------------------------------------
    def _complete(self, outcome: str, exit_code: int, message: str, *, keep: bool = False,
                  duration: float | None = None, post: PostResult | None = None) -> Result:
        if keep and not (self._retrying_audio and os.path.abspath(self.wav_path) == os.path.abspath(
                failed_wav_path())):
            drop_failed_meta()                    # W3 order: the old id goes first, new audio, then the new id
        kept = keep_failed_audio(self.wav_path) if keep else None
        if keep and kept is None and self._retrying_audio and os.path.exists(failed_wav_path()):
            kept = failed_wav_path()              # a retry that failed again: its audio is still the kept take
        if kept is not None:
            save_failed_meta(self.dictation_id, self._last_mode,
                             self.target if self._last_mode == "translate" else None)
        self._kept_audio = kept is not None
        self._retrying_audio = False
        if self.keeper is not None:
            self.keeper.left()                    # S3: nothing will be pasted
        self._cleanup()
        self._release()
        self._transition(outcome)
        self.log(f"error({exit_code}): {message}", secret=self.config.password)
        return Result(outcome, exit_code, message=message, duration=duration if duration is not None
                      else self._frozen, kept_wav=kept, post=post)

    def finish(self, *, limit: bool = False) -> Result:
        """Stop the recorder and POST. Returns outcome 'text' (then call deliver) or a failure."""
        if self.state != "listening" or self._recorder is None:
            return Result("idle", EXIT_OK, "nothing is recording")
        if limit:
            self._transition("limit-reached")
        duration = self.elapsed()
        self._ended_at = time.monotonic()        # P8.1: the report's total_sec runs from here
        self.stop_preview()                      # P8.1 item 5: closed before the upload, which never waits on it
        self._transition("transcribing")
        self._stop_recorder()
        self._frozen = duration
        self.log(f"recording stopped after {duration:.1f}s (mode {self._last_mode})")
        wav = self.wav_path
        try:
            size = os.path.getsize(wav)
        except OSError:
            size = 0
        if size <= 0:
            return self._complete("recorder-failed", EXIT_RECORDING,
                                  "no audio was recorded (is the microphone available?)",
                                  duration=duration)
        if size < MIN_WAV_BYTES:
            return self._complete("nothing-heard", EXIT_NOTHING,
                                  "that was too short — press the key, speak, then press it again",
                                  duration=duration)
        if self._last_mode == "edit":
            return self._send_edit(wav, duration)
        if self._last_mode == "assistant":
            return self._send_assistant(wav, duration)
        if self._last_mode == "translate" and self.target != DEFAULT_TRANSLATE_TARGET:
            return self._transcribe_and_translate(wav, duration)
        return self._send(wav, duration, self._last_mode)

    def _post_failure(self, post: PostResult, duration: float, *, wav: str | None = None,
                      delete_on_success: bool = False) -> Result:
        if post.status == "empty":
            if delete_on_success:
                with contextlib.suppress(OSError):
                    os.unlink(wav or self.wav_path)
            return self._complete("nothing-heard", EXIT_NOTHING, post.message, duration=duration,
                                  post=post)
        outcome = _ERROR_OUTCOMES.get(post.reason, "http-error")
        return self._complete(outcome, EXIT_APP, post.message, keep=True, duration=duration,
                              post=post)

    # -- P8.1 item 1: the take's headers and its outcome report -----------------------------------------------
    def audio_headers(self) -> dict:
        """`X-Dictation-*` for this take's audio upload (the same id on every Retry)."""
        target = self.target if self._last_mode == "translate" else None
        return audio_headers(self.dictation_id, self._last_mode, target, self.app)

    def text_headers(self, with_app: bool = False) -> dict:
        """`X-Dictation-Id` on the text calls (the id the app answered with, else ours), + the app labels."""
        return text_headers(self.answered_id or self.dictation_id, self.app if with_app else None)

    def _note_answer(self, post: PostResult) -> None:
        """Use the app's id from here on (it may have replaced ours); no id in the answer = nothing to report."""
        if post.dictation_id:
            self.dictation_id = post.dictation_id
        self.answered_id = post.dictation_id or ""

    def delivered_kind(self, result: Result) -> str:
        """What reached the cursor or the clipboard: cleaned · translated · spoken (the report's `delivered`)."""
        translate = self._last_mode == "translate"
        if result.fallback:
            return "translated" if translate else "spoken"
        if result.cleaned:
            return "translated" if translate and self.target != DEFAULT_TRANSLATE_TARGET else "cleaned"
        return "translated" if translate else "spoken"

    def send_report(self, body: dict | None) -> bool:
        """Fire and forget (2 s), only when the upload's answer carried an id. Never changes the take."""
        if not body or not self.answered_id:
            return False
        try:
            if self.reporter is not None:
                self.reporter(self.config, self.answered_id, body)
            else:
                report_async(self.config, self.answered_id, body, logger=self.log)
        except Exception as exc:                  # a report must never break a take
            self.log(f"report: skipped ({exc.__class__.__name__})")
            return False
        return True

    def _report_delivery(self, result: Result) -> None:
        total = time.monotonic() - self._ended_at if self._ended_at else None
        if result.edit:
            reason = EDIT_COPY_REASONS.get(result.copy_reason or "access", "access")
            kept = "kept-original" if result.outcome == "done-edit-copied" and reason != "access" else None
            body = delivery_report(result.outcome, result.typed_via, delivered="edited", total_sec=total,
                                   copy_reason=reason, edit_status=kept,
                                   error="wtype, xdotool and the clipboard all failed"
                                   if result.outcome == "typing-failed" else "")
            if body is not None and EDIT_VIA:
                body.setdefault("edit", {})["via"] = EDIT_VIA
            self.send_report(body)
            return
        error = "wtype, xdotool and the clipboard all failed" if result.outcome == "typing-failed" else ""
        self.send_report(delivery_report(
            result.outcome, result.typed_via, delivered=self.delivered_kind(result), error=error,
            as_spoken=self._as_spoken, cleanup_timeout=self._cleanup_timeout, cleanup_sec=self._cleanup_sec,
            total_sec=total))

    def set_app(self, app: "DictationApp | None") -> None:
        """The press's app lookup is done (any thread): keep the first answer, and let the preview's open go."""
        if self.app is None:
            self.app = app
        self._app_ready.set()

    def adopt_failed_take(self, kept: dict | None = None) -> bool:
        """A take that failed in an EARLIER run (failed.wav + failed.json): Retry Last Take re-sends it with the SAME
        id. Only dictate/translate takes (an edit's selection or an assistant answer does not outlive the run)."""
        kept = kept if kept is not None else load_failed_take()
        if not kept or kept.get("mode") not in ("dictate", "translate"):
            return False
        self.dictation_id = kept["id"]
        self.mode = self._last_mode = kept["mode"]
        if kept.get("target") in TRANSLATE_TARGETS:
            self.target = kept["target"]
        self._kept_audio = self._adopted = True
        self.log(f"retry: a failed {self._last_mode} take from an earlier run is kept for Retry Last Take")
        return True

    # -- P8.1 item 3: edit by voice ---------------------------------------------------------------------------
    def set_selection(self, read: "SelectionRead") -> None:
        """The primary selection read at the press (the GUI reads it off the GTK thread). Memory only."""
        self.selection_state = read.kind
        self.selection = read.text if read.kind == "found" else ""
        self._selection_ready.set()

    def abort_edit(self) -> Result | None:
        """The selection was refused (none, a password manager's entry, too long, no tool): the recording stops,
        nothing is sent, and the pill says why. None when this is not a listening edit take."""
        outcome = EDIT_REFUSALS.get(self.selection_state)
        if self.state != "listening" or self._last_mode != "edit" or outcome is None:
            return None
        self.stop_preview()
        self._stop_recorder()
        self._cleanup()
        self._release()
        self._transition(outcome)
        self.log(f"edit: no usable selection ({self.selection_state}) — nothing recorded or sent")
        return Result(outcome, EXIT_NOTHING, message=self.selection_state)

    def _send_edit(self, wav: str, duration: float, *, delete_on_success: bool = False) -> Result:
        """Transcribe the instruction (`X-Dictation-Mode: edit`), then rewrite the selection."""
        if not self._selection_ready.wait(EDIT_SELECTION_TIMEOUT + 0.5) and not self.selection:
            self.selection_state = self.selection_state if self.selection_state != "reading" else "unavailable"
        refusal = EDIT_REFUSALS.get(self.selection_state) if not self.selection else None
        if not self.selection:
            refusal = refusal or "edit-no-selection"
            self._cleanup()
            self._release()
            self._transition(refusal)
            self.log(f"edit: no usable selection ({self.selection_state or 'none'}) — nothing sent")
            return Result(refusal, EXIT_NOTHING, message=self.selection_state, duration=duration)
        prompt = fetch_vocabulary_prompt(self.config)
        post = post_audio(self.config, wav, "edit", prompt=prompt, headers=self.audio_headers())
        self._note_answer(post)
        code = post.code if post.code is not None else "000"
        self.log(f"POST /v1/audio/transcriptions -> HTTP {code} ({duration:.1f}s, edit instruction)")
        if post.status != "ok":
            return self._post_failure(post, duration, wav=wav, delete_on_success=delete_on_success)
        if delete_on_success:
            with contextlib.suppress(OSError):
                os.unlink(wav)
            drop_failed_meta()
        self.instruction = shorten_instruction(post.text)
        if self.instruction != post.text:
            self.log("edit: the instruction was shortened to 500 characters")
        return self._run_edit(duration)

    def _run_edit(self, duration: float) -> Result:
        """`POST /v1/text/edit` on the kept selection + instruction, then the verdict (blocking: a worker thread)."""
        self._transition("editing")
        timeout = parse_edit_timeout(self.config.edit_timeout_sec)
        call = EditCall(self.config, self.selection, self.instruction, timeout,
                        headers=self.text_headers(with_app=True), deadline=self.edit_deadline,
                        request=self.edit_request)
        self._edit_call = call
        try:
            answer = call.wait()
        finally:
            self._edit_call = None
        self.log(f"POST {EDIT_PATH} -> {answer.kind}{' ' + answer.reason if answer.reason else ''}"
                 f"{' ' + answer.code if answer.code else ''} ({len(self.selection)} characters"
                 f"{', op ' + answer.op if answer.op else ''})")
        if answer.kind == "edited":
            reason = ""
            if self.edit_verifier is not None:
                try:
                    reason = self.edit_verifier(self.selection, self.app) or ""
                except Exception as exc:          # an unverifiable paste is copied, never forced
                    self.log(f"edit: the paste check failed ({exc.__class__.__name__}) — copying instead")
                    reason = "moved"
            elif self.app is not None and is_copy_only_app(self.app.id):
                reason = "terminal"
            self._transition("typing")
            return Result("text", EXIT_OK, text=answer.text, transcript=self.selection, duration=duration,
                          edit=True, copy_reason=reason, edit_op=answer.op, cleanup_model=answer.model)
        self._edit_client_timeout = answer.kind == "too_slow" and not answer.answered
        outcome = {"unchanged": "edit-unchanged", "not_an_edit": "edit-not-an-edit",
                   "too_slow": "edit-timeout"}.get(answer.kind, "edit-failed")
        message = (edit_reason_words(answer.reason, answer.op) if outcome == "edit-unchanged"
                   else answer.detail or outcome)
        self._cleanup()
        self._release()
        self._transition(outcome)
        result = Result(outcome, EXIT_APP if outcome in ("edit-timeout", "edit-failed") else EXIT_OK,
                        message=message, transcript=self.selection, duration=duration, edit=True,
                        edit_op=answer.op, rejected=answer.rejected, code=answer.code)
        result.fallback_reason = answer.reason
        self.last_edit = result
        if self._edit_client_timeout:
            self.send_report(report_body(delivered="none", edit="client-timeout", edit_via=EDIT_VIA))
        elif EDIT_VIA:
            self.send_report(report_body(edit_via=EDIT_VIA))
        return result

    def cancel_edit(self) -> bool:
        """× / Escape while editing: stop waiting (the late answer is ignored, nothing is pasted)."""
        call = self._edit_call
        return bool(call is not None and self.state == "editing" and call.stop())

    def retry_edit(self, current: Config | None = None) -> Result | None:
        """Retry on `Edit took too long` / `Couldn't edit`: the same selection and instruction, never re-recorded."""
        if self.state not in ("edit-timeout", "edit-failed") or not (self.selection and self.instruction):
            return None
        if not self._lock.acquire():
            return Result("busy", EXIT_OK, "another dictation is already running")
        self.refresh_connection(current)
        self.history = []
        return self._run_edit(0.0)

    def _edit_outcome(self, booked: Result) -> Result:
        """An edit's delivery under its own names: pasted over the selection = `done-edited`, only on the clipboard =
        `done-edit-copied` (no paste access)."""
        names = {"done-typed": "done-edited", "done-pasted": "done-edited", "done-copied": "done-edit-copied"}
        name = names.get(booked.outcome)
        if name is None:
            return booked
        if self.history:
            self.history[-1] = name
        self.state = name
        booked = dataclasses.replace(booked, outcome=name,
                                     copy_reason="access" if name == "done-edit-copied" else "")
        self.last_edit = booked
        return booked

    def complete_edit_copy(self, result: Result, copied: bool) -> Result:
        """The result was verified as NOT pasteable (a terminal, the selection moved): it went on the clipboard
        (`copied`), the document keeps the original. A clipboard that refused it is a failed paste."""
        if result.outcome != "text" or not result.edit:
            return result
        self._cleanup()
        self._release()
        if not copied:
            self.kept_text = result
            self._transition("typing-failed")
            booked = dataclasses.replace(result, outcome="typing-failed", exit_code=EXIT_APP,
                                         message="the clipboard refused the edited text")
        else:
            self._transition("done-edit-copied")
            booked = dataclasses.replace(result, outcome="done-edit-copied", typed_via="copied")
            self.log(f"edit: copied {len(result.text)} characters ({result.copy_reason}) — the document is unchanged")
        self.last_edit = booked
        self._report_delivery(booked)
        return booked

    # -- P8.1 item 4: the assistant key --------------------------------------------------------------------------
    def _send_assistant(self, wav: str, duration: float, *, delete_on_success: bool = False) -> Result:
        """Transcribe the spoken command (`X-Dictation-Mode: assistant`, language auto, no clean-up). The question
        itself runs in an `AssistantSession` the GUI owns; the take (and its lock) ends here."""
        prompt = fetch_vocabulary_prompt(self.config)
        config = dataclasses.replace(self.config, language="auto")
        post = post_audio(config, wav, "assistant", prompt=prompt, headers=self.audio_headers())
        self._note_answer(post)
        code = post.code if post.code is not None else "000"
        self.log(f"POST /v1/audio/transcriptions -> HTTP {code} ({duration:.1f}s, assistant command)")
        if post.status != "ok":
            return self._post_failure(post, duration, wav=wav, delete_on_success=delete_on_success)
        if delete_on_success:
            with contextlib.suppress(OSError):
                os.unlink(wav)
            drop_failed_meta()
        self.instruction = assistant_command(post.text)
        self._cleanup()
        self._release()
        self._transition("thinking")
        return Result("assistant", EXIT_OK, text=self.instruction, duration=duration)

    def report_assistant(self, outcome: str, *, answered: bool = True) -> bool:
        """What the user did with the answer card (`assistant.outcome`; `delivered: answered` once one was shown)."""
        if outcome not in ASSISTANT_OUTCOMES:
            return False
        return self.send_report(report_body(delivered="answered" if answered else None, assistant=outcome))

    def _send(self, wav: str, duration: float, mode: str, *, delete_on_success: bool = False) -> Result:
        prompt = fetch_vocabulary_prompt(self.config)
        post = post_audio(self.config, wav, mode, prompt=prompt, headers=self.audio_headers())
        self._note_answer(post)
        code = post.code if post.code is not None else "000"
        try:
            size = os.path.getsize(wav)
        except OSError:
            size = 0
        self.log(f"POST {self.config.endpoint(mode)} -> HTTP {code} ({duration:.1f}s, {size} bytes, "
                 f"mode {mode})")
        if post.status == "ok":
            if delete_on_success:
                with contextlib.suppress(OSError):
                    os.unlink(wav)
                drop_failed_meta()
            # GS-6, always on (owner decision 12): a transcript that is only the dictionary list is never pasted.
            if is_vocabulary_echo(post.text, prompt):
                return self._dictionary_echo(post.text, duration)
            if self.cleanup_applies:
                self.last_transcript = post.text
                language = "en" if mode == "translate" else self._take_language()
                return self._clean_up(post.text, language, duration)
            self._transition("typing")
            return Result("text", EXIT_OK, text=post.text, duration=duration, post=post)
        return self._post_failure(post, duration, wav=wav, delete_on_success=delete_on_success)

    def _take_language(self) -> str | None:
        return None if self.config.language == "auto" else self.config.language

    def _dictionary_echo(self, transcript: str, duration: float) -> Result:
        """Nothing is pasted; the words stay copyable (the pill's Copy, Copy last transcript)."""
        self.last_transcript = transcript
        self._cleanup()
        self._release()
        self._transition("dictionary-echo")
        self.log("echo guard: the transcript is only the dictionary list — nothing pasted")
        return Result("dictionary-echo", EXIT_NOTHING, message=DICTIONARY_ECHO_MESSAGE,
                      transcript=transcript, duration=duration)

    def _open_cleanup(self) -> None:
        """Before `cleaning-up` is shown: from here on As spoken / a drop is honoured, even before the call
        exists (QA-4: it is queued and applied when the call is made)."""
        with self._stop_lock:
            self._cleanup_open, self._pending_stop, self._call = True, "", None

    def _close_cleanup(self) -> None:
        with self._stop_lock:
            self._cleanup_open, self._pending_stop, self._call = False, "", None

    def _cleanup_call(self, text: str, language: str | None, style: str | None = None) -> CleanupCall:
        style = style or self.config.cleanup_style
        call = CleanupCall(self.config, text, style, language,
                           self.config.cleanup_timeout_sec, deadline=self.cleanup_deadline,
                           request=self._cleanup_request,
                           headers=self.text_headers(with_app=style == "auto"))
        with self._stop_lock:
            self._call, pending, self._pending_stop = call, self._pending_stop, ""
        if pending:
            call.stop(pending)                    # pressed before the call existed: nothing is sent
        return call

    def _stop_cleanup(self, kind: str) -> bool:
        """Stop the running clean-up (or queue the stop until its call exists). False when it already ended."""
        with self._stop_lock:
            if not self._cleanup_open:
                return False
            call = self._call
            if call is None:
                self._pending_stop = kind
                return True
        return call.stop(kind)

    def _clean_up(self, text: str, language: str | None, duration: float) -> Result:
        """Clean `text` up, then hand it to deliver: the cleaned text, the guard's input (silently), or the text
        AS SPOKEN with the reason. `paste_as_spoken()` ends the wait at once (the answer is then ignored)."""
        self.cleanup_language = language
        self._open_cleanup()
        self._transition("cleaning-up")
        style = self.config.cleanup_style
        call = None
        try:
            call = self._cleanup_call(text, language)
            answer = call.wait()
            if style == "auto" and is_bad_style(answer.status, answer.code, answer.reason):
                # P8.1 item 2: an app from before Per app refuses `auto` — once more with light, logged.
                self.log("clean-up: this app has no Per app style yet — cleaning up with light")
                self._close_cleanup()
                self._open_cleanup()
                style = "light"
                call = self._cleanup_call(text, language, style)
                answer = call.wait()
        finally:
            self._close_cleanup()
        self._cleanup_timeout = bool(call.client_timeout or answer.code == "client-timeout")
        self._cleanup_sec = max(0.0, time.monotonic() - call.started) if call.started else None
        if answer.kind == "cleaned":
            self.log(f"POST {CLEANUP_PATH} -> cleaned ({style}, {len(text)} → {len(answer.text)} characters)")
            self._transition("typing")
            return Result("text", EXIT_OK, text=answer.text, transcript=text, duration=duration,
                          cleaned=True, cleanup_model=answer.model)
        if answer.kind == "guarded":
            self.log(f"POST {CLEANUP_PATH} -> {answer.reason} — pasting the text as spoken")
            self._transition("typing")
            return Result("text", EXIT_OK, text=answer.text, transcript=text, duration=duration)
        if answer.kind == "dictionary-echo":
            self.log(f"POST {CLEANUP_PATH} -> dictionary_echo — nothing pasted")
            return self._dictionary_echo(text, duration)
        if answer.kind in ("as-spoken", "dropped"):
            self._as_spoken = answer.kind == "as-spoken"
            self.log("clean-up: paste as spoken (chosen) — the clean-up was dropped")
            self._transition("typing")
            return Result("text", EXIT_OK, text=text, transcript=text, duration=duration)
        self.log(f"clean-up: {cleanup_log_message(answer.fallback, answer.reason)} — pasting the text as spoken")
        self._transition("typing")
        return Result("text", EXIT_OK, text=text, transcript=text, duration=duration,
                      fallback=answer.fallback, fallback_reason=answer.reason)

    def paste_as_spoken(self) -> bool:
        """GS-6 "As spoken" (pill, tray): while cleaning up, paste the transcript now and drop the clean-up."""
        if self.state != "cleaning-up" or self.cleanup_retrying:
            return False
        return self._stop_cleanup("as-spoken")

    def _transcribe_and_translate(self, wav: str, duration: float, *,
                                  delete_on_success: bool = False) -> Result:
        """A non-English target: transcribe with the normal take's fields, then translate the text."""
        prompt = fetch_vocabulary_prompt(self.config)
        post = post_audio(self.config, wav, "dictate", prompt=prompt, headers=self.audio_headers())
        self._note_answer(post)
        code = post.code if post.code is not None else "000"
        self.log(f"POST /v1/audio/transcriptions -> HTTP {code} ({duration:.1f}s, target "
                 f"{self.target}, translate)")
        if post.status != "ok":
            return self._post_failure(post, duration, wav=wav,
                                      delete_on_success=delete_on_success)
        if is_vocabulary_echo(post.text, prompt):
            if delete_on_success:
                with contextlib.suppress(OSError):
                    os.unlink(wav)
            return self._dictionary_echo(post.text, duration)
        self.last_transcript = post.text
        return self._translate_pending(duration, wav=wav, delete_on_success=delete_on_success)

    def _translate_pending(self, duration: float, *, wav: str | None = None,
                           delete_on_success: bool = False) -> Result:
        """Translate the kept transcript. A failure keeps it for the pill's Retry (no re-record)."""
        self._transition("translating")         # the Mac's state too (shared flows: dictate/testdata/cleanup.json)
        source = None if self.config.language == "auto" else self.config.language
        # GS-6: the clean-up style rides on the translation (one model call, no extra state).
        style = self.config.cleanup_style if self.cleanup_applies else None
        translated = translate_text(self.config, self.last_transcript, self.target, source, style=style,
                                    headers=self.text_headers(with_app=style == "auto"))
        if style == "auto" and not translated.ok and is_bad_style(translated.code or 0, "", translated.error):
            self.log("translate: this app has no Per app style yet — translating with light")
            style = "light"
            translated = translate_text(self.config, self.last_transcript, self.target, source, style=style,
                                        headers=self.text_headers())
        code = translated.code if translated.code is not None else "000"
        self.log(f"POST {TEXT_TRANSLATE_PATH} -> HTTP {code} ({len(self.last_transcript)} chars, "
                 f"target {self.target}, source {source or 'auto'}{f', style {style}' if style else ''})")
        if translated.ok:
            if delete_on_success:
                with contextlib.suppress(OSError):
                    os.unlink(wav or self.wav_path)
                drop_failed_meta()
            if style and translated.skipped:
                # Source == target: nothing was translated, so nothing was cleaned either (API contract). The
                # text is in the target language, so the clean-up is told that one.
                return self._clean_up(translated.text, self.target, duration)
            self._transition("typing")
            return Result("text", EXIT_OK, text=translated.text, transcript=self.last_transcript,
                          duration=duration, cleaned=bool(style))
        message = translate_error_message(translated.error)
        self._cleanup()
        self._release()
        self._transition("translate-failed")
        self.log(f"error({EXIT_APP}): {message}", secret=self.config.password)
        return Result("translate-failed", EXIT_APP, message=message,
                      transcript=self.last_transcript, duration=duration)

    def deliver(self, result: Result) -> Result:
        """Type (or copy) the text. Runs on the GUI's main thread so Gtk.Clipboard is safe.

        This is the chain without the KDE portal; the GUI puts `portal_deliver` in front of it and
        then calls `complete_delivery` with that outcome, so a portal paste that has to run on a
        worker thread still books the same states, log lines and cleanup as this one.
        """
        if result.outcome != "text" or not result.text:
            return result
        return self.complete_delivery(result, type_text(result.text, clipboard=self.clipboard,
                                                        logger=self.log, keeper=self.keeper))

    def complete_delivery(self, result: Result, via: str | None) -> Result:
        """Book one delivery (`_book_delivery`), then report its outcome (P8.1 item 1, fire and forget)."""
        booked = self._book_delivery(result, via)
        if result.edit and booked is not result:
            booked = self._edit_outcome(booked)
        if booked is not result or booked.outcome == "typing-failed":
            self._report_delivery(booked)
        return booked

    def _book_delivery(self, result: Result, via: str | None) -> Result:
        """Book one delivery: the state, the notification, the log, the cleanup and the lock.

        `via` is `typed`/`pasted`/`copied` from the chain, `portal-pasted` (the KDE portal pressed the
        chord) or `portal-denied` (the dialog said no; the text is on the clipboard), or None when
        nothing could hold the text.
        """
        if result.outcome != "text" or not result.text:
            return result
        raw = "-raw" if result.fallback else ""
        if via in ("typed", "pasted", "portal-pasted", "portal-denied", "copied") and self._retrying_kept:
            # W5: the kept text is delivered — the failed take's WAV must never be re-sent by a later Retry.
            with contextlib.suppress(OSError):
                os.unlink(failed_wav_path())
            self._kept_audio = self._retrying_kept = False
        if raw:
            self.kept_raw, self.raw_fallback, self.raw_reason = (result.text, result.fallback,
                                                                 result.fallback_reason)
        self.kept_text = None
        if via == "typed":
            self._transition("done-typed" + raw)
            self.log(f"typed {len(result.text)} characters", secret=self.config.password)
            self._cleanup()
            self._release()
            return dataclasses.replace(result, outcome="done-typed" + raw, typed_via="typed", exit_code=0)
        if via in ("pasted", "portal-pasted"):
            self._transition("done-pasted" + raw)
            how = "via the KDE portal" if via == "portal-pasted" else "with Ctrl+V"
            self.log(f"pasted {len(result.text)} characters ({how})", secret=self.config.password)
            self._cleanup()
            self._release()
            return dataclasses.replace(result, outcome="done-pasted" + raw,
                                       typed_via="portal" if via == "portal-pasted" else "pasted",
                                       exit_code=0)
        if via == "portal-denied":
            # The text is already on the clipboard (D2), so this is a failure coped with, not a lost
            # take: the pill says "Not allowed to paste / Copied instead — press Ctrl+V" (8 s).
            self._transition("paste-denied")
            self.notify("Not allowed to paste — press Ctrl+V")
            self.log(f"the portal denied the paste; {len(result.text)} characters stayed on the "
                     "clipboard", secret=self.config.password)
            self._cleanup()
            self._release()
            return dataclasses.replace(result, outcome="paste-denied", typed_via="copied",
                                       exit_code=0)
        if via == "copied":
            self._transition("done-copied" + raw)
            self.notify("Copied — press Ctrl+V to paste")
            self.log(f"copied {len(result.text)} characters", secret=self.config.password)
            self._cleanup()
            self._release()
            return dataclasses.replace(result, outcome="done-copied" + raw, typed_via="copied", exit_code=0)
        # Retry B: the text was ready (transcribed, translated, cleaned): Retry pastes it again, nothing re-sent.
        self.kept_text = result
        self._retrying_kept = False
        if self.keeper is not None:
            self.keeper.left()                    # S3: nothing was pasted
        message = ("could not type the text (wtype and xdotool failed, and the clipboard did not "
                   f"take it) — the take is in {failed_wav_path()}")
        if os.path.exists(self.wav_path):
            keep_failed_audio(self.wav_path)
            self._cleanup()
            self._release()
            self._transition("typing-failed")
            self.log(f"error({EXIT_APP}): {message}")
            return dataclasses.replace(result, outcome="typing-failed", exit_code=EXIT_APP,
                                       message=message)
        return self._complete("typing-failed", EXIT_APP, message)

    def retry(self, mode: str | None = None, current: Config | None = None) -> Result | None:
        """Re-send the kept failed take, as the pill's Retry does (owner 55b, option B): with the CURRENT
        APP_URL / PASSWORD from dictate.conf (`current`, else re-read now); language, model, mode and target stay
        the take's. A failed paste is pasted again from the kept text (nothing re-sent)."""
        if self.state == "typing-failed" and self.kept_text is not None:
            kept = self.kept_text
            self.history = []
            self._retrying_kept = True
            self._transition("typing")
            self.log(f"retry: pasting the {len(kept.text)} characters that were ready")
            return dataclasses.replace(kept, outcome="text", exit_code=EXIT_OK, message="")
        wav = failed_wav_path()
        if not self._kept_audio:
            # W5: only the audio THIS take kept. A failed.wav left by another take (or an older run) is never
            # sent by this Retry; the GUI starts a new take instead.
            return None
        try:
            if os.path.getsize(wav) <= 0:
                return None
        except OSError:
            return None
        self._retrying_audio = True
        self.refresh_connection(current)
        self.history = []
        self._frozen = 0.0
        self.kept_raw = ""
        self._transition("transcribing")
        if (mode or self._last_mode) == "edit":
            return self._send_edit(wav, 0.0, delete_on_success=True)
        if (mode or self._last_mode) == "assistant":
            return self._send_assistant(wav, 0.0, delete_on_success=True)
        if (mode or self._last_mode) == "translate" and self.target != DEFAULT_TRANSLATE_TARGET:
            return self._transcribe_and_translate(wav, 0.0, delete_on_success=True)
        return self._send(wav, 0.0, mode or self._last_mode, delete_on_success=True)

    def retry_translate(self, current: Config | None = None) -> Result | None:
        """Re-run only the translation step with the transcript we already have (never re-records), with the
        current APP_URL / PASSWORD like `retry`; the target and source language stay the take's."""
        if not self.last_transcript:
            return None
        self.refresh_connection(current)
        self.history = []
        self._frozen = 0.0
        self._transition("transcribing")
        return self._translate_pending(0.0)

    # -- Retry clean-up (GS-6, owner decision 2: copies the cleaned text, never pastes twice) --------------------
    def retry_cleanup(self, current: Config | None = None) -> Result | None:
        """Clean the transcript that was pasted as spoken again. Blocking (call it off the GTK main loop).

        Returns outcome `cleaned-copy` (put `text` on the clipboard, then call `complete_cleanup_copy`), the
        as-spoken outcome again with the new reason, or `dropped` (a new take cancelled it: ignore the result).
        """
        if not self.can_retry_cleanup:
            return None
        back, text = self.state, self.kept_raw
        self._retry_from = back
        self.history = []
        self.refresh_connection(current)
        self.cleanup_retrying = True
        self._open_cleanup()
        self._transition("cleaning-up")
        try:
            answer = self._cleanup_call(text, self.cleanup_language).wait()
        finally:
            self._close_cleanup()
        if answer.kind == "dropped":
            return Result("dropped", EXIT_OK, text=text, transcript=text)
        self.cleanup_retrying = False
        if answer.kind == "cleaned":
            return Result("cleaned-copy", EXIT_OK, text=answer.text, transcript=text, cleaned=True,
                          cleanup_model=answer.model)
        if answer.kind == "guarded":
            self.log(f"clean-up retry: {answer.reason}")
            return self._retry_as_spoken("failed", "the text model's answer didn't look like a clean-up")
        if answer.kind == "dictionary-echo":
            return self._retry_as_spoken("failed", "heard only your dictionary words")
        return self._retry_as_spoken(answer.fallback or "failed", answer.reason)

    def _retry_as_spoken(self, fallback: str, reason: str) -> Result:
        back = self._retry_from or "done-pasted-raw"
        self._retry_from = ""
        self.cleanup_retrying = False
        self.raw_fallback, self.raw_reason = fallback, reason
        self.log(f"clean-up retry: {fallback} — the text stays as spoken")
        self._transition(back)
        return Result(back, EXIT_OK, text=self.kept_raw, transcript=self.kept_raw, fallback=fallback,
                      fallback_reason=reason)

    def complete_cleanup_copy(self, result: Result, copied: bool) -> Result:
        """Book a Retry clean-up's copy: `done-cleaned-copied`, or as spoken again when the clipboard refused it."""
        if result.outcome != "cleaned-copy":
            return result
        if not copied:
            return self._retry_as_spoken("failed", "the clipboard refused the cleaned text")
        self._retry_from = ""
        self.log(f"clean-up retry: cleaned ({self.config.cleanup_style}, {len(result.transcript)} → "
                 f"{len(result.text)} characters) — copied")
        self.kept_raw = ""
        self._transition("done-cleaned-copied")
        booked = dataclasses.replace(result, outcome="done-cleaned-copied", typed_via="copied")
        self.send_report(delivery_report("done-cleaned-copied", "copied"))
        return booked

    def cancel_retry_cleanup(self) -> bool:
        """A Retry clean-up only copies, so it must never hold dictation up: a new press (or the pill's ×) drops
        it — its answer is ignored — and the take is back to "as spoken"."""
        if self.state != "cleaning-up" or not self.cleanup_retrying:
            return False
        if not self._stop_cleanup("dropped"):
            return False                          # S2: the answer won the race — it is booked, not dropped
        self.cleanup_retrying = False
        back = self._retry_from or "done-pasted-raw"
        self._retry_from = ""
        self.log("clean-up retry: dropped (a new take or dismissed) — the text stays as spoken")
        self._transition(back)
        return True


def run_take(config: Config, *, mode: str = "dictate", clipboard=None, logger=log,
             notifier=notify) -> Result:
    """A blocking take, used by `--self-test` and any headless caller of the engine."""
    engine = TakeEngine(config, mode=mode, logger=logger, notifier=notifier, clipboard=clipboard)
    started = engine.start()
    if started is not None:
        return started
    return engine.deliver(engine.finish())


# --------------------------------------------------------------------------- command socket
VERBS = ("toggle", "translate", "cancel", "status", "settings", "quit", "edit", "assistant")


class SocketBusy(Exception):
    """A live app already owns the command socket."""


def _connect(path: str, timeout: float) -> socket.socket:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect(path)
    except OSError:
        sock.close()
        raise
    return sock


def send_verb(verb: str, path: str | None = None, timeout: float = 2.0) -> str | None:
    """Send one verb to the running app. None means "nobody answered"."""
    target = path or socket_path()
    if not os.path.lexists(target):
        return None
    try:
        with _connect(target, timeout) as sock:
            sock.sendall((verb + "\n").encode("utf-8"))
            data = sock.recv(4096)
    except OSError:
        return None
    if not data:
        return None
    return data.decode("utf-8", "replace").strip()


def bind_command_socket(path: str | None = None, logger=log) -> tuple[socket.socket, str]:
    """Bind the 0600 command socket, taking over a stale one. Raises SocketBusy when live."""
    target = path or socket_path()
    private_dir(os.path.dirname(target))
    taken_over = False
    if os.path.lexists(target):
        try:
            probe = _connect(target, 0.3)
        except OSError:
            logger(f"removing a stale socket {target}")
            with contextlib.suppress(OSError):
                os.unlink(target)
            taken_over = True
        else:
            probe.close()
            raise SocketBusy(target)
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.bind(target)
        os.chmod(target, 0o600)
        sock.listen(8)
    except OSError:
        sock.close()
        raise
    return sock, "taken-over" if taken_over else "fresh"


class CommandServer:
    """A small threaded Unix-socket server: verbs from shortcuts and from dictate.sh."""

    def __init__(self, handler, path: str | None = None, logger=log):
        self.handler = handler
        self.path = path or socket_path()
        self.logger = logger
        self.sock: socket.socket | None = None
        self.how = "fresh"
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> str:
        self.sock, self.how = bind_command_socket(self.path, logger=self.logger)
        self._thread = threading.Thread(target=self._serve, name="dictate-socket", daemon=True)
        self._thread.start()
        return self.how

    def _serve(self) -> None:
        assert self.sock is not None
        self.sock.settimeout(0.5)
        while not self._stop.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle, args=(conn,), daemon=True).start()

    def _handle(self, conn: socket.socket) -> None:
        try:
            conn.settimeout(2.0)
            data = b""
            while b"\n" not in data and len(data) < 256:
                chunk = conn.recv(256)
                if not chunk:
                    break
                data += chunk
            verb = data.decode("utf-8", "replace").strip().splitlines()[0].strip() if data else ""
            if verb not in VERBS:
                reply = f"error: unknown verb {verb!r}"
            else:
                try:
                    reply = self.handler(verb) or "ok"
                except Exception as exc:        # a handler bug must not kill the server
                    self.logger(f"socket handler failed: {exc.__class__.__name__}")
                    reply = "error: handler failed"
            conn.sendall((str(reply).rstrip("\n") + "\n").encode("utf-8"))
        except OSError:
            pass
        finally:
            with contextlib.suppress(OSError):
                conn.close()

    def close(self) -> None:
        self._stop.set()
        if self.sock is not None:
            with contextlib.suppress(OSError):
                self.sock.close()
            self.sock = None
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None
        # Do not unlink a socket another instance has already taken over.
        try:
            probe = _connect(self.path, 0.2)
        except OSError:
            with contextlib.suppress(OSError):
                os.unlink(self.path)
        else:
            probe.close()


# --------------------------------------------------------------------------- installed layout
def _candidate_dirs(app_file: str | None = None) -> list[str]:
    here = os.path.dirname(os.path.abspath(app_file or __file__))
    candidates = [here, data_dir()]
    env_home = os.environ.get("WHISPER_DICTATE_HOME")
    if env_home:
        candidates.append(os.path.abspath(os.path.expanduser(env_home)))
    unique: list[str] = []
    for path in candidates:
        if path not in unique:
            unique.append(path)
    return unique


def resolve_core_dir(app_file: str | None = None) -> str | None:
    for directory in _candidate_dirs(app_file):
        if os.path.isfile(os.path.join(directory, "dictate_core.py")):
            return directory
    return None


# 55a: the approved "Voice bars" mark, one file per state, 18 × 18 symbolic SVGs (currentColor
# only, so Plasma recolours them for a light or dark panel). The file names are the tray's own
# (`busy` keeps its name for the transcribing state), and `translating`/`offline` are the two
# states the Linux app used to fold into listening/busy and error.
TRAY_ICONS = {
    "idle": "whisper-dictate-idle-symbolic",
    "listening": "whisper-dictate-listening-symbolic",
    "transcribing": "whisper-dictate-busy-symbolic",
    "translating": "whisper-dictate-translating-symbolic",
    "cleaning": "whisper-dictate-cleaning-symbolic",
    "error": "whisper-dictate-error-symbolic",
    "offline": "whisper-dictate-offline-symbolic",
}
STOCK_TRAY_ICON = "audio-input-microphone"
# L10 defect fix: Plasma shows an SNI icon loaded from `IconThemePath` with `currentColor` as plain black — it does
# not run the symbolic recolour for these items (measured on the owner's dark panel, 2026-10-30). So each state also
# ships one already-tinted variant per scheme, and the app asks for the one that matches the current theme. The
# colours are Breeze's own panel foregrounds (`#232629` light, `#eff0f1` dark); contrast against the panel
# background is 12.9:1 and 13.5:1.
TRAY_PANEL_COLOURS = {"light": "#232629", "dark": "#eff0f1"}


def tray_icon_name(state: str, scheme: str = "") -> str:
    """The icon name for a tray state: the symbolic one, or its `-panel-light`/`-panel-dark` tinted variant.

    The variant drops the `-symbolic` suffix on purpose: it is a fully coloured drawing, so Plasma (and KDE's icon
    loader) must not try to recolour it again.
    """
    base = TRAY_ICONS.get(state, TRAY_ICONS["idle"])
    if scheme not in TRAY_PANEL_COLOURS:
        return base
    stem = base[:-len("-symbolic")] if base.endswith("-symbolic") else base
    return f"{stem}-panel-{scheme}"


def icon_path(name: str, icons_dir: str | None = None) -> str | None:
    if not icons_dir:
        return None
    path = os.path.join(icons_dir, f"{name}.svg")
    return path if os.path.isfile(path) else None


def resolve_icons_dir(app_file: str | None = None) -> str | None:
    for directory in _candidate_dirs(app_file):
        icons = os.path.join(directory, "icons")
        if icon_path(TRAY_ICONS["idle"], icons):
            return icons
    return None


def tray_icon(state: str, icons_dir: str | None = None, scheme: str = "") -> dict:
    """The icon name for a tray state, plus a stock fallback when the SVG is missing.

    `scheme` ("light"/"dark") prefers the pre-tinted panel variant (see `TRAY_PANEL_COLOURS`); a variant that was
    not installed falls back to the symbolic file, which still shows on a panel that does recolour it.
    """
    name = tray_icon_name(state, scheme)
    path = icon_path(name, icons_dir)
    if path:
        return {"kind": "file", "name": name, "path": path}
    if name != TRAY_ICONS.get(state, TRAY_ICONS["idle"]):
        return tray_icon(state, icons_dir, "")      # an install from before the panel variants
    return {"kind": "stock", "name": STOCK_TRAY_ICON, "missing": name}


# --------------------------------------------------------------------------- time formatting
def mmss(seconds: float) -> str:
    total = max(0, int(seconds))
    return f"{total // 60:02d}:{total % 60:02d}"


def human_duration(seconds: float) -> str:
    value = max(0.0, float(seconds))
    if value < 10:
        return f"{value:.1f} s"
    if value < 60:
        return f"{int(round(value))} s"
    minutes, secs = divmod(int(round(value)), 60)
    return f"{minutes}:{secs:02d}"


def pill_position(workarea, width: int = 300, height: int = 56, gap: int = 72) -> tuple[int, int]:
    """Bottom-centre of a monitor work area, `gap` px above its bottom edge."""
    x, y, wa_width, wa_height = workarea
    return int(x + (wa_width - width) // 2), int(y + wa_height - height - gap)


def relative_luminance(rgb) -> float:
    """WCAG relative luminance of an RGB(A) triple, so two colours can be compared like the eye."""
    def channel(value):
        value = max(0.0, min(1.0, float(value)))
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

    red, green, blue = (channel(value) for value in rgb[:3])
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast_ratio(first, second) -> float:
    """WCAG contrast between two RGB(A) colours (1.0 = the same colour, 21.0 = black on white)."""
    lighter, darker = sorted((relative_luminance(first), relative_luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def bubble_palette(background, foreground):
    """The disc and glyph colours (RGBA) for the idle mic bubble.

    A `Gtk.EventBox` has no background of its own, so the theme reports full transparency for it.
    Forcing that colour to alpha 1 painted a black disc, and on a light theme the glyph is dark too,
    so the mic was nearly invisible. So: paint the theme's own surface when it has one, and a fixed
    dark disc with a light glyph when it has none (or when its own pair would not be readable).
    """
    themed = (len(background) >= 4 and background[3] >= BUBBLE_SURFACE_MIN_ALPHA
              and len(foreground) >= 3
              and contrast_ratio(background, foreground) >= BUBBLE_MIN_CONTRAST)
    if themed:
        return ((background[0], background[1], background[2], 1.0),
                (foreground[0], foreground[1], foreground[2], 0.92))
    return ((*BUBBLE_FALLBACK_DISC, 1.0), (*BUBBLE_FALLBACK_GLYPH, 0.95))


# --------------------------------------------------------------------------- P5 S10 calls
# The Linux half of "Record this call?" (docs/plans/P5-MEETINGS-PLAN.md §2, §3; the Mac's Meeting.swift, CallParts.swift,
# CallRecorder.swift). Pure parts (the machine, the allowlist, the store) are driven by dictate/testdata/meeting.json.
@dataclasses.dataclass(frozen=True)
class MeetingApp:
    id: str                      # the key written in MEETING_APPS (the Mac's ids)
    name: str
    binaries: tuple              # application.process.binary / application.name, case-folded match
    platform: str | None         # the contract's `platform`; None for a browser (the app cannot tell)
    is_browser: bool = False


# Mac order and ids; no FaceTime / WhatsApp / Safari / Arc on Linux.
MEETING_APPS = (
    MeetingApp("zoom", "Zoom", ("zoom", "zoom.real"), "zoom"),
    MeetingApp("teams", "Teams", ("teams-for-linux", "teams"), "teams"),
    MeetingApp("webex", "Webex", ("webex", "ciscocollabhost"), "webex"),
    MeetingApp("slack", "Slack", ("slack",), "other"),
    MeetingApp("discord", "Discord", ("discord",), "other"),
    MeetingApp("chrome", "Chrome", ("chrome", "chromium", "chromium-browser", "google-chrome"), None, True),
    MeetingApp("edge", "Edge", ("msedge",), None, True),
    MeetingApp("firefox", "Firefox", ("firefox", "firefox-bin", "firefox-esr"), None, True),
    MeetingApp("brave", "Brave", ("brave", "brave-browser"), None, True),
    MeetingApp("vivaldi", "Vivaldi", ("vivaldi", "vivaldi-bin", "vivaldi-stable"), None, True),   # owner, 8 Dec
    MeetingApp("opera", "Opera", ("opera",), None, True),
)
MEETING_APP_IDS = tuple(app.id for app in MEETING_APPS)


def meeting_app_for(binary, name="") -> "MeetingApp | None":
    """The allowlisted app for a stream's binary, else its application.name (Electron reports "electron")."""
    for wanted in (str(binary or "").casefold(), str(name or "").casefold()):
        for app in MEETING_APPS:
            if wanted and wanted in app.binaries:
                return app
    return None


def meeting_app(app_id) -> "MeetingApp | None":
    return next((app for app in MEETING_APPS if app.id == app_id), None)


def _serial(props) -> str:
    return str(props.get("object.serial") or "").strip()


def parse_audio_users(source_outputs, sink_inputs) -> list[dict]:
    """`pactl -f json list source-outputs` / `sink-inputs` -> one user per allowlisted app:
    {binary, name, pid, input (an uncorked source-output), output (an uncorked sink-input), serials (its sink-inputs)}.
    Streams of apps that are not on the list are dropped here: nothing else is ever looked at."""
    users: dict[str, dict] = {}
    for kind, streams in (("input", source_outputs), ("output", sink_inputs)):
        for stream in streams if isinstance(streams, list) else []:
            props = stream.get("properties") if isinstance(stream, dict) else None
            if not isinstance(props, dict) or stream.get("corked"):
                continue
            binary, name = props.get("application.process.binary"), props.get("application.name")
            app = meeting_app_for(binary, name)
            if app is None:
                continue
            try:
                pid = int(props.get("application.process.id") or 0)
            except (TypeError, ValueError):
                pid = 0
            user = users.setdefault(app.id, {"binary": str(binary or ""), "name": str(name or ""), "pid": pid,
                                             "input": False, "output": False, "serials": []})
            user[kind] = True
            if kind == "output" and _serial(props):
                user["serials"].append(_serial(props))
    return list(users.values())


def _pactl(*args, timeout: float = 2.0) -> str | None:
    try:
        done = subprocess.run(["pactl", *args], capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def list_audio_users() -> list[dict] | None:
    """The allowlisted apps using the mic / speakers right now; None = no pactl (pipewire-pulse) or it did not answer."""
    parsed = []
    for what in ("source-outputs", "sink-inputs"):
        raw = _pactl("-f", "json", "list", what)
        try:
            parsed.append(json.loads(raw) if raw is not None else None)
        except ValueError:
            parsed.append(None)
    if parsed[0] is None or parsed[1] is None:
        return None
    return parse_audio_users(*parsed)


def default_sink() -> str:
    return (_pactl("get-default-sink") or "").strip()


class CallMachine:
    """Line-by-line port of dictate/mac Meeting.swift CallMachine. Pure: no clock, no audio, no network.
    `step(ev, now, **data)` takes tick | mic(users) | dictating(value) | answer(answer) | consentNeeded | consentOK |
    manual | levels(you, others) | stop | keep | retry | dismiss | uploaded(url) | failed(reason) | event(event)
    and returns the effects as strings: showPrompt:<id|manual> hidePrompt startRecording:<id|all> stopRecording
    upload:<call id> disableApp:<id>."""

    DEBOUNCE, PROMPT_TIMEOUT, SESSION_GAP, ENDED_ASK, AUTO_STOP = 8.0, 30.0, 60.0, 30.0, 120.0
    SILENT_AFTER, QUIET_AFTER, DONE_SHOWN = 20.0, 10.0, 8.0
    SILENT_DB, QUIET_DB = -120.0, -50.0

    def __init__(self):
        self.state = "idle"       # idle prompt notice recording callEnded uploading done failed
        self.event = None
        self.detect = True
        self.enabled = set(MEETING_APP_IDS)
        self.app = None           # prompt / notice / recording
        self.title = None
        self.call_id = ""
        self.started_at = 0.0
        self.warning = None       # recording: "othersSilent" | "micQuiet" | None
        self.ended_since = 0.0
        self.job_url = ""
        self.reason = ""
        self._sessions: dict[str, dict] = {}
        self._current: dict[str, dict] = {}
        self._consent_ok = False  # safe default: nothing records before "I understand"
        self._dictating = False
        self._state_at = 0.0
        self._last_app_mic = 0.0
        self._end_suppressed = False
        self._saw_others = False
        self._quiet_since = None

    def step(self, ev: str, now: float, **data) -> list[str]:
        fx: list[str] = []
        if ev == "mic":
            self._absorb(data.get("users") or [], now)
        elif ev == "dictating":
            self._dictating = bool(data.get("value"))
            if self._dictating and self.state == "prompt":
                if self.app is not None and self.app.id in self._sessions:
                    self._sessions[self.app.id]["prompted"] = False
                self._close(fx)
        elif ev == "consentNeeded":
            self._consent_ok = False
        elif ev == "consentOK":
            self._consent_ok = True
            if self.state == "notice":
                self._begin(now, fx)
        elif ev == "answer":
            self._answer(data.get("answer"), now, fx)
        elif ev == "manual":
            self._manual(now, fx)
        elif ev == "levels":
            you, others = data.get("you", -math.inf), data.get("others", -math.inf)
            if others > self.SILENT_DB:
                self._saw_others = True
            self._quiet_since = (self._quiet_since if self._quiet_since is not None else now) \
                if you < self.QUIET_DB < others else None
        elif ev == "stop":
            if self.state in ("recording", "callEnded"):
                self._finish(fx)
        elif ev == "keep":
            if self.state == "callEnded":
                self.state, self._last_app_mic, self._end_suppressed = "recording", now, True
        elif ev == "retry":
            if self.state == "failed":
                self.state = "uploading"
                fx.append(f"upload:{self.call_id}")
        elif ev == "dismiss":
            if self.state in ("done", "failed"):
                self.state, self.event = "idle", None
        elif ev == "uploaded":
            if self.state == "uploading":
                self.state, self.job_url, self._state_at = "done", str(data.get("url") or ""), now
        elif ev == "failed":
            if self.state == "uploading":
                self.state, self.reason = "failed", str(data.get("reason") or "")
        elif ev == "event":
            self._enrich(data.get("event"))
        if ev in ("tick", "mic", "levels"):
            self._evaluate(now, fx)
        return fx

    def _absorb(self, users, now) -> None:
        self._current = {}
        for user in users:
            if not user.get("input"):
                continue
            app = meeting_app_for(user.get("binary"), user.get("name"))
            if app is not None:
                self._current[app.id] = user
        for app_id, session in self._sessions.items():
            if app_id not in self._current:
                session["since"] = None
        for app_id in self._current:
            session = self._sessions.setdefault(app_id, {"since": None, "last_seen": -math.inf, "prompted": False})
            if session["since"] is None:
                if now - session["last_seen"] >= self.SESSION_GAP:
                    session["prompted"] = False          # a new mic session
                session["since"] = now
            session["last_seen"] = now

    def _evaluate(self, now, fx) -> None:
        state = self.state
        if state in ("idle", "done", "failed"):
            if state == "done" and now - self._state_at >= self.DONE_SHOWN:
                self.state, self.event = "idle", None
            # shortcut: a prompt replaces a lingering done/failed pill (the failed call stays on disk), fine until the pill queues.
            app = self._ready_app(now) if self.detect and not self._dictating else None
            if app is None:
                return
            self._sessions[app.id]["prompted"] = True    # one prompt per mic session
            self.event, self.app, self.title = None, app, None
            self.state, self._state_at = "prompt", now
            fx.append(f"showPrompt:{app.id}")
        elif state == "prompt":
            if now - self._state_at >= self.PROMPT_TIMEOUT:
                self._close(fx)
        elif state == "recording":
            app_on = self.app is None or self.app.id in self._current
            if app_on:
                self._last_app_mic, self._end_suppressed = now, False
            elif not self._end_suppressed and now - self._last_app_mic >= self.ENDED_ASK:
                self.state, self.ended_since = "callEnded", now
                return
            output = True if self.app is None else bool(self._current.get(self.app.id, {}).get("output"))
            warning = None
            if not self._saw_others and output and now - self.started_at >= self.SILENT_AFTER:
                warning = "othersSilent"
            elif self._quiet_since is not None and now - self._quiet_since >= self.QUIET_AFTER:
                warning = "micQuiet"
            self.warning = warning
        elif state == "callEnded":
            if self.app is None or self.app.id in self._current:
                self.state, self._last_app_mic = "recording", now
            elif now - self.ended_since >= self.AUTO_STOP:
                self._finish(fx)

    def _ready_app(self, now):
        for app in MEETING_APPS:
            session = self._sessions.get(app.id)
            if app.id in self.enabled and session and session["since"] is not None \
                    and not session["prompted"] and now - session["since"] >= self.DEBOUNCE:
                return app
        return None

    def _answer(self, answer, now, fx) -> None:
        if self.state not in ("prompt", "notice"):
            return
        if answer == "record":
            if self.state != "prompt":
                return
            if self._consent_ok:
                self._begin(now, fx)
            else:
                self.state = "notice"
        # shortcut: "Not now" and "Not this call" both mute the app until it releases the mic 60 s; split if the designer wants "Not now" to end at any release.
        elif answer in ("notNow", "notThisCall"):
            self._close(fx)
        elif answer == "never":
            if self.app is not None:
                self.enabled.discard(self.app.id)
                fx.append(f"disableApp:{self.app.id}")
            self._close(fx)

    def _manual(self, now, fx) -> None:
        if self.state == "prompt":
            self._answer("record", now, fx)
        elif self.state in ("idle", "done", "failed"):
            self.event, self.app, self.title = None, None, None
            if self._consent_ok:
                self._begin(now, fx)
            else:
                self.state, self._state_at = "notice", now
                fx.append("showPrompt:manual")

    def _begin(self, now, fx) -> None:
        self.call_id, self.started_at, self.warning = f"c{int(now)}", now, None
        self._last_app_mic, self._end_suppressed, self._saw_others, self._quiet_since = now, False, False, None
        self.state, self._state_at = "recording", now
        fx += ["hidePrompt", f"startRecording:{self.app.id if self.app else 'all'}"]

    def _close(self, fx) -> None:
        self.state = "idle"
        fx.append("hidePrompt")

    def _finish(self, fx) -> None:
        self.state = "uploading"
        fx += ["stopRecording", f"upload:{self.call_id}"]

    def _enrich(self, event) -> None:
        self.event = event
        title = event.get("title") if isinstance(event, dict) else None
        if title and self.state in ("prompt", "notice", "recording", "callEnded"):
            self.title = title


# -- a call on disk: calls/<id>/you.wav, others-<offset_ms>.wav, call.json (dir 0700, files 0600) -----------------
CALL_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def calls_dir() -> str:
    return os.path.join(state_dir(), "calls")


def valid_call_id(call_id) -> bool:
    return isinstance(call_id, str) and bool(CALL_ID_RE.match(call_id))


def call_path(root: str, call_id: str) -> str:
    """The folder of a call, never outside `root` (a bad id raises ValueError)."""
    if not valid_call_id(call_id):
        raise ValueError("not a call id")
    return os.path.join(root, call_id)


def read_call_meta(folder: str) -> dict | None:
    try:
        with open(os.path.join(folder, "call.json"), encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_call_meta(folder: str, meta: dict) -> None:
    _atomic_write(os.path.join(folder, "call.json"), json.dumps(meta, indent=2, sort_keys=True) + "\n")


def update_call_meta(folder: str, **fields) -> bool:
    """Read-modify-write call.json (main loop only, so no lock). Raises OSError on a full disk."""
    meta = read_call_meta(folder)
    if meta is None:
        return False
    meta.update(fields)
    write_call_meta(folder, meta)
    return True


def add_call_mark(folder: str, t: float) -> bool:
    meta = read_call_meta(folder)
    if meta is None:
        return False
    write_call_meta(folder, {**meta, "marks": [*(meta.get("marks") or []), {"t": round(float(t), 1), "note": ""}]})
    return True


def repair_wav_header(path: str) -> bool:
    """pw-record killed mid-call leaves a streaming header (sizes 0 or max): rewrite both sizes from the file size."""
    try:
        with open(path, "r+b") as handle:
            offset = wav_data_offset(handle.read(4096))
            if offset is None:
                return False
            size = os.fstat(handle.fileno()).st_size
            data = max(0, size - offset) // 2 * 2
            handle.seek(4)
            handle.write((offset - 8 + data).to_bytes(4, "little"))
            handle.seek(offset - 4)
            handle.write(data.to_bytes(4, "little"))
    except OSError:
        return False
    return True


def call_wavs(folder: str) -> tuple[str | None, list[tuple[int, str]]]:
    """(you.wav or None, [(offset_ms, path)] of the others-<ms>.wav files in time order)."""
    you = os.path.join(folder, "you.wav")
    others = []
    for name in os.listdir(folder):
        found = re.fullmatch(r"others-(\d+)\.wav", name)
        if found:
            others.append((int(found.group(1)), os.path.join(folder, name)))
    return (you if os.path.exists(you) else None), sorted(others)


def pending_calls(root: str | None = None) -> list[dict]:
    """Calls left on disk (the upload failed, or the app quit mid-call): [{id, title, app, started_at, size}], oldest first."""
    root = root or calls_dir()
    rows = []
    try:
        names = sorted(os.listdir(root))
    except OSError:
        return rows
    for name in names:
        folder = os.path.join(root, name)
        if not valid_call_id(name) or not os.path.isdir(folder):
            continue
        you, others = call_wavs(folder)
        size = sum(os.path.getsize(path) for path in ([you] if you else []) + [p for _, p in others])
        if you is None or size <= 44:
            continue
        meta = read_call_meta(folder) or {}
        event = meta.get("event") if isinstance(meta.get("event"), dict) else {}
        rows.append({"id": name, "title": event.get("title"), "app": meta.get("app"),
                     "started_at": meta.get("started_at") or "", "size": size})
    return sorted(rows, key=lambda row: (row["started_at"], row["id"]))


def delete_call(root: str, call_id: str) -> bool:
    try:
        folder = call_path(root, call_id)
    except ValueError:
        return False
    if os.path.islink(folder) or not os.path.isdir(folder):
        return False
    shutil.rmtree(folder, ignore_errors=True)
    return True


def _dbfs(rms: float) -> float | None:
    return 20 * math.log10(rms) if rms > 0 else None


class CallRecording:
    """You = the mic (`MIC_DEVICE`); Others = the meeting app's output stream (`--target <object.serial>`, tap=app and
    exactly one stream) or the default sink's monitor. Two pw-record processes, 16 kHz mono s16 WAV each. Start it on
    the main thread (setpriv --pdeathsig fires when the starting thread ends)."""

    def __init__(self, call_id: str, *, root: str | None = None, app=None, tap: str = "app", mic: str = "",
                 serials=(), logger=log):
        self.call_id, self.app, self.tap, self.mic, self.logger = call_id, app, tap, mic, logger
        self.folder = call_path(root or calls_dir(), call_id)
        self._serials = list(serials)
        self._serial = ""
        self._you: Recorder | None = None
        self._others: Recorder | None = None
        self._others_path = ""
        self._t0 = 0.0

    def start(self) -> None:
        private_dir(os.path.dirname(self.folder))
        private_dir(self.folder)
        started = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
        write_call_meta(self.folder, {"call_id": self.call_id, "started_at": started, "app": self.app.id if self.app else None,
                                      "tap": self.tap, "event": None, "marks": []})
        self._t0 = time.monotonic()
        if not shutil.which("setpriv"):
            self.logger("call: setpriv is missing; a crash could leave pw-record running")
        self._you = Recorder(os.path.join(self.folder, "you.wav"), self.logger, self.mic or None, guard=True)
        self._you.start()
        try:
            self._start_others()
        except (MissingTool, RecorderError):
            self._you.stop()
            raise

    def _start_others(self) -> None:
        by_app = self.tap == "app" and self.app is not None and len(self._serials) == 1
        if self.tap == "app" and self.app is not None and not by_app:
            self.logger(f"others: whole-output fallback ({len(self._serials)} streams)")
        extra, target = (("-P", "node.dont-reconnect=true"), self._serials[0]) if by_app \
            else (("-P", "stream.capture.sink=true"), default_sink())
        if not target:
            raise RecorderError("no audio output to record the other side from (pactl get-default-sink)")
        path = os.path.join(self.folder, f"others-{int((time.monotonic() - self._t0) * 1000)}.wav")
        others = Recorder(path, self.logger, target, extra, guard=True)
        others.start()
        self._others, self._others_path, self._serial = others, path, self._serials[0] if by_app else ""

    def retarget(self, serials) -> None:
        """The app's stream changed (a browser opened a new one): follow it into a new others-<ms>.wav."""
        self._serials = list(serials)
        if self.tap != "app" or self.app is None or len(self._serials) != 1 or self._serials[0] == self._serial \
                or self._others is None:
            return
        self._others.stop()
        try:
            self._start_others()
        except (MissingTool, RecorderError) as exc:
            self.logger(f"call: could not follow the app's new audio stream: {exc}")

    def elapsed(self) -> float:
        return max(0.0, time.monotonic() - self._t0) if self._t0 else 0.0

    def add_mark(self) -> bool:
        return add_call_mark(self.folder, self.elapsed())

    def levels(self) -> tuple[float | None, float | None]:
        """(You, Others) in dBFS from the tail of each file; None = digital silence."""
        you = _dbfs(wav_meter(self._you.wav_path)[1]) if self._you else None
        others = _dbfs(wav_meter(self._others_path)[1]) if self._others_path else None
        return you, others

    @property
    def running(self) -> bool:
        return bool(self._you and self._you.running)

    def stop(self) -> None:
        for recorder in (self._you, self._others):
            if recorder is not None:
                recorder.stop()
        self._you = self._others = None
        if not os.path.isdir(self.folder):
            return
        for name in os.listdir(self.folder):
            path = os.path.join(self.folder, name)
            if name.endswith(".wav"):
                repair_wav_header(path)
            elif name.endswith(".out"):
                with contextlib.suppress(OSError):
                    os.unlink(path)


# -- upload --------------------------------------------------------------------------------------------------------
def meeting_json(app, event) -> str:
    """The `meeting` form field: {title?, platform?, detected_app?, event?}, keys sorted, nothing null."""
    body = {"title": event.get("title") if isinstance(event, dict) else None,
            "platform": app.platform if app else None, "detected_app": app.id if app else None, "event": event}
    return json.dumps({k: v for k, v in body.items() if v is not None}, sort_keys=True)


def _pcm_span(path: str) -> tuple[int, int]:
    """(offset, length) of a WAV's samples, length rounded down to whole samples; (0, 0) when it has no header."""
    with open(path, "rb") as handle:
        offset = wav_data_offset(handle.read(4096))
        size = os.fstat(handle.fileno()).st_size
    return (0, 0) if offset is None else (offset, max(0, size - offset) // 2 * 2)


def _copy_span(out, path: str, offset: int, length: int) -> None:
    with open(path, "rb") as source:
        source.seek(offset)
        while length > 0:
            chunk = source.read(min(length, 1 << 20))
            if not chunk:
                raise OSError(f"{os.path.basename(path)} is shorter than its header says")
            out.write(chunk)
            length -= len(chunk)


def _zeros(out, count: int) -> None:
    while count > 0:
        out.write(bytes(min(count, 1 << 20)))
        count -= 1 << 20


def mono_wav_header(pcm_bytes: int) -> bytes:
    return (b"RIFF" + (36 + pcm_bytes).to_bytes(4, "little") + b"WAVEfmt " + (16).to_bytes(4, "little")
            + (1).to_bytes(2, "little") + (1).to_bytes(2, "little") + (16000).to_bytes(4, "little")
            + (32000).to_bytes(4, "little") + (2).to_bytes(2, "little") + (16).to_bytes(2, "little")
            + b"data" + pcm_bytes.to_bytes(4, "little"))


def assemble_others(parts, pad_to_bytes: int, out_path: str) -> None:
    """One mono WAV from the others-<ms>.wav files laid at their offsets, silence in the gaps and at the end up to
    `pad_to_bytes` (so a call with no Others file still has both channels). Streamed in 1 MB chunks."""
    plan, total = [], 0
    for offset_ms, path in parts:
        start, length = _pcm_span(path)
        gap = max(0, offset_ms * 32 - total)         # 16 samples/ms * 2 bytes; an overlap just follows on
        plan.append((gap, path, start, length))
        total += gap + length
    pad = max(0, pad_to_bytes - total)
    with open(out_path, "wb") as out:
        out.write(mono_wav_header(total + pad))
        for gap, path, start, length in plan:
            _zeros(out, gap)
            _copy_span(out, path, start, length)
        _zeros(out, pad)


@dataclasses.dataclass
class CallUpload:
    ok: bool
    job_id: str = ""
    job_url: str = ""            # a console path: /#/job/<id>
    reason: str = ""


def upload_call(config: Config, root: str, call_id: str, logger=log) -> CallUpload:
    """POST a call folder to /api/jobs (source=meeting, channels=2, file = You, file_others = Others), streamed from a
    file. The folder is deleted only after a 201 with a job id; any other answer keeps it for a retry."""
    try:
        folder = call_path(root, call_id)
    except ValueError:
        return CallUpload(False, reason="that is not a call id")
    meta = read_call_meta(folder)
    if meta is None:
        return CallUpload(False, reason="call.json is missing")
    you, others = call_wavs(folder)
    if you is None:
        return CallUpload(False, reason="nothing was recorded")
    for path in [you] + [p for _, p in others]:
        repair_wav_header(path)
    you_pcm = _pcm_span(you)[1]
    if you_pcm <= 0:
        return CallUpload(False, reason="nothing was recorded")
    merged, body = os.path.join(folder, "others.wav"), os.path.join(folder, "upload.body")
    try:
        assemble_others(others, you_pcm, merged)
        fields = [("model", config.model), ("source", "meeting"), ("channels", "2"),
                  ("recorded_at", str(meta.get("started_at") or "")),
                  ("marks", json.dumps(meta.get("marks") or [], sort_keys=True)),
                  ("meeting", meeting_json(meeting_app(meta.get("app")), meta.get("event")))]
        if config.language and config.language != "auto":
            fields.append(("language", config.language))
        boundary = "----whisperdictate" + uuid.uuid4().hex
        fd = os.open(body, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as out:
            for name, value in fields:
                out.write(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
            for field, path in (("file", you), ("file_others", merged)):
                out.write((f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; '
                           f'filename="{os.path.basename(path)}"\r\nContent-Type: audio/wav\r\n\r\n').encode())
                with open(path, "rb") as source:
                    shutil.copyfileobj(source, out, 1 << 20)
                out.write(b"\r\n")
            out.write(f"--{boundary}--\r\n".encode())
        with open(body, "rb") as stream:
            answer = app_call(config, "POST", "/api/jobs", data=stream, timeout=600,
                              content_type=f"multipart/form-data; boundary={boundary}",
                              headers={"Content-Length": str(os.path.getsize(body))})
    except OSError as exc:
        return CallUpload(False, reason=f"the recording could not be read: {exc.strerror or exc}")
    finally:
        for path in (merged, body):
            with contextlib.suppress(OSError):
                os.unlink(path)
    data = answer.json()
    job_id = str(data.get("id") or "") if isinstance(data, dict) else ""
    if answer.status == 201 and job_id:
        delete_call(root, call_id)                   # only after the app answered 201
        return CallUpload(True, job_id, f"/#/job/{job_id}")
    if answer.status == 0:
        reason = "the app took too long to answer" if answer.error == "timeout" else f"cannot reach the app at {config.app_url}"
    elif answer.status == 401:
        reason = _unauthorized_message()
    else:
        reason = answer_detail(data) or f"the app answered HTTP {answer.status}"
    logger(f"call: upload of {call_id} failed ({answer.status or answer.error})")
    return CallUpload(False, reason=reason)


def consent_state(config: Config) -> bool | None:
    """`GET /api/consent`: acknowledged? None = unknown (no answer, a key, an older app)."""
    answer = app_call(config, "GET", "/api/consent")
    data = answer.json()
    if answer.status != 200 or not isinstance(data, dict):
        return None
    return isinstance(data.get("acknowledged_at"), str)


def acknowledge_consent(config: Config) -> bool:
    return 200 <= app_call(config, "POST", "/api/consent", json_body={"acknowledged": True, "client": "linux"}).status < 300


def calendar_now(config: Config) -> dict | None:
    """`GET /api/calendar/now?margin_min=5`: the first event as the upload's `meeting.event`; None = none or no answer."""
    answer = app_call(config, "GET", "/api/calendar/now?margin_min=5")
    data = answer.json()
    items = data.get("items") if isinstance(data, dict) else None
    if answer.status != 200 or not isinstance(items, list) or not items or not isinstance(items[0], dict):
        return None
    item, people = items[0], []
    for person in item.get("attendees") or []:
        if isinstance(person, dict):
            name = person.get("name") or person.get("email")
            if name:
                people.append({k: v for k, v in (("name", name), ("email", person.get("email"))) if v})
    event = {"ical_uid": item.get("uid"), "starts_at": item.get("starts_at"), "ends_at": item.get("ends_at"),
             "title": item.get("title"), "attendees": people}
    return {k: v for k, v in event.items() if v not in (None, [])}


# --------------------------------------------------------------------------- test support
class FakeApp:
    """A tiny stand-in for the FastAPI app, for `--self-test` and the unit tests.

    It serves `/api/vocabulary`, the two transcription endpoints and `/v1/text/translate`, records
    every request, and can be switched between 200 / 401 / 503 / empty / no-text / 409 / 502 without
    touching a real app, a text model or a provider key.
    """

    def __init__(self, *, text: str = "hello from dictation", code: int = 200,
                 payload: dict | None = None, vocabulary: dict | None = None,
                 vocab_code: int = 200, translated: str | None = None,
                 translate_code: int = 200, translate_payload: dict | None = None,
                 translate_drop: bool = False, translate_skipped: bool = False,
                 cleanup_code: int = 200, cleanup_payload: dict | None = None,
                 cleanup_delay: float = 0.0, jobs_code: int = 201, consent_at: str | None = None,
                 calendar_items: list | None = None):
        self.jobs_code = jobs_code                # P5 S10: POST /api/jobs answers this (201 = {"id": "job-example-1"})
        self.consent_at = consent_at              # GET/POST /api/consent
        self.calendar_items = calendar_items or []   # GET /api/calendar/now
        self.translate_skipped = translate_skipped
        self.cleanup_code = cleanup_code          # GS-6: /v1/text/cleanup (no model is ever called)
        self.cleanup_payload = cleanup_payload
        self.cleanup_delay = cleanup_delay
        self.text = text
        self.code = code
        self.payload = payload
        self.vocab_code = vocab_code
        self.translated = translated
        self.translate_code = translate_code
        self.translate_payload = translate_payload
        self.translate_drop = translate_drop
        self.vocabulary = vocabulary if vocabulary is not None else {
            "on": True, "budget": 550,
            "terms": [{"term": "Zubeida", "enabled": True}, {"term": "hidden", "enabled": False}],
        }
        self.requests: list[dict] = []
        self._server = None
        self._thread = None
        self.url = ""

    def start(self) -> str:
        import http.server
        outer = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_args):     # keep the test output clean
                pass

            def _record(self, body: bytes = b"") -> None:
                outer.requests.append({
                    "method": self.command,
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": body,
                })

            def _reply(self, code: int, payload: dict | str) -> None:
                raw = (json.dumps(payload) if not isinstance(payload, str) else payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):                  # noqa: N802
                self._record()
                if self.path == "/api/vocabulary":
                    self._reply(outer.vocab_code, outer.vocabulary)
                elif self.path == "/api/consent":
                    self._reply(200, {"acknowledged_at": outer.consent_at, "version": 1})
                elif self.path.startswith("/api/calendar/now"):
                    self._reply(200, {"items": outer.calendar_items})
                elif self.path == "/api/health":
                    self._reply(200, {"status": "healthy",
                                      "worker": {"online": True, "model": "large-v3-turbo",
                                                 "loaded_model": "large-v3-turbo"}})
                else:
                    self._reply(404, {"error": "not found"})

            def do_POST(self):                 # noqa: N802
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                self._record(body)
                if self.path == "/api/jobs":
                    self._reply(outer.jobs_code, {"id": "job-example-1"} if outer.jobs_code == 201
                                else {"error": "refused", "detail": "the app said no"})
                    return
                if self.path == "/api/consent":
                    outer.consent_at = outer.consent_at or "2026-01-01T00:00:00Z"
                    self._reply(200, {"acknowledged_at": outer.consent_at, "version": 1})
                    return
                if self.path.endswith("/text/cleanup"):
                    if outer.cleanup_delay:
                        time.sleep(outer.cleanup_delay)
                    try:
                        data = json.loads(body.decode("utf-8", "replace"))
                    except (ValueError, UnicodeDecodeError):
                        data = {}
                    payload = outer.cleanup_payload
                    if payload is None:
                        payload = {"text": f"[cleaned] {data.get('text', '')}", "cleaned": True,
                                   "style": data.get("style"), "model": "fake-text-2b"}
                    with contextlib.suppress(OSError):
                        self._reply(outer.cleanup_code, payload)
                    return
                if self.path.endswith("/text/translate"):
                    if outer.translate_drop:
                        self.close_connection = True
                        return
                    if outer.translate_code != 200:
                        self._reply(outer.translate_code,
                                    outer.translate_payload or {"error": "translation failed"})
                        return
                    try:
                        data = json.loads(body.decode("utf-8", "replace"))
                    except (ValueError, UnicodeDecodeError):
                        data = {}
                    source_text = data.get("text") if isinstance(data, dict) else ""
                    translated = outer.translated
                    if translated is None:
                        translated = f"[translated] {source_text}"
                    if outer.translate_skipped:
                        translated = source_text
                    self._reply(200, {"text": translated, "target": data.get("target"),
                                      "source": data.get("source"), "model": "fake",
                                      "engine": "local", "skipped": outer.translate_skipped})
                    return
                if outer.code != 200:
                    self._reply(outer.code, outer.payload or {"error": {"message": "fake failure"}})
                    return
                if outer.payload is not None:
                    self._reply(200, outer.payload)
                    return
                self._reply(200, {"text": outer.text})

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        port = self._server.server_address[1]
        self.url = f"http://127.0.0.1:{port}"
        return self.url

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def __enter__(self) -> "FakeApp":
        self.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.stop()

    @property
    def last_request(self) -> dict | None:
        return self.requests[-1] if self.requests else None


def closed_port_url() -> str:
    """A URL nothing listens on, for the 'can't reach the app' tests."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    return f"http://127.0.0.1:{port}"


# --------------------------------------------------------------------------- sandbox + self-test
_STUB_PW_RECORD = """#!/usr/bin/env python3
import signal, struct, sys, time
out = [a for a in sys.argv[1:] if not a.startswith("-")][-1]
rate, channels, width = 16000, 1, 2
frames = bytearray()
for i in range(rate // 5):                      # 0.2 s of an alternating tone
    frames += struct.pack("<h", 8000 if i % 2 else -8000)
header = (b"RIFF" + struct.pack("<I", 36 + len(frames)) + b"WAVEfmt " +
          struct.pack("<IHHIIHH", 16, 1, channels, rate, rate * channels * width,
                      channels * width, width * 8) + b"data" + struct.pack("<I", len(frames)))
with open(out, "wb") as f:
    f.write(header + frames)
    f.flush()
signal.signal(signal.SIGINT, lambda *_: sys.exit(0))
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
while True:
    time.sleep(0.05)
"""

_STUB_WTYPE = """#!/bin/sh
D="$(dirname "$0")/.."
cat >> "$D/typed.txt"
"""

_STUB_NOTIFY = """#!/bin/sh
D="$(dirname "$0")/.."
printf '%s\\n' "$*" >> "$D/notify.txt"
"""

_STUB_SHORT_RECORD = """#!/usr/bin/env python3
import signal, sys, time
out = [a for a in sys.argv[1:] if not a.startswith("-")][-1]
with open(out, "wb") as f:
    f.write(b"RIFF" + b"WAVE" * 20)
signal.signal(signal.SIGINT, lambda *_: sys.exit(0))
while True:
    time.sleep(0.05)
"""

_ENV_KEYS = ("HOME", "XDG_RUNTIME_DIR", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_DATA_HOME",
             "WHISPER_DICTATE_HOME", "PATH", "DISPLAY", "WAYLAND_DISPLAY",
             "DBUS_SESSION_BUS_ADDRESS", "XDG_CURRENT_DESKTOP")


@dataclasses.dataclass
class Sandbox:
    root: str
    home: str
    run: str
    bin: str
    typed: str
    notify: str


@contextlib.contextmanager
def sandbox():
    """Temp HOME/XDG + fake binaries on PATH, so a self-test can never touch the owner's setup."""
    root = tempfile.mkdtemp(prefix="whisper-dictate-selftest.")
    old = {key: os.environ.get(key) for key in _ENV_KEYS}
    home = os.path.join(root, "home")
    run = os.path.join(root, "run")
    stubs = os.path.join(root, "bin")
    for path in (home, run, stubs):
        os.makedirs(path, exist_ok=True)
    os.chmod(run, 0o700)
    for name, content in (("pw-record", _STUB_PW_RECORD), ("wtype", _STUB_WTYPE),
                          ("notify-send", _STUB_NOTIFY)):
        path = os.path.join(stubs, name)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        os.chmod(path, 0o755)
    os.environ.update({
        "HOME": home,
        "XDG_RUNTIME_DIR": run,
        "XDG_CONFIG_HOME": os.path.join(root, "config"),
        "XDG_STATE_HOME": os.path.join(root, "state"),
        "XDG_DATA_HOME": os.path.join(root, "data"),
        "PATH": stubs + os.pathsep + (old.get("PATH") or ""),
    })
    os.environ.pop("WHISPER_DICTATE_HOME", None)
    # No display: a self-test must never type into (or open a window on) the owner's live session,
    # which is also what keeps a real xdotool from running when a test fakes a failing wtype.
    # The session bus goes too: `paste_portal` reaches the KDE RemoteDesktop portal over it, and a
    # unit test or `--self-test` must never be able to open a real consent dialog. Without a bus
    # address Gio cannot autolaunch one (`DISPLAY` is gone as well), so the portal is unreachable.
    for key in ("DISPLAY", "WAYLAND_DISPLAY", "DBUS_SESSION_BUS_ADDRESS", "XDG_CURRENT_DESKTOP"):
        os.environ.pop(key, None)
    box = Sandbox(root=root, home=home, run=run, bin=stubs,
                  typed=os.path.join(root, "typed.txt"), notify=os.path.join(root, "notify.txt"))
    open(box.typed, "w").close()
    open(box.notify, "w").close()
    try:
        yield box
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(root, ignore_errors=True)


def _write_config(app_url: str, *, password: str = "", model: str = "large-v3-turbo",
                  language: str = "auto", max_seconds: int = 300,
                  translate_target: str = DEFAULT_TRANSLATE_TARGET,
                  auto_stop_silence: bool = True, silence_sec: float = DEFAULT_SILENCE_SEC,
                  silence_rms: float = DEFAULT_SILENCE_RMS,
                  show_mic_bubble: bool = True) -> Config:
    config = Config(app_url=app_url, password=password, model=model, language=language,
                    max_seconds=max_seconds, translate_target=translate_target,
                    auto_stop_silence=auto_stop_silence, silence_sec=silence_sec,
                    silence_rms=silence_rms, show_mic_bubble=show_mic_bubble)
    config.save()
    return config


def selftest(app_file: str | None = None, stream=None) -> int:
    """`whisper-dictate --self-test`: the fake-driven sequence, no display, mic or real app."""
    out = stream or sys.stdout
    passed = 0
    failed = 0

    def check(label: str, condition: bool, detail: object = "") -> None:
        nonlocal passed, failed
        if condition:
            passed += 1
            print(f"PASS  {label}", file=out)
        else:
            failed += 1
            suffix = f" ({detail})" if detail != "" else ""
            print(f"FAIL  {label}{suffix}", file=out)

    def refuses(action) -> bool:
        """True when `action` is rejected the explicit way (a ValueError), never by silence."""
        try:
            action()
        except (ValueError, OSError):
            return True
        return False

    print(f"whisper-dictate self-test {VERSION}", file=out)

    # ---- config, shortcuts, layout, icons, socket (no recorder) ----------------
    with sandbox() as box:
        config = _write_config("http://127.0.0.1:8010", password="s3cret", model="cohere",
                               language="ar", max_seconds=60, translate_target="ar",
                               auto_stop_silence=False, silence_sec=1.5, silence_rms=0.02,
                               show_mic_bubble=False)
        path = config_path()
        mode = stat.S_IMODE(os.stat(path).st_mode)
        check("config is written 0600", mode == 0o600, oct(mode))
        loaded = Config.load()
        check("config round-trip (all ten keys)",
              (loaded.app_url, loaded.password, loaded.model, loaded.language, loaded.max_seconds,
               loaded.translate_target, loaded.auto_stop_silence, loaded.silence_sec,
               loaded.silence_rms, loaded.show_mic_bubble)
              == ("http://127.0.0.1:8010", "s3cret", "cohere", "ar", 60, "ar", False, 1.5, 0.02,
                  False))
        with open(path, encoding="utf-8") as handle:
            saved = handle.read()
        check("booleans are written as on/off", "AUTO_STOP_SILENCE=off" in saved)
        check("a config without the new keys keeps the defaults",
              Config(app_url="http://127.0.0.1:8010").validate().auto_stop_silence is True)
        check("parse_bool reads on/off/1/0 and falls back",
              parse_bool("on") and not parse_bool("off") and parse_bool("1")
              and not parse_bool("0") and parse_bool("nonsense")
              and not parse_bool("nonsense", False))
        leftovers = [name for name in os.listdir(os.path.dirname(path)) if name.endswith(".tmp")]
        check("atomic replace leaves no temp file", not leftovers, leftovers)
        with open(path, "a", encoding="utf-8") as f:
            f.write("# keep me\nSOMETHING_ELSE=1\n")
        loaded.save()
        with open(path, encoding="utf-8") as handle:
            raw = handle.read()
        check("unknown keys and comments are kept",
              "# keep me" in raw and "SOMETHING_ELSE=1" in raw)
        os.chmod(path, 0o644)
        try:
            Config.load()
            check("a group/world-readable config is refused", False)
        except ConfigError:
            check("a group/world-readable config is refused", True)
        config.save()

        check("chord Meta+Alt+D is valid", validate_chord("Meta+Alt+D"))
        check("chord Ctrl+Shift+Space is valid", validate_chord("Ctrl+Shift+Space"))
        check("solo F8 is valid", validate_chord("F8"))
        check("solo Print is valid", validate_chord("Print"))
        check("a bare letter is rejected", not validate_chord("D"))
        check("a bare digit is rejected", not validate_chord("1"))
        check("solo Space is rejected", not validate_chord("Space"))
        check("solo F25 is rejected", not validate_chord("F25"))
        check("modifiers without a key are rejected", not validate_chord("Meta+Alt"))
        check("an unknown modifier is rejected", not validate_chord("Hyper+D"))
        # #59 / L12: a lone key is a whole shortcut, `Fn` is refused with a reason, a modifier group is not one
        check("single key RightCtrl is a whole shortcut", parse_chord("RightCtrl") == ("RightCtrl",))
        check("a single key reads case-insensitively", parse_chord(" rightalt ") == ("RightAlt",))
        check("single keys are listed with their own words",
              [shortcut_display(name) for name in SINGLE_KEY_CHOICES] == ["Right Ctrl", "Right Alt"])
        check("Fn is refused on Linux with the firmware reason",
              not validate_chord("Fn") and "firmware" in (refusal_for_text("fn") or ""))
        check("a lone modifier group is still not a shortcut",
              not validate_chord("Ctrl") and not validate_chord("LeftMeta"))

        # auto-stop: nothing before speech, then the configured quiet stretch, once
        tracker = SilenceTracker(threshold=0.01, seconds=2.5)
        quiet = [tracker.update(now / 10.0, 0.0) for now in range(100)]
        check("auto-stop never fires before speech", not any(quiet))
        tracker.update(0.0, 0.2)                    # speech
        early = tracker.update(1.0, 0.0) and tracker.update(3.4, 0.0)
        check("auto-stop waits for the quiet stretch", not early)
        check("auto-stop fires after the quiet stretch", tracker.update(3.5, 0.0))
        check("auto-stop fires only once", not tracker.update(9.0, 0.0))
        speech_again = SilenceTracker(threshold=0.01, seconds=2.5)
        speech_again.update(0.0, 0.3)
        speech_again.update(1.0, 0.0)
        speech_again.update(2.0, 0.3)               # speech restarts the quiet wait
        check("a new word restarts the quiet wait", not speech_again.update(4.0, 0.0))

        wav = os.path.join(box.run, "levels.wav")
        with open(wav, "wb") as handle:
            handle.write(b"RIFF" + b"\0" * 40)
        levels, level_rms = wav_meter(wav)
        check("the level feed reads a WAV tail", len(levels) == 5 and level_rms == 0.0,
              (levels, level_rms))
        check("the level feed is quiet on a missing file", wav_meter(wav + ".gone")[1] == 0.0)

        # the idle bubble: a themed surface when there is one, else a dark disc with a light glyph
        themed_disc, themed_glyph = bubble_palette((0.98, 0.98, 0.98, 1.0), (0.16, 0.18, 0.19, 1.0))
        check("the bubble paints the theme's own surface", themed_disc == (0.98, 0.98, 0.98, 1.0),
              themed_disc)
        check("a themed bubble keeps its glyph readable",
              contrast_ratio(themed_disc, themed_glyph) >= 4.5,
              contrast_ratio(themed_disc, themed_glyph))
        clear_disc, clear_glyph = bubble_palette((0.0, 0.0, 0.0, 0.0), (0.16, 0.18, 0.19, 1.0))
        check("a transparent theme gets a dark disc, not a black one",
              clear_disc == (*BUBBLE_FALLBACK_DISC, 1.0), clear_disc)
        check("a transparent theme gets a light glyph",
              clear_glyph[:3] == BUBBLE_FALLBACK_GLYPH and clear_glyph[3] > 0.9, clear_glyph)
        fallback_ratio = contrast_ratio(clear_disc, clear_glyph)
        check("the fallback bubble is readable", fallback_ratio >= 4.5, fallback_ratio)

        icons = resolve_icons_dir(app_file)
        check("the tray icons resolve", icons is not None)
        if icons:
            resolved = tray_icon("listening", icons)
            check("a state maps to its symbolic SVG",
                  resolved["kind"] == "file"
                  and resolved["path"].endswith("whisper-dictate-listening-symbolic.svg"),
                  resolved)
        fallback = tray_icon("listening", os.path.join(box.root, "no-icons"))
        check("a missing icon falls back to a stock name",
              fallback["kind"] == "stock" and fallback["name"] == STOCK_TRAY_ICON, fallback)

        app_dir = os.path.join(box.root, "app")
        os.makedirs(app_dir, exist_ok=True)
        fake_app = os.path.join(app_dir, "whisper-dictate")
        open(os.path.join(app_dir, "dictate_core.py"), "w").close()
        check("the core resolves next to the app", resolve_core_dir(fake_app) == app_dir)
        os.unlink(os.path.join(app_dir, "dictate_core.py"))
        share = data_dir()
        os.makedirs(share, exist_ok=True)
        open(os.path.join(share, "dictate_core.py"), "w").close()
        check("the core falls back to ~/.local/share/whisper-dictate", resolve_core_dir(fake_app) == share)
        os.unlink(os.path.join(share, "dictate_core.py"))
        env_home = os.path.join(box.root, "env-home")
        os.makedirs(env_home, exist_ok=True)
        open(os.path.join(env_home, "dictate_core.py"), "w").close()
        os.environ["WHISPER_DICTATE_HOME"] = env_home
        check("WHISPER_DICTATE_HOME is the last resort", resolve_core_dir(fake_app) == env_home)
        os.environ.pop("WHISPER_DICTATE_HOME", None)

        # socket: verbs, 0600, stale takeover, single owner
        seen: list[str] = []
        server = CommandServer(lambda verb: seen.append(verb) or f"ok:{verb}")
        server.start()
        sock_mode = stat.S_IMODE(os.stat(socket_path()).st_mode)
        check("the command socket is 0600", sock_mode == 0o600, oct(sock_mode))
        check("a status verb answers", send_verb("status") == "ok:status")
        check("the verb reaches the handler", seen == ["status"], seen)
        write_pid()
        check("the pid file is written", read_pid() == os.getpid())
        write_pid()
        server.close()
        check("closing removes the socket", not os.path.lexists(socket_path()))
        remove_pid()
        check("the pid file is removed", not os.path.exists(pid_path()))

        stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        stale.bind(socket_path())
        stale.listen(1)
        stale.close()                              # leaves the file, nothing listening
        takeover = CommandServer(lambda verb: "ok")
        how = takeover.start()
        check("a stale socket is taken over", how == "taken-over", how)
        check("the taken-over socket answers", send_verb("status") == "ok")
        try:
            CommandServer(lambda verb: "ok").start()
            check("a live app is never replaced", False)
        except SocketBusy:
            check("a live app is never replaced", True)
        takeover.close()

        # ---- hold to talk (#48 C1): the state files and the pure listener, never a real device ----
        check("no shortcuts.json means toggle mode", read_shortcuts_state()["mode"] == "toggle")
        check("no shortcuts.json lists no chords", read_shortcuts_state()["chords"] == {})
        state_file = os.path.join(state_dir(), "shortcuts.json")
        with open(state_file, "w", encoding="utf-8") as handle:
            json.dump({"mode": "hold", "requested": "hold",
                       "chords": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"},
                       "hold_available": True, "written_at": 1.0}, handle)
        os.chmod(state_file, 0o600)
        hold = read_shortcuts_state()
        check("shortcuts.json is read back", hold["mode"] == "hold" and hold["hold_available"]
              and hold["chords"]["dictate"] == "Meta+Alt+D", hold)
        with open(state_file, "w", encoding="utf-8") as handle:
            handle.write('{"mode": "h')                      # a half-written file
        check("a half-written shortcuts.json means toggle", read_shortcuts_state()["mode"] == "toggle")
        os.unlink(state_file)
        written = write_listener_state({"state": "ready", "devices": 2, "reason": "", "pid": 1})
        check("listener.json is written 0600",
              stat.S_IMODE(os.stat(written).st_mode) == 0o600, oct(os.stat(written).st_mode))
        with open(written, encoding="utf-8") as handle:
            reported = json.load(handle)
        check("listener.json carries state, devices and a timestamp",
              reported["state"] == "ready" and reported["devices"] == 2 and reported["at"] > 0,
              reported)
        check("an unknown listener state is refused", refuses(lambda: write_listener_state(
            {"state": "weird"})))

        try:
            here = os.path.dirname(os.path.abspath(__file__))
            if here not in sys.path:
                sys.path.insert(0, here)
            import dictate_evdev as evdev_module
        except ImportError as exc:
            print(f"SKIP  dictate_evdev.py is not installed ({exc}); hold to talk stays a toggle",
                  file=out)
        else:
            saved = (evdev_module._open, evdev_module._ioctl, evdev_module._read, evdev_module._glob)
            opened, ioctls, globbed = [], [], []

            def fake_open(path, flags):
                opened.append((path, flags))
                return 100 + len(opened)

            def fake_ioctl(fd, request, buffer):
                ioctls.append((fd, request))
                if request == evdev_module.EVIOCGNAME:
                    buffer[:8] = b"Fake KB\0"
                elif request == evdev_module.eviocgbit(0, evdev_module._EV_BIT_LEN):
                    buffer[evdev_module.EV_KEY >> 3] |= 1 << (evdev_module.EV_KEY & 7)
                elif request == evdev_module.eviocgbit(evdev_module.EV_KEY,
                                                       evdev_module._KEY_BIT_LEN):
                    for code in (30, 44, 28):              # KEY_A, KEY_Z, KEY_ENTER
                        buffer[code >> 3] |= 1 << (code & 7)
                elif request == evdev_module.EVIOCGVERSION:
                    buffer[:4] = (1 << 16).to_bytes(4, "little")
                return buffer

            def fake_glob(pattern):
                globbed.append(pattern)
                return [os.path.join(box.root, "input", "event0")]

            try:
                evdev_module._open, evdev_module._ioctl = fake_open, fake_ioctl
                evdev_module._glob = fake_glob
                devices, reason = evdev_module.scan(os.path.join(box.root, "input"))
                check("a fake keyboard device is found", len(devices) == 1 and reason == "",
                      (devices, reason))
                check("the device name is read with EVIOCGNAME",
                      devices and devices[0].name == "Fake KB", devices)
                check("every open is read-only and never grabs",
                      all((flags & (os.O_WRONLY | os.O_RDWR)) == 0 for _p, flags in opened)
                      and evdev_module.EVIOCGRAB not in [request for _fd, request in ioctls],
                      (opened, ioctls))
                check("/dev/input is never opened by the self-test",
                      all(not pattern.startswith("/dev/input") for pattern in globbed), globbed)
                evdev_module.close_devices(devices)

                matcher = evdev_module.ChordMatcher({"dictate": ("Meta", "Alt", "D")})
                armed = []
                for code in (125, 56, 32):                 # Meta, Alt, D — any modifier order
                    armed += matcher.feed("event0", evdev_module.EV_KEY, code, 1)
                check("the chord arms from any modifier order",
                      [event.kind for event in armed] == ["press"], armed)
                check("autorepeat never fires a second take",
                      matcher.feed("event0", evdev_module.EV_KEY, 32, 2) == [])
                stopped = matcher.feed("event0", evdev_module.EV_KEY, 32, 0)
                check("the main key's release ends the take once",
                      [event.kind for event in stopped] == ["release"]
                      and matcher.feed("event0", evdev_module.EV_KEY, 32, 0) == [], stopped)
                check("a key the table does not know is refused",
                      refuses(lambda: evdev_module.chord_codes(("Ctrl", "Hyper"))))
            finally:
                (evdev_module._open, evdev_module._ioctl, evdev_module._read,
                 evdev_module._glob) = saved

    # ---- takes against a fake app ---------------------------------------------
    with sandbox() as box:
        fake = FakeApp()
        fake.start()
        try:
            config = _write_config(fake.url, password="s3cret")
            engine = TakeEngine(config, logger=lambda msg, **_kw: log(msg))
            started = engine.start()
            check("start begins listening", started is None and engine.state == "listening")
            result = engine.finish()
            check("finish hands back text for typing", result.outcome == "text" and bool(result.text),
                  result.outcome)
            result = engine.deliver(result)
            check("listening → transcribing → typing → done-typed",
                  engine.history == ["listening", "transcribing", "typing", "done-typed"],
                  engine.history)
            with open(box.typed, encoding="utf-8") as handle:
                typed = handle.read()
            check("the transcript is typed", typed == "hello from dictation")
            last = fake.last_request or {}
            check("the Bearer header carries the password",
                  last.get("headers", {}).get("authorization") == "Bearer s3cret")
            body = last.get("body") or b""
            check("the model and response_format fields are sent",
                  b'name="model"' in body and b"large-v3-turbo" in body
                  and b'name="response_format"' in body)
            vocabulary = [r for r in fake.requests if r["path"] == "/api/vocabulary"]
            check("the vocabulary is fetched for the prompt", bool(vocabulary))
            check("the prompt is sent when terms exist", b'name="prompt"' in body
                  and b"Zubeida" in body)
            with open(log_path(), encoding="utf-8") as handle:
                log_text = handle.read()
            check("the transcript never reaches the log", "hello from dictation" not in log_text)
            check("the password never reaches the log", "s3cret" not in log_text)
            check("the take is cleaned up",
                  not os.path.exists(os.path.join(runtime_dir(), "rec.wav")))

            # English target: one /audio/translations call (the server transcribes, then its text model translates).
            open(box.typed, "w", encoding="utf-8").close()
            start_index = len(fake.requests)
            english = _write_config(fake.url, translate_target="en")
            engine = TakeEngine(english, mode="translate", logger=lambda msg, **_kw: log(msg))
            engine.start()
            result = engine.deliver(engine.finish())
            posts = [r["path"] for r in fake.requests[start_index:] if r["method"] == "POST"]
            check("English target posts to /audio/translations only",
                  posts == ["/v1/audio/translations"], posts)
            with open(box.typed, encoding="utf-8") as handle:
                check("English target types the Whisper text",
                      result.outcome == "done-typed" and handle.read() == "hello from dictation")

            # Arabic target: transcribe with the normal fields, then translate the text server-side.
            open(box.typed, "w", encoding="utf-8").close()
            fake.translated = "مرحبا من الاختبار"
            start_index = len(fake.requests)
            arabic = _write_config(fake.url, translate_target="ar")
            engine = TakeEngine(arabic, mode="translate", logger=lambda msg, **_kw: log(msg))
            engine.start()
            result = engine.deliver(engine.finish())
            posts = [r for r in fake.requests[start_index:] if r["method"] == "POST"]
            check("Arabic target transcribes then translates",
                  [r["path"] for r in posts] == ["/v1/audio/transcriptions", "/v1/text/translate"],
                  [r["path"] for r in posts])
            payload = json.loads(posts[-1]["body"].decode("utf-8", "replace"))
            check("the translate request carries the transcript, target and auto source",
                  payload == {"text": "hello from dictation", "target": "ar", "source": None},
                  payload)
            with open(box.typed, encoding="utf-8") as handle:
                check("the translated text is typed",
                      result.outcome == "done-typed" and handle.read() == "مرحبا من الاختبار")
            fake.translated = None

            fake.code, fake.text = 401, ""
            engine = TakeEngine(config, logger=lambda msg, **_kw: log(msg))
            engine.start()
            result = engine.finish()
            check("401 → wrong-password, exit 3",
                  result.outcome == "wrong-password" and result.exit_code == EXIT_APP, result.outcome)
            check("the failed take is kept", os.path.exists(failed_wav_path()))

            fake.code = 200
            unreachable = _write_config(closed_port_url())
            engine = TakeEngine(unreachable, logger=lambda msg, **_kw: log(msg))
            engine.start()
            result = engine.finish()
            check("connection refused → app-unreachable, exit 3",
                  result.outcome == "app-unreachable" and result.exit_code == EXIT_APP,
                  result.outcome)

            fake.text = "   "
            engine = TakeEngine(config, logger=lambda msg, **_kw: log(msg))
            engine.start()
            result = engine.finish()
            check("an empty reply → nothing-heard, exit 4",
                  result.outcome == "nothing-heard" and result.exit_code == EXIT_NOTHING,
                  result.outcome)

            fake.text = "hello from dictation"
            limited = _write_config(fake.url, max_seconds=1)
            engine = TakeEngine(limited, logger=lambda msg, **_kw: log(msg))
            engine.start()
            time.sleep(1.1)
            check("MAX_SECONDS is detected while listening", engine.limit_hit())
            result = engine.deliver(engine.finish(limit=True))
            check("the limit take records limit-reached",
                  "limit-reached" in engine.history and result.outcome == "done-typed",
                  engine.history)
        finally:
            fake.stop()

    print(f"\n{passed} passed, {failed} failed", file=out)
    return 0 if failed == 0 else 1
