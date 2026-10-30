#!/usr/bin/env python3
"""Hold to talk: a raw-stdlib evdev key listener for the Whisper Dictate Linux app (design #48, C1).

Why it exists
    A KDE global shortcut registered from a `.desktop` entry only ever reports the key *press*
    (KGlobalAccel has no "released" signal), so "hold the shortcut, speak, let go" cannot be built
    on top of it. Reading `/dev/input/event*` directly does deliver the release, because the kernel
    sends every key's make *and* break to every reader of the device.

What it deliberately is not
    * **No grab.** `EVIOCGRAB` (0x40044590) is never called: a grab would take the keys away from the
      focused window. Plain readers of an evdev fd do not consume anything, so the chord keys still
      reach the app the owner is typing in — and an ordinary `D` still types a `D`.
    * **No root, no systemd, no uinput, no udev rule, no new package, no second daemon.** It is a
      thread inside the running `whisper-dictate` process (one instance via the app's own socket),
      and it uses `struct`/`fcntl`/`select` only, never `python-evdev`.
    * **No GTK and no `dictate_core` import**, so `python3 -I` can load it on its own.

Permissions
    `/dev/input/event*` is `0660 root:input`; the owner's user is in the `input` group. That is a real
    grant — a process that can read evdev can see every keystroke of every app — so it is only ever
    attempted in `hold` mode, or in `toggle` mode when a single key is configured (KGlobalAccel cannot bind
    a lone modifier, so that key needs the listener in both modes).

The chord model (`ChordMatcher`)
    * Every chord key is tracked by a **global per-key refcount across devices**. This box really does
      report one physical keystroke on two interfaces (the NuPhy dongle on two event nodes, three Razer
      dongles that answer the keyboard test, and a `RustDesk UInput Keyboard`), so:
        - a press only counts on 0 → 1 holders,
        - a release only counts on 1 → 0.
    * A chord arms when every modifier group and the main key (the last chord element) are held, in any
      modifier order; left/right variants are one group, and `Alt` also matches AltGr (as KDE does).
    * The take ends on the **main key's** release only — a modifier coming up never stops a take.
    * Autorepeat (`value == 2`) is ignored unconditionally, and a chord is latched until every one of
      its keys is up, so holding the chord never re-fires. The latch is per chord: a modifier still held
      from the dictate take never blocks the translate chord.
    * `SYN_DROPPED` flushes the held state (the kernel lost events and our picture is a guess) and
      releases an active chord; a disappearing device (`ENODEV`) releases the chord it broke.

The lone key (#59 / L12)
    A modifier is not a chord: KGlobalAccel cannot bind one, so a single key is only ever heard here. Its
    rules are the Mac's (design #59), applied to the Linux keys the owner picked (Right Ctrl, Right Alt):
        - it counts **on its own only**: any other key while it is down makes it a combo member, and a
          combo never starts a take (Right Ctrl + C still copies). Only keys that could be part of a
          hold shortcut spoil it: a pointer button or a media key from the same keyboard/mouse dongles does
          not (W1 — a mouse click used to drop a live take);
        - **Hold** (the default): after it has stayed down alone for `LONE_HOLD_MIN` the take opens; coming
          up ends it; a combo after that drops the take (`release` with reason `combo`);
        - **Press**: down and up alone within `LONE_TAP_MAX` is a tap — the app starts or stops the take;
        - key repeat is ignored like every other key, and the per-chord latch applies while it is down;
        - a lost key-up cannot leave it dead (W2): a second down from a device that still "holds" the key
          means the up was lost, and an entry older than the longest take (`take_limit` + a margin) or a
          spoiled entry with no live take is healed on the tick.
    The matcher needs a clock for those two windows, so it takes one (`clock=`, `time.monotonic` by
    default): the listener passes the same clock to `recover()`, which is the tick that opens a hold.
"""
import dataclasses
import errno
import fcntl
import glob
import os
import select
import struct
import sys
import threading
import time

DEVICE_DIR = "/dev/input"

# include/uapi/linux/input-event-codes.h (also /usr/include/linux/input-event-codes.h)
EV_SYN = 0x00
EV_KEY = 0x01
SYN_DROPPED = 0x03
KEY_MAX = 0x2FF
KEY_CNT = KEY_MAX + 1
EV_CNT = 0x20

# struct input_event: struct timeval (two longs) + __u16 type + __u16 code + __s32 value.
# 24 bytes on x86-64, 16 on a 32-bit build, so the size is computed, never hardcoded.
EVENT_FORMAT = "llHHi"
EVENT_SIZE = struct.calcsize(EVENT_FORMAT)

_KEY_BIT_LEN = (KEY_CNT + 7) // 8          # EVIOCGBIT(EV_KEY, …): one bit per key code
_EV_BIT_LEN = (EV_CNT + 7) // 8
_NAME_LEN = 256

