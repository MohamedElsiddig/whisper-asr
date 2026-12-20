# Architecture

> **Purpose:** How the app, the workers and the optional companions fit together, and how a job flows through them. · **Audience:** developers, agents · **Status:** current

Whisper ASR is a Docker app (FastAPI + React) that queues audio and sends it to a GPU worker: the MLX worker on macOS or the CUDA worker on Linux.

## Design constraint

| Fact | Consequence |
|---|---|
| The MLX model runs only on Apple's Metal GPU. | It cannot be loaded by CUDA, CPU faster-whisper or whisper.cpp builds. |
| Docker on macOS runs a Linux VM with no GPU passthrough. | MLX cannot run in a container; CPU-only would be 5–10× slower. |
| `~/whisper-env` (or `.worker-env/`) already holds mlx and mlx-whisper. | The MLX worker runs from it with the standard library only. |

So the UI, API, queue and database run in Docker, and a thin native worker runs on the Metal GPU. On Linux the CUDA worker runs in Docker too.

## Components

```text
 Browser / phone                                curl / OpenAI SDK / MCP clients
        │ http://localhost:9000                        │ /v1  /openai/v1  /mcp
        ▼                                              ▼
┌──────────────────────── Docker (compose project "whisper-asr") ────────────────────────┐
│ app  (python:3.13-slim + ffmpeg; UI built in a node:22.23.4-slim stage)                  │
│  • FastAPI: /api (console), /v1 + /openai/v1 (OpenAI/Groq-compatible), /mcp, SSE events  │
│  • job queue (one job per worker), SQLite (WAL) in the whisper-data volume               │
│  • ffmpeg: any input → 16 kHz mono float32 PCM                                            │
│  • optional: Wyoming listeners, LM Studio proxy                                          │
│ tts-paradee (optional, profile tts)   app-tls (optional nginx, profile tls)              │
└─────────────────────────────┬───────────────────────────────────────────────────────────┘
                              │ HTTP, X-Worker-Token
              ┌───────────────┴────────────────┐
              ▼                                ▼
   MLX worker (macOS, native)          CUDA worker (Linux, Docker)
   worker/worker.py, 127.0.0.1:9001    worker/cuda/, port 9000 on its host
```

### Services

| Service | Where | Runtime | Port |
|---|---|---|---|
| `app` | Docker | `python:3.13-slim` + ffmpeg + FastAPI/uvicorn | `9000` (host port `APP_HOST_PORT`) |
| `app-dev`, `web-dev` | Docker, `dev` profile | uvicorn `--reload`, Vite dev server | `5173` |
| `tts-paradee` | Docker, `tts` profile | text-to-speech companion, compose network only | none published |
| `app-tls` | Docker, `tls` profile | `nginx:1.27-alpine` reverse proxy to `app:9000` | `APP_TLS_PORT` (8443) |
| MLX worker | macOS, native | `worker/worker.py` under `worker/supervisor.sh` | `127.0.0.1:9001` |
| CUDA worker | Linux, Docker | `worker/cuda/` (faster-whisper / CTranslate2) | `9000` |
| Host helper | host, `sh` | `worker/host-helper.sh`, a fixed list of actions | none (file queue in `run/helper/`) |

There is no separate database container: SQLite in a named volume is enough for a single-user queue.

### Workers

The app routes each job to a worker from its `workers` table. There are three kinds:

| Kind | Used for |
|---|---|
| `native` | The MLX worker contract (`worker/worker.py`); the built-in "This Mac" row mirrors `WORKER_URL` / `WORKER_TOKEN`. |
| `openai_compatible` | Any OpenAI-style speech-to-text server, including the app's own CUDA worker (registered as "GPU worker (this machine)" at `GPU_WORKER_URL`). |
| `cloud` | Groq or OpenAI speech-to-text. Audio leaves the machine; never the default, never a fallback target. |

- Each worker runs one job at a time; workers run in parallel.
- Routing is per job (`worker_id`), with `next_ready` fallback when the chosen worker is offline, missing its model or failing auth.
- Worker status is probed live and cached briefly. The worker that ran a job is recorded on the job.
- Tokens are stored in the database and never returned in full.

## Job flow

1. Uploads stream to `/data/uploads`. The size limit (`MAX_UPLOAD_MB`, default 5120) is enforced while streaming; the app returns `507` if free space is below 1.5× the upload size.
2. The queue decodes once to a 16 kHz float32 PCM file in `/data/tmp`. Video files have their audio extracted (`ffmpeg -vn`).
3. Long audio is planned in ~15-minute chunks, each cut at the quietest 100 ms frame within ±10 s of the boundary (a tail under 60 s is merged).
4. Each chunk goes to the worker as one bounded request. Segment times are offset by the chunk start.
5. Each finished chunk is committed and pushed over SSE. Progress is finished-chunk audio ÷ total, plus an estimate inside the current chunk.
6. Cancel takes effect between chunks. After a restart the job resumes from the last finished chunk.

**Language.** With `language=auto` the worker first detects the language on ~30 s from the first speech, then runs every chunk with it fixed. Below 0.5 probability it falls back to per-chunk detection.

**Decoding.** `condition_on_previous_text=False` plus a repeat-collapse filter prevent hallucination loops. With `ar` and a Latin-only prompt, an Arabic lead-in sentence stops Whisper from translating the opening.

**Formats.** ogg, wav, m4a, mp3, flac, webm, mp4, mov, mkv.

## Worker lifecycle (macOS)

