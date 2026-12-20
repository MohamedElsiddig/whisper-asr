# #67 Cloud transcription (Groq + OpenAI): UI spec, proposed

Design only, 2026-11-06 (stage P6-4). Nothing is built, committed or written to the live app. The behaviour is fixed by
`docs/plans/CLOUD-PLAN.md` (owner, 6 Nov: §10 = 1A–9A); this spec covers the §6 surfaces. Owner decisions in `decisions.md`
override this spec.

- **Sheets** (self-contained, real CSS + fonts, desktop 1280 + phone 390, Dark toggle):
  `mockups/p67-cloud-a-cloud-form.html` · `-b-workers-row.html` · `-c-new-transcription.html` · `-d-job.html` · `-e-models.html`
  (built by `tools/p67-sheet.py <deployed css>`; render check `tools/p67-sheetshot.cjs`).
- **Prototype:** `changes/67-cloud.js` (`window.__S52 = { state: "a1" … "eB" }`).
- **Captures:** `review-out/p67-cloud/` from `tools/p67-review.cjs` (via `tools/run.sh`): 2560×1440 and 390×844, 2×, light + dark,
  CURRENT from the live app at :9000. Read-only: non-GET requests are aborted, `/api/providers/*/models` and `/test` are stubbed.
- **[sample]:** every cloud worker, key hint, price, cost, and the failed / rate-limited job states. The job page is drawn on the
  newest finished upload on the capturing machine, with its name, transcript, documents and paths masked on both sides. This Mac
  is offline on :9000 today, so it shows as offline (real).
- **Prices** are the plan's catalogue figures, marked **(verify)** in CLOUD-PLAN §3.4. The build reads them from
  `GET /api/workers/cloud/catalogue`; the UI never hard-codes a price.
- `scrollWidth = 390` in every NEW phone state (`raw/overflow.json`).

## Shared pieces (new, small)

| Piece | Look | Used in |
|---|---|---|
| **Cloud badge** `☁ cloud` | the `.ktag` pill in `--primary-soft` / `--primary` with a 11 px cloud icon | Workers row, Models B |
| **Privacy note** | one strip, `--amber-soft` fill, amber cloud icon, text in `--text`: **Audio leaves this machine.** It is sent to {Groq\|OpenAI} (US) for transcription and billed to your key. | form, row, New transcription |
| **Job chips** | `.qchip` shape in the header's `.qline`: `☁ Cloud · Groq` (primary-soft) · `≈ $0.05 · estimate` (neutral) · `timestamps approximate (±30 s)` (amber) | job header |

The text carries the meaning; colour is never the only signal. The amber note is AA on both themes (`--text` on `--amber-soft`).

## Changes

