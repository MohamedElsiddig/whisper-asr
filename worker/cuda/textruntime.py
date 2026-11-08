"""The built-in text model's runtime (llama.cpp's `llama-server` as a supervised child process, L13).

Design #44, owner decision 2026-10-24: the runtime lives **inside the CUDA worker image**, never on the host.
L13 (approach B, owner-accepted 29 Oct): the model is not loaded in-process any more (the 885 MB
`llama-cpp-python` wheel is gone); it is served by the *same* pinned `llama-server` binary the TTS child uses
(`/opt/llama/llama-server`, stage 1b of `Dockerfile.api`), started by `llamaserver.LlamaServer` on its own
loopback port (`LLAMA_TEXT_PORT`, default 10481) with its own arguments (`-m <gguf> --alias <id> -c <n_ctx>`).
Loading = starting the child (it owns the VRAM), unloading = stopping it (SIGTERM, ~0.1 s), and a ggml
`abort()` kills only the child: the worker answers an error and the next request restarts it. Weights are
GGUF files under `TEXT_MODELS_DIR` (`/models/text` = `worker/cuda/models/text`, a volume).

Capability probe, lazy load/unload, one-shot chat generation, the idle unload, and the one GPU lock this
shares with faster-whisper — so Whisper and the text model are never *running* at the same time. The
routes (`POST /text/generate`, `/text/unload`, `/text/download*`) are registered in `server.py`, which is
why `WIRED` is True: it is flipped exactly when those routes exist, so nothing offers Built-in before it
can answer.
"""
import contextlib
import http.client
import json
import logging
import os
import re
import signal
import subprocess
import threading
import time

import llamaserver
import textmodels

log = logging.getLogger("asr-api.textruntime")

PACKAGE = "llama-server"          # the binary (kept as the `/health` `runtime.package` field)
RUNTIME_NAME = "llama.cpp"
DEFAULT_BINARY = "/opt/llama/llama-server"
DEFAULT_PORT = 10481              # the TTS child has 10480; one port per child
DEFAULT_READY_TIMEOUT_S = 120.0   # a 9B off a cold disk takes longer than the 2B voice model
GENERATE_TIMEOUT_S = 900.0        # one clean-up batch; the child's own context bounds the work
PROBE_TIMEOUT_S = 20
BATCH = 2048                      # `-b`, `-ub`: stated, not left to the build's defaults, so the VRAM is stable
UBATCH = 512

# What a failed start says when the card is the cause (llama.cpp / ggml wording, case-insensitive). Matching these
# phrases, never just "cuda": every start prints "ggml_cuda_init: found 1 CUDA devices".
_OOM = re.compile(r"out of memory|cudamalloc failed|failed to allocate|unable to allocate|"
                  r"alloc_buffer: failed|cuda error: .*alloc", re.I)
_NOISE = re.compile(r"ggml_cuda_init|found \d+ cuda devices?|^\s*device \d+:", re.I)
# One `--list-devices` row for a real device: `  CUDA0: NVIDIA GeForce RTX 4070 Laptop GPU (8188 MiB, 7000 MiB free)`.
_CUDA_DEVICE = re.compile(r"^\s*CUDA\d+:\s+\S.*\(\s*\d+\s*MiB", re.M)
# An empty reasoning block the template prints when thinking is switched off: `<think>\n\n</think>\n\n`.
_EMPTY_THINK = re.compile(r"^\s*<think[^>]*>\s*</think[^>]*>\s*", re.I)


class ChildOutOfMemory(RuntimeError):
    """The text child could not start because the card is full (the route answers 507, not 500)."""


def drop_empty_think(text: str) -> str:
    """Remove a leading **empty** `<think></think>` block (thinking switched off). A block with content is kept."""
    return _EMPTY_THINK.sub("", text or "", count=1)


def informative_lines(lines) -> list[str]:
    """The lines of a failed start that say why: OOM phrases first, else the last few non-noise lines."""
    lines = [line for line in lines if line]
    oom = [line for line in lines if _OOM.search(line)]
    if oom:
        return oom[-3:]
    return [line for line in lines if not _NOISE.search(line)][-3:]

# True once `server.py` registers `/text/generate` and the `/text/download*` routes: `supported` in
# `/health` is the binary + GPU offload + this flag, so a client is never offered a dead Built-in button.
WIRED = True

