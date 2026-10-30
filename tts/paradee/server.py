"""Paradee companion (P10 stage MT): English text-to-speech over HTTP for the Whisper ASR app.

Runs beside the app on the compose network only (no published port). The app downloads and checks the model into
the shared `tts-models` volume (read-only here), then calls `/load`; this service re-checks every file's sha256
before loading it, never downloads anything, and keeps one Paradee instance in memory.

    GET  /health      {loaded, loading, model_id, revision, threads, warm_ms, voices}
    POST /load        {dir, files:[{name, sha256}]} -> {loaded, warm_ms, reused} · 409 hash_mismatch ·
                      422 bad_files/bad_dir. The same files already loaded -> no reload (`reused: true`); a load
                      in progress -> waits for it, then the same rule.
    POST /unload      {loaded: false, was_loaded}
    POST /synthesize  {text, voice, speed} -> audio/L16;rate=24000 (s16le mono), X-Gen-Ms, X-Parts
                      409 not_loaded · 422 unknown_voice / empty_text / text_too_long / bad_speed · 503 busy
                      (no synthesis slot within QUEUE_WAIT_SEC; a request whose client left gives up at once)

At start it loads the model by itself when the app's verified marker (`.verified`) is in the model folder.
Synthesis runs in a thread, at most 2 at a time; a waiting request gives up after QUEUE_WAIT_SEC or when its
client disconnects. Never logs the text (uvicorn's access line is method, path and
status; errors are logged by exception type) and never echoes a request body in an error.
"""
import asyncio
import hashlib
import json
import logging
import os
import re
import time
from contextlib import asynccontextmanager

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
MAX_TEXT = 2000                  # the app sends parts of <= 350 characters
MAX_CONCURRENT = 2
QUEUE_WAIT_SEC = 20.0            # the longest wait for a synthesis slot (then 503 busy)
QUEUE_POLL_SEC = 0.5             # how often a waiting request checks that its client is still there
SENTENCE = re.compile(r"(?<=[.!?…])\s+|\n+")     # how Paradee itself splits (X-Parts)


def _threads() -> int:
    try:
        return max(1, min(16, int(os.environ.get("PARADEE_THREADS", "4"))))
    except ValueError:
        return 4


def _root() -> str:
    return os.path.realpath(os.environ.get("PARADEE_MODELS_ROOT", "/tts-models"))


def _factory():
    """The Paradee class (tests swap this for a fake)."""
    from paradee import Paradee
    return Paradee


class State:
    def __init__(self):
        self.model = None
        self.loading = False
        self.warm_ms: int | None = None
        self.loaded_key: tuple | None = None   # (folder, files) the model in memory was loaded from
        self.lock = asyncio.Lock()          # one load/unload at a time
        self.sem = asyncio.Semaphore(MAX_CONCURRENT)


STATE = State()


class LoadError(Exception):
    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status, self.code = status, code


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def check_files(directory: str, files: list[dict]) -> dict[str, str]:
    """{name: absolute path} after checking the folder is under the models root, the names are exactly the pinned
    set, every path stays inside the folder and every sha256 matches (LoadError otherwise)."""
    root = _root()
    d = os.path.realpath(directory or "")
    if not (d == root or d.startswith(root + os.sep)) or not os.path.isdir(d):
        raise LoadError(422, "bad_dir")
    given = {}
    for f in files or []:
        if not isinstance(f, dict) or not isinstance(f.get("name"), str) or not isinstance(f.get("sha256"), str):
            raise LoadError(422, "bad_files")
        given[f["name"]] = f["sha256"].lower()
    if given != PINNED:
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


def _load_key(directory: str, files: list[dict]) -> tuple | None:
    try:
        return (os.path.realpath(directory or ""),
                tuple(sorted((f["name"], f["sha256"].lower()) for f in files or [])))
    except (TypeError, KeyError, AttributeError):
        return None                                  # malformed: check_files refuses it


