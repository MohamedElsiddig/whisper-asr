# Whisper ASR: local transcription console

Status: **DRAFT v0.1, for review.** Nothing is built yet; the UI is in design review (`design/whisper-ui/`).

## 1. Goal

This is a local web console and an OpenAI-compatible API that transcribe recordings with the
**whisper-large-v3-turbo MLX model already on this Mac**
(`~/.lmstudio/models/mlx-community/whisper-large-v3-turbo`). It also covers mixed Arabic/English
speech, the same behavior as the `record-transcripting` skill.

The macOS host stays clean. Everything except the GPU worker runs in Docker, and the worker
reuses the venv that already exists (`~/whisper-env`), so nothing new is installed on macOS.

## 2. Key constraint: why there's one native process

| Fact | Consequence |
|---|---|
| The model is MLX format, which runs only on Apple's Metal GPU. | It can't be loaded by CUDA, CPU faster-whisper or whisper.cpp builds without downloading a different copy. |
| Docker on macOS runs a Linux VM with **no GPU passthrough** (checked: 18 CPU, 7.7 GB, runc only). | MLX can't run inside a container. CPU-only in Docker would be about 5–10× slower. |
| `~/whisper-env` already has mlx 0.32.4 + mlx-whisper 0.4.3 (Python 3.13). | The worker can run from it with **stdlib only**, so there are no new pip packages. |

Decision (owner, 2026-10-21): **hybrid**. UI, API, queue and database run in Docker, and a thin native
worker runs on the Metal GPU.

## 3. Components

```
 Browser (2560×1440 / phone)                       curl / OpenAI SDK
        │  http://localhost:9000                         │  /v1/audio/transcriptions
        ▼                                                ▼
┌──────────────────────────── Docker (compose project "whisper-asr") ───────────────────────┐
│  app  (python:3.13-slim + ffmpeg)                                                          │
│   • FastAPI: /api/*  (console)   /v1/*  (OpenAI-compatible)   /api/events (SSE)            │
│   • serves the built web UI (static, from multi-stage node build)                          │
│   • job queue: 1 job at a time (one GPU), in-process worker task + DB state                │
│   • ffmpeg: any input → 16 kHz mono float32 PCM                                             │
│   • volume  whisper-data:/data  → uploads/, transcripts/, app.db (SQLite, WAL)              │
└─────────────────────────────────────────┬──────────────────────────────────────────────────┘
                                          │ HTTP  host.docker.internal:9001
                                          │ POST /transcribe  (raw PCM body + JSON options header)
                                          ▼
┌──────────────────────── macOS host (native, Metal GPU) ────────────────────────┐
│  worker/worker.py  run by ~/whisper-env/bin/python   (stdlib http.server only)  │
│   • loads the MLX model once and keeps it warm                                   │
│   • GET /health → device, model, active/peak memory (mx.get_active_memory)       │
│   • POST /transcribe → segments JSON (start, end, text), language, timings       │
│   • binds 127.0.0.1 only + shared token header                                   │
└──────────────────────────────────────────────────────────────────────────────────┘
```

Why the container decodes audio, not the worker: the worker receives ready-made PCM
(`np.frombuffer` → `mlx_whisper.transcribe(array)`), so it needs **no ffmpeg on the host** and no
file access. A 14-minute recording is about 54 MB of float32 over loopback, which is negligible.

### 3.1 Services

| Service | Where | Image / runtime | Port |
|---|---|---|---|
| `app` | Docker | `python:3.13-slim` + ffmpeg + FastAPI/uvicorn; UI built in a `node:22-slim` stage | `9000` (host) |
| `web-dev` | Docker, `dev` profile only | `node:22-slim`, Vite dev server, source bind-mounted | `5173` |
| `worker` | macOS, native | `~/whisper-env/bin/python worker/worker.py` | `127.0.0.1:9001` |

No separate DB container: SQLite in a named volume is enough for a single-user, one-GPU queue.
Postgres can be added later if multi-user access is wanted.

### 3.2 Worker lifecycle (the only host-side piece)

- `make worker` runs it in the foreground; `make up` = `docker compose up -d` + start the worker in the background
  (pid file in `./run/`); `make down` stops both.
