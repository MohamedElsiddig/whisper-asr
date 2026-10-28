/**
 * P3.8 · S5 (change 38): helpers around a clean-up — the backend's `Cleanup` object, the "Show changes"
 * marks (the backend already computed the word diff), and the two inline confirms' numbers.
 */
import type { Cleanup, CleanupCopy, CleanupLatestRun, CleanupRun, CleanupStaleReason, CleanedSegment, Segment } from "../api/types";
import { wordDiff, type Tok } from "./compare";
import { MONTHS, fmtTimeHM } from "./format";
import { SOURCE_LABEL } from "./textmodel";

/**
 * Change 46: the helpers the cleaned-vs-original page adds on top of P3.8 S5/S6 — the pair keyed by `idx`
 * (never by time), the frozen attribution, the three stale causes and the run log.
 */
export interface PairRow {
  idx: number;
  t: number;
  /** The original line (editable on the job page; read-only here). */
  a: string;
  /** The cleaned line; empty when the copy has no line for this `idx`. */
  b: string;
  aToks: Tok[];
  bToks: Tok[];
  same: boolean;
  /** A line the owner edited after this copy was made (the amber rule + `edited` on the original side). */
  edited: boolean;
}

/**
 * Pair the stored cleaned copy with the original **by `idx`**, the only key that survives a re-run. A cleaned
 * line with no original (a backend that dropped or added a line) gets its own row instead of being hidden.
 */
export function pairRows(segments: Segment[], cleaned: CleanedSegment[], edited?: number[]): PairRow[] {
  const editedSet = new Set(edited ?? []);
  const byIdx = new Map(cleaned.map((c) => [c.idx, c]));
  const seen = new Set<number>();
  const rows: PairRow[] = [];
  for (const s of segments) {
    seen.add(s.idx);
    rows.push(row(s.idx, s.start, s.text.trim(), byIdx.get(s.idx)?.text.trim() ?? "", editedSet.has(s.idx)));
  }
  for (const c of cleaned) {
    if (seen.has(c.idx)) continue;
    rows.push(row(c.idx, c.start, "", c.text.trim(), editedSet.has(c.idx)));
  }
  return rows;
}

function row(idx: number, t: number, a: string, b: string, edited: boolean): PairRow {
  const d = wordDiff(a, b);
  return { idx, t, a, b, aToks: d.a, bToks: d.b, same: !d.a.some((x) => x.diff) && !d.b.some((x) => x.diff), edited };
}

/** "26 Oct, 09:42" — the strip's and the run log's timestamp. */
export function fmtAt(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (isNaN(+d)) return "—";
  return `${d.getDate()} ${MONTHS[d.getMonth()]}, ${fmtTimeHM(iso)}`;
}

/** Seconds as the strip writes them: "2.4 s". */
export const fmtSecs = (sec: number | null | undefined): string => (sec == null || !isFinite(sec) ? "—" : `${sec.toFixed(1)} s`);

/** `Only differences` is remembered per browser for this page only (A7) — never in the URL. */
const ONLY_KEY = "cleanupOnlyDiff";
export function readOnlyDiff(): boolean {
  try {
    return localStorage.getItem(ONLY_KEY) === "1";
  } catch {
    return false;
  }
}
export function writeOnlyDiff(v: boolean) {
  try {
    localStorage.setItem(ONLY_KEY, v ? "1" : "0");
  } catch {
    /* private mode */
  }
}

/** A run's outcome in the log: `kept · 7 lines` · `failed · no answer` · `replaced` (46d). */
export function runOutcome(r: CleanupRun, currentRunId: string | null): string {
  if (r.status === "running") return "running";
  if (r.status === "failed") return `failed · ${runFailureShort(r.error)}`;
  if (r.status === "cancelled") return "stopped";
  if (currentRunId && r.id === currentRunId) return `kept · ${r.lines_changed} ${r.lines_changed === 1 ? "line" : "lines"}`;
  return "replaced";
}

/** The failed row's short reason: the error's own sentence, cut to one clause. */
export function runFailureShort(error: string | null | undefined): string {
  const e = (error ?? "").replace(/^Clean up failed\s*[—–-]\s*the original transcript is unchanged\.\s*/i, "").trim();
  // The design's own short reason for the common case; anything else keeps its first clause.
  if (/stopped answering/i.test(e)) return "no answer";
  if (!e) return "no answer";
  return e.length > 24 ? `${e.slice(0, 23).trimEnd()}…` : e.replace(/\.$/, "");
}