# Sampling for a clean-up: deterministic. The prompt carries the "only fix names/punctuation" instruction,
# so temperature 0 keeps a re-run from inventing different words — and the seed is pinned too, because
# llama.cpp's default (-1 = random) still let two runs of the same 6 000-character Arabic batch answer
# differently (one kept every `[n]` line, one dropped the numbers after fifteen lines).
TEMPERATURE = 0.0
SEED = 0

# The context a loaded GGUF gets. Owner decision 2026-10-24: one of 8K / 16K / 32K (`textmodels.CTX_OPTIONS`),
# **16K by default** via `TEXT_N_CTX` — never a hard-coded one-off. 4096 could not round-trip the app's own
# batches: it sends up to `MAX_BATCH_CHARS = 6000` characters and asks for `1024 + len // 2` tokens
# (cleanup.py), and Arabic is ~2 characters per token, so the reply was silently clamped to `n_ctx - prompt`,
# stopped mid-line and the batch was counted failed. The routes derive their 413 bounds and the `max_tokens`
# ceiling from the **active** context, so the two can never drift apart; oversized input is refused, never
# truncated. The KV cache is the only context-dependent part of the footprint (`textmodels.context_options`).
DEFAULT_N_CTX = textmodels.DEFAULT_N_CTX
CTX_OPTIONS = textmodels.CTX_OPTIONS
CTX_MARGIN_TOKENS = 256      # the chat template's own tokens, plus room for llama.cpp's own accounting
CHARS_PER_TOKEN = 2          # the worst case we plan for (Arabic/CJK ~2, English ~4): never optimistic
MIN_REPLY_TOKENS = 256       # a prompt that leaves less than this for the answer is not worth sending
MAX_SYSTEM_CHARS = 8000      # the instruction block stays small; the app's own is ~400 characters
SAFE_REPLY_TOKENS = 1024     # the app asks for `1024 + len // 2` back (cleanup.max_tokens_for)

# A reasoning model (the 3.8 distills, `textmodels.TextModel.requires_strip`) writes its thinking block first
# and then the answer. The block is dropped before the text reaches the app (#47), and its own budget is
# smaller, because the thinking is generated into the same context: the reply gets half the room and the
# console batches to 60 % of the input.
STRIP_REPLY_SHARE = 0.5
STRIP_INPUT_FACTOR = 0.6

# The thinking block: a **leading** `<think...>` and its `</think...>` (the tag name is matched
# case-insensitively and the closing tag only has to start with `</think`). Only a leading marker counts — a
# `<think` later in the answer is content — and a bare `Thinking` line has no reliable delimiter, so it is
# never treated as a block (`strip_thinking_ex`).
_THINK_OPEN = "<think"
_THINK_CLOSE = "</think"
_NUMBERED_LINE = re.compile(r"^\s*\[\d+\]")

_warned_ctx: set[str] = set()


class StripFailed(RuntimeError):
    """A reasoning model answered with only its thinking block (HTTP 502).

    The sentence is the card's own copy: it names the model that failed and tells the owner what to pick
    instead, rather than handing the app a reply full of reasoning text it must not show.
    """

    def __init__(self, label: str):
        self.label = label
        super().__init__(f"{label} is a reasoning model — it wrote a thinking block and no [n] lines, so "
                         f"there is nothing to use. Pick a non-reasoning clean-up model.")


def strip_thinking_ex(text: str, label: str = "this model") -> tuple[str, bool]:
    """Drop a **leading** reasoning block: `(text, stripped)`, or raise `StripFailed` with nothing usable.

    A reasoning model writes its thinking block *before* the answer, so only a leading block is a block:
    after `raw.lstrip()`, if the reply does not start with `<think` (case-insensitively) it is returned
    **unchanged** and `stripped` is False. A `<think` anywhere later is content — a transcript about HTML,
    a code sample — and is never treated as a block marker, so it can neither clip the answer nor make the
    route claim it removed reasoning it did not remove.

    A leading block is dropped up to its closing tag (`</think`, `</thinking>` — anything that starts with
    it, up to the next `>`). An **unterminated** leading block is dropped to the end of the reply, because
    what follows is reasoning, not output; that leaves no `[n]` line, so it raises `StripFailed` (the route
    answers 502 naming the model) rather than handing the app prose it would paste into a transcript.

    A bare `Thinking:` line is **not** treated as a block: it has no reliable delimiter, so guessing would
    cut real text. `stripped` is False there, which is what makes the route's answer honest.
    """
    raw = text or ""
    lead = raw.lstrip()
    if not lead.lower().startswith(_THINK_OPEN):
        return raw, False
    start = len(raw) - len(lead)                 # the block starts after any leading whitespace
    lowered = raw.lower()
    close = lowered.find(_THINK_CLOSE, start)
    if close < 0:
        kept = raw[:start]                       # unterminated: everything after it is reasoning
    else:
        end = lowered.find(">", close)
        kept = raw[:start] + (raw[end + 1:] if end >= 0 else "")
    kept = kept.strip()
    if not any(_NUMBERED_LINE.match(line) for line in kept.splitlines()):
        raise StripFailed(label)
    return kept, True


