# Whisper ASR console

Local transcription app: a Docker app (FastAPI + React) plus a native MLX worker using the LM Studio model on the Mac GPU.

**Start every session by reading `docs/HANDOFF.md`** (current state, next steps), then `design/whisper-ui/decisions.md`. If the task involves the worker, the GPU box, ports or the dashboard, read `docs/CONSOLIDATION.md` first: the Linux CUDA worker is vendored at `worker/cuda/` and its dashboard design at `design/dashboard/`. Owner decisions are final and override the spec and mockups.

- **P7 / merging the homelab worker:** read `docs/HANDOFF.md` → "P7 merge audit" before touching anything. The files are already merged and verified; the remaining work is code (C1–C10) plus owner decisions 1–8. The `homelab/docker/whisper-asr-api` copy is **frozen and unsanitised** — never edit, "sync" from, or copy it back into this repo. Do **not** run `docker compose up` in `worker/cuda/` until its compose is parameterised (fixed `container_name` + port 9000 collide with the live worker and take Hermes STT down); build only.

- Host stays clean: build, dev and test only in Docker. Only `worker/worker.py` runs natively, with the existing `~/whisper-env`. Never install on the host.
- UI changes: follow the `design-review` skill (mockup → CURRENT vs NEW at 2560×1440 and 390×844, 2× HD, one change at a time, `open` the images) before building.
- QA with the real recordings in `~/Downloads` before asking the owner to test. No paid LLM calls without approval.
- Run: `make up` · `make test` · `make status`. App on http://localhost:9000, worker on 127.0.0.1:9001, UI preview with sample data on http://localhost:5174.
- Keep `docs/HANDOFF.md` updated when state changes.
- Progress checklist (`progress-checklist` skill): source `docs/whisper-asr-checklist.md`. Build with `python3 -I scripts/docs/build_checklist.py --md docs/whisper-asr-checklist.md --html docs/whisper-asr-checklist.html --artifact <scratchpad>/whisper-asr-checklist.html`, then republish to the **same** artifact (private progress page) (pass it as `url`). Update it after every phase or feature lands, and after the owner tests.
- No paid LLM calls without approval; never use the owner's provider keys (e.g. OpenCode Go) in tests — use fake providers/mocks.
- Review/screenshot scripts run in Docker, never on host Node: `docker build -t whisper-asr-tools design/whisper-ui/tools` once, then `design/whisper-ui/tools/run.sh <script.cjs> …` (patched node:22.23.4 + Playwright). All scripts stub `/api/providers/*/models` and `/test` so the owner's keys are never used.
- Node images are pinned to `22.23.4` (security release 2026-10-21). Don't use `node:22-slim` or the official Playwright image (its Node is unpatched as of 2026-10-22 — v1.64.1 ships Node 24.21.0; fix is 24.22.1).
- Keep `README.md` current: update it whenever a phase changes features, requirements or setup.

## Working from another machine (e.g. the owner's home laptop)
- This repo is a **sanitized copy**: the laptop address shows as `192.168.1.50` / `gpu-laptop`, paths as `/Users/you`. Enter real values in the app on that machine (Workers, provider keys); **never commit real IPs, host names, keys, tokens or meeting content.**
- Read `docs/HANDOFF.md` ("Who works on what") before starting, so two Claude sessions don't change the same area at once. Pull before you start, and push small commits.
- Same rules as here: Docker only (plus the native worker where a GPU needs it), design-review before UI changes, QA before asking the owner to test, no paid LLM calls without approval, and never use the owner's provider keys in tests.
