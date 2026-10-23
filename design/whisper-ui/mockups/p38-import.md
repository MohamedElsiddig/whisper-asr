# #36 Transcribe from a link — spec (proposed, awaiting owner)

P3.8 · **S4**. Design only; no production file was touched (`web/`, `app/`, `worker/` untouched, containers not
restarted). Owner decisions live in `../decisions.md`; the owner's answers override this spec.

| | |
|---|---|
| Sheet | `p38-import.html` (light/dark toggle; `?theme=dark` pins it) |
| Prototype | `../changes/36-import.js` (injected into the real console, `window.__S`) |
| Captures | `../review-out/p38-import/` (2560×1440 and 390×844, 2×, light + dark) |
| Tools | `../tools/link-review.cjs` (entry, options, dialog, job, history, settings), `../tools/link-sheet.cjs` |

**Every title, duration, size and error in every image is sample data** — no link was fetched for this review (the
script makes no network call), and the transcript of the owner's real job is blurred or left out of every capture. The
shell, cards, tokens and classes are the real ones; the dialog and the fetching state are the proposed components.

---

## 1 · What this is

Today the only way in is a file: drop it or record it. A talk, a podcast episode or a lecture that lives at a URL has
to be downloaded in another app first — which is the step this change removes.

Paste a link in the **New transcription** card; the app resolves the title, length and size, and on **Transcribe** it
fetches the audio with `yt-dlp` **inside the Docker app** (not on the host, not on the GPU worker), then the job runs
exactly like a dropped file: same queue, same worker, same transcript, same History row.

Who uses it: the owner, mostly on the laptop, occasionally on the phone. At a glance they need: **is this the right
video, how long is it, and is it downloading?** Everything else (site label, size, version) is secondary.

Not in this change: playlists (one item per link), subtitles or chapters as metadata, cookies / signed-in sites,
re-encoding, and any upload of the audio off this machine.

## 2 · Entry point — recommendation

**A · a third button in the existing actions row, `From a link`, next to `Choose file` and `Record`.** Recommended.

| | Today | New |
|---|---|---|
| Desktop row | Choose file (primary) · Record | Choose file · Record · **From a link** (ghost, link icon) |
| Row width @2560 | 199 px | **325 px** (height 31, unchanged — the drop zone stays 369 px) |
| Phone @390 | two buttons, 214 px, one row | two buttons on row 1, **From a link full width on row 2** — 298 × 94 |
| Card height @390 | 879 px | **933 px** (+54) |

Why a button rather than a menu item: the three ways in are peers (a file, a recording, a link), the card has room on
desktop, and a menu would hide the new path behind a click on a control the owner uses for the *old* path. The link
icon is a new sprite symbol (`i-link`), 14 px, `--muted` until hover.

