# Consolidation: product console + homelab worker

> **Purpose:** How the homelab CUDA worker was merged into this repository, and the decisions behind it. · **Audience:** developers, agents · **Status:** historical (merge record; still the reference for `worker/cuda/` provenance)

Read it before changing the CUDA worker, its ports or its dashboard.

**Owner request (2026-10-22):** update the notes so the other codebase can be absorbed into one project.
**Updated:** 2026-10-22 (second pass — the homelab worker's own UI is now *built and running*, which
changes §1, §2 and §6 of the first version).

Two codebases exist for one goal: local Whisper transcription. This note records what each side owns,
the exact overlaps, the Linux deltas already tested on the laptop, and the decisions left before the
merge. **The source of the other side is now inside this repo** (§0), so an agent working here does
not need access to the homelab checkout or to that machine.

Read order: this file, then `HANDOFF.md`, then `ARCHITECTURE.md` §13, then
`design/dashboard/decisions.md`.

> **Verified 2026-10-22 (architect audit; nothing was built).** The vendored files are byte-identical
> to the origin's **working tree** (not just its last commit); only sanitisation differs. §4 items 4
> and 6 are already satisfied on the laptop, §4.1 and §4.3 are understated below, and §7.2 is **not
> safely executable today**. Corrections are inline. The full audit, the task list (C1–C10, D1–D5,
> H1–H4), the eight decisions and the S0–S4 sequencing are in `HANDOFF.md` → "P7 merge audit".

---

## 0. What was absorbed into this repo (available now)

The homelab side is vendored under `worker/cuda/` and `design/dashboard/`, copied from
`docker/whisper-asr-api` and **sanitised** for this repo (the origin keeps the real host name and IPs
by design). `server.py`, `transcribe.py`, `Dockerfile.api` and `docker-compose.yaml` are byte-identical
(sha256) to the origin's working tree; `README.md`, `static/index.html`, `design/dashboard/spec.md`,
the four mockups and the four capture scripts differ **only** in the host/IP replacements. Nothing here
conflicts with `worker/` (the native MLX worker).

| Path | What it is | Lines / size |
|---|---|---|
| `worker/cuda/server.py` | The CUDA worker API **and** its dashboard server (FastAPI) | 609 |
| `worker/cuda/transcribe.py` | faster-whisper wrapper, segment shaping | 54 |
| `worker/cuda/Dockerfile.api` | Derived from the owner's existing `whisper-asr:cuda` image | 32 |
| `worker/cuda/docker-compose.yaml` | Single-service stack, GPU passthrough, volumes | 38 |
| `worker/cuda/static/` | The **shipped** dashboard: `index.html`, `app.css`, `app.js`, fonts | 592 KB |
| `worker/cuda/README.md` | Original service README (endpoints, config, measured numbers) | 92 |
| `design/dashboard/spec.md`, `decisions.md`, `mockups/` | The D4 design record + HTML mockups | 1.1 MB |
| `design/dashboard/*.js` | Capture / audit scripts (CDP, Playwright) | small |
| `design/dashboard/review/web/` | The 1500-wide JPEG sheets | 456 KB |

**Not copied, on purpose:** `models/` (the model cache — never commit, never duplicate), `data/`
(`jobs.jsonl` holds real transcript content), `review/*.png` and `shots*` (5.3 MB of PNGs that can be
re-captured from the scripts).

**Also not copied:** the origin's own 4-line `.gitignore` (the repo-level one covers
`worker/cuda/{models,data,shots,audio}` — verify with `git check-ignore`), and there is **no
`worker/cuda/.dockerignore`**, which matters once the model cache moves in: the root `.dockerignore`
does not exclude `worker/cuda/models`, so every app build would send that cache to the daemon.

**Git reality in `homelab` (checked 2026-10-22):** the last committed `docker/whisper-asr-api/server.py`
is 217 lines with **no `/api/jobs` and no dashboard**; the `+425/−33` lines of dashboard work and the
whole `static/` tree are **untracked/uncommitted** there. Every byte is now in this repo (commit
`7b07c30`), so nothing can be lost — but a `git checkout -- .` or a re-clone in `homelab` silently
reverts the origin to the pre-dashboard version. Freeze or tag-and-remove the origin (§7, H1) before
anyone works on it again, and **never re-copy it into this repo**: the originals are unsanitised.

