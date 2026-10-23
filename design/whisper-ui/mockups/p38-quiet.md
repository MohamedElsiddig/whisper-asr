# #34 Quiet speech boost — spec (proposed, awaiting owner)

P3.8 · **S2**. Design only; no production file was touched (`web/`, `app/`, `worker/` untouched, containers not
restarted). Owner decisions live in `../decisions.md`; the owner's answers override this spec.

| | |
|---|---|
| Sheet | `p38-quiet.html` (light/dark toggle; `?theme=dark` pins it) |
| Prototype | `../changes/34-quiet-boost.js` (injected into the real console, `window.__Q`) |
| Captures | `../review-out/p38-quiet/` (2560×1440 and 390×844, 2×, light + dark) |
| Tools | `../tools/quiet-review.cjs` (CURRENT/NEW, crops, placements, states, hint), `../tools/quiet-sheet.cjs` |

**The job card in every image is sample data** (“Weekly sync.m4a”): the app currently has no jobs, and no
real recording was transcribed for this review (meeting content must not land in the repo). The markup is the shipped
`JobCard` markup and the page, tokens and styles are the real ones.

---

## 1 · What this is

Whisper loses words on quiet or whispered speech. Before transcribing, the app decodes the audio, measures it per
lane, and — when the speech is quiet **and** the background is clean — applies **one uniform gain** to the whole
recording. Noisy recordings are left alone. It runs on final jobs and on Live (measured once after ~5 s, locked for
the session).

Who uses it: the owner, mostly on the laptop, sometimes on the phone. What they need at a glance is **“did the app
change my audio, and why?”** — not a new page. So the feature is three small pieces in places that already exist:

1. **Settings row** — `System → Storage & access → Settings`, under *Filter Whisper filler lines*.
2. **Job chip** — one line on a finished job's card saying what happened.
3. **Recorder hint** — one dismissible line in the recorder card after a quiet recording; plus a Live chip in the
   recorder bar while recording.

## 2 · Settings row

| | |
|---|---|
| Position | after `Filter Whisper filler lines`, before `Live transcript by default` |
| Label | `Quiet speech` (`dt`, `id="set-quiet-l"`) |
| Control | `.seg.sm` — `Auto` · `Off` · `Always`, `role=group aria-labelledby="set-quiet-l"`, default **Auto** |
| Hint | one `.sub` line, changes with the mode (§5) |
| Disclosure | text button `How this works` + chevron, `aria-expanded`, right-aligned on desktop, left on phone |
| Panel | `.qdoc`, `grid-column: 1 / -1`, `--inset`, four read-only numbers + one sentence |
| Save | through the existing form (`patch` + `SaveButton`); the row is inside the save form, so a mode change marks the form dirty — it does not save on click |

Measured: row **52 px** at 2560 (the filler row above it is 55 px), **139 px** at 390. Segmented control 169 px /
buttons 25 px at 2560; 330 px / buttons 40 px at 390. Panel 115 px / 196 px. Page scroll width unchanged (2560 / 390).

```
Quiet speech   [ Auto | Off | Always ]   Measures each recording and boosts quiet speech only   How this works ⌄
                                          when the background is clean.
```

Why not the numbers in the row: four numbers and a caveat sentence turn a 52 px row into a paragraph. The mode is
the only thing that changes behaviour; the numbers explain, so they live behind the disclosure.

## 3 · Job chip

| | |
|---|---|
| Where | `JobHeader` — a new `.qline` **sibling of `.fname`**, `flex: 0 0 100%; order: 10`, header gets `.q2` (`flex-wrap: wrap`) |
| Alignment | 34 px indent so the chip sits under the filename, not under the file icon |
| Size | 19 px tall, 11 px/600 text, `--r-chip` radius, 146–277 px wide depending on the state |
| Header cost | 50 → **69 px** at 2560; 56 → **85 px** at 390 |
| Truncation | none — it is its own flex row, so the phone never clips it |
| Detail | `title` with the measured numbers (`Speech −31 dBFS → −19 dBFS · background 18 dB quieter · peak −2.1 dBFS`) plus an `sr`-only copy for screen readers |
| When | only on a finished job with a measurement; never on running / queued / failed / cancelled / old jobs |

Why not inline at the end of the meta line: that line is `nowrap + ellipsis` and **already truncates on a phone**
(`✓ Done · 26:14.7 · Ara…`), so the chip would be the first thing clipped. Why not a stats cell: the stats strip is
data, it cannot say *why* nothing happened, and it forces a 6th column (`34d`).

## 4 · Recorder hint

| | |
|---|---|
| Where | footer of the **New transcription** card, after the drop zone |
| When | after a stop where the recorder saw a quiet level; once per quiet recording |
| Style | one line, no background, no border, 12.5 px `--text-2`, 13 px amber icon, dismiss `×` at the right |
| Dismiss | hides it for the session; the next quiet recording shows it again |
| Off mode | same line + `Turn it on` (opens `System → Storage & access`) |
| Live | `.recq` chip in `.rec-bot` once the gain is locked (see §5); nothing when the level is fine or boost is off |

