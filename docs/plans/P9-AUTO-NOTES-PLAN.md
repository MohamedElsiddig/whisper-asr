# P9 follow-up — My notes drafted from what I said (architect, 16 Nov)

> **Purpose:** Plan for drafting personal notes from what you said in a meeting. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

Owner, 16 Nov: "my notes can also be auto generated based on the voice already saved from me" — all three options:
(1) **Draft from what I said** button on an empty My notes, (2) automatic draft after a recording when the owner's voice
is found, (3) **my to-dos** (what I said I'd do, "I'll send…" / "سأرسل…") as checkboxes. Not built; plan only.

## How "my voice" is known today (no new marker needed)
- `people.is_me` (one person at most; set by 78-2 **This is me** or People) + that person's voiceprints. A job speaker is
  the owner when `job_speakers.person_id` → `people.is_me=1` (match `auto` ≥ 65 % or `manual`).
- Calls: key `you` (the mic lane) is the owner even **without diarization** (`segments.speaker='you'`).
- So the owner's lines of a part = segments whose `speaker_key` maps to an is_me person or `you`, else (call, not
  diarized) `speaker='you'`. Nothing else qualifies (no "Maybe 61 %" guesses, #83 stays separate).
- Not found, with a reason: `no_me` (nobody is marked This is me) · `not_diarized` (mono recording, speakers not done) ·
  `not_matched` (diarized, no speaker is you) · `too_little` (< 200 chars of your lines).

## Design (one AI run gives options 1–3)
- **Run** = `NotesAi.start_draft(note_id, auto=False)`, a copy of `start_email`'s shape: `_refuse_model()` (cloud only while
  "cloud allowed" is on, as A87), shared `MAX_RUNS` / `_tasks` (key `draft:<id>`), `begin_run/end_run(task="notes-draft")`,
  `summ._frame("TRANSCRIPT", …)` random-tag frames, `thinking_task("summaries")`, model-switch check, `_fail_code`.
- **Input**: only your lines, each with the one line before it as context (`> Speaker 2: …` / `Me: …`), part-labelled
  like the summary (`P2 12:04`). Windows of `WINDOW_CHARS`, one call each, results concatenated (no reduce), ≤ 6 windows
  (`shortcut:` later windows dropped + flag `truncated`).
- **Output** JSON `{notes:[{text, ref}], todos:[{text, ref}]}`. Checks reuse `_resolve` + `_OPEN` + `arabic_share`:
  an item is kept only if its `ref` lands within `NEAR_SEC` of **one of your lines** (else dropped, flag `cite_dropped`);
  echo / wrong language refuses the run (`bad_draft`); numbers not in the input → `numbers_unchecked`. Nothing kept → `nothing_said`.
