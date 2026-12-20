# #74 — Edit by voice (P8.1 item 3) — spec

Design only: no `web/`, `app/` or `dictate/` change. Plan: `docs/plans/P8.1-PLAN.md` → Item 3 (owner, 10 Nov: "all recommend" —
⌃⌥E / Meta+Alt+E following Toggle/Hold; fixed operations for common instructions, else free; questions/commands refused;
⌘C fallback on; edits kept in dictation history; Re-run edit (copy only); terminals / read-only → copy, never paste; Arabic
keeps its dialect unless فصحى/MSA is asked; undo = ⌘Z + Copy original, the original never auto-copied; web placement = this review).

Prototype `changes/74-edit-by-voice.js`, captures `review-out/p74/` (`tools/p74-review.cjs` console, `tools/p74-mac.cjs` Mac,
sample `tools/p74-sample.cjs`). Console base = the current web source (#71 layout d + #72 Dictation page + #73 Tone per app,
built and live) in a `VITE_MOCK=1` Vite in Docker; read-only (non-GET aborted, provider `/models` and `/test` stubbed). The 9
takes (6 edits, 3 dictate/translate), apps and texts are **[sample]**; the text model `sample-7b-instruct` is a stub.
CURRENT on the Dictation page = today's build given the **same** takes: an edit entry falls back to a plain *Dictate* row
(its `text.copy` as the text, the instruction as *Spoken*, no original) — that is what would ship without this design.
Mac CURRENT = the installed app's own offscreen renders (`--render-ui`, `--render-p58`); NEW = those renders with only the
named part redrawn in HTML (Inter stands in for SF Pro, colours sampled from the render, pill metrics from `Pill.swift`).

## 1. Who and what

The owner selects text anywhere (a reply in Mail, a Slack message, a commit message), presses ⌃⌥E and says how to change it.
At a glance they must see: *it's listening for my instruction* → *it's working* → *it replaced the text (and how to undo)* or
*why it didn't*. Later, on the Dictation page: *what did I ask, what was the text before, what is it now*, and copy either.
Secondary: the operation the server picked, the model, timings.

## 2. Changes (one image set each; recommended order 74-1 → 74-2 → 74-3 → 74-4)

| # | Change | Effort · impact |
|---|---|---|
| 74-1 | **Dictation page**: how an edit entry shows (A text-first · B instruction-first · C A + word diff), its states, and the Mode filter gaining **Edit** | M · high |
| 74-2 | **Dictation card** (System → Machines & models → Dictation): a third shortcut row **Edit selection ⌃⌥E** after Translate | S · medium |
| 74-3 | **Mac pill states** for an edit take (listening, no selection, editing, replaced, copied instead ×2, refused ×2, timeout, password field) | M · high |
| 74-4 | **Mac Settings → Shortcuts** third row + header chip; **menu** items *Edit Selection by Voice ⌃⌥E* and *Copy Last Edit Original* | S · medium |

## 3. 74-1 Dictation page

### 3.1 The three options

