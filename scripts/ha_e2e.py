#!/usr/bin/env python3
"""Home Assistant voice test (L11): the Wyoming client and the checks. Runs ONLY in Docker, started by
scripts/ha_e2e.sh (`make ha-test`); it needs the app image (numpy + whisper_app.wyoming on PYTHONPATH).

    ha_e2e.py --mode throwaway|live --app URL [--json FILE|-] [--only a,b] [--allow-history] ...
    ha_e2e.py fake-lm --port 1234          the fake LM Studio used by the proxy smoke (throwaway mode only)

Throwaway mode configures a fresh app over its API (worker row, fake LM Studio address, five listeners that mirror
the live ones' engines, a lm_proxy API key) and checks it from another container. Live mode only reads: it sends a few
utterances to the real ports and GETs /api/wyoming; it never writes a setting. Speech clips sent to a live listener
that keeps its transcripts in History would add a recording there, so live mode sends speech only with --allow-history.

Never printed: tokens, keys, environments. Clips are synthetic (scripts/ha_e2e_data, Paradee / Supertonic output).
Exit code: 0 all checks passed (skips allowed), 1 a check failed, 2 the test could not run.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import re
import socket
import statistics
import sys
import time
import unicodedata
import urllib.error
import urllib.request
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DATA = Path(__file__).resolve().parent / "ha_e2e_data"
SR = 16000
TTS_RATE = 24000
# thresholds (the owner's: STT p50 <= 0.5 s, p95 <= 0.9 s for short commands with the model warm)
P50_MAX_S = float(os.environ.get("HA_E2E_P50", 0.5))
P95_MAX_S = float(os.environ.get("HA_E2E_P95", 0.9))
WER_CLEAN, WER_DEGRADED = 0.20, 0.35          # English: word error rate
CER_CLEAN, CER_DEGRADED = 0.25, 0.35          # Arabic: character error rate
WARM_RUNS = 8                                 # warm requests per language for the latency figures

# throwaway listeners: name, type, port offset in 18310-18319, language
PORTS = {"stt_en": 18310, "tts_en": 18311, "stt_ar": 18312, "tts_ar": 18313, "deny": 18314}
DEFAULTS = {"stt_en": ("whisper", "large-v3", None), "stt_ar": ("whisper", "turbo-ar", None),
            "tts_en": ("paradee", "paradee-8m-v1.2", "af_heart"), "tts_ar": ("supertonic", "supertonic-3", "ar_female")}
# live ports when the app cannot be read to find them (the owner's documented layout)
LIVE_PORTS = {"stt_en": 10300, "stt_ar": 10302, "tts_en": 10200, "tts_ar": 10201}

TTS_TEXT_EN = "turn on the living room lights"
TTS_TEXT_AR_WORDS = "اضبط المكيف على اثنين وعشرين درجة"
TTS_TEXT_AR_DIGITS = "اضبط المكيف على 22 درجة"


# ------------------------------------------------------------------ results
class Report:
    def __init__(self, mode: str):
        self.mode, self.rows, self.t0 = mode, [], time.time()

    def add(self, name: str, status: str, detail: str = "", ms: float | None = None, **extra) -> None:
        self.rows.append({"name": name, "status": status, "detail": detail,
                          "ms": None if ms is None else round(ms), **extra})
        print(f"  {status:<4} {name}  {detail}", file=sys.stderr, flush=True)

    def check(self, name: str, ok: bool, detail: str = "", ms: float | None = None, **extra) -> bool:
        self.add(name, "PASS" if ok else "FAIL", detail, ms, **extra)
        return ok

    def skip(self, name: str, why: str) -> None:
        self.add(name, "SKIP", why)

    def failed(self) -> int:
        return sum(1 for r in self.rows if r["status"] == "FAIL")

    def table(self) -> str:
        w = max([len(r["name"]) for r in self.rows] + [5])
        lines = [f"{'CHECK':<{w}}  RESULT  {'TIME':>7}  DETAIL", "-" * (w + 40)]
        for r in self.rows:
            ms = "" if r["ms"] is None else f"{r['ms']} ms"
            lines.append(f"{r['name']:<{w}}  {r['status']:<6}  {ms:>7}  {r['detail']}")
        n = {s: sum(1 for r in self.rows if r["status"] == s) for s in ("PASS", "FAIL", "SKIP")}
        lines += ["-" * (w + 40), f"{n['PASS']} passed, {n['FAIL']} failed, {n['SKIP']} skipped ({self.mode} mode, "
                                   f"{time.time() - self.t0:.0f} s)"]
        return "\n".join(lines)

    def as_json(self) -> dict:
        return {"mode": self.mode, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.t0)),
                "seconds": round(time.time() - self.t0, 1), "ok": self.failed() == 0,
                "passed": sum(r["status"] == "PASS" for r in self.rows), "failed": self.failed(),
                "skipped": sum(r["status"] == "SKIP" for r in self.rows), "checks": self.rows}


# ------------------------------------------------------------------ text metrics
_AR_DIAC = re.compile("[ؐ-ًؚ-ٰٟۖ-ۭـ]")
_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def norm_text(s: str, ar: bool) -> str:
    s = unicodedata.normalize("NFKC", s or "").lower()
    if ar:
        s = _AR_DIAC.sub("", s).translate(_AR_DIGITS)
        s = re.sub("[إأآٱ]", "ا", s).replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    s = re.sub(r"[^\w\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def edit_distance(a, b) -> int:
    prev = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        cur = [i]
        for j, y in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (x != y)))
        prev = cur
    return prev[-1]


def error_rate(ref: str, hyp: str, ar: bool) -> float:
    """English: word error rate. Arabic: character error rate (Arabic word boundaries move too easily)."""
    r, h = norm_text(ref, ar), norm_text(hyp, ar)
    if ar:
        r, h = r.replace(" ", ""), h.replace(" ", "")
        return edit_distance(r, h) / max(len(r), 1)
    return edit_distance(r.split(), h.split()) / max(len(r.split()), 1)


def pctl(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    k = max(0, min(len(xs) - 1, math.ceil(p * len(xs)) - 1))
    return xs[k]


# ------------------------------------------------------------------ audio (deterministic, numpy)
def read_wav(path: Path):
    import numpy as np
    with wave.open(str(path), "rb") as w:
        assert (w.getframerate(), w.getsampwidth(), w.getnchannels()) == (SR, 2, 1), path
        return np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype("f4") / 32768.0


def to_pcm(x) -> bytes:
    import numpy as np
    return (np.clip(x, -1.0, 1.0) * 32767.0).round().astype("<i2").tobytes()


def _rms_db(x) -> float:
    import numpy as np
    return 20 * math.log10(max(float(np.sqrt(np.mean(x.astype("f8") ** 2))), 1e-12))


def _noise(kind: str, n: int, rng):
    import numpy as np
    if kind == "white":
        y = rng.standard_normal(n)
    else:                                   # pink: 1/sqrt(f) spectrum
        f = np.fft.rfftfreq(n, 1.0 / SR)
        f[0] = f[1]
        y = np.fft.irfft((rng.standard_normal(len(f)) + 1j * rng.standard_normal(len(f))) / np.sqrt(f), n)
    return (y / np.sqrt(np.mean(y ** 2))).astype("f4")


def at_db(x, db: float):
    return x * (10 ** (db / 20) / max(float((x.astype("f8") ** 2).mean() ** 0.5), 1e-12))


def pad_floor(x, rng, lead=0.5, tail=0.7):
    """The clip as a microphone delivers it: a short lead/tail of silence and the mic's own -70 dBFS floor."""
    import numpy as np
    y = np.concatenate([np.zeros(int(lead * SR), "f4"), x, np.zeros(int(tail * SR), "f4")])
    return (y + at_db(_noise("white", len(y), rng), -70.0)).astype("f4")


