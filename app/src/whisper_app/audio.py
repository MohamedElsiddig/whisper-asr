"""ffprobe/ffmpeg helpers: any input -> 16 kHz mono float32 PCM."""
import asyncio
import json
import os

SAMPLE_RATE = 16000
ALLOWED_EXT = {"ogg", "oga", "opus", "wav", "m4a", "mp3", "mpga", "mpeg", "flac", "webm", "mp4", "aac",
               "mov", "mkv", "m4v"}  # video containers: only the audio stream is used (-vn)
_MIME_EXT = {
    "audio/ogg": "ogg", "audio/opus": "opus", "audio/wav": "wav", "audio/x-wav": "wav", "audio/wave": "wav",
    "audio/mp4": "m4a", "audio/x-m4a": "m4a", "audio/m4a": "m4a", "audio/mpeg": "mp3", "audio/mp3": "mp3",
    "audio/flac": "flac", "audio/x-flac": "flac", "audio/webm": "webm", "video/webm": "webm",
    "video/mp4": "mp4", "audio/aac": "aac", "video/quicktime": "mov", "video/x-matroska": "mkv",
    "video/x-m4v": "m4v",
}
EXT_MIME = {"ogg": "audio/ogg", "oga": "audio/ogg", "opus": "audio/ogg", "wav": "audio/wav", "m4a": "audio/mp4",
            "mp3": "audio/mpeg", "mpga": "audio/mpeg", "mpeg": "audio/mpeg", "flac": "audio/flac",
            "webm": "audio/webm", "mp4": "video/mp4", "aac": "audio/aac", "mov": "video/quicktime",
            "mkv": "video/x-matroska", "m4v": "video/x-m4v"}


class DecodeError(Exception):
    pass


def pick_extension(filename: str, content_type: str | None) -> str | None:
    """Return the canonical extension for an upload, or None if the type isn't supported."""
    ext = os.path.splitext(filename or "")[1].lower().lstrip(".")
    if ext in ALLOWED_EXT:
        return ext
    ct = (content_type or "").split(";", 1)[0].strip().lower()
    return _MIME_EXT.get(ct)


async def _run(*args: str, timeout: float) -> tuple[int, bytes, bytes]:
    proc = await asyncio.create_subprocess_exec(
        *args, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except (asyncio.TimeoutError, asyncio.CancelledError):
        proc.kill()
        await proc.wait()
        raise
    return proc.returncode, out, err


async def probe_duration(path: str) -> float:
    """Duration in seconds; raises DecodeError if the file has no decodable audio stream."""
    try:
        code, out, err = await _run("ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                                    "stream=codec_type:format=duration", "-of", "json", path, timeout=60)
    except asyncio.TimeoutError:
        raise DecodeError("ffprobe timed out")
    if code != 0:
        raise DecodeError(err.decode(errors="replace").strip()[-300:] or "ffprobe failed")
    info = json.loads(out or b"{}")
    if not info.get("streams"):
        raise DecodeError("no audio stream found")
    try:
        return float(info.get("format", {}).get("duration"))
    except (TypeError, ValueError):
        return 0.0  # some containers (e.g. browser webm) carry no duration; decode tells the truth


async def probe_channels(path: str) -> int:
    """Number of channels of the first audio stream (0 if unknown)."""
    try:
        code, out, _ = await _run("ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                                  "stream=channels", "-of", "json", path, timeout=60)
    except asyncio.TimeoutError:
        return 0
    try:
        return int((json.loads(out or b"{}").get("streams") or [{}])[0].get("channels") or 0) if code == 0 else 0
    except (ValueError, TypeError):
        return 0


async def decode_to_pcm(src: str, dst: str, max_sec: float | None = None) -> float:
    """Decode to a little-endian float32 mono 16 kHz file at `dst` (on disk, never in memory; video
    containers contribute only their audio stream). `max_sec` stops the decode there. Returns audio seconds."""
    try:
        code, _, err = await _run("ffmpeg", "-nostdin", "-hide_banner", "-v", "error", "-y", "-i", src,
                                  "-vn", *(["-t", str(max_sec)] if max_sec else []), "-ac", "1", "-ar", str(SAMPLE_RATE),
                                  "-f", "f32le", dst, timeout=4 * 3600)
    except asyncio.TimeoutError:
        raise DecodeError("ffmpeg timed out")
    if code != 0:
        raise DecodeError("could not decode audio: " + (err.decode(errors="replace").strip()[-300:] or "ffmpeg failed"))
    size = os.path.getsize(dst)
    if size < 4:
        raise DecodeError("audio is empty")
    return size / 4 / SAMPLE_RATE
