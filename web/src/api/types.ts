// Mirrors docs/API-CONTRACT.md exactly.
/** "fetching" = a link job downloading its audio (change 36); it is not in the queue until the download ends. */
export type JobStatus = "queued" | "running" | "done" | "failed" | "cancelled" | "fetching";
export type Lang = "ar" | "en" | "auto";

export interface DocFile {
  kind: "srs" | "translation";
  format: "html" | "pdf";
  name: string;
  url: string;
  /** "" when the copy to the host folder failed (BUG-13); then `copy_error` says why. */
  host_path: string;
  copy_error?: string;
  /** Change 13: the document's own title (from its title comment). */
  title?: string | null;
  /** The run's document language; absent on older data = "en". */
  lang?: "en" | "ar";
}

/**
 * P3.8 · S5 (change 38): one clean-up of a finished transcript. The original segments are never touched; a
 * clean-up is a second copy, and `mode` is which copy the exports and documents use (docs/API-CONTRACT.md).
 */
/**
 * Change 46: the producer of the copy on screen, **frozen at run time** — a later settings change never
 * rewrites the attribution of an existing copy. `model_label` is the backend's own label (and falls back
 * to `model`), `at` the run's own ISO time.
 */
export interface CleanupCopy {
  run_id: string | null;
  source: TextModelSource | null;
  provider_id: string | null;
  model: string | null;
  model_label: string | null;
  at: string | null;
  sec: number | null;
  lines_changed: number;
  words_changed: number;
  /** Change 46g: the transcript this copy was written from, when the backend knows it ("Large-v3"). */
  transcript_model?: string | null;
  /**
   * Change 46d (`notready`): the backend's own answer to "can this model still run here?"; absent/null =
   * unknown, so the page never claims a model is gone on its own.
   */
  ready?: boolean | null;
  reason?: string | null;
}

/** Change 46d: why the copy on screen is out of date — one sentence per cause. */
export type CleanupStaleReason = "edits" | "transcript" | "filter";

/** Change 46d (A3): one attempt, metadata only; kept for the life of the job. */
export interface CleanupRun {
  id: string;
  status: "running" | "done" | "failed" | "cancelled" | "stale";
  source: TextModelSource | null;
  model: string | null;
  model_label: string | null;
  started_at: string | null;
  finished_at: string | null;
  batches: number;
  failed_batches: number;
  lines_changed: number;
  error: string | null;
}

/**
 * Stage A: the **newest** clean-up run's own producer, published beside the stored copy's
 * `provider`/`model`. The two can disagree — the copy is frozen when a run replaces it, while these name the
 * run that is running (or that just finished) — so the per-run picker describes **this** run, never the copy.
 */
export interface CleanupLatestRun {
  model: string | null;
  provider: TextModelSource | null;
  /** `null` when the payload carried no status (or one this version does not know). */
  status: "running" | "done" | "failed" | "cancelled" | "stale" | null;
}

/** Change 46c: what the picker hands to a run. `provider_id` only for the cloud. */
export interface TextModelPick {
  source: TextModelSource;
  model: string;
  provider_id?: string | null;
}

export interface Cleanup {
  /** `stale`: the original gained saved line edits after this run (P3.8 · S6). */
  status: "running" | "done" | "failed" | "stale" | "cancelled";
  /** 0–1: batches_done / batches (1 when done). */
  progress: number;
  batches: number;
  batches_done: number;
  failed_batches: number;
  lines_changed: number;
  words_changed: number;
  provider: TextModelSource | null;
  model: string | null;
  /** A failed run's own sentence; it starts with "Clean up failed — the original transcript is unchanged." */
  error: string | null;
  sec: number | null;
  created_at: string;
  /** The job's stored switch (D9). The view itself always opens on Original (D8). */
  mode: "original" | "cleaned";
  /** P3.8 · S6: true iff `status === "stale"` (the backend also sends it on its own). */
  stale?: boolean;
  /** P3.8 · S6: how many original lines were edited after this run ("3 lines edited since the clean-up"). */
  lines_edited: number;
  /** Change 46: the stored copy's own producer, frozen at run time (null when there is no copy). */
  copy?: CleanupCopy | null;
  /** Change 46d: why the copy is out of date; null when it is current. */
  stale_reason?: CleanupStaleReason | null;
  /** Change 46d: the count behind the `filter` sentence ("2 hidden lines were shown"). */
  stale_count?: number;
  /** Change 46d: the lines edited since the copy was made, for the `edited` marks on the original side. */
  edited_idx?: number[];
  /**
   * Stage A1: the per-run model pick needed more memory than this card has, so the run is risky. Optional —
   * an older payload sends neither field and the view simply says nothing.
   */
  risk?: boolean;
  /** The worker's own sentence about that risk, printed verbatim next to the picker (`null` when none). */
  warning?: string | null;
  /**
   * Stage A: the newest run's own producer and status. Absent on an older payload, and the view then falls
   * back to `provider`/`model` (which describe the copy on screen).
   */
  run?: CleanupLatestRun | null;
  /** Change 46d (A3): the run log; `GET …/cleanup` sends the newest 10, the job payload does not have to. */
  runs?: CleanupRun[];
  /** Change 46d (A5): every run retained for this job, the current one included. */
  runs_total?: number;
}

/** P3.8 · S6 (change 39): what `PATCH /api/jobs/{id}/segments/{idx}` answers — the old text, for Undo. */
export interface SegmentEdit {
  idx: number;
  previous: string;
  text: string;
}

/**
 * P3.8 · S6 (change 40): a term Whisper got wrong that the owner fixed by hand, waiting in the
 * Dictionary tab (change 51 split it out of Wording). Nothing is added until the owner presses Add
 * (`status=pending`).
 */
export interface VocabCandidate {
  id: string;
  term: string;
  /** What Whisper wrote (the corrected term's original spelling), when the backend sends it. */
  from: string | null;
  job_id: string | null;
  filename: string | null;
  /** The segment's start, so the row can link to `#/job/{id}?t=…`. */
  t: number | null;
  /** Saved edits of the same pair ("3 edits"). */
  edits: number;
  score: number;
  /** One line around the fix, for the row's quoted context. */
  context: string | null;
  created_at: string;
}

/** A cleaned line, aligned with `Segment` by `idx`; the backend also sends the word diff for "Show changes". */
export interface CleanedSegment extends Segment {
  changed: boolean;
  /** Changed runs, in order, each with the word(s) it replaced. */
  changed_words: { was: string; now: string }[];
}

export interface JobDocuments {
  status: "none" | "running" | "done" | "failed";
  error: string | null;
  files: DocFile[];
  provider_label?: string | null;
  model?: string | null;
  /** Document A type (10c): requirements, meeting notes, or both. */
  doc_type?: "srs" | "notes" | "mixed" | null;
  generated_at?: string | null;
}

export interface Job {
  id: string;
  filename: string;
  /** P8.1: `dictation` = a /v1 call that carried `X-Dictation-Id` (a dictation take); `homeassistant` = a Wyoming take. */
  source: "upload" | "record" | "api" | "mcp" | "link" | "homeassistant" | "dictation" | "meeting";
  size_bytes: number;
  audio_sec: number | null;
  language_req: Lang;
  language: string | null;
  /** 2a: whether `language` was auto-detected or chosen by the user. #68: `model` = Auto on Turbo · Arabic dialects (Arabic). */
  language_source?: "detected" | "chosen" | "model" | null;
  /** Bug batch: "unsure" when the Auto vote fell back (default language / ar-en lean); else null. */
  language_confidence?: "unsure" | null;
  prompt: string;
  status: JobStatus;
  progress: number;
  eta_sec: number | null;
  chunks_done?: number;
  chunks_total?: number | null;
  queue_position: number | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  processing_sec: number | null;
  speed_x: number | null;
  segment_count: number;
  audio_available: boolean;
  documents: JobDocuments;
  worker_id?: string | null;
  worker_label?: string | null;
  channels?: 1 | 2;
  /** P3.5: owner-flagged moments. */
  marks?: { t: number; note: string }[];
  /** P3.7: the local model that produced the transcript ("turbo" | "large-v3"). */
  model?: string | null;
  /** Change 27b: a 2-channel job whose mic (You) side had no real speech. */
  mic_note?: "no_speech" | null;
  /** Every job: lines kept out of the transcript (fillers, silence, stretched spans); "Hidden lines: N". */
  filtered_count?: number;
  /** Change 27b: kept-out (filtered) lines per speaker (2-channel jobs only; null otherwise). */
  hidden_count?: { you: number; others: number } | null;
  /**
   * P3.8 · S4 (change 36): a job fetched from a link. `source_url` is the link the owner pasted; the
   * `fetch_*` fields carry the download that runs before the job joins the queue.
   */
  source_url?: string | null;
  /** The site's display name as the backend resolved it ("YouTube", "Direct audio"…). */
  site?: string | null;
  /** The download phase: pending → downloading → done | failed | cancelled. */
  fetch_status?: "pending" | "downloading" | "done" | "failed" | "cancelled" | null;
  /** 0–1, the same scale as `progress`. */
  fetch_progress?: number | null;
  fetch_bytes?: number | null;
  fetch_total?: number | null;
  /** P3.8 · S5 (change 38): the clean-up of this transcript, when one exists. */
  cleanup?: Cleanup | null;
  /** P11 (#57b): the model the job asked for ("parakeet-v2") — `model` is the one that ran the most audio. */
  model_requested?: string | null;
  /** How a translation or a Parakeet fallback was served ("… is English only — transcribed with large-v3"). */
  model_note?: string | null;
  /** P11: Parakeet was asked for and some audio ran on the fallback Whisper model (`timeout` is Home Assistant's). */
  fallback_reason?: "not_english" | "timeout" | "unavailable" | null;
  /** P11 (#57g): a vocabulary/prompt existed and a Parakeet chunk could not take it. */
  vocab_skipped?: "parakeet_no_prompt" | "turbo_ar_no_prompt" | "cohere_no_prompt" | null;
  /** #68: the line timings were spread over ~30 s blocks (true iff the transcript is Turbo · Arabic dialects'). */
  timestamps_approximate?: boolean;
  /** `translate` when the job translated to English (absent on an older backend = transcribe). */
  task?: "transcribe" | "translate" | null;
  /** P11: what ran how much, in order of first use; only for a job that asked for Parakeet. `model` is a key. */
  model_parts?: ModelPart[] | null;
  /** P6 (#67d): null / false on a job that ran locally. */
  cloud_provider?: CloudProviderId | null;
  cloud_model?: string | null;
  cloud_sent_sec?: number | null;
  cloud_requests?: number | null;
  /** Estimate in USD (list price × audio sent); null = no known price. */
  cost_usd_est?: number | null;
  /** The model gave no segment timestamps: lines are placed within about 30 s. */
  timestamps_approx?: boolean;
  /** The worker that was asked for (null = the default). */
  worker_requested?: string | null;
  /** P9 (79-10, #82-6): the note this recording belongs to (`part` of `parts`); null = none. Absent on an older server and on SSE `job` events. */
  note?: JobNote | null;
  /** P6 review W8: why a cloud job failed (null on a local job or an older backend; then the text is matched). */
  error_code?: CloudErrorCode | null;
  /** P6 review W8: a queued cloud job waits for the provider until this time (epoch seconds; null = not waiting). */
  cloud_wait_until?: number | string | null;
  /** P4 (docs/API-CONTRACT.md "Speakers"): the who-spoke step after `done`; absent on an older backend. */
  speakers?: JobSpeakers;
  /** P5: when the recording started (ISO with offset); null = not sent. */
  recorded_at?: string | null;
  /** P5: the meeting summary (full meeting = GET …/meeting); absent on an older backend and on SSE `job` events. */
  meeting?: JobMeeting | null;
}

// ---------- P5 meetings, calendars, action items (docs/API-CONTRACT.md "P5") ----------
export type Platform = "meet" | "teams" | "zoom" | "webex" | "facetime" | "other";
export interface JobMeeting { id: string; title: string | null; platform: Platform | null; attendees: number; open_action_items: number }
export interface Attendee {
  id: string; name: string; email: string | null; is_self: boolean; is_organizer: boolean; invited: boolean;
  response: "accepted" | "tentative" | "declined" | "none" | null; attended: boolean | null; attended_sec: number | null;
  source: "calendar" | "apple" | "platform" | "manual"; speaker_key: string | null; talk_sec: number | null;
}
export interface CalendarEvent {
  account_id: string; uid: string; starts_at: string; ends_at: string; title: string; platform: Platform | null;
  has_conference: boolean; all_day: boolean; attendees: { name: string; email: string | null }[];
}
export interface Meeting {
  id: string; job_id: string; title: string | null; starts_at: string | null; ends_at: string | null; platform: Platform | null;
  detected_app: string | null; match: "manual" | "client" | "auto" | "suggested" | null; event: { account_id: string; uid: string } | null;
  attendees: Attendee[]; candidates?: CalendarEvent[];
}
/** S7 (#80-11 / #80-12): names from the meeting's own transcript file. `offset_sec` is added to a file time to get the
 * recording time; `lines` only when the job has no P4 speakers. */
