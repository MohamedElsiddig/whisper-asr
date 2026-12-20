# P4 — Speakers (plan)

> **Purpose:** Plan for speaker labels and voice recognition. · **Audience:** developers · **Status:** historical (design record)

Kept as design history; current behaviour is documented in [API-CONTRACT.md](../API-CONTRACT.md) and [OPERATIONS.md](../OPERATIONS.md).

> **Owner answers (10 Nov): approved — all 12 recommendations** (1 owner provides the spike recordings; 2 model downloads approved, pyannote terms accepted once by the owner; 3 CPU in the app container, GPU only if the spike fails on CPU; 4 auto on uploads/recordings/links > 1 min, off for API/dictation/HA; 5 opt-in voiceprints with consent + per-recording fingerprints + Forget all voices; 6 split Others on calls, owner side only when "several people on one mic"; 7 hide echo lines first; 8 HA own-reply echo evaluated on the laptop first; 9 HA who-is-speaking in Recent then LM proxy hint, never security; 10 word timestamps decided after the spike; 11 People & voices placement — designer shows all three; 12 Clear all history keeps voices, separate Forget all voices). Design number: #78.

Status: **PLAN** (architect, 10 Nov). Nothing built, no mockup drawn, no model downloaded. The owner agreed (10 Nov):
P4 runs before P9, and **it starts with a SPIKE**. P9 (meeting summaries, Ask your note) and P5 (attendees,
action-item owners) build on the speaker labels defined here. The numbered owner questions at the end are open.

Placeholders throughout: the GPU laptop is `gpu-laptop` / `192.168.1.50`, the Home Assistant box is `192.168.1.60`,
home is `/Users/you`, a job is `<job-id>`. Never put real values, recording names or meeting content in this file.

Requests covered: **A47** (how many people spoke), **A59** (echo on calls without headphones), **A60** ("This is me",
several people around one mic), **A77** (remember voices; a rename sticks). Two Home Assistant options are evaluated
in §4 (our own TTS reply heard as echo; who is speaking to Assist).

---

## 1. Summary

Add **speaker labels** to finished transcripts ("Speaker 1/2/…", renamable, "This is me"), **voice fingerprints**
(an enrolled, named person is recognised automatically in later recordings, local only, opt-in, deletable), and
**echo handling on two-channel calls** (the mic channel hearing the call audio). The proposed default is to run
diarization and voice embeddings **on the CPU inside the app container** with ONNX models, following the meaning-search
precedent (`embeddings.py`, fastembed baked into the image). That gives one implementation on the Mac and the laptop,
no host installs, no VRAM contention with Whisper on the 8 GB card, and Home Assistant listeners can use the same
embedder. A short spike on the owner's real recordings must confirm speed and accuracy, or move the heavy step to
the GPU workers.

---

## 2. What exists today (verified in the code, 10 Nov)

