/** P3.7 compare: align two transcripts of the same audio by time, word-level LCS diff, and a summary. */
import type { Segment } from "../api/types";

export interface Tok {
  w: string;
  /** true = only in this side (struck red on the left, green on the right) */
  diff: boolean;
}
export interface CompareRow {
  t: number;
  a: string;
  b: string;
  aToks: Tok[];
  bToks: Tok[];
  same: boolean;
}

const words = (s: string) => s.trim().split(/\s+/).filter(Boolean);

/** Word LCS; marks the words that only one side has. Exact match (punctuation counts, as in the mockup). */
export function wordDiff(a: string, b: string): { a: Tok[]; b: Tok[] } {
  const x = words(a), y = words(b);
  const n = x.length, m = y.length;
  const L = Array.from({ length: n + 1 }, () => new Int32Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) L[i][j] = x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const keepA = new Array(n).fill(false), keepB = new Array(m).fill(false);
  let i = 0, j = 0;
  while (i < n && j < m) {
    if (x[i] === y[j]) {
      keepA[i++] = true;
      keepB[j++] = true;
    } else if (L[i + 1][j] >= L[i][j + 1]) i++;
    else j++;
  }
  return { a: x.map((w, k) => ({ w, diff: !keepA[k] })), b: y.map((w, k) => ({ w, diff: !keepB[k] })) };
}

/**
 * One row per segment of the base transcript (A); B's segments go to the A row their midpoint falls in,
 * so different segment boundaries still line up. B text before A's first segment joins the first row.
 */
export function alignRows(aSegs: Segment[], bSegs: Segment[]): CompareRow[] {
  const A = [...aSegs].sort((p, q) => p.start - q.start);
  const B = [...bSegs].sort((p, q) => p.start - q.start);
  if (!A.length) return B.map((s) => row(s.start, "", s.text));
  const bucket: string[][] = A.map(() => []);
  for (const s of B) {
    const mid = (s.start + s.end) / 2;
    let k = 0;
    while (k + 1 < A.length && A[k + 1].start <= mid) k++;
    bucket[k].push(s.text.trim());
  }
  return A.map((s, k) => row(s.start, s.text.trim(), bucket[k].join(" ")));
}

function row(t: number, a: string, b: string): CompareRow {
  const d = wordDiff(a, b);
  return { t, a, b, aToks: d.a, bToks: d.b, same: !d.a.some((x) => x.diff) && !d.b.some((x) => x.diff) };
}

export interface CompareSummary {
  pctDiff: number; // 0–100, share of words only one side has
  names: [string, string][]; // [A word, B word] pairs that look like name spellings
  rowsDiffer: number;
}

const strip = (w: string) => w.replace(/^[^\p{L}\p{N}]+|[^\p{L}\p{N}]+$/gu, "");
const looksLikeName = (w: string) => /^[A-Z][a-z]{2,}$/.test(w);

export function summarize(rows: CompareRow[]): CompareSummary {
  let total = 0, diff = 0, rowsDiffer = 0;
  const names: [string, string][] = [];
  const seen = new Set<string>();
  for (const r of rows) {
    total += r.aToks.length + r.bToks.length;
    diff += r.aToks.filter((t) => t.diff).length + r.bToks.filter((t) => t.diff).length;
    if (!r.same) rowsDiffer++;
    // name candidates: a single changed capitalised word on each side, at the same position among the changes
    const ad = r.aToks.filter((t) => t.diff).map((t) => strip(t.w));
    const bd = r.bToks.filter((t) => t.diff).map((t) => strip(t.w));
    for (let k = 0; k < Math.min(ad.length, bd.length); k++) {
      const p = ad[k], q = bd[k];
      if (p !== q && looksLikeName(p) && looksLikeName(q) && !seen.has(p + "|" + q)) {
        seen.add(p + "|" + q);
        names.push([p, q]);
      }
    }
  }
  return { pctDiff: total ? Math.round((diff / total) * 100) : 0, names: names.slice(0, 2), rowsDiffer };
}
