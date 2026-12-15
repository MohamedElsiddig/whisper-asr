# Whisper ASR console: spec

Mockup: `mockups/console.html` (self-contained; Inter + JetBrains Mono from Google Fonts, inline SVG icons).
Target: `reference/reference.png` (2560×1440 light) and `reference/direction.png` (390 phone, dark).

## URL contract (review tooling)

| param | values | default |
|---|---|---|
| `theme` | `light`, `dark` | light |
| `c` | comma list of change numbers 1–9 | none = baseline |
| `state` | `done`, `running`, `empty`, `recording` | done |
| `page` | `transcribe`, `history`, `system`, `api` | transcribe |
| `debug` | `1`: writes `data-debug="sw=… iw=… over=…"` on `<html>` (overflow check) | off |

Every element a change touches has `data-change="N"`. The baseline (no `c`) reproduces the reference, including its two bugs (clipped status column, SAMPLE badge overlap), with the real machine values swapped in.

## Real values (never gpu-laptop / RTX 4070 / CUDA)

- Under the logo: `this Mac · M5 Max`. Model pill: `large-v3-turbo · mlx · fp16`. Health pill: `● Healthy` (no temperature).
- Runtime line: `metal · mlx` | `greedy decode · anti-loop on` | `queue 0 waiting` | `uptime 1 h 04 m`. Right side: `200 MB max · one job at a time on the GPU`.
- MODEL MEMORY tile: `1.6 / 36 GB unified`, bar at 4.4 %.
- Endpoint: `OpenAI-compatible` / `http://localhost:9000/v1`.
- Real jobs: clip20.ogg (20.0 s, ar, 5 segments, 1.38 s, 14.5×) and conversation.m4a (26:14.7, 23.6×). Every other row is tagged `SAMPLE`. The chart legend says "chart is sample data".

## Tokens

| token | light | dark baseline (before 8) | dark with change 8 |
|---|---|---|---|
| `--bg` page | #f6f7f9 | #0f1115 | #0d1117 |
| `--surface` card | #ffffff | #16191f | #121722 |
| `--inset` drop zone, transcript, pills | #f1f3f6 | #1c2027 | #171d2a |
| `--border` | #e3e6ec | #272b33 | #232a38 |
| `--row` table rule | #e3e6ec | #23272e | #1b212e |
| `--border-strong` dashed, separators | #d3d8e2 | #353a44 | #2e3647 |
| `--text` | #0e1626 | #e5e7eb | #e8edf6 |
| `--muted` secondary | #667085 (4.97:1 on white) | #6b7280 (~3.8:1, fails) | #a3adbf (≥ 7:1) |
| `--faint` micro labels | #8b95a7 (3.0:1, see doubts) | #4b5563 (fails) | #8b95a7 (5.9:1 on card, 5.6:1 on inset) |
| `--primary` | #2563eb (5.2:1 with white) | #2563eb | #7aa7ff, text #0b1220 (7.9:1) |
| `--primary-soft` active nav, done badge | #eef4ff | #1b2540 | #16233c |
| `--green` / soft | #12855b / #e7f7f0 | #22c55e / #11261a | #34d399 / #10261f |
| `--amber` running | #b54708 / #fffaeb | — | #fbbf24 / #2a2112 |
| `--rec` record dot | #e5383b | — | #f87171 |

Radii: cards 10 px, controls 8 px, chips 5–6 px, pills full. Card shadow (light only): `0 1px 2px rgba(16,24,40,.05), 0 3px 10px rgba(16,24,40,.045)`.

Type (Inter, tabular figures; JetBrains Mono for times, paths, code and the model pill):
micro-label 10.5 px/600/uppercase/+.05em · UI 12–13 px · card title 13 px/600 · page title 15 px/600 · KPI value 22 px/600 · stat value 15 px/600 · transcript 15–15.5 px/1.75 · mono 11–12 px.
On phone: page title 17 px/700, KPI 20 px, transcript 16.5–17 px, inputs 16 px (no iOS zoom).