async def load(directory: str, files: list[dict]) -> dict:
    """Load the pinned files. The same files already in memory are not loaded again (the app's post-download
    /load and the autoload, or two app requests, often ask twice); a second caller waits on the lock for a load in
    progress and then gets that rule."""
    key = _load_key(directory, files)
    async with STATE.lock:
        if key is not None and STATE.model is not None and STATE.loaded_key == key:
            return {"loaded": True, "warm_ms": STATE.warm_ms, "reused": True}
        STATE.loading = True
        try:
            paths = await asyncio.to_thread(check_files, directory, files)
            model, warm_ms = await asyncio.to_thread(_load_sync, paths)
        finally:
            STATE.loading = False
        STATE.model, STATE.warm_ms, STATE.loaded_key = model, warm_ms, key
        log.info("paradee loaded warm_ms=%d threads=%d", warm_ms, _threads())
        return {"loaded": True, "warm_ms": warm_ms, "reused": False}


def _marker_files() -> list[dict] | None:
    path = os.path.join(_root(), MODEL_ID, MARKER)
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("revision") != REVISION or not isinstance(data.get("files"), list):
        return None
    return [{"name": f.get("name"), "sha256": f.get("sha256")} for f in data["files"] if isinstance(f, dict)]


async def autoload() -> None:
    files = _marker_files()
    if files is None:
        log.info("paradee: no verified model yet (waiting for the app's /load)")
        return
    try:
        await load(os.path.join(_root(), MODEL_ID), files)
    except LoadError as e:
        log.warning("paradee: autoload refused (%s)", e.code)
    except Exception as e:                       # noqa: BLE001 - logged by type
        log.error("paradee: autoload failed (%s)", type(e).__name__)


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


class SynthBody(BaseModel):
    text: str
    voice: str = "af_heart"
    speed: float = 1.0


@app.get("/health")
async def health():
    return {"loaded": STATE.model is not None, "loading": STATE.loading, "model_id": MODEL_ID,
            "revision": REVISION, "threads": _threads(), "warm_ms": STATE.warm_ms, "voices": list(VOICES)}


@app.post("/load")
async def load_route(body: LoadBody):
    try:
        return await load(body.dir, body.files)
    except LoadError as e:
        log.warning("paradee: load refused (%s)", e.code)
        return _err(e.status, e.code)
    except Exception as e:                       # noqa: BLE001
        log.error("paradee: load failed (%s)", type(e).__name__)
        return _err(500, "load_failed")


@app.post("/unload")
async def unload_route():
    async with STATE.lock:
        was = STATE.model is not None
        STATE.model, STATE.warm_ms, STATE.loaded_key = None, None, None
    return {"loaded": False, "was_loaded": was}


def _pcm(audio) -> bytes:
    a = np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0)
    return (a * 32767).astype("<i2").tobytes()


async def _slot(request: Request) -> str | None:
    """Take a synthesis slot: None when taken, else "busy" (QUEUE_WAIT_SEC ran out) or "gone" (client left)."""
    deadline = time.monotonic() + QUEUE_WAIT_SEC
    while True:
        try:
            await asyncio.wait_for(STATE.sem.acquire(), min(QUEUE_POLL_SEC, max(0.0, deadline - time.monotonic())))
            return None
        except TimeoutError:
            pass
        if await request.is_disconnected():
            return "gone"
        if time.monotonic() >= deadline:
            return "busy"


@app.post("/synthesize")
async def synthesize(body: SynthBody, request: Request):
    model = STATE.model
    if model is None:
        return _err(409, "not_loaded")
    if body.voice not in VOICES:
        return _err(422, "unknown_voice")
    if not 0.5 <= body.speed <= 2.0:
        return _err(422, "bad_speed")
    text = body.text.strip()
    if not text:
        return _err(422, "empty_text")
    if len(text) > MAX_TEXT:
        return _err(422, "text_too_long")
    parts = sum(1 for s in SENTENCE.split(text) if s.strip())
    waited = await _slot(request)
    if waited is not None:
        log.info("paradee: synthesis not started (%s)", waited)
        return _err(503, "busy")
    try:
        t0 = time.monotonic()
        try:
            audio = await asyncio.to_thread(model, text, body.speed, body.voice)
        except Exception as e:                   # noqa: BLE001 - never the message (it may quote the text)
            log.error("paradee: synthesis failed (%s)", type(e).__name__)
            return _err(500, "synthesis_failed")
        gen_ms = round((time.monotonic() - t0) * 1000)
    finally:
        STATE.sem.release()
    pcm = await asyncio.to_thread(_pcm, audio)
    return Response(pcm, media_type=f"audio/L16;rate={RATE}",
                    headers={"X-Gen-Ms": str(gen_ms), "X-Parts": str(parts), "X-Sample-Rate": str(RATE)})
