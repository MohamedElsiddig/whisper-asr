"""DR-1 independent QA (qa-engineer, 30 Oct): LFM3 English voices, the "Speak EN (LFM3)" preset, per-language voices,
and the owner's "no TTS download unless explicitly asked" rule — the paths the builder's own tests do not reach.

Covers: rows stored before the upgrade (MT and MW2 shapes, written straight into SQLite), cross-language refusals on
every engine, language/engine edits, Wyoming `info`/`synthesize` voice resolution (unknown, other engine's, empty,
listener-own default), the console sample and its cache, `/v1/audio/speech` defaults and refusals, the listener Test
sentence per language, and no-download after failures (failed download, worker offline, worker child failed, a model
deleted under a listener, a cancelled download, boot with partial/corrupt files). Fakes only: no network, no GPU."""
import asyncio
import json
from pathlib import Path

import pytest
from wyoming.client import AsyncTcpClient
from wyoming.tts import Synthesize, SynthesizeVoice

from test_tts_dr1_lfm3_english import TtsWorkerFake, worker_with
from test_tts_no_auto_download import assert_nothing_downloaded, wy_synthesize
from test_voice_models import Hub
from test_wyoming_listeners import TEST_FROM, db, manager_for, store, store_for  # noqa: F401 - fixtures
from test_wyoming_listeners_tts import engines, tts_body
from test_wyoming_server import describe, quiet_disconnect
from tts_fakes import Companion, StCompanion, fake_lfm3, fake_supertonic, tts_app, FakeTts
from whisper_app import voice_models as vm
from whisper_app.ids import now_iso, ulid
from whisper_app.tts import SAMPLE
from whisper_app.worker_client import WorkerOffline, WorkerTtsError
from whisper_app.wyoming_listeners import PRESETS, ListenerInvalid

FROM = 47800
PARADEE = "paradee-8m-v1.2"
LFM3 = "lfm3-audio-2b-q8"


@pytest.fixture
def tts_settings(settings):
    settings.wyoming_listen_host = "127.0.0.1"
    settings.wyoming_ports = f"{FROM}-{FROM + 99}"
    return settings


@pytest.fixture
def starts(monkeypatch):
    seen: list[str] = []
    real = vm.VoiceDownloader.start

    def watch(self, model):
        seen.append(model.id)
        return real(self, model)
    monkeypatch.setattr(vm.VoiceDownloader, "start", watch)
    return seen


def raw_insert(db, *, name, port, engine, language=None, voice=None, model=None, typ="tts", enabled=True):
    """A row as an older build stored it (no re-validation): `language=None` omits the column (DB default)."""
    cols = {"id": ulid(), "type": typ, "name": name, "name_key": name.casefold(), "enabled": int(enabled),
            "port": port, "engine": engine, "model": model, "voice": voice, "allow": "[]", "allow_any": 0,
            "keep_in_history": 0, "vocabulary": 0, "created_at": now_iso(), "updated_at": now_iso()}
    if language is not None:
        cols["language"] = language
    db.execute(f"INSERT INTO wyoming_listeners({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})",
               tuple(cols.values()))
    return cols["id"]


async def speak(port: int, voice):
    """synthesize with `voice` (None: no voice object; a str, also "", as the name); the final event."""
    c = AsyncTcpClient("127.0.0.1", port)
    await c.connect()
    try:
        v = None if voice is None else SynthesizeVoice(name=voice)
        await c.write_event(Synthesize(text="The kitchen light is on.", voice=v).event())
        while True:
            ev = await asyncio.wait_for(c.read_event(), 5)
            if ev is None or ev.type in ("audio-stop", "error"):
                return ev
    finally:
        await quiet_disconnect(c)