/** `Copy the run log` (A1): one plain line per run, as the popover shows them. */
export function runLogText(runs: CleanupRun[], currentRunId: string | null): string {
  const head = "Clean-up runs on this transcript";
  return [head, ...runs.map((r) => `${fmtAt(r.started_at)} · ${r.model_label ?? r.model ?? "—"} · ${sourceName(r.source)} · ${runOutcome(r, currentRunId)}`)].join("\n");
}

export const sourceName = (s: CleanupRun["source"] | CleanupCopy["source"]): string => (s ? SOURCE_LABEL[s] ?? "Text model" : "Text model");

/** The strip's producer: `Built-in · Qwen3.5-2B` (the label is frozen at run time). */
export function producerText(copy: CleanupCopy | null): string {
  if (!copy) return "an unknown model";
  return `${sourceName(copy.source)} · ${copy.model_label ?? copy.model ?? "unknown model"}`;
}

/** The first-run failure's reason, without the sentence failureText() already leads with. */
export function failureReason(error: string | null | undefined): string {
  const f = failureText(error);
  const text = (f.text ?? "the text model stopped answering.").replace(/\.$/, "");
  // The design's sentence is "The clean-up failed: the text model stopped answering." — the backend's own
  // sentence keeps its "(2 of 7 parts)" tail, so only the leading capital is normalised.
  const stopped = text.match(/^the text model stopped answering(.*)$/i);
  if (stopped) return `the text model stopped answering${stopped[1] ?? ""}`.replace(/\s+$/, "");
  return text;
}


const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);
const num = (v: unknown): number => (typeof v === "number" && isFinite(v) ? v : 0);
const STATUSES = ["running", "done", "failed", "stale", "cancelled"];
const MODES = ["original", "cleaned"];
const SOURCES = ["lmstudio", "ollama", "builtin", "cloud"];

export function normaliseCleanup(v: unknown): Cleanup | null {
  if (!isObj(v)) return null;
  const raw = str(v.status);
  if (!raw || !STATUSES.includes(raw)) return null;
  // The backend also sends `stale: true` with the last run's status; the flag wins so an older
  // payload without `status: "stale"` still shows the out-of-date note (change 39).
  const status = v.stale === true && raw === "done" ? "stale" : raw;
  const mode = str(v.mode);
  return {
    status: status as Cleanup["status"],
    progress: num(v.progress),
    batches: num(v.batches),
    batches_done: num(v.batches_done),
    failed_batches: num(v.failed_batches),
    lines_changed: num(v.lines_changed),
    words_changed: num(v.words_changed),
    provider: str(v.provider) as Cleanup["provider"],
    model: str(v.model),
    error: str(v.error),
    sec: typeof v.sec === "number" && isFinite(v.sec) ? v.sec : null,
    created_at: str(v.created_at) ?? "",
    mode: mode && MODES.includes(mode) ? (mode as Cleanup["mode"]) : "original",
    lines_edited: num(v.lines_edited),
    // Change 46: the page needs the copy's frozen producer, the stale cause and the run log. Every one of
    // them is optional here, so a backend that has not shipped them yet degrades to the P3.8 fields above.
    copy: normaliseCopy(v.copy, v),
    stale_reason: staleReason(v.stale_reason, v),
    stale_count: typeof v.stale_count === "number" && isFinite(v.stale_count) ? v.stale_count : undefined,
    edited_idx: Array.isArray(v.edited_idx) ? v.edited_idx.filter((i): i is number => typeof i === "number" && isFinite(i)) : undefined,
    // Stage A1: the per-run pick's own risk and the worker's sentence; an older payload has neither.
    risk: v.risk === true,
    warning: str(v.warning),
    // Stage A: the newest run's own producer — what the picker names while a run is in flight (W1).
    run: normaliseLatestRun(v.run),
    runs: Array.isArray(v.runs) ? v.runs.flatMap((r) => { const row = normaliseRun(r); return row ? [row] : []; }) : undefined,
    runs_total: typeof v.runs_total === "number" && isFinite(v.runs_total) ? v.runs_total : undefined,
  };
}

