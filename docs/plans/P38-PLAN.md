# P3.8 plan — vocabulary, quiet speech, search, link import, Clean up

> **Purpose:** Plan for vocabulary, quiet speech, search, link import and clean-up. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

Status: **active** (owner said continue, 23 Oct). Design first: every stage gets a mockup and an
owner yes/no before code. Change numbers 33–41 in `design/whisper-ui/decisions.md`.

## Scope

1. **Personal vocabulary** — saved names/terms, sent as the Whisper prompt to every final job and
   Live session; learns from the owner's transcript edits (candidates, never auto-added).
2. **Quiet / whispered speech boost** — measure the decoded PCM, apply one uniform gain per lane
   when speech is quiet and the SNR is good, never clip. Auto by default; the job says what it did.
3. **Search across transcripts** — SQLite FTS5 first (Arabic-aware, prefix), results jump to the
   timestamp. Semantic search later, opt-in, CPU in the app container.
4. **Transcribe from a YouTube/audio link** — `yt-dlp` inside the app container, SSRF-guarded,
   duration/size caps, progress in the queue.
5. **Clean up transcript** — a selectable text model fixes names/terms/punctuation only; the
   original is kept and the UI has an Original/Cleaned switch.

## Stages (each independently shippable)

| Stage | Delivers | Mockup |
|---|---|---|
| S1 | Vocabulary core: table, prompt budget, Settings **Wording** tab + card, import/export | 33 |
| S2 | Quiet boost: measure/plan/apply, job chip, Live session gain | 34 |
| S3 | Word search: FTS5 index + `/api/search` + Search page + `?t=` jump | 35 |
| S4 | Link import: `yt-dlp`, `status=fetching`, dialog + queue progress | 36 |
| S5 | Clean up + text model (LM Studio/Ollama/built-in/cloud), Original/Cleaned | 37, 38 |
| S6 | Line editing + vocabulary suggestions from edits | 39, 40 |
| S7 | Semantic search (included — owner confirmed; opt-in, local embeddings, CPU, default off) | 41 |

**S1 backend — done 2026-10-23** (`vocabulary.py`, `vocabulary_api.py`, schema + migrations, runner/Live
wiring, `/v1` excluded, tests). The Wording tab (change 33) is frontend work and still needs the owner's
answers to the five questions in the mockup spec.

**S2 backend — done 2026-10-23** (`boost.py`: measure / plan / apply, `jobs.quiet`, runner + Live wiring,
settings, tests). The job chip and the Settings row (change 34) are frontend work against
`docs/API-CONTRACT.md` → "Quiet / whispered speech boost".

**S3 backend — done 2026-10-23** (`search.py`: standalone FTS5 `segments_fts` (Arabic diacritics removed
before indexing, 2–3 char prefixes), `POST /api/search` + `GET /api/search/status` +
`POST /api/search/reindex`, re-index hooks at job completion / refilter / A/B variant use / delete and
retention, non-blocking boot backfill, `app/tests/test_search.py`). The Search page and the `?t=` jump
(change 35) are frontend work against `docs/API-CONTRACT.md` → "Word search".

**S4 backend — done 2026-10-23** (`imports.py`: `FetchManager` with `yt-dlp` in the app image, SSRF guard,
3 h / 1 GB caps, progress, cancel/delete/restart cleanup, `status="fetching"` kept out of the queue,
`POST /api/jobs/from-url` + `POST /api/link/resolve`, `import_*` settings, `ytdlp_version` on
`/api/health`, `app/tests/test_imports.py`). The dialog, the fetching card and the Settings row (change 36)
are frontend work against `docs/API-CONTRACT.md` → "Link import".

**S5 backend — done 2026-10-23** (`text_models.py`: four sources — LM Studio, Ollama, the Mac's built-in
mlx-lm model, cloud — with detection on demand only and a 60 s cache; `cleanup.py`: the numbered-line
protocol, a locked system prompt, 6000-char batches, per-line length guards, the >30% failure threshold,
aligned segments in `cleanups`, `jobs.cleanup_status/mode`, the Original/Cleaned switch, exports and
documents following it; `textmodel_api.py` + `/api/jobs/{id}/cleanup`; `features` on `/api/health`;
`worker/worker.py` `POST /text/generate` + `/health text_models` — untested on Linux, the native worker has
no Linux tests. Tests: `app/tests/test_text_models.py`, `app/tests/test_cleanup.py`). The Text model card
(change 37) and the job toolbar's Text group (change 38) are frontend work against
`docs/API-CONTRACT.md` → "Text model + Clean up".

**S6 backend — done 2026-10-23** (`edits.py`: `PATCH /api/jobs/{id}/segments/{idx}` (validation, one-line
normalisation, a text-guarded write so two clients cannot both save, recount, `segment_edits` history,
one-step Undo that withdraws only the undone pair, search re-index, SSE `job` + `segments`, 404 for an A/B
run, 409 while unfinished) and `GET /api/jobs/{id}/edits`; `vocabulary.py`: `analyse_edit`
(substitutions only, 1–4 words, similarity ≥ 0.5, a **name** test — Latin capital or an Arabic 3+ letter word
— so lowercase spelling fixes and plurals never learn) and `Vocabulary.learn` + the `vocab_candidates` table
(pending only, cap 20, reopen a dismissed pair after 7 days, never auto-add); `vocabulary_api.py` candidates
endpoints (list, accept with `code:"duplicate"`, dismiss, accept-all — pending only); `cleanup.py`
`note_edit` — an edit marks a stored clean-up `stale` with `lines_edited`, Undo clears the line (and
`cleanup_status` follows both ways), a fresh run resets it, edits during a run stay marked.
Tests: `app/tests/test_edits.py`). The pencils/editor (change 39) and the suggestions panel (change 40)
are frontend work against `docs/API-CONTRACT.md` → "Line editing + suggestions".

