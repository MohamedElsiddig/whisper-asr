// Mirrors docs/API-CONTRACT.md exactly.
export type JobStatus = "queued" | "running" | "done" | "failed" | "cancelled";
export type Lang = "ar" | "en" | "auto";

export interface DocFile {
  kind: "srs" | "translation";
  format: "html" | "pdf";
  name: string;
  url: string;
  host_path: string;
  /** Change 13: the document's own title (from its title comment). */
  title?: string | null;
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
  source: "upload" | "record" | "api" | "mcp";
  size_bytes: number;
  audio_sec: number | null;
  language_req: Lang;
  language: string | null;
  /** 2a: whether `language` was auto-detected or chosen by the user. */
  language_source?: "detected" | "chosen" | null;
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
}

export interface Segment {
  idx: number;
  start: number;
  end: number;
  text: string;
  /** Change 14: two-channel call recordings. */
  speaker?: "you" | "others" | null;
}

export interface JobDetail extends Job {
  segments: Segment[];
}

export interface Health {
  status: "healthy" | "degraded" | "worker_offline";
  error?: "worker_offline" | "worker_auth" | "model_not_found" | null;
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
    download?: { status: "idle" | "running" | "done" | "failed" | "cancelled"; bytes: number; total: number; error: string | null } | null;
    model_loaded: boolean;
    device: string;
    runtime: string;
    model: string;
    model_path: string;
    dtype: string;
    active_mem_bytes: number;
    peak_mem_bytes: number;
    total_mem_bytes: number;
    idle_unload_min: number;
    last_used_at: string | null;
    uptime_sec: number;
  };
  app: { uptime_sec: number; version: string };
  queue: { waiting: number; running: number };
  limits: { max_upload_mb: number };
  decoding: string;
  workers_ready?: number;
}

export interface Stats {
  today: { audio_sec: number; jobs: number; failed: number };
  throughput: { median_speed_x: number | null; window_jobs: number };
  speed_series: { t: string; speed_x: number }[];
}

export interface Settings {
  audio_retention_days: number | null; // null = never; 0 = right after transcription
  transcript_retention_days: number | null;
  document_retention_days: number | null;
  model_idle_unload_min: number;
  default_language: Lang;
  /** Drop Whisper's filler/hallucination lines ("Thanks for watching" etc.). Default on. */
  filler_filter?: boolean;
  /** P3.5 Live transcription defaults. */
  live_default?: boolean;
  live_latency?: "faster" | "balanced" | "accurate";
}
export interface RetentionDryRun {
  would_delete: { audio: number; transcripts: number; documents: number };
}

export interface JobList {
  items: Job[];
  next_cursor: string | null;
}

export interface JobQuery {
  q?: string;
  status?: JobStatus | "";
  language?: string;
  since?: string;
  limit?: number;
  cursor?: string;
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

export interface ProviderModel {
  id: string;
  display_name: string;
  context_tokens: number | null;
  recommended: boolean;
  price?: string | null; // only if the API ever returns it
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

export type WorkerKind = "native" | "openai_compatible";
export type WorkerStatus = "ready" | "busy" | "offline" | "model_missing" | "auth_failed";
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
}
export interface Routing {
  fallback: "wait" | "next_ready";
}
export interface WorkerInput {
  name: string;
  kind: WorkerKind;
  url: string;
  token?: string;
  model?: string | null;
  is_default?: boolean;
}
export interface WorkerTest {
  ok: boolean;
  latency_ms: number | null;
  models?: string[];
  device?: string | null;
  error?: string | null;
}
