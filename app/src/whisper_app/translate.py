"""P8 (2026-10-24, owner request): translate into a chosen target language.

`/v1/audio/translations` handles **English** (audio_translate.py: transcribe, text model, Large-v3 backup). A dictation client that wants
Arabic→French (or any other pair) transcribes first and then asks the **selected text model** (P3.8 S5, System →
Wording) to translate the text: `POST /v1/text/translate` and `POST /openai/v1/text/translate`, one handler on
both prefixes. English targets keep using `/v1/audio/translations`; this route is for every other target.

The contract is shared with the Mac menu-bar app, so it lives in docs/API-CONTRACT.md ("Dictation translation")
and the shapes here must not drift:

  200  {text, target, source, model, engine, skipped: false}   translated
  200  {text, target, source, model, engine, skipped: true}    source == target: the text comes back untouched
  409  {error: "No text model is configured — pick one in System → Text model", detail: <reason>}
  413  {error: "text is too long (max 20000 characters)", detail: …}
  422  {error: "text is required" | "unsupported target language: xx", detail: …}
  502  {error: "Couldn't translate — <reason>", detail: <reason>}

Auth is the audio routes' own: the app-wide password middleware, **plus** the same `API_KEY` check
`/audio/transcriptions` makes (applied in the route wrapper in `openai_api.build_router`). With `API_KEY` set and
no access password, /v1 is gated by that check alone, so leaving it out would let any LAN client spend the owner's
provider key on a cloud text model.

Prompt: a fixed translator instruction naming the target, plus one line pinning the owner's vocabulary terms
when the vocabulary is on (whole terms only, bounded by the vocabulary budget like `vocabulary.plan`). The text
the owner speaks is the user message; nothing else is sent. The answer is cleaned of whitespace, a single code
fence and a fully-quoted wrapper — never of anything inside it — and an empty answer is a 502, never empty text.

Tests replace `TextModelService.generate`, so no test reaches LM Studio, Ollama, the Mac or a paid provider.

#54: the call is wrapped in a **residency scope** (`TextModelService.begin_run`/`end_run`), so a translation on an
LM Studio source loads its model only when nothing is loaded, unloads the instance it created when the call ends,
and releases the worker's Whisper first when "Unload Whisper while cleaning up" is on — the same lifecycle a
clean-up run has. The card's Test button deliberately does not do the Whisper release.

GS-3: an optional `style` (`light` | `standard` | `formal`) adds the dictation clean-up's style line to the
translator instruction, so a non-English translate take is **one** model call instead of two. A request without
it sends exactly the prompt it always did. GS-1: when GPU sharing freed (or kept) something for the call, the
answer carries it as `gpu` (absent when nothing needed doing).
"""
import logging
import re

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

from .text_models import TextModelError, thinking_task

log = logging.getLogger(__name__)

# The fixed target allowlist (design/whisper-ui decisions, docs/API-CONTRACT.md "Dictation translation"). The
# order is the picker's order in the clients; `NAMES` is the English name the prompt and the UI show.
NAMES = {
    "en": "English", "ar": "Arabic", "fr": "French", "es": "Spanish", "de": "German", "it": "Italian",
    "pt": "Portuguese", "nl": "Dutch", "tr": "Turkish", "ru": "Russian", "uk": "Ukrainian", "pl": "Polish",
    "fa": "Persian", "ur": "Urdu", "hi": "Hindi", "zh": "Chinese", "ja": "Japanese", "ko": "Korean",
    "he": "Hebrew", "sv": "Swedish", "id": "Indonesian", "cs": "Czech", "ro": "Romanian", "el": "Greek",
    "vi": "Vietnamese", "th": "Thai",
}
MAX_TEXT_CHARS = 20000           # one long dictation; the clients split anything longer
MAX_TERMS = 50                   # hard count bound on top of the character budget (never dump 500 terms)
TERM_BUDGET_CHARS = 550          # the vocabulary's own default budget (vocabulary.BUDGET_CHARS)
TERM_PREFIX = "Keep these terms exactly as written and do not translate them: "
BASE_TOKENS, MAX_TOKENS = 512, 8192
TIMEOUT_SEC = 120.0
NO_MODEL_MESSAGE = "No text model is configured — pick one in System → Text model"
_FAILED = "Couldn't translate — "
# The text model's own source -> the contract's `engine` value (two local servers, one engine kind).
ENGINE = {"lmstudio": "local", "ollama": "local", "builtin": "builtin", "cloud": "cloud"}
_FENCE = re.compile(r"\A```[A-Za-z0-9_+-]*[ \t]*\n?(.*?)\n?```\Z", re.S)
_QUOTE = {'"': '"', "'": "'", "«": "»", "“": "”", "‘": "’", "„": "“"}
_CREDS = re.compile(r"//[^/\s@]+@")


class TranslateError(Exception):
    """A user-facing validation failure: the status plus the fixed `error` and its `detail`."""

    def __init__(self, status: int, message: str, detail: str | None = None):
        super().__init__(message)
        self.status = status
        self.detail = detail or message