def make_quiet(x, rng):
    return pad_floor(x * 10 ** (-25 / 20), rng)                    # -25 dB: a speaker far from the microphone


def make_far(x, rng):
    """Across a living room: synthetic reverb (RT60 0.4 s), -25 dB, pink noise at SNR 10 dB."""
    import numpy as np
    n_ir = int(0.4 * 1.2 * SR)
    t = np.arange(n_ir) / SR
    tail = rng.standard_normal(n_ir) * np.exp(-6.9078 * t / 0.4)
    tail[: int(0.004 * SR)] = 0
    tail *= 10 ** (-3 / 20) / np.sqrt(np.sum(tail ** 2))
    tail[0] = 1.0
    n = len(x) + n_ir
    y = np.fft.irfft(np.fft.rfft(x.astype("f8"), n) * np.fft.rfft(tail, n), n)[: len(x) + n_ir // 2].astype("f4")
    y = at_db(y, _rms_db(x))                                       # back to the dry speech level, then -25 dB
    y = y * 10 ** (-25 / 20)
    z = pad_floor(y, rng)
    return (z + at_db(_noise("pink", len(z), rng), _rms_db(y) - 10.0)).astype("f4")


def noise_clips(rng) -> list[tuple[str, object]]:
    """Noise-only clips that must produce no text: a TV-like tone burst, knocks, a fan, room tone, silence."""
    import numpy as np
    n = 4 * SR
    floor = lambda: at_db(_noise("white", n, rng), -70.0)                                  # noqa: E731
    out = [("silence", np.zeros(n, "f4"))]
    out.append(("room tone", (at_db(_noise("pink", n, rng), -52.0) + floor()).astype("f4")))
    t = np.arange(int(0.06 * SR)) / SR
    one = np.sin(2 * np.pi * 180 * t) * np.exp(-t * 70) + 0.3 * rng.standard_normal(len(t)) * np.exp(-t * 120)
    k = np.zeros(n, "f8")
    for i in range(4):
        s = int((0.5 + 0.45 * i) * SR)
        k[s:s + len(one)] += one
    act = np.abs(k) > 1e-4
    k = k * (10 ** (-35 / 20) / max(float(np.sqrt(np.mean(k[act] ** 2))), 1e-12))
    out.append(("knock", (k + floor()).astype("f4")))
    fan = _noise("pink", n, rng) * (1 + 0.3 * np.sin(2 * np.pi * 2 * np.arange(n) / SR))
    out.append(("fan", (at_db(fan.astype("f4"), -38.0) + floor()).astype("f4")))
    hum = sum(np.sin(2 * np.pi * 50 * h * np.arange(n) / SR) / h for h in (1, 2, 3, 5))
    out.append(("mains hum", (at_db(hum.astype("f4"), -40.0) + floor()).astype("f4")))
    return out


# ------------------------------------------------------------------ Wyoming client
def _ev():
    from whisper_app.wyoming import read_event, write_event
    return read_event, write_event


async def _open(host: str, port: int, timeout: float = 10.0):
    return await asyncio.wait_for(asyncio.open_connection(host, port, limit=70000), timeout)


async def stt_request(host: str, port: int, pcm: bytes, *, rate=SR, width=2, channels=1, hint=None,
                      timeout=90.0) -> dict:
    """transcribe + audio + stop -> {type: transcript|error|eof, text, code, lang, ms}."""
    read_event, write_event = _ev()
    t0 = time.monotonic()
    reader, writer = await _open(host, port)
    try:
        fmt = {"rate": rate, "width": width, "channels": channels}
        await write_event(writer, "transcribe", {"language": hint} if hint else {})
        await write_event(writer, "audio-start", fmt)
        for i in range(0, len(pcm), 2048):
            await write_event(writer, "audio-chunk", fmt, pcm[i:i + 2048])
        await write_event(writer, "audio-stop", {})
        while True:
            ev = await asyncio.wait_for(read_event(reader), timeout)
            ms = (time.monotonic() - t0) * 1000
            if ev is None:
                return {"type": "eof", "text": "", "code": None, "lang": None, "ms": ms}
            if ev.type == "transcript":
                return {"type": "transcript", "text": ev.data.get("text", ""), "code": None,
                        "lang": ev.data.get("language"), "ms": ms}
            if ev.type == "error":
                return {"type": "error", "text": "", "code": ev.data.get("code"), "lang": None, "ms": ms}
    finally:
        writer.close()


async def describe(host: str, port: int) -> dict | None:
    read_event, write_event = _ev()
    reader, writer = await _open(host, port)
    try:
        await write_event(writer, "describe", {})
        ev = await asyncio.wait_for(read_event(reader), 10)
        return None if ev is None else {"type": ev.type, "data": ev.data}
    finally:
        writer.close()


async def tts_request(host: str, port: int, text: str, voice: str | None = None, timeout=60.0) -> dict:
    """synthesize -> {type: audio|error|eof, rate, width, channels, bytes, sec, first_ms, ms, code}."""
    read_event, write_event = _ev()
    t0 = time.monotonic()
    reader, writer = await _open(host, port)
    got = {"type": "eof", "rate": None, "width": None, "channels": None, "bytes": 0, "first_ms": None, "code": None}
    try:
        await write_event(writer, "synthesize", {"text": text, **({"voice": {"name": voice}} if voice else {})})
        while True:
            ev = await asyncio.wait_for(read_event(reader), timeout)
            if ev is None:
                break
            if ev.type == "error":
                got.update(type="error", code=ev.data.get("code"))
                break
            if ev.type == "audio-start":
                got.update(type="audio", rate=ev.data.get("rate"), width=ev.data.get("width"),
                           channels=ev.data.get("channels"))
            elif ev.type == "audio-chunk":
                got["bytes"] += len(ev.payload)
                if got["first_ms"] is None:
                    got["first_ms"] = (time.monotonic() - t0) * 1000
            elif ev.type == "audio-stop":
                break
    finally:
        writer.close()
    bps = (got["rate"] or TTS_RATE) * (got["width"] or 2) * (got["channels"] or 1)
    got["sec"] = got["bytes"] / bps
    got["ms"] = (time.monotonic() - t0) * 1000
    return got


def run(coro):
    return asyncio.run(coro)


# ------------------------------------------------------------------ HTTP helpers (the app's API)
def http(method: str, url: str, body=None, headers=None, timeout=20.0):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw[:1] in (b"{", b"[") else raw)
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw)
        except ValueError:
            return e.code, raw
    except (urllib.error.URLError, OSError, TimeoutError) as e:
        return 0, str(type(e).__name__)


