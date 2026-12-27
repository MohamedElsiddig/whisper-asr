import type { JobSpeaker, Person, Segment, VoiceMatch, CloudCatalogue, Cleanup, DictateAction, DictateActionInput, DictateInfo, Health, HistoryClearStart, HistoryClearStatus, HistorySummary, Job, JobDetail, JobList, JobQuery, Lang, LinkJobInput, LinkPreview, ModelRemoveResult, Provider, ProviderInput, ProviderKind, ProviderModels, KeyCheck, RetentionDryRun, SearchQuery, SearchResponse, Settings, SettingsWrite, Stats, DocPrompt, PromptKind, PromptVersion, Routing, UnloadResult, WorkerInfo, WorkerInput, WorkerTest, WorkerDashboardTicket, WorkerSetupCreated, WorkerSetupProgress, WorkerSetupTarget, Variant, ModelKey, HostInfo, HostAction, HostActionKind, VocabularyTerm, VocabularyInput, VocabularyPatch, VocabularyImportResult, LinkErrorCode, TextModelSource, TextModelPatch, TextModelState, TextModelProbe, TextModelTest, TextModelPick, CustomInspectInput, CustomAddInput, GpuShareState, GpuSharePatch, GpuShareLmModel, GpuShareUnloadResult, WyOverview, WyArSwitch, WyListener, WyListenerBody, WyTest, WyNetwork, WyNetworkBody, WyNetworkPost, VoiceModels, VoiceModelRow, ProxyState, ProxyPatch, ProxyPatchRaw, ProxyNewKey, ProxyTest, WorkerIdle, WorkerIdlePut, ApiKey, ApiKeyNew, ApiKeyScope, ApiKeysState, DictatePairing, DictatePairingStatus, TlsInfo, Dictation, DictationCleanupBody, DictationEditBody, DictationList, DictationQuery, DictationRetranscribeBody, ToneAnswer, ToneResolve, ToneSettings, AssistantReply, AssistantSettings } from "./types";
import type { ActionItem, Attendee, CalendarAccount, CalendarEvent, Meeting, NamesProposal } from "./types";
import type { Connector, ConnectorInput, ConnectorPatch, ConnectorTarget, ConnectorTest, NoteSendBody, NoteSendResult, Chat, ChatItem, ChatScope, Consent, Note, NoteCreate, DraftPast, DraftPastStart, NoteDraft, NoteEmail, NoteExportBody, NoteFolder, NoteList, NotePatch, NoteQuery, NoteSearchQuery, NoteSearchResponse, NoteSummary, NoteVersion, NoteVersionText } from "./types";
import { codeForStatus, linkCode, normalisePreview } from "../lib/link";
import { isTurboArRefusal } from "../lib/turboAr";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    /** The backend's own `detail` / `error` string when the body carried one (change 39: a 4xx line save). */
    public detail: string | null = null,
    /**
     * The parsed error body, when the caller needs a field the sentence does not carry (#47g: a 507's
     * `n_ctx` / `peak_mb` / the numbers its sentence quotes). `null` for an empty or non-JSON body.
     */
    public body: unknown = null,
  ) {
    super(message);
  }
}

/** 401 on an `/api` request: the app has an access password and this tab has not signed in yet. */
export class AuthRequiredError extends ApiError {
  constructor(message: string) {
    super(401, message);
    this.name = "AuthRequiredError";
  }
}

/**
 * A link that can't be imported (change 36). `code` picks the dialog's copy (lib/link.ts `errorCopy`);
 * `retryable` is the backend's own answer (the dialog also retries the codes lib/link knows about).
 */
export class LinkError extends ApiError {
  constructor(
    status: number,
    message: string,
    public code: LinkErrorCode,
    public retryable = false,
    /** What the backend measured, for the "4 h 12 min" / "1.6 GB" sentences. */
    public measured: { durationSec?: number | null; bytes?: number | null } = {},
  ) {
    super(status, message);
    this.name = "LinkError";
  }
}

/**
 * 409 from POST /api/history/clear (change 43): nothing was deleted. `runningJobs` is the backend's own
 * count when the body carried one; **null** when it did not (another tab or a /v1 client is already
 * clearing) — the card then shows the API's message and stays retryable instead of going quiet.
 */
export class HistoryBusyError extends ApiError {
  constructor(message: string, public runningJobs: number | null) {
    super(409, message);
    this.name = "HistoryBusyError";
  }
}

/**
 * The store listens here so a 401 anywhere raises the "Reload to sign in" banner (and a send that gets
 * through clears it). Kept as a callback to avoid a client ↔ store import cycle.
 */
type AuthListener = (required: boolean) => void;
let authListener: AuthListener | null = null;
export function setAuthListener(fn: AuthListener | null) {
  authListener = fn;
}

/** The message the UI shows, from an error body (`error`, `detail` or `message`, object or FastAPI's list). */
function messageOf(body: any): string | null {
  const m = body?.error ?? body?.detail ?? body?.message;
  if (typeof m === "string") return m;
  if (m && typeof m === "object" && typeof m.error === "string") return m.error;
  if (Array.isArray(m) && m[0]?.msg) return String(m[0].msg);
  return null;
}

/**
 * Read an error response once: the sentence (as before) plus the backend's plain `detail`/`error` string,
 * which a 4xx keeps for its own copy (a refused line save says why).
 */
export async function readError(res: Response): Promise<{ message: string; detail: string | null; body: unknown }> {
  let body: any = null;
  try {
    body = await res.json();
  } catch {
    /* not json */
  }
  const detail = typeof body?.detail === "string" ? body.detail : typeof body?.error === "string" ? body.error : null;
  return { message: messageOf(body) ?? `${res.status} ${res.statusText || "request failed"}`, detail, body };
}

async function errorMessage(res: Response): Promise<string> {
  return (await readError(res)).message;
}

/**
 * #69: a random id per tab, sent as `X-Client-Id` on every `/api` request. The app echoes it as a `change`
 * event's `origin`, so the tab that saved skips its own refetch. 1–64 of `[A-Za-z0-9._-]`.
 */
function newClientId(): string {
  try {
    const b = new Uint8Array(12);
    crypto.getRandomValues(b);
    return "c-" + Array.from(b, (x) => x.toString(16).padStart(2, "0")).join("");
  } catch {
    return "c-" + Math.random().toString(36).slice(2, 14) + Date.now().toString(36);
  }
}
export const CLIENT_ID = newClientId();
export const CLIENT_ID_HEADER = "X-Client-Id";

/** `init` with the tab's client id added to its headers (an object, a `Headers` or a pair list). */
export function withClientId(init: RequestInit = {}): RequestInit {
  const h = new Headers(init.headers ?? undefined);
  if (!h.has("Accept")) h.set("Accept", "application/json");
  h.set(CLIENT_ID_HEADER, CLIENT_ID);
  return { ...init, headers: h };
}

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, withClientId(init));
  if (res.status === 401) {
    authListener?.(true);
    throw new AuthRequiredError(await errorMessage(res));
  }
  if (!res.ok) {
    const e = await readError(res);
    throw new ApiError(res.status, e.message, e.detail, e.body);
  }
  authListener?.(false);
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json", Accept: "application/json" },
  body: body === undefined ? undefined : JSON.stringify(body),
});

