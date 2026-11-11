"""P10 MW2: stored Wyoming listeners — ListenerStore validation and the WyomingManager lifecycle.

Listeners bind 127.0.0.1 inside a high test range (TEST_FROM-TEST_TO); peers other than loopback are simulated with a
server class whose `peer_of` returns a placeholder LAN address. The engine is a fake (no worker).
"""
import asyncio
import errno
import json
import logging
import socket
import sqlite3

import pytest
from wyoming.client import AsyncTcpClient
from wyoming.info import Describe

from test_wyoming_server import FakeEngine, describe, quiet_disconnect, send_request, text_of, tone, wait_until
from whisper_app.config import Settings
from whisper_app.db import Database
from whisper_app.wyoming_listeners import (PRESETS, Limits, ListenerInvalid, ListenerStore, NetConfig,
                                           WyomingManager, default_gateway, parse_port_range, port_range_is_bad,
                                           preset_ports)
from whisper_app.wyoming_server import ListenerServer

TEST_FROM, TEST_TO = 47100, 47199
HA = "192.168.1.60"           # placeholder: the HA Pi
GW = "172.18.0.1"             # a Docker bridge gateway (placeholder)


def net(**kw) -> NetConfig:
    return NetConfig(**{"bind": "127.0.0.1", "port_from": TEST_FROM, "port_to": TEST_TO,
                        "listen_host": "127.0.0.1", "app_host_port": 9000, "published": True, **kw})


@pytest.fixture
def db(tmp_path):
    d = Database(str(tmp_path / "app.db"))
    yield d
    d.close()


WORKERS = {"w-1"}


def store_for(db, **kw) -> ListenerStore:
    max_listeners = kw.pop("max_listeners", 8)
    return ListenerStore(db, net=net(**kw), max_listeners=max_listeners, worker_exists=lambda w: w in WORKERS)


@pytest.fixture
def store(db):
    return store_for(db)


def body(**kw) -> dict:
    return {"name": "Assist EN", "port": TEST_FROM, **kw}


def free(port: int) -> bool:
    s = socket.socket()
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


async def refused(port: int) -> bool:
    try:
        _r, w = await asyncio.open_connection("127.0.0.1", port)
    except OSError:
        return True
    w.close()
    return False


async def got_nothing(port: int) -> bool:
    """Connect, send nothing, read: a denied or capped connection is closed with zero bytes written."""
    r, w = await asyncio.open_connection("127.0.0.1", port)
    try:
        return await asyncio.wait_for(r.read(), 5) == b""
    except ConnectionResetError:
        return True
    finally:
        w.close()


def peer_server(peer: str):
    """A server class whose callers all look like `peer` (the address the TCP layer would report)."""
    def make(cfg, engine, **kw):
        return ListenerServer(cfg, engine, peer_of=lambda _w: peer, **kw)
    return make


@pytest.fixture
async def manager_for(db):
    """Factory: a manager over a fresh store; every manager is stopped at teardown."""
    made = []

    async def make(*, net_kw=None, limits=None, engines=None, platform="linux", gateway=None, server_cls=None,
                   on_result=None, start=True):
        st = ListenerStore(db, net=net(**(net_kw or {})), max_listeners=(limits or Limits()).max_listeners,
                           worker_exists=lambda w: w in WORKERS)
        eng = FakeEngine()
        m = WyomingManager(st, engines=engines if engines is not None else {("stt", "whisper"): lambda _c: eng,
                                                                                      ("stt", "parakeet"): lambda _c: eng},
                           net=st.net, limits=limits or Limits(), on_result=on_result, platform=platform,
                           gateway_fn=lambda: gateway, server_cls=server_cls or ListenerServer)
        m.fake_engine = eng
        made.append(m)
        if start:
            await m.start()
        return m

    yield make
    for m in made:
        await m.stop()


# ---------------------------------------------------------------- table
def test_table_is_created_on_a_fresh_db(db):
    cols = {r["name"] for r in db.all("PRAGMA table_info(wyoming_listeners)")}
    assert {"id", "type", "name", "name_key", "enabled", "port", "language", "engine", "model", "worker_id",
            "fallback_model", "voice", "allow", "allow_any", "keep_in_history", "vocabulary", "created_at",
            "updated_at"} <= cols
    idx = {r["name"] for r in db.all("SELECT name FROM sqlite_master WHERE type='index'"
                                     " AND tbl_name='wyoming_listeners'")}
    assert {"wyoming_listeners_port", "wyoming_listeners_name"} <= idx
    assert db.all("SELECT * FROM wyoming_listeners") == []                     # no seeding


def test_table_is_added_to_an_existing_db(tmp_path):
    """A DB from before MW2 (everything but this table, with data) gains the table on the next boot."""
    path = str(tmp_path / "old.db")
    d = Database(path)
    d.execute("DROP TABLE wyoming_listeners")
    d.execute("INSERT INTO settings(key, value) VALUES('kept', '1')")
    d.close()
    con = sqlite3.connect(path)
    assert con.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='wyoming_listeners'").fetchone()[0] == 0
    con.close()
    d = Database(path)
    try:
        assert d.one("SELECT COUNT(*) AS n FROM wyoming_listeners")["n"] == 0
        assert d.get_setting("kept") == 1
    finally:
        d.close()


