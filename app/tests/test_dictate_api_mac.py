"""P8 G2-S1: /api/dictate on macOS (host.json platform "darwin") with fake helper files — the Mac step lists and
labels, the Mac chord rules (⌥-only, F21–F24, ⇧-only, ⌘/⌘⇧ refused; #59 single keys accepted; Print = F13 for
the clash check), the Privacy & Security `pane`, and the Mac-only state fields. No real helper, nothing installed."""
import json
import os

import pytest

from test_dictate_api import FakeHost


@pytest.fixture
def mac(settings):
    fake = FakeHost(settings)
    fake.alive()
    fake.host(platform="darwin", os="macOS 27.2", chip="Apple M5 Max", apple_silicon=True)
    return fake


def mac_status(fake, aid, action, status, steps):
    from whisper_app.host import MAC_LABELS
    with open(os.path.join(fake.dir, "status", f"{aid}.json"), "w") as f:
        json.dump({"id": aid, "action": action, "status": status,
                   "steps": [{"key": k, "label": MAC_LABELS[k], "status": s} for k, s in steps.items()],
                   "error": None, "started_at": "2026-10-30T10:00:00Z", "finished_at": None}, f)


MAC_STATE = {"installed": True, "version": "0.1.0", "build": "202610291951", "running": True, "autostart": True,
             "launch_at_login": True, "shortcuts": {"dictate": "Ctrl+Alt+D", "translate": "RightMeta"},
             "kde_ok": False, "kde_settings": False, "app_url": "http://127.0.0.1:9000",
             "translate_target": "en", "shortcut_mode": "hold", "hold_available": True, "chords_owned": "app",
             "listener": {"state": "off", "devices": 0, "reason": "the Mac app registers its own shortcuts"},
             "permissions": {"microphone": "granted", "accessibility": "denied", "input_monitoring": "unknown",
                             "restart_needed": False},
             "toolchain": True, "cleanup": {"mode": "translate-only", "style": "standard", "timeout_sec": 15}}


# ------------------------------------------------------------------ GET /api/dictate
async def test_mac_state_is_published(h, mac):
    mac.dictate(**MAC_STATE)
    body = (await h.client.get("/api/dictate")).json()
    assert body["platform"] == "darwin"
    for key in ("installed", "version", "build", "running", "autostart", "launch_at_login", "shortcuts",
                "shortcut_mode", "hold_available", "chords_owned", "permissions", "toolchain", "cleanup"):
        assert body[key] == MAC_STATE[key], key
    assert body["kde_ok"] is False and body["kde_settings"] is False


@pytest.mark.parametrize("perm, expected", [
    ({"microphone": "granted", "accessibility": "granted", "input_monitoring": "denied", "restart_needed": True},
     {"microphone": "granted", "accessibility": "granted", "input_monitoring": "denied", "restart_needed": True}),
    ({"microphone": "not_determined", "accessibility": "BANG", "input_monitoring": 1, "restart_needed": "yes"},
     {"microphone": "not_determined", "accessibility": "unknown", "input_monitoring": "unknown",
      "restart_needed": False}),
    ({}, {"microphone": "unknown", "accessibility": "unknown", "input_monitoring": "unknown",
          "restart_needed": False}),
    ("granted", None), (None, None), (7, None),
])
async def test_permissions_are_normalised(h, mac, perm, expected):
    """An odd permissions block never makes the card claim a grant (and never 500s)."""
    mac.dictate(installed=True, running=True, permissions=perm)
    assert (await h.client.get("/api/dictate")).json()["permissions"] == expected


async def test_mac_only_flags_are_booleans_or_null(h, mac):
    mac.dictate(installed=True, toolchain="yes", launch_at_login=1, build=7)
    body = (await h.client.get("/api/dictate")).json()
    assert (body["toolchain"], body["launch_at_login"], body["build"]) == (None, None, None)
    mac.dictate(installed=False, toolchain=False, launch_at_login=False)
    body = (await h.client.get("/api/dictate")).json()
    assert (body["toolchain"], body["launch_at_login"]) == (False, False)


async def test_chords_owned_app_is_kept(h, mac):
    mac.dictate(installed=True, running=True, chords_owned="app", shortcuts={"dictate": "Ctrl+Alt+D",
                                                                             "translate": "Ctrl+Alt+T"})
    assert (await h.client.get("/api/dictate")).json()["chords_owned"] == "app"


