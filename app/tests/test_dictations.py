"""P8.1 item 1 S1: dictation history (docs/API-CONTRACT.md "P8.1 — Dictation history").

Capture on the four /v1 routes (an `X-Dictation-Id` makes a take), the `dictations` side table, worker-offline
capture, the failed-English keep, the atomic client Retry, the client routes (`wak_` scoping), the console routes,
the `dictation_history` switch, MCP hiding, retention and live updates. Fakes only: a fake worker and a fake
`generate()` text model; no real keys, no LM Studio.
"""
import asyncio
import base64
import os
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import httpx
import pytest
from mcp import Client

from test_translate_model import LARGE, TURBO, text_model
from whisper_app import events
from whisper_app.dictations import parse_take

ID = "0f1e2d3c-4b5a-4697-8899-aabbccddeeff"
ID2 = "aaaaaaaa-bbbb-4ccc-8ddd-eeeeeeeeeeee"
FILE_NAME = re.compile(r"^Dictation · (Mac|Linux|Other) · \d\d:\d\d:\d\d$")
PASSWORD = "let-me-in-42"


def tag(i=ID, **more):
    return {"X-Dictation-Id": i, **more}


async def say(h, wav, route="transcriptions", prefix="/v1", headers=None, client=None, **data):
    with open(wav, "rb") as f:
        return await (client or h.client).post(f"{prefix}/audio/{route}", headers=headers or {},
                                               files={"file": ("a.wav", f, "audio/wav")},
                                               data={"model": "whisper-1", **data})


async def get_entry(h, entry_id=ID):
    r = await h.client.get(f"/api/dictations/{entry_id}")
    assert r.status_code == 200, r.text
    return r.json()


async def jobs(h):
    return (await h.client.get("/api/jobs?limit=100")).json()["items"]


def lan(app, key=None, basic=None):
    headers = {}
    if key:
        headers["authorization"] = f"Bearer {key}"
    if basic:
        headers["authorization"] = "Basic " + base64.b64encode(f":{basic}".encode()).decode()
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("192.168.1.50", 40000)),
                             base_url="http://192.168.1.50:9000", headers=headers)


# ------------------------------------------------------------------ no header = today's behaviour
async def test_without_the_header_nothing_changes(h, wav):
    r = await say(h, wav)
    assert r.status_code == 200 and "x-dictation-id" not in r.headers and "dictation_id" not in r.json()
    [job] = await jobs(h)
    assert job["source"] == "api" and job["filename"] == "a.wav"
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM dictations")["n"] == 0


async def test_other_dictation_headers_without_an_id_are_ignored(h, wav):
    r = await say(h, wav, headers={"X-Dictation-Client": "mac/0.1.0", "X-Dictation-Mode": "translate",
                                   "X-Dictation-App-Name": "Notes"})
    assert r.status_code == 200 and "x-dictation-id" not in r.headers
    assert (await jobs(h))[0]["source"] == "api"
    assert (await h.client.get("/api/dictations")).json()["items"] == []


async def test_an_empty_id_header_is_no_header(h, wav):
    r = await say(h, wav, headers={"X-Dictation-Id": " "})
    assert "x-dictation-id" not in r.headers and (await jobs(h))[0]["source"] == "api"


# ------------------------------------------------------------------ a take
@pytest.mark.parametrize("prefix", ["/v1", "/openai/v1"])
async def test_an_id_makes_a_take_with_its_entry(h, wav, prefix):
    app_name = quote("Notizen · محمد")
    r = await say(h, wav, prefix=prefix, headers=tag(**{
        "X-Dictation-Client": "mac/0.1.0", "X-Dictation-Mode": "dictate", "X-Dictation-App-Id": quote("com.apple.Notes"),
        "X-Dictation-App-Name": app_name}))
    assert r.status_code == 200, r.text
    assert r.headers["x-dictation-id"] == ID and r.json()["dictation_id"] == ID and "text" in r.json()
    [job] = await jobs(h)
    assert job["source"] == "dictation" and FILE_NAME.match(job["filename"]) and job["filename"].split(" · ")[1] == "Mac"
    e = await get_entry(h)
    assert (e["id"], e["job_id"], e["client"], e["client_version"], e["mode"], e["target"]) == (
        ID, job["id"], "mac", "0.1.0", "dictate", None)
    assert e["app"] == {"id": "com.apple.Notes", "name": "Notizen · محمد", "site": None, "category": None}
    assert e["status"] == "ok" and e["attempts"] == 1 and e["audio_available"] is True and e["audio_sec"] == 3.0
    assert e["text"]["spoken"] == "مرحبا access to GoDaddy" and e["text"]["spoken"] == e["text"]["copy"]
    assert e["text"]["translated"] is None and e["text"]["cleaned"] is None and e["text"]["delivered"] == "none"
    assert e["steps"]["transcribe"]["status"] == "ok" and e["steps"]["transcribe"]["model"]
    assert set(e["steps"]) == {"transcribe"} and e["created_at"].endswith("Z") and e["model"] == job["model"]


async def test_formats_only_json_bodies_gain_the_id(h, wav):
    for fmt in ("text", "srt", "vtt"):
        r = await say(h, wav, headers=tag(ID + fmt), response_format=fmt)
        assert "dictation_id" not in r.text and r.headers["x-dictation-id"] == ID + fmt
    v = (await say(h, wav, headers=tag(ID2), response_format="verbose_json")).json()
    assert v["dictation_id"] == ID2 and v["task"] == "transcribe"


async def test_linux_and_other_clients(h, wav):
    await say(h, wav, headers=tag(ID, **{"X-Dictation-Client": "linux/0.1.0"}))
    await say(h, wav, headers=tag(ID2, **{"X-Dictation-Client": "windows/2.0"}))
    a, b = await get_entry(h, ID), await get_entry(h, ID2)
    assert (a["client"], a["client_version"], a["app"]) == ("linux", "0.1.0", None)
    assert (b["client"], b["client_version"]) == ("other", "2.0")
    assert {j["filename"].split(" · ")[1] for j in await jobs(h)} == {"Linux", "Other"}


@pytest.mark.parametrize("headers,expect", [
    ({"X-Dictation-Client": "Mac/0.1"}, ("other", None)),
    ({"X-Dictation-Client": "mac"}, ("other", None)),
    ({"X-Dictation-Client": "mac/" + "1" * 40}, ("other", None)),
    ({"X-Dictation-Client": "mac/0.1 beta"}, ("other", None)),
])
async def test_a_bad_client_header_is_other_and_never_fails_the_take(h, wav, headers, expect):
    r = await say(h, wav, headers=tag(**headers))
    assert r.status_code == 200
    e = await get_entry(h)
    assert (e["client"], e["client_version"]) == expect


async def test_mode_and_target_rules_on_the_transcriptions_route(h, wav):
    await say(h, wav, headers=tag(ID, **{"X-Dictation-Mode": "translate", "X-Dictation-Target": "AR"}))
    await say(h, wav, headers=tag(ID2, **{"X-Dictation-Mode": "translate", "X-Dictation-Target": "klingon"}))
    await say(h, wav, headers=tag("c" * 10, **{"X-Dictation-Mode": "dictate", "X-Dictation-Target": "ar"}))
    await say(h, wav, headers=tag("d" * 10, **{"X-Dictation-Mode": "shout"}))
    got = {i: await get_entry(h, i) for i in (ID, ID2, "c" * 10, "d" * 10)}
    assert (got[ID]["mode"], got[ID]["target"]) == ("translate", "ar")
    assert (got[ID2]["mode"], got[ID2]["target"]) == ("translate", None)       # bad target: null
    assert (got["c" * 10]["mode"], got["c" * 10]["target"]) == ("dictate", None)  # a target needs mode translate
    assert (got["d" * 10]["mode"], got["d" * 10]["target"]) == ("dictate", None)  # bad mode: from the route