class TranslateRequest(BaseModel):
    """`source` is the client's hint (null / "auto" when it does not know); it is echoed and used for the
    same-language shortcut, never to force Whisper's job."""
    model_config = ConfigDict(extra="forbid")

    text: str
    target: str
    source: str | None = None
    style: str | None = None


def _err(status: int, message: str, detail: str | None = None) -> JSONResponse:
    return JSONResponse({"error": message, "detail": detail or message}, status_code=status)


def _subtitles_off(live) -> JSONResponse:
    return JSONResponse({"reason": "subtitles_off", "error": live.tr_off, "detail": live.tr_off}, status_code=409)


def _code(value, field: str) -> str:
    """A lowercase ISO 639-1 code from the allowlist, else 422 `unsupported <field> language: <x>`."""
    v = " ".join(str(value or "").split()).lower()
    if v not in NAMES:
        raise TranslateError(422, f"unsupported {field} language: {v}",
                             f"{field} must be one of: {', '.join(NAMES)}")
    return v


def check(text, target, source) -> tuple[str, str, str | None]:
    """(the text to translate, the target code, the source code or None). Raises TranslateError.

    The text is stripped. `source` may be null, "" or "auto" (all mean "the client does not know"), or any code
    from the same allowlist. Target and source are case-insensitive here; the response always carries lowercase.
    """
    body = text.strip() if isinstance(text, str) else ""
    if not body:
        raise TranslateError(422, "text is required", "text must not be empty")
    if len(body) > MAX_TEXT_CHARS:
        raise TranslateError(413, f"text is too long (max {MAX_TEXT_CHARS} characters)",
                             f"text must be at most {MAX_TEXT_CHARS} characters")
    tgt = _code(target, "target")
    if source is None or not str(source).strip() or str(source).strip().lower() == "auto":
        return body, tgt, None
    return body, tgt, _code(source, "source")


def terms_line(terms, budget: int = TERM_BUDGET_CHARS, prefix: str = TERM_PREFIX) -> str:
    """The system-prompt line that pins the vocabulary, or "" when there is nothing to pin.

    Whole terms only, in prompt order, while the block (prefix included) fits `budget`; the first term that does
    not fit and every term after it are dropped — the same rule as vocabulary.plan(), so the list never grows
    into the model's context. `MAX_TERMS` bounds the count as well.
    """
    block, count = "", 0
    for term in terms or []:
        t = " ".join(str(term or "").split())
        if not t:
            continue
        sep = ", " if block else prefix
        if count >= MAX_TERMS or len(block) + len(sep) + len(t) > budget:
            break
        block += sep + t
        count += 1
    return block


def system_prompt(target: str, terms=None, style: str | None = None) -> str:
    """The locked translator instruction for one target, plus the vocabulary line when there are terms, plus
    (GS-3) the clean-up style line when the caller asked for one."""
    head = (f"Translate the user's text into {NAMES[target]} ({target}). "
            f"Reply with the translation only — no notes, no quotes, no preamble. "
            f"Keep names, numbers and technical terms as they are.")
    if style is not None:
        from .dictation_cleanup import translate_style_line   # the style lines live with the clean-up prompt
        head = f"{head}\n{translate_style_line(style)}"
    block = terms_line(terms or [])
    return f"{head}\n{block}" if block else head


def _style(value) -> str | None:
    """None, or one of the clean-up styles (case-insensitive) — else 422 `unsupported style`."""
    from .dictation_cleanup import ACCEPTED_STYLES
    if value is None:
        return None
    v = " ".join(str(value).split()).lower()
    if v not in ACCEPTED_STYLES:
        raise TranslateError(422, f"unsupported style: {v}", f"style must be one of: {', '.join(ACCEPTED_STYLES)}")
    return v


def gpu_line(token) -> dict | None:
    """The `gpu` block for an answer: only when GPU sharing did (or refused) something worth saying."""
    from .gpu_share import GpuShare
    event = (token or {}).get("gpu") if isinstance(token, dict) else None
    if not event or (not event.get("actions") and event.get("outcome") in ("fit", "off", "unknown-memory")):
        return None
    return GpuShare.summary(event)