| # | Change | Effort | Impact |
|---|---|---|---|
| 67a1 | **Add worker chooser** gains a third card `Use a cloud service` · `Groq or OpenAI transcribes with your API key. Audio leaves this machine.` · right column `Groq · OpenAI / pay per use`. Sub-line: `A worker is what does the transcribing: this machine, another one on your network, or a cloud service.` Continue opens 67a2. | S | high |
| 67a2 | **Cloud form** (dialog view `cloud`, also the Edit form of a cloud row; one column inside the 520 px dialog, the `.wform` inset): `Service [Groq │ OpenAI]` · `API key` (password + Show, hint `from console.groq.com → API keys`) · `Model` radio cards from the catalogue, each with chips (`line timestamps` green / `timestamps approximate (±30 s)` amber / `~$0.04 per hour` neutral / `deprecated · ends 26 Feb 2027` red) · `Name` (prefilled with the service) · privacy note · `How this works` disclosure · `Test` + result line · `Back` / **`Add Groq`**. No URL field (derived from the service). | M | high |
| 67a3 | **OpenAI**: checkbox **`Use my saved OpenAI key`** above the key field (`The key from Text & documents → Documents (••••3f9a). It is copied on the server and never shown here.`); when ticked the key field reads `Uses the Documents OpenAI key ••••3f9a — copied when you save`. Shown only when a Documents OpenAI key exists. Models: gpt-4o-mini-transcribe (`cheapest`), gpt-4o-transcribe (`most accurate`), whisper-1 (deprecated chip). | S | medium |
| 67a4 | **Test results**: `✓ Key works · 2 models · free check, no audio sent` / `✗ Groq rejected this key (401). Check it on console.groq.com → API keys.` / `✗ Can't reach Groq — check the internet connection.` / `Not tested yet — Test is free and sends no audio`. Save is allowed untested (row shows `untested`). | S | medium |
| 67b1 | **Workers row for cloud**: name + `☁ cloud` badge + `api.groq.com · whisper-large-v3-turbo`; `key saved ••••7Qa1`; status; `~$0.04 per hour of audio` / `line timestamps` in the device column; **no** Default radio (an em dash with the title `A cloud service can't be the system default`), **no** Dashboard, VRAM, idle, model download or banner; actions `Test · Edit · Remove`. Second line: privacy note + switch **`Default for new transcriptions`** / `uploads, recordings and links`. Routing legend gains `· never a cloud service`. | M | high |
| 67b2 | **Switch on**: one line under the list, `☁ New transcriptions: Groq (cloud)` · `Live, dictation, Home Assistant, MCP and the API: This Mac`. Only one cloud row can be on (turning another on moves it). This Mac keeps its Default radio. | S | high |
| 67b3 | **Status words** (no network on poll, CLOUD-PLAN §3.6): `● ready` / `tested 2 min ago` · `○ untested` / `press Test — free, no audio` · `● rate limited` (amber) / `until 14:05 · jobs wait` · `● key rejected` (red) / `update the key · Edit` + the row error line · `● no key` (amber) / `add a key · Edit`. With no key or a rejected key the switch is disabled: `needs a working key first`. | S | medium |
| 67c1 | **Worker select grouped**: `<optgroup label="Local">` (Default · This Mac, other local workers) and `<optgroup label="Cloud — audio leaves this machine">` (`Groq · whisper-large-v3-turbo`, `OpenAI · gpt-4o-mini-transcribe`). Still a native select (keyboard, screen reader, phone picker); the sheet draws the open list for review only. Rejected/no-key cloud rows are disabled with `(key rejected)` / `(no key)`. | S | high |
| 67c2 | **Cloud picked**: the Model select is replaced by a read-only box with the row's model (`whisper-large-v3-turbo`, title `Set on the Groq worker (System → Workers)`); the privacy note appears under the controls with `~$0.04 per hour of audio`; the Live row hint reads **`Live stays on This Mac`** `— only the final transcript goes to Groq.`; the summary line reads `Auto · Groq (cloud) · whisper-large-v3-turbo · …`. Phone: same, inside the Options sheet. | S | high |
| 67c3 | **Cloud is the default for new transcriptions**: the first option reads `Default · Groq (cloud)`; the same note adds `Groq is the default for new transcriptions · ~$0.04 per hour of audio · Change` (→ Workers). | S | high |
| 67d1 | **Job header (done)**: meta `… · on Groq · whisper-large-v3-turbo`; chips `☁ Cloud · Groq` (title `Audio was sent to Groq (US) for transcription`) and `≈ $0.05 · estimate` (title `Groq list price × audio sent; the bill comes from Groq`). Same header on the transcript hub, so one change covers both. | S | high |
| 67d2 | **Approximate timestamps**: gpt-4o models add the amber chip `timestamps approximate (±30 s)` (title `This model returns text without times; each line is placed within about 30 seconds`). | S | medium |
| 67d3 | **Failed on the cloud**: the error box leads with one bold sentence from the server code (`Groq rejected the API key — update it in System → Workers.` · `Your OpenAI account has no credit left.` · `Groq has been unreachable for over 10 minutes.`) and a quiet second line (`Nothing was transcribed and nothing was billed. Run on This Mac uses your own machine instead.`). Actions: `Retry` · **`Run on This Mac`** (retry with `worker_id`) · link `Open Workers` (only for key/credit errors); `Upload another` stays the primary. Never switches by itself (4A). | S | high |
| 67d4 | **Waiting on a rate limit** (queued, `rate_limited_until`): status `Waiting · Groq rate limit`; box `Groq's rate limit is reached — this job resumes about 14:05.` / `2 of 6 parts are done and kept. Run on This Mac to finish it now on your own machine.`; header buttons `Run on This Mac` · `Cancel`; cost chip `≈ $0.02 so far · estimate`. | S | medium |
| 67e | **System → Models** (owner choice). **A (recommended)**: cloud is left out of the Models list; one line after the defaults: `☁ Cloud services aren't listed here: nothing is downloaded, and each cloud worker's model is set on its row in Workers.` **B**: a `Cloud` group under the local rows (`set per worker in Workers · nothing to download`) listing catalogue lines with `used by Groq` / `Add in Workers`, no size, no buttons. A is recommended: the Models block belongs to the local worker card (download, VRAM, Final/Live defaults), and B would repeat the Workers row and invite "why can't I make it Final?". | S | low |

