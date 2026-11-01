"""Stage MT: Wyoming TTS listeners — the real `wyoming` AsyncTcpClient + Synthesize against TtsListenerServer with
fake engines (no companion, no worker). Listeners bind 127.0.0.1:0."""
import asyncio
import json
import logging

import pytest
from wyoming.audio import AudioChunk, AudioStart
from wyoming.client import AsyncTcpClient
from wyoming.event import Event as LibEvent
from wyoming.info import Describe
from wyoming.ping import Ping
from wyoming.tts import Synthesize, SynthesizeChunk, SynthesizeStart, SynthesizeStop, SynthesizeVoice

from test_wyoming_server import FakeEngine, describe, one_request, quiet_disconnect, tone, wait_until
from tts_fakes import SENTINEL, FakeTts, fake_lfm3, fake_supertonic
from whisper_app.wyoming_server import ConnBudget, ListenerConfig, ListenerServer
from whisper_app.wyoming_tts import TtsListenerServer

ALL_VOICES = [("paradee", "af_heart"), ("paradee", "am_puck"), ("paradee", "bm_fable"),
              ("paradee", "bf_isabella"), ("lfm3", "en_female"), ("lfm3", "en_male"), ("supertonic", "ar_female")]


@pytest.fixture
async def speak():
    started = []

    async def make(engine=None, *, cfg=None, **kw) -> TtsListenerServer:
        engine = engine or FakeTts()
        base = {"id": "l-speak", "name": "Speak EN", "port": 0, "type": "tts", "engine": engine.engine,
                "language": {"paradee": "en", "supertonic": "ar"}.get(engine.engine, "en"),
                "voice": {"paradee": "af_heart", "supertonic": "ar_female"}.get(engine.engine, "en_female")}
        srv = TtsListenerServer(ListenerConfig(**{**base, **(cfg or {})}), engine, host="127.0.0.1", **kw)
        await srv.start()
        assert srv.state == "listening"
        started.append(srv)
        return srv

    yield make
    for srv in started:
        await srv.stop()


async def synth(port: int, text: str, voice: str | None = None, *, before=()) -> list[LibEvent]:
    """Send `synthesize` (after `before` events) and read until audio-stop or error."""
    c = AsyncTcpClient("127.0.0.1", port)
    await c.connect()
    try:
        for ev in before:
            await c.write_event(ev)
        v = SynthesizeVoice(name=voice) if voice else None
        await c.write_event(Synthesize(text=text, voice=v).event())
        out = []
        while True:
            ev = await asyncio.wait_for(c.read_event(), 10)
            assert ev is not None
            out.append(ev)
            if ev.type in ("audio-stop", "error"):
                return out
    finally:
        await quiet_disconnect(c)


def audio(events) -> bytes:
    return b"".join(AudioChunk.from_event(e).audio for e in events if e.type == "audio-chunk")


# ---------------------------------------------------------------- voices
@pytest.mark.parametrize("engine,voice", ALL_VOICES)
async def test_each_voice_name_selects_it(speak, engine, voice):
    eng = {"paradee": FakeTts, "supertonic": fake_supertonic}.get(engine, fake_lfm3)()
    srv = await speak(eng)
    evs = await synth(srv.port, "Hello there.", voice)
    assert evs[-1].type == "audio-stop" and eng.calls == [("Hello there.", voice)]
    e = srv.recent.list()[0]
    assert e["voice"] == voice and e["voice_source"] == "ha" and "requested_voice" not in e


async def test_no_voice_uses_the_listener_default(speak):
    eng = FakeTts()
    srv = await speak(eng, cfg={"voice": "bm_fable"})
    await synth(srv.port, "Hello.")
    assert eng.calls[0][1] == "bm_fable" and srv.recent.list()[0]["voice_source"] == "default"


async def test_unknown_voice_falls_back_with_a_note(speak):
    eng = FakeTts()
    srv = await speak(eng)
    long_name = "en_US-lessac-medium-" + "x" * 60
    evs = await synth(srv.port, "Hello.", long_name)
    assert evs[-1].type == "audio-stop" and eng.calls[0][1] == "af_heart"
    e = srv.recent.list()[0]
    assert e["voice_source"] == "unknown" and e["requested_voice"] == long_name[:40]


async def test_ha_voice_that_differs_from_the_default_is_flagged(speak):
    srv = await speak(FakeTts())
    await synth(srv.port, "Hello.", "am_puck")
    e = srv.recent.list()[0]
    assert e["voice"] == "am_puck" and e["voice_source"] == "ha"