# ================================================================ upgrade: rows stored by older builds
async def test_mt_lfm3_arabic_row_moves_to_supertonic_after_upgrade(manager_for, db):
    """Supertonic S3: an MT-era "Speak AR" (lfm3, ar, voice ar_male, model stored) becomes a Supertonic listener on
    the same port, name and enabled state; the retired male voice becomes ar_female; edits keep working."""
    lid = raw_insert(db, name="Speak AR", port=TEST_FROM + 6, engine="lfm3", language="ar", voice="ar_male",
                     model=LFM3)
    st = fake_supertonic()
    m = await manager_for(engines=engines(supertonic=st))
    assert m.state(lid) == ("listening", None)
    info = (await describe(TEST_FROM + 6)).tts[0]
    assert [v.name for v in info.voices] == ["ar_female"]
    assert (await speak(TEST_FROM + 6, None)).type == "audio-stop"
    assert st.calls[-1][1] == "ar_female"
    row = m.store.update(lid, {"name": "Speak AR 2"})                # an unrelated edit re-validates fine
    assert (row["engine"], row["language"], row["voice"], row["model"]) == ("supertonic", "ar", "ar_female",
                                                                            "supertonic-3")
    row = m.store.set_enabled(lid, True)
    assert (row["language"], row["voice"]) == ("ar", "ar_female")


async def test_mt_lfm3_row_with_no_voice_or_model_stored_becomes_supertonic(manager_for, db):
    lid = raw_insert(db, name="Speak AR", port=TEST_FROM + 6, engine="lfm3", language="ar")
    st = fake_supertonic()
    m = await manager_for(engines=engines(supertonic=st))
    assert (await speak(TEST_FROM + 6, None)).type == "audio-stop"
    assert st.calls[-1][1] == "ar_female"
    row = m.store.update(lid, {"enabled": True})
    assert (row["engine"], row["language"], row["voice"], row["model"]) == ("supertonic", "ar", "ar_female",
                                                                            "supertonic-3")


async def test_mt_paradee_speak_en_row_is_unchanged_after_upgrade(manager_for, db):
    lid = raw_insert(db, name="Speak EN", port=TEST_FROM + 4, engine="paradee", language="en", voice="bm_fable",
                     model=PARADEE)
    paradee = FakeTts("paradee")
    m = await manager_for(engines=engines(paradee=paradee))
    info = (await describe(TEST_FROM + 4)).tts[0]
    assert [v.name for v in info.voices] == ["af_heart", "am_puck", "bm_fable", "bf_isabella"]
    assert (await speak(TEST_FROM + 4, None)).type == "audio-stop"
    assert (await speak(TEST_FROM + 4, "en_female")).type == "audio-stop"   # an LFM3 voice -> the listener's own
    assert [v for _p, v in paradee.calls] == ["bm_fable", "bm_fable"]
    row = m.store.update(lid, {"name": "Speak EN"})
    assert (row["engine"], row["port"], row["language"], row["voice"]) == ("paradee", TEST_FROM + 4, "en",
                                                                           "bm_fable")


async def test_lfm3_row_stored_without_a_language_stays_arabic_on_supertonic(manager_for, db):
    """QA-DR1-1: the store's one-time migration puts a pre-DR-1 LFM3 row (DB default 'en') back to Arabic, and
    Supertonic S3 then moves it to Supertonic."""
    lid = raw_insert(db, name="Speak AR", port=TEST_FROM + 6, engine="lfm3")          # language column omitted
    st = fake_supertonic()
    m = await manager_for(engines=engines(supertonic=st))
    assert (await speak(TEST_FROM + 6, None)).type == "audio-stop"
    assert st.calls[-1][1] == "ar_female"
    assert (m.store.row(lid)["engine"], m.store.row(lid)["language"]) == ("supertonic", "ar")


