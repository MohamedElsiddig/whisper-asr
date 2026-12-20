"""Parakeet TDT 0.6B v2: the CUDA worker's English-only ASR engine (P11 S1a).

onnx-asr on ONNX Runtime, not faster-whisper. L1 (`docs/plans/LAPTOP-GUIDE.md` §L1, decision 4 = cuda) measured
fp32 on the CUDA EP at 26 ms p50 for a 5 s clip and 134x realtime on a 900 s meeting chunk, while int8 on
the CPU EP misses our 15x bar (9.8x) and is barely faster than the CPU on short clips. Two findings from
that measurement shape this file:

* **VAD is mandatory, never optional.** Without Silero in front of it, onnx-asr's transducer silently
  returns an *empty* transcript on most inputs of ~4 s and longer — no exception, no warning, in int8 and
  in fp32 alike. Every call here runs VAD, so "fast but empty" cannot come out of this engine.
* **Segments come from the VAD.** Each speech segment becomes one transcript segment with its own
  start/end (the plan's ~15 s cap keeps them about as long as Whisper's), which is the shape our format
  stores. A transducer has no logprobs, so `avg_logprob`/`no_speech_prob` are 0 — exactly what
  `openai_api.py` already fills them with.

The engine is deliberately shaped like faster-whisper's `WhisperModel`: `transcribe()` returns
`(segments, info)` with `.start/.end/.text` on each segment and `.duration/.language/.language_probability`
on the info, so `server._infer` consumes it with no branch of its own. The heavy imports stay inside the
methods: `/health`, `/models` and the dashboard must keep working in an image where onnx-asr cannot load.
"""
import logging
import time
from typing import NamedTuple

log = logging.getLogger("asr-api.parakeet")

# The onnx-asr registry name (`onnx_asr.resolver.model_repos` maps it to the HF repo this worker caches);
# `models.py` owns the repo id, the file set and the presence check.
NAME = "nemo-parakeet-tdt-0.6b-v2"
VAD_NAME = "silero"

# onnx-asr selects a file set by `quantization` only: "int8", or None for the fp32 files (there is no
# "fp32" quantization name — the fp32 encoder is `encoder-model.onnx`, not `encoder-model.fp32.onnx`).
# `models.parakeet_quantization()` picks the same set for the download: an engine whose files are missing
# is a 404, so the two must agree (test_parakeet checks it).
QUANTIZATION = {"cpu": "int8", "cuda": None}
PROVIDERS = {
    "cpu": ["CPUExecutionProvider"],
    # The CUDA EP falls back to the CPU for ops it cannot run (measured: 22% of node executions on the
    # 900 s clip), so the CPU provider stays second in the list instead of being absent.
    "cuda": ["CUDAExecutionProvider", "CPUExecutionProvider"],
}
SAMPLE_RATE = 16_000

# Silero's own **100 ms** silence split is kept on purpose: merging harder is what produced the silent
# empty decodes measured while building this stage (a 500 ms split turned a 5 s clip into one 3.7 s segment
# and onnx-asr returned 0 characters for it, batch size 1 or not). The 15 s cap is the plan's §4.3 rule —
# one VAD segment, one transcript segment, about Whisper's length.
#
# `batch_size=1` is **not** a tuning knob: onnx-asr decodes up to 8 VAD segments in one padded batch, and
# that loses text on this model (measured 2026-10-29 on the same clips: 10 s → 48 chars batched vs 69 chars
# one at a time, 5 s → 9 vs 37). One segment per decode costs ~0.2 s on int8/CPU here and is milliseconds on
# the CUDA EP, and a dropped sentence is never an acceptable price for it.
VAD_OPTIONS = {"batch_size": 1, "max_speech_duration_s": 15}
# A VAD segment that still decodes to nothing is the TDT duration-loop failure L1 documented, not silence:
# retry it in halves down to about a second before giving up (see `_retry`).
EMPTY_RETRY_DEPTH = 3
MIN_RETRY_S = 1.0


