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
  `LD_LIBRARY_PATH` to the venv's `nvidia/cublas/lib`, `nvidia/cudnn/lib` and `nvidia/cuda_runtime/lib`;
  without it the base image's whisper (or llama.cpp) fails at import.
- **No diarization** — no speaker labels, regardless of provider.

## Built-in text model (#44, stage 1 of 2)

The clean-up / translation model (Qwen2.5-3B-Instruct Q4_K_M by default, 7B only on a ≥ 16 GB card) runs
**inside this image** with llama.cpp (`llama-cpp-python==0.3.16`, pinned prebuilt CUDA wheel) — nothing is
installed on the host. Weights are GGUF files under `./models/text` (= `/models/text`, `TEXT_MODELS_DIR`),
so a rebuild never re-downloads them.

`GET /health` and `GET /api/system` carry an additive `text_model` block: `band`
(`off|swap|room|unknown`), the exact `reason` sentence the console shows, the card's
`total_mb/free_mb/used_mb`, the thresholds (`min_total_mb` 6000, `tight_total_mb` 11500,
`large_total_mb` 16000, `headroom_mb` 4500 — all overridable with `TEXT_*_MB`), `whisper_mb` (the resident
Whisper's weights: what a swap gives back right now), `whisper_worst_mb` (the largest installed one — the
band is decided from this so it never flickers with `large-v3` installed), `whisper_need_mb` (+ its CUDA
context), `runtime`, `models[]` (`installed`/`verified` = size matches; `checksum_checked` stays false
until a download hashes the file) and `unload_whisper`/`unload_default`. **The worker owns the bands; the
app only renders them.** The last readable card is remembered, so one timed-out `nvidia-smi` cannot flip a
polled `/health` to `unknown`.

Stage 1 ships the decision and the runtime, not the routes: `supported` stays `false` until stage 2
registers `POST /text/generate` (`textruntime.WIRED`), so no client is offered a button that cannot answer.
`textruntime.py` already holds the lazy load/unload, the 5-minute idle unload and the GPU lock it shares
with Whisper — two models are never *running* at once.

```bash
# worker tests (no GPU, no network): a throwaway container, never `docker compose up`
cd worker/cuda
docker build -f Dockerfile.api -t whisper-asr-api:local .
docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
  whisper-asr-api:local -m unittest discover -s tests -v
```

## Files

- `docker-compose.yaml` — service definition (GPU, port 9000, healthcheck)
- `Dockerfile.api` — derived image: base `whisper-asr:cuda` + fastapi/uvicorn + the llama.cpp wheel
- `server.py` — the API (bind-mounted read-only into the container)
- `models.py`, `modelcache.py`, `downloader.py` — Whisper models: registry, LRU cache + VRAM pre-flight, downloads
- `textmodels.py`, `textruntime.py` — text-model registry, VRAM policy and runtime hook (stage 1, #44)
- `transcribe.py` — manual CLI fallback for long or one-off recordings