async def test_lfm3_row_stored_without_a_language_after_the_migration(manager_for, db, caplog):
    """QA-DR1-1 (fixed) + Supertonic S3: a pre-DR-1 row with an Arabic voice is Arabic again and then Supertonic;
    a genuine DR-1 English row (an `en_*` voice) and Paradee rows are left alone; a second open changes nothing and
    logs nothing."""
    lid = raw_insert(db, name="Speak AR", port=TEST_FROM + 6, engine="lfm3", voice="ar_male")
    en = raw_insert(db, name="Speak EN (LFM3)", port=TEST_FROM + 5, engine="lfm3", language="en", voice="en_male")
    par = raw_insert(db, name="Speak EN", port=TEST_FROM + 4, engine="paradee", voice="af_heart")
    st = fake_supertonic()
    with caplog.at_level("INFO", logger="whisper_app.wyoming"):
        m = await manager_for(engines=engines(supertonic=st))
    assert sum("set back to Arabic" in r.getMessage() for r in caplog.records) == 1
    assert sum("moved to Supertonic 3" in r.getMessage() for r in caplog.records) == 1
    assert (m.store.row(lid)["engine"], m.store.row(lid)["language"], m.store.row(lid)["voice"]) == (
        "supertonic", "ar", "ar_female")
    assert (m.store.row(en)["engine"], m.store.row(en)["language"], m.store.row(en)["voice"]) == (
        "lfm3", "en", "en_male")
    assert m.store.row(par)["language"] == "en"
    info = (await describe(TEST_FROM + 6)).tts[0]
    assert [v.name for v in info.voices] == ["ar_female"]
    assert (await speak(TEST_FROM + 6, None)).type == "audio-stop"
    assert st.calls[-1][1] == "ar_female"
    assert m.store.update(lid, {"name": "Renamed"})["name"] == "Renamed"
    caplog.clear()
    with caplog.at_level("INFO", logger="whisper_app.wyoming"):
        assert store_for(db)._migrate_lfm3_language() == 0      # idempotent
        assert store_for(db)._migrate_lfm3_arabic_to_supertonic() == 0
    assert "set back to Arabic" not in caplog.text and "moved to Supertonic" not in caplog.text


def test_speak_en_preset_is_still_paradee_on_10314():
    by = {p["key"]: p for p in PRESETS}
    assert {k: by["speak_en"][k] for k in ("port", "language", "engine", "model", "voice")} == \
        {"port": 10314, "language": "en", "engine": "paradee", "model": PARADEE, "voice": "af_heart"}
    assert {k: by["speak_ar"][k] for k in ("port", "language", "engine", "model", "voice")} == \
        {"port": 10316, "language": "ar", "engine": "supertonic", "model": "supertonic-3", "voice": "ar_female"}
    assert by["speak_en_lfm3"]["port"] not in {p["port"] for p in PRESETS if p["key"] != "speak_en_lfm3"}


# ================================================================ cross-language refusals
@pytest.mark.parametrize("engine,language,voice", [
    ("paradee", "en", "en_female"),          # an LFM3 English voice on Paradee
    ("paradee", "en", "en_male"),
    ("lfm3", "en", "af_heart"),              # a Paradee voice on LFM3
    ("supertonic", "ar", "af_heart"),
    ("supertonic", "ar", "ar_male"),         # female only
    ("lfm3", "en", "female"),                # the worker's raw names are not listener voices
    ("lfm3", "en", "EN_FEMALE"),
])
def test_foreign_voices_are_refused(store, engine, language, voice):
    with pytest.raises(ListenerInvalid) as e:
        store.create(tts_body(engine=engine, language=language, voice=voice))
    assert (e.value.code, e.value.field) == ("bad_voice", "voice")


def test_paradee_still_refuses_arabic(store):
    with pytest.raises(ListenerInvalid) as e:
        store.create(tts_body(language="ar"))
    assert e.value.code == "bad_language"


def test_explicit_mismatch_on_a_language_change_is_refused_and_nothing_is_written(store):
    row = store.create(tts_body(name="LFM3 EN", engine="lfm3", language="en", voice="en_male"))
    with pytest.raises(ListenerInvalid) as e:
        store.update(row["id"], {"language": "ar", "voice": "en_male"})
    assert e.value.code == "bad_language"          # LFM3 no longer speaks Arabic (Supertonic S3)
    after = store.row(row["id"])
    assert (after["language"], after["voice"]) == ("en", "en_male")


# ================================================================ language / engine edits
def test_lfm3_english_to_supertonic_moves_to_ar_female(store):
    row = store.create(tts_body(name="LFM3 EN", engine="lfm3", language="en", voice="en_male"))
    out = store.update(row["id"], {"engine": "supertonic", "language": "ar"})
    assert (out["engine"], out["language"], out["model"], out["voice"]) == ("supertonic", "ar", "supertonic-3",
                                                                           "ar_female")


def test_same_language_patch_keeps_the_voice(store):
    row = store.create(tts_body(name="LFM3 EN", engine="lfm3", language="en", voice="en_male"))
    out = store.update(row["id"], {"language": "en"})
    assert out["voice"] == "en_male"