def max_tokens_for(text: str) -> int:
    """Room for the answer: a translation is about the source's length (Arabic ~2 characters per token),
    bounded so a long dictation can never ask for an unbounded completion."""
    return min(MAX_TOKENS, BASE_TOKENS + len(text or "") // 2)


def clean_reply(reply) -> str:
    """The model's answer without outer whitespace, a single surrounding ``` fence and one fully-quoted wrapper.
    Nothing inside the text is touched — a quote that only appears at one end stays."""
    if not isinstance(reply, str):
        return ""
    text = reply.strip()
    m = _FENCE.match(text)
    if m:
        text = m.group(1).strip()
    if len(text) >= 2 and text[0] in _QUOTE and text[-1] == _QUOTE[text[0]]:
        text = text[1:-1].strip()
    return text


def _reason(error: Exception) -> str:
    """The model's own reason, one line and without credentials (a Base URL could carry user:pass)."""
    text = _CREDS.sub("//", " ".join(str(error).split()))
    return text[:300] or "the text model failed"


def _engine(config: dict) -> str | None:
    """The contract's `engine` for an already-read text-model config (`config()` is read once per request)."""
    return ENGINE.get(config["source"])


def _model(text_models, config: dict) -> str | None:
    """The saved model name; for Built-in (which has no saved name) the model the worker reports running."""
    if config["model"]:
        return config["model"]
    if config["source"] == "builtin":
        try:
            return (text_models.builtin_info_fn() or {}).get("model")
        except Exception:                  # a broken health snapshot must never fail the translation
            log.warning("built-in text model info unavailable", exc_info=True)
    return None


def _terms(vocabulary) -> list[str]:
    """The enabled vocabulary terms in prompt order ([] while the vocabulary is off)."""
    if not vocabulary.enabled():
        return []
    return [r["term"] for r in vocabulary.store.prompt_rows()]


async def translate(request: Request, body: TranslateRequest, entry=None, live=None):
    """POST /v1/text/translate and /openai/v1/text/translate (one handler, both prefixes).

    `live` (a LiveSession, #96 subtitles): the text model is held for the whole session instead of per call, and
    Whisper is never released for it.

    English targets do not need this route — the dictation clients use /v1/audio/translations, which (owner,
    29 Oct) transcribes and then uses this module's prompt itself, with Whisper Large-v3 as the backup.
    """
    svc = request.app.state.services
    try:
        text, target, source = check(body.text, body.target, body.source)
        requested = _style(body.style)
    except TranslateError as e:
        return _err(e.status, str(e), e.detail)
    # P8.1 item 2: `auto` resolves to a tone; `plain` and `off` translate with no style line (no model clean-up)
    tone = None
    style = None
    if requested is not None:
        from .dictation_cleanup import pick_tone
        resolved, tone = pick_tone(request.app.state.services, requested, getattr(request, "headers", None), entry)
        style = resolved if resolved not in ("plain", "off") else None
    text_models = svc.text_models
    config = text_models.config()          # one read per request: no source/health lookup repeated per field
    if source is not None and source == target:
        # Nothing to translate: the client asked for the language it already has. No model call, no model needed.
        return {"text": text, "target": target, "source": source, "model": _model(text_models, config),
                "engine": _engine(config), "skipped": True}
    try:
        config = await text_models.translate_config()     # Translate with: the saved model, or its own source/model
    except TextModelError as e:
        return _err(409, NO_MODEL_MESSAGE, _reason(e))
    kw = {"config": config} if config.get("override") else {}
    system = system_prompt(target, _terms(svc.vocabulary), style)
    # #54: one translation is a run of its own — the same residency a clean-up has. Before the call the worker
    # releases Whisper (when "Unload Whisper while cleaning up" is on) and an LM Studio model is loaded only if
    # it was not loaded; when the call ends the instance **we** loaded is unloaded. The resolved config is the
    # one the call below uses (`generate()` re-reads the same saved choice), so the scope always matches it.
    token = None
    try:
        if live is not None:
            async with live.tr_lock:                  # one hold per session, even when two lines arrive together
                if live.tr_off:                   # ended / 507 while we waited for the lock
                    return _subtitles_off(live)
                if live.tr_token is None:
                    held = await text_models._hold(config, release_whisper=False, task="translate")
                    if live.tr_off:               # session ended / 507 during the (slow) hold: nobody else will release it
                        await text_models.end_run(held)
                        return _subtitles_off(live)
                    live.tr_token = held
        else:
            token = await text_models.begin_run(config, task="translate")
        with thinking_task("translate"):
            reply = await text_models.generate(system, text, max_tokens=max_tokens_for(text), timeout=TIMEOUT_SEC, **kw)
    except TextModelError as e:
        why = _reason(e)
        if live is not None and live.tr_off:          # the hold was released under the call: say why, not a vague 502
            return _subtitles_off(live)
        log.warning("text translation into %s failed (%s): %s", target, e.status, why)
        return _err(502, _FAILED + why, why)
    except Exception as e:                 # never a 500 with a traceback: the dictation client shows the error
        if live is not None and live.tr_off:
            return _subtitles_off(live)
        log.warning("text translation into %s crashed (%s)", target, type(e).__name__)   # no traceback: no text
        why = f"the text model failed ({type(e).__name__})"
        return _err(502, _FAILED + why, why)
    finally:
        await text_models.end_run(token)
    out = clean_reply(reply)
    if not out:
        return _err(502, _FAILED + "the model returned no text", "the model returned no text")
    answer = {"text": out, "target": target, "source": source, "model": _model(text_models, config),
              "engine": _engine(config), "skipped": False}
    if requested is not None:
        answer["style"] = style                      # null for plain / off: nothing was cleaned up
        answer["tone"] = tone
    gpu = gpu_line(token)
    if gpu is not None:
        answer["gpu"] = gpu
    return answer
