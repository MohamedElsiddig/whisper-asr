"""Stage MT review nits, folded in with MW3: one test per nit. Fake companion, fake listeners, no network."""
import asyncio

import httpx
import pytest

from test_voice_models import SPEAK_EN, fake_model, models
from whisper_app import tts_api, voice_models as vm
from whisper_app.tts_paradee import ParadeeEngine
from whisper_app.utterance import EngineError
from whisper_app.voice_models import VoiceError


async def _wait_done(dl):
    for _ in range(250):
        if dl.state["status"] == "done":
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"download never finished: {dl.state}")


# (b) a force-remove whose rmtree fails puts the stopped listeners back and answers 500 write_failed
async def test_force_remove_that_cannot_delete_restores_the_listeners(tmp_path, monkeypatch):
    monkeypatch.setitem(vm.REGISTRY, "paradee-8m-v1.2", fake_model())
    vms, _p = models(tmp_path, listeners=[SPEAK_EN])
    await vms.download("paradee-8m-v1.2")
    await _wait_done(vms.downloader)

    def refuse(_m):
        raise PermissionError("read-only")
    monkeypatch.setattr(vms.downloader, "delete", refuse)
    with pytest.raises(VoiceError) as e:
        await vms.delete("paradee-8m-v1.2", force=True)
    assert (e.value.status, e.value.code) == (500, "write_failed")
    assert vms.listeners.rows()[0]["enabled"] is True
    assert vms.manager.applied == ["l1", "l1"]                            # stopped, then started again
    assert (tmp_path / "paradee-8m-v1.2").exists()


# (c) a 200 from the companion's /load that is not its JSON answer is an engine error, not a crash
@pytest.mark.parametrize("body", [b"<html>ok</html>", b"[1, 2]"])
async def test_paradee_load_with_a_non_json_200_is_an_engine_error(body):
    eng = ParadeeEngine("http://tts-paradee:8080",
                        transport=httpx.MockTransport(lambda req: httpx.Response(200, content=body)))
    eng.load_spec = lambda: {"dir": "/tts-models/paradee-8m-v1.2"}
    with pytest.raises(EngineError) as e:
        await eng.load()
    assert e.value.code == "error"
    await eng.aclose()


# (c) /v1/audio/speech pcm: any failure before the first audio block closes the part generator
async def test_pcm_stream_closes_the_generator_on_an_unexpected_error(monkeypatch):
    class Gen:
        closed = False

        def __aiter__(self):
            return self

        async def __anext__(self):
            raise RuntimeError("boom")

        async def aclose(self):
            Gen.closed = True

    monkeypatch.setattr(tts_api, "_pcm_parts", lambda engine, parts, voice: Gen())

    class Engine:
        max_part_chars = 350

    class Model:
        id = "paradee-8m-v1.2"

    with pytest.raises(RuntimeError):
        await tts_api._pcm_stream(Engine(), Model(), "Hello there.", "af_heart")
    assert Gen.closed is True


# (d) a new download never starts while the previous task is still in its post-download /load
async def test_no_new_download_while_the_previous_load_still_runs(tmp_path, monkeypatch):
    monkeypatch.setitem(vm.REGISTRY, "paradee-8m-v1.2", fake_model())
    vms, p = models(tmp_path)
    gate = asyncio.Event()

    async def slow_load():
        await gate.wait()
    p.load = slow_load
    await vms.download("paradee-8m-v1.2")
    await _wait_done(vms.downloader)
    try:
        assert (await vms.delete("paradee-8m-v1.2"))["removed"] is True       # allowed during the /load (QA-MT-2)
        with pytest.raises(VoiceError) as e:
            await vms.download("paradee-8m-v1.2")
        assert (e.value.status, e.value.code) == (409, "busy")
        gate.set()
        await asyncio.wait_for(vms.downloader._task, 5)
        assert (await vms.download("paradee-8m-v1.2"))[0] == 202                # the load ended: downloads again
        await _wait_done(vms.downloader)
    finally:
        gate.set()
        await vms.aclose()
