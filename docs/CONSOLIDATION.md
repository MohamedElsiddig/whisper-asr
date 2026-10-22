# Consolidation: product console + homelab worker

**Owner request (2026-10-22):** "update the notes with the other one you were working on so it can be
consolidated in one project."

Two codebases now exist for one goal: local Whisper transcription. This note records what each side
owns, the exact overlaps, the Linux deltas already tested on the laptop, and the decisions the owner
must make before any merge. **Nothing here is built yet** — it is a merge plan plus measured facts.

Read order: this file, then `HANDOFF.md`, then `ARCHITECTURE.md` §13, then
`design/whisper-ui/decisions.md`.

---

## 1. What each side owns today

| | **This repo — `~/Documents/whisper-asr` (product)** | **`~/Documents/homelab/docker/whisper-asr-api` (worker + UI study)** |
|---|---|---|
| Built with | Claude (this project) | Hermes agent, same owner |
| Language / stack | FastAPI app + React 19 / Vite / TS web + native `mlx` worker (macOS) | FastAPI shim + existing `whisper-asr:cuda` image, one container |
| Status | P3.7 done and deployed on the Mac; 305 backend / 44 helper / 27 worker tests; phases P1→P8 | Running on the laptop since 2026-10-20, healthy, verified end to end |
| API | `/v1`, `/openai/v1`, `/mcp` (HTTP + stdio), `/api/*` jobs, workers, host helper, live, documents | `/v1/audio/transcriptions`, `/v1/audio/translations`, `/v1/models`, `/health`, `/docs` |
| UI | React console, 30 approved changes, all pages built | **Mockups only** — direction D4 (Console + Operations) approved 2026-10-20, never built |
| Storage | SQLite jobs, 6 baseline jobs, documents, retention | None — stateless, `jobs.jsonl` only in the mockup |
| Git | private `MohamedElsiddig/whisper-asr`, HEAD `fa6bde4`, never push directly (`.private/PUBLISH.md`) | `homelab` (public homelab repo), commits `a2c9126`, `886ef7c`, `a8d319d`, `5788582` |
| Host | macOS M5 Max, LM Studio MLX model, `~/whisper-env` | CachyOS on the RTX 4070 laptop, Docker only |

The product repo is far ahead. **The homelab side contributes exactly two things worth keeping: the
CUDA worker container that already works, and the D4 monitoring design.** Everything else in it is
either duplicated by the product repo or belongs to the homelab.

---

## 2. The overlaps, precisely

1. **Port 9000 on the laptop is a hard collision.** The worker container holds `0.0.0.0:9000` right
   now. The product app also defaults to `127.0.0.1:9000`. Both are already true statements on one
   machine. One of them must move before the app can run there.
2. **Two UIs for one job.** The React console is real and feature-complete (30 changes). D4 is a
   spec and an HTML mockup. Building D4 as a second frontend would fork the project.
3. **Two compose stacks, two model caches.** Worker cache is a 3.1 GB bind dir
   `docker/whisper-asr-api/models` (git-ignored). ARCHITECTURE §13 plans a `whisper-models` volume
   for the CUDA worker. One cache, not two, or the laptop pays 3.1 GB twice.
4. **Two API surfaces with the same path.** The app's `/v1` (which relays to a worker) and the
   worker's `/v1`. Hermes currently points at the worker directly — see §6.
5. **`ARCHITECTURE.md` §13 and `HANDOFF.md` "Next steps" still say the CUDA worker is "not built"
   or "probably the local-whisper-api".** It is built, verified and measured. That is why this note
   exists.

---

## 3. Verified facts about the worker (measured, not assumed)

Container `whisper-asr-api`, image `whisper-asr-api:local`, `0.0.0.0:9000->9000`, `restart:
unless-stopped`, Docker healthcheck, `healthy`. Base image is the owner's existing
`whisper-asr:cuda`; no new model download. Model `large-v3-turbo`, `cuda` / `float16`, VRAM 2.2 GB
of 8.0 GB, 38 °C idle. Runs on the RTX 4070 through the NVIDIA driver 615 on the laptop.

