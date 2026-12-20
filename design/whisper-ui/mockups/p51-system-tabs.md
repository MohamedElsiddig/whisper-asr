# #51 · System: split the “Wording” tab into “Dictionary” + “Wording” — spec (proposed, design only)

> **Design only, 2026-10-26.** No `web/`, `app/`, `worker/`, `docs/` file is touched; nothing is committed.
> The owner answers the five rows in `../decisions.md` (§51).

| | |
|---|---|
| Spec | this file |
| Sheet | `p51-system-tabs.html` (self-contained, light + dark) |
| Prototype | `../changes/51-system-tabs.js` — `window.__S51 = { tab, dic: half\|full, word: side\|stack, heading: keep\|dictionary\|terms }`, injected on the real System page |
| Captures | `../review-out/p51-system-tabs/` — 2×, light + dark, 2560×1440 and 390×844 (`51-strip-*`, `51-strip-zoom-*`, `51-dictionary-*`, `51-wording-*`, `51-phone-options-*`, `51-links-and-keys-light`), sheet `sheet-light.png` / `sheet-dark.png`, numbers in `measure.json` |
| Tools | `../tools/p51-breakpoint.cjs` + `../tools/p51-bp-shot.cjs` (the narrow-desktop band), `../tools/p51-review.cjs` (`ONLY=strip,panels,options,links`), `../tools/p51-sheet.cjs`; probes `../tools/p51-probe.cjs` (the three 390 px options) and `../tools/p51-look.cjs` (the lone half-width card on Storage & access) |

**Sample data, stated plainly.** The 12 terms, the 2 edit suggestions, `412 / 550` and every number inside the card drawings are
**invented** and stubbed at the network layer — the owner's vocabulary is empty (archive cleared 2026-10-24). The cards themselves,
the tab strip, the page shell and every measurement are the **real** app on `:8010`.

---

## 1 · What changes and why

One tab is doing two unrelated jobs. **Vocabulary** (names Whisper gets wrong) and the **text model / clean-up** (which model writes,
how it is configured) share the `Wording` pill; the count chip on that pill counts terms, not text models. Splitting them gives each
job a name, a chip that means something, and removes the odd state where the vocabulary's count sits on a tab about clean-up.

| # | Label | id | Chip | Panel |
|---|---|---|---|---|
| 1 | This machine | `machine` | — | This machine · Dictation setup · Containers |
| 2 | Workers & models | `workers` | worker rows | Workers · Worker + Models |
| 3 | Documents | `docs` | — | Document generation · Document prompts |
| 4 | Storage & access | `storage` | — | Settings (+ Access, Clear all history) |
| 5 | **Dictionary** | **`dictionary`** (new) | **saved terms**, hidden at 0 | Vocabulary card incl. *Suggested from your edits* — the card that was first inside Wording |
| 6 | **Wording** | **`text`** (kept) | — (moves to Dictionary) | Text model · Clean up |

`SYSTEM_TABS` becomes `["machine", "workers", "docs", "storage", "dictionary", "text"]`. The tab bar CSS does not change.

## 2 · 390 px — decision 51a: keep the wrap (A)

Measured on the real page (`measure.json`, `strip-phone-*`), not estimated:

| Option | Rows | Strip | Result |
|---|---|---|---|
| **A · the shipped wrap, no CSS** | **3** | **138 px** | 2 + 2 + 2 at 172 px each, every label at its shipped 13.5 px |
| B · 3 per row at 12.5 px | 3 | 138 px | ragged 2 + 3 + 1; *Workers & models 1* needs ~130 px, a third of the row is ~112 px |
| C · one scrolling row | 1 | 50 px | 707 px of tabs in a 356 px window → **351 px hidden**; Dictionary and Wording both off-screen |

**The finding that decides it:** five tabs **already** wrap to three rows at 390 px — the fifth pill (*Wording*) takes the whole third
row. Six tabs therefore cost **0 px of extra height**: 138 px before, 138 px after. The last row simply stops stretching one pill
across it. A is also zero CSS and keeps the order the owner reads today.