- **Optional** autostart is a launchd agent `~/Library/LaunchAgents/local.whisper-asr.worker.plist`.
  It's off by default, because it's an OS-level file. Ask before installing.
- Uninstall: `make down && docker compose down -v`, then delete this folder. `~/whisper-env` and the model are left as they were.
- If the worker is down, the app shows **"Worker offline"** in the health pill, keeps accepting uploads into
  the queue, and drains it when the worker returns.

## 4. Data model (SQLite)

| Table | Fields (key ones) |
|---|---|
| `jobs` | id (ulid), filename, source (`upload`/`record`/`api`), size_bytes, audio_sec, language_req, language_detected, prompt, status (`queued`/`running`/`done`/`failed`/`cancelled`), progress, error, created_at, started_at, finished_at, processing_sec, speed_x |
| `segments` | job_id, idx, start, end, text |
| `metrics` | ts, active_mem_bytes, peak_mem_bytes (sampled every 10 s from worker `/health`, kept 7 days) |

Audio files live in `/data/uploads/<job id>.<ext>` and are kept for re-play (see open question 2).

## 5. API

**Console (`/api`)**: `POST /api/jobs` (multipart: file, language, prompt) · `GET /api/jobs?q=&status=&cursor=` ·
`GET /api/jobs/{id}` · `POST /api/jobs/{id}/cancel` · `DELETE /api/jobs/{id}` ·
`GET /api/jobs/{id}/audio` (Range) · `GET /api/jobs/{id}/export.{txt|srt|vtt|json}` ·
`GET /api/stats` (KPI tiles + speed series) · `GET /api/health` · `GET /api/events` (SSE: job progress, health).

**OpenAI-compatible (`/v1`)**: `POST /v1/audio/transcriptions` (`file`, `model`, `language`, `prompt`,
`response_format` = json|text|srt|vtt|verbose_json, `temperature`) is synchronous and waits for its turn in the
same queue. `GET /v1/models` returns `whisper-large-v3-turbo`. Drop-in for the OpenAI SDK with `base_url=http://localhost:9000/v1`.

**MCP (`/mcp`, Streamable HTTP, same `app` container)**: built with the official `mcp` Python SDK and mounted in FastAPI.
It shares the queue and DB with the console and REST API.

| Tool | Args | Returns |
|---|---|---|
| `transcribe` | `path`, `language`=auto (default)\|ar\|en, `prompt` | job id, language, duration, timestamped transcript (waits in the queue) |
| `get_transcript` | `job_id`, `format`=text\|timestamps\|srt\|vtt\|json | transcript |
| `list_jobs` | `limit`, `query` | recent jobs |
| `generate_documents` | `job_id`, `provider?` | paths of the SRS + English translation (PDF/HTML), written by an in-app provider |
| `health` | none | worker/model state |
| `get_document_instructions` | `kind` | the frozen instructions + template + skill rules, so the MCP client writes the document itself |
| `save_document` | `job_id`, `kind`, `html`, `title?` | sanitised, templated, PDF-rendered, saved; file paths |

Clients:
- **Claude Code:** `claude mcp add --transport http whisper-asr http://localhost:9000/mcp`
- **Claude Desktop:** stdio inside the running container, so nothing is installed on the Mac:
  `{"command": "/usr/local/bin/docker", "args": ["exec", "-i", "whisper-asr-app-1", "python", "-m", "whisper_app.mcp_stdio"]}`.
  The stdio process (`whisper_app/mcp_stdio.py`) serves the same tool definitions and forwards each call to
  `http://127.0.0.1:9000/mcp`, so the app process remains the single owner of the queue and DB. It logs to stderr only.
  The container name is pinned (`container_name: whisper-asr-app-1`, project `whisper-asr`).
- **LM Studio** `mcp.json` → `{"url": "http://localhost:9000/mcp"}`.

File access for `path`: `~/Downloads`, `~/Desktop`, `~/Documents` are bind-mounted **read-only** at the same paths
inside the container, so a Mac path works unchanged. Generated documents are written to `~/Downloads/whisper-asr/`, which is
the only read-write mount. The folder list is configurable in `.env`. Localhost only, no auth (owner decision).

