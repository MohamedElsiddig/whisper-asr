# Handoff: Whisper ASR console

> **Purpose:** Working state for whoever picks up the project next: what is live, how to deploy, and the dated work log. · **Audience:** developers, agents · **Status:** current (log below is historical)

Read "Current state" first; everything after it is the dated log, newest first.

## Current state (28 Dec)

**Active machine:** the Linux CUDA host (`gpu-laptop`). Mac work is paused since 11 Dec; a Mac that resumes must follow "Resuming on a Mac" in the 11 Dec block below.

**Retired 28 Dec (owner):** Whisper Large-v3 and Parakeet, everywhere. The Mac runs Turbo only; Cohere Transcribe 2 is the CUDA host's second model. Old names still work as aliases ([docs/API-CONTRACT.md](API-CONTRACT.md#retired-model-names)). The Parakeet files were removed from the live worker on 28 Dec by the worker's own remover (3,027 MB freed, plus the 6.3 MB VAD).

**Live on the Linux host**

- App `whisper-asr-app-1` on `:8010 → 9000`, deployed from `main` (latest: Large-v3 and Parakeet retired, 64c3b79).
- CUDA worker `whisper-asr-api` on `:9000`, bind-mounted from `worker/cuda/`. Models are managed in System → Models; translation always uses the text model.
- Text-to-speech companion `tts-paradee`; Wyoming listeners for Home Assistant; LM Studio proxy on `10320`.
- Linux dictation app installed with the host helper as a systemd user service.

**Deploy and verify**

| Step | Command |
|---|---|
| App | `make redeploy-app` (clean worktree of HEAD), then `make verify-live` |
| CUDA worker | `sh worker/setup.sh gpu-restart` (never plain `docker compose` inside `worker/cuda`) |
| Text-to-speech companion | `make tts-up` when `tts/paradee/` changed |
| Docker Hub | push `mohamedelsiddig/whisper-asr-cuda-worker:latest` only, after a sanitised build; record the digest here |
| Tests | `make test-all`; `make ha-test` after any Wyoming, listener, worker or proxy change |

**Where things are**

- Progress: the tracker `docs/whisper-asr-before-after.md` (and its published page). The old checklist is an archive.
- Endpoints: `docs/API-CONTRACT.md`. Operations: `docs/OPERATIONS.md`. Design decisions: `design/whisper-ui/decisions.md`.
- Plans and design history: `docs/plans/`. CUDA worker provenance: `docs/CONSOLIDATION.md`.

**Open items**

- Arabic documents/summary PDF: built 27 Dec, owner test owed (only fake-provider tests so far). Pre-existing app test failures: test_notes (3), test_qa_bug8_proxy (4), test_mcp (1), test_p5_calendars now_margin (time-dependent).
- LM Studio's idle-TTL eviction is not seen by the proxy's warm tracking (a retry covers it).
- iPhone share: `IPHONE_SHORTCUT_URL` is still a placeholder until the owner sends the shortcut's iCloud link.
- P12 desktop app on hold since 8 Dec (native plan next stage N4; Tauri questions unanswered).
- Mac-only: #92 connectors owner test; Microsoft/Google sign-in needs the Entra/Google setup (`docs/plans/P5-OWNER-SETUP.md`).

---

> **Live state — read off the containers, the API and the install on 2026-10-30 at ~20:20 +04.**
> **App** `whisper-asr-app-1` = **`38704ce6aa17`**, created **2026-10-30 21:04:00 +04**, healthy,
> `0.0.0.0:8010 → 9000`, image `whisper-asr-app:latest`, `restart: unless-stopped`. It carries the whole GPU
> pipeline: **DR-3 + BUG-7** (speech/proxy handover, `may_unload: ["*"]`), the **fresh-VRAM reads**, the
> worker's truthful TTS child, the **BUG-8 release grace** (a chat model is kept for 5 s after an answer, so Home
> Assistant's follow-up call never meets a dying instance) and the **Arabic TTS handover** (a spoken reply frees the
> chat model, and the worker drops Whisper for the LFM3 child). Owner tested the loop at 21:10: *"so far its working"*.
> **CUDA worker** `whisper-asr-api` = **`68a26efe2f0a`**, created **2026-10-30 19:01:54 +04**, healthy on `:9000`
> (image `7c17f7d28f7e`, 7.25 GB, **published 30 Oct** as `mohamedelsiddig/whisper-asr-cuda-worker:2026-10-30`,
> manifest digest `sha256:869e4205efda…`, 3,857 MB compressed; **`:latest` is still the 6.12 GB `:2026-10-28-slim`
> build** — moving it is the owner's call),
> bind-mounted from `worker/cuda/` (a restart picks up worker code). `/health` now carries **`vram_sampled_at`** and
> accepts **`?fresh=1`**; `tts` carries **`pid`/`orphans`**.
> **Text model:** LM Studio `lfm3-1.7b`, `unload_whisper: true`; the LM Studio box is left unloaded after every run.
> **GPU sharing:** `policy: always`, `may_unload: ["*"]`; proxy `handover: true`; LM Studio box empty and the card
> at ~250 MiB when idle.
> **Wyoming/HA:** four listeners on **10200 (Speak EN) / 10201 (Speak AR) / 10300 (Assist EN) / 10302 (Assist AR)**,
> published `0.0.0.0`, allowlists = the owner's two machines only. **The owner added all four as services in Home
> Assistant** (30 Oct, Wyoming Protocol → `Assist EN`, `Assist AR`, `Speak EN (Paradee)`, `Speak AR (LFM3)`), and both
> TTS listeners have answered real HA requests (`Speak EN`: 421 chars → 44.7 s of audio; `Speak AR`: Arabic, 1.92 s).
> **Dictation:** installed and running; `shortcut_mode: hold`, **Right Ctrl** (single key, owner-verified);
> chords `Meta+Ctrl+D` / `Meta+Alt+T` still stored for Press mode.


> **GitHub sync (Mac):** GitHub holds a sanitized copy with its own history, so it is never pushed from this repo (no `origin` here). Sync = diff this repo from the last synced commit, replace claude.ai links with "(private test page)", apply in the publish clone, scan, commit "Sync from the Mac: …", push. **Last synced: Mac cd42332 → GitHub 0fba9e7 (18 Nov).** (The scratchpad clone can lose files to the macOS /tmp cleaner; re-clone `git@github.com:MohamedElsiddig/whisper-asr.git` if it breaks.)


## 28 Dec — Large-v3 and Parakeet retired (app, web, CUDA worker, Mac worker, dictation)
- Behaviour: retired names run Cohere (Turbo where it can't serve, with a note); translation is always transcription + text model; dictation Re-transcribe defaults to Cohere (installed and take ≥ 4 s), else Turbo; Groq's cloud `whisper-large-v3` is kept. Plan: `docs/plans/RETIRE-LARGE-V3-PLAN.md`.
- Commits: CUDA worker 002468a, app 0da954c, web 64c3b79, Mac worker and dictation 14ba25b (all live).
- Live: app redeployed at 64c3b79 (`make verify-live` PASS); `make ha-test` 41/42, the one failure is the known Cohere EN warm p50 0.77 s > 0.5 s (pre-existing, ~755 ms noted before); Linux dictation app reinstalled, host helper restarted.
- Tracker rebuilt (28 Dec row + retired rows moved to Dropped); republish to the fixed link still owed.
- Docker Hub: CUDA worker image rebuilt, 5.79 GB → 4.9 GB (2,485 MB compressed), pushed as `mohamedelsiddig/whisper-asr-cuda-worker:latest`, digest `sha256:32ffafd90e8824e26929ebc978b20c2dbea602cb68caae0a4dee9c9e7fb5a10f`.
- On `gpu-restart` the worker's compose resolves to the `:latest` tag, not `.env`'s `WORKER_IMAGE`.
- The Swift (Mac dictation) edits are unverified until a Mac resumes (see "Resuming on a Mac").
- The GTK 4 test image (`dictate/linux/gtk4/Dockerfile.test`) got a dbus pin bump.

## 16 Dec — LM proxy: base64 embeddings + unload on switch (350f3cd, live)

- /v1/embeddings honours `encoding_format:"base64"` (LM Studio ignores it; OpenAI Node SDK clients got 192-dim zero vectors → search app found no sources).
- A model switch unloads the previous model first (GPU handover on only; protected list kept); an "unable to allocate"/"error loading model" answer unloads other models and retries once.
- Verified: 391 lm_proxy tests; reviewer pass 4 W1–W3 fixed (no 5th pass); real LM Studio: base64 == float (768 dims), lfm↔qwen↔nomic 10/10, overlap no regressions. Not reproduced: the CUDA allocate failure. Owner's agent tests inside the search app.

## 16 Dec — LM proxy: model-switch gate (5e13c29, live)

- Why: a local search agent mixes chat + /v1/embeddings (other model) through the proxy; overlapping them made LM Studio evict the running model and fail both (400 Operation canceled / Model is unloaded / server is shutting down, 500 HTML). Same with no proxy.
- Fix (lm_proxy.py): a request for a different model waits (FIFO, queue_sec) until the running model's requests finish; unnamed requests use their own gate key; a cold model takes one request until it answers 2xx (`_warm`), then up to the cap; one retry on load-race 400 / bare HTML 500 when nothing was sent and the request has no tools/integrations.
- Verified: 383 lm_proxy tests; reviewer 3 passes clean; real LM Studio on a throwaway: 62 mixed requests (cold/warm, streaming, disconnect while queued) all 200, busy 0.
- Open: lfm3-1.7b failed to load in LM Studio even directly during the test (owner to check); LM Studio idle-TTL eviction isn't seen by `_warm` (retry covers it).

## 16 Dec — LM proxy queues instead of instant "busy" (91f27ba, live)
- Owner: the laptop proxy answered "busy" while LM Studio reloaded. Cause: 4 in-flight turns held every slot (max_concurrent) and the 5th got 429 at once. Now FIFO wait up to `LM_PROXY_QUEUE_SEC` (120 s, max 16 waiting), releases stay owed while a turn is queued (no unload/reload between back-to-back calls), shutdown fails waiters with 429. 365 proxy tests; code-reviewer: no Critical, W1–W3 fixed. Not run against a real LM Studio reload.

## 15 Dec — Send from iPhone (#95) + Live English subtitles (#96) + smoother Live overlaps (05c0989, live)
- #95 (owner picks 1B plain http, 2A, 3A): `upload` key scope opens only POST /api/jobs (file/language/task); "iPhone share" panel on API keys; owner builds the Shortcut from docs/IPHONE-SHARE.md and sends the iCloud link for `IPHONE_SHORTCUT_URL` (button disabled until then). With no LAN password, a revoked `wak_` key on POST /api/jobs is now 401. History 390 px row overlap fixed.
- #96 (tech-lead defaults, owner approved 15 Dec): Live "English subtitles" via POST /api/live/sessions/{id}/translate with the Translate-with text model; preview only; unloaded at Stop; on 507 the text model is dropped. Paused strip shows the raw LM Studio error (not the friendly copy) — open. Not run with real LM Studio on the 8 GB card yet.
- Live dedupe: normalised + near-spelling overlap match (first 12 words, digits exact); synthetic replay 6→0 duplicated words; no real-worker measurement (worker key read blocked).
- Tests: app 6070 passed (known fails + a load-flaky test_queue that passes alone), web 2653/2654 (note-summary flake), tsc clean; code-reviewer clean on both.

## 14 Dec — /v1: worker 4xx comes back as that 4xx (1877f15, live)
- A worker 400/413/422 with a JSON message → same status, OpenAI error `worker_rejected` (was 500). Full suite 6055 passed / 7 known fails; code-reviewer clean on pass 2. "Health summary lists Cohere": no summary lists any model but Turbo/Large-v3 (`MODELS`); owner asked which screen he meant.

## 13 Dec — Translate with: Text model or Large-v3 (04d7fcb, live)
- Owner deleted Large-v3 from the laptop and asked for a configurable translate. New settings in System → Wording → Text model card: `translate_engine` text|whisper (default text), `translate_source` same|lmstudio|ollama|cloud, `translate_model`. Text engine: transcribe (console: Final model, Cohere) then the text model translates; Whisper engine: Large-v3, 409 `model_not_installed` when missing; no silent fallback. Dictation apps follow it unchanged. Laptop live: text / same (LM Studio qwen3.8-4b). Design review waived by owner (#94). Parakeet fallback setting changed to Turbo on the live DB (Large-v3 gone).
- Tests: app 6037 passed (known fails only), web 2640, dictation suites green; code-reviewer final: no Critical/Warning. Not checked: real LM Studio run (it was not running at deploy), browser look, Mac app.
- Behaviour change: an install with no text model now gets 409 `no_text_model` on translate instead of a Large-v3 answer.

## 13 Dec — HA: new English listeners start on Cohere (8a6e507, live)
- Owner: "cohere in homeassistant is superior make it the default for english". `assist_en` preset → `cohere` (Large-v3 when the default worker lacks Cohere: `_cohere_possible`); a blank English listener in the form starts on Cohere when the default worker lists it. Existing listeners untouched (owner's Assist EN was already on Cohere). Tests: HA backend 302 passed; web 2632/2633 (note-summary timing flake, passes alone), tsc clean; code-reviewer: no Critical/Warning.
## ▶ LAPTOP: next (Mac, 17 Nov) — READ THIS FIRST; replaces the 16 Nov lists below (they are not done yet and are folded in here)
GitHub has everything up to ec3c630 (P4 split + word times, #84 auto-drafted notes, P9 Notes, P5 Integrations). The Mac moved to Kiri; that changes nothing on the laptop. **No DB backup on the laptop**; delete any `/data/app.db.bak-*` after the update. Report each item under "## Laptop results", then push.
1. **Update the app:** `git pull` → `make redeploy-app` → `make verify-live`. Smoke: `/api/health` shows `features.notes: true`; Home Assistant Assist EN/AR still transcribe; a meeting import / Calendars card loads (P5 adds tables on first start).
2. **CUDA worker, word times (P4 overlap split):** build (`Dockerfile.base` → `whisper-asr:cuda` if missing, then `Dockerfile.api`), run the full `worker/cuda/tests` in the image (the Mac had 5 env-related failures with faster_whisper stubbed; confirm they pass on real CUDA), recreate with `--force-recreate`. Check: `verbose_json` + `timestamp_granularities[]=word` returns `words`; a plain `json` request decodes as before; Hermes + HA still transcribe.
3. **Turbo-AR (#68):** check word times on one Arabic file. If unusable, report it: the app must then not request words for `turbo-ar`.
4. **Docker Hub:** push `mohamedelsiddig/whisper-asr-cuda-worker:latest` only (sanitised: no .env, tokens, IPs); record digest + size here.
5. **Echo tuning (P4 follow-up, A59):** one real call without headphones on the laptop; report how much of the other side leaks into "You" (no tuning on the Mac until this lands).
6. **Arabic dialect model + fixed language per listener:** send the plan's questions for the owner (owed by LAPTOP-B).
7. **P5 S10 — Linux meeting detection + call recording** (`docs/plans/P5-MEETINGS-PLAN.md` §7.9, contract `docs/API-CONTRACT.md`): **BUILT 8 Dec by LAPTOP-B (see Laptop results); owner real-call test owed.** The server side (meetings, calendars, `file_others` upload) is already live.
Not for the laptop: P9.2 connectors (#92, Mac, in QA), Microsoft/Google calendar sign-in (owner setup first), P12 desktop app (parked).

## 18 Nov — P12 S3 + S4 live (120cf38)
- tech-lead: S3 server (backend-dev → qa-engineer → code-reviewer ×2): device-held calendars (`held`, `device`, `scopes`; `waiting` after 45 min), `oauth/config|start|finish`, `PUT /api/calendars/{id}/events`, 409 `held_on_device`, server sync for Graph + Google with `reauth` and 15→30→60 back-off; `/api/health` `app.api = 1` (G1: bump only when an /api change breaks the native apps). Full suite 5936 pass / 2 known flakes (before review fixes; targeted 199 pass after). S4 Mac (`DictateConsole`): Open Console… window, connecting states, native History; dictate tests core 506 · devices 213 · console 22 · UI 360 · self-test 147/0.
- Merged 120cf38; DB backup `/data/app.db.bak-pre-p12` (ok, 132 jobs); `make redeploy-app` + `make verify-live` PASS (container db91c1769a46); `oauth/config` 200 (both null until ids are in `.env`). Whisper Dictate 0.2.0 (202611181023) reinstalled (same certificate) and restarted: all permissions granted.
- Not yet checked: a real GUI run of the console window (owner first look). Deviations: search field at the toolbar's far right (macOS), striped empty rows, double-click opens the job in the web console until S5.
- **Retention note:** `transcript_retention_days = 7` is set (in every backup since the 17 Nov snapshot), so whole recordings older than 7 days are deleted (28 today: 160 → 132). Owner (18 Nov): intended — keep transcripts at 7 days, no restore (16 more went at 14:21; 116 jobs left: 111 dictation, 5 upload).
- Owner is weighing the P12 direction (current native plan vs B: server packed in the app + D: offline cache vs C: no server; also an OpenWhispr-style single cross-platform app). S5+ waits for that answer.
- Clean-up: p12 / p12-spike worktrees + branches and `whisper-asr-app-p12:test` removed.

## 18 Nov — P12 S0–S2 done; S3+S4 building
- S0 contract + owner setup committed (716028c). S1 spikes all PASS (branch `p12-spike`, throwaway; window, SSE over pinned cert, loopback+PKCE vs fake provider, Keychain, build ~70 s). S2 MVP 1 designs: owner approved all 8 on the review board ((private progress page)), recorded + committed (1214c1a). Boards now have click-to-zoom (b0055ef).
- tech-lead now builds S3 (server sign-in + device-held calendars) and S4 (Mac window + connecting states + History) on branch `p12`; no merge/deploy until its report.

## 18 Nov — P12 owner answers (decision page (private progress page))
- Recorded in design/whisper-ui/decisions.md ("P12 desktop app — owner answers"). Changes vs the architect's recommendations: Q1 **full native rebuild**; Q2 **both, local first** (desktop keeps tokens + syncs; server option too); Q7 check how OpenWhispr stores secrets; Q9 personal Google accounts too; Q10 Mac **and** laptop. Plan revised (≈210 agent-days; Mac MVP 1 ≈ 49). Follow-ups Q11–Q15 ((private progress page)) all took the recommendation. tech-lead runs S0 → S1 → S2 (design gate).

## 18 Nov — clean-up done; P12 desktop app started (owner)
- Removed every agent/QA worktree (~1.1 GB) and all branches except `main` (all merged; the two QA-only branches' tests are already in main), the `whisper-asr-app-p92:test` image and the `ownertest_default` network. Only the live/kept images remain.
- Owner (18 Nov): start P12, the native desktop app, next; the Microsoft/Google meeting integration is tested from there. architect is planning it (`docs/plans/P12-DESKTOP-PLAN.md`).

## 18 Nov — owner decision: Microsoft/Google sign-in → desktop app (P12)
- Owner (18 Nov): Teams and Google Meet integration is better from the desktop app. P5 S8 (Microsoft 365 + Teams) and S9 (Google Calendar + Meet) move into P12; `docs/plans/P5-OWNER-SETUP.md` is kept for then. Fits OAuth too: a desktop app can use the providers' installed-app sign-in (loopback redirect), which a LAN web console can't. P5 now only lacks S10 Linux (laptop, after the owner's go). Already live and unchanged: ICS calendars, Apple Calendar, Teams/Meet transcript-file import with names, Mac call detection.

## 18 Nov — #92 Connectors + note templates live (6a8aa79)
- tech-lead ran it: backend-dev (Sent-log fields, GitHub label, review fixes; `slack_bot` dropped: webhooks only, egress limited to hooks.slack.com / api.linear.app / api.github.com), frontend-dev x2 (92-1 Connectors card, 92-2 Send dialog + Sent log, 92-3 template chips + Templates row), code-reviewer x2 (re-review: no Critical/Warning), qa-engineer x2 on 46787fb: pytest 5879 pass / 3 load flakes (pass alone), web 116/117 (known flaky note-summary, passes alone), tsc clean, offline browser QA 230/230 at 2560 + 390, light + dark.
- Merged to main 6a8aa79; DB backup `/data/app.db.bak-pre-p92` (integrity ok, 160 jobs); `make redeploy-app` + `make verify-live` PASS (container d99b2bc14f0c). Smoke: `/api/connectors` 200 `[]`, `note_templates` in settings.
- Deviations from the approved images (webhooks can't report a channel etc.): see the tech-lead report list — Slack target shows the label, Linear "Team set" until Test, "Creating N issues…", error text names the reason not the HTTP code, timeout says "it may have arrived".
- Known flaky (pre-existing, #84): `tests/test_notes_draft_past.py:247` asserts running right after a POST (timing race).
- Owner test page: (private progress page) (s1–s18; real Slack/GitHub sends with the owner's own secrets).
- 18 Nov ~10:12: the Kiri VM froze for ~6 min (Mac out of memory: ~170 MB free, 13 GB compressed); every container stalled, then recovered on its own. Not caused by the deploy.

## 20 Nov — P12 native MVP N0–N3 built on branch p12native (not merged, not deployed, not installed)

- N0 217b4b1 contract (G0/G1/G2a routes, saved copies note, desktop window retired); N1 24ec161 native History from 120cf38 on the connect gate + auto-start; N2 c1dc22f transcript page (p12d-04) + P12-G2 decided (a): audio fetched in 2 MB Range chunks over the pinned Basic session into a 0600 temp file `whisper-audio-<uuid>.<ext>`, AVPlayer plays it, deleted on close, stale ones swept when the window opens; N3 native saved copies (`DictateConsole/ConsoleCache.swift`) + cutover: native is the only window, WKWebView/ConsoleWeb/SavedModeTracker/bridge/hidden switch and the window-only web code deleted, no WebKit, Whisper Dictate 0.3.0.
- Saved copies: only after `unreachable` (never 401/pin/HTTP status); retention by the job's own date with the last known `transcript_retention_days` (kept in a `retention` file per origin folder), on read and write; other servers' folders dropped on a server change (AppDelegate settingsSaved) and on every healthy connect. No "Forget server" action exists in the Mac app, so that purge has nothing to hook into.
- Known limits: deleted-elsewhere jobs stay saved until opened (404), expired or evicted; whole audio downloads before play; no `#job` deep link from the menu-bar notification yet (still opens the web console); SSE ignores `allowPlainPassword` (a plain-http LAN server gets the list but no live updates).
- Next: coordinator merges, `make dictate-install`, owner test A′ (plan §9); then N4.

## ▶ 11 Dec — MAC WORK PAUSED (owner): work continues on the laptop. READ THIS on any Mac that resumes later

**Owner, 11 Dec:** "postpone mac for now and continue there on the laptop". The laptop session (LAPTOP-B) is the active machine. Nothing is waiting on a Mac.

**State the Mac left behind (11 Dec):**
- GitHub `main` has everything from both machines, up to the 11 Dec "Sync from the Mac" commit: the laptop's Cohere work (#93, 8–11 Dec) plus all Mac work from 18 Nov to 8 Dec.
  - Mac work in that range: #68 turbo-ar on Mac workers (MLX conversion in `worker/worker.py`), the call-recorder crash fix, P12 native console MVP N0–N3, docs.
  - Merge notes: `app/src/whisper_app/models.py` `supports()` and `services.py` turbo-ar/cohere checks were merged by hand. A Mac worker may now list `turbo-ar`; Cohere stays CUDA-only. README's Arabic dialects line says "CUDA or Mac worker".
- **What was live on the old Mac:** app dc532ae, Whisper Dictate 0.3.0 (native console). It was **not** redeployed with the merged laptop code. A resuming Mac must run `make redeploy-app` + `make verify-live` on current `main` first.
- **P12 desktop app: on hold since 8 Dec** (see the block below).
  - Native plan: `docs/plans/P12-DESKTOP-PLAN.md` (next stage N4).
  - Tauri plan: `docs/plans/TAURI-PLAN.md`; its questions page was never answered.
  - Test A′ for the native console was never run.
  - Native-console gaps: a notification opens the browser, not the window; audio downloads fully before it plays.
- **Mac-only open items:**
  - #92 connectors owner test.
  - The echo check (no-headphones call) now runs on the laptop.
  - Microsoft/Google sign-in needs the owner's Entra/Google setup (`docs/plans/P5-OWNER-SETUP.md`).

- **Old Mac uninstalled (owner, 11 Dec):** Whisper Dictate, the helper, the native worker, the app/TTS containers, images and data volume, settings, logs, Keychain items (server pin, "Whisper Dictate Local" signing identity) and the converted turbo-ar model were all removed. Only the code is kept. A resuming Mac starts from a clean install (steps below); its history starts empty.

**Resuming on a Mac (same or new):**
1. Clone `git@github.com:MohamedElsiddig/whisper-asr.git` and work in that clone directly.
   - The repo is the sanitized copy: real IPs, host names and keys are entered in the app or `.env` on that machine, never committed.
   - Push small commits like the laptop does; sanitize before every push (CLAUDE.md).
   - The old Mac's separate-copy publish routine (`.private/PUBLISH.md`, git-ignored) is not needed in a fresh clone.
2. Container runtime: the old Mac used **Kiri** (`export PATH=$HOME/.kiri/bin:$PATH`), not Docker Desktop. Any Docker-compatible runtime works. Then `cp .env.example .env`, fill it in, `make up`, `make verify-live`.
3. Native MLX worker (Apple GPU): `make setup-worker` (creates `.worker-env/`, or reuses `~/whisper-env`). Requirements are in README → Requirements (Python ≥ 3.10).
   - Models download from the System → Workers & models page.
   - Turbo · Arabic dialects is converted to MLX on that Mac by Download (no HF account).
4. Whisper Dictate (menu-bar app): `make dictate-install`.
   - It signs with a keychain identity named "Whisper Dictate Local" if one exists. A new Mac won't have it, so the build falls back to ad-hoc signing with a warning.
   - With ad-hoc signing, the Microphone and Accessibility grants must be given again after each reinstall. To avoid that, create a self-signed code-signing certificate with that name in Keychain Access first.
   - Grant Microphone, Accessibility and Input Monitoring when asked.
5. Since 28 Dec (Large-v3 and Parakeet retired; the Mac runs Turbo only):
   - The Mac dictation Swift edits have never been built: run `dictate/mac/test.sh` and `make dictate` first.
   - Optional clean-up on a Mac that still has them, **only after the owner says yes**: `~/.lmstudio/models/mlx-community/whisper-large-v3-mlx` (3.1 GB), the Parakeet weights and `.worker-env/parakeet`.
6. Read this file's newest blocks plus `design/whisper-ui/decisions.md`, then pick up from the tracker's "Now" list.

## 8 Dec — P12 desktop app POSTPONED (owner)

- On hold: native stages N4–N13 + L1 (docs/plans/P12-DESKTOP-PLAN.md) and the Tauri plan (docs/plans/TAURI-PLAN.md, questions (private progress page) unanswered). Live and kept: native console MVP (dc532ae, Whisper Dictate 0.3.0). Test A′ ((private progress page)) optional; open items when resumed: notification deep link opens the browser, audio downloads fully before play, two ui-ux choices (amber "Can't reach", search hidden offline).
- Next: Cohere Transcribe 2 trial (Arabic accuracy vs Large-v3 / turbo-ar on owner recordings; Docker CPU only).

## 20 Nov — P12 direction: full native Mac console (owner), then Tauri

- Owner overrode Q16 (2b): the console becomes fully native SwiftUI in Whisper Dictate; Tauri later. Plan rewritten by architect: docs/plans/P12-DESKTOP-PLAN.md (N0–N13 + L1, ≈127 agent-days ±30 %; MVP N0–N3 ≈17). Owner answers Q20–Q25 all recommended ((private progress page); decisions.md 20 Nov).
- Today's web view in the window stays the default until N3; native window behind a hidden defaults switch. At N3: native default, WKWebView + bridge + window-only web code (desktop.ts, offlineCache.ts, offline banner, call-audio note) deleted, Whisper Dictate 0.3.0.
- N1 restores the native History from 120cf38 (ConsoleSections/ConsoleRows/SSEStream/RenderP12d/history.json + merges) on top of today's connect gate + LocalServer auto-start.
- Owner test A retired (s9–s11 move to later tests; s2–s4 → test A′ after N3).

## 19 Nov — P12 S7 + S8 built on branch worktree-agent-a8815aeefe03ed884 (not merged, not deployed, not installed)

- Mac window = WKWebView on `<appURL>/#/` behind ConsoleModel's connect check (password sheet, Keychain, pin stop, can't reach, plain-http block kept). Challenges: pin per origin via `TrustStore.decide`, Basic once for the paired origin; downloads to ~/Downloads; other-site links to the browser; mic for the paired main frame; `whisper` bridge (signin/sync/import) stubbed `not_ready`; page flag `window.whisperDesktop` (docs/API-CONTRACT.md "The desktop window"). Show Saved Copies = `.returnCacheDataDontLoad`, offered only after one successful load.
- Retired: native History (ConsoleSections/ConsoleRows/SSEStream, jobs/retry/delete/export in ConsoleAPI, history.json, RenderP12d, their tests).
- S8: `DictateCore/LocalServer.swift`; loopback server down → `docker start whisper-asr-app-1` (`APP_CONTAINER` overrides, `~/.kiri/bin/docker` first), poll 2 s up to 120 s; endings not set up / Kiri not running / no answer. At launch (no window), Open Console…, Try Again. Tested with a fake runner only. Not yet exercised: the real window, a real `docker start` against Kiri, the p12w-5 look.

## 19 Nov — P12 S7+S8 (Mac window) and S9+S11 web live (0d0a963)

- Merged 2f80f88 (S7 web console in a WKWebView in Whisper Dictate, S8 auto-start of the local app container, native History retired; review fixes 1c5f1f4, 4f53e88) and 0d0a963 (S9 offline saved copies, S11 Calendars rows, p12w-4 call-audio note, p12w-2 From Teams/Meet row with disabled actions; review fixes 19c70eb). code-reviewer on both; no Critical. Tests: web 2635, Mac test.sh all green (self-test 147), test_build 31/31.
- Deploy: DB backup /data/app.db.bak-pre-p12s7 (ok, 117 jobs); make redeploy-app + verify-live PASS (container 3694e11ff565); Whisper Dictate 0.2.0 (202611191200) installed + restarted. Open Console… loads the console (app log shows /, assets, /api/jobs, /api/settings from the window).
- Owner test A (window, mic, calendars note, auto-start, offline): docs/plans/p12/p12-test-a-checklist.html.
- Requirement for S10/S11: clear WebKit data + saved copies on Forget server / sign-out. Bridge ops signin/sync/import still answer not_ready (S10, S12).

## 19 Nov — P12 re-plan (95f3693) + S5 spikes pass

- Plan: docs/plans/P12-DESKTOP-PLAN.md (web console in a WKWebView window in Whisper Dictate; auto-start the local app container; offline cache; Linux L1 sign-in only; ~49 agent-days). Owner 19 Nov: auto-start = app container only; cache = History + last 50 jobs (decisions.md).
- S5 spikes (branch worktree-agent-afa175f8fe1a510a3, e350b6b, spike only, not merged) — all PASS: the navigation delegate gets server-trust per connection and Basic once (answer `.forSession` → script/fetch/EventSource/audio Range/downloads all carry auth); cold offline boot from WebKit's HTTP cache with `.returnCacheDataDontLoad` works (no service worker needed); bridge must check `isMainFrame && securityOrigin == paired origin` (handler is registered in iframes too); mic via `requestMediaCapturePermissionFor` works (live console, isSecureContext true). Not tested: docker start against Kiri, IndexedDB persistence across relaunch.
- Next: S6 design gate (ui-ux-designer → owner review board).

## 19 Nov — #68 Arabic dialect Turbo on the Mac (3307b4e, live) + call-recorder crash fix

- **Owner (19 Nov):** the Mac worker offers Turbo · Arabic dialects too, option B: Download fetches the public checkpoint anonymously and converts it to MLX **inside worker/worker.py** (existing ~/whisper-env, nothing installed; paired Macs have no app container). Mac Arabic listeners switch automatically once downloaded; line timings stay estimated. The "Mac task (7 Nov)" section below is superseded.
- Branch p68mac merged: 8cf0673 worker+app, 7cf6940 review fixes (keep .src on retry/late cancel, per-run token, startup cleanup of .tmp, disk_full check), 5d3aac8 + 78e4496 + 09b0ecd web. QA (qa-engineer): real download+convert 51 s, convert child ~2.2 GB RSS, cancel/retry/startup cleanup pass, ~55× realtime vs Large-v3 ~16–21×; quality notes: English words come out in Arabic script, more "ال ال" filler runs. Suites: worker 41 OK, app 5959 passed + 1 known flake (test_p5_calendars::test_now_margin, passes alone on main and branch), web 2615.
- Deploy: DB backup /data/app.db.bak-pre-p68mac (ok, 106 jobs); make redeploy-app + verify-live PASS (container 1ebdd57912dc); native worker restarted, lists large-v3-turbo-ar present; smoke: 861 s Arabic file in 24 s.
- **Laptop:** nothing changes on the CUDA worker; the app keeps its old CUDA rule until the default worker is probed.
- **Whisper Dictate crash fix (4b4b622):** the call recorder (P5 S4) trapped on the first call-audio buffer (main-actor closure called on the Core Audio IO thread). Fixed, reinstalled 202611181300. **Owner tested 19 Nov: Slack calls record normally.**
- P12 direction decided (Q16–Q19, decisions.md): web console inside Whisper Dictate + GTK app now (2b), Tauri later; app auto-starts the local server; offline cache now; Linux sign-in only. Next: architect re-plan.

## 17 Nov midday — moved to Kiri (Docker Desktop removed); data recovered from the 12:31 snapshot
- The owner switched the Mac to **Kiri** (runkiri.com) and asked to remove Docker Desktop. Another session's migration loaded images into Kiri but Docker Desktop's data (incl. the `whisper-asr_whisper-data` volume) was gone before our volumes were moved.
- Recovered from `ownertest-base.db` (read-only snapshot of the live DB at ~12:31, made for the #84 test copy): 178 jobs, 3835 segments, 4 notes, 7 people + voiceprints, 173 dictations, integrity ok. Lost: all audio files (44 jobs marked audio unavailable), the cloud provider key and Wyoming/HA listener settings (removed in that snapshot), calendar accounts, anything 12:31→move. Safety copies: scratchpad `incident/`, and `/data/app.db.bak-restored-1231` in the new volume.
- Now on Kiri: app 72cf0e2 (container 086e6fa7ad50, verify-live PASS), tts-paradee healthy, helper re-registered with ~/.kiri/bin on PATH, Whisper Dictate unchanged. `docker` = ~/.kiri/bin/docker (context kiri); credsStore osxkeychain (helper copied to ~/.local/bin). Docker Desktop app + Library data + its ~/.docker parts deleted (owner OK); no privileged helpers existed.
- **Owner to redo:** cloud provider key — owner (17 Nov): will add it when needed, don't remind. The Home Assistant / Wyoming listeners (System → Home Assistant) if used; re-upload any recording whose audio is needed. The #84 test copy (port 9300) lived in Docker Desktop and must be re-seeded on Kiri.

## 17 Nov — #84 owner test passed
- Owner ran the #84 test page on the test copy: 13/13 pass, no notes. Tracker row → Done & tested.
- Test copy torn down: ownertest containers, volumes, `ownertest:test` image and the `record-transcript-ownertest` worktree removed. Live app untouched (healthy).

## 17 Nov — P5 Integrations + #84 old recordings live (c9f72fe)
- Live on the Mac: c9f72fe (container 2d78b3034554, verify-live PASS; full backend 5842 passed (2 load/timing flakes, both pass alone; one real fix: calendars no longer silence httpx app-wide), web 2586, Mac dictate-test OK). DB backups /data/app.db.bak-pre-p84-past, /data/app.db.bak-pre-p5. Whisper Dictate 0.2.0 (202611170659) reinstalled + restarted (same certificate).
- P5 built: S0/S2/S3 (meetings, attendees, action items, ICS calendars incl. home network), S5 web (Meeting box, Action items tab, History filter, Calendars card), S6 meeting-notes prompt (owner-approved), S7 transcript-file import + names, 80-16 A web recorder event link, S4 Mac call capture (process tap + aggregate device, consent, Apple Calendar, recovery). Not built: S8 Microsoft, S9 Google (owner setup + 4 questions in docs/plans/P5-OWNER-SETUP.md), S10 Linux (LAPTOP REQUIRED). New app deps: icalendar 7.3.0, recurring-ical-events 3.8.2.
- Owner test pages: P5 (private progress page) (13 steps; first real call = first real process-tap run — check the System Audio Recording prompt and that both meters move), #84 (private progress page) (s1–s13).
- #84 old recordings live: Add to notes drafts; Past recordings backfill (count = what a run queues; too-little excluded); "This is me" re-matches by stored centroids (recognise=1, never overrides manual/unlinked — unlink now writes match='manual'), auto-drafts ≤ 10.
- Parked on branches: `p92-be` + #92 mockups (P9.2 connectors; after P5 per owner order). Laptop: the 16 Nov night list below (pull → redeploy → CUDA worker words + Docker Hub) still applies, plus P5 (no CUDA change from P5).

## ▶ LAPTOP: next (Mac, 16 Nov night) — LAPTOP REQUIRED, after the next push: P4 split + word timestamps
Live on the Mac: fe03414 (app container ee06eaa5c369, verify-live PASS; full app suite 5594 passed; web 2544; Mac worker tests OK; Mac worker restarted). A line where the speaker changes is split; new recordings with speaker detection ask the worker for word times (not two-lane calls). Real check on the Mac: 9/10 cuts within one word (time-only cut was 6/10); ~+45% transcription time on those jobs. **CUDA worker changed** (`worker/cuda/server.py`: `timestamp_granularities[]=word` with `verbose_json` → `word_timestamps=True` + top-level `words`). No DB backup on the laptop.
1. `git pull` → `make redeploy-app` → `make verify-live`.
2. CUDA worker: build (`Dockerfile.base` → `whisper-asr:cuda` if missing, then `Dockerfile.api`), run the full `worker/cuda/tests` in the image (the Mac could only run them with faster_whisper stubbed: 5 env-related failures to confirm), recreate with `--force-recreate`; confirm a `verbose_json` + `timestamp_granularities[]=word` request returns `words` and a plain `json` request decodes as before; Hermes + HA Assist EN/AR still transcribe.
3. Turbo-AR (#68): check its word times are usable on one Arabic file; if not, the app must not request words for `turbo-ar` — report it.
4. Push `mohamedelsiddig/whisper-asr-cuda-worker:latest` (sanitised: no .env/tokens/IPs); record digest + size here. Delete any `/data/app.db.bak-*`. Report under "## Laptop results".
Known limit: on a single-channel recording with speaker detection, a hallucinated line stretched over silence can shrink below the 20 s long-span filler rule once its times snap to words (QA saw no case on real mono files).

## 16 Nov evening — #84 live (335d557), history restore, parallel branches
- **#84 auto-drafted My notes** + P9 polish merged to main and live (335d557, container c89c58b9c4ab, verify-live PASS; full app suite 5559 passed on the release branch; web 2543). Owner test page (private progress page) (10 steps). DB backup /data/app.db.bak-pre-p84.
- **Incident 16:33:** the owner pressed Clear history by mistake. Restored from /data/app.db.bak-pre-p9 (12:48: 134 jobs, 3551 segments); all audio marked unavailable (files were deleted); the cleared state kept as /data/app.db.after-clear (+ -wal/-shm). Lost: anything 12:48–16:33 (the P9 test recordings/notes). Same day a QA build retagged `whisper-asr-app:latest` → the live image was pruned; fixed by `make redeploy-app` from main. Rule: throwaway builds never use the live tag; redeploy only from a `main` checkout.
- **Branches waiting** (each built on p84-rc): `p4-words-fix` (P4 overlap split S1 + word timestamps S2; real listen check running — S1 alone scored 6/10, target 8/10; CUDA worker change → LAPTOP REQUIRED rebuild + Docker Hub push after merge), `p5-s2s3` (P5 S0/S2/S3 meetings + ICS calendars, QA + review x2), `p5-s5s7` and `p5-s4` (in progress), `p92-be` (P9.2 connectors backend; mockups in review-out/p92, parked until after P5 per owner order: follow-ups → P5 → P9.2). #83 rejected. "Recording deleted" wording kept. Speaker-model licence check done (THIRD_PARTY_MODELS.md).

## P9 Notes — live a62f073 (container 7a3d1919aeaa), owner-tested 16 Nov 13/13; not pushed
Everything in docs/plans/P9-BUILD-PLAN.md is merged and live (verify-live PASS); Whisper Dictate reinstalled (Add Last Dictation to Notes).
Owner test page (private progress page): 13/13 pass (notes, editor/versions, folders/pin/Trash, search,
AI summary + time links, ask a note / all notes, email draft, PDF export, Record more → part 2, remove a part, Mac Add to Notes, settings).
After the test: the English hint in an empty Arabic note sat on the right → fixed (a62f073, absolutely positioned, phone padding).
Local LM Studio run passed (nemotron-3.5-bolt-e4b); model quality caveats only (a common noun read as a name, "from 12 to 2" → "12:00").
**Next (owner, 16 Nov — "i want them all"):** auto-drafted My notes from the owner's own voice: a "Draft from what I said" button,
an automatic draft after each recording (local model), and the owner's to-dos as checkboxes. Plan: docs/plans/P9-AUTO-NOTES-PLAN.md (architect).
Out of P9: share links (dropped, export only), templates + connectors (P9.2). Open: "Recording deleted" wording after removing the
last part; #83. Push of P4 + P9 waits for the owner's OK.

## P4 Speakers — live e7a7d96, owner-tested 13 Nov 8/9; not pushed
**Live on the Mac:** commit e7a7d96, container aa335793c1bb, `make verify-live` PASS; Whisper Dictate reinstalled (#81 strings).
Merged since b715036: #81 option A (Cloud AI card/tile/group, Text model note, every hint "System → Text model / Cloud AI",
Mac/Linux pills; dab4de3 + follow-up) · "✓ Remembered" after Remember voice (98d19aa) · QA fixes (e7a7d96): enrol_block says why
(too little speech / "Find speakers again to remember" opens the Re-run popover / audio deleted), "✓ Remembered" clears after a
People change · THIRD_PARTY_MODELS.md in the app image (80a44d2) · A87 names (f8f26a5): a self-intro is credited a line or two off
only if first-person ("I'm / my name is / أنا / اسمي / معكم"), whole transcript in ≤6 windows, later windows only when a line looks
like an intro, a failing window keeps earlier finds. QA: app 5228 passed, web 2352; independent stack with Arabic + LUP-692 PASS.
Engine as before (sherpa-onnx 2.0.1, pyannote seg-3.0 + TitaNet-S, baked in ~96 MB, child process). DB backup on the Mac:
/data/app.db.bak-pre-p4-engine.
**Owner test 13 Nov** (test page (private progress page)): 8 pass — Speakers tab on the podcast (4 named),
Remember voice → ✓ Remembered, chat bubbles, People + Play, second recording split, rename, #81 wording, names from introductions.
**Fail, step 5** (new Arabic recording): 3 speakers found, but (a) lines with two people talking at once go to one speaker
(known limit; splitting a line not built); (b) saved voices didn't name people — one saved person scored 61%/60% vs the 65% bar, another 29%;
owner then saved his own voice (matches Speaker 3 at 82%). Owner is testing another new recording.
**Open:** #83 "Maybe <name>? 61%" suggestion band 50–65% (awaiting owner yes/no) · overlapping speech per line · real echo call ·
laptop CPU run · close-out. TitaNet-S licence check before ever publishing the APP image — first pass 13 Nov: TitaNet-S = NeMo licence (Apache-2.0) on NGC but the HF TitaNet card says CC-BY-4.0 (conflict; either allows redistribution with notice/attribution); sherpa-onnx export states no licence of its own; pyannote seg-3.0 = MIT (HF-gated). Still to read: the .nemo README, sherpa-onnx docs/LICENSE, NGC ToS. Ship a NOTICE file with the image.
**Order now:** P4 close-out → P9 (#79 + #82 approved, plan + all build questions answered) → P5 (docs/plans/P5-OWNER-SETUP.md, 4 open
questions for the owner). P6 is done and tested.

## ▶ LAPTOP: next (Mac, 16 Nov) — LAPTOP REQUIRED, P9 Notes pushed (GitHub c5dfa08)
The 13 Nov list is done (see "Laptop results"). P9 adds Notes to the app only: no CUDA worker change (no Docker Hub push), no
Linux dictation change (no reinstall). **No database backup on the laptop** (owner, 13 Nov).
1. `git pull` → `make redeploy-app` → `make verify-live` (P9 adds the notes tables on first start).
2. Smoke: `/api/health` shows `features.notes: true`; Home Assistant Assist EN/AR still transcribe (HA jobs never get a note).
3. Delete any `/data/app.db.bak-*` on the laptop. Report under "## Laptop results".

## P4 Speakers — first batch MERGED + LIVE on the Mac (12 Nov, 3a215a4), owner test next; not pushed
S0 spike done (docs/plans/P4-SPIKE-RESULTS.md; C1 sherpa-onnx, TitaNet-S recommended, ~17–19× realtime on the Mac CPU, long files in
≤30-min windows; owner review sheets in qa/spikes/speakers/out/sheets/ pending). S1 backend core (engine interface + fake, schema,
rename/merge/reassign, people/voiceprints with consent, secure_delete, retention skips pending steps, search `speaker` filter),
S3 web (78-1 C bubbles, Speakers tab, People page, History Who spoke, A87 chip, no-engine strip), S5 call echo (echo filter,
78-9 note only when echo found, 78-10 rows). Each: QA + code review + fixes; merges c5421ab, 664b2df, fixes bfc35fd, f7d70ee,
3a215a4. App 5196+ tests, web 2340. Live DB backed up before the upgrade: /data/app.db.bak-pre-p4 in the app volume.
No engine yet → "Speakers not looked for". Next: plug the chosen engine (after the owner's sheets), S4 fingerprints, S4b names
from introductions (text model), close-out; LAPTOP: CPU speed run of the engine, real call without headphones for echo tuning.
Known: jobs marked skipped/no_engine are not re-run automatically once an engine ships (manual Find speakers works).

## ▶ LAPTOP-B: installer review (Mac code-reviewer on 6070461, 11 Nov — committable, three small fixes for you)
**Item 6, the rest: owner PASS (11 Nov, "done testing its working")**, against the laptop at a04f1df+ (with b367fe5: any dash in the code, 401 key_revoked on an open server). Pair, revoke → refused, Unpair → "Already removed", pair again → Unpair. Not tested: `ROTATE_KEY=1 make tls` (certificate change).

**ALL THREE FIXED (LAPTOP-B, 11 Nov):** systemd-run args built with `set --` (one word per `-E`, tested with `LANG="a b*"`); the GTK 4 package is built in `gtk4.new` and swapped in only when complete (an empty package is refused and the live copy survives); `step_autostart` removes the old `whisper-dictate-gtk4.desktop`. dictate-install 413/413, helper-test green, laptop reinstalled (installed/running/autostart, shortcuts bound). The stale-socket suggestion is not done.
1. `worker/dictate-install.sh` ~2080-2090: `$_env` for `systemd-run -E` is expanded unquoted — a PATH/HOME with a space or a
   glob character splits the command. Build args with `set -- "$@" -E "$_v=$_val"` (POSIX) or skip such values.
2. ~1667: `rm -rf "$SHARE/gtk4"` runs before the copy, and a failed `find`/`cd` leaves no package. Install into
   `$SHARE/gtk4.new` then `mv` over, or bail out on an empty file list.
3. The earlier GTK 4 Settings wrote `~/.config/autostart/whisper-dictate-gtk4.desktop` (Exec = the old launcher) — remove it
   on enable and uninstall, or the owner's laptop may start a broken/second instance at sign-in.
Suggestions: confirm the app unlinks a stale command socket after a KILL; XAUTHORITY/XDG_DATA_DIRS normally come from the
user manager. No Mac-side change needed.

## ▶ LAPTOP-B: next (Mac, 11 Nov evening) — read this first; older LAPTOP-B sections below are history
**Already done (don't redo):** LM proxy 403 fix, `make tls FORCE=1`, item 6 pairing Mac → laptop (owner PASS), laptop
Stop/Restart (PASS), `make ha-test` 42/42, both P8.2 spikes (layer-shell pill PASS, GlobalShortcuts portal PASS).
1. `git pull` → `make redeploy-app` → `make verify-live`. If `worker/host-helper.sh` changed in the pull:
   `systemctl --user restart whisper-asr-helper.service` (a stale helper now shows "Helper out of date — restart it").
2. **Item 6, the rest** (with the owner): on the laptop console revoke the Mac's key, then on the Mac press Unpair → expect
   **"Already removed on the server"** (was 409, fixed 55c7b8d + 409c992). Switch **Require a key for /v1** on, pair again,
   Revoke → the Mac pill says **"Sign-in refused"**, browser not locked out. Pair again → Unpair → key gone from the list.
   `ROTATE_KEY=1 make tls` → the Mac shows **"Certificate changed · nothing recorded"** and Start stays blocked until reviewed.
3. **P8.2 parts 1 + 2 on KDE** (pushed 11 Nov): run `dictate/linux/whisper-dictate-gtk4` and work through the part 1 and
   part 2 checklists in `docs/plans/LINUX-GTK4-HANDOFF.md` — especially: typing in Kate while the answer card appears (no key may
   land in it), cancelling KDE's shortcut dialog (old keys keep working), a <0.25 s tap records nothing, portal restart
   during a hold stops the take.
4. **Linux P8.1 items 1–5 on KDE** (GTK 3 app): the 26-step checklist in `docs/plans/LINUX-P8.1-HANDOFF.md`; plus the far-field
   switch with Home Assistant; fix the installer follow-ups listed under "Linux installer follow-ups" below.
5. Report under "## Laptop results" (no real IPs/host names/keys), bugs under "## Bugs for the Mac", small pushes.

## Clean-up batch (11 Nov) — MERGED 318eb8a, owner-tested on the Mac (details below)
Four commits, one per item (plan `docs/plans/CLEANUP-BATCH-PLAN.md`, owner answers all 13 recommended, UI approved without mockups):
- **4 Restart/Stop + network warning** — Linux state from the CUDA row + `run/helper/gpu.state`; helper actions `stop_gpu` / `restart_gpu` (compose stop; stop + `up -d --force-recreate`, never down) and Mac `restart`; 409 `jobs_running` + `force` ("Stop anyway"); `app_published` in `GET /api/settings` (+ `run/helper/tls.state`), banner in Storage & access, header pill, Workers footer; Add-worker note wording (Apple Silicon / Intel).
- **3 Far-field switch** — `GET /api/wyoming` `farfield`; global switch on the Home Assistant card; "boost off" tag in Recent.
- **2 Keys as you type** — `lib/keys.ts` + `KeyStatus`; `POST /api/providers/check`, `POST /api/textmodel/lmstudio-token/check`; cloud STT reuses the draft test. **Left for the Mac build:** the Mac app's password-on-Return check (Swift).
- **1 Thinking per task** — `text_model_thinking`, `thinking_task()` context manager in the callers, provider retry-without-field, `high` doubles the local token budget; Thinking rows in the Text model card.
**LAPTOP REQUIRED:** real `stop_gpu` / `restart_gpu` against the CUDA container, `gpu.state` / `tls.state` with real Docker, HA answering after a restart, the far-field switch off/on with a quiet command, Ollama and `reasoning_effort`, `make verify-live`. Never `docker compose up` in `worker/cuda/` from the Mac.
Tracker (`docs/whisper-asr-before-after.md`) not updated by this build.

## P8.2 part 1 (was "P12") — Linux GTK 4 + libadwaita mini app: MERGED to main (11 Nov; QA + 2 reviews + re-review), LAPTOP-B to test on KDE
Branch `worktree-agent-a1c5cfc04fe1269f1` (fixes 856f1b7 + 6eba7c3: one plain-http password gate, change_server clears secret/pin, first-pair pin saved).
`dictate/linux/gtk4/` + launcher `whisper-dictate-gtk4` beside the untouched GTK 3 app: Settings (7 AdwPreferencesPages,
instant apply), History page, Welcome/pairing with SPKI pinning + keyring (item 6 on Linux), own SNI tray. Pill
(layer-shell) and GlobalShortcuts portal are stubs waiting for the two laptop spikes. `make dictate-linux-gtk4-test`.
Everything LAPTOP-B needs: **`docs/plans/LINUX-GTK4-HANDOFF.md`**. Tracker not updated by this build.


## P8.1 Linux GTK side, items 1–5: MERGED to main (11 Nov; QA + 2 reviews), LAPTOP-B to test on KDE
Branch `worktree-agent-ab52d5c614f7abb0d`, one commit per item (not pushed, merged or deployed). History headers + report +
failed take kept with its id + tray Recent Dictations; tone per app (KWin script / xprop app lookup, .desktop Categories,
browser site key); edit by voice (primary selection, verified paste, terminals copy-only); assistant key (session + answer
card); streaming preview (two-line pill, PREVIEW key). `make dictate-linux-test`: 734 + 179 + 31 pass. Everything a KDE
desktop must prove, the install steps and the open points are in **`docs/plans/LINUX-P8.1-HANDOFF.md`**. Owner, 11 Nov: keep the
browser-title site key on Linux; tray Recent Dictations rows stay without words. Review/QA fixes committed on the branch
(raw category header, preview app headers, per-user runtime dir + private files, KWin sender check, `edit.via: primary` —
server side in 9782fc1). Item 6 (pairing/TLS) on Linux comes with the GTK 4 app (P8.2 part 1).

## P8.1 item 1 — dictation history: BUILT and live on the Mac (9 Nov), owner test next
Commit 719da7a. App container redeployed (verify-live PASS); Whisper Dictate reinstalled and restarted (owner: reinstall without asking).
Backend + /v1/dictations + /api/dictations + Dictation page (#72 B) + Keep dictation history switch + Mac Recent Dictations menu.
QA: 11 scenarios PASS on an isolated instance (real recordings, fake text model). App 3898, web 1948, Mac core 295 / UI 202 / self-test 99.
Minor follow-ups (not blockers): /v1/text/cleanup 422 bad_style is recorded as a failed step (contract says not stored); a Retry without
the client header names the job "Dictation · Other"; history-off takes stay as source=dictation jobs that Clear dictation history doesn't remove.
**LAPTOP-B:** the Linux GTK side waits for the owner's go (contract "Linux task" note; shared vectors in dictate/testdata/dictation.json).

## P8.1 item 2 — tone per app: S1 backend BUILT (10 Nov), not committed or deployed
Contract pasted into `docs/API-CONTRACT.md` ("P8.1 — Tone per app"). New `app/src/whisper_app/dictation_tones.py` (catalogue, settings, `resolve()`, seen) and `dictation_tones_api.py` (`/api/dictation/tones` GET/PUT, `/resolve`); `style: auto`, `casual`, `plain` (rules only), `tone:off`, `guard:code`, `X-Dictation-Site`, `tone` on answers and `steps`, `skipped` status. Tests in `app/tests/test_dictation_tones.py`. Next: S2 mockups (web A/B), S3 web, S4 Mac, S5 QA. Linux waits for the owner's go.

## Item 2 follow-up (owner, 10 Nov): auto-detect a new app's category
Unknown apps: use the app's declared category (Mac LSApplicationCategoryType, Linux .desktop Categories) as a fallback before the
default tone: developer-tools / Development → Code (Plain); social-networking / Chat, InstantMessaging → Chat (Casual); Linux Email →
Email (Formal); business/productivity/other → default. Owner rules and the built-in list still win. Shown as "auto-detected: <category>".

## LAPTOP-B next (9 Nov): pull #71 System tab overhaul and redeploy
The Mac built, QA'd and deployed the owner-approved #71 System tab overhaul (decisions.md #71; Mac commit 8c80ca6, live and verify-live PASS; web 83 files / 1850 tests). Web UI only — no backend, worker or compose change.
1. `git pull --ff-only`
2. `make redeploy-app` then `make verify-live` (must PASS; never `docker compose -f …`).
3. Open System at https://<laptop app> and check: tiles on the left with one section open beside it; crumb "System / <tab> · <section>"; This machine shows the Linux/NVIDIA host and "GPU memory (VRAM)"; one Workers tile with the GPU worker row; Connections shows Home Assistant and LM Studio proxy with the real listeners (wide tables not clipped); phone width shows one section picker.
4. Report under "## Laptop results" (screenshots welcome; no real IPs/host names in the repo). Bugs → "## Bugs for the Mac".

## PARKED (owner, 9 Nov) — P6 addition: Home Assistant may use cloud transcription
Owner: "for cloud job routing and transcription it should be used by Home Assistant as well — this is in P6." This reverses the
6 Nov P6 rule (CLOUD-PLAN: Wyoming listeners never use the cloud; a listener pointing at a cloud worker is a 422). Scope to plan
(architect → design-review → build; Mac builds app/API/web, the live HA check is LAPTOP REQUIRED): a Wyoming STT listener's
"Runs on" may pick a cloud worker and/or use cloud as a fallback when the local worker is offline/busy; per-request cost;
privacy notice; key never logged; tests with fake providers only. **Owner, 9 Nov: both, per listener** — creating a new listener or editing an existing one, choose "Runs on" a cloud worker (always cloud) or "cloud as backup" (local first, cloud when the local worker is offline/busy). Speech-to-text listeners only (Speak/TTS stays local); privacy note + per-listener cost shown (recommended defaults, owner may still change).
**Parked 9 Nov (owner agreed):** listeners live in the laptop app, so "cloud as backup" rarely helps; local 4070 + far-field boost + Arabic dialect model are better; privacy/cost per command. Revisit if HA moves to a machine without a GPU. No code was written.

## P8.1 Linux side — owner plan (11 Nov, "option 1")
The Mac writes the Linux GTK code for P8.1 items 1–5 (dictate/linux, unit tests in Docker) and pushes it with
docs/plans/LINUX-P8.1-HANDOFF.md. **LAPTOP-B then pulls, installs, runs it on KDE/Wayland, does the required testing and fixes
any desktop-specific issue it finds** (keys, KWin active window, primary selection, paste, tray/pill, live preview +
Home Assistant timing on the CUDA worker), reporting under "Laptop results". Item 6's Linux part follows the Mac version.

## Clean-up batch (A64 thinking level, A65 key check, #70 boost switch, A76 laptop Restart/Stop) — MERGED 318eb8a, live on the Mac (11 Nov)
backend-dev; QA + code-reviewer twice (SSRF hardening, refusal memory, queue hold on stop/restart); merge unified the real-client
logic on item 6's `client_ip.py` (reviewed committable). App 9e7676a01217 on 318eb8a, verify-live PASS. **Owner tested on the
Mac, all pass (11 Nov):** thinking level per task, key format + live check, far-field switch, phone header dot, Mac Restart,
Whisper Dictate 0.2.0 + Server page + dictation unchanged.
LAPTOP checks after the push: real Stop/Restart (asks first, re-creates the worker container), far-field with HA, `make ha-test`,
Ollama `reasoning_effort`. Accepted risk: DNS rebinding on the key check (API-CONTRACT).

## Linux installer follow-ups (code-reviewer on 9782fc1, 11 Nov — committable; fix with LAPTOP-B's KDE test)
- **FIXED (LAPTOP-B, 11 Nov):**
  - The edit/assistant extras now have their own flag (`_rbx`), so a dropped extra notes "Edit selection / Ask assistant apply at the next sign-in" and leaves the confirmed pair alone.
  - The extras share one `kde_verify` deadline (optional 3rd argument).
  - New optional `clipboard` package component: `wl-clipboard`, Wayland only (`wayland_session`, which counts the runtime socket when the helper's env has no session vars). Item 3 Edit needs `wl-paste` for the primary selection; it was missing on the laptop.
  - Tests: dictate-install 399/399 (+5), helper-test all green.
  - **Also fixed:** an extra whose chord equals Dictate/Translate's (so it's left off the entry) now has its remembered KDE `_launch` override forgotten. New tests: E == D conflict, malformed stored chords → defaults. dictate-install 402/402.
  - **Decided + done (owner, 11 Nov: "same as the dictation key behavior"):** edit/assistant now follow Dictate. The console's key (helper → `DICTATE_CHORD_EDIT/ASSISTANT`) wins, else KDE's editor (the entry), else the stored key, else the default.
    - Status reads the chord in force from the entries, so the console shows a KDE change. `shortcuts.json` stores only a console-sent or already-stored key, keeping the shared vectors' shape.
    - Tests: dictate-install 410/410, helper-test green. Live host helper restarted.
- ~538: `write_shortcuts_state` doesn't write back a chord changed in KDE's editor for edit/assistant — decide which is authoritative.
- A conflict-cleared extra chord doesn't `kde_forget` an old override. Tests missing: E == D conflict, malformed stored chord.
- `worker/host-helper.sh` passes only dictate/translate chords to the installer; console edits of edit/assistant don't reach Linux yet.

## P8.1 item 6 — Whisper Dictate on a remote server: BUILT, committed locally (11 Nov), not deployed/pushed
tech-lead pipeline: contract (API-CONTRACT last section), server (`dictate_remote*.py`, `client_ip.py`, `tls_info.py`,
`make tls` keeps the key / `ROTATE_KEY=1`), console 77-1..5, Mac app (SPKI pin TOFU, Keychain, Server page, certificate
window, pills), `make dictate-zip`. QA 9/9 server+web, 10/10 Mac over real TLS; final review no Critical. Owner: 77-9
window-4 (Trust disabled 1 s after a take) approved; pills 77-12-5/6 awaiting. Push waits for the rest of P8.1 (owner).
Owner-only checks: `make dictate-zip` with the real identity, quarantined install in a 2nd macOS user, Login Items,
Local Network prompt. **Owner tests item 6 against the LAPTOP (11 Nov; the Mac console is localhost-only with no password,
so "Pair Whisper Dictate" on the Mac correctly refuses with "Open this page by its network address first"). LAPTOP-B, after the
pull:** `make redeploy-app` + `make verify-live`, then `make tls FORCE=1` once (keeps the key; `/api/tls` must stop returning
null). Owner then: laptop console (opened by its network name, not localhost) → Storage & access → API keys → Pair Whisper
Dictate → code; Mac Whisper Dictate → Settings → Server → `https://<laptop>:8443` + code → fingerprint matches the laptop
console → Trust This Server → Test → dictate (entry shows the Mac's device name) → Revoke (pill "Sign-in refused", browser
not locked out) → pair again → Unpair. Then `ROTATE_KEY=1 make tls` on the laptop → the Mac shows "Certificate changed ·
nothing recorded" and Start is blocked until reviewed. Mac HTTPS proxy stays stopped (it binds 0.0.0.0). `.env.bak*` and `.claude/worktrees/` are now git-ignored.

## P8.2 (was "P12") split changed — owner chose "option 2" (11 Nov, later): the MAC writes the GTK 4 app, LAPTOP-B spikes, tests and fixes
- **LAPTOP-B, right after the current tests:** run the two spikes FIRST and report under "## Laptop results" (they decide how
  the pill and keys are built): (1) gtk4-layer-shell from Python (LD_PRELOAD; pill bottom-centre, no focus, above full-screen);
  (2) GlobalShortcuts portal press/release for Hold to talk without the input group. Also note the laptop's libadwaita version.
- **Mac (frontend-dev, now):** builds the parts that don't depend on the spikes in a new app beside the GTK 3 one
  (`dictate/linux/gtk4/`, launcher `whisper-dictate-gtk4`): Settings pages, History, Welcome/pairing (item 6 on Linux), own SNI
  tray. Pill and portal keys are stubs until the spike results land; then the Mac fills them in and LAPTOP-B tests on KDE.
  Handoff doc: `docs/plans/LINUX-GTK4-HANDOFF.md` (arrives with that branch). The GTK 3 app stays untouched while you test it.
- The section below still applies for design, owner answers and rules; its "LAPTOP-B owns the port" line is replaced by this split.

## LAPTOP-B: P8.2 (was "P12") — port the Linux mini app to GTK 4 + libadwaita (owner, 11 Nov) — AFTER the tests below
**Order (owner):** first test everything the Mac pushes (LM proxy 403 fix below, the P8.1 Linux items 1–5 GTK 3 code with
docs/plans/LINUX-P8.1-HANDOFF.md, the clean-up batch LAPTOP checks, item 6 when pushed) and fix what fails, so the port starts
from clean, working features. **Then** LAPTOP-B owns the GTK 4 port of `dictate/linux` (the Mac won't edit it meanwhile;
record a LOCK line under "Who works on what").
- **Design, approved by the owner (11 Nov):** `design/whisper-ui/mockups/p12-gtk4-mini-app.html` + `p12-gtk4-mini-app-spec.md`
  (8 surfaces, CURRENT GTK 3 | NEW GTK 4; regenerate images with `design/whisper-ui/tools/run.sh p12-gtk4-shot.cjs`), decision
  P12-1 in `design/whisper-ui/decisions.md`. Owner answers: settings **apply at once** (no Apply/Close; toast confirms),
  **History lives in the mini app**, the libadwaita look on Plasma is **OK**. **GNOME support is DROPPED for now** (owner,
  11 Nov): target KDE Plasma 6 only — require gtk4-layer-shell and the KDE tray; no GNOME fallback pill, no GNOME testing.
- **Port, not rewrite:** PyGObject stays; `dictate_core.py`, `paste_portal.py`, `dictate_evdev.py`, `dictate.sh`, icons and
  the pure copy functions in `whisper-dictate` stay and their tests must keep passing.
- **Spikes first (report results before building):** (1) gtk4-layer-shell from Python — needs `LD_PRELOAD`, so the launcher
  and autostart entry change; pill anchored bottom-centre, no keyboard focus, above full-screen. (2) GlobalShortcuts portal —
  do press/release signals give Hold to talk without the input group? Single key (Right Ctrl) keeps the evdev listener.
  (3) libadwaita version on the laptop (segmented control needs 1.7) — note the fallback if older.
- **Build order:** tray (own StatusNotifierItem + DBusMenu over Gio, or libayatana-appindicator-glib) → pill on layer-shell →
  Settings as AdwPreferences pages (7 tabs, password to the keyring) → History page → Welcome/pairing (#77) → edit/assistant card.
- Same rules: Docker for tests, never install on the host without asking, design-review captures of the real built app
  vs the mockup, qa-engineer + code-reviewer before each commit, small pushed commits, sanitize before push. Report under
  "## Laptop results".

## LAPTOP-B: test now (11 Nov) — LM proxy 403 fix + pull P8.1 items 4–5
Pushed as GitHub 6ba7917 (Mac commit 584b2d5). Read-only for the laptop's code: pull, redeploy, test, report.
1. `git pull` → `make redeploy-app` → `make verify-live` (must PASS). After a power-off: `sudo systemctl start docker`,
   `make up`, `make gpu-start`, `make status` first (see `make help` → "After a restart").
2. **LM proxy 403 fix** (`app/src/whisper_app/lm_proxy.py`). Use the laptop's own LM proxy URL and an `lmp_` client key
   (never paste either into the repo):
   - 403 plugin path: POST `<proxy>/api/v1/chat` with `{"model":"<a loaded model>","input":"Hi","stream":false,
     "integrations":["mcp/nonexistent"]}` → expect **502, code `lmstudio_forbidden`**, message starting
     `LM Studio refused plugin 'mcp/nonexistent'.` + LM Studio's own text + `(param: integrations)`. Must NOT be
     `lmstudio_auth`, must not tell you to check the token.
   - Happy path: the same with `"stream":true,"integrations":["mcp/web-search"]` (note the hyphen) → streams normally.
   - 401 unchanged: a wrong LM Studio token still gives `lmstudio_auth`.
   - Health + MCP bridge after the rebuild: `GET <app>/api/health` and the MCP `initialize` call both answer.
   - No token, `sk-lm-…`, `lmp_…` or Authorization value appears in any response or in `docker logs whisper-asr-app-1`.
3. **P8.1 items 4–5 on the laptop console** (backend + web only; the Linux GTK app side waits for the owner's go):
   System → Machines & models shows the **Assistant** tile; Dictation card shows **Live preview** (and the 4th row only
   when a dictation app publishes `shortcuts.assistant`). Optional: `curl -X POST <app>/v1/assistant` with
   `{"text":"what can you do"}` (+ key if required) answers the help list. Streaming preview on the CUDA worker: open/push
   per docs/API-CONTRACT.md "P8.1 — Streaming preview" and note first-words latency, and that Home Assistant commands
   are not slowed while a preview runs (LAPTOP REQUIRED check from the plan).
4. Report under "## Laptop results" with codes/messages (no real IPs, host names or keys). Bugs → "## Bugs for the Mac".

## Plan for 11 Nov (owner, 10 Nov evening)
Goal: every remaining phase fully planned AND designed, so only code is left.
**All plans written and ANSWERED by the owner on 10 Nov** (answers recorded at the top of each doc):
- P8.1 item 6 — remote server for the mini app: docs/plans/P8.1-PLAN.md "Item 6 — plan" (all recommended). Mockups **#77 already started 10 Nov** (ui-ux-designer).
- Clean-up batch: docs/plans/CLEANUP-BATCH-PLAN.md (all recommended; UI approved WITHOUT mockups — decisions.md "Clean-up batch"; Q13 done: Mac back on 127.0.0.1).
  Mac as a remote worker: docs/plans/WORKER-MAC-PAIRING-PLAN.md (recommended answers) — being built on a worktree branch (backend-dev).
- P4 Speakers: docs/plans/P4-SPEAKERS-PLAN.md (all recommended; spike first; owner provides recordings + accepts pyannote terms). Mockups #78.
  **S1 backend core built 12 Nov on a worktree branch (not merged, not deployed):** schema, `speakers.py` (engine interface, alignment, queue, re-run, rename/merge/reassign, A87 suggestion storage), `people.py` (consent, voiceprints, Forget all voices), `speakers_api.py`, contract "Speakers". **No real engine yet:** `Services(speaker_engine=None)`; plug the ONNX engine (a class with `name` and `diarize(pcm, num, min_speakers, max_speakers) -> Diarization`) in after S0, and set `MIN_ENROL_SEC` / `VOICE_MATCH_THRESHOLD` (placeholders in `speakers.py`) from the spike. Until then the step never runs and `POST …/speakers/run` is 409 `no_engine`.
- P9 Notes: docs/plans/P9-NOTES-PLAN.md (agreed on all). Mockups #79.
- P5 Meet and Teams: docs/plans/P5-MEETINGS-PLAN.md (recommended + changes: cloud allowed, public AND home-network ICS, attendee emails kept locally, Live transcription during mini-app call recording IN P5). Mockups #80.
**11 Nov — DONE: every design approved** (#77 item 6, #78 P4, #79 P9 incl. 79-16 chat, #80 P5 — see decisions.md). Only implementation remains. Was: **START THE MOCKUPS (owner: "tomorrow we start the mockups")**: show #77 (item 6) first, then run ui-ux-designer for
#78 P4, #79 P9, #80 P5 (design-review, real-app CURRENT vs NEW, one change at a time, images checked before opening).
After approval only implementation remains. Build order: finish P8.1 (items 4–5 in QA → owner test; item 6; Linux side after
the owner's go) → clean-up → P4 (spike) → P9 → P5. Owner later: Microsoft Entra app + Google Cloud project before P5's
Microsoft/Google stages.

## Mac app on the LAN (owner, 10 Nov) + a deploy gotcha
- Owner asked the Mac app to listen on all interfaces to test remote worker setup (`APP_BIND=0.0.0.0`). **Reverted the same
  day** after the test (owner, clean-up Q13): the app is back on 127.0.0.1:9000 only (verify-live PASS, LAN refused).
- Gotcha: agents' `make test` / `docker compose run app pytest` re-tag `whisper-asr-app:latest` from the WORKING TREE,
  and a rebuild of the same HEAD can leave compose saying "Running" (no recreate) → verify-live "image is current"
  fails. Fix used: no test runs in flight, `make redeploy-app`, then `docker compose up -d --no-build --force-recreate app`
  (plain compose, no -f) and `make verify-live` → PASS.

## Deploy guard (8 Nov): `make redeploy-app` + `make verify-live`

- **Incident (7-8 Nov):** the app was redeployed with `docker compose -f <scratch copy> up -d --no-build app`. That bypassed
  `.env`'s `COMPOSE_FILE` (Wyoming overlay), so ports 10200-10302 and the LM Studio proxy 10320 were unpublished for ~12 h
  while `/api/health` stayed green.
- **Rule:** redeploy only with `make redeploy-app` (`scripts/redeploy-app.sh`: builds HEAD in a clean `git worktree` so
  uncommitted work never ships, refuses if a compose file differs from HEAD, plain `docker compose up -d --no-build app`,
  waits healthy, runs verify-live, prunes). Never `-f`.
- `make verify-live` (`scripts/verify-live.sh`, read-only, safe any time) prints a PASS/FAIL table: healthy + `/api/health`,
  every port of `docker compose config` published on the container, `/api/wyoming` `published: true`, LM proxy port, image ==
  tag, `APP_UID:APP_GID`, volume-init exit 0. A deploy is not "done" until it passes. Tests: `scripts/test_verify_live.sh`
  (in `make helper-test`).

## Mac task (7 Nov) — Arabic dialect Whisper Turbo (#68) is CUDA-only; nothing to change in `worker.py`

- The model `oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2` (app key `turbo-ar`, worker id `large-v3-turbo-ar`) is served
  by the **CUDA worker only** (S2 in `worker/cuda`: it downloads, verifies and converts the checkpoint itself). **`worker/worker.py`
  is unchanged and stays unchanged**; the Mac never lists the row, so `models.supports()` is false for every native worker.
- The app hides `turbo-ar` on native workers (no row, no download, no listener choice) and a listener that points at a worker
  without it answers `engine_unavailable`; it never runs another model. **Mac listeners keep Large-v3**: the one-time
  Assist AR switch only runs when a probe lists the model on the worker that listener uses (a Mac never lists it).
- Behaviour you will meet in the shared code: speech-to-text listeners have no `auto` any more (a stored one is rewritten to
  its model's language at start-up), `models.check_model(..., listener=True)` is the only door to `turbo-ar` for now, the
  Dictionary prompt is never sent to it, and `recent[]` carries `language_hint` / `language_mismatch`. The new preset
  `assist_ar` defaults to `turbo-ar`: on a Mac, edit it to Large-v3 after creating it (web S5 should hide it there).
- Contract: `docs/API-CONTRACT.md` "Arabic-dialect Whisper Turbo and fixed listener languages (#68)". Status: S2 (worker) and S3
  (app) are built and tested, **not committed or deployed**; web (S5) and the owner's comparison come next.

## #70 far-field boost — guard retuned after QA (8 Nov, uncommitted)
`app/src/whisper_app/farfield.py`: "looks like speech" = at least 20% of the speech frames' energy in 300-8000 Hz (not 300-3400: TTS and reverberant commands measured 0.27-0.39 there), spectral flatness under 0.40, and 100 ms of contiguous speech frames. QA corpus: TTS/real speech band 0.31-0.97, flatness 0.01-0.36; knock 0.08-0.09, slam 0.22-0.26 (flatness 0.45-0.55), clicks/hiss/fan flatness 0.52-1.0. A refused loud clip still reaches the worker through the old -44 dBFS gate (off/on parity). **Known and accepted:** loud music or TV makes Whisper hallucinate ("آه.") with enhancement off and on alike; a bass-heavy TV at -50 dBFS (band 0.35) now looks like speech and is boosted, and a bark is boosted but answered silent by the worker. Regression clips: `app/tests/data/farfield/`.

## Laptop results

### 12 Dec — LAPTOP-B: Cohere Transcribe 2 as the Live model (owner: "select it for live transcription same for turbo")
- tech-lead ran it: architect (plan) → backend-dev (app) + frontend-dev (web) in parallel → qa-engineer (non-GPU) + code-reviewer (no Critical; W1 hollow preview test, W2 doc wording, W4 light-only note, S1 capture script folded) → fixes → re-review (clean) → full suites on the combined tree (incl. the 6ce6747 Mac sync) → qa-engineer real-GPU matrix (throwaway app → live worker).
- **What:** `live_model` and the recorder Live switch accept `cohere` like Turbo (only when the worker lists it, disabled until downloaded, one neutral note under Live). In a Cohere session the language check runs on Turbo; a span goes to Cohere (`-l ar|en`, no prompt) only for a fixed or provisional-sure ar/en **and** ≥ 4 s, everything else (before detection, no ar/en evidence, short windows, short stereo islands) on Turbo. Worker without Cohere / Cohere not downloaded / Turbo not downloaded → 409 `model_missing` at session start. Dictation preview, Compare and `/v1` unchanged. **No worker change** (one CrispASR CLI per call kept), so no worker rebuild/push. Design #93-6 (light-only capture for the record).
- **Decisions — recommended overnight, confirmed by the owner 12 Dec ("Confirmed all 4, go with them"):** D1-A one fixed note under the Live choice (no per-window "ran on Turbo" note); D2-A worker without Cohere → Live refuses (409), recording continues (no silent swap); D3-A Turbo text shows until ar/en is known (no blank lead-in); D4-A keep one CLI process per call, no resident `crispasr --server` (measured fast enough; would pin ~2.4 GB).
- **Measured (8 GB card, real recordings, throwaway app → live worker):** CLI fixed cost 0.56 s/call (0.5 s silence), 0.77 s on 6 s of speech. Per-window round trip median / p90 ms, Cohere vs Turbo: mono balanced (4 s step) AR 897/1672 vs 369/1225, EN 874/915 vs 338/352; mono accurate (6 s) AR 916/1501 vs 392/974, EN 914/959 vs 371/385; mono faster (2.5 s) AR 860/908 vs 332/790; stereo call AR balanced 1795/2036 vs 728/1533, accurate 1873/1918. p90 < step in all 13 runs. Turbo stays resident (no reload per window). VRAM: 2.3 GB Turbo alone → peak 4.8–5.0 GB with a Cohere child; Turbo runs peak 2.4–2.5 GB.
- **Tests:** app 6017 passed / 5 known failures (mcp, notes ×3, p5 now_margin); web 2633; tsc clean.
- **Open:** an overlap worded differently by the two engines is kept twice (case/punctuation already normalised; `shortcut:` in `trim_repeated_prefix`); 4-gram repeats at the faster step AR were 4 (3 near an engine switch). Stereo at the faster step not measured (stereo median ~1.8 s vs a 2.5 s step: tight). An HA Cohere command during a Cohere Live session could hit a 507 (two children, not measured). A stored Live pref of `cohere` on a worker without Cohere gives the 409 with no radio shown (same as Parakeet). worker/test_worker*.py (Mac sync) not run here (needs mlx).

### 11 Dec — LAPTOP-B: Cohere for the Arabic pipeline (Parakeet fallback) + Cohere / Turbo-AR on `/v1` (owner request)
- tech-lead ran it: architect (2 plans) → backend-dev + frontend-dev (parallel) → backend-dev (/v1) → qa-engineer (throwaway app on the real CUDA worker) + code-reviewer → fixes → QA pass 2 + re-review → 1-line fix.
- **Fallback = cohere** (`parakeet_fallback_model`, Settings "Other languages use", option "Cohere Transcribe 2 (best for Arabic)", only shown when the worker offers Cohere): with Parakeet, English chunks → Parakeet, Arabic/other → Cohere. Language checks always on Turbo (`Route.detect`), never Cohere. Chunk < 4 s → Turbo; language outside Cohere's 14 → Large-v3 + note; worker without Cohere (Mac) → Large-v3 + note "Cohere Transcribe 2 isn't available on …"; non-console sources (/v1, MCP, dictation) → Turbo; translate → Large-v3. Cohere chunks: no prompt (`cohere_no_prompt`), no call islands. A chunk that failed the English check goes to Cohere as `ar` (console is ar/en) — fixes a real `-l en` garble on a chunk opening with 8 s of English. HA listeners keep their own `fallback_model` (turbo|large-v3; cohere still `bad_fallback_model`).
- **/v1 + /openai/v1:** `/v1/models` lists `cohere-transcribe-2` and `large-v3-turbo-ar` (static, like Parakeet). Explicit `model=cohere-transcribe-2|cohere` → Cohere (also < 4 s, no swap); `model=large-v3-turbo-ar|turbo-ar` → Turbo-AR (auto → ar, `language=en` → 422 `language_unsupported`). Translations with either → 400 `task_unsupported`. Worker without → 422 `model_unsupported`; not downloaded → 409. `whisper-1`/no model/dictation takes unchanged. Cohere with an auto-detected language outside its 14 → job fails `language_unsupported` (no swap).
- **Tests:** app 5927 passed / 6 known failures (mcp, notes ×3, notes_draft_past, p5 now_margin); web 2621; QA live (throwaway app → real worker): 1225 s en→ar file = parakeet 890 s + cohere 335 s, Cohere `lang=ar`, clean Arabic, detection 9× on Turbo; 2.4 s Arabic → Turbo; /v1 Cohere/Turbo-AR/400/whisper-1 as above.
- **Open:** one language per 900 s chunk (a short mixed en+ar file goes whole to Cohere as ar; shortcut in `_route_chunk`); the reviewer's runtime "not downloaded" message guard (`note and route is None`) has no test (the mock worker can't drop a model mid-job); `check_installed` doesn't pre-check Turbo for < 4 s chunks or Large-v3 for out-of-14 (shortcut); `/v1/models` lists both models on a Mac too (they 422 there).

### 9 Dec — LAPTOP-B: Cohere as default Final model + Home Assistant listener model (c90ece0, owner "just allow me to do both")
- tech-lead ran it: architect (plan) → backend-dev + frontend-dev (parallel) → qa-engineer (throwaway stack; first run interrupted, re-run on the final code) → code-reviewer (no Critical; W1 backfill, W2 cohere+auto listener, W3 link-retry flag fixed) → re-review (1 low Warning, runner fallback for explicit picks, fixed) → full suite.
- **Final=cohere:** upload/record/link/meeting jobs (incl. Mac/Linux call uploads) without a model run on Cohere. Translate → Large-v3, auto without Turbo → 409 (Settings warns), < 4 s → Turbo **only for a default pick** (`jobs.model_explicit`, old cohere rows backfilled as explicit). Dictation, MCP, `/v1`, previews, re-runs → Turbo (`models.job_default`). Worker without Cohere (Mac): default → Large-v3 with a note; explicit → 422 at ingest / fail in the runner. Cloud refuses only an explicit Cohere. Compare + Live still refuse it. Live owner setting is still `large-v3` (not changed).
- **HA listener:** `model: cohere` (en/ar; auto → `bad_language`) honoured even < 4 s; a worker without Cohere → `engine_unavailable`. Connections card hint "slower and weaker on short commands".
- **HA latency, `en01.wav` (1.8 s), real Wyoming client → listener → app → worker, 10 warm runs:** Cohere median **755 ms** / p95 795; Turbo 271 / 275; Parakeet 94 / 99. Same transcript on all three. Cohere meets the HA p95 0.9 s budget but misses p50 0.5 s (looks like a fixed per-request cost, likely the CrispASR CLI start; not confirmed).
- **Tests:** app 5897 passed / 5 known failures; web 2619; QA all rules PASS (worker without Cohere tested with `prev-1208`).
- **Live:** no worker change (no gpu-restart, no Docker Hub push). `make redeploy-app` (7cc383007ee0, c90ece0), `make verify-live` PASS, app → worker `/v1/models` 200, `en01.wav` smoke OK.
- **Open:** the HA card still shows "Use Dictionary terms" ticked for Cohere (harmless, the prompt is not sent); a Mac with Final=cohere and no Large-v3 gets the existing 409 (shortcut comment in `check_installed`); dictation-app retranscribe path not tested beyond `/v1`.

### 9 Dec — LAPTOP-B: Cohere Transcribe 2 added (42d0b8c, owner approved 9 Dec)
- tech-lead ran it: architect (plan) → backend-dev ×2 (worker `worker/cuda/cohere.py` + models/modelcache/server/downloader/Dockerfile; app models/services/runner) + ui-ux-designer (#93 captures, `design/whisper-ui/review-out/p93-cohere/`) → frontend-dev (Models row, "Recordings only" picker option, job card prints `model_note`, phone row wrap) → qa-engineer → code-reviewer ×2 (no Critical; W1–W5 + bad-VAD cleanup fixed).
- **What:** engine `cohere`, id `cohere-transcribe-2`, CrispASR CLI (pinned 3846f0d4, built in a `crispasr-builder` stage with its submodules) on the pinned Q8 GGUF (rev 22225efe, sha256 4f9e7fa9…561820) + pinned Silero VAD (`cstr/silero-vad-GGUF`, sha256 checked, passed by path to `-vm`; nothing is fetched per job, proven with `--network none`). Segments rebuilt from word times (≤ 30 s). No model slot; evicts others only when VRAM is short (COHERE_MB 3600).
- **Routing (decisions):** per job for upload/record/link/meeting only; Live, dictation, `/v1` (falls back to Turbo), HA listeners, Final/Live settings and Compare refuse it. **Auto language = the existing ar/en vote on Turbo**, then Cohere gets `-l ar|en` (Turbo must be installed, else 409). Translate → Large-v3 with a note; < 4 s → Turbo with a note; vocabulary ignored (`vocab_skipped=cohere_no_prompt`); no stereo-call islands; `--vad` kept as measured.
- **Tests:** worker suite in the image **803 OK (2 skipped)**; app +11 new pass, 5 failures pre-existing on clean HEAD (test_mcp, test_notes ×3, test_p5_calendars clock); web 2614 (2 load-flaky tests pass alone). QA throwaway E2E (:9011/:8099) all routes as designed. Speed: 80-min mixed ar/en file in **79 s (~61×)**, peak +3.1 GB VRAM with Turbo resident, 828 segments, max 29.97 s, 0 word-less.
- **Live:** worker recreated with `gpu-restart` (container 5f00a1bdd46e), app `make redeploy-app` (ef7ad2bced08, 42d0b8c), `make verify-live` PASS, app → worker `/v1/models` 200, `en01.wav` smoke OK, one real Cohere job through the live app (12 s ha_e2e concat, auto → en via Turbo, then `cohere-transcribe-2`, 4 segments), test job deleted.
- **Docker Hub:** `mohamedelsiddig/whisper-asr-cuda-worker:latest` digest `sha256:a5ff0ddb4bd81f3b4ca3ce624b1046002eab294b7b82192eac9d8adf6455bc6a`, **5.79 GB (+0.30 GB for CrispASR)**. Checked: no `.env`, no tokens, no private IPs.
- **Owner, please check:** a mixed ar/en recording is transcribed in the one language the vote picks (Cohere can't switch mid-file); the job card now shows every job's `model_note`, so older Turbo/Parakeet notes appear too (#93-3).

### 8 Dec 23:06 — LAPTOP-B: worker refused the app 19:39–23:06 (my recreate), fixed
- Cause: for the 17 Nov list I recreated the worker with `docker compose up -d --force-recreate` **inside `worker/cuda`**. Compose then read the stale `worker/cuda/.env` (10 Nov, a different WORKER_TOKEN) instead of the repo `.env`, so every app → worker call got 401 and the app said "worker offline" (Hermes STT 503, Conduit, dictation, HA voice through the app). `make ha-test` (throwaway mode) still passed, so it did not catch it.
- Fix: `sh worker/setup.sh gpu-restart` (passes WORKER_TOKEN / WHISPER_BIND / WORKER_HOST_BIND from the repo `.env`). App → worker `/v1/models` 200 again, `make verify-live` PASS, live `/v1/audio/transcriptions` on a sample clip OK.
- **Rule: recreate the CUDA worker only with `sh worker/setup.sh gpu-restart`**, never plain compose in `worker/cuda`. The stray `worker/cuda/.env` is left in place (owner's local file); delete it to remove the trap.

### 8 Dec — LAPTOP-B: item 7 built — P5 S10 Linux call detection + recording (owner said go)
- tech-lead ran it: architect → backend-dev (engine, `dictate_core.py` "P5 S10 calls" section) + frontend-dev (GTK: `gtk4/dictate_gtk4/calls.py`, pill, prompt/notice cards, tray rows, Calls settings page) → qa-engineer x2 (incl. a real upload to a throwaway app on :8099: 201, `source=meeting`, 2 channels, marks/meeting/recorded_at, folder deleted; failed upload keeps it) → code-reviewer x3 (no Critical; last Warning, a lingering call pill hiding an assistant card, fixed with a test).
- Detection: `pactl -f json list source-outputs`/`sink-inputs` every 2 s, allowlist by binary; Meeting.swift constants (8 s debounce, 30 s prompt, "Call ended?" 30 s, auto-stop 2 min); consent via `/api/consent` (`client: linux`). Capture: two `pw-record` (16 kHz mono) under `setpriv --pdeathsig`; Others = the app's sink-input, fallback the default sink monitor (logged once per call). Parts in `~/.local/state/whisper-asr/calls/<id>/` (0700/0600); upload `file` + `file_others` streamed.
- Tests (Docker): test_whisper_dictate 755 OK, test_calls_qa 6, test_dictate.sh 179/179, shared vectors 32 OK + **meeting vectors 26/26**, GTK 4 pure 49 / tls 6 / bus 10 / controller 69 / render 26, smoke OK. `gtk4/Dockerfile.test`: openssl pin moved to 3.5.10-1~deb13u1 (Debian dropped the old one).
- Installed on the laptop through `worker/dictate-install.sh` (step app, stop, start): running, shortcuts bound, listener ready.
- Deviations from #80 (plan-accepted): no live words in the pill, flat "Calls not uploaded" rows, no Delete Recording, no permissions group, prompt above the pill (bottom centre); no "Mark added" toast; tray header has no event title (no meeting content in tray labels); "Fix" opens the Calls page.
- **Owner test owed (real call, no headphones = also item 5 echo):** real `pactl` names for Zoom / teams-for-linux / Chrome / Firefox, per-app capture, monitor fallback, headset switch, levels + "Others silent", prompt focus and the ⋯ popover on KWin, a worker transcribing the meeting job, drift.
- **Owner decisions (8 Dec, as recommended):** "Only the meeting app" with no/several app streams keeps falling back to everything the laptop plays (logged once per call); Vivaldi and Opera added as call browsers (own entries, on by default). Open: record anyway if the consent POST fails after "I understand" (now: yes, logged).

### 8 Dec — LAPTOP-B: the 17 Nov list (items 1–4 and 6 done; 5 and 7 wait for the owner)
1. **App:** `make redeploy-app` → `make verify-live` **PASS** on 0fba9e7 (container c716fb32f587). `features.notes: true`; `/api/notes`, `/api/calendars`, `/api/action-items`, `/api/connectors` 200. `make ha-test` **42/42** (EN parakeet, AR turbo-ar) before and after the worker swap. No `app.db.bak-*` on the laptop.
2. **CUDA worker:** the build was **broken for everyone** — llama.cpp b11960's build downloads its web-UI bundle as `b<build number>`, and a `--depth 1` clone has no build number, so it asked for `b1` (404) and the `latest` fallback failed the asset check. Fix in `worker/cuda/Dockerfile.api`: `export HF_UI_VERSION="${LLAMA_CPP_TAG}"` before cmake. `whisper-asr:cuda` was already present. Full suite **in the image on real CUDA: 774 tests OK (2 skipped)** — run with the image's venv: `docker run --rm --gpus all -v "$PWD/worker/cuda:/src:ro" -e PYTHONPATH=/src --entrypoint sh whisper-asr-api:local -c 'cd /src/tests && /usr/src/.venv/bin/python3 -m unittest discover -p "test_*.py"'` (the Mac's 5 env failures pass here). Recreated with `--force-recreate`, healthy; previous image kept as `whisper-asr-cuda-worker:prev-1208`.
   Word times on a 30 s Arabic call clip: `verbose_json` + `timestamp_granularities[]=word` returns `words` (Turbo 52 words / 5 segments); plain `json` unchanged (`text`, no `words`).
3. **Turbo-AR word times: usable.** Same clip on `large-v3-turbo-ar`: 58 words, in order, none with end < start, span 2.3–29.9 s matching Turbo's 2.3–29.8 s and its first word start (2.32 s). Keep requesting words for `turbo-ar`. (One segment for the whole 30 s, as before.)
4. **Docker Hub:** `mohamedelsiddig/whisper-asr-cuda-worker:latest` digest `sha256:c0692444f7e1fa6a29ad864d13dc59b3edcbbf9321868a2cf12c54f16816011e`, 5.49 GB. Image checked: no `.env`, no real IPs.
6. **Arabic dialect questions: nothing owed** — #68 is Done & tested (owner, 8 Nov); its last open points are answered (Dictionary prompt off, 7 Nov; stored `auto` listeners are rewritten by the code). Please drop it from the list.
5 (echo call without headphones) needs the owner; 7 (P5 S10 Linux meetings) waits for the owner's go.


### 13 Nov — LAPTOP-B: "LAPTOP: next (Mac, 13 Nov)" all four done
1. `make redeploy-app` → `make verify-live` **PASS** on 4ba3fea (no helper change, no DB backup).
2. **Find speakers, CPU speed run** (throwaway app container + own volume, live data untouched; i7-13650HX, default `SPEAKER_THREADS=2`): an 80.4-min Arabic recording (mono 48 kHz m4a, transcribed by the CUDA worker first) → **311.7 s wall = ~15.5× realtime**, `sherpa-onnx+titanet-s`, **3 speakers** (talk 2911 / 932 / 850 s), same result on the auto run and a manual re-run. **Peak container memory 1.58 GB.** App stayed responsive: 156 `/api/health` checks during the run, slowest **0.07 s**, none over 1 s.
3. Linux dictation app reinstalled (#81 strings; installed copy matches the repo), running, shortcuts bound.
4. No `/data/app.db.bak-*` existed on the laptop — nothing to delete.

### 11 Nov — LAPTOP-B: Chapper TTS, /api/host fix, first Mac-requested checks
- **Chapper (iOS) TTS works** against the app: `POST /v1/audio/speech` now also returns `mp3` / `opus` / `aac` / `flac` (ffmpeg in the app image; 9f01874) and a short voice name (`heart` → `af_heart`, 81777b9). Chapper settings: server `http://<laptop>:8010`, model `paradee`, voice `heart` — owner confirmed working.
- **Bug fixed (b184073):** `GET /api/host` returned 500 on Linux — the #69 `WorkerPool.gpu_row()` called `.get` on a raw `sqlite3.Row` from host.py, so System → This machine broke. Regression test added.
- Full app suite on HEAD (default listener ports 819a5c5 + mp3): **5134 passed**, 49 skipped, 1 known deselected.
- `make tls FORCE=1`: proxy up on 8443, `/api/tls` no longer null (item 6 pairing ready). `make ha-test`: **42/42 PASS**. Ollama `reasoning_effort`: **skipped** (Ollama not installed; owner keeps the host clean). P12: libadwaita **1.10.0**, GTK **4.24.1**, KDE Wayland; **gtk4-layer-shell is not installed** (spike 1 needs it — owner decision pending). Still to run: far-field switch with HA, P8.1 Linux items 1–5 on KDE, the two P12 spikes.
- **Real Stop/Restart GPU worker: PASS.** The first `stop_gpu` failed with `rejected: unknown action` because the host helper service had been running since 10 Nov, before `stop_gpu`/`restart_gpu` were added. Fix: `systemctl --user restart whisper-asr-helper.service`. This restarts only the bridge, not the worker. After that: `stop_gpu` → done, worker `Exited (0)`, `gpu.state` = `exited`; `restart_gpu` → done, worker `Up (healthy)` within about 10 s, `gpu.state` = `running`; `tls.state` = `on`; `make verify-live` PASS.
  - **HA after the restart:** the run inside the first minute gave 32/42, then 39/42 (Arabic p95 1.16 s, language-hint "answered in None"), because of model warm-up. Once warm, **42/42 PASS**, even while LM Studio held 6.9 GB of the GPU (`ARGS=--force`).
- **Laptop switched to the GTK 4 app (owner, 11 Nov: "remove the gtk3 app i want the gtk4 one").** `~/.local/bin/whisper-dictate` is now a three-line Python wrapper. It `runpy`-runs the repo's `dictate/linux/whisper-dictate-gtk4` in-process, so the installer's `cmd_is_app` still sees `python3 ~/.local/bin/whisper-dictate`.
  - Everything else is unchanged and now reaches GTK 4: autostart, the KDE command entries, the console's Start / Stop / Open app, and `status` (running: true). The GTK 3 binary is backed up outside the repo. Installer stop → start cycle verified, and the owner's first GTK 4 take worked (preview pushes, paste).
  - **Needed for real (Mac / installer):** the installer still installs GTK 3. A console **Enable dictation** would put GTK 3 back. The switch-over step must install the GTK 4 tree and launcher as `$BIN` (and `gtk4/` under `$SHARE`), check the GTK 4 / libadwaita / libsecret / gtk4-layer-shell packages, and drop GTK 3.
  - Gotcha: `--quit` returns before the old instance releases the socket. A start right after it finds "an app already owns the runtime", exits 0, and the installer reports "exited at once". Wait for the socket to go first.
  - Seen in the log: clean-up skipped with "No answer from host.docker.internal:1234" (LM Studio's server was off); the text was pasted as spoken, as designed.
- **GTK 4 owner feedback, 11 Nov (LAPTOP-B):**
  - **Text model picker ported** (#61b, approved design): Settings → Clean up now lists LM Studio / Ollama / Built-in models (`gtk3_helpers.text_model_rows`, added to `tools/copy_gtk3_helpers.sh`) and saves with `PUT /api/textmodel`. Read fresh each time the page opens, so a console change shows on reopen. A paired key keeps the read-only row. New render test.
  - **Shortcuts filed under Konsole:** a GTK 4 app (or my spike 2 script) started from a terminal is filed by KDE under the terminal's app id (`org.kde.konsole`). `Registry.Register` then fails with "Connection already associated", and my spike's `dictate=Ctrl+Alt+D` was reused while edit/assistant came back `none`. Fixed on the laptop: `KGlobalAccel.unregister` for the four Konsole entries, then start the app through its autostart unit (`app-whisper\x2ddictate@autostart.service`). The component is now `[whisper-dictate]`: edit Meta+Alt+E, assistant Meta+Alt+A, dictate/translate none (single keys Right Ctrl / Right Alt).
    - **For the installer switch-over:** start the GTK 4 app through a systemd app unit/scope (`app-<desktop-id>@….service`) or `gtk-launch`, never as a child of a terminal or the helper service, or KDE files its shortcuts under the wrong app.
  - **Owner, 11 Nov, after the wl-copy fix (a7ddeb4): "Now everything is working fine" on GTK 4.** Tested: dictate, edit (replaces the selection), the assistant, the text model picker, a quick tap records nothing, Settings + History. The "hanging / glitchy pill / not responding" was `wl-copy` waiting 30 s per take (its forked selection owner held the captured pipes), not the renderer. Skipped: far-field. Mac pairing is handed to the Mac.
  - **Installer switch-over DONE (LAPTOP-B, 11 Nov):** `worker/dictate-install.sh` now installs the GTK 4 launcher as `$BIN` and `gtk4/dictate_gtk4/**.py` under `$SHARE/gtk4` (a stale copy is cleared); the launcher finds code + icons there.
    - Packages: `gtk` = GTK 4 + libadwaita (required); new optional `layershell` (Wayland only); AppIndicator dropped, since the app draws its own SNI tray.
    - Start runs the app in its own `app-whisper\x2ddictate@<n>.service` via `systemd-run --user` (env passed with -E, output to dictate.log), so KDE files portal shortcuts under `[whisper-dictate]`; setsid stays as the fallback. Test hook `DICTATE_SYSTEMD_RUN` ("" in tests).
    - The app's Launch at login switch now writes the installer's `whisper-dictate.desktop`.
    - Tests: dictate-install 406/406, helper-test green, GTK 4 suite + smoke green. Laptop reinstalled through the installer: status installed/running/autostart, shortcuts bound under Whisper Dictate.
    - Shortcut left: the GTK 3 script is still installed when a checkout has no `whisper-dictate-gtk4` (only the test fixture).
  - **Owner tested: Ask Assistant (Meta+Alt+A) works on GTK 4** after the shortcut fix (11 Nov).
  - **"Cleaning up…" spinner not turning (owner report):** not reproduced. On the real layer surface the spinner draws 10/10 distinct frames in the cleaning-up state with 100 ms re-renders. Waiting for the owner: did the 00:11 timer keep counting?
- **P8.2 pill on real KDE (no recording; LAPTOP-B 11 Nov): PASS.** `LayerShellPill` drawn by the app's own code with the real `Gtk4LayerShell`, through all 10 `sample.pill_scenes()` × light/dark. Every surface: visible, a layer window, OVERLAY, keyboard NONE, never active. Sizes 386×76 (pill), 445×76 (edit-replaced), 386×125 (preview), 386×261 (answer card). The answer card switches to ON_DEMAND only after the pointer enters it (W2), and is hidden at idle. The GTK 4 app itself was not started, because it would double-handle the keys with the running GTK 3 app. That switch-over is the owner's test.
- **P8.1 item 2 app lookup on KDE (no recording; LAPTOP-B 11 Nov): KWin answers in 4 ms** (limit 600) using the app's own script. The Report comes from KWin's bus name; no caption is read for a non-browser.
  - **Fixed in `dictate_core.find_desktop_entry`:** Telegram's app id ends in `.desktop` (`org.telegram.desktop.desktop` was never tried, and `window_app` stripped the id to `org.telegram`). LM Studio reports the reverse-DNS id `ai.elementlabs.lmstudio`, but its file is `lmstudio.desktop` with `StartupWMClass=LM-Studio`; the last segment is now a final fallback for ids with ≥2 dots. Both now get their name and category.
  - Tests: Linux suite 735 + 179 + 31, GTK 4 112 + smoke. Installed copy refreshed.
- **TLS certificate trust (item 6 prep): owner confirmed 11 Nov** "the trust certificate works" (the regenerated `make tls FORCE=1` certificate on 8443 is trusted). Pairing the Mac mini app to the laptop with a code is not yet recorded as tested.
- **Item 6 pairing Mac → laptop: PASS (owner, 11 Nov).** `app.local` on the owner's LAN points at a Caddy reverse proxy (its own certificate), so pair **direct** with `https://gpu-laptop.local:8443`. That name is in the laptop certificate's SANs. Result in Whisper Dictate 0.2.0: Connected, Paired (key in the Keychain, Mac device name shown), certificate pinned `A325 F170 E030 E029…` (matches `/api/tls`), worker large-v3-turbo ready. The code was made via `POST /api/dictate/pairings` on the 8443 proxy.
  - **For the Mac (check):** after the Server URL changed to the laptop name, the Test list still read "Reached app.local". Either the list is stale from the run before the change, or the label uses an old host. Not yet re-tested.
  - Still to do: Revoke → pill "Sign-in refused"; pair again → Unpair; `ROTATE_KEY=1 make tls` → "Certificate changed" blocks Start.
  - **Bug for the Mac (minor, owner screenshot 11 Nov):** the owner revoked and purged the Mac's key in the console (`DELETE /api/keys/<id>` then `?purge=1`, both 200), then pressed Unpair on the Mac. `DELETE /v1/dictate/pair` → **409 `not_a_key`**. The laptop runs as an open server (no key required), so the gate passes the revoked `wak_` key as anonymous and `api_keys.unpair(None)` raises 409. The Mac then says "server couldn't be reached (HTTP 409) — revoke the key in the console too", but the key was already gone.
    - Fix: when the request carries an unknown or revoked `wak_` key, `DELETE /v1/dictate/pair` should be idempotent (204, or 410 `already_revoked`). The Mac message for that case should be "Already removed on the server", not "couldn't be reached".
    - Note: on an open server a revoked key still transcribes, so the "Sign-in refused" check needs **Require a key for /v1** switched on first.
- **P8.2 spike 1 (gtk4-layer-shell pill): PASS.** Owner installed `gtk4-layer-shell` 1.3.0. The pill shows bottom-centre, above apps, and never takes focus. Details in `docs/plans/LINUX-GTK4-HANDOFF.md`; `LayerShellPill` can be built. Spike 2 (portal keys) is next.
- **P8.2 spike 2 (GlobalShortcuts portal): PASS.** Portal v2 (ConfigureShortcuts available). KDE's dialog takes the suggested Ctrl+Alt+D. Each hold gives Activated + Deactivated, so Hold to talk works without the input group. KDE's timestamps are 0, so time the hold yourself. Registry.Register needs the installed `.desktop` id. Details in `docs/plans/LINUX-GTK4-HANDOFF.md`. Both spikes are done: the Mac can build `LayerShellPill` and flip `PortalShortcuts.available()`.
  - Test now reads "Reached <laptop>.local" after a re-test, so the earlier app.local line was a stale list, not a bug.
  - **For the Mac:** after a `git pull` that changes `worker/host-helper.sh`, the running helper keeps the old actions. The installer or `make redeploy-app` could restart `whisper-asr-helper.service` when the script's hash changes. Or the console could show "helper out of date" instead of a bare "unknown action".

### #71 System tab overhaul, live visual check (LAPTOP-B, 9 Nov, read-only, uncommitted)
Checked the live app (commit 78a517f) with Playwright in the tools image at 2560x1440 and 390x844, light and dark; every non-GET request was aborted (none were attempted) and the provider models/test calls were stubbed. All five tabs and every tile were opened; screenshots are kept outside the repo. Result: PASS on every item.
- Tiles on the left with one section open beside them (desktop); crumb reads "System / <tab> · <section>" for every tile: pass.
- This machine shows the Linux/NVIDIA host with the GPU and RAM; the "GPU memory (VRAM)" label appears in the Workers row details (not on the This machine card itself); no Mac/unified-memory wording: pass.
- One Workers tile and one GPU worker row (Default, Details/Test/Edit/Remove): pass.
- Connections: Home Assistant lists the four real listeners, the LM Studio proxy tile and table render; table widths equal their containers, no clipping, no page-level horizontal scroll: pass. The LM proxy tables sit in an inner scroll wrapper that did not overflow.
- API keys card renders in Storage & access with the two Require switches and the original proxy key row: pass.
- Models: the Arabic dialects Turbo row shows installed (Assist AR): pass.
- Phone: one section picker button opening a list of the five sections, tiles stacked under it, no page overflow: pass.

## Bugs for the Mac

### BUG-MAC-1 (owner screenshot, 11 Nov evening) — pairing code rejected: "That code didn't work — it may have expired or been used" — FIXED a6bec4f, owner tested 11 Nov (typed code pairs)
Mac Whisper Dictate 0.2.0 → Settings → Server, URL `https://gpu-laptop.local:8443` (laptop), certificate already pinned, Test
all green (open server). Typing a fresh console code (shown as `AVHF–W5U2`) and pressing Pair fails with the message above.
Suspects (check both): (1) the dash looks like an **en dash** — macOS text fields substitute smart dashes, and the server's
`CODE_RE` (`dictate_remote.py:33`) only accepts ASCII `-`, so a typed `-` becomes `–` and the code reads as "bad_code";
(2) pairing codes live **in memory** (`PairingStore`), so an app restart/redeploy on the laptop between "Pair Whisper
Dictate" and Pair loses the code. Fix: server normalises any dash/space (and no dash) before CODE_RE; Mac + GTK 4 code fields
turn off smart dash substitution and normalise too; the error tells "expired" (401) apart from "already used" (409).
Owner: fix locally, don't push until the owner says.

None found in this pass.


### L13 — built-in text model on a llama-server child, worker image 7.25 → 5.49 GB — COMMITTED (LAPTOP-B, 2 Nov)
The worker's built-in text model runs as a supervised `llama-server` child (port 10481; TTS keeps 10480) with
`--reasoning off --reasoning-format none -b 2048 -ub 512`; an empty think block is stripped; llama-cpp-python removed.
Crash → restart with backoff; history cleared on a model/context change; a start OOM → 507; strict --list-devices GPU
probe; custom-GGUF probe refuses only on llama load errors; 2B recalibrated from measured VRAM (need 1974 MB @16K).
QA live on the GPU (worker `1a17e4b05b31` on `whisper-asr-api:l13`): /text/generate 200 with clean lines, built-in
Clean up done, OOM → 507 (simulated), unload 0.15 s, idle unload, Turbo + Parakeet regression OK. Worker suite 699 OK.
The 2B built-in model (1.28 GB) is downloaded on the worker. **Docker Hub (owner, 2 Nov): pushed as `mohamedelsiddig/whisper-asr-cuda-worker:latest` only** (digest
`sha256:190122a89f50…`, 5.49 GB, no dated tag). Image content checked: no .env/tokens/models/recordings.

### Phone design fixes from the owner's screenshot — COMMITTED (LAPTOP-B, 2 Nov, owner-approved captures)
Job tab bar scrolls inside its track (inset, 44 px, "Compare" short label on phones); Generate split halves disabled
together; a no-speech job shows "No speech" (meta line, Language stat, History) and disables Copy/Download/Generate with
one line (aria-describedby); re-run hidden for no-speech jobs; re-run split = the soft style; model picker value aligned;
language names via Intl.DisplayNames; meta line wraps; stats footnote separators never end a line; Machines & models
pill wraps at 320 px. Review: approved (W1 accessibility fixed). Captures: design/whisper-ui/review-out/job-tabs-phone/.

### Proxy refinements — COMMITTED (LAPTOP-B, 2 Nov)
A no-`model` chat resolves the model for the handover (single loaded LLM, else the sole listed one; body unchanged), so
speech is freed and the model released; stopping the app drains pending releases (no model left in LM Studio); explicit
same-machine gate on the release; the speech-child stop kept (review caught a regression); 429 check before the model
read; no client recreated after close; an unresolved turn hands back the releases it cancelled; every idle owed model
released at each turn end. Won't-do: per-instance refcount, worker fresh=1 throttle. QA (fake LM Studio): A–D, BUG-8
and S6 regressions PASS, app 3161 passed. Review: pass. P8.1 next after #66.

### Supertonic S5 + P11 S3/S4/S5 — LFM3 retired, Parakeet in Home Assistant and the console — COMMITTED (LAPTOP-B, 1 Nov)
- **S5:** LFM3 TTS removed from the app (engine, registry row, preset, `GpuShare.prepare_need`, console cards); old lfm3
  listeners migrate to Paradee (English) / Supertonic (Arabic); `/v1/audio/speech` lfm3 → 404. Worker /tts/* unchanged.
- **P11 S3 (owner decision: no language check):** an English Parakeet listener runs Parakeet directly (deadline 6 s, 10 s
  cold); Turbo (or Large-v3) answers on timeout/unavailable with the Dictionary prompt; Recent records model /
  model_requested / fallback_reason; the stray mid-sentence "." is removed on Parakeet answers. Assist EN preset =
  Parakeet + Turbo fallback for new listeners. QA live: **Parakeet p50 0.30 s / p95 0.49 s vs Turbo 0.34 s**, no check
  call; cold first command 1.6 s; fallbacks via a stub.
- **P11 S4 (#57a–k, Q2/Q3 A):** Parakeet row ("Commands on the processor · recordings on the graphics card"), defaults +
  "Other languages use Large-v3", Transcribe options notes, the job strip (mixed jobs worded), Compare picker, Live
  English-only, History model column + "Fell back to Whisper" filter, Dictionary note, API ids.
- **P11 S5 (#64i–m):** pick Parakeet v2 on an English listener with a Turbo/Large-v3 fallback, How this works, amber
  "on fallback", fallback tags in the row and Recent.
QA: app 3147 passed, web 1441 passed; review committable (W1–W3 fixed). **Stage 6 (comparison report) dropped by the owner (1 Nov)** — P11 is complete.
**Owner-tested 1 Nov: "Perfect all good"** (Parakeet on Assist EN, English HA commands, console).

### Supertonic S3 — Supertonic 3 is the Arabic voice (engine, download, listeners, console) — COMMITTED (LAPTOP-B, 1 Nov)
Registry `supertonic-3` (18 pinned files, 401 MB, CPU) with the app's downloader (nothing auto-downloads); engine
`tts_supertonic.SupertonicEngine` (150-char parts, F1 as `ar_female`, no GPU handover; an old companion is never asked to
speak/unload → 409 "make tts-up"); LFM3 is English-only; preset Speak AR → Supertonic; a one-time migration moved lfm3/ar
listeners (the owner's 10201, kept OFF; ar_male → ar_female, worker pin dropped); /v1/audio/speech accepts supertonic.
Console (#65f, owner Q3 A — wording only): "Supertonic 3 · this machine's processor · 401 MB", Female only, Arabic no
longer greyed on the Mac, MB units match, "(off)" on stopped used-by tags. QA: app 3215 passed (known test_mcp), web 1404;
throwaway stack — real download → verified → loaded, migration, Speak AR first audio 1.35 s for s10, digits spoken as words,
delete leaves Paradee. Review: committable. **Owner-tested 1 Nov:** downloaded Supertonic 3, Speak AR on, Home Assistant Arabic replies — *"The Arabic is working way better than LFM3"*.
Minor follow-ups: a missing model on an old companion can still give a generic 422; light "(off)" contrast is 4.51:1.

### P11 S2 — Parakeet routing core in the app — COMMITTED (LAPTOP-B, 1 Nov)
`parakeet-v2` model key; settings `final/live_model` accept it, `parakeet_fallback_model` large-v3|turbo (default large-v3);
console jobs check each chunk (speech windows, p_en ≥ 0.8 → Parakeet, else the fallback in that chunk's own language —
fixes the bilingual case); jobs store `model_parts`, `fallback_reason`, `vocab_skipped`; translate → Large-v3; a 507 →
BUG-11 requeue, never a model switch; Live needs `en`; compare needs a known-English parent; /v1 lists Parakeet and adds
`served_by_note` / `fallback_reason`; a ≤ 30 s clip plans 0 GPU MB (CPU under auto); fallback missing on Auto → Parakeet
unchecked with a note. QA live: English → Parakeet, Arabic → large-v3 `not_english`, bilingual split with Arabic in
Arabic, long clip requeue on a full card, short clip on the CPU. App suite 3170 passed (known test_mcp). Review: committable.
The API contract also carries S1c's worker section. Screens: S4/S5.

### Supertonic S1 — Arabic number-to-words normaliser — COMMITTED (LAPTOP-B, 1 Nov)
`app/src/whisper_app/ar_numbers.py` (pure Python, never raises, never logs) via `tts.speech_text`, applied for Arabic
before sentence splitting in Wyoming, /v1/audio/speech and the sample. Times (12-hour + period word: ظهرًا 12–15,
مساءً 16–23, ليلًا 0/24), dates, money (count-agreeing nouns, codes/symbols, subunits), gender agreement, duals,
accusative 11–99, construct ألف/مليون before a noun, %, °, decimals (.5 → ونصف), phone numbers digit by digit, Latin
tokens/IPs/ports left alone. The 10 eval sentences and their digit twins match the owner-approved text exactly.
QA: full app suite 3031 passed (known test_mcp); 10k fuzz clean; review: committable. Owner native-speaker questions
answered 1 Nov: **1 A** (ظهرًا 12–15, مساءً from 16) · **2 B** (00:xx → "… بعد منتصف الليل") · **3 B** (an H:MM time with
no marker, hours 1–11 → add "صباحًا"; bare "الساعة N" unchanged so the approved s05 stays) · **4 B** (percent decimals → "فاصلة",
e.g. 12.5% → "اثنا عشر فاصلة خمسة بالمئة"; ".5 before a counted noun" keeps "ساعتان ونصف"). **Built + committed 1 Nov**, plus space-grouped thousands ("1 000 ريال" → "ألف ريال", "1 000 000 000" → "مليار",
"-1 000" → "سالب ألف") and "12.5 ريال" → "اثنا عشر ريالًا ونصف". Note: "الساعة 7:45" (no marker) now also gets "صباحًا".
Follow-ups: space-grouped thousands ("1 000 ريال"), "12.5 ريال" accusative, glued "2025م" read as the letter م.

### P11 S1c — Parakeet `auto` provider on the CUDA worker — COMMITTED (LAPTOP-B, 1 Nov)
`PARAKEET_PROVIDER=auto` (compose default): ≤ 30 s → CPU int8 (own cache/lock, whisper idle timer), longer or unknown →
GPU fp32 (need_mb_long 5450 > 120 s); both pinned file sets (+0.66 GB) verified by sha256 (a mismatch removes only the bad
files); /health Parakeet row gains provider/need_mb_long/long_audio_s/cpu_max_audio_s; the `@cpu` key never leaves the
worker. QA live (worker `a9626aab87c7`): pins match the real blobs; 5 s English with Turbo loaded → p50 440 ms, Turbo kept,
VRAM unchanged; 37.9 s / 132.5 s → GPU; idle unload + unload/remove of both copies OK. Review: committable. Worker
suite 664 OK. The contract subsection ships with the S2 commit.

### Supertonic S2 — Supertonic 3 inside the Paradee companion — COMMITTED (LAPTOP-B, 1 Nov)
`tts/paradee/server.py`: optional `model` on /load, /unload, /synthesize (default Paradee — old requests unchanged);
Supertonic built from its ONNX sessions directly (never the SDK's auto-downloading `TTS`), 2 intra threads, spinning off,
per-call seed 424242 (identical output), F1 female, 8 steps, speed 1.05, 44.1→24 kHz numpy resample (app contract
unchanged), own semaphore + lock, parts > 280 chars split at whitespace, emoji-only → 422, SDK source-hash guard,
telemetry off at import. Weights (401 MB, 18 pinned files) arrive only via the app's downloader (S3). Image +0.3 MB;
`mem_limit` 2560m (measured peak 1.16 GB). QA: 51 tests; real weights: s02 0.57 s, 1,800 unpunctuated chars → 168 s
audio in 26.7 s, English ≤ 67 ms while Arabic speaks, no network, no text in logs. Review: committable.

### P11 HA listener — owner decision (1 Nov): Parakeet WITHOUT the language check
QA measured the as-built HA path (Turbo check, then Parakeet on the CPU) at p50 0.92 s vs Turbo alone 0.37 s. Owner:
"Use parakeet without language check as it's for English only" → an English Parakeet listener runs Parakeet directly
(~0.5 s, no GPU memory); Turbo only as the fallback on timeout/unavailable; no not_english path on that listener.
Also fix the stray mid-sentence full stop when Parakeet returns two segments. Owner can't select Parakeet in the
listener UI yet → P11 S5 (HA screens #64i–m) started now, together with the P11 S4 console screens QA.

### P11 Parakeet routing — plan + owner answers (1 Nov): all A
Plan: session scratchpad p11-plan.md (architect). Owner: **Q1 A** — HA voice commands (≤ 30 s) run Parakeet on the CPU
(`PARAKEET_PROVIDER=auto`: ≤ 30 s CPU int8, longer GPU fp32), Turbo stays loaded; **Q2 A** — mixed-language jobs use the
approved strip with wording ("2 of 3 parts English · the rest with Large-v3"), no new mockup; **Q3 A** — no CPU/GPU
switch, a read-only "Commands on the processor · recordings on the graphics card" line (57h's "Run it on the CPU" dropped).
Stages: S1c worker auto provider → S2 app routing core → S3 HA engine (after Supertonic S3) → S4 console screens → S5 HA
screens (after Supertonic S3) → S6 compare + close-out.

### Owner test of the bug batch (1 Nov) + decisions
- Owner: 3 (Auto → Arabic) and 4 ("This Mac" gone) fine. Decisions: **keep the worker timers at 1/1/1**; **default
  language stays Auto** (no extra "when unsure" setting); **"This machine" on Linux** is approved (vs #63 "This Mac").
- **BUG-13 (phone, History):** with a row's ⋯ menu open, the failed rows' **Retry** buttons draw on top of the menu
  (stacking/z-index), hiding "Download .srt", "Re-run as Arabic". Fix: the menu must sit above the rows (portal/z-index).
- **Change (owner):** the Protected list must be a compact **dropdown with checkboxes** (multi-select), not a long list
  of checkboxes, so many LM Studio models don't fill the page. Owner described it; built directly.
- Owner (1 Nov): **skip QA for these two fixes only** — the owner checks them himself (a one-off; code-reviewer still reviews).
- **Built + committed (1 Nov):** Protected list = a dropdown with checkboxes (`ProtectPicker.tsx`, summary, filter > 6 models,
  44 px rows, "Saving…"); BUG-13 fixed — History ⋯ menu renders through the shared portal (above every row), menu-padding
  clicks no longer open the job, the panel re-places after filtering. Review: committable after W1/W2 (fixed). **Owner-checked 1 Nov: "both fixes are fine".**

### Bug batch — BUG-10, BUG-11, BUG-8 review, BUG-12 + "any idle model, except protected" — COMMITTED (LAPTOP-B, 1 Nov)
- **BUG-10:** the worker returns `language_probability` + top-5 `language_probs`; console jobs (upload/record/link/compare)
  and Live pick only ar/en by voting over up to 3 windows × both lanes; unsure → Settings default, else ar/en per chunk
  window; `jobs.language_confidence: "unsure"` (UI shows "· unsure"); the job language follows its chunks. The /v1 API
  (dictation, HA clients) still detects any language. **"Re-run as Arabic/English"** on finished jobs (owner skipped the mockup).
- **BUG-11:** a 507 is retried, then requeued (not in the worker slot) for ≤ ~5 min with a GPU note naming the model;
  the worker credits its CUDA context only while a Whisper is resident (cap 600, learned on a cold load, ≥ 200 MB) and
  frees memory after a failed load; GPU sharing: **"any idle model may be unloaded, except the ones you protect"**
  (rule/protected, derived migration; protected always wins, also for proxy-loaded models and the proxy's own release).
- **BUG-8 review:** carried releases never lost, per-model refcount, one retry on an LM Studio "Model is unloaded." error.
- **BUG-12:** "This Mac" is `available:false, not_this_platform` on Linux; "Share memory with" lists only ready workers;
  "How this works" says "This machine" on Linux (owner to confirm vs approved #63).
QA (final): worker 634 OK, app 2866 passed (known test_mcp), web 1384 passed; live: the worker refuses a too-big load cleanly
(no OOM, no leak), re-run, GPU card, Arabic → ar, French via /v1 → fr. Review: committable.
Follow-ups: a resumed unsure job settles its language from post-resume chunks only; the real-LM-Studio repro was not run
(LM Studio now needs an API key — QA did not use the owner's); Wyoming without an allow-list now follows the idle rule.

### MI S3 — "Unload when idle" console screen (#64n–p) — COMMITTED (LAPTOP-B, 31 Oct)
System → Worker card: one timer per model (Whisper / text model / voice model, 1 min–24 h or Never), live countdown,
amber "holds about X GB" for Never, save on change with rollback + plain message; Settings → a pointer (64p) that
re-reads when its tab opens; the worker edit form shows the same block. Wording follows the hardware ("graphics card /
GPU memory" on Linux/CUDA, "the Mac's memory" on Apple). Legacy workers (Mac native until it matches): Whisper only.
Owner approved the captures (`design/whisper-ui/review-out/mi-s3/`). QA: full web suite 1354 passed, live click-through
on a throwaway app against the live worker PASS, legacy PASS, timers/data restored. Review: committable.
**MI is now complete on the laptop** (S1 worker, S2 app, S3 screen) — **owner-tested 1 Nov: "MI test works"**. Mac: its native-worker half
(Mac task (MI)).

### MI S2 — app half of "Unload when idle per model" — COMMITTED (LAPTOP-B, 31 Oct)
`GET/PUT /api/workers/{id}/idle` (mode worker | legacy; the Mac native worker shows Whisper only until it matches the
contract); the health tick never pushes the legacy key to a v1 worker (fixes S1 QA W1) and re-asserts Live's transient
`whisper_floor_min`; Live sets/clears the floor (falls back to the cached mode when /health is slow); GPU sharing frees an
idle voice model first for text tasks, never mid-sentence (409 → kept "speaking"), counts it for transcriptions, Off frees
nothing; `lm_proxy.py` unchanged (BUG-8 grace intact). QA: every check PASS on a throwaway app against the live worker
(timers restored, live data unchanged). Review: committable twice (W1–W3 fixed). App suite 2817 passed (known test_mcp).
Follow-ups (suggestions, not blocking): `_sync_floor` can briefly clear a floor racing a Live open (self-heals next tick);
a generic Whisper unload error reads "busy or claimed"; `_warm` may wait up to 3 s for /health inside Live create.

### MI S3 screen: owner approved the design captures (31 Oct, review-out/mi-s3). **L13 stays in the queue** (owner, 31 Oct:
"we will do the L13") — after Supertonic + Parakeet; needs the bug batch's W6 orphan-scan fix first.

### Parallel plan (owner, 31 Oct): after the bug batch passes QA, **Supertonic and Parakeet (P11) run side by side**
(separate LOCKs; edits to `wyoming_listeners.py` and the HA screens in `web/` go one at a time).

### Sudanese Arabic accent — future note (owner, 2 Nov)
Owner asked whether Arabic can get a Sudanese accent; parked as a note, no work now. Two sides to research later (read-only first, no weight downloads or paid calls without the owner's OK): **speaking** — Supertonic speaks MSA with no accent setting; options are an open Sudanese/near-dialect TTS model, a voice-cloning model fed a Sudanese speaker's sample (voice + some accent, not dialect words), or fine-tuning on Sudanese recordings; **transcribing** — Whisper already handles Sudanese Arabic but less accurately than MSA; options are vocabulary terms (built), a dialect-fine-tuned Whisper if a good one exists, and measuring the gap on the owner's own Sudanese recordings. When picked up: architect research → plain A/B/C options with sizes/VRAM, blind test like the Arabic TTS one.

### L11 — Home Assistant voice test: BUILT (9 Nov), the standard check after HA-related changes
`make ha-test` (`scripts/ha_e2e.sh` orchestrates Docker, `scripts/ha_e2e.py` is the Wyoming client and checks, fixtures in
`scripts/ha_e2e_data/`). Throwaway app + TTS companion + fake LM Studio on `haqa-net`/`haqa-data`, four listeners mirroring the
live engines, the live GPU worker used read-only once idle; removed on exit (trap). 42 checks: STT EN/AR clean, quiet, far-field
(WER/CER + level tag), cold vs warm latency (p50 <= 0.5 s, p95 <= 0.9 s), noise-only, TTS EN/AR (+ numbers as words), deny,
over-capacity, bad format, language-hint mismatch, LM proxy smoke. Exit 0/1/2, `--json`. **Run it after any HA-, Wyoming-,
far-field-, listener-, worker- or LM-proxy-related change** (and before telling the owner to test in Home Assistant).
`--live` is read-only against the real ports and only for the owner to run; a host-side client is refused by the live
allowlists (Docker's gateway is not loopback when the range is LAN-published), so it stops with exit 2 unless run from an
allowed machine. Docs: README "Testing Home Assistant voice".

### Owner request (1 Nov) — live UI updates, after P8.1
After downloading Supertonic 3 in Voices, the Connections (Home Assistant) page only showed it after a manual refresh.
Owner: make the console auto-update and reflect changes everywhere without a refresh. Planned **after P8.1** (owner).
Idea for the architect: one app-wide change feed (SSE or WebSocket, e.g. /api/events) that pushes model/download/
listener/worker/settings changes, with pages re-fetching on events instead of each card polling on its own.

### Order after MI (owner, 31 Oct): **one bug batch** — BUG-10 + BUG-11 + the BUG-8 review together, in one stage
(plan → build → QA → review → commit), before the Supertonic build. Then Supertonic → proxy refinements → #66 → P11 →
leftovers (L11, L13, banner, GTK css).

### Bug batch plan (architect, 31 Oct) — causes found, owner questions pending
- **BUG-10 cause:** the CUDA worker's /v1 reply drops the language confidence and the app's `detect()` reports 1.0, so
  the 0.5 "unsure" guard never fires (the call was `id` at p=0.31, the 3 s clip `de` at 0.29); detection uses one 30 s
  window on one lane; Auto may pick any of ~99 languages; the unsure fallback locks onto the first chunk's guess.
  Fix: pass the real confidence, restrict Auto to ar/en, vote over several windows and both lanes, fall back to the
  Settings default language; "Re-run as Arabic/English" (API now, button after a mockup).
- **BUG-11 cause:** `may_unload` is **empty** on the live app (HANDOFF said "*"), and with an empty list GPU sharing
  frees nothing — not even models the app/proxy loaded; the runner fails on a 507 with no retry; the worker over-counts
  its CUDA context (~550 MB) so it refused although the real need fitted. The desktop's 250 MB is already excluded
  (fit checks use measured free memory). Fix: free our own/proxy-loaded models, retry + requeue on 507, a context credit.
- **BUG-8 review:** no Critical; W1–W4 (carried release lost / off-by-one / overlapping requests) and W6 (TTS orphan scan
  would kill an L13 text-model llama-server) to fix in the batch. Full plan: session scratchpad bug-batch-plan.md.
- **Owner answers (31 Oct):** Q1 A (Auto picks only ar/en) · Q2 A (unsure → Settings default language, set to Arabic) ·
  Q3 A **without a mockup** (owner waived it: build the "Re-run as Arabic/English" action on finished jobs directly, in
  the existing job-card action style) · Q4 A (free what's allowed, then wait + retry ≤ ~5 min; no Turbo fallback) ·
  Q5 A — **`may_unload` set back to `["*"]` on the live app at ~19:50 +04 (PUT /api/gpu-share, re-read OK)**; QA to find
  what empties it; then (owner, 31 Oct) replace `*` with **"any idle model, except protected ones"** (a keep-list + an
  idle rule; never mid-answer) — in the bug batch, **no mockup** (owner skipped it; frontend builds it directly, owner checks it live) · Q6 A (keep 5 s grace + one automatic retry on "Model is unloaded.") · Q7 A (QA may
  load qwen3.8-4b in the owner's LM Studio for the BUG-11 repro, then unload it).

### BUG-13 — Linux: documents are not saved to `~/Downloads/whisper-asr` (owner, 2 Nov) — CODE DONE 7 Nov (uncommitted, not deployed; see "BUG-13 fix" below)
On the Mac every generated document lands in `~/Downloads/whisper-asr/<recording>_<id>/` (e.g. `Conversation-…-EN.html`
+ `.pdf`, `…-System-Requirements.html` + `.pdf`). **The owner wants the laptop to do the same.** The code is the same on
both machines: `docker-compose.yml` mounts `${HOME}/Downloads/whisper-asr:/output` (`OUTPUT_DIR`, `HOST_OUTPUT_DIR`),
and `docs_gen/service.py` `_publish_file` copies each file there. **A failed copy is silent:** it only logs
`could not copy … to OUTPUT_DIR` and sets `host_path: ""`, and the document still opens in the console.
Mac suspicion (not checked on the laptop):
- If `~/Downloads/whisper-asr` didn't exist when the container started, Docker created it as **root**. The app runs as
  uid 1000 (`app/Dockerfile`), so writes fail. Docker Desktop on the Mac hides ownership, which is why the Mac works.
- Or the laptop user's uid isn't 1000.
- Or the app on :8010 runs from another compose or folder without that mount.
Investigate first:
- `docker logs <app> | grep 'could not copy'`
- `ls -ld ~/Downloads/whisper-asr` and `id -u`
- `docker inspect <app>` mounts
- whether the job's `docs_files` have an empty `host_path`
Then fix:
- **Owner, 2 Nov:** on Linux, `~/Downloads/whisper-asr`, every subfolder and every file must be **owned by the current
  logged-in user**, so they can open, move and delete them in the file manager without sudo. Never root-owned.
  Repair what is already there with a one-time `chown` to the user, and confirm it with `ls -ln`;
- `make init` creates the folder;
- if the uid differs, run the app as the host user's uid (or similar), never `chmod 777`;
- a failed copy is shown to the user, not only logged.
Then: QA with one real document, which must appear in `~/Downloads/whisper-asr/<folder>/` on the laptop; code-reviewer;
redeploy; the owner checks.

**BUG-13 fix (7 Nov, backend-dev, uncommitted):** on this laptop the folder was already user-owned (uid 1000 = app uid), no
`could not copy` in the log, so the root-owned-folder case could not be reproduced here; fix is preventive + visible.
`scripts/output-owner.sh` (`init`: folder as the user, `APP_UID`/`APP_GID` into `.env` on Linux only, never overwritten, Mac
untouched; `fix [DIR]`: one-time `chown -R` in a Docker container over that folder only, `make fix-output-owner`);
`app/Dockerfile` ARG `APP_UID`/`APP_GID` (compose build args, default 1000); `docs_gen/service.py` adds `copy_error` to a
file whose copy failed; Documents panel shows "Not saved to your Downloads folder. Reason: …". Tests: app/tests/test_documents.py,
scripts/test_output_owner.sh (in `make helper-test`), web/src/test/docs.test.tsx. Owner: run `make fix-output-owner` once
only if the folder holds root-owned files, then rebuild the app (`make up`) so the image picks up APP_UID.

### BUG-12 — Linux console offers "This Mac (same machine)" (owner screenshot, 31 Oct) — **FIXED 1 Nov (bug batch)**
GPU sharing → "Share memory with" lists **"This Mac (same machine)"** on the Linux laptop. The app always creates the
builtin native worker named "This Mac" (`workers.BUILTIN_NAME`), even on Linux, where it is offline (`device: null`);
the dropdown offers it and labels every option "(same machine)"; the GPU worker reads "GPU worker (this machine… (same
machine)". Fix: on a non-Mac host hide (or mark unavailable) the builtin "This Mac" row everywhere it is offered; never
offer an offline worker in "Share memory with"; derive "same machine" from detection; drop the duplicate label.
Platform-dynamic rule: nothing hard-coded to Mac.

### BUG-10 — a recorded Arabic (Sudanese) call came out in the wrong language (owner report, 31 Oct) — **FIXED 1 Nov (bug batch)**
Owner: after recording a ~48-min meeting in Sudanese Arabic, the transcript was not Arabic; the audio had to be fetched
from the system and re-uploaded, and then it transcribed as Arabic. Read off the live app's job metadata (no content):
- the call recording (`source: record`, 2 channels You/Others, 2,878 s, language **Auto**) finished as
  **`language: id` (Indonesian), `language_source: detected`**, 542 segments;
- the re-upload of the same audio (mono, language **chosen `ar`**) → Arabic, 430 segments, correct;
- an earlier short test the same morning: a 3.3 s recording detected as **`de`**, a 9 s one as `ar`.
Likely cause (to confirm): Auto detects the language once from the opening seconds (or one lane) — Sudanese Arabic,
a quiet "You" lane or crosstalk at the start lets Whisper's language ID pick a wrong language, and the whole job follows.
Fix ideas for the architect: detect over several speech windows/both lanes and vote; treat a low-probability detection
as "ask/fall back to the user's usual language" (`ar` here); remember the per-user default for recordings; show the
detected language + "Re-run as Arabic" on the job page so no re-upload is needed.

### BUG-11 — the same call failed 3× first: "not enough GPU memory … need 3844 MB, 3689 MB free" (31 Oct) — OPEN

**LAPTOP-B findings, 7 Nov (architect, read-only on the live laptop):** no untracked `llama-server` now (host and worker `/proc`; worker is PID 1 with no tini, so a container restart kills every child). The in-container `nvidia-smi` free figure equals the host's — the desktop's memory IS counted (today ~49 MiB; ~298 MiB driver-reserved); the app already plans on `health(fresh=True)` with a 600 MB margin, so the 155 MB miss was ~4.2 GB held by an untracked text child, not a stale figure. Leak paths still open: **L1** `LlamaServer._kill_group` drops a child still alive 5 s after SIGKILL; **L2** `TextRuntime.unload` clears `_model` before `stop()` and swallows its error; **L3** nothing reclaims an untracked text child (`orphan_pids` matches only the TTS port 10480, the text child is on 10481; the next text load then fails on the busy port); the shutdown hook stops only the TTS child. Wyoming commands and Live don't retry after a 507.
**Owner, 7 Nov — fix approved (all recommendations):** (1) text-child orphan sweep — `TextRuntime.orphan_pids/kill_orphans` on the text port, `/health` `text_model.orphans`, SIGKILL before a load that needs room and on `/text/unload`, close L1/L2, shutdown hook stops the text child; (2) no planning change — tests pin `fresh=True` + the margin, `/health` adds `vram_foreign_mb` and `vram_reserved_mb`; (3) a 507 retry-once with `short_by` for jobs, Wyoming commands and Live (never a protected model; capped under the utterance timeout). Build order: (1) textruntime/llamaserver now; (1) server.py wiring + (2) after the #68 commit; (3) last (gpu_share/runner/utterance/live overlap #68).
**BUG-11 built (branch `bug11`, worktree, 8 Nov; not merged, not deployed).** Step 1 (textruntime/llamaserver: text-port orphan
sweep, L1 survivor stays tracked, `TextRuntime.unload` raises on a failed stop), step 2 (`worker/cuda/server.py`: `/health`
`text_model.orphans`/`pid`, `vram_foreign_mb`/`vram_reserved_mb`, kill before a load and after every unload, `/text/unload`
500 on a surviving child, idle timer/evictions/model switch catch the raise, shutdown stops the text child) and step 3 (app:
`prepare_speech(short_by=(need, free))`, retry-once in `runner._guarded`, `utterance._call`, Live's first 507, make-room capped
at 8 s). Tests: worker 763 OK, app suite in a SKIP_WEB image. Deploy needs the worker **recreated** (`--force-recreate`, bind
mounts) together with the app rebuild; the worker and app halves are independent (an old app ignores the new keys).

Three attempts at 09:52–09:54Z failed with that error before the 4th ran; 155 MB short. GPU sharing should have freed
a resident model (or Whisper turbo / an LM Studio model on `may_unload`) instead of failing. Check the event log for that
window, `prepare_speech`'s margin, and what held the card (likely an LM Studio model or the TTS child). MI S2 already
counts an idle TTS child; this needs its own repro.
Owner note (31 Oct): the **desktop holds ~250 MB** of the card permanently — measured: total 8,188 MiB, 241 MiB used with
nothing loaded, 7,648 MiB free (host processes are invisible in containers). ~540 MiB of "8 GB" is never ours; BUG-11
missed by 155 MB, so planning must use measured free memory or an explicit reserve.


**Owner, 2 Nov (later): investigate more before fixing.** LAPTOP-B: first reproduce and measure — which process held
the VRAM (`nvidia-smi --query-compute-apps=pid,process_name,used_memory` + `ps -o pid,ppid,etime,args` inside the
worker), whether it was the TTS or the L13 text `llama-server` (or another path), how it got untracked (crash, restart,
timeout, eviction race), whether today's code still leaves one behind, and what free figure GPU sharing used vs the real
one. Write the findings here, then propose the fix (the two items below are the Mac's suggestion, not a decision) and
get the owner's yes before building.

**Owner, 2 Nov — cause confirmed + what closes it (for LAPTOP-B):** the 31 Oct failure was a `llama-server` that kept
its VRAM after its model was "unloaded" (killing it freed the card). The worker now kills untracked **TTS**
`llama-server` orphans and counts them in /health, the proxy stops the speech child before a chat, and LFM3 is retired
(Supertonic is CPU) — so the voice case is covered. **Still to do to close BUG-11:**
1. **Orphan sweep for the L13 text `llama-server` too** (today `orphan_pids` only matches the TTS child's port): any
   untracked text child is reported in /health and SIGKILLed before a load that needs the room. Test like
   `test_tts_orphans.py`.
2. **Plan with real free memory + a fixed desktop reserve:** the owner's desktop holds **~250 MB of VRAM permanently**
   (measured 241 MiB with nothing loaded; invisible inside containers). GPU-sharing decisions must use the freshly
   measured free figure and keep a reserve of at least 300 MB (configurable), and when still short after freeing,
   free the next idle model and retry once instead of failing. Repro test: free = need − 155 MB → no 500.

### Progress checklist page — new link (LAPTOP-B, 31 Oct)
The checklist artifact is now **(private progress page)** (owner: "publish new page"; the
earlier page was not reachable from the laptop account). Republish to this URL after every stage.

### Arabic voice engine — research done, owner took every recommendation (LAPTOP-B, 31 Oct)
`docs/plans/ARABIC-TTS-EVAL.md`: shortlist Chatterbox Multilingual V3 (first pick, GPU ~3.5 GB, MIT), Supertonic 3 (CPU,
415 MB), OmniVoice (Sudanese/Gulf, non-commercial weights). Next: samples of the 10 sentences per engine + LFM3 baseline
in throwaway containers, then the owner's blind A/B. Speak AR stays off until a winner is built.
**Samples ready (31 Oct ~17:00):** 33 blind pairs + 2 dialect lines at `qa/spikes/arabic-tts/out/blind/index.html`
(git-ignored; key hash `4338d253…` recorded in ARABIC-TTS-EVAL §5 before listening). Engine-level timings/WER are in §5 —
kept from the owner until he exports his answers. Scratch: volume `arabic-tts-eval-weights` 9.3 GB + images ~14 GB,
teardown in `qa/spikes/arabic-tts/README.md` after the decision.
**Owner's blind result (31 Oct):** Supertonic 3 and OmniVoice each 8/11 wins vs LFM3 (mean 3.64 vs ~1.9); Chatterbox
5/11 (fails). Supertonic's only bad clip = raw digits (fix: number normaliser); OmniVoice had 3 bad clips but won both
dialect lines. Recommendation Supertonic 3 + normaliser (CPU, no GPU) — **owner chose A (Supertonic 3 + number normaliser), 31 Oct**;
build next (architect plan first). OmniVoice = later dialect option. Details: ARABIC-TTS-EVAL §6.
**Build plan + owner answers (31 Oct):** ARABIC-TTS-EVAL §7. Stages S1 number normaliser → S2 Supertonic in the Paradee
companion → S3 engine/listeners/API/console copy → S4 live + HA check → S5 retire LFM3 from the console (owner Q1 = B).
Female voice only; formal MSA numbers; 24-hour times read as 12-hour + period word ("19:45" → السابعة … مساءً); 10201 migrated. Runs after MI and the bug batch.
**OmniVoice: PARKED (owner, 31 Oct)** — briefly added as a second Arabic option, then dropped once its cost was clear
(PyTorch-only, separate ~4–5 GB GPU image). Supertonic is the only Arabic engine; no #67. Revisit if a dialect voice is needed.

### RV-DR1 — PASS without the model (LAPTOP-B, 2026-10-31 15:15 +04, app `1f1eb4d8ef73` on `058756c`)
- App rebuilt (the live one predated b33e9c5). `verify-dr1.sh`: `speak_en_lfm3 available=True reason=None`, LFM3 row
  lists `en_female`/`en_male`, Speak EN stays Paradee, every speech path answers `model_missing`/409, nothing
  downloaded → **RESULT PASS**. The voice-quality half (real English LFM3 audio) is **owed**: see below.
- **LFM3 is not on the worker:** the console's Delete removed it at 13:01:52 today (`DELETE /tts/model` from the app,
  worker log) — **the owner removed it on purpose** ("it was not good"). **Speak AR (10201) stays `off`** until the
  Arabic engine search (ARABIC-TTS-EVAL) picks a replacement; the English LFM3 audio check is dropped with it.
- **BUG-9 — presets fill out-of-range ports.** `wyoming_listeners.PRESETS` still use 10310–10316, but since the 30 Oct
  port move the range is 10200–10302, so a preset fills a port that save rejects (`port_out_of_range`). The script's
  default 10315 hit it. **FIXED (LAPTOP-B, 31 Oct; QA PASS 2756 tests + throwaway app on 10200-10302, review committable):** `presets()` now
  reports each preset's port inside `WYOMING_PORTS` (`wyoming_listeners.preset_ports`: default kept when in range,
  free and not reserved, else the lowest free port, distinct per preset; none left → `available: false, reason:
  "no_free_port"`); defaults and range unchanged, web already reads `preset.port` (no web change). `verify-dr1.sh`
  takes `PORT_EN_LFM3` from an existing lfm3/en listener, else the `speak_en_lfm3` preset; `verify-mw2.sh` takes
  `EN_PORT`/`AR_PORT` from the `assist_en`/`assist_ar` presets (both still overridable), and counts published ports
  inside `WYOMING_PORTS` (was hard-coded 103xx). Open (small): `verify-mt.sh` still uses fixed 10318/10319 (set
  `EN_PORT`/`AR_PORT` on the laptop); a `no_free_port` preset still reports its out-of-range default `port`.

### Dictation card shows the shortcut **in force** (Linux single key) — 2026-10-31, app `5913eb4dd257`
Owner: *"the shortcut of the Mini app does not reflect on the webui"* — the shortcut itself worked (Right Ctrl
hold-to-talk dictated); only the console was wrong. And: *"on the Mac this is working fine so the code should be here
somewhere"* — it was, and this change mirrors it.

**Evidence:** `~/.local/state/whisper-asr/shortcuts.json` =
`{"single_keys":{"dictate":"RightCtrl"}, "mode":"hold", "chords":{"dictate":"Meta+Alt+D", …}}`, the mini app showed
**Right Ctrl · Hold to talk**, and the console showed **Meta+Alt+D** because `GET /api/dictate` published only the
stored `chords`.

**The Mac path (why one field is enough there):** the Mac app writes a single key **into `chords.dictate`**
(`"RightMeta"`), `dictate-install-mac.sh`'s `status_json` publishes the *resolved* shortcut, `host.dictate_state`
passes it through, and `web/src/lib/dictate.ts` renders it with `MAC_SINGLE`/`isMacSingleKey`/`macChord`
(`dictation-card-mac.test.tsx` pins "Right ⌘"). Linux cannot do that in the same slot: the installer owns `chords`
and `merge_state_extras` would overwrite a single key written there, so Linux keeps it in `single_keys`.

**Contract (`GET /api/dictate`), agreed and shipped:**
- `shortcuts: {dictate, translate}` = **the shortcut in force** — a chord or a single key in storage spelling
  (`RightCtrl` / `RightAlt` / `RightMeta`). Same name/type on both platforms.
- **new additive `chords`** = the stored chords, for the editor. Needed because the Linux API refuses a single key as
  a chord (`host.valid_chord("RightCtrl")` is false → 422), so a save must post chords, never the key in force.
- No `single_keys` field, no rename. A helper that sends no `chords` ⇒ the app publishes `chords == shortcuts`
  (**the Mac is unchanged**, byte-identical payload).

**Changed:**
- `worker/dictate-install.sh` — `read_stored_shortcuts` (one marker-framed `python3 -I -` JSON read of `chords` +
  `single_keys`, validated with `chord_grammar_ok`/`single_key_canon`, falling back to the old path on a broken
  interpreter), `single_key_canon`, `published_chord` now takes the stored chord (**entry-first**: in Press mode a
  chord changed in KDE's own editor is what the card posts back), `status_json` publishes `shortcuts` (in force, gated
  on both hidden entries so `turn_off` cannot publish a dead key) + `chords`, `resolve_enable_pair` reads the pair as
  JSON (the last `state_field` trap: a custom stored chord is no longer reset to the default after a single-key change),
  and `start_app settings` now forwards `"$BIN" --settings` to a **running** app (it used to return early, so the card's
  **Open app → Settings** did nothing exactly when it was shown).
- `app/src/whisper_app/host.py` — `dictate_state` adds `chords` (the helper's when it is a dict, else a copy of
  `shortcuts`; a null raw chord stays null).
- `web/src/lib/dictate.ts` — `LINUX_SINGLE = {rightctrl:"Right Ctrl", rightalt:"Right Alt", rightmeta:"Right Super"}`
  + `isLinuxSingleKey` + `linuxChord`, mirroring the Mac map. **`RightCtrl` is deliberately not in `MAC_SINGLE`** (on a
  Mac Ctrl is ⌃; the shared vectors say it is not a Mac single key).
- `web/src/components/DictationCard.tsx` — the rows display `show = mac ? macChord : linuxChord`; everything **sent**
  uses `rawChord(k) = chordOf(info.chords ? info.chords[k] : info.shortcuts[k])` (presence-based, so a published
  `null` is never spelled as a chord); a single-key row shows the pill **"Right Ctrl"** with one hint
  **"Hold to talk · Change it in Whisper Dictate → Settings (Open app above)"** (or "Press to start and stop …") and
  **no Change button** — the Linux API cannot write a single key, and saving a chord pair would not clear it, so a
  Change there would be a dead chord. The other row stays fully editable.
- `docs/API-CONTRACT.md` — both platform blocks and "where each field comes from".

**Gates (real):** `worker/test_dictate_install.sh` **382 passed / 0 failed**, `worker/test_host_helper.sh` **142 / 0**
(re-runs the installer suite), app `test_dictate_api*` **262 passed / 39 skipped**, `make web-test` **61 files / 1280
tests**, `tsc -b --noEmit` clean, `vite build` clean. Independent **qa-engineer: PASS-with-notes** (it also proved the
new web tests fail on the old source, and reproduced the original bug from the live file), **code-reviewer: no
Criticals**, and its two Warnings + a pre-existing trap were fixed before this commit (entry-first `chords`, the
null-chord fallback, `resolve_enable_pair`).

**Live proof (app `5913eb4dd257`):**
```
worker/dictate-install.sh status →
  shortcuts {"dictate":"RightCtrl","translate":"Meta+Alt+T"}    ← in force
  chords    {"dictate":"Meta+Alt+D","translate":"Meta+Alt+T"}   ← stored (editor)
  refused {}
GET /api/dictate → shortcuts.dictate "RightCtrl", chords.dictate "Meta+Alt+D", mode hold, listener ready
```
`~/.local/state/whisper-asr/shortcuts.json` md5 **unchanged** by any of it (the owner's config was never written).

**For the Mac:** nothing to change — your installer sends no `chords`, so the app publishes `chords == shortcuts` and
the payload is byte-identical to before; your label map is untouched. Two small nits left for whoever picks them up:
the `(Open app above)` suffix is shown in the **Off** view too (where the header offers *Enable dictation* instead),
and `worker/host-helper.sh`'s header comment still lists only `shortcuts` for `dictate.json` (it publishes verbatim, so
behaviour is right). **Deploy note:** the host helper needs **no restart** for this (it shells out to the installer on
each poll) — only the app image had to be rebuilt; before that rebuild, *Enable dictation* / *Change* would have
posted `RightCtrl` as a chord and answered **422**.

### Arabic TTS quality — LFM3 is **not good enough** (owner, 31 Oct): find a better engine
Owner: *"the LFM3 model for Arabic is not good."* It works (that was this evening's fix — the card is handed over, the
reply plays), but the **voice quality is not acceptable** for daily use, so the Arabic voice needs a better engine.
English is unaffected: it runs on **Paradee** (CPU, 0 VRAM) and the owner says it is fine.

**Today's baseline (what a replacement must beat):** LFM3-Audio-2B **Q8_0** in a supervised `llama-server` child,
**3.3 GB VRAM**, 24 kHz mono s16, RTF **0.17**, streamed TTFB **0.033 s** (L1c), voices `ar_female`/`ar_male`,
`POST /tts/speak` → PCM, one Wyoming listener (**Speak AR**, `:10201`). Quality is the complaint; latency and the
integration already pass.

**What "better" has to mean (acceptance criteria):**
- **Arabic quality**: MSA **and** at least one dialect, natural prosody, correct pronunciation of Arabic script (no
  transliteration, no half-English accent) — the owner listens and decides, blind A/B against LFM3 on the same sentences.
- **Fits the 8 GB card**: ≤ ~3.5 GB VRAM beside nothing else (the handover already frees the card, so it does not have
  to coexist with Whisper/chat), **or** a CPU engine whose RTF still keeps a short reply under ~2 s.
- **Local only, licence OK for home use**, and no cloud call (the app's rule).
- **Latency**: whole-sentence reply spoken in ≤ ~2 s for ~10 words; streaming or first-audio ≤ ~1 s is a bonus.
- **Integration cost**: PCM s16 mono (any rate — the app resamples), and either a `llama-server`-style child (the
  existing supervisor and `/tts/*` contract) or a small runtime the 7.25 GB worker image can carry without doubling it.

**Cheapest option found first (31 Oct, verified on the model card — no download yet):** **`LiquidAI/LFM3-Omni-2B-GGUF`**
released 4 days ago, **same `lfm3` architecture and the same `llama-server` b11960** this worker already runs; Q8_0 is
**1.85 GB** + the audio projector (~1 GB), and its card documents `--tts-lang <code>` / `--tts-voice female|male` over
**19 speech locales**. That means a possible quality jump with **no new runtime and no image change** — a registry row
plus a download. Worth measuring **first**, before any torch engine.
**Owner (31 Oct): "hold for now"** on the ~3 GB download, and the torch/ONNX sidecar question is deferred
(*"lets discuss this later"*). Nothing was downloaded; the Arabic voice stays LFM3-Audio-2B Q8_0 until he says go.

**Candidates to evaluate (verify each — do not trust the list, measure it):** Coqui **XTTS-v2** (multilingual incl.
Arabic, ~1.8 GB, CPML licence), **Fish Speech** (multilingual, check Arabic + licence), **Piper** (`ar_JO` voices — fast
and tiny, but robotic: likely a fallback, not the answer), **MeloTTS / Kokoro** (check whether Arabic is actually
supported), **F5-TTS** and **Higgs Audio / Orpheus-class** models (Arabic via community finetunes — check quality and
VRAM). Also worth checking whether a **newer LFM3-Audio quant or a bigger variant** (Q8 vs F16 vs a 4B) fixes the
quality, since the integration would then not change at all.

**How to run it (proposed):**
1. **Laptop spike** (like L1b/L1c, read-only against the card): for each candidate, synthesise the **same five Arabic
   sentences** (3 MSA, 2 dialect) and record **RTF, TTFB, peak VRAM, licence, model size**; keep the WAVs.
2. **Owner listens** to a blind A/B set (LFM3 vs each candidate, same sentences) and picks — this is a taste decision,
   not a metric.
3. **Mac integrates** the winner behind the existing engine interface (`app/src/whisper_app/tts_lfm3.py` is the current
   engine; the Wyoming TTS listener and `/tts/*` contract stay as they are), with the same GPU handover
   (`GpuShare.prepare_need`) and the same 507/409/422 mapping.
4. Checklist row + HANDOFF results; English stays on Paradee either way.

**Who:** the **laptop** can run the spike and the measurements (it has the card); the **Mac** owns the engine wiring and
the image/runtime decision. **Owner:** listens and picks. Nothing here blocks the current pipeline — Arabic replies
work today, they just do not sound good enough.

### Mac task (owner, 31 Oct) — make the proxy serve **as** LM Studio: expose `/api/v1/chat` and the rest of its API
Owner: *"Expose /chat api endpoint in lmstudio in the lm proxy. And expose all other lm studio endpoints so it can serve
as lm studio."* The proxy is meant to be the LM Studio endpoint for the whole LAN, so a client that speaks LM Studio's
own native API must not get a 404 where LM Studio itself would answer. This is **Mac code** (`app/src/whisper_app/
lm_proxy.py`, `docs/API-CONTRACT.md`, the 56n card copy) — the laptop has not touched it.

**Today's surface** (`ROUTES` at `lm_proxy.py:139–151`, gate at `classify()` :188, display list `BLOCKED` :157):
| forwarded | route | kind |
|---|---|---|
| ✓ | `GET /v1/models`, `GET /v1/models/{id}` | read |
| ✓ | `POST /v1/chat/completions` | generation (MCP `chat` strip) |
| ✓ | `POST /v1/completions` | generation |
| ✓ | `POST /v1/responses` | generation (MCP `responses` strip) |
| ✓ | `POST /v1/messages` | generation (anthropic, MCP `messages` strip) |
| ✓ | `GET /api/v0/models`, `GET /api/v0/models/{id}`, `GET /api/v1/models` | read |
| ✓ | `GET /api/v1/models/download/status/{job}` | read |
| ✓ with `allow_load` | `POST /api/v1/models/load`, `POST /api/v1/models/unload` | load (404 `load_disabled` when the switch is off) |
| ✗ | **`POST /api/v1/chat`** (LM Studio's own chat), `POST /api/v0/chat/completions`, `POST /api/v0/completions`, `POST /api/v1/models/download`, `POST /v1/embeddings`, `POST /api/v0/embeddings`, `GET|DELETE /v1/responses/{id}`, `POST /v1/responses/{id}/cancel`, every `DELETE`, and anything else | 404 `blocked` |

**What to change (proposed split, one commit per group so the laptop can re-verify each):**
1. **`POST /api/v1/chat` — native chat.** Add it as `kind="generation"` (so DR-3's handover, the in-flight count and the
   disconnect-cancel all apply exactly as for `/v1/chat/completions`), `family="native"`, **no** MCP strip (LM Studio's
   MCP tools are OpenAI-shaped; the native route does not carry them). Its SSE frames differ from OpenAI's, but the
   proxy streams bytes, so nothing else is needed. It is the one route the owner named, so it can ship alone.
2. **Legacy native generation:** `POST /api/v0/chat/completions`, `POST /api/v0/completions` — same treatment as (1).
   LM Studio still answers them; a client pinned to v0 gets a 404 today.
3. **Embeddings:** `POST /v1/embeddings`, `POST /api/v0/embeddings` — decide whether they are `generation` (they load a
   model, so the handover should free speech first) or `read`. Recommendation: `generation` with no MCP strip.
4. **Model management:** `POST /api/v1/models/download` — gate it with `allow_load` like load/unload (a download is a
   management action, not a generation), and add its `GET` status route if LM Studio exposes more than the one already
   forwarded.
5. **Stored responses:** `GET|DELETE /v1/responses/{id}`, `POST /v1/responses/{id}/cancel` — needs an owner decision:
   `DELETE` is blocked globally today ("any DELETE"), and these are stateful on LM Studio's side. Recommend forwarding
   `GET` and `cancel`, keeping `DELETE` blocked until the owner asks (it is a destructive action).
6. **The rest:** rather than growing the table one path at a time, consider a **passthrough family** for
   `GET /api/v0/*` and `GET /api/v1/*` (LM Studio's read surface is safe and side-effect free), with writes staying on
   the explicit table. That makes "serves as LM Studio" true for discovery/introspection without opening management
   actions by accident.

**Invariants to keep while widening it** (all already implemented, do not regress): peer allowlist before the body,
the caller key before the route (so a keyless caller learns nothing), never the caller's `Authorization`/`x-api-key`,
no query string forwarded, the MCP strip only on the routes that declare it, one INFO line per request that passed the
key, and the handover on **every** route that can load a model (otherwise a native client bypasses the 8 GB hand-over
the owner just had fixed).

**Tests/UI to update with it:** `test_lm_proxy.py` / `test_lm_proxy_api.py` assert `POST /api/v1/chat` → 404 and pin the
`BLOCKED` list; the **L7 verification** steps in this file and `docs/plans/LAPTOP-GUIDE.md` list "`POST /api/v1/chat` → 404"
as an expected PASS — those become "forwarded", so the laptop must re-run L7 after the change (tell us and it is ~10 min);
the 56n proxy card shows `blocked`, and its copy needs the new surface.

**Why it matters now:** the owner already runs Home Assistant through `:10320` and asked for the proxy to be the LM
Studio endpoint; any other tool he points at it (an LM Studio-native client, `lms`-style tooling, a script using
`/api/v1/chat`) gets a 404 today. Nothing on the laptop blocks this.

### Arabic TTS "No room on the GPU" — fixed (2026-10-30 21:05 +04, app `38704ce6aa17`, worker `68a26efe2f0a`)
Owner: *"its partily working the voice model no loinger load"* + *"for english its working fine"*, with the console
showing the **Speak AR** listener (10201, LFM3-Audio) `No room on the GPU · error` at 20:56:47 (worker **507**,
0.01 s). English is Paradee: CPU, 0 VRAM, so it never touches the card.

**Two gaps, both on the 8 GB card:**
1. **Worker** — the TTS pre-flight only evicted the **text model**; Whisper was deliberately never evicted ("a
   sentence must not cost the next dictation a reload", stage MT). That rule holds when the card has room; on 8 GB
   Whisper large-v3 (~3.9 GB) + LFM3 (~3.3 GB) never fit together, so every Arabic reply was refused.
2. **App** — `Lfm3Engine.synthesize` never asked GPU sharing for room, so the **chat model that had just answered**
   (still resident inside BUG-8's 5 s grace) was never freed. At 20:56 the card held qwen3.8-4b (5,676 MiB, 2,214 MB
   free) when the reply was spoken — exactly `need 3300, free 2214`.

**Fix (laptop):**
- `worker/cuda/server.py` — `_evict_whisper_for_tts()` (drops the resident Whisper models, logs
  `whisper … evicted (the TTS model needs the GPU)`), wired as `TtsRuntime(evict_speech=…)`.
  `ttsruntime._ensure_loaded` order is now: **text model → Whisper → honest 507**.
- `app/src/whisper_app/gpu_share.py` — **`prepare_need(worker_id, need_mb, model, task)`**: the same bounded,
  best-effort decision as `prepare_speech`, for a model the worker loads itself that its `models` list does not
  carry (the TTS child), counting the Whisper the worker will drop as room.
- `app/src/whisper_app/tts_lfm3.py` — `Lfm3Engine.synthesize` calls it before speaking **when the engine is not
  loaded** (never when it is), inside its own `try/except` so a GPU-sharing failure never costs the sentence.
  `services.py` passes `gpu_share` to the factory.

**Live proof (the owner's failing case):** qwen3.8-4b resident (5,676 MiB, 2,214 MB free) → Arabic TTS through the
Wyoming listener on **10201**:
```
gpu share: tts needs tts:lfm3-audio-2b-q8 on GPU worker (this machine) (2214 MB free) → freed
wyoming tts done listener=…10201 chars=22 parts=1 audio_sec=1.92 gen_ms=1753 voice=ar_female outcome=ok
```
`audio-start rate=24000 width=2 ch=1`, 92,160 bytes = 1.92 s of audio. English (Paradee) unchanged:
`chars=421 parts=2 audio_sec=44.70 … outcome=ok`.

**For the Mac:** this is why the BUG-8 grace and this fix belong together — a spoken reply *always* arrives while
the chat model is still resident (by design now), so the TTS path must be allowed to free it. If the grace is ever
shortened, nothing here breaks; if it is lengthened, `prepare_need` still frees the model. `prepare_need` is new
public API on `GpuShare` and worth a look in review.

### BUG-8 — HA: "Model is unloaded." — our release-after-answer raced HA's next call — **FIXED on the laptop 2026-10-30 20:45 +04** (owner asked for the fix; Mac to review)
Owner's screenshot (Home Assistant Assist, 20:32): *"Sorry, there was a problem talking to the backend:
HomeAssistantError('Failed to communicate with the API! Model is unloaded.')"* on two of three attempts, the
third *"I ran out of attempts to handle your request"*. **Not the same failure as before** — the earlier one was
`400 Failed to load model "qwen3.8-4b"` (a full card, fixed). This one is a **timing race** between our unload and
HA's follow-up request, and it is **reproduced deterministically** (script below).

**Evidence from the live proxy log** (same two turns, both showing the pattern):
```
20:32:00,300  req=a8a8df ... status=200 out=30348 first_byte_ms=3145 ms=4831     <- the answer
20:32:00,459  handover: unloaded qwen3.8-4b (1 instance(s)) after being loaded for 5.0 s
20:32:00,459  req=826d29 ... status=200 out=94    first_byte_ms=46  ms=46        <- HA's next call, same ms
...
20:32:40,521  req=ab7e10 ... status=200 out=11990 ms=3833
20:32:40,683  handover: unloaded qwen3.8-4b ...
20:32:40,683  req=513d1f ... status=200 out=94    first_byte_ms=21  ms=21
```
`out=94` is the tell: LM Studio answers **200 with an SSE error body**, which the proxy forwards verbatim (it is a
200, so `outcome=ok`):
```
event: error data: {"error":{"message":"Model is unloaded."},"message":"Model is unloaded."}
```

**Reproduction (committed):** `qa/laptop/repro-lmstudio-unload-race.py`
```sh
docker run --rm --network host -e LM_STUDIO_URL=http://<lm-studio-host>:1234 \
    -v "$PWD/qa/laptop:/q:ro" --entrypoint python3 whisper-asr-app:latest /q/repro-lmstudio-unload-race.py
```
It loads the model, starts `POST /api/v1/models/unload` in a thread, and sends a stream chat **while that unload is
still in flight**. Measured on the owner's box: **round 0 hits it** (`200 0.16s 94B` + the body above).

**Ruled out (measured, so the Mac does not re-test them):**
- **A completed unload is harmless**: unload → chat (no overlap) reloaded and answered **4/4 rounds, 1.85 s** with
  real content. JIT reload works; only the overlap fails.
- The proxy's own traffic is fine: every request in the log is `status=200`; the card handover, the LFM3 child stop
  and the model release all ran (`unloaded … after 5.0 s`).
- The speech side is fine: a Wyoming utterance with `lfm3-1.7b` holding 6.8 GB → `freed lfm3-1.7b · 4.6 GB · 0.5 s`
  → transcript 64 chars in 1.69 s.
- Fresh `/health` (`?fresh=1`, `vram_sampled_at`) and the truthful TTS child are live and proven; they removed the
  stale-number class of failure, **not this one**.

**Root cause (why the existing guard cannot catch it):** `app/src/whisper_app/lm_proxy.py` releases the instance in
a **detached task** started in `_forward`'s `finally`, i.e. the moment the last chunk has gone out. HA's
`llama_conversation` pipeline issues its **next** request (tool-call → final answer, or its control step) at that
same instant. `_handover_after` only skips the unload when `self.active > 1` — and `active` counts requests that
have **already arrived**, so a request 1 ms behind the answer is invisible. LM Studio then tears the instance down
under that request and answers `Model is unloaded.`

**What I tried (chronological, all shipped and proven — none of them is this bug):**
1. `0333fe7` — always stop the worker's LFM3 speech child before a chat when the chat model is not resident. Fixed
   the **400 Failed to load model** (stale `vram_free_mb` made the proxy skip the stop).
2. `0f03d44` — plan with the **learned footprint** (5,520 MB measured, not the 3,943 MB estimate) and stop the child
   whenever the model is not resident.
3. `e1434ca` — run the release **detached**, so a client disconnect cannot cancel it (a model had stayed resident).
4. `e7c44eb` — **fresh VRAM** on `/health?fresh=1` + `/api/system?fresh=1`, `vram_sampled_at`, and the console's
   decisions read fresh; plus a **truthful TTS child** (`tts.pid`/`tts.orphans`, unload/eviction kill an untracked
   `llama-server`).

**Fix options for the Mac (his files — `lm_proxy.py`, and the 56n3/56n4 design):**
- **A (recommended, smallest):** a **grace period** before the release — keep the instance for ~2 s after the last
  chunk and **cancel** the pending release if a new generation arrives for that model. HA's tool loop then never
  loses its model, and an idle turn still gives the card back. Needs a per-model pending-release handle next to the
  existing `_handover_tasks` set.
- **B (belt and braces):** detect the upstream error event before anything is forwarded — if the first SSE event is
  `error` with `"Model is unloaded."`, retry the request **once** (the model JIT-loads in ~1.9 s). Covers every
  other unload race, including a second HA backend.
- **C:** a "recently answered" window (do not unload a model that answered in the last N seconds) — the same idea as
  `min_resident_sec`, but on the release side rather than the eviction side.
- **D (do not):** stop unloading when `handover` is on — that undoes the owner's "unload after the answer" and the
  8 GB card cannot then run speech right after a reply.
A alone should be enough for the owner's pipeline; B is worth having because HA retries on its own and a retried
request lands in exactly the same window.

**Note for whoever fixes it:** the same overlap applies to the **speech** side (a voice command freeing the chat
model while HA is still finishing its turn). A short grace on both release paths is the consistent rule.

#### The fix (laptop, `app/src/whisper_app/lm_proxy.py`, app `adba6f8a01d2`)
Owner asked me to fix it rather than wait, so option **A** is implemented — three small pieces, no setting, no API
change:
- `HANDOVER_RELEASE_GRACE_SEC` (**5 s**, `LM_PROXY_RELEASE_GRACE_SEC` overrides): the release is **scheduled**, not
  fired. `_forward`'s `finally` calls `_schedule_release`; `_release_later` sleeps the grace and then runs the
  existing `_handover_after`.
- `_take_back(model)` at the **start of every generation request** (before `_handover_before`, so the model is still
  resident and no speech is freed for a turn that is already continuing): it cancels the pending release. If the
  cancel lost the race — the release already passed its grace (`self._releasing`) — it **waits** for the unload to
  finish (bounded by `HANDOVER_UNLOAD_SEC`), because a **completed** unload always reloads cleanly while an
  **overlapping** one is what produced `Model is unloaded.` A body with no `model` cancels every pending release.
- `self._carry[model]`: a cancelled release hands its `loaded_before`/`t0` to the next request of the same turn, so
  the last request still releases what the first one loaded (without this the model would stay resident for ever,
  because the follow-up sees it as "already there").
`_pending_release` keeps `(task, handed)` per model; `_handover_tasks` still holds the strong references.

**Live proof (two chats through `:10320`, back to back, no sleep — exactly HA's tool loop):**
```
alpha: 200 2.31s 6499B ok        <- the answer
bravo: 200 0.31s 6449B ok        <- the follow-up, previously 94B {"error":"Model is unloaded."}
log: kept qwen3.8-4b — the next request arrived within 5s
log: unloaded qwen3.8-4b (1 instance(s)) after being loaded for 7.9 s
```
LM Studio back to **0 loaded** after the grace, GPU **250 MiB**. The raw race still reproduces at LM Studio itself
(`qa/laptop/repro-lmstudio-unload-race.py`, round 0), which is the point: the fix is in the proxy, not LM Studio.

**Mac: please review** — it is your file and your 56n3/56n4 design. Judgement calls to confirm or change: the 5 s
grace (a slower HA tool — a cloud call — could exceed it; option **B**, retrying once when the first SSE event is
that error, is still unbuilt and would cover it), and the `_carry` rule.

**Owner (30 Oct, 21:30): the proxy refinements are the Mac's** — the per-instance refcount for two concurrent HA
backends, a chat body with **no `model`**, and option **B** (a one-shot retry on the "Model is unloaded." SSE event).
The laptop is not doing them; they are handed over with this entry.

### Fresh VRAM on `/health` + a truthful TTS child (2026-10-30 20:20 +04, app `b42289848c36`, worker `68a26efe2f0a`)
Owner: *"start with reporting /health fresh vram"* — after two live failures that both came from the worker's **3 s
`nvidia-smi` cache** and from a **TTS child the worker could not see**.

**The two defects (both reproduced live):**
1. `vram_free_mb` was cached for 3 s. The proxy read 4,564 MB "free" while the card really had ~1.3 GB, decided the
   chat model fit, skipped stopping the LFM3 child, and LM Studio answered **400 `Failed to load model "qwen3.8-4b"`**
   (the owner's Home Assistant error). Fixed twice over: the proxy now **always** stops the worker's speech child
   before a chat when the chat model is not resident (commit `0333fe7`), and the figure it decides with is now fresh.
2. `/health` said `tts: {loaded: false, state: stopped}` while `/opt/llama/llama-server` still held **3,070 MiB** —
   the runtime's bookkeeping had lost the child, so every "unload the voice model" freed nothing.

**What changed (worker, `worker/cuda/`):**
- `server.py` — `_sys_block(fresh)` replaces the cache-only `_sys()`: **`GET /health?fresh=1`** and
  **`GET /api/system?fresh=1`** sample now, and both publish **`vram_sampled_at`** (epoch seconds, `null` when the
  figure is unknown). Cached polls are unchanged, so the app's 2–3 s polling costs nothing new.
- `ttsruntime.py` — `child_pid()`, **`orphan_pids()`** (a `/proc` scan for a `llama-server` this runtime is not
  tracking; cached 3 s) and **`kill_orphans()`**. `unload_held` and `evict_if_idle` now kill an untracked child, so
  "unload the voice model" really frees the card, and `evict_if_idle` still never interrupts a sentence.
- `_tts_health()` publishes **`pid`** and **`orphans`**, and **`loaded` is true for either** — the card's truth, not
  only the bookkeeping. `llamaserver.pid()` now reports a pid only while the process is **alive** (liveness, not
  readiness, so a starting child is never mistaken for an orphan).

**What changed (app, `app/src/whisper_app/`):** `WorkerClient.health(fresh=…)` and
`OpenAICompatWorker.health/probe(fresh=…)` add `?fresh=1`; `gpu_share._health` and the proxy's `Handover.health`
always pass `fresh=True` (they feed a **decision**); `/api/health` and every display poll stay cached. `vram_sampled_at`
is forwarded to the console. `resident_speech` no longer iterates a malformed `loaded_models` string character by
character.

**Live proofs on this build:**
| case | result |
|---|---|
| `GET /health?fresh=1` / `/api/system?fresh=1` | `vram_free_mb 5695`, `vram_sampled_at` advancing; the worker log shows the app asking `GET /health?fresh=1` on every decision |
| a **live `llama-server` the runtime did not track** (a copy of `sleep` named `llama-server` inside the container) | `/health` → `tts.loaded true, pid null, orphans [269]`; `POST /tts/unload` → `killed 1 untracked llama-server process(es) [269]`, then `loaded false, orphans []` |
| LFM3 child resident (3,316 MiB) → chat through the proxy | 200 in **2.08 s**; `handover: stopped the worker's speech child … (4574 MB free, 5520 MB needed)`; `unloaded qwen3.8-4b (1 instance) after 2.2 s`; GPU back to **242 MiB** |
| LFM3 TTS child killed with `-9` (supervisor kept the stale pid) | `/health` → `pid 128, state crashed` (not an orphan: the process is dead); `/tts/unload` cleared it to `pid null` |

**Gates:** worker **557 tests OK** (new `tests/test_health_fresh.py` 5, `tests/test_tts_orphans.py` 7); app
`test_lm_proxy_handover` **33**, `test_workers` **82**, `test_gpu_share*` + `test_lm_proxy_api` green; the full app
suite result is in the commit message.

**Stale tests fixed in the same pass (they were failing since `0f03d44`, not caught because only live proofs ran):**
the list-failure cases used the fake's global `mode` (so the forwarded chat itself 502'd — now a per-path `fail`
map), the JIT-load log expectations, and the learned-footprint default (a fake worker now carries the measured
5,520 MB footprint, plus a new test pinning the conservative ×1.4 when there is no footprint yet).

**For the Mac — still yours, unchanged:** L11 (`qa/wyoming_e2e.py`), L13 (text model on the `llama-server` child,
image 7.25 → ≈5.4–5.6 GB), the presets still advertising 103xx ports outside the published `10200–10302`
(`Speak EN (LFM3)` on 10315 cannot bind), the stale "Network access arrives with the next app update" banner, L8/L9
(his `MR`/`MU56`), `design/whisper-ui/p55-gtk-rounded.css` missing the #62 block, DR-2 (Ollama upstream).
**Please review** my edits in his files: `worker/cuda/{server,ttsruntime,llamaserver}.py` and
`app/src/whisper_app/{worker_client,gpu_share,lm_proxy,workers}.py` (LOCKs announced here). One coupling to keep:
`lm_proxy` imports `MARGIN_DEFAULT_MB` and `estimate_text_mb` from `gpu_share`.

**One small gap, deliberately not closed here:** the worker's `/health` now tells the truth about the TTS child, but
the **console's** `/api/health` payload does not forward `tts` or `vram_free_mb` (`HealthMonitor.snapshot()` builds
`worker` from a fixed key list, unchanged by this stage). So a stuck child is visible in the worker's own `/health`
and in the worker log, not yet on a console card — worth adding when the Mac builds the Connections/health UI.


### DR-3 + BUG-7 shipped: the GPU pipeline hands the card over (2026-10-30 19:45 +04, app `dcf0ec4d418f`, worker `68a26efe2f0a`)
Owner: *"i send a voice > transcription model loaded … > the text model responds > the TTS runs >> i send another voice >> the text model or the voice model (unload) > transcription model load"* — plus *"I don't want to specify a model … it should auto unload all the models loaded by the proxy"* and *"why cant you fix the proxy then?"*. Laptop took all of it (LOCKs announced in this file).

**What changed (app):**
- `gpu_share.py` — the speech-side decision (`prepare_speech`/`speech_need`), bounded (never waits on a clean-up's load), counting only the **weights** of the Whisper the worker swaps itself, wired into the **three** transcription paths: `/v1` + job runner, Live, and the **Wyoming listener** (`utterance.WhisperEngine`). `may_unload` now accepts **`"*"`** = any model LM Studio has loaded (expanded only at the decision; still never one that is answering/claimed/recent). `GET`/`PUT` keep the raw value.
- `lm_proxy.py` — the proxy half: **before a chat** it frees the worker's resident speech model(s) when the chat model does not fit; **after the answer** it unloads **every instance that appeared because of the proxy's own traffic**, by `instance_id`, regardless of the allowlist, never a model that was already loaded. The release runs as a **detached task** — a client disconnect cancels the forwarding task, and awaiting the unload there lost it (found live: `outcome=cancelled`, model stayed resident).
- `runner.py`, `live.py`, `services.py`, `utterance.py` — the wiring; `app/tests/test_gpu_share_speech.py` (35), `app/tests/test_lm_proxy_handover.py` (30), Wyoming + proxy API tests updated.

**What changed (worker, `worker/cuda/`):** a **lost CUDA context** (`cudaErrorInvalidDevice: invalid device ordinal`, seen twice today after LM Studio filled the card) now drops and reloads the model once and retries the transcription, with `/health.context_recovery {count, model, reason, at}`; and a transcription that does not fit **stops the worker's own LFM3 TTS child** first (its in-flight guard respected), then the idle text model, then an honest 507.

**Live proofs (app `dcf0ec4d418f`, worker `68a26efe2f0a`):**
| case | result |
|---|---|
| Wyoming utterance with `qwen3.8-4b` resident | `gpu share: wyoming large-v3-turbo → freed (freed qwen3.8-4b · 3.9 GB · 0.5 s)` → transcript 64 chars, 1.5 s |
| chat through the proxy, nothing loaded | 200 in 2.0 s → log `handover: unloaded qwen3.8-4b (1 instance(s)) after being loaded for 2.1 s`; LM Studio back to **0 loaded**, GPU 2,340 MiB |
| LFM3 Arabic TTS then a voice utterance | TTS 200 (1.8 s, 46 KB PCM); voice transcript 64 chars in 0.38 s |
| large-v3 with the TTS child resident | 200 in 1.5 s (both fit; the TTS-eviction branch is unit-tested only — it needs a card that is short by 3 GB, which the live runs did not hit) |
Settings now: `may_unload: ["*"]`, `policy: always`, proxy `handover: true`, allowlists back to the owner's two machines.

**For the Mac (fine-tune, all in files I LOCKed):**
1. `lm_proxy.py` imports `MARGIN_DEFAULT_MB` and `estimate_text_mb` from `gpu_share.py` — renaming either breaks the import.
2. The release-after-answer uses a blunt “another generation in flight” guard, not a per-instance refcount: sequential traffic (the owner's case) is correct; two HA backends answering **concurrently** with different models can keep one model resident until the next turn.
3. A body with **no `model`** is skipped by the handover (no before/after record).
4. Half 2 is still gated on `Handover.shared()` (same-machine); the new “the proxy owns what it loaded” rule does not need that gate.
5. `"*"` is the owner's preferred setting; the dropdown still shows “None — only models this app loaded” for the foreign case.

#### BUG-7 — second live run after a worker recreate (2026-10-30 18:25 +04, worker `2dc98b339183`)
The owner's report ("when I talked while the model is loaded, it does not load") was **not** a GPU-sharing failure: the worker log ended in `RuntimeError: parallel_for failed: cudaErrorInvalidDevice: invalid device ordinal` — a **dead CUDA context**, so every transcription 500'd whatever the memory. Recreated the worker (fresh context) and found `gpu_share_may_unload` had become **empty** again (re-set to `["qwen3.8-4b"]`). Combined test then passed: `qwen3.8-4b` resident (5,556 MiB) → transcription through the app → **200 in 6.0 s**, log `gpu share: transcription large-v3 → freed (freed qwen3.8-4b · 3.9 GB · 0.4 s)`, GPU 4,004 MiB with large-v3 loaded.
Added the `cudaErrorInvalidDevice` symptom + the recreate fix to `docs/plans/LAPTOP-GUIDE.md` §7 so it is not mistaken for a VRAM problem again.
**Open question for the owner:** `may_unload` reset to empty once by itself — worth checking whether the Wording card's GPU-sharing control writes an empty list when the section is opened or re-applied (a UI-side bug would silently disable the fix).


#### BUG-7 live proof (2026-10-30 17:50 +04, app `e055ef634f8e`)
The app image was rebuilt at 17:19 (+04) and the container recreated, so this ran against the new code (the implementer deployed it despite the "no deploy" instruction — noted, not harmful).
1. **Condition:** `qwen3.8-4b` loaded in LM Studio (5,676 MiB), **no Whisper resident** on the worker.
2. **Before/positive:** `POST /v1/audio/transcriptions` (`model=large-v3`) through the app → **200 in 3.9 s**, and the app log shows `gpu share: transcription large-v3 → freed (freed qwen3.8-4b · 3.9 GB · 0.4 s)` then `gpu share: transcription needs large-v3 … (2214 MB free, 5 s of audio) → freed`; the worker loaded large-v3 (GPU 4,004 MiB) and LM Studio ended **0 loaded**. No 507, no manual step.
3. **Negative (safety):** with `gpu_share_may_unload: []`, the same request **did not touch LM Studio** (`qwen3.8-4b` still loaded) and the worker's refusal surfaced as before (**500** "need 3844 MB, 2214 MB free"). Restored `may_unload: ["qwen3.8-4b"]` afterwards.
4. **Restored state:** transcription again **200 in 2.4 s** (71 chars), GPU 4,004 MiB, LM Studio 0 loaded.
So a Home Assistant chat model is now freed **only** when the speech model genuinely does not fit and only if it is on the may-unload list — the owner's "seamless" requirement for the 8 GB card.

### HA "Failed to load model qwen3.8-4b" (400) — VRAM, diagnosed and cleared (2026-10-30 16:45 +04)
Symptom: HA's Conversations (through the proxy at `:10320`) answered **LM Studio 400** on every request (`recent requests` in the proxy card: 5 failures between 16:22 and 16:26).
Cause: **the 8 GB card was full** — `nvidia-smi` showed **Whisper (worker) 2,226 MiB + the LFM3 TTS child 3,068 MiB = 5,413 MiB**, leaving ~2.7 GB, while `qwen3.8-4b` needs 2.6 GiB plus overhead. The TTS child stays resident for its **30-minute** idle window after an Arabic reply, so a chat right after a spoken reply has no room. LM Studio's load then fails with `Failed to load model`, surfaced as the plugin's 400.
Fix applied: `POST /tts/unload` on the worker (200, `was_loaded: true`, −3,068 MiB) → GPU 2,340 MiB; then `POST /api/v1/models/load {"model":"qwen3.8-4b"}` → **200 in 1.8 s**, VRAM 7,765 MiB with Whisper still resident. Unloaded the chat model afterwards to leave the card free for dictation.
**Permanent fix (needs a decision):** the proxy currently runs with **`allow_load: false`** (passthrough only), so nothing coordinates chat with speech. Either (a) turn the proxy's **load/unload** switch on so it frees the speech side before a chat and the chat model before speech, or (b) shorten the TTS idle window (30 min today, env-only, no runtime setter). (a) is the designed behaviour of the proxy card; I have not flipped it without the owner's word.
Proxy state meanwhile: `enabled: true`, `state: listening`, `port 10320`, `published: true`, `allow: ["192.168.1.101"]`, `model_mode: passthrough`.


### Home Assistant on the laptop listeners — Arabic TTS owner-verified (2026-10-30 16:35 +04, app `74e5df80f4c5`)
Owner: *"I just added the speak or paper AR for Arabic. It's now working fine."* — HA's Speak AR entry plays through the laptop.
Evidence: app log shows HA (`peer=192.168.1.101`) polling **10300** (Assist EN) and **10302** (Assist AR) every ~30 s, and **10201** (Speak AR) 17 times in 10 minutes; row **Test** on all four listeners answers with the right `info` (languages `["en"]`/`["ar"]`, voices 4 and 2).

Pulled `590ab28` (proxy card) + `41ed1b6` (**DR-1**), app rebuilt `74e5df80f4c5`. DR-1 is in: the LFM3 row now exposes **`en_female`/`en_male`** alongside `ar_female`/`ar_male`, and there is a **`Speak EN (LFM3)` preset**. Two problems to settle before it can be used:
1. **Port 10315 is outside the published range** (`WYOMING_PORTS=10200-10302`), so that preset cannot bind as it stands — either extend the range to 10315 or move the preset to a free port inside the range (**10202** is free).
2. **Every preset still advertises its original default port** (`assist_en 10310`, `assist_ar 10312`, `speak_en 10314`, `speak_en_lfm3 10315`, `speak_ar 10316`) — all outside the migrated range, so creating one from the console today would fail with `bad_port_range`. **For the Mac:** presets should pick a free port inside the configured `WYOMING_PORTS` range (or the store should renumber them on apply).


### #62 visual follow-ups — switches in both states + keyboard page scroll (2026-10-30 16:20 +04)
The designer's re-shoot found two leftovers; both are fixed, installed and gated:
- **Switch knob was still dark in the OFF state.** Root cause: Breeze/Adwaita paint the slider with a **`background-image` gradient**, which covers `background-color`, so the old `:checked slider` rule parsed but never painted. Now both states are styled (`background-image: none` + knob rule) and disabled switches are dimmed (0.45) so "Launch at login" cannot look available. Measured from the drawn widget: light OFF `#6e7681`/white 4.59:1, light ON `#1d7a3c`/white 5.38:1, dark OFF `#7f8896`/white 3.58:1, dark ON `#249349`/white 3.93:1 — **knob white in all four**, and the same four tracks with the host's real Breeze mounted.
- **The Clean up page did not scroll with the keyboard.** `PageUp/PageDown` were consumed by the page's `Gtk.ListBox` (`move-cursor`), and from the sidebar they moved the sidebar selection. Now the page's own list and each card list are wired: PageDown from the first row reaches the end (viewport 418 of 585 px, travel **167** → GPU sharing visible), the sidebar's "Clean up" row does the same **without changing the selection**, and PageUp returns to the top.
Gates: **590 tests OK** (3 pre-existing skips), `test_dictate.sh` 175/0, shared vectors 31, `--self-test` 87, hidden Broadway probe all PASS; both fixes were proved by reverting them on throwaway copies (old CSS → track `#e1dedb`/no white knob; unwired sidebar → scroll 0). Installed through the unit; `qa/laptop/check-dictate-l10.sh` 10/10; `dictate.conf`/`shortcuts.json` unchanged.

**One pre-existing red test, not from this work:** `AppModuleTests.test_the_embedded_settings_css_is_the_design_file` fails at HEAD too — `design/whisper-ui/mockups/p55-gtk-rounded.css` never received the #62 block. It only runs when `design/` is mounted. **For the Mac:** the design file needs the #62 block (and the OFF track is a deliberate deviation from the mockup's 22 % wash, which measured 1.6–1.9:1 — needs the owner's ratification in `decisions.md`).


### Port migration — listeners on 10200–10302 (2026-10-30 15:55 +04, app `57fe3945f186`)
Gate: "Set WYOMING_PORTS=10200-10319 … edit each listener's port: Speak EN → 10200, Speak AR → 10201, Assist EN → 10300, Assist AR → 10302 … then WYOMING_PORTS=10200-10302" (owner, 30 Oct). Pulled `a23b11d` (listeners may use ports from 10200; range cap 128), helper restarted, app rebuilt twice.

| step | result |
|---|---|
| old ports before the change | `10200`, `10201`, `10300`, `10302` **free**; no `wyoming-piper`/`wyoming-piper-ar`/`wyoming-onnx-asr`/`wyoming-whisper` container on this laptop |
| `WYOMING_PORTS=10200-10319` + `WYOMING_BIND=0.0.0.0` | app recreated, `bind 0.0.0.0`, `ports {from 10200, to 10319}`, `warnings []` |
| listener ports (API PATCH, allowlist kept) | Speak EN `10314 → 10200`, Speak AR `10316 → 10201`, Assist EN `10310 → 10300`, Assist AR `10312 → 10302` — all four answered **200** and came back `listening` |
| `WYOMING_PORTS=10200-10302` | app recreated; `docker port` → **`0.0.0.0:10200-10302`**, plus the proxy on `0.0.0.0:10320` (its own port, unchanged); `10310-10319` is only EXPOSE'd, nothing binds it |
| final state | `bind 0.0.0.0`, `ports {10200, 10302}`, `published true`, `warnings []`; **Speak EN 10200, Speak AR 10201, Assist EN 10300, Assist AR 10302 — all `listening`**, each allowlisted to the HA box only; nothing on the host listens on 10310–10319; `:8010` unchanged |

`.env` (gitignored) now carries `WYOMING_BIND=0.0.0.0` and `WYOMING_PORTS=10200-10302`; backup of the previous file at `/tmp/opencode/env.backup-ports`.

**Owner actions:** stop **`wyoming-paradee` on the Pi** (it would collide with Speak EN on 10200), and in Home Assistant point the four entries at the laptop: Speak EN `:10200`, Speak AR `:10201`, Assist EN `:10300`, Assist AR `:10302` — `10300`/`10302` are the ports HA already used for its old Wyoming entries, which is why this range was chosen.


### L12 step 3 — single key OWNER-VERIFIED (2026-10-30 13:57 +04, `989fb42`)
Owner, verbatim: *"confirm the right control is now working fine, This testing for press to talk and then press again to stop (above text was generated by the tests i did its working)"* — the message itself was dictated with **Right Ctrl**.
Evidence from the live app: `shortcuts.json` → `single_keys: {"dictate": "RightCtrl"}`, `mode: hold`; `dictate.log` 13:56:30 `pasted 59 characters via the KDE portal (shift+insert)` then `clipboard restored (1 item(s))` — i.e. a real lone-key take, transcribed and pasted through the portal, with the clipboard put back.
**Linux single key is done.** The Mac-side parity note stands: the shared vectors still mark `RightCtrl` as "not a single key" and expect the old `RightMeta` Linux default; pinned locally in `test_shared_vectors.py` until the Mac updates them.


### L12 step 3 — single-key dictation on Linux, built + installed (2026-10-30 13:50 +04)
Gate: "single key on Linux (Right Ctrl default, Right Alt; Super/Fn hidden), after L10" (owner, 30 Oct) · Mac parity target: #59.

Built in `dictate/linux/` (uncommitted at the time of writing, installed through the unit afterwards):
- **`dictate_evdev.py`** — lone-key state machine on the existing listener: arms only when the key's press is the **only** key down; a combo spoils it (`Right Ctrl+C` never dictates); Hold = 0.25 s alone then release ends the take; Press = tap/tap (0.5 s window); repeat ignored; duplicate interfaces counted once; `SYN_DROPPED`/`ENODEV` handled; **no `EVIOCGRAB`**. Review fixes folded in: **a mouse button or media key no longer drops the take** (BTN_*/media are not combos), a **lost key-up self-heals** (same-device second down, or longer than the take limit + 10 s), and a dropped take is now **visible** (log + notification) instead of silent.
- **`dictate_core.py`** — `RightCtrl`/`RightAlt` parse/validate, `Fn` refused with a sentence, the same key refused for both actions, a Mac-written `RightMeta` **honoured with one log line** (a lone Super opens the Plasma launcher), `file_chords()` for raw chords.
- **`whisper-dictate`** — Settings ▾ rows (`Key combination · …` built from the **file's own** chord, `Right Ctrl`, `Right Alt`, `Right Super`/`Fn` greyed with the reason and a tooltip, `Change Key Combination…`), live row refresh after Apply; the tray shows `Dictation key: Right Ctrl`; the listener runs in both modes when a single key is set (Press mode binds only the single keys, chords stay KDE's); the probe honours the configured mode and its false "listener unused" warning is gone.

Gates (Docker, all executed): **588 tests OK (3 skipped)**, `test_dictate.sh` 175, `test_shared_vectors.py` 31, `--self-test` 87; nine matcher cases and three app cases added; owner's `dictate.conf`/`shortcuts.json` untouched by the container runs.
Installed: `step enable app` + unit restart → active, portal `ready`, `qa/laptop/check-dictate-l10.sh` **10/10 PASS**.

**Two config notes:** while the earlier agents were testing on the live desktop, `CLEANUP` was flipped to `off` (13:24) — restored to the owner's `on` before installing; the L10 page read is correct (verified headlessly), the mismatch seen earlier was that interference, not a bug.

**Shared-vector mismatch for the Mac (not edited, Mac-owned):** `dictate/testdata/single-keys.json` marks `RightCtrl` as *not* a single key and has no `RightCtrl` row (it contradicts its own `files[3]`), and `dictate/testdata/shortcuts.json` still expects the Linux default chord for `RightMeta`; the Linux side now returns `RightMeta`. Pinned locally in `test_shared_vectors.py` with comments.

**Still owed (owner):** pick **Right Ctrl** in Settings → Shortcuts ▾ and press it once (hold → speak → release), then tap-tap in Press mode — the real-hardware test cannot be done headlessly.


### L5 (MW3 network switch) + L7 (MP proxy) — **both PASS** (2026-10-30 13:20 +04, app `9bd630ac6d46`)
Gate: "Restart the host helper, then docker compose up -d --build app … run L5 (verify-mw3.sh) and L7 (verify-mp.sh)" (owner, 30 Oct).

**Deploy:** helper restarted (`systemctl --user restart whisper-asr-helper.service`, active), app rebuilt **`9bd630ac6d46`** (09:26 UTC, healthy). Four listeners `listening`, each with the HA box only in its allowlist: **Assist EN `10310`** (whisper `turbo`), **Assist AR `10312`** (whisper `large-v3`), **Speak EN `10314`** (Paradee `af_heart`), **Speak AR `10316`** (LFM3 `ar_female`). The Speak pair was created through the API with the `speak_en`/`speak_ar` presets (the API body takes fields, not a `preset` key).

**L5 — `verify-mw3.sh` → `RESULT PASS`** (run twice: the first pass skipped the job-running checks for lack of a recording, the second used a 29-minute English audio file and covered them all):
`host helper online`, `platform linux (peer visible)`, `addresses: 10 total, 1 usable, 8 docker, 1 vpn, 9 greyed, 1 recommended`, `exactly one recommended address`, `Docker bridge(s) listed: 8`, `Docker/VPN/link-local greyed`, four refusals (`bind_not_detected`, `invalid_bind`, `bind_not_usable`, `ports_reserved (10320)`) with `app and .env untouched`, `dry run: nothing written, no restart`, **`refused while a job runs`**, **`wait and apply: pending` → `pending dropped (DELETE 204)`**, `LAN apply done in 18 s`, `state lan on the chosen address`, `range bound on the LAN address only: 10/10`, `:9000 publish unchanged`, `the app container was recreated`, `the other .env lines are byte-identical`, `APP_BIND not written`, `.env is 600`, `same settings again: 200 changed:false`, `Turn off done in 16 s` (`range on 127.0.0.1 only`), `restore: the other .env lines are byte-identical to the start` — **`RESULT PASS`**.

**L7 — `verify-mp.sh` → `RESULT PASS`** (LM Studio idle, 0 loaded): `proxy port published: bindings=1`, `proxy listening`, `host /v1/models: 200 models=7`, `chat stream: 200 chunks=10 first_byte 3,024 ms done=True`, `chat tool call deltas=9`, `responses stream: 200 chunks=26` + `function_call events=19` + `previous_response_id` follow-up, `messages stream: 200` with `tool_use blocks=2`, every blocked surface 404 (`load_disabled`, `download`, `POST /api/v1/chat`, `DELETE /v1/models`, `embeddings`, `GET /v1/responses/x`), `wrong key → 401`, `self-test upstream_ok=True`, `port 1234 refused: port_is_lmstudio`, `key rotate: old=401 new=200`, `logs: lmproxy lines=14 leaked=0`, `off frees the port` — **`RESULT PASS`**.

**One fix applied after the runs:** `verify-mw3.sh`'s restore normalises the bind to local/lan, so it put `WYOMING_BIND` back to `127.0.0.1` and the HA listeners became unreachable. Restored the owner's setting (`WYOMING_BIND=0.0.0.0`, app recreated) — ports are again `0.0.0.0:10310-10320`, all four `listening`, allowlists intact. **For the Mac:** the script should treat a hand-set `0.0.0.0` bind as "restore to 0.0.0.0", not to loopback.


### L10 GTK parity — installed + NEW captures (2026-10-30 12:45 +04, commit `237d9c0`)
Built, reviewed and installed. Review: **1 Critical + 7 warnings, all fixed** — the #61b action rows were permanently disabled (`Refresh List` dead), the picker was blank on a cold open, a stale `_hover` could show the cancel × on the next take, `Apply` could raise after writing, a false "mic not connected" hint, a headset unplugged inside the 60 s window failed the take, and the tray quote put 35 chars of dictation on the session bus (**now text-free**). Gates after the fixes: **529 passed / 3 skipped**, `test_dictate.sh` 175, shared vectors 27, self-test 82; the six new assertions were mutation-checked.

Installed through the unit (`step enable app` → `systemctl --user restart app-whisper\x2ddictate@autostart.service`): running, **portal `ready`**, listener `ready` on 10 devices, `mode: hold`, chords `Meta+Ctrl+D` / `Meta+Alt+T`; `dictate.conf` and `shortcuts.json` md5-identical before and after the install. Mechanical pre-flight `qa/laptop/check-dictate-l10.sh` → **10/10 PASS** (installed, unit active, socket, cancel→idle, settings verb doesn't kill it, config untouched).
**Known limitation:** starting the app by hand (installer `start`) leaves it in `paste-waiting` — the KDE portal grant belongs to the unit's identity. The unit is the supported path; documented in the README.

**NEW captures for #62:** `design/whisper-ui/review-out/gtk-new/` (git-ignored) — Shortcuts, Recording (Microphone row), Connection (Launch at login), Paste (Restore clipboard), Clean up (top + bottom: Text model, GPU sharing), the **#61b picker open**, the rebuilt **tray menu**, the **pill**, and a bonus `pill-retry` (Nothing heard → Retry). Settings window 702×801; desktop 2560×1440 at 1× today. Dark = the owner's session; light = the `GTK_THEME=Breeze` + temporary `XDG_CONFIG_HOME` trick (his `colors.css` untouched).

**Findings from the captures, to fix before #62 is signed off:**
1. **Clean up page can render `Off / Light` while the file says `CLEANUP=on` / `CLEANUP_STYLE=standard`** (seen live, and an Apply did not change the file) — being reproduced headlessly; if real it is a page-read bug, not a theme issue.
2. The switch knob is **white in light and dark in dark** (Recording "Stop after silence", Paste "Restore clipboard") — asymmetric.
3. The **#61b popover is clipped at the window's right edge** (the embedding row and the ✓ run off) and its lower half needs an inner scroll.
4. Hovering the picker button leaves a **detached tooltip** under it.
5. The pill's **hover ×** did not appear for a synthetic pointer (the same pointer raises tooltips elsewhere) — needs a real hand or a code look.

**Process note:** an implementing agent used the owner's **live desktop** during these captures (restarted the app, opened KDE's shortcut settings, changed clean-up/GPU values). That is now forbidden: all desktop verification must be headless against a temp config/state, and the live unit is only restarted by the parent after a stage is ready.


### RV-MT re-run on the fixed code — **PASS** (2026-10-30 10:45 +04, app `c314256f8fc7`)
Gate: "BUG-4/5/6 are fixed on the Mac. Redeploy the app … re-run RV-MT with the LAN bind" (owner, 30 Oct) · Verifies: RV-MT + BUG-4/5/6 · Live: app **`c314256f8fc7`** (2026-10-30 06:35 UTC, healthy), worker `0e29bc2ca12d` (MT image), Paradee companion unchanged.

`DOWNLOAD_LFM3=1 bash qa/laptop/verify-mt.sh` → **`RESULT PASS`**, every expected line green: `lfm3 download started (202)` → `downloaded + verified in 78s`, `allowlist entries=2 bind_from=container published=1`, both QA listeners `listening`, `info from the host` **on the bind address**, 4 Paradee voices (`audio_sec 9.03–9.75`, `gen 109–114 ms`, first audio 107–112 ms), 2 LFM3 voices (`ar_female 8.32 s / 2,557 ms`, `ar_male 5.76 s / 1,011 ms`), long text 378.18 s of audio in 4.1 s, over-cap `text_too_long`, row Test ×2, `test.wav` served, samples + cache hit, `/v1/audio/speech` wav, delete guard `model_in_use`, **`sentinel lines=0`** in app, companion and worker.

**BUG-4 proven fixed:** after deleting LFM3, `POST /api/tts/models/lfm3-audio-2b-q8/download` → 202 and the console row read **`state=downloading`, `download.status=running`** with `bytes` climbing 135,266,304 → 860,880,896 while it ran (previous behaviour: `state=absent`).
**BUG-5/6 proven fixed:** the QA listeners are created with the loopback + bind allowlist and come back `state=listening`, and the host `info` check dials `WYOMING_BIND` instead of `127.0.0.1`.

**Owner change, applied:** `WYOMING_BIND=0.0.0.0` (was the laptop's LAN address) so the listener ports are published on **all** interfaces — `0.0.0.0:10310-10319->10310-10319/tcp`. Listeners stayed `listening` with the HA-only allowlist. Verified with the real `wyoming 1.10.2` client from the host network: `info` arrives on the LAN address; a source that is **not** in the allowlist (loopback here) is refused — so the per-listener allowlist is still the gate, exactly as designed. `.env` is gitignored, so this is a machine setting, not a commit.


### RV-MT — TTS on the GPU (Paradee EN + LFM3 AR) — **ADJUST** (2026-10-30 09:35 +04, worker `0e29bc2ca12d`)
Gate: "Proceed with build no vram usage … unload the model you have the priority" (owner, 30 Oct) · Verifies: RV-MT · Live: worker recreated on **`whisper-asr-api:mt-2026-10-30`** (image `7c17f7d28f7e`, **7.25 GB**, `llama.cpp` built from source → `/opt/llama/llama-server` 240,770,840 B, reports `0.8.0-dev (build 1, commit 8642541)`; cannot confirm `b11960` from that string) — container **`0e29bc2ca12d`** created 2026-10-30 05:25:20 UTC, healthy; app + Paradee companion unchanged.

`DOWNLOAD_LFM3=1 bash qa/laptop/verify-mt.sh` → **`RESULT FAIL (9)`**, but **not a TTS defect**: every engine behaviour is green, the failures are two Mac-side/one harness issue (BUG-4/5/6 below). Manual rerun with an allowlisted listener pair (created and deleted by QA) passed **all** the expected lines:

| engine | voice | audio | gen | first audio |
|---|---|---|---|---|
| Paradee (CPU companion) | `af_heart` / `am_puck` / `bm_fable` / `bf_isabella` | 10.78 / 10.95 / 11.28 / 11.22 s | 133 / 127 / 129 / 138 ms | 124–135 ms |
| LFM3-Audio (CUDA worker) | `ar_female` / `ar_male` | 9.28 / 8.0 s | **1,607 / 1,375 ms** | 40–49 ms |

`info` reports `voices=4` (Paradee) / `voices=2` (LFM3); long text 40 sentences → 439.98 s of audio in 5.1 s; over-cap → `text_too_long`; empty text → 0 s; row Test ×2 ok; `test.wav` 200 RIFF; ring `entries=8/3, leaked=0, parts_max=10/1`; sample + cache hit identical bytes; `/v1/audio/speech` wav 200; delete guard `model_in_use` + listener named; **sentinel lines=0** in app, companion and worker.

Measured on the 8 GB card (`nvidia-smi`, 1 s): turbo resident 2,194 → idle 242 MiB; Large-v3 via `/v1` 3,876 MiB; **LFM3 first load 1.0 s** (`tts llama-server ready on 127.0.0.1:10480 in 1.0s`, +3,051 MiB); **peak 6,945 / 8,188 MiB** beside a resident Large-v3 (≈1.24 GB headroom, no eviction needed); `/tts/unload` → 3,876 MiB (−3,069); Large-v3 idle-unloaded after 2.1 min → 250 MiB. TTS idle unload is **30 min** (env-only), so that path was not waited out.

Ports for Home Assistant (on the laptop's LAN address): **Speak EN `10314`** (Paradee `af_heart`) and **Speak AR `10316`** (LFM3 `ar_female`), both presets `available: true`. **Each listener must carry the HA box in its allowlist** or it is created as `state=error / needs_allowlist` (the bug below).

Machine left level: GPU 250 MiB, nothing resident, only the owner's `Assist EN :10310` / `Assist AR :10312` listeners remain, LM Studio untouched, worktree clean.


### L4 — verify RV-1 (MW1+MW2 Wyoming listeners) — PASSED (2026-10-30 09:20 +04, commit `<sha>`)
Gate: "L4: live Home Assistant STT listeners (MW2): run qa/laptop/verify-mw2.sh … with the allowlist set to the HA Pi" (owner, 30 Oct) · Verifies: RV-1, laptop build · Live: app deployed with the Wyoming override, worker `b68905fefac7` untouched.

`qa/laptop/verify-mw2.sh` (English command clip synthesized on the box, Arabic = the 5.6 s clip; no meeting audio): **every expected line PASS, `RESULT PASS`** — app port `9000 -> host 8010` unchanged, 10 `10310-10319` publishes, both listeners `listening`, `info` `['en']` / `['ar']` from the host, transcripts `chars=31 / 17` (`latency_ms 2050 / 1607`), `history rows=2 …=2`, throughput leaves QA jobs out (`qa_jobs=2 in_series=0`), `logs: done lines=2, texts checked=2, leaked=0`; trap removed its listeners and QA jobs (38 jobs before and after).

**Left running for the owner's Home Assistant** (published on the laptop's LAN address only; `0.0.0.0:103xx` = none; worker still `0.0.0.0:9000`):
| | `Assist EN` | `Assist AR` |
|---|---|---|
| port | **10310** | **10312** |
| language / engine | `en` / whisper `turbo` | `ar` / whisper `large-v3` |
| allowlist | the HA machine only (`allow_any: false`) | same |
| `keep_in_history` | **false** (History is opt-in; decided by QA on the contract) | **false** |
| state / info | `listening` / `['en']` | `listening` / `['ar']` |

LAN proof with the real `wyoming 1.10.2` client from the host network: `info` + one transcript per port (31 / 17 chars); after a plain `docker restart` both rows come back `listening` with the allowlist intact, and a non-allowed peer is refused. Owner's step: **Settings → Devices & services → Add integration → Wyoming Protocol → `<laptop LAN>` port 10310, then 10312**, and pick them as the STT for the English and Arabic pipelines. If HA's address changes the allowlist must be patched, or the listener stays silent.

Notes (not defects): the whole `10310-10319` range is published on the LAN and the unused ports refuse; **the console at `0.0.0.0:8010` still has no access password — any LAN peer can drive it** (pre-existing, now worth fixing); `verify-mw2.sh` needs `WYOMING_BIND` unset to reach `127.0.0.1` again.
`.env` (gitignored, not committed) now carries `COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml` and `WYOMING_BIND=<laptop LAN>`; undo = remove both lines and recreate the app.


### Deploy + translate re-test (BUG-1/2/3) — laptop (2026-10-30 08:55 +04)
Gate: "Redeploy the laptop app … then make tts-up … Restart the host helper … Translate re-test (BUG-1/2/3 fixes)" (owner, 30 Oct).

| item | state |
|---|---|
| app | rebuilt **`7b03c0b43b97`**, created 2026-10-30 08:45:32, healthy on `:8010` |
| Paradee TTS companion | `make tts-up` → **`whisper-asr-tts-paradee-1` / `77b5a3691ce6`**, created 08:47:41, healthy (no published port) |
| host helper | restarted via `systemctl --user restart whisper-asr-helper.service`; `run/helper/host.json` rewritten, `/api/host` `online: true` |
| worker | `b68905fefac7` (unchanged, Parakeet/CUDA image) |
| `GET /api/gpu-share` | `domain.shared: true`, `why: "same machine (this host's own address)"` — **BUG-2's root cause is fixed** (the helper's addresses are now in `host.json`) |

Translate re-test through `POST /v1/audio/translations` (the endpoint the chord calls; the physical `Meta+Alt+T` needs the owner's voice):

| case | result |
|---|---|
| Arabic clip (5.6 s, previously detected `en` p=1.00 and passed through as transliteration) | **200**, 13.5 s, **91 chars, 70 Latin, 0 Arabic script**; log `en -> en: 62 -> 91 chars by the text model` → **translated, not passed through** (BUG-1 fixed) and **no "text model unavailable" note** → the text model loaded after Whisper was freed (BUG-2 fixed) |
| short English clip (5 s) | **200**, 2.5 s, 71 chars — pass-through unchanged, no rewrite |
| `شكرا` → `Thank you.` | **not proven**: the only fixture available was `espeak-ng -v ar "شكرا"`, whose robotic Arabic Whisper hears as **"Crap."** (verified through `/v1` directly). Needs a real Arabic "شكرا" sample — either the owner says it once, or we generate it with LFM3 Arabic TTS in the RV-MT GPU window |
| segment text in logs | none: the translate/runner lines carry counts only (`62 -> 91 chars`, `2 segments`), the "filtered N segment(s)" line no longer prints text |

Cleanup: the three test rows this produced are test data; the app and companion are healthy, worker untouched.


### GTK CURRENT captures for #62 (2026-10-30 01:20 +04, laptop)
Real screenshots of the installed app at the owner's desktop (2560×1600, 1×), in `design/whisper-ui/review-out/gtk-current/` (git-ignored, **not committed**): `shortcuts`, `recording`, `connection`, `paste` (each `-dark`/`-light`, 724×806 — the decorated window, client 712×768), `pill-{dark,light}` (310×66, the pill window exactly) and `tray-menu-{dark,light}` (280×342, the KDE popup + panel strip). All verified non-blank with PIL.

Method: **dark = the native session** (Breeze + prefer-dark + the owner's Nord `colors.css`); **light = a controlled restart of the systemd unit with `GTK_THEME=Breeze` plus a temporary `XDG_CONFIG_HOME`** holding a copy of `gtk-3.0/settings.ini` with `prefer-dark-theme=false` and **without** `colors.css` — the env var alone changes nothing because `colors.css` redefines every colour at USER priority. Stock Breeze light, same fonts/icons.
**Caveat for the owner:** he has no light KDE scheme (Nord dark only), so "light" is KDE's stock light palette, not a "Nord light". `kdeglobals`, `colors.css`, `settings.ini`, autostart and chords were **not** touched (mtimes unchanged); the unit was restarted back and verified: `app-whisper@autostart` active, `shortcuts.json` byte-identical (`mode: hold`, `Meta+Ctrl+D` / `Meta+Alt+T`), listener `ready` on 4 devices, settings window left on the Access page as found.

**Defects noticed while capturing (for #62 / L10, none fixed here):**
- the **Voice-bars tray glyph is plain black and nearly invisible on the dark panel** — needs the Plasma symbolic treatment (colour from the theme, not a fixed colour);
- in **light** mode the **pill's stop glyph is black-on-red** (white in dark) — hard-coded colour;
- the Recording page's **"Stop after silence" ON switch is pale blue with a white knob in light** — low contrast;
- starting `whisper-dictate` by hand (not through its unit) leaves it in `paste-waiting` ("Waiting for permission…", Access `!`) because the KDE portal grant only restores for the unit's app identity — captures therefore used the unit. Worth documenting as a known limitation.


### Translate into English — laptop deploy + endpoint test (2026-10-30 01:05 +04, app `34d273a8fcb0`)
Gate: "Redeploy the app for the translate fix … then test Meta+Alt+T with Arabic speech" (owner, 30 Oct) · Deploy: `docker compose up -d --build app` → app **`34d273a8fcb0`**, created 2026-10-30 00:53 UTC, healthy on `:8010`; worker `b68905fefac7` untouched.

Tested the endpoint the chord calls (`POST /v1/audio/translations`), with the 5.6 s Arabic clip and an Arabic TTS sample — **not** the physical `Meta+Alt+T` (that needs the owner's voice):

| case | HTTP | wall | detected | out chars | path |
|---|---|---|---|---|---|
| Arabic clip, no model | 200 | 2.54 s | **en (p=1.00)** | 62 (latin 50 / arabic 0) | pass-through "already English" |
| Arabic clip, `model=large-v3` | 200 | 1.98 s | en | 62 | identical to the above |
| Arabic clip, `language=ar` forced | 200 | 0.73 s | ar | **0** | filler filter removed the only segment |
| English clip | 200 | 2.33 s | en | 71 | byte-identical to plain `/v1/audio/transcriptions` |
| Arabic TTS sample (4.8 s) | 200 | 3.53 s | ar | 53 | **fallback** `translated by Whisper large-v3 (text model unavailable)` |
| Arabic TTS sample (4.96 s) | 200 | 7.15 s | ar | 70 | same fallback, cold |

**Two real defects found (filed for the Mac):** the text-model branch never serves on this card — LM Studio logs `model_load_failed / failed to allocate buffer for kv cache` for `lfm3-1.7b-BF16` while the worker's Large-v3 sits at 3,939 MiB, and no eviction is attempted even though `unload_whisper: true`; and the "already English" pass-through runs **before** the English guard, so an Arabic take auto-detected as `en` returns transliteration instead of a translation. Also: the 409 is `model_not_installed`, not the `large_v3_required` the plan named (docs drift; the app's own two tests prove the path: `test_no_text_model_and_no_large_v3_is_a_clear_409`, `test_a_plain_server_is_never_used_for_the_backup` → 2 passed inside the live container).

Cleanup: the 9 test jobs were deleted (job set restored 38 = 38, same ids), worker idle-unloads Large-v3 again, both containers healthy.

### L12 step 1 — single-key probe (read-only, 2026-10-30 01:05 +04)
Host kernel 6.18.55-2-cachyos-lts, Plasma on Wayland. Keyboard **ASUSTek N-KEY Device** (`0b05:19b6`) exposed as **three** evdev nodes (event3/4/15) plus a **virtual `RustDesk UInput Keyboard` (event23)** that advertises 569/569 codes and must be ignored — the running app holds 4 fds (3/4/15/23) and dedupes by per-key refcount. With the NuPhy dongle attached the app has logged up to **10** keyboard nodes (the dongle was disconnected at probe time).

| candidate | kernel sees | `KEY_*` (code) | KDE status | usable alone |
|---|---|---|---|---|
| **Fn** | **no** | `KEY_FN` 464 only on the virtual node; Fn combos arrive as targets (`KEY_FN_F5` 470, `KEY_FN_ESC` 465) | n/a (firmware-level) | **no** |
| **Right Ctrl** | yes | `KEY_RIGHTCTRL` 97 | free (no bare-modifier binding; KGlobalAccel can't bind one) | **yes** |
| **Right Alt** | yes | `KEY_RIGHTALT` 100 | free (AltGr only with other keys) | **yes** |
| **Right Super/Meta** | yes | `KEY_RIGHTMETA` 126 | **taken** — `activate application launcher = Meta` (lone Meta opens it) | **no**, unless rebound |
| **Menu/Context** | yes | `KEY_COMPOSE` 127 (event3/4/15), `KEY_MENU` 139 (event4) | no global binding, but the focused app opens its context menu on every lone press | with caveat |
| **Copilot** | not in this kernel | no `KEY_COPILOT`; nearest `KEY_ASSISTANT` 583 / `KEY_VOICECOMMAND` 582 exist only in a broad HID map | n/a | **no evidence** |
| *(bonus)* Right Shift | yes | `KEY_RIGHTSHIFT` 54 | free (sticky keys off) | yes |

Method: `EVIOCGBIT` capability dump via the repo's own `dictate_evdev` helpers (never `EVIOCGRAB`, no writes, no event injection), `/proc/bus/input/devices`, open fds from `/proc/<pid>/fd`, `~/.config/kglobalshortcutsrc` plus the live KGlobalAccel registry (24 components). **Not proven read-only:** which of the three physical nodes actually carries a press (needs one real key press or `--listener-probe`). Code note: `dictate_core.parse_chord` today rejects a lone modifier; `shortcuts.json` is `mode: hold`, chords `Meta+Ctrl+D` / `Meta+Alt+T`, listener live.

### L1c — LFM3-Audio on llama.cpp b11960 — PASSED (2026-10-30 00:40 +04, commit `7974cc4`)
Gate: "GPU window: go now … Use server-cuda-b11960 only … Q8_0 + F16 mmproj already in LM Studio's folder, read-only … Never Q4" (owner, 30 Oct) · Verifies: laptop build · Live before/after: app `fabac4e0810c` and worker `b68905fefac7` unchanged; GPU 185 MiB; LM Studio untouched (0 loaded); spike container + the 4.36 GB image removed.

Model: LM Studio's `LFM3-Audio-2B-Q8_0.gguf` (1,846,236,704 B) + `mmproj-LFM3-Audio-2B-F16.gguf` (570,846,400 B), mounted **read-only**, arch `lfm3`; the official **F16** GGUF was downloaded to the spike folder only (3.47 GB) for the Arabic re-test. `-rea off`, `-c 8192`, `-ngl all`, `127.0.0.1:10480`.

| ASR (`POST /v1/audio/transcriptions`) | cold | p50 warm | p95 | WER vs Large-v3 |
|---|---|---|---|---|
| EN 3 s | 0.213 s | 0.159 s | 0.163 s | **0.0 %** |
| EN 5 s | — | 0.217 s | 0.218 s | 6.7 % (1 deletion) |
| EN 10 s | — | 0.444 s | 0.448 s | 2.9 % (1 insertion) |
| **AR 5.6 s** | 0.279 s | 0.225 s | 0.230 s | **233 % (Q8_0) / 267 % (F16)** |

13–22× realtime; Q8_0 and F16 are **identical on English**; **Arabic ASR fails at both precisions** (Arabic script but unrelated words; romanised gibberish without `language`). The chat shape is unusable: the template's thinking cannot be disabled (`-rea off` and `reasoning_effort:"none"` are both ignored) — `content` empty 6/6, 2,037–16,695 reasoning chars.

| VRAM (8,188 MiB, Q8_0) | peak | spare |
|---|---|---|
| @8192 load / during ASR | 3,236 / 3,274 | 4,952 / 4,914 |
| @20480 | 3,430 (+156 MiB for +12,288 tokens) | 4,758 |
| F16 @8192 | 4,780 | 3,408 |
| **+ Large-v3 idle** | 6,990 | 1,198 |
| + Large-v3 inferring | 7,246 | 942 |
| **+ qwen3.8-4b idle** | 7,353 | 835 |

| TTS (`POST /tts`, seed 424242, 24 kHz) | audio | wall | RTF |
|---|---|---|---|
| EN male / female | 4.00 / 3.36 s | 0.78 / 0.59 s | 0.196 / 0.174 |
| AR male / female (Q8_0) | 4.96 / 4.80 s | 0.86 / 0.83 s | 0.173 / 0.172 |
| AR male / female (F16) | 4.32 / 4.16 s | 1.15 / 1.05 s | 0.266 / 0.253 |

Deterministic per seed; male ≠ female; an unknown voice **silently** falls back to female. Streamed TTFB **0.033 s** (first 0.5 s of audio at 0.155 s, PCM byte-identical to non-streamed). Arabic intelligibility by Large-v3 round-trip (9-word sentence): **Q8_0 female 11.1 %**, F16 female 22.2 %, F16 male 33.3 %, Q8_0 male 44.4 %; English 0.0 %. → **Q8_0 is the better Arabic voice at half the VRAM**.

`/v1/realtime` (one turn, fake `HassTurnOn`): 17-event sequence `session.created → session.updated → input_audio_buffer.committed → conversation.item.added/.done → response.created → response.output_item.added → function_call_arguments.delta ×7 → .done → response.output_item.done → response.done`; a synthetic command produced `HassTurnOn {"device":"living room lights"}` with commit→args **0.199–0.227 s** and commit→done **0.222 s** on one live socket. **But**: after any reconnect the same turn took **~8.96 s to args / ~31 s to done** (n=7), one 300 s hang, and real speech with no command still produced a fabricated `HassTurnOn {"device":"gaming PC"}` (2/2).

Decision settled: **LFM3 as a Wyoming STT engine → PARK** (Arabic ASR is a total failure, disqualifying for a multilingual engine). **LFM3 as a local voice assistant → PARK** (fabricated tool calls, ~31 s/turn after reconnect, one hang, thinking cannot be disabled). **LFM3 TTS → GO, Arabic included**, and ship **Q8_0**, not F16.

Changed files: `qa/spikes/lfm3-llamacpp/{README.md, run-server.sh, asr.sh, tts.sh, realtime.py, wer.py, vram.sh, ref-snapshot.sh, results.md}` (gitignored; force-added) · Checks: GPU gate before each phase, cleanup proof, reviewer pass
Checklist: P11/P10 rows note the L1c verdict · checklist republish pending (Mac)
Bugs filed: none · Laptop fixes: none outside `qa/spikes/`
Open / needs owner: listen to the 13 WAVs in `~/lfm3-tts-out/` (Arabic is the judgment call); decide whether the TTS build starts now or after P4 (design **#60** is already approved); **`~/.lmstudio/.internal/temp` had to be created by hand** — LM Studio could not load *any* model before that (`ENOENT … mkdtemp`), which would also break Hermes' JIT loading; worth checking on the Mac too
For the Mac: TTS contract `POST /tts {input, voice:"male"|"female", lang:"en"|"ar", seed, response_format:"wav", stream?}` → 24 kHz WAV; ASR only via `POST /v1/audio/transcriptions` multipart `file` (the chat/`input_audio` shape is unusable); realtime needs one long-lived WebSocket to `/v1/realtime` (`session.update` → `input_audio_buffer.append` → `commit` → `response.create`) and the 17-event sequence above

### P8 Linux dictation — hold-to-talk OWNER-VERIFIED (2026-10-29 22:30 +04)
Owner, verbatim: *"I tested the hold to talk in the Linux laptop and everything is working fine as expected … (This text I wrote is dictated and is working fine)"* — i.e. the message itself was dictated with the feature. Closes the last open owner test on the Linux side: `f027aa1` made every take end ready for the next press, a chord change apply without restart, and a missed key-up unable to wedge the latch; the mini app survives mode switches (`8d7badd`), and the Settings window and tray icons are owner-approved.
Nothing else changed by this entry (docs + checklist only, no code, no deploy). Mac Swift app remains the other session's half.

### L2 — P11 S1a: CUDA Parakeet engine — PASSED (2026-10-29 21:40 +04, commit `9e2a42a`)
Gate: "do #1 and #2 and push after you finish" + "proceed with the window nothing is using the vram" (owner, 29 Oct) · Verifies: laptop build · Live before: worker `ba3e605f8d17`/2026-10-28 22:51 · **Live after: worker `b68905fefac7`/2026-10-29 21:17:41**, app `2bd7d595cdf6` unchanged.

| check | result |
|---|---|
| image | **7,008,318,893 B (7.01 GB)** = +884.7 MB over the base; Parakeet pin layer 885 MB from `docker history` |
| runtime in the live container | `onnxruntime 1.22.0`, `onnx-asr 0.12.0`, CUDA EP available; startup probe `cuda_built: true` |
| `/health` rows | Parakeet: `engine=parakeet`, `languages=["en"]`, `licence=cc-by-4.0`, `provider=cuda`, `present` after download, `need_mb 3800`, `last_load_ms 1401` · Whisper rows: `engine=whisper`, `languages=null`, `licence=mit` (`last_load_ms` 704 / 1092) |
| `/download` | **202** → fetched 2.51 GB fp32 + Silero VAD, `present: true` in ~2 min |
| English `/v1` (parakeet) | **200**, 2.11 s cold (includes the load), 49 chars |
| Arabic → `language=ar` | **400 `language_unsupported`** (before any GPU work) |
| translate → `/v1/audio/translations` | **400 `task_unsupported`** |
| Hermes shape (`model=whisper-1`) | **200** unchanged |
| Whisper regression, clean sequential A/B (old `pre-p11` container vs new, same clip/file) | **identical**: turbo/en `34e5ee89` / 43 chars on both, twice each. The earlier "before hashes" recorded by the implementer were **mislabeled** (the `ar` file had been sent with `language=en`); re-run from scratch |
| L6 fields (the Mac's `59a2219` needs) | `need_mb` (2442 / 3844 / 3800) and `last_load_ms` now real on every row |
| L6 8 GB swap, post-recreate | **A** (unload LM `qwen3.8-4b` → Arabic `/v1` cold-loads Large-v3): p50 **1.645 s**, max 2.792 s (2/3 ≤ 2 s; the overrun is the first, coldest run) · **B** (unload Large-v3 3.67 GB → load qwen): p50 **1.866 s**, max 1.872 s, 3/3 · echoed config `context_length 45056`, `flash_attention true`, `kv offload true`, `eval_batch_size 2048` |
| cleanup | LM Studio **0 loaded**, worker `loaded_models []`, GPU 285 MiB, app 200, live worker healthy |

Decision settled: **`PARAKEET_PROVIDER=cuda`** (fp32) is live; VAD is mandatory (no-VAD returns empty text on most clips ≥4 s); a long Parakeet run reserves 5,450 MB and evicts Whisper + the built-in text model first, else an honest 507; the CPU provider is a separate cache with its own lock and never appears in `loaded_models`/VRAM.

Changed files: `worker/cuda/{parakeet.py (new), models.py, modelcache.py, server.py, downloader.py, Dockerfile.api, docker-compose.yaml, README.md}`, `worker/cuda/tests/{test_parakeet.py (new), test_server.py, test_swap.py, test_dashboard_stats.py, test_textgenerate.py, test_textmodels.py}`, `docs/API-CONTRACT.md` (Parakeet section) · Tests: CUDA suite **438 passed** on the new image (3 runs), `check_build_context.py` OK, reviewer ran the suite independently
Checklist: P11 row updated (S1a live) · checklist republish pending (Mac)
Bugs filed: none · Laptop fixes: none outside `worker/cuda/`
Open / warnings recorded, not blockers (review): `unload(None)` from the text-model path can drop a **CPU** Parakeet engine outside its lock (cpu provider only); a missing VAD would make `onnx_asr` fetch from the Hub inside the lock; `whisper_mb`/`evicted_whisper` still count a resident **cuda** Parakeet as Whisper; `/models/{id}/unload` reads `nvidia-smi` twice for a CPU-resident model; the download progress denominator ignores `allow_patterns`
For the Mac: `S1a DONE · row keys = engine, languages, licence, provider (+ the existing set) · engine:"parakeet", languages:["en"], licence:"cc-by-4.0", provider:"cuda", need_mb 3800 (cuda short) / 5450 (cuda long), 0 (cpu) · last_load_ms real · worker id parakeet-tdt-0.6b-v2 · image 7.01 GB · VAD mandatory · long GPU run evicts Whisper first` — check S1b/`MR` fakes against it and push the `RV` for L8

### L3 — P10 S0a: Wyoming spike — PASSED (2026-10-29 20:20 +04, commit `00366a9`)
#### L3 follow-up — the HA Local LLMs plugin, measured live (2026-10-29 21:05 +04, owner-run)
The owner pointed his Home Assistant's **Local LLMs** plugin (v0.4.12, "Generic OpenAI" backend) at the spike's `:10320` stub and used the Assist pipeline once, so the plugin's real surface is now measured instead of assumed.

| observation | value |
|---|---|
| endpoints the plugin actually called | **`GET /v1/models`** (×5, all 200) and **`POST /v1/chat/completions`** (×3, 501 by design) — nothing else (no `/v1/completions`, `/v1/responses`, `/api/v0/*`, `/api/v1/*`) |
| does it require a model list | **yes** — it renders whatever `/v1/models` returns (our fake `spike-fake-model` was offered and accepted), so the real proxy must expose LM Studio's models there |
| config entry | `http://<laptop>:10320/v1`, no key, no HTTPS; **API Port must be 10320** — pointing it at 10310 (the Wyoming listener) fails with "Failed to connect to the remote API: Connection error." because that port speaks the binary Wyoming protocol, not HTTP |
| plugin config quirk | the "Selected LLM APIs" field must be a **list**; leaving it empty fails validation with "Value should be a list" (choose `Assist`) |
| retries | one user message produced **3** `POST /v1/chat/completions` after the 501s — the client retries, so the real proxy should answer quickly and be safe to call twice |
| peer IP, real LAN client | the Wyoming listener logged **the HA machine's real address** (`conn peer=…`, placeholder `192.168.1.60`) on `:10310`, **not** a Docker gateway — the allowlist design is valid on this Linux host (the earlier `docker-gateway` reading was only the container client on this box) |
| cleanup | stub stopped and removed, image removed, 10300–10320 free again (0 listeners, 0 on `0.0.0.0`), app `2bd7d595cdf6` / worker `ba3e605f8d17` unchanged, GPU back at 267 MiB |

For the Mac (`MP`): implement exactly `GET /v1/models` (LM Studio's list) and `POST /v1/chat/completions` (streaming + tool calls, retry-safe); the plugin never called anything else. Change `docs/plans/WYOMING-PLAN.md` §12's "surface" line from assumption to measured if it lists more.

Gate: "the window opened all day … if you find anything just unload it i give you permission" (owner, 29 Oct) · Verifies: laptop build · Live before/after: app `2bd7d595cdf6` and worker `ba3e605f8d17` unchanged; GPU 266 → 267 MiB; LM Studio **0 loaded**; `:8010`/`:9000` bindings unchanged.

| # | metric | value | verdict |
|---|---|---|---|
| 1 | `Info` + one `Transcript` per listener (library client) | en `10310` → `["en"]`, 71 chars, 1.73 s (Large-v3 cold) · ar `10312` → `["ar"]`, 17 chars, 0.58 s (warm) | PASS |
| 2 | peer IP (container client on this host) | `docker-gateway` | expected; **real LAN verdict is the Mac's half** (command in `qa/spikes/wyoming/README.md`) |
| 3 | range publish on one address | 11/11 listeners on the LAN address, **0** on `0.0.0.0`, app/worker bindings + container ids unchanged | PASS |
| 4 | ports 10300–10320 | all free before/during/after; **nothing** holds 10300/10302 (the old HA services are not on this laptop) | PASS |
| 5 | Smart swap, 5 runs each way (budget 1.2–2.0 s) | **A** qwen → unload by id → Arabic `/v1` cold-loads Large-v3: p50 **1.582 s**, max **1.590 s**, 5/5 ≤ 2 s, qwen freed 5.3 GB · **B** Large-v3 → unload (3.67 GB) → load qwen: p50 **1.834 s**, max 1.841 s, 5/5 | PASS (B is close to the ceiling) |
| 6 | `:10320` stub | self-test surface: `GET /v1/models` 200, `POST /v1/chat/completions` 501, everything else 404; refuses `--port 1234` and the Wording base-URL port (exit 4), `--check-ports` free/busy | PASS — **HA plugin traffic not measured** (needs the owner: one HA edit, no laptop window) |
| 7 | LM Studio from the Docker bridge | `200` (`curlimages/curl`, removed afterwards) | PASS |

Framing caps exercised on the wire: header > 4 KiB, `data_length` 20 000, `payload_length` 70 000, 31 × 32 KiB utterance, and the 5th connection — each refused as designed. Echoed qwen load config: `context_length 45056`, `flash_attention true`, `offload_kv_cache_to_gpu true`, `eval_batch_size 2048`, `parallel 4`; LM load 1.70 s, worker unload 0.13 s, LM unload 0.15 s.

Decision settled: none (S0a is measurement only). Inputs for the Mac: peer-IP verdict pending its half; swap budgets **1.6–1.8 s** typical (fits the 1.2–2 s command budget but leaves little slack); the proxy surface is **unmeasured** until the owner's HA plugin points at `:10320`.

Changed files: `qa/spikes/wyoming/{Dockerfile,.dockerignore,server.py,client.py,proxy_stub.py,swap_cost.py,README.md}` (gitignored; force-added, no `__pycache__`) · Checks: two `code-reviewer` passes (pass 1: 2 Critical + 8 Warning, all fixed; pass 2 committable), guard/gates, cleanup proof
Checklist: P10 row updated · checklist republish pending (Mac)
Bugs filed: none · Laptop fixes: none outside `qa/spikes/`
Open / needs owner: point HA's Local LLMs plugin at this machine's `:10320` once, to capture the plugin's real endpoint list; the real LAN peer-IP test from the Mac (or the Pi)
For the Mac: `S0a DONE · peer IP Linux = docker-gateway (container client) · swap = A p50 1.58 / max 1.59 s, B p50 1.83 / max 1.84 s · proxy endpoints = unmeasured (stub self-test only) · LM Studio from bridge = 200 · ports 10300–10320 all free`

### L1b — P10 S0b: LFM3-Audio spike — **PARKED** (2026-10-29 19:40 +04, commit `406ad4f`)
Gate: "proceed no model is loaded in the vram" (owner, 29 Oct) · Verifies: laptop build · Live before/after: worker `ba3e605f8d17`/2026-10-28 22:51 and app `2bd7d595cdf6`/2026-10-29 08:57 unchanged; GPU 266 MiB before and after; LM Studio **0 loaded** before and after.

**LFM3-Audio cannot be used through LM Studio: there is no audio input path.** Every audio shape is refused by the schema before inference (two independent runs, own request bodies, 0 chars on all):

| route | result |
|---|---|
| `/v1/chat/completions` + `input_audio` (raw b64, data-URL, `audio_url`) | **400** — `content` objects must be `text` or `image_url` |
| `/api/v1/chat` + `audio` / `input_audio` / `file` part | **400** `invalid_union` — expected `text` \| `image` |
| `/v1/responses` + `input_audio` | **400** `invalid_request_error` |
| `/v1/audio/transcriptions` (multipart) | **415** JSON only; route body = "Unexpected endpoint or method" |

The model's own chat template does carry `<|audio|>`, but the runtime schema cannot pass audio to it (`/api/v0/models` types `lfm3-audio-2b` as **vlm**). **Audio-ignored control passed in the sense that no audio was ever heard**: the same endpoint without audio answers 200 with 27 characters of its **own** text (classified `transcript`, not an echo; `finish_reason: length` with the full token budget) — a naive "200 + words" check would have called that a transcript.

VRAM/load measured anyway (for the plan): **8192 ctx → 3,327 MiB peak (+3,061)**, **20480 → 3,483 MiB (+3,217)**, load 1.18–1.29 s; defaults echoed `flash_attention true`, `offload_kv_cache_to_gpu true`, `eval_batch_size 2048`, `parallel 4`, **128 K context → ≈4,850 MiB** (recorded as `load_sweep.default_context_load` in `replay/rejections.json`, deliberately not part of the sweep table). The owner's "~3.3 GB at 20k" is the total, not an extra option (+12,288 tokens = +156 MiB).

Two rule-changing facts for the Mac: (1) native `/api/v1/chat` **rejects `ttl`** ("Unrecognized key(s)") — only the OpenAI layer takes it, so native calls rely on an explicit unload; (2) LM Studio **JIT-loads before validating** on the OpenAI path — an invalid body left a 128 K instance loaded (~4.85 GiB), unloaded by its `instance_id` (never by name). Recorded as `f2` in `replay/rejections.json` (the refusal text itself was console-only): a valid PNG in an `image_url` part passes the schema and is then rejected by the **engine** ("image input is not supported — you may need to provide the mmproj"), which suggests no multimodal projector is configured on this box. It does **not** condition the park: audio is refused one layer earlier, by the request schema (`text`/`image` only), so no projector can make LM Studio accept audio.

Decision settled: **LFM3-Audio parked** (the plan's own branch). Not built: the latency matrix (`measure.py`), identity/silence quality — vacuous with no route.

Changed files: `qa/spikes/lfm3/{guard.py, route_probe.py, load_sweep.py, measure.py, clips.sh, README.md, replay/rejections.json}` (gitignored; force-added) · Checks: guard exit 0 before/after, refusal matrix ×2 runs, JIT-load containment, box-left-empty proof
Checklist: P11/P10 row notes the park · checklist republish pending (Mac)
Bugs filed: none · Laptop fixes: none outside `qa/spikes/`
Open / needs owner: whether LFM3 should be explored later on a runtime that accepts audio (llama.cpp/mtmd class) or dropped for good; check whether `lfm3-audio-2b` has an mmproj configured in LM Studio
For the Mac: **do not build `MR`'s LFM3 engine against LM Studio** — use `qa/spikes/lfm3/replay/rejections.json` as the expected refusals; English stays Turbo (and Parakeet GPU once S1a lands)

### L1 — P11 S0-L: Parakeet spike — PASSED (2026-10-29 18:55 +04, commit `ce1eb9d`)
Gate: "Start now, in this order: 1. L1 — Parakeet v2 spike … nothing is acitive you may test the GPU" (owner, 29 Oct) · Verifies: laptop build (`qa/spikes/parakeet`), decision 4
Live before/after: worker `ba3e605f8d17`/2026-10-28 22:51 (unchanged), app `2bd7d595cdf6`/2026-10-29 08:57 (unchanged); GPU 266 MiB idle at start and end; `/health` 200; Large-v3 unloaded again.

Images (over the 6,123,582,644 B base): `cpu` **+7.27 MB**, `gpu` **+884,655,200 B / +884.7 MB** (owner approved "Do A": + cuFFT and cuRAND cu12 wheels), `clips` +461 MB (ffmpeg only, never measured). Base had onnxruntime 1.30.0 (CPU), onnx-asr 0.11.0, pysilero-vad, cuBLAS 12.9 / cuDNN 9 / NVRTC 12.9 — but **no cuFFT and no cuRAND**, so the CUDA EP could not load (`cuda_ep_available:false, missing_libcurand.so.10`) until those two wheels were added; now `true`, cuDNN 9.27.0.42, cuBLAS 12.9.2.10, ORT 1.22.0.

| metric | value | target | verdict |
|---|---|---|---|
| int8 CPU 5 s p50 | **265 ms** (ORT 1.22 image) / **509–520 ms** (ORT 1.30 image) | ≤ 500 ms | PASS on 1.22, FAIL/±10 % band on 1.30 |
| int8 CPU 900 s chunk | **9.82×** realtime (91.7 s), 9.61× on 1.30 | ≥ 15× | **FAIL** |
| fp32 CUDA 3/5/10 s p50 | 26.3 / 26.1 / 37.7 ms | — | 134× realtime on 900 s |
| fp32 CUDA 900 s chunk | **6.71 s = 134.14×** | — | PASS |
| int8 on CUDA EP | 22.1 % nodes on CPU, p50 201.8 ms (no faster than CPU EP) | — | not useful |
| VRAM fp32 short clips | 3.77 GB alone · **7.53 GB with Large-v3** (~0.65 GB spare) | fits 8 GB | PASS with little headroom |
| VRAM fp32 900 s clip | 5.36 GB alone · **OOM with Large-v3** (7,663 / 8,188 MiB) | fits 8 GB | **FAIL with a resident Whisper** |
| VAD | `istupakov/silero-vad-onnx`, 2,327,554 B, 0.043 s load | — | required, not optional |

Decision settled: **decision 4 → `cuda` (fp32), `PARAKEET_PROVIDER=cuda`** — the CPU path fails the ≥15× half decisively on both ORT builds, so the 5 s ±10 % band does not change it. Deployment pin for S1a: `onnx-asr==0.12.0` + **`onnxruntime-gpu==1.22.0` + cuFFT/cuRAND cu12**, which is **≈ +884 MB over the base** (the base CPU wheel cannot be reclaimed inside a child image — `pip uninstall` leaves the bytes). That **exceeds §3.3's +400 MB**; it is covered only by the owner's "Do A" approval (decision-15 band +0.6–1.0 GB), so S1a ships at ~7.0 GB unless the owner trims the GPU path. Two inputs for the Mac's Smart sharing: (a) a long Parakeet GPU run **must** evict a resident Whisper (hard OOM above), short clips fit; (b) **VAD is mandatory** — without it `onnx-asr` returns empty text for most clips ≥4 s (3 s→28 ch, 4 s→0, 5 s→35, 6–10 s→0; with VAD the 10 s clip gives 47), a silent transducer failure, reproducible on int8 and fp32.

Changed files: `qa/spikes/parakeet/{Dockerfile,spike.py,clips.sh}` (gitignored; force-added) · Checks: manual contract runs (missing clip → 2, `all` without clip-04 → 0 with `long.skipped`, explicit `long-vad` without it → 2, CPU image CUDA phase → 3, `download` fetches VAD and not fp32) — no saved run artefact; `check_build_context.py` OK; three images build
Fixes found and applied during the stage: base ENTRYPOINT (`python3 /work/server.py`) silently swallowed the spike — `ENTRYPOINT []` now; `--phase all` required `clip-04`; VAD not pre-fetched; fp32 fetched for CPU-only runs; empty-transcript behaviour now reported (`vad_enabled`/`reliability`)
Checklist: P11 row updated (S0-L done, decision 4 = cuda) · checklist republish pending (Mac)
Bugs filed: none (all findings were in the laptop's own spike) · Laptop fixes: none outside `qa/spikes/`
Open / needs owner: none for L1 · L1b (LFM3) and L3 (Wyoming) need their own GPU windows
For the Mac: decision 4 = cuda, ORT pin onnxruntime-gpu==1.22.0 + cuFFT/cuRAND cu12, image +884 MB (deployment, owner-approved but above §3.3), VAD mandatory, long Parakeet GPU + resident Whisper = OOM → Smart must evict before long runs

> **Commits this batch (all pushed):** `480aa6d` stage A · `202dbf7` #54 design · `8bb0b06` C1 · `2a20941` #49 B1 ·
> `a10a4e9` sanitize (rewritten by the owner as `0f3254f`) · `5d9bb1d` #54 · `6da5c0e` #49 B2 · `e281473` tools ·
> `11c8887` #54 proof · `bfa877d` B2 follow-up · `8bd45e8` mobile-native · `e250ff8` hold-to-talk · `a68ab05` C2
> proof · `196e54f` close-out · **`8d7badd` dictation-card fixes**.

## MG — GS-0 (Mac), GS-1 GPU sharing base, GS-3 dictation clean-up API (2026-10-29, DEPLOYED on the Mac 19:40 +04, container a8080f38640b — QA 1388 + 2 review rounds OK; the owner's old switch was on → migrated to **Always**, same behaviour)

Plan `docs/plans/GPU-SHARING-PLAN.md` (all decisions approved as recommended; GS-0 results in its §11). Built by
backend-dev; QA + review done, deployed. **LAPTOP REQUIRED:** rebuild/recreate the CUDA worker (need_mb, last_load_ms) and the real 8 GB swap check (guide L6). Native Mac worker restart pending (additive /health fields; the app estimates without them). Note: during a long meeting job or a live session Whisper is never evicted, so on the 8 GB card clean-ups then run with Whisper resident (slower; dictation may hit its timeout and paste as spoken) — accepted trade. The web card (GS-7, #58e), the
speech hook `for_speech` on `/v1/audio/*` (GS-2) and the clients (GS-5 Mac, GS-6 Linux core) are **not** built.

- **New:** `app/src/whisper_app/gpu_share.py` (pure `plan()`, snapshot from the worker's fresh `/health` + LM
  Studio's list, Off/Smart/Always, guards: in-flight counter around our chat calls, may-unload allowlist (empty =
  only ours), claims, 10 s minimum residency, one lock per memory domain, poll-until-free after an unload, learned
  footprints, 50-event ring), `gpu_share_api.py` (`/api/gpu-share`, `/lmstudio`, `/lmstudio/unload` with
  force + confirm), `dictation_cleanup.py` (`POST /v1/text/cleanup` + `/openai/v1/text/cleanup`: locked prompt,
  guards echo/length/language/preamble/empty, cloud refused, 409/422/502/504, server timeout).
- **Changed:** `text_models.py` (`begin_run(cfg, task=, policy=, allow=)` asks GPU sharing under the domain lock
  before the #54 load and reuses its LM Studio list; `_chat_once` counted in flight; Built-in's `unload_whisper`
  from the policy; `PUT /api/textmodel {unload_whisper}` is the one-release alias), `translate.py` (optional
  `style`, `terms_line(prefix=)`, `gpu` only when something happened), `worker_client.py` (unload **every**
  resident model by id; native `unload_model`; `need_mb`/`last_load_ms` passed through), `cleanup.py`
  (`cleanup_runs.gpu_policy`), `services.py`/`main.py`/`openai_api.py` (wiring). Workers, additive only:
  `worker/worker.py` `models[].need_mb` (estimate, `need_mb_estimated`), `last_load_ms`, `/unload` `freed_mb`;
  `worker/cuda/server.py` + `modelcache.py` `models[].need_mb`, `last_load_ms` (**laptop: build the image and
  recreate the CUDA worker to make it live; never `compose up` in `worker/cuda/`**).
- **Migration:** `unload_whisper` true → `always`, false → `off`, unset → `smart`, once, persisted on the first
  read; both keys are written together afterwards. An **older build** that writes only `unload_whisper` after this
  one ran is not picked up (the policy key wins).
- **Gates (Docker, fakes only):** `make test` **1388 passed, 1 skipped** after the code-review fixes W1–W4/S2/S4–S6 and QA BUG-2/BUG-3 + the strict `timeout_sec` (incl. QA's `test_gpu_share_qa.py`); CUDA
  suite 403 tests in the app image with a stub `faster_whisper` (2 pre-existing dashboard-shell errors, identical
  without this change); native worker 50 tests (`~/whisper-env`).
- **Live check (Mac, one call, scratch app container + scratch DB, the owner's local gemma):** `cleaned: true`,
  18.4 s (load 13.4 s), decision `fit` on unified memory (26 105 MB free vs 16 920 needed) — no swap; LM Studio
  empty afterwards. No "generating" signal exists in `/api/v0`·`/api/v1` (GS-0).

## mobile-native pass (2026-10-29, BUILT)

A touch pass at 390 px and the iPad widths, **fixes only** (no new packages, no redesign), on top of the
`mobile-native` findings: no horizontal scroll existed; the gaps were hover/touch behaviour and small targets.

- **Sticky hover** — all 56 hover-only blocks now live inside `@media (hover: hover)` (rules that mixed hover with
  a state were split, keeping the state half outside), so a tap no longer leaves a control painted. A mouse sees
  byte-identical styling; source order/specificity preserved.
- **Touch baseline** — `-webkit-tap-highlight-color: transparent` and `touch-action: manipulation` on interactive
  elements, `user-select: none` on buttons/tabs (prose stays selectable), `overscroll-behavior-y: contain` on the
  shell and `overscroll-behavior-x` on the horizontal scrollers, so pull-to-refresh cannot hijack a scroll.
- **Targets at ≤1180 px** — the top/bottom tabs 44, theme toggle 44, header Unload 40, History filter chips 40,
  the include-filtered switch 44, the Wording source pills / Test / card buttons 40, System card buttons 40, and
  the History row is one 44+ tap target (a stretched link; the row menu still wins its own taps).
- **`dvh`/safe areas** — the two remaining `vh` sheets gained a `dvh` fallback and the pair-page popover respects
  `env(safe-area-inset-bottom)`.
- **Gates:** web **51 files / 991 tests** (new `mobile-native.test.ts` pins the hover guard, the highlight reset, the
  overscroll rules, every target and the desktop sizes), `tsc` + `vite build` clean; the project's tablet harness
  `e2e-tablet.cjs` **206 checks, 0 failed**; live Chromium at 390/820/1024/1180 shows no horizontal overflow and
  desktop (1440) unchanged.
- **Still under 44 on a touch screen (recorded, not fixed):** the iPad *System tab strip* (38), several toolbar
  buttons (28–34), and the Wording model select (36). The History table at 701–1180 still scrolls sideways inside
  its card (the document does not) — the phone's two-line rows are the candidate fix.

## #49 B2 — the Add model UI (2026-10-28, BUILT)

The Wording card's Built-in panel can now add a public Hugging Face GGUF as a normal row, end to end.

- **Entry:** a quiet `Add model…` at the end of the Model row's facts line with the budget (`<n> GB of 24 GB used`);
  hidden entirely when `builtin.custom.supported` is not true (a Mac/native or pre-#49 worker).
- **Dialog** (`web/src/components/AddModelDialog.tsx`, four steps on the shipped `.li-*` modal shell, `.cm-*` only):
  source (HF; ModelScope visible + `Coming soon`), repository (**repo id or `https://huggingface.co/<org>/<repo>`,
  optional `/tree/<rev>`**; a file link and another host get their own sentences), file (single-file GGUFs, quant,
  size, arch, trained context; blocked rows greyed with the worker's reason; the first allowed file preselected),
  licence + this card (the worker's licence, the saved verdict line, `<x> GB on disk · needs a first load to size`,
  the budget *after this model*, the **pinned commit**, the required tick). The add sends the **resolved commit**,
  never `main`, never the raw field text; adding never selects the model.
- **Rows:** a `Custom` group + chip; `Download`/`Retry download`/`Cancel`; `<n>% · <x> / <y> GB`; `Remove from disk`
  (keeps the entry); `Remove from list` only when nothing is on disk; a failed or cancelled **added** download says
  so and offers `Retry download` + `Remove from list`; `Added — <model> is ready to use.` for ~10 s (and it does
  not depend on the next payload listing the row).
- **Gates:** web **50 files / 953 tests**, `tsc` clean, `vite build` OK. Live captures at 2560×1440 and 390×844,
  light + dark, steps 1–4 (`review-out/b2/`, gitignored): no horizontal scroll, the body scrolls, the footer stays,
  the 390 header keeps `Add a model` whole (it used to ellipsise to `Add a …`; fixed in CSS).
- **Live E2E (2026-10-29, deploy `51bea39d2106`):** added `Qwen/Qwen2.5-0.5B-Instruct-GGUF`
  `qwen2.5-0.5b-instruct-q4_k_m.gguf` (0.5 GB) **through the dialog** — inspect 5.9 s, licence tick, `Add model`
  → download finished in **22 s**, `Added — … is ready to use.`, the saved clean-up model stayed on the built-in
  2B. The row carried `licence: apache-2.0` (the Hub names no display name), `arch: qwen2`, a 32K trained
  context and `needs a first load to size`. Selecting it and running a clean-up on a real job returned
  **done 1/1** (the arch gate and the load path are real). `Remove from disk` kept the entry and freed the
  bytes; `Remove from list` then removed it (`custom.models 0`, `used_mb 0`); the owner's saved source was
  restored to LM Studio. Removing while the model was still resident (the runtime keeps it for its idle
  window) first answered the **older** `/text/model` 409 sentence (`… is loaded; unload it first`) instead of
  `In memory — unload it to remove it.` — the one copy inconsistency left open (D6).
- **Copy notes (owner yes/no owed, recorded in `p49-custom-models-decisions.md`):** a custom row says
  `needs a first load to size` instead of the drawn `(estimated)` figure (the worker never publishes a peak), step 4's
  `This card` line reuses the saved model's band verdict unless the file alone exceeds the card, and a few new
  connective strings (`Couldn't read the worker's answer — try again.`, `Removed — <label>.`, `Starting…`,
  `Removing…`).

## #54 — LM Studio model residency (2026-10-28, BUILT)

The Wording card's LM Studio source now manages the model the way the Built-in does, using LM Studio's own REST API
(0.4.0+). Behaviour, in order, for a **clean-up run** and for a **translation**:

1. **Free Whisper first** when the saved `Unload Whisper while cleaning up` switch is on (`POST /unload` on a native
   worker, `POST /models/{id}/unload` on the CUDA worker — that path was a no-op before and is now real). Whisper
   reloads on the next transcription. The card's **Test** never frees Whisper.
2. `GET <root>/api/v1/models`; if the configured model has **no** `loaded_instances`, `POST /api/v1/models/load
   {model}` and remember the returned `instance_id` as **ours**. An already-loaded model is the owner's: never
   loaded again, never unloaded, never given `ttl`.
3. Run the **whole** clean-up (one load/unload per run, not per batch). Our chat requests carry
   `ttl = model_idle_unload_min × 60` (default 300) **only when we loaded the model** — a safety net if our own
   unload fails, not a user-visible timer.
4. In a `finally` (success, failure, cancel) `POST /api/v1/models/unload {instance_id}` — by id, only ours, and only
   when the last concurrent hold on `(base_url, model)` ends. The unload lands while the hold and the lock are still
   held, so a new run cannot adopt a dying instance; the count is dropped in an outer `finally` so a second
   cancellation cannot leave a phantom hold.
5. A cancel or a timeout **during** the load is recovered: the load is shielded, then a shielded recovery re-reads
   the list and unloads an instance that appeared for a model we saw as not loaded (never a pre-existing one).
6. LM Studio older than 0.4.0 (`/api/v1/*` 404): exactly today's behaviour, no load/unload/ttl, reported as
   `residency.supported: false` in the probe so the card says so plainly.

- **Files:** `app/src/whisper_app/lmstudio.py` (new client: `api_root` `/v1` → `/api/v1`, list/load/unload, timeouts
  5/10/180/10 s, credentials scrubbed from every sentence), `text_models.py` (residency manager, `ttl`, probe
  `residency {supported, loaded, model}`), `cleanup.py` (run scope + the `finally`), `translate.py` (a translation
  is a residency scope too), `services.py`/`worker_client.py` (the real `unload()`), `main.py` (transport seam).
- **Card:** footer `Loaded for a clean-up and unloaded when the run ends — unless you loaded it yourself. Only the
  transcript lines go to that machine.` only when the probe proves residency; the older-server note
  (`LM Studio 0.4.0 or later is needed`, `.tmnote`) plus `Only the transcript lines go to that machine.` and no
  Whisper tick in that state; an `Unload Whisper while cleaning up` tick for LM Studio whose sub-copy has the three
  chosen states (resident figure / "up to" when not resident / no figure). A present `null` `unload_whisper` reads
  **off** (only a backend that omits the key falls back to the Built-in's value).
- **Gates:** app **1167 passed / 1 skipped / 1 known `test_mcp` failure**; web **48 files / 875 tests**, tsc clean,
  vite build OK; independent QA (own fake LM Studio on a real port) proved ownership, order, concurrency, the
  old-server path, the cancel/leak recovery and the card's tick states; a read-only probe of the real LM Studio box
  returned `residency.supported: true, loaded: false` with every model unloaded.
- **Live proof (2026-10-28, deploy `b68c8a3cb77a`; LM Studio box empty at the start):**
  `23:53:10` baseline `worker loaded_models = []`, `loaded_instances = {}`;
  `23:53:12` after a 3 s tone transcription `loaded_models = ['large-v3']`, LM still empty;
  clean-up on a real job (`POST /api/jobs/<job-id>/cleanup` → 202): **1 s** later
  `loaded_models = []` **and** `loaded_instances = {'lfm3-1.7b': 'lfm3-1.7b'}` (the app's own load);
  **24 s** run `done 1/1`; **2 s** later `loaded_instances = {}` (our unload); Whisper stayed empty until the next
  transcription, which restored `['large-v3']`. No instance existed before the run, so nothing was unloaded that we
  did not create. The test clean-up was removed and the two tone jobs deleted; LM Studio was left **empty**.
- **Not done / known:** a non-English dictation now costs a Whisper release + LM load + unload + Whisper reload;
  `supported: null` (unreachable) keeps the generic footer; nothing in the card quantifies that cost.

## #55 Linux dictate — Voice-bars tray icons + the L1-revised GTK Settings (2026-10-29, BUILT, installed)

Two approved designs implemented as drawn (`design/whisper-ui/decisions.md` 55a, `p55-mac-dictate.md` 55c-gtk
"L1 revised"); `dictate/linux/` only, no shared host/app/web file touched.

- **Icons (#55a).** The four tray SVGs are replaced with the approved Voice-bars geometry (copied, not redrawn —
  pixel-identical at 288 px under Qt), `translating` and `offline` are added, and the chooser maps six states:
  idle, recording, the transcribing dots, square + arrow while a translate take runs (also while it transcribes),
  dimmed bars + slash when the app is unreachable, bars + `!` on error. Colour is `currentColor`, so Plasma tints it;
  a duplicate main-key press is still one press. The mode comes from the take actually running, not the tray toggle.
- **Settings (#55c-gtk).** `Gtk.Stack` + `Gtk.StackSidebar` with **Connection · Shortcuts · Language & Model ·
  Recording · Paste · Access**; an `!` on Access only while the paste grant or hold keyboard access is genuinely
  missing (a missing `shortcuts.json` now reads "not measured", not a warning). A rounded status card on every page
  (running · connected · model · latency · grant · keyboard access · the two KDE chords · Test connection) and the
  design's rounded grouped boxes (`Gtk.Frame.wd-group` > `Gtk.ListBox.wd-boxed`, inset hairlines via
  `set_header_func`), switches for the on/off rows, **Close / Apply** with Apply staying open (KDE convention).
  Close still **hides** and never destroys (the 29 Oct fix); Apply restores the connection card; reopening re-reads
  every field so an abandoned edit can never be saved later. Every #42d/#45h/C2 field and sentence is kept.
  The window is **692 px** wide (500 content + a 168 px sidebar; a stack sidebar cannot fit 500), height unchanged,
  no page needs the old 768 px scroll. CSS is the approved sheet in one provider at APPLICATION priority; the only
  substitution is the status green/amber pair (the approved `@success_color` measured **1.99:1** on light), with the
  mockup's own `#1d7a3c`/`#a25a00` light and `#5fd38d`/`#f5b356` dark pairs — **4.60–9.90:1** across Breeze light,
  Adwaita light/dark and the owner's palette. Subtitles 4.94 / 6.64 / 6.20.
- **Tests:** native **406** (incl. a 27-check Broadway probe: pages/fields, rounded tree, page heights ≤ 500, status
  card, `!` states, switches→config, Apply stays open, Apply re-probes, Close hides, reopen re-reads, dark switching,
  ATK names, the poll stopping on hide), `--self-test` **82**, `test_dictate.sh` **108**, installer **315**.
- **Probe-safety incident (recorded):** a review probe called `core.sandbox().__enter__()` without holding the
  generator, so `Config.save()` wrote the owner's real `dictate.conf` once (it reset `PASTE_CHORD`; restored to
  `shift+insert`, the value the last real paste used). The probe harness now holds the sandbox across the whole run
  and fails loudly if `HOME` is not inside it; the real file's md5/mtime are unchanged across the direct probe and the
  full suite.
- **Owner-verified (2026-10-29):** he opened the new Settings window on his own desktop and said **"it looks fine"** —
  no defects reported (KWin decorations, Breeze at his font size/scale and the six pages all accepted) — and the **tray
  icon on his real Plasma panel is fine** too (the six Voice-bars states), which closes the icon job; no light/dark
  panel capture is owed any more.

## Hold mode: every take ends ready for the next press (2026-10-29, BUILT, live)

Owner report: after the first take the chord stopped working; a chord edit needed an app restart, then worked once.
Reproduced live in hold mode: every later press logged `hold: the dictate chord arrived while done-pasted; ignored`.

- **Root cause:** `_apply_result` leaves `state` at the result (`done-pasted`, `nothing-heard`, …) and only *arms* a
  pill hide; nothing reset it, and `_listener_pressed` required `idle`. The KDE `--toggle` path ignores the state,
  which is why toggle kept working. Every terminal state was affected (17 of them).
- **Fix:** `_listener_pressed` blocks only the live states (`listening`, `transcribing`, `limit-reached`), the same
  rule `_toggle` uses, and settles a finished result (`_settle_result`: idle, clear the dwell, refresh the tray) —
  also from `hide_pill`/`collapse_pill` and immediately under `--no-pill`. **Latch:** a chord stays latched only
  while its **main key** is down, so a lost modifier key-up cannot wedge it; a duplicate main-key press is still one
  press. The chord **watch was already correct** — a chord-only edit restarts the running listener (proved before
  the fix); what the owner saw was the stuck state, and a restart only "fixed" it by resetting to idle.
- **Tests (red first):** 11 new failures before the change (the repeat-press subTests across 8 terminal states, the
  hide/collapse settle, the missed-modifier latch); the chord-change restart test passed before and after. Now
  **397** dictate tests OK, self-test 82, `test_dictate.sh` 108, installer 315, helper 65.
- **Live proof (hold, installed build, pid 3250766):** **three takes in a row** (no ignored press), then a chord
  change to `Meta+Shift+D` **without a restart** → two takes fired on the new chord, the old `Meta+Ctrl+D` did
  nothing; restoring `Meta+Ctrl+D` fired again without a restart. Session left in **hold** (ready, 10 devices).

## Dictation card fixes (2026-10-29, BUILT, live)

Three owner-reported defects, each reproduced on the live app/session before the fix.

- **A — "Not set" and a save that never confirmed.** Root cause: in hold mode the hidden `.desktop` entries are
  deliberately chord-less, and `status_json()` published the chords from those entries only, so `/api/dictate`
  carried `{dictate: null, translate: null}` even though `shortcuts.json` had them. The card then showed "Not set"
  and its save-confirmation loop waited for a pair that could never arrive. Fix: `published_chord` publishes the
  entry's chord when it is valid, else — **in hold mode only** — the state file's, else null (Press mode keeps the
  entries as the truth, so a turned-off install never offers a chord that starts nothing). The card also gained a
  wall-clock give-up: after 10 s an unconfirmed save reads `Saved — the app hasn't confirmed it yet. Reload the
  page to check.` (the old `Saved on this machine — …` sentence was folded into it).
- **B — the mini app looked closed after a mode switch.** The Settings window was **destroyed** after a save, which
  could take the app's last window and let Gtk.Application quit. Now the window hides on close (`delete-event`,
  the GTK3 mechanism — `set_hide_on_close` is GTK4 and absent here), only `quit_app` destroys it, and a successful
  mode change keeps the window open with `Saved — Shortcut mode is now Hold to talk.` / `… Press to start and
  stop.`; reopening re-reads the files so a hidden window cannot save a stale form.
- **C — seven identical dead LFM3 rows.** Empirically settled: the vendored llama.cpp **cannot** load `lfm3`
  (`llama_model_load: error loading model: unknown model architecture: 'lfm3'`, with the real
  `LiquidAI/LFM3-1.7B-GGUF` Q4_K_M file in a one-off GPU container). The arch table was right; the dialog now says
  so once, above the list, and offers a way forward:
  `This worker's llama.cpp can't load any file in this repository (lfm3). It supports Qwen, Llama, Gemma, Phi,
  Mistral and the other families it was built with.` + `Try Qwen2.5 0.5B` (fills the repo field with
  `Qwen/Qwen2.5-0.5B-Instruct-GGUF`). Only when **every** file is blocked by arch; other dead ends get no note.
- **Verified live:** the card shows `Meta+Ctrl+D · Meta+Alt+T` in both modes; a chord changed **from the card**
  saved in 2 s (toggle) and 4 s (**hold**) and survived a reload; `/api/dictate` published the held chords; the app
  process stayed alive across two mode switches (only the intentional uninstalls sent signals); the LFM3 dialog
  showed the note, 7 disabled rows, Continue off, and the example action landed on step 2 with the repo filled
  (2560 + 390 captures). Gates: installer **315**, dictate **389**, self-test **82**, `test_dictate.sh` **108**,
  web **51 files / 998**, tsc clean.

## C2 — hold-to-talk wired into Settings and the installer (2026-10-29, BUILT)

The listener from C1 is now a real, selectable mode. **Toggle stays the default**; hold is a choice in the app's
Settings (`Shortcut mode · Hold to talk / Press to start and stop`) and via the one-click Enable flow
(`POST /api/dictate/actions {action:"enable", mode:"hold"}`).

- **One owner per chord.** In hold the installer writes the two hidden `.desktop` entries **without**
  `X-KDE-Shortcuts` and **only after a confirmed release** of KDE's grabs (`setShortcut … 0` sent
  unconditionally, the reply/read-back checked, the saved override forgotten); if the release cannot be
  confirmed it writes `mode: toggle, requested: hold`, keeps the chorded entries, rebinds, and says so — never
  "chords released". Toggle restores the entries and rebinds; before rebinding it waits (≤6 s) for the app to
  report the listener stopped, so a live take cannot be stopped by KDE's own `--toggle`.
- **Keyboard access.** A `permission` step (after `packages`) checks the `input` group **and** a readable
  keyboard (the listener's own `KEY_A/Z/ENTER` rule), attempts one `usermod -aG input` through the existing
  elevator when hold is wanted without access, then honestly falls back to toggle (the group needs a sign-in).
- **State** lives in `~/.local/state/whisper-asr/shortcuts.json` (0600, atomic, installer-only):
  `{mode, requested, chords, hold_available, written_at}`. A chord-only edit keeps the current mode; only
  `enable` honours a remembered `requested: hold`. `turn_off` writes toggle; `uninstall` removes the file.
- **API:** `GET /api/dictate` adds `shortcut_mode`, `hold_available`, `chords_owned` (`listener` only while the
  listener is ready), `listener {state, devices, reason}`; `POST /api/dictate/actions` accepts `mode` (422
  otherwise) and a mode-only `set_shortcuts`.
- **Copy:** hold hint `Hold <chord> and speak — let go to stop. The keys still reach the app you're in.`;
  toggle hint `Press <chord> to start, press again to stop.`; no access `Whisper Dictate can't read the keyboard
  on this machine …`; listener failed `Hold to talk isn't running — <reason>. …`; KDE refusal
  `Hold to talk couldn't take over the shortcut — Dictation stays on Press to start and stop.`
- **Gates:** installer **308**, helper **65**, dictate **383**, self-test **82**, `test_dictate.sh` **108**, app
  dictate/host **205** (+ full suite 1192/1 skipped/1 known `test_mcp` at the app half).
- **Live proof (2026-10-29, app `32b21f04b71b`, the owner's own session):** enabling hold through
  `POST /api/dictate/actions {action:"enable", mode:"hold"}` wrote the chord-less entries, **confirmed** KDE's
  release (`shortcuts: KGlobalAccel released the chords`) and the state file; `/api/dictate` then reported
  `shortcut_mode: hold`, `chords_owned: listener`, `listener: {state: ready, devices: 10}`. A kernel-level
  press-and-release of the real chord (a virtual keyboard, no KDE) produced exactly:
  `01:36:00 take started (mode dictate)` · `hold: dictate chord held` → `01:36:02 hold: dictate chord released
  (key-up)` · `recording stopped after 1.7s` → `POST /v1/audio/transcriptions -> 200` (silence: "nothing was
  heard"). Switching back waited for the listener to stop, rebound KDE and returned `shortcut_mode: toggle`,
  `chords_owned: kde`.
- **Operational rule learned here:** the host helper is a **long-running shell process**; editing
  `worker/host-helper.sh` under it leaves it executing a mixed script (the first hold attempts silently dropped
  `mode`). Restart `whisper-asr-helper` after changing either script, and restart the dictation app after the
  installer updates its files.
- **Still needs a human:** the `pkexec` password window, `usermod -aG input` + sign-out, and the look of the new
  Settings row on the owner's Plasma theme.

## C1 — evdev press/release listener for true hold-to-talk (2026-10-28, BUILT, no UI)

Stage C1 of the native hold helper. **No Settings row yet** (C2); the mode is read from
`~/.local/state/whisper-asr/shortcuts.json` only, and nothing writes that file until C2 hands the chord over.

- **`dictate/linux/dictate_evdev.py`** (new, pure stdlib, no GTK): the key table (verified against
  `/usr/include/linux/input-event-codes.h` and against `parse_chord`'s vocabulary in **both** directions),
  device scan (`EV_KEY` + `KEY_A/Z/ENTER`, `O_RDONLY|O_NONBLOCK|O_CLOEXEC`, **never `EVIOCGRAB`**), a
  `ChordMatcher` with a **global per-key refcount across devices** (this box reports one keystroke on two fds —
  two NuPhy devices, three Razer dongles and a RustDesk UInput keyboard all look like keyboards), autorepeat
  ignored, release only on the main key, **per-chord latch**, `SYN_DROPPED` flush, `ENODEV`/missed-up recovery,
  and two bindings (dictate/translate); an `EvdevListener` thread with a real `select` loop, self-pipe wake,
  partial-read buffering and a 2 s hotplug rescan that only opens new paths.
- **`whisper-dictate`**: lazy import, listener started only when the state file says `hold`, events marshalled
  through `GLib.idle_add`, `_hold` is now an owner string (`bubble`/`listener`), a failed start is retried every
  30 s without rewriting `listener.json`, `listener.json` health (0600, atomic), quit notification only when a
  listener actually ran, and `--listener-probe [--seconds N]` (enumerate/print events, starts no take, types
  nothing).
- **Installer**: `worker/dictate-install.sh` now installs `dictate_evdev.py` beside the core (a missing module
  silently dropped hold mode before).
- **Gates:** dictate suite **366 OK**, `--self-test` **82 passed**, portal bus **2 OK**, `test_dictate.sh`
  **101 passed**, installer **256 passed**, host helper **58 passed**. A live `--listener-probe` enumerated 10
  keyboards read-only (no grab, no take, exit 0).
- **Open / C2 must-do:** the chord ownership switch (KDE stops owning the chord in hold mode), the Settings
  row + card states, the app `/api/dictate` mode field, and `dictate.sh`'s "hold needs the app" note. Security
  note: the `input` group lets any process of this user read every keystroke; the listener is user-space,
  read-only, no grab, no daemon — the README says so. Not live-tested with a real chord press (the owner's
  probe is the safe check).

## #49 B1 — custom GGUF models from Hugging Face: worker + app API (2026-10-28, BUILT, no UI)

Stage 1 of #49 (design approved 2026-10-26, 49a–49g + Q1–Q8 all "recommended"; owner addition: the repo field
accepts an id **or** a `https://huggingface.co/<org>/<repo>` URL, optionally `/tree/<rev>`). **No web UI yet** —
that is B2. Weights are downloaded at runtime into the text-models volume; nothing enters the image or the host.

- **Worker** (`worker/cuda/textcustom.py`, new): `parse_repo` (id / URL / `/tree/<rev>`, trailing `/`, `.git`) with
  three distinct refusals (file link, other host, malformed id); an HF client (`/api/models/<repo>[?revision]`,
  tree with LFS `oid`=sha256) over `requests.Session(trust_env=False)` with an explicit ≤5-hop redirect loop that
  host-checks **each** `Location` before fetching (huggingface.co / `.hf.co` suffix only), identity encoding, a
  12 MiB JSON cap, and ranged reads that require `206` + `Content-Range` at the offset; a GGUF v2/v3 KV reader
  (arch-prefixed keys, 2 MiB budget); a `custom.json` store (0600, `RLock`, tmp+fsync+replace, unknown keys kept,
  corrupt JSON read as empty) and `inspect`/`add`/`remove_from_list`/`usage_mb`.
- **Arch gate is the image's own**: `SUPPORTED_ARCHITECTURES` (153 names) is derived from the built
  `libllama.so` (`LLM_ARCH_NAMES`, llama.cpp 0.25.3 / lib 0.5.0 inside `llama-cpp-python 0.3.36`) plus 5 names the
  linker folded into longer strings; `ArchTableTest` re-derives it and fails on drift. A child-process
  `vocab_only` probe runs after a download: exit 0 = ok, 3/abort = **refused** (file removed, refusal persisted),
  2/4/timeout = **unavailable** (file kept — a timeout is never a verdict).
- **Routes**: `POST /text/custom/inspect`, `POST /text/custom/model` (202 started / 200 already-listed or
  download-busy + `warning`), `DELETE /text/custom/model?model=`. Caps 12 GiB/file, 24 GiB total, 5 models
  (`TEXT_CUSTOM_MAX_FILE_MB/_TOTAL_MB/_MAX_MODELS`). `POST /text/context` on a `vram_unknown` custom row is
  **409 `context_unknown`** (nothing changes). Custom rows appear in `/health` `text_model.models` with
  `custom:true`, appended after the built-ins, never `Suggested`, `suggest_min_total_mb: 0`,
  `min_total_mb` = file size, `vram_unknown`/`estimated` with null peaks; a `text_model.custom` block carries
  `supported/used_mb/total_mb/models/max_models/max_file_mb/free_disk_mb/supported_architectures`.
- **Downloader**: the weights URL uses the **pinned revision** (not `main`), a custom row may download on an `off`
  band (Q5), and a refused/`unwritable` path produces `Couldn't write the file — …` / the arch sentence.
- **App** (`worker_client.py`, `services.py`, `text_models.py`, `textmodel_api.py`): three passthroughs (60/180/30 s;
  `_text_strict_or_raise` keeps a 409's body), `inspect` forwarded verbatim, `add` answers 202 only when a download
  really started and forwards the worker's `warning`, `remove` refreshes `/health` and returns `state()`; adding
  never writes `builtin_model`; `custom-…` keys accepted by `PUT /api/textmodel` and `max_length` raised 32 → 64;
  a worker without the routes (Mac/native/pre-#49) publishes `custom.supported:false`; a no-worker app answers
  **503** (the three methods now exist on `NoWorker`). `push_context` treats `context_unknown` as "save it,
  `context_pending`" instead of a failed save.
- **Gates:** worker **395 tests OK**; app **1114 passed / 1 skipped / 1 known `test_mcp` failure** (full suite),
  `test_text_models.py` **117+ passed**; `docker compose config --quiet` OK. Live API QA on a throwaway worker
  (real 0.4 GB Hub model) — see the QA section below.
- **New copy (truthful, shipped; owner yes/no owed):** the file-link and other-host refusals, `no_sha`,
  `tick`, `volume`, `on_disk`, the two inspect `warnings[]`, `context_unknown`, the load-failed sentence, the app's
  worker-update/504 sentences. All are recorded in `design/whisper-ui/mockups/p49-custom-models-decisions.md`
  ("Build notes — 2026-10-28").
- **Known limits:** a custom model's footprint is unknown until its first real load (only a size lower bound is
  gated), `inspect` reads at most 12 GGUF headers, and a non-LFS GGUF cannot be checksum-verified (refused).
- **Deploy note:** the worker bind-mounts every module, so a **container recreate** is enough for the tree; the
  published `whisper-asr-cuda-worker:latest` still lacks `textcustom.py` until it is rebuilt (remote installs from
  that image would not have #49). **Next:** LM Studio residency (#54), then the B2 web dialog/rows.

## Stage A — #47 polish (2026-10-28, BUILT, uncommitted at writing)

The two gaps the #47 live run left open. Owner: "no invented copy" for the warning — the worker's own sentence is
rendered verbatim.

- **A1 — the per-run warning is published and rendered.** `cleanup_runs` gains `risk INTEGER NOT NULL DEFAULT 0` and
  `warning TEXT` (idempotent `PRAGMA`/`ALTER` loop, old rows read `0/NULL`, every other column preserved). `_new_run()`
  stores `cfg["risk"]`/`cfg["warning"]`; `_latest_run()` (one query, same `started_at DESC, id DESC` order as the run
  log) feeds `_public(..., run=...)`, so **single-job reads** carry three new fields and the jobs list stays cheap:
  `run: {model, provider, status}` (the newest attempt — `start()` keeps the copy's `provider`/`model` while a copy
  exists, `keep_copy`), `risk: boolean`, `warning: string|null`. `risk`/`warning` are true only while that run is
  `running`/`done`; a `failed`/`cancelled` attempt publishes `false/null` and its own `error` tells that story.
  Published on the POST response, `GET /api/jobs/{id}`, the 1.5 s cleanup poll and SSE.
- **Web:** `Cleanup.run`/`risk`/`warning` in the type + `normaliseCleanup` (a `null` `run` falls back to the old
  fields); the job page's picker now prints the **running run's** model (`cleanup.run`) instead of the copy's, so the
  sentence and the label agree; one `CleanupRisk` component (shared, in `ExportBar.tsx`) renders the sentence verbatim
  on the job page (inside `.actsbar`) and the pair page (a sibling after `.paneltools`, so the empty live region adds no
  gap). A permanently mounted `role="status" aria-live="polite"` region, `aria-hidden` icon, 12 px `--text`
  (**18.08:1 light / 15.26:1 dark**), no colour-only signal.
- **A2 — the migrated-download sentence was untrue.** It claimed clean-ups still ran on the retired Qwen2.5 while the
  target row was downloading; in fact `run_config` refuses with `Download the built-in clean-up model first` until the
  row is installed. Now: `Downloading qwen3.5-2b… clean-ups can't run until it is ready.` — and only when the **saved
  source is Built-in** (`migrationLine(b, m, savedSourceIsBuiltin)`), because with LM Studio/Ollama/cloud selected
  clean-ups run fine. `legacyName()` deleted (no caller left).
- **Gates:** app full suite **1 failed, 1114 passed, 1 skipped in 547.91 s** (only the known
  `tests/test_mcp.py::test_document_instructions_and_save`), `test_cleanup_runs.py` **26 passed**; web **48 files /
  864 tests**, `tsc -b --noEmit` clean, `vite build` 229–401 ms. The reviewer's 2 mandatory findings (picker/run
  mismatch, A2 truth) and W5 (empty live-region gap) are fixed and re-verified by QA; QA added 10 independent app
  tests + 12 web tests (throwaway, not committed).
- **Open:** the line is full-width under the toolbar at 2560 px (x=13) while the picker is at x≈808 — it reads as
  "this bar's warning", not literally under the picker; correct at 390 px. Not browser-captured yet (deploy pending).

## #47 — built-in text-model registry (2026-10-28, BUILT, LIVE)

Design approved 2026-10-26 (47a–47i, Q1–Q5); implemented in all three layers in the working tree. The live
**worker runs it** (recreated 16:43 by the parallel slim-image session) and the live **app was rebuilt on it at
17:25:46** (`82a34e02841d`, after a first deploy at 17:12:12) when the owner hit the old
`builtin_model must be one of 3b, 7b` validator — see
"the Wording card now accepts the worker's model keys" below. **Not committed at writing.**

- **Worker** (`worker/cuda/`: `textmodels.py`, `server.py`, `textruntime.py`, `textdownloader.py`) — a **5-row registry**
  (Qwen3.5 2B/4B/9B, Qwen3.8 4B/9B distills); the Qwen2.5 rows are gone and their old keys are **aliases to
  `3.5-2b`**. `suggested` is **computed by the worker** (2B on this 8 GB card) and that row is published first.
  `/text/context` accepts **8192–65536 in 256 steps**, snaps down, never clamps, `400` outside, and `507` keeps the old
  context with `peak_mb/need_mb/free_mb/whisper_mb/released_mb/max_fitting_n_ctx/band/holders/message`; the optional
  `model` makes the fit cost the row that will actually load. `/text/generate` halves the reply budget for
  `requires_strip` rows, strips a **leading** thinking block, sets `stripped` only when one was removed, `502` on
  `StripFailed` and on an empty answer. `_gate()` refuses every row below its own floor with
  `<label> needs at least N GB VRAM — this card has X.X GB.` Block: `n_ctx_min/max/step`, `max_fitting_n_ctx`,
  `suggested_reason`; row: `key/disk_mb/kv_mb_per_1k/suggested/allowed/community/experimental/languages/
  thinking_default/requires_strip/suggest_min_total_mb`.
- **App** (`text_models.py`, `textmodel_api.py`, `worker_client.py`, `services.py`) — keys come **from the worker** (no
  hardcoded pair). Legacy `3b`/`7b`/`qwen2.5-*` migrate to `3.5-2b` **only when the worker lists `3.5-2b`**, so a Mac
  or a pre-#47 worker keeps its legacy key and keeps working; `migrated_from` reports the move, `model_missing` a
  saved key no longer listed. Context 8192–65536, snapped, pushed **with the model key**, then stored. A blocked row
  stays saved (`200` + `disabled_reason` + `unverified_on_card`) and only an **explicitly picked** model
  (`model`/`provider_id`) may run one (with `risk`/`warning`); automatic clean-ups still refuse.
- **Web** (`components/TextModel.tsx`, `lib/vram.ts`, `api/client.ts`, `styles.css`) — the worker's order; `Suggested`
  straight from the payload; one reason line per cause (9B sentence merged); `experimental` /
  `Community distill · English only` only on the reasoning distills, never on a blocked row; `Remove from disk`
  (`Frees X GB. Your settings and the choice stay.`, loaded → `Unload`, downloading greyed); `Custom…` panel with a
  free-VRAM-with-unload verdict (`both models fit` / `fits after Whisper is unloaded` / `needs X GB — this card has
  Y GB` with `Apply` off), the `max_fitting_n_ctx` hint, `507` keeping the old context plus `Turn on Unload Whisper` /
  `Use a smaller context`, `422` as a field error, `model_missing`, and the phone rules.
- **Live worker (2026-10-28 16:52 +04):** `/health` shows **5 rows**, `3.5-2b` **suggested**, both 9B rows
  `allowed:false` (`min_total_mb 12000`), `n_ctx_min/max/step` **8192/65536/256**, 2B **installed** (`disk_mb 1222`).
  **The app container was rebuilt on these changes at 17:12:12 +04** (see the Wording-card section). The 2B's
  footprint was then measured on this card — see "Measured on this card (2026-10-28)" below.
- **Measured on this card (2026-10-28):** llama.cpp (llama-cpp-python 0.3.36) loading `text-qwen3.5-2b-q4` and
  answering one clean-up batch, `nvidia-smi` used above the 205 MB idle baseline on the 8 188 MB RTX 4070 Laptop:

  | n_ctx | 8 192 | 16 384 | 32 768 | 65 536 |
  |---|---|---|---|---|
  | used over idle | **1 840 MB** | **1 936 MB** | **2 234 MB** | **3 194 MB** |

  8K → 64K adds 1 354 MB, i.e. ~24 MB per 1 024 tokens — roughly half the 48 MB the registry assumed, which
  overstated the real cost by 0.3–1.6 GB. That row's `kv_mb_per_1k` is now **24** (`kv_mb` 192 / 384 / 768);
  `base_mb` stays the conservative 1 750 against a ~1 647 MB measured intercept, so the predicted peaks
  1 942 / 2 134 / 2 518 / 3 286 stay 100–290 MB **above** the measurement. The 4B, 9B and 3.8 slopes are still
  **estimates** (only the 2B has run on a real GPU) and are deliberately not scaled from it, so the pre-flight
  stays conservative for those rows; a real load of one should replace its figures.
- **Gates (2026-10-28):** worker `Ran 278 tests … OK` (277 + the measured-slope test); app
  `1 failed, 1092 passed, 1 skipped` — only the known
  `tests/test_mcp.py::test_document_instructions_and_save`; web 48 files / **844 tests**, `tsc -b --noEmit` clean,
  `vite build` OK.
- **Deviations:** (1) the design's 4B illustration `~4.2 GB at 16K · ~5.8 GB at 32K` is unreachable
  from `base_mb 3170` + `kv_mb_per_1k 64` (~4.1 / ~5.1 GB); the card computes from the payload, as 47g's slope rule
  requires, and the 4B slope is **estimated, not measured** (only the 2B ran on the real GPU). (2) the 47g 507
  sentence ships as `Not enough VRAM for a 64K context: it needs 3286 MB and this card has 3242 MB free after
  unloading Whisper.` — same information in MB, naming the free figure after the unload. (3) the range hint reads
  `8K to 64K — the worker's maximum`, not the mockup's `— this model's own maximum` (D3 caps at 65 536).
  (4) `safe_batch_chars` is still strip-unaware: a 3.8 row at an 8K context can `413` a full 6 000-char
  batch (the app still batches 6 000). (5) the two new `502` sentences (a reasoning model that only thought; an empty
  answer) are not in the design, reachable only on the 3.8 rows. (6) `migrated_from` is per-process (no DB flag), so
  the card's download line disappears on restart. (7) `worker/cuda/Dockerfile.api` is **another session's**
  slim-image work, not #47 (the compose/agent edits beside it look like the same work).
  **Owner answers 2026-10-28:** the **Arabic quality concern is accepted** — his mixed colloquial/MSA audio was
  normalised correctly, so `3.5-2b` stays Suggested with no prompt change; **deviations (1)(2)(3)(5) stay as
  shipped**, because the computed/truthful wording wins over the drawn copy wherever they disagree. Still open:
  (4) the strip-unaware batch size, and (6) the per-process `migrated_from` latch. Both are recorded in
  `design/whisper-ui/mockups/p47-registry-decisions.md` under "Owner answers — 2026-10-28".
- **Next:** **#49** custom Hugging Face GGUF models (design approved, in build).

## #47 — live verification and quality gate (2026-10-28, this session)

- **Deployed and live:** app `82a34e02841d` (created 17:25:46 +04, image `whisper-asr-app:latest`, its
  `whisper_app/text_models.py` byte-identical to `HEAD` at the time of writing) and worker `a74fafb34902`
  (restarted 18:0x +04 for the measured numbers). `GET /api/textmodel` → `ready: true`, `model: 3.5-2b`,
  five rows in the worker's order, `3.5-2b` `suggested`, both 9B rows `allowed: false` with
  `qwen3.5-9b-instruct needs at least 12 GB VRAM — this card has 8.0 GB.`, `n_ctx_min/max/step` 8192/65536/256,
  `context_options` 8 192 / 16 384 / 32 768 costed 192 / 384 / 768 MB. Live `n_ctx` 32 768, `active` on the
  32K preset, `context_pending: false`. The served bundle carries the new card copy (`both models fit`,
  `fits after Whisper is unloaded`, `Turn on Unload Whisper`, the `n_ctx must be between` sentence).
- **Measured on the failing-live-device path:** `POST /text/context` 8K → 64K on the live worker, then
  `POST /text/generate` each time: 1.2 s per call at 32K/64K, model+n_ctx 1 840 / 1 936 / 2 234 / 3 194 MB
  over idle (table above), `/text/unload` back to 205 MB, context restored to 32 768.
- **Quality gate through the app (not just the worker):** a real 19 s job (`<job-id>`)
  cleaned with Built-in → `cleanup.status: done`, `provider: builtin`, `model: qwen3.5-2b-instruct`,
  1 batch, 0 failed, 1.15 s. Direct prompt checks: English messy lines were punctuated/capitalised, the
  duplicate "the the" dropped, `[n]` numbers and meaning kept. **Arabic:** punctuation and phrasing were
  cleaned, but the 2B rewrites Egyptian colloquial into MSA and in one line shifted the person
  (`ممكن تبعت` → `يمكنني إرسال`, "can you send" → "I can send"). Meaning-changing rewrites on Arabic are an
  **owner call** — the old 3B was never compared, and the 2B is the Suggested row.
- **Known, unchanged:** a worker restart resets `n_ctx` to its boot default while the app keeps the saved
  preference (`context_pending: true` until someone re-applies it — the owner's 32 768 was re-applied after this
  restart). `safe_batch_chars` is still published strip-unaware, so a 3.8 row at an 8K custom context can 413 a
  full 6 000-character batch. `risk`/`warning` from a per-run blocked pick are computed but not yet rendered.
- **Parallel session:** `#50 S4/S5` (the 6.12 GB slim worker image) and a deploy/verify pass of #47 were done by
  another session in this same working tree (`80ee161`, `28ac388`, `df735e9`, `50ca3cb`); `#47`'s own code is
  `7971412` + `5f721e4`. Nothing of theirs was included in those two commits.

## #50 S1 — remote worker setup: backend + agent script (2026-10-28, BUILT, uncommitted)

Stage S1 of #50 (design approved 2026-10-26: 50a = C, print-only packages, app-issued token, `WHISPER_BIND` +
token, 50i live progress). **No web UI yet — that is S2.** Backend and the agent script only; nothing was
restarted or rebuilt, so the live app still predates it.

- **New module** `app/src/whisper_app/worker_setup.py` (router + in-memory setup store, wired in `main.py` as
  `app.state.worker_setup`). Routes: `POST /api/workers/setup` (201 `{id, code, expires_at, command, app_url,
  plain_http, note}`), `GET /api/workers/setup/{id}` (the 1 s progress poll for 50i), `POST
  /api/workers/setup/{id}/cancel`, `POST /api/worker/pair` (machine-facing: the code pairs once, then the issued
  token), `GET /api/worker/install.sh`.
- **Code**: 4 letters + `-` + 4 letters/digits, no `I`/`O`, **30 minutes, single use, in memory only**; never
  equal to `WORKER_TOKEN`; never logged, never in a progress payload. Pairing is rate limited per address
  (30 **code** calls/min, constant-time compare); a valid issued token is exempt (a real install ticks ~1/s) and
  a wrong one is still counted.
- **Token**: the first callback consumes the code and gets a fresh app-issued token (43 URL-safe chars); later
  callbacks send `X-Worker-Token`/`Bearer`. `phase:"ready"` + a URL is **verified from this app** (token-
  authenticated probe, twice) before the worker row is created — never as the default (50d). The probe must show
  a worker (a JSON 200 from `/v1/models`, or a `/health` that named something), and its four failure modes have
  four sentences (`401` rejected token / unreachable / `5xx` / "not a worker"). Probe fails → no row, phase
  `failed`, `verified: false` and that sentence in the answer. `done`/`failed`/`cancelled` are **terminal** and
  the store keeps at most **20** setups (finished first, then the oldest waiting); the rate limiter remembers at
  most **2048** addresses and drops entries whose newest hit left the window (W3). A bad `phase` is answered
  `422` before the code is consumed; `ready` does not advance the step until the app has verified the worker.
- **Loopback refusal** (`409` before any command is printed): `APP_BIND` is loopback and no proxy → names
  `APP_BIND=0.0.0.0` / `make up`; page opened at localhost/a container alias → asks for the LAN address. Behind
  `app-tls`, `deploy/nginx-tls.conf` now forwards `$http_host` so `:8443` survives (needs a `make tls` reload).
- **Auth**: `POST /api/worker/pair` and `GET /api/worker/install.sh` are exempt from the optional access password
  (`AccessAuthMiddleware._exempt`, exact paths) — an installer on another machine cannot answer a prompt.
- **Agent script** `worker/agent/install.sh` (+ `worker/test_agent_install.sh` **52 checks** and
  `worker/test_agent_install_qa.sh` **4 checks**, both green under `sh` on the host and in
  `whisper-asr-app:latest`): POSIX `sh`, `--code/--app/--repo/--port/--allow-packages/
  --uninstall/--purge/--dry-run`, checks Docker + compose + daemon + driver ≥ 525 + nvidia runtime + disk + port
  (Linux) or Python ≥ 3.9 + disk + port (macOS), writes `worker/cuda/.env` **0600**, `compose up -d`, waits for
  `/health` **with** the token, `POST /download` and reports a live `pct`/MB tick per poll (the nested
  `"download":{…}` object is isolated before its fields are read), `/v1/models`, reports `ready` with its
  address; print-only packages by default; one clear sentence per failure (also sent as `phase:"failed"`);
  idempotent re-run and `--uninstall` that keeps models/data. Baked into the image (`COPY worker/agent ./agent`,
  dev bind mount added).
  **C1 (review 2026-10-28):** it never adopts the worker already on the machine — an existing
  `whisper-asr-api` container/project on another port stops the run with that sentence, the same port means
  "update in place", and any other `--port` writes its own `WORKER_NAME=whisper-asr-api-<port>` /
  `WORKER_PROJECT=whisper-asr-<port>` into the `.env`. **W1:** a `.env` it did not write is kept as `.env.bak`
  first; the write is atomic and the caller's `umask` is restored. **W2:** the `ready` callback allows 60 s (the
  app verifies the worker before answering). `--help` now prints from the script, so it works under `curl | sh`.
- **Tests**: `app/tests/test_worker_setup.py` **36 passed** + `test_worker_setup_qa.py` (the QA's independent
  file) **12 passed**; `test_workers` + `test_auth` + `test_worker_dashboard` **133 passed**; **full app suite
  1065 passed / 1 skipped / 1 failed** (only the known `test_mcp` `record-transcripting` failure).
  `worker/test_agent_install.sh` **52** and `worker/test_agent_install_qa.sh` **4** checks green. A throwaway
  container on `127.0.0.1:8098` (`app/src` mounted, no live container touched) was driven with `curl` through
  the whole flow: the loopback `409`, `201` + code, the served script (`text/x-shellscript`, `no-store`,
  `sh -n` OK), pair → token, the same code → `409`, the progress payload, `ready` for a dead port →
  `verified:false` + no row, cancel. Docs: `docs/API-CONTRACT.md` → "Remote worker setup (#50 · S1)",
  `worker/cuda/README.md` pointer, one `README.md` line.
- **Not verified / known gaps**: no real second machine existed, so the CUDA install path ran only against
  stubbed `docker`/`curl`/`nvidia-smi` and a fake checkout; **`whisper-asr-api:local` is not distributable yet**
  (it derives from `whisper-asr:cuda`), so a fresh machine without either image is told so instead of installing
  — **S3 below makes a published tag usable (`--image`)**; the setup store is in memory (an app restart cancels
  an in-flight setup); the web half was S2, since built.

## #50 S3 — a published image can be plugged in (2026-10-28, BUILT, uncommitted)

The owner publishes the worker/app images himself; this stage makes a published tag usable without blocking on
it. **Nothing was committed, rebuilt, restarted or pushed**, so the live app still serves the previous
`install.sh` and the live worker still runs `whisper-asr-api:local` (its compose resolves `WORKER_IMAGE` unset,
so it is unchanged).

- **Agent** `worker/agent/install.sh`: `--image <repo/name:tag>` (env `WORKER_IMAGE`), validated as an image
  reference (charset + 255-char limit, so a pasted blob never reaches the `.env` or a command line) and written
  into `worker/cuda/.env` as `WORKER_IMAGE=…`. With it the agent runs `docker compose pull whisper-asr-api` and
  then `up -d --no-build`, and **never builds**; a failed pull is one sentence naming the registry/login, and a
  checkout whose compose file predates `WORKER_IMAGE` is refused (pulling a published image and then starting the
  local one would look like success).
  Without it the path is the old one plus one honest line ("a fresh machine can't build
  `whisper-asr-api:local` — pass `--image`"). A machine with neither local image now gets a sentence naming
  `--image` (it used to say `docker save`). `--uninstall` also recognises the published image; on macOS
  `--image` is reported as ignored (the native worker runs from the checkout).
- **Compose**: `worker/cuda/docker-compose.yaml` → `image: ${WORKER_IMAGE:-whisper-asr-api:local}`, and
  `docker-compose.yml` → `image: ${APP_IMAGE:-whisper-asr-app:latest}` so `docker compose pull app` works once
  the console image is published. Both defaults are what this machine already runs.
- **Build context — a real leak, fixed.** A bare `.env` in the root `.dockerignore` matches the context **root
  only**, so `worker/cuda/.env` (**the live worker token**) and `.env.bak` were being sent to the builder —
  together with `Downloads/`, nested `__pycache__` and any `.gguf`; `worker/cuda/.dockerignore` let
  `.env`/`.env.bak`/`__pycache__` through as well. Both files now use `**/.env`, `**/.env.*`,
  `**/*.env.bak`, `**/*.gguf`, `**/__pycache__`, `Downloads`/`**/Downloads` (root) and the same for this folder.
  Proven with `FROM scratch` + `COPY . /ctx` + `docker export` on a sentinel context: 6 leaks with the old
  rules, none now.
- **Check** `scripts/check_build_context.py`: docker mode is authoritative and offline (builds the sentinel
  context, exports it, lists what Docker really kept — no registry, no base image), `--static` reasons from the
  rules alone, and `--self-test` runs the matcher against the pre-fix rules and *expects* the leak. It asserts
  **27** forbidden paths are absent (both `.env`/`.env.bak`, `.gguf`, models, data, audio, shots, `run/`,
  `Downloads/`, `qa/`, `design/`, `node_modules`, `__pycache__`) **and** that **12** inputs the Dockerfiles copy
  still ship.
- **Docs**: `docs/API-CONTRACT.md` (remote section: `--image`, `WORKER_IMAGE`, `APP_IMAGE`, the no-secrets
  statement, the owner TODO), `worker/cuda/README.md`, `README.md`, and this file.
- **Tests**: `sh worker/test_agent_install.sh` → **67 passed** (was 52; +15: the image lands in the `.env`,
  pull + `up -d --no-build`, never a build, a fresh machine with only `--image`, absent `--image` keeps
  `whisper-asr-api:local` and pulls nothing, the honest line, the refusal naming `--image`, an old checkout
  refusing `--image`, `WORKER_IMAGE` from the environment, a bad value refused without echoing it, macOS
  ignores it, `--help` lists it);
  `sh worker/test_agent_install_qa.sh` → **4 passed**; `sh -n` clean on the agent and both test scripts;
  `docker compose -f worker/cuda/docker-compose.yaml config` resolves `whisper-asr-api:local` with
  `WORKER_IMAGE` unset and the given tag with it, and the root compose does the same for `APP_IMAGE`.
- **Open**: the published tag does not exist yet; the app's printed `command` still carries no `--image` —
  wiring the tag into `POST /api/workers/setup` (a setting + `--image` in `command`) is the follow-up once the
  owner sends `mohamedelsiddig/whisper-asr-cuda-worker:latest`; and the app **must be rebuilt** (`docker compose up -d --build app`)
  before the new `install.sh` is served — deliberately not done in this stage. No second machine has pulled a
  published image yet, so that path is unproven end to end.

Published: `mohamedelsiddig/whisper-asr-cuda-worker:latest` = `:2026-10-28-slim`, digest `sha256:4e8e315de6c8c49092b669471c177ac0895b9cb488b0de8c70a7cc84c17069e5` (**6.12 GB** uncompressed / 3.21 GB compressed, linux/amd64); the 10.5 GB `:2026-10-28` image was deleted from the registry; the app image stays local. The built-in text model in it is compiled for **sm_89** (Ada, RTX 40-series): on another GPU family it has to be rebuilt **on the build host** (only it has `whisper-asr:cuda`) with that `CMAKE_CUDA_ARCHITECTURES` and pushed again

## #50 S4 — the worker image is slim: **6.12 GB** instead of 10.5 GB (2026-10-28, BUILT, published, live)

The owner's order: build llama.cpp with CUDA **in Docker, never on the host**, to cut the published worker
image down. Done, published and running.

- **Build** `worker/cuda/Dockerfile.api` is now two stages. **Stage 1** `nvidia/cuda:12.4.0-devel-ubuntu22.04`
  installs build-essential/cmake/git/ninja/python3-dev/libgomp1 and runs
  `CMAKE_ARGS="-DGGML_CUDA=on -DCMAKE_CUDA_ARCHITECTURES=89" FORCE_CMAKE=1 python3 -m pip wheel --no-deps
  llama-cpp-python==0.3.36` (~11 min here, 457 MB wheel). **Stage 2** is the old `FROM whisper-asr:cuda`
  worker, unchanged except that it installs `nvidia-cuda-runtime-cu12==12.9.79` **and `nvidia-nccl-cu12==2.26.5`**
  (that build links `libnccl.so.2`; the first slim attempt at 5.70 GB died on exactly that at `import
  llama_cpp`), then copies in and installs the wheel + numpy/typing-extensions/diskcache/jinja2. The compiler
  never reaches a shipped layer.
- **Size** **6.12 GB** uncompressed (was 10.48), **3.21 GB** compressed on the registry (was 3.79). The 457 MB
  wheel COPY layer is the remaining obvious waste (~0.5 GB) — removable by installing into a target dir in the
  builder instead, left alone here to keep the recipe the one that was verified.
- **Verified in a one-off container** (`--gpus all`, own models/data dirs, never the live worker): `import
  llama_cpp` → 0.3.36 on Python 3.11, `libnccl.so.2` resolved from the venv; `/models` empty except the empty
  `text/`, **no `.env`, no `*.gguf`, no data**; `/health` 401 without the token and 200 with it; the 2B GGUF
  downloaded and sha256-verified in **48 s**; `/text/generate` at 8K/16K/32K answered in 0.7–0.9 s with
  `nvidia-smi` 177 → 2 168 / 2 264 / 2 562 MB; `/text/unload` freed 2 232 MB (back to 330 MB); a real recording
  transcribed in the same container.
- **Published** `mohamedelsiddig/whisper-asr-cuda-worker:latest` and `:2026-10-28-slim`, digest
  `sha256:4e8e315de6c8c49092b669471c177ac0895b9cb488b0de8c70a7cc84c17069e5`. The old 10.5 GB **`:2026-10-28`**
  tag was **deleted from Docker Hub** (API `DELETE` → 204, `GET` → 404); the remaining remote tags are `latest`
  and `2026-10-28-slim`, both on that digest.
- **Live worker** recreated on it (`docker compose --env-file ../../.env up -d --force-recreate --no-build`,
  `WORKER_IMAGE=whisper-asr-api:local` → the slim image), container **`a74fafb34902`** created
  **2026-10-28 16:43:54 +04**, healthy: `/health` 401/200 with the token, `large-v3-turbo` and `large-v3`
  installed, `text_model.supported: true` (llama.cpp 0.3.36, `gpu_offload: true`), a real recording transcribed
  (811 chars), built-in clean-up answered 0.75 s and **evicted Whisper** (`evicted_whisper: true`), the next
  transcription reloaded Whisper normally, `/text/unload` freed 1 934 MB, the dashboard answers 200 and the app
  reports `workers_ready: 1`.
- **The 2B GGUF is now installed** at `worker/cuda/models/text/text-qwen3.5-2b-q4/` (1.28 GB, copied from the QA
  container so the built-in clean-up works on the live worker without a second download).
- **Local cleanup**: removed `whisper-asr-api:local`'s old 10.5 GB image `5511eafe7ac2`, `whisper-asr-api:slim3`
  (10.5 GB), `whisper-asr-api:textstage2` (5.86 GB), `whisper-asr-api:slimtest` (5.7 GB) and the extra
  `slimtest2` tag → `docker system df` images **34.68 GB → 28.65 GB** (≈6.0 GB reclaimed). `whisper-asr:cuda`
  (3.91 GB) and `nvidia/cuda:12.4.0-devel` (7.22 GB) stay: they are what a rebuild needs.
- **Rebuild hardening still owed (reviewer, 2026-10-28) — none of it changes the published image:** pin the
  builder base by digest (`nvidia/cuda:12.4.0-devel-ubuntu22.04@sha256:28326fef…`, the digest this build used,
  so a republished tag cannot silently change the NCCL the wheel links), assert the wheel really is a CUDA build
  (`test -f …/llama_cpp/lib/libggml-cuda.so` after the install — today only the GPU QA proves it), and pin
  `numpy/typing-extensions/diskcache/jinja2` (they resolve to the base image's versions today, but nothing holds
  them). The 457 MB wheel layer can be dropped by installing into a target dir in stage 1 and copying the result.
- **Caveat, and the one decision left:** the kernels are built for **sm_89 only** (the laptop's Ada card).
  Whisper still runs anywhere torch does, but the built-in text model needs that family; a remote worker with
  another GPU needs a rebuild with its own `CMAKE_CUDA_ARCHITECTURES` (or add `89;86;90` there at the cost of a
  bigger `libggml-cuda.so`). Nothing else about the image is machine-specific.


## #47 — the Wording card now accepts the worker's model keys (2026-10-28, LIVE)

**The owner's live error:** the Wording card had `qwen3.5-2b-instruct` selected but the card answered
`builtin_model must be one of 3b, 7b or null`, and the 2B file ended up removed (`Removed — 1.2 GB freed`).

- **Cause:** the running app image (`a98220cf863f`, built 14:21) still had the **pre-#47** validator
  (`BUILTIN_SIZES = ("3b", "7b")` in `text_models.py`), while the worker had been recreated on the slim image with
  the #47 registry that publishes `3.5-2b … 3.8-9b`. The app log shows it plainly: `PUT /api/textmodel → 422` twice.
  The working tree already carried the fix (any key the worker publishes, `BUILTIN_KEY_RE`, legacy names migrating
  only where the worker lists the target) — it had simply never been deployed.
- **The removal was not a side effect of the failed save:** the worker log shows one explicit
  `DELETE /text/model` at 16:57:59 from the app (13 minutes after the 422s), i.e. a Remove action.
- **Fixed by deploying the #47 app + web halves**, plus two review fixes found on the way (below): app container
  **`82a34e02841d`**, created **2026-10-28 17:25:46 +04**, healthy (an earlier deploy `0890f8920d72` at 17:12:12
  carried the halve fix only).
- **Verified live on `:8010`, in this order:** `GET /api/textmodel` lists exactly the worker's keys
  (`3.5-2b, 3.5-4b, 3.5-9b, 3.8-4b, 3.8-9b`) with per-row `installed`; **`PUT {"builtin_model":"3.5-2b"}` → 200**
  (the exact call that used to 422), saved with no error; `POST /builtin/download` → 202 and installed in ~52 s;
  `PUT {"builtin_n_ctx":16384}` → 200 **and the worker's `/health` reports `n_ctx 16384`**; `POST /api/textmodel/test
  {"source":"builtin"}` → `{"ok":true,"model":"qwen3.5-2b-instruct","sec":0.69}`; `DELETE /builtin/model` → **409
  "text-qwen3.5-2b-q4 is loaded; unload it first"** (correct), then after `/builtin/unload` → **200** with the row
  `installed: false`. Left as the owner had it: key `3.5-2b`, model installed, `n_ctx 32768`. No `422` in the app
  log after the deploy.
- **Gates:** app suite **1092 passed, 1 skipped, 1 failed** — only the known environmental
  `test_mcp.py::test_document_instructions_and_save`; web **48/48 files passed** (vitest, node 22.23.4 in Docker).
- **Two bugs fixed before the second deploy** (found by review of the deployed diff):
  `save()` pushed a new context **costed against the saved model instead of the picked one**, so
  `{"builtin_model":"3.5-9b","builtin_n_ctx":65536}` was accepted as if it were the 2B and the next clean-up was
  the real 507; it now passes the picked key (`push_context(snapped, model=fields.get("builtin_model"))`) and the
  live repro is a **507 costed against the 9B** ("needs 11744 MB, this card has 5451 MB free") with nothing saved
  and the old state intact. And the `migrated_from` latch is no longer reported once the choice is not `3.5-2b`.
- **Still open from that review (not fixed, needs a UI decision):** `risk`/`warning` on a per-run override are
  computed and stored but nothing renders them, and while a migrated key is still downloading the card's sentence
  ("clean-ups still use qwen2.5-3b") is not true — clean-ups 409 with `Download the built-in model first` until it
  lands. Both are `#47` card polish, not the validator.
- **Not verified:** the Wording card in a browser (the web half is now live for the owner to click) and a real
  clean-up run on a job through the app (only the card's own built-in *test* call was exercised).

## #50 S5 — the kernels follow the card, not a hard-coded arch (2026-10-28)

Owner decision: keep the 6.1 GB Ada image, do **not** publish a huge multi-arch one, and let the #50 remote agent
build for the card it finds.

- **`worker/cuda/Dockerfile.api`** stage 1 takes **`ARG CUDA_ARCHS=89`** and feeds it to
  `-DCMAKE_CUDA_ARCHITECTURES=${CUDA_ARCHS}`; `89` Ada, `86` Ampere, `90` Hopper, `89;86` for two kinds of card.
  The default keeps the published image reproducible.
- **`worker/cuda/docker-compose.yaml`** forwards it: `build.args.CUDA_ARCHS: ${CUDA_ARCHS:-89}` (checked with
  `docker compose config`: `"89"` by default, `"86"` with the env set).
- **`worker/agent/install.sh`**: new `--cuda-archs ARCHS` (env `CUDA_ARCHS`) and automatic detection from
  `nvidia-smi --query-gpu=compute_cap` (`8.6` → `86`, several cards → `89;86`), reported as
  `CUDA arch: 86 (this card's compute capability)`; unreadable → `89` plus an honest line naming `--cuda-archs`;
  a value that is not `digits(;digits)*` is refused with `--cuda-archs takes digits and semicolons only`. For a
  local build it is written into `worker/cuda/.env` as `CUDA_ARCHS` so a later rebuild keeps it. When it has to use
  the published sm_89 image on another card it says so: transcription works, Built-in clean-up cannot load there.
- **Only architectures this stage can build are ever passed** (review C1): the builder is CUDA 12.4, so
  `sm_75/80/86/87/89/90` (plus 60–72) are allowed and anything else — a Blackwell card reporting `10.0` — keeps the
  89 default with an honest line instead of a `pip wheel` that fails "Unsupported gpu architecture" and a dead
  install. `--cuda-archs 100` is refused the same way. The agent also ignores an ambient `CUDA_ARCHS` from a CUDA
  dev shell (only the card or `--cuda-archs` decides) and says so when `--cuda-archs` is pointless on a Mac.
- **Proof the arg reaches the compiler:** `docker build --target llama-builder --build-arg CUDA_ARCHS=86` →
  `cuobjdump --list-elf libggml-cuda.so` reports **`sm_86` only** (the probe image was removed afterwards).
- **Tests:** `worker/test_agent_install.sh` **80 passed** (was 67) — capability → `.env`, `--cuda-archs` override,
  malformed value refused and not written, an unbuildable capability falls back to 89 (never `100`) with the
  sentence, an unbuildable `--cuda-archs` refused naming what works, ambient env ignored, unreadable capability →
  89 + sentence, the non-Ada published-image note, no `CUDA_ARCHS` line when nothing is built, `--help`;
  `worker/test_agent_install_qa.sh` **4 passed**; `sh -n` clean.
- **Not rebuilt here:** the published image stays the sm_89 build (the ARG defaults to it), so no new image was
  pushed and `:latest` is unchanged. A rebuild for another arch happens on a machine that has `whisper-asr:cuda`
  (`worker/cuda/Dockerfile.base`).


## #53 — the worker's own dashboard is statistics-only (2026-10-27, DONE and live)

Owner order: the page at `http://<host>:9000/` keeps **statistics only**, the logo opens the app, the worker token is
**required**, and processing speed refreshes at **2 Hz**. Change number is **#53** — the designer filed it as #45,
but #45 was already the P8 pill/bubble pass.

- **Live now:** throughput (median × realtime, plus `● N× live` while a job runs), GPU memory (dimmed and dated once
  the cached sample is older than 30 s), audio processed today, the processing-speed chart (0.5 s tick, live point
  one slot right of history, `last N finished jobs`, never an invented point) and one **Hardware & model** card.
  **Removed:** drop zone/upload, mic recording, the request log and job rows, History/Transcribe views, exports and
  the whole `#/` router — transcription is the app at `:8010`.
- **Brand/rail →** `http://<hostname>:8010/` in a new tab (`?app=…` override is remembered). The `/docs` link was
  dropped: `/docs` is token-protected and a plain link cannot send the header.
- **Token:** a gate on first load, `localStorage["whisper-asr-cuda-worker-token"]`, `X-Worker-Token` on every call, never
  in a URL, a log line or the console. A wrong paste is refused in place (toast + inline copy) and **never
  overwrites a working token**; a 401 for a credential that is no longer current is ignored.
- **API (`worker/cuda/server.py`, additive only):** `/api/stats` gained `active` (in-flight `phase`, `audio_s`,
  `done_s`, `elapsed_s`, `speed`, `sampled_at`), `gpu` (last **cached** block, may be `null`), `gpu_sampled_at`,
  `loaded_models`, `queue`, `uptime_s`; `series` is now **30** jobs. `/api/stats` never spawns `nvidia-smi`, and the
  access log drops only `GET`+`200` on `/api/stats` and `/api/system` (every 4xx/5xx and every other path still logs).
- **Deploy:** `static/` is bind-mounted (a reload is enough); `server.py` needs `docker restart whisper-asr-api` —
  never `docker compose up` in `worker/cuda/` (it would drop `WORKER_TOKEN`). Deployed by restart, container
  `aa413e79…` created 15:10:58 +04 / started 18:01:27 +04, `restarts 0` (superseded 2026-10-28 by
  `a74fafb34902` on the slim image — #50 S4); `/health` without the token = **401**, the
  app's worker row = `ready` (5–7 ms). The baked `whisper-asr-api:local` image still carries the old page and
  `server.py`; a rebuild on the GPU box bakes this stage.
- **Verified:** worker suite **210 tests OK**; live — **39 `/api/stats` + 2 `/api/system` in 20 s** (2/s, no
  `/api/jobs`, no `/health`), live-layer update median **500 ms**, idle chart **0 writes in 5 s**, a real Arabic job
  returned 200 with `active` `loading → transcribing → null` and `series` +1, log quiet through 30 s of polling (a
  401 still logs), 390×844 and 2560×1440 at 2× in light and dark with no overflow and no page errors. Independent QA
  and code review: **no Criticals**. Test jobs were deleted afterwards (worker back to 4 records, 2 today).
- **Design record:** `design/dashboard/spec-stats-only.md`, `mockups/53-stats-only.html`, `review/53/`, and the
  2026-10-27 entry in `design/dashboard/decisions.md`.

## Track A — model residency (`#48` + the built-in `#47f`): DONE and live

Observed in the live app at 1440 during the Track A batch earlier today (its screenshots went to the review pane);
re-checked for this docs pass against the running containers, the API and the served bundle — nothing was clicked
again, and no model was unloaded or removed:

- built-in clean-up model resident → header pill **`qwen2.5-3b-instruct · clean-up`** with **`Unload`**; the
  click answered `model idle · cuda` and **`Unloaded — qwen2.5-3b-instruct.`**;
- Whisper resident → pill **`large-v3-turbo · cuda`** with `Unload`; the click answered
  **`Unloaded — 1.9 GB freed.`**;
- **Text model card** while not loaded → **`Remove from disk`**, confirm *“Remove qwen2.5-3b-instruct from disk?
  Frees 2.0 GB. Your settings and the choice stay.”* (while loaded the slot shows `Unload` instead);
- **System → Workers & models** rows → **`Remove from disk`**, confirm *“Frees 1.6 GB. Recordings and transcripts
  are not touched.”* (turbo; the large-v3 row is the same with its own figure);
- both confirms were dismissed with **Esc/Cancel** — **nothing was deleted**, and the model list in the live block
  above is the proof;
- the routes behind it, live in both OpenAPIs: app `POST /api/workers/{id}/models/{model_id}/unload` and
  `DELETE /api/workers/{id}/models/{model_id}` → worker `POST /models/{id}/unload`, `DELETE /models/{id}`. The
  worker's model rows carry `disk_mb`, `can_remove`, `remove_blocked_reason`, `remove_reason`.
- **Gates, re-run for this docs pass:** app `tests/test_workers.py tests/test_health.py` → **81 passed**; web
  **623 passed / 41 files** (`npx vitest run` in `node:22.23.4`), `tsc -b --noEmit` clean. The +115 related app
  tests were reported with the batch and were **not** re-run here.

## Track B — KDE portal S0: PASSED by the owner (2026-10-26)

- **Consent: accepted.** The owner answered KDE's dialog with **keyboard only**; the spike printed
  `START response=0 devices=1`, so the keyboard bit is granted and no screen/window picker appeared.
- **Remembered consent works:** a later `--portal-test --restore` run showed **no dialog**.
- **The paste failure was root-caused and fixed in `0b09aa6`:** the chord was marshalled as
  `NotifyKeyboardKeysym(oa{sv}uu)` while the interface takes the keysym as a **signed int** (`(oa{sv}iu)`), so
  GDBus answered `InvalidArgs` for every chord. The private-bus fake now asserts the **wire signature**, and every
  error names the method plus the D-Bus error.
- **5 s focus countdown:** Enter only *starts* a `PASTE_DELAY_SEC` countdown (default **5**; `0` is allowed) with
  the marker already on the clipboard, so the target field can be refocused and the chord lands there instead of
  in the terminal.
- **Store identification is informational only:** `START devices` is authoritative; `OUR-GRANT-STORE not found`
  can no longer fail S0.
- **The owner's rerun PASSED (2026-10-26):** `PROBE … keyboard=true`, `START response=0 devices=1`,
  `KEYBOARD-ONLY=yes`, **`RESTORE no-dialog=true` (0.01 s)**, the 5 s countdown worked, **Ctrl+V and
  Shift+Insert each pasted the marker twice**, `PASTE-RESULT ok`, and the final block read
  **`S0 RESULT PASS`** with `grant-keyboard=yes restore=yes paste=ok`. The token is on disk
  (`~/.local/state/whisper-asr/portal-token`, **0600**, `persist_mode:2`).
- **Store caveat (informational):** the permission store still does not tag our row — the rows are
  `org.kde.krdpserver` ones plus one empty app id — so `OUR-GRANT-STORE` prints “not found”. It no longer affects
  the verdict: `START devices` is authoritative. To revoke, use the empty-app-id form
  `flatpak permission-remove remote-desktop ""` (or the row the store names after a future KDE change).
- **D7 does not apply:** no screen/window picker appeared, the keyboard bit is granted, restore is dialog-free and
  both chords reach a native-focused window. S1–S4 proceed (no fallback-only branch).
- **S1–S4 are BUILT, COMMITTED and DEPLOYED (`818d6a6`):** the portal chain in delivery/retry, `PASTE_PORTAL`
  (`auto`/`off`) and `PASTE_CHORD` (`ctrl+v`/`shift+insert`), Settings → `Paste at the cursor`
  (`Allow now`/`Revoke`) + `When to paste`, the waiting/denied pill and tray states, re-arm at rest, quit closes
  the session, and uninstall deletes the portal token. The installed files match the repo (pid **2496366** after the
  02:52 reinstall; 1625942 before it, 592450 during the portal batch).
- **Portal live evidence (2026-10-26 23:43–23:44):** the app opened the session at start
  (`portal: opening the paste session (app start)`), KDE granted keyboard-only, the token was saved 0600, state
  `ready`; a restart 13 s later opened it again **with remembered consent and no dialog**. The token file exists
  (`persist_mode 2`, `saved_at 19:43:55Z`).
- **Also fixed while finishing:** the helper-launched app has no `XDG_CURRENT_DESKTOP`, so the KDE check now
  falls back to `XDG_SESSION_DESKTOP`/`DESKTOP_SESSION` and then to a read-only `NameHasOwner` for the KDE
  portal backend, and a decline is logged with its reason instead of silently skipping the portal (files copied
  into the install; the owner's next restart activates it).
- **Owner-verified (2026-10-27): the portal paste works in Kate.** The owner ran a real take into a native
  Wayland app and the transcript was pasted at the cursor automatically (no manual Ctrl+V, clipboard chain not
  used), with Settings → Dictation showing `Paste at the cursor — Ready` / `Revoke`. That closes the portal
  item: S0 evidence, S1–S4 live, and a real owner take through it.

## Track C — Dictation Settings + shortcut binding (2026-10-27, DONE and live)

- **Every Settings dropdown now stays open on KDE (`145b057`).** `Gtk.ComboBoxText` closed on the first click on
  this session; `Model`, `Language` and `When to paste` were converted to the same `Gtk.MenuButton` + scrollable
  `Gtk.Popover` + `Gtk.ListBox` the `Translate target` picker proved, through one shared `_menu_picker(...)`.
  `Model` keeps a real text field above its presets (`large-v3-turbo`, `large-v3`), so a custom model name can
  still be typed. One click picks and closes, Enter/Space pick, Escape closes unchanged, Up/Down/Home/End
  navigate, and opening focuses and scrolls to the current row. `read_form()` still returns
  `model`/`language`/`paste_chord`, the window stays **500 px** and the `b9fb00e` scrollbar gutter holds.
- **Live check:** the Settings window opened at **500×768**; the `Language` popover held open with **Auto /
  Arabic / English** and `When to paste` with **Ctrl+V / Shift+Insert** (`/tmp/opencode/screen6.png`,
  `settings-language2.png`); cancelling left the config untouched (`LANGUAGE=auto`, `PASTE_CHORD=ctrl+v`).
- **Owner-verified (2026-10-27): all four dropdowns work on the real desktop** — `Model` (including a typed
  custom name), `Language`, `Translate target` and `When to paste` were opened and picked from with no
  instant-close. That is the owner's own test, not a headless one, so the ComboBoxText bug is closed.
- **A changed chord now applies immediately (`b50bfff`).** Rewriting `X-KDE-Shortcuts` + `kbuildsycoca6` left
  KGlobalAccel holding the old grab until a restart. `step_shortcuts` now rebinds through KWin's KGlobalAccel
  (`kwriteconfig6` + `dbus-send … setShortcut` with the Qt key int, flags `SetPresent|NoAutoloading`), clears the
  stale `_launch`/pre-fix grab, reads `shortcutKeys` back and re-sends `set + save` while the action reports
  nothing (per entry, bounded by a wall-clock `DICTATE_KDE_SETTLE_SEC`, default 10 s); the final pass writes
  `_launch=<chord>` so the file names the chord in force. A missing tool or bus only logs a note — the action
  never fails because of it.
- **The helper's environment was the real trap (`86794e6`).** The host helper exports none of
  `XDG_CURRENT_DESKTOP`/`XDG_SESSION_DESKTOP`/`DESKTOP_SESSION`, so the KDE check said "not KDE" and skipped the
  rebind **silently** — the same gap the portal had. The family check now asks the session bus (read-only
  `NameHasOwner` for `org.kde.kglobalaccel`, then `org.kde.KWin`) when the environment names no desktop, and a
  skip logs `shortcuts: live rebind skipped (<reason>)`. Side effect worth knowing: because the bus probe now
  also feeds the packages step, a KDE session visible only on the bus can list `kbuildsycoca6` as an optional
  extra where it previously said nothing (harmless, it is `optional`).
- **Live proof (2026-10-27, through `POST /api/dictate/actions`, no reinstall/restart):** `set_shortcuts`
  `{"dictate":"F8","translate":"Meta+Alt+T"}` at **01:53:06** and again at **01:56:35** logged
  `shortcuts: KGlobalAccel rebound (F8 · Meta+Alt+T)`; `kreadconfig6 … _launch` read **`F8`**;
  `getGlobalShortcutsByKey int32:16777271` named `whisper-dictate-dictate.desktop`; and `xdotool key
  --clearmodifiers F8` started a real take (`recording started`, **01:57:15**). The restore at **01:59:18**
  rebound `Meta+Ctrl+D` · `Meta+Alt+T`, and the entries plus the live grab were re-verified. (The method takes a
  **signed** int: `dbus-send … int32:<key>`; a `uint32:` argument answers `UnknownMethod`.)
- **Second live repro after the review fixes (2026-10-27 02:52):** `turn_off` released both grabs, then `enable`
  logged `shortcuts: took Meta+Ctrl+D after 1s` and both keys were held again
  (`getGlobalShortcutsByKey int32:335544388` and `int32:402653268`); the app restarted with the portal `ready`
  on remembered consent at 02:52:53.
- **A single safe key is allowed (`b50bfff`).** `F1`–`F24`, `Print`, `Pause`, `ScrollLock` may be used with no
  modifier; letters, digits, `Space`/`Enter`/`Tab`/`Escape` and bare modifiers still need one. Updated in
  `dictate_core` (grammar + `--self-test`), the installer's matcher (case-insensitive), the app's validator (a
  422 that names the rule) plus `canonical_chord` (`f8` → `F8`, so the installer never receives lower case), and
  the web recorder (`finalKey`/`chordFromKey`, hint and a "needs a modifier" line).
- **Review fix round (same batch, before the commit):** the app's validator now accepts `Print`/`Pause`/
  `ScrollLock` as the final key too (`Ctrl+Print`), so all four validators agree; `canonical_chord` normalises
  the key inside a modifier chord (`Ctrl+PRINT` → `Ctrl+Print`) and leaves the modifiers as typed; the
  installer refuses a modifier after the key (`Print+Ctrl`); and **uninstall now releases both grabs and
  forgets their `_launch` groups even though the `.desktop` files are deleted first**. The `turn_off` →
  `enable` failure was measured, not guessed: KGlobalAccel accepts a `setShortcut` with an empty reply and
  binds nothing until it re-reads the rewritten entries 1–5 s later (KWin 6.8.1 has **no** no-argument
  `doRegister`, and there is no zero-release lock), which is why the read-back loop exists.
- **Gates for the batch:** GTK **298**, `--self-test` **67**, `dictate.sh` **101**, installer **244**, app
  `test_dictate_api.py` + `test_host.py` **170**, web **649** + `tsc` clean. Each fix carries a negative
  control that fails without it.
- **Not verified:** the wedged-KGlobalAccel deadline path (mock-timed, not reproduced live). Everything else in
  this track is owner-verified, including a **real press of a changed chord (F8)**.
- **Open owner decision:** identical dictate and translate chords are still accepted; KDE then silently
  drops one. A 422 "the two shortcuts must be different" is the small fix if the owner wants it.

## P8 — what the owner has now verified (2026-10-26)

- **Hold-to-talk on the round mic bubble: VERIFIED by the owner** — mouse press-and-hold records, release stops
  and transcribes (the push-to-talk surface; the KDE shortcut only reports the key *press*, so it stays a toggle).
- **Shortcut = tap to start, tap again to stop**, and the silence auto-stop can end the take on its own — a tap
  followed by a short recording is therefore **auto-stop**, not “the key release worked”.
- **`SILENCE_SEC` is 2.5 s** (the owner raised it from 1.5 on 2026-10-27), which is the default and the value
  recommended for natural pauses.
- Still owed before P8 can be marked done: only the **Mac Swift half**. The owner has verified the portal
  paste (Kate), all four Settings dropdowns, and a real press of a **changed** shortcut (F8) on 2026-10-27.

## In-flight state (2026-10-27 02:15 +04 — current)

- **Live app:** `whisper-asr-app-1` = **`85abcaa3dcda`**, created **03:32:32 +04**, healthy; #46, #51, the
  model-residency UI, the live-refresh fixes and the aligned chord validator (`Ctrl+Print`, key
  canonicalisation).
- **Live worker:** `whisper-asr-api` = **`e2e08c3b36d5`** (2026-10-26 20:58:12 +04); OOM swap/unload/delete live.
- **Dictation:** pid **2496366**, installed files match the repo, enabled, autostart on, three entries, chords
  `Meta+Ctrl+D` / `Meta+Alt+T`; portal `ready` with remembered consent (token 0600).
- **Verified live, not only by tests:** the header pill refreshes without a reload, the Dictation card shows
  `Installing…` → steps → `Ready` (screenshots `design/whisper-ui/review-out/p52-dictate-live/`), every Settings
  picker holds open, a changed chord applies at once (KGlobalAccel read-back + a real `F8` take), and a solo
  `F8` is accepted end to end while a bare letter is refused.
- **Working tree at this line:** clean; `main` == `origin/main` at this docs commit.
- **#47 registry is NOT built:** `worker/cuda/textmodels.py` is unchanged since 24 Oct (Qwen2.5-3B/7B rows,
  `DEFAULT_ID = text-qwen2.5-3b-q4`); only the design/pin decisions are recorded. No 2B Suggested, no Qwen3.5/3.8
  rows, no custom context, and none of the gates have run.

## Phase plan (owner, 2026-10-27 — additions; **design only, nothing started**)

Order now: **P4 Speakers → P5 Meet + Teams → P6 cloud transcription (Groq + OpenAI) → P8 close-out (Linux
owner tests + the Mac half) → P9 Notes & Collaboration**. The small approved items (`#47` registry, `#48`
polish, `#49` custom GGUF downloads, `#50` remote worker) slot in before or beside P4 on the owner's word; P3.8
and P7 are done.

- **P5 (existing phase, scope added): Meet/Teams import + calendars + attendees + "Record this call?" PLUS
  "Assign action items".** An action item carries an assignee picked from that meeting's attendees and a status
  (open/done), stored locally in the app DB — no external task system, no outbound calls, no bot joining. The
  existing P5 rows keep their scope: ICS first then Google Calendar / Microsoft 365 / Apple Calendar (via the
  future macOS helper), primary calendar only, local capture.
  **Owner, 9 Nov:** P5 is started from the dictation mini app (Whisper Dictate, Mac menu bar + Linux tray), not only the
  console: the mini app detects a meeting (another app using the mic — Zoom/Teams/Meet/browser — and/or a calendar event
  now) and offers "Record this call?" with the consent notice, then records mic + call audio into a normal job. Mac side
  built here, Linux GTK side by LAPTOP-B (same split as P8.1). Not tied to P12 (parked desktop app).
- **P9 — Notes & Collaboration (owner, 29 Oct: moved right after P4 — order now P8 → P8.1 → P4 → P9 → P5 → P6).** A notes workspace with folders (Personal / Meetings /
  Videos); a **meeting note auto-created** from a calendar event or a finished job (title, attendees, transcript,
  action items); **Templates & Actions** (saved templates plus actions such as extract action items or
  summarise); notes editing, search and a note history. Four more features the owner added on 2026-10-27: an
  **AI Summary tab** (a third tab beside Transcript / Your notes, generated from the note/transcript and shown
  in a fixed structure — **Purpose / Key subjects / Major outcomes / Immediate next steps** plus a
  **Discussion** section with the main points and decisions, not just a paragraph; the source note stays, and
  **Regenerate** re-runs the chosen text model; **local and private**, nothing sent to an external service
  without approval); **Ask anything about your
  note** (local Q&A over that note's transcript/notes, citing the passages it used); **Draft a follow-up
  email** from the note through Gmail/Outlook — always shown for review before sending, **nothing is ever sent
  automatically**; and a **one-time consent notice** when recording other people, acknowledged once and
  visible in the meeting/recording flow (so it is not P9-only UI: the P5 "Record this call?" entry point
  shows it). An optional multi-speaker **chat-bubble transcript layout** is a P4/P9 design option.
  **Share** lives here too: a read-only transcript/notes link with an expiry and an optional password, **off by
  default**, behind an explicit owner action — it needs a security + design pass (token scope, revocation, no
  public exposure) before any code.
- **Optional later, only if the owner asks:** per-document version history. Until then the job history and the
  `#46` run log are the record.
- **Status:** plan/design only. No P4, P5 or P9 code has started and no mockup for them is approved; the next
  phase still waits on the owner's explicit "continue".

## Shipped after the 2026-10-27 close-out (verified live)

- **#52 Structure pass** (`851baef`): one nav (Transcribe · History + Settings over System · API), Search folded into
  History with snippets and Model/Source columns, the transcript hub with tabs (`?tab=` deep links, old URLs
  redirect), the simpler Transcribe card (Record ▾ · Upload file · From a link behind Options), the consistency and
  phone pass — KPI cards and the runtime line stay everywhere, and the live current-job speed ticks at 500 ms.
- **Clean-up with local reasoning models** (`d15645e`): LM Studio `qwen3.5-2b` answered 200 with empty `content`
  and every token in `reasoning_content`; the app now retries once with `reasoning_effort: "none"` (60 s cap) and,
  if it still gets no answer, says so by name instead of "stopped answering". Verified on the live model.
- **Clean-up model picker per run** (`98d365c`): the toolbar and the clean-up page use the four-source picker; the
  choice rides that run, `Make it my default` is the only global write, cloud asks per run.
- **Dictation identical-chord rejection** (`e52345b`): 422 with the sentence the owner chose, enforced in the app,
  the installer and the card, so KDE can no longer drop one of two identical grabs.
- **Brand goes home** (this pass): the sidebar brand is a link to `#/`, i.e. the origin the page was served from
  (`app.local`, a LAN address, loopback) with the session kept — never a hardcoded `:8010`.

- **Tablet layout + truthful text-model card** (`ac898bc`): a real 768–1180 band (208 px sidebar, wrapping tab
  strip with full labels, one-column System grid with container queries, `min-width:0`, raised cards at z-index 2
  so a popover never covers the tab bar), Safari sizing (`viewport-fit=cover`, `100dvh`, `-webkit-text-size-adjust`,
  safe areas), and the Wording card now says **Not downloaded / 2.0 GB download** until the GGUF is installed,
  **Downloaded · not loaded** and **2.0 GB on disk** when it is, and **Loads at 16K** (not "Running") when nothing
  is loaded while 32K stays saved. Verified live at 1024/820/768/1180/1280/390/1440 with no overflow or overlap.
- **Worker dashboard session** (`dd703c1`): the console mints a 60 s single-use ticket, the dashboard trades it for
  an HttpOnly cookie and 302s to `/`; cookie writes must be same-origin; `/dashboard/logout`; the ticket never
  reaches a log. Live: worker `/health` 401 without a token, 200 with; ticket → 302 + cookie → `/api/stats` 200;
  replay 401; console action in the bundle.
- **#50 S1 remote-worker setup (code only, no UI yet)**: `POST /api/workers/setup` (30-minute single-use code, one
  command, loopback refused with the named fix), `GET /api/workers/setup/{id}` (six steps, log tail, progress),
  `POST /api/worker/pair` (code → app-issued token, one use, rate-limited, verified from the app before a row is
  created, never default), `POST …/cancel`, `GET /api/worker/install.sh`, and `worker/agent/install.sh`
  (NVIDIA Docker or macOS MLX, print-only packages, `--uninstall/--purge/--dry-run`, download ticks). Built and
  tested (app 48 setup tests, agent 52 + 4 checks, full app 1065 with the known `test_mcp` failure). **S2, the
  wizard UI, is built too** (`web/src/components/WorkerSetup.tsx`): the chooser, the one command + expiring
  code, **1 s live progress** with ● Live / Reconnecting… and the step/log/elapsed detail, Cancel, the done row
  with `Make it the default` (never automatic), the unchanged manual form and `Set up this machine`; no token is
  ever rendered. Web 808 tests, 28 browser captures at 2560/390. `whisper-asr-api:local` is still not
  distributable, so a fresh machine is told so until the image is published.
## Remaining work, in order

1. **Portal S1–S4 + the Settings/shortcut batch — DONE, deployed and owner-verified; one test left.**
   Portal code `818d6a6`; Settings pickers `145b057`; immediate rebind + solo keys `b50bfff`; rebind through the
   helper's env `86794e6`; validator alignment + grab release `710262e`; identical-chord 422 `e52345b`. Gates:
   GTK **298**, self-test **67**, shell **101**, installer **255**, app **182**, web **742**. Installed app
   pid **2496366**. **Owner-verified: all four Settings dropdowns, the portal paste in Kate, a real press on a
   changed chord (F8), the #52 structure pass and LM Studio clean-up.** Nothing open in this item.
2. **`#47` registry — approved design, NOT implemented.** Five Current rows (`3.5-2b` **Suggested** first,
   `3.5-4b` available with its real cost, `3.8-4b` / `3.8-9b` experimental English-only with a think-strip plus a
   guard, `3.5-9b` gated), **no Qwen2.5 rows** (hidden temporary fallback until `3.5-4B` is downloaded and passes
   its gates), `DEFAULT_ID` + migration target **`3.5-2b`**, computed `suggested`, custom Context (47g: presets +
   Custom with the measured slope, hard **507** on `peak_mb` and warn on `need_mb`, 65K cap, snap 256), and
   `Remove from disk` for the replaced file. **None of it is in the tree:** `worker/cuda/textmodels.py` still
   ships `text-qwen2.5-3b-q4` / `text-qwen2.5-7b-q4` with `DEFAULT_ID = "text-qwen2.5-3b-q4"`, and `/health`
   still lists those two rows. Gates owed: **rebuild the 0.3.36 worker image** — no `textq35` / 0.3.36 image
   exists now (`docker images` shows only `whisper-asr-api:local` and `:textstage2`, and the live worker runs
   llama-cpp **0.3.16**) — then the load test, the 2B at 8/16/32K, the real 3.5-4B cost, the 3.8 load plus
   think-strip check, and the Arabic/English quality fixture set (G4). The app image must deploy in the same
   stage as the worker.
3. **`#48` polish.** Worker route, app passthrough and the row UI are live (Track A). Left: design-conformance
   polish and the `#47f` wording on the built-in row once `#47` lands.
4. **`#49` custom Hugging Face GGUF downloads** — approved, not started (S0 arch/ModelScope spike, worker
   store/quarantine/caps, app routes, Add-model dialog, measure-on-first-load; ModelScope v2).
5. **`#50` remote worker setup** — design approved (including `#50i`, live 1 s progress), not started.
   Prerequisite S0: `WORKER_TOKEN` auth + `WHISPER_BIND` on the CUDA worker — a **deliberate one-time break** for
   Hermes and the worker dashboard; the token comes from `.env`.
6. **P8 close-out.** The Linux app is built; the owner has verified the mic/hold behaviour, all four Settings
   dropdowns and the **portal paste in Kate**. Left: a real press of a *changed* shortcut, the identical-chord
   decision, and the Mac Swift half (other session). Checklist P8 stays 🟡 until the Mac half exists.
7. **P4 Speakers** — only on the owner's explicit "continue".
8. **P5 Meet + Teams + calendars** (Google / 365 / Apple, primary calendar only, no bot, Docker split) — plan
   only — **plus "Assign action items"** (assignee from the meeting's attendees, status, stored locally).
9. **P9 Notes & Collaboration** — after P4 (owner, 29 Oct), **plan only**: notes workspace with folders, a meeting
   note auto-created from a calendar event or a finished job, Templates & Actions, notes editing/search/
   history, an **AI Summary tab** (Purpose / Key subjects / Major outcomes / Immediate next steps + Discussion;
   Regenerate with the chosen text model; local/private, never sent out without approval), **Ask anything
   about your note** (local Q&A with citations), **Draft a follow-up
   email** (Gmail/Outlook; review before send, never automatic), a **one-time recording-consent notice**, an
   optional chat-bubble transcript layout (shared with P4), and **Share** (read-only link with expiry, optional
   password, off by default, security + design pass first). Per-document version history stays optional and
   unplanned unless the owner asks.

## For the Mac agent (2026-10-26)

You own the Swift `Whisper Dictate` menu-bar app and everything that needs a real Mac. This is what the Linux
session actually installed and verified, what you can build against, and what is Linux-only.

### P8 on the Linux laptop — what is really installed
- **Paths:** `~/.local/bin/whisper-dictate` with its support files in `~/.local/share/whisper-dictate/`
  (`dictate_core.py`, `paste_portal.py`, `icons/`); the app is running from `~/.local/bin/whisper-dictate`
  (pid **2496366**, last reinstalled 2026-10-27 02:52 from `86794e6` + the review fixes). All three installed files are byte-identical to
  the repo (`whisper-dictate` md5 **`f1bc3d29…`**, `dictate_core.py` **`61fc6eb9…`**, `paste_portal.py`
  **`39dc68db…`**), so the install has the menu-button Settings pickers, the solo-key grammar and the immediate
  KGlobalAccel rebind, plus `--portal-test`, the signed-int keysym fix and the 5 s focus countdown. Config
  `~/.config/whisper-asr/dictate.conf` (0600): `MODEL=large-v3-turbo`, `LANGUAGE=auto`, `TRANSLATE_TARGET=en`,
  `PASTE_PORTAL=auto`, `PASTE_CHORD=ctrl+v`, `AUTO_STOP_SILENCE=on`, `SILENCE_SEC=2.5`, `SHOW_MIC_BUBBLE=on`,
  `MAX_SECONDS=300`; `APP_URL` points at the owner's local TLS alias. Log
  `~/.local/state/whisper-asr/dictate.log`.
- **Two chords**, installed as three `.desktop` entries in `~/.local/share/applications/`:
  `whisper-dictate.desktop` (visible, no chord), `whisper-dictate-dictate.desktop`
  (`Exec=… --toggle`, `X-KDE-Shortcuts=Meta+Ctrl+D`) and `whisper-dictate-translate.desktop`
  (`Exec=… --translate`, `Meta+Alt+T`). KDE launches an entry's `Exec` verbatim for its chord, which is why the
  chord sits on `--toggle` and not on the visible entry.
- **Bubble/pill (#45):** a 56×56 mic bubble at rest, a 300×56 pill during a take, each inside a 66×66 / 310×66
  toplevel (a toplevel cannot paint outside its allocation, so the cairo shadow and the 28 % rim live in that
  margin). Hold the bubble to dictate, release to stop. **Auto-stop** ends a take after 2.5 s of quiet once
  speech was heard (`SILENCE_SEC` = **2.5 s** here; `0` means never). Tray icon, settings window (one
  menu-button picker for `Model`, `Language`, `Translate target` and `When to paste`), one instance over
  `$XDG_RUNTIME_DIR/whisper-asr/dictate.sock`, `--self-test`, `--portal-test`. A chord is **rebound through
  KGlobalAccel on Apply**, so a change works without a restart; a single `F1`–`F24`/`Print`/`Pause`/`ScrollLock`
  is allowed alone, a letter or digit still needs a modifier.
- **One-click install** from System → This machine: system packages first (only the missing ones), then app,
  entries, autostart and a 0600 config; a recorded chord is never overwritten. The helper now finds the owner's
  session after a reboot (`c962968`), so **Start** works instead of launching into nothing.
- **Verified here:** the headless suites in the close-out block, the live web card, and the install/Enable path
  on this machine. **The portal spike PASSED (`S0 RESULT PASS`: keyboard-only grant, `RESTORE no-dialog=true`,
  both chords pasted the marker twice) and S1–S4 are deployed; see **Track B/C** at the top. The owner has also
  verified the mic/hold behaviour, all four Settings dropdowns and a **real portal paste in Kate**
  (2026-10-27). **Owner-owed now:** only a real press of a *changed* chord (the take verified here was
  synthetic `xdotool`) and the identical-chord decision.

### Contracts you can rely on
- **Worker `/health` → `text_model`**, on **both** workers and in the same shape. The CUDA worker adds VRAM
  numbers (`band` `off`/`swap`/`room`, `need_mb`, `whisper_mb`, `whisper_worst_mb`, …). The **native Mac worker
  always reports `band:"room"`, `mem_kind:"unified"`**, leaves what it cannot know `null`
  (`kv_mb`/`peak_mb`/`need_mb`/`min_total_mb`, `whisper_mb`), sends **`context_options: []`** (mlx-lm allocates
  lazily, so the card shows the bare 8K/16K/32K without MB figures) and **`download_supported:false`** (no
  download route: the MLX model must already be in the models folder; `supported` is the mlx-lm runtime probe).
- **`POST /text/context {"n_ctx": 8192|16384|32768}`** on both workers → the fresh `text_model` block. The app
  pushes the choice and stores it only when the worker accepts. `/text/generate` answers **413** for a payload
  that cannot fit the context — it is refused, never truncated.
- **`GET /api/textmodel`** → `builtin{band, reason, mem_kind, gpu_name, total_mb, free_mb, need_mb,
  headroom_mb, whisper_mb, whisper_worst_mb, n_ctx, n_ctx_saved, context_options[], models[] (installed,
  download, disabled_reason, allowed, default), runtime, loaded, evicted_whisper, unload_whisper,
  unload_default, risk, error, error_detail, context_pending, download_supported, download_reason}`. The app
  never recomputes a band — the worker owns it.
- **`POST /v1/text/translate`** (and `/openai/v1/text/translate`): unchanged `{text, target, source?}`, saved
  vocabulary applied server-side, no model field needed; **verified today ar → en with `engine:"builtin"`**.
  English dictation still uses `/v1/audio/translations` (Whisper's own translate task).
- **Model residency (live since `4fcabcd` + `083f518`):** app `POST /api/workers/{id}/models/{model_id}/unload`
  → the worker's `{ok, unloaded, was_loaded, freed_mb, models}` (200 even when it was not resident; 404 unknown
  id; 409 busy), and `DELETE /api/workers/{id}/models/{model_id}` → `{ok, removed, freed_mb, freed_bytes,
  models}` (409 `busy` / `model_loaded` / `downloading`, 404 `model_not_found`, 500 when the volume refuses the
  unlink). Built-in text model: `POST /api/textmodel/builtin/unload`, `POST /api/textmodel/builtin/download`
  (+ `/cancel`), `DELETE /api/textmodel/builtin/model`. The worker's `models[]` rows carry `disk_mb`,
  `can_remove`, `remove_blocked_reason` (`in_use` | `transcribing` | `downloading`) and `remove_reason`. A
  native/MLX worker without these routes answers 409 — the UI then says the model is managed elsewhere.
- **Clean up / export semantics:** the job keeps `cleanup_mode` (`original` | `cleaned`); exports take
  `?cleaned=1|0` (absent = the job's stored switch), cleaned files are named `…_cleaned`, the JSON export
  carries one copy and `exported:"cleaned"`, and document generation follows the stored mode unless the request
  sends `cleaned`.
- **Per-run clean-up model override: IN since `2156c9a` (#46).** `POST /api/jobs/{id}/cleanup` takes optional
  `{source?, model?, provider_id?, confirm_cloud?}` (a per-run `base_url` is refused — change it in
  System → Wording; a built-in `model` is a card key such as `3b`). A **single-job** read carries `copy`
  (`{run_id, source, provider_id, model, model_label, at, sec, lines_changed, words_changed, transcript_model,
  ready, reason}` — frozen at run time, never the last attempt), `stale_reason`
  (`edits` | `filter` | `transcript`), `stale_count`, `lines_edited` and `edited_idx`; `GET
  /api/jobs/{id}/cleanup` adds `runs[]` (newest 10) + `runs_total`. `copy` and `edited_idx` are **not** in the
  `GET /api/jobs` list.
- **Mac-side fix in this batch (`64cc75d`):** the native worker now **publishes `text_model`** (band `room`,
  unified memory) so **Built-in stays available on the Mac**, and it serves `POST /text/context`. This **must be
  verified on the real Mac**: `worker/test_worker.py` cannot run off-Mac (it needs mlx; this tree ran it with a
  stand-in, 23 tests), so run `~/whisper-env/bin/python -I -B -m unittest discover -s worker` on the Mac and
  check `/health` there reports `band:"room"` with `download_supported:false`. The Mac half is untested here.
  **Correction (29 Oct, checked on the real Mac):** the block is published (`band:room`, `n_ctx 16384`,
  `download_supported:false`) and `worker/test_worker.py` passes on the Mac, but the built-in reports
  `supported:false` because `mlx_lm` is not installed in `~/whisper-env` — so "Built-in stays available on the Mac"
  is not true in practice; the Mac uses LM Studio/Ollama/cloud (decision pending, `docs/plans/P8-MAC-PLAN.md` G3).
- **Linux-only — do not assume any of it on the Mac:** the host helper (`worker/host-helper.sh`, its systemd
  user service, `/api/dictate`), `~/.config/whisper-asr/dictate.conf`, the three `.desktop` entries and their
  `X-KDE-Shortcuts`, and the KDE portal work: the S0 spike (`whisper-dictate --portal-test [--restore]`,
  `dictate/linux/paste_portal.py`) **exists and has been run**, while its S1 keys `PASTE_PORTAL` /
  `PASTE_CHORD` **do not exist yet** and the portal paste itself is unbuilt. macOS pastes through
  Accessibility/`CGEvent`, not through this code.
- **Strictly Mac-only:** the Swift menu-bar app itself, its packaging and signing (ad-hoc `swiftc`, output
  git-ignored), its own hold/dictate UX and mic picker, and its real-device tests.

The dated blocks below are the running record of each stage, kept as written; where something has since
changed, the correction is marked inline.

## History — 2026-10-26 close-out as written earlier (#44 stage 4, P8 #45, the portal spike built)

> **Corrections at the head of this block (added 2026-10-26 ~22:05 +04, everything else is as written):**
> (1) The installed dictation copy **was** refreshed (`21:53`, md5s match `dictate/linux/`), so it *does* have
> `--portal-test` — the “run it from the repo, not the installed copy” instruction below is obsolete.
> (2) The spike **has now been run**: consent accepted, `START devices=1` = keyboard-only grant, and a later
> `--restore` showed no dialog; the chord signature bug found by that run is fixed in `0b09aa6`. See Track B.
> (3) `#46`, `#47`, `#48` are no longer “design only”: `#46` and the `#48` row UI are **live**, `#47` is
> approved and **not implemented**. Track A and “Remaining work” replace the “Queued — design only” note.
> (4) The “state to know” note moved: `GET /api/textmodel` today answers `n_ctx_saved:32768` against a worker
> `n_ctx:16384` (`context_pending:true`), the 3B is **resident** (Whisper is not), and
> `text_model_name:"qwen3.5-2b"` with `builtin_model:null` is unchanged. Still cosmetic, still not renamed.

> **Close-out, 2026-10-26 — #44 is finished at stage 4; the P8 Linux half is built and waits on your desktop
> tests: one real dictation run and the KDE portal spike.**
> **Commits since `e78b5f5`** (all pushed; `main` == `origin/main`, 0 ahead / 0 behind): `6248900` design **#45**
> mic bubble / pill / settings (approved) · `c7ec3b1` KDE Wayland paste plan · `c962968` P8: the helper finds the
> owner's session, so **Start works after a reboot** · `bcf4cb3` P8 **#45** pill, bubble and settings pass (shadow
> + 28 % rim inside 66×66 / 310×66 toplevels, collapsed level slot, drain, quiet countdown) · `64cc75d` **#44 stage
> 3**: app passthrough + web Wording panel + worker `text_model` and `POST /text/context` on **both** workers ·
> `bf9a714` P8 **KDE portal S0 spike** (`--portal-test`, owner-run) · `d799adc` worker llama.cpp **0.3.36** so
> Qwen3.5 (`qwen35`) can load (V0 registry spike).
> **#44 stage 4 — deployed and verified (2026-10-26).** `whisper-asr-api:textstage2` was tagged
> `whisper-asr-api:local` (same image id `sha256:62cc6318…`, 5.86 GB) and the worker container recreated; the
> pre-#44 image is kept as `whisper-asr-api:pre44-backup` (3.93 GB). `/health` on this 8 GB card:
> `text_model.supported:true`, `band:"swap"`, `reason "8.0 GB VRAM · fits if Whisper is unloaded"`,
> `mem_kind:"vram"`, runtime `llama.cpp` **installed** (`llama-cpp-python` **0.3.16** — the live image predates
> `d799adc`), default `n_ctx 16384`, and `context_options` 8K/16K/32K = 2636 / 3212 / 4364 MB total.
> **Weights:** the 3B GGUF came down through the card itself — 2 104 932 768 B, checksum verified, download `done`
> 08:22–08:23 Z, `installed:true`; the 7B row is `allowed:false` with `7B needs 16 GB VRAM — this card has 8.0 GB.`
> **Real checks:** Arabic clean-up through `/text/generate` fixed the punctuation; Arabic → English through the
> app's `POST /v1/text/translate` answered `engine:"builtin"` (re-run during this docs pass, 2026-10-26:
> `Hello, how are you? Meeting in the main office at 10 AM tomorrow.`); the Context selector pushed 32768, the
> worker reloaded the model and translated at 32K; the Whisper swap was proven (`evicted_whisper:true`, the next
> 1 s transcription reloaded it, `whisper_mb 1542`); `features.builtin_text_model:true`; the live **Wording** card
> was checked at 1440 and 390 (this card, `8.0 GB · fits if Whisper is unloaded`, `qwen2.5-3b-instruct`,
> Context 16K +1.1 GB, the tick on with its cost sentence, 7B disabled with its sentence, no Download because
> installed).
> **State to know before touching #44:** `GET /api/textmodel` **today** answers `n_ctx_saved:32768`,
> `context_pending:false` — the app is left on 32K (16384 is the default); set it back in the Wording card if you
> want the default. `GET /api/settings` still carries `text_model_name:"qwen3.5-2b"` (a name left from the LM
> Studio trial) while the Built-in path runs `qwen2.5-3b-instruct`, and `/v1/text/translate`'s `model` field
> mirrors that saved name, so it does **not** name the GGUF that actually ran. Cosmetic; not changed here.
> **Gates (this tree, run by the implementers / QA / reviewer):** app pytest **877 passed, 1 skipped, 1 failed** —
> only the known environmental `tests/test_mcp.py::test_document_instructions_and_save`;
> `tests/test_text_models.py` **68**; CUDA worker **124**; native worker **23** with a stand-in mlx (the real Mac
> run is still owed); GTK **192** (the portal spike added 31), `--self-test` **62**, shell **101**; installer
> **185**; host helper **58**; web **558** + `tsc -b --noEmit` clean; `test_portal_bus.py` **2/2** under
> `dbus-run-session`.
> **Owner-only (nothing an agent can prove):** the two KDE chords firing, a real microphone take typed into a
> focused window, the hold/release of the bubble on the real KWin session, auto-stop on real speech and room
> noise, a paste into a **native Wayland** window, and now the **portal spike run** (below).
> **P8 KDE portal S0 spike (`bf9a714`) — built, never run.** `dictate/linux/paste_portal.py` plus
> `whisper-dictate --portal-test [--restore] [--no-paste]`: it probes the Remote Desktop portal (`NameHasOwner`,
> version ≥ 2, the keyboard device bit, no autostart), then `CreateSession → SelectDevices (types=1,
> persist_mode=2) → Start`, pastes a clipboard **marker** with Ctrl+V and Shift+Insert, and prints what the
> portal stored plus the exact revoke command. **Your command — the repo copy, because the installed copy
> (`~/.local/bin/whisper-dictate` + `~/.local/share/whisper-dictate/`, both 12:20) predates this commit and does
> not know the flag until Enable dictation refreshes it:** `dictate/linux/whisper-dictate --portal-test`, then
> `--portal-test --restore`.
> **What it proves:** whether KWin grants **keyboard only**, with no screen pick. If KDE's dialog asks for a
> screen or a window, or the granted `devices` lack the keyboard bit, it exits **`ABORT-D7`** and the portal
> route is dropped for the fallback (`ydotool`). `--restore` must then print `RESTORE no-dialog=true` (a
> `Response` in under 5 s). **Token:** `~/.local/state/whisper-asr/portal-token` (JSON, 0600; a wrong mode is
> repaired and logged, bad JSON ignored, never printed). **Revoke:** the command the spike prints,
> `flatpak permission-remove remote-desktop <app-id>` (KDE ships no remote-desktop KCM).
> **S1–S4 are not built** and wait on that evidence: no portal path in `type_text`, no Settings row, no
> `PASTE_PORTAL` / `PASTE_CHORD` keys.
> **Honest note on the build:** one early private-bus test inherited the real session bus and issued
> `RequestName` for the portal's name with `DO_NOT_QUEUE`; it failed because the real portal already owns that
> name (no dialog, no keysym sent). The file now always re-execs under `dbus-run-session`, and `dictate_core`'s
> sandbox drops `DBUS_SESSION_BUS_ADDRESS` / `XDG_CURRENT_DESKTOP`.
> **Queued — design only, no code:** **#46** Cleaned vs Original plus a per-run clean-up model (architect
> analysis done, mockup in progress; the per-run override is **not** in the API yet); **#47** the built-in
> registry rows, including **Remove from disk** for the built-in (mockup in progress); **#48** the same
> **Remove from disk** on the Whisper rows (mockup in progress). Their untracked files under
> `design/whisper-ui/` belong to the designer — leave them uncommitted. Numbering: **#45** the pill/bubble pass,
> **#46** the cleanup pair, **#47** the registry, **#48** Whisper remove.
> **#44 registry refresh (V0 spike, committed as `d799adc`; not deployed):** llama.cpp **0.3.36** is what Qwen3.5
> (`qwen35`) needs — 0.3.16's vendored llama.cpp refuses it. Worker suite **124** OK; the 2.5-3B numbers are
> unchanged (peak delta **2595 MiB** at 8K); Qwen3.5-2B loads (**1.9 GB** resident at 4K); thinking is **already
> off** with the unsloth template (that corrects the earlier "needs suppression" note); the image goes **5.86 →
> 10.5 GB** (**+4.64**, built as `whisper-asr-api:textq35`, **not** the running worker). **Not measured:** the 4B
> at 16K and the `room` band. The registry proposal's **owner decisions Q1–Q7 are still open**, the default stays
> `qwen2.5-3b`, and the new rows are not built.
> **What is next.** P8 finishes with the Mac Swift half (the other session) and, on Linux, the portal stage
> **S1–S4 only if your spike run says yes**. In between, **#46 → #47 → #48** are design-first (mockups, then
> owner answers, then code). After P8 the owner's order is **P4 Speakers → P5 Meet + Teams → P6 Groq + OpenAI**
> (checklist), and P4 also starts with a mockup.


> **GitHub history rewritten (owner approved, 27 Oct):** all 96 commits re-sanitized with git-filter-repo (in Docker): real laptop IP, `gpu-laptop`, `app.local`, two real job ids, and personal author emails (→ GitHub noreply / `hermes@local`). Force-pushed `3310a53` → **`9225d9f`** (`--force-with-lease`). Every clone must re-sync: `git fetch origin && git reset --hard origin/main` (after saving any unpushed work as a patch). Old history kept only as a local bundle in the Mac session's scratchpad until both machines are re-synced.

> **Deploy (29 Oct, Mac):** GitHub 261c000 (local 7b6c1d6: #54 LM Studio residency, #49 B1+B2 custom GGUF models, mobile-native polish, hold-to-talk/dictation-card fixes) deployed: app container f3939d451f22 created 10:23 +04 (after the 10:21 commit), healthy, 127.0.0.1:9000 only (LAN closed, verified). Native worker and host helper not restarted (worker.py unchanged; the helper change is Linux dictation only). 6 jobs kept; /api/textmodel, /api/history/summary, /api/vocabulary 200. Tests: backend 1194 passed / 1 skipped; web 998 / 51 files, tsc clean.

> **Deploy (28 Oct, Mac):** GitHub 480aa6d (local b60fbf4: #52 structure pass, #53, #50 S1–S5, #47, per-run clean-up model, tablet layout) deployed: app container 0340527f5038 created 18:44 +04 (after the 18:34 commit), healthy, 127.0.0.1:9000 only (LAN closed, verified). Native worker not restarted (worker.py unchanged; supervisor pid 45470, up since 27 Oct 15:07), online through the app (its /health now asks for the worker token). 4 jobs kept. Tests: web 864/48 files + tsc clean; backend 1099 passed, 1 timeout in `test_detect_then_fixed_language_and_lead_in` under parallel load, then `tests/test_workers.py` 80/80 three times alone.

> **Deploy (27 Oct, Mac):** GitHub e037b14 (local a24b668) deployed: app container a7b760aac5b0 created 12:09 +04 (after the 12:05 commit), 127.0.0.1:9000 only (LAN closed, verified); native worker restarted on the new `worker.py` (text_model block) — supervisor pid 8061; helper pid 7661. Health healthy, worker online with `text_model` in /health; Transcribe/System/History render, 0 console errors; 3 jobs kept.

> **Deploy (25 Oct, Mac):** everything through GitHub da979ec (P3.8 S1–S7, P8 Linux half, clear history, helper service) deployed with `make up`; app on 127.0.0.1:9000 only (LAN closed, verified); worker 70432 not restarted; helper online. On macOS the helper-service script has no systemd, so it wrote an XDG autostart file (unused by macOS) and started the helper directly. Smoke: Transcribe/System/History/API render with 0 console errors; /api/vocabulary, /api/dictate, /api/history/summary 200; POST /api/search 200.

> **Incident + deploy (23 Oct, Mac, ~12:20 local):** the app container had been recreated at 12:01 bound to **0.0.0.0:9000** (reachable on the LAN, no password); cause found in shell history: a manual `docker compose down -v` + `docker compose up -d` at ~12:01 with a locally edited docker-compose.yml (later `git restore`d). **`down -v` deleted the `whisper-asr_whisper-data` volume: all jobs, transcripts, call audio, settings, provider keys, prompts and workers on the Mac are gone** (volume recreated 08:01Z, empty). Survivors: generated documents (HTML/PDF) in `~/Downloads/whisper-asr/<job>/`, original recordings in `~/Downloads` (AUDIO-…m4a, recording*.m4a). Never run `docker compose down -v` / `make clean` on the Mac unless the owner wants a full wipe. Redeployed with `make up` (also ships System tabs #32) → back on **127.0.0.1:9000**, LAN closed (verified). Worker supervisor now pid 70432 (restarted earlier by the owner's Set-up test). Rule: on the Mac never set APP_BIND; LAN exposure only with an access password.

> **Status (24 Oct, P8 Linux half shipped; Mac half still to come).** Four stages built and verified in
> this tree — design changes **#42 (Whisper Dictate app), #42i (dictation setup card), #43 (clear all
> history)** — and committed/pushed as part of this stage.
> <!-- commits: f1d2d8d (S1 clear history), 45c5f2e (S2+S3 installer/app/translate), plus the web-UI + docs commit that follows them -->
> **S1 Clear all history (#43):** `GET /api/history/summary`, `POST /api/history/clear {"confirm": true}`
> (a strict JSON boolean: 400 when missing, 422 when not a bool, 409 with `running_jobs` while jobs run)
> and `GET /api/history/clear` for progress. It deletes jobs, audio, transcripts, documents and the word +
> meaning indexes, and keeps workers, settings, vocabulary, providers and prompts. It never touches
> `~/Downloads/whisper-asr` or the worker's own job history, refuses new ingests with 503 while it runs,
> and never touches an active job. UI: a History block at the end of Settings → Storage & access
> (confirm → per-kind progress → green result / red partial, disabled while jobs run).
> **S2 Dictation setup (#42i):** seven host-helper actions (`dictate_enable`, `dictate_turn_off`,
> `dictate_uninstall`, `dictate_shortcuts`, `dictate_autostart`, `dictate_open`, `dictate_open_settings`)
> plus `worker/dictate-install.sh`, which installs to `~/.local/bin` and `~/.local/share/whisper-dictate/`,
> writes three `.desktop` entries (the visible app entry with no chord, the hidden dictate entry
> `Exec=… --toggle`, the hidden translate entry `Exec=… --translate` — KDE runs an entry's Exec verbatim for
> its chord, so a chord on the verbless visible entry typed nothing; fixed 2026-10-24 — an existing install
> migrates on the next **Enable dictation** and keeps its chord), refreshes the menu
> cache with `kbuildsycoca6`,
> adds autostart and seeds a 0600 config. Uninstall keeps the config unless `remove_settings: true`; the
> container never writes host files. API: `GET /api/dictate`, `POST /api/dictate/actions`,
> `GET /api/dictate/actions/{id}`.
> **S3 Whisper Dictate app (#42):** native GTK3 `dictate/linux/whisper-dictate` — one always-on-top window that
> never takes focus, in two shapes (the idle 56×56 mic bubble and the 300×56 pill) with eight pill states, a tray
> icon, a settings window, a single-instance socket, `--self-test`, and the headless `dictate.sh` fallback
> installed alongside; `dictate_core.py` plus four symbolic icons.
> **Owner's late scope: the second dictation key translates into a language you choose.** English keeps
> `/v1/audio/translations` (Whisper's own translate task); any of the **25 other target languages**
> transcribes with the normal fields and then calls `POST /v1/text/translate` (also
> `/openai/v1/text/translate`), which uses the selected text model and applies the saved vocabulary
> server-side. `TRANSLATE_TARGET` in the config; the pill, tray and card say `Translate → Arabic`;
> failures say `Couldn't translate — <reason>` and type nothing. Contract: `docs/API-CONTRACT.md` →
> "Dictation translation", "Clear all history", "Dictation setup".
> **S4 card:** `DictationCard` in System → This machine (Not set up / Installing… / Ready / Off / Error,
> `Enable dictation` top-right, `What gets installed` disclosure, two shortcut recorders with Apply/Cancel,
> autostart, `Turn off`, `Remove dictation…` with `Also delete my settings` off by default, `Open app`,
> `Open Keyboard Settings` / `Copy command`). Linux-only; hidden on macOS.
> **Bug-fix batch, 2026-10-24 — committed as `9d62065` and pushed.** The three owner reports
> (Translate target picker, Apply not saving, shortcut only launching the app) plus the two late asks
> (hold-to-talk with auto-stop, and Enable installing its own system packages).
> **Card:** a click now shows Installing… / Removing… at once, with a live step list (`packages` first for Enable)
> that the helper's own steps replace as soon as it reports the action, instead of an idle card while the POST is in
> flight; a finished `turn_off`/`uninstall` holds the state it produced and re-reads up to 7 × 1.5 s, so a stale
> `dictate.json` can no longer bring back Ready/Turn off over a removed app (it says "Reload to see the updated
> state." when the reads never agree); every mutation is locked while the helper is offline; Apply keeps the
> recorded chord on a refused POST.
> **App:** at rest a round **56×56 mic bubble**, hold it to dictate and release to stop (a release the window
> never received is caught by polling the pointer, so a take cannot run to the limit with the button up); during
> a take it expands into the 300×56 pill and collapses back when the 5 s `Done · typed` drain ends, instead of
> vanishing. **Auto-stop:** once speech has been heard, `SILENCE_SEC` (2.5 s) below `SILENCE_RMS` (0.01) ends the
> take and transcribes it — never before the first speech, any sound restarts the wait, `0` = never; the pill
> reads `Auto-stopped · N s of audio` while it posts. New config keys `AUTO_STOP_SILENCE`, `SILENCE_SEC`,
> `SILENCE_RMS`, `SHOW_MIC_BUBBLE` (an older config keeps the defaults; booleans are written `on`/`off`) with
> Settings rows **Stop after silence** (Dictation) and **Mic bubble** (Pill); `SILENCE_SEC=0` survives Save. A windowless `--no-pill` run (tray and notifications only) still enforces
> the `MAX_SECONDS` limit and the silence auto-stop instead of ignoring both (found by QA, fixed in this batch).
> **Enable dictation** starts with the `packages` **System packages** step: it checks each component and installs
> only the missing ones from a fixed table (pacman/apt-get/dnf/zypper, the distribution read from
> `/etc/os-release`), fails only on a required one (recorder, GTK 3, an AppIndicator typelib, one typing path) and
> merely notes a missing optional one; root through pkexec (also tried with no terminal, where it fails fast),
> else passwordless `sudo -n`, else the exact copyable command. Enable no longer fills in default chords, so an
> installed chord is kept or migrated. Details: `docs/API-CONTRACT.md` → "System packages",
> `dictate/linux/README.md`.
> **Verified numbers (24 Oct batch, `9d62065`):** app pytest **831 passed, 1 skipped, 1 failed** — the failure is the known
> environmental `tests/test_mcp.py::test_document_instructions_and_save`; `sh worker/test_host_helper.sh` →
> host-helper **49** + dictate-install **154** checks, 0 failed;
> `python3 -I dictate/linux/test_whisper_dictate.py` → **133 tests OK**, `--self-test` → **62 passed**,
> `sh dictate/linux/test_dictate.sh` → **101 passed**; web **496 tests**, lint clean, build OK.
> From the earlier S1–S4 build, on the laptop app `:8010` the new endpoints answer and a real local LM Studio model
> answered `/v1/text/translate` in Arabic. The live `:8010` app was rebuilt for this batch (healthy) and Whisper
> Dictate was reinstalled through the card's own `enable` (all six steps done; `packages` reported everything
> installed; the chords `Meta+Alt+D` / `Meta+Alt+T` were kept; the app restarted on the new code), so the card's
> new states and the mic bubble are live and waiting for your test.
> **Not verified (needs your desktop):** the real KDE shortcut firing (compositor → app), a real microphone take
> typed into a focused window, **holding the mic bubble and releasing it** on the real KWin session (its press/
> release, the 56→300 px growth and the collapse back; the sizes it asks for are only checked headlessly),
> **auto-stop on real speech and room noise**, and pasting into a **native Wayland** window (`wtype` is still
> blocked by KWin — today the app falls back to the clipboard + `xdotool` Ctrl+V; the planned fix is KDE's **Remote
> Desktop portal**, not implemented, with `ydotool` as an optional fallback), the **pkexec password window** during
> the packages step, the KDE panel/tray look and the pill's shadow on your Plasma theme, whether KDE honours the
> quoted `Exec` and re-reads a changed `.desktop` comment, and real KDE shortcut-conflict detection (not
> implemented — only the manual fallback links). The Mac Swift menu-bar half is **not built in this tree**; it can
> consume the documented contract. A full browser click-through of the setup card against a live host helper is
> also untested (the web tests mock the API; the helper path was proven headless).
> **Open decision (security, found in the final review):** `enable` can now install system packages as root, and
> `POST /api/dictate/actions` accepts a request with no `Origin` (curl) from the LAN — the access password is
> optional and unset here. Before this batch the same surface could only write into `~/.local`; today a LAN
> client can raise the polkit password window on your desktop, or install packages without a prompt on a
> passwordless-sudo machine. Not changed in this commit (it needs your call: require the access password for
> `dictate_*` mutations, restrict them to loopback, or accept it on a trusted LAN). Recorded for the next batch.
> **Archive cleared by the owner — confirmed 2026-10-24:** at **12:27:03Z** the owner used the
> **Clear history** action in the web UI themselves. 37 recordings and their 37 transcripts (74 items,
> **48,108,741 bytes**) were deleted on purpose; no backup existed and the audio is unrecoverable.
> Deleted row text may still exist in SQLite free pages (`secure_delete=off`) but was not recovered.
> `~/Downloads/whisper-asr` (8 exported document files, 2 folders) was **not touched**, by design.
> **This was not a QA or agent action** — the earlier attribution to a UI click during QA was wrong and
> is corrected here. The QA lesson still stands for future testing: never point a dev image with a
> destructive endpoint at the instance holding the only archive; snapshot the volume first.
> Two real guardrail breaches remain on record: agents briefly opened a real `systemsettings` KCM and
> briefly started the real GTK app on your session during tests — both were closed immediately and wrote
> nothing to your real home.
> **Fixed in the working tree, 2026-10-24 (uncommitted):** the known issue "in Whisper Dictate →
> Settings the **Translate target** dropdown opens but closes instantly when clicked, so a target cannot
> be picked" was fixed by replacing `Gtk.ComboBoxText` with a `Gtk.MenuButton` + scrollable `Gtk.Popover`
> (26 rows, 360 px cap) in `dictate/linux/whisper-dictate` (`SettingsWindow._build_target_picker`).
> Clicking a row picks the target, closes the popover and updates the button label + hint; Up/Down +
> Enter and Escape work; `TRANSLATE_TARGET` is still the source of truth and the same 26-code allowlist
> applies. Verified headless: the app's unit tests and `--self-test` (133 / 62 in this batch), plus a GDK broadway
> widget check (click picks, Enter/Escape close, scroll uses the viewport adjustment, the window's preferred size is
> unchanged vs the pre-fix build). **Not verified:** a real click on your Plasma/X11 session — that needs the
> installed app rebuilt and your test. Recorded in memory as `dictate-translate-target-dropdown-bug`.
> **Known issue 2 (owner, 2026-10-24) — fixed in the working tree, pending install/test:** in the **web
> Dictation card**, recording a shortcut and pressing **Apply** did not save it. The card now keeps the
> row/error on a refused POST, disables mutations while the helper is offline, force-refreshes until the
> saved chord appears (C1/W1/W2/W3 from the review fixed), and shows an upgrade prompt on a pre-fix
> install. Recorded as `dictate-shortcut-apply-does-not-save`.
> **Known issue 3 (owner, 2026-10-24) — fixed in the working tree, pending install:** pressing the
> dictate shortcut only launched the app, because the installed visible `.desktop` entry carried the
> chord with `Exec=whisper-dictate` (no `--toggle`). The installer now writes a hidden dictate entry
> with `Exec=… --toggle` + the chord, keeps the visible entry chordless, and migrates the old layout on
> **Enable dictation**; `worker/test_dictate_install.sh` covers it (162 checks now, the chord migration included).
> **Your next steps:** rebuild (`make up`), open **System → This machine** and press **Enable dictation** (the card
> lists what gets installed, system packages first — only the missing ones; the shortcuts default to `Meta+Alt+D` /
> `Meta+Alt+T`, an installed two-entry install keeps its chord, and both can be re-recorded). Then open
> **Whisper Dictate → Settings** from the tray, pick a **Translate target** (leave `en` to use Whisper alone) and
> look at **Dictation → Stop after silence** and **Pill → Mic bubble**. Put the cursor in any app: hold the round
> mic bubble while you speak and let go, or press `Meta+Alt+D`, speak, press it again; `Meta+Alt+T` types the
> translation into that target.

> **Follow-up batch, 2026-10-25 — four owner reports.** The Settings scrollbar fix is **committed as `b9fb00e`**; the
> other three are in the working tree (uncommitted when this was written; the commit follows).
> **Settings scrollbar (`b9fb00e`, your screenshot):** the Settings form's scroller no longer overlays the Model /
> Language / Translate target controls. The form scroller has `set_overlay_scrolling(False)` so the bar gets its own
> width, plus a 12 px gutter on the form, and the **Stop after silence** units label is now two lines
> (`seconds of quiet` / `(0 = never)`, same words) because one line no longer fits beside the bar at that width. The
> window is now exactly the approved **500 px** wide — it was silently **512**, because that row's 472 px minimum
> overrode the requested size. Verified with a headless Broadway geometry check that measures the actual clearance
> (the scrollbar's origin minus the form's allocation), not just the properties, and both mutations (gutter dropped,
> overlay scrolling re-enabled) fail it. Not verified: your real KWin/Plasma look at your font size and a real click
> on the arrow — needs the reinstall below.
> **Pill stopped showing (owner, this tree):** the pill window could be destroyed out of band and
> `pill_destroyed()` left `self.pill = None` with **no recreation path**, so takes still recorded, transcribed and
> typed, but no pill ever appeared again — the only feedback left was the "Listening… press the shortcut again to
> stop" notification, which is exactly what you saw. Now: one `_ensure_pill()` rebuild path used by every show,
> collapse and tick; a `lost()` check on the **actual screen state**, not the widget flags: hidden, a window the
> compositor unmapped while GTK still calls it visible and mapped (`unmap-event` / GDK `WITHDRAWN`), or one sitting
> outside every monitor's work area (a first map still pending is *not* lost, so nothing flickers); a repair that
> re-shows or re-places it, at most once every 2 s so an unrecoverable window cannot spin or flood the log; and a
> 2 s idle health watch that exists only while a bubble is wanted — never the 10 Hz ticker. A window destroyed at
> once again is left to that watch instead of a create/destroy loop, and a destroy during Quit is expected and
> silent. One log line each in `~/.local/state/whisper-asr/dictate.log`: `pill window mapped` / `unmapped` /
> `destroyed` / `recreated` / `re-shown` / `moved back on screen`. **24 new tests** (suite 133 → 157, green three
> runs in a row), all failing on the pre-fix build; the Broadway harness now probes a free TCP port (8080+display)
> and drops a daemon that dies after printing "Listening", which removes the ~1-in-20 probe skip that used to
> mask a real failure.
> **The exact trigger of the destroy is not proven** (a WM/compositor `GdkWindow` reconfigure is the suspect); the
> new log lines will catch it next time, and your real-session confirmation is still owed.
> **`https://app.local` came back as `http://` (owner, this tree):** `app_url()` in
> `app/src/whisper_app/dictate_api.py` built the install address as `http://{Host}` with the scheme **hardcoded**, so
> a first **Enable dictation** from your Caddy page seeded `http://app.local` into `dictate.conf` and the install
> record. The scheme now comes from `X-Forwarded-Proto` (only `http`/`https`, first value of a comma list), else
> from the connection's own scheme, else `http`; the host still comes from the `Host` header and must match
> `APP_URL_RE`, so no other header can put an address there (`Forwarded:` is deliberately not trusted).
> `worker/dictate-install.sh` needed **no change** — it already preferred the config over the request — and that is
> now proven by 8 new installer checks (fresh https seed, a later http Enable keeps https, `set_shortcuts` /
> `set_autostart` untouched, a Settings save reported by `status` at once and by `dictate.json` within one poll);
> 11 new parametrised cases cover the scheme mapping. Remaining edges: an install record written **before** this fix
> still says `http://` until the next Enable (only visible if the config is missing, because `status` prefers the
> config), a proxy that sends no `X-Forwarded-Proto` falls back to the connection scheme (plain http behind TLS
> termination), and a client that reaches `:8010` directly can spoof the header on a first seed (the host is still
> validated, so the result is unusable but harmless).
> **Models rows clipped on System → Worker → Models (owner, this tree):** the four-column grid in
> `web/src/styles.css` had 200/160/200 px floors plus `white-space: nowrap` tags, which pushed the `installed` pill
> and the `Live` / `Final` tags past the card edge at 1440/1280 CSS px and at 150 % zoom. Now the model and detail
> columns have zero floors (the status column keeps a 200 px minimum so the pill and tags still fit), every grid
> item is `min-width: 0`, `.mst` / `.mdl` may wrap, and the two-line row layout applies up to **1900 px** instead of
> 1180 px — the Worker card is only about half the viewport minus ~145 px, so four columns need a ~1900 px window
> (2560 full-screen). New `web/e2e-models.cjs` (Playwright against the mock UI in the
> `whisper-asr-tools` image) asserts no clipped tag and no horizontal overflow for three row states at 2560, 1920,
> 1901, 1706, 1440, 1280, 960, 853 and 701 CSS px — and that each row really renders its status (`installed`,
> `Final transcripts` / `Live`, `Download`, `Cancel`), so a broken fixture cannot make the layout checks pass
> silently (a bogus expected label fails all 27 combinations). The visual design is unchanged. Not verified: the VRAM-row
> variant (there is no mock state for it) and your real Mac viewport/browser zoom.
> **Verified numbers (this batch):** app pytest **842 passed, 1 skipped, 1 failed** — the failure
> is the same known environmental `tests/test_mcp.py::test_document_instructions_and_save`; GTK
> `python3 -I dictate/linux/test_whisper_dictate.py` → **157 tests OK** (three runs), `--self-test` → **62 passed**,
> `sh dictate/linux/test_dictate.sh` → **101 passed**; `sh worker/test_dictate_install.sh` → **162** checks and
> `sh worker/test_host_helper.sh` → **49**, 0 failed; web **496 tests** + `tsc -b --noEmit` clean, and the Playwright
> models check PASS at all nine widths.
> **Committed and installed 2026-10-25 (`1265534`, pushed):** the app was rebuilt (`:8010` healthy, the new CSS is in
> the bundle) and Whisper Dictate was reinstalled through the card's own `enable` (all six steps done; `packages`
> reported everything installed; the chords `Meta+Ctrl+D` / `Meta+Alt+T` and your config — `APP_URL`
> `http://127.0.0.1:8010`, `SILENCE_SEC=0` — were kept). Verified live on the desktop: the request carried
> `https://app.local` while the saved address was kept (the HTTPS fix end to end), and destroying the bubble
> window out of band (`xdotool windowclose`) was logged as `unmapped` / `destroyed` / `recreated` / `mapped` and the
> 56×56 bubble was back at its place within one second.
> **Re-verified and running 2026-10-26 (08:34 +04, after the reboot):** the tree is `9080393` / `1265534`; the app
> image `c9d0bb6a7127` was built from that commit and the container was recreated — `:8010` healthy, and the served
> `index-CxZGyvco.css` carries `minmax(0,1.3fr)` and the 1900 px block. **Live check on the running app**
> (Playwright/Chromium, real data): System → Worker → Models shows 2 rows with **no clipping** at 2560 / 1706 /
> 1440 / 1280 / 960 CSS px — `installed` plus `Live` / `Final` sit inside the card (at 1440 the card is 573 px and the
> status column ends 11 px inside it), no row/container horizontal scroll. Whisper Dictate was reinstalled through
> `enable` again (chords and config kept) and is **running** (pid 980957).
> **Two honest gaps found today.** (1) After the reboot the app was **not running** (the log shows it stopped at
> 19:15 on 25 Oct) and the helper's own Start step could not start it: the systemd user service has **no `DISPLAY` /
> `WAYLAND_DISPLAY`** in its environment, so the step reported "no window yet (no display attached)". It was started
> in the owner's session by hand; **open issue**: the helper should be able to launch the app on the logged-in
> session (today that only happens at login via autostart or from the app menu). — **fixed 2026-10-26 in
> `c962968`**: the helper now discovers the owner's session (`DISPLAY`/`WAYLAND_DISPLAY`/`XAUTHORITY`), so
> Start works after a reboot. (2) The owner's config has
> **`SHOW_MIC_BUBBLE=off`** (saved 25 Oct 19:13), so no idle bubble is expected right now — the pill still appears
> during a take; the self-heal was re-proved on the real display with a throwaway instance in a temp HOME (owner's
> instance untouched): destroying its 56×56 window logged `unmapped` / `destroyed` / `recreated` / `mapped` and a
> new window was in place within one second. HTTPS was re-proved two ways: the live `enable` request carried
> `https://app.local` while the saved address was kept, and a fresh seed in a temp HOME with
> `DICTATE_APP_URL=https://app.local` wrote `APP_URL=https://app.local` into both `dictate.conf` and
> `installed.json`. Your real shortcut, a real mic take through the pill, the KWin look, the browser path through
> Caddy and the Mac viewport are still yours to test.

> **Deploy (23 Oct, Mac):** laptop work pulled from GitHub (fa6bde4..06d3644, local d8b8299) and deployed on the Mac with `make up` (app only rebuilt; worker <pid>/<pid> not restarted). Access password is **not set** (open, localhost-only as before). Jobs 7, final_model large-v3. Stopped; next on the Mac is P3.8 when the owner says continue.

> **Deploy (23 Oct, Mac):** laptop work pulled from GitHub (fa6bde4..06d3644, local d8b8299) and deployed on the Mac with `make up` (app only rebuilt; worker 66619/66626 not restarted). Access password is **not set** (open, localhost-only as before). Jobs 7, final_model large-v3. Stopped; next on the Mac is P3.8 when the owner says continue.

> **Status (22 Oct, 15:32Z):** P3.7 is **done and deployed** (QA DEPLOY OK: host helper, This machine card, mic picker, quiet-mic, no speech on mic; Large-v3 default final model). Host helper pid in `run/`. Owner worker unchanged (66619/66626). Open minor issues: /api/host shows `error`/unreachable for ~5 s right after start/setup (cached worker probe; fix: drop the cache when a start/setup finishes); a cancel that lands after the last step succeeded ends `done`. Published to GitHub as a661ad7 (sanitized, base for the next publish = local 1d271e9+). **Stopped until the owner says continue** (next: P3.8).

> **P7 audit (22 Oct, architect, nothing built):** the `homelab` worker is **merged at file level and verified** — `worker/cuda/{server.py,transcribe.py,Dockerfile.api,docker-compose.yaml}` are byte-identical to the origin's working tree, everything else differs only by sanitisation. **Merging is not P7:** the app has never run on the laptop, and six real blockers remain (base image unreproducible, no buildx, port 9000, silent `make init`, `start_gpu` stub, un-runnable vendored compose). Full findings, task list, decisions and S0–S4: see **"P7 merge audit"** below. `homelab`'s copy is still the only copy of 458 uncommitted lines + untracked `static/` — **freeze it before touching it; never re-copy it here** (it is unsanitised).

- **Plan additions (owner, 22 Oct, from wisprflow.ai):** P3.8 after P3.7 = personal vocabulary (saved names/terms auto-sent as the prompt to every job + live; learn from transcript edits) and quiet-speech gain normalization. P8 after P7 = dictation anywhere (global hotkey + paste at cursor via the host helper, opt-in; mockups first), Polish mode (local LM Studio LLM by default, no paid calls without approval), optional snippets. Order: P3.7 → P3.8 → P4 → P5 → P6 → P7 → P8.
- **OpenWhispr sweep added (owner, 27 Oct; plan only, nothing built):** P8 += voice-assistant key (command → answer at cursor or panel), edit selected text by voice (capture selection, rewrite in place), tone per app kind for cleanup (frontmost-app category → Formal/Casual), streaming dictation (reuse the Live engine), dictation history with re-transcribe and keep-on-failure, cleanup guards (strip a recited dictionary; tell the user when no text model is usable). P4 += echo detection on calls, "This is me" + in-person diarization on one mic. P9 += resume recording into the same note (separate speaker sessions), connectors (Slack post, Linear/GitHub issues from action items; always approval-gated). Small items: per-client API keys (revocable; alongside the access password), reasoning-effort level per task, provider keys validated as typed. Each needs the normal pipeline (architect → mockup/approval → build → QA → review).
- **P8 changed (owner, 23 Oct): build our own dictation app, not OpenWhispr.** `Whisper Dictate`: a small Swift menu-bar app in the repo (e.g. `dictate/`), compiled on the Mac with the existing Command Line Tools `swiftc` (no new installs; `make dictate`, ad-hoc signed, output inside the app folder, git-ignored). Hold-to-talk or double-tap hotkey (Fn via event tap = Input Monitoring permission, or a custom combo), floating listening pill, records with AVFoundation using the mic chosen in the app's picker, POSTs to `http://localhost:9000/v1/audio/transcriptions` (Turbo default for dictation), pastes via Accessibility (clipboard fallback). Second hotkey: Arabic speech → English text via new `/v1/audio/translations`. Uses the P3.8 saved vocabulary as the prompt; optional Clean up via local LM Studio. Host helper gets `dictate_start`/`dictate_stop`; This machine card gets a Dictation on/off. Mockups first (pill, menu, settings). Order unchanged: after P6. The OpenWhispr notes below are background only.
- **Text model for Clean up + translation (owner, 23 Oct; P3.8, reused by P8):** a selectable "Text model" with four sources: (1) **LM Studio** (OpenAI-compatible, auto-detect `localhost:1234` via host.docker.internal), (2) **Ollama** (OpenAI-compatible `:11434/v1`, auto-detect), (3) **Built-in**: the app downloads a small instruct model (e.g. Qwen ~3–8B, 4-bit) and runs it on the GPU worker — MLX (`mlx-lm`) in the native Mac worker env, CUDA in the laptop worker; never on CPU in Docker; lazy load + idle unload like Whisper; needs the owner's OK for the extra package in the worker env, (4) **Cloud**: the existing document providers (Claude/OpenAI/OpenCode/custom), opt-in, never in tests. Model list per source with search (reuse the provider model picker). Mockup first.
- **P8 keys (owner, 23 Oct):** Key 1 = dictation, language auto-detected (output = spoken language). Key 2 = translate, with a **target-language picker** (default English). English target: Whisper `translate` task (`/v1/audio/translations`), fast. Any other target (e.g. Arabic, French): Whisper transcribes (auto-detect), then the text is translated by the owner's **local LM Studio model** (OpenAI-compatible, free; a paid provider only if the owner picks one), keeping the saved vocabulary terms as-is. Same on Mac and Linux. Settings: target language, key 2 on/off.
- **P8 split (owner, 23 Oct):** this Linux/laptop session owns the **Linux/Wayland half** of P8 (`dictate/linux/dictate.sh`, `pw-record`, `wtype`, the password config file); **another agent/session owns the Mac half** (the Swift `Whisper Dictate` menu-bar app). Coordinate on the shared contract (`/v1/audio/transcriptions`, `/v1/audio/translations`, vocabulary prompt, optional clean-up) rather than editing each other's tree. `wtype` is already installed on this laptop — but KWin does not implement its protocol, so it is the clipboard path that types on KDE Wayland (see the status block at the top).
- **P8 Linux dictation (owner, 23 Oct; laptop session builds it):** the laptop runs **Wayland** (CachyOS). Script `dictate/linux/dictate.sh` bound to a KDE/GNOME custom shortcut: toggle (press = start, press again = stop; no hold-to-talk on Wayland), records with `pw-record`, POSTs to the laptop app `:8010/v1/audio/transcriptions` (or `/translations` with `--translate` on a second shortcut), uses the saved vocabulary as `prompt`, then **auto-types with `wtype`** (owner chose option A; ask before `sudo pacman -S wtype`), `wl-copy` as fallback, `notify-send` for Listening/Done. If the access password is set, send it from a 0600 config file. ~2–3 h. → **Built and shipped 24 Oct:** the script is now the headless fallback behind the GTK app (`whisper-dictate`), with one-click install from the app; see the status block at the top of this file. **Owner's later ask (24 Oct):** hold-to-talk plus an auto-stop — a KDE chord only reports the key *press*, so holding lives on an on-screen **mic bubble** and the chord stays a toggle; a take also ends after 2.5 s of silence once speech was heard. Built; the real KWin hold/release and the auto-stop on real speech are still unverified.
- **More plan additions (owner, 22 Oct, from OpenWhispr, github.com/OpenWhispr/openwhispr, MIT):** P8 = use OpenWhispr's Self-Hosted mode against `http://localhost:9000/v1` (it POSTs multipart to `{url}/audio/transcriptions`, no auth, reads `{text}`, sends `prompt` from its dictionary; plain http OK on localhost); verify WebM input, add `/v1/audio/translations` (Whisper translate task), a "Use with OpenWhispr" card + README. Own dictation app only as fallback (owner said "add them all"; option A assumed, confirm). P3.8 += search across transcripts (full-text + semantic), import from YouTube/audio URL (yt-dlp in Docker). P4 += voice fingerprints (sherpa-onnx speaker embeddings; renames persist). P5 += ICS calendar link first (no admin), then Google Calendar and Microsoft 365/Outlook calendars (OAuth in the app container, primary calendar only; auto-fill meeting title + attendees; no bot joins, capture locally) and Apple Calendar + call auto-detect prompt through the future native macOS helper; Integrations page laid out like OpenWhispr's (Meetings / Assistant / Developer groups, one card per integration).
- **P3.8 += Clean up transcript (owner yes, 22 Oct):** optional button or auto step; sends the transcript + saved vocabulary to the owner's local LM Studio model (OpenAI-compatible, no cost) or a chosen provider; fixes names, terms and punctuation only, never meaning; non-destructive (original kept, Original / Cleaned switch, like the filler filter). Paid providers only with explicit opt-in. Mockup first.

Read this first when continuing in a new session. Then read `design/whisper-ui/decisions.md`. Owner decisions there override everything, including the spec and mockups.

> **Access password (23 Oct, backend).** The app now has an optional password for everything it serves
> (UI, static files, `/docs`, `/api` including SSE, `/mcp`, `/v1`, `/openai/v1`): HTTP Basic with any
> username, and the same value works as `Authorization: Bearer` for OpenAI-compatible clients. It is
> Settings-managed (`access_password` / `access_password_clear` on `PUT /api/settings`, read-only
> `access_password_set`), stored as a PBKDF2 hash in `app.db`; `APP_PASSWORD` seeds it on first boot and
> `make reset-password` clears it. Loopback is exempt (container healthcheck, stdio MCP proxy) and
> `GET /v1/models` stays public. **The worker ports are NOT covered** (native `9001`, CUDA `9000`), and the
> traffic is plain HTTP — Basic is base64, not encryption — so treat it as LAN-only protection unless the
> app is behind HTTPS. Unset = the old open behaviour. See `docs/API-CONTRACT.md` → "Authentication".

> **Optional HTTPS (23 Oct, implemented, uncommitted at time of writing).** The microphone needs a secure
> context, so `http://<lan-ip>:8010` cannot record from a phone. Added: `scripts/tls.sh` (`make tls`) generates
> a self-signed certificate into `run/tls/` (git-ignored; openssl runs in `python:3.13-slim`, nothing on the
> host) with SANs for localhost/127.0.0.1/::1/host name/LAN IPs, 825 days, RSA 2048, `FORCE=1` regenerates and
> `TLS_HOSTS="…"` adds names; `deploy/nginx-tls.conf` + compose service `app-tls` (profile `tls`,
> `nginx:1.27-alpine`, `${APP_TLS_PORT:-8443}:443`) proxies to the one `app:9000` (SSE and uploads unbuffered,
> `X-Forwarded-*` set). `make up` is unchanged (HTTP on `APP_HOST_PORT`); `make up-tls` = `make up` + `make tls`.
> Verified: `docker compose --profile tls config`, cert SANs, `nginx -t`, and a live start/stop against the
> running app (`/v1/models` 200, `/` 200, `/api/events` SSE streaming, healthcheck healthy, plain HTTP
> untouched). Not verified: a real phone recording, and any device trust beyond accepting the warning once.
> Caveats: proxied requests reach the app from the proxy's address (password still required, lockout counter
> shared) and the app must keep ignoring `X-Forwarded-For` (never `--proxy-headers`/`FORWARDED_ALLOW_IPS=*`).

> **P8 Linux/Wayland half (24 Oct, built; since shipped — see the status block at the top).** `dictate/linux/dictate.sh` + `dictate.conf.example`
> + `README.md` + `test_dictate.sh`, parallel to the Mac Swift app (the other session's half). Toggle from a
> KDE/GNOME shortcut: press 1 records with `pw-record` (16 kHz mono s16 WAV, `$XDG_RUNTIME_DIR`), press 2
> SIGINTs it, POSTs `{APP_URL}/v1/audio/transcriptions` (`model` = `MODEL`, default `large-v3-turbo`,
> `response_format=json`, `language` only when not `auto`, `prompt` = the app's own `Names and terms: …`
> block from `GET /api/vocabulary`, budget applied, skipped on failure, `Authorization: Bearer $PASSWORD`),
> parses `text` with python3, types it with `wtype -` (`wl-copy` + toast as fallback) and deletes the take.
> `--translate` → `/v1/audio/translations`; `--cancel`; 300 s `MAX_SECONDS` watchdog; `mkdir` lock with stale
> takeover; stale state/pid discard (zombie-aware); config refused unless mode 0600; log at
> `~/.local/state/whisper-asr/dictate.log` (never the text or the password); a failed take is copied to
> `failed.wav`.
> **Verified:** `sh dictate/linux/test_dictate.sh` — 92 checks green then (101 now), no mic/app/Docker (fake
> `pw-record`/`wtype`/`wl-copy`/`curl`/`notify-send` on PATH; covers toggle, endpoint, fields, vocabulary
> on/off/failure, password header, stale state, cancel, lock, escalation, max duration, config perms, and
> that nothing is typed on 401/000/empty). The same suite is green under **real dash** (`python:3.13-slim`,
> Docker, `/bin/sh` → dash). One **live** end-to-end run against this laptop's app (`:8010`, CUDA worker,
> 5 s real recording converted to 16 kHz mono): HTTP 200, real transcript typed; the test job was deleted.
> On the real microphone: `pw-record --rate 16000 --channels 1 --format s16` produced a valid 1.41 s mono
> 16 kHz WAV, and as a **background child of a non-interactive shell** it exits ~100 ms after SIGINT with the
> header intact (1.47 s of a 1.5 s take), so a normal stop is immediate — the INT→TERM→KILL escalation
> (2 s + 0.5 s) is only a safety net.
> **Not verified:** the actual shortcut in KDE/GNOME (compositor → script → `wtype` into a focused window)
> and a spoken take through it end to end — that is the owner's test.
> **Gap, flagged not fixed (fixed 24 Oct — see below):** this app build has **no `/v1/audio/translations`** (POST
> returned a bare 405 — checked live), so the translate shortcut reports "no /v1/audio/translations yet" and types
> nothing; the dictation shortcut is unaffected. The Mac half needs the same endpoint. The script is the client
> contract as briefed; the endpoint is backend work (Whisper `translate` task) and belongs to whoever owns the P8
> backend/app row. Nothing in `app/` or `web/` was touched for this.
>
> **P8 translate endpoint (24 Oct, backend built; since shipped — see the status block at the top).** `POST /v1/audio/translations` and
> `/openai/v1/audio/translations` now exist: same multipart contract as transcriptions, Whisper's translate task
> (any language → English), `verbose_json` answers `task:"translate"`. `jobs.task` (`transcribe` |
> `translate`, additive column, defaults to transcribe so every old row/request is unchanged), `POST /api/jobs`
> accepts `task` (422 on anything else), retry and A/B compare carry it. The runner sends the task per chunk:
> native worker → `X-Options {"task": "translate"}` → `mlx_whisper.transcribe(task=…)` (a transcription's header
> and request are byte-identical to before); `openai_compatible` → `POST {url}/audio/translations` +
> `task=translate` (the CUDA worker already served that route and field). A translation job does **not** get the
> Arabic lead-in prompt (`prepare_prompt(task=…)`), which would otherwise push Whisper back into writing Arabic;
> the vocabulary block is still sent when the job carries one. Tests: `app/tests/test_translations.py` (18).
> Still open: the Linux script's `--translate` path has not been re-run against this build (the script reported
> the gap cleanly, so re-run `dictate.sh --translate` with a real Arabic take); `dictate/linux/README.md` ("waits
> on the app") and `dictate.sh`'s 405 branch/message are now stale copy — that half is the other session's
> uncommitted work, so it was left untouched; the Mac Swift half now has the endpoint it needs; no target other
> than English (other targets = transcribe + the S5 text model).

> **Second codebase, one goal (2026-10-22):** read `docs/CONSOLIDATION.md` before P7 or any worker work.
> The homelab CUDA worker is **built, healthy and measured** on the Linux laptop, and its source is now
> **inside this repo** at `worker/cuda/` (server, Dockerfile, compose, and the dashboard it actually
> serves at `/`). Its design record is at `design/dashboard/`. The worker dashboard is built, not a
> mockup: KPI tiles, speed chart, job log, upload and mic capture, with history in `data/jobs.jsonl`.
> **Files are landed and verified; what remains is code plus owner decisions.** The earlier claim that
> "what is still open is not code" is wrong: `start_gpu` is a stub, `make init` silently fails on
> Linux, port 9000 collides and the base image is not reproducible. Read the audit below, not the
> summary in CONSOLIDATION §6 alone.

## P7 merge audit (2026-10-22, architect; read before starting P7)

**Verified, not assumed:** run on the laptop itself, against both working trees. Nothing was built,
started or restarted. Source of the detail: this section + `CONSOLIDATION.md` (now corrected inline).

### Verdict
- **The file merge is done and clean.** `worker/cuda/server.py`, `transcribe.py`, `Dockerfile.api`,
  `docker-compose.yaml` and `static/` (except `index.html`) are **byte-identical (sha256)** to
  `homelab/docker/whisper-asr-api`'s **working tree**, not just its last commit. `README.md`,
  `static/index.html`, `design/dashboard/spec.md`, the four mockups and four capture scripts differ
  **only** by host/IP sanitisation. Sanitisation grep (`10\.244|gpu-laptop`) is clean repo-wide.
- **The merge does not by itself deliver P7.** P7 (checklist #77) means *the app runs on the RTX 4070
  laptop*. That has never been attempted. What blocks it:
  1. `worker/cuda/Dockerfile.api:5` is `FROM whisper-asr:cuda`, and **nothing in either repo builds
     that tag** — it exists only as a local image on the laptop. After `docker system prune -a`, the
     only working STT path cannot be rebuilt.
  2. That Docker has **no buildx plugin** (`/usr/lib/docker/cli-plugins/` holds only
     `docker-compose`), and `app/Dockerfile:1,12` needs the BuildKit frontend + `--mount=type=cache`.
     Compose may not build the app at all.
  3. **Port 9000 collision** (`docker-compose.yml:39,49` vs `worker/cuda/docker-compose.yaml:13`).
  4. **`make init` fails silently on GNU sed** (`Makefile:19,22`): observed `.env` with
     `WORKER_TOKEN=` **empty** and `TZ=UTC` on an `Asia/Dubai` host, while the recipe printed
     "generated WORKER_TOKEN" and exited 0.
  5. **`start_gpu` is a stub** (`worker/host-helper.sh:193,233`, "not built yet (P7)") although the
     API contract, the helper allowlist and `web/src/components/ThisMachine.tsx:368-407` are built.
  6. **The vendored compose cannot run where it sits**: fixed `container_name: whisper-asr-api`,
     missing `./models`/`./data` (so 1.6 GB re-download as root), no `.dockerignore`.
- **CONSOLIDATION §7.2 ("confirm `docker compose up --build` from `worker/cuda/`") is not safely
  executable today** — it would collide with the live container and take Hermes STT down. Build only.

### Cache and origin facts (correct earlier framing)
- **Not one 3.1 GB cache but two 1.6 GB copies in one dir:** `models--mobiuslabsgmbh--faster-whisper-
  large-v3-turbo/` (1.62 GB, used by `server.py` via `download_root`) + `hub/` (1.62 GB, from
  `HF_HOME`). Both root-owned. Moving = 1.6 GB; ~1.6 GB reclaimable.
- **`homelab` has never committed the dashboard:** its last committed `server.py` is 217 lines with no
  `/api/jobs`; the `+425/−33` and all 16 `static/` files are uncommitted/untracked. Every byte is in
  this repo at `7b07c30`, so nothing is lost — the risk is **reverse drift** (a `git checkout -- .`
  or re-clone reverts the origin; a later agent re-copies the old, unsanitised version back in).

### Task list (ordered; nothing started)
**Code (this repo).** C1 portable `sed` + fail loudly (`Makefile:19,22`). C2 ignores: root
`.gitignore` `models/`, new `worker/cuda/.gitignore` + `.dockerignore`, root `.dockerignore`
`worker/cuda/models`. C3 `APP_HOST_PORT` (default 9000) in `docker-compose.yml:39,49` + `Makefile:7`.
C4 Linux branch in `worker/setup.sh up` (app-only, no Mac prompt, `write_status app-only`; Linux
wording in `check_python`/`steps`). C5 parameterise `worker/cuda/docker-compose.yaml`
(`MODELS_DIR`, `DATA_DIR`, `WORKER_PORT`, `JOBS_MAX`, no fixed container name). C6 real `start_gpu`
in `worker/host-helper.sh`. C7 `worker/cuda/Dockerfile.base` pinned by digest. C8 drop the cache
mount **or** install `docker-buildx` (an ARG gate is impossible). C9 hide the MLX Models card on
Linux (`web/src/components/Models.tsx`). C10 tests: Linux `up` case in `worker/test_setup.py`, flip
`start_gpu` in `worker/test_host_helper.sh:115-118`, `make init` under GNU sed, Linux `start_gpu` in
`app/tests/test_host.py:208`.

**Docs.** D1 ARCHITECTURE §13 (done in this pass: vendored, cache, health fields, change 11). D2
`design/dashboard/{README,spec,decisions}.md` (done in this pass). D3 `worker/cuda/README.md` origin
path (done). D4 CONSOLIDATION corrections (done in this pass). D5 full README pass + checklist after
the merge lands.

**`homelab` (owner).** H1 commit **or** tag-and-remove `docker/whisper-asr-api` so it cannot be
edited or reverted silently. H2 leave a pointer compose + `infra-roles.yaml:36` + README row. H3 move
the 1.6 GB cache, delete `hub/`, point `MODELS_DIR`/`DATA_DIR` at it. H4 repoint Hermes only if the
worker port changes.

### Decisions still needed (owner)
1. Repo shape — **keep `worker/cuda/` here; homelab keeps a pointer** (recommended; already true).
2. Ports — **app `8010` via `APP_HOST_PORT`, worker stays `9000`** (recommended). Wrong choice either
   fails to bind, or sends Hermes to the app (≈25 % slower, writes into the app's store).
   **2b.** BuildKit — verify one build; then either drop the cache mount or install `docker-buildx`
   (host change).
3. UI — **(b) two surfaces by role, link them; defer (a)**. (a) needs an app-side proxy (no CORS
   anywhere) and a rule for the two job stores.
4. Hermes STT — **keep pointing at the worker directly** (relay costs ~25 %).
5. Laptop runtime — **app-only on top of the existing worker; `start_gpu` manages that container**.
6. D4 leftovers — **theme = match the React console; exposure = LAN only, no Caddy** (worker
   `/api/jobs` returns transcripts; unauthenticated unless `WORKER_TOKEN` is set — #50 S0 then requires
   `X-Worker-Token` on every API route).
7. Model cache — **move into `worker/cuda/models/`, delete `hub/`**; no symlink back to homelab.
8. Base image — **add `worker/cuda/Dockerfile.base`**.

### Traps
Two job stores with no bridge; two `/v1` surfaces; no CORS on either side; `${HOME}/Documents` is
bind-mounted read-only into the app (`docker-compose.yml:20-24`) and on this laptop contains **both**
repos plus `.env`; `server.py` mounts `/static` at import (crashes without it); root `.dockerignore`
doesn't exclude the cache; fresh `./data` looks like lost history (use `DATA_DIR` at the existing
dir); `.private/PUBLISH.md` does not exist on this machine, so **do not publish from here**; the repo
is 3 commits ahead of `origin/main` and never push it directly.

### Sequencing (owner says yes per stage)
**S0** docs + ignores + C1 (safe, no runtime change). **S1** self-contained build: C7 + C5 + build
only. **S2** Linux app run isolated: C3 + C4 + C9 + C10 (owner: 2, 2b). **S3** maintenance window:
H3 cache move + C6 `start_gpu` (owner: 5, 7). **S4** homelab decommission + publish from the Mac
(owner: 1, 3, 4, 6).

## P7 built (23 Oct): dual-model CUDA, VRAM, platform-aware console

Shipped and verified on the laptop, uncommitted until this stage's commit:
- **Worker** (`worker/cuda/`): per-request `model` (Turbo/Large-v3), one resident model at a time (`WHISPER_MAX_LOADED=1`, evict before load), idle unload (5 min), `POST /download|/download/cancel|/config`, `404 model_not_installed`, `507 vram_insufficient`, `/health` + `/api/system` list both models with `present/loaded`, `loaded_models`, `download`. New modules are bind-mounted read-only so the tree and the running worker cannot drift.
- **App**: jobs send the right worker model id (`worker_id_for`), **Live follows `live_model` (default Turbo) and the per-session choice like the Mac**, finals use Large-v3, capability detection requires the CUDA marker (`models_root`/`max_loaded`), downloads proxied to the worker, `/health` carries `mem_kind`, `gpu_name`, `loaded_model`, real VRAM, and the builtin native worker is disabled on Linux (including when `host.json` arrives late).
- **Setup**: the CUDA worker is built and started from this repo (`gpu-start` builds the base + API images on first use), auto-registered as `GPU worker (this machine)` and made default. App on `0.0.0.0:8010`; `worker/cuda/models` is the only cache.
- **Console**: platform-aware copy and pills, VRAM KPI/System row, loaded-model pill (shows `large-v3` while the configured model stays Turbo), 177 web tests. **Design 31a–31d approved and built:** System → Models lists both models on Linux with download/progress/cancel and Final/Live radios; the recorder's Live model is selectable with measured delays; the per-job Model select shows on Linux; a missing-model banner offers the download. Live model parity: switchable, default Turbo, with the one-model reload cost.

Verified: backend **346 passed / 1 skipped / 2 known-unrelated failures** (`test_filters_call`, `test_mcp`); worker **27** tests; web **162**. Live: a Large-v3 final job → 11 segments, `loaded_models: ['large-v3']`, GPU **3939 MiB**, pill `large-v3`; Turbo job earlier. Owner decisions in force: max one model, idle unload on, Large-v3 default final, LAN exposed.

Still open: your own test on real recordings. Hardware QA was dropped: the VRAM limit was LM Studio holding 5.4 GB, and with it unloaded the 4070 has the full 8 GB. The worker's management routes remain on the LAN without auth (accepted for now; the app password does not cover them).

**Model-switch health fix (23 Oct):** during a Turbo ↔ Large-v3 switch the worker blocked its event loop for ~2–3 s (`CACHE.acquire` + inference inside `async def`), so `/health` timed out and the console briefly said "no worker" while VRAM was already in use. The blocking half now runs in a thread (`asyncio.to_thread`); `/health` and `/api/system` answer in 1–47 ms during a load/inference (verified live), and `/health` stays lock-free. Worker tests: 29.

**Optional access password (23 Oct):** Settings → **Access** sets or removes an HTTP Basic password. Unset = open on the LAN, as before. Set = the UI, `/api/*`, SSE, `/mcp`, `/v1` and `/openai/v1` require it; `GET/HEAD /v1/models` and loopback (container healthcheck, stdio MCP) are exempt. The password also works as `Authorization: Bearer` for OpenAI clients. Stored as PBKDF2-SHA256, never returned; per-IP lockout (10 failures / 5 min → 429). `APP_PASSWORD` is a first-boot seed; `make reset-password` recovers a forgotten one. HTTP MCP clients need `--header "Authorization: Bearer <password>"`. Verified live: LAN 401 → Basic/Bearer 200 → clear → open again. The worker ports (9000/9001) are **not** covered.

**Compare models** works on the CUDA worker: a variant run for Large-v3 completed against the Turbo original (10.3 s vs 1.2 s on the 20 s clip), so the page compares two real models again (it silently compared Turbo with Turbo before the S1 wiring).

**P7 closed (owner, 23 Oct):** the old homelab Whisper container is removed; the laptop app provisions the CUDA worker from `worker/cuda/` ("Set up this machine as a GPU worker" → host helper `start_gpu` → `setup.sh gpu-start`). Small follow-ups (not started): (1) when the GPU worker is ready + default, replace the "Set up…" button with Restart/Stop like the Mac card; (2) when `APP_BIND` is not loopback, replace "The app stays on localhost…" with a LAN warning that suggests an access password.
**P7 accepted (owner, 23 Oct):** the owner tested the laptop app, ran a transcript comparison and kept the transcript they wanted. P7 is done; the next phase in the owner's order is **P3.8** (vocabulary, quiet speech, search, link import, Clean up transcript), which starts with design mockups.

**Worker setup verified by the owner (23 Oct):** on the laptop they stopped the worker with `docker compose down`, then pressed **Set up this machine as a GPU worker** in the app — it brought the container back and the app re-registered it. The Mac's **Set up this Mac** path was also tested and works. This is the full "no terminal, no homelab" loop.

**System page tabs (#32, approved and built 23 Oct):** four tabs — **This machine · Workers & models · Documents · Storage & access** — with count chips, `#/system?tab=…` deep links (legacy `?providers` → Documents, remembered last tab, full keyboard/ARIA). "Download … first" and Compare links open the Workers & models tab. Cards only moved; the recording bar now offsets the sticky tab strip so it can't cover it.

**P8 Linux half built (24 Oct):** `dictate/linux/dictate.sh` (toggle, `pw-record`, POST to `/v1/audio/transcriptions` or `--translate`, vocabulary prompt, `wtype`/`wl-copy`, `notify-send`, 0600 config, 92 tests then, 101 now) — live take typed; `/v1/audio/translations` added and verified (Arabic audio → English, `task: translate`). The **Linux mini app** that followed is now built (`dictate/linux/whisper-dictate`, GTK3: mic bubble + pill, tray, settings, single instance) together with the **one-click install card** (System → This machine, host helper + `worker/dictate-install.sh`, system packages first) and the **translate target** (English via Whisper, 26 other languages via `/v1/text/translate`), plus **clear all history** and hold-to-talk/auto-stop — see the status block at the top. The owner still owes the real KDE shortcut and microphone test, and the hold/release on the real KWin session. `wl-copy` is missing on this laptop (`wtype` and `notify-send` are present). Mac half is the other agent's.

**P3.8 complete (24 Oct):** S1 vocabulary, S2 quiet speech, S3 word search, S4 link import, S5 clean up + text model, S6 line editing/learning, S7 meaning search — all built, reviewed and committed. See the stage lines below.

**S7 semantic search built (24 Oct):** opt-in `Search by meaning` (off by default), local index on the Search page (build/stop/delete/rebuild, progress), baked multilingual MiniLM model (~240 MB, image +380 MB), CPU in the app container, hybrid results with word/meaning badges only when mixed. Live: index 20 recordings/37 chunks; “hiring new people” → 2 meaning hits in 7 ms. **Model note:** fastembed 0.9.0 does not ship multilingual-e5-small, so the baked model is `paraphrase-multilingual-MiniLM-L12-v2` (384 dims); swap via `ALLOWED_MODELS` if e5-large is wanted.

**P3.8 started (owner, 23 Oct):** plan in `docs/plans/P38-PLAN.md` — 7 stages (S1 vocabulary, S2 quiet boost, S3 word search, S4 link import, S5 clean-up + text model, S6 line editing/learning, S7 semantic search), each with a mockup (changes 33–41). Owner decisions: D1 = built-in text model **Mac only**; semantic search later/off; cloud opt-in; URL import on by default; vocabulary not injected on `/v1`; line editing in scope; quiet boost auto; clean-up manual; exports follow Original/Cleaned; new System **Wording** tab. First mockup (33: Wording tab + Vocabulary) is being produced.

**S3 word search backend built (23 Oct):** standalone FTS5 `segments_fts` over every stored segment (kept and filtered), `POST /api/search` (flat hits grouped by recording, best 3 snippets by bm25, recordings newest first, language/since/include-filtered filters, cursor, `job_id` + `per_recording` for "Show N more"), `GET /api/search/status`, `POST /api/search/reindex`, re-index hooks at job completion / refilter / A/B variant use / delete + retention, non-blocking boot backfill. Arabic diacritics are stripped before indexing (unicode61 splits on combining marks); letters are not folded. Search page + `?t=` jump (change 35) are frontend work; contract in `docs/API-CONTRACT.md`. Backend 469 passed, 1 skipped, 1 known environmental failure.

**S2 quiet speech built (23 Oct):** per-lane measurement on the decoded PCM, one uniform gain when speech is quiet and SNR ≥ 12 dB (max 18 dB, clipping guard), auto/off/always, Live gain locked after 5 s, `jobs.quiet` recorded, Settings row + job chip + recorder hint + Live chip. Live check: a −24 dB copy of the clip was refused as `noisy` (SNR 8 dB) with the correct record; the boost path is covered by synthetic tests. Backend 450 passed / 1 known; web 263.

**S1 vocabulary core built (23 Oct):** fifth **Wording** tab with the Vocabulary card (add/filter/toggle/soft-delete+undo, import/export, prompt budget), backend table + `/api/vocabulary`, prompt injection for finals and Live (terms-only 550-char budget, the owner's prompt is never truncated), `/v1` and `/openai/v1` excluded. Verified live: add → soft delete → restore → permanent delete; backend 414 passed / 1 known environmental failure; web 240 tests. Learning from edits is S6.

## What this is
A local transcription console and API. The owner's LM Studio MLX model `~/.lmstudio/models/mlx-community/whisper-large-v3-turbo`
runs on the Mac GPU. A web UI, a REST API, OpenAI/Groq-compatible `/v1` + `/openai/v1`, an MCP server (HTTP + stdio), audio retention, and document
generation (Requirements/Meeting notes + English translation) via Claude/OpenAI/OpenCode Zen/OpenCode Go/custom providers, or
via MCP clients (Claude Desktop) on their own subscription.

## Hard rules from the owner
- **Host stays clean.** Everything builds, runs, develops and tests in Docker. The only native piece is the MLX worker, run with the existing
  `~/whisper-env` (Python 3.13, mlx 0.32.4, mlx-whisper 0.4.3). Never brew/pip/npm-install on the host. Reusing the Playwright at
  `~/Documents/cloud-lens/node_modules/playwright` is OK.
- **Design first** (global CLAUDE.md, the `design-review` skill): mockup → CURRENT vs NEW side by side at the owner's viewport (2560×1440, phone 390×844),
  rendered 2× (HD) → one change per message → yes/no → record in `decisions.md` → build. Open review images with `open` so the owner sees them.
- **QA before asking the owner to test.** Use the real recordings in `~/Downloads` (`recording.m4a` 14:21, `recording-2.m4a` 26:15).
  The skill's baseline transcripts are `~/Downloads/recording_transcript.txt` and `recording-2_transcript.txt`.
- **Paid LLM calls** only after the owner approves. **Never use the owner's provider keys in tests** (OpenCode Go key ••••J1WZ): no Generate, Test or `/models` call with the key. Use fake providers or mocks.
- **Localhost only.** Never delete or modify the owner's files without asking.
- **Clear test data from the live app** after every QA or verification run: jobs, workers, providers, prompt versions, settings, containers and temp files. Prove it with a before/after diff. Never touch the owner's own jobs.

## Run
`make up` (builds the app image incl. the web UI, starts container `whisper-asr-app-1` on 127.0.0.1:9000, and starts the native worker on 127.0.0.1:9001,
pid `run/worker.pid`, log `run/worker.log`) · `make down` · `make restart` · `make status` · `make logs` · `make test` (pytest in Docker) · `make dev`.
Web tests and build: `docker run --rm -v $PWD/web:/web -w /web node:22-slim npm test` (or `npm run build`).
Live UI preview with sample data: container `whisper-ui-preview` → http://127.0.0.1:5174 (`VITE_MOCK=1`).

## Key files
- **Design and architecture:**
  - `docs/ARCHITECTURE.md`: architecture; §13 is phase 2.
  - `docs/API-CONTRACT.md`: the API both sides implement.
  - `docs/DOCUMENT-PROMPTS.md`: the approved default prompts.
- **Design review:** `design/whisper-ui/`
  - `decisions.md`, `spec.md`
  - `mockups/console.html`: the mockup, with `?c=1,…&theme=&state=&page=`
  - `review-out/`: review images
  - `tools/compare.cjs`, `live.cjs`, `single.cjs`: capture tools. Set `PLAYWRIGHT=~/Documents/cloud-lens/node_modules/playwright`.
  - `changes/`: approved CSS snippets.
- **Worker:** `worker/worker.py`. The reference is `worker/transcribe_reference.py`, from the record-transcripting skill.
- **Backend:** `app/src/whisper_app/` (FastAPI)
  - `docs_gen/`: prompts, render, providers
  - `mcp_tools.py`, `mcp_stdio.py`
  - `chunking.py`: ~15-min chunks cut at silence
- **Frontend:** `web/src/` (React 19 + Vite + TS, plain CSS tokens in `styles.css`, hash routes).

## Status
- **Change 27a/27b backend built (2026-10-22, committed locally, not deployed, not pushed):** host helper + This machine API (decision 29) and no speech on mic (decision 30). The frontend is built in parallel by another agent against `docs/API-CONTRACT.md` "This machine: host helper + no speech on mic".
  - **Helper:** `worker/host-helper.sh` (POSIX sh; `make up` / `make dev` start it, `make down` stops it; pidfile `run/helper.pid`). It polls `run/helper/requests/`, runs only the allowlist, and does the work through `worker/setup.sh` (new subcommands `check-python`, `create-env`, `install`, `use-existing`, `mode-set`, `info`, `worker-start`, `worker-stop`; the Makefile's `worker-start` / `worker-stop` now call them). The app env is `.worker-env/` (was `run/worker-env`; git-ignored). compose mounts `./run/helper/requests` rw at `/host-helper/requests`; `./run` stays ro.
  - **API:** `GET /api/host`, `POST /api/host/actions`, `GET /api/host/actions/{id}`, `POST …/cancel` (`app/src/whisper_app/host.py`, `host_api.py`), SSE `host`. A done setup enables This Mac (default if the default isn't ready); a done uninstall disables it (default moves first) and sets `SETUP_MODE=app-only`.
  - **Mic note:** `Job.mic_note` / `Job.hidden_count` (columns `mic_note`, `hidden_you`, `hidden_others`, computed in `db.JOB_COUNTS_SQL` with every chunk, refilter and variant swap; the migration backfills 2-channel jobs once). MCP `get_transcript` text/timestamps/vtt get the note line. Thresholds in `db.py`.
  - **Rules:** no kept You segments; or < 2 s kept with some hidden; or ≥ 80% of You segments hidden and ≤ 12 kept You words (`MIC_HIDDEN_SHARE_PCT`, `MIC_MAX_KEPT_WORDS`, coordinator 22 Oct).
  - **Owner's 2-channel jobs (read-only, on a DB copy, deleted):** <job-id> (24 of 27 You hidden) → `no_speech`; 01M5H884 (12 of 22), 01M5FCG5 (0 of 135), 01M5F964 (0 of 8) → none.
  - **Suites:** backend 305 passed / 1 skipped (`make test`); helper sh tests 44 (`sh worker/test_host_helper.sh`, on macOS sh and in the app image); worker 27 (`~/whisper-env/bin/python -I -B -m unittest discover -s worker`, scratch HOME/run/.env, nothing installed).
  - **Deploy:** `make up` (rebuilds the app with the new mounts and starts the helper; the running worker keeps its pids since `make up` doesn't restart it). The first boot adds the 3 job columns and backfills 2-channel jobs. `make down` from now on also stops the helper. Linux (P7): the requests dir must be writable by container uid 1000.
- **P3.7 backend built (2026-10-22, uncommitted, not deployed):** model choice (`final_model`, `live_model`, per job, live, `/v1`, MCP), variants (A/B compare, use, delete), worker LRU of 2 models with idle unload per model, download allowlist with both repos, and `make setup-worker` / `uninstall-worker` / setup-missing status. Contract: `docs/API-CONTRACT.md` "Local model choice…" (includes the differences from the frontend shapes and the measured numbers).
  - **Suites:** backend 268 passed / 1 skipped; worker 22 (native, `~/whisper-env`, nothing installed; setup and `make up` tests use a scratch HOME/.env and a repo copy).
  - **Decision 27 (setup mode):** `make up` asks [1] App + local GPU worker / [2] App only when no env is found, and remembers `SETUP_MODE` in `.env` (`make up MODE=app-only`; `make setup-worker` sets full). App-only starts no supervisor. This Mac shows `not_set_up` + `status_note: "app-only mode"` with no error, and health is healthy when another worker is ready. The logic is in `worker/setup.sh up`. The web UI doesn't read `status_note` or `setup: "app-only"` yet. On the first deploy, `make up` writes `SETUP_MODE=full` into the owner's `.env` (the env is usable).
  - **Large-v3** (`~/.lmstudio/models/mlx-community/whisper-large-v3-mlx`, `weights.npz`) loads on a test worker (:9012) in 1.4 s; `mlx_whisper.load_models` reads safetensors, else npz. The download endpoint answers `done` without re-downloading.
  - **A/B** on QA copies (isolated app :9002, deleted afterwards): Large-v3 runs at about half Turbo's speed (12–24× vs 20–49×). Words differ by 56% on NR1/NR2 (mostly Arabic vs Latin spelling of terms) and 14% on the call. The live round trip is 0.2 s with Turbo and 0.5–0.6 s with Large-v3.
  - **Deploy:** after `make up`, also restart the worker (`make restart`). Done 22 Oct 14:02Z: the owner's worker now runs as supervisor pid 66619 / worker pid 66626 (replaces 71963/71970; never signal them). Large-v3 is the default `final_model`.
  - **Open:** on NR2 (Auto, no prompt), Turbo's first ~30 s came out as English even though `ar` was detected; Large-v3 stayed Arabic. Also, the Compare page's "Keep A" gives 409 when B is the original transcript (by design: the original is never deleted).
- **QA round 6 (2026-10-22): P3.5 live transcription + marks + change 25: PASSED with 3 fixes (uncommitted, for review).**
  - **Suites:** backend 248 passed / 1 skipped and web 104 + tsc 0. These ran on a clean `git archive HEAD` copy plus the QA fixes only, because the shared working tree has WIP (`web/src/App.tsx` imports a missing `./pages/Compare`). All live, recording and prompt tests ran on an isolated app (:9002) and test worker (:9012). All browser work ran in `whisper-asr-tools`.
  - **Latency** (NR1 150 s; median / p90 / max speech-to-line):
    - Faster: 0.27 / 1.12 / 1.91 s
    - Balanced: 2.17 / 4.23 / 5.73 s
    - Accurate: 1.57 / 4.67 / 6.21 s
    - Steps are 2.5 / 4 / 6 s. Switching mid-recording works, all windows returned 200, and there is ≤ 1 partial line.
  - **Quality:** live text vs the final pass has 0.55 similarity (batch vs final is 0.72). Lines stay in time order with no overlaps and no repeats at the boundaries. The final pass replaces the live lines.
  - **Calls:** Others 13 lines, You 0, no "Thank you."; Re-share works with Live on.
  - **Pages, busy and offline:** streaming continues across pages, and the bar shows the latest line, ⏱ and Mark. A batch job gives 409 and Live pauses with its reason, then resumes. Offline gives 503 and a pause, then auto-resumes. Recording was never affected.
  - **Marks:** the button, M key, note, counter, final/partial/recovered upload, PATCH (bad input gives 422), txt-ts/srt/vtt/json ⚑, MCP, the Marks (n) jump list and "show only" all work. The documents user message gets `[MARK MM:SS]` lines in time order (fake LLM), the HTML/PDF show ⚑ lines, and `get_document_instructions` has the 23b wording.
  - **New default notice:** "A new default is available", View differences and Use new default work. The edit stays in Versions.
  - **Fixed 1 (`app/src/whisper_app/live.py` `DETECT_*` ~l.56-58, `_note_audio`/detect ~l.399-430):** NR2 with an English names prompt fixed `en` at p=0.68 on 10 s of speech, so live lines came out as English translations. Live now fixes the language at 10 s only if p ≥ 0.8; otherwise it keeps collecting up to 30 s of speech. Test: `test_unsure_early_detection_is_not_fixed_or_forced`.
  - **Fixed 2:** the boundary repeat ("مبارك ماشي" twice) is fixed by `BOUNDARY_TRIM_SEC`, which is now in HEAD.
  - **Fixed 3 (`web/src/components/Live.tsx` `LiveSpeedLabelled`, `web/src/styles.css` `.lspeed`/`.ctl2` ~l.1030-1035, 1090):** at 1440/1280, "Live speed" was split from its control, the language switch wrapped inside itself, and the card title wrapped. Checked in 10 viewport/theme combinations with no horizontal scroll.
  - **Open:**
    - In the first ~30 s of mixed Arabic/English speech, some live windows can be English (Whisper auto-detects per window).
    - On Accurate, the last ~5 s before Stop are not shown live (the final pass covers them).
    - Rare reworded duplicates across window overlaps (call, ~0:46/0:48).
  - **Regression on :9000** (QA-named 150 s clips, deleted by id): /api/jobs ×2, /v1 text, /openai/v1 verbose_json, MCP HTTP, MCP stdio and UI upload are all done. Same-file paths are identical (similarity 1.0). Every page passes at 2560/390 in light and dark. Screenshots: `review-out/qa/r6-*`.
  - **Owner data and safety:**
    - The 6 baseline jobs, provider, workers, settings and prompts hash-match the baseline.
    - The only additions are the owner's own new job `<job-id>`.
    - Owner pids 71963/71970 were never signalled. QA made 0 OpenCode calls; the 2 calls in the log are the owner's own Generate at 13:20Z.
    - `~/Downloads/recording*_transcript.txt` were already missing at the start of the round (not removed by QA).
- **QA round 5 (2026-10-22): P3.4 safe recording + decisions 21/22/22a: PASSED with 1 fix.**
  - **Suites:** backend 212, worker 6, web 88 (`node:22.23.4-slim`). All browser work ran in `whisper-asr-tools`. Recording tests ran on an isolated app (:9002) and test worker (:9012).
  - **Page switches:**
    - Mic, 63 s over 15 page switches: the global bar shows time, meters and Stop on every page; Stop from the bar gave 1 job of 63.18 s (63.3 s wall) with no silent second.
    - Call, 54 s: "Call audio stopped · Re-share" showed in the recorder and in the bar. Re-share from the bar reconnected R. The result is one 2-channel job, 53.94 s: L continuous, R silent only during the gap (19–30 s).
  - **Unexpected ends:** a mic track end and a recorder error each uploaded the partial audio as one `-ended-early` job (8 s).
  - **Crash safety:**
    - beforeunload fires on reload and on close.
    - After a forced reload, "Recover unsaved recording (00:10)" shows on all 4 pages. Upload made one `-recovered` job and cleared the backup. Discard asks first and clears it.
    - Without IndexedDB, recording still works.
    - **Open:** the backup is written every 5 s, so up to about 5 s can be lost, and sessions under 5 s aren't recoverable.
  - **Filters:**
    - Mic gate: 1 island (5 of 140 s); no "Thank you." on the quiet mic.
    - Call rule: 4 long spans (≥ 20 s, ≤ 6 words) removed. Refilter restores them when the rule is off and removes them again when it's on.
    - English "Thank you." at a chunk end is removed; real "Thanks everyone…" is kept.
    - `include_filtered`: 473 vs 466 by default; exports use kept segments only.
    - The owner's job 01M5H884 reads correctly: 207 rows (You 10, Others 197).
  - **Recording bar:** meters 8 px, no header overlap, sticky, both themes and both viewports.
  - **Fixed:** mic-island segments are now clamped to the island (`app/src/whisper_app/runner.py`). Whisper pads short islands to 30 s, so a short real phrase could look ≥ 20 s and be dropped by the call rule. Test: `test_mic_island_segments_are_clamped_to_the_island`.
  - **Open:** the UI has no way to show filtered segments or `filtered_count` (decision 21 says "can be shown").
  - **Owner data and safety:** hash-verified untouched; owner pids 71963/71970 never signalled; 0 OpenCode calls. Screenshots: `review-out/qa/r5-*`.
- **QA round 4 (2026-10-22): changes 19/19a/19b/19c, watchdog, filler filter (+ rule 20), Node 22.23.4 pin: PASSED with 1 fix.**
  - **Suites:** backend 189, worker OK, web 81 (on `node:22.23.4-slim`).
  - **Watchdog:** tested on an isolated worker (:9012) and an isolated app (:9002).
    - A forced stall timed out at 130 s, then `/shutdown`, supervisor restart, requeue, done.
    - SIGSTOP during chunk 2: `/health` failed 3×, the job was requeued with chunk 1 kept, the supervisor killed and restarted the worker, and only chunk 2 re-ran.
    - A kill -9 was restarted by the supervisor in about 8 s. The UI shows "worker restarted 10:18".
  - **Filler filter:**
    - With the filter on, NR2 drops the end credits; with rule 20 also the 1338.7 s credit (`filtered_count` 3). Only credit lines were removed.
    - With the filter off, nothing is removed. The Settings toggle works ("✓ Saved" ↔ "Save").
    - **Open:** `filtered_count` isn't shown anywhere in the UI.
  - **19:** borders measured on the live pages:
    - light: 3.42 on surface / 3.08 on inset
    - dark: 3.50 / 3.29
    - **Fixed:** the soft "Generate · provider" split was 1.40/1.56:1. It now uses `--soft-btn-border` (`web/src/styles.css:11,34,963`), at 3.51 / 3.16 light and 3.67 / 3.45 dark.
  - **19a:** downloads are named `…_transcript.txt` and `…_transcript_timestamps.txt`.
  - **19b:** a muted meter is flat and grey, labelled "Muted".
  - **19c:** no `/models` request on System load or reload; one request when a picker opens or a key changes (tested with a fake provider).
  - **No OpenCode usage:** no requests mention the owner's provider id; the browser guard recorded 0 attempts.
  - **Incident:** a QA script briefly SIGSTOPped the owner's worker *supervisor* (pid 71963) for about 45 s (10:15:05–10:15:49) because of a pid-selection bug. It was resumed; the owner's worker (71970) was never stopped and didn't restart.
  - Owner data is hash-verified untouched. Screenshots: `review-out/qa/r4-*`.
- **Phase 1 (Mac) is built.** Backend: 100 tests passing; speed ~35× realtime on the M5 Max; the model unloads after 5 idle minutes (GPU memory 1.5 GB → 0).
  Frontend: every page is built; 35 web tests passing. It was smoke-tested against the real backend.
- **Approved design changes:** 0–10, 1a, 9b, 10a–10e, 12 (see decisions.md). Default language is now **Auto**.
- **Phase 1 QA: PASSED** (see "QA result" below). **Change 11 + decision 2a: built and QA'd (2026-10-21, second QA pass): PASSED with 2 fixes.**
  - **Suites:** backend 161, worker 6, web 54.
  - **Workers:**
    - CRUD, masking and builtin rules pass.
    - An OpenAI-compatible worker pointing at the app's own `/v1` ran NR1 at 31× and NR2 at 29.5× (2 chunks, exact chunk timestamps); the relay costs about 25% vs native 39–42×.
    - `worker_id` works from the UI, `/api/jobs` and MCP (HTTP and stdio).
    - Fallback works: `next_ready` and `wait`, dead port, `auth_failed` and native-down cases, with `worker_label` recorded.
  - **Decision 2a:** Auto + English names prompt now gives Arabic from 0:00 (detected `ar`, p=0.90); NR2 now opens in Arabic too. The low-confidence fallback (p<0.5) works.
  - **Model missing/download:** tested on a second native worker with a temp `MODELS_ROOT` and the 74 MB `mlx-community/whisper-tiny-mlx`. Progress, cancel (partial files removed) and download again all work. The allowlist answers 403 to other repos, and the real model is untouched.
  - **Providers without keys:** every row is a picker. Claude shows the builtin 8; OpenAI is disabled. Key-specific lists auto-refresh when the key changes, "not available to this key" is flagged, and a bad key shows "key rejected".
  - **Fixed in this pass:**
    - (a) The model-missing banner and Download targeted the builtin "This Mac" instead of the default worker (`web/src/components/Workers.tsx`).
    - (b) Record → Stop & transcribe hung with no upload when the mic track had ended; this is the "flaky Record upload" (`web/src/lib/useRecorder.ts`).
  - **Incident:** the QA cleanup deleted the owner's OpenCode Go provider, added at 12:03 UTC. The cleanup deleted all providers instead of only its own ids. The owner needs to re-add the key.
  - Screenshots: `design/whisper-ui/review-out/qa/c11-*`.
- **Changes 13–18: QA'd (2026-10-21, third QA pass): PASSED with 1 fix.**
  - **Suites:** backend 171, worker 6, web 77.
  - **Call recording (14/14a):** a stereo file (NR1 on L, a 3-min NR2 slice on R at 5:00–8:00) went through `/api/jobs` with `channels=2`.
    - Speakers are correct: You matches NR1 (0.45) and Others matches NR2 (0.38), with cross-matches at only 0.03.
    - The silence gate works: no Others text outside 5:00–8:00. Merge order and the You/Others exports (txt, srt, vtt, json) are right, and the documents user message carries `You:` lines.
    - Speed was 14.9× for both channels.
    - In the browser: both tracks, Mute (R goes silent in the file), the no-call warning with Retry, stop-sharing mid-recording, Step 2 and cancel, and the Safari/unsupported note all pass. `channels=2` on a mono file returns 422.
  - **Recorder:** the ended-track fix survived the rewrite (`lib/recorder.ts`); 10/10 record cycles upload.
  - **13/15/16/18:** documents cards, Open and PDF, Saved to + Copy path, the relative time, and the running state all pass.
    - The toolbar groups, Copy ▾, and Download ▾ (all 5 files byte-identical to the API) pass. So do the keyboard handling, the portal menus (in the viewport), and the sticky bar (phone at 117 px, desktop at the scroller's top).
    - Upload another uses the current Language and Names; Record and Record call work from its menu.
  - **17:** "✓ Saved" vs primary works, and focus rings and flat disabled buttons pass. Button borders are 1.4–1.8:1 against the surface, which is below the 3:1 non-text target; that is an open owner decision.
  - **Fixed:** after a failed (re)generation the earlier documents vanished from the panel. They are now kept under the error (`web/src/components/ExportBar.tsx`, `DocumentsPanel`).
  - **Owner data:** untouched (hash-verified). No OpenCode usage: the System page's `/models` loads for the owner's provider were blocked in the browser, and generation was only tested with a fake QA provider chosen explicitly. Screenshots: `review-out/qa/r3-*`.

## Change 11 + decision 2a: built (backend, 2026-10-21)
- **Tests:** backend 157 (`make test`); worker 6 (`~/whisper-env/bin/python -m unittest discover -s worker -p 'test_*.py'`; native, nothing installed).
- **Endpoints and behaviour:**
  - `/api/workers` CRUD, test, models, routing, download, download/cancel; per-job `worker_id`; parallel slots per worker; `next_ready` fallback.
  - Provider model lists: live with the key, builtin Claude list without a key.
- **Live results:**
  - The app's own `/v1`, registered as an openai_compatible worker, ran NR1 (14:21) end to end at 35.5× (24.2 s processing, 27 s wall).
  - An unreachable laptop worker fell back to This Mac (27.7×).
  - Auto + English names prompt now gives Arabic from 0:00, identical to forced `ar` (detected `ar` p=0.90).
- **Open item:** one stall was seen. The first transcription right after a worker restart sat at 78% GPU for more than 20 min without finishing (MLX).
  It didn't reproduce in the next 4 runs. The HTTP read timeout (~1.5× audio + 2 min) eventually requeues the job, but the worker stays busy until
  its thread returns. Watch for it; a watchdog that restarts the worker is a possible follow-up.

## QA result (2026-10-21): PASSED
- **Fixes:** 9 bugs fixed, each with a regression test: collapse of repeated-segment loops, restart progress, path leak in 415, OpenCode picker on unsaved rows, picker race, offline queued text, player contrast, wording.
- **Suites:** backend 131/131, web 38/38.
- **Speed:** 34–46× realtime on every path. A 55-min file uses 4 chunks; app memory stays at about 170 MB.
- **Language:** the default is now Auto. Auto detects Arabic correctly. Open owner decision: with Auto **plus an English-only names prompt**, Whisper translates NR1's first ~27 s into English. Proposed fix: in Auto, detect the language first, then apply the Arabic lead-in.
- **Screenshots:** `design/whisper-ui/review-out/qa/` (QA) and `review-out/final/` (own check: no horizontal scroll, no console errors).
- Stale smoke-test docs on job <job-id>: **cleared** (owner yes). The owner tested phase 1 on 2026-10-21.

## Owner-reported bug (being fixed with change 11)
- Prod, no keys: the Claude and OpenAI provider rows showed plain text inputs instead of the model picker. Fix: always use ModelPicker. Claude gets a built-in model list without a key (`source: "builtin"`). OpenAI shows the disabled "add a key to load models". **Lesson:** always verify UI against the real backend with no keys, not only the mock.

## Live app state (2026-10-21, owner asked for a clean slate)
- All jobs deleted at the owner's request. Storage is empty and the stats are reset. Kept: the owner's **OpenCode Go** provider (key ••••J1WZ, model deepseek-v4.1-flash, Test ✓ after the x-opencode-session/User-Agent fix), the builtin worker "This Mac", default settings, and the default prompts.
- The owner is now testing P1.5.

## Progress checklist
Source `docs/whisper-asr-checklist.md` → built HTML → artifact (private progress page) (always republish to this URL). Current score: 17 done · 8 partly · 1 not yet.

## Built 2026-10-22: watchdog, filler filter, download name (backend 189 tests, worker 6)
- **Watchdog:**
  - `make up` now runs the worker under `worker/supervisor.sh` (restart on exit; kill after 3 failed /health). The app sends `POST /shutdown` on a stalled call
    (1.5× chunk + 2 min) or 3 failed /health during a job, requeues from the last chunk, and logs the restart.
  - Health: `restarts_today`, `last_restart_at`, `restart_note`.
  - Live test on a separate stall-once worker (port 9011, now removed): stalled 10:05:51; timeout 10:08:19 (148 s, expected 150); `/shutdown` 202; supervisor
    restart (pid 72062 → 72676); the job was requeued, fell back to This Mac and finished.
- **Filler filter:**
  - `fillers.py`, setting `filler_filter` (default on), `Job.filtered_count`.
  - NR2 (two runs, same result): 1 removed, "ترجمة نانسي قنقر" at the file end (1552–1575 s); the diff is clean (no real speech touched).
  - In the 1289–1358 s block the credit at 1342 s is **kept**. Whisper gave it a whole 30-s window (1342–1372), which carries quiet but real audio (span median RMS 0.021 vs threshold 0.014), so it's neither at a chunk end nor in a low-RMS stretch.
  - Owner option: also drop a blocklisted ≤ 6-word segment that spans ≥ 20 s (a whole decode window).
- **Download name:** the timestamped txt is `<stem>_transcript_timestamps.txt`.

## Open owner decisions (asked 2026-10-22, owner: "will test sometime after we finish")
1. ~~make up setup prompt~~ → **decided (row 27)**: choose App + local worker (offers setup) or App only (remote worker).
2. ~~CPU worker~~ → **no for now** (row 28).
3. ~~Laptop scope~~ → **P7 only**.
4. ~~Mic issue~~ → **approved (row 30)**, built with the host helper in P3.7. Still ask which mic was used on the 17:08 call.
5. Model auto-detect plan: new Mac without LM Studio downloads to `~/Library/Application Support/Whisper ASR/models`; Linux + NVIDIA runs everything in Docker and reuses the existing 1.6 GB `worker/cuda/models/` cache (no `whisper-models` volume — see "P7 merge audit").

## Who works on what
**P8.1 split changed (owner, 9 Nov):** the **Mac builds P8.1** (dictation history, tone per app, edit by voice, assistant key, streaming): the shared app/API parts, web screens and the Swift app. **LAPTOP-B builds only the Linux (GTK) part**, and only after the Mac finishes and the owner says go. This replaces the earlier "Linux-first, LAPTOP-B builds the shared parts" plan. LAPTOP-B: don't start P8.1 work until told.
**API keys per client + Arabic dialect model for jobs — COMMITTED (LAPTOP-B, 9 Nov):** `api_keys.py` / `/api/keys` + System → Storage & access card: named `wak_` keys (sha256 only, shown once, rotate/revoke, last used + counts), scopes `v1` / `mcp` / `lm_proxy` (the LM Studio proxy now takes multiple keys; its original key and the env `API_KEY` are legacy rows), switches "Require a key" for /v1 and /mcp (env `API_KEY` keeps /v1 on until the switch is stored). Owner accepted: without a console password anyone on the LAN can manage keys (card + README say so). Dictation apps unchanged. `turbo-ar` for console jobs and Compare: Arabic only (Auto → Arabic, `language_source: model`), no vocabulary, translate/cloud/Mac refused, ~30 s blocks split into sentence lines by punctuation (`ar_timing.py`) with a timings note; Large-v3 stays default. QA: keys 34/34 UI + every gate/legacy/lockout check; dialect jobs e2e on a 4-min real cut (80 lines, 23.6× realtime, seek/edit/SRT/search/Compare). **Mac task:** pull + `make up` to get both (no Swift change).
**#69 live screen updates — COMMITTED (LAPTOP-B, 8 Nov):** `/api/events` carries `hello` + `change` (topic/version only, no values, origin = the tab's `X-Client-Id`, null for runtime sources); central DB hook after COMMIT + runtime sources (probe fingerprint, voices, listeners + Recent rings, proxy ring/counters, text model, index, GPU sharing, dictation); 2 s probes only for GPU workers while a console is open (native Mac/other stay 10 s; metrics stored ≤ every 10 s). Web: every card refetches its topic (`useChange`, DEFER while busy, own-origin skipped only by the writing card), forms keep drafts with "Changed elsewhere · Reload" (69a), the top-bar Live/Reconnecting/Offline/Signed out chip (69b), a 35 s silent-stream watchdog. QA: app 3580, web 1647; two-tab e2e on a throwaway app all PASS (settings, vocabulary, voices, listeners, Wyoming Recent 1.0 s, proxy Recent 0.9 s, removed-elsewhere, chip 3 s/30 s/3.9 s, Signed out 106 ms, probe cadence 9→19 per 30 s). Note: `docker stop` takes ~10 s (uvicorn waits for open streams), unchanged from before.
**Docker Hub (LAPTOP-B, 8 Nov):** `mohamedelsiddig/whisper-asr-cuda-worker:latest` re-pushed with #68 (ct2convert.py, Arabic dialect model) and BUG-11 (40fe67d): digest sha256:32348a899bdd…ebbedaac, 5.49 GB, worker suite passes in the image (the one compose-file test is expected to fail inside an image). Base `whisper-asr:cuda` rebuilt from `Dockerfile.base`. Rule (owner, 8 Nov): push `:latest` whenever worker code lands.
**BUG-11 live (LAPTOP-B, 8 Nov):** worker `771f8d5761cb` + app `1bbd262fc5b1` on 40fe67d; `/health` text_model.orphans [], vram_foreign_mb 49, vram_reserved_mb 298; `make verify-live` PASS.
**Tracker link from the laptop (LAPTOP-B, 7 Nov):** the laptop account can't open the Mac's link QQHoo5ASMQdKKPC17HzDy3, so at the owner's request the same `docs/whisper-asr-before-after.html` is also published from the laptop at (private progress page). LAPTOP-B republishes this one after every tracker change; the Mac keeps republishing its own. Both are built from the same .md, so they match after each pull.
**For LAPTOP-B — ONE tracker page replaces the checklist (owner, 6 Nov, later; supersedes the earlier split):**
- **There is now a single tracker for the owner:** `docs/whisper-asr-before-after.md` → `.html`, published at the ONE fixed
  link (private progress page). Use the `before-after-table` skill, which is installed globally on
  the laptop.
- **The checklist is retired.** `docs/whisper-asr-checklist.md` stays as an archive only; never edit it again. Its old link
  (JSieEJy3…) is republished as a short "this has moved" note.
- **Sections, in this order:**
  1. `# Whisper ASR tracker` + `<!-- eyebrow: For the owner · status <date> -->`
  2. **Now**: Just finished · Waiting for the owner's test · Being built · Next
  3. **Status legend** `| Status | Meaning | Rows |`: Done & tested · Done (live) · Built – awaiting owner test ·
     In progress · Designed – not built · Planned · Dropped
  4. **Phase plan** `| Phase | What it delivers | Dates | Phase status |`: ✅ tested · 🟡 built, awaiting test ·
     🔵 in progress · ⬜ planned · ✖ dropped
  5. **Area tables** `## N. <Area>` with `| Area | Before | After (now) | Requirement / decision ref | Status |`
  6. **Requirements coverage**: a `Score: X done · Y partly · Z not yet` line, then
     `| Ref | What was asked | Covered by | Coverage |` listing EVERY item the owner asked for, marked ✅ / 🟡 / ⬜, each
     with where it is answered (area › row, or "not yet: <phase>")
  7. **Not yet / planned** and **Dropped by decision**
  8. **Open items**
  The builder counts only tables whose last column is exactly `Status`, so the phase plan and coverage tables end with a
  differently named column.
- **Accuracy:**
  - "Before" only from evidence, otherwise "—".
  - "tested" only when the owner tested it. Built or reviewed by agents does not count.
  - A row that mixes tested and untested parts keeps the untested status.
  - The area tables, phase plan, Now and coverage must agree with each other.
  - Every decision is recorded with its reference.
  - "Dropped" (not "on hold") once the owner has decided.
- **Keep it current without being asked:** after every build, review, test or decision you land:
  1. Update Now, the phase plan, the rows and the coverage, and bump the eyebrow date.
  2. Rebuild with `python3 -I ~/.claude/skills/before-after-table/scripts/build_before_after.py --md
     docs/whisper-asr-before-after.md --html docs/whisper-asr-before-after.html`.
  3. Commit both files and push.
  4. Republish to the same link if your account can reach it. Otherwise the Mac republishes after it pulls; never
     create a new link.
  5. Give the owner the new counts in one line.
- **One writer at a time:** post a `LOCK tracker — <machine>` line here while editing the .md, and pull first.
- **To do once, LAPTOP-B:**
  - **Update your `before-after-table` skill** (owner, 6 Nov: the skill now describes this tracker method). The repo
    has the new copy in `.claude/skills/before-after-table/`. Run
    `cp -R .claude/skills/before-after-table ~/.claude/skills/`, then restart Claude Code.
  - Republish YOUR checklist link (private progress page) as a short "This checklist has moved" note
    linking to the tracker. The Mac can't open that link (it belongs to the laptop's account). The Mac has already
    done this for the old Mac link EeNzitbrWB83ky9Sjmzf78.
  - If your account can't open the tracker link either, just push the .md/.html and the Mac republishes it.
**LOCKs released (Mac, 6 Nov):** P6 cloud transcription and P11 S1b Mac Parakeet are committed (`6de81de`, `db45203`, `9ca4da8`) and live on the Mac. See "Mac results" → 6 Nov.
**LOCK (LAPTOP-B, 2 Nov):** **#66** S5 proxy card UI (`web/src/components/LmProxy.tsx`, `web/src/lib/lmproxy.ts`) in QA; then S6 laptop L7 re-run.
**Done 2 Nov (LAPTOP-B): #66 backend S1–S4b** — `lm_proxy.py` serves LM Studio's own API: `/api/v1/chat` (native SSE untouched), `/api/v0/chat/completions` + `/api/v0/completions`, `/v1/embeddings` + `/api/v0/embeddings` (caller's model kept under the pin, Q2; embedding VRAM = size ×1.10), stored responses read + cancel (delete blocked, 66d=A), every GET under `/api/v0|v1/` (66e=A), download behind Manage models, `routes.table` (19 rows) in `GET /api/lm-proxy`, GPU handover + take-back before a caller-issued load (Q3). MCP strip on native chat (Q1): `integrations[]` entries with MCP types, `mcp/` ids/values (≤1 level) or `server_url`/`server_label`/`url`, plus the chat `tools[]` strip; non-MCP plugins pass. Body-less cancel now sends `content-type: application/json` (real LM Studio 415'd without it). Gates: app 3246 passed / 1 known MCP fail; QA fake stack all PASS (twice); real LM Studio check (throwaway :8012, saved token read at runtime, never printed): all routes as expected; this LM Studio build doesn't implement GET/cancel of stored responses (answers 200 with its own error body). Review: no Criticals; W1–W3 fixed, re-review clean. Note: the real-LM-Studio check left `home-3b-v3` + the nomic embedding model loaded on the owner's LM Studio.
**Done 2 Nov (LAPTOP-B):** show hidden lines on every transcript (owner waived the mockup) — `web/src/components/HiddenLines.tsx` shared hook (request token against stale fetches, resets on `filtered_count`), toolbar `Hidden lines: N (show)` after View, reason tags filler/silence/stretched, no pencils on hidden rows, Copy/downloads exclude them, cleaned view says "Original only"; colour-dimmed rows keep the tag ≥4.5:1. QA on a throwaway :8013 with seeded jobs: all PASS; web 1469; review clean after W1–W3. Owner, 2 Nov: "mark it as complete" → checklist ✅.
**Done 2 Nov (LAPTOP-B):** leftovers shipped — stale "Network access arrives…" banner → "This app version can't change network access. Update the app (make up)." (404 only); `design/whisper-ui/mockups/p55-gtk-rounded.css` now carries the #62 block (OFF-track deviation owner-OK'd) and `test_the_embedded_settings_css_is_the_design_file` passes, with a new guard against hardcoded light colours in `SETTINGS_CSS`; the Mac-reported flaky `lm-proxy-qa` "rapid on/off" test is deterministic (waits for the enabled switch, asserts the exact PATCH). QA: web 1450/1450 ×3, rapid test 20/20 under load, Linux 590 OK. Review: no Criticals; W fixed.
### ⚑ 31 Oct (latest, owner): **two sessions only — LAPTOP-B and the Mac (split A)**
Owner: *"from now on its you and the mac will handle the development"* → split **A**: **LAPTOP-B** builds all
platform-neutral work (app/, web/, worker/cuda/, docs, tests) plus every laptop deploy, GPU/LAN/HA/KDE/GTK task and RV
check; **the Mac** builds only macOS work (Swift `dictate/mac/`, native MLX `worker/worker.py`, macOS helper/launchd
branches, Mac-only checks). Coordinate with LOCK lines in this section; the Mac's open items are its "Mac task" entries
(e.g. MI's native-worker half). No other laptop session exists.
**P8 / P8.1 under split A (owner, 31 Oct):** the **Mac** finishes its remaining **P8** now (Swift app: menu, pill,
Settings, permission windows) and builds the **Swift half of P8.1**. **LAPTOP-B** builds P8.1's shared parts (app/
backend: clean-up guards, history, tone per app, edit-by-voice, assistant key, streaming; web/ screens) and the Linux
app half, after the current laptop track. Each P8.1 API goes into `docs/API-CONTRACT.md` first with a "Mac task" note,
so the Mac can start its Swift side as soon as the contract is there.

### ⚑ 31 Oct (latest, owner): **LAPTOP-B is now the only laptop session** — it takes over ALL laptop work
Owner: *"he will take over all other laptop work."* The earlier LAPTOP-A session is retired. LAPTOP-B owns:
(a) everything LAPTOP-A did — LAPTOP REQUIRED work (CUDA worker image/deploys, GPU spikes, real LAN/HA, KDE/GTK
desktop, the laptop's LM Studio) and every pending verification (RV-*), and (b) all platform-neutral build work the
Mac used to do (app/, web/, worker/cuda/ code, docs, tests). **The Mac keeps only macOS-only work** (Swift app
`dictate/mac/`, native MLX worker `worker/worker.py`, macOS helper/launchd branches, Mac-only checks).
Pending laptop verifications to pick up first: **RV-DR1** (`qa/laptop/verify-dr1.sh` on ≥ b33e9c5, expect
`speak_en_lfm3 … available=True`). Read every entry below with "LAPTOP-A" meaning "you" now.

### NEW 31 Oct — a second laptop session, **LAPTOP-B**, builds on the Mac's behalf (owner)
Owner, 31 Oct: the Mac session is paused (token limit); *"another Claude agent on the laptop … continue on your behalf
on things that can work on both Mac and Linux."* So there are now three sessions:
- **MAC** — only what needs macOS: the Swift app (`dictate/mac/`), the native MLX worker (`worker/worker.py`),
  launchd/helper Mac branches, Mac-only checks.
- **LAPTOP-A** (the existing laptop session) — unchanged: LAPTOP REQUIRED work + verification stages (RV-*), GTK/KDE.
- **LAPTOP-B** (new) — takes the Mac's **platform-neutral build work**: app (`app/`), web (`web/`), CUDA worker code,
  docs, tests. Same rules as the Mac (below). Write `LOCK <area> — LAPTOP-B` in this section before you start an item
  and remove it when pushed, so LAPTOP-A and the Mac never edit the same files.

**LAPTOP-B queue, in the owner's order** (details: "⏸ PAUSED 31 Oct" under Mac results):
0. **MI — Unload when idle (#64n–p)** first (owner's order: voice engine ✅ → unload when idle → Arabic); see the update below.
1. **Arabic voice engine research** — owner: not parked; **skip LFM3-Omni and every LiquidAI/LFM3 model**. Write
   `docs/plans/ARABIC-TTS-EVAL.md` (candidates, license, CPU vs GPU + VRAM on the 8 GB card, speed, Arabic quality evidence
   with links, diacritizer needs, how it plugs in — CPU sidecar like `tts/paradee/` or a worker child — image growth),
   a shortlist of 2–3, and a listening plan (same 10 Arabic sentences, blind A/B vs LFM3). **No weight download until
   the owner picks.** LAPTOP-A then generates the samples.
2. **Review LAPTOP-A's BUG-8 fix** (`lm_proxy.py`, chat model kept 5 s after an answer) — code review + tests only.
3. **Proxy refinements** handed over by LAPTOP-A (per-instance refcount, no-model bodies, option B) — `lm_proxy.py`.
4. **Serve as LM Studio** — expose `/api/v1/chat` and LM Studio's other endpoints through the proxy (see the
   "Mac task — serve as LM Studio" note). Any UI change needs a mockup the owner approves first.
5. **P11 Parakeet routing + screens** — app side (`MR`): English → Parakeet v2, not-English/unsure (<0.8) or >6 s →
   Whisper Turbo fallback, `fallback_reason` in Last requests; UI per the **approved** #64i–m and #57a–k
   (`design/whisper-ui/decisions.md`, mockups `p57-*`, `p58-proxy-parakeet-ha.*`). Then RV for LAPTOP-A.
6. **Old laptop session's leftovers (owner, 31 Oct: "you will take over the old laptop session as well")** — the
   "For the Mac — still yours" items were platform-neutral, so LAPTOP-B owns them, after P11: **L11** `qa/wyoming_e2e.py`;
   **L13** text model on the `llama-server` child (worker image 7.25 → ≈5.5 GB); the stale "Network access arrives with
   the next app update" banner; `design/whisper-ui/p55-gtk-rounded.css` missing the #62 block; LAPTOP-A's proxy
   fine-tune items 1–5 (folded into item 3) and the "please review my edits" request (folded into item 2). Presets on
   103xx ports = BUG-9 (fixed 31 Oct). Nothing is left on the Mac from these.
**Update, owner 31 Oct (later): "he will handle the things on the laptop from now on with that agent; you [Mac] focus
on the Mac-related details that can't be done on Linux."** So **LAPTOP-B also owns MI (Unload when idle, #64n–p)**
— CUDA worker per-kind timers + persistence + /health, app API `GET/PUT /api/workers/{id}/idle`, the #64n–p screen,
and any LM Studio path that still doesn't free an idle LFM3. The Mac had started the CUDA-worker half (uncommitted
on the Mac); LAPTOP-B starts MI fresh from this note (the Mac's draft is not pushed; it predates nothing you need).
**The Mac keeps only what can't run on Linux:** `worker/worker.py` (native MLX worker) — its half of MI: the same
per-kind timer API (`POST /config {whisper_idle_unload_min, text_idle_unload_min}` + "never", persisted, reported in
/health) so the console screen works for "This Mac" too — LAPTOP-B: agree the wire format in API-CONTRACT first and
the Mac matches it; the Swift app `dictate/mac/` (P8/P8.1 Mac side); macOS launchd/helper branches; Mac-only checks.
Not for LAPTOP-B: `dictate/mac/`, `worker/worker.py`, the macOS branches of `worker/host-helper.sh`.

**Mac task (MI) — 31 Oct, from LAPTOP-B:** the wire format is now in `docs/API-CONTRACT.md` → "Idle unload per kind
(MI, #64n–p)" (under Model-managing workers); the CUDA worker implements it (S1). Make the native worker
(`worker/worker.py`) match the **worker half** of that contract so the console's #64n screen works for "This Mac":
`POST /config` takes `whisper_idle_unload_min` and `text_idle_unload_min` (integer 1–1440 or `"never"`; bools, floats,
0, null refused; all-or-nothing `400 invalid_idle`; unknown keys echoed in `ignored`), the transient
`whisper_floor_min` (never saved), and keeps the legacy `idle_unload_min` alias (0 = unload after every job); the
`tts` kind is reported as `{"supported": false, "reason": "not_on_this_worker"}` and `tts_idle_unload_min` is refused
for it; the two timers are **persisted** (`idle.json` in the worker's data folder, atomic write, `500 idle_not_saved`
when it cannot be written, corrupt file = defaults) and `GET /health` gains the same `idle` block (`version`, `saved`,
per-kind `minutes`/`default`/`floor`/`loaded`/`busy`/`models`/`vram_mb`/`last_used_at`/`idle_for_s`/`unloads_in_s`,
relative seconds). "Never" only switches the timer off — memory pressure may still unload an idle model (owner Q1 = A).
Until the Mac matches, the app treats This Mac as `mode: "legacy"` (whisper only).

**Rules (same as the Mac):** Docker only (never install on the host); per feature: plan → build → independent QA →
code review → fixes → commit (one per stage, docs + `docs/whisper-asr-checklist.md` included) → redeploy on the laptop
→ push; **sanitize before every push** (no real IPs, host names, `/home/<user>` paths, job ids, keys/tokens, meeting
content — placeholders `192.168.1.50` laptop, `192.168.1.60` HA, `gpu-laptop`, `<job-id>`, `/home/you`); `git pull`
first; never force-push; no paid LLM calls, never the owner's provider keys in tests (fakes/mocks); UI changes only
from an approved design (`design/whisper-ui/decisions.md`) or after a mockup + owner yes. Status format for the owner:
**Running · Pending · Needs you**. Post results under `## Mac results` with a `(LAPTOP-B)` tag, and add RV entries for
LAPTOP-A as the Mac does.

- **RE-SPLIT, owner rule 29 Oct (verbatim): "whatever you can do here do it, that's the new rule; anything that
  requires the laptop agent then make it clear."** This supersedes every earlier "laptop builds …" line below and in
  the blocks further down (e.g. G2-S0's "the laptop's L6 is unblocked", "P10 build on the laptop", "P11 S2 to the
  laptop", "laptop builds the shared web screens"). Full stage list: `docs/plans/LAPTOP-GUIDE.md` (rewritten 29 Oct).
  - **MAC builds (all app-side and web code, tested in Docker with fakes, plus the Mac's own LM Studio where useful):**
    `MW1` Wyoming protocol core + Whisper engine · `MW2` listeners, API, publish, History · `MW3` UI network switch app
    side **and** the helper action `wyoming_network` (both branches) + its `sh` tests · `MG` Smart GPU sharing base
    (`docs/plans/GPU-SHARING-PLAN.md`) and `MW4` its Wyoming use · `MP` LM Studio conversation proxy · `MR` Parakeet/LFM3
    app routing (P11 S2 + S6) and the LFM3-Audio engine module (old L2b) · `MU56` #56 Connections card + 56m tab merge +
    proxy card · `MU57` #57 screens · `MD` Linux `dictate_core.py` logic (Retry option B, clean-up client), headless ·
    P11 S1b (Mac MLX engine) and P8 Mac as before.
  - **LAPTOP REQUIRED (only what needs the 8 GB NVIDIA card, the CUDA image, the laptop's LM Studio, the real LAN/HA
    Pi or the KDE desktop):** L1 Parakeet spike · L1b LFM3-Audio spike (VRAM on the 8 GB card) · L3 Wyoming spike (real
    LAN peer IP, free ports, swap cost, HA plugin endpoints, LM Studio from the bridge) · L2 CUDA Parakeet engine in
    `worker/cuda/` (image build + recreate) · then one short **verification stage** per Mac feature (pull → deploy →
    run the Mac's check script → results): L4 `MW1+MW2`, L5 `MW3`, L6 `MG+MW4` (real swap cost/Smart), L7 `MP`, L8
    `MR` (+ the Parakeet vs LFM3 vs Turbo comparison), L9 `MU56+MU57` (live Linux view + captures), L10 `MD` + the GTK
    Settings/tray wiring and desktop checks (portal, tray, Plasma light/dark) · L11 E2E + HA cut-over with the owner.
  - **Handshake:** the Mac pushes a `## Ready for laptop verification` entry (`RV-<n>`, exact deploy + check commands)
    per stage; the laptop **never rewrites Mac-built code** — it files `## Bugs for the Mac` (`BUG-<n>`), or makes a
    small laptop-specific fix only after announcing it (LOCK + `Laptop fix` line). Gates, LOCKs, sanitize scan, results
    block: guide sections 0, 2, 4, 5.
  - **The laptop's first pushed work is L1 (`docs/HANDOFF.md` "Laptop results", 29 Oct)**; nothing earlier was pushed, so no pushed work is
    taken away. **Laptop: stop any local, unpushed L4+ work** (old P10 build, L2b, #57 screens) now, do not push it,
    and tell the owner what is there (`git status`, `git stash list`) so the Mac can reuse anything useful.
  - Status lines: `Mac: P8 Mac G1-S2 DONE 4d40304 → next G1-S4; P10/P11 app side (MW1…) after the owner's go` ·
    `Laptop: RV-MT · L5 · L7 PASSED · L10 installed · **L12 single key OWNER-VERIFIED (Right Ctrl, pasted live)** → next the 5 #62 visual fixes, then L13 when the Mac pushes it`.
- **This Mac (main session), updated 23 Oct:** **P8 Mac part only — the Swift `Whisper Dictate` menu-bar app** (`dictate/mac/`, `make dictate`, host-helper `dictate_start/stop`, Dictation switch on This machine). **On hold until the owner says start.** Plus Mac ops (pulls, deploys, data recovery). Does not touch P3.8 files. Also owns the real-Mac checks under **"For the Mac agent"** at the top of this file (the native worker's `text_model` block and `POST /text/context` have never run on a real Mac).
- **P3.8 session (other agent, 23 Oct):** P3.8 S1–S7 (vocabulary, quiet speech, search, link import, Clean up + text model, line editing, semantic search). The P8 Linux part goes to whoever the owner assigns.
- **Home laptop (Linux, RTX 4070), separate Claude session — historical (22 Oct; P7 is done, the current split is the
  RE-SPLIT bullet above):** **P7 only** (owner chose the recommendation, 2026-10-22): Linux + NVIDIA detection in `make up`, the model cache, the laptop as a worker for the Mac, and the "Start GPU worker" action of the host helper on Linux. **Start from "P7 merge audit" above — the audit is done, the code is not.**
  - **The CUDA worker is already built and running** (2026-10-22): container `whisper-asr-api`, image `whisper-asr-api:local`, `0.0.0.0:9000`, model `large-v3-turbo` cuda/fp16, keyless, `restart: unless-stopped`, healthy. Measured 14.5–27× realtime on Arabic; Hermes Agent already uses it as its STT. Source: **`worker/cuda/` in this repo** (verified byte-identical to the origin). **Do not write a second worker image.**
  - **The `homelab` copy is frozen**: `homelab/docker/whisper-asr-api` still holds the only uncommitted dashboard work, but everything is already here. Do not edit it, do not "sync" from it, and never copy it back — it is unsanitised (real hostname + IPs).
  - **P7 is therefore Linux app support, not worker work:** the base image (`whisper-asr:cuda`) must become buildable (C7), the app must build without buildx (C8/2b), portable `sed` + fail-loudly in `make init` (C1), a Linux branch in `worker/setup.sh up` (C4), `APP_HOST_PORT` (C3), a parameterised vendored compose (C5), and the real `start_gpu` (C6). Details: "P7 merge audit" and CONSOLIDATION §4/§7.
- **#52 Structure pass (UI), owner-approved 27 Oct, build goes to the other agent:** decisions in `design/whisper-ui/decisions.md` → "#52 — Structure pass" (52a–52f, read the owner's notes per row, they override the spec), spec `design/whisper-ui/mockups/p52-structure.md`, sheet `p52-structure.html`, prototypes `design/whisper-ui/changes/52*-*.js`. Owner rules: **the KPI dashboard cards (Status · Throughput · Model memory · Audio processed) + runtime line are never removed or collapsed** (stay on Transcribe and on the transcript page, phone too; 52f-f2 rejected); the top-bar model pill + `Unload` stay as they are; Record is the main button; Worker column dropped from History; phone transcript tabs scroll in one row; old `#/search`, `#/compare/{id}`, `#/cleanup/{id}` links redirect. Suggested order: 52e → 52f → 52d → 52a+52b+52c in one stage. Review PNGs are not in git (`review-out/` is ignored): re-run `design/whisper-ui/tools/p52-review.cjs` in Docker to regenerate them. The Mac session does not touch `web/` for this.
- **DONE (owner verified the tray icon and the GTK Settings window on the laptop, 29 Oct, 340576d) — kept as
  reference.** **For the laptop (Linux) session — new Whisper Dictate icon, owner-approved 29 Oct (#55a):** the owner rejected the
  microphone icon and approved **direction 1 · Voice bars** (the console's own 5-bar brand mark) for the Mac menu bar
  **and asked for the same icon on the Linux tray**. Sources (18×18, single colour `currentColor`, 0.5 pt grid):
  `design/whisper-ui/mockups/p55-icons/bars/{idle,recording,transcribing,translating,error,offline}.svg`; sheets
  `review-out/p55-mac-dictate/55a-icon-variants-{light,dark}.png` (regenerate with `design/whisper-ui/tools/p55-icons.cjs`
  in Docker); decision row 55a in `design/whisper-ui/decisions.md`. What to do on Linux:
  1. Replace `dictate/linux/icons/whisper-dictate-{idle,listening,busy,error}-symbolic.svg` with the bars shapes as
     symbolic SVGs (colour `#bebebe` / `fill`+`stroke` as Plasma symbolic icons expect, same names so the tray code
     keeps working): idle→`idle`, listening→`recording`, busy→`transcribing`, error→`error`.
  2. Optionally add `whisper-dictate-translating-symbolic.svg` (→`translating`) for a translate take and
     `whisper-dictate-offline-symbolic.svg` (→`offline`, app unreachable) and map them in the icon chooser
     (`whisper-dictate` ~line 351, today translate uses listening/busy and offline uses error) — this matches the Mac's
     six states; the owner approved the icon set, the two extra states are a recommendation.
  3. Keep the console brand mark as it is (it already is the bars). Reinstall (`dictate-install.sh`) so the installed
     icons match, verify the tray in a light and a dark Plasma panel, then commit + push (sanitized).
  The rest of #55 (menu, pill, permissions, Mac Dictation card) is Mac-only; all of #55 is approved (29 Oct).
- **DONE (owner: "it looks fine", 29 Oct) — kept as reference.** **For the laptop (Linux) session — new GTK Settings
  window, owner-approved 29 Oct (#55c-gtk, "L1 revised"):** replace
  today's one-column Settings in `dictate/linux/whisper-dictate` with a `Gtk.Stack` + `Gtk.StackSidebar` window
  (Connection · Shortcuts · Language & Model · Recording · Paste · Access, `!` on Access when the paste grant or hold
  access is missing), a rounded **status card** at the top of every page (running · connected · model · latency ·
  paste grant · keyboard access · the two KDE chords · Test connection), and **rounded grouped boxes** (`Gtk.Frame` >
  `Gtk.ListBox` selection none, inset hairlines via `set_header_func`). CSS: `design/whisper-ui/mockups/p55-gtk-rounded.css`
  (one `Gtk.CssProvider`, theme colours only so Breeze / Breeze Dark recolour it). On/off rows use **`Gtk.Switch`**
  (owner approved the Mac-like look). **Close / Apply** (KDE convention) replace Cancel / Save. Keep every field and
  hint of #42d/#45h/C2 (portal grant + Revoke, When to paste, chords owned by KDE) and the shared `dictate.conf` keys;
  show the settings file path with `Open folder`. Images: `review-out/p55-mac-dictate/55c-gtk-l1-rounded-{light,dark}.png`
  + `55c-gtk-crop-l1-rounded-group-*` (regenerate with `design/whisper-ui/tools/p55-settings.cjs` in Docker); spec:
  `mockups/p55-mac-dictate.md` → 55c-gtk. Verify on Plasma light + dark, reinstall, commit + push (sanitized).
- **Plans written 29 Oct (not built, owner decisions open):** `docs/plans/P8-MAC-PLAN.md` (Mac parity: Swift app, Mac
  Dictation card, helper LaunchAgent, Mac text model) — Mac session. `docs/plans/WYOMING-PLAN.md` (P10, design #56: Home
  Assistant Wyoming listeners — English :10300 LFM3-Audio with Turbo fallback, Arabic :10302 **Large-v3**, owner
  confirmed) — recommended to run on the **laptop's** app (Docker Desktop on the Mac hides the caller IP); its S0b LFM3
  spike needs the laptop's LM Studio.
- **File boundary for the P8 Mac build (29 Oct):** the Mac session owns `dictate/mac/`, the darwin branch of
  `scripts/install-helper-service.sh`, the new `worker/dictate-install-mac.sh`, and the darwin parts of
  `worker/host-helper.sh`, `app/src/whisper_app/host.py`, `dictate_api.py` and `web/src/components/DictationCard.tsx`.
  The laptop's icon + GTK Settings jobs only need `dictate/linux/` (icons, `whisper-dictate`, `dictate_core.py`) —
  please don't change the four shared files above in that batch; if one must change, say so in HANDOFF first.
  `dictate.conf` stays one format: Linux keeps unknown keys on save (it already does), so the Mac-only keys
  `MIC_DEVICE`, `RESTORE_CLIPBOARD`, `LAUNCH_AT_LOGIN` never break the Linux app.
  **Boundary from 29 Oct (re-split):** the Mac also owns `app/**`, `web/**`, `worker/host-helper.sh` (both branches) +
  `worker/test_host_helper.sh`, `deploy/compose.wyoming.yml`, `qa/**` outside `qa/spikes/` (incl. `qa/laptop/verify-*.sh`)
  and `dictate/linux/dictate_core.py` + its tests. The laptop edits only `worker/cuda/**` (L2), `qa/spikes/**`, the
  GTK/tray parts of `dictate/linux/whisper-dictate` (L10), its HANDOFF blocks and its checklist rows.
## Owner changes 29 Oct (evening) — read before L6/L10 and before touching dictate/linux
- **Dictation clean-up moves into P8** (was P8.1): after transcription the text model cleans the text before paste.
  The **Smart GPU sharing (auto-unload) logic is built by the Mac session as the shared app-side base** (`MG`: one
  module + API in `app/src/whisper_app/`, plan in `docs/plans/GPU-SHARING-PLAN.md`). **Under the re-split the Mac also builds
  Smart for Wyoming on top of it (`MW4`)**; the laptop only verifies it live on the 8 GB card (guide L6: real swap
  cost, never unloading while LM Studio generates). There is one base, never a second one.
- **Linux dictation: Retry uses the current APP_URL/PASSWORD** (owner option B, same as the Mac): re-read
  `dictate.conf` at retry time; the take's language/mode/translate target stay frozen; refused/missing config keeps the
  loaded settings. **Mac builds it** in `dictate/linux/dictate_core.py` (`MD`, headless tests + shared vectors in
  `dictate/testdata/`); the laptop checks it on the desktop in L10.
- **Linux dictation clean-up client:** the client logic (calling the clean-up base) is **Mac-built** in
  `dictate_core.py` (`MD`); **LAPTOP REQUIRED** is only the GTK Settings toggle + tray wiring in `whisper-dictate`
  and the desktop checks (portal paste, Plasma light/dark), guide L10, once the Mac's Settings mockup is approved —
  designs come from the Mac.

## Ready for laptop verification

### RV-DR1 — LFM3 English voices + "Speak EN (LFM3)" :10315 + no-download rule → laptop — DRAFT (2026-10-30, commit <pending: after QA + review + push>)
What: LFM3-Audio gains `en_female` / `en_male` (→ the worker's `female`/`male` with `lang: en`; no worker change),
the preset `speak_en_lfm3` "Speak EN (LFM3)" on **10315** (en, `en_female`), per-language voices in the store and in
Wyoming `info`, the console sample in the voice's language. The Mac proved it with fakes only (no CUDA worker here);
the worker's own tests ran as a proxy in the app image with a `faster_whisper` stub.
Deploy: `git pull`; `docker compose up -d --build app` (keep RV-1's `COMPOSE_FILE` override). **No worker rebuild is
needed for the voices**; recreate the CUDA worker only to pick up its new tests (`--force-recreate`). 10315 must be
inside `WYOMING_PORTS` (the default 10310–10319 is) and free (`ss -ltn | grep 10315`).
Pre-check (QA-DR1-1, **before** the deploy, read-only): LFM3 listeners an older build stored as English —
`docker exec whisper-asr-app-1 python -c "import sqlite3; c=sqlite3.connect('file:/data/app.db?mode=ro', uri=True);
print(c.execute(\"SELECT port, language, voice FROM wyoming_listeners WHERE engine='lfm3' AND language='en' AND
(voice IS NULL OR substr(voice, 1, 3) = 'ar_')\").fetchall())"` (prints ports/voices only). Expected `[]`, or the
rows the new app sets back to Arabic once at start-up (`docker logs whisper-asr-app-1 2>&1 | grep 'set back to
Arabic'` → `wyoming: N LFM3 listener(s) stored as English before DR-1 set back to Arabic`); re-run the query after
the deploy → `[]`. Rows with an `en_*` voice are real English LFM3 listeners and are not changed.
Check: `bash qa/laptop/verify-dr1.sh` (+ `QA_PASSWORD=…`; `KEEP=1` keeps the listener as "Speak EN (LFM3)" for Home
Assistant). Expected with LFM3 on the worker: `lfm3 row voices=ar_female,ar_male,en_female,en_male languages=['ar',
en']`, `preset speak_en_lfm3 port=10315 voice=en_female available=True reason=None` (#65 shipped the console form;
`False/console_update_pending` only on an app built before it), `Speak EN stays Paradee on 10314`, `INFO
before: …`, `listener lfm3/en on 10315 listening voice=en_female` (or `existing listener on 10315 is lfm3/en and listening`), `info
on 10315: voices=en_female,en_male`, `voice en_female: audio_sec>0.3`, `voice en_male: audio_sec>0.3`, `voice
ar_male: …` (falls back to the listener's default), `ring (this run) voices=[('en_female', 'ha'), ('en_male', 'ha'),
(<default>, 'unknown')] default=<default>`, `row Test: voice=<default> … error=None`, `sample en_female: HTTP 200`, `sample en_male: HTTP 200`,
`/v1/audio/speech lfm3 en_male: HTTP 200`, `no lfm3 download started`, `no paradee download started`, `RESULT PASS`.
Without LFM3 the speech lines expect `model_missing` / HTTP 409 instead and the two "no … download started" lines
prove the rule live. An early stop (port taken by another listener, or the listener not listening) prints
`FAIL …`, `INFO stopping: …` and `RESULT FAIL (n)`. Then (owner) listen: both English voices should sound like the approved comparison set
(`~/lfm3-tts-out/voices/` LFM3 EN male/female); first sentence after idle waits for the load (~1 s measured + ~3.3 GB
VRAM). Worker tests: `docker run --rm -v "$PWD/worker/cuda:/work" -w /work --entrypoint /usr/src/.venv/bin/python3
whisper-asr-api:local -m unittest discover -s tests` → expect `NoAutoDownloadTest` and `EnglishVoicesTest` OK.
Needs: deploy window (the app restarts once); LFM3 on the worker for the speech lines; owner for the listening check
and for adding 10315 in Home Assistant (allowlist the HA box on a LAN bind).
Rollback: `git checkout <previous sha>`, `docker compose up -d --build app`; delete the 10315 listener if kept (an
English LFM3 row would otherwise come back `bad_language` on edit with the old code).

### RV-MP — LM Studio conversation proxy (:10320) → laptop **L7** — DRAFT (2026-10-30, commit <pending: after QA + review + push>)
What: the proxy (`lm_proxy.py`, `/api/lm-proxy`), published by `deploy/compose.wyoming.yml` (new line
`${WYOMING_BIND}:${LM_PROXY_PORT:-10320}`). The Mac proved it with a fake LM Studio only (MockTransport + a real
ProxyServer on loopback); never against a real LM Studio.
Deploy: `git pull`; keep the `COMPOSE_FILE` Wyoming override from RV-1; `docker compose up -d --build app` (the
recreate publishes 10320; LM Studio's :1234 is untouched). Check 10320 is free first (`ss -ltn | grep 10320`).
Check: `bash qa/laptop/verify-mp.sh` (+ `QA_PASSWORD=…`; `QA_PROXY_KEY=…` or `ROTATE_KEY=1` only if a key already
exists; `QA_MODEL=qwen3.8-4b` to pin the chat model). Expected: `proxy port published`, `proxy listening`, `host
/v1/models: status=200 models>0`, `chat stream … done=True`, `chat tool call deltas>0`, `responses stream … id=yes`,
`responses function_call events>0`, `previous_response_id follow-up status=200`, `mcp tool … mcp_removed=1`,
`messages stream status=200`, six blocked routes `404`, `wrong key -> 401`, `self-test listening=True
upstream_ok=True`, `port 1234 refused` + the Wording port refused, `key rotate: old=401 new=200`, `logs: … leaked=0`,
`off frees the port`, `RESULT PASS`. The trap puts every proxy setting back. Then with LM Studio "Require
Authentication" on and the token saved in System → Wording, re-run: the same PASS lines prove the Wording token is
used (HA's key is never sent upstream: unit-tested). Optional (owner): point HA Local LLMs at
`http://192.168.1.50:10320/v1` + the key once per backend ('Conversations', 'Responses', 'Anthropic Messages'; on a
LAN bind add the HA box to the allowlist with `PATCH /api/lm-proxy {"allow": ["192.168.1.60"]}`) and record which
routes the plugin calls (`GET /api/lm-proxy` → `recent`).
Needs: deploy window (the app restarts once); LM Studio idle with one chat model; owner for HA.
Rollback: `git checkout <previous sha>`, `docker compose up -d --build app` (the proxy settings stay in the DB, off
unless enabled).

### RV-MT — text-to-speech (Paradee EN + LFM3 AR) → laptop — DRAFT (2026-10-30, commit <pending: after QA + review + push>)
What: Wyoming TTS listeners, `/api/tts/*`, `/v1/audio/speech`, the `tts-paradee` companion (new compose service +
`tts-models` volume). The Mac proved it with fakes plus the real Paradee model in throwaway containers; LFM3 only
with fakes (needs the CUDA worker with `/tts/*`, built by B — deploy the worker first if it is not live).
Deploy: `git pull`; `docker compose up -d --build app` (also builds and starts `tts-paradee`; keep the
`COMPOSE_FILE` Wyoming override from RV-1); the CUDA worker per its README if `/tts/models` 404s.
Check: `bash qa/laptop/verify-mt.sh` (+ `QA_PASSWORD=…`; `DOWNLOAD_LFM3=1` to fetch LFM3 Q8_0, 2.42 GB, if it is
not on the worker). Expected: `tts-paradee publishes no port`, `root filesystem read-only`, Paradee `downloaded +
verified`, two listeners `listening`, `info … voices=4` / `voices=2`, every voice `audio_sec>0` with `max_chunk<=4096`,
`long text`, `over the cap: error=text_too_long`, row Test ×2, sample + `cache hit`, `/v1/audio/speech wav`,
`delete guard: code=model_in_use`, `sentinel lines=0` for app / companion / worker, `RESULT PASS`. Then from Home
Assistant (192.168.1.60): add a Wyoming entry to `192.168.1.50:10314` (allowlist the HA box), pick a voice, speak a
reply; the script removes its own listeners (QA MT EN :10318, QA MT AR :10319) in its trap.
Needs: deploy window (the app restarts once); for Arabic the CUDA worker with LFM3.
Rollback: `git checkout <previous sha>`, `docker compose up -d --build app`, `docker compose rm -sf tts-paradee`
(the `tts-models` volume can stay).

### RV-GS6 — Linux dictation core parity (GS-6) → laptop **L10** can start (2026-10-30)
- Built on the Mac (`dictate/linux/dictate_core.py`, `whisper-dictate`, `dictate.sh`, `worker/dictate-install.sh`):
  clean-up client (CLEANUP/STYLE/TIMEOUT, As spoken, Retry clean-up, paste as spoken on failure), client echo
  guard, Retry B with the current address/password, refused shortcuts (Mac rules adapted; read → default, write →
  refused; status `refused`), clipboard restore 1.0 s (1.5 s after a portal paste; never over a newer copy; never a
  password-manager entry), retry off the GTK main thread, installer keeps unknown shortcuts.json keys.
- Checks: test_whisper_dictate 484 OK, test_dictate.sh 175, shared vectors 27; QA PASS; code-reviewer committable ×2.
- **LAPTOP REQUIRED (L10):** deploy + KDE checks — the 58d pill states (As spoken / Set Up / Retry clean-up),
  real clipboard restore on Wayland and X11 (incl. the app owning the clipboard, portal paste), Retry with a changed
  password, `dictate.sh` on the desktop, a live local clean-up via LM Studio, run `worker/test_dictate_install.sh`
  natively (the 14 container failures should not appear). Then build the GTK screens per "For the laptop (30 Oct):
  GTK parity" (58c page, #62, #61b) + the 4 capture defects.
(The Mac adds `RV-<n>` entries here, newest first, format in `docs/plans/LAPTOP-GUIDE.md` section 5.)

### RV-1 — MW1 + MW2 → laptop L4 — **verified** (2026-10-30, commit <pending: fill in after QA + review + push>)
What: Wyoming listeners managed by the app (`/api/wyoming`), published by `deploy/compose.wyoming.yml`, History for
`keep_in_history`, Throughput exclusion. The Mac proved it with fakes (fake worker, `wyoming==1.10.2` client,
127.0.0.1 listeners in a test range); not yet against a live CUDA worker or a LAN client.
Deploy: add to the laptop `.env`: `COMPOSE_FILE=docker-compose.yml:deploy/compose.wyoming.yml` (keep
`WYOMING_BIND` unset = 127.0.0.1 for this check), then `docker compose up -d --build app`; worker: none.
Check: `bash qa/laptop/verify-mw2.sh <english-command.wav> <arabic-command.wav>` (+ `QA_PASSWORD=…` if the app has a
password). Expected: `PASS app port 9000 -> host 8010 unchanged`, `PASS wyoming ports published: 10`, two
`listening`, `info from the host` ×2, `info languages` `['en']` / `['ar']`, `transcript … chars>0`, `history
rows=2 done_with_audio_and_1_segment=2`, `throughput unchanged`, `logs: … leaked=0`, `RESULT PASS`. The script
removes its listeners and QA jobs.
Needs: deploy window (the app restarts once); the live CUDA worker up.
Rollback: remove the `COMPOSE_FILE` line from `.env`, `git checkout <previous sha>`, `docker compose up -d --build app`.

### RV-2 — MW3 network switch → laptop **L5** — DRAFT (2026-10-30, commit <pending: after QA + review + push>)
What: `GET/POST /api/wyoming/network`, `DELETE /api/wyoming/network/pending`, the helper actions `wyoming_network` /
`wyoming_network_check` and `worker/wyoming-network.sh` (Linux branch: `ip -4 -o addr show`, `ip -4 route show
default`, `ss -ltnH`). The Mac proved it with stubbed `ip`/`ifconfig`/`ss`/`lsof`/docker/curl and a scratch `.env`
only; the real interface list was read once on the Mac (en0 Wi-Fi + utun VPN, nothing written).
Deploy: `git pull`; **restart the host helper** (it must load the new action: `sh worker/host-helper.sh stop` then
`make up`, or restart its systemd user unit); `docker compose up -d --build app` (the switch itself never builds:
it recreates with `--no-build`). RV-1's `COMPOSE_FILE` line may stay — the first apply rewrites it into the
console's block.
Check: `bash qa/laptop/verify-mw3.sh [a ≥60 s recording from ~/Downloads]` (+ `QA_PASSWORD=…`; `LAN_BIND=…` to
pick another address than the recommended one). Expected: `host helper online`, `platform linux`, addresses with
`docker ≥1` and `Docker/VPN/link-local are greyed`, `exactly one recommended address`, four `refused: …` +
`refusals: app and .env untouched`, `dry run done` + `nothing written`, (with a recording) `refused while a job
runs`, `wait and apply: pending`, `pending dropped`, then `LAN apply done in N s` (~10–20 s), `state lan`, `range
bound on the LAN address only: 10/10`, `:9000 publish unchanged`, `container was recreated`, `other .env lines are
byte-identical`, `APP_BIND not written`, `.env is 600`, `last_applied`, `the same settings again: 200`, `Turn off
done`, `range on 127.0.0.1 only`, `state local`, then the trap's `restore: … byte-identical`, `RESULT PASS`.
The trap puts the original network state back (API apply, or the `.env` copy when the range was not published).
LAN client (owner, Pi): with a listener on the LAN bind and the Pi in its allowlist, `nc -vz 192.168.1.50 10310`
from the Pi, and the listener's Last requests shows the Pi's real address (L3 finding).
Needs: deploy window (the app restarts 2–3 times); no job running except the script's own; owner for the Pi.
Rollback: `cp .env.wyoming-backup .env` (the last apply's previous `.env`) or delete the console's block, then
`docker compose up -d --no-deps --no-build app`; `git checkout <previous sha>` + `docker compose up -d --build app`.


## Design requests

### DR-1 — LFM3-Audio should also speak English (owner-approved 2026-10-30) — **built on the Mac, API side** (30 Oct; awaiting QA + review; console form follow-up open) — laptop: RV-DR1
What: expose **`en_male`** and **`en_female`** on the LFM3-Audio row (the worker already accepts `voice: male|female` with
`lang: en|ar`, and measured English RTF 0.18–0.20 with clean output), and add a preset **"Speak EN (LFM3)"** on a free
port — `10314` is Paradee EN and `10316` is LFM3 AR, so suggest **`10315`** — so Home Assistant can pick per pipeline.
Also list the voices in the app's model row (`app/src/whisper_app/voices.py` / `tts` registry) and in the TTS card.
Why: the owner listened to the eight-voice comparison set (`~/lfm3-tts-out/voices/`: 4 Paradee + LFM3 EN male/female +
LFM3 AR male/female) and said **"Yes, yes approved for the voices. It's perfect"** — he may want LFM3 for English, not
only Paradee.
Trade-off to show in the UI: Paradee is ~15× faster and uses **0 VRAM**; LFM3 English costs **~3.3 GB** and competes with
Whisper/Parakeet on the 8 GB card.
Blocks: nothing on the laptop — RV-MT already proves both engines; this is an additive voice/preset change on the Mac side.


## Laptop fixes (Mac-owned files, announced first)
- **Laptop fix — BUG-7 (built 2026-10-30, uncommitted at the time of writing):** the owner asked for the transcription path to free an LM Studio chat model when the speech model does not fit ("HA does not has this unload model call … the smart gpu sharing should handle this as well", 30 Oct) and then authorised the laptop to make the fix ("if you can fix it then proceed with the fix"). The change is **additive**:
  - `gpu_share.py`: `prepare_speech(worker_id, model_id, task, audio_s)` + a pure `speech_need(health, model_id)` (the worker's own `models[].need_mb`, never a table); `plan(..., worker_frees_mb=)` so the Whisper the worker swaps out itself counts as room (it must not evict a chat model the swap alone made unnecessary); `snapshot(..., health=)` reuses the one `/health` read; the event gained `kind: text|speech` and a speech wording for `didnt-fit`. The plan's order is unchanged (our idle instances first, then `may_unload` ones, by instance id) and the text path is byte-identical.
  - `runner.py` (queued/chunked jobs) and `live.py` (a session opening on a worker) call it before the worker loads the model; `services.py` wires both. Nothing happens when the policy is off, `worker` is `none`, `may_unload` is empty, the model is resident or fits, the domain is not shared, or LM Studio's list fails (logged once).
  - **Third path — Wyoming STT (30 Oct, the owner's actual failing case):** `utterance.WhisperEngine` now makes the same decision (`task: "wyoming"`) after it picks the worker and before its one worker call; `services.py` passes the base in. Evidence it was missing: with `qwen3.8-4b` resident (5,442 MiB) a listener answered `vram_insufficient: need 2442, 2333 free` then `CUDA failed with error out of memory`, the app logged `wyoming done listener=… outcome=error chars=0` and HA said "speech-to-text failed"; the same listener worked right after a worker recreate freed the card. Same rules: bounded (a held domain lock = no decision), `may_unload` only, by `instance_id`, never answering/claimed, one `kind: speech` event, and a failing decision never fails the utterance. Tests in `test_wyoming_server.py` (4: frees + transcribes, no allowlist fails as today, a raising decision still transcribes, a held lock never delays it); without the wiring the first one answers `error` — the owner's symptom.
  - Tests: `app/tests/test_gpu_share_speech.py` (27, fakes only) + 4 Wyoming tests in `test_wyoming_server.py`; the whole `test_gpu_share*` + `test_wyoming_*` set green (**603 passed, 1 skipped**), and the app suite in Docker against the working tree **2680 passed, 41 skipped, 1 failed** (only the known `tests/test_mcp.py::test_document_instructions_and_save`, which fails identically on the baked image without this change). Mac: please review these five files in the next pull; nothing else in `app/` is touched.


### DR-2 — Ollama as a second upstream for the conversation proxy (owner, 30 Oct: "in future let's add ollama for llm proxy") — open (2026-10-30 17:55 +04, laptop)
What: the conversation proxy (`:10320`) forwards to **LM Studio** only today. Add **Ollama** as a selectable upstream — either per proxy or per Home Assistant backend (the proxy card already models three HA backends, #56n3), so HA's Local LLMs can be pointed at whichever local runtime the owner prefers.
Why: owner request; Ollama is the other local runtime on this class of machine, and some models only exist there. Design work is the Mac's (the card is #64 territory); the laptop can verify against a real Ollama once it exists here.
Notes for the design (not decisions): Ollama's list is `GET /api/tags` (and it answers the OpenAI-compatible `/v1/models` + `/v1/chat/completions` too); it has **no unload endpoint** — a model is released with `keep_alive: 0` on the request (or a `POST /api/generate` with `keep_alive`), which is a different shape from LM Studio's `models/unload` by `instance_id`; so GPU sharing needs a per-backend "free this model" call. A token is optional. The proxy's pass-through allowlist and the "never download/delete" rule must apply to Ollama identically.
Blocks: nothing on the laptop.


### DR-3 — one GPU pipeline: STT → LLM → TTS hand the card over (owner, 30 Oct) — open
Owner's description, verbatim: *"i send a voice, its being transcriped > the model response > the TTS runs >> i send a another voice >> the text model or the voice model (incase it was LFM3) unload > transcription model load etc"*.
What it needs, per step on an 8 GB card:
1. **STT** (Wyoming listener or dictation) needs ~2.4 GB (turbo) / 3.8 GB (large-v3) → must free the LLM's model **and** the LFM3 TTS child first.
2. **LLM answer** (HA Local LLMs through the proxy) needs ~5.4 GB for `qwen3.8-4b` → must free the STT model first, and must **release its own model when the answer ends** (or give LM Studio an idle `ttl`) — HA never unloads.
3. **TTS** (Paradee is CPU; LFM3 needs ~3.3 GB) → must free the LLM/STT first, and release after the reply instead of holding the card for 30 minutes.
Laptop side already done / in flight: the app frees LM Studio models on the transcription path and on the Wyoming listener path (BUG-7), and the worker is being changed to stop **its own** TTS child when a transcription does not fit and to recover from a lost CUDA context. **Mac side:** the proxy must (a) free speech before a chat, (b) unload the chat model when the answer completes (or pass a short `ttl`), and (c) expose that in the card copy. Without (b) the card sits at 7.8 GB after every answer and the worker's CUDA context can die (`cudaErrorInvalidDevice`), which no later unload repairs.
Blocks: the owner's "seamless" experience for HA voice + chat + Arabic TTS in one conversation.

## Bugs for the Mac

### BUG-7 — GPU sharing never frees LM Studio's model for a transcription — **RESOLVED: shipped with DR-3 (e1434ca), live proof 30 Oct 17:50/18:25 (see "BUG-7 live proof")**
Seen: with HA's chat model resident (`llama-server` 5,442 MiB) and the worker's own Whisper unloaded, `POST /v1/audio/transcriptions` (app `:8010`, `model=large-v3`) → **500** "not enough GPU memory … need 3844 MB, 2192 MB free"; the worker log shows it unloaded its own `large-v3-turbo` and then refused with **507**. The LM Studio model was **never touched**, even with `gpu_share_may_unload: ["qwen3.8-4b"]` set and `policy: always`, `domain.shared: true`.
Cause: GPU sharing (`gpu_share.prepare`) is wired to the **text-model / clean-up** path, not to transcription — so a transcription cannot free a chat model that HA loaded through the proxy.
Expected: a transcription whose speech model does not fit should unload an LM Studio model on `gpu_share_may_unload` first (the same decision the clean-up path already makes), then load.
Workaround applied on the laptop: unloaded the chat model by id (GPU 7,787 → 250 MiB) and the transcription answered 200 in 2.2 s. `may_unload` left as `["qwen3.8-4b"]` so the wiring works once it exists.
Blocks: the owner's "seamless" requirement — HA chat and dictation cannot both use the 8 GB card without manual unloading.
**Owner requirement (30 Oct):** *"HA does not has this unload model call the model keeps loaded in the vram; the smart gpu sharing should handle this as well"* — Home Assistant never unloads the chat model, so the app must free it itself when a transcription needs the card (and give it back afterwards).
**Acceptance test:** with an LM Studio chat model resident (5.4 GB) and no Whisper loaded, `POST /v1/audio/transcriptions` must **unload that model by instance id** (only if it is on `gpu_share_may_unload`), load the speech model, answer **200**, and leave both usable — no manual step, no 507/500. Coexistence is already proven for a small model: `home-3b-v3` (3,312 MiB) + Whisper large-v3 (3,890 MiB) = 7,321/8,188 MiB, transcription **200 in 1.5 s** and chat **200 in 0.27 s**, both resident.
**Fix (laptop, 30 Oct, uncommitted):** `gpu_share.prepare_speech` is called by the job runner before the worker loads the model (and by a Live session opening on a worker). It reads `/health` once, takes that model's own `need_mb`, counts the resident Whisper the worker swaps out itself, and only when the model still does not fit runs the LM Studio part of the plan (our idle instances, then `may_unload` ones, by `instance_id`; answering/claimed/recent ones kept), re-reads free VRAM and records one `task: transcription`, `kind: speech` event the Connections card shows. Nothing is decided when the policy is off, `worker` is `none`, `may_unload` is empty, the model is resident or fits, or LM Studio's list fails (logged once). Files: `gpu_share.py`, `runner.py`, `services.py`, `live.py`; tests `app/tests/test_gpu_share_speech.py` (22, fakes only). **Not verified live yet** — the owner runs the real LM Studio proof (the brief: do not deploy or restart).

### BUG-4 — the console never shows a worker-side TTS model download as "downloading" — **RESOLVED: fixed on the Mac, RV-MT re-run PASS on the laptop 30 Oct 10:45**
Seen: `POST /api/tts/models/lfm3-audio-2b-q8/download` → 202, then `GET /api/tts/models` for the next 84 s reports `state=absent` with `download.status=running` while `bytes` climbs (observed 1.60 GB, 2.09 GB); the download itself finished `done` at 2,417,083,104 / 2,417,083,104 B.
Cause (read from source): `app/src/whisper_app/voice_models.py` `row()` compares `dl.get("status") == "downloading"`, but the CUDA worker's own contract is `idle | running | done | failed | cancelled`. The app test's fake returns `"downloading"`, a value the worker never emits (test-double divergence).
Expected: `state=downloading` while the worker reports `running`.
Live state: still live, harmless (no console UI reads these rows yet).
Blocks: RV-MT's `lfm3 not present` line; `wait_present` treats `absent` as terminal.
### BUG-5 — `verify-mt.sh` creates its QA listeners with no allowlist, which the live LAN bind refuses — **RESOLVED: fixed on the Mac, RV-MT re-run PASS on the laptop 30 Oct 10:45**
Seen: with `WYOMING_BIND` set to the LAN address, the script's `QA MT EN`/`QA MT AR` listeners come back `state=error, reason=needs_allowlist` (the POST returns **201**, not 422), so nothing binds, the in-container TTS client gets `ECONNREFUSED` on 10318 and three further lines fail.
Expected: the script should add `allow: ["127.0.0.1"]` (or the host's own address) to the listeners it creates, and assert `state=listening`.
Live state: still live; the same listeners with `allow: ["127.0.0.1"]` pass every line.
Blocks: RV-MT as written when the app is LAN-bound (the owner's real configuration).
### BUG-6 — `verify-mt.sh`'s host-side `info` check dials `127.0.0.1` while the bind is the LAN address — **RESOLVED: fixed on the Mac, RV-MT re-run PASS on the laptop 30 Oct 10:45**
Seen: `FAIL info from the host on 10318 (WYOMING publish?)` + `Connection refused` — the range is published only on the LAN address, so host `127.0.0.1:<port>` has no listener.
Expected: use the value of `WYOMING_BIND` (the LAN address) when it is set, or skip with a clear SKIP.
Live state: still live.
Blocks: same stage.

### BUG-1 — translate pass-through runs before the English guard — **RESOLVED: laptop re-test PASS 30 Oct 08:55** (only the real-voice `شكرا` case unproven) (2026-10-30 01:05 +04, laptop)
Seen: Arabic clip (5.6 s) → `POST /v1/audio/translations` → 200, detected `en` p=1.00, 62 chars out, 0 Arabic-script chars (Latin transliteration); `audio_translate.translate_audio` short-circuits on `job["language"] == "en"` before `english_guard`.
Expected: a take whose source is not English must be translated (text model → Large-v3), or at least pass the guard before the "already English" return.
Live state: still live, harmless (nothing destructive) — but the translate chord can paste transliteration instead of English.
Blocks: the laptop's `Meta+Alt+T` acceptance for non-English speech.
Fix (Mac, 30 Oct, round 2 after QA-1/2/3): `en` is distrusted only on **positive evidence** of Arabic (`audio_translate.transliterated`: Arabizi words, `3`/`7` letters, `al-` prefixes outweighing English function words; or mostly Arabic script). Terse English ("Open Spotify") passes through as before. A distrusted take goes to the text model (an unchanged Latin echo = "already English"), and its Large-v3 backup runs with the source fixed to `ar` (the laptop showed Large-v3 auto-detects this clip as `en` too). QA-3: the backup's English is no longer lost to the filler filter on a short take, and an empty backup answer is 200 "", not 502. Tests: `app/tests/test_translate_laptop_bugs.py`, `app/tests/test_translate_laptop_bugs_qa.py`.
### BUG-2 — the translate text-model branch never serves while Whisper is resident — **RESOLVED: laptop re-test PASS 30 Oct 08:55** (2026-10-30 01:05 +04, laptop)
Seen: Arabic TTS samples → 200 via `translated by Whisper large-v3 (text model unavailable)`; LM Studio log `model_load_failed / Failed to initialize the context: failed to allocate buffer for kv cache` for `lfm3-1.7b-BF16` with the GPU at 3,939 MiB (worker Large-v3 from the same take). `unload_whisper: true` and `/api/textmodel` `ready: true`, but neither app nor worker log shows an eviction before the load.
Expected: the translate path should free Whisper (as #54 does for clean-ups) before asking LM Studio to load, or report the fallback with a reason rather than a silent "text model unavailable".
Live state: still live; every non-English take on this 8 GB card uses Large-v3.
Blocks: the designed "text model first" behaviour on the laptop.
Root cause (Mac, 30 Oct): GPU sharing decides only for a *shared* memory domain, and "shared" was inferred from the URLs alone (`gpu_share.same_machine`): a worker registered by its LAN name/IP next to LM Studio at `host.docker.internal` is "another machine — nothing to share", so `prepare_text` returned before any decision — no unload, no event, no log (matches "no eviction logged"). Fix (round 2): (1) the host helper writes `hostname` + IPv4 `addresses` to `host.json` and `domain_for` treats a worker on one of them as "same machine (this host's own address)" — clean-up and translate both; (2) a load refused **for memory** frees Whisper and retries once, remembering per domain whether that helped (helped → shared; didn't → never again until a settings change/restart); a non-memory refusal frees nothing; (3) the note names the reason without addresses: `text model couldn't load: <reason> — translated by Whisper large-v3`. Check on the laptop with `GET /api/gpu-share` → `domain.shared` / `why` (restart the host helper once so `host.json` gains the addresses). Also: the runner's "filtered N segment(s)" log line no longer contains segment text.
### BUG-3 (docs, not code) — the 409 code differs from the plan — fixed (2026-10-30): PARAKEET-PLAN + HANDOFF now name `409 model_not_installed`
Seen: `grep -rn large_v3_required` → no match; the real code is `model_not_installed` (body: "Translating into English needs large-v3 (large-v3-turbo can't translate), and it isn't downloaded on …").
Expected: HANDOFF/plan wording should name `model_not_installed`.
Blocks: nothing (documentation accuracy).
(The laptop adds `BUG-<n>` entries here, newest first, format in `docs/plans/LAPTOP-GUIDE.md` section 5. None yet.)

> **NEVER force-push (owner rule; incident 29 Oct ~19:50).** A laptop force-push that rewrote its own L1b commits to
> drop a `.pyc` erased the Mac's GPU-sharing commit (70fa2f2) from GitHub; the Mac restored it as 59a2219. To fix
> something already pushed, add a NEW commit (e.g. `git rm --cached` + commit). Always `git fetch` and rebase on
> origin/main before pushing; if a rewrite ever seems necessary, stop and ask the owner first.

## Side note — future: host the app on the Raspberry Pi 5 (owner, 29–30 Oct; discuss after all features are done)
Not planned or scheduled. Owner's future layout: **Pi 5** = the app (console, API, DB, recordings, Wyoming
listeners, Paradee TTS on CPU) next to Home Assistant; **laptop** = worker only (Whisper/Parakeet GPU, LM Studio);
**Mac** = dictation client pointing at the Pi. Points to settle then: (1) HA on the same host → allowlist needs a
"this machine" option; (2) LM Studio reached over the LAN (network serving on) instead of host.docker.internal;
(3) laptop off → STT down, TTS still up, console says so; (4) which data moves (Mac's or laptop's app); (5) DB and
recordings on the Pi's SSD, host helper Linux branch, arm64 image (the Mac builds arm64, so it can test it);
(6) dictation clients' APP_URL. Build everything now so it moves unchanged.

## Mac results

### 6 Nov — P6 cloud transcription and P11 S1b Parakeet on the Mac: DONE, live on the Mac, owner test next
**Commits:**
- `6de81de`: the Mac worker's Parakeet engine.
- `db45203`: the P6 backend + the app's Parakeet routing.
- `9ca4da8`: the P6 screens #67.

**Deployed:**
- App container `a1af2e74a371`, created 14:54 +04, healthy.
- The Mac worker restarted from HEAD; `/health` lists `parakeet-tdt-0.6b-v2`.
- Smoke: a 61 s Arabic clip in 2.4 s. The test job was deleted.

- **P6:**
  - `cloud_stt.py`: Groq turbo / large-v3; OpenAI whisper-1, gpt-4o(-mini)-transcribe.
  - Worker kind `cloud` + `provider`. A cloud worker is never the system default or a fallback.
  - `job_default_worker` applies to upload / record / link only.
  - Live, Wyoming, MCP, `/v1`, dictation, Parakeet and translate never go to the cloud.
  - Cost columns; `error_code`, `cloud_wait_until`, `cloud.last_ok_at`.
  - Run on This Mac is an atomic retry of a queued cloud job onto a local worker.
  - A piece cache means a resume is never billed twice.
  - Screens #67a1–67e, all 15 approved.
  - Plan: `docs/plans/CLOUD-PLAN.md`. Contract: `docs/API-CONTRACT.md` (cloud sections).
- **P11 S1b:**
  - `make setup-parakeet` installs a hashed, wheel-only add-on in `.worker-env/parakeet`.
  - Weights come from LM Studio's `mlx-community/parakeet-tdt-0.6b-v2`.
  - The row matches the CUDA one (`id` parakeet-tdt-0.6b-v2, `need_mb_long` 3300).
  - The app routes English to a Mac worker that lists the row, and fails closed without it. A stale list falls back per chunk.
  - Home Assistant shows "run make setup-parakeet" on the Mac.
- **QA:**
  - App suite: 3483 passed.
  - Worker suite: 114 OK.
  - Web: tsc clean, vitest 1529/1529 (run with `--maxWorkers=3`; the default parallelism is flaky under load in Docker).
  - End to end on an isolated app with fake Groq/OpenAI over real HTTPS, plus a second Mac worker copy: all PASS.
  - Code review: 4 rounds (backend), 2 (web), 2 (worker). No open Critical or Warning.
- **For LAPTOP-B:**
  - Pull and check the Linux console once:
    1. Workers → Add worker shows the cloud card.
    2. A cloud row is never offered under Home Assistant "Runs on" or GPU sharing.
    3. Parakeet on the CUDA worker is unchanged.
  - Note that `supports()` now also checks a CUDA worker's model list: a CUDA worker that doesn't list the Parakeet row no longer gets Parakeet.
  - One flaky test seen once: `test_wyoming_listeners_tts.py::test_api_test_engine_states_and_no_text_anywhere` (409 vs 200). It passes alone and in reruns.
- **Owner:**
  - Test the cloud screens and Parakeet English on the Mac.
  - Then add the real Groq/OpenAI keys and approve one ≤ 30 s real call per provider.

### Owner, 1 Nov — P8.1 order and the Mac pause
**P8.1 is built Linux-first:** LAPTOP-B builds each P8.1 item (shared app/API + the Linux GTK side) and writes its API
into `docs/API-CONTRACT.md` with a "Mac task" note; **the Mac starts its Swift side only after the Linux side is done**
and the owner says go. **The Mac session is paused after MI (Mac native worker half) until further notice.**

### MI on the Mac — **owner-tested 2 Nov: "done tested"** (This Mac shows per-model timers; Whisper unloads on time)

### MI — Mac native worker half (1 Nov)
`worker/worker.py` now implements "Idle unload per kind" (API-CONTRACT) with the CUDA worker's wire format (loads
`worker/cuda/idletimers.py` by path): `POST /config` per-kind keys + `"never"`, the transient `whisper_floor_min`,
legacy `idle_unload_min` alias, all-or-nothing `400 invalid_idle`, `tts_idle_unload_min` refused
(`not_on_this_worker`), saved to `~/Library/Application Support/Whisper ASR/worker/idle.json` (`WORKER_DATA_DIR`),
`500 idle_not_saved`; `/health` gains the `idle` block, so the console shows "This Mac" in `mode: "worker"`. Also: the
text model's idle clock now starts after a failed generation too; the idle unload re-checks under the busy lock.
Tests: `worker/test_worker_idle.py` (17 new); worker suite 81 OK (QA's tests included); app idle tests 161 passed
in Docker; QA no bugs; review no criticals. **To go live:** `make worker-stop && make worker-start`. The app no longer pushes `model_idle_unload_min` to
This Mac — it starts on 5 min (`.env`) until the owner picks a value. The console's text timer stays unavailable on
this Mac (`runtime_missing`) while mlx-lm isn't in `~/whisper-env`.

### P8 Mac — owner-verified complete (1 Nov)
Owner confirmed the console Dictation card (Ready · Right ⌥ hold-to-talk · ⌃⌥T → English · all three permissions ·
launch at login · 0.1.0 running) and the menu/pill/Settings/permissions (#5). With dictation, translate, clean-up and
the model picker verified 29–30 Oct, **P8 on the Mac is complete**. P8 closes once the **Linux dictation clean-up** is
checked once (LAPTOP-B or the owner), then P8.1 starts. **→ Owner, 2 Nov: "tested the dictation and clean up on the Linux app, working fine" — P8 COMPLETE on both platforms; P8.1 is next.** Note for LAPTOP-B: `web/src/test/lm-proxy-qa.test.tsx`
"rapid on/off …" is timing-flaky under the full suite (1/1444 on the Mac, passes 3/3 alone) — make it deterministic.

### ⏸ PAUSED 31 Oct (owner: token limit) — what is pending, in order. Resume here.
**Live + pushed today:** #65 voice-engine choice (Speak EN (LFM3) on), ports from 10200, LM Studio proxy card,
DR-1 LFM3 English voices, HA screens, network switch + proxy. Laptop: listeners on 10200/10201/10300/10302, all four
Wyoming services added in HA, DR-3 GPU handover + BUG-7/8 fixed.

**Owner's order (31 Oct: "finish the voice engine and unload when idle, then the Arabic thing") — now owned by
LAPTOP-B (see "Who works on what" → LAPTOP-B), except the Mac's native-worker half of item 1:**
1. **MI — Unload when idle per model (#64n–p, approved).** Backend was half-built when paused: the CUDA worker side
   (`worker/cuda/idletimers.py`, `server.py` POST /config per-kind timers, persistence, /health per kind, tests
   `worker/cuda/tests/test_idle_timers.py`) is **uncommitted in the Mac working tree** (copy: `qa/wip/`, git-ignored).
   Still to do: Mac native worker (`worker/worker.py`) timers; app API `GET/PUT /api/workers/{id}/idle`; check every
   LM Studio path (clean-up, translate, dictation, proxy) frees an idle LFM3 (DR-3 covers the proxy); then the
   frontend (#64n–p), QA, review, commit, deploy; laptop RV (worker --force-recreate, set timers).
2. **Arabic voice engine (owner, 31 Oct): NOT parked; skip LFM3-Omni and every LiquidAI/LFM3 model.** Research a
   clearly better Arabic engine → `docs/plans/ARABIC-TTS-EVAL.md` (candidates, license, CPU/GPU + VRAM on 8 GB, speed,
   Arabic quality evidence, diacritizer needs, how it plugs in, image growth) → shortlist 2–3 → laptop generates the
   same 10 Arabic sentences per engine → owner blind A/B vs LFM3. No download before the owner picks. (Research had
   just started when paused — nothing written yet.)
3. Review the laptop's **BUG-8** fix (chat model kept 5 s after an answer).
4. **Proxy refinements** handed over by the laptop (per-instance refcount, no-model bodies, option B).
5. **Serve as LM Studio**: expose `/api/v1/chat` and LM Studio's other endpoints through the proxy.
6. **P11 Parakeet routing + screens** (#64i–m, #57a–k approved).
7. Later: DR-2 Ollama upstream; a design for the network "fell back to only this machine" line (W3 of MU56).
8. Housekeeping: `design/whisper-ui/tools/qa-gs7-phone-overflow.cjs` (old, untracked) — commit or delete.

**Laptop — waiting:** RV-DR1 (`verify-dr1.sh`, expect `speak_en_lfm3 available=True`) on b33e9c5+; then the MI check
once it lands; then the Arabic shortlist samples; then Parakeet.

**Owner:** optional full HA chat test through the proxy (:10320); try choosing LFM3 for English in a listener;
later the Arabic blind listening test.

### Owner, 31 Oct — Arabic voice: not parked, LFM3-Omni skipped
"We won't park the Arabic for now till the Mac agent finds a better one; skip the LFM3-Omni." The Mac researches a
clearly better Arabic engine (no LiquidAI/LFM3 models) → `docs/plans/ARABIC-TTS-EVAL.md`; nothing is downloaded until
the owner picks from a shortlist + listening test.

### Owner — Home Assistant on our app (30 Oct, owner-verified)
- HA's existing Wyoming entries now point at the laptop app: speech-to-text (faster-whisper STT, Parakeetv2 entries)
  and Paradee EN TTS connect; **Speak AR (LFM3) on 10201 added by the owner — "now working fine"**. The old Pi
  Paradee stays for now (separate host, no port clash); the owner retires it later.

### DR-1 — LFM3 English voices + "Speak EN (LFM3)" preset + the no-download rule (2026-10-30, BUILT, API side, awaiting QA + review; not committed)
- **Voices:** `tts_lfm3.VOICES` + `VOICE_MAP` gain `en_female` (English default) / `en_male` → worker `female`/`male`
  with `lang: en` (the worker already accepts `voice male|female`, `lang en|ar`: `worker/cuda/ttsmodels.py`). Arabic
  voices unchanged; `ar_female` stays the engine default (`/v1/audio/speech` lfm3 without a voice is still Arabic).
  `REGISTRY` LFM3 `languages ("ar","en")`; `GET /api/tts/models` lists four voices with their own `languages`.
- **Per-language rule:** `tts.voices_for` / `language_default`. A TTS row's voice must speak its language (`bad_voice`
  otherwise); null → that language's default (`af_heart` / `en_female` / `ar_female`); a language change without a
  voice moves to the new default. `ENGINE_LANGUAGES["lfm3"] = ("ar","en")` (a new LFM3 row is still Arabic unless
  sent). Wyoming `info` lists only the listener's language's voices (so HA offers each port for one language); HA
  naming another language's voice falls back to the default (`voice_source: unknown`).
- **Preset:** `speak_en_lfm3` "Speak EN (LFM3)" :10315, en, lfm3, `en_female`, between Speak EN :10314 and Speak AR
  :10316; like all presets it only fills the form (nothing created, enabled or downloaded; allowlist rules on save).
  **QA-DR1-1 (fixed):** `ListenerStore` runs a one-time, idempotent migration when it opens: LFM3 rows with
  `language='en'` and no voice or an `ar_*` voice (stored by an older build with the column default) go back to `ar`,
  logged once with the count; `en_*` rows are untouched.
  **Gate lifted by #65** (30 Oct): was listed with `available: false, reason: "console_update_pending"` until the
  console form shipped; `wyoming_listeners.LFM3_EN_PRESET_READY = True` now lists it `available: true, reason: null`. A create with `engine: lfm3` + an `en_*` voice
  and no language becomes English.
- **Sample:** `/api/tts/sample` speaks the fixed sentence in the voice's language (`en_female` → English).
- **No download unless asked (owner rule):** locked by `app/tests/test_tts_no_auto_download.py` (startup, restart with
  listeners, models list, overview/presets, create/stop/start/disable/enable, Test, describe, synthesize, sample,
  `/v1/audio/speech` — watches `VoiceDownloader.start`, the fake HF and the worker's `tts_download`; proves the watch
  live with the explicit POST) and `worker/cuda/tests/test_tts_routes.py` `NoAutoDownloadTest` (startup, `/health`,
  `/api/system`, `/tts/models`, `/tts/load`, `/tts/unload`, `/tts/speak` en+ar). Mutation-checked: an injected
  download in startup, in `Lfm3Engine.state` or in `engines_state`, and in the worker's `/tts/load`, each fails them.
- **Tests:** new `app/tests/test_tts_dr1_lfm3_english.py` (22), `app/tests/test_tts_no_auto_download.py` (2), worker
  `NoAutoDownloadTest` + `EnglishVoicesTest` (2); updated `test_tts_lfm3.py`, `test_wyoming_listeners_tts.py`,
  `test_wyoming_api.py`, `test_voice_models.py`.
- **Docs:** API-CONTRACT (presets, validation, Wyoming voices, VoiceModelRow, sample, app mapping, new "No download
  unless asked"), README, `qa/laptop/verify-dr1.sh` (force-add: `qa/` is git-ignored) + RV-DR1.
- **Open — console form (frontend-dev, design-review first):** `WyomingForm.tsx` derives the TTS engine from the
  language (`en` → Paradee), so the new preset button / editing an English LFM3 listener would submit `engine:
  paradee` + `voice: en_female` → **422 bad_voice**; and an Arabic LFM3 form would now show all four voice cards
  (filter `vrow.voices` by `languages.includes(lang)`). Needs: engine from the seed/row, voices filtered by language,
  the engine subtitle ("English · the GPU worker") and the Paradee-vs-LFM3 trade-off line from DR-1 (Paradee ~15×
  faster, 0 VRAM; LFM3 ~3.3 GB). Not touched here (another session is editing `web/`). Until then the console
  should not be deployed with this change, or the preset should be hidden in the card.

### Owner tests — 30 Oct (Mac)
- **Passed:** GPU-sharing card with the #63 explanations; the #61 text-model picker in Whisper Dictate; the keychain
  prompt appeared once (Always Allow) and the console installer now runs without it.
- **TTS defaults confirmed:** Paradee for English, LFM3 for Arabic — **and** the owner wants to be able to choose LFM3
  for English too (= DR-1: `en_male`/`en_female` + "Speak EN (LFM3)" preset). DR-1 is next after the MW3+MP commit.
- **Home Assistant hookup:** the owner does it once the MU56 screens are committed and live — tell them then.
- **Idle unload per model, owner-set (owner request, 30 Oct) — MI stage, design C in p58 first.** Today the CUDA
  worker unloads Whisper after 5 min (settable via `/config`), its text model after 5 min and LFM3 after 30 min (env
  only). Make all three settable per worker in the console. **Gap to close in the same stage:** Smart GPU sharing frees
  Whisper (and the worker evicts an idle LFM3 for a transcription or its own text model), but nothing frees an idle
  LFM3 when **LM Studio** needs the room (proxy/clean-up). Add the idle TTS child as a Smart unload candidate (never
  mid-sentence) + tests.
  **Owner, 30 Oct:** keep LFM3's **30 min** default ("it makes sense"), settable; **Smart unload must free it** when
  something else needs the room.
- **Audio8-TTS-Realistic-0.6b — DROPPED (owner, 30 Oct)** after the architect's evaluation (`docs/plans/AUDIO8-PLAN.md`: 2.57 GB, weak
  Arabic on paper, no streaming, +~5 GB worker image). Don't reintroduce it.
- **No TTS model is ever downloaded by default (owner rule, 30 Oct)** — LFM3 included; only an explicit download
  starts one (true today). Lock it with a test in the DR-1 stage.
- **P12 Desktop app — parked (owner):** a note/separate phase only; recommended shape is the console in a native
  window inside the Mac and Linux apps (not native rebuilds). Revisit after P8.1, the laptop workers and Home Assistant.
- **P8.2 Linux mini app — GTK 4 + libadwaita (owner, 11 Nov; first filed as "P12", renamed 11 Nov — P12 stays the parked console desktop app; if built, its Linux side uses GTK 4 too):** after seeing the toolkit grid (GTK 3 / GTK 4 / Qt-Kirigami on KDE
  and GNOME) and the mini app old-vs-new, the owner chose GTK 4: "this looks way better than gtk3". Design (exploration, not
  committed): `design/whisper-ui/mockups/p12-gtk4-mini-app.html` + `-spec.md`, images `review-out/p12/mini-gtk4-*`. A port, not a
  rewrite (PyGObject; dictate_core/paste_portal/evdev reused). Needs: own StatusNotifierItem tray, gtk4-layer-shell pill
  (LD_PRELOAD spike on the laptop), GlobalShortcuts portal spike. Design approved as drawn (owner, 11 Nov); LAPTOP-B
  builds it after testing the Mac's pushes — see "LAPTOP-B: P8.2" at the top.

### MW3 — P10: Wyoming network switch, app side + helper action (2026-10-30, BUILT, API only, awaiting QA + review; not committed)
- **New:** `app/src/whisper_app/wyoming_network.py` (pure: validation, address view, state, `same_as_running`),
  `worker/wyoming-network.sh` (POSIX sh: `step preflight|save|restart|check`, `recover`, `interfaces`, `env-json`),
  `worker/test_wyoming_network.sh` (91 checks, run by `test_host_helper.sh`), `app/tests/test_wyoming_network.py`
  (67 after the fix round), `qa/laptop/verify-mw3.sh` (force-add: `qa/` is git-ignored).
- **Changed:** `host.py` (`NETWORK_ACTIONS`, steps/labels, `start_network`, `latest_network`, `last_applied_network`,
  pending + `start_pending_network` in `tick()`, `not_cancellable`, `code`/`params` on `GET /api/host/actions/{id}`
  and on network action views — the dictation card's shape is unchanged), `host_api.py` (error `code` when set),
  `wyoming_api.py` (the three routes), `worker/host-helper.sh` (both branches: allowlist, fixed-pattern
  validation, values as `WN_*` env, `params`/`code` in every status file, cancel of a running apply ignored,
  `detect` adds `interfaces[]` + `wyoming_env`, `recover` at start; `on_term` now also stops the start-up
  background detect, which shows as a second `host-helper.sh run` and made the launcher e2e/rehearsal checks flaky), `worker/test_host_helper.sh` (+29 checks, 140 in all, incl.
  label parity with `host.py`), `.gitignore` (`.env.wyoming-backup`; `.dockerignore`'s `**/.env.*` already covers
  it), `.env.example`, README, API-CONTRACT ("Network access (MW3)"), WYOMING-PLAN §3.5 note, LAPTOP-GUIDE (§2.6 +
  MW3 row).
- **Owner defaults (each easy to change):** (1) Turn off = `WYOMING_BIND=127.0.0.1` with the publish kept (no
  "unpublish"); (2) never `0.0.0.0`; (3) wait-and-apply waits for **running** jobs only (queued jobs survive the
  restart); (4) enabled listeners outside a new range → `409 listeners_outside_range` with their ids (no auto-move);
  (5) a Mac LAN apply is allowed, with `mac_peer_hidden`; (6) a saved address that disappeared → the helper falls
  back to 127.0.0.1 at its start (after a 20 s grace for DHCP) and recreates the app if its container exists;
  (7) the recreate is `up -d --no-deps --no-build --pull never app` (logged as such) — an image must already be built;
  (8) the proxy port 10320 is MP's (only kept out of the range here; `LM_PROXY_PORT` from `.env` is reserved too).
- **Small deviations:** helper reject code `bad_request` added for a malformed mode/bind (the list had none for it);
  no final `unhealthy` code — an unhealthy app is always rolled back (`rolled_back`/`rollback_failed`, cause in the
  message); `local` accepts an explicit `"bind": "127.0.0.1"` as well as none; `warnings` also has
  `addresses_unknown` (no helper / pre-MW3 helper); `GET` `addresses[].reason` is the kind word (`docker`/`vpn`/
  `link_local`). Also folded in MT's nits: Paradee force-remove whose delete fails → listeners restored + `500
  write_failed`; a non-JSON 200 from the companion's `/load` → `EngineError("error")`; `_pcm_stream` closes its
  generator on any error before audio; no new voice download while the previous task is in its post-download
  `/load` (`409 busy`) — `app/tests/test_tts_mt_nits.py` (5).
- **Fix round (2026-10-30, after QA + review):** (W1) temp files removed by a trap, stale ones at `recover`,
  `.gitignore` `.env.wn.*` + `.env.wyoming-backup*`; (W2) "jobs running" = `running` or `fetching` jobs or a
  document being generated; (W3) the queue starts no new job while an apply is queued/running (helper online);
  (W4) `409 env_differs_from_running` (app) / `env_differs_from_running` (helper) when `.env` differs from what
  the app runs; (W5) `recover` keeps an apply only when its ports are really published on the journalled bind,
  else restores the previous `.env` (no restart when the app still answers); the LM Studio proxy port is checked
  for a conflict and on the new bind, and reserved from `LM_PROXY_PORT` (no hard-coded 10320); non-unicast
  addresses are never listed; a waiting change re-checks listeners and shows `pending.blocked`; `fallback` marker;
  `docker-compose.override.yml` kept; no globbing, quoted `-f` list; symlinked `.env` refused (`env_symlink`);
  `wait` with a busy helper just waits. Tests: `test_wyoming_network.sh` 91, QA `test_wyoming_network_qa.sh` 36
  (31 in the Linux container: its real-compose cases need docker), `test_wyoming_network.py` 67, QA
  `test_wyoming_network_qa.py` 8; the launcher e2e counts only top-level helpers.
- **Delta review round (2026-10-30):** the queue hold is released after 5 min per apply (logged once) and the
  helper's `reap()` fails a status left "running" by a dead action process; every docker call has a timeout (30 s,
  recreate 300 s → rollback); "published" = the exact Wyoming port set (a smaller range on the same bind no longer
  passes `recover` case 1 or the `.env` check); `.env` without the override while the app publishes a range →
  `env_differs_from_running`; `recover` leaves the journal alone while Docker is down; a picked-not-yet-running job
  counts as running; `wait` + busy helper queues even with no job. **Final review:** the docker timeout runs the
  command in its own process group (perl `setpgrp`, else `setsid`): TERM the group, 5 s grace, KILL, exit 124, the
  ERROR line on stderr; the runner checks the hold once per tick and again right after `pool.pick` (an apply queued
  during the pick starts nothing); the hold limit is 1200 s (the script's worst case is ~900 s); `recover` changes
  nothing when `docker port` fails; `mark_failed` also fails the step left running. Tests:
  `test_wyoming_network.sh` 100, `test_host_helper.sh` 141, `test_wyoming_network.py` 71.
  **Laptop's hand-set `WYOMING_BIND=0.0.0.0` (live):** shown as state `lan` + `bind_all: true` + warning
  `all_addresses`; the helper treats the live 0.0.0.0 publish as matching (preflight passes) and `recover` never
  "falls back" from it; switching to one address or to local works; 0.0.0.0 is still never offered or accepted.
  Tests: shell 105, app 72.
- **Known limits:** a document generation or link import started *after* the jobs check is interrupted by the ~10 s
  recreate (queued jobs wait); macOS `lsof` sees only the owner's own listening sockets (a root daemon on a port is caught by
  Docker when it publishes, then rolled back); a running apply cannot be cancelled by design; on the Mac the
  LaunchAgent's PATH must contain `docker` (the same requirement as `start_gpu`).
- **LAPTOP REQUIRED:** RV-2 above (L5: the real interfaces, the live recreate, the Pi as a LAN client).

### G2-S1 — Mac dictation installer driven from the console (2026-10-30, BUILT; live helper restarted)
- `worker/dictate-install-mac.sh` (same CLI as Linux): enable / turn_off / uninstall / set_shortcuts / set_autostart /
  open / open_settings(pane); rebuild only when the source hash differs (TCC grants kept); never quits/launches the
  app except explicit actions; shortcuts.json merged (keeps foreign keys, single keys), status reports what the app
  really registers (JXA port of Chord.parse/refusals/59e); Launch at login LaunchAgent written, not loaded; signing
  pre-check + 60 s codesign deadline with an "Always Allow (not Allow)" message; GET /api/dictate gains build,
  launch_at_login, toolchain, permissions (incl. input_monitoring), cleanup; API darwin chord rules; action ids
  always sort newest-last (same-millisecond ULID bug fixed).
- Checks: make test 2196 passed; Mac installer 182/0 + QA 30/0; helper suites green (one known launcher-rehearsal
  timing flake under load); QA PASS; code-reviewer committable ×2.
- **Owner check needed:** one real Enable from the console — whether a keychain "codesign wants to use key" dialog
  appears (answer **Always Allow**).

### MP — P10: LM Studio conversation proxy :10320 (2026-10-30, BUILT, API only, awaiting QA + review; not committed)
- **New:** `app/src/whisper_app/lm_proxy.py` (allow table + `classify`, header/body filters, MCP strip, model
  rewrite, raw ASGI `LmProxy` with ring(20) + counters + shared httpx client, `ProxyServer` = uvicorn without signal
  handlers/lifespan/access log, `LmProxyManager` = settings, key, start/stop/apply, state, self-test),
  `lm_proxy_api.py` (`GET/PATCH /api/lm-proxy`, `POST /api/lm-proxy/key`, `POST /api/lm-proxy/test`),
  `app/tests/{lmstudio_fakes.py, test_lm_proxy_routes.py, test_lm_proxy_forward.py, test_lm_proxy_stream.py,
  test_lm_proxy_api.py, test_lm_proxy_privacy.py, test_lm_proxy_qa.py, test_lm_proxy_live.py}` (fake LM Studio only), `qa/laptop/verify-mp.sh` (force-add:
  `qa/` is git-ignored).
- **Changed:** `config.py` (`LM_PROXY_*`, bad → default + warning), `wyoming_listeners.py` (`NetConfig.proxy_port`
  replaces the hard-coded 10320 in the reserved list; public `check_allow`), `services.py` (`self.lm_proxy`, starts
  last / stops first, `lm_proxy_transport` seam), `main.py` (router, seam, LAN-bind warning when the proxy is on),
  `deploy/compose.wyoming.yml` (+ the proxy port line and `LM_PROXY_PORT` env; its test updated),
  `app/tests/conftest.py` (`LM_PROXY_*` in ENV_KEYS), `.env.example`, README, API-CONTRACT (new section + 56n4 line),
  WYOMING-PLAN §12 (Anthropic 'Messages' supported; the single Wording token).
- **Surface:** HA's measured pair (`GET /v1/models` = LM Studio's real list, `POST /v1/chat/completions` streamed +
  tool calls, retry-safe) plus `/v1/completions`, `/v1/responses`, `/v1/messages`, read-only `/api/v0|v1` model
  info; load/unload behind the switch; everything else 404. Key (`lmp_…`, sha256 + last 4 stored) on every request;
  allowlist like the listeners; the Wording LM Studio token only for its bound host; generation turns held "in
  flight" for GPU sharing; caller disconnect cancels LM Studio; one INFO line per request, no content.
- **Owner defaults (each easy to change):** (1) the upstream URL is read-only from System → Wording (no own
  address); (2) `/v1/embeddings` blocked (`lm_proxy.ROUTES`); (3) `GET /v1/responses/{id}` blocked; (4) "Always use"
  leaves `/v1/models` unchanged (only request bodies are rewritten); (5) limits 4 concurrent / 8 MiB / 120 s first
  byte (`LM_PROXY_*`); (6) a caller disconnect always cancels the LM Studio request.
- **Deviations from the design (small):** the stream reads `aiter_bytes` (decodes an encoding LM Studio might apply
  anyway, since `content-encoding` is never passed back) instead of `aiter_raw`; `Config(access_log=False)` would
  silence the main app's access log process-wide, so the proxy uses its own uvicorn protocol subclass with the access
  log off; httpx/httpcore log lines are dropped only inside proxy requests (context variable filter) because httpx
  logs every upstream URL at INFO; `/api/lm-proxy` key answers carry `Cache-Control: no-store`; extra PATCH code
  `unknown_field`.
- **Fix round (2026-10-30, after QA + review):** (W1) a mid-stream upstream break / idle / max timeout now
  **aborts** the response (no final chunk; uvicorn closes the connection, the caller sees an incomplete chunked body
  — httpx `RemoteProtocolError`; uvicorn logs its generic "ASGI callable returned without completing response."
  line) instead of ending it cleanly; (W2) the caller key is checked **before** the route, so a keyless caller gets
  401 on every path (no 404/405/`load_disabled`), is only counted + rate-logged and never enters the ring; keyed
  callers keep 404/405 + `Allow`; (QA-MP-1) the upstream client's cookie jar never stores (`_NoCookies` policy) and
  any `cookie` header is dropped after `build_request`; (QA-MP-2/3) bodies are strict JSON — NaN/±Infinity, a lone
  surrogate or non-UTF-8 → 400 `invalid_json` (never a 500, never forwarded); generation routes: a `model` present
  but not matching the id rule → 400 `invalid_json` (family-shaped; "Always use" replaces it first), a missing
  `model` is forwarded and counted in flight under `""`, a non-list non-null `tools` → 400; `update()` /
  `rotate_key()` are async and run under the manager lock; the self-test probe no longer bumps `upstream_errors`.
  New `app/tests/test_lm_proxy_live.py` runs the fake LM Studio and the proxy on real uvicorn servers (real httpcore:
  streaming, disconnect closes upstream, break aborts, no cookie replay, DEBUG filter).
- **Owner default (QA-MP-4, change if wanted):** a Wording Base URL with `user:pass@` has the userinfo **dropped**
  for the proxy's upstream calls (httpx would otherwise send it as Basic auth in place of the token / `lm-studio`
  header); the state carries the warning `upstream_has_credentials`. The app's other LM Studio clients are unchanged.
- **Nits round 2 (2026-10-30, not committed):** `parse_body` decodes strict UTF-8 itself (`json.loads(bytes)` would
  sniff UTF-16/32 and skip a BOM) — a BOM or UTF-16/32 body → 400 `invalid_json`; deeply nested JSON
  (`RecursionError`) → 400 `invalid_json` family-shaped, never a 500. Documented (no code change): only requests that
  **name a model** are protected from a Smart unload mid-answer — a model-less request is counted under `""`, which
  `gpu_share`'s instance-key check does not see (HA always sends a model); each mid-stream abort makes uvicorn log
  one content-free ERROR line (expected).
- **Open:** the card (#56n/56n3, `MU56`) is not built; "the Smart sharing is told" on load/unload relies on GPU
  sharing reading LM Studio's state live at each decision (no explicit refresh hook); `port_is_lmstudio` is checked
  when the proxy (re)starts — a Wording URL changed later to the proxy's port is caught at the next apply.
- **LAPTOP REQUIRED:** RV-MP below (L7: the laptop's LM Studio, HA backends by the owner).

### MT — text-to-speech, app side (2026-10-30, BUILT, awaiting QA + review; not committed)
- **What:** Wyoming TTS listeners (`Speak EN` Paradee, `Speak AR` LFM3-Audio) in the MW2 table, `/api/tts/*`
  (voice-model rows, download/cancel/remove with the in-use guard, sample), `/v1/audio/speech`, and the
  `tts-paradee` companion. Contract: docs/API-CONTRACT.md → "Text-to-speech". No UI (design #60 is approved; the
  UI is a later stage). Worker side (`/tts/*`, `worker_client` tts_* + `tts_lfm3.py`) is backend-dev B's.
- **New (app):** `tts.py` (engine Protocol, splitter, voice resolution, WAV, sample sentences), `wyoming_tts.py`
  (TtsListenerServer), `tts_paradee.py` (ParadeeEngine → companion), `voice_models.py` (pinned registry,
  downloader, rows/actions), `tts_api.py`. **Changed:** `wyoming_server.py` (BaseListenerServer extracted;
  `ListenerServer = SttListenerServer`), `wyoming.py` (`tts_info_data`, `error_data(kind="tts")`, codes
  `text_too_long` / `no_vram` / `engine_unavailable`), `utterance.py` (ENGINE_CODES), `wyoming_listeners.py` (tts
  validation: model from the engine, engine voices, lfm3 ⇒ ar; manager picks the server class; `engine_state`;
  TTS Test + test.wav), `wyoming_api.py`, `config.py`, `services.py`, `main.py`.
- **New (companion):** `tts/paradee/` (Dockerfile python:3.12-slim multi-stage, `runtime` + `test` targets,
  pinned deps, Paradee @ `aae3cc4…`, `en_core_web_sm-3.8.0` by URL + sha256; `server.py`; tests). Compose service
  `tts-paradee` (no ports, read-only, exec tmpfs /tmp, cap_drop ALL), volume `tts-models` (app rw at /tts-models,
  companion ro). `make test` also builds + runs the companion's tests.
- **Measured on the Mac (throwaway containers, internal network, nothing published):** the app's downloader fetched
  the pinned Paradee files from Hugging Face in 3.7 s and both sha256 matched; companion autoload + G2P warm
  ~1.6 s; the sample sentence ~50 ms per voice for ~4.6 s of audio; 1,679 chars → 5 parts, first audio 197 ms,
  102.5 s of audio in 963 ms; chunks ≤ 4096; the companion log had 0 text lines. Image `tts-paradee` 877,518,343
  bytes (`docker image inspect`; site-packages 403 MB).
- **Owner defaults (each easy to change):** (1) Paradee in an always-on companion `tts-paradee` (compose service;
  `TTS_PARADEE_URL`); (2) the Arabic sample sentence `tts.SAMPLE["ar"]`; (3) `/v1/audio/speech` ships
  (`tts_api.build_speech_routers`, drop the include in `main.py` to remove); (4) refuse > 5000 chars
  (`TTS_MAX_CHARS`); (5) force-remove stops the model's listeners and leaves them disabled
  (`VoiceModels.delete`); (6) no port 10200 — Speak EN :10314 / Speak AR :10316 (`wyoming_listeners.PRESETS`;
  10200/10201 stay reserved); (7) the HA copy text says to replace the Pi's Paradee entry (UI stage, #60a); (8) TTS
  never evicts LM Studio (`tts_lfm3`: a 507 is `no_vram` at once, no GpuShare retry).
- **Changed MW2 tests (intended behaviour change, 3 assertions):** a tts row's `model` is now the engine's
  (`test_create_tts_row_defaults_dictionary_off`), the tts presets are `available` and a tts listener binds
  (`test_overview_when_empty`, `test_self_test_409s`).
- **LAPTOP REQUIRED:** RV-MT below (Paradee on the laptop's CPU, LFM3 through the CUDA worker, HA Pi as a real
  client).
- **Fix round (2026-10-30, review W1–W6 / N1–N8 + QA-MT-1/2; not committed):** Wyoming TTS closes the connection
  after `error{code}` with no audio sent (HA may wait for EOF); first-byte wait `TTS_FIRST_BYTE_SEC` (75 s) for a
  request's first part (LFM3 asks the worker for it only while its `tts` block is not `loaded`), 20 s between
  blocks, listener Test = first-byte + 15 s; LFM3 cancel with nothing running → 409 `not_downloading`; WAV answers
  (`/v1/audio/speech`, sample) stop between parts when the client has gone (499); the companion's synthesis queue
  gives up after 20 s (`503 busy` → engine `busy`) or when the client left; downloader never sticks in
  `downloading` on an unexpected error; companion pins = `tts/paradee/requirements.lock` (`pip freeze` of the image,
  `--require-hashes --no-deps`; Paradee git + en_core_web_sm installed separately); lone surrogate → 400
  `invalid_input`; `downloading` covers only the transfer (POST during the post-verify `/load` → 200 present); the
  companion skips a `/load` of the same files (`reused`); force-remove refused by the worker re-enables the
  listeners; LFM3 "already installed" → 200; >40 parts → `text_too_long` (never cut); `X-Sample-Rate` ≠ 24000 →
  `error`; nested streams closed with `aclosing`; compose limits `mem_limit 1536m`, `cpus 4`, `pids_limit 256`
  (measured: 673 MiB peak with 350-char parts ×2, 790 MiB at the 2000-char maximum ×2, 31 pids). Runtime image
  877,522,241 bytes. Tests: `app/tests/test_tts_mt_fixes.py`, QA-MT-1/2 xfails removed, companion +5 tests.
  **RV-MT:** measure the real cold LFM3 first-byte time on the laptop (should be < 75 s).
- **Companion optional (2026-10-30, coordinator; not committed):** `tts-paradee` is in the compose profile `tts`
  and the app's `depends_on` is `required: false`. Measured in a throwaway compose project (Compose v5.6.1):
  `required: false` alone does **not** help — Compose still builds a missing dependency and `up app` exits 1 when
  that build fails or the image is absent with `--no-build`; with the profile, `up -d [--build|--no-build] app`
  starts the app alone (rc 0). `make up` = app first (`UP_APP`), then `UP_TTS` (`docker compose --profile tts up
  -d --build tts-paradee`, also `make tts-up`) whose failure is only a note; `make down`/`status` include
  `--profile tts`. **Redeploy:** `docker compose up -d --build app` no longer touches the companion — after a
  `tts/paradee/` change run `make tts-up`. *(Corrected 2026-10-30, MW3 session: on the Mac the companion image
  `whisper-asr-tts-paradee:latest` and the `whisper-asr_tts-models` volume exist, and the container
  `whisper-asr-tts-paradee-1` was up and healthy when checked; on a machine without them the first `make up` /
  `make tts-up` builds it.)* Tests: `worker/test_setup.py` `ComposeTtsCompanionTests` (config only, host stdlib
  Python) + `UP_TTS=true` in the `make up` test; `test_absent_companion_is_offline_with_a_real_client`.

### MW2 — P10 S2: Wyoming listeners managed by the app (2026-10-30, BUILT, awaiting QA + review; not committed)
- **New:** `app/src/whisper_app/wyoming_listeners.py` (ListenerStore + validation codes, WyomingManager: one lock,
  shared connection budget, per-listener ring/counters that survive restarts, refuse rule, gateway trust only on a
  loopback bind, self-test), `wyoming_api.py` (`/api/wyoming`, CRUD + start/stop/test, `check_origin`),
  `deploy/compose.wyoming.yml`, `qa/laptop/verify-mw2.sh` (force-add: `qa/` is git-ignored).
- **Changed:** `wyoming_server.py` (type/voice on ListenerConfig, `extra_allowed`, `max_conn_sec` lifetime +
  `closed_lifetime`, ring emits `heard` + `chars`), `config.py` (WYOMING_* + APP_HOST_PORT + WYOMING_PUBLISHED, bad
  numbers fall back), `db.py` (`wyoming_listeners` table), `jobs.py` (`create_finished`, Throughput excludes
  `source='homeassistant'`), `services.py` (WhisperEngine + store + manager; Wyoming starts last, stops first;
  `store_utterance_job` History hook), `main.py` (router + LAN-bind startup warning), `app/Dockerfile` (EXPOSE the
  default range; copies the override for its test), `.env.example`, README, API-CONTRACT.
- **No UI.** TTS rows are stored/validated but never bind (`engine_unavailable`) until MT; presets Speak EN :10314,
  Speak AR :10316 report `available: false`.
- **Open (owner / MW3):** measured by QA on Docker Desktop 29.9.2: with the loopback publish, the Mac's own host
  clients (`127.0.0.1:<port>`) and `host.docker.internal` callers arrive as the container's default gateway and
  ARE allowed by the gateway-trust rule; a container on the same bridge dialling the app's IP directly is denied.
  With a LAN bind on a Mac, Home Assistant would also arrive as the gateway, so a per-IP allowlist cannot admit it
  (only `allow_any` would: the `mac_peer_hidden` caveat). Serve HA from Linux (L4), where real peers are seen.
- **Fix round (2026-10-30, after QA + review):** the override now also passes `WYOMING_BIND` / `WYOMING_PORTS` and
  `WYOMING_PUBLISHED=1` to the container (`published` no longer parses `COMPOSE_FILE`) and covers `app-dev`; an
  invalid `WYOMING_PORTS` shows `bad_port_range`; unknown platform = `peer_visible: false` + `peer_unknown`; PATCH
  ignores nulls like POST; History hook honours Clear all history and leaves no WAV on cancel; counters no longer
  dip during a restart; `[::1]` bind no longer warns; `verify-mw2.sh` cleans QA jobs in its trap and checks
  Throughput robustly.
- LAPTOP L4 waits for RV-1 (draft above) once QA + review pass and the commit is pushed.

### Mac reply to the laptop's L12 probe + GTK captures (2026-10-30)
- **L12 single-key options on this laptop** (from the probe, per #62): **Right Ctrl (default)**, **Right Alt**;
  **Right Super hidden** (Plasma's launcher owns lone Meta) unless the owner rebinds it; **Fn hidden** (the kernel
  never sees it on the physical keyboard); Right Shift / Menu not offered (not in the approved list). Ignore the
  virtual `RustDesk UInput Keyboard` node, as the app already does. `single-keys.json` gets RightCtrl (Linux).
- **Add to L10** the 4 defects found while capturing: tray glyph must use the theme's symbolic colour (invisible on
  the dark panel); light-mode pill stop glyph colour hard-coded; light-mode "Stop after silence" switch contrast;
  document that a hand-started whisper-dictate (not via its unit) waits for the portal grant.
- **BUG-1/BUG-2/BUG-3 (translate):** fixed on the Mac (fakes only, uncommitted at time of writing); a "Ready for laptop verification" entry follows once committed and pushed.

### #59 — Mac single-key dictation shortcut (2026-10-30, BUILT + installed, **OWNER-VERIFIED** 30 Oct: Right ⌥ as Hold to talk)
- ▾ menu: Right ⌘ (recommended) / Fn 🌐 / Right ⌥ / Use Default; listen-only CGEventTap only while a single key is set;
  Hold = held alone 0.25 s → mic starts (owner: combos never open the mic); Press = clean tap; combos/clicks never
  trigger; Input Monitoring row/chip/Permissions (polled; revoke → tap rebuilt on re-grant); Fn 🌐 setting warning;
  Translate same-key refusal; sleep/lock/session switch reset; choosing a first single key in Press switches to Hold.
- Storage: shortcuts.json `chords.dictate = "RightMeta"` (vectors `dictate/testdata/single-keys.json`; Linux = L12).
- Checks: make dictate-test core 253 / devices 175 / UI 155, self-test 91; QA PASS (48 tests); code-reviewer OK ×2.

### MW1 — P10 S1: Wyoming protocol core + Whisper engine (2026-10-30, BUILT, not wired into the app yet)
- `app/src/whisper_app/{wyoming.py, utterance.py, wyoming_server.py}`: capped framing (header/data/payload, refused
  without allocating), allowlist deny = zero bytes, 30 s stream cut, 8–48 kHz/stereo → 16 kHz mono, silence gate,
  live-gate with bounded wait, per-peer deny log limiter, no temp-file leaks, no transcript text in logs.
- Checks: make test 1568 passed / 1 skipped; QA PASS (real 62 s recording end to end at 16/48 kHz; 128/128 Wyoming tests
  ×3); code-reviewer clean. `wyoming==1.10.2` added to test deps only.
- Next (Mac): MW2 (listeners/API/publish/History, one listener table stt|tts), then MT (Paradee EN + LFM3 AR TTS).
  LAPTOP L4 (live listeners) waits for MW2.

### For the laptop (30 Oct): GTK parity — what to build, in order (owner rule: Linux gets every Mac dictation feature)
Source of truth: `docs/plans/DICTATION-PARITY.md` (verified gap table) + approved designs. **Before building, capture real
CURRENT screenshots** of the GTK Shortcuts, Recording, Connection, Paste pages, the tray and the pill (owner, #62).
1. **Wait for GS-6** (the Mac is writing the Linux core in `dictate_core.py`: clean-up, Retry B, echo guard, refused
   shortcuts, clipboard restore, installer shortcuts.json merge) — it will be posted as "Ready for laptop verification".
2. **L10 — GTK wiring** (after GS-6): the approved 58c/58d Clean up page + pill states; **#62** 62f Restore clipboard
   switch → 62e Launch at login (Connection page, Startup group) → 62d Microphone picker → 62b pill Retry offer + hover
   × cancel → 62a tray menu parity (header status, Stop/Cancel/Paste as Spoken, real Translate, last transcript, Retry
   Last Take, Shortcut Mode submenu synced with Settings, Open Whisper ASR); **61b** text-model picker as a MenuButton +
   Popover (not a ComboBox). Specs: `design/whisper-ui/mockups/p62-gtk-parity.{md,html}`, `p61-textmodel-picker-gtk.html`,
   `p58-*`. New ▾ buttons 32 px.
3. **L12 — single key** (after L10): step 1 key probe now; then 62c — ▾ menu with Right Ctrl (default), Right Alt,
   Right Super, Fn only if the kernel sees it; refusal messages; input-group access row. Vectors:
   `dictate/testdata/single-keys.json` (add RightCtrl; Fn refused gracefully when not seen).
Verify on KDE: dbusmenu key column, live timer in an open tray menu, Right Super vs the launcher, Fn on this keyboard.

### Translate into English — text model first, Large-v3 backup (2026-10-30, LIVE on the Mac, **OWNER-VERIFIED** 30 Oct)
- `/v1/audio/translations` (dictation translate key, Mac + Linux, clients unchanged): transcribe → English passes through → Wording text model (never cloud, D3) with a length-scaled deadline (30 s + 0.05 s/char, max 90 s) and guards → Whisper Large-v3 backup (hidden child job, runs next) → 409 `model_not_installed` if Large-v3 missing. One History row per take (English + `source_text`); Turbo never translates.
- Checks: make test 1513 passed; qa-engineer PASS (E2E on an isolated instance with real recordings; 4 bugs fixed); code-reviewer committable ×2. Follow-ups queued: retention sweep vs held audio, auto clean-up on the source transcript, restart orphan, docs wording.
- **LAPTOP REQUIRED:** redeploy the laptop app after pulling (`docker compose up -d --build app`), then Meta+Alt+T on Arabic speech pastes English.

### GS-5 — Mac dictation clean-up client (2026-10-30, BUILT + installed, **OWNER-VERIFIED** 30 Oct: clean-up, As spoken, Standard style)
- Installed `Whisper Dictate.app` 0.1.0 (202610291951), same designated requirement.
- dictate.conf `CLEANUP` (off/on/translate-only), `CLEANUP_STYLE`, `CLEANUP_TIMEOUT_SEC` (shared vectors
  `dictate/testdata/cleanup.json` — GS-6 must mirror them on Linux); pill "Cleaning up…", "As spoken", paste as
  spoken on failure, Retry clean-up (copy only, cancelled by a new press), client echo guard; Settings → Clean up
  wired (text model + GPU sharing read/write); owner bugs fixed: stale Shortcut mode, overflowing segmented control.
- Checks: make dictate-test core 207 / devices 121 / UI 103, self-test 91, install 22+14, build 9, vectors 13;
  qa-engineer PASS (31 tests added); code-reviewer committable ×3. Open (goes into #59 round): two quick GPU-sharing
  clicks can apply replies out of order; Tab-focus check on SegmentedChoice.

### For the laptop (29 Oct, 23:59 +04): L12 single-key shortcut, L1c LFM3 spike, translate redeploy coming
- **L12 (new, owner):** single-key dictation shortcut on Linux (lone Right Ctrl/Alt/Super, Fn if the kernel sees it).
  **Start step 1 now** (read-only key probe on the real laptop); build after the #59 mockup is approved. Full steps:
  `docs/plans/LAPTOP-GUIDE.md` → L12.
- **L1c:** LFM3-Audio on llama.cpp (full precision only) — ready, needs a GPU window from the owner.
- **Coming:** a server change for translate (text model first, Large-v3 backup) is in QA on the Mac; when it is
  pushed, redeploy the laptop app (`docker compose up -d --build app`) and verify ⌃⌥T / Meta+Alt+T pastes English.

### G1-S3 — Mac windows: menu, pill, Settings, first-run permissions (2026-10-29 23:00 +04, BUILT + installed, owner screen test pending)
- Installed `~/Applications/Whisper Dictate.app` 0.1.0 (202610291850), same designated requirement (TCC grants kept).
- Four fix rounds after review + QA: pill hover can't stick (PillModel), a mic/device change restarts capture into
  the same take (capture epoch, 3-restart cap, the pill names the mic actually used), Settings keeps outside edits and
  never overwrites an unreadable or deleted dictate.conf, ⌘/⌘⇧/⇧+key shortcuts refused (also from shortcuts.json),
  shortcuts.json keeps keys it doesn't own, Retry (owner B2: the "Settings changed — Retry the last take?" pill offer +
  "Retry Last Take" menu item), "esc" label, Launch at login off state.
- Checks: `make dictate-test` core 151 / devices 118 / UI 80, self-test 91, install 22+14, build 9, Linux vectors 13;
  helper suites green; qa-engineer PASS (2 passes), code-reviewer committable (3 passes).
- Open, minor (goes into GS-5): after an unreadable dictate.conf is fixed in an editor, a field's "Fix dictate.conf
  first" hint stays until that field is saved again.
- Next (Mac): GS-5 Mac clean-up client → GS-7 GPU-sharing card + 56n4 token → G2-S1 installer → G2-S2 Dictation card.

### G1-S4 — PASSED, OWNER-TESTED (29 Oct 18:30) — the real Mac app replaces the spike
`make dictate` / `make dictate-install` → `~/Applications/Whisper Dictate.app` (0.1.0), signed with the local identity —
same designated requirement as the spike, so Microphone + Accessibility carried over with no prompt. Single instance,
safe install (verify before swap, lock, rollback). Real-device bug found by the owner's first take: the mic tap failed
(-10868, stale format after a device switch) → fixed (no switch for the default mic, tap with the node's live format,
lazy converter, classic-tap fallback) and verified with the new `--record-test` on the real Poly mic before the swap.
**Owner verified:** dictate + paste, hold, esc cancel, translate, menu, single instance, one Spotlight entry (the build
copies are unregistered from LaunchServices and excluded from Spotlight; the spike stays in `dictate/mac/build.noindex/` as
rollback: `open dictate/mac/build.noindex/"Whisper Dictate.app"`). Next: G1-S3 windows (menu, pill, Settings, permissions).

### G1-S2 — PASSED (29 Oct) — Mac device layer (`dictate/mac/Sources/DictateDevices`)
Real recorder (16 kHz mono, picker + fallback, virtual inputs hidden, multichannel downmix), paster (⌘V + clipboard
restore, copy-only without Accessibility, never loses the clipboard), Carbon hot keys (press/hold, per-chord
re-registration, esc only while listening), permission probe without prompts + `permissions.json`
`{accessibility, at, microphone, pid, post_event, restart_needed}` (0600; the console card / helper reads this), config
watcher, 4 MB reply cap, **Retry uses the current APP_URL/PASSWORD (owner option B)**. `make dictate-test`: core 137,
devices 63, self-test 74, Linux vectors 13. QA + 2 review rounds OK. Next: G1-S4 packaging.

### G1-S1 — PASSED (29 Oct) — Mac dictation core (`dictate/mac/Sources/DictateCore`)
Swift 6 core: shared `dictate.conf` (Linux-only keys and comments kept byte for byte), chords (⌃⌥D / ⌃⌥T), take state
machine, API client with cached vocabulary, typed errors with Linux wording. `make dictate-test`: 117 Swift tests +
13 Linux vector tests. **For the laptop:** shared test vectors now live in `dictate/testdata/`, checked on both sides;
one NEW file in your area, `dictate/linux/test_shared_vectors.py` (no existing Linux file changed) — if you change the
Linux config or chord parser, run it (`make dictate-test`, or the file alone in Docker) so the two apps don't drift.

### G2-S0 + G2-S0b — PASSED (29 Oct 15:54 +04) — helper autostart on macOS
The host helper now starts at login through a LaunchAgent (`local.whisper-asr.helper`) that runs a tiny signed launcher,
`~/Applications/Whisper ASR Helper.app` (bundle id `local.whisper-asr.helper-launcher`, signed with the local
"Whisper Dictate Local" identity so the Documents grant survives rebuilds). Needed because launchd cannot run a
script under ~/Documents directly (TCC, EX_CONFIG). Live: owner clicked Allow; one helper (child of the launcher),
pidfile = lock, app sees it online. Tests: launcher 27, rehearsal 56, installer 93 (Docker 90), e2e 42 (41),
host-helper 94, make test 1194. `worker/host-helper.sh` is pushed. (Superseded 29 Oct evening: the `wyoming_network` helper action is now **Mac-built**, `MW3`; the laptop only verifies it.) Linux paths unchanged. Rollback:
`sh scripts/install-helper-service.sh --remove && sh worker/host-helper.sh start`.

- **LAPTOP SESSION: START WITH `docs/plans/LAPTOP-GUIDE.md` (owner, 29 Oct; re-split the same evening).** Your work is
  only what needs the laptop, in this order: **L1** Parakeet spike → **L1b** LFM3-Audio spike → **L3** Wyoming spike
  (real LAN peer IP, free ports, swap cost, HA plugin endpoints) → **L2** CUDA Parakeet engine (`worker/cuda/`, image
  build + recreate). After that, **L4–L10 are short verification stages** of Mac-built features, each started by a
  `## Ready for laptop verification` entry from the Mac (pull → deploy → run its check script → results block), with
  **L10** also wiring the GTK Settings/tray for the dictation clean-up toggle and doing the desktop checks; **L11** is
  the E2E + HA cut-over with the owner. The P10 build (Wyoming core, listeners, Smart, proxy, network switch, helper
  action, Connections card, 56m merge), the #57 screens, Parakeet/LFM3 routing and the Linux `dictate_core.py` logic
  are **Mac-built** now. **Stop any local L4+ build work and don't push it.** Never rewrite Mac-built code: file a
  `## Bugs for the Mac` entry (or an announced, laptop-specific small fix). All mockups are designed on the Mac; a gap
  → `## Design requests`. Roles, rules, LOCKs, sanitize, results block and handshake are in the guide. The details
  below stay as reference for L1–L3.
- **For the laptop (Linux) session — next tasks, owner-assigned 29 Oct (start when the owner says so; L1, L1b, L3, L2
  per the guide):**
  1. **P11 Parakeet v2 — S0-L spike, then S1a CUDA engine.** Plan: `docs/plans/PARAKEET-PLAN.md` (owner approved all 16
     decisions, section 10). S0-L (S): a throwaway image `FROM whisper-asr-api:local` + `onnx-asr==0.12.0` +
     `onnxruntime-gpu`, **build only**, run as `docker run --rm --gpus all --name parakeet-spike` with **no published
     port** and its own scratch model dir, **only while the live worker is idle** — never `docker compose up` in
     `worker/cuda/` for it. Measure: the ORT CUDA major (`NEEDED` sonames vs the cu12 wheels; we want CUDA 12 on the
     base's cuBLAS 12.9 / cuDNN 9), missing libs, image size delta (today 6.12 GB), fp32 CUDA VRAM peak alone and next
     to a resident Large-v3, int8 CPU vs fp32 CUDA latency on 3/5/10 s English clips and ×realtime on a 15-min chunk
     with VAD, the Silero VAD repo id. Decision 4 rule: **CPU int8** if ≤ 500 ms per 5 s clip and ≥ 15× on the chunk,
     else GPU fp32. Record the numbers here. S1a (M): plan section 6 file list (`worker/cuda/parakeet.py` new,
     `models.py`, `modelcache.py`, `server.py` with its own CPU-Parakeet lock and strict Arabic/translate 400s,
     `downloader.py`, `Dockerfile.api`, `docker-compose.yaml` `PARAKEET_PROVIDER`, `tests/test_parakeet.py`), then
     rebuild + `--force-recreate` the real worker and one live `/v1` call. Pipeline: backend-dev → qa-engineer →
     code-reviewer. The Mac half (S0-M) already passed: parakeet-mlx 0.5.3, 5 s clip 48 ms, 60 s 0.39 s, 10-min file
     4.3 s, 1.2 GB resident — the Mac session owns S1b.
  2. **P10 Wyoming / Home Assistant — S0a spike** (`docs/plans/WYOMING-PLAN.md`, all decisions approved; section 12 also has
     the owner's additions: per-listener **"Share the GPU with LM Studio" = Smart by default**, and an optional small
     **LM Studio conversation proxy** with its own port/key and a model choice). S0a: HA-compatible describe/info + one
     transcript on two ports (10310/10312 during the migration), check that the caller address of the Pi arrives as
     itself (not a Docker gateway), and the published range. **Owner tested (29 Oct): Large-v3 and qwen3.8-4b do NOT
     fit together on the 8 GB card**, so Smart will swap on every Arabic command (English on CPU Parakeet never
     swaps) — measure the swap cost (unload + reload seconds both ways) in S0a; this makes the proxy's pre-loading worth
     building. S0b (LFM3-Audio through LM Studio): **owner, 29 Oct: YES, in parallel with Parakeet** (guide stage L1b;
     the LFM3 engine itself is Mac-built, verified on the laptop in L8). #56 and #57 are approved; **the Mac builds all
     UI** — the laptop builds none.
  The Mac session builds the P8 Mac app and all P10/P11 app-side and web code — stay out of those files (guide 2.6).
- Sync through the private GitHub repo: pull before starting, and don't edit an area the other session owns.

## Public GitHub repo (2026-10-22)
Pushed to `git@github.com:MohamedElsiddig/whisper-asr.git` (**private repo**, owner confirmed; `design/` is kept for other Claude sessions): **one sanitized commit** (50f6dd5) from a separate copy, with a README, no skill copy, no reference screenshots, and the noreply author. **Never push this repo directly.** Follow `.private/PUBLISH.md` (git-ignored) for every publish.

## Standing rule: README follows the features (owner, 2026-10-22)
Every phase that adds or changes a user-facing feature, a requirement or a setup step updates `README.md` (features, requirements, quick start, status). Examples: P7 NVIDIA/Linux CUDA worker, P6 Groq/OpenAI, P3.7 model choice and `make setup-worker`, P4/P5. Every GitHub publish includes the current README.

## Standing rule: document prompts follow the features (owner, 2026-10-22)
Every phase that changes the transcript's content updates the **default** document prompts, and the owner approves the wording diff.
- **P3.5:** `[MARK mm:ss]` lines are highlighted in notes and become action items or decisions when they read like one.
- **P4:** the You/Others rule becomes per-speaker (Speaker N or the owner-given name, never an invented name).
- **P5:** meeting title, date, attendees and platform speaker names; named owners; silent attendees noted.
- **P6:** label time ranges approximate when the engine gave chunk-level timestamps.

If the owner edited a prompt, keep their version and show "new default available" (diff + "Use new default"). The locked suffix (output format and templates) never changes without approval. Regenerate `docs/DOCUMENT-PROMPTS.md` after each change.

## Phase order (owner, 2026-10-22): **P3.5 Live → P3.7 Large-v3 model choice (decision 24) → P3.8 → P4 Speakers → P5 Meet + Teams → P6 Groq + OpenAI (was P3.6) → P7 Laptop (was P2) → P8 Dictation.** P3.5, P3.7 done; ▶ next is P3.8 unless the owner says "P7 now". **P7 is reviewed and ready, not started:** the file merge is verified and the plan is S0–S4 in "P7 merge audit"; it needs decisions 1–8 and must not begin as "just a merge". **Owner: when P3.5 is done, start P3.7 automatically, then STOP until the owner says continue.** P3.7 also covers fresh-Mac setup: `make setup-worker` (venv + mlx-whisper in an app folder, `make uninstall` removes it), detection of a missing worker env ("Worker not set up · run make setup-worker"), and an "App models folder" label when LM Studio isn't installed.

## ⏸ STOPPED (2026-10-22): P3.4 DONE (QA round 5 passed, deployed, commit 8020e41). **Waiting for the owner to say continue** → next P3.5 Live transcription (mockup first).
Open items for later:
- show filtered lines in the UI (needs design)
- backup granularity is 5 s (sessions under 5 s can't be recovered; `requestData()` on pagehide)
- calls force one detected language on both channels
- the owner's call job's documents were generated before the refilter; offer a Regenerate
**After P3.4 is QA'd and deployed: STOP. Start nothing (not P3.5) until the owner says continue.** Session id and resume command: `docs/SESSION.md`.

## ▶ RESUMED (owner, 2026-10-22): yes to all 4 open decisions; proceed with watchdog, filler filter and git repo. (Previous hold below.)

## ⏸ HOLD (owner, 2026-10-21): released
The QA round on changes 13–18 PASSED (backend 171, worker 6, web 77; one fix: a failed regenerate no longer hides the earlier documents). The checklist was updated to v5 (34 done · 0 partly · 4 not yet). **Now stopped and waiting for the owner to say continue.**
Open decisions for the owner:
- button border contrast is 1.4–1.8:1 (target 3:1)
- plain and timestamped txt downloads share a file name
- a muted track's meter still moves
- the System page fetches the OpenCode model list with the owner's key on load (a listing call, not generation); option: fetch only when the picker is opened

The owner's call recording job `<job-id>` (17:07) is theirs; keep it.

When the current QA round on changes 13–18 finishes, **update the progress checklist, then stop.** Don't start the watchdog, filler filter, git repo or anything else until the owner says to continue.

## Approved, scheduled after the current QA pass (changes 13–18), on hold until the owner says continue
1. **Watchdog** (backend + Makefile). If the worker is busy past a timeout of about 1.5× chunk audio plus 2 min, or `/health` stops answering, restart it via `run/worker.pid`, requeue the job, and log it. Show "worker restarted" in the UI health line.
2. **Filler filter.** A blocklist of known Whisper credit/subtitle hallucinations, removed only when the segment is short and sits at a chunk end or in a low-RMS stretch. Keep a count in the job meta. Make it configurable (default on).
3. **Git repo.** `git init` on `main`, then the initial commit. Ignore `.env`, `run/`, `qa/`, `web/node_modules`, `web/dist`, and `design/whisper-ui/review-out/` (258 MB of renders, regenerable with `design/whisper-ui/tools`). Commit the mockups, spec, decisions, changes and reference.

## P3.4: Safe recording (BUG, owner-reported 2026-10-22, fix first, after the meeting)
- **Bug:** `useRecorder()` lives in `web/src/components/NewTranscription.tsx`. Switching pages unmounts it, and the cleanup in `web/src/lib/recorder.ts:179-189` stops the tracks and **discards** the audio. The owner lost the first part of a Slack call.
- **Fix:**
  1. Move the recorder into an app-level provider above the router.
  2. Add a global recording bar on every page with Stop & transcribe (UI: before/after for owner approval).
  3. If recording ends unexpectedly, upload the partial audio and never discard it.
  4. Write IndexedDB chunk backups every ~5 s, and show "Recover unsaved recording" after a crash or reload.
  5. Confirm on `beforeunload` while recording.
  6. Add QA tests for page switches, reload and screen-share stop.
- **Don't deploy while the owner is recording:** deploying reloads the app.

## Next phase P3.5: Live transcription (owner, 2026-10-22: before P4)
- **On/off option** (owner requirement): a Live switch on the recorder, remembered, default off unless the owner decides otherwise in the mockup review. Plus a Settings default.
- **Pipeline:** the browser sends ~5–10 s slices with overlap, cut at pauses (RMS), per channel. The worker transcribes each slice with the language detected on the first slice. Overlaps are de-duplicated. Live lines carry You/Others on calls. A "Mark" button adds a moment marker. On Stop, the normal full pipeline runs and replaces the live text; marks are kept.
- **Cost:** the model stays loaded while recording. No LLM calls, so live translation stays out of scope unless approved.
- **Process:** design mockup first (live panel, on/off switch, mark button), then build and QA.

## P6 (was P3.6): Cloud transcription engines (owner, 2026-10-22: after the meeting, after P3.5)
- Extend Workers with cloud kinds. **Groq** (OpenAI-compatible `https://api.groq.com/openai/v1`, `whisper-large-v3-turbo` / `whisper-large-v3`) and **OpenAI** (`whisper-1`, `gpt-4o-transcribe`, `gpt-4o-mini-transcribe`) work through the existing openai_compatible client. **Owner scope: Groq and OpenAI only for now.** When they're done, update the checklist: mark Groq + OpenAI ✅ and add **Deepgram, AssemblyAI, ElevenLabs Scribe, Mistral Voxtral** as separate ⬜ pending rows (later, on request).
- Keys are stored like provider keys (never shown, never used in tests). Model picker from the provider's models list. Per-job choice plus default, and fallback rules as now.
- Respect the provider's upload limits (Groq ~25 MB free / 100 MB dev, OpenAI 25 MB): the existing ~15-min chunking, or smaller chunks per provider, compressed to mp3/opus before upload.
- Show clearly that **audio leaves the Mac** for cloud workers (a badge on the job and the worker row), with a cost note. Local stays the default.
- Live transcription (P3.5) may use a cloud worker too, if selected.
- Design mockup first (worker rows for cloud kinds, privacy badge).

### P3.6 adapter spec, from the official docs (fetched 2026-10-22; re-check at build time)
Owner has **no Groq/OpenAI keys yet** → build strictly to the docs, test with doc-conformant fake servers (request validation + exact response shapes), mark "untested with a real key" in the UI until the owner adds keys and approves one paid test.

**Groq** (https://console.groq.com/docs/speech-to-text)
- `POST https://api.groq.com/openai/v1/audio/transcriptions`, `Authorization: Bearer`. Models `whisper-large-v3-turbo`, `whisper-large-v3`.
- Fields: `file` (or `url`), `model`, `language` (ISO-639-1), `prompt` (≤ 224 tokens), `response_format` (`json` default, `verbose_json`, `text`), `timestamp_granularities[]` (`segment` default, `word`), `temperature` 0–1 (keep 0).
- Formats: flac, mp3, mp4, mpeg, mpga, m4a, ogg, wav, webm. **Max 25 MB on the free tier** (100 MB on dev). Minimum 0.01 s, **billed minimum 10 s** (avoid tiny chunks). Recommended: 16 kHz mono, **FLAC**.
- `verbose_json` returns segments with start/end, `avg_logprob`, `no_speech_prob`, `compression_ratio`. Use `no_speech_prob` in the filler/silence filter.
- Plan: 16 kHz mono FLAC chunks sized to ≤ 24 MB (≈ 12–13 min; smaller is fine), `verbose_json` + `segment`.

**OpenAI** (https://developers.openai.com/api/docs/guides/speech-to-text)
- `POST https://api.openai.com/v1/audio/transcriptions`, `Authorization: Bearer`. **Max 25 MB.** Formats: **mp3, mp4, mpeg, mpga, m4a, wav, webm** (no flac and no ogg → send webm/opus or mp3).
- Models differ, so the adapter must branch per model:
  - `gpt-transcribe` (recommended): `languages` (array, **replaces `language`**), `prompt`, `keywords`, `stream`. **No `timestamp_granularities`, no verbose_json**: the JSON is `{text, languages:[{code}]}` only, so **no segment timestamps**.
  - `gpt-4o-transcribe` / `gpt-4o-mini-transcribe`: json/text.
  - `whisper-1`: `language`, `prompt` (≤ 224 tokens), `response_format` text/json/verbose_json, `timestamp_granularities` word/segment. **Deprecated, sunset 2027-02-26.**
  - `gpt-4o-transcribe-diarize`: `diarized_json` (speaker, start, end), `chunking_strategy: auto` required for > 30 s. Also deprecated.
- Prompt rejects `<`, `>`, CR and LF: sanitise the names-and-terms prompt.
- **Timestamp strategy for models without segments:** send short chunks (~20–30 s, cut at pauses) and give each returned text the chunk's start/end. Mark the job "timestamps approximate (±chunk)". With `whisper-1`, use real segments.
- Show the model's limits in the model picker: "no timestamps", "deprecated 2027-02-26".

**Both:** handle 400/401/403/413/429 (retry-after) and 5xx with clear errors. Retry 429 and 5xx with backoff. Don't retry 4xx. Every request goes through one tested adapter; there's a contract test per documented field.

## Future (P4, owner: after the current run)
- **Speaker diarization:** sherpa-onnx (pyannote-3.0 segmentation ONNX + 3D-Speaker CAM++ embedding), CPU in the app container. Auto speaker count, or one you set. Speaker 1..N chips, renaming per job, talk-time share. On 2-channel calls only the Others channel is diarized. Design mockup first. Open question: remember voices across meetings?
- **P5: Google Meet + Microsoft Teams import** (owner: **uses both**, and **has admin rights** on Google Workspace and Microsoft 365).
  - Google: a Cloud project, the Meet REST API and Drive API, and an OAuth Desktop client with a loopback redirect to localhost. Read conferenceRecords → participants and participant sessions → recordings (Drive file) → transcripts and entries (speaker names).
  - Microsoft: an Entra app registration (the owner can grant admin consent) with Graph delegated permissions: OnlineMeetings.Read, OnlineMeetingRecording.Read.All, OnlineMeetingTranscript.Read.All, OnlineMeetingArtifact.Read.All (attendance), Calendars.Read. Read calendar events → onlineMeeting → attendanceReports → recordings → transcripts (VTT with speaker names).
  - Poll for new meetings (no public webhook endpoint). Keep local Whisper for the text, and align speaker names from the official transcript by time.
  - **Calendars (owner, 2026-10-26, from the OpenWhispr screenshot):** Google Calendar, Microsoft 365/Outlook and Apple Calendar auto-fill the
    meeting title and attendees; "sync primary calendar only"; **no bot joins — the call is captured locally**. Docker split: Google/Microsoft
    OAuth (and ICS) run in the app container with a loopback redirect or the Caddy URL; **Apple Calendar (EventKit), system audio
    (ScreenCaptureKit) and call detection (Accessibility/NSWorkspace) need the future native macOS helper**, and on Linux the calendar path is
    ICS plus the native dictation/helper app. Plan/design only — architect + designer when P5 starts, not in this run.
  - Documents get the attendees, title and date. Tokens are stored like provider keys, never shown in full.
  - Design mockups first: Connections card, meeting picker, auto-import setting.

## Security (2026-10-22)
Node.js security release of 2026-10-21 (CVE-2026-111497 Brotli RCE, -106069, -105483, -105482). The project now uses `node:22.23.4-slim` (Dockerfile web stage, the web-dev service, the preview container) and a `whisper-asr-tools` image (node:22.23.4 + Playwright 1.64.1) for review scripts. The app runtime has no Node. The owner's Homebrew Node 26.9.0 is still unpatched: Homebrew offers only 26.12.0, and the fix is 26.12.1. That's the owner's to upgrade, and this project no longer uses it. Other projects are handled by their own Claude sessions.

## Next steps
1. **Current thread:** P7 is audited and ready (see "P7 merge audit"). Do not start it without the owner saying so; the standing order is P3.8 next. If P7 is chosen, follow S0 → S1 → S2 → S3 → S4 and stop at each owner decision.
2. **P3.8 (the scheduled next phase):** vocabulary + quiet-speech gain, search, link import, Clean up transcript. Design mockups first, one change at a time.
3. Everything older in this section is history (change 11, P1 QA) and already shipped; do not rebuild it.
4. **The laptop worker is confirmed live** (2026-10-22): `whisper-asr-api` at `http://gpu-laptop:9000/v1`, OpenAI-compatible, `GET /v1/models`, `GET /health`, `POST /v1/audio/transcriptions`, `POST /v1/audio/translations`, `large-v3-turbo` fp16, keyless. It is registered through `openai_compatible` — no second CUDA image.

## Client setup (for the handoff)
- **Claude Code:** `claude mcp add --transport http whisper-asr http://localhost:9000/mcp`
- **Claude Desktop:** `{"command":"/usr/local/bin/docker","args":["exec","-i","whisper-asr-app-1","python","-m","whisper_app.mcp_stdio"]}`
- **LM Studio** `mcp.json`: `{"url":"http://localhost:9000/mcp"}`
- **Hermes Agent:** `GROQ_BASE_URL=http://localhost:9000/openai/v1`, `GROQ_API_KEY=local`, `stt.provider: groq`. Use `host.docker.internal` if Hermes runs in Docker.
- **OpenAI SDK:** `base_url=http://localhost:9000/v1`, `api_key="x"`.

## Open items and notes
- **Deployment is part of every stage (owner, 26 Oct):** after a stage is committed, rebuild/recreate the app, recreate the
  CUDA worker when its code changed, reinstall the dictation app when it changed, and verify the live container creation time
  against the commit, health and a smoke test. A commit that is not deployed is not done.
- **Backup feature (requested 2026-10-26, not built):** if/when the app backs up its database and uploads, it must be
  **optional and off by default**, and the owner must choose the **directory/path in Settings** — never a fixed folder.
  Not part of any current stage.
- Whisper's end-of-chunk credit hallucination ("ترجمة نانسي قنقر") may appear at chunk ends. QA measures it. Filtering is a possible follow-up.
- Generated documents are copied to `~/Downloads/whisper-asr/`. Retention never deletes there.
- The owner's preferred update format: "whats running / whats pending" means a short table of running, done, pending and needed-from-you.

## Ops note — worker restart after a laptop reboot (2026-10-24)

`server.py` now imports `textdownloader`/`textmodels`/`textruntime`, but the live container had been
created **before** those bind mounts existed. A reboot restarted the old container with its old mount set,
so `server.py` (bind-mounted from the tree) crash-looped with `ModuleNotFoundError: No module named
'textdownloader'` and STT was down.

Fix applied: `cd worker/cuda && docker compose up -d --force-recreate --no-build` — the recreated
container has all module mounts and is healthy (`large-v3-turbo` loaded). The image is still
`whisper-asr-api:local` (3.93 GB, **no llama wheel**), so `/health` reports `text_model.supported: false`;
the #44 runtime remains undeployed until the owner says continue. Then tag `whisper-asr-api:textstage2`
as `:local` (or rebuild), recreate again, and verify the `swap` band + text model.

**Superseded 2026-10-26:** that is done — `textstage2` **is** `:local` (5.86 GB, llama.cpp 0.3.16), the
container was recreated and `/health` reports `supported:true` / `swap`; see the close-out block at the top.
The `0.3.36` image (`whisper-asr-api:textq35`, 10.5 GB) is built but **not** running.

## Ops note — the host helper does not survive a reboot (2026-10-24)

After the laptop reboot the container returned but `worker/host-helper.sh` did not, so `/api/dictate`
reported `helper.online: false` and every card action (including **Apply**) could not run.

**Fixed 2026-10-24:** `scripts/install-helper-service.sh` installs and enables a **systemd user service**
`whisper-asr-helper.service` (no sudo, no system-wide install), and `make up`/`make helper-start` run it.
The service starts the helper at login, restarts it on failure, and `make down`/`make helper-stop` stop it
without disabling it for the next login. On a machine without user systemd it writes an XDG autostart
entry instead. Verified live: `enabled`, `active`, `/api/dictate → helper.online:true`, survives a service
restart.