class App:
    def __init__(self, base: str):
        self.base = base.rstrip("/")

    def get(self, path):
        return http("GET", self.base + path)

    def send(self, method, path, body=None):
        return http(method, self.base + path, body)

    def listener(self, lid: str) -> dict | None:
        st, d = self.get(f"/api/wyoming/listeners/{lid}")
        return d if st == 200 and isinstance(d, dict) else None

    def last(self, lid: str) -> dict | None:
        """The listener's newest Recent request (the ring is newest first)."""
        d = self.listener(lid)
        return (d.get("recent") or [None])[0] if d else None


def wait_ready(app: App, secs=90) -> bool:
    end = time.time() + secs
    while time.time() < end:
        if app.get("/api/wyoming")[0] == 200:
            return True
        time.sleep(1.5)
    return False


# ------------------------------------------------------------------ setup
def my_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return socket.gethostbyname(socket.gethostname())
    finally:
        s.close()


def mirror_live(live_app: str) -> dict:
    """Engine / model / voice of the owner's listeners (read-only GET), so the throwaway ones match. Falls back to
    the documented defaults when the live app cannot be read."""
    out = dict(DEFAULTS)
    st, d = http("GET", live_app.rstrip("/") + "/api/wyoming", timeout=6)
    if st != 200 or not isinstance(d, dict):
        return {"source": "defaults", **{k: v for k, v in out.items()}}
    for l in d.get("listeners", []):
        if not l.get("enabled", True):
            continue
        key = f"{l['type']}_{l['language']}"
        if key in out and l.get("engine") and l.get("model"):
            out[key] = (l["engine"], l["model"], l.get("voice"))
    return {"source": "live listeners", **out}