**Auth:** none. Hermes treats a private `base_url` as keyless and sends a placeholder key; any
`Authorization` header is accepted and ignored. On the LAN this means anyone on the LAN can
transcribe — fine at home, worth a token if it ever leaves the LAN.

**Response formats:** `json`, `text`, `srt`, `vtt`, `verbose_json`. `verbose_json` carries segments.
`/v1/audio/translations` exists (Whisper translate task), which is what OpenWhispr-style clients and
P6 adapters expect.

**Speed on the owner's own recordings:**

| Input | Audio | Wall | Ratio | Language |
|---|---|---|---|---|
| `clip20.ogg` (Arabic, 20 s) | 20.0 s | 1.38 s | 14.5× | ar |
| `conversation.m4a` | 26:14.7 (1574 s) | 58 s | 27× | ar |
| Same, second run | 1574 s | 66.81 s | 23.6× | ar, 485 segments |
| `jfk.wav` 11 s probe | 11 s | 3.1 s | 3.5× (cold start) | en |

**Two real bugs found and fixed while building it, both worth not rediscovering:**

1. The base image's entrypoint swallowed the command, and its cuBLAS/cuDNN wheels were off the
   loader path. Both handled inside `Dockerfile.api`.
2. Pinning `temperature=0.0` disables faster-whisper's fallback schedule, which produced a
   repetition loop on Opus. OGG/Opus (Telegram's voice-note format) now transcribes cleanly.

**Known limits:** one resident model, so the `model` field is accepted but ignored; requests
serialise on the single GPU; uploads cap at 200 MB; no diarization.

**Compatibility with the app, verified in its code:** `OpenAICompatWorker` probes `GET {url}/models`
then `/health`, sends each chunk as 16-bit WAV to `{url}/audio/transcriptions`, tries `verbose_json`
then `json`, and uses a long read timeout. All of those paths exist in the worker. **The worker is
usable as-is through kind `openai_compatible` — no new CUDA image is required for P7.**

---

## 4. Linux deltas for running the product app on the laptop (tested on the laptop)

The laptop is **CachyOS (Arch-based)**, not Debian. Docker 29.9.1, Compose 5.6.0, Node 20.20.2
present but unused. RTX 4070 8 GB, driver 615, GPU passthrough confirmed with `nvidia-smi` in a
throwaway container.

| # | Delta | Evidence | Fix |
|---|---|---|---|
| 1 | `make init` uses BSD `sed -i ''` | reproduced, exit 2 on the laptop | portable `sed -i.bak` + remove, or `perl -pi -e` |
| 2 | App image needs BuildKit (`--mount=type=cache` in the web stage); **this Docker has no buildx plugin** | classic builder fails; a patched Dockerfile **builds clean** on the laptop | gate the cache mount on `BUILDKIT=1`, or install the buildx package — a host change, so the Dockerfile fix is preferred (owner rule: host stays clean) |
| 3 | `make up` refuses to start a worker on non-Apple-Silicon and exits | reproduced | app-only mode (`SETUP_MODE=app-only`) is the only working entry point today; P7 adds Linux detection |
| 4 | Host helper needs `run/helper/requests` writable by container uid 1000 | already noted in HANDOFF | `chown 1000` in the repo dir, or a named volume |
| 5 | Port 9000 held by the worker container | `ss -ltnp` on the laptop | move the app (proposal: **8010**) or the worker (proposal: 9100) |
| 6 | The app container must reach the worker container | Docker networking | same compose network + service DNS (`http://whisper-asr-api:9000/v1`), or `extra_hosts: host.docker.internal:host-gateway` on Linux |

No host installs were made for any of this, and the repo working tree was not modified during the
tests — the Dockerfile experiment ran on a throwaway copy.

---

## 5. Proposed single-project shape (needs owner approval)

**One product repo, one frontend, one model cache, worker as a service inside it.**

```
whisper-asr/
  app/                     FastAPI (unchanged)
  web/                     React console (unchanged) ← D4 monitoring folds in here
  worker/
    worker.py              native mlx worker (macOS, unchanged)
    cuda/                  ← moved from homelab/docker/whisper-asr-api
      Dockerfile
      server.py
      transcribe.py
      compose.yaml         app + cuda worker + models volume, service DNS
  models/                  ONE cache, git-ignored, shared by compose
  design/
    whisper-ui/            console design record (existing)
    dashboard/             D4 record, kept as the source for the Operations page (moved)
  docs/
```

- **Ownership after the merge:** the product repo owns everything that transcribes or displays.
  `homelab` keeps only `docker-compose.yaml` that pulls/builds from the product repo, plus
  `infra-roles.yaml` and the README row — its normal role for any service it runs.
- **D4 is absorbed, not built.** Its four KPI tiles, speed chart and request log become a
  **System → Operations panel inside the existing React console**. No second frontend, no second
  login, no second history store. The upload-first rail already exists in the console.
- **Hermes STT keeps pointing at the worker directly.** The app's relay adds ~25 % (measured:
  31× relayed vs 39–42× native in change 11 QA). The own-`/v1`-as-worker trick stays available for
  multi-host fallback, not for the daily path.