# ---------------------------------------------------------------- store: create defaults and normalising
def test_create_defaults_for_speech_to_text(store):
    row = store.create({"name": "  Assist   EN ", "port": TEST_FROM})
    assert row["type"] == "stt" and row["name"] == "Assist EN" and row["engine"] == "whisper"
    assert row["model"] == "turbo" and row["language"] == "en" and row["enabled"] is True
    assert row["vocabulary"] is True and row["keep_in_history"] is False and row["allow"] == []
    assert row["allow_any"] is False and row["voice"] is None and row["worker_id"] is None
    assert row["created_at"] == row["updated_at"] and "name_key" not in row


def test_create_tts_row_defaults_dictionary_off(store):
    row = store.create({"type": "tts", "name": "Speak EN", "port": TEST_FROM + 4, "engine": "paradee",
                        "voice": "af_heart"})
    # MT: the model is the engine's (set by the store, never chosen)
    assert (row["type"], row["engine"], row["model"], row["voice"]) == ("tts", "paradee", "paradee-8m-v1.2",
                                                                        "af_heart")
    assert row["vocabulary"] is False and row["keep_in_history"] is False


def test_model_aliases_and_allow_normalised_and_deduped(store):
    row = store.create(body(model="large-v3-turbo", worker_id="w-1",
                            allow=[HA, f"{HA}/32", "192.168.1.7/24", " 192.168.1.0/24 ", "::ffff:192.168.1.60",
                                   "fd00::1/64"]))
    assert row["model"] == "turbo" and row["worker_id"] == "w-1"
    assert row["allow"] == [HA, "192.168.1.0/24", "::ffff:192.168.1.60", "fd00::/64"]
    assert json.loads(store.db.one("SELECT allow FROM wyoming_listeners")["allow"]) == row["allow"]


def test_patch_is_partial_and_keeps_the_rest(store):
    row = store.create(body(language="ar", model="large-v3", allow=[HA]))
    out = store.update(row["id"], {"name": "Assist AR"})
    assert out["name"] == "Assist AR" and out["language"] == "ar" and out["model"] == "large-v3"
    assert out["allow"] == [HA] and out["updated_at"] >= row["updated_at"]
    assert store.update("nope", {"name": "x"}) is None
    # the same name with another case is the row's own name, not taken
    assert store.update(row["id"], {"name": "ASSIST ar"})["name"] == "ASSIST ar"


# ---------------------------------------------------------------- store: every validation code
BAD = [
    ({"type": "xyz"}, "bad_type", "type"),
    ({"name": ""}, "bad_name", "name"),
    ({"name": "   "}, "bad_name", "name"),
    ({"name": "x" * 41}, "bad_name", "name"),
    ({"name": 7}, "bad_name", "name"),
    ({"port": TEST_FROM - 1}, "port_out_of_range", "port"),
    ({"port": TEST_TO + 1}, "port_out_of_range", "port"),
    ({"port": str(TEST_FROM)}, "port_out_of_range", "port"),
    ({"port": True}, "port_out_of_range", "port"),
    ({"engine": "lfm3"}, "bad_engine", "engine"),
    ({"engine": "paradee"}, "bad_engine", "engine"),
    ({"language": "fr"}, "bad_language", "language"),
    ({"model": "tiny"}, "bad_model", "model"),
    ({"worker_id": "w-gone"}, "unknown_worker", "worker_id"),
    ({"fallback_model": "turbo"}, "not_applicable", "fallback_model"),
    ({"voice": "af_heart"}, "not_applicable", "voice"),
    ({"enabled": "yes"}, "bad_value", "enabled"),
    ({"allow": ["nope"]}, "bad_allow", "allow"),
    ({"allow": [""]}, "bad_allow", "allow"),
    ({"allow": "192.168.1.60"}, "bad_allow", "allow"),
    ({"allow": [f"10.0.0.{i}" for i in range(33)]}, "bad_allow", "allow"),
    ({"allow": [7]}, "bad_allow", "allow"),
]
BAD_TTS = [
    ({"engine": "whisper"}, "bad_engine", "engine"),
    ({"language": "auto"}, "bad_language", "language"),
    ({"language": "ar"}, "bad_language", "language"),                 # paradee is English only
    ({"model": "turbo"}, "bad_model", "model"),
    ({"voice": "Heart Voice!"}, "bad_voice", "voice"),
    ({"voice": "a" * 41}, "bad_voice", "voice"),
    ({"keep_in_history": True}, "not_for_tts", "keep_in_history"),
    ({"vocabulary": True}, "not_for_tts", "vocabulary"),
]


@pytest.mark.parametrize("change,code,field", BAD)
def test_create_refuses_with_code_and_field(store, change, code, field):
    with pytest.raises(ListenerInvalid) as e:
        store.create(body(**change))
    assert (e.value.code, e.value.field) == (code, field)
    assert store.rows() == []


@pytest.mark.parametrize("change,code,field", BAD_TTS)
def test_create_tts_refuses_with_code_and_field(store, change, code, field):
    base = {"type": "tts", "name": "Speak EN", "port": TEST_FROM, "engine": "paradee", "language": "en"}
    with pytest.raises(ListenerInvalid) as e:
        store.create({**base, **change})
    assert (e.value.code, e.value.field) == (code, field)