Also measured at 390 px: pills 40 px tall (hit target), pitch 44 px, no horizontal page scroll (`documentElement.scrollWidth 390 =
clientWidth 390`), and the count chip inside the active pill is **5.17:1** light / **7.84:1** dark (the #33b fix holds); the idle chip
is 4.56:1 / 5.28:1 at 10.5 px mono — both above 4.5.

Open, not changed: 40 px targets are the shipped #32a value; the mobile guideline is 44 px. Changing it would enlarge every System
tab and is not part of this split.

## 3 · 2560 px — decision 51b: one row, no crowding

- Bar 2328 px wide; the strip grows **705 → 812 px** (+107) and stays **one row, 46 px**; the page does not grow vertically.
- Pill widths: 125 · 178 (*Workers & models 1*) · 111 · 151 · **126 (*Dictionary 12*)** · 91. Strip = **35 %** of the bar.
- Both chips sit inside their own pill, 7 px after the label, mono 10.5 px — unchanged. *Dictionary* inherits the chip slot
  *Wording* had, so the row's rhythm is preserved; only one more pill appears and the last one is shorter.
- **One narrow band changes behaviour (measured, `breakpoint.json`, `51-strip-1024-light.png`):** between a **≈950 and ≈1085 px**
  window (sidebar visible, above the 700 px phone rules) the six-tab strip needs a **second row** where five tabs fitted on one —
  at 1024 px it is 46 px / one row today and **86 px / two rows** after (+40 px), the same at 980 and 1060; one row again from
  1088 px. Nothing is clipped and nothing scrolls sideways; it simply looks like the phone. Recommendation: **accept it, no CSS.**
  Shrinking the pill padding below 1181 px would only move the band to ≈950–1010 px and make the strip inconsistent with the
  other segmented controls. If the owner dislikes it, the honest fix is a decision, not a tweak — say so and I will draw it.

## 4 · The two panels — decision 51c

- **Dictionary** = the Vocabulary card, exactly as approved in #33/#40 (header with Filter · Import · Export, add row, budget meter,
  scrollable term list, *Suggested from your edits* inside the same card, footnote). Measured 1135 × 699 at 2560 with 12 terms;
  358 × 988 at 390.
- **Wording** = Text model (1135 × 478) and Clean up (1135 × 83) **side by side** at 2560 instead of stacked in the right column,
  which leaves the left column empty today. At ≤1180 px they stack as before (709 then 124 at 390).
- **Card width:** keep the Dictionary card at **half width**, as it renders today. A lone half-width card is already the shipped
  pattern (Storage & access), and a full-width term row (2328 px) would push each switch and delete button far from its term.
  Alternative if the empty right half bothers the owner: promote the card's own footnote into a small *Where terms are used* card
  (not drawn; it is new content, so it needs its own yes).

## 5 · Deep links and the remembered tab — decision 51e

| URL / key | Today | After #51 |
|---|---|---|
| `#/system?tab=text` | Wording (vocabulary + text model) | **Wording** (text model + clean up) — old bookmarks and every in-app `systemTab("text")` link keep working |
| `#/system?tab=dictionary` | unknown id → This machine, URL rewritten to `#/system` | **Dictionary** |
| `#/system?tab=<other>` | This machine, URL normalised | unchanged |
| `#/system` | remembered tab, else This machine | unchanged |
| `#/system?providers` | Documents | unchanged |
| `localStorage["system.tab"]` | `machine · workers · docs · storage · text` | same key plus `dictionary`; a stored `text` still means Wording → **no migration** |

**No URL rewrite is needed** in the UI: the existing hash handler already writes the canonical URL of whatever tab is selected, and an
unknown id keeps falling back to This machine. The prototype had to inject the id by hand, which is the proof: with `dictionary`
absent, `?tab=dictionary` lands on This machine (`51-links-and-keys-light.png`, case 3).

## 6 · Copy — decision 51d

**Nothing the owner reads names the tab for vocabulary**: the card's hints, budget line, footnote and *Suggested from your edits* never
say “Wording”. So the visible change is the tab label — plus the card heading, which is the one open copy question:

