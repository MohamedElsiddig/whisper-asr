#!/usr/bin/env python3
"""L1c: /v1/realtime WebSocket probe (stdlib only, no dependencies).

One spoken turn -> one fake Home Assistant tool call.
  session.update (output_modalities=["text"], tool HassTurnOn)
  input_audio_buffer.append (PCM16 16 kHz chunks)
  input_audio_buffer.commit
  response.create
Records the exact server event sequence and commit->first-response /
commit->function_call_arguments.done latencies over N runs.

    ./realtime.py <wav-16k-mono> [runs]

The WAV must be 16 kHz / mono / 16-bit PCM (the server's input format).
Nothing is printed from the transcript body; only event types and the tool args.
"""
import base64, hashlib, json, os, queue, socket, struct, sys, threading, time, wave

HOST, PORT = "127.0.0.1", 10480
PATH = "/v1/realtime"


class WS:
    def __init__(self, host, port, path):
        self.s = socket.create_connection((host, port), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f"GET {path} HTTP/1.1\r\nHost: {host}:{port}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.s.sendall(req.encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            chunk = self.s.recv(1)
            if not chunk:
                raise RuntimeError("handshake closed")
            resp += chunk
        head = resp.decode("latin-1")
        if "101" not in head.split("\r\n")[0]:
            raise RuntimeError("handshake failed: " + head.split("\r\n")[0])

    def _recv_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.s.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("closed")
            buf += chunk
        return buf

    def send(self, obj):
        data = json.dumps(obj).encode()
        header = bytearray([0x81])
        n = len(data)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126); header += struct.pack(">H", n)
        else:
            header.append(0x80 | 127); header += struct.pack(">Q", n)
        mask = os.urandom(4)
        header += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.s.sendall(bytes(header) + masked)

    def recv(self):
        """-> (opcode, payload) or None on close"""
        b1, b2 = self._recv_exact(2)
        opcode = b1 & 0x0F
        masked = b2 & 0x80
        n = b2 & 0x7F
        if n == 126:
            n = struct.unpack(">H", self._recv_exact(2))[0]
        elif n == 127:
            n = struct.unpack(">Q", self._recv_exact(8))[0]
        mask = self._recv_exact(4) if masked else None
        payload = self._recv_exact(n) if n else b""
        if mask:
            payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        if opcode == 0x8:
            return None
        return opcode, payload

    def close(self):
        try:
            self.s.close()
        except Exception:
            pass


def pcm16(path):
    with wave.open(path, "rb") as w:
        assert w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2, \
            "need 16 kHz mono 16-bit PCM"
        return w.readframes(w.getnframes())


def one_run(wav_path, chunk_ms=100, verbose=False):
    pcm = pcm16(wav_path)
    ws = WS(HOST, PORT, PATH)
    events = []          # (t, type, payload)
    t0 = time.time()

    def reader():
        while True:
            try:
                got = ws.recv()
            except Exception:
                return
            if got is None:
                return
            op, payload = got
            if op == 0x1:
                try:
                    msg = json.loads(payload.decode())
                except Exception:
                    continue
                events.append((time.time() - t0, msg.get("type", "?"), msg))
            elif op == 0x9:   # ping
                pass

    th = threading.Thread(target=reader, daemon=True)
    th.start()

    ws.send({"type": "session.update", "session": {
        "instructions": "You are a home assistant. If the user asks to turn something on "
                        "or off, call HassTurnOn/HassTurnOff with the device name.",
        "output_modalities": ["text"],
        "tool_choice": "auto",
        "tools": [{
            "type": "function", "name": "HassTurnOn",
            "description": "Turn on a device in the home.",
            "parameters": {"type": "object",
                           "properties": {"device": {"type": "string",
                                                     "description": "the device, e.g. living room lights"}},
                           "required": ["device"]},
        }],
    }})

    # wait for session.updated (or any first event) before streaming audio
    deadline = time.time() + 20
    while time.time() < deadline and not any(e[1] == "session.updated" for e in events):
        time.sleep(0.02)

    step = 3200 * chunk_ms // 100      # bytes per chunk
    for i in range(0, len(pcm), step):
        ws.send({"type": "input_audio_buffer.append",
                 "audio": base64.b64encode(pcm[i:i + step]).decode()})
        time.sleep(chunk_ms / 1000.0)

    t_commit = time.time() - t0
    ws.send({"type": "input_audio_buffer.commit"})
    ws.send({"type": "response.create"})

    # collect until response.done / timeout
    deadline = time.time() + 60
    while time.time() < deadline:
        if any(e[1] == "response.done" for e in events):
            break
        time.sleep(0.02)
        if any("error" in e[1] for e in events):
            break
    ws.close()

    types = [e[1] for e in events]
    first_after_commit = next((e for e in events if e[0] >= t_commit and e[1].startswith("response.")), None)
    fcd = next((e for e in events if e[1] == "response.function_call_arguments.done"), None)
    done = next((e for e in events if e[1] == "response.done"), None)

    # extract tool call name/args
    call = {"name": None, "arguments": None}
    for _, typ, msg in events:
        if typ == "response.output_item.added":
            item = msg.get("item") or {}
            if item.get("type") == "function_call":
                call["name"] = item.get("name")
        if typ == "response.function_call_arguments.done":
            call["arguments"] = msg.get("arguments")
    # fall back to response.done output
    if done:
        for item in (done[2].get("response") or {}).get("output", []):
            if item.get("type") == "function_call":
                call["name"] = item.get("name") or call["name"]
                call["arguments"] = item.get("arguments") or call["arguments"]

    errors = [m for _, t, m in events if "error" in t]
    return dict(wav=os.path.basename(wav_path), seq=types,
                commit_to_first_response=round(first_after_commit[0] - t_commit, 3) if first_after_commit else None,
                commit_to_args_done=round(fcd[0] - t_commit, 3) if fcd else None,
                total=round(done[0], 3) if done else None,
                tool_name=call["name"], tool_args=call["arguments"],
                errors=[e.get("message") or e.get("error") for e in errors])


def main():
    wav = sys.argv[1]
    runs = int(sys.argv[2]) if len(sys.argv) > 2 else 5
    outdir = os.environ.get("OUT", os.path.expanduser("~/lfm3-spike/out"))
    os.makedirs(outdir, exist_ok=True)
    results = []
    for n in range(runs):
        try:
            r = one_run(wav)
        except Exception as e:
            r = dict(wav=os.path.basename(wav), seq=[], error=f"{type(e).__name__}: {e}")
        r["run"] = n + 1
        results.append(r)
        print(f"run {n+1}: events={len(r.get('seq', []))} "
              f"commit->resp={r.get('commit_to_first_response')}s "
              f"commit->args={r.get('commit_to_args_done')}s "
              f"tool={r.get('tool_name')} args={r.get('tool_args')}"
              + (f" ERROR={r['error']}" if r.get('error') else ""))
        time.sleep(0.3)
    print("\nEVENT SEQUENCE (run 1):")
    for t in results[0].get("seq", []):
        print("  ", t)
    path = os.path.join(outdir, "realtime.json")
    existing = json.load(open(path)) if os.path.exists(path) else []
    json.dump(existing + results, open(path, "w"), indent=1)
    print(f"\nwrote {path}")


if __name__ == "__main__":
    main()
