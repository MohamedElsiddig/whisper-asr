"""This machine (decision 29): the app's side of the host helper (worker/host-helper.sh).

The helper runs on the host and talks to the app only through files:
  /host-run/helper/        (read-only bind mount of run/helper)  alive, host.json, worker.state, status/, logs/
  /host-helper/requests/   (the app's only writable host folder under run/)  <id>.json requests

The app validates every request before writing it; the helper validates it again (allowlist, id pattern).
After a setup the app registers the builtin "This Mac" worker (enable; default if the default isn't ready), after
an uninstall it unregisters it (disable; the default moves to another enabled worker first).
"""
import asyncio
import json
import logging
import os
import re
import time
from datetime import datetime, timezone

from .auth import is_loopback
from .ids import now_iso, ulid
from .models import DISPLAY, MODELS, SIZES
from .workers import LOCAL_CUDA_NAME, LOCAL_CUDA_URL
from .wyoming_network import PENDING_KEY as NETWORK_PENDING_KEY, params_view, pending_view, strict_ipv4

log = logging.getLogger(__name__)

ACTIONS = ("detect", "setup", "start", "stop", "restart", "uninstall", "start_gpu",
           "stop_gpu", "restart_gpu")                                          # POST /api/host/actions
# A76: Restart / Stop. `stop_gpu` / `restart_gpu` are Linux (the CUDA container, worker/cuda), `restart` is the Mac's
# native worker. All of them refuse while a job runs on that worker unless the request says `force`.
GPU_ACTIONS = ("stop_gpu", "restart_gpu")
STOPPING_ACTIONS = ("stop", "restart", "stop_gpu", "restart_gpu")
# change 42i (P8 · dictation setup card): the host-side installer for Whisper Dictate. These are helper actions
# too, but they are NOT exposed through POST /api/host/actions — the card talks to /api/dictate, and `info()`
# keeps reporting the worker action only.
DICTATE_ACTIONS = ("dictate_enable", "dictate_turn_off", "dictate_uninstall", "dictate_shortcuts",
                   "dictate_autostart", "dictate_open", "dictate_open_settings")
# P10 MW3: the Wyoming network switch (worker/wyoming-network.sh). Not exposed through POST /api/host/actions either:
# /api/wyoming/network validates the values and calls start_network().
NETWORK_ACTIONS = ("wyoming_network", "wyoming_network_check")
NETWORK_MODES = ("local", "lan")
# The longest the job queue waits for one network apply (then logged + released). worker/wyoming-network.sh's own
# limits: preflight (a few 30 s docker calls) + recreate 300 s + health 90 s + rollback recreate 300 s + health 90 s
# ≈ 900 s; 1200 s leaves room for the helper's queue and status writes.
NETWORK_HOLD_MAX_SEC = 1200
NETWORK_PORTS_RE = re.compile(r"^[1-9][0-9]{3,4}-[1-9][0-9]{3,4}$")
DICTATE_FROM_API = {"enable": "dictate_enable", "turn_off": "dictate_turn_off", "uninstall": "dictate_uninstall",
                    "set_shortcuts": "dictate_shortcuts", "set_autostart": "dictate_autostart", "open": "dictate_open",
                    "open_settings": "dictate_open_settings"}
# The languages the second dictate key may translate into: the owner's dictate.conf TRANSLATE_TARGET (read by
# worker/dictate-install.sh) — one allowlist, mirrored there and in dictate/linux. Unknown -> "en".
TRANSLATE_TARGETS = ("en", "ar", "fr", "es", "de", "it", "pt", "nl", "tr", "ru", "uk", "pl", "fa", "ur", "hi",
                     "zh", "ja", "ko", "he", "sv", "id", "cs", "ro", "el", "vi", "th")
DEFAULT_TRANSLATE_TARGET = "en"
# Design #48 C2: toggle is the default; hold means the app's own /dev/input listener owns the two chords instead of
# KDE. `chords_owned` names the current owner, `listener.state` is the app's own health word (it writes
# ~/.local/state/whisper-asr/listener.json). Every value is normalised on the way out: a missing or odd helper
# file must never make the card's mode control lie.
SHORTCUT_MODES = ("hold", "toggle")
DEFAULT_SHORTCUT_MODE = "toggle"
# P8 G2-S1: "app" = the Mac app registers its own hot keys while it runs (worker/dictate-install-mac.sh).
CHORD_OWNERS = ("listener", "kde", "app", "none")
LISTENER_STATES = ("off", "ready", "no-permission", "failed")
APP_URL_RE = re.compile(r"^https?://[A-Za-z0-9.:\-]{3,80}$")
CHORD_MODS = ("Meta", "Ctrl", "Alt", "Shift")
# The final key of a chord: any letter or digit, an F-key, or one of the safe keys below — `Meta+Alt+Print` is a
# chord the installer (valid_chord) and dictate/linux (parse_chord) both accept, so it must pass here too.
CHORD_KEY_RE = re.compile(r"[A-Za-z0-9]|F(?:[1-9]|1[0-9]|2[0-4])|Print|Pause|ScrollLock", re.IGNORECASE)
# Owner, 2026-10-27: a key that never types a character may be a whole shortcut on its own. A solo letter or digit
# would type itself into whatever app the owner is in, and Space/Enter/Tab/the modifiers are not shortcuts, so
# those still need a modifier. Mirrors worker/dictate-install.sh (valid_chord) and
# dictate/linux/dictate_core.py (is_solo_key).
CHORD_SOLO_RE = re.compile(r"F(?:[1-9]|1[0-9]|2[0-4])|Print|Pause|ScrollLock", re.IGNORECASE)
CHORD_SOLO_CANON = {"print": "Print", "pause": "Pause", "scrolllock": "ScrollLock"}
CHORD_RULE = "1-4 modifiers (Meta, Ctrl, Alt, Shift) and one key, or a single F1-F24, Print, Pause or ScrollLock"


def valid_chord(value: object, platform: str | None = None) -> bool:
    """A single safe key, or 1-4 modifiers from a fixed set (no duplicates) then exactly one final key; ≤ 40 chars.

    Mirrors worker/dictate-install.sh, which validates again before writing a .desktop file. On macOS
    (`platform="darwin"`) the #59 single keys pass too; the Mac's refusals are `mac_chord_refusal`'s.
    """
    if platform == "darwin" and mac_single_key(value):
        return True
    if not isinstance(value, str) or not value or len(value) > 40:
        return False
    parts = value.split("+")
    if len(parts) == 1:
        return CHORD_SOLO_RE.fullmatch(parts[0]) is not None
    if len(parts) > 5:
        return False
    mods, key = parts[:-1], parts[-1]
    if len(set(mods)) != len(mods) or any(m not in CHORD_MODS for m in mods):
        return False
    return CHORD_KEY_RE.fullmatch(key) is not None


def chord_error(value: object, platform: str | None = None) -> str:
    """The 422 for a refused chord: the value, then the rule — the card shows this sentence verbatim."""
    return f"invalid shortcut: {value} — use {MAC_CHORD_RULE if platform == 'darwin' else CHORD_RULE}"


