import { useSyncExternalStore } from "react";
import { api, ApiError, AuthRequiredError, CLIENT_ID, setAuthListener, urls } from "./client";
import type { Health, HostInfo, Job, JobDetail, Provider, Routing, Segment, Settings, Stats, WorkerInfo } from "./types";
import { normaliseBuiltin, type BuiltinState } from "../lib/vram";

export interface State {
  health: Health | null;
  healthError: string | null;
  stats: Stats | null;
  settings: Settings | null;
  /** #71-11: why the first settings read failed (the Storage sections show the error strip); null once read. */
  settingsError: string | null;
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
  /**
   * #69b: when the page stopped being live (the first drop since the last open, or the page load before the
   * first open). `null` while live. The chip shows Reconnecting… 3 s after this and Offline after ~30 s.
   */
  liveDownSince: number | null;
  /** #69b: the stream has been open at least once (before that the chip says Connecting…). */
  liveEverOpen: boolean;
  /** #69b: when the next reconnect attempt is due (`null` when none is scheduled). */
  nextRetryAt: number | null;
}

const RECENT = 50;

let state: State = {
  health: null,
  healthError: null,
  stats: null,
  settings: null,
  settingsError: null,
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
  liveDownSince: null,
  liveEverOpen: false,
  nextRetryAt: null,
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
  set((s) => ({ live: "down", liveDownSince: s.liveDownSince ?? Date.now(), nextRetryAt: null }));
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
    set({ settings: await api.settings(), settingsError: null });
  } catch (e) {
    // Optional for the rest of the app; the Storage sections say it (a sign-in prompt is not a load error).
    set({ settingsError: authFailure(e) ? null : msg(e) });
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
  // P4: speakers found / failed: the detail carries the names on the lines and `speakers_list`.
  if (prev && prev.speakers?.status !== j.speakers?.status && state.details[j.id]) loadDetail(j.id);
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
let safetyTimer: ReturnType<typeof setInterval> | undefined;
/** When the last event of any kind arrived (the chip's details say "last update 14:05:12"). */
let lastEventAt: number | null = null;
export const getLastEventAt = () => lastEventAt;

// ---------- #69 change feed ----------
/** Every topic the app publishes a `change` event for (docs/API-CONTRACT.md "SSE events"). */
export const TOPICS = [
  "settings", "workers", "models", "voices", "wyoming", "lm_proxy", "gpu_share", "textmodel",
  "vocabulary", "prompts", "providers", "search_index", "dictate", "dictations", "auth", "api_keys",
  // P8.1 item 4 (#75, plan §4.1): an assistant task moved (running → answered); the Dictation page reads it.
  "assistant",
  // P4: a person or voiceprint changed (the People page and the rename popover re-read GET /api/people).
  "people",
  // P9: a note, folder, chat or summary changed (the Notes page reads its lists again).
  "notes",
  // P5: a meeting, attendee or action item changed · a calendar account was added, removed or synced.
  "meetings", "calendars",
] as const;
export type Topic = (typeof TOPICS)[number];

/** #69: one minute between safety refetches, only while the stream is down (events replace the old polls). */
export const SAFETY_POLL_MS = 60_000;

/** The app process the versions belong to (`hello.boot`); `null` until the first hello. */
let boot: string | null = null;
/** The last version seen per topic (in this boot). */
let versions: Record<string, number> = {};

/** `own`: this tab's request made the change (only the writing card skips it). */
type TopicListener = (topic: string, own: boolean) => void;
const topicListeners = new Set<TopicListener>();
/** Cards subscribe here (through `useChange`, api/changes.ts). Returns the unsubscribe. */
export function onTopic(fn: TopicListener) {
  topicListeners.add(fn);
  return () => {
    topicListeners.delete(fn);
  };
}

/** Store-level topics deferred while the browser tab is hidden; read when it becomes visible. */
const storeStale = new Set<string>();
const tabHidden = () => typeof document !== "undefined" && document.visibilityState === "hidden";

function storeRefetch(topic: string) {
  switch (topic) {
    case "settings":
      return void loadSettings();
    case "workers":
      return void loadWorkers(true);
    case "models":
      // Installed / loaded / download status live in both `/api/workers` and the default worker's `/api/health`.
      void loadHealth();
      return void loadWorkers(true);
    case "providers":
      return void loadProviders();
    case "people":
      // A person or voiceprint changed: open recordings' speakers (names, ✓ Remembered) read again.
      // shortcut: reloads every cached job detail on a people change; upgrade to open-job-only if sessions cache many long recordings
      return void Object.keys(state.details).forEach((id) => loadDetail(id));
    case "textmodel":
      return void loadBuiltinText(true);
    case "auth":
      // The password was set or cleared elsewhere: a request tells this tab whether it is still signed in (a 401
      // raises Signed out), and the Access block reads its own on/off from settings.
      return void loadSettings();
  }
}

/** Fan a set of changed topics out: the store's own loaders (unless `cardsOnly`) and every card listener. */
function dispatchTopics(topics: readonly string[], cardsOnly = false, own = false) {
  for (const t of topics) {
    if (!cardsOnly) {
      if (tabHidden()) storeStale.add(t);
      else storeRefetch(t);
    }
    topicListeners.forEach((f) => f(t, own));
  }
}

const ALL_TOPICS: readonly string[] = TOPICS.filter((t) => t !== "auth");

/** `event: hello` — the first event on every connect. */
export function applyHello(d: { boot: string; versions?: Record<string, number> }) {
  const prev = boot;
  const fresh = { ...(d.versions ?? {}) };
  boot = d.boot;
  if (prev === null) {
    // First connect: the page has just read everything itself.
    versions = fresh;
    return;
  }
  // A reconnect: `onopen` already ran `resync()` (the store's own topics), so only the cards are told.
  if (prev !== d.boot) {
    versions = fresh;
    dispatchTopics(ALL_TOPICS, true);
    return;
  }
  const stale = Object.keys(fresh).filter((t) => t !== "auth" && fresh[t] > (versions[t] ?? 0));
  versions = { ...versions, ...fresh };
  if (stale.length) dispatchTopics(stale, true);
}

/** `event: change` — one topic moved. Carries no data: the store or the card refetches the topic's own route. */
export function applyChange(d: { topic: string; v: number; boot?: string; origin?: string | null }) {
  if (!d || typeof d.topic !== "string") return;
  if (boot !== null && d.boot && d.boot !== boot) {
    // The app restarted under us (the hello for it was missed): every topic is unknown again.
    boot = d.boot;
    versions = { [d.topic]: d.v };
    dispatchTopics(ALL_TOPICS);
    return;
  }
  if (typeof d.v === "number" && d.v <= (versions[d.topic] ?? 0)) return;
  if (typeof d.v === "number") versions = { ...versions, [d.topic]: d.v };
  // W2: this tab made the change. The writing card skips it (`skipOwn`); the store and every other card still read
  // (e.g. the top bar's clean-up pill after a Text model save, the Dictation card after a text model change).
  dispatchTopics([d.topic], false, !!d.origin && d.origin === CLIENT_ID);
}

/** W3: a stream that is "open" but silent this long is half-open (health arrives at least every 10 s). */
export const WATCHDOG_MS = 35_000;
const WATCHDOG_TICK_MS = 5_000;
let watchTimer: ReturnType<typeof setInterval> | undefined;
/** Reconnect (and resync) when the stream says open but nothing has arrived for WATCHDOG_MS. */
export function checkStream(now = Date.now()): boolean {
  if (!started || state.live !== "open" || state.authRequired) return false;
  if (lastEventAt == null || now - lastEventAt <= WATCHDOG_MS) return false;
  retryNow();
  return true;
}

function onVisibility() {
  if (tabHidden()) return;
  if (checkStream()) return;
  const stale = [...storeStale];
  storeStale.clear();
  stale.forEach(storeRefetch);
  // iOS Safari kills a background EventSource: coming back, reconnect at once instead of waiting out the backoff.
  if (started && state.live !== "open" && !state.authRequired) retryNow();
}

/** Reconnect now (the chip's Retry now, and a tab coming back): clears the backoff. */
export function retryNow() {
  clearTimeout(retryTimer);
  retry = 0;
  set({ nextRetryAt: null });
  connect();
}

const parse = (e: Event) => {
  lastEventAt = Date.now();
  return JSON.parse((e as MessageEvent).data);
};

function connect() {
  if (typeof EventSource === "undefined") return;
  // The stream needs the same credential as the API: don't spin against a 401.
  if (state.authRequired) {
    pauseStream();
    return;
  }
  es?.close();
  set((s) => ({ live: "connecting", nextRetryAt: null, liveDownSince: s.live === "open" ? Date.now() : s.liveDownSince ?? Date.now() }));
  const src = new EventSource(urls.events);
  es = src;
  src.onopen = () => {
    if (es !== src) return;
    const wasDown = state.liveEverOpen || retry > 0;
    retry = 0;
    lastEventAt = Date.now();
    set({ live: "open", liveEverOpen: true, liveDownSince: null, nextRetryAt: null });
    if (wasDown) resync();
  };
  src.addEventListener("hello", (e) => {
    try {
      applyHello(parse(e));
    } catch {
      /* ignore a malformed event */
    }
  });
  src.addEventListener("change", (e) => {
    try {
      applyChange(parse(e));
    } catch {
      /* ignore a malformed event */
    }
  });
  src.addEventListener("job", (e) => applyJobEvent(parse(e)));
  src.addEventListener("segments", (e) => {
    const d = parse(e) as { job_id: string; segments: Segment[]; chunks_done?: number; chunks_total?: number | null };
    const chunks = d.chunks_done != null ? { chunks_done: d.chunks_done, chunks_total: d.chunks_total ?? null } : undefined;
    replaceSegments(d.job_id, d.segments, chunks);
    jobEventListeners.forEach((f) => f("segments", d.job_id));
  });
  src.addEventListener("job_deleted", (e) => {
    const { id } = parse(e) as { id: string };
    removeJob(id);
    deletedListeners.forEach((f) => f(id));
  });
  // Change 27a: the helper's online state or an action's status changed.
  src.addEventListener("host", (e) => {
    try {
      const h = parse(e) as HostInfo;
      if (h && h.helper && h.worker) set({ host: h, hostStatus: "ok", hostError: null });
    } catch {
      /* ignore a malformed event */
    }
  });
  src.addEventListener("health", (e) => {
    set({ health: parse(e), healthError: null });
    loadWorkers(); // live worker status rides on the health tick (throttled)
    // The clean-up model shares the card with Whisper but not this snapshot: refresh its residency on every tick
    // (throttled to 4 s) so the top bar never shows a model that was evicted for a transcription. Only a machine
    // we know is a Mac is skipped — gating on `platform === "linux"` froze the pill for good when `/api/host`
    // was absent or had not answered yet, which is precisely the "reload to see it" case.
    if (state.host?.platform !== "darwin") void loadBuiltinText();
  });
  src.onerror = () => {
    if (es !== src) return;
    if (src.readyState === EventSource.CLOSED || src.readyState === EventSource.CONNECTING) {
      // Close and reconnect ourselves with backoff so a dead server doesn't spin.
      src.close();
      es = null;
      if (state.authRequired) {
        set((s) => ({ live: "down", liveDownSince: s.liveDownSince ?? Date.now(), nextRetryAt: null }));
        return; // a 401 stream: wait for the banner's Reload
      }
      clearTimeout(retryTimer);
      const delay = Math.min(15000, 1000 * 2 ** retry++);
      set((s) => ({ live: "down", liveDownSince: s.liveDownSince ?? Date.now(), nextRetryAt: Date.now() + delay }));
      retryTimer = setTimeout(connect, delay);
      // #69: an EventSource can't see the status code. A password set elsewhere closes the stream and the
      // reconnect gets a 401: one plain request tells (a 401 raises Signed out and pauses the loop).
      void loadHealth();
    }
  };
}

/** Everything the page shows from the store, read again (after a reconnect: events may have been missed). */
function resync() {
  loadHealth();
  loadStats();
  loadJobs();
  loadSettings();
  loadProviders();
  loadWorkers(true);
  loadHost();
  Object.keys(state.details).forEach((id) => loadDetail(id));
}

let started = false;
export function start() {
  if (started) return;
  started = true;
  resync();
  // The clean-up model's residency for the top bar; on a Mac this is one cheap request and the pill ignores it.
  void loadBuiltinText(true);
  set((s) => ({ liveDownSince: s.liveEverOpen ? s.liveDownSince : Date.now() }));
  connect();
  if (typeof document !== "undefined") document.addEventListener("visibilitychange", onVisibility);
  // Fallback poll while the event stream is down.
  pollTimer = setInterval(() => {
    if (state.live !== "open" && !state.authRequired) {
      loadHealth();
      loadJobs();
      if (state.host?.platform !== "darwin") void loadBuiltinText();
    }
  }, 10000);
  watchTimer = setInterval(() => checkStream(), WATCHDOG_TICK_MS);
  // #69: the cards no longer poll; while the stream is down they get one safety refetch a minute.
  safetyTimer = setInterval(() => {
    if (state.live !== "open" && !state.authRequired) dispatchTopics(ALL_TOPICS);
  }, SAFETY_POLL_MS);
}

export function stopForTests() {
  es?.close();
  es = null;
  clearInterval(pollTimer);
  clearInterval(safetyTimer);
  clearInterval(watchTimer);
  clearTimeout(retryTimer);
  stopResidencyPoll();
  if (typeof document !== "undefined") document.removeEventListener("visibilitychange", onVisibility);
  started = false;
  retry = 0;
  boot = null;
  versions = {};
  storeStale.clear();
  lastEventAt = null;
}

/** Test hook: the version map the store holds. */
export const getVersionsForTests = () => ({ boot, versions: { ...versions } });

export function setStateForTests(p: Partial<State>) {
  set(p);
}

export function setSettings(s: Settings) {
  set({ settings: s });
}