export interface NameRow {
  speaker_key: string; label: string; name: string | null; attendee_id: string | null; confidence: "high" | "unsure" | null;
  share: number | null; candidates: { name: string; share: number }[];
}
export interface NamesProposal {
  entries: number; names: string[]; offset_sec: number; aligned: boolean; mapping: NameRow[]; lines: { idx: number; name: string }[];
  silent: { id: string; name: string }[];
}
export interface ActionItem {
  id: string; job_id: string; meeting_id: string | null; text: string; assignee_id: string | null; assignee_name: string | null;
  status: "open" | "done"; due: string | null; t_sec: number | null; origin: "manual" | "document" | "notes"; position: number;
  created_at: string; updated_at: string; done_at: string | null;
}
export interface CalendarAccount {
  id: string; kind: "ics" | "google" | "microsoft"; network: "internet" | "home"; label: string; account_hint: string;
  status: "ok" | "syncing" | "reauth" | "error" | "waiting"; last_sync: string | null; last_error: string | null;
  /** P12: who holds the sign-in; `device` names the desktop for device rows. Optional: older servers omit them. */
  held?: "server" | "device"; device?: string | null; scopes?: string[];
}

/** P4: the speakers post-step of a job. `skipped` errors: "off" | "no_engine" | "audio_gone"; `failed`: a class name. */
export interface JobSpeakers {
  status: "none" | "queued" | "running" | "done" | "failed" | "skipped";
  error: string | null;
  model: string | null;
  at: string | null;
  count: number | null;
  hint: { num?: number; min?: number; max?: number; mic_multi?: boolean } | null;
}

/** P4: one speaker of a recording (ordinal = "Speaker N" and its colour slot; you = 0). */
export interface JobSpeaker {
  key: string;
  lane: "mono" | "you" | "others";
  ordinal: number;
  name: string;
  label: string | null;
  person: { id: string; name: string; is_me: boolean } | null;
  match: "auto" | "manual" | null;
  match_score: number | null;
  talk_sec: number;
  segments: number;
  can_enrol: boolean;
  /** Why `can_enrol` is false: too little speech, no fingerprint (Find speakers again), or no fingerprint and no audio. */
  enrol_block: null | "short" | "no_fingerprint" | "audio_gone";
  /** This speaker's person has a voiceprint from this recording ("Remember voice" done). */
  remembered: boolean;
  /** A87: a name heard in a self-introduction, only suggested (Use / Dismiss). */
  suggestion: { name: string; quote: string } | null;
}

/** P4: a person the app can name (voiceprints are never sent, only their metadata). */
export interface Person {
  id: string;
  name: string;
  is_me: boolean;
  recognise: boolean;
  recognise_ha: boolean;
  consent_at: string | null;
  recordings: number;
  voiceprints: { id: string; seconds: number; source: "job" | "sample"; job_id: string | null; created_at: string }[];
}

/** S4: one suggestion from "Find in past recordings" (`person` = who that speaker is linked to now, if anyone). */
export interface VoiceMatch {
  job_id: string;
  filename: string;
  key: string;
  name: string;
  talk_sec: number;
  score: number;
  person: { id: string; name: string } | null;
}

/** P11: one model's share of a Parakeet-requested job. */
export interface ModelPart {
  model: string;
  audio_sec: number;
  chunks: number;
}

export interface Segment {
  idx: number;
  start: number;
  end: number;
  text: string;
  /** Change 14: two-channel call recordings. */
  speaker?: "you" | "others" | null;
  /** Only with GET /api/jobs/{id}?include_filtered=1 (decision 21). */
  filtered?: boolean;
  filter_reason?: "silent" | "filler" | "call_long_span" | "echo" | null;
  /** P4: present once speakers were found ("s1"…, or "you" on a call). */
  speaker_key?: string;
  speaker_name?: string;
  /** P4: the owner moved this line by hand (tagged "moved"). */
  speaker_manual?: boolean;
}

/** P3.8 · S2 (change 34): the quiet/whispered speech boost. */
export type QuietMode = "auto" | "off" | "always";
/** boost = gain applied · loud = nothing to correct · noisy = refused · off = setting off · none = not measured. */
export type QuietReason = "loud" | "noisy" | "none" | "off" | "boost";
export interface JobQuiet {
  /** dB added to the whole recording (0 when nothing was boosted). */
  gain_db: number;
  /** Speech level before/after the boost. dBFS, or linear RMS if the backend sends 0–1 (see lib/quiet.ts). */
  rms_before: number;
  rms_after: number;
  /** How much quieter the background is than the speech (dB); null = no background to measure (clean). */
  snr_db: number | null;
  /** Loudest sample of the recording (dBFS). */
  peak: number;
  reason: QuietReason;
  mode: QuietMode;
  /** The gain was capped by the clipping guard (the peak would have gone over −1 dBFS). */
  limited?: boolean;
}

export interface JobDetail extends Job {
  segments: Segment[];
  /** P3.8 · S2: what the quiet-speech boost did; null/absent when the backend has no measurement. */
  quiet?: JobQuiet | null;
  /** P3.8 · S5 (change 38): the cleaned copy, when a clean-up finished. Never replaces `segments`. */
  segments_cleaned?: CleanedSegment[] | null;
  /** P4: the recording's speakers (empty until found). */
  speakers_list?: JobSpeaker[];
  /** P4 S5 (78-9): hidden lines with reason "echo"; null on mono jobs. */
  echo_count?: number | null;
  /** Echo lines the detector found, hidden or not (with "Hide call echo" off they stay in the transcript). */
  echo_found?: number | null;
}

// ---- P3.7 (change 26): local model choice, A/B compare, fresh-Mac setup.
// The backend is still landing; these mirror the planned shapes (see the mock) and degrade when absent.
/**
 * P11: `parakeet-v2` is the English-only Parakeet TDT 0.6B v2 (CUDA worker only). #68: `turbo-ar` is Whisper Turbo ·
 * Arabic dialects (CUDA worker only, Arabic only) — per job and in Compare, never in Final / Live (settings refuse it).
 */
export type ModelKey = "turbo" | "large-v3" | "parakeet-v2" | "turbo-ar" | "cohere";
export interface DownloadState {
  status: "idle" | "running" | "done" | "failed" | "cancelled";
  bytes: number;
  total: number;
  error: string | null;
  /** Which model the download is for (P3.7: more than one model can be downloaded). */
  model_id?: string | null;
  /** #68 (CUDA worker, additive): the step while `running`; a `failed` state keeps the step it failed in. */
  phase?: "downloading" | "verifying" | "converting" | null;
  /** #68: why a `failed` download failed. */
  code?: "download_failed" | "checksum_mismatch" | "conversion_failed" | string | null;
  /** #68: whole seconds the conversion has run (live while `converting`). */
  elapsed_s?: number | null;
}
export interface WorkerModel {
  key: ModelKey;
  model_id: string; // "mlx-community/whisper-large-v3-mlx", "large-v3" (CUDA worker)
  /** Display name (Mac and CUDA: "whisper-large-v3-turbo" / "whisper-large-v3"). */
  name?: string;
  size_bytes: number;
  installed: boolean;
  /** Resident on the GPU right now (the CUDA worker keeps one model loaded). */
  loaded?: boolean;
  download?: DownloadState | null;
  /** Measured live delay with this model (seconds), when known. */
  live_delay_sec?: number | null;
  /**
   * #48 (26 Oct 2026): what "Remove from disk" deletes, and why it may not right now. Optional: a worker
   * that does not report them leaves the row with the plain Download state (never an estimate).
   */
  disk_mb?: number | null;
  can_remove?: boolean;
  /** The worker's own sentence (`In use — it unloads after 5 minutes idle.`) when `can_remove` is false. */
  remove_reason?: string | null;
  /** The machine-readable half of that refusal: `in_use` | `transcribing` | `downloading`. */
  remove_blocked_reason?: string | null;
}
/** P11: the Parakeet row's extra keys from the CUDA worker (`/health` → `models[]`, echoed by `/api/workers`). */
export interface ParakeetRowInfo {
  /** "whisper" | "parakeet" on a worker that knows P11; absent on an older worker. */
  engine?: string;
  /** null = every language; ["en"] = English only. */
  languages?: string[] | null;
  licence?: string | null;
  /** Where Parakeet runs: `auto` = short clips on the processor, longer ones on the graphics card; `mlx` = the Mac's GPU (P11 S1b). */
  provider?: "cuda" | "cpu" | "auto" | "mlx" | null;
  cpu_max_audio_s?: number | null;
}
/**
 * One model as a worker lists it in `/health` (`models`, also echoed by `/api/workers` → `models`).
 * Note the ids are the worker's own: the MLX repo on the Mac, "large-v3-turbo"/"large-v3" on the CUDA worker.
 */
export interface WorkerModelRow {
  id: string;
  name: string;
  /** Downloaded on the worker's disk. */
  present: boolean;
  /** Resident in GPU memory right now (the CUDA worker keeps one loaded). */
  loaded: boolean;
  /** Bytes on disk (measured when present, expected when not) — may be null on old workers. */
  size_bytes: number | null;
  /** The worker's own default when the request names no model. */
  default: boolean;
  /** The worker accepts a download request for it (allowlist). */
  downloadable?: boolean;
  /** #48: bytes on disk and whether they may be removed now, with the worker's own sentence (see WorkerModel). */
  disk_mb?: number | null;
  can_remove?: boolean;
  remove_reason?: string | null;
  remove_blocked_reason?: string | null;
  /** P11 (additive): engine / languages / licence on every row, provider on the Parakeet row. */
  engine?: ParakeetRowInfo["engine"];
  languages?: ParakeetRowInfo["languages"];
  licence?: ParakeetRowInfo["licence"];
  provider?: ParakeetRowInfo["provider"];
  cpu_max_audio_s?: ParakeetRowInfo["cpu_max_audio_s"];
  /** #68 (additive): takes a word list; made on the worker; a verified download is kept and only needs converting. */
  promptable?: boolean;
  converted?: boolean;
  convertible?: boolean;
}

/** `POST /api/workers/{id}/models/{model_id}/unload` → the worker's own answer (200 also when not resident). */
export interface UnloadResult {
  ok?: boolean;
  unloaded?: string | null;
  was_loaded?: boolean;
  freed_mb?: number | null;
}

/** `DELETE /api/workers/{id}/models/{model_id}` → the worker's own answer (the files are gone). */
export interface ModelRemoveResult {
  ok?: boolean;
  removed?: string | null;
  freed_mb?: number | null;
  freed_bytes?: number | null;
}
export type VariantStatus = "queued" | "running" | "done" | "failed" | "cancelled";
export interface Variant {
  model: ModelKey;
  status: VariantStatus;
  progress: number;
  eta_sec: number | null;
  processing_sec: number | null;
  speed_x: number | null;
  error: string | null;
  segments?: Segment[];
}

export interface Health {
  status: "healthy" | "degraded" | "worker_offline";
  error?: "worker_offline" | "worker_auth" | "model_not_found" | "worker_not_setup" | null;
  worker: {
    online: boolean;
    backend?: "mlx" | "cuda" | "cpu";
    model_present?: boolean | null;
    model_id?: string | null;
    busy?: boolean;
    error?: string | null;
    suggested?: { model_id: string; size_bytes: number; reason: string } | null;
    last_restart_at?: string | null;
    restart_note?: string | null;
    download?: DownloadState | null;
    /** P3.7: the local models this worker knows (installed or downloadable). */
    models?: WorkerModel[] | null;
    /** P3.7: where models are saved, and whether that is LM Studio's folder. */
    models_dir?: string | null;
    lmstudio?: boolean | null;
    /** P3.7: "missing" when the native worker's Python environment isn't installed (fresh Mac). */
    setup?: "ready" | "missing" | null;
    model_loaded: boolean;
    device: string;
    runtime: string;
    /** The configured model (what the worker would load on the next job). */
    model: string;
    /**
     * The model actually on the GPU right now, or null when nothing is loaded. Optional: older
     * backends omit it, so the UI falls back to `model`.
     */
    loaded_model?: string | null;
    model_path: string;
    dtype: string;
    active_mem_bytes: number;
    peak_mem_bytes: number;
    total_mem_bytes: number;
    /** What those bytes are: "vram" (CUDA worker) or "unified" (MLX, Mac RAM). Optional: older backends omit it. */
    mem_kind?: "vram" | "unified" | null;
    /** GPU model, e.g. "NVIDIA GeForce RTX 4070 Laptop GPU" (CUDA worker only). */
    gpu_name?: string | null;
    idle_unload_min: number;
    last_used_at: string | null;
    uptime_sec: number;
  };
  app: { uptime_sec: number; version: string };
  queue: { waiting: number; running: number };
  limits: { max_upload_mb: number };
  decoding: string;
  workers_ready?: number;
  /** P3.8 · S4 (change 36): the yt-dlp version inside the app container; shown in the link dialog's footer. */
  ytdlp_version?: string | null;
  /** P3.8 · S5: what this machine can do with text models, without any request. */
  features?: { builtin_text_model: boolean; cloud_text_model: boolean; text_model_source: TextModelSource };
}

export interface Stats {
  today: { audio_sec: number; jobs: number; failed: number };
  throughput: { median_speed_x: number | null; window_jobs: number };
  speed_series: { t: string; speed_x: number }[];
}

