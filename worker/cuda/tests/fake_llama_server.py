#!/usr/bin/env python3
"""A stand-in for llama.cpp's `llama-server` (stdlib only): `/health` and `/tts`, nothing else.

Takes the real flags (`-m`, `-mm`, `--host`, `--port`, ...) and ignores the ones it does not need. Behaviour
is chosen through the environment so a test can drive every path of `llamaserver.LlamaServer`:

  FAKE_LLAMA_LOADING_S   seconds of `503` on /health before `200` (default 0.2)
  FAKE_LLAMA_MODE        ``                 normal
                         `exit_on_start`    print a few lines, exit 3 before ready
                         `never_ready`      /health answers 503 for ever
                         `crash_after_tts`  exit 9 right after the first /tts
                         `ignore_term`      ignore SIGTERM (stop must SIGKILL)
                         `grandchild`       spawn a sleeping grandchild in the same group, pid in
                                            $FAKE_LLAMA_PIDFILE
  FAKE_LLAMA_RATE        the sample rate written in the WAV header (default 24000)
  FAKE_LLAMA_LOG         a file that receives one line per /tts request (voice, lang, seed, chars, stream),
                         so a test can assert what the worker sent without the text ever being printed
  FAKE_LLAMA_ECHO        `1`: print the received `input` to stdout after ready — the worker must drop it

`/tts` returns a deterministic 24 kHz mono s16 WAV derived from (input, voice, lang, seed): its RIFF and data
sizes are the bogus `0xFFFFFFFF` a streamed llama-server response carries, and a `LIST` chunk sits before
`data` so the worker's parser has to walk chunks. An unknown voice silently falls back to `female`, like the
real one.
"""
import hashlib
import json
import os
import signal
import struct
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STARTED = time.monotonic()
MODE = os.environ.get("FAKE_LLAMA_MODE", "")
LOADING_S = float(os.environ.get("FAKE_LLAMA_LOADING_S", "0.2"))
RATE = int(os.environ.get("FAKE_LLAMA_RATE", "24000"))


def arg(flag, default=None):
    argv = sys.argv[1:]
    return argv[argv.index(flag) + 1] if flag in argv else default


def pcm_for(text: str, voice: str, lang: str, seed: int) -> bytes:
    """Deterministic samples: 400 bytes (200 samples) per input character, from a sha256 stream."""
    if voice not in ("male", "female"):
        voice = "female"
    key = f"{voice}|{lang}|{seed}|{text}".encode("utf-8")
    out = bytearray()
    counter = 0
    want = 400 * max(1, len(text))
    while len(out) < want:
        out.extend(hashlib.sha256(key + counter.to_bytes(4, "little")).digest())
        counter += 1
    return bytes(out[:want])


def wav_header(rate: int) -> bytes:
    fmt = struct.pack("<HHIIHH", 1, 1, rate, rate * 2, 2, 16)
    info = b"INFOISFT" + struct.pack("<I", 6) + b"fake\x00\x00"
    return (b"RIFF" + struct.pack("<I", 0xFFFFFFFF) + b"WAVE"
            + b"fmt " + struct.pack("<I", len(fmt)) + fmt
            + b"LIST" + struct.pack("<I", len(info)) + info
            + b"data" + struct.pack("<I", 0xFFFFFFFF))


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):          # no access log: the worker's drain would only drop it
        pass

    def _json(self, code, payload):
        body = json.dumps(payload).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/health":
            return self._json(404, {"error": "not found"})
        if MODE == "never_ready" or time.monotonic() - STARTED < LOADING_S:
            return self._json(503, {"error": {"message": "Loading model"}})
        return self._json(200, {"status": "ok"})

    def do_POST(self):
        if self.path != "/tts":
            return self._json(404, {"error": "not found"})
        length = int(self.headers.get("Content-Length") or 0)
        req = json.loads(self.rfile.read(length) or b"{}")
        text = req.get("input", "")
        voice, lang, seed = req.get("voice"), req.get("lang"), int(req.get("seed", 0))
        stream = bool(req.get("stream"))
        log_path = os.environ.get("FAKE_LLAMA_LOG")
        if log_path:
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"voice": voice, "lang": lang, "seed": seed, "chars": len(text),
                                     "stream": stream, "format": req.get("response_format")}) + "\n")
        if os.environ.get("FAKE_LLAMA_ECHO") == "1":
            print(f"tts input: {text}", flush=True)
        data = wav_header(RATE) + pcm_for(text, voice, lang, seed)
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        if stream:
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            for i in range(0, len(data), 1001):            # odd sizes: the worker must keep samples whole
                piece = data[i:i + 1001]
                self.wfile.write(f"{len(piece):x}\r\n".encode() + piece + b"\r\n")
                self.wfile.flush()
            self.wfile.write(b"0\r\n\r\n")
        else:
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
        self.wfile.flush()
        if MODE == "crash_after_tts":
            os._exit(9)


def main():
    host, port = arg("--host", "127.0.0.1"), int(arg("--port", "10480"))
    for i in range(80):
        print(f"load_tensors: fake line {i} model={os.path.basename(arg('-m', '?'))}", flush=True)
    if MODE == "exit_on_start":
        print("error: fake failure to load the model", flush=True)
        sys.exit(3)
    if MODE == "ignore_term":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if MODE == "grandchild":
        child = subprocess.Popen(["sleep", "600"])
        with open(os.environ["FAKE_LLAMA_PIDFILE"], "w") as fh:
            fh.write(str(child.pid))
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    print("main: server is listening", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
