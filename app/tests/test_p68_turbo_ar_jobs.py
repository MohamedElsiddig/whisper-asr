"""#68 S1 (app side): the Arabic-dialect Whisper Turbo (`turbo-ar`) for console jobs and Compare. Arabic only, no
translate, no cloud, no prompt, sentence-level line timings estimated inside the model's ~30 s blocks. Large-v3 stays the
default. Fakes only (a CUDA-style STT over httpx.MockTransport): no real worker, no network, no keys."""
import asyncio

import httpx
import pytest

from cloud_fakes import FakeGroq, FakeOpenAI
from test_cloud_jobs import GROQ_URL, GROQ_KEY, router
from test_p68_turbo_ar import AR, ArSTT
from test_parakeet_routing import LARGE_ID
from test_workers import add_remote
from whisper_app import ar_timing
from whisper_app.models import TURBO_AR, TURBO_AR_TIMING_NOTE

S = ["مرحبا بكم في هذا الاجتماع.", "سنبدأ اليوم بمراجعة الأرقام؟", "نعم، هذا صحيح تماما!", "ثم ننتقل: إلى البند الثاني"]


class BlockSTT(ArSTT):
    """The dialect Turbo answers one ~30 s block holding several sentences; Large-v3 answers its usual one segment."""

    def __call__(self, request):
        resp = super().__call__(request)
        path = request.url.path
        if path.endswith("/audio/transcriptions") and self.requests and self.requests[-1].get("model") == AR:
            return httpx.Response(200, json={"task": "transcribe", "language": "ar", "duration": 3.0,
                                             "text": " ".join(S),
                                             "segments": [{"id": 0, "start": 0.0, "end": 3.0, "text": " " + " ".join(S)}]})
        return resp


async def rig(make_harness, ar_present=True):
    stt = BlockSTT(ar_present=ar_present)
    h = await make_harness(worker_transport=httpx.MockTransport(stt))
    w = await add_remote(h)
    return h, stt, w


async def post(h, wav, **form):
    with open(wav, "rb") as f:
        return await h.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")}, data=form)


# ---------------------------------------------------------------- the splitter
def blocks(n=4, length=30.0, gap=0.0):
    out, t = [], 0.0
    for i in range(n):
        text = " ".join(S) + f" جملة {i}."
        out.append({"start": t, "end": t + length - i, "text": text})
        t += length - i + gap
    return out


def test_splitter_is_contiguous_proportional_and_keeps_the_outer_bounds():
    segs = blocks()
    out = ar_timing.split_blocks(segs)
    assert len(out) > len(segs)
    for seg in segs:
        mine = [p for p in out if seg["start"] <= p["start"] < seg["end"]]
        assert len(mine) == 6                  # four sentences, the colon cuts the last, plus the tail
        assert mine[0]["start"] == seg["start"] and mine[-1]["end"] == seg["end"]        # exact outer bounds
        assert all(a["end"] == b["start"] for a, b in zip(mine, mine[1:]))               # contiguous
        assert all(p["end"] > p["start"] for p in mine)
        total = sum(len(p["text"]) for p in mine)
        for p in mine[:-1]:                                                              # proportional to characters
            want = (seg["end"] - seg["start"]) * len(p["text"]) / total
            assert abs((p["end"] - p["start"]) - want) < 0.01
        assert " ".join(p["text"] for p in mine) == seg["text"]
    assert all(a["end"] <= b["start"] + 1e-9 for a, b in zip(out, out[1:]))              # monotonic across blocks


def test_splitter_cuts_on_every_mark_and_keeps_numbers_whole():
    out = ar_timing.split_segment({"start": 0.0, "end": 20.0,
                                   "text": "السعر 3.5 دولار. هل تأتي؟ لا! حسنا، تمام:\nالسطر التالي 12:30 مساء"})
    assert len(out) >= 4 and " ".join(p["text"] for p in out).replace("\n", " ").count("؟") == 1
    assert any("3.5" in p["text"] for p in out) and any("12:30" in p["text"] for p in out)
    assert all("3.5" in p["text"] for p in out if "السعر" in p["text"])
    assert all("12:30" in p["text"] for p in out if "السطر" in p["text"])