async def test_mac_steps_and_labels_for_a_queued_and_a_running_action(h, mac):
    r = await h.client.post("/api/dictate/actions", json={"action": "enable"})
    assert r.status_code == 202, r.text
    a = (await h.client.get("/api/dictate")).json()["action"]
    assert a["status"] == "queued"
    assert [s["key"] for s in a["steps"]] == ["toolchain", "build", "app", "shortcuts", "autostart", "start",
                                              "permission"]
    assert [s["label"] for s in a["steps"]] == ["Command Line Tools", "Build", "Whisper Dictate app", "Shortcuts",
                                                "Launch at login", "Start", "Permissions"]
    os.remove(os.path.join(mac.req, f"{r.json()['id']}.json"))
    mac_status(mac, "01kkkkkkkkkkkkkkkkkkkkkkkk", "dictate_uninstall", "running",
               {"stop": "done", "app": "running", "shortcuts": "pending", "autostart": "pending",
                "settings": "pending"})
    a = (await h.client.get("/api/dictate/actions/01kkkkkkkkkkkkkkkkkkkkkkkk")).json()
    assert [s["key"] for s in a["steps"]] == ["stop", "app", "shortcuts", "autostart", "settings"]


def test_mac_step_lists_match_the_helper():
    """host.py MAC_STEPS must be the helper's Darwin `steps_for` (the card renders whichever arrives first)."""
    from whisper_app.host import MAC_LABELS, MAC_STEPS, STEPS, steps_for
    here = os.path.dirname(__file__)
    helper = open(os.path.join(here, "..", "..", "worker", "host-helper.sh"), encoding="utf-8").read() \
        if os.path.exists(os.path.join(here, "..", "..", "worker", "host-helper.sh")) else None
    assert steps_for("dictate_enable", "darwin") == MAC_STEPS["dictate_enable"]
    assert steps_for("dictate_enable", "linux") == STEPS["dictate_enable"]
    assert steps_for("dictate_autostart", "darwin") == ("autostart",)
    assert steps_for("dictate_open_settings", "darwin") == ("open",) and MAC_LABELS["open"] == "Privacy & Security"
    if helper is not None:                                       # the repo checkout (not mounted in every image)
        for action in ("dictate_enable", "dictate_turn_off", "dictate_uninstall", "dictate_shortcuts"):
            assert f'{action}) echo "{" ".join(MAC_STEPS[action])}"; return ;;' in helper, action


# ------------------------------------------------------------------ POST: the Mac chord rules
@pytest.mark.parametrize("chord, sentence", [
    ("Alt+D", "⌥D is refused by macOS (⌥ or ⌥⇧ alone) — add ⌃ or ⌘."),
    ("Alt+Shift+D", "⌥⇧D is refused by macOS (⌥ or ⌥⇧ alone) — add ⌃ or ⌘."),
    ("Shift+Alt+F8", "⌥⇧F8 is refused by macOS (⌥ or ⌥⇧ alone) — add ⌃ or ⌘."),
    ("F24", "F24 isn't on a Mac keyboard — pick F1–F20."),
    ("Ctrl+F21", "⌃F21 isn't on a Mac keyboard — pick F1–F20."),
    ("Shift+D", "⇧D is how you type — add ⌃, ⌥ or ⌘."),
    ("Meta+V", "⌘V is how Whisper Dictate pastes — pick another."),
    ("Meta+D", "⌘D is a standard Mac shortcut — add ⌃ or ⌥."),
    ("Meta+Shift+1", "⇧⌘1 is a standard Mac shortcut — add ⌃ or ⌥."),
])
async def test_mac_refusals(h, mac, chord, sentence):
    r = await h.client.post("/api/dictate/actions",
                            json={"action": "set_shortcuts", "shortcuts": {"dictate": chord, "translate": "F9"}})
    assert r.status_code == 422, r.text
    assert r.json() == {"error": sentence, "detail": sentence}
    assert mac.requests() == []