- `make up` starts the app and the MLX worker under `worker/supervisor.sh`; `make down` stops both. `make worker` runs it in the foreground.
- The worker loads the model on the first job and unloads it after `MODEL_IDLE_UNLOAD_MIN` idle minutes (default 5).
- A restart is `POST /shutdown` (the worker exits at once); the supervisor relaunches it. After 3 failed `/health` checks the supervisor kills a wedged worker. The job is requeued from its last finished chunk.
- If the worker is down, the app shows **Worker offline**, keeps accepting uploads and drains the queue when the worker returns.

## Data

SQLite (`app.db`, WAL) in the `whisper-data` volume holds jobs, segments, workers, settings, prompts, vocabulary, speakers and voiceprints, notes, meetings, dictations, API keys and Wyoming listeners. Audio lives in `/data/uploads/<job-id>.<ext>`.

- Audio is deleted after `AUDIO_RETENTION_DAYS` (default 7; `0` = right after transcription). Transcripts stay.
- Metrics are sampled from the worker's `/health` every 10 s and kept 7 days.
- Generated documents are copied to `~/Downloads/whisper-asr/`, the only read-write host mount. `~/Downloads`, `~/Desktop` and `~/Documents` are mounted read-only at the same paths, so MCP `transcribe` accepts host paths unchanged.

## Interfaces

| Interface | Path | Notes |
|---|---|---|
| Console API | `/api` | Jobs, exports (`txt`, `srt`, `vtt`, `json`), stats, health, SSE at `/api/events` |
| OpenAI/Groq-compatible | `/v1`, `/openai/v1` | Transcriptions, translations, models, speech, text clean-up and translate |
| MCP | `/mcp` (Streamable HTTP) | Same queue and database as the console |
| MCP over stdio | `docker exec -i whisper-asr-app-1 python -m whisper_app.mcp_stdio` | Forwards each call to `/mcp`; logs to stderr only |

MCP tools: `transcribe`, `get_transcript`, `list_jobs`, `generate_documents`, `get_document_instructions`, `save_document`, `health`.

Document prompts are editable task instructions plus a locked suffix; see [DOCUMENT-PROMPTS.md](DOCUMENT-PROMPTS.md). Every endpoint is specified in [API-CONTRACT.md](API-CONTRACT.md).

## Security

- Ports bind to `127.0.0.1` by default: `9000` (app) and `9001` (MLX worker).
- Workers require `X-Worker-Token` (random, from `.env`). Docker Desktop forwards `host.docker.internal` to the Mac's loopback, so the MLX worker stays on `127.0.0.1`.
- `/v1` and `/openai/v1` accept any bearer token unless `API_KEY` is set or per-client keys are required.

### Access password

- An optional HTTP Basic gate covers everything the app serves (UI, static files, `/docs`, `/api` including SSE, `/mcp`, `/v1`, `/openai/v1`). It is a raw ASGI middleware, so SSE and audio streaming are not buffered.
- The same value is accepted as `Authorization: Bearer`, so OpenAI-compatible clients keep working.
- Exempt: `OPTIONS`, `GET`/`HEAD /v1/models` (healthcheck) and loopback clients. `AUTH_TRUST_LOOPBACK=0` removes the loopback exemption.
- Stored as PBKDF2-HMAC-SHA256 (16-byte salt, 210000 iterations) under `access_password` in `app.db`; the raw value is never stored or returned.
- `APP_PASSWORD` seeds it on first boot; an invalid seed is logged and skipped. Clearing writes `""`, which wins over the env on later boots.
- 10 failures per address in 5 minutes → `429` (`Retry-After: 30`), reset on success or password change, never applied to loopback. `make reset-password` clears it.
- With `network_mode: host`, every local request is loopback: set `AUTH_TRUST_LOOPBACK=0`. The app logs a warning when `APP_BIND` is non-loopback and trust-loopback is on.
- Host clients using the published port (for example `http://localhost:9000/mcp`) arrive from the Docker gateway, not loopback, so they need the header and share one lockout counter.
- Counters live in the process; running uvicorn with `--workers N` would weaken the lockout.
- This is a LAN guard, not transport security: without HTTPS the Basic header is only base64. It does not cover the worker ports, which keep their own token.

### Secrets

- Provider keys are stored in plain text in `app.db` in the `whisper-data` volume. The database files are `chmod 600`, owned by the container's non-root user and re-checked at every start. The API returns only `key_hint` (last 4 characters).
- Encrypting them with a key stored alongside would add complexity without protection; the protection is the volume, the file permissions and disk encryption. `make clean` deletes the volume and the keys.
- `.env` (seed keys, worker token) is `chmod 600` and git-ignored.

### Generated documents

Document HTML is sanitised with an allowlist (no scripts, event handlers, styles, links, images or frames), rendered by Chromium with JavaScript disabled and served with a `default-src 'none'` CSP.

### HTTPS

The browser microphone needs a secure context off `localhost`. The optional `app-tls` service terminates TLS on `APP_TLS_PORT` with a self-signed certificate from `run/tls/` and proxies to the single `app` container. The password still applies to proxied requests, and the app does not trust `X-Forwarded-For`: never start it with `--proxy-headers`. LAN only. See [OPERATIONS.md](OPERATIONS.md#https-for-the-microphone).

## Development

- `make dev` runs the app with `uvicorn --reload` and the Vite dev server, both in Docker.
- Tests run in containers (`make test`, `make web-test`, `make test-all`). Node, npm and pip are never used on the host.

## Repository layout

| Path | Contents |
|---|---|
| `app/` | FastAPI backend (`src/whisper_app/`) and tests |
| `web/` | React + Vite + TypeScript console |
| `worker/` | MLX worker, supervisor, host helper, remote worker agent; `worker/cuda/` is the CUDA worker |
| `dictate/` | Linux and macOS dictation apps |
| `tts/` | Text-to-speech companion |
| `deploy/` | HTTPS proxy and compose overlays |
| `docs/`, `design/` | Documentation and design records |