def test_explicit_null_voice_takes_the_language_default(store):
    row = store.create(tts_body(name="LFM3 EN", engine="lfm3", language="en", voice="en_male"))
    out = store.update(row["id"], {"voice": None})
    assert out["voice"] == "en_female"


def test_supertonic_arabic_to_paradee_english(store):
    row = store.create(tts_body(name="ST AR", engine="supertonic"))
    out = store.update(row["id"], {"engine": "paradee", "language": "en"})
    assert (out["engine"], out["language"], out["model"], out["voice"]) == ("paradee", "en", PARADEE, "af_heart")


def test_lfm3_english_to_paradee_keeps_english_with_paradee_default(store):
    row = store.create(tts_body(name="LFM3 EN", engine="lfm3", language="en", voice="en_male"))
    out = store.update(row["id"], {"engine": "paradee"})
    assert (out["engine"], out["language"], out["voice"]) == ("paradee", "en", "af_heart")


def test_supertonic_arabic_to_paradee_without_language_is_bad_language(store):
    row = store.create(tts_body(name="ST AR", engine="supertonic"))
    with pytest.raises(ListenerInvalid) as e:
        store.update(row["id"], {"engine": "paradee"})
    assert e.value.code == "bad_language"


def test_unknown_language_is_bad_language_not_bad_voice(store):
    row = store.create(tts_body(name="LFM3 EN", engine="lfm3", language="en"))
    with pytest.raises(ListenerInvalid) as e:
        store.update(row["id"], {"language": "fr"})
    assert e.value.code == "bad_language"


def test_null_language_on_create_is_bad_language(store):
    with pytest.raises(ListenerInvalid) as e:
        store.create(tts_body(engine="lfm3", language=None))
    assert e.value.code == "bad_language"


# ================================================================ Wyoming voice resolution per listener
async def test_ha_voice_resolution_on_the_lfm3_and_supertonic_listeners(manager_for, db):
    st_store = store_for(db)
    en = st_store.create(tts_body(name="EN", port=TEST_FROM + 5, engine="lfm3", language="en", voice="en_male"))
    ar = st_store.create(tts_body(name="AR", port=TEST_FROM + 6, engine="supertonic"))
    lfm3, st = fake_lfm3(), fake_supertonic()
    m = await manager_for(engines=engines(lfm3=lfm3, supertonic=st))
    en_cases = [(TEST_FROM + 5, "nonexistent", "en_male", "unknown"),    # unknown -> the listener's own voice
                (TEST_FROM + 5, "af_heart", "en_male", "unknown"),       # Paradee's voice
                (TEST_FROM + 5, "", "en_male", "default"),               # empty name = no choice
                (TEST_FROM + 5, "en_female", "en_female", "ha")]
    ar_cases = [(TEST_FROM + 6, "en_female", "ar_female", "unknown"),    # English on the Arabic port
                (TEST_FROM + 6, "ar_male", "ar_female", "unknown"),      # the retired male voice
                (TEST_FROM + 6, "ar_female", "ar_female", "ha"),
                (TEST_FROM + 6, "x" * 60, "ar_female", "unknown")]
    for port, asked, _want, _src in en_cases + ar_cases:
        assert (await speak(port, asked)).type == "audio-stop", asked
    assert [v for _p, v in lfm3.calls] == [c[2] for c in en_cases]
    assert [v for _p, v in st.calls] == [c[2] for c in ar_cases]
    ring = m._slots[en["id"]].ring.list()[::-1] + m._slots[ar["id"]].ring.list()[::-1]
    assert [e["voice_source"] for e in ring] == [c[3] for c in en_cases + ar_cases]
    notes = [e.get("requested_voice") for e in ring]
    assert notes[1] == "af_heart" and len(notes[-1]) <= 40


async def test_paradee_info_unchanged_and_lfm3_voice_refused_there(manager_for, db):
    st = store_for(db)
    st.create(tts_body())
    paradee = FakeTts("paradee")
    await manager_for(engines=engines(paradee=paradee))
    info = (await describe(TEST_FROM + 4)).tts[0]
    assert [(v.name, v.languages) for v in info.voices] == [("af_heart", ["en"]), ("am_puck", ["en"]),
                                                           ("bm_fable", ["en"]), ("bf_isabella", ["en"])]
    assert (await speak(TEST_FROM + 4, "en_male")).type == "audio-stop"
    assert paradee.calls[-1][1] == "af_heart"


