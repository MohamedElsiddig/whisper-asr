#!/usr/bin/env python3
"""P10 S0b (L1b) route discovery: which LM Studio endpoint actually hears an audio clip.

Stage: `docs/plans/LAPTOP-GUIDE.md` §L1b (WYOMING-PLAN S0b). This file is the spike's LM Studio
transport as well as its discovery driver: `load_sweep.py` and `measure.py` import
`call_attempt`, `classify`, `load_model` and `unload_model` from here, so there is exactly one
place that knows the audio request shapes.

Why a discovery at all: `GET /api/v1/models` exposes `capabilities {vision, trained_for_tool_use}`
for `lfm3-audio-2b` and **no audio flag**, so the only way to learn whether the box can take audio
— and in which shape — is to ask it, and to prove the answer is not invented. That is what the
controls here are for.

Modes:

* `discover` — the ordered attempt list on `--clip` (default clip-02, 5 s English):

  | id | path | audio carried as |
  |---|---|---|
  | a1 | `POST /v1/chat/completions` | `{"type":"input_audio","input_audio":{"data":"<b64>","format":"wav"}}` |
  | a2 | `POST /v1/chat/completions` | same part, `data` = `data:audio/wav;base64,<b64>` |
  | b1 | `POST /v1/chat/completions` | `{"type":"audio_url","audio_url":{"url":"data:audio/wav;base64,<b64>"}}` |
  | c1 | `POST /api/v1/chat` | `input[].content[]` = `{"type":"audio","data_url":"data:…"}` |
  | c2 | `POST /api/v1/chat` | `input[].content[]` = `{"type":"input_audio","input_audio":{…}}` |
  | c3 | `POST /api/v1/chat` | `input[].content[]` = `{"type":"file","file":{"data_url":"data:…"}}` |
  | d1 | `POST /v1/responses` | `input[].content[]` = `{"type":"input_audio","input_audio":{…}}` |
  | e1 | `POST /v1/audio/transcriptions` | multipart file |
  | f1 | `POST /v1/chat/completions` | a WAV behind `image_url` — does the media pipeline decode audio at all |

  `f1` was added after the first pass: "the audio part type is wrong" and "this server has no audio
  decoder" are different findings, and only the second one parks LFM3.

  Every attempt: `temperature 0`, generous `max_tokens` (1024), the fixed system prompt
  "Transcribe the audio verbatim. Output only the transcript.", and **`ttl: 300`** so a JIT-loaded
  model cannot outlive the run.

* `controls` — the audio-ignored proof for one attempt id (`--attempt`): the same request with
  **no audio part** (text-only), and the same request on `--silence` (5 s digital silence).
  A route only counts as working if the audio answer differs from the text-only answer, silence
  does not produce a transcript, and (see `identity`) clip-01 ≠ clip-03.

* `identity` — the same attempt on `--short` (3 s) and `--long` (10 s) of the *same* recording.
  Two different durations returning identical content means the audio was never encoded.

stdout is exactly one JSON object of ids, numbers, enums and short hashes. **Never transcript
text, never an audio file name, never the base URL, never the token**: text leaves this process
only as `chars`, `words`, a `looks` enum and a 12-hex sha256 of the whitespace-collapsed text
(which is exactly what the controls compare). Error bodies are redacted (`data:…` and any URL
removed) before they reach stdout, because a rejected request can echo the payload back.

Residency: `discover` loads `--model` itself only when the box is empty, keeps the returned
`instance_id`, and unloads **by that id** in a `finally`. A model it did not load is never
touched. Before every attempt it re-checks that the only loaded instance is ours and that the
worker's `active` block is still empty; anything else stops the run, unloads ours, and exits 5.

Exit: 0 ran, 2 a clip is missing, 3 LM Studio unusable, 4 the box was not empty when we wanted to
load, 5 foreign activity (job started or foreign instance appeared), 6 no attempt produced text.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request

DEFAULT_MODEL = "lfm3-audio-2b"
DEFAULT_TIMEOUT = 180.0
SYSTEM_PROMPT = "Transcribe the audio verbatim. Output only the transcript."
MAX_TOKENS = 1024
TTL = 300

# The attempt table: id -> (method, path, shape). `shape` is what `_body` builds.
ATTEMPTS: dict[str, tuple[str, str, str]] = {
    "a1": ("POST", "/v1/chat/completions", "chat_input_audio_raw"),
    "a2": ("POST", "/v1/chat/completions", "chat_input_audio_dataurl"),
    "b1": ("POST", "/v1/chat/completions", "chat_audio_url"),
    "c1": ("POST", "/api/v1/chat", "native_audio"),
    "c2": ("POST", "/api/v1/chat", "native_input_audio"),
    "c3": ("POST", "/api/v1/chat", "native_file"),
    "d1": ("POST", "/v1/responses", "responses_input_audio"),
    "e1": ("POST", "/v1/audio/transcriptions", "multipart"),
    # Extra, added after the first pass: the media pipeline itself, not the audio schema. If a
    # WAV behind `image_url` is refused as "not an image", the server has no audio decoder at all
    # — a different finding from "the audio part type is wrong".
    "f1": ("POST", "/v1/chat/completions", "chat_image_url"),
}

REFUSAL_MARKERS = (
    "i cannot",
    "i can't",
    "i can not",
    "i am unable",
    "i'm unable",
    "unable to",
    "cannot transcribe",
    "can't transcribe",
    "no audio",
    "not able to",
    "as an ai",
    "i don't have",
    "i do not have",
    "no speech",
    "didn't receive",
    "did not receive",
    "sorry",
)

ECHO_MARKERS = (
    "transcribe the audio verbatim",
    "output only the transcript",
    "verbatim",
)


def root() -> str:
    value = os.environ.get("LFM3_ROOT", "").rstrip("/")
    if not value:
        raise SystemExit("guard: LFM3_ROOT is required (origin without /v1)")
    return value


def redact(value: object, limit: int = 200) -> str:
    """Drop payload echoes and URLs from an error body before it can reach stdout."""
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    out = []
    index = 0
    lowered = text.lower()
    while index < len(text):
        start = lowered.find("data:", index)
        if start < 0:
            out.append(text[index:])
            break
        end = lowered.find("base64,", start)
        if end < 0:
            out.append(text[index:])
            break
        end += len("base64,")
        while end < len(text) and not text[end].isspace():
            end += 1
        out.append(text[index:start] + "<data>")
        index = end
    joined = "".join(out)
    for scheme in ("http://", "https://"):
        position = joined.find(scheme)
        while position >= 0:
            stop = position
            while stop < len(joined) and not joined[stop].isspace():
                stop += 1
            joined = joined[:position] + "<url>" + joined[stop:]
            position = joined.find(scheme)
    return " ".join(joined.split())[:limit]


def request(method: str, path: str, body: bytes, content_type: str,
            timeout: float = DEFAULT_TIMEOUT) -> tuple[int, object, str]:
    """POST/GET one JSON call. Returns `(status, payload_or_None, error_text_or_empty)`."""
    url = root() + path
    headers = {"Content-Type": content_type, "Accept": "application/json"}
    call = urllib.request.Request(url, data=body if method != "GET" else None,
                                headers=headers, method=method)
    started = time.monotonic()
    try:
        with urllib.request.urlopen(call, timeout=timeout) as response:
            raw = response.read()
            status = response.status
    except urllib.error.HTTPError as error:
        raw = error.read()
        status = error.code
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return 0, None, f"{type(error).__name__}:{time.monotonic() - started:.2f}s"
    try:
        return status, json.loads(raw or b"null"), ""
    except ValueError:
        return status, None, "not_json:" + redact(raw.decode("utf-8", "replace"))


def _b64(path: str) -> str:
    with open(path, "rb") as handle:
        return base64.b64encode(handle.read()).decode("ascii")


def _data_url(path: str) -> str:
    return "data:audio/wav;base64," + _b64(path)


def _content_for(shape: str, clip: str | None, prompt: str) -> list[dict]:
    """The `content` array for a chat-style request; `clip=None` is the text-only control."""
    text = {"type": "text", "text": prompt}
    if clip is None:
        return [text]
    if shape == "chat_input_audio_raw":
        return [text, {"type": "input_audio", "input_audio": {"data": _b64(clip), "format": "wav"}}]
    if shape == "chat_input_audio_dataurl":
        return [text, {"type": "input_audio",
                       "input_audio": {"data": _data_url(clip), "format": "wav"}}]
    if shape == "chat_audio_url":
        return [text, {"type": "audio_url", "audio_url": {"url": _data_url(clip)}}]
    if shape == "native_audio":
        return [text, {"type": "audio", "data_url": _data_url(clip)}]
    if shape == "native_input_audio":
        return [text, {"type": "input_audio",
                       "input_audio": {"data": _b64(clip), "format": "wav"}}]
    if shape == "native_file":
        return [text, {"type": "file", "file": {"data_url": _data_url(clip)}}]
    if shape == "chat_image_url":
        return [text, {"type": "image_url", "image_url": {"url": _data_url(clip)}}]
    if shape == "responses_input_audio":
        return [{"type": "input_text", "text": prompt},
                {"type": "input_audio", "input_audio": {"data": _b64(clip), "format": "wav"}}]
    raise ValueError(f"unknown shape {shape}")


def build(attempt: str, clip: str | None, model: str, prompt: str,
          out_dir: str | None = None) -> tuple[str, str, bytes, str]:
    """Return `(method, path, body, content_type)` for one attempt.

    The body is also written to `out_dir/<attempt>[-<tag>].json|.multipart` when `out_dir` is
    given: scratch only, and it is how a human can re-send the exact request without this script.
    """
    method, path, shape = ATTEMPTS[attempt]
    tag = "text" if clip is None else os.path.splitext(os.path.basename(clip))[0]
    if shape == "multipart":
        if clip is None:
            raise ValueError("the multipart route has no text-only form")
        boundary = "----lfm3spike" + str(int(time.time() * 1000))
        with open(clip, "rb") as handle:
            audio = handle.read()
        parts: list[bytes] = []
        for name, value in (("model", model), ("temperature", "0"), ("ttl", str(TTL)),
                            ("prompt", prompt)):
            parts.append(
                (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
                 f"{value}\r\n").encode())
        parts.append(
            (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; "
             "filename=\"audio.wav\"\r\nContent-Type: audio/wav\r\n\r\n").encode())
        parts.append(audio)
        parts.append(f"\r\n--{boundary}--\r\n".encode())
        body = b"".join(parts)
        content_type = f"multipart/form-data; boundary={boundary}"
        if out_dir:
            with open(os.path.join(out_dir, f"{attempt}-{tag}.multipart"), "wb") as handle:
                handle.write(body)
        return method, path, body, content_type

    content = _content_for(shape, clip, prompt)
    if shape == "responses_input_audio":
        payload: dict = {
            "model": model,
            "ttl": TTL,
            "temperature": 0,
            "max_output_tokens": MAX_TOKENS,
            "instructions": SYSTEM_PROMPT,
            "input": [{"type": "message", "role": "user", "content": content}],
        }
    elif path == "/api/v1/chat":
        # The native REST layer rejects `ttl` ("Unrecognized key(s) in object: 'ttl'", measured):
        # only the OpenAI-compatible layer takes it. A native request therefore relies on the
        # explicit unload in `finally` — do not send a key the box refuses.
        payload = {
            "model": model,
            "temperature": 0,
            "max_output_tokens": MAX_TOKENS,
            "system_prompt": SYSTEM_PROMPT,
            "input": [{"type": "message", "role": "user", "content": content}],
        }
    else:
        payload = {
            "model": model,
            "ttl": TTL,
            "temperature": 0,
            "max_tokens": MAX_TOKENS,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                         {"role": "user", "content": content}],
        }
    body = json.dumps(payload).encode()
    if out_dir:
        with open(os.path.join(out_dir, f"{attempt}-{tag}.json"), "wb") as handle:
            handle.write(body)
    return method, path, body, "application/json"


def extract(payload: object) -> tuple[str, str]:
    """Pull the assistant text out of any of the four response families.

    Returns `(text, shape)` where `shape` names the field that carried it — that string is what
    the Mac's LFM3 engine module should read, so it is reported verbatim (and is not text).
    """
    if not isinstance(payload, dict):
        return "", "none"
    if isinstance(payload.get("text"), str) and payload.get("text").strip():
        return payload["text"], "text"
    if isinstance(payload.get("output_text"), str) and payload["output_text"].strip():
        return payload["output_text"], "output_text"
    choices = payload.get("choices")
    if isinstance(choices, list) and choices:
        first = choices[0] if isinstance(choices[0], dict) else {}
        message = first.get("message") or {}
        content = message.get("content")
        if isinstance(content, str) and content.strip():
            return content, "choices[0].message.content"
        if isinstance(content, list):
            texts = [part.get("text", "") for part in content if isinstance(part, dict)]
            joined = "".join(texts).strip()
            if joined:
                return joined, "choices[0].message.content[]"
        if isinstance(first.get("text"), str) and first["text"].strip():
            return first["text"], "choices[0].text"
    output = payload.get("output")
    if isinstance(output, list):
        for item in output:
            if not isinstance(item, dict) or item.get("type") != "message":
                continue
            content = item.get("content")
            if isinstance(content, str) and content.strip():
                return content, "output[].content"
            if isinstance(content, list):
                texts = [part.get("text", "") for part in content if isinstance(part, dict)]
                joined = "".join(texts).strip()
                if joined:
                    return joined, "output[].content[].text"
    return "", "none"


def normalize(text: str) -> str:
    return " ".join(text.split())


def classify(text: str) -> str:
    """Coarse, deterministic class of an answer without ever reporting the answer."""
    stripped = normalize(text)
    if not stripped:
        return "empty"
    lowered = stripped.lower()
    if any(marker in lowered for marker in ECHO_MARKERS):
        return "echo"
    if any(lowered.startswith(marker) or marker in lowered[:80] for marker in REFUSAL_MARKERS):
        return "refusal"
    letters = sum(char.isalpha() or char.isspace() for char in stripped)
    words = stripped.split()
    distinct = len({word.lower() for word in words})
    if letters / max(len(stripped), 1) < 0.75 or (len(words) > 4 and distinct / len(words) < 0.3):
        return "garbage"
    if len(words) < 2:
        return "garbage"
    return "transcript"


def fingerprint(text: str) -> str:
    return hashlib.sha256(normalize(text).encode()).hexdigest()[:12]


def usage_tokens(payload: object) -> tuple[int | None, int | None]:
    if not isinstance(payload, dict):
        return None, None
    usage = payload.get("usage") or {}
    prompt_tokens = usage.get("prompt_tokens", usage.get("input_tokens"))
    completion = usage.get("completion_tokens", usage.get("output_tokens"))
    return (prompt_tokens if isinstance(prompt_tokens, int) else None,
            completion if isinstance(completion, int) else None)


def call_attempt(attempt: str, clip: str | None, model: str = DEFAULT_MODEL,
                 out_dir: str | None = None, timeout: float = DEFAULT_TIMEOUT) -> dict:
    """Send one attempt and return the id/number/enum-only result dict."""
    method, path, body, content_type = build(attempt, clip, model, SYSTEM_PROMPT, out_dir)
    started = time.monotonic()
    status, payload, error = request(method, path, body, content_type, timeout)
    elapsed_ms = round((time.monotonic() - started) * 1000)
    text, shape = extract(payload) if payload is not None else ("", "none")
    prompt_tokens, completion_tokens = usage_tokens(payload)
    error_type = ""
    if isinstance(payload, dict):
        error_body = payload.get("error")
        if isinstance(error_body, dict):
            error_type = str(error_body.get("type") or error_body.get("code") or "error")
            error = error_body
        elif isinstance(error_body, str):
            # LM Studio's OpenAI-compatible layer answers `{"error": "..."}` with no `type` and
            # sometimes HTTP 200, so the message is the only signal — redacted, never the payload.
            error_type = "error_string"
            error = error_body
    result = {
        "attempt": attempt,
        "status": status,
        "ok_http": 200 <= status < 300,
        "error_type": error_type or ("transport" if status == 0 else ""),
        "error_text": redact(error) if error else "",
        "chars": len(normalize(text)),
        "words": len(normalize(text).split()),
        "looks": classify(text) if 200 <= status < 300 else "empty",
        "shape": shape,
        "sha": fingerprint(text) if text else "",
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "latency_ms": elapsed_ms,
    }
    return result


# --- residency -------------------------------------------------------------------------------


def loaded() -> list[dict[str, str]]:
    status, payload, error = request("GET", "/api/v1/models", b"", "application/json")
    if status != 200 or not isinstance(payload, dict):
        raise RuntimeError(f"models_unreadable:{status or error}")
    found = []
    for model in payload.get("models", []):
        for instance in model.get("loaded_instances") or []:
            found.append({"model": str(model.get("key") or ""),
                          "instance": str(instance.get("id") or "")})
    return found


def load_model(model: str = DEFAULT_MODEL, extra: dict | None = None) -> dict:
    """Load `model` (box must be empty) and return the box's load response (keeps instance_id)."""
    body = {"model": model}
    if extra:
        body.update(extra)
    status, payload, error = request("POST", "/api/v1/models/load", json.dumps(body).encode(),
                                     "application/json")
    if status != 200 or not isinstance(payload, dict):
        raise RuntimeError(f"load_failed:{status}:{redact(error or json.dumps(payload or {}))}")
    instance = payload.get("instance_id") or payload.get("id")
    if not instance:
        raise RuntimeError("load_failed:no_instance_id")
    return payload


