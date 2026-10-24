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
| GET    | `/health`                 | `{"status":"ok","model":...,"device":"cuda",...}`, plus the `text_model` block |
| POST   | `/text/generate`          | Clean-up / translation through the built-in text model (#44)  |
| POST   | `/text/unload`            | Drop the text model and hand its VRAM back                    |
| POST   | `/text/download`          | Download a GGUF (sha256-verified) · `/text/download/cancel`   |
| DELETE | `/text/model`             | Delete a downloaded GGUF (409 while loaded/downloading)       |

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

## Built-in text model (#44, stages 1–2)

The clean-up / translation model (Qwen2.5-3B-Instruct Q4_K_M by default, 7B only on a ≥ 16 GB card) runs
**inside this image** with llama.cpp (`llama-cpp-python==0.3.16`, pinned prebuilt CUDA wheel) — nothing is
installed on the host. Weights are GGUF files under `./models/text` (= `/models/text`, `TEXT_MODELS_DIR`),
so a rebuild never re-downloads them.

`GET /health` and `GET /api/system` carry an additive `text_model` block: `band`
(`off|swap|room|unknown`), the exact `reason` sentence the console shows, the card's
`total_mb/free_mb/used_mb` (≤ 3 s old: the same cached `nvidia-smi` as the KPI strip), the thresholds
(`min_total_mb` 6000, `tight_total_mb` 11500, `large_total_mb` 16000, `headroom_mb` 4500 — all
overridable with `TEXT_*_MB`), `whisper_mb` (the resident Whisper's weights: what a swap gives back right
now), `whisper_worst_mb` (the largest installed one — the band is decided from this so it never flickers
with `large-v3` installed), `whisper_need_mb` (+ its CUDA context), `runtime`, `models[]` (`installed` =
size matches, `checksum_checked` = a real sha256 was made after a download), `download` (status/bytes/
total/error) and `unload_whisper`/`unload_default`. **The worker owns the bands; the app only renders
them.** The last readable card is remembered, so a timed-out `nvidia-smi` cannot flip a polled `/health` to
`unknown`.

What stage 2 adds is the lifecycle, all on the **same `_model_lock` as a transcription** (Whisper and the
text model are never running together):

- `POST /text/generate {system, user, max_tokens?, model?, unload_whisper?}` → `{text, model, sec,
  evicted_whisper, risk}`. On a `swap` card Whisper is released first (that is what makes an 8 GB card
  work) and the response says so; `unload_whisper:false` is honoured and answers `risk:true`. It waits at
  most `TEXT_WAIT_S` (20 s) for the GPU, then answers `409 busy`. `507` carries `need_mb`/`free_mb`/
  `holders` plus the card's own copy, `503` means the GGUF is not on disk, `500` a generation error.
  The body is bounded by the **active context** (below): too long for it is `413` with the real limit in
  the message, never a silent truncation. On a `swap` card whose free VRAM cannot be read, the request is
  **refused with 507** instead of loading blind (a ggml allocation failure aborts the process).
- **Context (`TEXT_N_CTX`, 8192 / 16384 / 32768, default 16384).** One value decides the llama.cpp context
  *and* every limit derived from it: the longest accepted `user` (with an empty system: 15 360 / 31 744 /
  64 512 characters, past which the answer is `413`) and the reply ceiling `n_ctx - prompt`. The KV cache is the only part of the footprint
  that grows with it. **Measured**, not textbook: on the real 3B GGUF the loaded footprint was 2623 / 3171 /
  4291 MB above the idle card at 8K / 16K / 32K, i.e. ~71 KB per token (llama.cpp keeps a transposed V
  buffer and pads the KV width, so the naive two-tensor f16 figure of 36 KB/token would under-state a 32K
  load by ~850 MB — and `need_mb` is what the 507 pre-flight trusts). The 7B is an estimate at the same
  per-KV-element cost (1.556× the 3B's):

  | context | 3B `kv_mb` | 3B peak | 7B `kv_mb` | 7B peak |
  |---|---|---|---|---|
  | 8192  | 576  | 2636 MB | 896  | 5978 MB |
  | 16384 | 1152 | 3212 MB | 1792 | 6874 MB |
  | 32768 | 2304 | 4364 MB | 3584 | 8666 MB |

  `/health` publishes the choice, not just the number: `text_model.n_ctx`, `max_input_chars` (the hard
  413 bound), **`safe_batch_chars`** (what the console batches to — it still leaves room for the
  `1024 + len // 2` reply the app asks for: 6 912 / 15 104 / 31 488 characters with an empty system),
  `context_options: [{n_ctx, kv_mb, total_mb, default, active}]` and `text_model.runtime.n_ctx`.
  Both character figures shrink by half a character per character of `system`, and nothing on either side
  invents its own copy.
- `POST /text/unload` → `{ok, loaded:false, freed_mb, was_loaded}` (idempotent; `freed_mb` is the real
  `nvidia-smi` delta, 0 when nothing was loaded).
- `POST /text/download`, `/text/download/cancel`, `DELETE /text/model`: file-by-file from the Hub's
  `resolve/main/<file>`, a live `bytes` progress, **sha256 checked before the rename**, a `.verified.json`
  marker, cancel deletes the `.part`. `202` when a download starts, `200` when the model is already
  installed. The stream is cut off at the pinned size (a broken server cannot fill the volume) and a
  network/disk error deletes the `.part` too, never leaving gigabytes behind; a retry skips the shards this
  process already fetched and verified. `DELETE` takes the GPU lock for at most `TEXT_DELETE_WAIT_S` (2 s,
  then `409`) so the loaded-re-check and the `rmtree` cannot race a load, and it answers `409` while loaded
  or downloading (and 500, never a fake `ok`, on a read-only volume). The 7B is refused below 16 GB with
  `7B needs 16 GB VRAM — this card has 8.0 GB.` One download at a time; nothing is fetched from the network
  unless that route is called.
- Idle unload after `TEXT_IDLE_UNLOAD_MIN` (5) minutes; `TEXT_MODEL` picks the default row.

```bash
# worker tests (no GPU, no network): a throwaway container, never `docker compose up`
cd worker/cuda
docker build -f Dockerfile.api -t whisper-asr-api:local .
docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
  whisper-asr-api:local -m unittest discover -s tests -v

# one clean-up on the real GPU (a one-off container on another port; the live worker is untouched)
docker run -d --rm --name text-stage2-check --gpus all -p 127.0.0.1:9099:9000 \
  -v "$PWD/models/text:/models/text:ro" -e TEXT_MODELS_DIR=/models/text -e WHISPER_PRELOAD=0 \
  whisper-asr-api:local
curl -s -X POST http://127.0.0.1:9099/text/generate -H 'content-type: application/json' \
  -d '{"system":"Fix spelling only.","user":"[1] teh meetting is on Thurday","max_tokens":48}'
docker stop text-stage2-check
```

## Files

- `docker-compose.yaml` — service definition (GPU, port 9000, healthcheck)
- `Dockerfile.api` — derived image: base `whisper-asr:cuda` + fastapi/uvicorn + the llama.cpp wheel
- `server.py` — the API (bind-mounted read-only into the container)
- `models.py`, `modelcache.py`, `downloader.py` — Whisper models: registry, LRU cache + VRAM pre-flight, downloads
- `textmodels.py`, `textruntime.py`, `textdownloader.py` — text-model registry, VRAM policy, llama.cpp
  runtime (load/generate/unload/idle) and the sha256-verified downloader (#44)
- `transcribe.py` — manual CLI fallback for long or one-off recordings