# ================================================================ through the real app (fake worker / companion)
class Worker2(TtsWorkerFake):
    """TtsWorkerFake + every other worker TTS route recorded, plus knobs for failure states."""

    def __init__(self, installed=True, *, dl=None, status_exc=None, state="stopped", speak_missing=False):
        super().__init__(installed)
        self.dl = dl or {"status": "idle", "model_id": None}
        self.status_exc, self.state, self.speak_missing = status_exc, state, speak_missing
        self.other_calls: list[str] = []

    def bind(self, worker):
        super().bind(worker)
        for name in ("tts_load", "tts_unload", "tts_cancel_download", "tts_delete"):
            setattr(worker, name, self._recorder(name))
        return worker

    def _recorder(self, name):
        async def call(*a, **kw):
            self.other_calls.append(name)
            return {"ok": True}
        return call

    async def tts_status(self):
        if self.status_exc is not None:
            raise self.status_exc
        return {"supported": True, "installed": self.installed, "loaded": False, "state": self.state,
                "vram_mb": 3300}

    async def tts_models(self):
        out = await super().tts_models()
        out["download"] = dict(self.dl)
        return out

    async def tts_speak(self, text, voice, lang, seed=424242, model_id=None, timeout=None, first_byte_timeout=None):
        if self.speak_missing:
            raise WorkerTtsError("model_missing", 409, {"error": "model_missing"})
        async for c in super().tts_speak(text, voice, lang, seed, model_id, timeout, first_byte_timeout):
            yield c


async def test_sample_default_voice_cache_and_refusals(tts_settings):
    tts = Worker2()
    async with tts_app(tts_settings, companion=Companion(loaded=False), worker=worker_with(tts)) as h:
        c = h.client
        r = await c.post("/api/tts/sample", json={"model": LFM3})            # no voice: the English default
        assert r.status_code == 200
        assert (await c.post("/api/tts/sample", json={"model": LFM3, "voice": "en_female"})).status_code == 200
        assert (await c.post("/api/tts/sample", json={"model": LFM3, "voice": "en_male"})).status_code == 200
        r = await c.post("/api/tts/sample", json={"model": LFM3, "voice": "ar_female"})    # retired from LFM3
        assert r.status_code == 422 and r.json()["code"] == "unknown_voice"
        r = await c.post("/api/tts/sample", json={"model": LFM3, "voice": "af_heart"})
        assert r.status_code == 422 and r.json()["code"] == "unknown_voice"
        r = await c.post("/api/tts/sample", json={"model": PARADEE, "voice": "en_female"})
        assert r.status_code == 422 and r.json()["code"] == "unknown_voice"
    # no voice + explicit en_female hit the cache; en_male once; nothing was spoken for the refusals
    assert tts.speak_calls == [("female", "en", len(SAMPLE["en"])), ("male", "en", len(SAMPLE["en"]))]
    assert tts.download_calls == [] and tts.other_calls == []


async def test_openai_speech_defaults_and_cross_engine_refusals(tts_settings):
    tts = Worker2()
    async with tts_app(tts_settings, companion=Companion(loaded=False), worker=worker_with(tts)) as h:
        c = h.client
        r = await c.post("/v1/audio/speech", json={"model": "lfm3", "input": "Hello."})
        assert r.status_code == 200
        r = await c.post("/v1/audio/speech", json={"model": "lfm3", "input": "Hello.", "voice": "en_female",
                                                   "response_format": "pcm"})
        assert r.status_code == 200
        r = await c.post("/openai/v1/audio/speech", json={"model": "lfm3", "input": "Hello.", "voice": "en_male"})
        assert r.status_code == 200
        r = await c.post("/v1/audio/speech", json={"model": "lfm3", "input": "Hello.", "voice": "af_heart"})
        assert r.status_code == 422
        r = await c.post("/v1/audio/speech", json={"model": "paradee", "input": "Hello.", "voice": "en_female"})
        assert r.status_code == 422
    assert [(v, lang) for v, lang, _n in tts.speak_calls] == [("female", "en"), ("female", "en"), ("male", "en")]
    assert tts.download_calls == []


