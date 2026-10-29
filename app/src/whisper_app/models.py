"""Local Whisper models the app can choose between (decisions 24/26, P7 dual-model). The app speaks short keys
(`turbo`, `large-v3`, as the UI does). Native workers get the MLX repo id in X-Options `model`; model-managing
openai_compatible workers (our CUDA worker, which reports a `models` list) get their own short model id.
Plain OpenAI-compatible servers keep their configured model."""

MODELS = {
    "turbo": "mlx-community/whisper-large-v3-turbo",
    "large-v3": "mlx-community/whisper-large-v3-mlx",
}
# What a model-managing openai_compatible worker (worker/cuda: per-request `model`) understands.
WORKER_IDS = {"turbo": "large-v3-turbo", "large-v3": "large-v3"}
DISPLAY = {"turbo": "large-v3-turbo", "large-v3": "large-v3"}     # the model's own name (labels, /v1 ids)
SIZES = {"turbo": 1_613_977_880, "large-v3": 3_083_522_487}         # download sizes (worker/worker.py KNOWN_MODELS)
DEFAULT_MODEL = "turbo"
NAMES = tuple(MODELS)
# Whisper's translate task (speech -> English). large-v3-turbo was trained on transcription only and just
# transcribes when asked to translate (owner decision 29 Oct, option A): a translation runs on Large-v3.
TRANSLATES = {"turbo": False, "large-v3": True}
TRANSLATE_MODEL = "large-v3"


class ModelInvalid(ValueError):
    pass


def check_model(value, default: str | None = None) -> str:
    """A key (`turbo`, `large-v3`), the model's name (`large-v3-turbo`) or its repo id -> the key.
    Empty -> `default`. Unknown -> ModelInvalid."""
    v = (value or "").strip() if isinstance(value, str) else value
    if not v:
        if default is None:
            raise ModelInvalid("model is required")
        return default
    for key, repo in MODELS.items():
        if v in (key, repo, DISPLAY[key]):
            return key
    raise ModelInvalid(f"model must be one of {', '.join(NAMES)}")


def for_task(key: str, task: str) -> tuple[str, str | None]:
    """The model a job really runs on for its task, plus a note when it differs from the requested one.
    `task='translate'` with a model that can't translate (Turbo) -> Large-v3; everything else is unchanged."""
    if task == "translate" and not TRANSLATES.get(key, True):
        return TRANSLATE_MODEL, translate_note(key)
    return key, None


def translate_note(key: str) -> str:
    return f"{DISPLAY[key]} can't translate — translated with {DISPLAY[TRANSLATE_MODEL]}"


def translate_missing(worker_name: str) -> str:
    """The honest error when a translation needs Large-v3 and the worker doesn't have it (never Turbo instead)."""
    return (f"Translating into English needs {DISPLAY[TRANSLATE_MODEL]} ({DISPLAY['turbo']} can't translate), "
            f"and it isn't downloaded on {worker_name}; download Large-v3 in System → Workers & models")


def key_for_repo(repo: str | None) -> str | None:
    return next((k for k, r in MODELS.items() if r == repo), None)


def lenient(value, default: str) -> str:
    """/v1: OpenAI clients send "whisper-1" etc.; a known name picks that model, anything else the default."""
    try:
        return check_model(value, default)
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
    if row["kind"] == "native":
        return MODELS[key]
    if models_capable(row):
        return WORKER_IDS[key]
    return None


def used_name(row, key: str) -> str:
    """What a job records as its model: the key on workers that take a per-request model (native and
    model-managing), the configured model elsewhere."""
    return key if row is not None and (row["kind"] == "native" or models_capable(row)) else (
        (row["model"] if row is not None else None) or "whisper")
