"""Local Whisper models the app can choose between (decisions 24/26, P7 dual-model). The app speaks short keys
(`turbo`, `large-v3`, as the UI does). Native workers get the MLX repo id in X-Options `model`; model-managing
openai_compatible workers (our CUDA worker, which reports a `models` list) get their own short model id.
Plain OpenAI-compatible servers keep their configured model."""

MODELS = {
    "turbo": "mlx-community/whisper-large-v3-turbo",
    "large-v3": "mlx-community/whisper-large-v3-mlx",
}
# P11 (Parakeet routing): NVIDIA Parakeet TDT 0.6B v2, English only, served by the CUDA worker. It is deliberately not
# in MODELS (those are the MLX repo ids a native worker is sent, and the Models screens iterate them): it has its own
# key, aliases and capability maps below.
PARAKEET = "parakeet-v2"
PARAKEET_REPO = "istupakov/parakeet-tdt-0.6b-v2-onnx"
PARAKEET_ALIASES = ("parakeet", "parakeet-tdt-0.6b-v2", PARAKEET_REPO)
# #68: the Arabic-dialect Whisper Turbo (oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2, Apache-2.0), served by the
# CUDA worker only (it converts the checkpoint itself; worker/worker.py, the Mac's, never lists it). Like Parakeet it is
# outside MODELS. It is a Whisper engine that reads Arabic only, takes no vocabulary prompt and does not translate.
# A Home Assistant listener, a console job (upload / record / link) and an A/B Compare can pick it
# (`check_model(..., allow_ar=True)`, #68 S1 jobs) and /v1 by explicit name only (never a default); `final_model`, the
# Parakeet fallback, Live and dictation stay on Turbo / Large-v3. Large-v3 remains the default.
TURBO_AR = "turbo-ar"
TURBO_AR_REPO = "oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2"
TURBO_AR_ALIASES = ("large-v3-turbo-ar", TURBO_AR_REPO)
TURBO_AR_FALLBACK = "large-v3"       # answers while the dialect Turbo is not downloaded on the serving worker (68b4)
# Cohere Transcribe 2: a non-Whisper engine on the CUDA worker, a per-job pick for file / meeting jobs and Live
# (`check_model(..., allow_cohere=True)`; /v1 takes it by explicit name only; Live can pick it (Turbo still detects and
# reads short windows); dictation and the preview never get it). It takes no
# prompt, does not translate, outputs no detected language (Turbo detects it) and is weak on clips under ~4 s.
COHERE = "cohere"
COHERE_ALIASES = ("cohere-transcribe-2", "cstr/cohere-transcribe-2.0-GGUF")
COHERE_MIN_SEC = 4.0
# What a model-managing openai_compatible worker (worker/cuda: per-request `model`) understands.
WORKER_IDS = {"turbo": "large-v3-turbo", "large-v3": "large-v3", PARAKEET: "parakeet-tdt-0.6b-v2",
              TURBO_AR: "large-v3-turbo-ar", COHERE: "cohere-transcribe-2"}
DISPLAY = {"turbo": "large-v3-turbo", "large-v3": "large-v3",
           PARAKEET: "parakeet-tdt-0.6b-v2",                         # the model's own name (labels, /v1 ids)
           TURBO_AR: "Whisper Turbo · Arabic dialects",
           COHERE: "Cohere Transcribe 2"}              # the worker's display name for the row
# Sizes: `turbo`/`large-v3` are download sizes (worker/worker.py KNOWN_MODELS). `turbo-ar` is what the converted
# model holds on the card and on disk (1.62 GB, Turbo-sized; its download is 3.24 GB fp32 and is converted and deleted
# on the worker), so `gpu_share` plans it like Turbo when the worker publishes no `need_mb`.
SIZES = {"turbo": 1_613_977_880, "large-v3": 3_083_522_487, TURBO_AR: 1_617_884_929}
TURBO_AR_DOWNLOAD_BYTES = 3_235_581_408
DEFAULT_MODEL = "turbo"


def job_default(final: str) -> str:
    """The default model for everything but console jobs (dictation, MCP, /v1, previews, HA): never Cohere."""
    return DEFAULT_MODEL if final == COHERE else final


