"""LFM3-Audio 2B (Q8_0) text-to-speech on our CUDA worker (P10 stage MT; English voices DR-1, 30 Oct).

The model runs in the worker's own llama-server child (worker/cuda/README.md, "Text-to-speech"); the app only
calls `POST /tts/speak` and forwards the streamed PCM (s16le, 24 kHz, mono). Voices are fixed: `ar_female`
(the engine default) and `ar_male` map to the worker's `female`/`male` with `lang: ar`; `en_female` (the English
default) and `en_male` to the same voices with `lang: en`. The seed is fixed (424242), so the same sentence always
sounds the same. A listener speaks one language: it offers the voices tagged with it (`tts.voices_for`), and its
default is the engine default when that speaks the language, else the language's first voice (`en_female`).

Worker choice: the listener's worker when it names one (disabled or gone -> offline, never a silent switch), else
the first enabled worker whose `/health` `tts` block says `supported`. The block is cached a few seconds per worker
so a long answer does not cost a `/health` per sentence. While that block does not say `loaded`, the request waits
up to TTS_FIRST_BYTE_SEC (default 75 s) for its first byte — a cold load — and TTS_ENGINE_TIMEOUT_SEC after that.

VRAM (owner default): speech never evicts LM Studio, so a 507 is `no_vram` straight away — no GpuShare retry.

Never logs the text, and never puts it in an error.
"""
import logging
import time
from contextlib import aclosing

from .tts import CHANNELS, RATE, WIDTH, TtsVoice, encodable
from .utterance import EngineError
from .worker_client import (TTS_SEED, WorkerAuthError, WorkerBusy, WorkerError, WorkerOffline, WorkerTimeout,
                            WorkerTtsError, align_s16, tts_first_byte_timeout)

log = logging.getLogger(__name__)

MODEL_ID = "lfm3-audio-2b-q8"
VERSION = "Q8_0"
SEED = TTS_SEED
VOICES = (TtsVoice("ar_female", "Arabic — female", ("ar",), VERSION, default=True),
          TtsVoice("ar_male", "Arabic — male", ("ar",), VERSION),
          TtsVoice("en_female", "English — female", ("en",), VERSION),
          TtsVoice("en_male", "English — male", ("en",), VERSION))
# listener voice -> the worker's (voice, lang)
VOICE_MAP = {"ar_female": ("female", "ar"), "ar_male": ("male", "ar"),
             "en_female": ("female", "en"), "en_male": ("male", "en")}

STATUS_TTL_SEC = 5.0

# worker `/tts/*` codes -> Wyoming error codes (utterance.ENGINE_CODES)
_TTS_CODES = {"not_supported": "engine_unavailable", "model_missing": "model_missing",
              "vram_insufficient": "no_vram", "child_failed": "offline", "timeout": "timeout",
              "text_too_long": "text_too_long"}
# selection failure -> state() reason
_REASONS = {"engine_unavailable": "not_supported", "offline": "offline"}