def unload_model(instance_id: str) -> bool:
    """Unload exactly `instance_id` — never by model name, never an instance we did not load."""
    if not instance_id:
        return False
    status, payload, error = request("POST", "/api/v1/models/unload",
                                     json.dumps({"instance_id": instance_id}).encode(),
                                     "application/json")
    if status != 200:
        print(f"unload: http {status} {redact(error)}", file=sys.stderr)
        return False
    return True


def worker_busy() -> bool:
    """True when the CUDA worker has something in flight or queued (a job started under us)."""
    token = os.environ.get("WORKER_TOKEN")
    if not token:
        return False
    url = os.environ.get("WORKER_STATS_URL", "http://127.0.0.1:9000").rstrip("/") + "/api/stats"
    try:
        request_obj = urllib.request.Request(url, headers={"X-Worker-Token": token})
        with urllib.request.urlopen(request_obj, timeout=10) as response:
            stats = json.loads(response.read() or b"{}")
    except (OSError, ValueError):
        return True  # cannot prove idle => treat as busy
    return bool(stats.get("active")) or bool(stats.get("queue"))


def foreign_instance(instance_id: str) -> str:
    """`''` when ours is the only loaded instance; otherwise a reason enum."""
    current = loaded()
    others = [entry for entry in current if entry["instance"] != instance_id]
    if others:
        return "foreign_instance"
    if not any(entry["instance"] == instance_id for entry in current):
        return "own_instance_evicted"
    return ""


