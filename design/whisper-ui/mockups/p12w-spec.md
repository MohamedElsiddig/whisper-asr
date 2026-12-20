# p12w — P12 S6 design gate: the web console inside Whisper Dictate (proposal, pending owner)

Plan `docs/plans/P12-DESKTOP-PLAN.md` (19 Nov) §3.2–§3.7 and the S6 row. Owner answers Q16–Q19 (19 Nov) and the approved
p12d items (02, 06/06s, 07) are final. Mockup `p12w.html` (self-contained, `?theme=light|dark`); captures
`tools/p12w-shot.cjs current|new|compare` → `review-out/p12w/` (git-ignored). All NEW data is **[sample]**
(Alex Example, Sam Sample, Riley Test, Jordan Demo, owner@example.com, alex@example.com, Alex's Mac, app.local,
192.168.1.50). Wording follows `web/src` unless marked **NEW**.

**How the images are made.** Web items 1–4: CURRENT = the live console (http://localhost:9000, read-only GETs,
provider model/test routes stubbed, file names, titles, transcript lines and names blurred); NEW = the `<template>`
fragments of `p12w.html` injected into the same live page, so only the change differs. 2560×1440 and 390×844, 2×,
light + dark. Item 2 and 3b draw the approved #80-10 B Meeting box with [sample] data on **both** sides (no live
recording has a linked event). Native items 5–6: CURRENT = the approved **mockup baseline** (p12d-02 / p12d-07),
not a running app; NEW = `p12w.html` frames; 2560×1440 and 1280×800 (a Mac/GTK window has no phone size).

## Who and what
The owner in the Whisper Dictate window on the Mac (the web console in a `WKWebView`) and in a browser on any
machine; on the laptop, the Whisper Dictate GTK app. At a glance: which calendar accounts exist and **where the
sign-in lives**; whether the window is showing live data or saved copies; why call audio isn't offered.

## Changes (each independently approvable; recommended order 1 → 2 → 3 → 4 → 5 → 6)