def test_splitter_merges_tiny_fragments_and_keeps_a_minimum_length():
    out = ar_timing.split_segment({"start": 10.0, "end": 14.0,
                                   "text": "نعم. لا. حسنا. هذه جملة طويلة جدا فيها كلمات كثيرة كثيرة كثيرة."})
    assert out[0]["start"] == 10.0 and out[-1]["end"] == 14.0
    assert all(p["end"] - p["start"] >= ar_timing.MIN_PIECE_SEC - 1e-6 for p in out)
    assert " ".join(p["text"] for p in out) == "نعم. لا. حسنا. هذه جملة طويلة جدا فيها كلمات كثيرة كثيرة كثيرة."


def test_splitter_leaves_short_or_degenerate_blocks_alone():
    one = {"start": 1.0, "end": 9.0, "text": "جملة واحدة بلا علامة"}
    assert ar_timing.split_segment(one) == [one]
    short = {"start": 1.0, "end": 1.4, "text": "نعم. لا. ربما."}                  # too short to give pieces 0.5 s
    assert ar_timing.split_segment(short) == [short]
    zero = {"start": 5.0, "end": 5.0, "text": "أ. ب. ج."}
    out = ar_timing.split_segment(zero)
    assert out == [zero]
    assert ar_timing.split_blocks([]) == [] and ar_timing.split_blocks(None) == []


# ---------------------------------------------------------------- accepted jobs
async def test_auto_means_arabic_by_the_model_with_no_prompt_and_estimated_lines(make_harness, wav):
    h, stt, w = await rig(make_harness)
    assert (await h.client.post("/api/vocabulary", json={"term": "GoDaddy"})).status_code == 201
    r = await post(h, wav, worker_id=w["id"], language="auto", model="turbo-ar", prompt="my words")
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["language_req"] == "ar" and job["model_requested"] == "turbo-ar"
    done = await h.wait_status(job["id"])
    assert done["status"] == "done", done
    assert done["language"] == "ar" and done["language_source"] == "model" and done["language_req"] == "ar"
    assert done["model"] == "turbo-ar" and done["model_requested"] == "turbo-ar"
    assert done["vocab_used"] == [] and done["vocab_skipped"] == "turbo_ar_no_prompt"
    assert done["model_note"] == TURBO_AR_TIMING_NOTE and done["timestamps_approximate"] is True
    assert done["transcribed_by"].startswith("Whisper Turbo · Arabic dialects")
    model, fields = stt.seq[0]
    assert model == AR and fields.get("language") == "ar" and fields.get("prompt", "") == ""
    assert all(m == AR for m, _ in stt.seq)                                # no detection pass on another model
    rows = h.svc.store.segments(done["id"])
    assert len(rows) == 4 and rows[0]["start"] == 0.0 and rows[-1]["end"] == 3.0
    assert all(a["end"] == b["start"] for a, b in zip(rows, rows[1:])) and all(x["end"] > x["start"] for x in rows)


async def test_chosen_arabic_is_chosen_and_nothing_skipped_without_a_prompt(make_harness, wav):
    h, stt, w = await rig(make_harness)
    done = await h.wait_status((await post(h, wav, worker_id=w["id"], language="ar", model="turbo-ar")).json()["id"])
    assert done["language_source"] == "chosen" and done["vocab_skipped"] is None and done["status"] == "done"


async def test_the_worker_id_and_repo_aliases_are_accepted_for_jobs(make_harness, wav):
    h, stt, w = await rig(make_harness)
    for name in (AR, "oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2"):
        r = await post(h, wav, worker_id=w["id"], language="ar", model=name)
        assert r.status_code == 201 and r.json()["model_requested"] == "turbo-ar"


# ---------------------------------------------------------------- refusals
@pytest.mark.parametrize("language", ["en"])
async def test_a_non_arabic_language_is_422_language_unsupported(make_harness, wav, language):
    h, stt, w = await rig(make_harness)
    r = await post(h, wav, worker_id=w["id"], language=language, model="turbo-ar")
    assert r.status_code == 422 and r.json()["code"] == "language_unsupported" and "Arabic" in r.json()["error"]
    assert stt.seq == []