# --- modes -----------------------------------------------------------------------------------


def mode_discover(args) -> int:
    for clip in (args.clip, args.silence):
        if clip and not os.path.isfile(clip):
            print(json.dumps({"error": "clip_missing", "clip": os.path.basename(clip)}))
            return 2
    if loaded():
        print(json.dumps({"error": "box_not_empty"}))
        return 4
    try:
        load = load_model(args.model)
    except RuntimeError as error:
        print(json.dumps({"error": str(error).split(":")[0], "detail": str(error)[:120]}))
        return 3
    instance = load.get("instance_id") or load.get("id")
    results = []
    status = 0
    report: dict = {"load_seconds": load.get("load_time_seconds"),
                    "box_reported_load_config": bool(load.get("load_config")),
                    "attempts": results}
    try:
        for attempt in args.only or list(ATTEMPTS):
            if worker_busy():
                report["stopped"] = "worker_busy"
                status = 5
                break
            reason = foreign_instance(instance)
            if reason:
                report["stopped"] = reason
                status = 5
                break
            results.append(call_attempt(attempt, args.clip, args.model, args.out))
    finally:
        report["unloaded"] = unload_model(instance)
        report["box_loaded_after"] = len(loaded())
    if status == 0 and not any(entry["looks"] == "transcript" for entry in results):
        status = 6
    report["winner"] = (next((entry["attempt"] for entry in results
                              if entry["looks"] == "transcript"), ""))
    print(json.dumps(report, sort_keys=True))
    return status


