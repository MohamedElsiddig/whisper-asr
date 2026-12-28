/**
 * P3.7 (change 26): the local models, derived from Health. Large-v3 and Parakeet were retired (owner, 28 Dec):
 * Turbo, Cohere Transcribe 2 (when the worker lists it) and Turbo · Arabic dialects (TurboArRow) remain.
 */
import { useRef } from "react";
import { useStore } from "../api/store";
import type { DownloadState, Health, Job, ModelKey, WorkerInfo, WorkerModel } from "../api/types";
import { fmtBytes } from "./format";
import { TURBO_AR, TURBO_AR_NAME, TURBO_AR_REPO, TURBO_AR_ROW_NAME, TURBO_AR_SHORT, TURBO_AR_SIZE, TURBO_AR_SPEED, turboArComparable, turboArUsable } from "./turboAr";

export interface ModelMeta {
  key: ModelKey;
  label: string; // "Turbo"
  name: string; // "whisper-large-v3-turbo"
  repo: string; // download id
  size: number; // bytes (fallback when Health doesn't say)
  speed: string;
  /** Job meta / pill text: "turbo", "cohere" */
  short: string;
  /** P11: the languages it transcribes (null = every language). */
  languages: readonly string[] | null;
  /** P11: takes a word list / prompt (the Dictionary). */
  promptable: boolean;
  /** P11 (#57a): the credit line under the speed. */
  licence?: string;
  /** #68: false = refuses `task: translate` (Turbo · Arabic dialects). Absent = it can. */
  translates?: boolean;
}

/** #93: Cohere Transcribe 2 (per job, Final and Live when the worker lists it); the CUDA worker's id. */
export const COHERE: ModelKey = "cohere";
export const COHERE_ID = "cohere-transcribe-2";

export const MODELS: Record<ModelKey, ModelMeta> = {
  turbo: { key: "turbo", label: "Turbo", name: "whisper-large-v3-turbo", repo: "mlx-community/whisper-large-v3-turbo", size: 1_610_000_000, speed: "fast · ~35–45× realtime", short: "turbo", languages: null, promptable: true },
  // #68 (owner, 8 Nov): per job and in Compare only — never in MODEL_KEYS, so the Final / Live radios, the Live
  // switch and the Models rows (TurboArRow draws its own) never list it. Arabic only, no word list, no translate.
  "turbo-ar": { key: "turbo-ar", label: TURBO_AR_NAME, name: TURBO_AR_ROW_NAME, repo: TURBO_AR_REPO, size: TURBO_AR_SIZE, speed: TURBO_AR_SPEED, short: TURBO_AR_SHORT, languages: ["ar"], promptable: false, translates: false, licence: "oddadmix · Apache-2.0" },
  // #93: not in MODEL_KEYS (it shows only when the worker lists it); the Final / Live radios and the Live switch add it.
  cohere: { key: "cohere", label: "Cohere Transcribe 2", name: COHERE_ID, repo: COHERE_ID, size: 2_300_000_000, speed: "recordings · ~60× realtime", short: "cohere", languages: null, promptable: false, translates: false, licence: "Cohere · Apache-2.0" },
};
/** #68: the console key of Whisper Turbo · Arabic dialects. */
export const TURBO_AR_KEY: ModelKey = TURBO_AR;
/** The Whisper model every worker runs (every language). The Mac banner uses only this. */
export const MODEL_KEYS: ModelKey[] = ["turbo"];

/** "large-v3-turbo", "whisper-large-v3-turbo", "cohere-transcribe-2" → key; a retired name ("large-v3") → null. */
export function modelKeyOf(s: string | null | undefined): ModelKey | null {
  if (!s) return null;
  const v = s.toLowerCase();
  // #68: the Arabic-dialect Turbo (`turbo-ar`, `large-v3-turbo-ar`, the repo id) is its own key, never Turbo.
  if (v === "turbo-ar" || v.endsWith("turbo-ar") || v.includes("arabic-dialectal")) return "turbo-ar";
  if (v.includes("cohere")) return "cohere";
  if (v.includes("turbo")) return "turbo";
  return null;
}