@pytest.mark.parametrize("name,value", [
    ("X-Dictation-App-Id", "x" * 201), ("X-Dictation-App-Name", "y" * 121),
    ("X-Dictation-App-Id", "%FF%FE"), ("X-Dictation-App-Name", "%00%0A"),
])
async def test_bad_app_labels_are_null(h, wav, name, value):
    r = await say(h, wav, headers=tag(**{name: value}))
    assert r.status_code == 200 and (await get_entry(h))["app"] is None


async def test_control_characters_are_stripped_from_app_labels(h, wav):
    await say(h, wav, headers=tag(**{"X-Dictation-App-Name": "No%0Ates%09%00"}))
    assert (await get_entry(h))["app"] == {"id": None, "name": "Notes", "site": None, "category": None}


async def test_a_bad_id_is_replaced_by_the_servers_ulid(h, wav, caplog):
    caplog.set_level("DEBUG")
    r = await say(h, wav, headers=tag("short"))
    new = r.headers["x-dictation-id"]
    assert r.status_code == 200 and re.fullmatch(r"[0-9A-HJKMNP-TV-Z]{26}", new) and r.json()["dictation_id"] == new
    assert (await get_entry(h, new))["status"] == "ok" and (await jobs(h))[0]["source"] == "dictation"
    assert "short" not in caplog.text                                      # a header value is never logged
    assert "X-Dictation-Id" in caplog.text


def test_parse_take_ids():
    ok = parse_take({"x-dictation-id": "a" * 64}, translations=False)
    assert ok.id == "a" * 64
    assert parse_take({"x-dictation-id": "a" * 65}, translations=False).id != "a" * 65
    assert parse_take({"x-dictation-id": "bad id!!!!"}, translations=False).id != "bad id!!!!"
    assert parse_take({}, translations=False) is None


async def test_only_the_first_upload_sets_client_mode_target_and_app(h, wav):
    await say(h, wav, headers=tag(**{"X-Dictation-Client": "mac/0.1.0", "X-Dictation-App-Name": "Notes"}))
    await say(h, wav, headers=tag(**{"X-Dictation-Client": "linux/9.9.9", "X-Dictation-Mode": "translate",
                                      "X-Dictation-App-Name": "Mail"}))
    e = await get_entry(h)
    assert (e["client"], e["client_version"], e["mode"], e["app"]["name"], e["attempts"]) == (
        "mac", "0.1.0", "dictate", "Notes", 2)


# ------------------------------------------------------------------ rejected requests store nothing
async def test_a_refused_request_has_no_entry_and_no_header(h, wav):
    r = await say(h, wav, headers=tag(), response_format="docx")
    assert r.status_code == 400 and "x-dictation-id" not in r.headers
    r = await h.client.post("/v1/audio/transcriptions", headers=tag(), data={"model": "x"})        # no file
    assert r.status_code in (400, 422) and "x-dictation-id" not in r.headers
    bad = await h.client.post("/v1/audio/transcriptions", headers=tag(), data={"model": "x"},
                              files={"file": ("a.txt", b"not audio", "text/plain")})
    assert bad.status_code >= 400 and "x-dictation-id" not in bad.headers
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM dictations")["n"] == 0


async def test_unauthorized_has_no_header_or_entry(settings, make_harness, wav):
    settings.auth_pbkdf2_iterations = 1000
    h = await make_harness()
    h.svc.auth.set_password(PASSWORD)
    async with lan(h.app) as c:
        r = await say(h, wav, headers=tag(), client=c)
        assert r.status_code == 401 and "x-dictation-id" not in r.headers
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM dictations")["n"] == 0


async def test_a_clear_in_progress_stores_nothing(h, wav, monkeypatch):
    monkeypatch.setattr(type(h.svc.history), "deleting", property(lambda s: True))
    r = await say(h, wav, headers=tag())
    assert r.status_code == 503 and "x-dictation-id" not in r.headers
    h.worker.online = False
    r = await say(h, wav, headers=tag())                                  # offline AND clearing: not queued, not kept
    assert r.status_code == 503 and "x-dictation-id" not in r.headers
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM dictations")["n"] == 0 and await jobs(h) == []


# ------------------------------------------------------------------ worker offline
async def test_worker_offline_keeps_the_audio_as_a_failed_job(h, wav):
    h.worker.online = False
    r = await say(h, wav, headers=tag(**{"X-Dictation-Client": "mac/0.1.0"}))
    assert r.status_code == 503 and r.json()["error"]["code"] == "worker_offline"
    assert r.headers["x-dictation-id"] == ID
    [job] = await jobs(h)
    assert job["status"] == "failed" and job["source"] == "dictation" and job["error"] == "worker offline"
    assert job["audio_available"] is True and os.path.exists(h.svc.store.row(job["id"])["audio_path"])
    e = await get_entry(h)
    assert e["status"] == "failed" and e["job_id"] == job["id"]
    assert e["steps"]["transcribe"]["status"] == "failed" and e["steps"]["transcribe"]["code"] == "worker_offline"
    assert e["text"]["spoken"] is None and e["audio_available"] is True and h.worker.calls == []


async def test_offline_then_client_retry_replaces_the_failed_job(h, wav):
    h.worker.online = False
    await say(h, wav, headers=tag())
    old = (await get_entry(h))["job_id"]
    old_audio = h.svc.store.row(old)["audio_path"]
    h.worker.online = True
    r = await say(h, wav, headers=tag())
    assert r.status_code == 200 and r.headers["x-dictation-id"] == ID
    e = await get_entry(h)
    assert e["attempts"] == 2 and e["status"] == "ok" and e["job_id"] != old and e["steps"]["transcribe"]["status"] == "ok"
    assert h.svc.store.row(old) is None and not os.path.exists(old_audio)       # the failed job and audio went
    assert len(await jobs(h)) == 1


async def test_offline_with_a_bad_file_is_not_stored(h):
    h.worker.online = False
    r = await h.client.post("/v1/audio/transcriptions", headers=tag(), data={"model": "x"},
                            files={"file": ("a.txt", b"not audio", "text/plain")})
    assert r.status_code >= 400 and "x-dictation-id" not in r.headers
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM dictations")["n"] == 0


async def test_offline_without_the_header_is_untouched(h, wav):
    h.worker.online = False
    r = await say(h, wav)
    assert r.status_code == 503 and r.json()["error"]["code"] == "worker_offline" and await jobs(h) == []


# ------------------------------------------------------------------ failures keep the take
async def test_a_failed_transcription_is_kept_with_its_code(h, wav):
    h.worker.fail = "worker 500: kaput"
    r = await say(h, wav, headers=tag())
    assert r.status_code == 500 and r.headers["x-dictation-id"] == ID
    e = await get_entry(h)
    assert e["status"] == "failed" and e["steps"]["transcribe"]["status"] == "failed"
    assert "kaput" in e["steps"]["transcribe"]["error"] and e["audio_available"] is True
    assert (await jobs(h))[0]["status"] == "failed"


async def test_a_retry_that_succeeds_replaces_the_old_job_atomically(h, wav):
    h.worker.fail = "worker 500: kaput"
    await say(h, wav, headers=tag())
    old = (await get_entry(h))["job_id"]
    h.worker.fail = None
    r = await say(h, wav, headers=tag())
    assert r.status_code == 200
    e = await get_entry(h)
    assert e["job_id"] != old and h.svc.store.row(old) is None and e["attempts"] == 2 and e["status"] == "ok"
    assert len(await jobs(h)) == 1


async def test_a_retry_that_fails_keeps_the_old_job_and_drops_the_new_one(h, wav):
    await say(h, wav, headers=tag())
    old = (await get_entry(h))["job_id"]
    h.worker.fail = "worker 500: kaput"
    r = await say(h, wav, headers=tag())
    assert r.status_code == 500 and r.headers["x-dictation-id"] == ID
    e = await get_entry(h)
    assert e["job_id"] == old and e["attempts"] == 2 and e["text"]["spoken"]            # the old text is still there
    assert e["steps"]["transcribe"]["status"] == "failed" and "kaput" in e["steps"]["transcribe"]["error"]
    assert [j["id"] for j in await jobs(h)] == [old]                                      # the new job is gone


