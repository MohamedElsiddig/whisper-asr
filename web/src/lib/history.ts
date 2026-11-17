import type { Job, JobQuery, JobStatus } from "../api/types";
import { fallbackFrom, jobModelLabel, modelKeyOf } from "./models";
import { parseSearchFilters, type SearchLang, type SearchRange } from "./search";

/**
 * Change 52b (approved 2026-10-27): **Search folds into History**. One card lists every recording; the same
 * field searches the file names **and** what was said, and the filters are one vocabulary:
 * `All · Arabic · English` · `Any time` · `Any model` · `Any source` · `All statuses`.
 *
 * The URL is the state (`#/history?q=…&lang=…&range=…&model=…&source=…&status=…&by=meaning`), so a query, a
 * filter set or a meaning search is bookmarkable and `#/search?q=…` (change 35a, retired) redirects here.
 */
export type SourceFilter = "" | "upload" | "record" | "call" | "meeting" | "link" | "api" | "dictation";
/** P11 (#57i): `parakeet-v2` = some audio ran on Parakeet; `fallback` = asked for Parakeet, Whisper ran (some of) it. */
export type ModelFilter = "" | "turbo" | "large-v3" | "parakeet-v2" | "turbo-ar" | "fallback" | "other";

export const SOURCE_OPTIONS: readonly { value: SourceFilter; label: string }[] = [
  { value: "", label: "Any source" },
  { value: "upload", label: "Upload" },
  { value: "record", label: "Recording" },
  { value: "call", label: "Call" },
  // P5 #80-14: a call recorded as a meeting (the Mac app, or a recording linked to a calendar event).
  { value: "meeting", label: "Meeting" },
  { value: "link", label: "Link" },
  { value: "api", label: "API" },
  // #72-1 (option B): dictation takes live on their own page; History hides them unless this is picked.
  { value: "dictation", label: "Dictation" },
];

export const MODEL_OPTIONS: readonly { value: ModelFilter; label: string }[] = [
  { value: "", label: "Any model" },
  { value: "turbo", label: "Turbo" },
  { value: "large-v3", label: "Large-v3" },
  { value: "parakeet-v2", label: "Parakeet v2" },
  { value: "turbo-ar", label: "Turbo · Arabic dialects" },
  { value: "fallback", label: "Fell back to Whisper" },
  { value: "other", label: "Other model" },
];

export const isSourceFilter = (v: string | null | undefined): v is Exclude<SourceFilter, ""> =>
  v === "upload" || v === "record" || v === "call" || v === "meeting" || v === "link" || v === "api" || v === "dictation";

export const isModelFilter = (v: string | null | undefined): v is Exclude<ModelFilter, ""> =>
  v === "turbo" || v === "large-v3" || v === "parakeet-v2" || v === "turbo-ar" || v === "fallback" || v === "other";

export const isJobStatusFilter = (v: string | null | undefined): v is JobStatus =>
  v === "queued" || v === "running" || v === "fetching" || v === "done" || v === "failed" || v === "cancelled";

export interface HistoryFilters {
  q: string;
  lang: SearchLang;
  range: SearchRange;
  model: ModelFilter;
  source: SourceFilter;
  status: "" | JobStatus;
  /** "Include filtered lines" (Whisper filler the transcript hides) — the meaning/word search option. */
  filtered: boolean;
  /** Change 41: "Search by meaning" — a mode next to the field, not a filter in the row. */
  by: boolean;
}

export const DEFAULT_HISTORY: HistoryFilters = {
  q: "",
  lang: "",
  range: "any",
  model: "",
  source: "",
  status: "",
  filtered: false,
  by: false,
};

/**
 * Which source a job came from, in the filter's vocabulary: a 2-channel recording is a Call.
 *
 * `mcp` deliberately folds into `api`: an MCP transcription is an API call into the same endpoint, and the
 * owner's filter list is Upload · Recording · Call · Link · API (the backend keeps no separate MCP source
 * label for the UI). Add an `MCP` option here and to `SOURCE_OPTIONS` if that ever changes.
 */
export function sourceOf(j: Pick<Job, "source" | "channels">): Exclude<SourceFilter, ""> {
  if (j.source === "record") return j.channels === 2 ? "call" : "record";
  if (j.source === "meeting") return "meeting";
  if (j.source === "link") return "link";
  if (j.source === "upload") return "upload";
  if (j.source === "dictation") return "dictation";
  return "api";
}

export const SOURCE_LABEL: Record<Exclude<SourceFilter, "">, string> = {
  upload: "Upload",
  record: "Recording",
  call: "Call",
  meeting: "Meeting",
  link: "Link",
  api: "API",
  dictation: "Dictation",
};

/**
 * #72-1 (option B, owner 9 Nov): History hides dictation takes by default — they have their own page — and shows
 * them only under `Source: Dictation`, so nothing is unreachable.
 */
export const hiddenByDefault = (j: Pick<Job, "source">, f: Pick<HistoryFilters, "source">): boolean => !f.source && j.source === "dictation";

/**
 * #72-1: the part of the Source filter the API answers (`GET /api/jobs` `source` / `exclude_source`, applied in SQL
 * before paging): Dictation asks for dictation jobs only; every other choice hides them, so a page of 50 is never
 * eaten by takes. The other sources (Call = 2-channel Recording, API = api + mcp + homeassistant) stay page-side.
 */
export const jobSourceQuery = (f: Pick<HistoryFilters, "source">): Pick<JobQuery, "source" | "exclude_source"> =>
  f.source === "dictation" ? { source: "dictation" } : { exclude_source: "dictation" };

