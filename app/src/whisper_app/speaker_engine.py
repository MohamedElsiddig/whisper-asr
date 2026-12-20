"""The real speaker engine (P4, docs/plans/P4-SPIKE-RESULTS.md): sherpa-onnx offline diarization = pyannote segmentation-3.0 +
one ONNX voice embedder (TitaNet-S by default) + agglomerative clustering. Models are baked into the image
(app/Dockerfile, /models/speakers); nothing is downloaded at runtime.

The work runs in a child process (`python -m whisper_app.speaker_engine`): sherpa's process() holds the GIL for ~100 s
at a time, which froze the whole app (health check, Wyoming). The child exits after the job, so its memory goes back to
the VM, and `abort()` kills it on shutdown.

Long recordings run in windows of <= WINDOW_SEC; each window's clusters are matched to the running speakers by cosine
of their centroids, so "Speaker 1" stays the same person across windows. Clusters under FOLD_SHARE of the talk are
folded into the nearest cluster (the spike saw 20-50 labels for 3-5 real people, nearly all fragments)."""
import gc
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading

import numpy as np

from .audio import SAMPLE_RATE
from .speakers import Diarization, Embedding, Turn

log = logging.getLogger(__name__)

MODELS_DIR = os.environ.get("SPEAKER_MODELS_DIR", "/models/speakers")
SEGMENTATION = "segmentation.onnx"
# embedder -> (file, clustering threshold). The best threshold is embedder-specific (spike: wespeaker falls off a cliff
# above 0.6, TitaNet-S is best at 0.6). Switching = build with --build-arg SPEAKER_EMBEDDER=wespeaker-r34.
EMBEDDERS = {"titanet-s": ("titanet-s.onnx", 0.6), "wespeaker-r34": ("wespeaker-r34.onnx", 0.5)}
WINDOW_SEC = 10 * 60          # a window's embeddings are the peak memory (~55 MB per audio minute)
MIN_TAIL_SEC = 10             # a shorter last piece is merged into the window before it
FOLD_SHARE = 0.05             # clusters under this share of the talk are folded into the nearest one
SAME_VOICE = 0.6              # centroid cosine at or above which two windows' clusters are the same person
CENTROID_SEC = 30             # the longest turns of a cluster, up to this much audio, make its centroid


def available(embedder: str) -> bool:
    return embedder in EMBEDDERS and all(os.path.isfile(os.path.join(MODELS_DIR, f))
                                         for f in (SEGMENTATION, EMBEDDERS[embedder][0]))


def _unit(v: np.ndarray) -> np.ndarray:
    n = float(np.linalg.norm(v))
    return v / n if n else v