/** P3.8 · S5 (change 37): where the text model runs. One at a time. */
export type TextModelSource = "lmstudio" | "ollama" | "builtin" | "cloud";
/** One source button: can this machine run it at all, and why not. No request is made for it. */
export interface TextModelSourceInfo {
  id: TextModelSource;
  label: string;
  available: boolean;
  reason: string | null;
}
/** GET /api/textmodel: the saved choice, whether it can work right now, and the four sources. No request. */
export interface TextModelState {
  source: TextModelSource;
  /** The local source's URL (null for builtin/cloud). */
  base_url: string | null;
  /** The model id ("" = not chosen yet). */
  model: string;
  provider_id: string | null;
  cloud_allowed: boolean;
  cleanup_auto: boolean;
  /**
   * #54: the one saved "Unload Whisper while cleaning up" setting, whichever source is selected. Optional:
   * a backend older than #54 answers only the Built-in's own `builtin.unload_whisper`.
   */
  unload_whisper?: boolean | null;
  /** A64: the thinking level per task; `thinking_support` says whether the saved source takes one. */
  thinking?: Record<ThinkingTask, ThinkingLevel>;
  thinking_support?: ThinkingSupport;
  /** #56n4: an LM Studio token is saved (the value itself is never answered). */
  lmstudio_token_set?: boolean;
  /** Review W3: the `host:port` the token is bound to (it is only ever sent there), and whether that is the current LM Studio Base URL. */
  lmstudio_token_host?: string | null;
  lmstudio_token_applies?: boolean;
  /** Translate with (13 Dec): Whisper speech translate, or the text model; `same` = the Text model above. Optional: an older backend has none. */
  translate_engine?: "text" | "whisper";
  translate_source?: "same" | "lmstudio" | "ollama" | "cloud";
  /** Used when `translate_source` is not `same` ("" = not chosen yet). */
  translate_model?: string;
  /** Can a clean-up run with this configuration right now (before any detection). */
  ready: boolean;
  reason: string | null;
  sources: TextModelSourceInfo[];
}
/**
 * #54: whether this local server can load/unload a model through its own API (LM Studio 0.4.0+ exposes
 * `/api/v1/models`; an older one 404s, so its models are only ever the ones the owner loaded by hand).
 * `supported` is null for a backend that does not report it at all — never read as "old".
 */
export interface TextModelResidency {
  supported: boolean | null;
  loaded: boolean | null;
  model: string | null;
}
/**
 * GET /api/textmodel/models?source=: one source detected on demand (a local HTTP GET, the worker's cached
 * health, or the provider's model list). Never called on page load for the cloud source.
 */
export interface TextModelProbe {
  source: TextModelSource;
  available: boolean;
  running: boolean;
  /** #61c: `size_bytes` when the server publishes it (null otherwise). */
  models: { id: string; name: string; context_tokens: number | null; loaded: boolean | null; size_bytes?: number | null }[];
  /** The human sentence when nothing answers ("No answer from host.docker.internal:1234 — is the local server on?"). */
  detail: string | null;
  cached: boolean;
  fetched_at: string;
  source_kind: "local" | "worker" | "provider";
  base_url?: string;
  /** #54: the server's residency API, when it reports one (LM Studio 0.4.0+). */
  residency?: TextModelResidency | null;
  /**
   * #56n4: LM Studio answered 401/403 — `refused` (a token is saved and it was refused) or `required` (none is
   * saved and the server wants one). Absent when the server took the call.
   */
  auth?: "refused" | "required";
  info?: {
    available?: boolean;
    installed?: boolean;
    model?: string | null;
    path?: string | null;
    loaded?: boolean;
    idle_unload_min?: number;
    size_bytes?: number | null;
    runtime?: string | null;
    error?: string | null;
  };
  provider_id?: string;
  provider_label?: string;
}
/** The write side of PUT /api/textmodel — every field optional, saved on change. */
/** A64 (clean-up batch): how much a text model "thinks", per task. `auto` = the request exactly as before. */
export type ThinkingTask = "cleanup" | "translate" | "edit" | "assistant" | "summaries" | "documents";
export type ThinkingLevel = "auto" | "off" | "low" | "medium" | "high";
export type ThinkingSupport = "yes" | "no" | "unknown";

export interface TextModelPatch {
  /** A64: a partial `{task: level}` (one task at a time). */
  thinking?: Partial<Record<ThinkingTask, ThinkingLevel>>;
  source?: TextModelSource;
  base_url?: string;
  model?: string;
  provider_id?: string;
  cloud_allowed?: boolean;
  cleanup_auto?: boolean;
  /** #44/#46c: the Built-in's own card key ("3b" | "7b") — the Built-in's model is not the shared `model`. */
  builtin_model?: string;
  unload_whisper?: boolean;
  builtin_n_ctx?: number;
  /** #56n4: write-only; `""` clears it. Never read back — the state says only `lmstudio_token_set`. */
  lmstudio_token?: string;
  translate_engine?: TextModelState["translate_engine"];
  translate_source?: TextModelState["translate_source"];
  translate_model?: string;
}
/** POST /api/textmodel/test: the only call that costs anything, and only when the owner presses Test. */
export interface TextModelTest {
  ok: boolean;
  source: TextModelSource;
  model: string;
  /** Seconds the round trip took. */
  sec: number;
  error: string | null;
}
/**
 * #49: where a custom model comes from. Hugging Face is the only adapter in v1 — `ModelScope` is a
 * `Coming soon` card in the dialog, never a value this app sends.
 */
export type CustomModelSource = "hf";
/**
 * POST /api/textmodel/custom/inspect — resolve a repository and list its single-file GGUFs. Nothing is
 * downloaded. `repo` is an id (`owner/name`) or a `huggingface.co` address (optionally `/tree/<rev>`); the
 * worker normalises it and pins a commit, so the console never parses it into a request of its own shape.
 */
export interface CustomInspectInput {
  source?: CustomModelSource;
  repo: string;
  revision?: string | null;
}
/**
 * POST /api/textmodel/custom/model — add the chosen file and start its download. It answers **202** when a
 * download really started and **200** when the entry already existed or another download is running (the
 * worker's `warning` then rides in `builtin.custom.warning` and no progress line appears).
 */
export interface CustomAddInput {
  source?: CustomModelSource;
  repo: string;
  file: string;
  /** The commit the repository was resolved to at step 2 (49f: the entry is pinned, never `main`). */
  revision?: string | null;
  /** 49c: the required tick. A real boolean — the app refuses anything else with 422. */
  licence_ack: boolean;
}

export interface Settings {
  audio_retention_days: number | null; // null = never; 0 = right after transcription
  transcript_retention_days: number | null;
  document_retention_days: number | null;
  model_idle_unload_min: number;
  default_language: Lang;
  /** Drop Whisper's filler/hallucination lines ("Thanks for watching" etc.). Default on. */
  filler_filter?: boolean;
  /** P4 S5 (78-10): on calls, hide mic lines that repeat the call audio (reason "echo"). Default on. */
  echo_filter?: boolean;
  /** P4 (78-10): find speakers by itself on uploads, recordings and links of at least `speakers_min_sec`. Default on / 60. */
  speakers_auto?: boolean;
  speakers_min_sec?: number;
  /** P4: a speaker engine is installed on this server (read-only). */
  speakers_engine?: boolean;
  /** P9 (79-12): make a note for every finished console recording. Default on; absent on an older server. */
  notes_auto_create?: boolean;
  /** #84: draft My notes from the owner's own lines after a recording. Default on; absent on an older server. */
  notes_auto_draft?: boolean;
  /** P3.5 Live transcription defaults. */
  live_default?: boolean;
  live_latency?: "faster" | "balanced" | "accurate";
  /** P3.7: default model for final transcripts and for Live. */
  final_model?: ModelKey;
  live_model?: ModelKey;
  /** P11 (#57d): what runs when a recording asked for Parakeet is not English. Default "large-v3". */
  parakeet_fallback_model?: "large-v3" | "turbo" | "cohere";
  /** P11: read-only English bar (0.8) the routing uses; returned for the copy. */
  parakeet_min_en_prob?: number;
  /** P3.8 · S2 (change 34): quiet/whispered speech boost. "auto" = only when the background is clean. */
  quiet_boost?: QuietMode;
  /** Target speech level the boost aims for (linear RMS 0–1; 0.1 = −20 dBFS). */
  quiet_target_rms?: number;
  /** Never boost more than this (dB). */
  quiet_max_gain_db?: number;
  /** Only boost when the background is at least this much quieter than the speech (dB). */
  quiet_min_snr_db?: number;
  /** Read-only: an app-wide access password is set. The secret is never returned. */
  access_password_set?: boolean;
  /** Read-only (A76): `network` when anyone on the LAN can reach the app (APP_BIND not loopback, or the HTTPS proxy runs). */
  app_published?: "local" | "network";
  /** P3.8 · S4 (change 36): "From a link" import with yt-dlp inside the app. Off hides the entry. */
  import_enabled?: boolean;
  /** Caps for a link import (minutes / megabytes); the backend enforces them too. */
  import_max_minutes?: number;
  import_max_mb?: number;
  /**
   * P3.8 · S5 (change 37): the text model that cleans up (and translates) a transcript. Read here, written
   * only through `PUT /api/textmodel` (which validates them).
   */
  text_model_source?: TextModelSource;
  text_model_base_url?: string;
  /** The model id ("" = none chosen yet; Built-in ignores it). */
  text_model_name?: string;
  /** Cloud only: a saved providers row (null = the first usable one). */
  text_model_provider_id?: string | null;
  text_model_cloud_allowed?: boolean;
  /** P3.8 · S5: clean up automatically after a transcript. Off by default (D8: manual); never cloud. */
  cleanup_auto?: boolean;
  /**
   * P3.8 · S7 (change 41): the app-wide meaning-search switch. Off by default; the Search page turns it on
   * when the owner presses `Build index`, because the backend refuses a build with a 409 until it is set.
   */
  search_semantic?: boolean;
  /** The embedding model baked into the image; only names in the image's allowlist are accepted. */
  search_embed_model?: string;
  /** P6 (#67b): the worker new uploads, recordings and links use when none is picked (null = the local default). */
  job_default_worker?: string | null;
  /** P8.1 (#72-2): "Keep dictation history". Default true; off keeps the takes already stored. */
  dictation_history?: boolean;
  /** P8.1 item 5 (#76-3): the console master "Live preview" switch. Default true; off = every preview open is refused. */
  dictation_live_preview?: boolean;
  /** #92: note templates, replaced as a whole on PUT (<= 20). Absent on an older server. */
  note_templates?: NoteTemplate[];
}
/**
 * The write side of `PUT /api/settings`. The access password is write-only: it lives here, never on
 * `Settings`, so a read response can never be mistaken for something that carries the secret.
 */
export type SettingsWrite = Partial<Omit<Settings, "access_password_set">> & {
  /** 8–200 characters, no leading/trailing whitespace. Never logged or stored client-side. */
  access_password?: string;
  /** `true` removes the password (the app is open on the LAN again). Not both fields in one request. */
  access_password_clear?: true;
  /** Far-field boost (#70): the Home Assistant card's switch. */
  wyoming_enhance?: boolean;
};
export interface RetentionDryRun {
  would_delete: { audio: number; transcripts: number; documents: number };
}

export interface JobList {
  items: Job[];
  next_cursor: string | null;
}

export interface JobQuery {
  /** P8.1: only this source / hide this source, applied server-side before paging (#72-1: History hides dictation). */
  source?: Job["source"];
  exclude_source?: Job["source"];
  q?: string;
  status?: JobStatus | "";
  language?: string;
  since?: string;
  limit?: number;
  cursor?: string;
}

// ---- P3.8 · S3 (change 35): search across transcripts. POST /api/search (docs/API-CONTRACT.md).
/** P3.8 · S7 (change 41): how a snippet was found. An older backend omits it, which reads as `word`. */
export type SearchVia = "word" | "meaning";
export interface SearchHit {
  job_id: string;
  filename: string;
  created_at: string;
  language: "ar" | "en" | null;
  model: string | null;
  /** Audio length, for the group meta ("26:14"); null when the audio was deleted. */
  audio_sec: number | null;
  /** Seconds into the recording ("13:32") — the jump target. */
  start: number;
  /** Segment index: unique per recording, unlike `start` (2-channel segments can share one). */
  idx?: number | null;
  /** The channel ("you" / "others"), or the display name on a recording with speakers (P4). */
  speaker: string | null;
  /** The line, HTML-escaped, with `<mark>…</mark>` around every match (never any other markup). */
  snippet: string;
  /** This snippet's bm25 (negative; lower = better). */
  score: number;
  /** Matching segments in this recording — all of them, not just the ≤ 3 snippets sent. */
  matched: number;
  /** P3.8 · S7: `meaning` for a line found by closeness, not words. Absent = `word` (#35). */
  via?: SearchVia | null;
}
/**
 * P3.8 · S7: what the meaning layer did for this request. `used: false` carries the reason, so the page can
 * say "word matches only for now" without waiting for the index status.
 */
export interface SearchSemantic {
  used: boolean;
  /** How many indexed paragraphs the query was compared against (only when used). */
  indexed?: number;
  reason?: "off" | "building" | "none" | "error";
}
export interface SearchResponse {
  /** Flat: up to 3 snippets per recording, best first; the page groups them by `job_id`. */
  hits: SearchHit[];
  /** Matching segments across every recording and page. */
  total: number;
  /** How many recordings match. */
  recordings: number;
  /**
   * P3.8 · S7: how many of those matches came from meaning. The count line reads `· 5 by meaning`.
   * Optional: an older backend omits it (the page then counts the loaded `via: "meaning"` hits).
   */
  by_meaning?: number;
  /** P3.8 · S7: whether the meaning layer answered, and why not. */
  semantic?: SearchSemantic | null;
  took_ms?: number;
  /** Pages recordings, not snippets; null on the last page. */
  next_cursor: string | null;
}
export interface SearchQuery {
  q: string;
  /**
   * P3.8 · S7 (change 41): `"meaning"` asks for the hybrid word + meaning list. Omitted (or `"words"`)
   * is exactly the #35 word search — the switch cannot change the old result by accident.
   */
  mode?: "words" | "meaning";
  language?: "ar" | "en";
  since?: string;
  include_filtered?: boolean;
  /** 1..50, pages recordings. */
  limit?: number;
  cursor?: string;
  /** "Show N more in this recording": every match for this recording, best first. */
  job_id?: string;
  /** Snippets per recording for that request (3..50; the page's initial request sends the default 3). */
  per_recording?: number;
  /** P4: only this speaker's lines — a person id, `you` or `unnamed` (word search only; 422 with `mode=meaning`). */
  speaker?: string;
}

