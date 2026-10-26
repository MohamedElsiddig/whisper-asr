import { useSyncExternalStore } from "react";
import { api, ApiError, AuthRequiredError, setAuthListener, urls } from "./client";
import type { Health, HostInfo, Job, JobDetail, Provider, Routing, Segment, Settings, Stats, WorkerInfo } from "./types";
import { normaliseBuiltin, type BuiltinState } from "../lib/vram";

export interface State {
  health: Health | null;
  healthError: string | null;
  stats: Stats | null;
  settings: Settings | null;
  /** The app has an access password and this tab has not signed in yet (a request came back 401). */
  authRequired: boolean;
  jobs: Job[]; // recent jobs, newest first (request log, queue)
  jobsLoaded: boolean;
  jobsError: string | null;
  details: Record<string, JobDetail>;
  live: "connecting" | "open" | "down";
  providers: Provider[] | null;
  providersError: string | null;
  workers: WorkerInfo[] | null; // null until loaded (or the backend has no /api/workers)
  routing: Routing | null;
  workersError: string | null;
  /** Change 27a: what the host helper reports about this machine. */
  host: HostInfo | null;
  /** "absent" = this backend has no /api/host (the card stays hidden). */
  hostStatus: "loading" | "ok" | "absent" | "error";
  hostError: string | null;
  /**
   * 26 Oct 2026: the Built-in clean-up model's block (`GET /api/textmodel` → `builtin`). The top bar needs one
   * thing from it — whether a clean-up model is resident — and health never carries it. `null` until the first
   * answer (or on a backend that does not publish the block), which simply means "no clean-up pill".
   */
  builtinText: BuiltinState | null;
}

const RECENT = 50;

let state: State = {
  health: null,
  healthError: null,
  stats: null,
  settings: null,
  authRequired: false,
  jobs: [],
  jobsLoaded: false,
  jobsError: null,
  details: {},
  live: "connecting",
  providers: null,
  providersError: null,
  workers: null,
  routing: null,
  workersError: null,
  host: null,
  hostStatus: "loading",
  hostError: null,
  builtinText: null,
};

const subs = new Set<() => void>();
function set(patch: Partial<State> | ((s: State) => Partial<State>)) {
  state = { ...state, ...(typeof patch === "function" ? patch(state) : patch) };
  subs.forEach((f) => f());
}
export const getState = () => state;
const subscribe = (f: () => void) => {
  subs.add(f);
  return () => subs.delete(f);
};

export function useStore<T>(sel: (s: State) => T): T {
  return useSyncExternalStore(subscribe, () => sel(state), () => sel(state));
}

const msg = (e: unknown) => (e instanceof Error ? e.message : String(e));

// --- optional access password (HTTP Basic) ---
/** Stop the event stream without scheduling a retry (its reconnects would just 401 again). */
function pauseStream() {
  es?.close();
  es = null;
  clearTimeout(retryTimer);
  if (state.live !== "down") set({ live: "down" });
}

/**
 * A 401 raised by any request / a send that gets through. Pauses the SSE reconnect loop while the
 * password is missing, and resumes it once a request succeeds (the browser has prompted by then).
 */
export function setAuthRequired(required: boolean) {
  if (state.authRequired === required) return;
  // Signing in clears the errors a 401 left behind, so the page recovers without a reload.
  set(required ? { authRequired: true } : { authRequired: false, healthError: null, jobsError: null });
  if (required) pauseStream();
  else if (started) connect();
}

/** A 401 is not an app failure: the banner explains it, so these loaders stay quiet. */
const authFailure = (e: unknown) => state.authRequired || e instanceof AuthRequiredError;

setAuthListener(setAuthRequired);

// ---------- loaders ----------
export async function loadHealth() {
  try {
    set({ health: await api.health(), healthError: null });
  } catch (e) {
    set({ healthError: authFailure(e) ? null : msg(e) });
  }
}
let statsTimer: ReturnType<typeof setTimeout> | undefined;
export async function loadStats() {
  try {
    set({ stats: await api.stats() });
  } catch {
    /* keep last */
  }
}
function loadStatsSoon() {
  clearTimeout(statsTimer);
  statsTimer = setTimeout(loadStats, 400);
}
export async function loadSettings() {
  try {
    set({ settings: await api.settings() });
  } catch {
    /* optional */
  }
}

/**
 * 26 Oct 2026: read the Built-in clean-up model's state for the top bar (is one resident, and which).
 * Throttled: health ticks every 10 s and the pill only needs that one fact, so the app does not ask the card
 * route on every event. `force` is for an action (Unload) that must show its own result immediately.
 */
