"""P3.8 S4: transcribe from a link (design change 36; docs/API-CONTRACT.md "Link import").

A link is fetched with `yt-dlp` **inside the app container** (not on the host, not on the GPU worker), then
handed to the normal queue: same worker, same transcript, same History row. The job exists from the first
second with `status="fetching"` and a real id, so it survives a reload and can be cancelled.

Guards:
  * SSRF — http/https only, credentials refused, the host is resolved and every address must be public
    (loopback / RFC1918 / link-local / CGNAT / ULA / multicast / reserved are refused), and every hop of the
    redirect chain is checked before yt-dlp runs. The download resolves the host again.
  * caps — `import_max_minutes` (180) and `import_max_mb` (1024), enforced three times: on the metadata, on
    the byte count while downloading (the child is killed when it goes over), and on the finished file.
  * yt-dlp — `--no-config --no-exec --no-playlist`, one item, audio only, plus a wall-clock and a stall
    timeout, and a free-space check before the download.

Limits of the guard (documented, not hidden): a host can answer our lookup with a public address and
yt-dlp's with a private one (DNS rebinding), and a server can redirect differently for our HEAD than for
yt-dlp. The app runs on the owner's machine over the owner's links, so this is a defence against mistakes
and hostile pages, not a multi-tenant boundary.

Failures carry a short machine `code` the console maps to its own copy (`invalid_url`, `unsupported`,
`removed`, `signin_required`, `bot_check`, `too_long`, `too_large`, `no_audio`, `network`, `no_space`,
`too_many`, `unavailable`), a friendly `message`, and `retryable` (the dialog offers "Try again" only then).
"""
import asyncio
import codecs
import ipaddress
import json
import logging
import os
import re
import shutil
import signal
import socket
import subprocess
import time
from dataclasses import dataclass
from urllib.parse import unquote, urljoin, urlsplit

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .audio import DecodeError, probe_duration
from .ids import now_iso, ulid
from .uploads import UploadError, check_free_space

log = logging.getLogger(__name__)

BIN = "yt-dlp"
MAX_URL_CHARS = 4096
MAX_BODY_CHARS = 64 * 1024         # a hard bound on the request body; longer URLs are `invalid_url` (422)
MAX_REDIRECTS = 5
MAX_CONCURRENT = 3                  # fetches running at once; more are refused with 429
MAX_PREVIEWS = 2                    # /api/link/resolve lookups at once; more are refused with 429
PREVIEW_TIMEOUT_SEC = 90            # --dump-single-json (metadata only)
DOWNLOAD_TIMEOUT_SEC = 5 * 3600     # wall clock; the caps allow a 3 h audio and a 1 GB file
STALL_SEC = 300                     # no output for this long = a dead connection, kill the child
KILL_GRACE_SEC = 5                  # SIGTERM -> SIGKILL for a child that ignores the first signal
POLL_SEC = 0.5                      # how often a running child is checked (cancel, cap, stall, timeout)
# `--dump-single-json` prints the whole metadata as ONE line: a long video is ~650 KB, and asyncio's default
# StreamReader limit (64 KiB) makes `readline()` raise on it. Metadata is read in chunks instead (no line
# limit), the reader's own limit is raised for stderr/progress lines, and the payload is bounded explicitly.
STREAM_LIMIT = 16 << 20             # StreamReader buffer for readline() (stderr, progress lines)
MAX_METADATA_BYTES = 64 << 20       # a metadata payload beyond this is refused instead of buffered
PROGRESS_PREFIX = "__PROGRESS__"
# Every check below is "is this address on the public internet": Python's is_global is False for loopback,
# RFC1918, link-local, CGNAT (100.64/10), unique-local (fc00::/7), multicast, reserved and TEST-NET ranges.
UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36")
_UNSET = object()


class LinkError(Exception):
    """A user-facing link-import failure: HTTP status + a machine code the console maps to its copy."""

    def __init__(self, status: int, code: str, message: str, retryable: bool = False):
        super().__init__(message)
        self.status, self.code, self.retryable = status, code, retryable

    def payload(self) -> dict:
        message = str(self)
        return {"error": message, "detail": message, "message": message, "code": self.code,
                "retryable": self.retryable}