async def test_a_retry_replaces_the_stale_texts_and_steps(h, wav, monkeypatch):
    await say(h, wav, headers=tag())
    await text_model(h, monkeypatch)
    h.svc.dictations._write(ID, translated_text="old", cleaned_text="old", delivered="cleaned")
    h.svc.dictations.set_steps(ID, cleanup={"status": "ok", "at": "x"}, paste={"status": "failed", "at": "x"})
    await say(h, wav, headers=tag())
    e = await get_entry(h)
    assert e["text"]["cleaned"] is None and e["text"]["translated"] is None and e["text"]["delivered"] == "none"
    assert set(e["steps"]) == {"transcribe"}


async def test_an_entry_deleted_during_a_retry_starts_a_new_one(h, wav):
    h.worker.gate = asyncio.Event()
    first = asyncio.create_task(say(h, wav, headers=tag()))
    for _ in range(100):
        await asyncio.sleep(0.02)
        if h.svc.dictations.row(ID):
            break
    h.worker.gate.set()
    assert (await first).status_code == 200
    h.worker.gate = asyncio.Event()
    second = asyncio.create_task(say(h, wav, headers=tag()))
    for _ in range(100):
        await asyncio.sleep(0.02)
        if h.svc.dictations.row(ID)["attempts"] == 2:
            break
    h.svc.db.execute("DELETE FROM dictations WHERE id=?", (ID,))
    h.worker.gate.set()
    assert (await second).status_code == 200
    e = await get_entry(h)
    assert e["attempts"] == 1 and e["status"] == "ok"


async def test_two_overlapping_uploads_the_last_to_succeed_wins(h, wav):
    h.worker.gate = asyncio.Event()
    a = asyncio.create_task(say(h, wav, headers=tag()))
    for _ in range(100):
        await asyncio.sleep(0.02)
        if h.svc.dictations.row(ID):
            break
    b = asyncio.create_task(say(h, wav, headers=tag()))
    for _ in range(100):
        await asyncio.sleep(0.02)
        if h.svc.dictations.row(ID)["attempts"] == 2:
            break
    h.worker.gate.set()
    assert (await a).status_code == 200 and (await b).status_code == 200
    e = await get_entry(h)
    assert e["attempts"] == 2 and e["status"] == "ok" and len(await jobs(h)) == 1
    assert h.svc.store.row(e["job_id"]) is not None


# ------------------------------------------------------------------ English translations
async def test_translate_ok_through_each_path(h, wav, monkeypatch):
    h.whisper_engine()
    # no text model: Large-v3 translates
    r = await say(h, wav, route="translations", headers=tag(**{"X-Dictation-Client": "mac/0.1.0",
                                                                "X-Dictation-Mode": "translate"}))
    assert r.status_code == 200 and r.headers["x-dictation-id"] == ID and r.json()["dictation_id"] == ID
    e = await get_entry(h)
    assert (e["mode"], e["target"], e["status"]) == ("translate", "en", "ok")
    assert e["steps"]["translate"]["status"] == "ok" and e["steps"]["translate"]["path"] == "whisper_large_v3"
    assert e["text"]["spoken"] == "مرحبا access to GoDaddy"
    assert e["text"]["translated"] == "مرحبا access to GoDaddy" and e["text"]["copy"] == e["text"]["translated"]
    [job] = await jobs(h)
    assert job["task"] == "translate" and len(await jobs(h)) == 1                      # the hidden child is gone
    # the text model translates
    h.svc.db.set_setting("translate_engine", "text")
    await text_model(h, monkeypatch, "Hello, access to GoDaddy")
    await say(h, wav, route="translations", headers=tag(ID2))
    e2 = await get_entry(h, ID2)
    assert e2["steps"]["translate"]["path"] == "text_model" and e2["text"]["translated"] == "Hello, access to GoDaddy"
    assert e2["mode"] == "translate" and e2["target"] == "en"                          # from the route


async def test_translate_already_english(h, wav):
    h.worker.detected = "en"
    h.worker.segments = [{"start": 0.0, "end": 2.0, "text": "Please open the report"}]
    r = await say(h, wav, route="translations", headers=tag())
    assert r.status_code == 200
    e = await get_entry(h)
    assert e["steps"]["translate"]["path"] == "already_english"
    assert e["text"]["spoken"] == e["text"]["translated"] == "Please open the report" and e["status"] == "ok"


async def test_a_failed_english_translation_keeps_the_transcript(h, wav):
    h.whisper_engine()
    h.worker.installed = {TURBO}                                          # no Large-v3: the backup is a 409
    h.svc.pool.forget_probe(h.svc.workers.default()["id"])
    r = await say(h, wav, route="translations", headers=tag())
    assert r.status_code == 409 and r.json()["error"]["code"] == "model_not_installed"
    assert r.headers["x-dictation-id"] == ID                              # error answers carry it too
    [job] = await jobs(h)                                                 # kept, the hidden child removed
    assert job["task"] == "transcribe" and job["source"] == "dictation" and job["status"] == "done"
    e = await get_entry(h)
    assert e["job_id"] == job["id"] and e["status"] == "partial" and e["audio_available"] is True
    assert e["steps"]["translate"]["status"] == "failed" and e["steps"]["translate"]["code"] == "model_not_installed"
    assert e["steps"]["transcribe"]["status"] == "ok"
    assert e["text"]["spoken"] == "مرحبا access to GoDaddy" and e["text"]["translated"] is None
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM jobs WHERE source='translate'")["n"] == 0


async def test_a_failed_english_translation_without_the_header_deletes_the_row(h, wav):
    h.worker.installed = {TURBO}
    h.svc.pool.forget_probe(h.svc.workers.default()["id"])
    r = await say(h, wav, route="translations")
    assert r.status_code == 409 and "x-dictation-id" not in r.headers and await jobs(h) == []


async def test_a_failed_translation_during_a_retry_keeps_the_old_job(h, wav):
    await say(h, wav, route="translations", headers=tag())
    old = (await get_entry(h))["job_id"]
    h.worker.installed = {TURBO}
    h.svc.pool.forget_probe(h.svc.workers.default()["id"])
    r = await say(h, wav, route="translations", headers=tag())
    assert r.status_code == 409
    e = await get_entry(h)
    assert e["job_id"] == old and e["attempts"] == 2 and e["steps"]["translate"]["status"] == "failed"
    assert [j["id"] for j in await jobs(h)] == [old]


async def test_a_failed_transcription_inside_a_translation_keeps_the_failed_job(h, wav):
    h.worker.fail = "worker 500: kaput"
    r = await say(h, wav, route="translations", headers=tag())
    assert r.status_code == 500
    e = await get_entry(h)
    assert e["status"] == "failed" and e["steps"]["transcribe"]["status"] == "failed"
    assert (await jobs(h))[0]["status"] == "failed"


async def test_a_client_that_goes_away_mid_translation_keeps_the_take(h, wav):
    """The request is cancelled while the Large-v3 backup waits: the take stays as its transcript, the hidden child
    goes, and the entry says why."""
    h.whisper_engine()
    h.worker.installed = {TURBO, LARGE}
    calls = {"n": 0}
    real = h.worker.transcribe

    async def slow(*a, **kw):
        calls["n"] += 1
        if calls["n"] >= 2:                                            # the Large-v3 backup: never finishes
            await asyncio.sleep(30)
        return await real(*a, **kw)

    h.worker.transcribe = slow
    task = asyncio.create_task(say(h, wav, route="translations", headers=tag()))
    for _ in range(300):
        await asyncio.sleep(0.02)
        if calls["n"] >= 2:
            break
    assert calls["n"] >= 2
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    e = await get_entry(h)
    assert e["steps"]["translate"]["status"] == "failed" and e["steps"]["translate"]["code"] == "cancelled"
    assert h.svc.store.row(e["job_id"])["status"] == "done" and e["text"]["spoken"]
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM jobs WHERE source='translate'")["n"] == 0


