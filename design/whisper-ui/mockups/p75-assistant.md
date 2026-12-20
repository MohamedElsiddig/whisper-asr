# #75 — Assistant key (P8.1 item 4) — spec

Design only: no `web/`, `app/` or `dictate/` change. Plan: `docs/plans/P8.1-PLAN.md` → Item 4 (owner, 10 Nov: all recommended
except **A2** — the assistant (picking the action and writing summaries/answers) uses **the configured Text model, including
Cloud**, so the existing cloud privacy note shows where an answer used it; A1 ⌃⌥A / Meta+Alt+A; A3 general questions refused;
A4 > 30 min asks first; A5 "start recording" opens the Record page; A6 Copy only, never pasted; A7 history + Ask again;
A8 documents by voice allowed, always confirming and naming the provider; A9 voice answers off until a voice is downloaded;
A10 layout = this review).

Prototype `changes/75-assistant.js`, captures `review-out/p75/` (`tools/p75-review.cjs` console, `tools/p75-mac.cjs` Mac,
shared drawing `tools/p75-maclib.cjs`, sample `tools/p75-sample.cjs`). Console base = the current web source (#71 layout d +
#72 Dictation page + #73 Tone per app built and live; #74 edit rows and the Edit selection card row from the working tree,
being built) in a `VITE_MOCK=1` Vite in Docker; read-only (non-GET aborted; provider `/models` and `/test` stubbed). The 16
takes (7 assistant entries + the 9 #74 takes), recording titles, answers and the text models `sample-7b-instruct` /
`sample-cloud-model` are **[sample]**. CURRENT on the Dictation page = today's build given the **same** takes: an assistant
entry falls back to a plain *Dictate* row (its `text.copy` = answer ?? question as the text). Mac CURRENT = the installed app's
own offscreen renders (`--render-ui`, `--render-p58`) and, for Settings / menu, the approved #74 base (p74-mac.cjs drawing);
NEW = those with only the named part redrawn (Inter stands in for SF Pro, colours sampled from the render).

## 1. Who and what

The owner presses ⌃⌥A anywhere and asks about his own recordings ("summarise my last recording", "what did we say about the
budget?", «لخّص آخر تسجيل»). At a glance: *it's listening* → *it understood X* → *the answer, with Copy / Open*, or a short
*can't / which one? / are you sure?*. Nothing is ever typed into the app he is in. Later, on the Dictation page: *what did I
ask, what was the answer, where did it come from*, Copy, Ask again. Secondary: intent, model, timings.

**Assistant colour = teal** (console `--ask` #0f766e light / #2dd4bf dark, 5.5:1 / 9.8:1 on surface; Mac
`Theme.assistantInk` #0E7C74 / #40D2C2), distinct from translate blue and the edit/text-model purple. New glyph **ask**
(speech bubble with "?", 24-grid, 2 px stroke; path in the prototype; SF Symbol `questionmark.bubble` on the Mac).

## 2. Changes (one image set each; recommended order 75-4 → 75-1 → 75-3 → 75-2 → 75-5)

| # | Change | Effort · impact |
|---|---|---|
| 75-1 | **Dictation page**: how an assistant entry shows (A answer-first · B question-first · C chat pair), its states, Mode filter gains **Assistant** | M · high |
| 75-2 | **Dictation card**: a fourth shortcut row **Ask assistant ⌃⌥A** after Edit selection | S · medium |
| 75-3 | **Assistant settings**: where they live (A own tile in Machines & models · B a row + panel in the Dictation card · C a tile in Text & documents) and what they hold | M · medium |
| 75-4 | **Mac pill**: where the answer shows (A card grows from the pill · B pill + panel · C gist + Show all) and every state | L · high |
| 75-5 | **Mac Settings → Shortcuts** fourth row + header chip; **menu** *Ask Assistant ⌃⌥A*, *Last Answer…* | S · medium |

## 3. 75-1 Dictation page

### 3.1 Options

| | **A · Answer-first (recommended)** | B · Question-first | C · Chat pair |
|---|---|---|---|
| Row headline | the **answer** (`text.copy`), 2 lines like every take; no answer → the question | the question, bold, with the ask glyph | question bubble (right, inset) + answer bubble (left, teal-soft, 3 lines) |
| Under it | meta starts with **? “question”** (glyph + quoted question, `--text-2` 600), then `Mail · Mac · Assistant · Summarise · 1.8 s` (+ `☁ cloud` in amber when a cloud Text model answered) | `→ one-line answer` (muted), then the meta line | the meta line (no step strip) |
| Step strip | `✓ Heard Turbo · ✓ Understood Summarise · Weekly sync · ✓ Answered sample-7b-instruct · ✓ Copied` | same | none (the bubbles are the story) |
| Fits #72 / #74-1 A | yes — the same text-first rule as edits (#74-1 A); the row's Copy copies what the headline shows | breaks it: the headline (question) is not what Copy copies | a new row shape; twice as tall; RTL bubbles flip |
| Weak spots | the question is secondary (fine: 3–8 words, always on the meta line) | answers truncated to ~70 chars; double truncation on a phone | 3-line bubbles hide most of a summary; heaviest on a phone |

**Recommendation: A.** Same rule the owner approved for edits (#74-1 A): the headline is the useful text and the row's Copy
copies exactly it; the ? “question” chip marks an assistant entry the way ✎ “instruction” marks an edit, so the page keeps
one row shape. Opening shows the question, the understood line, the full answer and the sources.

### 3.2 Words and fields (A; B and C open the same way)

| Field | Words |
|---|---|
| Meta mode | `Assistant · <intent>`: Summarise · Ask · Copy transcript · Translate · Documents · Open · Record · Read aloud · Status · Help · Not supported |
| Status (one word + reason, #72-3) | **Answered** (ok; `you copied the answer` / `opened in the browser` / `read aloud` / empty) · **Declined** (amber; `you said no · nothing was sent`) · **Refused** (amber; `not something the assistant does`) · **Not answered** (amber; `3 recordings matched · none picked` / `the question expired`) · **Failed** (red; `needs a text model` / `took too long` / `no question heard`) · **Asking** (busy; `summarising part 2 of 4`) · **Waiting for you** (busy; `Generate documents? — answer in the Mac app`) |
| Steps (strip) | `✓ Heard Turbo` · `✓ Understood <intent> · <target>` · `✓ Answered <model>` / `☁ Answered OpenCode Go (cloud)` / `✓ Answered no model needed` · `✓ Copied` / `✓ Opened` · or `⚠ Declined` / `⚠ Refused` / `⚠ Not answered` / `✗ Not answered no text model` / `↻ Summarising part 2 of 4` |
| Steps (opened) | `Heard “<question>” — Turbo · 0.6 s` · `Understood <understood> — matched a known command` / `— picked by the text model` · `Answered <model> · local · 6.8 s` (cloud: `<provider> · <model> · cloud · 4.1 s`) · `Copied you copied the answer — in the Mac app` |
| Opened rows | **You asked** “…” + intent tag + Copy · **Understood** (the reply's `understood` line) · **Answer** (pre-line, bullets kept, `dir=auto`) + Copy — or a muted italic sentence when there is none · cloud note under the answer when the Text model was cloud: **“Answered by OpenCode Go (cloud).** The matching transcript lines left this machine; audio stayed here. Set in Text model.” · **Sources** as link buttons (`[1] Weekly sync · 13:32` → `#/job/<id>?t=812`) · **Steps** · **Take** `Mail · Whisper Dictate 0.1.0 on Mac · 1.8 s question audio` |
| Actions | **Ask again…** (inline row, as Re-run edit) · **Re-transcribe question…** · **Open “<target>”** (first source) · Delete. The ⋯ menu: the same. *Re-run clean-up* is not offered (`409 mode_unsupported`). Running: **Stop** (cancel) and the rest disabled. |
| Ask again… row | `Question [summarise my last recording]` (editable) · "Runs here with the Text model (sample-7b-instruct). Nothing is pasted; the new answer replaces this one. Documents still ask first." · Cancel · **Ask again** (primary) |
| Documents from Ask again | amber confirm strip in the entry: "**Generate documents for “Weekly sync” with Claude · Anthropic?** A paid cloud call: the transcript is sent to Anthropic." · Cancel · **Generate** |
| Search | placeholder unchanged; `q` also matches answers (contract) |

Two additive fields the view needs (backend note, not in the plan's §4.4 yet): `steps.assistant.understood` (the reply's
`understood` line, kept) and the client's report (`copied | opened | spoken | declined | dismissed`) on `steps.assistant`
(the plan's `report.assistant.status`). Without them the opened entry shows the intent word instead of the understood line.

Phone (≤ 700 px): step strip hidden (#72), the ? “question” chip first on the meta line, buttons and source links 44 px, the
Ask again row stacks. 0 px horizontal overflow on every capture (`review-out/p75/measure.json`).

### 3.3 Mode filter

The Mode select keeps its place: `All modes · Dictate · Translate · Edit · Assistant` (`?mode=assistant`). Picked → only
assistant entries + *Clear*. Empty: `.sempty` ? **No questions yet** — "Press **⌃⌥A** and ask about your recordings —
“summarise my last recording”, “what did we say about the budget?”, «لخّص آخر تسجيل»." + Clear filters (the real key from
`dictate.json` `shortcuts.assistant`).

### 3.4 States (`p75-1S-states-*`, NEW only)

Ask again open · Asking (progress bar + `Summarising part 2 of 4 · <model>`, Stop; live via the `dictations` / `assistant`
events, #69) · Documents confirm in the console · Answered with a cloud Text model (cloud note) · Refused · Not answered (no
pick) · Failed — needs a text model ("Ask again needs a text model — set one up in Text model") · Mode = Assistant, empty.
History off / loading / error: unchanged (#72-3, #71-11).

## 4. 75-2 Dictation card row

After *Edit selection*: `Ask assistant` · `[⌃⌥A]` · **Change** · `.rowhint` "Press, ask about your recordings". It is
`chordRow("assistant", "Ask assistant")` with everything the other rows have: recorder, Apply/Cancel, conflict line, clash
across **four** keys, #59 single key. Uninstall sentence "…the **three** shortcuts" → "…the **four** shortcuts". Hidden when
the Assistant is off (75-3) or the app doesn't publish `shortcuts.assistant` (an older app). Linux: `Meta+Alt+A`.
Label: *Ask assistant* (a verb like Dictate / Translate / Edit selection) rather than the brief's "Assistant".

## 5. 75-3 Assistant settings

### 5.1 Where (pick one)

| | **A · own tile in Machines & models (recommended)** | B · a row + panel in the Dictation card | C · a tile in Text & documents |
|---|---|---|---|
| Place | tile **Assistant** right after Dictation: `● On` · `⌃⌥A · sample-7b-instruct`; its section = one card | `Assistant  On · sample-7b-instruct · answers shown, not spoken · documents ask first  [Settings…]` after Clean up; the card opens inside the Dictation card | tile after Tone per app, next to the model it uses |
| Pros | state visible on its tile without opening; one card, one Save (#73 pattern); next to the key it belongs to; shown even when the Mac app isn't installed (Linux uses it too) | next to the shortcut and Clean up | next to the Text model and its cloud setting |
| Cons | one more tile on the tab (5 → 6) | the Dictation card (already 9 rows) doubles while open; two Saves in one card; hidden when dictation isn't set up | far from the key; "Text & documents" is about models, not a key's behaviour |

**Recommendation: A** — same reasoning the owner accepted for Tone per app (#73-1 A): its own tile, visible state, one box
one button.

### 5.2 The card (any option)

Header `Assistant` · note "ask about your recordings with ⌃⌥A" · **Save** top-right (disabled "No changes" until dirty; then
`1 change · Cancel · Save`, #73).

| Row | Control | Words |
|---|---|---|
| Assistant | #71-7 switch, on | `⌃⌥A on Mac · Meta+Alt+A on Linux`; off: "the ⌃⌥A key is hidden on Mac and Linux · history keeps past answers" (the other rows hide) |
| Model | read-only pill + link | local: `sample-7b-instruct` · "LM Studio · the Text model · nothing leaves this machine" · **Text model**. **Cloud (A2):** `☁ Cloud` amber pill · "OpenCode Go · sample-cloud-model — the Text model" + the Text model's own `.tmwarn` note: **"The transcript text leaves this machine"** — "Summaries and answers send the matching transcript lines to OpenCode Go. Audio stays here. Open, copy, status and help never use the model." None: `No text model` · "open, copy, status and help still work · summaries and questions need one" · **Set up in Text model** |
| Read answers aloud | switch, **disabled** while no voice (A9) | "No voice installed — **download one in Voices**" (link to `#/system?sec=voices`); with Paradee only: "English: Paradee · Arabic: no voice — Arabic answers stay text". Never downloads. |
| Long summaries | number (min) | "Ask first above [30] minutes" · hint "about 1 minute per 20 minutes on the local model" |
| Documents by voice | select `Ask first` / `Off` | "always names the provider — it may be a paid cloud call" |
| What you can ask | disclosure "▾ 10 commands, English and Arabic" | table Command · Say · بالعربية · note (from `dictate/testdata/assistant.json`), then "Not in v1: sending, deleting, changing settings and general questions — the assistant says “I can't do that”." The Arabic column hides on a phone. |

Tile states: `● On` · `○ Off` (`⌃⌥A hidden`) · amber `Cloud model` · amber `No text model`. Loading / couldn't load per #71-11.
The plan's optional "structured output: yes / prompt only" line (Q8) is left out (it explains nothing the owner acts on).

## 6. 75-4 Mac pill

### 6.1 Where the answer shows (pick one)

| | **A · the pill grows into a card (recommended)** | B · pill + a panel under it | C · gist in the pill + Show all |
|---|---|---|---|
| Shape | 360 pt card from the pill's place: header (glyph · understood line · meta · ✕), answer (13 pt, max 8 lines then scroll), sources, buttons | the 300 pt pill says *Answered* + Hide; a 360 pt panel 8 pt below holds the answer | the 300 pt pill shows one line of the answer + Copy + Show all; Show all opens B's panel |
| Pros | one element to read, place and dismiss; the confirm / choose / long answers fit the same shape | the pill stays today's size | smallest at first |
| Cons | a new, taller shape | two floating things; dismiss both; reading needs a jump | every real answer needs a second step; Copy before reading |

**Recommendation: A.** The assistant's whole value is the answer; a card that grows from the pill keeps one place to look and
one Esc to dismiss, and the confirm, choose and long-answer states are the same card.

### 6.2 States (on A; teal glyph and bars)

| # | State | Glyph | Title | Line 2 / body | Buttons | Dwell |
|---|---|---|---|---|---|---|
| 1 | listening | teal bars | `00:02` | Ask about your recordings | Stop | live |
| – | transcribing | spinner | Transcribing… | as today | — | live |
| 2 | thinking | teal spinner | Thinking… | the understood line as soon as known: `Summarise “Weekly sync” · 42 min` | ✕ (Esc) | live |
| 3 | running | teal spinner + bar | Summarising… part 2 of 4 | `“Weekly sync” · sample-7b-instruct` | ✕ cancels | live |
| 4 | answer | ask | understood line | answer, `Source Weekly sync ↗` | Read aloud (disabled: tooltip "No voice installed — download one in System → Voices") · Open recording · **Copy ↩** | until Esc / click away / next key; auto-hides 30 s after the last hover |
| 5 | answer, Arabic | ask | RTL title and body | `المصدر …` | same | same |
| 6 | answer, cloud Text model | ask | `What did we say about the budget?` | answer + numbered sources + amber note "Answered by OpenCode Go (cloud): the matching transcript lines left this Mac. Audio stayed here." | same | same |
| 7 | confirm documents | amber ⚠ | Generate documents? | `“Weekly sync” · 42 min · expires in 2:00` · "Uses **Claude · Anthropic** — a paid cloud call. The transcript is sent to Anthropic…" | Cancel esc · **Generate ↩** | 120 s |
| 8 | confirm long summary | amber ⚠ | Summarise a 64-min recording? | "About 3 minutes on sample-7b-instruct…" | Cancel · **Summarise ↩** | 120 s |
| 9 | choose | list | Which “design review”? | 3 rows with keys 1–3 (title · date · length) | Cancel esc ("Press 1–3") | 120 s |
| 10 | refused | info | I can't do that | Try “summarise my last recording” | — | 8 s |
| 11 | no match | info | Couldn't find “design sync” | No recording has that name | — | 8 s |
| 12 | no text model | — | **Needs a text model** (red) | Set one in the console | Set Up | 8 s |
| 13 | failed / timeout | — | **The answer took too long** (red) | Nothing changed · 2:05 | Retry | 8 s |
| 14 | documents running → ready | spinner → doc | Writing documents… → Documents ready | provider → `Meeting notes · Translation` | ✕ → Open | live → 8 s |
| 15 | reading aloud (voice installed) | speaker | Reading aloud… | `Paradee · 0:12 of 0:41` | Stop (Esc) | live |
| 16 | expired / app restarted | info | That question expired | Ask again | — | 8 s |

Keys: Return = the default button, Esc = dismiss / cancel, 1–3 = choose, a new ⌃⌥A replaces the card. Nothing is pasted, ever;
Copy uses the transient pasteboard carrier (item 3). VoiceOver: the card is a dialog labelled by its title; the answer is
read once when it appears. Colour is never the only signal (every state has a word; the confirm uses ⚠ + words).

## 7. 75-5 Mac Settings + menu

- **Settings → Shortcuts**: fourth `ShortcutRow` **Ask assistant** · "Press, ask about your recordings." · recorder `⌃⌥A`
  with ⓧ and ▾ (single key), clash rules across four; Restore Defaults restores ⌃⌥A. Header chip `⌃⌥A ? Ask assistant` on a
  new chip line after Edit selection. Hidden (row + chip) when `assistant.enabled` is false.
- **Menu**: *Ask Assistant ⌃⌥A* after *Edit Selection by Voice* (disabled while a take runs); *Last Answer…* after *Copy Last
  Transcript*, only after an answer this session (memory only; reopens the card). *Recent Dictations ›* rows for assistant
  entries: `? “summarise my last recording”`; click copies the answer.
- No "Speak answers" row on the Mac in v1: it lives in the console card (75-3) and is disabled until a voice exists.

## 8. Accessibility

Words + glyphs for every state; teal never alone. Contrast: `--ask` 5.5:1 (light) / 9.8:1 (dark) on surface, the tag text on
`--ask-soft` ≥ 4.8:1; amber cloud note uses the existing `.tmwarn` tokens. Targets: desktop `.btn.sm` 28 px (as the page),
phone 44 px; Mac buttons 30 pt. The ask glyph is `aria-hidden`; the question is real text. Ask again row: `role=group`,
labelled input, Escape returns focus; Asking sets `aria-busy`. The disabled Read aloud switch uses `aria-disabled` and keeps
its reason as visible text.

## 9. Implementation checklist (frontend-dev / Mac, after the owner's decisions)

1. `api/types.ts`: `DictationMode` += `assistant`; `text.command | answer`; `links[]`; `steps.assistant {status, at, sec,
   intent, args_public, source, target_job_id, model, engine, code, understood?, client?}`; `delivered` += `answered`.
   `api/client.ts` `askAgain(id, {text?})`, `assistantConfirm(token, accept)`, `getAssistantSettings` / `putAssistantSettings`.
2. `lib/dictations.ts` (pure, tested): modes += Assistant; `modeOf` → `Assistant · <intent>`; `intentWord`; status/steps/text
   rows per §3.2; `copyTextOf` = answer ?? command.
3. `components/DictationEntry.tsx`: `.ins`-style ? chip (`.dk-meta > .ask`), You asked / Understood / Answer / Sources rows,
   cloud note, actions Ask again… (copy `.dk-reedit`), Re-transcribe question…, Open target, Stop while running, documents
   confirm strip. `Icons.tsx` += `i-ask`, `i-cloud` (exists in Cloud.tsx — reuse).
4. `pages/Dictation.tsx`: empty state for Mode = Assistant with `shortcuts.assistant` through `macChord`/`linuxChord`.
5. `components/DictationCard.tsx`: `ShortcutKey` += `assistant`; `chordRow("assistant", "Ask assistant")` + hint; four-key
   clash; Uninstall "four shortcuts"; hidden when off.
6. New `components/AssistantCard.tsx` + tile in `System.tsx` (option A) using `.sysd-t`, `.kv`, `.lswitch`, `.tmwarn`,
   `.sel`, one Save (#73 `p73-bar` pattern). Tokens `--ask`, `--ask-soft`, `--ask-border` in `styles.css` (both themes).
7. Tests (vitest): every §3.2 status/step; filter `?mode=assistant`; Ask again (edited text, replaces, never pastes, Escape);
   Copy copies the answer (or the question when none); cloud note only for `engine: "cloud"`; settings dirty/save, Read aloud
   disabled with no voice, cloud note with a cloud Text model; card row with four keys; 390 px no overflow; RTL answers.
8. Mac (S5): `PillSymbol.ask`, `Theme.assistantInk`, the card view (`AnswerCard`) with the 16 states of §6.2, keyboard
   (↩ / esc / 1–3), `MenuContent` items, `ShortcutRow` assistant, `ShortcutsState` `chords.assistant`; tests in
   `PillContentTests` (every string fits 360 pt), `MenuContentTests`; re-render with a `--render-p75` mode for the review.

## 10. Re-running the captures

```sh
docker run -d --name p75-mockvite -p 127.0.0.1:5176:5174 -v "$PWD/web:/web:ro" -v p75-web-nm:/web/node_modules -w /web node:22.23.4 \
  sh -c "cp -r /web /tmp/w; cd /tmp/w && rm -rf node_modules && npm ci --no-audit --no-fund && VITE_MOCK=1 npx vite --host 0.0.0.0 --port 5174 --strictPort"
IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' p75-mockvite)
APP_URL=http://$IP:5174 ONLY=1A,1B,1C THEME=light design/whisper-ui/tools/run.sh p75-review.cjs   # small ONLY sets per theme
A="$HOME/Applications/Whisper Dictate.app/Contents/MacOS/WhisperDictate"
"$A" --render-ui <dir>; "$A" --render-p58 <dir>   # copy 55a-menu-*, 55b-pill-*, 58b-pill-* (+ review-out/p74/src/p74-4-settings-new-*) to review-out/p75/src/
APP_URL=http://$IP:5174 design/whisper-ui/tools/run.sh p75-mac.cjs
docker rm -f p75-mockvite && docker volume rm p75-web-nm
```