**Long audio and progress (as built).** Uploads stream to `/data/uploads` (no spooling to the image layer).
The size limit is enforced while streaming, and the upload is rejected early on Content-Length; a 507 is returned if `/data` free
space < size × 1.5. The queue decodes once to a float32 16 kHz PCM **file** in `/data/tmp`, plans ~15-min chunks, and cuts
each at the lowest-RMS 100 ms frame within ±10 s of the boundary (a tail < 60 s is merged). It then sends each chunk to the
worker as one bounded request. Segment times are offset by the chunk start and clamped to its end. Each finished
chunk is committed (segments + `chunks_done`) and pushed over SSE. Progress = finished-chunk audio ÷ total, plus an
estimate (elapsed × median speed, ≤ 95 %) inside the current chunk. Cancel takes effect between chunks. After a
restart the job resumes from the last finished chunk; the PCM is kept while the job is queued and deleted when it ends.
With `language=auto` the language detected on chunk 1 is used for the rest, as in a single pass.

Measured (M5 Max, 26-min `recording-2.m4a`, warm): single pass 40.6 s (38.8×); 2 chunks 45.5 s (34.6×). The first
15 minutes are text-identical to the single pass; after the cut the text differs about as much as two runs of the same
input differ (Whisper's temperature fallback is non-deterministic). The first job after the worker starts is slower
(Metal warm-up: about 23×).

**Document prompts (decisions 10b/10c).** Each system prompt = editable task instructions (DB, last 5 versions, `/api/prompts`)
+ a locked suffix (output format, type line, parting protocol, template). Any source language; the documents are always English.
Document A classifies itself as `srs` / `notes` / `mixed`. Translations of recordings over ~65 min are written in ~60-min parts and
joined. The machine label goes in the user message, so the system prompt stays byte-stable for caching. See API-CONTRACT.md "Document prompts".

## 6. Transcription behavior (carried over from the skill)

- `language`: `auto` (default since 2026-10-21, owner; detected on chunk 1), `ar` (Arabic with English terms; adds the Arabic lead-in), `en`.
- `condition_on_previous_text=False`, plus the repeat-collapse post-filter (stops hallucination loops).
- With `ar` and a Latin-only prompt, the Arabic lead-in sentence is prefixed (stops Whisper translating the opening).
- Greedy decoding (mlx-whisper has no beam search), and no VAD in v1.
- Limits: **5 GB per upload** (owner, 2026-10-21: long meetings, incl. video files: audio is extracted with ffmpeg `-vn`). Formats ogg/wav/m4a/mp3/flac/webm/mp4/mov/mkv. One job at a time. Large files: the upload streams to disk, is decoded to a PCM file on disk, and is sent to the worker in ~15-min chunks cut at the nearest silence, with timestamp offsets. Memory stays bounded and progress is real per chunk.

## 7. Repository layout

```
record-transcript/
  docker-compose.yml          app (+ web-dev under profile "dev")
  Makefile                    up / down / dev / worker / logs / test
  .env.example                WORKER_URL, WORKER_TOKEN, MAX_UPLOAD_MB
  app/                        FastAPI (Dockerfile, pyproject, src/, tests/)
  web/                        React + Vite + TypeScript + Tailwind (built inside Docker)
  worker/worker.py            native MLX worker (stdlib + mlx_whisper only)
  docs/ARCHITECTURE.md
  design/whisper-ui/          spec.md, decisions.md, mockups/, reference/, review-out/
```

**Dev loop, all in Docker:** `make dev` runs `app` with `uvicorn --reload` (src bind-mounted) and `web-dev`
(Vite HMR). Tests run in containers too (`make test` = `docker compose run --rm app pytest`, and Playwright
end-to-end tests in the `mcr.microsoft.com/playwright` image). Node, npm and pip are never used on the host.

**Watchdog and supervisor (2026-10-22).** The native worker runs under `worker/supervisor.sh`, started by `make up` (sh + curl, nothing
installed). The app can't kill a host process from Docker, so a restart is `POST /shutdown` (the worker exits immediately, even if a thread is
stuck in MLX) and the supervisor relaunches it. A worker too wedged to answer is killed by the supervisor after 3 failed `/health` checks.
The job is requeued from its last finished chunk. **Filler filter:** see API-CONTRACT.md "Filler filter".

