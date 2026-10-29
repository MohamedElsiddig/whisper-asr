"""QA (independent verification, P8 G2-S1): /api/dictate on macOS beyond test_dictate_api_mac.py — the API's Mac
chord rules against the installer's own copy (worker/dictate-install-mac.sh, run with a scratch HOME when the
checkout is mounted), queued labels for every Mac action, offline/unknown-platform ordering and the Linux
regression. Fake helper files only; nothing is installed, no helper or app is touched."""
import os
import shutil
import subprocess

import pytest

from test_dictate_api import FakeHost

HERE = os.path.dirname(__file__)
MAC_SH = os.path.join(HERE, "..", "..", "worker", "dictate-install-mac.sh")


@pytest.fixture
def mac(settings):
    fake = FakeHost(settings)
    fake.alive()
    fake.host(platform="darwin", os="macOS 27.2", apple_silicon=True)
    return fake


@pytest.mark.parametrize("action, keys, labels", [
    ("turn_off", ["stop", "shortcuts", "autostart"], ["Stop", "Shortcuts", "Launch at login"]),
    ("uninstall", ["stop", "app", "shortcuts", "autostart", "settings"],
     ["Stop", "Whisper Dictate app", "Shortcuts", "Launch at login", "Settings"]),
    ("set_autostart", ["autostart"], ["Launch at login"]),
    ("open", ["open_app"], ["Open app"]),
    ("open_settings", ["open"], ["Privacy & Security"]),
    ("set_shortcuts", ["shortcuts"], ["Shortcuts"]),
])
async def test_mac_queued_steps_and_labels_for_every_action(h, mac, action, keys, labels):
    body = {"action": action}
    if action == "set_autostart":
        body["autostart"] = False
    if action == "set_shortcuts":
        body["mode"] = "hold"
    r = await h.client.post("/api/dictate/actions", json=body)
    assert r.status_code == 202, r.text
    a = (await h.client.get("/api/dictate")).json()["action"]
    assert [s["key"] for s in a["steps"]] == keys
    assert [s["label"] for s in a["steps"]] == labels


def test_mac_labels_match_the_helper_darwin_branch():
    """host.py MAC_LABELS overrides == host-helper.sh `label` Darwin case (the card renders either)."""
    from whisper_app.host import MAC_LABELS
    path = os.path.join(HERE, "..", "..", "worker", "host-helper.sh")
    if not os.path.exists(path):
        pytest.skip("worker/ is not in this image")
    src = open(path, encoding="utf-8").read()
    for key in ("toolchain", "build", "permission", "autostart", "open"):
        assert f'{key}) echo "{MAC_LABELS[key]}"; return ;;' in src, key


async def test_mac_offline_helper_with_a_single_key_is_503_not_422(h, settings):
    fake = FakeHost(settings)
    fake.host(platform="darwin")                       # host.json from an earlier run, no heartbeat
    r = await h.client.post("/api/dictate/actions", json={
        "action": "set_shortcuts", "shortcuts": {"dictate": "RightMeta", "translate": "Ctrl+Alt+T"}})
    assert r.status_code == 503, r.text


async def test_mac_lower_case_modifiers_are_refused_like_on_linux(h, mac):
    """valid_chord spells the modifiers case-sensitively (Meta/Ctrl/Alt/Shift) on both platforms, so the request can
    never carry "ctrl+alt+K" into shortcuts.json (the installer itself would accept and store it — a harmless
    divergence: the API is the only way in)."""
    r = await h.client.post("/api/dictate/actions", json={
        "action": "set_shortcuts", "shortcuts": {"dictate": "ctrl+alt+k", "translate": "Ctrl+Alt+T"}})
    assert r.status_code == 422 and r.json()["error"].startswith("invalid shortcut: ctrl+alt+K"), r.text
    assert mac.requests() == []


# ------------------------------------------------------------------ Linux regression
async def test_linux_open_settings_request_is_unchanged(h, settings):
    fake = FakeHost(settings)
    fake.alive()
    fake.host(platform="linux")
    r = await h.client.post("/api/dictate/actions", json={"action": "open_settings"})
    assert r.status_code == 202, r.text
    assert fake.request(r.json()["id"]) == {"id": r.json()["id"], "action": "dictate_open_settings"}
    a = (await h.client.get("/api/dictate")).json()["action"]
    assert [(s["key"], s["label"]) for s in a["steps"]] == [("open", "Keyboard settings")]