async def test_listener_test_speaks_the_sentence_of_its_language(tts_settings):
    tts, comp = Worker2(), StCompanion()
    async with tts_app(tts_settings, companion=comp, worker=worker_with(tts)) as h:
        c = h.client
        ids = []
        for i, (engine, lang, voice) in enumerate((("lfm3", "en", "en_male"), ("supertonic", "ar", "ar_female"))):
            r = await c.post("/api/wyoming/listeners", json={"type": "tts", "name": f"L{lang}", "port": FROM + i,
                                                             "engine": engine, "language": lang, "voice": voice})
            assert r.status_code == 201, r.text
            ids.append(r.json()["id"])
        for lid in ids:
            t = (await c.post(f"/api/wyoming/listeners/{lid}/test")).json()
            assert t["ok"] is True, t
        # LFM3 can no longer be switched to Arabic (Supertonic S3)
        r = await c.patch(f"/api/wyoming/listeners/{ids[0]}", json={"language": "ar"})
        assert r.status_code == 422 and r.json()["code"] == "bad_language"
        t = (await c.post(f"/api/wyoming/listeners/{ids[1]}/test")).json()
        assert t["ok"] is True and t["voices"] == ["ar_female"]
    assert tts.speak_calls == [("male", "en", len(SAMPLE["en"]))]
    assert [b["text"] for b in comp.st_bodies] == [SAMPLE["ar"], SAMPLE["ar"]]
    assert tts.download_calls == [] and tts.other_calls == []


async def test_models_list_and_overview_presets_through_the_api(tts_settings):
    tts = Worker2()
    async with tts_app(tts_settings, companion=Companion(loaded=False), worker=worker_with(tts)) as h:
        ov = (await h.client.get("/api/wyoming")).json()
    keys = [(p["key"], p["port"], p["engine"]) for p in ov["presets"] if p["type"] == "tts"]
    # BUG-9: the ports follow the configured range (FROM..FROM+99 here); the two STT presets take FROM and FROM+1
    assert keys == [("speak_en", FROM + 2, "paradee"), ("speak_en_lfm3", FROM + 3, "lfm3"),
                    ("speak_ar", FROM + 4, "supertonic")]
    assert ov["listeners"] == []


# ================================================================ no download unless asked: failure paths
async def use_everything(h, lids_ports):
    c = h.client
    for _ in range(3):
        assert (await c.get("/api/tts/models")).status_code == 200
        assert (await c.get("/api/wyoming")).status_code == 200
    for lid, port, voice in lids_ports:
        await c.post(f"/api/wyoming/listeners/{lid}/test")
        await wy_synthesize(port, voice)
        await c.patch(f"/api/wyoming/listeners/{lid}", json={"enabled": False})
        await c.patch(f"/api/wyoming/listeners/{lid}", json={"enabled": True})
    for model, voice in ((LFM3, "en_female"), (LFM3, None), (PARADEE, None)):
        await c.post("/api/tts/sample", json={"model": model, **({"voice": voice} if voice else {})})
    for model, voice in (("lfm3", "en_male"), ("lfm3", None), ("paradee", None)):
        await c.post("/v1/audio/speech", json={"model": model, "input": "Hello.",
                                               **({"voice": voice} if voice else {})})


async def make_listeners(h):
    out = []
    for i, p in enumerate(q for q in PRESETS if q["type"] == "tts"):
        body = {k: p[k] for k in ("type", "name", "language", "engine", "model", "voice")}
        r = await h.client.post("/api/wyoming/listeners", json={**body, "port": FROM + 10 + i})
        assert r.status_code == 201, r.text
        out.append((r.json()["id"], FROM + 10 + i, p["voice"]))
    return out