@pytest.mark.parametrize("dictate, translate, sent", [
    ("Ctrl+Alt+d", "Ctrl+Alt+T", ("Ctrl+Alt+D", "Ctrl+Alt+T")),       # the Mac stores the key upper-case
    ("rightmeta", " FN ", ("RightMeta", "Fn")),                        # #59 single keys, canonical spelling
    ("RightAlt", "Ctrl+Alt+T", ("RightAlt", "Ctrl+Alt+T")),
    ("Meta+Alt+D", "Ctrl+Meta+C", ("Meta+Alt+D", "Ctrl+Meta+C")),     # ⌥⌘D and ⌃⌘C are fine on a Mac
    ("Ctrl+V", "Ctrl+C", ("Ctrl+V", "Ctrl+C")),                       # Linux's paste/editing refusals do not apply
    ("Shift+F8", "F13", ("Shift+F8", "F13")),
    ("Alt+F8", "F9", None),                                           # ⌥ alone, even with an F-key: refused
])
async def test_mac_accepted_pairs(h, mac, dictate, translate, sent):
    r = await h.client.post("/api/dictate/actions", json={
        "action": "set_shortcuts", "shortcuts": {"dictate": dictate, "translate": translate}})
    if sent is None:
        assert r.status_code == 422, r.text
        return
    assert r.status_code == 202, r.text
    assert mac.request(r.json()["id"])["shortcuts"] == {"dictate": sent[0], "translate": sent[1]}


@pytest.mark.parametrize("dictate, translate", [
    ("F13", "Print"), ("F15", "pause"), ("Ctrl+F14", "Ctrl+ScrollLock"),   # one Carbon key code on a Mac
    ("RightMeta", "rightmeta"), ("Ctrl+Alt+D", "Alt+Ctrl+d"),
])
async def test_mac_clashes(h, mac, dictate, translate):
    from whisper_app.host import CHORD_CLASH
    r = await h.client.post("/api/dictate/actions", json={
        "action": "set_shortcuts", "shortcuts": {"dictate": dictate, "translate": translate}})
    assert r.status_code == 422, r.text
    assert r.json()["error"] == CHORD_CLASH
    assert mac.requests() == []


async def test_single_keys_stay_refused_on_linux(h, settings):
    fake = FakeHost(settings)
    fake.alive()
    fake.host(platform="linux")
    r = await h.client.post("/api/dictate/actions", json={
        "action": "set_shortcuts", "shortcuts": {"dictate": "RightMeta", "translate": "Meta+Alt+T"}})
    assert r.status_code == 422 and r.json()["error"].startswith("invalid shortcut: RightMeta — use 1-4"), r.text
    r = await h.client.post("/api/dictate/actions", json={       # ⌥-only is fine for KDE
        "action": "set_shortcuts", "shortcuts": {"dictate": "Alt+D", "translate": "Meta+Alt+T"}})
    assert r.status_code == 202, r.text


async def test_mac_invalid_shortcut_names_the_mac_rule(h, mac):
    r = await h.client.post("/api/dictate/actions",
                            json={"action": "set_shortcuts", "shortcuts": {"dictate": "a", "translate": "F9"}})
    assert r.status_code == 422
    assert r.json()["error"].endswith("or a single key: RightMeta, Fn or RightAlt"), r.text


# ------------------------------------------------------------------ POST: pane
@pytest.mark.parametrize("pane", ["microphone", "accessibility", "input_monitoring"])
async def test_open_settings_carries_the_pane(h, mac, pane):
    r = await h.client.post("/api/dictate/actions", json={"action": "open_settings", "pane": pane})
    assert r.status_code == 202, r.text
    assert mac.request(r.json()["id"]) == {"id": r.json()["id"], "action": "dictate_open_settings", "pane": pane}


async def test_open_settings_without_a_pane(h, mac):
    r = await h.client.post("/api/dictate/actions", json={"action": "open_settings"})
    assert r.status_code == 202, r.text
    assert "pane" not in mac.request(r.json()["id"])


@pytest.mark.parametrize("body", [
    {"action": "open_settings", "pane": "camera"},
    {"action": "open_settings", "pane": "Microphone"},
    {"action": "open_settings", "pane": "../../x"},
    {"action": "open_settings", "pane": 1},
    {"action": "enable", "pane": "microphone"},
    {"action": "open", "pane": "accessibility"},
])
async def test_pane_validation(h, mac, body):
    r = await h.client.post("/api/dictate/actions", json=body)
    assert r.status_code == 422, r.text
    assert mac.requests() == []


# ------------------------------------------------------------------ unit level
@pytest.mark.parametrize("chord, refused", [
    ("Ctrl+Alt+D", False), ("Meta+Alt+D", False), ("Ctrl+Meta+C", False), ("F8", False), ("Print", False),
    ("Shift+F8", False), ("Meta+F8", False), ("Ctrl+Shift+D", False), ("RightMeta", False), ("Fn", False),
    ("Alt+D", True), ("Alt+Shift+D", True), ("Alt+F8", True), ("Shift+D", True), ("Meta+D", True),
    ("Meta+Shift+V", True), ("Meta+V", True), ("F21", True), ("Ctrl+Alt+F24", True),
])
def test_mac_chord_refusal_matches_the_shared_vectors(chord, refused):
    from whisper_app.host import mac_chord_refusal
    assert (mac_chord_refusal(chord) is not None) is refused


