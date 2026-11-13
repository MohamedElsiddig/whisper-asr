"""P4 real engine: sherpa-onnx + the baked models on a 1-minute synthetic two-voice fixture (espeak-ng, 2 voices alternating, 10 turns). Skipped in an image built with SKIP_SPEAKER_MODELS=1."""
import asyncio
import os
import subprocess
import time

import numpy as np
import pytest

from whisper_app import speaker_engine as se
from whisper_app.speakers import Diarization, Turn

FX = os.path.join(os.path.dirname(__file__), "fixtures", "two_voices.opus")
needs_models = pytest.mark.skipif(not se.available(os.environ.get("SPEAKER_EMBEDDER", "titanet-s")),
                                  reason="speaker models not in this image")


@pytest.fixture(scope="module")
def pcm(tmp_path_factory):
    p = tmp_path_factory.mktemp("pcm") / "two.f32"
    subprocess.run(["ffmpeg", "-v", "error", "-i", FX, "-f", "f32le", "-ac", "1", "-ar", "16000", str(p)], check=True)
    return np.memmap(p, dtype="<f4", mode="r")


@pytest.fixture(scope="module")
def engine():
    return se.load_engine()


@needs_models
def test_two_voices_found(engine, pcm):
    d = engine.diarize(pcm)
    assert len(d.centroids) == 2 and d.model == "titanet-s" and d.dim == len(next(iter(d.centroids.values())))
    assert all(abs(np.linalg.norm(c) - 1) < 1e-4 for c in d.centroids.values())
    assert d.turns and all(t.end > t.start and t.key in d.centroids for t in d.turns)


@needs_models
def test_num_hint_forces_one(engine, pcm):
    assert len(engine.diarize(pcm, num=1).centroids) == 1


@needs_models
def test_windows_keep_identities(engine, pcm, monkeypatch):
    monkeypatch.setattr(se, "WINDOW_SEC", 25)           # the 60 s fixture becomes 3 windows
    d = engine.diarize(pcm)
    assert len(d.centroids) == 2 and d.turns[-1].end > 50


def test_tidy_folds_small_and_caps():
    e = se._Pipeline.__new__(se._Pipeline)
    e.model, e.dim, e.threshold = "m", 2, 0.6
    known = [(np.array([1, 0], "f4"), 0), (np.array([0, 1], "f4"), 0), (np.array([0.9, 0.1], "f4"), 0)]
    turns = [Turn(0, 50, "0"), Turn(50, 100, "1"), Turn(100, 102, "2")]      # "2" is 2% of the talk: folds into "0"
    d = e._tidy(turns, known, None)
    assert sorted(d.centroids) == ["c0", "c1"] and d.turns[2].key == "c0"
    assert list(e._tidy(turns, known, 1).centroids) == ["c0"]               # a cap of 1 folds the rest
    assert isinstance(d, Diarization)


def test_no_models_no_engine(monkeypatch):
    monkeypatch.setattr(se, "MODELS_DIR", "/nonexistent")
    assert se.load_engine() is None


@needs_models
async def test_event_loop_stays_free_while_diarizing(engine, pcm):
    """The reason for the child process: sherpa holds the GIL, so in-process work froze /api/health for ~100 s."""
    gaps, stop = [], asyncio.Event()

    async def tick():
        last = time.monotonic()
        while not stop.is_set():
            await asyncio.sleep(0.05)
            now = time.monotonic()
            gaps.append(now - last)
            last = now

    t = asyncio.create_task(tick())
    d = await asyncio.to_thread(engine.diarize, pcm)
    stop.set()
    await t
    assert len(d.centroids) == 2 and len(gaps) > 10 and max(gaps) < 0.5


@needs_models
def test_empty_and_tiny_audio(engine):
    assert engine.diarize(np.zeros(0, dtype="<f4")).turns == []
    assert engine.diarize(np.zeros(8000, dtype="<f4")).turns == []        # 0.5 s: no speech to find


