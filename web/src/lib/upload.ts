import { useSyncExternalStore } from "react";
import { uploadJob, ApiError } from "../api/client";
import { loadDetail, upsertJob } from "../api/store";
import type { Job, Lang } from "../api/types";
import { hrefFor, navigate } from "./router";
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

export function cancelUpload() {
  ctrl?.abort();
  ctrl = null;
  set(null);
}
export function dismissUpload() {
  if (cur?.error) set(null);
}

/** Resolves with the created job, or null when the upload failed or was cancelled (the card shows why). */
export async function startUpload(blob: Blob, name: string, opts: { language: Lang; prompt: string; source: "upload" | "record"; workerId?: string | null; model?: string | null; channels?: 1 | 2; marks?: { t: number; note: string }[] }): Promise<Job | null> {
  ctrl?.abort();
  const c = new AbortController();
  ctrl = c;
  set({ name, loaded: 0, total: blob.size, startedAt: performance.now(), error: null });
  let last = 0;
  try {
    const job = await uploadJob(blob, name, {
      ...opts,
      signal: c.signal,
      onProgress: (loaded, total) => {
        const now = performance.now();
        if (now - last < 120 && loaded < total) return; // throttle renders
        last = now;
        if (cur && ctrl === c) set({ ...cur, loaded, total });
      },
    });
    if (ctrl !== c) return null;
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
