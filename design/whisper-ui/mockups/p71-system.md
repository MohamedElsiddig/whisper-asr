# #71 System overhaul: spec + numbered changes (proposed, 9 Nov)

Scope: the **System tab only**. History, the transcript and the job pages stay as they are (owner: "the history and transcript are fine").
Shared chrome is touched once (change 2, the crumb text in `Shell.tsx`), and it is called out there.
Audit with file references: `mockups/p71-system-audit.md`. Mockup: `mockups/p71-system.html` (all changes; `?opt=A|B|C`, `&tab=`, `&theme=dark`, a phone frame toggle)
and `mockups/p71-states.html` (status chip, switch, empty / error / loading sheet). Prototype for the captures: `changes/71-system.js` (injected into the real page).
Captures: `review-out/p71/` (CURRENT on the left, NEW on the right; 2560×1440 crops and 390×844, 2×, light and dark).
Nothing here is approved. Owner decisions go to `decisions.md` → "#71 System overhaul (proposed)".

## Who uses System, and for what

The owner, occasionally. Three jobs, in order of frequency:
1. **Is it working?** Worker state, which model is loaded, memory, queue. (Glance.)
2. **Change how transcription behaves.** Final / Live model, Live latency, quiet speech, filler filter, dictionary.
3. **Set up something once.** A worker, a text model, document providers, Home Assistant, dictation, API keys, the password, retention.

Today job 1 needs scrolling past setup cards, and job 2 is split across two tabs (Models on *Machines & models*, behaviours on *Storage & access*).

## Principles (from the brief and earlier decisions)