Spacing: 4-pt base. Main padding 14 / 22 / 16 px. Grid gap 14 px. Card header 44 px (job header 50 px), body padding 12–13 px.

## Layout

**2560×1440 desktop:** sidebar 232 px (logo, 4 nav items at 33 px, endpoint box pinned bottom) · top bar 60 px · 4 KPI tiles (81 px) · runtime line · work grid `1fr 340px`. Left column: New transcription (44 + 152 px drop zone), then the job card, which fills the remaining height in the baseline. Right column: Processing speed, then Request log, which fills the rest. Nothing scrolls at 1440 px high.
**701–1180 px:** single work column. The right-column cards sit side by side below it.
**≤700 px (390 phone):** sidebar hidden. Sticky top bar (title, health pill, 44 px theme button). KPI tiles 2×2 with a 10 px gap, 16 px gutter. The runtime line wraps (uptime hidden). Card order: new, job, speed, log. Stats grid 3 columns. In the baseline the log shows FILE | AUDIO, as in direction.png. Buttons are 40 px tall, list rows 44 px. With change 9, a tab strip under the top bar replaces the sidebar.

## Changes (each `c=N`)

1. **Timed segments.** Player bar (30 px play button, `0:04` / scrubber with segment ticks / `0:20`, `1×` speed). An ordered list of segments: a mono timestamp chip (a button that seeks) plus the text with `dir="auto"`. The list is `dir="rtl"` for Arabic, so the chip sits at the start of the line. The active segment uses primary-soft. The card fits its content; the list caps at `min(56vh, 620px)` and scrolls.
2. **Language & prompt.** In the New transcription header: `Language` with a segmented control `Auto | Arabic | English` (Arabic pressed), then a 300 px input with the placeholder "Names & terms (helps spelling)". On phone both go full width on their own rows.
3. **Running** (`state=running`). The header shows a `● running` amber badge and a Cancel button (top right). Progress line `transcribing… 41% · 0:08 of 0:20 · ~1 s left` over a 6 px bar. With change 1, the segments stream in, ending in a faint `…` placeholder row. "Queued · 2" list (SAMPLE rows) with remove buttons; the runtime line changes to `queue 2 waiting`. Without change 3: a "running" badge over a grey "Transcribing…" box.
4. **Request log.** CSS grid `36px 1fr 50px 40px 7px`: TIME | FILE (ellipsis, then an 8.5 px SAMPLE badge that never shrinks) | AUDIO | SPEED | status dot (with sr-only "ok"). Rows are buttons (hover inset; current job is primary-soft) and open the transcript. Phone: TIME hidden.
5. **Recording** (`state=recording`). The drop zone becomes a recorder: pulsing red dot, "Recording", mono timer `00:12`, mic name, live waveform (past bars in primary, future bars as a dotted baseline), level meter, `Discard` + `Stop & transcribe` (primary). Without change 5, the state shows the normal drop zone.
6. **Export bar.** `Copy text` · `Copy with timestamps` | download group `.txt .srt .vtt .json` · `New` (primary, right). Wraps to two rows on phone.
7. **Empty** (`state=empty`). Replaces the transcript card: icon, "No transcript yet", one hint line, a curl example with a Copy button, and an "API reference →" link. Without change 7: an empty grey card with "No file yet".
8. **Dark polish.** Switches dark to the direction.png palette (table above). Muted text is ≥ 4.5:1 on every dark surface. Primary becomes #7aa7ff with dark text. The theme toggle flips between moon and sun.
9. **History / System / API pages.** Nav and pages carry `data-change="9"`. The pages render for any `page=` value; `c=9` adds the phone tab strip.
   - History: search input, language segmented control, status select, date select, Export CSV (top right). Table columns: DATE | FILE | DURATION | LANGUAGE | SPEED | STATUS | actions (Open, .txt, ⋯; Retry for failed). Search and filters work live. Empty result: "No jobs match these filters." Footer: count plus a note on what SAMPLE means. On phone the table scrolls inside its card.
   - System: Worker card ("native MLX on this Mac", ● Running, Restart) listing host, runtime, model, model path `~/.lmstudio/models/mlx-community/whisper-large-v3-turbo` (copy button), memory bar, `greedy decode · anti-loop on`, limits, queue, uptime. Containers card: app, db with status, memory (SAMPLE), uptime, and the note "The worker runs outside Docker so it can use the Metal GPU."
   - API: Base URL with Copy. `POST /v1/audio/transcriptions` with a parameter table (file, model, language, prompt, response_format) next to curl | python tabs and a response tab set for json | text | srt | vtt | verbose_json. `GET /v1/models` with curl and a response.