class Lfm3Engine:
    engine = "lfm3"
    model_id = MODEL_ID
    rate = RATE
    width = WIDTH
    channels = CHANNELS
    max_part_chars = 300

    def __init__(self, pool, worker_id: str | None = None, *, status_ttl: float = STATUS_TTL_SEC,
                 gpu_share=None):
        self.pool = pool                  # workers.WorkerPool
        # 2026-10-30: the owner's pipeline (voice → STT → answer → TTS) needs the chat model off the card before a
        # spoken reply: on 8 GB LFM3 never fits beside the answer's model, and the console showed
        # "No room on the GPU" (507) instead of speaking. Best effort; None = no GPU sharing configured.
        self.gpu_share = gpu_share
        self.worker_id = worker_id or None
        self.status_ttl = status_ttl
        self._status: dict[str, tuple[float, str, dict | None]] = {}   # row id -> (at, "ok"|reason, tts block)

    # --- descriptive ---
    def voices(self) -> list[TtsVoice]:
        return list(VOICES)

    def program(self, listener_name: str) -> dict:
        return {"attribution": {"name": "Liquid AI", "url": "https://huggingface.co/LiquidAI/LFM3-Audio-2B-GGUF"},
                "description": "LFM3-Audio 2B (English and Arabic voices)", "version": VERSION}

    # --- state ---
    async def state(self) -> tuple[bool, str | None]:
        """(ready, reason): reason is model_missing | offline | not_supported | loading | None. An installed model
        that is not running is ready — `/tts/speak` loads it."""
        try:
            _row, tts = await self._select()
        except EngineError as e:
            return False, _REASONS.get(e.code, "offline")
        if tts.get("state") == "not_supported":
            return False, "not_supported"
        if not tts.get("installed"):
            return False, "model_missing"
        if tts.get("state") == "starting":
            return False, "loading"
        if tts.get("state") == "failed":         # restart budget spent: the owner has to unload or fix it
            return False, "offline"
        return True, None

    # --- speech ---
    async def synthesize(self, part: str, voice: str):
        """PCM s16le 24 kHz mono for one part, in whole samples, as the worker streams it."""
        mapped = VOICE_MAP.get(voice)
        if mapped is None or not encodable(part) or not part.strip():
            raise EngineError("error")            # the server resolves voices first; nothing unknown is sent
        row, tts = await self._select()
        if self.gpu_share is not None and tts.get("loaded") is not True:
            # make room on the card first: the chat model that just answered is still resident for a few seconds
            # (the proxy's grace), and the worker's own Whisper gives its room back inside /tts/speak.
            try:
                await self.gpu_share.prepare_need(worker_id=row["id"], need_mb=tts.get("vram_mb"),
                                                  model=f"tts:{MODEL_ID}", task="tts")
            except Exception:                     # a GPU-sharing decision never costs the sentence
                log.warning("tts lfm3: could not make room on the GPU", exc_info=True)
        client = self.pool.client(row)
        # a model that is not running yet loads inside /tts/speak (up to the worker's 60 s ready wait)
        first = None if tts.get("loaded") is True else tts_first_byte_timeout()
        try:
            async with aclosing(client.tts_speak(part, mapped[0], mapped[1], SEED, model_id=MODEL_ID,
                                                 first_byte_timeout=first)) as speak, \
                    aclosing(align_s16(speak)) as pcm:
                async for chunk in pcm:
                    yield chunk
        except WorkerTimeout as e:
            log.warning("tts lfm3: %s timed out", row["name"])
            raise EngineError("timeout") from e
        except (WorkerOffline, WorkerAuthError) as e:
            self._status.pop(row["id"], None)
            log.warning("tts lfm3: %s unreachable (%s)", row["name"], type(e).__name__)
            raise EngineError("offline") from e
        except WorkerBusy as e:
            raise EngineError("busy") from e
        except WorkerTtsError as e:
            code = _TTS_CODES.get(e.code, "error")
            if code in ("engine_unavailable", "offline"):
                self._status.pop(row["id"], None)
            log.warning("tts lfm3: %s answered %s %s", row["name"], e.status, e.code)
            raise EngineError(code) from e
        except WorkerError as e:
            log.warning("tts lfm3: %s failed (%s)", row["name"], type(e).__name__)
            raise EngineError("error") from e

    # --- worker choice ---
    async def _select(self) -> tuple[dict, dict]:
        """(row, tts block) of the worker to speak on, or EngineError offline / engine_unavailable."""
        if self.worker_id:
            row = self.pool.store.row(self.worker_id)
            if row is None or not row["enabled"]:
                raise EngineError("offline")
            verdict, tts = await self._worker_status(row)
            if verdict != "ok":
                raise EngineError("engine_unavailable" if verdict == "not_supported" else "offline")
            return row, tts
        unsupported = False
        for row in self.pool.store.rows():
            if not row["enabled"]:
                continue
            verdict, tts = await self._worker_status(row)
            if verdict == "ok":
                return row, tts
            unsupported = unsupported or verdict == "not_supported"
        raise EngineError("engine_unavailable" if unsupported else "offline")

    async def _worker_status(self, row) -> tuple[str, dict | None]:
        """("ok", tts block) | ("not_supported", None) | ("offline", None), cached `status_ttl` seconds."""
        hit = self._status.get(row["id"])
        if hit and time.monotonic() - hit[0] < self.status_ttl:
            return hit[1], hit[2]
        verdict, tts = "offline", None
        client = self.pool.client(row)
        try:
            if not hasattr(client, "tts_status"):        # e.g. the pool's NoWorker
                raise WorkerTtsError("not_supported")
            block = await client.tts_status()
            if not isinstance(block, dict) or block.get("supported") is not True:
                verdict = "not_supported"
            else:
                verdict, tts = "ok", block
        except WorkerTtsError as e:
            verdict = "not_supported" if e.code == "not_supported" else "offline"
        except WorkerError as e:
            log.info("tts lfm3: %s status unavailable (%s)", row["name"], type(e).__name__)
        self._status[row["id"]] = (time.monotonic(), verdict, tts)
        return verdict, tts


__all__ = ["Lfm3Engine", "VOICES", "VOICE_MAP", "MODEL_ID", "SEED"]
