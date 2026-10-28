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

from .ids import ulid
from .models import DISPLAY, MODELS, SIZES
from .workers import LOCAL_CUDA_NAME, LOCAL_CUDA_URL

log = logging.getLogger(__name__)

ACTIONS = ("detect", "setup", "start", "stop", "uninstall", "start_gpu")     # POST /api/host/actions
# change 42i (P8 · dictation setup card): the host-side installer for Whisper Dictate. These are helper actions
# too, but they are NOT exposed through POST /api/host/actions — the card talks to /api/dictate, and `info()`
# keeps reporting the worker action only.
DICTATE_ACTIONS = ("dictate_enable", "dictate_turn_off", "dictate_uninstall", "dictate_shortcuts",
                   "dictate_autostart", "dictate_open", "dictate_open_settings")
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
CHORD_OWNERS = ("listener", "kde", "none")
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


def valid_chord(value: object) -> bool:
    """A single safe key, or 1-4 modifiers from a fixed set (no duplicates) then exactly one final key; ≤ 40 chars.

    Mirrors worker/dictate-install.sh, which validates again before writing a .desktop file.
    """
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


def chord_error(value: object) -> str:
    """The 422 for a refused chord: the value, then the rule — the card shows this sentence verbatim."""
    return f"invalid shortcut: {value} — use {CHORD_RULE}"


# Owner decision 2026-10-27 (option A): Dictate and Translate may not share a chord. KDE keeps one grab per chord
# and silently drops the second registration, so a pair the owner believes is set leaves one key dead with no
# error anywhere — the app refuses the pair instead, and the installer refuses it too (defence in depth: a
# hand-written request bypasses this API). One sentence in one place, so every layer says the same thing.
CHORD_CLASH = "That combination is already used by Dictate/Translate — choose another."


def clash_error() -> str:
    """The 422 for two identical chords — verbatim, no value or rule appended: the card shows it as it is."""
    return CHORD_CLASH


def chord_key(value: str) -> str:
    """The comparison form of a chord: what KDE would actually grab, so two spellings of one chord compare equal.

    KGlobalAccel matches a grab by the key plus the modifier bits, so neither case (`F8`/`f8`, `Ctrl+d`/`Ctrl+D`)
    nor the order of the modifiers (`Ctrl+Meta+D`/`Meta+Ctrl+D`) tells two shortcuts apart. Whitespace around the
    chord is dropped first, exactly like the card's `chordKey`, so the three folds agree. Only call this with a
    chord that already passed `valid_chord`: it validates nothing, it only folds.
    """
    parts = value.strip().lower().split("+")
    if len(parts) == 1:
        return parts[0]
    return "+".join(sorted(parts[:-1]) + [parts[-1]])


def chords_clash(dictate: str, translate: str) -> bool:
    """True when both chords are the same shortcut (both must be present and valid)."""
    return chord_key(dictate) == chord_key(translate)


def canonical_chord(value: str) -> str:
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
    "start": ("start_worker",), "stop": ("stop_worker",), "uninstall": ("stop_worker", "remove_env"),
    "detect": ("detect",), "start_gpu": ("start_gpu",),
    # change 42i: dictation setup card — keys and labels are what the card renders, verbatim
    "dictate_enable": ("packages", "permission", "app", "menu_entry", "shortcuts", "autostart", "start"),
    "dictate_turn_off": ("stop", "shortcuts", "autostart"),
    "dictate_uninstall": ("stop", "app", "menu_entry", "shortcuts", "autostart", "settings"),
    "dictate_shortcuts": ("permission", "shortcuts"), "dictate_autostart": ("autostart",),
    "dictate_open": ("open_app",),
    "dictate_open_settings": ("open",),
}
LABELS = {"check_python": "Checking Python", "create_env": "Creating environment", "install": "Installing mlx-whisper",
          "start_worker": "Starting worker", "stop_worker": "Stopping worker", "remove_env": "Removing environment",
          "detect": "Detecting this machine", "start_gpu": "Starting GPU worker",
          "packages": "System packages", "permission": "Keyboard access",
          "app": "Whisper Dictate app", "menu_entry": "Application menu entry", "shortcuts": "Shortcuts",
          "autostart": "Autostart", "start": "Start", "stop": "Stop", "settings": "Settings",
          "open": "Keyboard settings", "open_app": "Open app"}
KNOWN = ACTIONS + DICTATE_ACTIONS
APPLIED_KEY = "host_applied_actions"
APPLIED_KEEP = 50