def setup_throwaway(app: App, rep: Report, args) -> dict | None:
    """Configure the fresh app. Returns {key: listener-id}, or None when it cannot be set up (a FAIL is recorded)."""
    if not wait_ready(app):
        rep.check("setup: the throwaway app answers", False, "no answer from /api/wyoming within 90 s")
        return None
    tok = os.environ.get("HA_E2E_WORKER_TOKEN", "")
    url = os.environ.get("HA_E2E_WORKER_URL", "")
    # 1. the fake LM Studio address first: the app must never reach the owner's real LM Studio (Smart GPU sharing)
    st, _ = app.send("PUT", "/api/textmodel", {"source": "lmstudio", "base_url": "http://haqa-lm:1234"})
    rep.check("setup: text model -> fake LM Studio", st == 200, f"HTTP {st}")
    # 2. the worker row (the seeded one is the Mac's native worker)
    st, d = app.send("POST", "/api/workers", {"name": "ha-e2e-worker", "kind": "openai_compatible", "url": url,
                                              "token": tok, "is_default": True})
    if not rep.check("setup: worker row", st in (200, 201), f"HTTP {st}"):
        return None
    for _ in range(30):                                            # wait for the worker probe to say ready
        st, ws = app.get("/api/workers")
        rows = ws if isinstance(ws, list) else (ws.get("workers") or [] if isinstance(ws, dict) else [])
        row = next((w for w in rows if w.get("name") == "ha-e2e-worker"), None)
        if row and row.get("status") == "ready":
            break
        time.sleep(1)
    else:
        rep.check("setup: worker ready", False, f"status {row.get('status') if row else 'missing'}")
        return None
    # 3. drop any seeded listener, then create ours
    st, ov = app.get("/api/wyoming")
    for l in (ov.get("listeners", []) if st == 200 else []):
        app.send("DELETE", f"/api/wyoming/listeners/{l['id']}")
    ip = my_ip()
    mir = mirror_live(args.live_app)
    rep.mirror = {k: v for k, v in mir.items() if k != "source"}
    ids = {}
    spec = {"stt_en": ("Assist EN", "stt", "en"), "stt_ar": ("Assist AR", "stt", "ar"),
            "tts_en": ("Speak EN", "tts", "en"), "tts_ar": ("Speak AR", "tts", "ar")}
    for key, (name, typ, lang) in spec.items():
        engine, model, voice = mir[key]
        body = {"name": name, "type": typ, "port": PORTS[key], "language": lang, "engine": engine, "model": model,
                "allow": [ip], "allow_any": False, "keep_in_history": False, "vocabulary": False}
        if typ == "tts" and voice:
            body["voice"] = voice
        st, d = app.send("POST", "/api/wyoming/listeners", body)
        if not rep.check(f"setup: listener {name}", st == 201,
                         f"{engine}/{model}" + ("" if st == 201 else f" HTTP {st} {str(d)[:100]}")):
            return None
        ids[key] = d["id"]
    engine, model, _ = mir["stt_en"]
    st, d = app.send("POST", "/api/wyoming/listeners",
                     {"name": "Deny test", "type": "stt", "port": PORTS["deny"], "language": "en", "engine": engine,
                      "model": model, "allow": ["203.0.113.9"], "allow_any": False, "keep_in_history": False,
                      "vocabulary": False})
    if not rep.check("setup: listener Deny test", st == 201, f"allowlist 203.0.113.9 only, HTTP {st}"):
        return None
    ids["deny"] = d["id"]
    # the lm_proxy key (scope lm_proxy) and the proxy, allowed from anywhere on the throwaway network
    st, d = app.send("POST", "/api/keys", {"name": "ha-e2e", "scopes": ["lm_proxy"]})
    ids["lm_key"] = d.get("key") if st == 201 and isinstance(d, dict) else None
    st2, _ = app.send("PATCH", "/api/lm-proxy", {"enabled": True, "allow_any": True})
    ids["lm_ok"] = ids["lm_key"] is not None and st2 == 200
    time.sleep(1.5)
    return ids


# ------------------------------------------------------------------ the checks
def load_fixtures() -> list[dict]:
    items = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))
    for it in items:
        it["audio"] = read_wav(DATA / f"{it['id']}.wav")
    return items


def lvl_of(app: App | None, lid: str | None) -> dict | None:
    if app is None or lid is None:
        return None
    e = app.last(lid)
    return e.get("level") if e else None