/** Pull `{code, message, retryable}` out of a link error body (the backend sends `{error, detail, code, retryable}`). */
function parseLinkError(body: any) {
  const inner = typeof body?.detail === "object" && body.detail ? body.detail : typeof body?.error === "object" && body.error ? body.error : {};
  const code = typeof body?.code === "string" ? body.code : typeof inner?.code === "string" ? inner.code : "";
  const message =
    typeof inner?.message === "string"
      ? inner.message
      : typeof body?.error === "string"
        ? body.error
        : typeof body?.detail === "string"
          ? body.detail
          : typeof body?.message === "string"
            ? body.message
            : "";
  const n = (v: unknown) => (typeof v === "number" && isFinite(v) ? v : null);
  return {
    rawCode: linkCode(code),
    /** The body's `detail` as text: FastAPI's own 422 names the field and the limit there. */
    detailText: typeof body?.detail === "string" ? body.detail : JSON.stringify(body?.detail ?? ""),
    message,
    retryable: body?.retryable === true || inner?.retryable === true,
    durationSec: n(body?.duration_sec) ?? n(inner?.duration_sec) ?? n(body?.duration) ?? n(inner?.duration),
    bytes: n(body?.bytes) ?? n(inner?.bytes) ?? n(body?.bytes_approx) ?? n(inner?.bytes_approx) ?? n(body?.size_bytes) ?? n(inner?.size_bytes),
  };
}

/**
 * A link request (change 36). Unlike `req` it keeps the error's `code`, which is what the dialog turns
 * into copy — a 422 "too_long" is not a generic failure.
 */
async function linkReq<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, withClientId(init));
  if (res.status === 401) {
    authListener?.(true);
    throw new AuthRequiredError(await errorMessage(res));
  }
  if (!res.ok) {
    let body: any = null;
    try {
      body = await res.json();
    } catch {
      /* not json */
    }
    // #68: a model refusal (`language_unsupported`, `model_not_installed`…) is not a link problem: keep its body so the
    // dialog words it (lib/turboAr `turboArErrorText`) instead of reading a 422 as "that isn't a link".
    // #82-2: a refused `note_id` (404 note_not_found / 409 note_in_trash) keeps its code too, so the caller retries without it.
    if (isTurboArRefusal(body?.code) || body?.code === "note_not_found" || body?.code === "note_in_trash") {
      const e = { message: messageOf(body), detail: typeof body?.detail === "string" ? body.detail : typeof body?.error === "string" ? body.error : null };
      throw new ApiError(res.status, e.message ?? `${res.status} ${res.statusText || "request failed"}`, e.detail, body);
    }
    const p = parseLinkError(body);
    // A body without a code (403 import off, 429 too many, 507 no space, FastAPI's 422) still gets copy.
    const code = codeForStatus(res.status, p.rawCode, p.detailText);
    throw new LinkError(res.status, p.message || `${res.status} ${res.statusText || "request failed"}`, code, p.retryable, { durationSec: p.durationSec, bytes: p.bytes });
  }
  authListener?.(false);
  return (await res.json()) as T;
}

/**
 * POST /api/history/clear (change 43). Like `linkReq` it keeps a field the UI needs: the 409 body's
 * `running_jobs`, so the row can say "2 jobs are running" instead of a bare error.
 */
async function startHistoryClear(includeNotes = false): Promise<HistoryClearStart> {
  // P9 (79-11): `include_notes` only goes out when ticked, so an older server never sees an unknown field.
  const res = await fetch("/api/history/clear", withClientId(json("POST", includeNotes ? { confirm: true, include_notes: true } : { confirm: true })));
  if (res.status === 401) {
    authListener?.(true);
    throw new AuthRequiredError(await errorMessage(res));
  }
  if (!res.ok) {
    let body: any = null;
    try {
      body = await res.json();
    } catch {
      /* not json */
    }
    const message = messageOf(body) ?? `${res.status} ${res.statusText || "request failed"}`;
    const running = Number(body?.running_jobs);
    // 0 or a missing field is not a "N jobs are running" state: keep it null so the caller says why.
    if (res.status === 409) throw new HistoryBusyError(message, Number.isFinite(running) && running > 0 ? Math.floor(running) : null);
    throw new ApiError(res.status, message, typeof body?.detail === "string" ? body.detail : null);
  }
  authListener?.(false);
  return (await res.json()) as HistoryClearStart;
}

export function jobsQueryString(q: JobQuery): string {
  const p = new URLSearchParams();
  if (q.q?.trim()) p.set("q", q.q.trim());
  if (q.status) p.set("status", q.status);
  if (q.language) p.set("language", q.language);
  if (q.since) p.set("since", q.since);
  if (q.limit) p.set("limit", String(q.limit));
  if (q.cursor) p.set("cursor", q.cursor);
  if (q.source) p.set("source", q.source);
  if (q.exclude_source) p.set("exclude_source", q.exclude_source);
  const s = p.toString();
  return s ? `?${s}` : "";
}

/** P8.1: GET /api/dictations query (only the filters that are set). */
export function dictationsQueryString(q: DictationQuery): string {
  const p = new URLSearchParams();
  if (q.q?.trim()) p.set("q", q.q.trim().slice(0, 200));
  if (q.status) p.set("status", q.status);
  if (q.client) p.set("client", q.client);
  if (q.mode) p.set("mode", q.mode);
  if (q.since) p.set("since", q.since);
  if (q.limit) p.set("limit", String(q.limit));
  if (q.cursor) p.set("cursor", q.cursor);
  const s = p.toString();
  return s ? `?${s}` : "";
}

