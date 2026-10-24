import type { SearchHit, SearchQuery } from "../api/types";
import { MONTHS, fmtClock, fmtTimeHM } from "./format";

/** Change 35a (approved): the Search page's filters. */
export type SearchRange = "any" | "7d" | "30d" | "1y";
export const SEARCH_RANGES: readonly { value: SearchRange; label: string }[] = [
  { value: "any", label: "Any time" },
  { value: "7d", label: "Last 7 days" },
  { value: "30d", label: "Last 30 days" },
  { value: "1y", label: "Last year" },
];
export const isSearchRange = (v: string | null | undefined): v is SearchRange => SEARCH_RANGES.some((r) => r.value === v);

export type SearchLang = "" | "ar" | "en";

export interface SearchFilters {
  q: string;
  lang: SearchLang;
  range: SearchRange;
  filtered: boolean;
  /** P3.8 · S7 (change 41): "Search by meaning". Off by default; a #35 request is byte-identical. */
  by?: boolean;
}

export const DEFAULT_SEARCH: SearchFilters = { q: "", lang: "", range: "any", filtered: false, by: false };

/**
 * Change 41: the mode is remembered per browser (`localStorage["search.meaning"]`) and mirrored in the
 * URL (`&by=meaning`), exactly like the other filters. A private-mode browser just never remembers it.
 */
export const MEANING_KEY = "search.meaning";
export function readMeaningPref(): boolean {
  try {
    return localStorage.getItem(MEANING_KEY) === "1";
  } catch {
    return false;
  }
}
export function writeMeaningPref(on: boolean): void {
  try {
    localStorage.setItem(MEANING_KEY, on ? "1" : "0");
  } catch {
    /* storage disabled: the switch still works for this page */
  }
}

/**
 * The backend drops query words under 2 characters and 400s a query left with none ("a", "a b").
 * Until there is one real word the page stays on the before-typing state instead of flashing an error.
 *
 * Combining marks are stripped first, like the index does: `\p{L}` does not include Arabic harakat, so
 * splitting `مُحَمَّد` as written would leave four one-letter fragments and never search a name.
 */
export function isSearchable(q: string): boolean {
  return q.replace(/\p{M}/gu, "").split(/[^\p{L}\p{N}]+/u).some((t) => t.length >= 2);
}

/**
 * `#/search?q=budget&lang=ar&range=30d&filtered=1` → the filters it names. Older links that carry an
 * absolute `since=` timestamp map back to the nearest preset, so the chip and the request agree.
 */
export function parseSearchFilters(rawQuery: string, now = new Date()): Partial<SearchFilters> {
  const p = new URLSearchParams(rawQuery);
  const out: Partial<SearchFilters> = {};
  const q = p.get("q")?.trim();
  const lang = p.get("lang");
  const range = p.get("range");
  const since = p.get("since");
  if (q) out.q = q;
  if (lang === "ar" || lang === "en") out.lang = lang;
  if (isSearchRange(range)) out.range = range;
  else if (since) {
    const r = rangeForSince(since, now);
    if (r) out.range = r;
  }
  const filtered = p.get("filtered");
  if (filtered === "1" || filtered === "true") out.filtered = true;
  // P3.8 · S7: `by=meaning` is the literal in the approved mockup; `by=1` is accepted as the same switch.
  const by = p.get("by");
  if (by === "meaning" || by === "1" || by === "true") out.by = true;
  return out;
}

/** The preset a `since=` timestamp was (probably) made from; null when it matches none. */
export function rangeForSince(since: string, now = new Date()): SearchRange | null {
  const t = Date.parse(since);
  if (!isFinite(t)) return null;
  const days = (now.getTime() - t) / 86_400_000;
  const near = (d: number) => Math.abs(days - d) < 1.5;
  if (near(7)) return "7d";
  if (near(30)) return "30d";
  if (near(365) || near(366)) return "1y";
  return null;
}

/** The page's own URL (bookmarkable); the page writes it with `replaceState`, so Back keeps working. */
export function searchHref(f: Partial<SearchFilters>): string {
  const p = new URLSearchParams();
  if (f.q?.trim()) p.set("q", f.q.trim());
  if (f.lang) p.set("lang", f.lang);
  if (f.range && f.range !== "any") p.set("range", f.range);
  if (f.filtered) p.set("filtered", "1");
  // Change 41: a result link keeps the mode; without it the page opens in word search.
  if (f.by) p.set("by", "meaning");
  const s = p.toString();
  return s ? `#/search?${s}` : "#/search";
}

