"""`POST /v1/audio/translations` (and `/openai/v1/…`): speech in any language -> English (owner, 29 Oct).

The owner found Whisper's own translate task inaccurate, so the dictation translate key (Mac and Linux, unchanged
clients) runs in this order:

1. Whisper **transcribes** the audio in the spoken language (the normal /v1 transcription job: the requested model
   or `final_model`; Turbo is fine for transcription). A source language of `en` is ignored for a translation
   (auto-detect), so a client set to English still gets an Arabic take translated.
2. Detected English -> that text is the answer ("already English"): no text model, no Large-v3 — **unless** the
   text is positive evidence of Arabic (BUG-1, laptop 30 Oct: Turbo and Large-v3 both detected a 5.6 s Arabic
   clip as `en` p=1.00 and wrote Latin transliteration). `looks_english` refuses only mostly-Arabic script or
   Arabic transliteration (`transliterated`: Arabizi words such as *ana, bidi, yalla, inshallah, bukra*, `3`/`7`
   letters, `al-` prefixes) outweighing the English function words; a terse English command ("Open Spotify")
   stays a pass-through. A refused take goes to the text model; if the model hands the Latin text back unchanged
   it is taken as English after all ("already English"), otherwise its translation is the answer. Its Large-v3
   backup runs with the source fixed to Arabic (the app's only other language): `auto` would say `en` again.
3. Otherwise the **System → Wording text model** translates the transcript into English: the `/v1/text/translate`
   prompt (`translate.system_prompt("en", terms)`) inside `gpu_share.for_text` (the #54 residency + GPU sharing,
   as clean-up). The deadline grows with the take: `budget()`. A **cloud** source is never used (D3: dictation
   never leaves the machine).
4. The text model off / cloud / not ready, failing, slow, or answering something the guards refuse (empty, a
   preamble only, the source echoed, the dictionary echoed, not English, far too long) -> **Whisper Large-v3**
   translates the same audio in a hidden child job that runs next (`Services.whisper_translate`). Its answer
   passes the language guard too (else 502, never non-English text). 409 `model_not_installed` when Large-v3 is
   missing, 409 `model_not_switchable` when the worker serves its own model.
   BUG-2 (laptop, 30 Oct): when LM Studio **refuses to load** the text model (8 GB card, no room for the KV
   cache), Whisper is released on the worker (`gpu_share.free_whisper_after_failed_load`) and the load is tried
   once more; if it still can't load, the note says why: "text model couldn't load: <reason> — translated by
   Whisper large-v3".

History: one take = one row. The take's job ends as `task: "translate"` whose segments are the English that was
pasted, with the transcript as spoken in `source_text` and the path in `model_note`; the backup child is removed
once its result is copied. A failed translation — the transcription failing or timing out, any backup error, or the
request going away at any step — removes the take's row (the client keeps its audio for Retry). The take's audio is
held past completion (audio retention 0) until the flow is over: the retention sweep skips held takes, and auto
clean-up never runs on one (its English replaces the segments; a cleaned copy made meanwhile is dropped). After a
restart mid-flow, `recover` removes the orphan child and releases the hold; the take stays as its transcript.

No transcript or translated text is ever logged: only reasons, languages and lengths.

The console's `/api/jobs task=translate` is a different feature (a whole recording translated by Whisper, with
timestamps per segment) and keeps the Whisper translate task on Large-v3 (`models.for_task`).
"""
import asyncio
import logging
import re

from .dictation_cleanup import CANCEL_GRACE_SEC, _PENDING, _forget, strip_preamble, vocabulary_echo
from .exports import to_flat_text
from .gpu_share import load_failed, load_reason, memory_failure
from .models import DISPLAY
from .text_models import TextModelError, thinking_task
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
# BUG-1 (QA-1/QA-2, review W3a, round 3 W3): an "en" detection is distrusted only on POSITIVE evidence of Arabic
# written in Latin letters. Evidence needs at least one STRONG mark (a strong word, an Arabizi digit letter or a
# lower-case al-/el-/il- prefix); weak words (also short English / other words) only add to it. The total must beat
# the number of distinct English function words (never "a", "an", "in", "i": they occur in transliteration too).
# A capitalised word that does not start a sentence is a proper noun ("Call Ana", "Play Habibi", "Souq Waqif") and
# counts for nothing: an ambiguous name is taken as English (the cheap pass-through) — docs/API-CONTRACT.md.
EN_WORDS = frozenset("""
the and or but if so of to on at by for from with about as into over after before than then
me my mine we us our you your he him his she her it its they them their this that these those there here
is am are was were be been being do does did done have has had will would can could should shall may might must
not no yes ok okay please thanks thank hello hey sorry bye what when where who whom why how which
just also all some any more very too up out now let lets i'm it's don't can't i'll we'll that's
""".split())
ARABIZI_STRONG = frozenset("""
ana inta enta inti enti ihna ehna e7na howa huwa hiya heya bidi biddi baddi bidna yalla yallah habibi habibti
inshallah inshalla insha'allah mashallah wallah wallahi bukra bukrah bokra tastati shukran shokran mish
akhi ukhti alaikum alaykum assalamu assalam salamu rahmatullah fadlak fadlik kifak kifik keefak kaifa kayfa
lesh leish ahlan marhaba mabrook mabruk mafi fahim fahma aruh arooh rouh souq beit bayt khair kheir
shway shwaya shwayya kteer ktir kaman hayda hayde hatha hadha ahsan tayeb tayyib mumkin momken lazim
lazem yaani khalas tamam ezzay izzay keda kida fein feen wein ayza ayez raye7 rayeh sakker iftah
sallim tusaedni sa3idni tabi tabgha
shinu shino zol dayir dayer kwayis kwais lissa lessa hassa hassi gaed gaid jaa jai shlonak shlonik zain zein
abi abgha agdar baachir bachir wesh keef halak halla alheen
""".split())
ARABIZI_WEAK = frozenset("wa w fi la ma bas hal al el il min ya sha allah ala da shu mesh mush shoo bait kalam haza "
                         "hada tamam".split())
