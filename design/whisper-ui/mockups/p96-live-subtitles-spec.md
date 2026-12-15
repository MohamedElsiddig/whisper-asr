# #96 Live translation subtitles: spec (proposed, design only)

Numbered **#96**, because a parallel session already holds #95 (iPhone share: `changes/95-iphone-share.js`, `tools/p95-review.cjs`).

**Purpose.** While Live runs on non-English speech (e.g. Arabic, RTL), a muted English line appears under each finished
Live line so an English reader can follow along. The translation comes from the configured **Translate with** text
model (#94; LM Studio by default). It is a preview only, like the Live lines: it isn't saved with the job (owner decides, Q1).

**Who / at a glance.** The person recording, or a colleague who doesn't read Arabic. They need the English under the
line it belongs to. Everything else stays secondary: the translator's name, the lag, and the reason when it stops.

## Changes (each can be approved on its own)

| # | Change | Effort · impact |
|---|---|---|
| 96-1 | **Switch: "English subtitles"** (`role=switch`, On/Off, same `LiveSwitch` look). It shows only while Live is on. In the Options drawer it is one more `orow sub` after *Live model*, with the hint `An English line under each finished line · by LM Studio · not saved` (the source name comes from the Translate-with setting). While recording it sits in the recorder top row after *Live speed* (`.lspeed` group: `olab` + compact switch). The value is remembered in localStorage like `liveOn` (key `liveSubs`) and defaults to Off. | S · high |
| 96-2 | **Subtitle line**: `<p class="lsub" lang="en" dir="ltr">` inside the finished `li.lline`, in the text column, 13 px (14 px on phone, full row), `--muted`, `margin-top:-4px`. It sits on the **same edge as the line it translates** (right in an RTL list). There is none under the `… listening` line, and none under a line that is already English (Latin script, `textDir()==="ltr"`). It appears when the translation arrives and is never replaced later. | S · high |
| 96-3 | **States** in the Live panel. *Loading*: the first finished line gets `Loading translator…` (italic, muted; class `lsub pending`, not the global `.wait`, which is inline-flex and breaks the alignment) until the model answers. *Paused*: the existing `.lreason` amber strip under the Live header shows `Subtitles paused — <reason>` plus **Retry** (`btn sm`, right). The reasons are `LM Studio isn't running.`, `no text model chosen (System → Text & documents).` and `not enough GPU memory for the text model.`. Live and recording carry on. *Behind*: lines that wait are merged into one request, and their English goes under the **last** line of the group. With more than 6 waiting, the oldest get `not translated (behind)` (italic, muted). *English speech*: the Live header gets one more muted segment, `· English speech, no subtitles needed`, and no lines are added. | S · medium |

Recommended order: 96-2 → 96-1 → 96-3 (the line is the feature; the switch and states are small).

## Layout
- **Desktop.** List grid `62px | 1fr`. The subtitle takes the last column and lines up under the line's text. The `.ts` chip column stays empty beside it.
- **Phone (≤760 px).** The subtitle spans the full row (`grid-column:1/-1`), like the line text. The recorder top row already wraps `.rec-live` to full width, so the new `.lspeed` group wraps after *Live speed*. Overflow was measured at 0.
- The global recording bar (`LatestLiveLine`) stays unchanged: Arabic only, no subtitle there.

## Interactions
- The switch toggles at any time. Turning it Off hides the subtitles and stops new requests. Turning it On translates only lines that finish from then on (no backfill).
- Retry sends the oldest waiting group again and clears the strip on success. It doesn't retry by itself in a loop.
- Keyboard: the switch and Retry are ordinary buttons (Space/Enter), with the existing `.lswitch:focus-visible` ring.

## Accessibility
- `lang="en" dir="ltr"` on each subtitle, so screen readers switch voice and punctuation stays correct inside an RTL list.
- The list is `role=log aria-live=polite`, so a subtitle added to a line is announced once. This is acceptable: it is the content.
- The paused strip is `role=status`. Colour is never the only signal: the strip has text and an icon, and the waiting lines are italic text.
- Contrast and target sizes are measured in `review-out/p96-live-subtitles/checks.json` (see the report).

## Open questions (owner)
1. Save the English with the job, or keep it as a preview only (the plan says preview only)?
2. English edge in an RTL list: under the Arabic, same edge (drawn), or always left?
3. Merged groups: no marker (drawn), or a small `(2 lines)` after the English?
4. The switch is drawn in two places (Options + recorder row). Would the recorder row alone be enough?

## Files
- `changes/96-live-subtitles.js`: the prototype, injected for the captures. It holds the exact copy, CSS and DOM.
- `tools/p96-review.cjs`: the captures, from the VITE_MOCK preview with fed `[sample]` lines and a fake mic, read-only.
- `mockups/p96-live-subtitles.html`: self-contained (app CSS + card per state, light/dark toggle).
- `review-out/p96-live-subtitles/`: PNGs (2560×1440 + 390×844, 2×, light + dark), `checks.json`, `img/` JPEGs for the board.

## Build checklist (frontend)
- `Live.tsx`: add a `SubsSwitch` (copy `LiveSwitch`, label "English subtitles"). Render it in `LiveSpeedLabelled`'s sibling slot in `Recorder.tsx` and as an `orow sub` in `NewTranscription.tsx` after *Live model*.
- `RecorderContext.tsx`: add `subsOn` / `setSubsOn` (localStorage `liveSubs`, default Off).
- `liveSession.ts`: keep a translation map `start → en | "wait" | "behind"` and a paused reason. Batch finished non-Latin lines and give up on the oldest when more than 6 are waiting.
- `LiveRow`: `{sub && <p className="lsub" lang="en" dir="ltr">…</p>}`. Add CSS next to `.llist li.lline p` (the values above). `LiveReason` gets a sibling for the subtitle pause with Retry.
- Tests: no subtitle when the switch is off, under partial lines or under Latin lines; English under the last line of a merged group; the 7th waiting line marks the oldest "not translated (behind)"; each paused reason renders the strip and Retry; `lang`/`dir` attributes are set; the switch is hidden when Live is off.
