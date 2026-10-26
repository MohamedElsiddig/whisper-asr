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

## Working style (owner, 2026-10-22)
- **Always use the installed agents — this is a standing rule, not a suggestion.** Default to delegating: `architect` before non-trivial work, `backend-dev` / `frontend-dev` for implementation, `qa-engineer` for tests and verification, `code-reviewer` before every commit, `ui-ux-designer` before UI work, `tech-lead` for multi-role tasks. The primary agent coordinates and only makes trivial edits itself; it must name which agent is doing what. All run `opencode-go/deepseek-v4.1-flash`; `architect`, `code-reviewer` and `tech-lead` are read-only (edit denied) — do not ask them to write code.
- **Design work**: every mockup follows the `design-review` skill **and** the existing `design/` pattern — `design/whisper-ui/` for the console, `design/dashboard/` for the worker. That means: a short spec, `decisions.md` entries, self-contained HTML mockups, CURRENT vs NEW captures at 2560×1440 and 390×844 (2×, light and dark), one change at a time, owner yes/no recorded before building. No mockup is "done" until it has been reviewed that way.
- **Status cadence**: after every work batch (and whenever the owner asks), post a *short* update in exactly three parts — **Running** (what is executing now), **Pending** (next up + blockers), **Needs you** (decisions, approvals or actions only the owner can take). No long reports unless asked.
- **Commit after every verified stage** (owner, 23 Oct): once QA passes and the app is rebuilt/deployed, `code-reviewer` inspects the diff and the work is committed immediately, one commit per stage, docs/checklist included. Never push or publish without approval.
- **Redeploy after every stage and commit** (owner, 26 Oct): committed work must be live, not only in git. After each stage + commit, rebuild/recreate the app (`docker compose up -d --build app`), recreate the CUDA worker when its code changed (`--force-recreate`, bind mounts are only re-read by a new process), reinstall/restart the dictation app when `dictate/linux` changed, then verify the live version (container creation time vs commit time), health and one smoke test, and report container IDs/times plus what is live.
- **Mandatory pipeline per feature:** architect (plan) → ui-ux-designer (mockup + approval) → backend-dev/frontend-dev (implement) → **qa-engineer** (independent verification) → **code-reviewer** (diff) → fixes → rebuild/owner test → commit/push. Use **tech-lead** for multi-stage phases. Name the agents in updates; never let the implementer be the only verifier.

## Working from another machine (e.g. the owner's home laptop)
- This repo is a **sanitized copy**: the laptop address shows as `192.168.1.50` / `gpu-laptop`, paths as `/Users/you`. Enter real values in the app on that machine (Workers, provider keys); **never commit real IPs, host names, keys, tokens or meeting content.**
- Read `docs/HANDOFF.md` ("Who works on what") before starting, so two Claude sessions don't change the same area at once. Pull before you start, and push small commits.
- Same rules as here: Docker only (plus the native worker where a GPU needs it), design-review before UI changes, QA before asking the owner to test, no paid LLM calls without approval, and never use the owner's provider keys in tests.
