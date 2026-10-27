import { hrefFor, navigate } from "./router";

/**
 * Change 52c (approved 2026-10-27): the transcript moved off Transcribe, so the job page's **Upload another ▾**
 * has to bring the Transcribe card back for one click. The request survives the route change in this tiny
 * store; the Transcribe page takes it on mount and does the same thing a click there would (the hash change
 * keeps the document, so the file picker still opens on the same user gesture).
 */
export type NewIntent = "file" | "record" | "call";

let pending: NewIntent | null = null;

export function requestNew(action: NewIntent): void {
  pending = action;
  navigate(hrefFor.transcribe);
}

/** Read and clear the pending request (one-shot: a later visit does not re-open the picker). */
export function takeNew(): NewIntent | null {
  const p = pending;
  pending = null;
  return p;
}