def test_supertonic_tts_takes_arabic_and_lfm3_is_retired(store):
    row = store.create({"type": "tts", "name": "Speak AR", "port": TEST_FROM + 6, "engine": "supertonic",
                        "language": "ar", "voice": "ar_female"})
    assert (row["engine"], row["language"], row["model"]) == ("supertonic", "ar", "supertonic-3")
    with pytest.raises(ListenerInvalid) as e:
        store.create({"type": "tts", "name": "Old AR", "port": TEST_FROM + 7, "engine": "lfm3", "language": "ar"})
    assert (e.value.code, e.value.field) == ("bad_engine", "engine")        # S5


@pytest.mark.parametrize("change,code,field", [b for b in BAD if b[1] != "bad_type"] + [
    ({"type": "tts"}, "type_immutable", "type"), ({"type": "xyz"}, "type_immutable", "type")])
def test_patch_refuses_and_changes_nothing(store, change, code, field):
    row = store.create(body())
    with pytest.raises(ListenerInvalid) as e:
        store.update(row["id"], change)
    assert (e.value.code, e.value.field) == (code, field)
    assert store.row(row["id"]) == row


def test_name_taken_ignores_case_and_spacing(store):
    store.create(body())
    with pytest.raises(ListenerInvalid) as e:
        store.create(body(name="assist   en", port=TEST_FROM + 1))
    assert (e.value.code, e.value.field) == ("name_taken", "name")


def test_port_taken_counts_disabled_rows(store):
    row = store.create(body(enabled=False))
    assert row["enabled"] is False
    with pytest.raises(ListenerInvalid) as e:
        store.create(body(name="Other"))
    assert (e.value.code, e.value.field) == ("port_taken", "port")
    other = store.create(body(name="Other", port=TEST_FROM + 1))
    with pytest.raises(ListenerInvalid) as e:
        store.update(other["id"], {"port": TEST_FROM})
    assert e.value.code == "port_taken"


@pytest.mark.parametrize("port", [9000, 9001, 10320, 10400, 10203])
def test_reserved_ports_inside_the_range_are_refused(db, port):
    st = ListenerStore(db, net=NetConfig(port_from=port, port_to=port, app_host_port=10203))
    with pytest.raises(ListenerInvalid) as e:
        st.create({"name": "x", "port": port})
    assert (e.value.code, e.value.field) == ("port_reserved", "port")
    assert 10203 in st.net.reserved_ports and 1234 in st.net.reserved_ports



@pytest.mark.parametrize("port", [10200, 10201, 10300, 10302])
def test_has_usual_wyoming_ports_are_usable_in_a_10200_range(db, port):
    # 30 Oct (owner): 10200/10201 are no longer reserved (reuse HA's existing Wyoming entries: 10200/10201 TTS,
    # 10300/10302 STT); 10320 (proxy) and 10400 (openWakeWord) stay outside 10200-10302
    st = ListenerStore(db, net=NetConfig(port_from=10200, port_to=10302))
    assert st.create({"name": "x", "port": port})["port"] == port
    assert not {10200, 10201} & set(st.net.reserved_ports)

def test_too_many_listeners(db):
    st = store_for(db, max_listeners=2)
    st.create(body(name="a", port=TEST_FROM))
    st.create(body(name="b", port=TEST_FROM + 1, type="tts", engine="paradee"))   # stt + tts share the cap
    with pytest.raises(ListenerInvalid) as e:
        st.create(body(name="c", port=TEST_FROM + 2))
    assert (e.value.code, e.value.field) == ("too_many_listeners", None)


def test_integrity_error_maps_to_port_or_name_taken(store):
    row = store.create(body())
    sql = ("INSERT INTO wyoming_listeners(id, type, name, name_key, port, engine, created_at, updated_at)"
           " VALUES(?,?,?,?,?,?,?,?)")
    with pytest.raises(ListenerInvalid) as e:
        store._write(sql, ("x1", "stt", "n", "n", row["port"], "whisper", "t", "t"))
    assert e.value.code == "port_taken"
    with pytest.raises(ListenerInvalid) as e:
        store._write(sql, ("x2", "stt", "Assist EN", "assist en", TEST_FROM + 9, "whisper", "t", "t"))
    assert e.value.code == "name_taken"


def test_disable_never_fails_even_when_the_port_left_the_range(db):
    row = store_for(db).create(body(port=TEST_TO))
    narrow = store_for(db, port_to=TEST_TO - 1)
    assert narrow.set_enabled(row["id"], False)["enabled"] is False
    with pytest.raises(ListenerInvalid) as e:
        narrow.set_enabled(row["id"], True)
    assert e.value.code == "port_out_of_range"
    assert narrow.set_enabled("nope", False) is None


