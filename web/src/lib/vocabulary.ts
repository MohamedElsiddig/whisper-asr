import type { VocabCandidate, VocabularyList, VocabularyTerm } from "../api/types";

/**
 * P3.8 · S1 (change 33): the prompt budget. Whisper reads `initial_prompt` only up to ~223 tokens,
 * which the plan measures as 550 characters; past that it ignores the end of the list.
 */
export const VOCAB_BUDGET = 550;
/** ", " between two terms. */
const SEP = 2;
/** The backend labels the list inside the prompt (`vocabulary.PREFIX`); the block — and the cap — count it. */
export const VOCAB_PREFIX = "Names and terms: ";

/** Backend limits (`vocabulary.py`): 80 characters a term, 500 terms a paste. */
export const MAX_TERM = 80;
export const MAX_IMPORT_TERMS = 500;
/** The backend's closed lists (`vocabulary.KINDS` / `LANGS`); anything else is rejected with a reason. */
export const VOCAB_KINDS = ["term", "person", "org", "product", "place"];
export const VOCAB_LANGS = ["ar", "en"];

export interface PromptBudget {
  /** Characters of the term block actually sent. */
  chars: number;
  /** Ids of the enabled terms Whisper would not receive. */
  omitted: Set<string>;
}

/**
 * The term block the backend builds (`vocabulary.plan` with an empty user prompt): `Names and terms: `
 * then the enabled terms in list order, joined by ", ", capped at `budget`. This is **terms-only** —
 * the owner's own prompt is never part of the count and is never truncated by it.
 * The first term that does not fit **and every term after it** are left out — no mid-word trimming,
 * and a later short term never jumps the queue. Disabled terms are skipped. With the setting off
 * nothing is sent, so the meter is 0 and no term is "not sent" for budget reasons.
 */
export function promptBudget(terms: VocabularyTerm[], budget = VOCAB_BUDGET, on = true): PromptBudget {
  const omitted = new Set<string>();
  if (!on) return { chars: 0, omitted };
  let chars = 0;
  let sent = 0;
  for (const t of terms) {
    if (!t.enabled) continue;
    const add = (sent ? SEP : VOCAB_PREFIX.length) + t.term.length;
    if (omitted.size > 0 || chars + add > budget) {
      omitted.add(String(t.id));
      continue;
    }
    chars += add;
    sent += 1;
  }
  return { chars, omitted };
}

/** One parsed import line (`term` or `term,kind,lang`). */
export interface ImportRow {
  term: string;
  kind: string | null;
  lang: string | null;
}
/** A line that will not be imported, and why (the backend's own wording where it has one). */
export interface ImportSkip {
  term: string;
  why: string;
}
export interface ImportPlan {
  rows: ImportRow[];
  /** A saved term or an earlier line of the paste, case-insensitive. */
  duplicates: number;
  /** Bad lines: empty or too long, an unknown kind/lang, or past the 500-term cap — with the reason. */
  invalid: ImportSkip[];
  /** Everything that will not be imported (`duplicates + invalid.length`). */
  skipped: number;
}

/** Collapse whitespace the way the backend's `_clean_term` does — a term is one line. */
const oneLine = (s: string) => s.trim().split(/\s+/).join(" ");

/**
 * Validates a paste with the backend's rules so the preview never promises rows the API will reject:
 * `term` or `term,kind,lang` one per line, blank lines ignored, 1..80 characters, kind one of the five,
 * lang `ar`/`en`, duplicates skipped case-insensitively, at most 500 rows per paste.
 * Bad lines keep their reason and are **not** counted as duplicates.
 */