class _Pipeline:
    """The heavy part; lives only inside the child process."""

    def __init__(self, embedder: str, threads: int):
        import sherpa_onnx as so
        self.so, self.threads = so, threads
        self.model, (emb_file, self.threshold) = embedder, EMBEDDERS[embedder]
        self._emb_path = os.path.join(MODELS_DIR, emb_file)
        self._extractor = so.SpeakerEmbeddingExtractor(
            so.SpeakerEmbeddingExtractorConfig(model=self._emb_path, num_threads=threads))
        self.dim = self._extractor.dim

    def _diarizer(self, num: int | None):
        so = self.so
        cfg = so.OfflineSpeakerDiarizationConfig(
            segmentation=so.OfflineSpeakerSegmentationModelConfig(
                pyannote=so.OfflineSpeakerSegmentationPyannoteModelConfig(model=os.path.join(MODELS_DIR, SEGMENTATION)),
                num_threads=self.threads),
            embedding=so.SpeakerEmbeddingExtractorConfig(model=self._emb_path, num_threads=self.threads),
            clustering=so.FastClusteringConfig(num_clusters=num or -1, threshold=self.threshold),
            min_duration_on=0.3, min_duration_off=0.5)
        return so.OfflineSpeakerDiarization(cfg)

    def _embed(self, x: np.ndarray) -> np.ndarray:
        s = self._extractor.create_stream()
        s.accept_waveform(SAMPLE_RATE, x)
        s.input_finished()
        return _unit(np.asarray(self._extractor.compute(s), dtype=np.float32))

    def _centroid(self, win: np.ndarray, spans: list[tuple[float, float]]) -> np.ndarray | None:
        """One voice vector from the cluster's longest turns (not the whole cluster: bounded work)."""
        parts, got = [], 0.0
        for a, b in sorted(spans, key=lambda t: t[0] - t[1]):
            if got >= CENTROID_SEC:
                break
            piece = win[int(a * SAMPLE_RATE):int(b * SAMPLE_RATE)]
            if len(piece):
                parts.append(piece)
                got += b - a
        return self._embed(np.concatenate(parts)) if parts else None

    def embed(self, pcm) -> Embedding:
        """One voice vector for a clip of ONE speaker (same model and normalisation as the diarize centroids);
        `speech_sec` = what the segmentation model found as speech, and only that audio is embedded."""
        win = np.array(pcm, dtype=np.float32)
        spans = [(r.start, r.end) for r in self._diarizer(1).process(win).sort_by_start_time()] if len(win) >= SAMPLE_RATE else []
        vec = self._centroid(win, spans) if spans else None
        return Embedding(vec if vec is not None else np.zeros(self.dim, np.float32), self.model, self.dim,
                         min(sum(b - a for a, b in spans), len(win) / SAMPLE_RATE))

    def run(self, pcm, window_sec: int, num: int | None, cap: int | None) -> Diarization:
        n, step = len(pcm), window_sec * SAMPLE_RATE
        starts = list(range(0, n, step))
        if len(starts) > 1 and n - starts[-1] < MIN_TAIL_SEC * SAMPLE_RATE:
            starts.pop()                                                  # the tail rides with the window before it
        known: list[tuple[np.ndarray, float]] = []      # global speaker -> (centroid, talk seconds)
        turns: list[Turn] = []
        for w, lo in enumerate(starts):
            hi = starts[w + 1] if w + 1 < len(starts) else n
            win = np.array(pcm[lo:hi], dtype=np.float32)                  # only this window is copied
            if len(win) < SAMPLE_RATE:                                    # under a second of audio: no speech to find
                continue
            res = self._diarizer(num).process(win).sort_by_start_time()
            spans: dict[int, list[tuple[float, float]]] = {}
            for r in res:
                spans.setdefault(r.speaker, []).append((r.start, r.end))
            mapped: dict[int, int] = {}
            used: set[int] = set()                         # two clusters of one window are two people
            for k, sp in spans.items():
                c = self._centroid(win, sp)
                if c is None:
                    continue
                talk = sum(b - a for a, b in sp)
                sims = {i: float(c @ g) for i, (g, _) in enumerate(known) if i not in used}
                i = max(sims, key=sims.get) if sims else -1
                if i >= 0 and sims[i] >= SAME_VOICE:
                    g, t = known[i]
                    known[i] = (_unit(g * t + c * talk), t + talk)
                else:
                    known.append((c, talk))
                    i = len(known) - 1
                used.add(i)
                mapped[k] = i
            off = lo / SAMPLE_RATE
            turns += [Turn(r.start + off, r.end + off, str(mapped[r.speaker])) for r in res if r.speaker in mapped]
            del win, res
            gc.collect()                                                  # give the window's memory back before the next
        return self._tidy(turns, known, cap)

    def _tidy(self, turns: list[Turn], known, cap: int | None) -> Diarization:
        """Merge clusters of one voice (same embedder threshold, never speaking at once), then fold small ones (and any beyond `cap`) into the nearest."""
        talk = {i: 0.0 for i in range(len(known))}
        for t in turns:
            talk[int(t.key)] += t.end - t.start
        total = sum(talk.values()) or 1.0
        alive = sorted((i for i in talk if talk[i] > 0), key=lambda i: -talk[i])
        cen = {i: known[i][0] for i in alive}
        into = {i: i for i in alive}
        def fold(small: int, tgt: int) -> None:
            nonlocal into
            alive.remove(small)
            cen[tgt] = _unit(cen[tgt] * talk[tgt] + cen[small] * talk[small])
            talk[tgt] += talk[small]
            into = {k: (tgt if v == small else v) for k, v in into.items()}

        def overlap(i: int, j: int) -> float:
            """Seconds both clusters speak at once (turns are in time order)."""
            a, b = ([(t.start, t.end) for t in turns if into[int(t.key)] == c] for c in (i, j))
            out, x, y = 0.0, 0, 0
            while x < len(a) and y < len(b):
                out += max(0.0, min(a[x][1], b[y][1]) - max(a[x][0], b[y][0]))
                x, y = (x + 1, y) if a[x][1] < b[y][1] else (x, y + 1)
            return out

        while not cap and len(alive) > 1:          # one voice split over time (`used` kept the halves apart)
            pairs = [(float(cen[i] @ cen[j]), i, j) for i in alive for j in alive if i < j]
            pairs = [p for p in pairs if p[0] >= self.threshold and overlap(p[1], p[2]) <= 0.02 * min(talk[p[1]], talk[p[2]])]
            if not pairs:
                break
            _, i, j = max(pairs)
            fold(*((i, j) if talk[i] < talk[j] else (j, i)))
        while len(alive) > 1:
            small = min(alive, key=talk.get)
            if not (talk[small] < FOLD_SHARE * total or (cap and len(alive) > cap)):
                break
            fold(small, max((j for j in alive if j != small), key=lambda j: float(cen[small] @ cen[j])))
        out = [Turn(t.start, t.end, f"c{into[int(t.key)]}") for t in turns]
        return Diarization(out, {f"c{i}": cen[i] for i in alive}, self.model, self.dim)