/**
 * Change 46d: the copy's producer, frozen at run time. When the backend has not moved to `copy` yet, the
 * P3.8 fields describe the same run — the page shows them rather than an empty attribution.
 */
function normaliseCopy(v: unknown, parent: Record<string, unknown>): CleanupCopy | null {
  const o = isObj(v) ? v : null;
  const model = o ? str(o.model) : str(parent.model);
  const at = o ? str(o.at) ?? str(o.created_at) : str(parent.created_at);
  if (!model && !at) return null;
  const src = o ? str(o.source) : str(parent.provider);
  return {
    run_id: o ? str(o.run_id) : null,
    source: (src && SOURCES.includes(src) ? src : null) as CleanupCopy["source"],
    provider_id: o ? str(o.provider_id) : null,
    model,
    model_label: (o ? str(o.model_label) : null) ?? model,
    at: at || null,
    sec: o ? (typeof o.sec === "number" && isFinite(o.sec) ? o.sec : null) : (typeof parent.sec === "number" && isFinite(parent.sec) ? parent.sec : null),
    lines_changed: num(o ? o.lines_changed : parent.lines_changed),
    words_changed: num(o ? o.words_changed : parent.words_changed),
    transcript_model: o ? str(o.transcript_model) : null,
    ready: o && typeof o.ready === "boolean" ? o.ready : null,
    reason: o ? str(o.reason) : null,
  };
}

/**
 * Stage A (W1): the newest run as the single-job payload publishes it. All three fields are null-safe, and an
 * unrecognised status is `null` rather than the nearest guess — a picker that names a model must never be
 * driven by a status the browser invented.
 */
function normaliseLatestRun(v: unknown): CleanupLatestRun | null {
  if (!isObj(v)) return null;
  const provider = str(v.provider);
  const status = str(v.status);
  return {
    model: str(v.model),
    provider: (provider && SOURCES.includes(provider) ? provider : null) as CleanupLatestRun["provider"],
    status: (status && STATUSES.includes(status) ? status : null) as CleanupLatestRun["status"],
  };
}

/**
 * Change 46d: the stale cause, from `stale_reason` when the backend sends it (edits is the P3.8 default).
 */
function staleReason(raw: unknown, parent: Record<string, unknown>): CleanupStaleReason | null {
  const r = str(raw);
  if (r === "edits" || r === "transcript" || r === "filter") return r;
  // A backend from before #46 has only the edits case: `status: "stale"`.
  return parent.stale === true || parent.status === "stale" ? "edits" : null;
}

/** One run-log row; null when it carries no identity and no time (a malformed row is dropped, not guessed). */
export function normaliseRun(v: unknown): CleanupRun | null {
  if (!isObj(v)) return null;
  const started = str(v.started_at) ?? str(v.at);
  const id = str(v.id) ?? str(v.run_id);
  if (!id && !started) return null;
  const status = str(v.status) ?? str(v.outcome) ?? "done";
  const model = str(v.model);
  return {
    id: id ?? started ?? "",
    status: (["running", "done", "failed", "cancelled", "stale"].includes(status) ? status : "done") as CleanupRun["status"],
    source: (str(v.source) && SOURCES.includes(str(v.source)!) ? str(v.source) : null) as CleanupRun["source"],
    model,
    model_label: str(v.model_label) ?? model,
    started_at: started,
    finished_at: str(v.finished_at),
    batches: num(v.batches),
    failed_batches: num(v.failed_batches),
    lines_changed: num(v.lines_changed),
    error: str(v.error),
  };
}

/** Change 46d: `GET /api/jobs/{id}/cleanup` → the run log (newest 10) and the total retained (A3/A5). */
export function normaliseRuns(v: unknown): { runs: CleanupRun[]; total: number } {
  if (!isObj(v)) return { runs: [], total: 0 };
  const runs = Array.isArray(v.runs) ? v.runs.flatMap((r) => { const row = normaliseRun(r); return row ? [row] : []; }) : [];
  const total = typeof v.runs_total === "number" && isFinite(v.runs_total) ? v.runs_total : runs.length;
  return { runs, total };
}

