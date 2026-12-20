# P4 overlap split S2: word timestamps (plan, architect, 16 Nov)

> **Purpose:** Plan for word timestamps used by the overlap split. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

**Why.** S1 (`p4-split-fix`, proportional text cut) scored 6/10 on the listen check (target 8/10): at a turn change
Whisper's segment text runs 1.5–3 s ahead of the audio, so a time fraction of the text lands on the wrong word.
**Fix.** Ask the engines for word times, keep them per stored line, and let `split_line` cut at the word gap nearest
the turn change. No words → the S1 rule, unchanged. Builds on `p4-split-fix` (merge S1 first). No UI change.

## Engines (one wire shape: OpenAI's top-level `words: [{word, start, end}]`, chunk-relative seconds)
| Engine | Request | Cost (docs, not measured) |
|---|---|---|
| Mac `worker/worker.py` (`mlx_whisper.transcribe`) | X-Options `"words": true` → `word_timestamps=True`; flatten `seg["words"]` into top-level `words` | extra DTW pass over cross-attention per segment; no official figure. Segment start/end are also re-snapped to word times (improves `align()` too) |
| CUDA `worker/cuda/server.py` `_transcribe_call` (faster-whisper) | honour the OpenAI form field `timestamp_granularities[]` containing `word` → `word_timestamps=True`; verbose_json adds top-level `words` | same DTW pass; Hermes/HA never send the field, so they are unchanged |
| Turbo-AR (CUDA, #68) | same flag | fine-tune: alignment heads may be generic → word times possibly poor (risk 2) |
| Parakeet (both workers) | none — `shortcut: no words for Parakeet (English only), S1 cut; upgrade if an English listen check fails` | – |
| Cloud `cloud_stt._form` (Groq whisper-*, OpenAI whisper-1) — **only if Q2 = yes** | `timestamp_granularities[] = ["segment","word"]` when `cap["segments"]` | billed per audio second → no price change; OpenAI: "generating word timestamps incurs additional latency". gpt-4o-* has no timestamps → S1 |

App side: `WorkerClient.transcribe` / `OpenAICompatWorker.transcribe` get `words: bool = False`; only the runner's job
chunk call (`runner.py` ~759) passes `True` (Live, dictation, utterance, detect untouched). `OpenAICompatWorker._parse`
and `cloud_stt._segments` hand each word to the segment whose `[start, end]` contains its midpoint (one helper in
`rules.py`, `attach_words(segments, words)`); a server that ignores the field just returns no `words`.

## Storage
`segments.words TEXT` (NULL = none), compact JSON `[[start, end], ...]` absolute seconds, 2 decimals — times only;
the tokens stay `text.split()`. ~2.5 words/s → ~30 KB per audio hour. Migration list in `db.py` next to `split_part`.
Not in any API answer: `JobStore.segments(..., words=False)` selects it only when asked (merge_chunk, speakers).

## Chunk merge, filters, edits
- `runner.py` ~783: shift word times with the same `+ a - c0` and clamp as the segment; `clean_segments` shifts by
  `offset` and passes `words` through; `ar_timing.split_segment` slices words by each piece's word count.
- **One guard, no bookkeeping:** words are used only when `len(words) == len(text.split())`. Repeat-collapse, edits,
  clean-up, a variant swap (`variants.py` ~300 drops them), Arabic tokenising quirks → mismatch or NULL → S1 cut.
- `merge_chunk` (two channels) re-reads with `words=True` and writes them back; `append_chunk`, `replace_segments`
  via `_seg_row` (+1 column). Filters/refilter/echo only flag rows — words untouched.
- `speakers._lines`: pieces get their word slice; `_join_pieces` concatenates the slices (or NULL if any is NULL).

## `split_line` with words
Runs (who speaks when) are decided exactly as S1. For each run boundary `t`: gaps `g_i = (end[i-1] + start[i]) / 2`
for i in 1..n-1; cut at the gap nearest `t` (no punctuation snap — the word time is the evidence); the piece boundary
time = that gap; first start / last end stay the line's. Keep ">= 2 words per piece, else no split". Words missing or
guard fails → today's proportional code path. ~15 lines in `speakers.py`; the shortcut comment in its docstring goes.

## Migration
New jobs only. Old jobs keep S1 cuts; to get word cuts: Re-transcribe (existing action), then Find speakers.

## Redeploy
- App: `make redeploy-app`, `make verify-live`.
- Mac worker: `make worker-stop && make worker-start` (supervisor), check `/health` and one job with words.
- **LAPTOP REQUIRED:** CUDA worker build (`Dockerfile.api`), worker suite in the image, `--force-recreate`, then
  Docker Hub `mohamedelsiddig/whisper-asr-cuda-worker:latest` push (sanitised, digest + size in HANDOFF).

## Tests (fake engines only, no paid calls)
- Mac `worker/test_worker.py`: fake `mlx_whisper` returning `seg["words"]` → top-level `words`; no flag → no words, no `word_timestamps` kwarg.
- CUDA `worker/cuda/tests/test_server.py`: form field → `word_timestamps=True` + `words`; absent → unchanged call.
- App: `test_worker_client*` / (Q2) `test_cloud_stt.py` (fake provider: form field, words bucketed, offsets per piece);
  `test_chunking.py` (offset + clamp, collapse → guard fails); `ar_timing` slicing; `merge_chunk` keeps words.
- `test_speakers_split.py`: words with a 2 s late turn → cut at the word gap, not the proportional spot; guard
  mismatch → S1 result; join-back restores words; API `include_filtered=1` has no `words` key.
- Real check (qa-engineer): re-transcribe the 13 Nov Arabic job + the spike's 14.4/26.2 min files on a DB copy,
  10 cuts listened, target >= 8/10 within 1 word.

## Risks / trade-offs
1. Whisper word times drift too (DTW, often a few hundred ms); still far tighter than a 1.5–3 s text lead. If the
   check stays under 8/10, the next lever is forced alignment (new model) — not planned.
2. Turbo-AR may have no tuned alignment heads (`ar_timing.py` says words were never requested from it) → bad words;
   the check must cover it on the laptop; fallback = do not request words for `turbo-ar`.
3. `word_timestamps=True` re-snaps segment times and changes seek points → slightly different segments/filters on
   new jobs (call rule uses durations). Covered by the real check, not by a flag.
- Rejected: per-segment `words` on our own wire (two parsers); words as their own table (joins for nothing); storing
  word text (duplicates `text`, breaks on edits).

## Owner questions
1. Ask for word times on every console job (small speed cost, lets a later Find speakers use them), or only when Find speakers runs automatically? (recommended: every job)
2. Cloud: include Groq/OpenAI words (needs one short paid test call to verify, ~cents) or keep cloud on the S1 cut? (recommended: keep S1, less code)
3. Listen check on the Mac large-v3 first, Turbo-AR on the laptop afterwards — OK?