def check_describe(rep, host, ports, ids_ok=True):
    for key, lang in (("stt_en", "en"), ("stt_ar", "ar"), ("tts_en", "en"), ("tts_ar", "ar")):
        if key not in ports:
            continue
        t0 = time.monotonic()
        try:
            d = run(describe(host, ports[key]))
        except Exception as e:                                                      # noqa: BLE001
            rep.check(f"describe {key}", False, type(e).__name__)
            continue
        ms = (time.monotonic() - t0) * 1000
        langs = set()
        data = (d or {}).get("data", {})
        for sect in ("asr", "tts"):
            for prog in data.get(sect) or []:
                for m in prog.get("models", []) or prog.get("voices", []) or []:
                    langs.update(m.get("languages", []))
        ok = d is not None and d["type"] == "info" and langs and all(l.split("-")[0] == lang for l in langs)
        rep.check(f"describe {key}", ok, f"info languages {sorted(langs)}", ms)


def check_stt(rep, app, host, ports, ids, fixtures, rng, allow_speech: bool):
    import numpy as np
    summary = {}
    for lang in ("en", "ar"):
        key = f"stt_{lang}"
        ar = lang == "ar"
        clips = [c for c in fixtures if c["lang"] == lang]
        lid = ids.get(key)
        if not allow_speech:
            rep.skip(f"STT {lang.upper()} speech (clean / quiet / far-field / latency / level tag)",
                     "live listener keeps transcripts in History; pass --allow-history to send speech")
            continue
        # cold: the first utterance (the model may load now); reported apart from the warm figures
        c0 = clips[0]
        r = run(stt_request(host, ports[key], to_pcm(pad_floor(c0["audio"], rng))))
        er = error_rate(c0["text"], r["text"], ar)
        rep.check(f"STT {lang.upper()} cold first request", r["type"] == "transcript" and er <= (CER_CLEAN if ar else WER_CLEAN),
                  f"{r['ms'] / 1000:.2f} s (cold, not in the latency figures), error {er:.2f}", r["ms"], cold=True)
        # clean + quiet + far
        for cond, fn, thr in (("clean", lambda x: pad_floor(x, rng), CER_CLEAN if ar else WER_CLEAN),
                              ("quiet -25 dB", lambda x: make_quiet(x, rng), CER_DEGRADED if ar else WER_DEGRADED),
                              ("far-field", lambda x: make_far(x, rng), CER_DEGRADED if ar else WER_DEGRADED)):
            errs, lats, miss, levels = [], [], 0, []
            for c in clips:
                r = run(stt_request(host, ports[key], to_pcm(fn(c["audio"]))))
                if r["type"] != "transcript" or not r["text"].strip():
                    miss += 1
                    errs.append(1.0)
                else:
                    errs.append(error_rate(c["text"], r["text"], ar))
                lats.append(r["ms"])
                levels.append(lvl_of(app, lid))
            mean = statistics.mean(errs)
            rep.check(f"STT {lang.upper()} {cond}", mean <= thr and miss == 0,
                      f"{'CER' if ar else 'WER'} {mean:.2f} over {len(clips)} clips (limit {thr:.2f}), {miss} empty",
                      statistics.mean(lats), error=round(mean, 3), clips=len(clips))
            if cond != "clean":
                got = [l for l in levels if l]
                boosted = [l for l in got if l.get("reason") == "boost" and (l.get("gain_db") or 0) > 10]
                if app is None:
                    rep.skip(f"STT {lang.upper()} level tag ({cond})", "the app's /api is not readable here")
                else:
                    rep.check(f"STT {lang.upper()} level tag ({cond})",
                              len(got) == len(levels) and len(boosted) == len(levels),
                              f"{len(boosted)}/{len(levels)} clips tagged boost, e.g. "
                              + (f"in {got[0].get('in_dbfs')} dBFS, +{got[0].get('gain_db')} dB" if got else "no level"))
            else:
                got = [l for l in levels if l]
                if app is None:
                    rep.skip(f"STT {lang.upper()} level tag (clean)", "the app's /api is not readable here")
                else:
                    rep.check(f"STT {lang.upper()} level tag (clean)",
                              len(got) == len(levels) and all(isinstance(l.get("in_dbfs"), (int, float)) for l in got),
                              f"{len(got)}/{len(levels)} entries carry in_dbfs; reasons {sorted({l.get('reason') for l in got})}")
        # warm latency: short clean commands, one after another
        lats = []
        for i in range(WARM_RUNS):
            c = clips[i % len(clips)]
            r = run(stt_request(host, ports[key], to_pcm(pad_floor(c["audio"], rng))))
            if r["type"] == "transcript":
                lats.append(r["ms"])
        if len(lats) < WARM_RUNS:
            rep.check(f"STT {lang.upper()} latency (warm)", False, f"only {len(lats)}/{WARM_RUNS} answered")
        else:
            p50, p95 = pctl(lats, 0.5) / 1000, pctl(lats, 0.95) / 1000
            rep.check(f"STT {lang.upper()} latency (warm)", p50 <= P50_MAX_S and p95 <= P95_MAX_S,
                      f"p50 {p50:.2f} s (limit {P50_MAX_S}), p95 {p95:.2f} s (limit {P95_MAX_S}), n={len(lats)}",
                      statistics.median(lats), p50=round(p50, 3), p95=round(p95, 3))
        summary[lang] = True
    return summary