_IOC_READ = 2
_IOC_WRITE = 1


def _ioc(direction: int, kind: str, nr: int, size: int) -> int:
    return (direction << 30) | (size << 16) | (ord(kind) << 8) | nr


EVIOCGVERSION = _ioc(_IOC_READ, "E", 0x01, 4)          # _IOR('E', 0x01, int)
EVIOCGNAME = _ioc(_IOC_READ, "E", 0x06, _NAME_LEN)     # _IOC(_IOC_READ, 'E', 0x06, len)
EVIOCGRAB = _ioc(_IOC_WRITE, "E", 0x90, 4)             # 0x40044590 — NEVER used here, see the module doc


def eviocgbit(ev: int, size: int) -> int:
    """EVIOCGBIT(ev, size): the capability bits of one event type."""
    return _ioc(_IOC_READ, "E", 0x20 + ev, size)


# --------------------------------------------------------------------------- key codes
# Canonical names, exactly what `dictate_core.parse_chord` returns: modifiers first, one key last.
# Left/right variants of a modifier are one group (2-tuple), because either one arms the chord.
KEYCODES = {
    # modifiers
    "Meta": (125, 126),           # KEY_LEFTMETA, KEY_RIGHTMETA
    "Ctrl": (29, 97),             # KEY_LEFTCTRL, KEY_RIGHTCTRL
    "Alt": (56, 100),             # KEY_LEFTALT, KEY_RIGHTALT — AltGr matches Alt, as it does in KDE
    "Shift": (42, 54),            # KEY_LEFTSHIFT, KEY_RIGHTSHIFT
    # letters
    "Q": (16,), "W": (17,), "E": (18,), "R": (19,), "T": (20,), "Y": (21,), "U": (22,),
    "I": (23,), "O": (24,), "P": (25,), "A": (30,), "S": (31,), "D": (32,), "F": (33,),
    "G": (34,), "H": (35,), "J": (36,), "K": (37,), "L": (38,), "Z": (44,), "X": (45,),
    "C": (46,), "V": (47,), "B": (48,), "N": (49,), "M": (50,),
    # digits
    "1": (2,), "2": (3,), "3": (4,), "4": (5,), "5": (6,), "6": (7,), "7": (8,), "8": (9,),
    "9": (10,), "0": (11,),
    # punctuation `parse_chord` accepts as a single printable character
    "-": (12,), "=": (13,), "[": (26,), "]": (27,), ";": (39,), "'": (40,), "`": (41,),
    "\\": (43,), ",": (51,), ".": (52,), "/": (53,),
    # function keys (F11/F12 are not adjacent to F10 in the table)
    "F1": (59,), "F2": (60,), "F3": (61,), "F4": (62,), "F5": (63,), "F6": (64,),
    "F7": (65,), "F8": (66,), "F9": (67,), "F10": (68,), "F11": (87,), "F12": (88,),
    "F13": (183,), "F14": (184,), "F15": (185,), "F16": (186,), "F17": (187,), "F18": (188,),
    "F19": (189,), "F20": (190,), "F21": (191,), "F22": (192,), "F23": (193,), "F24": (194,),
    # named keys, as `parse_chord` spells them
    "Space": (57,), "Tab": (15,), "Escape": (1,), "Enter": (28,), "Backspace": (14,),
    "Delete": (111,), "Insert": (110,), "Home": (102,), "End": (107,), "PageUp": (104,),
    "PageDown": (109,), "Up": (103,), "Down": (108,), "Left": (105,), "Right": (106,),
    "Print": (99,),               # KEY_SYSRQ
    "Pause": (119,), "ScrollLock": (70,), "CapsLock": (58,), "Menu": (139,),
    "Mediaplay": (164,), "Medianext": (163,), "Mediaprev": (165,), "Mediastop": (166,),
    "Volumeup": (115,), "Volumedown": (114,), "Mute": (113,),
    # lone keys (#59 / L12): the right-hand key only — a single-key shortcut is `RightCtrl`, not `Ctrl`.
    # `parse_chord` emits these spellings; the Mac shares `RightMeta`/`RightAlt` (dictate/testdata/single-keys.json).
    "RightCtrl": (97,), "RightAlt": (100,), "RightMeta": (126,),
}

