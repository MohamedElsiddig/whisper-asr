# P6 Cloud transcription (Groq and OpenAI): plan

> **Purpose:** Plan for cloud transcription through Groq and OpenAI. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

Status: **approved 2026-11-06** (owner: "go with all recommended", so 1A–9A in §10). Building on the Mac: P6-1 + P6-4 first. Mac LOCK: `docs/HANDOFF.md` "Who works on what", 6 Nov.
Sources: the HANDOFF "P3.6 adapter spec" (official docs fetched 2026-10-22), plus the code read for this plan. Every provider number below is marked **(verify)**. Re-fetch the docs at build time.

---

## 1. What the owner gets

- **Groq** and **OpenAI** appear as workers in System → Workers. You paste a key, press Test (free, it only lists models) and pick a model.
- In New transcription you can pick a cloud worker for a single job. You can also make it the **default for new transcriptions** (uploads, recordings, link imports). This Mac stays the default unless you change it.
- **Live, dictation, Home Assistant (Wyoming), MCP and our own `/v1` API never use the cloud.** Parakeet routing and the "next ready worker" fallback never move a job to the cloud. Audio only goes to the cloud when you pick a cloud worker yourself.
- Any screen where a cloud worker is picked says that **"Audio leaves this machine"**. The job then shows a cloud badge and an estimated cost.
- If the key is wrong, the account has no credit, or the provider stays down, the job fails with a clear message and a **Run on This Mac** button. It never switches over silently.

## 2. Current-state findings (file:line)

