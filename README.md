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
| `make dev` | Hot-reload dev mode (uvicorn + Vite on :5173) |
| `make clean` | Stop and **delete all data** (jobs, audio, provider keys). Asks first. |

The app binds to **127.0.0.1 only**. Provider keys are stored in the app's Docker volume and are never shown again in full. `.env` is git-ignored.

## Use it from other tools

**OpenAI SDK / curl**
```sh
curl http://localhost:9000/v1/audio/transcriptions -F file=@meeting.m4a -F model=whisper-large-v3-turbo
```

**Groq-compatible clients (e.g. Hermes Agent)**
```
GROQ_BASE_URL=http://localhost:9000/openai/v1
GROQ_API_KEY=local        # any value
```

**MCP**
- Claude Code: `claude mcp add --transport http whisper-asr http://localhost:9000/mcp`
- Claude Desktop (no host installs):
  ```json
  "whisper-asr": {"command": "/usr/local/bin/docker", "args": ["exec", "-i", "whisper-asr-app-1", "python", "-m", "whisper_app.mcp_stdio"]}
  ```
- LM Studio `mcp.json`: `"whisper-asr": {"url": "http://localhost:9000/mcp"}`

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
