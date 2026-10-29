"""P10 S1 (MW1): Wyoming framing — our capped reader/writer, checked against the `wyoming` library (test-only)."""
import asyncio
import io
import json
import socket

import pytest
from wyoming.asr import Transcribe
from wyoming.audio import AudioChunk, AudioStart, AudioStop
from wyoming.event import async_read_event as lib_async_read_event
from wyoming.event import async_write_event as lib_async_write_event
from wyoming.event import read_event as lib_read_event
from wyoming.event import write_event as lib_write_event
from wyoming.info import Info

from whisper_app import wyoming as wy


def reader_with(*chunks: bytes, eof: bool = True, limit: int = wy.MAX_HEADER_BYTES + 1) -> asyncio.StreamReader:
    r = asyncio.StreamReader(limit=limit)
    for c in chunks:
        r.feed_data(c)
    if eof:
        r.feed_eof()
    return r


def line(header: dict) -> bytes:
    return json.dumps(header).encode() + b"\n"


# ---------------------------------------------------------------- reading
async def test_data_in_header():
    ev = await wy.read_event(reader_with(line({"type": "transcribe", "data": {"language": "en"}})))
    assert ev == wy.Event("transcribe", {"language": "en"}, b"")


async def test_data_block_merged_over_header():
    block = json.dumps({"language": "ar", "name": "x"}).encode()
    ev = await wy.read_event(reader_with(
        line({"type": "transcribe", "version": "1.10.2", "data": {"language": "en", "keep": 1},
              "data_length": len(block)}) + block))
    assert ev.data == {"language": "ar", "keep": 1, "name": "x"}      # the block wins on a clash


async def test_payload():
    pcm = bytes(range(256)) * 8
    block = json.dumps({"rate": 16000, "width": 2, "channels": 1}).encode()
    ev = await wy.read_event(reader_with(
        line({"type": "audio-chunk", "data_length": len(block), "payload_length": len(pcm)}) + block + pcm))
    assert ev.type == "audio-chunk" and ev.payload == pcm and ev.data["rate"] == 16000


async def test_several_events_in_one_feed():
    raw = (line({"type": "describe"}) + line({"type": "ping", "data": {"text": "hi"}})
           + wy.encode_event("audio-stop", {"timestamp": 5}))
    r = reader_with(raw)
    got = [await wy.read_event(r) for _ in range(4)]
    assert [e.type for e in got[:3]] == ["describe", "ping", "audio-stop"]
    assert got[1].data == {"text": "hi"} and got[2].data == {"timestamp": 5}
    assert got[3] is None


async def test_one_event_fed_byte_by_byte():
    raw = wy.encode_event("audio-chunk", {"rate": 16000, "width": 2, "channels": 1}, b"\x01\x02" * 10)
    r = asyncio.StreamReader(limit=wy.MAX_HEADER_BYTES + 1)
    task = asyncio.ensure_future(wy.read_event(r))
    for b in raw:
        r.feed_data(bytes([b]))
        await asyncio.sleep(0)
    ev = await asyncio.wait_for(task, 1)
    assert ev.payload == b"\x01\x02" * 10 and ev.data["channels"] == 1


async def test_eof_is_none():
    assert await wy.read_event(reader_with()) is None
    assert await wy.read_event(reader_with(b'{"type": "desc')) is None             # EOF mid-header
    assert await wy.read_event(reader_with(line({"type": "x", "payload_length": 10}) + b"abc")) is None


async def test_unknown_type_is_parsed():
    ev = await wy.read_event(reader_with(line({"type": "select-program", "data": {"name": "x"}})))
    assert ev.type == "select-program" and ev.data == {"name": "x"}


@pytest.mark.parametrize("raw", [
    b"not json\n", b"[1, 2]\n", b'"text"\n', b'{"data": {}}\n', b'{"type": 5}\n', b'{"type": ""}\n',
    b'{"type": "x", "data": [1]}\n', b"\xff\xfe\n",
])
async def test_malformed_header_is_bad_event(raw):
    with pytest.raises(wy.FrameError) as e:
        await wy.read_event(reader_with(raw))
    assert e.value.code == "bad_event"


