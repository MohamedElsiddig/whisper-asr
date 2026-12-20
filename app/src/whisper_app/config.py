"""Settings from env (pydantic-settings). Runtime-editable values live in the DB (see db.settings)."""
import logging
import os
from functools import cached_property

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

log = logging.getLogger(__name__)

LANGS = ("ar", "en", "auto")
# P10 MW2: Wyoming (Home Assistant) limits read from env. A bad value falls back to its default with a warning
# instead of stopping the app (the listeners are optional; the console must still start).
WYOMING_NUMBERS = {"wyoming_max_listeners": (8, 1, 64), "wyoming_max_conn": (4, 1, 64),
                   "wyoming_max_conn_total": (16, 1, 256), "wyoming_idle_sec": (30, 1, 3600),
                   "wyoming_max_conn_sec": (300, 5, 86400), "app_host_port": (9000, 1, 65535), "app_tls_port": (8443, 1, 65535)}
# P10 MP: the LM Studio conversation proxy (lm_proxy.py). Same rule: a bad value -> the default + a warning.
LM_PROXY_NUMBERS = {"lm_proxy_port": (10320, 1024, 65535), "lm_proxy_max_body_mb": (8, 1, 64),
                    "lm_proxy_max_concurrent": (4, 1, 32), "lm_proxy_first_byte_sec": (120, 1, 3600),
                    "lm_proxy_queue_sec": (120, 1, 3600),
                    "lm_proxy_idle_sec": (60, 1, 3600), "lm_proxy_max_sec": (600, 10, 86400),
                    "lm_proxy_write_stall_sec": (30, 1, 3600)}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore")

    worker_url: str = "http://host.docker.internal:9001"
    worker_token: str = ""
    worker_retry_sec: float = 10.0
    worker_probe_ttl: float = 5.0   # worker status probes are cached this long

    # Seeds for runtime settings (stored in the DB on first boot, then edited via PUT /api/settings).
    # Retention seeds; "" or "null" = keep forever.
    audio_retention_days: str = "7"
    transcript_retention_days: str = ""
    document_retention_days: str = ""
    model_idle_unload_min: float = Field(5, ge=0, le=1440)
    default_language: str = "auto"
    max_upload_mb: int = Field(5120, ge=1, le=51200)

    # Seeds for document providers (first boot only).
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    opencode_api_key: str = ""
    openai_model: str = ""
    opencode_model: str = ""

    data_dir: str = "/data"
    output_dir: str = "/output"
    host_home: str = "/Users/you"
    host_output_dir: str = ""          # Mac path of OUTPUT_DIR; default <HOST_HOME>/Downloads/whisper-asr
    allowed_dirs: str = ""             # comma-separated; default Downloads,Desktop,Documents under HOST_HOME
    static_dir: str = "/app/static"
    chromium_path: str = "/usr/bin/chromium"
    default_speed_x: float = 25.0
    app_internal_url: str = "http://127.0.0.1:9000"  # used by the stdio MCP proxy
    # Worker setup status written by `make up` / `make setup-worker` (run/ is bind-mounted read-only).
    worker_setup_file: str = "/host-run/worker-setup.json"
    # #50 S1: the agent script the printed one-liner fetches (GET /api/worker/install.sh). Baked into the app
    # image from worker/agent/; point it at the checkout when running the API outside the image.
    worker_agent_script: str = "/app/agent/install.sh"
    # #50 S3: the files a Mac without a worker installs (GET /api/worker/bundle.tar.gz): worker.py, its shared
    # helpers and the supervisor. Baked into the image by app/Dockerfile from the same sources, never a fork.
    worker_agent_bundle: str = "/app/worker-bundle"
    # Decision 27: SETUP_MODE in .env (make up asks): "full" | "app-only" (no local worker; remote workers only).
    setup_mode: str = ""
    # Decision 29: the host helper's output (run/helper via the read-only run/ mount) and its request folder (rw).
    helper_dir: str = "/host-run/helper"
    helper_requests_dir: str = "/host-helper/requests"
    # P12 S3: Microsoft / Google sign-in (client ids are public-client values; the *_base fields point the tests at fakes).
    ms_client_id: str = ""
    ms_tenant: str = "common"
    google_client_id: str = ""
    google_client_secret: str = ""
    oauth_ms_base: str = "https://login.microsoftonline.com"
    oauth_google_base: str = "https://oauth2.googleapis.com"
    graph_base: str = "https://graph.microsoft.com/v1.0"
    google_api_base: str = "https://www.googleapis.com"
    api_key: str = ""  # optional: if set, /v1 and /openai/v1 require "Authorization: Bearer <API_KEY>"

    # Optional access password for the whole app (2026-10-23). `app_password` only seeds it on first boot;
    # once set or cleared in Settings the stored value wins. Empty = never seed (open, as before).
    app_password: str = ""
    auth_pbkdf2_iterations: int = Field(210000, ge=1000)
    auth_trust_loopback: bool = True   # the container healthcheck and the stdio MCP proxy connect over loopback
    auth_max_failures: int = Field(10, ge=1, le=1000)
    # Q12: addresses/CIDRs (comma separated) of a reverse proxy whose `X-Real-IP` may be trusted, besides the
    # compose service `app-tls` (client_ip.py). Empty = only `app-tls`.
    trusted_proxy_ips: str = ""
    # Item 6: the HTTPS proxy's public part (`make tls` writes run/tls/public/{server.crt,spki_sha256}; compose mounts
    # that directory read-only at /tls-public, never server.key) and the port it is published on (docker-compose.yml).
    tls_public_dir: str = "/tls-public"
    app_tls_port: int = 8443

    # P10 MW2: Wyoming listeners for Home Assistant (docs/plans/WYOMING-PLAN.md §3.5, §6.1). WYOMING_BIND / WYOMING_PORTS
    # are what deploy/compose.wyoming.yml publishes; the override also hands the same values (shell first, then .env)
    # to the container through `environment`, so the app always sees what compose published. The app reads them to
    # validate ports, show the bind and apply the refuse rule. WYOMING_PORTS is parsed by
    # wyoming_listeners.parse_port_range (a bad value -> the default + the overview warning `bad_port_range`).
    wyoming_bind: str = "127.0.0.1"
    wyoming_ports: str = "10310-10319"
    wyoming_listen_host: str = "0.0.0.0"      # inside the container (tests: 127.0.0.1)
    wyoming_max_listeners: int = 8            # stored listeners, stt + tts
    wyoming_max_conn: int = 4                 # connections per listener
    wyoming_max_conn_total: int = 16          # connections across listeners
    wyoming_idle_sec: float = 30
    wyoming_max_conn_sec: float = 300         # a connection's lifetime
    app_host_port: int = 9000                 # the app's host port (reserved for listeners)
    # #70: far-field enhancement of every STT listener's audio (on by default; a stored runtime setting
    # `wyoming_enhance` / `wyoming_denoise` wins and needs no restart). WYOMING_DENOISE is the optional noise gate.
    wyoming_enhance: bool = True
    wyoming_denoise: bool = False
    wyoming_published: str = ""               # "1" = set by deploy/compose.wyoming.yml (the range is published)

    # Stage MT: text-to-speech. The Paradee companion (compose service tts-paradee, no published port) and the
    # voice-model folder (the tts-models volume, shared read-only with the companion at the same path).
    # TTS_MAX_CHARS (default 5000: longer text is refused, never truncated) and TTS_ENGINE_TIMEOUT_SEC (default
    # 20 s: the longest wait for the next audio block) and TTS_FIRST_BYTE_SEC (default 75 s: a request's first audio,
    # a cold LFM3 load) are read from env by tts.py / worker_client.py.
    tts_paradee_url: str = "http://tts-paradee:8080"
    tts_models_dir: str = "/tts-models"

    # P10 MP: the LM Studio conversation proxy (lm_proxy.py, docs/API-CONTRACT.md "LM Studio conversation proxy").
    # LM_PROXY_PORT is published by deploy/compose.wyoming.yml on WYOMING_BIND (container port = host port); the rest
    # are its limits. On/off, the key, the allowlist and the model choice live in the DB (System → Home Assistant).
    lm_proxy_port: int = 10320
    lm_proxy_max_body_mb: int = 8             # a request body above this is refused (413)
    lm_proxy_max_concurrent: int = 4          # generation requests at once; more queue (FIFO)
    lm_proxy_queue_sec: float = 120           # a generation over the cap waits this long for a slot, then 429 busy
    lm_proxy_first_byte_sec: float = 120      # LM Studio's first answer byte (a cold model load)
    lm_proxy_idle_sec: float = 60             # the longest gap between two streamed chunks
    lm_proxy_max_sec: float = 600             # one answer's whole lifetime
    lm_proxy_write_stall_sec: float = 30      # a caller that stops reading is dropped after this

    @field_validator(*LM_PROXY_NUMBERS, mode="before")
    @classmethod
    def _lm_proxy_number(cls, value, info):
        default, low, high = LM_PROXY_NUMBERS[info.field_name]
        try:
            n = float(str(value).strip())
            if n != n or not low <= n <= high:
                raise ValueError
            return float(n) if info.field_name.endswith("_sec") else int(n)
        except (TypeError, ValueError):
            log.warning("%s=%r is not a number in %s..%s; using %s", info.field_name.upper(), value, low, high,
                        default)
            return default

    @field_validator(*WYOMING_NUMBERS, mode="before")
    @classmethod
    def _wyoming_number(cls, value, info):
        default, low, high = WYOMING_NUMBERS[info.field_name]
        try:
            n = float(str(value).strip())
            if n != n or not low <= n <= high:
                raise ValueError
            return n if isinstance(default, float) or info.field_name.endswith("_sec") else int(n)
        except (TypeError, ValueError):
            log.warning("%s=%r is not a number in %s..%s; using %s", info.field_name.upper(), value, low, high,
                        default)
            return default

    def retention_seed(self, name: str) -> int | None:
        raw = str(getattr(self, name)).strip().lower()
        if raw in ("", "null", "none", "never"):
            return None
        days = int(raw)
        if not 0 <= days <= 36500:
            raise ValueError(f"{name.upper()} must be 0..36500 or empty")
        return days

    @cached_property
    def allowed_dir_list(self) -> list[str]:
        if self.allowed_dirs.strip():
            raw = [d.strip() for d in self.allowed_dirs.split(",") if d.strip()]
        else:
            raw = ["~/Downloads", "~/Desktop", "~/Documents"]
        return [self.expand_home(d) for d in raw]

    @cached_property
    def host_output_path(self) -> str:
        return self.host_output_dir or os.path.join(self.host_home, "Downloads", "whisper-asr")

    def expand_home(self, path: str) -> str:
        if path == "~" or path.startswith("~/"):
            return self.host_home + path[1:]
        return path

    @property
    def db_path(self) -> str:
        return os.path.join(self.data_dir, "app.db")

    def sub(self, name: str) -> str:
        p = os.path.join(self.data_dir, name)
        os.makedirs(p, exist_ok=True)
        return p