/**
 * Stage A1: the per-run model pick's warning, ready to print — or null. Only a payload that says `risk: true`
 * **and** carries the worker's sentence has one.
 *
 * Stage A (S6): **verbatim** means verbatim — the sentence is handed back exactly as the worker wrote it. Only
 * an empty (or whitespace-only) string counts as "no warning"; trimming a real one would reprint the worker's
 * own words differently from how it wrote them.
 */
export function cleanupRisk(c: Cleanup | null | undefined): string | null {
  if (!c || c.risk !== true) return null;
  const w = c.warning;
  return typeof w === "string" && w.trim() ? w : null;
}

/** "3/7" while it runs: the batch count the backend reports. */
export function cleanupProgress(c: Cleanup | null): { done: number; total: number } | null {
  if (!c || !c.batches) return null;
  return { done: Math.min(c.batches, Math.max(0, c.batches_done)), total: c.batches };
}

/** 0–1 for the 2 px progress line under the sticky bar. */
export function cleanupFraction(c: Cleanup | null): number {
  if (!c) return 0;
  if (c.progress > 0) return Math.min(1, Math.max(0, c.progress));
  return c.batches ? Math.min(1, c.batches_done / c.batches) : 0;
}

export interface DiffToken {
  text: string;
  changed: boolean;
  /** The original word(s) this run replaced ("was: Kimam"). */
  was?: string;
}

/**
 * `changed_words` names the runs the model changed, in order — locate each `now` in the cleaned line so the
 * view can wrap it. (The backend did the diff; nothing is diffed at render time.)
 */
export function markedTokens(text: string, changes: { was: string; now: string }[]): DiffToken[] {
  const out: DiffToken[] = [];
  let pos = 0;
  for (const ch of changes) {
    const now = ch.now ?? "";
    if (!now) continue;
    const i = text.indexOf(now, pos);
    if (i < 0) continue;
    if (i > pos) out.push({ text: text.slice(pos, i), changed: false });
    out.push({ text: now, changed: true, was: ch.was || undefined });
    pos = i + now.length;
  }
  if (pos < text.length) out.push({ text: text.slice(pos), changed: false });
  return out;
}

/** The marks for one cleaned line, or null when the line did not change. */
export function changedLine(seg: CleanedSegment | undefined): DiffToken[] | null {
  if (!seg || !seg.changed || !seg.changed_words?.length) return null;
  return markedTokens(seg.text, seg.changed_words);
}

/**
 * A failed run's error already starts with the sentence the design uses as the lead; split it so the state
 * line shows the lead in bold and the reason after it.
 */
export function failureText(error: string | null | undefined): { lead: string; text?: string } {
  const lead = "Clean up failed — the original transcript is unchanged.";
  const e = (error ?? "").trim();
  if (!e) return { lead, text: "The text model stopped answering." };
  if (e.startsWith(lead)) {
    const rest = e.slice(lead.length).trim();
    return { lead, text: rest || undefined };
  }
  return { lead, text: e };
}

/** The cloud confirm's numbers: "14 lines (905 characters)". */
export function cloudAskCounts(segments: Segment[]): { lines: number; characters: number } {
  return {
    lines: segments.length,
    characters: segments.reduce((n, s) => n + s.text.trim().length, 0),
  };
}

/** "Send 14 lines (905 characters) to OpenAI · gpt-4o-mini?" (the second line is always "The text leaves this machine."). */
export function cloudAskText(segments: Segment[], name: string): string {
  const { lines, characters } = cloudAskCounts(segments);
  return `Send ${lines} lines (${characters.toLocaleString("en-US")} characters) to ${name}?`;
}

export interface SegmentDiff {
  /** Cleaned-segment idx → its marked runs (only changed lines). */
  tokens: Map<number, DiffToken[]>;
  /** Cleaned-segment idx → the line changed at all. */
  lines: Set<number>;
  words: number;
}

/** The "Show changes" marks, built once from the backend's own per-line diff. */
export function diffOf(cleaned: CleanedSegment[]): SegmentDiff {
  const tokens = new Map<number, DiffToken[]>();
  const lines = new Set<number>();
  let words = 0;
  for (const s of cleaned) {
    const t = changedLine(s);
    if (!t) continue;
    tokens.set(s.idx, t);
    lines.add(s.idx);
    words += t.filter((x) => x.changed).length;
  }
  return { tokens, lines, words };
}