/** ISO `since` for a preset ("any" = the whole index). */
export function sinceForRange(range: SearchRange, now = new Date()): string | undefined {
  if (range === "any") return undefined;
  const d = new Date(now);
  if (range === "7d") d.setDate(d.getDate() - 7);
  else if (range === "30d") d.setDate(d.getDate() - 30);
  else d.setFullYear(d.getFullYear() - 1);
  return d.toISOString();
}

/** The backend's cap for one recording's snippets (`per_recording`, 3..50). */
export const PER_RECORDING_MAX = 50;

/** POST /api/search body. `limit` is 20 recordings, the contract's default page size. */
export function searchBody(f: SearchFilters, cursor?: string, now = new Date()): SearchQuery {
  const since = sinceForRange(f.range, now);
  return {
    q: f.q.trim(),
    ...(f.lang ? { language: f.lang } : {}),
    ...(since ? { since } : {}),
    include_filtered: f.filtered,
    ...(f.by ? { mode: "meaning" as const } : {}),
    limit: 20,
    ...(cursor ? { cursor } : {}),
  };
}

/**
 * Body for "Show N more in this recording": every match for one recording (up to the API's cap),
 * best first. No `limit`/`cursor` — those page recordings, and this asks for one recording's lines.
 */
export function recordingBody(f: SearchFilters, jobId: string, now = new Date()): SearchQuery {
  const since = sinceForRange(f.range, now);
  return {
    q: f.q.trim(),
    ...(f.lang ? { language: f.lang } : {}),
    ...(since ? { since } : {}),
    include_filtered: f.filtered,
    ...(f.by ? { mode: "meaning" as const } : {}),
    job_id: jobId,
    per_recording: PER_RECORDING_MAX,
  };
}

// ---------------------------------------------------------------- results
export interface SearchGroup {
  job_id: string;
  filename: string;
  created_at: string;
  model: string | null;
  language: string | null;
  audio_sec: number | null;
  /** Matching segments in this recording (the backend's count, not the loaded snippets). */
  matched: number;
  hits: SearchHit[];
}

/** Group the flat hit list by recording, keeping the backend's order (newest recording first). */
export function groupHits(hits: SearchHit[]): SearchGroup[] {
  const out: SearchGroup[] = [];
  const by = new Map<string, SearchGroup>();
  for (const h of hits) {
    let g = by.get(h.job_id);
    if (!g) {
      g = {
        job_id: h.job_id,
        filename: h.filename,
        created_at: h.created_at,
        model: h.model ?? null,
        language: h.language ?? null,
        audio_sec: h.audio_sec ?? null,
        matched: h.matched ?? 0,
        hits: [],
      };
      by.set(h.job_id, g);
      out.push(g);
    }
    g.hits.push(h);
  }
  return out;
}

/**
 * A recording's own hits: the page's first snippets plus the rest loaded by "Show more", in order.
 * Identity is the segment index — two-channel segments can share a `start`, so a start is only the
 * fallback for a backend that does not send `idx`.
 */
export function mergeHits(base: SearchHit[], extra: SearchHit[]): SearchHit[] {
  const key = (h: SearchHit) => (h.idx != null ? `${h.job_id}:i${h.idx}` : `${h.job_id}:s${h.start}`);
  const seen = new Set(base.map(key));
  const out = [...base];
  for (const h of extra) {
    const k = key(h);
    if (seen.has(k)) continue;
    seen.add(k);
    out.push(h);
  }
  return out;
}

const LANG_LABEL: Record<string, string> = { ar: "Arabic", en: "English" };

/** Group meta: `26 Oct · 14:02 · whisper-large-v3 · Arabic · 26:14`. */
export function hitMeta(h: { created_at: string; model: string | null; language: string | null; audio_sec: number | null }): string {
  const parts: string[] = [];
  const d = new Date(h.created_at);
  if (!isNaN(+d)) {
    parts.push(`${d.getDate()} ${MONTHS[d.getMonth()]}`);
    parts.push(fmtTimeHM(h.created_at));
  }
  if (h.model) parts.push(h.model);
  if (h.language) parts.push(LANG_LABEL[h.language] ?? h.language.toUpperCase());
  if (h.audio_sec != null && isFinite(h.audio_sec)) parts.push(fmtClock(h.audio_sec));
  return parts.join(" · ");
}

