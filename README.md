# Whisper ASR: local transcription console

A self-hosted transcription app for meetings, calls and voice notes. It runs **Whisper large-v3-turbo (or large-v3) on your Mac's GPU** (Apple Silicon, MLX), keeps everything on your machine, and puts a web console, an OpenAI/Groq-compatible API and an MCP server on top.

- **Fast and private:** about 30–45× realtime on an M-series Mac, so a 26-minute meeting takes about 40 s. No cloud is needed for transcription.
- **Arabic + English (any language):** automatic language detection. A detect-first step stops Whisper from translating the opening of the recording.
- **Call recording:** records your mic **and** the other side of a Slack, Meet or Teams call (Chrome system audio), on two channels labelled **You / Others**.
- **Live transcript (optional):** text a few seconds behind the speakers, with Faster, Balanced or Accurate latency, and **⚑ Mark** for important moments.
- **Documents:** turns a transcript into a **requirements spec or meeting notes** (the type is detected automatically), plus a full **English translation**, as HTML and PDF. Uses the LLM provider you choose (Claude, OpenAI, OpenCode Zen/Go or any OpenAI-compatible API), or your MCP client (e.g. Claude Desktop) writes them on its own subscription.
- **Safe recording:** recording survives page switches, partial audio is never discarded, and a crash backup brings it back after a reload.
- **Clean transcripts:** a repetition-loop collapse and a filter for Whisper's typical hallucinated lines. Filtering never deletes: hidden lines can be restored.

## Architecture

```
Browser ──► app (Docker: FastAPI + React, queue, SQLite, ffmpeg) ──► native MLX worker (macOS, Metal GPU)
                │  /api  /v1 (OpenAI/Groq-compatible)  /mcp (MCP)                ▲
                └──────────────────────────── host.docker.internal:9001 ─────────┘
```

Everything runs in Docker **except** the small GPU worker. Docker on macOS can't reach the Metal GPU, so the worker runs natively from a Python virtual environment. Nothing else is installed on the host. See `docs/ARCHITECTURE.md`.

## Requirements

- macOS on Apple Silicon (M1 or later), and Docker Desktop
- Python 3.10 or newer, only to create the worker's environment (`make setup-worker`). macOS's own `python3` is 3.9, which is too old for MLX. Install Python from python.org or with `brew install python`. If you already have `~/whisper-env` with `mlx-whisper`, it is reused.
- A Whisper MLX model. Two are supported, and you can download both in **System → Models**:
  - **Turbo** `mlx-community/whisper-large-v3-turbo` (1.6 GB): fast, the default
  - **Large-v3** `mlx-community/whisper-large-v3-mlx` (3.1 GB): slower, more accurate on names and terms
  Models go to `~/.lmstudio/models/` when LM Studio is installed, else to `~/Library/Application Support/Whisper ASR/models/`.
- Optional: Chrome or Brave, for recording call audio

## Quick start

```sh
git clone git@github.com:MohamedElsiddig/whisper-asr.git
cd whisper-asr
make init          # creates .env (random worker token); add provider keys later in the UI
make up            # asks on a fresh Mac: [1] app + local GPU worker (offers make setup-worker) or [2] app only
open http://localhost:9000
```

When no worker environment is found, `make up` asks how you want to run it. Your choice is remembered in `.env` as `SETUP_MODE`:
- **[1] App + local GPU worker:** it offers to run `make setup-worker` (Y/n), then starts both. If you say no, it prints the steps, and the app shows **Worker not set up** until you finish them.
- **[2] App only:** no local worker. Add a remote worker (for example a laptop with a GPU) under **System → Workers**. This Mac shows "not set up (app-only mode)".

To skip the question, run `make up MODE=app-only` (or `MODE=full`). Running `make setup-worker` later switches to full. Then open **System → Models** and download Turbo (and Large-v3 if you want it). There is no CPU-only worker.

**This machine (System → Workers):** `make up` also starts a small host helper (`worker/host-helper.sh`, plain `sh`, nothing installed; `make down` stops it). Through it the app's **This machine** card shows what it detected (OS, chip, memory, LM Studio and its models, the worker state) and can **Set up this Mac as a worker** (a Python env in `.worker-env/` in the app folder, ~2 min, or reuse an existing `~/whisper-env`), start or stop the worker, or **Remove worker from this machine** (removes `.worker-env/` only; models, recordings and jobs stay). The helper only accepts a fixed list of actions from the local app, through `run/helper/requests/`.

**No speech on your mic:** for call recordings (2 channels) where your microphone picked up nothing real, the job says "No speech detected on your mic" instead of showing invented lines; the hidden lines can still be shown.

**Choosing a model:** System → Models sets the default for final transcripts and for Live (both Turbo by default). You can also pick the model per upload or recording, next to Language and Worker. To compare, open a finished job and run it again with the other model (**Compare**). It shows the % of words that differ and the changed names. **Use Large-v3 transcript** (or Turbo) swaps the transcript and keeps the old one as a variant; the original is never deleted.

