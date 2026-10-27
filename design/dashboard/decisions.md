# whisper-asr dashboard — decisions

One line per change. Owner decisions override this file and the spec.
Reviewed at: 1440×900 desktop, 390×844 phone, light and dark.

## Directions on the table

| # | Direction | What it is | Effort | Status |
|---|---|---|---|---|
| D1 | Console | Left rail, upload card, transcript + stats, system and recent in right column | M | superseded by D4 |
| D2 | Drop-first | No chrome: one large drop target, transcript under it, compact history | S | not chosen |
| D3 | Operations board | KPI tiles, speed chart, request log; upload is a side panel | M | merged into D4 |
| D4 | Console + Operations (AC) | A's shell and upload-first flow, C's KPI strip / speed chart / request log folded in | M | **approved 2026-10-20** |

## Change log

1. **D4 approved (owner: "Combine direction A and C").** Direction A is the base: left rail
   (Transcribe / History / System / API), upload card, transcript + stats, export buttons,
   endpoint box. Direction C is folded in rather than stacked: its four KPI tiles become a
   strip above the work area, and its speed chart + request log replace A's "System" card and
   5-row Recent table. C's separate Runtime card is dropped — container/device/queue/uptime
   move to one thin runtime line so the page fits 1440×900 without scrolling.
   Mockup: `mockups/dir-ac.html`, sheet: `review/direction-ac.png` (1480 KB) and
   `review/web/direction-ac-sm.jpg` (235 KB).

2. **Fixed during capture:** the request-log table overflowed the 340 px column by 44 px
   (audit reported `TABLE right:1484` at vw 1440). Cause: intrinsic min-content width of the
   file-name column. Fix: `table-layout: fixed` plus explicit column widths and ellipsis on
   the name column. Re-audited clean.

## Verified before sending

- 1440×900 light + dark: `overflowX: []`, `clipped: []`, `docW 1440`, `docH 900`,
  bottom of last card 884 px (16 px margin left).
- 390×844 light + dark: `overflowX: []`, `clipped: []`, `docW 390`, phone capture 390 px wide
  (not wider than the viewport), page scrolls to 1383 px as expected on phone.
- Fonts: 43 faces present, 6–10 loaded, zero failed requests. Arabic resolves to
  **Noto Sans Arabic** by CDP `CSS.getPlatformFontsForNode` with 256 glyphs, custom font —
  not a system substitution.
- No sibling overlap: -12 px between stacked cards in both columns (12 px gaps).

## Rejected

Nothing yet.

## 2026-10-20 — review capture resolution (owner)

Owner asked for 2K. Desktop captures are now **2560×1440 at deviceScaleFactor 1** (true QHD,
not a downscale) and the composed sheet is 2560 px wide. Script: `capture-2k.js`; output
`review/direction-ac-2k.png` (2560×2656) plus `review/web/direction-ac-2k-sm.jpg` for chat.
Re-audited at 2560: no overflow, no clipping, Arabic still resolves to Noto Sans Arabic (257
glyphs). Open question 1 is therefore answered: the target viewport is 2560×1440.

## 2026-10-22 — as built (record, not a new decision)

The dashboard was implemented and is serving at `/` from `worker/cuda/static/` (10.9 KB HTML + 19.8 KB
JS, no build step): KPI strip, speed chart, job log, upload and mic capture, history in
`data/jobs.jsonl` (`JOBS_MAX=500`). Backed by `GET /api/system`, `/api/stats`, `/api/jobs`
(POST/GET/GET id/export/DELETE) in `worker/cuda/server.py`. The source is now vendored in this repo;
the homelab origin is frozen. No CORS, no auth.

## Open questions (2 remain)

1. ~~**Real viewport width.**~~ Answered 2026-10-20: 2560×1440 (2K). Layouts are tuned to it.
2. ~~**History across restarts.**~~ **Answered by the build (2026-10-22):** persists in the `./data`
   bind (`data/jobs.jsonl`, `JOBS_MAX=500`), so it survives `docker compose down`.