The phone is the only place that needs a decision: three 40 px buttons do not fit in 306 px of drop zone, so A wraps
the third onto its own full-width row (44 px, the app's phone button height). **B** — a `From a link` text link under
the buttons — is drawn next to it in `36b-options-phone-light.png`: +44 px instead of +54, no button box, and it reads
as a secondary path rather than a peer.

Rejected: an icon-only button (a chain glyph alone is not self-explanatory, and 36 px is under the 44 px phone
target); a split `Choose file ▾` menu (hides the primary action's own behaviour behind a menu); a field permanently
visible in the card (it would push the recorder options down on every visit for a feature used occasionally).

## 3 · The dialog

A centred modal on desktop (520 px wide), the app's existing bottom-sheet pattern on a phone (`≤700 px`, the same
treatment the model picker already uses: grabber, 16 px top radius, backdrop `rgba(10,14,22,.45)`).

```
┌ Transcribe from a link                                        ✕ ┐
│ [🔗 https://www.youtube.com/watch?v=…                    Clear] │  44 px, --btn-border
│ YouTube, Vimeo, SoundCloud, or a direct audio file.            │  11.5 px, faint
│ ┌ ───────────────────────────────────────────────────────────┐ │
│ │ ♪  YOUTUBE                                                │ │  preview, --inset
│ │    Conference talk                │ │  13.5 px, 2-line clamp
│ │    48:12 · ~44 MB                                          │ │  12 px, faint
│ └ ───────────────────────────────────────────────────────────┘ │
│ Only download content you have the right to use. The audio is  │  11.5 px, faint
│ fetched on this machine and never uploaded.                    │
│ yt-dlp 2026.10.10                        [ Cancel ] [ Transcribe ] │
└────────────────────────────────────────────────────────────────┘
```

| | 2560×1440 | 390×844 |
|---|---|---|
| Dialog | 520 × 340 (empty) → 520 × ~430 (resolving / preview) | bottom sheet 390 × 393 |
| Field | 486 × 44, 14 px | 356 × 48, **16 px** (no iOS zoom) |
| Preview card | 486 × 79 | 356 × 97 (title wraps) |
| Buttons | 31 px: Cancel 84 · Transcribe 92 | **46 px**: Cancel 96 · Transcribe fills |
| Legal line | 2 lines, 33 px | 2 lines, 33 px |

Rules:

- **One primary action per view**: `Transcribe` (disabled until a link resolves, `Try again` only where retrying can
  work — bot check, network). `Cancel` is secondary, never primary.
- **The helper line never changes** (“YouTube, Vimeo, SoundCloud, or a direct audio file.”). State is carried by the
  area below it (skeleton / preview / error), so no text moves under the cursor.
- **The URL field keeps the URL** in every error state, so the owner can fix a typo instead of re-pasting. On
  `invalid` the field border turns `--red` and the error is `aria-describedby`-linked.
- **`Paste` / `Clear`** is one 32 px text button inside the field (36 px on a phone): `Paste` when empty (clipboard
  API, inside the click), `Clear` when filled.
- **`yt-dlp` version** bottom-left in the footer, mono 11 px `--faint` (5.40 light / 5.94 dark). It is the one number
  that matters when a site breaks, and it stays out of the way. Hidden on a phone — the footer has two 46 px buttons
  to hold.
- **Legal line** above the footer, always visible (not behind a disclosure): one sentence of permission, one of
  privacy, both true — the audio is fetched on this machine and never uploaded.
- Keyboard: `Enter` in the field resolves, `Esc` closes, focus moves to the field on open and returns to
  `From a link` on close; the dialog is `role="dialog" aria-modal="true"` with a focus trap.
- No favicon and no thumbnail: they would be network requests to the site from the app, and the site label plus the
  title already answer “is this the right one?”.

## 4 · After Transcribe

The job is created immediately with `status="fetching"` — a real job with a real id, so it survives a reload and shows
up in History like any other.

**Job area (Transcribe)** — the shipped `.card.job` anatomy, a new header word and one new body block:

```
♪  conference talk.m4a                         [ Cancel ]
   ● Fetching · youtube.com · 48:12
   Downloading… 43%   · 19 MB / 44 MB · ~12 s left
   ▓▓▓▓▓▓▓▓▓▓▓▓▓▓░░░░░░░░░░░░░░░░░░░░░░░░
   Then it joins the queue like any other recording.
```

- Status word `● Fetching` in `--amber` — the same colour as `● Running`, so colour is never the only signal.
- `youtube.com` sits where a worker name sits on other jobs; the filename is the resolved title, so the job reads
  normally once it is done.
- Progress reuses the upload card's markup (`.prog` line + `.pbar`), not a new pattern: `Downloading… 43%` bold,
  `· 19 MB / 44 MB · ~12 s left` in mono, `role="progressbar"` with `aria-valuenow`, text throttled to ~5 % so a
  screen reader is not spammed.
- `Cancel` is the same `.btn.sm` the queued card uses; cancelling keeps the job with `status="cancelled"` and the copy
  `The download was cancelled. Nothing was saved, and no transcript was made.`
- Then `Queued · #2` and `● Running` are the shipped states — nothing new to review there.

**History** — one status vocabulary: `fetching · 43%` where a running job says `running · 43%`, in `--amber` with the
dot, and `Cancel` + `Open` in the actions cell (a stuck fetch should be cancellable without opening the job).
Language shows the requested **Auto** until the worker detects one.

**Queue** — a fetching job is *not* in the queue list (it has no audio yet); it enters `Queued · #N` when the download
finishes. Nothing in `QueueList` changes.

## 5 · States

| State | What the dialog / card shows |
|---|---|
| **Empty** | placeholder `Paste a link`, `Paste` button, helper line, legal line, `Transcribe` disabled. |
| **Resolving** | the field keeps the URL; the preview area is a skeleton (36 px tile + 3 bars, `li-pulse` 1.3 s, `prefers-reduced-motion` → static) and `Looking up the link…` with the app's `.spin`; `Transcribe` disabled. |
| **Preview ready** | site label, title (2-line clamp), `48:12 · ~44 MB`; `Transcribe` enabled. Direct file links say `DIRECT AUDIO` and the exact size without `~`. |
| **Invalid URL** | field border `--red`, `That doesn’t look like a link. Paste the whole address, starting with https://`; `Transcribe` disabled. |
| **Unsupported site** | `No audio at that link. Try a YouTube, Vimeo or SoundCloud page, or a direct audio file.` |
| **Private / removed** | `This video is private or has been removed.` |
| **Needs sign-in** | `This one needs a signed-in account, and sign-in isn’t supported. Download the file and upload it instead.` (no cookies, by design — a cookie jar in the app is a session on the owner's account). |
| **Bot check** | `YouTube is asking this machine to confirm it isn’t a bot. Try again in a few minutes — a newer yt-dlp usually fixes it.` + `Try again`. |
| **Too long** | `That’s 4 h 12 min. Links are limited to 3 hours — download the file and upload it instead.` |
| **Too large** | `That file is about 1.6 GB. Links are limited to 1 GB — download it and upload it instead.` |
| **No audio track** | `This video has no audio track.` |
| **Network** | `Couldn’t reach YouTube. Check this machine’s connection and try again.` + `Try again`. |
| **Downloading** | the fetching card (§4). |
| **Cancelled** | `Cancelled` header + `The download was cancelled. Nothing was saved, and no transcript was made.` + `Delete` / `Upload another`. |
| **Disabled in Settings** | the entry button is **not drawn**; the Settings row says `Off hides “From a link”.` Alternative drawn: the button stays, disabled, with `Link import is off — turn it on in Settings` under the actions (`36g-off-phone-*.png`). |
| **Long URL** | the field scrolls horizontally, the value is never truncated in the DOM; the preview title clamps at 2 lines with `title` on the element. |

Every error is **inline in the dialog**, never a toast: it is the answer to the thing the owner just did, and it stays
until the URL changes. All errors are `role="alert"`; the resolving state is `aria-busy="true"`.

## 6 · Copy

Verbatim in the sheet §6. The two sentences that carry the policy:

> **Only download content you have the right to use. The audio is fetched on this machine and never uploaded.**

Short labels: `From a link` · `Transcribe from a link` · `Paste a link` · `Transcribe` · `Cancel` · `Fetching` ·
`Downloading… 43%` · `fetching · 43%` · `Link import`.

## 7 · Phone

- The dialog is a bottom sheet; the entry is a full-width second row (§2).
- Nothing is under 44 px: buttons 46, field 48, `Paste` 36 (inside the field, the field is the target).
- `document.scrollWidth` is 390 in every capture — no horizontal scroll, no new chrome.
- The version line is hidden; the legal line stays (2 lines).

## 8 · Settings

`System → Storage & access → Settings`, under **Quiet speech**, above **Live transcript by default**:

> **Link import** `[✓ On]` Fetch the audio from a link on this machine with yt-dlp · up to 3 h / 1 GB. Off hides
> “From a link”.

It saves with the card's existing `SaveButton` (`dirty` + save-on-submit), like every other row — no save-on-click.
Default **On**. Turning it off is the whole feature switch: no button, no dialog, no API call.

## 9 · Backend contract (proposal for the backend owner)

```
GET  /api/link/resolve?url=…            (or POST, to keep long URLs out of the access log)
→ 200 { site: "YouTube", title: "…", duration_sec: 2892, bytes_approx: 46137344, audio: true }
→ 422 { code: "signin_required" | "removed" | "unsupported" | "too_long" | "too_large" | "no_audio"
               | "invalid_url" | "bot_check" | "network", message: "…", retryable: false }

POST /api/jobs/link  { url, language, worker_id, model }
→ 202 { id, status: "fetching", filename, source: "link", url, site, duration_sec, bytes_total }
DELETE /api/jobs/{id}/cancel           (existing) → status "cancelled", temp file removed
```

- **SSRF guard**: `https` only; resolve the host and reject loopback / link-local / private / unique-local ranges;
  re-check on every redirect, cap redirects at 5; no `file:`, `data:`, `ftp:`.
- **Caps**: `--match-filter "duration <= 10800"` and `--max-filesize 1G`, plus a wall-clock timeout on the extractor.
  Audio only (`-x --audio-format m4a`), one item (`--no-playlist`).
- **Progress**: the existing SSE `job` event carries `status: "fetching"`, `progress` (0–1) and `bytes_done` /
  `bytes_total`; the client throttles the text to 5 % steps.
- **Version**: `yt-dlp --version` once at boot, exposed on `/api/health` as `ytdlp_version` (the dialog footer reads it).
- **Cleanup**: a cancelled or failed fetch deletes its temp file; the 3 h / 1 GB caps are checked twice (metadata and
  after the download), because `filesize_approx` is only an estimate.
- **Settings**: `link_import: bool` (default true), `link_max_hours: 3`, `link_max_gb: 1`.

## 10 · Frontend checklist

- `components/Icons.tsx` — new `i-link` symbol (chain, 24 grid, stroke 1.8) and `"link"` in `IconName`.
- `components/NewTranscription.tsx` — third action `From a link` (`.btn.ghost.li-open`), hidden when
  `settings.link_import === false`; opens `LinkDialog`; on success calls the existing upload/job path with
  `source: "link"`.
- `components/LinkDialog.tsx` (new) — state machine `idle | resolving | ready | error(code)`, 250 ms debounce on
  paste-only, `Enter` resolves, `Esc` closes, focus trap + focus restore, `aria-modal`, `aria-busy`,
  `role="alert"` errors, clipboard `Paste`, `Clear`.
- `lib/link.ts` (new) — `looksLikeUrl()`, `siteLabel(url)` (`YouTube` / `Vimeo` / `SoundCloud` / `DIRECT AUDIO`),
  `errorCopy(code)` map (the table in §5, one place), `fmtApprox(bytes)` (`~44 MB`, `1.6 GB`).
- `components/JobCard.tsx` — `case "fetching": return <FetchingCard job={job} />` (header word `● Fetching`,
  `.li-prog` body, `CancelButton`); `EndedCard` gets the cancelled-fetch copy when `source === "link" && !audio_sec`.
- `pages/History.tsx` — `StatusCell` handles `fetching` (`fetching · {pct}%`, amber dot) and the actions cell gets
  `Cancel` + `Open` for that status.
- `api/types.ts` — `JobStatus` + `"fetching"`; `Job` + `source`, `url`, `site`, `bytes_done`, `bytes_total`,
  `fetch_error`; `Settings` + `link_import`, `link_max_hours`, `link_max_gb`.
- `pages/System.tsx` — the `Link import` row in `SettingsCard` (§8).
- Styles — the `.li-*` block in `changes/36-import.js` (dialog, preview, skeleton, error, legal, version, `.li-prog`,
  the two phone media queries). No existing class changes value; `--faint` is used on `--inset` where `--muted` is
  4.43:1 (same fix class as 33b/34d/35b).
- Tests — dialog state machine + `errorCopy` map; `Cancel` on a fetching job; `link_import: false` hides the entry and
  the API is never called; History badge; 390 px no overflow (`.acts-r.li-3` two rows); progress text throttle;
  `Esc`/focus return.

## 11 · Open questions (recommendations in bold)

1. Entry point: **A third button** / B text link on a phone (desktop is the button either way)?
2. Caps: **3 hours / 1 GB** / match the 5 GB upload limit / other?
3. Settings off: **hide the button** / keep it disabled with a hint?
4. `yt-dlp` version: **dialog footer** / Settings only / nowhere?
5. Playlist links: **first item only** / refuse with its own message?
6. A failed fetch: **stays in History with Retry** / discarded, error only in the dialog?
7. Legal line: **always visible** / behind a “How this works” disclosure?
8. Does a link job use the card's Language switch like a dropped file (**yes**)?

## 12 · Rejected while drawing

- **A favicon or thumbnail in the preview** — two extra network requests to the site from the app, and neither
  answers a question the title does not.
- **An inline field inside the drop zone instead of a dialog** — it would have to stay on screen for every visit, and
  the preview/error states need room the 152 px drop zone does not have.
- **A `File | Record | Link` segmented switch** — it turns three actions into three modes, and would hide `Choose file` behind whichever mode is not selected.
- **Toasts for errors** — they vanish before the owner has read them, and the field needs to keep the URL.
- **A spinner instead of a job card while fetching** — the job exists on the server; a spinner would hide Cancel and
  the progress after a reload.
- **Cookies / “sign in to YouTube”** — a cookie jar in the app is a session on the owner's account; download the file
  and upload it instead (the copy says exactly that).
- **Fetching on the GPU worker** — the worker is for transcription; `yt-dlp` belongs in the app container, next to the
  upload path and the SSRF guard.
