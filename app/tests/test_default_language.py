"""Default language is auto (owner, 2026-10-21; decisions row 2)."""
import shutil

from mcp import Client

from whisper_app.config import Settings


def test_settings_default_is_auto(clean_env):
    assert Settings().default_language == "auto"


async def test_api_jobs_omitted_language_uses_setting(h, wav):
    assert (await h.client.get("/api/settings")).json()["default_language"] == "auto"
    job = await h.upload(wav)
    assert job["language_req"] == "auto"
    await h.wait_status(job["id"])
    assert h.worker.detect_calls and h.worker.calls[-1]["language"] == "ar"   # auto -> detect first, then fixed
    # the console default is a setting: changing it changes what an omitted language means for /api/jobs
    await h.client.put("/api/settings", json={"default_language": "ar"})
    assert (await h.upload(wav))["language_req"] == "ar"


async def test_openai_omitted_language_is_auto_even_if_console_default_is_ar(h, wav):
    await h.client.put("/api/settings", json={"default_language": "ar"})
    for prefix in ("/v1", "/openai/v1"):
        for data in ({}, {"language": ""}):
            with open(wav, "rb") as f:
                r = await h.client.post(f"{prefix}/audio/transcriptions",
                                        files={"file": ("a.wav", f, "audio/wav")}, data={"model": "whisper-1", **data})
            assert r.status_code == 200, r.text
            job = (await h.client.get("/api/jobs", params={"limit": 1})).json()["items"][0]
            assert job["language_req"] == "auto", (prefix, data)


async def test_mcp_transcribe_omitted_language_is_auto(h, host, wav):
    shutil.copyfile(wav, host / "Downloads" / "r.wav")
    async with Client(h.app.state.mcp) as c:
        r = await c.call_tool("transcribe", {"path": "~/Downloads/r.wav"})
    assert not r.is_error, r.content
    assert h.svc.store.public(r.structured_content["job_id"])["language_req"] == "auto"