# ------------------------------------------------------------------------------------------------ URL guard
def validate_url_syntax(url: str) -> str:
    """The part of the SSRF guard that needs no DNS: scheme, host, credentials, port, whitespace."""
    if not isinstance(url, str):
        raise LinkError(422, "invalid_url", "That doesn't look like a link. Paste the whole address.")
    url = url.strip()
    if not url or len(url) > MAX_URL_CHARS or any(c.isspace() for c in url):
        raise LinkError(422, "invalid_url", "That doesn't look like a link. Paste the whole address.")
    try:
        parts = urlsplit(url)
        port = parts.port                      # raises ValueError on a bad port
    except ValueError as e:
        raise LinkError(422, "invalid_url", "That doesn't look like a link. Paste the whole address.") from e
    if parts.scheme.lower() not in ("http", "https"):
        raise LinkError(422, "invalid_url", "Only http:// and https:// links can be fetched.")
    if not parts.hostname:
        raise LinkError(422, "invalid_url", "That doesn't look like a link. Paste the whole address.")
    if parts.username or parts.password:
        raise LinkError(422, "invalid_url", "Remove the username and password from the link and try again.")
    if port is not None and not 0 < port <= 65535:
        raise LinkError(422, "invalid_url", "That doesn't look like a link. Paste the whole address.")
    return url


# P5 S3: a home-network calendar link may also point at these (and still never at loopback or link-local).
HOME_NETS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16",
                                                    "100.64.0.0/10", "fc00::/7"))


