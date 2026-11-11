"""change 42i (P8 · dictation setup card): /api/dictate with fake helper files — no real helper, nothing is
installed and the host's ~/.local, ~/.config or KDE menu are never touched."""
import json
import os
import time

import pytest


class FakeHost:
    """Writes what worker/host-helper.sh + worker/dictate-install.sh write into the helper dirs."""

    def __init__(self, settings):
        self.dir, self.req = settings.helper_dir, settings.helper_requests_dir
        for d in (self.dir, self.req, os.path.join(self.dir, "status"), os.path.join(self.dir, "logs")):
            os.makedirs(d, exist_ok=True)

    def alive(self, age=0.0):
        with open(os.path.join(self.dir, "alive"), "w") as f:
            f.write(str(int(time.time() - age)))

    def host(self, **over):
        data = {"platform": "linux", "os": "Ubuntu 24.04.1 LTS", "chip": "AMD Ryzen 9", "memory_bytes": 1,
                "lmstudio": {"found": False, "path": None}, "models_root": "/m", "models_present": [],
                "existing_env": None, "app_env": {"path": "/app/.worker-env", "exists": False, "ok": False},
                "env": "", "mode": "app-only", "worker_running": False, "apple_silicon": False, "gpu": None,
                "detected_at": "2026-10-24T14:00:00Z", **over}
        with open(os.path.join(self.dir, "host.json"), "w") as f:
            json.dump(data, f)

    def dictate(self, **state):
        data = {"installed": False, "version": None, "running": False, "autostart": False,
                "shortcuts": {"dictate": None, "translate": None}, "kde_ok": True, "app_url": None,
                "detected_at": "2026-10-24T14:00:00Z", **state}
        with open(os.path.join(self.dir, "dictate.json"), "w") as f:
            json.dump(data, f)

    def status(self, aid, action, status, steps=None, error=None):
        from whisper_app.host import LABELS, STEPS
        keys = STEPS[action]
        steps = steps or {k: "done" if status == "done" else "pending" for k in keys}
        with open(os.path.join(self.dir, "status", f"{aid}.json"), "w") as f:
            json.dump({"id": aid, "action": action, "status": status,
                       "steps": [{"key": k, "label": LABELS[k], "status": s} for k, s in steps.items()],
                       "error": error, "started_at": "2026-10-24T14:00:00Z", "finished_at": None}, f)

    def requests(self):
        return sorted(n for n in os.listdir(self.req) if n.endswith(".json"))

    def request(self, aid):
        with open(os.path.join(self.req, f"{aid}.json")) as f:
            return json.load(f)

    def pick_up(self, status="done"):
        """Like the helper's poll: every request becomes a finished status file (frees the one-action lock)."""
        for n in self.requests():
            body = self.request(n[:-5])
            os.remove(os.path.join(self.req, n))
            self.status(body["id"], body["action"], status)


@pytest.fixture
def helper(settings):
    return FakeHost(settings)