Recommended review order: **67b1 → 67a1 → 67a2 → 67c2 → 67d1 → 67d3 → 67b2 → 67c3 → 67c1 → 67a3 → 67d2 → 67b3 → 67d4 → 67a4 → 67e**
(the row and the form first, because every other surface repeats their words).

## Behaviour notes for the build

- Cloud rows never show the Default radio, Dashboard, idle block, model banner or download; `GpuSharing`/`IdleBlock` skip `kind === "cloud"`.
- `job_default_worker` drives the switch (67b) and the first select option (67c3). Turning the switch off sets it to `null` (This Mac).
- New transcription with a cloud worker: the Live session is started with `worker_id = null` (F21); the Model select is not sent.
- The Translate task and Parakeet: when a cloud worker is picked the select disables `Translate` with `Runs locally` and hides the English-only engines (server 422 is the backstop).
- Retry with `worker_id` (67d3/67d4) uses the default local worker's id; the label names it (`Run on This Mac`, on Linux `Run on <default worker name>`).
- The cost chip appears only when `cost_usd_est` is not null; `≈ $0.00` is shown as `< $0.01`.

## Accessibility

- Model cards are a native radio group (`role=radiogroup`, labelled `Model`), arrow keys move between them; chips are text.
- The switch is `role=switch` with a visible label; the disabled switch keeps its reason as visible text.
- The privacy note is `role=note`; the failed box keeps `role=alert` (built).
- Phone: buttons 44 px, the form is one column, chips wrap, the Options sheet keeps the note in reading order before Microphone.

## Implementation checklist (frontend-dev, after the owner's yes)

1. `types.ts`: `WorkerKind += "cloud"`, `provider`, `cloud {privacy_note, usd_per_hour, timestamps, deprecated?, last_test_at, rate_limited_until}`, statuses `no_key` / `rate_limited`; settings `job_default_worker`; job `cloud_provider`, `cloud_model`, `cost_usd_est`, `timestamps_approx`.
2. `WorkerSetup.tsx`: third chooser card + view `cloud` → new `CloudWorkerForm` (reuse `.wform`, `.seg`, `.field`, `.tres`, `SaveButton`); catalogue from `GET /api/workers/cloud/catalogue`; `key_from_provider` when the checkbox is ticked.
3. `Workers.tsx`: `KIND_TAG.cloud`, a `CloudRow` branch in `WorkerRow` (status words above, switch, privacy line, no radio/dashboard/banner); routing legend suffix; the who-uses-what line.
4. `WorkerSelect`: optgroups; disabled cloud rows with reason; `NewTranscription.tsx`: model read-only box, note, Live hint, summary; `liveSession.ts` sends `null` for cloud.
5. `JobCard.tsx`: chips in `.qline`, `Run on This Mac` (Ended + Queued), sentence map for `cloud_auth` / `cloud_quota` / `cloud_unavailable`.
6. `Models.tsx`: option A line (or B group) per the owner's answer.
7. Shared CSS: `.ktag.cloud`, `.cloud-note`, `.jchip{,.cloud,.warn}` with the tokens above (copy from `changes/67-cloud.js`, renamed without the `p67-` prefix).
8. Tests (vitest): cloud row has no Default radio and no Dashboard; switch posts `job_default_worker`; select groups render and a no-key row is disabled; picking cloud hides the Model select and shows the note; Live start sends `worker_id: null`; failed cloud job shows Run on This Mac and calls retry with the local id; approx chip only when `timestamps_approx`; `scrollWidth == 390` at phone width. The Playwright review script stubs `/api/workers/*/test` (never a real key).

## Open questions

1. 67e: option **A** (left out, one line) or **B** (Cloud group)?
2. Price wording: `~$0.04 per hour of audio` on the row and the note (recommended), or per minute?
3. 67d3: show `Open Workers` next to Run on This Mac for key/credit errors (recommended), or only the sentence?
4. 67b: the name defaults to the service (`Groq`); OK, or include the model (`Groq · turbo`)?
