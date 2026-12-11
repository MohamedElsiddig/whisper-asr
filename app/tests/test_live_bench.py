"""Opt-in live benchmark against a real worker (never in the default suite):

  RUN_WORKER_BENCH=1 BENCH_WORKER_URL=http://host.docker.internal:9012 BENCH_WORKER_TOKEN=... \
  BENCH_AUDIO="/Users/<you>/Downloads/Whisper-QA/recording.m4a" pytest -s tests/test_live_bench.py

Use a separate worker process (its own port and token), not the one serving the app. It measures the round trip
of POST /api/live/sessions/{id}/audio (app + worker) for 4 s and 6 s windows, and runs the overlap de-dup on real
speech (the first BENCH_SEC seconds of BENCH_AUDIO in 4 s steps + 2 s overlap) against one single-pass
transcription of the same audio. Only numbers are printed, never transcript text.
"""
import os
import statistics
import subprocess
import time
from collections import Counter
from difflib import SequenceMatcher

import httpx
import numpy as np
import pytest

from conftest import Lifespan
from test_live import ClientView, windows
from whisper_app.fillers import normalise
from whisper_app.main import create_app
from whisper_app.models import WORKER_IDS
from whisper_app.worker_client import WorkerClient

pytestmark = pytest.mark.skipif(os.environ.get("RUN_WORKER_BENCH") != "1", reason="opt-in: RUN_WORKER_BENCH=1")
SR = 16000
BENCH_SEC = float(os.environ.get("BENCH_SEC", "90"))
REPEATS = int(os.environ.get("BENCH_REPEATS", "10"))
MODEL = os.environ.get("BENCH_MODEL", "turbo")            # turbo | large-v3 | cohere


def decode(path: str, seconds: float) -> np.ndarray:
    out = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-t", str(seconds), "-i", path, "-ac", "1", "-ar",
                          str(SR), "-f", "f32le", "pipe:1"], check=True, capture_output=True).stdout
    return np.frombuffer(out, dtype="<f4")


def words(text: str) -> list[str]:
    return normalise(text).split()


def repeated_ngrams(ws: list[str], n: int = 4, within: int = 12) -> int:
    """n-grams that occur again within `within` words: what a missed overlap de-dup produces."""
    seen, hits = {}, 0
    for i in range(len(ws) - n + 1):
        g = tuple(ws[i:i + n])
        if g in seen and i - seen[g] <= within:
            hits += 1
        seen[g] = i
    return hits


@pytest.fixture
async def bench(settings):
    url, token = os.environ["BENCH_WORKER_URL"], os.environ["BENCH_WORKER_TOKEN"]
    app = create_app(settings.model_copy(update={"worker_url": url, "worker_token": token}))
    life = await Lifespan(app).__aenter__()
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:9000",
                               timeout=120)
    yield app, client, url, token
    await client.aclose()
    await life.__aexit__(None, None, None)


async def post(client, sid, t0, a):
    t = time.perf_counter()
    r = await client.post(f"/api/live/sessions/{sid}/audio?channel=L&t0={t0:.3f}", content=a.tobytes())
    return r, (time.perf_counter() - t) * 1000


async def test_bench_latency_and_nr1_dedup(bench):
    app, client, url, token = bench
    audio = decode(os.environ["BENCH_AUDIO"], BENCH_SEC)
    assert len(audio) > 30 * SR, "need at least 30 s of audio"
    r = await client.post("/api/live/sessions", json={"channels": 1, "language": "auto", "prompt": "", "model": MODEL})
    assert r.status_code == 201, r.text
    sid = r.json()["session_id"]
    print(f"\nmodel {MODEL}")

    # warm-up: model load + language detection (fixed after ~10 s of speech)
    for t0 in (0, 4, 8):
        r, ms = await post(client, sid, t0, audio[t0 * SR:(t0 + 6) * SR])
        assert r.status_code == 200, r.text
        print(f"\nwarm-up window @{t0}s: {ms:.0f} ms, language={r.json()['language']}")

    results = {}
    for length in (4, 6):
        lat = []
        for k in range(REPEATS):
            t0 = 12 + k * length                                   # fresh speech each time
            r, ms = await post(client, sid, t0, audio[int(t0 * SR):int((t0 + length) * SR)])
            assert r.status_code == 200, r.text
            lat.append(ms)
        lat.sort()
        results[length] = lat
        print(f"window {length} s: median {statistics.median(lat):.0f} ms, p90 {lat[int(0.9 * (len(lat) - 1))]:.0f} ms, "
              f"min {lat[0]:.0f}, max {lat[-1]:.0f} (n={len(lat)})")
    await client.delete(f"/api/live/sessions/{sid}")

    # de-dup on real speech: live windows vs one single pass of the same span
    r = await client.post("/api/live/sessions", json={"channels": 1, "language": "auto", "prompt": "", "model": MODEL})
    sid = r.json()["session_id"]
    view, wins = ClientView(), windows(BENCH_SEC)
    for t0, length in wins:
        r, _ = await post(client, sid, t0, audio[int(t0 * SR):int((t0 + length) * SR)])
        assert r.status_code == 200, r.text
        view.apply(r.json()["segments"])
        lang = r.json()["language"]
    await client.delete(f"/api/live/sessions/{sid}")
    span_end = wins[-1][0] + wins[-1][1]
    path = os.path.join(app.state.services.tmp, "bench-single.f32")
    audio[:int(span_end * SR)].tofile(path)
    wc = WorkerClient(url, token)
    try:
        single = await wc.transcribe(path, lang or None, "", span_end, model=WORKER_IDS[MODEL])
    finally:
        await wc.aclose()
        os.remove(path)
    ref = words(" ".join(s["text"] for s in single["segments"]))
    lines = sorted(view.finals + list(view.tentative.values()), key=lambda s: s["start"])
    live = words(" ".join(s["text"] for s in lines))
    ratio = SequenceMatcher(None, live, ref, autojunk=False).ratio()
    rep_live, rep_ref = repeated_ngrams(live), repeated_ngrams(ref)
    common = sum((Counter(live) & Counter(ref)).values())
    def seams(segs):
        """Line boundaries where a line starts with 1+ of the previous line's last words (a missed overlap)."""
        n = 0
        for a, b in zip(segs, segs[1:]):
            wa, wb = words(a["text"]), words(b["text"])
            n += any(wa[-k:] == wb[:k] for k in range(1, min(4, len(wa), len(wb)) + 1))
        return n
    print(f"boundary repeats: live {seams(lines)} of {len(lines) - 1} seams, single pass "
          f"{seams(single['segments'])} of {len(single['segments']) - 1}")
    print(f"NR1 first {span_end:.0f} s, language {lang}: {len(wins)} windows, live {len(live)} words in "
          f"{len(lines)} lines, single pass {len(ref)} words; word-sequence similarity {ratio:.2f}; "
          f"word recall {common / max(1, len(ref)):.2f}; repeated 4-grams live {rep_live} vs single pass {rep_ref}")
    assert rep_live <= rep_ref + 2, "overlap de-dup left repeated phrases"
    assert 0.6 <= len(live) / max(1, len(ref)) <= 1.4
