# #69 — Live screen updates: the "Changed elsewhere" note and the live/offline indicator (design spec, 8 Nov)

Status: **proposed**. Owner decisions in `decisions.md` #69 win over this spec. Design only: nothing in `web/` is changed.

- Prototype: `changes/69-live-updates.js` (static DOM edits injected into the built pages; states listed in its header)
- Captures: `review-out/p69-live-updates/<change>-<slug>-<desktop|phone>-<light|dark>.png`, made by
  `tools/run.sh p69-review.cjs` (helpers in `tools/p69-lib.cjs`). **Fake data only:** only the built bundle is loaded
  from :8010; every `/api/*` answer is a [sample] fixture, non-GETs are aborted, `/api/providers/*` is stubbed and
  `/api/events` is held open. The live app's data is never read. Desktop 2560×1440 and phone 390×844 at 2×; sheets
  are 5120 px (desktop) and 1600/2400 px (phone).

## Purpose

With #69 the console updates by itself (one `change` event per topic, each card refetches). Two things become visible:

1. **69a.** You are editing a form and the same data changes somewhere else (another tab, another device, the Mac). Your
   edits stay. A quiet note tells you, and **Reload** shows the new values and drops your edits.
2. **69b.** The page now depends on the live connection. An always-visible indicator (the owner's choice) says whether
   the page is live, reconnecting, offline or signed out.

Who: the owner, on any page (69b) and on System forms (69a). At a glance: "is what I see current?" and "did someone
else just change what I'm editing?"

## 69a — "Changed elsewhere · Reload"

**When it shows.** The card's topic changes while its form is **dirty** (your edits not saved yet). A clean form just
takes the new values silently, with no note (owner: no highlight). It goes away after Save, Reload or Cancel.

**Where.** Inside the form, directly under the card header (`.ch`) on a card. In an inline edit form (`.wform`, e.g.
Workers → Edit) it's the first row of the form, full width. Never a toast and never a page banner.

**Look.** One line on `--primary-soft` with a `--primary-soft-border` border, `--r-ctl` radius, 12 px text in `--text-2`,
an info icon in `--primary`, the bold lead **Changed elsewhere**, and `Reload` as a `btn sm` (secondary) on the right.
Save stays the card's only primary button. Padding is 6/6/6/10 px and the margin inside the card is 10 px 13 px 4 px.
Phone: the text wraps and Reload goes on its own line under the text, indented to the text, at 44 px tall.

**Copy.**

| State | Text | Button |
|---|---|---|
| Changed elsewhere (no overlap with your edits) | **Changed elsewhere** · Documents and Quiet speech have new values. Your edits are kept. | Reload |
| Overlap: you also edited one of them | **Changed elsewhere** · Audio, Documents and Quiet speech have new values. Save keeps your Audio; Reload shows theirs. The row also gets a chip `Elsewhere: 30 days`. | Reload |
| Worker form | **Changed elsewhere** · URL has a new value. Your edits are kept. | Reload |
| Removed elsewhere (amber, warn icon) | **Removed elsewhere** · This worker was removed, so it can't be saved. Save is disabled. | Close |
| After Reload | No note. The header shows `Reloaded · new values shown` (the existing `.smsg ok`, which clears like "Saved"). | — |
| Many fields (4+) | **Changed elsewhere** · 5 settings have new values. Your edits are kept. | Reload |

- Field names come from a client-side diff: the card refetches its topic and compares the fresh values with the snapshot
  the form started from. The event carries no data, so this needs no backend work.
- **Save sends only the fields you changed** (SettingsCard already builds the patch that way). Settings changed
  elsewhere that you didn't touch survive your Save.
- A second change while the note is up updates the text and is not announced again.

**Accessibility.** `role="status"` (polite) on the note, so focus never moves. Reload is a real `<button>` with
`aria-label="Reload settings — shows the new values and discards your edits"`. Colour is not the signal: the note has
the words, the icon and the border. Contrast: `--text-2` on `--primary-soft` is far above AA in both themes; the
`Elsewhere:` chip is `--primary` on `--primary-soft` (4.8:1 light).

## 69b — the live/offline indicator

**States** (from `store.live` + `authRequired`; no new data):

| State | Chip (word always shown) | Dot | Click / tap → details |
|---|---|---|---|
| Live (`open`) | `Live`, muted text, surface + border | filled `--green` | "Live updates on · This page updates by itself when something changes — here, in another tab, on another device or on the Mac." |
| Reconnecting (first ~30 s after a drop) | `Reconnecting…`, `--amber` text + border | amber ring, spinning (still with reduced motion) | "Lost the connection at 14:05. Trying again in 8 s…" + **Retry now** |
| Offline (still down after ~30 s; retries go on every 15 s) | `Offline`, `--red` on `--red-soft` | hollow red ring | "Offline since 14:05 · this page isn't updating and may be out of date." + **Retry now** |
| Signed out (`authRequired`) | `Signed out`, neutral | hollow grey ring | "A password was set or changed on another device. Reload to sign in." + **Reload** (the existing AuthBanner shows as well) |

- There is a **3 s grace** before Reconnecting shows, so a blip doesn't flash. The plan's 1–2 s worker events are unaffected.
- **The Healthy pill while not live:** on desktop it turns neutral grey with `· last known` (no opacity, so it stays AA).
  On a phone it's hidden and the chip takes its place. This is also what keeps the longest case (Worker offline +
  Reconnecting…) inside 390 px; without it the bar overflowed by 24 px.
