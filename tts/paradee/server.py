"""Paradee companion (P10 stage MT): English text-to-speech over HTTP for the Whisper ASR app.

Runs beside the app on the compose network only (no published port). The app downloads and checks the model into
the shared `tts-models` volume (read-only here), then calls `/load`; this service re-checks every file's sha256
before loading it, never downloads anything, and keeps one Paradee instance in memory.

    GET  /health      {loaded, loading, model_id, revision, threads, warm_ms, voices, models, supertonic:{...}}
                      (the top-level fields are Paradee's, as before; `supertonic` has the same fields for Arabic)
    POST /load        {dir, files:[{name, sha256}], model?} -> {loaded, warm_ms, reused} · 409 hash_mismatch ·
                      422 bad_files/bad_dir/unknown_model. The same files already loaded -> no reload
                      (`reused: true`); a load in progress -> waits for it, then the same rule.
    POST /unload      {model?} -> {loaded: false, was_loaded}   (no body = Paradee)
    POST /synthesize  {text, voice?, speed?, model?} -> audio/L16;rate=24000 (s16le mono), X-Gen-Ms, X-Parts
                      409 not_loaded · 422 unknown_voice / empty_text / text_too_long / bad_speed / unknown_model
                      · 503 busy (no synthesis slot within QUEUE_WAIT_SEC; a request whose client left gives up
                      at once)

`model` is "paradee" (English, the default, so old requests keep working) or "supertonic" (Supertonic 3, Arabic,
CPU, voice F1). Each model has its own pinned file set, state and semaphore (Paradee 2 slots, Supertonic 1).

At start it loads each model by itself when the app's verified marker (`.verified`) is in its model folder.
Synthesis runs in a thread (Paradee at most 2 at a time, Supertonic 1); a waiting request gives up after QUEUE_WAIT_SEC or when its
client disconnects. Never logs the text (uvicorn's access line is method, path and
status; errors are logged by exception type) and never echoes a request body in an error.
"""
import asyncio
import hashlib
import json
import logging
import os
import re
import threading
import time
from contextlib import asynccontextmanager
from typing import Optional

import numpy as np
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel

log = logging.getLogger("paradee")
if not log.handlers:                         # its own handler: uvicorn's logging setup leaves the root quiet
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)

MODEL_ID = "paradee-8m-v1.2"
REVISION = "ed2934d4df8a4fd891e29584c5e1104649409765"
# The pinned files (the app pins the same): a /load naming anything else is refused.
PINNED = {"onnx/paradee_int8.onnx": "a6989796692ac173597e15d405c971989202d5c73cfad65f22e90bd7b6c97da1",
          "config.json": "002535cf8dd08a434cdddb13372da8a7b4844152bdf9b5b4e7342e12ec30bcfb"}
MARKER = ".verified"
VOICES = ("af_heart", "am_puck", "bm_fable", "bf_isabella")
RATE = 24000