let builtinAt = 0;
let builtinInflight: Promise<void> | null = null;
/**
 * Bumped by every forced read. A read that started **before** the action must never put its answer back: the
 * pill showed the model it had just unloaded until the next tick (owner: "why i have to refresh").
 */
let builtinSeq = 0;

async function readBuiltin(): Promise<void> {
  const seq = builtinSeq;
  try {
    const raw = (await api.textModel()) as unknown as { builtin?: unknown } | null;
    if (seq !== builtinSeq) return; // a newer forced read is already on its way
    set({ builtinText: normaliseBuiltin(raw?.builtin) });
  } catch {
    /* keep the last answer: the pill is a glance, not a status page */
  }
}

export function loadBuiltinText(force = false): Promise<void> {
  if (!force) {
    if (builtinInflight) return builtinInflight;
    if (Date.now() - builtinAt < 4000) return Promise.resolve();
    builtinAt = Date.now();
    const p = readBuiltin();
    builtinInflight = p;
    void p.finally(() => {
      if (builtinInflight === p) builtinInflight = null;
    });
    return p;
  }
  builtinSeq += 1;
  builtinAt = Date.now();
  // Queue behind a read already in flight instead of joining it: that one may have been answered before the action.
  const p = (builtinInflight ?? Promise.resolve()).then(readBuiltin);
  builtinInflight = p;
  void p.finally(() => {
    if (builtinInflight === p) builtinInflight = null;
  });
  return p;
}

/**
 * 26 Oct 2026 (owner: "state must update live, no page refresh"): what the GPU is holding right now — Whisper,
 * the clean-up model, or nothing — is **not** in the 10 s health tick alone. Every action here changes it, and a
 * transcription swaps one model for the other, so the pill sat on the old answer for up to 10 s (or until a
 * reload) after an Unload, a download, a Remove, or a job starting.
 *
 * `pollResidency` reads `/api/health` + `/api/textmodel` once a second for a short window after such an event
 * and stops by itself: nothing polls while the machine is idle. The Text model card subscribes through
 * `onResidency` (it keeps its own copy of the card state, so it has to re-read itself).
 */
export const RESIDENCY_POLL_MS = 1000;
/** How long an action's own effect is watched (~20 s: a model load on an 8 GB card takes a few seconds). */
export const RESIDENCY_WINDOW_MS = 20000;
/** A transcription keeps the pill busy longer: the worker loads Whisper before the first chunk. */
export const RESIDENCY_JOB_WINDOW_MS = 30000;

const residencyListeners = new Set<() => void>();
/** Subscribe to a residency beat (the Text model card re-reads its own state). Returns the unsubscribe. */
export function onResidency(fn: () => void) {
  residencyListeners.add(fn);
  return () => {
    residencyListeners.delete(fn);
  };
}

let residencyUntil = 0;
let residencyTimer: ReturnType<typeof setTimeout> | undefined;
let residencyActive = false;
let residencyFirst = true;

export function pollResidency(ms = RESIDENCY_WINDOW_MS): void {
  residencyUntil = Math.max(residencyUntil, Date.now() + ms);
  if (residencyActive) return;
  residencyActive = true;
  residencyFirst = true;
  const tick = async () => {
    residencyTimer = undefined;
    const first = residencyFirst;
    residencyFirst = false;
    residencyListeners.forEach((f) => f());
    await Promise.allSettled([
      loadHealth(),
      loadBuiltinText(true),
      // One forced `/api/workers` read at the start only: its `models[].loaded`/`can_remove` feed the worker rows.
      first ? loadWorkers(true) : Promise.resolve(),
    ]);
    if (Date.now() < residencyUntil) residencyTimer = setTimeout(() => void tick(), RESIDENCY_POLL_MS);
    else residencyActive = false;
  };
  void tick();
}

