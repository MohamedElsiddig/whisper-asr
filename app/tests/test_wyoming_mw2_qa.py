"""QA (P10 MW2): Home Assistant utterances kept in History never move Throughput, while ordinary jobs still do.
The MW2 suite checks a Home Assistant job alone; this checks the mix, so a filter that dropped every job (or none)
would fail here."""
import os

from whisper_app.ids import ulid
from whisper_app.jobs import SOURCE_HOMEASSISTANT


def _finished(store, tmp_path, *, source: str, audio_sec: float, processing_sec: float) -> str:
    job_id = ulid()
    path = os.path.join(tmp_path, f"{job_id}.wav")
    with open(path, "wb") as f:
        f.write(b"RIFF")
    return store.create_finished(
        job_id=job_id, filename=f"qa {source}", source=source, size_bytes=4, audio_sec=audio_sec,
        language_req="en", language="en", language_source="chosen", text="qa", audio_path=path,
        audio_mime="audio/wav", model="turbo", worker_id=None, worker_label=None, transcribed_by="Whisper turbo",
        processing_sec=processing_sec, vocabulary=True)


async def test_throughput_counts_ordinary_jobs_but_not_home_assistant(h, wav, tmp_path):
    await h.wait_status((await h.upload(wav))["id"])               # an ordinary job through the queue
    before = (await h.client.get("/api/stats")).json()
    assert before["throughput"]["window_jobs"] == 1 and len(before["speed_series"]) == 1
    median_before = h.svc.store.median_speed()
    assert median_before is not None

    # a very fast Home Assistant utterance (speed 1000x) and a very slow one (0.01x): neither may move the numbers
    _finished(h.svc.store, tmp_path, source=SOURCE_HOMEASSISTANT, audio_sec=3.0, processing_sec=0.003)
    _finished(h.svc.store, tmp_path, source=SOURCE_HOMEASSISTANT, audio_sec=3.0, processing_sec=300)
    after = (await h.client.get("/api/stats")).json()
    assert after["throughput"]["window_jobs"] == 1 and len(after["speed_series"]) == 1
    assert after["throughput"]["median_speed_x"] == before["throughput"]["median_speed_x"]
    assert h.svc.store.median_speed() == median_before
    assert after["today"]["jobs"] == 3                                 # but they do count in today

    # an ordinary finished job with another source still counts
    _finished(h.svc.store, tmp_path, source="api", audio_sec=3.0, processing_sec=1.0)
    later = (await h.client.get("/api/stats")).json()
    assert later["throughput"]["window_jobs"] == 2 and len(later["speed_series"]) == 2