CHORDS = {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"}


# ------------------------------------------------------------------ GET /api/dictate
async def test_dictate_state_without_a_helper(h):
    r = await h.client.get("/api/dictate")
    assert r.status_code == 200
    assert r.json() == {"platform": "unknown", "helper": {"online": False}, "installed": False, "version": None,
                        "running": False, "autostart": False,
                        "shortcuts": {"dictate": None, "translate": None},
                        # 31 Oct: the stored pair is additive and never null-shaped differently from `shortcuts`
                        "chords": {"dictate": None, "translate": None}, "kde_ok": False, "kde_settings": False,
                        "app_url": None, "translate_target": "en", "action": None,
                        # design #48 C2: no helper file at all still describes a plain toggle install
                        "shortcut_mode": "toggle", "hold_available": False, "chords_owned": "none",
                        "listener": {"state": "off", "devices": 0, "reason": None},
                        # P8 G2-S1: the Mac installer's fields are null when no helper (or the Linux one) says
                        "build": None, "launch_at_login": None, "toolchain": None, "permissions": None,
                        "cleanup": None,
                        "preview": {"master": True, "enabled": None},      # P8.1 item 5
                        "assistant": {"enabled": True}}                    # P8.1 item 4


async def test_dictate_state_from_the_helper_files(h, helper):
    helper.alive()
    helper.host(platform="linux")
    helper.dictate(installed=True, version="1.2", running=True, autostart=True, shortcuts=CHORDS,
                   kde_ok=True, kde_settings=True, app_url="http://127.0.0.1:8010")
    body = (await h.client.get("/api/dictate")).json()
    assert body["platform"] == "linux" and body["helper"] == {"online": True}
    assert (body["installed"], body["version"], body["running"], body["autostart"], body["kde_ok"]) == (
        True, "1.2", True, True, True)
    assert body["kde_settings"] is True                     # KDE's shortcut editor is installed (Open Keyboard Settings)
    assert body["shortcuts"] == CHORDS and body["app_url"] == "http://127.0.0.1:8010"
    assert body["translate_target"] == "en"                              # no TRANSLATE_TARGET yet: the default
    assert body["action"] is None
    helper.host(platform="darwin")
    assert (await h.client.get("/api/dictate")).json()["platform"] == "darwin"
    helper.alive(age=6)                                                 # stale heartbeat
    assert (await h.client.get("/api/dictate")).json()["helper"] == {"online": False}


async def test_the_stored_chords_are_published_next_to_the_shortcut_in_force(h, helper):
    """31 Oct: `shortcuts` is the shortcut in force (a chord, or the app's single key); `chords` is what
    shortcuts.json stores. The card's editor posts a chord, which the Linux API refuses for a single key (422)."""
    helper.alive()
    helper.dictate(installed=True, shortcut_mode="hold",
                   shortcuts={"dictate": "RightCtrl", "translate": "RightAlt"}, chords=CHORDS)
    body = (await h.client.get("/api/dictate")).json()
    assert body["shortcuts"] == {"dictate": "RightCtrl", "translate": "RightAlt"}
    assert body["chords"] == CHORDS                                     # the stored pair, untouched


@pytest.mark.parametrize("published", [None, "Meta+Alt+D", ["Meta+Alt+D"], 7])
async def test_a_helper_without_chords_publishes_the_shortcuts_as_the_chords(h, helper, published):
    """Back-compat: a helper from before the field (and the Mac installer) sends no `chords` — then the shortcut in
    force IS the stored chord, so the two must be the same fact."""
    helper.alive()
    state = {} if published is None else {"chords": published}
    helper.dictate(installed=True, shortcuts=CHORDS, **state)
    body = (await h.client.get("/api/dictate")).json()
    assert body["shortcuts"] == CHORDS
    assert body["chords"] == CHORDS


async def test_a_mac_single_key_is_both_the_shortcut_and_the_stored_chord(h, helper):
    """The Mac app writes its single key into `chords.dictate` and the Mac installer publishes no `chords` field:
    the card must read the same value from both, or it would post the chord the key replaced."""
    helper.alive()
    helper.dictate(installed=True, shortcut_mode="hold",
                   shortcuts={"dictate": "RightAlt", "translate": "Meta+Alt+T"})
    body = (await h.client.get("/api/dictate")).json()
    assert body["chords"] == body["shortcuts"] == {"dictate": "RightAlt", "translate": "Meta+Alt+T"}


async def test_turn_off_keeps_the_stored_chords_but_publishes_no_shortcut(h, helper):
    """`turn_off` deletes the hidden entries and keeps the pair for the next Enable: nothing is in force, the
    stored chords are still named, and a null stored chord stays null."""
    helper.alive()
    helper.dictate(installed=True, shortcuts={"dictate": None, "translate": None}, chords=CHORDS)
    body = (await h.client.get("/api/dictate")).json()
    assert body["shortcuts"] == {"dictate": None, "translate": None}
    assert body["chords"] == CHORDS
    helper.dictate(installed=True, shortcuts={"dictate": None, "translate": None},
                   chords={"dictate": None, "translate": "Meta+Alt+T"})
    assert (await h.client.get("/api/dictate")).json()["chords"] == {"dictate": None,
                                                                     "translate": "Meta+Alt+T"}


@pytest.mark.parametrize("published,expected", [("ar", "ar"), ("zh", "zh"), ("en", "en"),
                                                  ("xx", "en"), ("AR", "en"), ("", "en"), (7, "en"), (None, "en")])
async def test_translate_target_is_published_and_validated(h, helper, published, expected):
    """change 42i: the second dictate key's target language (dictate.conf TRANSLATE_TARGET) reaches the card."""
    helper.alive()
    helper.dictate(installed=True, translate_target=published)
    assert (await h.client.get("/api/dictate")).json()["translate_target"] == expected


async def test_dictate_state_tolerates_an_empty_or_odd_dictate_json(h, helper):
    helper.alive()
    with open(os.path.join(helper.dir, "dictate.json"), "w") as f:
        f.write('{"installed": true, "shortcuts": "Meta+Alt+D"}')        # wrong shape: normalized, never 500
    body = (await h.client.get("/api/dictate")).json()
    assert body["installed"] is True
    assert body["shortcuts"] == {"dictate": None, "translate": None}
    assert body["translate_target"] == "en"                              # wrong type: the default, never a 500
    assert body["kde_settings"] is False                                  # absent: the link is disabled


@pytest.mark.parametrize("published,expected", [("hold", "hold"), ("toggle", "toggle"), ("HOLD", "toggle"),
                                                ("", "toggle"), (7, "toggle"), (None, "toggle")])
async def test_shortcut_mode_is_published_and_validated(h, helper, published, expected):
    """design #48 C2: the mode the installer wrote reaches the card, and an odd value never claims hold."""
    helper.alive()
    helper.dictate(installed=True, shortcut_mode=published, hold_available=True)
    body = (await h.client.get("/api/dictate")).json()
    assert body["shortcut_mode"] == expected
    assert body["hold_available"] is True


@pytest.mark.parametrize("published,expected", [("listener", "listener"), ("kde", "kde"), ("none", "none"),
                                                  ("LISTENER", None), (7, None)])
async def test_chords_owned_is_published_and_falls_back(h, helper, published, expected):
    """`chords_owned` says who holds the two chords; an unknown value is derived from the mode and the chords."""
    helper.alive()
    helper.dictate(installed=True, shortcut_mode="hold", chords_owned=published, shortcuts=CHORDS)
    body = (await h.client.get("/api/dictate")).json()
    assert body["chords_owned"] == (expected or ("listener" if body["shortcut_mode"] == "hold" else "kde"))
    helper.dictate(installed=True, shortcut_mode="toggle", chords_owned=published, shortcuts=CHORDS)
    body = (await h.client.get("/api/dictate")).json()
    assert body["chords_owned"] == (expected or "kde")                     # chords present: KDE owns them
    helper.dictate(installed=True, shortcut_mode="toggle", chords_owned=published, shortcuts={"dictate": None,
                                                                                             "translate": None})
    body = (await h.client.get("/api/dictate")).json()
    assert body["chords_owned"] == (expected or "none")                    # nothing installed: nobody does


async def test_the_listener_block_is_normalised(h, helper):
    """A half-written listener record must not make the card promise hold to talk."""
    helper.alive()
    helper.dictate(installed=True, listener={"state": "ready", "devices": 2, "reason": None})
    assert (await h.client.get("/api/dictate")).json()["listener"] == {
        "state": "ready", "devices": 2, "reason": None}
    helper.dictate(installed=True, listener={"state": "BANG", "devices": -1, "reason": 7})
    assert (await h.client.get("/api/dictate")).json()["listener"] == {
        "state": "off", "devices": 0, "reason": None}
    helper.dictate(installed=True, listener="ready")
    assert (await h.client.get("/api/dictate")).json()["listener"] == {
        "state": "off", "devices": 0, "reason": None}


# ------------------------------------------------------------------ POST validation
@pytest.mark.parametrize("body", [
    {"action": "install"},
    {"action": "enable", "x": 1},
    {},
    {"action": ["enable"]},
    {"action": "set_shortcuts"},                                                     # both chords are required
    {"action": "set_shortcuts", "shortcuts": {"dictate": "Meta+Alt+D"}},              # translate missing
    {"action": "set_autostart"},                                                      # the flag is required
    {"action": "set_autostart", "autostart": "maybe"},
    {"action": "enable", "remove_settings": True},                                   # only for uninstall
    {"action": "turn_off", "remove_settings": False},
    {"action": "turn_off", "shortcuts": CHORDS},                                     # only enable/set_shortcuts
    {"action": "uninstall", "autostart": True},                                      # only enable/set_autostart
    {"action": "open_settings", "remove_settings": True},                            # no payload at all
    {"action": "open_settings", "shortcuts": CHORDS},
    {"action": "open_settings", "autostart": False},
    # design #48 C2: the mode is for the two actions that write the chords, and only the two fixed words
    {"action": "turn_off", "mode": "hold"},
    {"action": "uninstall", "mode": "toggle"},
    {"action": "set_autostart", "autostart": True, "mode": "hold"},
    {"action": "enable", "mode": "sideways"},
    {"action": "set_shortcuts", "mode": "HOLD", "shortcuts": CHORDS},
    {"action": "enable", "mode": 1},
    # W5: remove_settings is strict — no string/number coercion on a destructive flag
    {"action": "uninstall", "remove_settings": "yes"},
    {"action": "uninstall", "remove_settings": "true"},
    {"action": "uninstall", "remove_settings": "false"},
    {"action": "uninstall", "remove_settings": "1"},
    {"action": "uninstall", "remove_settings": "on"},
    {"action": "uninstall", "remove_settings": 1},
    {"action": "uninstall", "remove_settings": 0},
    {"action": "enable", "shortcuts": {"dictate": "Super+Q", "translate": "Meta+Alt+T"}},
    {"action": "enable", "shortcuts": {"dictate": "Meta+Meta+A", "translate": "Meta+Alt+T"}},
    {"action": "set_shortcuts", "shortcuts": {"dictate": "Meta++", "translate": "Meta+Alt+T"}},
    {"action": "set_shortcuts", "shortcuts": {"dictate": "", "translate": "Meta+Alt+T"}},
    {"action": "set_shortcuts", "shortcuts": {"dictate": "Meta+A;rm -rf /", "translate": "Meta+Alt+T"}},
    {"action": "set_shortcuts", "shortcuts": {"dictate": "Meta+F25", "translate": "Meta+Alt+T"}},
    {"action": "set_shortcuts", "shortcuts": {"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T", "third": "A"}},
])
async def test_action_validation(h, helper, body):
    helper.alive()
    r = await h.client.post("/api/dictate/actions", json=body)
    assert r.status_code == 422, r.text
    assert helper.requests() == []


async def test_a_lowercase_solo_key_is_sent_canonically(h, helper):
    """`f8`/`print` pass validation, but the installer writes X-KDE-Shortcuts verbatim: send KDE's spelling."""
    helper.alive()
    r = await h.client.post("/api/dictate/actions",
                            json={"action": "set_shortcuts", "shortcuts": {"dictate": "f8", "translate": " print "}})
    assert r.status_code == 202, r.text
    assert helper.request(r.json()["id"])["shortcuts"] == {"dictate": "F8", "translate": "Print"}


async def test_canonicalisation_is_the_same_on_enable(h, helper):
    """enable takes the same path; a modifier chord keeps its spelling, only the whitespace goes."""
    helper.alive()
    r = await h.client.post("/api/dictate/actions", json={
        "action": "enable", "shortcuts": {"dictate": " scrolllock ", "translate": "Ctrl+Shift+f5"}})
    assert r.status_code == 202, r.text
    assert helper.request(r.json()["id"])["shortcuts"] == {"dictate": "ScrollLock", "translate": "Ctrl+Shift+f5"}


@pytest.mark.parametrize("raw, canon", [
    ("f8", "F8"), ("F8", "F8"), ("f24", "F24"), (" print ", "Print"), ("pause", "Pause"),
    ("SCROLLLOCK", "ScrollLock"),
    (" Ctrl+Shift+f5 ", "Ctrl+Shift+f5"),      # a modifier chord keeps its modifiers as typed (only trimmed)
    ("Ctrl+Print", "Ctrl+Print"),              # a safe key after a modifier is a chord, spelled as it arrived
    ("Meta+Alt+Pause", "Meta+Alt+Pause"), ("Ctrl+ScrollLock", "Ctrl+ScrollLock"),
    ("Ctrl+PRINT", "Ctrl+Print"),              # the key is canonicalised even in a modifier chord ...
    ("Ctrl+ScrollLOCK", "Ctrl+ScrollLock"),
    ("meta+alt+pause", "meta+alt+Pause"),      # ... while the modifiers keep their case and their order
    ("Ctrl+F8", "Ctrl+F8"), ("ctrl+SHIFT+f5", "ctrl+SHIFT+f5"),   # an F-key keeps the case it arrived in
    ("Meta+Alt+D", "Meta+Alt+D"), ("a", "a"),
])
def test_canonical_chord(raw, canon):
    from whisper_app.host import canonical_chord
    assert canonical_chord(raw) == canon


async def test_solo_safe_keys_are_whole_shortcuts(h, helper):
    """Owner, 2026-10-27: F1-F24, Print, Pause and ScrollLock may be pressed alone — they type nothing, so a solo
    press cannot leak text into the app the owner is in. `F8` was refused with `invalid shortcut: F8` before."""
    helper.alive()
    for chord in ("F1", "F8", "F24", "Print", "Pause", "ScrollLock"):
        r = await h.client.post("/api/dictate/actions",
                                json={"action": "set_shortcuts", "shortcuts": {"dictate": chord, "translate": "F9"}})
        assert r.status_code == 202, (chord, r.text)
        (req,) = helper.requests()
        os.remove(os.path.join(helper.req, req))


async def test_a_safe_key_after_a_modifier_is_an_ordinary_chord(h, helper):
    """`Ctrl+Print` is what the recorder (dictate_core.parse_chord) produces and what the installer's valid_chord
    accepts; the app 422'd it before, so a chord its own recorder made was refused with a contradicting sentence.
    A hand-typed `Ctrl+PRINT` is accepted too and sent with KDE's spelling of the key."""
    helper.alive()
    for chord, sent in (("Ctrl+Print", "Ctrl+Print"), ("Meta+Alt+Pause", "Meta+Alt+Pause"),
                        ("Ctrl+ScrollLock", "Ctrl+ScrollLock"), ("Ctrl+PRINT", "Ctrl+Print")):
        r = await h.client.post("/api/dictate/actions",
                                json={"action": "set_shortcuts", "shortcuts": {"dictate": chord, "translate": "F9"}})
        assert r.status_code == 202, (chord, r.text)
        (req,) = helper.requests()
        body = helper.request(req[:-5])
        assert body["shortcuts"]["dictate"] == sent, (chord, body)
        os.remove(os.path.join(helper.req, req))
    # `meta+alt+pause` canonicalises to `meta+alt+Pause` (see test_canonical_chord) but is then refused: the modifier
    # half is matched case-sensitively, so modifiers must be spelled Meta/Ctrl/Alt/Shift.
    r = await h.client.post("/api/dictate/actions",
                            json={"action": "set_shortcuts", "shortcuts": {"dictate": "meta+alt+pause",
                                                                          "translate": "F9"}})
    assert r.status_code == 422 and "meta+alt+Pause" in r.json()["error"], r.text


async def test_solo_keys_that_would_type_something_are_refused(h, helper):
    """A bare letter or digit types itself; Space/Enter/Tab and the modifiers are not shortcuts at all."""
    helper.alive()
    for chord in ("a", "A", "1", "Space", "Enter", "Tab", "Esc", "Ctrl", "Meta", "F0", "F25", "Print+Pause"):
        r = await h.client.post("/api/dictate/actions", json={
            "action": "set_shortcuts", "shortcuts": {"dictate": chord, "translate": "Meta+Alt+T"}})
        assert r.status_code == 422, (chord, r.text)
        assert r.json()["error"].startswith(f"invalid shortcut: {chord} — use "), (chord, r.json())
    assert helper.requests() == []


async def test_a_refused_chord_names_the_rule(h, helper):
    """One exact sentence for the card to render, instead of the bare `invalid shortcut: a` it used to show."""
    helper.alive()
    r = await h.client.post("/api/dictate/actions",
                            json={"action": "set_shortcuts", "shortcuts": {"dictate": "a", "translate": "Meta+Alt+T"}})
    assert r.status_code == 422
    expected = ("invalid shortcut: a — use 1-4 modifiers (Meta, Ctrl, Alt, Shift) and one key, or a single "
                "F1-F24, Print, Pause or ScrollLock")
    assert r.json() == {"error": expected, "detail": expected}
    assert helper.requests() == []


# ------------------------------------------------------------------ the two chords must differ
CLASH = "That combination is already used by Dictate/Translate — choose another."


async def test_the_two_chords_must_differ(h, helper):
    """Owner decision 2026-10-27 (A): KDE keeps one grab per chord and silently drops the second registration, so
    an identical pair leaves one key dead with no error anywhere. Refused here, before a request is written."""
    helper.alive()
    r = await h.client.post("/api/dictate/actions",
                            json={"action": "set_shortcuts", "shortcuts": {"dictate": "F8", "translate": "f8"}})
    assert r.status_code == 422, r.text
    assert r.json() == {"error": CLASH, "detail": CLASH}
    assert helper.requests() == []


@pytest.mark.parametrize("pair, why", [
    (("F8", "f8"), "a solo key: the key half is case-folded"),
    (("Print", "print"), "a solo named key: the canonical spelling is the same chord"),
    (("Meta+Ctrl+D", "Meta+Ctrl+d"), "a modifier chord: a lower-case key is the same Qt key, so the same grab"),
    (("Ctrl+Meta+D", "Meta+Ctrl+D"), "modifier order: KGlobalAccel matches the modifier bits, not their order"),
    (("Alt+Shift+F1", "Shift+Alt+F1"), "modifier order, same modifiers"),
    (("Meta+Alt+D", "Meta+Alt+D"), "the identical spelling"),
])
async def test_every_spelling_of_one_chord_clashes(h, helper, pair, why):
    """The comparison is the chord KDE would grab, not the string: case and modifier order cannot distinguish two
    shortcuts (see `chord_key`)."""
    helper.alive()
    r = await h.client.post("/api/dictate/actions", json={
        "action": "set_shortcuts", "shortcuts": {"dictate": pair[0], "translate": pair[1]}})
    assert r.status_code == 422, (why, r.text)
    assert r.json()["error"] == CLASH, (why, r.json())
    assert helper.requests() == []


async def test_a_lower_case_modifier_is_refused_as_an_invalid_chord_not_as_a_clash(h, helper):
    """`meta+ctrl+d` is not a valid chord at all: valid_chord matches the modifiers case-sensitively (Meta/Ctrl/Alt/
    Shift), so the per-chord rule answers first and the owner is told what is wrong with the chord itself. The
    clash check only ever sees chords that already passed."""
    from whisper_app.host import CHORD_RULE
    helper.alive()
    r = await h.client.post("/api/dictate/actions", json={
        "action": "set_shortcuts", "shortcuts": {"dictate": "Meta+Ctrl+D", "translate": "meta+ctrl+d"}})
    assert r.status_code == 422, r.text
    sentence = f"invalid shortcut: meta+ctrl+d — use {CHORD_RULE}"
    assert r.json() == {"error": sentence, "detail": sentence}


async def test_enable_carries_the_same_clash_refusal(h, helper):
    """enable takes the same path, and it is the path the card uses on a first install."""
    helper.alive()
    r = await h.client.post("/api/dictate/actions",
                            json={"action": "enable", "shortcuts": {"dictate": "F8", "translate": "f8"}})
    assert r.status_code == 422, r.text
    assert r.json()["error"] == CLASH
    assert helper.requests() == []


async def test_distinct_and_rotating_pairs_are_accepted(h, helper):
    """Only equality is refused: a swap (each chord the other's old value) and a one-sided change are both fine."""
    helper.alive()
    for pair in ({"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"},
                 {"dictate": "Meta+Alt+T", "translate": "Meta+Alt+D"},      # the two chords swapped
                 {"dictate": "F8", "translate": "Meta+Alt+T"},              # one side changed only
                 {"dictate": "Ctrl+Meta+D", "translate": "Meta+Ctrl+F"}):   # same modifiers, different key
        r = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": pair})
        assert r.status_code == 202, (pair, r.text)
        (req,) = helper.requests()
        os.remove(os.path.join(helper.req, req))


def test_chord_key_folds_what_kde_cannot_tell_apart():
    """Unit-level: the comparison form (`chord_key`) is KDE's own view — trimmed, case-folded, modifiers unordered."""
    from whisper_app.host import chord_key, chords_clash
    assert chord_key("F8") == chord_key("f8") == "f8"
    assert chord_key("Meta+Ctrl+D") == chord_key("ctrl+META+d") == "ctrl+meta+d"
    assert chord_key("Shift+Meta+Alt+F1") == chord_key("Meta+Alt+Shift+F1")
    assert chord_key("Ctrl+Meta+D") != chord_key("Ctrl+Meta+F")
    # Whitespace is folded away first, exactly like the card's `chordKey` (dictate.ts): the three comparison
    # forms must agree, or the card and the API could disagree about one pair.
    assert chord_key(" F8 ") == chord_key("F8") == chord_key("f8")
    assert chords_clash("Print", "print") and not chords_clash("Print", "Pause")
    assert chords_clash(" F8 ", "f8") and not chords_clash(" F8 ", "F9")


@pytest.mark.parametrize("chord, ok", [
    # a solo safe key (owner, 2026-10-27) — lower case as before, like every other key part
    ("F1", True), ("F8", True), ("F9", True), ("F10", True), ("F19", True), ("F24", True),
    ("Print", True), ("Pause", True), ("ScrollLock", True), ("f8", True), ("print", True),
    # 1-4 modifiers, no duplicates, then one key
    ("Ctrl+F8", True), ("Meta+Ctrl+D", True), ("Ctrl+Shift+F5", True), ("Meta+Alt+Shift+Ctrl+A", True),
    ("Ctrl+9", True), ("Meta+f12", True),
    # a safe key after modifiers is an ordinary chord (the installer and dictate_core already accept these; the
    # app used to 422 them, so the recorder produced chords the app itself refused)
    ("Ctrl+Print", True), ("Meta+Alt+Pause", True), ("Ctrl+ScrollLock", True),
    ("Meta+Alt+Shift+Ctrl+ScrollLock", True),
    # refused: a solo key that types, is not a shortcut, or does not exist
    ("a", False), ("A", False), ("1", False), ("Space", False), ("Enter", False), ("Tab", False),
    ("Escape", False), ("Ctrl", False), ("Meta", False), ("F0", False), ("F25", False), ("", False),
    # refused: malformed chords
    ("Ctrl+F8+", False), ("+A", False), ("Meta++A", False), ("Ctrl+Meta+Alt+Shift+F1+A", False),
    ("Ctrl+F8;rm -rf /", False), ("Print+Ctrl", False),
])
def test_valid_chord_grammar(chord, ok):
    """The app's copy of the installer's grammar (worker/dictate-install.sh valid_chord), unit-level."""
    from whisper_app.host import valid_chord
    assert valid_chord(chord) is ok


def test_valid_chord_rejects_non_strings_and_long_values():
    from whisper_app.host import valid_chord
    for value in (None, 8, ["F8"], "F" + "8" * 40):
        assert valid_chord(value) is False


async def test_chords_the_helper_would_refuse(h, helper):
    helper.alive()
    for chord in ("Meta+Alt+D", "Ctrl+Shift+T", "Meta+F12", "Shift+F24", "Ctrl+9", "Ctrl+F8", "Meta+Ctrl+D",
                  "Ctrl+Shift+F5", "Ctrl+Print", "Meta+Alt+Pause", "Ctrl+ScrollLock"):
        r = await h.client.post("/api/dictate/actions",
                                json={"action": "set_shortcuts", "shortcuts": {"dictate": chord, "translate": "Meta+Alt+T"}})
        assert r.status_code == 202, (chord, r.text)
        (req,) = helper.requests()
        os.remove(os.path.join(helper.req, req))


async def test_offline_helper(h, helper):
    r = await h.client.post("/api/dictate/actions", json={"action": "enable"})
    assert r.status_code == 503 and "offline" in r.json()["error"]
    assert helper.requests() == []


async def test_one_action_at_a_time(h, helper):
    helper.alive()
    helper.status("01cccccccccccccccccccccccc", "dictate_enable", "running")
    r = await h.client.post("/api/dictate/actions", json={"action": "open"})
    assert r.status_code == 409 and "another action is running" in r.json()["error"]
    assert (await h.client.post("/api/host/actions", json={"action": "start"})).status_code == 409   # shared lock
    # a dictate request the helper has not picked up yet also counts as busy
    helper.alive()
    os.remove(os.path.join(helper.dir, "status", "01cccccccccccccccccccccccc.json"))
    os.makedirs(helper.req, exist_ok=True)
    with open(os.path.join(helper.req, "01dddddddddddddddddddddddd.json"), "w") as f:
        json.dump({"id": "01dddddddddddddddddddddddd", "action": "dictate_uninstall"}, f)
    assert (await h.client.post("/api/dictate/actions", json={"action": "enable"})).status_code == 409


@pytest.mark.parametrize("origin", ["http://evil.example", "null"])
async def test_csrf_origin(h, helper, origin):
    helper.alive()
    r = await h.client.post("/api/dictate/actions", json={"action": "enable"}, headers={"Origin": origin})
    assert r.status_code == 403 and helper.requests() == []


# ------------------------------------------------------------------ POST → the exact request the helper reads
async def test_enable_request(h, helper):
    helper.alive()
    r = await h.client.post("/api/dictate/actions", json={"action": "enable", "shortcuts": CHORDS})
    assert r.status_code == 202, r.text
    aid = r.json()["id"]
    assert helper.requests() == [f"{aid}.json"]
    assert helper.request(aid) == {"id": aid, "action": "dictate_enable", "app_url": "http://127.0.0.1:9000",
                                   "shortcuts": CHORDS, "autostart": True}
    a = (await h.client.get(f"/api/dictate/actions/{aid}")).json()          # queued, not picked up yet
    assert a["status"] == "queued" and a["action"] == "dictate_enable"
    assert [s["key"] for s in a["steps"]] == ["packages", "permission", "app", "menu_entry", "shortcuts",
                                              "autostart", "start"]
    assert [s["label"] for s in a["steps"]] == ["System packages", "Keyboard access", "Whisper Dictate app",
                                                "Application menu entry", "Shortcuts", "Autostart", "Start"]
    assert [s["status"] for s in a["steps"]] == ["pending"] * 7 and a["error"] is None
    body = (await h.client.get("/api/dictate")).json()
    assert body["action"] == {"id": aid, "action": "dictate_enable", "status": "queued", "error": None,
                              "steps": a["steps"]}


async def test_enable_without_shortcuts_keeps_the_installed_ones(h, helper):
    """Enable never sends the default chords: the installer keeps the owner's own (it migrates a pre-fix install).

    Sending the defaults here silently overwrote a recorded chord (live repro: the visible entry had Meta+Ctrl+D,
    Enable posted Meta+Alt+D and the installer never reached its migration).
    """
    helper.alive()
    r = await h.client.post("/api/dictate/actions", json={"action": "enable"})
    assert r.status_code == 202
    body = helper.request(r.json()["id"])
    assert "shortcuts" not in body                 # the installer decides: installed chord, then the default
    assert body["autostart"] is True                                                            # decision 42i-d


async def test_enable_keeps_the_shortcuts_it_was_given(h, helper):
    """The card sends the pair on a repair (both chords known); those values are what the installer receives."""
    helper.alive()
    r = await h.client.post("/api/dictate/actions", json={"action": "enable", "shortcuts": {
        "dictate": "Meta+Ctrl+D", "translate": "Meta+Alt+Y"}})
    assert helper.request(r.json()["id"])["shortcuts"] == {"dictate": "Meta+Ctrl+D", "translate": "Meta+Alt+Y"}


async def test_app_url_comes_from_the_host_header(h, helper):
    helper.alive()
    r = await h.client.post("/api/dictate/actions", json={"action": "enable"},
                            headers={"host": "192.168.1.50:8010"})
    assert helper.request(r.json()["id"])["app_url"] == "http://192.168.1.50:8010"
    helper.pick_up()
    r = await h.client.post("/api/dictate/actions", json={"action": "enable"}, headers={"host": "bad_host!"})
    assert helper.request(r.json()["id"])["app_url"] == "http://127.0.0.1:8010"         # fallback
    helper.pick_up()
    r = await h.client.post("/api/dictate/actions", json={"action": "open"}, headers={"host": "bad_host!"})
    assert "app_url" not in helper.request(r.json()["id"])                              # only enable carries it


# ------------------------------------------------------------------ app_url: the scheme of the page (owner bug B)
# The owner opens the console at https://app.local (Caddy terminates TLS and forwards to the container over plain
# HTTP), so a hardcoded http:// wrote http://app.local into dictate.conf on the first Enable — the address Whisper
# Dictate then showed in Settings and posted to.
@pytest.mark.parametrize("headers,expected", [
    ({"host": "app.local", "x-forwarded-proto": "https"}, "https://app.local"),            # the owner's Caddy
    ({"host": "app.local", "x-forwarded-proto": "HTTPS"}, "https://app.local"),            # case-tolerated
    ({"host": "app.local", "x-forwarded-proto": "https, http"}, "https://app.local"),      # proxy chain: first
    ({"host": "app.local", "x-forwarded-proto": "http"}, "http://app.local"),
    ({"host": "app.local"}, "http://app.local"),                                           # nothing to go on: http
    ({"host": "192.168.1.50:8010", "x-forwarded-proto": "https"}, "https://192.168.1.50:8010"),
    ({"host": "app.local", "origin": "http://app.local"}, "http://app.local"),             # an http page stays http
    ({"host": "app.local", "x-forwarded-proto": "ftp"}, "http://app.local"),               # only http/https
    ({"host": "app.local", "x-forwarded-proto": ""}, "http://app.local"),
    ({"host": "bad_host!", "x-forwarded-proto": "https"}, "http://127.0.0.1:8010"),        # fallback unchanged
    ({"host": "", "x-forwarded-proto": "https"}, "http://127.0.0.1:8010"),                 # no Host at all
])
async def test_app_url_keeps_the_scheme_of_the_page(h, helper, headers, expected):
    helper.alive()
    r = await h.client.post("/api/dictate/actions", json={"action": "enable"}, headers=headers)
    assert r.status_code == 202, r.text
    assert helper.request(r.json()["id"])["app_url"] == expected
    helper.pick_up()


async def test_uninstall_keeps_the_settings_unless_asked(h, helper):
    helper.alive()
    r = await h.client.post("/api/dictate/actions", json={"action": "uninstall"})
    assert r.status_code == 202
    aid = r.json()["id"]
    assert helper.request(aid) == {"id": aid, "action": "dictate_uninstall", "remove_settings": False}
    helper.pick_up()
    helper.status(aid, "dictate_uninstall", "done", {"stop": "done", "app": "done", "menu_entry": "done",
                                                    "shortcuts": "done", "autostart": "done", "settings": "done"})
    r = await h.client.post("/api/dictate/actions", json={"action": "uninstall", "remove_settings": True})
    assert helper.request(r.json()["id"]) == {"id": r.json()["id"], "action": "dictate_uninstall",
                                              "remove_settings": True}
    assert (await h.client.get(f"/api/dictate/actions/{aid}")).json()["status"] == "done"
    assert [s["key"] for s in (await h.client.get(f"/api/dictate/actions/{aid}")).json()["steps"]] == [
        "stop", "app", "menu_entry", "shortcuts", "autostart", "settings"]


async def test_shortcut_and_autostart_requests(h, helper):
    helper.alive()
    r = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": {
        "dictate": "Ctrl+Alt+F5", "translate": "Ctrl+Shift+T"}})
    aid = r.json()["id"]
    assert helper.request(aid) == {"id": aid, "action": "dictate_shortcuts",
                                   "shortcuts": {"dictate": "Ctrl+Alt+F5", "translate": "Ctrl+Shift+T"}}
    helper.pick_up()
    helper.status(aid, "dictate_shortcuts", "done")
    r = await h.client.post("/api/dictate/actions", json={"action": "set_autostart", "autostart": False})
    aid = r.json()["id"]
    assert helper.request(aid) == {"id": aid, "action": "dictate_autostart", "autostart": False}
    helper.pick_up()
    helper.status(aid, "dictate_autostart", "done")
    r = await h.client.post("/api/dictate/actions", json={"action": "turn_off"})
    assert helper.request(r.json()["id"]) == {"id": r.json()["id"], "action": "dictate_turn_off"}
    helper.pick_up()
    r = await h.client.post("/api/dictate/actions", json={"action": "open"})
    assert helper.request(r.json()["id"]) == {"id": r.json()["id"], "action": "dictate_open"}