# ---------------------------------------------------------------- config helpers
@pytest.mark.parametrize("raw,expected", [
    ("10310-10319", (10310, 10319)), (" 20000 - 20010 ", (20000, 20010)), ("10350", (10350, 10350)),
    ("10319-10310", (10310, 10319)), ("80-90", (10310, 10319)), ("10000-10200", (10310, 10319)),
    ("abc", (10310, 10319)), ("", (10310, 10319)), ("65530-65540", (10310, 10319)), (None, (10310, 10319)),
    ("1-2-3", (10310, 10319)), ("10200-10219", (10200, 10219)), ("10200-10209", (10200, 10209)),
    ("10200-10302", (10200, 10302)), ("20000-20127", (20000, 20127)), ("20000-20128", (10310, 10319)),
])
def test_parse_port_range(raw, expected, caplog):
    assert parse_port_range(raw) == expected
    if expected == (10310, 10319) and raw != "10310-10319":
        assert any("WYOMING_PORTS" in r.getMessage() for r in caplog.records)


def test_default_gateway_reads_proc_route(tmp_path):
    p = tmp_path / "route"
    p.write_text("Iface\tDestination\tGateway \tFlags\tRefCnt\tUse\tMetric\tMask\n"
                 "eth0\t000012AC\t00000000\t0001\t0\t0\t0\t0000FFFF\n"
                 "eth0\t00000000\t010012AC\t0003\t0\t0\t0\t00000000\n")
    assert default_gateway(str(p)) == "172.18.0.1"
    assert default_gateway(str(tmp_path / "missing")) is None
    p.write_text("Iface\tDestination\tGateway\n")
    assert default_gateway(str(p)) is None


def test_settings_and_netconfig_from_env(monkeypatch, clean_env):
    for k, v in {"WYOMING_BIND": "192.168.1.50", "WYOMING_PORTS": "10300-10309", "WYOMING_MAX_CONN": "abc",
                 "WYOMING_MAX_LISTENERS": "3", "WYOMING_IDLE_SEC": "-5", "APP_HOST_PORT": "8010",
                 "WYOMING_PUBLISHED": "1", "COMPOSE_FILE": "ignored-now"}.items():
        monkeypatch.setenv(k, v)
    s = Settings()
    assert s.wyoming_max_conn == 4 and s.wyoming_max_listeners == 3 and s.wyoming_idle_sec == 30
    n = NetConfig.from_settings(s)
    assert (n.bind, n.port_from, n.port_to, n.published, n.loopback_bind) == ("192.168.1.50", 10300, 10309, True,
                                                                              False)
    assert 8010 in n.reserved_ports and Limits.from_settings(s).max_listeners == 3
    assert n.bad_ports is False
    monkeypatch.delenv("WYOMING_PUBLISHED")
    monkeypatch.delenv("WYOMING_BIND")
    n = NetConfig.from_settings(Settings())
    assert n.published is False and n.loopback_bind is True and (n.port_from, n.port_to) == (10300, 10309)


def test_published_comes_from_wyoming_published_not_compose_file(monkeypatch, clean_env):
    """W1: the override sets WYOMING_PUBLISHED=1 through `environment`; COMPOSE_FILE alone no longer counts."""
    monkeypatch.setenv("COMPOSE_FILE", "docker-compose.yml:deploy/compose.wyoming.yml")
    assert NetConfig.from_settings(Settings()).published is False
    for raw, published in (("1", True), ("true", True), (" ON ", True), ("0", False), ("", False), ("no", False)):
        monkeypatch.setenv("WYOMING_PUBLISHED", raw)
        assert NetConfig.from_settings(Settings()).published is published, raw


@pytest.mark.parametrize("raw,bad", [
    ("10310-10319", False), ("10350", False), ("", False), (None, False), ("  ", False),
    ("abc", True), ("80-90", True), ("10319-10310", True), ("10000-10200", True), ("1-2-3", True),
    ("10200-10219", False), ("10200-10302", False), ("20000-20128", True),
])
def test_port_range_is_bad(raw, bad):
    assert port_range_is_bad(raw) is bad


async def test_bad_port_range_is_a_visible_warning(manager_for, monkeypatch, clean_env):
    """W1: compose publishes the raw WYOMING_PORTS while the app falls back to the default; the overview says so."""
    monkeypatch.setenv("WYOMING_PORTS", "10350-10300")
    n = NetConfig.from_settings(Settings())
    assert (n.port_from, n.port_to, n.bad_ports) == (10310, 10319, True)
    m = await manager_for(net_kw={"bad_ports": True}, start=False)
    assert "bad_port_range" in m.overview()["warnings"]
    m2 = await manager_for(start=False)
    assert "bad_port_range" not in m2.overview()["warnings"]


# ---------------------------------------------------------------- manager: boot, info, restarts
async def test_boot_starts_enabled_listeners_only_and_info_per_language(manager_for, db):
    st = store_for(db)
    en = st.create(body(name="Assist EN", port=TEST_FROM))
    ar = st.create(body(name="Assist AR", port=TEST_FROM + 2, language="ar", model="large-v3"))
    off = st.create(body(name="Off", port=TEST_FROM + 3, enabled=False))
    m = await manager_for()
    assert m.state(en["id"]) == ("listening", None) and m.state(ar["id"]) == ("listening", None)
    assert m.state(off["id"]) == ("off", None) and await refused(TEST_FROM + 3)
    info_en, info_ar = await describe(TEST_FROM), await describe(TEST_FROM + 2)
    assert info_en.asr[0].name == "Assist EN" and info_en.asr[0].models[0].languages == ["en"]
    assert info_ar.asr[0].name == "Assist AR" and info_ar.asr[0].models[0].languages == ["ar"]
    assert info_ar.asr[0].models[0].name == "large-v3"
    pub = m.public(st.row(ar["id"]))
    assert pub["state"] == "listening" and pub["info_languages"] == ["ar"] and pub["recent"] == []