- **Written into My notes** as Markdown, in the note's language (`_language("auto", g)`):
  `## What I said` (EN) / `## ما قلته` (AR) + `- text [12:04]`, then `## My to-dos` / `## مهامي` + `- [ ] text [12:04]`
  (the editor's existing checklist). Only into an **empty body**, re-checked inside `db.locked()` at write time: if the
  owner typed meanwhile, the draft is discarded (`status: failed`, `not_empty`) — never overwrites, never appends.
- **Undo / versions**: the write is a body change + a forced version (`_version_stmts(force=True)`) + re-index, so it is
  in Versions; the UI's **Undo** = `PATCH {body: "", base_updated_at}` (existing route).
- **Circularity**: new column `notes.ai_draft` (1 = the body is exactly the AI draft). Any owner body change (`patch`,
  version restore at notes.py:508) sets it 0. While 1, the body is **not your notes** for AI: `NotesAi._gather`,
  `state()`/`detail()` stale check and `notes_chat._passages` read it as `""` (one helper `owner_body(row)`). So the summary
  says "from the transcript", is not made stale by the draft, and goes stale (`notes`) once you edit it — your edit is
  your endorsement. Search, export and preview show the text as is.
- **Untouched-note rule** (decided): an unedited AI draft counts as **untouched** — trigger `note_sources_ad` deletes the
  auto note with its last part when `origin='job' AND ((body='' AND updated_at=created_at AND no versions) OR ai_draft=1)`
  and no `note_ai` row other than `kind='draft'` and no chats. (Retention deleting a recording must not leave AI text
  derived from it.) An Undo is an owner edit, so that note is kept like today.
- **Automatic (option 2)**: setting `notes_auto_draft` (default **on**, Q1; a Cloud model only while "cloud allowed" is on, as the owner's option text and A87). `NotesAi.auto_draft(job_id)` is called from
  `speakers.on_done` (services.py:251 becomes one small function calling `speaker_names.start` then `auto_draft`) and from
  the job-done hook after `notes.auto_create` (services.py:446) when the speakers step will not run (status none/skipped:
  calls still have `you`). It runs only if: setting on, the job's note exists, body empty, no `draft` row yet (one
  attempt per note, so a re-run never re-drafts), owner lines found, `ready()`; `busy`/not found = skip silently (the
  button stays). Never on dictation/API/HA jobs (they get no note). Parts 2+ (`Record more`) are not auto-drafted (body
  is no longer empty) — Q2.

## API / schema (contract first, `docs/API-CONTRACT.md` → P9)
- `notes.ai_draft INTEGER NOT NULL DEFAULT 0` via `db.COLUMNS`; trigger edit in `notes.SCHEMA`; `note_ai` kind `draft`, lang `''`
  (status / error / model meta; `content` = `{notes: n, todos: n}` counts only).
- `POST /api/notes/{id}/draft` → 202 `NoteDraft` running. 409 `no_text_model` · `cloud_off` · `running` · `note_in_trash` ·
  `not_empty` · `no_owner_voice` (`detail.reason`: `no_me` | `not_diarized` | `not_matched` | `too_little`); 429 `busy`.
- `Note` gains `ai_draft: boolean`, `draft: NoteDraft | null` (`AiMeta` + `status`, `error`, `counts`) and
  `owner_voice: "found" | reason` (one query over the note's parts). No cancel route (shortcut: runs are ≤ 6 short calls; add one if they get long).
- Settings `notes_auto_draft: StrictBool` (api.py:106 list, services defaults/answer at 568/639). SSE topic `notes` after the write.

## Stages
- **B1 backend-dev** — column, trigger, `owner_body()` in summary/stale/chat, owner-line finder, `start_draft` + checks +
  write, route, Note fields. Tests below.
- **B2 backend-dev** — `notes_auto_draft` setting + `auto_draft` hooks (speakers done / job done), one-attempt rule.
- **D1 ui-ux-designer** (design-review: CURRENT vs NEW, 2560×1440 + 390×844, 2×, light + dark, one change at a time, owner yes/no in decisions.md as **#84**):
  84-1 empty My notes: **Draft from what I said** button + states (writing, not found × 4 reasons with the fix, e.g.
  "Mark your voice: Speakers → This is me", failed, cloud note); 84-2 a drafted note: badge "Drafted from what you said ·
  not used by the AI summary until you edit it" + **Undo**, the two sections with checkboxes, EN + AR; 84-3 Notes tile
  switch "Draft my notes from what I said" (+ list chip "Drafted"?).
- **F1 frontend-dev** (after #84 approved) — NoteEditor.tsx (button, states, badge, Undo), NoteSummary.tsx ("from the
  transcript" when `ai_draft`), Notes tile switch, api types.
- **QA qa-engineer** → **code-reviewer** → commit → redeploy (`make redeploy-app`, `make verify-live`) → tracker update.

## Test plan (fake text model only; no paid calls)
- Unit: owner-line finder (is_me auto/manual, `you` diarized and not, each `not found` reason, `too_little`); ref check
  drops items off your lines; echo/language refusal; Arabic draft headings; empty-body guard incl. a PATCH racing the run.
- Integration: Undo via PATCH; versions hold the draft; summary inputs skip an unedited draft, stale after your edit; chat
  never cites the draft as "Your notes"; trigger deletes an unedited drafted auto note with its recording, keeps it after
  any edit; `MAX_RUNS` 429; cloud model + cloud off → 409 / auto skip; auto hook once per note, not on re-run, not on dictation.
- Web (vitest): button states, badge, Undo. Real run (Q6-style, free): one LM Studio draft on an owner Arabic and an
  English recording from `~/Downloads` before the owner test.

## Risks
- The owner's voice is often not matched (13 Nov: 61 % vs 65 %) → many "not found"; the fix is This is me + Remember voice.
- Diarization line errors put others' words under "Me" → wrong to-dos; mitigated by the ref check only partly. Badge says it's a draft.
- Auto runs add GPU/LM time after every recording and compete with A87 names (shared `MAX_RUNS`, A87's own lock).
- Rejected: a separate "draft" panel (accept/discard) — more UI, and the owner asked for it in My notes; appending to
  owner text — mixes AI and owner text so `ai_draft` can't hold; a separate to-dos run — one run gives both.

## Owner questions
1. Automatic drafting **on by default** (recommended — you asked for it) or off until you switch it on?
2. A note you already wrote in, or part 2 of a note: **no draft** (recommended; the button only shows on an empty note)
   or add "My to-dos" at the end of your text?
3. Should your voice ever count from the "Maybe 61 %" band (#83), or only a real match (recommended)?


## Owner answers (16 Nov) — override anything above
1. Automatic draft **on by default**.
2. Non-empty My notes (or part 2): **append only "My to-dos" / "مهامي" checkboxes at the end** (forced version, Undo = restore previous version; skip to-dos already present verbatim). "What I said" only into an empty body. `ai_draft` stays 0 for an append (body is mostly the owner's); the appended to-dos are AI text the owner can edit — mark the appended block's origin in the version label.
3. Owner voice = **real match only** (≥65% or manual "This is me"); "Maybe" band does not count.
