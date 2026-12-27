"""MCP tools, defined once and served two ways:

* Streamable HTTP at /mcp (mounted in the FastAPI app) -> LocalBackend (shares the queue and DB).
* stdio (`python -m whisper_app.mcp_stdio`, via `docker exec -i`) -> ProxyBackend, which forwards every
  call to the HTTP endpoint above, so the app process stays the single queue owner.
"""
import asyncio
import logging
from typing import Any, Literal

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import __version__
from .docs_gen import parts
from .docs_gen.prompts import SKILL_RULES, TEMPLATES
from .docs_gen.service import DocsConflict, DocsNotFound
from .exports import to_json, to_srt, to_text, to_timestamped, to_vtt
from .paths import PathRejected, resolve_allowed
from .providers import ProviderError
from .docs_gen.render import PdfError
from .services import IngestError, Services

log = logging.getLogger(__name__)

INSTRUCTIONS_TEXT = (
    "Local Whisper large-v3-turbo transcription on the owner's Mac (Metal GPU). Mac paths under ~/Downloads, "
    "~/Desktop and ~/Documents are readable. Typical flow: transcribe(path) -> get_transcript(job_id) -> "
    "either generate_documents(job_id) (uses an API provider configured in the app) or write the documents "
    "yourself: get_document_instructions(kind) -> write the HTML -> save_document(job_id, kind, html). "
    "Documents are written to ~/Downloads/whisper-asr/.")
FOLLOW_UP = ("To produce the SRS and English translation yourself, call get_document_instructions(kind) for "
             "kind='srs' and 'translation', write each HTML body following them, then save_document(...). "
             "Or call generate_documents(job_id) to use the app's configured provider.")
PROGRESS_EVERY_SEC = 10.0


def mic_note_line(r) -> str | None:
    """Decision 30: a 2-channel job with no real speech on the mic says so instead of showing invented lines."""
    if r["mic_note"] != "no_speech" or r["status"] != "done" or (r["channels"] or 1) != 2:
        return None
    n = r["hidden_you"] or 0
    return "[You] No speech detected on your mic" + (f" ({n} hidden line{'s' if n != 1 else ''})" if n else "")


def with_mic_note(text: str, fmt: str, r) -> str:
    """text / timestamps: the note as the first line; vtt: a NOTE block; srt and json: unchanged (json has the
    mic_note and hidden_count fields)."""
    note = mic_note_line(r)
    if not note or fmt in ("srt", "json"):
        return text
    if fmt == "vtt":
        head, _, rest = text.partition("\n\n")
        return f"{head}\n\nNOTE {note}\n\n{rest}"
    return f"{note}\n\n{text}"


class Backend:
    """Interface: every tool is `await backend.call(name, args, ctx)`."""

    async def call(self, name: str, args: dict, ctx: Context | None) -> Any:  # pragma: no cover
        raise NotImplementedError


async def _report(ctx: Context | None, progress: float, total: float | None, message: str) -> None:
    if ctx is None:
        return
    try:
        await ctx.report_progress(progress, total, message)
    except Exception:  # progress is best-effort (client may not have sent a progress token)
        pass


async def _wait_with_progress(coro, ctx: Context | None, label: str):
    task = asyncio.ensure_future(coro)
    elapsed = 0.0
    while True:
        done, _ = await asyncio.wait({task}, timeout=PROGRESS_EVERY_SEC)
        if done:
            return task.result()
        elapsed += PROGRESS_EVERY_SEC
        await _report(ctx, elapsed, None, f"{label}: {int(elapsed)} s")


