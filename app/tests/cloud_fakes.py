"""Fake Groq and OpenAI speech-to-text servers for the cloud client tests (P6). `httpx.MockTransport` only: no
network, fake keys (`gsk_TEST…`, `sk-test…`). Each one validates the request the way the real API does (bearer key,
multipart fields, file format and size, response_format per model, prompt characters) and answers the documented
response shapes; a violation is recorded in `.violations` and answered 400 so a wrong request fails the test twice.
Shapes are from the 22 Oct 2026 docs fetch; anything uncertain is marked `# verify`."""
import json
import re
from dataclasses import dataclass, field

import httpx

GROQ_KEY = "gsk_TEST0123456789abcdefghijklmnop"
OPENAI_KEY = "sk-test0123456789abcdefghijklmnopqrstuv"

SECRET_TEXT = "FAKE-TRANSCRIPT-DO-NOT-LOG"     # every fake answer carries this; tests assert it never reaches logs


@dataclass
class Req:
    """One parsed transcription request."""
    fields: dict
    filename: str
    content_type: str
    audio: bytes
    headers: dict


@dataclass
class Fail:
    """A scripted answer for the next transcription request."""
    status: int = 500
    body: dict | str | None = None
    headers: dict = field(default_factory=dict)
    exc: Exception | None = None      # raised by the transport instead (timeouts)


def parse_multipart(request: httpx.Request) -> tuple[dict, dict]:
    """(fields, files) of a multipart/form-data request. Repeated fields (`timestamp_granularities[]`) are lists."""
    ctype = request.headers.get("content-type", "")
    m = re.search(r'boundary="?([^";]+)"?', ctype)
    assert ctype.startswith("multipart/form-data") and m, f"not multipart: {ctype}"
    sep = b"--" + m.group(1).encode()
    fields: dict = {}
    files: dict = {}
    for part in request.content.split(sep)[1:]:
        if part.startswith(b"--"):
            break
        head, _, body = part.lstrip(b"\r\n").partition(b"\r\n\r\n")
        body = body[:-2] if body.endswith(b"\r\n") else body
        h = head.decode("utf-8", "replace")
        name = re.search(r'name="([^"]*)"', h).group(1)
        fn = re.search(r'filename="([^"]*)"', h)
        if fn:
            ct = re.search(r"(?i)content-type:\s*([^\r\n]+)", h)
            files[name] = (fn.group(1), ct.group(1) if ct else "", body)
        elif name in fields:
            fields[name] = (fields[name] if isinstance(fields[name], list) else [fields[name]]) + [body.decode()]
        else:
            fields[name] = body.decode()
    return fields, files


def looks_like(audio: bytes, ext: str) -> bool:
    if ext == "flac":
        return audio[:4] == b"fLaC"
    if ext == "mp3":
        return audio[:3] == b"ID3" or (len(audio) > 1 and audio[0] == 0xFF and audio[1] & 0xE0 == 0xE0)
    return False


class FakeCloud:
    """Base fake: subclass sets the provider specifics. `script` is a queue of `Fail`s, one consumed per
    transcription POST; `models_status` scripts GET /models. `duration` is the audio seconds the fake claims
    each piece had (it does not decode the audio)."""
    host = ""
    key = ""
    models: dict = {}                   # model -> {"formats": [...], "segments": bool}
    audio_exts = ("flac", "mp3", "mpeg", "mpga", "m4a", "ogg", "wav", "webm", "mp4")
    max_bytes = 25 * 1024 * 1024
    language_name = "english"

    def __init__(self, duration: float = 10.0, language: str | None = None, max_bytes: int | None = None):
        self.duration = duration
        if language:
            self.language_name = language
        if max_bytes is not None:
            self.max_bytes = max_bytes
        self.requests: list[Req] = []
        self.gets: list[str] = []
        self.violations: list[str] = []
        self.script: list[Fail] = []
        self.models_status = 200
        self.calls = 0
        self.transport = httpx.MockTransport(self._handle)

    # --- provider hooks ---
    def ok_body(self, model: str, fields: dict, duration: float) -> dict:
        raise NotImplementedError

    def error(self, status: int, code: str, message: str) -> dict:
        return {"error": {"message": message, "type": "invalid_request_error", "param": None, "code": code}}

    # --- the server ---
    def _json(self, status: int, body, headers: dict | None = None) -> httpx.Response:
        return httpx.Response(status, json=body, headers=headers or {})

    def _bad(self, msg: str) -> httpx.Response:
        self.violations.append(msg)
        return self._json(400, self.error(400, "invalid_request", msg))

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if request.url.host != self.host:
            return self._bad(f"wrong host {request.url.host}")
        if request.headers.get("authorization") != f"Bearer {self.key}":
            return self._json(401, self.error(401, "invalid_api_key", self.bad_key_message()))
        if request.method == "GET" and request.url.path.endswith("/models"):
            self.gets.append(request.url.path)
            if self.models_status != 200:
                return self._json(self.models_status, self.error(self.models_status, "server_error", "boom"))
            return self._json(200, {"object": "list", "data": [
                {"id": m, "object": "model", "created": 1700000000, "owned_by": self.host} for m in self.models]})
        if request.method == "POST" and request.url.path.endswith("/audio/transcriptions"):
            return self._transcribe(request)
        return self._bad(f"unexpected {request.method} {request.url.path}")

    def bad_key_message(self) -> str:
        return "Invalid API Key"

    def _transcribe(self, request: httpx.Request) -> httpx.Response:
        if self.script:
            f = self.script.pop(0)
            if f.exc is not None:
                raise f.exc
            return httpx.Response(f.status, headers=f.headers,
                                  **({"json": f.body} if isinstance(f.body, (dict, list)) else {"text": f.body or ""}))
        fields, files = parse_multipart(request)
        problem = self.validate(fields, files)
        if problem:
            return self._bad(problem)
        name, ctype, audio = files["file"]
        self.requests.append(Req(fields, name, ctype, audio, dict(request.headers)))
        return self._json(200, self.ok_body(fields["model"], fields, self.duration))

    def validate(self, fields: dict, files: dict) -> str | None:
        if "file" not in files:
            return "missing file"
        name, _ctype, audio = files["file"]
        ext = name.rsplit(".", 1)[-1].lower()
        if ext not in self.audio_exts:
            return f"unsupported file type .{ext}"
        if ext in ("flac", "mp3") and not looks_like(audio, ext):
            return f"the file is not a valid .{ext}"
        if len(audio) > self.max_bytes:
            return "too large"        # real servers answer 413; the 413 test scripts that explicitly
        model = fields.get("model")
        if model not in self.models:
            return f"model {model} does not exist"
        spec = self.models[model]
        fmt = fields.get("response_format", "json")
        if fmt not in spec["formats"]:
            return f"response_format {fmt} is not supported with {model}"
        if "timestamp_granularities[]" in fields and fmt != "verbose_json":
            return "timestamp_granularities requires response_format verbose_json"
        gran = fields.get("timestamp_granularities[]")
        if gran is not None and any(g not in ("segment", "word") for g in (gran if isinstance(gran, list) else [gran])):
            return "bad timestamp_granularities"
        if "language" in fields and not re.fullmatch(r"[a-z]{2,3}", fields["language"]):
            return "language must be an ISO-639-1 code"
        prompt = fields.get("prompt")
        if prompt is not None and (re.search(r"[<>\r\n]", prompt) or len(prompt) > 600):
            return "invalid prompt"
        extra = set(fields) - {"model", "response_format", "language", "prompt", "temperature",
                               "timestamp_granularities[]"}
        return f"unknown fields {sorted(extra)}" if extra else None

    # --- helpers for the tests ---
    @staticmethod
    def segments(duration: float) -> list[dict]:
        half = round(duration / 2, 2)
        return [{"id": i, "seek": 0, "start": s, "end": e, "text": f" {SECRET_TEXT} {i}", "tokens": [1, 2],
                 "temperature": 0.0, "avg_logprob": -0.2, "compression_ratio": 1.1, "no_speech_prob": 0.01}
                for i, (s, e) in enumerate([(0.0, half), (half, round(duration, 2))])]


