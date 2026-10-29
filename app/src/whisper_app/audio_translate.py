"""`POST /v1/audio/translations` (and `/openai/v1/…`): speech in any language -> English (owner, 29 Oct).

The owner found Whisper's own translate task inaccurate, so the dictation translate key (Mac and Linux, unchanged
clients) runs in this order:

1. Whisper **transcribes** the audio in the spoken language (the normal /v1 transcription job: the requested model
   or `final_model`; Turbo is fine for transcription). A source language of `en` is ignored for a translation
   (auto-detect), so a client set to English still gets an Arabic take translated.
2. Detected English -> that text is the answer ("already English"): no text model, no Large-v3.
3. Otherwise the **System → Wording text model** translates the transcript into English: the `/v1/text/translate`
   prompt (`translate.system_prompt("en", terms)`) inside `gpu_share.for_text` (the #54 residency + GPU sharing,
   as clean-up). The deadline grows with the take: `budget()`. A **cloud** source is never used (D3: dictation
   never leaves the machine).
4. The text model off / cloud / not ready, failing, slow, or answering something the guards refuse (empty, a
   preamble only, the source echoed, the dictionary echoed, not English, far too long) -> **Whisper Large-v3**
   translates the same audio in a hidden child job that runs next (`Services.whisper_translate`). Its answer
   passes the language guard too (else 502, never non-English text). 409 `model_not_installed` when Large-v3 is
   missing, 409 `model_not_switchable` when the worker serves its own model.

History: one take = one row. The take's job ends as `task: "translate"` whose segments are the English that was
pasted, with the transcript as spoken in `source_text` and the path in `model_note`; the backup child is removed
once its result is copied. A failed translation removes the take's row (the client keeps its audio for Retry).
The take's audio is held past completion (audio retention 0) until the flow is over.

No transcript or translated text is ever logged: only reasons, languages and lengths.

The console's `/api/jobs task=translate` is a different feature (a whole recording translated by Whisper, with
timestamps per segment) and keeps the Whisper translate task on Large-v3 (`models.for_task`).
"""
import asyncio
import logging
import re

from .dictation_cleanup import CANCEL_GRACE_SEC, _PENDING, _forget, strip_preamble, vocabulary_echo
from .exports import to_flat_text
from .models import DISPLAY
from .text_models import TextModelError
from .translate import _engine, _model, _reason, _terms, max_tokens_for, system_prompt

log = logging.getLogger(__name__)

# The text-model deadline: BASE (a model load + a short take) plus PER_CHAR per character of transcript, capped so
# the worst case (a long transcription + the full budget + the Large-v3 backup) still fits the clients' 180 s.
TIMEOUT_SEC = 30.0                         # the base; also the clean-up's default deadline
PER_CHAR_SEC = 0.05                        # ~20 characters of Arabic per second of generation, with room
MAX_TIMEOUT_SEC = 90.0
LATIN_MIN_SHARE = 0.5                      # of the words: English answers are mostly Latin-script words
ARABIC_MAX_SHARE = 0.5                     # names may stay in Arabic script ("Call محمد tomorrow")
LONG_FACTOR, LONG_SLACK = 4.0, 80          # far longer than the source = an answer, not a translation
NOTE_ENGLISH = "already English"
_WORD = re.compile(r"\w+", re.UNICODE)
_ARABIC = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")


class Unavailable(Exception):
    """The text model can't give an English translation; the message is the reason (never the text)."""


class TranslateFailed(Exception):
    """The take can't be translated: an HTTP status, a message and an OpenAI error code."""

    def __init__(self, status: int, message: str, code: str | None = None):
        super().__init__(message)
        self.status, self.code = status, code


def note_text_model(label: str) -> str:
    return f"transcribed, then translated by {label}"


def note_whisper(model: str | None) -> str:
    return f"translated by Whisper {DISPLAY.get(model, model or 'its own model')} (text model unavailable)"


def budget(text: str) -> float:
    """The text model's deadline for this transcript (seconds)."""
    return min(MAX_TIMEOUT_SEC, TIMEOUT_SEC + PER_CHAR_SEC * len(text or ""))


def _shares(text: str) -> tuple[float, float]:
    """(Latin-script words, Arabic-script words) as shares of the words that have letters."""
    words = [w for w in _WORD.findall(text or "") if any(c.isalpha() for c in w)]
    if not words:
        return 1.0, 0.0
    latin = sum(1 for w in words if all(ord(c) < 0x250 for c in w if c.isalpha()))
    arabic = sum(1 for w in words if _ARABIC.search(w))
    return latin / len(words), arabic / len(words)


def english_guard(original: str, reply, terms, *, whisper: bool = False) -> tuple[str | None, str | None]:
    """(the English text, None) or (None, "guard:<name>"). Pure; reuses the clean-up's preamble/echo rules.
    `whisper=True` (the Large-v3 backup): only empty and language apply — Whisper writes no preamble, and a
    mostly-English take may legitimately come back as it was spoken."""
    out = (reply if isinstance(reply, str) else "").strip() if whisper else \
        strip_preamble(reply if isinstance(reply, str) else "", original)
    if not out:
        return None, "guard:empty"
    if not whisper:
        if terms and vocabulary_echo(out, terms):
            return None, "guard:echo"
        if _WORD.findall(out.casefold()) == _WORD.findall(original.casefold()):
            return None, "guard:same"                    # the source came back untranslated
    latin, arabic = _shares(out)
    if arabic > ARABIC_MAX_SHARE or latin < LATIN_MIN_SHARE:
        return None, "guard:language"
    if not whisper and len(out) > LONG_FACTOR * len(original) + LONG_SLACK:
        return None, "guard:length"
    return out, None


