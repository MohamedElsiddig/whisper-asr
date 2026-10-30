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
import http.client
import json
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
import urllib.error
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
READ_ONLY_KEYS = ("RESTORE_CLIPBOARD",)
# Platform keys the Linux side reads but `Config.save` does not own, so the shared conf writers keep the exact key
# set the Mac suite checks byte for byte (dictate/testdata/conf-linux-saved.conf):
#   MIC_DEVICE   the PipeWire node.name a take records from (empty = the system default), #62d;
#   RESTORE_CLIPBOARD (above).
# Both are written by the GTK app itself (`write_config_key` in whisper-dictate), which preserves every other line.
PLATFORM_KEYS = ("MIC_DEVICE",) + READ_ONLY_KEYS
MIC_DEVICE_CHARS = 256
# The profile suffix PipeWire puts on a source's description; the picker drops it (`Built-in Audio Analog Stereo`
# → `Built-in Audio`), as design #62d draws it.
SOURCE_PROFILE_SUFFIXES = (" Analog Stereo", " Digital Stereo", " Analog Mono", " Digital Mono",
                           " Stereo", " Mono")
CLEANUP_MODES = ("off", "on", "translate-only")
CLEANUP_STYLES = ("light", "standard", "formal")
DEFAULT_CLEANUP_MODE = "off"
DEFAULT_CLEANUP_STYLE = "light"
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
    """The take directory dictate.sh already uses (WAV, recorder output, take lock)."""
    base = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return os.path.join(base, "whisper-asr-dictate")


def app_runtime_dir() -> str:
    """The app's own runtime dir: command socket + pid file (shared by every entry point)."""
    base = os.environ.get("XDG_RUNTIME_DIR") or "/tmp"
    return os.path.join(base, "whisper-asr")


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
    exists: bool = False

    # -- reading -----------------------------------------------------------------
    @classmethod
    def load(cls, path: str | None = None) -> "Config":
        path = path or config_path()
        if not os.path.exists(path):
            return cls(exists=False)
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
                fallback = DEFAULT_SHORTCUTS.get(name)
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
            fallback = DEFAULT_SHORTCUTS.get(name)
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
    _ensure_dir(directory)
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
        _ensure_dir(os.path.dirname(self.path))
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
    def __init__(self, wav: str | None = None, logger=log, target: str | None = None):
        self.logger = logger
        self.target = normalise_mic_device(target)   # MIC_DEVICE: `pw-record --target`, "" = system default
        self.wav_path = wav or os.path.join(runtime_dir(), "rec.wav")
        self._proc: subprocess.Popen | None = None
        self._out = None
        self._out_path = os.path.join(os.path.dirname(self.wav_path), "rec.out")
        self.started_mono = 0.0
        self.started_wall = 0

    def start(self) -> None:
        exe = shutil.which("pw-record")
        if not exe:
            raise MissingTool("missing pw-record — it comes with PipeWire")
        _ensure_dir(os.path.dirname(self.wav_path))
        with contextlib.suppress(OSError):
            os.unlink(self.wav_path)
        try:
            self._out = open(self._out_path, "wb")
            command = [exe, "--format=s16", "--rate=16000", "--channels=1"]
            if self.target:
                command += ["--target", self.target]
            command.append(self.wav_path)
            self._proc = subprocess.Popen(command, stdout=self._out, stderr=subprocess.STDOUT)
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
               timeout: int = REQUEST_TIMEOUT) -> PostResult:
    """POST the WAV the way dictate.sh does (urllib only): multipart, Bearer only when set."""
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

    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 200))
            payload = response.read(4 * 1024 * 1024)
    except urllib.error.HTTPError as exc:
        status = int(exc.code)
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
                   timeout: int = REQUEST_TIMEOUT, style: str | None = None) -> TranslateResult:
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


def cleanup_fallback_line(fallback: str, reason: str = "") -> str:
    """The pill/tooltip wording for a fallback (the Mac's `fallbackLine`)."""
    if fallback == "too-slow":
        return "Clean-up took too long"
    if fallback == "no-text-model":
        return "No text model — set one in Wording"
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
        return "no text model — set one in Settings → Wording"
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
                         reason=_cleanup_reason(_error_message(payload or b""), status))


def classify_cleanup_transport(error: str) -> CleanupResult:
    """No HTTP answer: a timeout is "too slow", anything else "the app didn't answer"."""
    if "timed out" in str(error or "").lower():
        return CleanupResult("fallback", fallback="too-slow")
    return CleanupResult("fallback", fallback="failed", reason="the app didn't answer")


def cleanup_body(text: str, style: str, language: str | None, timeout_sec: int) -> bytes:
    """`{text, style, language?, timeout_sec}`; `auto`/empty language is not sent."""
    payload = {"text": text, "style": normalise_cleanup_style(style),
               "timeout_sec": parse_cleanup_timeout(timeout_sec)}
    if language and language != "auto":
        payload["language"] = language
    return json.dumps(payload, sort_keys=True).encode("utf-8")


