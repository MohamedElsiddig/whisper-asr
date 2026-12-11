"""#68 on the Mac: a native worker that lists the Arabic-dialect Turbo (`large-v3-turbo-ar`, converted on that Mac) is
treated like the CUDA worker that lists it; one that does not list it is refused or falls back as before.
The conftest FakeWorker is the native Mac (`ar_listed` adds the row, `installed` says whether it is downloaded)."""
import asyncio

from test_p68_turbo_ar import AR, PCM
from test_wyoming_listeners import body, db, net, store, store_for  # noqa: F401 - fixtures
from whisper_app.models import TURBO_AR, supports
from whisper_app.utterance import EngineRequest, WhisperEngine


async def post(h, wav, **form):
    with open(wav, "rb") as f:
        return await h.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")}, data=form)


def mac(fake_worker, listed=True, downloaded=True):
    fake_worker.ar_listed = listed
    if downloaded:
        fake_worker.installed.add(AR)


async def probe(h):
    await h.svc.pool.probe(h.svc.workers.default(), force=True)
    return h.svc.workers.default()


def engine(h):
    return WhisperEngine(h.svc.pool, h.svc.runtime_settings, h.svc.vocabulary, h.svc.tmp)


async def test_a_mac_that_lists_the_row_supports_it(make_harness, fake_worker):
    mac(fake_worker)
    h = await make_harness()
    assert supports(await probe(h), TURBO_AR) is True
    assert h.svc._turbo_ar_possible() is True


async def test_job_runs_on_the_mac(make_harness, fake_worker, wav):
    mac(fake_worker)
    h = await make_harness()
    await probe(h)
    r = await post(h, wav, language="auto", model="turbo-ar", prompt="my words")
    assert r.status_code == 201, r.text
    done = await h.wait_status(r.json()["id"])
    assert done["status"] == "done" and done["model"] == "turbo-ar" and done["language"] == "ar", done
    call = fake_worker.calls[0]
    assert call["model"] == AR and call["language"] == "ar" and not call["prompt"] and not call["words"]


async def test_a_listed_but_not_downloaded_model_is_the_existing_409(make_harness, fake_worker, wav):
    mac(fake_worker, downloaded=False)
    h = await make_harness()
    await probe(h)
    r = await post(h, wav, language="ar", model="turbo-ar")
    assert r.status_code == 409 and r.json()["code"] == "model_not_installed"


async def test_a_mac_without_the_row_is_422_with_the_new_text(make_harness, fake_worker, wav):
    h = await make_harness()
    await probe(h)
    r = await post(h, wav, language="ar", model="turbo-ar")
    assert r.status_code == 422 and r.json()["code"] == "model_unsupported"
    assert "doesn't offer it" in r.json()["error"] and "CUDA" not in r.json()["error"]


async def test_compare_runs_on_the_mac(make_harness, fake_worker, wav):
    mac(fake_worker)
    h = await make_harness()
    await probe(h)
    done = await h.wait_status((await post(h, wav, language="ar", model="large-v3")).json()["id"])
    assert (await h.client.post(f"/api/jobs/{done['id']}/variants", json={"model": "turbo-ar"})).status_code == 202
    for _ in range(100):
        v = [x for x in (await h.client.get(f"/api/jobs/{done['id']}/variants")).json()["variants"]
             if x["model"] == "turbo-ar"]
        if v and v[0]["status"] in ("done", "failed"):
            break
        await asyncio.sleep(0.05)
    assert v[0]["status"] == "done" and fake_worker.calls[-1]["model"] == AR


async def test_listener_falls_back_to_large_v3_until_downloaded_then_uses_it(make_harness, fake_worker):
    mac(fake_worker, downloaded=False)
    h = await make_harness()
    await probe(h)
    whisper = engine(h)
    assert await whisper.turbo_ar_state(None) == (False, "not_downloaded", True)
    r = await whisper.transcribe(EngineRequest(pcm=PCM, language="ar", model=TURBO_AR))
    assert r.model == "large-v3" and r.fallback_reason == "not_downloaded"
    fake_worker.installed.add(AR)
    h.svc.pool.forget_probe(h.svc.workers.default()["id"])
    assert await whisper.turbo_ar_state(None) == (True, None, True)
    r = await whisper.transcribe(EngineRequest(pcm=PCM, language="ar", model=TURBO_AR))
    assert r.model == TURBO_AR and not r.fallback_reason


async def test_a_mac_without_the_row_never_falls_back_silently(make_harness, fake_worker):
    h = await make_harness()
    await probe(h)
    assert (await engine(h).turbo_ar_state(None))[:2] == (False, "addon_missing")


async def test_preset_follows_what_the_default_worker_lists(make_harness, fake_worker):
    h = await make_harness()
    await probe(h)
    presets = (await h.client.get("/api/wyoming")).json()["presets"]
    assert next(p for p in presets if p["key"] == "assist_ar")["model"] == "large-v3"
    mac(fake_worker)
    await probe(h)
    presets = (await h.client.get("/api/wyoming")).json()["presets"]
    assert next(p for p in presets if p["key"] == "assist_ar")["model"] == TURBO_AR


async def test_the_convert_route_reaches_the_mac_worker(make_harness, fake_worker):
    mac(fake_worker, downloaded=False)
    h = await make_harness()
    wid = (await h.client.get("/api/workers")).json()["workers"][0]["id"]
    r = await h.client.post(f"/api/workers/{wid}/download/convert", json={"model_id": AR})
    assert r.status_code == 202, r.text
    assert fake_worker.converts == [AR]
    assert (await h.client.post(f"/api/workers/{wid}/download/convert", json={})).status_code == 422


async def test_an_unprobed_default_worker_keeps_the_previous_rule(make_harness, fake_worker):
    h = await make_harness()
    default = dict(h.svc.workers.default())
    for kind, want in (("native", False), ("openai_compatible", True)):
        h.svc.workers.default = lambda row={**default, "kind": kind, "models": None}: row    # no model list yet
        assert h.svc._turbo_ar_possible() is want


async def test_assist_ar_switches_when_the_mac_lists_the_row_and_not_before(make_harness, fake_worker):
    h = await make_harness()
    lst = h.svc.wyoming_listeners.create(body(name="Assist AR", language="ar", engine="whisper", model="large-v3",
                                              port=10312, enabled=False))
    await probe(h)                                                  # a Mac that does not list it: nothing moves
    await asyncio.sleep(0.05)
    assert h.svc.wyoming_listeners.row(lst["id"])["model"] == "large-v3"
    mac(fake_worker, downloaded=False)                              # updated: lists it, not yet downloaded
    await probe(h)
    for _ in range(50):
        if h.svc.wyoming_listeners.ar_switch() is not None:
            break
        await asyncio.sleep(0.02)
    assert h.svc.wyoming_listeners.row(lst["id"])["model"] == TURBO_AR