class Segment(NamedTuple):
    """One transcript segment in faster-whisper's shape (`_infer`, `_run` and `_srt` read these)."""

    start: float
    end: float
    text: str
    # A transducer has no logprobs. The fields exist (defaulting to 0) so no caller has to branch on the
    # engine; `verbose_json` reports them as the zeros `openai_api.py` already uses for its own rows.
    avg_logprob: float = 0.0
    no_speech_prob: float = 0.0


class Info(NamedTuple):
    """faster-whisper's `TranscriptionInfo` reduced to what this worker publishes."""

    duration: float
    language: str = "en"
    language_probability: float = 1.0     # not measured: the model is English-only by construction


def audio_seconds(path) -> float | None:
    """The clip's length without decoding it, or None when the container cannot say.

    Used for the VRAM plan only (a long Parakeet run needs more of the card than a command does), so a
    cheap container field is right here — `transcribe()` measures the real decoded length anyway.
    """
    try:
        import av
        with av.open(str(path), metadata_errors="ignore") as container:
            if container.duration is None:
                return None
            return float(container.duration) / 1_000_000       # av.time_base is 1/1000000 s
    except Exception:  # noqa: BLE001 - an unreadable header is "unknown", not a failed request
        log.warning("could not read the duration of %s", path, exc_info=True)
        return None


def _decode(path):
    """16 kHz mono float32 PCM plus its duration.

    faster-whisper's own decoder is reused on purpose: both engines then see identical samples, and every
    container the app accepts (m4a, ogg, mp3, wav) works — onnx-asr's own reader takes **WAV only**, so
    handing it a path would 500 on the owner's Telegram voice notes.
    """
    from faster_whisper.audio import decode_audio

    pcm = decode_audio(str(path), sampling_rate=SAMPLE_RATE)
    return pcm, len(pcm) / float(SAMPLE_RATE)