async def test_other_language_codes_are_refused_by_the_existing_validation(make_harness, wav):
    h, stt, w = await rig(make_harness)
    r = await post(h, wav, worker_id=w["id"], language="fr", model="turbo-ar")
    assert r.status_code == 422


async def test_translate_is_422_task_unsupported_never_a_silent_swap(make_harness, wav):
    h, stt, w = await rig(make_harness)
    r = await post(h, wav, worker_id=w["id"], language="auto", model="turbo-ar", task="translate")
    assert r.status_code == 422 and r.json()["code"] == "task_unsupported" and "large-v3" in r.json()["error"]
    assert stt.seq == [] and h.svc.db.one("SELECT COUNT(*) AS n FROM jobs")["n"] == 0      # nothing was queued


async def test_a_cloud_worker_is_refused(make_harness, wav):
    h = await make_harness(worker_transport=router(FakeGroq(duration=5.0), FakeOpenAI(duration=5.0)))
    wid = h.svc.workers.create(name="Groq", kind="openai_compatible", url=GROQ_URL, token=GROQ_KEY,
                               model="whisper-large-v3-turbo")["id"]
    r = await post(h, wav, worker_id=wid, language="ar", model="turbo-ar")
    assert r.status_code == 422 and r.json()["code"] == "cloud_not_allowed"
    await h.client.put("/api/settings", json={"job_default_worker": wid})      # a cloud default stays local, as Parakeet
    assert h.svc.check_worker(None, source="upload", model="turbo-ar") is None


async def test_a_native_mac_worker_is_422_model_unsupported(make_harness, wav):
    h = await make_harness()                                                    # the conftest FakeWorker: native Mac
    r = await post(h, wav, language="ar", model="turbo-ar")
    assert r.status_code == 422 and r.json()["code"] == "model_unsupported"


async def test_a_cuda_worker_without_the_row_is_422_model_unsupported(make_harness, wav):
    from test_parakeet_routing import PkSTT
    h = await make_harness(worker_transport=httpx.MockTransport(PkSTT()))
    w = await add_remote(h)
    r = await post(h, wav, worker_id=w["id"], language="ar", model="turbo-ar")
    assert r.status_code == 422 and r.json()["code"] == "model_unsupported"


async def test_not_downloaded_is_the_existing_409(make_harness, wav):
    h, stt, w = await rig(make_harness, ar_present=False)
    r = await post(h, wav, worker_id=w["id"], language="ar", model="turbo-ar")
    assert r.status_code == 409 and r.json()["code"] == "model_not_installed"
    assert "Arabic dialects" in r.json()["error"] and stt.seq == []


# ---------------------------------------------------------------- Compare
async def wait_variant(h, job_id, model, tries=100):
    for _ in range(tries):
        v = [x for x in (await h.client.get(f"/api/jobs/{job_id}/variants")).json()["variants"] if x["model"] == model]
        if v and v[0]["status"] in ("done", "failed"):
            return v[0]
        await asyncio.sleep(0.05)
    raise AssertionError("variant never finished")


async def test_compare_runs_on_an_arabic_job_with_estimated_lines_and_no_prompt(make_harness, wav):
    h, stt, w = await rig(make_harness)
    done = await h.wait_status((await post(h, wav, worker_id=w["id"], language="ar", model="large-v3",
                                           prompt="words")).json()["id"])
    r = await h.client.post(f"/api/jobs/{done['id']}/variants", json={"model": "turbo-ar"})
    assert r.status_code == 202, r.text
    v = await wait_variant(h, done["id"], "turbo-ar")
    assert v["status"] == "done" and len(v["segments"]) == 4
    model, fields = stt.seq[-1]
    assert model == AR and fields.get("prompt", "") == ""


