async def _post(h, wav, **data):
    with open(wav, "rb") as f:
        return await h.client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")},
                                   data={"model": "whisper-1", **data})


async def test_models(h):
    assert (await h.client.get("/v1/models")).json() == {
        "object": "list", "data": [{"id": "large-v3-turbo", "object": "model", "owned_by": "local"},
                                   {"id": "large-v3", "object": "model", "owned_by": "local"},
                                   {"id": "parakeet-tdt-0.6b-v2", "object": "model", "owned_by": "local"},   # P11
                                   {"id": "cohere-transcribe-2", "object": "model", "owned_by": "local"},
                                   {"id": "large-v3-turbo-ar", "object": "model", "owned_by": "local"}]}


async def test_formats(h, wav):
    assert (await _post(h, wav)).json() == {"text": "مرحبا access to GoDaddy"}
    r = await _post(h, wav, response_format="text")
    assert r.text == "مرحبا access to GoDaddy" and r.headers["content-type"].startswith("text/plain")
    assert (await _post(h, wav, response_format="srt")).text.startswith("1\n00:00:00,000 --> ")
    assert (await _post(h, wav, response_format="vtt")).text.startswith("WEBVTT")
    v = (await _post(h, wav, response_format="verbose_json", language="en")).json()
    assert v["task"] == "transcribe" and v["language"] == "en" and v["duration"] == 3.0
    assert {k: v["segments"][1][k] for k in ("id", "start", "end", "text")} == {
        "id": 1, "start": 1.5, "end": 2.9, "text": "access to GoDaddy"}
    jobs = (await h.client.get("/api/jobs")).json()["items"]
    assert {j["source"] for j in jobs} == {"api"}


async def test_errors(h, wav):
    r = await _post(h, wav, response_format="docx")
    assert r.status_code == 400 and r.json()["error"]["param"] == "response_format"
    assert (await _post(h, wav, language="fr")).status_code == 200  # other languages -> auto, never 400
    with open(wav, "rb") as f:
        r = await h.client.post("/v1/audio/transcriptions", files={"file": ("a.wav", f, "audio/wav")})
    assert r.status_code == 200                                     # model is optional (one local model)
    r = await h.client.post("/v1/audio/transcriptions", data={"model": "x"})
    assert r.status_code in (400, 422) and "error" in r.json() and "message" in r.json()["error"]
    h.worker.online = False
    r = await _post(h, wav)
    assert r.status_code == 503 and r.json()["error"]["code"] == "worker_offline"
    h.worker.online = True
    h.worker.fail = "worker 500: kaput"
    r = await _post(h, wav)
    assert r.status_code == 500 and "kaput" in r.json()["error"]["message"]
