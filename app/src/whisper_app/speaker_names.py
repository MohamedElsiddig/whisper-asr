"""P4 S4b (A87): suggest a speaker's name from a self-introduction ("I'm Jon", "معكم أحمد").

A queued post-step after the speakers step: the user's configured text model reads the transcript in windows
(one call each, up to MAX_WINDOWS, stopping once every speaker has a suggestion) and says who introduced THEMSELF. The answer is only ever stored as a *suggestion*
(`SpeakerService.set_suggestion`, shown as a chip with Use / Dismiss); nothing is applied, an owner-named speaker is
skipped, and a pending or dismissed suggestion is left alone. A cloud text model is used only when the owner's
"cloud allowed" switch is on (owner, 13 Nov) — `ready()` refuses cloud otherwise. Failures are logged by class name only: a transcript never reaches a log line.
"""
import asyncio
import json
import logging
import re

from .speakers import SpeakerError, clean_name
from .text_models import TextModelError

log = logging.getLogger(__name__)

MIN_NAME, MIN_QUOTE = 2, 8   # shorter names / quotes are noise
NEAR = 2                 # a quote may sit this many lines from the speaker's own lines (diarization boundary lag)
MAX_CHARS = 12000        # one request's worth of lines; the transcript is read in windows of this size
MAX_WINDOWS = 6          # shortcut: only the first 6 windows (~72k chars) are read; raise it if long recordings need more
SYSTEM = (
    "You read part of a recording where speakers are labelled s1, s2, ... For each labelled speaker decide "
    "whether THAT speaker introduced THEMSELF by name in their own line (English 'I'm Jon', 'my name is Jon'; Arabic "
    "'معكم أحمد', 'أنا أحمد'). A name that another speaker says about them ('joining us is Jon', 'thanks, Sara') is "
    "NOT a self-introduction: answer null for it, unless the speaker's own line says it unambiguously. Speaker labels "
    "near a change of speaker can be off by a line or two, so a self-introduction right before or after a speaker's "
    "own lines may belong to that speaker; still never credit a name someone says ABOUT another person. Never guess. "
    'Reply with JSON only: {"speakers": [{"key": "s1", "name": "Jon" or null, "quote": "the speaker\'s own line '
    'that says it" or null}]}'
)
SCHEMA = {"type": "json_schema", "json_schema": {"name": "speaker_names", "strict": True, "schema": {
    "type": "object", "additionalProperties": False, "required": ["speakers"],
    "properties": {"speakers": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": ["key", "name", "quote"],
        "properties": {"key": {"type": "string"}, "name": {"type": ["string", "null"]},
                       "quote": {"type": ["string", "null"]}}}}}}}}


def _norm(s: str) -> str:
    return " ".join(s.casefold().split())


def _has_word(name: str, line: str) -> bool:
    """`name` as a whole word of `line` (\\w covers Arabic): "Jon" is not in "Jonathan"."""
    return re.search(rf"(?<!\w){re.escape(_norm(name))}(?!\w)", _norm(line)) is not None


def split_windows(lines: list[dict]) -> list[list[tuple[str, str]]]:
    """The transcript as windows of (key, text) rows, each up to MAX_CHARS with lines kept whole; a window starts
    NEAR rows before the previous one ended, so the +-NEAR rule still works at the edges."""
    rows = [(s["speaker_key"], " ".join((s["text"] or "").split())) for s in lines]
    rows = [r for r in rows if r[1]]
    out, i = [], 0
    while i < len(rows):
        j, used = i, 0
        while j < len(rows) and (j == i or used + len(rows[j][1]) <= MAX_CHARS):
            used += len(rows[j][1])
            j += 1
        out.append(rows[i:j])
        if j >= len(rows):
            break
        i = max(j - NEAR, i + 1)
    return out


_INTRO = r"i['’]?m|i am|my name is|my name['’]?s|call me|أنا|معكم|اسمي|معاكم"
# a recall pre-filter only (is a later window worth a call?), never a guard: may stay broad
_INTRO_ANY = re.compile(rf"(?<!\w)(?:{_INTRO}|this is)(?!\w)")


def _intro_re(name: str):
    """A first-person intro phrase, at most a title, then `name` (normalised text): "I'm here with Jon" must fail."""
    return re.compile(rf"(?<!\w)(?:{_INTRO})\W+(?:(?:dr|mr|mrs|ms|prof)\.?\W+)?{re.escape(_norm(name))}(?!\w)")


def build_prompt(rows: list[tuple[str, str]]) -> tuple[str, dict[str, list[str]]]:
    """(the user message, {key: that speaker's own lines in the window}). Every line is shown, so a name said by
    someone else is visible as context; a quote must be in the key's own lines or within NEAR lines of one
    (`parse_reply`; labels lag at quick hand-overs)."""
    own: dict[str, list[str]] = {}
    for k, text in rows:
        own.setdefault(k, []).append(text)
    return "\n".join(f"[{k}] {text}" for k, text in rows), own