class SherpaEngine:
    """The service's engine: each `diarize` is one short-lived child process (see the module docstring)."""

    def __init__(self, embedder: str = "titanet-s", threads: int = 2):
        self.embedder, self.threads, self.name = embedder, threads, f"sherpa-onnx+{embedder}"
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._stopped = False

    def diarize(self, pcm, *, num=None, min_speakers=None, max_speakers=None):
        # shortcut: min_speakers is not enforced (sherpa can't split a cluster); use `num` to force a count.
        if len(pcm) == 0:
            return Diarization([], {}, self.embedder, 0)
        d = self._run(pcm, {"op": "diarize", "window": WINDOW_SEC, "num": num, "cap": num or max_speakers})
        return Diarization([Turn(a, b, k) for a, b, k in d["turns"]],
                           {k: np.asarray(v, dtype=np.float32) for k, v in d["centroids"].items()}, d["model"], d["dim"])

    def embed(self, pcm) -> Embedding:
        """A voice sample of one speaker -> its vector (S4 enrolment); in the child like `diarize`."""
        if len(pcm) == 0:
            return Embedding(np.zeros(0, np.float32), self.embedder, 0, 0.0)
        d = self._run(pcm, {"op": "embed"})
        return Embedding(np.asarray(d["vec"], dtype=np.float32), d["model"], d["dim"], d["speech_sec"])

    def _run(self, pcm, job: dict) -> dict:
        # `pcm` must be the whole memmap: the child reads `filename` from offset 0, so a slice would be read wrongly.
        path, scratch = getattr(pcm, "filename", None), None
        path = str(path) if path is not None else None
        if path is None:                                   # not a memmap (tests): hand the child a file
            with tempfile.NamedTemporaryFile(suffix=".f32", delete=False) as f:
                np.asarray(pcm, dtype="<f4").tofile(f)
            path = scratch = f.name
        job = {**job, "path": path, "embedder": self.embedder, "threads": self.threads}
        try:
            with self._lock:
                if self._stopped:
                    raise RuntimeError("speaker engine stopped")
                proc = self._proc = subprocess.Popen([sys.executable, "-m", "whisper_app.speaker_engine", json.dumps(job)],
                                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            out, err = proc.communicate()
            if proc.returncode != 0:
                raise RuntimeError(f"speaker child exited {proc.returncode}: {err[-300:]}")
        finally:
            self._proc = None
            if scratch:
                os.remove(scratch)
        return json.loads(out)

    def abort(self) -> None:
        """Shutdown: kill a running child (its thread then raises; the step is requeued on the next start)."""
        with self._lock:
            self._stopped = True
            if self._proc is not None:
                self._proc.kill()


def _child(job: dict) -> None:
    os.nice(10)                                    # background work: never compete with the app or the other containers
    result = os.dup(1)
    os.dup2(2, 1)                                  # anything a C++ library prints on fd 1 goes to stderr, not the result
    pcm = np.memmap(job["path"], dtype="<f4", mode="r")
    pipe = _Pipeline(job["embedder"], job["threads"])
    if job["op"] == "embed":
        e = pipe.embed(pcm)
        res = {"vec": e.vec.tolist(), "model": e.model, "dim": e.dim, "speech_sec": e.speech_sec}
    else:
        d = pipe.run(pcm, job["window"], job["num"], job["cap"])
        res = {"turns": [[t.start, t.end, t.key] for t in d.turns], "model": d.model, "dim": d.dim,
               "centroids": {k: v.tolist() for k, v in d.centroids.items()}}
    with os.fdopen(result, "w") as out:
        json.dump(res, out)


def load_engine() -> SherpaEngine | None:
    """The engine when its models are in the image, else None (the API then answers 409 `no_engine`)."""
    embedder = os.environ.get("SPEAKER_EMBEDDER", "titanet-s")
    if not available(embedder):
        log.info("speaker engine off: no %s models in %s", embedder, MODELS_DIR)
        return None
    return SherpaEngine(embedder, threads=int(os.environ.get("SPEAKER_THREADS", "2")))


if __name__ == "__main__":
    _child(json.loads(sys.argv[1]))
