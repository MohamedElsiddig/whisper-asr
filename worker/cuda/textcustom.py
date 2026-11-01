"""Custom clean-up / translation models from Hugging Face (#49, owner-approved 2026-10-26).

The built-in registry (`textmodels.MODELS`, #47) is whatever the image ships. This module is the other
source of rows: the GGUF files the owner adds himself, from a **public Hugging Face repository**. One
adapter only — ModelScope is drawn in the console as `Coming soon` and has no code here.

What is guaranteed, in the owner's order (49a-49g):

  - **A repository, never a file URL** (49b). `owner/name`, `https://huggingface.co/owner/name` and
    `.../owner/name/tree/<rev>` are accepted; `/resolve/...`, `/blob/...` and anything ending in `.gguf`
    are refused with their own sentence, and so is any other host. Nothing the caller types is ever
    fetched: every URL is built here from the parsed `owner/name` (plus Hugging Face's own CDN redirect,
    whose host is checked before it is followed).
  - **Pinned at add time** (49f). `main` (or the named branch/tag) is resolved to a commit sha once; the
    entry, the download URL and the id (`custom-<slug>-<sha256[:8]>`) all use that sha, so a later push
    cannot change what this machine runs. A stored entry without a plausible commit sha is ignored.
  - **Verified before it is used.** The file streams into `<name>.part`, its size and sha256 are checked
    against the Hub's own numbers, and only then is it renamed into place. A file the Hub publishes no
    sha256 for is refused (`no_sha`) rather than trusted.
  - **Licence required** (49c). A repository that names no licence cannot be added; `other` plus a
    `license_name` is allowed through the required tick.
  - **Caps in one place** (49d): 12 GiB per file, 24 GiB for all custom models, 5 models, each
    env-overridable (`TEXT_CUSTOM_MAX_FILE_MB`, `TEXT_CUSTOM_TOTAL_MB`, `TEXT_CUSTOM_MAX_MODELS`). The
    caps are re-checked **inside** the store lock, so two adds at the same moment cannot both pass.
  - **Two removals, two meanings** (49e): `Remove from disk` is the shipped `DELETE /text/model` (it deletes
    the folder and keeps this entry); `remove_from_list()` drops the entry and refuses while the model is in
    memory, downloading, or still on disk.
  - **No invented peak** (49c). llama.cpp's KV cost is not derivable for every architecture (a hybrid SSM
    model has no simple formula), so a custom row publishes `vram_unknown`/`vram_estimated` and no
    `peak_mb`/`need_mb`/`kv_mb`. Its `min_total_mb` is the file's own size — a lower bound the card's band
    gate can honestly use — and a context change is answered with "can't be checked", never a made-up 507.

The store is `custom.json` in `textmodels.root()` — versioned, written under a lock to a temp file, fsynced
and `os.replace`d, with unknown keys preserved. Every mutation is one locked read → mutate → re-check →
write (`_update`), so concurrent requests cannot lose an entry or overshoot a cap. A corrupt file is logged
and read as "no custom models" (never a 500 on `/health`). Entry ids are also directory names, so an id that
does not match `^custom-[a-z0-9._-]{1,48}-[0-9a-f]{8}$`, or a file name that is not a safe relative `.gguf`
path (`valid_file_name`), is ignored on read.

## The architecture table

`SUPPORTED_ARCHITECTURES` is the `LLM_ARCH_NAMES` table of the **llama.cpp 0.25.3 / lib 0.5.0** build inside
`whisper-asr-api:local` as it was before L13 (`Dockerfile.api` then built it from `llama-cpp-python==0.3.36`). It was
read from that image's `llama_cpp/lib/libllama.so`, where the arch literals are stored as one contiguous run of
null-terminated strings (between `unknown` and `general.type`); that run holds 148 of them. Five more
(`bert`, `glm4`, `qwen`, `qwen2`, `rwkv7`) are **not** in that run because the linker folded each literal
into the tail of a longer string (e.g. `qwen2` into `_ZTS22llama_model_rwkv6qwen2`) — they are listed in
`MERGED_ARCHITECTURES` and verified by `tests/test_textcustom.py`, which re-derives the whole table from the
installed library (and skips when the library is absent). `TEXT_SUPPORTED_ARCHES` replaces the table.

The table is the cheap pre-download check; the authoritative one is `probe_load()`, which asks **this
worker's own llama.cpp** (its `llama-server`, started CPU-only on the file, L13) in a child process (bounded by
`PROBE_TIMEOUT_S`), so a GGUF the library rejects can never abort the worker itself. The child reports its
own verdict: ready = loaded, exited while loading = refused, no binary / cannot start / not ready in time = no
answer, and a **timeout is no answer at all**: it never
deletes a verified download and never claims support either way. It runs at the **end of a custom download**
(the first moment the bytes exist on this machine) and a definite refusal removes the unusable file, records
`load_refused` on the entry (with the arch and whether this table knew it) and puts the sentence in the
download row, so a `Retry` cannot turn into a loop. A refusal recorded against a table that *lacked* the
architecture is ignored once a newer worker supports it: the row becomes retryable and the next successful
probe clears the record.

## The network

One class, `Http`, and two bounded calls. A `requests.Session` with `trust_env=False` (no proxy, no
`.netrc`), an explicit redirect loop of at most `MAX_REDIRECTS` hops that calls `_check_host` on **every**
`Location` before it is fetched, `Accept-Encoding: identity` (a compressed body would break GGUF byte
offsets), a hard cap on a JSON body (`MAX_JSON_BYTES`) and a ranged read that only accepts `206` with a
`Content-Range` starting at the requested offset. Every URL is built here from the parsed repository.
"""
import json
import logging
import os
import re
import shutil
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, urljoin, urlparse

import textmodels

log = logging.getLogger("asr-api.textcustom")

MB = textmodels.MB

HUB = "https://huggingface.co"
API = HUB + "/api"

# ----------------------------------------------------------------------------------------------- copy
# Verbatim from the approved spec (`design/whisper-ui/mockups/p49-custom-models.md` §5, §6) and the
# architect's plan. The console renders these sentences; nothing here is reworded.
FILE_URL = "That's a file link. Open the repository page and paste its address instead."
HOST_REFUSED = "That link isn't on huggingface.co — paste an owner/name or a huggingface.co address."
BAD_REPO = "That isn't a repository id. Use owner/name, like unsloth/Qwen3.5-4B-GGUF."
NO_REPO = ("Hugging Face has no public {repo} — it may not exist, be private, or need signing in, "
           "which this worker doesn't do.")
NO_GGUF = "That repository has no GGUF files."
UNREACHABLE = "Hugging Face didn't answer — check this machine's connection."
TOO_BIG = "Too big for one file — the limit is {gb}."
SPLIT = "Split (multi-part) GGUFs aren't supported yet — pick a single-file quant."
NO_SHA = "Hugging Face doesn't publish a checksum for this file, so it can't be verified."
NOT_MODEL = "That file is a vision projector, not a text model — pick the model's own GGUF."
NOT_TEXT_MODEL = "That file isn't a text model — pick the model's own GGUF."
NO_ARCH = "This worker's llama.cpp does not support {arch} — update the worker."
NO_LICENCE = "Hugging Face doesn't name a licence for this repository, so the model can't be added."
TICK = "Tick the licence box to add this model."
FILE_GONE = "That file is not in the repository at this revision any more. Open the repository again."
CAP_MODELS = "You can add up to {n} custom {model} — remove one first."
CAP_BYTES = "Custom models are using {used} of {total} — remove one to add another."
VOLUME = "Custom models need a writable worker volume — check TEXT_MODELS_DIR."
BUSY = "Wait for the download to finish."
IN_MEMORY = "In memory — unload it to remove it."
ON_DISK = "Remove it from disk first."

# New copy for #49 (not in the approved mockup; listed for the owner's sign-off, 2026-10-28):
#   - a file this worker's llama.cpp refused, when the header did not name an architecture (W5). It must
#     never name the file stem as if it were an architecture.
LOAD_FAILED = "This worker's llama.cpp could not load {file} — try another quant, or update the worker."
#   - a context change for a model whose memory use is unknown (W3): a 409 "can't be checked", never a
#     fabricated 507. `CONTEXT_UNKNOWN_CODE` is in the body so the app can tell this apart from a busy
#     worker (which carries `busy: true` and no code) and keep the owner's choice.
CONTEXT_UNKNOWN = ("This model's memory use isn't known, so the context can't be checked against this "
                   "card.")
