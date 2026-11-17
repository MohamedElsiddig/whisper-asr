import { useSyncExternalStore } from "react";
import { uploadJob, ApiError, type UploadOpts } from "../api/client";
import { loadDetail, upsertJob } from "../api/store";
import type { Job, Lang } from "../api/types";
import { dropNoteTarget, hrefFor, navigate } from "./router";
import { turboArErrorText } from "./turboAr";

/** The one in-flight upload (shown as a card in the job area). */
export interface UploadState {
  name: string;
  loaded: number;
  total: number;
  startedAt: number;
  error: string | null;
}

let cur: UploadState | null = null;
let ctrl: AbortController | null = null;
const subs = new Set<() => void>();
const set = (u: UploadState | null) => {
  cur = u;
  subs.forEach((f) => f());
};
export function useUpload() {
  return useSyncExternalStore(
    (f) => {
      subs.add(f);
      return () => subs.delete(f);
    },
    () => cur,
    () => cur,
  );
}

/** #82-2: the target note was deleted (404) or is in Trash (409) — no job was made, so the request is sent again without it. */
export const noteGone = (e: unknown) =>
  e instanceof ApiError && ["note_not_found", "note_in_trash"].includes((e.body as { code?: string } | null)?.code ?? "");

// #82-2: the job that fell back to its own note; its page says so once (the app has no toasts).
let goneJob: string | null = null;
const goneSubs = new Set<() => void>();
export function setNoteGoneJob(id: string | null) {
  goneJob = id;
  goneSubs.forEach((f) => f());
}
export const useNoteGoneJob = () =>
  useSyncExternalStore(
    (f) => (goneSubs.add(f), () => void goneSubs.delete(f)),
    () => goneJob,
    () => goneJob,
  );

export function cancelUpload() {
  ctrl?.abort();
  ctrl = null;
  set(null);
}
export function dismissUpload() {
  if (cur?.error) set(null);
}

/** Resolves with the created job, or null when the upload failed or was cancelled (the card shows why). */
export async function startUpload(blob: Blob, name: string, opts: { language: Lang; prompt: string; source: UploadOpts["source"]; meeting?: UploadOpts["meeting"]; workerId?: string | null; model?: string | null; channels?: 1 | 2; marks?: { t: number; note: string }[]; noteId?: string | null }): Promise<Job | null> {
  ctrl?.abort();
  const c = new AbortController();
  ctrl = c;
  set({ name, loaded: 0, total: blob.size, startedAt: performance.now(), error: null });
  let last = 0;
  let o = opts;
  try {
    const post = (noteId?: string | null) =>
      uploadJob(blob, name, {
        ...o,
        noteId,
        signal: c.signal,
        onProgress: (loaded, total) => {
          const now = performance.now();
          if (now - last < 120 && loaded < total) return; // throttle renders
          last = now;
          if (cur && ctrl === c) set({ ...cur, loaded, total });
        },
      });
    // #80-16: the server refused the linked event (422) — send the take once more as a plain recording, never lose it.
    const send = (noteId?: string | null) =>
      post(noteId).catch((e) => {
        if (!o.meeting || !(e instanceof ApiError && e.status === 422) || ctrl !== c) throw e;
        o = { ...o, source: "record", meeting: undefined };
        return post(noteId);
      });
    let gone = false;
    const job = await send(opts.noteId).catch((e) => {
      if (!opts.noteId || !noteGone(e) || ctrl !== c) throw e;
      gone = true;
      return send(null);
    });
    if (ctrl !== c) return null;
    if (gone) setNoteGoneJob(job.id);
    if (opts.noteId) dropNoteTarget(); // used: only now, so a failed upload keeps it
    ctrl = null;
    set(null);
    upsertJob(job);
    navigate(hrefFor.job(job.id));
    loadDetail(job.id);
    return job;
  } catch (e) {
    if (ctrl !== c || c.signal.aborted) return null;
    ctrl = null;
    set({ ...(cur as UploadState), error: e instanceof ApiError || e instanceof Error ? turboArErrorText(e, opts.model) : String(e) });
    return null;
  }
}