| # | Where | What it assumes today | Cloud worker must |
|---|---|---|---|
| F1 | `workers.py:22` `KINDS = ("native","openai_compatible")`; `workers_api.py:14` `Kind` Literal; `web/src/api/types.ts:834` `WorkerKind` | two kinds | gain kind `cloud` (§3.1) |
| F2 | `workers.py:83` `default()`, `:213` `set_default` | the default worker serves *everything* with `worker_id=None`: jobs, Live (`live.py:292`), Wyoming (`utterance.py:249`), `/v1` (`openai_api.py:101,114`), MCP (`mcp_tools.py:230`), dictation (through `/v1`) | **never** be `is_default` (store refuses). A separate "default for new transcriptions" setting (§4) |
| F3 | `workers.py:548` `pick()` and `utterance.py:249` `_candidates()` | `next_ready` falls back to *any* enabled ready worker in list order | skip cloud rows as fallback targets (otherwise a Parakeet or This Mac job could land on Groq) |
| F4 | `workers.py:411` `_probe` (TTL 5 s, `:348`), `:531` `list_public`, `:536` `ready_count(force=True)` (called per `/v1` request, `services.py:968`) | probing is cheap and local: `GET /models` + `/health` + `/api/system` every few seconds | no network probe on poll. Status comes from key presence plus the last Test or job result (§3.6). `ready_count` excludes cloud (otherwise `/v1` says "online" when only Groq is up, and pings Groq on every call) |
| F5 | `worker_client.py:684` `probe()`, `:730` `health()` | reads `/health`, `/api/system`, VRAM, `idle`, `models_root` | not called for cloud (the cloud client overrides it with a no-network answer) |
| F6 | `worker_client.py:537` `pcm_to_wav` + `:1134` `transcribe` | sends 16-bit WAV: 32 kB/s, so a 900 s chunk (`chunking.py` `CHUNK_SEC=900`) is **28.8 MB** | re-encode (FLAC/MP3), keep requests ≤ 24 MB, and split when needed. **Today a Groq row added as `openai_compatible` would get 413 on every full chunk** |
| F7 | `worker_client.py:~1157` | 409/429/503 → `WorkerBusy` → runner requeues forever (`runner.py:635-651`) | 429 `retry-after` handled inside the client. Quota and auth errors fail the job, never loop |
| F8 | `worker_client.py:~1163` | flips `verbose_ok` on a 400 that mentions "format" | the per-model capability table decides the format up front (gpt-4o models only take json) |
| F9 | `runner.py:488-516` `_detect`, `:936` `_chunk_language`, `:1122` `detect()` | language detection = extra paid calls with Whisper's probabilities. With no probabilities, console Auto falls back to `lean`, which is **"en"**, so every chunk would be forced to English (bad for Arabic) | for cloud: no app-side detection. The provider detects per chunk; a chosen language is sent as is (§3.5) |
| F10 | `runner.py:545-566` voiced islands on the "you" lane of call recordings | many small requests are fine locally | cloud sends the whole lane chunk (the silent-lane RMS skip stays). Groq bills at least 10 s per request and has low RPM limits **(verify)** |
| F11 | `runner.py:466-480`, `live.py:320`, `utterance.py:305` `gpu_share.prepare_speech` | a worker has VRAM | already a no-op: `worker_id_for` (`models.py:153`) returns None for a non-models-capable row, so `first_model` is falsy. **Add a guard + test anyway** |
| F12 | `live.py:381` `_warm` / `set_floor`; `health.py:88-125` idle push; `workers_api.py:236-262` idle; `IdleBlock` | idle timers, keep-warm | n/a: API answers 409 `not_applicable`, UI hides them |
| F13 | `workers_api.py:185-232,262` models/download/unload/delete; `services.py:975` `start_download` | downloadable models | refuse with 409 `not_applicable` (cloud) |
| F14 | `runner.py:636` watchdog restart (native only), `WorkerTimeout` | stalls are restarted locally | the cloud client uses its own timeouts and retries (§3.7) |
| F15 | `models.py:103` `supports`, `:153` `worker_id_for`, `:167` `used_name` | a plain worker uses its row `model` | the same for cloud: one row = provider + model. Parakeet is never supported on cloud. `used_name` gives the row's model |
| F16 | `services.py:647` `check_installed`, `:672` `check_worker` | any enabled worker is valid for any job | refuse cloud + Parakeet, cloud + translate (v1, see D6), and cloud from sources `api/mcp/wyoming/dictation/live` |
| F17 | `services.py:819` `retry` | same worker as before | accepts `worker_id` (the "Run on This Mac" button) |
| F18 | `providers.py:21,54` | provider keys for document LLMs; `_NON_CHAT` filters out whisper/transcribe models | not reused for the model list. Possibly reused for the OpenAI key (D3) |
| F19 | `workers.py:131` `seed_local_cuda_token`, `web/src/lib/dashboard.ts:35`, `ThisMachine.tsx:245` | key off `kind === "openai_compatible"` | a new kind is excluded automatically (good) |
| F20 | `wyoming_listeners.py:460` `worker_exists` | any worker id | refuse cloud ids (422 `cloud_not_allowed`) |
| F21 | `NewTranscription.tsx:61,92` + `lib/liveSession.ts:106` | the picked worker is used for **both** the recording's Live session and the final job | when the worker is cloud, Live gets `worker_id=null` (local), only the final job goes to the cloud. The server also refuses cloud on `POST /api/live/sessions` |

## 3. Design

### 3.1 Worker kind: a new kind `cloud` with a `provider` column (recommended)
- `workers.kind = 'cloud'`, plus a new column `workers.provider TEXT` (`groq` | `openai`, later `deepgram` …). `url` is set from the provider (`https://api.groq.com/openai/v1`, `https://api.openai.com/v1`) and cannot be edited in the UI. `model` is required.
- The `CloudSTTWorker` client lives in `cloud_stt.py`. It **subclasses `OpenAICompatWorker`**: it reuses `_send`/`_error`/`_parse` and overrides `probe/health/detect/transcribe` and the manage-only methods.
- One helper, `is_cloud(row)` in `cloud_stt.py`. It is true for kind `cloud`, **and also for any `openai_compatible` row whose host is a known cloud host** (`api.groq.com`, `api.openai.com`), so a hand-added row gets the same privacy guards.
- Why not reuse `openai_compatible` + provider field: every existing `kind == "openai_compatible"` branch (F19, the 5 s probe, set_default, the next_ready fallback) would treat the cloud row as local. Each one would need a guard, and a missed guard sends audio out. With a new kind, the default is to be excluded. The `else:` branches that treat "not native" as OpenAI-compatible (`workers.py:388,433`) get one explicit `cloud` branch each.
- `WorkerStore`: `validate` (kind cloud ⇒ provider in `cloud_stt.PROVIDERS`, model in the catalogue or free text with a warning, key required on create). `set_default` raises `WorkerConflict("a cloud worker can't be the default worker …")`. The migration adds `provider` (same pattern as the column list in `db.py:244`, applied in `WorkerStore.__init__`).