It lives *inside* the card because that is the recording it is about (and because a line injected beside the
React-managed cards does not keep its place across re-renders).

## 5 · States

| State | Settings row | Job chip | Recorder |
|---|---|---|---|
| Auto · no change | Auto | `Loud enough · no boost` (neutral) | nothing |
| Auto · boosted | Auto | `Quiet speech boosted +12 dB` (green) | hint after stop |
| Auto · refused (quiet + noisy) | Auto | `Noisy background · not boosted` (amber) | nothing (the mic was fine) |
| Off | Off | `Quiet speech · boost off` (neutral) | hint + `Turn it on` |
| Always · boosted despite noise | Always | `Quiet speech boosted +9 dB · noisy background` (green) | hint after stop |
| Boosted but peak-limited | — | `Quiet speech boosted +6 dB · peak limit` (green) | same wording |
| Live · boosted | Auto/Always | the job it produces, same chip | `Quiet boost +12 dB` after 5 s |
| Live · refused | Auto | the job it produces | `Quiet boost skipped · noisy` (amber) |
| Running / queued / failed / cancelled | — | **no chip** | — |
| No measurement (old job) | — | **no chip** | — |
| Settings loading | row absent until settings arrive (as today) | — | — |
| Settings save error | existing `.smsg.err` in the card header; control keeps the saved value | — | — |

## 6 · Copy (exact)

| Where | Text |
|---|---|
| Settings label | `Quiet speech` |
| Control | `Auto` · `Off` · `Always` |
| Hint · Auto | `Measures each recording and boosts quiet speech only when the background is clean.` |
| Hint · Off | `No boost — audio is transcribed exactly as recorded.` |
| Hint · Always | `Boosts quiet speech even when the background is noisy (the noise gets louder too).` |
| Disclosure button | `How this works` |
| Disclosure numbers | `Boost up to +18 dB` · `Target level −20 dBFS` · `Quiet below −38 dBFS` · `Background 12 dB quieter` |
| Disclosure note | `One gain for the whole recording, never per word. The loudest peak is kept under −1 dBFS, so nothing clips. Noisy recordings are left alone — boosting the hiss would make the transcript worse. Live measures once, after 5 s, and keeps that gain for the session.` |
| Chip · boosted | `Quiet speech boosted +12 dB` |
| Chip · loud enough | `Loud enough · no boost` |
| Chip · refused | `Noisy background · not boosted` |
| Chip · off | `Quiet speech · boost off` |
| Chip · always | `Quiet speech boosted +9 dB · noisy background` |
| Chip · peak | `Quiet speech boosted +6 dB · peak limit` |
| Chip tooltip | `Speech −31 dBFS → −19 dBFS · background 18 dB quieter · peak −2.1 dBFS` |
| Hint · on | `That recording was quiet — it will be boosted before transcription.` |
| Hint · off | `That recording was quiet — quiet speech boost is off, so it is transcribed as recorded.` + `Turn it on` |
| Dismiss | icon `×`, SR label `Dismiss` |
| Live chip | `Quiet boost +12 dB` · `Quiet boost skipped · noisy` |

## 7 · Rules

1. **One gain, one decision.** Speech RMS < −38 dBFS **and** SNR ≥ 12 dB → one gain to −20 dBFS, capped at +18 dB,
   reduced so the peak stays ≤ −1 dBFS. Never per segment, never per word.
2. **Never silent.** Every finished job carries exactly one chip, or none if nothing was measured.
3. **Noisy is a refusal, not a failure.** The job still transcribes; the chip says why the audio was left alone.
4. **Live locks early.** Measure after ~5 s, show the chip once, keep the gain for the session (changing it mid
   sentence pumps the level).
5. **Jobs record it.** `quiet_gain_db`, `quiet_rms_before`, `quiet_rms_after`, `quiet_snr_db`, `quiet_reason`
   (`boosted` · `loud_enough` · `noisy` · `off` · `peak_limited`). The chip renders the reason — never a guess.
6. **Settings** `quiet_boost` = `"auto" | "off" | "always"`, default `auto`. Target level / max gain are constants in
   S2, not settings.
7. **Existing thresholds stay.** The mic gate and filler rules (decision 21) are unchanged.

## 8 · Numbers and contrast