# ------------------------------------------------------------------ /text/translate and /text/cleanup
async def test_text_translate_with_a_known_id_is_stored_and_the_answer_unchanged(h, wav, monkeypatch):
    await say(h, wav, headers=tag(**{"X-Dictation-Mode": "translate", "X-Dictation-Target": "fr"}))
    await text_model(h, monkeypatch, "Bonjour le monde")
    body = {"text": "hello world", "target": "fr", "source": "en"}
    plain = (await h.client.post("/v1/text/translate", json=body)).json()
    r = await h.client.post("/v1/text/translate", json=body, headers=tag())
    assert r.json() == plain and "x-dictation-id" not in r.headers and "dictation_id" not in r.json()
    e = await get_entry(h)
    assert e["text"]["translated"] == "Bonjour le monde" and e["text"]["copy"] == "Bonjour le monde"
    assert e["steps"]["translate"]["status"] == "ok" and e["steps"]["translate"]["model"] == "qwen2.5-7b-instruct"
    assert "sec" in e["steps"]["translate"] and e["text"]["cleaned"] is None


async def test_text_translate_one_call_with_a_style_records_it(h, wav, monkeypatch):
    await say(h, wav, headers=tag())
    await text_model(h, monkeypatch, "Bonjour le monde")
    await h.client.post("/openai/v1/text/translate", json={"text": "hello", "target": "fr", "style": "formal"},
                        headers=tag())
    e = await get_entry(h)
    assert e["steps"]["translate"]["style"] == "formal" and e["text"]["translated"] == "Bonjour le monde"
    assert e["text"]["cleaned"] is None


async def test_text_translate_skipped_and_failed(h, wav, monkeypatch):
    await say(h, wav, headers=tag())
    r = await h.client.post("/v1/text/translate", json={"text": "hello", "target": "fr"}, headers=tag())
    assert r.status_code == 409 and r.json()["error"]            # no text model: the answer is today's
    e = await get_entry(h)
    assert e["steps"]["translate"]["status"] == "failed" and e["steps"]["translate"]["code"] == "no_text_model"
    assert e["status"] == "partial"
    await text_model(h, monkeypatch, "x")
    r = await h.client.post("/v1/text/translate", json={"text": "hello", "target": "en", "source": "en"},
                            headers=tag())
    assert r.json()["skipped"] is True
    e = await get_entry(h)
    assert e["steps"]["translate"]["status"] == "skipped" and e["text"]["translated"] == "hello"


async def test_text_calls_with_an_unknown_or_bad_id_store_nothing(h, wav, monkeypatch):
    await text_model(h, monkeypatch, "Bonjour")
    for headers in (tag("unknownunknown"), tag("bad"), {}):
        r = await h.client.post("/v1/text/translate", json={"text": "hello", "target": "fr"}, headers=headers)
        assert r.status_code == 200 and r.json()["text"] == "Bonjour"
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM dictations")["n"] == 0


CLEAN_IN = "um so the uh budget is is ready for tuesday"


async def clean_text(h, headers=None, **body):
    return await h.client.post("/v1/text/cleanup", json={"text": CLEAN_IN, "style": "light", **body},
                               headers=headers if headers is not None else tag())


async def test_cleanup_ok_refused_and_failures_are_stored(h, wav, monkeypatch):
    from test_dictation_cleanup import configure
    await say(h, wav, headers=tag())
    calls = await configure(h, monkeypatch, "So the budget is ready for Tuesday.")
    r = await clean_text(h)
    assert r.json()["cleaned"] is True and len(calls) == 1 and "x-dictation-id" not in r.headers
    e = await get_entry(h)
    assert e["text"]["cleaned"] == "So the budget is ready for Tuesday." and e["text"]["copy"] == e["text"]["cleaned"]
    assert e["steps"]["cleanup"]["status"] == "ok" and e["steps"]["cleanup"]["style"] == "light"
    assert e["steps"]["cleanup"]["model"] == "qwen2.5-7b-instruct" and "sec" in e["steps"]["cleanup"]
    # refused by a guard: the cleaned text is cleared, the step is `refused` (and the status stays ok)
    await configure(h, monkeypatch, "   ")
    assert (await clean_text(h)).json()["cleaned"] is False
    e = await get_entry(h)
    assert e["steps"]["cleanup"]["status"] == "refused" and e["steps"]["cleanup"]["reason"] == "guard:empty"
    assert e["text"]["cleaned"] is None and e["status"] == "ok"
    # the model failed
    from whisper_app.text_models import TextModelError
    await configure(h, monkeypatch, TextModelError("boom", 500))
    assert (await clean_text(h)).status_code == 502
    e = await get_entry(h)
    assert e["steps"]["cleanup"]["status"] == "failed" and e["steps"]["cleanup"]["code"] == "model_failed"
    assert e["status"] == "partial" and e["steps"]["cleanup"]["error"].startswith("Couldn't clean up")


async def test_cleanup_no_model_and_echo_are_stored_as_failed(h, wav, monkeypatch):
    from test_dictation_cleanup import configure
    await say(h, wav, headers=tag())
    r = await clean_text(h)
    assert r.status_code == 409
    assert (await get_entry(h))["steps"]["cleanup"]["code"] == "no_text_model"
    await h.client.post("/api/vocabulary", json={"term": "GoDaddy", "kind": "org"})
    await h.client.post("/api/vocabulary", json={"term": "Nvidia", "kind": "org"})
    await h.client.post("/api/vocabulary", json={"term": "Hermes", "kind": "org"})
    await configure(h, monkeypatch)
    r = await clean_text(h, text="GoDaddy, Nvidia, Hermes.")
    assert r.status_code == 422
    assert (await get_entry(h))["steps"]["cleanup"]["code"] == "dictionary_echo"


async def test_a_stored_text_is_cut_at_20000_characters(h, wav, monkeypatch):
    from test_dictation_cleanup import configure
    await say(h, wav, headers=tag())
    await configure(h, monkeypatch, "ab " * 7000)
    r = await h.client.post("/v1/text/cleanup", json={"text": "ab " * 6000, "style": "formal"}, headers=tag())
    assert r.status_code == 200 and r.json()["cleaned"] is True
    e = await get_entry(h)
    assert len(e["text"]["cleaned"]) <= 20000 and e["text"]["truncated"] is True


async def test_text_calls_never_log_the_text(h, wav, monkeypatch, caplog):
    from test_dictation_cleanup import configure
    caplog.set_level("DEBUG")
    await say(h, wav, headers=tag())
    await configure(h, monkeypatch, "Secretive cleaned reply.")
    await clean_text(h, text="secretive original words here for the dictation take")
    assert "Secretive" not in caplog.text and "secretive original" not in caplog.text


# ------------------------------------------------------------------ the report
async def report(h, body, i=ID, client=None, prefix="/v1", **kw):
    return await (client or h.client).post(f"{prefix}/dictations/{i}/report", json=body, **kw)


async def test_report_merges_and_returns_the_entry(h, wav):
    await say(h, wav, headers=tag())
    r = await report(h, {"paste": {"status": "pasted", "via": "cmd-v"}, "delivered": "spoken", "total_sec": 9.4})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    e = r.json()
    assert e["id"] == ID and e["text"]["delivered"] == "spoken"
    assert e["steps"]["paste"]["status"] == "pasted" and e["steps"]["paste"]["via"] == "cmd-v"
    assert e["steps"]["paste"]["total_sec"] == 9.4
    e = (await report(h, {"paste": {"status": "failed", "error": "no accessibility " + "x" * 400}})).json()
    assert e["steps"]["paste"]["status"] == "failed" and len(e["steps"]["paste"]["error"]) <= 300
    assert e["text"]["delivered"] == "spoken" and e["status"] == "partial"           # a failed paste is partial
    e = (await report(h, {"paste": {"status": "copied", "via": "clipboard"}, "delivered": "cleaned"})).json()
    assert e["status"] == "ok" and e["text"]["delivered"] == "cleaned"               # a copied paste is by design
    e = (await report(h, {"total_sec": 12.5})).json()
    assert e["steps"]["paste"]["total_sec"] == 12.5 and e["steps"]["paste"]["status"] == "copied"
    assert (await report(h, {}, prefix="/openai/v1")).status_code == 200