def strip_thinking(text: str, label: str = "this model") -> str:
    """`strip_thinking_ex` for callers that only need the text (same rules, same `StripFailed`)."""
    return strip_thinking_ex(text, label)[0]


def configured_n_ctx() -> int:
    """The context from `TEXT_N_CTX`: one of the offered options, else 16K with one warning (never raises)."""
    raw = os.environ.get("TEXT_N_CTX")
    if raw is None or not raw.strip():
        return DEFAULT_N_CTX
    try:
        value = int(float(raw))
    except (TypeError, ValueError):
        value = None
    if value not in CTX_OPTIONS:
        if raw not in _warned_ctx:
            _warned_ctx.add(raw)
            log.warning("TEXT_N_CTX=%r is not one of %s; using %d", raw, list(CTX_OPTIONS), DEFAULT_N_CTX)
        return DEFAULT_N_CTX
    return value


def prompt_tokens(system: str, user: str) -> int:
    """A conservative token count for one request: 2 characters per token, plus the template's own."""
    return (len(system) + len(user) + CHARS_PER_TOKEN - 1) // CHARS_PER_TOKEN + CTX_MARGIN_TOKENS


def max_reply_tokens(system: str, user: str, n_ctx: int = DEFAULT_N_CTX,
                     requires_strip: bool = False) -> int:
    """The largest `max_tokens` this prompt can ask for and still keep the whole reply in `n_ctx`.

    A reasoning model (`textmodels.TextModel.requires_strip`) generates its thinking block into the same
    window before the answer, so only `STRIP_REPLY_SHARE` of the free room is offered as a reply budget —
    otherwise the thinking eats the room and the `[n]` lines are cut off mid-sentence.
    """
    free = max(0, int(n_ctx) - prompt_tokens(system, user))
    if requires_strip:
        return int(free * STRIP_REPLY_SHARE)
    return free


def max_user_chars(system: str = "", n_ctx: int = DEFAULT_N_CTX) -> int:
    """The longest `user` accepted next to `system`: the context minus a minimal but usable reply."""
    available = int(n_ctx) - prompt_tokens(system, "") - MIN_REPLY_TOKENS
    return max(0, available) * CHARS_PER_TOKEN


def safe_input_chars(system: str = "", n_ctx: int = DEFAULT_N_CTX,
                     requires_strip: bool = False) -> int:
    """The longest `user` that still leaves the reply the app asks for (`1024 + len // 2`).

    One user character costs one unit of `len + system / 2 + 1280 <= n_ctx`, so this is a character count
    directly, and a non-empty `system` lowers it by half its length. It is **smaller** than the hard bound
    (`max_user_chars`, which answers 413): a batch sized to that bound would be refused for its `max_tokens`
    because only `MIN_REPLY_TOKENS` would be left. This is the figure the console batches to.

    A reasoning model gets `STRIP_INPUT_FACTOR` of it: the batch must leave room for its thinking block as
    well as the answer, so it is batched smaller rather than truncated later.
    """
    head = CTX_MARGIN_TOKENS + (len(system) + 1) // 2 + SAFE_REPLY_TOKENS
    chars = max(0, int(n_ctx) - head)
    if requires_strip:
        return int(chars * STRIP_INPUT_FACTOR)
    return chars


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name) or default)
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        return default