| | **A · Text-first (recommended)** | B · Instruction-first | C · A + word diff when opened |
|---|---|---|---|
| Row headline | the **result** (`text.copy` = edited ?? original), 2 lines like every take | the **instruction** in quotes, bold | as A |
| Under it | meta line starts with **✎ “make it formal”** (pencil + quoted instruction, `--text-2`, 600), then `Mail · Mac · Edit · Formal · 1.6 s` | a one-line `original… → result…` preview (muted → `--text-2`), then the meta line | as A |
| Step strip | `✓ Heard Turbo · ✓ Edited Formal · ✓ Replaced in Mail` | same | same |
| Opened | Instruction (+ op tag) · **Original** + Copy · **Result** + `replaced` tag + Copy · Steps · Take; actions **Re-run edit…** · Re-transcribe instruction… · Open recording · Delete | as A | Instruction · **Change** = one block with word-level `del` (red, struck) / `ins` (green), legend, **Copy original · Copy result** · Steps · Take; same actions |
| Fits #72 | yes — every row is text-first; Copy copies what is in the document now | breaks the text-first column: the row's Copy copies text the headline doesn't show | yes for rows; the opened view is a new pattern |
| Scan | edits read like other takes, the ✎ chip marks them | edits stand out, but rows are a line taller and the useful text is truncated to ~50 chars | as A |
| Weak spots | instruction is secondary (fine: it's two to five words) | double truncation on a phone; RTL results in a one-line preview | a diff of a **translation** or a big rewrite is all red + all green (useless); heavier on a phone; colour carries meaning (mitigated by strike + legend) |
| Effort | S (one more meta item, two more text rows) | S–M | M (word diff in `lib/`, RTL handling) |

**Recommendation: A.** It keeps the #72-approved text-first page: the headline is what the document says now and the row's
Copy copies exactly that; the ✎ “instruction” chip makes an edit recognisable without a new row shape; and the opened entry
shows original and result as two plain blocks with their own Copy — which is what undo and "I want the old one back" need.
B's headline (the instruction) is the least useful text to copy; C's diff is only good for small edits (formal, grammar) and
fails on translate and shorter/longer, which are half of the operations.

### 3.2 Words (A)

| Field | Words |
|---|---|
| Mode in the meta line | `Edit · <op>`: Formal · Casual · Shorter · Longer · Fix grammar · Bullet points · `Translate → Arabic` · `Clean up` · **Your words** (free instruction) |
| Status (one word + reason, #72-3) | **Replaced** (ok; pasted over the selection) · **Copied** (ok; `Terminal is copy-only · paste with ⌘V` / `the selection changed · …` / `the text was read-only · …` / `Accessibility is off · …`) · **Not changed** (amber; `not an edit · text unchanged` / `the rewrite wasn't shorter · text unchanged` / `took too long (32 s) · text unchanged` / `no text model · text unchanged`) · **Failed** (red; no instruction heard) · **Editing** (busy; `re-running on sample-7b-instruct`) |
| Steps (strip) | `✓ Heard Turbo` · `✓ Edited Formal` / `⚠ Not edited <why>` / `✗ Not edited no text model` / `↻ Editing` · `✓ Replaced in Mail` / `✓ Copied Terminal is copy-only` |
| Steps (opened) | `Heard “make it formal” — Turbo · 0.6 s` · `Edited Formal — sample-7b-instruct · 2.1 s · selection read with ⌘C` (only on the ⌘C path) · `Replaced in Mail with ⌘V — ⌘Z in Mail brings the original back` |
| Guard reasons | `guard:length` → "the rewrite wasn't shorter / longer" (else "changed the length too much") · `guard:language` "changed the language" · `guard:code` "changed code" · `guard:list` "wasn't a list" · `guard:echo` "echoed the instruction" · `guard:empty` "answered nothing" · `unchanged` "the model changed nothing" · `not_an_edit` "not an edit" |
| Result row when not changed | muted italic `not changed — <why>` (no Copy) |
| Take line | `Mail · Whisper Dictate 0.1.0 on Mac · 1.6 s instruction audio` |
| Actions | **Re-run edit…** (pencil) · **Re-transcribe instruction…** (re-transcribes the instruction only; no automatic re-edit) · Open recording · Delete. *Re-run clean-up* is not offered on an edit (`409 mode_unsupported`). The `⋯` menu: the same four. |
| Re-run edit… row (inline, like Re-transcribe…) | `Instruction [make it formal]` (editable) · "Runs on the original with the text model. Nothing is pasted — the new result replaces this one, ready to copy." · Cancel · **Re-run edit** (primary) |
| Search | unchanged placeholder; `q` also matches the original and the result (contract) |

Phone (≤ 700 px): the step strip is hidden (#72), the ✎ “instruction” chip stays first on the meta line, buttons 44 px;
the Re-run row stacks (input full width, Cancel / Re-run edit 50/50). No horizontal scroll at 390 (measured 0 px on every capture).

### 3.3 Mode filter

The Mode `<select>` keeps its place and shape (one select among Time and Status; a 4-button segment would wrap on a phone):
`All modes` (was *Dictate and translate* — wrong once edits exist) · Dictate · Translate · **Edit**. `?mode=edit` in the URL
(`dictationHref`). With Edit picked the list shows only edits and *Clear* appears, as for any filter.

### 3.4 States (`p74-1S-states-*`, NEW only)

| State | Shows |
|---|---|
| Re-run edit… open | inline row above; Escape/Cancel closes and focuses the button |
| Re-running | status `● Editing — re-running on sample-7b-instruct`, step `↻ Editing`, the old result stays until the new one lands (#69 `dictations` topic), buttons disabled |
| Copied instead | status `Copied — Terminal is copy-only · paste with ⌘V`, Result tag `copied` |
| Not changed — guard | status amber, Result row `not changed — the rewrite wasn't shorter`, Re-run edit… offered |
| Not changed — not an edit | same shape, reason `not an edit` |
| Not changed — no text model | step `✗ Not edited no text model`; action line "Re-run needs a text model — set one up in Wording" (link) |
| Mode = Edit, no edits | `.sempty` ✎ **No edits yet** — "Select some text in any app, press **⌃⌥E** and say how to change it — “make it formal”, “shorter”, “translate to Arabic”." + Clear filters (the real key from `dictate.json` `shortcuts.edit`, never the stored `Ctrl+Alt+E`) |
| History off / loading / error | unchanged (#72-3, #71-11) |

## 4. 74-2 Dictation card row

After *Translate → English*: `Edit selection` · `[⌃⌥E]` (pill model) · **Change** · `.rowhint` "Select text, press, say how to
change it". It is a `chordRow("edit", "Edit selection")` with everything the other two rows have: recorder (`Press the
keys…`, Escape cancels), Apply/Cancel, `Saved — refreshing…`, the conflict line ("That combination is taken by another app —
try another") and the clash line across all three keys (`CHORD_CLASH`). A #59 single key shows as on the other rows.
Other copy: the Uninstall sentence "…and the **two** shortcuts" → "…and the **three** shortcuts" (both platforms).
Without Accessibility (Mac): the row keeps its key but the hint reads "needs Accessibility — it reads the selection and
pastes" (amber `.pw` like the Permissions line). Linux: `Meta+Alt+E`, same row. Not in the card: the edit timeout (30 s,
`EDIT_TIMEOUT_SEC` in dictate.conf) and the ⌘C fallback switch (`EDIT_COPY_FALLBACK=on`) — see open questions.

## 5. 74-3 Mac pill (300 × 56 pt, `PillContent`)

Edit uses the **text-model colour** (`Theme.cleanupInk`, purple) for its bars, spinner, budget bar and a new `pencil.line`
glyph (`PillSymbol.edit`); translate stays blue, dictate neutral.

| # | Phase | Glyph | Title | Line 2 | Action | Dwell |
|---|---|---|---|---|---|---|
| 1 | listening | purple bars | `00:03` | `Edit · “<first words of the selection>…”` | Stop (hover ×) | live |
| 2 | no selection | info | Select some text first | Then press ⌃⌥E and say the change | — | 2 s |
| – | transcribing | spinner | Transcribing… | `the instruction · 1.6 s of audio` | — | live |
| 3 | editing | purple spinner + budget bar | Editing… | `“make it formal” · <model>` | × (Cancel · esc — text stays) | live |
| 4 | done-edited | purple pencil | Replaced | ⌘Z to undo | **Original** · **Result** (copy; 10 pt padding so both fit; tooltips "Copy the original text" / "Copy the edited text"; → `Copied` 2 s) | 8 s |
| 5 | done-edit-copied (terminal / read-only) | purple pencil | Edited text copied | Terminal · press ⌘V | Copy | 8 s |
| 6 | done-edit-copied (moved) | purple pencil | Edited text copied | Selection changed · press ⌘V | Copy | 8 s |
| 7 | refused `not_an_edit` | info | That isn't an edit | Try “make it shorter” | — | 8 s |
| 8 | edit-unchanged (guard) | info | Not changed | Rewrite wasn't shorter (guard words §3.2) | **Result** (copies the refused reply; not for `guard:empty`) | 8 s |
| 9 | timeout / 504 | — | **Edit took too long** (red) | Text unchanged · 30 s | Retry (= Retry edit) | 8 s |
| 10 | secure field | lock | Can't edit a password field | Nothing was read | — | 2 s |
| – | other errors | as today (`Can't reach the app`, `Wrong password`, …) + `No text model — set one in…` → Set Up | | | | |
| – | no speech | — | Didn't hear an instruction | Text unchanged | — | 8 s |
| – | too long | info | Selection too long to edit | Max 20 000 characters | — | 2 s |
| – | keys held (⌘C path) | info | Release the keys | then try again | — | 2 s |

Nothing in the pill ever shows the selection beyond its first ~30 characters (line 2 while listening), and nothing is logged.
VoiceOver: title + line 2 as one element; buttons labelled by their tooltip. Never colour alone: every state has a glyph or a
word; the red title is only for the timeout/error rows (as today).

## 6. 74-4 Mac Settings + menu

- **Settings → Shortcuts**: a third `ShortcutRow` **Edit selection** · "Select text, press, say how to change it." · recorder
  `⌃⌥E` with clear (ⓧ) and the ▾ single-key menu, same as Dictate/Translate; clash rules across three; Restore Defaults
  restores ⌃⌥E. Header chip `⌃⌥E ✎ Edit selection` after *Clean up · Per app* (the header lists every shortcut).
- **Menu**: *Edit Selection by Voice ⌃⌥E* after *Translate into English* (disabled while a take runs, like Translate);
  without Accessibility: disabled, right label **Needs Accessibility** (clicking the header's Accessibility chip opens
  Settings → Permissions). *Copy Last Edit Original* after *Copy Last Transcript*, only after an edit in this session (memory
  only; copies, never pastes; pill `Copied · original`). *Recent Dictations ›* rows for edits: `✎ “make it formal” · Mail`.
- GTK (LAPTOP-B): same row in Shortcuts and the same menu items.

## 7. Accessibility

- Every state is a word (Replaced / Copied / Not changed / Failed / Editing) plus a glyph; colour is never the only signal.
  The diff in C uses strike-through **and** colour, with a legend.
- The ✎ glyph is `aria-hidden`; the instruction text is real text. Row Copy is labelled "Copy the result" / "Copy the original".
- Re-run edit row: `role=group`, labelled input, Escape closes and returns focus; Re-running sets `aria-busy`.
- Contrast: chip text `--text-2` (light 15:1, dark 11:1); muted `--muted` ≥ 4.5:1; `del` red and `ins` green ink on their soft
  backgrounds ≥ 4.5:1 in both themes.
- Targets: desktop `.btn.sm` (28 px, as the rest of the page), phone 44 px. Pill buttons 30 pt as today.

## 8. Implementation checklist (frontend-dev / Mac, after the owner's decisions)

1. `api/types.ts`: `DictationMode` += `edit`; `text.instruction|original|edited`; `steps.edit {status, at, sec, op, target,
   model, engine, reason, code, tone, via}`; `delivered` += `edited`; `paste.reason` (`terminal|moved|readonly|access`).
   `api/client.ts` `rerunEdit(id, {instruction?})`.
2. `lib/dictations.ts` (pure, unit-tested): `DICTATION_MODES` → `All modes · Dictate · Translate · Edit`; `modeOf` →
   `Edit · <op>`; `opWord`, `editWhy(guard/code)`; `statusOf`/`stepsOf`/`textRowsOf` branches for `edit` (§3.2); `copyTextOf`
   unchanged (contract `copy`).
3. `components/DictationEntry.tsx`: the ✎ meta chip (A), Instruction/Original/Result rows, `replaced`/`copied` tag, actions
   *Re-run edit…* (inline row, as Re-transcribe) and *Re-transcribe instruction…*; hide *Re-run clean-up* on edits.
   `Icons.tsx` += `i-pencil` (24-grid, 2 px stroke; path in the prototype).
4. `pages/Dictation.tsx`: empty state for Mode = Edit (§3.4) with `shortcuts.edit` through `macChord`/`linuxChord`.
5. `components/DictationCard.tsx`: `ShortcutKey` += `edit`; `chordRow("edit", "Edit selection")` + hint; `set_shortcuts`
   sends the optional `edit`; clash across three; Uninstall sentence "three shortcuts".
6. Reuse `.dk-*`, `.kv`, `.btn`, `.schip`, `.dk-tag`, `.sempty`, `.pill.model`, `.rowhint`; new CSS only for `.dk-meta > .ins`
   (the chip) and the re-run row (copy `.dk-retx`).
7. Tests (vitest): every §3.2 status/step/reason row; filter round-trip `?mode=edit`; Re-run edit (sends the edited
   instruction, replaces the entry, never pastes, Escape); edit row Copy copies the result; Not changed rows have no Result Copy;
   card row recorder/apply/clash with three keys; 390 px no overflow; RTL result.
8. Mac (S5): `PillSymbol.edit` (`pencil.line`), `PillContent` states §5 with two actions on done-edited (`copyOriginal`,
   `copyResult`), `MenuContent` items §6, `ShortcutRow` edit, `ShortcutsState` `chords.edit`; tests in `PillContentTests`
   (every string, both buttons fit 300 pt at 10 pt padding), `MenuContentTests`. Re-render with `--render-*` for the review.
9. Known bug seen while capturing (not part of #74): on the Dictation page the filter row's **Clear** button is unstyled —
   `styles.css` scopes `.sfilt .clr` to `#p-history` only (L2790). Fix by widening the selector to `.sfilt .clr`.

## 9. Re-running the captures

```sh
docker run -d --name p74-mockvite -p 127.0.0.1:5175:5174 -v "$PWD/web:/web:ro" -v p74-web-nm:/web/node_modules -w /web node:22.23.4 \
  sh -c "cp -r /web /tmp/w; cd /tmp/w && rm -rf node_modules && npm ci --no-audit --no-fund && VITE_MOCK=1 npx vite --host 0.0.0.0 --port 5174 --strictPort"
IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' p74-mockvite)
APP_URL=http://$IP:5174 ONLY=1A,1B,1C THEME=light design/whisper-ui/tools/run.sh p74-review.cjs   # run per theme / small ONLY sets (memory)
A="$HOME/Applications/Whisper Dictate.app/Contents/MacOS/WhisperDictate"
"$A" --render-ui <dir>; "$A" --render-p58 <dir>    # copy 55a-menu-*, 55b-pill-*, 58b-pill-*, 58a-full-shortcuts-* to review-out/p74/src/
APP_URL=http://$IP:5174 design/whisper-ui/tools/run.sh p74-mac.cjs
docker rm -f p74-mockvite && docker volume rm p74-web-nm
```