---

## 1. What each side owns today

|  | **This repo — product console** | **`worker/cuda/` — homelab worker (now vendored here)** |
|---|---|---|
| Built with | Claude, phases P1→P8 | Hermes agent, same owner |
| Stack | FastAPI app + React 19 / Vite / TS + native `mlx` worker (macOS) | FastAPI shim + owner's `whisper-asr:cuda` image, one container |
| Status | P3.7 done and deployed on the Mac; 305 backend / 44 helper / 27 worker tests | Running on the Linux laptop since 2026-10-20, healthy, measured |
| API | `/v1`, `/openai/v1`, `/mcp` (HTTP + stdio), `/api/*` jobs, workers, host helper, live, documents | `/v1/audio/transcriptions`, `/v1/audio/translations`, `/v1/models`, `/health`, `/api/system`, `/api/stats`, `/api/jobs` (POST/GET/GET id/export/DELETE) |
| UI | React console, 30 approved changes, all pages built | **Built** — the D4 "A+C" console, served at `/` from `static/` (10.9 KB HTML + 19.8 KB JS) |
| Storage | SQLite jobs, documents, retention | `data/jobs.jsonl`, `JOBS_MAX=500`, persists across restarts |
| Frontend work | React + tsc + 104 web tests | Hand-written vanilla JS/CSS, no build step, no tests |
| Host | macOS M5 Max, LM Studio MLX model, `~/whisper-env` | Arch-based Linux laptop, RTX 4070, Docker only |

**Correction to the first version of this note:** it said the worker had "mockups only, never built".
That is wrong. The worker container serves a complete dashboard at `/` with KPI tiles, a speed chart,
a job log and upload/mic capture, backed by a real jobs API and on-disk history. The design was
approved as direction **A+C** and then implemented.

---

## 2. The overlaps, precisely

1. **Port 9000 is a hard collision.** The worker holds `0.0.0.0:9000` right now; the product app also
   defaults to `127.0.0.1:9000`. Both are true on one machine. One must move.
2. **Two complete frontends for one job.** The React console is feature-complete; the worker's
   `static/` is a working console for its own box. This is the central decision (§6, item 3) — it is
   no longer "design vs product", it is "two products".
3. **Two compose stacks, one model cache.** The worker cache is a 1.6 GB bind dir (`models/`,
   git-ignored) plus a duplicate 1.6 GB `hub/` copy (§2 item 7). `ARCHITECTURE.md` §13 no longer plans
   a `whisper-models` volume — the cache already exists, and a fresh volume would re-download it. One
   cache inside this repo, not two on the laptop.
4. **Two API surfaces with the same path.** Product `/v1` (relays to a worker) versus worker `/v1`
   (is the worker). Hermes points at the worker directly — see §6.
5. **Two job stores.** Product uses SQLite with documents and retention; the worker uses
   `jobs.jsonl`. If the worker is absorbed, its history should feed the product's store, not compete.
6. **No CORS on either side.** Neither `worker/cuda/server.py` nor the app registers a CORS
   middleware, and the app has no proxy route. So "fold the worker's Operations content into the
   React console" (§6 item 3a) needs a new app-side proxy plus a decision on the two job stores — it
   is a phase, not a port of markup. Option (b) avoids both.
7. **The "one 3.1 GB cache" is actually two 1.6 GB copies inside one directory.** Under
   `models/`, faster-whisper's `download_root=/models` created
   `models--mobiuslabsgmbh--faster-whisper-large-v3-turbo/` (1.62 GB, the one actually used) while
   `HF_HOME=/models` created a redundant `hub/` (1.62 GB). Both are root-owned. Moving the cache is a
   **1.6 GB** job, and ~1.6 GB is reclaimable.

---

## 3. Verified facts about the worker (measured, not assumed)