| # | Change | Effort · impact |
|---|---|---|
| 1 | **Calendars card, Microsoft / Google rows (p12d-06 content in web form).** Connected list gains Microsoft/Google rows with the where-held chip (existing `.p80-net` chip: lock *On this Mac* / server *On the server*). **1a desktop window** (`window.whisperDesktop`): a *Sign in* group — *Keep the sign-in* `On this Mac ▾` + **Sign in with Microsoft** / **Sign in with Google** (secondary buttons; *Add calendar link* stays the one primary). **1b plain browser**: device rows read-only (*On Alex's Mac*, no Sync now — only that app can sync them; Disconnect stays), server rows unchanged, and instead of the sign-in group one note: **NEW** *Sign in to Microsoft or Google from Whisper Dictate* · *On a Mac: Open Console… in its menu bar, then System → Calendars. On Linux: its Calendars page. Calendar links work here.* Tile reads `3 connected`. | M · high |
| 2 | **Meeting box "From Teams" row (web form of p12d-05).** A new `From Teams` (`From Meet` for Google) row at the end of the #80-10 B box: `✓ Attendance` · `Import transcript` · `Import recording…` + *only when you ask · meetings you organise*. Shown in the window, or in any browser when the account is *On the server*. **2b** browser + account held on a device: the row says **NEW** *Open this recording in Whisper Dictate to import attendance or the transcript — the Work sign-in is kept on Alex's Mac.* Personal accounts (calendar only) and non-organiser meetings: no row. | S · high |
| 3 | **Offline banner + what offline looks like.** In the shell's notes area (same `.mbanner` as *Authentication required*): ⚠ **Offline — showing saved copies** · *Changes can't be saved until the server is back.* · `Try again`. The existing stale state does the rest: status pill *Healthy · last known* (grey), live chip *Offline*. **3a History**: search, filters and Export CSV disabled; `.txt` and ⋯ disabled; rows whose transcript isn't saved show a disabled **Not saved** instead of Open (tooltip *Not saved on this Mac — open it once while online*). **3b job page**: Re-run, Upload another, Change event / Unlink / + Add, text-model picker, Download, Generate documents and every tab except Transcript disabled; Copy and Timestamps/Full text stay (local); player dimmed with *Audio isn't saved offline*. | M · high |
| 4 | **Call audio in the window.** Transcribe → Options → Source: `Mic + call audio` disabled, hint **NEW** **Calls are recorded by Whisper Dictate** — *Record a Call in its menu bar. They land in History.* The Record ▾ menu uses the existing "needs Chrome or Brave" header slot: *Calls are recorded by Whisper Dictate* / *Record a Call in its menu bar. Mic only works here.*; the call item is disabled with *in Whisper Dictate*. Browsers unchanged. (CURRENT is what WebKit shows today: "Call audio needs Chrome or Brave" — wrong inside our own app.) | S · medium |
| 5 | **Mac window *Starting the server…* (S8).** Same window chrome and empty-state look as the approved p12d-02 (toolbar *Whisper ASR · this Mac*, one status capsule): **a** spinner, *Starting the server…*, *Whisper ASR on this Mac was stopped. This usually takes under a minute.*, `waiting for it to answer · 14 s`, capsule `● Starting…` (amber) · **b** *The server isn't set up on this Mac* — *Run `make up` in the Whisper ASR folder, then try again.* · **Try Again** · **c** *Can't start the server* — *Start Kiri, then try again.* · Show Saved Copies · **Try Again** · **d** after 120 s: *The server didn't answer* — *It was started but hasn't answered after 2 minutes. Kiri may be short on memory.* · Show Saved Copies · **Try Again**. *Show Saved Copies* opens the web console offline (item 3); it is shown only when a saved copy exists. | S · medium |
| 6 | **Linux Calendars page in the existing GTK 4 window (L1).** The approved p12d-07 page, unchanged, as one new row in `settings.PAGES` (icon `x-office-calendar-symbolic`). **6a (recommended)** right after **Connection** — both are "who this app signs in to", it's set up once, early. **6b** after **Recording** — where the Mac keeps its Calls page (#80-6 A). History stays last under the hairline either way. CURRENT = p12d-07 drawn in the (now dropped) Linux console window. | S · medium |

## States
- 1: loading / error / empty use the card's existing `SkeletonRows`, `SysError`, *No calendars yet* (the sign-in group
  or the browser note still shows under the empty text). Row states = approved p12d-06s (waiting for browser,
  *Waiting for Alex's Mac*, Sign in again, Disconnect + how to move, Sync failed) in the row's `.schip`.
- 2: import running → the button shows *Importing…* (disabled); done → the existing #80-12 strip; failure → the box's
  `.p80-err` line. App closed (device account, browser) → 2b text.
- 3: back online → banner goes, pill and chip return on the next health/SSE answer (no reload).
- Long content: account labels and e-mails wrap inside `.ds`; on 390 px the row actions wrap under the text
  (existing `.p80-acc` grid); the banner's button wraps under the text.

## Interactions / keyboard
Sign-in buttons call the bridge (`{op:"signin", provider, held}`) and then show p12d-06s b; Esc cancels. Disabled
controls keep their tooltip on hover and are skipped by Tab. `Try again` re-runs `loadJobs`/`loadDetail`.

## Accessibility
Where-held chip = icon **and** words; status chips = dot **and** word (`.schip`); offline banner `role="status"`
(not `alert` — it isn't an error the user caused); disabled controls use `disabled` (not only grey) with a `title`
reason; the browser note is plain text (no link to a place the browser can't open). Contrast = existing tokens
(AA in both themes, covered by `contrast.test.ts`). Native: p12d-02 rules (status = dot + word, VoiceOver label on
the spinner "Starting the server").

## Build checklist (after approval)
1. `web/src/lib/desktop.ts`: `isDesktop = !!window.whisperDesktop`, `bridge(op)` (plan §3.2). One place; no other
   detection.
2. `Calendars.tsx`: render `held`/`device` rows (chip via `.p80-net` + `Icon lock|srv`; label `On this Mac` when
   `device` == `whisperDesktop.device`, else `On <device>`); Sync now only for server rows or this device's rows;
   Sign in group when `isDesktop`, else the `.p80-box.soft` note. Tile word unchanged logic.
3. `Meeting.tsx`: a `From Teams|Meet` `<dt>/<dd>` when the matched account is work/Workspace and the user organised
   it; bridge `import` when the account is on this device, server routes when *On the server*, the 2b text otherwise.
4. `Shell.tsx` `OfflineBanner` beside `AuthBanner` (store `offline`); a `useOffline()` flag feeds `disabled` + `title`
   on the controls listed in item 3 (History `rowacts`, filters, Export CSV; job header actions, Meeting box,
   tabs > 0, Download, Generate documents, player). Overrides the plan's §3.4 "buttons not disabled" shortcut **if**
   the owner approves 3 as drawn.
5. `NewTranscription.tsx`: when `isDesktop`, treat call audio like `!CALL_OK` with the new copy (both the Source
   row and the Record menu).
6. Mac (S8): `ConsoleWindow` state `.starting(elapsed)` + the three end states, reusing the p12d-02 empty-state view.
7. Linux (L1): add `("calendars", "Calendars", "x-office-calendar-symbolic", calendars_page)` to `settings.PAGES` at
   the approved position; `_nav_header` unchanged.
Tests: `desktop` flag on/off snapshots of Calendars (buttons vs note), From Teams row per held mode, offline banner +
disabled set, Source row copy when `isDesktop`, GTK `PAGES` order.

## Open questions
1. Item 3: disable server actions while offline (drawn, recommended — avoids typing an edit that then fails) or keep
   the plan's shortcut (banner only, writes fail with their own error)?
2. Item 6: Calendars after Connection (6a, recommended) or after Recording (6b)?
3. Item 1b: is "Open Console… in its menu bar, then System → Calendars" the right path to name, or just "Whisper
   Dictate"?