# --- P8 G2-S1: the macOS rules (copies: worker/dictate-install-mac.sh mac_chord_refusal, dictate/mac Chord.swift
# `parse` + `hotKeyRefusal`, SingleKey.swift). The grammar stays the Linux one (Meta = ⌘, Alt = ⌥); on top of it a
# Mac refuses ⌥ or ⌥⇧ alone (macOS 15+ RegisterEventHotKey ignores them), F21–F24 (no Mac key), ⇧ alone (typing)
# and ⌘ / ⌘⇧ + a key (standard Mac shortcuts; ⌘V is how the app pastes). The #59 single keys are Mac-only.
MAC_SINGLE_KEYS = {"rightmeta": "RightMeta", "fn": "Fn", "rightalt": "RightAlt"}
# Apple keyboards: Print, ScrollLock and Pause are the F13, F14 and F15 key codes — one Carbon hot key each.
MAC_SAME_KEY = {"print": "f13", "scrolllock": "f14", "pause": "f15"}
MAC_CHORD_RULE = (CHORD_RULE + ", or a single key: RightMeta, Fn or RightAlt")
MAC_GLYPHS = (("Ctrl", "⌃"), ("Alt", "⌥"), ("Shift", "⇧"), ("Meta", "⌘"))
PERMISSION_STATES = ("granted", "denied", "not_determined", "unknown")
# The Mac app's dictate.conf clean-up keys (dictate/mac Cleanup.swift, dictate/testdata/cleanup.json), as the Mac
# installer reads them; the card shows them. Linux publishes none yet (GS-6).
CLEANUP_MODES = ("off", "on", "translate-only")
CLEANUP_STYLES = ("light", "standard", "formal", "casual", "plain", "auto")
CLEANUP_TIMEOUT_RANGE = (3, 120)
SETTINGS_PANES = ("microphone", "accessibility", "input_monitoring")


def mac_single_key(value: object) -> str | None:
    """`RightMeta` / `Fn` / `RightAlt` (any case, trimmed) -> the storage spelling; None for anything else."""
    return MAC_SINGLE_KEYS.get(value.strip().lower()) if isinstance(value, str) else None


def mac_display(chord: str) -> str:
    """Apple glyphs in ⌃⌥⇧⌘ order + the key: `Ctrl+Alt+d` -> `⌃⌥D` (for the refusal sentences)."""
    parts = chord.strip().split("+")
    mods = {p.lower() for p in parts[:-1]}
    key = parts[-1]
    key = {"print": "Print", "pause": "Pause", "scrolllock": "ScrollLock"}.get(key.lower(), key.upper())
    return "".join(g for m, g in MAC_GLYPHS if m.lower() in mods) + key


def mac_chord_refusal(chord: str) -> str | None:
    """Why a Mac refuses this chord as a dictation shortcut (the card shows it verbatim); None = it may be used.

    Call it with a value that already passed `valid_chord(…, "darwin")`; single keys are always fine here.
    """
    if mac_single_key(chord):
        return None
    parts = chord.strip().lower().split("+")
    mods, key = set(parts[:-1]), parts[-1]
    if re.fullmatch(r"f2[1-4]", key):
        return f"{mac_display(chord)} isn't on a Mac keyboard — pick F1–F20."
    if mods in ({"alt"}, {"alt", "shift"}):
        return f"{mac_display(chord)} is refused by macOS (⌥ or ⌥⇧ alone) — add ⌃ or ⌘."
    if CHORD_SOLO_RE.fullmatch(key):
        return None
    if mods == {"shift"}:
        return f"{mac_display(chord)} is how you type — add ⌃, ⌥ or ⌘."
    if "meta" in mods and mods <= {"meta", "shift"}:
        if mods == {"meta"} and key == "v":
            return "⌘V is how Whisper Dictate pastes — pick another."
        return f"{mac_display(chord)} is a standard Mac shortcut — add ⌃ or ⌥."
    return None


# Owner decision 2026-10-27 (option A): Dictate and Translate may not share a chord. KDE keeps one grab per chord
# and silently drops the second registration, so a pair the owner believes is set leaves one key dead with no
# error anywhere — the app refuses the pair instead, and the installer refuses it too (defence in depth: a
# hand-written request bypasses this API). One sentence in one place, so every layer says the same thing.
CHORD_CLASH = "That combination is already used by Dictate/Translate — choose another."


def clash_error() -> str:
    """The 422 for two identical chords — verbatim, no value or rule appended: the card shows it as it is."""
    return CHORD_CLASH


def chord_key(value: str, platform: str | None = None) -> str:
    """The comparison form of a chord: what KDE would actually grab, so two spellings of one chord compare equal.

    KGlobalAccel matches a grab by the key plus the modifier bits, so neither case (`F8`/`f8`, `Ctrl+d`/`Ctrl+D`)
    nor the order of the modifiers (`Ctrl+Meta+D`/`Meta+Ctrl+D`) tells two shortcuts apart. Whitespace around the
    chord is dropped first, exactly like the card's `chordKey`, so the three folds agree. Only call this with a
    chord that already passed `valid_chord`: it validates nothing, it only folds.
    """
    if platform == "darwin" and mac_single_key(value):
        return "single:" + mac_single_key(value).lower()
    parts = value.strip().lower().split("+")
    if platform == "darwin":                     # one Carbon hot key: Print = F13, ScrollLock = F14, Pause = F15
        parts[-1] = MAC_SAME_KEY.get(parts[-1], parts[-1])
    if len(parts) == 1:
        return parts[0]
    return "+".join(sorted(parts[:-1]) + [parts[-1]])


def chords_clash(dictate: str, translate: str, platform: str | None = None) -> bool:
    """True when both chords are the same shortcut (both must be present and valid)."""
    return chord_key(dictate, platform) == chord_key(translate, platform)


def canonical_chord(value: str, platform: str | None = None) -> str:
    """Trim, and spell the *key* part the way KDE wants it (`f8` -> `F8`, `Ctrl+PRINT` -> `Ctrl+Print`).

    The card may send any case (the key is matched case-insensitively), but the installer writes the value
    verbatim into a .desktop's `X-KDE-Shortcuts=`, so the app sends the canonical spelling. Only the key is
    normalised: the modifiers are left exactly as typed and in the order typed — they must be spelled
    `Meta`/`Ctrl`/`Alt`/`Shift`, which `valid_chord` enforces case-sensitively (`meta+alt+pause` keeps its
    modifiers and becomes `meta+alt+Pause`).
    """
    chord = value.strip() if isinstance(value, str) else value
    if not isinstance(chord, str) or not chord:
        return chord
    if platform == "darwin":
        # The Mac app stores single keys as `RightMeta`/`Fn`/`RightAlt` and a chord's letter upper-case (Chord.swift
        # `storage`), so the installer's merge writes what the app itself would.
        if mac_single_key(chord):
            return mac_single_key(chord)
        mods, sep, key = chord.rpartition("+")
        if sep and len(key) == 1:
            return f"{mods}+{key.upper()}"
    mods, sep, key = chord.rpartition("+")
    if not sep:                                   # a solo chord: the whole value is the key
        low = chord.lower()
        if low in CHORD_SOLO_CANON:
            return CHORD_SOLO_CANON[low]
        return chord.upper() if CHORD_SOLO_RE.fullmatch(chord) else chord
    # A modifier chord: only the named keys have a spelling KDE insists on. An F-key keeps the case it arrived in
    # (reviewed: `Ctrl+Shift+f5` stays as it came) and so does every letter or digit.
    if key and key.lower() in CHORD_SOLO_CANON:
        return f"{mods}+{CHORD_SOLO_CANON[key.lower()]}"
    return chord