# 3/7/2/5/9 standing for Arabic letters inside a word (ma3a, sa3idni, ra7a); never b2b, w3c, p2p, mp3(s), w3schools
_ARABIZI_DIGIT = re.compile(r"^(?=(?:[a-z]*\d){1}[a-z]*$)(?=.{4,}$)[a-z]*[a-z][23579][a-z][a-z]*$")
DIGIT_FALSE_FRIENDS = frozenset("b2b b2c p2p w3c mp3 mp3s w3schools h2o".split())
_ARTICLE = re.compile(r"\b(?:al|el|il)-[a-z]")                       # al-souq, il-bait (not "Al-Amin": a name)
_SENTENCE_END = re.compile(r"[.!?؟]$")
FALLBACK_LANGUAGE = "ar"                   # the app's only non-English language (ASR_LANGUAGES auto = ar | en)
_WORD = re.compile(r"\w+", re.UNICODE)
_ARABIC = re.compile(r"[؀-ۿݐ-ݿࢠ-ࣿﭐ-﷿ﹰ-﻿]")


class Unavailable(Exception):
    """The text model can't give an English translation; the message is the reason (never the text)."""


class Echoed(Unavailable):
    """The text model handed the (Latin-script) source back unchanged (guard:same)."""


class CouldNotLoad(Unavailable):
    """BUG-2: LM Studio refused to load the text model (even after Whisper was released); the message is the
    short reason the note shows."""


class TranslateFailed(Exception):
    """The take can't be translated: an HTTP status, a message and an OpenAI error code."""

    def __init__(self, status: int, message: str, code: str | None = None):
        super().__init__(message)
        self.status, self.code = status, code


def note_text_model(label: str) -> str:
    return f"transcribed, then translated by {label}"


def note_whisper(model: str | None, load_error: str | None = None) -> str:
    name = DISPLAY.get(model, model or "its own model")
    if load_error:
        return f"text model couldn't load: {load_error} — translated by Whisper {name}"
    return f"translated by Whisper {name} (text model unavailable)"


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


def _tokens(text: str) -> list[tuple[str, bool]]:
    """(word in lower case, is a proper noun) — a capitalised word not at the start of a sentence."""
    text = (text or "").replace("\u2019", "'").replace("\u2018", "'")          # review S2: typographic apostrophes
    out, start = [], True
    for m in re.finditer(r"[\w']+[.!?؟]?", text, re.UNICODE):
        raw = m.group(0)
        word = raw.rstrip(".!?؟").strip("'")
        if word and any(c.isalpha() for c in word):
            out.append((word.casefold(), word[0].isupper() and not start))
        start = bool(_SENTENCE_END.search(raw))
    return out


def _words(text: str) -> list[str]:
    return [w for w, _ in _tokens(text)]


def arabizi_evidence(text: str) -> tuple[int, int, int, int]:
    """(strong words, digit/prefix marks, weak words, distinct English function words) — proper nouns excluded."""
    strong = marks = weak = 0
    english = set()
    for w, proper in _tokens(text):
        if w in EN_WORDS:
            english.add(w)
        if proper:
            continue
        if w in ARABIZI_STRONG:
            strong += 1
        elif w not in DIGIT_FALSE_FRIENDS and _ARABIZI_DIGIT.match(w):
            marks += 1
        elif w in ARABIZI_WEAK:
            weak += 1
    marks += len(_ARTICLE.findall(text or ""))
    return strong, marks, weak, len(english)