// ---- P3.8 · S7 (change 41): the local meaning index. GET /api/index/status + build/stop/delete.
export type IndexState = "none" | "building" | "ready" | "error";
/** The embedding index that powers "Search by meaning". Every field is normalised by lib/localIndex.ts. */
export interface IndexStatus {
  state: IndexState;
  /** Recordings embedded so far (ready: all of them). The backend may send this as `jobs`. */
  recordings: number;
  /** Paragraph vectors stored (the backend may send this as `chunks`). */
  paragraphs: number;
  /** Bytes on disk (the backend may send this as `size_bytes`). */
  bytes: number;
  /** When the last build finished (ISO); null when never built. */
  built_at: string | null;
  /** 0–1. `done` of `total` recordings (what the strip prints as `41% · 120 of 300`). */
  progress: number;
  done: number;
  total: number;
  /** The embedding model's display name ("local multilingual"). */
  model: string | null;
  /** The model's size on disk, bytes. */
  model_bytes: number | null;
  /** A failed build's own sentence ("the database is out of space"). */
  error: string | null;
  /** Optional: seconds left, when the backend can estimate it (the strip otherwise estimates from progress). */
  eta_sec?: number | null;
  /**
   * P3.8 · S7: `false` when `search_semantic` is off for this app — the backend refuses a build with a
   * 409, so pressing `Build index` turns the feature on first (it is local and free).
   */
  enabled?: boolean;
}

export type ProviderKind = "anthropic" | "openai" | "opencode_zen" | "opencode_go" | "openai_compatible";
export interface Provider {
  id: string;
  kind: ProviderKind;
  label: string;
  base_url: string | null;
  model: string;
  has_key: boolean;
  key_hint: string | null;
  is_default: boolean;
  enabled: boolean;
  last_test: { ok: boolean; at: string; error: string | null } | null;
}

export interface ProviderInput {
  kind: ProviderKind;
  label?: string;
  base_url?: string | null;
  model?: string;
  api_key?: string;
  is_default?: boolean;
}

/** `POST /api/providers/check` and `POST /api/textmodel/lmstudio-token/check` (A65): a typed key, checked, never saved. */
export interface KeyCheck {
  ok: boolean | null;
  code?: "key_rejected" | "unreachable" | "unexpected" | "not_checkable" | "accepted" | "refused";
  message?: string;
}

export interface ProviderModel {
  id: string;
  display_name: string;
  context_tokens: number | null;
  recommended: boolean;
  price?: string | null; // only if the API ever returns it
  /** Change 37: the local server has this model resident right now ("Loaded" badge). */
  loaded?: boolean;
}
export interface ProviderModels {
  models: ProviderModel[];
  fetched_at: string;
  source: "live" | "cache" | "builtin";
}

export type PromptKind = "srs" | "translation";
export interface DocPrompt {
  kind: PromptKind;
  text: string;
  is_default: boolean;
  updated_at: string | null;
  locked_suffix: string;
  /** The owner's edit is in use and the shipped default changed since it was saved. */
  default_changed?: boolean;
  /** The new default (present when default_changed). */
  default_text?: string | null;
}
export interface PromptVersion {
  n: number;
  text: string;
  created_at: string;
  is_current: boolean;
}

/** P6 (#67): `cloud` = Groq / OpenAI speech-to-text with the owner's key. Audio leaves the machine. */
export type WorkerKind = "native" | "openai_compatible" | "cloud";
/** P6: a cloud row adds `no_key` (key cleared) and `rate_limited` (until `cloud.rate_limited_until`). */
export type WorkerStatus = "ready" | "busy" | "offline" | "model_missing" | "auth_failed" | "not_set_up" | "no_key" | "rate_limited";
export type CloudProviderId = "groq" | "openai";
export type CloudErrorCode = "cloud_auth" | "cloud_quota" | "cloud_unavailable" | "cloud_no_key" | "cloud_refused" | (string & {});
/** P6-2: the `cloud` block of a cloud worker (no network on a status poll). */
export interface WorkerCloud {
  privacy_note: string;
  /** The catalogue's list price per hour of audio; null for a free-text model. */
  usd_per_hour: number | null;
  /** "segment" = line timestamps; "approx" = pieces of about 30 s. */
  timestamps: "segment" | "approx";
  deprecated?: boolean;
  /** Epoch seconds of the last Test (null = never tested). */
  last_test_at: number | null;
  /** Epoch seconds of the last request that worked (a job); with `last_test_at` it decides "untested". */
  last_ok_at?: number | null;
  /** Epoch seconds the provider said to come back (only while rate limited). */
  rate_limited_until: number | null;
}
/** `GET /api/workers/cloud/catalogue` (static, no network). */
export interface CloudCatalogueModel {
  id: string;
  segments: boolean;
  translate: boolean;
  prompt: boolean;
  max_sec: number | null;
  usd_per_hour: number | null;
  min_billed_sec: number;
  deprecated?: boolean;
}
export interface CloudCatalogueProvider {
  id: CloudProviderId;
  label: string;
  base_url: string;
  region: string;
  max_upload_mb: number;
  format: string;
  privacy_note: string;
  models: CloudCatalogueModel[];
}
export interface CloudCatalogue {
  providers: CloudCatalogueProvider[];
}
export interface WorkerInfo {
  id: string;
  name: string;
  kind: WorkerKind;
  url: string;
  has_token: boolean;
  token_hint: string | null;
  model: string | null;
  is_default: boolean;
  enabled: boolean;
  builtin: boolean;
  status: WorkerStatus;
  device: string | null;
  model_line: string | null;
  latency_ms: number | null;
  last_seen_at: string | null;
  /**
   * P7: this worker manages its own models per request (native MLX, or the CUDA worker). Optional: older
   * backends omit it, so it reads as false and only native workers get model management.
   */
  models_capable?: boolean;
  /** The models the worker reported (optional: a plain OpenAI-compatible server has none). */
  models?: WorkerModelRow[] | null;
  /** #68: the worker's own download state from its last probe (`phase`, `code`, `elapsed_s`, ...), or null. */
  download?: DownloadState | null;
  /**
   * BUG-12: false when the worker can never run on this host (the builtin "This Mac" MLX row on Linux), with
   * `reason: "not_this_platform"`. Optional: older backends omit it, which reads as available.
   */
  available?: boolean;
  reason?: string | null;
  /** P6: the provider of a cloud row ("groq" | "openai"); null for every other kind. */
  provider?: CloudProviderId | null;
  /** P6: only on a cloud row. */
  cloud?: WorkerCloud;
  /** P6: a free-text cloud model outside the catalogue (create/update answers only). */
  warning?: string;
}
export interface Routing {
  fallback: "wait" | "next_ready";
}
export interface WorkerInput {
  name: string;
  kind: WorkerKind;
  /** Ignored for a cloud worker (derived from the provider). */
  url: string;
  token?: string;
  model?: string | null;
  is_default?: boolean;
  /** P6: cloud only. */
  provider?: CloudProviderId;
  /** P6: copy the saved Documents OpenAI key server-side (OpenAI cloud worker only). */
  key_from_provider?: string;
}
export interface WorkerTest {
  ok: boolean;
  latency_ms: number | null;
  models?: string[];
  device?: string | null;
  error?: string | null;
}
/**
 * Owner decision 2026-10-27: `POST /api/workers/{id}/dashboard-ticket`. The worker trades the one-time ticket in
 * `dashboard_url` for an HttpOnly session cookie and redirects to `/`, so the token never reaches the console.
 */
export interface WorkerDashboardTicket {
  dashboard_url: string;
  /** Seconds the ticket stays redeemable (~60). It is single-use. */
  expires_in: number;
  worker: { id: string; name: string };
}

// ---- #50 S2: the remote-worker setup wizard (POST /api/workers/setup + the 1 s progress poll).
/** `nvidia` is the CUDA/Docker worker; `mac` is the Python/MLX worker. */
export type WorkerSetupTarget = "nvidia" | "mac";

/** What `POST /api/workers/setup` answers once: the code and the one command printed for the other machine. */
export interface WorkerSetupCreated {
  id: string;
  target: WorkerSetupTarget;
  name: string;
  /** The pairing secret shown once (`KITE-7M42`); never the worker token. */
  code: string;
  expires_at: string;
  expires_in_s: number;
  app_url: string;
  command: string;
  plain_http: boolean;
  /** The server's own plain-HTTP-on-the-LAN sentence. */
  note: string;
}

export interface WorkerSetupStep {
  n: number;
  name: string;
  state: "done" | "current" | "pending" | "failed" | string;
  detail: string | null;
}

/** `GET /api/workers/setup/{id}`: the card renders this and never derives a step itself (50i). */
export interface WorkerSetupProgress {
  id: string;
  target: WorkerSetupTarget;
  name: string;
  phase: string;
  step: number;
  steps: WorkerSetupStep[];
  detail: string | null;
  pct: number | null;
  log_tail: string[];
  elapsed_s: number;
  machine: Record<string, string> | null;
  worker: { id: string; name: string; url: string | null; status: string } | null;
  /** The server's own sentence, on `failed` / `cancelled` / `expired`. */
  error: string | null;
  expires_at: string;
  expires_in_s: number;
}

// ---- Change 27a (decision 29): host helper + "This machine" card. GET /api/host, POST /api/host/actions.
export type HostWorkerState = "ready" | "not_set_up" | "setting_up" | "stopped" | "error";
export type HostActionKind = "detect" | "setup" | "start" | "stop" | "restart" | "uninstall" | "start_gpu" | "stop_gpu" | "restart_gpu";
export type HostActionStatus = "queued" | "running" | "done" | "failed" | "cancelled";
export interface HostActionRef {
  id: string;
  action: HostActionKind;
  status: HostActionStatus;
}
export interface HostInfo {
  helper: { online: boolean; last_seen: string | null };
  os: string | null;
  chip: string | null;
  memory_bytes: number | null;
  /** "unknown" until the helper has run once. */
  platform: "darwin" | "linux" | "unknown";
  lmstudio: { found: boolean; path: string | null };
  models: WorkerModel[];
  existing_env: { path: string; ok: boolean } | null;
  gpu: { vendor: string; name: string; docker_gpu: boolean } | null;
  mode: "full" | "app-only";
  worker: { state: HostWorkerState; detail: string | null; worker_id: string | null };
  action: HostActionRef | null;
}
export interface HostActionStep {
  key: string;
  label: string;
  /** "pending" | "running" | "done" | "failed" | "skipped" (unknown values show as pending). */
  status: string;
}
export interface HostAction extends HostActionRef {
  steps: HostActionStep[];
  error: string | null;
  /** Last 20 lines of the action log ("" when none). */
  log_tail: string | null;
}

// ---- P3.8 · S1 (change 33): the Vocabulary card. GET/POST/PATCH/DELETE /api/vocabulary.
export interface VocabularyTerm {
  id: string;
  term: string;
  /** Optional hint shown under the term ("person · en"). */
  kind: string | null;
  lang: string | null;
  note?: string | null;
  /** Off = saved but not sent in the prompt. */
  enabled: boolean;
  /** Where the term came from ("manual", "import", …) — export-only. */
  source?: string | null;
  weight?: number | null;
}
export interface VocabularyList {
  /** List order = prompt order. */
  terms: VocabularyTerm[];
  /** Characters of the term block only (never the owner's own prompt). */
  chars_used: number;
  /** Character cap for the term block (550). */
  budget: number;
  /** Ids of the enabled terms past the cap (Whisper does not receive them). */
  omitted: string[];
  /** The `vocabulary_on` setting: false = no terms are sent and `chars_used` is 0. */
  on: boolean;
}
export interface VocabularyInput {
  term: string;
  kind?: string | null;
  lang?: string | null;
  enabled?: boolean;
}
export interface VocabularyPatch {
  enabled?: boolean;
  /** Soft delete so `Undo` can restore the row. */
  deleted?: boolean;
}
export interface VocabularyImportResult {
  added: number;
  /** The backend reports the count as `skipped_count` and the reasons as a `skipped` list. */
  skipped?: number | unknown[];
  skipped_count?: number;
  terms?: VocabularyTerm[];
}

// ---- P3.8 · S4 (change 36): transcribe from a link. GET /api/link/resolve + POST /api/jobs/from-url.
/** Why a link can't be imported; the dialog's copy lives in lib/link.ts (`errorCopy`). */
export type LinkErrorCode =
  | "invalid_url"
  | "unsupported"
  | "removed"
  | "signin_required"
  | "bot_check"
  | "too_long"
  | "too_large"
  | "no_audio"
  | "network"
  /** 403: link import is off in Settings. */
  | "link_disabled"
  /** 429: the app already has its maximum number of fetches running. */
  | "too_many"
  /** 507: no room on disk for the download. */
  | "no_space"
  /** 422 from the API's own URL validation (over 4,096 characters). */
  | "url_too_long"
  /** 503: the image has no yt-dlp. */
  | "unavailable"
  | "unknown";