### 3.2 Keys
- Stored in the existing `workers.token` column. Today this column is never returned in full: `token_hint` (`workers.py:40`) gives `••••abcd`, and `""` clears it. That is the same treatment as `providers.api_key`. Never logged: the client builds the `Authorization` header only, and errors pass through a `_redact()` that strips `sk-…`/`gsk_…` patterns.
- Optional (D3): on create, `key_from_provider: "<provider id>"` copies the saved Documents OpenAI key **server-side** (the key never reaches the browser).
- Tests: fake keys (`gsk_TEST…`/`sk-test…`) against `httpx.MockTransport` fakes only (`WorkerPool.transport`, `workers.py:354`).

### 3.3 Module interface (`app/src/whisper_app/cloud_stt.py`)
```
PROVIDERS = {"groq": {...base_url, models, max_upload_mb, formats}, "openai": {...}}
CATALOGUE[(provider, model)] -> {segments: bool, translate: bool, prompt: bool, max_sec, usd_per_hour, deprecated?}
def is_cloud(row) -> bool
def estimate_usd(provider, model, audio_sec) -> float | None
def plan_requests(provider, model, pcm_path, start_byte, length) -> list[(sa, sb)]   # size/duration split at quiet points
async def encode(pcm_path, sa, sb, fmt) -> bytes                                       # ffmpeg: flac | mp3
def sanitise_prompt(provider, model, prompt) -> str                                    # strip < > CR LF, ≤ 224 tokens
class CloudSTTWorker(OpenAICompatWorker):  # transcribe() / probe() / test() / status()
class CloudAuthError(WorkerError), CloudQuotaError(WorkerError), CloudUnavailable(WorkerError), CloudRateLimited(WorkerBusy)
```
`transcribe()` keeps the `TranscriptionWorker` contract (`worker_client.py:226`). It returns segments relative to the chunk, plus `cloud: {provider, model, sent_sec, requests, usd_est, timestamps: "segment"|"approx"}`. The runner reads that block. `WorkerPool.client` (`workers.py:374`) builds it when `is_cloud(row)`.

### 3.4 Provider specifics (all **verify** at build time)
| | Groq `whisper-large-v3-turbo` / `whisper-large-v3` | OpenAI `whisper-1` | OpenAI `gpt-4o-transcribe` / `gpt-4o-mini-transcribe` (and `gpt-transcribe` per the 22 Oct fetch) |
|---|---|---|---|
| Segment timestamps | yes, `verbose_json` + `timestamp_granularities[]=segment` (also `no_speech_prob`) | yes, `verbose_json` | **no**: `json`/`text` only |
| Upload limit | 25 MB free / 100 MB dev | 25 MB | 25 MB; also a max audio length (~1500 s?) **verify** |
| Format sent | FLAC 16 kHz mono (~0.5 of WAV) | MP3 mono 48 kbps | MP3 mono 48 kbps |
| Language | `language` ISO-639-1 | `language` | `language` (gpt-transcribe: `languages[]`) |
| Prompt | ≤ 224 tokens | ≤ 224 tokens | prompt (+ `keywords` on gpt-transcribe) |
| Translate | large-v3 only (not turbo) | yes (`/audio/translations`) | no |
| Billing | ~$0.04/h turbo, ~$0.111/h large-v3, 10 s minimum per request | ~$0.006/min | ~$0.006 / ~$0.003 per min (token-based) |
| Notes | free tier: ~20 RPM, audio-seconds per hour and per day caps | deprecated, sunset 2027-02-26 (per the 22 Oct fetch) | |