10. **Document generation** (`c=10`, data model in `docs/API-CONTRACT.md` › Document-generation providers).
   - On the System page, a full-width card titled "Document generation", subtitle "writes the requirements doc + English translation".
   - Provider rows: Claude/anthropic (key ••••a1b2, `claude-opus-5-5`, Default, ✓ ok · 0.8 s); OpenAI (no key, `e.g. gpt-5`); OpenCode Zen (`https://opencode.ai/zen/v1`, ✗ invalid key, in edit state: password field + Show/Hide, Save/Cancel); OpenCode Go (`subscription` tag, `https://opencode.ai/zen/go/v1`, `e.g. glm-5.1`, no key); then "+ Add custom (OpenAI-compatible)". The footnote states how keys are stored and when transcripts are sent.
   - Rows are a 6-column grid on desktop and stack below 1180 px.
   - In the export bar, a secondary split button "Generate documents · Claude" with a ▾ menu listing the other keyed providers plus "Manage providers…". New stays the only primary action. Add `&menu=1` to render the menu open for review.
   - **System corrections with c=9:** the db row is removed; a Settings card holds Audio retention 7 days (0 = delete after transcription) and Model idle unload 5 min; the worker shows "model unloaded · idle" with memory at 0 GB.

   - **Model picker** (`c=10&picker=…`; without `picker` the select/input stays as before).
     - Closed: a 30 px field showing the mono id + "· display name" + ▾. OpenAI is disabled with "add a key to load models".
     - Open: a popover (bottom sheet ≤700 px) with an autofocused "Search models…" input and a list capped at 320 px. Each row has a ✓ when selected, the id (match highlighted), the display name, meta (ctx, price); `claude-opus-5-5` carries a "recommended" badge. Footer: "N models · refreshed 2 min ago · ↻ Refresh". No match → "use '<text>' as a custom id" (Enter). Keys: ↑↓ Enter Esc.
     - Flags: `picker=1` (Claude open), `go` (OpenCode Go open), `loading` (skeleton rows), `error` ("couldn't load models — check key", Retry), `closed`. `&q=` pre-fills the search. Lists, meta and prices are sample data and say so in the footer.

11. **Workers + model detection** (`c=11`; `docs/ARCHITECTURE.md` §13).
   - System page: a full-width "Workers · which machine transcribes" card. Each row: name + kind tag (native MLX | OpenAI-compatible) + mono URL · auth (token saved ••••xxxx / no auth) · live status (● ready / busy (with `state=running`) / offline (hollow dot) / model missing) + latency or last seen · device · model line · Default radio · Test / Edit / Remove.
   - Rows: This Mac (default), 4070 laptop (gpu-laptop), Office iMac (offline, SAMPLE). Then "+ Add worker" with its inline form open (`&add=0` hides it): name, kind segmented control, URL, token/API key with Show, model select "from /v1/models" (OpenAI-compatible only), Test connection result, Cancel / Save. Then the routing radios (default: use the next ready worker) and the localhost footnote.
   - Transcribe: a "Worker" select next to the Language switch; the job meta ends "· on This Mac".
   - `&model=missing`: amber top pill and KPI, a Transcribe banner, and a sub-panel under the This Mac row reading "Model not downloaded · suggested: whisper-large-v3-turbo (MLX, 1.6 GB) · why: Apple M5 Max, 36 GB unified" with "Download to LM Studio folder". `&model=downloading`: a progress bar "41% · 0.7 / 1.6 GB · 20 s left" with Cancel.