async def test_deeply_nested_header_is_bad_event_not_recursion_error():
    with pytest.raises(wy.FrameError) as e:
        await wy.read_event(reader_with(b"[" * 60_000 + b"\n"))
    assert e.value.code == "bad_event"


async def test_malformed_data_block_is_bad_event():
    for block in (b"[1]", b"{nope"):
        with pytest.raises(wy.FrameError) as e:
            await wy.read_event(reader_with(line({"type": "x", "data_length": len(block)}) + block))
        assert e.value.code == "bad_event"


async def test_header_cap():
    # exactly at the cap: fine
    pad = "a" * (wy.MAX_HEADER_BYTES - len(line({"type": "x", "p": ""})) + 1)
    ok = line({"type": "x", "p": pad})
    assert len(ok) - 1 == wy.MAX_HEADER_BYTES
    assert (await wy.read_event(reader_with(ok))).type == "x"
    # one byte over, newline present
    over = line({"type": "x", "p": pad + "a"})
    with pytest.raises(wy.FrameError) as e:
        await wy.read_event(reader_with(over))
    assert e.value.code == "header_too_large"
    # far over and no newline, no EOF: refused as soon as the buffer passes the limit (no waiting for the rest)
    with pytest.raises(wy.FrameError) as e:
        await asyncio.wait_for(wy.read_event(reader_with(b"{" + b"a" * (wy.MAX_HEADER_BYTES + 10), eof=False)), 1)
    assert e.value.code == "header_too_large"
    # a reader with the default limit (64 KiB) refuses it too
    with pytest.raises(wy.FrameError) as e:
        await wy.read_event(reader_with(over, limit=2 ** 16))
    assert e.value.code == "header_too_large"


@pytest.mark.parametrize("key,cap,code", [
    ("data_length", wy.MAX_DATA_BYTES, "data_too_large"),
    ("payload_length", wy.MAX_PAYLOAD_BYTES, "payload_too_large"),
])
async def test_length_caps_refused_before_reading(key, cap, code):
    for n in (cap + 1, 10 ** 12):
        # no body fed and no EOF: an over-cap length is refused at once, never awaited or allocated
        r = reader_with(line({"type": "audio-chunk", key: n}), eof=False)
        with pytest.raises(wy.FrameError) as e:
            await asyncio.wait_for(wy.read_event(r), 1)
        assert e.value.code == code


async def test_lengths_at_the_cap_are_read():
    pcm = b"\x00" * wy.MAX_PAYLOAD_BYTES
    ev = await wy.read_event(reader_with(line({"type": "audio-chunk", "payload_length": len(pcm)}) + pcm))
    assert len(ev.payload) == wy.MAX_PAYLOAD_BYTES


@pytest.mark.parametrize("value", [True, False, -1, 1.5, "10", [1]])
async def test_bad_length_types_are_errors(value):
    for key in ("data_length", "payload_length"):
        with pytest.raises(wy.FrameError) as e:
            await wy.read_event(reader_with(line({"type": "x", key: value}), eof=False))
        assert e.value.code == "bad_event"


async def test_null_lengths_mean_zero():
    ev = await wy.read_event(reader_with(line({"type": "x", "data_length": None, "payload_length": None})))
    assert ev == wy.Event("x", {}, b"")


# ---------------------------------------------------------------- writing + the library as the reference
def test_encode_matches_library_shape():
    raw = wy.encode_event("transcript", {"text": "hello", "language": "en"})
    head, rest = raw.split(b"\n", 1)
    header = json.loads(head)
    assert header == {"type": "transcript", "version": wy.PROTOCOL_VERSION, "data_length": len(rest)}
    assert json.loads(rest) == {"text": "hello", "language": "en"}
    assert json.loads(wy.encode_event("describe").rstrip(b"\n")) == {"type": "describe",
                                                                     "version": wy.PROTOCOL_VERSION}