async def test_tts_rows_are_stored_but_never_bind(manager_for, db):
    st = store_for(db)
    tts = st.create({"type": "tts", "name": "Speak EN", "port": TEST_FROM + 4, "engine": "paradee",
                     "voice": "af_heart"})
    m = await manager_for()
    assert m.state(tts["id"]) == ("error", "engine_unavailable")
    assert free(TEST_FROM + 4)
    await m.apply(tts["id"])
    assert m.state(tts["id"]) == ("error", "engine_unavailable") and free(TEST_FROM + 4)
    pub = m.public(st.row(tts["id"]))
    assert pub["info_languages"] == ["en"] and pub["connections"] == 0
    presets = {p["key"]: p for p in m.presets()}
    assert presets["assist_en"]["available"] and presets["assist_ar"]["available"]
    assert not presets["speak_en"]["available"] and not presets["speak_ar"]["available"]
    # BUG-9: the test range (47100-47199) holds none of the defaults, so the presets take its lowest free ports,
    # skipping the listener on TEST_FROM + 4
    assert [p["port"] for p in m.presets()] == [TEST_FROM, TEST_FROM + 1, TEST_FROM + 2, TEST_FROM + 3]


async def test_edit_restarts_only_that_listener(manager_for, db):
    st = store_for(db)
    a = st.create(body(name="A", port=TEST_FROM))
    b = st.create(body(name="B", port=TEST_FROM + 1))
    m = await manager_for()
    srv_a, srv_b = m._slots[a["id"]].server, m._slots[b["id"]].server
    st.update(a["id"], {"name": "A2", "language": "ar"})
    await m.apply(a["id"])
    assert m._slots[a["id"]].server is not srv_a and m._slots[b["id"]].server is srv_b
    assert (await describe(TEST_FROM)).asr[0].models[0].languages == ["ar"]
    assert (await describe(TEST_FROM + 1)).asr[0].name == "B"


async def test_port_change_rebinds(manager_for, db):
    st = store_for(db)
    a = st.create(body(port=TEST_FROM))
    m = await manager_for()
    st.update(a["id"], {"port": TEST_FROM + 7})
    await m.apply(a["id"])
    assert await refused(TEST_FROM) and free(TEST_FROM)
    assert (await describe(TEST_FROM + 7)).asr[0].name == "Assist EN"


async def test_disable_enable_and_delete_free_the_port(manager_for, db):
    st = store_for(db)
    a = st.create(body(port=TEST_FROM))
    m = await manager_for()
    st.set_enabled(a["id"], False)
    await m.apply(a["id"])
    assert m.state(a["id"]) == ("off", None) and free(TEST_FROM)
    st.set_enabled(a["id"], True)
    await m.apply(a["id"])
    assert m.state(a["id"]) == ("listening", None) and not free(TEST_FROM)
    st.delete(a["id"])
    await m.remove(a["id"])
    assert free(TEST_FROM) and m.state(a["id"]) == ("off", None)
    await m.apply(a["id"])                                   # a row that is gone: forgotten, no error
    assert a["id"] not in m._slots


async def test_port_in_use_then_start_retries(manager_for, db):
    st = store_for(db)
    a = st.create(body(port=TEST_FROM + 9))
    blocker = socket.socket()
    blocker.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    blocker.bind(("127.0.0.1", TEST_FROM + 9))
    blocker.listen()
    try:
        m = await manager_for()
        assert m.state(a["id"]) == ("error", "port_in_use")
        assert m.public(st.row(a["id"]))["reason"] == "port_in_use"
    finally:
        blocker.close()
    await m.apply(a["id"])
    assert m.state(a["id"]) == ("listening", None)
    assert (await describe(TEST_FROM + 9)).asr[0].name == "Assist EN"


async def test_bind_failed_reason(manager_for, db, monkeypatch):
    st = store_for(db)
    a = st.create(body())

    async def boom(*_a, **_k):
        raise OSError(errno.EADDRNOTAVAIL, "cannot assign")

    monkeypatch.setattr(asyncio, "start_server", boom)
    m = await manager_for()
    assert m.state(a["id"]) == ("error", "bind_failed")


async def test_start_never_raises(manager_for, db, caplog):
    st = store_for(db)
    a = st.create(body())

    def factory(_cfg):
        raise RuntimeError("engine exploded with some text")

    m = await manager_for(engines={("stt", "whisper"): factory})
    assert m.state(a["id"]) == ("off", None)
    assert any("RuntimeError" in r.getMessage() for r in caplog.records)
    assert not any("exploded" in r.getMessage() for r in caplog.records)
    m2 = await manager_for(start=False)
    m2.store.rows = lambda: (_ for _ in ()).throw(sqlite3.OperationalError("db gone"))
    await m2.start()                                          # logged, not raised