| Area | Where | What it does | Relevance to P4 |
|---|---|---|---|
| Two-channel calls (P1.6, decisions 14/14a/21) | `app/src/whisper_app/channels.py`, `runner.py` `lanes()` / `run_job()` | Stereo upload `channels=2`: ffmpeg splits L = mic ("you") and R = system audio ("others"). Each lane is transcribed separately (mic: voiced islands only, adaptive floor), the segments are merged by `start`, and an RMS gate drops hallucinations on silence. | You/Others is already a two-speaker labelling. P4 keeps it and splits **Others** into people. The mic lane is where echo shows up. |
| Segment speaker | `db.py` `segments.speaker TEXT` (`"you"`/`"others"`/NULL), `segments_fts.speaker UNINDEXED` | One label per stored segment; filtered segments are kept with `filtered` and `filter_reason` (non-destructive). | New speaker keys sit **beside** this column. `filter_reason` gains `"echo"`. |
| Hidden lines | `jobs.hidden_you` / `hidden_others`, `POST /api/jobs/{id}/refilter`, `web/src/components/HiddenLines.tsx` | Re-applies the filters without re-transcribing; the UI shows hidden lines on request. | Echo hiding reuses this path, so it is reversible. |
| Exports | `exports.py` `SPEAKER_LABEL`, `_who()` | `You:` / `Others:` prefixes in txt/srt/vtt; `speaker` in json; documents get `[MM:SS] You: …`. | `_who()` becomes "resolved display name"; the documents prompt rule (contract "Call recording, two channels") is extended to names. |
| Meaning search | `embeddings.py` (paragraph windows, split **at a speaker change**), fastembed ONNX on the app CPU, model baked in `app/Dockerfile` | Precedent for "a model on the app CPU, baked at build, never downloads at runtime". | Same packaging for the diarization/embedding models. Paragraphs must be rebuilt when speakers change. |
| Word timestamps | `worker/worker.py` (mlx_whisper) and `worker/cuda/transcribe.py` (faster-whisper) | **Neither worker returns word timestamps today.** Segments only. `turbo-ar` returns ~30 s blocks split into sentences by punctuation with estimated times (`ar_timing.py`). | Speaker assignment is segment-level unless the workers add words (a worker change, so a Docker Hub push). See §3.4. |
| Retention | `retention.py`, `Settings.audio_retention_days` (default **7**) | Audio is deleted after 7 days by default. | Diarization and enrolment need audio. Old jobs without audio can only be renamed, not re-diarized. Stored per-speaker embeddings let old jobs be matched later without audio. |
| Transcript UI | `web/src/components/Transcript.tsx` `SpeakerChip` (`you`/`oth`), `lib/format.ts` `speakerName()`, paragraph break at a speaker change; `pages/Job.tsx` tabs | Two fixed chips; decision 52e set the `Others` chip contrast. | Becomes N speakers with a palette, rename and merge. Decision 52c already reserves a **`Speakers`** tab on the transcript hub. Decision #52 open question (3): "P4 voice fingerprints in Dictionary or a `People` tab?" is still open. |
| Browser recorder | `web/src/lib/recorder.ts:394` | Call mode asks for `echoCancellation: true, noiseSuppression: true` on the mic. | Browser AEC only cancels audio the **browser** plays. A desktop Zoom/Teams app played through the speakers still leaks into the mic, which is the A59 case. |
| Home Assistant | `wyoming_server.py` (STT listeners, `RecentRing`), `wyoming_tts.py` (Speak listeners, the app makes the reply PCM), `farfield.py` (#70), `lm_proxy.py` (LM Studio proxy, `:10320`) | Assist utterances arrive in the app container. Our own TTS replies are synthesised in the app, so the reference audio and text are known. | §4: both HA options are feasible in the app container, with no worker change. |
| Workers | Mac `worker/worker.py` (native MLX, `~/whisper-env`), Linux `worker/cuda/` (Docker, published as `mohamedelsiddig/whisper-asr-cuda-worker:latest`) | Transcription, text model, TTS child. | Touched only if the spike picks GPU diarization or word timestamps. Then the CUDA image must be rebuilt and pushed (`:latest` only). |
| Upcoming consumers | P5 (attendees, action-item owners, "Record this call?" from the mini app), P9 (AI Summary, Ask your note, chat-bubble layout option) | — | Need stable `speaker → person` links in the API, so the data model below exposes `person_id` on each job speaker. |

---

## 3. SPIKE — stage S0 (first, ~3–4 working days)

Goal: pick one diarization pipeline and one speaker-embedding model for the app, with measured numbers on the
owner's machines and recordings, before any contract or UI work is frozen.

### 3.1 Candidates

Licences and sizes come from the model cards and third-party mirrors as of 10 Nov 2026. **Re-check every licence on
the official card during S0** (rows marked "verify").

| # | Pipeline | Licence | Size / runtime | Runs on | Strengths | Concerns |
|---|---|---|---|---|---|---|
| C1 | **sherpa-onnx** offline diarization: pyannote **segmentation-3.0** (ONNX) + embeddings **3D-Speaker CAM++ / ERes2Net**, **WeSpeaker ResNet34** or **NeMo TitaNet-S**, plus agglomerative clustering | sherpa-onnx Apache-2.0; segmentation-3.0 MIT; 3D-Speaker Apache-2.0; WeSpeaker/TitaNet weights CC-BY-4.0 (verify) | ~6 MB segmentation + 7–40 MB embedding; one pip wheel with onnxruntime (already in the app image via fastembed) | CPU in Docker (arm64 and x86_64), with no GPU needed | Tiny, no torch, fits the fastembed precedent; the same embedder serves fingerprints and HA. Published RTF ~0.11 on a short clip (unknown CPU). OpenWhispr uses this stack (owner's 22 Oct reference). | Clustering is weaker than pyannote's VBx on many speakers and overlap; the speaker count needs a threshold or a hint. |
| C2 | **pyannote.audio 4.x "community-1"** (exclusive-diarization output) | code MIT; weights **CC-BY-4.0, gated on Hugging Face** (an account must accept the terms) | torch CPU wheels (~700 MB+ image growth) + ~30 MB weights | CPU in Docker; CUDA in a GPU container; MPS only natively (not allowed on the host) | Best open accuracy; the **exclusive** output (one speaker at a time) aligns cleanly with transcript segments. | Image growth; CPU speed on 60 min unknown; HF gate (owner action); torch in the app image. |
| C3 | **NVIDIA Streaming Sortformer 4spk-v2** / **Nemotron 3 Diarization** (Sept 2026, up to 8 speakers) | v2: CC-BY-4.0 per mirrors (verify); **offline v1 is CC-BY-NC (excluded)**; Nemotron 3: OpenMDW 1.1 (verify) | ~100–120 M params; NeMo (heavy) or community ONNX exports | CUDA (Ampere/Ada listed); CPU via ONNX untested | End-to-end, handles overlap, streaming profiles (useful for Live later). | 4 or 8 speaker cap; trained mostly on English/Mandarin; NeMo in the worker image is large; Mac path only via CPU ONNX. |
| C4 | **senko** (pyannote segmentation + CAM++, CoreML on Mac, CUDA on NVIDIA) | **no licence stated** (verify) | small | CoreML needs the native host | Very fast on Apple Silicon (reported). | Licence unknown; CoreML means the host, which conflicts with "Docker only". **Speed reference only, not a candidate** unless both points are resolved. |
| C5 | **whisperX** (pyannote + wav2vec2 forced alignment) | BSD-2 (code); alignment models per language | torch + wav2vec2 (~1.2 GB per language) | CPU/CUDA | Word-level alignment, including an Arabic wav2vec2. | Replaces our pipeline wholesale; heavy. Use only as a **reference** for alignment quality, not adopted. |
| C6 | FluidAudio (Swift, CoreML/ANE) | Apache-2.0 / MIT | small | macOS native | Could serve the Mac mini app later (P5 live). | Swift, not the server. Out of scope for P4; noted for P5. |

Embedding models for fingerprints: test whichever embedder C1 uses, plus pyannote's (C2) if C2 is in the run.
Every stored vector records `model` + `dim`, the same rule as the `embeddings` table, so vector spaces never mix.

### 3.2 Fixtures (on the owner's real recordings, never committed)

`~/Downloads` currently holds **one** audio recording. The NR1/NR2 files and the call recording that earlier QA used are
no longer there. The spike needs (owner question 1):

| Set | Content | Ground truth |
|---|---|---|
| F1 real 2-person | 15–30 min conversation, Arabic or mixed Arabic/English | Owner marks errors on the review sheet (below) |
| F2 real meeting | 3–6 people, ~60 min | Same, plus the true speaker count |
| F3 call, headphones | A 2-channel recording from Record call | You/Others is known from the channels; Others diarized |
| F4 call, no headphones | A 2-channel recording with the call on the speakers | Echo spans are visible as R-correlated energy on L |
| F5 owner voice | 2 × 30–60 s of the owner on different days/mics | Fingerprint same-person scores |
| S1–S3 synthetic | Made locally: our TTS voices (Supertonic/Paradee, several voices, EN + AR) plus F5 clips concatenated with known turns, some overlap, and a room impulse plus noise | **Exact** turn boundaries, so a DER is computable. Generated in Docker; nothing downloaded. |

The current single recording is used for the speed runs and as a sanity check.

### 3.3 Protocol

All runs happen in a throwaway spike image `qa/spikes/speakers/` (Dockerfile, `run.py`, `report.py`; force-added
like `qa/spikes/wyoming/`, no `__pycache__`). Nothing goes on the host. Model weights are downloaded **only after
owner question 2 is answered** and are baked into the spike image. No ports are published, so the image never
collides with the live app or worker.

1. **Accuracy, synthetic (exact):** DER with a 0.25 s collar, speaker-count error, and **WDER** (share of transcript
   words given the wrong speaker after our alignment step) per candidate.
2. **Accuracy, real (DER-ish):** per real file, three 5-minute windows, chosen by QA (start, middle, a dense exchange).
   The spike writes a self-contained HTML **review sheet**: each segment with its text, assigned label, colour and a
   play button for that span. The owner (or QA from the channel truth on F3) marks wrong lines. Metrics: % of words
   with the right speaker, count right within ±1, and the number of speakers wrongly merged or split.
3. **Arabic / mixed:** report F1 and S-AR separately from English. Embeddings are mostly language-independent but
   trained on English/Chinese data, so a gap must be measured, not assumed.
4. **Speed:** × realtime on a 60-minute file (the current recording, looped or concatenated if shorter), measured
   cold and warm:
   - **Mac M5 Max, Docker CPU** (record Docker Desktop's CPU/RAM allocation) — all candidates.
   - **Laptop, Docker CPU** — LAPTOP REQUIRED.
   - **Laptop RTX 4070, throwaway GPU container** (C2/C3 only, `docker run --gpus all`, no ports, only when the
     live worker is idle; record the VRAM peak and whether GPU sharing had to free Whisper) — LAPTOP REQUIRED.
   - No native-Mac (MPS/CoreML) run: that would mean installing into `~/whisper-env`, which is a host install. Owner
     question 3 decides whether it is ever wanted.
5. **Resources:** peak RSS, image growth (MB), model files (MB), cold-load time.
6. **Fingerprints:** cosine scores for same-person vs different-person pairs at 3 s, 5 s, 10 s and 30 s clip
   lengths (F5 + other speakers from F1/F2 + TTS voices). Output: an EER per length and a suggested threshold.
   Also test **short far-field utterances (1–4 s)** for the HA option, using the #70 regression clips in
   `app/tests/data/farfield/` and TTS played into a room impulse.
7. **Segment straddling:** count the Whisper segments (Turbo, Large-v3, `turbo-ar`) whose span crosses a diarized
   turn boundary by more than 0.5 s. This decides whether word timestamps are needed (§3.4, owner question 10).
8. **Echo (F4):** run the detector from §6.4 and report the hidden/kept lines for the owner to check.

### 3.4 Decision criteria (all must hold for "CPU in the app")

| Criterion | Pass |
|---|---|
| Licence | Permissive for local/private use, no NC; attribution recorded in README |
| Runtime network | None; models baked at build, like fastembed |
| Accuracy, 2-person real (F1) | ≥ 90% of words with the right speaker |
| Accuracy, meeting (F2) | ≥ 80% of words right; speaker count within ±1 |
| Arabic gap | ≤ 5 points worse than English on the synthetic sets |
| Speed, Mac Docker CPU | ≥ 20× realtime (60 min in ≤ 3 min) |
| Speed, laptop Docker CPU | ≥ 10× realtime (60 min in ≤ 6 min) |
| App image growth | ≤ 300 MB |
| Fingerprint EER at 10 s | ≤ 5% (sets the auto-match threshold) |

**Outcomes:**
- C1 passes → adopt C1 in the app (simplest).
- C1 fails on accuracy but C2 passes on CPU within the speed bar → C2 in the app (torch CPU) after an owner OK on
  image size.
- Only the GPU passes → diarization becomes a **worker job** (§5, option B), the CUDA image is rebuilt and pushed,
  and the Mac either runs it on its CPU (slower) or gets an MLX/torch-MPS path in `worker.py` (owner question 3).
- Segments straddle turns on more than 10% of a meeting's words → add word timestamps to both workers (S1b).

S0 output: `docs/plans/P4-SPIKE-RESULTS.md` (tables, chosen models, thresholds, review-sheet outcomes, sizes). No
recording names, no transcript text.

---

## 4. Architecture

### 4.1 Where diarization runs (options; the spike picks)

| Option | What | For | Against |
|---|---|---|---|
| **A (recommended)** · app container, CPU, ONNX | New `speakers.py` in the app runs segmentation + embedding + clustering on the job's stored 16 kHz PCM, after transcription | One code path on Mac and Linux; "Docker only" holds; no VRAM fight on the 8 GB card; no worker contract or Docker Hub change; HA listeners (also in the app) reuse the embedder; cloud jobs (P6) get speakers too | CPU time on long recordings; the Mac Docker VM's cores cap speed |
| B · worker route `POST /diarize` | Each worker runs it on its GPU (CUDA torch; MLX/MPS on the Mac) | Fastest | Two implementations; torch/NeMo in the CUDA image (GB growth, Docker Hub push); the Mac native env grows (host install, owner OK needed); GPU sharing must schedule it against Whisper/text/TTS |
| C · separate `speakers` container | A sidecar like `tts-paradee` | Isolates heavy deps from the app image | One more service to deploy/verify (`make verify-live`, compose ports); on the Mac it is still CPU only, so no speed gain over A |

On the Mac, any GPU use means the native host (Docker Desktop has no Metal). That is why A is the default and B is
the escalation. If B is chosen, the app calls the job's worker exactly like transcription (`worker_client.py`, the
GPU-sharing `prepare_speech`-style decision) and falls back to A's CPU path when the worker lacks the route.

### 4.2 Pipeline integration

```
job done (segments stored, status=done, transcript usable at once)
  └─ speakers post-step (own status, own small queue; never delays "done")
       1. lanes: mono → [mono]; call → [others] (+ [you] only if "several people around one mic")
       2. per lane: diarize(pcm) → turns [(start, end, local_key)] + per-cluster centroid embedding
       3. calls: "you" lane = one fixed speaker "You" (key `you`), unless (1) diarizes it too
       4. align: each kept segment → the speaker with the largest time overlap (exclusive turns);
          ties / no overlap → nearest turn within 1 s, else null. Word-level split only if S1b lands.
       5. recognise: each cluster centroid vs enrolled voiceprints (cosine ≥ threshold, best match,
          one person per job at most) → person_id + score; else "Speaker N" (numbered by first appearance)
       6. echo (calls): mark mic-lane segments as filtered, reason "echo" (§4.5)
       7. store turns, job_speakers, segments.speaker_key; publish SSE; re-index search (fts speaker,
          embeddings paragraphs); documents use names from now on
```

- **Trigger:** setting `speakers_auto` (recommended on for `upload`/`record`/`link` jobs ≥ 60 s; off for `api`,
  `mcp`, `dictation`, `homeassistant`) plus a manual **Run / Re-run speakers** action with an optional speaker-count
  hint (`num_speakers` or `min`/`max`).
- **Re-run on old jobs:** allowed while `audio_available`. Without audio → 409 `audio_gone`. Rename, merge and
  reassign still work on old jobs. A re-run keeps manual renames by mapping new clusters to old keys by turn overlap
  (Hungarian match on overlap seconds). Manual per-line reassignments are kept and flagged.
- **Retention:** the speakers step must run before `audio_retention_days = 0` deletes the audio. The runner already
  holds audio (`hold_audio`) until post-steps finish; reuse that.
- **Cancel/failure:** a failed speakers step never fails the job (`speakers.status = failed`, with an error). The
  transcript is unaffected.
- **Live (P3.5), dictation, `/v1`:** no diarization in P4. A `/v1` diarized response (OpenAI-style
  `response_format=diarized_json`) is a possible later stage, not planned here.
- **Compare (A/B re-runs):** speakers belong to the original job. An A/B run inherits them by time overlap only for
  display (no separate diarization).

### 4.3 Data model (idempotent migrations in `db.py` `SCHEMA` + `COLUMNS`)

```sql
-- raw diarization output, kept so re-alignment never needs the audio again
CREATE TABLE IF NOT EXISTS speaker_turns (
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  lane TEXT NOT NULL,              -- 'mono' | 'you' | 'others'
  start REAL NOT NULL, "end" REAL NOT NULL,
  key TEXT NOT NULL,               -- job-local: 's1', 's2', …, 'you'
  PRIMARY KEY (job_id, lane, start)
) WITHOUT ROWID;

-- one row per speaker in a recording
CREATE TABLE IF NOT EXISTS job_speakers (
  job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
  key TEXT NOT NULL,               -- 's1' … / 'you'
  lane TEXT NOT NULL,
  label TEXT,                      -- manual name for this recording only (NULL = use person or "Speaker N")
  person_id TEXT REFERENCES people(id) ON DELETE SET NULL,
  match TEXT,                      -- 'auto' | 'manual' | NULL
  match_score REAL,                -- cosine at auto match
  ordinal INTEGER NOT NULL,        -- "Speaker N" numbering + colour slot, by first appearance
  talk_sec REAL NOT NULL DEFAULT 0,
  model TEXT, dim INTEGER, centroid BLOB,   -- biometric: see 4.4; NULL after "Forget voices"
  PRIMARY KEY (job_id, key)
) WITHOUT ROWID;

-- people the owner names (address book of voices); P5 attendees link here later
CREATE TABLE IF NOT EXISTS people (
  id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL,
  is_me INTEGER NOT NULL DEFAULT 0,          -- at most one row (partial unique index)
  recognise INTEGER NOT NULL DEFAULT 0,      -- auto-match this person in new recordings
  recognise_ha INTEGER NOT NULL DEFAULT 0,   -- §5.2, separate opt-in
  consent_at TEXT,                           -- owner ticked "this person agreed" (or is me)
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS people_name ON people(name_key);

-- enrolled voiceprints (several per person: different mics/days)
CREATE TABLE IF NOT EXISTS voiceprints (
  id TEXT PRIMARY KEY,
  person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
  model TEXT NOT NULL, dim INTEGER NOT NULL, vec BLOB NOT NULL,
  source TEXT NOT NULL,            -- 'job' | 'sample'
  job_id TEXT,                     -- provenance only (no FK: deleting the job keeps the print unless asked)
  seconds REAL NOT NULL, created_at TEXT NOT NULL
);
```

- `segments` gains `speaker_key TEXT` (NULL = not diarized) and `speaker_manual INTEGER DEFAULT 0`. The existing
  `speaker` (`you`/`others`) stays as the **channel**, so old clients, exports and the refilter keep working.
- `jobs` gains `speakers_status TEXT` (`none|queued|running|done|failed|skipped`), `speakers_error`, `speakers_model`,
  `speakers_at`, `speakers_hint TEXT` (JSON).
- `segments_fts` gains nothing structurally. Its `speaker` column is written with the **display name** on (re)index,
  so search can filter by person later (P9).
- Display name resolution, one function used by API, exports, documents, MCP and search:
  `label` → `people.name` → (`you` → "You") → "Speaker N" (calls: "Others 1/2…" vs "Speaker N", see the open UI
  question).

### 4.4 Privacy and consent (voiceprints are biometric data)

- **Local only.** Vectors never leave the app DB: not in `/v1`, MCP, exports, documents, SSE payloads, logs, the
  run log or a Share link (P9). The API returns `has_voiceprint`/counts, never vectors.
- **Opt-in per person.** Enrolment is an explicit action. The first enrolment shows a one-time notice (wording by
  the designer, reusing the P9 consent pattern) and records `consent_at`. Auto-recognition only matches people with
  `recognise = 1`. Nobody is ever enrolled automatically.
- **Per-recording centroids** (`job_speakers.centroid`) are needed to enrol from a recording and to match an old
  recording after its audio is gone. They are deleted with the recording (CASCADE) and by **Forget all voices**.
  Whether to keep them at all after the speakers step is owner question 5.
- **Delete controls:** delete one voiceprint; delete a person (prints cascade; job speakers fall back to label or
  "Speaker N"); **Forget all voices** (all prints + all centroids, keeping names on recordings). Clear all history
  (`history.py`) wipes centroids with the jobs; whether it also wipes people/prints is owner question 12.
- **Not a security feature.** Speaker ID is never used to authorise anything (stated in the HA option and README).
- The DB is already `chmod 600` in the volume; no new secret.

### 4.5 Calls: You/Others + diarize Others + echo

- **Speakers:** L stays "You" (key `you`). R ("others") is diarized into `s1…sN`. With "several people around one
  mic" (A60) the L lane is diarized too, and the cluster matching the `is_me` voiceprint (or the largest) becomes
  "You".
- **Echo detection (A59), first and non-destructive.** For each kept L segment that overlaps R speech:
  1. **Audio test:** GCC-PHAT between L and R over the segment span, lag 0–500 ms. Echo when the peak coherence is
     high **and** L's level is explained by R's (estimated echo return ≥ a threshold).
  2. **Text test:** normalised token similarity between the L text and the overlapping R text ≥ 0.6.
  3. Both hold → `filtered = 1, filter_reason = "echo"`. It is counted in `hidden_you`, reversible via the existing
     hidden-lines UI and `POST /refilter`, and a new setting `echo_filter` (default on for `channels = 2`) switches it.
  4. Double talk (the owner speaks over the echo): the text test fails, so the line is kept.
- **Echo removal (optional, only if the spike shows detection misses too much):** a frequency-domain NLMS adaptive
  filter on L with R as the reference, run on the PCM before the mic lane is transcribed (offline, both full tracks
  are available and sample-aligned from the same MediaRecorder). Library options (`speexdsp`/`webrtc-audio-processing`
  Python bindings, BSD) only if wheels exist for arm64 and x86_64 Linux; otherwise numpy. This changes what Whisper
  hears, so it gets an A/B on F4 before shipping.
- P5's mini-app call recording produces the same two-channel job, so it inherits all of this.

### 4.6 API contract draft (to paste into `docs/API-CONTRACT.md` at S1, after the owner's answers)

```ts
// additive to Segment
interface Segment { /* … */ speaker_key?: string | null; speaker_name?: string | null; speaker_manual?: boolean; }
// additive to Job
interface Job { /* … */
  speakers: { status: "none" | "queued" | "running" | "done" | "failed" | "skipped";
              error: string | null; model: string | null; at: string | null;
              count: number | null;                     // speakers found
              hint: { num?: number; min?: number; max?: number } | null } ;
}
interface JobSpeaker {
  key: string; lane: "mono" | "you" | "others"; ordinal: number;   // colour slot + "Speaker N"
  name: string;                       // resolved display name
  label: string | null;               // per-recording rename
  person: { id: string; name: string; is_me: boolean } | null;
  match: "auto" | "manual" | null; match_score: number | null;
  talk_sec: number; segments: number;
  can_enrol: boolean;                 // centroid present and talk_sec ≥ minimum
}
interface JobDetail extends Job { speakers_list: JobSpeaker[]; }
interface Person { id: string; name: string; is_me: boolean; recognise: boolean; recognise_ha: boolean;
                   consent_at: string | null; voiceprints: { id: string; seconds: number; source: "job" | "sample";
                   job_id: string | null; created_at: string }[]; recordings: number; }
```

| Method | Path | Body | Returns / errors |
|---|---|---|---|
| POST | `/api/jobs` | new optional field `speakers: "auto" \| "off"`, `num_speakers`, `min_speakers`, `max_speakers` | as today |
| POST | `/api/jobs/{id}/speakers/run` | `{num?, min?, max?}` | 202 `Job`; 409 `not_done` / `audio_gone` / `running`; 422 bad hint |
| PATCH | `/api/jobs/{id}/speakers/{key}` | `{label?: string\|null, person_id?: string\|null}` | `JobSpeaker`; 404; 422 |
| POST | `/api/jobs/{id}/speakers/merge` | `{from: string[], into: string}` | `JobSpeaker[]` |
| PATCH | `/api/jobs/{id}/segments/{idx}/speaker` | `{key: string\|null}` (`"new"` creates a speaker) | `Segment` (marks `speaker_manual`) |
| GET/POST | `/api/people` | `{name, is_me?}` | `Person[]` / `Person`; 409 name exists |
| PATCH/DELETE | `/api/people/{id}` | `{name?, is_me?, recognise?, recognise_ha?, consent?: boolean}` | `Person` / 204 |
| POST | `/api/people/{id}/voiceprints` | `{job_id, key}` (enrol from a recording's speaker) or multipart `audio` (a sample) | `Person`; 409 `no_consent` / `too_short` / `audio_gone`; 422 |
| DELETE | `/api/people/{id}/voiceprints/{vid}` | | 204 |
| POST | `/api/voices/forget` | `{confirm: true}` | `{voiceprints: n, centroids: n}` |
| POST | `/api/people/{id}/match` | — | re-match this person across stored recordings by centroid; `{matched: n}` |

- Settings: `speakers_auto: boolean` (default per owner question 4), `speakers_min_sec` (60), `echo_filter: boolean`
  (true), `voice_match_threshold: number` (read-only, set from the spike), `voice_recognition: boolean` (false until
  the first enrolment).
- SSE `/api/events` topics: `job` (already exists) and new `people`.
- Exports and documents: names replace `You`/`Others` (`[MM:SS] Sara: …`), JSON adds `speaker_key`/`speaker_name`.
  The documents prompt rule extends to "lines carry speaker names; attribute statements, decisions and action-item
  owners to them; `You` is the owner". MCP `get_transcript` carries names; **no MCP tool exposes voiceprints**.
- Writes are behind the access password with the `check_origin` 403, like every console write.

---

## 5. Home Assistant options (evaluate; owner chooses whether to build)

### 5.1 Removing our own TTS reply as echo

Problem: a satellite in "continue conversation" mode, or a user barging in, can capture the reply our Speak listener
just produced, and Assist then transcribes the assistant's own words.

What we have: `wyoming_tts.py` synthesises the reply in the app, so we know its **PCM, text and send time**. The Assist
STT listener receives the next utterance in the same container.

Design (feasible, no worker change):
1. A small ring of the last replies (PCM at 16 kHz, text, end-of-send time), kept 60 s, in memory only.
2. When an Assist utterance arrives within 30 s of a reply's end: FFT cross-correlation of the utterance against the
   reply to find whether and where it appears (a few ms of CPU for 10 s × 30 s at 16 kHz).
3. Found with a high normalised peak → either **cut** the matched span (simplest, safe), or subtract with a short
   NLMS filter aligned at the lag (the room response makes plain subtraction leave residue).
4. Text guard after transcription: strip a leading run of words that fuzzy-matches the reply text.
5. Recent shows `echo: trimmed N s` (or `stripped N words`), so it can be checked in the console.

Timing: the satellite's playback start is unknown (network plus buffering, typically 0.2–2 s), so we search lags
instead of predicting them. Cost < 50 ms per utterance. Limits: replies played on another speaker (a media player)
still correlate if captured. A satellite with its own AEC (for example XMOS on the Voice PE) may already remove most
of it, so measure first. **LAPTOP REQUIRED:** capture 10–20 real utterances with replies on the owner's satellites
(`keep_in_history` on), run the detector offline, and report hit/miss. Build only if echo shows up in practice.

### 5.2 Recognising who is speaking to Assist

Feasible with the S0 embedder (CPU, ~20–60 ms for a 2–5 s utterance; measured in S0 step 6). Accuracy on 1–3 s
far-field commands will be lower than on recordings, so treat it as a **hint, never authentication**. Only people with
`recognise_ha = 1` are matched.

Latency budget: the far-field boost (#70) plus Whisper already take ~0.5–1.5 s per command. Embedding runs **in
parallel** with transcription, so it adds ≈ 0 to the critical path if it finishes before the transcript.

Delivery options (the Wyoming `transcript` event has no speaker field HA would use):

| Option | How | For | Against |
|---|---|---|---|
| D1 | Show it in the listener's Recent ("Sara · 0.81") | Zero risk; lets the owner judge accuracy first | Not used by HA |
| D2 (recommended next) | The LM Studio proxy (`lm_proxy.py`, ours) adds one system line ("The person speaking is probably Sara.") to the next chat request from HA within N seconds of that utterance | HA's LLM agent can personalise answers; no HA token, no HA change | Only when HA's conversation agent goes through our proxy; pairing utterance → chat by time (one household, low ambiguity) |
| D3 | Push to HA (REST sensor or MQTT, `sensor.last_speaker`) | Usable in HA automations | Needs a long-lived HA token stored in the app (a new secret) and LAN writes; later |
| D4 | Prefix the transcript ("[Sara] turn on …") | — | **Rejected:** breaks HA intent matching |

Recommendation: D1 in P4, then D2 if D1 shows usable accuracy. D3 only on request. Spike data: F5 plus Assist
captures (LAPTOP REQUIRED).

---

## 6. Web (options for ui-ux-designer; no UI decisions here)

Everything goes through the `design-review` skill (mockups in `design/whisper-ui/mockups/p4-*`, CURRENT vs NEW at
2560×1440 and 390×844, 2×, light and dark, one change at a time, `decisions.md` entries, owner yes/no before build).

Surfaces to design, with options to draw:
1. **Transcript labels**: today's `SpeakerChip` grows to N speakers. Options: a chip per paragraph (as today) vs a
   left gutter name column vs the **chat-bubble layout** (P4/P9 shared option). Colour palette of ~8 slots that pass
   contrast in light and dark (decision 52e's `Others` fix is the bar). Call jobs: "You" keeps its colour.
2. **Rename / assign**: click a chip → popover (rename for this recording; pick or create a person; "This is me";
   merge with…). Per-line reassign (keyboard accessible). How a rename shows across the page instantly.
3. **Speakers tab** on the transcript hub (reserved by 52c): list with colour, name, talk time and share, a play-sample
   button, auto-match badge and score, Merge, "Enrol this voice", and **Re-run speakers** with a count hint. The
   "audio gone" state.
4. **Status while running**: the transcript is usable at once; a small "Finding speakers…" state, then labels appear
   (SSE). Failed and skipped states.
5. **People & voices library**: home options per decision #52 open question (3): System → new "People & voices"
   tile vs inside Dictionary/Vocabulary vs a `People` nav item. Per person: name, is-me, recognise switches
   (recordings / Home Assistant), voiceprints with source and date, delete, "Find in past recordings".
6. **Enrol and consent**: enrol from a recording's speaker (primary) vs record a 30 s sample in a dialog. One-time
   consent notice; the "this person agreed" tick; **Forget all voices** with a confirm that states counts.
7. **Echo on calls**: how hidden echo lines are explained (reuse `HiddenLines` with an "echo" reason) and the
   `echo_filter` switch placement.
8. **History**: a person filter or column (optional); search hits show the speaker name.
9. **Home Assistant**: the Recent column for the recognised speaker and echo trims; the `recognise_ha` switch.
10. **Phone 390**: speaker chips and the rename popover at 390 px; the Speakers tab as a list.

Open naming question for the designer to mock both ways: on calls, unnamed people are "Others 1/2" or "Speaker 1/2".

---

## 7. Stages, owners and estimates

Pipeline per stage: architect → (ui-ux-designer where UI) → backend-dev / frontend-dev → **qa-engineer** →
**code-reviewer** → fixes → `make redeploy-app` + `make verify-live` → commit → tracker update (one-line counts to
the owner) → README → Docker cleanup. tech-lead coordinates S1–S5.

| Stage | What | Agents | Machine | Estimate |
|---|---|---|---|---|
| **S0 Spike** | §3: spike image, fixtures (synthetic built in Docker), candidate runs, review sheets, `docs/plans/P4-SPIKE-RESULTS.md`, recommendation | backend-dev (harness), qa-engineer (runs, review sheets), architect (decision write-up) | Mac (CPU runs); **LAPTOP REQUIRED** (laptop CPU and RTX 4070 runs, Assist captures for §5) | 3–4 d + owner review of sheets |
| S0b Owner decisions | Answers to §9; contract frozen | architect | — | — |
| **S1 Backend core** | Schema, `speakers.py` (engine wrapper with a fake for tests), post-step queue, alignment, labels, rename/merge/reassign, re-run, exports/documents/MCP names, search re-index, contract text | backend-dev | Mac | 4–5 d |
| S1b Word timestamps *(only if S0 says so)* | `word_timestamps` in `worker/worker.py` and `worker/cuda/transcribe.py`, contract field `words[]`, word-level split | backend-dev | Mac (native worker); **LAPTOP REQUIRED** (CUDA build, worker suite in the image, `--force-recreate`, **Docker Hub `:latest` push**, digest + size in HANDOFF, image sanitised) | 2–3 d |
| **S2 Design** | §6 mockups (can start during S1) | ui-ux-designer | Mac | 2–3 d + owner reviews |
| **S3 Web** | Transcript labels, rename/merge/reassign, Speakers tab, running states | frontend-dev | Mac | 3–4 d |
| **S4 Fingerprints** | people/voiceprints API, enrol from a job, auto-match, Forget all voices, library UI, consent | backend-dev + frontend-dev | Mac | 3 d |
| **S4b Names from introductions** (A87, owner 12 Nov) | After transcription + diarization, the local text model reads the first minutes per speaker for self-introductions ("I'm Jon", "معكم أحمد") and stores a **suggested** name per speaker (never applied automatically: hosts often introduce others). The speaker chip shows "Speaker 2 said 'I'm Jon' — use 'Jon'?" with Use / Dismiss; Use = the normal rename. Fake text model in tests; one owner-approved local run. Fixture: LUP-692 (Jon introduced by the hosts; hosts name each other). | backend-dev + frontend-dev | Mac | 1–1.5 d |
| **S5 Call echo** | Detector + `echo` filter reason + setting; optional NLMS removal behind an A/B | backend-dev | Mac (F4 fixture) | 2–3 d |
| S6 HA options *(owner's choice)* | §5.1 trim and/or §5.2 D1 (+ D2) | backend-dev; frontend-dev for Recent | Mac build; **LAPTOP REQUIRED** live check with `make ha-test` + real satellites | 2–3 d |
| S7 GPU diarization *(only if S0 fails on CPU)* | Worker `/diarize` (CUDA), app routing + GPU sharing, CPU fallback | backend-dev | **LAPTOP REQUIRED** (build only per the compose rule, recreate, Docker Hub push) | 3–4 d |
| S8 Close-out | Full QA on real recordings, owner test batch, tracker rows A47/A59/A60/A77 + P4 row, README, HANDOFF | qa-engineer, code-reviewer | Mac + laptop pull/redeploy | 1–2 d |

Core path (S0–S5, S8): **~18–24 working days**, plus owner review time. Optional S1b/S6/S7 add 2–4 days each.
LAPTOP-B pulls and redeploys after each committed stage (`git pull --ff-only`, `make redeploy-app`, `make verify-live`).

---

## 8. Testing strategy (all in Docker)

- **Unit (app, `make test`):** a deterministic `FakeDiarizer` (turns from a fixture JSON) so the pipeline, alignment,
  rename/merge/reassign, re-run key mapping, display-name resolution, exports/documents/MCP names, search re-index,
  retention and Forget-all are tested without a model. Alignment edge cases: a straddling segment, a gap, overlap,
  `turbo-ar` 30 s blocks, Parakeet parts, A/B runs.
- **Engine tests (real model, small):** 2–3 synthetic clips generated from our TTS voices (committed as small opus
  files, ≤ 1 MB total, no real voices) assert the speaker count and ≥ 90% word accuracy. They are marked so a
  `SKIP_SPEAKER_MODEL=1` build skips them, like `SKIP_EMBED_MODEL`.
- **Echo fixtures:** synthetic L = owner-free TTS speech + R convolved with a room impulse at −20 dB with a 120 ms lag,
  plus a double-talk case. Assert that the echo lines are hidden and the double-talk line is kept. Add a regression
  set next to `app/tests/data/farfield/`.
- **Privacy tests:** no vector in any API/export/MCP/SSE/log output (grep the payloads for a known vector's bytes and
  base64); delete cascades; consent required (409); Forget all counts.
- **API/integration:** each route's 404/409/422; `check_origin`; access password; SSE `people` topic.
- **Web (vitest + Playwright in `whisper-asr-tools`):** chips and palette contrast, rename popover, merge, reassign,
  Speakers tab states, library, consent and forget dialogs, 2560 and 390 in both themes; provider routes stubbed as
  always.
- **E2E QA (qa-engineer):** an isolated app instance (never the owner's data). The owner's real recordings from
  `~/Downloads` (F1–F4 once provided): run, rename, enrol, a second recording auto-matched, re-run keeps renames,
  documents show names, echo hidden on F4, speed recorded. **HA (LAPTOP REQUIRED):** `make ha-test` extended with a
  reply-echo utterance and a recognised-speaker case.
- **Worker (only S1b/S7):** worker suites on the Mac and in the CUDA image; the image check (new files present, no
  `.env`/tokens/IPs) before the Docker Hub push.

---

## 9. Risks and trade-offs

| Risk | Mitigation |
|---|---|
| CPU diarization too slow on 1–2 h meetings in Docker Desktop | Post-step never blocks "done"; the spike measures it; S7 GPU route as an escalation |
| Accuracy on Arabic, far-field rooms, overlapping talk | Measured separately in S0; manual rename/merge/reassign always available; a count hint on re-run |
| Segment-level labels wrong when one Whisper segment spans two people | S0 step 7 measures it; S1b word timestamps if needed |
| `turbo-ar` timings are estimates (30 s blocks) | Alignment uses the estimated sentence times; QA checks; flag in the UI if poor |
| Audio deleted after 7 days, so no re-run | Speakers step runs right after transcription; centroids allow later matching without audio |
| Biometric data of people who did not consent | Opt-in enrolment, consent tick, local only, delete controls, no auto-enrol; owner question 5 |
| Licence surprises (NC, gated weights) | Verified on official cards in S0; NC models excluded; README attribution |
| Torch in the app image (if C2) | Owner OK on size before adopting; C1 preferred |
| Echo removal changes what Whisper hears | Detection-and-hide first (non-destructive); removal only after an A/B |
| HA speaker ID mistaken for security | Hint only; documented; never gates actions |
| Two sessions editing the same files (`runner.py`, `Transcript.tsx`, `wyoming_*`) | Claim the area in HANDOFF "Who works on what" before S1/S3/S6 |

Rejected alternatives: whisperX as the pipeline (it would replace our chunking, routing and language logic); the
Sortformer v1 offline model (NC licence); a cloud diarization API (privacy, paid); host-native CoreML/MPS by default
("Docker only"); putting names inside the existing `segments.speaker` column (breaks the channel semantics, refilter
and old clients).

---

## 10. Owner questions (short, with recommendations)

1. **Recordings for the spike:** `~/Downloads` has only one recording now. Can you add a 2-person conversation (Arabic or
   mixed), a 3–6 person meeting, a call recorded with headphones and one without, and two short clips of just your
   voice? *Recommended: yes. Locally made TTS-voice conversations are added for exact scoring.*
2. **Model downloads for the spike** (~50 MB for the small ONNX set, ~1 GB if pyannote is included; pyannote needs a
   Hugging Face account to accept its terms once). *Recommended: approve both; you accept the pyannote terms.*
3. **Where it runs:** CPU inside the app container (same on Mac and laptop) vs the GPU workers. *Recommended: CPU in
   the app; GPU only if the spike shows CPU is too slow.*
4. **Automatic or on request:** find speakers on every finished upload/recording/link longer than 1 minute? *Recommended:
   yes automatically, off for API, dictation and Home Assistant; Re-run always available.*
5. **Voiceprints:** opt-in per person with a "this person agreed" tick, local only, never exported. Keep each
   recording's speaker fingerprints so old recordings can be matched later? *Recommended: yes to both, with Forget
   all voices.*
6. **Calls:** split "Others" into people, and split your own side only when you tick "several people around one mic"?
   *Recommended: yes.*
7. **Echo on calls:** hide echo lines first (reversible); real echo cancellation only if hiding misses too much?
   *Recommended: yes.*
8. **HA, own reply as echo:** evaluate with real captures on the laptop, build only if it shows up? *Recommended: yes.*
9. **HA, who is speaking:** show it in the listener's Recent first, then pass it to the assistant through our LM Studio
   proxy; never use it for security; no HA token. *Recommended: yes (D1, then D2).*
10. **Word-level timestamps** from both workers (a worker change plus a Docker Hub push): decide after the spike?
    *Recommended: yes, decide after the spike.*
11. **Where the People & voices list lives:** System tile, inside Dictionary, or its own nav item. *Recommended: the
    designer mocks all three; you pick.*
12. **Clear all history:** should it also forget enrolled voices? *Recommended: no. A separate Forget all voices; Clear
    all history removes only the per-recording fingerprints with the recordings.*

---

Sources (licence and speed claims to re-verify in S0):
[pyannote community-1 card](https://huggingface.co/pyannote/speaker-diarization-community-1) ·
[sherpa-onnx diarization models](https://csukuangfj.github.io/sherpa/onnx/speaker-diarization/models.html) ·
[Streaming Sortformer v2 mirror](https://hf-cn0.pages.dev/nvidia/diar_streaming_sortformer_4spk-v2) ·
[Nemotron 3 Diarization article](https://www.unite.ai/sv/nvidia-releases-nemotron-3-diarization-open-weight-speaker-model/) ·
[senko](https://github.com/narcotic-sh/senko) ·
[OpenWhispr local diarization](https://openwhispr.com/blog/local-speaker-diarization)
