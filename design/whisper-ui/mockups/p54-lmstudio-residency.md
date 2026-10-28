# #54 · LM Studio residency — copy + state spec (chosen, 2026-10-28)

> **Copy and state only.** No geometry, no new icons, no CSS class, no production code, no screenshots. Nothing is built and
> nothing is committed. **The wording is ours:** the owner delegated it on 2026-10-28, so every string below is **chosen**, not
> proposed — there is no approval gate and no open copy question. The residency behaviour is the owner's final shape: loaded
> **only if not already loaded**, unloaded **when the whole run finishes** and only **if we loaded it**, with `ttl` kept on the
> chat requests purely as a safety net (never shown to the owner).

| | |
|---|---|
| Screen | System → **Wording** → Text model card, source **LM Studio** (`web/src/components/TextModel.tsx`, the `source === "lmstudio"` branch) |
| Spec | this file |
| Decisions | `../decisions.md` §54 (54a–54g) |
| Captures | none — copy only, no layout change |
| Behaviour it describes | read `/api/v1/models` → load only when the model is not in `loaded_instances` → run → unload the instance **we** created when the run ends → `ttl` on the chat requests only if our unload fails |
| Facts used | `GET /api/v1/models`, `POST /api/v1/models/load`, `…/unload`, per-request `ttl`; v1 needs LM Studio **0.4.0+** (older servers 404 and only serve `/api/v0/models`) |
| Reuse | `.hint.top` (card footnote) · `.tmnote` (`Note` component) · `.p44tick` + `.p44why` (the Whisper switch) · `.sub tm` (Model facts) — all shipped |

---

## 1 · What this is, and who it is for

The owner runs clean-up on an 8 GB laptop. **Built-in** runs on the GPU worker and already says what it does with memory:
*`Loaded when a clean-up starts and unloaded after 5 minutes idle. Nothing leaves this machine.`* **LM Studio** is a model
server at a Base URL that is usually **another box on his network**. Its footnote today is the generic *"Clean up sends the
transcript lines to this model. Nothing else leaves this machine."* — no loading, no unloading, and no hint that the model is
not on this machine.

The question this footer answers: *"what happens to the model when I clean up, and what leaves this machine?"* — one line, and
nothing at all while the run is in flight.

## 2 · Layout — unchanged

No new block, no new row, no icon. Three shipped slots are used, in this order inside the existing LM Studio block:

```
[seg]  Built-in · LM Studio · Ollama · Cloud
<dl class="kv tm">
  Base URL   [input]                        ● Running          ← unchanged
             hint
  Model      [picker]
             <sub> 32k context · loaded                        ← unchanged (already says `loaded`)
</dl>
+  <Note>   ← 54b, only when the server is older than 0.4.0    (existing .tmnote, same slot as
                                                              "No models found at …")
+  .p44tick ← 54d, label + .p44why                              (same block the Built-in panel uses)
[fbar]      Test / Refresh                                     ← unchanged
[hint.top]  S1 / S1-old                                        ← unchanged slot, new text
```

**Desktop (2560):** the card is unchanged in size; S1 is one line at 1118 px, 54b adds one note box in the old-server state
only. **Phone (390):** no new element and no new row. S1 wraps: the generic line is **≈2 lines** today (84 chars), the chosen
line is **≈3 lines** (131 chars) — one extra *wrapped* line inside the same `hint.top` block, no new row; the extra words are
the ownership caveat the footer now carries for the owner. 54b appears only on an old server, where a wrapped 3-line note is
unavoidable (it is the whole message). **All line counts here are estimates** from the shipped 12 px `.hint` in a ≈332 px card
— this change renders no screenshots, so nothing here is measured.

## 3 · Copy — final strings

### 54a · Footer line, LM Studio — **chosen**

`Loaded for a clean-up and unloaded when the run ends — unless you loaded it yourself. Only the transcript lines go to that machine.`

131 characters, two sentences, same clause order as the built-in (when it loads → when it goes → what leaves). Sentence by
sentence:

1. `Loaded for a clean-up and unloaded when the run ends` — exactly the built behaviour: one load per run, one unload when the
   whole run finishes. **No `5 minutes`**: that window belongs to the built-in's own sentence and is *not* true here (the
   `ttl` is our fallback, not a timer the owner should plan around). `the run` is the app's own word for a clean-up run
   (*`3 runs on this transcript`*, #46d).
2. `— unless you loaded it yourself` — the app unloads **only** an instance it created (54f, folded here on purpose).
3. `Only the transcript lines go to that machine.` — the built-in's *"Nothing leaves this machine"* is false here, so the
   sentence says what is sent and where. `that machine` is the Base URL box directly above (the LAN address); `over your
   network` was rejected because the Base URL is often `host.docker.internal:1234`, i.e. this same machine.

The owner-visible consequence: **no idle window, no countdown, no "unloading…"**. If the model is still listed as loaded after
the run ends, either the owner loaded it, or our unload failed and `ttl` is quietly finishing the job — neither is worth a
sentence on this card.

**When the server is older than 0.4.0** the footer becomes **S1-old** (45):
`Only the transcript lines go to that machine.` — the lifecycle clause would be false, and 54b carries the reason.

### 54b · LM Studio older than 0.4.0 (`/api/v1/*` answers 404) — decided string

Visible without opening anything, **next to the source** (note box directly under the `kv` block, above the footer):

`This LM Studio is older than 0.4.0, so the app can't load or unload the model through its API — clean-ups still work as before. Update LM Studio, or keep the model loaded yourself.`

180 characters; title of the note: `LM Studio 0.4.0 or later is needed`. State → the *state*, then the consequence, then both
ways out — the same order as the shipped *"No cloud provider…"* note. While this state is on screen the Whisper switch (54d) is
hidden, because the load/unload dance does not run.

### 54c · LM Studio unreachable (connection refused / timeout) — decided: reuse, add nothing

The card already says it, in shipped strings, and **no residency sentence is added** for this state:

- `● Not running` — `StatusLine`, next to Base URL (`on={localRunning}`).
- `No text model found.` (20) — the existing footer message (`footMessage`, `!localRunning`).
- plus, when **both** local servers are down, the existing note `Nothing is running on this machine` (unchanged).

The footer footnote (54a) is already suppressed when `!probeNow.running`, so the two never contradict each other. A clean-up
started while the server is down fails with the backend's own message — the run's error, not this card's.

### 54d · The `Unload Whisper while cleaning up` switch, under LM Studio

**Label — reuse verbatim: `Unload Whisper while cleaning up`.** It is one global setting (`unload_whisper`), the same switch the
Built-in panel shows; renaming it for one source would make one behaviour look like two. Whisper is released on the worker
**before** the LM Studio call and reloads on the next transcription — which is what the sub-line says.

Sub-copy, exactly one of these in the existing `.p44why` line:

| state | string | source |
|---|---|---|
| on, Whisper resident | `Whisper gives back 1.5 GB on the worker while the clean-up runs; the next transcription reloads it (about 4 s).` | **chosen** (54d-1) |
| built-in, same state | `Whisper gives back 1.5 GB while the clean-up runs; the next transcription reloads it (about 4 s).` | shipped, **unchanged** |
| Whisper already unloaded | `Whisper is not loaded right now; it gives back up to 1.5 GB while the clean-up runs.` | **reuse verbatim** (54d-2) |
| no figure published | `Whisper is unloaded while the clean-up runs; the next transcription reloads it (about 4 s).` | **reuse verbatim** (54d-3) |

54d-1 is the shipped sentence with one insertion — **`on the worker`** — so the memory is freed *during the run*, on the
machine that holds it, and the reload cost is stated. The figures, the `about 4 s` and the `;` construction are unchanged.

**Disabled / hidden states:**

| case | what the card does | why |
|---|---|---|
| GPU worker offline | **hide** the switch (and its line) | there is no Whisper to unload; the Built-in panel is absent in exactly the same situation. If a visible dead switch is ever preferred: `The GPU worker is offline — there is no Whisper to unload.` |
| LM Studio < 0.4.0 | hide (54b explains) | the load/unload dance does not run, so the switch would name an effect that never happens |
| switch off | **no warning line under LM Studio** | the shipped warning `With this off, a clean-up can fail with "Not enough VRAM".` is about *this card's* VRAM feeding the *built-in* model; for a model on another machine the card cannot predict it, and a false alarm is worse than silence. The Built-in panel still shows its own warning whenever the tick is off |

Turning the switch **off** under LM Studio gets **no confirm dialog**: the shipped confirm quotes a VRAM failure the app cannot
predict for a remote model. The Built-in panel already carries the consequence.

### 54e · From the last batch to the unload — silence

| moment | card shows | why |
|---|---|---|
| clean-up starts, model not loaded, app calls `load` | **nothing changes** | the run has its own progress (`3 of 7 batches`, `Stop` — #46e) on the job page; a second spinner here answers the same question twice, and this card is not open during a run |
| run in flight, model loaded | `32k context · loaded` in the existing Model facts line | already there, no new string |
| **last batch finishes → app unloads the instance it created** | **nothing** — no `Unloading…`, no toast, no bar | the unload is the end of the run the owner already watched finish; it takes a moment and needs no action. A line would only ever be seen by accident (this is a settings card) and would be wrong for a model the owner loaded himself |
| run finished, our unload succeeded | facts line loses `loaded` on the next read | — |
| run finished, our unload **failed** | **nothing** | `ttl` unloads it a few minutes later; showing a failure the owner cannot act on and that fixes itself is noise. The visible evidence is the word `loaded`, which is true |
| model was loaded by the owner before the run | **nothing**; it stays loaded after the run | that is the promised behaviour (54a's caveat), not an event |

Implementation note (no copy): `/api/textmodel/probe` is cached 60 s and only re-read on open / `Refresh` / the existing
residency beat (`onResidency`, which fires after a clean-up run). That beat already exists; it must re-probe the **local**
source as well, otherwise the facts line can stay silent about a model the run just loaded or just unloaded. Never poll while
idle.

### 54f · "Loaded by you" — folded into 54a, no own row

The caveat lives as clause 2 of 54a (`— unless you loaded it yourself`). Not a second line, and **not** a per-row
`loaded by you` in the Model facts: ownership is not reliably knowable across an app restart, so a row-level claim would
sometimes be wrong, while the caveat is true in every state and costs 33 characters instead of a line.

## 4 · State matrix

Values: **S1** = 54a footer · **S1-old** = `Only the transcript lines go to that machine.` · **S2** = 54b note ·
**S3** = existing `● Not running` / `No text model found.` · **W** = Whisper switch.

| # | State | S2 note | W | Model facts | Footer |
|---|---|---|---|---|---|
| 1 | LM Studio 0.4.0+, model not loaded | — | shown | `32k context` | S1 |
| 2 | Clean-up starts, app is loading the model | — | shown | unchanged until the next read | S1, no spinner |
| 3 | Run in flight | — | shown | `32k context · loaded` | S1 |
| 4 | Run finished, we loaded it → unloaded | — | shown | `32k context` after the next read | S1 |
| 5 | Run finished, model was **already loaded** (owner) → left alone | — | shown | `32k context · loaded` | S1 (the caveat is the answer) |
| 6 | Our unload failed → `ttl` finishes it | — | shown | `… · loaded` until then | S1 |
| 7 | LM Studio older than 0.4.0 (`/api/v1` 404) | **S2** | hidden | unchanged | **S1-old** |
| 8 | Unreachable (refused / timeout) | — | shown | — | none (suppressed) · footer msg **S3** |
| 9 | Server answers, lists no models | existing `No models found at … — check the Base URL and press Refresh.` | shown | — | S1 or S1-old |
| 10 | GPU worker offline | — | hidden | — | unchanged |
| 11 | Whisper already unloaded (worker up) | — | shown, 54d-2 line | — | unchanged |
| 12 | Source = Ollama / Built-in / Cloud | — | — | — | **unchanged** (generic / built-in / cloud strings; Ollama keeps the generic line) |

## 5 · Interactions & accessibility

- The switch is the shipped checkbox + `.sw2` label, 44 px row on a phone; `aria-label` stays `Unload Whisper while cleaning up`.
- The `.p44why` sentence should be `aria-describedby` on the checkbox (today it is a sibling paragraph the screen reader does not
  connect). One attribute, no geometry; applies to the Built-in panel too.
- Colour is never the only signal: `● Not running` carries the word, `loaded` is a word, the note has a title.
- 54b is a `.tmnote` (`<div>` with `<b>` title) — real text in reading order, no `role="alert"`: the state is stable, not an event.
- Contrast: `.hint` and `.p44why` use the shipped `--muted` token and `.tmnote` the shipped `--text`/`--muted` pair — **no new
  colour is introduced**, so contrast is unchanged by #54 (not re-measured here).
- No focus trap, no dialog, no new tab stop except the switch itself. Nothing here is a task gate: a clean-up never asks.

## 6 · Handoff — what has to change, and what answers the old string

`web/src/components/TextModel.tsx` (implementation, another agent):

1. `footnote()` — add an `lmstudio` branch **before** the generic return: S1 when the server can be managed, S1-old when it
   cannot, `""` when `!probeNow.running` (as today). **Ollama keeps the generic string; the built-in branch is not touched.**
2. New `Note` (54b) inside the LM Studio block, after `</dl>`, only in the unsupported state, titled
   `LM Studio 0.4.0 or later is needed`.
3. New `.p44tick` block for LM Studio: same markup as `BuiltinPanel`, sub-line = 54d-1 / 54d-2 / 54d-3 chosen exactly as
   `whisperLine()` chooses today (add an `on the worker` variant rather than a second helper).
4. The card needs to be **told** two things it cannot infer: whether `/api/v1` is supported by this server, and the model's
   loaded state from `loaded_instances[]`. Names are the backend owner's; the card must not guess either (no "try and see").
   Nothing here needs `model_idle_unload_min` — the LM Studio card never prints an idle window.

Strings that change (grep targets, all in `TextModel.tsx`): the **LM Studio** branch of `footnote()` only —
`Clean up sends the transcript lines to this model. Nothing else leaves this machine.` (kept for Ollama) ·
new `on the worker` variant in the Whisper sub-line. Nothing else: the built-in sentence keeps its words including `5 minutes`.

Tests asserting a string this change touches:

| file | line | asserts | after #54 |
|---|---|---|---|
| `web/src/test/textmodel.test.tsx` | 111 | the **LM Studio** footnote = generic line | **must change** to S1 (its fixture is LM Studio with a loaded Qwen) |
| `web/src/test/textmodel.test.tsx` | 472 | built-in footnote incl. `5 minutes` | passes unchanged (built-in branch untouched) |
| `web/src/test/textmodel-builtin.test.tsx` | 195 | built-in footnote incl. `5 minutes` | passes unchanged (same reason) |
| `web/src/test/textmodel-builtin.test.tsx` | 155 | `checkbox` named `Unload Whisper while cleaning up` | unchanged; the new LM Studio copy must not add a second checkbox of the same name in one render |
| `web/src/test/history-search.test.tsx` | 680, 738 | `Nothing leaves this machine` — **Local index**, not this card | untouched |

New tests the stage should carry (copy-level, no geometry): LM Studio + 0.4.0 → S1; LM Studio + 404 → 54b note + S1-old and no
switch; LM Studio down → `No text model found.` and no footnote; Whisper not loaded → 54d-2.

## 7 · Built copy (chosen under the owner's 2026-10-28 delegation)

**No approval gate.** These four strings are final and are what gets built:

1. **54a** — `Loaded for a clean-up and unloaded when the run ends — unless you loaded it yourself. Only the transcript lines go to that machine.`
2. **S1-old** (server older than 0.4.0) — `Only the transcript lines go to that machine.`
3. **54b** — `This LM Studio is older than 0.4.0, so the app can't load or unload the model through its API — clean-ups still work as before. Update LM Studio, or keep the model loaded yourself.` (note title: `LM Studio 0.4.0 or later is needed`)
4. **54d-1** — `Whisper gives back 1.5 GB on the worker while the clean-up runs; the next transcription reloads it (about 4 s).`

**The built-in line is unchanged** by #54, words and `5 minutes` included:
`Loaded when a clean-up starts and unloaded after 5 minutes idle. Nothing leaves this machine.`

One implementation ambiguity, no copy question: **ownership across an app restart.** The app remembers the instance id it
loaded; after a restart it cannot know that the loaded instance was ours. Then it must **not** unload it (leave it loaded —
the safe direction), and the `ttl` safety net is what eventually frees it. Nothing in the copy changes because of this: 54a
says *"unless you loaded it yourself"*, which stays true either way.