def _run_binary(argv: list[str]) -> tuple[int, str]:
    """Run a short `llama-server` query (`--version`): `(exit code, stdout + stderr)`, bounded."""
    done = subprocess.run(argv, capture_output=True, text=True, timeout=PROBE_TIMEOUT_S, stdin=subprocess.DEVNULL)
    return done.returncode, f"{done.stdout}\n{done.stderr}"


def _minutes(value) -> float | None:
    """None or <= 0 → None ("never"); otherwise the minutes as a float."""
    if value is None:
        return None
    value = float(value)
    return None if value <= 0 else value


class TextRuntime:
    """Holds the loaded GGUF. `gpu` is the *same* lock `ModelCache` uses: one GPU, one model at a time.

    Callers that touch the GPU must hold `gpu`; `_meta` only guards this object's own fields so
    `/health` stays answerable while a model loads (same split as `modelcache.ModelCache`).
    """

    def __init__(self, gpu_lock: threading.Lock, idle_unload_min: float | None = 5.0, loader=None,
                 generator=None, n_ctx: int | None = None, binary: str | None = None, port: int | None = None,
                 ready_timeout_s: float | None = None, runner=None):
        self.gpu = gpu_lock
        self.binary = binary or os.environ.get("LLAMA_SERVER_BIN") or DEFAULT_BINARY
        self.port = int(port or _env_int("LLAMA_TEXT_PORT", DEFAULT_PORT))
        self.ready_timeout_s = float(ready_timeout_s or _env_float("TEXT_READY_TIMEOUT_S",
                                                                  DEFAULT_READY_TIMEOUT_S))
        self._runner = runner or _run_binary         # `[binary, *args]` -> (rc, output); a test swaps it
        # The crash history outlives every child this runtime replaces (idle unload, a model switch), so a
        # model that keeps aborting is `failed` for the window instead of restarting for ever.
        self._history = llamaserver.FailureLog()
        self._history_key: tuple | None = None     # (model id, n_ctx) the history belongs to
        self._staged: tuple | None = None          # a supervisor `prepare()` already paid the backoff for
        # Minutes, or None for "never" (MI): no idle timer, but a transcription or the TTS child may still drop
        # an idle model when it needs the card (owner Q1 = A). A value <= 0 is read as never (the old env rule).
        self.idle_unload_min = _minutes(idle_unload_min)
        self._clock = time.monotonic        # idle comparisons; a test may swap in a fake clock
        self._wall = time.time              # display only (`last_used_at`)
        self._used_wall: float | None = None
        self._generating = 0                # generations in flight (`busy` in /health → idle)
        # The active context: `TEXT_N_CTX` when nothing is passed. Everything context-dependent (the 413
        # bounds, the `max_tokens` ceiling, the VRAM pre-flight, the published `n_ctx`/KV costs) reads this,
        # so a per-model setting only has to set it — there is no second copy of the numbers.
        self.n_ctx = int(n_ctx or configured_n_ctx())
        self._meta = threading.Lock()
        self._starting = None                     # the child `_load` is starting right now (never an orphan)
        self._orphans: list[int] = []             # cached /proc scan (see orphan_pids)
        self._orphans_at = 0.0
        self._model = None
        self._model_id: str | None = None
        self._used: float | None = None
        self._error: str | None = None
        self._caps: dict | None = None
        self._caps_lock = threading.Lock()
        self._loader = loader or self._load
        self._generator = generator or self._generate
        self.evicted_whisper = False        # set per request that had to release Whisper (also in /health)
        # The other direction of the swap (2026-10-26): a transcription drops this model before Whisper
        # loads. `evicted_for_transcription` describes the *current* absence — it is cleared by the next
        # load, so `/health` can never say "evicted for a transcription" while `loaded` names a model. The
        # counter keeps the history: the request path reads it to tell whether its own acquire caused one.
        self.evicted_for_transcription = False
        self.evicted_for_transcription_at: str | None = None
        self.evictions_for_transcription = 0

    # ---------------------------------------------------------------- capabilities
    def _probe(self) -> dict:
        """Ask the binary what it is: present, its build number, and whether it sees a CUDA device.

        Never raises and never loads a model (`--version` / `--list-devices` exit at once). A result that came
        from a timeout carries `transient: True` and is not cached (the next `/health` asks again).
        """
        if not (os.path.isfile(self.binary) and os.access(self.binary, os.X_OK)):
            error = f"no llama-server binary at {self.binary}"
            log.warning("text runtime unavailable: %s", error)
            return {"installed": False, "version": None, "gpu_offload": None, "error": error}
        try:
            rc, version_out = self._runner([self.binary, "--version"])
            _rc, devices_out = self._runner([self.binary, "--list-devices"])
        except Exception as exc:  # noqa: BLE001 - a binary that cannot run is a state, not a crash
            log.warning("text runtime unavailable: %s: %s", type(exc).__name__, exc)
            return {"installed": False, "version": None, "gpu_offload": None,
                    "error": f"{type(exc).__name__}: {exc}"[:300],
                    "transient": isinstance(exc, subprocess.TimeoutExpired)}
        if rc != 0:
            error = f"llama-server --version exited with code {rc}"
            log.warning("text runtime unavailable: %s", error)
            return {"installed": False, "version": None, "gpu_offload": None, "error": error}
        match = re.search(r"version:\s*(\S+)", version_out or "")
        version = match.group(1) if match else None
        offload = bool(_CUDA_DEVICE.search(devices_out or ""))
        log.info("text runtime: %s build %s, gpu_offload=%s", PACKAGE, version, offload)
        return {"installed": True, "version": version, "gpu_offload": offload}

    def capabilities(self, refresh: bool = False) -> dict:
        """Cached probe: `/health` is polled, and the two binary queries cost a second the first time."""
        with self._caps_lock:
            if self._caps is None or refresh:
                caps = self._probe()
                if caps.get("transient"):          # a timeout is no answer: do not remember it
                    caps.pop("transient")
                    return caps
                self._caps = caps
            return dict(self._caps)

    def ready(self) -> bool:
        """True only when the binary sees a CUDA device to the GPU **and** the routes exist (stage 2)."""
        caps = self.capabilities()
        return bool(caps.get("installed") and caps.get("gpu_offload") and WIRED)

    def info(self) -> dict:
        caps = self.capabilities()
        return {
            "name": RUNTIME_NAME,
            "package": PACKAGE,
            "version": caps.get("version"),
            "installed": bool(caps.get("installed")),
            "gpu_offload": caps.get("gpu_offload"),
            "wired": WIRED,
            "n_ctx": self.n_ctx,
            "n_ctx_options": list(CTX_OPTIONS),
            "n_ctx_default": DEFAULT_N_CTX,
            # The accepted range for a custom context (#47g): whole 256-token blocks, 8K to 64K.
            "n_ctx_min": textmodels.N_CTX_MIN,
            "n_ctx_max": textmodels.N_CTX_MAX,
            "n_ctx_step": textmodels.N_CTX_STEP,
            "max_input_chars": max_user_chars("", self.n_ctx),
            "safe_batch_chars": safe_input_chars("", self.n_ctx),
            "error": caps.get("error"),
        }

    # ---------------------------------------------------------------- lifecycle
    def _args(self, model_id: str) -> list[str]:
        """The child's command line: unique to the text model (its own port and `--alias`), one slot."""
        return ["-m", str(textmodels.path(model_id)), "--alias", model_id,
                "-c", str(self.n_ctx), "-b", str(BATCH), "-ub", str(UBATCH), "-ngl", "999", "-np", "1",
                "--host", "127.0.0.1", "--port", str(self.port), "--no-webui",
                # Thinking OFF (a Qwen3.5 template thinks by default and the 2B spent every token on it); the
                # template then prints an empty think block, which `drop_empty_think` removes. A reasoning row
                # that still thinks keeps its block in the text for `strip_thinking_ex` (format `none`).
                "--reasoning", "off", "--reasoning-format", "none"]

    def _make_server(self, model_id: str) -> llamaserver.LlamaServer:
        return llamaserver.LlamaServer(self.binary, self._args(model_id), self.port, name="text llama-server",
                                       ready_timeout_s=self.ready_timeout_s, history=self._history)

    def prepare(self, model_id: str) -> None:
        """Pay a crash's restart delay **before** the caller takes the GPU lock (the delay is up to 4 s).

        Nothing when the model is resident or there is no recent failure. The supervisor built here is the one
        `_load` starts, so the delay is not paid twice. Raises `RuntimeError` when the restart budget is spent.
        """
        with self._meta:
            if self._model is not None and self._model_id == model_id and not self._child_dead(self._model):
                return
        self._reset_history_for(model_id)
        if not self._history.count(time.monotonic() - llamaserver.RESTART_WINDOW_S):
            return                                  # no recent failure: no delay owed
        server = self._make_server(model_id)
        try:
            server.backoff()
        except llamaserver.ChildAborted:
            return
        except llamaserver.ChildFailed as exc:
            raise RuntimeError(f"text llama-server failed: ...{(server.state().get('reason') or str(exc))[-240:]}") \
                from exc
        with self._meta:
            self._staged = ((model_id, self.n_ctx), server)

    def _reset_history_for(self, model_id: str) -> None:
        """A different model or context is a fresh start: forget the failures of the previous one (W2)."""
        key = (model_id, self.n_ctx)
        with self._meta:
            same = self._history_key == key
            self._history_key = key
        if not same:
            self._history.clear()

    def _load(self, model_id: str):
        """Start the child on the GPU and wait until it answers. Blocking (seconds); caller holds `self.gpu`."""
        path = textmodels.path(model_id)
        t0 = time.time()
        self._reset_history_for(model_id)
        with self._meta:
            staged, self._staged = self._staged, None
        server = staged[1] if staged and staged[0] == (model_id, self.n_ctx) else self._make_server(model_id)
        with self._meta:
            self._starting = server
        started = False
        try:
            server.ensure_running()
            started = True
        except llamaserver.ChildFailed as exc:
            lines = informative_lines(server.startup_lines())
            detail = " | ".join(lines) or server.state().get("reason") or str(exc)
            message = f"text llama-server failed: ...{detail[-240:]}"
            if any(_OOM.search(line) for line in lines):
                raise ChildOutOfMemory(message) from exc
            # `...{tail}`: `load()` records only 300 characters, and the cause is at the end
            raise RuntimeError(message) from exc
        finally:
            if not started:                        # success: `load()` swaps it for `_model` in one `_meta` block
                with self._meta:
                    self._starting = None
        log.info("text model %s loaded from %s in %.1fs (pid %s)", model_id, path, time.time() - t0, server.pid())
        return server

    def _note_resident(self) -> None:
        """A model is resident: the eviction note ("it was dropped for a transcription") no longer applies.

        Caller holds `_meta`. The cumulative `evictions_for_transcription` counter is untouched — it is
        history, the two `evicted_for_transcription*` fields are current state.
        """
        self.evicted_for_transcription = False
        self.evicted_for_transcription_at = None

    def load(self, model_id: str):
        """The loaded model, loading it first. Caller must hold `self.gpu`."""
        with self._meta:
            if self._model is not None and self._model_id == model_id and not self._child_dead(self._model):
                self._stamp()
                self._note_resident()
                return self._model
            other = self._model_id if self._model is not None else None
            crashed = other == model_id
        if crashed:
            # The child died since the last request (a ggml abort, an OOM kill): count it, forget it, and
            # fall through to a fresh start (`_load` -> `ensure_running` pays the backoff, or says `failed`).
            note = getattr(self._model, "note_crash", None)
            if callable(note):
                note()                     # counts the failure in the shared history (backoff / `failed`)
            self.unload("the text llama-server exited")
        elif other is not None:
            # Drop the previous GGUF *before* the new one allocates: two llama.cpp models resident at
            # once is the one thing this class exists to prevent (a 3B→7B switch would need +5.5 GB).
            self.unload(f"switching to {model_id}")
        if not textmodels.installed(model_id):
            raise FileNotFoundError(f"text_model_not_found: {textmodels.path(model_id)}")
        try:
            model = self._loader(model_id)
        except Exception as exc:  # noqa: BLE001 - recorded for /health, then reported to the caller
            with self._meta:
                self._error = f"{type(exc).__name__}: {exc}"[:300]
            raise
        with self._meta:
            self._model, self._model_id, self._error = model, model_id, None
            self._starting = None                  # tracked now: never a window where it is neither (W1)
            self._stamp()
            self._note_resident()
        return model

    @staticmethod
    def _child_dead(model) -> bool:
        """A supervised child that is no longer alive. A fake loader's plain object is never 'dead'."""
        running = getattr(model, "running", None)
        return callable(running) and not running()

    def unload(self, reason: str = "requested") -> bool:
        """Stop the child and hand its VRAM back. Caller must hold `self.gpu` (or nothing, when idle).

        The child stays tracked until `stop()` succeeds (L2, BUG-11): `_model` is cleared only afterwards, and a
        failing or ineffective stop raises, so the caller knows the card is still held and a retry (or the
        orphan sweep) still finds it."""
        with self._meta:
            if self._model is None:
                return False
            model, model_id = self._model, self._model_id
        stop = getattr(model, "stop", None)
        if callable(stop):
            stop(reason)                   # SIGTERM -> grace -> SIGKILL; the process owned the VRAM
            pid = getattr(model, "pid", None)
            if callable(pid) and pid() is not None:
                raise RuntimeError(f"the text llama-server (pid {pid()}) survived stop")
        with self._meta:
            if self._model is model:
                self._model = self._model_id = self._used = self._used_wall = None
        log.info("text model %s unloaded (%s)", model_id, reason)
        return True

    # ---------------------------------------------------------------- orphans
    def child_pid(self) -> int | None:
        """The pid of the child this runtime supervises, while alive (liveness, not readiness)."""
        with self._meta:
            model = self._model or self._starting
        pid = getattr(model, "pid", None)
        return pid() if callable(pid) else None

    def _is_text_child(self, argv: list[bytes], name: str) -> bool:
        """A `llama-server` launched with **the text port**; the TTS child (10480) shares the binary name."""
        args = [p.decode("utf-8", "replace") for p in argv if p]
        if not any(os.path.basename(a) == name for a in args):
            return False
        port = str(self.port)
        for i, a in enumerate(args):
            if a == "--port" and i + 1 < len(args) and args[i + 1] == port:
                return True
            if a == f"--port={port}":
                return True
        return False

    def orphan_pids(self, max_age: float = 3.0) -> list[int]:
        """`llama-server` processes on the text port that this runtime is **not** tracking (BUG-11, L3).

        `/proc` is scanned (cached, `/health` polls it); the tracked pid is excluded."""
        now = time.monotonic()
        with self._meta:
            starting = self._starting is not None
        if starting:
            return []                              # a child that is still starting is ours, not an orphan (W1)
        if max_age > 0 and now - self._orphans_at < max_age:
            return list(self._orphans)
        tracked = self.child_pid()
        name = os.path.basename(self.binary)
        found: list[int] = []
        with contextlib.suppress(OSError):
            for entry in os.listdir("/proc"):
                if not entry.isdigit() or int(entry) == tracked:
                    continue
                try:
                    with open(f"/proc/{entry}/cmdline", "rb") as fh:
                        argv = fh.read(4096).split(b"\0")
                except OSError:
                    continue
                if self._is_text_child(argv, name):
                    found.append(int(entry))
        self._orphans, self._orphans_at = sorted(found), now
        return list(self._orphans)

    def kill_orphans(self, reason: str) -> list[int]:
        """SIGKILL every untracked text child. Callers hold `gpu`, so no load is starting one right now."""
        pids = self.orphan_pids(max_age=0)
        for pid in pids:
            with contextlib.suppress(OSError):
                os.kill(pid, signal.SIGKILL)
        if pids:
            log.warning("text: killed %d untracked llama-server process(es) %s (%s)", len(pids), pids, reason)
        self._orphans, self._orphans_at = [], time.monotonic()
        return pids

    # ---------------------------------------------------------------- generation
    def _generate(self, model, messages, max_tokens: int) -> str:
        """One chat completion against the child (OpenAI-style `/v1/chat/completions`, not streamed).

        Blocking (the GPU runs it); caller holds `self.gpu`. The route returns the whole text at once, so there
        is nothing to stream to. A connection that dies mid-request means the child died: it is noted (so the
        next request restarts it, within the failure budget) and reported as an error.
        """
        body = json.dumps({"messages": messages, "max_tokens": int(max_tokens), "temperature": TEMPERATURE,
                           "seed": SEED, "stream": False}).encode()
        conn = http.client.HTTPConnection("127.0.0.1", model.port, timeout=GENERATE_TIMEOUT_S)
        try:
            conn.request("POST", "/v1/chat/completions", body=body, headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            raw = response.read()
        except TimeoutError as exc:
            # Still generating, beyond any sane batch: stop it so it does not keep the card and a queued request
            # busy; the next request starts a fresh child.
            model.stop("generate timed out")
            raise RuntimeError(f"text llama-server did not answer within {GENERATE_TIMEOUT_S:g} s") from exc
        except (OSError, http.client.HTTPException) as exc:
            model.note_crash()
            raise RuntimeError(f"text llama-server did not answer: {type(exc).__name__}: {exc}"[:300]) from exc
        finally:
            conn.close()
        if response.status != 200:
            raise RuntimeError(f"text llama-server answered HTTP {response.status}: "
                               f"{raw[:200].decode('utf-8', 'replace')}")
        try:
            out = json.loads(raw)
            return str(out["choices"][0]["message"]["content"] or "")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise RuntimeError(f"unexpected llama-server response: {raw[:200]!r}") from exc

    def generate(self, model_id: str, system: str, user: str, max_tokens: int = 1024) -> tuple[str, float]:
        """Load if needed, then answer one clean-up batch. Caller must hold `self.gpu`.

        Returns `(text, seconds)`. Raises `FileNotFoundError` (503), whatever the loader/generator raised
        (500, or 507 for a CUDA failure — the server maps that).
        """
        t0 = time.time()
        model = self.load(model_id)
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        with self._meta:
            self._generating += 1
        try:
            text = self._generator(model, messages, max_tokens)
        except Exception as exc:  # noqa: BLE001 - recorded for /health, then reported to the caller
            with self._meta:
                self._error = f"{type(exc).__name__}: {exc}"[:300]
            raise
        finally:
            with self._meta:
                self._generating -= 1
                if self._model is not None:
                    self._stamp()              # the idle time counts from the end of the generation
        with self._meta:
            self._error = None
        return drop_empty_think(text), round(time.time() - t0, 3)

    def _stamp(self) -> None:
        """Record a use now. Caller holds `_meta`."""
        self._used = self._clock()
        self._used_wall = self._wall()

    def set_idle_minutes(self, minutes: float | None) -> None:
        """Apply an already validated setting (None = never). The idle clock is **not** reset."""
        self.idle_unload_min = _minutes(minutes)
        log.info("text idle unload set to %s", "never" if self.idle_unload_min is None
                 else f"{self.idle_unload_min:g} min")

    def maybe_idle_unload(self) -> bool:
        """Unload after `idle_unload_min` without a generation; skipped while a request holds the GPU, or never."""
        minutes = self.idle_unload_min
        if minutes is None or minutes <= 0:
            return False
        with self._meta:
            if self._model is None or self._used is None:
                return False
            idle_s = self._clock() - self._used
        if idle_s < minutes * 60:
            return False
        if not self.gpu.acquire(blocking=False):
            return False
        try:
            with self._meta:                       # a request may have run while we waited for the lock
                if self._model is None or self._used is None:
                    return False
                idle_s = self._clock() - self._used
                if idle_s < minutes * 60:
                    return False
            try:
                return self.unload(f"idle {idle_s / 60:.1f} min")
            except RuntimeError as exc:                # the child survived its stop: still held, retry next tick
                log.error("idle unload of the text model failed: %s; the card is still held", exc)
                return False
        finally:
            self.gpu.release()

    def idle_state(self) -> dict:
        """The text kind's facts for `/health` → `idle` (`_meta` only; never waits for the GPU)."""
        now = self._clock()
        with self._meta:
            model_id, used, wall, busy = self._model_id, self._used, self._used_wall, self._generating > 0
        loaded = model_id is not None
        return {
            "models": [model_id] if loaded else [],
            "loaded": loaded,
            "busy": busy,
            "idle_for_s": (now - used) if loaded and used is not None else None,
            "last_used_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(wall)) if loaded and wall else None,
        }

    # ---------------------------------------------------------------- info
    @property
    def loaded(self) -> bool:
        with self._meta:
            return self._model is not None

    def stats(self) -> dict:
        with self._meta:
            model_id = self._model_id
            used = self._used_wall
            error = self._error
        return {
            "loaded": model_id is not None,
            "model": model_id,
            "idle_unload_min": self.idle_unload_min,
            "last_used_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(used)) if used else None,
            # set by the /text/generate path when that request had to release Whisper
            "evicted_whisper": bool(self.evicted_whisper),
            # set by a transcription that had to release this model (the swap's other direction)
            "evicted_for_transcription": bool(self.evicted_for_transcription),
            "evicted_for_transcription_at": self.evicted_for_transcription_at,
            "error": error,
        }
