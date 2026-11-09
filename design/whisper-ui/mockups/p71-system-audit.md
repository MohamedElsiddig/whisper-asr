# #71 System tab: audit (9 Nov)

Scope: **System only** (`#/system`). History, the transcript and the job pages are out of scope (owner: "the history and transcript are fine").
Read-only probe of the live console at `:9000` (`tools/p71-probe.cjs`; every non-GET aborted, provider `/models` and `/test` stubbed),
full-tab shots in `review-out/p71/probe/` (2560×1440 and 390×844, light and dark) plus `measure-*.json`. Probed twice: first on the build from before the
laptop sync (worker offline and not set up), then again once the synced build was live (`/api/keys` answering, worker ready, model unloaded). Numbers below are
from the **synced build**; the offline/not-set-up wording comes from the first probe.

## 1. Inventory

`web/src/pages/System.tsx` → `SystemPage`: 5 tabs from #56m A (`SectionTabs`, ids `machine · dictionary · text · storage · connections`), a `SetupBanner` above them while the host helper is offline.

| Tab | Section heading | Card (file) | Shows | Desktop 2560 (w × h) | Phone 390 h |
|---|---|---|---|---|---|
| **Machines & models** `1` | This machine | **This machine** (`ThisMachine.tsx`) | System / LM Studio / Models / Worker chips; set up · start · remove worker; host-helper state | 2284 × 142 | 279 |
| | | **Dictation** (`DictationCard.tsx`, 1432 lines) | Mac/Linux dictation app: shortcuts, mode, clean-up, permissions, launch at login, uninstall | 2284 × 479 | 886 |
| | | **Containers** (`System.tsx` `ContainersCard`) | one table row: `app` · role · status · version · uptime, one hint | 1135 × 156 | 180 |
| | Workers & models | **Workers** (`Workers.tsx`, `Cloud.tsx`, `WorkerForm.tsx`, `CloudWorkerForm.tsx`, `WorkerSetup.tsx`) | worker rows (native / OpenAI-compatible / cloud), Test · Dashboard · Edit, Default radio, Add worker (3-way dialog), offline routing radios | 2284 × 255 | 464 |
| | | **Worker** (`System.tsx` `WorkerCard`) | 11 key–value rows (host, runtime, model, path, memory, decoding, limits, queue, **Unload when idle** `IdleBlock.tsx`, uptime) **+ Models** (`Models.tsx`: Whisper rows, Turbo-Arabic `TurboArRow.tsx`, Final / Live pick) **+ Voices · text-to-speech** (`VoiceModels.tsx`) | 1135 × 1164 | 2133 |
| **Dictionary** `n` | — | **Dictionary** (`Vocabulary.tsx`, `Suggestions.tsx`) | terms, add row, filter/import/export, prompt budget, suggestions | 1135 × 404 | 556 |
| **Text & documents** | Wording | **Text model** (`TextModel.tsx`, 2093 lines; `TextModelPick.tsx`, `GpuSharing.tsx`, `AddModelDialog.tsx`) | source switch LM Studio · Ollama · Built-in · Cloud, URL, token, model, **GPU sharing** (inside the LM Studio panel) | 1135 × 436 | 764 |
| | | **Clean up** (`TextModel.tsx` `CleanUpCard`) | one sentence pointing to the transcript's Clean up tab | 1135 × 83 | 124 |
| | Documents | **Document generation** (`ProvidersCard.tsx`, `ModelPicker.tsx`) | 4 provider rows + custom; key, model, Default, Test | 2284 × 382 | 1021 |
| | | **Document prompts** (`PromptsCard.tsx`) | 2 prompt tabs, always-open 300 px editor, Versions · Reset · Save | 2284 × 662 | 713 |
| **Storage & access** | — | **Settings** (`System.tsx` `SettingsCard`) | Retention ×3, Unload-when-idle pointer, Filter filler lines, Quiet speech, Link import, Live by default, Live latency · **Access** (`AccessBlock`) · **History** (`HistoryBlock.tsx`, Clear all history) | 1135 × 738 | 1601 |
| | | **API keys** (`ApiKeys.tsx`, new) | lead line, Create key, shown-once key, 2 Require switches + 2 hint lines + no-password warning, key rows (Edit · Rotate · Revoke) | 1135 × 323 (1 legacy key) | 521 |
| **Connections** | — | **Home Assistant (Wyoming)** (`HomeAssistant.tsx`, `NetworkAccess.tsx`, `WyomingForm.tsx`) | network access, listeners table, presets, add/edit, tests, last requests (far-field #70 has no UI by owner choice) | 2284 × 481 | 792 |
| | | **LM Studio proxy** (`LmProxy.tsx`, 947 lines) — rendered **inside** `HomeAssistantCard` | on/off, port, key, model rule, routes, recent requests | 2284 × 83 (off) | 133 |

Tab heights (whole scroller, measured): Machines & models **2489 px** desktop / **4368 px** phone (5 phone screens; the Worker card starts at y = 1312 desktop / 2223 phone), Text & documents **1773 / 3074** (the 300 px prompt editor is always open), Storage & access 1440 / **2428**, Connections 1440 / 1269, Dictionary 1440 / 900.
Controls under target (measured: < 30 px desktop, < 40 px phone): **21 / 18** on Machines & models, **20 / 20** on Text & documents, **27 / 13** on Storage & access.

## 2. Problems

### A. Information architecture (the tab grew card by card)

1. **Wrong home for half the Settings card.** *Storage & access → Settings* holds five transcription behaviours (Filter filler lines, Quiet speech, Link import, Live transcript by default, Live latency: `System.tsx` L534–607) next to retention and the password. Someone looking for "why is Live slow" won't look under Storage. Meanwhile the **Final / Live model** choice lives in *Machines & models → Worker → Models* (`Models.tsx`): the two halves of "how transcription behaves" sit two tabs apart.
2. **The Worker card is three cards in one.** `WorkerCard` = 11 kv rows + `<ModelsSection/>` + Voices TTS (`System.tsx` L62–122, `Models.tsx` L382). It is 980 px tall in a half-width column with the right column **empty** (desktop) and 1843 px on a phone. Voices (TTS) is used only by Home Assistant *Speak* listeners, yet it sits under the Whisper worker's kv list, two tabs away from Connections.
3. **Dictation is not a machine setting.** It is an app that *connects to* this console (like Home Assistant), but it sits between This machine and Containers and takes 479 px full width (`System.tsx` L759).
4. **Containers is a one-row table card** (156 px, half width, empty right half) whose only real data, version and uptime, duplicates what This machine could show (`System.tsx` L127–162).
5. **Clean up is a one-sentence card** (83 px) beside Text model (`TextModel.tsx` `CleanUpCard`): a card with no control.
6. **The LM Studio proxy is nested inside the Home Assistant card's component** (`HomeAssistant.tsx` L307/L591) but renders as a second card; its loading/error copy depends on the HA card ("use Retry on the Home Assistant card above").
7. **Storage & access mixes three jobs under one "Settings" header with three different save models**: the form's Save (top right) covers retention + behaviours; Access has its own Set password button inside the kv list; Clear history has its own danger button; API keys is a fourth card with its own Create. "One box, one button" is broken inside the first card.
8. **The top-bar crumb is stale**: `System / worker & containers` on every tab (`Shell.tsx` L38), a leftover from the single-page System.
9. **Five tabs on the phone take 3 rows / 138 px** (2 + 2 + 1, `styles.css` L719–723) before any content; the last row holds *Connections* alone at full width.

### B. Status and state language

10. **The same worker shows four different states at once** (live capture, worker not set up): top bar `● Worker offline · run: make up`, This machine chip `WORKER ● Worker not set up`, Workers row `○ offline · never seen`, Worker card `● Offline · run: make up`, plus *Models* `Turbo ✓ · Large-v3 ✓` in This machine while the Models block offers **Download** for both. One fact, four wordings, two contradictions.
    Ready state (synced build): top bar `● Healthy`, This machine `● This Mac · ready · default`, Workers row `● ready 4 ms`, Worker card `● model unloaded · idle` (grey): the one card about the worker looks the least healthy.
11. **About ten status idioms** in `styles.css`: `.pill.ok/warn/bad/neutral/idle`, `.status.ok/fail/wait`, `.wsdot`, `.kst`, `.tres`, `.mst`, `.tmst/.tmdot`, `.ldot`, `.sdot`, `.udot`, `.jst`, `.badge`, plus the Dictation `✓ Allowed` chips. Dot sizes, weights and offline glyphs (hollow `○` vs filled `●`) differ card to card.
12. **On/off is drawn four ways**: a checkbox labelled `On` (Filter filler lines, Link import, Launch at login), a two-button seg `On | Off` (Live by default), a real switch (`.lswitch`: API keys Require, LM Studio proxy, cloud Default), and a pill + Turn off button (Dictation).

### C. Density and layout

13. **Half-width cards leave the right column empty** on Machines & models (Containers, Worker), Dictionary, Text & documents (Clean up stub) and Storage & access: at 2560 the content sits in 1135 px of a 2328 px panel.
14. **Full-width rows strand their columns**: the Workers row puts status ~470 px from the name and the actions ~1500 px away (`Workers.tsx` `.wrow`); provider rows use a 6-column grid stretched to 2284 px (`styles.css` `.prow`).
15. **Document prompts always open a 300 px editor** of a 4 000-character prompt that is edited rarely (`PromptsCard.tsx`).
16. **Explanatory text stacks**: the Models block ends with three paragraphs (Managed by LM Studio · Turbo gives Live… · Cloud services aren't listed…), Voices one more; API keys has a lead line + 2 switch hints + a requirement hint + the no-password warning before the first key.

### D. Forms and buttons

17. Button sizes vary inside one card: 28 px `.btn.sm` (Test, Edit, Change), 31 px `.btn` (Download), 30 px `.iconbtn`, 24 px pill buttons; **Dashboard** is a greyed `.btn` that looks disabled even when it is only "not a web server".
18. Primary actions are inconsistent: This machine has a filled primary in the body (`Set up this Mac as a worker`), Dictation a filled `Open app` in the header, Settings a `Save` in the header, Access a filled `Set password` in the body, HA a filled `Add listener` in the header. Two filled primaries are visible at once on Machines & models (Set up + Open app).
19. Retention inputs are 28 px mono fields with a `Never` checkbox and a bracketed note; the Access fields are 30 px `.field`; the provider fields are selects; three input styles in one tab.

### E. Empty, loading and error states

20. Four empty patterns: HA has the good one (icon, title, one line, presets: `HomeAssistant.tsx`); API keys a plain hint (`No keys yet…`); Workers nothing at all when only *This Mac* exists; Text model an amber-less grey box (`Nothing is running on this machine`).
21. Error strips differ: `.ak-err` (red text + Try again), `.perr` (red text, 64 px indent), Workers `Retry` link, IdleBlock `Try again` link, HA strips. #52e-e3 asked for one pattern (`.sempty`).
22. Loading is text only (`Loading settings…`, `reading the worker…`, `Reading GPU sharing…`): no skeleton, so cards jump in height as they load. `scrollToSection` in `System.tsx` already has to re-scroll for 2 s because of this (QA-2 comment, L653–675).

### F. Phone (390 × 844)

23. Machines & models is 4 235 px; Worker alone 1 843 px. The Containers table scrolls sideways inside its card (Version and Uptime off-screen).
24. 19 controls under 40 px on Machines & models (Test 28, Edit 28, Change 28, radios 15). #51 left 40 vs 44 px open.
25. Workers row stacks name, token, status, `—`, Default, buttons in one column: the state (`offline`) is the fourth line.

### G. Dark mode

26. Disabled radio labels (Final transcripts / Live while models are missing) use `opacity: .55` on `--muted`: **3.3:1** on `--surface` in dark (2.2:1 in light), under AA.
27. The `Dashboard` disabled button (`--faint` on `--inset`) reads as decoration in dark; there is no reason shown beside it on desktop (the reason line is under the row).
28. Otherwise the change-8 palette holds (muted ≥ 4.5:1; primary #7aa7ff with dark text).

### H. Accessibility

29. Good already: real tabs with roving tabindex (`SectionTabs.tsx`), `h2` per card, `role=switch` on `.lswitch`, `aria-live` on worker status.
30. Gaps: section headings `h2.syssec` and card titles are both `h2` (no hierarchy: page → section → card); `Worker offline` relies on the red dot plus the word in some places but on a hollow dot alone in the Workers row on phone (`○ offline` is fine; the `—` latency cell has no text alternative); checkbox `On` labels are `aria-hidden` and the checkbox label is the row title, so a screen reader hears "Filter Whisper filler lines, checkbox, checked" (fine) but the visible `On` never changes to a word on the switch-styled controls.
31. Bug spotted: Worker → Host reads `this Mac · · 0 GB unified` (empty device gives a double separator) when the worker is offline (`System.tsx` L64).

## 3. What must not change (owner decisions)

- 5 tabs, names and ids from **#56m A**; the Workers count chip on Machines & models; Dictionary tab and heading (#51).
- `System` in the nav always opens the first tab; every tab click scrolls to the top (**owner override, 29 Oct**). No remembered tab.
- Rejected phone strips **#51a B / C** (3 per row, one scrolling row) are not reintroduced.
- #67 cloud rows, privacy note, "Default for new transcriptions" switch; #56 HA card anatomy; #66 proxy rows; API keys content and copy (owner, 8–9 Nov, incl. the no-password line); #70 has no UI.
- KPI dashboard cards are never removed (they are not on System, nothing here touches them).