Container `whisper-asr-api`, image `whisper-asr-api:local`, `0.0.0.0:9000->9000`,
`restart: unless-stopped`, Docker healthcheck, `healthy` (up 17 min at last check). Base image is the
owner's existing `whisper-asr:cuda`; no new model download. Model `large-v3-turbo`, `cuda` /
`float16`, VRAM 2.2 GB of 8.0 GB, 38 °C idle. RTX 4070 via driver 615.

**Live routes** (`grep` of `server.py`, plus `curl` against the running container):

| Route | Verified |
|---|---|
| `GET /` | 200, `text/html`, 10,891 bytes — the dashboard |
| `GET /health` | `{"status":"ok","model":"large-v3-turbo","device":"cuda","compute_type":"float16","loaded":true}` |
| `GET /v1/models` | 200 |
| `POST /v1/audio/transcriptions`, `/v1/audio/translations` | present, OpenAI/Groq-shaped |
| `GET /api/system`, `/api/stats` | present — feeds the KPI tiles and speed chart |
| `POST/GET /api/jobs`, `GET /api/jobs/{id}`, `GET /api/jobs/{id}/export`, `DELETE` | present — jobs log + export |

**Auth:** none. A private `base_url` is treated as keyless by clients; an `Authorization` header is
accepted and ignored. On the LAN this means anyone on the LAN can transcribe — fine at home, worth a
token if it ever leaves the LAN.

**Response formats:** `json`, `text`, `srt`, `vtt`, `verbose_json` (carries segments). `/v1/audio/translations`
implements Whisper's translate task, which P6/P8 adapters expect.
`timestamp_granularities[]=word` (P4 S2, with `verbose_json`) adds a top-level `words` list; a request without it is unchanged.

**Speed on the owner's own recordings:**

| Input | Audio | Wall | Ratio | Language |
|---|---|---|---|---|
| `clip20.ogg` (Arabic, 20 s) | 20.0 s | 1.38–3.41 s | 5.9–14.5× | ar |
| `conversation.m4a` | 26:14.7 (1574 s) | 58 s | 27× | ar |
| Same, second run | 1574 s | 66.81 s | 23.6× | ar, 485 segments |
| `jfk.wav` 11 s probe | 11 s | 3.1 s | 3.5× (cold start) | en |

**Two real bugs found and fixed while building it, both worth not rediscovering:**

1. The base image's entrypoint swallowed the command, and its cuBLAS/cuDNN wheels were off the loader
   path. Both handled inside `Dockerfile.api`.