/** Model size in the app's format: 1.6 GB / 3.1 GB (owner decision 31a: one decimal, not 1.61/3.09). */
export const modelGb = (b: number) => (b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : fmtBytes(b));

export interface ModelView extends WorkerModel {
  meta: ModelMeta;
  downloading: boolean;
  pct: number;
  /** Resident on the GPU right now (only the CUDA worker reports it per model). */
  loaded: boolean;
  /** P11: the model worker can run this model at all (Turbo always; Cohere only when the worker lists it). */
  offered: boolean;
}

/**
 * The Whisper model with installed/download state, plus Cohere when `workers` names a model worker that lists it.
 * `workers` is optional so older callers keep the Turbo row.
 */
export function workerModels(h: Health | null, workers?: WorkerInfo[] | null): ModelView[] {
  const w = h?.worker;
  const list = w?.models;
  const make = (key: ModelKey, m: Partial<WorkerModel>, offered = true): ModelView => {
    const meta = MODELS[key];
    const d = m.download ?? null;
    const total = d?.total || m.size_bytes || meta.size;
    const downloading = d?.status === "running";
    return {
      key,
      model_id: m.model_id ?? meta.repo,
      size_bytes: m.size_bytes ?? meta.size,
      installed: !!m.installed,
      loaded: !!m.loaded,
      download: d,
      live_delay_sec: m.live_delay_sec ?? null,
      // #48: the worker's own remove state rides through untouched (absent on a worker that does not send it)
      ...(m.disk_mb !== undefined ? { disk_mb: m.disk_mb } : {}),
      ...(m.can_remove !== undefined ? { can_remove: m.can_remove } : {}),
      ...(m.remove_reason !== undefined ? { remove_reason: m.remove_reason } : {}),
      ...(m.remove_blocked_reason !== undefined ? { remove_blocked_reason: m.remove_blocked_reason } : {}),
      meta,
      downloading,
      pct: downloading && total ? Math.min(100, Math.round((d!.bytes / total) * 100)) : 0,
      offered,
    };
  };
  const owner = workers ? modelWorker(workers) : null;
  /** #93: the Cohere row, only when the model worker lists it. */
  const cohere = (): ModelView[] => {
    const row = owner?.models?.find((r) => r.id === COHERE_ID);
    if (!row) return [];
    const dl = w?.download && modelKeyOf(w.download.model_id) === COHERE && w.download.status !== "idle" ? w.download : null;
    return [
      make(COHERE, {
        model_id: row.id,
        size_bytes: row.size_bytes ?? undefined,
        installed: !!row.present,
        loaded: !!row.loaded,
        download: dl,
        ...(row.disk_mb !== undefined ? { disk_mb: row.disk_mb } : {}),
        ...(row.can_remove !== undefined ? { can_remove: row.can_remove } : {}),
        ...(row.remove_reason !== undefined ? { remove_reason: row.remove_reason } : {}),
        ...(row.remove_blocked_reason !== undefined ? { remove_blocked_reason: row.remove_blocked_reason } : {}),
      }),
    ];
  };
  if (list?.length) {
    return [
      ...MODEL_KEYS.map((k) => {
        const m = list.find((x) => x.key === k);
        return make(k, m ?? {});
      }),
      ...cohere(),
    ];
  }
  // Pre-P3.7 backend: the worker's single model is Turbo.
  const d = w?.download;
  const turboDl = d && (!d.model_id || modelKeyOf(d.model_id) === "turbo") ? d : null;
  return [
    make("turbo", { installed: w?.model_present !== false, download: turboDl, size_bytes: w?.suggested?.size_bytes }),
  ];
}

export function useWorkerModels(): ModelView[] {
  const h = useStore((s) => s.health);
  const workers = useStore((s) => s.workers);
  const ref = useRef<{ h: Health | null; w: WorkerInfo[] | null; v: ModelView[] } | null>(null);
  if (!ref.current || ref.current.h !== h || ref.current.w !== workers) ref.current = { h, w: workers, v: workerModels(h, workers) };
  return ref.current.v;
}