@pytest.mark.parametrize("label,kw", [
    ("worker download failed", {"dl": {"status": "failed", "model_id": LFM3, "error": "network"}}),
    ("worker download cancelled", {"dl": {"status": "cancelled", "model_id": LFM3}}),
    ("worker offline", {"status_exc": WorkerOffline("down")}),
    ("worker child failed", {"state": "failed"}),
    ("worker child starting", {"state": "starting"}),
])
async def test_no_download_after_worker_failures(tts_settings, starts, label, kw):
    hub = Hub()
    tts = Worker2(installed=False, **kw)
    root = Path(tts_settings.tts_models_dir)
    async with tts_app(tts_settings, companion=Companion(loaded=False), hub=hub.handler,
                       worker=worker_with(tts)) as h:
        lids = await make_listeners(h)
        await use_everything(h, lids)
        await asyncio.sleep(0.05)
        assert_nothing_downloaded(h, hub, tts, starts, root)
        assert tts.other_calls == [], (label, tts.other_calls)          # no tts_load / unload / delete either


async def test_model_deleted_under_a_listener_answers_missing_and_never_refetches(tts_settings, starts):
    """The worker said installed, then the weights went (owner delete on the worker): speak -> model_missing."""
    hub = Hub()
    tts = Worker2(installed=True, speak_missing=True)
    root = Path(tts_settings.tts_models_dir)
    async with tts_app(tts_settings, companion=Companion(loaded=False), hub=hub.handler,
                       worker=worker_with(tts)) as h:
        lids = await make_listeners(h)
        lfm3_en = next(x for x in lids if x[2] == "en_female")
        ev = await wy_synthesize(lfm3_en[1], "en_female")
        assert ev.type == "error" and ev.data.get("code") == "model_missing"
        for _ in range(3):                                              # retries after the failure
            t = (await h.client.post(f"/api/wyoming/listeners/{lfm3_en[0]}/test")).json()
            assert t["ok"] is False and t["error"] == "model_missing"
        await use_everything(h, lids)
        assert_nothing_downloaded(h, hub, tts, starts, root)
        assert tts.other_calls == []


async def test_a_failed_paradee_download_is_never_retried_on_its_own(tts_settings, starts):
    hub = Hub(status=404)
    tts = Worker2(installed=False)
    async with tts_app(tts_settings, companion=Companion(loaded=False), hub=hub.handler,
                       worker=worker_with(tts)) as h:
        r = await h.client.post(f"/api/tts/models/{PARADEE}/download")
        assert r.status_code == 202
        dl = h.app.state.services.voice_models.downloader
        for _ in range(200):
            if not dl.running:
                break
            await asyncio.sleep(0.01)
        assert dl.state["status"] == "failed"
        n_urls = len(hub.urls)
        lids = await make_listeners(h)
        await use_everything(h, lids)
        await asyncio.sleep(0.1)
        assert starts == [PARADEE] and len(hub.urls) == n_urls        # the one explicit try, nothing after it
        row = next(m for m in (await h.client.get("/api/tts/models")).json()["models"] if m["id"] == PARADEE)
        assert row["state"] == "failed"
    assert tts.download_calls == []


async def test_a_cancelled_paradee_download_is_not_restarted(tts_settings, starts):
    gate = asyncio.Event()
    hub = Hub(gate=gate)
    async with tts_app(tts_settings, companion=Companion(loaded=False), hub=hub.handler,
                       worker=worker_with(Worker2(installed=False))) as h:
        assert (await h.client.post(f"/api/tts/models/{PARADEE}/download")).status_code == 202
        await asyncio.sleep(0.05)
        assert (await h.client.post(f"/api/tts/models/{PARADEE}/download/cancel")).status_code == 200
        gate.set()
        lids = await make_listeners(h)
        await use_everything(h, lids)
        await asyncio.sleep(0.1)
        assert starts == [PARADEE]
        assert h.app.state.services.voice_models.downloader.state["status"] == "cancelled"


