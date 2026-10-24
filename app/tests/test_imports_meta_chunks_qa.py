"""The chunked metadata reader in `FetchManager._run_proc` (P3.8 S4).

yt-dlp's `--dump-single-json` prints the whole metadata as ONE line, far past `readline()`'s 64 KiB limit, so
the metadata stream is read in 64 KiB chunks. A UTF-8 character can straddle a chunk boundary: decoding each
chunk on its own with `errors="replace"` turns its halves into U+FFFD (a corrupted title), so the reader uses
an incremental decoder. These tests drive `_run_proc` directly with a real child process (no network, no
yt-dlp), so they guard the byte/character boundary independently of the fake-yt-dlp harness.

Found by QA: a € or an Arabic title split by the first read came back as `xxxxx��`.
"""
import asyncio
import json
import sys

import pytest

from whisper_app import imports

CHUNK = 64 * 1024
PREFIX = '{"title": "'


def _manager() -> imports.FetchManager:
    """`_run_proc` only needs `_sigkill` (a staticmethod); it never touches the store or the dirs."""
    return imports.FetchManager.__new__(imports.FetchManager)


async def _write_euro_json(offset: int) -> tuple[int, str, str]:
    """`{"title": "xxx…€"}` with the 3-byte € starting at byte `offset` (built in the child: argv stays small)."""
    pad = offset - len(PREFIX)
    assert pad >= 0
    script = ("import sys; sys.stdout.buffer.write(('{\"title\": \"' + 'x' * "
              f"{pad} + chr(0x20AC) + '\"}}').encode('utf-8'))")
    return await _manager()._run_proc([sys.executable, "-c", script], timeout=60)


async def _write_big(size: int) -> tuple[int, str, str]:
    """A plain ASCII payload of `size` bytes, produced in the child (a 500 KB argv is rejected by the kernel)."""
    script = f"import sys; sys.stdout.buffer.write(b'A' * {size})"
    return await _manager()._run_proc([sys.executable, "-c", script], timeout=60)


async def test_metadata_split_across_chunks_is_reassembled_exactly():
    """Control: an all-ASCII 500 KB payload survives the chunk loop byte for byte."""
    code, out, err = await _write_big(500000)
    assert code == 0, err
    assert out == "A" * 500000


@pytest.mark.parametrize("start", [CHUNK - 1, CHUNK - 2, CHUNK])   # 3-byte char cut after 1, 2 or 3 bytes
async def test_multibyte_character_on_a_chunk_boundary_is_not_corrupted(start):
    """A 3-byte character whose bytes straddle `read(64*1024)` must survive decoding.

    Expected: the decoded payload still contains the character (a chunk reader has to buffer incomplete UTF-8).
    """
    code, out, err = await _write_euro_json(start)
    assert code == 0, err
    body = json.loads(out)
    assert "\ufffd" not in body["title"], f"a character starting at byte {start} was replaced with U+FFFD"
    assert body["title"].endswith("\u20ac")


async def test_an_arabic_title_on_a_chunk_boundary_survives():
    """Same defect with a realistic payload: an Arabic title cut by the first chunk boundary."""
    title = "\u0627\u0644\u0645\u062d\u0627\u062f\u062b\u0629 \u0627\u0644\u0635\u0648\u062a\u064a\u0629"
    script = ("import sys; sys.stdout.buffer.write(('{\"title\": \"' + "
              f"{title!r} + 'y' * {CHUNK - 1} + '\"}}').encode('utf-8'))")
    code, out, err = await _manager()._run_proc([sys.executable, "-c", script], timeout=60)
    assert code == 0, err
    body = json.loads(out)
    assert body["title"].startswith(title), "the Arabic title lost characters at the chunk boundary"


@pytest.mark.parametrize("size", [0, 1, CHUNK - 1, CHUNK, CHUNK + 1])
async def test_sizes_around_the_chunk_boundary(size):
    code, out, _ = await _write_big(size)
    assert code == 0 and out == "A" * size


async def test_cap_is_checked_and_fails_fast(monkeypatch):
    """A payload past the cap is refused with 502/network instead of being buffered."""
    monkeypatch.setattr(imports, "MAX_METADATA_BYTES", 10_000)
    with pytest.raises(imports.LinkError) as e:
        await asyncio.wait_for(_write_big(500000), timeout=20)
    assert e.value.status == 502 and e.value.code == "network"
    assert "too large to read" in str(e.value)