def check_noise(rep, app, host, ports, ids, rng):
    clips = noise_clips(rng)
    for lang in ("en", "ar"):
        key = f"stt_{lang}"
        bad, ms = [], []
        for name, x in clips:
            r = run(stt_request(host, ports[key], to_pcm(x)))
            ms.append(r["ms"])
            if r["type"] != "error" and r["text"].strip():
                bad.append(f"{name}: {len(r['text'])} chars")
        rep.check(f"noise-only -> no text ({lang.upper()})", not bad,
                  f"{len(clips)} clips (silence, room tone, knock, fan, mains hum); " + ("none transcribed" if not bad else "; ".join(bad)),
                  statistics.mean(ms))


def check_hint(rep, app, host, ports, ids, fixtures, rng, allow_speech: bool):
    """Home Assistant asks for English from the Arabic listener (and the other way round): the listener's own language
    answers, and Recent records the hint with a mismatch flag (#68)."""
    if not allow_speech:
        rep.skip("language hint mismatch (recorded)", "needs a speech clip; pass --allow-history on live")
        return
    if app is None:
        rep.skip("language hint mismatch (recorded)", "the app's /api is not readable here")
        return
    for lang, other in (("ar", "en"), ("en", "ar")):
        key = f"stt_{lang}"
        clip = next(c for c in fixtures if c["lang"] == lang)
        r = run(stt_request(host, ports[key], to_pcm(pad_floor(clip["audio"], rng)), hint=f"{other}-US"))
        e = app.last(ids.get(key))
        ok = (r["type"] == "transcript" and e is not None and e.get("language_hint") == other
              and e.get("language_mismatch") is True and e.get("language") == lang)
        rep.check(f"language hint mismatch ({lang.upper()} listener, HA asked {other})", ok,
                  f"answered in {r.get('lang')}, recorded hint={e.get('language_hint') if e else None} "
                  f"mismatch={e.get('language_mismatch') if e else None}", r["ms"])


def check_tts(rep, host, ports, voices):
    tests = [("tts_en", TTS_TEXT_EN, 1.0, 6.0, "EN"), ("tts_ar", TTS_TEXT_AR_WORDS, 1.0, 8.0, "AR")]
    secs = {}
    for key, text, lo, hi, tag in tests:
        if key not in ports:
            continue
        try:
            r = run(tts_request(host, ports[key], text, voices.get(key)))
        except Exception as e:                                                      # noqa: BLE001
            rep.check(f"TTS {tag}", False, type(e).__name__)
            continue
        ok = (r["type"] == "audio" and (r["rate"], r["width"], r["channels"]) == (TTS_RATE, 2, 1)
              and lo <= r["sec"] <= hi and r["bytes"] % 2 == 0)
        rep.check(f"TTS {tag}", ok, f"{r['type']} {r['rate']} Hz/{r['width']}x{r['channels']}, {r['sec']:.1f} s of audio "
                  f"(expected {lo:g}-{hi:g}), first audio {r['first_ms'] and round(r['first_ms'])} ms"
                  + (f", error {r['code']}" if r["code"] else ""), r["ms"])
        secs[key] = r["sec"]
    if "tts_ar" in ports:
        # numbers are read as words: "22" must take about as long as the words "اثنين وعشرين"
        try:
            a = run(tts_request(host, ports["tts_ar"], TTS_TEXT_AR_DIGITS, voices.get("tts_ar")))
            w = run(tts_request(host, ports["tts_ar"], TTS_TEXT_AR_WORDS, voices.get("tts_ar")))
            ratio = a["sec"] / max(w["sec"], 0.01)
            rep.check("TTS AR numbers read as words", a["type"] == "audio" and 0.75 <= ratio <= 1.30,
                      f"digits {a['sec']:.2f} s vs words {w['sec']:.2f} s (ratio {ratio:.2f}, expected 0.75-1.30)",
                      a["ms"])
        except Exception as e:                                                      # noqa: BLE001
            rep.check("TTS AR numbers read as words", False, type(e).__name__)


def check_bad_format(rep, host, ports):
    pcm = b"\x00\x01" * 3200
    cases = [("sample width 1 byte", dict(width=1)), ("sample width 3 bytes", dict(width=3)),
             ("sample rate 1 kHz", dict(rate=1000)), ("4 channels", dict(channels=4))]
    for lang in ("en", "ar"):
        key = f"stt_{lang}"
        bad = []
        for label, kw in cases:
            try:
                r = run(stt_request(host, ports[key], pcm, timeout=15, **kw))
            except Exception as e:                                                  # noqa: BLE001
                bad.append(f"{label}: {type(e).__name__}")
                continue
            if r["type"] != "error" or r["code"] != "bad_format":
                bad.append(f"{label}: {r['type']} {r['code']}")
        rep.check(f"bad format -> clean error ({lang.upper()})", not bad,
                  f"{len(cases)} cases answer error bad_format" if not bad else "; ".join(bad))


def check_deny(rep, app, host, ports, ids):
    async def attempt():
        read_event, write_event = _ev()
        reader, writer = await _open(host, ports["deny"])
        try:
            await write_event(writer, "describe", {})
            ev = await asyncio.wait_for(read_event(reader), 10)
            return ev.type if ev else "closed"
        except (ConnectionError, asyncio.IncompleteReadError):
            return "closed"
        finally:
            writer.close()
    try:
        got = run(attempt())
    except Exception as e:                                                          # noqa: BLE001
        got = type(e).__name__
    time.sleep(0.3)
    d = app.listener(ids["deny"]) if app else None
    counted = (d or {}).get("denied")
    rep.check("deny: client not on the allowlist is refused", got == "closed" and (counted or 0) >= 1,
              f"connection {got} without an answer; the listener counted {counted} refused")
    # and the allowed client on a listener of the same engine still gets in
    ok = run(describe(host, ports["stt_en"])) is not None
    rep.check("deny: the allowlisted client still gets in", ok, "describe answered on Assist EN")


