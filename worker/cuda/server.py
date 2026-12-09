#!/usr/bin/env python3
"""OpenAI-compatible transcription API + dashboard, backed by faster-whisper (and, on English, Parakeet).

OpenAI surface (unchanged, Hermes STT depends on this):
  GET  /health
  GET  /v1/models
  POST /v1/audio/transcriptions
  POST /v1/audio/translations       (Whisper only: Parakeet and Cohere answer 400 task_unsupported)

Three engines (`models.engine()`): Whisper in every language, Parakeet TDT 0.6B v2 for English and Cohere Transcribe 2 (CrispASR child, 14 languages).
`_infer` picks its path from the model, `_lock_for` decides which lock a request takes — CPU Parakeet has
its own, so an English command answers while a meeting chunk is still running — and `_engine_refusal`
answers `400 language_unsupported` / `400 task_unsupported` before the upload is even read.

Model management (this worker's own, at the origin):
  POST /download                    -> {"model_id": id} start a Hugging Face snapshot download
  POST /download/cancel             -> stop it and remove the partial files (a cancel while a convertible model is
                                       verifying or converting keeps its verified download)
  POST /download/convert            -> convert a kept download again (#68), no download
  POST /config                      -> idle unload per kind (MI): {"whisper_idle_unload_min"|"text_idle_unload_min"|
                                       "tts_idle_unload_min": 1-1440|"never", "whisper_floor_min": 0-1440,
                                       legacy "idle_unload_min": 0-1440}; saved in $DATA_DIR/idle.json
  POST /models/{model_id}/unload    -> drop a resident model from VRAM (files untouched, 409 while busy)
  DELETE /models/{model_id}         -> remove that model's own cache folder (#48; 409 in VRAM/downloading/busy)

Built-in text model (#44): the decision lives in the additive `text_model` block of `/health` and
`/api/system` (band `off|swap|room|unknown`, the card's exact `reason`, the thresholds, the runtime probe
and the model rows). `textmodels.policy()` owns the bands; the app only renders them. Its own routes:

  POST   /text/generate            {"system","user","max_tokens"?,"model"?,"unload_whisper"?}
  POST   /text/context             {"n_ctx": <8192-65536, step 256>, "model"?} -> the fresh `text_model` block
  POST   /text/unload              -> {"ok", "loaded": false, "freed_mb"}
  POST   /text/download            {"model_id"?} -> the text download state
  POST   /text/download/cancel     -> the text download state
  DELETE /text/model               {"model_id"?} -> {"ok", "removed"}

Custom models from Hugging Face (#49, owner-approved 2026-10-26; `textcustom.py` owns them):

  POST   /text/custom/inspect      {"source"?, "repo", "revision"?} -> the repository's GGUF files
  POST   /text/custom/model        {"repo", "file", "revision", "licence_ack": true} -> 202 + download
  DELETE /text/custom/model        ?model=<id> -> drop the entry (the file is `DELETE /text/model`)

`/text/context` (#44f, #47g) is what the console's Context selector and its `Custom…` field push: a value in
range is snapped **down** to a 256-token block (never clamped), checked against this card's VRAM for **the row
named in `model`** (507 with the card's numbers, previous context kept) and a resident GGUF is dropped (so the
next clean-up really loads at the new size). The `n_ctx` is global, so a fit costed on the default row would
accept a 64K context a 9B cannot hold (#47 QA). `/text/generate` takes the same `_model_lock`, so the change is
refused (409) mid-transcription.

`/text/generate` runs on a worker thread and takes the same `_model_lock` as a transcription, so Whisper
and the text model are never running together. On a `swap` card it releases Whisper first (that is what
makes an 8 GB card usable); with `unload_whisper:false` it does not, and answers `risk:true` so the app can
show the confirm copy. The swap is **bidirectional** (2026-10-26): every transcription drops a resident text
model before Whisper loads (`_acquire`, and `ModelCache`'s pre-flight as the fallback), so the
clean-up model can never starve a transcription. `/health`'s `text_model.evicted_for_transcription` and the
transcription response's `evicted_text_model` tell the app when that happened.

Text-to-speech (stage MT; LFM3-Audio on a supervised `llama-server` child, `ttsruntime.py`):

  GET    /tts/models               -> {supported, reason, models[], download, runtime}
  POST   /tts/download             {"model_id"} -> 202 started / 200 installed / 400 unknown / 409 busy|refused
  POST   /tts/download/cancel      -> the TTS download state (409 when none runs)
  DELETE /tts/model                {"model_id", "unload"?} (or ?unload=1) -> 409 while loaded/downloading, 404
  POST   /tts/load                 {"model_id"?} -> 200 / 404 model_missing / 503 not_supported / 507 / 502 / 504
  POST   /tts/unload               -> {"ok", "loaded": false, "was_loaded"}
  POST   /tts/speak                {"text", "voice", "lang", "seed"?, "model_id"?} -> streamed s16le PCM, 24 kHz mono
                                   (`X-Sample-Rate: 24000`); 413 / 422 / 409 model_missing / 507 / 502 / 504

The TTS child holds `_model_lock` only while it is started (VRAM decision + load); speech serialises on its own
lock. It never evicts Whisper. A transcription hands the card over itself (owner pipeline, 2026-10-30): when it
does not fit it stops the **idle TTS child first** (`_evict_tts_for_transcription_if_short` — the ~3 GB a reply
leaves behind, and the next `/tts/speak` loads it again), then the idle text model, and only then answers 507;
a sentence being spoken is never cut off. The input text is never logged.

Dashboard surface:
  GET    /                          -> dashboard (static/index.html)
  GET    /dashboard?ticket=…        -> trade an app-signed ticket for the session cookie, then 302 to `/`
  POST   /dashboard/logout          -> sign out: drop the session cookie, then 302 to `/`
  POST   /api/jobs                  -> upload a recording, queue a transcription
  GET    /api/jobs?limit=50         -> request log (newest first)
  GET    /api/jobs/{id}             -> one job incl. segments
  GET    /api/jobs/{id}/export      -> ?fmt=txt|srt|vtt
  DELETE /api/jobs/{id}             -> forget a record (audio is never retained)
  GET    /api/stats                 -> KPI strip + chart series + the live in-flight reading (`active`)
  GET    /api/system                -> GPU / model / queue / uptime

`/api/stats` is polled at 2 Hz by the dashboard, so it reports the transcription that is running *now*
from `_active` (a lock-free snapshot published by `_track` from both GPU paths, cleared on every exit) and
its 200s are filtered out of the access log (`_QuietPolls`); errors and every other route still log.

Two models (decision 24 semantics): `large-v3-turbo` serves live transcription, `large-v3` final
transcripts, picked per request by the `model` form field. Unknown names such as `whisper-1` are served
by the default (Hermes never sees an error); a known model whose files are missing is 404
`model_not_installed`. Up to WHISPER_MAX_LOADED models stay in VRAM (LRU), each unloaded after
WHISPER_IDLE_UNLOAD_MIN idle minutes — or the owner's saved value (`idletimers`, `$DATA_DIR/idle.json`, MI #64n–p),
which also covers the text model and the TTS child and can be "never" (the timer off; memory pressure may still
unload an idle model, owner Q1 = A). `/health` → `idle` reports each kind's timer and countdown.

A model whose **CUDA context has died** is not a VRAM problem and does not heal by freeing memory: the live
failure is `RuntimeError: parallel_for failed: cudaErrorInvalidDevice: invalid device ordinal` raised from
faster-whisper's `encode`, and every later request fails the same way until the process restarts. A
transcription that hits it drops that model, loads it again (a fresh context) and retries **once**; a second
failure is answered as before (500), and a genuine `vram_insufficient` is still 507. `/health`'s
`context_recovery` block counts these so a worker that keeps healing itself is visible.

One GPU: every transcription serialises behind a single lock, and `queue` reports
what is genuinely waiting rather than pretending concurrency.

Auth (#50 S0): when `WORKER_TOKEN` is set, **every** API route (everything except the dashboard shell
`/` and `/static/*`, plus `/favicon.ico`, which is exempt but 404s — there is no favicon) requires the token,
as `X-Worker-Token: <token>` or the OpenAI form `Authorization: Bearer <token>` (same secret — the app's
`openai_compatible` worker row and Hermes both use `Bearer`), and answers `401 {"error": "unauthorized"}`
without it. `WHISPER_BIND` is the interface uvicorn binds (`0.0.0.0` keeps the app-container path working;
`127.0.0.1` is loopback-only). Both empty/absent = the old unauthenticated worker, logged as a risk at
startup — never weaken this back to a silent default.

Dashboard sessions (owner decision 2026-10-27): the owner never copies `WORKER_TOKEN` into the page. The app
signs a 60 s single-use ticket for one worker row and the browser opens `/dashboard?ticket=…`; that public
route verifies the HMAC, spends the `jti`, sets an HttpOnly `whisper_worker_session` cookie (12 h, no token
inside) and redirects to `/`. The cookie is accepted as a credential in addition to the token forms, and only
on this worker. A cookie is ambient, so **every non-GET write it authenticates must be same-origin**
(`Sec-Fetch-Site: same-origin`, else an `Origin` equal to this worker's own; none = 403), because another port
on this host is the same *site* and `SameSite=Lax` would let an HTML form through. `POST /dashboard/logout`
drops the cookie; rotating `WORKER_TOKEN` revokes every session. `?ticket=` is stripped from the access log by
`_RedactTickets`. Direct `:9000` access is for
the dashboard / advanced use; every other client (Hermes, scripts) should call the app on `/v1` instead, which
holds the token.
"""
import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import logging
import os
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Annotated, Any
from urllib.parse import unquote

import uvicorn
from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse,
                               StreamingResponse)
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

import idletimers
import modelcache
import models
import parakeet
import textcustom
import textdownloader
import textmodels
import textruntime
import ttsmodels
import ttsruntime
from downloader import DownloadBusy, DownloadNotAllowed, Downloader, NothingToConvert
from modelcache import ModelCache, VRAMInsufficient

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("asr-api")

DEFAULT_MODEL = models.default_id()                  # `WHISPER_MODEL`, as a known id (`large-v3-turbo`)
DEVICE = os.environ.get("WHISPER_DEVICE", "cuda")
COMPUTE = os.environ.get("WHISPER_COMPUTE", "float16")
BEAM = int(os.environ.get("WHISPER_BEAM", "5"))
PRELOAD = os.environ.get("WHISPER_PRELOAD", "1") != "0"
MAX_LOADED = int(os.environ.get("WHISPER_MAX_LOADED", "1"))   # 1 = never two CUDA models resident; >=2 is
                                                             # opt-in and needs the free VRAM for both
# `DELETE /tts/model` and `/tts/unload` wait this long for a sentence that is still being spoken, then 409.
TTS_HOLD_WAIT_S = 5.0
# How long /text/generate waits for the GPU before answering 409 (`busy: a transcription is running`):
# a clean-up runs during a gap between jobs, so waiting one short request is fine, a whole transcription is not.
TEXT_WAIT_S = float(os.environ.get("TEXT_WAIT_S", "20"))
# A model-file DELETE only needs the lock long enough to re-check "is it loaded" and unlink the folder, so it
# must not sit behind a transcription: a couple of seconds, then 409 and the console retries.
TEXT_DELETE_WAIT_S = 2.0
# The same for `DELETE /models/{model_id}` (#48): a re-check plus an rmtree, never a wait for a job.
MODEL_DELETE_WAIT_S = 2.0
# `POST /models/{model_id}/unload` only drops a resident model (no files), so it must not sit behind a
# transcription either: a couple of seconds, then 409 and the console retries.
MODEL_UNLOAD_WAIT_S = 2.0
PORT = int(os.environ.get("PORT", "9000"))


def _env_value(env, name: str, default: str = "") -> str:
    """A trimmed env value; blank counts as unset (`WORKER_TOKEN=` means "no auth", not "agree with empty")."""
    source = os.environ if env is None else env
    return (source.get(name) or "").strip() or default


# #50 S0: the app already sends `X-Worker-Token` on every worker call, and `make init` writes WORKER_TOKEN to
# `.env`. Until now this worker ignored both; now the header is enforced on every API route (see the
# middleware below). `WHISPER_BIND` defaults to all interfaces so the app container keeps reaching the worker
# through host.docker.internal:9000; `127.0.0.1` makes it loopback-only.
WORKER_TOKEN = _env_value(os.environ, "WORKER_TOKEN")
WHISPER_BIND = _env_value(os.environ, "WHISPER_BIND", "0.0.0.0")
VAD = os.environ.get("WHISPER_VAD", "1") != "0"
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "200"))
DATA_DIR = os.environ.get("DATA_DIR", "/data")
JOBS_FILE = os.path.join(DATA_DIR, "jobs.jsonl")
JOBS_MAX = int(os.environ.get("JOBS_MAX", "500"))
# Finished jobs in `/api/stats`'s `series`, oldest first: the dashboard chart window, labelled
# "last N finished jobs". The console's own window is 30, so both charts show the same span.
SERIES_MAX = 30
STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

STARTED_AT = time.time()

app = FastAPI(title="local-whisper-api", version="1.2")
_model_lock = threading.Lock()      # one GPU, so loads and transcriptions serialise
# Parakeet on the **CPU** provider holds RAM, not VRAM (P11 S1a): it runs behind this lock instead of
# `_model_lock`, so an English dictation command answers while a Large-v3 meeting chunk is still running.
# The two are disjoint by design — `models.runs_on_cpu()` decides which one a request takes.
_parakeet_lock = threading.Lock()
# Serialises "delete a model folder" against "start a download of it" (#48): the downloader writes into the
# very folder a DELETE removes, and neither route should see the other's half-finished work.
_models_fs_lock = threading.Lock()
# Idle unload per kind (MI, #64n–p): the owner's saved timers are read **before** the runtimes are built, so a
# saved "never" or 60 min is in force from the first second (saved beats the env; see `idletimers`).
IDLE = idletimers.IdleSettings(DATA_DIR).load()
IDLE_UNLOAD_MIN = IDLE.value("whisper")
TEXT_IDLE_UNLOAD_MIN = IDLE.value("text")
TTS_IDLE_UNLOAD_MIN = IDLE.value("tts")
# One `/config` at a time: validate → save → apply must not interleave with another request's.
_idle_config_lock = threading.Lock()
# Built-in clean-up model (#44): shares `_model_lock` with Whisper, so the two are never running at once.
TEXT_RUNTIME = textruntime.TextRuntime(_model_lock, idle_unload_min=TEXT_IDLE_UNLOAD_MIN)

# ---------------------------------------------------------------- worker auth + bind (#50 S0)

TOKEN_HEADER = "x-worker-token"
# The native worker refuses a token shorter than this (`worker/worker.py` main). The CUDA worker accepts a
# shorter one — refusing would take an existing worker offline mid-deploy — but says out loud that it is weak.
MIN_TOKEN_CHARS = 16
DASHBOARD_PATH = "/dashboard"                   # the session exchange (see "dashboard session" below)
LOGOUT_PATH = "/dashboard/logout"               # W2: clears the session cookie, grants nothing
# Exactly these load without a token; everything else is an API route. `/dashboard` is the session exchange:
# it carries its own credential (the signed ticket) and must be reachable to turn it into a cookie; its
# `/logout` only ever deletes a cookie, so it must also work once the session has expired.
PUBLIC_PATHS = ("/", "/favicon.ico", DASHBOARD_PATH, LOGOUT_PATH)
PUBLIC_PREFIXES = ("/static/",)
# 401s are logged at most once per window: a client with the wrong token retries in a loop, and one line per
# rejection would bury the rest of the log. The first rejection of a burst is always logged.
AUTH_LOG_EVERY_S = 60.0
_auth_log = {"last": 0.0, "muted": 0}


def _is_public_path(path: str) -> bool:
    """True for the dashboard shell and its assets only (plus the favicon, which 404s, and `/dashboard/logout`,
    which only deletes a cookie).

    The **raw** path is judged, decoded but never collapsed, because that is what Starlette routes on:
    normalising first made `/models/../../../static/unload` look like `/static/unload`, i.e. public, while the
    router still sent it to a model route — an unauthenticated write behind a "protected by default" middleware.
    `unquote` keeps the check honest whichever side does the percent-decoding (`/static/..%2Fconfig`).
    """
    raw = unquote(path or "/")
    if raw in PUBLIC_PATHS:
        return True
    if not raw.startswith(PUBLIC_PREFIXES):
        return False
    return not any(segment in (".", "..") for segment in raw.split("/"))


def _is_loopback(bind: str) -> bool:
    """Whether a bind address only accepts connections from this machine."""
    host = (bind or "").strip().lower().strip("[]")
    return host in ("localhost", "::1") or host.startswith("127.")


def _header_safe(token: str) -> bool:
    """Whether the token can be sent in an HTTP header at all (printable ASCII, no control characters)."""
    return token.isascii() and token.isprintable()


def _security_warnings(token: str, bind: str) -> list[str]:
    """The risk lines startup logs. One function, so the copy is testable without a server or a GPU."""
    lines = []
    if not token:
        lines.append("WORKER_TOKEN is empty: the worker API (transcriptions, /download, /config, /text/*) "
                     "is unauthenticated — anyone who can reach this port can use it")
        if not _is_loopback(bind):
            lines.append(f"WHISPER_BIND={bind} is not loopback and no WORKER_TOKEN is set: the management "
                         "routes (POST /download, /config, DELETE /models/*) are open to the whole LAN. "
                         "Set WORKER_TOKEN in .env (make init generates one). Publishing on 127.0.0.1 is not "
                         "the fix while the app runs in Docker — it reaches the worker through the host's "
                         "gateway address, which a loopback publish refuses.")
    else:
        if not _header_safe(token):
            # Every client sends headers as latin-1 bytes at best: such a token can never match, and the 401 it
            # causes looks like a wrong token. Say why instead of leaving an unexplainable lockout.
            lines.append("WORKER_TOKEN contains characters an HTTP header cannot carry (control characters or "
                         "non-ASCII): no client can ever present it, so every API call will answer 401. Use "
                         "printable ASCII (make init generates one).")
        if len(token) < MIN_TOKEN_CHARS:
            # Accepted, not refused: the native worker refuses (< 16 chars, worker/worker.py main), and this one
            # must not drop off the air in the middle of a deploy. Say what it costs instead of hiding it.
            lines.append(f"WORKER_TOKEN is only {len(token)} characters: it is still required on every route, but "
                         f"a short token is guessable on a LAN. The native worker refuses anything under "
                         f"{MIN_TOKEN_CHARS}; `make init` generates a long one — rotate it in .env.")
    return lines


def _log_security() -> None:
    log.info("bind=%s port=%d auth=%s", WHISPER_BIND, PORT,
             "X-Worker-Token required" if WORKER_TOKEN else "none (WORKER_TOKEN empty)")
    for line in _security_warnings(WORKER_TOKEN, WHISPER_BIND):
        log.warning("SECURITY: %s", line)


def _log_rejected(request: Request) -> None:
    """One line for a rejected request (method, path, peer) — never the header or the token.

    Bounded: after the first rejection only one line per `AUTH_LOG_EVERY_S`, carrying how many were silenced.
    """
    now = time.monotonic()
    if _auth_log["last"] and now - _auth_log["last"] < AUTH_LOG_EVERY_S:
        _auth_log["muted"] += 1
        return
    muted, _auth_log["muted"], _auth_log["last"] = _auth_log["muted"], 0, now
    client = request.client.host if request.client else "-"
    if muted:
        log.warning("401 %s %s from %s (+%d more since the last line)", request.method,
                    request.url.path, client, muted)
    else:
        log.warning("401 %s %s from %s", request.method, request.url.path, client)


def _credentials(request: Request) -> list[str]:
    """What a client may present: our `X-Worker-Token`, and the OpenAI form `Authorization: Bearer <token>`.

    The Bearer form is not a second secret — it is the same token, sent the way every OpenAI client does it.
    The app's `openai_compatible` worker row and Hermes both use it (`Bearer`), while the wizard and our own
    scripts use `X-Worker-Token`; requiring only the latter would lock the console out of its own GPU worker.
    Both forms are stripped: a stray space must not decide whether the console can reach the GPU.
    """
    values = [request.headers.get(TOKEN_HEADER, "").strip()]
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    if scheme.strip().lower() == "bearer" and value.strip():
        values.append(value.strip())
    return values


