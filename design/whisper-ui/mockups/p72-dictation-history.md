# #72 — Dictation history (P8.1 item 1) — spec

Design only: no `web/`, `app/` or `dictate/` change. Plan: `docs/plans/P8.1-PLAN.md` → Item 1 (data model, API, owner answers 9 Nov).
Prototype `changes/72-dictation-history.js`, Mac facsimile `mockups/p72-mac-menu.html`, captures `review-out/p72/`
(`tools/p72-review.cjs`, `tools/p72-mac-shot.cjs`, sample data `tools/p72-sample.cjs`).
Captures run on the **current web source (#71 built, live on the Mac)** served by a `VITE_MOCK=1` Vite in Docker
(`node:22.23.4`, port 5174) — no owner data is read. The 8 dictation takes are **[sample]**; everything else is the
mock's own sample data. Read-only: non-GET aborted, `/api/providers/*/models|test` stubbed.

**Owner requirement:** every dictation is kept, even if a later step fails, so you can find it, copy it again or
re-transcribe it. Owner answers (9 Nov): history on by default with a *Keep dictation history* switch; existing
retention windows; no count cap; hidden from MCP; Mac *Recent dictations ›* (last 5, click copies); old `api` jobs
untouched; web placement after these mockups.

## 1. Who and what

The owner, minutes or days after a take: "what did I say in Slack?", "clean-up timed out — give me the clean text",
"the worker was offline — transcribe it now". The take is short (2–30 s) and its **text** is the thing; duration,
speed and segments are secondary.

## 2. One dictation entry (same anatomy in every option)

| Part | Shows | Notes |
|---|---|---|
| Time | `13:21` · `Yesterday 18:13` · `31 Oct 13:25` | mono, muted |
| Text | `text.copy` (cleaned > translated > spoken), 2 lines (1 in C, 3 on a phone) | Arabic lines `dir=rtl`, Noto Sans Arabic. No text: *"No text — the worker was offline. The 9.1 s of audio is kept."* (italic, muted) |
| Meta | `Mail · Mac · Dictate · 6.2 s` / `Notes · Mac · Translate → English · 5.5 s` / `Linux desktop · Linux · …` | `audio deleted` in amber when the audio is gone |
| Steps | `✓ Transcribed Turbo` · `✓ Translated → English` · `✓ Cleaned up light` · `⚠ Clean-up timed out 15 s` · `⚠ Clean-up refused it changed the meaning` · `✓ Pasted into Mail` / `via wtype` · `✓ Copied Accessibility off` · `⚠ Not pasted secure input field` · `✕ Not transcribed worker offline` | icon + word + detail; skipped steps are not shown; colour never alone |
| Status | one `.schip` word + one reason line: **Pasted** (ok) · **Copied** (ok, "Accessibility off · paste with ⌘V") · **Pasted as spoken** (warn, "clean-up timed out (15 s)") · **Not pasted** (warn, "secure input field · text kept") · **Failed** (bad, "worker offline · audio kept") · **Re-transcribing** (busy, "on Large-v3 · This Mac") | derived from `steps` (plan §2); same vocabulary as #71-3 |
| Row actions | **Copy** (or **Re-transcribe** when there is no text) + `⋯` | one visible button per row |
| `⋯` menu | Re-transcribe… · Re-run clean-up (disabled without text) · Open recording · — · Delete | `.menu.pmenu` |

**Details** (B: click the text, the row opens in place; A: the job page panel):

- `Heard · Arabic` (English-target translate only) · `Spoken` · `Translated · Arabic` · `Cleaned up` — each with its own
  **Copy**; the text that reached the cursor carries a green `pasted` tag. A missing text says why ("not cleaned —
  timed out after 15 s", "not cleaned — refused: it changed the meaning", "clean-up was off").
- `Steps` — the long list with model and seconds.
- `Take` — `Slack · Whisper Dictate 0.1.0 on Mac · 4.8 s audio` (+ `audio deleted after 7 days`).
- Action bar: **Re-transcribe…** · **Re-run clean-up** · Open recording (not on the job page itself) · … · **Delete** (danger, right).

**Re-transcribe…** opens an inline row (no modal): `Model [Large-v3 · most accurate ▾]` (Turbo · fast, Parakeet v2 ·
English only, Turbo · Arabic dialects · Arabic only — local models only, same checks as Compare; incompatible ones
disabled with the reason) · `☑ Clean up again (light)` (only when clean-up is on) · "Runs on This Mac from the kept
audio. Nothing is pasted — the new text replaces this one, ready to copy." · Cancel · **Re-transcribe** (primary).
While it runs the row says **Re-transcribing** (busy chip) and keeps the old text until the new one lands; a failure
keeps the old text and shows the error line in the row (`409 audio_gone` → "audio deleted after 7 days").
Audio gone: Re-transcribe disabled + "Re-transcribe needs the audio — deleted after 7 days (Storage & access → Retention)".

**Re-run clean-up** runs the locked prompt on the current text (GS-3 guards); the button reads "Cleaning…"; a refusal
or timeout becomes the step line (no toast).

**Copy** → button turns `✓ Copied` (green) for 2 s, `role=status` announces "Copied". Clipboard via `lib/clipboard.ts`.

**Delete** (one entry) → inline `.confirm` in the row: "Delete this dictation? Its text and audio are deleted." Cancel · Delete.
**Clear dictation history…** (danger ghost, card header, top-right) → `.confirm` under the header:
"**Delete all 8 dictations?** Their text and audio are deleted for good. Recordings, Live and other transcripts stay."
Cancel (focused) · **Delete all** (red). `409` while one runs → "Wait for the running re-transcription, then try again."

## 3. States (#71-11 pattern)

| State | Shows |
|---|---|
| Loading | 4 fixed-height skeleton rows (`.skel`), `aria-busy` |
| Empty | `.sempty` mic icon · **No dictations yet** · "Press RightAlt and speak. Every take is kept here — even when clean-up or paste fails." · `Open Dictation settings` |
| History off | `.sempty` · **Dictation history is off** · "New takes aren't kept. Turn on Keep dictation history in System → Dictation." · same button |
| Error | `.serr` red strip · "Couldn't load dictations: <reason>." · Try again |
| Filter with no match | History's own "No dictations match" + Clear filters |
| Long content | text clamps to 2/1/3 lines; the details show it all (≤ 20 000 chars, scroll inside the text cell past ~12 lines) |
| Live | topic `dictations` (#69): a new take appears at the top without a reload; no highlight (owner, #69) |

## 4. Placement options (owner question 8)

| | **A · History filter + job panel** | **B · own Dictation page** (recommended) | **C · System → Dictation: Recent** |
|---|---|---|---|
| Where | History → Source `Dictation`; job page gets a **Dictation** panel above the transcript | sidebar `Dictation` under History (`#/dictation`), phone tab 3 of 5 | under the Dictation card in System → Machines & models → Dictation |
| Find a take | History search + filters (shared with recordings) | own search (text + app), All · Mac · Linux, status, mode, time | last 20 only; "See all in History ›" (needs A's filter anyway) |
| Copy again | in the row | in the row (1 click from the sidebar) | in the row (3 clicks deep: System → tab → tile) |
| Re-transcribe / re-clean | job page panel (2 clicks) | in place (row opens) | `⋯` → falls back to A's job panel |
| Fits the content | poorly: Duration / Speed / Model columns for 5 s takes; the status column needs words History doesn't have | yes: text first, steps under it | yes, but on a settings page |
| History / transcript pages (owner, #71: "fine") | **changed** (new source, new row anatomy, new panel) | unchanged except one hidden-by-default filter | unchanged |
| Phone (390) | dictation rows mix into the recording list unless filtered | 5 tabs fit (`Transcribe History Dictation System API`), Copy + `⋯` 44 px | list sits below the long Dictation card (≈ 1 600 px down) |
| New UI | least (filter option + one panel) | one page (reuses History's search bar, `.schip`, `.kv`, `.menu`, `.confirm`) | one card |
| Effort | M | M | S (+ A's panel for details) |

**Recommendation: B.** The requirement is "find it, copy it again or re-transcribe it" — B does all three in one place,
one click from the sidebar, shows the text first instead of a file name, and leaves History and the transcript page
(which the owner called "fine" on 9 Nov) as they are. A forces a 5-second take into a recording table (empty Speed and
Duration columns, a new status vocabulary in History) and still needs a second page for the details; C hides a daily
tool inside Settings and needs A anyway for "See all". In B, History hides `dictation` rows by default (a
`Source: Dictation` option stays so nothing is unreachable) — open question 2.

## 5. The *Keep dictation history* switch (with any option)

System → Machines & models → **Dictation** section, a new `kv` row after *Launch at login*:
`Dictation history | [● On] Keep dictation history | every take, even when clean-up or paste fails · audio 7 days (Retention)`.
The #71-7 `Switch` (`role=switch`, labelled by the row and its own words). Off: "new takes aren't kept · the ones already
kept stay until you clear them" — turning it off does **not** delete anything (Clear dictation history does). The
Dictation tile value is unchanged. Stored server-side (setting `dictation_history`, default on); the Mac/Linux apps
need no change — the server simply doesn't create the side row (the job keeps today's behaviour).

## 6. Mac menu (owner answer 5)

`mockups/p72-mac-menu.html` → `review-out/p72/p72-E-mac-recent-dictations-{light,dark}.png`.
The *Last transcript* header + quote are replaced by **Recent Dictations ›** (after *Copy Last Transcript*, which
stays as the fast path). Submenu: `Click to copy` header · 5 rows `13:21  Hi Sara, thanks for the notes…   Mail`
(time · one line, 48 chars · app or `Linux`, right) · a failed take is a disabled row with a red `Failed` word ·
— · `Open Dictation History…` (opens the console page of the chosen option). Click = copy `text.copy`, never paste;
the pill then shows `Copied · Mail 13:21` for 2 s. Loaded with `GET /api/dictations?limit=5` when the menu opens
(cached until the next take). States: Loading… · No dictations yet · Dictation history is off + `Turn On in Whisper ASR…`
· `● Can't reach Whisper ASR` + Try Again. Arabic rows right-to-left. VoiceOver label: "13:21, Mail, Hi Sara…, copy".

## 7. Accessibility

- Rows are `<li>`; the text is a real `<button aria-expanded>` that opens the details (`role=region`, labelled).
- Every status is a word (+ icon); `.schip` contrast as #71-3 in both themes; `Copied` announced via `role=status`.
- `⋯` is `aria-haspopup=menu`, arrow keys + Esc (the shipped `useMenu`). Confirms are `role=alertdialog`, Cancel focused, Esc cancels.
- Desktop targets ≥ 28 px (`.btn.sm`, as History); phone ≥ 44 px. No horizontal page scroll at 390 (measured: 0 px on every capture).

## 8. Implementation checklist (frontend-dev, after the owner's choice)

1. `api/types.ts` `Dictation` (plan §3); `api/client.ts` list/get/retranscribe/cleanup/delete/clear; `useChange("dictations")`.
2. `lib/dictations.ts`: `statusOf(entry)` → `{tone, word, why}` and `stepsOf(entry)` exactly as the table in §2 (unit-test every row of the sample set in `tools/p72-sample.cjs`).
3. Option B: `pages/Dictation.tsx`, router `#/dictation` (+ `?q=&client=&status=&mode=&range=`), `NAV` item after History (Shell.tsx, sidebar + `MobileTabs`), title `["Dictation", "/ every take"]`. Reuse History's `.sbar/.sfield/.sfilt/.seg`, `.schip`, `.kv`, `.menu.pmenu`, `.confirm`, `.sempty`, `.serr`, skeleton.
4. `components/DictationEntry.tsx` (row + details + re-transcribe row) — used by B (and by A's job panel / C's list if chosen).
5. History: `SourceFilter` gains `dictation`; under B the default list excludes it (open question 2).
6. Dictation card: the *Keep dictation history* row (`Switch`, `PUT /api/settings {dictation_history}`).
7. Tests: statuses/steps per sample; copy → Copied 2 s; re-transcribe row (model list, disabled reasons, audio gone); clear confirm (Cancel focused, Esc); empty / off / error / loading; 390 px no overflow; live `dictations` event adds a row.
8. Mac (S5): `StatusMenu.swift` Recent Dictations submenu per §6; tests with `FakeApp` (5 rows, failed row disabled, click copies `text.copy`, states).
