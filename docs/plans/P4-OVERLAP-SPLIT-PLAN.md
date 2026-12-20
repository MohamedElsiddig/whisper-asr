# P4 follow-up: two people in one line (overlap split) — plan (architect, 16 Nov)

> **Purpose:** Plan for splitting a transcript line where the speaker changes. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

**Problem.** Whisper emits one segment when someone cuts in; `speakers.align()` gives a line the speaker with the most
overlap, so the interrupter's words go to the wrong person (owner, 13 Nov, P4 test step 5).
**Fix.** After alignment, cut such a line into real segment rows at the diarization turn boundary, one speaker per row.
Every reader of `segments.speaker_key` (bubbles, exports, search `speaker` filter, talk time, embeddings windows, A87 names,
#84 owner-line finder `notes_ai._OWN`) is then right with no change.

## Approach
- **Word timestamps: none today.** `worker/worker.py` (`mlx_whisper.transcribe`), `worker/cuda/server.py` (faster-whisper),
  Parakeet and the cloud path return only `{start, end, text}`. Adding them = 2 worker deploys (+ Docker Hub push),
  every chunk/merge/filter path, a `words` column, and it only helps new jobs. **So S1 uses the fallback**; words are S2,
  only if the real check shows bad cuts.
- **Fallback cut (S1).** Pure `split_line(seg, turns) -> [(start, end, text, key)]` in `speakers.py`:
  1. Clip the line's own-lane turns to `[start, end]`; sample every 0.1 s, the active speaker = the covering turn that
     **started latest** (the one who cut in); merge runs; a run under `SPLIT_MIN_SEC = 1.0` joins its longer neighbour
     (backchannels like "mm", "نعم" stay in the line).
  2. Text position = time fraction × characters; snap to the nearest **punctuation** within 3 words
     (`. , ? ! … ، ؟ ؛`), else the nearest space. Never inside a word; each piece >= 2 words, else no split.
     Arabic needs nothing extra (space-separated; Arabic punctuation in the set).
  3. Pieces get the cut times as start/end, the same `speaker` lane, `chunk_end`, `filtered=0`.
- **Untouched:** lines with a `segment_edits` row or `speaker_manual=1`; filtered/hidden lines (echo, filters); a call's
  fixed `you` lane (one speaker). Marks and notes time refs are times, unchanged. Compare/variants store their own JSON.
- **Storage.** One column `segments.split_part INTEGER` (NULL = whole line, 1..n = piece; not in the API). Splitting
  renumbers `idx` in the same transaction (the `merge_chunk` pattern: delete + insert, `_INSERT_SEG` + speaker cols),
  and maps old→new idx in `segment_edits` and `vocab_candidates`. If a clean-up copy exists: `cleanup.mark_stale(job,
  "transcript")` (the variant-swap precedent). Then the existing `search.index_job` (FTS + meaning) and SSE.
- **When.** Inside `_apply_locked` (Find speakers, automatic and Re-run) and `realign` (variant swap), via one helper.
  Runs before `on_done`, so A87 names and the #84 auto draft see the split rows.
- **Reversible.** Each run first joins unedited pieces back (consecutive `split_part` 1..n: text joined with a space,
  first start, last end), then aligns and splits again — so a Re-run with another speaker count re-decides. A wrong
  piece is fixed with the existing 78-4 "This line" speaker menu.
- **Migration: none.** Old jobs split only when the owner re-runs Find speakers (stored turns are enough for `realign`,
  but no boot backfill touches existing transcripts).

## UI
No change, no mockup: pieces are ordinary lines in the approved 78-1 C bubbles. A "Join lines" action or a split marker
would be new UI (a 78-4 menu item → ui-ux-designer CURRENT vs NEW) — only if the owner asks (Q2).

## Stages
- **S1 backend-dev** (branch from `main` after p84-int merges; touches only `speakers.py`, `db.py` migration list,
  `variants.SPEAKER_KEYS` (+ `split_part`), tests): `split_line`, join-back, renumber + idx remap, stale clean-up, wiring
  in `_apply_locked` / `realign`. No frontend-dev work.
- **S2 (only if Q1 = yes after the real check)** backend-dev: `word_timestamps=True` on both workers + segment `words`
  JSON, `split_line` cuts on words when present. Separate plan; worker image push per the 8 Nov rule.

## Tests
- Unit (`app/tests/test_speakers*.py`, fake engine): 8 s line, B cuts in at 4.0 s → 2 rows, keys A/B, text split at
  the comma; Arabic line with `،`/`؟`; 0.5 s backchannel → no split; overlapping turns → latest starter wins; edited,
  manual, filtered and call-`you` lines untouched; Re-run joins back then re-splits (and with `num=1` → one line);
  `segment_edits`/`vocab_candidates` idx shifted; clean-up marked stale; FTS speaker filter hits the piece;
  `realign` after a variant swap splits; #84: `_OWN` excludes the interrupter's piece (test_notes_draft style).
- **Real check (qa-engineer):** the owner's 13 Nov Arabic job (Re-run Find speakers on a DB copy in the independent
  stack) + the spike's Arabic 14.4/26.2 min files: list every split with audio times; listen to 10 cuts; report
  cut-word error (target: within 1 word on >= 8/10). If worse → S2.

## Risks / trade-offs
- Proportional cut can be 1–2 words off when the line has a pause; punctuation snapping and S2 are the answer.
- Renumbering idx: anything idx-keyed I did not list goes stale (checked: edits, vocab candidates, clean-ups, FTS,
  embeddings; not checked: audio translations of dictations — no speakers there).
- shortcut: a variant saved from a split transcript keeps its pieces as plain lines (no join-back); fine until Compare
  shows it as a problem.
- Rejected: a per-line "pieces" JSON for display only (every speaker reader would have to parse it, #84 SQL included);
  re-transcribing the cut audio per piece (GPU time, short-clip hallucinations, text differs from the line).

## Owner questions (≤3)
1. Start with the time-based cut (no worker change) and add word timestamps only if your listen-check finds bad cuts? (recommended: yes)
2. No new UI (pieces are normal bubbles; fix a wrong one with the line's speaker menu) — or do you want a "Join lines" action?
3. Backchannels under 1 s ("mm", "نعم") stay inside the other person's line — OK?
