# Worker dashboard — statistics only (change #53)

Status: **shipped 2026-10-27** — the design below is kept as approved; **§0** records every place the
build differs. Mockup: `mockups/53-stats-only.html`. Captures: `review/53/` (CURRENT = the deployed
dashboard, NEW = this design, true 2×).
Owner order, 2026-10-27: keep statistics only, logo links to the main app, token field, speed at 2 Hz,
graceful states. Owner decisions override this file.

---

## 0. Shipped as (2026-10-27) — where the build differs from the design

The design was reviewed before the backend contract was final. What is live at `:9000` today:

| Topic | Design above | Shipped |
|---|---|---|
| `/api/stats` | 0.5 s, KPI + `series` | 0.5 s, plus additive `active`, `gpu`, `loaded_models`, `queue`, `uptime_s` |
| `/api/system` | **1 s** (§5) | **10 s** — the GPU/model block does not need 2 Hz and `nvidia-smi` is not free |
| Finished-job window | 24 points | **30** points (the worker's `SERIES_MAX`); the legend counts what it drew |
| `/api/stats.gpu` | a live GPU block | **cache-only** and may be `null` until the first `/api/system` sample; the page falls back to the system block and shows `—` until known |
| GPU freshness | not in the design | `/api/stats.gpu_sampled_at` (epoch seconds, or null): older than 30 s, the VRAM/temperature values are dimmed, titled `GPU sampled N ago` and noted as `N old` on the tile's label row; the pill drops the temperature. No banner, never `0 GB`/`0 °C`. |
| Token probe | "saved on submit" | the typed token is sent by **one** probe request only (the 2 Hz feed keeps the stored token); a rejected/unchecked draft leaves the live page up, the panel open with the copy and a toast |
| Token storage | implied saved on submit (§6) | **only after a `200` proves it**: the typed value is a draft sent as `X-Worker-Token`, and a rejected paste never overwrites a working token |
| Rejected gate | field focused and **empty** (§6) | field focused and **still holding the typed value** (owner, 2026-10-27) — easier to fix a typo |
| Rail | Open console **and API reference (`/docs`)** (§3.5) | **Open console only**: `/docs` and `/openapi.json` are behind `WORKER_TOKEN` and a plain `<a>` cannot send the header |
| `active` shape | `{job_id, audio_s, elapsed_s}` (§7) | `{job_id, source, model, task, phase, started_at, audio_s, done_s, elapsed_s, speed, sampled_at}`; `phase="loading"` has no rate |
| Chart animation | 180 ms transform transition (§5) | no easing: the live point is redrawn per sample, guarded by a fixed grow-only domain and change keys so history never rescales |
| Chart header | 48 px implied (§8) | fixed **48 px** so the `transcribing` chip cannot reflow the plot |
| `/api/stats` failures | 3-strike unreachable | same, and **a paint/parse failure counts as a failed sample** — the feed keeps ticking and the page degrades to "stale", never to a dead feed with a `Live` badge |
| `aria-live` | nothing at 2 Hz (§5) | the live rate is announced **once per job** (job id changes), not per integer crossing |

---

## 1. What this page is

`http://<worker>:9000/` is a **status board for one GPU box**, not a transcription app. It answers three
questions in one look: *is the box healthy, how fast is it, and how much has it done today*. Transcription
happens in the console on `:8010`; this page only reports.

**Removed, and not to be reintroduced anywhere** (they exist in today's page): dropzone, file picker,
Record/mic UI, `POST /api/jobs`, the transcript result card and its exports, the request log table, job
rows, the History panel, the Transcribe/History nav items, and the whole `#/hash` router.
The System panel is also gone *as a panel*: its model/GPU facts move into the Hardware card below, so
nothing of it is lost.

Kept, per the order: throughput, GPU memory, audio processed today, the processing-speed chart, model/GPU
info, the health pill, the theme toggle.

Today's page is **broken with the token gate on**: `WORKER_TOKEN` is set on the worker, the page sends no
token, so every `/api/*` call is 401 and each tile reads "—". It also renders all three views at once —
`.panel{display:flex}` and `.grid{display:grid}` beat the `hidden` attribute, so History and System stack
under the Transcribe view and the page clips at the viewport. Both are visible in the CURRENT capture and
both must be gone from the rebuild.

---

## 2. Who, where, how wide

One person (the owner) checking the box from the console's machine, a laptop, or a phone. Same shell as the
shipped dashboard: 232 px rail, 60 px topbar, `--bg` page. Content is capped at **2000 px** and centred, so
a 2560-wide monitor does not stretch a 30-point line chart across the whole width; the stack is vertically
centred when it fits and scrolls from the top when it does not (`margin: auto` on the stack, not
`justify-content:center`, so nothing is ever clipped at the top).

* **Desktop ≥ 901 px** — rail + topbar + stack (tiles → chart → hardware), 18/22 px body padding, 14 px gaps.
* **Phone ≤ 900 px** — no rail (its brand link moves into the topbar), tiles 2-up with the third spanning
  both columns, chart 190 px tall, hardware card columns stack with horizontal dividers, 12 px padding.

The page never scrolls horizontally. At 390 px the layout is 390 px wide with no overflow (verified).

---

## 3. Blocks, copy and data source

Copy below is final; the engineer should not need to invent a string.

### 3.1 Topbar (60 px / 54 px phone)

| Element | Copy | Source |
|---|---|---|
| Brand (phone only; the rail holds it on desktop) | mark + **Whisper ASR** + `gpu-laptop` | `location.hostname` for the host line |
| Title | **Statistics** | static |
| Crumb | `gpu-laptop` | `location.hostname` |
| Sample tag | `sample data` | mockup only — **do not ship** |
| Live badge | **● Live** / **● Paused** | polling state, §5 |
| Model chip | `large-v3-turbo · float16` | `model` · `compute_type` |
| Health pill | **Healthy · 41 °C** / **Loading model** / **Token needed** / **Token rejected** / **Unreachable** | `status`+`loaded`+`temp_c`, or the token/network state |
| Token button | key icon + **Token** (icon only on phone) | opens the token panel, §6 |
| Theme toggle | moon icon | existing `asr-theme` localStorage |

The **brand/logo is a link to the console**: `http://${location.hostname}:8010/`, `target="_blank"` with
`rel="noopener"`, `title="Open the Whisper ASR console"`. Same host as the dashboard — never a hard-coded
IP. On desktop the rail brand is the link (an `↗` appears on hover/focus); on phone the topbar brand is.

### 3.2 KPI strip (one row of three)

| # | Label | Value | Unit | Sub-line |
|---|---|---|---|---|
| 1 | `Throughput` | `median_speed`, 1 dp | `× realtime` | idle: `median of the last 7 finished` · mid-job: `● live now · 12.4× median` |
| 2 | `GPU memory` | `vram_used_mb / 1024`, 1 dp | `/ 8.0 GB` | none — a 5 px bar shows used/total |
| 3 | `Audio processed` | `audio_s_today / 60`, 1 dp | `min today` | `14 jobs · 0 failed` |

Sources: `/api/stats` (`median_speed`, `audio_s_today`, `jobs_today`, `failed_today`) and
`/api/system` (`vram_used_mb`, `vram_total_mb`). Values use tabular figures. While a job runs, tile 1 turns
`--ok` and shows the live rate (see §7 for where that number comes from); everything else stays as it is.
No data: value `—`, sub `no finished jobs yet`; GPU block missing: value `n/a`, no bar.

### 3.3 Processing speed card

* Card height `clamp(320px, 42vh, 700px)`: 378 px on a 1440×900 laptop (the whole page then fits without
  scrolling — 840 px of body), 605 px on a 2560×1440 screen where the chart is the hero, 190 px on a phone.
* Header: **Processing speed** left; right: the chip **transcribing** (only while a job runs) and the note
  `× realtime`.
* Chart: 30 finished jobs, oldest → newest, y-axis 0 to a rounded ceiling in 5× steps, x labels `oldest` /
  `newest` inside the plot. Accent line + soft area fill (existing treatment).
* Legend: idle **`▬ 12.4× latest`** (square swatch) · running **`● 6.6× live`** (green, no square).
  Right side, always: **`peak 21.7× · last 30 finished jobs`**. The window is named; a finished-jobs value
  is never called "now".
* Data: `/api/stats` `series[]` (`speed`), `peak_speed` is `max(speed)` over the series.
* Empty (no finished jobs): chart area is blank, centred icon + **No finished jobs yet** +
  `Speed appears here after the first transcript.`, legend hidden, card collapses to 300 px so a fresh box
  does not show a 700 px void. If a job is running with no history: keep the card at 300 px and show
  `● 6.6× live` in the legend instead of the empty text.
* Hover/keyboard: the nearest job shows a tooltip — `12.4× · 3:41 audio` on line 1, `14:15 · meeting-part-3.m4a`
  on line 2. ←/→ move the cursor, Esc clears. The log table is gone, so this is where single-job detail lives.

### 3.4 Hardware & model card (one card, three columns)

| Column | Rows | Source |
|---|---|---|
| `GPU` | Card `NVIDIA RTX 4070` · Free `5.6 GB` · Utilisation `27 %` · Temperature `41 °C` | `gpu`, `vram_free_mb`, `util_pct`, `temp_c` |
| `Model` | Name `large-v3-turbo` · Device `cuda · float16` · Decoding `beam 5 · VAD on` · Loaded in VRAM `2 of 3` · Max upload `200 MB` | `model`, `device`+`compute_type`, `beam`+`vad`, `loaded_models`/`max_loaded`, `max_upload_mb` |
| `Runtime` | Queue `0 waiting` · Uptime `3 h 12 m` · Records kept `37` · Idle unload `after 10 min` · Models installed `3` | `queue`, `uptime_s`, `jobs_retained`, `idle_unload_min`, `models` |

Every row maps to a field that `/api/system` already returns — no new field, no "driver version", no
"device index". Missing value → `—` (never `n/a` inside a table). Column dividers are 1 px `--border`;
columns stack with a horizontal divider on phone.

### 3.5 Rail (desktop only)

Brand link → console · `THIS WORKER` → endpoint box (`OpenAI-compatible`, `gpu-laptop:9000/v1`) ·
`ACCESS` → a dot + `Token saved` (green) / `Token needed` (amber) / `Token rejected` (red) ·
bottom: **Open console**. No nav, no router.
**No `/docs` link** (shipped): the API reference sits behind `WORKER_TOKEN`, and a plain `<a>` cannot send
`X-Worker-Token`, so it only ever opened a JSON 401.

---

## 4. States (all seven must look deliberate)

| State | Topbar | Body |
|---|---|---|
| **Token needed** (first visit, no token stored, or a 401 with no token) | pill amber `Token needed`, no live badge, no model chip, token button hidden | gate card centred; everything else hidden |
| **Token rejected** (saved token, 401) | pill red `Token rejected` | gate card, title `Token rejected`, red field border, error line |
| **Loading** (token ok, first response not back) | pill neutral `checking` | tiles `—`, chart skeleton empty, hardware `—` (never a spinner over the whole page) |
| **Healthy / idle** | pill green `Healthy · 41 °C`, live `● Live` | full stack |
| **Mid-job** | as healthy | tile 1 green + live rate, `transcribing` chip, green live point |
| **Worker unreachable** (network/5xx, ≥ 3 failed polls) | pill red `Unreachable`, live badge hidden | amber banner + last values dimmed to 55 % |
| **No jobs yet** | as healthy | tile 1 `—`, tile 3 `0.0`, compact empty chart card |
| **Tab hidden** | live badge `● Paused` (muted) | unchanged; no requests |

Banner copy: **Can't reach the worker — showing values from 14:02:11.** + `Retrying every 2 s.`
+ a **Retry now** button at the right. Amber border/soft fill, text `--text`. It clears on the first
successful poll.

Empty/loading never uses "n/a" or "0" for a value it does not know: `—` + a line saying why.

---

## 5. Polling, visibility and smoothness (in UX terms)

* While the tab is visible the page refreshes itself twice a second: `/api/stats` every **0.5 s**,
  `/api/system` every **10 s** (GPU numbers do not need 2 Hz, and `nvidia-smi` is not free; the shipped
  `/api/stats.gpu` is the last cached block, so it may be `null` until the first system sample). No page
  reload, no button, no spinner after the first paint.
* The **live** badge says `Live` only after the first successful poll. During 1–2 failed polls nothing
  changes (a single dropped request is not an outage); on the **3rd** consecutive failure (~1.5 s) the pill
  flips to `Unreachable`, the banner appears with the time of the last good value, and values stop changing
  but stay readable (55 % opacity).
* A **401** stops polling immediately — a wrong token must not hammer the worker — and opens the gate.
* When the tab is hidden, all timers are cancelled on `visibilitychange`; the badge becomes `Paused`. On
  return: one immediate fetch, then resume. No catch-up burst.
* Smoothness: the chart point and the big numbers move with a 180 ms linear transition (SVG point positioned
  by `transform`, numbers use tabular figures) so a 2 Hz update reads as motion, not flicker. Under
  `prefers-reduced-motion: reduce` transitions and the live-point pulse are off.
* Nothing at 2 Hz goes into an `aria-live` region.

---

## 6. Token gate (auth is live: the page must ask)

**Gate card** (520 px max, centred in the body; the shell stays visible):

* Title: **Worker token needed**
* Primary action, top-right of the card: **Save token** — disabled until the field has text; label
  **Checking…** + disabled while verifying.
* Body: `This worker asks for its token before it reports anything. Paste it once — this browser remembers it.`
* Label: `WORKER TOKEN`; input `type="password"`, `autocomplete="off"`, `autocapitalize="off"`,
  `spellcheck="false"`, placeholder `Paste the token`, focused on open.
* Help line (with an info glyph): `It's the WORKER_TOKEN set on gpu-laptop. It stays in this browser only.`
* Enter submits. Success: gate disappears, stats load, toast `Token accepted — live data restored`.
* Rejected: title **Token rejected**, field border `--bad`, message `That token was not accepted. Check
  WORKER_TOKEN on the worker and paste it again.`, button **Try again**, field focused and **still holding
  the typed value** (owner, 2026-10-27: a typo is cheaper to fix than to retype).
  The saved token is never rendered again, not even masked — and it is not overwritten by a failed paste.
* Reachability failure during a save (not a 401): `Cannot reach the worker — check that it is running.`

**Working state — the quiet path.** The header `Token` button (key icon) opens a small panel:
`Worker token` + ✕, `A token is saved in this browser. Paste a new one to replace it.`, the same input,
**Save token** (primary) and a quiet **Forget token** link at the right. Forget clears the value, closes the
panel, and returns to the gate. The rail's `ACCESS` row mirrors the state (`Token saved`).

Storage: `localStorage["whisper-asr-worker-token"]`, sent as `X-Worker-Token` on every `/api/*` call.
The typed value is a **draft** until a probe returns `200`; only then is it written. A rejected or
unreachable save keeps the draft on screen and leaves the stored token untouched.
Never in a URL, never in the DOM, never logged.

---

## 7. The live rate (dependency to settle)

Today's `/api/stats` has no in-flight value, so "● N× live" cannot be computed client-side from it. Needed:
one extra block in `/api/stats`, e.g.

```json
"active": { "job_id": "…", "audio_s": 742.0, "elapsed_s": 112.4 }
```

**Shipped shape** (additive, 2026-10-27): `{job_id, source, model, task, phase: "loading"|"transcribing",
started_at, audio_s, done_s, elapsed_s, speed, sampled_at}`, `null` when the GPU is idle. `speed` is
`done_s / elapsed_s` over real segment ends and is `null` until there is a finished segment; `phase="loading"`
means "loading model" with no rate.

Client: `live = speed`, falling back to `done_s / elapsed_s` for an older worker, refreshed with each 0.5 s
poll; `null` until `elapsed_s ≥ 0.5` **and** `done_s > 0`.
If the block is missing (older worker), show the `transcribing` chip with no number and keep the legend on
`12.4× latest` — never invent a rate. The console (`web/src/components/SpeedChart.tsx`) already does exactly
this from a running job; the wording (`· live` / `· latest`) is matched to it.

---

## 8. Tokens, type and spacing

Reuse `worker/cuda/static/app.css` unchanged except where noted:

* Radius card 14, control 9–10, pill 999. Shadow `--shadow`. Border `--border`.
* Numbers: 38 px/600/-1 px (tiles), 13 px (kv rows), 11.5 px (legend/sub), 10.5 px uppercase/600 `.label`.
* Card header 14/16 px, height 48; tile padding 17/20; kv row padding 11 px 0 with a 1 px divider.
* Gaps: 14 px between blocks, 14 px grid gaps, 22 px page side padding (12 px on phone).
* Two token fixes required for AA (they also improve the console's look):
  * `--muted: #5f6b80` (was `#667085`, 4.47:1 on `--surface-2`).
  * add `--ok-ink`: light `#0f6c4a`, dark `#34d399`; green **text** (pill, live badge, live legend) uses
    `--ok-ink` — `--ok` on `--ok-soft` is only 4.18:1. Dots, bars and the big live number keep `--ok`.
  * `--muted-2` (`#8b95a7` = 3.0:1) is no longer used for any text; keep it for hairlines only.

---

## 9. Accessibility

* Every text/background pair in every state passes WCAG AA — measured, 14 combinations
  (7 states × light/dark): no findings (`audit-53.cjs`).
* Headings are real (`h1` title, `h2` per card). The chart is `role="img"` with
  `aria-label="Processing speed of the last 30 finished jobs; latest 12.4× realtime, peak 21.7×"`, updated
  only when the series changes (not at 2 Hz).
* Focus: 2 px `--accent` ring, 2 px offset on every control. The theme toggle and token button are real
  buttons with labels; the token panel closes on Esc and returns focus to its button.
* Status is never colour-only: the pill and the `ACCESS` row carry words, the banner carries text.
* Touch targets ≥ 44 px on phone (buttons 36 px tall + padding, icon buttons 34 × 34 with a 44 px hit area).
* No horizontal scroll at 390 px; the hardware card becomes a stacked list instead of a table.

---

## 10. Implementation checklist (frontend engineer, `worker/cuda/static/`)

1. **Rewrite `index.html`** to the structure in §3: rail (brand link, endpoint, access, 2 links), topbar,
   body = `.stack` (tiles → chart card → hardware card) + gate + banner. Delete `#view-transcribe`,
   `#view-history`, `#view-system`, the dropzone/result/log markup, and the `Trending`/nav/router.
2. **Delete from `app.js`**: the router, `upload()`, the MediaRecorder block, `pollJob`, `openJob`,
   `paintJob`, `loadLog`, `loadHistory`, the export/download handlers, paste-to-upload, `#/` hash handling.
   Keep: theme, formatting helpers, `apiFetch`/token handling (it exists in the working tree), chart drawing.
3. **Add `[hidden]{display:none!important}`** (or stop using `hidden` on things that have a `display`
   rule). This is the bug that currently stacks History and System under Transcribe.
4. **Polling**: `stats` 0.5 s, `system` 10 s, both stopped on `visibilitychange`, one immediate fetch on
   return, 3-strike unreachable, 401 stops and opens the gate. Keep `/api/*` requests cache-free.
5. **Chart**: draw from `series`, live point from `active` (§7) placed one slot right of the finished
   points with a dashed connector; 180 ms transform transition; tooltip + ←/→/Esc; empty + 300 px collapse;
   `role="img"` label as in §9. Size the viewBox to the element's client rect on load and resize.
6. **Token**: gate card + header panel with the exact copy in §6; `localStorage` key
   `whisper-asr-worker-token`; `X-Worker-Token` on every call; never re-render the saved value.
7. **Brand link**: `href = "http://" + location.hostname + ":8010/"`, `target="_blank"`, `rel="noopener"`.
8. **Tokens**: apply the `--muted` change and add `--ok-ink`; drop `--muted-2` from text.
9. **Tests to add** (`worker/cuda/tests` style, no browser): the value formatters (`12.4×`, `5.6 GB`,
   `92.4 min today`, `3 h 12 m`, `after 10 min`), the 401 → gate path, the 3-strike unreachable timer, the
   visibility pause, and that `index.html` contains **no** `type="file"`, no `mediaDevices`, no
   `#view-history`, no `Request log`. A DOM smoke test asserting exactly one `<h1>` and three `<h2>`.
10. **Verify by hand**: 2560×1440 and 390×844, light and dark, with (a) no token, (b) a wrong token,
    (c) the right token, (d) the worker stopped, (e) a job running, (f) a fresh worker with no jobs.

**Not in scope** (and must not sneak back in): transcription, uploads, recording, job rows, history,
transcript text, queue controls, model download/unload, restart buttons.

---

## 11. Open questions

1. **The live number needs one backend field** (§7). Recommendation: add `active` to `/api/stats` in the
   same stage; without it the page can only say `transcribing`.
2. **Audio unit above an hour.** Right now the tile is always minutes (`92.4 min today`), which gets awkward
   at `340.2 min`. Recommendation: keep minutes under 60 and switch to `1 h 32 m` from 60 min up.
3. **Token scope.** The token is per browser (localStorage), so the phone asks again the first time.
   Recommendation: keep it that way for this stage; a worker-set cookie is a backend change and the shell
   is public.