def check_capacity(rep, app, host, ports, ids):
    async def attempt():
        read_event, write_event = _ev()
        held = []
        try:
            for _ in range(4):                                                      # MAX_CONN_PER_LISTENER
                held.append(await _open(host, ports["stt_en"]))
            for r, w in held:
                await write_event(w, "ping", {"text": "hold"})
                ev = await asyncio.wait_for(read_event(r), 5)
                if ev is None or ev.type != "pong":
                    return "an allowed connection was not served"
            r5, w5 = await _open(host, ports["stt_en"])
            try:
                await write_event(w5, "describe", {})
                ev = await asyncio.wait_for(read_event(r5), 10)
            except (ConnectionError, asyncio.IncompleteReadError):
                ev = None
            finally:
                w5.close()
            return "refused" if ev is None else f"answered {ev.type}"
        finally:
            for _, w in held:
                w.close()
    try:
        got = run(attempt())
    except Exception as e:                                                          # noqa: BLE001
        got = type(e).__name__
    time.sleep(0.3)
    d = app.listener(ids["stt_en"]) if app else None
    refused = (d or {}).get("refused_cap")
    after = run(describe(host, ports["stt_en"]))
    rep.check("busy: the 5th connection on a full listener is refused", got == "refused" and (refused or 0) >= 1,
              f"4 open, 5th {got}; the listener counted {refused} over-capacity")
    rep.check("busy: the listener serves again after they close", after is not None, "describe answered")


def check_lm_proxy(rep, ids, host, port):
    if not ids.get("lm_ok"):
        rep.check("LM proxy smoke", False, "could not create the lm_proxy key / enable the proxy")
        return
    url = f"http://{host}:{port}"
    body = {"model": "fake-model", "messages": [{"role": "user", "content": "ping"}], "max_tokens": 8}
    st0, _ = http("POST", url + "/v1/chat/completions", body)
    st, d = http("POST", url + "/v1/chat/completions", body, headers={"Authorization": f"Bearer {ids['lm_key']}"},
                 timeout=30)
    content = ""
    try:
        content = d["choices"][0]["message"]["content"]
    except Exception:                                                               # noqa: BLE001
        pass
    rep.check("LM proxy: no key is refused", st0 in (401, 403), f"HTTP {st0}")
    rep.check("LM proxy: tiny chat through the key reaches the fake LM Studio", st == 200 and "fake-lm-ok" in content,
              f"HTTP {st}, reply {content[:40]!r}")


# ------------------------------------------------------------------ the fake LM Studio
def serve_fake_lm(port: int) -> None:
    class H(BaseHTTPRequestHandler):
        def _send(self, obj, code=200):
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def do_GET(self):                                                           # noqa: N802
            if self.path.rstrip("/").endswith("/models") or "/models" in self.path:
                self._send({"object": "list", "data": [{"id": "fake-model", "object": "model", "type": "llm",
                                                        "state": "not-loaded"}], "models": []})
            else:
                self._send({"ok": True})

        def do_POST(self):                                                          # noqa: N802
            n = int(self.headers.get("Content-Length") or 0)
            self.rfile.read(n)
            self._send({"id": "fake-1", "object": "chat.completion", "model": "fake-model",
                        "choices": [{"index": 0, "finish_reason": "stop",
                                     "message": {"role": "assistant", "content": "fake-lm-ok"}}],
                        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})

        def log_message(self, *a):                                                  # noqa: D401
            pass

    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()


