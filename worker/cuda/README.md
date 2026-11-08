# whisper-asr-api

OpenAI/Groq-compatible speech-to-text HTTP API in front of the local CUDA Whisper
model. Same GPU, same `large-v3-turbo` weights as `wyoming-whisper`, but spoken to
over HTTP instead of the Wyoming protocol — so Hermes (or anything else that speaks
the OpenAI audio API) can use it as an STT provider with no cloud call, presenting
the worker's own token instead of a provider key.

Runs on the **laptop `gpu-laptop`** (192.168.1.50) — GPU workloads live there.
Container `whisper-asr-api`, port **9000**, image `whisper-asr-api:local`
(derived from the existing `whisper-asr:cuda` image — no model download, it uses
the mounted HuggingFace cache under `./models`).

## Endpoints

| Method | Path                      | Notes                                                        |
|--------|---------------------------|--------------------------------------------------------------|
| POST   | `/v1/audio/transcriptions` | Groq/OpenAI field names: `file`, `model`, `language`, `prompt`, `response_format`, `temperature` |
| POST   | `/v1/audio/translations`  | Translates to English (Whisper only: Parakeet answers `400 task_unsupported`) |
| GET    | `/v1/models`              | Lists the resident model                                      |
| GET    | `/health`                 | `{"status":"ok","model":...,"device":"cuda",...}`, plus the `text_model` block |
| POST   | `/text/generate`          | Clean-up / translation through the built-in text model (#44)  |
| POST   | `/text/unload`            | Drop the text model and hand its VRAM back                    |
| POST   | `/text/download`          | Download a GGUF (sha256-verified) · `/text/download/cancel`   |
| DELETE | `/text/model`             | Delete a downloaded GGUF (409 while loaded/downloading)       |
| POST   | `/tts/speak`              | Text-to-speech (LFM3-Audio): streamed 24 kHz mono s16le PCM (stage MT) |
| GET    | `/tts/models`             | TTS rows, download state, child state · `/tts/download`, `/tts/load`, `/tts/unload`, `DELETE /tts/model` |
| POST   | `/config`                 | Idle unload per kind (MI): `whisper_/text_/tts_idle_unload_min` 1–1440 or `"never"`, transient `whisper_floor_min`, legacy `idle_unload_min`; saved in `$DATA_DIR/idle.json` — see "Idle unload per kind" |

`response_format`: `json` (default), `text`, `srt`, `vtt`, `verbose_json` (also `language_probability` and the top-5 `language_probs`; `WHISPER_CUDA_CONTEXT_MB` overrides the learned CUDA-context credit used by the VRAM pre-flight, capped at 900).

**Auth (#50 S0, built 2026-10-27):** with `WORKER_TOKEN` set, every route above needs the token — as
`X-Worker-Token: <token>` or as an OpenAI client's `Authorization: Bearer <token>` (same secret); without
it the answer is `401 {"error": "unauthorized"}`. Unset = today's unauthenticated worker, logged as a risk
at startup. See "Security" below.

**Dashboard session (owner decision 2026-10-27):** you do not have to paste that token anywhere. Open the
dashboard from the app: the app signs a 60-second single-use ticket and `GET /dashboard?ticket=…` trades it for
an HttpOnly session cookie (12 h). The token field stays for a direct visit. Only the dashboard needs `:9000` —
every other client (Hermes, scripts) should call the app on `https://app.local/v1`, which holds the token.

**Setting this worker up from the app (#50 S1, built 2026-10-28):** on another machine you no longer have to
install by hand. The app prints one command (`curl …/api/worker/install.sh | sh -s -- --code … --app … [--image …]`);
that machine runs `worker/agent/install.sh`, which checks Docker / compose / driver / toolkit / disk / port, gets a
token **issued by the app** (never `WORKER_TOKEN` copied from this repo), writes it into `worker/cuda/.env`
(mode 600), starts `docker compose up -d` here, waits for `/health` with the token, downloads the model, and
reports its address back so the app can add the row. The six live steps and the failure sentences are in
`docs/API-CONTRACT.md` → "Remote worker setup (#50 · S1)". `--uninstall` (never a code) stops the container and
removes the `.env` it wrote; the model cache and `./data` stay unless `--purge`. Limits of this stage: the app
UI is S2, and `whisper-asr-api:local` still derives from `whisper-asr:cuda`.

**A machine that cannot build the local image (#50 S3, built 2026-10-28):** `whisper-asr-api:local` derives from
the undistributed `whisper-asr:cuda`, so a fresh machine cannot build it. Give the agent a **published** image:

```sh
curl -fsSL http://192.168.1.50:8010/api/worker/install.sh | sh -s -- \
  --code KITE-7M42 --app http://192.168.1.50:8010 --image <PUBLISHED_WORKER_IMAGE>
```

`--image` (or `WORKER_IMAGE=` in its environment) is written into this folder's `.env` as `WORKER_IMAGE=<value>`;
the agent then runs `docker compose pull whisper-asr-api` and `up -d --no-build`, so **nothing is built on that
machine**. The compose file resolves `image: ${WORKER_IMAGE:-whisper-asr-api:local}`, so leaving `WORKER_IMAGE`
unset keeps today's behaviour here (`up -d` builds from `whisper-asr:cuda` when the local image is missing).
The **app** image is pulled the same way once published: `APP_IMAGE=<published app image> docker compose pull app`
(`docker-compose.yml` → `image: ${APP_IMAGE:-whisper-asr-app:latest}`).

Nothing secret or large is baked into either image: both `.dockerignore` files exclude `.env`/`.env.bak` (this
folder's token!), `.gguf` weights, `models/`, `data/`, `audio/`, `shots/`, `run/` and `Downloads/` — note that a
bare `.env` only covers the context root, which is why the nested one has its own rule — and
`python3 scripts/check_build_context.py` fails the gate if a sentinel secret or state file would still be sent
(`--self-test` checks the checker). Re-run it before publishing.

Published: `mohamedelsiddig/whisper-asr-cuda-worker:latest` = `:2026-10-28-slim`, digest `sha256:4e8e315de6c8c49092b669471c177ac0895b9cb488b0de8c70a7cc84c17069e5` (**6.12 GB** uncompressed / 3.21 GB compressed, linux/amd64); the 10.5 GB `:2026-10-28` image was deleted from the registry; the app image stays local. The built-in text model in it is compiled for **sm_89** (Ada, RTX 40-series); `CUDA_ARCHS` (below) builds it for another card

**Why it was 6.12 GB and not 10.5 (history, before L13):** the published `llama-cpp-python` cu124 wheel bundles CUDA kernels for every
architecture (~6.6 GB unpacked). `Dockerfile.api` now builds it in a throwaway `nvidia/cuda:12.4.0-devel` stage with
`-DGGML_CUDA=on -DCMAKE_CUDA_ARCHITECTURES=89` and copies only that wheel into the final image; the toolchain never
reaches the shipped layers and nothing is compiled on the host. That build links `libnccl.so.2`, which the CUDA base
does not ship — `nvidia-nccl-cu12` is installed for it (without it `import llama_cpp` fails). Verified 2026-10-28 on
the RTX 4070 Laptop: 2B GGUF downloaded and verified in 48 s, `/text/generate` 0.7–0.9 s at 8K/16K/32K (`nvidia-smi`
177 → 2 168 / 2 264 / 2 562 MB), `/text/unload` back to 330 MB, transcription of a real recording unchanged.

**L13 (1 Nov): the built-in text model now runs on `llama-server`, not `llama-cpp-python`.** The 885 MB wheel is gone from
the image; the clean-up / translation model is served by the **same pinned `llama-server` binary the TTS child uses**
(`/opt/llama/llama-server`, built in stage 1 of `Dockerfile.api` for `CUDA_ARCHS`), as a second supervised child
(`textruntime.py` on `llamaserver.py`) on its own loopback port `LLAMA_TEXT_PORT` (10481; TTS is 10480) with its own
arguments (`-m <gguf> --alias <model id> -c <n_ctx> -b 2048 -ub 512 --reasoning off --reasoning-format none`; thinking is off and the empty `<think>` block the template then prints is removed from every reply). Loading a model starts the child (it
owns the VRAM), unloading stops it (SIGTERM, ~0.1 s), a crash kills only the child and the next request restarts it
(backoff, at most 3 failures in 5 min, then `failed`). `/health` rows and the `/text/*` contract are unchanged
(`runtime.package` is now `llama-server`, `runtime.version` the build number). `TEXT_READY_TIMEOUT_S` (120) bounds a start. VRAM: the 2B row is calibrated from the child's measured 1 538 / 1 642 / 1 850 MB at 8K / 16K / 32K (peak 1 450 + 14 MB per 1K tokens, 300 MB margin); `TEXT_RUNTIME_RESERVE_MB` overrides the margin of every row. A child that cannot start for lack of VRAM answers 507 like a Whisper load.
The CUDA libraries it needs (`libcudart`, `libnccl`, cuBLAS) come from the base image / pip packages already installed.

**Which GPU the kernels are for (`CUDA_ARCHS`, #50 S5).** The build compiles llama.cpp for one architecture at a
time, and the published image is **sm_89** (Ada / RTX 40-series). Stage 1 takes it as a build arg:

```bash
docker build --build-arg CUDA_ARCHS=86 -f worker/cuda/Dockerfile.api -t whisper-asr-api:local worker/cuda
CUDA_ARCHS=86 docker compose -f worker/cuda/docker-compose.yaml build whisper-asr-api   # what the agent does
```

`86` Ampere, `90` Hopper, `89;86` for a machine with two kinds of card. `worker/agent/install.sh` asks the card
itself (`nvidia-smi --query-gpu=compute_cap`) and builds with that value, writes it to `worker/cuda/.env` as
`CUDA_ARCHS` (so a later rebuild on the same machine keeps it), and accepts `--cuda-archs` to override. Nothing
multi-arch is published: a non-Ada remote machine builds its own image (it needs `whisper-asr:cuda`, i.e.
`worker/cuda/Dockerfile.base`, on that machine). Whisper itself (ctranslate2) runs on any NVIDIA card; only the
**built-in clean-up** needs matching kernels, and the agent says so when it has to use the published sm_89 image
on a different card.

## Usage

```bash
# health (omit the header when WORKER_TOKEN is empty on the worker)
curl -s -H "X-Worker-Token: $WORKER_TOKEN" http://192.168.1.50:9000/health

# transcribe Arabic, auto-detect language
curl -s -H "X-Worker-Token: $WORKER_TOKEN" http://192.168.1.50:9000/v1/audio/transcriptions \
  -F file=@note.ogg -F model=large-v3-turbo -F response_format=text

# force language
curl -s -H "X-Worker-Token: $WORKER_TOKEN" http://192.168.1.50:9000/v1/audio/transcriptions \
  -F file=@note.ogg -F language=ar -F response_format=verbose_json
```

Measured on the laptop RTX 4070: **20–27x realtime** (a 26.2-minute Arabic
recording → 58s, language `ar` auto-detected).

## Dashboard

The worker serves its own **statistics** page at `http://<worker>:9000/` — **not** the console on `:8010`; it
is static files in `static/`, served by this worker. It reports and never transcribes: no upload or record
area, no request log, no exports, no history. The page itself needs no token; the API calls it makes do.

- **The rail brand opens the app.** Clicking `Whisper ASR` in the side rail (or the rail's **Open console**
  link, or the topbar brand) opens the console in a new tab at `http://<the same hostname>:8010/` (derived
  from `location.hostname`, so `127.0.0.1:9000` and a LAN address both land on the right console). To point it
  elsewhere, pass `?app=` once — `http://192.168.1.50:9000/?app=http://192.168.1.50:8010` — and the choice is
  remembered in this browser's `localStorage` (`whisper-asr-app-url`); pass another `?app=` or clear site data
  to change it.
- **Live without a refresh, on two cadences.** `/api/stats` every **500 ms** (KPI strip, chart and the live
  rate) and `/api/system` every **10 s** (GPU card, model and runtime facts — `nvidia-smi` is not free). No
  `/health`, no `/api/jobs`. The DOM is patched in place and a payload identical to the previous one is dropped
  before it reaches the DOM, so 2 Hz cannot flicker (measured: 0 chart mutations over 4 s idle, 1 repaint
  ~500 ms after a new run). A stats request still in flight makes the next tick skip rather than stack. The
  `● Live` badge shows it is running and turns `Reconnecting…` after one failed stats poll; at three it is
  hidden and the health pill reads `Unreachable`. The values then stay on screen dimmed, under a banner
  naming the time of the last good sample, with **Retry now**. A hidden tab stops both cadences (`Paused`)
  and resuming polls immediately; `beforeunload`/`pagehide` stop them too.
- **The rate is real.** While a job runs the throughput tile and the chart show `● N× live`, taken from the
  worker's in-flight reading (`/api/stats` → `active`), and `loading model` while the weights are still
  loading — no rate is invented. Finished values are always labelled with their window (`12.4× latest`,
  `peak 8.6× · last 30 finished jobs`), never as "now".
- **Worker token.** Normally you never see this: opened from the app, the page arrives with a session cookie
  and says **Signed in** (see "Dashboard session"). A direct visit — or an expired 12 h session — falls back to
  the token: with `WORKER_TOKEN` set the first `401` raises a full-card gate — `Worker token needed`,
  "This worker asks for its token before it reports anything. Paste it once — this browser remembers it." —
  with **Save token** (`Checking…`, or `Try again` after a rejection). A typed token stays a draft until the
  worker answers `200`; only then is it stored in this browser, in `localStorage` under
  `whisper-asr-cuda-worker-token`, and sent as `X-Worker-Token` on every API call from then on. A wrong paste is
  handled by what this browser already holds:
  **with no working credential** (first visit, or the saved token was rotated on the worker) the gate stays,
  answers `That token was not accepted. Check WORKER_TOKEN on the worker and paste it again.`, keeps the typed
  text so a typo is easy to fix, and retries only every 30 s so a wrong token cannot hammer the worker;
  **with a saved token that still works** the paste is refused in place instead —
  `That token was not accepted — still using the saved one.` plus a toast — the prompt it was typed in (the
  header panel, or the gate) stays open with the rejected draft still in it, the 2 Hz feed keeps running
  throughout (nothing backs off), and the stored token is never overwritten; if the draft could not even be
  checked (the worker was unreachable) while the saved token still works, the copy is
  `Couldn't check that token — still using the saved one.` instead.
  The header's **Token** button reopens a panel to change or forget it. It is never rendered as text, put in a
  URL, logged, or written to the console — only kept in that browser's storage and sent in the header. An
  **unprotected** worker (no `WORKER_TOKEN`) shows no gate at all.
- **`/docs` is protected as well**, and Swagger UI has no field for the header, so use the `curl` calls
  above for the API reference.

### `/api/stats` — the live feed the page polls (additive keys, 2026-10-27)

`GET /api/stats` used to describe **finished** jobs only, so a 2 Hz chart could not show a rate for the run
that is happening now. It now carries the in-flight reading as well. Every older key
(`jobs_today`, `audio_s_today`, `failed_today`, `median_speed`, `peak_speed`, `jobs_total`, `series`) is
unchanged — these are **added**:

| key | meaning |
|-----|---------|
| `active` | `null` when the GPU is idle, else `{job_id, source: "api"\|"job", model, task: "transcribe"\|"translate", phase: "loading"\|"transcribing", started_at, audio_s, done_s, elapsed_s, speed, sampled_at}` |
| `gpu` | the **last cached** GPU block — `gpu`, `vram_used_mb`, `vram_total_mb`, `vram_free_mb`, `util_pct`, `temp_c` — or `null` until some other route has sampled it once |
| `gpu_sampled_at` | epoch seconds when that block was sampled, `null` while `gpu` is `null`. Past 30 s the VRAM/temperature values are dimmed and dated rather than shown as current (`12 s old` on the tile, `GPU sampled 2 min ago` in the tooltip, no banner); with `gpu: null` the values come from the `/api/system` poll and are never marked stale |
| `loaded_models` | the models resident in VRAM right now |
| `queue` | requests waiting for the GPU (a plain counter; the same number `/api/system` reports) |
| `uptime_s` | seconds since the worker started |

- **`phase: "loading"`** is published as soon as a transcription owns the GPU and before the weights are
  touched: `audio_s` and `speed` are `null` there, because there is no length or rate yet — the page says
  "loading model" instead of inventing a number.
- **`speed` is real, not projected.** `done_s` is the end (in audio seconds) of the last segment the model
  actually produced and only ever grows; `elapsed_s` is measured from GPU-work start; `speed` is
  `done_s / elapsed_s` (2 dp) and is `null` until both are non-zero. `sampled_at` (epoch seconds) is the
  time of that last sample, so a stalled stream is visible as an old `sampled_at` rather than a rising rate.
  The live rate **includes the model load**: `t0` is taken before the weights are acquired, so `speed` starts
  below the final figure and converges on the finished job's `speed` (both measure the same clock, so by the
  end they agree).
- **`series` is now the last 30 finished jobs** (was 24), oldest → newest, so the chart and the console's
  30-job window line up. Nothing else about `series` changed.
- **Cost.** It stays a microsecond-scale in-memory read: the job store under its lock, the published
  `active` snapshot, `loaded_models` (a dict lock, not the GPU lock) and the **last cached** GPU block. It
  never calls `_sys()`/`_gpu()` — a cold `nvidia-smi` on a busy card can outlast the page's 4 s abort budget,
  and three misses would show "Unreachable" mid-transcription — and never walks the models folder. It does
  not refresh that cache either: `/api/system`, `/health` and the text routes (`/text/generate`,
  `/text/download`) refill it through `_sys()`, and the app polls `/health`, so the sample is normally only a
  few seconds old; `gpu_sampled_at` carries its real time so a stale tile is visible instead of trusted. The
  handler is `def`, so Starlette runs it in the threadpool: nothing here can block the event loop.
- **The polls no longer fill the access log.** A `logging.Filter` on `uvicorn.access` (`_QuietPolls`, installed
  when the module is imported, so `python server.py` and `uvicorn server:app` are both covered) drops only `GET`
  + `200` on exactly `/api/stats` and `/api/system`; every 4xx/5xx,
  `/health`, `/v1/*`, uploads and every write still logs a line, and the log level is untouched. Without it
  the 2 Hz page would write ~7,200 lines an hour over everything that matters. The token travels in a
  header, so it cannot appear in an access line.
- **Session instead of a pasted token (owner decision 2026-10-27).** Open the page from the app: the app signs a
  60-second, single-use ticket for this worker (`POST /api/workers/{id}/dashboard-ticket`) and the browser lands
  on `GET /dashboard?ticket=…`. That route verifies the HMAC (key derived from this worker's `WORKER_TOKEN`),
  spends the ticket id so a reload or a shared link is refused, sets an **HttpOnly, SameSite=Lax, Path=/**
  cookie (`whisper_worker_session`, 12 h, `Secure` only over https, no token inside) and 302s to `/`, so the
  ticket never stays in the URL or the history. The page then says **Signed in** and its API calls ride on the
  cookie; the token field stays as the fallback for a direct/advanced visit. A bad, expired or replayed ticket
  gets one clean page — `Open the app to start a new session.` — and never echoes the ticket. The spent-ticket set
  is **per process**: a restart or a second uvicorn process can redeem an unspent ticket within its 60 s.
  `_RedactTickets` (the second `uvicorn.access` filter, installed at import) rewrites `/dashboard?ticket=…` to
  `/dashboard` before it is formatted, so the ticket cannot reach the log.
- **A cookie is ambient, so cookie writes must be same-origin.** `SameSite=Lax` stops a cross-*site* form but not
  one from another port on this host (same site, different origin), and several management routes take no body
  (`POST /text/unload`, `/download/cancel`, `/models/{id}/unload`, `/text/download/cancel`). So every non-GET/HEAD
  request authenticated by the session cookie is refused `403` unless the browser sends `Sec-Fetch-Site:
  same-origin` (what the page's own `fetch` sends) or an `Origin` equal to this worker's. Token and `curl` clients
  are unaffected. `POST /dashboard/logout` (the Access row's **Sign out**) clears the cookie; rotating
  `WORKER_TOKEN` revokes every session at once.
- **External clients use the app, not this port.** Hermes STT, scripts and any other OpenAI client should point at
  the app (`https://app.local/v1`) — the app holds `WORKER_TOKEN`, the queue and the model choice and forwards to
  this worker. Direct `:9000` access with the token stays for the dashboard and advanced/manual use.
- **Deploy.** The live `whisper-asr-api` container bind-mounts `server.py` **and `static/`** into `/work`, so
  a page edit is live on reload (no restart) and a `server.py` edit needs `docker restart whisper-asr-api`.
  A rebuilt or recreated container takes both from the image instead — the baked image still carries the old
  page and the old `server.py` until it is rebuilt on the GPU box (see "Deploying a change to the worker" —
  never `docker compose up` in this folder without `--env-file ../../.env`, or the worker comes back
  unauthenticated).

## Wiring Hermes to it

**Point Hermes at the app, not at this port.** The app (`https://app.local/v1`, or its LAN address on `:8010`)
holds `WORKER_TOKEN`, the queue and the model choice and forwards here, so Hermes needs **no** worker token and
keeps working when the worker is restarted or the token rotated. The direct form below is for an advanced or
standalone worker (no app in front of it); it needs the token and reaches `:9000` directly.

`~/.hermes/config.yaml`:

```yaml
stt:
  provider: openai
  language: ''                                  # auto-detect — see gotchas
  openai:
    base_url: http://192.168.1.50:9000/v1       # the /v1 suffix is required
    api_key: <WORKER_TOKEN>                     # from the repo .env — the worker's token, not a provider key
    model: large-v3-turbo
    timeout: 900                                # default 60s caps ~30min of audio
```

**`api_key` is not optional once `WORKER_TOKEN` is set.** Hermes' OpenAI STT client sends that value as
`Authorization: Bearer <token>`, which this worker accepts as the same secret as `X-Worker-Token`. Without
it every call answers `401 {"error": "unauthorized"}` — the deliberate break of #50 S0. The same token is
what the console's `GPU worker` row stores, so there is one secret to rotate, in the repo `.env`.

A client that cannot set a key at all is the only case that needs help: put a reverse proxy in front of the
worker that adds `X-Worker-Token`. With `WORKER_TOKEN` **empty** (a loopback dev box) no header is needed
and `api_key` may be any placeholder.

## Security (#50 S0, built 2026-10-27)

- **Token.** `WORKER_TOKEN` (the repo `.env`, generated by `make init`) is required on every API route
  (`/health`, `/v1/*`, `/api/*`, `/download*`, `/config`, `/models/*`, `/text/*`, `/openapi.json`, `/docs`).
  Missing or wrong → `401 {"error": "unauthorized"}`. The check runs in one middleware, so a route added
  later is protected by default.
- **Short tokens are accepted, and said out loud.** Anything non-empty is enforced here, but under 16
  characters the startup log adds a `SECURITY:` warning: a short token is guessable on a LAN. That is the one
  difference from the **native** worker, which refuses to start under 16 characters (`worker/worker.py`
  `main`). Refusing here instead would take a running worker offline mid-deploy; `make init` generates a
  long token, so rotate it in `.env` and restart.
- **A token that can't travel in a header is warned about.** Non-ASCII or control characters can never be
  presented by a client, so every call would 401 with no explanation; startup names it as a `SECURITY:` risk —
  use printable ASCII.
- **A rejection is logged once per burst.** `401 GET /health from 192.168.1.50`, never the header or the token,
  and after the first line at most one per minute (`+N more since the last line`) so a wrong-token client
  retrying in a loop can't flood the log.
- **The public check judges the raw path.** Only exactly `/` (and `/favicon.ico`, which 404s) or a `/static/`
  path with no `.`/`..` segment is public; the path is decoded but never collapsed, so
  `/models/../../../static/unload` stays protected instead of looking like `/static/unload`.
- **Header (exact):** `X-Worker-Token: <the token>` — one line, no `Bearer`. The OpenAI form
  `Authorization: Bearer <token>` is accepted too, with the **same** secret (that is what the app's
  `openai_compatible` worker row and Hermes send); it is a second spelling, not a second credential. Both
  travel in plain HTTP on the LAN, so anyone who can sniff the network can read them; they stop casual use,
  not a determined attacker.
- **Dashboard.** `/` and `/static/*` load without a token, deliberately: the page renders, notices the
  `401` and asks for the token (see "Dashboard" above), keeping it in that browser only. `/favicon.ico` is
  exempt from the check as well, but the worker serves no favicon, so it answers `404` (nothing loads
  either way). `/dashboard` (the session exchange) is public too: the signed ticket in its query is its own
  credential, and the route is what turns it into the cookie.
- **App.** Nothing to paste on Linux: `GPU worker (this machine)` is the row the app registers for itself, and
  it is **filled** from `.env` `WORKER_TOKEN` on every boot (and when the row is created) **while it has no
  token** — see `WorkerStore.seed_local_cuda_token`. Two limits on purpose: a token somebody typed into that
  row is never overwritten (the app logs one warning that `.env` and the row disagree — make them the same, or
  the worker answers 401 and the console shows `auth failed`), and rows added for **other** machines are never
  touched. The native "This Mac" row has always mirrored `.env`. The startup log line
  `local CUDA worker row <id>: token filled from WORKER_TOKEN (.env)` is how you can tell it was filled rather
  than typed (no UI badge yet; System → Workers shows a masked hint either way). The native row sends
  `X-Worker-Token`; an `openai_compatible` row (this worker on Linux) sends `Authorization: Bearer` — both are
  accepted.
- **Order matters on the live box:** the row must carry the token **before** the worker starts requiring it.
  The app does that itself on boot, so the safe order is: put `WORKER_TOKEN` in `.env`, restart the app (it
  fills the row), then rebuild + recreate the worker. Exact steps under "Deploying a change" below.
- **Bind.** `WHISPER_BIND` (default `0.0.0.0`) is the interface uvicorn binds *inside the container*; the app
  container needs `0.0.0.0` (it reaches the worker through `host.docker.internal:9000`). `WORKER_HOST_BIND`
  (`worker/setup.sh gpu-start` exports it from `.env`) is the host side of the published port and should stay
  **`0.0.0.0` while the app runs in Docker**: `host.docker.internal` resolves to the host's gateway address,
  which a `127.0.0.1` publish refuses — the console would read "worker offline". Publish on loopback only when
  the app itself runs natively on this same host; the token, not the bind, is what protects the port. Startup
  logs the effective bind and the auth mode, and warns when the API is open on the LAN with no token.
- **Healthcheck.** The compose file's healthcheck and the image's baked `HEALTHCHECK` (`Dockerfile.api`) both
  send `X-Worker-Token` from the container's own env when it is non-empty, so they stay green in both modes.
- **Starting it by hand.** `worker/setup.sh gpu-start` exports `WORKER_TOKEN`, `WHISPER_BIND` **and**
  `WORKER_HOST_BIND` from the repo `.env`; its callers are the host helper's `start_gpu` action
  (`worker/host-helper.sh`, i.e. the "Set up this machine as a GPU worker" button) and
  `sh worker/setup.sh gpu-start` by hand. There is no Makefile target. Compose itself only reads the compose
  file's own folder, so starting it by hand from `worker/cuda` with a bare `docker compose up -d` would come
  up **unauthenticated** and on every interface — pass the file:
  `docker compose --env-file ../../.env up -d`.

### Deploying a change to the worker (#50 S0)

`server.py` and the other modules are **COPYed into the image**, so `--force-recreate` alone deploys nothing —
the image has to be rebuilt. In this order:

```bash
# 1. The app first: its boot fills the local CUDA row with WORKER_TOKEN from .env.
#    (Reverse order = a worker demanding a token the console doesn't have yet: `auth failed`, jobs and Live dead.)
docker compose up -d --build app

# 2. The worker, rebuilt (gpu-start only builds when the image is missing, so it can't do this step for you;
#    use it for a first install, not for a code change).
cd worker/cuda
docker compose --env-file ../../.env up -d --build whisper-asr-api

# 3. Post-check, from the host: 401 without the header, 200 with it.
set -a; . ../../.env; set +a                # WORKER_TOKEN into this shell (skip if it is already exported)
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:9000/health        # 401
curl -s -o /dev/null -w '%{http_code}\n' -H "X-Worker-Token: $WORKER_TOKEN" http://127.0.0.1:9000/health   # 200
```

Reading the post-check: a **`200` from the first command** means the token never reached the container — check
`.env` and that step 2 read it (`docker inspect whisper-asr-api --format '{{.Config.Env}}'`). A **`401` from the
second** means the token in your shell is not the container's (`set -a; . ../../.env; set +a` again). If the
console shows `auth failed` while both curls pass, the row and the worker disagree — the app logs
`differs from WORKER_TOKEN in .env` at boot; make them the same.

## Operations

```bash
# from this repo (the homelab copy is frozen; do not run it there)
cd worker/cuda
docker compose --env-file ../../.env up -d   # start (the token lives in the repo .env)
docker compose logs -f --tail 50          # follow
docker compose down                      # stop
docker compose up -d --build             # rebuild after Dockerfile.api change
```

Model cache lives in `./models` (3.1 GB, gitignored) so recreates don't re-download.

## Idle unload per kind (MI, #64n–p, built 2026-10-31)

Each kind of model has its own **Unload when idle** timer, set from the console (S2) through `POST /config` and
**saved** in `$DATA_DIR/idle.json` (`./data/idle.json` here, git-ignored, survives a recreate):

| kind | covers | key | default |
|---|---|---|---|
| `whisper` | every speech-to-text model (Whisper **and** Parakeet, one timer) | `whisper_idle_unload_min` | `WHISPER_IDLE_UNLOAD_MIN`, else 5 |
| `text` | the built-in text model (llama.cpp) | `text_idle_unload_min` | `TEXT_IDLE_UNLOAD_MIN`, else 5 |
| `tts` | the voice model (LFM3-Audio `llama-server` child) | `tts_idle_unload_min` | `TTS_IDLE_UNLOAD_MIN`, else 30 |

```bash
# set two timers (all-or-nothing: one bad value = 400 invalid_idle and nothing changes)
curl -s -X POST localhost:9000/config -H "X-Worker-Token: $WORKER_TOKEN" -H 'content-type: application/json' \
  -d '{"whisper_idle_unload_min": 60, "tts_idle_unload_min": "never"}'
# what is in force, per kind, with the countdown
curl -s localhost:9000/health -H "X-Worker-Token: $WORKER_TOKEN" | jq .idle
```

- Values: an integer **1–1440** minutes or `"never"`. Booleans, floats, 0, negatives and null are refused.
- **"never" only switches the timer off** (owner Q1 = A). When Whisper, the text model or LM Studio needs the card,
  an idle model is still unloaded — a sentence being spoken never is.
- The saved value beats the env; `/health` → `idle` shows `saved` and each kind's `default` (env or code).
  A corrupt `idle.json` is logged and read as "nothing saved"; a failed write answers `500 idle_not_saved` and
  changes nothing.
- `whisper_floor_min` (Live's keep-warm floor, 0–1440) is **transient**: never written, gone after a restart.
  While it is > 0 the whisper timer in force is `max(floor, setting)`.
- The legacy `{"idle_unload_min": n}` still works (0–1440, `0` = unload after every request) and is saved as the
  whisper value.
- Idle time counts from the **end** of the last request (a long file is no longer "idle" the moment it ends) on
  a monotonic clock, and a new value applies at once against the time already idle (the idle loop runs every 10 s).
- `POST /tts/unload?if_idle=1` stops the voice child only when it is idle: never waits, `409 {"error":"speaking"}`
  while a sentence is spoken.
- Full wire format: `docs/API-CONTRACT.md` → "Idle unload per kind (MI, #64n–p)".
- **Deploy:** `idletimers.py` is a new module. `server.py` imports it, so the container must be **recreated**
  (`docker compose up -d --force-recreate`) or rebuilt so it gets the new bind mount. A plain `docker restart`
  keeps the old mount list, and the worker then fails to start with `ModuleNotFoundError: idletimers`.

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
- **Parakeet is English only.** `language=ar` (or any code but `en`/empty) and `task=translate` answer
  `400 language_unsupported` / `400 task_unsupported` on that model — by design, see "Parakeet (P11)" below.
  The app routes non-English audio to Whisper; this worker is the backstop.
- **A dead CUDA context is not an OOM.** `RuntimeError: parallel_for failed: cudaErrorInvalidDevice: invalid
  device ordinal` (raised from faster-whisper's `encode`) means the model's context is gone, not that the card
  is full — freeing memory does not heal it. A transcription now drops that model, loads it again (a fresh
  context) and retries **once**; a second failure is the same 500 as before, and a genuine `vram_insufficient`
  is still 507. `/health`'s `context_recovery: {count, model, reason, at}` counts these: if the count keeps
  rising, recreate the container.

## Parakeet (P11 S1a, built 2026-10-29)

**Parakeet TDT 0.6B v2 by NVIDIA — CC-BY-4.0** (`istupakov/parakeet-tdt-0.6b-v2-onnx`, a CUDA/numpy ONNX
conversion of `nvidia/parakeet-tdt-0.6b-v2`), run **inside this image** through `onnx-asr 0.12.0` +
`onnxruntime-gpu 1.22.0` (ONNX Runtime's CUDA 12 / cuDNN 9 build, on the base image's own cuBLAS/cuDNN).
It is the second engine beside faster-whisper and appears as the model id `parakeet-tdt-0.6b-v2` (aliases
`parakeet-v2`, `parakeet`, the repo id). English only. The Silero VAD (`istupakov/silero-vad-onnx`, MIT,
2 MB) is downloaded **with** it and is part of "installed": without VAD the model is not considered present.

```bash
# what this worker will run, and on what
curl -s -H "X-Worker-Token: $WORKER_TOKEN" http://127.0.0.1:9000/health | python3 -I -c \
  'import json,sys; print([m for m in json.load(sys.stdin)["models"] if m["engine"] == "parakeet"])'
# download the provider's file set (fp32 on cuda, int8 on cpu) + the VAD
curl -s -X POST -H "X-Worker-Token: $WORKER_TOKEN" -H 'content-type: application/json' \
  -d '{"model_id":"parakeet-tdt-0.6b-v2"}' http://127.0.0.1:9000/download        # 202; 400 unknown, 403 not allowlisted
# transcribe (English), and the two refusals
curl -s -H "X-Worker-Token: $WORKER_TOKEN" -F file=@clip.wav -F model=parakeet-tdt-0.6b-v2 \
  http://127.0.0.1:9000/v1/audio/transcriptions                                  # 200
curl -s -o /dev/null -w '%{http_code}\n' -H "X-Worker-Token: $WORKER_TOKEN" -F file=@ar.wav \
  -F model=parakeet-tdt-0.6b-v2 -F language=ar http://127.0.0.1:9000/v1/audio/transcriptions   # 400
```

**`PARAKEET_PROVIDER`** (`cuda` and `cpu` as below; the compose default is now `auto`, next paragraph; `cuda` was L1's decision 4) picks the file set and the execution
providers — `cuda` loads **fp32** (2.51 GB, `encoder-model.onnx` + its `.data`) on `CUDAExecutionProvider`
with the CPU EP as the fallback for unsupported ops; `cpu` loads **int8** (661 MB) on the CPU EP only.
Measured 2026-10-29 here: fp32/CUDA peaks at **3.7 GB** of VRAM for a command and up to **5.4 GB** on a 900 s
chunk (that is why a long Parakeet run evicts Whisper first and answers `507 vram_insufficient` with
`detail: "parakeet_long_audio"` instead of letting CUDA abort); `int8`/CPU uses **no VRAM at all**, lives in
its own single-slot cache and its own lock (`_parakeet_lock`), so an English dictation command answers while
a Large-v3 meeting chunk is still running.

**`PARAKEET_PROVIDER=auto`** (P11 S1c, the compose default since 2026-11-01; owner Q1 = A). A clip up to
`PARAKEET_CPU_MAX_S` seconds (default **30**, e.g. a Home Assistant voice command) runs on a **CPU int8** session:
no VRAM, no eviction, so a resident Turbo stays loaded, and it has its own lock and cache slot. Longer audio runs on
the **GPU fp32** session through the normal VRAM plan (3,800 MB, 5,450 MB above 120 s). The duration comes from the
container header; an unreadable one is planned as long (GPU). The CPU copy follows the `whisper` idle timer, and
unload/remove act on both copies. `auto` keeps **both file sets** on disk (3.17 GB, +0.66 GB over `cuda`) and
`POST /download` fetches both at the pinned revision, then verifies the sha256 of every large file (a mismatch fails
the download and deletes only the mismatching files). No new pip package. The `/health` Parakeet row publishes `provider: "auto"`,
`need_mb_long: 5450`, `long_audio_s: 120` and `cpu_max_audio_s: 30`, so the app never hard-codes them. Switching an
existing worker to `auto` shows Parakeet as "not downloaded" until the int8 set is fetched (click Download).

**Two findings from building this stage — do not "simplify" them away:**

1. **VAD is mandatory, and it must be fed short windows.** Without Silero, onnx-asr's TDT decoder silently
   returns an **empty** transcript (no exception, no warning) on most inputs from ~4 s up — int8 *and* fp32.
   Merging past 100 ms of silence (the Whisper path's 500 ms) therefore makes it worse, not better: a 5 s
   clip became one 3.7 s segment and decoded to 0 characters.
2. **`batch_size=1` is a correctness setting.** onnx-asr decodes up to 8 VAD segments in one padded batch by
   default; on this model that both **drops** segments (10 s clip: 48 chars batched vs 69 one at a time) and
   **changes** text of segments it does return. One 900 s chunk = 238 segments, 14,897 chars, **17.3 s wall
   (52× realtime)** at batch 1 on fp32/CUDA — above the 15× bar with margin. A segment that still decodes to
   nothing is retried in halves (down to ~1 s) before it is treated as silence.

The **download allowlist must contain both repos** — `istupakov/parakeet-tdt-0.6b-v2-onnx` **and**
`istupakov/silero-vad-onnx` — or `POST /download` answers `403` (the compose default lists both). Nothing is
baked: the weights download at runtime into `./models`, like Whisper's. Rebuilding this worker grows the
image by **+0.88 GB** (6.12 → 7.01 GB), owner-approved.

## Arabic-dialect Whisper Turbo (#68 S2)

Model id `large-v3-turbo-ar` (aliases `turbo-ar` and the repo id), display name "Whisper Turbo · Arabic dialects":
`oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2` (Apache-2.0, Turbo fine-tune on 13 dialects, <= 30 s clips,
no timestamps), pinned to revision `b12b09bc6601...` and its LFS sha256. It is an ordinary Whisper row (same idle
timers, same GPU lock, `WHISPER_MAX_LOADED` unchanged, about 2.4 GB of VRAM like Turbo) with three differences:

- **It is converted here.** `POST /download` fetches the 3.2 GB fp32 checkpoint (six files, no sample wavs),
  checks the sha256 (`/health.download.phase` = `verifying`), then converts it on the CPU to CTranslate2 float16
  in a cancellable child (`phase` = `converting`, `ct2convert.py`; 128-mel `preprocessor_config.json` from
  `processor_config.json`, patched tokenizer config in a staging copy, `dtype`->`torch_dtype` shim), checks the
  output loads with 128 mels and **deletes the fp32 source**. Result: `models--oddadmix--...-v2/ct2/` plus a
  `source.json` (revision, source sha256, converter versions, output sha256), 1.6 GB. A sha mismatch removes every partial
  file; a failed conversion removes only its own folders. Both set `download.status=failed` with the reason in `error` and the
  failing `phase`, plus `code` (`download_failed` | `checksum_mismatch` | `conversion_failed`) and `elapsed_s` (the
  conversion's seconds). A failed conversion, and a cancel while `converting`, **keep the verified 3.2 GB download** (the fp32
  source is deleted only after a successful conversion); `POST /download/convert {"model_id": "large-v3-turbo-ar"}` converts it
  again without downloading (`409 no_source` when nothing is kept), and the model row's `convertible` says it is waiting.
  `DELETE /models/large-v3-turbo-ar` removes the folder.
- **Arabic only.** `language` other than `ar` answers `400 language_unsupported`; empty or `auto` becomes `ar`
  (no language detection runs). The refusal is generic: any row with `languages` gets it (Parakeet: `en`).
  `task=translate` and `/v1/audio/translations` answer `400 task_unsupported` too (trained on transcription only).
- **No vocabulary prompt.** `initial_prompt` is dropped for this row (`promptable: false` in the model row).

## Text-to-speech (stage MT, built 2026-10-30 — laptop build + owner test pending)

**LFM3-Audio 2B by LiquidAI — LFM Open License v1.0** (`license: other`, `license_name: lfm1.0` on the model
card), Q8_0 weights + the F16 audio projector from `LiquidAI/LFM3-Audio-2B-GGUF`, **pinned to commit
`02355c1a141e464a064f2ab2c276638dbcb7f38a`** (both files' sizes and sha256s are in `ttsmodels.py`). English and
Arabic, voices `male`/`female`, 24 kHz mono 16-bit. L1c measured ~3.2 GB of VRAM at `-c 8192`, RTF ~0.17-0.20,
first audio after ~0.03 s when streamed; Q8_0 was the better Arabic voice (owner rule: never Q4).

It runs in llama.cpp's own **`llama-server`** (tag **b11960** = commit `8642541b255bfb5dc39cd351a178be09013a55d6`,
`LLAMA_CPP_SHA`; the build fails if the clone is any other commit — built in `Dockerfile.api` stage 1b) as a **child
process of this worker**, bound to `127.0.0.1:10480` inside the container and never published:

```text
llama-server -m <Q8_0> -mm <mmproj F16> -c 8192 -ngl 999 -np 1 --host 127.0.0.1 --port 10480 --no-webui
```

Differences from the L1c spike command, on purpose: **`-rea off` is dropped** (it only touches the chat template,
and the spike found it ignored there anyway; `/tts` never uses the chat path), and **no `temperature`** is sent
with a request — llama-server's default sampling, deterministic per `seed`. If the laptop's voice differs from the
L1c samples, these two are the first things to put back.

`llamaserver.py` supervises it (generic, reused by L13): its own process group, ready = `GET /health` 200 (503
while loading, `TTS_READY_TIMEOUT_S` limit, default **60 s** → 504), stop = SIGTERM → 5 s → SIGKILL on the group,
crash check on every call with restarts after 1/2/4 s, at most 3 in 5 minutes, then `failed` with the reason.
The restart delay is slept **before** the GPU lock is taken, so a crashing child never queues a transcription
behind its backoff; the ready wait does hold the GPU lock (the child is allocating VRAM). Worker shutdown aborts a
start in either phase at once (an abort event, and SIGTERM to the group without waiting for any lock). The
failure history belongs to the TTS runtime, not to one supervisor: an idle unload, a model switch or an eviction
keeps a `failed` state (and its reason in `/tts/models` and `/health`) and the spent restart budget; only the
owner's `POST /tts/unload` (or a delete) clears it. Only the last 50 startup lines are kept, as the failure reason;
after ready the child's output is read and dropped. The child's environment is an allowlist (`PATH`,
`LD_LIBRARY_PATH`, `HOME`, `TZ`, `LANG`, `LC_*`, `CUDA_*`, `NVIDIA_*`): it never gets `WORKER_TOKEN`, proxies or
provider settings. A llama.cpp allocation failure kills the child, not the worker (→ 502).

```bash
# what is installed / running
curl -s -H "X-Worker-Token: $WORKER_TOKEN" http://127.0.0.1:9000/tts/models
# download (2.42 GB, sha256-verified, 202) — 409 refused below a 6 GB card, 409 while another runs
curl -s -X POST -H "X-Worker-Token: $WORKER_TOKEN" -H 'content-type: application/json' \
  -d '{"model_id":"lfm3-audio-2b-q8"}' http://127.0.0.1:9000/tts/download
# speak: raw PCM (no WAV header) -> wrap it yourself, e.g. with sox/ffmpeg
curl -s -X POST -H "X-Worker-Token: $WORKER_TOKEN" -H 'content-type: application/json' \
  -d '{"text":"مرحباً بك","voice":"female","lang":"ar","seed":424242}' \
  http://127.0.0.1:9000/tts/speak -o out.pcm
ffmpeg -f s16le -ar 24000 -ac 1 -i out.pcm out.wav
```

| route | answers |
|---|---|
| `GET /tts/models` | `{supported, reason, models:[{id,label,size_bytes,revision,installed,checksum_checked,vram_mb,loaded,…}], download:{status,model_id,bytes,total,error,started_at,finished_at}, runtime:{state,model,since,restarts,reason,…}}` |
| `POST /tts/download {model_id}` | 202 started · 200 already installed · 400 unknown · 409 `busy` / `refused` (card below 6 GB) |
| `POST /tts/download/cancel` | the state · 409 when nothing runs |
| `DELETE /tts/model {model_id, unload?}` (or `?unload=1`) | 200 · 409 `loaded` (without unload), `downloading`, `busy` (a sentence is playing) · 404 not on disk |
| `POST /tts/load {model_id?}` | 200 · 404 `model_missing` · 503 `not_supported` · 507 `{need_mb, free_mb}` · 502 `child_failed` · 504 `timeout` |
| `POST /tts/unload` | `{ok, loaded:false, was_loaded}` (also clears a `failed` child) · `?if_idle=1`: never waits, 409 `speaking` while a sentence plays, keeps the failure history |
| `POST /tts/speak {text, voice, lang, seed?, model_id?}` | 200 streamed `application/octet-stream`, `X-Sample-Rate: 24000`, `X-Evicted-Text-Model: 0/1` (this request); auto-loads · 413 `text_too_long` (> 600 chars, `TTS_MAX_CHARS`) · 422 `unknown_voice`/`unknown_lang`/`empty_text`/`invalid_seed`/`invalid_text` (an unpaired surrogate) · 409 `model_missing`/`busy` · 507 · 502 (also a child that dies inside the WAV header) · 504 · 503 |

- **Validation is ours.** llama-server silently speaks an unknown voice as `female`; the worker answers 422 first.
  `seed` defaults to 424242 (the L1c seed; output is deterministic per seed).
- **The WAV header is stripped.** A streamed llama-server WAV carries a bogus `nFrames`/data size, so the worker
  walks the RIFF chunks, checks `fmt ` = PCM 24000 Hz / 1 ch / 16 bit (`WAVE_FORMAT_EXTENSIBLE` only with the PCM
  sub-format GUID; anything else → 502) and streams only the samples, always in whole 2-byte samples.
- **Locks.** The GPU lock (`_model_lock`) is held only while the worker decides VRAM and starts the child; speech
  itself serialises on the TTS runtime's own lock, so a transcription is not queued behind a sentence.
- **VRAM.** A load needs `3300 + 300` MB free. Short → the idle built-in text model is unloaded (as for a
  transcription); still short → 507. **Whisper is never evicted for speech.** The other way round, a
  transcription hands the card over itself: when it does not fit it stops the **idle** TTS child **first**
  (the ~3 GB a reply leaves behind; the next `/tts/speak` loads it again), then the idle text model, and only
  then answers 507. A sentence that is being spoken is never cut off. An unreadable free figure does not block
  the load (the child, not the worker, would die).
- **Clean-up model vs TTS (owner-policy default, change it if you disagree).** When `/text/generate` is short of
  VRAM, an **idle** TTS child is stopped so the clean-up model fits; a sentence that is being spoken is **never**
  cut off — the clean-up answers 507 instead. While the child runs, every 507 (text and Whisper) lists it in
  `holders` as `{"name": "tts:<id>", "mb": 3300}`, and the clean-up's message names it ("Whisper holds … and the
  TTS model holds … of this card's …") instead of blaming Whisper alone.
- **Idle unload** after the saved `tts` timer, else `TTS_IDLE_UNLOAD_MIN` (30) minutes, or never (see "Idle unload per kind"); startup deletes `*.part` under `TTS_MODELS_DIR`;
  shutdown stops the child.
- **Privacy.** The text goes to the child and nowhere else: never logged (errors by type only), the child's output
  is dropped after ready, and a test sends a sentinel through every path and greps every log record for it.
- **`/health`** gains `tts: {supported, installed, loaded, state, vram_mb}`; every older key is unchanged.
  `supported: false` (with `reason` in `/tts/models`) means the image has no `llama-server` — an older image,
  or the Mac's native worker.
- **Why a source build, not the official binary (pending owner yes).** This image derives from
  `rhasspy/wyoming-whisper` = **Debian 12 bookworm, glibc 2.36**; the official `server-cuda-b11960` binary is built
  on Ubuntu 24.04 (glibc 2.39) and would not start here. Stage 1b builds `llama-server` on Ubuntu 22.04 (glibc
  2.35) for `CUDA_ARCHS`; the one-line alternative is in the Dockerfile comment. A build-time `ldd` check fails
  the image if any library or glibc symbol is missing.
- **Image size growth: measure on the laptop** (the CUDA image is never built on the Mac): record the
  `docker image ls` size before and after stage 1b here.

## Built-in text model (#44, stages 1–2)

The clean-up / translation model (which one is the #47 registry's call — Qwen3.5 2B by default) runs
**inside this image** with llama.cpp (the pinned `llama-server` binary, **compiled from source for sm_89** in the
first stage of `Dockerfile.api`, run as a supervised child process since L13) — nothing is installed on the host. Weights are GGUF files under `./models/text` (= `/models/text`, `TEXT_MODELS_DIR`),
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
- Idle unload after the saved `text` timer, else `TEXT_IDLE_UNLOAD_MIN` (5) minutes, or never (see "Idle unload per kind"); `TEXT_MODEL` picks the default row.

### Custom models from Hugging Face (#49, owner-approved 2026-10-26)

`textcustom.py` adds the GGUF files the owner adds himself. They are stored in `custom.json` **next to the
weights** (`/models/text/custom.json`, on the same volume), merged into the registry at read time, and listed
after every built-in row with `custom: true` / `group: "custom"`.

- `POST /text/custom/inspect {source?, repo, revision?}` → the repository's files, the licence and the caps.
  `repo` takes `owner/name`, `https://huggingface.co/owner/name` or `.../name/tree/<rev>`; a file link
  (`/resolve/…`, `*.gguf`) and any other host are refused with their own sentence, and **nothing the caller
  typed is ever fetched**. Blocked rows stay in `files` with the approved reason (too big / split / no
  checksum / unsupported architecture / not a text model). A **vision projector** (`mmproj-*.gguf`, which
  carries `general.architecture: clip` — a real architecture) or any other non-`model` `general.type` is
  blocked with `blocked_code: "not_model"` and refused by `POST /text/custom/model` (422), so a 0.6-1.3 GB
  projector can never be downloaded and then deleted by the post-download probe. 404 for no public repo, 422
  for no GGUF, 502 when the Hub does not answer.
- `POST /text/custom/model {repo, file, revision, licence_ack: true}` → `202` and the download starts. The
  entry is written **before** the download, is pinned to the commit sha resolved at add time (49f), and adding
  never selects the model. Caps: **12 GiB per file, 24 GiB in total, 5 models**, each with its own sentence
  and env-overridable with `TEXT_CUSTOM_MAX_FILE_MB`, `TEXT_CUSTOM_TOTAL_MB`, `TEXT_CUSTOM_MAX_MODELS`
  (a cap is printed as it is: `12 GB` for the default, `1 MB` or `1.5 GB` for an override, and `1 custom
  model` rather than `1 custom models`).
  A repository that names no licence cannot be added; `other` + `license_name` is allowed through the tick.
- `DELETE /text/custom/model?model=<id>` (`Remove from list`) drops the entry only, and answers 409 while the
  model is in memory (`In memory — unload it to remove it.`), downloading (`Wait for the download to
  finish.`) or still on disk (`Remove it from disk first.`). `Remove from disk` stays `DELETE /text/model`.
  The check and the removal happen under the downloader's own state lock, so a download cannot be started
  between them. Every store mutation is one locked read → re-check → write, so concurrent adds cannot lose
  an entry or both pass a cap (the caps are re-checked against the store, not against what the request read).
- A custom row never publishes an invented peak: `vram_unknown`/`vram_estimated` are true and
  `peak_mb`/`need_mb`/`kv_mb`/`kv_mb_per_1k` are `null`. Its `min_total_mb` is the **file's own size**, a
  lower bound the card's band gate can use (a 5 GB GGUF is refused on a 4 GB card), and a `/text/context`
  change for it answers **409** with `code:"context_unknown"` and `This model's memory use isn't known, so
  the context can't be checked against this card.` instead of a 507 built from a fabricated peak (the code is
  what lets the app keep the owner's choice rather than treating it as a busy worker, whose 409 has
  `busy:true` and no code). It is never Suggested, and it is not
  gated by the card at download time (Q5: the file downloads on an `off` card, it just cannot run there).
- The GGUF header (architecture, `<arch>.context_length`) is read with one bounded ranged request (≤ **2 MiB**
  per file, 64 KiB windows, 12 files per inspect) and only GGUF **v2/v3** is parsed — v1 uses 32-bit counts
  and lengths, so it is refused rather than misread. `SUPPORTED_ARCHITECTURES` is this image's llama.cpp
  **0.25.3 / lib 0.5.0** table (`TEXT_SUPPORTED_ARCHES` replaces it; `tests/test_textcustom.py` re-derives it
  from `libllama.so` and skips when the library is absent).
- The authoritative check is a **CPU-only load in a child process** at the end of a custom download
  (`PROBE_TIMEOUT_S = 30`): the image's own `llama-server` started on the file with no GPU (`CUDA_VISIBLE_DEVICES`
  empty, `-ngl 0`, 512-token context) on a free loopback port. Ready = loaded; the child exiting while loading =
  refused; no binary, cannot start or not ready in time = no answer (never deletes the file). A definite refusal records `load_refused` on the entry
  (with the architecture and whether that table knew it), deletes the unusable file and reports the sentence
  — the row then answers `409` to a `Retry` instead of downloading again. A refusal recorded by a worker
  whose table **lacked** that architecture is ignored once this worker supports it (the row becomes
  retryable and a successful probe clears the record). A probe that **gives no answer** (timeout,
  missing binary, out-of-memory) changes nothing: a verified download is never deleted over silence.
- All Hub traffic goes through one `Http` class: `requests.Session(trust_env=False)` (no proxy/.netrc), an
  explicit ≤ 5-hop redirect loop that checks every `Location` host **before** fetching it (huggingface.co and
  its CDN suffixes only), `Accept-Encoding: identity`, a 12 MiB JSON cap, and ranged reads that require
  `206` with a `Content-Range` starting at the requested offset.
- `/health` and `/api/system` gain `text_model.custom` (`used_mb`/`total_mb` (the **cap**)/`models`/
  `max_models`/`max_file_mb`/`free_disk_mb`/`supported_architectures`), and every custom row carries
  `custom`, `group`, `revision`, `arch`, `context_length`, `licence_name`, `licence_url`,
  `vram_estimated`, `vram_unknown` and `blocked_reason`.
- On startup every `*.part` under `TEXT_MODELS_DIR` is deleted (a worker killed mid-download used to leave
  one behind for ever), and the store is written to a temp file, fsynced and `os.replace`d; a corrupt
  `custom.json` is logged and read as "no custom models" (never a 500 on `/health`). An entry without a
  40-hex pinned revision, a safe relative `.gguf` file name, or a sha256 is ignored.

```bash
# worker tests (no GPU, no network): a throwaway container, never `docker compose up`
cd worker/cuda
docker build -f Dockerfile.api -t whisper-asr-api:local .
docker run --rm -v "$PWD:/work" -w /work --entrypoint /usr/src/.venv/bin/python3 \
  whisper-asr-api:local -m unittest discover -s tests -v
# (a machine without that image — the Mac — runs the same suite in the app image with a stub `faster_whisper`
#  module on PYTHONPATH; the 2 dashboard-shell tests and 1 Parakeet `av` test need the real image)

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
- `Dockerfile.api` — derived image: base `whisper-asr:cuda` + fastapi/uvicorn + the `llama-server` binary (TTS and the built-in text model, L13)
- `server.py` — the API (bind-mounted read-only into the container)
- `idletimers.py` — idle unload per kind (MI): value validation, defaults (saved → env → code), `idle.json`, the `/health` rows
- `models.py`, `modelcache.py`, `downloader.py` — the model registry (engine, languages, licence, file sets),
  the LRU cache + VRAM pre-flight (and the CPU-only slot for Parakeet), and downloads
- `parakeet.py` — the Parakeet engine (onnx-asr): load/unload, VAD + segments, the empty-decode retry (P11)
- `textmodels.py`, `textruntime.py`, `textdownloader.py` — text-model registry, VRAM policy, llama.cpp
  runtime (load/generate/unload/idle) and the sha256-verified downloader (#44; `registry=` also serves TTS)
- `ttsmodels.py`, `ttsruntime.py`, `llamaserver.py` — the pinned TTS registry, the TTS runtime (VRAM, speech,
  WAV parsing, idle unload) and the generic `llama-server` child supervisor (stage MT)
- `tests/fake_llama_server.py` — a stdlib stand-in for `llama-server` (`/health`, `/tts`) used by the TTS tests
- `static/` — this worker's own dashboard at `/` (plain HTML/CSS/JS, no build step): live statistics only —
  KPIs, the live/finished speed chart, GPU/model facts, the token gate. No upload, no record, no request log
- `transcribe.py` — manual CLI fallback for long or one-off recordings