- The chip is a `<button aria-expanded>` that opens a small popover (`role="dialog"`, Esc closes it, focus returns to the
  chip). Tooltips don't exist on touch, so the details sit behind the button. The word is in a `role="status"
  aria-live="polite"` span, announced on state changes only, never on each retry.
- Size: 24 px tall on desktop, 28 px on phone, with the hit area padded to 44 px (`::after`). On a phone the popover is
  pinned 12 px from both screen edges.

**Placement options** (sheet `69b1`):

| | A · top bar, left of Healthy (**recommended**) | B · sidebar Endpoint box | C · joined to the Healthy pill |
|---|---|---|---|
| Desktop | chip between the model pill and Healthy | a line `● Live · updates on` under the endpoint URL | `● Live │ ● Healthy`, one pill |
| Phone (390) | the same chip (fits, verified incl. the longest state) | the sidebar is hidden, so it falls back to A's chip: two homes | the same joined pill, which gets wide when not live |
| Seen at a glance | yes, every page, same spot | no, bottom-left corner, easy to miss when offline | yes |
| Meaning | its own thing, next to the health it qualifies | reads like an endpoint detail | mixes two meanings (browser ↔ app vs app ↔ worker) in one control |

**Recommendation: A.** It's always visible in the same place at every width, it's its own control with its own details,
and it sits next to the Healthy pill it qualifies. B hides it where the owner rarely looks and still needs A on phones.
C blurs "the page is live" with "the worker is healthy".

## States covered by the captures

| Sheet | Panels |
|---|---|
| `69a1-settings-note` | CURRENT dirty Settings (Audio 14, Accurate) ↔ NEW with the note |
| `69a2-worker-note` | CURRENT Workers → Edit with a URL edit ↔ NEW with the note |
| `69a3-note-states` | overlap + `Elsewhere: 30 days` chip · after Reload · removed elsewhere (Save off, Close) |
| `69b1-dot-placement` | CURRENT · A · B · C, all live (desktop: Endpoint box + right of the top bar) |
| `69b2-dot-states` | A: live · reconnecting · offline · signed out · offline popover · longest (Worker offline + Reconnecting…) |

Not drawn (same pattern): the note on other cards (Providers, Text model, Dictionary, listener form), the "5 settings
have new values" wording, and loading (the chip shows `Connecting…`, neutral, before the first open).

## Implementation checklist (frontend, after approval)

- `components/ChangedElsewhere.tsx`: `{ fields: string[]; overlap?: string[]; removed?: boolean; onReload; onClose? }` →
  the `.chg` note. CSS from the prototype's `.p69-chg` block (rename the classes; tokens only).
- A hook `useEditBase(topicValue, dirty)`: keeps the snapshot the form started from; when the topic refetches while
  dirty, returns `{ changedFields, overlap }` and does **not** reset the draft; Reload = reset the draft to the fresh
  value and set `msg = "Reloaded · new values shown"`.
- Wire it into SettingsCard (labels from `RET_ROWS` + row labels), WorkerForm (Name/Kind/URL/Token/Model), then the other
  forms the plan lists. Removed elsewhere: the topic list no longer has the id → disable Save, show Close.
- `components/LiveChip.tsx` in `TopBar` before `<HealthPill/>`, reading `live`/`authRequired` plus a new `liveSince` and
  `nextRetryAt` in the store. Add a `retryNow()` export (clears the backoff timer, calls `connect()`). 3 s grace and 30 s
  reconnecting → offline in the component.
- HealthPill: when `live !== "open"`, add class `stale` + `· last known` (desktop); on phone hide it.
- Tests: the note appears only when dirty; edits survive a refetch; Reload resets; the overlap chip; Save sends only
  your fields; removed → Save disabled. The chip for each state; the grace period (fake timers); Retry now calls connect;
  popover Esc/focus return; no overflow at 390 with Worker offline + Reconnecting…; axe/contrast in both themes.
