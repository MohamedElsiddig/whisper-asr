"""Local Whisper models the app can choose between (decisions 24/26). The app speaks short keys (`turbo`,
`large-v3`, as the UI does); native workers get the repo id in X-Options `model`. openai_compatible workers keep
their own configured model."""

MODELS = {
    "turbo": "mlx-community/whisper-large-v3-turbo",
    "large-v3": "mlx-community/whisper-large-v3-mlx",
}
DISPLAY = {"turbo": "large-v3-turbo", "large-v3": "large-v3"}     # the model's own name (labels, /v1 ids)
SIZES = {"turbo": 1_613_977_880, "large-v3": 3_083_522_487}         # download sizes (worker/worker.py KNOWN_MODELS)
DEFAULT_MODEL = "turbo"
NAMES = tuple(MODELS)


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


def key_for_repo(repo: str | None) -> str | None:
    return next((k for k, r in MODELS.items() if r == repo), None)


def lenient(value, default: str) -> str:
    """/v1: OpenAI clients send "whisper-1" etc.; a known name picks that model, anything else the default."""
    try:
        return check_model(value, default)
    except ModelInvalid:
        return default


def repo_for(row, key: str) -> str | None:
    """The `model` to send to a worker: the repo id for native workers, None (their own model) otherwise."""
    return MODELS[key] if row["kind"] == "native" else None


def used_name(row, key: str) -> str:
    """What a job records as its model: the key on native workers, the configured model elsewhere."""
    return key if row["kind"] == "native" else (row["model"] or "whisper")
