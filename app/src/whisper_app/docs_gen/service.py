"""Generate / save the SRS and English-translation documents for a job.

Same pipeline for in-app providers and MCP clients:
  raw HTML -> extract_body -> sanitize -> wrap(template) -> /data/docs/<job>/<name>.html -> chromium PDF
  -> copy both to OUTPUT_DIR/<folder>/ (host ~/Downloads/whisper-asr/<folder>/) -> Job.documents.files
"""
import asyncio
import errno
import json
import logging
import os
import shutil
from datetime import datetime

from ..exports import to_doc_transcript
from ..ids import now_iso, parse_iso
from ..jobs import JobStore
from ..providers import ProviderClients, ProviderError, ProviderStore
import re

from .parts import last_section, part_note, plan_parts
from .prompt_store import PromptStore
from .prompts import KINDS, in_arabic, user_message
from .render import PdfError, extract_body, extract_type, file_name, html_to_pdf, safe_name, sanitize, wrap

log = logging.getLogger(__name__)
LANG_NAMES = {"ar": "Arabic", "en": "English", "fr": "French", "de": "German", "es": "Spanish", "it": "Italian",
              "pt": "Portuguese", "tr": "Turkish", "ur": "Urdu", "hi": "Hindi", "fa": "Persian", "ru": "Russian",
              "zh": "Chinese", "ja": "Japanese", "ko": "Korean", "nl": "Dutch", "sw": "Swahili", "so": "Somali"}
MAX_CLIENT_HTML = 2 * 1024 * 1024


DEFAULT_MACHINE = "Whisper large-v3-turbo"
_HEAD_SUFFIX = re.compile(r"\s+—\s+(System Requirements|Meeting Notes|متطلبات النظام|محضر الاجتماع)\s*$")


def title_from_html(path: str, kind: str, r) -> str:
    """Title for an already-saved document: SRS/notes -> <title> without the " — System Requirements" suffix (or the h1);
    translation -> "Conversation · <date>" (its title comment wasn't kept in the HTML)."""
    import html as _html
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read(200_000)
    except OSError:
        text = ""
    if kind == "translation":
        m = re.search(r"<title>.*?—\s*([^<—]+?)\s*</title>", text, re.S)
        date = m.group(1).strip() if m else (r["created_at"] or "")[:10]
        return f"Conversation · {date}"
    m = re.search(r"<title>(.*?)</title>", text, re.S) or re.search(r"<h1[^>]*>(.*?)</h1>", text, re.S)
    t = _html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""
    return _HEAD_SUFFIX.sub("", t) or os.path.splitext(r["filename"])[0]
_HEADER_BITS = [re.compile(p, re.S | re.I) for p in (
    r"<h1[^>]*>.*?</h1>", r'<p class="subtitle"[^>]*>.*?</p>', r'<div class="metabar"[^>]*>.*?</div>',
    r'<div class="callout[^"]*"[^>]*>.*?</div>')]
_FOOT = re.compile(r'<div class="foot"[^>]*>.*?</div>', re.S | re.I)


def _trim_part(body: str, *, first: bool, last: bool) -> str:
    """Defensive: drop a repeated header/callout in later parts and a foot before the last part."""
    if not first:
        for rx in _HEADER_BITS:
            body = rx.sub("", body, count=1)
    if not last:
        body = _FOOT.sub("", body)
    return body.strip()


def copy_error_text(e: OSError) -> str:
    """Plain reason a document could not be copied to the output folder (BUG-13). No paths, nothing private."""
    if isinstance(e, PermissionError):
        return ("the app is not allowed to write there (the folder is probably owned by root; "
                "run `make fix-output-owner` on the computer)")
    if getattr(e, "errno", None) == errno.ENOSPC:
        return "the disk is full"
    if getattr(e, "errno", None) == errno.EROFS:
        return "the folder is read-only"
    return f"{type(e).__name__}: {e.strerror}" if e.strerror else type(e).__name__


class DocsConflict(Exception):
    """409: cannot start/save right now (message is user-facing)."""


class DocsNotFound(Exception):
    pass


def fmt_duration(sec: float | None) -> str:
    s = int(round(sec or 0))
    m, s = divmod(s, 60)
    return f"{m} min {s} s" if m else f"{s} s"


