"""Local Whisper models the app can choose between (decisions 24/26, P7 dual-model). The app speaks short keys
(`turbo`, as the UI does). Native workers get the MLX repo id in X-Options `model`; model-managing
openai_compatible workers (our CUDA worker, which reports a `models` list) get their own short model id.
Plain OpenAI-compatible servers keep their configured model."""

MODELS = {
    "turbo": "mlx-community/whisper-large-v3-turbo",
}
# Retired 28 Dec (owner): Whisper Large-v3 and Parakeet. Callers naming any of these (case-insensitive) still work:
# `check_model` answers with Cohere where the caller may use it, else Turbo. `large-v3-turbo*` names are NOT here.
RETIRED = ("large-v3", "whisper-large-v3", "mlx-community/whisper-large-v3-mlx", "systran/faster-whisper-large-v3",
           "parakeet", "parakeet-v2", "parakeet-tdt-0.6b-v2", "istupakov/parakeet-tdt-0.6b-v2-onnx",
           "mlx-community/parakeet-tdt-0.6b-v2", "nvidia/parakeet-tdt-0.6b-v2")
# #68: the Arabic-dialect Whisper Turbo (oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2, Apache-2.0), served by the
# CUDA worker only (it converts the checkpoint itself; worker/worker.py, the Mac's, never lists it). It is
# outside MODELS. It is a Whisper engine that reads Arabic only, takes no vocabulary prompt and does not translate.
# A Home Assistant listener, a console job (upload / record / link) and an A/B Compare can pick it
# (`check_model(..., allow_ar=True)`, #68 S1 jobs) and /v1 by explicit name only (never a default); `final_model`,
# Live and dictation stay on Turbo / Cohere.
TURBO_AR = "turbo-ar"
TURBO_AR_REPO = "oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2"
TURBO_AR_ALIASES = ("large-v3-turbo-ar", TURBO_AR_REPO)
TURBO_AR_FALLBACK = "turbo"          # answers while the dialect Turbo is not downloaded on the serving worker (68b4)
# Cohere Transcribe 2: a non-Whisper engine on the CUDA worker, a per-job pick for file / meeting jobs and Live
# (`check_model(..., allow_cohere=True)`; /v1 takes it by explicit name only; Live can pick it (Turbo still detects and
# reads short windows); dictation takes and the preview never get it). It takes no
# prompt, does not translate, outputs no detected language (Turbo detects it) and is weak on clips under ~4 s.
COHERE = "cohere"
COHERE_ALIASES = ("cohere-transcribe-2", "cstr/cohere-transcribe-2.0-GGUF")
COHERE_MIN_SEC = 4.0
# What a model-managing openai_compatible worker (worker/cuda: per-request `model`) understands.
WORKER_IDS = {"turbo": "large-v3-turbo", TURBO_AR: "large-v3-turbo-ar", COHERE: "cohere-transcribe-2"}
DISPLAY = {"turbo": "large-v3-turbo",
           TURBO_AR: "Whisper Turbo · Arabic dialects",
           COHERE: "Cohere Transcribe 2"}              # the worker's display name for the row
# Sizes: `turbo` is the download size (worker/worker.py KNOWN_MODELS). `turbo-ar` is what the converted
# model holds on the card and on disk (1.62 GB, Turbo-sized; its download is 3.24 GB fp32 and is converted and deleted
# on the worker), so `gpu_share` plans it like Turbo when the worker publishes no `need_mb`.
SIZES = {"turbo": 1_613_977_880, TURBO_AR: 1_617_884_929}
TURBO_AR_DOWNLOAD_BYTES = 3_235_581_408
DEFAULT_MODEL = "turbo"


def job_default(final: str) -> str:
    """The default model for everything but console jobs (dictation, MCP, /v1, previews, HA): never Cohere."""
    return DEFAULT_MODEL if final == COHERE else final