def mode_controls(args) -> int:
    for clip in (args.silence,):
        if clip and not os.path.isfile(clip):
            print(json.dumps({"error": "clip_missing", "clip": os.path.basename(clip)}))
            return 2
    if loaded():
        print(json.dumps({"error": "box_not_empty"}))
        return 4
    try:
        load = load_model(args.model)
    except RuntimeError as error:
        print(json.dumps({"error": str(error).split(":")[0], "detail": str(error)[:120]}))
        return 3
    instance = load.get("instance_id") or load.get("id")
    report: dict = {"attempt": args.attempt, "load_seconds": load.get("load_time_seconds")}
    status = 0
    try:
        report["with_audio"] = call_attempt(args.attempt, args.clip, args.model, args.out)
        report["text_only"] = call_attempt(args.attempt, None, args.model, args.out)
        report["silence"] = call_attempt(args.attempt, args.silence, args.model, args.out)
        heard = (report["with_audio"]["looks"] == "transcript"
                 and report["text_only"]["sha"] != report["with_audio"]["sha"]
                 and report["silence"]["looks"] != "transcript")
        report["audio_heard"] = heard
        report["audio_ignored"] = (report["text_only"]["sha"] != ""
                                   and report["text_only"]["sha"] == report["with_audio"]["sha"])
    finally:
        report["unloaded"] = unload_model(instance)
        report["box_loaded_after"] = len(loaded())
    print(json.dumps(report, sort_keys=True))
    return status