- Settings row 52 px (2560) / 139 px (390) · segmented 169 / 330 px · panel 115 / 196 px.
- Job header 50 → 69 px (2560), 56 → 85 px (390) · chip 19 px tall, 146–277 px wide.
- No horizontal scroll at 390 (`scrollWidth = 390`).
- **Chip ink fix:** `--green` (#12855b) on `--green-soft` is only **4.18:1** in light (11 px text needs 4.5), so the
  chip uses a new `--green-ink` (#0b7a53 → **4.83:1**; dark `#34d399` → 8.28:1). The neutral chip uses `--faint`
  (4.86 / 5.58) instead of `--muted` (4.48 — fails). Amber chip 5.20 / 9.50. Settings hint 4.97 / 7.93.
  Hint line text 16.07 / 13.61. This is the same class of defect as #33b; it is fixed here, in the tokens, not with
  a one-off hex value in the chip.
- Targets: mode buttons 25 px desktop / 40 px phone · `How this works` 25 px · dismiss 26 / 40 px.

## 9 · Accessibility

- The mode control is a `role=group` of `aria-pressed` buttons (the shipped `.seg` pattern), labelled by the row's
  `dt`; the hint is referenced with `aria-describedby`.
- `How this works` is a real button with `aria-expanded` + `aria-controls`; the panel is plain text, no focus trap.
- The chip is text, never colour-only: the words say what happened; colour reinforces. The chip carries an
  `sr`-only detail sentence so the numbers are not mouse-only.
- The recorder hint is `role="status"` (announced once), and `Dismiss` is a labelled icon button.
- The Live chip updates once per session, not per frame.
- Contrast in both themes per §8; focus ring unchanged (2 px primary, offset 2).

## 10 · Frontend checklist (after approval)

1. `styles.css` — add `--green-ink` (light `#0b7a53`, dark `#34d399`) next to `--green`; add `.qchip`, `.qline`,
   `.ch.jh.q2`, `.qwhy`, `.qdoc`, `.qhint`, `.recq` and the ≤720 px rules from `changes/34-quiet-boost.js`; drop the
   demo hooks.
2. `pages/System.tsx` — the `Quiet speech` `dt`/`dd` after the filler row (segmented + hint + disclosure + `.qdoc`),
   wired through the existing `patch`/`commit` and `dirty` logic; buttons `type="button"`.
3. `components/JobCard.tsx` — `JobHeader` renders `.qline` as a sibling of `.fname` when `job.quiet_reason` exists
   and adds `q2` to the header; the chip is a `span` with `title` + `sr` detail.
4. `components/Recorder.tsx` — the `.qhint` footer line (state from the recorder, dismiss for the session,
   `Turn it on` → System) and the `.recq` Live chip once the gain is locked.
5. `api/types.ts` / `api/client.ts` — `quiet_*` on `Job`, `quiet_boost` on `Settings`.
6. Tests: one chip per reason + none + peak-limited; header grows but the meta line stays single-line; no horizontal
   scroll at 390; mode change marks the form dirty and saves `quiet_boost`; disclosure keyboard + `aria-expanded`;
   hint appears once and dismisses; Live chip appears only after the gain is locked.
7. QA: 2560×1440, 1280×800, 390×844, light + dark, with one real quiet recording and one real noisy recording before
   the owner tests.

## 11 · Open questions

1. **`Loud enough · no boost` on every normal job** — always (as drawn) or only when something happened? Recommendation:
   always, so the line is predictable and teaches the feature.
2. **Placement** — own line under the meta (B, recommended), inline (A), or a stats cell (C)?
3. **Numbers** — confirm −38 / −20 / +18 dB / 12 dB SNR / −1 dBFS peak, or keep only the plan's 12 dB SNR and 18 dB max?
4. **Chip detail** — tooltip + SR text enough, or should the chip be clickable and expand the numbers?
5. **Recorder hint** — dismiss for the session (drawn) or “don’t show again” per browser?
6. **Off wording** — `Quiet speech · boost off` (drawn) or plain `Boost off`?

## 12 · Files

| File | What |
|---|---|
| `mockups/p38-quiet.html` | self-contained sheet: settings row (3 modes + disclosure), placement A/B/C, five chip states, 390 renderings, recorder hint, Live bar, copy, states, numbers, checklist, questions |
| `mockups/p38-quiet.md` | this spec |
| `changes/34-quiet-boost.js` | injected prototype (`window.__Q = { settings, sampleJob, hint, live }`) |
| `tools/quiet-review.cjs` | CURRENT vs NEW + crops + placements + states + hint + `measure.json` |
| `tools/quiet-sheet.cjs` | renders the sheet to PNG |
| `review-out/p38-quiet/34a-*` | System → Storage & access, CURRENT vs NEW, 2560 + 390, light + dark |
| `review-out/p38-quiet/34b-*` | the row and the open disclosure, 2× crops, desktop + phone, light + dark |
| `review-out/p38-quiet/34c-*` | finished job header + stats, CURRENT vs NEW (sample job), desktop + phone |
| `review-out/p38-quiet/34c-page-*` | the whole Transcribe page, CURRENT vs NEW |
| `review-out/p38-quiet/34d-*` | placement A / B / C, desktop and phone |
| `review-out/p38-quiet/34e-*` | all five chip states, desktop + phone, light + dark |
| `review-out/p38-quiet/34f-*` | recorder hint, CURRENT vs NEW + off variant, desktop + phone |
| `review-out/p38-quiet/sheet-{light,dark}.png` | the sheet |
| `review-out/p38-quiet/measure.json` | every number quoted above |