export function planImport(text: string, existing: VocabularyTerm[]): ImportPlan {
  const seen = new Set(existing.map((t) => t.term.trim().toLowerCase()));
  const rows: ImportRow[] = [];
  const invalid: ImportSkip[] = [];
  let duplicates = 0;
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    const [rawTerm = "", rawKind = "", rawLang = ""] = line.split(",").map((s) => s.trim());
    const term = oneLine(rawTerm);
    const kind = rawKind.toLowerCase();
    const lang = rawLang.toLowerCase();
    if (!term) {
      invalid.push({ term: line.slice(0, MAX_TERM), why: "term must not be empty" });
      continue;
    }
    if (term.length > MAX_TERM) {
      invalid.push({ term: term.slice(0, MAX_TERM), why: `term must be at most ${MAX_TERM} characters` });
      continue;
    }
    if (kind && !VOCAB_KINDS.includes(kind)) {
      invalid.push({ term, why: `kind must be one of ${VOCAB_KINDS.join(", ")}` });
      continue;
    }
    if (lang && !VOCAB_LANGS.includes(lang)) {
      invalid.push({ term, why: `lang must be one of ${VOCAB_LANGS.join(", ")}` });
      continue;
    }
    const key = term.toLowerCase();
    if (seen.has(key)) {
      duplicates += 1;
      continue;
    }
    if (rows.length >= MAX_IMPORT_TERMS) {
      invalid.push({ term, why: `only ${MAX_IMPORT_TERMS} terms can be imported at once` });
      continue;
    }
    seen.add(key);
    rows.push({ term, kind: kind || null, lang: lang || null });
  }
  return { rows, duplicates, invalid, skipped: duplicates + invalid.length };
}

const str = (v: unknown) => (typeof v === "string" && v.trim() ? v : null);
const num = (v: unknown) => (typeof v === "number" && Number.isFinite(v) ? v : null);

function termOf(raw: unknown): VocabularyTerm | null {
  if (!raw || typeof raw !== "object") return null;
  const t = raw as Record<string, unknown>;
  if (typeof t.term !== "string" || !t.term.trim()) return null;
  return {
    id: String(t.id ?? t.term),
    term: t.term,
    kind: str(t.kind),
    lang: str(t.lang),
    note: str(t.note),
    enabled: t.enabled !== false,
    source: str(t.source),
    weight: num(t.weight),
  };
}

/**
 * Reads `GET /api/vocabulary` defensively: the shipped contract is
 * `{terms, chars_used, budget, omitted, not_sent_ids, on}`, the design doc also names `chars_max`,
 * and a backend without the endpoint (or an old one) may answer `[]`. A missing budget or omission
 * list is derived with `promptBudget`, the same terms-only rule the server uses, so the meter and the
 * `not sent` chips agree with the API. `on: false` sends nothing: 0 used, no term "not sent".
 */
export function normalizeVocabulary(raw: unknown): VocabularyList {
  const body = (Array.isArray(raw) ? { terms: raw } : raw && typeof raw === "object" ? (raw as Record<string, unknown>) : {}) as Record<string, unknown>;
  const terms = (Array.isArray(body.terms) ? body.terms : [])
    .map(termOf)
    .filter((t): t is VocabularyTerm => t !== null);
  const on = body.on !== false;
  const budget = num(body.budget) ?? num(body.chars_max) ?? VOCAB_BUDGET;
  const computed = promptBudget(terms, budget, on);
  // The backend sends both: `omitted` is the count and `not_sent_ids` the ids. The brief's shape
  // names the ids `omitted`; either array wins, a bare count is re-derived with the same rule.
  const rawOmitted = Array.isArray(body.not_sent_ids) ? body.not_sent_ids : body.omitted;
  return {
    terms,
    budget,
    on,
    chars_used: on ? num(body.chars_used) ?? computed.chars : 0,
    omitted: on && Array.isArray(rawOmitted) ? [...new Set(rawOmitted.map(String))] : [...computed.omitted],
  };
}

/** `POST /api/vocabulary/import` answers `skipped_count` plus a `skipped` list of `{term, why}`. */
export function skippedCount(res: { skipped?: number | unknown[]; skipped_count?: number }): number {
  if (typeof res.skipped_count === "number") return res.skipped_count;
  if (typeof res.skipped === "number") return res.skipped;
  return Array.isArray(res.skipped) ? res.skipped.length : 0;
}

/** The server's `skipped` reasons, normalised; a bare count (old backend) yields no reasons. */
export function skippedReasons(res: { skipped?: number | unknown[] }): ImportSkip[] {
  if (!Array.isArray(res.skipped)) return [];
  return res.skipped.map((x) => {
    const r = (x && typeof x === "object" ? x : {}) as Record<string, unknown>;
    return {
      term: typeof r.term === "string" ? r.term : "",
      why: typeof r.why === "string" ? r.why : "skipped",
    };
  });
}