- **Model cache:** reuse the 3.1 GB `models/` dir already on disk. Do not let a `whisper-models`
  volume download a second copy.

---

## 6. Decisions needed from the owner

1. **Repo shape:** move `worker/cuda/` into this repo as in §5 (recommended), or keep the worker in
   `homelab` and link the two by documented contract only?
2. **Ports on the laptop:** app `8010` + worker `9000` (recommended, no change to a healthy
   container), or app `9000` + worker `9100` (matches the Mac's muscle memory, requires moving the
   worker)?
3. **UI:** fold D4's monitoring into the React console (recommended), or build D4 as a separate
   read-only dashboard served by the worker container?
4. **Hermes STT:** keep the direct worker URL (recommended), or route through the app's
   `/openai/v1` so jobs, retention and history apply to voice notes too?
5. **Laptop runtime:** app-only on top of the existing worker (recommended, zero new images), or
   also build the `cuda` compose profile so `make up` starts the worker itself?
6. **D4's four open questions** (they still block the Operations page): history persistence across
   restarts, browser mic recording, default theme, and whether it is served at `/` or behind the
   Pi's Caddy.

---

## 7. What is done vs pending

| Item | State |
|---|---|
| CUDA worker API on the laptop | **done, healthy, measured** (§3) |
| Worker attached to Hermes as its STT | **done** — `stt.provider: openai`, `base_url http://192.168.1.50:9000/v1`, `model large-v3-turbo`, `timeout 900`, `language ''` (auto) |
| Remote headless browser on the laptop | done — `chrome-remote`, CDP at `:9222`, used for 2560×1440 captures |
| D4 monitor design | **approved, mockup only, not built** |
| Product app on Linux | **not run yet**; blockers in §4 are the first work items |
| Merge of the two trees | **not started** — waiting on decisions §6 |
| README / checklist updates | deferred until the merge lands (standing rule: README follows the features) |

---

## 8. Do not do

- Do not build a second frontend for D4. Its value is the Operations panel, not another app.
- Do not `npm install`, `pip install` or `brew install` on the laptop or the Mac. Docker only —
  the owner's hard rule. Verify Dockerfiles under the classic builder too, since the laptop has no
  buildx.
- Do not push this repo directly. `.private/PUBLISH.md`, sanitized copy, one commit.
- Do not signal worker pids, and do not touch the owner's jobs, providers or keys in tests.
- Do not re-download the model. `docker/whisper-asr-api/models` already holds 3.1 GB.