# ---------------------------------------------------------------- manager: exposure rules
async def test_refuse_rule_with_a_lan_bind(manager_for, db):
    st = store_for(db, bind="192.168.1.50")
    bare = st.create(body(name="Bare", port=TEST_FROM))
    listed = st.create(body(name="Listed", port=TEST_FROM + 1, allow=[HA]))
    anyone = st.create(body(name="Any", port=TEST_FROM + 2, allow_any=True))
    m = await manager_for(net_kw={"bind": "192.168.1.50"}, server_cls=peer_server(HA))
    assert m.state(bare["id"]) == ("error", "needs_allowlist") and free(TEST_FROM)
    assert m.state(listed["id"]) == ("listening", None) and m.state(anyone["id"]) == ("listening", None)
    assert (await describe(TEST_FROM + 1)).asr[0].name == "Listed"
    w = m.warnings(st.rows())
    assert f"needs_allowlist:{bare['id']}" in w and f"lan_open:{anyone['id']}" in w
    assert not any(listed["id"] in x for x in w) and "mac_peer_hidden" not in w


async def test_allow_any_admits_any_peer_and_allowlist_denies_others(manager_for, db):
    st = store_for(db)
    st.create(body(name="Listed", port=TEST_FROM, allow=[HA]))
    st.create(body(name="Any", port=TEST_FROM + 1, allow_any=True))
    m = await manager_for(server_cls=peer_server("192.168.1.99"))
    assert (await describe(TEST_FROM + 1)).asr[0].name == "Any"
    assert await got_nothing(TEST_FROM)
    listed = next(r for r in st.rows() if r["name"] == "Listed")
    pub = m.public(listed)
    assert pub["denied"] == 1 and pub["last_denied"]["peer"] == "192.168.1.99"


@pytest.mark.parametrize("bind,allowed", [("127.0.0.1", True), ("192.168.1.50", False)])
async def test_gateway_is_trusted_only_with_a_loopback_bind(manager_for, db, bind, allowed):
    st = store_for(db, bind=bind)
    a = st.create(body(allow=[HA]))
    m = await manager_for(net_kw={"bind": bind}, gateway=GW, server_cls=peer_server(GW))
    assert m._slots[a["id"]].server.extra_allowed == ([GW] if allowed else [])
    if allowed:
        assert (await describe(TEST_FROM)).asr[0].name == "Assist EN"
    else:
        assert await got_nothing(TEST_FROM)
        assert m.public(st.row(a["id"]))["denied"] == 1


async def test_unknown_gateway_trusts_nothing_extra(manager_for, db):
    st = store_for(db)
    a = st.create(body())

    def broken():
        raise OSError("no /proc")

    m = await manager_for(start=False)
    m.gateway_fn = broken
    await m.start()
    assert m._slots[a["id"]].server.extra_allowed == []


async def test_warnings_mac_and_not_published(manager_for, db):
    st = store_for(db)
    st.create(body())
    m = await manager_for(platform="darwin", net_kw={"published": False})
    ov = m.overview()
    assert ov["platform"] == "darwin" and ov["peer_visible"] is False
    assert "mac_peer_hidden" in ov["warnings"] and "not_published" in ov["warnings"]
    m2 = await manager_for(start=False, platform=lambda: None)
    ov2 = m2.overview()
    assert m2.platform == "unknown" and ov2["peer_visible"] is False      # QA3: unknown is not "visible"
    assert "peer_unknown" in ov2["warnings"] and "mac_peer_hidden" not in ov2["warnings"]
    m3 = await manager_for(start=False, platform="linux")
    ov3 = m3.overview()
    assert ov3["peer_visible"] is True and not {"peer_unknown", "mac_peer_hidden"} & set(ov3["warnings"])


# ---------------------------------------------------------------- manager: shared limits, ring, counters
async def test_connection_budget_is_shared_across_listeners(manager_for, db):
    st = store_for(db)
    a = st.create(body(name="A", port=TEST_FROM))
    b = st.create(body(name="B", port=TEST_FROM + 1))
    m = await manager_for(limits=Limits(max_conn=4, max_conn_total=2))
    held = []
    try:
        for _ in range(2):
            c = AsyncTcpClient("127.0.0.1", TEST_FROM)
            await c.connect()
            await c.write_event(Describe().event())
            assert (await asyncio.wait_for(c.read_event(), 3)).type == "info"
            held.append(c)
        assert m.budget.in_use == 2
        assert await got_nothing(TEST_FROM + 1)                            # refused: the global cap
        assert m.public(st.row(b["id"]))["refused_cap"] == 1
        assert m.public(st.row(a["id"]))["connections"] == 2
    finally:
        for c in held:
            await quiet_disconnect(c)
    await wait_until(lambda: m.budget.in_use == 0)


