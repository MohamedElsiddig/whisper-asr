"""P3.8 S4: link import — the SSRF guard, the caps, the fetch lifecycle, cancel and the settings.

No network and no real yt-dlp: a fake `yt-dlp` is put first on PATH (it answers `--version`, `--dump-single-json`
and a download with progress lines, and fails with the same stderr strings the real tool uses), and the DNS
lookup plus the redirect pre-flight are replaced, because a test container has neither.
"""
import asyncio
import os
import time

import httpx
import pytest

from whisper_app import imports
from whisper_app.imports import LinkError, address_allowed, map_error, safe_filename, validate_url_syntax
from whisper_app.jobs import FETCH_INTERRUPTED

PUBLIC = ["93.184.216.34"]

FAKE_YTDLP = r'''#!/usr/bin/env python3
import json, os, sys, time, wave
from urllib.parse import urlsplit

args = sys.argv[1:]
if "--version" in args:
    print("2026.10.21")
    raise SystemExit(0)
url = args[-1]
path = urlsplit(url).path.strip("/") or "ok"
state = os.environ.get("FAKE_STATE_DIR", "")
marker = os.path.join(state, path + ".seen")

def fail(msg):
    sys.stderr.write("ERROR: " + msg + "\n")
    raise SystemExit(1)

META = {
    "long": {"title": "Long Talk", "duration": 20000, "filesize_approx": 900000000},
    "huge": {"title": "Huge Talk", "duration": 600, "filesize_approx": 2 * (1 << 30)},
    "noaudio": {"title": "Silent Film", "duration": 60, "acodec": "none"},
    "big": {"title": "Big Talk", "duration": 600, "filesize_approx": None},
    "stubborn": {"title": "Stubborn Talk", "duration": 600, "filesize_approx": None},
}
if "--dump-single-json" in args:
    if path in ("private", "removed"):
        fail("[youtube] x: Private video. Sign in if you've been granted access to this video")
    if path == "signin":
        fail("[youtube] x: Sign in to confirm your age. This video may be inappropriate for some users.")
    if path == "bot":
        fail("[youtube] x: Sign in to confirm you're not a bot. Use --cookies-from-browser")
    if path == "network":
        fail("Unable to download webpage: <urlopen error [Errno -3] Temporary failure in name resolution>")
    if path == "unsupported":
        fail("Unsupported URL: https://media.example.test/unsupported")
    if path == "bigmeta":
        # yt-dlp prints the whole metadata as ONE line; a long video is ~650 KB, past readline()'s 64 KiB limit.
        # The title is multi-byte UTF-8 and the payload is 200 KB, so the read chunks also cross character bytes.
        meta = {"title": "Big Metadata Talk \u2014 \u0627\u0644\u0645\u062d\u0627\u062f\u062b\u0629 "
                         "\u0627\u0644\u0635\u0648\u062a\u064a\u0629",
                "duration": 1234.5, "filesize_approx": 12345678,
                "extractor_key": "Youtube", "acodec": "opus", "description": "x" * 200000,
                "formats": [{"format_id": "251", "ext": "webm", "abr": 128, "filesize": 12345678}]}
        sys.stdout.buffer.write(json.dumps(meta, ensure_ascii=False).encode("utf-8") + b"\n")
        sys.stdout.buffer.flush()
        raise SystemExit(0)
    meta = {"title": "Fake Talk", "duration": 48.0, "filesize_approx": 4000000,
            "extractor_key": "Youtube", "acodec": "opus"}
    meta.update(META.get(path, {}))
    print(json.dumps(meta))
    raise SystemExit(0)

out = "audio.m4a"
for i, a in enumerate(args):
    if a == "-o" and i + 1 < len(args):
        out = args[i + 1].replace("%(ext)s", "m4a")
if path == "flaky" and not os.path.exists(marker):
    open(marker, "w").close()
    fail("[youtube] x: Private video. Sign in if you've been granted access to this video")
if path == "hang":
    time.sleep(120)
if path == "nofile":
    raise SystemExit(0)
if path == "stubborn":
    import signal
    signal.signal(signal.SIGTERM, signal.SIG_IGN)      # only SIGKILL stops this one
    total = 8_000_000
    for i in range(1, 200):
        sys.stdout.write("__PROGRESS__ %d %d NA\n" % (min(total, 200000 * i), total))
        sys.stdout.flush()
        time.sleep(0.05)
total = 8_000_000 if path == "big" else 4_000_000
steps = 20 if path in ("slow", "big") else 5
for i in range(1, steps + 1):
    sys.stdout.write("__PROGRESS__ %d %d NA\n" % (total * i // steps, total))
    sys.stdout.flush()
    time.sleep(0.1 if path == "slow" else 0.02)
with wave.open(out, "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(16000)
    w.writeframes(b"\x00\x00" * 8000)
raise SystemExit(0)
'''