FALLBACK_MODELS = ("large-v3", "turbo")      # what runs when a Parakeet job's audio is not English
DEFAULT_FALLBACK = "large-v3"
NAMES = (*MODELS, PARAKEET)          # what Live / the API / final_model may name (turbo-ar: see `JOB_NAMES`)
JOB_NAMES = (*NAMES, TURBO_AR)       # what a console job, a Compare or a listener may name (`allow_ar=True`)
ENGINE = {"turbo": "whisper", "large-v3": "whisper", PARAKEET: "parakeet", TURBO_AR: "whisper", COHERE: "cohere"}
LANGUAGES = {"turbo": None, "large-v3": None, PARAKEET: ("en",), TURBO_AR: ("ar",),
             COHERE: ("ar", "de", "el", "en", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi", "zh")}   # worker/cuda/models.py
PROMPTABLE = {"turbo": True, "large-v3": True, PARAKEET: False, TURBO_AR: False, COHERE: False}      # takes a word list / prompt
# A chunk goes to Parakeet only when Whisper's own P(en), averaged over the chunk's check windows, is at least this.
PARAKEET_MIN_EN_PROB = 0.8
# Why a Parakeet job's audio ran on the fallback model (jobs.fallback_reason).
FALLBACK_REASONS = ("not_english", "timeout", "unavailable")
VOCAB_SKIPPED_NO_PROMPT = "parakeet_no_prompt"
# Whisper's translate task (speech -> English). large-v3-turbo was trained on transcription only and just
# transcribes when asked to translate (owner decision 29 Oct, option A): a translation runs on Large-v3.
TRANSLATES = {"turbo": False, "large-v3": True, PARAKEET: False, TURBO_AR: False, COHERE: False}
TRANSLATE_MODEL = "large-v3"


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
    return (f"{DISPLAY[TURBO_AR]} can't translate: translating into English needs {DISPLAY[TRANSLATE_MODEL]}; "
            "pick it for this job")


class ModelInvalid(ValueError):
    pass


def check_model(value, default: str | None = None, *, allow_ar: bool = False,
                allow_cohere: bool = False) -> str:
    """A key (`turbo`, `large-v3`), the model's name (`large-v3-turbo`) or its repo id -> the key.
    Empty -> `default`. Unknown -> ModelInvalid. `allow_ar=True` (a Home Assistant listener, a console job, Compare)
    also takes `turbo-ar` (#68), its worker id and its repo id; `final_model`, Live and /v1 never pass it."""
    v = (value or "").strip() if isinstance(value, str) else value
    if not v:
        if default is None:
            raise ModelInvalid("model is required")
        return default
    for key, repo in MODELS.items():
        if v in (key, repo, DISPLAY[key]):
            return key
    if isinstance(v, str) and v.lower() in (PARAKEET, DISPLAY[PARAKEET], *PARAKEET_ALIASES):
        return PARAKEET
    if allow_ar and isinstance(v, str) and v.lower() in (TURBO_AR, *TURBO_AR_ALIASES, DISPLAY[TURBO_AR].lower()):
        return TURBO_AR
    if allow_cohere and isinstance(v, str) and v.lower() in (COHERE, *(a.lower() for a in COHERE_ALIASES),
                                                             DISPLAY[COHERE].lower()):
        return COHERE
    raise ModelInvalid(f"model must be one of {', '.join(JOB_NAMES if allow_ar else NAMES)}")


def for_task(key: str, task: str) -> tuple[str, str | None]:
    """The model a job really runs on for its task, plus a note when it differs from the requested one.
    `task='translate'` with a model that can't translate (Turbo) -> Large-v3; everything else is unchanged."""
    if task == "translate" and not TRANSLATES.get(key, True):
        return TRANSLATE_MODEL, translate_note(key)
    return key, None


def check_fallback(value, default: str = DEFAULT_FALLBACK, *, allow_cohere: bool = False) -> str:
    """The model a Parakeet job falls back to: `large-v3` or `turbo` (a key or the model's name). Only the Settings
    value (`allow_cohere=True`) may also name `cohere`; a Home Assistant listener's own fallback never does."""
    v = (value or "").strip().lower() if isinstance(value, str) else value
    if not v:
        return default
    names = (*FALLBACK_MODELS, COHERE) if allow_cohere else FALLBACK_MODELS
    key = next((k for k in FALLBACK_MODELS if v in (k, DISPLAY[k])), None)
    if key is None and allow_cohere and v in (COHERE, *(a.lower() for a in COHERE_ALIASES), DISPLAY[COHERE].lower()):
        key = COHERE
    if key is None:
        raise ModelInvalid(f"parakeet_fallback_model must be one of {', '.join(names)}")
    return key


def fallback_note(reason: str, fallback_key: str) -> str:
    """The sentence behind a fallback (`jobs.model_note`, `/v1` `served_by_note`)."""
    why = {"not_english": "is English only", "timeout": "didn't answer in time",
           "unavailable": "isn't available on this worker"}.get(reason, "wasn't used")
    return f"{DISPLAY[PARAKEET]} {why} — transcribed with {DISPLAY[fallback_key]}"


def english_only_message() -> str:
    return f"{DISPLAY[PARAKEET]} only reads English; this recording is not English"


def english_only_unknown_message() -> str:
    return f"{DISPLAY[PARAKEET]} only reads English, and this recording's language isn't known to be English"


def english_only_live_message() -> str:
    return f"{DISPLAY[PARAKEET]} only reads English: set the session's language to English"


def unchecked_note(fallback_key: str, worker_name: str) -> str:
    """Auto + Parakeet while the fallback Whisper isn't downloaded: the language could not be checked."""
    return (f"{DISPLAY[fallback_key]} isn't downloaded on {worker_name}, so the language was not checked — "
            f"transcribed with {DISPLAY[PARAKEET]}")


def _lists_parakeet(row) -> bool:
    """A native worker (P11 S1b) has Parakeet only when its model list has the row. A row that carries no list says
    nothing: fail closed for a native worker (a stale or absent list must not route a chunk to Parakeet)."""
    listed = _field(row, "models")
    if not isinstance(listed, (list, tuple)):
        return False
    return any(isinstance(m, dict) and m.get("id") == WORKER_IDS[PARAKEET] for m in listed)


def _lists(row, worker_id: str) -> bool:
    listed = _field(row, "models")
    return isinstance(listed, (list, tuple)) and any(isinstance(m, dict) and m.get("id") == worker_id for m in listed)


def supports(row, key: str) -> bool:
    """Can this worker run the model at all? Every Whisper model: yes. Parakeet: a model-managing worker (the CUDA
    worker, or the Mac's native one once it lists the Parakeet row; a native worker whose list lacks it: no).
    `turbo-ar` (#68) and `cohere` (#93): only a model-managing worker whose model list has the row (the CUDA worker,
    or a Mac's native worker for turbo-ar once it runs the version that converts it); a worker without the row, or a
    row with no list, is False (fail closed)."""
    if key in (TURBO_AR, COHERE):
        return row is not None and models_capable(row) and _lists(row, WORKER_IDS[key])
    if ENGINE.get(key) != "parakeet":
        return True
    if row is None or not models_capable(row):
        return False
    return row["kind"] != "native" or _lists_parakeet(row)


def translate_note(key: str) -> str:
    return f"{DISPLAY[key]} can't translate — translated with {DISPLAY[TRANSLATE_MODEL]}"


def translate_missing(worker_name: str) -> str:
    """The honest error when a translation needs Large-v3 and the worker doesn't have it (never Turbo instead)."""
    return (f"Translating into English needs {DISPLAY[TRANSLATE_MODEL]} ({DISPLAY['turbo']} can't translate), "
            f"and it isn't downloaded on {worker_name}; download Large-v3 in System → Models, or set Translate with "
            "to Text model in System → Text & documents")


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
    model-managing openai_compatible worker (`large-v3-turbo` / `large-v3`), None = its own configured model."""
    if row is None:
        return None
    if key in (PARAKEET, TURBO_AR, COHERE) and not supports(row, key):
        return None
    if key in (TURBO_AR, COHERE):
        return WORKER_IDS[key]
    if key == PARAKEET:
        return WORKER_IDS[PARAKEET]        # the CUDA row's id on every worker, native included (never the onnx repo)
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
