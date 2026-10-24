/**
 * P3.8 · S7 (change 41, approved): the local meaning index.
 *
 *   GET    /api/index/status   what the Search page's strip shows
 *   POST   /api/index/build    start (or retry) the build — idempotent
 *   POST   /api/index/stop     cancel a build (the vectors already written stay)
 *   DELETE /api/index          remove the index and its vectors
 *
 * This module normalises the status, so the strip never guesses a field and an older backend (or a
 * partial 202 answer) still renders: every missing field falls back to `base`.
 */
import type { IndexState, IndexStatus } from "../api/types";

/** The strip refreshes while a build runs; the same cadence the Models card uses for a download. */
export const INDEX_POLL_MS = 2000;
/**
 * Change 41 review: a slow cadence whenever the mode is on, so a build started in another tab (or before
 * this page opened) is noticed. 2 s only while *this* page sees `building`.
 */
export const INDEX_SLOW_POLL_MS = 15_000;

/**
 * The embedding model is baked into the app image (`app/Dockerfile`, ~240 MB of cache) — a running
 * container never downloads it. The backend does not report its size, so this is the fallback for the
 * drawer and the callout; a backend that does send `model_bytes` wins.
 */
export const EMBED_MODEL_BYTES = 240 * 1024 ** 2;

/** `~240 MB`: the baked model's size, rounded the way the docs describe it. */
export function modelSize(bytes: number | null | undefined): string {
  const b = bytes && isFinite(bytes) && bytes > 0 ? bytes : EMBED_MODEL_BYTES;
  return b >= 1024 ** 3 ? `~${(b / 1024 ** 3).toFixed(1)} GB` : `~${Math.round(b / 1024 ** 2)} MB`;
}

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);
const num = (v: unknown): number | null => (typeof v === "number" && isFinite(v) ? v : null);
const count = (v: unknown): number | null => {
  const n = num(v);
  return n == null ? null : Math.max(0, Math.floor(n));
};
const STATES: IndexState[] = ["none", "building", "ready", "error"];
export const isIndexState = (v: unknown): v is IndexState => typeof v === "string" && (STATES as string[]).includes(v);

export const EMPTY_INDEX: IndexStatus = {
  state: "none",
  recordings: 0,
  paragraphs: 0,
  bytes: 0,
  built_at: null,
  progress: 0,
  done: 0,
  total: 0,
  model: null,
  model_bytes: null,
  error: null,
  eta_sec: null,
  enabled: true,
};

/**
 * `GET /api/index/status` (or a build/stop answer) as the page needs it. `base` keeps what a partial
 * answer omits — a `202 {state: "building"}` must not erase the recording count.
 *
 * Both shapes in the backend are read: the console one (`recordings`/`paragraphs`/`bytes`/`progress`)
 * and the search status one (`jobs`/`chunks`/`size_bytes`/`building: {done,total}`).
 */
export function normaliseIndexStatus(raw: unknown, base: IndexStatus | null = null): IndexStatus {
  const r = isObj(raw) ? raw : {};
  const b = base ?? EMPTY_INDEX;
  const building = isObj(r.building) ? r.building : null;
  const recordings = count(r.recordings) ?? count(r.jobs) ?? b.recordings;
  const paragraphs = count(r.paragraphs) ?? count(r.chunks) ?? b.paragraphs;
  const done = count(r.done) ?? count(building?.done) ?? b.done;
  // A console-shaped answer may omit `total`; the indexed recording count is the best stand-in (a ready
  // index has embedded all of them), so starting a build never prints "0 of 0".
  const total = count(r.total) ?? count(building?.total) ?? (b.total || recordings);
  const state = isIndexState(r.state)
    ? r.state
    : isIndexState(r.status)
      ? r.status
      : building
        ? "building"
        : r.error
          ? "error"
          : paragraphs > 0
            ? "ready"
            : "none";
  const rawProgress = num(r.progress);
  // `progress` is 0–1; a backend that sends 0–100 is read as a percentage rather than a 41% bar at 100%.
  const progress =
    rawProgress != null
      ? Math.min(1, Math.max(0, rawProgress > 1 ? rawProgress / 100 : rawProgress))
      : total > 0
        ? Math.min(1, done / total)
        : b.progress;
  return {
    state,
    recordings,
    paragraphs,
    bytes: count(r.bytes) ?? count(r.size_bytes) ?? b.bytes,
    built_at: typeof r.built_at === "string" ? r.built_at : b.built_at,
    progress,
    done,
    total,
    model: str(r.model) ?? b.model,
    model_bytes: count(r.model_bytes) ?? b.model_bytes,
    // An error state with a sentence: keep the sentence even when a later answer omits it.
    error: r.error === null ? null : str(r.error) ?? (state === "error" ? b.error : null),
    eta_sec: r.eta_sec === null ? null : num(r.eta_sec) ?? b.eta_sec,
    enabled: typeof r.enabled === "boolean" ? r.enabled : b.enabled,
  };
}

/** The strip's percentage: `41%`. */
export function progressPct(s: Pick<IndexStatus, "progress">): number {
  return Math.round(Math.min(1, Math.max(0, s.progress)) * 100);
}

/**
 * Seconds left, preferring the backend's own `eta_sec` and otherwise the rate between two polls.
 * `prev` is the previous `{done, at}`; null when there is not enough evidence yet (the strip then
 * simply omits the hint rather than inventing a time).
 */
export function estimateEta(
  s: IndexStatus,
  prev: { done: number; at: number } | null,
  now = Date.now(),
): number | null {
  if (s.state !== "building") return null;
  if (s.eta_sec != null && isFinite(s.eta_sec) && s.eta_sec >= 0) return s.eta_sec;
  if (!prev || s.done <= prev.done || now - prev.at < 250 || s.total <= s.done) return null;
  const perRecording = (now - prev.at) / (s.done - prev.done);
  return Math.round((perRecording * (s.total - s.done)) / 1000);
}
