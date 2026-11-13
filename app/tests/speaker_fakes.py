"""A deterministic stand-in for the diarization engine (P4 S1): turns come from a script, the centroid of a
cluster is a fixed one-hot voice, so recognition and enrolment are testable without a model."""
import numpy as np

from whisper_app.speakers import Diarization, Embedding, Turn

DIM = 4
VOICE = {"A": 0, "B": 1, "C": 2, "D": 3}


def voice(name: str) -> np.ndarray:
    return np.eye(DIM, dtype=np.float32)[VOICE[name]]


class FakeEngine:
    """`script` = {lane: [(start, end, cluster), ...]}. With one lane every call returns it; with several (a call
    diarized on both sides) the calls cycle through `others`, `you`, `mono` in that order."""
    name = "fake-diarizer"

    def __init__(self, script: dict, model: str = "fake-embed-v1"):
        self.script, self.model = script, model
        self.calls: list[dict] = []
        self.fail: Exception | None = None
        self.sample_voice = "A"             # embed(): which fixed voice a sample sounds like
        self.sample_speech = None           # embed(): speech seconds to report (default: the clip length)
        self.on_call = None                # runs inside diarize (a worker thread): e.g. block, or forget voices

    def diarize(self, pcm, *, num=None, min_speakers=None, max_speakers=None):
        self.calls.append({"samples": len(pcm), "num": num, "min": min_speakers, "max": max_speakers})
        if self.on_call:
            self.on_call()
        if self.fail:
            raise self.fail
        order = [ln for ln in ("others", "you", "mono") if ln in self.script]
        lane = order[(len(self.calls) - 1) % len(order)]
        turns = [Turn(a, b, k) for a, b, k in self.script[lane]]
        return Diarization(turns, {k: voice(k) for k in {t.key for t in turns}}, self.model, DIM)

    def embed(self, pcm):
        if self.on_call:
            self.on_call()
        if self.fail:
            raise self.fail
        sec = len(pcm) / 16000 if self.sample_speech is None else self.sample_speech
        return Embedding(voice(self.sample_voice), self.model, DIM, sec)