async def test_ring_and_counters_survive_a_restart(manager_for, db):
    st = store_for(db)
    a = st.create(body(allow=[HA]))
    m = await manager_for(server_cls=peer_server(HA))
    assert text_of(await one(TEST_FROM)) == "hello there 1"
    # a denied peer on the same listener: restart it with another server class that reports a stranger
    m.server_cls = peer_server("192.168.1.99")
    await m.apply(a["id"])
    c = AsyncTcpClient("127.0.0.1", TEST_FROM)
    await c.connect()
    await quiet_disconnect(c)
    await wait_until(lambda: m.public(st.row(a["id"]))["denied"] == 1)
    st.update(a["id"], {"name": "Renamed"})
    m.server_cls = peer_server(HA)
    await m.apply(a["id"])
    pub = m.public(st.row(a["id"]))
    assert pub["denied"] == 1 and pub["last_denied"]["peer"] == "192.168.1.99"
    assert len(pub["recent"]) == 1 and pub["recent"][0]["heard"] == "hello there 1"
    assert pub["recent"][0]["chars"] == len("hello there 1") and pub["recent"][0]["peer"] == HA
    assert set(pub["recent"][0]) == {"at", "peer", "audio_sec", "language", "engine", "model", "worker",
                                     "fallback_from", "latency_ms", "outcome", "chars", "heard", "gpu",
                                     "model_requested", "fallback_reason", "language_probability",
                                     "language_hint", "language_mismatch", "level"}
    # delete forgets them
    st.delete(a["id"])
    await m.remove(a["id"])
    st.create(body(name="Again"))
    assert m.public(st.rows()[0])["recent"] == []


async def test_counters_never_dip_while_a_listener_restarts(manager_for, db):
    """N6: while srv.stop() is awaited, public() must still show the server's counters (folded before the await),
    and anything counted during the stop is added afterwards, never twice."""
    st = store_for(db)
    a = st.create(body())
    gate = asyncio.Event()

    class SlowStop(ListenerServer):
        async def stop(self):
            self.denied += 1                       # counted while stopping (e.g. a late deny)
            await gate.wait()
            await super().stop()

    m = await manager_for(server_cls=SlowStop)
    srv = m._slots[a["id"]].server
    srv.denied, srv.refused_cap, srv.closed_lifetime = 3, 2, 1
    before = m.public(st.row(a["id"]))
    assert (before["denied"], before["refused_cap"], before["closed_lifetime"]) == (3, 2, 1)
    restart = asyncio.create_task(m.apply(a["id"]))
    for _ in range(20):
        await asyncio.sleep(0)
        mid = m.public(st.row(a["id"]))
        assert mid["denied"] >= 3 and mid["refused_cap"] == 2 and mid["closed_lifetime"] == 1
    gate.set()
    await restart
    after = m.public(st.row(a["id"]))
    assert (after["denied"], after["refused_cap"], after["closed_lifetime"]) == (4, 2, 1)
    assert after["state"] == "listening"


async def test_stop_that_raises_still_folds_and_resets_the_slot(manager_for, db):
    """If srv.stop() raises, the counters counted during the stop are still folded, the slot is reset to "off" and
    the error reaches the caller (never swallowed)."""
    st = store_for(db)
    a = st.create(body())

    class BadStop(ListenerServer):
        async def stop(self):
            await super().stop()                   # free the port, then fail
            self.denied += 1
            raise RuntimeError("stop failed")

    m = await manager_for(server_cls=BadStop)
    slot = m._slots[a["id"]]
    slot.server.denied = 3
    with pytest.raises(RuntimeError, match="stop failed"):
        await m.remove(a["id"])
    assert slot.server is None and (slot.state, slot.reason) == ("off", None)
    assert slot.denied == 4
    assert free(TEST_FROM)


async def one(port: int):
    c = AsyncTcpClient("127.0.0.1", port)
    await c.connect()
    try:
        return await send_request(c, tone(0.5))
    finally:
        await quiet_disconnect(c)


async def test_concurrent_patches_are_serialised(manager_for, db):
    st = store_for(db)
    a = st.create(body(port=TEST_FROM))
    m = await manager_for()

    async def move(port):
        st.update(a["id"], {"port": port})
        await m.apply(a["id"])

    ports = [TEST_FROM + i for i in range(1, 9)]
    await asyncio.gather(*(move(p) for p in ports))
    final = st.row(a["id"])["port"]
    assert m.state(a["id"]) == ("listening", None) and m.port_of(a["id"]) == final
    assert all(free(p) for p in [TEST_FROM, *ports] if p != final)
    assert (await describe(final)).asr[0].name == "Assist EN"


async def test_shutdown_frees_every_port_and_later_applies_do_nothing(manager_for, db):
    st = store_for(db)
    rows = [st.create(body(name=f"L{i}", port=TEST_FROM + i)) for i in range(3)]
    m = await manager_for()
    assert not any(free(TEST_FROM + i) for i in range(3))
    await m.stop()
    assert all(free(TEST_FROM + i) for i in range(3))
    await m.apply(rows[0]["id"])
    assert free(TEST_FROM)


# ---------------------------------------------------------------- self-test
async def test_self_test_describe_and_silence(manager_for, db):
    st = store_for(db)
    a = st.create(body(language="ar", model="large-v3"))
    off = st.create(body(name="Off", port=TEST_FROM + 1, enabled=False))
    m = await manager_for()
    out = await m.self_test(a["id"])
    assert out["info_ok"] is True and out["languages"] == ["ar"] and out["transcript_ok"] is True
    assert out["error"] is None and isinstance(out["latency_ms"], int)
    assert len(m.fake_engine.calls) == 1 and len(m.fake_engine.calls[0].pcm) == 16000      # 1 s at 16 kHz
    with pytest.raises(LookupError):
        await m.self_test(off["id"])


