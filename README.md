# Whisper ASR: local transcription console

A self-hosted transcription app for meetings, calls and voice notes. It runs **Whisper large-v3-turbo on your Mac's GPU** (Apple Silicon, MLX), keeps everything on your machine, and puts a web console, an OpenAI/Groq-compatible API and an MCP server on top.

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
- A Whisper MLX model, e.g. `mlx-community/whisper-large-v3-turbo` (1.6 GB). LM Studio can download it to `~/.lmstudio/models/`, or use the app's **Download** button.
- A Python virtual environment with `mlx-whisper` for the worker (default `~/whisper-env`)
- Optional: Chrome or Brave, for recording call audio

## Quick start

```sh
git clone git@github.com:MohamedElsiddig/whisper-asr.git
cd whisper-asr
make init     # creates .env (random worker token); add provider keys later in the UI
make up       # builds the app image, starts the app and the native worker
open http://localhost:9000
```

| Command | What it does |
|---|---|
| `make up` / `make down` / `make restart` | Start, stop or restart the app and the worker |
| `make status` / `make logs` | Health and logs |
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
| `worker/` | Native MLX worker, supervisor and watchdog |
| `web/` | React + Vite + TypeScript console (+ tests) |
| `docs/` | Architecture, API contract, document prompts, handoff notes, progress checklist |
| `design/whisper-ui/` | Design review: mockups, spec, owner decisions, review tooling (runs in Docker) |

## Status

Work in progress. See `docs/whisper-asr-checklist.md` for what's done and what's planned: speaker diarization, Google Meet and Teams import, Groq and OpenAI transcription engines, and a choice of local models.