# ---------------------------------------------------------------- audio shape
async def test_audio_is_24k_s16_mono_in_chunks_of_at_most_4096(speak):
    eng = FakeTts(per_part=20_000, chunk=3_000)
    srv = await speak(eng)
    evs = await synth(srv.port, "The kitchen light is on.")
    types = [e.type for e in evs]
    assert types[0] == "audio-start" and types[-1] == "audio-stop" and set(types[1:-1]) == {"audio-chunk"}
    st = AudioStart.from_event(evs[0])
    assert (st.rate, st.width, st.channels) == (24000, 2, 1)
    for e in evs[1:-1]:
        ch = AudioChunk.from_event(e)
        assert len(ch.audio) <= 4096 and (ch.rate, ch.width, ch.channels) == (24000, 2, 1)
    assert len(audio(evs)) == 20_000
    entry = srv.recent.list()[0]
    assert entry["audio_sec"] == round(20_000 / 48000, 3) and entry["outcome"] == "ok" and entry["parts"] == 1
    assert isinstance(entry["gen_ms"], int) and isinstance(entry["first_audio_ms"], int)


async def test_long_text_is_spoken_in_parts(speak):
    eng = FakeTts(max_part_chars=40, per_part=1000)
    srv = await speak(eng)
    text = " ".join(f"Sentence number {i} is here." for i in range(12))
    evs = await synth(srv.port, text)
    assert evs[-1].type == "audio-stop"
    entry = srv.recent.list()[0]
    assert entry["parts"] == len(eng.calls) > 1 and entry["chars"] == len(text)
    assert len(audio(evs)) == 1000 * len(eng.calls)
    assert all(len(p) <= 40 for p, _v in eng.calls)


async def test_empty_text_is_start_and_stop(speak):
    eng = FakeTts()
    srv = await speak(eng)
    evs = await synth(srv.port, "   ")
    assert [e.type for e in evs] == ["audio-start", "audio-stop"] and eng.calls == []
    assert srv.recent.list()[0]["outcome"] == "empty"


async def test_over_the_cap_is_refused_not_truncated(speak, monkeypatch):
    monkeypatch.setenv("TTS_MAX_CHARS", "50")
    eng = FakeTts()
    srv = await speak(eng)
    evs = await synth(srv.port, "x" * 51)
    assert [e.type for e in evs] == ["error"] and evs[0].data["code"] == "text_too_long" and eng.calls == []
    e = srv.recent.list()[0]
    assert e["outcome"] == "text_too_long" and e["chars"] == 51
    evs = await synth(srv.port, "x" * 50)
    assert evs[-1].type == "audio-stop"


# ---------------------------------------------------------------- engine errors
@pytest.mark.parametrize("code", ["model_missing", "offline", "no_vram", "timeout", "busy", "engine_unavailable"])
async def test_engine_error_before_audio_is_an_error_event(speak, code):
    srv = await speak(FakeTts(fail=code))
    evs = await synth(srv.port, "Hello.")
    assert [e.type for e in evs] == ["error"] and evs[0].data["code"] == code
    assert "transcription" not in evs[0].data["text"]
    assert srv.recent.list()[0]["outcome"] == code


async def test_engine_error_after_audio_started_stops_the_audio(speak):
    eng = FakeTts(max_part_chars=20, per_part=1000, fail="offline", fail_at=1)
    srv = await speak(eng)
    evs = await synth(srv.port, "First part here. Second part here.")
    assert evs[0].type == "audio-start" and evs[-1].type == "audio-stop" and "error" not in [e.type for e in evs]
    assert len(audio(evs)) == 1000
    e = srv.recent.list()[0]
    assert e["outcome"] == "partial" and e["error"] == "offline"


async def test_a_stalled_engine_times_out(speak):
    srv = await speak(FakeTts(delay=5), engine_timeout_sec=0.2)
    evs = await synth(srv.port, "Hello.")
    assert evs[-1].type == "error" and evs[-1].data["code"] == "timeout"


async def test_unexpected_engine_exception_is_error_by_type_only(speak, caplog):
    class Boom(FakeTts):
        async def synthesize(self, part, voice):
            raise RuntimeError(f"bad {part}")
            yield b""

    caplog.set_level(logging.DEBUG)
    srv = await speak(Boom())
    evs = await synth(srv.port, f"Say {SENTINEL}.")
    assert evs[-1].data["code"] == "error" and "RuntimeError" in caplog.text and SENTINEL not in caplog.text


# ---------------------------------------------------------------- protocol
async def test_streaming_events_are_ignored_and_synthesize_answers(speak):
    eng = FakeTts()
    srv = await speak(eng)
    before = [SynthesizeStart().event(), SynthesizeChunk(text="ignored chunk").event(), SynthesizeStop().event()]
    evs = await synth(srv.port, "Hello.", before=before)
    assert evs[0].type == "audio-start" and eng.calls == [("Hello.", "af_heart")]