async def test_boot_with_partial_and_corrupt_files_downloads_nothing(tts_settings, starts):
    """Boot recovery: a `.part` left by a killed download is swept; a marker whose files are short is `absent`
    (never "repaired" by a fetch); listeners saved before come up without fetching."""
    root = Path(tts_settings.tts_models_dir)
    folder = root / PARADEE
    folder.mkdir(parents=True)
    (folder / "config.json.part").write_bytes(b"x" * 10)
    (folder / "onnx").mkdir()
    (folder / "onnx" / "paradee_int8.onnx").write_bytes(b"short")
    model = vm.REGISTRY[PARADEE]
    (folder / vm.MARKER).write_text(json.dumps({"model_id": PARADEE, "revision": model.revision}))
    hub = Hub()
    tts = Worker2(installed=False)
    async with tts_app(tts_settings, companion=Companion(loaded=False), worker=worker_with(Worker2(False))) as h:
        await make_listeners(h)                                         # saved, enabled
    async with tts_app(tts_settings, companion=Companion(loaded=False), hub=hub.handler,
                       worker=worker_with(tts)) as h:
        await asyncio.sleep(0.1)
        assert not (folder / "config.json.part").exists()
        rows = (await h.client.get("/api/wyoming")).json()["listeners"]
        assert len(rows) == 3 and all(r["state"] == "listening" for r in rows)
        lids = [(r["id"], r["port"], r["voice"]) for r in rows]
        await use_everything(h, lids)
        row = next(m for m in (await h.client.get("/api/tts/models")).json()["models"] if m["id"] == PARADEE)
        assert row["state"] == "absent"
        assert starts == [] and hub.urls == [] and tts.download_calls == [] and tts.other_calls == []
        assert h.companion.loads == []                                  # nothing half-there was loaded either


async def test_language_edits_on_an_lfm3_listener_download_nothing(tts_settings, starts):
    hub = Hub()
    tts = Worker2(installed=False)
    async with tts_app(tts_settings, companion=Companion(loaded=False), hub=hub.handler,
                       worker=worker_with(tts)) as h:
        r = await h.client.post("/api/wyoming/listeners", json={"type": "tts", "name": "LFM3", "port": FROM,
                                                                "engine": "lfm3"})
        lid = r.json()["id"]
        for change in ({"language": "en"}, {"voice": "en_male"}, {"engine": "paradee", "language": "en"},
                       {"engine": "lfm3"}):
            r = await h.client.patch(f"/api/wyoming/listeners/{lid}", json=change)
            assert r.status_code == 200, (change, r.text)
        assert r.json()["voice"] == "en_female"
        assert starts == [] and hub.urls == [] and tts.download_calls == [] and tts.other_calls == []


# ================================================================ late changes (the voice decides a missing language; preset gate)
def test_create_voice_decides_language_but_patch_voice_does_not(store):
    row = store.create(tts_body(name="By voice", engine="lfm3", voice="en_male"))         # no language sent
    assert (row["language"], row["voice"]) == ("en", "en_male")
    ar = store.create(tts_body(name="AR", port=TEST_FROM + 6, engine="supertonic"))
    with pytest.raises(ListenerInvalid) as e:          # a PATCH keeps the stored language: the voice must fit it
        store.update(ar["id"], {"voice": "en_female"})
    assert e.value.code == "bad_voice"
    for voice in ("af_heart", 123, ""):                 # a foreign / non-string / empty voice never decides
        with pytest.raises(ListenerInvalid):
            store.create(tts_body(name=f"x{voice}", port=TEST_FROM + 7, engine="lfm3", voice=voice))


async def test_gated_preset_is_listed_unavailable_but_the_api_still_saves_it(tts_settings, monkeypatch):
    # #65 opened the gate (LFM3_EN_PRESET_READY = True); the gate itself is still one flag and only hides the preset
    import whisper_app.wyoming_listeners as wl
    tts = Worker2()
    async with tts_app(tts_settings, companion=Companion(loaded=False), worker=worker_with(tts)) as h:
        ov = (await h.client.get("/api/wyoming")).json()
        assert all(q["available"] is True and q["reason"] is None for q in ov["presets"])
        monkeypatch.setattr(wl, "LFM3_EN_PRESET_READY", False)
        ov = (await h.client.get("/api/wyoming")).json()
        p = next(q for q in ov["presets"] if q["key"] == "speak_en_lfm3")
        others = [q for q in ov["presets"] if q["key"] != "speak_en_lfm3"]
        assert p["available"] is False and p["reason"] == "console_update_pending"
        assert all(q["available"] is True and q["reason"] is None for q in others)
        body = {k: p[k] for k in ("type", "name", "language", "engine", "model", "voice")}
        r = await h.client.post("/api/wyoming/listeners", json={**body, "port": FROM + 5})
        assert r.status_code == 201 and r.json()["voice"] == "en_female"
    assert tts.download_calls == []