MODIFIERS = frozenset({"Meta", "Ctrl", "Alt", "Shift"})
# The single keys this listener can hear on their own (a lone modifier, a modifier *group* can never match one).
LONE_KEYS = frozenset({"RightCtrl", "RightAlt", "RightMeta"})
LONE_HOLD_MIN = 0.25      # Hold: down and alone this long before the mic opens (Mac #59 LoneKeyDetector.holdMinimum)
LONE_TAP_MAX = 0.5        # Press: down → up within this, alone, is a tap (Mac #59 LoneKeyDetector.tapWindow)
# A lone key whose key-up never arrived — a dropped event, or one interface of the keyboard sending the down and
# another the up — is healed this long after the longest take it could have opened, so it cannot stay dead until
# SYN_DROPPED or a restart (L12 review, W2).
LONE_HEAL_MARGIN = 10.0
MAX_TAKE_SECONDS = 300.0  # dictate_core's DEFAULTS["MAX_SECONDS"], repeated so this module stands alone
# Keys that are never "another key" for the lone-key rule: pointer buttons (BTN_*, 256–351) and the media /
# HID-consumer block a keyboard also reports (mute/volume/power, the calculator-internet-transport run, brightness,
# mic mute). A hold shortcut can never use one as its key, so a mouse click or a volume key must not take a live
# take away (L12 review, W1). `KEY_MENU` (139) stays a real key and is deliberately outside the ranges.
NOT_COMBO_RANGES = ((113, 117), (140, 183), (224, 242), (256, 352))

_CODE_NAMES = {}
for _name, _codes in KEYCODES.items():
    for _code in _codes:
        _CODE_NAMES.setdefault(_code, _name)
del _name, _codes, _code


def code_name(code: int) -> str:
    """`D`, `Ctrl`, `KEY_174` — for the probe's log lines only."""
    return _CODE_NAMES.get(code, f"KEY_{code}")


def chord_codes(chord):
    """`("Meta", "Alt", "D")` → `(frozenset, frozenset)` of key codes, modifiers first, key last."""
    names = _names(chord)
    if not names:
        raise ValueError("a hold shortcut needs at least one key")
    key = names[-1]
    if key in MODIFIERS:
        raise ValueError(f"{key} is a modifier: a hold shortcut needs one other key")
    groups = []
    for name in names[:-1]:
        if name not in MODIFIERS:
            raise ValueError(f"{name!r} is not a modifier: the key must come last")
        groups.append(frozenset(_codes_for(name)))
    groups.append(frozenset(_codes_for(key)))
    return tuple(groups)


def _names(chord) -> tuple:
    """A binding's element names: a chord tuple, or one lone key's name as a bare string."""
    return (chord,) if isinstance(chord, str) else tuple(chord)


def is_lone_key(name) -> bool:
    return str(name) in LONE_KEYS


def is_lone_chord(chord) -> bool:
    """True for a lone key's binding — one element, and that element is a lone key."""
    names = _names(chord)
    return len(names) == 1 and is_lone_key(names[0])


def can_join_combo(code: int) -> bool:
    """True for a key that could be part of a hold shortcut: letters, digits, modifiers, function keys, arrows.

    Pointer buttons and the media/consumer keys this box also reports on its keyboard interfaces are read from
    the same devices but can never be a shortcut's key, so pressing one must not spoil a lone key's take.
    """
    return not any(low <= code < high for low, high in NOT_COMBO_RANGES)


def _codes_for(name: str) -> tuple:
    try:
        return KEYCODES[name]
    except KeyError:
        raise ValueError(
            f"{name!r} has no Linux key code: hold mode cannot use this shortcut") from None


# --------------------------------------------------------------------------- pure matching
@dataclasses.dataclass(frozen=True)
class Event:
    """One thing the matcher decided: a take should `press` (start) or `release` (stop)."""
    kind: str          # "press" | "release"
    name: str          # which binding: "dictate" | "translate"
    # press: "chord" (a key combination) · "key" (a lone key held) · "tap" (a lone key tapped, Press mode)
    # release: key-up | missed-up | syn-dropped | enod | listener-stopped | combo
    reason: str = ""