CONTEXT_UNKNOWN_CODE = "context_unknown"
#   - `inspect`'s `warnings[]` (S4): factual, not shown in the approved mockup.
WARN_HEADER = ("The GGUF header of {n} file(s) could not be read, so their architecture and context are "
               "unknown.")
WARN_LIMIT = "Only the first {n} GGUF files were read."

# ----------------------------------------------------------------------------------------------- caps
MAX_FILE_MB = 12 * 1024      # 12 GiB per file (49d)
TOTAL_MB = 24 * 1024         # 24 GiB for every custom model together
MAX_MODELS = 5               # entries in the list, downloaded or not

# How much work `inspect` does: at most this many GGUF headers (4 at a time, 5 s each). A repo with more
# files than this still lists them all; only the last ones keep `header_read: false`.
MAX_HEADER_READS = 12
HEADER_WORKERS = 4
HEADER_TIMEOUT_S = 5
DEFAULT_HEADER_BUDGET = 2 * 1024 * 1024     # never fetch more than this to read one header
MAX_JSON_BYTES = 12 * 1024 * 1024           # a bounded Hub answer (a repo with thousands of files)
MAX_REDIRECTS = 5
MAX_FILE_NAME_BYTES = 200

# A vocab-only load probe: fast for a healthy file, bounded for a broken one.
PROBE_TIMEOUT_S = 30

STORE_NAME = "custom.json"
STORE_VERSION = 1
ID_RE = re.compile(r"^custom-[a-z0-9._-]{1,48}-[0-9a-f]{8}$")
REVISION_RE = re.compile(r"^[0-9a-f]{40,64}$")

# `LLM_ARCH_NAMES` of the llama.cpp 0.25.3 / lib 0.5.0 build inside this image (see the module docstring):
# the 148 literals stored contiguously in `libllama.so`, plus the five whose literal the linker folded into
# the tail of a longer string. `tests/test_textcustom.py` re-derives this from the installed library.
SUPPORTED_ARCHITECTURES: tuple[str, ...] = (
    "clip", "llama", "llama4", "deci", "falcon", "grok", "gpt2", "gptj", "gptneox", "mpt", "baichuan",
    "starcoder", "refact", "modern-bert", "nomic-bert", "nomic-bert-moe", "neo-bert", "jina-bert-v2",
    "jina-bert-v3", "eurobert", "bloom", "stablelm", "qwen2moe", "qwen2vl", "qwen3", "qwen3moe",
    "qwen3next", "qwen3vl", "qwen3vlmoe", "qwen35", "qwen35moe", "qwen4exp", "phi2", "phi3", "phimoe",
    "plamo", "plamo2", "plamo3", "codeshell", "orion", "internlm2", "minicpm", "minicpm3", "gemma",
    "gemma2", "gemma3", "gemma3n", "gemma4", "gemma4-assistant", "gemma-embedding", "starcoder2", "mamba",
    "mamba2", "maple", "jamba", "falcon-h1", "xverse", "command-r", "cohere2", "cohere2moe", "dbrx",
    "olmo", "olmo2", "olmoe", "muse-glimmer", "openelm", "arctic", "deepseek", "deepseek2",
    "deepseek2-ocr", "deepseek32", "deepseek4", "chatglm", "glm4moe", "glm-dsa", "bitnet", "t5",
    "t5encoder", "jais", "jais2", "nemotron", "nemotron_h", "nemotron_h_moe", "exaone", "exaone4",
    "exaone-moe", "rwkv6", "rwkv6qwen2", "arwkv7", "granite", "granitemoe", "granitehybrid",
    "graniteswitch", "granite_swa", "chameleon", "wavtokenizer-dec", "plm", "bailingmoe", "bailingmoe2",
    "bailingmoe3", "dots1", "dots3note", "arcee", "afmoe", "laguna", "ernie4_5", "ernie4_5-moe",
    "hunyuan-moe", "hunyuan-dense", "hunyuan_vl", "hy_v3", "hy_v4", "smollm3", "gpt-oss", "lfm2", "lfm2moe",
    "dream", "smallthinker", "llada", "llada-moe", "seed_oss", "grovemoe", "apertus", "minimax-01",
    "hrm_text", "minimax-m2", "minimax-m3", "cogvlm", "rnd1", "pangu-embedded", "mistral3", "eagle3",
    "dflash", "mistral4", "paddleocr", "mimo2", "step35", "spark2_5", "llama-embed", "maincoder",
    "kimi-linear", "kimi-k3", "glm5-next", "talkie", "mellum", "nanbeige", "qwen3tts", "pockettts",
    # folded into longer strings by the linker — absent from the contiguous run, verified by the test
    "bert", "glm4", "qwen", "qwen2", "rwkv7",
)
MERGED_ARCHITECTURES: tuple[str, ...] = ("bert", "glm4", "qwen", "qwen2", "rwkv7")

# Hosts this module may talk to. Every URL is built here, but Hugging Face answers a `resolve/` request
# with a redirect to its CDN (`cdn-lfs.huggingface.co`, `*.hf.co`, the Xet bridge), and that redirect is
# followed — each hop checked before it is fetched.
ALLOWED_HOST_SUFFIXES = (".huggingface.co", ".hf.co")
HUB_HOSTS = ("huggingface.co", "www.huggingface.co")
_REDIRECTS = (301, 302, 303, 307, 308)


class CustomError(Exception):
    """A refusal with the HTTP status and machine-readable code the route answers.

    `message` is what the console shows (the approved sentence for everything the owner can hit);
    `code` is what a client branches on (`file_url`, `host`, `bad_repo`, `no_repo`, `no_gguf`,
    `unreachable`, `no_licence`, `licence_ack`, `file_gone`, `cap_file`, `cap_models`, `cap_bytes`,
    `split`, `no_sha`, `arch`, `volume`, `not_custom`), never copy.
    """

    def __init__(self, status_code: int, message: str, code: str):
        self.status_code = int(status_code)
        self.message = message
        self.code = code
        super().__init__(message)


class LoadRefused(CustomError):
    """This worker's llama.cpp refuses the downloaded GGUF (the message is the card's own sentence)."""

    def __init__(self, message: str, detail: str = ""):
        super().__init__(422, message, "arch")
        self.detail = detail


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ----------------------------------------------------------------------------------------------- limits


_warned: set[tuple[str, str]] = set()