export const api = {
  health: () => req<Health>("/api/health"),
  stats: () => req<Stats>("/api/stats"),
  settings: () => req<Settings>("/api/settings"),
  saveSettings: (s: SettingsWrite) => req<Settings>("/api/settings", json("PUT", s)),
  dryRunSettings: (s: SettingsWrite) => req<RetentionDryRun>("/api/settings?dry_run=1", json("PUT", s)),
  jobs: (q: JobQuery = {}) => req<JobList>(`/api/jobs${jobsQueryString(q)}`),
  job: (id: string, includeFiltered = false) => req<JobDetail>(`/api/jobs/${encodeURIComponent(id)}${includeFiltered ? "?include_filtered=1" : ""}`),
  cancel: (id: string) => req<Job>(`/api/jobs/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  /** BUG-10: `language` re-runs a finished job as Arabic/English (the API copies the audio to a new job). */
  retry: (id: string, language?: "ar" | "en", workerId?: string) =>
    req<Job>(
      `/api/jobs/${encodeURIComponent(id)}/retry`,
      language || workerId ? json("POST", { ...(language ? { language } : {}), ...(workerId ? { worker_id: workerId } : {}) }) : { method: "POST" },
    ),
  remove: (id: string) => req<void>(`/api/jobs/${encodeURIComponent(id)}`, { method: "DELETE" }),
  // Without provider_id the backend uses the default document provider. Change 38: documents follow the
  // job's stored `cleanup_mode` (PATCH /api/jobs/{id}), not a flag on this call (D9).
  documents: (id: string, providerId?: string, lang: "en" | "ar" = "en") =>
    req<Job>(`/api/jobs/${encodeURIComponent(id)}/documents`, json("POST", { ...(providerId ? { provider_id: providerId } : {}), lang })),
  providers: () => req<Provider[]>("/api/providers"),
  /**
   * `api.workers()` lists them; MI · #64n: `api.workers.idle.get/put(id)` reads and sets Unload when idle per kind
   * (`no-store`: the countdown must be fresh). PUT answers the GET shape, re-read after the change.
   */
  workers: Object.assign(() => req<{ workers: WorkerInfo[]; routing: Routing }>("/api/workers"), {
    idle: {
      get: (id: string, signal?: AbortSignal) =>
        req<WorkerIdle>(`/api/workers/${encodeURIComponent(id)}/idle`, { cache: "no-store", ...(signal ? { signal } : {}) }),
      put: (id: string, body: WorkerIdlePut) => req<WorkerIdle>(`/api/workers/${encodeURIComponent(id)}/idle`, json("PUT", body)),
    },
  }),
  addWorker: (w: WorkerInput) => req<WorkerInfo>("/api/workers", json("POST", w)),
  updateWorker: (id: string, w: Partial<WorkerInput> & { enabled?: boolean }) => req<WorkerInfo>(`/api/workers/${encodeURIComponent(id)}`, json("PATCH", w)),
  removeWorker: (id: string) => req<void>(`/api/workers/${encodeURIComponent(id)}`, { method: "DELETE" }),
  testWorker: (id: string) => req<WorkerTest>(`/api/workers/${encodeURIComponent(id)}/test`, { method: "POST" }),
  testWorkerDraft: (w: WorkerInput, signal?: AbortSignal) => req<WorkerTest>("/api/workers/test", { ...json("POST", w), ...(signal ? { signal } : {}) }),
  /** P6 (#67a): the cloud providers and models (static, no network). */
  cloudCatalogue: () => req<CloudCatalogue>("/api/workers/cloud/catalogue"),
  workerModels: (id: string) => req<{ models: string[] }>(`/api/workers/${encodeURIComponent(id)}/models`),
  /**
   * 27 Oct 2026 (owner decision): a one-time link to one worker's dashboard. POST — a GET could be cached or
   * prefetched and would burn the single use. The answer holds the ticket only; never the token. Every click must
   * ask again (the previous ticket is spent), so nothing here is memoised.
   */
  workerDashboardTicket: (id: string) =>
    req<WorkerDashboardTicket>(`/api/workers/${encodeURIComponent(id)}/dashboard-ticket`, { method: "POST" }),
  /**
   * #50 S2: set a worker up on another machine. The POST prints one command and one single-use code; the
   * wizard polls the progress route at 1 s (50i) and `cancel` drops this app's interest in the code.
   */
  startWorkerSetup: (target: WorkerSetupTarget, name?: string, signal?: AbortSignal) =>
    req<WorkerSetupCreated>("/api/workers/setup", { ...json("POST", name ? { target, name } : { target }), signal }),
  workerSetup: (id: string) => req<WorkerSetupProgress>(`/api/workers/setup/${encodeURIComponent(id)}`),
  cancelWorkerSetup: (id: string) =>
    req<WorkerSetupProgress>(`/api/workers/setup/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  setRouting: (r: Routing) => req<Routing>("/api/workers/routing", json("PUT", r)),
  cancelDownload: (id: string) => req<unknown>(`/api/workers/${encodeURIComponent(id)}/download/cancel`, { method: "POST" }),
  downloadModel: (id: string, modelId: string) => req<unknown>(`/api/workers/${encodeURIComponent(id)}/download`, json("POST", { model_id: modelId })),
  /** #68 "Retry conversion": convert the kept, verified download again (never downloads). */
  convertDownload: (id: string, modelId: string) => req<unknown>(`/api/workers/${encodeURIComponent(id)}/download/convert`, json("POST", { model_id: modelId })),
  /**
   * 26 Oct 2026: the console's Unload / Remove from disk. Unload is reversible (the files stay) and answers
   * 200 also when the model was not resident (`was_loaded: false`); Remove deletes that model's own cache
   * folder and passes the worker's status through (409 in use / downloading / transcribing, 500 read-only).
   */
  unloadWorkerModel: (id: string, modelId: string) =>
    req<UnloadResult>(`/api/workers/${encodeURIComponent(id)}/models/${encodeURIComponent(modelId)}/unload`, { method: "POST" }),
  removeWorkerModel: (id: string, modelId: string) =>
    req<ModelRemoveResult>(`/api/workers/${encodeURIComponent(id)}/models/${encodeURIComponent(modelId)}`, { method: "DELETE" }),
  variants: (id: string) => req<{ variants: Variant[] }>(`/api/jobs/${encodeURIComponent(id)}/variants`),
  startVariant: (id: string, model: ModelKey) => req<Variant>(`/api/jobs/${encodeURIComponent(id)}/variants`, json("POST", { model })),
  useVariant: (id: string, model: ModelKey) => req<Job>(`/api/jobs/${encodeURIComponent(id)}/variants/${model}/use`, { method: "POST" }),
  discardVariant: (id: string, model: ModelKey) => req<void>(`/api/jobs/${encodeURIComponent(id)}/variants/${model}`, { method: "DELETE" }),
  // Change 27a: the host helper (localhost only; 503 = helper offline, 409 = an action is already running).
  host: () => req<HostInfo>("/api/host"),
  hostAction: (action: HostActionKind, reuseEnv?: boolean, force?: boolean) =>
    req<{ id: string }>("/api/host/actions", json("POST", { action, ...(reuseEnv ? { reuse_env: true } : {}), ...(force ? { force: true } : {}) })),
  hostActionStatus: (id: string) => req<HostAction>(`/api/host/actions/${encodeURIComponent(id)}`),
  cancelHostAction: (id: string) => req<unknown>(`/api/host/actions/${encodeURIComponent(id)}/cancel`, { method: "POST" }),
  prompts: () => req<DocPrompt[]>("/api/prompts"),
  savePrompt: (k: PromptKind, text: string) => req<DocPrompt>(`/api/prompts/${k}`, json("PUT", { text })),
  resetPrompt: (k: PromptKind) => req<DocPrompt>(`/api/prompts/${k}/reset`, { method: "POST" }),
  promptVersions: (k: PromptKind) => req<PromptVersion[]>(`/api/prompts/${k}/versions`),
  restorePrompt: (k: PromptKind, n: number) => req<DocPrompt>(`/api/prompts/${k}/versions/${n}/restore`, { method: "POST" }),
  addProvider: (p: ProviderInput) => req<Provider>("/api/providers", json("POST", p)),
  updateProvider: (id: string, p: Partial<ProviderInput> & { enabled?: boolean }) =>
    req<Provider>(`/api/providers/${encodeURIComponent(id)}`, json("PATCH", p)),
  removeProvider: (id: string) => req<void>(`/api/providers/${encodeURIComponent(id)}`, { method: "DELETE" }),
  /** A65: a typed key checked with a free model-list call; nothing is saved (429 after 10 a minute). */
  checkProviderKey: (b: { kind: ProviderKind; api_key: string; base_url?: string | null; provider_id?: string | null }, signal?: AbortSignal) =>
    req<KeyCheck>("/api/providers/check", { ...json("POST", { kind: b.kind, api_key: b.api_key, ...(b.provider_id ? { provider_id: b.provider_id } : {}), ...(b.base_url ? { base_url: b.base_url } : {}) }), ...(signal ? { signal } : {}) }),
  checkLmStudioToken: (token: string, signal?: AbortSignal) =>
    req<KeyCheck>("/api/textmodel/lmstudio-token/check", { ...json("POST", { token }), ...(signal ? { signal } : {}) }),
  // #92 Connectors (P9.2). The secret goes out on add/edit only and never comes back (`secret_hint`).
  connectors: () => req<Connector[]>("/api/connectors", { cache: "no-store" }),
  addConnector: (b: ConnectorInput) => req<Connector>("/api/connectors", json("POST", b)),
  updateConnector: (id: string, b: ConnectorPatch) => req<Connector>(`/api/connectors/${encodeURIComponent(id)}`, json("PATCH", b)),
  removeConnector: (id: string) => req<void>(`/api/connectors/${encodeURIComponent(id)}`, { method: "DELETE" }),
  testConnector: (id: string) => req<ConnectorTest>(`/api/connectors/${encodeURIComponent(id)}/test`, { method: "POST" }),
  connectorTargets: (id: string) => req<ConnectorTarget[]>(`/api/connectors/${encodeURIComponent(id)}/targets`, { cache: "no-store" }),
  sendNote: (noteId: string, b: NoteSendBody) => req<NoteSendResult>(`/api/notes/${encodeURIComponent(noteId)}/send`, json("POST", b)),
  testProvider: (id: string) => req<Provider>(`/api/providers/${encodeURIComponent(id)}/test`, { method: "POST" }),
  providerModels: (id: string, refresh = false) =>
    req<ProviderModels>(`/api/providers/${encodeURIComponent(id)}/models${refresh ? "?refresh=1" : ""}`),
  // P3.8 · S1 (change 33): the owner's vocabulary. The GET answer is normalised by lib/vocabulary.ts.
  // Delete and restore are both `updateVocabularyTerm` (`{deleted: true|false}`) so Undo keeps the row.
  vocabulary: () => req<unknown>("/api/vocabulary"),
  addVocabularyTerm: (t: VocabularyInput) => req<VocabularyTerm>("/api/vocabulary", json("POST", t)),
  updateVocabularyTerm: (id: string, patch: VocabularyPatch) =>
    req<VocabularyTerm>(`/api/vocabulary/${encodeURIComponent(id)}`, json("PATCH", patch)),
  importVocabulary: (text: string) => req<VocabularyImportResult>("/api/vocabulary/import", json("POST", { text })),
  /** P4 (docs/API-CONTRACT.md "Speakers"): a recording's speakers. 409 `no_engine` until the engine is installed. */
  speakers: {
    run: (id: string, hint: { num?: number } = {}) => req<Job>(`/api/jobs/${encodeURIComponent(id)}/speakers/run`, json("POST", hint)),
    patch: (id: string, key: string, b: { label?: string | null; person_id?: string | null; person_name?: string }) =>
      req<JobSpeaker>(`/api/jobs/${encodeURIComponent(id)}/speakers/${encodeURIComponent(key)}`, json("PATCH", b)),
    merge: (id: string, from: string[], into: string) => req<JobSpeaker[]>(`/api/jobs/${encodeURIComponent(id)}/speakers/merge`, json("POST", { from, into })),
    line: (id: string, idx: number, key: string | null) => req<Segment>(`/api/jobs/${encodeURIComponent(id)}/segments/${idx}/speaker`, json("PATCH", { key })),
    suggestion: (id: string, key: string, action: "accept" | "dismiss") =>
      req<JobSpeaker>(`/api/jobs/${encodeURIComponent(id)}/speakers/${encodeURIComponent(key)}/suggestion/${action}`, { method: "POST" }),
  },
  /** P5 (docs/API-CONTRACT.md "P5"): a recording's meeting (404 `meeting_not_found` = none) and its attendees. */
  meeting: {
    get: (id: string) => req<Meeting>(`/api/jobs/${encodeURIComponent(id)}/meeting`),
    put: (id: string, b: { title?: string; event?: { account_id: string; uid: string; starts_at: string } }) =>
      req<Meeting>(`/api/jobs/${encodeURIComponent(id)}/meeting`, json("PUT", b)),
    unlink: (id: string) => req<void>(`/api/jobs/${encodeURIComponent(id)}/meeting`, { method: "DELETE" }),
    addAttendee: (id: string, b: { name: string; email?: string }) =>
      req<Attendee>(`/api/jobs/${encodeURIComponent(id)}/meeting/attendees`, json("POST", b)),
    /** S7: 413 / 422 `upload_refused` · `bad_type` · `unreadable` · `no_names` · `too_many`. */
    transcriptFile: (id: string, file: File) => {
      const fd = new FormData();
      fd.append("file", file, file.name);
      return req<NamesProposal>(`/api/jobs/${encodeURIComponent(id)}/meeting/transcript-file`, { method: "POST", body: fd });
    },
    /** 404 `no_transcript` / `meeting_not_found` = nothing imported. */
    names: (id: string) => req<NamesProposal>(`/api/jobs/${encodeURIComponent(id)}/meeting/names`),
    /** Undo = the same call with each applied row's `previous_label`. 409 `speakers_missing` without P4 speakers. */
    applyNames: (id: string, mapping: { speaker_key: string; name: string | null }[]) =>
      req<{ applied: { speaker_key: string; name: string | null; previous_label: string | null }[] }>(`/api/jobs/${encodeURIComponent(id)}/meeting/names/apply`, json("POST", { mapping })),
  },
  actionItems: {
    list: (id: string) => req<{ items: ActionItem[] }>(`/api/jobs/${encodeURIComponent(id)}/action-items`),
    add: (id: string, b: { text: string; assignee_id?: string | null }) => req<ActionItem>(`/api/jobs/${encodeURIComponent(id)}/action-items`, json("POST", b)),
    patch: (itemId: string, b: Partial<Pick<ActionItem, "text" | "assignee_id" | "status" | "due">>) =>
      req<ActionItem>(`/api/action-items/${encodeURIComponent(itemId)}`, json("PATCH", b)),
    remove: (itemId: string) => req<void>(`/api/action-items/${encodeURIComponent(itemId)}`, { method: "DELETE" }),
    /** 409 `no_document` when the recording has no Meeting Notes document. */
    extract: (id: string) => req<{ added: number; kept: number; items: ActionItem[] }>(`/api/jobs/${encodeURIComponent(id)}/action-items/extract`, json("POST", { from: "document" })),
  },
  calendars: {
    list: () => req<{ accounts: CalendarAccount[] }>("/api/calendars"),
    /** 422 `invalid_url` · `not_ics` · `private_address` · `unreachable` · `duplicate`. */
    add: (b: { url: string; label?: string; network: "internet" | "home" }) => req<CalendarAccount>("/api/calendars", json("POST", { kind: "ics", ...b })),
    remove: (id: string) => req<void>(`/api/calendars/${encodeURIComponent(id)}`, { method: "DELETE" }),
    sync: (id: string) => req<unknown>(`/api/calendars/${encodeURIComponent(id)}/sync`, { method: "POST" }),
    events: () => req<{ items: CalendarEvent[] }>("/api/calendar/events"),
    /** #80-16: events in progress or starting within 5 min (the web recorder's Link strip). */
    now: () => req<{ items: CalendarEvent[] }>("/api/calendar/now?margin_min=5"),
  },
  people: {
    list: () => req<Person[]>("/api/people"),
    create: (name: string, is_me = false) => req<Person>("/api/people", json("POST", { name, is_me })),
    patch: (id: string, b: { name?: string; is_me?: boolean; recognise?: boolean; recognise_ha?: boolean; consent?: boolean }) =>
      req<Person>(`/api/people/${encodeURIComponent(id)}`, json("PATCH", b)),
    remove: (id: string) => req<void>(`/api/people/${encodeURIComponent(id)}`, { method: "DELETE" }),
    enrol: (id: string, job_id: string, key: string) => req<Person>(`/api/people/${encodeURIComponent(id)}/voiceprints`, json("POST", { job_id, key })),
    /** S4: a recorded or uploaded voice sample (multipart `file`); 409 no_consent / no_engine / too_short, 422 bad_audio. */
    sample: (id: string, file: Blob, filename: string) => {
      const fd = new FormData();
      fd.append("file", file, filename);
      return req<Person>(`/api/people/${encodeURIComponent(id)}/voiceprints/sample`, { method: "POST", body: fd });
    },
    /** S4 "Find in past recordings": suggestions only — apply one with `speakers.patch(job_id, key, {person_id})`. */
    match: (id: string) => req<{ matches: VoiceMatch[] }>(`/api/people/${encodeURIComponent(id)}/match`, { method: "POST" }),
    removeVoice: (id: string, vid: string) => req<void>(`/api/people/${encodeURIComponent(id)}/voiceprints/${encodeURIComponent(vid)}`, { method: "DELETE" }),
    forgetAll: () => req<{ voiceprints: number; centroids: number }>("/api/voices/forget", json("POST", { confirm: true })),
  },
  // P3.8 · S3 (change 35): search every indexed transcript line.
  search: (b: SearchQuery) => req<SearchResponse>("/api/search", json("POST", b)),
  // P3.8 · S7 (change 41): the local meaning index. The bodies are read by lib/localIndex.ts, which accepts
  // both the console shape (`recordings`/`paragraphs`/`bytes`/`progress`) and the search status shape
  // (`jobs`/`chunks`/`size_bytes`/`building`), so the strip never guesses.
  indexStatus: () => req<unknown>("/api/index/status"),
  buildIndex: () => req<unknown>("/api/index/build", { method: "POST" }),
  /** Full rebuild (a model change, or after Delete): stops a running build, then re-embeds every job. */
  rebuildIndex: () => req<unknown>("/api/search/rebuild", { method: "POST" }),
  stopIndex: () => req<unknown>("/api/index/stop", { method: "POST" }),
  deleteIndex: () => req<void>("/api/index", { method: "DELETE" }),
  // P3.8 · S4 (change 36): resolve a link for the preview, then create a job that fetches it.
  // The resolve is a POST so a long URL stays out of the access log (the spec allows either).
  resolveLink: async (url: string): Promise<LinkPreview> =>
    normalisePreview(await linkReq<unknown>("/api/link/resolve", json("POST", { url })), url),
  fromUrl: (i: LinkJobInput) => linkReq<Job>("/api/jobs/from-url", json("POST", i)),
  // P3.8 · S5 (change 37): the text model that cleans up / translates a transcript. The payload is
  // normalised by lib/textmodel.ts (the card degrades to "not set up" when a field is missing).
  textModel: () => req<TextModelState>("/api/textmodel"),
  saveTextModel: (patch: TextModelPatch) => req<TextModelState>("/api/textmodel", json("PUT", patch)),
  textModelModels: (source: TextModelSource, refresh = false) =>
    req<TextModelProbe>(`/api/textmodel/models?source=${encodeURIComponent(source)}${refresh ? "&refresh=1" : ""}`),
  /** The cloud test is billed and leaves the machine: it needs the same per-action confirm as a clean-up. */
  testTextModel: (confirmCloud = false) =>
    req<TextModelTest>("/api/textmodel/test", confirmCloud ? json("POST", { confirm_cloud: true }) : { method: "POST" }),
  // Change 44 (review S8): the Built-in panel's three writes belong to the same card, so they go through
  // `req` too — a 401 must raise the app's "Reload to sign in" banner like every other call. The bodies are
  // read by lib/vram.ts (`builtinFromResponse`) and lib/builtin.ts (`normaliseTest`).
  textModelBuiltinDownload: (model?: string) =>
    req<unknown>("/api/textmodel/builtin/download", json("POST", model ? { model } : {})),
  textModelBuiltinCancelDownload: () =>
    req<unknown>("/api/textmodel/builtin/download/cancel", json("POST", {})),
  textModelBuiltinTest: () => req<unknown>("/api/textmodel/test", json("POST", { source: "builtin" })),
  /**
   * 26 Oct 2026: the Built-in panel's Unload / Remove from disk. Both answer with the card's state (the app
   * re-reads it after the action), so the card never has to guess what the worker did.
   */
  textModelBuiltinUnload: () => req<unknown>("/api/textmodel/builtin/unload", { method: "POST" }),
  textModelBuiltinDelete: (model?: string) =>
    req<unknown>(`/api/textmodel/builtin/model${model ? `?model=${encodeURIComponent(model)}` : ""}`, { method: "DELETE" }),
  /**
   * #49: a custom GGUF from Hugging Face. Three passthroughs — the worker parses the repository, reads the
   * licence and the GGUF headers, enforces the caps and verifies the checksum; the app forwards its payload,
   * its status and its sentence. `req` treats 202 and 200 alike (both carry the card's state), and an error
   * keeps the worker's `code` in `ApiError.body` for the dialog to branch on (`unreachable` → Retry).
   */
  textModelCustomInspect: (body: CustomInspectInput) =>
    req<unknown>("/api/textmodel/custom/inspect", json("POST", body)),
  textModelCustomAdd: (body: CustomAddInput) => req<unknown>("/api/textmodel/custom/model", json("POST", body)),
  /** `Remove from list` (49e): drops the entry, never the file — `textModelBuiltinDelete` frees the disk. */
  textModelCustomRemove: (model: string) =>
    req<unknown>(`/api/textmodel/custom/model?model=${encodeURIComponent(model)}`, { method: "DELETE" }),
  // P3.8 · S5 (change 38): a clean-up is started with a **per-run** model (change 46c) — `startCleanup` is
  // the only start path, since the pick must travel with the request and never as a separate write.
  /**
   * Change 46c: start a run with a **per-run** model. The override never writes the global Text model
   * setting (only `Make it my default` → `saveTextModel` does), and `base_url` is not accepted per run.
   */
  startCleanup: (id: string, opts: { pick?: TextModelPick | null; confirmCloud?: boolean } = {}) =>
    req<Job>(
      `/api/jobs/${encodeURIComponent(id)}/cleanup`,
      json("POST", {
        ...(opts.pick
          ? {
              source: opts.pick.source,
              model: opts.pick.model,
              ...(opts.pick.provider_id ? { provider_id: opts.pick.provider_id } : {}),
            }
          : {}),
        ...(opts.confirmCloud ? { confirm_cloud: true } : {}),
      }),
    ),
  /** Change 46e: stop the run and **keep** the copy on screen (DELETE also drops the copy). */
  cancelCleanup: (id: string) => req<Job>(`/api/jobs/${encodeURIComponent(id)}/cleanup/cancel`, { method: "POST" }),
  /** Change 46d: the run log (newest 10 + the total). Read by lib/cleanup.ts `normaliseRuns`. */
  cleanupRuns: (id: string) => req<unknown>(`/api/jobs/${encodeURIComponent(id)}/cleanup`),
  cleanupState: (id: string) => req<Cleanup>(`/api/jobs/${encodeURIComponent(id)}/cleanup`),
  removeCleanup: (id: string) => req<void>(`/api/jobs/${encodeURIComponent(id)}/cleanup`, { method: "DELETE" }),
  setCleanupMode: (id: string, mode: "original" | "cleaned") =>
    req<Job>(`/api/jobs/${encodeURIComponent(id)}`, json("PATCH", { cleanup_mode: mode })),
  // P3.8 · S6 (change 39): fix one transcript line. Answers the previous text (for Undo) plus the stored
  // segment; 409 while the job runs or Live is recording. The body is read by lib/edits.ts.
  editSegment: (id: string, idx: number, text: string) =>
    req<unknown>(`/api/jobs/${encodeURIComponent(id)}/segments/${idx}`, json("PATCH", { text })),
  // P3.8 · S6 (change 40): terms learned from the owner's own line edits. Nothing is added until accept.
  // The list/answer bodies are read by lib/vocabulary.ts (the backend is landing in parallel).
  vocabCandidates: () => req<unknown>("/api/vocabulary/candidates"),
  acceptCandidate: (id: string) =>
    req<unknown>(`/api/vocabulary/candidates/${encodeURIComponent(id)}/accept`, { method: "POST" }),
  dismissCandidate: (id: string) =>
    req<void>(`/api/vocabulary/candidates/${encodeURIComponent(id)}/dismiss`, { method: "POST" }),
  acceptAllCandidates: (ids: string[]) =>
    req<unknown>("/api/vocabulary/candidates/accept-all", json("POST", { ids })),
  // GS-7 (design #58e): GPU sharing on the Wording card. Opening it reads the worker's /health and LM Studio's
  // list once — never a model call. The unload is the card's own button (409 answering / 422 confirm_required).
  gpuShare: () => req<GpuShareState>("/api/gpu-share"),
  saveGpuShare: (patch: GpuSharePatch) => req<GpuShareState>("/api/gpu-share", json("PUT", patch)),
  gpuShareLmStudio: () => req<GpuShareLmModel[]>("/api/gpu-share/lmstudio"),
  gpuShareUnload: (instanceId: string, force = false) =>
    req<GpuShareUnloadResult>(
      "/api/gpu-share/lmstudio/unload",
      json("POST", force ? { instance_id: instanceId, force: true, confirm: true } : { instance_id: instanceId }),
    ),
  // P8 · S1 (change 43): clear all history. The summary feeds the row and the bar's denominator; the
  // POST starts the delete (409 + `running_jobs` while jobs run) and GET is the progress polled once a second.
  historySummary: () => req<HistorySummary>("/api/history/summary"),
  clearHistory: (includeNotes = false) => startHistoryClear(includeNotes),
  historyClear: () => req<HistoryClearStatus>("/api/history/clear"),
  // P8 · S4 (change 42i): the local dictation app (Linux). The state carries the newest action, so the
  // card's poll is one request; the POST answers 202 {id}, 409 while another action runs, 503 helper offline.
  dictate: () => req<DictateInfo>("/api/dictate"),
  /**
   * 26 Oct 2026: one installer action's own file — the **fresh** per-step status and the log tail, written by the
   * host helper at every step. `GET /api/dictate` carries the newest action but no log tail, and (before this)
   * the card only read that one, so a run published its steps in one go at the end.
   */
  dictateActionStatus: (id: string) => req<DictateAction & { log_tail?: string | null }>(`/api/dictate/actions/${encodeURIComponent(id)}`),
  dictateAction: (body: DictateActionInput) => req<{ id: string }>("/api/dictate/actions", json("POST", body)),
  // #56 / #60 (MU56): Home Assistant (Wyoming) listeners, network access (MW3) and voice models (MT).
  /** `signal`: the card's poll aborts a request that hangs (S1), so one stuck GET never stops the 5 s poll. */
  wyoming: (signal?: AbortSignal) => req<WyOverview>("/api/wyoming", signal ? { signal } : undefined),
  /** #68 (68b3 A): the one-time switch note's "Got it", remembered on the server for every device. */
  arSwitchSeen: () => req<WyArSwitch>("/api/wyoming/ar-switch/seen", { method: "POST" }),
  addListener: (b: WyListenerBody) => req<WyListener>("/api/wyoming/listeners", json("POST", b)),
  updateListener: (id: string, b: WyListenerBody) => req<WyListener>(`/api/wyoming/listeners/${encodeURIComponent(id)}`, json("PATCH", b)),
  removeListener: (id: string) => req<void>(`/api/wyoming/listeners/${encodeURIComponent(id)}`, { method: "DELETE" }),
  startListener: (id: string) => req<WyListener>(`/api/wyoming/listeners/${encodeURIComponent(id)}/start`, { method: "POST" }),
  stopListener: (id: string) => req<WyListener>(`/api/wyoming/listeners/${encodeURIComponent(id)}/stop`, { method: "POST" }),
  testListener: (id: string) => req<WyTest>(`/api/wyoming/listeners/${encodeURIComponent(id)}/test`, { method: "POST" }),
  wyomingNetwork: (signal?: AbortSignal) => req<WyNetwork>("/api/wyoming/network", signal ? { signal } : undefined),
  applyWyomingNetwork: (b: WyNetworkBody) => req<WyNetworkPost>("/api/wyoming/network", json("POST", b)),
  dropWyomingPending: () => req<void>("/api/wyoming/network/pending", { method: "DELETE" }),
  // P10 MP + #64: the LM Studio conversation proxy. Answers that carry a key are `no-store` on the server, and the
  // key is never kept anywhere but the card's own state.
  lmProxy: (signal?: AbortSignal) => req<ProxyState>("/api/lm-proxy", { cache: "no-store", ...(signal ? { signal } : {}) }),
  /** Turning it on the first time answers the key once: returned as `newKey`, with `state.key` filled in. */
  patchLmProxy: async (b: ProxyPatch): Promise<{ state: ProxyState; newKey: string | null }> => {
    const raw = await req<ProxyPatchRaw>("/api/lm-proxy", { ...json("PATCH", b), cache: "no-store" });
    if (typeof raw.key === "string") {
      const k = raw.key;
      return { state: { ...raw, key: { set: true, hint: k.slice(-4), created_at: null } }, newKey: k };
    }
    return { state: raw as ProxyState, newKey: null };
  },
  rotateLmProxyKey: () => req<ProxyNewKey>("/api/lm-proxy/key", { method: "POST", cache: "no-store" }),
  testLmProxy: () => req<ProxyTest>("/api/lm-proxy/test", { method: "POST", cache: "no-store" }),
  // API keys per client: answers that carry a key are `no-store`; the key lives only in the card's state.
  apiKeys: () => req<ApiKeysState>("/api/keys", { cache: "no-store" }),
  setKeyRequire: (b: { v1?: boolean; mcp?: boolean }) => req<ApiKeysState>("/api/keys/require", { ...json("PUT", b), cache: "no-store" }),
  createApiKey: (b: { name: string; scopes: ApiKeyScope[] }) => req<ApiKeyNew>("/api/keys", { ...json("POST", b), cache: "no-store" }),
  rotateApiKey: (id: string) => req<ApiKeyNew>(`/api/keys/${encodeURIComponent(id)}/rotate`, { method: "POST", cache: "no-store" }),
  patchApiKey: (id: string, b: { name?: string; scopes?: ApiKeyScope[] }) => req<ApiKey>(`/api/keys/${encodeURIComponent(id)}`, json("PATCH", b)),
  revokeApiKey: (id: string) => req<ApiKey>(`/api/keys/${encodeURIComponent(id)}`, { method: "DELETE" }),
  purgeApiKey: (id: string) => req<{ id: string; deleted: true }>(`/api/keys/${encodeURIComponent(id)}?purge=1`, { method: "DELETE" }),
  // P8.1 item 6 (#77-1): pairing Whisper Dictate on another computer. The code lives only in the panel's state.
  createDictatePairing: (b: { name?: string } = {}) =>
    req<DictatePairing>("/api/dictate/pairings", { ...json("POST", b), cache: "no-store" }),
  dictatePairing: (id: string) => req<DictatePairingStatus>(`/api/dictate/pairings/${encodeURIComponent(id)}`, { cache: "no-store" }),
  /** Idempotent. `keepalive` so a cancel sent while the page goes away still leaves. */
  cancelDictatePairing: (id: string) =>
    req<unknown>(`/api/dictate/pairings/${encodeURIComponent(id)}`, { method: "DELETE", keepalive: true }),
  /** #77-5: this machine's HTTPS certificate (null = `make tls` never run). */
  tls: () => req<{ tls: TlsInfo | null }>("/api/tls", { cache: "no-store" }),
  // P8.1 (#72): dictation history. Errors carry `{error, detail, code}` (the code is in `ApiError.body`).
  dictations: (q: DictationQuery = {}) => req<DictationList>(`/api/dictations${dictationsQueryString(q)}`, { cache: "no-store" }),
  dictation: (id: string) => req<Dictation>(`/api/dictations/${encodeURIComponent(id)}`, { cache: "no-store" }),
  /** 202 with `steps.retranscribe.status: "running"`; local workers only. Nothing is pasted anywhere. */
  retranscribeDictation: (id: string, body: DictationRetranscribeBody = {}) =>
    req<Dictation>(`/api/dictations/${encodeURIComponent(id)}/retranscribe`, json("POST", body)),
  /** Synchronous: `cleanup` ok (new `cleaned`) or `refused` + `reason`. */
  cleanupDictation: (id: string, body: DictationCleanupBody = {}) =>
    req<Dictation>(`/api/dictations/${encodeURIComponent(id)}/cleanup`, json("POST", body)),
  /** #74: re-run an edit entry on its stored original (copy only — nothing is pasted). */
  rerunEdit: (id: string, body: DictationEditBody = {}) =>
    req<Dictation>(`/api/dictations/${encodeURIComponent(id)}/edit`, json("POST", body)),
  deleteDictation: (id: string) => req<void>(`/api/dictations/${encodeURIComponent(id)}`, { method: "DELETE" }),
  /** Deletes every entry with its job and audio (dictation jobs only). `confirm` must be the literal `true`. */
  clearDictations: () => req<{ deleted: number }>("/api/dictations/clear", json("POST", { confirm: true })),
  // P8.1 item 2 (#73): tone per app. PUT is a full replace (422 `bad_request` names the refused field).
  tones: () => req<ToneAnswer>("/api/dictation/tones", { cache: "no-store" }),
  saveTones: (settings: ToneSettings) => req<ToneAnswer>("/api/dictation/tones", json("PUT", settings)),
  resolveTone: (body: { app_id?: string; site?: string }) => req<ToneResolve>("/api/dictation/tones/resolve", json("POST", body)),
  // P8.1 item 4 (#75, contract "P8.1 — Assistant key"): Ask again reruns the stored or an edited question here (nothing
  // is pasted) and answers an `AssistantReply` (202 while running), read by `normaliseAskAgain` (lib/assistant.ts).
  askAgain: (id: string, body: { text?: string } = {}) =>
    req<unknown>(`/api/dictations/${encodeURIComponent(id)}/ask`, json("POST", body)),
  /** The console's answer to a confirm / choose token (single-use, 120 s): `410 expired`, `409 used`, `404 unknown_token`. */
  askConfirm: (id: string, token: string, accept: boolean) =>
    req<AssistantReply>(`/api/dictations/${encodeURIComponent(id)}/ask/confirm`, json("POST", { token, accept })),
  /** Stop a running task (the reply's `id`); a document generation that already started keeps running. */
  assistantCancel: (taskId: string) => req<AssistantReply>(`/v1/assistant/${encodeURIComponent(taskId)}/cancel`, json("POST", {})),
  /** GET / PUT /api/dictation/assistant → `{settings, model, speech, commands}` (read with `normaliseAssistantView`). */
  assistantSettings: () => req<unknown>("/api/dictation/assistant", { cache: "no-store" }),
  /** A full replace of the four settings (unknown fields 422). */
  saveAssistantSettings: (settings: AssistantSettings) => req<unknown>("/api/dictation/assistant", json("PUT", settings)),
  voiceModels: () => req<VoiceModels>("/api/tts/models"),
  downloadVoiceModel: (id: string) => req<VoiceModelRow>(`/api/tts/models/${encodeURIComponent(id)}/download`, { method: "POST" }),
  cancelVoiceDownload: (id: string) => req<VoiceModelRow>(`/api/tts/models/${encodeURIComponent(id)}/download/cancel`, { method: "POST" }),
  removeVoiceModel: (id: string, force = false) =>
    req<{ removed: boolean; stopped: { id: string; name: string }[] }>(`/api/tts/models/${encodeURIComponent(id)}${force ? "?force=1" : ""}`, { method: "DELETE" }),
  /** POST /api/tts/sample → a WAV blob. The client never sends text: the server speaks its fixed sentence. */
  voiceSample: async (model: string, voice: string | null, signal?: AbortSignal): Promise<Blob> => {
    const res = await fetch("/api/tts/sample", withClientId({ ...json("POST", { model, ...(voice ? { voice } : {}) }), signal }));
    if (res.status === 401) {
      authListener?.(true);
      throw new AuthRequiredError(await errorMessage(res));
    }
    if (!res.ok) {
      const e = await readError(res);
      throw new ApiError(res.status, e.message, e.detail, e.body);
    }
    return res.blob();
  },

  // ---- P9 · Notes & Collaboration (docs/API-CONTRACT.md "P9 — Notes & Collaboration"). Errors keep `{code}` in `ApiError.body`.
  noteFolders: () => req<NoteFolder[]>("/api/notes/folders", { cache: "no-store" }),
  createNoteFolder: (name: string) => req<NoteFolder>("/api/notes/folders", json("POST", { name })),
  patchNoteFolder: (id: string, b: { name?: string; position?: number }) => req<NoteFolder>(`/api/notes/folders/${encodeURIComponent(id)}`, json("PATCH", b)),
  deleteNoteFolder: (id: string, moveTo?: string) =>
    req<void>(`/api/notes/folders/${encodeURIComponent(id)}${moveTo ? `?move_to=${encodeURIComponent(moveTo)}` : ""}`, { method: "DELETE" }),
  notes: (q: NoteQuery = {}) => req<NoteList>(`/api/notes${queryString({ ...q, pinned: q.pinned ? 1 : undefined, trash: q.trash ? 1 : undefined })}`, { cache: "no-store" }),
  note: (id: string) => req<Note>(`/api/notes/${encodeURIComponent(id)}`, { cache: "no-store" }),
  /** `job_id` = Add to notes; 409 `job_has_note` carries the existing `note_id` in `ApiError.body`. */
  createNote: (b: NoteCreate = {}) => req<Note>("/api/notes", json("POST", b)),
  /** 409 `edited_elsewhere` carries `{note}` (theirs) in `ApiError.body`. */
  patchNote: (id: string, b: NotePatch) => req<Note>(`/api/notes/${encodeURIComponent(id)}`, json("PATCH", b)),
  deleteNote: (id: string, forever = false) => req<void>(`/api/notes/${encodeURIComponent(id)}${forever ? "?forever=1" : ""}`, { method: "DELETE" }),
  restoreNote: (id: string) => req<Note>(`/api/notes/${encodeURIComponent(id)}/restore`, { method: "POST" }),
  emptyNotesTrash: () => req<{ deleted: number }>("/api/notes/trash/empty", { method: "POST" }),
  noteVersions: (id: string) => req<NoteVersion[]>(`/api/notes/${encodeURIComponent(id)}/versions`, { cache: "no-store" }),
  noteVersion: (id: string, n: number) => req<NoteVersionText>(`/api/notes/${encodeURIComponent(id)}/versions/${n}`, { cache: "no-store" }),
  restoreNoteVersion: (id: string, n: number, base_updated_at: string) =>
    req<Note>(`/api/notes/${encodeURIComponent(id)}/versions/${n}/restore`, { method: "POST", body: JSON.stringify({ base_updated_at }) }),
  /** #82-5 Remove from this note: the Note, or `undefined` (204) when an untouched auto note went with its last part. */
  removeNotePart: (id: string, jobId: string) => req<Note | undefined>(`/api/notes/${encodeURIComponent(id)}/jobs/${encodeURIComponent(jobId)}`, { method: "DELETE" }),
  consent: () => req<Consent>("/api/consent", { cache: "no-store" }),
  acknowledgeConsent: (client: "console" | "mac" | "linux" = "console") => req<Consent>("/api/consent", json("POST", { acknowledged: true, client })),
  resetConsent: () => req<Consent>("/api/consent", { method: "DELETE" }),
  /** 202 running; poll `noteSummary`. 404 `no_summary` on the GET means none was written. */
  writeNoteSummary: (id: string, lang: "auto" | "en" = "auto") => req<NoteSummary>(`/api/notes/${encodeURIComponent(id)}/summary`, json("POST", { lang })),
  noteSummary: (id: string, lang: "auto" | "en" = "auto") => req<NoteSummary>(`/api/notes/${encodeURIComponent(id)}/summary?lang=${lang}`, { cache: "no-store" }),
  cancelNoteSummary: (id: string, lang: "auto" | "en" = "auto") => req<void>(`/api/notes/${encodeURIComponent(id)}/summary?lang=${lang}`, { method: "DELETE" }),
  noteChats: (scope: ChatScope) => req<ChatItem[]>(`/api/notes/chats${chatScopeQuery(scope)}`, { cache: "no-store" }),
  createNoteChat: (scope: ChatScope = {}) => req<Chat>("/api/notes/chats", json("POST", scope)),
  noteChat: (cid: string) => req<Chat>(`/api/notes/chats/${encodeURIComponent(cid)}`, { cache: "no-store" }),
  deleteNoteChat: (cid: string) => req<void>(`/api/notes/chats/${encodeURIComponent(cid)}`, { method: "DELETE" }),
  /** 202 with the user message and a running assistant message; poll `noteChat`. */
  askNoteChat: (cid: string, text: string) => req<Chat>(`/api/notes/chats/${encodeURIComponent(cid)}/messages`, json("POST", { text })),
  searchNotes: (b: NoteSearchQuery) => req<NoteSearchResponse>("/api/notes/search", json("POST", b)),
  /** #84 Draft from what I said → 202 running; 409 `no_owner_voice` / `not_empty` / `running` / …, 429 `busy`. */
  draftNote: (id: string) => req<NoteDraft>(`/api/notes/${encodeURIComponent(id)}/draft`, { method: "POST" }),
  /** #84-4 the past-recordings draft run; progress arrives as `notes` change events. 409 `no_text_model` / `cloud_off`. */
  draftPast: () => req<DraftPast>("/api/notes/draft-past", { cache: "no-store" }),
  startDraftPast: () => req<DraftPastStart>("/api/notes/draft-past", { method: "POST" }),
  writeNoteEmail: (id: string, b: { tone?: "formal" | "casual"; to?: string[] } = {}) => req<NoteEmail>(`/api/notes/${encodeURIComponent(id)}/email`, json("POST", b)),
  patchNoteEmail: (id: string, b: { subject?: string; body?: string }) => req<NoteEmail>(`/api/notes/${encodeURIComponent(id)}/email`, json("PATCH", b)),
  /** POST /api/notes/{id}/export → the file and the name the server gave it (`Content-Disposition`). */
  exportNote: async (id: string, b: NoteExportBody): Promise<{ blob: Blob; filename: string | null }> => {
    const res = await fetch(`/api/notes/${encodeURIComponent(id)}/export`, withClientId(json("POST", b)));
    if (res.status === 401) {
      authListener?.(true);
      throw new AuthRequiredError(await errorMessage(res));
    }
    if (!res.ok) {
      const e = await readError(res);
      throw new ApiError(res.status, e.message, e.detail, e.body);
    }
    // The contract sends both: `filename="<ascii>"; filename*=UTF-8''<encoded>`; the UTF-8 one keeps an Arabic title.
    const cd = res.headers.get("Content-Disposition") ?? "";
    const ascii = /filename="?([^";]+)"?/i.exec(cd)?.[1] ?? null;
    const utf = /filename\*=UTF-8''([^;\s]+)/i.exec(cd)?.[1];
    let filename = ascii;
    try {
      if (utf) filename = decodeURIComponent(utf);
    } catch {
      filename = ascii ?? utf ?? null; // a malformed %-escape falls back to the ASCII name
    }
    return { blob: await res.blob(), filename };
  },
};