def parse_reply(reply, own: dict[str, list[str]], order: list[tuple[str, str]] = ()) -> dict[str, tuple[str, str]]:
    """{key: (name, quote)} for the answers that hold up: a known speaker, a quote that is one of that speaker's own
    lines (or within NEAR lines of one, in `order`), and a name that appears in that line. One name per speaker; a
    name claimed for two speakers is dropped for both. Anything else is dropped (a model can invent)."""
    try:
        items = json.loads(reply)["speakers"]
    except (TypeError, ValueError, KeyError):
        return {}
    found = {}
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict) or not isinstance(it.get("name"), str) or not isinstance(it.get("quote"), str):
            continue
        key, quote = it.get("key"), _norm(it["quote"])
        if not isinstance(key, str) or key not in own or key in found or len(quote) < MIN_QUOTE:
            continue
        try:
            name = clean_name(it["name"])
        except SpeakerError:
            continue
        line = next((t for t in own[key] if quote in _norm(t)), None)
        if line is None:     # near path: a neighbour's line, only a first-person intro, never a named speaker's
            intro = _intro_re(name)
            line = next((t for i, (k, _) in enumerate(order) if k == key
                         for o, t in order[max(0, i - NEAR):i + NEAR + 1]
                         if o in own and quote in _norm(t) and intro.search(_norm(t))), None)
        if len(name) >= MIN_NAME and line is not None and _has_word(name, quote) and _has_word(name, line):
            found[key] = (name, line)
    return _unique(found)


def _unique(found: dict[str, tuple[str, str]]) -> dict[str, tuple[str, str]]:
    names = [_norm(n) for n, _ in found.values()]
    return {k: v for k, v in found.items() if names.count(_norm(v[0])) == 1}


class SpeakerNames:
    def __init__(self, db, store, speakers, text_models):
        self.db, self.store, self.speakers, self.text_models = db, store, speakers, text_models
        self._lock = asyncio.Lock()          # one request at a time: the local model is shared
        self._tasks: set[asyncio.Task] = set()

    def start(self, job_id: str) -> None:
        """Hook after a finished speakers step (sync context): queue the step, never block it."""
        t = asyncio.create_task(self.run(job_id), name=f"speaker-names-{job_id}")
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)

    async def stop(self) -> None:
        for t in list(self._tasks):
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def run(self, job_id: str) -> None:
        """Never raises (except cancellation)."""
        try:
            async with self._lock:
                await self._suggest(job_id)
        except asyncio.CancelledError:
            raise
        except Exception as e:               # noqa: BLE001 - a failed suggestion changes nothing
            log.warning("speaker names: %s failed (%s)", job_id, type(e).__name__)

    def _unnamed(self, job_id: str) -> set[str]:
        """Speakers nobody named and nothing was suggested for (pending / dismissed / accepted are left alone)."""
        return {r["key"] for r in self.db.all(
            "SELECT key FROM job_speakers WHERE job_id=? AND key!='you' AND label IS NULL AND person_id IS NULL"
            " AND suggest_state IS NULL", (job_id,))}

    async def _suggest(self, job_id: str) -> None:
        # shortcut: always on, no separate on/off setting yet; it runs whenever the text model is ready.
        tm = self.text_models
        ready, _ = tm.ready()
        cfg = tm.config()
        if not ready:                                          # cloud is ready only with "cloud allowed" on
            return
        lines = [s for s in self.store.segments(job_id) if s.get("speaker_key")]
        if not self._unnamed(job_id) or not lines:
            return
        try:                                                   # GPU hand-over like clean-up; refused / busy = skip
            token = await tm.begin_run(cfg, task="speaker-names")
        except TextModelError:
            return
        found: dict[str, tuple[str, str]] = {}
        conflicted: set[str] = set()                           # named differently in two windows: dropped for good
        try:                                                   # one hand-over for all windows
            windows = split_windows(lines)
            if len(windows) > MAX_WINDOWS:
                log.info("speaker names: %s has %d windows, %d not read", job_id, len(windows), len(windows) - MAX_WINDOWS)
            for n, rows in enumerate(windows[:MAX_WINDOWS]):
                todo = self._unnamed(job_id)                   # the owner may have renamed while the model ran
                if not todo - set(found) - conflicted:
                    break                                      # everyone has a suggestion (or was dropped)
                if n and not any(_INTRO_ANY.search(_norm(t)) for _, t in rows):
                    continue                                   # keeps calls down: later windows only if one line looks like an intro
                user, own = build_prompt(rows)
                try:
                    reply = await tm.generate(SYSTEM, user, max_tokens=600, response_format=SCHEMA)
                except Exception as e:                         # noqa: BLE001 - keep what earlier windows found
                    log.warning("speaker names: %s window %d failed (%s)", job_id, n + 1, type(e).__name__)
                    break
                for key, (name, quote) in parse_reply(reply, {k: v for k, v in own.items() if k in todo}, rows).items():
                    if key in conflicted:
                        continue
                    if key in found and _norm(found[key][0]) != _norm(name):
                        del found[key]
                        conflicted.add(key)
                    else:
                        found.setdefault(key, (name, quote))
        finally:
            await tm.end_run(token)
        todo = self._unnamed(job_id)
        for key, (name, quote) in _unique(found).items():
            if key in todo:
                self.speakers.set_suggestion(job_id, key, name, quote)