def transliterated(text: str) -> bool:
    """BUG-1: positive evidence that Latin-script text is Arabic written in Latin letters (Arabizi)."""
    strong, marks, weak, english = arabizi_evidence(text)
    evidence = 2 * (strong + marks) + weak
    return strong + marks >= 1 and evidence > english


def weak_evidence(text: str) -> bool:
    """Round 3 W1: little enough Arabizi that a text model's unchanged echo may be believed (≤ 1 strong word,
    no digit letters, no al- prefix)."""
    strong, marks, _, _ = arabizi_evidence(text)
    return strong <= 1 and marks == 0


def _latin_text(text: str) -> bool:
    latin, arabic = _shares(text)
    return latin >= LATIN_MIN_SHARE and arabic <= ARABIC_MAX_SHARE


def looks_english(text: str) -> bool:
    """BUG-1: may a transcript Whisper labelled `en` be returned as it is? Yes unless it is mostly Arabic script
    (the guard's rule) or transliterated Arabic. Pure and cheap; a terse English command stays a pass-through."""
    if not _words(text):
        return True
    return _latin_text(text) and not transliterated(text)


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

    async def run() -> str:
        async with svc.gpu_share.for_text(config, task="translate"):
            with thinking_task("translate"):
                return await text_models.generate(system, text, max_tokens=max_tokens_for(text), timeout=timeout)

    async def work() -> str:
        try:
            return await run()
        except TextModelError as e:
            if not memory_failure(e):              # review W2: "model not found" is not helped by an unload
                raise
            # BUG-2: the load found no room. Free Whisper (even when the URLs didn't prove one machine), retry once
            freed = await svc.gpu_share.free_whisper_after_failed_load(config, task="translate",
                                                                       reason=load_reason(e))
            if freed is None:
                raise
            log.info("dictation translation: %s couldn't load (%s); Whisper released, loading again",
                     label(text_models, config), load_reason(e))
        try:
            reply = await run()
        except TextModelError as e:
            # review W1: did the free help? A load refused again = no; any later failure = the load went through
            svc.gpu_share.retry_outcome(config, not load_failed(e))
            raise
        svc.gpu_share.retry_outcome(config, True)
        return reply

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
        if load_failed(e):
            raise CouldNotLoad(load_reason(e)) from e
        raise Unavailable(_reason(e)) from e
    except Exception as e:                         # never a 500, never the input in the log: Large-v3 is the backup
        raise Unavailable(f"the text model failed ({type(e).__name__})") from e
    out, refused = english_guard(text, reply, terms)
    if refused == "guard:same":
        raise Echoed(refused)
    if refused is not None:
        raise Unavailable(refused)
    return out, label(text_models, config)


async def _settle(svc, job_id: str, segs: list[dict], **fields) -> tuple[dict, list[dict]]:
    """The take's row becomes the translation that was pasted; re-indexed for search."""
    svc.store.replace_segments(job_id, segs, task="translate", **fields)
    _drop_cleanup(svc, job_id)
    try:
        await asyncio.to_thread(svc.search.index_job, job_id)
    except Exception as e:                         # the boot backfill catches up; never fail the take for it
        log.warning("search: re-indexing translated job %s failed (%s)", job_id, type(e).__name__)
    svc.runner.publish(job_id)
    return svc.store.public(job_id), svc.store.segments(job_id)


def _drop_cleanup(svc, job_id: str) -> None:
    """A cleaned copy of the spoken transcript is indexed to segments that are now gone: it goes with them."""
    from .cleanup import CleanupError
    if svc.cleanup.summary(job_id) is None:
        return
    try:
        svc.cleanup.remove(job_id)
    except CleanupError:                           # removed meanwhile: nothing left to drop
        pass


def recover(svc) -> int:
    """Boot: no translation flow survives a restart (its request and waiter died with the app). Its hidden Large-v3
    child is removed before the queue starts, so it never runs for nobody, and the take's audio hold is released
    (audio retention 0 removes it, as at completion). The take keeps its transcript. Returns the children removed."""
    rows = svc.db.all("SELECT id, parent_id FROM jobs WHERE source='translate' AND parent_id IS NOT NULL")
    for r in rows:
        _drop(svc, r["id"])
        svc.runner.release_audio(r["parent_id"])
    return len(rows)


def _drop(svc, job_id: str, keep: bool = False) -> None:
    """A failed translation leaves no row: the take's job and any backup child go (audio included).
    P8.1 `keep`: a dictation entry keeps the take's job as its transcript; only the hidden Large-v3 child goes."""
    try:
        if keep:
            for child in svc.db.all("SELECT * FROM jobs WHERE parent_id=? AND source='translate'", (job_id,)):
                svc.variants._remove_run(child)
        else:
            svc.delete(job_id)
    except Exception as e:
        log.warning("dictation translation: could not remove job %s (%s)", job_id, type(e).__name__)


