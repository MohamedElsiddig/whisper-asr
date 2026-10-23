/**
 * P3.8 · S5 (change 38): helpers around a clean-up — the backend's `Cleanup` object, the "Show changes"
 * marks (the backend already computed the word diff), and the two inline confirms' numbers.
 */
import type { Cleanup, CleanedSegment, Segment } from "../api/types";

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);
const num = (v: unknown): number => (typeof v === "number" && isFinite(v) ? v : 0);
const STATUSES = ["running", "done", "failed", "stale"];
const MODES = ["original", "cleaned"];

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
  };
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