def _cleanup_request(config: Config, body: bytes, wait: float) -> CleanupResult:
    request = urllib.request.Request(config.app_url + CLEANUP_PATH, data=body, method="POST")
    request.add_header("Content-Type", "application/json")
    request.add_header("Accept", "application/json")
    if config.password:
        request.add_header("Authorization", f"Bearer {config.password}")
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
                 *, deadline: float | None = None, request=None):
        self.wait_seconds = (float(deadline) if deadline is not None
                             else parse_cleanup_timeout(timeout_sec) + CLEANUP_CLIENT_SLACK)
        self._body = cleanup_body(text, style, language, timeout_sec)
        self._config = config
        self._request = request or _cleanup_request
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
                result = self._request(self._config, self._body, self.wait_seconds)
            except Exception as exc:              # never lose the take to a client bug: paste as spoken
                result = CleanupResult("fallback", fallback="failed",
                                       reason=f"the clean-up failed ({exc.__class__.__name__})")
            self._finish(result)

        if self._done.is_set():
            return self._result                   # QA-3: stopped before it started — nothing is sent
        threading.Thread(target=run, daemon=True, name="dictate-cleanup").start()
        if not self._done.wait(self.wait_seconds):
            self._finish(CleanupResult("fallback", fallback="too-slow"))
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
        ok, why = _run_typer([wl_copy], text=text)
        if ok:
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
        log(f"saved the failed take to {target}")
        return target
    except OSError:
        return None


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


# GS-6: the result states of a clean-up (`-raw` = the transcript went in as spoken after a failed clean-up).
RAW_OUTCOMES = ("done-typed-raw", "done-pasted-raw", "done-copied-raw")
# Failures whose audio is kept in failed.wav for the pill's Retry.
AUDIO_RETRY_OUTCOMES = ("app-unreachable", "wrong-password", "worker-offline", "no-translate", "http-error")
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
                 cleanup_request=None, config_loader=None):
        # The take's settings, frozen when the engine is made (one engine per take). Only a Retry swaps in the
        # CURRENT APP_URL and PASSWORD (owner 55b, option B); language, model, mode and target stay the take's.
        self.config = config
        self.mode = "translate" if mode == "translate" else "dictate"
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
        """Does this take get a clean-up (its frozen CLEANUP and mode)?"""
        return cleanup_applies(self.config.cleanup, self._last_mode)

    @property
    def can_retry(self) -> bool:
        """A failed take that Retry can still finish (owner B2: the tray's Retry Last Take and the pill's "Settings
        changed" offer): its audio is kept, or its transcript can be translated again, or its text pasted again."""
        if self.state == "typing-failed" and self.kept_text is not None:
            return True
        if self.state == "translate-failed":
            return bool(self.last_transcript)
        if self.state in AUDIO_RETRY_OUTCOMES or self.state == "typing-failed":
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
            self.mode = "translate" if mode == "translate" else "dictate"
        if self.state == "listening":
            return Result("busy", EXIT_OK, "already listening")
        self.history = []
        self._last_mode = self.mode
        self._frozen = 0.0
        self.target = self.config.translate_target
        self.last_transcript = ""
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

    def cancel(self) -> bool:
        if self.state != "listening":
            return False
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
        kept = keep_failed_audio(self.wav_path) if keep else None
        if keep and kept is None and self._retrying_audio and os.path.exists(failed_wav_path()):
            kept = failed_wav_path()              # a retry that failed again: its audio is still the kept take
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

    def _send(self, wav: str, duration: float, mode: str, *, delete_on_success: bool = False) -> Result:
        prompt = fetch_vocabulary_prompt(self.config)
        post = post_audio(self.config, wav, mode, prompt=prompt)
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

    def _cleanup_call(self, text: str, language: str | None) -> CleanupCall:
        call = CleanupCall(self.config, text, self.config.cleanup_style, language,
                           self.config.cleanup_timeout_sec, deadline=self.cleanup_deadline,
                           request=self._cleanup_request)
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
        try:
            answer = self._cleanup_call(text, language).wait()
        finally:
            self._close_cleanup()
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
        post = post_audio(self.config, wav, "dictate", prompt=prompt)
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
        translated = translate_text(self.config, self.last_transcript, self.target, source, style=style)
        code = translated.code if translated.code is not None else "000"
        self.log(f"POST {TEXT_TRANSLATE_PATH} -> HTTP {code} ({len(self.last_transcript)} chars, "
                 f"target {self.target}, source {source or 'auto'}{f', style {style}' if style else ''})")
        if translated.ok:
            if delete_on_success:
                with contextlib.suppress(OSError):
                    os.unlink(wav or self.wav_path)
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
        return dataclasses.replace(result, outcome="done-cleaned-copied", typed_via="copied")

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
VERBS = ("toggle", "translate", "cancel", "status", "settings", "quit")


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
    _ensure_dir(os.path.dirname(target))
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
                 cleanup_delay: float = 0.0):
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
        config = _write_config("http://127.0.0.1:8010", password="s3cret", model="large-v3",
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
              == ("http://127.0.0.1:8010", "s3cret", "large-v3", "ar", 60, "ar", False, 1.5, 0.02,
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

            # English target: unchanged, Whisper's own translate task.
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