def test_presets_match_the_owner_decisions():
    by = {p["key"]: p for p in PRESETS}
    assert (by["assist_en"]["port"], by["assist_en"]["model"], by["assist_en"]["language"]) == (10300, "large-v3", "en")
    assert (by["assist_ar"]["port"], by["assist_ar"]["model"], by["assist_ar"]["language"]) == (10302, "turbo-ar",
                                                                                               "ar")      # #68
    assert (by["speak_en"]["engine"], by["speak_en"]["voice"]) == ("paradee", "af_heart")
    assert (by["speak_ar"]["engine"], by["speak_ar"]["voice"], by["speak_ar"]["port"]) == ("supertonic", "ar_female",
                                                                                                10201)
    assert by["speak_en"]["port"] == 10200 and by["assist_en"]["engine"] == "whisper"
    assert [p["key"] for p in PRESETS] == ["speak_en", "speak_ar", "assist_en", "assist_ar"]
    assert by["speak_ar"]["model"] == "supertonic-3" and "speak_en_lfm3" not in by   # S5


# ---------------------------------------------------------------- BUG-9: preset ports follow WYOMING_PORTS
DEFAULT_PRESET_PORTS = {p["key"]: p["port"] for p in PRESETS}


def test_preset_ports_keep_their_defaults_inside_the_default_range():
    n = net(port_from=10200, port_to=10302)
    assert preset_ports(n, set()) == DEFAULT_PRESET_PORTS


def test_preset_ports_move_off_ports_listeners_use():
    n = net(port_from=10200, port_to=10302)
    got = preset_ports(n, {10200, 10300})
    # the others keep their defaults; the two displaced presets take the lowest free ports, in preset order
    assert got == {"speak_en": 10202, "speak_ar": 10201, "assist_en": 10203, "assist_ar": 10302}


def test_preset_ports_follow_a_range_without_the_defaults():
    """The default range 10310-10319 holds none of the owner's ports: every preset takes the lowest free port."""
    n = net(port_from=10310, port_to=10319)
    got = preset_ports(n, {10310})
    assert got == {"speak_en": 10311, "speak_ar": 10312, "assist_en": 10313, "assist_ar": 10314}
    assert preset_ports(n, {10310}) == got                                          # deterministic


def test_preset_ports_skip_reserved_ports():
    n = net(port_from=9000, port_to=9006, app_host_port=9002, proxy_port=9004)    # 9000/9001 are always reserved
    assert preset_ports(n, {9003}) == {"speak_en": 9005, "speak_ar": 9006, "assist_en": None,
                                       "assist_ar": None}
    # a default that is reserved is not kept either
    n = net(port_from=10200, port_to=10302, app_host_port=10302)
    assert preset_ports(n, set())["assist_ar"] == 10202


def test_a_full_range_lists_presets_unavailable_with_no_free_port():
    n = net(port_from=10310, port_to=10312)
    assert preset_ports(n, {10311}) == {"speak_en": 10310, "speak_ar": 10312, "assist_en": None,
                                        "assist_ar": None}


async def test_overview_presets_report_in_range_ports(manager_for, db):
    st = store_for(db, port_from=10200, port_to=10302)
    for i, port in enumerate((10200, 10201, 10300, 10302)):
        st.create(body(name=f"L{i}", port=port, enabled=False))
    m = await manager_for(net_kw={"port_from": 10200, "port_to": 10302}, start=False)
    ps = m.overview()["presets"]
    assert [p["port"] for p in ps] == [10202, 10203, 10204, 10205]
    for p in ps:                                       # the form can save every port the API hands out
        assert 10200 <= p["port"] <= 10302 and p["port"] not in m.net.reserved_ports


async def test_overview_presets_without_room_are_unavailable(manager_for, db):
    st = store_for(db, port_from=TEST_FROM, port_to=TEST_FROM + 1)
    st.create(body(name="A", port=TEST_FROM, enabled=False))
    m = await manager_for(net_kw={"port_from": TEST_FROM, "port_to": TEST_FROM + 1}, start=False)
    ps = m.presets()
    first = ps[0]                                      # the first preset in order takes the one free port
    assert (first["key"], first["port"], first["reason"]) == ("speak_en", TEST_FROM + 1, None)
    rest = ps[1:]
    assert all(p["available"] is False and p["reason"] == "no_free_port" for p in rest)
    assert [p["port"] for p in rest] == [10201, 10300, 10302]       # the preset default, never saveable here


# ---------------------------------------------------------------- logs
async def test_manager_logs_carry_no_transcript_text(manager_for, db, caplog):
    caplog.set_level(logging.DEBUG)
    st = store_for(db)
    st.create(body(name="A", port=TEST_FROM))
    st.create(body(name="B", port=TEST_FROM + 1, language="ar"))
    m = await manager_for()
    m.fake_engine.text = "zq-secret-phrase-4410"
    for port in (TEST_FROM, TEST_FROM + 1):
        assert "zq-secret-phrase-4410" in text_of(await one(port))
    await m.self_test(st.rows()[0]["id"])
    assert caplog.records and not any("zq-secret" in r.getMessage() for r in caplog.records)