def test_abort_refuses_new_work_and_kills_a_running_child():
    e = se.SherpaEngine("titanet-s")
    e._proc = subprocess.Popen(["sleep", "30"])
    e.abort()
    assert e._proc.wait(timeout=5) != 0
    with pytest.raises(RuntimeError):
        e.diarize(np.zeros(32000, dtype="<f4"))


class _Res(list):
    def sort_by_start_time(self):
        return self


class _Seg:
    def __init__(self, start, end, speaker):
        self.start, self.end, self.speaker = start, end, speaker


def _stub(windows, centroids):
    """A pipeline whose windows come from a script: windows[i] = [(start, end, cluster)], centroids[i][cluster]."""
    p = se._Pipeline.__new__(se._Pipeline)
    p.model, p.dim, p.threshold, seen = "m", 2, 0.6, []

    def process(win):
        seen.append(len(win))
        return _Res(_Seg(*x) for x in windows[len(seen) - 1])

    def centroid(win, spans):
        cluster = next(c for a, _, c in windows[len(seen) - 1] if a == spans[0][0])
        return centroids[len(seen) - 1][cluster]

    p._diarizer = lambda num: type("D", (), {"process": staticmethod(process)})()
    p._centroid = centroid
    return p, seen


def test_two_clusters_of_one_window_never_share_a_speaker():
    w = [(0, 40, 0), (40, 80, 1)]
    a, b = np.array([1, 0, 0], "f4"), np.array([0, 1, 0], "f4")
    near_a = [np.array([.64, 0, .77], "f4"), np.array([.64, 0, -.77], "f4")]       # each 0.64 to A, -0.18 to each other
    p, _ = _stub([w, w], [{0: a, 1: b}, {0: near_a[0], 1: near_a[1]}])
    d = p.run(np.zeros(2 * 80 * 16000, "f4"), 80, None, None)
    assert len({t.key for t in d.turns if t.start >= 80}) == 2     # window 2's two clusters kept apart


def test_one_voice_split_in_a_window_is_merged_at_the_end():
    p, _ = _stub([[(0, 40, 0), (40, 80, 1)]], [{0: np.array([1, 0], "f4"), 1: np.array([.95, .31], "f4")}])
    assert len(p.run(np.zeros(80 * 16000, "f4"), 900, None, None).centroids) == 1


def test_two_voices_speaking_at_once_are_not_merged():
    same = {0: np.array([1, 0], "f4"), 1: np.array([.95, .31], "f4")}           # alike, but they overlap for 40 s
    p, _ = _stub([[(0, 60, 0), (20, 80, 1)]], [same])
    assert len(p.run(np.zeros(80 * 16000, "f4"), 900, None, None).centroids) == 2


def test_short_tail_joins_the_previous_window_and_empty_centroid_is_skipped():
    p, seen = _stub([[], []], [{}, {}])
    p.run(np.zeros(22 * 16000, "f4"), 10, None, None)
    assert seen == [10 * 16000, 12 * 16000]                                  # 2 s tail merged, not a third window
    q = se._Pipeline.__new__(se._Pipeline)
    assert q._centroid(np.zeros(16000, "f4"), [(5.0, 5.0), (9.0, 8.0)]) is None


@needs_models
def test_embed_matches_the_diarize_centroids(engine, pcm):
    """A sample of one voice (the first 5 s turn) lands near that voice's centroid, in the same model space."""
    d = engine.diarize(pcm)
    e = engine.embed(np.array(pcm[: 5 * 16000]))   # a copy: a memmap slice would be read whole
    assert e.model == d.model and e.dim == d.dim and abs(np.linalg.norm(e.vec) - 1) < 1e-4
    assert 2 < e.speech_sec <= 5
    assert max(float(e.vec @ c) for c in d.centroids.values()) > 0.6
    silent = engine.embed(np.zeros(32000, dtype="<f4"))
    assert silent.speech_sec == 0 and not silent.vec.any()
    assert engine.embed(np.zeros(0, dtype="<f4")).speech_sec == 0