async def test_report_cleanup_client_timeout_never_beats_the_servers_answer(h, wav, monkeypatch):
    from test_dictation_cleanup import configure
    await say(h, wav, headers=tag())
    e = (await report(h, {"cleanup": {"status": "client-timeout", "sec": 17.0}})).json()
    assert e["steps"]["cleanup"] == {"status": "client-timeout", "at": e["steps"]["cleanup"]["at"], "sec": 17.0}
    assert e["status"] == "partial"
    await configure(h, monkeypatch, "So the budget is ready for Tuesday.")
    await clean_text(h)
    e = (await report(h, {"cleanup": {"status": "client-timeout"}, "delivered": "spoken"})).json()
    assert e["steps"]["cleanup"]["status"] == "ok" and e["text"]["delivered"] == "spoken"
    e = (await report(h, {"cleanup": {"status": "as-spoken"}})).json()
    assert e["steps"]["cleanup"]["status"] == "as-spoken" and e["status"] == "ok"


@pytest.mark.parametrize("body", [
    {"nope": 1}, {"paste": {"status": "exploded"}}, {"paste": {"status": "pasted", "via": "telepathy"}},
    {"paste": {"status": "pasted", "extra": 1}}, {"delivered": "bad"}, {"cleanup": {"status": "ok"}},
    {"total_sec": "9"}, {"total_sec": True}, {"paste": "pasted"}, [], "x",
])
async def test_report_refuses_bad_bodies(h, wav, body):
    await say(h, wav, headers=tag())
    r = await report(h, body)
    assert r.status_code == 422 and r.json()["error"]["code"] == "bad_request"


async def test_report_unknown_id_and_history_off_are_404(h, wav):
    r = await report(h, {"delivered": "none"}, "nothing-here-1")
    assert r.status_code == 404 and r.json()["error"]["code"] == "dictation_not_found"
    await say(h, wav, headers=tag())
    await h.client.put("/api/settings", json={"dictation_history": False})
    assert (await report(h, {"delivered": "none"})).status_code == 404


