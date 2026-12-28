"""Cohere Transcribe 2: the CUDA worker's 14-language ASR engine, run through the CrispASR CLI.

`crispasr` (a pinned static build, see `Dockerfile.api`) is a child process per request, not a library: it loads
the q8_0 GGUF, runs its own Silero VAD (`-vm <pinned file>`, never `auto`, so nothing is fetched per job), prints
a JSON document and exits, which hands the VRAM back to the card. The engine is shaped like faster-whisper's:
`transcribe()` returns `(segments, info)` and `server._infer` consumes it with no branch of its own.

The model's own segments are not capped (up to 174 s) and some carry no words, so `to_segments` rebuilds
segments from the words: a sentence end, a pause or 30 s closes one. The transcript text never goes into a log
or an error message.
"""
import json
import logging
import os
import re
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import NamedTuple

log = logging.getLogger("asr-api.cohere")

BIN = os.environ.get("CRISPASR_BIN", "/opt/crispasr/crispasr")
SAMPLE_RATE = 16_000
SENTENCE_END = (".", "!", "?", "…", "؟")
PAUSE_S = 1.0           # a gap this long between two words closes the segment
MAX_SEGMENT_S = 30.0    # a segment never grows past this


class Word(NamedTuple):
    """`server` reads `.word/.start/.end` for `timestamp_granularities[]=word`."""

    start: float
    end: float
    word: str


class Segment(NamedTuple):
    start: float
    end: float
    text: str
    avg_logprob: float = 0.0          # the CLI reports no logprobs
    no_speech_prob: float = 0.0
    words: tuple = ()


class Info(NamedTuple):
    duration: float
    language: str = "en"
    language_probability: float = 1.0     # the caller names the language: nothing is detected


def _segment(words: list[Word]) -> Segment:
    return Segment(start=words[0].start, end=words[-1].end,
                   text=" ".join(w.word for w in words), words=tuple(words))


def to_segments(doc: dict) -> list[Segment]:
    """CrispASR's `-ojf` document -> segments in time order. Pure: no I/O."""
    out: list[Segment] = []
    cur: list[Word] = []

    def flush():
        if cur:
            out.append(_segment(cur))
            cur.clear()

    for entry in doc.get("transcription") or []:
        words = [Word(w["t0"] / 100.0, w["t1"] / 100.0, w["text"].strip()) for w in entry.get("words") or []
                 if (w.get("text") or "").strip()]
        if not words:
            # shortcut: a word-less entry becomes one segment from its own offsets (no words, so no
            # sentence/pause split inside it), when a model version stops emitting words for long entries.
            flush()
            text = (entry.get("text") or "").strip()
            if text:
                off = entry.get("offsets") or {}
                out.append(Segment(start=off.get("from", 0) / 1000.0, end=off.get("to", 0) / 1000.0, text=text))
            continue
        for w in words:
            if cur and (w.start - cur[-1].end >= PAUSE_S or w.end - cur[0].start > MAX_SEGMENT_S):
                flush()
            cur.append(w)
            if w.word.endswith(SENTENCE_END):
                flush()
    flush()
    return out


def _decode(path):
    """16 kHz mono float32 PCM plus its duration, via faster-whisper's decoder so every container the app accepts
    (m4a, ogg, mp3, wav) works."""
    from faster_whisper.audio import decode_audio

    pcm = decode_audio(str(path), sampling_rate=SAMPLE_RATE)
    return pcm, len(pcm) / float(SAMPLE_RATE)


def _write_wav(path: str, pcm) -> None:
    """16 kHz mono int16 WAV (what the CLI reads) from `_decode`'s float32."""
    import numpy as np

    with wave.open(path, "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(SAMPLE_RATE)
        fh.writeframes((np.clip(pcm, -1.0, 1.0) * 32767).astype("<i2").tobytes())


class CohereEngine:
    """One GGUF + one VAD file. Holds nothing between calls: each `transcribe()` is its own process."""

    def __init__(self, gguf, vad):
        self.gguf, self.vad = str(gguf), str(vad)

    def transcribe(self, path, language=None, **ignored):
        """`(segments, info)`; `task`, `initial_prompt` etc. are ignored (`server` refuses what cannot run)."""
        language = (language or "").strip().lower()
        pcm, duration = _decode(path)
        if not len(pcm):
            return [], Info(duration=0.0, language=language or "en")
        with tempfile.TemporaryDirectory(prefix="cohere-") as tmp:
            wav, out = os.path.join(tmp, "in.wav"), os.path.join(tmp, "out")
            _write_wav(wav, pcm)
            cmd = [BIN, "-m", self.gguf, "-f", wav, "-l", language, "--vad", "-vm", self.vad,
                   "--cache-dir", tmp, "-ojf", "-of", out]
            # shortcut: a hung child holds the GPU lock up to the audio length (the app sends chunks, so it is
            # bounded); lower the timeout if hangs are seen.
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=max(300.0, duration))
            except subprocess.TimeoutExpired as exc:
                raise RuntimeError(f"crispasr timed out after {exc.timeout:.0f}s") from None
            if proc.returncode != 0:
                # stderr may echo segment text: keep only the last error/failed line, truncated.
                hint = next((ln.strip() for ln in reversed((proc.stderr or "").splitlines())
                             if re.search(r"error|failed", ln, re.I)), "")
                raise RuntimeError(f"crispasr exited {proc.returncode}: {hint[:200]}")
            doc = json.loads(Path(out + ".json").read_text(encoding="utf-8"))
        segments = to_segments(doc)
        log.info("cohere: %.1fs audio, %d segments", duration, len(segments))
        return segments, Info(duration=round(duration, 3), language=language)