- Keep the 5 tabs, their names and ids (#56m A), the Workers count chip, *System → first tab* and scroll-to-top (owner, 29 Oct).
- One card = one job = one button in its header (top right). No card without a control.
- One status chip, one on/off control, one empty / error / loading pattern across System.
- Fill both desktop columns; full-width only for real tables (Workers, Document generation, Home Assistant).
- Phone first-screen shows the state, not the tab strip.

## Changes

Recommended order (first draft): 1 → 3 → 2 → 5 → 4 → 7 → 8 → 9 → 6 → 11 → 10. **Superseded: 1 = C + 1b d (approved); the order on d is in "Changes 2–11 re-based on d" below.**

| # | Change | Effort | Impact |
|---|---|---|---|
| **1** | **Regroup the cards across the 5 tabs** (options A / B / C below; **A recommended**) | M | high |
| **2** | **Crumb names the open tab**: `System / Machines & models` instead of the stale `System / worker & containers` (shared chrome: `Shell.tsx` crumb only) | S | low |
| **3** | **One status chip and one worker truth**: one `.st` chip (dot + word; ok · busy · warn · bad · off) for every System card; This machine, Workers row and Worker card read one state with the same words (the top-bar pill is shared chrome and stays as is) | M | high |
| **4** | **This machine absorbs Containers**: one *App* line (`app 0.1.0 · running · up 10 m · web UI + API on :9000`) at the bottom of This machine; the Containers card goes | S | medium |
| **5** | **Split the Worker card into Worker · Models · Voices**: Worker keeps 6 rows (Model, Memory, Queue, Unload when idle, Uptime, Host) + a `Details` disclosure (runtime, decoding, limits, path); Models and Voices become their own cards and fill the empty right column | M | high |
| **6** | **Workers list on an aligned grid**: name + URL · state · model / device · Default · actions, columns capped at 1 400 px; `Dashboard` becomes a link with its reason on hover / under the row; phone puts the state on line 2 | M | medium |
| **7** | **One on/off control**: every on/off is the shipped switch (`.lswitch`): Filter filler lines, Link import, Live by default, Launch at login. Disabled labels use `--faint`, not 55 % opacity (dark 3.3:1 → 5.9:1, light 2.2:1 → 5.4:1) | S | medium |
| **8** | **Storage & access as three cards, one button each**: *Retention* (3 rows + Clear all history as a danger row) · *Access password* · *API keys*; two columns on desktop | M | medium |
| **9** | **Text & documents tidy-up**: the one-line *Clean up* card becomes the Text model card's footer line; *Document prompts* opens as two summary rows (`Requirements / Meeting notes · default` · `Translation · edited 2 Nov`) with `Edit`, the editor only when asked | M | medium |
| **10** | **Phone section picker**: the 3-row, 138 px tab strip becomes one 44 px button `Machines & models · 1 ▾` that opens a list of the 5 sections (same tabs and ids underneath); every System control on the phone ≥ 44 px | M | medium (phone) |
| **11** | **One empty / error / loading pattern**: the HA empty state (`.sempty`: icon, title, one line, one action) for API keys, Workers (only This Mac), Text model (nothing running); one red error strip with `Try again`; fixed-height skeleton rows while a card loads (no height jumps) | S | medium |

### 1 · Regroup the cards (three options)

| Tab (id) | Today | **A · same tabs, cards where they belong (recommended)** | B · settings sidebar | C · keep, add a jump list |
|---|---|---|---|---|
| **Machines & models** (`machine`) | This machine · Dictation · Containers · Workers · Worker (+ Models + Voices) | **Status**: This machine (+ App line, change 4) · Worker. **Workers**: Workers. **Models**: Models · Voices · **Transcription** (Final / Live model, Live by default, Live latency, Quiet speech, Filter filler lines, Link import) | Same groups as A, but the 5 tabs become a 220 px left list (desktop) with the sub-sections under each: *This machine · Workers · Models · Voices · Transcription* | Today's cards; a sticky "On this tab:" row of links under the strip (This machine · Dictation · Containers · Workers · Worker · Models · Voices) |
| **Dictionary** (`dictionary`) | Dictionary | Dictionary (unchanged) | Dictionary | unchanged |
| **Text & documents** (`text`) | Text model · Clean up · Document generation · Document prompts | Text model (+ Clean up line, change 9) · Document generation · Document prompts | same as A | unchanged + jump row |
| **Storage & access** (`storage`) | Settings (retention + 5 behaviours + Access + History) · API keys | Retention (+ Clear all history) · Access password · API keys | same as A | unchanged + jump row |
| **Connections** (`connections`) | Home Assistant · LM Studio proxy | **Dictation** · Home Assistant · LM Studio proxy | same as A | unchanged |
| Phone | 3-row strip (138 px) | strip as today (or change 10) | the list becomes the System landing page **— conflicts with the owner's "System always lands on This machine"**, so it opens *Machines & models* with a `‹ All sections` button | strip + a scrolling jump row (a second strip) |
| Cost | — | M: cards move, two new card headers, no new tab, no URL change | L: new navigation component, 2 layouts | S |

**Why A.** It fixes the two real problems (transcription behaviour split across two tabs; Dictation and Voices away from what uses them) with no new navigation, no new tab, and every id and deep link kept
(`?tab=workers` still lands on *Workers*; new section anchors `#sec-models`, `#sec-transcription`). B is a bigger shift the owner did not ask for and fights the 29 Oct landing rule on the phone. C adds a second strip and fixes nothing.
Measured on the injected real page: the Worker card header moves from **y = 1311 → 341** at 2560×1440 (today it sits below This machine + Dictation + Containers,
half off the first screen) and from **y = 2222 → 612** at 390×844. B gives 272 / 626, C changes nothing (1357 / 2299).

Settings that move keep their save behaviour: the Transcription card has its own `Save` (top right), as the Settings form had. The *Unload when idle* pointer row in Settings goes (the real control is on the Worker card).
Deep links: `?tab=transcription` → Machines & models `#sec-transcription` (new alias); `?tab=dictation` → Connections. `Open Machines & models` links keep working.

**Owner, 9 Nov: 1 = C, modified** — "mainly C but i want the page itself to be redesigned, i have to scroll a lot to reach each section"; then "let him design another thing for this". → 1b.

### 1b · Page layout: reach every section without long scrolling (on top of C)

Prototype `changes/71b-page-layout.js`, captures + numbers `tools/p71b-review.cjs` → `review-out/p71/1b/` (`measure.json`). Real app, read-only, synced build; all 5 tabs measured at 2560×1440 and 390×844.
Variants a–c keep C (today's grouping + the "On this tab:" jump row); d is a fresh layout.

| Variant | What changes | Effort |
|---|---|---|
| **a · two columns + sticky jump row** | Cards packed into both desktop columns (shortest column first; section headings replaced by the jump row, which sticks with the tab strip and marks the section in view). Phone: unchanged stack + jump row. | M |
| **b · collapsible sections** | Every card folds to one line (title · state chip · key value · ▸); only the first is open; open/closed remembered per tab. | M |
| **c · compact density** | Rows 9 → 5 px padding, 38 px headers, tighter gaps; long explanatory text (hints, footnotes, model notes, the "Room for other work" box) behind an ⓘ in each card header. | S |
| **ac · mix (a + c)** | Both. | M |
| **d · fresh layout · overview + detail** | Each tab opens with an in-page **section list**: one tile per section (title · state chip · key value), grouped by today's section headings. Selecting a tile shows **only that section** beside it (desktop: 300 px tile column + detail pane; phone: tiles in a 2-column grid above the open section). No long stack; nothing below the fold to find. Lands on *This machine*; `?tab=workers` opens the Workers tile; every id and deep link kept. The tile list *is* C's jump row, promoted to the page's navigation. | L |

**Page height (px) — today → a / b / c / ac / d**

| Tab | 2560×1440 | 390×844 |
|---|---|---|
| Machines & models | **2489** → 1860 / 1440 / 2132 / 1579 / **1440** | **4368** → 4462 / 1032 / 3956 / 3956 / **844** (This machine open; 2617 with Worker open) |
| Dictionary | 1440 → no change | 900 → 900 / 938 / 844 / 844 / 968 |
| Text & documents | **1773** → 1440 / 1440 / 1621 / 1440 / **1440** | **3074** → 3168 / 1510 / 2859 / 2859 / **1211** |
| Storage & access | 1440 → no change | **2428** → 2482 / 2026 / 2220 / 2220 / **1975** |
| Connections | 1440 → no change | 1269 → 1323 / 1242 / 1094 / 1094 / 1188 |

**Where each Machines & models section starts (y of its header, px)** — today → a / b / c / ac / d (d = the tile; one click opens it at the top of the detail pane)

| Section | 2560×1440 | 390×844 |
|---|---|---|
| This machine | 186 → 204 / 232 / 230 / 204 / 178 | 321 → 415 / 415 / 413 / 413 / 292 |
| Dictation | 342 → 204 (right col.) / 388 / 376 / 204 / 245 | 613 → 707 / 707 / 689 / 689 / 292 |
| Containers | 835 → 360 / 448 / 799 / 354 / 313 | 1513 → 1607 / 773 / 1499 / 1499 / 355 |
| Workers | 1043 → 530 / 546 / 947 / 480 / 409 | 1745 → 1839 / 877 / 1648 / 1648 / 355 |
| Worker | **1312** (body below the fold) → 697 / 606 / 1141 / 598 / **476** | **2223** (2.6 screens down) → 2317 / 943 / 2026 / 2026 / **417** |

Text & documents, 390: Document prompts 2323 → 2417 / 1399 / 2113 / 2113 / 355.

To reach the Worker section: today = scroll 1 screen (desktop) or 2.6 screens (phone). a/ac = no scroll on desktop, no help on phone. b = no scroll, 1 click, but the open card still stacks the rest under it. c = trims ~10 %. **d = 1 click, 0 scroll, on every tab and both widths.**

**Recommendation: d · overview + detail.** It is the only variant that removes the long scroll on the phone as well as the desktop (phone Machines & models 4 368 → 844 px), every section is one click from the top of every tab, and the tiles show each section's state at a glance — the *Is it working?* job without opening anything.
It keeps the owner's C (the jump row becomes the section list), the 5 tabs, the ids and deep links, and *System → This machine*. The KPI cards are not on System and are untouched.
Cost: L (a new `SectionNav` + tile summaries per card; cards themselves unchanged). It pairs well with change 5 (a shorter Worker card makes the open section short too: today's Worker section alone is 2 617 px on a phone).
If the owner prefers to keep seeing everything on one page, **ac** is the fallback for the desktop (2489 → 1579 px) but does nothing on the phone; **b** is the phone-friendly fallback (4368 → 1032 px).

**Owner, 9 Nov: 1b = d approved.**

### Changes 2–11 re-based on d (9 Nov)

The sections below (2–11) were first drawn on the old long page. Re-checked against d, re-captured with d as the BASE on both sides
(`tools/p71d-review.cjs`; CURRENT = d without the change, NEW = d with it; plus one "today vs d + every change" image per tab). Old captures: `review-out/p71/old/`.

| # | Under d | What changes |
|---|---|---|
| 2 Crumb | applies, small change | names the tab **and** the open section: `System / Machines & models · Workers` |
| 3 Status chip | applies | the tiles already use this chip; change 3 brings the sections in line, so a tile and its open section say the same word. With 5 there is no worker card: the worker's state (`● Ready` + "model unloaded") sits on the This Mac row; also the This machine WORKER chip and Dictation |
| 4 Containers → This machine | applies | one tile fewer |
| 5 Worker split | **changes shape** | **one Workers tile** (owner: "Workers" + "Worker" side by side "is confusing"): the list, with This Mac's details (Model, Memory, Queue, Unload when idle, Uptime, Host + `More details ▾` for runtime, decoding, limits, path) expanding inline under its row via `Details ▾`; same for any worker that reports details, remote/cloud rows unchanged · **Models** and **Voices** get their own tiles. (First on-d draft with a "This Mac's worker" tile superseded.) |
| 6 Workers grid | applies | inside the Workers section (detail pane ≈ 1 960 px) |
| 7 One switch | applies | — |
| 8 Storage & access | **changes shape** | four tiles: Retention (+ Clear all history danger row) · **Transcription defaults** (the behaviour rows, own Save; under C they stay on this tab) · Access password · API keys |
| 9 Text & documents | **changes shape** | three tiles: Text model (+ Clean up footer line; Clean up tile gone) · Documents · Prompts (summary rows, editor on Edit) |
| 10 Phone picker | **changes shape, lower value** | d already cuts the phone page (Machines & models 4 368 → 844 px); the picker only replaces the 3-row strip above the tiles (≈ 86 px). Optional; fine to drop |
| 11 Empty / error / loading | applies | plus tile states: an empty or failing section shows it on its tile (`○ No keys`, `Couldn't load`, `Models · ● None installed` in amber, `Voices · ○ None installed`) |

Obsolete under d: none of 2–11. (1's options A and B were not chosen, so the A-only moves — Transcription card on Machines & models, Dictation to Connections — are dropped.)

Tiles per tab with every change on d: **Machines & models** This machine · Dictation · Workers · Models · Voices (5; today 5 cards in a 2 489 px stack) ·
**Dictionary** Dictionary · **Text & documents** Text model · Documents · Prompts · **Storage & access** Retention · Transcription defaults · Access password · API keys · **Connections** Home Assistant · LM Studio proxy.

**Recommended order on d: 3 → 5 → 4 → 8 → 9 → 2 → 7 → 6 → 11 → 10** — 3 first because it is the vocabulary the tiles show; 5, 4, 8, 9 decide each tab's tile set;
then the polish inside sections; 10 last and optional.

**5 approved (9 Nov). Re-captured on d + 5:** BASE on both sides = d + 5 (one Workers tile, This Mac's details in its row); NEW adds only the named change.
`tools/p71e-review.cjs` → `review-out/p71/p71-<n>-…-on-d5-*.png` + a zoom per change (CURRENT stacked over NEW). Remaining order: **3 → 4 → 8 → 9 → 2 → 7 → 6 → 11 → 10**.

Page height, today → d + every change 2–11 (first section open), measured on the real page: 2560×1440 — Machines & models 2489 → 1440, Text & documents 1773 → 1440,
the others 1440 → 1440 · 390×844 — Machines & models 4368 → **844**, Text & documents 3074 → 1180, Storage & access 2428 → **867**, Connections 1269 → 1094, Dictionary 900 → 874.

### 2 · Crumb

`Shell.tsx` `system: ["System", "/ worker & containers"]` → the open tab's label. Shared chrome, System value only; the other pages keep their crumbs.

### 3 · One status chip, one truth

Chip: `.st` = 7 px dot + word, 12 px / 600, no background in rows, a soft background only in card headers. Tones and words:

| Tone | Dot | Words used (only these) |
|---|---|---|
| ok | filled green | `Ready` · `Running` · `Loaded` · `On` · `Installed` |
| busy | filled amber, pulsing (reduced motion: still) | `Busy · <file>` · `Downloading 41 %` · `Starting` |
| warn | filled amber | `Not set up` · `Model missing` · `Restart needed` |
| bad | filled red | `Offline` · `Auth failed` · `Key rejected` |
| off | hollow grey | `Off` · `Idle · model unloaded` · `Not downloaded` |

Worker state is derived once (`health` + `host` + `workers`), with this priority: not set up › offline › busy › model missing › ready/idle. Every place uses the same word and the same fix line:
This machine `Worker · ● Not set up · Set up this Mac`, Workers row `● Not set up`, Worker card header `● Not set up`. Ready but unloaded (today grey `model unloaded · idle`) reads `● Ready` with `model unloaded · loads on the next job` beside it. The *Models* chip in This machine says `in LM Studio: Turbo ✓ · Large-v3 ✓` (what it detects) so it no longer contradicts the Models card.

### 4 · This machine absorbs Containers

This machine footer line: `App · 0.1.0 · ● Running · up 10 m · web UI + API on :9000 · history in the whisper-data volume`. The one-line Linux/Mac note becomes this line's tooltip. Saves 170 px (desktop) and the sideways-scrolling table on the phone.

### 5 · Worker · Models · Voices

- **Worker** (half width, left): header `Worker · native MLX on this Mac` + chip + `Restart`/`Start` (the existing action). Rows: Model (pill), Memory (bar), Queue, Unload when idle (IdleBlock as is), Uptime, Host. `Details ▾` reveals Runtime, Decoding, Limits, Model path (copy).
- **Models** (half width, right): Whisper rows as today (`Models.tsx`), then *Final transcripts* and *Live* radios. The three footnotes become one line + `How this works ▾`.
- **Voices · text-to-speech** (half width): rows as today (`VoiceModels.tsx`); header note `used by Speak listeners in Connections` (link).

### 6 · Workers list grid

`grid-template-columns: minmax(220px, 1.4fr) 150px minmax(160px, 1fr) 110px auto; max-width: 1400px` inside the full-width card; cloud rows (#67) keep their price column in the model / device slot. Actions: `Test` · `Edit` · `⋯` (Dashboard, Remove). Phone: name / URL, then state + latency, then model, then Default + actions (44 px).

### 7 · One on/off control

`.lswitch` (track 30 × 18, label right, word `On`/`Off` after it in `--muted`), 44 px tall on the phone. Replaces the `checkbox + On` and the `On | Off` seg. Disabled radio and switch labels: `color: var(--faint)` (no opacity).

### 8 · Storage & access

- **Retention** (left): Audio / Transcripts / Documents rows (same inputs) + `Save` in the header; a red-outlined `Clear all history…` row at the bottom (the existing HistoryBlock, unchanged copy).
- **Access password** (right): state chip (`● Off — anyone who can reach this app can use it` / `● On`), the two fields, and `Set password` / `Change password` in the header.
- **API keys** (full width under them): as built (owner, 8–9 Nov), keys as a 4-column list (name + prefix · opens · last used · actions); the two Require switches move into a compact row under the header; the no-password line stays visible while no password is set.

### 9 · Text & documents

- Clean up card removed; its sentence becomes the Text model card's footer: `Clean up a finished recording from its Clean up tab · the original is kept.`
- Document prompts: closed by default, two rows `Requirements / Meeting notes · default` and `Translation · default`, each with `Edit`; editing opens today's editor in place with Versions · Reset · Save. Save stays in the header.

### 10 · Phone section picker

A 44 px full-width button under the page nav: `Machines & models  1  ▾`. It opens a bottom sheet with the 5 sections (44 px rows, count chips, ✓ on the open one) and a `Close` button. Keyboard: the button is `aria-haspopup="listbox"`, the list uses ↑↓ Enter Esc. Desktop keeps the strip. Saves 86 px on every System screen.
Not offered again: one scrolling row and 3-per-row wraps (#51a B / C, rejected).

### 11 · One empty / error / loading pattern

- Empty (`.sempty`): icon 32 px, title 14 px / 600, one line, one button. API keys: `No keys yet` · `Give each app that calls this machine its own key.` · `Create key`.
  Workers (only This Mac): a dashed row `Add another machine or a cloud service` with `Add worker`. Text model (nothing running): `No text model running` · `Start LM Studio or Ollama, or use the built-in model.` · `Use built-in`.
- Error: one strip `.serr` (red-soft background, red text, `Try again`), the same in every card.
- Loading: 2–3 skeleton rows at the card's usual row height; `aria-busy="true"` on the card.

## States, copy, accessibility (all changes)

- Long content: worker names and URLs ellipsize with the full value in `title`; key names wrap.
- Headings: page `h1` (System, visually in the top bar), section `h2.syssec`, card `h3` (today both are `h2`).
- Every chip says its state in words; colour is never the only signal. Focus ring 2 px primary on every control, including the phone picker and the sheet rows.
- Contrast checked on the mockup in both themes: chip words ≥ 4.5:1, switch track border ≥ 3:1, disabled labels `--faint` 5.4:1 light / 5.9:1 dark; chip words green 4.83, amber 5.2, red 5.07 (light), 9.5 / 6.23 (dark amber / red).

## Implementation checklist (frontend, after the owner's yes per change)

- Reuse: `.card`, `.ch`, `.kv`, `.btn` (sm / ghost / danger / addbtn), `.lswitch`, `.seg`, `SectionTabs`, `IdleBlock`, `ModelsSection`, `VoiceModelsGroup`, `HistoryBlock`, `AccessBlock`, `ApiKeysCard`, `LmProxyCard`.
- New: `StatusChip` (`.st`) + `workerState()` in `lib/health.ts`; `TranscriptionCard` (fields from `SettingsCard`, its own form + Save + #69a ChangedElsewhere); `RetentionCard`; `SystemSectionPicker` (phone); `Skeleton`; `.serr`.
- Move: `DictationCard` → Connections panel; `ContainersCard` → a line in `ThisMachineCard`; `ModelsSection` / `VoiceModelsGroup` out of `WorkerCard`; `CleanUpCard` → Text model footer; `LmProxyCard` rendered by `SystemPage` (not by `HomeAssistantCard`).
- Router: aliases `transcription` → `machine#sec-transcription`, `dictation` → `connections#sec-dictation`. Keep `workers`, `docs`, `providers`.
- Tests: no horizontal scroll at 390 on every tab; each tab's first screen at 2560×1440 shows its first card's header; one worker state word across top bar / This machine / Workers / Worker in the 4 states (not set up, offline, busy, ready);
  Save on Transcription sends only its own fields; deep links (`?tab=workers|docs|transcription|dictation|providers`); phone picker keyboard; contrast in both themes; QA with the real recordings in `~/Downloads` before the owner tests.
- Bug to fix regardless of the design: Worker → Host reads `this Mac · · 0 GB unified` when the device is empty (`System.tsx` L64).

## Open questions

1. ~~IA option A, B or C?~~ Answered 9 Nov: C, modified → **1b: d (recommended), a, b, c or ac?**
2. Transcription defaults inside *Machines & models* (drawn) or as a sixth tab `Transcription`? (A sixth tab adds a phone row; not recommended.)
3. Dictation to *Connections* (drawn) or keep it on *Machines & models*?
4. Phone targets 44 px for all of System (change 10)?
5. Change 10 phone picker, or keep the 3-row strip?