async def test_ping_describe_and_two_requests_on_one_connection(speak):
    eng = FakeTts()
    srv = await speak(eng)
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        await c.write_event(Ping(text="hi").event())
        assert (await c.read_event()).type == "pong"
        await c.write_event(Describe().event())
        assert (await c.read_event()).type == "info"
        for _ in range(2):
            await c.write_event(Synthesize(text="Hello.").event())
            while (await asyncio.wait_for(c.read_event(), 5)).type != "audio-stop":
                pass
    finally:
        await quiet_disconnect(c)
    assert len(eng.calls) == 2 and len(srv.recent) == 2


async def test_bad_text_type_is_bad_event(speak):
    srv = await speak(FakeTts())
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        await c.write_event(LibEvent(type="synthesize", data={"text": 7}))
        ev = await asyncio.wait_for(c.read_event(), 5)
    finally:
        await quiet_disconnect(c)
    assert ev.type == "error" and ev.data["code"] == "bad_event"


# ---------------------------------------------------------------- the shared accept path
async def test_denied_peer_gets_zero_bytes_and_no_engine_call(speak):
    eng = FakeTts()
    srv = await speak(eng, peer_of=lambda _w: "192.168.1.99")
    r, w = await asyncio.open_connection("127.0.0.1", srv.port)
    w.write(json.dumps({"type": "synthesize", "data": {"text": "x"}}).encode() + b"\n")
    try:
        assert await asyncio.wait_for(r.read(), 5) == b""
    except ConnectionResetError:
        pass
    w.close()
    assert srv.denied == 1 and eng.calls == [] and len(srv.recent) == 0


async def test_shared_budget_counts_stt_and_tts(speak):
    budget = ConnBudget(total=1)
    stt = ListenerServer(ListenerConfig(id="l-stt", name="Assist EN", port=0), FakeEngine(), host="127.0.0.1",
                         budget=budget)
    await stt.start()
    try:
        tts = await speak(FakeTts(), budget=budget)
        c = AsyncTcpClient("127.0.0.1", stt.port)
        await c.connect()                                   # holds the only slot
        await wait_until(lambda: budget.in_use == 1)
        r, w = await asyncio.open_connection("127.0.0.1", tts.port)
        try:
            assert await asyncio.wait_for(r.read(), 5) == b""
        except ConnectionResetError:
            pass
        w.close()
        assert tts.refused_cap == 1
        await quiet_disconnect(c)
        await wait_until(lambda: budget.in_use == 0)
        assert (await synth(tts.port, "Hello."))[-1].type == "audio-stop"
    finally:
        await stt.stop()


async def test_lifetime_cap_closes_a_pinging_connection(speak):
    srv = await speak(FakeTts(), max_conn_sec=0.5, idle_sec=5)
    c = AsyncTcpClient("127.0.0.1", srv.port)
    await c.connect()
    try:
        closed = False
        for _ in range(40):
            try:
                await c.write_event(Ping().event())
                if await asyncio.wait_for(c.read_event(), 2) is None:
                    closed = True
                    break
            except (ConnectionError, OSError):
                closed = True
                break
            await asyncio.sleep(0.05)
        assert closed and srv.closed_lifetime == 1
    finally:
        await quiet_disconnect(c)


async def test_stt_server_still_answers_through_the_refactor(speak):
    """The base class split: an STT listener next to a TTS one keeps working."""
    stt = ListenerServer(ListenerConfig(id="l-stt", name="Assist EN", port=0), FakeEngine(), host="127.0.0.1")
    await stt.start()
    try:
        ev = await one_request(stt.port, tone(1.0))
        assert ev.type == "transcript"
        assert (await describe(stt.port)).asr[0].name == "Assist EN"
    finally:
        await stt.stop()


# ---------------------------------------------------------------- privacy
async def test_no_text_in_logs_ring_or_api(speak, caplog):
    caplog.set_level(logging.DEBUG)
    eng = FakeTts(max_part_chars=30)
    srv = await speak(eng)
    await synth(srv.port, f"Please say {SENTINEL}. And again {SENTINEL}!", "am_puck")
    srv2 = await speak(FakeTts(fail="offline"), cfg={"id": "l-2"})
    await synth(srv2.port, f"{SENTINEL}", "nope")
    assert SENTINEL not in caplog.text and "zebra" not in caplog.text
    ring = json.dumps(srv.recent.list() + srv2.recent.list(), ensure_ascii=False)
    assert SENTINEL not in ring and "zebra" not in ring
    assert "wyoming tts done" in caplog.text and "chars=" in caplog.text