URL = "https://media.example.test/ok"


@pytest.fixture
def link(tmp_path, monkeypatch):
    """The fake downloader on PATH plus the two network steps replaced (DNS + redirect pre-flight)."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    exe = bin_dir / "yt-dlp"
    exe.write_text(FAKE_YTDLP)
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_STATE_DIR", str(tmp_path / "state"))
    (tmp_path / "state").mkdir()
    monkeypatch.setattr(imports, "resolved_addresses", lambda host, port: list(PUBLIC))

    async def no_redirects(url, *, transport=None):
        return url

    monkeypatch.setattr(imports, "check_redirects", no_redirects)
    return exe


def link_url(path: str) -> str:
    return f"https://media.example.test/{path}"


async def wait_job(h, job_id, statuses, timeout=10.0):
    deadline = time.monotonic() + timeout
    while True:
        job = (await h.client.get(f"/api/jobs/{job_id}")).json()
        if job["status"] in statuses:
            return job
        assert time.monotonic() < deadline, f"timeout, job is {job['status']}"
        await asyncio.sleep(0.02)


async def post_url(h, url=URL, **body):
    return await h.client.post("/api/jobs/from-url", json={"url": url, **body})


def import_dirs(h):
    return [n for n in os.listdir(h.svc.fetch.imports_dir)
            if os.path.isdir(os.path.join(h.svc.fetch.imports_dir, n))]


def upload_files(h):
    return sorted(os.listdir(h.svc.uploads))


# --------------------------------------------------------------------------------------- URL guard
@pytest.mark.parametrize("url", ["http://example.com/a.mp3", "https://example.com/a", "https://EXAMPLE.com/x",
                                 "https://example.com:8443/a?b=c#d"])
def test_url_syntax_accepts_http_and_https(url):
    assert validate_url_syntax(url) == url


@pytest.mark.parametrize("url", ["", "   ", "not a url", "file:///etc/passwd", "ftp://example.com/a.mp3",
                                 "data:audio/wav;base64,AAAA", "javascript:alert(1)", "https://",
                                 "https://user:pw@example.com/a", "https://example.com/a b",
                                 "https://example.com:99999/a", "https://example.com/" + "a" * 5000])
def test_url_syntax_rejects(url):
    with pytest.raises(LinkError) as e:
        validate_url_syntax(url)
    assert e.value.status == 422 and e.value.code == "invalid_url"


@pytest.mark.parametrize("ip,allowed", [
    ("127.0.0.1", False), ("127.1.2.3", False), ("10.1.2.3", False), ("172.16.0.1", False),
    ("192.168.1.5", False), ("169.254.169.254", False), ("100.64.0.1", False), ("0.0.0.0", False),
    ("224.0.0.1", False), ("255.255.255.255", False), ("::1", False), ("::", False), ("fc00::1", False),
    ("fd12:3456::1", False), ("fe80::1", False), ("::ffff:127.0.0.1", False), ("::ffff:192.168.1.1", False),
    ("93.184.216.34", True), ("8.8.8.8", True), ("2606:4700::1111", True)])
def test_address_allowed(ip, allowed):
    assert address_allowed(ip) is allowed


async def test_validate_url_rejects_a_hostname_that_resolves_private(monkeypatch):
    monkeypatch.setattr(imports, "resolved_addresses", lambda host, port: ["10.0.0.7"])
    with pytest.raises(LinkError) as e:
        await imports.validate_url("https://evil.example/a")
    assert e.value.status == 422 and e.value.code == "invalid_url"


async def test_validate_url_accepts_a_public_host(monkeypatch):
    monkeypatch.setattr(imports, "resolved_addresses", lambda host, port: list(PUBLIC))

    async def ok(url, *, transport=None):
        return url

    monkeypatch.setattr(imports, "check_redirects", ok)
    assert await imports.validate_url("https://example.com/a") == "https://example.com/a"


async def test_redirect_to_a_private_address_is_refused():
    """The hop is checked before yt-dlp ever sees it; 127.0.0.1 resolves locally, so no DNS is needed."""

    def handler(request):
        return httpx.Response(302, headers={"location": "http://127.0.0.1:9001/health"})

    with pytest.raises(LinkError) as e:
        await imports.check_redirects("https://example.com/a", transport=httpx.MockTransport(handler))
    assert e.value.status == 422 and e.value.code == "invalid_url"


async def test_redirect_chain_of_public_hosts_is_followed(monkeypatch):
    monkeypatch.setattr(imports, "resolved_addresses", lambda host, port: list(PUBLIC))
    seen = []

    def handler(request):
        seen.append(str(request.url))
        if request.url.host == "example.com":
            return httpx.Response(302, headers={"location": "https://cdn.example.org/a.mp3"})
        return httpx.Response(200)

    final = await imports.check_redirects("https://example.com/a", transport=httpx.MockTransport(handler))
    assert final == "https://cdn.example.org/a.mp3" and len(seen) == 2


async def test_redirect_loop_is_refused(monkeypatch):
    monkeypatch.setattr(imports, "resolved_addresses", lambda host, port: list(PUBLIC))

    def handler(request):
        return httpx.Response(302, headers={"location": "https://example.com/again"})

    with pytest.raises(LinkError) as e:
        await imports.check_redirects("https://example.com/a", transport=httpx.MockTransport(handler))
    assert e.value.code == "invalid_url"


# --------------------------------------------------------------------------------------- error copy
@pytest.mark.parametrize("stderr,code,status", [
    ("ERROR: [youtube] x: Private video. Sign in if you've been granted access", "removed", 422),
    ("ERROR: [youtube] x: Video unavailable", "removed", 422),
    ("ERROR: [youtube] dQw4w9WgXcQ: This video is unavailable", "removed", 422),
    ("ERROR: [youtube] x: This video has been removed by the uploader", "removed", 422),
    ("ERROR: [generic] x: Unable to download webpage: HTTP Error 404: File not found", "removed", 422),
    ("ERROR: [youtube] x: Sign in to confirm your age", "signin_required", 422),
    ("ERROR: [youtube] x: This video is available to this channel's members", "signin_required", 422),
    ("ERROR: [youtube] x: Sign in to confirm you're not a bot", "bot_check", 502),
    ("ERROR: [download] File is larger than max-filesize (64078 bytes > 1000 bytes)", "too_large", 422),
    ("ERROR: [youtube] x: does not pass filter duration <=? 10800", "too_long", 422),
    ("ERROR: [youtube] x: Requested format is not available", "no_audio", 422),
    ("ERROR: Unsupported URL: https://example.com/a", "unsupported", 422),
    ("ERROR: [generic] x: Unable to download webpage: timed out", "network", 502),
])
def test_map_error(stderr, code, status):
    e = map_error(stderr)
    assert (e.code, e.status) == (code, status)
    assert e.retryable is (code in ("bot_check", "network"))


def test_safe_filename_strips_path_characters():
    name = safe_filename('a/b:c*?"<>|d', "m4a")
    assert not set(name) & set('/:*?"<>|') and name.startswith("a-b-c") and name.endswith(".m4a")
    assert safe_filename("", "m4a") == "Link.m4a"
    assert len(safe_filename("x" * 500, "m4a")) <= 125


# --------------------------------------------------------------------------------------- preview
async def test_resolve_returns_the_preview(link, make_harness):
    h = await make_harness()
    r = await h.client.post("/api/link/resolve", json={"url": URL})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["site"], body["title"], body["duration_sec"], body["bytes_approx"], body["audio"]) == (
        "YouTube", "Fake Talk", 48.0, 4000000, True)
    assert body["url"] == URL and body["ytdlp_version"] == "2026.10.21"
    assert body["limits"] == {"max_minutes": 180, "max_mb": 1024}


@pytest.mark.parametrize("path,code", [("long", "too_long"), ("huge", "too_large"), ("noaudio", "no_audio"),
                                       ("private", "removed"), ("signin", "signin_required"), ("bot", "bot_check"),
                                       ("network", "network"), ("unsupported", "unsupported")])
async def test_resolve_reports_friendly_errors(link, make_harness, path, code):
    h = await make_harness()
    r = await h.client.post("/api/link/resolve", json={"url": link_url(path)})
    assert r.status_code in (422, 502), r.text
    body = r.json()
    assert body["code"] == code and body["message"] and body["error"] == body["message"]
    assert body["retryable"] is (code in ("bot_check", "network"))


async def test_resolve_rejects_a_bad_url(link, make_harness):
    h = await make_harness()
    r = await h.client.post("/api/link/resolve", json={"url": "file:///etc/passwd"})
    assert r.status_code == 422 and r.json()["code"] == "invalid_url"


# --------------------------------------------------------------------------------------- the fetch
async def test_from_url_creates_a_fetching_job_then_joins_the_queue(link, make_harness):
    h = await make_harness()
    r = await post_url(h)
    assert r.status_code == 201, r.text
    job = r.json()
    assert job["status"] == "fetching" and job["source"] == "link" and job["source_url"] == URL
    assert job["fetch_status"] in ("pending", "downloading")

    done = await wait_job(h, job["id"], ("done", "failed", "cancelled"))
    assert done["status"] == "done", done.get("error")
    assert done["fetch_status"] == "done" and done["fetch_progress"] == 1
    assert done["fetch_bytes"] == done["fetch_total"] == done["size_bytes"] > 0
    assert done["filename"] == "Fake Talk.m4a" and done["audio_sec"] > 0 and done["audio_available"] is True
    assert os.path.exists(os.path.join(h.svc.uploads, f"{job['id']}.m4a"))
    assert import_dirs(h) == []                     # the temp dir goes once the file moved to uploads
    assert done["segment_count"] >= 1               # it really went through the queue


async def test_fetching_job_is_not_in_the_queue(link, make_harness):
    h = await make_harness()
    job = (await post_url(h, link_url("hang"))).json()
    assert job["status"] == "fetching"
    assert all(r["id"] != job["id"] for r in h.svc.store.queued())
    assert h.svc.store.counts() == {"waiting": 0, "running": 0}
    listed = (await h.client.get("/api/jobs?status=fetching")).json()["items"]
    assert [j["id"] for j in listed] == [job["id"]]
    await h.client.post(f"/api/jobs/{job['id']}/cancel")


async def test_progress_is_visible_while_downloading(link, make_harness):
    h = await make_harness()
    job = (await post_url(h, link_url("slow"))).json()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        cur = (await h.client.get(f"/api/jobs/{job['id']}")).json()
        if cur["fetch_status"] == "downloading" and (cur["fetch_progress"] or 0) > 0:
            assert 0 < cur["fetch_progress"] < 1 and cur["fetch_bytes"] > 0 and cur["fetch_total"] == 4000000
            break
        await asyncio.sleep(0.02)
    else:
        pytest.fail("no progress was ever published")
    await h.client.post(f"/api/jobs/{job['id']}/cancel")


async def test_cancel_during_fetch_kills_the_child_and_drops_the_temp_dir(link, make_harness):
    h = await make_harness()
    job = (await post_url(h, link_url("hang"))).json()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if (await h.client.get(f"/api/jobs/{job['id']}")).json()["fetch_status"] == "downloading":
            break
        await asyncio.sleep(0.02)
    r = await h.client.post(f"/api/jobs/{job['id']}/cancel")
    assert r.status_code == 200
    cancelled = r.json()
    assert cancelled["status"] == "cancelled" and cancelled["fetch_status"] == "cancelled"
    assert cancelled["error"] is None and cancelled["audio_available"] is False
    for _ in range(100):                            # the child gets SIGTERM, then the task cleans up
        if not h.svc.fetch._active and import_dirs(h) == []:
            break
        await asyncio.sleep(0.05)
    assert h.svc.fetch._active == {} and import_dirs(h) == []
    assert upload_files(h) == []
    again = (await h.client.post(f"/api/jobs/{job['id']}/cancel")).json()   # idempotent
    assert again["status"] == "cancelled"


async def test_download_failure_is_mapped_and_cleaned_up(link, make_harness):
    h = await make_harness()
    job = (await post_url(h, link_url("private"))).json()
    failed = await wait_job(h, job["id"], ("failed",))
    assert failed["fetch_status"] == "failed" and "private or has been removed" in failed["error"]
    assert failed["audio_available"] is False
    assert import_dirs(h) == [] and upload_files(h) == []


async def test_missing_output_file_is_no_audio(link, make_harness):
    h = await make_harness()
    job = (await post_url(h, link_url("nofile"))).json()
    failed = await wait_job(h, job["id"], ("failed",))
    assert "no audio track" in failed["error"] and failed["fetch_status"] == "failed"


async def test_byte_cap_kills_the_download(link, make_harness):
    h = await make_harness()
    await h.client.put("/api/settings", json={"import_max_mb": 1})
    job = (await post_url(h, link_url("big"))).json()
    failed = await wait_job(h, job["id"], ("failed",))
    assert "larger than the link limit" in failed["error"] and failed["fetch_status"] == "failed"
    assert upload_files(h) == [] and import_dirs(h) == []


async def test_too_many_concurrent_fetches(link, make_harness):
    h = await make_harness()
    h.svc.fetch.max_concurrent = 1
    first = (await post_url(h, link_url("hang"))).json()
    r = await post_url(h, link_url("hang"))
    assert r.status_code == 429 and r.json()["code"] == "too_many"
    await h.client.post(f"/api/jobs/{first['id']}/cancel")


async def test_delete_a_fetching_job(link, make_harness):
    h = await make_harness()
    job = (await post_url(h, link_url("hang"))).json()
    assert (await h.client.delete(f"/api/jobs/{job['id']}")).status_code == 204
    assert (await h.client.get(f"/api/jobs/{job['id']}")).status_code == 404
    for _ in range(100):
        if import_dirs(h) == []:
            break
        await asyncio.sleep(0.05)
    assert import_dirs(h) == []


async def test_retry_a_failed_fetch_starts_a_new_job(link, make_harness):
    h = await make_harness()
    job = (await post_url(h, link_url("flaky"))).json()
    failed = await wait_job(h, job["id"], ("failed",))
    assert failed["source_url"] == link_url("flaky")

    r = await h.client.post(f"/api/jobs/{job['id']}/retry")
    assert r.status_code == 201, r.text
    retried = r.json()
    assert retried["id"] != job["id"] and retried["status"] == "fetching"
    done = await wait_job(h, retried["id"], ("done", "failed"))
    assert done["status"] == "done", done.get("error")


async def test_retry_keeps_a_default_model_default_and_an_explicit_one_explicit(link, make_harness):
    h = await make_harness()
    job = (await post_url(h, link_url("flaky"))).json()
    await wait_job(h, job["id"], ("failed",))
    r = await h.client.post(f"/api/jobs/{job['id']}/retry")
    assert r.status_code == 201 and h.svc.store.row(r.json()["id"])["model_explicit"] == 0
    await wait_job(h, r.json()["id"], ("done", "failed"))
    h.svc.store.db.execute("UPDATE jobs SET model_explicit=1 WHERE id=?", (job["id"],))
    r = await h.client.post(f"/api/jobs/{job['id']}/retry")
    assert r.status_code == 201 and h.svc.store.row(r.json()["id"])["model_explicit"] == 1


async def test_fetching_jobs_fail_on_restart_recovery(make_harness):
    h = await make_harness()
    job_id = h.svc.store.create(filename="x.m4a", source="link", size_bytes=0, audio_sec=None,
                                language_req="auto", prompt="", audio_path=None, audio_mime=None,
                                status="fetching", source_url=URL, fetch_status="pending")
    h.svc.store.recover_running()
    row = h.svc.store.row(job_id)
    assert row["status"] == "failed" and row["fetch_status"] == "failed" and row["error"] == FETCH_INTERRUPTED


# --------------------------------------------------------------------------------------- settings
async def test_link_settings_defaults_and_patch(link, make_harness):
    h = await make_harness()
    s = (await h.client.get("/api/settings")).json()
    assert (s["import_enabled"], s["import_max_minutes"], s["import_max_mb"]) == (True, 180, 1024)
    s = (await h.client.put("/api/settings", json={"import_max_minutes": 60, "import_max_mb": 512})).json()
    assert (s["import_max_minutes"], s["import_max_mb"]) == (60, 512)
    assert (await h.client.put("/api/settings", json={"import_max_minutes": None})).status_code == 422
    assert (await h.client.put("/api/settings", json={"import_max_minutes": 0})).status_code == 422


async def test_link_import_off_refuses_new_fetches(link, make_harness):
    h = await make_harness()
    await h.client.put("/api/settings", json={"import_enabled": False})
    r = await post_url(h)
    assert r.status_code == 403 and r.json()["code"] == "disabled" and "off in Settings" in r.json()["error"]
    assert h.svc.fetch._active == {}


async def test_health_reports_the_ytdlp_version(link, make_harness):
    h = await make_harness()
    h.svc.fetch._version = imports._UNSET        # the fixture installed the fake after the app booted
    assert (await h.client.get("/api/health")).json()["ytdlp_version"] == "2026.10.21"


# --------------------------------------------------------------------------------------- review fixes
async def test_from_url_refuses_a_hostname_that_resolves_private(link, make_harness, monkeypatch):
    """The from-url path runs the SSRF guard itself: a link is not queued before its address is checked."""
    h = await make_harness()
    monkeypatch.setattr(imports, "resolved_addresses", lambda host, port: ["127.0.0.1"])
    r = await post_url(h)
    assert r.status_code == 422 and r.json()["code"] == "invalid_url"
    assert h.svc.fetch._active == {} and upload_files(h) == []


async def test_oversized_url_is_a_friendly_invalid_url(link, make_harness):
    h = await make_harness()
    r = await post_url(h, "https://example.com/" + "a" * 5000)
    assert r.status_code == 422 and r.json()["code"] == "invalid_url" and r.json()["message"]


async def test_url_filename_is_always_a_safe_name():
    urls = ("https://example.com/a/b/talk.mp3", "https://example.com/",
            "https://example.com/a/..%2F..%2Fetc/passwd", "https://example.com/" + "x" * 400 + ".m4a")
    for url in urls:
        name = imports.url_filename(url)
        assert os.path.basename(name) == name and "/" not in name and len(name) <= 125
    assert imports.url_filename("https://example.com/a/b/talk.mp3") == "talk.mp3"


async def test_resolve_is_off_when_link_import_is_off(link, make_harness):
    h = await make_harness()
    await h.client.put("/api/settings", json={"import_enabled": False})
    r = await h.client.post("/api/link/resolve", json={"url": URL})
    assert r.status_code == 403 and r.json()["code"] == "disabled"


async def test_resolve_refuses_when_lookups_are_busy(link, make_harness):
    h = await make_harness()
    h.svc.fetch._previews = asyncio.Semaphore(0)     # both slots taken
    r = await h.client.post("/api/link/resolve", json={"url": URL})
    assert r.status_code == 429 and r.json()["code"] == "too_many" and r.json()["retryable"] is True


async def test_retry_surfaces_a_link_error_instead_of_a_500(link, make_harness, monkeypatch):
    h = await make_harness()
    job = (await post_url(h, link_url("private"))).json()
    await wait_job(h, job["id"], ("failed",))

    state = {"unreachable": True}

    async def check(url, *, transport=None):
        if state["unreachable"]:
            raise LinkError(502, "network", "Couldn't reach that link. Check this machine's connection and try "
                                            "again.", retryable=True)
        return url

    monkeypatch.setattr(h.svc.fetch, "check_url", check)
    r = await h.client.post(f"/api/jobs/{job['id']}/retry")
    assert r.status_code == 502, r.text
    body = r.json()
    assert body["code"] == "network" and body["retryable"] is True
    assert body["message"] and body["error"] == body["message"]

    state["unreachable"] = False
    h.svc.fetch.max_concurrent = 0                   # the same route must also answer 429, not 500
    r = await h.client.post(f"/api/jobs/{job['id']}/retry")
    assert r.status_code == 429 and r.json()["code"] == "too_many"


async def test_over_cap_kills_a_child_that_ignores_sigterm(link, make_harness, monkeypatch):
    monkeypatch.setattr(imports, "KILL_GRACE_SEC", 0.1)
    h = await make_harness()
    await h.client.put("/api/settings", json={"import_max_mb": 1})
    job = (await post_url(h, link_url("stubborn"))).json()
    started = time.monotonic()
    failed = await wait_job(h, job["id"], ("failed",), timeout=15)
    assert time.monotonic() - started < 5, "the child ignored SIGTERM: SIGKILL escalation did not fire"
    assert "larger than the link limit" in failed["error"] and failed["fetch_status"] == "failed"
    assert import_dirs(h) == [] and upload_files(h) == []


async def test_close_all_stops_running_fetches(link, make_harness):
    h = await make_harness()
    job = (await post_url(h, link_url("hang"))).json()
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if (await h.client.get(f"/api/jobs/{job['id']}")).json()["fetch_status"] == "downloading":
            break
        await asyncio.sleep(0.02)
    await h.svc.fetch.close_all()
    assert h.svc.fetch._active == {} and import_dirs(h) == []
    # shutdown does not rewrite the row: boot recovery fails it with "interrupted by a restart"
    assert h.svc.store.row(job["id"])["status"] == "fetching"


# --------------------------------------------------------------------------------------- metadata size
async def test_resolve_parses_a_very_large_single_line_metadata(link, make_harness):
    """yt-dlp's `--dump-single-json` output is one line: ~650 KB for a long video, far past readline()'s 64 KiB."""
    h = await make_harness()
    r = await h.client.post("/api/link/resolve", json={"url": link_url("bigmeta")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["title"] == ("Big Metadata Talk \u2014 \u0627\u0644\u0645\u062d\u0627\u062f\u062b\u0629 "
                             "\u0627\u0644\u0635\u0648\u062a\u064a\u0629")
    assert "\ufffd" not in body["title"], "the multi-byte title was decoded chunk by chunk"
    assert body["duration_sec"] == 1234.5 and body["bytes_approx"] == 12345678 and body["site"] == "YouTube"


async def test_metadata_beyond_the_cap_fails_gracefully(link, make_harness, monkeypatch):
    monkeypatch.setattr(imports, "MAX_METADATA_BYTES", 1000)   # the fake prints ~200 KB
    h = await make_harness()
    started = time.monotonic()
    r = await h.client.post("/api/link/resolve", json={"url": link_url("bigmeta")})
    assert time.monotonic() - started < 10
    assert r.status_code == 502 and r.json()["code"] == "network"
    assert "too large to read" in r.json()["message"] and r.json()["retryable"] is False