def _env_int(name: str, default: int) -> int:
    """A positive integer override, warned about once and ignored when it is nonsense (never raises)."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(float(raw))
    except (TypeError, ValueError):
        value = 0
    if value <= 0:
        if (name, raw) not in _warned:
            _warned.add((name, raw))
            log.warning("%s=%r is not a positive number; using %d", name, raw, default)
        return default
    return value


def caps() -> dict:
    """The caps in force, after the `TEXT_CUSTOM_*` overrides."""
    return {
        "max_file_mb": _env_int("TEXT_CUSTOM_MAX_FILE_MB", MAX_FILE_MB),
        "total_mb": _env_int("TEXT_CUSTOM_TOTAL_MB", TOTAL_MB),
        "max_models": _env_int("TEXT_CUSTOM_MAX_MODELS", MAX_MODELS),
    }


def _cap_size(value_mb) -> str:
    """A cap in the approved sentences' own units (`12 GB`), honest for a small one (`1 MB`, `1.5 GB`).

    A whole number of GB keeps the approved wording exactly (`12 GB`, `24 GB`); below one GB, or between
    two whole GB, the number is printed as it is rather than rounded to `0 GB`/`2 GB` (D1).
    """
    value = float(value_mb)
    if value < 1024:
        return f"{value:.0f} MB"
    gb = value / 1024
    return f"{int(gb)} GB" if gb == int(gb) else f"{gb:.1f} GB"


def _models_word(count) -> str:
    """`1 custom model`, `5 custom models`: the approved sentence, singular when there is one (D4)."""
    return "model" if int(count) == 1 else "models"


def supported_architectures() -> set[str]:
    """The architecture names this worker can load (`TEXT_SUPPORTED_ARCHES` replaces the table)."""
    raw = os.environ.get("TEXT_SUPPORTED_ARCHES")
    names = SUPPORTED_ARCHITECTURES
    if raw and raw.strip():
        names = tuple(part.strip().lower() for part in raw.split(",") if part.strip())
    return {name.lower() for name in names}


def arch_supported(arch) -> bool:
    """Is this `general.architecture` one the vendored llama.cpp knows? Unknown arch is True (no claim)."""
    if not arch:
        return True
    return str(arch).strip().lower() in supported_architectures()


# ----------------------------------------------------------------------------------------------- names


def valid_file_name(name) -> bool:
    """A remote file name that is safe to use as a path under the model's own folder (W6).

    Must be a relative, `/`-separated `.gguf` path: no leading `/`, no `.`/`..` segment, no backslash, no
    control character, at most `MAX_FILE_NAME_BYTES` bytes. Sub-directories are allowed (a repository may
    put its quants in `Q4_K_M/`), because the download keeps the same layout under the model folder.
    """
    if not isinstance(name, str) or not name:
        return False
    if len(name.encode("utf-8", "replace")) > MAX_FILE_NAME_BYTES:
        return False
    if name.startswith("/") or name.endswith("/") or "\\" in name:
        return False
    if any(ord(char) < 32 or ord(char) == 127 for char in name):
        return False
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return False
    return parts[-1].lower().endswith(".gguf")


# ----------------------------------------------------------------------------------------------- repo


def _file_url(segments: list[str]) -> bool:
    """A link that points at a file rather than a repository (`/resolve/…`, `/blob/…`, `*.gguf`)."""
    if segments and segments[-1].lower().endswith(".gguf"):
        return True
    markers = {seg.lower() for seg in segments[2:]}
    return bool(markers & {"resolve", "blob", "raw"})


def _bad_segment(value: str) -> bool:
    return (not value or value in (".", "..") or value.startswith(".") or ".." in value
            or len(value) > 96 or not re.fullmatch(r"[\w.-]+", value))


def parse_repo(value) -> tuple[str, str | None]:
    """`owner/name`, a huggingface.co address, or `…/tree/<rev>` -> `(repo, revision | None)`.

    Raises `CustomError` with the approved sentence: a file link (`file_url`), another host (`host`) or
    something that is not a repository id (`bad_repo`). Nothing here fetches anything.
    """
    if not isinstance(value, str) or not value.strip():
        raise CustomError(422, BAD_REPO, "bad_repo")
    raw = value.strip()
    raw = raw.split("?", 1)[0].split("#", 1)[0].strip().rstrip("/")
    if not raw:
        raise CustomError(422, BAD_REPO, "bad_repo")
    if "://" in raw:
        scheme, rest = raw.split("://", 1)
        if scheme.strip().lower() not in ("http", "https"):
            raise CustomError(422, HOST_REFUSED, "host")
        host = rest.split("/", 1)[0].split("@")[-1].split(":", 1)[0].strip().lower()
        if host not in HUB_HOSTS:
            raise CustomError(422, HOST_REFUSED, "host")
        path = rest.split("/", 1)[1] if "/" in rest else ""
        segments = [seg for seg in path.split("/") if seg]
    else:
        segments = [seg for seg in raw.split("/") if seg]
        if segments and segments[0].strip().lower() in HUB_HOSTS:
            segments = segments[1:]
    if _file_url(segments):
        raise CustomError(422, FILE_URL, "file_url")
    revision = None
    if len(segments) >= 4 and segments[2].lower() == "tree":
        revision = "/".join(segments[3:])
        segments = segments[:2]
    if len(segments) != 2 or any(_bad_segment(seg) for seg in segments):
        raise CustomError(422, BAD_REPO, "bad_repo")
    owner, name = segments
    if name.lower().endswith(".git"):
        name = name[:-4]
        if not name:
            raise CustomError(422, BAD_REPO, "bad_repo")
    if revision is not None:
        revision = _validate_revision(revision)
    return f"{owner}/{name}", revision


def _validate_revision(value: str) -> str:
    """A branch, tag or commit: refused when it could escape or carry a query/path trick."""
    rev = str(value).strip().rstrip("/")
    if (not rev or len(rev) > 200 or rev.startswith("-") or ".." in rev or rev.startswith("/")
            or not re.fullmatch(r"[\w./-]+", rev)):
        # No approved sentence exists for a bad revision; the repo sentence is the one refusal the console
        # already knows how to show (documented deviation, 2026-10-28).
        raise CustomError(422, BAD_REPO, "bad_repo")
    return rev


def _target(repo, revision, source) -> tuple[str, str]:
    """The validated `(repo, revision)` for an `inspect`/`add` body: `hf` only, `main` by default."""
    if source not in (None, "", "hf"):
        raise CustomError(400, f"unsupported source: {source!r}; only 'hf' is available", "source")
    name, rev = parse_repo(repo)
    if revision not in (None, ""):
        rev = _validate_revision(str(revision))
    return name, rev or "main"


# ----------------------------------------------------------------------------------------------- http


def _check_host(url: str) -> None:
    """Refuse a URL that left huggingface.co for somewhere else (the CDN suffixes are allowed)."""
    host = str(url).split("://", 1)[-1].split("/", 1)[0].split("@")[-1].split(":", 1)[0].lower()
    if host in HUB_HOSTS or host.endswith(ALLOWED_HOST_SUFFIXES):
        return
    raise OSError(f"refusing to fetch {host}")


def _encoding(response) -> str:
    return str(response.headers.get("Content-Encoding") or "").strip().lower()


class Http:
    """The only network surface: two bounded calls. Tests replace the module-level `HTTP`.

    `trust_env=False` on the session (no proxy or `.netrc` surprise), redirects followed by hand so every
    hop's host is checked **before** it is fetched, `Accept-Encoding: identity` so a body is never a
    compressed stream whose bytes are not the file's bytes, a JSON cap, and a ranged read that only
    accepts `206` + a `Content-Range` starting at the requested offset.
    """

    def __init__(self, timeout=(5, 20), range_timeout=(5, HEADER_TIMEOUT_S), max_json=MAX_JSON_BYTES,
                 max_redirects=MAX_REDIRECTS):
        self.timeout = timeout
        self.range_timeout = range_timeout
        self.max_json = int(max_json)
        self.max_redirects = max(0, int(max_redirects))

    def _open(self, url: str, headers: dict, stream: bool, timeout):
        """`(session, response)` for one logical GET, following at most `max_redirects` checked hops."""
        import requests
        session = requests.Session()
        session.trust_env = False                  # no proxy, no .netrc, no CA bundle from the env
        current = url
        for _hop in range(self.max_redirects + 1):
            _check_host(current)                   # before the request, so a bad hop is never fetched
            response = session.get(current, headers=headers, stream=stream,
                                   timeout=timeout or self.timeout, allow_redirects=False)
            location = response.headers.get("Location") if response.status_code in _REDIRECTS else None
            if not location:
                return session, response
            response.close()
            current = urljoin(current, location)
        session.close()
        raise OSError(f"more than {self.max_redirects} redirects")

    def get_json(self, url: str):
        """`(status, payload)`; a transport error is the caller's to map (`CustomError` 502)."""
        session, response = self._open(url, {"Accept": "application/json",
                                             "Accept-Encoding": "identity"},
                                       stream=True, timeout=self.timeout)
        try:
            status = int(response.status_code)
            if _encoding(response) not in ("", "identity"):
                raise OSError("the answer is compressed")
            body = bytearray()
            for chunk in response.iter_content(64 * 1024):
                if not chunk:
                    continue
                body += chunk
                if len(body) > self.max_json:
                    raise OSError(f"the answer is larger than {self.max_json} bytes")
            payload = None
            if status < 400 and body:
                try:
                    payload = json.loads(bytes(body).decode("utf-8"))
                except ValueError:
                    payload = None
            return status, payload
        finally:
            response.close()
            session.close()

    def get_range(self, url: str, start: int, length: int) -> bytes:
        """At most `length` bytes from `start`; only a `206` that really starts at `start` is accepted."""
        if length <= 0:
            return b""
        start = int(start)
        headers = {"Range": f"bytes={start}-{start + int(length) - 1}",
                   "Accept-Encoding": "identity"}
        session, response = self._open(url, headers, stream=True, timeout=self.range_timeout)
        try:
            if int(response.status_code) != 206:
                raise OSError(f"expected a partial answer, got {response.status_code}")
            if _encoding(response) not in ("", "identity"):
                raise OSError("the partial answer is compressed")
            match = re.match(r"\s*bytes\s+(\d+)-", str(response.headers.get("Content-Range") or ""))
            if not match or int(match.group(1)) != start:
                raise OSError("the partial answer does not start where it was asked to")
            out = bytearray()
            for chunk in response.iter_content(64 * 1024):
                if not chunk:
                    continue
                out += chunk
                if len(out) >= length:
                    break
            return bytes(out[:length])
        finally:
            response.close()
            session.close()