// ---------------------------------------------------------------- P3.8 · S6 (change 40): suggestions

/** How many suggestions the panel keeps: newest first, the 21st drops the oldest (the backend's rule too). */
export const CANDIDATE_CAP = 20;

const int = (v: unknown): number | null => {
  const n = typeof v === "string" ? Number(v) : v;
  return typeof n === "number" && Number.isFinite(n) ? n : null;
};
/** Numbers may arrive as strings from a backend built around form values. */
const numLoose = int;

function candidateOf(raw: unknown): VocabCandidate | null {
  if (!raw || typeof raw !== "object") return null;
  const c = raw as Record<string, unknown>;
  const term = typeof c.term === "string" ? c.term.trim() : "";
  if (!term) return null;
  const id = c.id == null ? "" : String(c.id);
  if (!id) return null;
  return {
    id,
    term,
    from: str(c.from) ?? str(c.from_term) ?? str(c.original) ?? null,
    job_id: c.job_id == null ? null : String(c.job_id),
    filename: str(c.filename) ?? str(c.file) ?? null,
    t: numLoose(c.t) ?? numLoose(c.start) ?? null,
    edits: Math.max(1, int(c.edits) ?? 1),
    score: numLoose(c.score) ?? 0,
    context: str(c.context) ?? str(c.snippet) ?? str(c.line) ?? null,
    created_at: str(c.created_at) ?? "",
  };
}

/**
 * Reads `GET /api/vocabulary/candidates`. The brief names `{items}`; the design doc also mentions a
 * count, and another shape may answer `{candidates}` / `{suggestions}` / a bare array. Rows without an
 * id or a term are dropped — they could be neither accepted nor dismissed.
 */
export function normaliseCandidates(raw: unknown): VocabCandidate[] {
  const body = raw && typeof raw === "object" && !Array.isArray(raw) ? (raw as Record<string, unknown>) : {};
  const list = Array.isArray(raw)
    ? raw
    : Array.isArray(body.items)
      ? body.items
      : Array.isArray(body.candidates)
        ? body.candidates
        : Array.isArray(body.suggestions)
          ? body.suggestions
          : [];
  return list.map(candidateOf).filter((c): c is VocabCandidate => c !== null);
}

/** The evidence on a row: "3 edits" / "1 edit". */
export function candidateEdits(n: number): string {
  const v = Number.isFinite(n) && n > 1 ? Math.round(n) : 1;
  return `${v} ${v === 1 ? "edit" : "edits"}`;
}

/** `POST …/accept` answers the created term (`{term}` or the term itself); null when it says nothing usable. */
export function normaliseAcceptedTerm(raw: unknown): VocabularyTerm | null {
  const body = raw && typeof raw === "object" && !Array.isArray(raw) ? (raw as Record<string, unknown>) : {};
  const inner = body.term;
  if (inner && typeof inner === "object") return termOf(inner);
  if (typeof inner === "string" && inner.trim()) return termOf({ term: inner, id: body.id });
  return termOf(body);
}

export interface AcceptAllResult {
  added: number;
  terms: VocabularyTerm[];
  skipped: { id: string; why: string }[];
}

/** `POST …/accept-all` answers `{added, terms?, skipped?: [{id, why}]}`; a bare count is honoured too. */
export function normaliseAcceptAll(raw: unknown): AcceptAllResult {
  const body = raw && typeof raw === "object" && !Array.isArray(raw) ? (raw as Record<string, unknown>) : {};
  const terms = (Array.isArray(body.terms) ? body.terms : [])
    .map(termOf)
    .filter((t): t is VocabularyTerm => t !== null);
  const skipped = (Array.isArray(body.skipped) ? body.skipped : []).map((x) => {
    const r = (x && typeof x === "object" ? x : {}) as Record<string, unknown>;
    return { id: r.id == null ? "" : String(r.id), why: typeof r.why === "string" ? r.why : "skipped" };
  });
  return { added: int(body.added) ?? terms.length, terms, skipped };
}