NAMES = (*MODELS,)                   # what Live / the API / final_model may name (turbo-ar: see `JOB_NAMES`)
JOB_NAMES = (*NAMES, TURBO_AR)       # what a console job, a Compare or a listener may name (`allow_ar=True`)
LANGUAGES = {"turbo": None, TURBO_AR: ("ar",),
             COHERE: ("ar", "de", "el", "en", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi", "zh")}   # worker/cuda/models.py
PROMPTABLE = {"turbo": True, TURBO_AR: False, COHERE: False}      # takes a word list / prompt


# #68 jobs: `jobs.vocab_skipped` when the dialect Turbo dropped a prompt / word list the job had; `jobs.model_note`
# (and `timestamps_approximate` on the job) say its line timings are estimated.
TURBO_AR_VOCAB_SKIPPED = "turbo_ar_no_prompt"
COHERE_VOCAB_SKIPPED = "cohere_no_prompt"
TURBO_AR_TIMING_NOTE = (f"{DISPLAY[TURBO_AR]} returns blocks of about 30 seconds, so the line timings are estimated "
                        "from the punctuation inside each block")


def arabic_only_message() -> str:
    return f"{DISPLAY[TURBO_AR]} only reads Arabic: set the language to Arabic or Auto, or pick another model"


def cohere_languages_message(lang: str | None = None) -> str:
    return (f"{DISPLAY[COHERE]} doesn't read {lang or 'this language'}; it reads {', '.join(LANGUAGES[COHERE])}: "
            "pick another model")


def turbo_ar_translate_message() -> str:
    return f"{DISPLAY[TURBO_AR]} can't translate: pick another model to translate"


class ModelInvalid(ValueError):
    pass


def retired(value) -> bool:
    """A retired model's name (any alias)."""
    return isinstance(value, str) and value.strip().lower() in RETIRED


def check_model(value, default: str | None = None, *, allow_ar: bool = False,
                allow_cohere: bool = False) -> str:
    """A key (`turbo`), the model's name (`large-v3-turbo`) or its repo id -> the key.
    Empty -> `default`. A retired name -> Cohere (`allow_cohere`) else Turbo. Unknown -> ModelInvalid.
    `allow_ar=True` (a Home Assistant listener, a console job, Compare)
    also takes `turbo-ar` (#68), its worker id and its repo id; `final_model`, Live and /v1 never pass it."""
    v = (value or "").strip() if isinstance(value, str) else value
    if not v:
        if default is None:
            raise ModelInvalid("model is required")
        return default
    if retired(v):
        return COHERE if allow_cohere else DEFAULT_MODEL
    for key, repo in MODELS.items():
        if v in (key, repo, DISPLAY[key]):
            return key
    if allow_ar and isinstance(v, str) and v.lower() in (TURBO_AR, *TURBO_AR_ALIASES, DISPLAY[TURBO_AR].lower()):
        return TURBO_AR
    if allow_cohere and isinstance(v, str) and v.lower() in (COHERE, *(a.lower() for a in COHERE_ALIASES),
                                                             DISPLAY[COHERE].lower()):
        return COHERE
    raise ModelInvalid(f"model must be one of {', '.join(JOB_NAMES if allow_ar else NAMES)}")


def _lists(row, worker_id: str) -> bool:
    listed = _field(row, "models")
    return isinstance(listed, (list, tuple)) and any(isinstance(m, dict) and m.get("id") == worker_id for m in listed)


def supports(row, key: str) -> bool:
    """Can this worker run the model at all? Every Whisper model: yes.
    `turbo-ar` (#68) and `cohere` (#93): only a model-managing worker whose model list has the row (the CUDA worker,
    or a Mac's native worker for turbo-ar once it runs the version that converts it); a worker without the row, or a
    row with no list, is False (fail closed)."""
    if key in (TURBO_AR, COHERE):
        return row is not None and models_capable(row) and _lists(row, WORKER_IDS[key])
    return True


def key_for_repo(repo: str | None) -> str | None:
    return next((k for k, r in MODELS.items() if r == repo), None)


def lenient(value, default: str, *, allow_ar: bool = False, allow_cohere: bool = False) -> str:
    """/v1: OpenAI clients send "whisper-1" etc.; a known name picks that model, anything else the default."""
    try:
        return check_model(value, default, allow_ar=allow_ar, allow_cohere=allow_cohere)
    except ModelInvalid:
        return default


def repo_for(row, key: str) -> str | None:
    """The MLX repo id for native workers, None (their own model) otherwise. Kept for older callers/tests;
    new code uses `worker_id_for`, which also covers model-managing openai_compatible workers."""
    return MODELS[key] if row is not None and row["kind"] == "native" else None


def _field(row, name, default=None):
    """A row may be a dict (store rows carry `models_capable`) or a bare sqlite3.Row / test dict."""
    try:
        return row[name]
    except (KeyError, IndexError, TypeError):
        return default


def models_capable(row) -> bool:
    """True for a worker that manages models per request: native workers and openai_compatible workers whose
    probe reported our CUDA worker's marker (`models` plus `models_root`/`max_loaded`). Plain servers: False."""
    return bool(row is not None and _field(row, "models_capable", False))


def worker_id_for(row, key: str) -> str | None:
    """The `model` to send to a worker: the MLX repo id for native workers, the worker's short id for a
    model-managing openai_compatible worker (`large-v3-turbo`), None = its own configured model."""
    if row is None:
        return None
    if key in (TURBO_AR, COHERE):
        return WORKER_IDS[key] if supports(row, key) else None
    if row["kind"] == "native":
        return MODELS[key]
    if models_capable(row):
        return WORKER_IDS[key]
    return None


def size_for_worker_id(worker_id: str | None) -> int | None:
    """What the app knows a model holds, by the id a worker reports (`gpu_share`'s fallback when a row has no size)."""
    key = next((k for k, w in WORKER_IDS.items() if w == worker_id), None)
    return SIZES.get(key) if key else None


def used_name(row, key: str) -> str:
    """What a job records as its model: the key on workers that take a per-request model (native and
    model-managing), the configured model elsewhere."""
    return key if row is not None and (row["kind"] == "native" or models_capable(row)) else (
        (row["model"] if row is not None else None) or "whisper")