HTTP = Http()


def _api(path: str) -> str:
    return f"{API}/{path}"


def _resolve_url(repo: str, revision: str, name: str) -> str:
    return f"{HUB}/{quote(repo, safe='/')}/resolve/{quote(str(revision), safe='')}/{quote(name)}"


def _text(value) -> str:
    """A Hub metadata field as text: only a string counts (`cardData.license` may be a dict, S3)."""
    return value.strip() if isinstance(value, str) else ""


def _licence(payload: dict) -> dict:
    """The Hub's licence fields: `{id, name, url, named}` (`named` is what the tick requires, 49c).

    `cardData.license` is normally a string but a model card may hold a dict; anything that is not text is
    treated as "no claim" rather than stringified into a licence id (S3). The URL is only kept when it is an
    `http(s)` address (W10) — a `javascript:`/`file:` link must never reach the console.
    """
    card = payload.get("cardData") if isinstance(payload.get("cardData"), dict) else {}
    lic_id = _text(card.get("license"))
    lic_name = _text(card.get("license_name"))
    lic_url = _text(card.get("license_link"))
    if not lic_id:
        # The Hub also indexes a licence as a tag (`license:apache-2.0`), which is how a repo without a
        # model card still names one. Anything else is "no licence named".
        for tag in payload.get("tags") or ():
            text = str(tag)
            if text.lower().startswith("license:"):
                lic_id = text.split(":", 1)[1].strip()
                break
    if lic_id.lower() == "unknown":
        lic_id = ""
    if lic_url and urlparse(lic_url).scheme.lower() not in ("http", "https"):
        log.warning("ignoring a non-http licence link (%s)", urlparse(lic_url).scheme or "no scheme")
        lic_url = ""
    return {"id": lic_id or None, "name": lic_name or None, "url": lic_url or None,
            "named": bool(lic_id or lic_name)}


def hf_meta(repo: str, revision: str) -> dict:
    """`{sha, licence, gguf}` for one repository revision. 401/403/404 are one 404 (HF cannot be asked
    which of the three it is), everything else is the unreachable sentence."""
    url = _api(f"models/{quote(repo, safe='/')}/revision/{quote(str(revision), safe='')}")
    try:
        status, payload = HTTP.get_json(url)
    except Exception as exc:  # noqa: BLE001 - a network failure is one honest answer
        log.warning("hugging face did not answer %s: %s", url, exc)
        raise CustomError(502, UNREACHABLE, "unreachable") from exc
    if status in (401, 403, 404):
        raise CustomError(404, NO_REPO.format(repo=repo), "no_repo")
    if status >= 400 or not isinstance(payload, dict) or not payload.get("sha"):
        log.warning("hugging face answered %s for %s", status, url)
        raise CustomError(502, UNREACHABLE, "unreachable")
    sha = str(payload["sha"])
    if not REVISION_RE.match(sha):
        # A commit sha is what every entry is pinned to; a malformed one would be written and then silently
        # dropped by `entries()` (an invisible entry and a 200-with-warning), so it is refused here.
        log.warning("hugging face answered a malformed sha (%r) for %s", sha[:64], url)
        raise CustomError(502, UNREACHABLE, "unreachable")
    gguf = payload.get("gguf") if isinstance(payload.get("gguf"), dict) else {}
    return {"sha": sha, "licence": _licence(payload), "gguf": gguf}


# ----------------------------------------------------------------------------------------------- tree

_SHARD_RE = re.compile(r"^(?P<stem>.+)-(?P<index>\d{5})-of-(?P<total>\d{5})\.gguf$", re.IGNORECASE)
_QUANT_RE = re.compile(
    r"(?:^|[-_.])(BF16|BF8_0|F16|F32|FP16|FP32|MXFP4|TQ1_0|TQ2_0|IQ\d+(?:[_A-Z0-9]+)?"
    r"|Q\d+(?:[_A-Z0-9]+)?)(?:$|[-_.])", re.IGNORECASE)


def quant_of(name: str) -> str:
    """The quant chip from a file name (`Qwen3.5-4B-Q4_K_M.gguf` -> `Q4_K_M`), or `""`."""
    matches = _QUANT_RE.findall(Path(name).stem)
    return str(matches[-1]).upper() if matches else ""


def hf_tree(repo: str, revision: str) -> list[dict]:
    """Every GGUF in the revision as one row per model file: `{name, size, sha256, single, shards}`.

    Shards (`-00001-of-00002`) are grouped into one row (`single: False`), because they are one model and
    a split file cannot be added (49d). `sha256` is the Hub's LFS oid; a plain (non-LFS) GGUF only has a
    git sha1, which is not a sha256, so it is left None and refused later (`no_sha`). A path that is not a
    safe relative `.gguf` name (`valid_file_name`) is not offered at all (W6).
    """
    url = _api(f"models/{quote(repo, safe='/')}/tree/{quote(str(revision), safe='')}?blobs=true")
    try:
        status, payload = HTTP.get_json(url)
    except Exception as exc:  # noqa: BLE001
        log.warning("hugging face did not answer %s: %s", url, exc)
        raise CustomError(502, UNREACHABLE, "unreachable") from exc
    if status in (401, 403, 404):
        raise CustomError(404, NO_REPO.format(repo=repo), "no_repo")
    if status >= 400 or not isinstance(payload, list):
        log.warning("hugging face answered %s for %s", status, url)
        raise CustomError(502, UNREACHABLE, "unreachable")
    groups: dict[str, dict] = {}
    for item in payload:
        if not isinstance(item, dict) or item.get("type") not in (None, "file"):
            continue
        path = str(item.get("path") or "")
        if not valid_file_name(path):
            continue
        size = item.get("size")
        lfs = item.get("lfs") if isinstance(item.get("lfs"), dict) else {}
        sha = str(lfs.get("oid") or "") or None
        if size is None and lfs.get("size") is not None:
            size = lfs.get("size")
        try:
            size = int(size)
        except (TypeError, ValueError):
            continue
        shard = _SHARD_RE.match(path)
        if shard is None:
            groups[path] = {"name": path, "size": size, "sha256": sha, "single": True, "shards": 1,
                            "files": [path]}
            continue
        key = shard.group("stem")
        row = groups.get(key)
        if row is None:
            groups[key] = {"name": path, "size": size, "sha256": sha, "single": False,
                           "shards": int(shard.group("total")), "files": [path]}
        else:
            row["size"] += size
            row["files"].append(path)
    return list(groups.values())


# ----------------------------------------------------------------------------------------------- gguf header
#
# The GGUF KV block: magic `GGUF`, version, tensor count, KV count, then `key / type / value` pairs. The
# values we need are `general.architecture` (a string) and `<arch>.context_length` (an integer) — the key
# is prefixed with the architecture (`qwen2.context_length`, `qwen35.context_length`), which is the detail
# a naive parser gets wrong. Everything else is skipped without being fetched when it has a fixed size.
#
# Only versions **2 and 3** are accepted: version 1 uses 32-bit counts/string lengths and no GGUF v1 has been
# written in years, so it is refused rather than parsed with the wrong layout (W8).

_GGUF_MAGIC = b"GGUF"
_GGUF_VERSIONS = (2, 3)
_MAX_KV = 100_000
_MAX_STRING = 1 << 20
_MAX_ARRAY = 50_000_000
_MAX_DEPTH = 8
_MAX_POS = 64 << 20
_WINDOW = 64 * 1024