async def test_linux_enable_steps_and_rules_are_unchanged(h, settings):
    from whisper_app.host import STEPS
    fake = FakeHost(settings)
    fake.alive()
    fake.host(platform="linux")
    r = await h.client.post("/api/dictate/actions", json={
        "action": "set_shortcuts", "shortcuts": {"dictate": "F24", "translate": "Meta+D"}})
    assert r.status_code == 202, r.text                 # Mac refusals never apply on Linux
    assert fake.request(r.json()["id"])["shortcuts"] == {"dictate": "F24", "translate": "Meta+D"}
    fake.pick_up()
    r = await h.client.post("/api/dictate/actions", json={"action": "enable"})
    assert r.status_code == 202, r.text
    a = (await h.client.get("/api/dictate")).json()["action"]
    assert tuple(s["key"] for s in a["steps"]) == STEPS["dictate_enable"]
    assert "toolchain" not in [s["key"] for s in a["steps"]]


async def test_linux_state_gets_the_mac_fields_as_null(h, settings):
    fake = FakeHost(settings)
    fake.alive()
    fake.host(platform="linux")
    fake.dictate(installed=True, running=True, shortcuts={"dictate": "Meta+Alt+D", "translate": "Meta+Alt+T"},
                 chords_owned="kde")
    body = (await h.client.get("/api/dictate")).json()
    assert (body["build"], body["launch_at_login"], body["toolchain"], body["permissions"]) == (None,) * 4
    assert body["chords_owned"] == "kde" and body["shortcuts"]["dictate"] == "Meta+Alt+D"


# ------------------------------------------------------------------ parity with the installer's copy
CHORDS = ["Ctrl+Alt+D", "Alt+D", "Alt+Shift+D", "Shift+Alt+F8", "Alt+F8", "F24", "Ctrl+F21", "F20", "F13",
          "Print", "Pause", "ScrollLock", "Shift+D", "Shift+F8", "Meta+V", "Meta+D", "Meta+Shift+1",
          "Meta+Shift+F5", "Meta+F8", "Meta+Alt+D", "Ctrl+Meta+C", "Ctrl+V", "Ctrl+C", "Ctrl+Shift+Z",
          "RightMeta", "fn", "RIGHTALT", "Ctrl+Alt+Shift+Meta+K"]


def _installer(home, d, t):
    env = {"PATH": "/usr/bin:/bin", "HOME": home, "DICTATE_CHORD_DICTATE": d, "DICTATE_CHORD_TRANSLATE": t,
           "DICTATE_OSASCRIPT": "/nonexistent-osascript"}
    p = subprocess.run(["sh", MAC_SH, "step", "set_shortcuts", "shortcuts"], env=env, capture_output=True,
                       text=True, timeout=20)
    out = p.stdout + p.stderr
    if "osascript failed" in out:                       # got past every chord check (stops before writing)
        return None
    errs = [ln[len("ERROR "):] for ln in out.splitlines() if ln.startswith("ERROR ")]
    assert errs, out
    return errs[-1]


@pytest.mark.skipif(not os.path.exists(MAC_SH) or shutil.which("sh") is None, reason="worker/ is not mounted")
@pytest.mark.parametrize("chord", CHORDS)
def test_api_and_installer_refuse_the_same_chords_with_the_same_sentence(tmp_path, chord):
    from whisper_app.host import canonical_chord, mac_chord_refusal, valid_chord
    c = canonical_chord(chord, "darwin")
    api = None if valid_chord(c, "darwin") else "invalid"
    if api is None:
        api = mac_chord_refusal(c)
    sh = _installer(str(tmp_path), chord, "F9" if chord.lower() != "f9" else "F10")
    if api == "invalid":
        assert sh is not None and sh.startswith("invalid shortcut"), sh
    else:
        assert sh == api, (chord, api, sh)


@pytest.mark.skipif(not os.path.exists(MAC_SH), reason="worker/ is not mounted")
@pytest.mark.parametrize("d, t", [("F13", "Print"), ("F14", "ScrollLock"), ("Ctrl+F15", "Ctrl+Pause"),
                                  ("Ctrl+Alt+D", "Alt+Ctrl+d"), ("RightMeta", " rightmeta "),
                                  ("Fn", "RightAlt"), ("Ctrl+Alt+D", "Ctrl+Alt+T"), ("RightMeta", "Meta+Ctrl+D")])
def test_api_and_installer_agree_on_clashes(tmp_path, d, t):
    from whisper_app.host import CHORD_CLASH, canonical_chord, chords_clash
    api = chords_clash(canonical_chord(d, "darwin"), canonical_chord(t, "darwin"), "darwin")
    sh = _installer(str(tmp_path), d, t)
    assert (sh == CHORD_CLASH) is api, (d, t, sh)