/** What a link resolves to before the owner commits to it. */
export interface LinkPreview {
  /** "YouTube", "Vimeo", "SoundCloud", "Direct audio", or the host. */
  site: string;
  title: string;
  duration_sec: number | null;
  /** An estimate: `filesize_approx`, not a measurement (direct files are exact). */
  bytes_approx: number | null;
  audio: boolean;
}
export interface LinkJobInput {
  url: string;
  /** #82-2: put the recording into this note as its next part. */
  note_id?: string;
  language?: Lang;
  prompt?: string;
  model?: string | null;
  worker_id?: string | null;
}

// ---- P8 · S1 (change 43): clear all history. GET /api/history/summary + GET/POST /api/history/clear.
/** What a clear would remove: the row and the confirm read it before anything is deleted. */
export interface HistorySummary {
  /** P9 (79-11): notes a clear removes when `include_notes` is ticked. Absent on an older server. */
  notes?: number;
  jobs: number;
  recordings: number;
  transcripts: number;
  documents: number;
  bytes: number;
}
/** "idle" = nothing cleared yet, "running" = polling, "done" = finished, "failed" = stopped part-way. */
export type HistoryClearState = "idle" | "running" | "done" | "failed";
export interface HistoryPerKind {
  recordings: number;
  transcripts: number;
  documents: number;
}
/** The 202 answer to POST /api/history/clear (`started: false` = a clear was already running). */
export interface HistoryClearStart {
  started: boolean;
  summary: HistorySummary;
}
/** GET /api/history/clear — the live progress behind the bar and the counts. */
export interface HistoryClearStatus {
  state: HistoryClearState;
  /** Items deleted so far across all three kinds (recordings + transcripts + documents) — the bar's numerator. */
  done: number;
  /** All items to delete (recordings + transcripts + documents) — the bar's denominator, not a recording count. */
  total: number;
  per_kind: HistoryPerKind;
  bytes_freed: number;
  /** Why it stopped, for the red line — set when `state` is "failed". */
  error: string | null;
  started_at: string | null;
  finished_at: string | null;
}

// ---- P8 · S4 (change 42i): the Dictation setup card. GET/POST /api/dictate.
/** One step of a dictation action; `label` is what the card renders, verbatim. */
export interface DictateStep {
  key: string;
  label: string;
  status: "pending" | "running" | "done" | "failed";
}
/** The helper's statuses: `queued` until its loop picks the request up (about a second), then running, then one of the terminal three. */
export type DictateActionStatus = "queued" | "running" | "done" | "failed" | "cancelled";
/** The latest dictation action: what the card shows as Installing…/Removing… and, on failure, as Error. */
export interface DictateAction {
  id: string;
  /** The helper's own name ("dictate_enable", "dictate_uninstall"…). */
  action: string;
  status: DictateActionStatus;
  steps: DictateStep[];
  error: string | null;
  /** `GET /api/dictate/actions/{id}` only: the last lines of the installer's own log, so a run is visible live. */
  log_tail?: string | null;
}
export interface DictateShortcuts {
  dictate: string | null;
  translate: string | null;
  /**
   * P8.1 item 3 (#74): "Edit selection" (`chords.edit`; default Mac `Ctrl+Alt+E`, Linux `Meta+Alt+E`). Optional:
   * an older helper/app does not publish it, and then the row says "Not set".
   */
  edit?: string | null;
  /**
   * P8.1 item 4 (#75-2): "Ask assistant" (`chords.assistant`; default Mac `Ctrl+Alt+A`, Linux `Meta+Alt+A`).
   * Optional like `edit`: an older app does not publish it, and then the card has no fourth row.
   */
  assistant?: string | null;
}
/** GET /api/dictate: what is installed on the host, plus the newest installer action. */
export interface DictateInfo {
  /** From the host helper's own file; "unknown" until it has looked. */
  platform: "linux" | "darwin" | "unknown";
  helper: { online: boolean };
  installed: boolean;
  version: string | null;
  running: boolean;
  autostart: boolean;
  /**
   * The shortcut in force on this machine — a chord (`"Meta+Alt+D"`) **or a single key in storage spelling**
   * (`"RightCtrl"`, `"RightAlt"`, `"RightMeta"`), exactly as on the Mac. Display this.
   */
  shortcuts: DictateShortcuts;
  /**
   * The stored chords — always chords, never a single key: this is what the editor sends back, because the API
   * refuses a single key as a chord (422). Additive and may be absent (an older helper, or the Mac); when it is,
   * treat it as equal to `shortcuts`.
   */
  chords?: DictateShortcuts;
  /** `kbuildsycoca6` is available, so a recorded chord can be registered. */
  kde_ok: boolean;
  /** The host helper can open KDE's shortcut editor (the manual fallback). */
  kde_settings?: boolean;
  /** The address the dictation app posts to (remembered at install time). */
  app_url: string | null;
  /** ISO-639-1 code for the second key's translation; always a string, "en" by default. */
  translate_target: string;
  /** Design #48 C2: the mode in force; on the Mac both are always offered (Carbon hot keys give press + release). */
  shortcut_mode?: "hold" | "toggle";
  hold_available?: boolean;
  /** Who holds the chords now. G2-S1 adds `"app"` on the Mac (the app registers its own Carbon hot keys). */
  chords_owned?: "listener" | "kde" | "app" | "none";
  /**
   * G2-S1 (docs/plans/P8-MAC-PLAN.md, ASSUMED until the installer lands): the Mac app's own permissions.json, published
   * only while its `pid` is the running app; null on Linux and while the app is not running.
   */
  permissions?: DictatePermissions | null;
  /**
   * #58f (ASSUMED until G2-S1/GS-6 publish it): dictate.conf's CLEANUP / CLEANUP_STYLE / CLEANUP_TIMEOUT_SEC, so the
   * card can show the read-only Clean up row. Absent = an installer that does not publish it (the row is hidden).
   */
  cleanup?: DictateCleanup | null;
  /**
   * P8.1 item 4 (contract "Settings and shortcut"): `dictate.json` publishes `assistant.enabled`, so a client hides
   * the ⌃⌥A key (and the card its fourth row) when the owner turned the assistant off. Absent = on.
   */
  assistant?: { enabled: boolean } | null;
  /**
   * P8.1 item 5 (contract "Streaming preview" → Built at S1): `master` = the console switch (`dictation_live_preview`),
   * `enabled` = the app's own `PREVIEW` from `dictate.json` (null = an app without the key, too old to preview).
   * Absent on an older backend (the card hides its Live preview row).
   */
  preview?: { master: boolean; enabled: boolean | null } | null;
  /**
   * P8.1 item 6 (#77-3): published by the app only while its APP_URL is another server — present and non-null = the
   * remote card; absent (an older app) or null = this machine. `reachable` null = unknown (no chip); `auth: "key"` =
   * it signs in with a (paired) key.
   */
  remote?: { reachable: boolean | null; auth?: "key" | "password" | "open" | null } | null;
  action: DictateAction | null;
}
export type DictatePermission = "granted" | "denied" | "not_determined" | "not_needed" | "unknown";
export interface DictatePermissions {
  microphone: DictatePermission | null;
  accessibility: DictatePermission | null;
  /** Only needed for a #59 single key (CGEventTap), in either Shortcut mode. Not published yet: the Mac app adds it. */
  input_monitoring?: DictatePermission | null;
  /** G2-S1: macOS needs the app restarted before a just-granted permission takes effect. */
  restart_needed?: boolean;
}
export interface DictateCleanup {
  mode: "off" | "on" | "translate-only";
  /** P8.1 item 2 (#73): `auto` = the app's Style is "Per app" (the server picks the tone from the console's rules). */
  style: "light" | "standard" | "formal" | "casual" | "plain" | "auto";
  timeout_sec: number;
}
export type DictateActionKind =
  | "enable"
  | "turn_off"
  | "uninstall"
  | "set_shortcuts"
  | "set_autostart"
  | "open"
  /** Opens KDE's own shortcut editor on the host (the manual path). */
  | "open_settings";
/** POST /api/dictate/actions — only the fields the action understands are sent. */
export interface DictateActionInput {
  action: DictateActionKind;
  /**
   * `set_shortcuts` needs both; `enable` passes the current pair so a repair keeps them. #74: `edit` is optional
   * (sent when the card knows one); the three must not clash (422).
   */
  shortcuts?: { dictate: string; translate: string; edit?: string; assistant?: string };
  /** `set_autostart`, or `enable` (defaults to on). */
  autostart?: boolean;
  /** `uninstall` only: also delete `~/.config/whisper-asr/dictate.conf`. */
  remove_settings?: boolean;
  /** Design #48 C2: `enable` / a mode-only `set_shortcuts` (the Mac card's Shortcut mode row). */
  mode?: "hold" | "toggle";
}

// ---- GS-7 (design #58e): GPU sharing on the Wording card. GET/PUT /api/gpu-share, LM Studio list + unload.
export type GpuSharePolicy = "off" | "smart" | "always";
export interface GpuShareDomain {
  worker_id: string | null;
  worker_name: string | null;
  lm_base_url: string | null;
  lm_host: string | null;
  shared: boolean;
  why: string;
}
export interface GpuShareMemory {
  kind: "vram" | "unified" | null;
  total_mb: number | null;
  free_mb: number | null;
}
/** One recent decision (memory only, the last 50, no text content). `line` is the #56i wording, null = nothing happened. */
export interface GpuShareEvent {
  at: string;
  task: string;
  policy: GpuSharePolicy;
  outcome: string;
  line: string | null;
  reason?: string | null;
  need?: { model: string | null; mb: number | null } | null;
}
/** Bug batch (Q5): `idle` = any idle model may be unloaded except the protected ones; `allow_list` = the old list. */
export type GpuShareRule = "idle" | "allow_list";
/** BUG-12: one choice for "Share memory with" — only workers that answer and apply to this host. */
export interface GpuShareWorkerOption {
  id: string;
  name: string;
  default: boolean;
  /** From the backend's detection (URLs + the host's own addresses), never a fixed label. */
  same_machine: boolean;
}
export interface GpuShareState {
  policy: GpuSharePolicy;
  may_unload: string[];
  rule: GpuShareRule;
  /** ≤ 50 exact LM Studio model keys the owner keeps loaded. */
  protected: string[];
  /** null = an older backend that does not send the list (the card then reads /api/workers). */
  worker_options: GpuShareWorkerOption[] | null;
  /** `auto` | a worker id | `none` (the "Change" choice on the domain line). */
  worker: string;
  margin_mb: number;
  min_resident_sec: number;
  source: string | null;
  applies: boolean;
  domain: GpuShareDomain | null;
  memory: GpuShareMemory;
  events: GpuShareEvent[];
}
export interface GpuSharePatch {
  policy?: GpuSharePolicy;
  may_unload?: string[];
  rule?: GpuShareRule;
  protected?: string[];
  worker?: string;
}
export interface GpuShareLmInstance {
  instance_id: string;
  ours: boolean;
  in_flight: number;
  claimed: boolean;
  loaded_sec: number | null;
}
export interface GpuShareLmModel {
  key: string;
  display_name: string | null;
  type: string | null;
  size_bytes: number | null;
  loaded: GpuShareLmInstance[];
}
export interface GpuShareUnloadResult {
  ok: boolean;
  instance_id: string;
  model: string;
  freed_mb: number | null;
  sec: number;
  forced: boolean;
}

// ===================== #56 / #60 Home Assistant (Wyoming) + text-to-speech =====================
// docs/API-CONTRACT.md "Home Assistant (Wyoming) listeners" (MW2), "Network access" (MW3), "Text-to-speech" (MT).

export type WyKind = "stt" | "tts";
export type WyState = "listening" | "off" | "error";
export type WyReason = "engine_unavailable" | "needs_allowlist" | "port_in_use" | "bind_failed";

export interface WyRecentStt {
  at: string;
  peer: string;
  audio_sec: number | null;
  language: string | null;
  engine: string | null;
  model: string | null;
  worker: string | null;
  fallback_from: string | null;
  latency_ms: number | null;
  outcome: "ok" | "silent" | "offline" | "busy" | "model_missing" | "timeout" | "error" | "bad_format" | string;
  chars: number | null;
  /** The recognised text: memory only, never logged (owner decision 14 / #56i). */
  heard: string | null;
  gpu: unknown;
  /** P11 S3: `model` is the model that answered; this is what the listener asked for (`parakeet-v2`). */
  model_requested?: string | null;
  /** P11 S3/S5: why the fallback answered (`not_english` only on entries from before the owner's 1 Nov decision). */
  fallback_reason?: "timeout" | "unavailable" | "not_english" | string | null;
  /** The language check's score (3 decimals), null when none ran. */
  language_probability?: number | null;
  /** #68: Home Assistant's `transcribe` language (base code), null when none. The listener's language always wins. */
  language_hint?: string | null;
  /** #68: a hint came and differs from the listener's fixed language. */
  language_mismatch?: boolean;
  /** #70: how loud the audio arrived and what the far-field boost did; numbers or null. */
  level?: WyLevel | null;
}