async def test_set_shortcuts_without_a_pair_is_allowed_with_a_mode(h, helper):
    """design #48 C2: settings changes only the mode; the installer keeps the chords it has."""
    helper.alive()
    r = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "mode": "hold"})
    assert r.status_code == 202, r.text
    body = helper.request(r.json()["id"])
    assert body == {"id": r.json()["id"], "action": "dictate_shortcuts", "mode": "hold"}
    assert "shortcuts" not in body                     # the installer resolves the pair, never the app
    a = (await h.client.get(f"/api/dictate/actions/{body['id']}")).json()
    assert [s["key"] for s in a["steps"]] == ["permission", "shortcuts"]


@pytest.mark.parametrize("action,payload,expected", [
    ("enable", {"mode": "hold"},
     {"action": "dictate_enable", "app_url": "http://127.0.0.1:9000", "mode": "hold", "autostart": True}),
    ("enable", {"mode": "toggle"},
     {"action": "dictate_enable", "app_url": "http://127.0.0.1:9000", "mode": "toggle", "autostart": True}),
    ("enable", {},          # no mode: keep what the host remembers
     {"action": "dictate_enable", "app_url": "http://127.0.0.1:9000", "autostart": True}),
    ("set_shortcuts", {"mode": "toggle", "shortcuts": CHORDS},
     {"action": "dictate_shortcuts", "mode": "toggle", "shortcuts": CHORDS}),
])
async def test_mode_is_forwarded(h, helper, action, payload, expected):
    helper.alive()
    r = await h.client.post("/api/dictate/actions", json={"action": action, **payload})
    assert r.status_code == 202, r.text
    aid = r.json()["id"]
    assert helper.request(aid) == {"id": aid, **expected}


