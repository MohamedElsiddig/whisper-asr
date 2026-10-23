# #41 Search by meaning — spec (proposed, awaiting owner)

P3.8 · **S7** (the last stage). Design only; no production file was touched (`web/`, `app/`, `worker/` untouched,
containers not restarted, no index built, no model downloaded). Owner decisions live in
`p38-semantic-decisions.md` (proposed) and `../decisions.md` (approved). The owner's answers override this spec.

| | |
|---|---|
| Sheet | `p38-semantic.html` (light/dark toggle; `?theme=dark` pins it) |
| Prototype | `../changes/41-semantic.js` (injected **on top of** the approved `35-search.js`) |
| Captures | `../review-out/p38-semantic/` — 2560×1440 and 390×844, 2×, light + dark; sheets composed at 5120 / 1600 |
| Tools | `../tools/semantic-review.cjs` (CURRENT/NEW, states, index, options), `../tools/sem-probe.cjs` (geometry + contrast), `../tools/semantic-sheet.cjs` |

**Every result and every index number is sample data** (300 recordings, 14 MB, “Weekly sync.m4a” and
friends). The semantic index does not exist yet and no real recording was transcribed for this review, so meeting
content stays out of the repo. The shell, page, tokens and classes are the real ones.

**Baseline:** both sides of every CURRENT/NEW pair run the approved **#35 search page** (approved 23 Oct, not built
yet). CURRENT = #35 word search for the same query and the same sample data; NEW = #41 on top. So the only
difference is the meaning layer.

---

## 1 · What this is

Word search answers “which recording said *budget*”. It cannot answer “when will we start hiring” if nobody said
“hiring”. S7 embeds every transcript paragraph **on this machine** (CPU in the app container, opt-in, default
**off**), so a natural-language question finds the lines that mean the same thing — and still jumps to the second it
was said, exactly like #35.

Who uses it: the owner, on the laptop mostly, sometimes on the phone, usually a question they would ask a person.
At a glance they need: **the line, why it is here, and the timestamp**. Everything else is secondary.

What it is not: a redesign of the Search page. With the switch **off** the page is byte-for-byte #35 plus one switch.

## 2 · Where the switch and the index live — recommendation

**A · The switch in the field row, the index as a strip + drawer on the Search page.** Recommended.