/** #70: per-request audio level on a speech-to-text Recent entry. */
export interface WyLevel {
  in_dbfs?: number | null;
  peak_dbfs?: number | null;
  noise_dbfs?: number | null;
  snr_db?: number | null;
  gain_db?: number | null;
  denoise_db?: number | null;
  reason?: "boost" | "ok" | "too_quiet" | "short" | "low_snr" | "steady" | "not_speech" | "off" | "error" | string | null;
  /** Enhancement time in ms. */
  ms?: number | null;
  /** "no_speech" when Whisper's own no-speech check removed the boosted audio's segments. */
  dropped?: "no_speech" | string | null;
  limited?: boolean | null;
}

export interface WyRecentTts {
  at: string;
  peer: string;
  chars: number | null;
  voice: string | null;
  voice_source: "default" | "ha" | "unknown" | null;
  requested_voice?: string | null;
  parts: number | null;
  audio_sec: number | null;
  gen_ms: number | null;
  first_audio_ms: number | null;
  engine: string | null;
  outcome: string;
  error?: string | null;
}

export interface WyEngineState {
  ready: boolean;
  /** P11 S3: a Parakeet (speech-to-text) row adds `addon_missing` (an older worker without Parakeet). */
  reason: "model_missing" | "offline" | "not_supported" | "loading" | "addon_missing" | "not_downloaded" | null;
  /** P11 S3, Parakeet rows only: false when the fallback model is known not to be installed. */
  fallback_ready?: boolean;
}

export interface WyListener {
  id: string;
  type: WyKind;
  name: string;
  enabled: boolean;
  port: number;
  language: string;
  engine: string;
  model: string | null;
  worker_id: string | null;
  /** P11 S3: a Parakeet listener's fallback, `turbo` | `large-v3` (required); null for Whisper and text-to-speech. */
  fallback_model: string | null;
  voice: string | null;
  allow: string[];
  allow_any: boolean;
  keep_in_history: boolean;
  vocabulary: boolean;
  created_at?: string;
  updated_at?: string;
  state: WyState;
  reason: WyReason | string | null;
  info_languages?: string[];
  connections?: number;
  denied?: number;
  last_denied?: { at: string; peer: string } | null;
  refused_cap?: number;
  closed_lifetime?: number;
  recent: (WyRecentStt | WyRecentTts)[];
  engine_state?: WyEngineState | null;
}

export interface WyPreset {
  key: string;
  type: WyKind;
  name: string;
  port: number;
  language: string;
  engine: string;
  model: string | null;
  /** P11 S3: `assist_en` is Parakeet v2 with `turbo` as its fallback. */
  fallback_model?: string | null;
  voice: string | null;
  available: boolean;
  /** null, or `console_update_pending` for a preset the console could not save yet (DR-1 gate, lifted by #65). */
  reason?: string | null;
}

/** The text-to-speech engines (Supertonic S3: `supertonic` is Arabic, CPU, inside the Paradee companion; S5: LFM3 retired). */
export type TtsEngine = "paradee" | "supertonic";

export interface WyTtsEngines {
  paradee?: { available: boolean; model_present: boolean; companion_up: boolean; loaded: boolean };
  /** Supertonic S3: Supertonic 3 (Arabic) runs in the same CPU companion as Paradee, on Linux and the Mac. */
  /** `supported: false` = the running companion is older than Supertonic (`make tts-up` rebuilds it). */
  supertonic?: { available: boolean; model_present: boolean; companion_up: boolean; supported: boolean; loaded: boolean };
}

export interface WyOverview {
  bind: string;
  ports: { from: number; to: number };
  published: boolean;
  peer_visible: boolean;
  platform: "darwin" | "linux" | "unknown" | string;
  warnings: string[];
  limits: { max_listeners: number; max_conn?: number; max_conn_total?: number; idle_sec?: number; max_conn_sec?: number; max_utterance_sec?: number };
  reserved_ports: number[];
  presets: WyPreset[];
  listeners: WyListener[];
  engines?: { tts?: WyTtsEngines };
  /** Clean-up batch (#70): the far-field boost the STT listeners use now (global); `from: "default"` = the env default. */
  farfield?: { enhance: boolean; from: "default" | "saved" };
  /** #68: the one-time Large-v3 -> Turbo · Arabic dialects switch, or null when it never ran. */
  ar_switch?: WyArSwitch | null;
}

/** #68 (68b3 A): what the one-time switch moved; `seen` is the server-side "Got it" (one dismissal for every device). */
export interface WyArSwitch {
  at: string;
  listener_ids: string[];
  worker_id: string | null;
  seen: boolean;
}

export interface WyListenerBody {
  type?: WyKind;
  name?: string;
  enabled?: boolean;
  port?: number;
  language?: string;
  engine?: string;
  model?: string | null;
  worker_id?: string | null;
  /** P11 S3: required with engine `parakeet` (turbo | large-v3), null otherwise. */
  fallback_model?: string | null;
  voice?: string | null;
  allow?: string[];
  allow_any?: boolean;
  keep_in_history?: boolean;
  vocabulary?: boolean;
}

export interface WySttTest {
  kind?: "stt";
  info_ok: boolean;
  languages: string[];
  transcript_ok: boolean;
  latency_ms: number | null;
  error: string | null;
}
export interface WyTtsTest {
  kind: "tts";
  info_ok: boolean;
  program: string | null;
  voices: string[];
  voice: string | null;
  parts: number | null;
  audio_sec: number | null;
  gen_ms: number | null;
  first_audio_ms: number | null;
  ok: boolean;
  error: string | null;
  audio_url: string | null;
}
export type WyTest = WySttTest | WyTtsTest;

export type WyNetKind = "wifi" | "ethernet" | "docker" | "vpn" | "link_local" | "other";
export interface WyNetAddress {
  address: string;
  /** The interface name; may be null or "" when the helper couldn't name it. */
  iface: string | null;
  kind: WyNetKind | string;
  usable: boolean;
  reason: string | null;
  recommended: boolean;
}
export interface WyNetStep {
  key: string;
  label: string;
  status: "pending" | "running" | "done" | "failed" | "skipped" | string;
}
export interface WyNetAction {
  id: string;
  action: string;
  status: "queued" | "running" | "done" | "failed" | "cancelled" | string;
  steps: WyNetStep[];
  error: string | null;
  code: string | null;
  params: { mode: "local" | "lan"; bind: string; ports: { from: number; to: number } } | null;
}
export interface WyNetwork {
  state: "applying" | "pending" | "restart_needed" | "unpublished" | "local" | "lan" | string;
  bind: string;
  ports: { from: number; to: number };
  published: boolean;
  platform: string;
  peer_visible: boolean;
  helper: { online: boolean };
  addresses: WyNetAddress[];
  default_ports: { from: number; to: number };
  reserved_ports: number[];
  warnings: string[];
  jobs_running: number;
  action: WyNetAction | null;
  pending: {
    mode: "local" | "lan";
    bind: string;
    ports: { from: number; to: number };
    since: string | null;
    /** Set while a listener enabled during the wait sits outside the new range: the change keeps waiting. */
    blocked?: { code: "listeners_outside_range" | string; ids: string[] } | null;
  } | null;
  last_applied: { id: string; bind: string; ports: { from: number; to: number }; at: string | null } | null;
  /**
   * The helper fell back to 127.0.0.1 at its start because the saved address was gone (cleared by the next good
   * apply). TODO(#56 fallback): not shown in the UI yet — needs design review.
   */
  fallback: { previous_bind: string; at: string } | null;
  /** The live bind is 0.0.0.0 (every address); comes with the `all_addresses` warning. */
  bind_all?: boolean;
}
export interface WyNetworkBody {
  mode: "local" | "lan";
  bind?: string;
  ports?: { from: number; to: number };
  wait?: boolean;
  check_only?: boolean;
}
export type WyNetworkPost =
  | { id: string; network: WyNetwork; pending?: undefined; changed?: undefined }
  | { pending: true; network: WyNetwork; id?: undefined; changed?: undefined }
  | { changed: false; network: WyNetwork; id?: undefined; pending?: undefined };

export interface VoiceInfo {
  name: string;
  label: string;
  description?: string;
  languages: string[];
  default: boolean;
}
export interface VoiceModelRow {
  id: string;
  engine: TtsEngine | (string & {});
  label: string;
  languages: string[];
  runs_on: "cpu" | "gpu";
  host: string | null;
  size_bytes: number | null;
  vram_mb: number | null;
  licence: string | null;
  licence_url: string | null;
  repo: string | null;
  revision: string | null;
  voices: VoiceInfo[];
  state: "absent" | "downloading" | "present" | "failed" | "unavailable";
  reason: string | null;
  download: { status: string; bytes: number; total: number | null; error: string | null; started_at: string | null; finished_at: string | null } | null;
  used_by: { id: string; name: string; enabled: boolean }[];
  engine_state: WyEngineState | null;
  loaded?: boolean;
}
export interface VoiceModels {
  models: VoiceModelRow[];
  sample: { en: string; ar: string };
}

// ---- P10 MP + design #56n/#56n3/#64 (approved 2026-10-30): the LM Studio conversation proxy, `/api/lm-proxy`.
// docs/API-CONTRACT.md "LM Studio conversation proxy". The state never carries the key or the LM Studio token.
export type ProxyReason = "no_key" | "needs_allowlist" | "port_reserved" | "port_is_lmstudio" | "port_in_use" | "bind_failed";
export type ProxyWarning =
  | "not_published"
  | "mac_peer_hidden"
  | "lan_open"
  | "needs_allowlist"
  | "token_not_for_this_host"
  | "upstream_not_lmstudio"
  | "upstream_has_credentials";
/** One request that passed the key (memory only, last 20): counts and model ids, never what was said. */
export interface ProxyRecent {
  at: string;
  peer: string | null;
  route: string;
  method: string;
  model: string | null;
  model_from: "request" | "fixed" | null;
  stream: boolean;
  status: number | null;
  outcome: string;
  first_byte_ms: number | null;
  duration_ms: number | null;
  bytes_in: number;
  bytes_out: number;
  mcp_removed: number;
}
/** #66b: one row of `routes.table`, in display order. `key` is the Recent requests route key (null for a row that is no route). */
export interface ProxyRouteRow {
  group: string;
  key: string | null;
  what: string;
  method: string;
  path: string;
  status: "forwarded" | "switch" | "never";
}
export interface ProxyState {
  enabled: boolean;
  state: "off" | "listening" | "error";
  reason: ProxyReason | null;
  port: number;
  bind: string;
  published: boolean;
  url_hint: string;
  upstream: { base_url: string | null; token_set: boolean; token_applies: boolean };
  allow_mcp: boolean;
  allow_load: boolean;
  model_mode: "passthrough" | "fixed";
  model: string | null;
  allow: string[];
  allow_any: boolean;
  key: { set: boolean; hint: string | null; created_at: string | null };
  /** #66b: `table` is the grouped route list for the card (19 rows); an older backend has no `table`. */
  routes: { always: string[]; switch_load: string[]; blocked: string[]; table?: ProxyRouteRow[] };
  limits: { max_concurrent: number; max_body_mb: number; first_byte_sec: number; idle_sec: number; max_sec: number; write_stall_sec: number; body_sec: number };
  counters: { requests: number; denied: number; unauthorized: number; blocked: number; busy: number; mcp_removed: number; upstream_errors: number };
  warnings: ProxyWarning[];
  recent: ProxyRecent[];
}
/** PATCH answer: the state — except that turning the proxy on the first time answers the new key (once) as a string
 *  in place of the `key` object. `api.patchLmProxy` normalises it to `{ state, newKey }`. */
export type ProxyPatchRaw = Omit<ProxyState, "key"> & { key: ProxyState["key"] | string };
export interface ProxyPatch {
  enabled?: boolean;
  allow_mcp?: boolean;
  allow_load?: boolean;
  model_mode?: "passthrough" | "fixed";
  model?: string | null;
  allow?: string[];
  allow_any?: boolean;
}
export interface ProxyNewKey {
  key: string;
  key_hint: string;
  created_at: string;
}
export interface ProxyTest {
  listening: boolean;
  upstream_ok: boolean;
  models: string[];
  auth: null | "refused" | "required";
  latency_ms: number;
  error: string | null;
}

/**
 * MI · #64n–p (API-CONTRACT "Idle unload per kind"): Unload when idle, per worker and per kind of model.
 * A whole number of minutes 1–1440, or "never" (only the idle timer is off: GPU sharing can still free it).
 */
export type IdleValue = number | "never";
export type IdleKind = "whisper" | "text" | "tts";
/** `supported: false` carries `reason`: not_on_this_worker · runtime_missing · worker_update_needed (app-filled). */
export interface IdleKindState {
  supported: boolean;
  reason: string | null;
  /** The setting. A legacy write can leave whisper at 0 (after every request) or a fraction (0.5). */
  minutes?: IdleValue | null;
  /** What the worker would use with nothing saved; null on a legacy worker. */
  default?: IdleValue | null;
  /** whisper only: the transient Live keep-warm floor, 0 when none. */
  floor?: number | null;
  loaded?: boolean;
  busy?: boolean;
  models?: string[];
  vram_mb?: number | null;
  last_used_at?: string | null;
  idle_for_s?: number | null;
  /** Whole seconds until the idle unload, relative to `read_at`; null when not loaded, busy or "never"; 0 when due. */
  unloads_in_s?: number | null;
}
export interface WorkerIdle {
  worker_id: string;
  worker_name: string;
  /** worker = the worker owns its timers (per kind); legacy = whisper only, from the app's model_idle_unload_min. */
  mode: "worker" | "legacy";
  saved: boolean;
  options: IdleValue[];
  kinds: Record<IdleKind, IdleKindState>;
  read_at: string;
}
export type WorkerIdlePut = Partial<Record<IdleKind, IdleValue>>;