# ------------------------------------------------------------------ main
def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "fake-lm":
        ap = argparse.ArgumentParser()
        ap.add_argument("cmd")
        ap.add_argument("--port", type=int, default=1234)
        serve_fake_lm(ap.parse_args().port)
        return 0
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=("throwaway", "live"), required=True)
    ap.add_argument("--app", required=True, help="the app's base URL (its /api is read; throwaway: also configured)")
    ap.add_argument("--live-app", default="", help="throwaway: the live app, read-only, to copy engine names")
    ap.add_argument("--listen-host", default="127.0.0.1", help="host of the Wyoming listeners")
    ap.add_argument("--lm-proxy-port", type=int, default=18320)
    ap.add_argument("--worker-kind", default="live")
    ap.add_argument("--json", default="", help="write the JSON report here ('-' = stdout)")
    ap.add_argument("--only", default="", help="comma list of groups: describe,stt,noise,hint,tts,format,deny,busy,lm")
    ap.add_argument("--allow-history", action="store_true",
                    help="live: also send speech clips (they are saved in History by listeners that keep it)")
    ap.add_argument("--p50", type=float, default=None, help="warm STT p50 limit in seconds (default 0.5)")
    ap.add_argument("--p95", type=float, default=None, help="warm STT p95 limit in seconds (default 0.9)")
    args = ap.parse_args()
    global P50_MAX_S, P95_MAX_S
    P50_MAX_S = args.p50 if args.p50 is not None else P50_MAX_S
    P95_MAX_S = args.p95 if args.p95 is not None else P95_MAX_S
    import numpy as np
    rng = np.random.default_rng(1109)
    only = {s for s in args.only.split(",") if s}
    want = lambda g: not only or g in only                                          # noqa: E731
    live = args.mode == "live"
    rep = Report(args.mode)
    rep.mirror = {}
    app = App(args.app)
    fixtures = load_fixtures()
    voices = {}
    print(f"Home Assistant voice test, {args.mode} mode", file=sys.stderr)

    if live:
        host = args.listen_host
        st, d = app.get("/api/wyoming")
        listeners = d.get("listeners", []) if st == 200 and isinstance(d, dict) else []
        ports, ids, keep_hist = {}, {}, False
        for key in LIVE_PORTS:
            typ, lang = key.split("_")
            row = next((l for l in listeners if l["type"] == typ and l["language"] == lang and l.get("enabled", True)), None)
            if row:
                ports[key], ids[key] = row["port"], row["id"]
                voices[key] = row.get("voice")
                keep_hist = keep_hist or (typ == "stt" and bool(row.get("keep_in_history")))
            elif st != 200:
                ports[key] = LIVE_PORTS[key]
        if not ports:
            rep.check("live: find the listeners", False, f"cannot read {args.app}/api/wyoming (HTTP {st})")
        app_readable = st == 200
        if not app_readable:
            app = None
        allow_speech = args.allow_history or not keep_hist
        if keep_hist and not args.allow_history:
            print("  note live STT listeners keep transcripts in History: speech clips are not sent "
                  "(pass --allow-history to send them)", file=sys.stderr)
    else:
        host = args.listen_host
        ids = setup_throwaway(app, rep, args)
        if ids is None:
            print(rep.table())
            _write(args, rep)
            return 2
        ports = {k: PORTS[k] for k in PORTS}
        voices = {k: DEFAULTS[k][2] for k in ("tts_en", "tts_ar")}
        allow_speech = True
        if rep.mirror:
            voices.update({k: rep.mirror[k][2] for k in ("tts_en", "tts_ar") if k in rep.mirror})

    if live and not ports:
        print(rep.table())
        _write(args, rep)
        return 2
    if live:
        # preflight: a live listener only answers clients on its allowlist (or loopback / Docker's gateway while the
        # range is published on loopback only). Published on the LAN, a host-side client arrives from Docker's gateway
        # and is refused; then nothing below could run, and nothing may be changed to let it in.
        served = []
        for key in ports:
            try:
                served.append(run(describe(host, ports[key])) is not None)
            except Exception:                                                       # noqa: BLE001
                served.append(False)
        if not any(served):
            rep.check("live: the listeners answer this client", False,
                      "every live listener closed the connection: this client is not on their allowlists (a host "
                      "connection to a LAN-published port arrives from Docker's gateway, not loopback). Nothing "
                      "was changed. Run this from a machine on the allowlist, or use throwaway mode")
            print(rep.table())
            _write(args, rep)
            return 2
    if want("describe"):
        check_describe(rep, host, ports)
    if want("stt") and any(k.startswith("stt") for k in ports):
        check_stt(rep, app, host, ports, ids, fixtures, rng, allow_speech)
    if want("noise") and all(k in ports for k in ("stt_en", "stt_ar")):
        if allow_speech:
            check_noise(rep, app, host, ports, ids, rng)
        else:
            rep.skip("noise-only -> no text", "live listener keeps transcripts in History; pass --allow-history")
    if want("hint"):
        check_hint(rep, app, host, ports, ids, fixtures, rng, allow_speech)
    if want("tts"):
        check_tts(rep, host, ports, voices)
    if want("format"):
        check_bad_format(rep, host, ports)
    if live:
        for g, label in (("deny", "deny: non-allowlisted client is refused"),
                         ("busy", "busy: over-capacity is refused"), ("lm", "LM proxy smoke")):
            if want(g):
                rep.skip(label, {"deny": "loopback is always allowed on a live listener; tested in throwaway mode",
                                 "busy": "would hold the owner's connections open; tested in throwaway mode",
                                 "lm": "needs the fake LM Studio; tested in throwaway mode"}[g])
    else:
        if want("deny"):
            check_deny(rep, app, host, ports, ids)
        if want("busy"):
            check_capacity(rep, app, host, ports, ids)
        if want("lm"):
            check_lm_proxy(rep, ids, host, args.lm_proxy_port)
    print(rep.table())
    if not live and rep.mirror:
        print("throwaway engines mirror " + ", ".join(f"{k}={v[0]}/{v[1]}" for k, v in rep.mirror.items()))
    _write(args, rep)
    return 1 if rep.failed() else 0


def _write(args, rep) -> None:
    if not args.json:
        return
    text = json.dumps(rep.as_json(), ensure_ascii=False, indent=1)
    if args.json == "-":
        print(text)
    else:
        Path(args.json).write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as e:                                                          # noqa: BLE001 - type only
        print(f"ERROR the test crashed ({type(e).__name__}); not a check result", file=sys.stderr)
        sys.exit(2)
