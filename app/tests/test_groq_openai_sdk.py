"""Real `openai` SDK against the app (as Hermes Agent / Groq clients call it), on both base paths."""
import asyncio
import socket

import openai
import pytest
import uvicorn

from whisper_app.main import create_app


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
async def live(settings, fake_worker):
    app = create_app(settings, worker=fake_worker)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
    yield f"http://127.0.0.1:{port}", app
    server.should_exit = True
    await task


@pytest.mark.parametrize("base", ["/v1", "/openai/v1"])
@pytest.mark.parametrize("model", ["whisper-large-v3-turbo", "whisper-1", "distil-whisper-large-v3-en", "anything"])
async def test_openai_sdk_text_and_json(live, wav, base, model):
    url, _ = live
    client = openai.AsyncOpenAI(base_url=url + base, api_key="x")
    with open(wav, "rb") as f:
        text = await client.audio.transcriptions.create(model=model, file=f, response_format="text", language="en")
    assert text == "مرحبا access to GoDaddy"
    with open(wav, "rb") as f:
        tr = await client.audio.transcriptions.create(model=model, file=f)
    assert tr.text == "مرحبا access to GoDaddy"
    await client.close()


async def test_openai_sdk_verbose_json_groq_shape(live, wav):
    url, _ = live
    client = openai.AsyncOpenAI(base_url=url + "/openai/v1", api_key="gsk_anything")
    with open(wav, "rb") as f:
        v = await client.audio.transcriptions.create(model="whisper-large-v3", file=f, response_format="verbose_json",
                                                     language="fr", temperature=0.2, prompt="names",
                                                     timestamp_granularities=["segment", "word"])
    d = v.model_dump()
    assert d["task"] == "transcribe" and d["duration"] == 3.0 and d["text"] == "مرحبا access to GoDaddy"
    seg = d["segments"][0]
    assert set(seg) >= {"id", "seek", "start", "end", "text", "tokens", "temperature", "avg_logprob",
                        "compression_ratio", "no_speech_prob"}
    assert seg["tokens"] == [] and seg["id"] == 0
    await client.close()


async def test_models_listed_on_both_paths(live):
    url, _ = live
    for base in ("/v1", "/openai/v1"):
        client = openai.AsyncOpenAI(base_url=url + base, api_key="x")
        ids = [m.id async for m in client.models.list()]
        assert ids == ["large-v3-turbo", "large-v3", "parakeet-tdt-0.6b-v2", "cohere-transcribe-2",
                       "large-v3-turbo-ar"]   # P11 + explicit /v1 picks
        await client.close()


async def test_api_key_enforced_when_set(settings, fake_worker, wav):
    settings.api_key = "s3cret-key"
    app = create_app(settings, worker=fake_worker)
    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.02)
    try:
        bad = openai.AsyncOpenAI(base_url=f"http://127.0.0.1:{port}/openai/v1", api_key="wrong", max_retries=0)
        with open(wav, "rb") as f, pytest.raises(openai.AuthenticationError):
            await bad.audio.transcriptions.create(model="whisper-large-v3-turbo", file=f)
        good = openai.AsyncOpenAI(base_url=f"http://127.0.0.1:{port}/openai/v1", api_key="s3cret-key")
        with open(wav, "rb") as f:
            assert (await good.audio.transcriptions.create(model="m", file=f, response_format="text"))
    finally:
        server.should_exit = True
        await task