12. **Solid switches** (shipped; mirrored from `web/src/styles.css`): every `.seg` / `.tabs` has a grey track (`--seg-track`) and a solid primary active pill. Copy buttons sit outside the tab track (`.tabrow`).

14. **Call recording** (`c=14`). Flags: `src=call`, `rec=picker|nocall|unsupported`, `view=text`.
   - Idle: a compact solid switch "Mic only | Mic + call audio" beside Record, remembered in localStorage. With call audio selected, the hint: "Chrome will ask to share your screen. Pick **Entire screen** and turn on **Share system audio**…". With `rec=unsupported`, the call option is disabled with "Call audio needs Chrome or Brave. Mic only still works here."
   - `state=recording&src=call&rec=picker`: an inline "Step 2 of 2" card with a mini Chrome dialog (Entire screen tab, Share system audio switch ringed), Cancel and "waiting for Chrome…".
   - `state=recording&src=call`: the change 5 recorder with a "● 2 channels: You / Others" tag and two stacked tracks: "You · MacBook Pro Microphone" and "Others · Call · system audio". Each has a waveform, level meter, dB readout and Mute toggle (aria-pressed). Discard / Stop & transcribe.
   - `rec=nocall`: an amber "No call audio detected…" alert with Retry; the call track is flat, reads "no signal" and has an amber border; mic recording continues.
   - Done job with `src=call`: a speaker chip (You = primary-soft, Others = grey) in each segment between the timestamp and the text (RTL order). In full text (`view=text` under c1, or the base box without c1), a chip starts each speaker change. Speaker labels are sample data.