- **Size/split:** for each 15-min chunk, encode it; if it is over 24 MB, split it at the quietest frame (`chunking._quietest`, exposed as `chunking.quiet_cuts(path, sa, sb, piece_sec)`), recursively. A 15-min FLAC is about 12–18 MB, so in practice there is one request per chunk.
- **Models without segments:** `plan_requests` cuts the chunk into ~30 s pieces at quiet points (±3 s search). Each returned text becomes one segment with that piece's start/end, and the job gets `timestamps_approx=1`. The picker labels these models "approximate timestamps (±30 s)".
- **`no_speech_prob`** (Groq/whisper-1) is passed through on segments so the filler/silence filter (`fillers.py`) can use it later (not required in v1).

### 3.5 Language and Dictionary
- Chosen `ar`/`en`: sent as `language`. Auto: sent without `language`. The provider's detected language per request is collected. The job's `language_detected` is the duration-weighted majority, using the existing `_settle_language` (`runner.py` after the loop). No app-side detection calls (F9). Wrong Auto on Arabic: the existing "Re-run as Arabic" (retry with `language`) fixes it.
- Dictionary/prompt: the same `build_prompt` (`vocabulary.py:110`, 550 chars ≈ 223 tokens), then `sanitise_prompt` (drop `<`, `>`, CR/LF; trim to the provider's token budget). The job's vocabulary note stays truthful (`sent`/`omitted`).

### 3.6 Health without spending money
- **Test** (`POST /api/workers/{id}/test` and the unsaved `/test`) = `GET {base}/models` with the key. This is free on both providers **(verify)** and checks the key and that the model exists. The result is stored in memory (`last_test_at/ok/error`).
- The status shown on poll comes from no network call:
  - `ready`: key set and the last Test or job ok, or never tested ("untested").
  - `auth_failed`: last 401/403.
  - `rate_limited` until T (shown as busy).
  - `offline`: provider unreachable within the last 60 s.
  - `no_key`.
- `pick()` treats `rate_limited` as busy: the job stays queued with its finished chunks kept.

### 3.7 Retries, timeouts, errors
- **429:**
  - `retry-after` (or `x-ratelimit-reset-*`) ≤ 60 s: wait and retry the same request (up to 5 times).
  - Longer: raise `CloudRateLimited` (`WorkerBusy`), so the job requeues and the status shows "Groq rate limit, resumes ~14:05".
  - OpenAI `insufficient_quota`: `CloudQuotaError`, the job fails.
- **5xx / connect / read timeout:** 3 retries with backoff (2, 4, 8 s). After that `WorkerOffline` (requeue). When the provider has been failing for more than 10 min in a row, `CloudUnavailable`: the job fails.
- **401/403:** `CloudAuthError` (a `WorkerError`, so the runner's `_fail` path is used instead of the requeue loop at `runner.py:635`). Message: "Groq rejected the API key — update it in System → Workers". The status is also marked `auth_failed`.
- **413:** halve the piece and retry once, then fail. **400:** fail with the provider's message, redacted and truncated to 300 chars (`_error`).
- **Timeouts:** connect 10 s, write 120 s, read `60 + 0.5 × piece_sec` s.
- **Requeue mid-chunk (v1):** a `CloudRateLimited`/`WorkerOffline` requeue re-sends the whole chunk, including pieces already transcribed (up to ~30 requests for a 15-min gpt-4o chunk). Accepted for v1; per-piece resume is a later optimisation.

### 3.8 Cost and usage
- New job columns: `cloud_provider`, `cloud_model`, `cloud_sent_sec`, `cloud_requests`, `cost_usd_est`, `timestamps_approx`.
- Estimate = `CATALOGUE` price × billed seconds (Groq: max(10 s, piece)). Usage from the response (`usage` / `x_groq`) is used when present **(verify)**.
- The job card shows "≈ $0.02 · Groq whisper-large-v3-turbo · estimate". The worker row shows "~$0.04 per hour of audio". No totals dashboard in v1.

## 4. Routing rules
| Path | Behaviour |
|---|---|
| New transcription / upload / record / link (`source` upload, record, link) | the picked worker; with none picked, the setting `job_default_worker` (null = the local default). Resolved at ingest (`services.check_worker`), stored in `worker_req` |
| Compare (`variants.compare`) | the child job runs on the parent's worker unless that worker is cloud, then on the local default (D7) |
| Live (`live.py:267`) | always local: a cloud `worker_id` is a 422 `cloud_not_allowed`; the web sends `null` (F21) |
| Dictation / `/v1` / `/openai/v1` / Wyoming / MCP | always local (the default worker is never cloud). Wyoming listener and MCP `worker_id` pointing at a cloud worker: 422 |
| `next_ready` fallback | never *to* cloud. Falling back *from* cloud to local: not automatic (D4) |
| Parakeet | a job with `model=parakeet` + a cloud worker: 422. A Parakeet job's Large-v3 fallback stays on the same local worker |
| Translate task | cloud refused in v1, 422 "translate runs locally" (D6) |
| Key missing | cannot create the row; a cleared key gives `no_key` and jobs are refused at ingest (409 `cloud_no_key`) |
| Provider down / auth / quota | the job fails clearly; job card: **Retry** · **Run on This Mac** (retry with `worker_id`) |

## 5. Privacy and safety
- Notice text: **"Audio leaves this machine. It is sent to Groq (US) for transcription and billed to your key."** It appears:
  - on the cloud worker form and row,
  - inline under the worker select whenever a cloud worker is picked or is the job default,
  - as a badge on the job card and in the transcript header.
- **No meeting content in logs:**
  - log lines carry the job id, provider, model, sizes, timings and status codes, never prompt text, transcript text or response bodies;
  - provider error bodies are redacted and truncated before being stored in `jobs.error`;
  - tests assert that a fake response text never appears in `caplog`.
- Keys: the `workers.token` column, `token_hint` only, never in responses, logs or exports. The sanitise-before-push rule applies to fixtures (fake keys only).
- No real call in CI or QA. One paid test call per provider only with the owner's approval (D8).
- Documents: following the standing rule, the default document prompts add "time ranges are approximate when the engine gave chunk-level timestamps". The owner approves the diff and `docs/DOCUMENT-PROMPTS.md` is regenerated.

## 6. UI surfaces that need mockups (ui-ux-designer, design-review skill; change #67)
1. **Add/edit cloud worker** (WorkerForm): provider select (Groq, OpenAI) with the model catalogue (timestamps / approximate / deprecated / price chips), key field + optional "use saved OpenAI key", Test, privacy note.
2. **Workers list row** for cloud: cloud badge, status (`Ready` · `Untested` · `Key rejected` · `Rate limited until …` · `No key`), price note. No VRAM, idle, download or default controls; a "Default for new transcriptions" toggle instead.
3. **New transcription**: the worker select groups Local and Cloud; the inline "Audio leaves this machine" note; the Model select hidden for cloud (the row's model shown); a note that Live stays on This Mac.
4. **Job card and transcript header**: cloud badge, cost estimate, "timestamps approximate" chip, the failure state with Retry and Run on This Mac.
5. **System → Models** screen: how cloud rows appear (a catalogue line, no downloads) or are left out.
6. Captures at 2560×1440 and 390×844, light and dark, CURRENT vs NEW, one change at a time.

## 7. API contract changes (`docs/API-CONTRACT.md`, all additive)
- `WorkerKind` += `"cloud"`. Worker create/patch/test: `provider`, `key_from_provider?`. Kind `cloud`: `url` is ignored/derived.
- Worker public shape += `provider`, `cloud: {privacy_note, usd_per_hour, timestamps, deprecated?, last_test_at, rate_limited_until}`. Status adds `no_key`, `rate_limited`.
- `GET /api/workers/cloud/catalogue` → providers and models with capabilities and prices (static, no network).
- `PATCH /api/workers/{id}` with `is_default=true` on cloud → 409 `cloud_not_default`. download/idle/models-unload/delete on cloud → 409 `not_applicable`.
- Settings: `job_default_worker: string|null`.
- Job shape += `cloud_provider`, `cloud_model`, `cloud_sent_sec`, `cost_usd_est`, `timestamps_approx`.
- `POST /api/jobs/{id}/retry` body += `worker_id?`.
- Error codes: `cloud_not_allowed` (live, wyoming, mcp, api, parakeet, translate), `cloud_no_key`, `cloud_auth`, `cloud_quota`, `cloud_unavailable`.
- No change to `/v1`, `/openai/v1`, MCP tool schemas (only a 422 for cloud worker ids), Wyoming.

## 8. Stages
LOCK lines go in HANDOFF before each shared file is touched. LAPTOP-B avoids the files marked (S).

| Stage | What | Size | Agent | Shared files touched | Tests (fakes only) |
|---|---|---|---|---|---|
| **P6-0** Contract | API-CONTRACT section, HANDOFF LOCK lines, this plan saved | S | backend-dev (docs) | docs only | none |
| **P6-1** Module | `cloud_stt.py` (catalogue, `is_cloud`, encode/split, prompt sanitise, client with retry/errors, status cache, estimate). Fakes in `app/tests/cloud_fakes.py`: Groq + OpenAI MockTransport servers that validate every documented field (multipart, formats, 25 MB, prompt chars) and return exact response shapes, 429 with retry-after, `insufficient_quota`, 401, 413, 5xx, timeouts | M | backend-dev | **none** (+ `chunking.py`: expose `quiet_cuts`, ~10 lines) | `app/tests/test_cloud_stt.py`: contract test per field; size split with a 30-min PCM; approx timestamps; redaction; caplog has no transcript text; FLAC/MP3 via ffmpeg in the container |
| **P6-2** Worker plumbing | kind `cloud` + `provider` column, validate, `set_default` refusal, `client()` branch, cloud `_probe` (no network), `ready_count`/`pick`/`_candidates` exclude cloud as fallback, `to_public` fields; workers_api `Kind`, test, catalogue, 409 not_applicable | M | backend-dev | (S) `workers.py`, `workers_api.py`, `utterance.py:249` (1 filter) | `test_workers.py` additions: never default, never a fallback target, `ready_count` ignores cloud, the poll makes no HTTP call, key never in the response |
| **P6-3** Job path + routing | runner: cloud ⇒ skip detection, whole lane chunk, store the `cloud` block and `timestamps_approx`. Services: `job_default_worker` setting, ingest refusals (parakeet/translate/source), retry `worker_id`. Live/Wyoming/MCP refusals. db job columns. gpu_share guard test | M | backend-dev | (S) `runner.py` (~25 lines, guarded), `services.py`, `api.py` (RetryBody, settings), `live.py` (3 lines), `wyoming_listeners.py:460`, `mcp_tools.py`, `db.py` (columns) | end to end with the fake Groq/OpenAI servers: a 40-min stereo file, an Arabic chosen job, an Auto job, 429 resume keeping chunks, auth fail ⇒ failed (no loop), quota ⇒ failed, outage > 10 min ⇒ failed, Run on This Mac retry; Parakeet + next_ready never picks cloud; Live/Wyoming/MCP 422 |
| **P6-4** Mockups (**parallel with P6-1..3**) | §6 list, decisions.md #67a–e | M | ui-ux-designer | `design/whisper-ui/` only (kept local until approved) | none |
| **P6-5** Web | WorkerForm cloud mode, Workers row, WorkerSelect grouping + notice, NewTranscription Live → local, JobCard badge/cost/approx/Run on This Mac, Models screen, types; GpuSharing/IdleBlock hide cloud | M/L | frontend-dev (after the owner approves P6-4) | (S) `web/src/api/types.ts`, `components/{WorkerForm,Workers,NewTranscription,JobCard,Models,GpuSharing,IdleBlock}.tsx`, `lib/models.ts`, `lib/liveSession.ts` | vitest per component; the Playwright review script with stubbed `/api/workers/*/test` |
| **P6-6** QA | independent: fake cloud servers in Docker (a "fake Groq" that forwards to the local worker and answers in Groq's shapes) with the real recordings in `~/Downloads` (40-min Arabic call, English meeting); privacy checks (logs, responses); `make test` | M | qa-engineer | none | full suite + recordings |
| **P6-7** Review, docs, ship | code-reviewer on the diff, fixes, README, checklist (P6 ✅ after the owner tests; add Deepgram/AssemblyAI/ElevenLabs/Voxtral ⬜ rows), document prompt wording, HANDOFF, commit, redeploy, Docker cleanup | S | code-reviewer → backend-dev | docs | none |
| **P6-8** Real check (approval only) | one short real call per provider (≤ 30 s clip, own test file, never meeting audio) | S | qa-engineer | none | manual |

Parallel: P6-1 and P6-4 start at once. P6-2 starts after P6-1's interface is fixed (it can start on day 1 against stubs). P6-5 waits for the owner's mockup yes/no and P6-2's API. The laptop does one Linux console check after the push.

## 9. Risks
- **Silent cloud routing:** a missed `kind` branch sends audio out. Mitigations: new kind (excluded by default), `is_cloud` also catching hand-added cloud hosts, and a test matrix asserting every non-job path refuses or skips cloud.
- **Cost surprises:** long meetings on OpenAI gpt-4o with 30 s pieces mean many requests; Groq's 10 s minimum on tiny pieces. Mitigations: whole-chunk sends, an estimate shown before the job (the form note "~$0.04 per hour") and on the job.
- **Provider docs drift:** limits, prices, models, deprecations (whisper-1 sunset 2027-02-26). Prices and limits live in one catalogue; re-verify at build time; the picker shows a "deprecated" chip.
- **Timestamps on the gpt-4o family are approximate (±30 s):** the Player seek and line editing are coarser. The approx chip and the document prompt wording cover it.
- **Auto language on cloud:** no restriction to ar/en, so a dialect may be detected as another language. Mitigated by "Re-run as Arabic" and a picker hint ("choose the language for best results").
- **Free-tier rate limits** (Groq audio-seconds per hour/day) can leave a long job queued for hours. The status shows the resume time; the owner can choose Run on This Mac.
- **Shared-file churn with LAPTOP-B:** `runner.py`/`services.py`/`workers.py` are hot. Changes stay small and guarded, LOCK lines are posted, and P6-2/P6-3 should land quickly in small commits.
- **Keys in plaintext SQLite** (the same as provider keys today): accepted, consistent with the existing practice; never exported or logged.

## 10. Owner decisions (answer in one reply, e.g. "1A 2A 3B …")
1. **Worker kind:** A) new kind `cloud` + `provider` (**recommended**) · B) reuse `openai_compatible` with a provider field.
2. **Default:** A) a cloud worker can be "default for new transcriptions" (uploads, recordings, links) only, while This Mac stays the system default for Live, dictation, HA, MCP and `/v1` (**recommended**) · B) cloud per job only, never a default.
3. **OpenAI key:** A) each cloud worker has its own key, with an optional one-click "use my saved OpenAI key (Documents)" copied server-side (**recommended**) · B) separate keys only · C) always share the Documents key.
4. **When the cloud fails** (bad key, no credit, down > 10 min): A) fail clearly with Retry + **Run on This Mac** (**recommended**) · B) finish automatically on This Mac with a note.
5. **Live on cloud:** A) never in P6 (**recommended**; revisit later as an opt-in switch) · B) allow when picked.
6. **Translate (speech → English) on cloud:** A) not in P6, translations run locally (**recommended**) · B) allow on Groq large-v3 and OpenAI whisper-1.
7. **Compare of a cloud job:** A) the compare run uses This Mac, so you get a local-vs-cloud A/B (**recommended**) · B) compare stays on the cloud worker.
8. **The one real paid test per provider** at the end: A) yes, one ≤ 30 s non-meeting clip per provider once you've added keys (**recommended**) · B) no, ship as "untested with a real key".
9. **Models offered in the picker:** A) Groq turbo + large-v3; OpenAI whisper-1 (real timestamps, deprecated chip) + gpt-4o-transcribe + gpt-4o-mini-transcribe (approximate timestamps) (**recommended**) · B) add `gpt-transcribe` too after re-checking the docs.