async def test_compare_with_an_english_or_unknown_language_job_is_refused(make_harness, wav):
    h, stt, w = await rig(make_harness)
    en = await h.wait_status((await post(h, wav, worker_id=w["id"], language="en", model="turbo")).json()["id"])
    r = await h.client.post(f"/api/jobs/{en['id']}/variants", json={"model": "turbo-ar"})
    assert r.status_code == 409 and r.json()["code"] == "language_unsupported"
    assert AR not in [m for m, _ in stt.seq]


async def test_compare_with_a_translation_is_refused(make_harness, wav):
    h, stt, w = await rig(make_harness)
    h.whisper_engine()
    done = await h.wait_status((await post(h, wav, worker_id=w["id"], language="ar", model="large-v3",
                                           task="translate")).json()["id"])
    r = await h.client.post(f"/api/jobs/{done['id']}/variants", json={"model": "turbo-ar"})
    assert r.status_code == 409 and r.json()["code"] == "task_unsupported"


# ---------------------------------------------------------------- everything else still refuses it
async def test_final_model_and_live_still_refuse_it(make_harness, wav):
    h, stt, w = await rig(make_harness)
    r = await h.client.put("/api/settings", json={"final_model": "turbo-ar"})
    assert r.status_code == 422
    assert (await h.client.put("/api/settings", json={"live_model": "turbo-ar"})).status_code == 422
    r = await h.client.post("/api/live/sessions", json={"language": "ar", "model": "turbo-ar", "worker_id": w["id"]})
    assert r.status_code == 422
    await h.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    with open(wav, "rb") as f:
        r = await h.client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                data={"model": "turbo-ar", "language": "ar"})
    assert r.status_code == 200 and any(m == AR for m, _ in stt.seq)          # /v1 takes it by explicit name
    assert h.svc.check_model("turbo") == "turbo"
    with pytest.raises(Exception):
        h.svc.check_model("turbo-ar", "mcp")                                 # MCP and dictation never name it
    assert h.svc.check_model("turbo-ar", "upload") == TURBO_AR


async def test_large_v3_and_turbo_jobs_are_unchanged(make_harness, wav):
    h, stt, w = await rig(make_harness)
    assert (await h.client.post("/api/vocabulary", json={"term": "GoDaddy"})).status_code == 201
    for model, wid in (("large-v3", LARGE_ID), ("turbo", "large-v3-turbo")):
        done = await h.wait_status((await post(h, wav, worker_id=w["id"], language="ar", model=model)).json()["id"])
        assert done["status"] == "done" and done["model"] == model
        assert done["model_note"] is None and done["vocab_skipped"] is None and done["timestamps_approximate"] is False
        assert done["language_source"] == "chosen"
        m, fields = [x for x in stt.seq if x[0] == wid][-1]
        assert "GoDaddy" in fields.get("prompt", "")
        assert len(h.svc.store.segments(done["id"])) == 1                  # no splitting for the Whisper models


async def test_an_ha_turbo_ar_utterance_job_is_not_marked_approximate(make_harness, wav):
    h, stt, w = await rig(make_harness)
    jid = h.svc.store.create_finished(
        job_id="01HAUTTERANCE0000000000000", filename="ha.wav", source="wyoming", size_bytes=1, audio_sec=2.0,
        language_req="ar", language="ar", language_source="chosen", text="نص", audio_path=str(wav),
        audio_mime="audio/wav", model="turbo-ar", worker_id=w["id"], worker_label="w", transcribed_by="x",
        processing_sec=0.5, vocabulary=False)
    pub = h.svc.store.public(jid)
    assert pub["model"] == "turbo-ar" and pub["timestamps_approximate"] is False


async def test_using_a_turbo_ar_variant_moves_the_timing_note_with_it(make_harness, wav):
    h, stt, w = await rig(make_harness)
    done = await h.wait_status((await post(h, wav, worker_id=w["id"], language="ar", model="large-v3")).json()["id"])
    assert done["timestamps_approximate"] is False
    await h.client.post(f"/api/jobs/{done['id']}/variants", json={"model": "turbo-ar"})
    await wait_variant(h, done["id"], "turbo-ar")
    used = (await h.client.post(f"/api/jobs/{done['id']}/variants/turbo-ar/use")).json()
    assert used["model"] == "turbo-ar" and used["timestamps_approximate"] is True
    back = (await h.client.post(f"/api/jobs/{done['id']}/variants/large-v3/use")).json()
    assert back["model"] == "large-v3" and back["timestamps_approximate"] is False and back["model_note"] is None