// ---------- API keys per client (docs/API-CONTRACT.md "API keys per client") ----------
export type ApiKeyScope = "v1" | "mcp" | "lm_proxy" | "upload";
export interface ApiKey {
  id: string;
  name: string;
  /** `wak_<8-char id>`; a legacy row is `legacy-env` or `legacy-lmproxy`. */
  prefix: string;
  scopes: ApiKeyScope[];
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
  legacy: boolean;
  /** Uses today (UTC day). */
  uses_24h: number;
  /** Uses in the last 7 UTC days. */
  uses_7d: number;
  /**
   * P8.1 item 6 (#77-2): set when the key was made by pairing Whisper Dictate (`POST /v1/dictate/pair`); `client` is
   * the app's `mac/0.2.0` / `linux/0.2.0`. Absent or null = a key made on the card (or an older app).
   */
  paired?: ApiKeyPaired | null;
}
export interface ApiKeyPaired {
  device: string;
  client: string;
}
export interface ApiKeyRequire {
  on: boolean;
  /** setting = stored on the card; env = `API_KEY` set in .env (v1 only); default = never set. */
  source: "setting" | "env" | "default";
}
export interface ApiKeysState {
  keys: ApiKey[];
  require: { v1: ApiKeyRequire; mcp: ApiKeyRequire };
  scopes: ApiKeyScope[];
  limits: { max_keys: number; max_name: number };
}
/** POST /api/keys and /rotate: `key` is the only time the secret is shown. */
export interface ApiKeyNew {
  key: string;
  item: ApiKey;
}

// ---- P8.1 (#72): dictation history. docs/API-CONTRACT.md "P8.1 — Dictation history".
export type DictationStatus = "running" | "ok" | "partial" | "failed";
export type DictationClient = "mac" | "linux" | "other";
/** P8.1 item 3 (#74) adds `edit`: an instruction spoken over selected text; item 4 (#75) `assistant`: a spoken question. */
export type DictationMode = "dictate" | "translate" | "edit" | "assistant";
/** #74: the operation `/v1/text/edit` picked for an instruction (`free` = anything else, the general prompt). */
export type EditOp = "formal" | "casual" | "shorter" | "longer" | "grammar" | "bullets" | "translate" | "cleanup" | "free";
/** P8.1 item 2 adds casual, plain and auto (auto = re-resolve from the entry's app with the current rules). */
export type DictationStyle = "light" | "standard" | "formal" | "casual" | "plain" | "auto";
export interface DictationSteps {
  transcribe: {
    status: "running" | "ok" | "failed"; at: string; sec?: number; model?: string;
    language?: string; worker?: string; code?: string; error?: string;
  };
  translate?: {
    status: "ok" | "failed" | "skipped"; at: string; sec?: number; model?: string;
    path?: "already_english" | "text_model" | "whisper_large_v3"; style?: string | null; code?: string; error?: string;
    /** P8.1 item 2: the tone the server resolved (absent on older takes). */
    tone?: ToneInfo;
  };
  cleanup?: {
    /** `skipped` = a resolved `off` tone (`reason: "tone:off"`): pasted as spoken by the owner's choice; counts as ok. */
    status: "ok" | "refused" | "failed" | "client-timeout" | "as-spoken" | "skipped"; at: string;
    style?: string; model?: string | null; sec?: number; reason?: string; code?: string; error?: string;
    /** P8.1 item 2: the tone the server resolved (absent on older takes). */
    tone?: ToneInfo;
    /** The call was `auto`: a re-clean without a style re-resolves from the entry's app. */
    auto?: boolean;
  };
  paste?: {
    status: "pasted" | "copied" | "denied" | "failed"; at: string;
    via?: "cmd-v" | "typed" | "ctrl-v" | "portal" | "clipboard"; error?: string | null; total_sec?: number;
    /** #74 spec §8 (not in the contract yet; `error` carries the words today): why an edit was copied, not pasted. */
    reason?: "terminal" | "moved" | "readonly" | "access" | string;
  };
  retranscribe?: { status: "running" | "ok" | "failed"; at: string; model: string; job_id?: string; code?: string; error?: string };
  /**
   * #74 (contract "P8.1 — Edit by voice"): the rewrite of an edit entry. `refused` = not changed (a guard `reason`,
   * or `code: "not_an_edit"`); `timeout` = the server's deadline; `client-timeout` = the app's. `running` is not sent
   * by the backend today (Re-run edit answers synchronously) — the console shows Editing while its request is out.
   */
  edit?: {
    status: "running" | "ok" | "refused" | "failed" | "timeout" | "client-timeout"; at: string;
    sec?: number; op?: EditOp | string; target?: string | null; model?: string | null; engine?: string | null;
    reason?: string; code?: string; error?: string; tone?: ToneInfo | null;
    /** Only when Re-run edit used another instruction than the spoken one. */
    instruction?: string;
    /** The client copied the result instead of pasting it. */
    kept_original?: boolean;
    /** Spec §8 (not in the contract yet): `copy` = the selection was read with ⌘C. */
    via?: string;
  };
  /**
   * P8.1 item 4 (#75, contract "P8.1 — Assistant key" → History): what `/v1/assistant` did with the question.
   * `declined` / `client-timeout` come from the client's report. `running` / `confirm` / `choose` while the task is
   * out (the console shows Asking / Waiting for you).
   */
  assistant?: AssistantStep;
  /**
   * P8.1 item 5 (#76): the take's live preview, a summary only — never any text. `unavailable` + `reason` (`cloud`,
   * `english_only`, `model`, `model_missing`, `preview_off`, `too_many`, `vram`, `no_text`, …); `paused` = it gave way.
   */
  preview?: PreviewStep;
}
export interface PreviewStep {
  status: "shown" | "unavailable" | "failed" | "paused" | (string & {});
  reason?: string | null;
  model?: string | null;
  language?: string | null;
  first_text_sec?: number | null;
  runs?: number | null;
  busy_skips?: number | null;
  sec?: number | null;
  at?: string;
}
export type AssistantOutcome = "copied" | "opened" | "spoken" | "confirmed" | "declined" | "dismissed" | "client-timeout" | (string & {});
/** The assistant's ten intents (+ `none` = a refusal). */
export type AssistantIntent =
  | "summarise" | "ask" | "copy_transcript" | "translate_transcript" | "documents" | "open" | "record" | "speak" | "status" | "help" | "none";
export interface AssistantStep {
  status: "ok" | "running" | "confirm" | "choose" | "chosen" | "refused" | "failed" | "timeout" | "cancelled" | "client-timeout" | "declined" | "expired";
  at: string;
  sec?: number | null;
  intent?: AssistantIntent | (string & {}) | null;
  /** Enums, ids and the language only (never the question's words). */
  args_public?: Record<string, unknown> | null;
  source?: "pattern" | "model" | null;
  target_job_id?: string | null;
  model?: string | null;
  /** `local` / `builtin` / `cloud` (owner A2: the Text model may be a cloud one). */
  engine?: "local" | "builtin" | "cloud" | (string & {}) | null;
  /** Contract: the Cloud source produced (or was asked for) the answer — the console shows the cloud note. */
  cloud?: boolean | null;
  /** Contract: the answer's links, also on the entry's `links[]`. */
  links?: { path: string; label: string }[] | null;
  code?: string | null;
  error?: string | null;
  /** #75 spec §3.2 (backend to confirm): the reply's "understood" line, kept for the opened entry. */
  understood?: string | null;
  /**
   * What the user did with the answer (the report's `assistant.outcome`): the contract stores a list, newest last
   * (`client[]`); a single string is read too.
   */
  client?: AssistantOutcome | AssistantOutcome[] | null;
  /** The cloud provider's label (`OpenCode Go`) — not in the contract; the note falls back on the model's name. */
  provider?: string | null;
  /** While running: `summarising part 2 of 4` (the reply's `progress`). */
  progress?: { step: string; done?: number; total?: number } | null;
  /** The in-memory task (10 min) a console Stop cancels; not in the contract yet. */
  task_id?: string | null;
}
export interface Dictation {
  id: string;
  job_id: string;
  created_at: string;
  updated_at: string;
  client: DictationClient;
  client_version: string | null;
  mode: DictationMode;
  target: string | null;
  /** `site`: P8.1 item 2, the browser site key (`gmail`) the Mac matched; null/absent when none. */
  app: { id: string | null; name: string | null; site?: string | null } | null;
  /** Derived on read by the backend, never stored. */
  status: DictationStatus;
  language: string | null;
  audio_sec: number | null;
  /** false = deleted by audio retention: re-transcribe is impossible (409 audio_gone). */
  audio_available: boolean;
  model: string | null;
  worker_label: string | null;
  text: {
    spoken: string | null;
    translated: string | null;
    cleaned: string | null;
    /** cleaned ?? translated ?? spoken (an edit: edited ?? original): what a Copy button copies. */
    copy: string | null;
    delivered: "cleaned" | "translated" | "spoken" | "edited" | "answered" | "none";
    truncated: boolean;
    /** #74, edit entries only: the instruction (spoken, or the one Re-run edit used), the selection, the rewrite. */
    instruction?: string | null;
    original?: string | null;
    edited?: string | null;
    /** #75, assistant entries only: the spoken question (= spoken) and the answer (`copy` = answer ?? command). */
    command?: string | null;
    answer?: string | null;
  };
  steps: DictationSteps;
  attempts: number;
  /** #75: the answer's sources / open target, console paths (`/#/job/<id>?t=812`). Assistant entries only. */
  links?: { path: string; label: string }[];
  /**
   * P8.1 item 6 (#77-4): the API key's name when the take was sent with a key (`Whisper Dictate — Studio Mac`); null
   * for the password / loopback / an open server, absent on an older backend.
   */
  device?: string | null;
}
export interface DictationList {
  items: Dictation[];
  next_cursor: string | null;
  /** The "Keep dictation history" setting, so the page can say "Dictation history is off". */
  keep_history: boolean;
  /** Every entry, ignoring the filters (the Clear confirm's count). Absent on an older backend. */
  total?: number;
}
export interface DictationQuery {
  q?: string;
  status?: DictationStatus | "";
  client?: DictationClient | "";
  mode?: DictationMode | "";
  since?: string;
  limit?: number;
  cursor?: string;
}
export interface DictationRetranscribeBody {
  model?: string;
  language?: "ar" | "en" | "auto";
  worker_id?: string;
  cleanup?: boolean;
  style?: DictationStyle;
}
/** #74: POST /api/dictations/{id}/edit — re-runs the edit on the stored original; nothing is pasted. */
export interface DictationEditBody {
  instruction?: string;
}
export interface DictationCleanupBody {
  style?: DictationStyle;
  timeout_sec?: number;
}

// ---- P8.1 item 2 (#73): tone per app. docs/API-CONTRACT.md "P8.1 — Tone per app".
export type Tone = "light" | "standard" | "formal" | "casual" | "plain" | "off";
/** What a category or a rule may hold: a tone, or `default` (follows the default tone). */
export type ToneValue = Tone | "default";
export type ToneCategory = "email" | "chat" | "code" | "browser";
export interface ToneRule {
  /** An app id, or `site:<key>`; unique (case-insensitive). */
  match: string;
  /** The label shown in the UI. */
  name: string | null;
  tone: ToneValue;
}
export interface ToneSettings {
  default: Exclude<Tone, "off">;
  categories: Record<ToneCategory, ToneValue>;
  rules: ToneRule[];
}
export interface ToneBuiltinApp {
  id: string;
  name: string;
  category: ToneCategory;
  platform: "mac" | "linux";
  /** `id` is a prefix (`com.jetbrains.`). */
  prefix: boolean;
}
export interface ToneBuiltinSite {
  key: string;
  name: string;
  category: ToneCategory;
}
export interface ToneSeen {
  app_id: string | null;
  name: string | null;
  site: string | null;
  count: number;
  last_at: string;
}
/** GET / PUT /api/dictation/tones. */
export interface ToneAnswer {
  settings: ToneSettings;
  builtin: { apps: ToneBuiltinApp[]; sites: ToneBuiltinSite[] };
  /** Distinct apps of the last 90 days' dictation entries (at most 50). */
  seen: ToneSeen[];
}
export type ToneSource = "explicit" | "rule" | "category" | "site" | "default";
/** How a take's tone was chosen. `match`: the rule's match, the category, `site:<key>`, or null. */
export interface ToneInfo {
  source: ToneSource;
  match: string | null;
}
/** POST /api/dictation/tones/resolve. */
export interface ToneResolve {
  style: Tone;
  tone: ToneInfo;
}