# ---------------------------------------------------------------- dashboard session (app-issued ticket)
# Owner decision 2026-10-27 (option 1): the owner must never copy WORKER_TOKEN into the dashboard. The app holds
# that token for this worker, signs a 60 s single-use ticket, and sends the browser to
# `GET /dashboard?ticket=…`; that route proves the signature, refuses a second use, sets an HttpOnly session
# cookie (no token inside) and 302s to `/` so the ticket never stays in the URL or the history.
#
# The wire format is the app's copy in `app/src/whisper_app/worker_dashboard.py` — keep the two in step:
#     <b64url(json{v, wid, jti, exp})> "." <b64url(HMAC-SHA256(key, body))>
#     ticket  key = HMAC-SHA256(WORKER_TOKEN, b"whisper-asr:worker-dashboard-ticket:v1")
#     session key = HMAC-SHA256(WORKER_TOKEN, b"whisper-asr:worker-dashboard-session:v1")
# Two labels, so a ticket can never be replayed as a cookie (or the other way round), and the key is derived
# from *this* worker's own token, so a ticket signed for another worker fails here.

SESSION_COOKIE = "whisper_worker_session"       # deliberately not the native worker's cookie name
TICKET_LABEL = b"whisper-asr:worker-dashboard-ticket:v1"
SESSION_LABEL = b"whisper-asr:worker-dashboard-session:v1"
SESSION_TTL_S = 12 * 3600                       # one working day, then the owner opens the app again
_SIGNED_MAX_LEN = 2048                          # a signed value is ~150 chars; refuse anything absurd first
# Spent ticket ids, jti -> exp. Small (one per dashboard open), pruned on every exchange.
_used_tickets: dict[str, float] = {}
_used_lock = threading.Lock()


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _label_key(label: bytes) -> bytes | None:
    """The HMAC key for one label, derived from this worker's token; None when no token is set."""
    if not WORKER_TOKEN:
        return None
    return hmac.new(WORKER_TOKEN.encode("utf-8", "surrogateescape"), label, hashlib.sha256).digest()


def _sign(label: bytes, payload: dict) -> str | None:
    key = _label_key(label)
    if key is None:
        return None
    body = _b64e(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    return f"{body}.{_b64e(hmac.new(key, body.encode('ascii'), hashlib.sha256).digest())}"


def _verify(label: bytes, value: str, now: float | None = None) -> dict | None:
    """The payload of a signed value, or None for unsigned/tampered/malformed/expired input. Never raises."""
    key = _label_key(label)
    if key is None or not value or not isinstance(value, str) or len(value) > _SIGNED_MAX_LEN:
        return None
    body, dot, sig = value.partition(".")
    if not dot or not body or not sig or "." in sig:
        return None
    expected = hmac.new(key, body.encode("ascii", "ignore"), hashlib.sha256).digest()
    try:
        given = _b64d(sig)
    except (ValueError, TypeError):
        return None
    if not hmac.compare_digest(given, expected):
        return None
    try:
        payload = json.loads(_b64d(body))
    except (ValueError, TypeError):
        return None
    if not isinstance(payload, dict):
        return None
    exp = payload.get("exp")
    if not isinstance(exp, (int, float)) or exp < (time.time() if now is None else now):
        return None
    wid = payload.get("wid")
    if not isinstance(wid, str) or not wid or len(wid) > 128:
        return None
    return payload


def verify_ticket(value: str, now: float | None = None) -> dict | None:
    """The ticket payload, only when it also carries a `jti` (what makes a replay impossible)."""
    payload = _verify(TICKET_LABEL, value, now)
    if payload is None:
        return None
    jti = payload.get("jti")
    return payload if isinstance(jti, str) and 0 < len(jti) <= 128 else None


def sign_session(wid: str, now: float | None = None, ttl: int = SESSION_TTL_S) -> str | None:
    start = int(time.time() if now is None else now)
    return _sign(SESSION_LABEL, {"v": 1, "wid": wid, "exp": start + int(ttl)})


def verify_session(value: str, now: float | None = None) -> dict | None:
    return _verify(SESSION_LABEL, value, now)


def _consume_ticket(jti: str, exp: float, now: float | None = None) -> bool:
    """True exactly once per `jti`. Expired entries are pruned on the way, so the set stays tiny."""
    current = time.time() if now is None else now
    with _used_lock:
        for spent, until in [(k, v) for k, v in _used_tickets.items() if v < current]:
            _used_tickets.pop(spent, None)
        if jti in _used_tickets:
            return False
        _used_tickets[jti] = exp
        return True


def _dashboard_session(request: Request) -> dict | None:
    """The verified session payload for this request (and `request.state` for the routes), or None."""
    value = request.cookies.get(SESSION_COOKIE, "")
    if not value:
        return None
    payload = verify_session(value)
    if payload is not None:
        request.state.dashboard_session = payload
    return payload


def _is_https(request: Request) -> bool:
    """Whether the browser is on https, so the cookie may carry `Secure` (a proxy terminator counts)."""
    proto = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    return proto == "https" or request.url.scheme == "https"


# Only these may be authenticated by a cookie alone; every other method must prove it is same-origin (W1).
SAFE_METHODS = ("GET", "HEAD")


def _own_origin(request: Request) -> str:
    """This worker's origin as the browser sees it, or "" when the request names no host."""
    scheme = "https" if _is_https(request) else request.url.scheme
    host = (request.headers.get("host") or "").strip()
    return f"{scheme}://{host}".lower() if host else ""


def _same_origin(request: Request) -> bool:
    """Whether the browser reports this request as coming from this very origin.

    A session cookie is **ambient**: any page on this host — including another port, which is a different origin
    but the same *site* — can submit a bodyless HTML form here, and `SameSite=Lax` does not stop that. So a
    cookie-authenticated write is allowed only when the browser itself says `Sec-Fetch-Site: same-origin` (what
    the dashboard's own `fetch` sends) or names this origin in `Origin`. No evidence at all is refused: an old
    browser or one that strips the header is indistinguishable from a cross-site form. Token clients are not
    affected — no browser attaches `X-Worker-Token` on its own.
    """
    site = (request.headers.get("sec-fetch-site") or "").strip().lower()
    if site:
        return site == "same-origin"
    origin = (request.headers.get("origin") or "").strip().rstrip("/").lower()
    return bool(origin) and origin == _own_origin(request)


def _cross_origin_response() -> JSONResponse:
    return JSONResponse({"error": "cross-origin request refused"}, status_code=403,
                        headers={"Cache-Control": "no-store"})


_SESSION_PAGE = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Dashboard session</title>
<body style="margin:0;min-height:100vh;display:grid;place-items:center;background:Canvas;color:CanvasText;\
color-scheme:light dark;font:15px/1.6 system-ui,-apple-system,sans-serif">
<main style="max-width:34rem;padding:2rem">
<h1 style="font-size:1.15rem;margin:0 0 .75rem">Dashboard session</h1>
<p style="margin:0 0 .5rem;opacity:.8">{reason}</p>
<p style="margin:0;opacity:.8">Open the app to start a new session.</p>
</main></body></html>"""


def _session_page(reason: str, status: int = 401) -> HTMLResponse:
    """The one page a bad or replayed ticket gets. Never echoes the ticket, never offers a token field."""
    return HTMLResponse(_SESSION_PAGE.replace("{reason}", reason), status_code=status,
                        headers={"Cache-Control": "no-store"})


@app.middleware("http")
async def require_worker_token(request: Request, call_next):
    """401 every API route without the right token, when WORKER_TOKEN is set (no token = old mode)."""
    token = WORKER_TOKEN
    if token and not _is_public_path(request.url.path):
        # A dashboard session cookie (issued by /dashboard from an app-signed ticket) is a second credential,
        # scoped to this worker only. The token forms stay the fallback for direct/advanced use.
        if _dashboard_session(request) is not None:
            # A cookie is ambient, so a write it authenticates must also be same-origin: `SameSite=Lax` stops a
            # cross-*site* form but not one from another port of this host (W1). Refused before any route runs.
            if request.method not in SAFE_METHODS and not _same_origin(request):
                log.warning("refused a cross-origin %s %s authenticated by a dashboard session",
                            request.method, request.url.path)
                return _cross_origin_response()
        else:
            # compare bytes: compare_digest(str, str) refuses non-ASCII input with a ValueError
            wanted = token.encode("utf-8", "surrogateescape")
            if not any(hmac.compare_digest(supplied.encode("utf-8", "surrogateescape"), wanted)
                       for supplied in _credentials(request)):
                _log_rejected(request)
                return JSONResponse({"error": "unauthorized"}, status_code=401)
    return await call_next(request)


def _unload_text_detail(reason: str) -> tuple[bool, str | None]:
    """Unload the text model, then sweep any untracked text child (BUG-11, L2/L3): `(freed, held)`.

    `TextRuntime.unload` raises when the child survived its stop: the card is still held, so `held` carries the
    message (logged here) and the child stays tracked for a retry. The sweep runs either way, and `freed` is
    true when a model was unloaded or an orphan was killed. Caller holds `_model_lock`."""
    held = None
    try:
        done = TEXT_RUNTIME.unload(reason)
    except RuntimeError as exc:
        log.error("text model could not be unloaded (%s): %s; the card is still held", reason, exc)
        held, done = str(exc), False
    try:
        killed = TEXT_RUNTIME.kill_orphans(reason)
    except Exception:  # noqa: BLE001 - the sweep must never fail an eviction
        log.warning("text orphan sweep failed (%s)", reason, exc_info=True)
        killed = []
    return done or bool(killed), held


def _unload_text(reason: str) -> bool:
    """`_unload_text_detail` for the evict helpers: True only when something was freed and the tracked child is
    really gone. A surviving child means False even if an orphan was swept (W4): the caller's pre-flight then
    answers the honest 507."""
    freed, held = _unload_text_detail(reason)
    return freed and held is None


def _still_held(message: str) -> JSONResponse:
    return JSONResponse({"error": f"the text model could not be stopped: {message}", "loaded": True,
                         "still_held": True}, status_code=500)


def _evict_text_for_transcription() -> bool:
    """Drop the built-in clean-up model so Whisper can have the card. Caller holds `_model_lock`.

    This is the swap's other direction: `_text_generate` takes `_model_lock` and then drops Whisper, and this
    takes the same lock and then drops the text model. Both only *hold* the lock and call `unload`, which
    never acquires it again, so there is no cycle and no deadlock. Without this an 8 GB card whose clean-up
    model is resident answers a transcription with `vram_insufficient` (2026-10-26 owner bug) even though the
    model could simply step aside.

    Returns True when a model was really released. A no-op (False) when nothing is loaded.
    """
    stats = TEXT_RUNTIME.stats()
    model_id = stats.get("model")
    if not model_id and not TEXT_RUNTIME.orphan_pids():     # cached scan: hot path; the sweep itself rescans
        return False
    if not _unload_text("transcription needs the GPU (Whisper)"):
        return False
    TEXT_RUNTIME.evicted_for_transcription = True
    TEXT_RUNTIME.evicted_for_transcription_at = _now()
    TEXT_RUNTIME.evictions_for_transcription += 1
    log.info("text model %s evicted (a transcription needs the GPU)", model_id or "(untracked child)")
    return True


def _evict_idle_tts_for_transcription() -> bool:
    """Stop the TTS child when nothing is being spoken. Caller holds `_model_lock`; never waits for speech."""
    return TTS_RUNTIME.evict_if_idle("a transcription needs the GPU")


def _transcription_need_mb(model_id: str, audio_s: float | None) -> int:
    """What this transcription still needs free — `ModelCache.acquire`'s own pre-flight figure.

    A resident model already holds its weights (free VRAM excludes them), so only a long Parakeet clip's extra
    peak is still to find; a model that is not resident needs its whole plan.
    """
    need = CACHE.need_mb(model_id, audio_s)
    if CACHE.is_loaded(model_id):
        return max(0, need - CACHE.need_mb(model_id))
    return need


def _evict_tts_for_transcription_if_short(model_id: str, audio_s: float | None) -> bool:
    """Hand the card over from the TTS child to a transcription, but only when it is actually short.

    The owner's pipeline — voice → STT → LLM answer → TTS → next voice — leaves the LFM3 child holding ~3 GB
    after a reply, and the next dictation then has no room for Whisper (the 507 that reads as a broken voice
    command). The child is the cheapest thing on the card to give up: the next `/tts/speak` loads it again.
    Called by `_acquire` **before** the clean-up model is evicted and before the VRAM pre-flight, so the order
    is TTS child → idle text model → (still short) the honest 507.

    Caller holds `_model_lock`. Nothing happens when the card already has room (no `nvidia-smi` call at all
    unless a child is running), and `evict_if_idle`'s own in-flight guard means a sentence being spoken is
    never cut off. The one log line names the child and the VRAM it gave back; no transcript text is involved.
    """
    if models.runs_on_cpu(model_id):            # RAM, not the card: there is nothing to hand over
        return False
    holder = TTS_RUNTIME.tts_holder()           # {"name": "tts:<id>", "mb": <declared VRAM>} while it runs
    if holder is None:                          # no child: the common case, and no GPU probe is paid
        return False
    need = _transcription_need_mb(model_id, audio_s)
    if need <= 0:
        return False
    free = CACHE.free_mb()
    if free is None or free >= need:            # unreadable card, or room already: the pre-flight decides
        return False
    if not TTS_RUNTIME.evict_if_idle("a transcription needs the GPU"):
        return False                            # it is speaking: never cut a sentence off
    after = CACHE.free_mb()
    if after is None:
        log.info("stopped %s for a transcription (freed ~%d MB)", holder["name"], holder["mb"])
    else:
        log.info("stopped %s for a transcription (freed %d MB)", holder["name"], max(0, after - free))
    return True


def _evict_siblings_for_transcription() -> bool:
    """The VRAM pre-flight's sibling chain: the built-in text model first, then an idle TTS child (stage MT).

    One model per call; `ModelCache` calls it again while it keeps freeing something.
    """
    return _evict_text_for_transcription() or _evict_idle_tts_for_transcription()


def _evict_idle_tts_for_text() -> bool:
    """Stop an idle TTS child so the clean-up model fits. Caller holds `_model_lock`.

    Owner-policy default (stage MT): only an **idle** child yields; a sentence being spoken is never cut off
    for a clean-up (the text request gets its 507, naming `tts:<id>` among the holders).
    """
    if TTS_RUNTIME.evict_if_idle("the text model needs the GPU"):
        log.info("tts model evicted (the text model needs the GPU)")
        return True
    return False


def _evict_whisper_for_tts() -> bool:
    """Give Whisper's weights back so the TTS child fits (owner's pipeline, 2026-10-30).

    The MT stage said "a sentence must not cost the next dictation a reload" — true when the card has room, false
    on 8 GB: after a voice command Whisper large-v3 holds ~3.9 GB and LFM3 needs ~3.3 GB, so a spoken reply was
    refused with `507 No room on the GPU` and the owner heard nothing. The next dictation reloads Whisper (2-4 s),
    which is the reload the owner's own loop already accepts ("the voice model unloads, the transcription model
    loads"). Only the resident Whisper models are dropped: the clean-up model and the TTS child are handled by
    their own steps, and the caller holds `_model_lock`, so nothing is transcribing.
    """
    unloaded = []
    for model_id in list(CACHE.stats()["loaded_models"]):
        try:
            if CACHE.unload(model_id):
                unloaded.append(model_id)
        except Exception as exc:                  # noqa: BLE001 - a busy/absent model is not a reason to fail
            log.info("tts: could not unload %s (%s)", model_id, type(exc).__name__)
    if unloaded:
        log.info("whisper %s evicted (the TTS model needs the GPU)", ", ".join(unloaded))
        return True
    return False


def _evict_text_for_tts() -> bool:
    """Drop the idle built-in text model so the TTS child fits. Caller holds `_model_lock` (so it is idle).

    The same move a transcription makes, minus the transcription's own flags: `/health` must not say the text
    model was evicted *for a transcription* when speech asked for the room.
    """
    model_id = TEXT_RUNTIME.stats().get("model")
    if not model_id and not TEXT_RUNTIME.orphan_pids():
        return False
    if not _unload_text("TTS needs the GPU"):
        return False
    log.info("text model %s evicted (the TTS model needs the GPU)", model_id or "(untracked child)")
    return True


def _tts_holders() -> list[dict]:
    """The TTS child while it runs, as a VRAM holder (`tts:<id>`), for every 507's `holders`."""
    holder = TTS_RUNTIME.tts_holder()
    return [holder] if holder else []


CACHE = ModelCache(_model_lock, DEVICE, COMPUTE, max_loaded=MAX_LOADED, idle_unload_min=IDLE_UNLOAD_MIN,
                   sibling_unload=_evict_siblings_for_transcription, cpu_lock=_parakeet_lock,
                   extra_holders=lambda: _tts_holders())
DOWNLOAD = Downloader()
TEXT_DOWNLOAD = textdownloader.TextDownloader(card_total=lambda: _card(_sys())[0])
# Stage MT: TTS weights use the same verified downloader, on the TTS registry (`TTS_MODELS_DIR`).
TTS_DOWNLOAD = textdownloader.TextDownloader(card_total=lambda: _card(_sys())[0], registry=ttsmodels, kind="tts")
TTS_RUNTIME = ttsruntime.TtsRuntime(
    _model_lock, idle_unload_min=TTS_IDLE_UNLOAD_MIN,
    free_mb=lambda: modelcache.free_vram_mb(),
    evict_text=lambda: _evict_text_for_tts(),
    # 2026-10-30 (owner's pipeline): on 8 GB a spoken reply has to take Whisper's room, not be refused
    evict_speech=lambda: _evict_whisper_for_tts(),
    holders=lambda: _text_holders(),
)

# ---------------------------------------------------------------- job store

_store_lock = threading.Lock()
_jobs: dict[str, dict] = {}
_order: list[str] = []              # newest first
_waiting = 0                        # how many requests are blocked on the GPU
# The one transcription (or `/v1` request) currently on the GPU, for the dashboard's live rate
# (2026-10-27). A worker thread publishes by **rebinding** this name to a fresh dict and the event-loop
# reader reads it once, so there is no lock and no torn read: check the comment on `_track` below.
_active: dict | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# CUDA-context recoveries (2026-10-30): a transcription found a dead context, dropped the model and loaded it
# again. Read by `/health`, so a worker that keeps healing itself is visible instead of silently slow. Only a
# transcription holding `_model_lock` writes it, and the reader takes one snapshot, so a rebind is enough — the
# same contract as `_active`.
_context_recoveries: dict = {"count": 0, "model": None, "reason": None, "at": None}


def _note_context_recovery(model_id: str, reason: str) -> None:
    """Record one recovery attempt (the retry's own failure still answers 500 and is logged as such)."""
    global _context_recoveries
    prev = _context_recoveries
    _context_recoveries = {"count": prev["count"] + 1, "model": model_id, "reason": reason, "at": _now()}


