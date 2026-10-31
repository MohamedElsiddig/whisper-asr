"""Idle unload per kind (MI, design #64n–p): the values, their defaults and their file. Pure — no GPU, no locks.

Three kinds, one timer each: `whisper` (every speech-to-text model, Whisper and Parakeet), `text` (the built-in
text model) and `tts` (the voice model's `llama-server` child). The wire value is an integer 1–1440 or the
string `"never"`; inside the worker `"never"` is `None` (never `inf`: that is not valid JSON).

Owner Q1 = A (2026-10-31): `"never"` only switches the idle timer off. Memory pressure (Whisper, the text model
or LM Studio needing the card) still unloads an idle model; that is the runtimes' business, not this module's.

The legacy `idle_unload_min` key is an alias of the whisper timer that keeps its old range (any number 0–1440,
0 = unload after every request) and has no `"never"`, so the whisper value may also be 0 or a fraction.

Defaults, in order: the saved file (`$DATA_DIR/idle.json`) → the env → the code defaults 5 / 5 / 30. Only kinds
the owner has set are in the file; the others keep following the env. `whisper_floor_min` (Live's keep-warm
floor) is transient and is never written.
"""
import json
import logging
import math
import os
import tempfile

log = logging.getLogger("asr-api.idle")

VERSION = 1
FILE_NAME = "idle.json"
NEVER = "never"
MAX_MIN = 24 * 60
KINDS = ("whisper", "text", "tts")
CODE_DEFAULTS = {"whisper": 5, "text": 5, "tts": 30}
ENV_NAMES = {"whisper": "WHISPER_IDLE_UNLOAD_MIN", "text": "TEXT_IDLE_UNLOAD_MIN", "tts": "TTS_IDLE_UNLOAD_MIN"}
KEYS = {"whisper_idle_unload_min": "whisper", "text_idle_unload_min": "text", "tts_idle_unload_min": "tts"}
FLOOR_KEY = "whisper_floor_min"
LEGACY_KEY = "idle_unload_min"
KNOWN_KEYS = (*KEYS, FLOOR_KEY, LEGACY_KEY)
# What the console offers (the app's GET /api/workers/{id}/idle publishes it; kept here so both read one list).
OPTIONS = (1, 2, 5, 10, 15, 30, 60, 120, 480, 1440, NEVER)


class InvalidIdle(ValueError):
    """A refused `/config` body: `400 {"error": "invalid_idle", "field"?, "detail"}`."""

    def __init__(self, detail: str, field: str | None = None):
        super().__init__(detail)
        self.field, self.detail = field, detail

    def payload(self) -> dict:
        out = {"error": "invalid_idle", "detail": self.detail}
        if self.field is not None:
            out["field"] = self.field
        return out


class NotSaved(OSError):
    """`idle.json` could not be written (`500 idle_not_saved`); nothing was applied."""


def _is_int(value) -> bool:
    """A real JSON integer: never a bool (True is an int in Python) and never a float such as 5.0."""
    return isinstance(value, int) and not isinstance(value, bool)


def parse_idle(value, field: str = "value") -> int | None:
    """An IdleValue → minutes, or None for `"never"`. Raises `InvalidIdle` for anything else."""
    if value == NEVER and isinstance(value, str):
        return None
    if not _is_int(value):
        raise InvalidIdle(f'{field} must be an integer from 1 to {MAX_MIN} or "never"', field)
    if not 1 <= value <= MAX_MIN:
        raise InvalidIdle(f"{field} must be between 1 and {MAX_MIN} minutes (or \"never\")", field)
    return value


def parse_floor(value, field: str = FLOOR_KEY) -> int:
    """Live's transient floor: an integer 0–1440 (0 clears it)."""
    if not _is_int(value) or not 0 <= value <= MAX_MIN:
        raise InvalidIdle(f"{field} must be an integer from 0 to {MAX_MIN}", field)
    return value