/** Stop the residency poll now (tests, and a sign-out that pauses every loader). */
export function stopResidencyPoll(): void {
  if (residencyTimer !== undefined) clearTimeout(residencyTimer);
  residencyTimer = undefined;
  residencyActive = false;
  residencyUntil = 0;
}
export async function loadProviders() {
  try {
    set({ providers: await api.providers(), providersError: null });
  } catch (e) {
    set({ providersError: msg(e) });
  }
}
let workersAt = 0;
export async function loadWorkers(force = false) {
  if (!force && Date.now() - workersAt < 8000) return;
  workersAt = Date.now();
  try {
    const r = await api.workers();
    set({ workers: r.workers, routing: r.routing, workersError: null });
  } catch (e) {
    set({ workersError: msg(e) });
  }
}
export async function loadHost() {
  try {
    const h = await api.host();
    // Defensive: anything without the helper block isn't the host API (older backend, proxy page).
    if (!h || typeof h !== "object" || Array.isArray(h) || !h.helper || !h.worker) return set({ host: null, hostStatus: "absent", hostError: null });
    set({ host: h, hostStatus: "ok", hostError: null });
  } catch (e) {
    if (e instanceof ApiError && (e.status === 404 || e.status === 405)) set({ host: null, hostStatus: "absent", hostError: null });
    else set((s) => ({ hostStatus: s.host ? "ok" : "error", hostError: msg(e) }));
  }
}
export function setWorkers(fn: (w: WorkerInfo[]) => WorkerInfo[]) {
  set((s) => ({ workers: fn(s.workers ?? []) }));
}
export function setRouting(r: Routing) {
  set({ routing: r });
}

export function setProviders(fn: (p: Provider[]) => Provider[]) {
  set((s) => ({ providers: fn(s.providers ?? []) }));
}
export async function loadJobs() {
  try {
    const r = await api.jobs({ limit: RECENT });
    set({ jobs: r.items, jobsLoaded: true, jobsError: null });
  } catch (e) {
    set({ jobsLoaded: true, jobsError: authFailure(e) ? null : msg(e) });
  }
}
export async function loadDetail(id: string): Promise<JobDetail | null> {
  try {
    const d = await api.job(id);
    set((s) => ({ details: { ...s.details, [id]: d } }));
    upsertJob(d, false);
    return d;
  } catch {
    return null;
  }
}

// ---------- mutations from events / actions ----------
export function upsertJob(j: Job, mergeDetail = true) {
  set((s) => {
    const jobs = s.jobs.slice();
    const i = jobs.findIndex((x) => x.id === j.id);
    // `segments` and `segments_cleaned` are detail-only: a Job payload must not wipe them.
    const { segments: _drop, segments_cleaned: _drop2, ...plain } = j as JobDetail;
    if (i >= 0) jobs[i] = { ...jobs[i], ...plain };
    else {
      jobs.unshift(plain);
      jobs.sort((a, b) => b.created_at.localeCompare(a.created_at));
      if (jobs.length > RECENT) jobs.length = RECENT;
    }
    const details = s.details;
    const d = details[j.id];
    if (mergeDetail && d) return { jobs, details: { ...details, [j.id]: { ...d, ...plain } } };
    return { jobs };
  });
}

export function removeJob(id: string) {
  set((s) => {
    const details = { ...s.details };
    delete details[id];
    return { jobs: s.jobs.filter((j) => j.id !== id), details };
  });
}

/** One SSE `job` event (exported like `upsertJob`/`replaceSegments`: the job's own transitions drive the pill). */
export function applyJobEvent(j: Job) {
  const prev = state.jobs.find((x) => x.id === j.id) ?? state.details[j.id];
  upsertJob(j);
  if (prev?.status !== j.status) {
    if (j.status === "done" || j.status === "failed") loadStatsSoon();
    // Final segments arrive with the detail once the job is done.
    if (j.status === "done" && state.details[j.id]) loadDetail(j.id);
    // A transcription loads Whisper and evicts the clean-up model (and a clean-up run loads that model back), so
    // the resident pill and the Text model card follow the job instead of waiting for the next 10 s health tick.
    if (j.status === "running") pollResidency(RESIDENCY_JOB_WINDOW_MS);
    else if (j.status === "done" || j.status === "failed") pollResidency(5000);
  }
  if (prev && prev.documents?.status !== j.documents?.status) {
    if (state.details[j.id]) loadDetail(j.id);
    // Change 38/46: a clean-up run is what puts the text model on the card.
    pollResidency();
  }
  jobEventListeners.forEach((f) => f("job", j.id));
}

/** SSE `segments` carries the full list so far: replace, don't append. */
export function replaceSegments(jobId: string, segs: Segment[], chunks?: { chunks_done?: number; chunks_total?: number | null }) {
  set((s) => {
    const d = s.details[jobId];
    if (!d) return {};
    const segments = [...segs].sort((a, b) => a.idx - b.idx);
    return { details: { ...s.details, [jobId]: { ...d, ...chunks, segments, segment_count: Math.max(d.segment_count, segments.length) } } };
  });
}