23. **Live transcription** (P3.5, `c=23`).
   - c=23 is drawn on the current real-app look. It switches on 1, 2, 4, 5, 7, 8, 9, 10, 11 and 14, and inlines 12 (solid switches), 17/19 (outlined buttons, `--btn-border` #838b9b / #646e83), 18 (View · Transcript · Documents toolbar + Upload another) and 22a (global recording bar). Language defaults to Auto.
   - Flags:
     - `live=on|off`: both default states. Without it the page uses the remembered `localStorage.liveOn`, default off.
     - `liveu=busy|offline`: live unavailable.
     - `state=finalizing`.
     - `jump=1`: the live list scrolled up.
     - `menu=marks`.
     - `src=call`: call variant.
     - `view=text`: Full text view.
   - **Switch:** `role=switch` "Live transcript · on/off" next to Record (idle) and in each recorder's top row (recording). Grey track, solid primary when on. All instances stay in sync and the choice is remembered. Hint: "Live transcript shows text a few seconds behind the speakers; the final transcript replaces it when you stop." Unavailable: the switch is disabled, labelled "· paused", with an amber reason: "Live is paused while another job transcribes; recording continues." (offline variant too).
   - **Live panel** (`state=recording&live=on`): header "● Live · ~4 s behind · Arabic (auto-detected) · SAMPLE · ⚑ N marks". The list is `role=log`, `dir=rtl`, newest at the bottom, auto-scrolls, max 380 px (50vh on phone). "↓ Jump to latest" appears when scrolled up. Rows: timestamp chip, You/Others chip on calls, text with `dir=auto`. The in-progress line is italic, faint, "… listening". 19 lines of mixed Arabic/English sample text.
   - **Mark:** an amber-outlined "⚑ Mark [M] (count)" button in both recorders and the global bar; the M shortcut works outside inputs. A mark row reads "⚑ Marked 12:34" with an inline note field (Enter saves, Esc skips).
   - **Global bar** (other pages while recording): ● Recording 12:41 · You/Others meters · latest live line (truncated, live only) · Mark · Stop & transcribe · Go to recorder. On phone: Mark + Stop, with the live line on a second row.
   - **Finalizing** (`state=finalizing`): "Finalizing full-quality transcript… 62% · ~20 s left · marks are kept", with the live draft dimmed underneath ("Live draft · will be replaced").
   - **Done:** marks appear as amber rows in Timestamps and as "⚑ mm:ss" chips in Full text. The VIEW group gets "⚑ Marks (3) ▾", a jump list plus "Show only marked moments".
   - **Settings (System):** "Live transcript by default: On | Off" and "Live latency: Faster (~3 s) | Balanced (~5 s) | Accurate (~8 s)", with the note "the model stays loaded while recording".
   - Live text, marks and speakers are sample data.

26. **More accurate local model** (P3.7, decision 24, `c=26`).
   - c=26 implies c=23 and its real-app look. Flags: `lv3=installed`, `dl=running`, `nolms=1`, `setup=missing`, `page=compare` (`only=diff`), `menu=compare`.
   - **System → Worker → Models:**
     - Rows: `whisper-large-v3-turbo` · Turbo · 1.6 GB · fast ~35–45× · ● installed · "Used for Live". `whisper-large-v3` · Large-v3 · 3.1 GB · more accurate, slower ~10–15× · Download / installed / "41% · 1.3 / 3.1 GB · 2 min left" + Cancel.
     - Radio "Default for final transcripts: Turbo / Large-v3": Large-v3 is disabled with "download Large-v3 first" until installed.
     - Note: "Live transcription always uses Turbo for the shortest delay."
     - Folder line: "Saved to ~/.lmstudio/models/mlx-community/", or "App models folder: ~/Library/Application Support/Whisper ASR/models".
   - **Transcribe header:** a Model select after Worker: Default · Turbo / Turbo (fast) / Large-v3 (more accurate). Large-v3 is disabled with "· not downloaded" until installed. The job meta ends "· turbo" or "· large-v3".
   - **Compare:** "Compare models ▾" in the VIEW group links to `page=compare`.
     - Header: recording name, SAMPLE tag, "Keep Turbo transcript" (secondary) / "Use Large-v3 transcript" (primary).
     - Summary strip: 12% of words differ · names 'Rania' vs 'Rhanya' · speed 38× vs 12× · time 41 s vs 2 min 10 s.
     - Switch: All lines / Only differences.
     - Table: Time | Turbo | Large-v3 with word-level LCS diff (Turbo-only words red-tinted and struck through, Large-v3-only words green-tinted); identical rows are muted. On phone each row stacks Turbo over Large-v3 with labels.
   - **Setup missing:** a "Worker not set up on this Mac" banner (Transcribe + System) with steps ✓ Install Docker Desktop · 2 `make setup-worker` (one-time, ~2 min…) · 3 `make up`, and Copy command. Top pill and Status tile read "Setup needed"; memory shows 0; the This Mac worker row reads "not set up · run make setup-worker"; selects are disabled.
   - **Model missing** (`model=missing` with c=26): the banner lists both models (Turbo "recommended" for Live, Large-v3 optional) with "Download Turbo" (primary) and "Download Large-v3".
   - Not drawn: changes 23a/25 (recorder options), which exist only as inject scripts in `changes/`.

27. **This machine + mic picker** (decisions 29–30, `c=27`).
   - c=27 implies 26 → 23 and redraws the recorder in the shipped change-25 layout: actions row "Choose file · ● Record / ● Record call", plus an options panel with labelled rows.
   - Flags: `hm=ready|missing|setting|apponly|linux`, `confirm=1`, `menu=mic`, `mic=airpods`, `quiet=1`, `nomic=1` (`show=1`).
   - **This machine** card (top of System, "detected by the host helper"):
     - Chips: System (macOS · Apple M5 Max · 36 GB), LM Studio found ✓, Models Turbo ✓ · Large-v3 ✓, Worker state.
     - States:
       - ready: "This Mac · ready · default", plus a danger "Remove worker from this machine" with an inline confirm (env ~1.2 GB; models, recordings and jobs stay).
       - missing: primary "Set up this Mac as a worker" + "~2 min · installs a small Python environment in the app folder only".
       - setting: progress bar + steps Checking Python ✓ · Creating environment… · Installing mlx-whisper · Starting worker, with Cancel.
       - apponly: "App-only mode · this Mac isn't transcribing" + "Use this Mac as a worker too".
       - linux: Linux · NVIDIA RTX 4070 · Docker GPU ✓ + "Start GPU worker (Docker, CUDA)".
   - **Microphone row** (first in the options panel): a button-select "🎙 MacBook Pro Microphone (default) ▾". It opens a listbox (AirPods Pro, USB Headset) with ✓ and a small live level per device, and the footer "Matches your system input by default · remembered". The choice is stored in localStorage, and the name shows next to You (call recorder) and in the mic recorder header.
   - **Quiet mic** (`state=recording&src=call&quiet=1`): the You track goes flat, reads "−58 dB · very quiet" and gets an amber border. Under it: "Your microphone is very quiet — is the right mic selected?" + "Change microphone", which opens the same picker. The global bar gets an amber "Mic very quiet · Change" chip.
   - **No speech on mic** (`nomic=1`, 2-channel done job): the meta ends "· No speech detected on your mic" (amber). Timestamps start with a dashed row "[You] No speech detected on your mic · Hidden lines: 22 (show)"; show reveals the dimmed hidden You lines tagged "hidden · filler / silence / stretched" (owner, 2 Nov: every transcript has the toolbar's `Hidden lines: N (show)`, which shows hidden lines of any speaker). Full text starts with the same notice, followed by the Others paragraph.

## States & copy

- Status badges: `done` (primary-soft), `running` (amber), queue position (neutral), `ok` and `failed · unsupported codec` (green / red, always with text, never color alone).
- Disabled export buttons in running and empty states (baseline) use 50 % opacity.
- Long content: file names ellipsize in the log and queue, and wrap in History up to 360 px. Segment lists scroll inside the card. Code blocks scroll horizontally.

## Accessibility

Real headings (h1 page, h2 per card). Visible 2 px focus ring. Segmented controls use `aria-pressed`, tabs use `role=tab` with `aria-selected`, the progress bar uses `role=progressbar`, and the scrubber uses `role=slider`. Timestamp chips are labelled "Play from 00:04". Transcript text is `lang="ar"` + `dir="auto"`; Arabic inside JSON is wrapped in `<bdi>`. Touch targets are ≥ 30 px on desktop and 40–44 px on phone.

## Implementation checklist (frontend)

- Reuse: card, `.ch` header, `.btn` (default / primary / sm / ghost), `.pill`, `.badge`, `.micro`, `.sample`, `.seg`, `.field`.
- New: `SegmentList`, `AudioPlayerBar`, `Recorder` (MediaRecorder + AnalyserNode for level), `JobProgress` + `QueueList`, `RequestLogRow`, `EmptyJob`, History table with filters, System key–value list, API docs tabs.
- Backend asks: segment timestamps in the job result, a progress event (percent + audio position), a queue list, a metrics series for the chart, container stats.
- Tests: a 390 px viewport has no horizontal scroll (`?debug=1` → `sw=390`); at 2560×1440 nothing is clipped; RTL chips align to the line start; keyboard seek through chips; contrast checks on both themes.

## #95 iPhone share (share sheet → transcription job) — proposed 15 Dec
**Goal:** from the iPhone share sheet (Voice Memos, Files, Photos video) send a file straight to `POST /api/jobs` as a normal upload job. Route (architect): an iCloud Shortcut "Send to Whisper" + a new upload-only API key (scope `upload`: only `POST /api/jobs`). Prototype `changes/95-iphone-share.js`, phone sheet `mockups/95-iphone-share-flow.html`, captures `tools/p95-review.cjs` → `review-out/p95-iphone-share/`, board `review-out/95-iphone-share-board.html`.

**95-1 Setup (System → Storage & access → API keys).** Header buttons: Pair Whisper Dictate · **iPhone share** (new `i-phone` icon) · Create key; on phones they wrap right-aligned. The button opens an inline `.akp` panel "Send from iPhone" (one panel at a time with Pair / Create, like today), header right = Close (Done after the code is copied). Desktop-only line: "Do these steps on the iPhone, in Safari, at `<app_url>`." Steps (`ol`, each a box: number, title, one sub line, its button at the right; on ≤760 px the button goes full width under the text, 44 px):
1. *Trust this machine's certificate* — "Install it in Settings, then turn it on in General → About → Certificate Trust Settings." [Download certificate]. Plain http: replaced by the amber line "No certificate — plain http · Your recordings travel unencrypted on this network. Run `make tls` for HTTPS." (no button).
2. *Copy the setup code* — "Makes an upload-only key named “iPhone share”." [Copy setup code] (primary). Click = create key (`scopes:["upload"]`, name "iPhone share", "iPhone share 2"… if taken) + copy `app_url|key`; then ✓, "Copied. Shown once — the shortcut keeps it.", the code in `.ak-secret`, button "Copy again"; step 3's button becomes primary.
3. *Add the shortcut* — "When it asks for **Setup code**, paste." [Add the shortcut ↗] (iCloud link, new tab).
4. *Share a file* — "In Voice Memos, Files or Photos: Share → **Send to Whisper**. It shows up in History."
Refusals reuse PairPanel's: loopback ("Open this page by its network address first"), full (`too_many_keys`), other errors (Try again). The key row: phone glyph, "iPhone share", masked prefix, chip **Upload only**, usage line + "made 15 Dec", Edit (name only) + Revoke, **no Rotate** (a rotated key never reaches the shortcut — set up again instead, same as paired rows). Revoke confirm: "Revoke 'iPhone share'? The shortcut stops sending at once; set it up again to undo." No "Show code again": keys are shown once (see open question 1).

**95-2 Phone (shortcut behaviour, docs).** Import question "Setup code" (one). Share action name "Send to Whisper". Success notification "Sent: <file name>" + "It's in History on the console." Failure "Not sent: <file name>" + "No answer from <address>. Same Wi-Fi?" (no response) or "Not sent: the key was revoked" + "Set up iPhone share again in the console." (401). Nothing queued on the phone. The job is an ordinary `source=upload` job named after the file.

**95-3 dropped:** showing "from iPhone" in History needs a new job field (jobs don't store the key that made them) — out of scope for "no new backend source".

**Accessibility:** steps are a real `ol` with `aria-label="Setup steps"`; numbers `aria-hidden` (order comes from the list); the panel is a `role=group` labelled by its title; focus moves to the panel on open and back to the iPhone share button on Close/Done; the copied state is announced through the panel's polite live region ("Setup code copied"); the setup code has `aria-label="Setup code"`. Contrast (measured, light / dark): titles 18.08 / 15.26, sub 17.22 / 12.89, numbers 16.27 / 14.35, amber line 5.43 / 10.74, primary button 5.17 / 7.84, Upload only chip 4.68 / 6.57, usage 4.97 / 7.93. No horizontal scroll at 390 px.

**Implementation checklist (frontend):** reuse `ApiKeys.tsx` header + `.akp` styles + `CopyButton` + KeyRow (add `upload` to `SCOPE_LABEL` = "Upload only"; hide Rotate when scopes == ["upload"]; Edit hides the scope picker for it); new `IphonePanel.tsx` beside `PairPanel.tsx`; one symbol `i-phone` in `Icons.tsx`; CSS `.p95-*` → `.akq-*` (~20 lines, values as in the prototype). Backend asks (architect): scope `upload`, `app_url` for the code (same source as pairing), a certificate download for iOS (see risk below), the iCloud shortcut link in config. Tests: create→copy writes one key with only `upload`; a second setup makes "iPhone share 2"; Rotate absent; plain-http variant; loopback refusal; 390 px no scroll; focus return.