def test_mac_refusals_agree_with_the_shared_vectors():
    """dictate/testdata/chords.json `refusals[].mac_refused` (Chord.hotKeyRefusal) for every chord the API grammar
    accepts, and `chords[].mac` null for the ⌥-only / F24 ones."""
    from whisper_app.host import mac_chord_refusal, valid_chord
    path = os.path.join(os.path.dirname(__file__), "..", "..", "dictate", "testdata", "chords.json")
    if not os.path.exists(path):
        pytest.skip("dictate/testdata is not in this image")
    data = json.load(open(path, encoding="utf-8"))
    checked = 0
    for case in data["refusals"]:
        if valid_chord(case["text"], "darwin"):
            # `mac_refused` is Chord.hotKeyRefusal only; ⌥ / ⌥⇧ alone is refused one level earlier (Chord.parse)
            mods = {m.lower() for m in case["text"].split("+")[:-1]}
            parse_refused = mods in ({"alt"}, {"alt", "shift"})
            assert (mac_chord_refusal(case["text"]) is not None) is (case["mac_refused"] or parse_refused), case
            checked += 1
    for case in data["chords"]:
        if case["mac"] is None and valid_chord(case["text"], "darwin"):
            assert mac_chord_refusal(case["text"]) is not None, case
            checked += 1
    assert checked >= 15


def test_mac_pairs_agree_with_the_shared_vectors():
    from whisper_app.host import chords_clash, valid_chord
    path = os.path.join(os.path.dirname(__file__), "..", "..", "dictate", "testdata", "chords.json")
    if not os.path.exists(path):
        pytest.skip("dictate/testdata is not in this image")
    for pair in json.load(open(path, encoding="utf-8"))["pairs"]:
        d, t = pair["dictate"], pair["translate"]
        if valid_chord(d, "darwin") and valid_chord(t, "darwin"):
            assert chords_clash(d, t, "darwin") is (not pair["mac_ok"]), pair


# ------------------------------------------------------------------ fix round: cleanup, offline ordering
@pytest.mark.parametrize("published, expected", [
    ({"mode": "on", "style": "formal", "timeout_sec": 30}, {"mode": "on", "style": "formal", "timeout_sec": 30}),
    ({"mode": "off", "style": "light", "timeout_sec": 3}, {"mode": "off", "style": "light", "timeout_sec": 3}),
    ({"mode": "sometimes", "style": "light", "timeout_sec": 15}, None),
    ({"mode": "on", "style": "loud", "timeout_sec": 15}, None),
    ({"mode": "on", "style": "auto", "timeout_sec": 15}, {"mode": "on", "style": "auto", "timeout_sec": 15}),
    ({"mode": "on", "style": "casual", "timeout_sec": 15}, {"mode": "on", "style": "casual", "timeout_sec": 15}),
    ({"mode": "on", "style": "plain", "timeout_sec": 15}, {"mode": "on", "style": "plain", "timeout_sec": 15}),
    ({"mode": "on", "style": "light", "timeout_sec": 600}, None),
    ({"mode": "on", "style": "light", "timeout_sec": True}, None),
    ({"mode": "on", "style": "light", "timeout_sec": "15"}, None),
    ({"mode": "on", "style": "light"}, None),
    ("on", None), (None, None),
])
async def test_cleanup_is_published_and_normalised(h, mac, published, expected):
    """The card shows dictate.conf's clean-up block (read by the Mac installer); anything odd is unknown (null)."""
    mac.dictate(installed=True, cleanup=published)
    assert (await h.client.get("/api/dictate")).json()["cleanup"] == expected


async def test_offline_helper_is_503_before_any_chord_check(h, settings):
    """Review S4: with no heartbeat even a chord the API would refuse is a 503 — the platform may be stale."""
    fake = FakeHost(settings)
    fake.host(platform="darwin")
    for pair in ({"dictate": "Alt+D", "translate": "F9"}, {"dictate": "Fn", "translate": "Ctrl+Alt+T"}):
        r = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": pair})
        assert r.status_code == 503 and "offline" in r.json()["error"], r.text
    assert fake.requests() == []