/** Listeners for job_deleted (History keeps its own rows). */
export const deletedListeners = new Set<(id: string) => void>();

/**
 * Change 40: anything derived from edits (the Dictionary tab's suggestions) re-reads when a job or its
 * segments change — a saved line edit is what produces a suggestion, in this tab or another one.
 */
export const jobEventListeners = new Set<(kind: "job" | "segments", id: string) => void>();

// ---------- live connection ----------
let es: EventSource | null = null;
let retry = 0;
let retryTimer: ReturnType<typeof setTimeout> | undefined;
let pollTimer: ReturnType<typeof setInterval> | undefined;

function connect() {
  if (typeof EventSource === "undefined") return;
  // The stream needs the same credential as the API: don't spin against a 401.
  if (state.authRequired) {
    pauseStream();
    return;
  }
  es?.close();
  set({ live: "connecting" });
  const src = new EventSource(urls.events);
  es = src;
  src.onopen = () => {
    const wasDown = state.live === "down" || retry > 0;
    retry = 0;
    set({ live: "open" });
    if (wasDown) resync();
  };
  src.addEventListener("job", (e) => applyJobEvent(JSON.parse((e as MessageEvent).data)));
  src.addEventListener("segments", (e) => {
    const d = JSON.parse((e as MessageEvent).data) as { job_id: string; segments: Segment[]; chunks_done?: number; chunks_total?: number | null };
    const chunks = d.chunks_done != null ? { chunks_done: d.chunks_done, chunks_total: d.chunks_total ?? null } : undefined;
    replaceSegments(d.job_id, d.segments, chunks);
    jobEventListeners.forEach((f) => f("segments", d.job_id));
  });
  src.addEventListener("job_deleted", (e) => {
    const { id } = JSON.parse((e as MessageEvent).data) as { id: string };
    removeJob(id);
    deletedListeners.forEach((f) => f(id));
  });
  // Change 27a: the helper's online state or an action's status changed.
  src.addEventListener("host", (e) => {
    try {
      const h = JSON.parse((e as MessageEvent).data) as HostInfo;
      if (h && h.helper && h.worker) set({ host: h, hostStatus: "ok", hostError: null });
    } catch {
      /* ignore a malformed event */
    }
  });
  src.addEventListener("health", (e) => {
    set({ health: JSON.parse((e as MessageEvent).data), healthError: null });
    loadWorkers(); // live worker status rides on the health tick (throttled)
    // The clean-up model shares the card with Whisper but not this snapshot: refresh its residency on every tick
    // (throttled to 4 s) so the top bar never shows a model that was evicted for a transcription. Only a machine
    // we know is a Mac is skipped — gating on `platform === "linux"` froze the pill for good when `/api/host`
    // was absent or had not answered yet, which is precisely the "reload to see it" case.
    if (state.host?.platform !== "darwin") void loadBuiltinText();
  });
  src.onerror = () => {
    if (src.readyState === EventSource.CLOSED || src.readyState === EventSource.CONNECTING) {
      // Close and reconnect ourselves with backoff so a dead server doesn't spin.
      src.close();
      if (es === src) es = null;
      set({ live: "down" });
      if (state.authRequired) return; // a 401 stream: wait for the banner's Reload
      clearTimeout(retryTimer);
      const delay = Math.min(15000, 1000 * 2 ** retry++);
      retryTimer = setTimeout(connect, delay);
    }
  };
}

function resync() {
  loadHealth();
  loadStats();
  loadJobs();
  Object.keys(state.details).forEach((id) => loadDetail(id));
}

let started = false;
export function start() {
  if (started) return;
  started = true;
  resync();
  loadSettings();
  loadProviders();
  loadWorkers(true);
  loadHost(); // platform (macOS/Linux) is needed by the models + setup UI on every page
  // The clean-up model's residency for the top bar; on a Mac this is one cheap request and the pill ignores it.
  void loadBuiltinText(true);
  connect();
  // Fallback poll while the event stream is down.
  pollTimer = setInterval(() => {
    if (state.live !== "open" && !state.authRequired) {
      loadHealth();
      loadJobs();
      if (state.host?.platform !== "darwin") void loadBuiltinText();
    }
  }, 10000);
}

export function stopForTests() {
  es?.close();
  clearInterval(pollTimer);
  clearTimeout(retryTimer);
  stopResidencyPoll();
  started = false;
}

export function setStateForTests(p: Partial<State>) {
  set(p);
}

export function setSettings(s: Settings) {
  set({ settings: s });
}