export interface MarkedPart {
  text: string;
  mark?: boolean;
}

const ENTITIES: Record<string, string> = {
  "&amp;": "&",
  "&lt;": "<",
  "&gt;": ">",
  "&quot;": '"',
  "&#39;": "'",
  "&#x27;": "'",
};
const decode = (s: string) => s.replace(/&(?:amp|lt|gt|quot|#39|#x27);/g, (m) => ENTITIES[m] ?? m);

/**
 * The backend sends the snippet HTML-escaped with only its own `<mark>` markers restored, so it is
 * split into plain and marked parts here — never rendered as HTML (a transcript containing `<script>`
 * stays text) — and the escaped entities are decoded for display.
 */
export function markedSnippet(snippet: string): MarkedPart[] {
  const out: MarkedPart[] = [];
  let mark = false;
  for (const chunk of snippet.split(/(<\/?mark>)/)) {
    if (chunk === "<mark>") {
      mark = true;
      continue;
    }
    if (chunk === "</mark>") {
      mark = false;
      continue;
    }
    if (!chunk) continue;
    out.push(mark ? { text: decode(chunk), mark: true } : { text: decode(chunk) });
  }
  return out.length ? out : [{ text: decode(snippet) }];
}

// ---------------------------------------------------------------- the jump (35d)
/**
 * Why the job page shows `Opened at 13:32 · “budget”`: the URL only carries `?t=`, so the search page
 * leaves the query here for the job it is about to open. A stale entry never leaks into another jump
 * because the time has to match too.
 */
let pending: { q: string; at: number } | null = null;

export function rememberJump(q: string, at: number): void {
  const term = q.trim();
  pending = term ? { q: term, at } : null;
}

export function jumpQuery(at: number): string | null {
  return pending && Math.abs(pending.at - at) < 0.06 ? pending.q : null;
}

// ---------------------------------------------------------------- change 41: meaning hits
/** A hit's kind. No `via` (an older backend, or word search off) means it matched words. */
export type HitVia = "word" | "meaning";
export const viaOf = (h: { via?: string | null }): HitVia => (h.via === "meaning" ? "meaning" : "word");

/**
 * Badges appear only when the list holds both kinds (decision 41b): with one kind the `<mark>` already
 * says why the line is there, and a badge on every row would be noise.
 */
export function isMixed(hits: { via?: string | null }[]): boolean {
  let word = false, meaning = false;
  for (const h of hits) {
    if (viaOf(h) === "meaning") meaning = true;
    else word = true;
    if (word && meaning) return true;
  }
  return false;
}

/** `· 5 by meaning`: the response's own count, or what the loaded hits show when it is absent. */
export function meaningCount(hits: { via?: string | null }[], byMeaning?: number | null): number {
  if (typeof byMeaning === "number" && isFinite(byMeaning)) return Math.max(0, byMeaning);
  return hits.filter((h) => viaOf(h) === "meaning").length;
}

/**
 * The count line's right-hand note. Word search keeps #35's `newest first`; with the mode on the note
 * says whether the meaning layer actually answered, so `best match first` never lies while building.
 */
export function meaningNote(o: {
  on: boolean;
  /** The index status, when it has loaded. */
  index: "none" | "building" | "ready" | "error" | null;
  /** The search response's own account of the meaning layer, when the backend sends it. */
  semantic?: { used: boolean; reason?: string } | null;
  /** How many matches came from meaning. */
  byMeaning: number;
}): string {
  if (!o.on) return "newest first";
  const byMeaning = o.byMeaning > 0;
  if (o.semantic) {
    if (o.semantic.used) return byMeaning ? "best match first" : "no meaning matches";
    return o.semantic.reason === "building" ? "word matches only for now" : "word matches only";
  }
  if (o.index === "building") return "word matches only for now";
  if (o.index === "none" || o.index === "error") return "word matches only";
  if (o.index === "ready") return byMeaning ? "best match first" : "no meaning matches";
  // The status has not answered yet: claim only what the hits prove.
  return byMeaning ? "best match first" : "word matches only";
}