## 8. Security

- Ports are bound to `127.0.0.1` by default: `9000` (app) and `9001` (worker).
- The worker requires `X-Worker-Token` (random, from `.env`), so other local processes can't use the GPU endpoint.
  Docker Desktop forwards `host.docker.internal` to the Mac's loopback, so the worker stays bound to `127.0.0.1` (verified).
- `/v1` and `/openai/v1` accept any bearer token; setting `API_KEY` in `.env` makes them require it.
- **Optional access password (2026-10-23).** The app can require a password for everything it serves (UI,
  static files, `/docs`, `/api` including SSE, `/mcp`, `/v1`, `/openai/v1`). It is an HTTP Basic gate (any
  username, the password as the password) implemented as a raw ASGI middleware — not `BaseHTTPMiddleware`,
  which would buffer SSE and audio streaming. The same value is accepted as `Authorization: Bearer` so
  OpenAI-compatible clients keep working (and `API_KEY` stays a union on the OpenAI paths). Exempt:
  `OPTIONS`, `GET`/`HEAD /v1/models` (the container healthcheck) and loopback clients (the healthcheck and the
  stdio MCP proxy); `AUTH_TRUST_LOOPBACK=0` disables the loopback exemption. The password is stored as
  PBKDF2-HMAC-SHA256 (16-byte salt, 210000 iterations default) under `access_password` in `app.db`; the raw
  value is never stored or returned, only `access_password_set`. `APP_PASSWORD` seeds it on first boot; an
  invalid seed is logged and skipped (never a startup crash). Clearing writes `""`, which wins over the env
  on later boots. 10 failures per address in 5 minutes → 429
  (`Retry-After: 30`), reset on success or password change, never applied to loopback. `make
  reset-password` clears it. This is a LAN guard, not transport security: without HTTPS the Basic header is
  base64, and it does **not** cover the worker ports (native 9001, CUDA 9000), which keep their own token.
  Deployment caveats: the exemption trusts the **container's** loopback, so with `network_mode: host` (or any
  process sharing the container's network namespace) every local request is loopback and the bypass protects
  nothing — set `AUTH_TRUST_LOOPBACK=0` there (the app logs a warning when `APP_BIND` is non-loopback and
  trust-loopback is on). Conversely, host-originated clients that go through the published port (e.g. Claude
  Code or LM Studio using `http://localhost:9000/mcp`) arrive from the Docker gateway, not loopback, so they
  need `Authorization: Bearer <password>` and share one lockout counter. The success cache and the failure
  counters live in the process: a single uvicorn worker today, so `--workers N` would weaken the lockout.
- **Secrets (provider API keys).** Keys added in the UI are stored in plain text in `app.db` inside the
  `whisper-data` Docker volume. The DB file (and its `-wal`/`-shm`) is `chmod 600`, owned by the container's non-root
  `app` user, and re-checked at every start. The API never returns a key, only `key_hint` (last 4 chars). They are
  deliberately **not** "encrypted" with a key that would have to live next to them (in the image, `.env` or the same
  volume): that would add complexity without protecting anything. The protection is the volume and the file
  permissions, plus macOS FileVault on the disk. `make clean` deletes the volume and with it the keys. `.env` (seed keys,
  worker token) is `chmod 600` and git-ignored.
- Generated document HTML is sanitised with a whitelist (no scripts, event handlers, styles, links, images or frames).
  It is rendered by chromium with JavaScript disabled and served with a `default-src 'none'` CSP.
- LAN exposure (e.g. phone access) is opt-in. The browser **Record** button needs a secure context
  off-localhost, so the microphone needs HTTPS (plus the access password above). Implemented 2026-10-23:
  an optional `app-tls` nginx service (compose profile `tls`, `make tls` / `make up-tls`) terminates TLS on
  `${APP_TLS_PORT:-8443}` with a self-signed certificate from `run/tls/` (generated by `scripts/tls.sh`,
  git-ignored) and proxies to the one `app:9000` container. It is a proxy, not a second instance, so there is
  no second DB and the plain HTTP service is unchanged. Because proxied requests reach the app from the
  proxy's address rather than loopback, the password still applies and the lockout counter is shared; the
  app deliberately does **not** trust `X-Forwarded-For` (never enable uvicorn `--proxy-headers` there —
  a client could claim `127.0.0.1` and skip the password). LAN only; a real host name and certificate are
  needed for anything reachable from the internet.