class FakeGroq(FakeCloud):
    host = "api.groq.com"
    key = GROQ_KEY
    models = {"whisper-large-v3-turbo": {"formats": ["json", "verbose_json", "text"], "segments": True},
              "whisper-large-v3": {"formats": ["json", "verbose_json", "text"], "segments": True},
              "llama-3.3-70b-versatile": {"formats": [], "segments": False}}
    max_bytes = 25 * 1024 * 1024

    def ok_body(self, model, fields, duration):
        text = f"{SECRET_TEXT} 0 {SECRET_TEXT} 1"
        if fields.get("response_format") == "verbose_json":
            return {"task": "transcribe", "language": self.language_name, "duration": duration, "text": text,
                    "segments": self.segments(duration), "x_groq": {"id": "req_01fake"}}
        return {"text": text, "x_groq": {"id": "req_01fake"}}


class FakeOpenAI(FakeCloud):
    host = "api.openai.com"
    key = OPENAI_KEY
    models = {"whisper-1": {"formats": ["json", "text", "srt", "verbose_json", "vtt"], "segments": True},
              "gpt-4o-transcribe": {"formats": ["json", "text"], "segments": False},       # json/text only (verify)
              "gpt-4o-mini-transcribe": {"formats": ["json", "text"], "segments": False},
              "gpt-4o": {"formats": [], "segments": False}}

    def bad_key_message(self) -> str:
        return "Incorrect API key provided: sk-test***************************************stuv. You can find " \
               "your API key at https://platform.openai.com/account/api-keys."

    def ok_body(self, model, fields, duration):
        text = f"{SECRET_TEXT} {model}"
        if fields.get("response_format") == "verbose_json":
            return {"task": "transcribe", "language": self.language_name, "duration": duration, "text": text,
                    "segments": self.segments(duration)}
        return {"text": text, "usage": {"type": "tokens", "input_tokens": 120, "output_tokens": 20,
                                        "total_tokens": 140,
                                        "input_token_details": {"text_tokens": 0, "audio_tokens": 120}}}  # verify


def groq_429(retry_after: str = "2") -> Fail:
    return Fail(429, {"error": {"message": "Rate limit reached for model `whisper-large-v3-turbo` in organization "
                                           "`org_x` service tier `on_demand` on seconds of audio per hour (ASPH)",
                                "type": "seconds", "code": "rate_limit_exceeded"}},
                {"retry-after": retry_after, "x-ratelimit-reset-requests": "2m59.56s"})


def openai_quota() -> Fail:
    return Fail(429, {"error": {"message": "You exceeded your current quota, please check your plan and billing "
                                           "details.", "type": "insufficient_quota", "param": None,
                                "code": "insufficient_quota"}})


def too_large() -> Fail:
    return Fail(413, {"error": {"message": "Request Entity Too Large", "type": "invalid_request_error",
                                "code": "request_entity_too_large"}})


def server_error(status: int = 503) -> Fail:
    return Fail(status, {"error": {"message": "The server had an error while processing your request.",
                                   "type": "server_error", "param": None, "code": None}})


def timeout() -> Fail:
    return Fail(exc=httpx.ReadTimeout("read timed out"))


def dumps(o) -> str:
    return json.dumps(o)