# ------------------------------------------------------------------ action ids sort in creation order
def test_next_id_increments_in_base32():
    from whisper_app.host import _next_id
    assert _next_id("01aaaaaaaaaaaaaaaaaaaaaaa0") == "01aaaaaaaaaaaaaaaaaaaaaaa1"
    assert _next_id("01aaaaaaaaaaaaaaaaaaaaaaaz") == "01aaaaaaaaaaaaaaaaaaaaaab0"   # carry; Crockford skips i l o u
    assert _next_id("01aaaaaaaaaaaaaaaaaaaaaah9") == "01aaaaaaaaaaaaaaaaaaaaaaha"


async def test_two_actions_in_the_same_millisecond_keep_their_order(h, settings, monkeypatch):
    """QA (G2-S1): ulid() is ordered only to the millisecond, so a second action whose random part sorted lower made
    GET /api/dictate show the first action's steps. The helper's ids now always sort after the newest one."""
    import whisper_app.host as host_mod
    same_ms = iter(["01JB0000000000ZZZZZZZZZZZZ", "01JB0000000000000000000000", "01JB0000000000000000000001"])
    monkeypatch.setattr(host_mod, "ulid", lambda: next(same_ms))
    fake = FakeHost(settings)
    fake.alive()
    fake.host(platform="linux")
    r1 = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "mode": "hold"})
    assert r1.status_code == 202, r1.text
    fake.pick_up()
    r2 = await h.client.post("/api/dictate/actions", json={"action": "enable"})
    assert r2.status_code == 202, r2.text
    assert r2.json()["id"] > r1.json()["id"]
    a = (await h.client.get("/api/dictate")).json()["action"]
    assert a["id"] == r2.json()["id"] and a["action"] == "dictate_enable", a
    assert [s["key"] for s in a["steps"]][:2] == ["packages", "permission"]


# ------------------------------------------------------------------ P8.1 item 3: the optional third shortcut (edit)
async def test_mac_set_shortcuts_accepts_the_edit_chord(h, mac):
    r = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": {
        "dictate": "Ctrl+Alt+d", "translate": "Ctrl+Alt+T", "edit": "Ctrl+Alt+e"}})
    assert r.status_code == 202, r.text
    assert mac.request(r.json()["id"])["shortcuts"] == {
        "dictate": "Ctrl+Alt+D", "translate": "Ctrl+Alt+T", "edit": "Ctrl+Alt+E"}


async def test_the_edit_chord_may_be_a_single_key(h, mac):
    r = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": {
        "dictate": "Ctrl+Alt+D", "translate": "Ctrl+Alt+T", "edit": "RightAlt"}})       # a #59 single key
    assert r.status_code == 202 and mac.request(r.json()["id"])["shortcuts"]["edit"] == "RightAlt"


async def test_the_pair_alone_still_works_and_sends_no_edit_key(h, mac):
    r = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": {
        "dictate": "Ctrl+Alt+D", "translate": "Ctrl+Alt+T"}})
    assert r.status_code == 202 and "edit" not in mac.request(r.json()["id"])["shortcuts"]


@pytest.mark.parametrize("dictate, translate, edit", [
    ("Ctrl+Alt+D", "Ctrl+Alt+T", "Ctrl+Alt+D"),               # edit = dictate
    ("Ctrl+Alt+D", "Ctrl+Alt+T", "Alt+Ctrl+t"),               # edit = translate, another spelling
    ("RightMeta", "Fn", "rightmeta"),                         # single keys
    ("F13", "Ctrl+Alt+T", "Print"),                           # one Carbon key code
])
async def test_the_third_chord_clashes_with_either_of_the_others(h, mac, dictate, translate, edit):
    from whisper_app.host import CHORD_CLASH
    r = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": {
        "dictate": dictate, "translate": translate, "edit": edit}})
    assert r.status_code == 422 and r.json()["error"] == CHORD_CLASH
    assert mac.requests() == []


@pytest.mark.parametrize("edit, sentence", [
    ("Alt+E", "⌥E is refused by macOS (⌥ or ⌥⇧ alone) — add ⌃ or ⌘."),
    ("Meta+V", "⌘V is how Whisper Dictate pastes — pick another."),
    ("Shift+E", "⇧E is how you type — add ⌃, ⌥ or ⌘."),
])
async def test_the_edit_chord_gets_the_mac_rules(h, mac, edit, sentence):
    r = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": {
        "dictate": "Ctrl+Alt+D", "translate": "Ctrl+Alt+T", "edit": edit}})
    assert r.status_code == 422 and r.json()["error"] == sentence and mac.requests() == []