def mode_identity(args) -> int:
    for clip in (args.short, args.long):
        if not os.path.isfile(clip):
            print(json.dumps({"error": "clip_missing", "clip": os.path.basename(clip)}))
            return 2
    if loaded():
        print(json.dumps({"error": "box_not_empty"}))
        return 4
    try:
        load = load_model(args.model)
    except RuntimeError as error:
        print(json.dumps({"error": str(error).split(":")[0], "detail": str(error)[:120]}))
        return 3
    instance = load.get("instance_id") or load.get("id")
    report: dict = {"attempt": args.attempt, "load_seconds": load.get("load_time_seconds")}
    try:
        short = call_attempt(args.attempt, args.short, args.model, args.out)
        long = call_attempt(args.attempt, args.long, args.model, args.out)
        report["short"] = short
        report["long"] = long
        report["identical"] = bool(short["sha"]) and short["sha"] == long["sha"]
        report["distinct"] = not report["identical"]
    finally:
        report["unloaded"] = unload_model(instance)
        report["box_loaded_after"] = len(loaded())
    print(json.dumps(report, sort_keys=True))
    return 0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="LM Studio audio-route discovery (L1b)")
    parser.add_argument("--mode", choices=("discover", "controls", "identity"), default="discover")
    parser.add_argument("--attempt", default="", help="attempt id for controls/identity")
    parser.add_argument("--only", nargs="*", choices=tuple(ATTEMPTS), help="subset of attempts")
    parser.add_argument("--clip", default="", help="clip for discover/controls (with audio)")
    parser.add_argument("--silence", default="", help="5 s silence clip")
    parser.add_argument("--short", default="", help="3 s clip for identity")
    parser.add_argument("--long", default="", help="10 s clip for identity")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--out", default="", help="dir for the exact request body files")
    args = parser.parse_args(argv)

    out_dir = os.path.expanduser(args.out) if args.out else os.path.expanduser("~/lfm3-spike/bodies")
    os.makedirs(out_dir, exist_ok=True)
    args.out = out_dir

    try:
        if args.mode == "discover":
            return mode_discover(args)
        if not args.attempt:
            parser.error("--attempt is required for controls/identity")
        if args.mode == "controls":
            return mode_controls(args)
        return mode_identity(args)
    except RuntimeError as error:
        print(json.dumps({"error": str(error).split(":")[0]}))
        return 3


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