/** `?a=1&b=x` from the defined, non-empty values (`""` when none). */
function queryString(q: Record<string, string | number | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) if (v !== undefined && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}

/** GET /api/notes/chats takes exactly one of `note_id` · `folder` · `all=1`. */
function chatScopeQuery(s: ChatScope): string {
  return "note_id" in s ? queryString({ note_id: s.note_id }) : "folder_id" in s ? queryString({ folder: s.folder_id }) : "?all=1";
}

export const urls = {
  audio: (id: string) => `/api/jobs/${encodeURIComponent(id)}/audio`,
  /** S4: a speaker's longest turn (≤ 8 s mp3); 404 `audio_gone`. */
  speakerClip: (id: string, key: string) => `/api/jobs/${encodeURIComponent(id)}/speakers/${encodeURIComponent(key)}/clip`,
  /** S4: the clip a recording's voiceprint came from; 404 `no_source` / `audio_gone`. */
  voiceClip: (pid: string, vid: string) => `/api/people/${encodeURIComponent(pid)}/voiceprints/${encodeURIComponent(vid)}/clip`,
  /**
   * Change 38 (D9): `cleaned` exports the cleaned copy and names the file `…_cleaned.txt`. The flag is
   * **always explicit** (`1` or `0`): with no flag the backend follows the job's stored mode, and the
   * screen could be showing the other copy.
   */
  exportFile: (id: string, fmt: "txt" | "srt" | "vtt" | "json", timestamps = false, cleaned = false) => {
    const q = [timestamps ? "timestamps=1" : "", `cleaned=${cleaned ? 1 : 0}`].filter(Boolean).join("&");
    return `/api/jobs/${encodeURIComponent(id)}/export.${fmt}?${q}`;
  },
  events: "/api/events",
  /** Change 33: the vocabulary download (client-side fallback is not needed — the file comes from the API). */
  vocabularyExport: (format: "txt" | "json") => `/api/vocabulary/export?format=${format}`,
};