class ChordMatcher:
    """The shortcut state machine. Pure: no I/O, no GTK — only the clock it is given (see the module doc)."""

    def __init__(self, bindings, mode: str = "hold", clock=None, take_limit=None):
        raw = {str(name): chord for name, chord in dict(bindings).items()}
        self.bindings = {name: chord_codes(chord) for name, chord in raw.items()}
        if not self.bindings:
            raise ValueError("hold mode needs at least one shortcut")
        self.mode = "toggle" if str(mode) == "toggle" else "hold"
        self.clock = clock or time.monotonic
        # How long a lone entry may be "down" before it is a lost key-up: the longest take it could have opened
        # (`take_limit`, the app's MAX_SECONDS — 0/None means the app sets no limit, so `inf`) plus a margin.
        limit = MAX_TAKE_SECONDS if take_limit is None else float(take_limit)
        self.lone_heal_after = float("inf") if limit <= 0 else limit + LONE_HEAL_MARGIN
        # A lone key has its own rule set (alone, or nothing), so it never goes through `_match`.
        self.lone = {name for name, chord in raw.items() if is_lone_chord(chord)}
        # A more specific chord wins when two of them are held at once (Meta+D vs Ctrl+Meta+D).
        self._order = sorted(self.bindings,
                             key=lambda name: (-len(self.bindings[name]), list(self.bindings).index(name)))
        self.held = {}          # key code -> set of device ids holding it
        self.active = None      # the binding whose main key is down
        self._latched = set()   # bindings that fired and whose keys are not all up yet
        # The lone key that is down right now: its binding, code, when it went down, whether nothing has
        # interfered with it yet, and whether Hold mode already opened the take for it.
        self._lone = None
        self._lone_code = 0
        self._lone_at = 0.0
        self._lone_clean = False
        self._lone_fired = False

    # -- input -------------------------------------------------------------------
    def feed(self, device, ev_type: int, code: int, value: int):
        """One raw evdev event: the events it produced (usually none)."""
        if ev_type == EV_SYN:
            return self.syn_dropped() if code == SYN_DROPPED else []
        if ev_type != EV_KEY:
            return []
        if value == 2:                     # autorepeat: the key never went up
            return []
        if value == 1:
            return self.press(device, code)
        if value == 0:
            return self.release(device, code)
        return []

    def press(self, device, code: int):
        events = self._heal_lone(self.clock())     # before this press joins `held`: a heal drops phantom holders
        holders = self.held.setdefault(code, set())
        if device in holders and self._lone is not None and code == self._lone_code:
            # One device cannot send a second down for a key it is still holding, so the lone key's up was
            # lost (W2): end the take it keeps open, forget the phantom holders and let this press count as a
            # new one, instead of leaving the key dead until a restart.
            if self.active == self._lone:
                events.append(Event("release", self._lone, "missed-up"))
                self.active = None
            self._clear_lone()
            holders.clear()
        elif holders:
            # The same key again through another interface of one keyboard: not a second press (its key-up is
            # still counted, so the last one up is what ends a take).
            holders.add(device)
            return events
        holders.add(device)
        if self._lone is not None:
            # Something else went down while the lone key was held: it is a combo member, not a shortcut.
            if self._spoils_lone(code):
                events += self._spoil_lone()
        else:
            lone_name = self._lone_binding(code)
            if lone_name is not None and self._alone(code):
                self._lone_down(lone_name, code)
        name = self._match()
        if name is None:
            return events
        self.active = name
        self._latched.add(name)
        return events + [Event("press", name, "chord")]

    def release(self, device, code: int):
        holders = self.held.get(code)
        if holders is not None:
            holders.discard(device)
            if not holders:
                del self.held[code]
        events = []
        if self._lone is not None and code == self._lone_code and not self.held.get(code):
            events += self._release_lone()
        if self.active is not None and self.active not in self.lone \
                and code in self.bindings[self.active][-1] and not self.held.get(code):
            events.append(Event("release", self.active, "key-up"))
            self.active = None
        self._unlatch_if_up()
        return events

    def drop(self, device):
        """A device vanished: forget everything it held, and release the chord it broke."""
        for code in list(self.held):
            self.held[code].discard(device)
            if not self.held[code]:
                del self.held[code]
        events = []
        if self.active is not None and not self._armed(self.active):
            events.append(Event("release", self.active, "enod"))
            self.active = None
        self._forget_lone_if_up()
        self._unlatch_if_up()
        return events

    def syn_dropped(self):
        """The kernel dropped events: nothing we think is held can be trusted."""
        events = []
        if self.active is not None:
            events.append(Event("release", self.active, "syn-dropped"))
            self.active = None
        self.held.clear()
        self._latched.clear()
        self._clear_lone()
        return events

    def recover(self, now=None):
        """A tick: open a lone key's hold, and catch a key-up the kernel never gave us.

        `now` is on the same clock the matcher was built with (`clock=`); the listener passes the value it
        already read so a tick never reads the clock twice.
        """
        now = self.clock() if now is None else float(now)
        events = self._heal_lone(now)
        if (self.mode == "hold" and self._lone is not None and self._lone_clean
                and not self._lone_fired and now - self._lone_at >= LONE_HOLD_MIN):
            # Held alone long enough to be a hold, not the first half of a combo: open the take now.
            self._lone_fired = True
            self.active = self._lone
            self._latched.add(self._lone)
            events.append(Event("press", self._lone, "key"))
        if self.active is not None and not self._down(self.bindings[self.active][-1]):
            # Only the main key's release ends a take (a modifier's never does), so that is the one
            # missing key-up worth re-deriving here.
            events.append(Event("release", self.active, "missed-up"))
            self.active = None
        self._forget_lone_if_up()
        self._unlatch_if_up()
        return events

    def pending_timeout(self, now=None) -> float:
        """Seconds until the lone key's next deadline; `inf` when nothing is pending (the listener's select cap)."""
        if self.mode != "hold" or self._lone is None or self._lone_fired or not self._lone_clean:
            return float("inf")
        now = self.clock() if now is None else float(now)
        return max(0.0, self._lone_at + LONE_HOLD_MIN - now)

    # -- the lone key ------------------------------------------------------------
    def _lone_binding(self, code: int):
        """The lone binding whose key is this code (a lone key maps to exactly one code)."""
        for name in self.lone:
            if code in self.bindings[name][-1]:
                return name
        return None

    def _lone_down(self, name: str, code: int) -> None:
        """The lone key went down alone: Hold arms it (the tick opens the take), Press waits for the tap."""
        self._lone = name
        self._lone_code = code
        self._lone_at = self.clock()
        self._lone_clean = True
        self._lone_fired = False

    def _spoil_lone(self):
        """Another key while the lone key is down: drop the take it opened, or stay silent if none did."""
        if self._lone is None or not self._lone_clean:
            return []
        name = self._lone
        self._lone_clean = False
        if not self._lone_fired:
            return []                      # a combo before the hold delay opened nothing: nothing to drop
        self._lone_fired = False
        if self.active == name:
            self.active = None
        return [Event("release", name, "combo")]

    def _spoils_lone(self, code: int) -> bool:
        """Whether this press makes the lone key a combo member.

        A pointer button or a media key does not (it cannot be a hold shortcut's key, W1) — unless the owner
        really bound it in a chord, in which case that chord is what they meant to press.
        """
        if can_join_combo(code):
            return True
        return any(code in group for groups in self.bindings.values() for group in groups)

    def _alone(self, code: int) -> bool:
        """True when no *other* key that could form a combo is down (a held mouse button is not one)."""
        return all(other == code or not can_join_combo(other) for other in self.held)

    def _heal_lone(self, now: float):
        """Self-heal a lone key whose key-up never came, so one lost event cannot keep the key dead.

        Two bounded cases (L12 review, W2):
        * **spoiled and no take live** — the entry only blocked a retake it cannot unblock itself, so clear it;
        * **down longer than the longest take plus a margin** — the release was lost: release the take (if it is
          still ours) and forget the phantom holders, so the next press counts as a fresh one.

        The second is what a keyboard reporting one keystroke on several interfaces needs: its up can arrive on
        one node and not the other, and the refcount would otherwise keep the key "held" for ever.
        """
        if self._lone is None:
            return []
        name, code = self._lone, self._lone_code
        if not self._lone_clean and self.active != name:
            self._clear_lone()
            self.held.pop(code, None)
            self._unlatch_if_up()
            return []
        if now - self._lone_at <= self.lone_heal_after:
            return []
        events = []
        if self.active == name:
            events.append(Event("release", name, "missed-up"))
            self.active = None
        self._clear_lone()
        self.held.pop(code, None)              # its key-up is lost: the remaining holders are phantoms
        self._unlatch_if_up()
        return events

    def _release_lone(self):
        """The lone key came up: a Hold ends the take (or was too short), a Press makes it a tap."""
        name, clean, fired = self._lone, self._lone_clean, self._lone_fired
        held_for = max(0.0, self.clock() - self._lone_at)
        self._clear_lone()
        if self.mode == "toggle":
            if clean and held_for <= LONE_TAP_MAX:
                return [Event("press", name, "tap")]    # the app owns start/stop for a tap
            return []
        if not clean or not fired:
            return []                                  # a combo was already reported, or the hold was too short
        if self.active == name:
            self.active = None
        return [Event("release", name, "key-up")]

    def _forget_lone_if_up(self):
        """A lone key whose key-up never arrived must not stay armed for ever."""
        if self._lone is not None and not self.held.get(self._lone_code):
            self._clear_lone()

    def _clear_lone(self) -> None:
        self._lone = None
        self._lone_code = 0
        self._lone_at = 0.0
        self._lone_clean = False
        self._lone_fired = False

    # -- state -------------------------------------------------------------------
    def _down(self, group) -> bool:
        return any(self.held.get(code) for code in group)

    def _armed(self, name: str) -> bool:
        return all(self._down(group) for group in self.bindings[name])

    def _match(self):
        """The binding this key-press arms, skipping any chord that has not been let go of yet.

        The latch is **per chord**, not global: with Meta+Alt+D and Meta+Alt+T, a Meta still held from
        the dictate take must not stop the translate chord from firing. A lone key never matches here:
        it fires from its own rules (see the module doc).
        """
        for name in self._order:
            if name in self._latched or name in self.lone:
                continue
            if self._armed(name):
                return name
        return None

    def _unlatch_if_up(self):
        """A chord stays latched only while its MAIN key is down.

        The main key's release is what ends a take, so once it is up the chord must be able to fire again — even
        when a modifier's key-up was never delivered (a dropped event, a device that vanished without ENODEV).
        Requiring *every* key of the chord to be up let one missed modifier wedge that shortcut until the app
        restarted (owner-reported, 2026-10-29). A single physical press still fires once: a second interface of the
        same keyboard re-pressing the key is one press (`held`), and while the main key is down the latch holds.
        """
        if not self._latched:
            return
        self._latched = {name for name in self._latched
                         if self._down(self.bindings[name][-1])}


