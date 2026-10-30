#!/usr/bin/env python3
"""Unit tests for `ttsruntime` pieces that need no child: the WAV header parser, `validate`, `TtsStream`.

    cd worker/cuda
    docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
        whisper-asr-api:local -m unittest discover -s tests -v
"""
import gc
import io
import os
import struct
import threading
import unittest
from unittest.mock import patch

import ttsruntime
from ttsruntime import TtsBadAudio, TtsBadRequest, read_wav_header

PCM = bytes(range(64))
SUB_PCM = bytes.fromhex("0100000000001000800000aa00389b71")
SUB_FLOAT = bytes.fromhex("0300000000001000800000aa00389b71")


def chunk(cid: bytes, body: bytes, size: int | None = None) -> bytes:
    """One RIFF chunk, padded to an even length like a real writer does."""
    size = len(body) if size is None else size
    return cid + struct.pack("<I", size) + body + (b"\0" if len(body) & 1 else b"")


def fmt_body(audio_format=1, channels=1, rate=24000, bits=16) -> bytes:
    return struct.pack("<HHIIHH", audio_format, channels, rate, rate * channels * bits // 8,
                       channels * bits // 8, bits)


def extensible(sub=SUB_PCM, rate=24000) -> bytes:
    return fmt_body(0xFFFE, rate=rate) + struct.pack("<HHI", 22, 16, 4) + sub


def wav(*chunks: bytes, pcm=PCM) -> io.BytesIO:
    # RIFF and data sizes are the bogus 0xFFFFFFFF a streamed llama-server answer carries.
    body = b"RIFF" + struct.pack("<I", 0xFFFFFFFF) + b"WAVE" + b"".join(chunks)
    return io.BytesIO(body + b"data" + struct.pack("<I", 0xFFFFFFFF) + pcm)


class ReadWavHeaderTest(unittest.TestCase):
    def assert_pcm_follows(self, stream):
        read_wav_header(stream)
        self.assertEqual(stream.read(), PCM)            # the header was consumed exactly, padding included

    def test_a_plain_pcm_header_with_a_list_chunk(self):
        self.assert_pcm_follows(wav(chunk(b"fmt ", fmt_body()), chunk(b"LIST", b"INFOISFT\x04\0\0\0x\0\0\0")))

    def test_an_odd_size_chunk_before_data_is_padded(self):
        self.assert_pcm_follows(wav(chunk(b"junk", b"abc"), chunk(b"fmt ", fmt_body())))

    def test_extensible_with_the_pcm_subformat_is_accepted(self):
        self.assert_pcm_follows(wav(chunk(b"fmt ", extensible())))

    def test_extensible_with_another_subformat_is_refused(self):
        with self.assertRaisesRegex(TtsBadAudio, "not PCM"):
            read_wav_header(wav(chunk(b"fmt ", extensible(SUB_FLOAT))))

    def test_extensible_without_the_extension_is_refused(self):
        with self.assertRaisesRegex(TtsBadAudio, "not PCM"):
            read_wav_header(wav(chunk(b"fmt ", fmt_body(0xFFFE) + b"\0\0")))

    def test_float_format_is_refused(self):
        with self.assertRaisesRegex(TtsBadAudio, "not PCM"):
            read_wav_header(wav(chunk(b"fmt ", fmt_body(3, bits=16))))

    def test_wrong_rate_is_refused_with_the_numbers(self):
        with self.assertRaisesRegex(TtsBadAudio, "16000 Hz"):
            read_wav_header(wav(chunk(b"fmt ", fmt_body(rate=16000))))

    def test_an_oversized_chunk_is_refused_before_it_is_read(self):
        stream = wav(chunk(b"LIST", b"", size=ttsruntime.HEADER_MAX_BYTES + 1))
        with self.assertRaisesRegex(TtsBadAudio, "too large"):
            read_wav_header(stream)
        self.assertLess(stream.tell(), 64)               # it did not try to buffer the claimed size

    def test_missing_fmt_is_refused(self):
        with self.assertRaisesRegex(TtsBadAudio, "no format chunk"):
            read_wav_header(wav(chunk(b"LIST", b"INFO")))

    def test_a_short_fmt_is_refused(self):
        with self.assertRaisesRegex(TtsBadAudio, "malformed"):
            read_wav_header(wav(chunk(b"fmt ", fmt_body()[:14])))

    def test_truncated_streams_are_refused(self):
        full = wav(chunk(b"fmt ", fmt_body())).getvalue()
        for cut in (0, 6, 11, 16, 24, 30):            # inside RIFF, inside a chunk id, inside the fmt body
            with self.assertRaises(TtsBadAudio, msg=cut):
                read_wav_header(io.BytesIO(full[:cut]))

    def test_not_a_riff_stream(self):
        with self.assertRaisesRegex(TtsBadAudio, "WAV stream"):
            read_wav_header(io.BytesIO(b'{"error": "nope"}'))


class ValidateTest(unittest.TestCase):
    def test_a_lone_surrogate_is_422_and_never_echoed(self):
        with self.assertRaises(TtsBadRequest) as ctx:
            ttsruntime.validate("hello \ud83d world", "female", "en", 1)
        self.assertEqual((ctx.exception.code, ctx.exception.status), ("invalid_text", 422))
        self.assertNotIn("hello", ctx.exception.message)

    def test_a_paired_emoji_is_fine(self):
        self.assertEqual(ttsruntime.validate("hi \U0001F600", "female", "en", 1)[0], "hi \U0001F600")


class _Conn:
    sock = None

    def close(self):
        pass


class TtsStreamTest(unittest.TestCase):
    def test_a_dropped_stream_still_releases_the_slot(self):
        released = []
        stream = ttsruntime.TtsStream(_Conn(), io.BytesIO(b""), on_close=lambda: released.append(1))
        del stream
        gc.collect()
        self.assertEqual(released, [1])

    def test_close_then_collect_releases_once(self):
        released = []
        stream = ttsruntime.TtsStream(_Conn(), io.BytesIO(b"abcd"), on_close=lambda: released.append(1),
                                      evicted_text=True)
        self.assertTrue(stream.evicted_text)
        self.assertEqual(list(stream), [b"abcd"])
        stream.close()
        del stream
        gc.collect()
        self.assertEqual(released, [1])


class RuntimeConfigTest(unittest.TestCase):
    def test_ready_timeout_defaults_to_60_s_and_is_configurable(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("TTS_READY_TIMEOUT_S", None)
            self.assertEqual(ttsruntime.TtsRuntime(threading.Lock()).ready_timeout_s, 60.0)
        with patch.dict(os.environ, {"TTS_READY_TIMEOUT_S": "15"}):
            self.assertEqual(ttsruntime.TtsRuntime(threading.Lock()).ready_timeout_s, 15.0)

    def test_every_supervisor_shares_the_runtime_failure_history(self):
        rt = ttsruntime.TtsRuntime(threading.Lock(), binary="/nonexistent/llama-server")
        a = rt._make_server(ttsruntime.ttsmodels.DEFAULT_ID)
        b = rt._make_server(ttsruntime.ttsmodels.DEFAULT_ID)
        self.assertIs(a._history, rt._history)
        self.assertIs(b._history, rt._history)
        self.assertEqual(a.ready_timeout_s, rt.ready_timeout_s)


if __name__ == "__main__":
    unittest.main()