async def test_an_invalid_or_non_string_edit_chord_is_a_422(h, mac):
    for edit in ("a", 5, ["x"]):
        r = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": {
            "dictate": "Ctrl+Alt+D", "translate": "Ctrl+Alt+T", "edit": edit}})
        assert r.status_code == 422, edit
    assert mac.requests() == []


async def test_linux_accepts_the_edit_chord_too(h, settings):
    fake = FakeHost(settings)
    fake.alive()
    fake.host(platform="linux")
    ok = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": {
        "dictate": "Meta+Alt+D", "translate": "Meta+Alt+T", "edit": "Meta+Alt+E"}})
    assert ok.status_code == 202, ok.text
    clash = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": {
        "dictate": "Meta+Alt+D", "translate": "Meta+Alt+T", "edit": "meta+Alt+d"}})
    assert clash.status_code == 422


async def test_the_edit_chord_is_published_when_the_helper_sends_it(h, mac):
    mac.dictate(**{**MAC_STATE, "shortcuts": {**MAC_STATE["shortcuts"], "edit": "Ctrl+Alt+E"}})
    body = (await h.client.get("/api/dictate")).json()
    assert body["shortcuts"]["edit"] == "Ctrl+Alt+E" and body["chords"]["edit"] == "Ctrl+Alt+E"
    mac.dictate(**MAC_STATE)
    body = (await h.client.get("/api/dictate")).json()
    assert "edit" not in body["shortcuts"] and "edit" not in body["chords"]


# ------------------------------------------------------------------ P8.1 item 4: the optional fourth shortcut (assistant)
FOUR = {"dictate": "Ctrl+Alt+D", "translate": "Ctrl+Alt+T", "edit": "Ctrl+Alt+E"}


async def test_mac_set_shortcuts_accepts_the_assistant_chord(h, mac):
    r = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": {
        **FOUR, "assistant": "Ctrl+Alt+a"}})
    assert r.status_code == 202, r.text
    assert mac.request(r.json()["id"])["shortcuts"] == {**FOUR, "assistant": "Ctrl+Alt+A"}


async def test_the_assistant_chord_may_be_a_single_key(h, mac):
    r = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": {
        **FOUR, "assistant": "RightAlt"}})                                    # a #59 single key
    assert r.status_code == 202 and mac.request(r.json()["id"])["shortcuts"]["assistant"] == "RightAlt"


async def test_the_three_keys_alone_send_no_assistant_key(h, mac):
    r = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": FOUR})
    assert r.status_code == 202 and "assistant" not in mac.request(r.json()["id"])["shortcuts"]


@pytest.mark.parametrize("other", ["dictate", "translate", "edit"])
async def test_the_assistant_chord_clashes_with_each_of_the_other_three(h, mac, other):
    from whisper_app.host import CHORD_CLASH
    chords = {**FOUR, "assistant": "Alt+Ctrl+" + FOUR[other][-1].upper()}       # another spelling of the same chord
    r = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": chords})
    assert r.status_code == 422 and r.json()["error"] == CHORD_CLASH and mac.requests() == []


async def test_an_invalid_assistant_chord_gets_the_mac_rules(h, mac):
    r = await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": {
        **FOUR, "assistant": "Meta+V"}})
    assert r.status_code == 422 and "pastes" in r.json()["error"]
    for bad in ("a", 5, ["x"]):
        assert (await h.client.post("/api/dictate/actions", json={"action": "set_shortcuts", "shortcuts": {
            **FOUR, "assistant": bad}})).status_code == 422
    assert mac.requests() == []


async def test_the_assistant_chord_and_switch_are_published(h, mac):
    mac.dictate(**{**MAC_STATE, "shortcuts": {**MAC_STATE["shortcuts"], "assistant": "Ctrl+Alt+A"}})
    body = (await h.client.get("/api/dictate")).json()
    assert body["shortcuts"]["assistant"] == "Ctrl+Alt+A" and body["chords"]["assistant"] == "Ctrl+Alt+A"
    assert body["assistant"] == {"enabled": True}
    mac.dictate(**MAC_STATE)
    body = (await h.client.get("/api/dictate")).json()
    assert "assistant" not in body["shortcuts"] and "assistant" not in body["chords"]