# --------------------------------------------------------------------------- ioctl seams
# Module-level so a test can replace them: every real device is opened through these and nothing else.
def _open(path: str, flags: int) -> int:
    return os.open(path, flags)


def _ioctl(fd: int, request: int, buffer):
    fcntl.ioctl(fd, request, buffer, True)
    return buffer


def _read(fd: int, size: int) -> bytes:
    return os.read(fd, size)


def _glob(pattern: str):
    return sorted(glob.glob(pattern))


class EvdevError(Exception):
    """Starting the listener failed. `kind` is "no-permission", "no-keyboard" or "failed"."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


@dataclasses.dataclass
class Device:
    path: str
    name: str
    fd: int


def _bits(fd: int, request: int, size: int) -> bytes:
    buffer = bytearray(size)
    _ioctl(fd, request, buffer)
    return bytes(buffer)


def _has(bits: bytes, code: int) -> bool:
    return code >> 3 < len(bits) and bool(bits[code >> 3] & (1 << (code & 7)))


def _device_name(fd: int) -> str:
    buffer = bytearray(_NAME_LEN)
    _ioctl(fd, EVIOCGNAME, buffer)
    return bytes(buffer).split(b"\0", 1)[0].decode("utf-8", "replace") or "keyboard"


def _version(fd: int) -> int:
    return struct.unpack("i", _bits(fd, EVIOCGVERSION, 4))[0]


def is_keyboard(fd: int) -> bool:
    """EV_KEY capability plus the usual three: KEY_A, KEY_Z and KEY_ENTER.

    Not perfect — three Razer mouse dongles and a RustDesk virtual keyboard pass too — which is why
    the matcher dedupes a keystroke across devices instead of trusting a single "the keyboard".
    """
    events = _bits(fd, eviocgbit(0, _EV_BIT_LEN), _EV_BIT_LEN)
    if not _has(events, EV_KEY):
        return False
    keys = _bits(fd, eviocgbit(EV_KEY, _KEY_BIT_LEN), _KEY_BIT_LEN)
    return _has(keys, KEYCODES["A"][0]) and _has(keys, KEYCODES["Z"][0]) \
        and _has(keys, KEYCODES["Enter"][0])


def open_keyboard(path: str):
    """(device, denied): the event node as a `Device` when it looks like a keyboard, else `(None, …)`.

    `denied` is True only when the node exists but this user may not read it — the caller turns that
    into the "add the user to the input group" sentence instead of "no keyboard here".
    """
    try:
        fd = _open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except PermissionError:
        return None, True
    except OSError:
        return None, False
    try:
        keyboard = is_keyboard(fd)
    except OSError:
        keyboard = False
    if not keyboard:
        _close(fd)
        return None, False
    try:
        name = _device_name(fd)
    except OSError:
        name = os.path.basename(path)
    return Device(path=path, name=name, fd=fd), False


def scan(directory: str = DEVICE_DIR):
    """(devices, reason): every readable keyboard in `directory`. Never grabs, never blocks.

    `reason` is "" when at least one device opened, else "no-permission" (something is there but the
    user cannot read it) or "no-keyboard".
    """
    paths = _glob(os.path.join(directory, "event*"))
    devices = []
    denied = 0
    for path in paths:
        device, was_denied = open_keyboard(path)
        denied += 1 if was_denied else 0
        if device is not None:
            devices.append(device)
    if devices:
        return devices, ""
    return [], ("no-permission" if denied else "no-keyboard")


def close_devices(devices) -> None:
    """Close every fd a `scan()` opened (the probe's enumeration path)."""
    for device in devices:
        _close(device.fd)


def _close(fd: int) -> None:
    try:
        os.close(fd)
    except OSError:
        pass


# --------------------------------------------------------------------------- the listener
class EvdevListener:
    """Reads `/dev/input` on one thread and hands the matcher's verdicts to `sink`.

    `bindings` is `{"dictate": ("Meta", "Alt", "D"), "translate": (...)}` — canonical names, exactly
    as `dictate_core.parse_chord` returns them; a lone key is `{"dictate": ("RightCtrl",)}` (`mode="toggle"`
    makes a lone key a tap, `"hold"` a press-and-release). `sink(events)` is called from this thread with a
    list of `Event`s; it must be quick (the app wraps it in `GLib.idle_add`). `raw`, when given, is called
    for every key event as `(device name, ev_type, code, value)` — the probe uses it, nothing else.
    """

    def __init__(self, bindings, sink, logger=None, device_dir: str = DEVICE_DIR,
                 tick: float = 0.5, rescan: float = 2.0, raw=None, mode: str = "hold", clock=None,
                 take_limit=None):
        self.matcher = ChordMatcher(bindings, mode=mode, clock=clock, take_limit=take_limit)
        self.sink = sink
        self.logger = logger or _no_log
        self.device_dir = device_dir
        self.tick = float(tick)                 # the recover() tick, and select()'s longest sleep
        self.rescan = float(rescan)             # how often the device list is re-read (hotplug)
        self.raw = raw
        self._devices = []
        self._buffers = {}
        self._stop = threading.Event()
        self._thread = None
        self._wake_r = None
        self._wake_w = None

    # -- lifecycle ---------------------------------------------------------------
    @property
    def device_count(self) -> int:
        return len(self._devices)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> int:
        """Open the keyboards and start the thread; returns the device count.

        Raises `EvdevError` with kind "no-permission"/"no-keyboard"/"failed" — the app turns that into
        `listener.json` so the card can explain it, and falls back to leaving the mode alone.
        """
        if self.running:
            return self.device_count
        if EVENT_SIZE not in (16, 24):
            raise EvdevError("failed", f"unexpected input_event size {EVENT_SIZE} on this build")
        devices, reason = scan(self.device_dir)
        if not devices:
            if reason == "no-permission":
                raise EvdevError(
                    "no-permission",
                    f"no permission to read a keyboard in {self.device_dir} — the user must be in the "
                    "input group (log out and back in after adding it)")
            raise EvdevError("failed", f"no keyboard device in {self.device_dir}")
        try:
            version = _version(devices[0].fd)
        except OSError:
            version = None
        if version is not None and (version >> 16) != 1:
            close_devices(devices)
            raise EvdevError("failed",
                             f"evdev protocol {version >> 16}.{version & 0xffff} is not 1.x")
        self._devices = devices
        self._buffers = {}
        self._wake_r, self._wake_w = os.pipe()
        os.set_blocking(self._wake_w, False)
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="dictate-evdev", daemon=True)
        self._thread.start()
        self.logger("hold: listening on " + ", ".join(device.name for device in devices))
        return len(devices)

    def stop(self) -> None:
        """Stop the thread (it wakes at once and joins within a second) and close every fd."""
        thread, self._thread = self._thread, None
        self._stop.set()
        if self._wake_w is not None:
            try:
                os.write(self._wake_w, b"\0")
            except OSError:
                pass
        if thread is not None and thread is not threading.current_thread():
            thread.join(1.0)
        for device in self._devices:
            _close(device.fd)
        self._devices = []
        self._buffers = {}
        wake_r, self._wake_r = self._wake_r, None
        wake_w, self._wake_w = self._wake_w, None
        for fd in (wake_r, wake_w):
            if fd is not None:
                _close(fd)

    # -- the thread --------------------------------------------------------------
    def _run(self):
        try:
            self._loop()
        except Exception as exc:                                   # noqa: BLE001 — report, never die dumb
            self.logger(f"hold: the key listener stopped ({exc.__class__.__name__}: {exc})")
            if self.matcher.active is not None:
                self._emit([Event("release", self.matcher.active, "listener-stopped")])

    def _loop(self):
        next_scan = time.monotonic() + self.rescan
        while not self._stop.is_set():
            fds = [device.fd for device in self._devices]
            if self._wake_r is not None:
                fds.append(self._wake_r)
            now = time.monotonic()
            # A lone key's hold deadline is a wake-up of its own: the 0.5 s tick must not be what decides
            # when a hold opens (and `select` must not sleep past it).
            timeout = max(0.0, min(self.tick, max(0.0, next_scan - now),
                                   self.matcher.pending_timeout(now)))
            try:
                ready, _, _ = select.select(fds, [], [], timeout)
            except OSError as exc:
                if exc.errno == errno.EINTR:
                    continue
                self.logger(f"hold: select failed ({exc.strerror or exc})")
                ready = []
            if self._stop.is_set():
                return
            if self._wake_r is not None and self._wake_r in ready:
                self._drain_wake()
            for device in list(self._devices):
                if device.fd in ready:
                    self._read_device(device)
            self._emit(self.matcher.recover(time.monotonic()))
            if time.monotonic() >= next_scan:
                next_scan = time.monotonic() + self.rescan
                self._rescan()

    def _drain_wake(self):
        if self._wake_r is None:
            return
        try:
            while _read(self._wake_r, 64):
                pass
        except OSError:
            pass

    def _read_device(self, device: Device):
        while True:
            try:
                chunk = _read(device.fd, EVENT_SIZE * 64)
            except OSError as exc:
                if exc.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                    return
                if exc.errno == errno.EINTR:
                    continue
                if exc.errno == errno.ENODEV:
                    self._drop_device(device)
                    return
                self.logger(f"hold: {device.name}: read failed ({exc.strerror or exc})")
                self._drop_device(device)
                return
            if not chunk:
                self._drop_device(device)          # EOF: the device is gone
                return
            self._parse(device, chunk)
            if len(chunk) < EVENT_SIZE * 64:
                return

    def _parse(self, device: Device, chunk: bytes):
        buffer = self._buffers.get(device.path, b"") + chunk
        events = []
        offset = 0
        while len(buffer) - offset >= EVENT_SIZE:
            _sec, _usec, ev_type, code, value = struct.unpack_from(EVENT_FORMAT, buffer, offset)
            offset += EVENT_SIZE
            if self.raw is not None and ev_type == EV_KEY:
                try:
                    self.raw(device.name, ev_type, code, value)
                except Exception as exc:                           # noqa: BLE001 — a probe, not the app
                    self.logger(f"hold: the raw sink failed ({exc.__class__.__name__}: {exc})")
            events.extend(self.matcher.feed(device.path, ev_type, code, value))
        self._buffers[device.path] = buffer[offset:]
        self._emit(events)

    def _emit(self, events):
        if not events:
            return
        try:
            self.sink(events)
        except Exception as exc:                                   # noqa: BLE001 — log, keep listening
            self.logger(f"hold: the event sink failed ({exc.__class__.__name__}: {exc})")

    def _drop_device(self, device: Device):
        if all(other.fd != device.fd for other in self._devices):
            return
        self.logger(f"hold: {device.name} went away")
        self._devices = [other for other in self._devices if other.fd != device.fd]
        self._buffers.pop(device.path, None)
        _close(device.fd)
        self._emit(self.matcher.drop(device.path))

    def _rescan(self):
        """Re-read the device list: only a path we do not already hold is opened and inspected.

        A 2 s tick must not open (and ioctl) every node on the machine just to learn nothing changed.
        """
        paths = set(_glob(os.path.join(self.device_dir, "event*")))
        for device in list(self._devices):
            if device.path not in paths:
                self._drop_device(device)
        known = {device.path for device in self._devices}
        for path in sorted(paths - known):
            device, _denied = open_keyboard(path)
            if device is None:
                continue
            self.logger(f"hold: {device.name} joined")
            self._devices.append(device)