2. Pinning `temperature=0.0` disables faster-whisper's fallback schedule, which produced a repetition
   loop on Opus. OGG/Opus (Telegram's voice-note format) transcribes cleanly now.

**Known limits:** one resident model, so `model` is accepted but ignored; requests serialise on the
single GPU; uploads cap at 200 MB; no diarization; **no auth in this frozen copy** (`worker/cuda/` enforces
`X-Worker-Token` when `WORKER_TOKEN` is set — #50 S0); **no CORS**.
*(Auth note, 2026-10-27: the vendored copy is frozen as described, but `worker/cuda/` now requires
`X-Worker-Token` on every API route when `WORKER_TOKEN` is set — #50 S0, see `worker/cuda/README.md`
"Security" and `docs/API-CONTRACT.md` "Worker auth".)*

**Unreproducible dependency (found 2026-10-22):** `Dockerfile.api` starts `FROM whisper-asr:cuda`, and
**no Dockerfile in either repo builds that tag** — it exists only as a local image on the laptop. It is
most likely a local retag of `homelab/docker/wyoming-whisper/Dockerfile`
(`rhasspy/wyoming-whisper:latest` + the `nvidia-cublas-cu12` / `nvidia-cudnn-cu12` wheels that
`Dockerfile.api:18` puts on `LD_LIBRARY_PATH`), but nothing documents it. A `docker system prune -a` or
a fresh machine therefore leaves the only working STT path unbuildable from source. Fix: a
`worker/cuda/Dockerfile.base` with the upstream pinned **by digest** (decision 8).

**Compatibility with the app, verified in its code:** `OpenAICompatWorker` probes `GET {url}/models`
then `/health`, sends each chunk as 16-bit WAV to `{url}/audio/transcriptions`, tries `verbose_json`
then `json`, and uses a long read timeout. All of those paths exist. **The worker is usable as-is
through kind `openai_compatible` — no new CUDA image is required for P7.**

---

## 4. Linux deltas for running the product app on that laptop (tested there)

The laptop is **Arch-based (CachyOS)**, not Debian. Docker 29.9.1, Compose 5.6.0, Node 20.20.2
present but unused. RTX 4070 8 GB, driver 615, GPU passthrough confirmed with `nvidia-smi` in a
throwaway container.

| # | Delta | Evidence | Fix |
|---|---|---|---|
| 1 | `make init` uses BSD `sed -i ''` — **and fails silently** | GNU sed exits 2, but the recipe swallows it and still prints "generated WORKER_TOKEN" with exit 0. Observed on the laptop: `.env` has `WORKER_TOKEN=` **empty** and `TZ=UTC` on an `Asia/Dubai` host. Consequence: `worker/worker.py` refuses to start the native worker; `jobs_today` / `restarts_today` count the wrong day | `sed -i.bak` + `rm` (or `perl -pi -e`) **and** fail loudly if the token/TZ were not written (C1) |
| 2 | App image needs BuildKit (`--mount=type=cache` in the web stage, `app/Dockerfile:12`, plus the `docker/dockerfile:1.7` frontend) | classic builder fails; a patched Dockerfile builds clean there. **That Docker also has no `buildx` plugin** (only `docker-compose` in `/usr/lib/docker/cli-plugins/`) | **The earlier "gate the mount on `BUILDKIT=1`" idea is not implementable** — `RUN --mount` is parsed before any ARG is known. Either drop the cache mount or require `docker-buildx` (a host change: owner decision 2b). Verify one `docker compose build` first |
| 3 | `make up` on Linux | Not a refusal: it prints a pointless Mac question, then starts app-only and leaves `worker-setup.json = missing`, so the UI shows a red **Worker not set up** banner; `setup.sh` also gives `brew install python` instructions | Linux branch in `worker/setup.sh up`: era+Linux ⇒ app-only, no prompt, `write_status app-only`; Linux wording in `check_python`/`steps` (C4). The React UI already knows Linux (`ThisMachine.tsx`) |
| 4 | Host helper needs `run/helper/requests` writable by container uid 1000 | **Already satisfied here**: host user is uid 1000, the dir is `1000:1000`, and `/etc/docker/daemon.json` has no `userns-remap`. No action | Keep the note only for a remapped/other-uid host. Do not "fix" it |
| 5 | Port 9000 held by the worker container | `ss -ltnp` on the laptop; also `Makefile:7`, `docker-compose.yml:39,49` | Add `APP_HOST_PORT` (default 9000, `${APP_HOST_PORT:-9000}:9000`) and set **8010** in the laptop's `.env`. Worker stays on 9000 (decision 2) |
| 6 | The app container must reach the worker container | **Already solved**: `docker-compose.yml:31` has `extra_hosts: host.docker.internal:host-gateway`, and the worker publishes `0.0.0.0:9000` | Use `http://host.docker.internal:9000/v1` from the app. No compose-network merge needed for v1 |

No host installs were made for any of this, and the repo working tree was not modified during the
tests — the Dockerfile experiment ran on a throwaway copy.

---

## 5. Proposed single-project shape

**One product repo, one frontend, one model cache, worker as a service inside it.** `worker/cuda/`
is already in the tree (§0), so this is now a decision about the UI and the ports, not about copying
files.

```
whisper-asr/
  app/                     FastAPI (unchanged)
  web/                     React console (unchanged)
  worker/
    worker.py              native mlx worker (macOS, unchanged)
    cuda/                  ← landed; runs on Linux/NVIDIA
      Dockerfile.api
      server.py
      transcribe.py
      static/              shipped worker dashboard (candidate: keep as a box-local admin view)
      docker-compose.yaml
  models/                  ONE cache, git-ignored, shared by compose
  design/
    whisper-ui/            console design record (existing)
    dashboard/             D4 record + mockups (landed)
  docs/
```

- **Ownership after the merge:** this repo owns everything that transcribes or displays. `homelab`
  keeps only a `docker-compose.yaml` that pulls/builds from here, plus `infra-roles.yaml` and its
  README row — its normal role for any service it runs.
- **Two viable UI outcomes, pick one (§6 item 3):**
  - **(a) One console.** Port the worker's Operations content into the React console as a
    *System → Operations* panel; `static/` is retired to a diagnostic page or removed.
  - **(b) Two surfaces by role.** React console = library, documents, providers, dictation. Worker
    `static/` = box-local admin (GPU, queue, speed) reachable only on that host. No routing overlap.
- **Hermes STT keeps pointing at the worker directly** (a relay costs ~25 %: 31× relayed vs 39–42×
  native in change 11 QA). The own-`/v1`-as-worker trick stays available for multi-host fallback.
- **Model cache:** one cache inside this repo (`worker/cuda/models/`, git-ignored), referenced by
  `MODELS_DIR`. Move the **1.6 GB** `models--…` dir (not 3.1 GB) and delete the duplicate `hub/` copy.
  No `whisper-models` named volume: the 1.6 GB is already on disk and a fresh volume would re-download
  it. A symlink back into `homelab` is rejected — it keeps the hidden dependency the merge removes.

---

## 6. Decisions needed from the owner

1. **Repo shape:** `worker/cuda/` inside this repo (now the default, files already landed), or keep
   the worker in `homelab` and link the two by documented contract only?
2. **Ports on the laptop:** app `8010` + worker `9000` (recommended — no change to a healthy
   container), or app `9000` + worker `9100` (matches the Mac's muscle memory, requires moving the
   worker **and** repointing Hermes).
   - **2b. BuildKit:** the app image needs BuildKit and that Docker has no `buildx`. Drop the
     `--mount=type=cache` (keeps the host clean) or install `docker-buildx` (a host change)? Verify
     one `docker compose build` first — compose may not build at all without buildx.
3. **UI:** fold the worker's Operations content into the React console and retire `static/` (a), or
   keep both with distinct roles (b)? Recommended: **(b) first, (a) later** — (b) ships nothing new
   and removes the overlap immediately. Note: (a) needs an app-side proxy (no CORS anywhere) and a
   decision on the two job stores, so it is a phase rather than a task.
4. **Hermes STT:** keep the direct worker URL (recommended), or route through the app's `/openai/v1`
   so jobs, retention and history apply to voice notes too?
5. **Laptop runtime:** app-only on top of the existing worker (recommended, zero new images), or also
   build the `cuda` compose profile so `make up` starts the worker itself?
6. **D4 leftovers** — partly answered by the shipped build: history **does** persist
   (`data/jobs.jsonl`), mic recording **does** exist (`MediaRecorder` + `getUserMedia`), direction is
   **A+C**. Still open: default theme, and whether the worker UI is served at `/` publicly or behind
   the Pi's Caddy under a hostname. Recommended for the second one: **LAN only, no Caddy** — the
   worker's `/api/jobs` returns transcripts and has no auth unless `WORKER_TOKEN` is set (#50 S0: then
   every API route needs `X-Worker-Token`).
7. **Model cache:** move the 1.6 GB `models--…` dir into `worker/cuda/models/` and delete the duplicate
   `hub/` copy (recommended), or keep it where it is? Recommended: **move**, so the repo is
   self-contained; point `MODELS_DIR` at it.
8. **Base image:** add `worker/cuda/Dockerfile.base` (upstream pinned by digest) so `whisper-asr:cuda`
   can be rebuilt after a prune or on a new machine (recommended), or keep relying on the local image?

---

## 7. Absorption task list (ordered, for whoever picks this up)

Each step is independently shippable. Steps 1–3 need no owner decision.

1. ~~**Sanitize the vendored worker UI.**~~ **Done on landing (2026-10-22).** `static/index.html`
   carried the real host name in `<title>` and the header, and the README, spec, mockups and capture
   scripts carried the real IP. All replaced with the repo's published convention (`192.168.1.50`,
   `gpu-laptop`). Rule to keep: `grep -rniE "10\.244|<hostname>" worker/cuda design/dashboard` before
   every publish, because the homelab copies stay unsanitized by design.