export const isInstalled = (list: ModelView[], k: ModelKey) => !!list.find((m) => m.key === k)?.installed;
/** P11: the worker lists this model (Turbo always; Cohere only on a worker that offers it). */
export const isOffered = (list: ModelView[], k: ModelKey) => !!list.find((m) => m.key === k)?.offered;

/** History's Model column: the label, or the stored name for an old row of a retired model ("large-v3"). */
export const jobModelLabel = (j: Pick<Job, "model">): string | null => {
  const k = modelKeyOf(j.model);
  return k ? MODELS[k].label : j.model ?? null;
};

/** #68: Arabic only (Turbo · Arabic dialects). */
export const isArabicOnly = (k: ModelKey | null | undefined): boolean => !!k && MODELS[k].languages?.length === 1 && MODELS[k].languages![0] === "ar";

/**
 * #68 (owner, 8 Nov): Turbo · Arabic dialects can run a job on `w` — the worker (never Mac, never cloud) lists the row
 * and it is downloaded. Everything else hides it from the per-job picker and from Compare.
 */
export const turboArJobUsable = (w: WorkerInfo | null | undefined): boolean => turboArUsable(w);

/** P11 (#57e): one entry of Compare's `Compare with` picker; `why` = the reason it is greyed out. */
export interface CompareChoice {
  key: ModelKey;
  why: string | null;
}

/**
 * P11 (#57e): every model the recording can be compared with — Turbo / Cohere (offered, except A; greyed when not
 * downloaded) plus Turbo · Arabic dialects for an Arabic recording.
 */
export function compareChoices(
  a: ModelKey,
  models: ModelView[],
  job: Pick<Job, "language"> & Partial<Pick<Job, "language_req" | "task">>,
  /** #68: the job's worker can run Turbo · Arabic dialects (`turboArJobUsable`). */
  turboAr = false,
): CompareChoice[] {
  // #68: offered (never greyed) only for an Arabic recording that was not a translation; the backend 409s the rest.
  const ar = turboAr && a !== TURBO_AR && turboArComparable(job);
  const arChoice: CompareChoice[] = ar ? [{ key: TURBO_AR, why: null }] : [];
  return [...(["turbo", COHERE] as ModelKey[]).filter((k) => k !== a && isOffered(models, k)).map((k) => ({ key: k, why: isInstalled(models, k) ? null : "not downloaded" })), ...arChoice];
}

/** Default pick (owner, 28 Dec): Cohere when installed (never offered when A is Cohere), else Turbo. */
export function defaultCompare(choices: CompareChoice[]): ModelKey {
  if (choices.some((c) => c.key === COHERE && !c.why)) return COHERE;
  return choices.some((c) => c.key === "turbo") ? "turbo" : (choices.find((c) => !c.why) ?? choices[0])?.key ?? "turbo";
}

/**
 * The worker that owns the models: the native "This Mac" on the Mac (builtin first, then the default native
 * worker), else a worker that manages its own models (the CUDA worker under 31a). The Mac keeps precedence.
 * A disabled row is never a target: on Linux the builtin "This Mac" row still exists (and comes first in
 * `/api/workers`) but is switched off, so it would point downloads at a worker that isn't there.
 */
export function modelWorker(list: WorkerInfo[] | null | undefined): WorkerInfo | null {
  // P6: a cloud worker has no model files: it never owns the Models list.
  const on = (list ?? []).filter((w) => w.enabled && w.available !== false && w.kind !== "cloud");
  return (
    on.find((w) => w.builtin && w.kind === "native") ??
    on.find((w) => w.is_default && w.kind === "native") ??
    on.find((w) => w.is_default && !!w.models_capable) ??
    on.find((w) => !!w.models_capable) ??
    null
  );
}

/**
 * 31d: the DEFAULT worker when it manages models without being the native MLX worker — i.e. the CUDA worker
 * (`/download` lives there, health reports its per-model state). Native workers also report `models_capable`,
 * so `kind` keeps the Mac and a remote Mac worker on the Mac banner.
 */
