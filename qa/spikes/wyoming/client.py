#!/usr/bin/env python3
"""P10 S0a (L3): reference `wyoming` client — describe → info, then transcribe one WAV.

Stage: `docs/plans/LAPTOP-GUIDE.md` §L3. Uses the real library (`wyoming.client.AsyncTcpClient`,
`wyoming==1.10.2`) so the spike proves HA's side of the wire, not our own reader.

The output is one JSON object and **never the transcript text**: `chars` is its length, `secs` is
the round trip from `audio-stop` to `transcript`. That is enough to prove a transcript came back
without moving meeting content into a log, a results block or a commit.

    python client.py --host 127.0.0.1 --port 10310 --language en --wav /clips/clip-02.wav

Exit: 0 got `info` + `transcript` **and** `languages == [--language]` and a non-empty transcript,
2 the clip is unusable, 3 no `info` in time, 4 an `error` event, 5 a timeout, 6 the answer was
there but did not prove the stage (wrong languages, or 0 characters), 64 usage.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
import wave

from wyoming.audio import AudioChunk, AudioStart, AudioStop
from wyoming.asr import Transcribe, Transcript
from wyoming.client import AsyncTcpClient
from wyoming.info import Describe, Info

SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2
CHANNELS = 1
CHUNK_BYTES = 4096


def read_pcm(path: str) -> bytes:
    with wave.open(path, "rb") as handle:
        if (handle.getframerate(), handle.getsampwidth(), handle.getnchannels()) != (SAMPLE_RATE, SAMPLE_WIDTH, CHANNELS):
            raise ValueError("not 16 kHz / 16-bit / mono")
        return handle.readframes(handle.getnframes())


def languages_of(info: Info) -> list[str]:
    found = {language for program in (info.asr or []) for model in (program.models or []) for language in (model.languages or [])}
    return sorted(found)


async def run(host: str, port: int, language: str, pcm: bytes, timeout: float) -> int:
    started = time.monotonic()
    async with AsyncTcpClient.from_uri(f"tcp://{host}:{port}", connect_timeout=timeout) as client:
        await client.write_event(Describe().event())
        try:
            first = await asyncio.wait_for(client.read_event(), timeout)
        except asyncio.TimeoutError:
            print(json.dumps({"port": port, "error": "info_timeout"}))
            return 3
        if first is None or first.type != "info":
            print(json.dumps({"port": port, "error": f"unexpected_{first.type if first else 'eof'}"}))
            return 3
        languages = languages_of(Info.from_event(first))

        await client.write_event(Transcribe(language=language).event())
        await client.write_event(AudioStart(rate=SAMPLE_RATE, width=SAMPLE_WIDTH, channels=CHANNELS).event())
        for offset in range(0, len(pcm), CHUNK_BYTES):
            await client.write_event(
                AudioChunk(
                    rate=SAMPLE_RATE,
                    width=SAMPLE_WIDTH,
                    channels=CHANNELS,
                    audio=pcm[offset : offset + CHUNK_BYTES],
                ).event()
            )
        await client.write_event(AudioStop().event())
        sent = time.monotonic()

        while True:
            try:
                event = await asyncio.wait_for(client.read_event(), timeout)
            except asyncio.TimeoutError:
                print(json.dumps({"port": port, "languages": languages, "error": "transcript_timeout"}))
                return 5
            if event is None:
                print(json.dumps({"port": port, "languages": languages, "error": "eof"}))
                return 4
            if event.type == "transcript":
                text = Transcript.from_event(event).text or ""
                result = {
                    "port": port,
                    "languages": languages,
                    "chars": len(text),
                    "secs": round(time.monotonic() - sent, 3),
                    "total_secs": round(time.monotonic() - started, 3),
                }
                print(json.dumps(result))
                # Exit 0 must mean "the stage's claim held", not "a socket answered".
                if languages != sorted({language}) or not result["chars"]:
                    return 6
                return 0
            if event.type == "error":
                code = (event.data or {}).get("code") or "error"
                print(json.dumps({"port": port, "languages": languages, "error": str(code)}))
                return 4
            # transcript-start/-chunk/-stop are not read by HA's STT; keep waiting for `transcript`.


def main() -> int:
    parser = argparse.ArgumentParser(description="P10 S0a Wyoming reference client")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--language", default="en")
    parser.add_argument("--wav", required=True)
    parser.add_argument("--timeout", type=float, default=30.0)
    args = parser.parse_args()

    try:
        pcm = read_pcm(args.wav)
    except (OSError, EOFError, ValueError, wave.Error) as exc:
        print(json.dumps({"port": args.port, "error": "bad_clip", "detail": type(exc).__name__}))
        return 2
    if not pcm:
        print(json.dumps({"port": args.port, "error": "bad_clip", "detail": "empty"}))
        return 2
    return asyncio.run(run(args.host, args.port, args.language, pcm, args.timeout))


if __name__ == "__main__":
    sys.exit(main())
