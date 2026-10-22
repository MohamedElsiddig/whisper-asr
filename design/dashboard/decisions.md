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