export function managedWorker(w: WorkerInfo | null | undefined): WorkerInfo | null {
  return w && w.enabled && !!w.models_capable && w.kind !== "native" ? w : null;
}

/** The default worker's model manager, when the default one is (a plain OpenAI-compatible server is not). */
export function managedDefault(list: WorkerInfo[] | null | undefined): WorkerInfo | null {
  return managedWorker(list?.find((w) => w.is_default));
}

/**
 * Where a download goes: the default worker when it can take one (native, or the CUDA worker), else the model
 * owner from `modelWorker`. Disabled rows are skipped in both steps.
 */
export function downloadWorker(list: WorkerInfo[] | null | undefined): WorkerInfo | null {
  const def = list?.find((w) => w.is_default && w.enabled && w.available !== false) ?? null;
  return def && (def.kind === "native" || !!def.models_capable) ? def : modelWorker(list);
}

/** A native worker is the only thing the change-11 (Mac) banner describes. */
export const hasNative = (list: WorkerInfo[] | null | undefined) => (list ?? []).some((w) => w.enabled && w.kind === "native");

/**
 * The worker rows the console shows. On Linux there is no native MLX worker, so the builtin "This Mac" row
 * still arrives in `/api/workers` (first) but is Mac-only noise. Change 32a: the System count chip and the
 * Workers card both filter through here, so the number can never disagree with the list.
 */
export function shownWorkers(list: WorkerInfo[] | null | undefined, linux: boolean): WorkerInfo[] {
  // BUG-12: the backend's own `available: false` (reason `not_this_platform`) wins, also before the host helper
  // has said which platform this is.
  return (list ?? []).filter((w) => appliesHere(w) && !(linux && w.builtin && w.kind === "native"));
}

/** BUG-12: a worker that can run on this host (`available` is optional: an older backend omits it). */
export const appliesHere = (w: Pick<WorkerInfo, "available">) => w.available !== false;


/** Fresh Mac: the native worker environment isn't installed. */
export function setupMissing(h: Health | null): boolean {
  return !!h && (h.worker.setup === "missing" || h.error === "worker_not_setup");
}

/** Where models are saved: LM Studio's folder when present, else the app's own folder. */
export function modelsFolder(h: Health | null): { lmstudio: boolean; path: string } {
  const w = h?.worker;
  const lms = w?.lmstudio ?? true;
  const path = w?.models_dir || (lms ? "~/.lmstudio/models/mlx-community/" : "~/Library/Application Support/Whisper ASR/models");
  return { lmstudio: lms, path };
}

/** Seconds left from the byte rate between health ticks (one tracker per download). */
export function useRateLeft(d: DownloadState | null | undefined, total: number): number | null {
  const hist = useRef<{ t: number; b: number }[]>([]);
  if (!d || d.status !== "running") {
    hist.current = [];
    return null;
  }
  const h = hist.current;
  if (!h.length || h[h.length - 1].b !== d.bytes) h.push({ t: Date.now(), b: d.bytes });
  if (h.length > 6) h.shift();
  if (h.length < 2) return null;
  const rate = (h[h.length - 1].b - h[0].b) / ((h[h.length - 1].t - h[0].t) / 1000);
  return rate > 0 ? (total - d.bytes) / rate : null;
}

// ---- measured live delay per model (client-side; Health.worker.models[].live_delay_sec wins when present)
const delayKey = (m: string) => `liveDelay:${modelKeyOf(m) ?? m}`;
export function saveLiveDelay(model: string, sec: number) {
  try {
    localStorage.setItem(delayKey(model), String(Math.round(sec * 10) / 10));
  } catch {
    /* private mode */
  }
}
export function readLiveDelay(model: ModelKey, fromServer?: number | null): number | null {
  if (fromServer != null) return fromServer;
  try {
    const v = Number(localStorage.getItem(delayKey(model)));
    return Number.isFinite(v) && v > 0 ? v : null;
  } catch {
    return null;
  }
}