LIB_EVENTS = [
    Transcribe(language="en").event(),
    AudioStart(rate=16000, width=2, channels=1, timestamp=0).event(),
    AudioChunk(rate=16000, width=2, channels=1, audio=b"\x10\x00" * 1024, timestamp=0).event(),
    AudioStop(timestamp=64).event(),
]


@pytest.mark.parametrize("lib_ev", LIB_EVENTS, ids=lambda e: e.type)
def test_ours_to_library(lib_ev):
    raw = wy.encode_event(lib_ev.type, lib_ev.data, lib_ev.payload or b"")
    got = lib_read_event(io.BytesIO(raw))
    assert got.type == lib_ev.type and got.data == lib_ev.data and (got.payload or b"") == (lib_ev.payload or b"")


@pytest.mark.parametrize("lib_ev", LIB_EVENTS, ids=lambda e: e.type)
async def test_library_to_ours(lib_ev):
    buf = io.BytesIO()
    lib_write_event(lib_ev, buf)
    ev = await wy.read_event(reader_with(buf.getvalue()))
    assert ev == wy.Event(lib_ev.type, lib_ev.data, lib_ev.payload or b"")


async def test_round_trip_over_a_socket_pair():
    a, b = socket.socketpair()
    ra, wa = await asyncio.open_connection(sock=a)
    rb, wb = await asyncio.open_connection(sock=b, limit=wy.MAX_HEADER_BYTES + 1)
    try:
        for lib_ev in LIB_EVENTS:                                    # library writes -> we read
            await lib_async_write_event(lib_ev, wa)
            ev = await wy.read_event(rb)
            assert ev == wy.Event(lib_ev.type, lib_ev.data, lib_ev.payload or b"")
        for lib_ev in LIB_EVENTS:                                    # we write -> library reads
            await wy.write_event(wb, lib_ev.type, lib_ev.data, lib_ev.payload or b"")
            got = await lib_async_read_event(ra)
            assert got.type == lib_ev.type and got.data == lib_ev.data
            assert (got.payload or b"") == (lib_ev.payload or b"")
    finally:
        wa.close()
        wb.close()


# ---------------------------------------------------------------- builders
@pytest.mark.parametrize("language,expected", [("en", ["en"]), ("ar", ["ar"]), ("auto", ["ar", "en"])])
def test_info_parsed_by_library(language, expected):
    data = wy.info_data(program_name="Assist EN", model_name="large-v3-turbo",
                        model_description="Whisper Large-v3 Turbo", languages=wy.info_languages(language),
                        version="0.1.0")
    raw = wy.encode_event("info", data)
    info = Info.from_event(lib_read_event(io.BytesIO(raw)))
    asr = info.asr[0]
    assert asr.installed is True and asr.name == "Assist EN" and asr.version == "0.1.0"
    assert asr.models[0].languages == expected and asr.models[0].installed is True
    assert asr.models[0].name == "large-v3-turbo" and asr.models[0].version is None
    assert asr.supports_transcript_streaming is False and asr.requires_external_vad is True
    assert info.tts == [] and info.wake == [] and info.mic == [] and info.snd == []
    assert set(data) == {"asr", "tts", "handle", "intent", "wake", "mic", "snd"}


def test_transcript_error_pong_builders():
    assert wy.transcript_data("hi", "en") == {"text": "hi", "language": "en"}
    assert wy.transcript_data("", None) == {"text": ""}
    assert wy.error_data("busy") == {"text": wy.ERROR_TEXT["busy"], "code": "busy"}
    assert wy.error_data("worker said: secret stuff")["code"] == "error"
    assert wy.error_data("worker said: secret stuff")["text"] == wy.ERROR_TEXT["error"]
    assert wy.pong_data() == {} and wy.pong_data("x") == {"text": "x"}
    for code in ("header_too_large", "data_too_large", "payload_too_large", "bad_event"):
        assert wy.error_data(code)["code"] == code
