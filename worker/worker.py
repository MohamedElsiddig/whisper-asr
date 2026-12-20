#!/usr/bin/env python3
"""Native MLX Whisper worker (runs on the macOS host, Metal GPU).

Run with:  ~/whisper-env/bin/python worker/worker.py
Stdlib + mlx + mlx_whisper + numpy only. Binds 127.0.0.1 and requires X-Worker-Token.
#50 S2 (docs/plans/WORKER-MAC-PAIRING-PLAN.md): a second listener (default 0.0.0.0:9002) exists only while at least one
remote app is paired (worker/paired_tokens.py, `paired-apps.json`, picked up within 5 s, no restart). It accepts the
paired apps' tokens only (never WORKER_TOKEN); the primary listener accepts WORKER_TOKEN only (never a paired token).
A paired app may transcribe/detect/download/unload/generate text; /config, /text/context and /shutdown answer 403
`not_for_paired_app` and its /health has no local paths.

Endpoints (see docs/API-CONTRACT.md, "Worker"):
  GET  /health      model/memory state
  POST /transcribe  body = little-endian float32 mono 16 kHz PCM, header X-Options (JSON;
                    {"language", "prompt", "model", "task"} — task "translate" = Whisper's translate task,
                    any language -> English, default "transcribe";
                    "words": true adds a top-level OpenAI-shaped `words` [{word,start,end}], Whisper only)
  POST /unload      free the model now
  POST /config      idle unload per kind (MI, #64n–p; docs/API-CONTRACT.md → "Idle unload per kind"):
                    {"whisper_idle_unload_min"|"text_idle_unload_min": 1-1440|"never", "whisper_floor_min": 0-1440,
                    legacy "idle_unload_min": 0-1440}; saved in $WORKER_DATA_DIR/idle.json. No TTS here, so
                    "tts_idle_unload_min" is refused (not_on_this_worker).
  POST /detect      body = PCM, optional X-Options {"model"}
  POST /text/generate  {"system", "user", "max_tokens"} -> one clean-up batch from the built-in mlx-lm model
                       (P3.8 S5; 409 while a transcription runs; untested on Linux — no mlx there)
  POST /text/context   {"n_ctx": 8192|16384|32768} -> the built-in's request budget and the fresh `text_model`
                       block (#44f; drops a resident text model, so the next clean-up starts at the new size)

Models (decision 24/26): X-Options `model` (repo id or short name, default MODEL_ID) picks the model per request;
up to WORKER_MAX_LOADED (2) stay loaded, least recently used dropped first, and each is unloaded after
the whisper idle timer (the owner's saved value, else MODEL_IDLE_UNLOAD_MIN, else 5 minutes; "never" = no timer). /health lists the known models (id, name, size, present, loaded).
Models live in ~/.lmstudio/models when LM Studio is installed, else in the app models folder.
P11 S1b: when the Parakeet add-on (.worker-env/parakeet, `make setup-parakeet`) and mlx-community/parakeet-tdt-0.6b-v2
are both on disk, that model is one more row (engine "parakeet", English only: other languages and translate answer 400).
Prompt shaping (Arabic lead-in) and the repeat-collapse filter live in the app, so the
worker only runs the model with the skill's decoding settings.
"""
import gc
import hashlib
import hmac
import importlib.util
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import mlx.core as mx
import numpy as np

PAIRED_TOKENS_VERSION = 1   # the setup agent greps for this marker: a worker without it cannot pair (keep in sync)

HOST = os.environ.get("WORKER_HOST", "127.0.0.1")
PORT = int(os.environ.get("WORKER_PORT", "9001"))
TOKEN = os.environ.get("WORKER_TOKEN", "")
# Models live in the LM Studio folder when LM Studio is installed, else in the app models folder (decision 26).
LMSTUDIO_ROOT = os.path.expanduser("~/.lmstudio/models")
APP_MODELS_ROOT = os.path.expanduser(os.environ.get("WORKER_APP_MODELS_DIR",
                                                    "~/Library/Application Support/Whisper ASR/models"))
if os.environ.get("MODELS_ROOT"):
    MODELS_ROOT, MODELS_ROOT_KIND = os.path.expanduser(os.environ["MODELS_ROOT"]), "custom"
elif os.path.isdir(os.path.expanduser("~/.lmstudio")):
    MODELS_ROOT, MODELS_ROOT_KIND = LMSTUDIO_ROOT, "lmstudio"
else:
    MODELS_ROOT, MODELS_ROOT_KIND = APP_MODELS_ROOT, "app"
# Known models: repo id -> (short name, expected download size). The short name is what the app sends.
KNOWN_MODELS = {
    "mlx-community/whisper-large-v3-turbo": ("large-v3-turbo", 1_613_977_880),
    "mlx-community/whisper-large-v3-mlx": ("large-v3", 3_083_522_487),     # weights.npz (decision 24)
}
MODEL_ID = os.environ.get("MODEL_ID", "mlx-community/whisper-large-v3-turbo")   # the default model
MODEL_NAME = KNOWN_MODELS.get(MODEL_ID, (MODEL_ID.rsplit("/", 1)[-1],))[0]
MODEL_PATH = os.path.expanduser(os.environ.get("MODEL_PATH", os.path.join(MODELS_ROOT, MODEL_ID)))
# Only these repos may be downloaded via POST /download (exact repo ids).
# #68: the Arabic-dialect Turbo (Apache-2.0). The checkpoint is a public HF fine-tune, fetched anonymously at a pinned
# revision and converted to MLX here (no MLX copy exists). Constants are copied from worker/cuda/models.py (a test
# fails if the two drift); the row's `id` is the short name, as the CUDA worker's and Parakeet's.
TURBO_AR_ID = "large-v3-turbo-ar"
TURBO_AR_REPO = "oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2"
TURBO_AR_NAMES = (TURBO_AR_ID, "turbo-ar", TURBO_AR_REPO)
TURBO_AR_REVISION = "b12b09bc6601f2116410ccc9716596de0301c24a"
TURBO_AR_SHA256 = "8275bbcf030713296e2c70e596b6495a3b1e96f8279fa3bd59a38b26cc1f0834"   # of model.safetensors
TURBO_AR_FILES = ("config.json", "model.safetensors")         # the only files fetched (the conversion reads these)
TURBO_AR_NEED_BYTES = 5_000_000_000       # fp32 source (3.24 GB) + the float16 result (1.6 GB) on disk at once
TURBO_AR_CONVERT_NEED_BYTES = 2_000_000_000   # the result only, when the source is already kept
TURBO_AR_LABEL = "Whisper Turbo · Arabic dialects"
TURBO_AR_DOWNLOAD_BYTES = 3_235_581_408      # the fp32 checkpoint, shown until the folder is read
TURBO_AR_SINUSOID_TOLERANCE = 0.05           # encoder.embed_positions must be Whisper's sinusoids (measured 0.0027)
TURBO_AR_ALIGNMENT_HEADS = [[2, 4], [2, 11], [3, 3], [3, 6], [3, 11], [3, 14]]
TURBO_AR_PATH = os.path.join(MODELS_ROOT, TURBO_AR_REPO + "-mlx")      # `.src` / `.tmp` siblings while it is made
DOWNLOAD_ALLOWLIST = tuple(x.strip() for x in os.environ.get(
    "WORKER_DOWNLOAD_ALLOWLIST", ",".join([*KNOWN_MODELS, TURBO_AR_ID])).split(",") if x.strip())
SUGGESTED_SIZE = KNOWN_MODELS["mlx-community/whisper-large-v3-turbo"][1]
# P11 S1b: Parakeet TDT 0.6B v2 (English only, parakeet-mlx). It is a model row like the Whisper ones, but only when the
# add-on (packages in PARAKEET_ENV, `make setup-parakeet`) and the weights are both on disk: otherwise the worker simply
# does not list it. It has no download route (not in DOWNLOAD_ALLOWLIST): the weights come from LM Studio's folder or
# the app models folder. Packages are lazy-imported from the END of sys.path, so ~/whisper-env's own always win.
PARAKEET_ID = "mlx-community/parakeet-tdt-0.6b-v2"
PARAKEET_NAME = "parakeet-tdt-0.6b-v2"
PARAKEET_ALIASES = ("parakeet-v2", "parakeet")
PARAKEET_LICENCE = "cc-by-4.0"
PARAKEET_SIZE = 2_471_000_000      # the F32 safetensors on the Hub, shown until the folder is read


def _parakeet_env(env=None):
    """The add-on folder, resolved exactly as worker/setup.sh does: PARAKEET_ENV_DIR, else $WORKER_ENV_DIR/parakeet,
    else <repo>/.worker-env/parakeet."""
    env = os.environ if env is None else env
    if env.get("PARAKEET_ENV_DIR"):
        return os.path.expanduser(env["PARAKEET_ENV_DIR"])
    base = env.get("WORKER_ENV_DIR") or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                     ".worker-env")
    return os.path.join(os.path.expanduser(base), "parakeet")


PARAKEET_ENV = _parakeet_env()
# Long audio: the library's own windowed path, re-done on arrays (it only takes a file path): 120 s windows with a
# 15 s overlap merged on tokens, then sentences of at most ~15 s become the transcript segments (PARAKEET-PLAN 4.3/4.4).
PARAKEET_LONG_MB = 3300            # measured MLX peak (active+cache) on a 861 s clip: 3.26 GB; the row's `need_mb_long`
PARAKEET_LONG_AUDIO_S = 120        # where "long" starts, as on the CUDA row (one window)
PARAKEET_WINDOW_S = 120.0
PARAKEET_OVERLAP_S = 15.0
PARAKEET_SENTENCE_MAX_S = 15.0
PARAKEET_SILENCE_GAP_S = 1.0
MAX_LOADED = int(os.environ.get("WORKER_MAX_LOADED", "2"))   # models kept in GPU memory at once (LRU)
# P3.8 S5: the built-in text model (mlx-lm) the app uses for Clean up. Mac only — owner decision D1: a CUDA
# worker keeps its VRAM for Whisper. Loaded on the first POST /text/generate, unloaded after the text idle
# timer (saved value, else TEXT_IDLE_UNLOAD_MIN, else 5 min; "never" = no timer), so it does not hold memory.
TEXT_MODEL_ID = os.environ.get("TEXT_MODEL_ID", "mlx-community/Qwen2.5-3B-Instruct-4bit")
TEXT_MODEL_PATH = os.path.expanduser(os.environ.get("TEXT_MODEL_PATH", os.path.join(MODELS_ROOT, TEXT_MODEL_ID)))
# #44f: the built-in's context, the same three choices the CUDA worker offers, 16K by default. mlx-lm loads a
# model with its own trained context, so this cannot shrink a KV cache the way llama.cpp's `n_ctx` does; here it
# is the **request budget**: `POST /text/generate` refuses a batch that would not fit (413, never truncated), and
# the `max_input_chars`/`safe_batch_chars` published in `/health` are derived from it. `POST /text/context`
# switches it (dropping a resident model, so the next clean-up starts at the new budget).
TEXT_N_CTX_OPTIONS = (8192, 16384, 32768)
TEXT_N_CTX_DEFAULT = 16384
TEXT_CTX_MARGIN_TOKENS = 256      # the chat template's own tokens, plus room for the runtime's accounting
TEXT_CHARS_PER_TOKEN = 2          # the worst case we plan for (Arabic/CJK ~2, English ~4): never optimistic
TEXT_MIN_REPLY_TOKENS = 256       # a prompt that leaves less than this for the answer is not worth sending
TEXT_SAFE_REPLY_TOKENS = 1024     # the app asks for `1024 + len // 2` back (cleanup.max_tokens_for)
TEXT_MAX_SYSTEM_CHARS = 8000      # the instruction block stays small; the app's own is ~400 characters
# What `/health` `text_model.models[].download` says when nothing can be downloaded (the native worker has no
# download route for the built-in model: it must already be in the models folder).
IDLE_TEXT_DOWNLOAD = {"status": "idle", "model_id": None, "bytes": 0, "total": None, "error": None}