| | Today (#35) | New (#41) |
|---|---|---|
| Field row | field 640 × 38 | field + `Search by meaning` switch (163 × 30) at its right, same row |
| Explanation | — | one line under the field row, only while the mode is on |
| Filters | All/Arabic/English · Any time · Include filtered lines | unchanged |
| Index | — | one status strip between the filters and the count line, only while the mode is on |
| Count line | `22 results in 4 recordings` · `newest first` | `9 results in 3 recordings · 5 by meaning` · `best match first` |
| Snippets | timestamp + text with `<mark>` | + a `word` / `meaning` badge when the list has both kinds |

Rejected: a card in **System → Wording** (drawn as option B in `41e-options-*.png`). The index belongs to the
control that needs it — turning the switch on with no index has to be recoverable in one click, and Wording is
“how words are written” (vocabulary, text model, Clean up). B also lands the card in a half-width grid column next
to the two dashed *Next stage* cards.

## 3 · The page (numbers measured on the real console, 2×)

```
┌ card 1076 ───────────────────────────────────────────────────────────────────────┐
│ [⌕ when will we start hiring                        ✕]   Search by meaning  ⚪   │ .sbar  58 px
│ ✳ Finds the same meaning, not just the same words — runs on this machine.        │ .snote 27 px
│ [ All | Arabic | English ]  [ Any time ▾ ]  [⚪ Include filtered lines]           │ .sfilt 51 px
│ ● Local index · 300 recordings · 14 MB              built 2 h ago   Details ⌄    │ .idx   37 px
│ 9 results in 3 recordings · 5 by meaning                        best match first │ .smeta 28 px
│ ─────────────────────────────────────────────────────────────────────────────── │
│ 📄 Weekly sync.m4a  [4 matches]  26 Oct · 14:02 · whisper-large-v3 · …  │
│   word     13:32  The budget for Q4 is approved, so we can start hiring…         │
│   meaning  22:40  We agreed to open two backend roles once finance signs off.    │
│   meaning  09:15  …لسه مستنيين موافقة المالية قبل ما نبدأ نوظف…                   │
│   Show 1 more in this recording ⌄                                               │
└──────────────────────────────────────────────────────────────────────────────────┘
```

| | 2560×1440 | 390×844 |
|---|---|---|
| Page column | 1120 px (unchanged from #35) | full width, card 358 |
| Switch | 163 × 30, right of the field, 14 px gap | own row, 328 × 32, label left / switch right |
| Explanation | one line, 27 px | 2 lines, 44 px |
| Index strip | 37 px, one line | 39 px, one line (`built …` hidden, `Details` stays) |
| Badge column | 66 px before the timestamp; row 34 px | badge moves **beside the timestamp**, snippet keeps the full 260 px |
| Scroll width | 2560 | **390** (no horizontal scroll in any state) |

**Why the switch sits next to the field and not in the filter row:** it is a *mode*, not a filter — two identical
switches in one row (“Include filtered lines”, “Search by meaning”) read as the same kind of control, and the mode
changes what a hit *is*, not which hits pass.

**Why the index strip only exists while the mode is on:** with the switch off there is nothing to report, and the
off state must stay identical to #35.

## 4 · Result anatomy — why a line is in the list

- **Badges only when the list is mixed.** If every hit came from words (mode off, or no meaning hits) there is no
  badge at all — the `<mark>` already shows the match. When both kinds are present every row gets one:
  `word` (primary, 4.68:1 light / 6.57:1 dark) or `meaning` (violet, 5.09 / 6.06). Colour is never the only signal:
  the word is in the chip, and `title` / `aria-label` say “Found by meaning — no words in common with your search”.
- **Badge on both kinds, not only on meaning hits:** the snippet is clamped to 2 lines, so the `<mark>` can be
  clipped out of view; the badge survives the clamp.
- **Ordering: one ranked list, `best match first`.** Word hits are strong signals and rank high, meaning hits follow
  by closeness — no second ordering rule and no “word matches” divider. The count line says `best match first`
  instead of `newest first`; on a phone that right-hand note is hidden (as in #35) and the order is explained in the
  spec, not on the screen.
- **Grouping by recording stays** (#35): a group header with the filename, the `N matches` chip (both kinds) and the
  job meta; the group order follows its best hit.
- **Jump is unchanged**: the whole snippet is one link to `#/job/{id}?t=…`, the player seeks paused, the segment
  flashes and keeps its inset bar. Meaning hits carry the exact segment start, so nothing new is needed.
- **Arabic** snippets stay `dir="auto" lang="ar"` (Noto Sans Arabic); the badge and timestamp stay on the left,
  exactly like the transcript.

## 5 · The Local index card

**Strip (mode on, one line):**

| State | Left | Right | Bar |
|---|---|---|---|
| Ready | `● Local index · 300 recordings · 14 MB` | `built 2 h ago` · `Details ⌄` | — |
| Building | `● Building index · 41% · 120 of 300 recordings` | `about 2 min left` · `Stop` | 2 px, 41 % |
| Error | `● Couldn't build the index — the database is out of space.` (red) | `Retry` | — |
| No index yet | no strip — a callout in the results area instead | | |

**Drawer (`Details ⌄` → 5 rows, `--inset`):**

```
Built      26 Oct 12:04 · 2 h ago
Indexed    300 recordings · 1,284 paragraphs
Size       14 MB
Model      local multilingual · 118 MB on disk
Nothing leaves this machine — the text is embedded here and the vectors stay in the local database.
[ Rebuild index ]  [ Delete index ]
```

`Rebuild index` is a secondary button (the page's only other primary is `Build index` in the “no index” callout, and
they never appear together). `Delete index` is optional — it is the only way to make “local, opt-in” credible and to
get the 14 MB back (open question 6).

**No index yet (mode on, never built):** a callout above whatever word results exist — the page never dead-ends:

```
        ✳  Search by meaning needs a local index
           It reads your transcripts once and stores a small vector for each paragraph —
           300 recordings, about 4 minutes, 14 MB.
           [ Build index ]   [ Turn off ]
           Nothing leaves this machine.
```

## 6 · States

| State | Page |
|---|---|
| **Off** (default) | #35 + the switch. No explanation line, no strip, no badges, count line `newest first`. |
| **On · index ready · mixed** | §3–4: strip, `· 5 by meaning`, badges, `best match first`. |
| **On · ready · drawer open** | §5 drawer, results unchanged below. |
| **On · building** | strip with 41 % and a 2 px bar, `Stop`; results are word hits only, count line `word matches only for now`. |
| **On · no index yet** | callout + `Build index` / `Turn off`; word hits below, `word matches only`. |
| **On · index error** | red strip + `Retry`; word hits below, `word matches only`. The old index is not used while the build failed. |
| **On · ready · no meaning matches** | `no meaning matches`, word hits only, no badges (one kind). |
| **No matches at all** | `No matches for “…”` · `No line has these words, and nothing in the index was close in meaning.` · `Try a shorter phrase, the way you would say it out loud. Lines hidden as Whisper filler are not searched.` |
| **Loading** | unchanged from #35 (skeletons, 250 ms debounce); the strip stays. |
| **Long query** | unchanged from #35 (field scrolls, query echoed and wrapped). |
| **RTL** | unchanged from #35. |
| **Off + index exists** | nothing on screen; the index is not maintained? It is — the strip is hidden, not the index (see §7). |

## 7 · Behaviour notes

- The switch is **off by default**, remembered per browser (`localStorage["search.meaning"]`) and mirrored in the URL
  (`#/search?q=…&by=meaning`) so a result link keeps the mode. Same pattern as #35's filters.
- Turning the switch **on** with no index does **not** start a 4-minute CPU job by itself: it shows the callout.
- The index keeps building in the background when the switch is turned off; the strip is hidden but the job is not
  cancelled. Only `Stop` cancels.
- Indexing is incremental: finished transcripts are embedded as they complete (`embed_indexed_at` per job), the
  boot backfill covers older ones. `120 of 300` is therefore “recordings embedded”, not “files scanned”.
- The 118 MB embedding model is a **one-time download**; the first build needs it (open question 9 — the copy
  “Nothing leaves this machine” is about the text, and the callout must say when a model download happens).

## 8 · API contract (proposal for the backend)

```
GET /api/search?q=…&by=meaning&lang=…&since=…&filtered=0&limit=20&cursor=…
→ unchanged from #35, plus per match:
    matches: [{ start, text, ranges, kind: "word" | "meaning", score }]   // ≤ 3 per recording, best first
  and a top-level  semantic: { used: true, indexed: 0.98 } | { used: false, reason: "off"|"building"|"none"|"error" }
```
`by=meaning` is opt-in per request; without it the response is exactly #35's (the switch cannot change the old
behaviour by accident). `kind` is what draws the badge; `ranges` is empty for meaning hits.

```
GET    /api/index/status → { state: "none"|"building"|"ready"|"error", recordings, paragraphs, bytes,
                             built_at, progress, done, total, model, model_bytes, error }
POST   /api/index/build  → 202 { state: "building" }   (idempotent; no-op when already building)
POST   /api/index/stop   → 200 { state: "ready"|"none" }
DELETE /api/index        → 204
```

Storage: `embeddings (job_id, para, start, end, vec BLOB, dim, model)`; paragraphs, not segments (a single line is
too short to carry meaning). Search = cosine over the query vector, top-N per recording, then merged with the FTS5
hits. No network call at query time.

## 9 · Frontend checklist

- `lib/router.ts` — `search` route gains `by`; `hrefFor.search(q, { by })`; `#/search?q=…&by=meaning`.
- `pages/Search.tsx` — `meaning` state (localStorage + URL), `semantic` flag in the query key, `reqId` guard
  unchanged; render the explanation line, the strip and the badges from the response's `kind`.
- `components/SearchResults.tsx` — `mixed` class on `.snips` when both kinds are present; badge markup + `title` +
  `aria-label`; phone reflow (badge beside the timestamp, text full width).
- `components/LocalIndex.tsx` (new) — strip + drawer + callout; polls `/api/index/status` while `building`
  (2 s, stop on unmount), `Stop` / `Retry` / `Rebuild` / `Delete` wired; `role="status"` on the strip,
  `role="alert"` on the error.
- Styles: `.mean`, `.snote`, `.idxbox/.idx/.idxpanel/.pbar`, `.sneed`, `.mk.word/.mk.sem`, and the scoped pair
  `--sem-soft` / `--sem-border` (light `#f4f0ff` / `#ded2fb`, dark `#221a38` / `#3a2c5e`) — `--violet` already exists.
- Tests: switch default off, URL round-trip, no `by=meaning` → #35 response shape, badge only when mixed, drawer
  states, `Building` poll stops on unmount, `390` scroll width, RTL snippet with a badge, contrast of `.mk` (4.68 /
  6.57 / 5.09 / 6.06 — AA at 11 px).
- Backend tests: index build/stop/delete idempotency, `embed_indexed_at` backfill, meaning search with a fake
  embedder (never a paid provider), `by=meaning` while building → `reason: "building"` and word hits only.

## 10 · Accessibility

- The switch is a real `role="switch"` checkbox with `aria-describedby` pointing at the explanation line.
- Badges are text, not colour: `word` / `meaning` + `title` + `aria-label` on the link.
- The strip is `role="status"` (`aria-live="polite"`), the error `role="alert"`; the progress bar is `aria-hidden`
  and the percentage is in the text.
- Focus: the strip's `Details` and the panel's buttons are normal tab stops; the drawer is inline (no focus trap).
- Contrast measured in the browser: badges 4.68 / 6.57 (word) and 5.09 / 6.06 (meaning), strip 5.4 / 5.94,
  explanation 5.4 / 5.94, count line 4.97 / 7.93 — all ≥ 4.5 at 11–12 px.
- Touch targets: the switch row is 32 px tall at 390 (44 px on the field), `Details` 24 px tall with 6 px padding,
  drawer buttons 31 px.

## 11 · Open questions (recommendations in bold)

1. Badge labels **`word` / `meaning`** / `words` / `by meaning`?
2. Ordering **one ranked list, best match first** / word hits always pinned first / two sections?
3. Where the index lives **A Search page strip + drawer** / B Wording tab card (both drawn).
4. Is the mode remembered **per browser + in the URL** / a server setting shared by every device?
5. `Rebuild index` behind **`Details ⌄`** / always visible in the strip?
6. `Stop` while building and `Delete index` — **in v1** / later?
7. Keep the count suffix **`· 5 by meaning`** / drop it (badges already say why)?
8. Badges **only when the list is mixed** / always on every row?
9. The embedding model is downloaded once (~118 MB). Say so in the callout (**recommended**) — and where does it
   come from (the app image, or a first-run fetch)?