def parse_legacy(value, field: str = LEGACY_KEY) -> float:
    """The legacy whisper window: any number 0–1440 (0 = unload after every request). No `"never"`."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise InvalidIdle(f"{field} must be a number from 0 to {MAX_MIN}", field)
    if not 0 <= value <= MAX_MIN:
        raise InvalidIdle(f"{field} must be between 0 and {MAX_MIN}", field)
    return value


def _parse_stored(kind: str, value) -> float | None:
    """A value read back from `idle.json`. Whisper also accepts what the legacy key could have saved."""
    if kind == "whisper" and value != NEVER:
        return parse_legacy(value, kind)
    return parse_idle(value, kind)


def to_wire(minutes) -> int | float | str:
    """None → `"never"`; a whole number → int (so 5.0 reads `5`); a fraction stays a float."""
    if minutes is None:
        return NEVER
    return int(minutes) if float(minutes).is_integer() else float(minutes)


def env_default(kind: str, env=None) -> float | None:
    """The env value for `kind`, else the code default. text/tts: ≤ 0 means never (the runtimes' old rule)."""
    source = os.environ if env is None else env
    raw = (source.get(ENV_NAMES[kind]) or "").strip()
    fallback = CODE_DEFAULTS[kind]
    if not raw:
        return fallback
    try:
        value = float(raw)
    except ValueError:
        log.warning("%s=%r is not a number; using %s", ENV_NAMES[kind], raw, fallback)
        return fallback
    if not math.isfinite(value) or value > MAX_MIN:
        log.warning("%s=%r is out of range; using %s", ENV_NAMES[kind], raw, fallback)
        return fallback
    if kind == "whisper":
        if value < 0:
            log.warning("%s=%r is negative; using %s", ENV_NAMES[kind], raw, fallback)
            return fallback
        return value                       # 0 keeps "unload after every request"
    return None if value <= 0 else value


class IdleSettings:
    """What the owner saved, the defaults and the file. Holds no runtime state; the caller applies values."""

    def __init__(self, data_dir: str, env=None):
        self.path = os.path.join(data_dir, FILE_NAME)
        self.defaults = {kind: env_default(kind, env) for kind in KINDS}
        self.saved_values: dict[str, float | None] = {}
        self.saved = False

    def load(self) -> "IdleSettings":
        """Read `idle.json`. Missing → nothing saved. Unreadable/corrupt → logged, nothing saved (never raises)."""
        try:
            with open(self.path, encoding="utf-8") as fh:
                raw = json.load(fh)
        except FileNotFoundError:
            return self
        except (OSError, ValueError) as exc:
            log.warning("idle settings: %s is unreadable (%s); using the defaults", self.path, type(exc).__name__)
            return self
        if not isinstance(raw, dict):
            log.warning("idle settings: %s is not an object; using the defaults", self.path)
            return self
        values = {}
        for kind in KINDS:
            if kind not in raw:
                continue
            try:
                values[kind] = _parse_stored(kind, raw[kind])
            except InvalidIdle as exc:
                log.warning("idle settings: %s in %s is invalid (%s); using its default", kind, self.path,
                            exc.detail)
        self.saved_values = values
        self.saved = True
        return self

    def value(self, kind: str) -> float | None:
        """The setting in force for `kind`: saved, else the default."""
        return self.saved_values[kind] if kind in self.saved_values else self.defaults[kind]

    def save(self, changes: dict) -> None:
        """Merge `changes` ({kind: minutes|None}) into the file, atomically. Raises `NotSaved`; on failure the
        in-memory values are untouched, so the caller can refuse the whole request."""
        merged = {**self.saved_values, **changes}
        doc = {"version": VERSION, **{kind: to_wire(merged[kind]) for kind in KINDS if kind in merged}}
        folder = os.path.dirname(self.path) or "."
        tmp = None
        try:
            os.makedirs(folder, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".idle-", suffix=".tmp", dir=folder)
            os.fchmod(fd, 0o644)            # mkstemp makes 0600; match the other files in data/ (S1)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(doc, fh, indent=2)
                fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
            tmp = None
        except OSError as exc:
            raise NotSaved(f"{type(exc).__name__}: {exc}"[:300]) from exc
        finally:
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        self.saved_values = merged
        self.saved = True


def parse_config(body, unsupported: dict | None = None) -> tuple[dict, int | None, list[str]]:
    """Validate a whole `/config` body: `(changes {kind: minutes|None}, floor|None, ignored keys)`.

    All or nothing: the first bad key raises `InvalidIdle` before anything is returned. `unsupported` maps a kind
    to its reason; only `not_on_this_worker` refuses the key (a `runtime_missing` kind still keeps its timer).
    """
    if not isinstance(body, dict):
        raise InvalidIdle(f"expected a JSON object with one of {', '.join(KNOWN_KEYS)}")
    known = [key for key in body if key in KNOWN_KEYS]
    if not known:
        raise InvalidIdle(f"expected one of {', '.join(KNOWN_KEYS)}")
    if LEGACY_KEY in body and "whisper_idle_unload_min" in body:
        raise InvalidIdle("send whisper_idle_unload_min or the legacy idle_unload_min, not both", LEGACY_KEY)
    changes: dict[str, float | None] = {}
    floor = None
    for key in known:
        value = body[key]
        if key == FLOOR_KEY:
            floor = parse_floor(value)
        elif key == LEGACY_KEY:
            changes["whisper"] = parse_legacy(value)
        else:
            kind = KEYS[key]
            if (unsupported or {}).get(kind) == "not_on_this_worker":
                raise InvalidIdle("not_on_this_worker", key)
            changes[kind] = parse_idle(value, key)
    ignored = [key for key in body if key not in KNOWN_KEYS]
    return changes, floor, ignored


def effective(minutes, floor: int = 0) -> float | None:
    """The timer in force: None for never; else `max(floor, minutes)` while a floor is set."""
    if minutes is None:
        return None
    return max(float(floor), float(minutes)) if floor else float(minutes)


def kind_view(*, supported: bool, reason: str | None, minutes, default, loaded: bool, busy: bool,
              models: list[str], vram_mb: int | None, last_used_at: str | None, idle_for_s: float | None,
              effective_min: float | None, floor: int | None = None) -> dict:
    """One `/health` → `idle.kinds.<kind>` row. Plain JSON only: `"never"`, ints, null — never inf/NaN.

    `unloads_in_s` is null when nothing is loaded, while busy, or for never; 0 when due.
    """
    idle_s = None if not loaded or idle_for_s is None else max(0, int(idle_for_s))
    unloads_in = None
    if loaded and not busy and effective_min is not None and idle_s is not None:
        unloads_in = max(0, math.ceil(effective_min * 60 - float(idle_for_s)))
    row = {
        "supported": bool(supported),
        "reason": reason,
        "minutes": to_wire(minutes),
        "default": to_wire(default),
    }
    if floor is not None:
        row["floor"] = int(floor)
    row.update({
        "loaded": bool(loaded),
        "busy": bool(busy),
        "models": list(models),
        "vram_mb": int(vram_mb) if loaded and vram_mb is not None else None,
        "last_used_at": last_used_at if loaded else None,
        "idle_for_s": idle_s,
        "unloads_in_s": unloads_in,
    })
    return row