class HostError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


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
        return {"id": aid, "action": req["action"], "status": "queued",
                "steps": [{"key": k, "label": LABELS[k], "status": "pending"} for k in STEPS[req["action"]]],
                "error": None, "started_at": None, "finished_at": None}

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

    def busy(self) -> dict | None:
        return next((a for a in self._all() if a.get("status") in ACTIVE), None)

    # --- requests ---
    def _write_request(self, body: dict) -> None:
        os.makedirs(self.req_dir, exist_ok=True)
        tmp = os.path.join(self.req_dir, f".{body['id']}.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(body, f, separators=(",", ":"))
        os.replace(tmp, os.path.join(self.req_dir, f"{body['id']}.json"))

    def start(self, action: str, reuse_env: bool = False) -> str:
        if action not in ACTIONS:
            raise HostError(422, f"action must be one of {', '.join(ACTIONS)}")
        if not self.online():
            raise HostError(503, "the host helper is offline (it starts with make up)")
        running = self.busy()
        if running:
            raise HostError(409, f"another action is running ({running['action']})")
        aid = ulid().lower()
        body = {"id": aid, "action": action}
        if action == "setup":
            body["reuse_env"] = bool(reuse_env)
        self._write_request(body)
        log.info("host action %s: %s%s", aid, action, " (reuse_env)" if body.get("reuse_env") else "")
        return aid

    def start_dictate(self, action: str, *, shortcuts: dict | None = None, autostart: bool | None = None,
                      remove_settings: bool = False, app_url: str | None = None,
                      mode: str | None = None) -> str:
        """change 42i: queue one dictation installer action. Only the fields the helper understands are written.

        The payload is built here, field by field: nothing from the request is passed through by name, so a
        caller can never widen what the helper receives. `mode` (design #48 C2) is the shortcut owner — "hold" or
        "toggle" — and only for the two actions that write the chords.
        """
        if action not in DICTATE_ACTIONS:
            raise HostError(422, f"action must be one of {', '.join(DICTATE_FROM_API)}")
        if mode is not None and mode not in SHORTCUT_MODES:
            raise HostError(422, '"mode" must be "hold" or "toggle"')
        if not self.online():
            raise HostError(503, "the host helper is offline (it starts with make up)")
        running = self.busy()
        if running:
            raise HostError(409, f"another action is running ({running['action']})")
        aid = ulid().lower()
        body: dict = {"id": aid, "action": action}
        # `set_shortcuts` carries the pair only when the caller sent one (the API refuses it with neither a pair
        # nor a mode); `enable` carries shortcuts only when the caller sent them, because sending the defaults here
        # overwrote an installed chord (the installer then never reached its own migration). With no pair the
        # request leaves the key out and the installer keeps the installed chord — hidden entry, else the pair
        # remembered in shortcuts.json, else the defaults.
        if action in ("dictate_shortcuts", "dictate_enable") and shortcuts:
            body["shortcuts"] = {"dictate": shortcuts["dictate"], "translate": shortcuts["translate"]}
        if action in ("dictate_enable", "dictate_shortcuts") and mode:
            body["mode"] = mode
        if action in ("dictate_enable", "dictate_autostart"):
            body["autostart"] = True if autostart is None else bool(autostart)
        if action == "dictate_uninstall":
            body["remove_settings"] = bool(remove_settings)     # default: keep the settings
        if action == "dictate_enable" and app_url:
            body["app_url"] = app_url
        self._write_request(body)
        log.info("dictation action %s: %s%s", aid, action, f" (mode {mode})" if mode else "")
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
                "error": a.get("error"), "log_tail": self._log_tail(aid)}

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
        if not self.online():
            raise HostError(503, "the host helper is offline (it starts with make up)")
        self._write_request({"id": ulid().lower(), "action": "cancel", "target": aid})
        log.info("host action %s: cancel requested", aid)
        return a

    # --- change 42i: the dictation setup card ---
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
        return {"installed": bool(d.get("installed")), "version": s(d.get("version")),
                "running": bool(d.get("running")), "autostart": bool(d.get("autostart")),
                "shortcuts": chords,
                "kde_ok": bool(d.get("kde_ok")), "kde_settings": bool(d.get("kde_settings")),
                "app_url": s(d.get("app_url")), "translate_target": target,
                "shortcut_mode": mode, "hold_available": bool(d.get("hold_available")),
                "chords_owned": owned,
                "listener": {"state": state, "devices": devices, "reason": s(lst.get("reason"))}}

    def _action_view(self, a: dict) -> dict:
        """The compact action shape the card polls (no log tail)."""
        steps = [{"key": str(s.get("key")), "label": str(s.get("label")), "status": s.get("status")}
                 for s in a.get("steps") or [] if isinstance(s, dict)]
        return {"id": a["id"], "action": a.get("action"), "status": a.get("status"), "steps": steps,
                "error": a.get("error")}

    async def dictate(self) -> dict:
        """GET /api/dictate: the state of the local dictation app plus the latest installer action."""
        platform = self.host_file().get("platform")
        act = self.latest_dictate()
        return {"platform": platform if platform in ("darwin", "linux") else "unknown",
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

    async def info(self) -> dict:
        h = self.host_file()
        online = self.online()
        b = self.workers.db.one("SELECT * FROM workers WHERE builtin=1")
        probe = await self.pool.probe(b) if b is not None else {}
        act = self.latest()
        mode = self.mode()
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
            "worker": self._worker(b, probe, h, act, online, mode),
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
            if a.get("status") != "done" or a.get("action") not in ("setup", "uninstall", "start_gpu") or a["id"] in applied:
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
