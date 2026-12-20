# #84 My notes drafted from what you said — spec (designer, 16 Nov)

Plan: `docs/plans/P9-AUTO-NOTES-PLAN.md` (+ "Owner answers", which win). Prototype `changes/84-auto-draft.js` (injected into the
live console), captures `review-out/p84/` (`tools/p84-review.cjs`, 2560×1440 + 390×844, 2×, light + dark). CURRENT is
the live app (empty notes are real); drafted / owner text, speaker numbers and % are **[sample]**. Model name = the live
text model setting. No new component: `.spstrip` (+ `.bad`), `.btn sm`, `.spin`, the notes editor, the Notes tile `.kv`
row with `Switch`. New CSS is only the `p84` modifier below.

## 84-1 Empty Your notes: "Draft from what I said"
One strip above the editor card (same width as the editor, max 1180 px), only when the note body is empty, the note is
not in Trash, and no draft is running for an append. Text left, its one action right (phone: the action wraps under).

| State (`note.owner_voice` / `note.draft.status`) | Icon | Text | Action |
|---|---|---|---|
| found, idle | spark (violet) | **You speak here as Speaker 2** (82 % match) — draft your notes and to-dos from your lines. *`<model>` · cloud: your lines leave this machine* (local: *`<model>` · local*) | **Draft from what I said** (`btn sm primary`, spark) |
| running | `.spin` (violet) | **Drafting from what you said…** part 1 of 2 · you can leave this page. *Typing here stops the draft.* | none (no cancel route) |
| failed | alert, `.spstrip.bad` | **Couldn't draft** — one line from `error` (e.g. "the answer repeated the transcript instead of drafting from it"; `cloud_off`/`no_text_model`/`busy` reuse `refusal()` texts) | Try again |
| `no_me` | people | **Your voice isn't marked yet** — nobody is set as This is me. *Fix: Speakers tab → ⋯ on your speaker → This is me.* | Open Speakers (`?tab=speakers`) |
| `not_diarized` | people | **Speakers aren't found in this recording**, so your lines can't be picked out. *Fix: Re-run ▾ → Find speakers.* | Find speakers (same call as JobCard's menu item; hidden when `canFind` is false) |
| `not_matched` | people | **No speaker here matched your voice** — closest Speaker 2 at 61 %, 65 % needed. *Fix: if that's you, Speakers tab → Speaker 2 → This is me.* | Open Speakers |
| `too_little` | people | **You said too little here to draft from** (under 200 characters). *Write your notes as usual.* | none |

Italic = `.muted`. Closest-speaker name/% in `not_matched` only if the API gives it (else drop that clause).
A successful draft fills the editor (SSE `notes`) and the strip becomes the 84-2 badge.

## 84-2 Drafted note
- Body (written by the server, rendered by the existing editor): `## What I said` + `- text [12:04]`, `## My to-dos` +
  `- [ ] text [12:04]` (AR: `## ما قلته`, `## مهامي`, note `dir` from `note.lang` as today). `[12:04]` stays plain text.
- **Full draft** (`ai_draft = true`): violet-tinted strip `.spstrip.p84.drafted`, spark icon:
  **Drafted from what you said** · not used by the AI summary until you edit it — [Undo]. Undo = `PATCH {body:"", base_updated_at}`
  → back to 84-1. The strip goes on the first owner edit (`ai_draft` → false). Strip text stays English/LTR in an Arabic note.
- **Append** (owner answer 2; `ai_draft` stays false): same strip: **3 to-dos added at the end** from what you said · `<model>` — [Undo].
  Undo = restore the version saved before the append (the forced version). Shown while the body is still the appended
  version (`note.updated_at === draft.finished_at`); gone after any edit. Count = `draft.counts.todos`.
- Checkboxes are the editor's existing checklist (tick = strike-through, saved like any edit = endorsement).

## 84-3 Settings → Storage & access → Notes
New row after "Note for each recording": **Draft my notes automatically** — `Switch` (on by default, saves on toggle like
the row above), sub: "After a recording, your notes and to-dos are drafted from your own lines — only when your voice is
matched (65 %+ or This is me). A note you already wrote in gets only the to-dos, at the end. A cloud text model is used
only while cloud is allowed." Tile summary (left list): `a note per recording · drafts on · Trash 30 d` (off: `drafts off`).
When "Note for each recording" is off, the row stays (drafts still apply to notes added by hand) — no disabling.

## CSS (the only new rules)
```css
.ne-wrap > .spstrip.p84 { max-width: 1180px; }
.spstrip.p84:not(.bad) > svg.i, .spstrip.p84 .spin { color: var(--violet); }
.spstrip.p84.drafted { background: color-mix(in srgb, var(--violet) 7%, var(--surface)); border-color: color-mix(in srgb, var(--violet) 30%, var(--border)); }
@media (max-width: 760px) { .spstrip.p84 { flex-wrap: wrap; align-items: flex-start; } .spstrip.p84 > span:not(.end):not(.spin) { flex: 1 1 0; min-width: 0; }
  .spstrip.p84 > svg.i, .spstrip.p84 > .spin { margin-top: 3px; } .spstrip.p84 .end { flex-basis: 100%; margin-left: 0; } .spstrip.p84 .btn { height: 40px; } }
```
(rename `p84` to a real class, e.g. `ne-ai`, when building.)

## Accessibility
Strip `role="status"` (failed: `role="alert"`); state never by colour alone (icon + bold lead words); buttons ≥ 32 px
desktop / 40 px phone (the editor's phone buttons are 40 px too); focus rings from `.btn`; Undo returns focus to the editor.

## Build checklist (F1, frontend-dev)
1. `api/types.ts`: `Note.ai_draft`, `Note.draft`, `Note.owner_voice`; `Settings.notes_auto_draft`; `api.draftNote(id)`.
2. `NoteEditor.tsx`: the strip (84-1 table) above `.ne`; the badge + Undo (84-2); reuse `refusal()` for failure text.
3. `NoteSummary.tsx`: inputs line says "from the transcript" while `ai_draft` (plan).
4. `StorageCards.tsx` `NotesCard`: second row + tile word.
5. Tests (vitest): each strip state renders its text/action; Draft click calls the route and shows running; Undo sends
   `body:""` (full) / restore (append); the switch saves `notes_auto_draft`; phone no overflow.