# P7: the CUDA worker is reached from the app container over the Docker host gateway. The name and address live
# in workers.py, so the row's WORKER_TOKEN can be mirrored from .env without host.py (see
# `WorkerStore.seed_local_cuda_token`); this module keeps the old names for its own call sites.
GPU_NAME = LOCAL_CUDA_NAME
GPU_URL = LOCAL_CUDA_URL
ID_RE = re.compile(r"^[a-z0-9-]{8,40}$")
ONLINE_SEC = 5.0
LOG_TAIL_LINES = 20
LOG_TAIL_BYTES = 16384
ACTIVE = ("queued", "running")
TERMINAL = ("done", "failed", "cancelled")
STEPS = {
    "setup": ("check_python", "create_env", "install", "start_worker"),
    "start": ("start_worker",), "stop": ("stop_worker",), "restart": ("stop_worker", "start_worker"),
    "uninstall": ("stop_worker", "remove_env"),
    "detect": ("detect",), "start_gpu": ("start_gpu",), "stop_gpu": ("stop_gpu",), "restart_gpu": ("stop_gpu", "start_gpu"),
    # change 42i: dictation setup card — keys and labels are what the card renders, verbatim
    "dictate_enable": ("packages", "permission", "app", "menu_entry", "shortcuts", "autostart", "start"),
    "dictate_turn_off": ("stop", "shortcuts", "autostart"),
    "dictate_uninstall": ("stop", "app", "menu_entry", "shortcuts", "autostart", "settings"),
    "dictate_shortcuts": ("permission", "shortcuts"), "dictate_autostart": ("autostart",),
    "dictate_open": ("open_app",),
    "dictate_open_settings": ("open",),
    # P10 MW3 (worker/host-helper.sh steps_for, both platforms)
    "wyoming_network": ("save", "restart", "check"),
    "wyoming_network_check": ("preflight",),
}
# P8 G2-S1: the macOS installer (worker/dictate-install-mac.sh) has its own step lists — the same actions, keyed by
# the platform the helper reports in host.json. Must match host-helper.sh `steps_for` on Darwin.
MAC_STEPS = {
    **STEPS,
    "dictate_enable": ("toolchain", "build", "app", "shortcuts", "autostart", "start", "permission"),
    "dictate_turn_off": ("stop", "shortcuts", "autostart"),
    "dictate_uninstall": ("stop", "app", "shortcuts", "autostart", "settings"),
    "dictate_shortcuts": ("shortcuts",),
}
LABELS = {"check_python": "Checking Python", "create_env": "Creating environment", "install": "Installing mlx-whisper",
          "start_worker": "Starting worker", "stop_worker": "Stopping worker", "remove_env": "Removing environment",
          "detect": "Detecting this machine", "start_gpu": "Starting GPU worker", "stop_gpu": "Stopping GPU worker",
          "packages": "System packages", "permission": "Keyboard access",
          "app": "Whisper Dictate app", "menu_entry": "Application menu entry", "shortcuts": "Shortcuts",
          "autostart": "Autostart", "start": "Start", "stop": "Stop", "settings": "Settings",
          "open": "Keyboard settings", "open_app": "Open app",
          # P10 MW3: the #50i-style live steps of the network card (design #56b3), the same on both platforms
          "save": "Saving settings", "restart": "Restarting the app", "check": "Checking the ports",
          "preflight": "Checking the settings"}
# Must match host-helper.sh `label` on Darwin (the card renders the labels verbatim).
MAC_LABELS = {**LABELS, "toolchain": "Command Line Tools", "build": "Build", "permission": "Permissions",
              "autostart": "Launch at login", "open": "Privacy & Security"}


def steps_for(action: str, platform: str | None) -> tuple:
    return (MAC_STEPS if platform == "darwin" else STEPS)[action]


def label_for(key: str, platform: str | None) -> str:
    return (MAC_LABELS if platform == "darwin" else LABELS)[key]
KNOWN = ACTIONS + DICTATE_ACTIONS + NETWORK_ACTIONS
APPLIED_KEY = "host_applied_actions"
APPLIED_KEEP = 50


_ID_ALPHABET = "0123456789abcdefghjkmnpqrstvwxyz"     # Crockford base32, lower case (ids.ulid().lower())


def _next_id(aid: str) -> str:
    """The id one after `aid` in ULID order (base32 increment; the 26-char width is kept)."""
    digits = list(aid)
    for i in range(len(digits) - 1, -1, -1):
        v = _ID_ALPHABET.index(digits[i]) + 1
        if v < len(_ID_ALPHABET):
            digits[i] = _ID_ALPHABET[v]
            return "".join(digits)
        digits[i] = _ID_ALPHABET[0]
    raise ValueError("id space exhausted")


class HostError(Exception):
    def __init__(self, status: int, message: str, code: str | None = None):
        super().__init__(message)
        self.status, self.code = status, code


def _iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _code(value) -> str | None:
    """A status file's error code: a short snake_case word, else None."""
    return value if isinstance(value, str) and re.fullmatch(r"[a-z_]{1,40}", value) else None


def _restart_hint(error, platform: str) -> str | None:
    """An action the running helper doesn't know means it predates the checkout's host-helper.sh: say what to do.
    shortcut: matches the helper's rejection text, no script hash compare (the container can't see the repo file)."""
    if error != "rejected: unknown action":
        return error
    how = "`make helper-start`" if platform == "darwin" else "`systemctl --user restart whisper-asr-helper.service`"
    return f"Helper out of date — restart it ({how})"


