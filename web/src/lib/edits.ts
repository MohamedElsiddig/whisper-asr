/**
 * P3.8 · S6 (change 39): reading the line-edit round trip.
 *
 * `PATCH /api/jobs/{id}/segments/{idx}` answers the **previous** text (Undo re-saves it) and the stored
 * segment. The backend is landing in parallel, so the fields are read defensively — a body that only
 * carries the new text still gives a usable row, and the text we sent is the last resort.
 */
import { ApiError } from "../api/client";
import type { SegmentEdit } from "../api/types";

export const EMPTY_LINE = "A line can't be empty.";
export const SAVE_FAILED = "Couldn't save this line. Try again.";

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const text = (v: unknown): string | null => (typeof v === "string" ? v : null);
const idxOf = (v: unknown): number | null => {
  const n = typeof v === "string" ? Number(v) : v;
  return typeof n === "number" && Number.isFinite(n) ? n : null;
};

export function normaliseSegmentEdit(raw: unknown, idx: number, sent: string): SegmentEdit {
  const body = isObj(raw) ? raw : {};
  const seg = isObj(body.segment) ? body.segment : {};
  const previous =
    text(body.previous) ?? text(body.previous_text) ?? text(body.from) ?? text(seg.previous) ?? "";
  const next = text(seg.text) ?? text(body.text) ?? sent;
  return {
    idx: idxOf(seg.idx) ?? idxOf(body.idx) ?? idx,
    previous,
    text: next.trim() ? next : sent,
  };
}

/**
 * The sentence under the open editor.
 *
 * A **4xx** is the backend refusing this line — 409 while the job runs or Live records, 422 for an empty or
 * over-long line, 404 for a line that no longer exists — so its own reason is the useful one. A 5xx or a
 * network failure may be transient, and "Try again." is then the honest instruction.
 */
export function lineSaveError(e: unknown): string {
  if (e instanceof ApiError && e.status >= 400 && e.status < 500) {
    const raw = (e.detail ?? e.message ?? "").trim();
    if (raw) return /empty/i.test(raw) ? EMPTY_LINE : `Couldn't save this line. ${raw}`;
  }
  return SAVE_FAILED;
}