async def test_a_failed_action_is_reported_with_its_step(h, helper):
    helper.alive()
    helper.status("01eeeeeeeeeeeeeeeeeeeeeeee", "dictate_enable", "failed",
                  {"packages": "done", "app": "done", "menu_entry": "failed", "shortcuts": "pending",
                   "autostart": "pending", "start": "pending"},
                  error="Application menu entry failed: Couldn't write ~/.local/share/applications — the folder "
                        "is read-only. Nothing else was changed.")
    body = (await h.client.get("/api/dictate")).json()
    assert body["action"]["status"] == "failed" and body["action"]["action"] == "dictate_enable"
    steps = {s["key"]: s for s in body["action"]["steps"]}          # by key: a new step must not shift this
    assert steps["menu_entry"] == {"key": "menu_entry", "label": "Application menu entry", "status": "failed"}
    assert steps["packages"]["status"] == "done" and steps["shortcuts"]["status"] == "pending"
    assert body["action"]["error"].startswith("Application menu entry failed")


async def test_open_settings_request(h, helper):
    """change 42i: the card's Open Keyboard Settings fallback — no payload, one host action."""
    helper.alive()
    r = await h.client.post("/api/dictate/actions", json={"action": "open_settings"})
    assert r.status_code == 202, r.text
    aid = r.json()["id"]
    assert helper.request(aid) == {"id": aid, "action": "dictate_open_settings"}
    helper.pick_up()
    a = (await h.client.get(f"/api/dictate/actions/{aid}")).json()
    assert [s["key"] for s in a["steps"]] == ["open"]
    assert a["steps"][0]["label"] == "Keyboard settings"