// ---- P8.1 item 4 (#75): the assistant key. docs/API-CONTRACT.md "P8.1 — Assistant key" (plan §4–5).
/** `POST /v1/assistant` and friends: one answer shape for every state. */
export interface AssistantReply {
  id: string;
  status: "done" | "running" | "confirm" | "choose" | "refused" | "failed" | "cancelled";
  intent: AssistantIntent | (string & {}) | null;
  args?: Record<string, unknown> | null;
  source?: "pattern" | "model" | null;
  understood?: string | null;
  answer?: { text: string; lang?: string; truncated?: boolean } | null;
  sources?: { job_id: string; title: string; t?: number | null; path: string }[];
  actions?: { kind: string; label?: string; text?: string; path?: string }[];
  progress?: { step: string; done?: number; total?: number } | null;
  confirm?: { token: string; prompt: string; expires_sec: number } | null;
  choices?: { token: string; label: string }[] | null;
  speech?: { available: boolean; model: string | null; voice: string | null; reason: string | null } | null;
  error?: { code: string; detail?: string } | null;
  model?: string | null;
  engine?: string | null;
  sec?: number | null;
}
/** The four settings `PUT /api/dictation/assistant` takes (a full replace; unknown fields are refused). */
export interface AssistantSettings {
  enabled: boolean;
  speak_answers: boolean;
  /** Summaries of recordings longer than this ask first (minutes, 5–240). */
  confirm_long_min: number;
  /** Documents by voice: always ask first, or never. */
  documents: "confirm" | "off";
}
export interface AssistantSpeech {
  available: boolean;
  model: string | null;
  voice: string | null;
  reason: "no_voice" | "companion_offline" | (string & {}) | null;
}
/** GET / PUT /api/dictation/assistant: the settings plus what the section shows beside them. */
export interface AssistantView {
  settings: AssistantSettings;
  /** The Text model the assistant answers with (owner A2: Cloud included). */
  model: { name: string | null; engine: string | null; cloud: boolean; ready: boolean; reason: string | null } | null;
  speech: { en: AssistantSpeech | null; ar: AssistantSpeech | null } | null;
  commands: { intent: string; en: string; ar: string }[];
}
/**
 * `POST /api/dictations/{id}/ask` (console Ask again) answers an `AssistantReply`; `normaliseAskAgain` also reads an
 * entry or `{dictation, reply}`, so a later backend that returns the entry needs no change here.
 */
export interface AskAgainResult {
  dictation: Dictation | null;
  reply: AssistantReply | null;
}

// ---- P8.1 item 6 (#77): Whisper Dictate against a remote server. docs/plans/P8.1-PLAN.md "Item 6 — plan" §3.
/** The certificate's public-key pin: `spki_sha256` = `sha256/<base64>`; `short` = the 8 × 4 hex groups people compare. */
export interface PairingTls {
  spki_sha256: string;
  short: string;
}
/** POST /api/dictate/pairings → 201. The code is shown once, only in the panel's state (never stored). */
export interface DictatePairing {
  id: string;
  code: string;
  expires_at: string;
  expires_in_s: number;
  /** The address the page was opened at — what the other computer types in. */
  app_url: string;
  plain_http: boolean;
  tls: PairingTls | null;
  note?: string | null;
}
export type DictatePairingState = "waiting" | "paired" | "expired" | "cancelled";
/** GET /api/dictate/pairings/{id}: never the code, never a key. */
export interface DictatePairingStatus {
  id: string;
  status: DictatePairingState;
  expires_at: string;
  device: { name: string; key_id: string } | null;
}
/** GET /api/tls → `{tls}`; null = `make tls` was never run (plain http on the network). */
export interface TlsInfo {
  url: string;
  spki_sha256: string;
  short: string;
  names: string[];
  not_after: string | null;
}

// ---- P9 · Notes & Collaboration (contract S0, 13 Nov; docs/API-CONTRACT.md "P9 — Notes & Collaboration"; designs #79 + #82).
export type NoteStatus = "none" | "running" | "done" | "failed" | "stale";
export type NoteOrigin = "manual" | "job" | "mac" | "linux" | "calendar";
export interface NoteFolder {
  id: string;
  name: string;
  system: "personal" | "meetings" | "videos" | null;
  position: number;
  /** Notes in the folder, Trash excluded. */
  count: number;
}
/** One recording of a note (#82-3). `n` is its 1-based place in `note_sources.position` order and renumbers when a part goes. */
export interface NotePart {
  /** The job id: `#/job/{id}` is the part's page. */
  id: string;
  n: number;
  filename: string;
  created_at: string;
  audio_sec: number | null;
  status: JobStatus;
  progress: number;
  audio_available: boolean;
  speakers: number | null;
}
/** `Job.note` (79-10, #82-6). */
export interface JobNote {
  id: string;
  title: string;
  part: number;
  parts: number;
  /** Trash keeps the parts: the note is in Trash (read-only until restored). */
  in_trash: boolean;
}
export interface NoteListItem {
  id: string;
  title: string;
  folder_id: string;
  pinned: boolean;
  origin: NoteOrigin;
  preview: string;
  created_at: string;
  updated_at: string;
  /** The first part's language, or detected from the body (#82-4). */
  lang: "ar" | "en" | null;
  /** [] = a note without a recording; 2 or more = a note with parts. */
  jobs: NotePart[];
  total_sec: number | null;
  /** State of the `auto` summary row only. */
  summary: NoteStatus;
  /** The last part's recording was deleted; the note stays (it has the owner's text). */
  recording_deleted_at: string | null;
  /** A part's recording was deleted while others remain (#82-5). Not set by "Remove from this note". */
  part_deleted_at: string | null;
  /** Trash. */
  deleted_at: string | null;
}
export interface NoteMark {
  job_id: string;
  t: number;
  note: string;
}
export type NoteFlag = "numbers_unchecked" | "owner_dropped" | "cite_dropped" | "truncated" | "uncited";
export interface AiMeta {
  model: string | null;
  engine: "local" | "builtin" | "cloud" | null;
  cloud: boolean;
  provider: string | null;
  created_at: string;
  flags: NoteFlag[];
}
export type StaleReason = "notes" | "transcript" | "part_added" | "part_removed";
export interface SummaryRef {
  text: string;
  /** A part-qualified time ref: `job_id` + `t` (null = no ref). A job_id no longer in the note = "part removed". */
  t: number | null;
  job_id: string | null;
}
export interface NoteSummary extends AiMeta {
  /** "auto" = the note's language (first part's); "en" = English. One row per language, both kept. */
  lang: "auto" | "en";
  status: "running" | "done" | "failed";
  stale: boolean;
  stale_reasons: StaleReason[];
  inputs: { notes: boolean; marks: number; parts: number; audio_sec: number };
  progress: { step: string; done: number; total: number } | null;
  error: { code: string; detail: string } | null;
  purpose: string;
  subjects: string[];
  outcomes: string[];
  next_steps: (SummaryRef & { owner: string | null })[];
  discussion: SummaryRef[];
}
export interface NoteEmail extends AiMeta {
  status: "running" | "done" | "failed";
  subject: string;
  body: string;
  tone: "formal" | "casual";
  /** null when over 1 800 characters (Copy only). */
  mailto: string | null;
  gmail_url: string | null;
  /** set when status is "failed": one sentence for the owner. */
  error?: { code: string; detail: string } | null;
}
/** #84 the note's AI draft run (`note_ai` kind `draft`). `finished_at` = when the draft was written into the body. */
export interface NoteDraft extends AiMeta {
  status: "running" | "done" | "failed";
  error: { code: string; detail: string } | null;
  mode?: "full" | "todos" | null;
  counts: { notes: number; todos: number } | null;
  progress: { step: string; done: number; total: number } | null;
  finished_at: string | null;
}
/**
 * #84-4 GET /api/notes/draft-past: the one-time "Draft notes for past recordings" run. `count` = past recordings where
 * the owner speaks and no draft exists yet; `blocked` = why it can't start; `running` = progress; `last` = the last run.
 */
export interface DraftPast {
  count: number;
  blocked: "no_text_model" | "cloud_off" | null;
  running: { done: number; total: number } | null;
  /** `todos_only` = drafted notes that already had the owner's writing (only "My to-dos" appended). */
  last: { drafted: number; todos_only: number; skipped_by_reason: Record<string, number> } | null;
}
/** #84-4 POST /api/notes/draft-past → 202. */
export interface DraftPastStart { notes_created: number; matched: number; queued: number; skipped_by_reason: Record<string, number> }
/** #84 whose lines can be drafted from: the owner's voice was found, or why not. */
export type OwnerVoice = "found" | "no_me" | "not_diarized" | "not_matched" | "too_little";
export interface Note extends NoteListItem {
  body: string;
  /** #84 (absent on an older server = no drafting): the body is exactly the AI draft (the summary doesn't read it until the owner edits it). */
  ai_draft?: boolean;
  draft?: NoteDraft | null;
  owner_voice?: OwnerVoice;
  /** Marks of every part, part order then `t`. */
  marks: NoteMark[];
  summary_detail: NoteSummary | null;
  email: NoteEmail | null;
  versions: number;
  /** #92 the last 10 sends, newest first (absent on an older server). */
  sends?: NoteSend[];
}
export interface NoteList {
  items: NoteListItem[];
  next_cursor: string | null;
}
export interface NoteQuery {
  folder?: string;
  q?: string;
  pinned?: boolean;
  trash?: boolean;
  limit?: number;
  cursor?: string;
}
export interface NoteCreate {
  title?: string;
  body?: string;
  folder_id?: string;
  /** "Add to notes" on an existing recording. */
  job_id?: string;
}
export interface NotePatch {
  title?: string;
  body?: string;
  folder_id?: string;
  pinned?: boolean;
  /** A mismatch with the stored `updated_at` answers 409 `edited_elsewhere`. */
  base_updated_at?: string;
}
export interface NoteVersion {
  n: number;
  title: string;
  chars: number;
  created_at: string;
  /** A version the AI draft wrote: the whole draft / the appended "My to-dos" (#84). */
  label: "ai_draft" | "ai_todos" | null;
}
/** GET /api/notes/{id}/versions/{n}: one version's text, for the read-only preview. */
export interface NoteVersionText {
  n: number;
  title: string;
  body: string;
  created_at: string;
}
export interface NoteSearchHit {
  kind: "title" | "body" | "summary" | "transcript";
  /** HTML-escaped text with `<mark>` around the match (as POST /api/search). */
  snippet: string;
  job_id: string | null;
  t: number | null;
}
export interface NoteSearchGroup {
  note: NoteListItem;
  hits: NoteSearchHit[];
}
export interface NoteSearchQuery {
  q: string;
  mode?: "words" | "meaning";
  folder?: string;
  limit?: number;
  cursor?: string;
}
export interface NoteSearchResponse {
  items: NoteSearchGroup[];
  next_cursor: string | null;
}
export interface ChatCitation {
  n: number;
  kind: "notes" | "transcript" | "summary";
  note_id: string;
  job_id: string | null;
  t: number | null;
  quote: string;
}
export interface ChatMessage extends AiMeta {
  id: string;
  role: "user" | "assistant";
  text: string;
  status: "running" | "done" | "failed";
  citations: ChatCitation[];
  error: { code: string; detail: string } | null;
}
export interface ChatItem {
  id: string;
  /** note_id set = a chat about one note · folder_id set = a folder · both null = all notes. */
  note_id: string | null;
  folder_id: string | null;
  title: string;
  updated_at: string;
  message_count: number;
}
export interface Chat extends ChatItem {
  /** Oldest first. */
  messages: ChatMessage[];
}
/** The query of GET /api/notes/chats and the body of POST /api/notes/chats (`{}` = all notes). */
export type ChatScope = { note_id: string } | { folder_id: string } | Record<string, never>;
export interface NoteExportBody {
  format: "html" | "pdf" | "md";
  parts: ("notes" | "summary" | "transcript" | "timestamps")[];
  save_copy?: boolean;
  /** Which stored summary: the note's own ("auto") or the English one. */
  summary_lang?: "auto" | "en";
}
export interface Consent {
  acknowledged_at: string | null;
  version: 1;
  text: { en: string; ar: string };
}

// ---- P9.2 (#92) Connectors and templates (docs/API-CONTRACT.md "P9.2 — Connectors and templates")
export type ConnectorKind = "slack_webhook" | "linear" | "github";
export interface Connector {
  id: string;
  kind: ConnectorKind;
  label: string;
  /** linear: team_id; github: repos = the send allowlist (<= 10, owner/name), label = the issue label (<= 50, no commas). */
  config: { team_id?: string; repos?: string[]; label?: string };
  has_secret: boolean;
  /** "••••abcd"; the secret itself is never returned. */
  secret_hint: string | null;
  enabled: boolean;
  last_test: { ok: boolean; at: string; error: string | null } | null;
}
export interface ConnectorInput {
  kind: ConnectorKind;
  secret: string;
  label?: string;
  config?: Connector["config"];
}
/** No `secret` (or "") keeps the saved one. */
export interface ConnectorPatch {
  label?: string;
  secret?: string;
  config?: Connector["config"];
  enabled?: boolean;
}
export interface ConnectorTest {
  ok: boolean;
  error: string | null;
}
export interface ConnectorTarget {
  id: string;
  name: string;
}
export interface NoteSendBody {
  connector_id: string;
  client_send_id: string;
  target?: string;
  message?: string;
  issues?: { title: string; body: string }[];
  what?: "summary" | "todos" | "next_steps";
  items?: number;
}
export interface NoteSendResult {
  status: "sent" | "partial";
  urls: string[];
  failed: { index: number; code: string }[];
}
export interface NoteSend {
  connector_label: string;
  connector_kind: ConnectorKind;
  target: string;
  kind: "message" | "issues";
  what: "summary" | "todos" | "next_steps" | null;
  count: number;
  failed: number;
  status: "sent" | "partial";
  urls: string[];
  at: string;
}
export interface NoteTemplate {
  id: string;
  name: string;
  body: string;
}