async def translate_audio(svc, job: dict, wait_sec: float, keep: bool = False) -> tuple[dict, list[dict]]:
    """Steps 2-4 for a finished transcription job (its audio held by the caller). Returns (the take's job, the
    segments to answer with) with `model_note` set; raises TranslateFailed. `keep` (P8.1): a failure leaves the
    take's job as its transcript instead of deleting it."""
    jid = job["id"]
    segs = svc.store.segments(jid)
    text = to_flat_text(segs).strip()
    if not text:
        return job, segs
    language = job.get("language")
    if language == "en":
        if looks_english(text):
            svc.store.update(jid, model_note=NOTE_ENGLISH)
            return svc.store.public(jid), segs
        log.info("dictation translation (job %s, %d chars): detected en, but the text doesn't read as English "
                 "— translating it", jid, len(text))
    # a suspect "en" take: Large-v3 must not auto-detect "en" again (it did on the laptop) — fix the source
    backup_language = FALLBACK_LANGUAGE if language == "en" else None
    load_error = None
    try:
        english, name = await by_text_model(svc, text)
    except Echoed:
        if backup_language is not None and _latin_text(text) and weak_evidence(text):
            # QA-1: a take Whisper called English with little Arabizi evidence, handed back unchanged by the text
            # model, is English after all (round 3 W1: strong evidence echoed still goes to Large-v3 with ar)
            log.info("dictation translation (job %s): the text model kept it as it was — already English", jid)
            svc.store.update(jid, model_note=NOTE_ENGLISH)
            return svc.store.public(jid), segs
        load_error = None
        log.info("dictation translation (job %s, %s, %d chars): text model not used (guard:same) — Large-v3 "
                 "translates", jid, language, len(text))
    except Unavailable as e:
        load_error = str(e) if isinstance(e, CouldNotLoad) else None
        log.info("dictation translation (job %s, %s, %d chars): text model not used (%s) — Large-v3 translates",
                 jid, language, len(text), e)
    else:
        log.info("dictation translation (job %s, %s -> en): %d -> %d chars by the text model",
                 jid, job.get("language"), len(text), len(english))
        end = max((s["end"] for s in segs), default=0.0)
        return await _settle(svc, jid, [{"start": 0.0, "end": end, "text": english}], source_text=text,
                             model_note=note_text_model(name))
    return await _backup(svc, jid, text, wait_sec, language=backup_language, load_error=load_error, keep=keep)


def _backup_segments(svc, child_id: str) -> list[dict]:
    """QA-3: the Large-v3 child's English. The filler/hallucination filters ran on it as on any job; when they left
    nothing (a short take whose whole translation is "Thank you."), the filtered segments are the answer — the
    take was spoken and the translation is all there is."""
    kept = svc.store.segments(child_id)
    if kept:
        return kept
    every = svc.store.segments(child_id, include_filtered=True)
    return [{k: s.get(k) for k in ("idx", "start", "end", "text", "speaker")} for s in every if (s["text"] or "").strip()]


async def _backup(svc, jid: str, text: str, wait_sec: float, *, language: str | None = None,
                  load_error: str | None = None, keep: bool = False) -> tuple[dict, list[dict]]:
    from .services import IngestError
    try:
        child = await svc.whisper_translate(jid, language=language)
    except IngestError as e:
        _drop(svc, jid, keep)
        raise TranslateFailed(e.status, str(e), e.code) from e
    try:
        done = await svc.runner.wait_terminal(child["id"], wait_sec)
    except BaseException:
        _drop(svc, jid, keep)                            # the request gave up: no orphan Large-v3 run, no stray row
        raise
    if done is None or done["status"] != "done":
        status = done["status"] if done else "deleted"
        error = (done or {}).get("error") or f"the Large-v3 translation {status}"
        _drop(svc, jid, keep)                            # takes the child with it (cancelled if still running)
        if status in ("queued", "running"):
            raise TranslateFailed(504, f"translation still {status} after {wait_sec:g} s", "timeout")
        raise TranslateFailed(500, error, status)
    english_segs = _backup_segments(svc, done["id"])
    out = to_flat_text(english_segs)
    english, refused = english_guard(text, out, [], whisper=True)
    if refused not in (None, "guard:empty"):       # QA-3: an empty answer is answered empty (200), never a 502
        log.info("dictation translation (job %s): Whisper's answer refused (%s)", jid, refused)
        _drop(svc, jid, keep)
        raise TranslateFailed(502, "Couldn't translate — Whisper's translation isn't English", "not_english")
    child_row = svc.store.row(done["id"])
    result = await _settle(svc, jid, english_segs, source_text=text, model=child_row["model"],
                           transcribed_by=child_row["transcribed_by"],
                           model_note=note_whisper(child_row["model"], load_error))
    _drop(svc, done["id"])
    return result
