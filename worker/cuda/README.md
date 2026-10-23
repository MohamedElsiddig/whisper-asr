# whisper-asr-api

OpenAI/Groq-compatible speech-to-text HTTP API in front of the local CUDA Whisper
model. Same GPU, same `large-v3-turbo` weights as `wyoming-whisper`, but spoken to
over HTTP instead of the Wyoming protocol — so Hermes (or anything else that speaks
the OpenAI audio API) can use it as an STT provider with no API key and no cloud call.

Runs on the **laptop `gpu-laptop`** (192.168.1.50) — GPU workloads live there.
Container `whisper-asr-api`, port **9000**, image `whisper-asr-api:local`
(derived from the existing `whisper-asr:cuda` image — no model download, it uses
the mounted HuggingFace cache under `./models`).

## Endpoints

| Method | Path                      | Notes                                                        |
|--------|---------------------------|--------------------------------------------------------------|
| POST   | `/v1/audio/transcriptions` | Groq/OpenAI field names: `file`, `model`, `language`, `prompt`, `response_format`, `temperature` |
| POST   | `/v1/audio/translations`  | Translates to English                                        |
| GET    | `/v1/models`              | Lists the resident model                                      |
| GET    | `/health`                 | `{"status":"ok","model":...,"device":"cuda",...}`            |

`response_format`: `json` (default), `text`, `srt`, `vtt`, `verbose_json`.
No auth — treat it as LAN-only.

## Usage

```bash
# health
curl -s http://192.168.1.50:9000/health

# transcribe Arabic, auto-detect language
curl -s http://192.168.1.50:9000/v1/audio/transcriptions \
  -F file=@note.ogg -F model=large-v3-turbo -F response_format=text

# force language
curl -s http://192.168.1.50:9000/v1/audio/transcriptions \
  -F file=@note.ogg -F language=ar -F response_format=verbose_json
```

Measured on the laptop RTX 4070: **20–27x realtime** (a 26.2-minute Arabic
recording → 58s, language `ar` auto-detected).

## Wiring Hermes to it

`~/.hermes/config.yaml`:

```yaml
stt:
  provider: openai
  language: ''                                  # auto-detect — see gotchas
  openai:
    base_url: http://192.168.1.50:9000/v1
    model: large-v3-turbo
    timeout: 900                                # default 60s caps ~30min of audio
```

A private `base_url` needs no API key.

## Operations

```bash
# from this repo (the homelab copy is frozen; do not run it there)
cd worker/cuda
docker compose up -d                     # start
docker compose logs -f --tail 50          # follow
docker compose down                      # stop
docker compose up -d --build             # rebuild after Dockerfile.api change
```

Model cache lives in `./models` (3.1 GB, gitignored) so recreates don't re-download.

## Gotchas

- **`stt.language` at the top level overrides every provider.** With `language: en`
  Arabic voice notes come back as English paraphrase. Set it to `''` to auto-detect.
- **Don't pin `temperature` to 0.0.** That disables faster-whisper's fallback
  schedule and produces repetition loops on OGG/Opus (Telegram's voice-note format).
  The server only forwards temperature when explicitly set.
- **One resident model, one GPU.** The `model` field picks the model per request
  (`large-v3-turbo` / `large-v3`), but only one stays in VRAM (`WHISPER_MAX_LOADED=1`):
  switching models unloads the other first, so the first request after a switch pays the
  load (a few seconds) and the GPU never holds two. Requests serialise — no batching.
  This is why the console's Live model is switchable but a switch evicts the other model.
- **Uploads cap at 200 MB** (`MAX_UPLOAD_MB`), roughly 27 minutes of 16 kHz mono.
  Longer recordings: chunk first, or run `transcribe.py` directly.
- **CUDA libs need the loader path.** The derived image sets
  `LD_LIBRARY_PATH` to the venv's `nvidia/cublas/lib` and `nvidia/cudnn/lib`;
  without it the base image's whisper fails at import.
- **No diarization** — no speaker labels, regardless of provider.

## Files

- `docker-compose.yaml` — service definition (GPU, port 9000, healthcheck)
- `Dockerfile.api` — derived image: base `whisper-asr:cuda` + fastapi/uvicorn
- `server.py` — the API (bind-mounted read-only into the container)
- `transcribe.py` — manual CLI fallback for long or one-off recordings