2. **Make `worker/cuda/` buildable and runnable from here.** `Dockerfile.api` expects the owner's base
   image, and `docker-compose.yaml` mounts `./server.py`, `./static`, `./models`, `./data` relative to
   itself. **Do not run `docker compose up` there yet:** it sets `container_name: whisper-asr-api` and
   `9000:9000`, which collide with the live container and take Hermes STT down; `./models` does not
   exist at that path, so it would re-download 1.6 GB as root, and there is no `.dockerignore`. Do
   `docker compose build` only until the compose is parameterised (`MODELS_DIR`, `DATA_DIR`,
   `WORKER_PORT`, `JOBS_MAX`, no fixed container name). `models/` is git-ignored at this level (verify
   with `git check-ignore --no-index`).
3. **Keep the tree clean.** Add `worker/cuda/models/`, `worker/cuda/data/`, `worker/cuda/shots/` to
   the repo `.gitignore` (the vendored `.gitignore` only covers its own directory).
4. **Linux support (P7).** Fix the six deltas in §4: portable `sed`, BuildKit gate on the cache mount,
   Linux branch in `worker/setup.sh up`, helper uid, port default, container-to-container URL.
5. **Wire the worker as a worker.** Register `worker/cuda` as an `openai_compatible` worker in the app
   and prove a job end to end; expect `/v1` chunked WAV in, `verbose_json` out. No new CUDA image.