class DocumentService:
    def __init__(self, store: JobStore, providers: ProviderStore, clients: ProviderClients, *, data_dir: str,
                 output_dir: str, host_output_dir: str, chromium: str, publish, prompts: PromptStore,
                 machine_label=lambda: DEFAULT_MACHINE, cleaned_segments=None):
        self.store = store
        self.providers = providers
        self.clients = clients
        self.data_dir = data_dir
        self.output_dir = output_dir
        self.host_output_dir = host_output_dir
        self.chromium = chromium
        self.publish = publish  # job_id -> None
        self.prompts = prompts
        self.machine_label = machine_label  # -> "Whisper large-v3-turbo · Apple M5 Max (MLX)"
        # P3.8 S5: job_id -> cleaned segments, when the job's view switch is on Cleaned (owner decision D9).
        self.cleaned_segments = cleaned_segments
        self.tasks: dict[str, asyncio.Task] = {}
        self.meeting_context = None     # P5 S6: (job_id, kind) -> header lines for the user message ("" = no meeting)
        self.thinking_level = None      # A64: () -> the `documents` thinking level (set by Services; None = auto)

    # --- helpers ---
    def _done_job(self, job_id: str):
        r = self.store.row(job_id)
        if r is None:
            raise DocsNotFound(job_id)
        if r["status"] != "done" or not r["segment_count"]:
            raise DocsConflict("the job has no finished transcript yet")
        return r

    @staticmethod
    def _date(r) -> datetime:
        return parse_iso(r["recorded_at"] or r["created_at"]).astimezone()

    def folder(self, r) -> str:
        stem = os.path.splitext(r["filename"])[0]
        return f"{safe_name(stem, 'recording')}_{r['id'][-6:]}"

    def docs_dir(self, job_id: str) -> str:
        return os.path.join(self.data_dir, "docs", job_id)

    def _segments(self, r, cleaned: bool | None = None) -> list[dict]:
        """The segments the documents are written from: the cleaned copy when `cleaned` is true (an explicit
        view from the console) or, when it is None, while the job's stored switch is on Cleaned — P3.8 S5,
        owner decision D9. `cleaned=False` forces the original."""
        if r is None:                       # the job was deleted between the start and this call
            return []
        want = (r["cleanup_mode"] or "original") == "cleaned" if cleaned is None else bool(cleaned)
        if want and self.cleaned_segments is not None:
            segs = self.cleaned_segments(r["id"])
            if segs is not None:
                return segs
        return self.store.segments(r["id"])

    def user_message(self, r, kind: str, segs: list[dict] | None = None, part: str = "",
                     marks: list[dict] | None = None, cleaned: bool | None = None) -> str:
        """`marks` None = all the job's marks (a whole-recording call); parts pass the marks in their range."""
        segs = self._segments(r, cleaned) if segs is None else segs
        marks = self.store.marks(r["id"]) if marks is None else marks
        lang = r["language_detected"] or r["language_req"]
        return user_message(kind=kind, filename=r["filename"], duration=fmt_duration(r["audio_sec"]),
                            language=f"{LANG_NAMES.get(lang, lang)} ({lang})", date_long=self._date(r).strftime("%-d %B %Y"),
                            transcript=to_doc_transcript(segs, marks), part=part,
                            machine=r["transcribed_by"] or self.machine_label(),
                            meeting=self.meeting_context(r["id"], kind) if self.meeting_context else "")

    @staticmethod
    def part_marks(marks: list[dict], segs: list[dict], plan: list[tuple[int, int]], k: int) -> list[dict]:
        """Marks of part k (1-based): from its first segment's start up to the next part's first start, so a
        mark in the pause between parts is not lost (the first part also takes marks before any speech)."""
        a, b = plan[k - 1]
        lo = segs[a]["start"] if k > 1 else float("-inf")
        hi = segs[plan[k][0]]["start"] if k < len(plan) else float("inf")
        return [m for m in marks if lo <= m["t"] < hi]

    # --- generation through a provider ---
    def start(self, job_id: str, provider_ref: str | None, cleaned: bool | None = None, lang: str = "en") -> dict:
        """`cleaned`: the console's current view (P3.8 S5). None = follow the job's stored switch; the API passes
        the client's view explicitly so a page that reopened on Original cannot send cleaned text."""
        r = self._done_job(job_id)
        if r["docs_status"] == "running" and job_id in self.tasks:
            raise DocsConflict("documents are already being generated for this job")
        p, reason = self.providers.resolve(provider_ref)
        if p is None:
            raise DocsConflict(reason)
        self.store.update(job_id, docs_status="running", docs_error=None, docs_provider_label=p["label"],
                          docs_model=p["model"])
        self.publish(job_id)
        task = asyncio.create_task(self._run(job_id, dict(p), cleaned, lang))
        self.tasks[job_id] = task
        task.add_done_callback(lambda _t: self.tasks.pop(job_id, None))
        return self.store.public(job_id)

    async def wait(self, job_id: str) -> dict | None:
        task = self.tasks.get(job_id)
        if task:
            await asyncio.shield(task)
        return self.store.public(job_id)

    def _effort(self) -> dict:
        """A64: the `documents` thinking level, only when it is not `auto` (so `auto` is today's call, unchanged)."""
        level = self.thinking_level() if self.thinking_level is not None else "auto"
        return {} if level == "auto" else {"effort": level}

    async def _one(self, job_id: str, p: dict, kind: str, cleaned: bool | None = None, lang: str = "en") -> None:
        r = self.store.row(job_id)
        system = self.prompts.system(kind)   # same text for every call (and part) of this run
        if lang == "ar":
            system = in_arabic(system)
        segs = self._segments(r, cleaned)    # cleaned text while Cleaned is active (P3.8 S5, D9)
        plan = plan_parts(segs, r["audio_sec"]) if kind == "translation" else [(0, len(segs))]
        if len(plan) == 1:
            text = await self.clients.generate(p, system,
                                               self.user_message(r, kind, segs, cleaned=cleaned),
                                               session=f"wa-{job_id}-{kind}", **self._effort())
            await self.save(job_id, kind, text, lang=lang)
            return
        # Long translation: sequential parts (each continues the previous numbering), joined, rendered once.
        title, bodies, next_no, prev = None, [], 1, None
        marks = self.store.marks(job_id)
        for k, (a, b) in enumerate(plan, 1):
            part = segs[a:b]
            note = part_note(k, len(plan), part[0]["start"], part[-1]["end"], next_no, prev)
            raw = await self.clients.generate(p, system, self.user_message(r, kind, part, note,
                                                                           marks=self.part_marks(marks, segs, plan, k),
                                                                           cleaned=cleaned),
                                              session=f"wa-{job_id}-{kind}", **self._effort())   # same id for every part
            t, body = extract_body(raw)
            title = title or t
            bodies.append(_trim_part(body, first=k == 1, last=k == len(plan)))
            prev = last_section(body) or prev
            next_no = prev[0] + 1 if prev else next_no
            log.info("translation part %d/%d for %s written (%d segments)", k, len(plan), job_id, b - a)
        joined = (f"<!-- title: {title} -->\n" if title else "") + "\n".join(bodies)
        await self.save(job_id, kind, joined)

    async def _run(self, job_id: str, p: dict, cleaned: bool | None = None, lang: str = "en") -> None:
        try:
            # Two focused calls (one per document), run concurrently.
            # Arabic: only the notes/requirements document (an English translation would be pointless).
            kinds = ("srs",) if lang == "ar" else KINDS
            await asyncio.gather(*(self._one(job_id, p, k, cleaned, lang) for k in kinds))
        except (ProviderError, PdfError, DocsConflict, ValueError) as e:
            self._finish(job_id, "failed", str(e))
        except asyncio.CancelledError:
            self._finish(job_id, "failed", "cancelled")
            raise
        except Exception as e:
            log.exception("document generation crashed for %s", job_id)
            self._finish(job_id, "failed", f"internal error: {type(e).__name__}: {e}")
        else:
            self._finish(job_id, "done", None)

    def _finish(self, job_id: str, status: str, error: str | None) -> None:
        if self.store.row(job_id) is None:
            return
        self.store.update(job_id, docs_status=status, docs_error=error[:1000] if error else None)
        self.publish(job_id)

    # --- shared save path (providers and MCP save_document) ---
    async def save(self, job_id: str, kind: str, raw_html: str, title: str | None = None,
                   lang: str = "en") -> list[dict]:
        if kind not in KINDS:
            raise ValueError("kind must be 'srs' or 'translation'")
        if not isinstance(raw_html, str) or not raw_html.strip():
            raise ValueError("html is empty")
        if len(raw_html.encode()) > MAX_CLIENT_HTML:
            raise ValueError("html is larger than 2 MB")
        r = self.store.row(job_id)
        if r is None:
            raise DocsNotFound(job_id)
        found_title, body = extract_body(raw_html)
        doc_type = extract_type(raw_html) if kind == "srs" else None
        if kind == "translation" and not re.search(r"<!--\s*title:", raw_html, re.I):
            found_title = None                    # its <h1> is generic ("Meeting Transcript — English ...")
        date_for_title = self._date(r)
        fallback = (f"Conversation · {date_for_title.strftime('%-d %b %Y')}" if kind == "translation"
                    else os.path.splitext(r["filename"])[0])
        title = (title or found_title or fallback).strip()[:120]
        clean = sanitize(body)
        if not clean.strip():
            raise ValueError("the document is empty after sanitising")
        date = self._date(r)
        doc = wrap(kind, clean, title=title, date=date, doc_type=doc_type or "srs", lang=lang)
        name = file_name(kind, title, date, doc_type or "srs", lang)
        out_dir = self.docs_dir(job_id)
        os.makedirs(out_dir, exist_ok=True)
        html_path = os.path.join(out_dir, name)
        pdf_name = name[:-5] + ".pdf"
        pdf_path = os.path.join(out_dir, pdf_name)
        with open(html_path, "w", encoding="utf-8") as f:
            f.write(doc)
        await html_to_pdf(self.chromium, html_path, pdf_path)
        files = [self._publish_file(r, kind, "html", name, html_path),
                 self._publish_file(r, kind, "pdf", pdf_name, pdf_path)]
        for f in files:
            f["title"] = title                    # the document's own title (Documents panel, change 13)
            f["lang"] = lang
        # Read-modify-write without awaiting in between: safe on the single event loop.
        current = json.loads(self.store.row(job_id)["docs_files"] or "[]")
        same = [f for f in current if f["kind"] == kind and f.get("lang", "en") == lang]
        for old in [f for f in same if f["name"] not in (name, pdf_name)]:
            try:
                os.remove(os.path.join(out_dir, old["name"]))
            except FileNotFoundError:
                pass
        current = [f for f in current if f not in same] + files
        # docs_type drives action-item extraction and the English labels: an Arabic run sets it only when no
        # English requirements/notes doc exists, so the two languages never disagree on it
        has_en = any(f["kind"] == "srs" and f.get("lang", "en") == "en" for f in current)
        extra = {"docs_type": doc_type} if doc_type and (lang == "en" or not has_en) else {}
        self.store.update(job_id, docs_files=json.dumps(current, ensure_ascii=False), docs_at=now_iso(), **extra)
        log.info("saved %s for %s: %s", kind, job_id, name)
        return files

    def _publish_file(self, r, kind: str, fmt: str, name: str, path: str) -> dict:
        folder = self.folder(r)
        host_path = os.path.join(self.host_output_dir, folder, name)
        copy_error = ""
        try:
            dst = os.path.join(self.output_dir, folder)
            os.makedirs(dst, exist_ok=True)
            shutil.copyfile(path, os.path.join(dst, name))
        except OSError as e:
            log.warning("could not copy %s to OUTPUT_DIR (%s): %s", name, self.output_dir, e)
            host_path = ""
            copy_error = copy_error_text(e)
        f = {"kind": kind, "format": fmt, "name": name, "url": f"/api/jobs/{r['id']}/documents/{name}",
             "host_path": host_path}
        if copy_error:
            f["copy_error"] = copy_error      # BUG-13: shown in the Documents panel, not only logged
        return f

    async def save_from_client(self, job_id: str, kind: str, html_in: str, title: str | None) -> list[dict]:
        """MCP save_document: the client (e.g. Claude Desktop) wrote the HTML itself."""
        self._done_job(job_id)
        files = await self.save(job_id, kind, html_in, title)
        self.store.update(job_id, docs_status="done", docs_error=None, docs_provider_label="MCP client",
                          docs_model=None)
        self.publish(job_id)
        return files

    def backfill_titles(self, job_id: str, files: list[dict]) -> list[dict]:
        """Jobs generated before titles were stored: read the title from the saved HTML once and persist it."""
        if all(f.get("title") for f in files):
            return files
        r = self.store.row(job_id)
        changed = False
        for f in files:
            if f.get("title"):
                continue
            html_name = f["name"][:-4] + ".html" if f["name"].endswith(".pdf") else f["name"]
            f["title"] = title_from_html(os.path.join(self.docs_dir(job_id), html_name), f["kind"], r)
            changed = True
        if changed:
            self.store.update(job_id, docs_files=json.dumps(files, ensure_ascii=False))
        return files

    def file_path(self, job_id: str, name: str) -> str | None:
        r = self.store.row(job_id)
        if r is None:
            return None
        names = {f["name"] for f in json.loads(r["docs_files"] or "[]")}
        if name not in names:
            return None
        path = os.path.join(self.docs_dir(job_id), name)
        return path if os.path.isfile(path) else None

    def remove(self, job_id: str) -> None:
        task = self.tasks.pop(job_id, None)
        if task:
            task.cancel()
        shutil.rmtree(self.docs_dir(job_id), ignore_errors=True)