3. ~~**Mic recording** in the browser (MediaRecorder → upload), or file upload only?~~ **Answered by
   the build:** `MediaRecorder` + `getUserMedia` (`static/app.js`), alongside file upload.
4. **Default theme** — dark or light? *(still open; recommendation: match the React console's default)*
5. **Exposure** — served at `/` on the laptop endpoint only, or also proxied through the Pi's
   Caddy under a hostname? *(still open; recommendation: LAN only, no Caddy — `/api/jobs` returns
   transcripts and the worker has no auth)*

---

## 2026-10-27 — #53 statistics-only worker dashboard (owner-ordered)

> **Numbering:** this change was first filed as #45 and renumbered **#53** before the commit, because #45 is
> the P8 mic-bubble/pill pass (`docs/HANDOFF.md`, "Numbering: #45 the pill/bubble pass"). Files and capture
> names follow #53 (`mockups/53-stats-only.html`, `review/53/`, `capture-53.js`, `audit-53.cjs`).

The owner's order, verbatim in intent: the dashboard at `:9000` keeps **statistics only**; the
logo/name opens the main app; a **worker-token field** is required because `WORKER_TOKEN` is live;
processing speed refreshes at **2 Hz** and pauses when the tab is hidden; every state must look
intentional. Scope was not negotiated and no features were added.

**Kept:** throughput (median × realtime), GPU memory, audio processed today, the processing-speed
chart, model/GPU info, the health pill, the theme toggle.
**Removed everywhere:** dropzone, file picker, Record/mic UI, `POST /api/jobs`, transcript result card
and exports, request log, job rows, History panel, the whole `#/` router, and the Transcribe/History
nav items. The System *panel* is gone; its model/GPU facts live in the Hardware card now, so nothing is
lost. Transcription happens at `:8010`.

Design: `spec-stats-only.md`, mockup `mockups/53-stats-only.html` (`?theme=dark`, `?state=gate|rejected|
unreachable|empty|live|paused`, sample data labelled "sample data"), captures in `review/53/`.

### What the design decides (no owner answer needed)

* **Shape** — rail (brand → console, endpoint, access, two links) + topbar + one centred 2000 px stack:
  3 KPI tiles → full-width speed chart (hero; `clamp(320px, 42vh, 700px)`, so a 1440×900 laptop fits the
  whole page and a 2K screen gets a ~605 px chart) → one "Hardware & model" card with three columns.
  No nav, no tabs, no second page. Phone drops the rail; the brand link moves to the topbar.
* **One signal per fact** — the health pill owns health, the live badge owns polling, the banner owns
  "these numbers are frozen". `Status` tile, `Offline` badge and `Token required` tile from today's
  page are gone (they said the same thing three times).
* **Speed wording matches the console** (`web/src/components/SpeedChart.tsx`): `● 6.6× live` while a job
  runs, `12.4× latest` when idle, and the window is always named (`peak 21.7× · last 30 finished jobs`).
  A finished-jobs value is never called "now".
* **Token gate** — a centred card (not a popover over broken tiles) with Save top-right; the quiet
  change/forget path stays in the header `Token` panel.
* **Empty state** — the chart card collapses to 300 px with one sentence instead of a 700 px void.
* **Two AA fixes** (they also apply to the console): `--muted` darkened to `#5f6b80` (was 4.47:1 on
  `--surface-2`) and a new `--ok-ink` for green *text* (light `#0f6c4a`; `--ok` on `--ok-soft` is 4.18:1).
  `--muted-2` is no longer used for any text. Audit: `audit-53.cjs`, 7 states × light/dark, no findings.

### Shipped as (2026-10-27, after QA + review)

Recorded so the design and the page do not drift again — `spec-stats-only.md` §0 carries the same table:

* **Cadence** — `/api/stats` 0.5 s (one request in flight, 4 s `AbortController`, 0.5→1→2→4→8 s backoff);
  `/api/system` **10 s**, not the 1 s this entry assumed. No `/health`, no `/api/jobs`, no `/docs` link
  (`/docs` is behind `WORKER_TOKEN` and a plain `<a>` cannot send the header).
* **Window** — 30 finished jobs (`SERIES_MAX`), not 24; the legend names what it drew.
* **`gpu`** — `/api/stats.gpu` is the worker's **cached** block and may be `null` until `/api/system`
  fills it; the page falls back to the system block and shows `—` until known (never `0 GB`/`0 °C`).
* **`active`** — `{job_id, source, model, task, phase: loading|transcribing, started_at, audio_s, done_s,
  elapsed_s, speed, sampled_at}`, `null` when idle; `phase="loading"` shows "loading model" with no rate.
* **Token** — the typed value is a **draft** (`X-Worker-Token`, never in `localStorage`) and is stored only
  after a probe returns `200`; a rejected or unreachable save keeps the draft on screen and leaves the
  working token untouched (QA found the old order destroyed it). Rejected keeps the typed value, not an
  empty field.
* **Robustness** — a paint/parse failure counts as a failed sample: the feed keeps ticking, the page
  degrades to "stale" with the banner, and the badge never claims `Live` for frozen numbers. Malformed
  `series` entries are filtered, not trusted.
* **Chart** — grow-only y-domain per session; the finished layer is keyed on series + box + domain + live
  slot, so a live sample that grows the domain cannot leave the history drawn against the old gridlines.
  Header fixed at 48 px so the `transcribing` chip cannot reflow the plot.
* **`aria-live`** — the live rate is announced once per job (job id change), never per integer crossing.

### Token flow and GPU freshness (2026-10-27, final round)

* **The draft is per-request, not global** — the typed token is passed explicitly to the probe only
  (`probeToken` → `apiFetch(..., {token, quiet})`), so the 2 Hz feed keeps using the stored token and a
  wrong paste can never blank the dashboard or flip the pill while it is being checked.
* **A wrong paste is visible where the owner is typing** — the panel stays open with the draft and
  `That token was not accepted — still using the saved one.` plus a toast; the live data and the
  `ACCESS` row (`Token saved`) stay truthful. A network failure reads
  `Couldn't check that token — still using the saved one.` Only a rejection with no working stored token
  opens the gate. Forget token lands focus on `#gate-input` (the token button is hidden behind the gate).
* **`gpu_sampled_at`** (epoch seconds, or null) — when `/api/stats.gpu` is older than 30 s the VRAM and
  temperature values are dimmed, carry `GPU sampled N ago` as a title and `N old` on the tile's label row
  (so the tile never reflows), the health pill drops its temperature, and nothing is ever rendered as
  `0 GB`/`0 °C`. No banner: the feed's own health state owns that.

### Capture note (honest provenance)

CURRENT is the dashboard **as deployed** — commit `ac5d085`'s `static/` files served from a frozen copy
with every `/api/*` call proxied to the live worker on `:9000`, so the 401s and the empty tiles are real.
`http://localhost:9000/` itself was not screenshotted because another agent was rewriting
`worker/cuda/static/*` between 16:05 and 16:20 (the live page was a half-migrated build). Both captures
are true 2× (`deviceScaleFactor: 2`, composed at native pixel width, never downscaled):
desktop 10360×3155, phone 1680×4117, states 5240×6948.

The CURRENT capture also exposes two defects that the rebuild removes: `hidden` is defeated by
`.panel{display:flex}` / `.grid{display:grid}` (History and System render under Transcribe and the page
clips at the viewport), and at 390 px the log table overflows the page horizontally.

### Open questions (3)

1. ~~**`active` in `/api/stats`.**~~ **Shipped** — `/api/stats.active` carries
   `{job_id, source, model, task, phase, started_at, audio_s, done_s, elapsed_s, speed, sampled_at}` and the
   page shows `● N× live` from it (`phase="loading"` shows "loading model" with no rate). Kept here so the
   question is not reopened: the live rate never comes from the finished-job window.
2. **Audio unit above an hour.** Always-minutes gets awkward at `340.2 min`. Recommendation: minutes
   under 60, `1 h 32 m` from 60 min up.
3. **Token scope.** Per browser (localStorage), so the phone asks once. Recommendation: keep it — a
   worker-set cookie is a backend change and the shell is public.