def _load_jobs() -> None:
    if not os.path.exists(JOBS_FILE):
        return
    try:
        with open(JOBS_FILE, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                jid = rec.get("id")
                if jid and jid not in _jobs:
                    _jobs[jid] = rec
                    _order.append(jid)
        _order.sort(key=lambda j: _jobs[j].get("created_at", ""), reverse=True)
        log.info("loaded %d job records", len(_jobs))
    except OSError as exc:
        log.warning("could not read %s: %s", JOBS_FILE, exc)


def _persist_all() -> None:
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        tmp = JOBS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            for jid in reversed(_order):          # oldest first
                fh.write(json.dumps(_jobs[jid], ensure_ascii=False) + "\n")
        os.replace(tmp, JOBS_FILE)
    except OSError as exc:
        log.warning("could not write %s: %s", JOBS_FILE, exc)


def _append_job(rec: dict) -> None:
    _jobs[rec["id"]] = rec
    _order.insert(0, rec["id"])
    while len(_order) > JOBS_MAX:                   # cap so the file cannot grow forever
        old = _order.pop()
        _jobs.pop(old, None)
    _persist_all()


def _append_job_locked(rec: dict) -> None:
    """`_append_job` under the store lock, so an async handler can run it off the event loop."""
    with _store_lock:
        _append_job(rec)


def _update_job(jid: str, **fields) -> dict:
    with _store_lock:
        rec = _jobs.get(jid)
        if rec is None:
            raise KeyError(jid)
        rec.update(fields)
        _persist_all()
        return rec


def _public(rec: dict, with_segments: bool = False) -> dict:
    out = {k: v for k, v in rec.items() if k != "segments"}
    if with_segments:
        out["segments"] = rec.get("segments", [])
    return out


# ---------------------------------------------------------------- in-flight snapshot
#
# The dashboard shows "● N× live" while a transcription runs and polls `/api/stats` at 2 Hz, so the live
# reading has to come from memory, not from a job record that is only written when the job ends.
#
# Concurrency: exactly one snapshot is alive at a time because every GPU path holds `_model_lock`. The
# producer (worker thread or `_run`'s own thread) **rebinds** `_active` to a freshly built dict and the
# consumer (`/api/stats`, on the event-loop threadpool) reads the module global once — no lock, and no
# half-updated snapshot is ever visible. An in-place `update()` would be safe in CPython but relies on that
# detail; rebinding is the contract, so keep it.
#
# Ownership: a path that publishes keeps the dict `_in_flight` returned and clears *that* one. Ownership
# changes hands the moment `_model_lock` is released — the queued job wakes and publishes its own
# `loading` — so an unconditional clear late in the finishing job's `finally` would blank the new job for
# the whole of its model load (F1, review 2026-10-27). `_track` is the exception: it only ever clears from
# inside the lock, where it is the current owner by construction.

_UNSET = object()


def _publish_active(state: dict | None, **fields) -> dict:
    """Publish a new snapshot built from `state` plus `fields`, and return it (never mutate in place)."""
    global _active
    snap = dict(state or {})
    snap.update(fields)
    _active = snap
    return snap


def _clear_active(expected=_UNSET) -> None:
    """Drop the snapshot: always with no argument, or only while it is still `expected`.

    Use `_clear_active(live)` — `live` being the dict `_in_flight` returned — from anything that runs
    *after* `_model_lock` is released. It is then a no-op once ownership has moved on, which is what keeps
    the next job's `loading` snapshot visible.
    """
    global _active
    if expected is _UNSET or _active is expected:
        _active = None


def _in_flight(**meta) -> dict:
    """Publish `phase="loading"` before the weights are touched, and return that snapshot as the owner ticket.

    The UI says "loading model" here, not a rate. Pass the returned dict to `_clear_active` on the way out.
    """
    return _publish_active(None, phase="loading", audio_s=None, done_s=0.0, sampled_at=None, **meta)


def _active_public() -> dict | None:
    """The documented `active` block of `/api/stats`, or None when the GPU is idle.

    One attribute read, so a publish landing mid-request cannot tear the dict. `elapsed_s` is measured from
    the moment GPU work started (`t0`, wall clock) and `speed` is `done_s / elapsed_s` — `null` until there
    is both a finished segment and a non-zero elapsed time, which is what makes the tile show
    "loading"/"starting" instead of a divide-by-zero rate.
    """
    snap = _active
    if not snap:
        return None
    started = snap.get("t0")
    elapsed = max(0.0, time.time() - float(started)) if started else 0.0
    done_s = float(snap.get("done_s") or 0.0)
    audio_s = snap.get("audio_s")
    return {
        "job_id": snap.get("job_id") or "",
        "source": snap.get("source") or "api",
        "model": snap.get("model") or "",
        "task": snap.get("task") or "transcribe",
        "phase": snap.get("phase") or "transcribing",
        "started_at": snap.get("started_at"),
        "audio_s": None if audio_s is None else round(float(audio_s), 3),
        "done_s": round(done_s, 3),
        "elapsed_s": round(elapsed, 2),
        "speed": round(done_s / elapsed, 2) if elapsed > 0 and done_s > 0 else None,
        "sampled_at": snap.get("sampled_at"),
    }


def _track(segments_iter, **meta):
    """Yield `segments_iter` while publishing the live progress into `_active` — a pure observer.

    First pull publishes `phase="transcribing"` with `audio_s=info.duration` (known as soon as
    `transcribe()` returns, before a segment is consumed). Every segment then stamps `done_s = seg.end`
    (monotonic: it only ever grows) and `sampled_at`, so a stalled stream is visible as a stale
    `sampled_at` rather than as a speed that keeps rising. `finally` clears the snapshot on **every** exit:
    normal end, an exception from the model, or the consumer being closed after a client disconnect.

    The segments themselves are passed through untouched and in order. This may never swallow, reorder or
    rewrap one: it observes what is being transcribed, it does not take part in it.
    """
    done_s = 0.0
    state = _publish_active(None, phase="transcribing", done_s=0.0, sampled_at=None, **meta)
    try:
        for seg in segments_iter:
            end = getattr(seg, "end", None)
            if end is not None:
                try:
                    done_s = max(done_s, float(end))
                except (TypeError, ValueError):        # a weird segment must never abort a transcription
                    pass
                else:
                    state = _publish_active(state, done_s=round(done_s, 3),
                                            sampled_at=round(time.time(), 3))
            yield seg
    finally:
        _clear_active()


# ---------------------------------------------------------------- model


def resolve_requested(requested: str) -> tuple[str, str | None]:
    """Request `model` -> (id to serve, note).

    Unknown names (Hermes and other OpenAI clients send `whisper-1`) fall back to the default and get a
    note so the job record shows what happened. A known model that is not on disk raises
    `models.NotInstalled` (404 `model_not_installed`), which only fails that request.
    """
    value = (requested or "").strip()
    model_id = models.resolve(value)
    note = None
    if model_id is None:
        if value:
            note = f"served by {DEFAULT_MODEL} (requested {value})"
        model_id = DEFAULT_MODEL
    if models.resolve(model_id) is not None and not models.present(model_id):
        raise models.NotInstalled(model_id)
    return model_id, note


def _transcribing() -> bool:
    """Some GPU work holds the lock or is queued for it (`_waiting` is the counter /api/system reports).

    Both halves are needed: `_waiting` is decremented the moment a request *acquires* the lock, so on its own
    it says "nobody is transcribing" for the whole of a real transcription — `/health` then offered
    `can_remove: true` mid-job (#48b's affordance lied). `Lock.locked()` is a non-blocking read of the OS
    state, safe on this Python. Never call this while *holding* `_model_lock`: it would see our own lock.
    """
    return _model_lock.locked() or _waiting > 0


def _remove_in_use_reason() -> str:
    """#48b copy, with this worker's own idle window (the default 5 reads exactly like the sheet)."""
    if CACHE.idle_unload_min is None:
        return "In use — idle unload is off (Never), so unload it first."
    return f"In use — it unloads after {CACHE.idle_unload_min:g} minutes idle."


# #48b/#48c copy: the app renders these sentences verbatim, so a platform difference is never UI logic.
REMOVE_JOB_RUNNING = "The GPU is transcribing — models can't be removed until the job finishes."
REMOVE_DOWNLOADING = "Wait for the download to finish."


def _remove_state(model_id: str, on_disk: int | None, loaded: set[str]) -> tuple[bool, str | None, str | None]:
    """`(can_remove, blocked code, the sentence to show)` for one model row (#48a–#48d).

    A row with nothing on disk and nothing arriving has nothing to remove (the app offers `Download`), so it
    carries no reason. The codes are the ones the design names — `in_use` / `transcribing` / `downloading` —
    and the sentence is the approved copy, so the console never has to map a platform to an action.
    `transcribing` wins over the row's own state: a running job greys the whole list with **one** line
    (48b Q2), not a different sentence per row.

    `on_disk` is the cache folder's bytes, **not** `present()`: a stale or partial `models--*` folder can hold
    GBs without ever being loadable, and it must still be removable (it used to be a 404, #48 follow-up).
    """
    downloading = DOWNLOAD.busy_with(model_id)
    if on_disk is None and not downloading:
        return False, None, None
    if _transcribing():
        return False, "transcribing", REMOVE_JOB_RUNNING
    if downloading:
        return False, "downloading", REMOVE_DOWNLOADING
    if model_id in loaded:
        return False, "in_use", _remove_in_use_reason()
    return True, None, None


def _models_info() -> list[dict]:
    """One row per known model for /health and /api/system: the native worker's shape, plus #48's four
    remove keys (`disk_mb`, `can_remove`, `remove_blocked_reason`, `remove_reason`) and P11's engine keys.

    `engine`/`languages`/`licence` are on every row (PARAKEET-PLAN §5: the app routes on them, and only a
    Parakeet row carries `provider`). `loaded` comes from `loaded_ids()` — a CPU Parakeet is resident
    without holding VRAM, so `loaded_models` (the card's list) would under-report it.
    """
    loaded = set(CACHE.loaded_ids())
    out = []
    for model_id in models.ids():
        resident = any(key in loaded for key in models.cache_ids(model_id))     # P11: `auto`'s CPU copy counts
        present = models.present(model_id)
        expected = models.size_bytes(model_id)
        on_disk = models.folder_bytes(model_id)          # the folder's real bytes, one walk, present or stale
        can_remove, blocked, reason = _remove_state(model_id, on_disk, loaded | ({model_id} if resident else set()))
        row = {
            "id": model_id,
            "name": models.name(model_id),
            "present": present,
            "loaded": resident,
            "size_bytes": on_disk if present and on_disk else expected,
            "default": model_id == DEFAULT_MODEL,
            "downloadable": models.downloadable(model_id),
            # #48: what a "Remove from disk" would delete, and why it may not right now
            "disk_mb": int(round(on_disk / modelcache.MB)) if on_disk is not None else None,
            "can_remove": can_remove,
            "remove_blocked_reason": blocked,
            "remove_reason": reason,
            # GS-2 (additive): what a load needs free (weights + CUDA context, the pre-flight's own figure) and
            # how long its last load took, so the app's GPU sharing decides and reports with real numbers
            "need_mb": CACHE.need_mb(model_id),
            "last_load_ms": CACHE.last_load_ms(model_id),
            # P11 (additive): which engine runs this model, in which languages, under which licence.
            # `languages: null` means "unrestricted" (every Whisper model); `["en"]` is English only.
            "engine": models.engine(model_id),
            "languages": list(models.languages(model_id) or []) or None,
            "licence": models.licence(model_id),
            # #68 (additive): False = the vocabulary prompt is not sent to this model (the worker drops it too)
            "promptable": models.promptable(model_id),
            # #68 (additive): this model is made on this worker by a CPU conversion after its download
            "converted": models.source(model_id) is not None,
            # #68 (additive): a verified download is kept and only needs converting (`POST /download/convert`)
            "convertible": models.source_convertible(model_id),
        }
        if row["engine"] == "parakeet":
            provider = models.parakeet_provider()
            row["provider"] = provider                        # "cuda" | "cpu" | "auto" (P11 S1c)
            # The app plans with these instead of hard-coding them: the VRAM a long clip needs and where
            # "long" starts, and (auto only) the length up to which a clip runs on the CPU copy.
            row["need_mb_long"] = modelcache.PARAKEET_LONG_MB
            row["long_audio_s"] = int(modelcache.PARAKEET_LONG_AUDIO_S)
            row["cpu_max_audio_s"] = models.parakeet_cpu_max_s() if provider == "auto" else None
        out.append(row)
    return out


LANGUAGE_NAMES = {"en": "English", "ar": "Arabic"}


def _row_language(served: str, language: str) -> str:
    """The language a request runs in: what was asked, except that a single-language row (Parakeet: `en`, the
    Arabic-dialect Turbo: `ar`) turns an empty or `auto` request into its own language, so no detection runs."""
    code = (language or "").strip().lower()
    only = models.languages(served)
    if only and len(only) == 1 and code in ("", "auto"):
        return only[0]
    return code


def _row_prompt(served: str, prompt: str) -> str:
    """The `initial_prompt` to send: none to a row that is not `promptable` (#68, owner: vocabulary off)."""
    return (prompt or "") if models.promptable(served) else ""


def _engine_refusal(served: str, language: str, task: str, translating: bool) -> JSONResponse | None:
    """`400` for a request the chosen engine or model cannot serve, or None when it can.

    A row with `languages` (Parakeet: English; the Arabic-dialect Turbo, #68: Arabic; Cohere Transcribe 2: 14)
    transcribes only those: any other code is `language_unsupported`, and an empty/`auto` one becomes the row's
    language (`_row_language`) — except Cohere, which has several and answers `language_required`. None has a
    translate task (Parakeet, PARAKEET-PLAN §4.2; the Arabic Turbo, #68; Cohere):
    `task_unsupported` for `/v1/audio/translations` or `task=translate`. The app routes the other languages and the translate chord
    to a Whisper model; this worker is the backstop, so the answer is explicit instead of a transcript in the
    wrong language. The code rides in `error.code` (this route's OpenAI error shape) **and** at the top level,
    so a client that reads either finds it. Called before `file.read()`: a refused request never touches the disk.
    """
    only = models.languages(served)
    if models.engine(served) != "parakeet" and not only:
        return None

    def _refuse(code: str, message: str) -> JSONResponse:
        return JSONResponse({"error": {"message": message, "type": "invalid_request_error", "code": code},
                             "code": code, "model": served}, status_code=400)

    if only and (translating or (task or "").strip().lower() == "translate"):
        # Parakeet has no translate task; the Arabic-dialect Turbo was trained on transcription only (#68).
        names = " / ".join(LANGUAGE_NAMES.get(c, c) for c in only)
        return _refuse("task_unsupported",
                       f"{models.name(served)} is {names} only and cannot translate; use a Whisper model")
    if models.engine(served) == "cohere" and (language or "").strip().lower() in ("", "auto"):
        # Cohere does not detect the language (and a wrong guess is a wrong-script transcript): the caller names it.
        return _refuse("language_required", "Cohere Transcribe 2 needs the language (ar, en, …)")
    code = _row_language(served, language)
    if only and code not in ("", *only):
        names = " / ".join(LANGUAGE_NAMES.get(c, c) for c in only)
        return _refuse("language_unsupported",
                       f"{models.name(served)} is {names} only (language={code} was requested)")
    return None


def _model_not_installed(exc: models.NotInstalled) -> JSONResponse:
    """OpenAI-shaped 404; the app looks for the `model_not_installed: <id>` string."""
    return JSONResponse(
        {"error": {"message": str(exc), "type": "invalid_request_error", "code": "model_not_installed"}},
        status_code=404,
    )


def _lock_for(model_id: str) -> threading.Lock:
    """The lock that owns this model's inference.

    CPU Parakeet (`models.runs_on_cpu`) has its own lock and never takes the GPU's: an English command must
    not queue behind a meeting chunk. Everything else — Whisper, and Parakeet on the CUDA provider — is GPU
    work and serialises on `_model_lock`.
    """
    return _parakeet_lock if models.runs_on_cpu(model_id) else _model_lock


@contextlib.contextmanager
def _locks_held(model_id: str, timeout: float):
    """Hold every lock a model's cache keys use (GPU first, then the CPU one), or yield False after `timeout`.

    A plain model has one key and one lock; Parakeet under `auto` also has a CPU copy behind
    `_parakeet_lock`, and removing or unloading the model has to wait for a request on either.
    """
    wanted = []
    for key in models.cache_ids(model_id):
        lock = _lock_for(key)
        if lock not in wanted:
            wanted.append(lock)
    wanted.sort(key=lambda lk: lk is _parakeet_lock)            # a fixed order: GPU lock before the CPU one
    taken = []
    deadline = time.monotonic() + max(0.0, timeout)          # one budget for all the locks, not one each
    try:
        for lock in wanted:
            if not lock.acquire(timeout=max(0.0, deadline - time.monotonic())):
                yield False
                return
            taken.append(lock)
        yield True
    finally:
        for lock in reversed(taken):
            lock.release()


def _acquire(model_id: str, audio_s: float | None = None) -> tuple[object, bool]:
    """The loaded model for a transcription, handing the card over from the other models first.

    Caller holds `_lock_for(model_id)`. The order the owner asked for (2026-10-30):
    **the TTS child first** (`_evict_tts_for_transcription_if_short`: ~3 GB left behind by a reply, and the
    next `/tts/speak` loads it again — only when this transcription would not fit), then the clean-up model
    (`_evict_text_for_transcription`, as today), then `ModelCache`'s VRAM pre-flight, which answers the honest
    507 when the card is still short.

    The text-model eviction stays **unconditional**: a resident clean-up model is never worth a `vram_insufficient`
    (2026-10-26 owner bug) and its `evicted_text_model` flag rides along in the response. Defensive: `ModelCache`'s
    pre-flight holds the same callback, so an entry point that forgot this call still cannot OOM because of the
    sibling. A CPU model needs no VRAM at all, so it neither evicts anything nor reports an eviction. Returns
    `(model, evicted_text_model)`; the flag is per request. `audio_s` is the clip's length when it is known
    before the load (Parakeet long audio).
    """
    if models.runs_on_cpu(model_id):
        return CACHE.acquire(model_id), False
    before = TEXT_RUNTIME.evictions_for_transcription
    _evict_tts_for_transcription_if_short(model_id, audio_s)
    _evict_text_for_transcription()
    model = CACHE.acquire(model_id, audio_s=audio_s)
    return model, TEXT_RUNTIME.evictions_for_transcription > before


def _vram_insufficient(exc: VRAMInsufficient) -> JSONResponse:
    return JSONResponse(exc.payload(), status_code=507)


# A CUDA context that has died (2026-10-30): the process still answers, but every transcription on that model
# fails with `cudaErrorInvalidDevice: invalid device ordinal` (or ctranslate2's `CUDA failed with error …`), and
# freeing memory does not heal it — only a fresh model/process does. These are the live failure's own words;
# `VRAMInsufficient` never matches them, so a genuine 507 keeps its mapping.
_DEAD_CONTEXT_MARKERS = ("cudaerrorinvaliddevice", "invalid device ordinal", "cuda failed with error")


def _is_dead_cuda_context(exc: BaseException) -> bool:
    """True when `exc` means the model's CUDA context is gone, not that the card is full."""
    text = f"{type(exc).__name__}: {exc}".lower()
    return any(marker in text for marker in _DEAD_CONTEXT_MARKERS)


def _top_language_probs(info, n: int = 5) -> dict:
    """The `n` most likely languages of a detection as `{code: probability}`, best first.

    faster-whisper only fills `all_language_probs` when it detected the language itself (no language was
    given); an explicit language, or an engine without detection (Parakeet), yields `{}`.
    """
    rows = getattr(info, "all_language_probs", None) or []
    try:
        top = sorted(((str(code), float(p)) for code, p in rows), key=lambda r: -r[1])[:n]
    except (TypeError, ValueError):
        return {}
    return {code: round(p, 4) for code, p in top}


def _transcribe_call(wm, engine: str, path: str, language: str, task: str, temp_val, prompt: str,
                     words: bool = False):
    """`wm.transcribe(...)` with this worker's decode settings: the one place the two engines differ.

    Kept apart from `_infer` so the retry after a dead CUDA context repeats *exactly* the same call.
    """
    if engine == "parakeet":
        # English only, no prompt, no translate: `_parakeet_refusal` has already answered 400 for anything
        # else, and the engine swallows the kwargs it cannot use by design.
        return wm.transcribe(path)
    if engine == "cohere":
        # `_engine_refusal` has already required one of its 14 languages and refused translate; no prompt.
        return wm.transcribe(path, language=(language or "").strip().lower())
    temp_kwargs = {"temperature": temp_val} if temp_val is not None else {}
    return wm.transcribe(
        path,
        language=(language or None),
        task=task,
        beam_size=BEAM,
        **temp_kwargs,
        initial_prompt=(prompt or None),
        vad_filter=VAD,
        vad_parameters={"min_silence_duration_ms": 500},
        condition_on_previous_text=False,
        compression_ratio_threshold=2.4,
        log_prob_threshold=-1.0,
        no_speech_threshold=0.6,
        word_timestamps=words,
    )


def _recover_dead_context(model_id: str, reason: str, audio_s: float | None,
                          evicted_text: bool) -> tuple[object, bool] | None:
    """Drop a model whose CUDA context died and load it again through the normal path, for one retry.

    Caller holds `_lock_for(model_id)` (the same lock the transcription took) and has already dropped its own
    reference to the dead model. Returns `(model, evicted_text_model)` for the retry, or **None** when this
    process does not have that model resident — a model we did not load is never touched, and the caller
    re-raises the original error.

    `CACHE.unload` and `_acquire` are the helpers the request path already uses, and neither acquires a lock,
    so this cannot deadlock: the reload goes through the VRAM pre-flight and publishes `_load_ms` /
    `loaded_models` exactly as a first load does.
    """
    if not CACHE.is_loaded(model_id):
        return None
    log.warning("cuda context lost on %s (%s); dropping the model and loading it again for one retry",
                model_id, reason)
    CACHE.unload(model_id, "cuda context lost (invalid device ordinal)")
    wm, evicted_again = _acquire(model_id, audio_s=audio_s)
    _note_context_recovery(model_id, reason)
    return wm, evicted_text or evicted_again


# ---------------------------------------------------------------- formatting


def _fmt_ts(seconds: float, sep: str = ",") -> str:
    ms = int(round(seconds * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def _srt(segments) -> str:
    out = []
    for i, seg in enumerate(segments, 1):
        out.append(f"{i}\n{_fmt_ts(seg['start'])} --> {_fmt_ts(seg['end'])}\n{seg['text']}\n")
    return "\n".join(out)


def _vtt(segments) -> str:
    out = ["WEBVTT\n"]
    for seg in segments:
        out.append(f"{_fmt_ts(seg['start'], '.')} --> {_fmt_ts(seg['end'], '.')}\n{seg['text']}\n")
    return "\n".join(out)


def _run(job_id: str, path: str, language: str, task: str, prompt: str, temperature: str):
    """Transcribe one file. Runs on a worker thread; the GPU lock serialises callers."""
    global _waiting
    _waiting += 1
    queued = True
    live = None                         # our `active` snapshot once published; see `_clear_active`
    try:
        _update_job(job_id, status="queued")
        temp_val = None
        try:
            if temperature not in ("", None) and float(temperature) > 0:
                temp_val = [float(temperature)]
        except (TypeError, ValueError):
            temp_val = None

        with _model_lock:
            _waiting -= 1
            queued = False
            started_at = _now()
            _update_job(job_id, status="running", started_at=started_at)
            t0 = time.time()
            kind = "translate" if task == "translate" else "transcribe"
            meta = {"job_id": job_id, "source": "job", "model": DEFAULT_MODEL, "task": kind,
                    "t0": t0, "started_at": started_at}
            live = _in_flight(**meta)       # the dashboard shows "loading model" until segments arrive
            wm, evicted_text = _acquire(DEFAULT_MODEL)
            language, prompt = _row_language(DEFAULT_MODEL, language), _row_prompt(DEFAULT_MODEL, prompt)
            try:
                temp_kwargs = {"temperature": temp_val} if temp_val is not None else {}
                segments_iter, info = wm.transcribe(
                    path,
                    language=(language or None),
                    task=kind,
                    beam_size=BEAM,
                    **temp_kwargs,
                    initial_prompt=(prompt or None),
                    vad_filter=VAD,
                    vad_parameters={"min_silence_duration_ms": 500},
                    condition_on_previous_text=False,
                    compression_ratio_threshold=2.4,
                    log_prob_threshold=-1.0,
                    no_speech_threshold=0.6,
                )
                segments = [
                    {"id": i, "start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip()}
                    for i, s in enumerate(_track(segments_iter, audio_s=info.duration, **meta))
                ]
                elapsed = time.time() - t0
            finally:
                # The idle time counts from the end of the job (MI), a failed one too: otherwise a long job
                # that raises looks idle since its start and the timer unloads the model at once (W2).
                CACHE.touch(DEFAULT_MODEL)
            if CACHE.effective_idle_min() == 0:
                CACHE.unload(DEFAULT_MODEL, "idle_unload_min=0")

        text = " ".join(s["text"] for s in segments).strip()
        _update_job(
            job_id,
            status="done",
            finished_at=_now(),
            duration_s=round(info.duration, 3),
            processing_s=round(elapsed, 2),
            speed=round(info.duration / elapsed, 1) if elapsed else 0.0,
            language=info.language,
            language_probability=round(info.language_probability, 3),
            segments=segments,
            text=text,
            segment_count=len(segments),
            evicted_text_model=bool(evicted_text),
        )
        log.info(
            "job %s ok dur=%.1fs lang=%s segs=%d in %.1fs (%.1fx) model=%s",
            job_id, info.duration, info.language, len(segments), elapsed,
            (info.duration / elapsed) if elapsed else 0, DEFAULT_MODEL,
        )
    except Exception as exc:  # noqa: BLE001
        log.exception("job %s failed", job_id)
        try:
            _update_job(job_id, status="failed", finished_at=_now(), error=str(exc))
        except KeyError:
            pass
    finally:
        # Only our own snapshot: the queued job may already own `_active` by now (we released the lock
        # before finishing the record), and its `loading` must survive (F1).
        _clear_active(live)
        if queued:
            _waiting -= 1
        try:
            os.unlink(path)
        except OSError:
            pass


# ---------------------------------------------------------------- system info

_sys_cache = {"at": 0.0, "data": {}}


def _gpu() -> dict:
    exe = shutil.which("nvidia-smi") or "/usr/bin/nvidia-smi"
    try:
        out = subprocess.run(
            [exe, "--query-gpu=name,memory.used,memory.total,memory.free,utilization.gpu,temperature.gpu",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=4, check=True,
        ).stdout.strip().splitlines()[0]
        name, used, total, free, util, temp = [p.strip() for p in out.split(",")]
        return {
            "gpu": name,
            "vram_used_mb": int(float(used)),
            "vram_total_mb": int(float(total)),
            "vram_free_mb": int(float(free)),
            "util_pct": int(float(util)),
            "temp_c": int(float(temp)),
        }
    except Exception:  # noqa: BLE001
        return {"gpu": None, "vram_used_mb": None, "vram_total_mb": None, "vram_free_mb": None,
                "util_pct": None, "temp_c": None}


def _sys_block(fresh: bool = False) -> tuple[dict, float | None]:
    """(GPU block, when it was sampled) — cached for 3 s because nvidia-smi is not free and /health is polled.

    `fresh=True` samples now and ignores the cache. A caller that is about to **decide** whether a model fits
    must not act on a figure that is seconds old: on 2026-10-30 a stale `vram_free_mb` made the console believe
    the card had room, it skipped freeing the worker's speech child, and LM Studio failed the load with
    "Failed to load model". The two values are returned together so a reader can never pair a block with the
    wrong age.
    """
    if not fresh and time.time() - _sys_cache["at"] <= 3 and _sys_cache["data"]:
        return _sys_cache["data"], _sys_cache["at"]
    data = _gpu()
    _sys_cache["data"] = data
    _sys_cache["at"] = time.time()
    return data, _sys_cache["at"]


_ours_cache = {"at": 0.0, "mb": None}


def _ours_vram_mb(fresh: bool = False) -> int | None:
    """MB the compute apps visible to this container hold (`nvidia-smi --query-compute-apps`), or None.

    The host's other processes (the desktop) are invisible in a container, so `vram_used_mb` minus this is the
    memory that was never ours (BUG-11). Cached 3 s like the GPU block; never raises."""
    if not fresh and time.time() - _ours_cache["at"] <= 3:
        return _ours_cache["mb"]
    exe = shutil.which("nvidia-smi") or "/usr/bin/nvidia-smi"
    mb = None
    try:
        out = subprocess.run([exe, "--query-compute-apps=used_memory", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=4, check=True).stdout
        vals = [int(float(line)) for line in out.splitlines() if line.strip() not in ("", "[N/A]")]
        mb = sum(vals) if vals else None      # no compute apps listed (typical in a container): unknown, not 0
    except Exception:  # noqa: BLE001 - no driver / odd output: the split is just unknown
        mb = None
    _ours_cache["at"], _ours_cache["mb"] = time.time(), mb
    return mb


def _vram_split(gpu: dict, fresh: bool = False) -> dict:
    """Additive `/health` figures: `vram_foreign_mb` (used minus our compute apps: the desktop, other
    containers) and `vram_reserved_mb` (total - used - free: driver/firmware reserve). Null when unknown."""
    used, total, free = gpu.get("vram_used_mb"), gpu.get("vram_total_mb"), gpu.get("vram_free_mb")
    if used is None or total is None or free is None:
        return {"vram_foreign_mb": None, "vram_reserved_mb": None}
    ours = _ours_vram_mb(fresh)
    return {"vram_foreign_mb": None if ours is None else max(0, int(used) - ours),
            "vram_reserved_mb": max(0, int(total) - int(used) - int(free))}


def _sys(fresh: bool = False) -> dict:
    """The GPU block; see `_sys_block` (this is the block-only form the existing callers use)."""
    return _sys_block(fresh=fresh)[0]


# ---------------------------------------------------------------- built-in text model (#44)


def _whisper_sizes() -> tuple[int | None, int | None, int | None]:
    """(resident MB, worst installed MB, worst need MB) for Whisper, or Nones when nothing is installed.

    - `resident`: the weights of the model that is loaded **right now** — what a swap would give back at
      this moment (the card's "Whisper gives back 1.5 GB" sentence).
    - `worst`: the weights of the **largest installed** model. The band is decided from this one so the
      card does not flip between bands depending on which model happens to be resident (owner: no
      flicker), and `large-v3` being installed can never make the owner's 8 GB card say "Not available".
    - `need`: the largest model's `ModelCache.need_mb()` (weights + CUDA context), the 507 pre-flight
      figure, not what a swap releases.
    """
    # Whisper only (P11): Parakeet is not part of the clean-up model's swap band — it is not a Whisper
    # model whose weights a swap gives back, and counting its 2.5 GB would move the band's thresholds.
    installed = [mid for mid in models.ids()
                 if models.engine(mid) == "whisper" and models.present(mid)]
    if not installed:
        return None, None, None
    worst = max(installed, key=lambda mid: models.weights_bytes(mid) or 0)
    live = [mid for mid in CACHE.stats()["loaded_models"] if models.present(mid)]
    resident = max((int((models.weights_bytes(mid) or 0) / textmodels.MB) for mid in live), default=None)
    return resident, int((models.weights_bytes(worst) or 0) / textmodels.MB), CACHE.need_mb(worst)


# Last card we could read, so a single timed-out `nvidia-smi` (it has a 4 s timeout and the worker polls
# /health while the GPU is busy) cannot flip the band to "unknown" and disable Built-in mid-session.
_last_card: dict = {"total_mb": None, "gpu_name": None}
# The same for the free figure: a busy card makes `nvidia-smi` time out, and loading a GGUF blind can abort
# the process (a ggml allocation failure is not a catchable exception), so a `swap` card refuses instead.
_last_free: dict = {"free_mb": None}


def _card(info: dict) -> tuple[int | None, str | None]:
    """This card's total memory (MB) and name, falling back to the last value that was readable."""
    free = info.get("vram_free_mb")
    if free is not None:
        _last_free["free_mb"] = int(free)
    total = info.get("vram_total_mb")
    if total:
        _last_card.update(total_mb=int(total), gpu_name=info.get("gpu"))
        return int(total), info.get("gpu")
    return _last_card["total_mb"], _last_card["gpu_name"] or info.get("gpu")


def _free_vram(tight: bool) -> int | None:
    """Free VRAM in MB: `nvidia-smi` now, else the last readable figure (`None` when it never was).

    `tight` means only a card with room may use the remembered figure: an `off`/`swap`/`unknown` card may
    not load blind, because a ggml allocation failure is `abort()`, not a catchable exception, so the
    worker would die instead of answering 507.
    """
    fresh = modelcache.free_vram_mb()
    if fresh is not None:
        _last_free["free_mb"] = int(fresh)
        return int(fresh)
    if tight:
        return None
    return _last_free["free_mb"]


def _context_model(raw) -> str | None:
    """`/text/context`'s optional `model` -> a registry id, or None when this worker does not know it.

    `textmodels.resolve` first (the shared aliases: keys, labels, ids, the retired 2.5 names), then the id or
    the row `key` as typed, and finally a bare size (`9b`) for the one non-experimental row of that size — a
    script may type `9b` where the console sends the row's key (`3.5-9b`, which wins over the 3.8 distill).
    """
    resolved = textmodels.resolve(raw)
    if resolved in textmodels.registry():
        return resolved
    if not isinstance(raw, str):
        return None
    value = raw.strip().lower()
    for known in textmodels.registry().values():
        if value in (known.id.lower(), known.key.lower()):
            return known.id
    if value.endswith("b") and value[:-1].isdigit():
        rows = [known for known in textmodels.registry().values()
                if known.key.lower().endswith(f"-{value}")]
        preferred = [known for known in rows if not known.experimental]
        rows = preferred or rows
        return rows[0].id if len(rows) == 1 else None
    return None


def _text_model(fitting_for: str | None = None) -> dict:
    """The additive `text_model` block in /health and /api/system (design #44a–c).

    The **worker** owns the thresholds; the app only renders `band`/`reason`, so two copies of the
    numbers can never disagree. `supported` stays false until stage 2 registers `POST /text/generate`
    (`textruntime.WIRED`), because offering Built-in before it can answer would be a dead button.

    `fitting_for` is a registry id whose `max_fitting_n_ctx` this block should publish instead of the default
    row's (#47: `/text/context` named a model, so "how far could this card go" must answer for that one).
    """
    info = _sys()
    total, gpu_name = _card(info)
    resident_mb, worst_mb, worst_need = _whisper_sizes()
    stats = TEXT_RUNTIME.stats()
    n_ctx = TEXT_RUNTIME.n_ctx
    p = textmodels.policy(total, worst_mb, mem_kind="vram", n_ctx=n_ctx)
    orphans = TEXT_RUNTIME.orphan_pids()          # untracked text children still holding the card (BUG-11)
    download = TEXT_DOWNLOAD.snapshot()          # status/bytes/total/error, live bytes while running
    free_mb = info.get("vram_free_mb")
    # What a bigger context could actually use on this card, for the console's Context row (#47g): the free
    # figure this block publishes, plus the Whisper weights a swap would give back when the band's default
    # really unloads it. None when the free figure could not be read — the card then says "can't be sized"
    # rather than extrapolating from a guess.
    available_mb = None if free_mb is None else int(free_mb) + (
        int(resident_mb or 0) if p["unload_default"] else 0)
    rows = textmodels.models_info(total, [stats["model"]] if stats["model"] else [],
                                 download, worst_mb, n_ctx)
    # The reason the card shows when no row is Suggested (`None` when one is): read back from the chips that
    # were just decided, so the sentence and the list can never disagree about this card.
    suggested_reason = (None if any(row["suggested"] for row in rows)
                        else textmodels.suggestion(rows, total)[1])
    return {
        "supported": TEXT_RUNTIME.ready(),
        "band": p["band"],
        "reason": p["reason"],
        "mem_kind": p["mem_kind"],
        "gpu_name": gpu_name,
        "total_mb": p["total_mb"],
        "free_mb": free_mb,
        "used_mb": info.get("vram_used_mb"),
        "min_total_mb": p["min_total_mb"],
        "tight_total_mb": p["tight_total_mb"],
        "large_total_mb": p["large_total_mb"],
        "headroom_mb": p["headroom_mb"],
        "need_mb": p["need_mb"],
        "n_ctx": n_ctx,
        # The accepted range for a custom context (#47g): whole 256-token blocks from 8K to 64K. The presets
        # in `context_options` stay the quick picks; these three are what tells the card what it may type.
        "n_ctx_min": textmodels.N_CTX_MIN,
        "n_ctx_max": textmodels.N_CTX_MAX,
        "n_ctx_step": textmodels.N_CTX_STEP,
        "max_fitting_n_ctx": textmodels.max_fitting_n_ctx(fitting_for or textmodels.default_id(),
                                                          available_mb),
        # The longest `user` this worker accepts at the active context with an empty system prompt (the
        # hard bound: past it is 413) and the smaller figure the console should batch to, which still
        # leaves the `1024 + len // 2` reply the app asks for. Both shrink by half a character per
        # character of `system`.
        "max_input_chars": textruntime.max_user_chars("", n_ctx),
        "safe_batch_chars": textruntime.safe_input_chars("", n_ctx),
        # The context choices with their KV-cache cost, so the card can show "16K · +0.6 GB".
        "context_options": textmodels.context_options(textmodels.default_id(), n_ctx),
        "whisper_mb": resident_mb,               # what a swap releases right now
        "whisper_worst_mb": p["whisper_worst_mb"],   # what the band was decided from (largest installed)
        "whisper_need_mb": worst_need,
        "runtime": TEXT_RUNTIME.info(),
        "model": textmodels.default_id(),
        "models": rows,
        # Why no model is Suggested on this card (the smallest card that could run one, or "unknown
        # memory"); None when a row carries the chip. `models_info` publishes that row first.
        "suggested_reason": suggested_reason,
        # #49: the custom-model caps and budget (additive). Its `models` counts the entries in the list;
        # the rows themselves are in `models` above, added after every built-in row.
        "custom": textcustom.custom_block(),
        "models_root": str(textmodels.root()),
        "download": download,
        # `loaded` stays the tracked model's id (the app's pill compares it to a row id); an untracked child
        # holding the card is reported in `orphans`, and the next unload/eviction/load SIGKILLs it
        "loaded": stats["model"],
        "pid": TEXT_RUNTIME.child_pid(),
        "orphans": orphans,
        "evicted_whisper": stats["evicted_whisper"],
        # the swap's other direction (2026-10-26): the last transcription dropped this model, and when
        "evicted_for_transcription": stats["evicted_for_transcription"],
        "evicted_for_transcription_at": stats["evicted_for_transcription_at"],
        # what a clean-up would do right now; the saved setting belongs to the app and arrives per
        # request in stage 2, so until then the band's default is the effective value
        "unload_whisper": p["unload_default"],
        "unload_default": p["unload_default"],
    }


@app.get("/api/system")
def api_system(fresh: int = 0):
    stats = CACHE.stats()
    with _store_lock:
        waiting = _waiting
    gpu, gpu_at = _sys_block(fresh=bool(fresh))     # `?fresh=1`: sample now, never the ≤3 s cache
    return {
        "status": "ok",
        "model": DEFAULT_MODEL,
        "device": DEVICE,
        "compute_type": COMPUTE,
        "beam": BEAM,
        "vad": VAD,
        "loaded": bool(stats["loaded_models"]),
        "uptime_s": round(time.time() - STARTED_AT, 1),
        "queue": max(waiting, 0),
        "max_upload_mb": MAX_UPLOAD_MB,
        "jobs_retained": len(_order),
        "models": _models_info(),
        "loaded_models": stats["loaded_models"],
        "max_loaded": stats["max_loaded"],
        "idle_unload_min": stats["idle_unload_min"],
        "models_root": models.MODELS_ROOT,
        "download": DOWNLOAD.snapshot(),
        "text_model": _text_model(),        # #44: additive; every existing key above is unchanged
        **gpu,
        "vram_sampled_at": gpu_at if gpu.get("vram_free_mb") is not None else None,
    }


@app.get("/api/stats")
def api_stats(request: Request):
    """KPI strip, chart series and the live in-flight reading for the dashboard (polled at 2 Hz).

    Declared `def` on purpose: Starlette runs a sync handler in its threadpool, so anything slow here stalls
    only this route, never the event loop (`/health` keeps answering mid-load).

    Cost discipline — every source here is an in-memory read: the job store under `_store_lock`, `_active`,
    `CACHE.stats()` (its own small `_meta` lock, never `_model_lock`) and the **last cached** GPU block.
    This route must never call `_sys()`/`_gpu()` (a cold `nvidia-smi` can take seconds on a busy card,
    longer than the dashboard's 4 s abort budget, so three misses would flip the page to "Unreachable" mid
    transcription) and never `_models_info()` (walks the models folder). It **never refreshes** the cache
    either: `/api/system`, `/health` and the text routes (`/text/generate`, `/text/download`) refill it
    through `_sys()`, and the app polls `/health`, so the block is normally only a few seconds old.
    `gpu_sampled_at` carries the real sample time so a stale tile can be dimmed rather than trusted (F2/Q1,
    review 2026-10-27).
    """
    today = datetime.now().astimezone().date().isoformat()
    # The cached GPU block and its sample time, read once so the two keys cannot disagree (a fill writes the
    # block first and the time second, so this can only under-report the age by one sample).
    gpu, gpu_at = _sys_cache["data"], _sys_cache["at"]
    # A plain int read: `_waiting` is written under `_model_lock`, and neither that lock nor `_store_lock`
    # is needed to read it (same reasoning as `_transcribing()`). A tick-stale count is fine; taking the GPU
    # lock here would park a 2 Hz poll behind a whole transcription.
    waiting = _waiting
    with _store_lock:
        recs = [_jobs[j] for j in _order]
    done = [r for r in recs if r.get("status") == "done"]
    today_recs = [r for r in recs if (r.get("created_at") or "").startswith(today)]
    today_done = [r for r in today_recs if r.get("status") == "done"]
    recent = done[:7]
    speeds = sorted(r.get("speed") or 0 for r in recent)
    median = speeds[len(speeds) // 2] if speeds else 0
    series = list(reversed(done[:SERIES_MAX]))
    return {
        "jobs_today": len(today_recs),
        "audio_s_today": round(sum(r.get("duration_s") or 0 for r in today_done), 1),
        "failed_today": len([r for r in today_recs if r.get("status") == "failed"]),
        "median_speed": median,
        "peak_speed": round(max(speeds), 1) if speeds else 0,
        "jobs_total": len(recs),
        "series": [
            {
                "t": r.get("created_at"),
                "speed": r.get("speed") or 0,
                "audio_s": r.get("duration_s") or 0,
                "name": r.get("filename"),
            }
            for r in series
        ],
        # ---- additive (2026-10-27): the dashboard's live tiles. Every key above is unchanged. ----
        # `active` is null when the GPU is idle, `phase`/"loading" while a model loads, and `speed` is
        # done_s/elapsed_s from real segment ends — so the "● N× live" tile ticks honestly at 2 Hz.
        "active": _active_public(),
        # The GPU block some other route last cached, never a fresh sample: see the docstring (F2). Its sample
        # time rides along so the page can dim a tile that went stale (Q1).
        "gpu": dict(gpu) if gpu else None,
        "gpu_sampled_at": gpu_at if gpu else None,
        "loaded_models": CACHE.stats()["loaded_models"],
        "queue": max(waiting, 0),
        "uptime_s": round(time.time() - STARTED_AT, 1),
        # Additive (2026-10-27): this request was authenticated by the app-issued session cookie, not a token,
        # so the page can say "Signed in" instead of "No token required". False for every token/none request.
        "session": bool(getattr(request.state, "dashboard_session", None)),
    }


# ---------------------------------------------------------------- off-loop helpers


def _write_file(path: str, data: bytes) -> None:
    """Spill an upload to disk. Blocking, so async handlers run it with `asyncio.to_thread`."""
    with open(path, "wb") as fh:
        fh.write(data)


def _infer(served: str, path: str, language: str, task: str, prompt: str, temp_val, job_id: str = "",
           words: bool = False):
    """Load the model and transcribe one file: the blocking half of the OpenAI path.

    Runs on a worker thread (`asyncio.to_thread`), never on the event loop, so `/health`, `/api/system`
    and `/v1/models` keep answering while a model loads or the GPU is busy. `_waiting` counts the
    requests blocked on the GPU and `path` is removed here, so both still happen if the client
    disconnects and the awaiting request is cancelled.

    `job_id` is the record the endpoint already created, so the dashboard's live reading names the run it
    belongs to. The in-flight snapshot (`_active`, `source="api"`) is published from here on the same shape
    as `_run`'s, and cleared in `finally` even when the request is abandoned.

    Returns `(segments, info, elapsed_s, evicted_text_model)`; raises `VRAMInsufficient` (507),
    `models.NotInstalled` (404) and anything the loader/transcriber raises.

    A transcription whose model's CUDA context has died is retried **once** after the model is dropped and
    loaded again (`_recover_dead_context`); a second failure raises exactly what it raised, so the endpoint's
    mapping (507 for a real `vram_insufficient`, 500 otherwise) is unchanged.
    """
    global _waiting
    engine = models.engine(served)
    language, prompt = _row_language(served, language), _row_prompt(served, prompt)    # #68: ar default, no prompt
    # Parakeet under `auto` (P11 S1c) picks its session by the clip's length: up to `PARAKEET_CPU_MAX_S` the
    # CPU copy (own cache key, own lock), longer the GPU one. `served` stays the public id (meta, response);
    # `key` is what the cache, the lock and the idle clock see.
    key = served
    audio_s = None
    if engine == "parakeet" and (models.parakeet_provider() == "auto" or not models.runs_on_cpu(served)):
        # Parakeet plans its VRAM by the clip's length: a 900 s chunk needs 5,450 MB where a command needs
        # 3,800 (L1), and a wrong guess is either a needless eviction or an OOM. An unreadable duration is
        # planned as the long case (and is never sent to the CPU) — the honest 507 beats letting CUDA abort.
        audio_s = parakeet.audio_seconds(path)
        if audio_s is None:
            audio_s = modelcache.PARAKEET_LONG_AUDIO_S + 1
        key = models.route(served, audio_s)
    # A CPU model holds RAM, not the card: it never waits behind a Whisper chunk and is not part of the GPU
    # queue, so it neither counts in `_waiting` nor holds `_model_lock` (P11 S1a).
    gpu = not models.runs_on_cpu(key)
    if not gpu:
        audio_s = None
    if gpu:
        _waiting += 1
    queued = gpu
    t0 = time.time()
    live = None                         # our `active` snapshot once published; see `_clear_active`
    try:
        with _lock_for(key):
            if queued:
                _waiting -= 1
                queued = False
            kind = "translate" if task == "translate" else "transcribe"
            meta = {"job_id": job_id, "source": "api", "model": served, "task": kind,
                    "t0": t0, "started_at": _now()}
            live = _in_flight(**meta)       # the dashboard shows "loading model" until segments arrive
            wm, evicted_text = _acquire(key, audio_s=audio_s)
            try:
                for attempt in (0, 1):
                    try:
                        segments_iter, info = _transcribe_call(
                            wm, engine, path, language, kind, temp_val, prompt, words
                        )
                        segments = list(_track(segments_iter, audio_s=info.duration, **meta))
                        break
                    except Exception as exc:  # noqa: BLE001 - anything that is not a dead context is re-raised
                        # One retry per request: a dead context is not a VRAM problem, and it does not heal by
                        # freeing memory — the model is dropped and loaded again so the retry gets a fresh one.
                        if attempt or not _is_dead_cuda_context(exc):
                            raise
                        reason = f"{type(exc).__name__}: {exc}"[:300]
                        live = _in_flight(**meta)     # the dashboard shows "loading model" through the reload
                        wm = None                # our own reference would keep the dead context's buffers alive
                        recovered = _recover_dead_context(key, reason, audio_s, evicted_text)
                        if recovered is None:     # a model this process did not load is never touched
                            raise
                        wm, evicted_text = recovered
            finally:
                # The idle time counts from the end of the request (MI), a failed one too (W2). A model that is
                # no longer resident (dropped by the dead-context recovery) is ignored by `touch`.
                CACHE.touch(key)
            if CACHE.effective_idle_min() == 0:
                CACHE.unload(key, "idle_unload_min=0")
        elapsed = time.time() - t0
    finally:
        _clear_active(live)                 # only ours: the next request may own `active` by now (F1)
        if queued:
            _waiting -= 1
        try:
            os.unlink(path)
        except OSError:
            pass
    return segments, info, elapsed, evicted_text


async def _fail_job(job_id: str, error: str) -> None:
    """Mark a job failed without blocking the loop on the jsonl rewrite."""
    try:
        await asyncio.to_thread(_update_job, job_id, status="failed", finished_at=_now(), error=error)
    except KeyError:
        pass


# ---------------------------------------------------------------- jobs API


@app.post("/api/jobs")
async def api_create_job(
    file: UploadFile = File(...),
    language: str = Form(default=""),
    task: str = Form(default="transcribe"),
    prompt: str = Form(default=""),
    temperature: str = Form(default=""),
):
    raw = await file.read()
    if not raw:
        raise HTTPException(status_code=400, detail="empty file")
    if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"file exceeds {MAX_UPLOAD_MB} MB")

    job_id = uuid.uuid4().hex[:12]
    suffix = os.path.splitext(file.filename or "in.wav")[1] or ".wav"
    tmp = f"/tmp/asr-job-{job_id}{suffix}"
    await asyncio.to_thread(_write_file, tmp, raw)

    rec = {
        "id": job_id,
        "filename": file.filename or f"upload{suffix}",
        "bytes": len(raw),
        "status": "queued",
        "created_at": _now(),
        "started_at": None,
        "finished_at": None,
        "duration_s": None,
        "processing_s": None,
        "speed": None,
        "language": None,
        "language_probability": None,
        "task": "translate" if task == "translate" else "transcribe",
        "model": DEFAULT_MODEL,
        "segment_count": None,
        "text": None,
        "error": None,
        "source": "dashboard",
    }
    await asyncio.to_thread(_append_job_locked, rec)
    threading.Thread(
        target=_run, args=(job_id, tmp, language, task, prompt, temperature), daemon=True
    ).start()
    return JSONResponse(_public(rec), status_code=202)


@app.get("/api/jobs")
def api_jobs(limit: int = 50):
    limit = max(1, min(limit, JOBS_MAX))
    with _store_lock:
        recs = [_public(_jobs[j]) for j in _order[:limit]]
    return {"jobs": recs, "total": len(_order)}


@app.get("/api/jobs/{job_id}")
def api_job(job_id: str):
    with _store_lock:
        rec = _jobs.get(job_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="no such job")
        return _public(rec, with_segments=True)


@app.get("/api/jobs/{job_id}/export")
def api_export(job_id: str, fmt: str = "txt"):
    with _store_lock:
        rec = _jobs.get(job_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="no such job")
        rec = dict(rec)
    segs = rec.get("segments") or []
    stem = os.path.splitext(rec.get("filename") or "transcript")[0]
    fmt = fmt.lower()
    if fmt == "txt":
        return PlainTextResponse(rec.get("text") or "")
    if fmt == "srt":
        return PlainTextResponse(_srt(segs), media_type="application/x-subrip",
                                 headers={"Content-Disposition": f'attachment; filename="{stem}.srt"'})
    if fmt == "vtt":
        return PlainTextResponse(_vtt(segs), media_type="text/vtt",
                                 headers={"Content-Disposition": f'attachment; filename="{stem}.vtt"'})
    raise HTTPException(status_code=400, detail="fmt must be txt, srt or vtt")


@app.delete("/api/jobs/{job_id}")
def api_delete_job(job_id: str):
    with _store_lock:
        if job_id not in _jobs:
            raise HTTPException(status_code=404, detail="no such job")
        _jobs.pop(job_id, None)
        if job_id in _order:
            _order.remove(job_id)
        _persist_all()
    return {"deleted": job_id}


# ---------------------------------------------------------------- OpenAI surface


@app.get("/health")
def health(fresh: int = 0):
    """The worker's state. `?fresh=1` samples the GPU now instead of serving the ≤3 s cache.

    The console polls this without `fresh` (cheap, cached); a decision about VRAM — "does this model fit",
    "what will freeing that give me" — asks with `fresh=1`, because the cached figure is what let a stale
    `vram_free_mb` through on 2026-10-30. `vram_sampled_at` (epoch seconds) always says how old the figure is.
    """
    stats = CACHE.stats()
    gpu, gpu_at = _sys_block(fresh=bool(fresh))
    return {
        "status": "ok",
        # the app's built-in text model is Mac-only: a CUDA worker must say so explicitly, so "no backend key"
        # is never read as "MLX" by an older app build (P3.8 S5, owner decision D1)
        "backend": "cuda",
        "model": DEFAULT_MODEL,
        "device": DEVICE,
        "compute_type": COMPUTE,
        "loaded": bool(stats["loaded_models"]),
        "models": _models_info(),
        "loaded_models": stats["loaded_models"],
        "max_loaded": stats["max_loaded"],
        "idle_unload_min": stats["idle_unload_min"],
        "models_root": models.MODELS_ROOT,
        "download": DOWNLOAD.snapshot(),
        "vram_free_mb": gpu.get("vram_free_mb"),
        **_vram_split(gpu, fresh=bool(fresh)),
        # additive (2026-10-30): when `vram_free_mb` was sampled, so a caller can tell a cached figure from a
        # fresh one; null whenever the figure itself is unknown.
        "vram_sampled_at": gpu_at if gpu.get("vram_free_mb") is not None else None,
        # #44: the built-in clean-up model's VRAM verdict (additive; existing keys unchanged)
        "text_model": _text_model(),
        # stage MT: the TTS child (additive)
        "tts": _tts_health(),
        # MI (#64n–p, additive): each kind's idle timer, whether it is saved, and the countdown
        "idle": _idle_block_safe(),
        # 2026-10-30 (additive): how many times a transcription found a dead CUDA context, dropped that model
        # and loaded it again. A rising count means the card is being reset under us; it is not an error by
        # itself (the request was retried and usually succeeded).
        "context_recovery": dict(_context_recoveries),
    }


@app.get("/v1/models")
def models_list():
    """Installed models plus the default, so an OpenAI client sees what it may ask for."""
    data = []
    for model_id in models.ids():
        installed = models.present(model_id)
        if not installed and model_id != DEFAULT_MODEL:
            continue
        data.append({"id": model_id, "object": "model", "owned_by": "local", "installed": installed})
    return {"object": "list", "data": data}


# ---------------------------------------------------------------- models: download + config


@app.post("/download")
def download_model(body: dict | None = Body(default=None)):
    model_id = (body or {}).get("model_id") or DEFAULT_MODEL
    if not isinstance(model_id, str) or not model_id.strip():
        return JSONResponse({"error": "model_id must be a non-empty string"}, status_code=400)
    try:
        with _models_fs_lock:                 # a DELETE of the same folder must not interleave with this
            state = DOWNLOAD.start(model_id)
    except models.UnknownModel as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except DownloadNotAllowed as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    except DownloadBusy as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    return JSONResponse({"download": state}, status_code=202)


@app.post("/download/convert")
def download_convert(body: dict | None = Body(default=None)):
    """#68 "Retry conversion": convert the kept, verified download of a convertible model again (after a failed or
    cancelled conversion). The checkpoint's sha256 is checked once more, then the CPU conversion runs; no download.
    `409 no_source` when there is nothing kept to convert (download the model instead)."""
    model_id = (body or {}).get("model_id")
    if not isinstance(model_id, str) or not model_id.strip():
        return JSONResponse({"error": "model_id must be a non-empty string"}, status_code=400)
    try:
        with _models_fs_lock:
            state = DOWNLOAD.start(model_id, convert_only=True)
    except models.UnknownModel as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except DownloadNotAllowed as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)
    except NothingToConvert as exc:
        return JSONResponse({"error": str(exc), "code": "no_source"}, status_code=409)
    except DownloadBusy as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    return JSONResponse({"download": state}, status_code=202)


@app.post("/download/cancel")
def download_cancel():
    try:
        return {"download": DOWNLOAD.cancel()}
    except DownloadBusy as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)


def _idle_block() -> dict:
    """`/health` → `idle` (MI, #64n–p): each kind's timer, default, state and countdown. Plain JSON only.

    Reads each runtime's own `_meta`-guarded facts, never `_model_lock`, so it answers while the GPU is busy.
    """
    w = CACHE.idle_state()
    t = TEXT_RUNTIME.idle_state()
    tts = TTS_RUNTIME.idle_state()
    text_vram = None
    if t["loaded"]:
        try:
            text_vram = textmodels.need_mb(t["models"][0], TEXT_RUNTIME.n_ctx)
        except Exception:  # noqa: BLE001 - a model no longer in the registry: size unknown, not a 500
            log.warning("idle block: no VRAM figure for text model %s", t["models"][0], exc_info=True)
    tts_ok, _reason = TTS_RUNTIME.supported()
    floor = CACHE.floor_min
    kinds = {
        "whisper": idletimers.kind_view(
            supported=True, reason=None, minutes=CACHE.idle_unload_min, default=IDLE.defaults["whisper"],
            floor=floor, loaded=w["loaded"],
            # `_active` is published for every transcription (`_run` and `_infer`, GPU and CPU) and cleared
            # on every exit, so it is exactly "a speech-to-text request is running".
            busy=_active is not None, models=w["models"], vram_mb=w["vram_mb"],
            last_used_at=w["last_used_at"], idle_for_s=w["idle_for_s"], effective_min=CACHE.effective_idle_min()),
        "text": idletimers.kind_view(
            supported=TEXT_RUNTIME.ready(), reason=None if TEXT_RUNTIME.ready() else "runtime_missing",
            minutes=TEXT_RUNTIME.idle_unload_min, default=IDLE.defaults["text"], loaded=t["loaded"],
            busy=t["busy"], models=t["models"], vram_mb=text_vram, last_used_at=t["last_used_at"],
            idle_for_s=t["idle_for_s"], effective_min=TEXT_RUNTIME.idle_unload_min),
        "tts": idletimers.kind_view(
            supported=tts_ok, reason=None if tts_ok else "runtime_missing",
            minutes=TTS_RUNTIME.idle_unload_min, default=IDLE.defaults["tts"], loaded=tts["loaded"],
            busy=tts["busy"], models=tts["models"], vram_mb=tts["vram_mb"], last_used_at=tts["last_used_at"],
            idle_for_s=tts["idle_for_s"], effective_min=TTS_RUNTIME.idle_unload_min),
    }
    return {"version": idletimers.VERSION, "saved": IDLE.saved, "kinds": kinds}


def _idle_block_safe() -> dict | None:
    """`_idle_block` for `/health`: the app's liveness probe must never fail over an additive block. A failure
    is logged with its traceback and the block reads `null` (the app then treats the worker as legacy)."""
    try:
        return _idle_block()
    except Exception:  # noqa: BLE001 - logged, and visible as `idle: null`
        log.exception("idle block failed; /health reports idle: null")
        return None


def _apply_idle(changes: dict, floor: int | None) -> None:
    """Hand validated values to the runtimes. The idle clocks are not reset: a lower value applies at once."""
    if "whisper" in changes:
        CACHE.set_idle_minutes(changes["whisper"])
    if "text" in changes:
        TEXT_RUNTIME.set_idle_minutes(changes["text"])
    if "tts" in changes:
        TTS_RUNTIME.set_idle_minutes(changes["tts"])
    if floor is not None:
        CACHE.set_floor(floor)


@app.post("/config")
def set_config(body: Any = Body(default=None)):
    """Idle unload per kind (MI, #64n–p; the table is in docs/API-CONTRACT.md → "Idle unload per kind").

    All or nothing: every key is validated first (400 `invalid_idle`), the persisted kinds are written to
    `$DATA_DIR/idle.json` (500 `idle_not_saved` when that fails), and only then is anything applied. The legacy
    `{idle_unload_min}` is an alias of the whisper timer and keeps its 0 ("unload after every request").

    The body is typed `Any` so a JSON array, string or `null` reaches `parse_config` and gets the contract's
    400 `invalid_idle`, not FastAPI's 422 (S2).
    """
    with _idle_config_lock:
        try:
            changes, floor, ignored = idletimers.parse_config(body)
        except idletimers.InvalidIdle as exc:
            return JSONResponse(exc.payload(), status_code=400)
        if changes:
            try:
                IDLE.save(changes)
            except idletimers.NotSaved as exc:
                log.error("idle settings could not be saved to %s: %s", IDLE.path, exc)
                return JSONResponse({"error": "idle_not_saved", "detail": str(exc)}, status_code=500)
        _apply_idle(changes, floor)
    stats = CACHE.stats()
    return {"ok": True, **stats, "idle": _idle_block_safe(), "ignored": ignored,
            "idle_unload_min": stats["idle_unload_min"]}


@app.delete("/models/{model_id:path}")
def model_delete(model_id: str):
    """Remove one Whisper model from disk (#48): its own HF cache folder, nothing else.

    `model_id` takes the same identifier `POST /download` does (a short id or the repo id), so the console
    can use the row's own `id`. A repo id is a plain `/`-separated path (`/models/Systran/faster-whisper-
    large-v3`); a percent-encoded `%2F` is accepted too, because a client that URL-encodes the id would
    otherwise get a confusing 404. Only `models--<org>--<name>` under `models_root` is deleted — never
    `DATA_DIR`, uploads, jobs, transcripts, `models/text` or the saved Live/Final choice (approved Q4:
    removing the model a setting names is allowed; the setting stays and the row turns into `Download`).

    Guards, all `409` so nothing is guessed at (48b):
      * `busy` — a transcription (or clean-up) holds the GPU past the short wait, **or** one is queued behind
        another and would lose its model if this DELETE went through; retry when the job ends.
      * `model_loaded` — this model is in VRAM: it is **not** silently unloaded; the sentence names the idle
        unload, so the console can say "In use — it unloads after 5 minutes idle."
      * `downloading` — this model's own download is running (or its cancelled child still writes).

    `404 model_not_found` for an unknown id or a known model with **no folder at all** (there is no 422 to
    hit: an id is only ever resolved through `models.resolve`, never joined to a path; a stale or partial
    folder *is* removable, it holds the bytes either way), and `500` (never a fake `ok`) when the volume
    refuses the unlink.
    """
    known = models.resolve(model_id) or models.resolve(unquote(model_id))
    if known is None:
        return JSONResponse({"error": f"model_not_found: {model_id}", "model_not_found": True,
                             "model_id": model_id, "known": list(models.KNOWN)}, status_code=404)
    # P11: a CPU Parakeet is guarded by `_parakeet_lock`, and `auto` has both a GPU and a CPU copy
    gpu = any(not models.runs_on_cpu(key) for key in models.cache_ids(known))
    held = contextlib.ExitStack()
    if not held.enter_context(_locks_held(known, MODEL_DELETE_WAIT_S)):
        held.close()
        return JSONResponse({"error": "busy: the GPU is transcribing right now; remove models when the job "
                                      "finishes", "busy": True, "reason": "transcribing",
                             "message": REMOVE_JOB_RUNNING}, status_code=409)
    try:
        # A job that queued *behind* the lock while we waited for it is about to run and would lose its
        # model. `_transcribing()` cannot answer here — we hold the lock, so its `.locked()` half is ours.
        # `_waiting` only counts GPU requests, so it says nothing about a CPU model (P11).
        if gpu and _waiting > 0:
            return JSONResponse({"error": "busy: the GPU has a transcription queued; remove models when the "
                                          "job finishes", "busy": True, "reason": "transcribing",
                                 "message": REMOVE_JOB_RUNNING}, status_code=409)
        if any(CACHE.is_loaded(key) for key in models.cache_ids(known)):
            where = "in VRAM" if any(CACHE.is_loaded(k) and not models.runs_on_cpu(k)
                                     for k in models.cache_ids(known)) else "loaded on the processor"
            return JSONResponse({"error": f"model_loaded: {known} is {where}; " + (
                                     "idle unload is off (never); unload it, then remove it"
                                     if CACHE.idle_unload_min is None else
                                     f"it unloads after {CACHE.idle_unload_min:g} minutes idle, then remove it"),
                                 "model_loaded": True, "model_id": known, "reason": "in_use",
                                 "idle_unload_min": CACHE.idle_unload_min,
                                 "message": _remove_in_use_reason()}, status_code=409)
        with _models_fs_lock:                 # `POST /download` starts under the same lock: no half-written folder
            if DOWNLOAD.busy_with(known):
                return JSONResponse({"error": f"downloading: {known} is downloading; wait for the download to "
                                              f"finish", "downloading": True, "model_id": known,
                                     "reason": "downloading", "message": REMOVE_DOWNLOADING,
                                     "download": DOWNLOAD.snapshot()}, status_code=409)
            try:
                freed = models.remove(known)
            except models.NotInstalled:
                return JSONResponse({"error": f"model_not_found: {known}", "model_not_found": True,
                                     "model_id": known}, status_code=404)
            except models.NotRemovable as exc:      # a layout we do not own: say so, delete nothing
                log.error("refusing to remove a model folder: %s", exc)
                return JSONResponse({"error": str(exc)}, status_code=500)
            except OSError as exc:                  # read-only volume, permissions, a file in use
                log.warning("could not remove model %s: %s", known, exc)
                return JSONResponse({"error": f"could not remove {known}: {exc}"}, status_code=500)
            DOWNLOAD.forget(known)                  # `done` would otherwise describe bytes that are gone
    finally:
        held.close()
    freed_mb = int(round(freed / modelcache.MB))
    log.info("removed model %s from disk (%d bytes, %s MB freed)", known, freed, freed_mb)
    # Re-probe instead of patching a cached list: the next `/health`, `/api/system` and `text_model` block
    # (`whisper_worst_mb`, and therefore the band) are all computed from `models.present()` on every call.
    return {"ok": True, "removed": known, "freed_mb": freed_mb, "freed_bytes": freed,
            "models": _models_info()}


@app.post("/models/{model_id:path}/unload")
def model_unload(model_id: str):
    """Drop one Whisper model from VRAM — the console's Unload button. Files are never touched.

    `model_id` takes the same identifier as `POST /download` / `DELETE /models/{id}` (a short id or the repo
    id, percent-encoded `%2F` accepted), so the console can send the row's own `id`. This only calls
    `CACHE.unload`; the weights stay on disk and the next job reloads them.

    Statuses:
      * `200 {ok, unloaded, was_loaded, freed_mb, models}` — **always** 200 when the GPU was reachable,
        including when that model was not resident (`was_loaded: false`, `freed_mb: 0`). The requested end
        state already holds, so it is idempotent, not an error: a second click on Unload must not fail.
      * `409 busy` — a transcription (or clean-up) held the GPU past the short wait; retry when it finishes.
        That is also what covers "this model is serving a request": the whole inference holds the lock.
      * `404 model_not_found` — an unknown id (never joined to a path, so a traversal-ish id is a 404 too).
    """
    known = models.resolve(model_id) or models.resolve(unquote(model_id))
    if known is None:
        return JSONResponse({"error": f"model_not_found: {model_id}", "model_not_found": True,
                             "model_id": model_id, "known": list(models.KNOWN)}, status_code=404)
    # The model's own lock (P11): a CPU Parakeet runs behind `_parakeet_lock`, so taking the GPU's would
    # neither wait for it nor stop it being dropped mid-request.
    held = contextlib.ExitStack()
    if not held.enter_context(_locks_held(known, MODEL_UNLOAD_WAIT_S)):
        held.close()
        return JSONResponse({"error": "busy: the GPU is transcribing right now; unload it when the job "
                                      "finishes", "busy": True, "reason": "transcribing",
                             "model_id": known}, status_code=409)
    try:
        resident = [key for key in models.cache_ids(known) if CACHE.is_loaded(key)]   # `auto`: GPU and CPU copy
        loaded = bool(resident)
        before = modelcache.free_vram_mb()
        for key in resident:
            CACHE.unload(key, "requested (POST /models/{id}/unload)")
        after = modelcache.free_vram_mb()
        freed = (after - before) if (loaded and before is not None and after is not None) else 0
    finally:
        held.close()
    log.info("unload %s: %s (%d MB freed)", known, "released" if loaded else "was not resident", max(0, freed))
    return {"ok": True, "unloaded": known, "was_loaded": loaded, "freed_mb": max(0, freed),
            "models": _models_info()}


# ---------------------------------------------------------------- text model: generate + downloads (#44)

class TextBusy(RuntimeError):
    """The GPU stayed busy longer than `TEXT_WAIT_S` (HTTP 409)."""


class TextModelMissing(RuntimeError):
    """The GGUF is not on disk (HTTP 503 `text_model_not_found`)."""


# #44d copy: the card's own words, with this card's numbers.
VRAM_TITLE = "Not enough VRAM to load the clean-up model."


def _text_holders() -> list[dict]:
    """What is holding VRAM right now: the Whisper models, the text model and a TTS child, largest first."""
    holders = list(CACHE.holders())
    stats = TEXT_RUNTIME.stats()
    if stats["model"]:
        holders.append({"name": stats["model"], "mb": textmodels.need_mb(stats["model"], TEXT_RUNTIME.n_ctx)})
    holders.extend(_tts_holders())
    return sorted(holders, key=lambda h: -h["mb"])


def _text_vram_copy(need_mb: int, free_mb) -> str:
    """The two sentences from #44d, with this card's real numbers."""
    total, _name = _card(_sys())
    resident, _worst, _need = _whisper_sizes()
    tts = TTS_RUNTIME.tts_holder()
    held = ([f"Whisper holds {resident / 1024:.1f} GB"] if resident else []) + \
        ([f"the TTS model holds {tts['mb'] / 1024:.1f} GB"] if tts else [])
    if free_mb is None:
        # nvidia-smi timed out (a GPU-busy card): say that, rather than print a "?" as if it were a number.
        second = "The card's free memory could not be read right now; try again when the GPU is idle."
    elif held and total:
        # Name whoever really holds the card: a speaking TTS child is not Whisper (stage MT).
        joined = " and ".join(held)
        second = f"{joined[0].upper()}{joined[1:]} of this card's {total / 1024:.1f} GB."
    elif total:
        second = (f"This card has {int(total) / 1024:.1f} GB VRAM; the model needs "
                  f"{need_mb / 1024:.1f} GB free.")
    else:
        second = f"The model needs {need_mb} MB free and {free_mb} MB is free."
    return f"{VRAM_TITLE} {second}"


def _text_vram_insufficient(exc: VRAMInsufficient) -> JSONResponse:
    body = exc.payload()
    body["message"] = _text_vram_copy(exc.need_mb, exc.free_mb)
    return JSONResponse(body, status_code=507)


def _text_generate(system: str, user: str, max_tokens: int, model_id: str,
                   unload_whisper: bool | None) -> dict:
    """The blocking half of `POST /text/generate`: GPU lock, Whisper's VRAM, load, generate.

    Runs on a worker thread, so `/health` keeps answering while the model loads (the polled path never
    takes `_model_lock`). `unload_whisper=None` means "the band's default": a `swap` card releases Whisper
    (that is what makes an 8 GB card work), a `room` card leaves it alone. An explicit `false` on a `swap`
    card is honoured and reported as `risk: true`, so the app can show the "may fail with Not enough VRAM"
    line instead of the worker quietly doing what it was told not to.
    """
    global _waiting
    info = _sys()
    total, _name = _card(info)
    resident_mb, worst_mb, _need = _whisper_sizes()
    n_ctx = TEXT_RUNTIME.n_ctx
    band = textmodels.policy(total, worst_mb, model_id=model_id, n_ctx=n_ctx)["band"]
    release = (band == "swap") if unload_whisper is None else bool(unload_whisper)
    risk = band == "swap" and not release
    need = textmodels.need_mb(model_id, n_ctx)

    # A crashed child's restart delay (up to 4 s) is paid here, never while holding the GPU lock.
    TEXT_RUNTIME.prepare(model_id)
    _waiting += 1
    acquired = _model_lock.acquire(timeout=max(0.0, TEXT_WAIT_S))
    if not acquired:
        _waiting -= 1
        raise TextBusy("busy: the GPU is transcribing right now; clean up when the job finishes")
    evicted = False
    try:
        _waiting -= 1
        TEXT_RUNTIME.evicted_whisper = False      # /health describes the last request that reached the GPU
        stats = TEXT_RUNTIME.stats()
        if stats["model"] and stats["model"] != model_id:
            try:
                TEXT_RUNTIME.unload(f"switching to {model_id}")   # never two GGUFs resident
            except RuntimeError as exc:
                # The old child survived its stop: the card is still held, so a second GGUF cannot fit.
                log.error("text model switch to %s: %s", model_id, exc)
                raise VRAMInsufficient(need, modelcache.free_vram_mb(), _text_holders(),
                                       detail=str(exc)[:300]) from exc
        if release and CACHE.stats()["loaded_models"]:
            evicted = CACHE.unload(None, "text model (#44 unload_whisper)")
            # Set as soon as Whisper is really gone, so even a 507 after this still tells the truth in
            # /health: the next transcription pays a reload whether or not the clean-up succeeded.
            TEXT_RUNTIME.evicted_whisper = evicted
        if not TEXT_RUNTIME.loaded:
            # An untracked text child would hold the card (and the text port, so the load fails): kill it
            # first, under the lock, so nothing is starting one right now (BUG-11, L3).
            TEXT_RUNTIME.kill_orphans("before load")
            # A load on a tight card must not go blind: a ggml allocation failure is `abort()`, not an
            # exception, so the worker would die instead of answering 507. Only a `room` card falls back
            # to the last readable figure.
            free = _free_vram(tight=band != "room")
            if free is not None and free < need and _evict_idle_tts_for_text():
                free = _free_vram(tight=band != "room")
            if free is not None and free < need:
                raise VRAMInsufficient(need, free, _text_holders())
            if free is None:
                raise VRAMInsufficient(need, None, _text_holders(),
                                       detail="the card's free memory could not be read (nvidia-smi timed out)")
        try:
            text, sec = TEXT_RUNTIME.generate(model_id, system, user, max_tokens)
        except FileNotFoundError as exc:
            raise TextModelMissing(str(exc)) from exc
        except VRAMInsufficient:
            raise
        except Exception as exc:  # noqa: BLE001 - a CUDA failure is 507, anything else is 500
            if isinstance(exc, textruntime.ChildOutOfMemory) or modelcache.is_cuda_error(exc):
                free = modelcache.free_vram_mb()
                raise VRAMInsufficient(need, free, _text_holders(),
                                       detail=f"{type(exc).__name__}: {exc}"[:300]) from exc
            raise
    finally:
        _model_lock.release()

    log.info("text model %s answered %d chars in %.1fs (band=%s, evicted=%s, risk=%s, whisper=%s MB)",
             model_id, len(text), sec, band, evicted, risk, resident_mb)
    return {"text": text, "model": model_id, "sec": sec,
            "evicted_whisper": evicted, "risk": risk}


@app.post("/text/generate")
def text_generate(body: dict | None = Body(default=None)):
    """One clean-up batch: {"system","user","max_tokens"?,"model"?,"unload_whisper"?} -> {text,model,sec}.

    400 a malformed body, 409 `busy: ...` when the GPU stayed busy, 503 `text_model_not_found`, 507 with
    `need_mb`/`free_mb`/`holders`/`message` when the VRAM does not fit or cannot be read on a tight card,
    500 on a generation error. `413` (never a silent truncation) when the body does not fit the active
    `n_ctx`: a longer `user`, or a `max_tokens` that leaves no room for the reply. `502` when a reasoning
    model (#47) answered with only its thinking block, or with nothing at all, and `stripped` is true only
    when a leading thinking block was really removed from a usable reply.
    """
    if not isinstance(body, dict):
        return JSONResponse({"error": 'expected {"system", "user", "max_tokens"}'}, status_code=400)
    system = body.get("system", "")
    user = body.get("user", "")
    if not isinstance(system, str) or not isinstance(user, str) or not user.strip():
        return JSONResponse({"error": "system and user must be strings, and user must not be empty"},
                            status_code=400)
    # The bounds come from the **active** context (`TEXT_N_CTX`), never from a constant: a body that cannot
    # round-trip inside `n_ctx` is refused here (413) instead of being silently truncated by llama.cpp.
    n_ctx = TEXT_RUNTIME.n_ctx
    max_user = textruntime.max_user_chars(system, n_ctx)
    if len(system) > textruntime.MAX_SYSTEM_CHARS or len(user) > max_user:
        return JSONResponse({"error": f"system/user is too long for this model's {n_ctx}-token context: at "
                                      f"most {textruntime.MAX_SYSTEM_CHARS} system and {max_user} user "
                                      f"characters"}, status_code=413)

    max_tokens = body.get("max_tokens", 1024)
    if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or max_tokens < 1:
        return JSONResponse({"error": "max_tokens must be a positive integer"}, status_code=400)

    raw = body.get("model")
    if raw in (None, ""):
        model_id = textmodels.default_id()
    else:
        model_id = textmodels.resolve(raw) or (raw.strip() if isinstance(raw, str) else None)
        if model_id not in textmodels.registry():
            return JSONResponse({"error": f"unknown text model: {raw!r}; known: "
                                          f"{', '.join(textmodels.registry())}"}, status_code=400)
    row = textmodels.get(model_id)
    if row.blocked_reason:
        # #49 S6: a row this worker knows it cannot load (unsupported architecture, or a recorded probe
        # refusal) is refused with its own sentence, never handed to the loader to fail on the GPU.
        return JSONResponse({"error": row.blocked_reason, "code": "blocked"}, status_code=422)
    strip = row.requires_strip
    ceiling = textruntime.max_reply_tokens(system, user, n_ctx, requires_strip=strip)
    if max_tokens > ceiling:
        return JSONResponse({"error": f"max_tokens {max_tokens} does not fit: this model's {n_ctx}-token "
                                      f"context leaves {ceiling} tokens for the reply after a "
                                      f"{len(system) + len(user)}-character prompt"}, status_code=413)

    unload = body.get("unload_whisper", None)
    if unload is not None and not isinstance(unload, bool):
        return JSONResponse({"error": "unload_whisper must be true, false or null"}, status_code=400)

    try:
        out = _text_generate(system, user, max_tokens, model_id, unload)
    except TextBusy as exc:
        return JSONResponse({"error": str(exc), "busy": True}, status_code=409)
    except TextModelMissing as exc:
        log.warning("text model not on disk: %s", exc)
        message = str(exc)
        if not message.startswith("text_model_not_found"):
            message = f"text_model_not_found: {message}"
        return JSONResponse({"error": message}, status_code=503)
    except VRAMInsufficient as exc:
        log.warning("text model refused: %s", exc)
        return _text_vram_insufficient(exc)
    except Exception as exc:  # noqa: BLE001
        log.exception("text generation failed")
        return JSONResponse({"error": f"{type(exc).__name__}: {exc}"[:500]}, status_code=500)
    # A reasoning model (#47) writes its thinking block before the answer: it is dropped here, so the app
    # never pastes reasoning text into a transcript. A reply that is only thinking, or nothing at all, is a
    # 502 with the model named — never an empty "cleaned" line. `stripped` reports what really happened:
    # True only when a leading reasoning block was removed, so a `requires_strip` row that answered with no
    # block (or with a `<think` inside the text) is never described as stripped.
    stripped = False
    if strip:
        try:
            out["text"], stripped = textruntime.strip_thinking_ex(out["text"], row.label)
        except textruntime.StripFailed as exc:
            log.warning("text model %s answered without a usable line: %s", model_id, exc)
            return JSONResponse({"error": str(exc)}, status_code=502)
    if not out["text"].strip():
        return JSONResponse({"error": f"{row.label} answered with no text — try another clean-up model."},
                            status_code=502)
    out["stripped"] = stripped
    return out


def _ctx_label(n_ctx: int) -> str:
    """`32768` -> `32K`, the way the card's Context select names it."""
    return f"{int(n_ctx) // 1024}K"


def _text_context_refusal(n_ctx: int, model_id: str | None = None) -> JSONResponse | None:
    """507 when this context cannot fit the card for **this model**, else None (D1: the check is `peak_mb`).

    `model_id` is the row the next clean-up will load (#47 QA): the 2B's peak understates a 9B's by GBs, so
    costing the default row would accept a 64K context that then dies at load. None = the default row.

    A custom row (#49 W3) publishes no peak at all, so it is answered **409** with one honest sentence
    ("can't be checked") rather than a 507 built from a fabricated footprint.

    Caller holds `_model_lock`. Nothing is changed here: the check runs before the value is applied, so a
    refused change leaves the previous context exactly as it was.
    """
    model_id = model_id or textmodels.default_id()
    info = _sys()
    total, _name = _card(info)
    resident_mb, worst_mb, _need = _whisper_sizes()
    p = textmodels.policy(total, worst_mb, n_ctx=n_ctx)
    band = p["band"]
    if textmodels.get(model_id).vram_unknown:
        # #49 W3: a custom row publishes no peak, so there is nothing honest to compare with this card's
        # free memory. Answer 409 "can't be checked" instead of a 507 built from a fabricated peak (the
        # file size is a floor for `min_total_mb`, not a load footprint). `code` tells the app this is not
        # a busy worker: it must keep the owner's context preference instead of discarding it, because
        # nothing was refused about the value itself.
        message = textcustom.CONTEXT_UNKNOWN
        log.warning("context %s not costed: %s has no known footprint", n_ctx, model_id)
        return JSONResponse({
            "error": message, "detail": message, "message": message,
            "code": textcustom.CONTEXT_UNKNOWN_CODE,
            "n_ctx": int(n_ctx), "model": model_id, "band": band,
            "peak_mb": None, "need_mb": None, "max_fitting_n_ctx": None,
            "vram_unknown": True, "holders": _text_holders(),
        }, status_code=409)
    peak = textmodels.peak_mb(model_id, n_ctx)
    # Only a band whose default is "unload Whisper" gives its weights back; a room card keeps Whisper
    # resident, and an off/unknown card has no switch at all.
    release = int(resident_mb or 0) if p["unload_default"] else 0
    free = _free_vram(tight=band != "room")
    # The resident text model is dropped by a context change (below), so its own VRAM counts as available.
    held = 0
    resident = TEXT_RUNTIME.stats()
    if resident["model"] and resident["model"] != "":
        held = textmodels.peak_mb(resident["model"], TEXT_RUNTIME.n_ctx) \
            if not textmodels.get(resident["model"]).vram_unknown else 0
    available = None if free is None else int(free) + release + held
    if available is not None and peak <= available:
        return None
    size = _ctx_label(n_ctx)
    if free is None:
        # The live figure timed out and this band may not load blind: say so rather than print a number.
        message = (f"Not enough VRAM for a {size} context: it needs {peak} MB."
                   f" The card's free memory could not be read.")
    elif release:
        message = (f"Not enough VRAM for a {size} context: it needs {peak} MB and this card has "
                   f"{available} MB free after unloading Whisper.")
    else:
        message = (f"Not enough VRAM for a {size} context: it needs {peak} MB and this card has "
                   f"{free} MB free.")
    body = {
        "error": message,
        "detail": message,
        "message": message,
        "n_ctx": int(n_ctx),
        "band": band,
        "peak_mb": peak,
        "need_mb": textmodels.need_mb(model_id, n_ctx),
        "free_mb": free,
        "whisper_mb": resident_mb,
        "released_mb": release,
        "max_fitting_n_ctx": textmodels.max_fitting_n_ctx(model_id, available),
        "holders": _text_holders(),
    }
    log.warning("context %s refused on a %s card: peak %s MB, free %s MB, released %s MB",
                n_ctx, band, peak, free, release)
    return JSONResponse(body, status_code=507)


@app.post("/text/context")
def text_context(body: dict | None = Body(default=None)):
    """Set the built-in's context — the console's Context selector and its `Custom…` field (#44f, #47g).

    `{"n_ctx": <int>, "model"?: <registry key|id|label>}`: any whole 256-token block from 8 192 to 65 536. A
    typed value is **snapped down** to a block (16 400 -> 16 384) and reported as such, never clamped;
    anything outside the range, or not an integer, is 400 with one sentence, and an unknown `model` is 400
    with the same wording `/text/generate` uses.

    The fit is costed against **the row named** (absent/empty = the default row, `textmodels.default_id()`),
    because the runtime's `n_ctx` is global and the next clean-up may load the 9B or a 3.8 row: costing the
    2B would accept a 64K context that a 9B cannot hold (#47 QA). A change is checked against the card first:
    the context adds KV cache, so a value whose `peak_mb` does not fit the free VRAM (plus the Whisper weights
    a swap would release) is 507 with this card's numbers and **the old context is kept**; a custom row (whose
    footprint is unknown, #49) is 409 with one sentence instead. An unchanged
    re-push that names no model is never refused, so the app can send its saved choice again after a restart
    without being locked out by the card's state at that moment; naming a model always checks it, even at an
    unchanged `n_ctx`. A resident GGUF is dropped when the value really changes, because llama.cpp's context
    is fixed at load time. 409 while a transcription holds the GPU (the same lock as a clean-up).
    """
    if not isinstance(body, dict):
        return JSONResponse({"error": textmodels.N_CTX_SENTENCE}, status_code=400)
    requested = body.get("n_ctx")
    try:
        n_ctx = textmodels.snap_n_ctx(requested)
    except ValueError:
        return JSONResponse({"error": textmodels.N_CTX_SENTENCE}, status_code=400)
    raw = body.get("model")
    if raw in (None, ""):
        named = None                                # the default row: keep the unchanged-value shortcut
        model_id = textmodels.default_id()
    else:
        model_id = _context_model(raw)
        if model_id is None:
            return JSONResponse({"error": f"unknown text model: {raw!r}; known: "
                                          f"{', '.join(textmodels.registry())}"}, status_code=400)
        named = model_id
    snapped = n_ctx != requested
    acquired = _model_lock.acquire(timeout=max(0.0, TEXT_WAIT_S))
    if not acquired:
        return JSONResponse({"error": "busy: the GPU is transcribing right now; change the context when the "
                                      "job finishes", "busy": True}, status_code=409)
    try:
        previous = TEXT_RUNTIME.n_ctx
        was_loaded = TEXT_RUNTIME.loaded
        unloaded = False
        if previous != n_ctx or named is not None:
            refused = _text_context_refusal(n_ctx, model_id)
            if refused is not None:
                return refused
            # Drop the GGUF before changing n_ctx: llama.cpp fixes its context at load time, so keeping the
            # resident model would leave the published block describing a model that is not the one running.
            # Whisper is *not* released: nothing is loaded here, and the next /text/generate decides that.
            if previous != n_ctx:
                if was_loaded:
                    unloaded, held = _unload_text_detail(f"context change {previous} -> {n_ctx}")
                    if held is not None:               # the old child is still running: n_ctx stays as it was
                        return _still_held(held)
                TEXT_RUNTIME.n_ctx = n_ctx
    finally:
        _model_lock.release()
    log.info("text model context %s -> %s (n_ctx=%s, %s)", previous, n_ctx, TEXT_RUNTIME.n_ctx,
             "model dropped" if unloaded else "nothing loaded")
    out = {"ok": True, "n_ctx": TEXT_RUNTIME.n_ctx, "requested": requested, "snapped": snapped,
           "previous_n_ctx": previous, "unloaded": unloaded,
           # `evicted_whisper` is always false here: a context change never needs Whisper's VRAM.
           "evicted_whisper": False, "text_model": _text_model(named)}
    if snapped:
        # The card shows this line: a typed 16 400 became 16 384, and that is what the next run uses.
        out["message"] = (f"n_ctx {requested} was snapped down to {n_ctx} "
                          f"({textmodels.N_CTX_STEP}-token blocks).")
    return out


@app.post("/text/unload")
def text_unload():
    """Drop the loaded GGUF and hand its VRAM back. Idempotent: `loaded:false` either way."""
    acquired = _model_lock.acquire(timeout=max(0.0, TEXT_WAIT_S))
    if not acquired:
        return JSONResponse({"error": "busy: the GPU is transcribing right now", "busy": True},
                            status_code=409)
    try:
        before = modelcache.free_vram_mb()
        was_loaded = TEXT_RUNTIME.loaded
        freed_any, held = _unload_text_detail("requested (POST /text/unload)")
        if held is not None:
            return _still_held(held)
        was_loaded = was_loaded or freed_any          # an orphan the sweep killed counts as memory freed
        after = modelcache.free_vram_mb()
        freed = (after - before) if (was_loaded and before is not None and after is not None) else 0
    finally:
        _model_lock.release()
    return {"ok": True, "loaded": False, "freed_mb": max(0, freed), "was_loaded": was_loaded}


def _text_model_arg(body: dict | None) -> str | None:
    """`model_id` (or `model`) from a body: None = the default, else the resolved id or None when unknown."""
    raw = (body or {}).get("model_id") or (body or {}).get("model")
    if raw in (None, ""):
        return textmodels.default_id()
    resolved = textmodels.resolve(raw) or (raw.strip() if isinstance(raw, str) else None)
    return resolved if resolved in textmodels.registry() else None


@app.post("/text/download")
def text_download(body: dict | None = Body(default=None)):
    """Start (or report) a verified GGUF download.

    202 when a download started, **200** when the model was already installed (nothing to fetch), 400 an
    unknown model, 409 while another download runs or on a card that can never run this one.
    """
    if body is not None and not isinstance(body, dict):
        return JSONResponse({"error": 'expected {"model_id": "text-qwen2.5-3b-q4"}'}, status_code=400)
    model_id = _text_model_arg(body)
    if model_id is None:
        raw = (body or {}).get("model_id") or (body or {}).get("model")
        return JSONResponse({"error": f"unknown text model: {raw!r}; known: "
                                      f"{', '.join(textmodels.registry())}"}, status_code=400)
    try:
        state = TEXT_DOWNLOAD.start(model_id)
    except textmodels.UnknownTextModel as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except textdownloader.TextDownloadRefused as exc:
        return JSONResponse({"error": str(exc), "refused": True}, status_code=409)
    except textdownloader.TextDownloadBusy as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    return JSONResponse({"download": state}, status_code=200 if state["status"] == "done" else 202)


@app.post("/text/download/cancel")
def text_download_cancel():
    try:
        return {"download": TEXT_DOWNLOAD.cancel()}
    except textdownloader.TextDownloadBusy as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)


@app.delete("/text/model")
def text_model_delete(body: dict | None = Body(default=None)):
    """Delete an installed GGUF (and its checksum marker). 409 while loaded or downloading.

    Takes the GPU lock, because the "is it loaded?" re-check and the `rmtree` must be atomic against a load
    that is starting: unlinking the file under llama.cpp's mmap would leave a resident model with no weights.
    The wait is short (`TEXT_DELETE_WAIT_S`, 2 s), then 409 — a DELETE must not sit behind a transcription.
    """
    if body is not None and not isinstance(body, dict):
        return JSONResponse({"error": 'expected {"model_id": "text-qwen2.5-3b-q4"}'}, status_code=400)
    model_id = _text_model_arg(body)
    if model_id is None:
        raw = (body or {}).get("model_id") or (body or {}).get("model")
        return JSONResponse({"error": f"unknown text model: {raw!r}; known: "
                                      f"{', '.join(textmodels.registry())}"}, status_code=400)
    if not _model_lock.acquire(timeout=max(0.0, TEXT_DELETE_WAIT_S)):
        return JSONResponse({"error": "busy: the GPU is transcribing right now", "busy": True},
                            status_code=409)
    try:
        loaded = TEXT_RUNTIME.stats()["model"] == model_id
        return TEXT_DOWNLOAD.remove(model_id, loaded=loaded)
    except textmodels.UnknownTextModel as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    except textdownloader.TextDownloadBusy as exc:
        return JSONResponse({"error": str(exc)}, status_code=409)
    except FileNotFoundError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except OSError as exc:                    # read-only volume, permissions: say so, never fake success
        log.warning("could not remove a text model: %s", exc)
        return JSONResponse({"error": str(exc)}, status_code=500)
    finally:
        _model_lock.release()


@app.post("/text/custom/inspect")
def text_custom_inspect(body: dict | None = Body(default=None)):
    """Validate a public Hugging Face GGUF repository and list its files (#49, steps 2 and 3).

    Body `{source?, repo, revision?}` (a `repo` may also be `https://huggingface.co/<owner>/<name>` or
    `.../tree/<rev>`) -> `{source, repo, repo_url, revision, revision_short, requested_revision, licence,
    arch_supported, files[], disk, warnings}`. `disk.total_mb` is the **cap**, not free space.

    Errors carry the approved sentence and a `code`: 400 a source that is not Hugging Face, 422 a file link
    (`file_url`), another host (`host`) or a malformed id (`bad_repo`), 404 no public repository (`no_repo`),
    422 no GGUF at all (`no_gguf`), 502 Hugging Face did not answer (`unreachable`). Nothing is fetched that
    the caller typed, and nothing is written. Declared `def`: Starlette runs it on a worker thread, so the
    Hugging Face round-trips and the header reads never stall the event loop.
    """
    if body is not None and not isinstance(body, dict):
        return JSONResponse({"error": 'expected {"repo": "owner/name"}'}, status_code=400)
    body = body or {}
    try:
        return textcustom.inspect(repo=body.get("repo"), revision=body.get("revision"),
                                  source=body.get("source") or "hf")
    except textcustom.CustomError as exc:
        return _custom_error(exc)


@app.post("/text/custom/model")
def text_custom_add(body: dict | None = Body(default=None)):
    """Add one GGUF to the list and start its download (#49, step 4).

    Body `{source?, repo, file, revision, licence_ack: true}`. The entry is stored **before** the download
    starts (so a failure leaves a row to retry from) and adding never selects the model. 202 when a download
    started, 200 when the entry already existed or another download is running (`warning` says to wait), and
    the refusals above plus 409 `cap_file`/`cap_models`/`cap_bytes`, 422 `licence_ack`/`file_gone`/
    `no_licence`/`split`/`arch`, 500 `volume`.
    """
    if not isinstance(body, dict):
        return JSONResponse({"error": 'expected {"repo", "file", "revision", "licence_ack"}'},
                            status_code=400)
    try:
        entry, added = textcustom.add(body)
    except textcustom.CustomError as exc:
        return _custom_error(exc)
    out = {"ok": True, "added": added, "model_id": entry["id"]}
    try:
        state = TEXT_DOWNLOAD.start(entry["id"])
    except textdownloader.TextDownloadBusy:
        # Another model is downloading (or the last one is still stopping): the entry is in the list and
        # the console shows the named progress line, so this is a 200 with the reason, not an error.
        out.update(download={"status": "running"}, warning=textcustom.BUSY)
        out["text_model"] = _text_model()
        return JSONResponse(out, status_code=200)
    except (textdownloader.TextDownloadRefused, textmodels.UnknownTextModel) as exc:
        # Two deterministic cases, not a race: re-adding an entry this worker already refused a download
        # for (its `load_refused` is still authoritative, `TextDownloadRefused`), and an entry removed by a
        # concurrent `DELETE /text/custom/model` between `add()` and this call (`UnknownTextModel`). The
        # entry is in the list either way, so answer 200 with the reason and never pretend it started.
        log.warning("could not start the download of %s: %s", entry["id"], exc)
        out.update(download={"status": "idle"}, warning=str(exc))
        out["text_model"] = _text_model()
        return JSONResponse(out, status_code=200)
    out["download"] = state
    out["text_model"] = _text_model()
    return JSONResponse(out, status_code=200 if state.get("status") == "done" else 202)


@app.delete("/text/custom/model")
def text_custom_delete(model: str = "", body: dict | None = Body(default=None)):
    """Drop a custom entry from the list — **not** its file (#49, 49e).

    `DELETE /text/custom/model?model=<id>` (or a `{model_id}` body) -> `{ok, removed, text_model}`. 409 while
    the model is in memory (`In memory — unload it to remove it.`), downloading (`Wait for the download to
    finish.`) or still on disk (`Remove it from disk first.`); 400 for an id this worker does not offer or a
    built-in row. Takes the GPU lock like `DELETE /text/model`, so "is it loaded?" cannot race a load.
    """
    if body is not None and not isinstance(body, dict):
        return JSONResponse({"error": 'expected ?model=<id> or {"model_id": "<id>"}'}, status_code=400)
    raw = model or (body or {}).get("model_id") or (body or {}).get("model") or ""
    if not isinstance(raw, str) or not raw.strip():
        return JSONResponse({"error": 'expected ?model=<id> or {"model_id": "<id>"}'}, status_code=400)
    model_id = textmodels.resolve(raw) or raw.strip()
    if model_id not in textmodels.registry():
        return JSONResponse({"error": f"unknown text model: {raw!r}; this worker offers "
                                      f"{', '.join(textmodels.registry())}"}, status_code=400)
    if not _model_lock.acquire(timeout=max(0.0, TEXT_DELETE_WAIT_S)):
        return JSONResponse({"error": "busy: the GPU is transcribing right now", "busy": True},
                            status_code=409)
    try:
        # #49 W2: hold the downloader's own state lock across "is it downloading?" and the removal, so a
        # download cannot be started in between and then write into a folder whose entry is gone.
        with TEXT_DOWNLOAD.guarded_state() as state:
            downloading = (state.get("status") == "running" and state.get("model_id") == model_id)
            out = textcustom.remove_from_list(model_id, loaded=TEXT_RUNTIME.stats()["model"] == model_id,
                                              downloading=downloading)
    except textcustom.CustomError as exc:
        return _custom_error(exc)
    except OSError as exc:                    # a read-only volume: say so, never fake success
        log.warning("could not remove a custom text model: %s", exc)
        return JSONResponse({"error": str(exc)}, status_code=500)
    finally:
        _model_lock.release()
    out["text_model"] = _text_model()
    return out


def _custom_error(exc: textcustom.CustomError) -> JSONResponse:
    """One refusal shape for the custom routes: the approved sentence plus a code to branch on."""
    log.info("custom model refused (%s): %s", exc.code, exc.message)
    return JSONResponse({"error": exc.message, "code": exc.code}, status_code=exc.status_code)


# ---------------------------------------------------------------- text-to-speech (stage MT)


def _tts_health() -> dict:
    """The additive `tts` block of `/health`: cheap (a stat per file, no HTTP to the child).

    `loaded` is the **truth about the card**, not only this runtime's bookkeeping: an untracked `llama-server`
    (`orphans`, killed by the next unload/eviction) still holds ~3 GB. On 2026-10-30 the block said
    `loaded: false` while a 3,070 MiB child was resident, so nothing freed it and the next chat load failed."""
    supported, _reason = TTS_RUNTIME.supported()
    stats = TTS_RUNTIME.stats()
    model_id = stats["model"] or ttsmodels.DEFAULT_ID
    orphans = TTS_RUNTIME.orphan_pids() if supported and stats.get("pid") is None else []
    return {
        "supported": supported,
        "installed": ttsmodels.installed(ttsmodels.DEFAULT_ID),
        "loaded": TTS_RUNTIME.loaded_model() is not None or bool(orphans),
        # MI (additive): a sentence is streaming right now — a hint; the runtime's lock is the guarantee
        "speaking": bool(TTS_RUNTIME.speaking),
        "state": stats["state"],
        "vram_mb": ttsmodels.get(model_id).vram_mb,
        # additive (2026-10-30): the supervised child's pid, and any llama-server holding the card that this
        # runtime is not tracking (a stop that did not take). Both are for diagnosis; `loaded` covers them.
        "pid": stats.get("pid"),
        "orphans": orphans,
    }


def _tts_error(exc: BaseException, missing_status: int = 409) -> JSONResponse:
    """One mapping for every TTS route. No message here ever contains the input text."""
    if isinstance(exc, ttsruntime.TtsBadRequest):
        return JSONResponse({"error": exc.code, "message": exc.message}, status_code=exc.status)
    if isinstance(exc, ttsruntime.TtsNotSupported):
        return JSONResponse({"error": "not_supported", "message": str(exc)}, status_code=503)
    if isinstance(exc, ttsruntime.TtsModelMissing):
        return JSONResponse({"error": "model_missing", "message": str(exc)}, status_code=missing_status)
    if isinstance(exc, ttsruntime.TtsBusy):
        return JSONResponse({"error": "busy", "busy": True, "message": str(exc)}, status_code=409)
    if isinstance(exc, VRAMInsufficient):
        body = exc.payload()
        body["message"] = (f"Not enough VRAM to load the TTS model: it needs {exc.need_mb} MB free"
                           + (f" and {exc.free_mb} MB is free." if exc.free_mb is not None else "."))
        return JSONResponse(body, status_code=507)
    if isinstance(exc, ttsruntime.ChildTimeout):
        return JSONResponse({"error": "timeout", "message": str(exc)}, status_code=504)
    if isinstance(exc, ttsruntime.ChildFailed):
        return JSONResponse({"error": "child_failed", "message": str(exc)}, status_code=502)
    log.warning("tts request failed: %s", type(exc).__name__)
    return JSONResponse({"error": "internal", "message": type(exc).__name__}, status_code=500)


def _tts_model_arg(body) -> tuple[str | None, JSONResponse | None]:
    if body is not None and not isinstance(body, dict):
        return None, JSONResponse({"error": "bad_request", "message": 'expected {"model_id": "..."}'},
                                  status_code=400)
    raw = (body or {}).get("model_id") or (body or {}).get("model")
    model_id = ttsmodels.resolve(raw)
    if model_id is None:
        return None, JSONResponse({"error": "unknown_model",
                                   "message": f"unknown tts model; known: {', '.join(ttsmodels.ids())}"},
                                  status_code=400)
    return model_id, None


def _truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value or "").strip().lower() in ("1", "true", "yes", "on")


@app.get("/tts/models")
def tts_models():
    supported, reason = TTS_RUNTIME.supported()
    loaded = TTS_RUNTIME.loaded_model()
    rows = []
    for model_id in ttsmodels.ids():
        known = ttsmodels.get(model_id)
        rows.append({
            "id": known.id, "label": known.label, "repo": known.repo, "revision": known.revision,
            "size_bytes": known.size_bytes, "installed": ttsmodels.installed(model_id),
            "checksum_checked": ttsmodels.checksum_checked(model_id), "vram_mb": known.vram_mb,
            "min_total_mb": known.min_total_mb, "loaded": model_id == loaded, "quant": known.quant,
            "licence": known.licence, "licence_name": known.licence_name,
            "languages": list(known.languages), "voices": list(known.voices), "sample_rate": known.sample_rate,
        })
    stats = TTS_RUNTIME.stats()
    return {
        "supported": supported,
        "reason": reason,
        "models": rows,
        "download": TTS_DOWNLOAD.snapshot(),
        "runtime": {key: stats[key] for key in ("state", "model", "since", "restarts", "reason",
                                                "idle_unload_min", "last_used_at")},
    }


@app.post("/tts/download")
def tts_download(body: dict | None = Body(default=None)):
    """202 started, 200 already installed, 400 unknown, 409 busy (another download) or refused (card too small)."""
    model_id, error = _tts_model_arg(body)
    if error is not None:
        return error
    try:
        state = TTS_DOWNLOAD.start(model_id)
    except ttsmodels.UnknownTtsModel as exc:
        return JSONResponse({"error": "unknown_model", "message": str(exc)}, status_code=400)
    except textdownloader.TextDownloadRefused as exc:
        return JSONResponse({"error": "refused", "refused": True, "message": str(exc)}, status_code=409)
    except textdownloader.TextDownloadBusy as exc:
        return JSONResponse({"error": "busy", "message": str(exc)}, status_code=409)
    return JSONResponse({"download": state}, status_code=200 if state["status"] == "done" else 202)


@app.post("/tts/download/cancel")
def tts_download_cancel():
    try:
        return {"download": TTS_DOWNLOAD.cancel()}
    except textdownloader.TextDownloadBusy as exc:
        return JSONResponse({"error": "not_running", "message": str(exc)}, status_code=409)


@app.delete("/tts/model")
def tts_model_delete(unload: str = "", body: dict | None = Body(default=None)):
    """Delete the downloaded files. 409 while loaded (unless `unload`) or downloading; 404 when not on disk.

    Holds the TTS slot across the check, the unload and the removal, so no sentence can start the child on
    files that are being deleted.
    """
    model_id, error = _tts_model_arg(body)
    if error is not None:
        return error
    want_unload = _truthy(unload) or _truthy((body or {}).get("unload"))
    try:
        with TTS_RUNTIME.hold(TTS_HOLD_WAIT_S):
            if TTS_RUNTIME.loaded_model() == model_id and not want_unload:
                return JSONResponse({"error": "loaded", "message": "The TTS model is loaded; unload it first "
                                                                   "(or pass unload=1)."}, status_code=409)
            if TTS_RUNTIME.stats()["model"] == model_id:
                TTS_RUNTIME.unload_held(f"deleting {model_id}")
            return TTS_DOWNLOAD.remove(model_id, loaded=False)
    except ttsruntime.TtsBusy as exc:
        return _tts_error(exc)
    except textdownloader.TextDownloadBusy as exc:
        return JSONResponse({"error": "downloading", "message": str(exc)}, status_code=409)
    except FileNotFoundError:
        return JSONResponse({"error": "not_found", "message": f"{model_id} is not downloaded"}, status_code=404)
    except OSError as exc:
        log.warning("could not remove a tts model: %s", type(exc).__name__)
        return JSONResponse({"error": "remove_failed", "message": str(exc)}, status_code=500)


@app.post("/tts/load")
def tts_load(body: dict | None = Body(default=None)):
    model_id, error = _tts_model_arg(body)
    if error is not None:
        return error
    try:
        stats, evicted = TTS_RUNTIME.load(model_id)
    except Exception as exc:  # noqa: BLE001 - mapped to a status, logged by type only
        return _tts_error(exc, missing_status=404)
    return {"ok": True, "loaded": True, "model": model_id, "runtime": stats,
            "evicted_text_model": bool(evicted)}


@app.post("/tts/unload")
def tts_unload(if_idle: str = ""):
    """Stop the TTS child. `?if_idle=1` (MI): never waits — 409 `speaking` while a sentence is spoken."""
    if _truthy(if_idle):
        was_loaded = TTS_RUNTIME.unload_if_idle("requested (POST /tts/unload?if_idle=1)")
        if was_loaded is None:
            return JSONResponse({"error": "speaking", "detail": "the voice model is speaking right now"},
                                status_code=409)
        return {"ok": True, "loaded": False, "was_loaded": was_loaded}
    try:
        was_loaded = TTS_RUNTIME.unload("requested (POST /tts/unload)", timeout=TTS_HOLD_WAIT_S)
    except ttsruntime.TtsBusy as exc:
        return _tts_error(exc)
    return {"ok": True, "loaded": False, "was_loaded": was_loaded}


async def _pcm_body(stream):
    """Feed the PCM through the threadpool; `close()` always runs (end, error or client disconnect)."""
    try:
        while True:
            chunk = await run_in_threadpool(next, stream, None)
            if chunk is None:
                break
            yield chunk
    finally:
        stream.close()


@app.post("/tts/speak")
async def tts_speak(body: dict | None = Body(default=None)):
    """Speak one text: raw s16le PCM, 24 kHz, mono, streamed as it is generated (the WAV header is stripped).

    Loads the model first when it is not running. 413 over `TTS_MAX_CHARS` (600), 422 `unknown_voice`/
    `unknown_lang`/`empty_text`/`invalid_seed`, 409 `model_missing` or `busy`, 507 VRAM, 502 `child_failed`,
    504 `timeout`, 503 `not_supported`. The text is never logged.
    """
    if not isinstance(body, dict):
        return JSONResponse({"error": "bad_request",
                             "message": 'expected {"text", "voice", "lang", "seed"?, "model_id"?}'},
                            status_code=400)
    try:
        stream = await run_in_threadpool(TTS_RUNTIME.speak, body.get("text"), body.get("voice"),
                                         body.get("lang"), body.get("seed"), body.get("model_id"))
    except Exception as exc:  # noqa: BLE001 - mapped to a status, logged by type only
        return _tts_error(exc, missing_status=409)
    return StreamingResponse(
        _pcm_body(stream), media_type="application/octet-stream",
        headers={"X-Sample-Rate": str(ttsruntime.SAMPLE_RATE), "X-Channels": str(ttsruntime.CHANNELS),
                 "X-Sample-Format": "s16le", "Cache-Control": "no-store",
                 "X-Evicted-Text-Model": "1" if stream.evicted_text else "0"},
    )


@app.post("/v1/audio/transcriptions")
@app.post("/v1/audio/translations")
async def transcribe(
    request: Request,
    file: UploadFile = File(...),
    model: str = Form(default=""),
    language: str = Form(default=""),
    prompt: str = Form(default=""),
    response_format: str = Form(default="json"),
    temperature: str = Form(default=""),
    task: str = Form(default="transcribe"),
    timestamp_granularities: Annotated[list[str] | None, Form(alias="timestamp_granularities[]")] = None,
):
    """OpenAI-compatible path. `model` picks the model per request (turbo for live, large-v3 for finals);
    an unknown name is served by the default with a note (Hermes sends `whisper-1`)."""
    try:
        served, note = resolve_requested(model)
    except models.NotInstalled as exc:
        log.info("request for a model that is not installed: %s", exc)
        return _model_not_installed(exc)

    # Both decorators share this function, so the path says whether a translation was asked for.
    refused = _engine_refusal(served, language, task,
                              translating=request.url.path.endswith("/translations"))
    if refused is not None:
        log.info("refused: %s, language=%r, task=%r", served, language, task)
        return refused

    raw = await file.read()
    if not raw:
        return JSONResponse({"error": {"message": "empty file", "type": "invalid_request_error"}}, 400)
    if len(raw) > MAX_UPLOAD_MB * 1024 * 1024:
        return JSONResponse(
            {"error": {"message": f"file exceeds {MAX_UPLOAD_MB} MB", "type": "invalid_request_error"}}, 413
        )

    suffix = os.path.splitext(file.filename or "in.wav")[1] or ".wav"
    job_id = uuid.uuid4().hex[:12]
    tmp = f"/tmp/asr-{job_id}{suffix}"
    await asyncio.to_thread(_write_file, tmp, raw)

    temp_val = None
    try:
        if temperature not in ("", None) and float(temperature) > 0:
            temp_val = [float(temperature)]
    except (TypeError, ValueError):
        temp_val = None

    rec = {
        "id": job_id,
        "filename": file.filename or f"api{suffix}",
        "bytes": len(raw),
        "status": "running",
        "created_at": _now(),
        "started_at": _now(),
        "finished_at": None,
        "duration_s": None, "processing_s": None, "speed": None,
        "language": None, "language_probability": None,
        "task": "translate" if task == "translate" else "transcribe",
        "model": served,
        "segment_count": None, "text": None, "error": None,
        "source": "api",
    }
    await asyncio.to_thread(_append_job_locked, rec)
    # OpenAI only allows the field with verbose_json; json/text decode exactly as before
    words_asked = (response_format or "json").lower() == "verbose_json" and "word" in (timestamp_granularities or ())

    # Everything that touches the GPU (and the jsonl store) runs off the event loop: a model load takes
    # seconds, and a blocked loop is what made `/health` time out and the app mark this worker offline.
    try:
        segments, info, elapsed, evicted_text = await asyncio.to_thread(
            _infer, served, tmp, language, task, prompt, temp_val, job_id,
            words_asked
        )
    except VRAMInsufficient as exc:
        log.error("transcription failed: %s", exc)
        await _fail_job(job_id, str(exc))
        return _vram_insufficient(exc)
    except Exception as exc:  # noqa: BLE001
        log.exception("transcription failed")
        await _fail_job(job_id, str(exc))
        return JSONResponse({"error": {"message": str(exc), "type": "server_error"}}, 500)

    text = " ".join(s.text.strip() for s in segments).strip()
    seg_rows = [
        {"id": i, "start": round(s.start, 3), "end": round(s.end, 3), "text": s.text.strip()}
        for i, s in enumerate(segments)
    ]
    try:
        await asyncio.to_thread(
            _update_job,
            job_id, status="done", finished_at=_now(),
            duration_s=round(info.duration, 3), processing_s=round(elapsed, 2),
            speed=round(info.duration / elapsed, 1) if elapsed else 0.0,
            language=info.language, language_probability=round(info.language_probability, 3),
            segment_count=len(seg_rows), segments=seg_rows, text=text,
        )
    except KeyError:
        pass

    log.info(
        "ok dur=%.1fs lang=%s p=%.2f segs=%d in %.1fs (%.1fx) model=%s",
        info.duration, info.language, info.language_probability, len(segments), elapsed,
        (info.duration / elapsed) if elapsed else 0, served,
    )

    fmt = (response_format or "json").lower()
    if fmt == "text":
        return PlainTextResponse(text)
    if fmt == "srt":
        return PlainTextResponse(_srt(seg_rows), media_type="application/x-subrip")
    if fmt == "vtt":
        return PlainTextResponse(_vtt(seg_rows), media_type="text/vtt")

    body = {
        "text": text,
        "task": "translate" if task == "translate" else "transcribe",
        "language": info.language,
        "duration": round(info.duration, 3),
        "processing_seconds": round(elapsed, 2),
        "model": served,
        # additive (2026-10-26): a resident clean-up model was dropped so this transcription could fit
        "evicted_text_model": bool(evicted_text),
    }
    if note:
        body["served_by_note"] = note
    if fmt == "verbose_json":
        # additive (bug batch, BUG-10): the app's Auto detection votes on these instead of trusting a bare guess
        body["language_probability"] = round(float(getattr(info, "language_probability", 0.0) or 0.0), 4)
        body["language_probs"] = _top_language_probs(info)
        body["segments"] = [
            {
                "id": s["id"], "start": s["start"], "end": s["end"], "text": s["text"],
                "avg_logprob": round(getattr(segments[i], "avg_logprob", 0.0) or 0.0, 4),
                "no_speech_prob": round(getattr(segments[i], "no_speech_prob", 0.0) or 0.0, 4),
            }
            for i, s in enumerate(seg_rows)
        ]
        if "word" in (timestamp_granularities or ()):     # OpenAI shape; Parakeet segments carry no words -> empty list
            body["words"] = [{"word": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3)}
                             for s in segments for w in (getattr(s, "words", None) or [])]
    return JSONResponse(body)


# ---------------------------------------------------------------- static dashboard

_load_jobs()
if os.path.isdir(STATIC_DIR):
    @app.get("/")
    def index():
        return FileResponse(os.path.join(STATIC_DIR, "index.html"))

app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get(DASHBOARD_PATH, include_in_schema=False)
def dashboard_session(request: Request, ticket: str = ""):
    """Exchange an app-issued ticket for a session cookie, then get the ticket out of the URL.

    Public on purpose (`PUBLIC_PATHS`): the ticket *is* the credential here, and this route is the only way to
    turn it into the cookie the dashboard's API calls ride on. A ticket is spent on the first exchange
    (`_consume_ticket`), so a second use — a reload, a shared link, a browser prefetch — answers 401 with a clean
    page that offers no token field. Never echoes the ticket, and the response is never cached.
    """
    if not WORKER_TOKEN:
        # Old unauthenticated worker: there is no secret to exchange, and every API route is already open.
        return RedirectResponse("/", status_code=302)
    if not ticket:
        return _session_page("This page needs a link from the app.")
    payload = verify_ticket(ticket)
    # A spent jti and a bad signature get the same page: never say which, and never echo the value.
    if payload is None or not _consume_ticket(payload["jti"], payload["exp"]):
        return _session_page("That sign-in link has expired or was already used.")
    response = RedirectResponse("/", status_code=302)
    response.set_cookie(SESSION_COOKIE, sign_session(payload["wid"]) or "", max_age=SESSION_TTL_S, path="/",
                        httponly=True, samesite="lax", secure=_is_https(request))
    response.headers["Cache-Control"] = "no-store"
    log.info("dashboard session started")
    return response


@app.post(LOGOUT_PATH, include_in_schema=False)
def dashboard_logout(request: Request):
    """Sign out of an app-issued session: drop the cookie (`Path=/`, `Max-Age=0`) and go back to the page.

    Public (`PUBLIC_PATHS`) because deleting a cookie grants nothing and must still work after the session has
    expired — otherwise a stale cookie would need a devtools visit. A request that *carries* a session is held
    to the same same-origin rule as every other cookie-authenticated write, so a cross-site form cannot sign the
    owner out either. Rotating `WORKER_TOKEN` on the worker revokes every session at once (the cookie is signed
    with it), which is the answer when a cookie may have leaked.
    """
    if request.cookies.get(SESSION_COOKIE) and not _same_origin(request):
        log.warning("refused a cross-origin %s %s authenticated by a dashboard session",
                    request.method, request.url.path)
        return _cross_origin_response()
    response = RedirectResponse("/", status_code=302)
    response.delete_cookie(SESSION_COOKIE, path="/")        # Max-Age=0 + expires at the epoch
    response.headers["Cache-Control"] = "no-store"
    log.info("dashboard session ended")
    return response


def _preload() -> None:
    """Warm the default model so the first live request does not pay the load. Safe to fail."""
    with _model_lock:
        try:
            CACHE.acquire(DEFAULT_MODEL)
        except Exception as exc:  # noqa: BLE001 - missing files / no VRAM: the request path reports it
            log.warning("preload of %s failed (%s); the first request will retry", DEFAULT_MODEL, exc)


def _idle_loop() -> None:
    while True:
        time.sleep(10)
        try:
            dropped = CACHE.maybe_idle_unload()
            if dropped:
                log.info("idle unload: %s", ", ".join(dropped))
        except Exception:  # noqa: BLE001 - never let the loop die
            log.exception("idle check failed")
        try:
            if TEXT_RUNTIME.maybe_idle_unload():
                log.info("idle unload: text model")
        except Exception:  # noqa: BLE001 - never let the loop die
            log.exception("text idle check failed")
        try:
            if TTS_RUNTIME.maybe_idle_unload():
                log.info("idle unload: TTS model")
        except Exception:  # noqa: BLE001 - never let the loop die
            log.exception("tts idle check failed")


def _text_probe() -> None:
    """Probe the runtime before the server accepts requests: two short `llama-server` queries (~1 s).

    Called from the startup event (not from `/health`): the app probes the worker with a 3 s timeout, and
    a binary that cannot run must show up as `runtime.installed: false` rather than as a slow worker.
    """
    try:
        caps = TEXT_RUNTIME.capabilities()
        log.info("built-in text model: runtime=%s installed=%s gpu_offload=%s wired=%s",
                 textruntime.PACKAGE, caps.get("installed"), caps.get("gpu_offload"),
                 textruntime.WIRED)
    except Exception:  # noqa: BLE001 - a broken binary must not stop the worker
        log.exception("text runtime probe failed")


def _parakeet_probe() -> None:
    """One line about the second engine (P11 S1a): provider, which file set, the ONNX Runtime providers.

    Never loads weights and never fails the boot: an image without onnx-asr, or a card whose CUDA EP cannot
    load, must still serve Whisper.
    """
    try:
        provider = models.parakeet_provider()
        info = parakeet.ParakeetEngine.probe("cuda" if provider == "auto" else provider)
        log.info("parakeet: present=%s provider=%s files=%s probe=%s",
                 models.present(models.PARAKEET_ID), provider, "+".join(models.parakeet_quantizations()), info)
    except Exception:  # noqa: BLE001 - a broken engine must not stop the worker from starting
        log.warning("parakeet probe failed", exc_info=True)


@app.on_event("startup")
def _startup() -> None:
    _log_security()
    threading.Thread(target=_idle_loop, daemon=True, name="idle-unload").start()
    _text_probe()
    _parakeet_probe()
    # #49: a worker killed mid-download left a `.part` behind; nothing else would ever remove it. Startup
    # is the one moment no download can be running, so this can never pull a file from under a stream.
    try:
        textmodels.sweep_partials()
    except Exception:  # noqa: BLE001 - a messy volume must not stop the worker from starting
        log.warning("could not sweep the partial text-model files", exc_info=True)
    try:
        ttsmodels.sweep_partials()
    except Exception:  # noqa: BLE001 - a messy volume must not stop the worker from starting
        log.warning("could not sweep the partial tts-model files", exc_info=True)
    supported, reason = TTS_RUNTIME.supported()
    log.info("tts: supported=%s installed=%s port=%d idle_unload_min=%s%s", supported,
             ttsmodels.installed(ttsmodels.DEFAULT_ID), TTS_RUNTIME.port, TTS_RUNTIME.idle_unload_min,
             "" if supported else f" ({reason})")
    log.info("idle unload: whisper=%s text=%s tts=%s (saved=%s, %s)",
             *(idletimers.to_wire(IDLE.value(kind)) for kind in idletimers.KINDS), IDLE.saved, IDLE.path)
    if PRELOAD:
        threading.Thread(target=_preload, daemon=True, name="preload").start()
    if models.resolve(DEFAULT_MODEL) is None:
        log.warning("WHISPER_MODEL=%s is not a known model; known: %s", DEFAULT_MODEL,
                    ", ".join(models.KNOWN))
    log.info("models_root=%s default=%s max_loaded=%d idle_unload_min=%s models=%s",
             models.MODELS_ROOT, DEFAULT_MODEL, MAX_LOADED, idletimers.to_wire(IDLE_UNLOAD_MIN),
             [m["id"] for m in _models_info()])


@app.on_event("shutdown")
def _shutdown() -> None:
    """Never leave a llama-server child behind the worker."""
    try:
        TTS_RUNTIME.shutdown()
    except Exception:  # noqa: BLE001 - shutting down must finish
        log.warning("could not stop the TTS child", exc_info=True)
    try:
        TEXT_RUNTIME.unload("shutdown")
    except Exception:  # noqa: BLE001 - shutting down must finish
        log.warning("could not stop the text child", exc_info=True)
    try:
        TEXT_RUNTIME.kill_orphans("shutdown")
    except Exception:  # noqa: BLE001
        log.warning("could not sweep text children", exc_info=True)


# ---------------------------------------------------------------- access log


class _QuietPolls(logging.Filter):
    """Drop the dashboard's *successful* poll lines from `uvicorn.access` — and nothing else.

    `/api/stats` is polled every 500 ms by the dashboard (7,200 access lines an hour) and `/api/system`
    every 1.5 s, which buries every line that matters. Only `GET` + `200` on exactly those two paths is
    silenced: every 4xx/5xx, `/health`, `/v1/*`, uploads and every write still logs, and the log level and
    uvicorn's logging setup are untouched. uvicorn passes `(client, method, path, version, status)`; a
    different shape is logged rather than raising inside the logger. The token lives in a request header,
    so no filtered (or kept) line can contain it, and nothing here formats `record.args`.
    """

    PATHS = ("/api/stats", "/api/system")

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            _client, method, path, _version, status = record.args
            return not (method == "GET" and str(path).split("?", 1)[0] in self.PATHS
                        and int(status) == 200)
        except (TypeError, ValueError):
            return True                     # unknown shape/values: keep the line instead of raising


class _RedactTickets(logging.Filter):
    """Strip the query string from access lines for the dashboard ticket exchange.

    `GET /dashboard?ticket=<signed ticket>` is the one line uvicorn would log with a credential in it, so the
    path is rewritten to plain `/dashboard` (the line itself is kept: a failed exchange is worth seeing). Only
    that exact path is touched; every other line is passed through untouched, whatever its args shape.
    """

    PATHS = (DASHBOARD_PATH,)

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            client, method, path, version, status = record.args
        except (TypeError, ValueError):
            return True                     # unknown shape: keep the line rather than raise inside the logger
        bare = str(path).split("?", 1)[0]
        if bare in self.PATHS:
            record.args = (client, method, bare, version, status)
        return True


def _quiet_poll_logs() -> None:
    """Install the access-log filters once (safe to call twice).

    `_QuietPolls` drops the dashboard's 2 Hz successes; `_RedactTickets` keeps the dashboard exchange line but
    removes its `?ticket=` query, because a ticket is a credential and uvicorn logs the whole path.
    """
    access = logging.getLogger("uvicorn.access")
    for flt in (_QuietPolls(), _RedactTickets()):
        if not any(isinstance(f, type(flt)) for f in access.filters):
            access.addFilter(flt)


# Installed at **import** time, not only under `__main__`: a worker started as `uvicorn server:app` never runs that
# block and would otherwise log `?ticket=…`. `dictConfig` configures level/handlers and never drops filters, so the
# filters survive uvicorn's logging setup; the call is idempotent, so importing twice or calling it again is a no-op.
_quiet_poll_logs()


if __name__ == "__main__":
    uvicorn.run(app, host=WHISPER_BIND, port=PORT, log_level="info")