## 9. Phasing

| Phase | Content | Gate |
|---|---|---|
| P0 | Design review: architecture + mockups, decisions.md | Owner approves |
| P1 | Worker + app API + OpenAI endpoint + Transcribe page (upload, results, exports) | Real `recording.m4a` transcribes; speed ≥ 20× |
| P2 | Record mode, History, System, API pages, KPI/metrics | Browser check light/dark/phone |
| P3 | Optional: launchd autostart, LAN + HTTPS, summary/notes generation | Owner asks |

## 10. Owner answers (2026-10-21)

| Question | Answer → design |
|---|---|
| Access | **Localhost only.** Ports bound to 127.0.0.1, no auth or HTTPS needed. |
| Audio retention | `AUDIO_RETENTION_DAYS` (default **7**, `0` = delete right after transcription). A daily sweep in `app` deletes old audio; transcripts stay. Editable on the System page. |
| Idle resources | The worker **loads the model only when a job arrives** and **unloads it after `MODEL_IDLE_UNLOAD_MIN` (default 5)** idle minutes (`mx.clear_cache()`, GPU memory back to ~0). Better still: a launchd **socket-activated** agent starts the worker process on the first request and the process exits when idle, so nothing runs at all between jobs. Cost: about 2–3 s model load on the first job after idle. |
| Documents | Generate the SRS and English-translation docs (PDF + HTML, the skill's templates), produced in Docker with headless Chromium for the PDFs. **LLM choice is open:** see below. |

## 11. Open questions

1. ~~LLM~~ → **Claude API** (owner, 2026-10-21). `ANTHROPIC_API_KEY` in `.env`, called from the `app` container only, and only when the owner presses "Generate documents" on a finished job. The skill's writing rules and templates are vendored into `app/docs_gen/`. Model id and caching are settled with the `claude-api` reference at build time (default: latest Opus).
2. ~~Idle mode~~ → **always-on worker** (~220 MB RSS idle, GPU memory 0), with the model loaded on the first job and unloaded after `MODEL_IDLE_UNLOAD_MIN` (default 5). No launchd plist: `make up` starts it.

## 12. Earlier open questions (answered above)

1. **Access:** localhost only, or reachable from other devices (phone/LAN)? The second needs HTTPS and an API key.
2. **Retention:** keep the audio files after transcription, for re-play and re-run, or delete them and keep only the text? Auto-delete after N days?
3. **Worker start:** manual `make up`, or install the launchd agent so it's always running?
4. **Meeting notes:** should v1 also generate the skill's SRS and English-translation documents, or only transcripts (v1 = transcripts only)?

## 13. Phase 2: multi-host workers and model detection (owner, 2026-10-21)

Scheduled **after the Mac version passes QA**. The worker HTTP contract is kept backend-neutral from now on.

| Host | Worker backend | Runs in | Model |
|---|---|---|---|
| macOS, Apple Silicon | `mlx` | native (`~/whisper-env`) | `mlx-community/whisper-large-v3-turbo` in `~/.lmstudio/models/` (download target = LM Studio folder) |
| Linux + NVIDIA (owner's RTX 4070 laptop) | `cuda` (faster-whisper / CTranslate2, fp16) | Docker, `worker/cuda/` | CTranslate2 large-v3-turbo in `worker/cuda/models/` (1.6 GB; **not** a `whisper-models` volume — the cache already exists and a new volume would re-download it) |
| No GPU | `cpu` (faster-whisper int8) | Docker, profile `cpu` | same model, int8 |

- **Host detection** by `make up`: `uname -s/-m`. As built (P3.7), detection lives in `worker/setup.sh` + the host helper: macOS checks `~/whisper-env` and the app env; Linux checks the host `nvidia-smi` and `docker info` (not a throwaway `docker run --gpus all`). A Linux branch that chooses app-only without the Mac prompt is still P7 work.
- **Model detection.** Native worker `/health` gains `backend`, `model_present`, `model_id`, `model_path`, `model_size_bytes`, `suggested: {model_id, compute_type, reason}` and `download: {status, progress, bytes, total} | null`. Add `POST /download {model_id}` with progress over `/health` and SSE. **The CUDA worker's `/health` does not implement these** — it returns only `status`, `model`, `device`, `compute_type`, `loaded`, so the app shows no download state for it (by design: its model is baked into the mounted cache).
- **Suggestion rules.** NVIDIA ≥ 6 GB VRAM → turbo fp16. 4–6 GB → turbo int8_float16. < 4 GB or CPU → turbo int8, with the slower-speed estimate shown.
- **UI** (design change 11, shipped 2026-10-21): a "Model not downloaded" card and banner, with the suggested model, its size, the reason and a Download button with progress.
- **Workers list** (owner yes, 2026-10-21, phase 2). The System page gets a "Workers" card: each worker has a name, URL, token and live health (backend, device, model present). The owner sets a default, a job may override it, and jobs fail over to the next healthy worker. Remote workers (e.g. the Linux RTX 4070 laptop on the LAN) bind their LAN IP and require their token; the app stays localhost-only. The DB gains a `workers` table, the queue routes per job, and `Job` gains `worker_id`/`worker_label`. UI = part of design change 11.
- **As built (change 11, 2026-10-21):**
  - **Workers:** a `workers` table (`app/src/whisper_app/workers.py`) with the builtin "This Mac" mirroring `WORKER_URL`/`WORKER_TOKEN`. One client
    per kind behind the `TranscriptionWorker` interface: `native` = `WorkerClient`, `openai_compatible` = `OpenAICompatWorker`. The latter sends
    each chunk as a 16-bit WAV (made with ffmpeg) to `{url}/audio/transcriptions`, tries `verbose_json` then `json`, and uses one segment per chunk
    when there are no segments. Bearer if a token is set. 401/403 → auth_failed; 409/429/503 → busy (retry); connect errors → offline (requeue).
  - **Status:** probed live (`GET {url}/models`, else the root, plus `/health` for the device) and cached 5 s.
  - **Queue:** one slot per worker. Each worker runs one job at a time, workers run in parallel. That also makes registering the app's own `/v1` as
    a worker work, which was the live test. Routing is per job (`worker_id`) with `next_ready` fallback when the chosen worker is offline,
    model_missing or auth_failed. The worker actually used is recorded on the job and in the documents' machine label.
  - **Model download:** native `POST /download` runs `huggingface_hub.snapshot_download` (already in `~/whisper-env`) in a child process, into
    `~/.lmstudio/models/<repo>`. It's allowlisted, skipped if the model is present, and its progress is bytes on disk / Hub sizes, over SSE
    `health` every second. `POST /download/cancel` terminates the child and removes the partial folder.
  - **Detect first (decision 2a):** for `auto`, native `POST /detect` runs mlx_whisper's own `detect_language` (no prompt) on ~30 s from the first
    speech. Then every chunk runs with the language fixed, so the Arabic lead-in applies. If the probability is < 0.5 or detection fails, it falls
    back to auto per chunk. OpenAI-compatible workers detect through a `verbose_json` transcription of the window.
  - **`cuda` worker: source vendored here, running on the laptop** (2026-10-22). The owner's RTX 4070 laptop runs it as container `whisper-asr-api` on `:9000` —
    `large-v3-turbo` fp16, keyless, `/v1/audio/transcriptions`, `/v1/audio/translations`, `/v1/models` and `/health`, measured 14.5–27× on Arabic
    audio. Source and dashboard: `worker/cuda/` (STT API + its own `/` dashboard). It is used as-is through `openai_compatible`, so no `cuda` image is
    needed here. The `cpu` image is still not built. Merge audit, open decisions and the ordered plan: `docs/CONSOLIDATION.md` and `HANDOFF.md` → "P7 merge audit".
- **Groq/OpenAI STT compatibility** (owner, now, in phase 1): `/v1` and `/openai/v1` serve `audio/transcriptions` for Hermes Agent (`GROQ_BASE_URL=http://localhost:9000/openai/v1`, any `GROQ_API_KEY`).