# Supertonic 3 (Arabic, CPU): Supertone/supertonic-3, the revision supertonic==1.3.1 itself pins. 18 files, 401 MB.
SUPERTONIC_ID = "supertonic-3"
SUPERTONIC_REVISION = "724fb5abbf5502583fb520898d45929e62f02c0b"
SUPERTONIC_PINNED = {
    "LICENSE": "0d944a9110fed9a9602d60e0423a272903e7bd21ab060490774efc77c2275e9f",
    "config.json": "4099082b107a9d4029849ac76b89eca65e03732660969c2babe5bf308c7357f2",
    "onnx/duration_predictor.onnx": "c3eb91414d5ff8a7a239b7fe9e34e7e2bf8a8140d8375ffb14718b1c639325db",
    "onnx/text_encoder.onnx": "c7befd5ea8c3119769e8a6c1486c4edc6a3bc8365c67621c881bbb774b9902ff",
    "onnx/tts.json": "42078d3aef1cd43ab43021f3c54f47d2d75ceb4e75f627f118890128b06a0d09",
    "onnx/unicode_indexer.json": "9bf7346e43883a81f8645c81224f786d43c5b57f3641f6e7671a7d6c493cb24f",
    "onnx/vector_estimator.onnx": "883ac868ea0275ef0e991524dc64f16b3c0376efd7c320af6b53f5b780d7c61c",
    "onnx/vocoder.onnx": "085de76dd8e8d5836d6ca66826601f615939218f90e519f70ee8a36ed2a4c4ba",
    "voice_styles/F1.json": "bbdec6ee00231c2c742ad05483df5334cab3b52fda3ba38e6a07059c4563dbc2",
    "voice_styles/F2.json": "7c722c6a72707b1a77f035d67f0d1351ba187738e06f7683e8c72b1df3477fc6",
    "voice_styles/F3.json": "12f6ef2573baa2defa1128069cb59f203e3ab67c92af77b42df8a0e3a2f7c6ab",
    "voice_styles/F4.json": "c2fa764c1225a76dfc3e2c73e8aa4f70d9ee48793860eb34c295fff01c2e032b",
    "voice_styles/F5.json": "45966e73316415626cf41a7d1c6f3b4c70dbc1ba2bee5c1978ef0ce33244fc8d",
    "voice_styles/M1.json": "e35604687f5d23694b8e91593a93eec0e4eca6c0b02bb8ed69139ab2ea6b0a5b",
    "voice_styles/M2.json": "b76cbf62bac707c710cf0ae5aba5e31eea1a6339a9734bfae33ab98499534a50",
    "voice_styles/M3.json": "ea1ac35ccb91b0d7ecad533a2fbd0eec10c91513d8951e3b25fbba99954e159b",
    "voice_styles/M4.json": "ca8eefad4fcd989c9379032ff3e50738adc547eeb5e221b82593a6d7b3bac303",
    "voice_styles/M5.json": "dd22b92740314321f8ae11c5e87f8dd60d060f15dd3a632b5adf77f471f77af2"}
SUPERTONIC_VOICES = ("F1",)      # female only (owner decision, 31 Oct); the other styles stay on disk, unused
SUPERTONIC_STEPS = 8
SUPERTONIC_SPEED = 1.05          # the SDK default; a request may override it within 0.7-2.0
SUPERTONIC_LANG = "ar"
SUPERTONIC_SEED = 424242         # every part is synthesised from RandomState(SEED): same text, same audio
SUPERTONIC_PAUSE_SEC = 0.2       # silence between the parts of one request
SUPERTONIC_MAX_PART = 280        # a longer part is cut at whitespace: the model truncates ~28 s and fails past ~1000 chars
# sha256 of inspect.getsource(supertonic.core.Supertonic.sample_noisy_latent) in supertonic==1.3.1. The Seeded engine
# below overrides that method to use its own RandomState; a different SDK source means a changed RNG use, so load fails.
SUPERTONIC_NOISE_SRC_SHA256 = "46cca1603d7c0f6ab4863835cdb1fa8bfd1b1733fdf83aaf8a0b6e79e8ac3338"
MODELS = ("paradee", "supertonic")
MAX_TEXT = 2000                  # the app sends parts of <= 350 characters
MAX_CONCURRENT = 2
QUEUE_WAIT_SEC = 20.0            # the longest wait for a synthesis slot (then 503 busy)
QUEUE_POLL_SEC = 0.5             # how often a waiting request checks that its client is still there
SENTENCE = re.compile(r"(?<=[.!?…؟۔])\s+|\n+")     # how a request is split into parts (X-Parts)


try:                                             # no usage data leaves the container, whatever starts a session
    import onnxruntime as _ort
    _ort.disable_telemetry_events()
except ImportError:                              # pragma: no cover
    pass


def _threads() -> int:
    try:
        return max(1, min(16, int(os.environ.get("PARADEE_THREADS", "4"))))
    except ValueError:
        return 4


def _supertonic_threads() -> int:
    try:
        return max(1, min(8, int(os.environ.get("SUPERTONIC_THREADS", "2"))))
    except ValueError:
        return 2


def _root() -> str:
    return os.path.realpath(os.environ.get("PARADEE_MODELS_ROOT", "/tts-models"))


def _factory():
    """The Paradee class (tests swap this for a fake)."""
    from paradee import Paradee
    return Paradee


