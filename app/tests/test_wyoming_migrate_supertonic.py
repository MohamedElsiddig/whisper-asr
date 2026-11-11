"""Supertonic S3: the one-time, idempotent migration of Arabic LFM3 listeners to Supertonic 3 (the stock "Speak AR"
on 10201, off). Port, name, allow-list, voice and `enabled` are kept; LFM3 English rows and Paradee rows are not
touched by that step; the count is logged once; no model is ever downloaded by it.

Supertonic S5 (owner Q1 = B): every LFM3 row left after it (English) moves to Paradee, `enabled` kept, voice af_heart.
"""
import json

from test_wyoming_listeners import TEST_FROM, db, store, store_for  # noqa: F401 - fixtures
from whisper_app.ids import now_iso, ulid
from whisper_app.wyoming_listeners import PRESETS

LFM3 = "lfm3-audio-2b-q8"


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


def test_the_stock_speak_ar_row_moves_and_stays_off(db, caplog):
    lid = raw_insert(db, name="Speak AR", port=TEST_FROM + 6, engine="lfm3", language="ar", voice="ar_female",
                     model=LFM3, enabled=False)
    db.execute("UPDATE wyoming_listeners SET allow=?, allow_any=0, worker_id=NULL WHERE id=?",
               (json.dumps(["192.168.1.60"]), lid))
    with caplog.at_level("INFO", logger="whisper_app.wyoming"):
        store = store_for(db)
    row = store.row(lid)
    assert (row["engine"], row["model"], row["language"], row["voice"]) == ("supertonic", "supertonic-3", "ar",
                                                                            "ar_female")
    assert (row["port"], row["name"], row["allow"], row["enabled"]) == (TEST_FROM + 6, "Speak AR",
                                                                        ["192.168.1.60"], False)
    assert sum("moved to Supertonic 3" in r.getMessage() and "1 Arabic LFM3" in r.getMessage()
               for r in caplog.records) == 1


def test_enabled_rows_stay_enabled_and_the_male_voice_becomes_female(db):
    on = raw_insert(db, name="On", port=TEST_FROM + 6, engine="lfm3", language="ar", voice="ar_male", model=LFM3,
                    enabled=True)
    row = store_for(db).row(on)
    assert (row["engine"], row["voice"], row["enabled"]) == ("supertonic", "ar_female", True)


def test_the_worker_pin_is_dropped(db):
    lid = raw_insert(db, name="Speak AR", port=TEST_FROM + 6, engine="lfm3", language="ar", model=LFM3)
    db.execute("UPDATE wyoming_listeners SET worker_id='w-gone' WHERE id=?", (lid,))
    assert store_for(db).row(lid)["worker_id"] is None


def test_other_rows_are_untouched(db):
    par = raw_insert(db, name="Speak EN", port=TEST_FROM + 4, engine="paradee", language="en", voice="af_heart",
                     model="paradee-8m-v1.2")
    stt = raw_insert(db, name="Assist AR", port=TEST_FROM + 3, engine="whisper", language="ar", model="large-v3",
                     typ="stt")
    st = store_for(db)
    assert (st.row(par)["engine"], st.row(par)["model"]) == ("paradee", "paradee-8m-v1.2")
    assert (st.row(stt)["engine"], st.row(stt)["language"]) == ("whisper", "ar")


def test_idempotent_and_logs_only_when_something_changed(db, caplog):
    raw_insert(db, name="Speak AR", port=TEST_FROM + 6, engine="lfm3", language="ar", model=LFM3)
    store_for(db)
    caplog.clear()
    with caplog.at_level("INFO", logger="whisper_app.wyoming"):
        st = store_for(db)
        assert st._migrate_lfm3_arabic_to_supertonic() == 0
    assert "Supertonic" not in caplog.text


def test_a_migrated_row_validates_and_edits_like_any_supertonic_listener(db):
    lid = raw_insert(db, name="Speak AR", port=TEST_FROM + 6, engine="lfm3", language="ar", voice="ar_male",
                     model=LFM3, enabled=False)
    st = store_for(db)
    out = st.update(lid, {"name": "Speak AR 2", "enabled": True})
    assert (out["engine"], out["voice"], out["model"], out["enabled"]) == ("supertonic", "ar_female", "supertonic-3",
                                                                           True)


def test_a_pre_dr1_row_without_a_language_ends_on_supertonic(db):
    lid = raw_insert(db, name="Speak AR", port=TEST_FROM + 6, engine="lfm3")             # column default 'en'
    row = store_for(db).row(lid)
    assert (row["engine"], row["language"], row["model"]) == ("supertonic", "ar", "supertonic-3")


def test_the_speak_ar_preset_is_supertonic():
    p = next(q for q in PRESETS if q["key"] == "speak_ar")
    assert (p["engine"], p["model"], p["voice"], p["language"], p["port"]) == ("supertonic", "supertonic-3",
                                                                              "ar_female", "ar", 10201)


# ---------------------------------------------------------------- S5: English LFM3 rows -> Paradee
def test_english_lfm3_rows_move_to_paradee_keeping_enabled(db, caplog):
    on = raw_insert(db, name="EN LFM3", port=TEST_FROM + 5, engine="lfm3", language="en", voice="en_male",
                    model=LFM3, enabled=True)
    off = raw_insert(db, name="EN LFM3 off", port=TEST_FROM + 7, engine="lfm3", language="en", voice="en_female",
                     model=LFM3, enabled=False)
    db.execute("UPDATE wyoming_listeners SET worker_id='w-gone' WHERE id=?", (on,))
    with caplog.at_level("INFO", logger="whisper_app.wyoming"):
        st = store_for(db)
    for lid, enabled in ((on, True), (off, False)):
        row = st.row(lid)
        assert (row["engine"], row["model"], row["voice"], row["language"], row["enabled"], row["worker_id"]) == \
            ("paradee", "paradee-8m-v1.2", "af_heart", "en", enabled, None)
    assert st.row(on)["port"] == TEST_FROM + 5 and st.row(on)["name"] == "EN LFM3"
    assert sum("2 LFM3 listener(s) moved to Paradee" in r.getMessage() for r in caplog.records) == 1


def test_the_s5_migration_is_idempotent_and_silent_when_nothing_changes(db, caplog):
    raw_insert(db, name="EN LFM3", port=TEST_FROM + 5, engine="lfm3", language="en", voice="en_male", model=LFM3)
    store_for(db)
    caplog.clear()
    with caplog.at_level("INFO", logger="whisper_app.wyoming"):
        st = store_for(db)
        assert st._migrate_lfm3_english_to_paradee() == 0
    assert "Paradee" not in caplog.text


def test_a_paradee_row_and_an_stt_row_are_untouched_by_s5(db):
    par = raw_insert(db, name="Speak EN", port=TEST_FROM + 4, engine="paradee", language="en", voice="af_bella",
                     model="paradee-8m-v1.2")
    st = store_for(db)
    assert st.row(par)["voice"] == "af_bella"


def test_no_lfm3_engine_or_preset_is_left():
    from whisper_app.wyoming_listeners import ENGINES, ENGINE_LANGUAGES, ENGINE_VOICES, TTS_CATALOG
    assert ENGINES["tts"] == ("paradee", "supertonic")
    assert "lfm3" not in ENGINE_LANGUAGES and "lfm3" not in ENGINE_VOICES and "lfm3" not in TTS_CATALOG
    assert not [p for p in PRESETS if p["engine"] == "lfm3"]