| Command | What it does |
|---|---|
| `make up` / `make down` / `make restart` | Start, stop or restart the app and the worker |
| `make status` / `make logs` | Health and logs |
| `make setup-worker` / `make uninstall-worker` | Create or remove the worker's Python env (`.worker-env/`; `~/whisper-env` is never removed). `DRY_RUN=1` previews |
| `make helper-start` / `make helper-stop` | Start or stop the host helper by hand (`make up` / `make down` do it) |
| `make test` | Backend tests (in Docker) |
| `make reset-password` | Clear the optional access password (recovery: forgotten password or lockout) |
| `make dev` | Hot-reload dev mode (uvicorn + Vite on :5173) |
| `make clean` | Stop and **delete all data** (jobs, audio, provider keys). Asks first. |

The app binds to **127.0.0.1 only** by default. Provider keys are stored in the app's Docker volume and are never shown again in full. `.env` is git-ignored.

### On your local network (optional access password)

To use the console from a phone or another computer, set `APP_BIND=0.0.0.0` in `.env` and run `make up` again. That exposes the app to the whole LAN, so **set an access password first** (Settings, or `PUT /api/settings`). Without one, the UI is open to anyone on the network.

- Once a password is set, the whole app needs it: the UI and static files, `/docs`, `/api` (including the live events stream), `/mcp`, `/v1` and `/openai/v1`. Browsers show the standard HTTP Basic dialog: any username, the password as the password.
- OpenAI-compatible clients use the same password as the API key: `Authorization: Bearer <password>`, or `curl -u <password>: …`. `GET`/`HEAD /v1/models` stays public so healthchecks work.
- Requests from inside the container (loopback) are exempt: the Docker healthcheck and the stdio MCP proxy. Set `AUTH_TRUST_LOOPBACK=0` to turn that off, and also when the container shares the host's network namespace (`network_mode: host`) — then every local request looks like loopback and the bypass protects nothing. The same applies to anything that reaches the gateway address, e.g. LM Studio or Claude Code on the host using `http://localhost:9000/mcp`: they must send the header too (see "Use it from other tools").
- `APP_PASSWORD` in `.env` seeds the password on first boot only. Setting or clearing it in Settings then wins on later boots. `make reset-password` clears it if you are locked out; after 10 failed attempts from one address in 5 minutes that address gets `429 Too Many Requests` for a while.
- This protects the **app**. The worker ports (native `127.0.0.1:9001`, CUDA `9000`) are not covered. Traffic is plain HTTP — the Basic header is base64, not encryption — so use it on a trusted LAN, or put the app behind HTTPS (see `docs/ARCHITECTURE.md` §8).

## Use it from other tools

**OpenAI SDK / curl**
```sh
curl http://localhost:9000/v1/audio/transcriptions -F file=@meeting.m4a -F model=whisper-large-v3-turbo
```

**Groq-compatible clients (e.g. Hermes Agent)**
```
GROQ_BASE_URL=http://localhost:9000/openai/v1
GROQ_API_KEY=local        # any value, or the access password if one is set
```

**MCP**
- Claude Code: `claude mcp add --transport http whisper-asr http://localhost:9000/mcp`
- Claude Desktop (no host installs):
  ```json
  "whisper-asr": {"command": "/usr/local/bin/docker", "args": ["exec", "-i", "whisper-asr-app-1", "python", "-m", "whisper_app.mcp_stdio"]}
  ```
- LM Studio `mcp.json`: `"whisper-asr": {"url": "http://localhost:9000/mcp"}`

With an access password set, add the header to the HTTP clients above (the stdio proxy needs nothing):
```sh
claude mcp add --transport http whisper-asr http://localhost:9000/mcp --header "Authorization: Bearer <password>"
```
```json
"whisper-asr": {"url": "http://localhost:9000/mcp", "headers": {"Authorization": "Bearer <password>"}}
```
The streamed-HTTP MCP server runs on the host, so its requests reach the container through the Docker
gateway rather than loopback: without the header they get `401`. All host-originated clients share that one
source address, so a handful of wrong passwords there locks out every host client (not the LAN, which keeps
its own addresses) for a few minutes.

Tools: `transcribe`, `get_transcript`, `list_jobs`, `generate_documents`, `get_document_instructions`, `save_document`, `health`.

## Repository layout

| Path | Contents |
|---|---|
| `app/` | FastAPI backend, queue, chunking, filters, live sessions, MCP, document generation (+ tests) |
| `worker/` | Native MLX worker, supervisor, setup script and host helper |
| `worker/cuda/` | Linux/NVIDIA (CUDA) worker + its own dashboard, vendored from the homelab repo. Runs on the laptop with the app (P7 in progress): Turbo + Large-v3, one model resident, VRAM and model download from the console. See `docs/HANDOFF.md` → "P7 built" |
| `web/` | React + Vite + TypeScript console (+ tests) |
| `docs/` | Architecture, API contract, document prompts, handoff notes, progress checklist |
| `design/whisper-ui/` | Design review: mockups, spec, owner decisions, review tooling (runs in Docker) |
| `design/dashboard/` | Design record for the CUDA worker's dashboard (implemented; source in `worker/cuda/static/`) |

## Status

Work in progress. See `docs/whisper-asr-checklist.md` for what's done and what's planned: speaker diarization, Google Meet and Teams import, and Groq and OpenAI transcription engines. A choice of local models (Turbo / Large-v3) with A/B compare is built (P3.7).
