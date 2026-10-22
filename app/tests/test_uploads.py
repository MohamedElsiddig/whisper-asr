"""Streaming uploads: limits while streaming, early Content-Length reject, disk space, video containers."""
import os
import shutil
import subprocess
from collections import namedtuple

import pytest

from whisper_app import uploads


async def test_early_reject_on_content_length(h):
    limit = h.svc.settings.max_upload_mb
    r = await h.client.post("/api/jobs", content=b"x", headers={
        "content-type": "multipart/form-data; boundary=b", "content-length": str((limit + 2) << 20)})
    assert r.status_code == 413
    r = await h.client.post("/v1/audio/transcriptions", content=b"x", headers={
        "content-type": "multipart/form-data; boundary=b", "content-length": str((limit + 2) << 20)})
    assert r.status_code == 413 and r.json()["error"]["type"] == "invalid_request_error"
    assert r.json()["error"]["code"] == "file_too_large"


async def test_limit_enforced_while_streaming_chunked_body(make_harness, settings):
    settings.max_upload_mb = 1
    h = await make_harness()
    body = b"\0" * (2 << 20)

    async def gen():  # no Content-Length: chunked transfer
        yield b"--b\r\nContent-Disposition: form-data; name=\"file\"; filename=\"a.wav\"\r\n" \
              b"Content-Type: audio/wav\r\n\r\n"
        for i in range(0, len(body), 65536):
            yield body[i:i + 65536]
        yield b"\r\n--b--\r\n"
    r = await h.client.post("/api/jobs", content=gen(), headers={"content-type": "multipart/form-data; boundary=b"})
    assert r.status_code == 413
    assert os.listdir(h.svc.uploads) == []          # partial file removed


async def test_insufficient_disk_returns_507(h, wav, monkeypatch):
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(uploads.shutil, "disk_usage", lambda p: Usage(100, 99, 1000))
    with open(wav, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": ("a.wav", f, "audio/wav")})
    assert r.status_code == 507 and "free space" in r.json()["error"]


async def test_upload_is_streamed_not_spooled(h, wav, monkeypatch):
    """The file part is written straight into /data/uploads (Starlette's SpooledTemporaryFile is not used)."""
    import starlette.datastructures as sd
    monkeypatch.setattr(sd.UploadFile, "__init__", lambda *a, **k: (_ for _ in ()).throw(AssertionError("spooled")))
    job = await h.upload(wav, prompt="x", language="en")
    assert job["prompt"] == "x" and job["language_req"] == "en"
    assert os.listdir(h.svc.uploads) == [f"{job['id']}.wav"]


@pytest.mark.parametrize("ext, codec", [("mkv", ["-c:v", "mpeg4", "-c:a", "aac"]),
                                        ("mov", ["-c:v", "mpeg4", "-c:a", "aac"]),
                                        ("mp4", ["-c:v", "mpeg4", "-c:a", "aac"])])
async def test_video_containers_use_audio_only(h, tmp_path, ext, codec):
    p = tmp_path / f"clip.{ext}"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=64x64:rate=5:duration=2",
                    "-f", "lavfi", "-i", "sine=duration=2", "-shortest", *codec, str(p)], check=True)
    with open(p, "rb") as f:
        r = await h.client.post("/api/jobs", files={"file": (p.name, f, "application/octet-stream")})
    assert r.status_code == 201, r.text
    done = await h.wait_status(r.json()["id"])
    assert done["status"] == "done" and h.worker.calls[-1]["bytes"] == pytest.approx(2 * 16000 * 4, rel=0.05)


async def test_path_ingest_checks_disk(h, host, wav, monkeypatch):
    shutil.copyfile(wav, host / "Downloads" / "r.wav")
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(uploads.shutil, "disk_usage", lambda p: Usage(100, 99, 10))
    from whisper_app.services import IngestError
    with pytest.raises(IngestError) as e:
        await h.svc.ingest_path(str(host / "Downloads" / "r.wav"), language="ar", prompt="")
    assert e.value.status == 507


def test_free_space_message_units():
    from whisper_app.uploads import _gb
    assert _gb(3 << 30) == "3.0 GB" and _gb(64 << 20) == "64 MB"
