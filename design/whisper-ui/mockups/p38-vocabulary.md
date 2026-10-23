# #33 Wording tab + Vocabulary — spec (proposed, awaiting owner)

P3.8 · **S1**. Design only; no production file was touched. Owner decisions live in `../decisions.md`;
the owner's answers override this spec.

| | |
|---|---|
| Sheet | `p38-vocabulary.html` (light/dark toggle; `?theme=dark` pins it) |
| Prototype | `../changes/33-text-tab-vocabulary.js` (injected into the real console) |
| Captures | `../review-out/p38-vocabulary/` (2560×1440 and 390×844, 2×, light + dark) |
| Tools | `../tools/vocab-review.cjs` (CURRENT/NEW + states), `../tools/vocab-sheet.cjs` (sheet PNGs) |

**All terms in every image are sample data.** The vocabulary backend does not exist yet.

---

## 1 · What this is

The System page (four tabs, shipped in #32) gets a **fifth tab, `Text`**, and its first card:
the owner's **Vocabulary** — the names and words Whisper keeps getting wrong. Those terms are
sent as the Whisper prompt with every final transcript and the next Live session.

Who uses it: the owner, on the laptop (where most transcription happens) and occasionally on the
phone. The task on this tab is *"what is Whisper being told, and does it all fit?"* — not setup.
Adding a term must be one field and one button; the budget must be visible without hunting.

Only **Vocabulary** is part of this approval. The tab's eventual shape is
`Vocabulary · Text model · Clean up`; the last two are dashed *Next stage* placeholders
(changes 37 and 38) and are **not** part of #33. The learned-term suggestions panel (change 40)
is deliberately absent.

## 2 · The tab

| | |
|---|---|
| Label | `Text` |
| Position | **last**, after `Storage & access` (nothing else moves) |
| Count chip | number of **saved** terms (enabled or not). 0 → no chip (the component hides 0) |
| Accessible name | `Text, 25` |
| URL | `#/system?tab=text`; `isSystemTab` must accept `text` |
| Remembered | `localStorage["system.tab"]` — unchanged mechanism |
| Panel | `#stpanel-text` (`role=tabpanel`, `aria-labelledby="sttab-text"`, `tabindex=0`), two-column `.sysgrid`: Vocabulary left, the two placeholders right |
| Keyboard | inherited from `SectionTabs` (roving tabindex, ←/→, Home/End) — adding a fifth entry to the array is enough |

Sizes, measured: strip **587 → 675 px** at 2560 (one row, 46 px tall, tabs 125 / 178 / 111 / 151 / **84**);
still one row at 1280; on 390 it goes **2 → 3 rows (94 → 138 px)**, the last tile full width (348 px).
Option B shortens `Workers & models` → `Workers` and `Storage & access` → `Storage` **on a phone only**
to stay at 2 rows / 94 px (`33g-strip-phone-2rows.png`). **Recommendation: A** (no label divergence);
B is a one-property change (`SectionTab.shortLabel`) if the 44 px ever bothers the owner.

## 3 · The card

```
┌ Vocabulary ······································· [Filter terms] [Import] [Export ▾] ┐
│ [ Add a name or word… ]                                                     [ Add ]  │
├──────────────────────────────────────────────────────────────────────────────────────┤
│ 412 / 550 characters used for the Whisper prompt            (over: 2 terms won't fit) │
│ ██████████████████████████░░░░░░░░░░                                              │
│ Whisper reads a short prompt only — past 550 characters it ignores the end of the list.│
├──────────────────────────────────────────────────────────────────────────────────────┤
│ Nawaf Al-Harbi            person · en                          (switch)  (delete)      │
│ نواف بن سعد الحربي         person · ar                          (switch)  (delete)      │
│ …list scrolls at ~7 rows, soft bottom fade…                                          │
├──────────────────────────────────────────────────────────────────────────────────────┤
│ Sent with every final transcript and the next Live session. API clients on /v1 keep    │
│ their own prompt.                                                                    │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

| Zone | Content | Notes |
|---|---|---|
| Header | `Vocabulary`, note `names and words Whisper gets wrong`, then **Filter** · **Import** · **Export ▾** | Only secondary (outline) buttons; no primary action lives here. The filter is always visible (it does not appear only past N terms) so the header never reflows as the list grows. |
| Add row | input `Add a name or word…` + **Add** (primary) | The card's single primary action; Enter adds. Field capped at 620 px so it does not run the width of the card. |
| Meter | `412 / 550 characters used for the Whisper prompt` + 5 px bar + one explanatory sentence | Beside the meter, when over: amber button `2 terms won't fit`. |
| List | term (`dir=auto`, `lang=ar` when `lang==="ar"`), optional `kind · lang`, switch, delete | Row 38 px desktop / 52 px phone; dimmed when off. |
| Footnote | where the terms go, incl. `/v1` | The only place the Live/API rule is stated (D5). |
| Right column | dashed `Text model` and `Clean up` cards, `Next stage` pill | Placeholders only; remove them when 37/38 land. |

Card size: **1135 × 541 px** at 2560 (half of the unchanged two-column grid; list viewport 302 px of
1 192), **358 × 669 px** at 390 (list 348 px). The tab fits 1440 px without page scroll.

## 4 · States

| State | What is drawn |
|---|---|
| **Loaded** | 25 sample terms, `412 / 550`, primary bar at 75 %, nothing marked |
| **Over budget** | `522 / 550`, bar amber at 95 %, `2 terms won't fit` button; the two terms Whisper would drop carry a `not sent` chip (they stay saved, still togglable) |
| **Over budget → "won't fit" clicked** | only the 2 not-sent rows, header shows `2 not sent` + `Back to all` |
| **Empty (first visit)** | `No terms yet` / `Add names or words Whisper gets wrong — people, products, places.` + `Paste a list…`; **no meter** before the first term |
| **Filtered** | `9 of 25` + `Clear`, list narrowed; meter keeps counting all enabled terms, not the view |
| **Filter, no match** | `No terms match “zz”.` + `Clear filter` |
| **Import open** | inline panel: textarea (`term` or `term,kind,lang` per line), preview `8 new · 2 duplicates skipped`, `Cancel` / `Import 8 terms` |
| **Export menu** | `Export as .txt` (25 terms) · `Export as .json` (all fields) |
| **Loading** | `Loading vocabulary…`, add/import/export disabled, no meter |
| **Error** | `Couldn't load the vocabulary.` + `Retry`, inside the card; the rest of the page is untouched |
| **Deleted** | footer bar `Removed “Nawaf Al-Harbi”` + `Undo` for 8 s |
| **Long list** | scrolls inside the card (302 / 348 px) with a soft bottom fade; the meter and footnote stay in view |

## 5 · Copy (exact)

| Where | Text |
|---|---|
| Tab | `Text` · chip `25` · SR `Text, 25` |
| Card title / note | `Vocabulary` · `names and words Whisper gets wrong` |
| Filter | placeholder `Filter terms`; result `9 of 25`; `Clear`; empty `No terms match “zz”.` / `Clear filter` |
| Buttons | `Import` · `Export` · `Add` · `Paste a list…` · `Cancel` · `Import 8 terms` |
| Add field | `Add a name or word…` |
| Meter | `412 / 550 characters used for the Whisper prompt` · over: `522 / 550 characters used for the Whisper prompt` + `2 terms won't fit` |
| Meter note | `Whisper reads a short prompt only — past 550 characters it ignores the end of the list.` |
| Row | `not sent` · switch label `Send “Nawaf Al-Harbi” in the prompt` · delete `Delete “Nawaf Al-Harbi”` |
| Empty | `No terms yet` / `Add names or words Whisper gets wrong — people, products, places.` |
| Import | `Import terms` · `One per line — term or term,kind,lang` · `8 new · 2 duplicates skipped` |
| Export menu | `Export as .txt` (+ `25 terms`) · `Export as .json` (+ `all fields`) |
| Loading / error | `Loading vocabulary…` · `Couldn't load the vocabulary.` + `Retry` |
| Footnote | `Sent with every final transcript and the next Live session. API clients on /v1 keep their own prompt.` |
| Undo | `Removed “Nawaf Al-Harbi”` + `Undo` |
| Placeholders | `Text model` → `What cleans up and translates a transcript. Designed in change 37 — not part of this proposal.` · `Clean up` → `Fixes names, terms and punctuation; the original transcript is kept. Designed in change 38.` |

## 6 · Rules

1. **Budget.** Count the string actually sent: enabled terms in list order, joined by `, `. Cap **550
   characters** (≈223 Whisper tokens). The first term that does not fit **and every term after it**
   are not sent — no mid-word trimming, and a later short term never jumps the queue. Disabled terms
   are skipped and not counted.
2. **Order** is order added, oldest first — that is the prompt order, so the newest long names are the
   ones that fall off. Reordering is not in S1 (stage 6 can add a weight or drag).
3. **Never silent.** Over the cap, the dropped terms are marked `not sent`, the meter turns amber and
   becomes a button that shows only them. They stay saved and togglable.
4. **Duplicates.** Case-insensitive on the term. A line that repeats an existing term (or repeats
   inside the paste) counts as *duplicates skipped* and is never written twice.
5. **Import.** `term` or `term,kind,lang` per line; blank lines ignored; `kind ∈ person · org ·
   product · place`, `lang ∈ ar · en`, both optional. Textarea stays **LTR** so `term,kind,lang` reads
   as typed even when the terms are Arabic. Over-cap imports still land — the meter then shows what
   will not be sent.
6. **Export** is client-side: `.txt` = one term per line in prompt order, `.json` =
   `{term, kind, lang, enabled}`.
7. **Where it applies.** Every final transcript and the next Live session. `/v1` and `/openai/v1`
   keep their own prompt (D5). A change made during a recording reaches the **next** Live session.
8. **Delete** has no confirm: immediate removal + `Undo` for 8 s in the card footer.
9. **Not in this change:** learned suggestions (40), text model (37), Clean up (38). No suggestions
   panel is drawn; the two dashed cards are label-only placeholders.

## 7 · Backend contract (S1, for the implementing stage)

```
GET  /api/vocabulary
     → { chars_max: 550, chars_used: 412, not_sent_ids: [..],
         terms: [{ id, term, kind, lang, enabled }] }        // list order = prompt order
POST /api/vocabulary          { term, kind?, lang?, enabled? }        → the new row
POST /api/vocabulary/import   { text }                                → { added: 8, skipped: 2, terms: [...] }
PATCH /api/vocabulary/:id     { enabled }                             → the row
PATCH /api/vocabulary/:id     { deleted: true }                        → soft delete (Undo)
GET  /api/vocabulary/export?format=txt|json                           → the file
```

`chars_used` / `not_sent_ids` are computed **server-side** so the card and the prompt builder can
never disagree. The same builder feeds final jobs and Live; it is not used for `/v1`.

## 8 · Numbers and contrast

- Strip 587 → 675 px (2560), 46 px tall, one row; one row at 1280; 3 rows / 138 px at 390 (B: 2 / 94).
- Card 1135 × 541 at 2560 · 358 × 669 at 390 · no horizontal scroll (`scrollWidth == 390`).
- Contrast: term 18.1 / 15.3 · `kind · lang` 5.4 / 5.9 · meter text 5.0 / 7.9 · amber chip 5.2 / 9.5 ·
  switch off track 3.4 / 3.5 (UI, ≥3) · disabled `Add` 5.4 / 5.9.
- **#33b:** the count chip inside the active pill is **3.89:1** in light as shipped in #32
  (10.5 px text needs 4.5). Fix = `color: var(--on-primary)` → 5.17 / 7.84. Affects
  “Workers & models 1” too. Evidence: `33h-count-chip-contrast.png`.
- Targets: row 38 / 52 px · switch hit area 44 × 30 · delete 30 / 40 · buttons 28 / 40 ·
  meter button 28 / 34.

## 9 · Accessibility

- The tab is a real `role=tab` in the existing `tablist`; count chips are `aria-hidden` and folded
  into the tab's `aria-label`.
- Each switch is a native checkbox with `aria-label="Send “…” in the prompt"`; delete is a labelled
  icon button. No colour-only signal: off = knob left **and** dimmed term; `not sent` = text chip.
- The meter has `role="img"` and an `aria-label` spelling out `412 of 550 characters`.
- Focus ring unchanged (2 px primary, offset 2). Rows are not focusable; only their controls are.
- The list scrolls with the keyboard; the card has one `h2`, the page keeps its single `h1`.
- Arabic terms carry `lang="ar"` so they render with `--arabic`; term text is `dir="auto"`.

## 10 · Frontend checklist (after approval)

1. `lib/router.ts` — `"text"` in `SystemTab` + `isSystemTab`.
2. `pages/System.tsx` — fifth tab entry (`count = terms.length`) and a fifth `role=tabpanel`
   with `<VocabularyCard/>` + the two placeholder cards.
3. New `components/Vocabulary.tsx` — one component, all state local: filter string, import panel,
   undo timer, busy/error.
4. CSS from `changes/33-text-tab-vocabulary.js` → `styles.css` (`.voc …`, `.sw2`, `.voc-cut`,
   `.voc-side`, `.deck`); drop the demo hooks.
5. API client + types for §7.
6. #33b: `.sttabs [role=tab][aria-selected=true] .stcnt { color: var(--on-primary) }`.
7. Tests: tab renders + deep link + remembered tab; budget (550 fits, 551 drops that term and the
   rest); disabled excluded; duplicate import skipped; filter + clear; empty; over-budget chips and
   the meter button; undo restores; no horizontal scroll at 390.
8. QA: 2560×1440, 1280×800, 390×844, light + dark; strip rows 1 / 1 / 3; card never wider than its column.

## 11 · Open questions

1. Tab **last** (drawn) or **before Storage & access**? (`33e-order-alt-strip.png`)
2. Phone: **3 rows** (A, +44 px) or shortened labels on a phone only (B, 2 rows)? (`33g-strip-phone-2rows.png`)
3. Chip counts **saved** terms (25, as drawn) or **enabled** terms (23)?
4. Show the cap as characters only (550) or also *“about 220 tokens”*?
5. Keep the two `Next stage` placeholders until 37/38, or hide the Wording tab until the group is complete?

## 12 · Files

| File | What |
|---|---|
| `mockups/p38-vocabulary.html` | self-contained sheet: tab variants (desktop + phone A/B), the card, 4 states, rules, copy, numbers, checklist, questions |
| `mockups/p38-vocabulary.md` | this spec |
| `changes/33-text-tab-vocabulary.js` | injected prototype on the real console (`window.__V = { state, order, tab, filter }`) |
| `tools/vocab-review.cjs` | CURRENT vs NEW, strip crops, card 2×, state grid, tab-order alt, 1280, phone 2-row alt, chip contrast |
| `tools/vocab-sheet.cjs` | renders the sheet to PNG |
| `review-out/p38-vocabulary/33a-*` | CURRENT vs NEW full page, 2560×1440 and 390×844, light + dark |
| `review-out/p38-vocabulary/33b-*` | tab strip at 2×, desktop and phone, light + dark |
| `review-out/p38-vocabulary/33c-*` | every state, desktop light/dark + phone light |
| `review-out/p38-vocabulary/33d-*` | the card alone, native 2×, light + dark |
| `review-out/p38-vocabulary/33e-*` | tab order A (last) vs B (before Storage) |
| `review-out/p38-vocabulary/33f-*` | 1280 × 800 |
| `review-out/p38-vocabulary/33g-*` | phone strip: 3 rows vs shortened labels |
| `review-out/p38-vocabulary/33h-*` | count-chip contrast fix (#33b) |
| `review-out/p38-vocabulary/sheet-{light,dark}.png` | the sheet |
| `review-out/p38-vocabulary/measure.json` | every number quoted above |