def session_options(threads: int):
    """Our own ONNX Runtime options for Supertonic: `threads` intra-op, 1 inter-op, spinning off (a spinning worker
    burns a whole core while idle between the model's steps, which starves Paradee on the shared CPU quota)."""
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.intra_op_num_threads = threads
    so.inter_op_num_threads = 1
    so.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    so.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    so.add_session_config_entry("session.intra_op.allow_spinning", "0")
    so.add_session_config_entry("session.inter_op.allow_spinning", "0")
    return so


def _supertonic_factory():
    """build(directory, session_options) -> (engine, style) for the real Supertonic 3 (tests swap this for a fake).

    The four InferenceSessions are made here and handed to `supertonic.core.Supertonic` directly. The SDK's `TTS`
    class is never used: it can download weights. The engine's noise comes from `engine.rng` (set per call), not
    from numpy's global generator."""
    def build(directory, so):
        import onnxruntime as ort
        from supertonic.core import Supertonic, get_latent_mask
        import hashlib as _h
        import inspect
        src = inspect.getsource(Supertonic.sample_noisy_latent)
        if _h.sha256(src.encode()).hexdigest() != SUPERTONIC_NOISE_SRC_SHA256:
            raise RuntimeError("supertonic sample_noisy_latent changed: re-check the seeded override")
        from supertonic.loader import load_configs, load_text_processor, load_voice_style_from_json_file

        class Seeded(Supertonic):
            rng = None

            def sample_noisy_latent(self, duration):
                bsz = len(duration)
                wav_len_max = duration.max() * self.sample_rate
                wav_lengths = (duration * self.sample_rate).astype(np.int64)
                chunk_size = self.base_chunk_size * self.chunk_compress_factor
                latent_len = ((wav_len_max + chunk_size - 1) / chunk_size).astype(np.int32)
                latent_dim = self.ldim * self.chunk_compress_factor
                noisy = self.rng.randn(bsz, latent_dim, latent_len).astype(np.float32)
                mask = get_latent_mask(wav_lengths, self.base_chunk_size, self.chunk_compress_factor)
                return noisy * mask, mask

        def session(name):
            return ort.InferenceSession(os.path.join(directory, "onnx", name + ".onnx"), sess_options=so,
                                        providers=["CPUExecutionProvider"])
        engine = Seeded(load_configs(directory), load_text_processor(directory), session("duration_predictor"),
                        session("text_encoder"), session("vector_estimator"), session("vocoder"))
        style = load_voice_style_from_json_file(os.path.join(directory, "voice_styles", "F1.json"))
        return engine, style
    return build