_T_UINT8, _T_INT8, _T_UINT16, _T_INT16 = 0, 1, 2, 3
_T_UINT32, _T_INT32, _T_FLOAT32, _T_BOOL = 4, 5, 6, 7
_T_STRING, _T_ARRAY = 8, 9
_T_UINT64, _T_INT64, _T_FLOAT64 = 10, 11, 12

_FIXED_SIZE = {_T_UINT8: 1, _T_INT8: 1, _T_UINT16: 2, _T_INT16: 2, _T_UINT32: 4, _T_INT32: 4,
               _T_FLOAT32: 4, _T_BOOL: 1, _T_UINT64: 8, _T_INT64: 8, _T_FLOAT64: 8}
_SIGNED = {_T_INT8: "b", _T_INT16: "h", _T_INT32: "i", _T_INT64: "q"}
_UNSIGNED = {_T_UINT8: "B", _T_UINT16: "H", _T_UINT32: "I", _T_UINT64: "Q"}


class _Malformed(Exception):
    """The bytes are not a GGUF KV block this reader understands."""


class _BudgetExhausted(Exception):
    """Reading further would fetch more than the caller allowed."""


class _RangeReader:
    """Buffered sequential reads over a ranged `fetch(start, length)`, bounded by `budget` fetched bytes.

    `skip()` only moves the position — a fixed-size array of tensors is never fetched, which is what keeps
    a header read under a couple of hundred kilobytes instead of the whole file.
    """

    def __init__(self, fetch, budget: int):
        self._fetch = fetch
        self.budget = max(0, int(budget))
        self.used = 0
        self.pos = 0
        self._base = 0
        self._buf = b""

    def _fill(self, need: int) -> None:
        want = min(max(int(need), _WINDOW), max(0, self.budget - self.used))
        if want < need:
            raise _BudgetExhausted()
        data = self._fetch(self.pos, want) or b""
        if len(data) < need:
            raise _Malformed("short read")
        self._base, self._buf = self.pos, bytes(data)
        self.used += len(self._buf)

    def read(self, n: int) -> bytes:
        if n <= 0:
            return b""
        if not (self._base <= self.pos and self.pos + n <= self._base + len(self._buf)):
            self._fill(n)
        offset = self.pos - self._base
        out = self._buf[offset:offset + n]
        if len(out) != n:
            raise _Malformed("truncated")
        self.pos += n
        return out

    def skip(self, n: int) -> None:
        if n < 0 or self.pos + n > _MAX_POS:
            raise _Malformed("implausible offset")
        self.pos += n

    def u32(self) -> int:
        return struct.unpack("<I", self.read(4))[0]

    def u64(self) -> int:
        return struct.unpack("<Q", self.read(8))[0]

    def string(self) -> bytes:
        length = self.u64()
        if length > _MAX_STRING:
            raise _Malformed("implausible string")
        if self.pos + length > _MAX_POS:
            raise _Malformed("implausible offset")
        return self.read(length)


def _skip_value(reader: _RangeReader, vtype: int, depth: int = 0) -> None:
    if depth > _MAX_DEPTH:
        raise _Malformed("nested arrays are too deep")
    size = _FIXED_SIZE.get(vtype)
    if size is not None:
        reader.skip(size)
        return
    if vtype == _T_STRING:
        reader.skip(reader.u64())
        return
    if vtype != _T_ARRAY:
        raise _Malformed(f"unknown value type {vtype}")
    etype = reader.u32()
    count = reader.u64()
    if count > _MAX_ARRAY:
        raise _Malformed("implausible array")
    size = _FIXED_SIZE.get(etype)
    if size is not None:
        reader.skip(count * size)
        return
    if etype == _T_STRING:
        for _ in range(count):
            reader.skip(reader.u64())
        return
    for _ in range(count):                      # nested arrays (never in a real KV block, but honest)
        _skip_value(reader, etype, depth + 1)


def _int_value(reader: _RangeReader, vtype: int) -> int | None:
    """An integer metadata value, or None when the type is not an integer (the caller then skips it)."""
    if vtype in _UNSIGNED:
        width = _FIXED_SIZE[vtype]
        return struct.unpack("<" + _UNSIGNED[vtype], reader.read(width))[0]
    if vtype in _SIGNED:
        width = _FIXED_SIZE[vtype]
        return struct.unpack("<" + _SIGNED[vtype], reader.read(width))[0]
    return None


def read_gguf_header(open_range, budget: int = DEFAULT_HEADER_BUDGET) -> dict | None:
    """`{arch, context_length, type}` from the first kilobytes of a GGUF, or None when it cannot be read.

    `open_range(start, length) -> bytes` must return at most `length` bytes from `start` (one HTTP range
    request, in practice). Nothing is fabricated: a header that is truncated, has the wrong magic or an
    unsupported version (only 2 and 3 are read), or whose budget runs out before `general.architecture`,
    answers **None**, and `context_length` stays None when it is not in the block.

    `type` is `general.type` (`model` / `adapter` / `vocab` / `mmproj`), lowercased, or None when the file
    does not carry it — most older GGUFs do not. It is read because `clip` is a legitimate architecture in
    this image: a `mmproj-*.gguf` vision projector would otherwise look like an addable text model (D3).
    """
    reader = _RangeReader(open_range, budget)
    try:
        if reader.read(4) != _GGUF_MAGIC:
            return None
        if reader.u32() not in _GGUF_VERSIONS:
            return None
        reader.skip(8)                                  # tensor count: not needed here
        count = reader.u64()
        if not 1 <= count <= _MAX_KV:
            return None
        arch = None
        context = None
        kind = None
        for _ in range(count):
            key = reader.string().decode("utf-8", "replace")
            vtype = reader.u32()
            if key == "general.architecture":
                if vtype != _T_STRING:
                    return None
                value = reader.string().decode("utf-8", "replace").strip().lower()
                if not value:
                    return None
                arch = value
            elif key == "general.type":
                if vtype == _T_STRING:
                    kind = reader.string().decode("utf-8", "replace").strip().lower() or None
                else:
                    _skip_value(reader, vtype)
            elif arch is not None and key == f"{arch}.context_length":
                value = _int_value(reader, vtype)
                if value is None:
                    _skip_value(reader, vtype)
                else:
                    context = value
            elif arch is not None and context is not None and vtype == _T_ARRAY:
                # The `general.*` keys are behind us (what follows is tokenizer data, which can be megabytes
                # of strings): stop before fetching any of it.
                break
            else:
                _skip_value(reader, vtype)
            if arch is not None and context is not None and kind is not None:
                break
        if arch is None:
            return None
        return {"arch": arch, "context_length": context, "type": kind}
    except (_Malformed, _BudgetExhausted):
        return None
    except Exception:  # noqa: BLE001 - a transport failure is "header unreadable", not a 500
        log.debug("could not read a GGUF header", exc_info=True)
        return None


# ----------------------------------------------------------------------------------------------- probe
#
# A load probe in a child process: the only claim that really means "this worker can open this file". In a
# child because a ggml failure is `abort()`, not an exception, and that would take the worker (and any
# transcription on it) down with it. L13: the worker has no llama.cpp bindings any more, so the probe starts the
# image's own `llama-server` on the file with **no GPU** (`CUDA_VISIBLE_DEVICES` empty, `-ngl 0`, a 512-token
# context, mmap) and a free loopback port, waits for `/health` 200 and stops it. The verdict:
#
#     ready                                  -> "ok"
#     the child exited while loading         -> "refused"   (unknown arch, bad GGUF, a crash: its last lines)
#     no binary / cannot spawn / no free port / not ready within the timeout  -> "unavailable"
#
# A **timeout is no answer**: "unavailable", never "refused", so a verified 2-12 GiB download is never
# deleted because a probe was slow.


# llama.cpp's own words for "this file is not a loadable model".
LOAD_REFUSED = re.compile(r"error loading model|unknown model architecture|invalid magic|failed to load model|"
                          r"unsupported (gguf )?version|not a gguf|bad magic", re.I)


def _probe_binary() -> str:
    return os.environ.get("LLAMA_SERVER_BIN") or "/opt/llama/llama-server"