class LocalBackend(Backend):
    def __init__(self, services: Services):
        self.svc = services

    async def call(self, name: str, args: dict, ctx: Context | None) -> Any:
        try:
            return await getattr(self, "_" + name)(ctx=ctx, **args)
        except (PathRejected, IngestError, DocsConflict, ProviderError, PdfError, ValueError) as e:
            raise ToolError(str(e)) from e
        except DocsNotFound as e:
            raise ToolError(f"job not found: {e}") from e

    def _row(self, job_id: str):
        r = self.svc.store.row(job_id)
        if r is None:
            raise ToolError(f"job not found: {job_id}")
        return r

    async def _transcribe(self, *, path: str, language: str, prompt: str, ctx, worker_id: str | None = None,
                          model: str | None = None) -> dict:
        s = self.svc.settings
        real = resolve_allowed(path, s.host_home, s.allowed_dir_list)
        job = await self.svc.ingest_path(real, language=language, prompt=prompt, source="mcp", worker_id=worker_id,
                                         model=model)
        await _report(ctx, 0, 1, f"queued as {job['id']}")
        # Wait up to the recording's duration (it normally finishes in a small fraction of it).
        timeout = max(120.0, job["audio_sec"] or 0)
        job = await _wait_with_progress(self.svc.runner.wait_terminal(job["id"], timeout), ctx, "transcribing")
        out = {"job_id": job["id"], "status": job["status"], "filename": job["filename"],
               "worker": job.get("worker_label"), "model": job.get("model"),
               "language": job["language"], "duration_sec": job["audio_sec"], "processing_sec": job["processing_sec"],
               "speed_x": job["speed_x"], "segment_count": job["segment_count"]}
        if job.get("fallback_reason"):                 # P11: Parakeet was asked for and Whisper answered
            out["fallback_reason"], out["note"] = job["fallback_reason"], job.get("model_note")
        if job["status"] == "done":
            out["transcript"] = to_timestamped(self.svc.store.segments(job["id"]))
            out["next"] = FOLLOW_UP
        elif job["status"] in ("queued", "running"):
            worker = "" if self.svc.health.online else " The worker is offline; the job stays queued."
            out["note"] = f"Still {job['status']}. Call get_transcript(job_id) later.{worker}"
        else:
            out["error"] = job["error"]
        return out

    async def _get_transcript(self, *, job_id: str, format: str, ctx) -> str:
        r = self._row(job_id)
        if r["status"] != "done":
            raise ToolError(f"job is {r['status']}" + (f": {r['error']}" if r["error"] else ""))
        segs = self.svc.store.segments(job_id)
        marks = self.svc.store.marks(job_id)
        lang = r["language_detected"] or r["language_req"]
        out = {"text": lambda: to_text(segs),
               "timestamps": lambda: to_timestamped(segs, r["filename"], lang, marks=marks),
               "srt": lambda: to_srt(segs, marks), "vtt": lambda: to_vtt(segs, marks),
               "json": lambda: to_json(self.svc.store.detail(job_id))}[format]()
        return with_mic_note(out, format, r)

    async def _list_jobs(self, *, limit: int, query: str, ctx) -> dict:
        items, _ = self.svc.store.list(q=query, limit=max(1, min(limit, 100)), exclude_sources=("dictation",))
        return {"jobs": [{k: j[k] for k in ("id", "filename", "status", "created_at", "audio_sec", "language",
                                            "segment_count", "error", "mic_note")} | {"documents": j["documents"]["status"]}
                         for j in items]}

    async def _generate_documents(self, *, job_id: str, provider: str | None, ctx) -> dict:
        self._row(job_id)
        self.svc.docs.start(job_id, provider)
        job = await _wait_with_progress(self.svc.docs.wait(job_id), ctx, "writing documents")
        d = job["documents"]
        if d["status"] != "done":
            raise ToolError(f"document generation failed: {d['error']}")
        return {"status": d["status"], "provider": d["provider_label"], "model": d["model"],
                "files": [{k: f[k] for k in ("kind", "format", "lang", "name", "host_path", "copy_error") if k in f} for f in d["files"]]}

    async def _health(self, *, ctx) -> dict:
        await self.svc.health.refresh()
        return self.svc.health.snapshot()

    async def _get_document_instructions(self, *, kind: str, ctx) -> dict:
        out = {"instructions": self.svc.docs.prompts.system(kind), "template_html": TEMPLATES[kind],
               "rules": SKILL_RULES}
        if kind == "srs":
            out["type_step"] = ("Classify the meeting first: srs (software/system requirements), notes (general "
                                "meeting) or mixed (meeting notes plus a Software requirements section). Put "
                                "<!-- type: srs|notes|mixed --> right after the title comment; save_document "
                                "reads it (missing/invalid = srs) and names the files accordingly.")
        if kind == "translation":
            out["parts"] = {
                "threshold_min": parts.THRESHOLD_SEC // 60, "part_min": parts.PART_SEC // 60,
                "rule": "If the recording is longer than about 60 minutes, write the translation in parts of about "
                        "60 minutes, each cut at the largest pause between segments within ±5 minutes of the hour "
                        "mark. Continue the section numbering across parts; only part 1 writes the header and "
                        "callout, only the last part writes the foot. Join the parts in order and call "
                        "save_document once with the joined HTML."}
        return out

    async def _save_document(self, *, job_id: str, kind: str, html: str, title: str | None, ctx) -> dict:
        self._row(job_id)
        files = await self.svc.docs.save_from_client(job_id, kind, html, title)
        return {"files": [{k: f[k] for k in ("format", "name", "host_path", "copy_error") if k in f} for f in files]}


