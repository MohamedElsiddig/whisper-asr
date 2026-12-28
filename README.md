# Whisper ASR

A self-hosted transcription console for meetings, calls and voice notes. Speech runs on your own GPU (Apple Silicon via MLX, or NVIDIA via the CUDA worker); nothing leaves the machine unless you choose a cloud provider.

## Features

- **Transcription:** Whisper Turbo, plus optional Turbo · Arabic dialects and Cohere Transcribe 2 (the Mac runs the Whisper Turbo models only). Automatic language detection; Arabic and English are first-class.
- **Recording:** microphone and call audio (Slack, Meet, Teams) on separate You / Others channels; recordings survive reloads and crashes.
- **Live transcript:** text a few seconds behind the speaker, with marks and optional English subtitles.
- **Speakers:** who-spoke labels that remember voices across recordings.
- **Notes and documents:** AI summaries, Q&A over your notes, meeting notes or requirement specs (English or Arabic) and translations as HTML/PDF, summaries as PDF, using a local model (LM Studio, Ollama) or a cloud provider you allow.
- **Search:** by word or by meaning across all transcripts.
- **Dictation:** desktop apps for Linux (GTK) and macOS that type what you say at the cursor.
- **Integrations:** OpenAI/Groq-compatible API, MCP server, Home Assistant voice (Wyoming), and an LM Studio proxy.

## Architecture

```
Browser ──► app (Docker: FastAPI + React, queue, SQLite, ffmpeg) ──► GPU worker
             /api   /v1 (OpenAI-compatible)   /mcp                   MLX on macOS · CUDA on Linux
```

Everything runs in Docker except the MLX worker on macOS, which needs the Metal GPU. Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Requirements

- **macOS:** Apple Silicon and Docker Desktop; Python 3.10+ for the worker environment.
- **Linux:** Docker and an NVIDIA GPU with the NVIDIA Container Toolkit.
- Optional: Chrome or Brave for call recording; LM Studio or Ollama for local text features.

## Quick start

```sh
git clone git@github.com:MohamedElsiddig/whisper-asr.git
cd whisper-asr
make init     # creates .env
make up       # starts the app (on macOS it offers to set up the local worker)
make gpu-start   # Linux only: starts the CUDA worker
```

Open http://localhost:9000 (or the `APP_HOST_PORT` in `.env`) and download a model in **System → Models**.

## Common commands

| Command | Purpose |
|---|---|
| `make help` | List every command |
| `make up` / `make down` / `make restart` | Start, stop or restart |
| `make status` / `make logs` | Health and logs |
| `make test-all` | All test suites (in Docker) |
| `make tls` | Optional HTTPS for microphone access from other devices |
| `make reset-password` | Clear the access password |
| `make clean` | Stop and delete all data (asks first) |

## Security

The app listens on `127.0.0.1` by default. Before exposing it on your network (`APP_BIND=0.0.0.0`), set an access password in Settings; then give each client its own API key (System → Storage & access). Provider keys stay in the app's Docker volume and `.env` is git-ignored.

## API

```sh
curl http://localhost:9000/v1/audio/transcriptions -F file=@meeting.m4a -F model=whisper-large-v3-turbo
curl http://localhost:9000/v1/audio/translations   -F file=@arabic.m4a -F language=ar
```

`/v1/models` lists `large-v3-turbo`, `cohere-transcribe-2` and `large-v3-turbo-ar`; the last two run only when named. Translation is transcription followed by your text model, so it needs one configured. The retired names (`large-v3`, `parakeet` and their aliases) still work: they run Cohere, or Turbo where Cohere can't serve ([details](docs/API-CONTRACT.md#retired-model-names)).

MCP for Claude Code:

```sh
claude mcp add --transport http whisper-asr http://localhost:9000/mcp
```

Add `--header "Authorization: Bearer <key>"` when a password or key is required. Full reference: [docs/API-CONTRACT.md](docs/API-CONTRACT.md).

## Documentation

The full index is [docs/README.md](docs/README.md). The most used documents:

| Document | Contents |
|---|---|
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | Setup, network access and HTTPS, API keys, Home Assistant, dictation, testing |
| [docs/API-CONTRACT.md](docs/API-CONTRACT.md) | Every endpoint and its behaviour |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, job flow and security model |
| [dictate/linux/README.md](dictate/linux/README.md) · [dictate/mac/README.md](dictate/mac/README.md) | Dictation apps |
| [AGENTS.md](AGENTS.md) | Instructions for AI agents installing or checking the app |

## Repository layout

| Path | Contents |
|---|---|
| `app/` | FastAPI backend and tests |
| `web/` | React + TypeScript console and tests |
| `worker/` | MLX worker, host helper; `worker/cuda/` holds the CUDA worker |
| `dictate/` | Linux and macOS dictation apps |
| `tts/` | Text-to-speech companion |
| `deploy/` | Optional HTTPS proxy and compose overlays |
| `docs/` · `design/` | Documentation and design records |

## Third-party models

Speaker models (pyannote segmentation, NVIDIA TitaNet-S via sherpa-onnx) are bundled in the app image. Licences and sources: [THIRD_PARTY_MODELS.md](THIRD_PARTY_MODELS.md).