export interface UploadOpts {
  language: Lang;
  prompt: string;
  source: "upload" | "record" | "meeting";
  /** #80-16: source=meeting only — the linked calendar event (sent as JSON). */
  meeting?: { title: string; platform: string | null; event: CalendarEvent };
  workerId?: string | null;
  /** P3.7: "turbo" | "large-v3"; omitted = the default for final transcripts. */
  model?: string | null;
  /** Change 14: stereo call recording (L = You, R = Others). */
  channels?: 1 | 2;
  /** P3.5: marks taken while recording, [{t, note}] (sent as JSON). */
  marks?: { t: number; note: string }[];
  /** #82-2: put the recording into this note as its next part (404 `note_not_found` / 409 `note_in_trash`: no job is made; retry without it). */
  noteId?: string | null;
  onProgress?: (loaded: number, total: number) => void;
  signal?: AbortSignal;
}

/** Multipart upload via XHR so we get upload progress. */
export function uploadJob(file: Blob, filename: string, o: UploadOpts): Promise<Job> {
  return new Promise((resolve, reject) => {
    const fd = new FormData();
    fd.append("file", file, filename);
    fd.append("language", o.language);
    fd.append("prompt", o.prompt);
    fd.append("source", o.source);
    if (o.workerId) fd.append("worker_id", o.workerId);
    if (o.model) fd.append("model", o.model);
    if (o.channels === 2) fd.append("channels", "2");
    if (o.marks?.length) fd.append("marks", JSON.stringify(o.marks));
    if (o.noteId) fd.append("note_id", o.noteId);
    if (o.meeting) fd.append("meeting", JSON.stringify(o.meeting));
    const x = new XMLHttpRequest();
    x.open("POST", "/api/jobs");
    x.setRequestHeader("Accept", "application/json");
    x.setRequestHeader(CLIENT_ID_HEADER, CLIENT_ID);
    x.upload.onprogress = (e) => e.lengthComputable && o.onProgress?.(e.loaded, e.total);
    x.onload = () => {
      let body: any = null;
      try {
        body = JSON.parse(x.responseText);
      } catch {
        /* ignore */
      }
      if (x.status >= 200 && x.status < 300) return resolve(body as Job);
      if (x.status === 401) authListener?.(true);
      // the parsed body rides along (#68: its `code` picks the words for a refused model)
      reject(new ApiError(x.status, uploadErrorMessage(x.status, body), null, body));
    };
    x.onerror = () => reject(new ApiError(0, "Network error: the app is not reachable."));
    x.onabort = () => reject(new ApiError(0, "Upload cancelled."));
    o.signal?.addEventListener("abort", () => x.abort());
    x.send(fd);
  });
}

/** Human message for POST /api/jobs failures (413 / 415 / 507 / other). */
export function uploadErrorMessage(status: number, body: any): string {
  const raw = body?.error;
  const server = typeof raw === "string" ? raw : typeof raw?.message === "string" ? raw.message : typeof body?.detail === "string" ? body.detail : "";
  const base: Record<number, string> = {
    413: "This file is larger than the upload limit.",
    415: "This file can't be decoded. Use an audio file or a video with an audio track.",
    507: "Not enough free disk space for this upload. Free some space or delete old jobs, then try again.",
  };
  if (base[status]) return server && !/^(file_too_large|unsupported|insufficient)/i.test(server) ? `${base[status]} (${server})` : base[status];
  return server || `Upload failed (${status || "network"}).`;
}