def _free_port() -> int:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def probe_load(path, timeout: int = PROBE_TIMEOUT_S) -> tuple[str, str]:
    """Ask this worker's llama.cpp to open `path`: `("ok"|"refused"|"unavailable", reason)`.

    `unavailable` means **no answer about the file**: the binary is missing or cannot start, the machine has
    no free port, or it was not ready within `timeout`. Only `refused` (the child exited while loading) is a
    verdict about the file.
    """
    import llamaserver
    binary = _probe_binary()
    if not (os.path.isfile(binary) and os.access(binary, os.X_OK)):
        return "unavailable", f"no llama-server binary at {binary}"
    try:
        port = _free_port()
    except OSError as exc:
        return "unavailable", f"{type(exc).__name__}: {exc}"
    child = llamaserver.LlamaServer(
        binary, ["-m", str(path), "-ngl", "0", "-c", "512", "-np", "1", "--no-warmup", "--host", "127.0.0.1",
                 "--port", str(port), "--no-webui"],
        port, name="text probe llama-server", ready_timeout_s=timeout, max_restarts=0,
        extra_env={"CUDA_VISIBLE_DEVICES": ""})
    try:
        child.start()
    except llamaserver.ChildTimeout:
        return "unavailable", f"the load probe did not answer within {timeout} s"
    except llamaserver.ChildFailed as exc:
        reason = child.state().get("reason") or str(exc)
        if "while starting" not in str(exc):
            return "unavailable", reason[:300]
        lines = [line for line in child.startup_lines() if line]
        marked = [line for line in lines if LOAD_REFUSED.search(line)]
        # `refused` (which deletes the download) only when llama.cpp itself said the file is bad. A signal exit
        # (killed, OOM-killed, abort) or an exit with no such marker says nothing about the file.
        if marked:
            return "refused", marked[-1][:300]
        return "unavailable", (lines[-1] if lines else reason)[:300]
    finally:
        child.stop("load probe")
    return "ok", "ok"


def verify_loadable(model_id: str) -> None:
    """Probe a downloaded custom GGUF and remember the verdict on its entry (W4).

    Called at the end of a custom download (the first moment the bytes are on this machine). A built-in row
    is never probed: its file is the one the image was tested with. An `ok` clears an earlier refusal, a
    `refused` records `load_refused` (with the architecture, and whether this worker's table knew it) and
    raises `LoadRefused` with the card's own sentence; `unavailable` records nothing, because the file was
    never judged.
    """
    known = textmodels.get(model_id)
    if not known.custom:
        return
    path = textmodels.path(model_id)
    status, reason = probe_load(path)
    if status == "ok":
        clear_load_refusal(model_id)
        return
    if status == "unavailable":
        log.warning("could not probe %s (no answer: %s); keeping the download untouched", model_id, reason)
        return
    log.warning("this worker's llama.cpp refused %s: %s", model_id, reason)
    # `None` when the header named no architecture: then "the table lacks it" is not a claim we can make.
    was_supported = None if not known.arch else bool(arch_supported(known.arch))
    record_load_refusal(model_id, reason, arch=known.arch, arch_supported=was_supported)
    if known.arch and not was_supported:
        # The table really does not know this architecture: that is the one case where the arch sentence is
        # true (a newer worker may support it, which is why the refusal records the table's verdict).
        message = NO_ARCH.format(arch=known.arch)
    else:
        # W5: the file itself was refused (or the header named no architecture), so the file stem is never
        # presented as an architecture.
        message = LOAD_FAILED.format(file=path.name)
    raise LoadRefused(message, reason)


# ----------------------------------------------------------------------------------------------- store


_lock = threading.RLock()
_cache_lock = threading.Lock()
_cache: dict = {"key": None, "rows": []}
_generation = 0          # bumped by every write here, so the cache cannot miss a same-mtime rewrite


def store_path() -> Path:
    return textmodels.root() / STORE_NAME


def _read_raw() -> dict:
    """The whole store (unknown keys preserved). A missing/corrupt file reads as empty, never raises."""
    path = store_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.warning("the custom model store %s is unreadable (%s); offering the built-ins only", path, exc)
        return {}
    if not isinstance(data, dict):
        log.warning("the custom model store %s is not an object; offering the built-ins only", path)
        return {}
    return data


def _validated(rows) -> list[dict]:
    """The stored entries that are usable, ordered by `added_at` (the store's own order is preserved)."""
    if not isinstance(rows, list):
        return []
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        model_id = str(row.get("id") or "")
        if not ID_RE.match(model_id):
            log.warning("ignoring a custom model with an unusable id: %r", model_id)
            continue
        if not valid_file_name(row.get("file")):
            log.warning("ignoring the custom model %s: unusable file name %r", model_id, row.get("file"))
            continue
        # A stored entry must carry the commit it was pinned to: without one the downloader would quietly
        # fall back to `main` and follow a moving branch (S2, 49f).
        if not REVISION_RE.match(str(row.get("revision") or "")):
            log.warning("ignoring the custom model %s: no pinned revision", model_id)
            continue
        try:
            size = int(row.get("size_bytes"))
        except (TypeError, ValueError):
            log.warning("ignoring the custom model %s: no size", model_id)
            continue
        if not re.fullmatch(r"[0-9a-f]{64}", str(row.get("sha256") or "")) or size <= 0:
            log.warning("ignoring the custom model %s: incomplete entry", model_id)
            continue
        out.append(row)
    return sorted(out, key=lambda row: str(row.get("added_at") or ""))


def entries() -> list[dict]:
    """The stored entries, validated and ordered by `added_at`."""
    return _validated(_read_raw().get("models"))