def _no_log(_message: str) -> None:
    """The default logger: a pure module must not write anywhere on its own."""


# --------------------------------------------------------------------------- probe helper
def probe(seconds: float, bindings, stream=None, logger=None, device_dir: str = DEVICE_DIR,
          mode: str = "hold") -> int:
    """`--listener-probe`: print the devices, then every key the matcher sees. Never starts a take.

    `mode` is the configured mode (`shortcuts.json`): a single key is a tap in Press mode and a hold in Hold
    mode, so the probe's verdicts are the app's own (L12 review, S4/S5).
    """
    out = stream or sys.stdout
    log = logger or (lambda message: print(message, file=sys.stderr, flush=True))
    devices, reason = scan(device_dir)
    try:
        if not devices:
            print(f"whisper-dictate: no keyboard device in {device_dir} ({reason})", file=sys.stderr)
            return 1
        for device in devices:
            print(f"{device.path}  {device.name}", file=out)
    finally:
        close_devices(devices)
    if seconds <= 0:
        return 0

    def raw(device_name, _ev_type, code, value):
        word = {1: "down", 0: "up"}.get(value, "repeat")
        print(f"{device_name}: {code_name(code)} {word}", file=out, flush=True)

    def sink(events):
        for event in events:
            print(f"  => {event.kind} {event.name} ({event.reason})", file=out, flush=True)

    listener = EvdevListener(bindings, sink, logger=log, device_dir=device_dir, raw=raw, mode=mode)
    try:
        count = listener.start()
    except EvdevError as exc:
        print(f"whisper-dictate: {exc}", file=sys.stderr)
        return 1
    print(f"Listening on {count} keyboard(s) for {seconds:g}s — press your shortcut. "
          "Nothing is typed and no take starts; every key you press is printed.", file=out)
    try:
        time.sleep(seconds)
    except KeyboardInterrupt:
        pass
    finally:
        listener.stop()
    return 0