async def test_a_queued_turbo_ar_job_whose_worker_is_cloud_fails_instead_of_swapping(make_harness, wav):
    h = await make_harness(worker_transport=router(FakeGroq(duration=5.0), FakeOpenAI(duration=5.0)))
    wid = h.svc.workers.create(name="Groq", kind="openai_compatible", url=GROQ_URL, token=GROQ_KEY,
                               model="whisper-large-v3-turbo")["id"]
    jid = h.svc.store.create(filename="a.wav", source="upload", size_bytes=1, audio_sec=3.0, language_req="ar",
                             prompt="", audio_path=str(wav), audio_mime="audio/wav", worker_req=wid,
                             model_req="turbo-ar")
    h.runner.notify() if hasattr(h, "runner") else h.svc.runner.notify()
    done = await h.wait_status(jid)
    assert done["status"] == "failed" and done["error_code"] == "cloud_not_allowed" and done["model"] != "turbo"


# ---------------------------------------------------------------- /v1 (explicit name only)
async def _v1(h, wav, route="transcriptions", **data):
    with open(wav, "rb") as f:
        return await h.client.post(f"/v1/audio/{route}", files={"file": ("a.wav", f, "audio/wav")}, data=data)


@pytest.mark.parametrize("prefix,name", [("/v1", "turbo-ar"), ("/openai/v1", "large-v3-turbo-ar")])
async def test_v1_turbo_ar_runs_on_it_and_auto_means_arabic(make_harness, wav, prefix, name):
    h, stt, w = await rig(make_harness)
    await h.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    with open(wav, "rb") as f:
        r = await h.client.post(f"{prefix}/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                data={"model": name, "response_format": "verbose_json"})
    assert r.status_code == 200, r.text
    assert r.json()["language"] == "ar"
    assert stt.requests and all(q.get("model") == AR and q.get("language") == "ar" for q in stt.requests)


async def test_v1_turbo_ar_english_is_422_language_unsupported(make_harness, wav):
    h, stt, w = await rig(make_harness)
    await h.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    r = await _v1(h, wav, model="turbo-ar", language="en")
    assert r.status_code == 422 and r.json()["error"]["code"] == "language_unsupported"
    assert r.json()["error"]["param"] == "language" and h.svc.db.all("SELECT id FROM jobs") == []


async def test_v1_turbo_ar_worker_without_it_is_422_model_unsupported(make_harness, wav):
    h, stt, w = await rig(make_harness, ar_present=True)
    stt.models[:] = [m for m in stt.models if m["id"] != AR]
    await h.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    r = await _v1(h, wav, model="turbo-ar")
    assert r.status_code == 422 and r.json()["error"]["code"] == "model_unsupported"
    assert r.json()["error"]["param"] == "model" and not stt.requests


async def test_v1_turbo_ar_translations_is_400_task_unsupported(make_harness, wav):
    h, stt, w = await rig(make_harness)
    await h.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    r = await _v1(h, wav, "translations", model="turbo-ar")
    assert r.status_code == 400 and r.json()["error"]["code"] == "task_unsupported"
    assert h.svc.db.all("SELECT id FROM jobs") == [] and not stt.requests


async def test_a_dictation_take_naming_turbo_ar_stays_on_the_default(make_harness, wav):
    from test_dictations import tag
    h, stt, w = await rig(make_harness)
    await h.client.patch(f"/api/workers/{w['id']}", json={"is_default": True})
    with open(wav, "rb") as f:
        r = await h.client.post("/v1/audio/transcriptions", headers=tag(), files={"file": ("a.wav", f, "audio/wav")},
                                data={"model": "turbo-ar", "language": "en"})
    assert r.status_code == 200 and stt.requests and all(q.get("model") != AR for q in stt.requests)