/**
 * A search-only row (a hit whose job the list did not return) carries no source: `/api/search` has none. A
 * dictation job's file name is fixed by the contract (`Dictation · <Mac | Linux | Other> · HH:MM:SS`), so that is
 * what hides it under Any source. Gap: an upload someone named exactly like that would be hidden too.
 */
export const DICTATION_NAME = /^Dictation · (Mac|Linux|Other) · \d{2}:\d{2}:\d{2}$/;
export const looksLikeDictation = (filename: string | null | undefined) => !!filename && DICTATION_NAME.test(filename);

/**
 * The Model column: the local model's short name ("Turbo" / "Large-v3" / "Parakeet v2"), `Parakeet v2 + Large-v3`
 * for a job that ran on both (P11, owner Q2), else the backend's own string.
 */
export function modelLabelOf(j: Pick<Job, "model"> & Partial<Pick<Job, "model_parts">>): string {
  return jobModelLabel({ model: j.model, model_parts: j.model_parts ?? null }) ?? j.model ?? "—";
}

/** #57i: the small `fallback from Parakeet v2` under the Model cell (null = none). */
export const modelFallbackOf = (j: Partial<Pick<Job, "model_requested" | "fallback_reason" | "model_parts">>): string | null =>
  fallbackFrom({ model_requested: j.model_requested ?? null, fallback_reason: j.fallback_reason ?? null, model_parts: j.model_parts ?? null });

/** Every model key that ran audio for the job (`model_parts` when present, else `model`). */
function ranKeys(j: Job): string[] {
  const parts = (j.model_parts ?? []).filter((p) => (p.chunks ?? 0) > 0 || (p.audio_sec ?? 0) > 0).map((p) => modelKeyOf(p.model));
  const k = modelKeyOf(j.model);
  return [...parts, k].filter((x): x is NonNullable<typeof x> => !!x);
}

/** Does one job pass the two filters the API cannot answer (model and source)? */
export function passesLocalFilters(j: Job, f: Pick<HistoryFilters, "model" | "source">): boolean {
  if (hiddenByDefault(j, f)) return false;
  if (f.source && sourceOf(j) !== f.source) return false;
  if (f.model) {
    const k = modelKeyOf(j.model);
    if (f.model === "fallback") return !!j.fallback_reason;
    if (f.model === "other") return k == null && !!j.model;
    // a mixed job (Parakeet + Large-v3) is found under both of its models
    if (!ranKeys(j).includes(f.model)) return false;
  }
  return true;
}

/** `#/history` + only the filters that differ from the default. */
export function historyHref(f: Partial<HistoryFilters>): string {
  const p = new URLSearchParams();
  if (f.q?.trim()) p.set("q", f.q.trim());
  if (f.lang) p.set("lang", f.lang);
  if (f.range && f.range !== "any") p.set("range", f.range);
  if (f.model) p.set("model", f.model);
  if (f.source) p.set("source", f.source);
  if (f.status) p.set("status", f.status);
  if (f.filtered) p.set("filtered", "1");
  // Change 41: a result link keeps the mode; without it the page opens in word search.
  if (f.by) p.set("by", "meaning");
  const s = p.toString();
  return s ? `#/history?${s}` : "#/history";
}

/** `#/history?q=budget&lang=ar&range=30d&model=turbo&source=link&status=done&by=meaning`. */
export function parseHistoryFilters(rawQuery: string): Partial<HistoryFilters> {
  const p = new URLSearchParams(rawQuery);
  const out: Partial<HistoryFilters> = parseSearchFilters(rawQuery);
  const model = p.get("model");
  const source = p.get("source");
  const status = p.get("status");
  if (isModelFilter(model)) out.model = model;
  if (isSourceFilter(source)) out.source = source;
  if (isJobStatusFilter(status)) out.status = status;
  return out;
}

/** The filters a URL names, with the page's defaults for everything it leaves out. */
export function historyFiltersFromRoute(route: Partial<HistoryFilters>): HistoryFilters {
  return { ...DEFAULT_HISTORY, ...route };
}

export const isFiltered = (f: HistoryFilters): boolean =>
  !!(f.q.trim() || f.lang || f.model || f.source || f.status || f.filtered || f.range !== "any");

/** ISO `since` for a date preset ("any" = no cut-off). Same presets as the search it folded in. */
export function sinceFor(range: SearchRange, now = new Date()): string | undefined {
  if (range === "any") return undefined;
  const d = new Date(now);
  if (range === "7d") d.setDate(d.getDate() - 7);
  else if (range === "30d") d.setDate(d.getDate() - 30);
  else d.setFullYear(d.getFullYear() - 1);
  return d.toISOString();
}

/** Maps the UI filters to GET /api/jobs query params (model and source are applied in the page). */
export function toQuery(f: HistoryFilters, cursor?: string, now?: Date): JobQuery {
  return { q: f.q.trim() || undefined, language: f.lang || undefined, status: f.status || undefined, since: sinceFor(f.range, now), limit: 50, cursor };
}

export function toCsv(rows: Job[]): string {
  const esc = (v: unknown) => {
    const s = v == null ? "" : String(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const head = ["id", "created_at", "filename", "source", "audio_sec", "language", "model", "worker", "status", "processing_sec", "speed_x", "segments", "error"];
  const lines = rows.map((j) => [j.id, j.created_at, j.filename, j.source, j.audio_sec, j.language ?? "", j.model ?? "", j.worker_label ?? "", j.status, j.processing_sec, j.speed_x, j.segment_count, j.error ?? ""].map(esc).join(","));
  return [head.join(","), ...lines].join("\n");
}