def _write(rows: list[dict], raw: dict | None = None) -> None:
    """Write the entries: locked, temp file, fsync, atomic `os.replace`; unknown top-level keys kept."""
    global _cache, _generation
    path = store_path()
    payload = dict(raw or {})
    payload["version"] = STORE_VERSION
    payload["models"] = rows
    with _lock:
        tmp = path.with_name(path.name + ".tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, path)
        except OSError as exc:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            log.warning("the custom model store %s is not writable: %s", path, exc)
            raise CustomError(500, VOLUME, "volume") from exc
        _generation += 1
        with _cache_lock:
            _cache = {"key": None, "rows": []}


def _update(mutate):
    """One locked read → mutate → (re-check) → write; `mutate(rows)` returns `(new_rows|None, result)`.

    `None` means "nothing to write" (an idempotent re-add, a refusal before the change). Holding the lock
    across the read and the write is what stops two concurrent adds from losing an entry or both passing a
    cap that only one of them fits under (W2).
    """
    with _lock:
        raw = _read_raw()
        rows = _validated(raw.get("models"))
        new_rows, result = mutate(rows)
        if new_rows is not None:
            _write(new_rows, raw)
        return result


def _mb(size_bytes: int) -> int:
    return int((int(size_bytes) + MB - 1) // MB)


def _folder_bytes(model_id: str) -> int:
    """Everything this entry occupies on disk (a `.part` included: an in-flight download fills the volume)."""
    total = 0
    for dirpath, _dirs, files in os.walk(textmodels.folder(model_id)):
        for name in files:
            if name == textmodels.MARKER:
                continue
            try:
                total += os.path.getsize(os.path.join(dirpath, name))
            except OSError:
                pass
    return total


def _usage_of(rows: list[dict]) -> int:
    return _mb(sum(_folder_bytes(str(row["id"])) for row in rows))


def usage_mb() -> int:
    """What the custom models occupy on disk, in whole MB (the `<n> GB of 24 GB used` figure)."""
    return _usage_of(entries())


def free_disk_mb() -> int | None:
    """Free space on the volume the models live on, or None when it cannot be read."""
    probe = textmodels.root()
    for _ in range(6):                      # `disk_usage` needs an existing path: walk up to one
        try:
            return int(shutil.disk_usage(str(probe)).free // MB)
        except OSError:
            if probe == probe.parent:
                return None
            probe = probe.parent
    return None


def custom_block() -> dict:
    """The `custom` block of `/health` and `/api/system` (#49, additive).

    `total_mb` is the **cap** (24 GB of custom models), not the volume's free space — the volume figure is
    `free_disk_mb`, and the two are deliberately separate numbers. `models` counts the entries in the list
    (downloaded or not) against `max_models`; `used_mb` is what is really on disk.
    """
    limits = caps()
    rows = entries()
    return {
        "supported": True,
        "used_mb": _usage_of(rows),
        "total_mb": limits["total_mb"],
        "models": len(rows),
        "max_models": limits["max_models"],
        "max_file_mb": limits["max_file_mb"],
        "free_disk_mb": free_disk_mb(),
        "supported_architectures": sorted(supported_architectures()),
    }


# ----------------------------------------------------------------------------------------------- rows


def make_id(file_name: str, sha256: str) -> str:
    """`custom-<slug>-<sha256[:8]>`: stable across renames and repo pushes, safe as a directory name."""
    slug = re.sub(r"[^a-z0-9._-]+", "-", Path(str(file_name)).stem.lower()).strip("-._")[:48]
    slug = slug.strip("-._") or "model"
    return f"custom-{slug}-{str(sha256)[:8]}"


def _not_model(header, name) -> tuple[str | None, str | None]:
    """`("not_model", sentence)` when this file is not a text model, else `(None, None)` (D3).

    `clip` is a real architecture in this image, so a `mmproj-*.gguf` vision projector (or a LoRA adapter,
    or a vocabulary file) would otherwise look like an addable text model — and the post-download probe
    would then delete 0.6-1.3 GB of it. `general.type` is the Hub's own answer; the file name is the
    fallback for older projectors that do not carry it.
    """
    kind = (header or {}).get("type")
    if kind == "model":
        return None, None
    if kind == "mmproj" or "mmproj" in Path(str(name)).name.lower():
        return "not_model", NOT_MODEL
    if kind:
        return "not_model", NOT_TEXT_MODEL
    return None, None


def _row(entry: dict) -> textmodels.TextModel:
    """One stored entry as a `TextModel` row: no peak (vram_unknown), never Suggested, `group: custom`."""
    size = int(entry["size_bytes"])
    file_name = str(entry["file"])
    arch = entry.get("arch") or None
    refused = entry.get("load_refused") if isinstance(entry.get("load_refused"), dict) else None
    arch_ok = arch_supported(arch)          # True for None: an unknown arch is not a claim either way
    blocked = None
    if arch and not arch_ok:
        # The table really lacks this architecture: that sentence is true and a retry is pointless.
        blocked = NO_ARCH.format(arch=arch)
    elif refused:
        was_supported = refused.get("arch_supported")
        if refused.get("arch") == arch and was_supported is False and arch_ok:
            # The refusal was recorded by a worker whose table lacked this architecture; this one supports
            # it, so the verdict is stale (W4). Do not block: a retry re-probes and clears the record.
            log.info("ignoring old load refusal of %s: %s is supported now", entry["id"], arch)
        else:
            # A verdict about the file itself (or one this worker cannot re-check): the row stops being
            # offered, and the sentence never pretends the file stem is an architecture (W5).
            blocked = LOAD_FAILED.format(file=file_name)
    return textmodels.TextModel(
        id=str(entry["id"]),
        label=Path(file_name).stem,
        quant=str(entry.get("quant") or "") or quant_of(file_name),
        repo=str(entry.get("repo") or ""),
        files=((file_name, size, str(entry["sha256"])),),
        # The file's own size is the only part of the footprint this worker really knows: it is the
        # weights, a floor (the KV cache and llama.cpp's context are not derivable), which is why
        # `vram_unknown` keeps peak/need/kv out of `/health` and out of a context calculation. The size is
        # also the row's `min_total_mb` (textmodels.min_total_mb), an honest lower bound for the band gate.
        base_mb=max(1, _mb(size)),
        kv_mb_per_1k=0,
        licence=str(entry.get("licence") or ""),
        custom=True,
        group="custom",
        revision=entry.get("revision"),
        arch=arch,
        context_length=entry.get("context_length"),
        licence_name=entry.get("licence_name"),
        licence_url=entry.get("licence_url"),
        vram_estimated=True,
        vram_unknown=True,
        blocked_reason=blocked,
        suggest_min_total_mb=0,           # the owner picked it: never Suggested (#49, 47i)
    )


def custom_models() -> list[textmodels.TextModel]:
    """The custom rows, cached on the store's mtime (called from `textmodels.registry()` on every lookup)."""
    global _cache
    path = store_path()
    # `blocked_reason` depends on the arch table, so the table override is part of the key: a row built
    # under one `TEXT_SUPPORTED_ARCHES` must not keep a verdict the current table no longer agrees with.
    table = os.environ.get("TEXT_SUPPORTED_ARCHES")
    try:
        stat = path.stat()
        key = (str(path), stat.st_mtime_ns, stat.st_size, _generation, table)
    except OSError:
        key = (str(path), None, None, _generation, table)
    with _cache_lock:
        if _cache["key"] == key:
            return list(_cache["rows"])
    rows = []
    for entry in entries():
        try:
            rows.append(_row(entry))
        except (KeyError, TypeError, ValueError):
            log.warning("ignoring the custom model %r: unusable entry", entry.get("id"), exc_info=True)
    with _cache_lock:
        _cache = {"key": key, "rows": rows}
    return list(rows)


def record_load_refusal(model_id: str, reason: str = "", arch=None, arch_supported=None) -> None:
    """Remember on the entry that this worker's llama.cpp refused it (W4). Never fails the caller.

    `arch` and `arch_supported` are stored **with** the verdict, so a later worker can tell whether the
    refusal was about this table (the arch was unknown then) or about the file: a refusal recorded while the
    architecture was unsupported is stale once a newer worker supports it (`_row` ignores it, the retry
    re-probes and `clear_load_refusal` removes it).
    """
    def mutate(rows):
        found = False
        out = []
        for row in rows:
            if row["id"] == model_id:
                found = True
                row = dict(row, load_refused={"at": _now(), "reason": str(reason)[:300],
                                              "arch": arch, "arch_supported": arch_supported})
            out.append(row)
        return (out if found else None), None

    try:
        _update(mutate)
    except CustomError as exc:
        log.warning("could not record the load refusal of %s: %s", model_id, exc)


def clear_load_refusal(model_id: str) -> None:
    """Forget an earlier refusal after a successful probe (a re-downloaded good file)."""
    def mutate(rows):
        changed = False
        out = []
        for row in rows:
            if row["id"] == model_id and row.get("load_refused"):
                row = {key: value for key, value in row.items() if key != "load_refused"}
                changed = True
            out.append(row)
        return (out if changed else None), None

    try:
        _update(mutate)
    except CustomError as exc:
        log.warning("could not clear the load refusal of %s: %s", model_id, exc)


# ----------------------------------------------------------------------------------------------- inspect


def _header_for(repo: str, revision: str, name: str):
    url = _resolve_url(repo, revision, name)
    return read_gguf_header(lambda start, length: HTTP.get_range(url, start, length))


def _read_headers(repo: str, revision: str, files: list[dict]) -> dict:
    """`{name: header | None}` for at most `MAX_HEADER_READS` files, 4 at a time (each read is bounded)."""
    if not files:
        return {}
    out = {}
    with ThreadPoolExecutor(max_workers=HEADER_WORKERS, thread_name_prefix="gguf-header") as pool:
        for item, header in zip(files, pool.map(lambda f: _header_for(repo, revision, f["name"]), files)):
            out[item["name"]] = header
    return out


def _file_row(item: dict, header, limits: dict, disk_used: int, count: int) -> dict:
    """One `files[]` row of `inspect`: the row the app's step 3 draws, blocked ones included."""
    size = int(item["size"])
    single = bool(item["single"])
    sha = item.get("sha256")
    arch = header.get("arch") if header else None
    context = header.get("context_length") if header else None
    model_id = make_id(item["name"], sha) if sha else None
    code, reason = _not_model(header, item["name"])
    if code is None:
        if not single:
            code, reason = "split", SPLIT
        elif size > limits["max_file_mb"] * MB:
            code, reason = "cap_file", TOO_BIG.format(gb=_cap_size(limits["max_file_mb"]))
        elif not sha:
            code, reason = "no_sha", NO_SHA
        elif arch and not arch_supported(arch):
            code, reason = "arch", NO_ARCH.format(arch=arch)
    installed = bool(model_id) and textmodels.installed(model_id)
    return {
        "name": item["name"],
        "size": size,
        "size_mb": _mb(size),
        "quant": quant_of(item["name"]),
        "arch": arch,
        "context": context,
        "single": single,
        "sha256": sha,
        "header_read": header is not None,
        "id": model_id,
        "installed": installed,
        "blocked_code": code,
        "blocked_reason": reason,
        # What the app's step 4 shows before Add: the two budget lines and the caps still in force.
        "used_after_mb": disk_used + _mb(size),
        "models_after": count + 1,
    }


def inspect(repo=None, revision=None, source="hf") -> dict:
    """Validate a public Hugging Face GGUF repository and list what can be added (#49, step 2 + 3).

    422 for a malformed repository/file link/other host, 404 for no public repo, 422 for no GGUF at all,
    502 when Hugging Face does not answer. Blocked files stay in `files` with the approved sentence — the
    app disables the row, it does not hide the reason.
    """
    name, rev = _target(repo, revision, source)
    meta = hf_meta(name, rev)
    sha = meta["sha"]
    files = hf_tree(name, sha)
    if not files:
        raise CustomError(422, NO_GGUF, "no_gguf")
    limits = caps()
    rows_now = entries()
    used = _usage_of(rows_now)
    count = len(rows_now)
    candidates = [item for item in files
                  if item["single"] and item.get("sha256")
                  and item["size"] <= limits["max_file_mb"] * MB][:MAX_HEADER_READS]
    headers = _read_headers(name, sha, candidates)
    rows = [_file_row(item, headers.get(item["name"]), limits, used, count) for item in files]
    warnings = []
    unread = [row["name"] for row in rows
              if row["single"] and row["sha256"] and not row["header_read"]
              and row["size"] <= limits["max_file_mb"] * MB]
    if unread:
        warnings.append(WARN_HEADER.format(n=len(unread)))
    if len(candidates) >= MAX_HEADER_READS and len(files) > MAX_HEADER_READS:
        warnings.append(WARN_LIMIT.format(n=MAX_HEADER_READS))
    return {
        "source": "hf",
        "repo": name,
        "repo_url": f"{HUB}/{name}",
        "revision": sha,
        "revision_short": sha[:7],
        "requested_revision": rev,
        "licence": meta["licence"],
        # True when at least one file's architecture is one this worker's llama.cpp can load (an unread
        # header cannot claim otherwise, so it counts as supported).
        "arch_supported": any(row["blocked_code"] != "arch" for row in rows),
        "files": rows,
        "disk": {
            "used_mb": used,
            # The **cap**, not the volume's free space (`free_disk_mb` is that); see `custom_block`.
            "total_mb": limits["total_mb"],
            "models": count,
            "max_models": limits["max_models"],
            "max_file_mb": limits["max_file_mb"],
            "free_disk_mb": free_disk_mb(),
        },
        "warnings": warnings,
    }


# ----------------------------------------------------------------------------------------------- add


def add(body: dict) -> tuple[dict, bool]:
    """Add one file to the list (never selects it) and answer `(entry, added)`; 202 + download by the route.

    The entry is written **before** the caller starts the download, so a failed download still has a row to
    retry from (49e/49f). Everything is re-read at the pinned sha here: the client's size, sha256 and arch
    are never trusted. An id that is already in the list is answered as-is (`added: False`, HTTP 200).

    The Hub calls happen **before** the store lock; the caps that depend on what is already stored are
    re-checked inside it (W2), so two adds at the same moment cannot both pass a cap that only one fits
    under, and neither can lose the other's entry.
    """
    if not isinstance(body, dict):
        raise CustomError(400, 'expected {"repo", "file", "revision", "licence_ack"}', "body")
    name, rev = _target(body.get("repo"), body.get("revision"), body.get("source"))
    file_name = body.get("file")
    if not isinstance(file_name, str) or not valid_file_name(file_name.strip()):
        raise CustomError(422, FILE_GONE, "file_gone")
    file_name = file_name.strip()
    if "mmproj" in Path(file_name).name.lower():
        raise CustomError(422, NOT_MODEL, "not_model")
    if body.get("licence_ack") is not True:
        raise CustomError(422, TICK, "licence_ack")
    meta = hf_meta(name, rev)
    sha = meta["sha"]
    item = next((row for row in hf_tree(name, sha) if row["name"] == file_name), None)
    if item is None:
        raise CustomError(422, FILE_GONE, "file_gone")
    if not item.get("sha256"):
        # A plain (non-LFS) GGUF: the Hub publishes a git sha1, which cannot verify the bytes, so the same
        # refusal `inspect` shows for that row applies here (`no_sha`).
        raise CustomError(422, NO_SHA, "no_sha")
    licence = meta["licence"]
    if not licence["named"]:
        raise CustomError(422, NO_LICENCE, "no_licence")
    limits = caps()
    if not item["single"]:
        raise CustomError(422, SPLIT, "split")
    if item["size"] > limits["max_file_mb"] * MB:
        raise CustomError(409, TOO_BIG.format(gb=_cap_size(limits["max_file_mb"])), "cap_file")
    header = _header_for(name, sha, file_name)
    _code, not_model = _not_model(header, file_name)
    if not_model:
        raise CustomError(422, not_model, "not_model")
    arch = header.get("arch") if header else None
    if arch and not arch_supported(arch):
        raise CustomError(422, NO_ARCH.format(arch=arch), "arch")
    entry_id = make_id(file_name, item["sha256"])
    size_mb = _mb(item["size"])
    stamp = _now()
    entry = {
        "id": entry_id,
        "repo": name,
        "repo_url": f"{HUB}/{name}",
        "revision": sha,
        "requested_revision": rev,
        "file": file_name,
        "size_bytes": int(item["size"]),
        "sha256": str(item["sha256"]),
        "arch": arch,
        "context_length": header.get("context_length") if header else None,
        "quant": quant_of(file_name),
        "licence": licence["id"],
        "licence_name": licence["name"],
        "licence_url": licence["url"],
        "added_at": stamp,
        "licence_ack_at": stamp,
        "measured": None,          # a real peak after the first load (nothing measures it yet)
    }

    def mutate(rows):
        for row in rows:
            if row["id"] == entry_id:
                return None, (row, False)          # already in the list: idempotent, nothing to write
        # Re-checked against what is stored **now**, not against what this request read earlier.
        if len(rows) >= limits["max_models"]:
            raise CustomError(409, CAP_MODELS.format(n=limits["max_models"],
                                                     model=_models_word(limits["max_models"])),
                              "cap_models")
        if _usage_of(rows) + size_mb > limits["total_mb"]:
            raise CustomError(409, CAP_BYTES.format(used=_cap_size(_usage_of(rows)),
                                                    total=_cap_size(limits["total_mb"])),
                              "cap_bytes")
        return [*rows, entry], (entry, True)

    added_entry, added = _update(mutate)
    if added:
        log.info("added custom text model %s (%s @ %s)", entry_id, file_name, sha[:12])
    return added_entry, added


# ----------------------------------------------------------------------------------------------- remove


def remove_from_list(model_id: str, loaded: bool = False, downloading: bool = False) -> dict:
    """Drop a custom entry (**not** its file). 409 while loaded, downloading, or still on disk (49e).

    One locked read → check → write (W2): the "is anything on disk?" answer and the write cannot be split by
    another request, and the caller serialises this against `TEXT_DOWNLOAD.start()` with the downloader's
    own lock, so a download cannot begin writing into a folder whose entry is being removed.
    """
    def mutate(rows):
        entry = next((row for row in rows if row["id"] == model_id), None)
        if entry is None:
            if model_id in textmodels.MODELS:
                raise CustomError(400, f"not a custom model: {model_id}", "not_custom")
            raise CustomError(400, f"unknown text model: {model_id!r}; this worker offers "
                                   f"{', '.join(textmodels.registry())}", "unknown")
        if loaded:
            raise CustomError(409, IN_MEMORY, "loaded")
        if downloading:
            raise CustomError(409, BUSY, "downloading")
        if textmodels.installed(model_id) or _folder_bytes(model_id) > 0:
            raise CustomError(409, ON_DISK, "on_disk")
        return [row for row in rows if row["id"] != model_id], {"ok": True, "removed": model_id}

    out = _update(mutate)
    log.info("removed the custom text model %s from the list", model_id)
    return out
