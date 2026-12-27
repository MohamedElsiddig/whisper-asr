# API reference

> **Purpose:** Every HTTP endpoint the app, workers and clients expose, with request/response shapes and errors. · **Audience:** developers, agents · **Status:** current

The single source of truth for the console API, the OpenAI-compatible API, MCP, the worker protocol and the companion services.

## Overview

All bodies are JSON in UTF-8 unless a section says otherwise. Times are ISO-8601 UTC strings; durations are seconds (float).

### Base URLs

| Surface | Base URL (defaults) | Section |
|---|---|---|
| Console API | `http://localhost:9000/api` (host port `APP_HOST_PORT`) | [Endpoints](#endpoints-api) |
| OpenAI-compatible | `/v1` (OpenAI layout) and `/openai/v1` (Groq layout) on the app | [OpenAI- and Groq-compatible](#openai--and-groq-compatible-v1-and-openaiv1) |
| MCP | `/mcp` on the app (Streamable HTTP); stdio via `docker exec` | [MCP](#mcp-mcp-streamable-http-and-stdio-via-docker-exec) |
| MLX worker (macOS) | `http://127.0.0.1:9001` | [Worker](#worker-native-1270019001-header-x-worker-token-on-every-route) |
| CUDA worker (Linux) | port `9000` on the GPU host | [Model-managing workers](#model-managing-workers) |
| LM Studio proxy | port `10320` (`LM_PROXY_PORT`) | [LM Studio conversation proxy](#lm-studio-conversation-proxy) |
| Home Assistant (Wyoming) listeners | one port each, from `WYOMING_PORTS` (default `10310-10319`) | [Home Assistant (Wyoming) listeners](#home-assistant-wyoming-listeners) |

### Access control

- **Access password** (optional). Once set, every route needs it: HTTP Basic (any username) or `Authorization: Bearer <password>`. `GET`/`HEAD /v1/models` and loopback clients are exempt (`AUTH_TRUST_LOOPBACK=0` removes the loopback exemption). See [Authentication](#authentication).
- **Per-client API keys** (`wak_<id>_<secret>`), scoped to `v1`, `mcp`, `lm_proxy` and/or `upload`. No key opens the console `/api` except `upload` on `POST /api/jobs`. See [API keys per client](#api-keys-per-client).
- **Workers** require the `X-Worker-Token` header on every route. See [Worker auth](#worker-auth-x-worker-token).
- Console writes that change state refuse cross-site browser requests (`403`, `check_origin`) where a section says so.

### Error format

- `/api/*`: `{"error": string, "detail": ...}` with the HTTP status; some routes add a `code` (for example `{error, detail, code}` or `{code, message, retryable}`), as documented in their section.
- `/v1` and `/openai/v1`: the OpenAI shape `{"error": {"message", "type", "param", "code"}}`.
- `401` and `429` (failed-password lockout) use the same two shapes.

## Contents

- [Types](#types)
- [Authentication](#authentication)
- [API keys per client](#api-keys-per-client)
- [HTTPS (optional secure context)](#https-optional-secure-context)
- [Endpoints (`/api`)](#endpoints-api)
- [OpenAI- and Groq-compatible (`/v1` and `/openai/v1`)](#openai--and-groq-compatible-v1-and-openaiv1)
- [MCP (`/mcp` Streamable HTTP, and stdio via `docker exec`)](#mcp-mcp-streamable-http-and-stdio-via-docker-exec)
- [Worker (native, `127.0.0.1:9001`, header `X-Worker-Token` on every route)](#worker-native-1270019001-header-x-worker-token-on-every-route)
- [Watchdog (native workers)](#watchdog-native-workers)
- [Filler filter](#filler-filter)
- [Document-generation providers](#document-generation-providers)
- [Document prompts](#document-prompts)
- [MCP documents written by the client](#mcp-documents-written-by-the-client)
- [Workers](#workers)
- [Model detection and download](#model-detection-and-download)
- [Model-managing workers](#model-managing-workers)
- [Parakeet (CUDA worker)](#parakeet-cuda-worker)
- [Parakeet routing](#parakeet-routing)
- [Arabic-dialect Whisper Turbo and fixed listener languages](#arabic-dialect-whisper-turbo-and-fixed-listener-languages)
- [Language detection](#language-detection)
- [Call recording, two channels](#call-recording-two-channels)
- [Live transcription](#live-transcription)
- [Local model choice, A/B compare, fresh-Mac setup](#local-model-choice-ab-compare-fresh-mac-setup)
- [This machine: host helper and no speech on mic](#this-machine-host-helper-and-no-speech-on-mic)
- [Vocabulary](#vocabulary)
- [Quiet / whispered speech boost](#quiet--whispered-speech-boost)
- [Word search](#word-search)
- [Search by meaning](#search-by-meaning)
- [Link import](#link-import)
- [Text model and Clean up](#text-model-and-clean-up)
- [Line editing and suggestions](#line-editing-and-suggestions)
- [Translate with](#translate-with)
- [Dictation translation](#dictation-translation)
- [GPU sharing](#gpu-sharing)
- [Home Assistant (Wyoming) listeners](#home-assistant-wyoming-listeners)
- [LM Studio conversation proxy](#lm-studio-conversation-proxy)
- [Text-to-speech](#text-to-speech)
- [Clear all history](#clear-all-history)
- [Dictation setup](#dictation-setup)
- [Remote worker setup](#remote-worker-setup)
- [Cloud transcription: jobs, settings and routing](#cloud-transcription-jobs-settings-and-routing)
- [Dictation history](#dictation-history)
- [Tone per app](#tone-per-app)
- [Edit by voice](#edit-by-voice)
- [Assistant key](#assistant-key)
- [Streaming preview](#streaming-preview)
- [Remote server for Whisper Dictate](#remote-server-for-whisper-dictate)
- [Speakers](#speakers)
- [Notes and collaboration](#notes-and-collaboration)
- [Meetings, calendars and action items](#meetings-calendars-and-action-items)
- [Connectors and templates](#connectors-and-templates)
- [Native desktop console and Microsoft/Google sign-in](#native-desktop-console-and-microsoftgoogle-sign-in)

## Types

Shared TypeScript shapes used by the console API (`Job`, `JobDetail`, `Segment`, `Health`, `Settings` and related types).

```ts
type JobStatus = "fetching" | "queued" | "running" | "done" | "failed" | "cancelled";
type Lang = "ar" | "en" | "auto";

interface Job {
  id: string;                 // ulid
  filename: string;
  source: "upload" | "record" | "api" | "mcp" | "link" | "homeassistant" | "dictation";   // "dictation" = P8.1 (a /v1 call
                                     // with X-Dictation-Id), see "P8.1 — Dictation history"
  size_bytes: number;
  audio_sec: number | null;   // known after decode
  language_req: Lang;
  language: string | null;    // detected/used, e.g. "ar"
  language_source: "detected" | "chosen" | null;   // decision 2a; UI shows "Arabic (auto-detected)"
  language_confidence: "unsure" | null;            // "unsure" when Auto fell back (default language / ar-en lean)
                                     // Scope (BUG-10): Auto picks only ar/en for CONSOLE jobs (source upload |
                                     // record | link, and their A/B re-runs) and Live. The OpenAI-compatible
                                     // /v1 API (/v1/audio/transcriptions, /v1/audio/translations; source "api"),
                                     // MCP and Home Assistant keep detecting ANY language (French still
                                     // translates). For an unsure console job `language` is the duration-weighted
                                     // majority of the languages its chunks were transcribed in.
  task: "transcribe" | "translate";   // P8: what the worker was asked to do with the audio. "transcribe" = write
                                     // down what is said; "translate" = Whisper's translate task (speech in any
                                     // language -> English), i.e. a job created by POST …/audio/translations.
  worker_id: string | null; worker_label: string | null; worker_requested: string | null;   // change 11
  prompt: string;
  status: JobStatus;
  progress: number;           // 0..1, estimated while running
  eta_sec: number | null;
  chunks_done: number; chunks_total: number | null;   // long audio is processed in ~15-min chunks
  upload_bytes?: number;      // client-side only during upload
  filtered_count: number;     // segments removed by the filler filter
  queue_position: number | null; // 1-based when queued
  error: string | null;       // a failed link fetch carries the friendly download message here
  created_at: string; started_at: string | null; finished_at: string | null;
  processing_sec: number | null;
  speed_x: number | null;     // audio_sec / processing_sec
  segment_count: number;
  audio_available: boolean;   // false after retention sweep, and while a link is still fetching
  source_url: string | null;  // P3.8 S4: the link this job was fetched from (null for a file/recording/API job)
  fetch_status: "pending" | "downloading" | "done" | "failed" | "cancelled" | null;   // the download phase
  fetch_progress: number | null;  // 0..1 while downloading (null when the size is unknown)
  fetch_bytes: number | null;     // bytes downloaded so far
  fetch_total: number | null;     // the download's total when the site reports it
  vocab_used?: string[];      // P3.8 S1: the vocabulary terms this job's prompt carried ([] = none / an API call)
  fallback_reason?: "not_english" | "timeout" | "unavailable" | null;   // P11: Parakeet asked for, Whisper answered
  vocab_skipped?: "parakeet_no_prompt" | null;                           // P11: a prompt/vocabulary a Parakeet chunk dropped
  model_parts?: { model: string; audio_sec: number; chunks: number }[] | null;   // P11: what ran how much (see "Parakeet routing")
  quiet?: Quiet | null;       // P3.8 S2: what the quiet-speech boost did (null = nothing measured; see "Quiet boost")
  cleanup?: Cleanup | null;   // P3.8 S5: the cleaned copy (null = never cleaned up); see "Text model + Clean up"
  documents: { status: "none" | "running" | "done" | "failed"; error: string | null;
               provider_label: string | null;   // "Claude", "OpenCode Zen", "MCP client", ...
               model: string | null;
               doc_type: "srs" | "notes" | "mixed" | null;   // Document A type, parsed from <!-- type: --> (fallback srs)
               generated_at: string | null;   // ISO time the files were last written (change 13)
               files: { kind: "srs" | "translation"; format: "html" | "pdf"; name: string; url: string; host_path: string;
                        title: string;
                        lang: "en" | "ar" }[] };   // the document's language (files made before the field = "en")
                                               // title: the document's own title, from its <!-- title: --> comment;
                                               // translation fallback "Conversation · <date>"; older jobs parsed from the saved HTML
}
interface Segment { idx: number; start: number; end: number; text: string;
  // P4 (see "Speakers"): present only once speakers were found for the recording
  speaker_key?: string; speaker_name?: string; speaker_manual?: boolean; }
// Only with GET /api/jobs/{id}?include_filtered=1 (decision 21): every stored segment, plus
//   filtered: boolean; filter_reason: "silent" | "filler" | "call_long_span" | null
// Default responses, SSE `segments`, exports and documents contain kept segments only.
interface JobDetail extends Job { segments: Segment[]; segments_cleaned?: CleanedSegment[]; speakers_list: JobSpeaker[]; }
// segments_cleaned is present whenever a stored cleaned copy exists (P3.8 S5, see "Text model + Clean up") —
// including after a failed re-run, which keeps the previous copy.

interface Health {
  status: "healthy" | "degraded" | "worker_offline";
  error: "worker_offline" | "worker_auth" | "model_not_found" | null;   // degraded+model_not_found keeps jobs queued
  worker: { online: boolean; model_loaded: boolean; device: string;      // "Apple M5 Max"
            backend: "mlx" | "cuda" | "cpu";   // phase 2 adds cuda/cpu Docker workers (ARCHITECTURE §13)
            model_present: boolean | null;     // null while offline
            model_id: string | null;           // "mlx-community/whisper-large-v3-turbo"
            loaded_model: string | null;       // optional: the model actually resident now ("large-v3"), from the
                                               // worker's loaded_models (CUDA) / model when loaded (native); null when
                                               // nothing is loaded. `model`/`model_id` stay the configured model.
            busy: boolean; error: string | null;
            runtime: string;      // "metal · mlx"
            model: string;        // "large-v3-turbo"
            model_path: string; dtype: string;   // "fp16"
            active_mem_bytes: number; peak_mem_bytes: number; total_mem_bytes: number;
            mem_kind: "unified" | "vram" | null;   // optional: "unified" = Mac RAM (MLX), "vram" = GPU memory
            gpu_name: string | null;               // optional: "NVIDIA GeForce RTX 4070 Laptop GPU"; `device` stays "cuda"
            // Both are absent/null on a plain OpenAI-compatible server (no /api/system route); bytes are 0 then.
            idle_unload_min: number; last_used_at: string | null; uptime_sec: number;
            restarts_today: number; last_restart_at: string | null;      // watchdog (native default worker)
            restart_note: string | null;        // "worker restarted HH:MM" (today only) for the runtime line
            last_restart_reason: string | null };
  app: { uptime_sec: number; version: string; api: number /* P12: integer API level, see "P12 > Native clients" */ };
  queue: { waiting: number; running: number };
  limits: { max_upload_mb: number };
  ytdlp_version: string | null;   // P3.8 S4: "2026.10.21" (the dialog footer); null when yt-dlp is missing
  features: { builtin_text_model: boolean; cloud_text_model: boolean; text_model_source: string;
              notes?: boolean };   // P9: true once the Notes routes exist (absent on older servers)
                                  // P3.8 S5: Built-in needs a positive MLX signal (false for a CUDA worker,
                                  // even one whose /health has no `backend` key); cloud = a saved provider with
                                  // a key and a model. Read without any request.
  decoding: string;           // "greedy decode · anti-loop on"
}

interface Stats {
  today: { audio_sec: number; jobs: number; failed: number };
  throughput: { median_speed_x: number | null; window_jobs: number };  // last N done jobs (N=window_jobs, max 20)
  speed_series: { t: string; speed_x: number }[];                      // last 30 done jobs, oldest first
}

interface Settings {
  audio_retention_days: number | null;       // null = never delete; 0 = delete right after transcription; default 7
  transcript_retention_days: number | null;  // null = never (default). Deletes the whole job: segments, exports, audio, app copies of documents
  document_retention_days: number | null;    // null = never (default). Deletes generated docs in /data/docs only
  model_idle_unload_min: number; default_language: Lang;   // default "auto" (owner, 2026-10-21; was "ar")
  filler_filter: boolean;      // default true: drop known Whisper credit/subtitle hallucinations (see "Filler filter")
  final_model: "turbo" | "large-v3" | "parakeet-v2";   // default "turbo"; Parakeet = P11 (English only)
  live_model: "turbo" | "large-v3" | "parakeet-v2" | "cohere";   // cohere: CUDA worker only (see Live model semantics)
  parakeet_fallback_model: "large-v3" | "turbo" | "cohere"; // P11, default "large-v3": what runs when audio is not English
  parakeet_min_en_prob: number;                        // P11, read-only: 0.8, the English bar for a Parakeet chunk
  filler_call_rule: boolean;   // default true: two-channel jobs drop any <= 6-word segment spanning >= 20 s (decision 21)
  echo_filter: boolean;        // default true: two-channel jobs hide "You" lines that repeat the system audio (filter_reason "echo", P4 S5)
  vocabulary_on: boolean;      // default true (P3.8 S1): send the owner's vocabulary with final jobs and Live sessions
  vocabulary_budget_chars: number;  // default 550: the term list's character budget (see "Vocabulary")
  quiet_boost: "auto" | "off" | "always";   // default "auto" (P3.8 S2, D7); see "Quiet boost"
  quiet_target_rms: number;    // default 0.06 (≈ -24 dBFS): the speech level a boost aims for (0 < x <= 1)
  quiet_max_gain_db: number;   // default 18: the most a boost may add (0..60)
  quiet_min_snr_db: number;    // default 12: a background closer than this to the speech is not boosted (0..120)
  import_enabled: boolean;     // default true (P3.8 S4, D4): "From a link"; false = no button and the API refuses
  import_max_minutes: number;  // default 180: the longest link audio (1..1440)
  import_max_mb: number;       // default 1024: the largest link download (1..51200)
  text_model_source: "lmstudio" | "ollama" | "builtin" | "cloud";   // P3.8 S5, default "lmstudio"
  text_model_base_url: string; // the local server's OpenAI-compatible URL ("" = the source's default)
  text_model_name: string;     // the model id ("" = none chosen yet; Built-in ignores it)
  text_model_provider_id: string | null;   // cloud only: a providers row (null = the first usable one)
  text_model_cloud_allowed: boolean;       // default false (D3): the cloud switch; a confirm is still needed
  cleanup_auto: boolean;       // default false (D8: manual). On = clean up every finished job; never cloud
  builtin_model: string | null;   // #44/#47: the saved built-in registry key ("3.5-2b", …); null = the worker's
                                  // default. A legacy key ("3b", "text-qwen2.5-7b-q4") is migrated on read
  unload_whisper: boolean | null; // #44: null = the band's default (true on a swap card)
  builtin_n_ctx: number | null;   // #44f/#47g: the saved context (8192–65536, a 256-token step); null = the
                                  // worker's default
  access_password_set: boolean;  // read-only: is the app-wide access password set (see "Authentication")?
  app_published: "local" | "network";  // read-only (A76): APP_BIND not loopback, or the HTTPS proxy runs
  dictation_history: boolean;    // P8.1, default true: "Keep dictation history" (see "P8.1 — Dictation history")
}
// PUT /api/settings?dry_run=1 → { would_delete: { audio: n, transcripts: n, documents: n } } so the UI can confirm before shrinking a window.
// Retention never touches files in the owner's folders (~/Downloads/whisper-asr copies are the owner's).
```

## Authentication

The app is open (today's behaviour) until an access password is set. Once set, **every** route needs it:
the web UI and its static files, `/docs`, `/openapi.json`, all of `/api` (including the `/api/events` SSE
stream), `/mcp`, `/v1` and `/openai/v1`.

- **Browsers** get the standard HTTP Basic dialog: any username, the password as the password
  (`WWW-Authenticate: Basic realm="Whisper ASR", charset="UTF-8"`). The same-origin `EventSource` reuses
  the cached credential, so `/api/events` keeps working.
- **OpenAI-compatible clients** send the password as an API key: `Authorization: Bearer <password>`.
  If the username field is used and the password part is empty (`-u <password>:`), the username is taken
  as the password.
- **Exempt:** `OPTIONS`, `GET`/`HEAD /v1/models` (the container healthcheck target) and requests whose ASGI
  client address is loopback (the in-container healthcheck and the stdio MCP proxy). The path match is exact
  and case-sensitive: `/V1/models`, `/v1/models/` and `/v1/models-…` are gated. `AUTH_TRUST_LOOPBACK=0` turns
  the loopback exemption off.
- **MCP over HTTP:** `POST/GET /mcp` is gated like everything else. Host clients (`claude mcp add --transport
  http … --header "Authorization: Bearer <password>"`, or LM Studio's `"headers"` entry) must send the
  password, because a request from the host reaches the container through the Docker gateway, not loopback.
  Every host-originated request shares that one gateway address, so failures there use one shared counter;
  requests from real LAN addresses are counted separately.
- **Lockout:** 10 (`AUTH_MAX_FAILURES`) failed attempts from one address within 5 minutes → `429` with
  `Retry-After: 30` for that address. Loopback is never locked out. A success or a password change resets the
  counter. Both the failure counters and the success cache are **per process**: the image runs a single
  uvicorn worker today, so the limit is global; running more workers would multiply the attempts allowed and
  make a success in one worker invisible to the others.
- **401 shape:** `/v1` and `/openai/v1` use the OpenAI error shape
  (`{"error": {"message", "type": "authentication_error", "param": null, "code": "invalid_api_key"}}`); all
  other paths use `{"error": "authentication required", "detail": ...}`. 429 uses the same shapes.
- **Unset = exactly the old behaviour.** The password is a write-only setting:

```jsonc
// PUT /api/settings  (validated in the endpoint, never echoed in a 422)
{ "access_password": "8..200 characters" }       // set or replace
{ "access_password_clear": true }                // remove (stored as "", which beats an APP_PASSWORD seed)
```

Rules: one of the two fields per request; not `null`; 8–200 characters; no leading/trailing whitespace.
The hash (PBKDF2-HMAC-SHA256, 16-byte salt, `AUTH_PBKDF2_ITERATIONS` default 210000) lives in the
`settings` table; the API only ever returns `access_password_set`.
`APP_PASSWORD` in `.env` seeds the password on first boot only (once the key exists, including `""`, env is
ignored). An invalid `APP_PASSWORD` (after stripping, shorter than 8 or longer than 200 characters) is
**ignored with a startup warning** — the app starts with no password instead of crash-looping. `make
reset-password` clears it for lockout recovery. The worker ports (native 9001, CUDA 9000) are **not**
covered.

## API keys per client

Each app gets its own revocable key instead of sharing one `API_KEY`. Code: `app/src/whisper_app/api_keys.py`
(service), `api_keys_api.py` (`/api/keys`), the gate in `auth.py`.

**Key.** `wak_<8-char id>_<32 random bytes, base64url>` (e.g. `wak_k3x9q0ab_...`, 56 characters). Shown **once**, at
create and rotate. Only its sha256 and the lookup prefix `wak_<id>` are stored (table `api_keys`; usage in
`api_key_usage`, one counter per key and UTC day, kept 90 days). Checked with `hmac.compare_digest`; an unknown prefix
costs a dummy compare. The active keys are cached in memory and reloaded after every write, so a request does no
DB I/O. Keys, tokens and headers are never logged: key ids and names only.

**Scopes (a key has one or more).**

| scope | opens |
|---|---|
| `v1` | `/v1` and `/openai/v1`: transcription, translation, `text/translate`, `text/cleanup`, `audio/speech` (TTS) |
| `mcp` | `/mcp` |
| `lm_proxy` | the LM Studio conversation proxy (its own port, see below) |
| `upload` | `POST /api/jobs` only (exact method and path; #95 iPhone share, multipart `file`, optional `language`, `source`). Every other `/api` route, `/v1` and `/mcp` answer `401` to it. Works with the access password set. A `v1`/`mcp` key cannot upload |

**No key opens the console `/api`** (including `/api/keys`) except `upload` on `POST /api/jobs`: only the access password does.

**Who is let in, and when (the switches).** Two settings rows, `api_require_key_v1` and `api_require_key_mcp`
(booleans; `PUT /api/keys/require`). `GET /api/keys` reports each as `{on, source}`.

| situation | `/v1` and `/openai/v1` | `/mcp` |
|---|---|---|
| no password, switch off (default) | open, any or no bearer (as before) | open |
| no password, switch on | needs a valid `v1` key | needs a valid `mcp` key |
| password set (any switch) | needs the password **or** a valid scoped key | same |
| loopback client (`AUTH_TRUST_LOOPBACK` on) | trusted (exception: required only by the env `API_KEY`, no password: needs the key, as before) | trusted |

The password always still works and is the only credential for `/api`. `GET`/`HEAD /v1/models` stays exempt. A key
may be sent as `Authorization: Bearer wak_...` or pasted into the password field of HTTP Basic (so the dictation apps,
which send the password as Bearer, work unchanged with either). A wrong credential from a LAN address counts toward
the existing lockout (429 after `AUTH_MAX_FAILURES`), whether it is a bad password or a bad `wak_` key. A valid key
used while the switch is off is still counted (last used, uses).

**The env `API_KEY` and the switch.** A non-empty `API_KEY` in `.env` is seeded as a legacy row "Legacy API_KEY
(.env)" (`legacy: true`, scope `v1`, prefix `legacy-env`, matched by full hash) and, while the switch has never been
stored, counts as the switch **on** (`require.v1 = {on: true, source: "env"}`): `/v1` needs it (or another `v1` key, or
the password), exactly today's rule. An explicit `PUT /api/keys/require {"v1": false}` beats the env (the owner turned
it off). Revoking the legacy row ends the env value for good (it stays revoked across restarts). A **changed** env
value re-seeds the row (and lifts the revoke: a new value is a new key). Removing `API_KEY` from `.env` leaves the row
in place: revoke it on the card. A legacy row cannot be rotated, have its scopes changed or be deleted (409
`legacy_key`); create a new key and revoke it. Today's rule is kept exactly while the requirement comes from the env alone and no access password is set: then
even a loopback caller needs the key (as before). Once the owner stores the switch (either way) or a password is
set, loopback is trusted as in the table above.

**Keys only protect the API when a console password is set (owner decision, accepted as is).** `/api/keys` is part
of `/api`, which with no access password is open to anyone who can reach the app (as all of `/api` always was). So
with no password, any host on the LAN can create keys, revoke them or switch "Require a key" off. The switches and
keys are a real gate only together with an access password; on a LAN, set one first.

**Loopback with both set (intended).** With `API_KEY` in `.env` **and** an access password, a loopback caller is
trusted (the env-only strictness above applies only while no password is set).

### `/api/keys` (behind the access password; writes refuse cross-site, `check_origin` 403)

Responses carry `Cache-Control: no-store`. Errors: `{error, detail, code}`, never repeating the input.

- `GET /api/keys` ->
  `{keys: [Key], require: {v1: {on, source}, mcp: {on, source}}, scopes: ["v1","mcp","lm_proxy","upload"], limits: {max_keys: 50, max_name: 64}}`
  with `Key = {id (ULID), name, prefix, scopes, created_at, last_used_at, revoked_at, legacy, uses_24h, uses_7d}`.
  `uses_24h` = uses today (UTC day), `uses_7d` = the last 7 UTC days; both include uses not yet written, and
  `last_used_at` too. `source` is `setting` (stored), `env` (v1 only: `API_KEY` set) or `default`. Never a hash or key.
  Revoked rows stay listed (`revoked_at` set) until deleted. The LM Studio proxy's key is a normal row (below).
- `POST /api/keys {name, scopes}` -> **201** `{key, item: Key}`; `key` is the only time the secret is shown.
  422 `bad_name` (empty, > 64 characters), `bad_scopes` (empty/unknown); 409 `too_many_keys` (50 rows including
  revoked ones; delete revoked keys to make room).
- `POST /api/keys/{id}/rotate` -> `{key, item}`; the old secret stops at once. 409 `legacy_key` / `revoked`; 404.
- `PATCH /api/keys/{id} {name?, scopes?}` -> Key (422 `unknown_field`, `empty_patch`).
- `DELETE /api/keys/{id}` revokes (idempotent) -> Key. `DELETE /api/keys/{id}?purge=1` deletes an already revoked,
  non-legacy key and its usage -> `{id, deleted: true}`; 409 `not_revoked` / `legacy_key`.
- `PUT /api/keys/require {v1?: bool, mcp?: bool}` -> the `GET` body. 422 for anything else.

**#69 live updates.** Topic `api_keys`: bumped by any write to `api_keys` and by the two switch settings. The usage
buffer is written by one transaction every 60 s and at shutdown, only when something was used (an empty flush writes
and bumps nothing; one flush bumps once). `api_key_usage` maps to no topic. Usage is counted in memory per request:
no DB write on the request path.

**LM Studio proxy keys.** `lm_proxy` is a third scope of the same store: the proxy (same process, own port) verifies
the caller through the shared in-memory cache (`Authorization: Bearer ...` or `x-api-key`), counts the use per key,
and still needs a key on every request: any active `lm_proxy` key opens it; with none, every request is `401` and the
listener stays off (`reason: no_key`). The proxy's original single key (`lm_proxy_key_hash`) is a legacy row on first
boot ("LM Studio proxy (original key)", prefix `legacy-lmproxy`, scope `lm_proxy`, `legacy: true`, `created_at` kept):
Home Assistant keeps working untouched. `POST /api/lm-proxy/key` still works and rotates **that row** (settings and
row change together, the old key stops at once, a revoked row comes back with the new key); `PATCH /api/lm-proxy`
enabling the proxy with no active key creates one the same way (shown once). `GET /api/lm-proxy` `key.set` is true
when any active `lm_proxy` key exists; `key.hint`/`created_at` describe the original key. Keys created in the API
keys card with scope `lm_proxy` are separate rows; the Recent requests ring holds no key and no key name.

**LM Studio proxy: busy.** At most `LM_PROXY_MAX_CONCURRENT` (default 4) generations run at once. A generation over that waits in a FIFO queue (up to 16 waiting) for a slot for up to `LM_PROXY_QUEUE_SEC` (default 120, 1-3600; shown as `limits.queue_sec` in `/api/lm-proxy`), so a slow turn (GPU handover, a model reload) makes later ones wait instead of failing. Only a full queue (at once) or a wait that ran out answers `429 busy` with `Retry-After: 1`. A caller that disconnects while queued leaves the queue and takes no slot. A request naming a model other than the one in flight (chat, completions, responses, embeddings) also waits, in the same FIFO and under the same `queue_sec` / `429 busy`, until that model's requests finish, because LM Studio evicts the running model and fails its requests when another is requested; the same model stays concurrent up to the cap, and a request without `model` counts as one more key (it never overlaps a named model). Model load/unload routes are not gated. When the gate switches to another model, and the GPU handover is on, the proxy first unloads the previous model's LM Studio instances (the protected list is kept; a client that alternates models, e.g. chat and embeddings, pays a model reload on every switch), because LM Studio otherwise fails to allocate the new model's buffers; if a load still fails with an allocate / `error loading model` message, it unloads every other loaded model and re-sends once. `POST /v1/embeddings` with `encoding_format: "base64"` (which LM Studio ignores) is answered with each `data[i].embedding` re-encoded as base64 little-endian float32 (answer buffered up to 32 MB; other formats and non-2xx pass through unchanged). A model not yet loaded (no 2xx answer since another model last ran) is let through one request at a time until one answers 2xx, then runs concurrently. A generation answered by LM Studio with its bare HTML `Internal Server Error` page, or a 400/500 naming a model load race (`Model is unloaded`, `Operation canceled`, `server is shutting down`, `Failed to load model`), before anything reached the caller is re-sent once after 1 s (never when the request has `tools` or `integrations`). Reads (`/v1/models`) are never capped.

## HTTPS (optional secure context)

Browsers only allow the microphone (`getUserMedia`) and the call recorder in a **secure context**
(`https://` or `localhost`), so `http://<lan-ip>:8010` cannot record from a phone. An optional nginx proxy
serves the *same* app over TLS; the plain HTTP service is untouched.

| | Plain (always) | TLS (opt-in, `make tls` / `make up-tls`) |
|---|---|---|
| URL | `http://<host>:${APP_HOST_PORT:-9000}` (interface from `APP_BIND`) | `https://<host>:${APP_TLS_PORT:-8443}`, all interfaces |
| Backend | the `app` container, `app:9000` | the same container, via the `app-tls` service (profile `tls`) |
| Certificate | — | self-signed, `run/tls/server.crt` (git-ignored): SANs `localhost`, `127.0.0.1`, `::1`, the host name and its LAN addresses; 825 days, RSA 2048 |

- **No API change.** Every route behaves identically on both origins; the web UI uses same-origin URLs, so
  `/api`, `/api/events` (SSE), `/mcp`, `/v1` and `/openai/v1` work over HTTPS as-is. Event streams are not
  buffered (`proxy_buffering off`, 1 h read timeout) and uploads are streamed to the app
  (`proxy_request_buffering off`, `client_max_body_size 0`): `MAX_UPLOAD_MB` is still enforced by the app.
- **Authentication:** proxied requests are not loopback, so the access password applies. The app still sees
  the **proxy's** address, not the device's: the failed-attempt limiter shares one counter for every proxied
  client (10 failures → `429` for the proxy, i.e. for all of them, for 5 minutes). `X-Forwarded-For` is
  ignored by design — do **not** run uvicorn with `--proxy-headers`/`FORWARDED_ALLOW_IPS=*`, or a LAN client
  could send `X-Forwarded-For: 127.0.0.1` and skip the password. For the same reason the proxy must never run
  with `network_mode: host`: requests would then arrive from loopback and the password would be skipped
  entirely.
- **Not proxied:** the worker ports (native `9001`, CUDA `9000`). The console does not need them from a
  phone; it talks to the app only.
- **LAN only:** a self-signed certificate on a home network, not a production TLS setup. Each device accepts
  the warning once; `FORCE=1 make tls` re-issues the certificate with the same private key (e.g. after the LAN address changed; `ROTATE_KEY=1` makes a new key) and
  `TLS_HOSTS="10.0.0.5 nas.lan"` adds names/addresses to it.


## Endpoints (`/api`)

The console REST API: jobs, exports, documents, health, stats, settings and the event stream.

| Method | Path | Body / query | Returns |
|---|---|---|---|
| POST | `/api/jobs` | multipart: `file`, `language` (default: the `default_language` setting, `auto` out of the box), `prompt`, `source` (`upload`/`record`), `task` (`transcribe` default / `translate` = Whisper's translate task, any language → English, P8). Streamed to disk; audio ogg/wav/m4a/mp3/flac/webm/aac/opus, video mp4/mov/mkv/m4v (audio track only) | `Job` (201). 413 if > max_upload_mb (default 5120 = 5 GB; early on Content-Length), 415 bad type or not decodable, 422 unknown `task`, 507 if `/data` free space < size × 1.5 |
| POST | `/api/jobs/from-url` | `{url, language?, prompt?, model?, worker_id?}` — P3.8 S4, see "Link import" | `Job` (201) with `status="fetching"`, `source="link"`, `source_url`; 403 when `import_enabled` is false, 422/502 with `{code, message, retryable}`, 429 when 3 fetches are already running |
| POST | `/api/link/resolve` | `{url}` — the dialog's preview (no download) | `{url, site, title, duration_sec, bytes_approx, audio, ytdlp_version, limits:{max_minutes,max_mb}}`; 403 `disabled` when link import is off, 429 `too_many` when 2 lookups are already running, 422/502 `{code, message, retryable}` |
| GET | `/api/jobs` | `q`, `status`, `language`, `since` (ISO), `limit` (≤200, default 50), `cursor` | `{ items: Job[], next_cursor: string \| null }` newest first. `status=fetching` lists links still downloading |
| GET | `/api/jobs/{id}` | | `JobDetail` |
| POST | `/api/jobs/{id}/cancel` | | `Job` (queued → cancelled; running → cancelled before the next chunk; the chunk in flight is discarded, finished chunks' segments are kept; **fetching** → the download child is killed, its temp dir removed, the job stays with `status="cancelled"`) |
| POST | `/api/jobs/{id}/retry` | optional `{language?: "ar"\|"en"\|"auto"}` (BUG-10: "Re-run as Arabic/English"; omitted = the original's language; `422` on another value) | new `Job` (requires audio_available, except a failed/cancelled **link** job: it is fetched again from its `source_url` and comes back as a new `fetching` job) |
| DELETE | `/api/jobs/{id}` | | 204 (deletes audio, transcript and documents) |
| GET | `/api/jobs/{id}/audio` | Range supported | audio bytes, original content-type |
| GET | `/api/jobs/{id}/export.{txt\|srt\|vtt\|json}` | `timestamps=1` for txt → `[MM:SS] text` lines; `cleaned=1\|0` picks the cleaned/original copy (absent = the job's stored switch, P3.8 S5) | file download (`Content-Disposition`): `<stem>_transcript.txt` (plain), `<stem>_transcript_timestamps.txt` (timestamps=1), `<stem>.srt/.vtt/.json`; cleaned: `<stem>_cleaned_…` |
| POST | `/api/jobs/{id}/documents` | optional `{provider_id, cleaned?, lang?}` (`cleaned` = the console's view, P3.8 S5; absent = the stored switch; `lang` = `"en"` default or `"ar"`, else 422) | `Job` (200, documents.status=running); 409 with `error` if no enabled provider has a key/model, or the job isn't done |
| GET | `/api/jobs/{id}/documents/{name}` | `download=1` → attachment | the generated html/pdf (served with a strict CSP) |
| GET | `/api/health` | | `Health` |
| GET | `/api/stats` | | `Stats` |
| GET | `/api/settings` / PUT `/api/settings` | `Settings` (partial on PUT; retention windows accept `null`); `?dry_run=1` | `Settings`, or `{would_delete}` for a dry run. Changing a window sweeps immediately |
| GET | `/api/events` | SSE | events below |

Errors on `/api/*`: `{ "error": string, "detail": ... }` with the HTTP status.

### SSE events (`/api/events`)

Server-sent events that keep the console up to date without polling.

- `event: job` → `data: Job` on every state/progress change (progress ticks at most once per second; includes `chunks_done`/`chunks_total`).
- `event: segments` → `data: { job_id, segments: Segment[], chunks_done, chunks_total }` after **each finished chunk**; `segments` is the full list so far (replace, don't append). Also sent after a refilter and after a **saved line edit** (`{ job_id, segments }`, the full kept list) — see "Line editing".
- `event: job_deleted` → `data: { id }` when a job is deleted (DELETE or transcript retention).
- `event: health` → `data: Health` every 10 s (and once on connect). The 2 s mode needs **both** a connected console **and** at least one enabled model-managing GPU worker (the `openai_compatible` kind our CUDA worker registers as): then the loop ticks every 2 s and those workers' probe cache is cut to 1 s, so their changes show within about 2.5 s. A native Mac worker, a plain server and the default worker when it is not a GPU worker stay at the 10 s cadence (their cache is held at 10 s), cloud workers are never probed, and with no `/api/events` client everything is the old 10 s. `health` is published each tick; metrics rows are stored at most once per 10 s.
- `event: hello` → `data: { boot: string, versions: { <topic>: int } }`, **first event on every connect** (before `health`). `boot` is a random id per app process: a `boot` the console has not seen means the app restarted, so **refetch every topic**. `versions` is each topic's current version; on a reconnect, refetch exactly the topics whose version is higher than the last one seen (versions live in memory and restart at 0 with a new `boot`).
- `event: change` → `data: { topic, v, boot, keys: string[], origin: string | null }` (#69 live screen updates). One event per topic per 250 ms window (changes inside the window are merged, so 50 inserts are one event). It carries **no data**: the console refetches the topic's own endpoint. `v` is the topic's new version (+1 per event; ignore an event whose `v` is not higher than the one you hold, or whose `boot` differs from `hello`'s: refetch instead). `keys` are the **setting names** that changed (`settings`, `textmodel`, `gpu_share`, `lm_proxy`, `wyoming`, `workers` when a setting did), names only, never values; a name that looks like a secret (password, token, key, hash, hint, secret, credential, api key) is dropped, and `auth` always has `[]`. `origin` is the `X-Client-Id` request header (1–64 of `A-Za-z0-9._-`) of the request that made the change, so the console that saved can skip its own refetch; `null` when the change had no console caller (a probe, a download, a CLI) or when two callers' changes were merged.
  - **Topics and the endpoint to refetch:** `settings` (`GET /api/settings`), `workers` (`/api/workers`, incl. `worker_fallback`), `models` (the models inside `/api/health` and `/api/workers`: installed / loaded / download status), `voices` (`/api/tts/models`), `wyoming` (`/api/wyoming`), `lm_proxy` (`/api/lm-proxy`), `gpu_share` (`/api/gpu-share`), `textmodel` (`/api/textmodel`), `vocabulary` (`/api/vocabulary`, incl. learned suggestions), `prompts` (`/api/prompts`), `providers` (`/api/providers`), `search_index` (`/api/index/*`, `/api/search/status`), `dictate` (`/api/dictate`), `dictations` (`/api/dictations`, P8.1: every dictation entry write), `auth` (the access password was set or cleared).
  - **Sources:** every committed write to the tables/keys of a topic (`workers`, `providers`, `vocabulary`, `vocab_candidates`, `wyoming_listeners`, `prompts`, `prompt_versions`, `embeddings`, and settings by prefix: `gpu_share_*`, `lm_proxy_*`, `text_model_*`, `builtin_*`, `lmstudio_*`, `unload_whisper`, `wyoming_*`, `worker_fallback`, `access_password`; any other key is `settings`) — from REST, `/v1` and MCP alike; plus runtime sources: a worker probe whose fingerprint (status, device, backend, model, idle mode, models list with installed/loaded, download status, resident model) changed (`workers`, and `models` when the models part moved; latency, last seen and byte counts never), the built-in text model's download/residency (`textmodel`), a voice download starting, finishing, failing or being removed (`voices`), a Wyoming listener (re)started, stopped or failing to bind (`wyoming`), a GPU-sharing eviction (`gpu_share`), the meaning index build starting/ending (`search_index`), a Wyoming listener's Recent entry or counter (`wyoming`) and the LM Studio proxy's Recent entry or counter (`lm_proxy`; both memory-only data, merged by the 250 ms window), a model's idle countdown being reset (its last-used time moved while no job is running on it: one `workers` + `models` event at the job's end, none at its start or per chunk), a dictation action or a new `dictate.json` (`dictate`). **Never emitted:** jobs, segments, edits, metrics, clean-ups, variants (jobs keep their own `job` / `segments` events), a write that stores the value already stored, a rolled-back write, and bookkeeping keys (`worker_ever_seen`, `worker_restarts`, `providers_seeded`, `gpu_share_footprints`, `host_applied_actions`, `wyoming_network_pending`).
  - **Password:** setting or clearing the access password sends `change` `auth`, then **closes every open `/api/events` stream**. The console reconnects (EventSource retry, 3 s); with a password now set and no credential it gets 401 and shows "Signed out". The stream also ends when the app stops, and a subscriber whose queue overflows is ended the same way (EventSource reconnects and resyncs through `hello`). The out-of-process `python -m whisper_app.reset_password` is noticed by the app on its next password-record reload (within 2 s of the next request); open consoles then get `auth` and are closed like any password change. Runtime changes (probes, downloads, listeners, index builds) always have `origin: null`, even when a request started the work.

## OpenAI- and Groq-compatible (`/v1` and `/openai/v1`)
Same routes under both prefixes: `/v1` (OpenAI layout) and `/openai/v1` (Groq layout).
- `POST …/audio/transcriptions` multipart `file` (streamed to disk, same limits as `/api/jobs`), `model` (optional; **any** name, e.g. `whisper-large-v3-turbo`, `whisper-large-v3`, `distil-whisper-large-v3-en`, `whisper-1`, maps to the local model; **`cohere-transcribe-2`** / `cohere` and **`large-v3-turbo-ar`** / `turbo-ar` run on that model only when named, never as a default and never for a dictation take (`X-Dictation-Id`): a worker without it answers `422 model_unsupported` (`param: "model"`), not downloaded `409 model_not_installed`; `turbo-ar` reads Arabic only (`language=en` -> `422 language_unsupported`, Auto means `ar`); Cohere detects Auto on Turbo and a language outside its 14 fails the job with a clear message), `language` (`ar`/`en`/`auto`; omitted = `auto`; any other code is transcribed with auto-detect, never a 400), `prompt`, `temperature` and `timestamp_granularities[]` (**CUDA worker, P4 S2:** with `word` and `response_format=verbose_json` the answer gains a top-level OpenAI-shaped `words: [{word, start, end}]`, chunk-relative seconds, from faster-whisper `word_timestamps=True`; Parakeet answers `words: []`; Hermes / HA never send it, so their calls are unchanged; the field is ignored by other servers), `response_format`:
  - `json` (default) → `{text}`
  - `text` → `text/plain`, the text only
  - `srt` | `vtt`
  - `verbose_json` → `{task:"transcribe", language, duration, text, segments:[{id, seek, start, end, text, tokens:[], temperature, avg_logprob, compression_ratio, no_speech_prob}]}` (unknown numbers are 0)
- `POST …/audio/translations` with `model: cohere*` or `turbo-ar` -> **`400`** `code: "task_unsupported"`, `param: "model"`, no job (neither translates; never swapped).
- `POST …/audio/translations` (P8; reworked by the owner, 29 Oct, final — Whisper's own translation was not accurate): speech in any language comes out as **English** text. Same multipart fields as transcriptions (`file`, `model`, `language`, `prompt`, `response_format`, `temperature`), same response formats. `language` is the *source* language; omitted/unknown **and `en`** mean auto-detect for a translation (a client whose default is English must still get an Arabic take translated). It is **not** Whisper's translate task first:
  1. Whisper **transcribes** the take in the spoken language — an ordinary transcription job (requested model or `final_model`, Turbo included; Arabic lead-in as usual).
  2. Detected **English** → that text is the answer; note `"already English"` (no text model, no Large-v3) — **unless** the text is positive evidence of Arabic (BUG-1, laptop 30 Oct: Turbo and Large-v3 both detected a short Arabic clip as `en` p=1.00 and wrote Latin transliteration): mostly Arabic script, or Arabizi with at least one **strong** mark — a strong word (*ana, bidi, yalla, habibi, inshallah, bukra, tastati, mish*; Sudanese/Gulf *shinu, zol, dayir, kwayis, lissa, hassa, gaed, jaa, shlonak, zain, abi/abgha, agdar, baachir, wesh, keef, halak, halla, alheen* …), a `2/3/5/7/9` letter inside a word of ≥ 4 letters (*ma3a, sa3idni*; never *b2b, w3c, p2p, mp3, w3schools*) or a lower-case `al-/el-/il-` prefix — with the total (weak words *wa, fi, la, ma, al, min, mesh, bait…* count half) beating the distinct English function words (never *a, an, in, i*). **Trade-off (round 3):** a capitalised word that does not start a sentence is a proper noun and counts for nothing, so an ambiguous name ("Call Ana", "Play Habibi", "Souq Waqif", "Ali Al-Amin") is taken as English — a cheap pass-through — at the cost of missing an Arabizi take that Whisper capitalised mid-sentence. A terse English command ("Open Spotify") stays a pass-through. A distrusted take goes to step 3; if the text model hands the Latin text back unchanged **and** the evidence was weak (≤ 1 strong word, no digit letter, no `al-` prefix) it is `"already English"` after all, otherwise the echo is refused; its Large-v3 backup runs with the source fixed to **`ar`** (auto-detect would say `en` again).
  3. Then **Translate with** (13 Dec; `translate_engine`, below) decides — and never falls back to the other engine (no silent swap). **`text`** (default): the saved **System → Text & documents text model** — or `translate_source`/`translate_model` when set — translates the transcript: the `/v1/text/translate` prompt (target `en`, vocabulary line) inside `gpu_share.for_text(task="translate")` — the #54 residency and GPU sharing exactly as clean-up. **A cloud source only when Translate with = Cloud and the cloud is allowed** (else D3: dictation never leaves the machine). Deadline: **30 s + 0.05 s per transcript character, at most 90 s**; on a timeout the call is cancelled and its scope closes (our LM Studio instance is unloaded). Note `"transcribed, then translated by <model>"`.
  4. Text engine and the text model off / not ready / cloud not allowed → **`409 no_text_model`**; an error, crash, the deadline, or an answer the guards refuse (empty or preamble only, the source echoed back, the dictionary echoed, more than half the words not Latin-script or more than half Arabic-script — names may stay in Arabic — or more than 4× + 80 characters longer) → **`502 text_model_failed`**, both `Couldn't translate — <reason>`; the take's row is removed and the client keeps its audio (a dictation entry keeps its first take as the transcript instead). **`whisper`** engine: no text-model call; **Whisper Large-v3** translates the same audio in a hidden child job (`parent_id` = the take, source `translate`, the take's own `created_at` so it runs next, language fixed to the detected ar/en — `ar` for a step-2 `en` take that didn't read as English). Its answer must pass the language guard too; when the filler/hallucination filters left nothing of it (a short take whose whole translation is "Thank you."), the filtered text is the answer, and an empty answer is `200` with empty text — never a `502`. Note `"translated by Whisper large-v3"`. `model` still names the *speech* model (a client sending `large-v3-turbo`/`whisper-1` works under both engines); `cohere*` is accepted under `text` and is `400 task_unsupported` under `whisper`. BUG-2 (laptop, 30 Oct): when LM Studio **refuses to load the model for memory**, the app releases Whisper on the worker (GPU sharing Smart/Always; never Off or worker `none`; never while it transcribes) and tries the load once more (docs/plans/GPU-SHARING-PLAN.md §3.1); a load that still fails names the reason: `"the text model couldn't load: <LM Studio's reason>"`.
  - **History:** one take = one row. The take's job ends as `task: "translate"`; its segments are the English that was pasted (the text-model answer is one segment over the take), `JobDetail.source_text` keeps the transcript as spoken, `model_note` says which path served it, and `model` is the model that produced the English text (Large-v3 for the backup). The child is removed once its result is copied. A failed translation removes the take's row and any child (a dictation entry — `keep` — keeps the first take as its transcript) — the client keeps its audio for Retry: any error below (the transcription failing, cancelled or timing out included), or the request going away at any step (transcribing, the text model, the backup). With audio retention 0 the take's audio is held until the flow ends, then removed; the hourly retention sweep skips a held take, and auto clean-up (`cleanup_auto`) never runs on one (its English replaces the segments; a cleaned copy made meanwhile is dropped with them). After an app restart mid-flow the hidden child is removed at boot before the queue starts (it never runs for nobody) and the hold is released; the take stays in History as its transcript.
  - **Timeouts:** the server waits up to `SYNC_TIMEOUT_SEC` (12 h, the same as transcriptions) for each step; the dictation clients give up after **180 s**, which the text-model budget (≤ 90 s) plus a short take's Large-v3 backup is sized to fit. This route does not poll for a client disconnect, so a flow whose client gave up at 180 s normally runs to its end on the server (kept as a translated row when it succeeds); it is dropped as "the request going away" only when the handler is actually cancelled.
  - **Answer:** `json` → `{text, served_by_note}`; `verbose_json` → `{task:"translate", …, served_by_note}`; `text`/`srt`/`vtt` carry only the text. No transcript or translation is logged (reasons, languages and lengths only).
  - **Errors** (OpenAI shape, `error.code`): `409 model_not_installed` — "Translating into English needs large-v3 (large-v3-turbo can't translate), and it isn't downloaded on <worker>; download Large-v3 in System → Models, or set Translate with to Text model in System → Text & documents" (engine `whisper` only; no text-model call; checked before the take is transcribed, so no worker call happens — except a call that carries a dictation entry, which transcribes first and keeps the take as its transcript) (never Turbo's translate task, which answers in the original language); `409 no_text_model` / `502 text_model_failed` — engine `text` (above); `409 model_not_switchable` — engine `whisper` and the worker is a plain OpenAI-compatible server that serves its own model (pick a local text model); `409 audio_gone` — the take's audio vanished; `502 not_english` — "Couldn't translate — Whisper's translation isn't English"; `504 timeout` — "translation still running"; `500` with the backup job's status as the code when it failed; plus the transcription's own errors (413, 415, 422, 503, 507).
- Synchronous: waits in the same queue. 503 `worker_offline` if the worker is down at submit time.
- Auth: any `Authorization: Bearer <x>` is accepted, unless a key is required (the "Require a key on /v1" switch, or `API_KEY` set in `.env`): then a `v1` API key (`wak_...`) or the access password is needed (401 otherwise). If the app-wide access password is set, the password (Basic or Bearer) is accepted too; `GET …/models` stays public. See "Authentication" and "API keys per client".
- Errors use the OpenAI shape `{"error": {"message", "type", "param", "code"}}` (413 `file_too_large`, 415, 422, 503, 507, 500).
  A worker answer of 400, 413 or 422 with a JSON `message` (e.g. Cohere Transcribe 2's 400 "needs the language") comes back
  as that same status with the worker's message and `error.code` `worker_rejected`; the job ends `failed` with
  `error_code` `worker_400` / `worker_413` / `worker_422`. Everything else is unchanged: other worker 4xx (404, 403, 415 …),
  non-JSON bodies, 5xx and failures stay 500; busy 503, timeouts 504.
- `GET …/models` → `{object:"list", data:[{id:"large-v3-turbo", object:"model", owned_by:"local"}]}`.

### Use with Hermes Agent and Groq clients

Configuration for clients that speak the Groq or OpenAI speech-to-text API.

```bash
# Hermes Agent (NousResearch) speech-to-text via its Groq path
GROQ_BASE_URL=http://localhost:9000/openai/v1
GROQ_API_KEY=local            # any non-empty value
# or its OpenAI path
STT_OPENAI_BASE_URL=http://localhost:9000/v1
```
```python
from openai import OpenAI
client = OpenAI(base_url="http://localhost:9000/openai/v1", api_key="local")   # or /v1
text = client.audio.transcriptions.create(model="whisper-large-v3-turbo",
                                          file=open("meeting.m4a", "rb"), response_format="text")
```

## MCP (`/mcp` Streamable HTTP, and stdio via `docker exec`)
Tools: `transcribe(path, language="auto", prompt="")`, `get_transcript(job_id, format="timestamps")`, `list_jobs(limit=20, query="")`, `generate_documents(job_id, provider?)`, `health()`, `get_document_instructions(kind)`, `save_document(job_id, kind, html, title?)`. `path` must resolve inside an allowed read-only mount (`~/Downloads`, `~/Desktop`, `~/Documents`, expanded to `/Users/you/...`); `~` is expanded to the host home; symlinks are resolved and must stay inside. `transcribe` waits up to the recording's duration; if it isn't done by then it returns the job id and status (call `get_transcript` later). P8.1: `list_jobs` never returns `source: "dictation"` jobs (see "P8.1 — Dictation history").

The stdio server (`python -m whisper_app.mcp_stdio`) exposes the same tools and forwards every call to `/mcp`, so the app stays the only queue owner. Logs go to stderr.

### Connection snippets

Ready-made MCP client configurations.

- **Claude Desktop** (`claude_desktop_config.json`), nothing installed on the Mac:
  ```json
  {"mcpServers": {"whisper-asr": {"command": "/usr/local/bin/docker",
    "args": ["exec", "-i", "whisper-asr-app-1", "python", "-m", "whisper_app.mcp_stdio"]}}}
  ```
- **Claude Code:** `claude mcp add --transport http whisper-asr http://localhost:9000/mcp`
- **LM Studio** (`mcp.json`): `{"mcpServers": {"whisper-asr": {"url": "http://localhost:9000/mcp"}}}`

## Worker (native, `127.0.0.1:9001`, header `X-Worker-Token` on every route)
Backend-neutral: the planned `cuda`/`cpu` Docker workers implement the same contract (auth: see "Worker auth" below).
- `GET /health` → `{online:true, backend:"mlx", model_loaded, busy, device, runtime, model, model_id, model_path, model_present, dtype, active_mem_bytes, peak_mem_bytes, total_mem_bytes, idle_unload_min, last_used_at, uptime_sec}`. `model_present` = the model dir has `config.json` and weights.
- `POST /transcribe` body = raw little-endian float32 mono 16 kHz PCM (one chunk, ≤ ~16 min from the app; the worker accepts up to 6 h); header `X-Options: {"language": "ar"|"en"|<whisper code>|null, "prompt": str, "model"?: id, "task"?: "transcribe"|"translate", "words"?: true}` (JSON; the app already applied the Arabic lead-in; `task` is sent only for a translation, default `transcribe`; **P4 S2:** `words: true` (sent by the app on every console job chunk, never for Live / dictation / utterance / detect) runs mlx-whisper with `word_timestamps=True` and adds a top-level `words: [{word, start, end}]` (mlx-whisper's `seg["words"]` flattened, `probability` dropped, chunk-relative seconds; Whisper models only, ignored for `translate` and Parakeet)) → `{language, task, segments:[{start,end,text}], processing_sec, audio_sec[, words]}` (chunk-relative times; `task` is `translate` for a translation job). One request at a time (409 if busy). 503 `model_not_found: <path>` if the model is missing; 400 on bad body/options (including an unknown `task`); 401 bad token.
- `POST /unload` → frees the model now (409 if busy).
- `POST /detect`, `POST /download`, `POST /download/cancel`: see "Language detection" and "Model detection and download".
- `POST /shutdown` → 202, then the process exits at once (watchdog restart; `worker/supervisor.sh` starts a new one). `/health` also returns `pid` and `started_at`.

## Watchdog (native workers)

How native workers are supervised and restarted.

- `make up` runs the worker under `worker/supervisor.sh` (`sh` + `curl` only; no launchd). It restarts the worker whenever it exits, and kills it after 3 failed
  `/health` checks in a row (10 s apart, only once it has answered once).
- The app restarts a native worker when a call runs past its timeout (**1.5× chunk audio + 2 min**; `/detect` 120 s), or when `/health` fails 3 times in a row during a job.
  It sends `POST /shutdown`, requeues the job (it resumes from its last finished chunk; `next_ready` may move it to another ready worker) and logs the reason.
- Each new worker process (a `pid`/`started_at` change) is recorded; `Health.worker.restarts_today` / `last_restart_at` / `restart_note` cover the default worker.

## Filler filter

Removal of Whisper hallucinations such as subtitle credits.

- A blocklist of Whisper credit/subtitle hallucinations, kept in one file (`app/src/whisper_app/fillers.py`), e.g. "ترجمة نانسي قنقر", "اشتركوا في القناة", "Subtitles by …",
  "Amara.org", "Thanks for watching".
- A segment is dropped only if it matches **and** is ≤ 6 words **and** ends within the last 3 s of its chunk, or lies over a low-RMS stretch.
  Low RMS means the median 1-s RMS is below max(0.01, 0.35 × the channel median).
- Counted in `Job.filtered_count`; switched by `Settings.filler_filter` (default on).
- Also dropped wherever they sit: blocklisted segments of 6 words or fewer that span **≥ 20 s** (decision 20, `LONG_SPAN_SEC`).
- English exact fillers (normalised, case- and punctuation-insensitive):
  - **Generic call phrases**: "Thank you.", "Thank you guys", "Thanks", "Bye.", "you", "." and the like. Dropped only when they span ≥ 20 s or sit at a chunk end,
    never just for being quiet.
  - **Credit-like outros**: "Thanks for watching", "Please subscribe" and the like. The full rule applies.
  - "Okay.", "Yes." and "No." are never on the list.

### Call recordings

Extra filtering rules for two-channel call recordings.

- **Call rule** (`Settings.filler_call_rule`, default on, `CALL_SPAN_SEC = 20`): on `channels=2` jobs, any segment of ≤ 6 words spanning ≥ 20 s is dropped,
  blocklist or not, per channel.
- **Mic gate:** on the You (L) channel only its voiced islands are sent to the worker. Quiet runs of ≥ 3 s below an adaptive noise floor are skipped:
  max(0.001, 5 × the channel's 10th-percentile 1-s RMS), capped at 0.006. Islands are padded by 0.5 s.
- **Non-destructive:** removed segments stay in the DB with `filtered: true` and `filter_reason`. `Job.filtered_count` counts them; `segment_count` counts kept ones.
- `POST /api/jobs/{id}/refilter` → `{job_id, before:{kept, filtered}, after:{kept, filtered, by_reason}, removed:[{idx, start, end, speaker, text, filter_reason}],
  restored:[…], rms_used}`. It re-applies the current rules and settings to the stored segments: no re-transcription, and text and times never change.
  It uses the stored audio for RMS when that is still available. 404 unknown job; 409 if not done.
- **Legacy (superseded by MI, 2026-10-31 — see "Idle unload per kind" under Model-managing workers):** `POST /config {idle_unload_min}` → sets the idle-unload window (0..1440; 0 = unload after every job); returns `/health`. The app pushes the DB setting on start, on change and whenever the worker reports a different value. The key stays accepted as an alias of `whisper_idle_unload_min` (no `"never"`).

## Document-generation providers

Keys are added at runtime from the UI. There's no restart, and `.env` is optional (a key in `.env` seeds the provider on first boot).
Keys are stored in the DB inside the `whisper-data` volume and are **never returned in full**: only `key_hint` (last 4 chars).

```ts
type ProviderKind = "anthropic" | "openai" | "opencode_zen" | "opencode_go" | "openai_compatible";
interface Provider {
  id: string; kind: ProviderKind; label: string;   // "Claude", "OpenAI", "OpenCode Zen", "OpenCode Go", custom name
  base_url: string | null;   // null for anthropic/openai; opencode_zen default "https://opencode.ai/zen/v1"; opencode_go default "https://opencode.ai/zen/go/v1"; custom required
  model: string;             // anthropic default "claude-opus-5-5"; openai/opencode: owner picks (GET models helps)
  has_key: boolean; key_hint: string | null;  // "••••a1b2"
  is_default: boolean; enabled: boolean;
  last_test: { ok: boolean; at: string; error: string | null } | null;
}
```

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/providers` | | `Provider[]` |
| POST | `/api/providers` | `{kind, label?, base_url?, model, api_key, is_default?}` | `Provider` |
| PATCH | `/api/providers/{id}` | any field; `api_key` replaces the key; `api_key: ""` clears it | `Provider` |
| DELETE | `/api/providers/{id}` | | 204 |
| POST | `/api/providers/{id}/test` | | `Provider` (does a tiny 1-token request and records `last_test`) |
| POST | `/api/providers/check` | `{kind, api_key, provider_id?, base_url?}` (A65, below) | `{ok, code?, message?}` (a typed key checked **without saving it**, free) |
| GET | `/api/providers/{id}/models` | `refresh=1` bypasses the 10-min cache; `id` may be `new:<kind>` for an unsaved row | `{ models: {id, display_name, context_tokens: number\\|null, recommended: boolean}[], fetched_at, source: "live"\\|"cache"\\|"builtin" }` |

**`POST /api/providers/check`** (A65, clean-up batch): checks a typed key **without saving it**, for the "checked as you type" status line.
Body `{kind, api_key, provider_id?, base_url?}` (`kind` one of `anthropic | openai | opencode_zen | opencode_go | openai_compatible`; `api_key` 1-512
characters; unknown fields refused). A custom endpoint (`openai_compatible`) is named either by `provider_id` (a saved custom provider: **its own saved
base URL** is used) or, for one not saved yet, by a typed `base_url`, which must be http(s), carry no credentials and not be link-local or a metadata
address (169.254.0.0/16, fe80::/10, fd00::/8, `metadata.google.internal`; literal or what the name resolves to); loopback and private LAN addresses stay
allowed (LM Studio-like local servers). Not both; neither field is allowed for the other kinds. It calls only the provider's free model list with that key,
**never a completion** (never a paid call), with a 10 s timeout and **no redirect followed**; nothing is stored or cached. The answer is coarse: `200 {ok: true}`;
`200 {ok: false, code: "key_rejected" | "unreachable", message}` (a redirect, a non-JSON body, a 5xx and a parse error are all `unreachable` with one sentence);
`200 {ok: null, code: "not_checkable", message}` for OpenCode Zen/Go (their model list is public, so a bad key cannot be told apart without a paid request: no outbound
call). `422` bad kind / address / provider / key over 512 characters (the body never echoes the key); `403` cross-origin; `429` after 10 checks a minute per
client, charged only after the input is valid (the client is the gate's verdict from `client_ip.py`: the peer address, or `X-Real-IP` when the peer is the HTTPS proxy, Q12). The key is
never logged, stored, echoed or put in a message. A typed URL's name is resolved and checked once, off the event loop, before the request (counted by a 60-a-minute lookup limit first); **DNS rebinding between that check and the request is accepted**: the call is one blind `GET /models` with a 10 s timeout, never follows redirects, treats any status of 300 or more as unreachable and answers only ok / rejected / unreachable, so a rebinding name can at most make the app send one GET (with the typed key) to an address it should not, and learns nothing back. The NAT64 range and 100.100.100.200 are blocked too. The cloud-worker key (Groq/OpenAI) reuses `POST /api/workers/test` (free, already existed); the LM Studio token
has its own route (`POST /api/textmodel/lmstudio-token/check`, "Text model" below).

Model list rules (owner, 2026-10-21):
- **With a key:** exactly the models that key can use. This is the live list from the provider, called with that key (anthropic, openai, opencode_zen, opencode_go,
  openai_compatible; OpenCode is called with the Bearer key). `source: "live"` (or `"cache"` within 10 min). Saving or replacing a key invalidates the cache.
  A 401/403 → **409 `{"error": "key rejected — check the key"}`**, never a builtin or public list.
- **Without a key:** anthropic → the built-in list, `source: "builtin"` (opus-5-5 recommended, fable-5-1, sonnet-5-5, haiku-4-5, opus-5, fable-5, opus-4-8, sonnet-5).
  opencode_zen/go → the public list. openai/openai_compatible → **409 `{"error": "add a key to load models"}`**.
- Anthropic with a key but a non-auth failure (network, 5xx) → the built-in list, `source: "builtin"`.

`POST /api/jobs/{id}/documents` takes an optional body `{provider_id?: string}`; the default provider is used when it's omitted. It returns 409 when
no enabled provider has a key (or the chosen one has no key/model). `GET …/models` returns 409 when a key is required but missing, 502 if the provider call fails.
`POST /api/providers` needs only `kind`: `model` defaults to `claude-opus-5-5` for anthropic and may be empty for the others until picked; `api_key` is optional. `Job.documents` gains `provider_label` and `model`. MCP `generate_documents(job_id, provider?)` takes a provider
label or id.

**Document language** (`lang: "en" | "ar"`, default `"en"`; anything else 422). `"ar"` writes only Document A (kind `srs`,
any `doc_type`) in Modern Standard Arabic (names and technical terms as spoken); no translation document. The HTML is
`<html lang="ar" dir="rtl">` (so is the PDF) and file names end `_AR.html` / `_AR.pdf`. It sits beside the English files:
a run replaces only the files of its own language and kind. Every entry in `Job.documents.files` carries `lang`. The
system prompt is the same one with its output-language instruction changed (also when the owner edited it). MCP
`generate_documents` / `save_document` write English. "Extract action items" reads the English notes, else the Arabic ones.

Implementation: `anthropic` → official `anthropic` SDK (as specified earlier: claude-opus-5-5, streaming, adaptive thinking,
`fallbacks:"default"`, cached system prompt). `openai` / `opencode_zen` / `opencode_go` / `openai_compatible` → official `openai` Python SDK, Chat Completions,
`base_url` set for opencode_zen/opencode_go/custom (both OpenCode kinds read `OPENCODE_API_KEY` from .env as seed; separate keys allowed), streaming. All providers share the same frozen instructions and templates and the same HTML sanitising.

## Document prompts

System prompt per document = **task instructions** (editable, stored in the DB, last 5 versions kept) + **locked suffix**
(output format incl. the type line, the parting protocol for translations, and the template; always appended, read-only).
Every provider and MCP `get_document_instructions` use the current text. Kind keys stay `srs` (UI label "Requirements / Meeting notes")
and `translation`.

```ts
interface DocPrompt { kind: "srs" | "translation"; text: string; is_default: boolean; updated_at: string | null; locked_suffix: string; }
interface DocPromptVersion { n: number; text: string; created_at: string; is_current: boolean; }   // newest first, max 5
```

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/prompts` | | `DocPrompt[]` |
| PUT | `/api/prompts/{kind}` | `{text}` (non-empty, ≤ 50 000 chars; 422 otherwise) | `DocPrompt` (also stored as a new version) |
| POST | `/api/prompts/{kind}/reset` | | `DocPrompt` (default text; versions kept) |
| GET | `/api/prompts/{kind}/versions` | | `DocPromptVersion[]` |
| POST | `/api/prompts/{kind}/versions/{n}/restore` | | `DocPrompt` (404 if n is not kept) |

Behaviour of the default prompts:
- Any source language; **documents are English** unless the request says `lang: "ar"` (see "Document language"). The user message carries `Language detected: <name> (<code>)` and
  `Transcribed by: <worker label>` (e.g. "Whisper large-v3-turbo · Apple M5 Max (MLX)", stored per job at transcription time).
- **Document A** classifies first and writes `<!-- type: srs|notes|mixed -->` after the title comment: `srs` → SRS (sections 1–9),
  `notes` → Meeting Notes, `mixed` → Meeting Notes + Software requirements. Files: `<System-Name>-System-Requirements.{html,pdf}` or
  `Meeting-Notes-<YYYY-MM-DD>-<short-subject>.{html,pdf}`; runhead/@page header "System Requirements — v0.1 DRAFT" / "Meeting Notes — v0.1 DRAFT".
  Missing or invalid type means `srs`.
- **Document B** is "Meeting Transcript — English Translation" (translated) or "Meeting Transcript — English" (English source,
  cleaned record, callout "Original language: English, no translation needed").
- **Long translations:** if audio > ~65 min, Document B is written in parts of ~60 min, each cut at the largest gap between segments within ±5 min
  of the hour mark (a tail < 15 min is merged). The parts are sequential calls with the same system prompt; the user message says
  "part k of n, covering MM:SS–MM:SS; continue section numbering from N; …" plus the previous part's last section. They are
  joined and rendered once. Document A is always one call with the whole transcript.

## MCP documents written by the client

This lets Claude Desktop or Claude Code write the SRS and translation on the owner's own subscription, with no API key in the app.
- `get_document_instructions(kind: "srs" | "translation")` → `{ instructions: str, template_html: str, rules: str, type_step?: str, parts?: {threshold_min, part_min, rule} }`. `instructions` is the current (possibly edited) task text plus the locked suffix, exactly what the in-app providers use; `rules` is the skill's writing rules. `type_step` (srs) explains the classification comment; `parts` (translation) explains writing long recordings in parts and saving the joined HTML once.
- `save_document(job_id, kind: "srs" | "translation", html: str, title?: str)` → `{ files: [{format:"html"|"pdf", name, host_path}] }`. Sanitise the input (strip scripts, event handlers and external loads), insert it into the template when the client sent only a body, render the PDF with chromium, and write both to `/data/docs/<job>/` and `OUTPUT_DIR` (`~/Downloads/whisper-asr/`). Attach the files to `Job.documents` with `provider_label: "MCP client"`. For `srs` the `<!-- type: -->` comment is parsed the same way (sets `doc_type` and the file names); saving again replaces that kind's files.
- `transcribe` and `get_transcript` descriptions should mention that the client can follow up with `get_document_instructions` → write → `save_document`.

## Workers

Workers are the machines that transcribe; the app keeps a list and routes each job to one of them.

```ts
type WorkerKind = "native" | "openai_compatible" | "cloud";   // P6: cloud = Groq / OpenAI STT
interface WorkerInfo {
  id: string; name: string; kind: WorkerKind;
  url: string;                       // native: http://127.0.0.1:9001 ; openai_compatible: base URL incl. /v1
  has_token: boolean; token_hint: string | null;   // native X-Worker-Token or OpenAI Bearer key; never returned in full
  model: string | null;              // openai_compatible: model name sent in the request (picker from GET {url}/models)
  is_default: boolean; enabled: boolean; builtin: boolean;   // builtin = "This Mac" seeded from .env (cannot be removed)
  status: "ready" | "busy" | "offline" | "model_missing" | "auth_failed" | "no_key" | "rate_limited";   // last two: cloud only
  provider: "groq" | "openai" | null;   // P6: cloud rows (also a hand-added openai_compatible row at a cloud host); else null
  cloud?: { privacy_note: string; usd_per_hour: number | null; timestamps: "segment" | "approx"; deprecated?: true;
            last_test_at: number | null; rate_limited_until: number | null };   // P6: cloud rows only
  device: string | null; model_line: string | null;  // e.g. "Apple M5 Max · large-v3-turbo · MLX fp16"
  latency_ms: number | null; last_seen_at: string | null;
  error: string | null;              // last probe/job error, e.g. "unreachable at http://…: ConnectTimeout"
}
interface Routing { fallback: "wait" | "next_ready" }   // default next_ready
```

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/workers` | | `{ workers: WorkerInfo[], routing: Routing }`. Status is probed live, cached for 5 s. |
| POST | `/api/workers` | `{name, kind, url, token?, model?, is_default?}` | `WorkerInfo` |
| PATCH | `/api/workers/{id}` | any field; `token: ""` clears it | `WorkerInfo` |
| DELETE | `/api/workers/{id}` | | 204 (409 for builtin or default) |
| POST | `/api/workers/{id}/test` or `/api/workers/test` (unsaved form body) | | `{ok, latency_ms, models?: string[], device?, error?}` |
| GET | `/api/workers/{id}/models` | | `{models: string[]}` (openai_compatible: `GET {url}/models`) |
| PUT | `/api/workers/routing` | `Routing` | `Routing` |
| POST | `/api/workers/{id}/download` | `{model_id?}` (default: the worker's suggested model) | 202 `{download}`; 403 not in the allowlist, 409 already running / the worker does not manage models |
| POST | `/api/workers/{id}/download/cancel` | | `{download}` with `status: "cancelled"` (partial files removed); 409 if nothing is running |
| POST | `/api/workers/{id}/models/{model_id}/unload` | — | the worker's own `{ok, unloaded, was_loaded, freed_mb, models}`; 200 also when it was not resident, 404 unknown id, 409 busy (or the worker has no per-model unload, e.g. native) |
| DELETE | `/api/workers/{id}/models/{model_id}` | — | the worker's own `{ok, removed, freed_mb, freed_bytes, models}`; 409 `busy` / `model_loaded` / `downloading` (or the worker has no such route: native, or a plain OpenAI-compatible server), 404 `model_not_found`, 500 the volume refused the unlink |

**Cloud workers (P6-2, docs/plans/CLOUD-PLAN.md).** `POST/PATCH /api/workers` and `POST /api/workers/test` with `kind: "cloud"` take
`provider` (`groq` | `openai`; 422 otherwise), `model` (required; in the catalogue, or free text, and then the answer carries
`warning`), `token` (required on create) and optionally `key_from_provider: "<Documents provider id>"`, which copies the saved
OpenAI key server-side (only for `provider: "openai"` and a saved provider of kind `openai`, else 422; the key never reaches the
browser). `url` is ignored: it is derived from the provider. A cloud row can't be changed to or from another kind. Only
`token_hint` is ever returned. A cloud worker is never the default (`is_default: true` → 409 `{error: "cloud_not_default"}`),
never a `next_ready` fallback target, and does not count in `ready_count` (`/v1` health). Its status is computed without a
network call: `no_key` (key cleared), `auth_failed`, `rate_limited` (busy for routing, `cloud.rate_limited_until`), `offline`,
else `ready`. `POST /api/workers/{id}/test` is `GET {provider}/models` with the key (free) and updates `cloud.last_test_at`.
`GET /api/workers/cloud/catalogue` (static, no network) → `{providers: [{id, label, base_url, region, max_upload_mb, format,
privacy_note, models: [{id, segments, translate, prompt, max_sec, usd_per_hour, min_billed_sec, deprecated?}]}]}`.
`GET …/models`, `POST …/download` and `…/download/cancel`, `GET/PUT …/idle`, `POST …/models/{id}/unload` and
`DELETE …/models/{id}` on a cloud worker → 409 `{error: "not_applicable", detail}`. Deleting the row itself is allowed.

Notes (as built): the builtin "This Mac" mirrors `WORKER_URL`/`WORKER_TOKEN` from `.env` on every boot, so its kind, url and token can't be
edited (422); the default worker can't be disabled or removed (409). PATCH/POST validate `kind`, `url` (http/https) and `name` (1–80).
Each worker runs **one job at a time and workers run in parallel**. A job waits for its worker while that worker is `busy`; it falls back only when
the worker is offline, model_missing or auth_failed (`next_ready`). With `wait` it stays queued.

- **Model-managing workers (P7 dual-model):** a native worker, or an `openai_compatible` worker whose `/health` or `/api/system`
  reports a `models` list (our CUDA worker), receives the model per request. `WorkerInfo` gains `models_capable: boolean` and
  `models: {id, name, present, loaded, size_bytes, default, downloadable}[] | null` (false/null for plain OpenAI-compatible
  servers, which keep their configured model). Live takes the model per request too (`live_model` or the session's
  `model`), as on the Mac; a model-managing GPU worker keeps one model resident, so a switch evicts the other
  (a few seconds once, then the next batch job reloads its own). See "Model-managing workers" below for the request
  field, `/download`, `/config` and the 404/507 semantics.

- `POST /api/jobs` (multipart field `worker_id`) and MCP `transcribe(worker_id?)` accept an optional `worker_id` (422 if unknown or disabled). If omitted, the default worker is used.
  `Job` gains `worker_id`, `worker_label` (the worker actually used) and `worker_requested` (what was asked for, or null). The MCP result includes `worker`.
- `openai_compatible` workers receive each chunk as a 16 kHz mono WAV through `POST {url}/audio/transcriptions` (`model`, `language` unless auto,
  `prompt`, `response_format=verbose_json`; fall back to `json` when segments are unsupported, then segments = whole chunk). Timestamps are offset per chunk as now.
  A **translation** chunk (P8, `task: "translate"`) goes to `POST {url}/audio/translations` instead, with the same fields plus `task=translate`
  (our CUDA worker serves both routes with that form field; a server with neither route fails the job with its own 404 message).
  Its health is filled from `GET {url-origin}/api/system` when that route exists (our CUDA worker): `vram_used_mb`/`vram_total_mb`
  → `active_mem_bytes`/`total_mem_bytes`, plus `mem_kind:"vram"`, `gpu_name`, `uptime_s` → `uptime_sec`, `loaded` → `model_loaded`,
  `loaded_models[0]` → `loaded_model` (which model is resident; a model-managing worker's `model_loaded` follows that list), `queue`.
  A 404, a timeout or a non-JSON answer is ignored (plain OpenAI-compatible servers have no such route).
- Fallback: when the chosen worker is offline and routing is `next_ready`, use the next ready worker in list order, and record the worker actually used.
- Health gains `workers_ready: number`. The top pill uses the default worker's status. `Health.worker` also carries `suggested` and `download` (below).
- The documents' machine label is the worker's: "Whisper large-v3-turbo · Apple M5 Max (MLX)", or "<model> · <device or name> (OpenAI-compatible)".

## Model detection and download

How the app detects installed models on a worker and downloads missing ones.

- The native worker `/health` already has `model_present`, `model_id`, `model_path`. It adds `suggested: {model_id, size_bytes, reason}`
  (Mac: `mlx-community/whisper-large-v3-turbo`, "Apple M5 Max, 36 GB unified") and `download: {status: "idle"|"running"|"done"|"failed", bytes, total, error}`.
- Native worker `POST /download {model_id}` downloads into `~/.lmstudio/models/<model_id>`, with `huggingface_hub` from the existing `~/whisper-env`, so nothing is installed.
  It's restricted to an allowlist (`WORKER_DOWNLOAD_ALLOWLIST`, default `mlx-community/whisper-large-v3-turbo`; 403 otherwise). If the model is already present it answers
  `done` without downloading. The download runs in a child process: `download.bytes` = bytes on disk, `total` = Hub file sizes.
- Native worker `POST /download/cancel` stops the child, removes the partial folder and sets `download.status: "cancelled"`.
- App: `POST /api/workers/{id}/download` and `…/download/cancel` proxy them. While a download runs, SSE `health` is published every second (otherwise every 10 s).
- `download.status`: `"idle" | "running" | "done" | "failed" | "cancelled"`.

## Model-managing workers

A worker **manages models** when the app chooses the model per request instead of the worker's configured one:

- **native** (`worker/worker.py`, MLX): the repo id in X-Options `model` — `mlx-community/whisper-large-v3-turbo` /
  `mlx-community/whisper-large-v3-mlx` (unchanged since P3.7; both fit in unified RAM).
- **`openai_compatible` with a `models` list** on `GET /health` or `GET {origin}/api/system` **plus** our marker
  (`models_root` or `max_loaded` — both are in our `/health`/`/api/system`; our CUDA worker, `worker/cuda/`):
  the short id in the OpenAI `model` field — `large-v3-turbo` / `large-v3`.
- a plain OpenAI-compatible server has neither: `models_capable: false`, `models: null`, and keeps its configured `model`.
  A foreign server that happens to list models in `/health` without the marker is treated as plain (no per-job id, no `/download`).

Capability is discovered by the 5-s probe (native: `/health`; openai_compatible: `GET {url}/models`, `{origin}/health`,
`{origin}/api/system`) and never stored in the DB; editing a worker's kind or url drops it. `GET /api/workers` (`WorkerInfo`)
exposes:

```ts
models_capable: boolean;
models: { id: string; name: string; present: boolean; loaded: boolean;
          size_bytes: number | null; default: boolean; downloadable: boolean;
          // #48: forwarded verbatim from the worker, and only when it sends them (an older worker has neither)
          disk_mb?: number | null; can_remove?: boolean;
          remove_blocked_reason?: "in_use" | "transcribing" | "downloading" | null;
          remove_reason?: string | null }[] | null;
```

`GET /api/health` → `worker.models[]` (`{key, model_id, name, size_bytes, installed, loaded, download, live_delay_sec}`) matches
the worker's list by repo id for native, by short id for a model-managing server; `live_delay_sec` stays per model key and is
`null` until a live window ran with that model since app start. The same four #48 keys ride through per row, under their own
names, when the worker reported them (`disk_mb`, `can_remove`, `remove_blocked_reason`, `remove_reason`).

- **Request `model`:** `POST /api/jobs` field `model`, `POST /api/jobs/{id}/variants {model}`, `POST /api/live/sessions {model}`,
  `/v1` `model`, MCP `transcribe(model:)` all take the app key (`turbo` / `large-v3`, or the model name / repo id). The app maps it
  to the worker's id above. `Job.model`, `Variant.model`, the live `model` and the UI pill record the key (`turbo`/`large-v3`) on
  both platforms; a plain server still records its configured model.
- **Live model semantics (owner decision 2026-10-23):** Live uses the requested model on every worker that takes a model per
  request — the session's `model` if given, else the `live_model` setting, default `turbo` — mapped through `worker_id_for`
  (`large-v3-turbo` / `large-v3` on a model-managing CUDA worker, the MLX repo id on native). The session echoes the key
  (`turbo` / `large-v3`). A model-managing GPU worker holds one model at a time (`WHISPER_MAX_LOADED=1`): switching Live to
  `large-v3` evicts `large-v3-turbo` (a few seconds on the first window) and the next batch job reloads Turbo. A model the
  worker does not have installed is refused before the session opens: `409 {"reason": "model_missing"}` with the model named
  ("large-v3 isn't downloaded on &lt;worker&gt;"), the same answer as a final job.
  `live_delay_sec` in `worker.models[]` stays per key and per platform: it is the current Live step plus the smoothed
  measured window round trip for that model since app start (`null` until a Live window ran with it) — never an estimate.
  Live is still refused while a batch chunk runs on that worker (`409 reason: "busy"`).
- **Live on Cohere (owner, 11 Dec):** `live_model` or a session `model` of `cohere` (worker id `cohere-transcribe-2`, CUDA
  worker only). Turbo still runs the language check (Auto) and every window under 4 s (`COHERE_MIN_SEC`), and everything
  before the language is a fixed or provisional (sure) `ar`/`en` (including "no ar/en evidence" and short stereo L voiced islands).
  Cohere gets the spans of 4 s or more once the language is `ar`/`en`, with that language set explicitly and no prompt
  (it takes none). The session opens only when the worker lists Cohere and has it downloaded, and Turbo is downloaded
  too; otherwise `409 {"reason": "model_missing"}` naming the model to download. Auto is allowed (unlike Parakeet).
  The dictation preview never runs on Cohere (it refuses the name).
- **Worker routes (origin, not `/v1`):**
  - `GET /health` and `GET /api/system` carry `models` (rows above), `loaded_models`, `max_loaded`, `idle_unload_min`, `models_root`,
    `download: {status, model_id, bytes, total, error}` and, on `/api/system`, the GPU block (`gpu`, `vram_used_mb`, `vram_total_mb`,
    `vram_free_mb`, `util_pct`, `temp_c`, `uptime_s`, `queue`). The app maps these onto `Health.worker` (`mem_kind: "vram"`, `gpu_name`).
    **`?fresh=1`** (additive, 2026-10-30) makes both routes sample the card now instead of serving the worker's ≤3 s
    `nvidia-smi` cache, and both publish `vram_sampled_at` (epoch seconds; `null` when the figure is unknown). A caller
    that **decides** on VRAM — "does this model fit", "what does freeing that give back" — must use `?fresh=1`: a stale
    `vram_free_mb` made the console believe the 8 GB card had room, skip freeing the worker's speech child, and LM Studio
    then failed the load with `Failed to load model`. Display polls stay cached. The app's own GPU-sharing reads
    (`gpu_share.snapshot`, the proxy's handover) all ask `fresh=True`; `/api/health` (the console's Health pill) does not.
    `/health` also carries `tts: {supported, installed, loaded, state, vram_mb, pid, orphans}` (additive 2026-10-30):
    `pid` is the supervised `llama-server` child, `orphans` any `llama-server` on the card this worker is **not**
    tracking, and `loaded` is true for either — the live failure was `loaded: false` while a 3,070 MiB child was resident.
    **BUG-11 (additive, 8 Nov):** `/health` also carries `vram_foreign_mb` (used memory minus the compute apps this
    container can see: the desktop, other containers; `null` when unknown) and `vram_reserved_mb` (total - used - free:
    driver/firmware reserve; `null` when unknown), and `text_model` gains `pid` (the supervised text `llama-server`)
    and `orphans` (pids of any text `llama-server` on the text port that the worker is not tracking; `text_model.loaded`
    stays truthy while one holds the card). Orphans are SIGKILLed before a text load, after every unload/eviction and on
    shutdown. `POST /text/unload` answers **500** `{error, loaded: true, still_held: true}` when the child survived its
    stop (it stays tracked and is retried); the idle timer, evictions and a model switch treat that as "the card is still
    held" (a switch answers 507). App side: when a worker answers 507, `prepare_speech(short_by=(need_mb, free_mb))`
    plans from the worker's own figures with no swap credit and frees at least one idle eligible LM Studio instance
    (never a protected one), capped at 8 s; the job chunk, the Wyoming command and Live's first 507 each retry once.
    #48 adds four keys to each row — `disk_mb`, `can_remove`, `remove_blocked_reason`, `remove_reason` — and the app
    forwards them unchanged in both payloads (`/api/workers` → `models[]` and `/api/health` → `worker.models[]`); a
    worker that does not send them leaves the rows exactly as before. See the section below.
  - `GET /api/stats` (**dashboard feed**, `worker/cuda/server.py`; additive keys new on 2026-10-27) →
    `{jobs_today, audio_s_today, failed_today, median_speed, peak_speed, jobs_total, series}` unchanged, plus
    `active`, `gpu`, `gpu_sampled_at`, `loaded_models`, `queue`, `uptime_s`.
    `active` is `null` when the worker is idle, else
    `{job_id, source: "api"|"job", model, task: "transcribe"|"translate", phase: "loading"|"transcribing",
    started_at, audio_s, done_s, speed, sampled_at}`: `phase: "loading"` while the weights load (`audio_s` and
    `speed` are `null`), then `done_s` is the audio end of the last produced segment (monotonic) and `speed` is
    `done_s / elapsed_s` (2 dp, `null` until both are non-zero), `sampled_at` being the epoch seconds of that last
    sample. `elapsed_s` starts before the weights are acquired, so the live rate includes the model load and
    converges on the finished job's `speed`. `gpu` is the **last cached** GPU block and `gpu_sampled_at` the
    epoch seconds it was sampled at (`gpu` and `gpu_sampled_at` are `null` together, until another route has
    sampled the card — the app/page falls back to its own `/api/system` copy); `queue` is the waiting counter;
    `series` is the **last 30** finished jobs (was 24), oldest first. The route is polled at 2 Hz by the
    worker's own page, so it is an in-memory read plus that cached block: it never calls `nvidia-smi`
    (`_sys()`/`_gpu()` are not called) and **never refreshes the cache** — `/api/system`, `/health` and the
    text routes (`/text/generate`, `/text/download`) do, and the app polls `/health`, so the sample is normally
    only a few seconds old and `gpu_sampled_at` reports its real age. Its own successful polls are filtered out
    of the `uvicorn.access` log — errors still log. No app route consumes these keys yet; the app's own
    `/api/stats` (`interface Stats` above) is a different payload.
  - `POST /download {model_id?}` (default: the worker's default model) → 202 `{download}`; 400 unknown id; 403 not in
    `WHISPER_DOWNLOAD_ALLOWLIST`; 409 a download is already running (or a cancelled one is still finishing and its child may
    still write). Proxied unchanged by `POST /api/workers/{id}/download`; progress
    arrives over SSE `health` once a second. An already-present model answers `202 {download: {status: "done", …}}`.
  - `POST /download/cancel` → 200 `{download}` (partial files removed), 409 when nothing is running. Proxied by
    `POST /api/workers/{id}/download/cancel`; a plain server that does not manage models answers `409`.
  - `POST /models/{model_id}/unload` → `{ok, unloaded, was_loaded, freed_mb, models}`: drop **that** resident model
    from VRAM (files untouched) — the console's Unload button. **200 also when it was not resident**
    (`was_loaded:false`, `freed_mb:0`) so a second click cannot fail; `409 busy` while a transcription (or
    clean-up) holds the GPU past the 2 s wait; `404 model_not_found` for an unknown id (the same aliasing as
    `DELETE /models/{id}`, repo id and percent-encoded `%2F` included). `/health` and `/api/system` reflect it
    immediately (`loaded`/`loaded_models`). Proxied by `POST /api/workers/{id}/models/{model_id}/unload`; the
    native Mac worker has no per-model route yet, so it answers `409` there.
  - **Legacy (MI, 2026-10-31):** `POST /config {idle_unload_min}` (0–1440 minutes, applied to every loaded model) → `{ok, idle_unload_min, …stats}`. The app
    pushes `model_idle_unload_min` on start and on change, and holds it at ≥ 3 min while a live session is open (native and CUDA).
    Still accepted as an alias of `whisper_idle_unload_min`; new callers use the per-kind keys and `whisper_floor_min` in
    "Idle unload per kind" below.
  - **Bidirectional swap (2026-10-26):** a transcription drops a resident built-in text model **before** Whisper
    loads (`_acquire_whisper`, with `ModelCache`'s VRAM pre-flight as the fallback), so the clean-up model can never
    starve a transcription on an 8 GB card. `/health`'s `text_model` adds `evicted_for_transcription` (bool) and
    `evicted_for_transcription_at` (ISO timestamp, `null` when it never happened): the **current** absence — the
    next load clears both, so the block never says "evicted for a transcription" while `loaded` names a model
    (the cumulative count stays worker-internal). The transcription response (`/v1/audio/transcriptions`,
    `/openai/v1/...`) adds `evicted_text_model: bool`. Both are additive: every existing key is unchanged.
    The other direction is unchanged — a `swap`-band `/text/generate` releases Whisper and answers
    `evicted_whisper: true`.
- **Errors:** a known model whose files are missing → `404 model_not_installed: <id>` on `/v1/audio/transcriptions` and `/detect`
  (only that job fails — "large-v3 isn't downloaded on <worker>; download it in System → Models" — the worker stays ready). Not
  enough free VRAM for the load → `507 {error, need_mb, free_mb}` (job error "not enough GPU memory …"). Unknown names (Hermes
  sends `whisper-1`) are served by the default model without an error. Before queueing, the app answers `409` itself when the
  probe's `models` list says the model is missing; `busy` stays `409`.
- **Owner decisions in force:** never two CUDA models loaded (`WHISPER_MAX_LOADED=1` in `worker/cuda/docker-compose.yaml`,
  and the code default in `worker/cuda/server.py`; a load evicts the resident model *before* it allocates), idle
  unload on (`WHISPER_IDLE_UNLOAD_MIN`, default 5 min), `final_model` set to `large-v3` on the GPU box, Live switchable
  (`live_model`, default Turbo — a switch evicts the other model once).
- **Accepted risk (superseded 2026-10-27 by #50 S0):** the management routes used to be unauthenticated and
  the port was published on all interfaces. Every API route now requires `X-Worker-Token` when
  `WORKER_TOKEN` is set (the token, not the bind, is what protects the port) — see "Worker auth" below. The
  app-level LAN password (design change 31) is a separate, still-pending item.

### Idle unload per kind

The owner sets **Unload when idle** per worker and per *kind* of model (design #64n, option A). Owner Q1 = A (31 Oct):
**"never" only switches the idle timer off.** When Whisper, the text model or LM Studio needs room, an idle model is
still unloaded as before (a sentence being spoken is never cut off). GPU sharing "Off" frees nothing extra. The app's
hidden `model_idle_unload_min` setting stays: it is LM Studio's `ttl` safety net and the value for legacy workers.

```ts
type IdleValue = number /* integer minutes 1–1440 */ | "never";
// Refused everywhere: booleans, floats (5.0 too), 0, negatives, null, any other string.
```

Kinds: **`whisper`** = every speech-to-text model on the worker (Whisper **and** Parakeet, one timer); **`text`** =
the built-in text model (llama.cpp); **`tts`** = the voice model (the LFM3-Audio `llama-server` child).

#### Worker `POST /config` (CUDA worker; the MLX worker matches it)

A JSON object; every key is optional, but at least one known key must be present.

| key | type | persisted | meaning |
|---|---|---|---|
| `whisper_idle_unload_min` | IdleValue | yes | every speech-to-text model (Whisper + Parakeet) |
| `text_idle_unload_min` | IdleValue | yes | the built-in text model |
| `tts_idle_unload_min` | IdleValue | yes | the voice model (LFM3-Audio child) |
| `whisper_floor_min` | integer 0–1440 | **no** (transient) | Live keep-warm floor. While > 0 the whisper timer in force is `max(floor, setting)`; no effect when the setting is `"never"`; `0` clears it. Lost on restart, never written to disk. |
| `idle_unload_min` | number 0–1440 | yes | **legacy** alias of `whisper_idle_unload_min`; `0` keeps "unload after every request"; no `"never"`. Sending it together with `whisper_idle_unload_min` is refused. |

- **All or nothing:** every key is validated before anything changes. A bad value →
  `400 {"error":"invalid_idle","field":"<key>","detail":"…"}` and nothing changes. No known key (or a body that is
  not an object) → `400 {"error":"invalid_idle","detail":"expected one of …"}`.
- Unknown keys are ignored and listed in `ignored: [...]`.
- A kind this worker does not have at all (`reason: "not_on_this_worker"`, e.g. `tts` on the Mac) refuses its key with
  `400 {"error":"invalid_idle","field":"tts_idle_unload_min","detail":"not_on_this_worker"}`. A kind that is only
  `runtime_missing` still accepts and saves its timer (it applies once the runtime is there).
- **Persisted before the 200:** the persisted kinds go to `$DATA_DIR/idle.json` (on the CUDA worker:
  `worker/cuda/data/idle.json`, git-ignored, survives a recreate). The write is atomic (temp file, fsync,
  `os.replace`). If the write fails → `500 {"error":"idle_not_saved","detail":"…"}` and nothing changes. A request
  with only `whisper_floor_min` writes nothing.
- A new value applies at once, measured against the time already idle (the idle clock is **not** reset). Lowering a
  value can unload a model within ~10 s (the idle loop's period).
- `200 {"ok": true, "idle": <the /health idle block>, "ignored": [...], "idle_unload_min": <whisper number | null>, …stats}`.
  The legacy keys (`idle_unload_min`, `loaded_models`, `max_loaded`, `loaded_bytes`, `last_used_at`) stay, because the
  app's `HealthMonitor` stores this response as its last health.
- `idle.json`: `{"version": 1, "whisper"?: IdleValue | number, "text"?: IdleValue, "tts"?: IdleValue}`. Only the kinds the
  owner has set are in it; the others follow the env/code default. An unreadable or corrupt file is logged and read as
  "nothing saved" (the worker still starts); one bad value falls back to that kind's default.
- Defaults, in order: the saved file → the env (`WHISPER_IDLE_UNLOAD_MIN`, `TEXT_IDLE_UNLOAD_MIN`,
  `TTS_IDLE_UNLOAD_MIN`; for text/tts an env value ≤ 0 means `"never"`, as before) → the code defaults 5 / 5 / 30.
- **Mac native worker (`worker/worker.py`, built 1 Nov):** the same keys, errors, `idle.json` format and `/health`
  block — it loads `worker/cuda/idletimers.py` by path, so the two workers share one implementation. Differences:
  the file is `$WORKER_DATA_DIR/idle.json` (default `~/Library/Application Support/Whisper ASR/worker/idle.json`);
  the env names are `MODEL_IDLE_UNLOAD_MIN` (else `WHISPER_IDLE_UNLOAD_MIN`) and `TEXT_IDLE_UNLOAD_MIN`;
  `TEXT_IDLE_UNLOAD_MIN` ≤ 0 now means `"never"` on the Mac too (it used to mean "unload after each generate");
  there is no voice model, so `tts_idle_unload_min` is refused (`not_on_this_worker`) and the `tts` row is the short
  form `{"supported": false, "reason": "not_on_this_worker"}`; `vram_mb` is an estimate (Whisper: weights + 300 MB;
  text: weights on disk). The `text` row is `runtime_missing` while mlx-lm is not in `~/whisper-env`.

#### Worker `GET /health` — `idle` block (every other key unchanged)

```jsonc
"idle": {
  "version": 1,
  "saved": true,                      // false = running on env/code defaults (no idle.json yet, or unreadable)
  "kinds": {
    "whisper": {"supported": true, "reason": null, "minutes": 5, "default": 5, "floor": 0,
                "loaded": true, "busy": false, "models": ["large-v3-turbo"], "vram_mb": 2200,
                "last_used_at": "2026-10-31T10:00:00Z", "idle_for_s": 61, "unloads_in_s": 239},
    "text":    {"supported": true, "reason": null, "minutes": "never", "default": 5,
                "loaded": false, "busy": false, "models": [], "vram_mb": null,
                "last_used_at": null, "idle_for_s": null, "unloads_in_s": null},
    "tts":     {"supported": true, "reason": null, "minutes": 30, "default": 30, "...": "same keys as text"}
  }
}
```

- `idle: null` means the worker could not build the block this time (logged with its traceback); `/health` itself
  never fails over it. The app's `GET …/idle` shows that read like a legacy worker, but the app never pushes the
  legacy `idle_unload_min` to it (the `idle` key alone marks a worker that owns its timers) and does not touch the
  floor until the block is back.
- `minutes`: the setting (a number, or `"never"`). `default`: what the worker would use with nothing saved (env, else
  5 / 5 / 30). `floor` (whisper only): the transient Live floor, `0` when none. A **legacy** `idle_unload_min` write
  can leave whisper `minutes` as `0` (unload after every request) or a fraction (e.g. `0.5`), and that is saved too;
  the new keys never produce either.
- `supported: false` carries `reason`: `"not_on_this_worker"` (the Mac's `tts`) or `"runtime_missing"` (no
  `llama-server` binary / no usable llama.cpp wheel). A model that is not downloaded is still `supported: true`.
- `busy`: whisper = a transcription is running; text = a generation is running; tts = the voice slot is held (a
  sentence is being spoken, or the child is being started/stopped).
- `models`: the resident model ids of that kind; `vram_mb`: what they hold (`null` when nothing is loaded; a CPU
  Parakeet counts 0).
- `last_used_at`: the end of the last request (ISO UTC, display only). `idle_for_s`: whole seconds since then.
  `unloads_in_s`: whole seconds until the idle unload, counted against the most recently used model of the kind;
  `null` when nothing is loaded, when busy, or when `"never"`; `0` when due. These are **relative** seconds, so the
  app needs no clock agreement with the worker. Whisper's timer counts from the **end** of the last request (until
  2026-10-31 it counted from the start, so a long file could be unloaded the moment it finished).
- Legacy keys: top-level `idle_unload_min` becomes `null` when whisper is `"never"` (an older app then stops pushing
  its value); `text_model.idle_unload_min` and the TTS runtime's `idle_unload_min` (`/tts/models` → `runtime`) likewise. The `tts` block gains
  `speaking: bool` (a hint for the UI; the worker's lock is what guarantees a sentence is never cut).
- The remove/in-use sentence (`DELETE /models/{id}` → `reason: "in_use"`) reads "In use — idle unload is off
  (Never), so unload it first." when whisper is `"never"`.

#### Worker `POST /tts/unload?if_idle=1`

Never waits. `200 {"ok": true, "loaded": false, "was_loaded": bool}` when the child was idle (stopped, or nothing
to stop); `409 {"error":"speaking"}` while a sentence is being spoken (or the child is starting). It does not clear the
child's failure history (only the owner's unload does). Without `if_idle` the route is unchanged (waits up to 5 s; the
LM Studio proxy uses that form).

#### App `GET /api/workers/{id}/idle`

```jsonc
200 {"worker_id": "…", "worker_name": "…", "mode": "worker" | "legacy", "saved": bool,
     "options": [1, 2, 5, 10, 15, 30, 60, 120, 480, 1440, "never"],
     "kinds": {"whisper": {…the worker's fields…}, "text": {…}, "tts": {…}},
     "read_at": "<ISO UTC>"}
```

- `mode: "worker"`: the worker's `/health` has the `idle` block; `kinds` is forwarded from it. A kind the block does
  not carry at all is filled in as `{"supported": false, "reason": "worker_update_needed"}`, so all three keys are
  always there.
- `mode: "legacy"`: a worker without the `idle` block but with a top-level `idle_unload_min` (an older CUDA worker, or
  the Mac's native worker before it matches). `whisper.minutes` comes from that number; `text` and `tts` are
  `{"supported": false, "reason": "worker_update_needed"}`; the app's `model_idle_unload_min` stays the source of truth
  for that worker. The legacy `whisper` row has the worker-mode keys, with what a legacy worker cannot say set to
  `null` (`default`, `vram_mb`, `idle_for_s`, `unloads_in_s`); `floor` is the app's own Live floor for that worker
  (`3` while a Live session is open there, else `0`). `saved` is always `true` in legacy mode: the value is the app's
  `model_idle_unload_min`, which is always stored (seeded at first boot, so it survives restarts and is re-pushed).
- `whisper.minutes` (both modes) is an integer when it is whole (`5`, never `5.0`). A legacy write can leave `0` —
  "unload after every request" — or a fraction such as `0.5`; both are shown as they are and are not among
  `options`, so the card shows them as the current value until the owner picks one.
- `GET /api/system`'s top-level `idle_unload_min` is the worker's legacy number, so it is `null` when whisper is
  `"never"` on a worker with the `idle` block. It is display-only; the UI must read this route's `kinds` instead.
- Errors: `404 {"error":"worker not found"}` unknown worker; `409 {"error":"idle_unsupported"}` a plain
  OpenAI-compatible server; `503 {"error":"worker_offline"}`; **`502 {"error":"worker_error"}`** when the worker answers
  but not with a health (its token rejected, its model missing) — added while building S2, the earlier text had no
  code for that case. Every error body also carries `detail` (a sentence).

#### App `PUT /api/workers/{id}/idle`

Body `{"whisper"?: IdleValue, "text"?: IdleValue, "tts"?: IdleValue}`, at least one key.

- `422 {"error":"invalid_idle","field":"whisper","detail":"use a whole number of minutes 1–1440, or \"never\""}`
  for a bad value (`0`, `1441`, negatives, `true`, `5.0`, `"5"`, `"Never"`, `null`); an unknown key →
  `422 {"error":"invalid_idle","field":"<key>","detail":"unknown setting '<key>'; use whisper, text or tts"}`; an
  empty object → `422 {"error":"invalid_idle","detail":"send at least one of whisper, text, tts"}`; a body that is not
  a JSON object → `422 {"error":"invalid_idle","detail":"send a JSON object such as {\"whisper\": 5}"}`. The body is
  checked before the worker is looked up, so a bad body to an unknown worker is a 422, not a 404; `404` unknown worker; `409 {"error":"idle_unsupported"}` plain server;
  `409 {"error":"kind_unsupported","kind":"tts"}` when the worker reports that kind unsupported (text/tts on a legacy
  worker included) — checked for every key before anything is sent, so nothing is half-applied;
  `409 {"error":"never_unsupported"}` for `"never"` on a legacy worker; `503 worker_offline`;
  `502 {"error":"worker_error"}` when the worker's `/health` has `idle: null` this time (it owns its timers, so the
  legacy key is never sent; try again);
  `502 {"error":"worker_refused","detail":"…","worker":{…}}` when the worker refuses — `worker` is the worker's own
  body when it sent one (e.g. `{"error":"idle_not_saved","detail":"…"}` or `{"error":"invalid_idle","field":"…"}`).
- Worker mode: the app posts the per-kind keys to the worker's `POST /config` (only the kinds in the body), never the
  legacy `idle_unload_min`. Legacy mode (whisper only): the app writes `model_idle_unload_min` and pushes the legacy
  `{idle_unload_min}` to that worker (held at the Live floor while a session is open there). The setting is global, so
  when that worker is not the default, the default (if it is a legacy worker too) is synced the same way.
- Legacy mode stores `model_idle_unload_min` **before** the push. So a `503 worker_offline` from a legacy PUT does
  not undo it: the value is kept and pushed on the next health tick once the worker answers (for the default worker;
  another worker gets it on its next Live open/close or legacy PUT).
- A `503 worker_offline` can also come **after** the worker applied the change, when the re-read for the answer
  fails. The change stands; the UI should re-read with GET rather than assume nothing changed.
- `200` = the GET shape, re-read after the POST.
- Since S2 `HealthMonitor.sync_idle_setting` never pushes the legacy `idle_unload_min` to a worker whose `/health`
  has the `idle` key (an `idle: null` read included), so a worker-mode value is never overwritten (QA W1). It only
  re-asserts Live's floor there: each health tick compares `kinds.whisper.floor` with the floor the app wants now and
  sends `whisper_floor_min` when they differ (a worker restart during Live, a close whose request failed, a late
  close racing a new open). Live's keep-warm goes to such a worker as `whisper_floor_min` (`3` when its first session
  opens, `0` when its last one closes) and never as `idle_unload_min`; a legacy worker keeps the old push of
  `max(model_idle_unload_min, 3)`. If Live cannot read the worker's `/health` at that moment, the mode comes from the
  app's last read of it (the health loop for the default worker, the probe cache otherwise); with nothing known it
  tries `whisper_floor_min`, and a worker from before MI that refuses it (400) gets the legacy push. Only the default
  worker is re-asserted by the tick; another worker whose close request failed keeps the 3-minute floor until its
  next Live session or a worker restart.

#### GPU sharing and the voice model

The memory snapshot (`build_snapshot`) now reads `/health`'s `tts` block: a loaded voice model (`tts.loaded: true`)
is a candidate, sized by `idle.kinds.tts.vram_mb` (else `tts.vram_mb`), and **speaking** when `tts.speaking` or
`idle.kinds.tts.busy` is true.

- Before a **text** task the order is: the idle voice model, then Whisper, then our LM Studio instances, then the
  allowlisted ones. A speaking voice model is kept (`kept[].why: "speaking"`; outcome `kept:speaking` when nothing
  else was freed). Policy Always frees the idle voice model as well as every Whisper model; Off frees nothing.
- The app stops it with `POST /tts/unload?if_idle=1` (never waits). A `409 speaking` (a sentence started after the
  snapshot) is recorded as `kept: "speaking"` and the task goes on.
- Before a **transcription** (`prepare_speech`) the app does not stop it: the worker stops an idle voice model itself
  before Whisper loads, so its size counts as room the worker makes (`worker_frees_mb`), and an LM Studio model is not
  evicted for room that is coming anyway. A speaking one is not counted.
- After LM Studio **refuses** a load for memory (BUG-2) the app frees the idle voice model and Whisper (the Always
  order) and retries once only when something was really freed: an unload counts when it succeeded, the worker did
  not say `was_loaded: false` and did not answer `freed_mb: 0`. The event's `reason` names what was freed
  ("freed the voice model and Whisper to retry", "freed the voice model to retry", "freed Whisper to retry"), else
  why nothing was ("Whisper was busy or claimed, kept", "the voice model was speaking, kept", "no Whisper model to
  free"), and then there is no retry.
- The LM Studio proxy's own stop before a chat load (DR-3, the waiting `POST /tts/unload`) is unchanged.

### Worker auth (`X-Worker-Token`)

Every worker route in this document requires this header — the native worker always did, the CUDA worker
(`worker/cuda/`) started enforcing it in #50 S0:

```
X-Worker-Token: <WORKER_TOKEN>
```

The OpenAI form `Authorization: Bearer <WORKER_TOKEN>` is accepted as well, with the **same** secret: it is a
second spelling, not a second credential. It exists because that is how an OpenAI-protocol client sends a key —
the app's `openai_compatible` worker row (which is how the console reaches this worker on Linux) and Hermes both
use it, so pasting the token in System → Workers makes them work unchanged.

- No credential, a wrong value, or an `Authorization` that is not a matching Bearer → **`401 {"error": "unauthorized"}`**
  (one JSON key). Wording of the app-side error differs by row kind: the native client raises
  `worker rejected X-Worker-Token (check WORKER_TOKEN in .env, then make restart)`; an `openai_compatible` row
  (the console's own CUDA worker) raises `<url> rejected the token (401)`. The console's worker header adds the
  hint `check WORKER_TOKEN in .env` either way. The worker logs the rejection as
  `401 <METHOD> <path> from <peer>` — never the header or the token — and, so a wrong-token client retrying in
  a loop cannot flood the log, at most once per 60 s after the first line (`+N more since the last line`).
- Applies to the whole CUDA API surface: `/health`, `/v1/*`, `/api/*` (`/api/jobs`, `/api/stats`, `/api/system`),
  `/download*`, `/config`, `/models/*`, `/text/*`, and `/openapi.json` / `/docs`. The token is compared in
  constant time by one middleware, so a route added later is protected by default. The public check judges the
  **raw** path (decoded, never collapsed): `/models/../../../static/unload` is *not* public even though
  `normpath()` would make it look like `/static/unload`.
- **The dashboard shell stays public on purpose:** `/` and `/static/*` load without a token so the page
  renders; its own API calls answer 401, and the page asks for the token (kept in that browser only) or uses the
  app-issued session below. (`/favicon.ico` is exempt from the check too, but the worker serves no favicon, so it
  answers `404`.) `/dashboard` — the session exchange — is public as well: the signed ticket in its query is its
  own credential.
- **Empty `WORKER_TOKEN` on the CUDA worker = the old unauthenticated mode**, logged once at startup with
  the risk named. It must never be the default on a shared network.
- **Short tokens: accepted here, refused by the native worker.** The CUDA worker enforces any non-empty token
  but logs a `SECURITY:` warning under 16 characters (`MIN_TOKEN_CHARS` in `worker/cuda/server.py`); the
  native worker exits with `WORKER_TOKEN must be set (>= 16 chars)`. Refusing on the CUDA worker instead would
  take a running worker offline mid-deploy; the warning says to rotate it.
- **A token that cannot travel in a header is warned about too.** Non-ASCII or control characters can never be
  sent by a client, so every call would 401 with no explanation; startup names that `SECURITY:` risk and says
  to use printable ASCII.
- **`WHISPER_BIND`** (default `0.0.0.0`) is the interface uvicorn binds *inside the container*; the app
  container needs `0.0.0.0` (it reaches the worker through `host.docker.internal:9000`). `WORKER_HOST_BIND`
  (`worker/setup.sh gpu-start` exports it from `.env`) is the host side of the published port and must stay
  **`0.0.0.0` while the app runs in Docker** — `host.docker.internal` is the host's gateway address, which a
  `127.0.0.1` publish refuses, so the console would read "worker offline". Loopback publish is only for a
  native app on this same host (or `WHISPER_BIND=127.0.0.1` on a bare-metal run). The token protects the port,
  not the bind. Startup logs the effective bind and warns when the API is open on the LAN with no token.
- **The app's own row is filled from `.env`.** `GPU worker (this machine)` — the `openai_compatible` row the app
  registers for its local `worker/cuda` — takes `WORKER_TOKEN` from `.env` on every boot and when the row is
  created, **but only while that row has no token** (`WorkerStore.seed_local_cuda_token`). A token somebody
  typed into the row is never overwritten: the app logs one warning (`differs from WORKER_TOKEN in .env`) and
  keeps the row's value, because silently reverting an owner's value is worse than an `auth failed` they can
  see and fix. Rows added for other machines are never touched. A filled row logs
  `token filled from WORKER_TOKEN (.env)`; there is no separate "from .env" badge in the UI yet.
- **Deploy order (this stage needs an image rebuild).** `server.py` is COPYed into the image, so
  `--force-recreate` alone ships nothing: rebuild **the app** first (`docker compose up -d --build app` — its
  boot fills the row), then
  `cd worker/cuda && docker compose --env-file ../../.env up -d --build whisper-asr-api` (`gpu-start` only
  builds when the image is missing, so it cannot deploy a code change). Post-check from the host:
  `curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:9000/health` → **401**, and **200** with
  `-H "X-Worker-Token: $WORKER_TOKEN"`.
- **Deliberate break (owner-approved 2026-10-26):** clients that send **no** credential now get 401 — the
  worker dashboard's own API calls, an unauthenticated Hermes config, older scripts. Clients that send the token
  in either form keep working.

### Worker dashboard session (`POST /api/workers/{id}/dashboard-ticket`)

Owner decision 2026-10-27 (approved option 1): the owner never copies `WORKER_TOKEN` into the worker's dashboard.
The app already holds the token for each worker row, so it signs a **60 s, single-use ticket** and the worker
trades it for an **HttpOnly cookie**.

**App side** (the Workers page's "Open worker dashboard" action calls this):

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/workers/{id}/dashboard-ticket` | — | `{dashboard_url, expires_in: 60, worker: {id, name}}` |

- `POST`, not `GET`: the answer is a bearer secret, so it must never be cached or prefetched. The response also
  carries `Cache-Control: no-store`. The body holds the **ticket**, never `WORKER_TOKEN`.
- Only an `openai_compatible` row with a stored token can be signed for. A native row answers `409 this worker has
  no dashboard`; a row with no token answers `409 this worker has no token, so the app cannot sign a dashboard
  session`; an unknown row `404`; a row whose URL cannot be opened — a non-http(s) scheme, or a netloc with no
  host such as `http://:9000/v1` (which `POST /api/workers` accepts), or a non-numeric port — answers `422
  worker url must be an http(s) URL`. Every answer, refusals included, carries `Cache-Control: no-store`. The
  app's own GPU row (`GPU_WORKER_URL`, `http://host.docker.internal:9000/v1`) falls back to `WORKER_TOKEN`
  from `.env`, exactly like `seed_local_cuda_token`.
- `dashboard_url` is the worker's origin as the **browser** must reach it: the row's scheme/port are kept, and a
  container/loopback host (`host.docker.internal`, `127.0.0.1`, `localhost`) is replaced by the host the request
  came in on (`X-Forwarded-Host`, else `Host`). A row pointing at a real name (`http://192.168.1.50:9000/v1`)
  keeps it. Form: `<origin>/dashboard?ticket=<ticket>`.
- Ticket format (identical in `app/src/whisper_app/worker_dashboard.py` and `worker/cuda/server.py`):
  `<b64url(json{v, wid, jti, exp})>.<b64url(HMAC-SHA256(key, body))>` with
  `key = HMAC-SHA256(WORKER_TOKEN, "whisper-asr:worker-dashboard-ticket:v1")`. `wid` is the app's row id, `jti`
  makes it single-use, `exp` is unix seconds. Because the key is that worker's own token, a ticket for worker A is
  rejected by worker B.

**Worker side** (public route — the ticket is its own credential):

| Method | Path | Returns |
|---|---|---|
| GET | `/dashboard?ticket=…` | `302` to `/` + `Set-Cookie: whisper_worker_session=…`, or `401` with a clean page |
| POST | `/dashboard/logout` | `302` to `/` + the same cookie with `Max-Age=0`, `Path=/` (sign out; no credential needed, so an expired session can still be cleared) |

- Cookie attributes: `HttpOnly`, `SameSite=Lax`, `Path=/`, `Max-Age=43200` (12 h), `Secure` only when the request
  is https (`X-Forwarded-Proto: https` counts). Its value is `{v, wid, exp}` signed with
  `HMAC-SHA256(WORKER_TOKEN, "whisper-asr:worker-dashboard-session:v1")` — **no token inside**, and a different
  label from the ticket, so a ticket can never be replayed as a cookie. **Rotating `WORKER_TOKEN` on the worker
  revokes every session at once** (the cookie is signed with it), which is the answer when one may have leaked.
- A ticket is spent on the first exchange (an in-memory `jti → exp` set, pruned on every exchange). That set is
  **per process**: a restart, or a second uvicorn process, can redeem an unspent ticket again within its 60 s. A
  second use, an expired or tampered ticket, or a ticket signed for another worker → `401` and one page:
  `Open the app to start a new session.` No token field, no echo of the ticket, `Cache-Control: no-store`.
- The cookie is accepted as a credential **in addition to** `X-Worker-Token` / `Authorization: Bearer` on every
  worker API route, and only on that worker. It carries the same authority as the token for the management routes.
  Because a cookie is ambient — `SameSite=Lax` stops a cross-*site* form but not one from another port on the same
  host, which is the same site — **every non-GET/HEAD request authenticated by the cookie must also be
  same-origin**: the browser must send `Sec-Fetch-Site: same-origin`, or an `Origin` equal to the worker's own, and
  a request with neither is refused `403 {"error": "cross-origin request refused"}` (no-store). The dashboard's own
  `fetch` qualifies; token/`curl` clients are unaffected (no browser attaches those headers for them), and
  `/dashboard/logout` follows the same rule when it carries a session.
- `GET /api/stats` gains `session: true|false` — additive, `true` when the session cookie was on the request and
  authenticated it (also when a token was sent too); `false` when only a token authenticated that request, so the
  page can say "Signed in".
- The ticket never reaches a log: `_RedactTickets` (a `uvicorn.access` filter, installed when the module is
  imported, so `python server.py` and `uvicorn server:app` are both covered)
  rewrites `/dashboard?ticket=…` to plain `/dashboard` before the line is formatted. The app's own access line is
  the path only (`POST /api/workers/<id>/dashboard-ticket`; the ticket is in the body).
- Without `WORKER_TOKEN` on the worker nothing is exchanged: `/dashboard` answers `302` to `/` and every API route
  is already open.

**External clients (Hermes, scripts) use the app, not the worker.** Point them at `https://app.local/v1` (or the
app's LAN address on `:8010`): the app holds the worker token, the queue, the access password and the model
choice, and forwards to the worker. Direct `:9000` access with the token — or with this session — is for the
dashboard and advanced/manual use.

### CUDA worker: `DELETE /models/{model_id}` — remove a model from disk

Approved design #48a–#48d (`design/whisper-ui/mockups/p48-whisper-remove.md`). The worker deletes **that model's own
Hugging Face cache folder** and nothing else. The app passthrough (`DELETE /api/workers/{id}/models/{model_id}`) is
built (2026-10-26, see the workers table above); the console row is a later stage.

| Method | Path | Body | Returns |
|---|---|---|---|
| DELETE | `/models/{model_id}` | — | `{ok: true, removed, freed_mb, freed_bytes, models}` |

- **`model_id`** is the same identifier `POST /download` takes: the short id the row publishes (`large-v3-turbo`,
  `large-v3`) or the repo id (`/models/Systran/faster-whisper-large-v3`; a percent-encoded `%2F` is accepted too, so a
  client that URL-encodes the id is not a 404). An id is only ever resolved through the alias table, never joined to a
  path, so a traversal-ish id is a 404 and cannot delete anything.
- **What is removed:** only `models--<org>--<name>` directly under `models_root` (its `refs/`, `snapshots/` and
  `blobs/` — exactly what the loader and the downloader wrote). `DATA_DIR`, uploads, jobs, transcripts, `models/text`
  (the built-in GGUFs, inside the same root) and the app's saved Live/Final choice are never touched: removing the model
  a setting names is **allowed** (approved Q4) — the setting stays and the row becomes `not downloaded`. The guard is on
  the resolved real path, so a folder that is not a model cache is refused with `500`, never deleted.
- **`freed_mb`** is the folder's real byte count before the unlink (non-symlink files — the same figure the row's
  `disk_mb`/`size_bytes` comes from); `freed_bytes` is the exact number. A `done` download row for that model is reset
  to `idle`, and `/health`, `/api/system` and the `text_model` block (`whisper_worst_mb`, and therefore the band) are
  computed from disk on every call, so the next poll already reflects the removal — no cached list to invalidate.
- **Guards — all `409`, nothing is guessed at (48b):**
  - `busy` — a transcription (or a clean-up) held the GPU past the 2 s wait, **or** one is queued for the GPU and
    would lose its model if this DELETE went through:
    `{error: "busy: the GPU is transcribing right now; remove models when the job finishes", busy: true,
    reason: "transcribing", message: "The GPU is transcribing — models can't be removed until the job finishes."}`
    (a job merely *queued* answers the same shape and message, with `error: "busy: the GPU has a transcription
    queued; …"`)
  - `model_loaded` — that model is in VRAM; it is **not** silently unloaded:
    `{error: "model_loaded: large-v3-turbo is in VRAM; it unloads after 5 minutes idle, then remove it",
    model_loaded: true, model_id, idle_unload_min, reason: "in_use", message: "In use — it unloads after 5 minutes
    idle."}` (the sentence carries this worker's own `idle_unload_min`; the default 5 reads exactly as the sheet).
  - `downloading` — that model's own download is running, or its cancelled child is still writing:
    `{error: "downloading: …", downloading: true, model_id, reason: "downloading", download, message: "Wait for the
    download to finish."}`. Another model can still be removed meanwhile.
  - `404 model_not_found: <id>` — an unknown id, or a known model with **no folder at all** in the cache. A stale
    or partial `models--*` folder (files missing, `model.bin` the wrong size) **is** removable: it holds the same
    bytes without ever being loadable, so a DELETE used to leave the owner no way to reclaim the space.
  - `500 {error}` — the volume refused the unlink (read-only, permissions), never a fake `ok`.
- **App passthrough (built 2026-10-26)** `DELETE /api/workers/{id}/models/{model_id}`: a thin proxy — the worker's
  status and body pass through untouched (200 `{ok, removed, freed_mb, freed_bytes, models}`, 409
  `busy`/`model_loaded`/`downloading` with the worker's own sentence in `error`/`detail`, 404 `model_not_found`,
  500 the volume's text). Only a worker that reports the `models` list (`models_capable`, our CUDA worker) is asked;
  the native Mac worker and a plain OpenAI-compatible server answer the app's own **409** (`no route for removing a
  model from disk` / `manage models`), so the console never shows a removal that did not happen.
- **Model rows gained four additive keys** (`/health` and `/api/system`, everything else unchanged): `disk_mb` (the
  cache folder's real MB — present, partial or stale — `null` when there is no folder), `can_remove` (bool),
  `remove_blocked_reason` (`in_use` / `transcribing` / `downloading`, else `null`) and `remove_reason` (the sentence
  to render verbatim, else `null`). A row with nothing on disk **and** nothing downloading is `can_remove: false`
  with no reason — the console shows `Download`; a row whose own download is running says `downloading`.
  `transcribing` means the GPU lock is held or a job is queued for it (a running job never leaves `_waiting` at 0),
  and it wins over `in_use` so a running job greys the whole list with **one** line (48b Q2). The console renders
  these and never decides from the platform: on the Mac the native worker has no delete route, so its rows will
  answer `can_remove: false` + `Managed by LM Studio — remove it there.` (that half is not built here).
- **App flow-through (built 2026-10-26)** `worker_client._model_fields` keeps all four keys per row (no rename), so
  `GET /api/workers` → `models[]` and `GET /api/health` → `worker.models[]` expose the worker's own `disk_mb`,
  `can_remove`, `remove_blocked_reason` and `remove_reason`. A worker that does not send a key leaves it out of the
  row — the console then keeps its plain Download state, never an estimate. `models_capable` is unchanged
  (`bool(model_info)`), so the extra keys never change capability detection.

### CUDA worker: `POST /models/{model_id}/unload` — release a resident model

Added for the owner's Unload button (owner bug 2026-10-26: a resident clean-up model left Whisper with
`need 3844 MB, 3564 MB free`). It only calls `CACHE.unload`: the weights stay on disk, the folder is never
touched, and the next job reloads the model.

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/models/{model_id}/unload` | — | `{ok: true, unloaded, was_loaded, freed_mb, models}` |

- **`model_id`** takes the same identifier as `POST /download` and `DELETE /models/{id}` (row id or repo id,
  percent-encoded `%2F` accepted). It is resolved through the alias table, never joined to a path.
- **`200` includes "not resident"** (`was_loaded: false`, `freed_mb: 0`): the requested end state already holds,
  so the route is idempotent and a second click on Unload does not error. `409 busy` means a transcription (or
  clean-up) held the GPU past the 2 s wait — that also covers "this model is serving a request", because the
  whole inference holds the lock. `404 model_not_found` for an unknown id.
- **`freed_mb`** is `nvidia-smi`'s free figure after minus before (0 when the model was not resident or the
  card's free memory could not be read). `models` is the usual row list, recomputed, so `loaded` flips at once.
- **The other half of the swap:** every transcription unloads a resident built-in text model before Whisper
  loads (and `ModelCache`'s VRAM pre-flight repeats it as a fallback if a path forgot). `/health`'s `text_model`
  gains `evicted_for_transcription` / `evicted_for_transcription_at`, and a transcription response gains
  `evicted_text_model`; both additive.

## Parakeet (CUDA worker)

The CUDA worker runs **two engines**: faster-whisper (every language) and **Parakeet TDT 0.6B v2** (English
only, `engine: "parakeet"`). This section is the worker-side contract the app (P11 S2, design #57) is written
against — additive everywhere: an app that does not know Parakeet sees exactly the payloads it saw before.

**Model id.** `parakeet-tdt-0.6b-v2` (aliases `parakeet-v2`, `parakeet`, `istupakov/parakeet-tdt-0.6b-v2-onnx`).
Repo `istupakov/parakeet-tdt-0.6b-v2-onnx` (a conversion of `nvidia/parakeet-tdt-0.6b-v2`), licence
**CC-BY-4.0**, languages `["en"]`. The Silero VAD (`istupakov/silero-vad-onnx`, MIT) is part of the download
and part of "installed": `present: false` until both are on disk.

**`GET /health` / `GET /api/system` → `models[]`.** Every row gains three keys; only the Parakeet row gains a
fourth:

```ts
engine: "whisper" | "parakeet";
languages: string[] | null;        // null = unrestricted (Whisper), ["en"] = English only
licence: string | null;            // "mit" (both Whisper rows), "cc-by-4.0" (Parakeet); null = unknown id
provider?: "cuda" | "cpu";         // Parakeet row only: which file set and execution providers are active
```

`loaded` stays a per-row boolean and is true for a resident CPU Parakeet too, while `loaded_models` keeps its
old meaning — the models **holding VRAM** (a CPU Parakeet holds RAM: it is not in that list, not in
`loaded_bytes`, and never a victim of the 507 pre-flight).

**`POST /v1/audio/transcriptions` and `/v1/audio/translations`.** `model` accepts the Parakeet id. The worker
is strict where the app routes:

| request (model = Parakeet) | answer |
|---|---|
| `language` empty or `en` (any case), `task=transcribe` | `200`, segments with VAD start/end, `language: "en"` |
| `language` any other code | **`400`** `{"error": {message, type: "invalid_request_error", code: "language_unsupported"}, "code": "language_unsupported", "model"}` |
| `POST /v1/audio/translations`, or `task=translate` | **`400`** the same shape with `code: "task_unsupported"` |

The code is in `error.code` (this route's usual OpenAI shape) **and** at the top level, so a client may read
either. Both refusals happen **before** the upload is read: no temp file, no job record, no GPU work. The
prompt is accepted and ignored (a transducer takes no word list): the app sets `vocab_skipped`.
A response adds no keys beyond the existing ones (`text`, `task`, `language`, `duration`,
`processing_seconds`, `model`, `evicted_text_model`, and `served_by_note` when the model fell back).

**`POST /download {model_id: "parakeet-tdt-0.6b-v2"}`** → `202`, and it fetches **both** repos: the model's
provider file set (`fp32` on `PARAKEET_PROVIDER=cuda`, `int8` on `cpu`, with `allow_patterns` so a 3.17 GB repo
downloads 2.51 GB or 0.66 GB) and the Silero VAD. `403` unless **both** repos are in
`WHISPER_DOWNLOAD_ALLOWLIST` (the compose default lists them); `400` unknown id; `409` a download is running.
`DELETE /models/{id}` deletes the model's own folder (the 2 MB VAD stays: shared, not a row); `POST
/models/{id}/unload` drops the sessions and gives the VRAM back (measured: 3,756 → 434 MiB).

**VRAM (8 GB card, measured 2026-10-29).** fp32/CUDA: `3,800 MB` for a load, `5,450 MB` when the clip is
longer than 120 s (a 900 s chunk peaked at 5,361 MiB; beside a resident Large-v3 the same clip OOMed at
7,663 MiB). A long Parakeet run therefore evicts Whisper (and the built-in text model) first and, when the
card still cannot take it, answers `507 {"error": "vram_insufficient", "need_mb": 5450, "free_mb": …,
"holders": […], "detail": "parakeet_long_audio"}`. The `need_mb` row key publishes the 3,800 MB load figure.
`cpu` provider: `need_mb: 0`, no `nvidia-smi` call, no eviction.

**Two locks.** Whisper and a `cuda` Parakeet serialise on the GPU lock; a **`cpu` Parakeet has its own**
(`_parakeet_lock`), so an English command answers while a meeting chunk is still running. `/api/system`'s
`queue` and `/health`'s busy states keep counting GPU work only.

**Not in this stage:** the app's routing (detect → fallback with `model_note`, Compare 409, Live
`english_only`, the settings, `vocab_skipped` on the job) is P11 S2 on the Mac side; the Mac worker's own
Parakeet engine is S1b. The DB columns for `model_note`/`vocab_skipped` land with S2.

## Parakeet routing

The app routes English audio to Parakeet and everything else to Whisper. Additive everywhere: an app or client that
does not know Parakeet sees the payloads it saw before. The Wyoming (Home Assistant) engine is P11 S3 (built, below);
the console screens are S4 / S5.

### The model key

The registry key and display names of the Parakeet model.

- Registry key **`parakeet-v2`**, display / worker id **`parakeet-tdt-0.6b-v2`**. Accepted anywhere a model is taken
  (`model` fields, settings, compare, Live, `/v1`): `parakeet-v2`, `parakeet`, `parakeet-tdt-0.6b-v2`,
  `istupakov/parakeet-tdt-0.6b-v2-onnx`. Anything else still follows the old rules.
- Capability maps (app/models.py): `ENGINE` (`whisper` | `parakeet`), `LANGUAGES` (`null` = any, `["en"]`),
  `PROMPTABLE` (Parakeet takes no word list), `TRANSLATES` (Parakeet: no).
- Only a model-managing worker (our CUDA worker) can run it. On a native worker or a plain OpenAI-compatible server a
  Parakeet job runs on its fallback model with `fallback_reason: "unavailable"`.
- "Installed" is read from the worker's `/health` Parakeet row (`present`); not installed -> `409
  {"error", "detail", "code": "model_not_installed"}` on `POST /api/jobs` (and the other job entry points),
  compare and Live (`reason: "model_missing"`).
- `GET /api/models` / `/api/health` `models[]` do not list Parakeet yet (the console picker is S4).

### Settings (`GET/PUT /api/settings`)

Settings that choose the final and Live models and the Parakeet fallback.

```ts
final_model: "turbo" | "large-v3" | "parakeet-v2";           // default stays "turbo"
live_model:  "turbo" | "large-v3" | "parakeet-v2" | "cohere";
parakeet_fallback_model: "large-v3" | "turbo" | "cohere";     // default "large-v3": what runs when a recording is not English
parakeet_min_en_prob: number;                                // 0.8 (read-only constant today, returned for the UI's copy)
```
`parakeet_fallback_model` rejects anything else with 422. `cohere` (Settings only; a Home Assistant listener's own
`fallback_model` still takes `large-v3` | `turbo`): a Parakeet console job sends non-English chunks of 4 s or more to
Cohere Transcribe 2 (language checks run on Turbo, never on Cohere; no prompt / word list, `vocab_skipped:
cohere_no_prompt`); shorter chunks run on Turbo, and a worker without Cohere, /v1, MCP and dictation use Large-v3 / Turbo. `final_model: parakeet-v2` is accepted whether or not
Parakeet is installed (a job then answers `409 model_not_installed` when it is created).

### Routing (console jobs: upload, record, link, compare; MCP; `/v1`)

Which audio goes to Parakeet and when the fallback Whisper model runs instead.

- **The bar:** a chunk goes to Parakeet only when Whisper's own `language_probs["en"]`, averaged over the chunk's
  check windows (up to 3 x 30 s of the chunk, no prompt, on the fallback model), is **>= 0.8**. A worker that sends no
  probabilities means *never Parakeet* (nothing is guessed).
- Language chosen `en` -> every chunk on Parakeet, no check. Chosen anything else -> fallback model,
  `fallback_reason: "not_english"`.
- Auto (console): the BUG-10 job vote first (ar/en); a vote for Arabic -> fallback; a vote for English (or unsure)
  -> every chunk is checked as above, and **the model is stored per chunk**.
- `/v1`, MCP: `en` -> Parakeet; any other chosen language -> fallback; auto -> the old any-language detection, then
  Parakeet only when it said English with `en >= 0.8`.
- A **translation** runs on Large-v3 whatever was asked (`model_note` says so, as for Turbo).
- A worker `507` on a Parakeet or fallback chunk is the BUG-11 retry/requeue; the job never switches model for it.
- Parakeet chunks send no prompt: `vocab_used` is `[]` for a job that ran entirely on Parakeet and the job reports
  `vocab_skipped: "parakeet_no_prompt"` whenever a vocabulary / prompt existed and any chunk ran on Parakeet.

### Job fields (additive; nullable columns `fallback_reason`, `vocab_skipped`, `model_parts`, idempotent migration)

Job fields added for Parakeet routing.

```ts
fallback_reason: "not_english" | "timeout" | "unavailable" | null;
                 // Parakeet was requested and some audio ran on the fallback model; `timeout` is Home Assistant's (S3)
vocab_skipped: "parakeet_no_prompt" | null;
model_parts: { model: string; audio_sec: number; chunks: number }[] | null;
                 // only for a job whose requested model was Parakeet; one entry per model that ran audio, in
                 // order of first use ("2 of 3 parts English · the rest with Large-v3"). `model` is a key
                 // ("parakeet-v2" | "large-v3" | "turbo").
model: string;   // the model that transcribed the MOST audio (a mixed job is not "mixed")
model_note: string | null;   // also set for a fallback: "parakeet-tdt-0.6b-v2 is English only — transcribed with large-v3"
```
`model_requested` keeps `parakeet-v2`. A re-run / retry starts with the three fields cleared.

### `/v1` and `/openai/v1`

How Parakeet appears on the OpenAI-compatible routes.

- `GET /v1/models` lists `large-v3-turbo`, `large-v3`, `parakeet-tdt-0.6b-v2`, `cohere-transcribe-2` and `large-v3-turbo-ar` (`owned_by: "local"`).
- `model: "parakeet"` (or any alias above) picks Parakeet; `whisper-1` and unknown names use `final_model`.
- `json` / `verbose_json` carry **`served_by_note`** (the job's `model_note`) when a different model served it, and
  **`fallback_reason`** (same values as the job) when Parakeet was requested and Whisper answered.
- The model's `model` on the job is in History as before; `text` / `srt` / `vtt` carry no extras.

### Additional routing rules

Further rules for fallback chunks, Auto language and Compare with Parakeet.

- A fallback chunk is decoded in **its own** language when its check strongly disagrees with the job vote (another
  language, console: ar/en only, at P >= 0.8); the job's `language` follows the audio by duration.
- The check windows start on speech inside the chunk (no fixed start/middle/end on silence).
- Auto while the fallback Whisper is not downloaded: the job runs on Parakeet unchecked (`model_note` says so; `language` and
  `language_source` stay null, nothing is labelled detected); a chosen non-English language is refused at ingest (409 `model_not_installed`, naming the fallback).
- Compare with Parakeet needs a parent known to be English (unknown -> 409 `english_only`).
- A Parakeet job's `model` / `transcribed_by` / `vocab_used` are filled after the first chunk (not up front).
- `speech_need`: under `PARAKEET_PROVIDER=auto` a clip up to `cpu_max_audio_s` is planned at 0 MB.

### Home Assistant (Wyoming) listener row and Recent

Parakeet on Home Assistant speech-to-text listeners.

- **Row:** `engine: "parakeet"` is for `type: "stt"`, `language: "en"` only, `model: "parakeet-v2"`, and
  **`fallback_model` is required**: `turbo` (default when omitted) or `large-v3`; there is no "no fallback" (422
  `bad_fallback_model`). Whisper listeners keep `fallback_model: null`. PATCH `engine` whisper <-> parakeet resets `model`
  (and the fallback) to the new engine's.
- **Preset `assist_en`** is now `{engine: "parakeet", model: "parakeet-v2", fallback_model: "turbo", language: "en"}`
  and fills the form for a **new** listener only; a stored listener is never migrated.
- **`engine_state`** of a Parakeet row: `{ready, reason, fallback_ready}`, `reason` `addon_missing` (a model-managing worker, CUDA or a
  native Mac worker, whose `/health` lists models but no Parakeet row: add-on or weights missing) | `not_supported` (a
  plain server, or an older native worker whose `/health` has no models list) | `model_missing`
  (listed, not downloaded) | `offline` | null. `fallback_ready` is false only when the fallback model is known not to be
  installed. The listener stays `state: "listening"` (amber on its fallback) whenever the fallback is ready.
- **Routing of one command** (one 20 s budget; **no language check** since 1 Nov — the listener is English only and a Turbo
  check + Parakeet measured p50 0.92 s against 0.37 s for Turbo alone): (1) silent / shorter than 0.3 s -> empty text, no
  worker call; (2) Parakeet runs directly (language `en`, no prompt) for min(6 s, what is left of the budget) — 10 s instead of
  6 s when the worker's `/health` lists Parakeet as not loaded (the first command after idle); answered -> its text;
  (3) timeout -> the fallback model (language `en`, the Dictionary prompt when the listener's Dictionary has terms) with
  `fallback_reason: "timeout"`; 404 / 409 / offline / 507 / error -> the same with `"unavailable"`; a failure of the fallback
  is the command's error (`error{no_vram}` for a 507); (4) fallback model not installed -> Parakeet only, with the rest of
  the budget. `fallback_reason` is never `not_english` on a listener. Segments of a **Parakeet** answer are joined with a space; a single "." ending a
  segment before a lowercase continuation is dropped ("thermostat. to 21" -> "thermostat to 21"); Whisper answers are joined as before.
- **`recent[]`** entries gain: `model` = the model that **answered** (`parakeet-v2` or the fallback key; for Whisper listeners
  unchanged), `model_requested` (what the listener asked for), `fallback_reason` (`not_english` | `timeout` |
  `unavailable` | null; `not_english` is no longer produced here) and `language_probability` (the worker's value when it sends one, else null; there is no separate check).
- **`info`** advertises one model `parakeet-tdt-0.6b-v2`, `languages: ["en"]`, attribution `NVIDIA (CC-BY-4.0)` with the model card URL.
- History (`keep_in_history`): the job's `model` is the model that answered; `transcribed_by` reads "Parakeet parakeet-tdt-0.6b-v2" or "Whisper ...".

### Errors

Errors returned by Parakeet routing.

| where | status | body |
|---|---|---|
| `POST /api/jobs/{id}/compare` / `/variants` with `parakeet-v2` on a recording that is not English (its language is known and is not `en`) | **409** | `{"error", "detail", "code": "english_only"}` |
| `POST /api/live/sessions` with Parakeet (setting or per-session `model`) and `language` not `en` (Auto too) | **422** | `{"reason": "english_only", "error", "detail"}` — Live never falls back |
| Parakeet asked for but not downloaded: jobs, `/v1`, MCP, compare | **409** | `code: "model_not_installed"` (`/v1`: `error.code`) |
| Live: not downloaded | **409** | `reason: "model_missing"` (unchanged) |

### GPU sharing
`speech_need(health, model_id, audio_s)` uses the Parakeet row's `need_mb_long` when the audio is longer than the
row's `long_audio_s` (fallbacks: 5,450 MB above 120 s), so a long recording makes room for the bigger figure. With
`PARAKEET_PROVIDER=auto` (worker S1c) a clip longer than the row's `cpu_max_audio_s` runs on the card and is planned
with `need_mb_long` too. A worker that sends none of the three keys is planned exactly as before.

## Arabic-dialect Whisper Turbo and fixed listener languages

**Mac native worker (#68 Mac, S1 worker + S2 app, not deployed).** Owner, 19 Nov: Download on a Mac fetches the public
checkpoint anonymously and converts it to MLX on that Mac. `worker/worker.py` lists the same row (`id large-v3-turbo-ar`,
`repo_id`, `engine whisper`, `languages ["ar"]`, `licence apache-2.0`, `promptable false`, `converted true`, `convertible`,
`downloadable`, `size_bytes` 3.24 GB before / the folder once present) and the same `download` keys (`phase`, `code`,
`elapsed_s`; every row now carries `promptable`/`converted`/`convertible`). Phases `downloading` -> `verifying` (sha256) ->
`converting` (a child process, float16, strict-load self-check); only `config.json` and
`model.safetensors` are fetched, at the pinned revision, with no token. It is written to `<models root>/oddadmix/
whisper-large-v3-turbo-arabic-dialectal-v2-mlx` through `.src` / `.tmp` folders and renamed once the check passed, then
`.src` goes. A cancel after the download finished, or of a Retry, and any failure while converting keep `.src` (`convertible: true`); `POST /download/convert {model_id}` is
the same route as on CUDA (`409 no_source`; `409 disk_full` when under ~5 GB (2 GB for a retry) is free, before anything starts; a leftover `.tmp` is removed at worker start). `/transcribe` for it: language other than `ar` -> `400 language_unsupported`,
`auto`/empty -> `ar`, `task=translate` -> `400 task_unsupported`, the prompt is dropped. App side: `supports()` is true for a
native worker whose list has the row, so jobs, Compare, listeners (with the Large-v3 fallback until downloaded), presets, the
convert proxy and the one-time Assist AR switch work as for CUDA; a Mac that does not list it behaves as before (422
`model_unsupported`, "this worker doesn't offer it"; `engine_state` reason `addon_missing`). Line timings are estimated on every
worker (the app asks for no word times).

`oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2` (Apache-2.0, a Turbo fine-tune on 13 Arabic dialects, clips up to
30 s, no timestamps) on the **CUDA worker only**. Owner decisions: Home Assistant first (console jobs, Live and dictation
only after the owner compares it with Large-v3), the Dictionary prompt is **off** for it, the original 3.2 GB checkpoint is
deleted after a successful conversion, the existing Assist AR switches automatically and **now** (68b4 A: even before the
download, Large-v3 answers meanwhile), and the one-time note is dismissed once for every device (68b3 A).

### Worker (`worker/cuda`)
Model id `large-v3-turbo-ar` (aliases `turbo-ar`, the repo id), display name "Whisper Turbo · Arabic dialects".
`POST /download` fetches the pinned revision (3.24 GB fp32, six files), checks its sha256, converts it on the CPU to
CTranslate2 float16 (1.6 GB) and deletes the source **only after a successful conversion**.
- **`download` state** gains `phase`, `code` and `elapsed_s` (additive; `status` keeps its values):

  | key | values |
  |---|---|
  | `phase` | `downloading` \| `verifying` \| `converting` while `status` is `running`; a `failed` state keeps the phase it failed in; null when idle, done or cancelled |
  | `code` | `download_failed` \| `checksum_mismatch` \| `conversion_failed` on `status: "failed"`; null otherwise |
  | `elapsed_s` | whole seconds the conversion has run (live while `converting`, final after it); null otherwise |

  `bytes == total` while `verifying`/`converting`. `error` keeps the text (`sha256 mismatch, bad files removed:
  model.safetensors` / `conversion failed: <Type>: <message>` / `the converted model is incomplete` / the download's own error).
- **What stays on disk:** `checksum_mismatch` and `download_failed` leave nothing (partials removed). `conversion_failed`
  and a **cancel while `converting` keep the verified 3.2 GB download** (only the conversion's own folders go), so the retry
  only converts. A cancel while `downloading`/`verifying` removes everything as before.
- **`POST /download/convert` `{model_id}`** ("Retry conversion"): re-checks the kept checkpoint's sha256 (`phase: verifying`),
  then converts it (`phase: converting`); never downloads. `202 {download}`; `409 {error, code: "no_source"}` when nothing is
  kept (download the model instead); `409` while another download runs; `400` without `model_id`; `403` off the allowlist.
  A model that is already present answers `202` with `status: "done"`. `POST /download` on a model whose download is
  kept resumes cheaply (the cache is reused) and then converts too.
- **`models[]` rows** (`/health`, `/api/system`, `/v1/models`) gain `promptable` (false for this row: the worker also drops
  `prompt`), `converted` (true: made on the worker) and **`convertible`** (true while a verified download is kept and only
  needs converting: the Models card's "Retry conversion" state; false once present). This row reports `engine: "whisper"`,
  `languages: ["ar"]`, `licence: "apache-2.0"`, `size_bytes` = 1.6 GB once present (3.24 GB before).
- A request for it: `language` other than `ar` -> `400 language_unsupported`; empty or `auto` -> `ar` (no detection);
  `task=translate` and `/v1/audio/translations` -> `400 task_unsupported`. Parakeet: `auto` is now accepted as `en`.

### App registry (`models.py`)
Key **`turbo-ar`**, worker id `large-v3-turbo-ar`, display "Whisper Turbo · Arabic dialects"; `ENGINE whisper`, `LANGUAGES
("ar",)`, `PROMPTABLE false`, `TRANSLATES false` (a translation runs on Large-v3), `SIZES` = 1,617,884,929 (on disk;
`TURBO_AR_DOWNLOAD_BYTES` = 3,235,581,408), `TURBO_AR_FALLBACK = "large-v3"`. Outside `MODELS` and `NAMES`, like Parakeet
(`JOB_NAMES` = `NAMES` + it). A Home Assistant listener, a **console job** (upload / record / link) and **Compare** may name it
(`check_model(..., allow_ar=True)`, see "Arabic-dialect Turbo for jobs and Compare" below); `final_model`, `live_model`, Live,
`/v1`, MCP and the Parakeet fallback never do (422 for settings / Live; `/v1` serves the default as ever). `supports(row, "turbo-ar")` is true only for a model-managing worker
whose model list has the row (listed, downloaded or not); a native Mac worker lists it once it runs the version that converts it (older ones never do, so it is false there).

### Arabic-dialect Turbo for jobs and Compare (app side)
Large-v3 stays the default; nothing changes for `turbo` / `large-v3` jobs. `POST /api/jobs`, `POST /api/jobs/from-url` and
`POST /api/jobs/{id}/compare|variants` accept `model: "turbo-ar"` (aliases `large-v3-turbo-ar`, the repo id); the same value
is valid in `DELETE /api/jobs/{id}/variants/{model}` and `POST .../variants/{model}/use`. `/v1`, MCP (`source` is not
upload / record / link) and the settings keep refusing it.

**Job creation checks** (all 422 `{error, detail?, code}` unless noted):
| case | status | `code` |
|---|---|---|
| `language: "auto"` (or omitted) | accepted: stored as `language_req: "ar"`, `language_source: "model"`, **no detection** | |
| `language: "ar"` | accepted, `language_source: "chosen"` | |
| `language: "en"` (any non-Arabic) | 422, "only reads Arabic" | `language_unsupported` |
| `task: "translate"` | 422, says translating needs Large-v3; **never a silent swap** | `task_unsupported` |
| a cloud `worker_id` | 422 (a cloud `job_default_worker` stays local, as Parakeet) | `cloud_not_allowed` |
| any worker whose list lacks the row (an older Mac or CUDA worker) | 422, "this worker doesn't offer it" | `model_unsupported` |
| listed but not downloaded | **409** (existing) | `model_not_installed` |
`retry` keeps the model (an `en` override is 422 `language_unsupported`; Auto stays Arabic by the model). There is no
listener-style fallback to Large-v3 for jobs.

**Compare:** allowed only when the original's language is `ar` (requested or detected). Otherwise **409**
`language_unsupported`; a translation original -> **409** `task_unsupported`. The variant is created without a prompt and gets
the same timestamp treatment.

**What the job records:** `model: "turbo-ar"`, `model_requested: "turbo-ar"`, `transcribed_by` "Whisper Turbo · Arabic
dialects · <machine>", `vocab_used: []`, **`vocab_skipped: "turbo_ar_no_prompt"`** when the job had a prompt or dictionary terms
(else null), `model_note` = the sentence "Whisper Turbo · Arabic dialects returns blocks of about 30 seconds, so the line
timings are estimated from the punctuation inside each block", and a new derived boolean **`timestamps_approximate`** on every
job (`true` iff `model == "turbo-ar"`, so it follows the main transcript when a variant is used). The worker receives
`prompt=""` and `language=ar`; word timestamps are never requested.

**Line timings.** The model returns contiguous blocks of about 30 s (valid times, several sentences each). The app cuts each
block on `. ؟ ? ! ، :` (only before whitespace, so `3.5` and `12:30` stay whole) and newlines, spreads the block's
`[start, end]` over the pieces in proportion to their characters (outer bounds exact, pieces contiguous), merges pieces
shorter than 0.5 s into a neighbour and keeps `end > start`. Implemented in `ar_timing.py`; the chunking (900 s) is unchanged.

### Models card (what the app proxies)

Model fields the app forwards from the worker to the Models card.

- `GET /api/workers` rows: `models[]` carry the worker's `languages`, `licence`, `promptable`, `converted`, `convertible`
  verbatim (with the existing `present`, `loaded`, `size_bytes`, `engine`, `need_mb`, remove fields), and each worker row gains
  **`download`**: the worker's own download state above (`status`, `model_id`, `bytes`, `total`, `error`, `phase`, `code`,
  `elapsed_s`, ...), verbatim from its last probe, or null. `/api/system` `worker.download` carries the default worker's.
- `POST /api/workers/{id}/download {model_id}` and `POST /api/workers/{id}/download/cancel` are unchanged and pass the new
  fields through.
- **`POST /api/workers/{id}/download/convert {model_id}`** (new, 202): the worker's "Retry conversion". `422` without
  `model_id`; `409` with the worker's text when there is nothing kept to convert, another download runs, or the worker is not
  a model-managing worker (our GPU worker or a Mac native worker; a plain server is `409`); `404` unknown worker; cloud workers `409/not applicable` as for download.
- Card states from `download` + the row: not downloaded (`present: false`, `convertible: false`, no running download) ·
  downloading (`status running`, `phase downloading`, step 1 of 2) · converting (`phase converting`, `elapsed_s`, step 2 of 2,
  Cancel) · verifying (`phase verifying`) · ready (`present`) · **conversion failed** (`status failed`, `code
  conversion_failed`, `convertible: true`: Retry conversion) · **checksum mismatch** (`code checksum_mismatch`: Retry
  download) · **download failed** (`code download_failed`: Retry download) · cancelled while converting (`status cancelled`,
  `convertible: true`: Retry conversion, no red box).

### Listeners

Fixed listener languages for Home Assistant listeners.

- `language` of a **speech-to-text** listener is `en` | `ar`: **`auto` is a 422 `bad_language`** on create and edit (the
  same 422 shape as every listener refusal, kept for consistency). A stored `auto` row is set to its model's language once
  at start-up (`turbo-ar` or `large-v3` -> `ar`, otherwise `en`) and logged.
- `model: "turbo-ar"` (alias `large-v3-turbo-ar`, the repo id) needs `engine: "whisper"` and `language: "ar"` (422
  `bad_language` otherwise, also when an edit changes only one of the two: send both). The form may save it before the model is downloaded.
- **Fallback while not downloaded (68b4 A).** A `turbo-ar` listener whose worker lists the row but has not downloaded it is
  answered by Large-v3 with `language ar`, and **the Dictionary applies again while Large-v3 answers**. The reply is
  tagged: Recent `model: "large-v3"`, `model_requested: "turbo-ar"`, **`fallback_reason: "not_downloaded"`**, and the log line gains
  `fallback=not_downloaded`. A worker that never lists the row (a plain server, a Mac or CUDA worker from before #68) keeps
  answering `engine_unavailable`: no silent other model. Once the model is present the listener uses it by itself.
- **`engine_state`** of a `turbo-ar` listener: `{ready, reason, fallback_ready}`; `reason` is `not_downloaded` (listed, not on disk:
  the listener keeps listening and Large-v3 answers: the 68b4 strip / 68b5 card text), `addon_missing` (a model-managing worker, Mac included, that lists
  no such row), `not_supported` (a plain or cloud worker), `offline`, or null when ready. `fallback_ready` is false
  only when Large-v3 is known not to be installed (then the listener errors `model_missing`). Other Whisper listeners: null.
- **Presets.** `assist_ar` is `{engine: "whisper", model: "turbo-ar", language: "ar"}`; **`GET /api/wyoming` `presets[].model` is
  `large-v3` when the default worker does not list it** (a cloud worker, or a Mac or CUDA worker from before #68). Picking Arabic
  on a new listener defaults to `turbo-ar` in the form (the backend default model for an omitted `model` is still `turbo`).
- **One-time switch of the existing Assist AR.** When any probe lists `large-v3-turbo-ar` on a worker (**present or not**), every
  `stt` listener with `engine whisper`, `language ar`, `model large-v3` that this worker serves (its `worker_id`, else the default
  worker) is set to `turbo-ar` and restarted. A worker that never lists the row never triggers it; a Mac that lists it switches like the CUDA
  worker (owner, 19 Nov). It runs **once**: the first time it finishes it stores `wyoming_ar_switch` and never repeats, so a listener the owner puts
  back on Large-v3 stays there. With listeners on other workers still waiting nothing is stored yet; with no such listener it
  stores an empty switch.
- `GET /api/wyoming` gains **`ar_switch`**: `{at, listener_ids: [...], worker_id, seen}` once the switch ran, else `null`
  (`listener_ids` empty = nothing moved: show no note). **`seen`** is the server-side "Got it".
- **`POST /api/wyoming/ar-switch/seen`** (new): marks the note dismissed for every device; `200` with the updated `ar_switch`
  (idempotent), `404 {code: "not_found"}` when no switch ever ran. Same origin check as the other writes.
- **`recent[]`** entries gain **`language_hint`** (Home Assistant's `transcribe` language reduced to its base code, `en`, `ar`, `fr`...;
  null when none or not 2-3 letters) and **`language_mismatch`** (true when a hint came and differs from the listener's fixed
  language). The listener's language always wins. The `wyoming done` log line gains `language=`, `language_hint=`, `hint_mismatch`.
- **Far-field enhancement (#70)** - on by default for every speech-to-text listener, no per-listener setting. After the audio is
  decoded to 16 kHz mono and **once** per utterance (before Parakeet, its fallback, Large-v3 or turbo-ar) the app removes DC
  and hum (high-pass 60-100 Hz), measures the speech on 50 ms frames and raises it with one uniform gain to about -23 dBFS (cap
  +24 dB, peak held under -1 dBFS). The engine hears the enhanced audio; the filler / prompt-echo rules use the **raw** level; **History
  stores the raw audio**. The near-silent guard (speech under -56.5 dBFS, under 0.25 s of speech, or SNR under 6 dB) applies no
  gain; noise-only audio is answered `silent` without a worker call, and a quiet command that the old -44 dBFS 1-s gate would
  drop now reaches the worker. A noisy room is never refused. An optional spectral noise gate (STFT 512/256, -10 dB floor, only
  when the SNR is 3-25 dB) is off by default.
  - **Switch**: env `WYOMING_ENHANCE=1|0` (default 1) and `WYOMING_DENOISE=1|0` (default 0) seed the behaviour; the hidden runtime
    settings `wyoming_enhance` / `wyoming_denoise` (`PUT /api/settings`, boolean, `422` on null) win when set and apply to the next
    utterance without a restart. They are not seeded and `GET /api/settings` returns them only once one was stored. With
    enhancement off the listeners behave exactly as before (including the -44 dBFS gate).
  - **Switch, visible (clean-up batch):** `GET /api/wyoming` returns `farfield: {enhance, from}`: the value the listeners use now
    (`from: "saved"` when `wyoming_enhance` is stored, else `"default"` = `WYOMING_ENHANCE`). The Home Assistant card's one global switch
    ("Hear quiet commands from across the room", shown when a speech-to-text listener exists) writes `PUT /api/settings {wyoming_enhance}`; it
    applies to the next utterance with no restart and emits the `wyoming` change topic. `GET /api/settings` is unchanged. `wyoming_denoise`
    stays hidden. A Recent row recorded with the boost off (`level.reason: "off"`) shows a muted "boost off" tag.
  - **Whisper's no-speech check** (Whisper answers only; Parakeet is unchanged): the app passes the worker's per-segment `no_speech_prob`
    and `avg_logprob` through (additive; a worker that does not send them changes nothing). On a clip boosted by 6 dB or more, segments with
    `no_speech_prob` above NSP and `avg_logprob` below ALP (thresholds in `utterance.py`) are dropped, the classic hallucination on TV, music and room
    noise; nothing left = an empty, `silent` answer and `level.dropped: "no_speech"`. The `wyoming done` line gains ` dropped=no_speech`.
  - **`recent[]`** entries gain **`level`**: `{in_dbfs, peak_dbfs, noise_dbfs, snr_db, gain_db, denoise_db, reason, limited, ms}`, numbers
    only (`null` where nothing was measured, e.g. `snr_db` when the pauses are digital silence). `in_dbfs` is the speech level of
    the raw audio, `gain_db` what was added, `denoise_db` how much the background dropped (0 = gate not run), `reason`
    `boost` | `ok` (loud enough, or a flat level above the old gate: untouched) | `too_quiet` (speech under -56.5 dBFS) | `short` (under
    0.25 s of speech) | `low_snr` (under 6 dB over the background) | `not_speech` (the speech frames do not look like speech: under 100 ms of contiguous speech, under 20% of their energy in 300-8000 Hz (a knock, a
    thump), or a flat spectrum (flatness 0.40 or more: a hiss burst, a click train, a slam)) | `steady` (a flat tone or hiss with no speech-like level
    movement, under the old gate) | `off` (switch off) | `error` (the step failed; the raw audio ran). Every reason except `boost`/`ok` applied no gain; the engine
    still answers `silent` without a worker call unless a raw 1-s window reaches the old -44 dBFS gate. `in_dbfs` is the level before any denoise,
    `dropped` `"no_speech"` when Whisper's own check removed segments of a clip the step boosted by 6 dB or more (see below; otherwise null), `limited` true when the peak ceiling, not the target, held the gain, `ms` the enhancement time in milliseconds (one decimal;
    null when off). `GET /api/wyoming` and `GET /api/wyoming/listeners/{id}` return it in `recent[].level`. The `wyoming done` log line gains
    `in_dbfs= peak_dbfs= snr_db= gain_db= denoise_db= enh_ms= enh=<reason>` (`enh=off` or `enh=error` alone when off or failed). Never audio or text.
- `info` for a `turbo-ar` listener: model name "Whisper Turbo · Arabic dialects", languages `["ar"]`.

### Worker side: `PARAKEET_PROVIDER=auto` (CUDA worker)
`PARAKEET_PROVIDER` takes `cuda` | `cpu` | `auto`; the worker's compose default is now **`auto`** (`cuda` and `cpu`
behave exactly as before). Under `auto` a transcription of the Parakeet model picks its session by the clip's length
(read from the container header, no decode):
- length <= `PARAKEET_CPU_MAX_S` (default 30 s, a voice command) -> a **CPU int8** session: no VRAM, no `nvidia-smi`,
  no eviction (a resident Turbo stays loaded), its own lock (never waits for a Whisper chunk) and its own cache slot.
- longer, or a length the header cannot give -> the **GPU fp32** session through the normal VRAM plan
  (`need_mb` 3,800, `need_mb_long` 5,450 above 120 s, `507 vram_insufficient` with `detail: "parakeet_long_audio"`).
The two sessions are independent: either can be resident without the other. The CPU copy follows the **`whisper`**
idle timer (MI) like every speech model. The model id in the response (`model`) is always the public
`parakeet-tdt-0.6b-v2`, whichever session served it.

The Parakeet row of `/health` `models[]` (and `/api/system`) gains, additively:
```
provider: "cuda" | "cpu" | "auto";
need_mb_long: 5450;          // VRAM a clip longer than long_audio_s needs (the GPU session)
long_audio_s: 120;           // where "long" starts for need_mb_long
cpu_max_audio_s: 30 | null;  // auto only: clips up to this many seconds run on the CPU copy; null otherwise
```
`need_mb` stays the 3,800 MB GPU load figure. `loaded` is true while either session is resident, and `DELETE`/unload
act on both (a resident CPU copy blocks the remove with `in_use`). `POST /download` under `auto` fetches **both**
file sets (int8 + fp32, 3.17 GB, +0.66 GB over `cuda`) and the VAD at a pinned repo revision, then checks the sha256
of every large file; a mismatch fails the download (`error: "sha256 mismatch, bad files removed: <files>"`) and deletes
only the mismatching files (the good set stays, the next download refetches just those). `present` needs both sets under `auto`, so a worker that only has the fp32 set reads `present: false`
until the int8 set is downloaded.

### Worker rows read (additive keys, forwarded verbatim; absent on an older worker)
`need_mb_long`, `long_audio_s`, `cpu_max_audio_s` on the Parakeet `models[]` row.

## Language detection

How the spoken language is detected when `language=auto`.

- With `language=auto` (also when omitted on `/v1`, `/openai/v1` and MCP), the app detects **once per job** before chunking. It uses ~30 s starting
  just before the first speech (leading silence is skipped by RMS), **without the prompt**. Every chunk then runs with that language fixed, and the
  Arabic lead-in rule applies when the result is `ar` and the prompt is Latin-only.
- Native worker `POST /detect` (float32 16 kHz PCM, ≤ 30 s used) → `{language, probability, top:[{language, probability}]}`, the same call
  mlx_whisper's transcribe uses. OpenAI-compatible workers: the window is transcribed with `verbose_json` and no prompt, and `language` is read from it.
  **BUG-10:** the CUDA worker's `verbose_json` also carries `language_probability` and `language_probs` (top 5,
  `{code: p}`, empty for an explicit language). Auto detection votes over up to 3 windows per lane (both channels of a
  call), counts only `ar` and `en`, and falls back to the Settings `default_language` when unsure (Auto too: each chunk
  detects for itself). **BUG-11:** a worker 507 is `WorkerVramInsufficient{need_mb, free_mb, holders}`: GPU sharing
  frees what it may, the call is retried once, then the job goes back to the queue (error = the GPU note: numbers,
  holders, what to do) with a back-off up to ~5 min, then fails with that note. The `/api/workers` rows gain
  `available` / `reason` (`not_this_platform` for the builtin "This Mac" on a non-Mac host).
- If detection fails or `probability < 0.5`, the app falls back to the Settings `default_language`; with `default_language`
  `auto` too, each chunk (and Live) detects for itself but is **restricted to `ar`/`en`** using the worker's
  `language_probs` — `id`/`de` and friends never get through. The job then carries `language_confidence: "unsure"`
  (otherwise `null`) so the UI can say "Detected … · unsure".
- `Job.language` = the detected code; `Job.language_source: "detected" | "chosen"` (UI: "Arabic (auto-detected)").

## Call recording, two channels

How call recordings keep your microphone and the other side on separate channels.

- The browser records a **stereo** webm/opus: **L = mic ("You")**, **R = system audio ("Others")**. Upload with `POST /api/jobs` and the field `channels=2`
  (plus `source=record`). A normal upload has `channels=1` (the default).
- The backend splits L and R with ffmpeg in the container, then runs the same pipeline on each channel: detect-first language (2a), chunking, the chosen worker.
  It merges the segments by `start` and drops near-silent channel stretches (RMS gate) so silence on one side doesn't produce hallucinations.
  Progress covers both channels.
- `Segment` gains `speaker: "you" | "others" | null`. `Job` gains `channels: 1 | 2`.
- Exports: txt with timestamps → `[MM:SS] You: text`; plain txt → `You: text` at each speaker change; srt/vtt → cue text prefixed with `You: ` / `Others: `; json → `speaker`.
- Documents: the transcript in the user message uses `[MM:SS] You: …` lines when `channels=2`. The default prompt's "No speaker labels" rule becomes:
  "If lines carry `You:` / `Others:`, `You` is the recording's owner and `Others` the other participants (possibly several people): attribute statements, decisions
  and action-item owners accordingly; otherwise use no speaker labels." This applies to both documents.

## Live transcription

Live transcription while recording.

- Settings gain `live_default: false` (default) and `live_latency: "faster" | "balanced" | "accurate"` (default `balanced`; target ~3 / ~5 / ~8 s).
- The browser keeps recording exactly as now (MediaRecorder → final upload). **In addition**, when Live is on, an AudioWorklet taps the mixed graph, resamples each channel to 16 kHz mono float32, and every step (faster 2.5 s, balanced 4 s, accurate 6 s) sends the last window (step + 2 s overlap, cut back to the nearest pause where possible) to:
  - `POST /api/live/sessions` `{channels: 1|2, language: "auto"|code, prompt, worker_id?}` → `{session_id, gain_db, quiet}`
  - `POST /api/live/sessions/{id}/audio?channel=L|R&t0=<sec>` body = raw f32le PCM → `{segments:[{start,end,text,speaker,final:boolean}], language, gain_db, quiet}`. Absolute times; overlap de-duplication is done server-side, and `final:false` marks the trailing in-progress line. `gain_db`/`quiet` describe the session's locked quiet boost (P3.8 S2, see "Quiet boost"); both are in every audio response, so the client needs no extra call.
  - `DELETE /api/live/sessions/{id}` at Stop or Discard.
  - `POST /api/live/sessions/{id}/translate` `{text, source?}` (#96 subtitles, preview only, never saved) → `200 {text, target:"en", source, model, engine, skipped}`: the line in English by the **Translate with** text model (same validation, vocabulary and `skipped:true` for `source:"en"` as `/v1/text/translate`; never falls back to the cloud). The first call holds the text model for the session (loaded once; Whisper is never released for it); Stop, Discard or expiry unloads it. Errors: `404 {"reason":"not_found"}`; `409 {"error":"No text model is configured…"}` (none usable); `409 {"reason":"subtitles_off","error":<why>}` after the session's one 507 made room for transcription (the hold is dropped, "not enough GPU memory for the text model."); `422` text empty / unsupported source; `413` over 20000 characters; `502 {"error":"Couldn't translate — …"}`.
- The server detects the language on the first ~10 s of speech when auto (no prompt; same rule as 2a, including the Arabic lead-in), then fixes it for the session. Live sends to the chosen worker with **priority over queued batch jobs** for that slice, but never preempts a running batch chunk: if the worker is busy with a batch job, it returns `409 {"reason":"busy"}` and the UI shows "Live is paused while another job transcribes; recording continues". Offline → `503`.
- Filler and silence filters apply to live segments too (mic-island gate on L).
- Marks: the client keeps `[{t: sec, note: string}]` and sends them with the final upload: `POST /api/jobs` field `marks` (JSON). `Job.marks: {t, note}[]`. `PATCH /api/jobs/{id}` `{marks}` edits them later. Exports: txt-with-timestamps adds `[mm:ss] ⚑ note` lines, srt/vtt add a cue `⚑ note`, json includes `marks`. Documents: the user message interleaves `[MARK mm:ss] note` lines in time order; the default prompts treat them as owner-flagged important moments (highlight; action item or decision when it reads like one). The owner approves the wording diff.
- **Backend details (built 2026-10-22):**
  - `POST /api/live/sessions` → `201 {session_id, language, worker_id, model, gain_db, quiet}` (`language` = null until detected when auto; `model` = the key used: the session's `model`, else `live_model`, default `turbo`; `gain_db` = 0 and `quiet` = null at creation — the boost is measured after 5 s of speech, see "Quiet boost"; `409 {"reason":"model_missing"}` when the worker does not have that model installed, the error naming it). `worker_id` must be an enabled worker (else 422); none = the default. `503 {"reason":"offline"}` if the worker is offline / model missing / auth failed; `429 {"reason":"too_many"}` above 8 open sessions.
  - Audio: body ≤ 30 s (`413 too_large`), a multiple of 4 bytes with finite samples (`422 invalid`); `t0` required, ≥ 0; `channel=R` only on a 2-channel session (422). Errors are `{"reason", "error"}` with reason `busy` (409: a batch chunk is on the worker, or the worker itself said busy), `offline` (503), `not_found` (404: unknown, closed or expired; create a new session), `invalid`, `too_large`, `error` (502).
  - **The response is a delta:** the segments that became final with this window plus the current trailing segment (`final:false`, at most one per channel). The previous `final:false` line is either re-sent as final (when this window starts after it, so it can't be re-heard) or replaced by this window's rendering. Times are absolute seconds; starts are monotonic per channel; `speaker` is `you`/`others` on 2-channel sessions, else null.
  - De-dup: a segment ending inside final time (±0.3 s) is dropped; one that starts inside it loses the words repeating the end of the final text (match by words ending the old text and starting the new one; a 1-word match when the time overlap is ~1 word), or is dropped when it re-renders a final line (similarity ≥ 0.75) or is ≥ 80 % old time with no recognisable new words.
  - Language (auto): detection runs on the speech collected so far (1-s stretches with RMS ≥ 0.01, without the prompt), provisionally from 2 s, and is fixed once 10 s of speech are in (p ≥ 0.5). Before the first detection the prompt is not sent (Auto + a Latin-only prompt translates); with a detected or chosen `ar`, the Arabic lead-in applies. If still unsure at 10 s: no more detection, Whisper auto-detects per window and the prompt is used as given (as batch per chunk).
  - Filters: a silent window (every 1-s RMS below the gate) is not sent; L on calls sends only voiced islands (threshold from the mic's last 10 min); filler rules apply with no chunk-end rule (every window "ends", so that rule would drop real "Thanks everyone" lines); the call rule applies on 2-channel sessions.
  - Expiry: no audio for 2 min → the session is gone (404) and its temp files are removed (swept every 15 s).
  - Warm model: while a session is open on a native worker or a model-managing GPU worker, its idle unload is held at ≥ 3 min (above the expiry), so the model stays loaded between windows even with `model_idle_unload_min: 0`; the setting is pushed back when the worker's last session ends.
- **Marks, backend details:** at most 500, `t` seconds ≥ 0, `note` ≤ 500 characters (whitespace collapsed to one line; empty allowed). Stored sorted by `t`; invalid → 422. `PATCH /api/jobs/{id}` `{"marks": [...]}` replaces them and returns the Job. Retry copies them. A mark goes after the segments that start at or before it. Plain txt has no marks; srt/vtt mark cues last 2 s (`⚑` alone when there is no note); MCP `get_transcript` timestamps/srt/vtt include them. Documents: `[MARK MM:SS] note` lines (just `[MARK MM:SS]` without a note); a long translation's part gets the marks from its first segment up to the next part's first segment.
- **Prompts:** `GET /api/prompts` items gain `default_changed: bool` and `default_text` (the new default, only when `default_changed`). `default_changed` = the owner's edited text is in use and the shipped default changed since that edit was saved (hash stored with each save; edits saved before tracking count as made against the default current at first boot). `POST /api/prompts/{kind}/reset` = "Use new default".

## Local model choice, A/B compare, fresh-Mac setup

Model keys, per-job model choice, A/B compare and first-run setup on a Mac.

- **Model keys:** `turbo` (`mlx-community/whisper-large-v3-turbo`) and `large-v3` (`mlx-community/whisper-large-v3-mlx`, `weights.npz`, 3.08 GB; mlx_whisper's `load_model` reads `weights.safetensors`, else `weights.npz`). Inputs also accept the model's name (`large-v3-turbo`) or the repo id.
- **Settings:** `final_model` and `live_model`, `turbo` | `large-v3` (default `turbo`).
- **Jobs:** `POST /api/jobs` field `model` (none = `final_model`; unknown = 422; `409` when the target native worker reports it isn't downloaded). `Job.model` (used; for openai_compatible workers, that worker's configured model), `Job.model_requested`, `Job.model_note` (how a translation was served — e.g. "large-v3-turbo can't translate — translated with large-v3", "translated with <text model>", "already English"; null otherwise), and `Job.transcribed_by` = "Whisper large-v3 · Apple M5 Max (MLX)" (the documents' machine label). Retry keeps the model. `/v1`: `model` large-v3-turbo / large-v3 / turbo picks it, anything else (`whisper-1`) = `final_model`; `/v1/models` lists `large-v3-turbo`, `large-v3`, `parakeet-tdt-0.6b-v2`, `cohere-transcribe-2` and `large-v3-turbo-ar` (see "Parakeet routing"). MCP `transcribe(model=turbo|large-v3)`.
- **Live:** `POST /api/live/sessions` `{model?}` (none = `live_model`), echoed as `model`; `409 {"reason":"model_missing"}` when not downloaded.
- **Worker:** X-Options `model` (repo id or short name) on `/transcribe` and `/detect`; up to 2 models loaded (LRU), idle unload per model; `POST /unload {model?}`. Unknown model → 400; the default model missing → `503 model_not_found` (worker can't work); another model missing → `404 model_not_installed` (that job fails with "large-v3 isn't downloaded on This Mac; download it in System → Models, then retry"; the worker stays ready). `/health` adds `models: [{id, name, path, present, loaded, size_bytes, default, downloadable}]`, `loaded_models`, `models_root`, `models_root_kind` (`lmstudio` | `app` | `custom`). Models live in `~/.lmstudio/models/<repo>` when `~/.lmstudio` exists, else `~/Library/Application Support/Whisper ASR/models/<repo>`. The download allowlist is both repos; download = `POST /api/workers/{id}/download {model_id}`.
- **App health:** `worker.models: [{key, model_id, name, size_bytes, installed, loaded, download, live_delay_sec}]` (`download` = the worker's download state when it is for that model; `live_delay_sec` = the current Live speed step + the measured window round trip for that model since app start, null until measured), `worker.models_dir`, `worker.lmstudio`, `worker.setup: "ready" | "missing"`, top-level `error: "worker_not_setup"` (when offline and setup missing) and `setup_detail {status, file_status, reason, env, checked_at, ever_answered, steps}`. The builtin worker row shows `status: "not_set_up"` then. `GET /api/workers/{id}/models` (native) = installed repo ids + `detail`.
- **Variants (A/B):**
  - `POST /api/jobs/{id}/variants {model}` (alias `/compare`) → `202` Variant. Needs a done job with its audio (409), not the main transcript's model (409), downloaded (409), not already running (409). Runs as a hidden job (same queue, gate, chunking, filters) with the parent's language fixed, prompt, channels and worker; hidden from `/api/jobs`, stats and the speed median.
  - `GET /api/jobs/{id}/variants` → `{job_id, main: {model, transcribed_by, speed_x, processing_sec, audio_sec, language, segment_count, is_original}, variants: [Variant], runs: [...]}`. **Variant** = `{model, status: queued|running|done|failed|cancelled, progress, eta_sec, processing_sec, speed_x, error}`; done ones add `segments` (kept), `source` (`compare` | `previous`), `is_original`, `language`, `audio_sec`, `transcribed_by`, `segment_count`, `diff: {words_main, words_variant, diff_pct, changed_words, names_changed, names: [{t, main, variant}] (≤ 20), changes: [{t, main, variant}] (≤ 500)}` ("names" = changed spans with a capitalised or rare token).
  - `POST /api/jobs/{id}/variants/{model}/use` → the Job (+ `previous_model`, `refilter`): the variant becomes the main transcript, the previous main one is kept as a variant (`source: previous`), the current filters are re-applied. 409 while that variant is still running.
  - `DELETE /api/jobs/{id}/variants/{model}` → 204 (cancels a run, or removes a variant). The original transcript is never deleted (409); a compare never overwrites it either (409).
- **Fresh-Mac setup:** `make setup-worker` (`worker/setup.sh setup`, `DRY_RUN=1` to preview): checks Apple Silicon, reuses `~/whisper-env` if present, else creates `.worker-env/` (was `run/worker-env`) with the newest Python ≥ 3.10 on PATH (mlx 0.32 needs 3.10+; macOS's python3 is 3.9) and pip-installs `mlx-whisper huggingface_hub` into it only. `make uninstall-worker` removes `.worker-env/` (never `~/whisper-env`). `make up` checks the env, starts the worker only if usable, else prints the steps. Status file `run/worker-setup.json {status, env, reason, checked_at}`, read by the app at `/host-run/worker-setup.json` (compose mounts `./run` read-only). The app reports setup `missing` when the file says so or no worker has ever answered.
- **Setup mode (decision 27):** `SETUP_MODE=full|app-only` in `.env` (passed to the app via `env_file`), set by `make up`. With no usable env and no mode, an interactive `make up` asks [1] App + local GPU worker (offers `make setup-worker`, Y/n) or [2] App only. A non-interactive run prints the steps and remembers nothing. `make up MODE=app-only|full` skips the question, and `make setup-worker` sets `full`. In app-only mode `make up` starts no supervisor and writes `run/worker-setup.json {"status": "app-only"}`. The app (env or file) then reports `setup_detail.status: "app-only"` (plus `setup_detail.mode`) and `worker.setup: "app-only"`, never `worker_not_setup`. The builtin row is `status: "not_set_up"`, `error: null`, `status_note: "app-only mode"`. Health is `healthy` with `error: null` when another worker is ready (`workers_ready > 0`), else `worker_offline`. There is no CPU worker (decision 28). **Frontend difference:** `types.ts` has `setup: "ready" | "missing"` and no `status_note`. The UI currently treats `"app-only"` as not missing, and shows "not set up" without "(app-only mode)" until it reads `status_note`.
- **Worker from before P3.7** (its `/health` has no `models`): it ignores X-Options `model`, so the app treats every model except that worker's own as not downloaded (409 on `POST /api/jobs`, `/variants`, live sessions) instead of silently transcribing with Turbo. Restart the worker (`make restart`) after deploying P3.7.
- **Differences from the frontend shapes (`web/src/api/types.ts`, `web/mock/server.ts`), all additive except the last two:**
  - `GET /variants` also returns `main` and `runs`; done variants add `diff`, `source`, `is_original`, `language`, `transcribed_by`, `segment_count`. `POST /variants` returns the Variant plus `run_id` and `job_id`.
  - `health.worker.models[]` adds `name` and `loaded`. `size_bytes` is the size on disk when installed (folder incl. `.cache`), else the download size (never null, also while offline).
  - `POST /api/workers/{id}/download` for a model that is already present answers `202 {download: {status: "done", …}}` without downloading.
  - `Job.model` is `null` for jobs transcribed before P3.7 (all of them used Turbo); variants treat them as `turbo`.
  - **Use keeps the old transcript:** the mock drops the previous main transcript on `…/use`; the backend keeps it as a variant (`source: "previous"`), so it shows up again in `GET /variants` with a diff.
  - **The original can't be discarded:** after a swap, the Compare page's "Keep A" (= `DELETE /variants/{B}`) returns `409` when B is the original transcript. Use it again instead.
- **Measured (2026-10-22, M5 Max, test worker; QA copies, deleted):**

  | File | Turbo | Large-v3 | Words differing |
  |---|---|---|---|
  | NR1 (14:21, ar) | 19.9× / 46 s wall | 13.0× / 69 s wall | 56.2% |
  | NR2 (26:15, ar) | 29.3× / 56 s wall | 12.3× / 139 s wall | 56.6% |
  | Call (17:34, 2 ch, en) | 49.1× / 34 s wall | 24.1× / 48 s wall | 13.6% |

  Much of the Arabic difference is spelling (e.g. Turbo "الريكوستر / الابروفر" vs Large-v3 "الـ Requestor / الـ Approver"). On NR2, Turbo's first ~30 s came out as an English translation, while Large-v3 kept Arabic ("بده access على godata"). Live window round trip (median / p90): Turbo 0.20 / 0.49 s at a 4 s step (6 s window) and 0.22 / 0.71 s at a 6 s step (8 s window). Large-v3: 0.50 / 0.62 s and 0.58 / 0.77 s.

## This machine: host helper and no speech on mic

The host helper and the "No speech on your mic" rule for call recordings.

- **Host helper (decision 29):** `worker/host-helper.sh`, a POSIX `sh` script (no Python, no installs). `make up` starts it in the background in both setup modes (pidfile `run/helper.pid`, log `run/helper/helper.log`; idempotent) and `make down` stops it. It polls `run/helper/requests/*.json` about once a second and writes:
  - `run/helper/alive`: heartbeat, epoch seconds (every poll); `run/helper/worker.state`: `running` | `stopped` (is `run/worker.pid` alive, every poll).
  - `run/helper/host.json`: the `detect` result, refreshed at helper start and after every action.
  - `run/helper/status/<id>.json` and `run/helper/logs/<id>.log` per action (the newest 30 are kept).
  - The app writes requests through a separate rw bind mount (`./run/helper/requests:/host-helper/requests`); `./run` stays read-only at `/host-run`.
  - Allowlist: `detect`, `setup`, `start`, `stop`, `restart`, `uninstall`, `cancel`, `start_gpu`, `stop_gpu`, `restart_gpu`. Anything else is rejected (status `failed`, "rejected: …"). Ids match `^[a-z0-9-]{8,40}$` and must equal the file name. Request content is never evaluated; requests over 4 KB and symlinks are ignored. One action runs at a time; a second one fails with "another action is running".
  - The helper reuses `worker/setup.sh` (`check-python`, `create-env`, `install`, `use-existing`, `worker-start`, `worker-stop`, `uninstall`, `info`); the Makefile's `worker-start` / `worker-stop` / `setup-worker` call the same functions.
- **Paths:** `.worker-env/` replaces `run/worker-env` from the earlier P3.7 build (nothing was ever created there on the owner's Mac). The worker runs with `.worker-env/` when it exists, else `~/whisper-env` (`sh worker/setup.sh python`).
- **Setup (`setup`):** steps `check_python` "Checking Python", `create_env` "Creating environment", `install` "Installing mlx-whisper", `start_worker` "Starting worker". It creates `.worker-env/` in the app folder (git-ignored) and installs `mlx-whisper huggingface_hub` there. With `{"reuse_env": true}` and a working `~/whisper-env`, it uses that env instead (`create_env` / `install` are marked done without work). When done: `SETUP_MODE=full` in `.env`, worker status file `ready`, worker started; the app then enables the builtin "This Mac" worker and makes it the default if the current default worker isn't ready. Cancel kills the running step (and stops a worker it was starting); cancel or a failed step removes a `.worker-env/` that this action created. An action still `running` when the helper restarts is marked `failed` ("interrupted (the host helper restarted)").
- **Uninstall (`uninstall`):** steps `stop_worker`, `remove_env`. Removes only `.worker-env/` (never `~/whisper-env`, never LM Studio models) and the registration: the app disables "This Mac" (moving the default to another enabled worker first; if there is none, This Mac stays the default and shows `not_set_up`).
- **`start` / `stop`:** one step each (`start_worker`, `stop_worker`), the same logic as `make worker-start` / `worker-stop`. **`detect`:** one step `detect`. **`start_gpu`** (Linux + NVIDIA): `failed`, error `"not built yet (P7)"`.
- **Restart / Stop the local worker (A76, clean-up batch).** `POST /api/host/actions` accepts three more actions: `stop_gpu` (steps `["stop_gpu"]`: `docker compose -f worker/cuda/docker-compose.yaml stop` only; the container and its models stay, never `down`, never `-v`), `restart_gpu` (steps `["stop_gpu","start_gpu"]`: stop, then start with a forced recreate, which re-reads `.env` and the bind-mounted code) and `restart` (the Mac's native worker: steps `["stop_worker","start_worker"]`; `stop` already existed). `stop_gpu` / `restart_gpu` are Linux only and `restart` is Mac only: otherwise `422 "not available on this machine"`. All of them: `503` helper offline, `409` another action running, and `409 {code: "jobs_running"}` while a job is running on that worker (the local CUDA row on Linux, the builtin This Mac row on the Mac; applies to `stop` too). The body may carry `force: true` (only for `stop`, `restart`, `stop_gpu`, `restart_gpu`; `422` otherwise) to stop anyway ("Stop anyway" in the console). `restart_gpu` re-registers the CUDA row when done, like `start_gpu`. **`restart_gpu` re-creates the CUDA container** (`up -d --force-recreate`): everything the worker keeps only in the container is lost (models held in GPU memory, jobs and downloads in flight, in-memory state); the downloaded models (`MODELS_DIR`) and data (`DATA_DIR`) are bind mounts on the host and stay, as does the code (bind-mounted too). The console asks before a Linux restart and says so. `jobs_running` counts running jobs, Live sessions and dictation-preview sessions on that worker, and while a stop / restart is queued or running the job queue holds new jobs back (the same hold as a Wyoming network apply, capped at 20 min), so none starts between the check and the stop. The helper itself only accepts `stop_gpu` / `restart_gpu` on Linux and `restart` on a Mac. While the container runs but its row is not registered yet, the Linux state reads `setting_up` ("starting · registering"), not `error`. A stop leaves the row enabled; routing follows the existing "default is offline" rule, and Home Assistant speech-to-text on that worker waits until it starts again.
- **Linux `worker`** in `GET /api/host` now describes the local CUDA worker (the row `kind=openai_compatible` with `url = GPU_WORKER_URL`), not the Mac-only builtin row (which is disabled on Linux): `ready` (the row is enabled and answers; `worker_id` = that row), `error` (the container runs but does not answer, or the last `start_gpu` / `restart_gpu` / `stop_gpu` failed), `stopped` (the container exists, not running), `not_set_up` (no container, no row), `setting_up` (`start_gpu` / `restart_gpu` / `stop_gpu` queued or running; detail "starting / restarting / stopping the GPU worker"). The container state comes from the helper: `run/helper/gpu.state` = `running | exited | absent` (`docker inspect` of `${WORKER_NAME:-whisper-asr-api}`, Linux only, refreshed at most every 5 s), read by the app like `worker.state`. A missing file with an enabled row reads as `stopped`.
- **`GET /api/settings`** gains read-only `app_published: "local" | "network"`: `network` when `APP_BIND` (the container env, from `.env`) is not a loopback address, or when the HTTPS proxy (`app-tls`) is running (the helper writes `run/helper/tls.state` = `on | off` every 5 s; the proxy is published on every interface). Not writable. The console shows a banner in System → Storage & access and a header pill "Open on the network · no password" only while `app_published = "network"` and `access_password_set = false`.

```ts
interface HostInfo {               // GET /api/host
  helper: { online: boolean; last_seen: string | null };   // online = heartbeat < 5 s old; last_seen ISO
  os: string | null;               // "macOS 27.0" | "Ubuntu 24.04.1 LTS"
  chip: string | null;             // "Apple M5 Max"
  memory_bytes: number | null;
  platform: "darwin" | "linux" | "unknown";   // "unknown" until the helper has run once
  lmstudio: { found: boolean; path: string | null };
  models: HealthModel[];           // same objects as health.worker.models; from the worker when it is online,
                                   // else from the helper's scan of the models folder (installed = folder present)
  existing_env: { path: string; ok: boolean } | null;    // ~/whisper-env (ok = mlx_whisper imports)
  gpu: { vendor: "nvidia"; name: string; docker_gpu: boolean } | null;   // Linux + nvidia-smi only
  mode: "full" | "app-only";
  worker: { state: "ready" | "not_set_up" | "setting_up" | "stopped" | "error"; detail: string | null;
            worker_id: string | null };              // the builtin "This Mac" row id while it is registered
  action: { id: string; action: HostActionName; status: HostActionStatus } | null;  // latest action except detect
}
type HostActionName = "detect" | "setup" | "start" | "stop" | "restart" | "uninstall" | "start_gpu" | "stop_gpu" | "restart_gpu";
type HostActionStatus = "queued" | "running" | "done" | "failed" | "cancelled";
interface HostAction {             // GET /api/host/actions/{id}
  id: string; action: HostActionName; status: HostActionStatus;
  steps: { key: string; label: string; status: "pending" | "running" | "done" | "failed" }[];
  error: string | null;
  log_tail: string;                // last 20 lines of the action's log ("" when none)
}
```
- **Worker state:** `setting_up` while a `setup` is queued/running; `ready` when the builtin worker answers; `error` when the latest setup/start failed (detail = its error) or the helper says the worker runs but it doesn't answer; `not_set_up` with no usable env or in app-only mode (detail `"app-only mode"`); `stopped` when an env is usable but no worker runs.
- `POST /api/host/actions {action, reuse_env?: boolean}` → `202 {id}`; `422` unknown action (incl. `cancel`) or bad body; `409` while another action is queued/running; `503` when the helper is offline.
- `GET /api/host/actions/{id}` → HostAction; `404` unknown id. A request the helper hasn't picked up yet reads `queued` with all steps `pending`.
- `POST /api/host/actions/{id}/cancel` → `202` HostAction; `404` unknown; `409` when it already finished; `503` helper offline.
- **CSRF:** both POSTs need no `Origin` header, or an `Origin` whose host:port equals `Host`, or the `make dev` Vite origin (`http://localhost:5173` / `http://127.0.0.1:5173`); otherwise `403`.
- **SSE:** `event: host` with the HostInfo shape when the helper's online state or an action's status changes.
- **No speech on mic (decision 30), 2-channel jobs only:**
  - `Job.mic_note: "no_speech" | null`: `"no_speech"` when the job is done and the You channel has no kept segments, or under 2 s of kept speech while some You segments were filtered, or ≥ 80% of its segments are hidden and the kept You lines total ≤ 12 words (`db.MIC_HIDDEN_SHARE_PCT`, `MIC_MAX_KEPT_WORDS`).
  - `Job.hidden_count: {you: number, others: number} | null`: filtered (hidden) segments per channel; `null` for mono jobs.
  - `JobDetail.echo_count: number | null` (P4 S5, `GET /api/jobs/{id}` only): hidden lines with `filter_reason "echo"`; `null` for mono jobs.
  - In the jobs list and job detail; recomputed on every chunk, on refilter and on Use (variants); existing jobs are backfilled once by a DB migration.
  - MCP `get_transcript`: `text` and `timestamps` start with the line `[You] No speech detected on your mic (n hidden lines)`, `vtt` gets the same as a `NOTE` block, `srt` is unchanged (no comment syntax); `json` carries `mic_note` and `hidden_count`. MCP `list_jobs` items add `mic_note`.

## Vocabulary
A saved list of names/terms, sent as the Whisper prompt with every **final job** and every **Live
session**. `/v1` and `/openai/v1` keep the client's own prompt (decision D5). The app also **suggests**
terms learned from the owner's saved line edits (stage 6, see "Line editing + suggestions") — a suggestion
never reaches the prompt until the owner accepts it.

- **Prompt:** `<user prompt>` then `Names and terms: a, b, c`. The user's own text is sent exactly as
  `/v1` sends it (the Arabic lead-in included, never truncated); `vocabulary_budget_chars` (default
  550 ≈ Whisper's ~223-token `initial_prompt`) caps the **term list only**. A prompt that already
  fills the budget leaves no room, so the terms are reported as not sent. Whole terms are appended
  while they fit: the first term that does not fit **and every term after it** are dropped (a later
  short term never jumps the queue), and a term is never cut mid-word. Nothing is silent: the API
  reports what is not sent. The Arabic lead-in is decided on the language and the **user's** prompt
  only, so Arabic terms cannot suppress it for a Latin prompt.
- **Order** = prompt order: enabled first, then `weight` (desc), then most recently used, then order
  added. With the S1 defaults (weight 0, never used) that is order added, so the newest long names are
  the ones that fall off.
- **Settings:** `vocabulary_on: true`, `vocabulary_budget_chars: 550` (20..4000; `null` is rejected).
  Off = no terms are sent and `chars_used` is 0.
- **Endpoints:**

| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/api/vocabulary` | | `{terms: Term[], chars_used, budget, omitted, not_sent_ids: string[], on}` (`chars_max` = `budget`, the design spec's name). `terms` are all live (not deleted) terms in prompt order; `chars_used` is the length of the term block a job without a custom prompt would send (the meter counts the enabled ones) |
| POST | `/api/vocabulary` | `{term, kind?, lang?, note?, enabled?}` | `Term` (201); `422` bad term/kind/lang/comma, `409` duplicate |
| PATCH | `/api/vocabulary/{id}` | any of `{term, kind, lang, note, enabled, weight}` | `Term`; `422`, `409`, `404` |
| PATCH | `/api/vocabulary/{id}` | `{deleted: true}` | `204` — **soft delete**: the row is kept, hidden from lists/prompt/exports. Repeating it is still `204`; `404` only for an unknown id |
| PATCH | `/api/vocabulary/{id}` | `{deleted: false}` | the restored `Term` (same id, order, note, weight — the card's Undo); `404` unknown id, `409` if the term was added again meanwhile |
| DELETE | `/api/vocabulary/{id}` | | `204` — **permanent** (hard delete, also of a soft-deleted row); `404` |
| POST | `/api/vocabulary/import` | `{text}` | `{added, skipped: [{term, why}], skipped_count, terms: Term[]}` |
| GET | `/api/vocabulary/export?format=txt\|json` | | file download `vocabulary.txt` (one term per line) / `vocabulary.json` (every field) |

```ts
type VocabKind = "term" | "person" | "org" | "product" | "place";
interface Term { id: string; term: string; kind: VocabKind; lang: "ar" | "en" | null; note: string | null;
                 enabled: boolean; source: "manual" | "learned"; weight: number;
                 created_at: string; last_used_at: string | null }
```
- `term` is trimmed and whitespace-collapsed, 1..80 characters, **no commas** (the prompt list and the
  txt export/import are comma separated), unique case-insensitively — `casefold()`, so "nawaf"/"Nawaf"
  and "Café"/"café" collide; `note` ≤ 500; `weight` an integer -1000..1000.
- **Import** takes one term per line: `term` or `term,kind,lang` (both optional; blank lines ignored).
  A line that repeats a live term or an earlier line is skipped (`why: "duplicate"`), never written
  twice; a bad line is skipped with its reason. Import never fails the whole paste (a row that loses a
  race against a concurrent save is reported as a duplicate too).
- **Deleted terms** are soft-deleted rows: not in `terms`, not in the prompt, not in the export, and not
  counted as duplicates on import or create. `DELETE` removes the row for good.
- **`Job.vocab_used: string[]`** — the terms this job's prompt actually carried (`[]` for an API call,
  an empty vocabulary, or when none fitted). The prompt is composed when the job starts, so a queued
  job uses the vocabulary as it is then. Live sessions snapshot the terms at `POST /api/live/sessions`
  (a change during a recording reaches the next session).
- `/v1` and `/openai/v1` jobs are stored with `jobs.vocabulary = 0` (internal; retry and A/B compare
  keep the parent's flag) and never carry the terms.

## Quiet / whispered speech boost
One **uniform** gain per lane — never per word, chunk or window — applied to the PCM when the speech is
quiet and the background is clean, so a quiet recording reaches Whisper at a usable level. The PCM is
boosted in place on `/data`, once per job; Live applies the same gain to every window of the session.

- **Measurement** (1-s RMS windows, `channels.rms_and_peak`, memmapped, one pass for RMS + peak): the
  recording's **own** background is its low decile (p10); a window that stands `SPEECH_ABOVE_NOISE_DB` (6 dB)
  above it carries speech, the rest is background. The floor also has an absolute bottom, `MIN_SPEECH_RMS`
  0.0015 (≈ -56.5 dBFS) — **not** the silence gate (`GATE_RMS` 0.006 ≈ -44 dBFS): a whispered take where every
  1-s window is under the gate must still be measured and boosted. A file whose 1-s level never varies (a
  steady tone or a hiss) has no speech/background contrast and is left alone (`reason: "none"`), because at
  1-s resolution a whisper cannot be told from noise. `speech_sec` = how many speech windows there are.
- **Decision** (`boost.plan`), in this order:
  1. `quiet_boost = off` → no gain, nothing is measured; the job records `{gain_db: 0, reason: "off",
     mode: "off", applied: true}` (the "Quiet speech · boost off" chip). A stored `off` record is not a
     measurement, so a later run with the boost on measures then (the PCM is untouched);
  2. speech already ≥ `quiet_target_rms` × 0.5 (0.03 ≈ -30.5 dBFS) → `loud`;
  3. `auto` only: SNR (speech/background, dB) below `quiet_min_snr_db` (12) → `noisy` — boosting would
     only raise the hiss. `always` skips this gate (a noisy recording is boosted on request);
  4. otherwise the gain is `min(quiet_max_gain_db, 20·log10(target/speech))`, then capped by the clipping
     guard `20·log10(0.89/peak)`: the loudest sample of the lane stays below 0.89 (≈ -1 dBFS). When the
     **clipping guard** is what held the gain down, `limited: true` is set (the "· peak limit" hint). The
     gain is rounded **down** to 0.1 dB, and a correction under 1 dB is dropped (`reason: "none"`).
- **Application:** `boost.apply_in_place` multiplies the file in 600-s blocks (float32) and clips to
  ±0.999 as a last line of defence. Resume-safe: the record is written **before** the samples with
  `applied: false` and flipped to `true` after each lane is written; a job that already has a record is never
  measured or boosted again (a re-decode of the PCM — the audio was lost or changed — clears the record and
  measures the fresh file). A write that fails is logged, the lane is repaired to `gain_db: 0, reason: "none"`,
  and the job carries on: **a boost never fails a job**. A record read back with `applied: false` (a crash
  between the two writes) is repaired the same way rather than re-boosted, so a partial write can never
  compound. A job retried or re-run as an A/B variant gets its own measurement on its own decode.
- **The boost changes only what Whisper hears.** The silence gate, the mic voiced-island gate and the
  filler rules keep the **original** levels: the runner reuses the pre-boost 1-s RMS the boost measured (a
  resumed job reads the boosted file and divides the gain back out). Otherwise a boosted recording would lose
  the decision-21 rules.
- **Record** (`Job.quiet`, and the Live `quiet`) — levels in dBFS, one decimal:

```ts
interface Quiet {
  gain_db: number;            // 0 when nothing was applied
  rms_before: number;         // speech level before (dBFS; -120 for digital silence)
  rms_after: number;          // speech level after (== rms_before when gain_db is 0)
  snr_db: number | null;      // speech - background; null = no background to measure (clean)
  peak: number;               // loudest sample before the gain (dBFS)
  reason: "boost" | "loud" | "noisy" | "none" | "off";
  mode: "auto" | "always" | "off";   // the setting the decision was made with
  applied: boolean;           // the PCM carries gain_db (false only for a crash between the two writes)
  limited?: boolean;          // true: the clipping guard (peak) is what held the gain down
  lanes?: { you: Quiet; others: Quiet };   // channels=2 only: per-lane records, top level = the boosted lane
}
```

  For `reason: "off"` the record is minimal — `{gain_db: 0, reason: "off", mode: "off", applied: true}`:
  nothing was measured, so the level fields are absent. A two-channel record **always** carries `lanes`,
  with `gain_db: 0` for a lane that has no PCM or whose measurement failed (a missing lane is never read as
  the mono gain).
- `GET /api/jobs/{id}` and `GET /api/jobs` carry `quiet` (`null` only for a job from before the feature, or
  a job whose audio could not be measured). A job that ran with `quiet_boost = off` carries the `off`
  record described above. Exports and documents are unchanged.
- **Which jobs:** every job that decodes audio — the console, MCP, `/v1` and `/openai/v1` — and Live. The
  boost is a level normalisation, not a prompt, so the D5 vocabulary exclusion for `/v1` does not apply.
- **Live:** the gain is measured once from the 1-s RMS history of the raw windows, as soon as a lane has
  ≥ 5 s of speech, and then **locked for the session** (per lane; a 2-channel session carries the per-lane
  records under `lanes` keyed `you` / `others` — the same keys as a job, never the channel letters — and the
  headline is the lane boosted most, L on a tie). Every window after that is multiplied by the same gain
  and clipped to ±0.999, so the level never pumps between overlapping windows. `quiet_boost` is snapshotted
  when the session is created. The first windows (before 5 s of speech) are sent unboosted, and
  `quiet_boost = off` leaves `quiet` null (nothing is measured). There is no Live SSE; `gain_db`/`quiet`
  ride on the session-create and every audio response.
- **Settings (the numbers the UI must show):** `quiet_boost: "auto"` (default, owner decision D7),
  `quiet_target_rms: 0.06` (**-24.4 dBFS** — not 0.1), `quiet_max_gain_db: 18`, `quiet_min_snr_db: 12`;
  `null` is rejected, a stored garbage value falls back to the default instead of failing a job.

## Word search
Full-text search over **every stored transcript segment** (kept and filtered) in SQLite FTS5. Answers
"which recording said this, and when?"; each snippet carries its segment start so the console can open
`#/job/{id}?t=<start>`. Meaning search is a **separate mode** (`mode: "meaning"`, S7, below); without it this
route is unchanged, so the switch on the Search page can never alter the old result by accident. The routes sit
under `/api`, so the access password middleware guards them like every other console route.

- **Index:** standalone `segments_fts` (`text`, `job_id`, `idx`, `start`, `speaker`, `filtered` —
  the last five `UNINDEXED`), `tokenize = 'unicode61 remove_diacritics 2'`, `prefix = '2 3'`. It is
  standalone because `segments` is `WITHOUT ROWID` and cannot be an external-content table. `text` is
  the line with combining marks (Arabic harakat, Latin accents) removed — unicode61 treats a combining
  mark as a word separator, so without that step `مُحَمَّد` would index as four one-letter fragments.
  **Letters are not folded** (أ/ا, ي/ى, ة/ه are matched as written); `segments` keeps the original text,
  so only a diacritised snippet reads slightly plainer than the transcript.
- **Coverage:** finished jobs only. The index is rewritten at every mutation: job completion, refilter,
  an A/B variant being used as the main transcript, deletion and retention (`segments_fts` rows for a
  removed job/compare run go with it). A boot task indexes every finished job whose
  `jobs.search_indexed_at` is NULL or older than `finished_at`, without blocking startup; a job queued or
  running is not searchable yet.
- **Query:** the input is split into words; FTS5 operators (`AND`, `OR`, `NEAR`, `-`, `"`, `*`, `:`) are
  never parsed, each word becomes a quoted prefix (`"budget"*`). Words under 2 characters are dropped
  (a one-letter prefix matches most of an archive); a query left with none is `400`, never an empty
  result set. `POST` (not `GET`) keeps the query text out of URLs and access logs.

| Method | Path | Body / query | Returns |
|---|---|---|---|
| POST | `/api/search` | `{q, mode?: "words"\|"meaning", language?: "ar"\|"en", since?: ISO8601, include_filtered?: false, limit?: 20, cursor?, job_id?, per_recording?: 3, speaker?: string}` (P4: `speaker` = a person id, `you` or `unnamed` keeps only that speaker's lines, so only recordings that have some come back, with all their matching lines from that speaker; word search only, 422 with `mode=meaning`) | `{hits: Hit[], total, recordings, took_ms, next_cursor}` (+ `by_meaning`, `mode`, `semantic` in meaning mode) |
| GET | `/api/search/status` | | `{words: {jobs, segments, indexed_at}, meaning: {enabled, state, model, jobs, chunks, size_bytes, built_at, building, error}}` |
| POST | `/api/search/reindex` | | `202 {started: boolean}` — full rebuild in the background; `started` is `false` only when a rebuild is already running (still 202: the index is being rebuilt). A request that lands while the boot backfill is indexing is **queued**, not dropped |

```ts
interface Hit {
  job_id: string; filename: string; created_at: string; language: "ar" | "en" | null;
  model: string | null; audio_sec: number | null;
  idx: number;              // the segment's stored index — a stable dedupe key within a recording
  start: number;            // seconds into the recording ("13:32") — the jump target
  speaker: "you" | "others" | null;
  snippet: string;          // the line, HTML-escaped, with <mark>…</mark> around every match
  score: number;            // this snippet's bm25 (negative; lower = better)
  matched: number;          // matching segments in this recording (all of them, not just the 3 sent)
}
```

- **`hits` is flat:** at most `per_recording` snippets per recording (default 3), best first; the console
  groups them by `job_id` (the "3 snippets + Show N more" card). The first hit of a recording carries its
  best `score`.
- **`per_recording`** (1..50, default 3) is the snippet cap **per recording**; it never changes `total`,
  `recordings` or a hit's `matched` (always the recording's full count). `limit` still caps the number of
  recordings on the page. One response is capped at **500 snippets** (recordings on the page ×
  `per_recording`; with `job_id` there is one recording), so `limit: 50` allows `per_recording` up to 10 —
  above that the request is `422`.
- **`job_id`** restricts the whole search (query, filters, counts) to one recording — the "Show N more in
  this recording" call sends it with a larger `per_recording` and gets up to 50 snippets of that recording,
  same shape and bm25 order, `matched` unchanged. An unknown or deleted id is an **empty result** (`hits: []`,
  `total: 0`, `recordings: 0`), not a 404: the card may ask just after a delete.
- **Order:** recordings **newest first** (`jobs.created_at` DESC, then `job_id` DESC — the approved spec
  #35), paged in SQL; within a recording the best snippets by `bm25`, best first. `idx` is the stable
  dedupe key for the "Show N more" merge.
- **`total`** counts matching **segments** across every recording and every page; **`recordings`** counts
  matching recordings. The design's "22 results in 4 recordings" is `total` / `recordings`.
- **Filters:** `language` matches `jobs.language_detected` or `jobs.language_req` (like History);
  `since` is a UTC ISO 8601 timestamp compared with `jobs.created_at`; `include_filtered` (default
  `false`) adds the lines the filler rules hid (decisions 20/21) — they are always in the index, so the
  switch never triggers a rebuild.
- **Paging:** `limit` 1..50 (default 20) and `next_cursor` page **recordings**, not segments; the cursor
  is opaque and `422` when malformed. `next_cursor` is `null` on the last page.
- **Snippets are safe HTML:** the transcript is HTML-escaped and only the two markers FTS5 inserted become
  `<mark>`/`</mark>`. A recording containing `<script>` can never inject markup through a result.
- **Errors:** `400` empty/too-short query; `422` unknown `mode`, bad `language`, unparseable `since`,
  malformed cursor, `q` over 200 characters, `limit` or `per_recording` out of range, `limit × per_recording`
  over 500, `job_id` over 64 characters.

## Search by meaning
Semantic search over **paragraph windows**, on the **CPU inside the app container** (never on the GPU
worker, where a second model would evict Whisper). Off by default (`search_semantic: false`), opt-in per
server, and **nothing leaves this machine**: the text is embedded here and the vectors stay in the local
database. The embedding model is baked into the app image at build time (`app/Dockerfile`), so a running
container never downloads one.

- **Settings:** `search_semantic` (bool, default `false`) and `search_embed_model` (default
  `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, 384 dims, multilingual). The brief's
  `intfloat/multilingual-e5-small` is **not** in fastembed's supported-model list (0.9.0 ships e5-large,
  2.2 GB); this MiniLM is the same shape and is what the image bakes. Any other name is `422`
  (`embeddings.ALLOWED_MODELS`). Turning the mode on does **not** start a build — the Search page's
  `Build index` does; a boot with the mode on backfills whatever is missing, in the background.
- **Index:** table `embeddings` (`job_id`, `chunk`, `idx`, `start`, `end`, `text`, `model`, `dim`, `vec`),
  `PRIMARY KEY (job_id, chunk)`; `vec` is the L2-normalised float32 vector as a BLOB, so cosine similarity
  is a dot product. Paragraphs, not lines: consecutive **kept** segments are grouped until a pause of
  **2 s or more**, a **speaker change** (two-channel jobs) or the **90 s cap**; `idx` is the window's first
  stored segment index. Hidden (filtered) lines are **not** embedded — the word index keeps them behind
  `include_filtered`, but a paragraph stitched from filler is noise; a refilter re-embeds the job.
- **Lifecycle:** rewritten at every mutation through the existing word-index hooks — job completion,
  refilter, an A/B variant being used, a saved line edit, deletion and retention (vectors go with the job).
  One background build at a time, incremental by default (missing, behind `finished_at`, or built with
  another model), batched 32 texts per embedder call, one job at a time, off the event loop. Progress is
  `building: {done, total}` in **recordings**, not chunks.
- **Query:** `POST /api/search` with `mode: "meaning"` returns the **hybrid**: the same word hits plus meaning
  windows, merged into **one ranked list, best match first**. The word half is **set-based, not one query per
  recording**: one bm25-ranked read (SQLite refuses `bm25()` inside `GROUP BY`, so a recording's best hit is its
  first appearance), one exact per-recording count, one `(job, start)` read for de-duplication, and FTS snippets
  only for the recordings that land on the page. It covers the archive's best **200** recordings by bm25; the
  meaning half the best 200 by similarity. `score` becomes a 0..1 relevance for both kinds — a word hit's bm25
  is mapped to `0.5…1.0` (an exact match is never buried under a vaguely similar paragraph), a meaning hit is
  its cosine similarity. Word hits keep `<mark>`; a meaning snippet has no marks and is clipped at 400
  characters of the window text (HTML escaping can make the returned string a little longer). When a word hit
  falls inside a meaning window the window is dropped before ranking (the word hit wins), so a duplicate can
  neither be counted nor pull a recording up the list.
  Filters (`language`, `since`) apply to both halves by the jobs table; `include_filtered` affects only the
  word half; `job_id` restricts both. The whole query runs in a worker thread (`asyncio.to_thread`): loading the
  ONNX model and scanning every stored vector must never stall SSE, health or Live audio.
- **Counts:** `total` = matching word segments + `by_meaning`; `recordings` is exact (the word count is SQL and
  meaning-only recordings are added, whatever the caps); `by_meaning` = the meaning hits the result set can show
  — at most `per_recording` per recording, from the top 200 recordings by similarity, so it is a bound rather
  than a whole-archive count. A recording's `matched` is its exact word count plus the windows that survived
  de-duplication.
- **While the index is unusable** the response is the word hits plus `semantic.reason` — `off` (mode off),
  `none` (never built), `building` (a build is running; its rows are not used yet) or `error` (the model could
  not be loaded). A failed **rebuild** does not disable a good index: with vectors present the meaning half
  still answers, while `status.state` stays `error` so the strip can offer `Retry`. A failed model never fails
  the request; one job that cannot be embedded is logged and skipped, not charged to the whole build.
- **Errors:** `409` from `/index` and `/rebuild` while `search_semantic` is off; `/stop` and `/delete` always
  answer (`{stopped, state}` and `{chunks, state}`).

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/search` | `{q, mode: "meaning", language?, since?, include_filtered?, limit?, cursor?, job_id?, per_recording?}` | `{hits, total, recordings, by_meaning, mode: "meaning", semantic, took_ms, next_cursor}` |
| GET | `/api/search/status` | | `.meaning = {enabled, state: "none"\|"building"\|"ready"\|"error", model, jobs, chunks, size_bytes, built_at, building: {done,total}\|null, error}` |
| POST | `/api/search/index` | | `202 {started, state}` — incremental build; idempotent |
| POST | `/api/search/rebuild` | | `202 {started, state}` — stops a running build, then rebuilds every job |
| POST | `/api/search/stop` | | `{stopped, state}` — stops after the batch in flight; rows already written stay |
| POST | `/api/search/delete` | | `{chunks, state: "none"}` — the whole index (allowed while the mode is off) |

- **Requests from the console** may send `by_meaning: true` instead of `mode: "meaning"` (that is how
  `web/src/lib/search.ts` spells the switch); the two are the same request. The Search page's strip and drawer
  call `/api/index/status`, `/api/index/build`, `/api/index/stop` and `DELETE /api/index` — thin aliases of the
  routes above that answer in the console's own names (`recordings`, `paragraphs`, `bytes`, `done`, `total`,
  `progress`, `model_bytes`, `eta_sec`), so `web/src/lib/localIndex.ts` needs no mapping. `mode` and
  `/api/search/*` stay the canonical contract.

```ts
interface MeaningHit extends Omit<Hit, "score"> {
  via: "word" | "meaning";   // only in mode "meaning" (mode "words" is byte-identical to S3)
  chunk: number | null;      // the paragraph window's ordinal; null for a word hit
  score: number;             // 0..1 relevance (word: 0.5..1 from bm25; meaning: cosine)
}
// semantic: {used: true, indexed: number} | {used: false, reason: "off" | "none" | "building" | "error"}
// `indexed` = how many stored vectors the query was compared against (the console does not print it)
```

- **Model and image growth:** `pip install fastembed==0.9.0` adds onnxruntime, and the build downloads the
  model once into `/models/fastembed` (`FASTEMBED_CACHE_PATH`): **~240 MB** of cache plus ~60 MB of
  onnxruntime, so the app image grows by roughly 0.3 GB. `SKIP_EMBED_MODEL=1` builds the image without it
  (meaning search then reports `error`, word search is unaffected).
- **Not on `/v1` or `/openai/v1`** (like vocabulary, D5): meaning search is a console feature.

## Link import
Transcribe a YouTube/Vimeo/SoundCloud page or a direct audio link without downloading it first. `yt-dlp`
runs **inside the app container** (ffmpeg is already there; never on the host, never on the GPU worker),
then the file joins the normal queue: same worker, same transcript, same History row.

- **Outbound requests per import:** one URL guard (DNS + redirect hops) at `POST /api/jobs/from-url`, one
  metadata pass (`--dump-single-json`) inside the fetch, then the download itself. The fetch does not repeat
  the guard; a retry goes through `from-url`'s path again.
- **Lifecycle:** `POST /api/jobs/from-url` creates a real job at once with `status="fetching"` (a real id,
  so it survives a reload and shows in History) and returns 201. The metadata pass fills `filename` (the
  resolved title) and `audio_sec`; the download then updates `fetch_*`; on success the file moves into
  `/data/uploads` and the job becomes `queued` — the queue, the worker and every later state are the
  shipped ones. `status="fetching"` is **not** in the queue list, is not counted in `queue.waiting`, and
  cannot be cancelled by the queue (only by `POST /api/jobs/{id}/cancel`).
- **One item, audio only:** `--no-playlist` (a playlist link takes its first item), `-x --audio-format m4a`,
  `--no-config --no-exec` (no config file, no post-download commands). No cookies and no sign-in: a
  members-only or age-gated video fails with `signin_required`.
- **Caps** (`import_max_minutes` 180, `import_max_mb` 1024) are enforced three times: on the metadata
  (`duration` / `filesize_approx`), on the byte count while downloading (the child is killed when it goes
  over), and on the finished file (ffprobe duration + size). A download also needs up to `import_max_mb`
  × 1.5 of free space on `/data` (`507 no_space`), like an upload.
- **SSRF guard:** `http`/`https` only, credentials in the URL refused, the host resolved and **every**
  address must be public (loopback, RFC1918, link-local, CGNAT 100.64/10, IPv6 ULA, multicast, reserved
  and TEST-NET ranges are refused), and each hop of the redirect chain (max 5) is checked before yt-dlp
  runs; the download resolves the host again. Known limit: DNS rebinding and a server that redirects
  differently for yt-dlp's own request cannot be fully prevented this way.
- **Cancel / delete / restart:** cancel kills the child's process group (SIGTERM, then SIGKILL), removes
  the temp dir under `/data/imports/{job_id}` and keeps the job with `status="cancelled"` and the copy
  "The download was cancelled. Nothing was saved, and no transcript was made." `DELETE` does the same and
  drops the row. A restart fails every `fetching` job with `The download was interrupted by a restart.
  Add the link again.` and clears `/data/imports` on boot — a fetch has no audio to resume from.
- **Concurrency:** at most 3 fetches at once; a 4th is `429 {code:"too_many"}`. `POST /api/link/resolve`
  allows 2 lookups at once (the dialog's "Try again" retries) and refuses the next with the same code.
- **URL length:** over 4096 characters is `422 invalid_url` (the model's own bound is only a body sanity
  limit, so the console gets the same friendly `code` as any other bad URL, not Pydantic's generic 422).
- **Errors** are `{error, detail, message, code, retryable}` (the console maps `code` to its own copy):

| `code` | HTTP | When | Retry |
|---|---|---|---|
| `invalid_url` | 422 | bad scheme/host/port, credentials in the URL, a private address, a redirect loop | no |
| `unsupported` | 422 | no extractor for that page and no direct audio | no |
| `removed` | 422 | private, removed, 404/410 | no |
| `signin_required` | 422 | members-only, age-gated, login needed (no cookies by design) | no |
| `bot_check` | 502 | YouTube's "confirm you're not a bot" | yes |
| `too_long` | 422 | duration over `import_max_minutes` | no |
| `too_large` | 422 | size over `import_max_mb` (metadata or while downloading) | no |
| `no_audio` | 422 | the media has no audio stream, or nothing decodable was produced | no |
| `network` | 502 | unreachable, DNS failure, timeout, stall, no progress | yes |
| `no_space` | 507 | not enough free space on the data volume | no |
| `too_many` | 429 | 3 fetches already running | yes |
| `disabled` | 403 | link import is off in Settings (`import_enabled: false`) — both routes answer it | no |
| `unavailable` | 503 | `yt-dlp` is missing from the image | no |

- **Progress:** `fetch_status` goes `pending → downloading → done | failed | cancelled`; `fetch_progress`
  (0..1, `null` when the site reports no size), `fetch_bytes`, `fetch_total`. SSE `job` events are
  published at most once a second; the job is also published when the title arrives and when it fails.
  A failed fetch keeps the friendly message in `Job.error` and `fetch_status="failed"`.
- **Settings:** `import_enabled` (default true, owner decision D4), `import_max_minutes` 180,
  `import_max_mb` 1024. Off = the console hides "From a link" **and** `POST /api/jobs/from-url` answers
  403. `null` is rejected for all three.
- **Version:** `/api/health` carries `ytdlp_version` (cached once at boot; `null` when the binary is
  missing) for the dialog footer.

## Text model and Clean up
The transcript is cleaned up by a **selectable text model** that fixes names, terms, capitalisation and
punctuation only. A clean-up is a **second copy** (`cleanups`): the stored `segments` are never touched, so
`Remove` or a failed run leaves the job exactly as it was (owner decision D8 = manual; D9 = exports and
documents follow the Original/Cleaned switch).

- **Four sources, one at a time** (D1 = A): **LM Studio** (`lmstudio`, `http://host.docker.internal:1234/v1`,
  key `lm-studio`), **Ollama** (`ollama`, `http://host.docker.internal:11434/v1`, no key), **Built-in**
  (`builtin`, the worker's `POST /text/generate`: mlx-lm on the Mac, llama.cpp on the CUDA worker, where the
  card's VRAM decides and Whisper can step aside — design **#44**, superseding "Mac only") and **Cloud**
  (`cloud`, a saved providers row, opt-in twice — D3).
- **Detection is on demand only.** `GET /api/textmodel` never calls a model or a local server; only
  `GET /api/textmodel/models?source=` and `POST /api/textmodel/test` do (local detection is cached 60 s,
  `refresh=1` bypasses the cache). `test` is the only call that costs anything.
- **The built-in is decided by the card, not the platform (#44, supersedes "Built-in runs on the Mac").** The
  default worker's `/health` carries a `text_model` block; `GET /api/textmodel`'s `builtin` object forwards it
  (`band` `off|swap|room|unknown`, `reason`, the memory figures, the model rows — the worker's registry keys,
  order and `suggested` flag, #47 — and the context options) and the **app never recomputes a band or a
  threshold**. `available` is the app's own answer — the block exists and the
  worker says `swap` or `room`; a card with no room (`off`), unreadable memory (`unknown`), an offline worker
  ("The worker is not answering…") or a worker that publishes no block ("This worker does not report a built-in
  text model…") is `available: false` with that reason. A model still to download, or a runtime that cannot load
  it yet, keeps `available: true` (`sources[].available`) but makes `ready: false` with its own reason, so the
  card can offer `Download`. `/api/health` → `features.builtin_text_model` means *a clean-up can run right now*
  (eligible card, a working runtime, the selected model installed). The Mac publishes the **same** block
  (`mem_kind: "unified"`, `band: "room"`, the same bands — owner decision 8), so Built-in works there too; a
  worker that publishes **no** block at all (an app/worker pair from before this change) counts as *not
  publishing* it, so Built-in stays unavailable with that reason rather than a platform guess.

| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/api/textmodel` | | `TextModelState` — the saved choice, `ready`/`reason`, the four sources, the `builtin` block. No request |
| PUT | `/api/textmodel` | partial `{source?, base_url?, model?, provider_id?, cloud_allowed?, cleanup_auto?, builtin_model?, unload_whisper?, builtin_n_ctx?, lmstudio_token?, thinking?}` | `TextModelState` (saves on change, no Save button). 422 a bad source/URL/model/provider, a non-bool `cloud_allowed`/`cleanup_auto`/`unload_whisper`, a non-string `builtin_model`, a `builtin_model` longer than 64 characters or one this worker does not publish (when it publishes a block), a `builtin_n_ctx` that is not a whole number or is outside 8192–65536 (`n_ctx must be between 8192 and 65536 tokens, in steps of 256`); for `builtin_n_ctx` the **worker's** status: 409 busy, 507 not enough VRAM (with its numbers), 502 an unexpected failure — and then nothing was saved. A `builtin_model` the worker lists but this card cannot run is **saved** (200, with the row's `disabled_reason`), never a 409 |
| GET | `/api/textmodel/models?source=lmstudio\|ollama\|builtin\|cloud` | `refresh=1` | `TextModelProbe` (detection + model list). 422 unknown source; 409 for cloud without a key |
| POST | `/api/textmodel/test` | optional `{confirm_cloud?: true, source?: "lmstudio"\|"ollama"\|"builtin"\|"cloud", model?, provider_id?}` | `{ok, source, model, sec, error}` — a failed test is a result (200), not an HTTP error; 409 when the cloud is off **or** `confirm_cloud` is missing for a cloud test; 422 an unknown `source`, `provider_id`, `model` or a source that makes no sense. `source`/`model`/`provider_id` test one picker row **without saving it** (#46c); `source="builtin"` → the worker's `POST /text/generate` (a tiny prompt) |
| POST | `/api/textmodel/builtin/download` | `{model?: "<registry key>"}` — `3.5-2b`, `3.5-4b`, `3.5-9b`, `3.8-4b`, `3.8-9b`, or a custom model's id (max 64 chars; absent = the saved choice) | **202** `TextModelState`. 422 a key this worker does not publish; 409 the worker's refusal — another download is running, or this card is below the row's own `min_total_mb` (`qwen3.5-9b-instruct needs at least 12 GB VRAM — this card has 8.0 GB.`) |
| POST | `/api/textmodel/builtin/download/cancel` | — | `TextModelState`; 409 when nothing is running (the worker's own code) |
| POST | `/api/textmodel/builtin/unload` | — | `TextModelState`; 409 when the GPU stays busy |
| DELETE | `/api/textmodel/builtin/model` | `?model=<registry key>` (max 64 chars; absent = the saved choice) | `TextModelState`; 422 a key this worker does not publish, 409 while it is loaded/downloading or the GPU stays busy, 404 not installed — the worker's code, passed through |
| POST | `/api/textmodel/custom/inspect` | `{source?: "hf", repo, revision?}` — `repo` an id or a `huggingface.co` URL (≤ 512 chars), `revision` ≤ 256 | `CustomInspect` — the worker's own payload (`repo, repo_url, revision, revision_short, requested_revision, licence, arch_supported, files[], disk, warnings`). 422/404/409/502 with the worker's sentence; **409** `Custom models need a worker update — update the worker to add models.` when the worker publishes no custom support (and for a bare worker 404/503 with no `code`) |
| POST | `/api/textmodel/custom/model` | `{source?: "hf", repo, file, revision?, licence_ack: true}` — `file` ≤ 256 chars, `revision` ≤ 256, `licence_ack` a real boolean (and exactly `true`: a falsy or truthy non-boolean tick is 422 `licence_ack must be true`, never coerced) | **202** `TextModelState` when the worker really started a download; **200** with the same state when the entry already existed, another download is running, or the worker remembers refusing one — the worker's sentence is then in `builtin.custom.warning` (`Wait for the download to finish.`), which is the answer to that one call and null on every later `GET`. 422 no licence tick / no licence named / unsupported architecture / file gone, 409 a cap (`cap_file` / `cap_models` / `cap_bytes`, loaded, downloading), 500 the volume, 502 Hugging Face — the worker's sentence and `code`, passed through. **Never writes `builtin_model`** (adding is not switching) |
| DELETE | `/api/textmodel/custom/model` | `?model=<custom id>` (max 64 chars, required) | `TextModelState` — `Remove from list` (the entry only; `DELETE /builtin/model` removes the file). 409 while loaded (`In memory — unload it to remove it.`), downloading (`Wait for the download to finish.`) or still on disk (`Remove it from disk first.`), 400 an id this worker does not know |
| POST | `/api/jobs/{id}/cleanup` | optional `{source?, model?, provider_id?, confirm_cloud?}` | `Job` (202). 404 unknown job/A-B run; 409 not finished, already running, no text model, or the cloud needs its switch + confirm; 422 a bad/unknown `source`, `provider_id` or built-in `model`, or any `base_url` (a per-run URL is refused — change it in System → Text model) |
| GET | `/api/jobs/{id}/cleanup` | | `Cleanup` + `runs` (newest 10) + `runs_total` (polling; the job payload and SSE `job` events carry the same object without the run log). 404 unknown job or no clean-up |
| POST | `/api/jobs/{id}/cleanup/cancel` | — | `Job` (202): stops the run and **keeps** the previous copy and its attribution; the run row ends `cancelled`; 409 when nothing is running (a first run stopped this way leaves no copy, `status="cancelled"`) |
| DELETE | `/api/jobs/{id}/cleanup` | | 204 — removes only the cleaned copy (a running run is cancelled) **and its run log**; 404 when there is none |
| PATCH | `/api/jobs/{id}` | `{cleanup_mode: "original"\|"cleaned"}` | `Job`; 409 when `cleaned` is asked for with no stored cleaned copy |

```ts
interface TextModelState {
  source: "lmstudio" | "ollama" | "builtin" | "cloud";
  base_url: string | null;      // the local source's URL; null for builtin/cloud
  model: string;                // "" = not chosen yet (the Built-in's model is `builtin.model`)
  provider_id: string | null; cloud_allowed: boolean; cleanup_auto: boolean;
  unload_whisper: boolean | null;   // #54: the one **saved** "Unload Whisper while cleaning up" switch, for the
                                    // card's LM Studio panel too (null = never set: the Built-in then uses its
                                    // band default — `builtin.unload_whisper` is the effective value there — and
                                    // an LM Studio run releases nothing)
  ready: boolean;               // can a clean-up run with this configuration right now (no request)
  reason: string | null;        // "No model selected." / the cloud-off copy / the Built-in reason
  sources: { id: string; label: string; available: boolean; reason: string | null }[];
  builtin: BuiltinTextModel;    // #44: the worker's own block, forwarded
}
interface BuiltinTextModel {    // every number is the worker's; the app adds available/model/unload/risk
  available: boolean;           // the card is eligible (band swap|room) and a block exists
  supported: boolean;           // the worker's runtime is wired (llama.cpp / mlx-lm)
  band: "off" | "swap" | "room" | "unknown";
  reason: string | null;        // the worker's verdict, e.g. "8.0 GB VRAM · fits if Whisper is unloaded"
  mem_kind: "vram" | "unified" | null; gpu_name: string | null;
  total_mb: number | null; free_mb: number | null; need_mb: number | null;
  whisper_mb: number | null;    // what a swap releases right now
  whisper_worst_mb: number | null; headroom_mb: number | null;
  runtime: { name: string | null; installed: boolean; error: string | null; n_ctx: number | null;
             n_ctx_options: number[]; max_input_chars: number | null; safe_batch_chars: number | null };
  n_ctx: number | null;         // what the worker actually runs (TEXT_N_CTX on the CUDA worker; the Mac's
                                // /text/context budget, 16K by default)
  n_ctx_min: number;            // #47g: the range a custom context may use — the worker's own
  n_ctx_max: number;            // (8192 / 65536 / 256 here), the app's bounds as the fallback for a worker
  n_ctx_step: number;           // that predates them
  max_fitting_n_ctx: number | null;   // the largest step the card's free memory (+ what a swap releases)
                                      // could hold; null = it could not be sized
  n_ctx_saved: number | null;   // the app's saved preference (8192–65536, a 256-token step; null = the
                                // worker's default). The presets are still `context_options`
  context_pending: boolean;     // the saved preference is not what the worker runs (refused while away, or the
                                // worker restarted): saved, not applied
  download_supported: boolean;  // false on a worker with no download route (the Mac): the card must not offer one
  context_options: { n_ctx: number; kv_mb: number | null; total_mb: number | null;
                     default: boolean; active: boolean }[];   // the presets (8K/16K/32K), each costed
  models: { id: string; label: string; key: string; default: boolean;   // key = the worker's registry key
            quant: string | null; size_bytes: number | null; peak_mb: number | null; need_mb: number | null;
            kv_mb: number | null; min_total_mb: number | null;
            suggested: boolean;             // the worker's own flag, on exactly one row or none
            suggest_min_total_mb: number | null;   // the card size from which this row may be Suggested; 0 = never
            community: boolean; experimental: boolean;   // a community distill / not trusted silently
            languages: string | null;       // the row's honest coverage ("English only"), else null
            thinking_default: boolean; requires_strip: boolean;   // a reasoning model (#47)
            disk_mb: number | null;         // what Download / Remove shows: the file on disk, else the pinned size
            kv_mb_per_1k: number | null;    // the KV cost of 1 024 more tokens (Custom… extrapolates from it)
            allowed: boolean | null;        // the worker's verdict for this card (null = a worker from before it)
            installed: boolean;
            download: { status: "idle" | "running" | "done" | "failed" | "cancelled";
                        bytes: number; total: number | null; error: string | null };
            disabled_reason?: string;       // present only when allowed === false: the row's own sentence
            unverified_on_card: boolean;    // #47: true iff allowed === false; the row is still selectable.
                                            // #49: a custom row is always true (nothing has measured it here)
            // #49: a custom row (added from Hugging Face) is a normal row plus its provenance. Absent from a
            // worker from before #49 => false/"builtin"/null everywhere.
            custom: boolean;                // the worker's own flag
            group: "builtin" | "custom";    // the list group; `Custom` renders as its own <optgroup>
            repo: string | null;            // "unsloth/Qwen3.5-4B-GGUF"
            revision: string | null;        // the commit sha pinned when it was added (never a moving `main`)
            licence: string | null;         // #49: the Hub's SPDX id ("apache-2.0"); the card's fallback when
                                            // `licence_name` is null (a repo that names only an id)
            licence_name: string | null;    // "Apache-2.0"; a repo with no named licence can never be added
            licence_url: string | null;
            arch: string | null;            // the GGUF's architecture ("qwen35"), as its header says
            context_length: number | null;  // the context the file was trained at (256K here), not the loaded one
            blocked_reason: string | null;  // the worker's own refusal for this card/file, else null
            vram_estimated: boolean;        // 49c: `peak_mb` is an estimate until the first real load measures it
            vram_unknown: boolean }[];      // a hybrid architecture llama.cpp cannot cost: no peak at all
  custom: CustomModels;         // #49: the custom-model budget (see "Custom GGUF models from Hugging Face")
  model: string | null;         // the saved (or the worker's default) registry key; `models[].id` is the worker's id
  model_missing: boolean;       // W3: true when the **saved** key is not in `models` (the worker dropped the row,
                                // or this card talks to a worker that lists other keys). The saved key is never
                                // replaced by another row, and `builtin_ready()` is false with "The saved clean-up
                                // model (<key>) is not offered by this worker — pick another one."
  migrated_from: string | null; // #47: the legacy saved key this app migrated away from (`3b`,
                                // `text-qwen2.5-7b-q4`); set **only** when the migration was really applied — i.e.
                                // the worker lists `3.5-2b` — and kept for the life of the **process** (a restart
                                // loses it; the stored key is already new). The card decides whether to show it
  loaded: string | null;        // the resident GGUF's id
  evicted_whisper: boolean;     // the last generate released Whisper (the next transcription reloads it)
  unload_whisper: boolean | null;   // the effective switch: the saved value, else the band's default
  unload_default: boolean | null;   // the band's default, from the worker
  risk: boolean;                // band === "swap" && unload_whisper === false: accepted, but it can fail
  error: string | null;         // the last built-in clean-up failure (e.g. the VRAM-short copy)
  error_detail: { code: string | null; message: string; need_mb: number | null; free_mb: number | null;
                  holders: { name: string; mb: number }[] } | null;
}
interface CustomModels {          // #49: the worker's custom-model budget; never recomputed by the app
  supported: boolean;             // exactly `true` on the wire: false on a Mac, or a worker from before #49
                                  // (hide `Add model…`)
  used_mb: number;                // what the custom files take on disk (0 when there are none)
  total_mb: number;               // the budget (24 GiB unless the worker overrides it)
  models: number; max_models: number;   // 5
  max_file_mb: number;            // 12 GiB: a bigger single GGUF is refused before a byte is fetched
  free_disk_mb: number | null;    // what the volume has left; null when the worker cannot read it
  supported_architectures: string[];   // what this worker's llama.cpp can load right now
  warning: string | null;         // the sentence the **last add** answered with (`Wait for the download to
                                  // finish.`, or the worker's refusal); a later GET always answers null
}
interface TextModelProbe {
  source: string; available: boolean; running: boolean;
  models: { id: string; name: string; context_tokens: number | null; loaded: boolean | null;
            size_bytes: number | null;   // #61c: local sources; LM Studio's from its /api/v1/models rows (null = unknown)
            context_source?: "loaded" | "max";   // #61c, lmstudio: the loaded instance's context, or the model's maximum
            key?: string; installed?: boolean }[];   // key/installed only for source=builtin (#44)
  // #61c (lmstudio): `loaded`, `size_bytes` and a missing `context_tokens` are completed from the same one
  // /api/v1/models read the residency check makes (no extra request); a new saved choice drops the 60 s cache.
  detail: string | null;        // "No answer from host.docker.internal:1234 — is the local server on?",
                                // or "<host> is running, but <url>/models answered 404 — check the Base URL…"
                                // when the server answers at its root but not at /v1/models (models: [])
  cached: boolean; fetched_at: string; source_kind: "local" | "worker" | "provider";
  band?: "off" | "swap" | "room" | "unknown";   // source=builtin: the worker's band, as in `builtin.band`
  // #54: source=lmstudio only — the two things the card cannot infer (see "LM Studio model residency")
  residency?: { supported: boolean | null;    // false = no /api/v1 (LM Studio < 0.4.0); null = could not ask
                loaded: boolean | null;       // the saved model's own `loaded_instances` state (null = unknown)
                model: string | null };       // the saved model key that `loaded` describes
  base_url?: string; info?: object; provider_id?: string; provider_label?: string;
}
interface CustomInspect {         // POST /api/textmodel/custom/inspect — the worker's own answer, forwarded
  source: "hf"; repo: string; repo_url: string;
  revision: string;               // the resolved commit sha (49f: `main` is pinned at inspect/add time)
  revision_short: string; requested_revision: string | null;
  licence: { id: string | null; name: string | null; url: string | null; named: boolean };
  arch_supported: boolean;
  files: { name: string; size: number; size_mb: number; quant: string | null; arch: string | null;
           context: number | null; single: boolean; sha256: string | null; header_read: boolean;
           id: string | null; installed: boolean;   // id = the `custom-…` key the row will get (null: no sha256)
           blocked_code: "split" | "cap_file" | "no_sha" | "arch" | null;
           blocked_reason: string | null;
           used_after_mb: number; models_after: number }[];   // the budget step 4 shows
  disk: { used_mb: number; total_mb: number; models: number; max_models: number;
          max_file_mb: number; free_disk_mb: number | null };
  warnings: string[];
}
interface Cleanup {
  status: "running" | "done" | "failed" | "stale" | "cancelled";
                                 // the LAST attempt; "stale" = the copy is out of date; "cancelled" = a first
                                 // run was stopped (a stopped re-run goes back to done/stale)
  mode: "original" | "cleaned";  // the view switch (D9); after a run it is "original" until the owner flips it
  progress: number;              // 0..1 = batches_done / batches (1 when done or stale)
  batches: number; batches_done: number; failed_batches: number;
  lines_changed: number; words_changed: number;   // of the stored copy
  provider: "lmstudio" | "ollama" | "builtin" | "cloud"; model: string | null;
  error: string | null; sec: number | null; created_at: string;
  stale: boolean;                // true iff status === "stale"
  stale_reason: "edits" | "filter" | "transcript" | null;
                                 // #46d: why the copy is out of date — line edits, lines the copy never
                                 // covered were shown again, or a variant replaced the transcript
  stale_count: number;           // how many lines that reason names (0 for "transcript")
  lines_edited: number;          // how many lines changed since the copy was made
  edited_idx: number[];          // #46d: the edited line numbers (sorted) — the pair marks these on the
                                 // original side. Single-job/cleanup reads only (absent from GET /api/jobs)
  copy: CopyAttribution | null;  // #46d/46f: the run that produced the stored copy (absent from GET /api/jobs)
  run: {                        // #47 A: the NEWEST run (the attempt the picker names), not the copy's producer.
                                // Single-job/cleanup reads only (absent from GET /api/jobs); the empty shape
                                // {model: null, provider: null, status: null} when the job has no run row.
    model: string | null; provider: "lmstudio" | "ollama" | "builtin" | "cloud" | null;
    status: "running" | "done" | "failed" | "cancelled" | null;
  };
  risk: boolean;                // #47 Q2=A: true only for a per-run pick of a row this card has no pass for,
                                // and only while that run is running or done (failed/cancelled -> false)
  warning: string | null;       // the worker's own sentence for that pick, verbatim; null unless risk is true
}
interface CopyAttribution {      // the copy's producer, frozen at run time — never the last attempt
  run_id: string; source: "lmstudio" | "ollama" | "builtin" | "cloud"; provider_id: string | null;
  model: string | null; model_label: string | null;
  at: string;                    // the run's started_at (what the strip prints)
  sec: number | null; lines_changed: number; words_changed: number;
  transcript_model: string | null;   // the Whisper model the copy was aligned to, frozen at run time (the
                                     // transcript-swap banner names it even after a variant replaced the main
                                     // transcript; `job.model` is then the new one)
  ready: boolean;                // can this copy still run here? see the readiness rule below
  reason: string | null;         // the sentence naming what was checked, only when ready is false
}
interface CleanupRun {           // one metadata row per attempt; no cleaned text is kept per run (A3)
  id: string; status: "running" | "done" | "failed" | "cancelled";
  source: string | null; model: string | null; model_label: string | null;
  started_at: string; finished_at: string | null;
  batches: number; failed_batches: number; lines_changed: number; error: string | null;
}
// GET /api/jobs/{id}/cleanup adds: runs: CleanupRun[] (newest first, at most 10), runs_total: number
interface CleanedSegment {        // JobDetail.segments_cleaned, aligned with segments by idx
  idx: number; start: number; end: number; speaker: "you" | "others" | null;
  text: string;
  changed: boolean;
  changed_words: { was: string; now: string }[];   // at most 20 runs per line, for "Show changes"
}
```

- **`segments_cleaned` is present whenever a stored cleaned copy exists**, whatever the last attempt's
  `status`. A **failed "Clean up again" keeps the previous good copy** (the switch and exports still work on
  it); only `Remove` or a successful re-run replaces it. A job that has never had a successful clean-up has no
  `segments_cleaned` at all.

- **Per-run text model (#46c).** `POST /api/jobs/{id}/cleanup` takes `{source?, model?, provider_id?}`: the
  model for **this run only**, resolved by the same `run_config` the card's Test uses. It never writes the
  saved Text model (`PUT /api/textmodel` is the only writer, e.g. the picker's `Make it my default`). Absent
  fields = the saved/default pick for that source; a local `model` is checked against that server's own model
  list (**a probe happens only for an override**), a built-in `model` is a registry key (`3.5-2b`, `3.8-9b`,
  … — the worker's id or its label are accepted too) checked against the worker's block (`422` a key this worker
  does not publish; `409` when the card is not eligible, the runtime is missing, the row is blocked on this card
  (`disabled_reason`) or the model is not installed), and a cloud `provider_id` against the saved providers
  (`422` unknown). `base_url` is **not** overridable per run (`422`). The cloud switch is the saved setting and
  the confirm is asked for the **resolved** source. With no override the call and the saved configuration behave
  exactly as before.
- **One copy + a metadata run log (#46d/46f, A3).** `cleanup_runs` keeps one row per attempt (`status`
  `running|done|failed|cancelled`, the source/model/label/base URL it used, the Whisper `transcript_model` it
  was aligned to, batches, lines/words changed, error, seconds, started/finished). Every run is kept for the
  life of the job and cascade-deleted with it; `GET …/cleanup` returns the newest **10** plus `runs_total` (the
  page prints "N runs on this transcript"). The **copy's attribution is the run that produced it**
  (`cleanup.copy`, frozen at run time): a failed re-run writes its own `failed` run row and leaves the copy,
  its `copy` object, `provider`/`model` and `mode` untouched. Rows that existed before #46 get one synthetic
  `done` run on the first boot (idempotent).
- **Cancel (#46e).** `POST /api/jobs/{id}/cleanup/cancel` stops the run without touching the stored copy: the
  run row becomes `cancelled`, the copy and its `copy` attribution are byte-identical, `error` is cleared, and
  the payload's `status` goes **back to the copy's own state** — `done`, or `stale` when it was already out of
  date. A stopped re-run therefore **never** reads `cancelled` in `cleanup.status`; the only trace of the
  stopped attempt is `runs[0].status === "cancelled"` on `GET …/cleanup` (the strip keeps its normal line).
  A first run that never produced a copy has nothing to fall back to: it reads `cancelled` and the job has no
  `segments_cleaned`. `409` when nothing is running. `DELETE …/cleanup` still removes the copy (and the log).
- **Copy readiness (#46d's `notready`).** `copy.ready`/`copy.reason` are derived **only** from state a job read
  may touch without a request, and a cause is reported only when it was actually read:
  - **built-in** — the default worker's last `/health` `text_model` block. The copy is not ready when the card
    is not eligible (the worker's own `reason`, e.g. "The worker is not answering…"), when its model row is
    gone or `installed: false` (`"<model> isn't on this machine any more."`), or when the row is disabled for
    this card (`disabled_reason`, e.g. the 9B VRAM sentence).
  - **cloud** — the saved providers table: a removed provider row or a row with no API key gives its own
    sentence.
  - **LM Studio / Ollama** — never probed from a job read (detection stays on demand), so the copy stays
    `ready: true`; a local server that has since stopped is reported when a run is actually tried.
  `ready: false` never removes or hides the copy: it only drives the card's "Choose a model" note.
- **Stale reasons (#46d/46g).** `stale_reason` is `edits` (a line was saved; Undo clears it), `filter` (a
  refilter showed lines the copy never covered; a refilter that changes nothing clears nothing) or `transcript`
  (a variant replaced the transcript — the copy's lines no longer line up). The strongest reason is kept
  (`transcript` > `filter` > `edits`); `stale_count` names how many lines it covers. A successful re-run clears
  both. The copy is still returned while stale, so the console can banner it; `status` is `stale` and the job's
  `cleanup_status` follows.
- **`/v1`, the OpenAI-compatible routes and MCP read the original only, always** (owner decision A2): they never
  return the cleaned copy, whatever `cleanup_mode` says. Exports, documents and the console's own job reads keep
  following the switch as above.

- **LM Studio model residency (#54).** An LM Studio source is given the same lifecycle the built-in has, through
  LM Studio's **own** REST API — not the OpenAI-compatible one, which has no load/unload. The three calls the app
  makes (`{root}` = the Base URL minus its trailing `/v1`, plus `/api/v1`; a saved URL that already ends in
  `/api/v1` is used as it is):

  | Call | When | Answers |
  |---|---|---|
  | `GET {root}/models` | once per run, before the first batch; once per LM Studio call made outside a run; **once per card probe** (`GET /api/textmodel/models?source=lmstudio`, cached with it for 60 s, up to the 10 s list timeout) | `{models: [{key, loaded_instances: [{id, config}]}]}` — empty `loaded_instances` = not loaded |
  | `POST {root}/models/load` `{model}` | only when that list says the model is **not** loaded | `{instance_id, status: "loaded"}` |
  | `POST {root}/models/unload` `{instance_id}` | when the **last** run using that instance ends (success, failure, cancel) | `{instance_id}` |

  **Ownership rule:** the app unloads only an instance **it** created — tracked by `instance_id`, never by model
  name. A model the owner already has loaded is read and left alone: no load, no unload, and no `ttl` on the call.
  Two runs on the same model share **one** load and unload once (when the last ends); two different models are
  independent. The load happens before the first batch and the unload after the last, so a 7-batch run is one
  load and one unload — never one per batch.

  **`unload_whisper`:** when that setting is `true`, the worker releases Whisper **before** the load — on every
  residency scope, i.e. a **clean-up run** (`POST /api/jobs/{id}/cleanup`, including the automatic one) **and a
  translation** (`POST /v1/text/translate`, `/openai/v1/text/translate`, which wraps its one call in the same
  scope). The release is `POST /unload` on the native worker and the resident model's own unload route on our CUDA
  worker. Best effort: a failure is logged and the call goes on. Whisper reloads on the next transcription. The
  card's **Test** button is deliberately **not** a scope of the run kind: it loads/unloads the model but never
  releases Whisper (a ping must not wipe a warm model). The setting is `None` by default, which is the built-in's
  "band default" and is **not** read as on for this source; the built-in releases Whisper inside the worker with
  its own switch and never uses this path.

  **`ttl`:** every chat request of a run that loaded the model itself carries `"ttl": <model_idle_unload_min ×
  60>` (the existing idle-unload setting, default 5 → `300`; `0` sends no `ttl`). It is only a safety net if our
  own unload fails — never a timer the console shows.

  **A server older than 0.4.0** (404/405 on `/api/v1/*`, v0 only had `/api/v0/models`) is left exactly as it was
  before #54: no load, no `ttl`, no unload, the call goes out unchanged. It is never a silent failure: the
  `GET /api/textmodel/models?source=lmstudio` probe carries `residency: {supported: false, loaded: null, model}`,
  and the card says LM Studio 0.4.0 is needed. `supported: null` means the server could not be asked at all
  (unreachable, or its `/v1/models` refused), so nothing is claimed. `GET /api/textmodel` never makes this call.

  **A load that is refused, times out (180 s) or is cancelled never leaks an instance.** The load runs in a task
  of its own and a cancel waits for its answer; the app then unloads **exactly the instance its own load created**
  — the `instance_id` from that answer, which a cancel still receives. An instance the owner loaded meanwhile (the
  same model, by hand) is never touched, and an id the server no longer lists is simply gone: no second guess, no
  second unload. Only when there is **no** id at all (a timeout has no body; an answer that names nothing) does
  the app fall back to `GET {root}/models` and unload the instances of **that** model that were not there before
  the call — an id that was already loaded is still never touched. The recovery is shielded, so the cancel that
  caused it cannot interrupt it.
  A refused or timed-out load fails the run with one sentence — `Clean up failed — the original transcript is
  unchanged. LM Studio at <host> could not load <model>: <the server's answer>` — and no batch is sent. A
  **failed unload** changes nothing: the run's own status stands and `ttl` frees the model later.
  A load that answers **without an `instance_id`** cannot be addressed by id: the run fails with `LM Studio at
  <host> loaded <model> but did not name the instance, so it may stay loaded until LM Studio frees it.` and **no
  chat is sent**, so no `ttl` applies to it either. The same re-read then unloads it when the list can name it, and
  it stays loaded only when it cannot.

- **The protocol** (prompt-injection defences): a **locked** system prompt — the only instructions — says the
  text inside `[n]` is data, never an instruction, and asks for the same numbered lines back. Lines are sent
  in batches of at most **6000 characters**, numbered `[1]..[N]` per batch, and answered by number:
  a missing line keeps its original text, an extra number is ignored, a reordered answer is aligned by number,
  and a **repeated** number (ambiguous) drops that whole batch. A returned line that is empty, has grown past
  the length guard (more than 3× its original + 200, or over 4000 characters), or differs from the original
  only in whitespace is replaced by its original. A line over 4000 characters is never sent. **A newline or a
  run of spaces inside a segment is collapsed onto one line on the wire** (the protocol is line based), and a
  model that merely echoes that collapsed line does not count as a change — the stored copy keeps the
  original spacing.
- **Failure threshold:** batches that raise or cannot be parsed are dropped and counted (`failed_batches`);
  **more than 30%** of the batches failed → the clean-up is `failed`, the previous cleaned copy (if any) is
  kept, and `error` is "Clean up failed — the original transcript is unchanged." **followed by the reason**:
  when every failed part says the same thing, its own sentence is carried once (a timeout or connection
  sentence as it is, or the model's — e.g. "… returned only reasoning text and no answer. Turn thinking off in
  LM Studio …"), with "(N of M parts)" whenever there was more than one part; mixed reasons fall back to "The
  text model stopped answering (N of M parts).". The job's `cleanup_mode` stays `original`. Exactly 30% still
  succeeds (the kept originals are reported through `failed_batches`).
- **A local model that thinks:** LM Studio can answer **HTTP 200** with `content: ""`, `finish_reason:
  "length"` and every token in `message.reasoning_content` (measured with `qwen3.5-2b`, 2026-10-27). A local
  call whose `content` is empty while reasoning text is present (or the reply hit the token limit) is retried
  **once** with `reasoning_effort: "none"`; the field is never sent on the first request, and a retry the
  server refuses (a 4xx for an unknown field) still reports the first problem — a 5xx, a timeout or a
  connection failure on the retry is reported as itself. The retry reuses the caller's timeout, capped at
  **60 s**, so one call's worst case is that timeout plus 60 s (a clean-up batch allows 300 s).
- **Lifecycle:** `POST` sets `cleanup_status="running"` and `cleanup_mode="original"` (a re-run never leaves
  the view pointing at stale text) and returns 202 at once; each finished batch updates `progress` and
  publishes an SSE `job` event. A clean-up cannot survive an app restart: on boot, running runs become
  `failed` with "interrupted by restart". Deleting the job (or retention) removes the clean-up by cascade and
  stops a running one.
- **The switch (D9):** `PATCH {cleanup_mode: "cleaned"}` needs a stored cleaned copy (409 otherwise) and is
  refused while a clean-up is running (409 "the clean-up is still running" — a run always ends on Original).
  While it is `cleaned`: `GET /api/jobs/{id}/export.*` returns the cleaned copy unless `cleaned=0` (files are named
  `<stem>_cleaned_…`), and documents are generated from the cleaned text (`user_message`). Document file
  names are the document's own title and do not get a suffix. `?cleaned=1` selects the cleaned copy even
  while the switch is `original` (and `0` the reverse); the stored mode never changes because of an export.
  The JSON export carries `segments` = the requested copy and `exported: "cleaned"` when cleaned; it does
  **not** repeat `segments_cleaned` (one copy only). `changed_words` is capped at 20 runs per line.
- **Reconcile the view on open (frontend rule):** the stored `cleanup_mode` is what an export or a document
  follows when no explicit view is sent, but the console resets its own view to **Original** when a job opens
  (D8). So the console must send its view explicitly — `?cleaned=0|1` on exports and
  `{"cleaned": true|false}` on `POST /api/jobs/{id}/documents` — or re-PATCH `cleanup_mode` when it reopens
  the job on Cleaned. Otherwise a page that shows Original can download/generate the cleaned text.
- **Documents request:** `POST /api/jobs/{id}/documents` takes `{provider_id?, cleaned?}`; `cleaned` absent =
  follow the stored switch, `true`/`false` = use that copy for this run.
- **Cloud (D3):** `text_model_cloud_allowed` is the switch in Wording; `POST .../cleanup` **and**
  `POST /api/textmodel/test` still need `{confirm_cloud: true}` on every call (a test is billed and leaves the
  machine too), and `cleanup_auto` never uses the cloud. Provider keys stay in the providers table; they are
  never returned here (only `provider_id`).
- **Settings:** the six `text_model_*`/`cleanup_auto` values are **read** through `GET /api/settings` and
  **written only** through `PUT /api/textmodel` (which validates them); `PUT /api/settings` ignores them. The
  per-source base URLs are kept in an internal `text_model_base_urls` map, so switching LM Studio ↔ Ollama and
  back restores a custom URL; `base_url: ""` restores the selected source's default.
- **The built-in's own three settings (#44, #47)** follow the same rule: `builtin_model` (any registry key the
  worker publishes — `3.5-2b`, `3.5-4b`, `3.5-9b`, `3.8-4b`, `3.8-9b` — or `null` = the worker's default),
  `unload_whisper` (`true|false|null`) and `builtin_n_ctx` (a whole number 8192–65536, `null` = the worker's
  default) are read through `GET /api/settings` and written only through `PUT /api/textmodel`; `null` clears each
  back to the worker's default. A **saved legacy key** (`3b`, `7b`, `2.5-3b`, `2.5-7b`, `qwen2.5-*`,
  `text-qwen2.5-*`) is migrated to `3.5-2b` and written back **once**, on the first read after the upgrade —
  but **only when the worker's own rows list `3.5-2b`** (i.e. the worker is registry-aware). A Mac worker (its
  single row carries no `key`, so it reads as `3b`) or a CUDA worker that has not been rebuilt publishes the
  legacy keys instead: there the saved key is kept and nothing is written, so `3b` against a worker that lists
  `3b` is a normal, working choice (and a failed write is logged and retried, never a 500). The old name is
  published as `builtin.migrated_from` for the life of the app process (a restart loses it, the stored key is
  already the new one; the card decides whether to show it). A legacy key sent to `PUT` is accepted only when
  the worker publishes **no** block (with a block it is 422 — the card sends the row's `key`); accepted, it is
  stored as given (and migrated on a later read only if that worker lists `3.5-2b`).
  `builtin_model` is **at most 64 characters** (a custom model's key is `custom-<slug>-<sha8>`, ~34 — the old
  32-character bound refused every custom row before the service saw it).
  **A context choice is pushed, not just saved** (44f, custom values since 47g): `PUT {builtin_n_ctx: n}` snaps
  `n` **down** to a 256-token step first (16 400 → 16 384; never clamped, and out of range is 422 with the
  sentence above), then calls the default worker's `POST /text/context` **before** storing — with the saved
  card key in the body (`{n_ctx, model}`), so the worker costs the fit **for the row the next clean-up will
  load** — the worker drops a resident model, so the next clean-up really loads at the new size ("Changing the
  context reloads the model") — and answers with the state read from the worker. A worker refusal (409 busy, 507
  with `need_mb`/`free_mb`/`peak_mb`/`max_fitting_n_ctx`, 502) is passed through and **nothing is saved**; a
  worker that cannot be reached — or one from before this route, which answers 404 — is not an error: the
  preference is saved and `builtin.context_pending` is `true` while `builtin.n_ctx` stays what the worker runs.
  The same applies to a **409 `code: "context_unknown"`** (#49: a custom row whose VRAM this worker cannot
  cost) — saved, `context_pending: true`, no failed save; a 409 **without** that code is still a refusal.
  `builtin_n_ctx: null` pushes nothing (the worker keeps the context it has).
- **Built-in guards and errors (#44, #47).** A `builtin_model` the worker does not publish is **422** (`this
  worker does not offer a …, it offers …`); with **no** block at all (worker offline, or one from before #47) a
  registry-shaped key (`^[0-9]+\.[0-9]+-[0-9]+b$`) or a legacy name is accepted. A key the worker lists but this
  card cannot run is **saved, not refused**: the row carries `allowed: false`, `disabled_reason` (the row's own
  sentence, `qwen3.5-9b-instruct needs at least 12 GB VRAM — this card has 8.0 GB.`, `unified memory` on a Mac)
  and `unverified_on_card: true`, the card shows the warning, and an auto-run still refuses it
  (`builtin_ready`). An unreadable card (`total_mb: null`) is likewise not refused — the worker decides at load
  time. `unload_whisper: false` on a `swap` card is **accepted** and reported as `risk: true` (the card shows the
  amber "may fail" line). A worker **507** (`vram_insufficient`) keeps its status and passes `need_mb`/`free_mb`/
  `holders`/`message` through in the error body; a background clean-up that hit one is remembered and
  re-published as `builtin.error` + `error_detail`, cleared by a successful generate or by turning
  `unload_whisper` on. A worker **409** (busy, loaded, downloading) and **404** (not installed) are passed
  through with the worker's own code, and so is a **502** from a reasoning row that answered with nothing
  usable.
- **A local base URL always ends in `/v1`** (LM Studio and Ollama serve their OpenAI-compatible API there).
  `http://host:1234`, `http://host:1234/` and `http://host:1234/v1/` are all normalised to
  `http://host:1234/v1` — at save and when read — and the normalised value is what `TextModelState.base_url`
  and `TextModelProbe.base_url` report. A custom prefix that already ends in `/v1` (`…/api/v1`) is kept, never
  doubled. The probe and generation call `<base_url>/models` / `<base_url>/chat/completions`, so a URL pasted
  exactly as LM Studio shows it still lists its models.
- **Built-in worker route** — the native Mac worker (mlx-lm) serves the original form; the CUDA worker serves
  the same `POST /text/generate` contract with llama.cpp and its own lifecycle (below). Mac:
  `POST /text/generate` `{system, user, max_tokens}` → `{text, model, sec}`; 409
  `busy: a transcription is running` while Whisper holds the GPU (the text model is outside `WORKER_MAX_LOADED`,
  so the two never run together), 413 a `system`/`user`/`max_tokens` that does not fit the active context (see
  below; never a silent truncation), 503 `text_model_not_found` when the model folder is missing, 500 on a
  load/generation error. `/health` carries the same **`text_model`** block the CUDA worker publishes (C1), with
  what a Mac can honestly answer:
  `{supported, band: "room", reason, mem_kind: "unified", gpu_name, total_mb (unified memory), free_mb,
  min_total_mb/headroom_mb/need_mb/whisper_mb/whisper_worst_mb: null, n_ctx, max_input_chars, safe_batch_chars,
  context_options: [], runtime: {name: "mlx-lm", installed, version, n_ctx, n_ctx_options, error}, model,
  models: [{id, label, quant, size_bytes, installed, default, allowed, download}], download_supported: false,
  download, loaded, evicted_whisper: false, unload_whisper: false, unload_default: false, error}`.
  `band` is always `room`: on unified memory the ~2 GB model sits next to Whisper, so nothing has to be unloaded
  and no threshold applies (owner decision 8). `supported` is the runtime probe (mlx-lm importable), so a Mac
  that lacks it reports a Built-in that cannot load rather than an unavailable one. `download_supported` is
  `false`: the native worker has **no** download route — the folder must already be there, and the app answers
  409 with "copy it into the worker's models folder" instead of sending the card at a 404.
  The older `text_models: {available, installed, model, path, loaded, idle_unload_min, n_ctx, size_bytes,
  runtime, error}` object stays for apps that predate the block. Availability is the model folder only; the
  model is loaded on the first call and unloaded after `TEXT_IDLE_UNLOAD_MIN` (5) idle minutes; `TEXT_MODEL_ID`
  defaults to `mlx-community/Qwen2.5-3B-Instruct-4bit`.
- **Context on the Mac** (`POST /text/context` `{n_ctx}` → `{ok, n_ctx, previous_n_ctx, unloaded,
  evicted_whisper: false, text_model}`; 400 an unknown value, 409 while a transcription runs, 503 before the
  state exists). mlx-lm fixes a model's context when it is built, so the choice is the **request budget**:
  `text/generate` is measured against it (413 past it, never truncated) and `max_input_chars` /
  `safe_batch_chars` are derived from it (15 360 / 31 744 / 64 512 and 6 912 / 15 104 / 31 488 characters, the
  same figures as the CUDA worker). A resident model is dropped on a change so the next clean-up starts at the
  new budget; Whisper is never released (unified memory), so `evicted_whisper` is always false.

### CUDA worker: built-in text model routes

The same `POST /text/generate`, plus the lifecycle and download routes the CUDA worker owns. The **worker**
decides the band from the card's memory (see the `text_model` block in `/health`); the app only renders it.
Weights are GGUF files under `TEXT_MODELS_DIR` (`/models/text` in the image = `worker/cuda/models/text`, a
volume), never the Hugging Face cache.

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/text/generate` | `{system, user, max_tokens?, model?, unload_whisper?}` | `{text, model, sec, evicted_whisper, risk, stripped}`; **502** when a reasoning row answered with nothing usable (#47) |
| POST | `/text/context` | `{n_ctx: <int, 8192–65536>, model?: "<registry key>"}` — `n_ctx` snapped down to a 256-token step; `model` = the row whose VRAM fit must be costed (absent = the worker's default row) | `{ok, n_ctx, requested, snapped, previous_n_ctx, unloaded, evicted_whisper: false, text_model, message?}`; 400 not an integer / outside the range / an unknown `model`, 409 busy, 409 **`code: "context_unknown"`** when a custom row's footprint cannot be estimated (nothing is changed — the app saves the preference, `context_pending: true`), 507 the context does not fit this card |
| POST | `/text/unload` | — | `{ok, loaded: false, freed_mb, was_loaded}` (idempotent) |
| POST | `/text/download` | `{model_id?}` (`model` accepted) — a registry key, a label, an id or a retired name (which resolves to `3.5-2b`) | 202 `{download: {status, model_id, bytes, total, error, started_at, finished_at}}`; **200** when it was already installed (nothing fetched); **409** a row this card can never run; **400** a name this worker does not know |
| POST | `/text/download/cancel` | — | `{download: …}`; 409 when nothing is running |
| DELETE | `/text/model` | `{model_id?}` (a retired name resolves to `3.5-2b`, so deleting it removes the 2B) | `{ok, removed}`; 400 a name this worker does not know, 404 when the folder is not there (a folder holding only a `.part` is removed, 200), 409 while loaded/downloading or when the GPU stays busy for 2 s |
| POST | `/text/custom/inspect` | `{source?, repo, revision?}` — `repo` an id or a `huggingface.co` URL (`/tree/<rev>` pins a revision) | `{source: "hf", repo, repo_url, revision, revision_short, requested_revision, licence: {id, name, url, named}, arch_supported, files: [{name, size, size_mb, quant, arch, context, single, sha256, header_read, id, installed, blocked_code, blocked_reason, used_after_mb, models_after}], disk: {used_mb, total_mb, models, max_models, max_file_mb, free_disk_mb}, warnings}`; nothing is fetched or written. 400 a `source` that is not Hugging Face, 422 a file link / another host / a malformed id / no GGUF / no sha256, 404 no public repository, 502 Hugging Face did not answer — each with `{error, code}` (`file_url`, `host`, `bad_repo`, `no_gguf`, `no_sha`, `no_repo`, `unreachable`) |
| POST | `/text/custom/model` | `{source?, repo, file, revision, licence_ack: true}` | **202** `{ok, added, model_id, download, text_model}` when a download really started; **200** with the same body plus `warning` when the entry already existed / another download is running (`Wait for the download to finish.`) / the worker remembers refusing one; 409 `cap_file`/`cap_models`/`cap_bytes`/loaded/downloading, 422 `licence_ack`/`no_licence`/`file_gone`/`split`/`arch`/`no_sha`, 500 `volume` |
| DELETE | `/text/custom/model` | `?model=<custom id>` (or a `{model_id}` body) | `{ok, removed, text_model}` — the entry only, never the file (`DELETE /text/model` is that). 409 `loaded` (`In memory — unload it to remove it.`), downloading (`Wait for the download to finish.`) or on disk (`Remove it from disk first.`); 400 `not_custom`/an unknown id |

- **`/text/generate`** runs on a worker thread, takes the **same `_model_lock` as a transcription** and waits at
  most `TEXT_WAIT_S` (default **20 s**) for it: the model is never loaded or run next to a running transcription.
  `unload_whisper` defaults to the band's default (`true` on a `swap` card — Whisper's VRAM is released first,
  which is what makes an 8 GB card work; `false` on `room`). An explicit `false` on a `swap` card is **honoured**
  and answers `risk: true`; `evicted_whisper` says whether this request released Whisper (the next transcription
  then pays its ~4 s reload). One GGUF is resident at a time: asking for another unloads the first.
  `model` is a registry key, the worker's id, its label or a retired name (which resolves to `3.5-2b`); an
  unknown one is **400**.
- **Reasoning rows (#47).** A row with `requires_strip: true` (the two `3.8` community distills) writes a
  thinking block before its answer, so: (a) the reply budget is **half** the free room
  (`max_reply_tokens(..., requires_strip=True)`), which is what the `max_tokens` 413 is measured against; and
  (b) the block is **stripped** from the reply before it is returned — from `<think…>` to its `</think…>`
  (case-insensitive; an unterminated block is dropped to the end). `stripped: true` only when a reasoning block
  was actually removed from the reply (`false` on every other row, and on a `requires_strip` row whose answer
  carried no block). **502** with the row named when stripping leaves no `[n]` line
  (`<label> is a reasoning model — it wrote a thinking block and no [n] lines, so there is nothing to use. Pick a
  non-reasoning clean-up model.`) and **502** when the answer is empty
  (`<label> answered with no text — try another clean-up model.`) — never an empty "cleaned" line.
- **The registry (#47).** `text_model.models` is the worker's own list, in the worker's order (the default row
  first), and the card renders it as given — it never sorts, hides or re-scores a row. The five built-in keys are
  `3.5-2b` (default), `3.5-4b`, `3.5-9b`, `3.8-4b`, `3.8-9b`; **no Qwen2.5 row exists any more**. Every retired
  name (`3b`, `7b`, `2.5-3b`, `2.5-7b`, `qwen2.5-*`, `text-qwen2.5-*`, the HF repo paths) still **resolves to
  `3.5-2b`** so an old saved setting cannot dead-select, but no 2.5 file is ever loaded or downloaded again.
  A **custom model** the owner added (#49) is listed in the same array after them, with `custom: true`,
  `group: "custom"` and the provenance fields named below — it is a normal row in every other respect.
  Each built-in row carries `id, key, label, quant, repo, size_bytes, disk_mb, peak_mb, need_mb, kv_mb,
  kv_mb_per_1k, min_total_mb, suggest_min_total_mb, licence, runtime, community, experimental, languages,
  thinking_default, requires_strip, installed, verified, checksum_checked, loaded, default, allowed, path,
  download, suggested`; #49 adds `custom, group, revision, arch, context_length, licence_name, licence_url,
  vram_estimated, vram_unknown, blocked_reason` (false/`"builtin"`/null on a built-in row, and their real
  values on a custom one — see "Custom GGUF models from Hugging Face").
  `suggested` is **computed by the worker** on **at most one** row (the largest `size_bytes` among the rows that
  are `allowed` here and whose `suggest_min_total_mb` this card reaches; a floor of `0` means never Suggested, so
  the 9B and the reasoning rows are never Suggested). When no row qualifies every row reads `suggested: false`;
  the block carries no reason field for that state. `allowed` is the worker's verdict on this card — `false` when
  the card is `off` (too small, or `total - Whisper` under the headroom) **or** when the card's total is below
  the row's own floor (the 2B/4B rows read `min_total_mb`, 6 000 MB; the 9B rows read the 12 000 MB
  `large_total_mb` band) — and such a row is still **listed** and still selectable with the app's warning.
  `disk_mb` is the file really on disk when installed, else the pinned size — the size every Download/Remove
  line shows, never a client estimate. There is deliberately **no** `Legacy` group and no hidden fallback row.
- **Context (`TEXT_N_CTX` 8192 / 16384 / 32768, default 16384; `POST /text/context` sets it).** It is the
  llama.cpp context of the loaded GGUF and the single source of every derived limit — the longest accepted
  `user` and the reply ceiling. Any whole 256-token step from **8192 to 65536** is accepted (#47g, superseding
  the fixed 44f list); the three presets stay as the quick choices. `/health` publishes `text_model.n_ctx`,
  `text_model.n_ctx_min` / `n_ctx_max` / `n_ctx_step` (8192 / 65536 / 256) and
  `text_model.max_fitting_n_ctx` (the largest step this card's free memory — plus the Whisper weights a swap
  would release, when the band's default unloads it — could hold; `null` when it cannot be sized),
  `text_model.max_input_chars` (the hard 413 bound with an empty system: 15 360 / 31 744 / 64 512 characters at
  8K / 16K / 32K), `text_model.safe_batch_chars` (what the console batches to so the `1024 + len // 2` reply
  still fits: 6 912 / 15 104 / 31 488 — both figures shrink by half a character per character of `system`),
  `text_model.context_options: [{n_ctx, kv_mb, total_mb, default, active}]` (the presets, each with its KV
  cost) and `text_model.runtime.{n_ctx, n_ctx_options, n_ctx_default, n_ctx_min, n_ctx_max, n_ctx_step,
  max_input_chars, safe_batch_chars}`, so the console renders `16K · +0.4 GB` (the 2B) from the worker's numbers.
  Footprints are the registry's own: `kv_mb_per_1k` is the KV cost of 1 024 tokens (2B **24 MB, measured on an
  8 GB Ada card 2026-10-28**; 4B 64, 9B 96 MB, **estimated**), so `kv_mb` is 192 / 384 / 768 (2B), 512 / 1 024 /
  2 048 (4B) and 768 / 1 536 / 3 072 (9B) MB at 8K / 16K / 32K, and `peak_mb = base_mb + kv_mb` (2B **measured
  2026-10-28**: 1 942 / 2 134 / 2 518 at 8K / 16K / 32K and 3 286 at 64K, against 1 840 / 1 936 / 2 234 / 3 194 MB
  really used on the card — the conservative 1 750 MB base keeps every predicted figure above the measurement;
  the 4B/9B figures are **estimated**). `need_mb = peak_mb + runtime_reserve_mb`
  (`TEXT_RUNTIME_RESERVE_MB`, 1 700) is what a load asks for: 2B **3 642 / 3 834 / 4 218** at 8K / 16K / 32K
  (4 986 at 64K). A request that does not fit the active context is
  **413, never truncated**; the console batches to `safe_batch_chars` (see the note on reasoning rows below).
  `POST /text/context` is what the console's Context selector and its `Custom…` field push (44f, 47g):
  `{"n_ctx": <int>, "model": "<registry key>"}` — `n_ctx`: a **bool, a float, a numeric string, or a value
  outside 8 192–65 536** is **400**
  `{"error": "n_ctx must be between 8192 and 65536 tokens, in steps of 256"}`; a value that is not a whole
  256-token block is **snapped down** (16 400 → 16 384) and answered with `snapped: true` and
  `message: "n_ctx 16400 was snapped down to 16384 (256-token blocks)."`. **Never clamped**: 65 537 is refused
  even though 65 536 would be legal. `model` is the **optional** row whose VRAM fit must be costed — a registry
  key, the worker's id, its label or a retired name (resolved exactly like `/text/generate`; an unknown one is
  **400** `unknown text model: …`); absent = the worker's default row. The app always sends the saved card key,
  so a 9B that cannot hold 64K is refused instead of being costed as the 2B; **a named model is always
  fit-checked, even at an unchanged `n_ctx`** (naming a row is a fresh question about that row), while the same
  `n_ctx` with no model stays the cheap no-op described next. The route takes the same `_model_lock` as a
  transcription (409 `busy: the GPU is transcribing right now; change the context when the job finishes`) and
  **a value equal to the running one is never checked against the card** — an unchanged re-push succeeds, so an
  app that sends its saved choice after a restart cannot be locked out by the card's state at that moment. Only
  a **change** is checked, before it is applied: the context adds KV cache, so a value whose `peak_mb` does not
  fit (free VRAM + the Whisper weights a swap would release) is **507** with
  `{error, detail, message, n_ctx, band, peak_mb, need_mb, free_mb, whisper_mb, released_mb,
  max_fitting_n_ctx, holders: [{name, mb}]}` — `error`/`detail`/`message` are the same sentence, e.g.
  `Not enough VRAM for a 32K context: it needs 2518 MB and this card has 2100 MB free.` (with
  `… this card has N MB free after unloading Whisper.` when a swap releases, or
  `… it needs N MB. The card's free memory could not be read.` when `free_mb` is `null`) — and **the old
  context is kept**. A change **unloads a resident GGUF** (llama.cpp fixes its context at load time, so the next
  clean-up really loads at the new size) and answers the fresh `text_model` block with `previous_n_ctx` and
  `unloaded`. It never releases Whisper (`evicted_whisper: false`): nothing is loaded by a context change, and
  the next `/text/generate` decides that. `TEXT_N_CTX` is only the startup default and still has to be one of
  the three presets (anything else is ignored with one warning and 16 384 is used); the pushed value lives in the
  process and is lost on a restart. The block publishes **no** `n_ctx_saved`: the saved preference is the app's
  own field (`builtin.n_ctx_saved`), and a mismatch with `n_ctx` is what the app reports as `context_pending`.
- **Errors:** `400` malformed body / unknown `model` / `max_tokens` not a positive integer / a `/text/context`
  `n_ctx` that is not an integer or is out of range, `413` `system` over 8 000 characters, `user` over the active
  context's budget, or a `max_tokens` that leaves no room for the reply (the message names the real limits; the
  reply ceiling is **halved** for a `requires_strip` row), `409` `{"error": "busy: the GPU is transcribing right
  now; clean up when the job finishes", "busy": true}` after the wait, `502` a reasoning row that left nothing
  usable (see above), `503` `text_model_not_found: <path>`, `500` on a generation error, and **`507`** when the
  VRAM does not fit: `{error: "vram_insufficient", need_mb, free_mb,
  holders: [{name, mb}], message, detail?}` where `message` is the card's #44d copy (`Not enough VRAM to load
  the clean-up model. Whisper holds 1.5 GB of this card's 8.0 GB.`). On a `swap` card whose free VRAM cannot be
  read (`nvidia-smi` timed out, a ggml allocation failure would abort the process) it is also 507, with
  `free_mb: null` and copy saying the free memory could not be read; a `room` card falls back to the last
  readable figure. A CUDA failure at load time is likewise 507, not 500.
- **Download** is file-by-file from the repo's `resolve/main/<file>` into `TEXT_MODELS_DIR/<model_id>/`: a
  `.part` file streamed with a live `bytes` progress (`total` is the pinned size, never read from the network),
  **sha256 checked before the rename**, then a `.verified.json` marker — `checksum_checked` in `/health` is true
  only after that real hash. The stream is cut at the pinned size (an endless body cannot fill the volume), and
  **any** way out except the rename — cancel, a network error, a full disk, a short or over-long body, a
  checksum mismatch — deletes the `.part`: no gigabytes left behind. A mismatch, a short file or a missing file
  leaves no marker and reports `failed`; `cancel` closes the stream and reports `cancelled`. One download at a
  time; a retry skips the files this process already fetched and verified.
- **Refusals (#47):** the gate is **per row**, on that row's own `min_total_mb`, with the row's **label** in the
  sentence: `<label> needs at least <N> GB VRAM — this card has <X.X> GB.`, e.g.
  `409 {"error": "qwen3.5-9b-instruct needs at least 12 GB VRAM — this card has 8.0 GB.", "refused": true}`.
  Every row below its own floor is refused (the 2B on a 4 GB card too:
  `… needs at least 6 GB VRAM — this card has 4.0 GB.`); a card
  whose memory cannot be read is not refused. `DELETE` holds the GPU lock for its loaded-re-check plus `rmtree`
  (at most `TEXT_DELETE_WAIT_S`, 2 s, then 409) so it cannot pull a GGUF out from under a load; it answers 409
  while the model is loaded (`unload it first`) or downloading, and 500 (never a fake `ok`) when the volume is
  read-only. Removing a model resets the download row to `idle`.
- **Storage:** `TEXT_MODELS_DIR` (default `/models/text`); `TEXT_MODEL` picks the default row (`3.5-2b` by
  default; any key, label, id or retired name resolves through the alias table); `TEXT_N_CTX` the startup context
  (one of 8192/16384/32768, anything else is ignored with one warning and 16384 is used);
  `TEXT_MIN_TOTAL_MB`/`TEXT_TIGHT_TOTAL_MB`/`TEXT_LARGE_TOTAL_MB`/`TEXT_HEADROOM_MB`/`TEXT_RUNTIME_RESERVE_MB`
  override the bands; `TEXT_IDLE_UNLOAD_MIN` (5) the idle unload.
- **Batch size on a reasoning row (open):** `text_model.safe_batch_chars` is computed for a **non**-reasoning row
  (`safe_input_chars(..., requires_strip=False)`), and the worker publishes no strip-aware figure. A row with
  `requires_strip: true` must be batched to 60 % of it (`STRIP_INPUT_FACTOR`) **and** must ask for at most the
  halved reply ceiling, or the worker answers 413 at a small context (at 8K a 6 000-character batch leaves
  2 348 reply tokens against the 4 024 the clean-up asks for). No client does this yet.

### Custom GGUF models from Hugging Face

A custom model is a **GGUF from a public Hugging Face repo** that the worker downloads, checksum-verifies and
stores beside the built-in ones. Once added it is an ordinary row — same `models[]` array, same
`builtin_model` key, same `Download` / `Remove from disk` / context rules — with `custom: true` and
`group: "custom"` (49a–49g approved 2026-10-26). **The app owns no rule here**: the caps, the licence reader, the
GGUF header (architecture, trained context) and the checksum are all the worker's, and the app forwards them
field for field. Nothing in this half fetches anything.

- **The source is Hugging Face only.** `source` is optional and may only be `hf` (`422 source must be hf`);
  ModelScope is a `Coming soon` card in the UI and has no adapter.
- **Repository formats the app forwards untouched** (the worker normalises and validates them, 49b): an id —
  `unsloth/Qwen3.5-4B-GGUF` — or a `huggingface.co` URL, with an optional `/tree/<rev>` that pins a branch, tag
  or sha (`https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/tree/main`). A **direct `.gguf` file URL is not
  accepted**, in v1 or later: the size ceiling and the licence must be known *before* a byte is fetched, and the
  repo id is on the same page as the file. The app only bounds the length (≤ 512 characters) and never parses
  the value itself, so a worker sentence about a bad id (`That isn't a repository id. Use owner/name, like
  unsloth/Qwen3.5-4B-GGUF.`) is the one the card shows.
- **Revision pinned at add time (49f).** `inspect` resolves `main` → a commit sha and returns it as `revision`;
  the add stores that sha, and the model's id carries the file's sha256 prefix:
  `custom-<slug>-<sha256[:8]>` (~34 characters — which is why `builtin_model` is bounded at 64). A later push to
  the repo cannot change what this machine runs.
- **Caps, all the worker's** (49d; env-overridable there): **12 GiB per file**, **24 GiB for all custom models**,
  **5 models**. Each has its own sentence and its own `code`, e.g. `Too big for one file — the limit is 12 GB.`,
  `Custom models are using 24 GB of 24 GB — remove one to add another.`, `You can add up to 5 custom models —
  remove one first.` The app reports the numbers from `builtin.custom`, never a computed one.
- **Licence (49c).** The tick is required: `licence_ack` must be exactly `true` (the HTTP boundary takes a
  `StrictBool`, so `"yes"` is a 422; the service checks `is True` itself, so a truthy `"false"`/`1` can never be
  read as consent, and the value is forwarded unchanged). A repo that names no licence cannot be added; `other`
  with a `license_name` is allowed through the tick. The peak VRAM stays `estimated` (`vram_estimated: true`)
  until the first real load measures it, and is absent altogether for an architecture llama.cpp cannot cost
  (`vram_unknown: true`) — the app never invents one. Pushing a context for such a row answers 409
  `context_unknown`: that is **not** a failed save — the preference is stored and `builtin.context_pending`
  says it is not applied (a genuine 409 busy is still a failure).
- **Adding is not switching (49/Q3).** `POST .../custom/model` never writes `builtin_model`: the new row is
  selectable but not selected, and the card's green `Added — <model> is ready to use.` says it is available.
  The route keeps the **worker's own add answer**: **202** only when a download really started, **200** when the
  entry already existed, another download is running, or the worker remembers refusing one — the worker's
  sentence then rides in `builtin.custom.warning` (`Wait for the download to finish.`) for that one answer, so
  the card can say why no progress line appeared. It is never stored.
- **Two removals, two meanings (49e).** `DELETE /api/textmodel/custom/model` is `Remove from list` (entry only) and
  `DELETE /api/textmodel/builtin/model` is `Remove from disk` (file only, entry kept). Both are refused while the
  model is loaded or downloading; `Remove from list` is additionally refused while the file is still on disk.
- **A worker from before #49** (or the native Mac worker) publishes no `custom` block, so
  `builtin.custom.supported` is `false` and the card hides `Add model…`. Calling the routes anyway is safe: a
  worker that answered `/health` without custom support is a **409**
  `Custom models need a worker update — update the worker to add models.` before any request, and so is a bare
  404/503 **without a `code`** — never "the repository is missing". A 404/503/400 **with** a `code` is the
  worker's own answer and passes through. With **no worker at all** (a fresh app-only install) the routes answer
  **503** `The worker is not answering, so Built-in has nothing to run on.`
- **Errors.** The worker's status, sentence and `code` are passed through as they are (`error` and `detail` carry
  the same sentence, `code` the worker's own code, e.g. `repo_not_found`, `cap_models`, `on_disk`). Two are the
  app's: **504** `The worker took too long to read the repository — try again.` (the inspect's 60 s read timeout)
  and **503** `The worker is not answering, so Built-in has nothing to run on.` (worker unreachable).
- **Boundary validation** (422): a missing/empty `repo` or `file`, a `repo` over 512 / `file` over 256 /
  `revision` over 256 characters (looser than the worker's own 200-byte file name and 200-character revision,
  so the app never refuses a value the worker would take), a `licence_ack` that is not a real `true`
  (`licence_ack must be true`), a `source` that is not `hf`, and a
  delete with no `model` (or one over 64 characters). A malformed request is always a 422, even on a worker
  with no custom support (the capability check comes after validation).

### Thinking level per task

How much a text model "thinks", set separately for six tasks: `cleanup` (transcript and dictation clean-up), `translate` (text and audio
translation, the assistant's translate), `edit` (edit by voice), `assistant` (intent routing and ask), `summaries` (the assistant's summaries)
and `documents` (the requirements / translation documents; cloud providers only).

- **`GET /api/textmodel`** gains `thinking`: `{cleanup, translate, edit, assistant, summaries, documents}`, each `"auto" | "off" | "low" |
  "medium" | "high"` (a missing or unknown stored value reads as `"auto"`), and `thinking_support`: `"yes" | "no" | "unknown"` for the saved
  source (`no` for Built-in, and for a source + model that refused a level; `yes` for Claude and OpenAI, and once a request with a level was
  answered; `unknown` for LM Studio / Ollama / OpenCode / a custom endpoint until then).
- **`PUT /api/textmodel {thinking}`** takes a partial object (`{"cleanup": "off"}` changes one task and keeps the others); `422` (a fixed
  sentence, the value never echoed) for a non-object, an unknown task or an unknown level; `null` is no change. Stored as one setting,
  `text_model_thinking` (the `text_model_` prefix emits the `textmodel` change topic).
- **How a level is sent.** `auto` = the request exactly as before this setting existed (local: no field and the existing reasoning-only
  retry; Claude: adaptive thinking at effort `high`; other cloud providers: no field). Any other level: LM Studio / Ollama / OpenAI /
  OpenCode / custom endpoints get `reasoning_effort` = `"none"` (for `off`) or the level; Claude gets `thinking: {type: "disabled"}` for `off`, else
  adaptive thinking with `output_config.effort` = the level. `high` also **doubles the local token budget** (`max_tokens`; reasoning tokens
  count against it); cloud budgets are unchanged. The Built-in never thinks (always off): its levels are ignored.
- **A server that refuses the field** (400, 404, 415 or 422 to a request carrying it) gets **one** retry without it; the source + model (or
  provider id + model) is remembered as unsupported until the app restarts (one log line, no error shown; the card's note says it is ignored).
  A cloud retry is a second request: it is a failed request, normally not billed. Other statuses (401, 403, 429, 5xx) are never retried
  without the field. A reply that is only reasoning still gets the existing one retry with reasoning off, whatever the level.
- Tasks are named by the callers (`thinking_task("...")` in the app); the per-run clean-up pick (#46c) uses the `cleanup` level.

### Optional LM Studio token

One write-only token for an LM Studio with "Require authentication" on (LM Studio → Developer → Server Settings),
shared by Wording, Clean up, GPU sharing and the conversation proxy (P10 MP, built 2026-10-30).

- **Write:** `PUT /api/textmodel {lmstudio_token}` — one header-safe word (printable ASCII, no spaces, ≤ 512
  characters); `""` or `null` clears it. Anything else is `422` with a fixed sentence (`The LM Studio token must be one
  word of letters, digits and symbols (no spaces), at most 512 characters.`) — the value is never echoed, not even by
  FastAPI's own validation (the field has no pydantic bound for that reason). Saving drops the cached LM Studio probe.
- **Check while typing (A65):** `POST /api/textmodel/lmstudio-token/check {token}` asks LM Studio (the saved LM Studio Base URL, one free
  `GET /models`) whether it answers with that typed token, and saves nothing. `200 {ok: true, code: "accepted", message}`,
  `{ok: false, code: "refused" | "unreachable" | "unexpected", message}`; a malformed token is the same fixed `422` as the write (never
  echoed); `403` cross-origin; `429` after 10 a minute per client. LM Studio without authentication accepts any token, so `accepted` means
  "answered with this token". Never logged.
- **Read:** `GET`/`PUT /api/textmodel` answer only `lmstudio_token_set: bool`. No route, log line or error sentence
  ever carries the value; it lives in the `settings` table (`lmstudio_token`), read by key only, like the provider keys.
- **Use:** when saved it is sent as `Authorization: Bearer <token>` on every LM Studio call — the OpenAI-compatible
  `/v1` (`/models`, `/chat/completions`, instead of the fixed `lm-studio` key) and LM Studio's own `/api/v1`
  (`models`, `load`, `unload`, which had no header before). GPU sharing's client reads the same setting
  (`lmstudio.set_token_source`). Not saved = exactly the old behaviour.
- **401/403:** `GET /api/textmodel/models?source=lmstudio` answers `running: true, models: []` plus `auth: "refused"`
  (a token is saved) or `"required"` (none is) and `detail` = `LM Studio refused the token — check it in LM Studio →
  Developer → Server Settings.` / `LM Studio requires authentication — add its token in System → Text model (LM Studio
  token). …`; `residency` gains the same `auth` and `supported: null` (never "too old"). A chat call that is refused
  is `502 "<host> returned 401: the server refused the request — check the LM Studio token in System → Text model."`
  (LM Studio's own text is not repeated). `GET /api/gpu-share/lmstudio` answers `502 lmstudio_unreachable` with the
  same sentence. The card shows the field red and the badge `Token refused` / `Needs a token` in red.

## Line editing and suggestions
One transcript line can be corrected in place. **Only a finished job's original transcript is editable**:
timestamps, speaker and marks never move; the stored text does, so exports, Copy, documents and the word
index see the saved line at once. A/B compare runs (`parent_id`) are evidence, not a transcript you own:
they answer `404` (like the console's missing pencils). A queued/running job answers `409` (its text is
still streaming). **A saved line is guarded on the text it was read from**: if another save (or a retry /
refilter) changed the line in between, the PATCH answers `409 "the line changed while you were editing it;
reload the transcript"` and nothing is written — two clients can never both commit an Undo to text the
owner never saw.

**Live:** there is deliberately **no** Live check on these routes, because there is nothing to check — a
Live session has no job id and its transcript is a browser-side draft, so no job can be "owned" by Live.
The console hides the pencils while a session records (design 39 rule 1); the backend stays honest rather
than inventing a job↔session relation. (A client comment that promises a 409 "while Live is recording" is
wrong — update it to the console rule.)

| Method | Path | Body / query | Returns |
|---|---|---|---|
| PATCH | `/api/jobs/{id}/segments/{idx}` | `{text}` | `SegmentEdit`; `404` unknown job/line or an A/B run, `409` not finished, `422` empty or > 2000 characters |
| GET | `/api/jobs/{id}/edits` | | `[{idx, from, to, at}]`, oldest first (`[]` for a job nobody edited); `404` unknown job |
| GET | `/api/vocabulary/candidates` | | `{items: Suggestion[], count}` — pending suggestions, newest first, at most 20 |
| GET | `/api/vocabulary/candidates/{id}` | | `Suggestion`; `404` |
| POST | `/api/vocabulary/candidates/{id}/accept` | | `{term: Term, duplicate: false}`; `409` `code: "duplicate"` when the term is already saved (the row is resolved either way); idempotent for an accepted row |
| POST | `/api/vocabulary/candidates/{id}/dismiss` | | `204`; `404` unknown suggestion |
| POST | `/api/vocabulary/candidates/accept-all` | optional `{ids?: string[]}` | `{added, terms: Term[], skipped: [{id, why}]}`; absent `ids` = every pending row (cap 20), more than 20 explicit ids = `422`; an accepted/dismissed id is **skipped** (`why: "already resolved"`), never re-added |

```ts
interface SegmentEdit {
  idx: number; text: string;      // the saved line (whitespace collapsed to single spaces, one line)
  previous: string;               // one-step Undo: PATCH this back
  edited_at: string | null;       // null when the text was already exactly this (a no-op save)
  candidates: Suggestion[];       // suggestions this save produced ([] on a no-op or an undo)
}
interface Suggestion {            // the design spec calls it a "suggestion"; the API/database say candidate
  id: string; term: string; from_term: string;          // "Nawaf Al-Harbi" / "nawaf al harbi"
  job_id: string; filename: string; idx: number; t: number;  // `t` = the line's start, for `#/job/{id}?t=…`
  context: string;                // the edited line, for the quoted context
  edits: number;                  // how many saved edits produced this pair (2 edits = one row, edits: 2)
  score: number;                  // similarity of the two runs (0.5..1)
  status: "pending"; created_at: string; updated_at: string;
}
```

- **Validation:** `text` must be a string; whitespace (including a newline) collapses to one line; empty
  (`422 "a line can't be empty"`) and over 2000 characters (`422`) are refused. Saving the same text is a
  no-op (`edited_at: null`, no edit row, no suggestion, no stale mark). The line is **recounted** with the
  job's other segment counts (a word count feeds `mic_note`), and the job's `segment_count` stays right.
- **Undo is the previous text coming back.** Every save appends to `segment_edits`; the console's one-step
  Undo PATCHes `previous`. An undo also **withdraws the suggestion that the undone edit produced** — the
  analysis of that edit (A → B) is recomputed and only those pair(s) are touched, so another pending
  suggestion the same line produced earlier stays (the mistake teaches nothing; its evidence is removed,
  and a pair other saves also produced just loses one `edits`). This is why `SegmentEdit.candidates` is `[]`
  there. A redo (the same fix again) teaches again. The history is capped at 500 rows per job (the oldest
  are pruned).
- **Learning rules** (`vocabulary.analyse_edit`): only a **substitution**, of 1–4 words each side (an
  insertion or a deletion teaches nothing), the whole line not a rewrite (similarity ≥ 0.5), the two runs
  similar (≥ 0.5), and the corrected run **name-like**: a Latin word with a capital (`Nawaf`, `SABIC`,
  `GoDaddy`, all-caps and mixed case included), or an Arabic word of 3+ letters once harakat are removed.
  It is a **name** test, not a spell-checker: a plain lowercase fix (`recieve` → `receive`), a plural
  (`budget` → `budgets`), sentence-initial capitalisation (`hello` → `Hello`), a filler/stopword fix
  (`yes` → `yeah`) and a term with a comma are ignored. The owner's spelling is kept (case, hyphen);
  `score` is the similarity. At most 5 suggestions per save.
- **Never automatic:** a suggestion is stored in `vocab_candidates` (`status="pending"`), is not part of the
  prompt and is not counted by the vocabulary meter. `accept` writes the term (`source: "learned"`, `lang`
  `"ar"` for an Arabic term, else `null`); `accept-all` may push the prompt over its budget exactly like a
  manual add (the meter reports what does not fit, nothing is dropped silently).
- **Duplicates** are the vocabulary's own rule (`casefold()`, so punctuation still counts): accepting a term
  that is already saved answers `409` with `code: "duplicate"` and resolves the row as accepted — the
  console shows "Already in your vocabulary", never an error loop.
- **Dismissed** rows are kept (`status="dismissed"`) so the same pair cannot resurface immediately; a new edit
  of the same pair reopens it after **7 days**. An accepted pair reopens if its term is deleted from the
  vocabulary. The table is bounded: only the newest **20 pending** rows are kept (the panel's cap), and
  accepted/dismissed rows are dropped after **90 days**.
- **Where learning is skipped:** A/B compare runs (`parent_id`) and `/v1`/`/openai/v1` jobs (`source="api"`) —
  another model's wording and an external client's transcript are not the owner correcting Whisper.
  Clean-up text, variants, imports and Live are not editable paths, so they never teach anything either.
- **Clean-up goes stale (design 39c):** a saved edit on a job with a stored cleaned copy flips it to
  `status="stale"` with `lines_edited = N` (one per distinct line). The Cleaned view and the Download menu
  say `N lines edited since the clean-up`, `⋯ → Clean up again` refreshes it, and exports/documents that
  follow Cleaned keep serving the stored copy (marked stale) until the owner re-runs the clean-up (open
  question 8, owner's answer: mark stale, do not flip exports back). An **Undo that restores the text the
  copy was made from** clears that line again (and `done` comes back at 0). Edits that land *during* a run
  stay marked when it finishes, because the copy was made from the earlier text. A failed re-run keeps the
  previous copy and its `lines_edited`.

## Translate with

How speech becomes English, on `GET`/`PUT /api/textmodel` next to the Text model fields (`PUT` is partial; an invalid value is `422`):

```json
{"translate_engine": "text" | "whisper",              // default "text"
 "translate_source": "same" | "lmstudio" | "ollama" | "cloud",   // default "same" = the saved Text model
 "translate_model": ""}                               // used when translate_source != "same"
```

- `text`: the text model translates (`/v1/audio/translations`, dictation re-runs, `/v1/text/translate` and the console's `task=translate`). `translate_source`/`translate_model` override the saved Text model for translation only, using that source's saved Base URL; `cloud` works only with `text_model_cloud_allowed`, else `409`. A missing/failing text model is an error, never a switch to Large-v3.
- `whisper`: Large-v3's speech-translate task (the old path); `409 model_not_installed` when it isn't downloaded. No text-model call.
- Console `POST /api/jobs task=translate`, engine `text`: the job transcribes with the normal model, then each line is translated keeping its start/end (`model_note` "transcribed by <model>, translated by <label>"; `source_text` = the transcript; an English recording is left as is, "already English"). On failure the transcript stays and `model_note` is "Couldn't translate — <reason>". Engine `whisper`: unchanged (Large-v3).

## Dictation translation

Whisper's second task, used by the P8 dictation clients (Linux/Wayland `dictate/linux/dictate.sh --translate`
and the Mac menu-bar app): speak Arabic (or any language), get **English** text typed at the cursor. A target
other than English goes through `/audio/transcriptions` and then the text model — see "A chosen target language"
below.

- **Endpoint:** `POST /v1/audio/translations` and `POST /openai/v1/audio/translations` — the transcription
  contract (same fields, formats, queue, auth, error shapes), with `task=translate`. See
  "OpenAI- and Groq-compatible" above.
- **Order (owner, 29 Oct, final):** `/v1/audio/translations` = Whisper transcribes → English is returned as is →
  else the System → Text model translates (local sources only, 30–90 s by length) → else **Whisper Large-v3**
  translates the audio in a hidden child job that runs next; 409 `model_not_installed` when Large-v3 is needed and
  missing. One take = one History row showing the English. Details, notes and errors: "OpenAI- and
  Groq-compatible" above. The clients are unchanged.
- **Console jobs** (`POST /api/jobs task=translate`, retry) are a different feature — a whole recording translated by
  Whisper with per-segment timestamps — and keep Whisper's translate task, on **Large-v3** whenever Turbo was asked
  for (Turbo was trained on transcription only): `model_note` "large-v3-turbo can't translate — translated with
  large-v3", `409` with "download Large-v3 in System → Workers & models" when it isn't downloaded. An A/B compare
  with Turbo on a translation is `409`. Retry keeps Large-v3.
- **Job:** `task: "translate"` on the `Job`/`JobDetail` shape (default `"transcribe"`; the column is additive, so
  every job from before P8 reads back as a transcription). `POST /api/jobs` also accepts `task` (422 on anything
  else). Retry and A/B compare carry the task to the new job.
- **Prompt:** a translation job never gets the Arabic lead-in (`rules.prepare_prompt(task="translate")`): that
  lead-in asks Whisper to keep writing Arabic. The saved vocabulary block is still sent when the job is a console
  job or a Live-session-style call; `/v1` and `/openai/v1` keep the client's own prompt (P3.8 D5) — which is how
  the dictation script sends the owner's terms.
- **Worker:** identical contract on both halves (see "Worker"): native `X-Options {"task": "translate"}` →
  `mlx_whisper.transcribe(task="translate")`; `openai_compatible` → `POST {url}/audio/translations` with
  `task=translate` (our CUDA worker: `server.py`, `_run`/`_infer` `task=translate`). A transcription's request is
  unchanged (no `task` key), so existing clients see byte-identical traffic.
- **English target stays on Whisper's task.** `/audio/translations` is what the dictation clients use when the
  target is English: one call, no text model, and better at speech→English than a text model. Every **other**
  target is the section below.
- **Mid-clear `503`.** A dictate call can land while the owner is clearing the history; the app then answers `503`
  `history is being cleared — try again in a moment` (see "Clear all history"). The client should say "the app is
  clearing its history — try again in a moment" and offer a retry, **not** blame the worker: the worker is fine,
  the take was simply not queued.

### A chosen target language

`POST /v1/text/translate` and `POST /openai/v1/text/translate` (one handler on both prefixes) translate a piece
of **text** with the selected text model (System → Text model, P3.8 S5). The dictation clients transcribe first
(`/audio/transcriptions`, language auto-detected) and send the transcript here; the Mac menu-bar app consumes the
same contract.

```jsonc
// request — unknown fields are refused (422); `source` may be a code, or null / "auto"
{ "text": "Good morning, the budget is ready.", "target": "ar", "source": "en" }
// 200 — translated
{ "text": "صباح الخير، الميزانية جاهزة.", "target": "ar", "source": "en",
  "model": "qwen2.5-7b-instruct", "engine": "local", "skipped": false }
// 200 — source == target: the text comes back untouched, the model is never called
{ "text": "مرحبا", "target": "ar", "source": "ar",
  "model": "qwen2.5-7b-instruct", "engine": "local", "skipped": true }
```

- `model` is the saved model name (for Built-in, the model the Mac worker reports); `null` when none is set.
- `engine` is the source the text model is configured for: `local` (LM Studio or Ollama), `builtin` (the Mac's
  MLX model) or `cloud`.
- `skipped: true` only when `source == target` (both non-null): the stripped text is returned and no model is
  needed, so this works even with no text model configured at all.
- **Target languages** — lowercase ISO 639-1 codes from a fixed allowlist (`translate.py`): `en` English, `ar`
  Arabic, `fr` French, `es` Spanish, `de` German, `it` Italian, `pt` Portuguese, `nl` Dutch, `tr` Turkish, `ru`
  Russian, `uk` Ukrainian, `pl` Polish, `fa` Persian, `ur` Urdu, `hi` Hindi, `zh` Chinese, `ja` Japanese, `ko`
  Korean, `he` Hebrew, `sv` Swedish, `id` Indonesian, `cs` Czech, `ro` Romanian, `el` Greek, `vi` Vietnamese,
  `th` Thai. `source` takes the same list (null or `"auto"` = the client does not know). Both are
  case-insensitive; the response always echoes the lowercase code.
- `text` is stripped; one request carries at most **20 000 characters** (the client splits a longer dictation).
- **Errors** (the dictation clients show `error` verbatim):
  - `422` `{"error": "text is required", "detail": "text must not be empty"}`.
  - `413` `{"error": "text is too long (max 20000 characters)", "detail": …}`.
  - `422` `{"error": "unsupported target language: xx", "detail": "target must be one of: en, ar, …"}`; an
    unknown `source` answers `{"error": "unsupported source language: xx", …}`.
  - `409` `{"error": "No text model is configured — pick one in System → Text model", "detail": "<the text
    model's own reason>"}` — no model selected, Built-in unavailable, cloud switched off.
  - `502` `{"error": "Couldn't translate — <reason>", "detail": "<reason>"}` — the model failed, timed out or
    returned nothing. `error` keeps that exact prefix (the client does not double it), and user:pass in a Base
    URL is scrubbed from the reason.
- **The text model's own lifecycle (#54).** The call is wrapped in the same residency scope a clean-up run uses:
  when "Unload Whisper while cleaning up" is on, the worker releases Whisper **before** the model is called (it
  reloads on the next transcription); an LM Studio source is loaded **only if it was not loaded already**, and the
  instance the app created is unloaded when the call ends (a model the owner loaded himself is left alone, and gets
  no `ttl`). A model that cannot be loaded is the `502` above with the server's own sentence and no text is sent.
  Built-in and cloud sources make no LM Studio call and never release Whisper themselves.
- **Vocabulary is server-side.** The client sends only the text: when the vocabulary is on, the app appends one
  line to the translator instruction — `Keep these terms exactly as written and do not translate them: …` — built
  from the saved terms (whole terms only, capped by the vocabulary budget and at 50 terms).
- **Auth is the audio routes' own.** The optional access password covers both paths like every other route, and
  when `API_KEY` is set the request must also carry it (`Authorization: Bearer <API_KEY>`) — checked before the
  model is called, so a LAN client can never spend the owner's provider key on a cloud text model. The access
  password is accepted as a credential too (Basic or Bearer), so with both set either one works. A missing or
  wrong key is `401 {"error": {"message": "invalid API key", "type": "authentication_error", "code":
  "invalid_api_key"}}`, the same shape as `/audio/*`; with no `API_KEY` the route is open as before.

- **One-call translate + clean-up (GS-3, built 2026-10-29).** The request takes an optional `style`
  (`light` | `standard` | `formal`, case-insensitive). When set, the translator instruction gains the dictation
  clean-up's style line (`While translating, also clean the text up. Style: …`), so a non-English translate take
  makes **one** model call, and the `200` answer echoes `"style"`. Without it the prompt and the answer are
  byte-identical to before. A bad value is `422 {"error": "unsupported style: <x>", "detail": "style must be one
  of: light, standard, formal"}`. `skipped: true` (source == target) never cleans: a client that wants clean-up
  then calls `/v1/text/cleanup` with the same text.
- **`gpu` (GS-1, additive).** When GPU sharing freed or refused something for the call, the answer carries the
  same `gpu` block as `/v1/text/cleanup` (below). It is absent when nothing needed doing (fits, off, another
  source), so an old client sees the old body.

### Dictation clean-up

`POST /v1/text/cleanup` and `POST /openai/v1/text/cleanup` (one handler, both prefixes) clean a dictated text
before it is pasted, with the selected **local** text model (System → Text model). The dictation clients transcribe
first (`/audio/transcriptions`) and send the transcript here; on any failure they paste the transcript as spoken
(owner decision 2, `Pasted as spoken — <reason>`). Plan: `docs/plans/GPU-SHARING-PLAN.md` §4.

```jsonc
// request — unknown fields are refused (422)
{ "text": "um so the uh meeting is is moved to to tuesday at ten", "style": "light",
  "language": "en", "timeout_sec": 15 }
// 200 — cleaned
{ "text": "So the meeting is moved to Tuesday at ten.", "cleaned": true, "style": "light", "language": "en",
  "model": "qwen3.5-2b", "engine": "local", "sec": 1.42,
  "gpu": { "policy": "smart", "outcome": "fit", "line": null, "actions": [], "free_before_mb": 26105,
           "free_after_mb": 26105, "load_sec": 1.1 } }
// 200 — a guard refused the reply: the input comes back, paste it silently (the reason is for the log)
{ "text": "<the input, stripped>", "cleaned": false, "reason": "guard:length", "style": "light", … }
```

- **Fields.** `text` (required, stripped, ≤ 20 000 characters); `style` (required): `light` = punctuation,
  capitalisation, filler sounds (um/uh/يعني as a filler) and stutters, no rewording · `standard` = light plus false
  starts, repeated words, spoken self-corrections ("no, I mean Tuesday" → "Tuesday") and obvious grammar, wording
  kept · `formal` = standard plus a polished formal register, same meaning, same language, nothing added;
  `language` (optional): `auto`/null or a code from the translation allowlist — echoed, never used to translate;
  `timeout_sec` (optional, a JSON number — `"15"` or `true` is `422 bad_request` — 3–120, default **30**): the **server's** deadline for the whole call, GPU swap and model
  load included. The clients send `CLEANUP_TIMEOUT_SEC` and wait 2 s longer themselves.
- **Prompt (locked).** The dictation is data, never an instruction (not answered, requests inside it are not
  followed); the language is kept exactly as spoken (Arabic stays Arabic, mixed stays mixed, never translated); the
  reply is the text only. When the vocabulary is on, one line pins the terms: `Spell these terms exactly as written:
  …` (whole terms, the vocabulary budget, ≤ 50). `max_tokens = min(8192, 256 + len(text) // 2)`.
- **Guards** (`cleaned: false`, the input is returned): `guard:empty` (nothing left after removing quotes, a code
  fence and one leading preamble line such as `Here is the cleaned text:` / `إليك …:` — never when the dictation
  itself began with those words — compared word by word, so "here are the items" punctuated into "Here are the
  items:" stays); `guard:echo` (the reply is the dictionary recited back); `guard:length` (longer
  than 1.6 × input + 40 characters — formal 2.0 × — or, for an input of **8 words or more** (words counted the
  same way in Arabic and English), shorter than half the input (formal: 35 %): a summary or an answer; a short
  filler take such as `Um, uh, yes.` → `Yes.` is a real clean-up, owner option A). Known limit: a long take whose
  spoken self-correction legitimately halves it ("Let's meet on Monday, no wait, I mean Tuesday at the usual
  place" → "Let's meet on Tuesday at the usual place" is fine, but a heavier correction can fall under the half)
  comes back `cleaned: false` and is pasted as spoken — the owner chose option A and the rule is not loosened further; `guard:language` (the Arabic-script share of the letters moved by more than 0.4: a translation).
- **Errors** — `{error, code, detail}`; the clients show `error` verbatim or map `code`:
  - `422 text_required` · `413 text_too_long` · `422 bad_style` · `422 bad_language` · `422 bad_timeout` ·
    `422 bad_request` (an unknown field or a value of the wrong type — the same `{error, code, detail}` shape).
  - `422 dictionary_echo` `{"error": "Heard only your dictionary words — nothing to paste"}` — the **input** is the
    vocabulary recited back (≥ 3 terms, ≥ 70 % of the words are terms or the prompt's lead-in, and it reads as a
    list with `,` or `،`). Nothing is pasted; no model is called.
  - `409 no_text_model` `{"error": "No text model is configured — pick one in System → Text model", "detail":
    <reason>}` — no model, Built-in unavailable, **or the cloud source** (`detail: "cloud needs a confirm — pick a
    local model for dictation"`): the cloud is never used for dictation (D3, decision 5).
  - `502 model_failed` `{"error": "Couldn't clean up — <reason>"}` (credentials scrubbed from the reason).
  - `504 timeout` `{"error": "Clean-up took longer than <N> s"}` — sent at the deadline (≤ 0.25 s later), well
    inside the client's own `timeout + 2 s`. The call is cancelled; the scope's `finally` still unloads the LM Studio
    instance the call loaded, in the background if it needs longer.
- **Lifecycle.** The model call runs inside `gpu_share.for_text(task="dictation-cleanup")`: the #54 residency (load
  only if not loaded, unload only ours) plus the GPU sharing policy below. `gpu` is that decision's summary (`null`
  for Ollama, Built-in, or a domain that shares nothing).
- **Auth** is `/v1/text/translate`'s: the password middleware plus the `API_KEY` check (`401 invalid_api_key`).
  Nothing is logged or stored: not the text, not the reply. (P8.1: the text and the outcome are **stored** when the
  call carries a known `X-Dictation-Id` and "Keep dictation history" is on — see "P8.1 — Dictation history".)

## GPU sharing

One app-side base (`gpu_share.py`) decides, from live memory numbers, whether the next text task fits next to what
is resident, and what may be unloaded if not. Plan: `docs/plans/GPU-SHARING-PLAN.md` §3. Behind the access password; the
two writes also refuse a cross-site browser request (`403`, `check_origin`). Opening the card reads the worker's
`/health` and LM Studio's list once — never a model call.

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/gpu-share` | — | `{policy, may_unload, rule, protected, worker, worker_options, margin_mb, min_resident_sec, source, applies, domain, memory, footprints, events}` |
| PUT | `/api/gpu-share` | `{policy?, may_unload?, rule?, protected?, worker?, margin_mb?, min_resident_sec?}` | the same state · `422` on any bad value (nothing written) |
| GET | `/api/gpu-share/lmstudio` | — | `[{key, display_name, type, size_bytes, loaded: [{instance_id, ours, in_flight, claimed, loaded_sec (null = loaded before the app first looked)}]}]` · `409 lmstudio_too_old` / `no_lmstudio` · `502 lmstudio_unreachable` |
| POST | `/api/gpu-share/lmstudio/unload` | `{instance_id, force?: bool, confirm?: bool}` | `200 {ok, instance_id, model, freed_mb, sec, forced}` · `404 not_loaded` · `409 answering` · `422 confirm_required` |

- **`policy`** `off` | `smart` (default) | `always`. Off: nothing is unloaded (#54 still loads/unloads *our*
  instance). Smart: if `free − margin_mb ≥ need` nothing happens; otherwise free, in order, our Whisper models →
  idle LM Studio instances we loaded → idle instances whose model is in `may_unload`, until it fits. Always: before a
  text task every Whisper model is released (the old `unload_whisper: true`). A task that still does not fit runs
  anyway (`didnt-fit`: LM Studio offloads to the CPU) — never a failure on a guess.
- **Never evicted:** an instance this app is talking to (`in_flight > 0`); another client's instance whose model is
  not in `may_unload` (empty by default = only models this app loaded — LM Studio publishes no "generating" state,
  GS-0); a model another running task has **claimed**; with Smart, anything first seen less than `min_resident_sec`
  (0–120, default 10) ago (a model we unloaded and that came back counts as new); Whisper — in **every** policy —
  while that worker runs a transcription job (all its chunks, also between two), has a live session open, or
  answers busy/`409` (`kept:worker-busy`).
- **`domain`** `{worker_id, worker_name, lm_base_url, lm_host, shared, why}` — the worker (default, or
  `worker`) and the saved LM Studio address. `shared` when both are "this machine" (`host.docker.internal`,
  `127.0.0.1`, `localhost`, the container's gateway) or the same host; `worker: "<id>"` forces it on (`why:
  "chosen on the card"`), `worker: "none"` off. Not shared = the policy does nothing (`why: "LM Studio is on
  another machine — nothing to share"`).
- **`memory`** `{kind: vram|unified|null, total_mb, free_mb}`. CUDA: `vram_free_mb`. Unified (a Mac): an estimate
  — 75 % of RAM minus the worker's active memory minus LM Studio's loaded models (macOS gives no free-page figure);
  `null` when unknown, and then Smart frees only our Whisper (never an LM Studio model on a guess).
- **Bug batch (31 Oct) — the idle rule.** `rule` `idle` (default) | `allow_list`; `protected` ≤ 50 exact model keys
  (no `*`). `idle`: any LM Studio model may be unloaded **except the protected ones**, never one with a request in
  flight, never a claimed one, and with Smart never one loaded less than `min_resident_sec` ago. Models this app or
  the LM Studio proxy loaded are freeable with an empty list too, but **`protected` always wins**: a protected model
  is never freed, also one the proxy loaded. **"Idle" only knows requests that go through this app or its proxy**:
  a model used directly in LM Studio's own window can look idle and be freed; protect it to keep it. Wyoming
  without an allow-list **now follows the idle rule too — behaviour change: an utterance frees an idle foreign
  LM Studio model (unless protected) like any other speech task, where it used to fail with the 507.** Protect a
  model to keep it.
  `allow_list` is the old rule (only `may_unload` keys). **Migration** (derived, never written): a saved `rule` wins;
  else `may_unload` of exact keys → `allow_list` (everything not on it stays effectively protected), `["*"]` or `[]`
  → `idle` with nothing protected. `PUT may_unload` from an older client sets `rule` the same way (keys →
  `allow_list`, `["*"]`/`[]` → `idle`); `PUT protected` or `rule` set it explicitly (422 on a bad value). A
  protected model shows as `kept: protected` (`outcome: "kept:protected"`). Every speech/TTS decision that gets past
  the "it fits" check records an event, also when nothing could be freed. An idle voice model's declared size counts
  as room minus a 400 MB margin.
- **`worker_options`** (BUG-12) `[{id, name, default, same_machine}]` — what "Share memory with" may offer: enabled
  workers that answer and apply to this host; never an offline worker nor the Mac-only builtin on a non-Mac host.
  `same_machine` comes from the real detection (URLs + the host's own addresses). `PUT worker` with a
  worker that is unknown or does not apply to this host → `422`; an enabled worker that is merely offline is
  accepted (it may come back) and is just not offered in `worker_options`.
- **`margin_mb`** 0–4096 (default 600). **`may_unload`**: ≤ 50 LM Studio model keys, or the single wildcard
  `"*"` = **any** model LM Studio has loaded (the owner's "auto unload all"): it expands to the loaded models of
  the snapshot the decision runs on, while `GET`/`PUT` keep showing `["*"]`. Only the "the owner allows this
  model" test is widened — an instance that is answering (in flight through this app), claimed by a task, or
  (Smart) loaded less than `min_resident_sec` ago is still kept. Any other pattern (`"**"`, `"qwen*"`) is `422`.
- **`footprints`**: learned
  `[{domain, model, ctx, mb, at}]` (≤ 20), measured from a real VRAM reading after our own load — only when the
  decision said it fits (a CPU-offloaded load teaches nothing), the load took ≥ 3 s (the worker caches nvidia-smi
  3 s), and never below 70 % of the estimate.
- **`events`** (memory only, the last 50, no text content): `{at, task: clean-up|translate|dictation-cleanup|transcription|live|wyoming|manual,
  kind: text|speech, domain: {worker_id, lm_host}, policy, need: {model, mb, resident}, memory, free_before_mb, free_after_mb,
  actions: [{target: whisper|lm, model, name, who: ours|lmstudio, ok, gb_freed, unload_sec, kept?, error?}], kept:
  [{target, model, who, why}], fits, load_sec, reload_hint_sec, outcome: fit|freed|didnt-fit|unknown-memory|
  kept:answering|kept:not-allowed|kept:worker-busy|forced, reason, sec, line}`. `line` is the pill / Last-requests
  wording (#56i): `freed Whisper large-v3 · 3.8 GB · 0.6 s`, `freed qwen3.8-4b · 5.3 GB · 1.2 s`,
  `kept: LM Studio was answering`, `didn't fit — ran partly on CPU` (text), `didn't fit — the speech model could
  not load` (speech, BUG-7), `force unloaded <model>`; `null` when nothing happened.
- **The `gpu` block** in `/v1/text/cleanup` and `/v1/text/translate` answers: `{policy, outcome, line, actions:
  [{model, name, who, ok, gb_freed, unload_sec}], free_before_mb, free_after_mb, load_sec}`.
- **Unload / Force unload** (the card, #56d4). Without `force` it is refused `409 answering` while the app is
  talking to that instance or a task has claimed it; `force: true` needs `confirm: true` (`422 confirm_required`)
  and logs a `forced` event. The automatic paths never force.
- **`unload_whisper` is an alias for one release.** Migrated once, on the first read when `gpu_share_policy` has
  **no row at all** (a stored odd value or a failed read means Smart for now and nothing is written): `true → always`, `false → off`, unset/`null → smart`, then persisted. Both keys are written together
  from then on: `PUT /api/textmodel {unload_whisper}` sets the policy (`true → always`, `false → off`, `null →
  smart`) and `GET /api/textmodel`'s `unload_whisper` (and `builtin.unload_whisper` for the Built-in, which maps
  Smart to the band's default) reads the policy back. A clean-up run records `gpu_policy` next to
  `unload_whisper`.
- **Where it runs:** every clean-up run, `/v1/text/translate` and `/v1/text/cleanup` on an LM Studio source (the
  card's Test never asks) — and, since BUG-7, the **speech side**: a queued transcription (`/api/jobs`,
  `/v1/audio/transcriptions`), a Live session opening on a worker and a Wyoming STT listener's utterance
  (`utterance.WhisperEngine`) ask `gpu_share.prepare_speech` before the worker loads its model.
- **The speech side (BUG-7, laptop 30 Oct).** Before the worker loads a speech model, the app reads the worker's
  `/health` once and takes that model's own `models[].need_mb`. If `vram_free_mb` already covers
  `need_mb + margin_mb` — counting the resident Whisper the worker swaps out itself, and only that model's
  **weights** (its CUDA context stays in the process and is not returned to the card, so `need_mb` would
  over-count the room) — nothing happens and LM Studio is not even listed; on a unified-memory worker the first
  snapshot has no free-VRAM budget, so the LM list is read once (the Mac is not used as an HA host in this setup,
  owner 30 Oct). Otherwise the LM Studio part of the same plan runs (our idle instances first,
  then `may_unload` ones, by `instance_id`; never one that is answering or claimed, and with Smart never one
  loaded less than `min_resident_sec` ago), the free VRAM is re-read, and one event is recorded with
  `task: transcription|live|wyoming`, `kind: speech`. **"Answering" means requests through this app** (its own
  in-flight count): Home Assistant pointed straight at LM Studio's `:1234` is invisible here, and a `may_unload`
  model it is using at that moment can still be unloaded. Nothing is decided when the policy is `off`, `worker` is `none`,
  `may_unload` is empty, the domain shares no memory, the model is already resident, the worker publishes no size
  for it, or its row is `present: false` (not installed); an unreachable LM Studio is logged once and never
  guessed at. The decision waits at most ~2 s for the domain lock (a clean-up holds it across its LM Studio load,
  up to 180 s): a held lock means no decision, never a delay for the job, the Live session or the voice command.
- **What it frees is not reloaded by the app.** LM Studio's own JIT loads a chat model again on Home Assistant's
  next request (so a normal HA chat comes back on its own); a model HA **loaded explicitly** stays unloaded until
  HA loads it again. There is no reload call in this path.
- A failure here never fails the transcription, the Live session or the utterance — the worker's own
  `507 vram_insufficient` stays the honest answer.
- **Worker fields it reads (additive, both workers, GS-2):** `/health` `models[].need_mb` (CUDA: weights + the
  CUDA context, the pre-flight's own figure; native: weights + 300 MB with `need_mb_estimated: true`) and
  `models[].last_load_ms` (the last load in this process, else `null`); the native `POST /unload` also answers
  `freed_mb` and takes `{"model": id}` to release one model.

## Home Assistant (Wyoming) listeners

Listeners are stored rows (`wyoming_listeners`) served by the app process, one TCP port each (protocol: MW1,
`wyoming_server.py`). One table holds speech-to-text (`type: "stt"`, engine `whisper` | `parakeet`, P11 S3) and text-to-speech
(`type: "tts"`, engines `paradee` | `supertonic`; `lfm3` was retired in Supertonic S5) rows; since MT a `tts` row binds and speaks (see "Text-to-speech"
below); a row whose engine has no factory would show `state: "error"`, `reason: "engine_unavailable"`. Plan: `docs/plans/WYOMING-PLAN.md` §3.3–3.6, §5, §6.
Behind the access password; every write also refuses a cross-site browser request (`403`, `check_origin`).
Errors: `{error, detail, code, field?}` (`field` names the input; absent for `too_many_listeners`). Unknown body
fields and non-boolean flags are `422` from request validation (no `code`). **Nulls:** on POST and PATCH an
explicit `null` for `enabled`, `allow_any`, `keep_in_history`, `vocabulary`, `allow`, `type`, `name`, `port`,
`language` or `engine` is ignored (the same as leaving the field out: the default on POST, unchanged on PATCH).
`null` stays meaningful for `worker_id` (the default worker), `model` (the default model), `voice` and
`fallback_model`.

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/wyoming` | — | `Overview` |
| POST | `/api/wyoming/listeners` | `ListenerBody` (`name`, `port` required) | `201 ListenerInfo` (started when enabled) · `422` |
| GET | `/api/wyoming/listeners/{id}` | — | `ListenerInfo` · `404 not_found` |
| PATCH | `/api/wyoming/listeners/{id}` | any `ListenerBody` fields | `ListenerInfo` (only this listener restarts) · `404` · `422` |
| DELETE | `/api/wyoming/listeners/{id}` | — | `204` (stopped, port freed, its Last requests forgotten) · `404` |
| POST | `/api/wyoming/listeners/{id}/start` | — | `ListenerInfo` (`enabled` saved as true; also retries a port that was in use) · `404` · `422` (e.g. the port left a changed `WYOMING_PORTS`) |
| POST | `/api/wyoming/listeners/{id}/stop` | — | `ListenerInfo` (`enabled` saved as false; never fails) · `404` |
| POST | `/api/wyoming/listeners/{id}/test` | — | stt `{info_ok, languages, transcript_ok, latency_ms, error}` · tts `TtsTest` (MT) · `404` · `409 not_listening` / `409 engine_unavailable` |
| GET | `/api/wyoming/listeners/{id}/test.wav` | — | MT: the last tts Test's audio (`audio/wav`, memory only) · `404 not_found` |

- **`Overview`** `{bind, ports: {from, to}, published, peer_visible, platform: darwin|linux|unknown, warnings[],
  limits: {max_listeners, max_conn, max_conn_total, idle_sec, max_conn_sec, max_utterance_sec}, reserved_ports[],
  presets[], listeners: ListenerInfo[]}`. `bind`/`ports` are `WYOMING_BIND`/`WYOMING_PORTS` (read-only; a bad
  range falls back to `10310-10319` with a log warning and the `bad_port_range` warning). `published` =
  `WYOMING_PUBLISHED=1`, which `deploy/compose.wyoming.yml` sets through `environment` together with the very
  `WYOMING_BIND` / `WYOMING_PORTS` it publishes (compose reads the shell first, then `.env`), so the app and the
  publish always agree. `peer_visible` is true only on Linux: false on a Mac (Docker Desktop shows LAN callers as
  its gateway) and when the platform is `unknown`.
- **`warnings`**: `mac_peer_hidden` (platform darwin) · `peer_unknown` (platform unknown: whether callers' real
  addresses are visible is not known) · `bad_port_range` (`WYOMING_PORTS` is set but invalid: the app uses
  `10310-10319` while compose publishes the raw value; fix `.env`) · `not_published` (an enabled listener but the
  override is not enabled) · `lan_open:<id>` (LAN bind + `allow_any`) · `needs_allowlist:<id>` (LAN bind, empty
  allowlist, no `allow_any`).
- **`presets`** `[{key, type, name, port, language, engine, model, voice, available, reason}]`: `speak_en` tts :10200 en `paradee` voice
  `af_heart` (model `paradee-8m-v1.2`) · `speak_ar` tts :10201 ar `supertonic` voice `ar_female` (model
  `supertonic-3`) · `assist_en` stt :10300 en Whisper `large-v3` · `assist_ar` stt :10302 ar Whisper `turbo-ar`
  (`large-v3` on a Mac or cloud default worker), in that order (owner layout, 10 Nov; a port outside `WYOMING_PORTS`
  or already used becomes the lowest free port in the range). Earlier notes about `assist_en` on Parakeet are superseded. **`speak_en_lfm3` was removed in Supertonic S5** (LFM3 is retired
  from the app). `available` = the engine exists in this build and the preset is not gated; `reason` = null (no preset is
  gated any more).
  Nothing is seeded, enabled or downloaded; a preset is just a filled-in POST (the allowlist rules apply on save).
  **The ports above are the defaults; the reported `port` follows `WYOMING_PORTS`** (BUG-9): a preset keeps its default
  when it is in the range, not reserved and not used by a listener, else it gets the lowest such free port not already
  given to an earlier preset (distinct, deterministic); with no port left it is `available: false, reason: "no_free_port"`.
- **`ListenerBody`** `{type?, name?, enabled?, port?, language?, engine?, model?, worker_id?, fallback_model?,
  voice?, allow?, allow_any?, keep_in_history?, vocabulary?}`. Create defaults: `type stt`, `enabled true`,
  `language en`, stt `engine whisper` + `model turbo` + `vocabulary true`; tts `vocabulary false`;
  `keep_in_history false`, `allow []`, `allow_any false`.
- **`ListenerInfo`** = the row `{id, type, name, enabled, port, language, engine, model, worker_id,
  fallback_model, voice, allow, allow_any, keep_in_history, vocabulary, created_at, updated_at}` plus `state`
  (`listening` | `off` | `error`), `reason` (`engine_unavailable` | `needs_allowlist` | `port_in_use` |
  `bind_failed` | null), `info_languages` (what `info` advertises: `["en"]`, `["ar"]`, auto `["ar","en"]`),
  `connections`, `denied`, `last_denied {at, peer}`, `refused_cap`, `closed_lifetime` and `recent[]`. Counters
  and `recent` are memory only and survive an edit/restart of the listener (not an app restart or a delete).
- **`recent`** (≤ 20, newest first): `{at, peer, audio_sec, language, engine, model, worker, fallback_from,
  latency_ms, outcome: ok|silent|offline|busy|model_missing|timeout|error|bad_format|no_vram, chars, heard, gpu,
  model_requested, fallback_reason, language_probability}` (the last three are P11 S3, see "Parakeet routing"; `model` is the
  model that answered).
  `heard` is the recognised text (owner decision 14 / #56i) — **memory only, never logged, never stored** except
  in History below; `chars` its length. `gpu` is null until MW4. Denied and capped connections are counted, not
  listed.
- **Validation** (`422`, first problem wins, `code` · `field`): `bad_type` · `type` (stt|tts) · `type_immutable`
  · `type` (PATCH) · `bad_name` · `name` (1–40 after trimming) · `name_taken` · `name` (ignores case) ·
  `port_out_of_range` · `port` (inside `WYOMING_PORTS`) · `port_reserved` · `port` (9000, 9001,
  10320, 10400, 1234, `APP_HOST_PORT`; 10200/10201 are free since 30 Oct) · `port_taken` · `port` (disabled rows count) · `bad_engine` · `engine`
  (stt `whisper` | `parakeet`; tts `paradee` | `supertonic` — **`lfm3` is `bad_engine` since S5**) · `bad_language` · `language` (stt en|ar since #68, `auto` is refused; `parakeet` en only; `turbo-ar` ar only; tts: `paradee` en,
  `supertonic` ar; a create without
  `language` but with a voice that speaks one language takes that language; at start-up the store (1) sets LFM3 rows
  an older build stored as `en` with no voice or an `ar_*` voice back to `ar` (QA-DR1-1) and (2) **moves every tts row
  with engine `lfm3` and language `ar` to engine `supertonic`, model `supertonic-3`** (Supertonic S3, one-time and
  idempotent: port, name, allow-list, `enabled` — a listener that was off stays off — and voice are kept, the retired
  `ar_male` becomes `ar_female`, a worker pin is dropped), **(3) Supertonic S5 (owner Q1 = B): moves every tts row still on engine `lfm3` (English) to engine `paradee`, model `paradee-8m-v1.2`, voice `af_heart`, language `en`**, keeping port, name, allow-list and `enabled`, dropping a worker pin), each step logging its count once) · `bad_model` · `model` (stt `whisper`: `turbo` | `large-v3`, aliases accepted; `parakeet`: `parakeet-v2` (default; `parakeet`, `parakeet-tdt-0.6b-v2` accepted) and a Whisper listener with a Parakeet model is refused; tts: null
  or the engine's model id, which the store always sets) ·
  `unknown_worker` · `worker_id` (null = the default worker) · `bad_fallback_model` · `fallback_model` (parakeet: `turbo` | `large-v3`, null/omitted = `turbo`, no "none") · `not_applicable` · `fallback_model` (a whisper listener has none) / `voice` (stt) · `bad_voice` · `voice` (`^[a-z0-9_-]{1,40}$` and one of the engine's voices
  **for the row's language** — `supertonic` ar: `ar_female` only; null = that language's
  default (`af_heart`, `ar_female`); changing `engine` resets `model` and, unless sent, `voice`;
  changing `language` without a `voice` keeps the voice only when it speaks the new language, else its default) · `not_for_tts` ·
  `keep_in_history` / `vocabulary` · `bad_allow` · `allow` (≤ 32 IPs/CIDRs; stored normalised and de-duplicated)
  · `bad_value` · flag (not a boolean) · `too_many_listeners` (`WYOMING_MAX_LISTENERS`, stt + tts).
- **Exposure.** Loopback is always allowed (the self-test). With a LAN `WYOMING_BIND`, a listener with an empty
  allowlist and no `allow_any` does not start (`needs_allowlist`). With a loopback bind the container's default
  gateway is trusted too. Measured on Docker Desktop 29.9.2 (2026-10-30): host clients (`127.0.0.1:<port>`) and
  `host.docker.internal` callers arrive through the publish as that gateway (e.g. `172.17.0.1` or the compose
  network's gateway) and are allowed; a container on the same bridge dialling the app's IP directly is denied.
  Never with a LAN bind: on a Mac a LAN peer such as Home Assistant also arrives as the gateway, so a per-IP
  allowlist cannot admit it by its own address — only `allow_any` would (the `mac_peer_hidden` caveat). On Linux
  the real peer address is seen and the allowlist works.
  Caps: `WYOMING_MAX_CONN` per listener, `WYOMING_MAX_CONN_TOTAL` shared, `WYOMING_IDLE_SEC` idle,
  `WYOMING_MAX_CONN_SEC` lifetime (a peer that keeps a connection open with pings is closed and counted in
  `closed_lifetime`).
- **`/test`** connects to `127.0.0.1:<port>` from inside the app, sends `describe` and one second of silence.
  Silence never reaches a worker (the engine's silence gate), so it checks the listener, not the model; the
  request shows up in `recent` as `silent` from `127.0.0.1`. `error`: `timeout` | `connect_failed` | an `error`
  event's code.
- **History** (`keep_in_history: true`, stt only, off by default): each recognised, non-empty utterance becomes a
  finished job — `source: "homeassistant"`, `filename: "Home Assistant · <name> · HH:MM:SS"` (container local
  time), `status done`, one segment `[0, audio_sec]`, `language_req` = the listener's, `language_source` `chosen`
  (en/ar) or `detected` (auto), the audio kept as `uploads/<job-id>.wav` (16 kHz mono 16-bit; retention and replay
  work as for any job). It is sent on `/api/events` and indexed for search; no completion hook runs (no automatic
  clean-up, no variants). Silent and failed requests are never stored. These jobs count in `today` but never in
  Throughput (`throughput.median_speed_x`, `speed_series`, the queue's speed estimate).
- **Env** (`.env.example`; changing them needs `docker compose up -d app`): `WYOMING_BIND` (127.0.0.1),
  `WYOMING_PORTS` (10310-10319), `WYOMING_MAX_LISTENERS` (8), `WYOMING_MAX_CONN` (4), `WYOMING_MAX_CONN_TOTAL`
  (16), `WYOMING_IDLE_SEC` (30), `WYOMING_MAX_CONN_SEC` (300). A bad number falls back to its default with a log
  warning. The range is published only by `deploy/compose.wyoming.yml`
  (`COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml`), which also sets `WYOMING_PUBLISHED=1` and passes
  `WYOMING_BIND` / `WYOMING_PORTS` to the container; `docker-compose.yml` and the `:9000` binding are unchanged.
  The override covers `app` and `app-dev`, so `make dev` (which stops `app` first) publishes the same range.

### Network access

"Let Home Assistant reach this machine" from the console (owner, 29 Oct: no `.env` editing). Two modes: `local`
(`WYOMING_BIND=127.0.0.1`, "Only this machine") and `lan` (one IPv4 address of this machine that the host helper
detected). Applying runs the host-helper action **`wyoming_network`** (`worker/wyoming-network.sh`): it writes
`COMPOSE_FILE` (+ `deploy/compose.wyoming.yml`), `WYOMING_BIND` and `WYOMING_PORTS` into `.env` and recreates the app
(`docker compose up -d --no-deps --no-build --pull never app`, the image already built). **Turn off** = `local`: the
publish stays, on 127.0.0.1 only. `APP_BIND` / `APP_HOST_PORT` are never written; the `:9000` publish is checked
before and after. The LM Studio proxy port (10320) is MP's, not part of this. Behind the access password; writes
refuse a cross-site browser request (`403`). Errors `{error, detail, code, field?}` (+ the extra keys named below).

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/wyoming/network` | — | `Network` |
| POST | `/api/wyoming/network` | `{mode, bind?, ports?: {from, to}, wait?: false, check_only?: false}` (unknown fields → plain `422`) | `202 {id, network}` (apply or dry run queued) · `202 {pending: true, network}` (`wait` while jobs run) · `200 {changed: false, network}` (already so; the helper is not called) · `422` · `409` · `503` |
| DELETE | `/api/wyoming/network/pending` | — | `204` · `404 not_found` |

- **`Network`** `{state, bind, ports: {from, to}, published, platform, peer_visible, helper: {online}, addresses[],
  default_ports: {from, to}, reserved_ports[], warnings[], jobs_running, action, pending, last_applied, fallback}`.
  `fallback` = `{previous_bind, at}` when the helper fell back to 127.0.0.1 at its start because the saved address
  was gone (`run/helper/wyoming-fallback.json`; cleared by the next good apply), else null.
  `bind` / `ports` / `published` are what this app process runs with (NetConfig).
- **`state`**: `applying` (a `wyoming_network` is queued/running) · `pending` (waiting for running jobs) ·
  `restart_needed` (`.env` — host.json `wyoming_env` — differs from what this process runs with) · `unpublished` ·
  `local` · `lan`, first match wins. A dry run never makes it `applying`.
- **`addresses[]`** `{address, iface, kind: wifi|ethernet|docker|vpn|link_local|other, usable, reason, recommended}`
  from host.json `interfaces` (the helper: Linux `ip -4 -o addr show` + `ip -4 route show default`; macOS
  `ifconfig` + `route -n get default` + `networksetup -listallhardwareports`; loopback left out). `docker`, `vpn`
  (incl. 100.64.0.0/10) and `link_local` are greyed; non-unicast addresses (0.0.0.0, multicast, 240/4,
  255.255.255.255) are never listed; `usable: false`, `reason` = the kind. `recommended` = the
  usable address on the default route, else the first ethernet, else Wi-Fi.
- **`bind_all`** = the app runs with `WYOMING_BIND=0.0.0.0` (set by hand in `.env`; state `lan`, warning
  `all_addresses`). The console never offers or accepts 0.0.0.0, but switching from it to one address or to `local`
  works, and the helper accepts a live 0.0.0.0 publish as matching such an `.env` (never a "vanished address").
- **`warnings`**: `all_addresses` · `mac_peer_hidden` (darwin: a LAN apply is allowed, but callers arrive as Docker's gateway) ·
  `peer_unknown` · `addresses_unknown` (no helper yet, or one from before MW3) · `bad_port_range`.
- **`action`** = the newest `wyoming_network` / `wyoming_network_check`: `{id, action, status, steps: [{key, label,
  status}], error, code, params: {mode, bind, ports: {from, to}}}`. Steps: apply `save` "Saving settings" →
  `restart` "Restarting the app" → `check` "Checking the ports"; dry run `preflight` "Checking the settings" (same
  words on both platforms). Progress is also `GET /api/host/actions/{id}` (which now carries `code` and `params`).
- **`pending`** `{mode, bind, ports, since, blocked}` (DB setting `wyoming_network_pending`; `blocked` =
  `{code: "listeners_outside_range", ids[]}` while a listener enabled during the wait sits outside the new range —
  the change then stays waiting until the listener is moved or stopped) · **`last_applied`** `{id, bind,
  ports, at}` from the newest done apply (status files survive the app's own restart).
- **Validation** (`422`, `code` · `field`): `invalid_mode` · `mode` · `invalid_bind` · `bind` (lan: missing, not a
  plain dotted quad, `0.0.0.0`, loopback, multicast/reserved, IPv6; local: any bind other than 127.0.0.1) ·
  `bind_not_detected` · `bind` (not in the helper's addresses — catches a placeholder) · `bind_not_usable` · `bind`
  (+ `reason`) · `invalid_ports` · `ports` (not `{from, to}` whole numbers 1024–65535, lowest first) · `port_span` ·
  `ports` (> 128; 30 Oct: was 100, so Home Assistant's usual 10200-10302 fits) · `ports_reserved` · `ports`
  (+ `reserved[]`: `reserved_ports`, i.e. 9000, 9001, 10400, 1234, `APP_HOST_PORT` and `LM_PROXY_PORT` (default 10320)). `ports` omitted = the running range.
- **Refusals**: `503 helper_offline` · `409 platform_unknown` (no host.json yet) · `409 env_differs_from_running`
  (state `restart_needed`: `.env` holds network settings this process doesn't run with — restart the app first; a
  rollback must never restore an untested `.env`; also for `check_only`) · `409 listeners_outside_range`
  (+ `ids[]`: enabled listeners outside the new range) · `409 already_pending` · `409 helper_busy` ·
  `409 jobs_running` (+ `count`; jobs `running` or `fetching` (a link import downloading) or a document being
  generated; send `wait: true` to apply automatically when they finish — queued jobs survive the restart and never
  block; with `wait` a busy helper also just means waiting, with or without jobs). A job the runner has just picked
  counts as running. While a `wyoming_network` is queued or running (and the helper is online) the queue starts no
  new job (checked before the queue scan and again after a worker is picked), for at most 20 min per apply (then
  logged and released). `check_only` skips the job/pending checks and writes
  nothing on the host (real interfaces, free ports, `docker compose config` render).
- **Wait and apply**: the host loop starts the stored change once no job runs and the helper is online and idle,
  exactly once (the setting is cleared as the request is written). `DELETE …/pending` drops it.
- **Cancel**: `POST /api/host/actions/{id}/cancel` on a **running** `wyoming_network` → `409 not_cancellable` (the
  helper ignores it too); a queued one can be cancelled. `POST /api/host/actions` still refuses both network actions.
- **Helper request** `run/helper/requests/<id>.json` = exactly `{id, action, mode, bind, ports: "10310-10319"}`;
  the helper re-checks each value against a fixed pattern (`bad_request` / `bind_not_usable` / `bad_ports`) and
  passes them as `WN_MODE`/`WN_BIND`/`WN_PORTS` environment variables, never as arguments. Status files gain
  `params` and `code`.
- **Helper error `code`s**: `bind_not_on_host` · `bind_not_usable` · `bad_ports` (more than 128 ports, or reserved:
  9000, 9001, 10400, 1234, `APP_HOST_PORT` and `LM_PROXY_PORT` from `.env`, default 10320) · `bad_request` · `env_symlink`
  (`.env` is a symlink) · `env_differs_from_running` · `port_in_use`
  (the message names the port — the range and the LM Studio proxy port on the new bind; ports the app itself
  publishes now are not a conflict) · `app_port_would_change`
  (the rendered `:9000` publish differs from the live one) · `dev_mode` (`make dev` runs) · `docker_missing` ·
  `compose_failed` (no `.env`, the render or the backup/write failed — before any restart) · `rolled_back` (the
  recreate failed, the app never answered, a port was not published or `:9000` changed — the cause is in the
  message — and `.env.wyoming-backup` was restored and the app recreated on it: "… — the previous settings were
  restored") · `rollback_failed` (that failed too: "… run make up"; the journal is kept). There is no separate
  `unhealthy` code: an unhealthy app after an apply is always rolled back.
- **Safety**: `.env` is backed up to `.env.wyoming-backup` (600, next to `.env`, git- and docker-ignored) and a
  journal `run/helper/wyoming-network.journal` is written before the edit; the edit removes only uncommented
  `COMPOSE_FILE=` / `WYOMING_BIND=` / `WYOMING_PORTS=` lines and appends one block, every other line kept; temp file
  + `chmod 600` + `mv`. The same settings again → "already applied", no restart. The check waits up to 90 s for
  `/v1/models` (200/401) on the live `:9000`, then needs every range port (and the proxy port, when published) on
  the bind; `app-tls` is restarted only when it runs. Temp files are removed by a trap. At helper start
  (`recover`): stale temp files are deleted; an interrupted apply whose ports are really published on the journalled
  bind is kept; if the app answers on the old settings the previous `.env` is restored without a restart; if the app
  is down the backup is restored and the app recreated. A saved address no longer on this machine falls back to
  127.0.0.1 (after a 20 s grace, marker `wyoming-fallback.json`) and the app is recreated if its container exists.
  `docker-compose.override.yml` is kept in `COMPOSE_FILE` when it was unset; compose file names are never globbed.
  "Published" always means the exact set: the range on the bind and no other Wyoming port (a smaller or shifted range
  on the same bind does not match). Every docker call has a timeout (30 s; the recreate 300 s → rolled back), enforced on the command's whole process
  group (TERM, 5 s, KILL). With
  Docker down at the helper's start, an interrupted apply is left for the next start. The helper marks an action
  whose process died without a final status as failed ("the action stopped unexpectedly").
- **Known limits**: the recreate stops everything the app does for ~10 s — a document generation or link import
  the owner starts *after* the check (not a queued job: those wait) is interrupted and must be retried.

## LM Studio conversation proxy

A small HTTP listener inside the app container (`lm_proxy.py`) that Home Assistant's **Local LLMs** plugin uses
instead of LM Studio's own `:1234`. It forwards to the **System → Text model** LM Studio Base URL with the one optional
LM Studio token (56n4: sent only to the host it was saved for, read per request, never cached), so there is no
second LM Studio config. Off by default. The port is **`LM_PROXY_PORT`** (default **10320**), published by
`deploy/compose.wyoming.yml` on `WYOMING_BIND` next to the Wyoming range (container port = host port).

HA config: `http://<this machine>:10320/v1` + the proxy key. Backends: OpenAI Compatible **'Conversations'**
(recommended, measured in L3), **'Responses'** and Anthropic **'Messages'**.

**Order of checks (every request):** peer allowlist (before the body; loopback always, Docker's gateway only while
the bind is loopback) → caller key → route → body → busy → LM Studio. The key comes before the route: a caller
without it gets 401 on **every** path and learns nothing about the route table (no 404 vs 405, no `load_disabled`). No proxy-side retries (HA retries 3x; every
call is forwarded once, nothing cached, so a retry is safe).

| Routes | |
|---|---|
| always passed (the key is enough) | **Chat and text:** `POST /v1/chat/completions`, `/v1/completions`, `/v1/responses` (`previous_response_id` untouched), `/v1/messages`, `/v1/embeddings`, **`/api/v1/chat`** (LM Studio's own chat), `/api/v0/chat/completions`, `/api/v0/completions`, `/api/v0/embeddings`. **Stored responses:** `GET /v1/responses/{rid}`, `POST /v1/responses/{rid}/cancel` (no body is read or forwarded; the upstream POST still carries `content-type: application/json` with an empty body, because LM Studio answers a POST without it 415). **Looking things up:** `GET /v1/models`, `/v1/models/{id}` (LM Studio's real list, unchanged in "Always use") and **every other `GET` under `/api/v0/` and `/api/v1/`** (`native_read`: models, model info, download status, `/api/v1/settings` and reads LM Studio adds later; the path must match `^/api/v[01]/[A-Za-z0-9._:@/-]{1,200}$`) |
| behind `allow_load` (off; "Manage models") | `POST /api/v1/models/load`, `/unload` and **`/download`** (else 404 `load_disabled`) |
| blocked (404 `blocked`) | `DELETE /v1/responses/{id}` (ring route `response_delete`), **any** `DELETE`, any write (`POST`/`PUT`/`PATCH`) to a path not listed above (`/api/v1/settings`, ...), anything else |

(#66, 2 Nov: the proxy serves as LM Studio. The old "blocked" list — `/api/v1/chat`, `/api/v0/*` generation,
embeddings, stored responses, download — is now served as above. Owner choices 66d = A: stored responses are read
and stopped, never deleted; 66e = A: every GET under `/api/v0/`, `/api/v1/` is a passthrough read. The wrong method
on a table route is still 405 + `Allow`, an unlisted write still 404.)

`GET /api/lm-proxy` → `routes.table` lists the surface for the card (below). New ring route keys (`recent[].route`):
`native_chat`, `v0_chat`, `v0_completions`, `embeddings`, `v0_embeddings`, `response_get`, `response_cancel`,
`response_delete`, `download`, `native_read` (plus the existing ones); a refused load, unload or download (Manage
models off) is ring route `load` / `unload` / `download` with outcome `load_disabled` (status 404); every other
refusal stays route `blocked`.

**`/api/v1/chat` and the MCP switch (owner Q1: MCP only):** with `allow_mcp` off, `integrations[]` loses its
**`ephemeral_mcp`** servers (an object whose `type` starts with `mcp`/`ephemeral_mcp`) and every **`mcp/…` plugin**
(a plain string, or an object whose `id`/`name` starts with `mcp/`, case-insensitive); other plugins (`lms/...`) pass.
An emptied `integrations` is removed; the count joins `mcp_removed` and `x-proxy-mcp-removed`. `integrations` that is
present and not a list → 400 `invalid_json`. `/api/v0/chat/completions` strips `tools[]` like `/v1/chat/completions`.
**Embeddings (owner Q2):** "Always use this model" applies to chat/completions only; an embedding request keeps the
caller's `model`, which must still be a valid id. An embedding or chat request without `model` is resolved among
LM Studio's models **of its own type** (`llm` / `embedding`) for the in-flight count and the handover.
**Handover (owner Q3, free speech first):** every generation route above (embeddings included) takes the same turn as
chat (in flight, DR-3 handover before, release after, grace, retry of `Model is unloaded.`). A caller-issued
`POST /api/v1/models/load` (switch on) runs **only the first half** — the same `_free_speech` (worker's resident
speech models, then the speech child, never while the worker is transcribing) when the named model is not already
resident — and releases nothing afterwards: the caller owns the model it loaded. `unload` and `download` have no
handover (download uses disk only). Every failure forwards the load unchanged.

`{id}` = `[A-Za-z0-9._:@/-]{1,200}`, `{job}` = `[A-Za-z0-9_-]{1,100}`, `{rid}` = `resp_` + `{job}` (a stored response id; never a `/`). A path with `..`, `//`, `\`, `%2f`, `%5c`,
`%2e` or non-ASCII is 404. **The query string is never forwarded** (so `GET /v1/responses/{rid}?stream=true` and a native read's filters reach LM Studio without it). A known path with another method is 405 + `Allow`.
404 and 405 are only ever answered to a caller with the key.

**Caller key:** `Authorization: Bearer <key>` or `x-api-key: <key>`; compared as sha256 in constant time; wrong or
missing → 401 `invalid_api_key` + `WWW-Authenticate: Bearer`; no lockout. The app's access password does **not**
apply to this port (and is not a proxy key).

**Upstream request** (`server root` = the Base URL minus `/v1`, a custom prefix kept, any `user:pass@` dropped —
otherwise it would become Basic auth in place of the token header; + the caller's path): headers
built from scratch — `user-agent: whisper-asr-lmproxy/<ver>`, `accept-encoding: identity`, `content-type:
application/json` (bodies are re-serialised), the caller's `accept`, on `/v1/messages` `anthropic-version` (+
`anthropic-beta` only with `allow_mcp`). Auth: the saved token for that host → `Authorization: Bearer <token>` (+
`x-api-key: <token>` on `/v1/messages`); no token → `Authorization: Bearer lm-studio` on `/v1/*`, nothing on `/api/*`.
The caller's `Authorization`/`x-api-key`, cookies and every other header are dropped; the upstream client never stores
a cookie LM Studio sets (so none is ever replayed). Redirects are never followed.
`HTTP(S)_PROXY` from the environment is ignored.

**Bodies (POST):** `Content-Type: application/json` else 415; ≤ `LM_PROXY_MAX_BODY_MB` (8) else 413
`body_too_large` (a larger `Content-Length` is refused before reading); whole upload ≤ 30 s else 408
`body_timeout`; a strict-JSON object (strict UTF-8 — a BOM or a UTF-16/32 body is refused; no `NaN`/`Infinity`,
no lone surrogate; nesting too deep for the parser is refused too, never a 500) else 400 `invalid_json`. On
the generation routes a `model` that is present must match `^[A-Za-z0-9._:@/-]{1,200}$` (unless "Always use" replaces
it) and `tools`, when present and not null, must be a list — else 400 `invalid_json`; a missing `model` is forwarded
(LM Studio picks) and counted in flight under `""`. **MCP strip** unless `allow_mcp` —
`tools[]` entries whose `type` starts with `mcp` (chat, responses, messages), `mcp_servers` (messages), an emptied
`tools` and an MCP `tool_choice` are removed; function tools always pass; the count is in the ring and the
`x-proxy-mcp-removed` response header. **Model:** `passthrough` (default) or `fixed` (the body's `model` becomes the
chosen one).

**Generation routes** (chat, completions, responses, messages): at most `LM_PROXY_MAX_CONCURRENT` (4) at once, else
429 `busy` + `Retry-After: 1` at once (no waiting); each one is counted **in flight** for Smart GPU sharing
(`GpuShare.in_flight(<Wording Base URL>, <model>)`) until its stream ends, so it is never unloaded mid-answer.
**Only a request that names a model is protected:** one without `model` is counted under `""`, which Smart GPU
sharing's unload check (keyed by the instance) does not see, so LM Studio's model can still be unloaded under it.
Home Assistant always sends a model (and "Always use" sets one), so HA traffic is covered.

**Response:** LM Studio's status and body, streamed chunk by chunk (SSE byte-identical; the next chunk is read only
after the caller took the last one). Headers back: `content-type`, `cache-control`, `x-request-id`,
`x-accel-buffering: no`, `x-proxy-mcp-removed` (when > 0); never `set-cookie`, `server`, `access-control-*`,
`www-authenticate`, `content-length`/`content-encoding`/framing headers. Timeouts: connect 5 s; first byte
`LM_PROXY_FIRST_BYTE_SEC` (120; read-only GETs 10 s, load/unload 180 s); between chunks `LM_PROXY_IDLE_SEC` (60); whole
answer `LM_PROXY_MAX_SEC` (600); a caller that stops reading for `LM_PROXY_WRITE_STALL_SEC` (30) is dropped. A caller
that disconnects cancels the LM Studio request at once.

**Errors** — OpenAI `{"error": {message, type, param: null, code}}`; on `/v1/messages` Anthropic
`{"type": "error", "error": {type, message}}`; on `/api/*` `{"error", "code"}`:

| status | code | when |
|---|---|---|
| 403 | `forbidden` | peer not in the allowlist |
| 401 | `invalid_api_key` | missing/wrong key |
| 404 | `blocked` / `load_disabled` | route not passed / load switch off |
| 405 | `method_not_allowed` | wrong method (+ `Allow`) |
| 408 · 413 · 415 · 400 | `body_timeout` · `body_too_large` · `unsupported_media_type` · `invalid_json` | body checks |
| 429 | `busy` | generation cap reached |
| 502 | `lmstudio_unreachable` | "LM Studio at <host:port> is not answering — is it running and serving on the network?" (or a Base URL that is not http(s)) |
| 502 | `lmstudio_auth` | LM Studio answered 401/403: the 56n4 sentence (token refused / token needed) |
| 502 | `lmstudio_redirect` | LM Studio answered 3xx (not followed) |
| 504 | `lmstudio_timeout` | connect or first-byte timeout |
| 4xx/5xx | LM Studio's own | passed through (counted `upstream_errors`) |

Mid-stream (after the status line was sent): an upstream break, an idle or a max timeout **aborts** the response —
no terminating chunk, the connection is closed, so the caller sees an incomplete body (e.g. httpx
`RemoteProtocolError`), never a cut-short answer that looks complete (ring `upstream_broke` / `timeout`); a stalled
caller → `write_stall`; a disconnect → `cancelled`. Each mid-stream abort also makes uvicorn log one ERROR line
(the ASGI app raised after the response started); it carries no body, key, token or path — expected, not a bug.

### `/api/lm-proxy` (behind the access password; writes refuse cross-site, `check_origin` 403)

Console routes that read and change the LM Studio proxy.

- `GET /api/lm-proxy` → **ProxyState** `{enabled, state: off|listening|error, reason, port, bind, published,
  url_hint, upstream: {base_url (host:port, never credentials), token_set, token_applies}, allow_mcp, allow_load,
  model_mode, model, allow, allow_any, key: {set, hint (last 4), created_at}, routes: {always, switch_load, blocked, table},
  limits, counters: {requests, denied, unauthorized, blocked, busy, mcp_removed, upstream_errors}, warnings, recent}`.
  Never the key, never the token.
  `reason`: `no_key`, `needs_allowlist` (LAN `WYOMING_BIND` + empty allowlist + not `allow_any`), `port_reserved`
  (9000, 9001, `APP_HOST_PORT`, 10400, or inside `WYOMING_PORTS`; 10200/10201 are free since 30 Oct), `port_is_lmstudio` (1234 or the
  Wording Base URL's port), `port_in_use`, `bind_failed`.
  `warnings`: `not_published`, `mac_peer_hidden`, `lan_open`, `needs_allowlist`, `token_not_for_this_host`,
  `upstream_not_lmstudio` (System → Text model is set to another source; the proxy still uses the saved LM Studio URL),
  `upstream_has_credentials` (the Wording Base URL carries `user:pass@`; the proxy drops it upstream).
  `recent` (20, memory only): `{at, peer, route, method, model, model_from, stream, status, outcome, first_byte_ms,
  duration_ms, bytes_in, bytes_out, mcp_removed}` — blocked routes (callers with the key) are listed; denied/401
  callers are only counted.
  `routes.table` (#66b, 19 rows, grouped for the card so the UI never hardcodes the surface): an array of
  `{group: "Chat and text"|"Stored responses"|"Looking things up"|"Managing models"|"Never", key: string|null (the ring
  route key; null for a row that is no route), what, method, path, status: "forwarded"|"switch"|"never"}` in display
  order (Chat and text 9 · Stored responses 3 · Looking things up 2 · Managing models 3 · Never 2). `always` /
  `switch_load` / `blocked` stay as before (`always` now also ends with `GET /api/v0/… and /api/v1/… (any read)`).
- `PATCH /api/lm-proxy` `{enabled?, allow_mcp?, allow_load?, model_mode?, model?, allow?, allow_any?}` (strict
  booleans, unknown fields refused) → ProxyState; turning it on the first time creates the key and answers it
  **once** as `key` (`Cache-Control: no-store`). 422 `{error, detail, code, field}` with `bad_value`, `unknown_field`,
  `bad_model_mode`, `model_required` (fixed without a model), `bad_model` (`^[A-Za-z0-9._:@/-]{1,200}$`), `bad_allow`
  (≤ 32 IPs/CIDRs, the Wyoming rules); the value sent is never echoed. Settings apply to the next request without a
  restart; only on/off, the allowlist rule and a freed port (re)start the listener.
- `POST /api/lm-proxy/key` → `{key, key_hint, created_at}` once (`lmp_` + 43 url-safe chars; only its sha256 and last
  4 are stored); the old key stops working at once.
- `POST /api/lm-proxy/test` → `{listening, upstream_ok, models, auth: null|"refused"|"required", latency_ms, error}`
  (a TCP connect to the listener + `GET /v1/models` through the proxy's own upstream code; never counted in
  `upstream_errors`).

**Settings** (DB `settings`): `lm_proxy_enabled`, `lm_proxy_allow_mcp`, `lm_proxy_allow_load`, `lm_proxy_model_mode`,
`lm_proxy_model`, `lm_proxy_allow`, `lm_proxy_allow_any`, `lm_proxy_key_hash`, `lm_proxy_key_hint`,
`lm_proxy_key_created_at`. **Env** (`.env.example`; a bad value → its default + a log warning): `LM_PROXY_PORT`
(10320, 1024–65535; also reserved for Wyoming listeners), `LM_PROXY_MAX_BODY_MB` (8, 1–64), `LM_PROXY_MAX_CONCURRENT`
(4, 1–32), `LM_PROXY_FIRST_BYTE_SEC` (120), `LM_PROXY_IDLE_SEC` (60), `LM_PROXY_MAX_SEC` (600),
`LM_PROXY_WRITE_STALL_SEC` (30).

**Handover refinements (1 Nov):** (A) a generation body **without `model`** is resolved for the proxy's own bookkeeping
(the in-flight count and the DR-3 handover; the body forwarded to LM Studio is never rewritten): one loaded LLM in
LM Studio's list wins; none loaded and exactly one LLM listed (its only possible pick) wins; anything else (several,
no answer, LM Studio not on this machine, handover off) stays unnamed and behaves as before. It costs one model-list
read per such request (that read is reused by the handover, not repeated). The "none loaded, one listed" rule is **unverified against a real LM Studio** (fakes only). An unnamed turn in flight also holds back the release of any named model. (B) Shutdown drains: `LmProxy.aclose()` fires every owed or pending release at once (no 5 s grace)
and waits up to 5 s for them (a turn ending during the drain releases at once; after `aclose` no release is scheduled and the client is not recreated until the listener starts again) before the upstream client closes, so a restart does not leave a model the proxy loaded
on the card. Also: with no resident Whisper the worker's speech child is still stopped when the card is short; the release is never scheduled when LM
Studio is not on the same machine. **Not done by design:** per-instance refcount (two instances of one model are counted
as one, harmless) and the worker `fresh=1` throttle (deferred, collides with other worker work).

**Logging:** one INFO line per request that passed the key — `lmproxy req=<6 hex> peer= route=<route key> model=
stream= status= outcome= in= out= mcp_removed= first_byte_ms= ms=`; denied/unauthorized (keyless) callers, whatever
the path, are only counted and logged at most one line per peer per minute (never a ring entry), so they cannot
flood the log or push real requests out of the ring. Never a body, path, query, header value, key, token or LM Studio's error text; httpx/httpcore lines
for the proxy's own upstream calls are dropped (context-scoped filter; the app's other clients log as before).

## Text-to-speech

English = **Paradee** v1.2 (8.46 MB, Apache-2.0, CPU) in the always-on companion container `tts-paradee`; Arabic =
**Supertonic 3** (Supertone, OpenRAIL-M, 401 MB, CPU) in the same companion (`model: "supertonic"`, Supertonic S3, 1 Nov).
**LFM3-Audio is retired from the app (Supertonic S5, owner Q1 = B, 1 Nov):** no registry row, engine, preset, `lfm3`
request model (`404 model_not_found` naming paradee and supertonic), `GET /api/tts/models` row, `engines.tts.lfm3` block or
`GpuShare.prepare_need` handover. The CUDA worker's `/tts/*` routes below still exist but the app never calls them. Every model is
downloaded by the system itself (pinned revision + sha256). Audio everywhere is PCM s16le, 24 kHz, mono. **The text
to speak is never logged, stored or echoed**: logs, Last requests and errors carry lengths, parts, voice and timings.

### Wyoming TTS listeners (`type: "tts"`, `wyoming_tts.py`)

Wyoming listeners that speak text for Home Assistant.

- Same table, ports, allowlist, caps, idle and lifetime rules as speech-to-text (one `BaseListenerServer`); the
  shared connection budget counts both kinds. A row's `model` is its engine's (`paradee-8m-v1.2` |
  `supertonic-3`), its `voice` one of the engine's voices for its language (that language's default when
  null).
- `describe` → `info` with `asr: []` and one `tts` program: `{name: <listener name>, attribution{name,url},
  installed: true, description, version, voices[{name, attribution, installed: true, description, version,
  languages}], supports_synthesize_streaming: false}` — every TtsProgram/TtsVoice field (wyoming ≥ 1.10, or Home
  Assistant finds zero voices). **`voices` = the engine's voices for the listener's language** (DR-1), so each
  port is offered to Home Assistant for one language. Paradee voices: `af_heart` "American English — female" (default) · `am_puck`
  "American English — male" · `bm_fable` "British English — male" · `bf_isabella` "British English — female",
  languages `["en"]`, version `1.2`. Supertonic 3 (version `3`, attribution `Supertone` →
  `https://huggingface.co/Supertone/supertonic-3`, description "Supertonic 3 (Supertone) — Arabic TTS"): `ar_female`
  "Arabic — female" (the default; the companion's style F1), `["ar"]` — the same name LFM3 used, so stored rows and
  Home Assistant pipelines keep working; there is no male voice.
- `synthesize {text, voice{name}}` → `audio-start {rate 24000, width 2, channels 1}` (sent with the first audio
  bytes) · `audio-chunk` (≤ 4096 bytes each) · `audio-stop`. Voice: Home Assistant's name wins when it is one of the
  listener's (its language's); none → the listener's default; unknown → the default, and Last requests keeps the asked name (≤ 40
  chars). The text is split into parts (sentence ends `. ! ? … ؟` and new lines, then `، , ; ؛`, then spaces; Paradee
  ≤ 350 chars, Supertonic ≤ 150; at most 40 parts — text that needs more is refused `text_too_long`, never cut), spoken
  one after another. Empty text → `audio-start` + `audio-stop`. More than `TTS_MAX_CHARS` (5000) →
  `error{text_too_long}` (refused, never cut). An engine error before any audio → `error{code}` (`offline` · `busy`
  · `model_missing` · `timeout` · `no_vram` · `engine_unavailable` · `error`, speech wording) **and the connection is
  closed** (Home Assistant's TTS client may ignore the error event and wait for `audio-stop` or EOF; the same for
  `text_too_long` and `bad_event`); after audio started → `audio-stop`, outcome `partial`, and the connection stays
  open. `synthesize-start/-chunk/-stop` are ignored (a streaming client also sends `synthesize`). `ping` → `pong`.
- **Waits:** a request's first part may take `TTS_FIRST_BYTE_SEC` (75 s) for its first audio — a cold engine load before any byte; every next block (and every later part) must come
  within `TTS_ENGINE_TIMEOUT_SEC` (20 s), else `timeout`.
- **Lifetime cap:** the connection's `max_conn_sec` (300 s) is checked **between events**, so it never cuts a
  `synthesize` in the middle: one long request is bounded by the per-part waits instead (first byte ≤ 75 s, then
  ≤ 20 s per block, ≤ 40 parts). The next event after the cap closes the connection.
- A listener whose model is not downloaded still listens: `describe` lists its voices, `synthesize` answers
  `error{model_missing}`, and `engine_state` says so.
- **`ListenerInfo`** (both kinds) gains `engine_state`: tts `{ready, reason: model_missing | offline |
  not_supported | loading | null}`, stt `null` (a **Parakeet** stt row: `{ready, reason: addon_missing | not_supported |
  model_missing | offline | null, fallback_ready}`, P11 S3). **`recent`** for a tts row: `{at, peer, chars, voice, voice_source:
  default|ha|unknown, requested_voice (only when unknown), parts, audio_sec, gen_ms, first_audio_ms, engine,
  outcome: ok|empty|partial|text_too_long|<error code>, error (partial only)}` — never the text.
- **`Overview`** gains `engines.tts`: `{paradee: {available, model_present, companion_up, loaded}, supertonic: {available, model_present,
  companion_up, supported, loaded}` (`supported: false` = an old companion image without the `supertonic` /health block:
  update it with `make tts-up`)} (no `lfm3` block since S5).
- **`TtsTest`** (`POST …/{id}/test` on a tts row; through the listener's own port, so it proves the port):
  `{kind: "tts", info_ok, program, voices[], voice, parts, audio_sec, gen_ms, first_audio_ms, ok, error,
  audio_url}` with the fixed sample sentence of the listener's language and its own voice; `audio_url` =
  `/api/wyoming/listeners/{id}/test.wav` (memory only, replaced by the next Test). `error`: `timeout`
  (`TTS_FIRST_BYTE_SEC` + 15 s = 90 s) ·
  `connect_failed` · `no_answer` · `no_audio` · an `error` event's code.
- Log line: `wyoming tts done listener= peer= chars= parts= audio_sec= gen_ms= voice= outcome=`.

### Voice models (`/api/tts/*`, `tts_api.py` + `voice_models.py`)
Behind the access password; writes refuse a cross-site browser (`403`). Errors `{error, detail, code, …}`.

| Method | Path | Returns |
|---|---|---|
| GET | `/api/tts/models` | `{models: VoiceModelRow[], sample: {en, ar}}` — read-only: never starts a download (see "No download unless asked") |
| POST | `/api/tts/models/{id}/download` | `202 row` started · `200 row` already present (also while the app asks the companion to `/load` freshly verified files,) · `409 busy` (another voice download) / `downloading` / `not_supported` ("update the worker") / `refused` (card below 6 GB) · `503 host_offline` · `404 not_found` |
| POST | `/api/tts/models/{id}/download/cancel` | the row · `409 not_downloading` · `503 host_offline` |
| DELETE | `/api/tts/models/{id}[?force=1]` | `200 {removed, stopped: [{id, name}]}` · `409 {code: "model_in_use", listeners: [{id, name}], error: "This will stop Speak EN."}` while an **enabled** listener uses it · `409 downloading` / `loaded` / `busy` · `503` · `404` |
| POST | `/api/tts/sample` `{model, voice?}` | the fixed sentence **in the voice's language** (DR-1: `en_female` speaks `sample.en`; no voice → the engine default's) as `audio/wav` (24 kHz mono s16) + `X-Audio-Sec`, `X-Gen-Ms` · `499` (empty; the client left — checked between parts) · `422 unknown_voice` · `409 model_missing` / `not_supported` / `busy` · `503 offline` · `507 no_vram` · `504 timeout` · `502 error` · `404` |

- **`VoiceModelRow`** `{id, engine, label, languages[], runs_on: cpu|gpu, host ("app" | the worker's name | null),
  size_bytes, vram_mb, licence, licence_url, repo, revision, voices[{name, label, description, languages,
  default}], state: absent|downloading|present|failed|unavailable, reason, download {status, bytes, total, error,
  started_at, finished_at} | null, used_by [{id, name, enabled}], engine_state {ready, reason}}` (the LFM3 row is gone since S5). Supertonic 3: `languages ["ar"]`, `runs_on cpu`, `host "app"`, `vram_mb 0`, `voices` `ar_female` (default); its
  `engine_state.reason` is `not_supported` on an old companion image. `failed` carries the reason, e.g. "Download failed — the file didn't match its checksum."; `unavailable`
  has `reason` `not_supported` | `host_offline`.
- **Paradee (location app):** `sahilmahendrakar/Paradee-8M-v1.2` @ `ed2934d4df8a4fd891e29584c5e1104649409765`:
  `onnx/paradee_int8.onnx` 8,462,119 B sha256 `a6989796…6c97da1`, `config.json` 1,827 B sha256 `002535cf…ec30bcfb`.
  Downloaded from `https://huggingface.co/<repo>/resolve/<revision>/<file>` into `TTS_MODELS_DIR/<id>/` (the
  `tts-models` volume) as `.part` with the sha256 computed while writing and a size ceiling; a mismatch deletes the
  model folder (`failed`); cancel removes the partial files; one download at a time; `*.part` swept at startup; the
  verified marker `.verified` (`{model_id, revision, verified_at, files[{name, size, sha256}]}`) is written last;
  then the companion is asked to `/load` it.
- **Supertonic 3 (location app):** `Supertone/supertonic-3` @ `724fb5abbf5502583fb520898d45929e62f02c0b`, 18 files, 401,291,925 B
  (sizes and sha256 pinned in `voice_models.REGISTRY`, the same values as the companion's `SUPERTONIC_PINNED`). The same
  downloader, `.verified` marker (read by the companion: `revision` + `files[{name, sha256}]`) and no-auto-download
  rule as Paradee; the post-verify `/load` and the delete's `/unload` carry `model: "supertonic"` (a Supertonic delete
  never unloads Paradee). Speech: `SupertonicEngine` (`tts_supertonic.py`, a `ParadeeEngine` with a `model` field;
  `max_part_chars` 150; no GPU sharing); `ar_female` → `F1`; an old companion → `engine_unavailable` → `409
  not_supported` with "update the voice companion".
- **LFM3: removed from the app in Supertonic S5.** `/api/tts/models/lfm3-audio-2b-q8…` is `404 not_found`; nothing proxies to the worker's `/tts/*`.
- **Remove while in use** (owner default): without `force` → `409 model_in_use` naming the enabled listeners; with
  `force=1` those listeners are stopped **and left disabled**, then the model is removed. If the worker then refuses
  the removal (`409 loaded` / `downloading` / `busy`, `503`), the listeners are re-enabled and restarted as they
  were and the refusal is the answer. A download's `downloading` state covers only the transfer: once the files are
  verified the row is `present` (`download.status: done`) even while the companion is still loading them.
- **Sample:** the client never sends text: the fixed sentence per language (`sample.en` "Hello, I'm your Home
  Assistant voice. The kitchen light is on." / `sample.ar` "مرحبًا، أنا صوت مساعدك المنزلي. ضوء المطبخ مُضاء.").
  An in-memory LRU (16) per `(model, revision, voice)`: a repeat costs no engine call. `model` takes the id or the
  engine name.

### `POST /v1/audio/speech` (also `/openai/v1/audio/speech`)
`{model: "paradee" | "supertonic" (or the model id; `lfm3` is `404 model_not_found` since S5), input, voice?, response_format: "wav" (default) | "pcm" | "mp3" | "opus" | "aac" | "flac"}` (other
OpenAI fields ignored; a short voice name such as `heart` matches `af_heart`). `mp3`/`opus`/`aac`/`flac` (11 Nov, for clients such as Chapper whose default is mp3) are the whole answer encoded by ffmpeg → `audio/mpeg` / `audio/ogg` / `audio/aac` / `audio/flac` with the same headers as `wav`; an encode failure is `500 encode_failed`; any other format is `400 unsupported_format`. Same auth as `/v1` (`API_KEY` bearer or the access password). `wav` → `audio/wav` +
`X-Audio-Sec`, `X-Gen-Ms`; `pcm` → raw s16le 24 kHz mono streamed part by part (`audio/pcm`, `X-Sample-Rate:
24000`): the first block is awaited before the answer starts, so a failure before any audio is a proper status; a
later failure ends the stream early. A `wav` answer checks between parts that the client is still connected and
stops when it is not (`499`, nothing sent; logged `outcome=client_gone`). OpenAI-shaped errors `{error: {message,
type, param, code}}`: `413 text_too_long` (> `TTS_MAX_CHARS`, or more than 40 parts) · `422 unknown_voice` (the
message lists the model's voices) · `404 model_not_found` · `400 unsupported_format` / `empty_input` /
`invalid_input` (input that cannot be encoded as UTF-8, e.g. a lone surrogate `"\ud800"` — checked before any
engine call) · the engine codes as for the sample. The input is never logged (`tts speech model= voice= chars=
parts= audio_sec= gen_ms=` only) and never echoed. Arabic digits are read as words (times, dates, money, numbers; Arabic voices only).  Markdown formatting and emoji are removed before speaking (all voices). English decimals are read with "point" (23.5 → 23 point 5).

**Two different length limits:** the app's `TTS_MAX_CHARS` (5000) caps one whole request (Wyoming `synthesize`,
`/v1/audio/speech`); the CUDA worker's own `TTS_MAX_CHARS` (600) caps one `/tts/speak` call, i.e. one part. The app
splits text into parts of ≤ 150 chars for Supertonic (, ≤ 350 for Paradee, whose companion caps a part at 2000), so the
worker's limit is never reached by the app; they are separate settings on separate machines.

### Companion `tts-paradee` (`tts/paradee/`, compose network only, no published port)
python:3.12-slim (misaki 0.9.4 needs < 3.13), uid 1000, read-only root filesystem + an exec tmpfs `/tmp`
(phonemizer loads libespeak from a temp copy), `cap_drop: ALL`, `no-new-privileges`, `mem_limit: 1536m`, `cpus: 4`,
`pids_limit: 256`; `tts-models` mounted read-only; `HF_HUB_OFFLINE=1` (never downloads); `PARADEE_THREADS` (4). App
URL `TTS_PARADEE_URL` (`http://tts-paradee:8080`). Dependencies: `tts/paradee/requirements.lock` = `pip freeze` of
the built image, installed `--require-hashes --no-deps` (hashes of the sdist, pure wheels and the CPython 3.12
manylinux x86_64/aarch64 wheels); Paradee itself is a git commit and `en_core_web_sm` a URL + sha256, installed on
their own (pip cannot hash a VCS requirement).

**Optional to the app.** The service is in the compose profile `tts` and the app's `depends_on` is
`{condition: service_started, required: false}`, so `docker compose up -d app` (and the redeploy) neither builds nor
waits for it — `required: false` alone would not do: Compose still builds a missing dependency and fails `up` when
that build fails. `make up` starts the app first, then runs `make tts-up` (`docker compose --profile tts up -d
--build tts-paradee`) as a separate step whose failure is only a note; `make down` / `make status` include the
profile. Without the companion the app runs normally: the Speak EN listener answers `error{offline}`,
`/api/tts/sample` and `/v1/audio/speech` answer `503 offline`, and `engines.tts.paradee.companion_up` is false.

| Method | Path | Returns |
|---|---|---|
| GET | `/health` | `{loaded, loading, model_id, revision, threads, warm_ms, voices[]}` |
| POST | `/load` `{dir, files: [{name, sha256}]}` | `{loaded, warm_ms, reused}` (re-checks every sha256; warms the American and British G2P). The same files already loaded → no reload, `reused: true`; a load in progress → waits for it, then the same rule · `409 hash_mismatch` · `422 bad_files` (not exactly the pinned set) / `bad_dir` (outside the models root) |
| POST | `/unload` | `{loaded: false, was_loaded}` |
| POST | `/synthesize` `{text, voice, speed: 1.0}` | `audio/L16;rate=24000` body + `X-Gen-Ms`, `X-Parts` · `409 not_loaded` · `422 unknown_voice` / `empty_text` / `text_too_long` (> 2000) / `bad_speed` / `bad_request` (validation; never echoes) · `500 synthesis_failed` · `503 busy` (no synthesis slot within 20 s) |

At start it loads the model itself when the app's verified marker is present. Synthesis runs in a thread, at most 2
at a time; a waiting request gives up after 20 s (`503 busy`) or as soon as its client has disconnected (checked
every 0.5 s). Logs: uvicorn's access line (method, path, status) and errors by exception type only. The app's
`ParadeeEngine`: connection refused → `offline`; `409 not_loaded` → one `/load` (when the files are on disk) and one
retry, else `model_missing`; `503 busy` → `busy`; text that cannot be encoded as UTF-8 → `error` with no call.

**Supertonic (S2/S3):** `/load`, `/unload` and `/synthesize` take an optional `model` (`"paradee"` default | `"supertonic"`);
`/health` adds `models[]` and a `supertonic` block `{loaded, loading, model_id, revision, threads, warm_ms, voices["F1"],
lang}`. The app's `SupertonicEngine` sends `{text, voice: "F1", model: "supertonic"}` (no `speed`: the companion's 1.05)
and, when `/health` has no `supertonic` block (an old image), neither loads nor synthesizes: `engine_unavailable`.

### CUDA worker `/tts/*` (summary; not called by the app)
LFM3-Audio runs in `llama-server` (llama.cpp b11960) as a child of the worker on `127.0.0.1:10480` (never
published), started on demand; ready = its `/health` 200 within `TTS_READY_TIMEOUT_S` (60 s, else 504).
- `GET /tts/models` → `{supported, reason, models[{id, label, size_bytes, revision, installed, checksum_checked,
  vram_mb, loaded, …}], download{status, model_id, bytes, total, error, started_at, finished_at}, runtime{state,
  model, since, restarts, reason, …}}`.
- `POST /tts/download {model_id}` → 202 · 200 installed · 400 unknown · 409 `busy` / `refused` (card < 6 GB).
  `POST /tts/download/cancel` → state · 409 nothing running. `DELETE /tts/model {model_id, unload?}` → 200 · 409
  `loaded` / `downloading` / `busy` · 404. `POST /tts/load` → 200 · 404 `model_missing` · 503 `not_supported` ·
  507 `{need_mb, free_mb}` · 502 `child_failed` · 504. `POST /tts/unload` → `{ok, loaded: false, was_loaded}`.
- `POST /tts/speak {text, voice: male|female, lang, seed?, model_id?}` → streamed `application/octet-stream` PCM
  (WAV header stripped), `X-Sample-Rate: 24000`; auto-loads; 413 `text_too_long` (> 600) · 422 `unknown_voice` /
  `unknown_lang` / `empty_text` / `invalid_seed` / `invalid_text` (an unpaired surrogate) · 409 `model_missing` /
  `busy` · 507 · **502** (also a child that dies inside the WAV header) · 504 · 503.
- VRAM: a load needs 3300 + 300 MB free; an idle built-in text model is unloaded first, else 507; **Whisper is
  never evicted for speech**; an **idle** TTS child gives way to a transcription or a clean-up short of VRAM (a
  sentence being spoken is never cut: the clean-up answers 507). While the child runs every 507 lists it in
  `holders` as `{"name": "tts:<id>", "mb": 3300}`. Idle unload after `TTS_IDLE_UNLOAD_MIN` (30). `/health` gains
  `tts {supported, installed, loaded, state, vram_mb}`. **TTS never evicts LM Studio** (owner default): the app
  maps a 507 to `no_vram` straight away.
- Former app mapping (`Lfm3Engine`, removed in S5; `worker_client.py` keeps the client methods): voices `ar_female` → `female`, `ar_male` → `male` with `lang: ar`;
  `en_female` → `female`, `en_male` → `male` with `lang: en` (DR-1; the worker's `voice male|female`, `lang en|ar`);
  seed 424242; a 404 without the worker's own code = an older worker → `not_supported` / `engine_unavailable`; a
  stated `X-Sample-Rate` other than 24000 → `error`. The app closes the worker's stream as soon as its own caller
  stops (cancel, client gone), not when it is garbage-collected.

### No download unless asked
No voice model — Paradee, Supertonic 3 or any later one — is ever downloaded unless the owner asks: only
`POST /api/tts/models/{id}/download` (app) and the worker's `POST /tts/download` start one. Startup, `GET
/api/tts/models`, `GET /api/wyoming` (presets, `engines.tts`), creating / enabling / editing / starting a listener
(presets included), a listener's Test, Wyoming `describe` / `synthesize`, `/api/tts/sample` and
`/v1/audio/speech` never do: without the weights they answer `model_missing` (409, or Wyoming `error{model_missing}`).
On the worker, startup, `/health`, `/api/system`, `GET /tts/models`, `/tts/load` (404 `model_missing`),
`/tts/unload` and `/tts/speak` (409 `model_missing`) never fetch. Locked by `app/tests/test_tts_no_auto_download.py`
and `worker/cuda/tests/test_tts_routes.py` `NoAutoDownloadTest`.

### Env (`.env.example`; changing them needs `docker compose up -d app`, `PARADEE_THREADS` needs `make tts-up`)
`TTS_PARADEE_URL` (`http://tts-paradee:8080`), `TTS_MODELS_DIR` (`/tts-models`), `TTS_MAX_CHARS` (5000),
`TTS_ENGINE_TIMEOUT_SEC` (20: the longest wait for the next audio block), `TTS_FIRST_BYTE_SEC` (75: the longest
wait for a request's first audio — a cold engine load; never below the 20 s; a listener's Test allows this + 15 s),
`PARADEE_THREADS` (4, companion).

## Clear all history
"Start over" in one action: delete every recording, transcript, generated document and both search indexes, so a
machine can be handed on, reset after a bad import or shown empty. It is **not** retention (which deletes by age)
and it only ever removes the app's own data. It is the one destructive call in the app, so it needs an explicit
confirm and a same-origin check, and it can never run over live work.

| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/api/history/summary` | | `{jobs, recordings, transcripts, documents, bytes}` — what a clear would delete right now |
| POST | `/api/history/clear` | `{"confirm": true}` | `202 {started: true, summary}`; `400`, `403`, `409`, `422` (below) |
| GET | `/api/history/clear` | | the running or last clear's progress (below) — safe to poll, never 500s |

```jsonc
// GET /api/history/summary
{ "jobs": 1500, "recordings": 402, "transcripts": 1498, "documents": 37, "bytes": 19327352832 }
// POST /api/history/clear → 202 (the summary counted just before the run starts)
{ "started": true, "summary": { /* the shape above */ } }
// GET /api/history/clear
{ "state": "running", "done": 812, "total": 1937,
  "per_kind": { "recordings": 200, "transcripts": 600, "documents": 12 },
  "bytes_freed": 4294967296, "error": null,
  "started_at": "2026-10-24T09:12:03Z", "finished_at": null }
```

- **Summary fields** (cheap: `COUNT` queries plus two directory walks, run in a worker thread, no rows read):
  - `jobs` — every row in `jobs`, whatever its status (done, failed, cancelled).
  - `recordings` — jobs whose audio is still on disk (`audio_available = 1` and an `audio_path`): the audio files
    a clear would unlink. This is the number the card calls *recordings*.
  - `transcripts` — jobs that still have at least one stored segment (distinct `job_id` in `segments`).
  - `documents` — files under `DATA_DIR/docs` (one per generated document, in whatever format).
  - `bytes` — the audio files under `uploads/` plus those documents. Not the database: `app.db`, the schema and
    `DATA_DIR` itself always stay.
- **Confirm is a strict boolean.** Only the JSON literal `true` starts a clear: `"yes"`, `"true"`, `1` and every
  other value are a `422` validation error, and an unknown field is `422` too (`extra="forbid"`). A missing body,
  `{}` or `{"confirm": false}` is `400 {"error": "confirm must be true: clearing the history cannot be undone"}`.
- **`409` — nothing runs while the app is busy.** While a job is `queued`, `running` or `fetching` (a link import
  has a live yt-dlp child and a row that must not vanish), the answer is
  `{"error": "N job(s) are queued, running or fetching; clear the history once they finish", "detail": …,
  "running_jobs": N}`. Finish or cancel them first. A second POST while a clear is already running answers
  `409 {"error": "a clear is already running"}`. Checks run in this order: confirm → already running → active
  jobs → summary → start (the "already running" check and the start happen without an `await` in between, so two
  POSTs can never both start one).
- **CSRF:** a browser POST from another site carries its `Origin` and is refused with
  `403 {"error": "cross-origin request refused"}`. No `Origin` (curl, server-side clients, tests) and the Vite dev
  origins are allowed. Auth is the app-wide access password, like every other `/api` route.
- **`what` / `items` (B3):** `what` = `summary` \| `todos` \| `next_steps` (anything else 422 `invalid`) is a label for the "Sent" log, stored and returned, `null` when absent; the server still stores no sent text. `items` = int 1 to 100, message sends only (with `issues` 422 `invalid`), stored as `count` (default 1) so the log can say "summary + 3 next steps"; an issue send's `count` is its number of issues.
- **Idempotent:** a second clear after one finished is accepted, not a `409`, and reports `total: 0`, `done: 0`,
  `bytes_freed: 0` — there is nothing left to delete.
- **`503` — no new job while a clear runs.** While `GET /api/history/clear` reports `state: "running"`, the ingest
  paths answer `503` with the message `history is being cleared — try again in a moment` — `{"error":
  "history is being cleared — try again in a moment", "detail": …}` on `/api`, the OpenAI error shape with the same
  message on `/v1` and `/openai/v1`: `POST /api/jobs`, `POST /api/jobs/from-url`, `POST /api/jobs/{id}/retry`,
  `/v1` + `/openai/v1` `audio/transcriptions` and `audio/translations`, and the MCP `transcribe` tool. Retry once
  `state` is no longer `running`; an open Live session keeps working (it creates no job).
- **Progress (`GET /api/history/clear`)** — read in-memory state under a lock, so polling is free and never
  touches the disk; the delete itself runs in a worker thread, so `/api/health`, SSE and Live keep answering.
  - `state` — `idle` (nothing ran since boot) | `running` | `done` | `failed`.
  - `done` / `total` — the **sum across the three kinds**, not the recording count; `total` is measured when the
    run starts. `per_kind` is `{recordings, transcripts, documents}` (audio files unlinked, jobs whose segments
    were removed, document files removed) and is where the per-kind numbers live.
  - Counts only move forward. While the run is in its last phase and the word or meaning index still has rows,
    the reported counters are held one unit short of `total`, so the bar never reads 100 % before **both**
    indexes are empty (the stored counters are untouched, only the reported value waits).
  - `bytes_freed` — every byte actually unlinked (audio, documents, leftovers). It can exceed `summary.bytes`,
    which counts audio and documents only.
  - `error` — one sentence naming what stopped the run (`"could not delete <path>: <reason>"`,
    `"could not read <path>: <reason>"`, `"the app stopped while the history was being cleared"`,
    `"N job(s) were accepted while the history was being cleared; it stopped before deleting the job rows"`). A
    failure keeps the counts it managed, stops at the first problem and never reports success.
  - `started_at` / `finished_at` — ISO strings, `null` before they exist. The last result stays until the next
    clear starts, so the card can report what was freed.
  - SSE: one `history` event is published when the run ends (payload = the same status object, followed by a
    refreshed `health` snapshot). Informational — the console's own block polls `GET /api/history/clear`.
- **Deleted, in this order** (batches of 200, the counters advance after each batch):
  1. **documents** — every file under `DATA_DIR/docs`, then its per-job folders;
  2. **transcripts** — the job's `segments`, its `segment_edits` and the `vocab_candidates` learned from it;
  3. **audio** — the file each job's `audio_path` names;
  4. **jobs** — every `jobs` row (segments, edits, candidates, clean-ups and variants go with it by cascade);
  5. **word index** — `segments_fts` (`SearchIndex.delete_all`);
  6. **meaning index** — the paragraph vectors (`EmbeddingIndex.delete_all`; the downloaded model cache stays);
  7. **leftovers** — whatever is left in `docs/`, `uploads/`, `tmp/` and `imports/`. An open Live session's PCM
     (`tmp/live-*.f32`) and an upload streaming right now (`uploads/.upload-*.part`) are skipped on purpose.
- **Active jobs are never touched.** A `queued`, `running` or `fetching` job keeps going; if one is accepted
  during a clear the run stops before the job rows and reports `failed` with the counts it already made (retry
  once the job finishes).
- **Kept:** workers and their settings, every app setting (the access password included), the vocabulary terms
  themselves, the providers and their keys, document prompts and their versions, the embedding model cache,
  `app.db` and the schema. (Vocabulary *suggestions* learned from a cleared recording go with it, step 2 above.)
- **Never touched:** `OUTPUT_DIR` (`~/Downloads/whisper-asr`, the owner's own folder), source paths of MCP
  documents, and the worker's own history/volume. The **entry** being removed must lie inside `DATA_DIR` (only
  its parent directory is resolved): a path whose entry is outside it is logged and left alone. A symlink is
  unlinked as the link it is — its target is never followed, deleted or counted — and the app container cannot see
  the worker's files anyway.

## Dictation setup
One click installs and wires up **Whisper Dictate** — the native Linux tray/pill app in `dictate/linux/` — on the
host. The web UI runs in a container and can never write `~/.local`, `~/.config/autostart` or the KDE menu, so
every action is a request to the **host helper** (`worker/host-helper.sh` → `worker/dictate-install.sh`), which
does the work and publishes the result. The app writes only a request file under `run/helper/requests/` (a mounted
helper folder); the helper writes the host files. Nothing here opens a shell from request content: chords and
paths are validated against fixed allowlists and written from fixed templates.

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/dictate` | | state of the installed app + the latest installer action (below) |
| POST | `/api/dictate/actions` | `{action, shortcuts?, autostart?, remove_settings?, mode?, pane?}` | `202 {id}`; `403`, `409`, `422`, `503` |
| GET | `/api/dictate/actions/{id}` | | one action's `{id, action, status, steps, error, log_tail}`; `404` (`GET /api/host/actions/{id}` answers the same) |

```jsonc
// GET /api/dictate
{ "platform": "linux",                      // "linux" | "darwin" | "unknown" (host.json, else unknown)
  "helper": { "online": true },             // run/helper/alive is under 5 s old
  "installed": true, "version": "0.1.0",
  "running": true, "autostart": true,
  "shortcuts": { "dictate": "RightCtrl", "translate": "Meta+Alt+T" },   // the shortcut IN FORCE, both platforms:
                                            // a chord, or the app's single key (RightCtrl / RightAlt / RightMeta);
                                            // null when blank / absent
  "chords": { "dictate": "Meta+Alt+D", "translate": "Meta+Alt+T" },      // the stored chords (additive): the
                                            // entry's chord, else shortcuts.json's — the card's editor posts these
                                            // back, because the Linux API refuses a single key as a chord (422)
  "kde_ok": true,                           // kbuildsycoca6 is installed (the menu cache refresher)
  "kde_settings": true,                     // a KDE shortcut editor is installed
  "app_url": "http://127.0.0.1:8010",       // the installed dictate.conf's APP_URL
  "translate_target": "en",                 // the second key's language (allowlist, default "en")
  "shortcut_mode": "toggle",                // "hold" | "toggle" (design #48 C2; unknown/absent = "toggle")
  "hold_available": true,                   // this user is in the `input` group and an event keyboard opens
  "chords_owned": "kde",                    // "listener" (hold, listener ready) | "kde" | "none"
  "listener": { "state": "off",             // "off" | "ready" | "no-permission" | "failed"
                "devices": 0,               // keyboards the listener opened (0 unless ready)
                "reason": null },           // the app's own sentence (null when blank)
  "action": { "id": "01j…", "action": "dictate_enable", "status": "done",
              "steps": [{ "key": "app", "label": "Whisper Dictate app", "status": "done" }, /* … */],
              "error": null } }
```

- **Where each field comes from** — the helper writes `run/helper/dictate.json` on every poll (it calls
  `worker/dictate-install.sh status`, which reads the host's own files; the files are the source of truth, not the
  last request). `platform` comes from `run/helper/host.json`, `helper.online` from `run/helper/alive`, and
  `action` from the newest status file under `run/helper/status/` (plus a still-queued request, which reads
  `status: "queued"`). `installed` = the binary is executable **and** the visible `.desktop` entry exists;
  `version` = the install record (`~/.local/state/whisper-asr/installed.json`), empty unless installed;
  `running` = the pidfile or a live process of `~/.local/bin/whisper-dictate`; `autostart` = the autostart entry
  exists; `shortcuts` = the shortcut **in force**: the `X-KDE-Shortcuts` value of the hidden chord entry (dictate from
  `whisper-dictate-dictate.desktop`, translate from `whisper-dictate-translate.desktop`), or — while both hidden
  entries exist — the app's own single key from `shortcuts.json`'s `single_keys` (a lone modifier is never KDE's, so
  the app's listener owns it in both modes; this is the same field the Mac installer publishes). `chords` = the
  **stored** pair the card's editor posts back: the entry's chord when it has one (a chord changed in KDE's own
  editor wins, review W1), else `shortcuts.json`'s `chords` (hold mode carries none on the entries), kept across
  `turn_off` so the next Enable reuses the pair; a helper that sends no `chords` (the Mac installer, any helper from
  before this field) yields `chords == shortcuts`. `kde_ok` =
  `kbuildsycoca6` is on `PATH`;
  `kde_settings` = at least one of `systemsettings`, `kcmshell6` or `systemsettings5` is installed.
  `app_url` and `translate_target`
  are read from the installed app's own config, `~/.config/whisper-asr/dictate.conf` (the install record's
  `app_url` is only the fallback), so the card shows the address and language the app actually uses. An unknown
  `translate_target` reports `"en"`.
  `shortcut_mode`, `hold_available` and `chords_owned` come from the mode the installer wrote
  (`~/.local/state/whisper-asr/shortcuts.json`) and from who really holds the chords; `listener` is the app's own
  `~/.local/state/whisper-asr/listener.json`, published only while that file belongs to the app that is running (a
  record from an earlier run, or from a process that is gone, reads `{"state": "off", "devices": 0, "reason": "the
  app is not running" | "from an earlier run" | "the listener has not started yet"}`). `chords_owned` is
  `"listener"` only when the mode is `hold` **and** the listener reports `ready` — a hold install whose listener
  failed owns nothing; `"none"` when dictation is off. Every one of the four is normalised: a helper from before
  design #48 C2 publishes none of them and the card still gets `toggle`/`none`/`off`. The API never writes a host
  file and makes no request to the host on this GET, so polling it is free.
- **Actions** (`POST /api/dictate/actions`, `extra="forbid"`, one at a time):

| `action` | What the helper does | Payload |
|---|---|---|
| `enable` | first installs whatever the app needs from a fixed package table (only the missing components — see **System packages** below), asks once for keyboard access when `mode` is `hold` (see **Shortcut mode** below), then installs the app, the three menu entries (one visible, the two hidden chord entries) and the autostart entry, registers the chords, seeds the config **only if it does not exist** (with `APP_URL` from the page that installed it, scheme included — see **`app_url`** below; an existing config — `PASSWORD`, `MODEL`, `LANGUAGE`, `MAX_SECONDS`, `TRANSLATE_TARGET`, `AUTO_STOP_SILENCE`, `SILENCE_SEC`, `SILENCE_RMS`, `SHOW_MIC_BUBBLE` — is never overwritten), then starts the app | `shortcuts?`, `autostart?` (**default `true`** — decision 42i-d), `mode?` |
| `turn_off` | stops the app, deletes the two hidden chord entries (`whisper-dictate-dictate.desktop`, `whisper-dictate-translate.desktop`) and leaves the visible entry without a chord; the app and the visible entry stay installed, so re-enabling is instant. Writes `mode: "toggle"` and keeps the pair for the next Enable | — |
| `uninstall` | stops the app, removes app + shared files, all three entries, the autostart entry and `shortcuts.json`; the config is **kept** unless `remove_settings: true` | `remove_settings?` |
| `set_shortcuts` | rewrites all three entries with the new chords (the visible one stays chordless) + refreshes the KDE menu cache. With `mode` and no `shortcuts` it changes only who owns the chords and keeps the installed pair | `shortcuts` **or** `mode` (one of the two) |
| `set_autostart` | writes or removes `~/.config/autostart/whisper-dictate.desktop` | `autostart` (**required**) |
| `open` | starts the installed app with `--settings` (a note only when it already runs) | — |
| `open_settings` | opens KDE's own keyboard-shortcut editor, detached; returns as soon as it is spawned (with the same session display as `start`, and a failure when it could not open a window — see below). Fails with `Couldn't open the shortcut settings — systemsettings isn't installed.` when no editor exists | — |

- **Starting the app when the helper has no display.** The helper is a systemd *user* service, so after a reboot it
  can come back without `DISPLAY`/`WAYLAND_DISPLAY`. Both `enable`'s `start` step and `open` then ask `loginctl`
  for this user's own first active `x11`/`wayland` session (never another user's) and hand the app `DISPLAY` (the
  session's `Display`, `:0` for an x11 session, or the XWayland socket on wayland), `WAYLAND_DISPLAY` (the newest
  `wayland-*` socket in the session's runtime dir) and — because the app is an X11 client — the session's X cookie
  as `XAUTHORITY` (`<runtime dir>/xauth_*`, else `~/.Xauthority`). A display the helper already has always wins;
  discovery is only the fallback. With no active session the step fails with `Couldn't start Whisper Dictate — no
  active graphical session found for <user> (log in on this machine's desktop, then try again).` and nothing is
  launched. `scripts/install-helper-service.sh` also imports `DISPLAY`, `WAYLAND_DISPLAY` and
  `XDG_CURRENT_DESKTOP` into the user manager when it installs the unit (`make up` / `make helper-start`), so a
  freshly started helper normally has them already.
- **The X socket is only used when it is ours and answers.** `/tmp/.X11-unix` (hook: `DICTATE_X11_SOCKETS`) holds one
  socket per X server or XWayland, including a display manager's root-owned `:0` and other users' sessions. Only a
  socket this user owns (`test -O`) is a candidate, the **newest** first (the compositor's current one), and each is
  probed before it is exported: a connect on the socket (`DICTATE_PYTHON`), or `xdotool getdisplaygeometry -display
  :N` when no Python is available. A stale socket left by a dead session, a newer dead socket, or no probe tool at
  all means **no** `DISPLAY` is invented: the step falls back to Wayland only, and if that leaves nothing it fails
  honestly with `found the <type> session but not its display (…)`.
- **A step that could not open a window says so.** With a display in place (its own or the discovered one), an app
  that exits within the first 0.4 s is a **failure**, not "it will start with the session": the step fails with
  `Couldn't start Whisper Dictate — it exited at once. Last lines of ~/.local/state/whisper-asr/dictate.log: …`.
  `open_settings` spawns the editor with the same discovered session environment and, when it has already exited,
  waits for its status: a non-zero status fails with `Couldn't open the shortcut settings — <editor> kcm_keys exited
  with status N (is a display available to the helper?)`, and only then is `opened the keyboard shortcut settings`
  reported. (A zero status from an already-gone process is KDE handing the window to a running instance.)
- **`app_url`** (only `enable` carries it): the address the dictation app will POST to. It comes from the page that
  sent the request **including its scheme** — `X-Forwarded-Proto` first (a TLS-terminating proxy such as the owner's
  Caddy sends `https`; only `http`/`https` are accepted, and the first value of a comma list), else this connection's
  own scheme, else `http`. The host still comes from the `Host` header and must match
  `^https?://[A-Za-z0-9.:-]{3,80}$`, so no other header can add an address; anything else falls back to
  `http://127.0.0.1:8010`. The installer seeds it into `dictate.conf` only when that file has no `APP_URL`, and both
  the install record (`~/.local/state/whisper-asr/installed.json`) and `GET /api/dictate` prefer the config's
  address over the request's, so a later Enable from a plain-http page cannot downgrade an `https://…` address the
  owner uses. (`GET /api/dictate` reports a config edited by hand within ~5 s: the helper re-runs the status script at
  most that often, forces it after every action, and leaves the last file in place while the helper is offline.)
- **Payload rules** (all `422`, before anything is queued): `shortcuts` is only for `enable`/`set_shortcuts`
  (`"shortcuts is only for enable or set_shortcuts"`), `autostart` only for `enable`/`set_autostart`
  (`"autostart is only for enable or set_autostart"`), `remove_settings` only for `uninstall`
  (`"remove_settings is only for uninstall"`), `mode` only for `enable`/`set_shortcuts` (`"mode is only for enable
  or set_shortcuts"`) and only as `"hold"` or `"toggle"` (`"\"mode\" must be \"hold\" or \"toggle\""`),
  `set_shortcuts` needs **either** both chords (`"set_shortcuts needs both shortcuts (dictate and translate)"`)
  **or** a `mode` (the Settings row changes only the owner), `set_autostart` needs the flag
  (`"set_autostart needs autostart"`). An unknown `action` is `422 "action must be one of enable, turn_off,
  uninstall, set_shortcuts, set_autostart, open, open_settings"`.
- **Chord grammar:** 1–4 modifiers from `Meta`, `Ctrl`, `Alt`, `Shift` (no duplicates), then exactly one final key
  — `A–Z`, `0–9`, `F1–F24`, `Print`, `Pause` or `ScrollLock` — joined with `+`, at most 40 characters. A chord may
  also be a **single safe key with no modifier**: `F1`–`F24`, `Print`, `Pause` or `ScrollLock`. Those keys never
  type a character, so a solo press cannot leak text into the app the owner is in; letters, digits, `Space`,
  `Enter`, `Tab` and the modifiers themselves still need a modifier (`A`, `1`, `Space`, `Ctrl` are refused). The
  same six key kinds are allowed after modifiers (`Ctrl+Print`, `Meta+Alt+Pause`), which is what the recorder and
  the installer already produce. Matching is case-insensitive for the **key** (`f8`, `print`, `Meta+f12` are
  accepted); the **modifiers** must be spelled `Meta`, `Ctrl`, `Alt`, `Shift`, so `meta+alt+pause` is refused even
  though its key is recognised. Defaults `Meta+Alt+D` (dictate) and `Meta+Alt+T` (translate).
  Anything else is refused with `422 {"error": "invalid shortcut: <the chord> — use 1-4 modifiers (Meta, Ctrl,
  Alt, Shift) and one key, or a single F1-F24, Print, Pause or ScrollLock", "detail": …}` — one sentence, the
  same in `error` and `detail`, so the card renders it verbatim. The installer validates again before writing a
  file and fails its step with the short form `invalid shortcut: <the chord>`; its matcher is case-insensitive
  too (on the key; the modifiers are folded the same way there), so a chord this check accepts is never refused
  there. Because the installer writes `X-KDE-Shortcuts` verbatim, the app sends the **canonical** spelling of the
  key: a solo safe key is trimmed and normalised (`f8` → `F8`, `print` → `Print`), and in a modifier chord the
  three named keys are normalised too (`Ctrl+PRINT` → `Ctrl+Print`), while the modifiers keep the case and the
  order they came in and an F-key keeps its case (`Ctrl+Shift+f5` stays as it came). A request value is
  never interpolated into a command.
- **The two chords must differ (owner decision 2026-10-27, A).** KGlobalAccel keeps one grab per chord, so a second
  entry registering the same chord is silently dropped: both steps report `done` and one key simply never fires.
  `enable` (when it carries `shortcuts`) and `set_shortcuts` are refused with
  `422 {"error": "That combination is already used by Dictate/Translate — choose another.", "detail": <the same>}`
  — one sentence, nothing appended, nothing queued. The comparison folds what KDE cannot tell apart: the key's
  case (`F8` = `f8`), a named key's spelling (`Print` = `print`) and the order of the modifiers (`Ctrl+Meta+D` =
  `Meta+Ctrl+D`), because a grab is matched by key plus modifier bits. A pair that differs only in spelling is
  therefore a clash too. The check runs **after** the per-chord grammar check, so a value that is not a valid
  chord at all still gets its own sentence: `Meta+Ctrl+D` vs `meta+ctrl+d` is `422 "invalid shortcut: meta+ctrl+d
  — use …"` (the modifiers are case-sensitive), not the clash line. A `null`/absent chord is never a clash (only
  `enable` may omit `shortcuts`, and then the installer keeps what is installed). The installer refuses the same
  pair a second time — defence in depth, because a hand-written request never passes through this API: its
  `shortcuts` step compares the pair it is about to write (for `enable` that is the installed/default pair when
  the request carries none) and fails with the same sentence, so a `set_shortcuts` action's `error` reads
  `"Shortcuts failed: That combination is already used by Dictate/Translate — choose another."` On the `enable`
  path the same pair is checked one step **earlier**, at the top of the `menu_entry` step: the steps run
  `packages` → `permission` → `app` → `menu_entry` → `shortcuts`, so a lock only in `shortcuts` would leave both
  hidden `.desktop` entries already rewritten with the clashing pair (found in QA, 2026-10-27). A clashing `enable`
  therefore fails at `menu_entry` — `"Application menu entry failed: That combination is already used by
  Dictate/Translate — choose another."` — with no menu entry written, no menu-cache rebuild and no KGlobalAccel
  call (the earlier `packages`/`permission`/`app` steps have already run; an invalid chord is still reported by
  `shortcuts` as `"invalid shortcut: …"`, since the guard only adds the clash refusal). `turn_off` and `uninstall`
  are unaffected.
- **Shortcut mode (design #48 C2).** `mode: "toggle"` (the default) means KDE owns the two chords: the hidden
  entries carry `X-KDE-Shortcuts` and are bound through KGlobalAccel. `mode: "hold"` means the running app's own
  `/dev/input` listener owns them instead: the hidden entries are written **without** a chord and KGlobalAccel is
  made to release the live grabs, so no sign-out is needed and KDE presses nothing on its own. The mode, the pair
  and what the owner asked for live in `~/.local/state/whisper-asr/shortcuts.json` (0600, written only by the
  installer): `{mode, requested, chords: {dictate, translate}, hold_available, written_at}`; the app re-reads it
  every 2 s and starts/stops its listener from it, so the **file is the truth**, never a control in the UI. Hold is
  clamped by keyboard access — the user must be in the `input` group **and** a `/dev/input/event*` keyboard must
  open (the listener's own `KEY_A`/`KEY_Z`/`KEY_ENTER` heuristic) — and the release is clamped by KGlobalAccel:
  hold is published **only when the release is confirmed** (`setShortcut <id> 0` accepted, nothing read back, the
  saved chord forgotten). Otherwise the action still succeeds but the file says `mode: "toggle"` with
  `requested: "hold"` and the step log says `Hold to talk isn't available — KDE still holds the chords (…), so
  Press to start and stop stays on (…)`; after a sign-in a new Enable retries hold on its own. Switching back to
  toggle publishes `mode: "toggle"` first, waits (bounded, ~6 s) for the app to stop its listener, and only then
  hands the chords back to KDE, so KDE's `--toggle` can never land on a live listener take. A chord-only
  `set_shortcuts` never changes the mode (it keeps the file's `mode`); `turn_off` writes `toggle`; `uninstall`
  removes the file. `dictate.sh` (the headless toggle) says `hold mode needs the running app; using a toggle take`
  on stderr when it is pressed in hold mode.
- **Steps** (each `steps[].status` is `pending` | `running` | `done` | `failed`; labels are rendered verbatim):

| `action` | Steps (key → label) |
|---|---|
| `enable` | `packages` System packages → `permission` Keyboard access → `app` Whisper Dictate app → `menu_entry` Application menu entry → `shortcuts` Shortcuts → `autostart` Autostart → `start` Start |
| `turn_off` | `stop` Stop → `shortcuts` Shortcuts → `autostart` Autostart |
| `uninstall` | `stop` Stop → `app` Whisper Dictate app → `menu_entry` Application menu entry → `shortcuts` Shortcuts → `autostart` Autostart → `settings` Settings |
| `set_shortcuts` | `permission` Keyboard access → `shortcuts` Shortcuts |
| `set_autostart` | `autostart` Autostart |
| `open` | `open_app` Open app |
| `open_settings` | `open` Keyboard settings |

- **System packages** (the first `enable` step; owner request 2026-10-24: no terminal, no manual install). It checks
  what the app actually needs rather than assuming, and installs **only** the missing parts:
  `pw-record`, `wtype`, `xdotool`, `notify-send`, PyGObject + GTK 3 (`python3 -c 'import gi;
  gi.require_version("Gtk", "3.0")'`) and an AppIndicator typelib (`AyatanaAppIndicator3`, else `AppIndicator3`);
  on KDE only, `kbuildsycoca6`. The distribution family comes from `/etc/os-release` (`ID`/`ID_LIKE`): that
  family's manager is used when it is installed, otherwise the first of `pacman`, `apt-get`, `dnf`, `zypper`. Names come from a **fixed**
  table — no request content, no user input and no arbitrary package name ever reaches the command:

  | component | pacman | apt-get | dnf | zypper |
  |---|---|---|---|---|
  | `pw-record` | `pipewire` | `pipewire-bin` | `pipewire-utils` | `pipewire-tools` |
  | `wtype` / `xdotool` | `wtype` / `xdotool` | `wtype` / `xdotool` | `wtype` / `xdotool` | `wtype` / `xdotool` |
  | `notify-send` | `libnotify` | `libnotify-bin` | `libnotify` | `libnotify-tools` |
  | GTK 3 + PyGObject | `gtk3 python-gobject` | `gir1.2-gtk-3.0 python3-gi` | `gtk3 python3-gobject` | `gtk3 python3-gobject` |
  | AppIndicator | `libayatana-appindicator` | `gir1.2-ayatanaappindicator3-0.1` | `libayatana-appindicator-gtk3` | `libayatana-appindicator3-1` |
  | `kbuildsycoca6` (KDE) | `kservice` | `kservice` | `kf6-kservice` | `kservice` |

  Nothing missing → the step succeeds immediately (`system packages: everything already installed`) and no package
  manager runs at all. The components are split into **required** — a recorder, GTK 3, an AppIndicator typelib and
  one typing path (`wtype` or `xdotool`, either one) — and **optional** — `notify-send`, the second typing tool and
  `kbuildsycoca6` on KDE. A required piece that cannot be installed fails the step with the exact command to run;
  a missing extra only logs `system packages: optional extras not installed: …` and Enable carries on to the app,
  the menu entry, the shortcuts and Start (no package manager, no elevator, a non-zero exit or a still-missing
  extra are all tolerated for extras).
  Otherwise it installs as root through, in this order: the process itself when it already is root; `pkexec` when
  it exists and either a graphical session is visible (`DISPLAY`, `WAYLAND_DISPLAY`, or `XDG_SESSION_TYPE` x11 /
  wayland) **or** there is no terminal at all — the helper runs detached, where pkexec fails fast instead of waiting
  for an answer that cannot come; then `sudo -n`, only after `sudo -n true` proved passwordless sudo works. A
  password prompt on a terminal is never attempted. The step log names the path used (`pkexec (graphical
  session)`, `pkexec (no display or terminal; tried anyway)`, `sudo -n (passwordless)`), a failed attempt falls
  through to the next, and when every one fails the step fails with the exact command to run by hand. The command
  is a fixed template (`sudo pacman -S --needed --noconfirm …`, `sudo apt-get install -y …`, `sudo dnf install -y …`,
  `sudo zypper --non-interactive install …`) under a 300 s timeout; the manager's exit code and its last 12 lines go
  into the action's log, and the step then re-checks and fails naming what is still missing rather than claiming
  success. Environment hooks (test-only): `DICTATE_PKG` (the package manager — one word), `DICTATE_PYTHON` (the
  interpreter that must import `gi`), `DICTATE_PKEXEC` (the graphical elevator — one word), `DICTATE_PKG_DRY_RUN=1`
  (print the command, run nothing). A value with a space in `DICTATE_PKG`/`DICTATE_PKEXEC` would word-split into
  extra arguments, which is why both are documented as one word.
- **Chord migration on `enable`.** A request without `shortcuts` sends no `shortcuts` key at all: the installer then
  keeps the installed chord (hidden dictate entry → a pre-fix install's visible entry → the default). The app never
  fills in default chords for `enable` — doing so overwrote an installed chord (fixed 2026-10-24). `set_shortcuts`
  always carries both chords, so `enable` with `shortcuts` is only the card's repair path.
- **Action state:** `status` is `queued` | `running` | `done` | `failed` | `cancelled`; on a failed step `error`
  is `"<step label> failed[: <the installer's ERROR line>]"`. Every step is idempotent and a failure never rolls
  back what already worked — Retry re-runs the whole action.
- **Errors:** `409 {"error": "another action is running (<action>)"}` (one host action at a time, the worker setup
  included); `503 {"error": "the host helper is offline (it starts with make up)"}`; `403` cross-origin (same
  `Origin` rule as the host actions); `404` for an unknown action id.
- **How the shortcuts are registered:** KDE runs an entry's `Exec` line **verbatim** when its chord is pressed, so
  each chord gets its own entry and the entry's `Exec` carries the verb. The dictate chord lives on the hidden
  `whisper-dictate-dictate.desktop` (`Exec=… --toggle`, `NoDisplay=true`), the translate chord on
  `whisper-dictate-translate.desktop` (`Exec=… --translate`), and the helper writes the chord into that entry's
  `X-KDE-Shortcuts=` line and runs `kbuildsycoca6` to refresh the KDE menu cache. The visible entry deliberately
  carries **no** chord: a chord there launched the app with no verb, so an instance that was already running logged
  `already running; no verb requested` and pressing the shortcut typed nothing (fixed 2026-10-24;
  `enable`/`set_shortcuts` migrate a pre-fix install by moving its visible entry's chord to the hidden dictate
  entry). If `kbuildsycoca6` is missing the entries are still written and the step succeeds with a note; if it
  fails the step fails with `Couldn't register the shortcuts — kbuildsycoca6 failed. The entries are written.`
- **A changed chord applies immediately (KGlobalAccel rebind, 2026-10-27).** `X-KDE-Shortcuts` + `kbuildsycoca6`
  only give KDE the entry's *default*: the running KGlobalAccel keeps the keys it already holds, so a chord changed
  from the card kept firing the **old** one until the session restarted (owner-reported). After the entries are
  written the installer therefore also talks to KGlobalAccel itself, best effort and only on KDE. KDE is detected
  from `XDG_CURRENT_DESKTOP` / `XDG_SESSION_DESKTOP` / `DESKTOP_SESSION`; because the host helper is a systemd
  *user* service with **none** of them, an empty environment falls back to a read-only
  `NameHasOwner("org.kde.kglobalaccel")`, then `("org.kde.KWin")` on the session bus (a named other desktop is
  trusted, no bus probe). A rebind that cannot run always logs
  `shortcuts: live rebind skipped (<reason>)` — `not a KDE session`, `no session bus` or
  `dbus-send not found` — so it is never silent again (the first version read only `XDG_CURRENT_DESKTOP` and
  skipped silently through the helper). Then:
  1. a pre-fix install kept its dictate chord on the visible entry: when `kglobalshortcutsrc` still remembers one
     for `whisper-dictate.desktop`, that grab is released (`setShortcut … 0`) and its `_launch` key is deleted with
     `kwriteconfig6` (`--group services --group <entry>.desktop`, the CLI's two-level form for a nested group);
  2. each hidden entry is set with `setShortcut <actionId> <the Qt key int> 6` (`6` = `SetPresent|NoAutoloading`,
     the flags KGlobalAccel's own library sends) — the live grab changes at once — and its `_launch` key is then
     **written with the new chord**, so `kreadconfig6` names what is in force and no previous chord survives
     (the entry's `X-KDE-Shortcuts` stays its default);
  3. both are read back with `shortcutKeys`; a key KGlobalAccel dropped is set once more (a chord swap drops the
     first one, because the other entry still holds it), and a read-back that still reports **nothing** — the
     state right after `turn_off` deleted an entry, when KGlobalAccel has not re-read it yet — is re-sent every
     second, per entry, until KDE takes the chord or a wall-clock deadline passes (`DICTATE_KDE_SETTLE_SEC`,
     default 10 s; a deadline and not a pass count, because a wedged KGlobalAccel makes every call sit on its 3 s
     timeout). What is left after that is only the honest note. Both `_launch` keys are written once more, last,
     because KGlobalAccel re-saves its own line a moment after each set — so the file always ends up naming
     exactly the chord that is live.
  `<actionId>` is the four-field tuple `[<entry>.desktop, _launch, <the entry's Name>, <the same Name>]` — passed
  to `dbus-send` **unquoted** (`array:string:<desktop>,_launch,<name>,<name>`; a quoted element keeps its quotes
  as part of the name and creates a second, disconnected component). Only the first two fields are matched, so the
  friendly pair is documentation: the entry's `Name=` when the file is there, else (the `uninstall` path, whose
  `menu_entry` step removes the entries first) the file name itself. The key int is the Qt code plus the modifier
  bits (`Meta` 0x10000000, `Alt` 0x08000000, `Ctrl` 0x04000000, `Shift` 0x02000000, so `Meta+Alt+D` is `402653252`
  and a solo `F8` is `16777271`). A missing `dbus-send`, `kwriteconfig6`/`kreadconfig6`, a missing session bus or a
  KGlobalAccel that does not answer only add a note (`… applies at the next sign-in`); the step never fails
  because of it, and `turn_off`/`uninstall` release both grabs and forget the groups the same way.
- **KDE conflict detection is not implemented.** `kde_ok` only says `kbuildsycoca6` exists, and the API never
  claims a chord is free: if KGlobalAccel drops a clashing key, the rebind's read-back sees it and logs a note, but
  the action still succeeds. The fallback is the card's manual path: **Open Keyboard Settings** (`open_settings`)
  to settle a clash in KDE, or its **Copy command** button (`whisper-dictate --toggle`) to bind a chord by hand.
- **Installed paths** (every one honours `HOME`/`XDG_DATA_HOME`/`XDG_CONFIG_HOME`/`XDG_STATE_HOME`):
  - `~/.local/bin/whisper-dictate` (0755, the app) and `~/.local/share/whisper-dictate/`
    (`dictate_core.py`, `icons/`);
  - `~/.local/share/applications/whisper-dictate.desktop` — the visible menu entry (`Exec` without an argument, a
    `Settings…` action, **no** chord), `whisper-dictate-dictate.desktop` — `NoDisplay=true`,
    `Exec=… --toggle`, the dictate chord, and `whisper-dictate-translate.desktop` — `NoDisplay=true`,
    `Exec=… --translate`, the translate chord (KDE needs one entry per chord);
  - `~/.config/autostart/whisper-dictate.desktop`;
  - `~/.config/whisper-asr/dictate.conf` (**0600**, seeded once from `dictate/linux/dictate.conf.example`,
    never rewritten by the installer — it holds `APP_URL`, `PASSWORD`, `MODEL`, `LANGUAGE`, `MAX_SECONDS`,
    `TRANSLATE_TARGET`, `AUTO_STOP_SILENCE`, `SILENCE_SEC`, `SILENCE_RMS` and `SHOW_MIC_BUBBLE`; the app's own
    Settings writes it);
  - `~/.local/state/whisper-asr/` — `installed.json` (version/app_url), `dictate.pid`, `dictate.log`.
  - `uninstall` removes all of the above **except** `dictate.conf` and that state folder, which stay unless
    `remove_settings: true` (owner decision 2026-10-24: keep the user's settings by default).
- **The second dictate key and translation:** a `translate_target` of `en` uses Whisper's own task —
  `POST /v1/audio/translations` — while any other target transcribes first
  (`POST /v1/audio/transcriptions` with the configured model/language/vocabulary prompt) and then posts the text
  to `POST /v1/text/translate` ("A chosen target language" above). The target is a config value, not an app
  setting: changing it means editing `~/.config/whisper-asr/dictate.conf` (the app's own Settings → Translate
  target does that for you). Installing again never rewrites the config; the card only reports the value.
- **Rule: the container never writes host files.** `worker/host-helper.sh` is the single writer, and it only runs
  its allowlisted actions (`POST /api/dictate/actions` maps to seven of them; they are deliberately not reachable
  through `POST /api/host/actions`, which stays the worker installer). The app's side of the contract is one JSON
  request file in a shared folder and a JSON status file back — no shell, no path, no chord is ever interpolated
  into a command.



### macOS
Same endpoints and request shape; the helper's `host.json` `platform: "darwin"` switches everything below. The
helper runs **`worker/dictate-install-mac.sh`** (same CLI as the Linux installer; the Linux script is never run on a
Mac) and the app installed is `~/Applications/Whisper Dictate.app` (`dictate/mac/build.sh` → `dictate/mac/install.sh`).

**Steps and labels** (host.py `MAC_STEPS` / `MAC_LABELS` = host-helper.sh `steps_for` / `label` on Darwin; the card
renders the labels verbatim):

| action | steps (key → label) |
|---|---|
| `enable` | `toolchain` Command Line Tools → `build` Build → `app` Whisper Dictate app → `shortcuts` Shortcuts → `autostart` Launch at login → `start` Start → `permission` Permissions |
| `turn_off` | `stop` Stop → `shortcuts` → `autostart` |
| `uninstall` | `stop` → `app` → `shortcuts` → `autostart` → `settings` Settings |
| `set_shortcuts` | `shortcuts` (no keyboard-access step on a Mac) |
| `set_autostart` | `autostart` |
| `open` | `open_app` Open app |
| `open_settings` | `open` Privacy & Security |

- `toolchain`: passes at once when the installed app is already built from this checkout; otherwise needs the
  Command Line Tools (`xcode-select -p` holding a real `swiftc`) on Apple silicon, else fails with
  `Couldn't build Whisper Dictate — the Command Line Tools are not installed — run xcode-select --install in
  Terminal, then Enable again.` The command is printed, **never run**; `/usr/bin/swiftc` and `/usr/bin/python3`
  (shims that open the install dialog) are never run.
- `build` / `app`: **skipped when the installed app's sealed source hash equals the checkout's** (`build.sh
  --print-hash`), so an Enable never rebuilds/re-signs a current app (TCC grants kept). Before a real build, a
  **signing pre-check** signs a scratch copy of `/usr/bin/true` with exactly the identity `build.sh` will use
  (`build.sh --print-sign-id`: `DICTATE_SIGN_ID`, else the login keychain's "Whisper Dictate Local" — the installed
  app's certificate when several share that name, with a warning in the log) under a 20 s deadline: from the
  helper's launchd context the keychain may want a one-time "codesign wants to sign using key …" approval (a
  keychain dialog, not TCC). If that dialog goes unanswered or codesign can't use the key, the step fails with
  `Couldn't build Whisper Dictate — signing needs a one-time approval (…): run make dictate once in Terminal and
  choose Always Allow (not Allow — Allow covers a single signature) when macOS asks to use the Whisper Dictate Local
  key (or Keychain Access → that key's private key → Access Control → add /usr/bin/codesign), then Enable again.`
  `--print-sign-id` = `-` (no identity, or `DICTATE_SIGN_ID=-`) = no pre-check (build.sh signs ad-hoc and says so).
  `build.sh` itself then runs with `DICTATE_SIGN_DEADLINE_SEC=60`: its own codesign is stopped after 60 s on an
  unanswered dialog and the build's last line says `codesign waited 60s for the keychain — … choose Always Allow
  (not Allow) …` (the step error). Then `build.sh` (output
  streamed into the action log; a failure names its last line) and `install.sh` (verified, atomic; its `ERROR`
  becomes the step error). A running copy is **never quit**: the log says `Whisper Dictate is running the previous
  version (pid N) — quit it from its menu and open it again`. The first Enable seeds `~/.config/whisper-asr/
  dictate.conf` (0600) from `dictate/mac/dictate.conf.example` with `APP_URL` = the page's address; an existing
  config is never rewritten.
- `shortcuts`: **merges** into `~/.local/state/whisper-asr/shortcuts.json` (the app writes it too; the state folder
  is created 0700). If the file changes while the merge is computed (the app saving), it is merged again (3 tries). Keys it owns:
  `mode, requested, chords.dictate, chords.translate, hold_available (always true), written_at`; every other
  top-level key and every other `chords` sub-key is kept. With no pair in the request the file's chords (incl. the
  #59 single keys `RightMeta`/`Fn`/`RightAlt`) are kept, missing ones become `Ctrl+Alt+D` / `Ctrl+Alt+T`; with
  no `mode` the file's mode is kept. An unchanged file is not rewritten. `turn_off` keeps the file; `uninstall`
  removes only `permissions.json` (the shortcuts stay with the settings unless `remove_settings`).
- `autostart` (Launch at login): writes or removes `~/Library/LaunchAgents/local.whisper-asr.dictate.plist`
  (`/bin/sh` gate → `exec /usr/bin/open -b local.whisper-asr.dictate`, `RunAtLoad`, `LimitLoadToSessionType Aqua`).
  The gate reads `LAUNCH_AT_LOGIN` from dictate.conf like the app's ShellConf (`export LAUNCH_AT_LOGIN=…`, quotes,
  a trailing ` # comment`, last line wins), so the app's own Settings switch still wins at login. The plist
  is **written, never bootstrapped** (that would launch the app now); off = `launchctl bootout` of that label only,
  then the file is removed. The helper's `local.whisper-asr.helper` agent is never touched.
- `start` / `open_app`: `open "<~/Applications>/Whisper Dictate.app"` (LaunchServices, so TCC bills the app, never
  the helper); waits up to 10 s for the process, else fails with the last lines of `dictate.log`. Already running →
  `already running (pid N)`, never a second copy.
- `permission`: read-only — what the running app wrote to `permissions.json` (only when its `pid` is the running
  app's), never a probe; a missing grant is a log line, not a failure.
- `stop`: `TERM` the installed app's own process (matched by its executable path), `KILL` after 5 s.
- `open` (`open_settings`): `x-apple.systempreferences:com.apple.preference.security` with `?Privacy_Microphone`,
  `?Privacy_Accessibility` or `?Privacy_ListenEvent` for `pane` `microphone` / `accessibility` /
  `input_monitoring`; without a pane, the first permission the running app reports missing, else Privacy &
  Security itself.

**`pane`** (new, optional): only for `open_settings` (`422 "pane is only for open_settings"` otherwise), one of
`microphone`, `accessibility`, `input_monitoring` (`422` for anything else). The helper drops any other value again;
the Linux installer ignores it.

**Offline first:** with no helper heartbeat every action is `503 "the host helper is offline (it starts with make
up)"` **before** any chord check (host.json may be from an earlier run, so the platform rules could be stale).

**Enable / Retry:** send no `shortcuts` (the installer keeps the file's chords; with no `mode`, its mode too). The
state can show a chord the app accepts but the console grammar doesn't (`Ctrl+Alt+Space`, arrows, punctuation —
the app's own Settings recorder writes those); sending that back as a pair is a `422`, never an overwrite. A pair
equal to the file's chords is a no-op (the file is not rewritten).

**Chords on macOS** (host.py `valid_chord(…, "darwin")` + `mac_chord_refusal`, the installer's `mac_chord_refusal`,
`dictate/mac` `Chord.parse` + `hotKeyRefusal` — three copies): the Linux grammar (Meta = ⌘, Alt = ⌥) plus the #59
single keys (`RightMeta`, `Fn`, `RightAlt`, any case, sent in that spelling); a letter key is sent upper-case
(`Ctrl+Alt+d` → `Ctrl+Alt+D`, the app's storage spelling). Refused with these `422` sentences (verbatim):
`⌥D is refused by macOS (⌥ or ⌥⇧ alone) — add ⌃ or ⌘.` · `F24 isn't on a Mac keyboard — pick F1–F20.` ·
`⇧D is how you type — add ⌃, ⌥ or ⌘.` · `⌘V is how Whisper Dictate pastes — pick another.` ·
`⌘D is a standard Mac shortcut — add ⌃ or ⌥.` (glyphs in ⌃⌥⇧⌘ order). A grammar failure is `invalid shortcut: X — use
… or a single key: RightMeta, Fn or RightAlt`. The clash rule compares Carbon hot keys: `Print`/`ScrollLock`/`Pause`
are `F13`/`F14`/`F15` on a Mac, and two identical single keys clash. Linux's `Ctrl+V`/editing refusals do not apply.

**State** (`GET /api/dictate`, additive; on Linux the five new fields are `null`). dictate.conf is read with the
app's own ShellConf rules (`export`, shlex quoting, `# comments` outside quotes, last line wins):

```jsonc
{ "platform": "darwin", "helper": { "online": true },
  "installed": true, "version": "0.1.0", "build": "202610291951",      // Info.plist (never by running the app)
  "running": true, "autostart": true,                                   // autostart = our LaunchAgent plist exists
  "launch_at_login": true,                                              // the app's own LAUNCH_AT_LOGIN (default on)
  "shortcuts": { "dictate": "Ctrl+Alt+D", "translate": "RightMeta" },   // what the app registers, resolved with
      // the app's own rules (Chord.parse: Space/Enter/arrows/punctuation/`Control`…, its storage spelling; a chord
      // it refuses -> the default; 59e: translate equal to dictate -> Ctrl+Alt+T, null if even that clashes).
      // null = not installed, or shortcuts.json unreadable/unparseable (the app keeps what it had: unknown)
  "chords": { "dictate": "Ctrl+Alt+D", "translate": "RightMeta" },      // == shortcuts: the Mac installer sends
      // no `chords` field, so the app publishes the pair in force (on the Mac the app already stores the single
      // key in `chords.dictate`, so the two are the same fact there — a single key included)
  "kde_ok": false, "kde_settings": false, "app_url": "http://127.0.0.1:9000", "translate_target": "en",
  "shortcut_mode": "hold", "hold_available": true,                      // Carbon reports the release: always true
  "chords_owned": "app",                                                // "app" while it runs, else "none"
  "listener": { "state": "off", "devices": 0, "reason": "the Mac app registers its own shortcuts" },
  "permissions": { "microphone": "granted", "accessibility": "denied",  // granted|denied|not_determined|unknown;
                   "input_monitoring": "unknown",                       // (unknown until the app writes the key)
                   "restart_needed": false },                           // null unless the running app wrote it
  "toolchain": true,                                                    // false: show `xcode-select --install`
  "cleanup": { "mode": "off", "style": "light", "timeout_sec": 15 },    // dictate.conf CLEANUP (off|on|translate-only),
      // CLEANUP_STYLE (light|standard|formal), CLEANUP_TIMEOUT_SEC (3–120), read like the app (bad -> defaults);
      // null when there is no readable dictate.conf. Linux: null for now (GS-6).
  "action": { /* as above, with the Mac steps */ } }
```

## Remote worker setup

The console can set a worker up on **another machine** without touching it: the app prints one command and a
one-time code, that machine runs the command (`worker/agent/install.sh`, served by this app), installs and starts
the worker, and **calls back** here. No inbound connection, no SSH, no stored credentials for that machine (owner
decision 50a = C, 2026-10-26; SSH is v2 only).

```
app                                  other machine
 |  POST /api/workers/setup            |
 |  -> code KITE-7M42, 30 min          |
 |  (owner copies the command there)   |
 |                                     |  sh install.sh --code … --app … [--image …]
 |  POST /api/worker/pair  (code)  <---+  consumes the code, prints the phases
 |  -> token (app-issued)              |
 |                                 <---+  writes WORKER_TOKEN into its .env, starts the worker
 |  POST /api/worker/pair (token)  <---+  installing / starting / registering / downloading / testing …
 |  POST /api/worker/pair (token, ready+url) <---+
 |  probes the worker itself, then adds the row
 GET /api/workers/setup/{id}   <- the console polls this every 1 s (50i)
```

The code lives **server-side only** (in this process's memory), is single use, lasts **30 minutes**, and is never
equal to `WORKER_TOKEN`. Neither the code nor the issued token is ever logged, and `GET /api/workers/setup/{id}`
never contains either.

### `POST /api/workers/setup`

Starts a remote worker setup and returns the command to run on the other machine.

```json
{"target": "nvidia" | "mac", "name": "whisper-gpu (optional)"}
```
`201`:
```json
{"id": "01J…", "target": "nvidia", "name": "GPU worker",
 "code": "KITE-7M42",
 "expires_at": "2026-10-28T10:30:00Z", "expires_in_s": 1800,
 "app_url": "http://192.168.1.50:8010",
 "command": "curl -fsSL http://192.168.1.50:8010/api/worker/install.sh | sh -s -- --code KITE-7M42 --app http://192.168.1.50:8010",
 "plain_http": true,
 "note": "Plain HTTP on your LAN: the code pairs that one machine with this app and expires in 30 minutes. Nothing leaves your network."}
```
The code's alphabet drops `I` and `O` (they read as 1/0 in a copied command): `^[A-HJ-NP-Z]{4}-[A-HJ-NP-Z2-9]{4}$`.
`target` decides the worker kind: `nvidia` → `openai_compatible` (`…/v1`), `mac` → `native`.

**A published worker image (#50 S3).** The printed `command` carries no image: it is what works on a machine
that already has `whisper-asr-api:local` (or `whisper-asr:cuda` to build it from). Add the published image on
that machine's side, by hand, until the app itself knows the tag:

```
curl -fsSL http://192.168.1.50:8010/api/worker/install.sh | sh -s -- \
  --code KITE-7M42 --app http://192.168.1.50:8010 --image <PUBLISHED_WORKER_IMAGE>
```

- `--image` (or `WORKER_IMAGE=` in the agent's environment) is validated as an image reference, written into
  `worker/cuda/.env` as `WORKER_IMAGE=<value>`, then `docker compose pull whisper-asr-api` and
  `up -d --no-build` — **nothing is built on that machine**, so one without the base image works.
- `worker/cuda/docker-compose.yaml` resolves `image: ${WORKER_IMAGE:-whisper-asr-api:local}`: without the flag
  this machine's local image is used exactly as before and `up -d` still builds it when missing.
- The **app** side is the same hook: `docker-compose.yml` resolves
  `image: ${APP_IMAGE:-whisper-asr-app:latest}`, so `APP_IMAGE=<published app image> docker compose pull app`
  runs a published console instead of building one.
- **No `.env`, no model weights, no recordings, no transcripts are baked into either image.** Both
  `.dockerignore` files exclude them (a bare `.env` only covers the context root, so the nested
  `worker/cuda/.env` has its own rule) and `python3 scripts/check_build_context.py` fails if a sentinel secret
  or state file would still be sent to the builder — run it before publishing, together with
  `python3 scripts/check_build_context.py --self-test`.

Published: `mohamedelsiddig/whisper-asr-cuda-worker:latest` and `:2026-10-28-slim`, digest `sha256:4e8e315de6c8c49092b669471c177ac0895b9cb488b0de8c70a7cc84c17069e5` (6.12 GB uncompressed, 3.21 GB compressed, linux/amd64; the 10.5 GB `:2026-10-28` full image was deleted from the registry on 2026-10-28). The built-in text model's CUDA kernels are compiled for **sm_89** (Ada) only: `worker/cuda/Dockerfile.api` takes `--build-arg CUDA_ARCHS=` / compose `${CUDA_ARCHS:-89}`, and `worker/agent/install.sh` reads the card's compute capability (`nvidia-smi --query-gpu=compute_cap`) and builds with it, so a non-Ada worker machine compiles its own image (it needs `whisper-asr:cuda`, i.e. `worker/cuda/Dockerfile.base`) instead of a multi-arch one being published; Whisper runs on any NVIDIA card, only the built-in clean-up needs matching kernels. No models, `.env` or data are baked in: `/models` holds only the empty `text/` volume directory and weights download at runtime. The app image is not published.

Refused **before** any command is shown, because the other machine could never call back:
- `409` app published on loopback only (`APP_BIND` is `127.0.0.1`/`localhost` and the request did not come
  through a proxy): the message names `APP_BIND=0.0.0.0` and `make up`.
- `409` the page was opened at a loopback/container host (`Host`/`X-Forwarded-Host`), so the command would carry
  an address only this machine understands: the message asks for the app's LAN address.
- Behind the optional TLS proxy the forwarded host is honoured (`X-Forwarded-Proto` → `https`); `app-tls` now
  forwards `$http_host`, so a non-443 port (`…:8443`) survives in the command.
- `422` unknown `target`.

### `GET /api/workers/setup/{id}` — live progress

Polled by the console for the setup's progress.

```json
{"id": "01J…", "target": "nvidia", "name": "whisper-gpu",
 "phase": "installing", "step": 2,
 "steps": [{"n": 1, "name": "Checking the machine", "state": "done", "detail": null},
           {"n": 2, "name": "Installing the worker", "state": "current", "detail": "pulling the image"},
           {"n": 3, "name": "Starting the worker", "state": "pending", "detail": null}, "…"],
 "detail": "pulling the image", "pct": null,
 "log_tail": ["Free disk: 240 GB", "Port 9000 is free"],
 "elapsed_s": 42, "machine": {"hostname": "whisper-gpu", "os": "Linux", "arch": "x86_64", "gpu": "RTX 3060"},
 "worker": null, "error": null,
 "expires_at": "2026-10-28T10:30:00Z", "expires_in_s": 1739}
```
- `phase`: `waiting` · `installing` · `starting` · `registering` · `downloading` · `testing` · `done` · `failed` ·
  `cancelled` · `expired`. (The agent's first callback is `checking`: the app reports `installing` with **step 1**
  current, because the six steps start at "Checking the machine".)
- `step` is 1..6 and never moves backwards — a stale/late callback is ignored, and a finished setup cannot be
  reopened. `steps[].state` is `pending` / `current` / `done` / `failed`; only the current step carries a
  `detail`.
- The six steps are the agent's own phases, in the order they happen: **Checking the machine · Installing the
  worker · Starting the worker · Reaching it from this app · Downloading the model · Testing the connection**.
- `log_tail` is the last **4** lines the agent sent (decoration for the card, `aria-hidden` there).
- `worker` appears only once a row exists: `{id, name, url, status}`.
- `expired` only applies while **waiting** for the first callback: a setup that is already installing keeps going
  past the 30 minutes (a first run pulls the image and the model).
- `404` unknown id.

### `POST /api/workers/setup/{id}/cancel`

Stops this app's interest: the code is discarded (a later callback with it is `401`), the phase becomes
`cancelled`, and an agent that already holds a token gets `409` on its next report. **Nothing is undone on the
other machine** — that is what `install.sh --uninstall` is for. A finished setup (`done`/`failed`/`cancelled`) is
left untouched: `Cancel` there is a no-op. Answers `200` with the progress payload, `404` for an unknown id.

### `POST /api/worker/pair` — the agent's callback (machine-facing)

The agent reports every phase here. Two credentials, in this order of precedence:

1. **`X-Worker-Token: <issued token>`** (or `Authorization: Bearer <issued token>`) — every call after the first.
2. **the code in the body** — the **first** call only. It is consumed and the app answers with a freshly
   generated token (43 URL-safe characters, never `WORKER_TOKEN` from `.env`).

```json
{"code": "KITE-7M42", "phase": "checking", "detail": "Checking the machine",
 "machine": {"hostname": "whisper-gpu", "os": "Linux", "arch": "x86_64", "gpu": "RTX 3060",
             "docker": "Docker version 26.1.0", "python": "3.11.9"},
 "log": ["Free disk: 240 GB", "Port 9000 is free"], "pct": null, "url": null, "error": null}
```
Agent phases: `checking` · `installing` · `starting` · `registering` · `downloading` · `testing` · `ready` ·
`failed` · `cancelled` — mapped to the six steps above (`failed` keeps the step that was current). `log` is a
string (newline separated) or a list; the app keeps the last 4 lines. `pct` (0..100) is shown by the card's
current step.

Answers (`200`, also `Cache-Control: no-store`):
```json
{"setup_id": "01J…", "phase": "installing", "poll_after_s": 5,
 "token": "…",                       // the first call only — the agent writes it into the worker's env
 "worker_url_hint": "http://192.168.1.60:9000/v1",   // once a row exists
 "verified": true, "worker": {"id": "01J…", "name": "whisper-gpu", "url": "…/v1", "status": "ready"}}
```
| Status | When |
|---|---|
| `401` | wrong code, expired code, cancelled-and-forgotten code, unknown token, or no credential at all |
| `409` | the code was already used, or the setup was cancelled in the app |
| `422` | a `phase` outside the list above — checked **before** the code is consumed, so a typo never burns it |
| `429` | more than **30 code** callbacks from one address per minute — and only those: a **valid token** report is never counted (a real install ticks ~1/s for minutes; the token is 43 random characters and cannot be guessed), while a **wrong** token is, so guessing costs the same as guessing a code |

Every call after `ready`, and every callback once the setup is `done`, `failed` or `cancelled`, is accepted with
`200` and **changes nothing**: those three phases are terminal (a new setup needs a new command; `Cancel` on them
is a no-op too), and a stale report can never move `step` backwards. `ready` does **not** advance the step by
itself: step 6 is reached only once the app has verified the worker, so a failed verification lands on
`max(step, 4)` (step 4 when the worker was never reached, step 6 if `testing` had already run). At most **2048**
source addresses are remembered for the rate limit (entries whose newest hit left the window are dropped first),
so scanning cannot grow it.

**`ready` is verified from this app, not taken on trust.** When the agent reports `phase:"ready"` with `url` (its
own root, e.g. `http://192.168.1.60:9000`), the app probes it **with the issued token** (twice, 1 s apart: the
CUDA worker through `…/v1`, the native one through `/health`), and only then creates the worker row — kind by
`target`, URL normalised (`nvidia` gets `/v1`), **never as the default** (50d; the current default keeps working
until the owner chooses `Make it the default`). The probe must show a worker, not merely *something answering*:
a JSON `200` from `/v1/models`, or a `/health` that named a model/device/backend. If it fails, no row is added,
the phase becomes `failed` (step 4), and the answer carries `verified: false` plus one of four sentences, so the
agent can exit with it:

| What the probe saw | The sentence says |
|---|---|
| it refused the issued token (`401`/`403`) | "refused the token this app issued … check `WORKER_TOKEN` in `worker/cuda/.env`" |
| nothing on that port (connect error/timeout) | "can't reach it at `host:port` … open port N on that machine's firewall" |
| it answered with an error (`5xx`) | "answered with an error … check its own log (`docker compose … logs`)" |
| it answered, but neither `/v1/models` nor a worker `/health` did | "does not look like a worker … check that the address is the worker's own port" |

### `GET /api/worker/install.sh`

The agent script itself (`worker/agent/install.sh`, baked into the image at `/app/agent/install.sh`; the setting
`WORKER_AGENT_SCRIPT` moves it for a dev run). `200` with `text/x-shellscript` and `Cache-Control: no-store`;
`503` when this build has no script. Plain `curl -fsSL … | sh -s --` — no auth, no secret in the URL.

**Both machine-facing routes bypass the optional access password** (`POST /api/worker/pair`,
`GET /api/worker/install.sh`): an installer on another machine cannot answer a browser prompt, and the code is
that call's own single-use credential (constant-time compare, rate limited, 30 minutes). The app's own endpoints
(`/api/workers/setup…`) stay behind the password like everything else.

### The agent script (`worker/agent/install.sh`)

POSIX `sh`, `set -eu`. Flags: `--code`, `--app`, `--repo DIR`, `--port N`, `--image IMAGE`, `--allow-packages`,
`--uninstall`, `--purge`, `--dry-run`, `--help` (`WORKER_IMAGE` in the environment supplies `--image`).

| | Linux (CUDA worker) | macOS (native MLX worker) |
|---|---|---|
| Checked | Docker, compose plugin, daemon running, `nvidia-smi`, driver ≥ **525**, nvidia runtime in `docker info`, free disk ≥ **~6 GB**, port free, a checkout, **and no other worker holding this one's identity** | Python ≥ **3.9**, free disk, port free, a checkout |
| Installed | nothing outside the checkout: writes `worker/cuda/.env` (**0600**: `WORKER_TOKEN`, `WORKER_PORT`, `WORKER_NAME`, `WORKER_PROJECT`, plus `WORKER_IMAGE=<published image>` when `--image` is given, `WHISPER_BIND=0.0.0.0`, `WORKER_HOST_BIND=0.0.0.0`) and `docker compose up -d` — or `compose pull` + `up -d --no-build` with `--image` | `python3 -m venv .worker-env` + `pip install mlx-whisper huggingface_hub`, then the worker in the background (`run/worker.pid`, `run/worker.log`) |
| Verified | `GET /health` with the token, `POST /download` (the model is fetched now, not on the first job) with a live **`pct`/MB tick per poll** (`"download":{"status":…,"bytes":…,"total":…}`), `GET /v1/models` | `GET /health` with the token |

- **It never adopts another worker (C1, review 2026-10-28).** The worker is the `whisper-asr-api` container in
  the `whisper-asr-api` compose project on port 9000. If a container with that name/project already publishes
  **this** port, the run updates it in place; if it publishes a **different** port, the run stops and says so
  (start this one on `--port <that port>`, or stop that worker). On any other `--port` the `.env` it writes names
  the container and project `whisper-asr-api-<port>` / `whisper-asr-<port>`, so compose can never recreate — and
  take the port of — the worker that is already there.
- **It never truncates a `worker/cuda/.env` it did not write (W1):** an existing file without the agent's own
  marker is kept as `.env.bak` first and the run says so. The write itself is atomic (temp file, `chmod 600`,
  `mv`) and the caller's `umask` is restored.

- **Print-only by default (50b).** Without `--allow-packages` the exact `apt-get`/`brew` command is printed and
  the run stops at the missing piece; with it, only the compose plugin / container toolkit / Python may be
  installed. **Docker itself is never installed** (it is a daemon, not a package to slip in).
- Every failure is **one sentence** naming the fix (Docker missing, compose plugin, driver too old, no toolkit,
  port busy, low disk, no checkout, app unreachable, wrong/used code, cancelled) and is also sent as
  `phase:"failed"` so the console shows the same sentence instead of a timeout. Exit code non-zero.
- A **re-run** on an already paired machine (the code was consumed) keeps the token it already has, so the same
  command is idempotent instead of failing.
- `--uninstall` stops the container / process and removes the `.env` this script wrote; **models, job data and
  transcripts stay** unless `--purge`. It never pairs and never needs a code.
- The honest limits are printed by the console too: plain HTTP on the LAN, and **the local image
  `whisper-asr-api:local` is not distributable** (it derives from `whisper-asr:cuda`, which is not published),
  so a fresh machine cannot build it and must be given `--image <published worker image>` — without either it
  gets one sentence naming `--image` instead of a half-done install, and with `--image` nothing is built here.
  Until the app knows the published tag, the owner adds `--image` to the printed command by hand:
  Published: `mohamedelsiddig/whisper-asr-cuda-worker:latest` and `:2026-10-28-slim`, digest `sha256:4e8e315de6c8c49092b669471c177ac0895b9cb488b0de8c70a7cc84c17069e5` (6.12 GB uncompressed, 3.21 GB compressed, linux/amd64; the 10.5 GB `:2026-10-28` full image was deleted from the registry on 2026-10-28). The built-in text model's CUDA kernels are compiled for **sm_89** (Ada) only: `worker/cuda/Dockerfile.api` takes `--build-arg CUDA_ARCHS=` / compose `${CUDA_ARCHS:-89}`, and `worker/agent/install.sh` reads the card's compute capability (`nvidia-smi --query-gpu=compute_cap`) and builds with it, so a non-Ada worker machine compiles its own image (it needs `whisper-asr:cuda`, i.e. `worker/cuda/Dockerfile.base`) instead of a multi-arch one being published; Whisper runs on any NVIDIA card, only the built-in clean-up needs matching kernels. No models, `.env` or data are baked in: `/models` holds only the empty `text/` volume directory and weights download at runtime. The app image is not published.
  The image itself carries no `.env`, model weights, recordings or transcripts (`scripts/check_build_context.py`).
  The ready callback waits **60 s** (the app verifies the worker from its side first, W2), every other callback
  25 s. The issued token is passed to `curl` as a header argument, so it is visible to `ps` on that machine for
  one request — it is that machine's own token, never the app's `WORKER_TOKEN`, and the app never logs it.
- `--help` is printed from the script itself, so it also works when the script arrives on stdin (`curl … | sh`).

### Limitations

Known limits of remote worker setup.

- **No web UI** — S2 builds the wizard/chposer against this contract (`GET …/setup/{id}` polled every 1 s).
- The setup store is **in memory**: restarting the app container cancels a setup that is in flight (the agent then
  exits with "that pairing code isn't valid any more"); no worker row is ever left half-registered. It keeps at
  most **20** setups — finished ones are evicted first, then the oldest one still waiting (that command's code
  dies with it), so the memory cannot grow with abandoned wizard windows.
- `deploy/nginx-tls.conf` now forwards `$http_host` (the port), which needs a `make tls` reload to take effect.

## Cloud transcription: jobs, settings and routing

Design history: [plans/CLOUD-PLAN.md](plans/CLOUD-PLAN.md).

Additive. The worker side (kind `cloud`, `provider`, catalogue, test) is P6-2; this is the job path.

### Settings (`GET/PUT /api/settings`)

The default worker for new uploads, recordings and link imports.

```ts
job_default_worker: string | null;   // default null = the local default worker
```
The worker new **uploads, recordings and link imports** use when none is picked. Never read by Live, dictation, Home
Assistant (Wyoming), MCP or `/v1`. `PUT` with an unknown or disabled worker id -> 422; `null` clears it. A stale value
(the worker was deleted or disabled later) is ignored at ingest (the job runs locally). A Parakeet or translate job
ignores a cloud default and runs locally (it is not refused: the owner did not pick the cloud for it). A cloud default
whose key was cleared -> 409 `cloud_no_key` on every new job until fixed.

### Job fields (new nullable columns, idempotent migration; null / false for a local job)

Job fields that record cloud usage.

```ts
cloud_provider: "groq" | "openai" | null;
cloud_model: string | null;        // the row's model, e.g. "whisper-large-v3-turbo"
cloud_sent_sec: number | null;     // audio seconds sent (a resumed job adds only what it sent)
cloud_requests: number | null;
cost_usd_est: number | null;       // estimate, USD; null = no known price for the model
timestamps_approx: boolean;        // true = the model gave no segment timestamps (pieces of about 30 s)
```
`model` / `transcribed_by` name the cloud model and provider. A re-run from the first chunk starts the counters again.

### Job path

How a job runs on a cloud worker.

- **Language:** a chosen `ar`/`en` is sent as is; Auto is sent without `language` and the provider detects per
  request. `language` on the job = the duration-weighted majority of the detected languages. No app-side detection.
- **Audio:** the whole lane chunk is sent (call recordings send no voiced islands); a silent lane is still skipped.
- **Failures:** bad key (401/403) -> job `failed` "<Provider> rejected the API key: update it in System > Workers";
  no credit / quota -> `failed`; provider down for more than 10 minutes -> `failed`. None is requeued or loops. A
  rate limit longer than 60 s requeues the job (finished chunks kept) until the provider's resume time. Errors carry
  no transcript, prompt or key. The job card offers **Run on This Mac**: `POST /api/jobs/{id}/retry {worker_id}`.
- Logs carry the job id, provider, model, sizes, timings and status codes; never text or keys.

### `POST /api/jobs/{id}/retry`
Body `{language?, worker_id?}`. `worker_id` runs the new job on that worker (checked like a new job; a cloud worker
needs its key). Without it the original's worker is kept. A cloud job's retry asks for the job's requested model
(`model_requested`), not the provider's model name.

### Refusals (422 `{error, detail, code: "cloud_not_allowed"}` unless noted)

Requests a cloud worker refuses.

- A cloud `worker_id` with `model: parakeet-v2`, with `task: translate`, or from a source other than
  upload / record / link (`api`, `mcp`, `wyoming`, dictation, live): `cloud_not_allowed`.
- A cloud worker without a key: 409 `cloud_no_key` (also on retry).
- `POST /api/live/sessions` with a cloud `worker_id`: 422 `{reason: "cloud_not_allowed"}`.
- Wyoming listener `worker_id` of a cloud worker (`POST/PATCH /api/wyoming/listeners`): 422 `code: "cloud_not_allowed"`,
  `field: "worker_id"`.
- MCP `transcribe(worker_id=<cloud>)`: the tool error `... is a cloud worker: mcp jobs always run on a local worker`.
- `/v1`, `/openai/v1` and dictation take no worker id and always use the local default.
- **Compare** of a cloud job runs on the local default worker (a local-vs-cloud A/B); the audio is not sent again.
- The dictation translation backup (`whisper_translate`) never runs on a cloud worker.

### Failure codes, resume time, last OK, model rule

Error codes and fields for cloud jobs that fail or wait.

```ts
// Job (additive; new nullable columns `error_code`, `cloud_wait_until`)
error_code: "cloud_auth" | "cloud_no_key" | "cloud_quota" | "cloud_unavailable" | "cloud_refused" | null;
            // set when a job on a cloud worker fails (auth = the key was rejected; no_key = the key was cleared;
            // quota = no credit; unavailable = the provider was down for 10+ minutes; refused = any other provider
            // answer that failed the request). Null on every other job, and cleared when the job runs again.
cloud_wait_until: number | null;     // epoch seconds; only while status is "queued" behind a provider rate limit
                                     // (the one that hit it, and any other queued job for that worker); cleared
                                     // when the job runs
// Worker `cloud` block (GET /api/workers, additive)
last_ok_at: number | null;           // epoch seconds of the last passing Test OR finished job request; null = the
                                     // key was never seen to work ("untested")
```
- **Model rule:** a job for a cloud worker (picked, or `job_default_worker`) with **no `model` in the request** does not
  take the console's `final_model` (which may be `parakeet-v2`): the job records the default key (`model_requested:
  "turbo"`) and the worker runs its own model. Only an explicit `model: "parakeet-v2"` with a cloud worker is a 422
  `cloud_not_allowed`; with only the default set, an explicit Parakeet request runs on the local default.
- **Rejected key:** a cloud worker (picked or default) whose key the provider rejected (`auth_failed`, set by a job or a
  Test) refuses new jobs and retries with **409 `cloud_auth`**; a passing Test or a new key clears it. A cleared key is
  409 `cloud_no_key` as before. A job already queued when that happens fails with the same `error_code`.
- **Run on This Mac while queued:** `POST /api/jobs/{id}/retry {worker_id}` with a **local** `worker_id` is also accepted
  for a job that is `queued` on a cloud worker (e.g. waiting on a rate limit): the new local job is created and the
  waiting cloud job is cancelled in one call (its kept answers and PCM are dropped); `201` returns the new job. A cloud
  `worker_id` there is `422 cloud_not_allowed`; without a `worker_id`, or for a running job, it stays `409`.
  The new local job uses the default Whisper model of the retried job (`model_requested` as the original), never the
  console's `final_model` (which may be Parakeet) unless that was the original's request. A link job without its
  audio is fetched again and the waiting cloud job is cancelled the same way.

## Dictation history

Design history: [plans/P8.1-PLAN.md](plans/P8.1-PLAN.md) "Item 1".

Every dictation take is kept, even when a later step fails (translation, clean-up, paste), so it can be found, copied
again, re-transcribed or re-cleaned. A take is **a job plus a side row**: the job (`source: "dictation"`) holds the
audio and the spoken transcript exactly like any job; the new `dictations` row holds the take's id, client, mode,
target, frontmost app, the translated and cleaned texts and each step's outcome. Owner answers (9 Nov, "all
recommended"): history on by default with a switch; the existing retention windows; no count cap; hidden from MCP
`list_jobs`; Mac "Recent dictations ›" menu; the Mac keeps a failed take on disk; old `api` rows untouched; web
placement decided after the mockups (S3).

**The one rule.** Without `X-Dictation-Id`, every `/v1` and `/openai/v1` route behaves **byte-identically** to today
(same job, `source: "api"`, same answers, same row deletion on a failed English translation, nothing stored by
`/text/*`). OpenWhispr, Hermes and scripts are unaffected.

### Headers on the existing client routes

Sent by the dictation clients on `POST /v1|/openai/v1/audio/transcriptions`, `…/audio/translations`,
`…/text/translate` and `…/text/cleanup`. All are optional. **A bad value never fails the take**: it is ignored (a
log line with the header name, never the value) and the take continues as described per header.

| Header | Value | Sent on | Bad value |
|---|---|---|---|
| `X-Dictation-Id` | `[A-Za-z0-9_-]{8,64}`, made by the client, one per take, **reused by the client's Retry** (a UUID v4 is recommended) | all four | on an audio route: the server makes its own id (ULID) and returns it; on `/text/*`: treated as absent |
| `X-Dictation-Client` | `<name>/<version>`: `mac/0.1.0`, `linux/0.1.0` (name `[a-z]{1,16}`, version ≤ 32 of `[A-Za-z0-9._+-]`) | audio routes | `client: "other"`, `client_version: null` |
| `X-Dictation-Mode` | `dictate` · `translate` | audio routes | from the route: `/audio/translations` = `translate`, else `dictate` |
| `X-Dictation-Target` | the target code (the `/v1/text/translate` allowlist), only with mode `translate` | audio routes | `null` (`en` on `/audio/translations`) |
| `X-Dictation-App-Id` | percent-encoded (UTF-8) bundle id of the frontmost app at take start, ≤ 200 decoded characters (Mac only) | audio routes | `null` |
| `X-Dictation-App-Name` | percent-encoded (UTF-8) localized app name, ≤ 120 decoded characters (Mac only) | audio routes | `null` |

Control characters are stripped from the decoded app values; they are labels only, never a window title or URL.
`X-Dictation-Client`, `-Mode`, `-Target` and `-App-*` without `X-Dictation-Id` are ignored. Only the first upload of an
id sets client, mode, target and app; later uploads (Retry) do not change them.

**Answers with an id** (only when an entry was created or updated, i.e. "Keep dictation history" is on):
- every answer of an audio route, success **or error**, carries the response header `X-Dictation-Id: <id>` (the
  client's id, or the server's when the client's was invalid). The client uses **this** value for the report and keeps
  it with its failed audio. Absent header = no entry (history off, or no id sent): the client skips the report.
- `json` / `verbose_json` bodies gain `"dictation_id": "<id>"` (additive); `text` / `srt` / `vtt` bodies are unchanged.
- `/text/translate` and `/text/cleanup` answers are unchanged (no new field, no header); their result is stored in the
  entry when the id is known (below). An unknown id is answered normally and nothing is stored.

### The `dictation` job source

Dictation takes are stored as jobs with their own source.

```ts
// Job (additive value)
source: "upload" | "record" | "api" | "mcp" | "link" | "homeassistant" | "dictation";
```
- An audio call with `X-Dictation-Id` creates its job with `source: "dictation"` and `filename: "Dictation · <Mac |
  Linux | Other> · HH:MM:SS"` (container local time, the Home Assistant precedent), **also when the history switch is
  off** (so MCP hides it and History can filter it); everything else about the job (queue, local default worker,
  model routing, `task`, `source_text`, audio retention, hold) is today's `/v1` path. Never a cloud worker (the
  P6-3 refusals already list dictation).
- Old dictation jobs stay `source: "api"` (owner answer 7: no backfill, no guessing by file name).
- `GET /api/jobs` is unchanged: dictation jobs appear in it with their new source. A History source filter or a
  "hide dictations" default is added with the web placement (S3/S4), as an additive query parameter.
- **MCP:** `list_jobs` never returns `source: "dictation"` jobs (owner answer 4), with or without `query`, and they
  do not count toward `limit`. `get_transcript(job_id)` still answers for a known id (ids are not discoverable through
  MCP). `transcribe` is unchanged (its jobs stay `mcp`).

### Data model (`dictations` table, `app/src/whisper_app/dictations.py`; idempotent `CREATE IF NOT EXISTS`)

Columns: `id` (PK, the take's id) · `job_id` (→ `jobs.id`, `ON DELETE CASCADE`) · `client` · `client_version` ·
`mode` · `target` · `app_id` · `app_name` · `api_key_id` (the `wak_` key row that created it, null for password /
open / loopback; **never exposed**) · `translated_text` · `cleaned_text` · `truncated` (0/1) · `delivered` ·
`steps` (JSON) · `attempts` · `created_at` · `updated_at`. Index on `(created_at DESC, id DESC)`. The spoken text is
never duplicated: it is read from the job.

### The `Dictation` shape (one shape for `/api/dictations` and `/v1/dictations`)

One dictation entry, as returned by the console and client routes.

```ts
interface Dictation {
  id: string;                         // the take's id (client-made, or a server ULID)
  job_id: string;                     // the job holding the audio and the spoken transcript
  created_at: string; updated_at: string;   // ISO 8601 UTC, ms
  client: "mac" | "linux" | "other"; client_version: string | null;
  mode: "dictate" | "translate";
  target: string | null;              // translate target code; null for dictate
  app: { id: string | null; name: string | null } | null;   // null when neither is known (Linux, old takes)
  status: "running" | "ok" | "partial" | "failed";          // derived on read, never stored (rules below)
  language: string | null;            // the job's detected/used language
  audio_sec: number | null;
  audio_available: boolean;           // false = deleted by audio retention: re-transcribe is impossible
  model: string | null;               // the model that produced the job's text (the job's `model`)
  worker_label: string | null;
  text: {
    spoken: string | null;            // what was said: the job's kept segments joined; for an English-target
                                      // translate take, `JobDetail.source_text`; null = no transcript
    translated: string | null;        // English-target: the job's segments; other targets: the /v1/text/translate answer
    cleaned: string | null;           // the /v1/text/cleanup answer when cleaned: true (or a console re-clean)
    copy: string | null;              // cleaned ?? translated ?? spoken: what a Copy button copies
    delivered: "cleaned" | "translated" | "spoken" | "none";   // what reached the cursor/clipboard (client report)
    truncated: boolean;               // a stored text was cut at 20 000 characters
  };
  steps: {
    transcribe:    { status: "running" | "ok" | "failed"; at: string; sec?: number; model?: string;
                     language?: string; worker?: string; code?: string; error?: string };
    translate?:    { status: "ok" | "failed" | "skipped"; at: string; sec?: number; model?: string;
                     path?: "already_english" | "text_model" | "whisper_large_v3"; style?: string;
                     code?: string; error?: string };      // absent for mode dictate
    cleanup?:      { status: "ok" | "refused" | "failed" | "client-timeout" | "as-spoken"; at: string;
                     style?: string; model?: string; sec?: number; reason?: string;  // reason = the guard, e.g. "guard:length"
                     code?: string; error?: string };      // absent = clean-up was not asked
    paste?:        { status: "pasted" | "copied" | "denied" | "failed"; at: string;
                     via?: "cmd-v" | "typed" | "ctrl-v" | "portal" | "clipboard"; error?: string;
                     total_sec?: number };
                                                           // absent = the client has not reported
    retranscribe?: { status: "running" | "ok" | "failed"; at: string; model: string; job_id?: string;  // job_id while running
                     code?: string; error?: string };      // the last console re-transcribe
  };
  attempts: number;                   // uploads with this id (1 + client Retries)
}
```
- `error` strings are ≤ 300 characters, credentials scrubbed; texts never appear in `steps`.
- **Derived `status`:** `running` while the job is `queued`/`running` or `steps.retranscribe.status` is `running` ·
  `failed` when `text.spoken` and `text.translated` are both null · `partial` when a text exists and any of
  `translate: failed`, `cleanup: failed | client-timeout`, `paste: denied | failed` · else `ok`. A guard `refused`
  clean-up and a `copied` paste are by design, so they are `ok`; `as-spoken` (the user chose it) is `ok`. A failed
  console re-transcribe does not change the status (the old text is still there).

### Capture: what each call stores (history on, id present)

What each client call stores in dictation history.

| Call / event | Stored |
|---|---|
| Audio route, transcription OK | entry created (or updated, Retry) · `steps.transcribe` ok |
| Audio route, worker offline at submit | the body **is read**, the job is created `failed` with its audio (error "worker offline") · `steps.transcribe` `failed`, `code: "worker_offline"` · the client still gets today's `503 worker_offline` (plus the `X-Dictation-Id` header) |
| Transcription job fails / is cancelled / times out | the failed job and its audio are kept (today) · `steps.transcribe` `failed` with `code` |
| `/audio/translations`, the English step fails (any error, a client disconnect included) | the take's job is **kept as its transcript** (`task: "transcribe"`, segments = what was said) instead of being deleted · `steps.translate` `failed` with `code` · the hidden Large-v3 child is still removed · the client gets today's error |
| `/audio/translations` OK | `steps.translate` ok with `path` (`already_english` · `text_model` · `whisper_large_v3`) |
| `/text/translate` with a known id | `translated_text` · `steps.translate` ok (`skipped` when `skipped: true`), `model`, `sec`, `style` when the one-call translate + clean-up was asked (the text is then stored as `translated`; `cleaned` stays null) · on an error: `failed` + `code` (the HTTP answer is unchanged) |
| `/text/cleanup` with a known id | `cleaned: true` → `cleaned_text` + `cleanup` ok · `cleaned: false` → `cleanup` `refused` + `reason` · `409 no_text_model` / `502 model_failed` / `504 timeout` / `422 dictionary_echo` → `cleanup` `failed` + `code` |
| A second upload with the same id (client Retry) | `attempts + 1`. A new job runs; **only when it succeeds** the entry points to it and the old job (and its audio) is deleted. When it fails, the new job is deleted and the entry keeps the old one with the new `steps.transcribe` error. Two overlapping uploads: the last to succeed wins. An id whose entry was deleted starts a new entry. |
| Not stored | `413` (too large), `401`/`429` (auth), `415`/`422` (bad request), the mid-clear `503` (the take was never queued), the app unreachable: the client keeps the audio and retries with the same id |

Texts longer than 20 000 characters are cut there with `truncated: true`. Texts are never logged (lengths only).
The GS-3 rule "nothing is logged or stored" for `/v1/text/cleanup` now reads: nothing is **logged**; the text is
**stored only** when the call carries a known `X-Dictation-Id` and history is on.

### Client routes (`/v1` and `/openai/v1`)

The dictation apps authenticate with a `v1` key or the access password, and **no key ever opens `/api`** (see "API
keys per client"), so the three calls a client needs live on `/v1`, behind the same gate as `/v1/audio/*`. A
request authenticated with a `wak_` key sees **only the entries that key created** (`api_key_id`); the password,
loopback and the open (no password, no switch) mode see all. Errors use the OpenAI shape
`{"error": {"message", "type", "param", "code"}}`.

| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/v1/dictations` | `limit` 1–20 (default 5), `client?` | `200 {items: Dictation[], keep_history: boolean}` newest first, no paging |
| GET | `/v1/dictations/{id}` | | `200 Dictation` · `404 dictation_not_found` |
| POST | `/v1/dictations/{id}/report` | below | `200 Dictation` · `404 dictation_not_found` · `422 bad_request` · `403` cross-site (`check_origin`) |

```jsonc
// POST /v1/dictations/{id}/report — every field optional, unknown fields refused (422 bad_request)
{ "paste":   { "status": "pasted", "via": "cmd-v", "error": null },   // status: pasted | copied | denied | failed
  "delivered": "cleaned",                                             // cleaned | translated | spoken | none
  "cleanup": { "status": "client-timeout", "sec": 17.0 },             // only client-timeout | as-spoken
  "total_sec": 9.4 }                                                  // take end → done, client clock (stored in steps.paste)
```
- A report **merges**: a later report replaces the fields it carries (Retry re-paste reports again). `cleanup` from
  the client never overwrites a server-recorded `ok` with `client-timeout` (the server's answer won the race; the
  report's `delivered` still says what was pasted). `error` ≤ 300 characters.
- Calling it with history off, or for an id the server never stored, is `404`: clients fire and forget.

### Console routes (`/api/dictations`, behind the access password; writes refuse cross-site, `check_origin` 403)

Errors: `{error, detail, code}`, never repeating a text. Responses carry `Cache-Control: no-store`.

| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/api/dictations` | `q` (≤ 200; case-insensitive, matches the spoken, translated and cleaned texts and the app name) · `status` (running·ok·partial·failed) · `client` (mac·linux·other) · `mode` (dictate·translate) · `since` (ISO date or datetime, inclusive) · `limit` 1–100 (default 50) · `cursor` (opaque, from `next_cursor`) | `200 {items: Dictation[], next_cursor: string \| null, keep_history: boolean}` newest first |
| GET | `/api/dictations/{id}` | | `200 Dictation` · `404 not_found` |
| POST | `/api/dictations/{id}/retranscribe` | `{model?, language?, worker_id?, cleanup?: boolean, style?: "light"\|"standard"\|"formal"}` | `202 Dictation` (`steps.retranscribe.status: "running"`) · errors below |
| POST | `/api/dictations/{id}/cleanup` | `{style?: "light"\|"standard"\|"formal", timeout_sec?: 3–120}` | `200 Dictation` · errors below |
| DELETE | `/api/dictations/{id}` | | `204` (entry, its job and audio) · `404 not_found` · `409 running` |
| POST | `/api/dictations/clear` | `{"confirm": true}` | `200 {deleted: n}` · `400 confirm_required` · `409 running` · `503 history_clearing` |

**Re-transcribe** (`/retranscribe`, S2). A new job from the stored audio on a **local** worker, with the same model
checks as Compare (`variants.compare`). `model` is a model key (`turbo` · `large-v3` · `parakeet-v2` · an installed
dialect key; default: the entry's job's `model_requested`); `language` `ar | en | auto` (default: the original's
request); `worker_id` a local worker (default: the local default; `job_default_worker` is never read). A **dictate**
entry re-runs the transcription; a **translate** entry re-runs it with the same target (English: the
`/audio/translations` order — Whisper, text model, Large-v3 backup; another target: transcription then the
`/v1/text/translate` prompt). On success the entry points to the new job, the old job and its audio are deleted,
`steps.transcribe` (and `translate`) are replaced, the stale `cleaned` text is dropped, and with `cleanup: true` the
clean-up runs again (`style`, default the entry's last style, else `light`). On failure the entry keeps the old job
and text; `steps.retranscribe` is `failed` with `code`. **Nothing is pasted anywhere.** With the worker offline the
new job queues like any retry. The same `model` field is added to `POST /api/jobs/{id}/retry` (additive, optional,
same checks).

**Re-run clean-up** (`/cleanup`, S2). Runs the GS-3 internals (`dictation_cleanup.py`: locked prompt, guards,
vocabulary line, `gpu_share.for_text(task="dictation-cleanup")`, cloud refused) on `text.translated ?? text.spoken`,
synchronously. `200` with `cleanup` ok (new `cleaned`) or `refused` + `reason` (`cleaned` cleared). Default `style`:
the entry's last style, else `light`; default `timeout_sec` 30.

**Clear dictation history** (`/clear`) deletes every entry **and its job and audio** (dictation jobs only; other jobs
untouched). Confirm is a strict boolean as in "Clear all history": only the JSON literal `true`; `{}`, a missing body
or `false` is `400 confirm_required`; `"yes"`, `1` or an unknown field is `422 bad_request`. Synchronous.

**Error codes** (`/api/dictations`):

| HTTP | `code` | When |
|---|---|---|
| 404 | `not_found` | unknown id |
| 422 | `bad_request` | an unknown field, a wrong type, a bad `status` / `client` / `mode` / `since` / `cursor` / `limit` / `style` / `timeout_sec` |
| 422 | `bad_model` · `bad_language` | `model` not a known key · `language` not `ar`/`en`/`auto` |
| 422 | `cloud_not_allowed` | `worker_id` is a cloud worker (dictations always run locally) |
| 422 | `unknown_worker` | `worker_id` unknown or disabled |
| 409 | `running` | the entry's job or a re-transcribe is queued/running (re-transcribe, re-clean, delete); clear: any dictation job queued/running |
| 409 | `audio_gone` | re-transcribe: the audio was deleted by retention |
| 409 | `english_only` · `language_unsupported` · `task_unsupported` · `model_not_installed` | re-transcribe: the Compare model checks (Parakeet on non-English, a dialect model on another language, a translate entry with a model that can't translate, the model not downloaded on the worker) |
| 409 | `no_text` | re-clean: the entry has no text |
| 409 | `no_text_model` | re-clean / re-transcribe with `cleanup: true`: no local text model (cloud included, as GS-3) |
| 422 | `dictionary_echo` | re-clean: the text is the vocabulary recited back |
| 502 | `model_failed` | re-clean: the text model failed |
| 504 | `timeout` | re-clean: past `timeout_sec` |
| 400 | `confirm_required` | clear without `confirm: true` |
| 403 | `cross_origin` | a cross-site browser write |
| 503 | `history_clearing` | any write while "Clear all history" runs |

### Setting: "Keep dictation history"

The setting that turns dictation history on or off.

```ts
// Settings (GET/PUT /api/settings), additive
dictation_history: boolean;   // default true (owner answer 1). The switch lives in the Dictation tile (UI at S3/S4)
```
- **On:** the capture above.
- **Off:** an id-tagged take creates its job with `source: "dictation"` (so MCP still hides it) but **no entry**, no
  `X-Dictation-Id` / `dictation_id` in the answers, no keep-on-failure (a failed English translation deletes the row
  as today, a worker-offline take is not stored), `/text/*` store nothing, the report is `404`. Existing entries stay
  until deleted, cleared or removed by retention; the list routes still return them with `keep_history: false` (the
  console shows "Dictation history is off"; the Mac menu shows the same line).
- `PUT` with a non-boolean → `422`. A change bumps the `settings` topic (key `dictation_history`).

### Retention, deletes and Clear all history

How retention, deletes and Clear all history treat dictation entries.

- No own windows and **no count cap** (owner answers 2 and 3). The entry lives as long as its job: **transcript
  retention** (`transcript_retention_days`) deletes the job and, by cascade, the entry. **Audio retention**
  (`audio_retention_days`, default 7; `0` = removed after transcription) deletes only the audio: the entry stays,
  `audio_available: false`, re-transcribe is `409 audio_gone` (the console says "audio deleted by retention"). A take
  held by `runner.hold_audio` is skipped by the sweep as today. Failed takes follow today's rule for failed jobs.
- `DELETE /api/jobs/{id}` of a dictation job deletes its entry; `POST /api/history/clear` deletes every entry with
  the jobs (its summary counts them as jobs, unchanged); `PUT /api/settings?dry_run=1` counts are unchanged.
- **Privacy:** local SQLite only, never sent to a cloud provider; re-transcribe and re-clean use local workers and
  local text models only (D3). The `dictations` table is not in any export.

### Live updates
New topic `dictations` (refetch `GET /api/dictations`): bumped by every entry write (create, step, report, re-run,
delete, clear, retention cascade). The job keeps its own `job` / `segments` / `job_deleted` events.

### Implementation notes

Details settled during implementation.

- An **empty** `X-Dictation-Id` header counts as absent. On `/audio/translations` the route wins: mode `translate`,
  target `en`, whatever `X-Dictation-Mode` / `-Target` say (the English order is what ran).
- An id that already belongs to **another `wak_` key's** entry is not reused: the server makes its own id (returned in
  `X-Dictation-Id`), so no key can append to or overwrite another's entry. `/text/*` with such an id store nothing.
- A client Retry that succeeds **resets** the entry's `translated` / `cleaned` texts, `delivered` and every step
  except the new `transcribe` / `translate` (the earlier take's outcome no longer applies); client, mode, target and
  app stay. A console re-transcribe keeps `steps.paste` (what happened to the first take stays true) and drops
  `cleanup` unless `cleanup: true` re-ran it; `delivered` is untouched.
- `text.spoken` is the job's kept segments, trimmed, joined by one space; a take with no speech reads `null` (so it is
  `failed`). `steps.transcribe` left `running` by a request that went away is resolved on read from the job.
- A re-clean error (`409` / `422` / `502` / `504`) is returned and leaves the entry unchanged (nothing is recorded);
  `/text/cleanup` errors with a known id are recorded as `failed`.
- A `running` re-transcribe that a restart interrupts is marked `failed` (`code: "interrupted"`) at boot and its new
  job is removed.
- `q` matching is SQLite `LIKE` (case-insensitive for ASCII; Arabic has no case). `status` is derived, so the list
  reads rows in batches of 200 and filters until a page is full.
- Migration: `CREATE TABLE IF NOT EXISTS dictations` + its index at boot, no column added to `jobs`. Rollback = `DROP
  TABLE dictations` (nothing else reads it; an older build ignores it).

- `GET /api/jobs` gained `source=<name>` (only that source) and `exclude_source=<name>` (hide it), both applied in SQL
  before paging and with `q`; names: upload, record, api, mcp, link, homeassistant, dictation (else 422). No param =
  unchanged. `GET /api/dictations` gained `total` (every entry, ignoring the filters; the console sees all). No
  `matched` (the derived `status` filter makes it a scan).

### Client notes (macOS)
1. **Take id:** a UUID v4 made at `listening`, kept with `keptAudio` / `keptText` / `keptRaw` and reused by Retry and
   Retry clean-up. After an upload, use the `X-Dictation-Id` **response header** (it may differ if the server
   replaced an invalid id) for every later call of the take.
2. **Headers** (`AppClient.swift`): on `/v1/audio/transcriptions` and `/v1/audio/translations` send
   `X-Dictation-Id`, `X-Dictation-Client: mac/<version>`, `X-Dictation-Mode`, `X-Dictation-Target` (translate only),
   `X-Dictation-App-Id` and `X-Dictation-App-Name` (percent-encoded, from `NSWorkspace.shared.frontmostApplication`
   at take start; no new permission). On `/v1/text/translate` and `/v1/text/cleanup` send `X-Dictation-Id` only.
3. **Report** once per terminal phase, fire-and-forget, 2 s timeout, never changes the phase or blocks the paste,
   only when the upload's answer carried `X-Dictation-Id`: `POST /v1/dictations/{id}/report` with
   `pasted` → `{paste: {status: "pasted", via: "cmd-v"}}` · `copied` → `{status: "copied", via: "clipboard"}` ·
   `pastedRaw` / `copiedRaw` → the same paste plus `delivered: "spoken"` (or `translated`) and, when the fallback was
   `tooSlow` **without** a server answer, `cleanup: {status: "client-timeout"}` · `cleanedCopied` →
   `{paste: {status: "copied", via: "clipboard"}, delivered: "cleaned"}` · `failed(.pasteFailed)` →
   `{paste: {status: "failed", error}}` · a pasted cleaned / translated text → `delivered: "cleaned"` / `"translated"`.
   Include `total_sec`. A failure before the transcript exists sends no report (the server already knows).
4. **Failed take on disk** (owner answer 6): `~/Library/Application Support/Whisper ASR/dictate/failed.wav` +
   `failed.json` `{id}` (0600, one take, replaced by the next failure, deleted after a successful Retry), so Retry after
   a quit re-sends with the **same** id.
5. **Recent dictations ›** (owner answer 5; look decided at S3): `GET /v1/dictations?limit=5` when the menu opens;
   one line per item (`text.copy`, trimmed); a click copies `text.copy` to the clipboard, **never pastes**;
   `keep_history: false` → one disabled line "Dictation history is off"; an error → "Couldn't load dictations".
   Plus "Open dictation history…" (opens the console page chosen at S3).
6. **Tests** with `DictateTestSupport/FakeApp.swift`: headers present on each call, the same id on Retry (also after a
   restart via `failed.json`), the server-replaced id is used, one report body per outcome, a failing report never
   changes the phase, no headers' effect when the server omits `X-Dictation-Id`. Add the vectors to
   `dictate/testdata/` for Linux.

### Client notes (Linux)
1. **Take id:** `uuid.uuid4()` at listening, kept across Retry and stored next to `failed.wav`
   (`~/.local/state/whisper-asr/failed.json` `{id}`, 0600) so a Retry after a restart reuses it. Use the
   `X-Dictation-Id` response header after the upload, as on the Mac.
2. **Headers:** on `/v1/audio/*` send `X-Dictation-Id`, `X-Dictation-Client: linux/<version>`, `X-Dictation-Mode`,
   `X-Dictation-Target` (translate only); **no** app headers (Wayland gives no frontmost app). On `/v1/text/translate`
   and `/v1/text/cleanup` send `X-Dictation-Id` only.
3. **Report** after typing, fire-and-forget, 2 s timeout, only when the upload answer carried `X-Dictation-Id`:
   `POST /v1/dictations/{id}/report` with `paste` from `complete_delivery`'s `via`: `typed` → `{pasted, via:
   "typed"}` · `pasted` → `{pasted, via: "ctrl-v"}` · `portal-pasted` → `{pasted, via: "portal"}` ·
   `portal-denied` → `{denied, via: "portal"}` · `copied` → `{copied, via: "clipboard"}` · an error →
   `{failed, error}`; plus `delivered`, `total_sec`, and `cleanup: {status: "client-timeout"}` when the client gave
   up (`CLEANUP_TIMEOUT_SEC + 2 s`) without an answer, or `{status: "as-spoken"}` when the user chose As spoken.
4. Any GTK UI only as the owner approves it for the Mac (parity rule); shared vectors in `dictate/testdata/`.
5. Nothing else changes on Linux: no new settings, no new dependency.


## Tone per app

Design history: [plans/P8.1-PLAN.md](plans/P8.1-PLAN.md) "Item 2".

The clean-up adapts to the app the dictation goes into. A client opts in by sending `style: "auto"`; the server
resolves the tone from the owner's rules, the built-in app categories and a default. An explicit style is never
remapped: without `"auto"` every route behaves exactly as today.

### Styles
`style` on `/v1|/openai/v1/text/cleanup`, `/text/translate` and `POST /api/dictations/{id}/cleanup` /
`/retranscribe` accepts `light` · `standard` · `formal` · `casual` · `plain` · `auto`. `plain` uses no text model
(fillers and repeated words removed, nothing else changed; works with no text model configured). Every model style
keeps code-like text exactly (new guard `guard:code`). `auto` on `/api/dictations/{id}/*` uses the entry's app.

### Headers (additive to Dictation history)

Request headers the dictation clients send for tone per app.

| Header | Value | Sent on |
|---|---|---|
| `X-Dictation-App-Id` / `X-Dictation-App-Name` | as item 1 | now **also** on `/text/cleanup` and `/text/translate` when `style` is `auto` |
| `X-Dictation-App-Category` | declared app category, see "Category auto-detect" | audio routes and the text calls |
| `X-Dictation-Site` | a key from `dictate/testdata/tones.json` `sites` (`[a-z0-9-]{1,32}`), matched on the client from the browser window title; the title itself is never sent | audio routes and the text calls (Mac only; only when the frontmost app is a known browser and a site matched) |

A bad value is ignored (log line with the header name only). The entry stores the site in `app.site` (additive,
`null` when absent).

### Resolution (`style: "auto"`)
App = the request's `X-Dictation-App-Id` (+ `X-Dictation-Site`), else the known entry's stored app, else none.
First match: a user rule for `site:<key>` · a user rule for the app id · the site's built-in category · the app's
built-in category · the default tone. A `default` value follows the default tone.

### Answers (additive)
`/text/cleanup` and `/text/translate`: `style` is the **resolved** style; new `tone: {source: "explicit" | "rule" |
"category" | "site" | "default", match: string | null}`. A resolved `off`: `200 {text: <input>, cleaned: false,
reason: "tone:off", style: "off", tone}` with no model call (clients paste the input silently, as any guard);
`/text/translate` with `off` or `plain` translates with no style line (`style: null`). A resolved `plain` answers
`cleaned: true` (or `cleaned: false, reason: "tone:plain-unchanged"` when nothing was removed), `model: null`,
`engine: "rules"`, `gpu: null`. Errors are unchanged; `auto` never adds an error (an unknown app = the default tone).

### Settings — `GET/PUT /api/dictation/tones` (console; access password; writes `check_origin`)

Console routes for the tone per app settings.

```ts
type Tone = "light" | "standard" | "formal" | "casual" | "plain" | "off";
interface ToneSettings {
  default: Exclude<Tone, "off">;                       // unmatched apps and unknown app; default "light"
  categories: { email: Tone | "default"; chat: Tone | "default";
                code: Tone | "default"; browser: Tone | "default" };   // defaults formal, casual, plain, default
  rules: { match: string;                              // an app id, or "site:<key>"; unique (case-insensitive); ≤ 200 chars
           name: string | null;                        // label shown in the UI (≤ 120)
           tone: Tone | "default" }[];                 // ≤ 200 rules, kept in the order given
}
// GET → { settings: ToneSettings,
//         builtin: { apps: {id, name, category, platform: "mac" | "linux", prefix: boolean}[],
//                    sites: {key, name, category}[] },
//         seen: {app_id, name, site, count, last_at}[] }   // distinct apps of the last 90 days' dictation entries, ≤ 50
// PUT body = ToneSettings (full replace; unknown fields 422) → 200 same shape as GET
```
| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/dictation/tones` | — | `200` as above |
| PUT | `/api/dictation/tones` | `ToneSettings` | `200` · `422 bad_request` (bad tone, duplicate `match`, too many rules, `off` as default) · `403 cross_origin` |
| POST | `/api/dictation/tones/resolve` | `{app_id?: string, site?: string}` | `200 {style, tone: {source, match}}` (no model call; the UI's "try" and QA) |

Stored as one JSON setting `dictation_tone` (missing = the defaults above). A change bumps the `settings` topic
(key `dictation_tone`). No `/v1` route: clients never read the rules.

### Recorded on the entry
`steps.cleanup` and `steps.translate` gain `tone: {source, match}`; `steps.cleanup.status` gains `skipped` (a
resolved `off`, `reason: "tone:off"`; counts as `ok`). `GET /api/dictations?q=` also matches the site key.

### Client notes (macOS)
1. `CleanupStyle` gains `casual`, `plain`, `auto` (`CLEANUP_STYLE`; an unknown value is still `light`); Settings →
   Clean up's Style picker gains them (look per the approved mockup).
2. With `auto`: send `style: "auto"` and `X-Dictation-App-Id` / `-App-Name` (the take's `takeApp`) and
   `X-Dictation-Site` on `/v1/text/cleanup` and `/v1/text/translate`; Retry clean-up reuses the take's app.
3. Site hint (if owner Q3 = B): for a known browser bundle id, read the focused window title via AX at take start,
   match `tones.json` `sites` locally, keep only the key; never log or send the title.
4. Pill / log may show the resolved tone from `answer.style` + `tone` (wording per mockup). A `422 bad_style` to
   `auto` (an older app) → retry once with `light`, logged.
5. Tests with `FakeApp.swift`: headers on the text calls only with `auto`, the site matcher against
   `tones.json` vectors, title never in a request or the log, the `tone:off` answer pasted silently.

### Client notes (Linux)
1. `CLEANUP_STYLE` accepts `casual`, `plain`, `auto` (shared `dictate/testdata/cleanup.json` + `tones.json`).
2. App id where the desktop allows it, sent as `X-Dictation-App-Id` on the audio and text calls (this lifts item 1's
   "no app headers on Linux"): **X11 / XWayland target** — `xdotool getactivewindow getwindowclassname` (already a
   dependency) → WM class; **KDE Plasma 6 Wayland** — a one-shot KWin script loaded over D-Bus
   (`org.kde.KWin /Scripting loadScript`) that reports `workspace.activeWindow.desktopFileName` (else
   `resourceClass`) back via `callDBus` — needs a short spike, no new package; **GNOME Wayland / anything else** —
   no app id (→ the default tone). Never a window title.
3. No site hint on Linux (no title read). GTK Settings parity with the approved Mac picker.

### Category auto-detect
An app that is not an owner rule or a built-in one is classed by the category it declares about itself.
- **Header** `X-Dictation-App-Category` (optional) on `/v1|/openai/v1/text/cleanup`, `/text/translate` and the audio routes: Mac
  `LSApplicationCategoryType` (`public.app-category.developer-tools`) or the Linux `.desktop` `Categories=` string
  (`Development;IDE;`); the value may be percent-encoded UTF-8 (`Development%3BIDE%3B`), decoded like the app id / name labels first. Normalised (trimmed, lower-case, only `a-z 0-9 ; . _ - space`, at most 80 characters); a bad value
  is ignored (never an error) and the value is never logged.
- **Resolution:** after owner rules, the site category and the app's built-in category, before the default tone. Mapping
  (first known `;` token wins, the `public.app-category.` prefix is dropped): `developer-tools` / `development` → code,
  `social-networking` / `chat` / `instantmessaging` → chat, `email` → email (the owner's tone for that category applies, so
  Plain / Casual / Formal by default); anything else → the default tone. `tone` = `{source: "declared", match: <the token>}`.
- **Stored** on the entry as `app.category` (additive, `null` when absent; column `dictations.app_category`). A text call
  without the header on a known entry reuses the entry's category.
- `GET /api/dictation/tones` `seen[]` gains `category` (the stored string, for "auto-detected: Developer Tools");
  `POST /api/dictation/tones/resolve` accepts `category`.
- **Mac task:** read the frontmost app's `LSApplicationCategoryType` from its bundle Info.plist and send it with the app headers
  (audio and text calls, `auto` only on the text calls); omit when missing.
- **Linux task:** read `Categories=` from the app's `.desktop` file (matched by the app id) and send it the same way; omit when
  there is no desktop file.

### Implementation notes

Details settled during implementation.

- **`tone` on answers:** `/text/cleanup` always carries it (`source: "explicit"` for an explicit style); `/text/translate` carries it only when a style was sent. A site match gives `source: "site"`, `match: "site:<key>"`; a category match gives `match: <category>`. `steps.cleanup.auto: true` is stored when the call was `auto`, so a re-clean without a style re-resolves from the entry's app with the current rules (a stored `off` is never replayed as a style).
- **`plain`:** removes the standalone fillers `um` `uh` `erm` `hmm` (stretched spellings too) and Arabic `امم` `اه`, never `يعني`. An immediate repeat is removed only for a short English function word of at most 3 letters (`the the`, `I I`, `to to`) or when any non-Arabic word is said 3 or more times in a row (collapsed to one). Arabic-script repeats (`شوية شوية`, `خلاص خلاص`) and meaningful English repeats (`bye bye`, `had had`, `no no`) stay. A filler that ended a sentence hands its full stop to the word before it, replacing a trailing `, ; : ، ؛`. Nothing to remove, or an input of only fillers, answers the input unchanged with `cleaned: false, reason: "tone:plain-unchanged"` (an all-filler take therefore pastes the fillers; stored as `ok`, not a refusal).
- **`guard:code`:** code-like = an inner symbol (a dot counts only when it is not abbreviation-shaped such as `e.g.` / `U.S.` / `a.m.` and not a number or price such as `3.5` / `$5.00`), inner capitals, letters mixed with digits (ordinals and times like `3rd`, `5pm` excepted), or backtick spans. Sentence punctuation, markdown stars / `_emphasis_` and wrapping or closing brackets are ignored at a token's edges. Comparison is by set (a dropped duplicate is fine); a camelCase-only token may change case (`iPhone` / `IPhone`), every symbol, digit or backtick token must be exact. A refusal pastes the input (`guard:code`).
- **Settings:** an unreadable stored `dictation_tone` reads as the defaults and logs one line without values. `POST /api/dictation/tones/resolve` answers 422 for a non-string `app_id` or `site`.

## Edit by voice

Design history: [plans/P8.1-PLAN.md](plans/P8.1-PLAN.md) "Item 3".

The client reads the selected text, records a spoken instruction, transcribes it with
`/v1/audio/transcriptions` (`X-Dictation-Mode: edit`), then asks `/v1/text/edit` for the rewrite. The server only
returns text; it never runs or opens anything.

### `POST /v1/text/edit` (also `/openai/v1/text/edit`)
Auth = `/v1/text/cleanup`'s (password middleware + `API_KEY`; a `wak_` key with the `v1` scope). Local text models
only (cloud → `409 no_text_model`).
```jsonc
// request — unknown fields 422 bad_request
{ "text": "hey can u send me the file by tmrw thx",      // the selection, ≤ 20 000 chars, sent as selected
  "instruction": "make it formal",                         // the transcript, ≤ 500 chars
  "language": "auto",                                      // optional hint for the selection, as /text/cleanup
  "timeout_sec": 30 }                                      // optional, 3–120, default 30 (server deadline)
// 200 — edited
{ "text": "Could you please send me the file by tomorrow? Thank you.", "edited": true,
  "op": "formal", "target": null, "model": "sample-7b-instruct", "engine": "local", "sec": 2.1,
  "gpu": { … }, "tone": null }                             // tone only for op "cleanup" (item 2 shape)
// 200 — not changed (a guard): the document must stay as it is
{ "text": "<the input>", "edited": false, "reason": "guard:length", "op": "shorter", … }
```
- `op`: `formal` · `casual` · `shorter` · `longer` · `grammar` · `bullets` · `translate` (with `target`, a
  `/v1/text/translate` code) · `cleanup` (the item-2 per-app tone; `X-Dictation-App-Id` / `-Site` as item 2) ·
  `free` (anything else, the general prompt). The mapping table is `dictate/testdata/edit.json` (EN + AR).
- `reason` (`edited: false`): `guard:empty` · `guard:echo` · `guard:length` · `guard:language` · `guard:code` ·
  `guard:list` · `unchanged` · `tone:off` / `tone:plain-unchanged` (op `cleanup`).
- Errors `{error, code, detail}`: `422 text_required` · `422 instruction_required` · `413 text_too_long` ·
  `413 instruction_too_long` · `422 bad_target` · `422 bad_language` · `422 bad_timeout` · `422 bad_request` · `422 not_an_edit`
  ("That isn't an edit — try 'make it shorter'") · `409 no_text_model` · `502 model_failed` · `504 timeout`.
- Nothing is logged but lengths, `op` and `reason`. With a known `X-Dictation-Id` and history on, the selection,
  the result and `steps.edit` are stored on the entry (below); otherwise nothing is stored.

### History (additive to Dictation history)

How edit-by-voice takes appear in dictation history.

- `X-Dictation-Mode` accepts `edit` on `/audio/transcriptions`; the entry's job is the instruction.
- `Dictation.mode` gains `edit`; `text` gains `instruction`, `original`, `edited`; `text.copy` = edited ?? original;
  `steps.edit = {status: ok|refused|failed|timeout|client-timeout, at, sec, op, target, model, engine, reason, code, tone}`;
  `delivered` gains `edited`.
- `POST /v1/dictations/{id}/report` accepts `delivered: "edited"` and `edit: {status: "client-timeout" |
  "kept-original"}`; `paste` as today.
- `GET /api/dictations?mode=edit`; `q` searches the original and the result too.
- `POST /api/dictations/{id}/edit` `{instruction?: string}` → `200 Dictation` (re-runs on the stored original;
  nothing is pasted) · GS errors above · `409 mode_unsupported` (not an edit entry) · `409 original_gone`.
  `/cleanup` on an edit entry → `409 mode_unsupported`.

### Implementation notes

Details settled during implementation.

- Module `app/src/whisper_app/dictation_edit.py`; vectors for the instruction map are in `app/tests/data/edit_instructions.json`
  (the shared client copy `dictate/testdata/edit.json` is made when the Mac task starts).
- `translate` script guard: Arabic-script targets (`ar`, `fa`, `ur`) need an Arabic share of at least 0.5, every other
  target at most 0.2. A bare `polish` is an edit, not a language ("to Polish" is). A one-word unknown language after
  "translate" is `422 bad_target`; a longer remainder ("translate it into a simpler form") is `free`. Modern
  Standard Arabic asks (`MSA`, فصحى) are `free` (the locked prompt keeps a dialect otherwise).
- `text` of a non-edit entry is unchanged (no `instruction` / `original` / `edited` keys); on an edit entry
  `text.spoken` stays the transcript and `translated` / `cleaned` are `null`. `steps.edit.instruction` exists only when
  Re-run edit used a different instruction than the spoken one; `steps.edit.kept_original: true` marks a client copy.
- The selection is stored by every `/text/edit` call with a known id (also a refused or failed one, so Re-run edit
  works); a call with no usable text keeps the stored one. Status: `ok` = the edit step is `ok`; any other edit step
  (or none yet) is `partial`; a failed or denied paste is `partial`.
- A client Retry of the instruction (same `X-Dictation-Id`) clears the stored original, result and `steps.edit`.
- Re-transcribe of an edit entry keeps `steps.edit` and the texts; `cleanup: true` there is `409 mode_unsupported`.

### Delimiters and guards

How the selection is framed and which guards refuse an edit.

- The selection is framed by a **random per-request delimiter** (`<<<TEXT-xxxxxxxx` … `TEXT-xxxxxxxx>>>`, 8 hex
  characters the selection does not contain), so a selection that says `TEXT>>>` cannot close it.
- New reason `guard:overlap` (any op except translate / cleanup): the reply keeps under 30 % of the input's content
  words (25 % for `shorter`; a `free` reply that changed script is exempt as a possible translation). It holds for
  short selections too, where the length rules do not. `guard:echo` also fires when the reply repeats a run of five words
  of the locked prompt that the selection does not contain.
- `steps.edit.instruction` is stored on every `/text/edit` call that has a known id (the instruction the call used);
  `text.instruction` shows it (else the transcript). Re-run edit without a body uses the **current transcript**.
- A late `/text/edit` answer never overwrites a client `client-timeout`: the step keeps that status and the server's
  outcome sits under `steps.edit.server`. The console's Re-run edit replaces the step.
- `edit.status: "kept-original"` with no recorded edit stores `kept_original: true` with no `status`.
- A whitespace-only selection is never stored. Bare `translate` / `ترجم` is `422 bad_target` ("Say which language to
  translate into"). The Arabic words فصل / فصلها / رتب are free instructions (ambiguous).
- `language` on `/text/edit` is validated and otherwise ignored (a hint kept for symmetry with `/text/cleanup`).
  Dialect-versus-MSA is enforced by the locked prompt only; no guard can tell the two apart.

### Rejected rewrite and the third shortcut

What happens when a guard refuses an edit, and the third shortcut.

- When a guard refuses an answer (`edited: false`, any `guard:*` reason except `guard:empty`; also a refused `cleanup`)
  the `/v1/text/edit` answer carries `rejected_text`: the model's reply with the preamble and echoed frame removed,
  capped at 20 000 characters. It is for the client's "Not changed — Copy result" only: `text` stays the original, it is
  never pasted, and it is never `text.copy`. Absent for `unchanged`, `not_an_edit`, an empty reply, errors and
  timeouts. With a known `X-Dictation-Id` it is stored as `steps.edit.rejected_text` (cut at 4 000 characters, since
  steps are read on every list page); the next successful edit or re-run removes it.
- `POST /api/dictate/actions` `set_shortcuts` / `enable`: `shortcuts` takes an optional `edit` next to the required
  `dictate` and `translate`. It gets the same canonical spelling, validation and Mac rules, and the three chords must
  all differ (`422` with the existing clash sentence). It is sent to the helper only when given. `GET /api/dictate`
  publishes `shortcuts.edit` and `chords.edit` only when the helper reports them.

### Report additions

Fields added to the client's take report.

- `POST /v1/dictations/{id}/report` `paste.reason` (optional, any paste status): why a result was copied instead of
  pasted: `terminal` (copy-only app) · `moved` (the app or selection changed) · `readonly` (read-only text) · `access`
  (no paste permission). Stored as `steps.paste.reason`. Unknown value → `422 bad_request`.
- `edit.via` (optional): how the client read the selection, `ax` (Accessibility), `copy` (the ⌘C fallback) or `primary` (Linux: the Wayland / X11 primary selection). It goes
  in the report's `edit` object, alone or with `status` (`edit` now needs at least one of the two). Stored as
  `steps.edit.via`; it is kept when `/v1/text/edit` answers later, and by Re-run edit. An unknown string value is **ignored** (not stored, the rest of the report still applies; an `edit` holding only an unknown `via` is accepted and changes nothing); a non-string `via`, or `edit` with neither field, → `422`.

### Shortcut
`shortcuts.json` `chords.edit` (optional; default Mac `Ctrl+Alt+E`, Linux `Meta+Alt+E`; a #59 single key allowed);
the helper's `set_shortcuts` accepts an optional `edit`, the three must not clash (`422`, existing message);
`dictate.json` publishes `shortcuts.edit`.
Linux installer (`worker/dictate-install.sh`, 2026-11-11): in Press mode it writes the hidden KDE entries `whisper-dictate-edit.desktop` (`--edit`, `Meta+Alt+E`) and `whisper-dictate-assistant.desktop` (`--assistant`, `Meta+Alt+A`) beside Dictate / Translate, keeps a chord the owner changed in KDE's editor (else `chords.edit` / `chords.assistant` from `shortcuts.json`, else the default), leaves a chord off an entry when it equals another action's, and removes both on turn off / uninstall and in Hold mode (the listener owns those keys). Its `dictate.json` always carries `shortcuts` and `chords` with `edit` / `assistant` (`shortcuts` = what the entries carry, or the stored chord in Hold mode) and `preview: {enabled}` (`PREVIEW` in `dictate.conf`, default on). It does not publish `assistant.enabled` (the Mac does not either: the server's switch is the truth). The helper does not yet pass an `edit` / `assistant` chord from `set_shortcuts` to the installer (open).

### Client notes (macOS)
1. `TakeMode.edit`; `HotKeyCenter.editID = 4`; `ShortcutsState` reads/writes `chords.edit` (resolve/clash rules
   for three actions); Settings → Shortcuts third row; menu item **Edit Selection by Voice**.
2. `SelectionReader` (DictateDevices): secure check, AX selected text + editable + element, ⌘C fallback after
   modifiers release with immediate clipboard restore; `KeyPoster.postCommandC`. Never log the text.
3. Take flow: `reading → listening → transcribing → editing → typing → done-edited | done-edit-copied |
   edit-unchanged | <error>`; `X-Dictation-Mode: edit`; `AppClient.edit(text:instruction:timeout:)` with
   `X-Dictation-Id` (+ app headers); client deadline `EDIT_TIMEOUT_SEC + 2 s` (default 30, 3–120).
4. Paste rules of plan §2.5 (same pid/selection, editable, terminal copy-only list from `edit.json`); report
   `delivered`, `paste`, `edit.status`.
5. Pill states / buttons per the approved mockup (Copy original, Copy result, Retry edit).
6. Tests with `FakeApp.swift` + a fake `SelectionReader` / `Pasteboard` / `KeyPoster`.

### Client notes (Linux)
1. Third action `edit` in `dictate_core.py` (`TakeEngine`), `chords.edit` default `Meta+Alt+E` (KDE kglobalaccel
   in Toggle, the evdev listener in Hold).
2. Selection = the **primary selection**: Wayland `wl-paste --primary --no-newline` (KDE Plasma, wlroots and GNOME
   support `zwp_primary_selection`), X11 `xclip -selection primary -o`, both 2 s bounded. No Ctrl+C fallback
   (owner Q4). Password fields don't export primary in GTK or Qt. A stale primary (text no longer highlighted)
   is a known limit; the pill shows the first words, "Editing: “…”", so the user can Escape.
3. Replace: the existing delivery chain (portal / wtype / xdotool Ctrl+V) types or pastes over the live
   selection. Konsole, GNOME Terminal, kitty and Alacritty (app id from item 2's KWin/X11 lookup) are copy-only.
4. Same headers, report and pill states as the Mac; shared vectors `dictate/testdata/edit.json`; GTK Settings row
   parity with the approved Mac design.

## Assistant key

Design history: [plans/P8.1-PLAN.md](plans/P8.1-PLAN.md) "Item 4".

The client records a spoken command, transcribes it with `/v1/audio/transcriptions` (`X-Dictation-Mode: assistant`,
language `auto`, no clean-up), then sends the text to `/v1/assistant`. The server picks one intent from a fixed list and
answers with text + actions. It runs no shell, reads no files, and calls no network service but the **configured Text
model** (System → Text model: LM Studio, Ollama, Built-in **or Cloud**, owner answer A2), the local TTS
companion and (only after a confirm) the document provider. **The client never pastes an answer on its own.**

**Cloud text model (A2).** The assistant uses the same text model as the rest of the app, including Cloud when that is
selected. Every answer carries `cloud: true` (and `engine: "cloud"`, `provider` = the provider's label) when the Cloud source produced it or was asked to,
so the client shows the existing note "The transcript text leaves this machine". The router prompt (picking the action)
only ever contains the spoken command; summaries and answers to questions send transcript text to the model, so with a
Cloud model that text goes to the provider. Patterns need no model at all.

### `POST /v1/assistant` (also `/openai/v1/assistant`)
Auth = `/v1/text/edit`'s (access password / `API_KEY` / a `wak_` key with scope `v1`; a task is visible only to the key that started it). Request `{text ≤ 500,
language?: auto|en|ar, speak?: bool, wait_sec?: 0–60 (20), timeout_sec?: 5–600 (120)}`, unknown fields `422 bad_request`.
Headers `X-Dictation-Id` (the take id; send it on every call of the take), `X-Dictation-App-Id` / `-Name` (labels).
Answer `AssistantReply`: `200` when `done | confirm | choose | refused | failed | cancelled`, `202` when `running`.

```jsonc
{ "id": "<task-id>", "status": "done|running|confirm|choose|refused|failed|cancelled",
  "intent": "summarise", "args": { "target": "last", "length": "short" },
  "source": "pattern" | "model",
  "understood": "Summarise “Weekly sync” (10 Nov, 42 min)",   // shown first, so a wrong pick is visible
  "answer": { "text": "…", "lang": "en", "truncated": false } | null,
  "sources": [ { "job_id": "<job-id>", "title": "Weekly sync", "t": 812.4, "path": "/#/job/<job-id>?t=812" } ],
  "actions": [ { "kind": "copy", "label": "Copy", "text": "…" }, { "kind": "open", "label": "Open recording", "path": "/#/job/<job-id>" },
               { "kind": "speak", "label": "Read aloud" } ],
  "progress": { "step": "summarising part 2 of 4", "done": 1, "total": 4 } | null,
  "confirm": { "token": "<token>", "prompt": "…", "expires_sec": 120 } | null,
  "choices": [ { "token": "<token>", "label": "Weekly sync · 10 Nov" } ] | null,        // ≤ 3
  "speech": { "available": false, "model": null, "voice": null, "reason": "no_voice" },
  "speak": false,                                    // the client should speak: request `speak` or the setting, and a voice exists
  "error": null | { "code": "no_text_model", "detail": "…" },
  "model": "sample-7b-instruct", "engine": "local|builtin|cloud", "cloud": false, "provider": "LM Studio", "sec": 3.2, "gpu": { … } | null }
```
- Intents: `summarise` · `ask` (about your recordings, with sources) · `copy_transcript` · `translate_transcript` ·
  `documents` (always confirms, names the provider) · `open` · `record` (v1: opens the Record page) · `speak` ·
  `status` · `help` · refusal. EN + AR patterns first (they need no model); then the Text model fills a fixed JSON schema
  (`response_format: json_schema` when the server accepts it, else prompt only), strictly validated, **no repair**: an
  invalid answer is a refusal. A `job_id`, a path or a URL from the model is never used; `open` paths are built by the
  server from a fixed list. Recording and dictation content never reaches the action choice.
- `actions[]`: `copy {label, text}` (copy on press only) · `open {label, path}` (a console path starting `/#/`; prefix
  your app URL; open in the default browser) · `speak {label}` (call `/v1/audio/speech` with `speech.model` /
  `speech.voice` and `answer.text`). Render unknown kinds as nothing.
- `running` → poll `GET /v1/assistant/{id}` every 1 s (same shape; show `progress.step`);
  `POST /v1/assistant/{id}/cancel` (`200 cancelled`; a document generation that already started keeps running and
  the answer says so). Tasks live in memory for 10 min after they end; unknown / expired task `404 not_found` ("The app
  restarted — ask again"). Client deadline = `timeout_sec + 5 s`; a late answer is ignored (generation counter).
- `POST /v1/assistant/confirm {token, accept: bool, wait_sec?}` → the same shape (`done` / `running` / `cancelled`).
  `confirm {token, prompt, expires_sec}` → Go / Cancel; `choices[] {token, label}` (≤ 3) → the same route with the
  picked token (`accept: false` cancels). Tokens are single-use, bound to the key + `X-Dictation-Id`, 120 s: `404 unknown_token`, `410
  expired` (checked before reuse; an unanswered card also ends its task as `cancelled` with `error.code: expired`, and the
  entry's step as `cancelled` / `expired`), `409 used`. When a confirm is asked: documents (always, naming the provider and
  whether it is cloud), a summary of a recording longer than the "ask first" minutes (default 30; with an estimate), a
  model-picked intent with a side effect, a model-picked summary / translation / question while the Text model is
  Cloud (the prompt shows the understood line and "the transcript text will be sent to <provider> (cloud)"; a pattern
  command, said word for word, does not ask), and an ambiguous recording name (`choose`). The documents confirm pins the
  provider: if the default provider changed before Go, the answer is a refusal. A document provider is called cloud /
  paid unless it is a Custom endpoint whose address is this machine or a private network. A summary of more than 60
  parts is refused as too long (parts are combined in groups of 6).
- `speech {available, model, voice, reason: no_voice | companion_offline | null}` (resolved for the answer's language: English = Paradee, Arabic = Supertonic). With `available: false` the Read
  aloud button is disabled with "No voice installed — download one in System → Voices". No voice is ever downloaded
  automatically.
- Errors before a task starts, `{error, code, detail}`: `422 text_required | bad_request | bad_wait | bad_timeout` ·
  `413 text_too_long` · `409 no_text_model` (the command needs a text model and none is usable; patterns that need none
  still work) · `409 assistant_off` · `404 not_found | unknown_token` · `410 expired` · `409 used` · `429 busy` (8
  running tasks or 200 tasks held, also on confirm). Ask again on an entry that already has a running task is `409 running`. A
  `wak_` key reads only its own dictations (copy / translate / open / ask over dictations); the console, loopback and open
  mode read all. A task that goes wrong is a `200` reply with `status: failed` and `error {code: model_failed |
  timeout | bad_summary, detail}` (a summary or translation that failed its checks is never shown). Refusals are
  `200 {status: "refused", error.code: unsupported | not_understood | no_match | no_provider}`; `no_provider`
  (documents with no provider set up) carries an Open action to System → Documents.
- Logs: intent, source, status, lengths, timings only.

### History (additive to Dictation history)
`X-Dictation-Mode: assistant` on `/audio/transcriptions` only (ignored on `/translations`; the job is named
`Assistant · Mac · HH:MM:SS`); `Dictation.mode` gains `assistant`; `text.command` (= spoken), `text.answer`,
`text.copy` = answer ?? command; `links[] {path, label}`; `steps.assistant = {status: running | confirm | choose | ok |
refused | failed | timeout | cancelled | declined | client-timeout, at, sec, intent, args_public, source,
target_job_id, understood, model, engine, cloud, provider, lang, task_id, code, links, client}`. `provider` is the text
model's provider label (`LM Studio`, `Ollama`, `Built-in`, or the Cloud provider's own label such as `OpenCode Go`;
absent when no model was called), so an entry can say "Answered by <model> · <provider> (cloud)"; `lang` is the answer's
language (`ar` → render right to left); `task_id` is the live task: while `status` is `running | confirm | choose` the
console can stop it with `POST /v1/assistant/{task_id}/cancel` (the password, loopback and open mode — no key — may
poll and cancel any task; a `wak_` key only its own). Every state change (running, confirm, choose, ok, refused, failed,
cancelled, declined, client-timeout, Ask again) is a write to the entry, so the existing `dictations` change topic
fires on each; there is no separate `assistant` topic (progress text is not stored: poll `GET /v1/assistant/{id}`). `args_public` holds enums, ids and the language
only (no `name` / `question`). `delivered` gains `answered`. `POST /v1/dictations/{id}/report` accepts `delivered:
"answered"` and `assistant: {outcome: copied | opened | spoken | confirmed | declined | dismissed | client-timeout}`
(what the user did with the answer; stored on `steps.assistant.client[]`, `declined` / `client-timeout` also end a
waiting step). `steps.assistant.understood` is a short human line built by the server from the resolved action and
target (e.g. `Summarise “Weekly sync” (10 Nov, 42 min)`), never from transcript content.
Derived status: `ok` = answered; `running` while running / waiting for a confirm; `partial` = heard but refused,
failed, timed out, cancelled or declined. `GET /api/dictations?mode=assistant`; `q` also searches the answer.
Console: `POST /api/dictations/{id}/ask {text?}` (**Ask again**: reruns the stored or an edited command, stores the new
answer, never pastes; returns an `AssistantReply`, `202` while running; `409 mode_unsupported` for a non-assistant entry;
a documents run answers `confirm`, which the console answers with `POST /api/dictations/{id}/ask/confirm {token,
accept}`); `/cleanup` and `/edit` on an assistant entry → `409 mode_unsupported`; Re-transcribe re-transcribes the
command only and keeps the answer.

### Settings and shortcut
`GET/PUT /api/dictation/assistant` (console; password; PUT is a full replace, `check_origin`): `{settings: {enabled,
speak_answers, confirm_long_min (5–240), documents: "confirm" | "off"}, model: {name, engine, cloud, ready, reason},
speech: {en, ar}, commands: [...]}`. `shortcuts.json` `chords.assistant` (optional; default Mac `Ctrl+Alt+A`, Linux
`Meta+Alt+A`; a #59 single key allowed); `POST /api/dictate/actions` `set_shortcuts` / `enable` accept an optional
`shortcuts.assistant`; the four must not clash (`422`, existing message); `GET /api/dictate` publishes `shortcuts.assistant`
and `assistant: {enabled}`.

### Client notes (macOS)
1. `TakeMode.assistant`; `HotKeyCenter.assistantID = 5`; `Chord.defaultAssistant = "Ctrl+Alt+A"`; `ShortcutsState`
   `chords.assistant` (resolve/clash for four actions); Settings → Shortcuts fourth row; menu **Ask Assistant**; hidden
   when `assistant.enabled` is false.
2. Take flow: `listening → transcribing → thinking → answer | running | confirm | choose | refused | failed`;
   `X-Dictation-Mode: assistant`; `AppClient.assistant(text:speak:)`, `.assistantTask(id)`, `.assistantConfirm`,
   `.assistantCancel`; send `X-Dictation-Id` on every call; nothing is pasted.
3. Answer card in the pill (approved #75 A): understood line, answer (scrolls), sources, Copy / Open / Read aloud,
   Go / Cancel, choices; the cloud note when `cloud` is true; Esc dismisses; a new key press replaces it. Read aloud:
   `/v1/audio/speech` → play with `AVAudioPlayer`; Stop on Esc.
4. Menu **Last Answer…** (memory only) and Recent Dictations rows for assistant entries; report `delivered`,
   `assistant.status`.
5. Tests with `FakeApp.swift` (canned `AssistantReply` states, a fake player); the answer text is never logged.

### Client notes (Linux)
1. Fourth action `assistant` in `dictate_core.py` (`TakeEngine`), `chords.assistant` default `Meta+Alt+A` (KDE
   kglobalaccel in Toggle, the evdev listener in Hold).
2. The same calls, polling, confirm/choose and report as the Mac; nothing is typed or pasted.
3. The answer in the existing GTK pill/popover per the approved Mac design (with the cloud note); Copy via the existing
   clipboard class (`wl-copy` / `xclip`); Open via `xdg-open <app URL><path>`; Read aloud = `/v1/audio/speech` wav played
   with `pw-play` / `paplay` (whichever the existing beep code uses).
4. Shared vectors `dictate/testdata/assistant.json` (copied from `app/tests/data/assistant.json`) and `shortcuts.json`;
   GTK Settings row parity.

## Streaming preview

Design history: [plans/P8.1-PLAN.md](plans/P8.1-PLAN.md) "Item 5".

While a take is listening the client may stream its new audio to a preview session; the server answers with the
words so far. The preview is shown in the pill only and is never pasted or stored. At release the client closes it
and uploads the whole take with `/v1/audio/transcriptions` (or `/translations`) **exactly as before** — the final
transcript, clean-up, tone and paste are unchanged. A failed preview never affects the take.

Auth = every `/v1` route (a `wak_` key with the `v1` scope, or the access password); also under `/openai/v1`.
A session belongs to the key that created it (another key → 404). Errors are `{error, code, detail}`.

### `POST /v1/dictations/{take_id}/preview` — open
`take_id` = the take's `X-Dictation-Id` (same format, `^[A-Za-z0-9_-]{8,64}$`; else `422 bad_id`). Headers
`X-Dictation-Client` / `-Mode` / `-App-*` as item 1 (labels only).
```jsonc
// request — unknown fields 422 bad_request
{ "model": "large-v3-turbo",      // the take's MODEL (the final model); lenient names as /v1
  "language": "auto",             // ar | en | auto (any other code = auto)
  "prompt": "Names and terms: …", // optional, the same prompt the upload will send (≤ 2000 chars)
  "mode": "dictate" }             // dictate | translate | edit (labels the preview; never translates)
// 201
{ "preview": "on", "model": "large-v3-turbo", "language": null,   // null until detected in auto
  "push_ms": 400, "max_sec": 305 }
```
- `409 preview_unavailable` + `reason`: `cloud` · `english_only` · `model` · `model_missing` · `preview_off`
  (console switch) · `too_many` (4 open) · `vram`. `503 worker_offline`. Opening the same id twice → the same
  session (200).

### `POST /v1/dictations/{take_id}/preview/audio?offset=<n>` — push new audio
Body: `Content-Type: audio/L16; rate=16000` — s16le mono samples recorded since the last push (≤ 5 s per push;
`offset` = the index of the first sample in the take). A push whose samples are already held is accepted and
ignored (retry-safe); a gap is filled with silence.
```jsonc
// 200
{ "seq": 7,                                   // increases per run; ignore an answer older than the one shown
  "stable": "Hi Sam, the report is ready and", // committed words
  "tentative": "I'll send it",                 // the trailing words, may still change
  "language": "en",                            // null while unknown
  "busy": false,                               // true: the worker was busy, this push ran nothing (not an error)
  "audio_sec": 4.4 }
```
- The server transcribes only while there is new speech, at most one run at a time and never ahead of other work
  on the worker (Home Assistant, Live, batch jobs → `busy`). It waits up to 0.8 s for a run before answering.
- Errors: `404 preview_not_found` (unknown, closed or idle 30 s) · `413 too_long` (over the take limit) ·
  `413 push_too_large` · `422 bad_audio` · `502 worker_failed` — the client stops previewing for this take and
  carries on recording.

### `DELETE /v1/dictations/{take_id}/preview` — close (204; unknown → 404)
Send at release (before the upload), cancel or Escape. The server keeps only a small summary for the take's history
entry: `steps.preview = {status: shown|unavailable|failed|paused, reason, model, language, first_text_sec, runs,
busy_skips, sec}` (history on; never any text).

### Settings
`dictation_live_preview: boolean` (default `true`, `PUT /api/settings`) — off = every open answers `409 preview_off`.
Client key `PREVIEW=on|off` in `dictate.conf` (shared Mac/Linux, default `on`); published in `dictate.json` as
`preview: {enabled: bool}` for the console's Dictation card.

### Client notes (macOS)
1. `Recorder.samples(since:) -> (offset, [Int16])` — a copy, the take's buffer untouched.
2. `PreviewStreamer` (DictateCore, protocol + fake): open at `listening` (not awaited), push every 0.4 s, 2 s client
   deadline per push, keep the newest `seq`; stop on the first error (busy is not one); `DELETE` at stop/cancel,
   before the upload. Generation-guarded like every other take step.
3. `AppClient.previewOpen/Push/Close` with `X-Dictation-Id` + app headers.
4. Pill: preview text (stable + tentative), RTL by the first strong character, tail kept, states per the approved
   mockup (unavailable, paused, translate hint, edit instruction). Settings switch + `PREVIEW` key; `dictate.json`.
5. Tests with `FakeApp.swift` (a fake preview server) — the final upload is byte-identical with the preview on or
   off, and any preview failure still uploads.

### Client notes (Linux)
1. Read `rec.wav` (pw-record's growing file) past the 44-byte header every 0.4 s from the last offset; same three
   calls and rules as the Mac (`dictate_core.py` `TakeEngine`, a worker thread; the GTK pill updated on the main
   loop).
2. GTK pill text row + RTL rule from `dictate/testdata/preview.json`; `PREVIEW` key; `dictate.json`.
3. **LAPTOP REQUIRED** checks: CUDA worker run time, and a Home Assistant command during a preview (≤ one run of
   delay).

### Implementation differences

Where the implementation differs from or adds to the text above.

- Setting name is `dictation_live_preview` (`GET/PUT /api/settings`, default `true`, non-boolean/null 422).
- `GET /api/dictate` also carries `preview: {master: bool, enabled: bool | null}` (`master` = the console switch, `enabled` = the app's own `PREVIEW` from `dictate.json`, null for an app without the key). Clients can read the master with `GET /v1/dictations/preview/status` → `{enabled, push_ms}`.
- Opening an id that is open under another key → `404 preview_not_found`. At most 2 open previews per key (`409 too_many`), 4 in all. A push body is read as a stream and refused with `413 push_too_large` once it passes 5 s, even without a Content-Length. The error body is `{error: {message, type, param, code, reason?}, reason?}`. `vram` is reported as `502 worker_failed` on a second 507 (the one retry is Live's).
- `steps.preview` `status` is `shown | unavailable | failed | paused`; a take that never showed text (silence) records `unavailable` + `reason: "no_text"`; a refused open records `unavailable` + its reason. Never any text.
- Caps per take: buffer 305 s, 5 s per push, 900 runs, open at most 900 s, idle sweep 30 s, 4 open previews.

## Remote server for Whisper Dictate

Design history: [plans/P8.1-PLAN.md](plans/P8.1-PLAN.md) "Item 6".

A dictation app on another machine signs in with a per-device `wak_` key (scope `v1`), got by a pairing code or
pasted. Keys still never open `/api`; everything the client reads comes from `/v1`.

### `GET /v1/dictate/state` (also `/openai/v1/dictate/state`)
Gate: like every `/v1` route (scope `v1`: password, a valid `v1` key, or open/loopback as the switches say).
`Cache-Control: no-store`. Cheap: no worker or LM Studio probe on the request path (cached values only, ≤ 1 s
budget); `worker.online` is the last health poll.
200:

    { "app": {"name": "Whisper ASR", "version": "…"},
      "auth": {"via": "key" | "password" | "open" | "loopback",
               "key": {"id", "name", "prefix"} | null,          // never the secret or hash
               "can_change_settings": bool },                    // true for password / loopback / no password set
      "worker": {"online": bool, "model": "large-v3-turbo", "loaded_model": "…" | null},
      "vocabulary": {"on": bool, "budget": 550, "terms": [{"term": "…", "enabled": true}]},   // = GET /api/vocabulary
      "text_model": { …the GET /api/textmodel body… },           // carries no token (it never does; test asserts)
      "gpu_share": {"policy": "…"},
      "assistant": {"enabled": bool},
      "preview": {"enabled": bool},
      "history": {"enabled": bool},
      "jobs": {"default_worker": {"name": "…", "cloud": bool} | null} }   // P5: setting job_default_worker (null = local default, stale or disabled id)

401/429: the existing `/v1` shapes. Clients fall back to the `/api` reads on 404/405 (an older app).

### Pairing (console creates a code; the client trades it for a key)

How a dictation client is paired with this server.

- `POST /api/dictate/pairings {name?}` (console; password; `check_origin`) → 201
  `{id, code, expires_at, expires_in_s: 600, app_url, plain_http, tls: {spki_sha256, short} | null, note}`.
  `app_url` = the address the page was opened at (the #50 rules: 409 for a loopback-only bind or a loopback Host).
  `tls` comes from `/tls-public/spki_sha256` (null when `make tls` was never run).
- `GET /api/dictate/pairings/{id}` → `{id, status: "waiting"|"paired"|"expired"|"cancelled", expires_at,
  device: {name, key_id} | null}`; never the code after creation, never a key. #69 topic `api_keys` on pair.
- `DELETE /api/dictate/pairings/{id}` → cancel (idempotent); 200 with the same body as the GET. A pairing a device has
  already claimed (its key is being made) or finished is **not** changed: the call answers with its current view
  (`waiting` while the key is made, then `paired`), so "cancelled" is never shown while a key is issued. A claimed
  code stays `waiting` even past its 10 minutes until the key exists.
- `POST /v1/dictate/pair` and its alias `POST /openai/v1/dictate/pair` — **both exempt from the gate** (like `POST /api/worker/pair`; the code is the credential; exact paths, as in `auth.py`):
  body `{code, device: {name (1–64), client: "mac/0.2.0"}}` → 201 `{key, key_id, name, scopes: ["v1"], app: {version}}`
  (the only time the secret is shown; `Cache-Control: no-store`). Creates the key `Whisper Dictate — <name>`
  (`api_keys.create`; 409 `too_many_keys` passes through).
  401 `bad_code` (unknown/expired/cancelled), 409 `code_used`, 422 `bad_device`, 429 after 30 code attempts per
  address per minute (the 2048 most recently seen addresses are remembered; least recently used goes first) or
  300 per minute across all addresses. Codes: #50 alphabet, single use, 10 min, memory only; neither
  the code nor the key is ever logged.

### History (additive to Dictation history)
An entry made with a key records `device` = the key's name at that time (nullable column; password/open = null),
so the console can say "from Whisper Dictate — Studio Mac".

### TLS
`scripts/tls.sh` keeps `run/tls/server.key` on `FORCE=1` (new SANs, same key; `ROTATE_KEY=1` makes a new key) and
writes `run/tls/public/{server.crt,spki_sha256}`; compose mounts `./run/tls/public:/tls-public:ro` (never the key). The app service also mounts an empty read-only
tmpfs over `/host-run/tls`, so the `./run:/host-run:ro` mount cannot expose `server.key` to the app container either.
Clients pin `sha256(SubjectPublicKeyInfo DER)`, base64 in config (`TLS_PIN=sha256/<b64>`), shown as 8×4 hex.

### Client notes (macOS)
`Settings → Server` (URL, Pair / key / password, certificate, Test); secret in the login Keychain
(`local.whisper-asr.dictate.server`, account = origin), `AUTH=keychain`; `TrustStore` + SPKI pinning in
`URLSessionTransport`; `untrustedCertificate` / `certificateChanged` errors; `GET /v1/dictate/state` with `/api`
fallback; read-only clean-up settings when `can_change_settings` is false; stop polling on 401; plain-http rules;
`SMAppService` login item when no helper plist; `NSLocalNetworkUsageDescription`; `make dictate-zip`.

### Client notes (Linux)
Same routes and rules: `/v1/dictate/state` with fallback; pin via `ssl` with `CERT_NONE` + compare
`sha256(SPKI)` of `getpeercert(binary_form=True)` (stdlib DER walker, shared vectors
`dictate/testdata/tls_pins.json`) **before** any request body is sent (handshake-only probe, then the request on
the same verified connection); secret in Secret Service (`secret-tool`/libsecret) when available, else the 0600
conf; skip `POST /api/dictate/listener` for a non-loopback `APP_URL`; GTK Settings → Server like the Mac.

### Additional routes and rules

Routes and rules added for remote servers.

- **`DELETE /v1/dictate/pair`** (also `/openai/v1/dictate/pair`) — self-unpair for the Mac's **Unpair** (a key can't
  call `/api/keys`). Gate: the normal `/v1` gate (it is **not** exempt). Revokes the **calling** key (a `wak_` Bearer
  key only) → `204`, `Cache-Control: no-store`; the key then answers `401`. A caller that is the console password,
  an open server or loopback has no key to revoke → `409 {error:{…, code: "not_a_key"}}` (`/v1` error shape).
  A legacy key (`API_KEY` env, prefix `legacy-env`) is a key but not a paired device: the same `409 not_a_key`.
  On an open server (and from trusted loopback) a revoked or unknown `wak_`-shaped Bearer is refused on every
  `/v1` and `/openai/v1` route with `401 key_revoked` ("Sign-in refused — pair again"), never treated as anonymous
  (BUG-MAC-1, 11 Nov); a request with no key keeps working. The same holds for `POST /api/jobs` (#95 `upload` scope): with no LAN password a revoked or unknown `wak_` bearer there now gets `401 key_revoked` (before: accepted anonymously); a live key or no key still passes. An `upload`-scoped key may send only `file`, `language`, `task` and `source=upload` to `POST /api/jobs`; any other field is `422 upload_key_fields` (the password is unrestricted). `DELETE .../dictate/pair` is the one exception, so the
  client can clean up: it answers
  `410 already_revoked` (idempotent; the app treats Unpair as done). No key or a password stays `409 not_a_key`.
  Fires the `api_keys` change topic (#69).
- **`GET /api/keys`** rows gain additive `paired: {device, client} | null`: set for a key made by
  `POST /v1/dictate/pair` (`device` = the name the Mac sent, cleaned; `client` = `"mac/0.2.0"`), else `null`.
  `POST /api/keys` / PATCH rows carry `paired: null`.
- **`GET /api/tls`** (console, password gate, no key opens it) → `{tls: TlsInfo | null}`, `Cache-Control: no-store`;
  `TlsInfo = {url, spki_sha256, short, names, not_after}`:
  - `url` = `https://<the request's Host hostname>:<APP_TLS_PORT, default 8443>` (the hostname only; the
    plain-HTTP port is never reused);
  - `spki_sha256` = base64 of SHA-256 over the leaf's SPKI DER (the contents of `/tls-public/spki_sha256`,
    re-computed from `server.crt` when that file is missing or malformed);
  - `short` = the first 32 hex characters of that hash, upper-case, 8 groups of 4 separated by a space
    (`"AB12 CD34 EF56 7890 1A2B 3C4D 5E6F 7A8B"`);
  - `names` = the certificate's SANs (DNS names and IP literals, in order); `not_after` = ISO `…Z`;
  - `null` when `/tls-public/spki_sha256` is missing (`make tls` never ran). An unreadable or missing
    `server.crt` only leaves `names: []` and `not_after: null`. The `tls` block of a pairing response is
    `{spki_sha256, short}` with the same two fields.
- **`device: string | null`** on every dictation entry (`GET /api/dictations[/{id}]`, `GET /v1/dictations[/{id}]`,
  list rows included): the name of the key the entry was made with, at that time (later renames don't change it);
  `null` for a password, open or loopback entry.
- **`POST /v1/dictate/pair` details.** Body is a JSON object ≤ 8 KB. `device.name` is stripped of control
  characters and surrounding space and must be 1–64 characters afterwards (else `422 bad_device`; that answer does
  **not** use up the code: it is checked before the code is claimed). The key is named `Whisper Dictate — <name>`,
  cut so the whole name is ≤ 64 characters (`Whisper Dictate — ` is 18, so at most 46 characters of the device name
  are kept in the key name; `paired.device` keeps the full cleaned name).
  `device.client` must match `^[a-z]{1,16}/[A-Za-z0-9._+-]{1,32}$`. The code is compared upper-cased and trimmed,
  constant-time. Errors use the OpenAI `/v1` shape `{error: {message, type, param, code}}` (`Cache-Control: no-store`;
  the `429` also has `Retry-After: 60`); a body over 8 KB is `413 body_too_large`, a non-object `422 bad_request`.
  Bad **codes** count against the per-address pairing limit (30/min → `429 rate_limited`), **not** against the
  password/key lockout (`AUTH_MAX_FAILURES`): guessing a code can never lock the console. Bad **credentials** on any
  other route keep their own lockout.
- **Pairing console routes.** `DELETE` answers `200` with the same body as `GET` (`status: "cancelled"`), again
  on a repeat; an id the app doesn't know (a restart forgets them) is `404`. Console errors use `{error, detail, code}`
  (`cross_origin` 403, `unreachable` 409, `not_found` 404). `app_url` follows the #50 rules (`app_origin`). `name` is an optional label for the
  waiting card (≤ 80 characters). At most 5 live pairings; the oldest finished ones are dropped first. A code lives
  10 minutes and dies on use, cancel or restart. `GET` of an unknown id → `404`.
- **State details.** `auth.key` is `{id, name, prefix}` for `via: "key"`, else `null`. `via` is `"key"` when a `wak_`
  (or legacy) key opened the request, `"password"` when the access password did, `"loopback"` for a trusted
  loopback caller, `"open"` otherwise. `can_change_settings` is `false` only for `via: "key"` **on a server with an
  access password** (with no password the console itself is open, so a key can change what anyone can).
  `worker.model` is the default worker's model name (`null` when never seen), `loaded_model` its resident one.
  `text_model` is the `GET /api/textmodel` body. `gpu_share` carries `policy` only. `assistant.enabled`,
  `preview.enabled` (the master switch), `history.enabled` are the console switches.
- **Q12 — real client address behind the HTTPS proxy.** The app counts auth failures, and pairing-code attempts,
  per *client address*. That is the TCP peer, except that `X-Real-IP` is used **only when the peer is the
  `app-tls` proxy** (the address(es) `app-tls` resolves to inside the compose network, cached 30 s, plus any
  address or CIDR listed in the env `TRUSTED_PROXY_IPS`, comma separated). From any other peer `X-Real-IP` is
  ignored, so it can't be spoofed from the LAN. An `X-Real-IP` that isn't a valid IP address is ignored too.
  The loopback exemption still looks at the TCP peer only. Result: one phone with a wrong password no longer
  locks every other HTTPS client out.
- **Accepted risk — `PAIR_GLOBAL_LIMIT` (300 attempts/min across all addresses).** An unauthenticated LAN host that
  spreads attempts over ~10 source addresses can hold `/v1/dictate/pair` at `429` for about 60 s for everyone. It
  never touches the password lockout (separate counters), and a code still needs to be guessed, so this is accepted.

- **Pairing code shape (BUG-MAC-1, 11 Nov):** `POST /v1/dictate/pair` trims the code, upper-cases it and accepts any
  Unicode dash (a smart-dash en dash, minus sign...) or none as the separator. Wrong or expired is `401 bad_code`; a
  code already spent is `409 code_used`. Codes live in memory: a server restart drops them (`401 bad_code`).

## Speakers

Design history: [plans/P4-SPEAKERS-PLAN.md](plans/P4-SPEAKERS-PLAN.md).

Who spoke which line of a finished transcript. The step runs after `done` (the transcript is usable at once) in its own
queue and never fails the job. S1 ships the whole backend behind an engine interface; **the real engine (sherpa-onnx, models baked into the image) is
loaded at startup when its models are present; without them the step never runs by itself and `POST …/speakers/run` answers `409 no_engine`**.

```ts
// additive to Job (every Job, also in lists and SSE `job`)
interface Job { /* … */ speakers: {
  status: "none" | "queued" | "running" | "done" | "failed" | "skipped";   // none = never asked / not eligible
  error: string | null;     // failed: the exception class name (never its message); skipped: "off" | "no_engine" | "audio_gone"
  model: string | null; at: string | null; count: number | null;          // engine name, when, speakers found
  hint: { num?: number; min?: number; max?: number; mic_multi?: boolean } | null;
}; }
// additive to Segment: `speaker` stays the CHANNEL ("you" | "others" | null); the keys below are absent until diarized
interface Segment { /* … */ speaker_key?: string;     // "s1", "s2", … or "you" (a call's own side)
                    speaker_name?: string;            // the resolved display name (below)
                    speaker_manual?: boolean; }       // the owner moved this line by hand; a re-run keeps it
interface JobSpeaker {
  key: string; lane: "mono" | "you" | "others"; ordinal: number;   // ordinal: "Speaker N" + colour slot, by first appearance; you = 0
  name: string; label: string | null;                              // label = a rename for this recording only
  person: { id: string; name: string; is_me: boolean } | null;
  match: "auto" | "manual" | null; match_score: number | null;     // cosine at an automatic match
  talk_sec: number; segments: number;                              // kept lines
  can_enrol: boolean;                                              // a voice fingerprint exists and talk_sec >= 20
  enrol_block: null | "short" | "no_fingerprint" | "audio_gone";  // why not: talk_sec < 20; fingerprint gone (Forget all
                                                                   // voices / never measured: Find speakers again); and no audio
  remembered: boolean;                                             // the linked person has a voiceprint from this job
  suggestion: { name: string; quote: string } | null;              // A87: a pending "heard in an introduction" name
}
interface Person { id: string; name: string; is_me: boolean; recognise: boolean; recognise_ha: boolean;
  consent_at: string | null; recordings: number;
  voiceprints: { id: string; seconds: number; source: "job" | "sample"; job_id: string | null; created_at: string }[]; }
```

- **Display name** (one rule for the API, exports, documents, MCP and search): this recording's `label` → the linked
  person's `name` → `You` (key `you`) → `Speaker N` (N = `ordinal`). On calls the owner's side is the fixed speaker `you`;
  the other side is diarized into `Speaker 1…N` (design 78-7 A). With "several people at this mic" (`mic_multi`) the mic
  channel is diarized too and its largest speaker is `you`.
- **When it runs by itself:** an engine is installed, the job is a plain transcription (not `task=translate`, not an A/B run),
  its source is `upload`, `record` or `link` (never `api`, `mcp`, `dictation`, `homeassistant`), `audio_sec` ≥ the
  `speakers_min_sec` setting (60) and the `speakers_auto` setting is on. `POST /api/jobs` takes the optional form fields
  `speakers` (`auto` = run whatever the source/length, `off` = skip: `speakers.status="skipped"`, `error="off"`),
  `num_speakers`, `min_speakers`, `max_speakers`, `mic_multi`; 422 on a bad value. With audio retention 0 the audio is kept
  until the step ran, then deleted.
- **Alignment:** a line takes the speaker whose turns overlap it most (within its own channel); no overlap → the nearest turn
  within 1 s, else no speaker. The raw turns are stored, so a transcript swap (a variant becoming the main one) re-aligns
  without the audio. Manual per-line choices belong to the old lines and are not carried across a swap.
- **Re-run keeps decisions:** new clusters are matched to the old speakers by shared turn time (greedy, ≥ 1 s), so renames,
  manual person links and pending suggestions stay; per-line manual choices stay while their speaker exists.
  **Merges are not kept:** a re-run recomputes the clusters, so two speakers the owner merged come back as two (merge again if the engine still splits them).
- **Retention:** a recording whose speakers step is queued or running is skipped by every audio-retention sweep (startup, settings save, hourly) and by the retention preview; with audio retention 0 the step deletes the audio itself when it ends.

| Method | Path | Body | Returns / errors |
|---|---|---|---|
| GET | `/api/jobs/{id}/speakers` | | `JobSpeaker[]` ordered by `ordinal`; 404 |
| POST | `/api/jobs/{id}/speakers/run` | `{num?, min?, max?, mic_multi?}` (empty = defaults) | 202 `Job`; 404; 409 `not_done` / `audio_gone` / `running` / `no_engine`; 422 `bad_hint` (`num` 1..20, `min` ≤ `max`, `num` not with `min`/`max`) |
| PATCH | `/api/jobs/{id}/speakers/{key}` | `{label?: string\|null, person_id?: string\|null, person_name?: string}` (`person_name` finds or creates the person, links it and clears the label: a typed new name makes a person without a voice, 78-2) | `JobSpeaker` (every line renamed at once); 404 job / speaker / person; 422 empty, > 80 characters |
| POST | `/api/jobs/{id}/speakers/merge` | `{from: string[], into: string}` | `JobSpeaker[]` (lines and turns move, the others are removed, numbering is redone); 404; 422 (`you` can't be merged away, nor into itself) |
| PATCH | `/api/jobs/{id}/segments/{idx}/speaker` | `{key: string\|null}` (`"new"` creates a speaker in the line's channel) | `Segment` with `speaker_manual: true`; 404 |
| POST | `/api/jobs/{id}/speakers/{key}/suggestion/{accept\|dismiss}` | | `JobSpeaker`. **A87:** a name heard in a self-introduction is only *suggested* (`suggestion`), never applied; Use = `accept` = the normal rename (`label`); `dismiss` stops it coming back. 404 `no_suggestion` |
| GET / POST | `/api/people` | `{name, is_me?}` | `Person[]` / 201 `Person`; 409 `name_exists` (names are case-insensitive); at most one `is_me` (setting it moves it) |
| PATCH / DELETE | `/api/people/{id}` | `{name?, is_me?, recognise?, recognise_ha?, consent?}` | `Person` / 204. `recognise*` needs consent (409 `no_consent`; `is_me` counts as its own consent); `consent:false` withdraws it, switches recognition off **and deletes the person's voiceprints**; a rename or delete re-indexes the person's recordings; DELETE removes the person's voiceprints |
| POST | `/api/people/{id}/voiceprints` | `{job_id, key}` (remember a recording's speaker) | 201 `Person`; 404; 409 `no_consent` / `no_voice` (fingerprint forgotten or never measured) / `too_short` (< 10 s of speech) / `already_enrolled` (same recording and voice). |
| POST | `/api/people/{id}/voiceprints/sample` | multipart `file` (a recorded or uploaded voice sample, ≤ 50 MB) | 201 `Person` with a new voiceprint `source: "sample"`, `job_id: null`. Needs consent (checked **before** the upload is read) and ≥ 10 s of *speech* as measured by the engine. The sample is decoded with ffmpeg, embedded and **deleted at once**; it is never a job. 400 not multipart; 404; 409 `no_consent` / `no_engine` / `too_short`; 413; 422 `bad_audio` |
| POST | `/api/people/{id}/match` | | `{matches: {job_id, filename, key, name, talk_sec, score, person: {id, name}\|null}[]}` ("Find in past recordings"): this person's voiceprints against every stored per-recording fingerprint (same model + dim), `score` (cosine) ≥ `voice_match_threshold`, best first, at most 100; speakers already linked to this person are left out. **Suggestions only, nothing is renamed**: the owner applies one with `PATCH /api/jobs/{id}/speakers/{key} {person_id}`. 404; 409 `no_consent` / `no_voiceprint` |
| GET | `/api/jobs/{id}/speakers/{key}/clip` | | `audio/mpeg` (mp3, 48 kbit/s mono), the speaker's longest turn, cut from the stored audio, at most 8 s (a call's "others" side from the right channel, "you" from the left). `Cache-Control: no-store`. 404 speaker / `audio_gone` |
| GET | `/api/people/{id}/voiceprints/{vid}/clip` | | the same clip for the recording a `source: "job"` voiceprint came from. 404 voiceprint / `no_source` (a sample, or the recording is gone) / `audio_gone` |
| DELETE | `/api/people/{id}/voiceprints/{vid}` | | 204; 404 |
| POST | `/api/voices/forget` | `{confirm: true}` (only the JSON literal `true`) | `{voiceprints: n, centroids: n}`: every voiceprint **and** every per-recording fingerprint is deleted; names stay on recordings. 400 without `confirm` |

**Overlap split (P4 follow-up, docs/plans/P4-OVERLAP-SPLIT-PLAN.md):** Find speakers (automatic, Re-run) and a variant swap cut a
line in two where the diarization shows a speaker change inside it: pieces are ordinary `Segment`s (`idx` is renumbered 0..n-1, so a
saved `idx` is only stable until the next Find speakers; `segment_edits` and vocabulary candidates are renumbered with it; the
search index is rebuilt; a stored clean-up copy goes `stale` with reason `transcript`). A piece shorter than 1 s stays in the
neighbour's line; edited, hand-moved (`speaker_manual`), hidden and a call's `you` lines are never cut. A re-run joins unedited pieces
back first. No new field in the API.

- Every write above also refuses a cross-site browser request (`check_origin`, 403). Read routes do not.
- **Settings:** `speakers_auto` (bool, default true), `speakers_min_sec` (int, default 60); read-only `voice_match_threshold`
  (cosine, 0.65) and `speakers_engine` (bool: an engine is installed; the web offers Find speakers on `skipped`/`no_engine` jobs when true).
- **SSE:** `job` carries `speakers`; `segments` is re-sent after a speaker change; new `change` topic **`people`** (refetch
  `GET /api/people`) fires on any write to the people or voiceprint tables.
- **Exports / documents / MCP:** the resolved name replaces `You` / `Others` (`Sara: …` in txt at each change, `[MM:SS] Sara: …`,
  srt/vtt cue prefix, document lines); json adds `speaker_key`, `speaker_name` and `speakers_list`. The documents prompt rule gained:
  "Lines may instead carry a person's name or `Speaker 2:` … attribute statements, decisions and action-item owners to that name; `You`
  is still the owner." A recording without speakers is unchanged. **No MCP tool and no other response returns a voice vector.**
- **Search:** `segments_fts.speaker` (and a search hit's `speaker`) holds the display name on a diarized recording, else the
  channel as before; every speaker change re-indexes the recording (word index, and the meaning paragraphs, which also
  break at a speaker change).
- **Privacy:** voiceprints (and a recording's fingerprint) are biometric: opt-in per person with a consent tick, local only, never in any
  API/export/MCP/SSE/log output, deleted with their person, by `forget`, and (fingerprints) with their recording. **Clear all history keeps
  people and voiceprints** (owner 10 Nov, answer 12); only Forget all voices removes them. Speaker identity never authorises anything.
- **Migration:** additive and reversible: new tables `people`, `voiceprints`, `speaker_turns`, `job_speakers`; new columns `jobs.speakers_*`,
  `segments.speaker_key` / `speaker_manual`. An older build ignores them.
- **Not in S1:** the real engine (ONNX, after S0), (S4 added samples, match and clips; the engine interface gained `embed(pcm) -> Embedding`, which the real engine must implement), the text-model
  part of A87 (S4b writes the suggestion with `set_suggestion`), call echo (S5), Home Assistant (S6), word timestamps (S1b).

## Notes and collaboration

Design history: [plans/P9-NOTES-PLAN.md](plans/P9-NOTES-PLAN.md), [plans/P9-BUILD-PLAN.md](plans/P9-BUILD-PLAN.md).

A **note** is the owner's own text, optionally attached to one or more recordings (**parts**). Owner answers (10 and 13 Nov):
one auto note per finished console recording (switch, no backfill); notes without audio; 20 versions; Trash 30 days; a
note and its summary, chats and email survive the recording's deletion; Share = export (no links); chat saved as
threads. Placeholders only: `<note-id>`, `<job-id>`, `<chat-id>`.

**Rules for every route below:** under `/api`, behind the access password; every write refuses a cross-site browser
request (`check_origin`, 403); errors are `{error, code, detail}`; the SSE `change` topic **`notes`** (refetch) fires after
each committed write to a notes table (names only, #69 rules); logs carry ids, lengths, timings and status codes only —
never note text, transcript, questions or answers. Nothing here is on `/v1` or MCP except the two Mac routes at the end
(scope `v1`: a `wak_` key can append and undo, never read).

### Types

Shapes used by the notes routes.

```ts
interface Folder { id: string; name: string; system: "personal"|"meetings"|"videos"|null; position: number; count: number; }

// One recording of a note (a "part"). Order = note_sources.position (time added); `n` is its 1-based place in that
// order and renumbers when a part goes. A part is the recording, so `#/job/{id}` is its page.
interface NotePart { id: string /* job id */; n: number; filename: string; created_at: string; audio_sec: number | null;
  status: JobStatus; progress: number; audio_available: boolean; speakers: number | null; }

interface NoteListItem { id: string; title: string; folder_id: string; pinned: boolean;
  origin: "manual"|"job"|"mac"|"linux"|"calendar";
  preview: string;                        // first ~160 chars of the body, else of the summary purpose, else ""
  created_at: string; updated_at: string; lang: "ar"|"en"|null;   // the FIRST part's language (#82-4), or detected from the body
  jobs: NotePart[];                       // [] = a note without a recording; 2+ = a note with parts (#82-3)
  total_sec: number | null;               // sum of the parts' audio_sec (null when none known)
  summary: "none"|"running"|"done"|"failed"|"stale";   // state of the `auto` row only
  recording_deleted_at: string|null;      // the last part's recording was deleted; the note stays because it has the owner's text
  part_deleted_at: string|null;           // a part's recording was deleted while others remain (#82-5 quiet line); NOT set by "Remove from note"
  deleted_at: string|null; }              // Trash
interface NoteMark { job_id: string; t: number; note: string; }
interface Note extends NoteListItem { body: string; marks: NoteMark[];     // marks of every part, part order then t
  summary_detail: NoteSummary|null; email: NoteEmail|null; versions: number;
  ai_draft: boolean;                      // auto notes (#84): true = `body` is exactly the unedited AI draft; any owner edit or version restore sets it false
  draft: NoteDraft|null;                  // the last draft run, null = never run
  owner_voice: "found"|"no_me"|"not_diarized"|"not_matched"|"too_little"; }   // can the owner's own lines be told? (why not = the fix to show)
interface NoteDraft extends AiMeta { status: "running"|"done"|"failed"; mode: "full"|"todos"|null;   // full = an empty body got both sections; todos = only "My to-dos" was appended; null until the first run ends
  counts: { notes: number; todos: number };   // lines written (never the text: it is in `Note.body`)
  error: { code: "bad_draft"|"bad_structure"|"nothing_said"|"not_empty"|"model_error"|"model_load_error"; detail: string }|null;
  finished_at: string|null;                  // equals Note.updated_at until the owner edits after the draft (the append badge)
  progress: null; }                          // reserved: no per-window progress for drafts yet

interface AiMeta { model: string|null; engine: "local"|"builtin"|"cloud"|null; cloud: boolean; provider: string|null;
  created_at: string; flags: ("numbers_unchecked"|"owner_dropped"|"cite_dropped"|"truncated"|"uncited")[]; }

type StaleReason = "notes" | "transcript" | "part_added" | "part_removed";   // why a summary is out of date (#82-4)
interface NoteSummary extends AiMeta {
  lang: "auto"|"en";                      // "auto" = the first part's / the note's language; "en" = English. One row per lang, both kept (owner Q1)
  status: "running"|"done"|"failed"; stale: boolean; stale_reasons: StaleReason[];   // [] unless stale
  inputs: { notes: boolean; marks: number; parts: number; audio_sec: number };      // "from your notes, 3 marks and 2 parts (24 min)"
  progress: { step: string; done: number; total: number }|null;
  error: { code: string; detail: string }|null;            // on failed; the previous good summary stays in the other fields
  purpose: string; subjects: string[]; outcomes: string[];
  next_steps: { text: string; owner: string|null; t: number|null; job_id: string|null }[];
  discussion: { text: string; t: number|null; job_id: string|null }[]; }
  // `t` + `job_id` = a part-qualified time ref: the UI shows `P{n} MM:SS` when the note has 2+ parts and links
  // `#/job/{job_id}?t={t}`; a job_id no longer in note.jobs is shown as a grey "part removed" chip. t null = no ref.
  // Unnamed speakers of part 2+ read "Speaker 3 (part 2)" inside the text.
interface NoteEmail extends AiMeta { status: "running"|"done"|"failed"; subject: string; body: string;
  tone: "formal"|"casual"; mailto: string|null; gmail_url: string|null;
  error?: {code: string; detail: string}|null; }   // set when failed: `detail` is one sentence ('bad_email', 'bad_structure', 'model_error', 'model_load_error')   // null when over 1 800 chars (Copy only)

interface ChatCitation { n: number; kind: "notes"|"transcript"|"summary"; note_id: string; job_id: string|null; t: number|null; quote: string; }
  // part-qualified like a summary ref: job_id + t → `P2 00:15`, opens that part at that time
interface ChatMessage extends AiMeta { id: string; role: "user"|"assistant"; text: string; status: "running"|"done"|"failed";
  citations: ChatCitation[]; error: { code: string; detail: string }|null; }
interface ChatItem { id: string; note_id: string|null; folder_id: string|null; title: string; updated_at: string; message_count: number; }
interface Chat extends ChatItem { messages: ChatMessage[]; }   // oldest first
  // scope: note_id set = chat about one note (79-16a) · folder_id set = a folder · both null = all notes (79-16b)
  // "I couldn't find that" = status "done", citations [], never a failure.

interface Consent { acknowledged_at: string|null; version: 1; text: { en: string; ar: string }; }   // 79-8 wording verbatim
// Job (existing type) gains, on every list and detail answer (not on SSE `job` events; refetch on topic `notes`):
//   note: { id: string; title: string; part: number; parts: number; in_trash: boolean } | null   // part = this recording's n, parts = how many the note has
// Trash keeps the parts: a trashed note's recordings keep `Job.note` (with `in_trash: true`); they are not offered "Add to notes".
// The Job answers fill `note` from ONE joined query over `note_sources` + `notes` (never one query per job).
// Settings gains `notes_auto_create: boolean` (default true). History: POST /api/history/clear gains
// `include_notes: boolean` (StrictBool, default false) and GET /api/history/summary gains `notes: number` (79-11).
```

### Folders

Routes for note folders.

| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/api/notes/folders` | | `Folder[]` (seeded `personal`, `meetings`, `videos` first; `count` excludes Trash) |
| POST | `/api/notes/folders` | `{name}` (1–60, unique case-insensitive) | `Folder` 201; 409 `name_taken`; 422 |
| PATCH | `/api/notes/folders/{id}` | `{name?, position?}` | `Folder`; 404 `folder_not_found`; 409 `name_taken`. `position` = the folder's new 0-based index in the whole folder order (system folders move too; the others shift, one transaction; past the end = last) |
| DELETE | `/api/notes/folders/{id}` | `?move_to=<folder-id>` | 204; 409 `folder_not_empty` without `move_to`; 409 `system_folder` (the 3 seeded can be renamed, not deleted) |

### Notes

Routes for notes.

| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/api/notes` | `folder`, `q` (title/body words), `pinned=1`, `trash=1`, `limit` (1–100, default 50), `cursor` | `{items: NoteListItem[], next_cursor: string\|null}` — pinned first, then `updated_at` desc |
| POST | `/api/notes` | `{title?, body?, folder_id?, job_id?}` — title ≤ 200 (default "Untitled note" / the recording's title stem), body ≤ 200 000, folder default Personal (`job_id` of a link → Videos, else Meetings). `job_id` = **Add to notes** | `Note` 201; 404 `job_not_found`; 409 `job_has_note` (`{note_id, in_trash}` in the body); 413 `too_long` |
| GET | `/api/notes/{id}` | | `Note`; 404 `note_not_found` (a Trashed note is readable) |
| PATCH | `/api/notes/{id}` | `{title?, body?, folder_id?, pinned?, base_updated_at?}` | `Note`. A body change stores a version (coalesced: one per 2 min of typing; 20 kept) and refreshes the search index. `base_updated_at` ≠ the stored `updated_at` → 409 `edited_elsewhere` (body `{note: Note}` = theirs). Also: 422 `invalid` (empty title, wrong types), 413 `too_long` (title > 200, body > 200 000), 404 `folder_not_found` (unknown `folder_id`), 409 `note_in_trash` |
| DELETE | `/api/notes/{id}` | `?forever=1` | 204. Default = Trash (30 days, then purged by the daily sweep); `forever` purges now. The recordings are **never** deleted |
| POST | `/api/notes/{id}/restore` | | `Note` (from Trash); 409 `not_in_trash` |
| POST | `/api/notes/trash/empty` | | `{deleted: number}` |
| GET | `/api/notes/{id}/versions` | | `{n, title, chars, created_at, label: "ai_draft"\|"ai_todos"\|null}[]` newest first (≤ 20); `label` marks a version written by the AI draft (the whole draft / the appended "My to-dos") |
| GET | `/api/notes/{id}/versions/{n}` | | `{n, title, body, created_at}` (read-only preview, "Viewing the version from …"); 404 `version_not_found` |
| POST | `/api/notes/{id}/versions/{n}/restore` | optional `{base_updated_at}` | `Note` (the restore itself saves a version); 404 `version_not_found`; 409 `edited_elsewhere` (+ `note`) when `base_updated_at` is given and is not the note's current `updated_at`, as PATCH (the web always sends it). `owner_voice` in this and other non-page responses (PATCH, appends) is the last computed value; `GET /api/notes/{id}` recomputes it |

**Trashed notes are read-only.** `PATCH`, summary, chat, email, export, remove-part (`DELETE /api/notes/{id}/jobs/{job_id}`) on a note in Trash answer 409 `note_in_trash`; only restore and delete-forever are allowed. (The Mac append never targets a trashed note: it always writes to the Inbox note and creates a new one when the Inbox is in Trash.) The auto-create hook skips a job whose note is in Trash (it neither attaches nor makes a new note).

**Reserved path words:** `folders`, `search`, `trash`, `chats` are never note ids (ids are ULIDs); the routes with these words match first. `cursor` values are opaque strings (the client never parses them).

### Parts — notes with several recordings

A recording belongs to **one** note (`note_sources.job_id` is unique). Parts are added only by starting a job **into** a
note (`note_id`, below) or by **Add to notes** on an existing recording (`POST /api/notes {job_id}`, a new note). There is
no re-attach route: a part removed from a note stays in History without a note and is offered "Add to notes" (#82-5).

- **`note_id` on job creation** — optional on `POST /api/jobs` (multipart field; Record **and** Upload, `source` `record` | `upload`),
  and `POST /api/jobs/from-url` (JSON field; a link). **`POST /api/live/sessions` takes no `note_id`**: Live creates no job; the final recording is uploaded with `POST /api/jobs` (`source: "record"`), which carries it. In the same
  transaction as the job: `note_sources(note_id, job_id, position = max + 1)`. The auto-create hook skips a job that already
  has a `note_sources` row. Errors, **no job is created**: 404 `note_not_found`, 409 `note_in_trash` — the web retries the
  request without `note_id` (Live: the final upload) and shows "The note was deleted — this recording got its own note." (#82-2).
  Attaching a part clears the note's `recording_deleted_at` and `part_deleted_at`.
- `DELETE /api/notes/{id}/jobs/{job_id}` = **Remove from this note**. → `Note` 200 (the part leaves `jobs`, the others
  renumber, the summary becomes stale with reason `part_removed`); 404 `part_not_found`. If it was the last part: an
  untouched auto note (origin `job`, empty body) is deleted with it → **204**; any other note stays with `recording_deleted_at`
  set. The recording, its transcript and audio are untouched; `Job.note` becomes null.
  The job is remembered (`note_part_removed`) so the auto-create hook never gives it a note later; "Add to notes" still can.
- **Deleting a recording** (History delete, the retention sweep, Clear all history) removes its part the same way (mechanism below): the others renumber, `part_deleted_at` is
  set (the quiet "a part was deleted 12 Nov" line), the summary goes stale with `part_removed`; the last part gone follows the
  rule above (`recording_deleted_at`). Audio retention changes nothing but `NotePart.audio_available`.
- **Summary / chat input** = one transcript with `--- part 2 (<date>) ---` separators; citations keep the part's `job_id`.
  A note's language is its first part's (`lang`), also for a later Arabic part in an English note (#82-4).
- **Speakers (#82-7):** found per part (P4). A remembered voice is named in every part; an unnamed one of part 2+ is
  `Speaker 3 (part 2)` in the summary and chats. Nothing is merged across parts.
- **Marks (#82-9):** `Note.marks` carries `job_id`, so the editor groups them `Part 1 · date` / `Part 2 · date`.
- **Export (79-7):** the transcript section gets a `Part n · <date>` heading per part, same order.

### Consent

Routes for recording consent.

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/consent` | | `Consent` |
| POST | `/api/consent` | `{acknowledged: true, client?: "console"\|"mac"\|"linux"}` | `Consent`; idempotent (keeps the first `acknowledged_at`) |
| DELETE | `/api/consent` | | `Consent` with `acknowledged_at: null` (Settings → Recording notice → Show it again) |

Shown once ever, for console call audio and Live only, never dictation. "Continuing" a note (82-2 chip) shows no new
dialog; the web only changes the line under Record (#82-8). **Not enforced server-side**: the console shows it, recording works without it. Stored as setting `recording_consent` `{acknowledged_at, version: 1}`.

### AI summary

Routes for AI summaries of notes.

| Method | Path | Body / query | Returns |
|---|---|---|---|
| POST | `/api/notes/{id}/summary` | `{lang?: "auto"\|"en"}` (default `auto`) | `NoteSummary` **202** `running`. Replaces that language's row only after the new one passes its checks |
| GET | `/api/notes/{id}/summary` | `?lang=auto\|en` | `NoteSummary` (poll 1 s while running; the `notes` topic fires on finish); 404 `no_summary` |
| GET | `/api/notes/draft-past` | | `PastDrafts` preview: what the backfill below would do now, nothing is written plus `count` (= `queued`, what a POST would queue, counted even while `blocked`), `blocked: null\|"no_text_model"\|"cloud_off"`, `running: {done, total}\|null` (the current backfill run's queue: `done` = finished items, refused ones included) and `last: {drafted, todos_only, skipped_by_reason}\|null` (the last finished run, in memory: gone after a restart; `todos_only` = drafts that only appended My to-dos; `no_owner_voice_<reason>` keys appear as the bare `reason`, a draft that failed as its `error.code`). A `notes` change event (no origin) fires after each finished item (`queued` counts a recording as draftable when it has a speaker linked to the owner or a You lane and no draft row; the real run also applies the 200-character rule) |
| POST | `/api/notes/draft-past` | | `PastDrafts` **202**. One-time backfill of auto notes for OLD recordings (owner 16 Nov), idempotent. For every finished console recording (record, upload, link; never dictation, API, MCP, Home Assistant, a variant) that has speakers: (1) makes the missing auto note (Meetings / Videos, like a new recording; honours `notes_auto_create`; a trashed note or a recording removed from its note is skipped); (2) re-matches speakers to the person marked This is me from the **stored fingerprints, no audio** (same model + dim, cosine >= 0.65; only while the owner's person has `recognise` on; a call's You lane counts as the owner already; a speaker the owner set by hand, or linked to someone else, is never touched; a job that already has an owner speaker is skipped; recorded as `match: auto` + `match_score`, like a speakers run); (3) queues the drafts, **one at a time** after the live runs (never more than the 2 note AI runs app-wide), skipping notes that already have a draft row. A text model that is not ready, or a cloud model while Cloud allowed is off, queues nothing (the notes and matches still happen). A speaker the owner unlinked by hand (`PATCH …/speakers/{key}` `person_id: null`) is stored as `match: manual` with no person and never re-matched. Runs even when `notes_auto_draft` is off (it is the owner's explicit action). Progress: the usual `notes` topic events (and `people`/`segments` for the re-matched speakers). |
| POST | `/api/notes/{id}/draft` | | `NoteDraft` **202** `running` (auto notes, #84). The model reads only the **owner's own lines** (the person marked This is me with a real voice match, >= 65 % or a manual This is me; or the You lane of a call, with or without diarization; the "Maybe" band never counts) plus the line before each as context. **Empty `body`**: writes `## What I said` / `## ما قلته` (`- text [mm:ss]`) and `## My to-dos` / `## مهامي` (`- [ ] text [mm:ss]`, the editor's checklist) in the note's language, sets `ai_draft: true` and saves a forced version labelled `ai_draft`. **Body with the owner's text (or part 2)**: appends only the `## My to-dos` block after a blank line (`ai_draft` stays false; forced version labelled `ai_todos`; to-dos already in the body verbatim are skipped); the owner's text is never rewritten. Nothing is ever overwritten: the body is re-checked when the run ends and a note that changed meanwhile is left alone (`error.code` `not_empty`). Items whose ref is not within 5 s of one of the owner's lines are dropped (`flags` `cite_dropped`); an echo or wrong language is `bad_draft`; no items left is `nothing_said`. Undo = `PATCH {body: "", base_updated_at}` for a full draft, restore the previous version for an append. Errors: 409 `no_text_model` · `cloud_off` · `running` · `note_in_trash` · `not_empty` (the body is already an unedited AI draft) · `no_owner_voice` (+ top-level `reason`: `no_me` \| `not_diarized` \| `not_matched` \| `too_little`, the values of `Note.owner_voice`); 404 `note_not_found`; 429 `busy` (shares the 2 note AI runs). The `notes` topic fires on finish. While `ai_draft` is true the body is **not the owner's notes for the AI**: the summary, its stale check and the note chat read it as empty (the summary reads "from the transcript" and goes stale, reason `notes`, once the owner edits). Search, export and preview show the text as is. An unedited drafted auto note goes with its last recording like an untouched empty one (an edited or appended one stays) |
| DELETE | `/api/notes/{id}/summary` | `?lang=` | 204; cancels a running one (the previous good summary stays); nothing running → 409 `not_running` (never deletes a finished summary) |

- **Write summary on a recording without a note** (Q5): the web first `POST /api/notes {job_id}` (Meetings), then writes. One summary per **note**.
- **Both languages are kept** (Q1): one row per `lang`; switching back is free. `GET /api/notes/{id}` returns the `auto` row as `summary_detail`.
- **Out of date** (`stale: true`, never regenerated automatically): the stored input fingerprint differs; `stale_reasons` lists
  why: `notes` (body or marks edited), `transcript` (a line edit or re-run), `part_added`, `part_removed`.
- Errors: 409 `no_text_model` · 409 `cloud_off` (a Cloud text model while the "cloud allowed" setting is off) · 409 `running`
  · 422 `empty_note` (no body, marks or transcript) · 413 `too_long` (> 60 map parts) · 429 `busy` (2 note AI runs app-wide).
  A failed run is `status: "failed"` with `error.code` (`bad_summary`, `bad_structure`, `model_error`, `model_load_error` (LM Studio refused to load the model), `cancelled`).
- Runs under `gpu_share.for_text(task="notes-summary")`; every answer carries `cloud` / `provider`.

### Chat (saved threads)

Routes for saved chat threads over notes.

| Method | Path | Body / query | Returns |
|---|---|---|---|
| GET | `/api/notes/chats` | exactly one of `note_id=<id>` · `folder=<id>` · `all=1` (all=1 = every workspace chat: all-notes and folder chats) | `ChatItem[]` newest first |
| POST | `/api/notes/chats` | `{note_id?}` or `{folder_id?}` or `{}` (all notes) | `Chat` 201 (empty); 404 `note_not_found` / `folder_not_found` |
| GET | `/api/notes/chats/{chat_id}` | | `Chat`; 404 `chat_not_found` |
| DELETE | `/api/notes/chats/{chat_id}` | | 204 |
| POST | `/api/notes/chats/{chat_id}/messages` | `{text}` (1–500) | `Chat` **202** with the user message and a `running` assistant message; poll `GET` / the `notes` topic |

- **50 chats kept per note and 50 for the workspace** (Q4; folder scopes count with the workspace): creating the 51st deletes the oldest by `updated_at`. Deleting a note deletes its chats.
- Follow-ups send the last 6 turns. Answers use only the note's own text, summary and transcript (workspace scope: the top notes found by search; a folder scope never cites another folder; Trash excluded) and cite `[n]`. Nothing found = "I couldn't find that", `status: "done"`, no citations.
- Errors on POST messages: 409 `no_text_model` / `cloud_off` / `running` (one answer at a time per chat), 422 `too_long`, 429 `busy`. `task="notes-ask"`.
  Creating a chat on a trashed note (and asking in one) answers 409 `note_in_trash`; reading and **deleting** a chat there is allowed (deleting a chat does not edit the note). A failed answer is a `ChatMessage` with `status: "failed"` and `error.code` `bad_answer` (the checks refused it, e.g. an echoed marker) · `bad_structure` (not the expected JSON) · `model_error` (the model failed, was switched mid-run, or the run was cancelled) · `model_load_error` (LM Studio refused to load the model, e.g. not enough memory). Only a `[n]` marker present in the answer text becomes a citation; a marker for a passage that was not sent is removed and flagged `cite_dropped`. The 51st chat of a scope also stops an answer still being written in the chat it drops.

### Search

`POST /api/notes/search` `{q, mode?: "words"|"meaning", folder?, limit?: 1–50 (20), cursor?}` →
`{items: {note: NoteListItem, hits: {kind: "title"|"body"|"summary"|"transcript", snippet: string /* HTML-escaped text with <mark> around the match, as POST /api/search */, job_id: string|null, t: number|null}[]}[], next_cursor}`.
≤ 3 hits per note, newest first, Trash excluded. `transcript` hits come from the note's parts (`job_id` + `t` → `P2 00:15`, 82-4).
`ChatCitation.quote`, summary text and chat text are **plain text** (the web escapes them). `meaning` mode uses the existing transcript embeddings (note text is not embedded); 409 `index_off` when the index is off. 422 on an empty `q`.

### Email and export

Routes for emailing and exporting notes.

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/api/notes/{id}/email` | `{tone?: "formal"\|"casual", to?: string[]}` | `NoteEmail` **202**; same 409 / 413 / 422 / 429 as the summary. `to` is only what the owner typed; the model never invents recipients. `to` is only checked: the server's links (`Note.email`, PATCH) are built without it. `to` ≤ 20 entries, each ≤ 254 chars, one plain address (no CR / LF / comma / semicolon / `<>`); otherwise 422 `bad_recipient`. `mailto` / `gmail_url` are built server-side with every part percent-encoded (`to`, subject, body); `gmail_url` is always `https://mail.google.com/mail/?view=cm&fs=1&…` (fixed host) |
| PATCH | `/api/notes/{id}/email` | `{subject?, body?}` | `NoteEmail` (the owner's edits; `mailto` / `gmail_url` rebuilt, null over 1 800 chars) |
| POST | `/api/notes/{id}/export` | `{format: "html"\|"pdf"\|"md", parts: ("notes"\|"summary"\|"transcript"\|"timestamps")[], save_copy?: bool}` | the file (`Content-Disposition`); `save_copy` also writes under `OUTPUT_DIR` only. Never audio. 502 `pdf_failed` leaves html / md working; 422 `no_part` on an empty `parts`. File name `<title slug>-<YYYY-MM-DD>.<ext>`: control characters, `/ \ : * ? " < > |` removed, ≤ 100 chars; `Content-Disposition: attachment; filename="<ascii>"; filename*=UTF-8''<percent-encoded>` (never raw user text in the header); `X-Content-Type-Options: nosniff`; html is escaped, self-contained and makes no network request; pdf renders offline; output > 25 MB → 413 `too_long` |
| | | | An Arabic `summary` (`summary_lang: "auto"` and the stored summary is mostly Arabic) gets Arabic fixed headings (the console's words, all formats) and the html / pdf is `lang="ar" dir="rtl"` |

- `to` is session-only: it is checked and used for that answer's links, never stored (PATCH has no `to`). Clients may build the `mailto` / Gmail links themselves from what is on screen with the same rules (every part percent-encoded, the fixed Gmail host, none over 1 800 chars); the console does (F5).
- The subject is one line: CR / LF are removed from it in both links.

### Mac (scope `v1`; web does not call these)

Routes used by the macOS app.

- Gate: from loopback (the Mac app on the same machine) the routes use the same gate as `/v1` today; from the LAN a paired `wak_` key is required even in open mode. Errors use the OpenAI-style shape like the rest of `/v1` (`{"error": {"message", "type", "code"}}`).
- When the app is opened to the LAN (`APP_BIND=0.0.0.0`) the Docker gateway is no longer trusted as local, so the Mac app on that machine must be paired too. A bare "add to my notes" (no content) is answered `refused` / `no_content` ("What should I add to your notes?"); nothing is saved. Unknown JSON keys in the append body are ignored; a body over 1 MB is 413 `too_long`.
- `POST /v1/notes/append` `{text, dictation_id?}` → `{note_id, entry_id, title, folder, entries}`: appends `**HH:MM** text` to the one **Inbox** note in Personal (created on first use, after it was deleted, or when it is in Trash: a new Inbox note is created). `text` ≥ 1 char; the note body cap (200 000) applies: 413 `too_long`. `dictation_id` is idempotent as in the dictation history (the same id appends once and returns the same entry).
- `DELETE /v1/notes/append/{entry_id}` → 204 (Undo, 8 s on the card): only entries created by the same key; "unedited" = the note body still ends with the appended text, else 409 `edited`; 404 with code `entry_not_found` for an unknown entry or another key's (a 404 **without** that code means the route is missing: an older server).
- The Mac treats a 404 on either route as an older server (79-15 "older server" pill, Q7); its menu item is always enabled.
- Assistant: new intent `note_add`; `ask` gains scope `notes` (plan §5). A `done` `note_add` reply carries `note: {note_id, entry_id, title, folder, entries}` (the same fields as the append answer) so the #75 card can show "Added to your Inbox note · Inbox · Personal · N entries" with Undo (the same `DELETE /v1/notes/append/{entry_id}`) · Open Note · Done. An older server answers the intent as unknown; the Mac detects it from `GET /api/health` → `features.notes` (absent or false = older server), not from the error text.

### Limits and error codes

Title 200 · body 200 000 · folder name 1–60 · versions 20 · Trash 30 days · chat message 500 · chats 50 per note / 50 workspace ·
summary 60 map parts · note AI runs 2 app-wide · mailto 1 800 chars · list limit ≤ 100 · search limit ≤ 50. Codes:
`note_not_found` `folder_not_found` `job_not_found` `part_not_found` `chat_not_found` `version_not_found` `no_summary`
`name_taken` `folder_not_empty` `system_folder` `job_has_note` `note_in_trash` `not_in_trash` `edited_elsewhere` `edited`
`no_text_model` `cloud_off` `running` `not_running` `busy` `empty_note` `too_long` `index_off` `pdf_failed` `invalid` `invalid_name` `bad_recipient` `no_part` `empty_query` `no_email` `not_empty` `no_owner_voice`.

### Storage, settings, migration

Database tables, settings and migration for notes.

- New tables only (`note_folders`, `notes`, `note_sources` (ordered parts), `note_versions`, `note_ai` (PK `note_id, kind, lang`), `note_chats`, `note_chat_messages`, `notes_fts`); no change to `jobs` / `segments`. `CREATE … IF NOT EXISTS`, seeds `INSERT OR IGNORE`. Back up `/data/app.db` once before the first deploy (`app.db.bak-pre-p9`); rollback = the previous image.
- Triggers (one mechanism, no hook in app code): the three delete paths are `JobStore.delete` (`jobs.py`, used by History delete and the retention sweep through `JobService.delete`) and the batch `DELETE FROM jobs` in `history.py` (Clear all). All end in `DELETE FROM jobs`, and `db.py` runs `PRAGMA foreign_keys=ON` with `ON DELETE CASCADE` children, so `note_sources` rows cascade. `AFTER DELETE ON note_sources` runs for every cascade and for Remove-from-note; its job-gone branch is `WHEN NOT EXISTS (SELECT 1 FROM jobs WHERE id = OLD.job_id)` (sets `part_deleted_at`, or when no part is left applies the last-part rule below); the Remove-from-note branch (job still exists) never sets `part_deleted_at`. Last part gone: an untouched auto note (origin `job`, empty body) is deleted, else `recording_deleted_at`. `AFTER DELETE ON notes` removes the index row. Backend test: all three paths, plus the cascade ordering of the trigger on SQLite.
- Settings: `notes_auto_create`; `notes_auto_draft: boolean` (default **true**, owner 16 Nov; strict boolean, null is 422): after a recording's speakers step ends (or, when none will run, when the job finishes) the app drafts the note once, only if the owner's voice is found, the text model is ready (a cloud model only while Cloud allowed is on) and the note has no draft row yet (a re-run or a later part never re-drafts; refusals are silent). `note_ai` gains kind `draft` (lang `''`); `notes` gains `ai_draft INTEGER NOT NULL DEFAULT 0` and `note_versions` gains `label TEXT` (both added in place on an older database; inert on rollback). Clear all history keeps notes unless `include_notes` is true (then notes, non-seeded folders, versions, AI rows, chats, index).
- Past recordings (owner 16 Nov): `POST /api/notes` with a `job_id` runs the same one auto-draft attempt as a new recording (the response already carries `draft`). When the owner marks This is me (`PATCH /api/people/{id}` `is_me: true`) or saves a voice for that person (`POST /people/{id}/voiceprints`, `/voiceprints/sample`), the past speakers are re-matched by fingerprint in the background and the newly matched recordings get their note and draft, the draft only with `notes_auto_draft` on and for at most 10 recordings per click (newest first, `skipped_by_reason.over_cap`; the backfill POST, uncapped, does the rest). A queued draft that finds the 2 runs busy for 10 minutes is dropped.
- `PastDrafts` = `{ notes_created: number; matched: number; queued: number; skipped_by_reason: { [reason: string]: number } }`; reasons: `already_drafted` · `already_queued` · `note_in_trash` · `removed_from_note` · `auto_create_off` · `no_text_model` · `cloud_off` · `no_owner_voice_<reason>` (`no_me` \| `not_diarized` \| `not_matched` \| `too_little`) · `no_owner_voice` (preview only).

## Meetings, calendars and action items

Design history: [plans/P5-MEETINGS-PLAN.md](plans/P5-MEETINGS-PLAN.md).

Owner answers (10 Nov) applied: meeting jobs follow **normal routing, cloud included** (no `meeting_cloud_allowed` setting); ICS accounts are `internet` or `home` (LAN addresses only for links the owner adds as home-network); attendee emails are stored locally for matching and **documents and exports show names only**; consent is P9's `GET/POST /api/consent` (no P5 setting); calendar poll is a constant 15 min (no setting). All routes are behind the access password; every write also passes the cross-site check (`check_origin`, 403). Errors use `{error, detail, code}`. Placeholders only below: `owner@example.com`, `https://calendar.example.com/…`, `Alex Example`.

Built now: upload additions, meetings, attendees, action items (S2), calendars (S3) and transcript-file names (S7). **Planned, not built:** Microsoft and Google OAuth (S8, S9), remote meetings (S8, S9).

### Types

Shapes used by the meetings routes.

```ts
type Platform = "meet" | "teams" | "zoom" | "webex" | "facetime" | "other";
interface Attendee { id: string; name: string; email: string | null; is_self: boolean; is_organizer: boolean;
  invited: boolean; response: "accepted"|"tentative"|"declined"|"none"|null; attended: boolean | null;
  attended_sec: number | null; source: "calendar"|"apple"|"platform"|"manual";
  speaker_key: string | null; talk_sec: number | null; }
interface Meeting { id: string; job_id: string; title: string | null; starts_at: string | null; ends_at: string | null;
  platform: Platform | null; detected_app: string | null; match: "manual"|"client"|"auto"|"suggested"|null;
  event: { account_id: string; uid: string } | null; attendees: Attendee[];
  imported: { attendance?: string; transcript?: string; recording?: string };
  candidates?: CalendarEvent[]; }                      // only when match = "suggested"
interface ActionItem { id: string; job_id: string; meeting_id: string | null; text: string; assignee_id: string | null;
  assignee_name: string | null; status: "open" | "done"; due: string | null; t_sec: number | null;
  origin: "manual"|"document"|"notes"; position: number; created_at: string; updated_at: string; done_at: string | null; }
interface CalendarAccount { id: string; kind: "ics"|"google"|"microsoft"; network: "internet"|"home"; label: string;
  account_hint: string; status: "ok"|"syncing"|"reauth"|"error"; last_sync: string | null; last_error: string | null;
  scopes: string[]; }
interface CalendarEvent { account_id: string; uid: string; starts_at: string; ends_at: string; title: string;
  platform: Platform | null; has_conference: boolean; all_day: boolean; attendees: { name: string; email: string | null }[]; }
// Job (additive, detail and list rows)
source: … | "meeting";  recorded_at: string | null;
meeting: { id: string; title: string | null; platform: Platform | null; attendees: number; open_action_items: number } | null
```

`meeting` on a Job is the summary only (History shows both counts, #80-14); the full `Meeting` is `GET /api/jobs/{id}/meeting`. `recorded_at` was already stored; it is now returned. SSE `job` events do not carry `meeting` (like `note`): refetch on the `meetings` change topic.

### Upload (`POST /api/jobs`, additive)

Upload fields added for meetings.

| Field | Value | Rule |
|---|---|---|
| `source` | `meeting` (new) | joins History's `source` filter; meeting jobs run like `record` (cloud workers allowed, Auto language limited to Arabic or English) |
| `recorded_at` | ISO 8601 with offset | optional, any source; 422 if unparsable or without an offset |
| `meeting` | JSON `{title?, platform?, detected_app?, event?: {ical_uid?, account_id?, uid?, starts_at?, ends_at?, title?, organizer?, attendees?: [{name, email?, response?, is_self?}]}}` | only with `source=meeting`; ≤ 64 KB (the form's own field cap answers 400 above it), ≤ 300 attendees, strings trimmed and control characters stripped (title 200, names 120, email 254); invalid → 422. With `event` the meeting is created with its title, times and attendees and `match: "client"`; with `event.ical_uid` found in the calendar cache the cached event is used (`match: "client"`, its attendees); a client event with no cached match stays as sent; absent → server-side matching (§4.3 of the plan) when `recorded_at` is sent (duration = the job's audio length): one clear winner → `match: "auto"`, several → `match: "suggested"` (the meeting has no event yet; `GET …/meeting` returns `candidates` until one is picked with `PUT`), none → unchanged. A matching error never fails the upload |
| `file_others` | mono audio file part | only with `channels=2` and a **mono** `file` (else 422); the container merges them to stereo with ffmpeg (L = `file` = You, R = `file_others` = Others) before the normal channel split. Same size cap as `file` |

201 = the Job (with `meeting` summary). Nothing is stored when any part is refused.

### Meetings and attendees

Routes for meetings and their attendees.

- `GET /api/jobs/{id}/meeting` → `Meeting` (404 `meeting_not_found` when the job has none).
- `PUT /api/jobs/{id}/meeting` `{title?, platform?, event?: {account_id, uid, starts_at}}` → `Meeting`. Creates the meeting when the job has none. `title` / `platform` edit it and set `match: "manual"`; `event` links a cached calendar event (copies title, times and attendees, keeps manual attendees; 404 `event_not_found`, 409 `calendar_unavailable` when calendars are not available).
- `DELETE /api/jobs/{id}/meeting` → 204: unlinks (attendees removed; the job's action items stay, assignees cleared).
- `POST /api/jobs/{id}/meeting/attendees` `{name, email?}` → 201 `Attendee` (`source: "manual"`) · `PATCH …/attendees/{aid}` `{name?, email?, is_self?}` → `Attendee` · `DELETE …/attendees/{aid}` → 204 (its action items become unassigned).
- 404 `job_not_found`, `meeting_not_found`, `attendee_not_found`; 422 `invalid` (body-shape errors are the usual 422 `{error, detail}`).

### Action items

Routes for action items.

- `GET /api/jobs/{id}/action-items` → `{items: ActionItem[]}` · `POST` `{text, assignee_id?, due?, t_sec?}` → 201 `ActionItem` (`assignee_id` must be an attendee of the job's meeting, else 422).
- `PATCH /api/action-items/{id}` `{text?, assignee_id?, status?, due?, t_sec?, position?}` → `ActionItem` (`status: "done"` sets `done_at`; `assignee_id: null` unassigns) · `DELETE` → 204.
- `POST /api/jobs/{id}/action-items/extract` `{from: "document"}` → `{added, kept, items}`. Reads the Action items table (`#, action, owner, due, time ref`) of the job's Meeting Notes document; owner → attendee by exact name, then first name, else unassigned with the said name kept in the text. Re-running never duplicates (normalised text, remembered even after the item is edited) and never overwrites an edited item; an item the owner deleted comes back on the next run. 409 `no_document` when there is no Meeting Notes document; `{from: "notes"}` → 422 `not_built` (P9 notes extraction is a later stage).
- `GET /api/action-items?status=open|done&assignee=<attendee name>&limit=50&cursor=` → `{items: (ActionItem & {meeting_title, meeting_date})[], next_cursor}` newest first, `limit` ≤ 100.
- Change feed: topic `meetings` (tables `meetings`, `meeting_attendees`, `action_items`) and topic `calendars` (table `calendar_accounts`: add, delete, syncing → ok/error; the event cache is rewritten on every sync and is not a topic); deleting a job or Clear all history removes the rows with it.

### Exports

`export.txt` (plain and timestamped) gains a text header when the job has a meeting or action items: title, date, attendee **names** (never emails) and the action items (text, assignee, status, due). `export.json` gains `meeting: {title, starts_at, platform, attendees: string[], action_items: [{text, assignee, status, due}]} | null` (replacing the summary). srt and vtt are unchanged. Document prompts (S6, pending owner approval): for a job with a meeting the document user message gains a `Meeting: <title> · <date time> · Attendees: <names> (silent: <names>)` line (names only) and, for Document A, an `<action_items>` block of the stored items; jobs without a meeting are byte-identical.

### Calendars

Routes for calendar accounts.

- `GET /api/calendars` → `{accounts: CalendarAccount[]}` · `DELETE /api/calendars/{id}` (removes the secret and the cache) · `POST /api/calendars/{id}/sync` → 202.
- `POST /api/calendars` `{kind: "ics", label?, url, network?: "internet"|"home"}` → 201. `network` defaults to `internet` (public addresses only, checked on every hop and poll; **DNS rebinding between that check and the connection is accepted**: the name is resolved once for the check and again to connect; 5 MB, 20 s). `home` allows private LAN addresses for that link only; loopback, link-local (169.254, cloud metadata), multicast and unspecified addresses are refused in both modes. The first fetch validates the link: 422 `invalid_url`, `not_ics` (also a feed using `FREQ=SECONDLY` or `MINUTELY` rules), `private_address`, `unreachable`, `duplicate` (that link is already added). The URL is a secret: stored, shown only as `account_hint` (token masked).
- Poll every 15 min (constant) plus Sync now; window now − 1 day … now + 2 days; recurring events expanded; cached rows only, pruned when they leave the window (a linked meeting keeps its own copy). Attendee emails are kept for matching only.
- `GET /api/calendar/events?from&to` → `{items: CalendarEvent[]}` · `GET /api/calendar/now?margin_min=5` → `{items: CalendarEvent[]}` (in progress or starting within the margin, `margin_min` 0–60; all-day events are left out; used by the mini apps and the web recorder).
- Matching at upload (above) and on demand: plan §4.3 (`auto`, `suggested` with `candidates`, or none). A sync keeps at most 2000 expanded events per account; an event without a start time is skipped, not a failed sync. When one meeting is in two calendars (same `uid` and start) it counts once when matching.

### Transcript file and names

Teams `.vtt` / `.docx` and Meet `.txt` / `.docx` give real names and times; only names and times are used (the Whisper text stays the transcript). **The parsers were written from memory of the exports and are not checked against real files**: relative clock times only (`0:00:05`, `00:00:05.000`), headers `0:00:05 Name`, `Name 0:00:05`, `[0:00:05] Name: text`, or a time line then `Name: text`; Teams VTT needs `<v Name>` tags. Absolute clock stamps are not read. All three routes are behind the password; the two POSTs also pass `check_origin` (403).

```ts
interface NamesProposal {
  entries: number; names: string[];              // the file's own entry count and distinct speaker names
  offset_sec: number; aligned: boolean;          // add to a file time to get the recording time; false = not found, 0 used
  mapping: NameRow[];                            // one per P4 speaker (incl. `you`); [] when the job has no P4 speakers
  lines: { idx: number; name: string }[];        // only when the job has no P4 speakers: per-segment fallback, never the You channel
  silent: { id: string; name: string }[];        // attendees (not declined, not is_self) whose name is not in the file
}
interface NameRow { speaker_key: string; label: string;      // label = the name shown now ("Speaker 2", "You", ...)
  name: string | null; attendee_id: string | null;           // suggested name (a file name) and the attendee it matches, if any
  confidence: "high" | "unsure" | null;                      // high: >= 60 % of the speaker's mapped time and >= 3 s; null = no speech mapped
  share: number | null; candidates: { name: string; share: number }[]; }   // top 3 by share, for the "Not sure" row
```

- `POST /api/jobs/{id}/meeting/transcript-file` multipart `file` (`.vtt` / `.docx` / `.txt`, <= 10 MB) -> `NamesProposal` (200). Replaces earlier entries; creates the meeting when the job has none; sets `imported.transcript`. The offset is the best in +-120 s by shared normalised word trigrams (needs 3 agreeing trigrams). Errors `{error, detail, code}`: 404 `job_not_found`; 413 `upload_refused` (over 10 MB); 400 `upload_refused` (not multipart); 422 `invalid` (no `file` part), `bad_type`, `unreadable` (not UTF-8 text / not a Word file), `no_names` (no speaker names with times), `too_many` (> 20000 entries). Entries are stored in `meeting_transcript_entries` and die with the meeting.
- `GET /api/jobs/{id}/meeting/names` -> `NamesProposal`, recomputed from the stored entries and the job's present segments and speakers (so a speakers re-run is reflected). 404 `job_not_found`, `meeting_not_found`, `no_transcript` (nothing imported).
- `POST /api/jobs/{id}/meeting/names/apply` `{mapping: [{speaker_key, attendee_id | name}]}` (<= 64 rows) -> `{applied: [{speaker_key, name, previous_label}]}`. Each row sets the speaker's **label** (the same column and the same follow-up as `PATCH /api/jobs/{id}/speakers/{key} {label}`: one save renames every line); all labels and attendee links are written in **one transaction** with one follow-up, so a failure writes nothing; people rows are never created or linked. All rows are checked first (nothing is written when one is refused). `attendee_id` wins over `name`; `name: null` clears the label. **Undo** = the same call with `{speaker_key, name: previous_label}` for each applied row (`null` clears). It also links the attendee (`speaker_key`, `talk_sec` on `Attendee`): the one given by `attendee_id`, or for a `name` row the one whose name matches and unlinks the speaker's previous attendee. 409 `speakers_missing` (no P4 speakers: use `lines`), 404 `job_not_found`, `meeting_not_found`, `speaker_not_found`, `attendee_not_found`, 422 `invalid`. Same guard as `PATCH …/speakers/{key}`: 404 `job_not_found` for a child job, 409 `not_done` while the job is running (e.g. mid speakers re-run). `name: ""` is 422 here (send `null` to clear).

### Planned, not built

**Superseded by P12 (18 Nov), never built:** `POST /api/calendars/microsoft/start` (device code), `GET /api/calendars/flows/{flow_id}`, `POST /api/calendars/google/start`, `GET …/google/callback`, `POST …/google/paste` — replaced by the desktop sign-in in "P12 — native desktop console + Microsoft/Google sign-in" below. Still planned (server mode only since P12): `GET /api/meetings/remote`, `POST /api/jobs/{id}/meeting/import`, `POST /api/meetings/import-recording` (S8, S9). Shapes: docs/plans/P5-MEETINGS-PLAN.md §7.3, §7.5, §7.6.

## Connectors and templates

Design history: [plans/P9.2-CONNECTORS-PLAN.md](plans/P9.2-CONNECTORS-PLAN.md).

All routes are under `/api`: behind the access password, **never** opened by a `wak_` key (scopes are `v1`/`mcp`/`lm_proxy` only), and every write refuses a cross-site browser request (`403 cross_origin`, as Notes). Errors use the Notes shape `{error, detail, code}`. Responses are `no-store`.

```ts
type ConnectorKind = "slack_webhook" | "linear" | "github";
interface Connector { id: string; kind: ConnectorKind; label: string;          // label <= 80, defaults per kind
  config: { team_id?: string; repos?: string[]; label?: string }; // linear: team_id; github: repos = the send allowlist (<= 10, owner/name), label = optional issue label (trimmed, 1 to 50, no commas or control characters; "" or absent = none; other kinds or bad values 422 `invalid`)
  has_secret: boolean; secret_hint: string | null;      // "••••abcd" (last 4); the secret itself is never returned
  enabled: boolean; last_test: { ok: boolean; at: string; error: string | null } | null }
```

| Route | Body | Result |
|---|---|---|
| `GET /connectors` | | `Connector[]` |
| `POST /connectors` (201) | `{kind, secret, label?, config?}` | `Connector`. `secret` must match its kind (webhook `https://hooks.slack.com/services/…`, Linear key, GitHub token) else 422 `invalid`. At most 20 (422 `too_many`). |
| `PATCH /connectors/{id}` | `{label?, secret?, config?, enabled?}` | `Connector`. No `secret` (or `""`) keeps the saved one. `kind` cannot change. |
| `DELETE /connectors/{id}` | | 204. Sent logs on notes stay (they hold the label). |
| `POST /connectors/{id}/test` | | `{ok, error: code \| null}`, saved in `last_test`. 10 a minute per client (429 `rate_limited`). Free and read-only: webhook = an empty POST (Slack answers `400 no_text`, nothing is posted), Linear = `viewer`, GitHub = `GET /repos/{r}` per allowlisted repo (read + `has_issues`; write access cannot be proven without writing). |
| `GET /connectors/{id}/targets` | | `{id, name}[]`: Linear = teams, GitHub = the saved repos, webhook = `[]` (one fixed channel). |
| `POST /notes/{id}/send` | `{connector_id, client_send_id, target?, message? \| issues?, what?, items?}` | `{status: "sent" \| "partial", urls: string[], failed: {index, code}[]}` |

- **The send is the previewed payload, nothing else.** `message` (Slack, 1 to 4 000 chars) or `issues` (Linear/GitHub, 1 to 20 of `{title <= 256, body <= 10 000}`; `body` required) is exactly what the dialog showed; the server builds, adds and stores no text. `client_send_id` is 8 to 64 of `[A-Za-z0-9_-]`. `target`: webhook `""` (the fixed channel), Linear the connector's `config.team_id`, GitHub a repo in `config.repos` (each issue then carries `"labels": [config.label]` when a label is set, else no `labels`); anything else 422 `target_not_allowed`. Issues are created one by one and stop at the first failure: `partial` lists the made `urls` and `failed` = the failing index with its code plus the rest as `not_attempted`; nothing made is a plain error.
- **Idempotent:** the same `client_send_id` returns the first result (`sent`/`partial`) and posts nothing; reused for another note or connector = 409 `send_id_reused`, while still running = 409 `send_in_progress` (a `sending` row older than 900 s is a crashed send: it is dropped and the retry runs). A send that failed completely leaves no record, so a retry may reuse its id.
- Errors: 404 `note_not_found` / `connector_not_found`; 409 `note_in_trash` / `connector_off`; 422 `invalid` / `too_long` / `target_not_allowed`; 502 `secret_rejected` (the service answered 401/403) and 502 `send_failed` (+ `service_status`).
- **Reachability:** only these routes send. Nothing in the assistant, MCP tools, `/v1`, `/openai/v1`, the summary/chat/draft code or any scheduler imports the connector module (a test greps for it), and the send is never retried in the background.
- **Egress:** fixed hosts `hooks.slack.com` (webhook URL regex `^https://hooks\.slack\.com/services/[A-Za-z0-9/_-]+$`), `api.linear.app/graphql`, `api.github.com`; https only; one client per call with `trust_env=False`, `follow_redirects=False`, 10 s timeout. A redirect is `send_failed`. No user-set base URL.
- **Secrets and privacy:** the secret lives in `connectors.secret` (`/data/app.db`, like provider keys); never returned, never logged (logs carry kind, status and counts only; httpx's URL-printing log is raised to WARNING), never in an error body. Sent text is not stored or logged. Connectors do not depend on `text_model_cloud_allowed`: the dialog's "leaves this machine" line plus the per-send click is the gate.
- **`Note.sends`:** `GET /notes/{id}` gains `sends: {connector_label, connector_kind: "slack_webhook" \| "linear" \| "github", target, kind: "message" \| "issues", what: "summary" \| "todos" \| "next_steps" \| null, count, failed (the number of failed + not_attempted entries), status: "sent" \| "partial", urls, at}[]` (newest first, at most 10). Tables (additive, `CREATE … IF NOT EXISTS`; back up `app.db.bak-pre-p92` before the first deploy): `connectors`, and `note_sends` (`ON DELETE CASCADE` from the note; holds `connector_label`, `connector_kind`, `target`, `what`, `count`, `urls`, `failed`, `status`, `client_send_id UNIQUE`).

### Note templates (a setting)

Templates for new notes, stored as a setting.

- `GET /api/settings` returns, and `PUT /api/settings` replaces as a whole, `note_templates: {id, name, body}[]`. Seeded with four built-ins (ids `one-on-one` "1:1", `standup` "Standup", `interview` "Interview", `meeting` "Meeting"; English headings, the client may localise built-ins by id). Limits: at most 20, `id` `[A-Za-z0-9_-]{1,60}` and unique, `name` 1 to 60 and not blank, `body` at most 5 000; `null` and any other shape are 422. An empty list is allowed (the owner deleted them all; built-ins are not re-seeded).
- **Never inserted by the server.** A new note's body stays `''`; choosing a template is an ordinary client `PATCH /notes/{id}` of `body` (versioned, Undo as #84), so #84's empty-body rules and the untouched-note delete trigger are unchanged.

## Native desktop console and Microsoft/Google sign-in

Design history: [plans/P12-DESKTOP-PLAN.md](plans/P12-DESKTOP-PLAN.md) §5.

The Mac (SwiftUI, inside Whisper Dictate) and Linux (GTK 4) consoles use the **same `/api` routes as the web console**; P12 adds only the calendar sign-in routes below. Microsoft and Google sign-in happen **only in the desktop app** (system browser, loopback redirect, authorization code + PKCE S256, public client); no device code, no paste. Each account is held **on this device** (default: tokens in the Mac Keychain / Linux Secret Service, the desktop app syncs and pushes) or **on the server** (tokens in `calendar_accounts`, `Calendars.run_forever` syncs). Switching = Disconnect, then sign in again in the other mode. All routes are behind the access password (a `wak_` key never opens `/api`); writes pass `check_origin` (403). New errors carry a machine `code`, returned like `LinkError.payload()` (a custom `JSONResponse` `{error, detail, message, code, retryable}`; the global `HTTPException` handler only gives `{error, detail}`), never echoing a token, code or URL query. Existing 404s stay as they are (`DELETE` / `sync` on an unknown id: `{error: "calendar not found", detail: …}`, no `code`). Placeholders only: `owner@example.com`, `<client-id>`.

### Native clients

How the native desktop clients connect.

- **Auth:** HTTP Basic with the console password, asked once and kept in the Keychain (`Credentials.swift`) / Secret Service (`keyring_store.py`); a remote server uses the existing pairing and pinned certificate. 401 → the password sheet; 429 → wait `Retry-After`. The `wak_` key from pairing stays for `/v1` only.
- **No `Origin` header:** native requests send none, so `check_origin` lets writes through (as curl). Do not add one.
- **Change feed:** `GET /api/events` exactly as the web console (`hello` → refetch on new `boot`/higher `v`; `change` topics; `job`, `segments`, `job_deleted`, `health`). Send `X-Client-Id` on writes so the own change can be skipped. Reconnect after 3 s; a close after `change` `auth` → password sheet.
- **Version check (P12-G1, decided S3):** read `GET /api/health` → `app.api` at connect. A client built for API level N: `app.api` greater than N → *Server is newer — update the app*; missing or lower than N → the server is older (*update the server*). `app.api` is an integer constant next to `__version__` (`API_LEVEL`, now `1`), bumped only when an `/api` change breaks native clients; `app.version` is for display only.

### Types (additive)

Shape changes for calendar accounts held on a device.

```ts
interface CalendarAccount {            // P5 shape, additive
  kind: "ics" | "google" | "microsoft";
  held: "server" | "device";           // new column, default "server" (all existing ICS rows)
  device: string | null;               // device rows: the desktop's name, shown in "Waiting for <device>"; else null
  status: "ok" | "syncing" | "reauth" | "error" | "waiting";   // device rows, computed on read: "waiting" when no push for 45 min
                                       // (last_sync, or created_at while last_sync is null: a fresh row is "syncing" for 45 min)
  scopes: string[];                    // server rows: from the token response; device rows: []
  /* id, network, label, account_hint, last_sync, last_error unchanged */ }
interface DeviceEvent {                // one pushed event = one `calendar_events` row (the server's own mapper output)
  uid: string; starts_at: string; ends_at: string;          // ISO 8601 with offset; all-day = UTC midnight of the date (as the ICS mapper `_when`)
  title: string; all_day: boolean; status: "confirmed" | "tentative" | "cancelled" | "declined";
  organizer: { name: string; email: string | null } | null;
  attendees: { name: string; email: string | null; response: "accepted"|"tentative"|"declined"|"none";
               is_organizer: boolean; is_self?: boolean }[];
  conference_url: string | null; platform: Platform | null; online_meeting_id: string | null; }
```

`network` is `internet` for Microsoft/Google rows. Graph/Google → `DeviceEvent` mapping is the same in Swift, Python and the server, held equal by `dictate/testdata/calendar_graph.json` and `calendar_google.json`.

### Routes

Routes for device-held calendar accounts.

| Method | Path | Body | Returns / errors |
|---|---|---|---|
| GET | `/api/calendars/oauth/config` | | `{microsoft: {client_id, tenant} \| null, google: {client_id, client_secret} \| null}` from `.env` (`MS_CLIENT_ID`, `MS_TENANT` default `common`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`; `null` when unset). `Cache-Control: no-store`. Behind the access password like the rest of `/api`, so in open mode (no password) or from a trusted loopback caller anyone who can reach `/api` reads it. Acceptable: Google's Desktop secret is not confidential by Google's rule and Microsoft has none; the owner should set a password. Never `wak_`; never logged |
| POST | `/api/calendars` (extended) | `{kind: "microsoft"\|"google", held: "device", label, account_hint, device}` (`account_hint` = the signed-in email, `device` ≤ 64 chars) | 201 `CalendarAccount`, no secret stored. The same `kind` + `account_hint` + `held: "device"` again → 200 with that row, `device` updated to the new name (a reinstall or renamed machine signs in again). 422 `invalid` (`held: "server"` with these kinds: use `oauth/start`). `{kind: "ics", …}` unchanged (`held: "server"`) |
| PUT | `/api/calendars/{id}/events` | `{events: DeviceEvent[]}` | 204. Device rows only: replaces the account's cached events in one transaction (as `_store`), keeping only events inside the server's own window (`WINDOW_BACK` / `WINDOW_FWD`, now − 1 d … now + 2 d), sets `last_sync`, `status: "ok"`, bumps topic `calendars`. Caps: ≤ 2000 events (`MAX_EVENTS`), ≤ 300 attendees per event, body ≤ 5 MB, strings trimmed and control characters stripped (title 200, names 120, email 254). 404 `account_not_found`; 409 `not_device` (ICS / server row); 413 `too_large`; 422 `invalid`, `too_many` |
| POST | `/api/calendars/oauth/start` | `{provider: "microsoft"\|"google", redirect_uri}` | 201 `{flow_id, auth_url, expires_in: 600}`. **Server mode only.** `redirect_uri` must be `http`, host `localhost`, `127.0.0.1` or `[::1]`, an explicit port, path `/` (Microsoft `http://localhost:<port>/`, Google `http://127.0.0.1:<port>/`; that Entra matches the registered `http://localhost` with the trailing `/` is confirmed in S8). Microsoft `auth_url` asks only `User.Read Calendars.Read offline_access` (works with personal accounts under `common`); the Teams scopes are asked by incremental consent on the first Teams import (work accounts only). Google asks `calendar.events.readonly` (Meet scopes likewise on first import); `account_hint` = the `summary` of `events.list calendars/primary` (the account email; fallback `userinfo.email`, S1). The server holds state + PKCE verifier in memory (like `PairingStore`), single use, 10 min. 422 `bad_redirect`, `invalid`; 409 `not_configured` |
| POST | `/api/calendars/oauth/finish` | `{flow_id, url}` (`url` = the full address the loopback listener received) | 201 `CalendarAccount` (`held: "server"`, first sync started). The same provider account again = *Sign in again*: updates that row's tokens, keeps its events, 200. `url` is parsed and its scheme, host, port and path must equal the flow's `redirect_uri` exactly (no prefix match); the flow is spent on the first call, right or wrong. 400 `state_mismatch` (wrong state or a `url` that fails the redirect compare), `denied` (the user said no); 410 `flow_expired` (unknown, used or older than 10 min); 502 `provider_error` (named, no token text) |
| POST | `/api/calendars/{id}/sync` | | 202 as before; a device row → 409 `held_on_device` (the desktop app's own *Sync now* pushes) |
| DELETE | `/api/calendars/{id}` | | 204 as before (server row: tokens and cache gone; device row: cache gone, the app removes its Keychain / Secret Service item) |

### Sync rules

How server and device share calendar sync.

- `Calendars.sync` **skips `held = "device"`** rows. Server rows dispatch on `kind`: `ics` as today, `microsoft` Graph `GET /me/calendarView` (primary), `google` `events.list calendars/primary singleEvents=true`; same window (now − 1 d … now + 2 d), same 15 min, refresh the access token before expiry. Test-only `OAUTH_MS_BASE`, `OAUTH_GOOGLE_BASE`, `GRAPH_BASE`, `GOOGLE_API_BASE`, `MEET_BASE` point at the fakes.
- **Refresh failure:** `invalid_grant` → `status: "reauth"`, *Sign in again*; no more refresh attempts for that row until `oauth/finish` (server) or the desktop signs in again (device). Other failures (network, 5xx, 429) → `status: "error"`, the next try waits 15 → 30 → 60 min (doubling, capped), back to 15 after a success. The desktop app follows the same rules for its own pushes.
- **Device rows:** the desktop app syncs every 15 min, on wake and on *Sync now*, then `PUT …/events`. No push for 45 min → `status: "waiting"`, shown *Waiting for <device> — the app is closed or asleep*; cached events stay until they leave the window, matching still uses them. A device-side `reauth` is shown in the desktop app only (the server sees `waiting`).
- **Teams / Meet import:** server rows use P5 §7.6 (`GET /api/meetings/remote`, `POST /api/jobs/{id}/meeting/import`, `POST /api/meetings/import-recording`, still planned). Device rows use the existing routes: transcript → `POST /api/jobs/{id}/meeting/transcript-file` (Teams `.vtt` as received; Meet transcript entries written by the app as the Meet `.txt` format the parser reads), recording → `POST /api/jobs` (`source=meeting`), attendance → see gap P12-G3. Personal Microsoft and Google accounts: calendar only.

### Server-side implementation notes

Details of the server-side implementation.

- Columns on `calendar_accounts` (additive, added on boot): `held`, `device`, `scopes`, plus the server-row back-off state `fails`, `retry_at`. Stored `status` for a device row is `syncing` until the first push, then `ok`; `waiting` is computed on read.
- The poll skips a backed-off row until `retry_at`; *Sync now* (`POST …/sync`) does not wait, but does not clear `reauth` either (only `oauth/finish` does).
- `POST /api/calendars` with `kind: "ics"` and no `url`, or `held: "device"` without `account_hint` / `device`, answers 422 `invalid`.
- Google `account_hint` comes from `events.list` `summary` only; the `userinfo.email` fallback is not built (see S8 check). `MEET_BASE` arrives with the Meet import, not in S3.
- Test-only base URLs are the settings `OAUTH_MS_BASE`, `OAUTH_GOOGLE_BASE` (token endpoints), `GRAPH_BASE`, `GOOGLE_API_BASE`.

### What each native screen reads

Existing routes only; field lists are what the Swift `Codable` mirrors. Behaviour vectors: `dictate/testdata/console/*.json`. Anything a group lists as *later* opens the web console (↗) until its stage.

| Group | Routes | Fields read |
|---|---|---|
| **G0 Window, sidebar, feed** (N1) | `GET /api/health`, `GET /api/settings`, `GET /api/events` | `Health`: `status`, `error`, `app.version`, `app.api` (integer API level), `worker.online`, `worker.device`, `worker.model` / `loaded_model`. `Settings`: `access_password_set`, `default_language`. SSE events: `hello{boot, versions}` (a second `hello` → refetch), `change{topic, v, boot, keys, origin}` (skip `origin` = own `X-Client-Id`), `job` (a `Job` without `meeting`), `segments{job_id, segments}`, `job_deleted{id}`, `health`; `history`, `host`, `variants` are ignored. There is no `jobs` topic: jobs arrive only as `job` / `job_deleted` |
| **G1 History** (N1) | `GET /api/jobs` (`q` ≤ 200 chars, `status`, `language`, `since`, `source`, `exclude_source` (one value each), `limit` 1–200 default 50, `cursor`) → `{items, next_cursor}`; `POST /api/jobs/{id}/retry` (201, the new job; no body); `DELETE /api/jobs/{id}` (204); `GET /api/jobs/{id}/export.txt` (Download .txt / Copy). *Later:* `POST /api/search` (meaning mode), `GET /api/search/status`, `GET /api/people`, `POST /api/jobs/{id}/cancel`, `GET` + `POST /api/history/clear` | All fields of `Job` (§Types, plus the additive fields of later sections: `meeting`, `mic_note`, `documents`, …). Model filter and CSV are client-side, as on the web |
| **G2a Transcript** (N2) | `GET /api/jobs/{id}`, `GET /api/jobs/{id}/audio` (Range → 206; 410 when retention deleted it), `GET /api/jobs/{id}/export.{txt\|srt\|vtt\|json}` (`timestamps=1` for the timestamped .txt; the file name is the `Content-Disposition`) | `JobDetail` (§Types + later additive sections: `segments`, `marks`, `meeting`, `audio_available`). Exports go to `~/Downloads` (unique name, revealed) |
| **G2 rest** (N12) | `GET /api/jobs/{id}?include_filtered=1` (hidden lines), `PATCH /api/jobs/{id}/segments/{idx}`, `GET /api/jobs/{id}/edits`, `PATCH /api/jobs/{id}` (`marks`), `POST /api/jobs/{id}/documents`, `GET /api/jobs/{id}/documents/{name}?download=1`, P9 "Email and export" + `POST /api/notes {job_id}` | `filtered` / `filter_reason` per segment, `hidden_count`, `echo_count`, `SegmentEdit` |
| **G3 Meetings + Calendars** | P5: `GET/PUT/DELETE /api/jobs/{id}/meeting`, attendees `POST/PATCH/DELETE`, action items (`GET/POST /api/jobs/{id}/action-items`, `PATCH/DELETE /api/action-items/{id}`, `…/extract`, `GET /api/action-items`), `POST …/meeting/transcript-file`, `GET …/meeting/names`, `POST …/meeting/names/apply`, `GET /api/calendars`, `POST /api/calendars`, `DELETE`, `POST …/sync`, `GET /api/calendar/events`, `GET /api/calendar/now`; P12 routes above | `Meeting` (all), `Attendee` (all), `ActionItem` (all), `NamesProposal` + `NameRow` (all), `CalendarAccount` (all, incl. `held`, `device`, `status: "waiting"`), `CalendarEvent` (all). Topics `meetings`, `calendars` |
| **G4 Transcribe** | `POST /api/jobs` (multipart: `file`, `file_others`, `channels`, `language`, `prompt`, `model`, `worker_id`, `source` upload\|record\|meeting, `recorded_at`, `meeting`, `marks`, `note_id`), `POST /api/link/resolve`, `POST /api/jobs/from-url`, `GET /api/workers`, `POST /api/live/sessions`, `POST /api/live/sessions/{id}/audio`, `DELETE /api/live/sessions/{id}`, `GET/POST /api/consent` (recording notice, `client: "mac"\|"linux"`), `PUT /api/settings` (Live preview switch) | `Settings`: `default_language`, `final_model`, `live_model`, `import_enabled`, `import_max_minutes`, `import_max_mb`. `Health`: `worker.models[]{key, name, installed, loaded, download}`, `ytdlp_version`, `limits`. `WorkerInfo`: `id`, `name`, `kind`, `status`, `is_default`, `enabled`. `Consent`. Link resolve body and `{code, message, retryable}` errors. Live: `session_id`, `language`, `model`, `segments{start, end, text, speaker, final}`, `gain_db`, `quiet`; 409 `model_missing`, 422 `english_only`, 429, 503 |

**Saved copies (native, N3, plan §5.3):** client-only, no API change. The app keeps the raw JSON of the first `GET /api/jobs` page and of the 50 most recently opened `GET /api/jobs/{id}` answers on the Mac, shows them read-only only after `ConsoleError.unreachable` (never on 401, a pin stop or an HTTP status), drops an entry on `job_deleted` or a 404, and the whole folder on a server change.

### The desktop window (retired)

**Retired at N3 (cutover):** the native console becomes the window; the `WKWebView`, `window.whisperDesktop`, the `whisper` bridge (never filled in past `not_ready`) and the window-only web code are deleted then. Until N3 it stays as below.

Whisper Dictate (Mac) shows the web console in a `WKWebView` (default persistent data store) loading `<APP_URL>/#/`. No server change. The page learns it is in the window, and calls the app, like this:

- **Detection.** A user script at document start, main frame only, sets `window.whisperDesktop = Object.freeze({platform: "mac", device: "<computer name>", bridge: 1})`. It does not exist in a browser, so `if (window.whisperDesktop)` is the whole test (offline cache S9, "Calls are recorded by Whisper Dictate", the Calendars sign-in buttons). `bridge` is the bridge version. The user agent is not changed.
- **Calls.** `await window.webkit.messageHandlers.whisper.postMessage(msg)` (a `WKScriptMessageHandlerWithReply`) resolves to `{ok: true}` or `{ok: false, code, message}`. Messages: `{op: "signin", provider: "microsoft"|"google", held: "device"|"server"}`, `{op: "sync", account_id}`, `{op: "import", job_id, account_id, what: "transcript"|"attendance"|"recording"}`; ids match `[A-Za-z0-9._-]{1,64}`. Anything else, or a message from an iframe or another origin, answers `{ok: false, code: "invalid"}`. Never returns a token.
- **Status in S7.** All three ops are stubbed and answer `{ok: false, code: "not_ready"}` (S10 fills in `signin`/`sync`, S12 `import`); the page must treat `not_ready` as "not available yet", not as a failure to retry.
- **Window behaviour the page can rely on.** Links to another origin and `target=_blank` open in the default browser; responses with `Content-Disposition: attachment` are saved to `~/Downloads` (unique name, revealed in Finder); the microphone is granted to the main frame of the app origin only (camera and screen are denied, so `getDisplayMedia` is not available); HTTP Basic is answered once per session for the app origin from the Keychain, and a refused password returns to the app's own password sheet (the page never sees a login prompt).
- **Offline.** If the server is down and the owner picks *Show Saved Copies*, the page is loaded with `returnCacheDataDontLoad`: `index.html` (`no-cache`) and `/assets/*` (`immutable`) must stay cacheable. Every fetch then fails with a network `TypeError`, which is what S9 turns into saved copies.

### Open gaps

Questions not yet designed.

| # | Gap | Stage |
|---|---|---|
| P12-G1 | **Decided (S3):** `Health.app.api`, an integer, with the client rule under *Version check*. Not `app.version` (a constant) and not `features.*` flags | done |
| P12-G2 | `GET /api/jobs/{id}/audio` needs Basic auth and, on a remote server, the pinned certificate; `AVPlayer` uses neither by default. Client-side, no API change: decided by the N2 spike (plan §5.2); the result is recorded here | decided N2: (a) `ConsoleAPI.audio` downloads the file over the pinned Basic transport in 2 MB `Range` requests (206) into a 0600 temp file, `AVPlayer(url:)` opens it, `closeJob()` deletes it; 410 = audio deleted; no `AVAssetResourceLoaderDelegate` needed |
| P12-G3 | Device-mode **attendance** import has no route: `POST …/meeting/attendees` takes `{name, email?}` only (no `attended`, `attended_sec`, `source: "platform"`) and nothing sets `Meeting.imported.attendance` / `.recording` from a client. Plan §5.1 assumed existing routes cover it | N6 |
| P12-G4 | A device-side `reauth` is invisible to the web console (it sees `waiting` after 45 min) | owner, S2 design |
