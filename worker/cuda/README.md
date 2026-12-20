# CUDA worker

> **Purpose:** Run, secure, deploy and test the Linux NVIDIA speech-to-text worker. · **Audience:** operators, developers, agents · **Status:** current

The CUDA worker is an OpenAI/Groq-compatible speech-to-text HTTP API on an NVIDIA GPU, with optional built-in text and text-to-speech models.

## Overview

- Uses the same GPU and the same `large-v3-turbo` weights as `wyoming-whisper`, but over HTTP instead of the Wyoming protocol.
- Container `whisper-asr-api`, port **9000**, image `whisper-asr-api:local`, derived from the `whisper-asr:cuda` image (`Dockerfile.base`). The model cache is mounted from `./models`, so recreates do not re-download.
- The console registers it as **GPU worker (this machine)**. External clients should call the app, not this port (see [Using it from other clients](#using-it-from-other-clients)).
- Example host in this guide: `gpu-laptop` at 192.168.1.50.
- Measured on an RTX 4070 Laptop: 20–27× realtime (a 26.2-minute Arabic recording in 58 s, language auto-detected).

## Endpoints

| Method | Path | Notes |
|---|---|---|
| POST | `/v1/audio/transcriptions` | Groq/OpenAI fields: `file`, `model`, `language`, `prompt`, `response_format`, `temperature` |
| POST | `/v1/audio/translations` | Translates to English (Whisper only; Parakeet answers `400 task_unsupported`) |
| GET | `/v1/models` | Lists the resident model |
| GET | `/health` | `{"status":"ok","model":…,"device":"cuda",…}` plus the `text_model`, `idle` and `tts` blocks |
| POST | `/download`, `/download/cancel`, `/download/convert` | Speech model downloads |
| DELETE | `/models/{id}` | Remove a speech model from disk |
| POST | `/text/generate` | Clean-up and translation through the built-in text model |
| POST | `/text/unload` | Unload the text model and free its VRAM |
| POST | `/text/download`, `/text/download/cancel` | Download a GGUF (sha256-verified) |
| DELETE | `/text/model` | Delete a downloaded GGUF (`409` while loaded or downloading) |
| POST/DELETE | `/text/custom/inspect`, `/text/custom/model` | Custom Hugging Face GGUF models |
| POST | `/tts/speak` | Text-to-speech: streamed 24 kHz mono s16le PCM |
| GET | `/tts/models` | TTS rows, download and child state; also `/tts/download`, `/tts/load`, `/tts/unload`, `DELETE /tts/model` |
| POST | `/config` | Idle unload per kind (see [Idle unload](#idle-unload)) |
| GET | `/api/stats`, `/api/system` | Dashboard feeds |

`response_format`: `json` (default), `text`, `srt`, `vtt` or `verbose_json` (adds `language_probability` and the top-5 `language_probs`).

## Usage

```bash
# health (omit the header when WORKER_TOKEN is empty on the worker)
curl -s -H "X-Worker-Token: $WORKER_TOKEN" http://192.168.1.50:9000/health

# transcribe, auto-detect the language
curl -s -H "X-Worker-Token: $WORKER_TOKEN" http://192.168.1.50:9000/v1/audio/transcriptions \
  -F file=@note.ogg -F model=large-v3-turbo -F response_format=text

# force the language
curl -s -H "X-Worker-Token: $WORKER_TOKEN" http://192.168.1.50:9000/v1/audio/transcriptions \
  -F file=@note.ogg -F language=ar -F response_format=verbose_json
```

### Operations

Run these from this repository (the homelab copy is frozen; do not run it there):

```bash
cd worker/cuda
docker compose --env-file ../../.env up -d   # start (the token lives in the repo .env)
docker compose logs -f --tail 50             # follow
docker compose down                          # stop
docker compose up -d --build                 # rebuild after a Dockerfile.api change
```

`make gpu-start` (or `sh worker/setup.sh gpu-start`) also starts it with the right environment. The model cache in `./models` (about 3.1 GB, git-ignored) survives recreates.

### Setting up another machine

The app prints one command for a second machine:

```bash
curl -fsSL http://192.168.1.50:8010/api/worker/install.sh | sh -s -- \
  --code KITE-7M42 --app http://192.168.1.50:8010 --image <PUBLISHED_WORKER_IMAGE>
```

That machine runs `worker/agent/install.sh`, which:

1. Checks Docker, compose, the driver, the NVIDIA toolkit, disk and port.
2. Gets a token issued by the app (never a `WORKER_TOKEN` copied from this repo) and writes it to `worker/cuda/.env` (mode 600).
3. Starts the worker, waits for `/health` with the token, downloads the model and reports its address back so the app adds the row.

- `--image` (or `WORKER_IMAGE=` in its environment) is written to `.env` as `WORKER_IMAGE`; the agent then runs `docker compose pull whisper-asr-api` and `up -d --no-build`, so nothing is built. Without it, `up -d` builds from `whisper-asr:cuda`, which a fresh machine does not have.
- `--uninstall` (no code) stops the container and removes the `.env` it wrote; the model cache and `./data` stay unless `--purge`.
- The steps and failure messages are in [API-CONTRACT.md](../../docs/API-CONTRACT.md) → "Remote worker setup".

The app image is pulled the same way: `APP_IMAGE=<published app image> docker compose pull app`.

### Published image

`mohamedelsiddig/whisper-asr-cuda-worker:latest` (linux/amd64, about 6.1 GB uncompressed, 3.2 GB compressed). Its llama.cpp kernels are compiled for **sm_89** (Ada, RTX 40-series).

Neither image contains secrets or large state: both `.dockerignore` files exclude `.env`/`.env.bak`, `.gguf` weights, `models/`, `data/`, `audio/`, `shots/`, `run/` and `Downloads/`. A bare `.env` rule covers only the context root, so the nested folder has its own rule. Run `python3 scripts/check_build_context.py` before publishing (`--self-test` checks the checker).

### Building for another GPU

The build compiles llama.cpp for one architecture at a time (`CUDA_ARCHS`, default `89`):

```bash
docker build --build-arg CUDA_ARCHS=86 -f worker/cuda/Dockerfile.api -t whisper-asr-api:local worker/cuda
CUDA_ARCHS=86 docker compose -f worker/cuda/docker-compose.yaml build whisper-asr-api   # what the agent does
```

- `86` Ampere, `89` Ada, `90` Hopper, `89;86` for a machine with two kinds of card.
- The agent reads the card (`nvidia-smi --query-gpu=compute_cap`), builds with it and saves `CUDA_ARCHS` to `worker/cuda/.env`; `--cuda-archs` overrides.
- A non-Ada machine builds its own image and needs `whisper-asr:cuda` (`Dockerfile.base`) locally.
- Whisper (CTranslate2) runs on any NVIDIA card; only the built-in text and TTS models need matching kernels. The agent warns when it must use the sm_89 image on another card.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `WORKER_TOKEN` | from `make init` | Required on every API route when set (see [Security](#security)) |
| `WHISPER_BIND` | `0.0.0.0` | Interface uvicorn binds inside the container |
| `WORKER_HOST_BIND` | `0.0.0.0` | Host side of the published port (exported by `worker/setup.sh gpu-start`) |
| `WORKER_IMAGE` | `whisper-asr-api:local` | Image compose runs |
| `CUDA_ARCHS` | `89` | GPU architecture for the llama.cpp build |
| `MAX_UPLOAD_MB` | `200` | Upload cap (about 27 minutes of 16 kHz mono) |
| `WHISPER_MAX_LOADED` | `1` | Whisper models resident at once |
| `WHISPER_CUDA_CONTEXT_MB` | learned | Overrides the CUDA-context credit in the VRAM pre-flight (capped at 900) |
| `WHISPER_PRELOAD` | — | `0` skips loading Whisper at start |
| `WHISPER_IDLE_UNLOAD_MIN` | `5` | Speech model idle timer |
| `TEXT_IDLE_UNLOAD_MIN` | `5` | Text model idle timer |
| `TTS_IDLE_UNLOAD_MIN` | `30` | TTS model idle timer |
| `DATA_DIR` | `./data` | Holds `idle.json` |
| `PARAKEET_PROVIDER` | `auto` | `auto`, `cuda` or `cpu` |
| `PARAKEET_CPU_MAX_S` | `30` | Longest clip `auto` runs on the CPU |
| `TEXT_MODEL` | registry default | Default built-in text model |
| `TEXT_MODELS_DIR` | `/models/text` | GGUF folder (`./models/text`) |
| `TEXT_N_CTX` | `16384` | Text model context: 8192, 16384 or 32768 |
| `TEXT_WAIT_S` | `20` | Wait for the GPU before `409 busy` |
| `TEXT_DELETE_WAIT_S` | `2` | GPU lock wait for a delete |
| `TEXT_READY_TIMEOUT_S` | `120` | Text child start limit |
| `TEXT_RUNTIME_RESERVE_MB` | `300` | VRAM margin for every text row |
| `TEXT_*_MB` | see [Built-in text model](#built-in-text-model) | Band thresholds |
| `TEXT_CUSTOM_MAX_FILE_MB`, `TEXT_CUSTOM_TOTAL_MB`, `TEXT_CUSTOM_MAX_MODELS` | 12 GiB, 24 GiB, 5 | Custom model caps |
| `TEXT_SUPPORTED_ARCHES` | built-in table | Replaces the supported GGUF architecture list |
| `LLAMA_TEXT_PORT` | `10481` | Loopback port of the text child |
| `TTS_READY_TIMEOUT_S` | `60` | TTS child start limit |
| `TTS_MAX_CHARS` | `600` | TTS text limit |
| `TTS_MODELS_DIR` | — | TTS weights folder |

## Security

### Token

- `WORKER_TOKEN` (repo `.env`, generated by `make init`) is required on every API route: `/health`, `/v1/*`, `/api/*`, `/download*`, `/config`, `/models/*`, `/text/*`, `/tts/*`, `/openapi.json`, `/docs`. Missing or wrong → `401 {"error": "unauthorized"}`. One middleware does the check, so new routes are protected by default.
- Send it as `X-Worker-Token: <token>` (one line, no `Bearer`) or as `Authorization: Bearer <token>`. Both spellings carry the same secret.
- Both travel as plain HTTP on the LAN. They stop casual use, not someone who can sniff the network.
- With `WORKER_TOKEN` unset the worker is unauthenticated, and startup logs it as a risk.
- Tokens under 16 characters are accepted but logged as a `SECURITY:` warning. (The MLX worker refuses to start with one.) Rotate it in `.env` and restart.
- Non-ASCII or control characters cannot travel in a header; startup reports them as a `SECURITY:` risk. Use printable ASCII.
- Rejections are logged as `401 GET /health from <address>`, never the header or token, at most one line per minute per burst (`+N more since the last line`).

### Public paths

- Only exactly `/`, `/favicon.ico` (which returns 404) and `/static/` paths without `.`/`..` segments are public. The path is decoded but never collapsed, so `/models/../../../static/unload` stays protected.
- `/dashboard` is public: its signed ticket is its own credential.

### The app's worker row

- On Linux nothing needs pasting. **GPU worker (this machine)** is filled from `.env` `WORKER_TOKEN` on every app boot while the row has no token (`WorkerStore.seed_local_cuda_token`). The log says `local CUDA worker row <id>: token filled from WORKER_TOKEN (.env)`.
- A token typed into that row is never overwritten. If it differs from `.env`, the app logs a warning and the console shows `auth failed` until they match.
- Rows for other machines are never touched. The MLX worker's "This Mac" row mirrors `.env`.
- The native row sends `X-Worker-Token`; the `openai_compatible` row sends `Authorization: Bearer`.

### Binding

- `WHISPER_BIND` must be `0.0.0.0` inside the container; the app reaches the worker through `host.docker.internal:9000`.
- Keep `WORKER_HOST_BIND` at `0.0.0.0` while the app runs in Docker: `host.docker.internal` resolves to the host's gateway address, which a `127.0.0.1` publish refuses ("worker offline"). Publish on loopback only when the app runs natively on the same host. The token, not the bind, protects the port.
- Startup logs the effective bind and auth mode, and warns when the API is open on the LAN without a token.
- The compose healthcheck and the image's `HEALTHCHECK` send `X-Worker-Token` when it is set.

### Starting by hand

`worker/setup.sh gpu-start` exports `WORKER_TOKEN`, `WHISPER_BIND` and `WORKER_HOST_BIND` from the repo `.env`. It is called by the host helper's `start_gpu` action (the **Set up this machine as a GPU worker** button) or by hand. Compose reads only its own folder, so a bare `docker compose up -d` in `worker/cuda` starts **unauthenticated** on every interface. Always pass `--env-file ../../.env`.

## Deploying a change

The modules are copied into the image, so `--force-recreate` alone deploys nothing: rebuild. The app must carry the token before the worker requires it, so deploy in this order:

```bash
# 1. The app first: its boot fills the local CUDA row with WORKER_TOKEN from .env.
docker compose up -d --build app

# 2. The worker, rebuilt (gpu-start only builds when the image is missing).
cd worker/cuda
docker compose --env-file ../../.env up -d --build whisper-asr-api

# 3. Post-check from the host: 401 without the header, 200 with it.
set -a; . ../../.env; set +a
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9000/health                                     # 401
curl -s -o /dev/null -w '%{http_code}\n' -H "X-Worker-Token: $WORKER_TOKEN" http://127.0.0.1:9000/health  # 200
```

| Symptom | Cause |
|---|---|
| `200` from the first command | The token never reached the container. Check `.env` and `docker inspect whisper-asr-api --format '{{.Config.Env}}'`. |
| `401` from the second | The shell's token differs from the container's. Re-source `.env`. |
| Console shows `auth failed`, both checks pass | The app row and the worker disagree; the app logs `differs from WORKER_TOKEN in .env` at boot. |

The running container also bind-mounts `server.py` and `static/` into `/work`: a dashboard edit is live on reload and a `server.py` edit needs `docker restart whisper-asr-api`. A recreated container takes both from the image. A new module imported by `server.py` needs a recreate (`docker compose up -d --force-recreate`) or rebuild, since `docker restart` keeps the old mount list and fails with `ModuleNotFoundError`.

## Idle unload

Each model kind has its own **Unload when idle** timer, set from the console through `POST /config` and saved in `$DATA_DIR/idle.json` (`./data/idle.json`, git-ignored, survives a recreate).

| Kind | Covers | Key | Default |
|---|---|---|---|
| `whisper` | Every speech-to-text model (Whisper and Parakeet, one timer) | `whisper_idle_unload_min` | `WHISPER_IDLE_UNLOAD_MIN`, else 5 |
| `text` | The built-in text model | `text_idle_unload_min` | `TEXT_IDLE_UNLOAD_MIN`, else 5 |
| `tts` | The voice model child | `tts_idle_unload_min` | `TTS_IDLE_UNLOAD_MIN`, else 30 |

```bash
# set two timers (all-or-nothing: one bad value = 400 invalid_idle and nothing changes)
curl -s -X POST localhost:9000/config -H "X-Worker-Token: $WORKER_TOKEN" -H 'content-type: application/json' \
  -d '{"whisper_idle_unload_min": 60, "tts_idle_unload_min": "never"}'
# what is in force, per kind, with the countdown
curl -s localhost:9000/health -H "X-Worker-Token: $WORKER_TOKEN" | jq .idle
```

- Values: an integer 1–1440 minutes or `"never"`. Booleans, floats, 0, negatives and null are refused.
- `"never"` only switches the timer off. When Whisper, the text model or LM Studio needs the card, an idle model is still unloaded; a sentence being spoken never is.
- The saved value beats the env. `/health` → `idle` shows `saved` and each kind's `default`. A corrupt `idle.json` is read as "nothing saved"; a failed write answers `500 idle_not_saved`.
- `whisper_floor_min` (Live's keep-warm floor, 0–1440) is transient: never saved. While it is above 0, the whisper timer is `max(floor, setting)`.
- The legacy `{"idle_unload_min": n}` still works (0–1440, `0` = unload after every request) and is saved as the whisper value.
- Idle time counts from the end of the last request on a monotonic clock. A new value applies at once; the idle loop runs every 10 s.
- `POST /tts/unload?if_idle=1` stops the voice child only when idle: it never waits and answers `409 {"error":"speaking"}` during a sentence.
- Wire format: [API-CONTRACT.md](../../docs/API-CONTRACT.md) → "Idle unload per kind".

## Models

The `model` field picks the model per request (`large-v3-turbo`, `large-v3`, …). Only one Whisper model stays in VRAM (`WHISPER_MAX_LOADED=1`): a switch unloads the other first, so the first request after a switch pays the load. Requests are serialised; there is no batching.

### Parakeet

**Parakeet TDT 0.6B v2 by NVIDIA, CC-BY-4.0** (`istupakov/parakeet-tdt-0.6b-v2-onnx`, an ONNX conversion of `nvidia/parakeet-tdt-0.6b-v2`), run through `onnx-asr 0.12.0` and `onnxruntime-gpu 1.22.0`. Model id `parakeet-tdt-0.6b-v2` (aliases `parakeet-v2`, `parakeet`, the repo id). English only.

The Silero VAD (`istupakov/silero-vad-onnx`, MIT, 2 MB) downloads with it; without the VAD the model is not considered installed. The download allowlist must contain both repos, or `POST /download` answers `403` (the compose default lists both). Weights download at runtime into `./models`.

```bash
# what this worker will run, and on what
curl -s -H "X-Worker-Token: $WORKER_TOKEN" http://127.0.0.1:9000/health | python3 -I -c \
  'import json,sys; print([m for m in json.load(sys.stdin)["models"] if m["engine"] == "parakeet"])'
# download the file set + the VAD: 202; 400 unknown, 403 not allowlisted
curl -s -X POST -H "X-Worker-Token: $WORKER_TOKEN" -H 'content-type: application/json' \
  -d '{"model_id":"parakeet-tdt-0.6b-v2"}' http://127.0.0.1:9000/download
# transcribe English (200), and a refusal (400)
curl -s -H "X-Worker-Token: $WORKER_TOKEN" -F file=@clip.wav -F model=parakeet-tdt-0.6b-v2 \
  http://127.0.0.1:9000/v1/audio/transcriptions
curl -s -o /dev/null -w '%{http_code}\n' -H "X-Worker-Token: $WORKER_TOKEN" -F file=@ar.wav \
  -F model=parakeet-tdt-0.6b-v2 -F language=ar http://127.0.0.1:9000/v1/audio/transcriptions
```

| `PARAKEET_PROVIDER` | Behaviour |
|---|---|
| `cuda` | fp32 (2.51 GB) on `CUDAExecutionProvider`, CPU fallback for unsupported ops. Peaks at 3.7 GB VRAM for a command, up to 5.4 GB on a 900 s chunk. |
| `cpu` | int8 (661 MB) on the CPU only. No VRAM; own cache slot and lock, so a command answers while a Large-v3 chunk runs. |
| `auto` (default) | Clips up to `PARAKEET_CPU_MAX_S` (30 s) run on CPU int8; longer audio on GPU fp32 (VRAM plan 3800 MB, 5450 MB above 120 s). Keeps both file sets on disk (3.17 GB). |

- A long GPU run evicts Whisper first and answers `507 vram_insufficient` with `detail: "parakeet_long_audio"` rather than letting CUDA abort.
- With `auto`, an unreadable duration is planned as long (GPU). The CPU copy follows the `whisper` idle timer; unload and remove act on both copies.
- `POST /download` fetches both sets at the pinned revision and verifies the sha256 of every large file; a mismatch deletes only the mismatching files.
- The `/health` row publishes `provider`, `need_mb_long: 5450`, `long_audio_s: 120` and `cpu_max_audio_s: 30`, so the app never hard-codes them.
- Switching an existing worker to `auto` shows Parakeet as not downloaded until the int8 set is fetched.
- `language` other than `en`/empty answers `400 language_unsupported`; `task=translate` answers `400 task_unsupported`. The app routes non-English audio to Whisper.
- Parakeet adds about 0.88 GB to the image.

**Two settings that must stay:**

1. **VAD is mandatory and must feed short windows.** Without Silero, the TDT decoder silently returns an empty transcript on most inputs from about 4 s. Merging past 100 ms of silence makes it worse.
2. **`batch_size=1` is a correctness setting.** Batched decoding drops segments and changes text. At batch 1, a 900 s chunk decodes in 17.3 s (52× realtime) on fp32/CUDA. A segment that decodes to nothing is retried in halves (down to about 1 s) before it counts as silence.

### Arabic-dialect Whisper Turbo

Model id `large-v3-turbo-ar` (aliases `turbo-ar` and the repo id), shown as "Whisper Turbo · Arabic dialects": `oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2` (Apache-2.0, Turbo fine-tuned on 13 dialects, clips up to 30 s, no timestamps), pinned to revision `b12b09bc6601...` and its LFS sha256. It is an ordinary Whisper row (same idle timers, GPU lock and `WHISPER_MAX_LOADED`, about 2.4 GB VRAM) with three differences:

- **Converted on the worker.** `POST /download` fetches the 3.2 GB fp32 checkpoint, verifies it (`/health.download.phase` = `verifying`), converts it on the CPU to CTranslate2 float16 in a cancellable child (`phase` = `converting`, `ct2convert.py`), checks it loads with 128 mels and deletes the fp32 source. Result: `models--oddadmix--...-v2/ct2/` plus `source.json`, 1.6 GB.
- **Arabic only.** Any `language` other than `ar` answers `400 language_unsupported`; empty or `auto` becomes `ar`. Translation answers `400 task_unsupported`.
- **No vocabulary prompt.** `initial_prompt` is dropped (`promptable: false`).

Failure handling:

- A sha mismatch removes every partial file; a failed conversion removes only its own folders. Both set `download.status=failed` with `error`, the failing `phase`, `code` (`download_failed` | `checksum_mismatch` | `conversion_failed`) and `elapsed_s`.
- A failed conversion, or a cancel while converting, keeps the verified download. `POST /download/convert {"model_id": "large-v3-turbo-ar"}` converts again without downloading (`409 no_source` when nothing is kept); the row's `convertible` flag shows it is waiting.
- `DELETE /models/large-v3-turbo-ar` removes the folder.

### Built-in text model

The clean-up and translation model (Qwen3.5 2B by default) runs inside this image on the pinned `llama-server` binary, as a supervised child on loopback port `LLAMA_TEXT_PORT` (10481). Weights are GGUF files under `./models/text`, so a rebuild never re-downloads them.

- Child arguments: `-m <gguf> --alias <model id> -c <n_ctx> -b 2048 -ub 512 --reasoning off --reasoning-format none`. The empty `<think>` block is removed from every reply.
- Loading starts the child; unloading stops it (SIGTERM). A crash kills only the child, and the next request restarts it (backoff; at most 3 failures in 5 minutes, then `failed`).
- `runtime.package` is `llama-server` and `runtime.version` its build number. A child that cannot start for lack of VRAM answers `507`.
- The text model and Whisper share one GPU lock (`_model_lock`); they never run together.

**Bands.** `GET /health` and `GET /api/system` carry a `text_model` block. The worker decides the band; the app only renders it.

| Field | Meaning |
|---|---|
| `band` | `off`, `swap`, `room` or `unknown` |
| `reason` | The sentence the console shows |
| `total_mb`, `free_mb`, `used_mb` | The card, from the cached `nvidia-smi` (at most 3 s old) |
| `min_total_mb` 6000, `tight_total_mb` 11500, `large_total_mb` 16000, `headroom_mb` 4500 | Thresholds, overridable with `TEXT_*_MB` |
| `whisper_mb`, `whisper_worst_mb`, `whisper_need_mb` | Resident Whisper, largest installed Whisper (decides the band), and its need with CUDA context |
| `models[]` | `installed` (size matches), `checksum_checked` (sha256 verified after download) |
| `download`, `runtime`, `unload_whisper`, `unload_default` | State |

The last readable card is remembered, so a timed-out `nvidia-smi` does not flip `/health` to `unknown`.

**Routes**

- `POST /text/generate {system, user, max_tokens?, model?, unload_whisper?}` → `{text, model, sec, evicted_whisper, risk}`.
  - On a `swap` card Whisper is released first; `unload_whisper:false` is honoured and answers `risk:true`. If free VRAM cannot be read on a `swap` card, the request is refused with `507`.
  - Waits up to `TEXT_WAIT_S` for the GPU, then `409 busy`. `507` carries `need_mb`, `free_mb`, `holders` and a message; `503` means the GGUF is not on disk; `500` is a generation error.
  - Input too long for the context is `413` with the real limit, never silently truncated.
- `POST /text/unload` → `{ok, loaded:false, freed_mb, was_loaded}` (idempotent; `freed_mb` is the real `nvidia-smi` delta).
- `POST /text/download`, `/text/download/cancel`, `DELETE /text/model`:
  - Downloads file by file with live `bytes` progress, checks the sha256 before the rename, writes a `.verified.json` marker. `202` when started, `200` when already installed.
  - The stream is cut at the pinned size; a network or disk error deletes the `.part`. A retry skips shards already verified. One download at a time; nothing is fetched unless asked.
  - `DELETE` waits at most `TEXT_DELETE_WAIT_S` for the GPU lock (then `409`), answers `409` while loaded or downloading, and `500` on a read-only volume.
  - The 7B is refused below 16 GB: `7B needs 16 GB VRAM — this card has 8.0 GB.`
- Idle unload follows the `text` timer. `TEXT_MODEL` picks the default row.

**Context size** (`TEXT_N_CTX`: 8192, 16384 or 32768; default 16384). One value sets the llama.cpp context and every derived limit: the longest accepted `user` (with an empty system 15 360 / 31 744 / 64 512 characters, then `413`) and the reply ceiling `n_ctx - prompt`. Measured at about 71 KB per token:

| Context | 3B `kv_mb` | 3B peak | 7B `kv_mb` (estimate) | 7B peak (estimate) |
|---|---|---|---|---|
| 8192 | 576 | 2636 MB | 896 | 5978 MB |
| 16384 | 1152 | 3212 MB | 1792 | 6874 MB |
| 32768 | 2304 | 4364 MB | 3584 | 8666 MB |

The 2B row is calibrated from the child's measured 1538 / 1642 / 1850 MB at 8K / 16K / 32K (peak 1450 + 14 MB per 1K tokens, plus a 300 MB margin).

`/health` publishes `text_model.n_ctx`, `max_input_chars` (the hard `413` bound), `safe_batch_chars` (what the console batches to, leaving room for a `1024 + len // 2` reply: 6912 / 15 104 / 31 488 characters with an empty system), `context_options: [{n_ctx, kv_mb, total_mb, default, active}]` and `text_model.runtime.n_ctx`. Both character figures shrink by half a character per character of `system`.

### Custom models from Hugging Face

`textcustom.py` adds GGUF files you choose. They are stored in `/models/text/custom.json` next to the weights, merged into the registry at read time and listed after the built-in rows with `custom: true` / `group: "custom"`.

- `POST /text/custom/inspect {source?, repo, revision?}` → the repository's files, licence and caps.
  - `repo` accepts `owner/name`, `https://huggingface.co/owner/name` or `.../name/tree/<rev>`. File links and other hosts are refused, and nothing the caller typed is fetched directly.
  - Blocked files stay listed with a reason (too big, split, no checksum, unsupported architecture, not a text model). Vision projectors (`mmproj-*.gguf`) and other non-`model` types are blocked with `blocked_code: "not_model"`.
  - `404` no public repo, `422` no GGUF, `502` the Hub did not answer.
- `POST /text/custom/model {repo, file, revision, licence_ack: true}` → `202`, download starts. The entry is pinned to the commit sha resolved at add time and never selected automatically. A repository with no licence cannot be added; `other` + `license_name` is allowed with the acknowledgement.
- Caps: 12 GiB per file, 24 GiB total, 5 models (`TEXT_CUSTOM_MAX_FILE_MB`, `TEXT_CUSTOM_TOTAL_MB`, `TEXT_CUSTOM_MAX_MODELS`).
- `DELETE /text/custom/model?model=<id>` (**Remove from list**) drops the entry only; `409` while in memory, downloading or still on disk. **Remove from disk** stays `DELETE /text/model`.
- Store changes are locked read → re-check → write, so concurrent adds cannot lose an entry or both pass a cap.

Custom rows and safety checks:

- A custom row never publishes an invented peak: `vram_unknown`/`vram_estimated` are true and `peak_mb`, `need_mb`, `kv_mb`, `kv_mb_per_1k` are `null`. `min_total_mb` is the file size. A `/text/context` change answers `409` with `code:"context_unknown"`. It is never suggested and not gated by the card at download time.
- The GGUF header is read with one bounded ranged request (at most 2 MiB per file, 64 KiB windows, 12 files per inspect). Only GGUF v2/v3 is parsed. `SUPPORTED_ARCHITECTURES` matches this image's llama.cpp; `TEXT_SUPPORTED_ARCHES` replaces it.
- After a custom download, a CPU-only probe loads the file in the image's `llama-server` (no GPU, `-ngl 0`, 512-token context, 30 s). A definite refusal records `load_refused`, deletes the file and makes **Retry** answer `409`. No answer (timeout, missing binary, out of memory) changes nothing. A refusal recorded when the architecture was unknown is cleared once a newer worker supports it.
- Hub traffic uses one client: no proxy or `.netrc`, at most 5 redirects with every host checked first (huggingface.co and its CDN only), `Accept-Encoding: identity`, a 12 MiB JSON cap, and strict `206` ranged reads.
- `/health` and `/api/system` add `text_model.custom` (`used_mb`, `total_mb` (the cap), `models`, `max_models`, `max_file_mb`, `free_disk_mb`, `supported_architectures`). Custom rows carry `custom`, `group`, `revision`, `arch`, `context_length`, `licence_name`, `licence_url`, `vram_estimated`, `vram_unknown` and `blocked_reason`.
- On startup every `*.part` under `TEXT_MODELS_DIR` is deleted. The store is written atomically; a corrupt `custom.json` is read as empty. Entries without a 40-hex revision, a safe relative `.gguf` name or a sha256 are ignored.

## Text-to-speech

The worker can serve **LFM3-Audio 2B by LiquidAI** (LFM Open License v1.0): Q8_0 weights and the F16 audio projector from `LiquidAI/LFM3-Audio-2B-GGUF`, pinned to commit `02355c1a141e464a064f2ab2c276638dbcb7f38a` (sizes and sha256s in `ttsmodels.py`). English and Arabic, voices `male`/`female`, 24 kHz mono 16-bit, about 3.2 GB VRAM at `-c 8192`. The app's Home Assistant voices use the separate `tts-paradee` companion; this worker route has not been verified end to end on the GPU host.

It runs llama.cpp's `llama-server` (tag b11960, commit `8642541b255bfb5dc39cd351a178be09013a55d6`, `LLAMA_CPP_SHA`; the build fails on any other commit) as a child process on `127.0.0.1:10480`, never published:

```text
llama-server -m <Q8_0> -mm <mmproj F16> -c 8192 -ngl 999 -np 1 --host 127.0.0.1 --port 10480 --no-webui
```

No `temperature` is sent; output is deterministic per `seed` (default 424242).

```bash
# what is installed / running
curl -s -H "X-Worker-Token: $WORKER_TOKEN" http://127.0.0.1:9000/tts/models
# download (2.42 GB, sha256-verified, 202); 409 below a 6 GB card or while another download runs
curl -s -X POST -H "X-Worker-Token: $WORKER_TOKEN" -H 'content-type: application/json' \
  -d '{"model_id":"lfm3-audio-2b-q8"}' http://127.0.0.1:9000/tts/download
# speak: raw PCM (no WAV header), wrap it yourself
curl -s -X POST -H "X-Worker-Token: $WORKER_TOKEN" -H 'content-type: application/json' \
  -d '{"text":"مرحباً بك","voice":"female","lang":"ar","seed":424242}' \
  http://127.0.0.1:9000/tts/speak -o out.pcm
ffmpeg -f s16le -ar 24000 -ac 1 -i out.pcm out.wav
```

| Route | Answers |
|---|---|
| `GET /tts/models` | `{supported, reason, models:[{id,label,size_bytes,revision,installed,checksum_checked,vram_mb,loaded,…}], download:{…}, runtime:{state,model,since,restarts,reason,…}}` |
| `POST /tts/download {model_id}` | `202` started · `200` installed · `400` unknown · `409` `busy` / `refused` (card below 6 GB) |
| `POST /tts/download/cancel` | The state · `409` when nothing runs |
| `DELETE /tts/model {model_id, unload?}` (or `?unload=1`) | `200` · `409` `loaded`, `downloading`, `busy` · `404` not on disk |
| `POST /tts/load {model_id?}` | `200` · `404 model_missing` · `503 not_supported` · `507 {need_mb, free_mb}` · `502 child_failed` · `504 timeout` |
| `POST /tts/unload` | `{ok, loaded:false, was_loaded}`, also clears a `failed` child · `?if_idle=1`: `409 speaking` during a sentence |
| `POST /tts/speak {text, voice, lang, seed?, model_id?}` | `200` streamed `application/octet-stream`, `X-Sample-Rate: 24000`, `X-Evicted-Text-Model: 0/1`; auto-loads · `413 text_too_long` (over `TTS_MAX_CHARS`, 600) · `422` `unknown_voice`/`unknown_lang`/`empty_text`/`invalid_seed`/`invalid_text` · `409` `model_missing`/`busy` · `507` · `502` · `504` · `503` |

**Supervision** (`llamaserver.py`, shared with the text model):

- Own process group. Ready = `GET /health` 200 within `TTS_READY_TIMEOUT_S` (60 s, else `504`). Stop = SIGTERM, 5 s, then SIGKILL on the group.
- Crash restarts after 1/2/4 s, at most 3 in 5 minutes, then `failed` with the reason. The restart delay runs before the GPU lock is taken, so transcriptions do not wait behind it.
- Shutdown aborts a start at once. The `failed` state and restart budget survive idle unloads, switches and evictions; only `POST /tts/unload` (or a delete) clears them.
- Only the last 50 startup lines are kept, as the failure reason. The child's environment is an allowlist (`PATH`, `LD_LIBRARY_PATH`, `HOME`, `TZ`, `LANG`, `LC_*`, `CUDA_*`, `NVIDIA_*`); it never gets `WORKER_TOKEN`, proxies or provider settings.

**Behaviour**

- Validation happens in the worker: llama-server would speak an unknown voice as `female`, so the worker answers `422` first.
- The streamed WAV header is stripped: the worker checks `fmt ` = PCM 24000 Hz / 1 channel / 16 bit (anything else → `502`) and streams whole 2-byte samples only.
- The GPU lock is held only while VRAM is decided and the child starts; speech serialises on the TTS lock, so transcriptions do not queue behind a sentence.
- A load needs 3300 + 300 MB free. If short, the idle text model is unloaded; still short → `507`. Whisper is never evicted for speech.
- A transcription that does not fit stops the idle TTS child first, then the idle text model, then answers `507`. A sentence being spoken is never cut off.
- When `/text/generate` is short of VRAM, an idle TTS child is stopped; during speech the clean-up answers `507`. While the child runs, every `507` lists it in `holders` as `{"name": "tts:<id>", "mb": 3300}`.
- Idle unload follows the `tts` timer. Startup deletes `*.part` under `TTS_MODELS_DIR`; shutdown stops the child.
- **Privacy:** text goes only to the child; it is never logged (errors by type only), and a test checks every log record for a sentinel.
- `/health` adds `tts: {supported, installed, loaded, state, vram_mb}`. `supported: false` means the image has no `llama-server` (an older image, or the MLX worker).
- `llama-server` is built from source on Ubuntu 22.04 (glibc 2.35) because this image derives from `rhasspy/wyoming-whisper` (Debian 12, glibc 2.36) and the official binary needs glibc 2.39. A build-time `ldd` check fails the image if a library or symbol is missing.

## Dashboard

The worker serves its own statistics page at `http://<worker>:9000/` (static files in `static/`). It reports only: no upload, recording, request log, exports or history. The page loads without a token; its API calls need one.

- **Open console.** The rail brand, **Open console** link and topbar brand open the console at `http://<same hostname>:8010/`. Pass `?app=http://192.168.1.50:8010` once to point elsewhere; the choice is kept in `localStorage` (`whisper-asr-app-url`).
- **Polling.** `/api/stats` every 500 ms (KPIs, chart, live rate) and `/api/system` every 10 s (GPU card, model and runtime). Identical payloads are dropped before they reach the DOM. A request in flight makes the next tick skip.
- **Connection state.** `● Live` turns `Reconnecting…` after one failed poll; after three, the health pill reads `Unreachable` and values stay dimmed under a banner with **Retry now**. A hidden tab pauses polling.
- **Rates.** While a job runs, the tile and chart show `● N× live` from the in-flight reading, or `loading model`. Finished values are labelled with their window (`12.4× latest`, `peak 8.6× · last 30 finished jobs`).
- **`/docs` is protected**, and Swagger UI has no field for the header; use `curl`.

### Signing in

- **From the app (normal).** The app signs a 60-second single-use ticket (`POST /api/workers/{id}/dashboard-ticket`); `GET /dashboard?ticket=…` verifies the HMAC (keyed from `WORKER_TOKEN`), spends the ticket, sets an HttpOnly, SameSite=Lax, Path=/ cookie (`whisper_worker_session`, 12 h, `Secure` over HTTPS, no token inside) and redirects to `/`. The page shows **Signed in**.
- A bad, expired or replayed ticket gets `Open the app to start a new session.` The spent-ticket set is per process, so a restart could redeem an unspent ticket within its 60 s. Tickets are redacted from the access log.
- **Direct visit.** With `WORKER_TOKEN` set, the first `401` shows a **Worker token needed** gate with **Save token**. The token is stored in `localStorage` (`whisper-asr-cuda-worker-token`) only after the worker answers `200`, then sent as `X-Worker-Token`. It is never rendered, put in a URL or logged.
- A rejected paste with no working token keeps the gate, keeps the typed text and retries at most every 30 s. With a saved token that still works, the paste is refused in place and the saved token is kept.
- The header's **Token** button changes or forgets it. An unprotected worker shows no gate.
- Cookie-authenticated writes (anything but GET/HEAD) need `Sec-Fetch-Site: same-origin` or a matching `Origin`, else `403`. `POST /dashboard/logout` (**Sign out**) clears the cookie; rotating `WORKER_TOKEN` revokes every session.

### `/api/stats`

Older keys (`jobs_today`, `audio_s_today`, `failed_today`, `median_speed`, `peak_speed`, `jobs_total`, `series`) are unchanged. `series` holds the last 30 finished jobs, oldest first. Live keys:

| Key | Meaning |
|---|---|
| `active` | `null` when idle, else `{job_id, source: "api"\|"job", model, task: "transcribe"\|"translate", phase: "loading"\|"transcribing", started_at, audio_s, done_s, elapsed_s, speed, sampled_at}` |
| `gpu` | The last cached GPU block (`gpu`, `vram_used_mb`, `vram_total_mb`, `vram_free_mb`, `util_pct`, `temp_c`), or `null` until sampled |
| `gpu_sampled_at` | Epoch seconds of that sample. Over 30 s old, values are shown dimmed and dated. |
| `loaded_models` | Models resident in VRAM |
| `queue` | Requests waiting for the GPU |
| `uptime_s` | Seconds since start |

- During `phase: "loading"`, `audio_s` and `speed` are `null`.
- `speed` = `done_s / elapsed_s` (2 dp), where `done_s` is the end of the last produced segment and `elapsed_s` counts from GPU-work start, including the model load. It is `null` until both are non-zero. An old `sampled_at` reveals a stalled stream.
- The handler is an in-memory read that never calls `nvidia-smi`; `/api/system`, `/health` and the text routes refresh the cached GPU block.
- `GET 200` lines for `/api/stats` and `/api/system` are filtered from the access log; errors, `/health`, `/v1/*`, uploads and writes still log.

## Using it from other clients

Point clients such as Hermes at the **app** (`https://app.local/v1`, or its LAN address on `:8010`), not at this port. The app holds `WORKER_TOKEN`, the queue and the model choice, so the client needs no worker token and keeps working when the worker restarts or the token rotates.

For a standalone worker with no app in front, `~/.hermes/config.yaml`:

```yaml
stt:
  provider: openai
  language: ''                                  # auto-detect (see Gotchas)
  openai:
    base_url: http://192.168.1.50:9000/v1       # the /v1 suffix is required
    api_key: <WORKER_TOKEN>                     # the worker's token, not a provider key
    model: large-v3-turbo
    timeout: 900                                # the default 60 s caps about 30 min of audio
```

- `api_key` is required once `WORKER_TOKEN` is set; it is sent as `Authorization: Bearer`. Without it every call answers `401`.
- A client that cannot set a key needs a reverse proxy that adds `X-Worker-Token`. With `WORKER_TOKEN` empty (a loopback dev box), any placeholder works.

## Gotchas

- **Hermes `stt.language` at the top level overrides every provider.** With `language: en`, Arabic voice notes come back as English paraphrase. Use `''`.
- **Do not pin `temperature` to 0.0.** It disables faster-whisper's fallback schedule and causes repetition loops on OGG/Opus. The server forwards temperature only when set.
- **Uploads cap at 200 MB** (`MAX_UPLOAD_MB`). For longer recordings, chunk first or run `transcribe.py`.
- **CUDA libraries need the loader path.** The image sets `LD_LIBRARY_PATH` to the venv's `nvidia/cublas/lib`, `nvidia/cudnn/lib` and `nvidia/cuda_runtime/lib`; without it Whisper or llama.cpp fails at import.
- **No diarisation.** The worker returns no speaker labels.
- **A dead CUDA context is not an OOM.** `RuntimeError: parallel_for failed: cudaErrorInvalidDevice: invalid device ordinal` means the context is gone. The worker reloads the model and retries once; a second failure is `500`, while a real `vram_insufficient` is `507`. `/health` → `context_recovery: {count, model, reason, at}` counts these; if it keeps rising, recreate the container.
- **Never `docker compose up` here without `--env-file ../../.env`**, or the worker starts unauthenticated.

## Testing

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

A machine without that image (such as a Mac) runs the same suite in the app image with a stub `faster_whisper` module on `PYTHONPATH`; the two dashboard-shell tests and one Parakeet `av` test need the real image. `tests/test_textcustom.py` re-derives the supported architectures from `libllama.so` and skips when it is absent.

## Files

| File | Contents |
|---|---|
| `docker-compose.yaml` | Service definition (GPU, port 9000, healthcheck) |
| `Dockerfile.base` | The `whisper-asr:cuda` base image |
| `Dockerfile.api` | Derived image: base + FastAPI/uvicorn + the `llama-server` binary |
| `server.py` | The API (also bind-mounted into the running container) |
| `idletimers.py` | Idle unload per kind: validation, defaults (saved → env → code), `idle.json`, `/health` rows |
| `models.py`, `modelcache.py`, `downloader.py` | Model registry, LRU cache with VRAM pre-flight (and the Parakeet CPU slot), downloads |
| `ct2convert.py` | CTranslate2 conversion for the Arabic-dialect model |
| `parakeet.py` | Parakeet engine: load/unload, VAD and segments, empty-decode retry |
| `textmodels.py`, `textruntime.py`, `textdownloader.py`, `textcustom.py` | Text-model registry, VRAM policy, runtime, verified downloader, custom models |
| `ttsmodels.py`, `ttsruntime.py`, `llamaserver.py` | TTS registry, TTS runtime, generic `llama-server` child supervisor |
| `tests/fake_llama_server.py` | Stand-in for `llama-server` used by the TTS tests |
| `static/` | The dashboard (plain HTML/CSS/JS, no build step) |
| `transcribe.py` | CLI fallback for long or one-off recordings |