async def test_open_app_step(h, helper):
    """change 42i: Open app is its own step ('Open app'), so the card never shows Start failed for that button."""
    helper.alive()
    r = await h.client.post("/api/dictate/actions", json={"action": "open"})
    assert r.status_code == 202
    a = (await h.client.get(f"/api/dictate/actions/{r.json()['id']}")).json()
    assert [(s["key"], s["label"]) for s in a["steps"]] == [("open_app", "Open app")]


@pytest.mark.parametrize("published,expected", [(True, True), (False, False), (None, False)])
async def test_kde_settings_is_published(h, helper, published, expected):
    """The card disables Open Keyboard Settings when the host has no KDE shortcut editor."""
    helper.alive()
    helper.dictate(installed=True, kde_settings=published)
    assert (await h.client.get("/api/dictate")).json()["kde_settings"] is expected


async def test_action_lookup(h, helper):
    helper.alive()
    helper.status("01ffffffffffffffffffffffff", "dictate_turn_off", "done", {"stop": "done",
                                                                          "shortcuts": "done", "autostart": "done"})
    a = (await h.client.get("/api/dictate/actions/01ffffffffffffffffffffffff")).json()
    assert a["status"] == "done" and a["action"] == "dictate_turn_off"
    assert [s["key"] for s in a["steps"]] == ["stop", "shortcuts", "autostart"]
    assert (await h.client.get("/api/dictate/actions/nosuchaction1")).status_code == 404
    assert (await h.client.get("/api/dictate/actions/..%2F..%2Fhost")).status_code == 404
    helper.status("01gggggggggggggggggggggggg", "setup", "done")        # a worker action is not a dictate action
    assert (await h.client.get("/api/dictate/actions/01gggggggggggggggggggggggg")).status_code == 404


# ------------------------------------------------------------------ the worker endpoint is untouched
async def test_host_actions_still_rejects_dictate_actions(h, helper):
    helper.alive()
    for action in ("dictate_enable", "dictate_uninstall", "enable"):
        r = await h.client.post("/api/host/actions", json={"action": action})
        assert r.status_code == 422, r.text
    assert helper.requests() == []


async def test_the_this_machine_card_ignores_dictate_actions(h, helper):
    helper.alive()
    helper.host(platform="linux")
    helper.status("01hhhhhhhhhhhhhhhhhhhhhhhh", "dictate_enable", "running")
    info = (await h.client.get("/api/host")).json()
    assert info["action"] is None                                       # only worker actions reach this card
    helper.status("01iiiiiiiiiiiiiiiiiiiiiiii", "start_gpu", "done")
    assert (await h.client.get("/api/host")).json()["action"]["action"] == "start_gpu"