| Option | Heading | Reads as | Cost |
|---|---|---|---|
| A | **Vocabulary** (as approved in #33) | tab *Dictionary*, card *Vocabulary* — two words for one box | 0 |
| **B (recommended)** | **Dictionary** | tab and box agree — this is already how *This machine* reads | 1 string + 1 test |
| C | Terms | a third word for the same thing | 1 string + 1 test |

The note beside the heading (*names and words Whisper gets wrong*) stays either way. Dropping the heading is not offered: every card
has one, it is the panel's accessible name, and Filter · Import · Export live in that row.

**Must change — vocabulary means Dictionary:** the tab label; `web/src/test/vocabulary.test.tsx` (`tab, name "Wording, 2"` →
`"Dictionary, 2"`); the comment in `api/types.ts` / `store.ts` (“the Wording tab's suggestions”); the section comment in
`Vocabulary.tsx` and `styles.css` §33; `docs/HANDOFF.md`, `docs/plans/P38-PLAN.md`, the checklist and `README.md` where they say “Wording tab”
for vocabulary.

**Must stay Wording — text model and clean-up:** `CleanupPage.tsx` (“…download it in System → Wording”, button “Open System → Wording”,
href `?tab=text`); `Cleanup.tsx` (“Set one up in Wording to clean up a transcript.”); `app/cleanup.py` (cloud switch, base_url);
`app/translate.py` (“No text model is configured — pick one in Settings → Wording”; note it says *Settings*, could become *System*
for consistency); `docs/API-CONTRACT.md` for the cloud switch, the text model and `/v1/text/translate`.

## 7 · States, keyboard, accessibility

- **States:** Dictionary chip hidden at 0 terms (`0` renders nothing, like the Workers chip); a long count only widens the chip by a
  digit, nothing else moves. Loading/error live inside the card and are untouched (the panel is mounted even when hidden, as today).
- **Keyboard:** `role=tablist`/`tab`/`tabpanel`, roving tabindex, ←/→ wrap, Home/End. Verified in the prototype with Dictionary
  selected: ArrowRight from *Storage & access* lands on *Dictionary* with a 2 px `var(--primary)` ring; End reaches *Wording*.
- **Names:** the button carries `aria-label="Dictionary, 12"`, the visible chip is `aria-hidden` — the pattern already used for
  “Workers & models, 1”.
- **Colour is not the only signal:** the active pill differs by fill, text colour and weight (unchanged).
- **Targets:** 36 px desktop, 40 px phone, as shipped.
- **Order:** reading and tab order 1→6; the two new panels keep their cards' existing heading levels.

## 8 · Checklist for the frontend engineer (after the owner says yes)

1. `web/src/lib/router.ts`: add `"dictionary"` to `SYSTEM_TABS` **before** `"text"`. No other route change; `isSystemTab` and
   `hrefFor.systemTab` pick it up. `resolveSystemTab` needs nothing (unknown → This machine already handles the rest).
2. `web/src/pages/System.tsx`: add `{ id: "dictionary", label: "Dictionary", count: vocabCount }` before the `text` entry and drop
   `count` from `text`. Add the panel
   `<div className="stpanel sysgrid" role="tabpanel" id="stpanel-dictionary" aria-labelledby="sttab-dictionary" tabIndex={0} hidden={active !== "dictionary"}><VocabularyCard onCount={setVocabCount} /></div>`
   before `#stpanel-text`; move `<VocabularyCard/>` out of `#stpanel-text` and replace `<div className="voc-side">…</div>` with a
   fragment so Text model and Clean up become direct children of the grid (that gives column 1 / column 2 at ≥1181 px and a clean
   stack below).
3. `web/src/styles.css`: delete `.voc-side` (and its `@media (min-width: 1181px)` rule) — nothing else. Do **not** touch `.stbar`,
   `.sttabs`, `.stcnt` or the 700 px block.
4. Heading (only if 51d = B): `Vocabulary.tsx`, `<h2 id="h-voc">Dictionary</h2>`.
5. Update comments/copy/docs per §6.
6. Tests: `test/system-tabs.test.tsx` (six ids in order, `?tab=dictionary` deep link, `?tab=nonsense` → This machine, the roving
   order and End key), `test/vocabulary.test.tsx` (chip label + that the card renders inside `#stpanel-dictionary`), and one test that
   `?tab=text` still opens Wording.
7. Verify in the browser at 2560×1440 and 390×844, light + dark: strip 812/358 px, rows 1/3, chips `Workers & models 1` +
   `Dictionary 12`, no horizontal page scroll, focus ring, and the Dictionary chip disappears with 0 terms.

## 9 · What is not verified

- Nothing is built; `web/`, `app/` and `docs/` are untouched (the working tree's other changes belong to parallel agents).
- The prototype clones the Vocabulary card instead of moving the live React node, so the Dictionary panel in the captures is
  read-only; the shipped build moves the component (step 2) and the card keeps every interaction it has today.
- The 44 px touch-target question, the *Where terms are used* card and the *Settings → Wording* wording in `translate.py` are raised,
  not decided.