def label(text_models, config: dict) -> str:
    return _model(text_models, config) or _engine(config) or "the text model"


async def by_text_model(svc, text: str, timeout: float | None = None) -> tuple[str, str]:
    """(the transcript in English, the model's label) from the Wording text model. Raises Unavailable(reason)."""
    timeout = timeout or budget(text)
    text_models = svc.text_models
    config = text_models.config()
    ready, reason = text_models.ready()
    if not ready:
        raise Unavailable(f"not ready: {reason or 'no text model'}")
    if config["source"] == "cloud":
        raise Unavailable("the cloud is never used for dictation (D3)")
    terms = _terms(svc.vocabulary)
    system = system_prompt("en", terms)

    async def work() -> str:
        async with svc.gpu_share.for_text(config, task="translate"):
            return await text_models.generate(system, text, max_tokens=max_tokens_for(text), timeout=timeout)

    task = asyncio.create_task(work(), name="dictation-translate")
    try:
        done, _ = await asyncio.wait({task}, timeout=timeout)
    except asyncio.CancelledError:
        task.cancel()                              # the request went away: the model call goes with it
        raise
    if not done:
        task.cancel()                              # the scope's `finally` unloads our LM Studio instance
        closed, _ = await asyncio.wait({task}, timeout=CANCEL_GRACE_SEC)
        if not closed:
            _PENDING.add(task)
            task.add_done_callback(_forget)
        elif not task.cancelled():
            task.exception()
        raise Unavailable(f"timed out after {timeout:g} s")
    try:
        reply = task.result()
    except TextModelError as e:
        raise Unavailable(_reason(e)) from e
    except Exception as e:                         # never a 500, never the input in the log: Large-v3 is the backup
        raise Unavailable(f"the text model failed ({type(e).__name__})") from e
    out, refused = english_guard(text, reply, terms)
    if refused is not None:
        raise Unavailable(refused)
    return out, label(text_models, config)


async def _settle(svc, job_id: str, segs: list[dict], **fields) -> tuple[dict, list[dict]]:
    """The take's row becomes the translation that was pasted; re-indexed for search."""
    svc.store.replace_segments(job_id, segs, task="translate", **fields)
    try:
        await asyncio.to_thread(svc.search.index_job, job_id)
    except Exception as e:                         # the boot backfill catches up; never fail the take for it
        log.warning("search: re-indexing translated job %s failed (%s)", job_id, type(e).__name__)
    svc.runner.publish(job_id)
    return svc.store.public(job_id), svc.store.segments(job_id)


def _drop(svc, job_id: str) -> None:
    """A failed translation leaves no row: the take's job and any backup child go (audio included)."""
    try:
        svc.delete(job_id)
    except Exception as e:
        log.warning("dictation translation: could not remove job %s (%s)", job_id, type(e).__name__)


async def translate_audio(svc, job: dict, wait_sec: float) -> tuple[dict, list[dict]]:
    """Steps 2-4 for a finished transcription job (its audio held by the caller). Returns (the take's job, the
    segments to answer with) with `model_note` set; raises TranslateFailed."""
    jid = job["id"]
    segs = svc.store.segments(jid)
    text = to_flat_text(segs).strip()
    if not text:
        return job, segs
    if job.get("language") == "en":
        svc.store.update(jid, model_note=NOTE_ENGLISH)
        return svc.store.public(jid), segs
    try:
        english, name = await by_text_model(svc, text)
    except Unavailable as e:
        log.info("dictation translation (job %s, %s, %d chars): text model not used (%s) — Large-v3 translates",
                 jid, job.get("language"), len(text), e)
    else:
        log.info("dictation translation (job %s, %s -> en): %d -> %d chars by the text model",
                 jid, job.get("language"), len(text), len(english))
        end = max((s["end"] for s in segs), default=0.0)
        return await _settle(svc, jid, [{"start": 0.0, "end": end, "text": english}], source_text=text,
                             model_note=note_text_model(name))
    return await _backup(svc, jid, text, wait_sec)


async def _backup(svc, jid: str, text: str, wait_sec: float) -> tuple[dict, list[dict]]:
    from .services import IngestError
    try:
        child = await svc.whisper_translate(jid)
    except IngestError as e:
        _drop(svc, jid)
        raise TranslateFailed(e.status, str(e), e.code) from e
    try:
        done = await svc.runner.wait_terminal(child["id"], wait_sec)
    except BaseException:
        _drop(svc, jid)                            # the request gave up: no orphan Large-v3 run, no stray row
        raise
    if done is None or done["status"] != "done":
        status = done["status"] if done else "deleted"
        error = (done or {}).get("error") or f"the Large-v3 translation {status}"
        _drop(svc, jid)                            # takes the child with it (cancelled if still running)
        if status in ("queued", "running"):
            raise TranslateFailed(504, f"translation still {status} after {wait_sec:g} s", "timeout")
        raise TranslateFailed(500, error, status)
    out = to_flat_text(svc.store.segments(done["id"]))
    english, refused = english_guard(text, out, [], whisper=True)
    if refused is not None:
        log.info("dictation translation (job %s): Whisper's answer refused (%s)", jid, refused)
        _drop(svc, jid)
        raise TranslateFailed(502, "Couldn't translate — Whisper's translation isn't English", "not_english")
    child_row = svc.store.row(done["id"])
    result = await _settle(svc, jid, svc.store.segments(done["id"]), source_text=text, model=child_row["model"],
                           transcribed_by=child_row["transcribed_by"], model_note=note_whisper(child_row["model"]))
    _drop(svc, done["id"])
    return result