def _load_idletimers():
    """The CUDA worker's pure-stdlib `idletimers` (validation, defaults, idle.json, the /health row), loaded by
    path so both workers speak exactly one wire format (MI, #64n–p). Nothing else from worker/cuda is imported."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cuda", "idletimers.py")
    if not os.path.exists(path):
        raise SystemExit(f"ERROR the native worker needs {path} (idle unload per kind, shared with the CUDA "
                         "worker); it is missing — restore it from git (git checkout -- worker/cuda/idletimers.py)")
    spec = importlib.util.spec_from_file_location("whisper_worker_idletimers", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The Mac worker loads worker/cuda/idletimers.py by path (not `import`): keep that file next to this one.
idletimers = _load_idletimers()


def _load_paired_tokens():
    """worker/paired_tokens.py (stdlib only), loaded by path like `idletimers`: the per-app tokens of remote apps."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "paired_tokens.py")
    if not os.path.exists(path):
        raise SystemExit(f"ERROR the native worker needs {path} (paired apps); it is missing — restore it from git "
                         "(git checkout -- worker/paired_tokens.py)")
    spec = importlib.util.spec_from_file_location("whisper_worker_paired_tokens", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


paired_tokens = _load_paired_tokens()
# MI: where the owner's idle timers are saved (`idle.json`). Outside the repo, so a re-clone keeps them.
DATA_DIR = os.path.expanduser(os.environ.get("WORKER_DATA_DIR",
                                             "~/Library/Application Support/Whisper ASR/worker"))
PAIRED = paired_tokens.PairedStore(paired_tokens.file_path(DATA_DIR))       # #50 S2: remote apps' tokens
PAIRED_POLL_S = float(os.environ.get("WORKER_PAIRED_POLL_S", "5"))          # how often the LAN listener is synced
# What a paired (remote) app may NOT call: they change this Mac owner's settings or stop the worker.
PAIRED_FORBIDDEN = ("/config", "/text/context", "/shutdown")
# Keys dropped from a paired app's /health: where things live on this Mac is nobody else's business.
PAIRED_HIDE_KEYS = frozenset({"model_path", "models_root", "models_root_kind", "path"})
# The kinds this worker does not have at all: their `/config` key is refused (contract: `not_on_this_worker`).
IDLE_NOT_HERE = {"tts": "not_on_this_worker"}


def _idle_env(env=None):
    """The env `idletimers` reads, from this worker's own names: MODEL_IDLE_UNLOAD_MIN (the Mac's name, in .env)
    or WHISPER_IDLE_UNLOAD_MIN for Whisper, TEXT_IDLE_UNLOAD_MIN for the text model (<= 0 there = never)."""
    source = os.environ if env is None else env
    return {"WHISPER_IDLE_UNLOAD_MIN": source.get("MODEL_IDLE_UNLOAD_MIN") or source.get("WHISPER_IDLE_UNLOAD_MIN")
            or "",
            "TEXT_IDLE_UNLOAD_MIN": source.get("TEXT_IDLE_UNLOAD_MIN") or ""}


# Read at import, so a saved "never" or 60 min is in force from the first second (saved beats the env).
IDLE = idletimers.IdleSettings(DATA_DIR, env=_idle_env()).load()
# One `/config` at a time: validate -> save -> apply must not interleave with another request's.
IDLE_CONFIG_LOCK = threading.Lock()

# Test hook for the app's watchdog (never set for the default worker): the first /transcribe after start hangs,
# once per marker file, so a supervised restart doesn't stall again.
DEBUG_STALL_ONCE = os.environ.get("WORKER_DEBUG_STALL_ONCE") == "1"
STALL_MARKER = os.environ.get("WORKER_DEBUG_STALL_MARKER",
                              os.path.join(os.environ.get("TMPDIR", "/tmp"), f"whisper-worker-stalled-{os.environ.get('WORKER_PORT', '9001')}"))  # config.json + weights.safetensors of mlx-community/whisper-large-v3-turbo
BACKEND = "mlx"
SAMPLE_RATE = 16000
# 6 h of float32 PCM; anything larger is rejected before reading the body.
MAX_BODY_BYTES = int(os.environ.get("WORKER_MAX_BODY_BYTES", str(6 * 3600 * SAMPLE_RATE * 4)))
MAX_PROMPT_CHARS = 2000

log = logging.getLogger("worker")


def _now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _iso(epoch):
    """Epoch seconds -> `2026-10-31T10:00:00Z` (display only)."""
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def model_present(path=None):
    """True if the model folder has config.json and a weights file (mlx_whisper.load_models reads
    weights.safetensors, else weights.npz)."""
    path = MODEL_PATH if path is None else path
    return os.path.isfile(os.path.join(path, "config.json")) and any(
        os.path.isfile(os.path.join(path, w)) for w in ("weights.safetensors", "weights.npz"))


def text_model_present(path=None):
    """True when the built-in text model folder looks loadable (mlx-lm accepts a local HF/MLX folder)."""
    path = TEXT_MODEL_PATH if path is None else path
    if not os.path.isfile(os.path.join(path, "config.json")):
        return False
    return any(os.path.isfile(os.path.join(path, w)) for w in
               ("model.safetensors", "model.safetensors.index.json", "weights.safetensors", "weights.npz"))


def is_parakeet(model_id):
    return model_id == PARAKEET_ID


def parakeet_weights_present(path=None):
    path = os.path.join(MODELS_ROOT, PARAKEET_ID) if path is None else path
    return os.path.isfile(os.path.join(path, "config.json")) and os.path.isfile(
        os.path.join(path, "model.safetensors"))


def parakeet_addon_present():
    return os.path.isdir(os.path.join(PARAKEET_ENV, "parakeet_mlx"))


def parakeet_available():
    """The add-on and the weights are both on disk. Anything less and Parakeet is not listed (owner decision)."""
    return parakeet_addon_present() and parakeet_weights_present()


def is_turbo_ar(model_id):
    return model_id == TURBO_AR_ID


def source_convertible(dest=TURBO_AR_PATH):
    """A downloaded fp32 checkpoint is kept in `<dest>.src` and only needs converting (`POST /download/convert`)."""
    return os.path.isfile(os.path.join(dest + ".src", "model.safetensors")) and not model_present(dest)


def clean_turbo_ar_leftovers(dest=None):
    """At start-up: a `.tmp` is a conversion that died with the worker; a `.src` beside a finished model is dead weight."""
    dest = dest or TURBO_AR_PATH
    shutil.rmtree(dest + ".tmp", ignore_errors=True)
    if model_present(dest):
        shutil.rmtree(dest + ".src", ignore_errors=True)


def present_for(model_id, path):
    """The model's files are on disk (Parakeet's weights are `model.safetensors`, Whisper's `weights.*`)."""
    return parakeet_weights_present(path) if is_parakeet(model_id) else model_present(path)


def model_ids():
    """Models this worker knows: the default, the known ones and anything allowlisted (in that order), then
    Parakeet when it is installed (add-on + weights)."""
    ids = [MODEL_ID, *KNOWN_MODELS, *DOWNLOAD_ALLOWLIST]
    if parakeet_available():
        ids.append(PARAKEET_ID)
    return list(dict.fromkeys(ids))


def path_for(model_id):
    if model_id == MODEL_ID:
        return MODEL_PATH
    if is_turbo_ar(model_id):
        return TURBO_AR_PATH
    dest = os.path.join(MODELS_ROOT, model_id)
    if not os.path.realpath(dest).startswith(os.path.realpath(MODELS_ROOT) + os.sep):
        raise HttpError(400, "invalid model id")
    return dest


def resolve_model(value):
    """A request's `model` (repo id or short name; None = default) -> repo id. Unknown -> 400."""
    if value in (None, ""):
        return MODEL_ID
    if not isinstance(value, str):
        raise HttpError(400, "model must be a string")
    for mid in model_ids():
        if value == mid or value == KNOWN_MODELS.get(mid, (None,))[0]:
            return mid
        if is_parakeet(mid) and value in (PARAKEET_NAME, *PARAKEET_ALIASES):
            return mid
        if is_turbo_ar(mid) and value in TURBO_AR_NAMES:
            return mid
    raise HttpError(400, f"unknown model: {value!r}; known: {', '.join(model_ids())}")


def _dir_bytes(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


_AR_SUBS = [(r"\.layers\.(\d+)\.", r".blocks.\1."), ("self_attn_layer_norm", "attn_ln"),
            ("encoder_attn_layer_norm", "cross_attn_ln"), (r"\bfc1\b", "mlp1"), (r"\bfc2\b", "mlp2"),
            ("final_layer_norm", "mlp_ln"),
            *[(f"{hf}\\.{p}_proj", f"{mlx}.{n}") for hf, mlx in (("self_attn", "attn"), ("encoder_attn", "cross_attn"))
              for p, n in (("q", "query"), ("k", "key"), ("v", "value"), ("out", "out"))]]
_AR_RENAMES = {"decoder.embed_positions.weight": "decoder.positional_embedding",
               "decoder.embed_tokens.weight": "decoder.token_embedding.weight",
               "encoder.layer_norm.weight": "encoder.ln_post.weight", "encoder.layer_norm.bias": "encoder.ln_post.bias",
               "decoder.layer_norm.weight": "decoder.ln.weight", "decoder.layer_norm.bias": "decoder.ln.bias"}


def _ar_key(key):
    """A Hugging Face Whisper tensor name (without `model.`) -> mlx_whisper's."""
    if key in _AR_RENAMES:
        return _AR_RENAMES[key]
    for pattern, repl in _AR_SUBS:
        key = re.sub(pattern, repl, key)
    return key


def convert_checkpoint(src, out):
    """Hugging Face Whisper checkpoint in `src` (config.json + model.safetensors) -> an mlx_whisper folder in `out`
    (config.json + weights.safetensors, float16), one tensor at a time. The encoder's positional table is dropped
    (mlx_whisper computes the sinusoids) after checking it is Whisper's own; the result must strict-load. Raises on
    anything unexpected: the caller keeps `src` and discards `out`."""
    from mlx_whisper import whisper
    with open(os.path.join(src, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f)
    dims = {"n_mels": cfg["num_mel_bins"], "n_audio_ctx": cfg["max_source_positions"], "n_audio_state": cfg["d_model"],
            "n_audio_head": cfg["encoder_attention_heads"], "n_audio_layer": cfg["encoder_layers"],
            "n_vocab": cfg["vocab_size"], "n_text_ctx": cfg["max_target_positions"], "n_text_state": cfg["d_model"],
            "n_text_head": cfg["decoder_attention_heads"], "n_text_layer": cfg["decoder_layers"]}
    weights = mx.load(os.path.join(src, "model.safetensors"))      # lazy: each tensor is read when it is evaluated
    converted, checked = {}, False
    for name in list(weights):
        tensor = weights.pop(name)
        key = name.removeprefix("model.")
        if key == "proj_out.weight":            # tied to the token embedding
            continue
        if key == "encoder.embed_positions.weight":
            want = whisper.sinusoids(dims["n_audio_ctx"], dims["n_audio_state"])
            if tensor.shape != want.shape or float(mx.abs(tensor.astype(mx.float32) - want).max()) > TURBO_AR_SINUSOID_TOLERANCE:
                raise ValueError("encoder.embed_positions is not Whisper's sinusoids")
            checked = True
            continue
        if key.startswith("encoder.conv") and tensor.ndim == 3:
            tensor = tensor.transpose(0, 2, 1)
        converted[_ar_key(key)] = tensor.astype(mx.float16)
        mx.eval(converted[_ar_key(key)])
    if not checked:
        raise ValueError("encoder.embed_positions.weight is missing")
    converted["alignment_heads"] = mx.array(TURBO_AR_ALIGNMENT_HEADS, dtype=mx.int64)
    os.makedirs(out, exist_ok=True)
    mx.save_safetensors(os.path.join(out, "weights.safetensors"), converted)
    with open(os.path.join(out, "config.json"), "w", encoding="utf-8") as f:
        json.dump({**dims, "model_type": "whisper"}, f, indent=2)
    del converted, weights
    gc.collect()
    model = whisper.Whisper(whisper.ModelDimensions(**dims), mx.float16)      # strict load: no missing, no extra
    saved = mx.load(os.path.join(out, "weights.safetensors"))
    model.alignment_heads = saved["alignment_heads"]     # its length is the checkpoint's own, not the default's
    model.load_weights(list(saved.items()), strict=True)
    mx.eval(model.parameters())


def _sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 24), b""):
            digest.update(chunk)
    return digest.hexdigest()


class Downloader:
    """POST /download: huggingface_hub.snapshot_download (already in ~/whisper-env) into MODELS_ROOT/<repo_id>,
    run in a child process of the same interpreter so POST /download/cancel can stop it.
    Progress = bytes on disk under the target folder / total size from the Hub's file metadata.

    The Arabic-dialect Turbo (#68) goes downloading -> verifying -> converting: its three files are fetched anonymously at
    the pinned revision into `<dest>.src`, hashed, converted in a second child into `<dest>.tmp`, and `.tmp` is renamed to
    `<dest>` only once the child's strict-load self-check passed; then `.src` goes. A cancel or failure while converting
    keeps `.src` (`source_convertible`), so `POST /download/convert` only converts."""

    CHILD = ("import sys\nfrom huggingface_hub import snapshot_download\n"
             "snapshot_download(repo_id=sys.argv[1], local_dir=sys.argv[2])\n")
    AR_CHILD = ("import sys\nfrom huggingface_hub import hf_hub_download\n"
                "for name in sys.argv[4:]:\n"
                "    hf_hub_download(sys.argv[1], name, revision=sys.argv[2], local_dir=sys.argv[3], token=False)\n")
    CONVERT_CHILD = ("import os, sys, threading, time\nsys.path.insert(0, sys.argv[1])\nimport worker\n"
                     "def _orphan(p=os.getppid()):\n"
                     "    while os.getppid() == p:\n        time.sleep(2)\n    os._exit(1)\n"   # the worker died
                     "threading.Thread(target=_orphan, daemon=True).start()\n"
                     "try:\n    worker.convert_checkpoint(sys.argv[2], sys.argv[3])\n"
                     "except Exception as e:\n    sys.exit(f'{type(e).__name__}: {e}')\n")

    def __init__(self):
        self.lock = threading.Lock()
        self.proc = None
        self.converting_since = None
        self.run = 0                  # the current run's token: a stale thread must not touch a newer run
        self.convert_only = False
        self.state = {"status": "idle", "model_id": None, "bytes": 0, "total": None, "error": None,
                      "path": None, "started_at": None, "finished_at": None,
                      "phase": None, "code": None, "elapsed_s": None}

    def command(self, model_id, dest):
        if is_turbo_ar(model_id):
            return [sys.executable, "-c", self.AR_CHILD, TURBO_AR_REPO, TURBO_AR_REVISION, dest, *TURBO_AR_FILES]
        return [sys.executable, "-c", self.CHILD, model_id, dest]

    def convert_command(self, src, out):
        return [sys.executable, "-c", self.CONVERT_CHILD, os.path.dirname(os.path.abspath(__file__)), src, out]

    def snapshot(self):
        with self.lock:
            st = dict(self.state)
            since = self.converting_since
        if st["status"] == "running" and st["path"]:
            ar = is_turbo_ar(st["model_id"])
            if st["phase"] == "downloading":
                st["bytes"] = _dir_bytes(st["path"] + ".src" if ar else st["path"])
            elif ar:
                st["bytes"] = st["total"]
            if st["phase"] == "converting" and since:
                st["elapsed_s"] = int(time.time() - since)
        return st

    def start(self, model_id, convert_only=False):
        if model_id not in DOWNLOAD_ALLOWLIST:
            raise HttpError(403, f"model_id not allowed; allowed: {', '.join(DOWNLOAD_ALLOWLIST)}")
        dest = os.path.realpath(path_for(model_id) if is_turbo_ar(model_id) else os.path.join(MODELS_ROOT, model_id))
        if not dest.startswith(os.path.realpath(MODELS_ROOT) + os.sep):
            raise HttpError(400, "invalid model_id")
        os.makedirs(MODELS_ROOT, exist_ok=True)       # the app models folder may not exist yet
        with self.lock:
            if self.state["status"] == "running":
                raise HttpError(409, f"a download is already running ({self.state['model_id']})")
            if model_present(dest):  # never re-download or touch a model that is already there
                size = _dir_bytes(dest)
                self.state.update(status="done", model_id=model_id, bytes=size, total=size, error=None,
                                  path=dest, started_at=_now_iso(), finished_at=_now_iso(),
                                  phase=None, code=None, elapsed_s=None)
                return dict(self.state)
            if convert_only and not (is_turbo_ar(model_id) and source_convertible(dest)):
                raise HttpError(409, "no downloaded checkpoint is kept for this model: download it instead", "no_source")
            if is_turbo_ar(model_id):
                need = TURBO_AR_CONVERT_NEED_BYTES if convert_only else TURBO_AR_NEED_BYTES - _dir_bytes(dest + ".src")
                free = shutil.disk_usage(MODELS_ROOT).free
                if free < need:
                    raise HttpError(409, f"not enough free disk space: {need >> 20} MB needed, {free >> 20} MB free",
                                    "disk_full")
            self.run += 1
            token = self.run
            self.convert_only = convert_only
            self.state.update(status="running", model_id=model_id, bytes=0, total=None, error=None, path=dest,
                              started_at=_now_iso(), finished_at=None, code=None, elapsed_s=None,
                              phase="verifying" if convert_only else "downloading")
        if is_turbo_ar(model_id):
            target, args = self._run_ar, (model_id, dest, convert_only, token)
        else:
            target, args = self._run, (model_id, dest, token)
        threading.Thread(target=target, args=args, daemon=True, name="download").start()
        return self.snapshot()

    def cancel(self):
        with self.lock:
            if self.state["status"] != "running":
                raise HttpError(409, "no download is running")
            self.state["status"] = "cancelled"
            proc, dest, phase, model_id = self.proc, self.state["path"], self.state["phase"], self.state["model_id"]
            convert_only = self.convert_only
            self.state["phase"] = None
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(10)
            except subprocess.TimeoutExpired:
                proc.kill()
        if is_turbo_ar(model_id):
            self._remove_ar(dest, keep_source=convert_only or phase != "downloading")
        else:
            self._remove_partial(dest)
        with self.lock:
            self.state.update(bytes=0, finished_at=_now_iso())
        log.info("download cancelled, partial files removed: %s", dest)
        return self.snapshot()

    @staticmethod
    def _remove_partial(dest):
        root = os.path.realpath(MODELS_ROOT) + os.sep
        if dest and os.path.realpath(dest).startswith(root) and not model_present(dest):
            shutil.rmtree(dest, ignore_errors=True)

    @staticmethod
    def _remove_ar(dest, keep_source):
        shutil.rmtree(dest + ".tmp", ignore_errors=True)
        if not keep_source:
            shutil.rmtree(dest + ".src", ignore_errors=True)

    def _live(self, token):
        """Under `self.lock`: this run is the current one and still running."""
        return self.run == token and self.state["status"] == "running"

    def _run(self, model_id, dest, token):
        try:
            from huggingface_hub import HfApi
            info = HfApi().model_info(model_id, files_metadata=True)
            total = sum((s.size or 0) for s in (info.siblings or []))
            os.makedirs(dest, exist_ok=True)
            with self.lock:
                if not self._live(token):
                    return
                self.state["total"] = total or None
                self.proc = subprocess.Popen(self.command(model_id, dest), stdout=subprocess.DEVNULL,
                                             stderr=subprocess.PIPE, text=True)
                proc = self.proc
            log.info("download %s -> %s (%d MB)", model_id, dest, total >> 20)
            _, err = proc.communicate()
            with self.lock:
                if not self._live(token):
                    return
                if proc.returncode == 0 and model_present(dest):
                    self.state.update(status="done", bytes=_dir_bytes(dest), finished_at=_now_iso(), phase=None)
                else:
                    self.state.update(status="failed", finished_at=_now_iso(), code="download_failed",
                                      error=(err or f"exit {proc.returncode}").strip()[-500:])
            log.info("download %s finished: %s", model_id, self.state["status"])
        except Exception as e:  # network, auth, disk: report, never crash the worker
            log.exception("download %s failed", model_id)
            with self.lock:
                if self._live(token):
                    self.state.update(status="failed", error=f"{type(e).__name__}: {e}"[:500],
                                      finished_at=_now_iso(), code="download_failed")
        finally:
            with self.lock:
                if self.run == token:
                    self.proc = None

    def _spawn(self, cmd, token):
        """Run a child to its end: None when the download was cancelled meanwhile, else (returncode, stderr)."""
        with self.lock:
            if not self._live(token):
                return None
            self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
            proc = self.proc
        _, err = proc.communicate()
        with self.lock:
            return (proc.returncode, (err or "").strip()[-500:]) if self._live(token) else None

    def _fail(self, code, error, keep_source, token):
        with self.lock:
            if not self._live(token):
                return
            self.state.update(status="failed", code=code, error=error, finished_at=_now_iso())
            dest = self.state["path"]
        self._remove_ar(dest, keep_source)

    def _run_ar(self, model_id, dest, convert_only, token):
        src, tmp = dest + ".src", dest + ".tmp"
        try:
            with self.lock:
                self.state["total"] = TURBO_AR_DOWNLOAD_BYTES
            if not convert_only:
                os.makedirs(src, exist_ok=True)
                log.info("download %s -> %s", model_id, src)
                res = self._spawn(self.command(model_id, src), token)
                if res is None:
                    return
                if res[0] != 0 or not os.path.isfile(os.path.join(src, "model.safetensors")):
                    return self._fail("download_failed", res[1] or f"exit {res[0]}", False, token)
                with self.lock:
                    if self._live(token):
                        self.state["phase"] = "verifying"
            if _sha256_of(os.path.join(src, "model.safetensors")) != TURBO_AR_SHA256:
                return self._fail("checksum_mismatch", "sha256 mismatch, bad files removed: model.safetensors",
                                  False, token)
            with self.lock:
                if not self._live(token):
                    return
                self.state["phase"] = "converting"
                self.converting_since = time.time()
            shutil.rmtree(tmp, ignore_errors=True)
            res = self._spawn(self.convert_command(src, tmp), token)
            if res is None:
                return
            if res[0] != 0:
                return self._fail("conversion_failed", f"conversion failed: {res[1] or 'exit ' + str(res[0])}",
                                  True, token)
            with self.lock:
                if not self._live(token):
                    return
                os.rename(tmp, dest)               # atomic: the folder is either absent or complete
                shutil.rmtree(src, ignore_errors=True)
                self.state.update(status="done", phase=None, bytes=_dir_bytes(dest), finished_at=_now_iso(),
                                  elapsed_s=int(time.time() - self.converting_since))
            log.info("download %s finished: converted", model_id)
        except Exception as e:  # disk, hashing, rename: report, never crash the worker
            log.exception("download %s failed", model_id)
            converting = self.state["phase"] == "converting"
            self._fail("conversion_failed" if converting else "download_failed", f"{type(e).__name__}: {e}"[:500],
                       converting, token)
        finally:
            with self.lock:
                if self.run == token:
                    self.proc = None


DOWNLOADER = Downloader()


def _parse_text_n_ctx(value):
    """`TEXT_N_CTX` -> one of TEXT_N_CTX_OPTIONS, else the 16K default (never raises)."""
    try:
        n_ctx = int(float(value))
    except (TypeError, ValueError):
        return TEXT_N_CTX_DEFAULT
    return n_ctx if n_ctx in TEXT_N_CTX_OPTIONS else TEXT_N_CTX_DEFAULT


# GS-2: MLX's own overhead on top of a Whisper model's weights (an estimate; the CUDA worker measures its own).
NEED_OVERHEAD_MB = 300


def need_mb_for(model_id, size):
    """The resident estimate: weights + overhead. Parakeet's F32 file is loaded as bfloat16 (half; ~1.2 GB measured)."""
    if not size:
        return None
    return (int(size) >> (21 if is_parakeet(model_id) else 20)) + NEED_OVERHEAD_MB


def free_mem_mb():
    """Free physical memory in MB (the Mac's unified memory is the whole machine's), None when unreadable.

    macOS rejects `SC_AVPHYS_PAGES` (`sysconf` answers -1, or raises), so a figure that is not positive is
    **unknown**, not a number: it must never reach the card as "free memory" (`W5`)."""
    try:
        mb = int(os.sysconf("SC_AVPHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")) >> 20
    except (AttributeError, OSError, ValueError):
        return None
    return mb if mb > 0 else None


def text_prompt_tokens(system, user):
    """A conservative token count for one request: 2 characters per token, plus the template's own."""
    return (len(system) + len(user) + TEXT_CHARS_PER_TOKEN - 1) // TEXT_CHARS_PER_TOKEN + TEXT_CTX_MARGIN_TOKENS


def text_max_user_chars(system="", n_ctx=TEXT_N_CTX_DEFAULT):
    """The longest `user` accepted next to `system`: the context minus a minimal but usable reply."""
    available = int(n_ctx) - text_prompt_tokens(system, "") - TEXT_MIN_REPLY_TOKENS
    return max(0, available) * TEXT_CHARS_PER_TOKEN


def text_safe_batch_chars(system="", n_ctx=TEXT_N_CTX_DEFAULT):
    """The longest `user` that still leaves the reply the app asks for (`1024 + len // 2`).

    One user character costs one unit of `len + system / 2 + 1280 <= n_ctx`, so this is a character count
    directly. It is **smaller** than the hard bound (`text_max_user_chars`, which answers 413): a batch sized
    to that bound would be refused for its `max_tokens`. This is the figure the console batches to."""
    head = TEXT_CTX_MARGIN_TOKENS + (len(system) + 1) // 2 + TEXT_SAFE_REPLY_TOKENS
    return max(0, int(n_ctx) - head)


def text_max_reply_tokens(system, user, n_ctx=TEXT_N_CTX_DEFAULT):
    """The largest `max_tokens` this prompt can ask for and still keep the whole reply in the context."""
    return max(0, int(n_ctx) - text_prompt_tokens(system, user))


_PARAKEET_IMPORT = threading.Lock()
# A failed import or load is remembered (with a fingerprint of the files it depends on) so every request answers the same
# 503 at once instead of re-running a half-initialised import. A changed add-on or weights folder (a repair, a download)
# changes the fingerprint and allows one fresh try; a restart always does.
_PARAKEET_FAIL = {"key": None, "message": None}


def _parakeet_fingerprint():
    def stat(path):
        try:
            st = os.stat(path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None
    weights = path_for(PARAKEET_ID)
    return (PARAKEET_ENV, stat(os.path.join(PARAKEET_ENV, "parakeet_mlx")), stat(os.path.join(weights, "config.json")),
            stat(os.path.join(weights, "model.safetensors")))


def _parakeet_failed(exc):
    """Remember a failure and return the 503 for it (a clear one-line message, never a traceback)."""
    message = f"parakeet_unavailable: {type(exc).__name__}: {exc}"[:300]
    _PARAKEET_FAIL.update(key=_parakeet_fingerprint(), message=message)
    log.error("parakeet unavailable (cached until the add-on or weights change): %s", message, exc_info=exc)
    return HttpError(503, message)


def _parakeet_cached_failure():
    if _PARAKEET_FAIL["message"] and _PARAKEET_FAIL["key"] == _parakeet_fingerprint():
        return HttpError(503, _PARAKEET_FAIL["message"])
    return None


def parakeet_modules():
    """Import parakeet-mlx from the add-on folder (added at the END of sys.path, once) and return the parts used.
    Any failure (missing, broken or incompatible add-on, not just ImportError) is a 503 `parakeet_unavailable`."""
    with _PARAKEET_IMPORT:
        cached = _parakeet_cached_failure()
        if cached:
            raise cached
        if PARAKEET_ENV not in sys.path:
            sys.path.append(PARAKEET_ENV)
        try:
            import parakeet_mlx
            from parakeet_mlx import alignment, audio, utils
        except Exception as e:     # noqa: BLE001 - e.g. a wheel that cannot load raises OSError/AttributeError
            for name in [m for m in sys.modules if m == "parakeet_mlx" or m.startswith("parakeet_mlx.")]:
                sys.modules.pop(name, None)        # never keep a half-initialised package for the next try
            raise _parakeet_failed(e)
    return {"pkg": parakeet_mlx, "alignment": alignment, "audio": audio, "utils": utils}


def _parakeet_window(model, audio, start, end, mods):
    """One window's tokens, offset to the recording's clock."""
    mel = mods["audio"].get_logmel(audio[start:end], model.preprocessor_config)
    result = model.generate(mel)[0]
    offset = start / SAMPLE_RATE
    for sentence in result.sentences:
        for token in sentence.tokens:
            token.start += offset
            token.end = token.start + token.duration
    return result.tokens


def parakeet_segments(model, pcm):
    """Float32 16 kHz PCM -> `[{start, end, text}]` (sentence segments, offsets in seconds from the PCM start).

    Up to PARAKEET_WINDOW_S the clip is one pass; longer audio is cut into overlapping windows whose tokens are merged
    (contiguous first, longest common subsequence when that fails) exactly as `BaseParakeet.transcribe(chunk_duration=)`
    does it, then split into sentences capped at ~15 s so segments stay about Whisper's length."""
    mods = parakeet_modules()
    al = mods["alignment"]
    cfg = mods["pkg"].DecodingConfig(sentence=al.SentenceConfig(max_duration=PARAKEET_SENTENCE_MAX_S,
                                                               silence_gap=PARAKEET_SILENCE_GAP_S))
    hop = model.preprocessor_config.hop_length
    # float32 on purpose, as the library's own `load_audio` returns it: `get_logmel` views its complex STFT as the
    # audio's dtype, so a bfloat16 input would give 4 reals per bin and break the mel matmul. Only the weights are bf16.
    audio = mx.array(pcm, dtype=mx.float32)
    n = int(audio.shape[0])
    if n < hop:
        return []
    window, overlap = int(PARAKEET_WINDOW_S * SAMPLE_RATE), int(PARAKEET_OVERLAP_S * SAMPLE_RATE)
    if n <= window:
        tokens = _parakeet_window(model, audio, 0, n, mods)
    else:
        tokens = []
        for start in range(0, n, window - overlap):
            end = min(start + window, n)
            if end - start < hop:
                break
            chunk = _parakeet_window(model, audio, start, end, mods)
            if not tokens:
                tokens = chunk
                continue
            try:
                tokens = al.merge_longest_contiguous(tokens, chunk, overlap_duration=PARAKEET_OVERLAP_S)
            except RuntimeError:
                tokens = al.merge_longest_common_subsequence(tokens, chunk, overlap_duration=PARAKEET_OVERLAP_S)
    if not tokens:
        return []
    out = []
    for sentence in al.tokens_to_sentences(tokens, cfg.sentence):
        text = str(sentence.text).strip()
        if text:
            out.append({"start": round(float(sentence.start), 3), "end": round(float(sentence.end), 3),
                        "text": text})
    return out


class ModelState:
    """Owns the model lifecycle. One request at a time (`busy` lock); up to MAX_LOADED models stay loaded
    (least recently used is dropped first) and each one is unloaded after `idle_unload_min` idle minutes.

    MI: `idle_unload_min` is None for "never" (no idle timer; LRU still evicts). `floor_min` is Live's transient
    keep-warm floor (never saved): while > 0 the timer in force is `max(floor, setting)`. Idle time counts from
    the **end** of the last request (`_touch`)."""

    def __init__(self, idle_unload_min):
        self.idle_unload_min = None if idle_unload_min is None else float(idle_unload_min)
        self.floor_min = 0
        self.busy = threading.Lock()
        self.meta = threading.Lock()  # guards cache/used
        self.cache = OrderedDict()    # model id -> loaded model, least recently used first
        self.used = {}                # model id -> epoch seconds of the last request
        self.load_ms = {}             # model id -> the last load's wall time in ms (GPU sharing's reload hint)
        self.started = time.time()
        info = mx.device_info()
        self.device = info.get("device_name", "Apple GPU")
        self.total_mem = int(info.get("memory_size", 0))

    @property
    def loaded(self):
        return bool(self.cache)

    @property
    def last_used(self):
        return max(self.used.values()) if self.used else None

    @staticmethod
    def _load_model(path):
        from mlx_whisper.load_models import load_model
        return load_model(path, dtype=mx.float16)

    @staticmethod
    def _load_parakeet(path):
        """Parakeet from the local folder only (config + weights; no hub call), cast to bfloat16 like the library's
        own loader. Importing the add-on is lazy, so a worker without it still serves Whisper."""
        utils = parakeet_modules()["utils"]
        cached = _parakeet_cached_failure()
        if cached:
            raise cached
        try:
            with open(os.path.join(path, "config.json"), encoding="utf-8") as f:
                config = json.load(f)
            model = utils.from_config(config)
            model.load_weights(os.path.join(path, "model.safetensors"))
            model.set_dtype(mx.bfloat16)
            mx.eval(model.parameters())
        except Exception as e:     # noqa: BLE001 - a corrupt config/weights file or an unsupported model
            raise _parakeet_failed(e)
        return model

    def _model(self, model_id):
        """The loaded model for `model_id` (loading it, and evicting the LRU one beyond MAX_LOADED). Installs a
        Whisper model in mlx_whisper's ModelHolder so mlx_whisper.transcribe uses it instead of loading its own copy;
        Parakeet shares the cache, the LRU and the whisper idle timer but never touches the holder."""
        from mlx_whisper.transcribe import ModelHolder
        path = path_for(model_id)
        with self.meta:
            model = self.cache.get(model_id)
        if model is None:
            # loaded outside `meta` so /health keeps answering (requests are serialised by `busy`)
            t = time.time()
            model = self._load_parakeet(path) if is_parakeet(model_id) else self._load_model(path)
            with self.meta:
                self.load_ms[model_id] = int((time.time() - t) * 1000)
            log.info("model %s loaded in %.1fs, active=%d MB", model_id, time.time() - t,
                     mx.get_active_memory() >> 20)
        with self.meta:
            self.cache[model_id] = model
            self.cache.move_to_end(model_id)
            self.used.setdefault(model_id, time.time())
            evict = [m for m in list(self.cache)[:-MAX_LOADED]] if MAX_LOADED > 0 else []
        for m in evict:
            self.unload(f"LRU (max {MAX_LOADED} loaded)", m)
        if not is_parakeet(model_id):
            ModelHolder.model, ModelHolder.model_path = model, path
        return model, path

    def unload(self, reason, model_id=None):
        """Drop one model (or all) and return GPU memory to the system. True if anything was unloaded."""
        from mlx_whisper import audio
        from mlx_whisper.transcribe import ModelHolder
        with self.meta:
            ids = [m for m in self.cache if model_id in (None, m)]
            if not ids:
                return False
            for m in ids:
                dropped = self.cache.pop(m)
                self.used.pop(m, None)
                if ModelHolder.model is dropped:
                    ModelHolder.model = None
                    ModelHolder.model_path = None
                del dropped
            if not self.cache:
                for fn in ("mel_filters", "hanning"):
                    cached = getattr(audio, fn, None)
                    if cached is not None and hasattr(cached, "cache_clear"):
                        cached.cache_clear()
        gc.collect()
        mx.clear_cache()
        mx.reset_peak_memory()
        log.info("model(s) %s unloaded (%s), active=%d MB", ", ".join(ids), reason, mx.get_active_memory() >> 20)
        return True

    def _touch(self, model_id):
        with self.meta:
            if model_id in self.cache:
                self.used[model_id] = time.time()

    def transcribe(self, pcm, language, prompt, model_id=None, task="transcribe", words=False):
        import mlx_whisper
        model_id = model_id or MODEL_ID
        # P8: "translate" = Whisper's translate task (any language -> English); the app sends it per chunk.
        if task not in ("transcribe", "translate"):
            raise HttpError(400, f"unsupported task: {task!r}")
        if DEBUG_STALL_ONCE and not os.path.exists(STALL_MARKER):
            open(STALL_MARKER, "w").close()
            log.warning("WORKER_DEBUG_STALL_ONCE: simulating a stalled transcription")
            time.sleep(24 * 3600)
        if is_parakeet(model_id):
            return self._transcribe_parakeet(pcm, model_id, task)
        if is_turbo_ar(model_id):     # #68: Arabic only, no vocabulary prompt (the handler refuses anything else first)
            if task != "transcribe":
                raise HttpError(400, f"{TURBO_AR_LABEL} cannot {task}", "task_unsupported")
            language, prompt = "ar", None
        _, path = self._model(model_id)
        t = time.time()
        words = words and task == "transcribe"      # mlx warns that translate word times are unreliable
        extra = {"word_timestamps": True} if words else {}
        try:
            result = mlx_whisper.transcribe(
                pcm,
                path_or_hf_repo=path,
                language=language,
                task=task,
                condition_on_previous_text=False,  # prevents runaway repetition loops
                initial_prompt=prompt or None,
                verbose=None,
                **extra,
            )
        finally:
            self._touch(model_id)
        segments = [{"start": round(float(s["start"]), 3), "end": round(float(s["end"]), 3),
                     "text": str(s["text"]).strip()} for s in result.get("segments", [])]
        out = {
            "language": result.get("language"),
            "task": task,
            "segments": segments,
            "model": model_id,
            "processing_sec": round(time.time() - t, 3),
            "audio_sec": round(len(pcm) / SAMPLE_RATE, 3),
        }
        if words:   # OpenAI shape: one flat top-level list, chunk-relative seconds
            out["words"] = [{"word": str(w["word"]).strip(), "start": round(float(w["start"]), 3),
                             "end": round(float(w["end"]), 3)}
                            for s in result.get("segments", []) for w in s.get("words", [])]
        return out

    def _transcribe_parakeet(self, pcm, model_id, task):
        if task != "transcribe":      # the handler refuses first (400); this is the backstop for direct callers
            raise HttpError(400, f"{PARAKEET_NAME} is English only and cannot {task}", "task_unsupported")
        model, _ = self._model(model_id)
        t = time.time()
        try:
            segments = parakeet_segments(model, pcm)
        finally:
            self._touch(model_id)
        return {"language": "en", "task": "transcribe", "segments": segments, "model": model_id,
                "processing_sec": round(time.time() - t, 3), "audio_sec": round(len(pcm) / SAMPLE_RATE, 3)}

    def detect(self, pcm, model_id=None):
        """Language id on (up to) the first 30 s of `pcm`, exactly as mlx_whisper.transcribe does it
        (log-mel with N_SAMPLES padding -> pad_or_trim to N_FRAMES -> model.detect_language), without a prompt."""
        from mlx_whisper.audio import N_FRAMES, N_SAMPLES, log_mel_spectrogram, pad_or_trim
        model_id = model_id or MODEL_ID
        model, _ = self._model(model_id)
        t = time.time()
        try:
            mel = log_mel_spectrogram(pcm[:N_SAMPLES], n_mels=model.dims.n_mels, padding=N_SAMPLES)
            segment = pad_or_trim(mel, N_FRAMES, axis=-2).astype(mx.float16)
            _, probs = model.detect_language(segment)
        finally:
            self._touch(model_id)
        lang = max(probs, key=probs.get)
        top = sorted(probs.items(), key=lambda kv: -kv[1])[:3]
        return {"language": lang, "probability": round(float(probs[lang]), 4),
                "top": [{"language": k, "probability": round(float(v), 4)} for k, v in top],
                "model": model_id, "processing_sec": round(time.time() - t, 3)}

    def effective_idle_min(self):
        """The timer in force: None for "never", else `max(floor, setting)` while Live's floor is set."""
        if self.idle_unload_min is None:
            return None
        return max(float(self.floor_min), self.idle_unload_min) if self.floor_min else self.idle_unload_min

    def set_idle_minutes(self, minutes):
        """Apply an already validated whisper setting (None = never). The idle clock is **not** reset."""
        self.idle_unload_min = None if minutes is None else float(minutes)
        log.info("whisper idle unload set to %s", "never" if minutes is None else f"{minutes:g} min")

    def set_floor(self, minutes):
        """Live's transient keep-warm floor (0 clears it). Never saved."""
        self.floor_min = max(0, int(minutes))

    def idle_state(self):
        """The whisper kind's facts for `/health` -> `idle` (only `meta`, so it answers while a job runs).

        Counted on the most recently used resident model. `vram_mb` is the MLX estimate the model rows publish
        (weights + NEED_OVERHEAD_MB): unified memory has no per-model figure to read."""
        now = time.time()
        with self.meta:
            ids = list(self.cache)
            latest = max((self.used[m] for m in ids if m in self.used), default=None)
        vram = 0
        for mid in ids:
            path = path_for(mid)
            size = _dir_bytes(path) if present_for(mid, path) else KNOWN_MODELS.get(mid, (None, None))[1]
            vram += need_mb_for(mid, size) or 0
        return {"models": ids, "loaded": bool(ids), "vram_mb": vram if ids else None,
                "idle_for_s": (now - latest) if latest is not None else None,
                "last_used_at": _iso(latest) if latest is not None else None}

    def maybe_idle_unload(self):
        """Unload each model idle for the timer in force (never while a request runs; nothing for "never")."""
        minutes = self.effective_idle_min()
        if minutes is None:
            return
        now = time.time()
        with self.meta:
            due = [m for m in self.cache if now - self.used.get(m, now) >= minutes * 60]
        if due and self.busy.acquire(blocking=False):
            try:
                # Re-check under `busy`: a request that finished between the first look and the acquire has a
                # fresh `used` stamp and must not be unloaded.
                minutes = self.effective_idle_min()
                if minutes is None:
                    return
                now = time.time()
                with self.meta:
                    due = [m for m in self.cache if now - self.used.get(m, now) >= minutes * 60]
                for m in due:
                    self.unload(f"idle {(now - self.used.get(m, now)) / 60:.1f} min", m)
            finally:
                self.busy.release()

    def models(self):
        """One row per known model. GS-2 (additive): `need_mb` = what it needs resident — on MLX an **estimate**
        (weights + 300 MB, `need_mb_estimated: true`) — and `last_load_ms`, the last load's time in this process."""
        out = []
        with self.meta:
            loaded = set(self.cache)
            load_ms = dict(self.load_ms)
        for mid in model_ids():
            path = path_for(mid)
            present = present_for(mid, path)
            name, expected = KNOWN_MODELS.get(mid, (mid.rsplit("/", 1)[-1], None))
            if is_parakeet(mid):
                expected = PARAKEET_SIZE
            if is_turbo_ar(mid):
                name, expected = TURBO_AR_LABEL, TURBO_AR_DOWNLOAD_BYTES
            size = _dir_bytes(path) if present else expected
            row = {"id": mid, "name": name, "path": path, "present": present, "loaded": mid in loaded,
                   "size_bytes": size, "default": mid == MODEL_ID,
                   "downloadable": mid in DOWNLOAD_ALLOWLIST,
                   "need_mb": need_mb_for(mid, size),
                   "need_mb_estimated": True, "last_load_ms": load_ms.get(mid),
                   # P11 (additive, the CUDA worker's keys): which engine runs it, in which languages, licence.
                   # `languages: null` = unrestricted (Whisper); `provider` only on a Parakeet row.
                   "engine": "parakeet" if is_parakeet(mid) else "whisper",
                   "languages": ["en"] if is_parakeet(mid) else ["ar"] if is_turbo_ar(mid) else None,
                   "licence": PARAKEET_LICENCE if is_parakeet(mid) else "apache-2.0" if is_turbo_ar(mid) else "mit",
                   # #68 (additive, the CUDA worker's keys): False = the vocabulary prompt is dropped; `converted` =
                   # made on this worker by a conversion; `convertible` = a verified download is kept, only converting is left
                   "promptable": not is_turbo_ar(mid), "converted": is_turbo_ar(mid),
                   "convertible": is_turbo_ar(mid) and source_convertible(path)}
            if is_parakeet(mid):
                # The CUDA worker's row, so the app's lookups work unchanged: `id` is the short name the app sends
                # (`models.WORKER_IDS`); the repo id stays here and is accepted as a request `model` too.
                row["id"], row["repo_id"] = PARAKEET_NAME, mid
                row["provider"] = "mlx"
                row["need_mb_long"] = PARAKEET_LONG_MB
                row["long_audio_s"] = PARAKEET_LONG_AUDIO_S
            if is_turbo_ar(mid):
                row["repo_id"] = TURBO_AR_REPO
            out.append(row)
        return out

    def health(self):
        last = self.last_used
        return {
            "online": True,
            "backend": BACKEND,
            "model_loaded": self.loaded,
            "loaded_models": list(self.cache),
            "max_loaded": MAX_LOADED,
            "busy": self.busy.locked(),
            "device": self.device,
            "runtime": "metal · mlx",
            "model": MODEL_NAME,
            "model_id": MODEL_ID,
            "model_path": MODEL_PATH,
            "model_present": model_present(),
            "models": self.models(),
            "models_root": MODELS_ROOT,
            "models_root_kind": MODELS_ROOT_KIND,
            "dtype": "fp16",
            "active_mem_bytes": int(mx.get_active_memory()),
            "peak_mem_bytes": int(mx.get_peak_memory()),
            "total_mem_bytes": self.total_mem,
            # legacy key: the whisper setting, null for "never" (an older app then stops pushing its value)
            "idle_unload_min": self.idle_unload_min,
            "last_used_at": _iso(last) if last else None,
            "uptime_sec": round(time.time() - self.started, 1),
            "pid": os.getpid(), "started_at": datetime.fromtimestamp(self.started, timezone.utc)
            .isoformat(timespec="seconds").replace("+00:00", "Z"),
            "suggested": {"model_id": MODEL_ID, "size_bytes": SUGGESTED_SIZE,
                          "reason": f"{self.device}, {round(self.total_mem / 2**30)} GB unified memory: "
                                    "large-v3-turbo fp16 on MLX"},
            "download": DOWNLOADER.snapshot(),
            # P3.8 S5: the built-in clean-up model, in the shape apps before #44 read (kept for them)
            "text_models": text_model_info(),
            # #44 C1: the same `text_model` block the CUDA worker publishes, with what a Mac can honestly
            # answer (unified memory is always `room` — owner decision 8). The app's Built-in card reads this.
            "text_model": text_model_block(),
            # MI (#64n–p, additive): each kind's idle timer, whether it is saved, and the countdown
            "idle": idle_block_safe(),
        }


STATE = None  # set in main()


class TextModelState:
    """P3.8 S5: the built-in clean-up model (mlx-lm) — loaded on first use, unloaded after an idle spell.

    It is a separate lock from `ModelState.busy`: `POST /text/generate` is refused while a transcription runs
    (409), so the two never hold the GPU at once; and it is **not** counted in `WORKER_MAX_LOADED`, which
    describes Whisper models. Availability is the model folder only (there is no download route for it yet).

    On the Mac both may be resident between jobs (Whisper ~1.6 GB + the ~2 GB text model), which is why this
    exists on the native worker only (owner decision D1). The mlx-lm path is exercised by the Mac's test run
    only — there is no mlx on Linux, so it is untested there."""

    def __init__(self, idle_unload_min, n_ctx=None):
        self.idle_unload_min = None if idle_unload_min is None else float(idle_unload_min)   # None = never
        self.lock = threading.Lock()
        self.model = None
        self.tokenizer = None
        self.used = None
        self.error = None
        # #44f: the request budget `POST /text/generate` is measured against (TEXT_N_CTX or the 16K default).
        self.n_ctx = int(n_ctx or _parse_text_n_ctx(os.environ.get("TEXT_N_CTX")))

    @property
    def loaded(self):
        return self.model is not None

    def info(self):
        present = text_model_present()
        return {"available": True, "installed": present, "model": TEXT_MODEL_ID, "path": TEXT_MODEL_PATH,
                "loaded": self.loaded, "idle_unload_min": self.idle_unload_min, "n_ctx": self.n_ctx,
                "size_bytes": _dir_bytes(TEXT_MODEL_PATH) if present else None,
                "runtime": "metal · mlx-lm", "error": self.error}

    def set_context(self, n_ctx):
        """Switch the context (#44f). True when a resident model was dropped, so the caller can say so.

        There is no KV cache to resize here: the next clean-up loads (or keeps using) the model and every
        request is bounded by the new budget, so a resident model is dropped to make that unambiguous."""
        if n_ctx not in TEXT_N_CTX_OPTIONS:
            raise HttpError(400, f"n_ctx must be one of {', '.join(str(n) for n in TEXT_N_CTX_OPTIONS)}")
        with self.lock:
            was_loaded = self.unload(f"context change to {n_ctx}")
            previous, self.n_ctx = self.n_ctx, int(n_ctx)
        return was_loaded, previous

    def _load(self):
        from mlx_lm import load
        t = time.time()
        self.model, self.tokenizer = load(TEXT_MODEL_PATH)
        log.info("text model %s loaded in %.1fs, active=%d MB", TEXT_MODEL_ID, time.time() - t,
                 mx.get_active_memory() >> 20)

    def unload(self, reason):
        if self.model is None:
            return False
        self.model = self.tokenizer = None
        gc.collect()
        mx.clear_cache()
        log.info("text model %s unloaded (%s), active=%d MB", TEXT_MODEL_ID, reason, mx.get_active_memory() >> 20)
        return True

    def set_idle_minutes(self, minutes):
        """Apply an already validated text setting (None = never). The idle clock is **not** reset."""
        self.idle_unload_min = None if minutes is None else float(minutes)
        log.info("text idle unload set to %s", "never" if minutes is None else f"{minutes:g} min")

    def idle_state(self):
        """The text kind's facts for `/health` -> `idle`. `busy` = a generation (or load) holds the lock."""
        loaded, used = self.model is not None, self.used
        vram = None
        if loaded and text_model_present():
            vram = _dir_bytes(TEXT_MODEL_PATH) >> 20      # the weights on disk: mlx-lm has no per-model figure
        return {"loaded": loaded, "busy": self.lock.locked(), "models": [TEXT_MODEL_ID] if loaded else [],
                "vram_mb": vram, "idle_for_s": (time.time() - used) if used is not None else None,
                "last_used_at": _iso(used) if used is not None else None}

    def maybe_idle_unload(self):
        minutes = self.idle_unload_min
        if self.model is None or self.used is None or minutes is None:
            return False
        if time.time() - self.used < minutes * 60:
            return False
        if not self.lock.acquire(blocking=False):
            return False
        try:
            if self.model is not None and self.used is not None and \
                    time.time() - self.used >= minutes * 60:
                return self.unload(f"idle {(time.time() - self.used) / 60:.1f} min")
            return False
        finally:
            self.lock.release()

    def generate(self, system, user, max_tokens=1024):
        if not text_model_present():
            raise HttpError(503, f"text_model_not_found: {TEXT_MODEL_PATH}")
        from mlx_lm import generate as mlx_generate
        with self.lock:
            try:
                if self.model is None:
                    self._load()
                messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
                prompt = self.tokenizer.apply_chat_template(messages, add_generation_prompt=True, tokenize=False)
                t = time.time()
                text = mlx_generate(self.model, self.tokenizer, prompt=prompt, max_tokens=max_tokens, verbose=False)
                self.error = None
            except HttpError:
                raise
            except Exception as e:          # a missing mlx-lm, a bad model folder, OOM: report, never crash
                self.error = f"{type(e).__name__}: {e}"[:500]
                log.exception("text model generation failed")
                raise HttpError(500, self.error)
            finally:
                # The idle time counts from the end of the request (MI), a failed one too: a model loaded by a
                # failed generation must still reach its idle unload.
                if self.model is not None:
                    self.used = time.time()
        return {"text": str(text), "model": TEXT_MODEL_ID, "sec": round(time.time() - t, 3)}


TEXT_STATE = None  # set in main()


def _text_idle_min():
    """The text timer in force (None = never): the running state's, else the saved/default value."""
    state = TEXT_STATE
    return state.idle_unload_min if state is not None else IDLE.value("text")


def text_model_info():
    state = TEXT_STATE
    present = text_model_present()
    return {"available": True, "installed": present, "model": TEXT_MODEL_ID, "path": TEXT_MODEL_PATH,
            "loaded": bool(state and state.loaded), "idle_unload_min": _text_idle_min(),
            "n_ctx": int(getattr(state, "n_ctx", None) or TEXT_N_CTX_DEFAULT),
            "size_bytes": _dir_bytes(TEXT_MODEL_PATH) if present else None,
            "runtime": "metal · mlx-lm", "error": getattr(state, "error", None)}


# The runtime probe is cached: /health is polled, and importing mlx-lm costs a second the first time.
_RUNTIME_PROBE = {"lock": threading.Lock(), "caps": None}


def text_runtime_caps(refresh=False):
    """Import mlx-lm once and report what it can do. Never raises and never loads a model.

    `installed` is what `text_model.supported` becomes: offering Built-in on a machine whose env has no mlx-lm
    would be a button that can only fail."""
    with _RUNTIME_PROBE["lock"]:
        if _RUNTIME_PROBE["caps"] is None or refresh:
            try:
                import mlx_lm
                caps = {"installed": True, "version": getattr(mlx_lm, "__version__", None), "error": None}
            except Exception as e:      # a missing or broken env is a state to report, never a crash
                caps = {"installed": False, "version": None, "error": f"{type(e).__name__}: {e}"[:300]}
            _RUNTIME_PROBE["caps"] = caps
        return dict(_RUNTIME_PROBE["caps"])


def _text_quant(model_id):
    """`4bit` from the repo id (mlx-community's own naming), None when it does not say."""
    tail = (model_id or "").rsplit("-", 1)[-1].lower()
    return tail if tail.endswith("bit") else None


def text_model_block():
    """The `text_model` block in `/health` (#44 C1), in the shape the CUDA worker publishes.

    A Mac has unified memory, so the card is always `room` (owner decision 8): the ~2 GB text model fits next to
    Whisper without unloading it, and there is no VRAM threshold to compute. What a Mac cannot answer is left
    null rather than guessed: `kv_mb`/`peak_mb`/`need_mb`/`min_total_mb` on the model row (mlx-lm allocates
    lazily), and `whisper_mb`/`whisper_worst_mb` (nothing is released by unloading Whisper here).
    `download_supported` is false: this worker has no route to fetch the model, it must be in the models folder.
    `supported` is the runtime probe, so a Mac without mlx-lm reports a Built-in that cannot load rather than
    one that is missing."""
    state = TEXT_STATE
    caps = text_runtime_caps()
    present = text_model_present()
    total_mb = int(getattr(STATE, "total_mem", 0) or 0) >> 20 or None
    n_ctx = int(getattr(state, "n_ctx", None) or TEXT_N_CTX_DEFAULT)
    device = getattr(STATE, "device", None)
    return {
        "supported": bool(caps["installed"]),
        "band": "room",
        "reason": (f"{total_mb / 1024:.1f} GB unified memory · both models fit"
                   if total_mb else "unified memory · both models fit"),
        "mem_kind": "unified",
        "gpu_name": device,
        "total_mb": total_mb,
        "free_mb": free_mem_mb(),
        "need_mb": None,
        "min_total_mb": None,
        "headroom_mb": None,
        "whisper_mb": None,
        "whisper_worst_mb": None,
        "n_ctx": n_ctx,
        "max_input_chars": text_max_user_chars("", n_ctx),
        "safe_batch_chars": text_safe_batch_chars("", n_ctx),
        # No per-context KV figure on the Mac (mlx-lm allocates lazily): the card shows the bare 8K/16K/32K.
        "context_options": [],
        "runtime": {
            "name": "mlx-lm", "package": "mlx-lm", "version": caps["version"],
            "installed": bool(caps["installed"]), "gpu_offload": None, "wired": True,
            "n_ctx": n_ctx, "n_ctx_options": list(TEXT_N_CTX_OPTIONS), "n_ctx_default": TEXT_N_CTX_DEFAULT,
            "max_input_chars": text_max_user_chars("", n_ctx),
            "safe_batch_chars": text_safe_batch_chars("", n_ctx),
            "error": caps["error"],
        },
        "model": TEXT_MODEL_ID,
        "models": [{
            "id": TEXT_MODEL_ID,
            "label": TEXT_MODEL_ID.rsplit("/", 1)[-1],
            "quant": _text_quant(TEXT_MODEL_ID),
            "size_bytes": _dir_bytes(TEXT_MODEL_PATH) if present else None,
            "peak_mb": None, "need_mb": None, "kv_mb": None, "min_total_mb": None,
            "installed": present, "default": True, "allowed": True,
            "download": dict(IDLE_TEXT_DOWNLOAD),
        }],
        "download_supported": False,
        "download": dict(IDLE_TEXT_DOWNLOAD),
        "loaded": TEXT_MODEL_ID if bool(state and state.loaded) else None,
        "evicted_whisper": False,        # unified memory: a clean-up never asks Whisper to step aside
        "unload_whisper": False,
        "unload_default": False,
        "error": getattr(state, "error", None),
    }


def idle_block():
    """`/health` -> `idle` (MI, #64n–p), in the CUDA worker's shape: whisper and text rows from `idletimers`, and
    `tts` as `not_on_this_worker` (no voice model on the Mac). Plain JSON only (`"never"`, ints, null)."""
    st, text = STATE, TEXT_STATE
    w = st.idle_state()
    kinds = {"whisper": idletimers.kind_view(
        supported=True, reason=None, minutes=st.idle_unload_min, default=IDLE.defaults["whisper"],
        floor=st.floor_min, loaded=w["loaded"], busy=st.busy.locked(), models=w["models"], vram_mb=w["vram_mb"],
        last_used_at=w["last_used_at"], idle_for_s=w["idle_for_s"], effective_min=st.effective_idle_min())}
    runtime_ok = bool(text_runtime_caps()["installed"])
    t = text.idle_state() if text is not None else {"loaded": False, "busy": False, "models": [], "vram_mb": None,
                                                     "idle_for_s": None, "last_used_at": None}
    minutes = _text_idle_min()
    kinds["text"] = idletimers.kind_view(
        supported=runtime_ok, reason=None if runtime_ok else "runtime_missing", minutes=minutes,
        default=IDLE.defaults["text"], loaded=t["loaded"], busy=t["busy"], models=t["models"],
        vram_mb=t["vram_mb"], last_used_at=t["last_used_at"], idle_for_s=t["idle_for_s"], effective_min=minutes)
    kinds["tts"] = {"supported": False, "reason": IDLE_NOT_HERE["tts"]}
    return {"version": idletimers.VERSION, "saved": IDLE.saved, "kinds": kinds}


def idle_block_safe():
    """`idle_block` for `/health`: the liveness probe never fails over an additive block. A failure is logged
    with its traceback and the block reads null (the app then waits for it rather than pushing the legacy key)."""
    try:
        return idle_block()
    except Exception:
        log.exception("idle block failed; /health reports idle: null")
        return None


def apply_idle(changes, floor):
    """Hand validated values to the runtimes. The idle clocks are not reset: a lower value applies at once."""
    if "whisper" in changes:
        STATE.set_idle_minutes(changes["whisper"])
    if "text" in changes and TEXT_STATE is not None:
        TEXT_STATE.set_idle_minutes(changes["text"])
    if floor is not None:
        STATE.set_floor(floor)


class HttpError(Exception):
    def __init__(self, status, message, code=None):
        super().__init__(message)
        self.status = status
        self.code = code        # machine-readable (P11: language_unsupported, task_unsupported), additive


class Handler(BaseHTTPRequestHandler):
    server_version = "whisper-worker/1"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        log.info("%s %s", self.address_string(), fmt % args)

    def _send(self, status, obj):
        if self._scope() == "paired":
            obj = _paired_view(obj)          # no local path leaves this Mac, whatever the route answered
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _scope(self):
        return getattr(self.server, "scope", "primary")     # "paired" only on the LAN listener (#50 S2)

    def _auth(self):
        given = self.headers.get("X-Worker-Token", "")
        if self._scope() == "paired":
            # Only a paired app's token (and only from its address) opens this listener; WORKER_TOKEN never does.
            if PAIRED.match(given, self.client_address[0]) is None:
                raise HttpError(401, "missing or invalid X-Worker-Token")
            return
        if not hmac.compare_digest(given.encode(), TOKEN.encode()):
            raise HttpError(401, "missing or invalid X-Worker-Token")

    def _length(self):
        raw = self.headers.get("Content-Length")
        if raw is None:
            raise HttpError(411, "Content-Length required")
        try:
            n = int(raw)
        except ValueError:
            raise HttpError(400, "invalid Content-Length")
        if n < 0 or n > MAX_BODY_BYTES:
            raise HttpError(413, f"body must be 0..{MAX_BODY_BYTES} bytes")
        return n

    def _read_body(self):
        n = self._length()
        buf = bytearray()
        while len(buf) < n:
            chunk = self.rfile.read(min(1 << 20, n - len(buf)))
            if not chunk:
                raise HttpError(400, "body shorter than Content-Length")
            buf += chunk
        return bytes(buf)

    def _dispatch(self, routes):
        try:
            route = routes.get(self.path.split("?", 1)[0])
            if route is None:
                raise HttpError(404, "not found")
            self._auth()
            if self._scope() == "paired" and self.path.split("?", 1)[0] in PAIRED_FORBIDDEN:
                raise HttpError(403, "this route is for the app on this Mac, not for a paired remote app",
                                "not_for_paired_app")
            status, obj = route()
            self._send(status, obj)
        except HttpError as e:
            self.close_connection = True  # body may be unread
            self._send(e.status, {"error": str(e), **({"code": e.code} if e.code else {})})
        except Exception as e:  # never let a bad request kill the server
            log.exception("request failed")
            self.close_connection = True
            try:
                self._send(500, {"error": "internal error" if self._scope() == "paired"
                                 else f"{type(e).__name__}: {e}"})
            except OSError:
                pass

    def do_GET(self):
        self._dispatch({"/health": self._health})

    def _health(self):
        if self._scope() != "paired":
            return 200, STATE.health()
        return 200, {**_paired_view(STATE.health()), "scope": "paired"}

    def do_POST(self):
        self._dispatch({"/transcribe": self._transcribe, "/unload": self._unload, "/config": self._config,
                        "/download": self._download, "/download/cancel": self._download_cancel,
                        "/download/convert": self._download_convert,
                        "/detect": self._detect, "/shutdown": self._shutdown,
                        "/text/generate": self._text_generate, "/text/context": self._text_context})

    # --- routes ---
    def _options(self):
        raw = self.headers.get("X-Options") or "{}"
        try:
            opts = json.loads(raw)
        except ValueError:
            raise HttpError(400, "X-Options must be JSON")
        if not isinstance(opts, dict):
            raise HttpError(400, "X-Options must be a JSON object")
        language = opts.get("language")
        if language == "auto":
            language = None
        if isinstance(language, str) and language.strip().lower() in ("en", "ar"):
            language = language.strip().lower()     # "EN" / " en ": the CUDA worker lower-cases and strips the same way
        if language is not None:
            from mlx_whisper.tokenizer import LANGUAGES
            if not isinstance(language, str) or language not in LANGUAGES:
                raise HttpError(400, f"unsupported language: {language!r}")
        prompt = opts.get("prompt") or ""
        if not isinstance(prompt, str) or len(prompt) > MAX_PROMPT_CHARS:
            raise HttpError(400, f"prompt must be a string of at most {MAX_PROMPT_CHARS} chars")
        task = opts.get("task") or "transcribe"
        if task not in ("transcribe", "translate"):
            raise HttpError(400, f"unsupported task: {task!r}")
        model_id = self._model_opt(opts)
        self._engine_refusal(model_id, language, task)
        return language, prompt, model_id, task, opts.get("words") is True

    @staticmethod
    def _engine_refusal(model_id, language, task):
        """Parakeet is English only and has no translate task (PARAKEET-PLAN 4.2), as on the CUDA worker: a clear 400
        with a code instead of a transcript in the wrong language. No language (Auto) is the app's decision."""
        if is_turbo_ar(model_id):
            if task == "translate":
                raise HttpError(400, f"{TURBO_AR_LABEL} only transcribes; translating needs Large-v3", "task_unsupported")
            if language not in (None, "ar"):
                raise HttpError(400, f"{TURBO_AR_LABEL} only reads Arabic (language={language} was requested)",
                                "language_unsupported")
        if not is_parakeet(model_id):
            return
        if task == "translate":
            raise HttpError(400, f"{PARAKEET_NAME} is English only and cannot translate; use a Whisper model",
                            "task_unsupported")
        if language not in (None, "en"):
            raise HttpError(400, f"{PARAKEET_NAME} is English only (language={language} was requested)",
                            "language_unsupported")

    def _model_opt(self, opts=None):
        """X-Options `model` -> repo id whose files are present (503 model_not_found otherwise)."""
        if opts is None:
            try:
                opts = json.loads(self.headers.get("X-Options") or "{}")
            except ValueError:
                raise HttpError(400, "X-Options must be JSON")
            if not isinstance(opts, dict):
                raise HttpError(400, "X-Options must be a JSON object")
        model_id = resolve_model(opts.get("model"))
        if not present_for(model_id, path_for(model_id)):
            if model_id == MODEL_ID:      # the default model missing = the worker can't work (jobs wait)
                raise HttpError(503, f"model_not_found: {path_for(model_id)}")
            # another model not downloaded: only requests for it fail; the worker stays ready
            raise HttpError(404, f"model_not_installed: {model_id} (download it first)")
        return model_id

    def _transcribe(self):
        language, prompt, model_id, task, words = self._options()
        n = self._length()
        if n == 0 or n % 4:
            raise HttpError(400, "body must be non-empty float32 PCM (length multiple of 4)")
        if not STATE.busy.acquire(blocking=False):
            raise HttpError(409, "busy: one transcription at a time")
        try:
            pcm = np.frombuffer(self._read_body(), dtype="<f4")
            if not np.isfinite(pcm).all():
                raise HttpError(400, "PCM contains NaN/Inf")
            result = STATE.transcribe(pcm, language, prompt, model_id, task, words)
            log.info("%s %.1fs audio in %.1fs (%.1fx) with %s",
                     "translated" if task == "translate" else "transcribed",
                     result["audio_sec"], result["processing_sec"],
                     result["audio_sec"] / max(result["processing_sec"], 1e-6), model_id)
            if STATE.effective_idle_min() == 0:      # legacy 0 = unload after every request (no Live floor)
                STATE.unload("idle_unload_min=0")
            return 200, result
        finally:
            STATE.busy.release()

    def _detect(self):
        model_id = self._model_opt()
        if is_parakeet(model_id):
            raise HttpError(400, f"{PARAKEET_NAME} has no language detection; use a Whisper model",
                            "detect_unsupported")
        n = self._length()
        if n == 0 or n % 4:
            raise HttpError(400, "body must be non-empty float32 PCM (length multiple of 4)")
        if not STATE.busy.acquire(blocking=False):
            raise HttpError(409, "busy: one request at a time")
        try:
            pcm = np.frombuffer(self._read_body(), dtype="<f4")
            if not np.isfinite(pcm).all():
                raise HttpError(400, "PCM contains NaN/Inf")
            out = STATE.detect(pcm, model_id)
            log.info("detected %s (p=%.2f) on %.1fs", out["language"], out["probability"], len(pcm) / SAMPLE_RATE)
            return 200, out
        finally:
            STATE.busy.release()

    def _shutdown(self):
        """Watchdog restart (from the app): answer, then exit the whole process at once, even if a transcription
        thread is stuck inside MLX. The supervisor (worker/supervisor.sh) starts a fresh worker."""
        self._read_body()
        log.warning("shutdown requested (watchdog); exiting for a supervised restart")
        threading.Timer(0.2, lambda: os._exit(3)).start()
        return 202, {"shutting_down": True, "pid": os.getpid()}

    def _text_generate(self):
        """P3.8 S5: one clean-up batch through the built-in mlx-lm model. {"system","user","max_tokens"}.

        Refused while a transcription is running (409): the text model is loaded outside `max_loaded`, and two
        models resident on the same GPU is exactly the OOM the CUDA rule (D1) avoids on the worker side.

        #44f: the bounds come from the **active** context (`POST /text/context`), never from a constant. A body
        that cannot round-trip inside it is 413 here — llama.cpp on the CUDA side truncates silently otherwise,
        and mlx-lm would just stop mid-reply."""
        try:
            body = json.loads(self._read_body() or b"{}")
        except ValueError:
            raise HttpError(400, 'expected {"system", "user", "max_tokens"}')
        if not isinstance(body, dict):
            raise HttpError(400, 'expected {"system", "user", "max_tokens"}')
        system, user = body.get("system") or "", body.get("user") or ""
        if not isinstance(system, str) or not isinstance(user, str) or not user.strip():
            raise HttpError(400, "system and user must be strings, and user must not be empty")
        if STATE.busy.locked():
            raise HttpError(409, "busy: a transcription is running")
        if TEXT_STATE is None:
            raise HttpError(503, "the text model is not initialised")
        n_ctx = int(TEXT_STATE.n_ctx)
        max_user = text_max_user_chars(system, n_ctx)
        if len(system) > TEXT_MAX_SYSTEM_CHARS or len(user) > max_user:
            raise HttpError(413, f"system/user is too long for this model's {n_ctx}-token context: at most "
                                 f"{TEXT_MAX_SYSTEM_CHARS} system and {max_user} user characters")
        max_tokens = body.get("max_tokens", 1024)
        if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or not 1 <= max_tokens <= 8192:
            raise HttpError(400, "max_tokens must be an integer 1..8192")
        ceiling = text_max_reply_tokens(system, user, n_ctx)
        if max_tokens > ceiling:
            raise HttpError(413, f"max_tokens {max_tokens} does not fit: this model's {n_ctx}-token context "
                                 f"leaves {ceiling} tokens for the reply after a "
                                 f"{len(system) + len(user)}-character prompt")
        out = TEXT_STATE.generate(system, user, max_tokens)
        log.info("text model answered %d chars in %.1fs (max_tokens=%d, n_ctx=%d)", len(out["text"]), out["sec"],
                 max_tokens, n_ctx)
        return 200, out

    def _text_context(self):
        """#44f: the built-in's context. {"n_ctx": 8192|16384|32768} -> the fresh `text_model` block.

        A resident text model is dropped so the next clean-up starts at the new budget (there is no KV cache to
        resize on mlx-lm); Whisper is never asked to step aside on unified memory, so `evicted_whisper` is false.
        """
        try:
            body = json.loads(self._read_body() or b"{}")
        except ValueError:
            raise HttpError(400, 'expected {"n_ctx": 8192|16384|32768}')
        n_ctx = body.get("n_ctx") if isinstance(body, dict) else None
        options = ", ".join(str(n) for n in TEXT_N_CTX_OPTIONS)
        if isinstance(n_ctx, bool) or not isinstance(n_ctx, int) or n_ctx not in TEXT_N_CTX_OPTIONS:
            raise HttpError(400, f"n_ctx must be one of {options}")
        if TEXT_STATE is None:
            raise HttpError(503, "the text model is not initialised")
        if not STATE.busy.acquire(blocking=False):
            raise HttpError(409, "busy: a transcription is running")
        try:
            unloaded, previous = TEXT_STATE.set_context(n_ctx)
        finally:
            STATE.busy.release()
        log.info("text model context %s -> %s (%s)", previous, n_ctx, "model dropped" if unloaded else "not loaded")
        return 200, {"ok": True, "n_ctx": n_ctx, "previous_n_ctx": previous, "unloaded": unloaded,
                     "evicted_whisper": False, "text_model": text_model_block()}

    def _unload(self):
        """Unload every model, or one: {"model": id}."""
        try:
            body = json.loads(self._read_body() or b"{}")
        except ValueError:
            raise HttpError(400, 'expected {} or {"model": id}')
        model_id = resolve_model(body.get("model")) if isinstance(body, dict) and body.get("model") else None
        if not STATE.busy.acquire(blocking=False):
            raise HttpError(409, "busy: a transcription is running")
        try:
            before = int(mx.get_active_memory())
            unloaded = STATE.unload("requested", model_id)
            # GS-2 (additive): what the unload gave back, as the CUDA worker's own route answers it
            freed_mb = max(0, before - int(mx.get_active_memory())) >> 20
            return 200, {"unloaded": unloaded, "freed_mb": freed_mb, **STATE.health()}
        finally:
            STATE.busy.release()

    def _download(self, convert_only=False):
        try:
            body = json.loads(self._read_body() or b"{}")
            model_id = body.get("model_id") or (None if convert_only else MODEL_ID)
        except (ValueError, AttributeError):
            raise HttpError(400, 'expected {"model_id": str}')
        if not isinstance(model_id, str):
            raise HttpError(400, "model_id must be a string")
        if model_id in TURBO_AR_NAMES:
            model_id = TURBO_AR_ID
        return 202, {"download": DOWNLOADER.start(model_id, convert_only)}

    def _download_convert(self):
        """#68 "Retry conversion": convert the kept, verified download again; never downloads (409 no_source)."""
        return self._download(convert_only=True)

    def _download_cancel(self):
        self._read_body()
        return 200, {"download": DOWNLOADER.cancel()}

    def _config(self):
        """Idle unload per kind (MI, #64n–p; docs/API-CONTRACT.md -> "Idle unload per kind"), as the CUDA worker.

        All or nothing: every key is validated first (400 `invalid_idle`), the persisted kinds are written to
        `$WORKER_DATA_DIR/idle.json` (500 `idle_not_saved` when that fails), and only then is anything applied.
        The legacy `{idle_unload_min}` is an alias of the whisper timer and keeps its 0 ("unload after every
        request"). `tts_idle_unload_min` is refused: there is no voice model on this worker."""
        raw = self._read_body()
        try:
            body = json.loads(raw) if raw.strip() else None
        except ValueError:
            body = None                      # not JSON: parse_config answers the contract's 400 for a non-object
        with IDLE_CONFIG_LOCK:
            try:
                changes, floor, ignored = idletimers.parse_config(body, IDLE_NOT_HERE)
            except idletimers.InvalidIdle as exc:
                return 400, exc.payload()
            if changes:
                try:
                    IDLE.save(changes)
                except idletimers.NotSaved as exc:
                    log.error("idle settings could not be saved to %s: %s", IDLE.path, exc)
                    return 500, {"error": "idle_not_saved", "detail": str(exc)}
            apply_idle(changes, floor)
        log.info("idle config: %s%s", {k: idletimers.to_wire(v) for k, v in changes.items()},
                 f" floor={floor}" if floor is not None else "")
        return 200, {"ok": True, **STATE.health(), "ignored": ignored}


def _paired_view(obj):
    """A /health body as a paired app sees it: no local paths (known keys dropped, the home folder shortened)."""
    home = os.path.expanduser("~")
    if isinstance(obj, dict):
        return {k: _paired_view(v) for k, v in obj.items() if k not in PAIRED_HIDE_KEYS}
    if isinstance(obj, list):
        return [_paired_view(v) for v in obj]
    if isinstance(obj, str) and home != "/" and home in obj:
        return obj.replace(home, "~")
    return obj


class LanListener:
    """The second listener: open while at least one app is paired, closed when the last is revoked."""

    def __init__(self, store, handler, primary_port):
        self.store, self.handler, self.primary_port = store, handler, primary_port
        self.server = None
        self.addr = None             # the address we want open (None = closed)
        self.known = None            # what was last logged, so a change is logged once
        self.failed = None           # the address that could not be opened (logged once, retried every tick)

    def sync(self):
        data = self.store.refresh()
        if self.store.error:
            if self.known != "error":
                self.known = "error"
                log.error("paired apps file unreadable (%s): no remote app is paired", self.store.error)
        else:
            ids = [a["id"] for a in data["apps"]]
            if self.known != ids:
                self.known = ids
                log.info("paired apps: %s",
                         ", ".join(f"{a['id']} ({a['label']})" for a in data["apps"]) or "none")
        want = (data["lan"]["bind"], data["lan"]["port"]) if data["apps"] else None
        if want == self.addr and (want is None or self.server is not None):
            return
        if self.server is not None:
            self._close()
        self.addr = want
        if want is not None:
            self._open(want)

    def _open(self, addr):
        if addr[1] == self.primary_port:
            if self.failed != addr:
                log.error("paired LAN port %s is the worker's own port: not opening it", addr[1])
            self.failed = addr
            return
        try:
            server = ThreadingHTTPServer(addr, self.handler)
        except OSError as exc:
            if self.failed != addr:
                log.error("cannot open the paired LAN listener on %s:%s: %s (retrying)", addr[0], addr[1], exc)
            self.failed = addr
            return
        server.daemon_threads = True
        server.scope = "paired"
        threading.Thread(target=server.serve_forever, daemon=True, name="paired-lan").start()
        self.server, self.failed = server, None
        log.info("paired LAN listener open on http://%s:%d (paired tokens only)", addr[0], addr[1])

    def _close(self):
        server, self.server = self.server, None
        server.shutdown()
        server.server_close()
        log.info("paired LAN listener closed")

    def close(self):
        if self.server is not None:
            self._close()


LAN = None


def _lan_loop():
    while True:
        try:
            LAN.sync()
        except Exception:
            log.exception("paired LAN sync failed")
        time.sleep(PAIRED_POLL_S)


def _idle_loop():
    while True:
        time.sleep(10)
        try:
            STATE.maybe_idle_unload()
            if TEXT_STATE is not None:
                TEXT_STATE.maybe_idle_unload()
        except Exception:
            log.exception("idle check failed")


def main():
    global STATE, TEXT_STATE
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if len(TOKEN) < 16:
        print("ERROR WORKER_TOKEN must be set (>= 16 chars); run `make init`", file=sys.stderr)
        sys.exit(2)
    if not model_present():
        log.warning("model not found: %s (jobs will fail until it exists)", MODEL_PATH)
    log.info("parakeet: addon=%s weights=%s -> %s", parakeet_addon_present(), parakeet_weights_present(),
             "listed" if parakeet_available() else "not listed")
    if not text_model_present():
        log.warning("built-in text model not found: %s (Clean up with Built-in will fail)", TEXT_MODEL_PATH)
    clean_turbo_ar_leftovers()
    STATE = ModelState(IDLE.value("whisper"))
    TEXT_STATE = TextModelState(IDLE.value("text"))
    threading.Thread(target=_idle_loop, daemon=True, name="idle-unload").start()
    global LAN
    LAN = LanListener(PAIRED, Handler, PORT)
    threading.Thread(target=_lan_loop, daemon=True, name="paired-lan-sync").start()
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    server.daemon_threads = True
    log.info("worker on http://%s:%d device=%s model=%s models_root=%s (%s) text_model=%s text_n_ctx=%s",
             HOST, PORT, STATE.device, MODEL_PATH, MODELS_ROOT, MODELS_ROOT_KIND, TEXT_MODEL_ID, TEXT_STATE.n_ctx)
    log.info("idle unload: whisper=%s text=%s (saved=%s, %s)", idletimers.to_wire(IDLE.value("whisper")),
             idletimers.to_wire(IDLE.value("text")), IDLE.saved, IDLE.path)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        LAN.close()
        server.server_close()


if __name__ == "__main__":
    main()