**S7 backend — done 2026-10-24** (`embeddings.py`: `paragraphs()` (a ≥2 s pause, a speaker change or the 90 s
cap ends a window; kept lines only), the `embeddings` table (`vec` = L2-normalised float32, `model`/`dim` per
row), `EmbeddingIndex` (incremental/full background build batched 32, progress in **recordings**, stop,
`delete_all`, `built_at` from `jobs.embed_indexed_at`, the model loaded lazily with `local_files_only`),
`search.py` `mode="meaning"` (word hits + meaning windows, one ranked list best first, `via`/`chunk`, 0..1
`score` with a 0.5 floor for word hits, `by_meaning`, `semantic.reason`, window dedupe), the
`/api/search/index|rebuild|stop|delete` routes, `search_semantic` / `search_embed_model` settings, and the
existing word-index hooks refreshing the vectors (completion, refilter, variant, edit, delete, retention).
`app/Dockerfile` bakes `fastembed` + the model (~0.3 GB image growth) so nothing is fetched at runtime.
Tests: `app/tests/test_embeddings.py` (fake embedder — no network, no model). The switch, strip, drawer,
callout and badges (change 41, #41a–#41e) are frontend work against `docs/API-CONTRACT.md` → "Search by
meaning".

**Shared with P8 (built 2026-10-24): Whisper's translate task.** `POST /v1/audio/translations` (+ `/openai/v1`)
turns the dictation clients' second key into English text: `jobs.task` (`transcribe` | `translate`, additive
column), the runner passing `task` to every chunk, both worker clients (native `X-Options task`,
`openai_compatible` → `/audio/translations`), and `prepare_prompt(task=…)` skipping the Arabic lead-in for a
translation (the S1 vocabulary block is still sent). Tests: `app/tests/test_translations.py`. Translation into any
**other** target language stays on the S5 text model (transcribe, then translate the text with LM Studio), so the
saved vocabulary survives. See `docs/API-CONTRACT.md` → "Dictation translation (P8)".

## Owner decisions (23 Oct)
- **D1 = A**: built-in text model on the **Mac only** (`mlx-lm` in the existing worker env + a
  ~2 GB multilingual instruct model). **Not** on the Linux GPU (it would evict Whisper).
- D2: semantic search **later, opt-in, default off**; full-text ships in S3.
- D3: cloud clean-up **opt-in per action** with a "text leaves the machine" confirm.
- D4: URL import **enabled by default**, one-line legal note, Settings switch.
- D5: vocabulary **not** injected on `/v1`/`/openai/v1`; MCP yes with an opt-out flag.
- D6: transcript **line editing** is in scope (pencil, save/cancel, one-step undo).
- D7: quiet boost default **auto**.
- D8: Clean up is a **manual button**; the view stays on Original until flipped.
- D9: exports and documents **follow** the Original/Cleaned switch (`_cleaned` in file names).
- D10: new fifth System tab **Wording** (Vocabulary · Text model · Clean up). **Superseded 2026-10-26 by #51:** the
  Vocabulary part is its own **Dictionary** tab (`text` keeps the Wording id).

Open questions, recommended answers: one vocabulary list for both languages; new Live terms apply
to the next session; cleaned lines keep their marks; link import takes one item (no playlists).

## Data model (summary)

- `vocabulary` (term, kind, lang, enabled, source, weight) + unique lower(term).
- `vocab_candidates` (pending proposals from edits: term, from_term, job, idx, score, edits, status).
- `segment_edits` (job, idx, before, after, at, undo — the line-edit history and one-step Undo).
- `cleanups` (job_id, aligned segments, provider/model, batches, failed_batches, error).
- `jobs.task` (`transcribe` | `translate`, default `transcribe`) — P8's Whisper translate task.
- `segments_fts` (standalone FTS5 — `segments` is WITHOUT ROWID, so no external content).
- `embeddings` (S7 only; paragraph windows).
- `jobs` gains `source_url`, `fetch_*`, `quiet_*`, `vocabulary`, `vocab_used`, `cleanup_*`,
  `search_indexed_at`, `embed_indexed_at`.

## Key risks

- Whisper truncates `initial_prompt` (~223 tokens): budget in characters (~550), show
  `chars_used/omitted`, never silently drop.
- `rules.prepare_prompt` Arabic lead-in: decide on language + user prompt only (test both cases).
- Learning junk: similarity ≥ 0.5, name-like test, filler/stopword blocklist, skip A/B runs,
  candidates only.
- Prompt injection into Clean up: locked system prompt, numbered lines, per-line length guard,
  drop bad batches, original always kept.
- Quiet boost vs mic-gate/filler thresholds: SNR ≥ 12 dB, clipping guard, uniform per-lane gain,
  regression on the decision-21 rules.
- SSRF via URLs: scheme + resolved-IP blocklist (loopback/RFC1918/link-local/CGNAT/ULA),
  post-redirect re-check, `--no-config --no-exec --no-playlist`.
- CUDA VRAM: no built-in text model on the worker; use LM Studio/Ollama/cloud with a VRAM hint.
- `status=fetching` touches `api.STATUSES`, `JobStore.counts`, web types/JobCard/History.

## Verification per stage

`make test` (Docker), web `lint + test + build` in `node:22.23.4-slim`, worker tests unchanged
(or extended for D1). One commit per stage after review. Real-recording QA before the owner tests.