def _read_json(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:
        log.warning("unreadable host helper file %s: %s", path, e)
        return None


class HostHelper:
    def __init__(self, helper_dir: str, requests_dir: str, *, db, workers, pool, health, broker, runner,
                 setup_mode: str = "", worker_token: str = ""):
        self.dir, self.req_dir = helper_dir, requests_dir
        self.db, self.workers, self.pool, self.health = db, workers, pool, health
        self.broker, self.runner = broker, runner
        self.setup_mode = (setup_mode or "").strip().lower()
        # #50 S0: WORKER_TOKEN from .env, for the local CUDA row this helper registers (#50 deploy order: the row
        # must carry the token *before* the worker starts requiring it, or the console locks itself out).
        self.worker_token = (worker_token or "").strip()
        self._last_key = None
        self._last_id: str | None = None
        self._hold_seen: dict[str, float] = {}       # network action id -> when the queue hold first saw it
        self._hold_released: set[str] = set()
        self.sessions_on = None                      # A76: (worker_id) -> Live + dictation-preview sessions on it
        self.change_fn = None                        # #69: (topic) -> the console's change feed
        self._dictate_fp = None
        if runner is not None:                     # P10 MW3: no job starts while a network change is under way
            runner.hold_fn = self.queue_held

    # --- helper files ---
    def last_seen(self) -> float | None:
        try:
            with open(os.path.join(self.dir, "alive"), encoding="utf-8") as f:
                return float(f.read().strip())
        except (OSError, ValueError):
            return None

    def online(self) -> bool:
        seen = self.last_seen()
        return seen is not None and abs(time.time() - seen) < ONLINE_SEC

    def host_file(self) -> dict:
        return _read_json(os.path.join(self.dir, "host.json")) or {}

    def platform(self) -> str:
        """The helper's platform word: "darwin", "linux", else "unknown" (no helper yet / an odd file)."""
        p = self.host_file().get("platform")
        return p if p in ("darwin", "linux") else "unknown"

    def gpu_state(self) -> str | None:
        """A76 (Linux): the helper's run/helper/gpu.state, `running | exited | absent` (None: no file / an odd value)."""
        try:
            with open(os.path.join(self.dir, "gpu.state"), encoding="utf-8") as f:
                word = f.read().strip()
        except OSError:
            return None
        return word if word in ("running", "exited", "absent") else None

    def tls_proxy_running(self) -> bool:
        """A76: the helper's run/helper/tls.state — the HTTPS proxy (app-tls) is published on every interface."""
        try:
            with open(os.path.join(self.dir, "tls.state"), encoding="utf-8") as f:
                return f.read().strip() == "on"
        except OSError:
            return False

    def app_published(self) -> str:
        """A76: "network" when anyone on the LAN can reach the app (APP_BIND is not loopback, or the HTTPS proxy
        runs), else "local". APP_BIND comes from the container env (`env_file: .env`); the proxy from the helper."""
        bind = (os.environ.get("APP_BIND") or "127.0.0.1").strip()
        return "local" if is_loopback(bind) and not self.tls_proxy_running() else "network"

    def worker_process(self) -> bool | None:
        """The helper's per-poll view of run/worker.pid (None when unknown)."""
        try:
            with open(os.path.join(self.dir, "worker.state"), encoding="utf-8") as f:
                return f.read().strip() == "running"
        except OSError:
            return None

    def _status(self, aid: str) -> dict | None:
        return _read_json(os.path.join(self.dir, "status", f"{aid}.json"))

    def _queued(self, aid: str) -> dict | None:
        """A request the helper hasn't picked up yet."""
        req = _read_json(os.path.join(self.req_dir, f"{aid}.json"))
        if not req or req.get("action") not in KNOWN:
            return None
        plat = self.platform()
        params = ({k: req.get(k) for k in ("mode", "bind", "ports")} if req["action"] in NETWORK_ACTIONS else None)
        return {"id": aid, "action": req["action"], "status": "queued",
                "steps": [{"key": k, "label": label_for(k, plat), "status": "pending"}
                          for k in steps_for(req["action"], plat)],
                "error": None, "started_at": None, "finished_at": None, "params": params, "code": None}

    def _all(self) -> list[dict]:
        """Every known action (status files + pending requests), newest first. Bounded: the helper keeps 30."""
        out = {}
        sdir = os.path.join(self.dir, "status")
        for name in os.listdir(sdir) if os.path.isdir(sdir) else []:
            aid = name[:-5]
            if name.endswith(".json") and ID_RE.match(aid):
                st = self._status(aid)
                if st and st.get("id") == aid:
                    out[aid] = st
        for name in os.listdir(self.req_dir) if os.path.isdir(self.req_dir) else []:
            aid = name[:-5]
            if name.endswith(".json") and ID_RE.match(aid) and aid not in out:
                q = self._queued(aid)
                if q:
                    out[aid] = q
        # ids are lower-case ULIDs: they sort by creation time
        return sorted(out.values(), key=lambda a: a["id"], reverse=True)

    def latest(self) -> dict | None:
        return next((a for a in self._all() if a.get("action") in ACTIONS and a["action"] != "detect"), None)

    def latest_dictate(self) -> dict | None:
        """The newest dictation action (running or finished), for the setup card's Installing…/Error/Retry."""
        return next((a for a in self._all() if a.get("action") in DICTATE_ACTIONS), None)

    def latest_network(self) -> dict | None:
        """P10 MW3: the newest network apply or dry run (running or finished), for the card's live steps."""
        return next((a for a in self._all() if a.get("action") in NETWORK_ACTIONS), None)

    def last_applied_network(self) -> dict | None:
        """The newest successful apply: {id, bind, ports {from, to}, at} (status files survive an app restart)."""
        for a in self._all():
            if a.get("action") == "wyoming_network" and a.get("status") == "done":
                p = params_view(a.get("params"))
                if p is not None:
                    return {"id": a["id"], "bind": p["bind"], "ports": p["ports"], "at": a.get("finished_at")}
        return None

    def busy(self) -> dict | None:
        return next((a for a in self._all() if a.get("status") in ACTIVE), None)

    def jobs_running(self) -> int:
        """Work a restart of the app would break: jobs a worker is transcribing (incl. ones the runner has just
        picked and not yet marked running), link imports still downloading (`fetching`) and documents being
        generated. Queued jobs survive a restart, so they never block."""
        ids = {r["id"] for r in self.db.all("SELECT id FROM jobs WHERE status IN ('running', 'fetching')"
                                            " OR docs_status='running'")}
        active = getattr(self.runner, "active", None) or {}
        return len(ids | set(active.values()))

    def jobs_on(self, worker_id: str | None) -> int:
        """Jobs a worker is transcribing right now (the Restart / Stop guard)."""
        if not worker_id:
            return 0
        ids = {r["id"] for r in self.db.all("SELECT id FROM jobs WHERE status='running' AND worker_id=?", (worker_id,))}
        active = getattr(self.runner, "active", None) or {}
        if worker_id in active:
            ids.add(active[worker_id])
        # Live and dictation-preview sessions hold the worker too (A76): the sum only matters when it is not zero
        extra = self.sessions_on(worker_id) if self.sessions_on is not None else 0
        return len(ids) + extra

    def _gpu_row(self):
        return self.workers.db.one("SELECT * FROM workers WHERE kind='openai_compatible' AND url=?", (GPU_URL,))

    def stop_target(self, action: str) -> str | None:
        """The worker a Restart / Stop acts on: the local CUDA row (Linux) or the builtin This Mac row (Mac)."""
        row = self._gpu_row() if action in GPU_ACTIONS else self.workers.db.one("SELECT * FROM workers WHERE builtin=1")
        return row["id"] if row is not None else None

    def network_applying(self) -> bool:
        """A `wyoming_network` apply is queued or running (and the helper is alive to finish it): the queue holds
        new jobs back so none starts between the jobs-running check and the recreate. Never for longer than
        NETWORK_HOLD_MAX_SEC per action (logged once), so a stuck status can't starve the queue."""
        a = self.latest_network()
        if not (a and a.get("action") == "wyoming_network" and a.get("status") in ACTIVE and self.online()):
            return False
        first = self._hold_seen.setdefault(a["id"], time.monotonic())
        if time.monotonic() - first > NETWORK_HOLD_MAX_SEC:
            if a["id"] not in self._hold_released:
                self._hold_released.add(a["id"])
                log.warning("network action %s still %s after %d s: the job queue is released", a["id"],
                            a.get("status"), NETWORK_HOLD_MAX_SEC)
            return False
        return True

    def worker_action_applying(self) -> bool:
        """A Restart / Stop of the local worker is queued or running (and the helper is alive to finish it): the queue holds
        new jobs back, so none starts between the `jobs_running` check and the stop (A76). Same cap as the network hold."""
        a = next((x for x in self._all() if x.get("action") in STOPPING_ACTIONS and x.get("status") in ACTIVE), None)
        if a is None or not self.online():
            return False
        first = self._hold_seen.setdefault(a["id"], time.monotonic())
        if time.monotonic() - first > NETWORK_HOLD_MAX_SEC:
            if a["id"] not in self._hold_released:
                self._hold_released.add(a["id"])
                log.warning("worker action %s still %s after %d s: the job queue is released", a["id"],
                            a.get("status"), NETWORK_HOLD_MAX_SEC)
            return False
        return True

    def queue_held(self) -> bool:
        return self.network_applying() or self.worker_action_applying()

    def enabled_listener_ports(self) -> list[tuple[str, int]]:
        return [(r["id"], r["port"]) for r in self.db.all("SELECT id, port FROM wyoming_listeners WHERE enabled=1")]

    def fallback(self) -> dict | None:
        """run/helper/wyoming-fallback.json: the helper fell back to 127.0.0.1 because the saved address was gone."""
        f = _read_json(os.path.join(self.dir, "wyoming-fallback.json"))
        if not f or strict_ipv4(f.get("previous_bind")) is None:
            return None
        return {"previous_bind": f["previous_bind"], "at": f.get("at") if isinstance(f.get("at"), str) else None}

    # --- requests ---
    def _new_id(self) -> str:
        """A lower-case ULID that sorts after every action already on disk.

        `latest()` / `latest_dictate()` take the highest id as the newest action, but ulid() is only ordered to the
        millisecond (its 80 random bits are not): two requests in the same millisecond could sort the wrong way
        round, and the card then showed the previous action's steps (QA, G2-S1). So an id that would not sort after
        the newest known one is that id plus one.
        """
        aid = ulid().lower()
        newest = max([a["id"] for a in self._all()] + [self._last_id or ""])
        if aid <= newest:
            aid = _next_id(newest)
        self._last_id = aid
        return aid

    def _write_request(self, body: dict) -> None:
        os.makedirs(self.req_dir, exist_ok=True)
        tmp = os.path.join(self.req_dir, f".{body['id']}.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(body, f, separators=(",", ":"))
        os.replace(tmp, os.path.join(self.req_dir, f"{body['id']}.json"))

    def start(self, action: str, reuse_env: bool = False, force: bool = False) -> str:
        if action not in ACTIONS:
            raise HostError(422, f"action must be one of {', '.join(ACTIONS)}")
        if not self.online():
            raise HostError(503, "the host helper is offline (it starts with make up)")
        running = self.busy()
        if running:
            raise HostError(409, f"another action is running ({running['action']})")
        if (action in GPU_ACTIONS and self.platform() != "linux") or (action == "restart" and self.platform() != "darwin"):
            raise HostError(422, "not available on this machine")
        if action in STOPPING_ACTIONS and not force and self.jobs_on(self.stop_target(action)):
            raise HostError(409, "a job is running on this worker; stopping it now would break the job",
                            "jobs_running")
        aid = self._new_id()
        body = {"id": aid, "action": action}
        if action == "setup":
            body["reuse_env"] = bool(reuse_env)
        self._write_request(body)
        log.info("host action %s: %s%s", aid, action, " (reuse_env)" if body.get("reuse_env") else "")
        return aid

    def start_dictate(self, action: str, *, shortcuts: dict | None = None, autostart: bool | None = None,
                      remove_settings: bool = False, app_url: str | None = None,
                      mode: str | None = None, pane: str | None = None) -> str:
        """change 42i: queue one dictation installer action. Only the fields the helper understands are written.

        The payload is built here, field by field: nothing from the request is passed through by name, so a
        caller can never widen what the helper receives. `mode` (design #48 C2) is the shortcut owner — "hold" or
        "toggle" — and only for the two actions that write the chords.
        """
        if action not in DICTATE_ACTIONS:
            raise HostError(422, f"action must be one of {', '.join(DICTATE_FROM_API)}")
        if mode is not None and mode not in SHORTCUT_MODES:
            raise HostError(422, '"mode" must be "hold" or "toggle"')
        if pane is not None and pane not in SETTINGS_PANES:
            raise HostError(422, f'"pane" must be one of {", ".join(SETTINGS_PANES)}')
        if not self.online():
            raise HostError(503, "the host helper is offline (it starts with make up)")
        running = self.busy()
        if running:
            raise HostError(409, f"another action is running ({running['action']})")
        aid = self._new_id()
        body: dict = {"id": aid, "action": action}
        # `set_shortcuts` carries the pair only when the caller sent one (the API refuses it with neither a pair
        # nor a mode); `enable` carries shortcuts only when the caller sent them, because sending the defaults here
        # overwrote an installed chord (the installer then never reached its own migration). With no pair the
        # request leaves the key out and the installer keeps the installed chord — hidden entry, else the pair
        # remembered in shortcuts.json, else the defaults.
        if action in ("dictate_shortcuts", "dictate_enable") and shortcuts:
            body["shortcuts"] = {k: shortcuts[k] for k in ("dictate", "translate", "edit", "assistant") if shortcuts.get(k)}
        if action in ("dictate_enable", "dictate_shortcuts") and mode:
            body["mode"] = mode
        if action in ("dictate_enable", "dictate_autostart"):
            body["autostart"] = True if autostart is None else bool(autostart)
        if action == "dictate_uninstall":
            body["remove_settings"] = bool(remove_settings)     # default: keep the settings
        if action == "dictate_enable" and app_url:
            body["app_url"] = app_url
        if action == "dictate_open_settings" and pane:
            body["pane"] = pane                                  # P8 G2-S1 (macOS): the Privacy & Security pane
        self._write_request(body)
        log.info("dictation action %s: %s%s", aid, action, f" (mode {mode})" if mode else "")
        self._dictate_changed()
        return aid

    def start_network(self, mode: str, bind: str, ports: str, *, check_only: bool = False) -> str:
        """P10 MW3: queue `wyoming_network` (or its dry run). The API validated everything; these checks are the
        same fixed patterns the helper applies, so a caller can never widen what reaches the host. The request is
        exactly {id, action, mode, bind, ports}."""
        if mode not in NETWORK_MODES or strict_ipv4(bind) is None or not NETWORK_PORTS_RE.match(ports or ""):
            raise HostError(422, "invalid network settings", "invalid_request")
        if not self.online():
            raise HostError(503, "the host helper is offline (it starts with make up)", "helper_offline")
        running = self.busy()
        if running:
            raise HostError(409, f"another action is running ({running['action']})", "helper_busy")
        aid = self._new_id()
        action = "wyoming_network_check" if check_only else "wyoming_network"
        self._write_request({"id": aid, "action": action, "mode": mode, "bind": bind, "ports": ports})
        log.info("network action %s: %s (%s, ports %s)", aid, action, mode, ports)
        return aid

    # --- P10 MW3: wait-and-apply (owner default: waits for running jobs only) ---
    def network_pending(self) -> dict | None:
        return pending_view(self.db.get_setting(NETWORK_PENDING_KEY, None))

    def set_network_pending(self, mode: str, bind: str, port_from: int, port_to: int) -> dict:
        p = {"mode": mode, "bind": bind, "ports": {"from": port_from, "to": port_to}, "since": now_iso()}
        self.db.set_setting(NETWORK_PENDING_KEY, p)
        log.info("network change waits for %d running job(s)", self.jobs_running())
        return p

    def clear_network_pending(self) -> bool:
        had = self.network_pending() is not None
        self.db.set_setting(NETWORK_PENDING_KEY, None)
        return had

    def start_pending_network(self) -> str | None:
        """tick(): start the waiting change once no job runs and the helper is idle; exactly once (the setting is
        cleared in the same step the request is written). A refusal that can clear up (offline, busy) keeps it."""
        p = self.network_pending()
        if p is None or not self.online() or self.busy() is not None or self.jobs_running():
            return None
        # listeners enabled while it waited may sit outside the new range: hold it and say so in the pending state
        lo, hi = p["ports"]["from"], p["ports"]["to"]
        outside = sorted(lid for lid, port in self.enabled_listener_ports() if not lo <= port <= hi)
        blocked = {"code": "listeners_outside_range", "ids": outside} if outside else None
        if blocked != p.get("blocked"):
            raw = dict(self.db.get_setting(NETWORK_PENDING_KEY, None) or {})
            raw["blocked"] = blocked
            self.db.set_setting(NETWORK_PENDING_KEY, raw)
            if blocked:
                log.info("waiting network change held: %d listener(s) outside the new range", len(outside))
        if blocked:
            return None
        ports = f"{lo}-{hi}"
        try:
            aid = self.start_network(p["mode"], p["bind"], ports)
        except HostError as e:
            if e.status in (409, 503):
                return None
            log.warning("waiting network change dropped (%s)", e.code)
            self.clear_network_pending()
            return None
        self.clear_network_pending()
        log.info("network action %s: the waiting change started (no job running)", aid)
        return aid

    def action(self, aid: str) -> dict | None:
        if not ID_RE.match(aid or ""):
            return None
        a = self._status(aid) or self._queued(aid)
        if a is None or a.get("id") != aid:
            return None
        steps = [{"key": str(s.get("key")), "label": str(s.get("label")), "status": s.get("status")}
                 for s in a.get("steps") or [] if isinstance(s, dict)]
        return {"id": aid, "action": a.get("action"), "status": a.get("status"), "steps": steps,
                "error": _restart_hint(a.get("error"), self.platform()), "code": _code(a.get("code")),
                "params": params_view(a.get("params")), "log_tail": self._log_tail(aid)}

    def _log_tail(self, aid: str) -> str:
        path = os.path.join(self.dir, "logs", f"{aid}.log")
        try:
            with open(path, "rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(max(0, size - LOG_TAIL_BYTES))
                raw = f.read().decode("utf-8", "replace")
        except OSError:
            return ""
        return "\n".join(raw.splitlines()[-LOG_TAIL_LINES:])

    def cancel(self, aid: str) -> dict:
        a = self.action(aid)
        if a is None:
            raise HostError(404, "action not found")
        if a["status"] in TERMINAL:
            raise HostError(409, f"the action already finished ({a['status']})")
        if a["action"] == "wyoming_network" and a["status"] == "running":
            # the helper ignores it too: stopping half way would leave .env and the app disagreeing
            raise HostError(409, "a network change can't be stopped once it runs; it undoes itself if it fails",
                            "not_cancellable")
        if not self.online():
            raise HostError(503, "the host helper is offline (it starts with make up)")
        self._write_request({"id": self._new_id(), "action": "cancel", "target": aid})
        log.info("host action %s: cancel requested", aid)
        return a

    # --- change 42i: the dictation setup card ---
    def _dictate_changed(self) -> None:
        if self.change_fn is not None:
            self.change_fn("dictate")

    def _note_dictate(self) -> None:
        """#69: the helper wrote a new dictate.json, or the newest dictation action moved on (running, done, failed)."""
        act = self.latest_dictate()
        fp = (act and act["id"], act and act["status"], json.dumps(self.dictate_file(), sort_keys=True, default=str))
        prev, self._dictate_fp = self._dictate_fp, fp
        if prev is not None and prev != fp:
            self._dictate_changed()

    def dictate_file(self) -> dict:
        """run/helper/dictate.json, written by the helper from the host's own files (entry = source of truth)."""
        return _read_json(os.path.join(self.dir, "dictate.json")) or {}

    def dictate_state(self) -> dict:
        d = self.dictate_file()
        sc = d.get("shortcuts") if isinstance(d.get("shortcuts"), dict) else {}

        def s(v):
            return v if isinstance(v, str) and v else None

        target = d.get("translate_target")
        if not isinstance(target, str) or target not in TRANSLATE_TARGETS:
            target = DEFAULT_TRANSLATE_TARGET
        # Design #48 C2: the mode in force, whether hold is possible on this machine, who owns the chords now, and
        # the app's own listener health. All four are normalised: a helper from before C2 (or a half-written file)
        # publishes none of them, and the card must still get a truthful toggle install.
        mode = d.get("shortcut_mode")
        if mode not in SHORTCUT_MODES:
            mode = DEFAULT_SHORTCUT_MODE
        chords = {"dictate": s(sc.get("dictate")), "translate": s(sc.get("translate"))}
        if "edit" in sc:                              # P8.1 item 3: published only when the helper sends it
            chords["edit"] = s(sc.get("edit"))
        if "assistant" in sc:                         # P8.1 item 4: the same, for the fourth action
            chords["assistant"] = s(sc.get("assistant"))
        # The stored pair (31 Oct): `shortcuts` is the shortcut in force — a chord, or the app's single key on both
        # platforms — and the card's editor posts a *chord* back, which the Linux API refuses when the key in force
        # is a single key (`valid_chord("RightCtrl")` is false -> 422). So the helper also publishes `chords`, the
        # pair `shortcuts.json` stores. Additive and back-compatible: a helper from before the field (and the Mac
        # installer, which writes the single key into `chords.dictate` itself) sends none, and there the two are the
        # same fact — so `chords == shortcuts`, per key. A null stored chord stays null.
        raw = d.get("chords") if isinstance(d.get("chords"), dict) else sc
        stored = {"dictate": s(raw.get("dictate")), "translate": s(raw.get("translate"))}
        if "edit" in raw:
            stored["edit"] = s(raw.get("edit"))
        if "assistant" in raw:
            stored["assistant"] = s(raw.get("assistant"))
        owned = d.get("chords_owned")
        if owned not in CHORD_OWNERS:
            owned = ("listener" if mode == "hold"
                     else "kde" if (chords["dictate"] or chords["translate"]) else "none")
        lst = d.get("listener") if isinstance(d.get("listener"), dict) else {}
        state = lst.get("state")
        if state not in LISTENER_STATES:
            state = "off"
        devices = lst.get("devices")
        if not isinstance(devices, int) or isinstance(devices, bool) or devices < 0:
            devices = 0
        # P8 G2-S1 (macOS installer only; null from the Linux one): the app's own permission report — only while its
        # pid is the running app — the Command Line Tools, and the app's own Launch at login switch.
        perm = d.get("permissions") if isinstance(d.get("permissions"), dict) else None
        if perm is not None:
            def word(k):
                return perm.get(k) if perm.get(k) in PERMISSION_STATES else "unknown"
            perm = {"microphone": word("microphone"), "accessibility": word("accessibility"),
                    "input_monitoring": word("input_monitoring"),        # the app adds it; absent = unknown
                    "restart_needed": perm.get("restart_needed") is True}
        cleanup = d.get("cleanup") if isinstance(d.get("cleanup"), dict) else None
        if cleanup is not None:
            sec = cleanup.get("timeout_sec")
            ok = (cleanup.get("mode") in CLEANUP_MODES and cleanup.get("style") in CLEANUP_STYLES
                  and isinstance(sec, int) and not isinstance(sec, bool)
                  and CLEANUP_TIMEOUT_RANGE[0] <= sec <= CLEANUP_TIMEOUT_RANGE[1])
            cleanup = {"mode": cleanup["mode"], "style": cleanup["style"], "timeout_sec": sec} if ok else None

        def b(v):
            return v if isinstance(v, bool) else None

        return {"installed": bool(d.get("installed")), "version": s(d.get("version")),
                "running": bool(d.get("running")), "autostart": bool(d.get("autostart")),
                "shortcuts": chords,
                "chords": stored,
                "kde_ok": bool(d.get("kde_ok")), "kde_settings": bool(d.get("kde_settings")),
                "app_url": s(d.get("app_url")), "translate_target": target,
                "shortcut_mode": mode, "hold_available": bool(d.get("hold_available")),
                "chords_owned": owned,
                "listener": {"state": state, "devices": devices, "reason": s(lst.get("reason"))},
                "build": s(d.get("build")), "launch_at_login": b(d.get("launch_at_login")),
                "toolchain": b(d.get("toolchain")), "permissions": perm, "cleanup": cleanup}

    def action_view(self, a: dict) -> dict:
        """The compact action shape a card polls (no log tail): also /api/wyoming/network's `action`."""
        return self._action_view(a)

    def _action_view(self, a: dict) -> dict:
        """The compact action shape the card polls (no log tail)."""
        steps = [{"key": str(s.get("key")), "label": str(s.get("label")), "status": s.get("status")}
                 for s in a.get("steps") or [] if isinstance(s, dict)]
        out = {"id": a["id"], "action": a.get("action"), "status": a.get("status"), "steps": steps,
               "error": _restart_hint(a.get("error"), self.platform())}
        if a.get("action") in NETWORK_ACTIONS:        # P10 MW3 (the dictation card's shape stays as it was)
            out.update(code=_code(a.get("code")), params=params_view(a.get("params")))
        return out

    async def dictate(self) -> dict:
        """GET /api/dictate: the state of the local dictation app plus the latest installer action."""
        platform = self.platform()
        act = self.latest_dictate()
        return {"platform": platform,
                "helper": {"online": self.online()}, **self.dictate_state(),
                "action": self._action_view(act) if act else None}

    # --- the "This machine" card ---
    def mode(self) -> str:
        m = (self.host_file().get("mode") or "").strip().lower() or self.setup_mode
        if m not in ("full", "app-only"):
            m = "app-only" if self.health.setup().get("file_status") == "app-only" else "full"
        return m

    def mode_hint(self) -> str | None:
        """For HealthMonitor: SETUP_MODE as the helper last read it from .env (the app's env is from boot)."""
        m = (self.host_file().get("mode") or "").strip().lower()
        return m if m in ("full", "app-only") else None

    def _models(self, h: dict, probe: dict) -> list[dict]:
        health = probe.get("health") if probe.get("status") in ("ready", "busy", "model_missing") else None
        if health:
            return self.health.models(health)
        present = set(h.get("models_present") or [])
        return [{"key": k, "model_id": repo, "name": DISPLAY[k], "size_bytes": SIZES[k], "installed": repo in present,
                 "loaded": False, "download": None, "live_delay_sec": None} for k, repo in MODELS.items()]

    def _worker(self, b, probe: dict, h: dict, act: dict | None, online: bool, mode: str) -> dict:
        def out(state, detail):
            registered = state != "not_set_up" and b is not None and bool(b["enabled"])
            return {"state": state, "detail": detail, "worker_id": b["id"] if registered else None}

        if act and act["action"] == "setup" and act["status"] in ACTIVE:
            return out("setting_up", "setting up this Mac")
        st = probe.get("status")
        if b is not None and b["enabled"] and st in ("ready", "busy", "model_missing"):
            detail = {"ready": "ready", "busy": "busy", "model_missing": "model missing"}[st]
            return out("ready", detail + (" · default" if b["is_default"] else ""))
        if b is None or not b["enabled"]:
            return out("not_set_up", "not registered on this machine")
        if act and act["action"] in ("setup", "start") and act["status"] == "failed":
            return out("error", act.get("error") or f"{act['action']} failed")
        if mode == "app-only":
            return out("not_set_up", "app-only mode")
        if online and h:
            app_env = h.get("app_env") or {}
            env_ok = bool(app_env.get("ok")) if app_env.get("exists") else bool((h.get("existing_env") or {}).get("ok"))
            if not env_ok:
                return out("not_set_up", "no worker environment on this machine")
            running = self.worker_process()
            if running is None:
                running = bool(h.get("worker_running"))
            if running:
                return out("error", probe.get("error") or "the worker runs but doesn't answer")
            return out("stopped", "worker not running")
        if self.health.setup().get("status") in ("missing", "app-only"):
            return out("not_set_up", "worker not set up")
        return out("stopped", probe.get("error") or "worker not running")

    def _worker_linux(self, g, probe: dict, act: dict | None) -> dict:
        """A76: on Linux the worker is the local CUDA container (worker/cuda), not the Mac-only builtin row. The
        container's state comes from the helper's gpu.state; the row's probe says whether it answers."""
        def out(state, detail):
            registered = state != "not_set_up" and g is not None and bool(g["enabled"])
            return {"state": state, "detail": detail, "worker_id": g["id"] if registered else None}

        if act and act["action"] in ("start_gpu", "restart_gpu", "stop_gpu") and act["status"] in ACTIVE:
            return out("setting_up", {"start_gpu": "starting the GPU worker", "restart_gpu": "restarting the GPU worker",
                                      "stop_gpu": "stopping the GPU worker"}[act["action"]])
        st, gs = probe.get("status"), self.gpu_state()
        if g is not None and g["enabled"] and st in ("ready", "busy", "model_missing"):
            detail = {"ready": "ready", "busy": "busy", "model_missing": "model missing"}[st]
            return out("ready", detail + (" · default" if g["is_default"] else ""))
        if act and act["action"] in GPU_ACTIONS + ("start_gpu",) and act["status"] == "failed":
            return out("error", act.get("error") or f"{act['action']} failed")
        if gs == "running" and (g is None or not g["enabled"]):
            return out("setting_up", "the worker is starting · registering it")      # the container is up, the row is not yet
        if gs == "running":
            return out("error", probe.get("error") or "the worker runs but doesn't answer")
        if gs == "exited":
            return out("stopped", "worker not running")
        if gs is None and g is not None and g["enabled"]:        # no gpu.state yet (older helper): the row is all we know
            return out("stopped", probe.get("error") or "worker not running")
        return out("not_set_up", "no GPU worker on this machine")

    async def info(self) -> dict:
        h = self.host_file()
        online = self.online()
        b = self.workers.db.one("SELECT * FROM workers WHERE builtin=1")
        probe = await self.pool.probe(b) if b is not None else {}
        act = self.latest()
        if act:                                      # the worker cards show the error too
            act = {**act, "error": _restart_hint(act.get("error"), self.platform())}
        mode = self.mode()
        if self.platform() == "linux":
            g = self._gpu_row()
            worker = self._worker_linux(g, await self.pool.probe(g) if g is not None else {}, act)
        else:
            worker = self._worker(b, probe, h, act, online, mode)
        bh = probe.get("health") or {}
        lms = h.get("lmstudio") if isinstance(h.get("lmstudio"), dict) else None
        if lms is None:
            kind = bh.get("models_root_kind")
            lms = {"found": kind == "lmstudio", "path": bh.get("models_root") if kind == "lmstudio" else None}
        gpu = h.get("gpu") if isinstance(h.get("gpu"), dict) else None
        existing = h.get("existing_env") if isinstance(h.get("existing_env"), dict) else None
        return {
            "helper": {"online": online, "last_seen": _iso(self.last_seen())},
            "os": h.get("os"), "chip": h.get("chip") or bh.get("device"),
            "memory_bytes": h.get("memory_bytes") or bh.get("total_mem_bytes"),
            "platform": h.get("platform") if h.get("platform") in ("darwin", "linux") else "unknown",
            "lmstudio": {"found": bool(lms.get("found")), "path": lms.get("path")},
            "models": self._models(h, probe),
            "existing_env": {"path": existing.get("path"), "ok": bool(existing.get("ok"))} if existing else None,
            "gpu": {"vendor": gpu.get("vendor"), "name": gpu.get("name"), "docker_gpu": bool(gpu.get("docker_gpu"))}
            if gpu else None,
            "mode": mode,
            "worker": worker,
            "action": {"id": act["id"], "action": act["action"], "status": act["status"]} if act else None,
        }

    # --- outcomes: register / unregister This Mac ---
    def _enforce_platform(self) -> bool:
        """P7: host.json can appear after boot (the helper's first detect), so re-check the platform here.

        On Linux the builtin "This Mac" is a Mac-only MLX worker: it must not stay enabled or be the default.
        Returns True when it corrected the row.
        """
        if (self.host_file().get("platform") or "").strip().lower() != "linux":
            return False
        b = self.workers.db.one("SELECT id FROM workers WHERE builtin=1")
        if not self.workers.disable_builtin():
            return False
        if b is not None:
            self.pool.forget_probe(b["id"])
        log.info("this machine: linux detected, This Mac disabled")
        return True

    async def apply_outcomes(self) -> bool:
        applied = list(self.db.get_setting(APPLIED_KEY, []) or [])
        changed = self._enforce_platform()
        for a in self._all():
            if a.get("status") != "done" or a.get("action") not in ("setup", "uninstall", "start_gpu", "restart_gpu") or a["id"] in applied:
                continue
            try:
                if a["action"] == "setup":
                    await self._register()
                elif a["action"] == "uninstall":
                    await self._unregister()
                else:
                    await self._register_gpu()
            except Exception:
                log.exception("host action %s: could not apply %s", a["id"], a["action"])
                continue
            applied = (applied + [a["id"]])[-APPLIED_KEEP:]
            self.db.set_setting(APPLIED_KEY, applied)
            changed = True
        if changed:
            self.runner.notify()
            await self.health.refresh()
            self.health.publish()
        return changed

    async def _register(self) -> None:
        b = self.workers.db.one("SELECT * FROM workers WHERE builtin=1")
        if b is None:
            return
        if not b["enabled"]:
            self.workers.update(b["id"], {"enabled": True})
        default = self.workers.default()
        if default is not None and default["id"] != b["id"]:
            if (await self.pool.probe(default, force=True))["status"] != "ready":
                self.workers.set_default(b["id"])
                log.info("this machine: This Mac is the default worker (%s isn't ready)", default["name"])
        self.pool.forget_probe(b["id"])
        log.info("this machine: This Mac registered")

    async def _register_gpu(self) -> None:
        """P7: after the CUDA worker starts, register it as an OpenAI-compatible worker and prefer it.

        This is what makes the Linux setup self-contained: the app talks to its own `worker/cuda`
        container, not to an external checkout.
        """
        row = self.workers.db.one("SELECT * FROM workers WHERE kind='openai_compatible' AND url=?", (GPU_URL,))
        if row is None:
            row = self.workers.create(name=GPU_NAME, kind="openai_compatible", url=GPU_URL,
                                      model="large-v3-turbo", is_default=False)
            log.info("this machine: CUDA worker registered (%s)", GPU_URL)
        elif not row["enabled"]:
            self.workers.update(row["id"], {"enabled": True})
            row = self.workers.row(row["id"])
        # #50 S0: whichever branch ran, the row must carry the token the worker is about to require.
        self.workers.seed_local_cuda_token(self.worker_token)
        default = self.workers.default()
        if default is None or default["id"] != row["id"]:
            if default is None or default["builtin"] or not default["enabled"]:
                self.workers.set_default(row["id"])
                log.info("this machine: CUDA worker is the default worker")
            elif (await self.pool.probe(default, force=True))["status"] != "ready":
                self.workers.set_default(row["id"])
                log.info("this machine: CUDA worker is the default (%s isn't ready)", default["name"])
        self.pool.forget_probe(row["id"])

    async def _unregister(self) -> None:
        b = self.workers.db.one("SELECT * FROM workers WHERE builtin=1")
        if b is None:
            return
        if b["is_default"]:
            others = [r for r in self.workers.rows() if not r["builtin"] and r["enabled"]]
            ready = [r for r in others if (await self.pool.probe(r, force=True))["status"] == "ready"]
            pick = (ready or others or [None])[0]
            if pick is None:
                log.info("this machine: This Mac stays the default (no other worker)")
                self.pool.forget_probe(b["id"])
                return
            self.workers.set_default(pick["id"])
        self.workers.update(b["id"], {"enabled": False})
        self.pool.forget_probe(b["id"])
        log.info("this machine: This Mac unregistered")

    # --- background: apply outcomes, SSE `host` on changes ---
    async def tick(self) -> None:
        await self.apply_outcomes()
        self.start_pending_network()
        self._note_dictate()
        act = self.latest()
        key = (self.online(), act and act["id"], act and act["status"])
        if key != self._last_key:
            self._last_key = key
            self.broker.publish("host", await self.info())

    async def run_forever(self, every: float = 1.0) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("host helper loop error")
            await asyncio.sleep(every)