6. **Decide the UI (§6 item 3), then act:** either add an Operations page to the React console fed by
   `/api/system` + `/api/stats` + `/api/jobs`, or document `static/` as box-local admin and add a
   link/health probe from the console.
7. **Docs last.** README per the standing rule (features land first, README follows). Record the
   final shape in `ARCHITECTURE.md` and mark `design/dashboard/` as *implemented, source retained*.

---

## 8. What is done vs pending

| Item | State |
|---|---|
| CUDA worker API + dashboard on the Linux laptop | **done, healthy, measured** (§3) |
| Worker attached as Hermes STT | **done** — `provider: openai`, `base_url http://gpu-laptop:9000/v1`, `model large-v3-turbo`, `timeout 900`, `language ''` (auto) |
| Worker source + D4 record inside this repo | **done** (§0), verified byte-identical to the origin's working tree |
| Merge audit (2026-10-22) | **done, nothing built** — `HANDOFF.md` → "P7 merge audit": C1–C10 / D1–D5 / H1–H4, decisions 1–8, S0–S4 |
| Product app on Linux | **not run yet**; §4 items 1, 2, 3, 5 are the real work (4 and 6 are already satisfied) |
| Merge of the two trees | **files landed and audited**; code changes + decisions 1–8 open (§6) |
| Origin in `homelab` | **still the only copy of 458 uncommitted lines + untracked `static/`** — must be frozen/tagged before anyone edits it (H1) |
| README / checklist updates | README + checklist P7 rows kept current; full README pass waits for the merge |

---

## 9. Do not do

- Do not build a third frontend. There are already two; the task is to pick one per role.
- Do not `npm install`, `pip install` or `brew install` on the laptop or the Mac. Docker only — the
  owner's hard rule. Verify Dockerfiles under the classic builder too, since that Docker has no buildx.
- Do not commit `models/` (3.1 GB) or `data/jobs.jsonl` (real transcript content).
- Do not push this repo directly. `.private/PUBLISH.md`, sanitized copy, one commit.
- Do not signal worker pids, and do not touch the owner's jobs, providers or keys in tests.
- Do not re-download the model. The cache already holds 3.1 GB.