class ParakeetEngine:
    """The loaded engine for one path/provider. `load()` fetches the sessions, `unload()` drops them."""

    def __init__(self, path, provider="cuda", vad_path=None):
        self.path = str(path)
        self.provider = provider if provider in PROVIDERS else "cuda"
        # The Silero folder (2 MB) from the same cache; `None` only when it is not on disk — `models.
        # present()` reports that as "not installed", so a load never downloads at request time.
        self.vad_path = str(vad_path) if vad_path else None
        self._model = None
        self._vad = None

    # ---------------------------------------------------------------- lifecycle
    def load(self) -> "ParakeetEngine":
        """Load the VAD (CPU EP) and then the ASR model, and return self. Raises like onnx-asr does."""
        import onnx_asr

        t0 = time.perf_counter()
        if self._vad is None:
            self._vad = onnx_asr.load_vad(VAD_NAME, path=self.vad_path,
                                          providers=["CPUExecutionProvider"])
        self._model = onnx_asr.load_model(
            NAME,
            path=self.path,
            quantization=QUANTIZATION[self.provider],
            providers=list(PROVIDERS[self.provider]),
        )
        log.info("loaded parakeet %s (%s, %s) from %s in %.1fs", NAME, self.provider,
                 self.quantization, self.path, time.perf_counter() - t0)
        return self

    def unload(self) -> None:
        """Drop both ONNX sessions: ORT releases the CUDA arena when the last reference is gone."""
        self._model = None
        self._vad = None

    @property
    def loaded(self) -> bool:
        return self._model is not None and self._vad is not None

    @property
    def quantization(self) -> str:
        return QUANTIZATION[self.provider] or "fp32"

    # ---------------------------------------------------------------- inference
    def transcribe(self, path, language=None, task="transcribe", initial_prompt=None, **ignored):
        """`(segments, info)` in faster-whisper's shape; VAD and segment timestamps always on.

        `language`, `task` and `initial_prompt` are accepted and ignored: this engine is English-only and
        takes no prompt (PARAKEET-PLAN §4.2/§4.5). `server.py` has already refused anything but English
        with `400 language_unsupported` / `400 task_unsupported` — this method must not be the guard.
        """
        if not self.loaded:
            raise RuntimeError("the Parakeet engine is not loaded")
        pcm, duration = _decode(path)
        if not len(pcm):
            return [], Info(duration=0.0)

        t0 = time.perf_counter()
        adapter = self._model.with_vad(self._vad, **VAD_OPTIONS).with_timestamps()
        segments = []
        recovered = dropped = 0
        for res in adapter.recognize(pcm, sample_rate=SAMPLE_RATE):
            text = (res.text or "").strip()
            if text:
                segments.append(Segment(start=round(float(res.start), 3), end=round(float(res.end), 3),
                                        text=text))
                continue
            # An empty decode is either silence the VAD let through or the TDT failure: ask the halves.
            halves = self._retry(pcm, float(res.start), float(res.end))
            if halves:
                recovered += 1
                segments.extend(halves)
            else:
                dropped += 1
        if recovered or dropped:
            log.info("parakeet: %d empty VAD segment(s) retried (%d recovered, %d silent)",
                     recovered + dropped, recovered, dropped)
        elapsed = time.perf_counter() - t0
        log.info("parakeet %s: %.1fs audio, %d segments in %.1fs (%.1fx)", self.provider, duration,
                 len(segments), elapsed, (duration / elapsed) if elapsed > 0 else 0)
        return segments, Info(duration=round(duration, 3))

    def _retry(self, pcm, start: float, end: float, depth: int = EMPTY_RETRY_DEPTH) -> list[Segment]:
        """Split a segment that decoded to nothing and decode each half on its own.

        onnx-asr's TDT decoder returns an empty text for a window whose duration steps over the utterance,
        with no exception and no warning (L1). Halving the window is the only reliable way to get those
        words back, and the recursion stops at `MIN_RETRY_S` so it always terminates. Empty halves are not
        an error: a VAD segment that is only noise stays empty and is dropped by the caller.
        """
        first, last = int(start * SAMPLE_RATE), int(end * SAMPLE_RATE)
        if depth <= 0 or last - first < MIN_RETRY_S * SAMPLE_RATE:
            return []
        middle = (first + last) // 2
        found: list[Segment] = []
        for lo, hi in ((first, middle), (middle, last)):
            text = self._plain_text(pcm[lo:hi])
            if text:
                found.append(Segment(start=round(lo / SAMPLE_RATE, 3), end=round(hi / SAMPLE_RATE, 3),
                                     text=text))
            else:
                found.extend(self._retry(pcm, lo / SAMPLE_RATE, hi / SAMPLE_RATE, depth - 1))
        return found

    def _plain_text(self, pcm) -> str:
        """The text of one PCM window with no VAD — used only to recover a segment that decoded empty."""
        try:
            result = self._model.with_timestamps().recognize(pcm, sample_rate=SAMPLE_RATE)
        except Exception:  # noqa: BLE001 - a retry must never turn a transcript into a 500
            log.warning("parakeet: retrying a %d-sample window failed", len(pcm), exc_info=True)
            return ""
        return (getattr(result, "text", "") or "").strip()

    # ---------------------------------------------------------------- diagnostics
    @staticmethod
    def probe(provider: str | None = None) -> dict:
        """Whether this image can run the engine at all: versions and execution providers.

        No weights and no session — called once at startup, so a wheel that cannot import shows up in the
        log instead of as a 500 on the first English request.
        """
        provider = provider if provider in PROVIDERS else "cuda"
        try:
            import onnx_asr
            import onnxruntime
        except Exception as exc:  # noqa: BLE001 - report it, never take the worker down
            return {"installed": False, "provider": provider,
                    "error": f"{type(exc).__name__}: {exc}"[:300]}
        available = list(onnxruntime.get_available_providers())
        return {
            "installed": True,
            "provider": provider,
            "quantization": QUANTIZATION[provider] or "fp32",
            "onnx_asr": getattr(onnx_asr, "__version__", None),
            "onnxruntime": getattr(onnxruntime, "__version__", None),
            "providers": available,
            # `get_available_providers()` lists what the wheel was built with, not what loads: the real
            # answer is a session, so this is a hint for the log, never a health signal.
            "cuda_built": "CUDAExecutionProvider" in available,
        }