def address_allowed(text: str, allow_private: bool = False) -> bool:
    """False for anything that is not a public unicast address (loopback, private, link-local, CGNAT, ULA...).
    `allow_private` (home-network calendar links only) also lets RFC1918, CGNAT and ULA through."""
    try:
        ip = ipaddress.ip_address(str(text).split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped              # ::ffff:127.0.0.1 is loopback
    # is_global alone says True for multicast (224.0.0.0/4, ff00::/8), so exclude those explicitly.
    if ip.is_multicast or ip.is_reserved or ip.is_unspecified or ip.is_loopback or ip.is_link_local:
        return False
    return ip.is_global or (allow_private and any(ip in net for net in HOME_NETS))


def resolved_addresses(host: str, port: int) -> list[str]:
    """Every address the host resolves to (tests replace this; no DNS is made in the unit tests)."""
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        pass
    infos = socket.getaddrinfo(host, port or 443, type=socket.SOCK_STREAM)
    return sorted({info[4][0] for info in infos})


def _host_port(url: str) -> tuple[str, int]:
    parts = urlsplit(url)
    return parts.hostname or "", parts.port or (443 if parts.scheme.lower() == "https" else 80)


async def _check_addresses(url: str, allow_private: bool = False) -> None:
    host, port = _host_port(url)
    try:
        addrs = await asyncio.to_thread(resolved_addresses, host, port)
    except OSError as e:
        raise LinkError(502, "network", f"Couldn't find {host}. Check this machine's connection and try again.",
                        retryable=True) from e
    if not addrs:
        raise LinkError(502, "network", f"Couldn't find {host}. Check this machine's connection and try again.",
                        retryable=True)
    if any(not address_allowed(a, allow_private) for a in addrs):
        raise LinkError(422, "invalid_url",
                        "That link points to a local or private address, which isn't allowed.")


async def check_redirects(url: str, *, transport=None) -> str:
    """Walk the redirect chain ourselves, validating every hop before yt-dlp is allowed to touch the URL.

    A HEAD that the site refuses (403/405) is not an error: there is no redirect to check and yt-dlp will
    do the real request. A connection/DNS failure is reported as `network` up front."""
    current = url
    headers = {"User-Agent": UA}
    async with httpx.AsyncClient(follow_redirects=False, timeout=15.0, transport=transport,
                                 headers=headers) as client:
        for _ in range(MAX_REDIRECTS + 1):
            try:
                res = await client.head(current)
            except httpx.HTTPError as e:
                raise LinkError(502, "network", "Couldn't reach that link. Check this machine's connection and "
                                                "try again.", retryable=True) from e
            if res.status_code not in (301, 302, 303, 307, 308):
                return current
            location = res.headers.get("location")
            if not location:
                return current
            current = urljoin(current, location)
            validate_url_syntax(current)
            await _check_addresses(current)
    raise LinkError(422, "invalid_url", "That link redirects too many times.")


async def validate_url(url: str, *, transport=None) -> str:
    """Full guard: syntax, resolved addresses, then every redirect hop."""
    url = validate_url_syntax(url)
    await _check_addresses(url)
    return await check_redirects(url, transport=transport)


# ------------------------------------------------------------------------------------------------ copy
def fmt_duration(sec: float) -> str:
    sec = max(int(round(sec)), 0)
    hours, minutes = divmod(sec // 60, 60)
    if hours and minutes:
        return f"{hours} h {minutes} min"
    if hours:
        return f"{hours} h"
    return f"{max(minutes, 1)} min"


def fmt_size(size: float) -> str:
    return f"{size / (1 << 30):.1f} GB" if size >= 1 << 30 else f"{max(size / (1 << 20), 0.1):.0f} MB"


def _too_long(duration: float, max_sec: int) -> LinkError:
    limit = f"{max_sec // 3600} hours" if max_sec % 3600 == 0 else fmt_duration(max_sec)
    return LinkError(422, "too_long", f"That's {fmt_duration(duration)}. Links are limited to {limit} - download "
                                      f"the file and upload it instead.")


def _too_large(size: float, max_bytes: int) -> LinkError:
    return LinkError(422, "too_large", f"That file is about {fmt_size(size)}. Links are limited to "
                                      f"{fmt_size(max_bytes)} - download it and upload it instead.")


DISABLED_MESSAGE = "Link import is off in Settings. Turn it on to fetch audio from a link."


SITE_LABELS = (("youtube", "YouTube"), ("vimeo", "Vimeo"), ("soundcloud", "SoundCloud"))


def site_label(extractor: str | None) -> str:
    key = (extractor or "").lower()
    for prefix, label in SITE_LABELS:
        if key.startswith(prefix):
            return label
    return "DIRECT AUDIO" if key in ("", "generic") else (extractor or "Link")


def safe_filename(title: str | None, ext: str) -> str:
    """A display file name from the resolved title (no path separators or control characters)."""
    name = " ".join(str(title or "Link").split())
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", name)[:120].strip(" .-")
    return f"{name or 'Link'}.{ext.lstrip('.')}"


def url_filename(url: str) -> str:
    """The placeholder name shown until the metadata gives the real title (always a safe file name)."""
    parts = urlsplit(url)
    tail = unquote(parts.path.rsplit("/", 1)[-1])
    if "." in tail:
        stem, ext = tail.rsplit(".", 1)
        if re.fullmatch(r"[A-Za-z0-9]{1,8}", ext):
            return safe_filename(stem, ext.lower())
    return safe_filename(parts.hostname or "Link", "m4a")


def map_error(stderr: str) -> LinkError:
    """yt-dlp's stderr -> the console's error codes. The raw text is logged, never shown to the owner."""
    text = (stderr or "").lower()
    if "not a bot" in text or "confirm you" in text and "bot" in text:
        return LinkError(502, "bot_check", "YouTube is asking this machine to confirm it isn't a bot. Try again "
                                           "in a few minutes - a newer yt-dlp usually fixes it.", retryable=True)
    if any(s in text for s in ("private", "has been removed", "video unavailable", "video is unavailable",
                               "no longer available")):
        return LinkError(422, "removed", "This video is private or has been removed.")
    if "http error 404" in text or "http error 410" in text:
        return LinkError(422, "removed", "That link is gone (the site answered 404). Check the address.")
    if ("sign in" in text or "log in" in text or "login required" in text or "members" in text
            or "confirm your age" in text or "cookies" in text):
        return LinkError(422, "signin_required", "This one needs a signed-in account, and sign-in isn't "
                                                 "supported. Download the file and upload it instead.")
    if "max-filesize" in text or "larger than" in text:
        return LinkError(422, "too_large", "That file is larger than the link limit - download it and upload it "
                                           "instead.")
    if "does not pass filter" in text or "match filter" in text or "match-filter" in text:
        return LinkError(422, "too_long", "That link is longer than the link limit - download the file and upload "
                                          "it instead.")
    if "no audio" in text or "requested format is not available" in text or "no video formats" in text:
        return LinkError(422, "no_audio", "This video has no audio track.")
    if "unsupported url" in text or "no suitable infoextractor" in text or "is not a valid url" in text:
        return LinkError(422, "unsupported", "No audio at that link. Try a YouTube, Vimeo or SoundCloud page, or a "
                                             "direct audio file.")
    return LinkError(502, "network", "Couldn't download that link. Check this machine's connection and try again.",
                     retryable=True)


# ------------------------------------------------------------------------------------------------ fetch
@dataclass
class _Limits:
    max_sec: int
    max_bytes: int


@dataclass
class _Entry:
    job_id: str
    url: str
    proc: asyncio.subprocess.Process | None = None
    task: asyncio.Task | None = None
    cancelled: bool = False
    over_cap: bool = False
    killed_at: float = 0.0
    last_publish: float = 0.0
    pct: int = -1


class FetchManager:
    """Runs link fetches like LiveManager runs sessions: one task and one child process per job.

    `on_fetched(job_id, path, title, size, duration)` is Services' handoff to the normal queue (it moves the
    file into uploads, updates the job row and wakes the dispatcher); `publish(job_id)` is the runner's SSE
    publish. Tests replace both with plain callables."""

    def __init__(self, store, imports_dir: str, uploads_dir: str, settings_fn, publish, on_fetched,
                 max_concurrent: int = MAX_CONCURRENT, bin_path: str = BIN):
        self.store = store
        self.imports_dir = imports_dir
        self.uploads_dir = uploads_dir
        self.settings_fn = settings_fn
        self.publish = publish
        self.on_fetched = on_fetched
        self.max_concurrent = max_concurrent
        self.bin = bin_path
        self._active: dict[str, _Entry] = {}
        self._previews: asyncio.Semaphore | None = None   # created on first use (no loop at construction)
        self._version = _UNSET
        os.makedirs(imports_dir, exist_ok=True)

    # --- version ---
    @property
    def version(self) -> str | None:
        """`yt-dlp --version`, read once (the dialog footer's number). None when the binary is missing."""
        if self._version is _UNSET:
            try:
                out = subprocess.run([self.bin, "--version"], capture_output=True, text=True, timeout=20)
                self._version = out.stdout.strip() if out.returncode == 0 and out.stdout.strip() else None
            except (OSError, subprocess.SubprocessError):
                self._version = None
            if self._version is None:
                log.warning("yt-dlp is not available in this image: link import will answer 503")
        return self._version

    def limits(self) -> _Limits:
        settings = self.settings_fn()

        def num(key, default):
            try:
                return int(settings.get(key, default) or default)
            except (TypeError, ValueError):
                return default
        return _Limits(max_sec=num("import_max_minutes", 180) * 60, max_bytes=num("import_max_mb", 1024) << 20)

    # --- public API ---
    def enabled(self) -> bool:
        return bool(self.settings_fn().get("import_enabled", True))

    async def preview(self, url: str, *, transport=None) -> dict:
        """POST /api/link/resolve: what the dialog shows before the owner commits (no download)."""
        if not self.enabled():
            raise LinkError(403, "disabled", DISABLED_MESSAGE)
        if self._previews is None:
            self._previews = asyncio.Semaphore(MAX_PREVIEWS)
        if self._previews.locked():          # refuse rather than queue: the dialog can retry
            raise LinkError(429, "too_many", f"{MAX_PREVIEWS} links are already being looked up. Try again in a "
                                             f"moment.", retryable=True)
        async with self._previews:
            url = await validate_url(url, transport=transport)
            meta = await self._metadata(url)
            limits = self.limits()
            if meta["duration_sec"] is not None and meta["duration_sec"] > limits.max_sec:
                raise _too_long(meta["duration_sec"], limits.max_sec)
            if meta["bytes_approx"] is not None and meta["bytes_approx"] > limits.max_bytes:
                raise _too_large(meta["bytes_approx"], limits.max_bytes)
            if not meta["audio"]:
                raise LinkError(422, "no_audio", "This video has no audio track.")
            return {"url": url, **meta, "ytdlp_version": self.version,
                    "limits": {"max_minutes": limits.max_sec // 60, "max_mb": limits.max_bytes >> 20}}

    async def check_url(self, url: str, *, transport=None) -> str:
        return await validate_url(url, transport=transport)

    def start(self, *, url: str, language: str, prompt: str, model: str, worker_id: str | None,
              language_source: str | None = None, note_id: str | None = None,
              model_explicit: bool = False) -> dict:
        """Create the `fetching` job and spawn its fetch. The URL must already be validated."""
        if len(self._active) >= self.max_concurrent:
            raise LinkError(429, "too_many", f"{self.max_concurrent} downloads are already running. Wait for one to "
                                             f"finish, then try again.", retryable=True)
        job_id = ulid()
        self.store.create(job_id=job_id, filename=url_filename(url), source="link", size_bytes=0, audio_sec=None,
                          language_req=language, prompt=prompt, audio_path=None, audio_mime=None,
                          worker_req=worker_id, model_req=model, status="fetching", source_url=url,
                          fetch_status="pending", language_source=language_source, note_id=note_id, model_explicit=model_explicit)
        entry = _Entry(job_id=job_id, url=url)
        self._active[job_id] = entry
        entry.task = asyncio.create_task(self._run(entry), name=f"fetch-{job_id}")
        log.info("link import %s: fetching %s", job_id, url)
        return self.publish(job_id)

    def cancel(self, job_id: str) -> dict | None:
        """POST /api/jobs/{id}/cancel on a fetching job: kill the child, drop the temp dir, keep the job."""
        row = self.store.row(job_id)
        if row is None:
            return None
        entry = self._active.get(job_id)
        if entry is not None:
            entry.cancelled = True
            self._terminate(entry)
        if row["status"] == "fetching":
            self.store.update(job_id, status="cancelled", fetch_status="cancelled", finished_at=now_iso(),
                              eta_sec=None, error=None, fetch_progress=None)
            log.info("link import %s: cancelled", job_id)
        return self.publish(job_id)

    def forget(self, job_id: str) -> None:
        """DELETE of a fetching job: kill the child and let the row go; the task must not touch the DB."""
        entry = self._active.get(job_id)
        if entry is not None:
            entry.cancelled = True
            self._terminate(entry)
            self._active.pop(job_id, None)

    async def close_all(self) -> None:
        """App shutdown: stop every child (the jobs are failed by recover_running on the next boot)."""
        entries = list(self._active.values())
        for entry in entries:
            entry.cancelled = True
            self._terminate(entry)
        tasks = [e.task for e in entries if e.task is not None]
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def cleanup_leftovers(self) -> None:
        """Boot: no fetch survives a restart, so every temp dir under imports/ is stale."""
        try:
            names = os.listdir(self.imports_dir)
        except OSError:
            return
        for name in names:
            path = os.path.join(self.imports_dir, name)
            if os.path.isdir(path):
                shutil.rmtree(path, ignore_errors=True)
            else:
                try:
                    os.remove(path)
                except OSError:
                    pass

    # --- the fetch itself ---
    async def _run(self, entry: _Entry) -> None:
        tmpdir = os.path.join(self.imports_dir, entry.job_id)
        try:
            os.makedirs(tmpdir, exist_ok=True)
            limits = self.limits()
            # The URL was validated by POST /api/jobs/from-url (and again by a retry) moments ago; the download
            # re-resolves it inside yt-dlp. One metadata pass here, then one download: no extra outbound requests.
            meta = await self._metadata(entry.url)
            if entry.cancelled:
                return
            self._apply_meta(entry, meta, limits)
            self.store.update(entry.job_id, fetch_status="downloading")
            self.publish(entry.job_id)
            path = await self._download(entry, tmpdir, limits)
            if entry.cancelled or path is None:
                return
            size = os.path.getsize(path)
            if size > limits.max_bytes:
                raise _too_large(size, limits.max_bytes)
            try:
                duration = await probe_duration(path)
            except DecodeError as e:
                raise LinkError(422, "no_audio", "This video has no audio track.") from e
            if duration > limits.max_sec:
                raise _too_long(duration, limits.max_sec)
            row = self.store.row(entry.job_id)
            if row is None or row["status"] != "fetching":
                return                                    # cancelled or deleted while the last bytes arrived
            ext = os.path.splitext(path)[1].lstrip(".").lower() or "m4a"
            await self.on_fetched(entry.job_id, path, safe_filename(meta["title"], ext), size, duration)
            log.info("link import %s: fetched %d bytes, %.1f s", entry.job_id, size, duration)
        except LinkError as e:
            self._fail(entry, e)
        except asyncio.CancelledError:
            entry.cancelled = True
            raise
        except Exception:                                 # a bug must fail this job, never the app
            log.exception("link import %s: unexpected failure", entry.job_id)
            self._fail(entry, LinkError(502, "network", "Couldn't download that link. Check this machine's "
                                                       "connection and try again.", retryable=True))
        finally:
            entry.proc = None
            shutil.rmtree(tmpdir, ignore_errors=True)
            if self._active.get(entry.job_id) is entry:
                self._active.pop(entry.job_id, None)

    def _apply_meta(self, entry: _Entry, meta: dict, limits: _Limits) -> None:
        """Show the resolved title/duration while it downloads, then enforce the caps on the metadata."""
        self.store.update(entry.job_id, filename=safe_filename(meta["title"], "m4a"),
                          audio_sec=meta["duration_sec"])
        self.publish(entry.job_id)
        if meta["duration_sec"] is not None and meta["duration_sec"] > limits.max_sec:
            raise _too_long(meta["duration_sec"], limits.max_sec)
        if meta["bytes_approx"] is not None and meta["bytes_approx"] > limits.max_bytes:
            raise _too_large(meta["bytes_approx"], limits.max_bytes)
        if not meta["audio"]:
            raise LinkError(422, "no_audio", "This video has no audio track.")
        needed = min(meta["bytes_approx"] or limits.max_bytes, limits.max_bytes)
        try:
            check_free_space(self.uploads_dir, needed)
        except UploadError as e:
            raise LinkError(507, "no_space", str(e)) from e

    def _fail(self, entry: _Entry, error: LinkError) -> None:
        if entry.cancelled:
            return
        row = self.store.row(entry.job_id)
        if row is None or row["status"] != "fetching":
            return
        log.info("link import %s: %s (%s)", entry.job_id, error.code, error)
        self.store.update(entry.job_id, status="failed", fetch_status="failed", finished_at=now_iso(),
                          error=str(error), fetch_progress=None, audio_available=0)
        self.publish(entry.job_id)

    async def _metadata(self, url: str) -> dict:
        cmd = [self.bin, "--no-config", "--no-exec", "--no-playlist", "--no-warnings", "--dump-single-json",
               "--skip-download", "--socket-timeout", "20", url]
        try:
            code, out, err = await self._run_proc(cmd, timeout=PREVIEW_TIMEOUT_SEC)
        except FileNotFoundError as e:
            raise LinkError(503, "unavailable", "Link import isn't available in this image (yt-dlp is missing).") from e
        if code != 0:
            log.info("yt-dlp metadata failed for %s: %s", url, err[-500:])
            raise map_error(err)
        try:
            data = json.loads(out)
        except ValueError as e:
            raise LinkError(502, "network", "Couldn't read that link. Check this machine's connection and try "
                                            "again.", retryable=True) from e
        if not isinstance(data, dict):
            raise LinkError(502, "network", "Couldn't read that link. Check this machine's connection and try "
                                            "again.", retryable=True)
        if data.get("entries"):                            # a playlist URL: the first item only
            data = next((e for e in data["entries"] if e), {})
        size = data.get("filesize") or data.get("filesize_approx")
        duration = data.get("duration")
        return {
            "site": site_label(data.get("extractor_key") or data.get("extractor")),
            "title": data.get("title") or data.get("id") or "Link",
            "duration_sec": round(float(duration), 3) if isinstance(duration, (int, float)) else None,
            "bytes_approx": int(size) if isinstance(size, (int, float)) and size > 0 else None,
            "audio": str(data.get("acodec") or "").lower() != "none",
        }

    async def _download(self, entry: _Entry, tmpdir: str, limits: _Limits) -> str | None:
        outtmpl = os.path.join(tmpdir, "audio.%(ext)s")
        cmd = [self.bin, "--no-config", "--no-exec", "--no-playlist", "--no-warnings", "--no-simulate",
               "--newline", "--progress", "--progress-template",
               f"download:{PROGRESS_PREFIX} %(progress.downloaded_bytes)s %(progress.total_bytes)s "
               f"%(progress.total_bytes_estimate)s",
               "-x", "--audio-format", "m4a", "--audio-quality", "0",
               "--max-filesize", str(limits.max_bytes),
               "--match-filter", f"duration <=? {limits.max_sec}",     # `?` = pass when the duration is unknown
               "--socket-timeout", "20", "--retries", "3",
               "-o", outtmpl, entry.url]
        try:
            code, _, err = await self._run_proc(cmd, timeout=DOWNLOAD_TIMEOUT_SEC, entry=entry,
                                                on_line=lambda line: self._on_progress(entry, line, limits))
        except FileNotFoundError as e:
            raise LinkError(503, "unavailable", "Link import isn't available in this image (yt-dlp is missing).") from e
        if entry.cancelled:
            return None
        if entry.over_cap:
            raise LinkError(422, "too_large", "That file is larger than the link limit - download it and upload it "
                                              "instead.")
        if code != 0:
            log.info("yt-dlp download failed for %s: %s", entry.url, err[-500:])
            raise map_error(err)
        try:
            names = [n for n in os.listdir(tmpdir)
                     if not n.startswith(".") and not n.endswith((".part", ".ytdl", ".temp"))]
        except OSError as e:
            raise LinkError(502, "network", "The download produced no file.") from e
        if not names:
            raise LinkError(422, "no_audio", "This video has no audio track.")
        return os.path.join(tmpdir, max(names, key=lambda n: os.path.getsize(os.path.join(tmpdir, n))))

    def _on_progress(self, entry: _Entry, line: str, limits: _Limits) -> None:
        if not line.startswith(PROGRESS_PREFIX) or entry.over_cap:
            return
        parts = line[len(PROGRESS_PREFIX):].split()
        if len(parts) < 3:
            return
        done = _int_or_none(parts[0])
        total = _int_or_none(parts[1]) or _int_or_none(parts[2])
        if done is None:
            return
        if done > limits.max_bytes:
            entry.over_cap = True
            self._terminate(entry)
            return
        now = time.monotonic()
        pct = int(done * 100 / total) if total else -1
        if total and pct == entry.pct:                    # one DB write per percent
            return
        if not total and now - entry.last_publish < 1.0:  # unknown size: bytes only, once a second
            return
        entry.pct = pct
        self.store.update(entry.job_id, fetch_bytes=done, fetch_total=total,
                          fetch_progress=round(min(done / total, 0.99), 4) if total else None)
        if now - entry.last_publish >= 1.0:               # SSE at most once a second, like a running job
            entry.last_publish = now
            self.publish(entry.job_id)

    # --- child process ---
    def _terminate(self, entry: _Entry) -> None:
        """SIGTERM to the child's process group (yt-dlp spawns ffmpeg). Safe to call twice."""
        proc = entry.proc
        if proc is None or proc.returncode is not None:
            return
        if not entry.killed_at:                      # the grace period starts once, not on every progress line
            entry.killed_at = time.monotonic()
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass

    @staticmethod
    def _sigkill(proc: asyncio.subprocess.Process) -> None:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass

    async def _kill(self, proc: asyncio.subprocess.Process) -> None:
        if proc.returncode is not None:
            return
        self._sigkill(proc)
        try:
            await asyncio.wait_for(proc.wait(), KILL_GRACE_SEC)
        except asyncio.TimeoutError:
            log.warning("yt-dlp child %s did not die after SIGKILL", proc.pid)

    async def _run_proc(self, cmd: list[str], *, timeout: float, entry: _Entry | None = None,
                        on_line=None) -> tuple[int, str, str]:
        """Run a child with a wall-clock and a stall timeout; returns (code, stdout, stderr tail)."""
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE, start_new_session=True, limit=STREAM_LIMIT)
        if entry is not None:
            entry.proc = proc
        out_chunks: list[str] = []
        err_lines: list[str] = []
        last = [time.monotonic()]
        too_big = [False]

        async def pump(stream, sink: list[str], is_stdout: bool) -> None:
            if is_stdout and on_line is None:
                # metadata: one JSON line that can be far larger than readline()'s limit, so read chunks.
                # Decode incrementally: a multi-byte UTF-8 character can straddle a chunk boundary, and
                # decoding each chunk on its own would turn its halves into U+FFFD (a corrupted title).
                decoder = codecs.getincrementaldecoder("utf-8")("replace")
                total = 0
                while True:
                    raw = await stream.read(64 * 1024)
                    if not raw:
                        sink.append(decoder.decode(b"", final=True))
                        return
                    last[0] = time.monotonic()
                    total += len(raw)
                    if total > MAX_METADATA_BYTES:
                        too_big[0] = True
                        self._sigkill(proc)          # stop a child that would keep writing into a full pipe
                        return
                    sink.append(decoder.decode(raw))
                return
            while True:
                raw = await stream.readline()
                if not raw:
                    return
                text = raw.decode("utf-8", "replace").rstrip()
                last[0] = time.monotonic()
                sink.append(text)
                if not is_stdout:
                    del sink[:-40]                     # stderr: only the tail is read
                else:
                    del sink[:-40]                     # a download: progress lines, the output file is on disk
                    on_line(text)

        pumps = [asyncio.create_task(pump(proc.stdout, out_chunks, True)),
                 asyncio.create_task(pump(proc.stderr, err_lines, False))]
        waiter = asyncio.create_task(proc.wait())
        started = time.monotonic()
        timed_out = stalled = False
        try:
            while not waiter.done():
                await asyncio.wait({waiter}, timeout=POLL_SEC)
                if waiter.done():
                    break
                if time.monotonic() - started > timeout:
                    timed_out = True
                elif entry is not None and (entry.cancelled or entry.over_cap):
                    # A cancelled job or a download that went over the byte cap: SIGTERM, then SIGKILL if the
                    # child ignores it (it keeps printing progress, so the stall timeout alone would never fire).
                    self._terminate(entry)
                    if time.monotonic() - entry.killed_at > KILL_GRACE_SEC:
                        self._sigkill(proc)
                elif time.monotonic() - last[0] > STALL_SEC:
                    stalled = True
                if timed_out or stalled:
                    await self._kill(proc)
                    break
        finally:
            if proc.returncode is None:
                await self._kill(proc)
            await asyncio.gather(*pumps, return_exceptions=True)
            if not waiter.done():
                await waiter
        if too_big[0]:
            raise LinkError(502, "network", "That link's details are too large to read. Download the file and upload "
                                            "it instead.")
        if timed_out:
            raise LinkError(502, "network", "That download took too long. Check this machine's connection and try "
                                            "again.", retryable=True)
        if stalled:
            raise LinkError(502, "network", "The download stopped making progress. Check this machine's connection "
                                            "and try again.", retryable=True)
        return proc.returncode or 0, "".join(out_chunks), "\n".join(err_lines)


def _int_or_none(text: str) -> int | None:
    try:
        value = int(float(text))
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


# ------------------------------------------------------------------------------------------------ API
class LinkResolve(BaseModel):
    # The real limit is validate_url_syntax (MAX_URL_CHARS), so an over-long URL is a friendly `invalid_url`
    # 422 instead of Pydantic's generic body; this Field bound only stops an absurd request body.
    url: str = Field("", max_length=MAX_BODY_CHARS)


class FromUrl(LinkResolve):
    language: str | None = Field(None, max_length=10)
    prompt: str | None = None
    model: str | None = Field(None, max_length=200)
    worker_id: str | None = Field(None, max_length=64)
    note_id: str | None = Field(None, max_length=64)      # P9 S8: the link becomes a part of this note


def _svc(request: Request):
    return request.app.state.services


def _err(e: LinkError) -> JSONResponse:
    return JSONResponse(e.payload(), status_code=e.status)


def build_router() -> APIRouter:
    from .services import IngestError          # imported here: services imports this module

    router = APIRouter(prefix="/api")

    @router.post("/link/resolve")
    async def resolve(request: Request, body: LinkResolve):
        """Preview a link for the dialog: site, title, duration and approximate size (no download)."""
        try:
            return await _svc(request).fetch.preview(body.url)
        except LinkError as e:
            return _err(e)

    @router.post("/jobs/from-url", status_code=201)
    async def from_url(request: Request, body: FromUrl):
        """Create the `fetching` job; the audio joins the normal queue when the download finishes."""
        try:
            job = await _svc(request).create_link_job(url=body.url, language=body.language, prompt=body.prompt,
                                                      model=body.model, worker_id=body.worker_id, note_id=body.note_id)
        except LinkError as e:
            return _err(e)
        except IngestError as e:
            return JSONResponse({"error": str(e), "detail": str(e), **({"code": e.code} if e.code else {})},
                                status_code=e.status)
        return JSONResponse(job, status_code=201)

    return router
