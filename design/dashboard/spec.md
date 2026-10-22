# whisper-asr dashboard — spec (implemented)

Status: direction **D4 Console + Operations** approved and **built**; the shipped UI lives at
`worker/cuda/static/`. Design record only — do not treat this as the source of truth.
Questions 2 and 3 below are answered by the build (history persists in `data/jobs.jsonl`; mic capture
exists via `MediaRecorder`). Questions 4 (default theme) and 5 (exposure) remain open.
Date: 2026-10-20 (built 2026-10-20; record updated 2026-10-22)

## 1. Why

`whisper-asr-api` (gpu-laptop, 192.168.1.50:9000) is currently only reachable by
curl/Hermes. The only UI that exists is FastAPI's auto-generated `/docs`. Checking health
means a terminal; transcribing a file means a curl one-liner; nothing records what was
transcribed or how fast it ran.

Goal: one page that (a) accepts a dropped file or a mic recording and returns text with
copy/download, and (b) answers "is the box healthy and how fast is it" without a shell.

## 2. Who and where

- One user (Mohamed), on the LAN, from laptop and phone.
- Served by the existing container. New route `GET /` returns the dashboard, so no new
  service, no new port, no extra container to monitor.
- No auth in v1 (LAN only, same trust level as Arcane :3552). Revisit if it is ever
  exposed through Caddy.

## 3. Screens

Approved shape (D4): one page, not tabs. Rail, KPI strip, upload card, transcript panel and
a right column holding the speed chart and request log. History and System are rail routes
that reuse the same shell.

1. Upload / transcribe — drop target, file picker, optional mic record (MediaRecorder),
   progress state while the GPU is busy.
2. Result — transcript in the detected script (RTL aware), stats (audio length,
   processing time, × realtime, language, segment count), exports: copy, .txt, .srt, .vtt.
3. History — last N jobs with the same columns, click to reopen a transcript.
4. System — health, model, device/compute, VRAM used, utilisation, temperature, uptime,
   queue depth.

States that must exist: empty, dragging, uploading, queued, transcribing (elapsed timer),
done, failed (with the API's error text), offline (container unreachable).

## 4. What the API must grow

Today: `/health`, `/v1/models`, `/v1/audio/transcriptions`, `/v1/audio/translations`.
Nothing records a job, so a history table or a speed chart is impossible without new
server-side state. Minimum additions:

| Endpoint | Returns |
|---|---|
| `GET /api/jobs?limit=50` | id, filename, bytes, duration_s, language, processing_s, speed, segments, status, error, created_at |
| `GET /api/stats` | jobs today, audio seconds today, median × realtime, failures, plus `series` (timestamp, speed, audio_s per job) that the speed chart plots |
| `GET /api/system` | health, model, device, compute, vram used/total, util %, temp, uptime, queue depth |
| `GET /api/jobs/{id}` | full transcript + segments |
| `DELETE /api/jobs/{id}` | remove a record (not the audio) |

- Persistence: append to `jobs.jsonl` in a mounted volume, capped (default 500 rows), so
  history survives container restarts. Audio itself is not retained — only the transcript.
- `/v1/audio/transcriptions` writes one record per request, including failures.
- Queue depth is real: one GPU, requests serialise behind a lock. The dashboard shows
  "queued" rather than pretending concurrency.
- `/api/system` reads VRAM/temp via `nvidia-smi --query-gpu` (already in the image) or
  pynvml; no new dependency needed if nvidia-smi is used.
- Live updates: poll `/api/system` every 5 s. SSE only if polling proves janky.

Nothing in this list changes the OpenAI-compatible contract — Hermes STT keeps working.

## 5. Data honesty

The mockups use real values captured from the running service: model `large-v3-turbo`,
cuda/float16, VRAM 2.2/8.0 GB, 37 °C, and two real runs — `clip20.ogg` 20.0 s → 1.38 s
(14.5×, ar) and `conversation.m4a` 26:14.7 → 66.81 s (23.6×, ar, 485 segments).
Rows marked SAMPLE and the speed chart are invented filler, labelled as such in the
review sheets. The approved direction (D4) therefore needs a metrics history before the
chart can be anything but sample data — see the `series` field on `GET /api/stats`.

## 6. Out of scope for v1

Diarization (not available in faster-whisper), multi-user accounts, editing transcripts in
place, retaining audio files, retry-from-history, batch folder ingestion.

## 7. Build shape once approved

- `server.py` grows the `/api/*` routes plus a job store module; `static/index.html` is
  served at `/`.
- Same image, same container name, same port. Compose gains one volume for `jobs.jsonl`.
- Build and dev happen only on gpu-laptop, inside Docker: a builder stage compiles the
  frontend (`node:20-alpine`, deps discarded with the layer) and the final stage copies the
  static files into the existing runtime image. Nothing is installed on the host — no npm,
  no bundler, no browser. Mockups are re-rendered with `node capture-ac.js` inside an
  ephemeral Playwright container (`mcr.microsoft.com/playwright`), audit with
  `capture-ac.js` + `probe-ac.js`; review sheets land in `review/`.