def resample(x, src: int, dst: int = RATE):
    """float32 mono `x` from `src` Hz to `dst` Hz with numpy only: FFT, keep (or zero-pad) the spectrum up to the
    new Nyquist, inverse FFT. Output length is round(n * dst / src)."""
    x = np.asarray(x, dtype=np.float32).reshape(-1)
    if src == dst or x.size == 0:
        return x
    n, m = x.size, round(x.size * dst / src)
    spec = np.fft.rfft(x.astype(np.float64))
    out = np.zeros(m // 2 + 1, dtype=np.complex128)
    k = min(out.size, spec.size)
    out[:k] = spec[:k]
    if m % 2 == 0 and m // 2 < spec.size:
        out[m // 2] = out[m // 2].real                  # the new Nyquist bin must be real
    return (np.fft.irfft(out, n=m) * (m / n)).astype(np.float32)


def split_long(parts: list[str], limit: int = SUPERTONIC_MAX_PART) -> list[str]:
    """Cut any part longer than `limit` at whitespace (a word longer than `limit` is cut hard); order kept."""
    out = []
    for part in parts:
        while len(part) > limit:
            cut = part.rfind(" ", 0, limit + 1)
            cut = cut if cut > 0 else limit
            out.append(part[:cut].strip())
            part = part[cut:].strip()
        if part:
            out.append(part)
    return [p for p in out if p]


class SupertonicVoice:
    """A loaded Supertonic engine with voice F1: text in, 24 kHz float32 audio out."""

    def __init__(self, engine, style):
        self.engine, self.style = engine, style
        self._lock = threading.Lock()            # engine.rng is shared: never two syntheses at once, even if a
                                                 # cancelled handler released the semaphore while its thread runs

    def clean(self, text: str) -> tuple[str, int]:
        """(text without the characters the text processor rejects, how many were dropped). Counts only: the text
        itself is never logged."""
        _ok, bad = self.engine.text_processor.validate_text(text)
        if not bad:
            return text, 0
        drop = set(bad)
        return "".join(c for c in text if c not in drop), sum(1 for c in text if c in drop)

    def synth(self, parts: list[str], speed: float):
        """Each part from a fresh RandomState(SUPERTONIC_SEED), 0.2 s of silence between parts, resampled to 24 kHz."""
        with self._lock:
            return self._synth(split_long(parts), speed)

    def _synth(self, parts: list[str], speed: float):
        sr = int(self.engine.sample_rate)
        pause = np.zeros(int(SUPERTONIC_PAUSE_SEC * RATE), dtype=np.float32)
        pieces = []
        for part in parts:
            self.engine.rng = np.random.RandomState(SUPERTONIC_SEED)
            wav, _dur = self.engine([part], self.style, SUPERTONIC_STEPS, speed, SUPERTONIC_LANG)
            if pieces:
                pieces.append(pause)
            pieces.append(resample(np.asarray(wav, dtype=np.float32).reshape(-1), sr))
        return np.concatenate(pieces) if pieces else pause[:0]


class State:
    def __init__(self, slots: int = MAX_CONCURRENT):
        self.model = None
        self.loading = False
        self.warm_ms: int | None = None
        self.loaded_key: tuple | None = None   # (folder, files) the model in memory was loaded from
        self.lock = asyncio.Lock()          # one load/unload at a time
        self.sem = asyncio.Semaphore(slots)


STATE = State()                              # Paradee
ST_STATE = State(1)                          # Supertonic: one synthesis at a time


class LoadError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


def _state(model: str) -> State:
    return ST_STATE if model == "supertonic" else STATE


def _pinned(model: str) -> dict[str, str]:
    return SUPERTONIC_PINNED if model == "supertonic" else PINNED


def _model_id(model: str) -> str:
    return SUPERTONIC_ID if model == "supertonic" else MODEL_ID


def _revision(model: str) -> str:
    return SUPERTONIC_REVISION if model == "supertonic" else REVISION


def _check_model(model: str) -> None:
    if model not in MODELS:
        raise LoadError(422, "unknown_model")


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def check_files(directory: str, files: list[dict], model: str = "paradee") -> dict[str, str]:
    """{name: absolute path} after checking the folder is under the models root, the names are exactly the pinned
    set of `model`, every path stays inside the folder and every sha256 matches (LoadError otherwise)."""
    root = _root()
    d = os.path.realpath(directory or "")
    if not (d == root or d.startswith(root + os.sep)) or not os.path.isdir(d):
        raise LoadError(422, "bad_dir")
    given = {}
    for f in files or []:
        if not isinstance(f, dict) or not isinstance(f.get("name"), str) or not isinstance(f.get("sha256"), str):
            raise LoadError(422, "bad_files")
        given[f["name"]] = f["sha256"].lower()
    if given != _pinned(model):
        raise LoadError(422, "bad_files")
    paths = {}
    for name, sha in given.items():
        p = os.path.realpath(os.path.join(d, name))
        if not p.startswith(d + os.sep) or not os.path.isfile(p):
            raise LoadError(409, "hash_mismatch")
        if _sha256(p) != sha:
            raise LoadError(409, "hash_mismatch")
        paths[name] = p
    return paths


def _load_sync(paths: dict[str, str]):
    """Load once and warm both G2P pipelines (American + British), so the first request does not pay for spaCy."""
    t0 = time.monotonic()
    model = _factory()(model_path=paths["onnx/paradee_int8.onnx"], config_path=paths["config.json"],
                       threads=_threads())
    for voice in ("af_heart", "bf_isabella"):
        model.phonemize("Ready.", voice)
    return model, round((time.monotonic() - t0) * 1000)


def _load_supertonic_sync(paths: dict[str, str]):
    """Build the four sessions (our options) and warm them with one short Arabic sentence."""
    t0 = time.monotonic()
    directory = os.path.dirname(os.path.dirname(paths["onnx/tts.json"]))
    engine, style = _supertonic_factory()(directory, session_options(_supertonic_threads()))
    voice = SupertonicVoice(engine, style)
    voice.synth(["مرحبا."], SUPERTONIC_SPEED)
    return voice, round((time.monotonic() - t0) * 1000)


def _load_key(directory: str, files: list[dict]) -> tuple | None:
    try:
        return (os.path.realpath(directory or ""),
                tuple(sorted((f["name"], f["sha256"].lower()) for f in files or [])))
    except (TypeError, KeyError, AttributeError):
        return None                                  # malformed: check_files refuses it


async def load(directory: str, files: list[dict], model: str = "paradee") -> dict:
    """Load the pinned files. The same files already in memory are not loaded again (the app's post-download
    /load and the autoload, or two app requests, often ask twice); a second caller waits on the lock for a load in
    progress and then gets that rule."""
    _check_model(model)
    st = _state(model)
    key = _load_key(directory, files)
    async with st.lock:
        if key is not None and st.model is not None and st.loaded_key == key:
            return {"loaded": True, "warm_ms": st.warm_ms, "reused": True}
        st.loading = True
        try:
            paths = await asyncio.to_thread(check_files, directory, files, model)
            build = _load_supertonic_sync if model == "supertonic" else _load_sync
            loaded, warm_ms = await asyncio.to_thread(build, paths)
        finally:
            st.loading = False
        st.model, st.warm_ms, st.loaded_key = loaded, warm_ms, key
        log.info("%s loaded warm_ms=%d threads=%d", model, warm_ms,
                 _supertonic_threads() if model == "supertonic" else _threads())
        return {"loaded": True, "warm_ms": warm_ms, "reused": False}


def _marker_files(model: str = "paradee") -> list[dict] | None:
    path = os.path.join(_root(), _model_id(model), MARKER)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("revision") != _revision(model) or not isinstance(data.get("files"), list):
        return None
    return [{"name": f.get("name"), "sha256": f.get("sha256")} for f in data["files"] if isinstance(f, dict)]


async def autoload() -> None:
    for model in MODELS:
        files = _marker_files(model)
        if files is None:
            log.info("%s: no verified model yet (waiting for the app's /load)", model)
            continue
        try:
            await load(os.path.join(_root(), _model_id(model)), files, model)
        except LoadError as e:
            log.warning("%s: autoload refused (%s)", model, e.code)
        except Exception as e:                       # noqa: BLE001 - logged by type
            log.error("%s: autoload failed (%s)", model, type(e).__name__)


@asynccontextmanager
async def lifespan(_app):
    task = asyncio.create_task(autoload())
    yield
    task.cancel()


app = FastAPI(title="paradee companion", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


def _err(status: int, code: str) -> JSONResponse:
    return JSONResponse({"error": code}, status_code=status)


@app.exception_handler(RequestValidationError)
async def _invalid(_request: Request, _exc: RequestValidationError):
    return _err(422, "bad_request")             # never FastAPI's default body, which echoes the input


class LoadBody(BaseModel):
    dir: str
    files: list[dict]
    model: str = "paradee"


class UnloadBody(BaseModel):
    model: str = "paradee"


class SynthBody(BaseModel):
    text: str
    voice: Optional[str] = None                  # default: the model's first voice
    speed: Optional[float] = None                # default: 1.0 (Paradee), 1.05 (Supertonic)
    model: str = "paradee"


@app.get("/health")
async def health():
    st = ST_STATE
    return {"loaded": STATE.model is not None, "loading": STATE.loading, "model_id": MODEL_ID,
            "revision": REVISION, "threads": _threads(), "warm_ms": STATE.warm_ms, "voices": list(VOICES),
            "models": list(MODELS),
            "supertonic": {"loaded": st.model is not None, "loading": st.loading, "model_id": SUPERTONIC_ID,
                           "revision": SUPERTONIC_REVISION, "threads": _supertonic_threads(),
                           "warm_ms": st.warm_ms, "voices": list(SUPERTONIC_VOICES), "lang": SUPERTONIC_LANG}}


@app.post("/load")
async def load_route(body: LoadBody):
    try:
        return await load(body.dir, body.files, body.model)
    except LoadError as e:
        log.warning("%s: load refused (%s)", body.model if body.model in MODELS else "?", e.code)
        return _err(e.status, e.code)
    except Exception as e:                       # noqa: BLE001
        log.error("%s: load failed (%s)", body.model, type(e).__name__)
        return _err(500, "load_failed")


@app.post("/unload")
async def unload_route(body: Optional[UnloadBody] = None):
    model = body.model if body else "paradee"
    if model not in MODELS:
        return _err(422, "unknown_model")
    st = _state(model)
    async with st.lock:
        was = st.model is not None
        st.model, st.warm_ms, st.loaded_key = None, None, None
    return {"loaded": False, "was_loaded": was}


def _pcm(audio) -> bytes:
    a = np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0)
    return (a * 32767).astype("<i2").tobytes()


async def _slot(request: Request, sem: asyncio.Semaphore | None = None) -> str | None:
    """Take a synthesis slot: None when taken, else "busy" (QUEUE_WAIT_SEC ran out) or "gone" (client left)."""
    sem = sem or STATE.sem
    deadline = time.monotonic() + QUEUE_WAIT_SEC
    while True:
        try:
            await asyncio.wait_for(sem.acquire(), min(QUEUE_POLL_SEC, max(0.0, deadline - time.monotonic())))
            return None
        except TimeoutError:
            pass
        if await request.is_disconnected():
            return "gone"
        if time.monotonic() >= deadline:
            return "busy"


@app.post("/synthesize")
async def synthesize(body: SynthBody, request: Request):
    if body.model not in MODELS:
        return _err(422, "unknown_model")
    arabic = body.model == "supertonic"
    st = _state(body.model)
    model = st.model
    if model is None:
        return _err(409, "not_loaded")
    voice = body.voice if body.voice is not None else (SUPERTONIC_VOICES if arabic else VOICES)[0]
    if voice not in (SUPERTONIC_VOICES if arabic else VOICES):
        return _err(422, "unknown_voice")
    speed = body.speed if body.speed is not None else (SUPERTONIC_SPEED if arabic else 1.0)
    if not (0.7 if arabic else 0.5) <= speed <= 2.0:
        return _err(422, "bad_speed")
    text = body.text.strip()
    if not text:
        return _err(422, "empty_text")
    if len(text) > MAX_TEXT:
        return _err(422, "text_too_long")
    if arabic:
        text, dropped = model.clean(text)
        if dropped:
            log.info("supertonic: dropped %d unsupported characters", dropped)
        if not any(c.isalnum() for c in text):    # emoji / punctuation only: nothing to say
            return _err(422, "empty_text")
    parts_list = [s.strip() for s in SENTENCE.split(text) if s.strip()]
    if arabic:
        parts_list = split_long(parts_list)
    parts = len(parts_list)
    waited = await _slot(request, st.sem)
    if waited is not None:
        log.info("%s: synthesis not started (%s)", body.model, waited)
        return _err(503, "busy")
    try:
        t0 = time.monotonic()
        try:
            if arabic:
                audio = await asyncio.to_thread(model.synth, parts_list, speed)
            else:
                audio = await asyncio.to_thread(model, text, speed, voice)
        except Exception as e:                   # noqa: BLE001 - never the message (it may quote the text)
            log.error("%s: synthesis failed (%s)", body.model, type(e).__name__)
            return _err(500, "synthesis_failed")
        gen_ms = round((time.monotonic() - t0) * 1000)
    finally:
        st.sem.release()
    pcm = await asyncio.to_thread(_pcm, audio)
    return Response(pcm, media_type=f"audio/L16;rate={RATE}",
                    headers={"X-Gen-Ms": str(gen_ms), "X-Parts": str(parts), "X-Sample-Rate": str(RATE)})