async def test_report_refuses_a_cross_site_browser(h, wav):
    await say(h, wav, headers=tag())
    r = await report(h, {"delivered": "spoken"}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "cross_origin"
    assert (await get_entry(h))["text"]["delivered"] == "none"


async def test_a_failed_paste_report_error_is_scrubbed(h, wav):
    await say(h, wav, headers=tag())
    e = (await report(h, {"paste": {"status": "failed", "error": "see http://user:secret@host/x"}})).json()
    assert "secret" not in e["steps"]["paste"]["error"]


# ------------------------------------------------------------------ /v1/dictations
async def test_v1_list_and_get(h, wav):
    for n, c in enumerate(("mac/0.1.0", "linux/0.1.0", "mac/0.1.0")):
        await say(h, wav, headers=tag(f"take-id-{n}000", **{"X-Dictation-Client": c}))
    body = (await h.client.get("/v1/dictations")).json()
    assert [i["id"] for i in body["items"]] == ["take-id-2000", "take-id-1000", "take-id-0000"]
    assert body["keep_history"] is True and "next_cursor" not in body
    assert len((await h.client.get("/v1/dictations?limit=2")).json()["items"]) == 2
    assert [i["client"] for i in (await h.client.get("/openai/v1/dictations?client=linux")).json()["items"]] == ["linux"]
    for bad in ("limit=0", "limit=21", "limit=x", "client=pc"):
        r = await h.client.get(f"/v1/dictations?{bad}")
        assert r.status_code == 422 and r.json()["error"]["code"] == "bad_request"
    r = await h.client.get("/v1/dictations/take-id-1000")
    assert r.status_code == 200 and r.json()["client"] == "linux"
    r = await h.client.get("/v1/dictations/missing-one")
    assert r.status_code == 404 and r.json()["error"]["code"] == "dictation_not_found"
    assert "api_key_id" not in r.text and "api_key_id" not in (await h.client.get("/v1/dictations")).text


# ------------------------------------------------------------------ auth: a wak_ key sees only its own entries
@pytest.fixture
async def keyed(settings, make_harness):
    settings.auth_pbkdf2_iterations = 1000
    h = await make_harness()
    h.svc.auth.set_password(PASSWORD)
    _, a = h.svc.api_keys.create("Mac A", ["v1"])
    _, b = h.svc.api_keys.create("Mac B", ["v1"])
    async with lan(h.app, a) as ca, lan(h.app, b) as cb, lan(h.app, basic=PASSWORD) as admin:
        yield h, ca, cb, admin


async def test_a_key_sees_only_the_entries_it_created(keyed, wav):
    h, ca, cb, admin = keyed
    assert (await say(h, wav, headers=tag(ID), client=ca)).status_code == 200
    assert (await say(h, wav, headers=tag(ID2), client=cb)).status_code == 200
    assert [i["id"] for i in (await ca.get("/v1/dictations")).json()["items"]] == [ID]
    assert [i["id"] for i in (await cb.get("/v1/dictations")).json()["items"]] == [ID2]
    assert (await ca.get(f"/v1/dictations/{ID}")).status_code == 200
    assert (await ca.get(f"/v1/dictations/{ID2}")).status_code == 404
    assert (await report(h, {"delivered": "spoken"}, ID2, client=ca)).status_code == 404
    assert (await report(h, {"delivered": "spoken"}, ID, client=ca)).status_code == 200
    # the password sees them all (and the console route, which no key opens)
    assert len((await admin.get("/v1/dictations")).json()["items"]) == 2
    assert len((await admin.get("/api/dictations")).json()["items"]) == 2
    assert (await ca.get("/api/dictations")).status_code == 401


async def test_a_key_cannot_take_over_anothers_id_or_write_to_its_entry(keyed, wav, monkeypatch):
    h, ca, cb, admin = keyed
    await say(h, wav, headers=tag(ID), client=ca)
    r = await say(h, wav, headers=tag(ID), client=cb)                    # the same id from another key
    assert r.status_code == 200 and r.headers["x-dictation-id"] != ID    # a server id: A's entry is untouched
    assert (await admin.get(f"/api/dictations/{ID}")).json()["attempts"] == 1
    assert [i["id"] for i in (await cb.get("/v1/dictations")).json()["items"]] == [r.headers["x-dictation-id"]]
    await text_model(h, monkeypatch, "Bonjour")
    await cb.post("/v1/text/translate", json={"text": "hi", "target": "fr"}, headers=tag(ID))
    assert (await admin.get(f"/api/dictations/{ID}")).json()["steps"].get("translate") is None
    await ca.post("/v1/text/translate", json={"text": "hi", "target": "fr"}, headers=tag(ID))
    assert (await admin.get(f"/api/dictations/{ID}")).json()["steps"]["translate"]["status"] == "ok"


async def test_open_mode_and_loopback_see_everything(h, wav):
    await say(h, wav, headers=tag())
    assert len((await h.client.get("/v1/dictations")).json()["items"]) == 1


# ------------------------------------------------------------------ the setting
async def test_the_setting_defaults_on_and_validates(h):
    assert (await h.client.get("/api/settings")).json()["dictation_history"] is True
    assert (await h.client.put("/api/settings", json={"dictation_history": False})).json()["dictation_history"] is False
    for bad in ("yes", 1, None, "false"):
        r = await h.client.put("/api/settings", json={"dictation_history": bad})
        assert r.status_code == 422, bad
    assert (await h.client.get("/api/settings")).json()["dictation_history"] is False
    assert topic_of("dictation_history") == "settings"


def topic_of(key):
    return events.topic_for_setting(key)


async def test_history_off_still_tags_the_job_but_stores_nothing(h, wav):
    await h.client.put("/api/settings", json={"dictation_history": False})
    r = await say(h, wav, headers=tag(**{"X-Dictation-Client": "mac/0.1.0"}))
    assert r.status_code == 200 and "x-dictation-id" not in r.headers and "dictation_id" not in r.json()
    [job] = await jobs(h)
    assert job["source"] == "dictation" and FILE_NAME.match(job["filename"])
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM dictations")["n"] == 0
    assert (await report(h, {"delivered": "none"})).status_code == 404


async def test_history_off_failed_translation_deletes_the_row_and_offline_is_not_stored(h, wav):
    await h.client.put("/api/settings", json={"dictation_history": False})
    h.worker.installed = {TURBO}
    h.svc.pool.forget_probe(h.svc.workers.default()["id"])
    r = await say(h, wav, route="translations", headers=tag())
    assert r.status_code == 409 and "x-dictation-id" not in r.headers and await jobs(h) == []
    h.worker.online = False
    r = await say(h, wav, headers=tag())
    assert r.status_code == 503 and "x-dictation-id" not in r.headers and await jobs(h) == []


async def test_history_off_text_routes_store_nothing_and_old_entries_stay(h, wav, monkeypatch):
    await say(h, wav, headers=tag())
    await h.client.put("/api/settings", json={"dictation_history": False})
    await text_model(h, monkeypatch, "Bonjour")
    r = await h.client.post("/v1/text/translate", json={"text": "hi", "target": "fr"}, headers=tag())
    assert r.status_code == 200 and (await get_entry(h))["steps"].get("translate") is None
    body = (await h.client.get("/api/dictations")).json()
    assert body["keep_history"] is False and [i["id"] for i in body["items"]] == [ID]
    v1 = (await h.client.get("/v1/dictations")).json()
    assert v1["keep_history"] is False and len(v1["items"]) == 1


# ------------------------------------------------------------------ the console routes
async def seed(h, wav):
    """Three takes: a Mac dictation in Notes, a Linux dictation, and a translate take to French."""
    await say(h, wav, headers=tag("take-0000", **{"X-Dictation-Client": "mac/0.1.0",
                                                  "X-Dictation-App-Name": "Notes"}))
    h.worker.segments = [{"start": 0.0, "end": 2.0, "text": "Quarterly budget review"}]
    await say(h, wav, headers=tag("take-1111", **{"X-Dictation-Client": "linux/0.1.0"}))
    h.worker.segments = [{"start": 0.0, "end": 2.0, "text": "Open the window"}]
    await say(h, wav, headers=tag("take-2222", **{"X-Dictation-Client": "mac/0.1.0", "X-Dictation-Mode": "translate",
                                                  "X-Dictation-Target": "fr"}))
    h.svc.dictations._write("take-2222", translated_text="Ouvrez la fenêtre")
    h.svc.dictations.set_steps("take-2222", translate={"status": "ok", "at": "x"})
    h.svc.dictations._write("take-1111", cleaned_text="Quarterly budget review.")
    h.svc.dictations.set_steps("take-1111", cleanup={"status": "ok", "at": "x"})


async def ids(h, query=""):
    r = await h.client.get("/api/dictations" + query)
    assert r.status_code == 200, r.text
    return [i["id"] for i in r.json()["items"]]


async def test_console_list_filters(h, wav):
    await seed(h, wav)
    r = await h.client.get("/api/dictations")
    assert r.headers["cache-control"] == "no-store" and r.json()["next_cursor"] is None
    assert await ids(h) == ["take-2222", "take-1111", "take-0000"]
    assert await ids(h, "?client=linux") == ["take-1111"] and await ids(h, "?client=mac") == ["take-2222", "take-0000"]
    assert await ids(h, "?mode=translate") == ["take-2222"]
    assert await ids(h, "?q=NOTES") == ["take-0000"]                           # the app name, case-insensitive
    assert await ids(h, "?q=quarterly") == ["take-1111"]                       # the spoken text
    assert await ids(h, "?q=ouvrez") == ["take-2222"]                          # the translated text
    assert await ids(h, "?q=budget review.") == ["take-1111"]                  # the cleaned text
    assert await ids(h, "?q=100%25") == [] and await ids(h, "?q=nothing-matches") == []
    assert await ids(h, "?status=ok") == ["take-2222", "take-1111", "take-0000"] and await ids(h, "?status=failed") == []
    today = datetime.now(timezone.utc).date().isoformat()
    tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat()
    assert len(await ids(h, f"?since={today}")) == 3 and await ids(h, f"?since={tomorrow}") == []
    assert len(await ids(h, f"?since={today}T00:00:00%2B02:00")) == 3


async def test_console_list_status_and_paging(h, wav):
    await seed(h, wav)
    h.svc.dictations.set_steps("take-1111", paste={"status": "denied", "at": "x"})
    h.worker.online = False
    await say(h, wav, headers=tag("take-3333"))
    assert await ids(h, "?status=partial") == ["take-1111"] and await ids(h, "?status=failed") == ["take-3333"]
    first = (await h.client.get("/api/dictations?limit=2")).json()
    assert [i["id"] for i in first["items"]] == ["take-3333", "take-2222"] and first["next_cursor"]
    second = (await h.client.get(f"/api/dictations?limit=2&cursor={first['next_cursor']}")).json()
    assert [i["id"] for i in second["items"]] == ["take-1111", "take-0000"] and second["next_cursor"] is None
    page = (await h.client.get("/api/dictations?limit=1&status=ok")).json()          # the derived filter pages too
    assert [i["id"] for i in page["items"]] == ["take-2222"]
    nxt = (await h.client.get(f"/api/dictations?limit=1&status=ok&cursor={page['next_cursor']}")).json()
    assert [i["id"] for i in nxt["items"]] == ["take-0000"] and nxt["next_cursor"] is None


async def test_console_list_refuses_bad_params(h):
    for q in ("status=odd", "client=pc", "mode=odd", "limit=0", "limit=101", "limit=x", "since=yesterday",
              "cursor=!!", "q=" + "x" * 201):
        r = await h.client.get("/api/dictations?" + q)
        assert r.status_code == 422 and r.json()["code"] == "bad_request", q
        assert set(r.json()) == {"error", "detail", "code"}


async def test_console_get_and_not_found(h, wav):
    await seed(h, wav)
    r = await h.client.get("/api/dictations/take-2222")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    e = r.json()
    assert e["text"]["translated"] == "Ouvrez la fenêtre" and e["text"]["spoken"] == "Open the window"
    assert e["text"]["copy"] == "Ouvrez la fenêtre" and e["target"] == "fr"
    r = await h.client.get("/api/dictations/nope")
    assert r.status_code == 404 and r.json()["code"] == "not_found"


async def test_console_delete_removes_the_entry_job_and_audio(h, wav):
    await seed(h, wav)
    job = h.svc.store.row((await get_entry(h, "take-0000"))["job_id"])
    r = await h.client.delete("/api/dictations/take-0000")
    assert r.status_code == 204 and r.content == b""
    assert h.svc.store.row(job["id"]) is None and not os.path.exists(job["audio_path"])
    assert await ids(h) == ["take-2222", "take-1111"]
    r = await h.client.delete("/api/dictations/take-0000")
    assert r.status_code == 404 and r.json()["code"] == "not_found"


async def test_console_delete_while_running_is_409(h, wav):
    h.worker.gate = asyncio.Event()
    task = asyncio.create_task(say(h, wav, headers=tag()))
    for _ in range(100):
        await asyncio.sleep(0.02)
        if h.svc.dictations.row(ID):
            break
    r = await h.client.delete(f"/api/dictations/{ID}")
    assert r.status_code == 409 and r.json()["code"] == "running"
    assert (await get_entry(h))["status"] == "running"
    h.worker.gate.set()
    await task
    assert (await h.client.delete(f"/api/dictations/{ID}")).status_code == 204


async def test_deleting_the_job_deletes_the_entry(h, wav):
    await say(h, wav, headers=tag())
    job_id = (await get_entry(h))["job_id"]
    assert (await h.client.delete(f"/api/jobs/{job_id}")).status_code == 204
    assert h.svc.dictations.row(ID) is None


async def test_clear_needs_a_strict_confirm(h, wav):
    await seed(h, wav)
    other = await h.upload(wav)                                              # a console job must survive
    await h.wait_status(other["id"])
    for body, status, code in [(None, 400, "confirm_required"), ({}, 400, "confirm_required"),
                               ({"confirm": False}, 400, "confirm_required"),
                               ({"confirm": "yes"}, 422, "bad_request"), ({"confirm": 1}, 422, "bad_request"),
                               ({"confirm": True, "extra": 1}, 422, "bad_request"), ([True], 422, "bad_request")]:
        r = await h.client.post("/api/dictations/clear", json=body) if body is not None else \
            await h.client.post("/api/dictations/clear")
        assert (r.status_code, r.json()["code"]) == (status, code), body
    assert len(await ids(h)) == 3
    r = await h.client.post("/api/dictations/clear", json={"confirm": True})
    assert r.status_code == 200 and r.json() == {"deleted": 3} and r.headers["cache-control"] == "no-store"
    assert await ids(h) == [] and [j["id"] for j in await jobs(h)] == [other["id"]]
    assert (await h.client.post("/api/dictations/clear", json={"confirm": True})).json() == {"deleted": 0}
    assert os.path.exists(h.svc.store.row(other["id"])["audio_path"])


async def test_clear_while_a_dictation_runs_is_409(h, wav):
    h.worker.gate = asyncio.Event()
    task = asyncio.create_task(say(h, wav, headers=tag()))
    for _ in range(100):
        await asyncio.sleep(0.02)
        if h.svc.dictations.row(ID):
            break
    r = await h.client.post("/api/dictations/clear", json={"confirm": True})
    assert r.status_code == 409 and r.json()["code"] == "running"
    h.worker.gate.set()
    await task


async def test_writes_wait_while_all_history_clears_and_cross_site_is_refused(h, wav, monkeypatch):
    await say(h, wav, headers=tag())
    r = await h.client.delete(f"/api/dictations/{ID}", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and r.json()["code"] == "cross_origin" and h.svc.dictations.row(ID)
    r = await h.client.post("/api/dictations/clear", json={"confirm": True}, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403
    monkeypatch.setattr(type(h.svc.history), "deleting", property(lambda s: True))
    for call in (lambda: h.client.delete(f"/api/dictations/{ID}"),
                 lambda: h.client.post("/api/dictations/clear", json={"confirm": True}),
                 lambda: h.client.post(f"/api/dictations/{ID}/cleanup", json={}),
                 lambda: h.client.post(f"/api/dictations/{ID}/retranscribe", json={})):
        r = await call()
        assert r.status_code == 503 and r.json()["code"] == "history_clearing"
    assert (await h.client.get("/api/dictations")).status_code == 200            # reads still answer


# ------------------------------------------------------------------ MCP
async def test_mcp_list_jobs_hides_dictation_jobs(h, wav):
    await say(h, wav)                                                              # an api job
    await say(h, wav, headers=tag())                                               # a dictation take
    await h.client.put("/api/settings", json={"dictation_history": False})
    await say(h, wav, headers=tag(ID2))                                            # history off: still hidden
    dictation_jobs = [j["id"] for j in await jobs(h) if j["source"] == "dictation"]
    assert len(dictation_jobs) == 2 and len(await jobs(h)) == 3
    async with Client(h.app.state.mcp) as c:
        listed = (await c.call_tool("list_jobs", {"limit": 20})).structured_content["jobs"]
        assert len(listed) == 1 and listed[0]["id"] not in dictation_jobs
        with_query = (await c.call_tool("list_jobs", {"limit": 20, "query": "GoDaddy"})).structured_content["jobs"]
        assert [j["id"] for j in with_query] == [listed[0]["id"]]
        # hidden jobs do not count toward the limit
        assert len((await c.call_tool("list_jobs", {"limit": 1})).structured_content["jobs"]) == 1
        # get_transcript still answers for a known id
        r = await c.call_tool("get_transcript", {"job_id": dictation_jobs[0], "format": "text"})
        assert not r.is_error and "GoDaddy" in r.structured_content["result"]


# ------------------------------------------------------------------ retention, clear all history, live updates
async def test_transcript_retention_deletes_the_entry(h, wav):
    await say(h, wav, headers=tag())
    h.svc.db.execute("UPDATE jobs SET finished_at='2020-01-01T00:00:00.000Z', created_at='2020-01-01T00:00:00.000Z'")
    h.svc.db.set_setting("transcript_retention_days", 30)
    h.svc.sweep_now()
    assert h.svc.dictations.row(ID) is None and await jobs(h) == []


async def test_audio_retention_keeps_the_entry_but_not_the_audio(h, wav):
    await say(h, wav, headers=tag())
    job = h.svc.store.row((await get_entry(h))["job_id"])
    h.svc.db.execute("UPDATE jobs SET finished_at='2020-01-01T00:00:00.000Z', created_at='2020-01-01T00:00:00.000Z'")
    h.svc.db.set_setting("audio_retention_days", 7)
    h.svc.sweep_now()
    e = await get_entry(h)
    assert e["audio_available"] is False and e["text"]["spoken"] and e["status"] == "ok"
    assert not os.path.exists(job["audio_path"])


async def test_audio_retention_zero_removes_the_audio_after_transcription(h, wav):
    h.svc.db.set_setting("audio_retention_days", 0)
    await say(h, wav, headers=tag())
    e = await get_entry(h)
    assert e["audio_available"] is False and e["text"]["spoken"]


async def test_a_held_take_is_skipped_by_the_sweep(h, wav):
    await say(h, wav, headers=tag())
    job_id = (await get_entry(h))["job_id"]
    h.svc.db.execute("UPDATE jobs SET finished_at='2020-01-01T00:00:00.000Z', created_at='2020-01-01T00:00:00.000Z'")
    h.svc.db.set_setting("transcript_retention_days", 30)
    h.svc.runner.hold_audio(job_id)
    h.svc.sweep_now()
    assert h.svc.dictations.row(ID) is not None
    h.svc.runner.release_audio(job_id)


async def test_clear_all_history_removes_the_entries(h, wav):
    await seed(h, wav)
    r = await h.client.post("/api/history/clear", json={"confirm": True})
    assert r.status_code == 202
    for _ in range(200):
        if (await h.client.get("/api/history/clear")).json()["state"] in ("done", "failed"):
            break
        await asyncio.sleep(0.05)
    assert (await h.client.get("/api/history/clear")).json()["state"] == "done"
    assert await ids(h) == [] and await jobs(h) == []
    assert h.svc.db.one("SELECT COUNT(*) AS n FROM dictations")["n"] == 0


async def test_table_schema_and_idempotent_create(h):
    from whisper_app.dictations import Dictations
    Dictations(h.svc)                                                             # a second boot: no error
    cols = [r["name"] for r in h.svc.db.all("PRAGMA table_info(dictations)")]
    assert cols == ["id", "job_id", "client", "client_version", "mode", "target", "app_id", "app_name", "api_key_id",
                    "translated_text", "cleaned_text", "truncated", "delivered", "steps", "attempts", "created_at",
                    "updated_at", "app_site", "app_category", "selection_text", "edited_text", "answer_text", "device"]
    assert any(r["name"] == "dictations_created" for r in h.svc.db.all("PRAGMA index_list(dictations)"))
    fks = h.svc.db.all("PRAGMA foreign_key_list(dictations)")
    assert fks[0]["table"] == "jobs" and fks[0]["on_delete"] == "CASCADE"


async def test_the_dictations_topic_hears_every_entry_write(h, wav):
    from test_change_feed import Sse
    assert "dictations" in events.TOPICS
    async with Sse(h.app) as sse:
        await say(h, wav, headers=tag())
        await sse.until(lambda: sse.changes("dictations"))
        n = len(sse.changes("dictations"))
        await asyncio.sleep(0.4)
        await report(h, {"delivered": "spoken"})
        await sse.until(lambda: len(sse.changes("dictations")) > n)
        n = len(sse.changes("dictations"))
        await asyncio.sleep(0.4)
        await h.client.delete(f"/api/dictations/{ID}")
        await sse.until(lambda: len(sse.changes("dictations")) > n)


async def test_no_text_in_the_change_event_or_the_log(h, wav, caplog):
    caplog.set_level("DEBUG")
    await say(h, wav, headers=tag(**{"X-Dictation-App-Name": "Secret Notes App"}))
    assert "Secret Notes App" not in caplog.text and "GoDaddy" not in caplog.text


# ------------------------------------------------------------------ review fixes
@pytest.mark.parametrize("raw", [
    '{"total_sec": NaN}', '{"total_sec": Infinity}', '{"total_sec": -Infinity}', '{"total_sec": -1}',
    '{"total_sec": 86401}', '{"cleanup": {"status": "client-timeout", "sec": NaN}}',
    '{"cleanup": {"status": "client-timeout", "sec": 1e999}}',
    '{"paste": {"status": "pasted"}, "total_sec": NaN}',
])
async def test_report_refuses_non_finite_and_absurd_numbers(h, wav, raw):
    await say(h, wav, headers=tag())
    r = await h.client.post(f"/v1/dictations/{ID}/report", content=raw, headers={"content-type": "application/json"})
    assert r.status_code == 422 and r.json()["error"]["code"] == "bad_request"
    assert (await h.client.get("/api/dictations")).status_code == 200            # the lists still answer
    assert (await h.client.get(f"/v1/dictations/{ID}")).status_code == 200


async def test_reclean_refuses_a_non_finite_timeout(h, wav):
    await say(h, wav, headers=tag())
    for raw in ('{"timeout_sec": NaN}', '{"timeout_sec": Infinity}'):
        r = await h.client.post(f"/api/dictations/{ID}/cleanup", content=raw,
                                headers={"content-type": "application/json"})
        assert (r.status_code, r.json()["code"]) == (422, "bad_request")


async def test_a_retry_that_times_out_leaves_no_orphan_job(h, wav, monkeypatch):
    await say(h, wav, headers=tag())
    old = (await get_entry(h))["job_id"]
    monkeypatch.setattr("whisper_app.openai_api.SYNC_TIMEOUT_SEC", 0.2)
    h.worker.gate = asyncio.Event()
    r = await say(h, wav, headers=tag())
    assert r.status_code == 504 and r.headers["x-dictation-id"] == ID
    e = await get_entry(h)
    assert e["job_id"] == old and e["attempts"] == 2 and e["steps"]["transcribe"]["code"] == "timeout"
    assert [j["id"] for j in await jobs(h)] == [old]
    h.worker.gate.set()


async def test_a_retry_that_is_cancelled_leaves_no_orphan_job(h, wav):
    await say(h, wav, headers=tag())
    old = (await get_entry(h))["job_id"]
    h.worker.gate = asyncio.Event()
    task = asyncio.create_task(say(h, wav, headers=tag()))
    for _ in range(100):
        await asyncio.sleep(0.02)
        if h.svc.dictations.row(ID)["attempts"] == 2:
            break
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    e = await get_entry(h)
    assert e["job_id"] == old and e["steps"]["transcribe"]["code"] == "cancelled"
    assert [j["id"] for j in await jobs(h)] == [old]
    h.worker.gate.set()


async def test_a_first_take_that_times_out_stays_and_resolves_from_its_job(h, wav, monkeypatch):
    monkeypatch.setattr("whisper_app.openai_api.SYNC_TIMEOUT_SEC", 0.2)
    h.worker.gate = asyncio.Event()
    r = await say(h, wav, headers=tag())
    assert r.status_code == 504
    assert (await get_entry(h))["status"] == "running"
    h.worker.gate.set()
    for _ in range(100):
        await asyncio.sleep(0.02)
        if (await get_entry(h))["status"] == "ok":
            break
    e = await get_entry(h)
    assert e["status"] == "ok" and e["steps"]["transcribe"]["status"] == "ok"


async def test_commit_after_the_job_is_gone_stores_nothing(h):
    from whisper_app.dictations import Take
    cap = h.svc.dictations.capture(Take(ID, "mac", None, "dictate", None, None, None), None)
    cap.attached, cap.job_id = True, "01JOBGONE"
    cap.commit()                                                          # no foreign-key error
    assert h.svc.dictations.row(ID) is None


async def test_v1_get_of_an_entry_without_a_job_is_404(h, wav):
    await say(h, wav, headers=tag())
    h.svc.db.conn.execute("PRAGMA foreign_keys=OFF")
    h.svc.db.conn.execute("UPDATE dictations SET job_id='nothing' WHERE id=?", (ID,))
    h.svc.db.conn.execute("PRAGMA foreign_keys=ON")
    assert (await h.client.get(f"/v1/dictations/{ID}")).status_code == 404


async def test_jobs_list_source_filters_apply_before_paging(h, wav):
    await say(h, wav)                                                    # api
    for n in range(3):
        await say(h, wav, headers=tag(f"take-id-{n}000"))               # dictation
    default = (await h.client.get("/api/jobs")).json()["items"]
    assert len(default) == 4                                             # no param: unchanged
    only = (await h.client.get("/api/jobs?source=dictation")).json()["items"]
    assert len(only) == 3 and {j["source"] for j in only} == {"dictation"}
    page = (await h.client.get("/api/jobs?exclude_source=dictation&limit=1")).json()
    assert [j["source"] for j in page["items"]] == ["api"] and page["next_cursor"] is None   # no short page
    page = (await h.client.get("/api/jobs?source=dictation&limit=2")).json()
    assert len(page["items"]) == 2 and page["next_cursor"]
    q = (await h.client.get("/api/jobs?exclude_source=dictation&q=GoDaddy")).json()["items"]
    assert [j["source"] for j in q] == ["api"]                           # the search path too
    assert (await h.client.get("/api/jobs?source=nope")).status_code == 422
    assert (await h.client.get("/api/jobs?exclude_source=nope")).status_code == 422


async def test_dictation_list_carries_total_ignoring_filters(h, wav):
    await seed(h, wav)
    body = (await h.client.get("/api/dictations?client=linux&limit=1")).json()
    assert body["total"] == 3 and len(body["items"]) == 1
    assert (await h.client.get("/api/dictations?q=nothing-matches")).json()["total"] == 3


# ------------------------------------------------------------------ item 6: `device` = the key's name at request time
async def test_device_is_the_key_name_for_key_entries_and_null_otherwise(keyed, wav):
    h, ca, cb, admin = keyed
    await say(h, wav, headers=tag(ID), client=ca)
    await say(h, wav, headers=tag(ID2), client=cb)
    await say(h, wav, headers=tag("cccccccc-1111-4222-8333-444444444444"), client=admin)       # the password: no device
    items = {i["id"]: i["device"] for i in (await admin.get("/api/dictations")).json()["items"]}
    assert items == {ID: "Mac A", ID2: "Mac B", "cccccccc-1111-4222-8333-444444444444": None}
    assert (await admin.get(f"/api/dictations/{ID}")).json()["device"] == "Mac A"
    assert (await ca.get("/v1/dictations")).json()["items"][0]["device"] == "Mac A"
    assert (await ca.get(f"/v1/dictations/{ID}")).json()["device"] == "Mac A"
    # a later rename does not rewrite history
    key_id = next(k["id"] for k in h.svc.api_keys.list() if k["name"] == "Mac A")
    h.svc.api_keys.update(key_id, name="Renamed")
    assert (await admin.get(f"/api/dictations/{ID}")).json()["device"] == "Mac A"


async def test_device_is_null_in_open_mode_and_on_loopback(h, wav):
    await say(h, wav, headers=tag())
    entry = await get_entry(h)
    assert "device" in entry and entry["device"] is None
    assert (await h.client.get("/v1/dictations")).json()["items"][0]["device"] is None


def test_device_column_is_an_idempotent_migration(tmp_path):
    import sqlite3
    from whisper_app.db import Database
    from whisper_app.dictations import Dictations, SCHEMA
    path = str(tmp_path / "old.db")
    db = Database(path)
    db.execute("DROP TABLE IF EXISTS dictations")
    db.execute(SCHEMA)                                           # the table as an earlier build made it: no `device`
    class Svc:                                                   # Dictations only needs the db at construction
        pass
    svc = Svc()
    svc.db = db
    for _ in range(2):
        Dictations(svc)
        cols = [c["name"] for c in db.all("PRAGMA table_info(dictations)")]
        assert cols.count("device") == 1