class ProxyBackend(Backend):
    """Forwards each call to the app's Streamable HTTP endpoint (used by the stdio entry point)."""

    def __init__(self, url: str):
        self.url = url

    async def call(self, name: str, args: dict, ctx: Context | None) -> Any:
        import httpx2
        from mcp import Client
        from mcp.client.streamable_http import streamable_http_client
        from mcp.shared._httpx_utils import create_mcp_http_client

        async def forward(progress, total, message):
            await _report(ctx, progress, total, message or "")

        http = create_mcp_http_client(timeout=httpx2.Timeout(30.0, read=None))
        try:
            async with http, Client(streamable_http_client(self.url, http_client=http)) as client:
                res = await client.call_tool(name, args, progress_callback=forward)
        except ToolError:
            raise
        except Exception as e:
            raise ToolError(f"could not reach the app at {self.url}: {type(e).__name__}: {e}") from e
        if res.is_error:
            text = " ".join(getattr(c, "text", "") for c in res.content)
            raise ToolError(text.replace(f"Error executing tool {name}: ", "", 1))
        sc = res.structured_content
        if isinstance(sc, dict) and set(sc) == {"result"}:
            return sc["result"]
        return sc if sc is not None else " ".join(getattr(c, "text", "") for c in res.content)


def build_mcp(backend: Backend) -> MCPServer:
    mcp = MCPServer("whisper-asr", version=__version__, instructions=INSTRUCTIONS_TEXT)

    @mcp.tool(description="Transcribe an audio/video file on the owner's Mac (path under ~/Downloads, ~/Desktop "
                          "or ~/Documents; ~ is allowed). language: auto (default, detects the language), ar (Arabic with English terms) "
                          "or en. prompt: names and jargon to help spelling. worker_id: optional worker (see the app's "
                          "Workers list; the default worker otherwise; a cloud worker is refused, MCP always runs locally). model: turbo (large-v3-turbo, fast) or large-v3 "
                          "(slower, more accurate) or parakeet-v2 (English only, fastest; anything else is transcribed with large-v3 "
                          "and the result says so); the app's final model setting otherwise. Waits in the queue (up to the "
                          "recording's duration) and returns the job id, language, duration and the "
                          "[MM:SS]-timestamped transcript. " + FOLLOW_UP)
    async def transcribe(path: str, language: Literal["ar", "en", "auto"] = "auto", prompt: str = "",
                         worker_id: str | None = None,
                         model: Literal["turbo", "large-v3", "parakeet-v2"] | None = None,
                         ctx: Context = None) -> dict[str, Any]:
        args = {"path": path, "language": language, "prompt": prompt}
        if worker_id:
            args["worker_id"] = worker_id
        if model:
            args["model"] = model
        return await backend.call("transcribe", args, ctx)

    @mcp.tool(description="Get a finished transcript. format: timestamps (default, [MM:SS] lines), text, srt, "
                          "vtt or json. " + FOLLOW_UP)
    async def get_transcript(job_id: str, format: Literal["text", "timestamps", "srt", "vtt", "json"] = "timestamps",
                             ctx: Context = None) -> str:
        return await backend.call("get_transcript", {"job_id": job_id, "format": format}, ctx)

    @mcp.tool(description="List recent transcription jobs, newest first. query matches filename and transcript.")
    async def list_jobs(limit: int = 20, query: str = "", ctx: Context = None) -> dict[str, Any]:
        return await backend.call("list_jobs", {"limit": limit, "query": query}, ctx)

    @mcp.tool(description="Generate the System Requirements Specification and the English translation (HTML + "
                          "PDF) for a finished job with the app's configured LLM provider (optional provider "
                          "label or id; default provider otherwise). Waits until both are written and returns "
                          "their Mac paths under ~/Downloads/whisper-asr/.")
    async def generate_documents(job_id: str, provider: str | None = None, ctx: Context = None) -> dict[str, Any]:
        return await backend.call("generate_documents", {"job_id": job_id, "provider": provider}, ctx)

    @mcp.tool(description="Worker/model state: online, model loaded, device, GPU memory, queue length.")
    async def health(ctx: Context = None) -> dict[str, Any]:
        return await backend.call("health", {}, ctx)

    @mcp.tool(description="Instructions, HTML template and writing rules for writing a document yourself. "
                          "kind: srs (System Requirements Specification) or translation (English translation "
                          "in themed sections with time ranges). Follow them, then call save_document.")
    async def get_document_instructions(kind: Literal["srs", "translation"], ctx: Context = None) -> dict[str, Any]:
        return await backend.call("get_document_instructions", {"kind": kind}, ctx)

    @mcp.tool(description="Save a document you wrote for a finished job. html: the body HTML (as described by "
                          "get_document_instructions; a full HTML document is also accepted). It is sanitised, "
                          "inserted into the template, rendered to PDF and written to ~/Downloads/whisper-asr/. "
                          "Returns the file paths.")
    async def save_document(job_id: str, kind: Literal["srs", "translation"], html: str, title: str | None = None,
                            ctx: Context = None) -> dict[str, Any]:
        return await backend.call("save_document", {"job_id": job_id, "kind": kind, "html": html, "title": title},
                                  ctx)

    return mcp
