/**
 * P3.7 (change 26): the two local models (Turbo, Large-v3), derived from Health.
 * Health.worker.models is the planned backend field; older backends only report the one model
 * (model_present / download), so Turbo is derived from that and Large-v3 shows as not downloaded.
 */
import { useRef } from "react";
import { useStore } from "../api/store";
import type { DownloadState, Health, ModelKey, Settings, WorkerInfo, WorkerModel } from "../api/types";
import { fmtBytes } from "./format";

export interface ModelMeta {
  key: ModelKey;
  label: string; // "Turbo"
  name: string; // "whisper-large-v3-turbo"
  repo: string; // download id
  size: number; // bytes (fallback when Health doesn't say)
  speed: string;
  /** Job meta / pill text: "turbo", "large-v3" */
  short: string;
}

export const MODELS: Record<ModelKey, ModelMeta> = {
  turbo: { key: "turbo", label: "Turbo", name: "whisper-large-v3-turbo", repo: "mlx-community/whisper-large-v3-turbo", size: 1_610_000_000, speed: "fast · ~35–45× realtime", short: "turbo" },
  "large-v3": { key: "large-v3", label: "Large-v3", name: "whisper-large-v3", repo: "mlx-community/whisper-large-v3-mlx", size: 3_090_000_000, speed: "more accurate, slower · ~10–15×", short: "large-v3" },
};
export const MODEL_KEYS: ModelKey[] = ["turbo", "large-v3"];
export const otherModel = (k: ModelKey): ModelKey => (k === "turbo" ? "large-v3" : "turbo");

/** "large-v3-turbo", "whisper-large-v3-turbo", "mlx-community/whisper-large-v3-mlx", "large-v3" → key. */
export function modelKeyOf(s: string | null | undefined): ModelKey | null {
  if (!s) return null;
  const v = s.toLowerCase();
  if (v.includes("turbo")) return "turbo";
  if (v.includes("large-v3")) return "large-v3";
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
}

/** Both models with installed/download state. */
export function workerModels(h: Health | null): ModelView[] {
  const w = h?.worker;
  const list = w?.models;
  const make = (key: ModelKey, m: Partial<WorkerModel>): ModelView => {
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
    };
  };
  if (list?.length) {
    return MODEL_KEYS.map((k) => {
      const m = list.find((x) => x.key === k);
      return make(k, m ?? {});
    });
  }
  // Pre-P3.7 backend: the worker's single model is Turbo.
  const d = w?.download;
  const turboDl = d && (!d.model_id || modelKeyOf(d.model_id) === "turbo") ? d : null;
  return [
    make("turbo", { installed: w?.model_present !== false, download: turboDl, size_bytes: w?.suggested?.size_bytes }),
    make("large-v3", { installed: false, download: d && modelKeyOf(d.model_id) === "large-v3" ? d : null }),
  ];
}

export function useWorkerModels(): ModelView[] {
  const h = useStore((s) => s.health);
  const ref = useRef<{ h: Health | null; v: ModelView[] } | null>(null);
  if (!ref.current || ref.current.h !== h) ref.current = { h, v: workerModels(h) };
  return ref.current.v;
}

export const isInstalled = (list: ModelView[], k: ModelKey) => !!list.find((m) => m.key === k)?.installed;

/**
 * The worker that owns the models: the native "This Mac" on the Mac (builtin first, then the default native
 * worker), else a worker that manages its own models (the CUDA worker under 31a). The Mac keeps precedence.
 * A disabled row is never a target: on Linux the builtin "This Mac" row still exists (and comes first in
 * `/api/workers`) but is switched off, so it would point downloads at a worker that isn't there.
 */
export function modelWorker(list: WorkerInfo[] | null | undefined): WorkerInfo | null {
  const on = (list ?? []).filter((w) => w.enabled && w.available !== false);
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


/** 31d: the banner's state for the configured model a model-managing worker can't serve yet. */
export type ModelNeed =
  | { kind: "none" }
  | { kind: "missing"; model: ModelView; other: ModelView }
  | { kind: "downloading"; model: ModelView; other: ModelView; pct: number; bytes: number; total: number }
  | { kind: "failed"; model: ModelView; other: ModelView; error: string }
  | { kind: "cancelled"; model: ModelView; other: ModelView };

/**
 * 31d: on a worker that manages models (the CUDA worker), the model the app is configured to use (Final or Live)
 * that isn't installed — with the other model as the fallback that "keeps working". Large-v3 wins: it is the
 * optional model, so with nothing installed at all the older Mac banner keeps covering the setup case.
 */
export function missingModel(models: ModelView[], settings: Settings | null): ModelNeed {
  const wanted = MODEL_KEYS.filter((k) => settings?.final_model === k || settings?.live_model === k);
  const order = [...wanted].sort((a, b) => (a === "large-v3" ? -1 : b === "large-v3" ? 1 : 0));
  for (const k of order) {
    const m = models.find((x) => x.key === k);
    const other = models.find((x) => x.key !== k && x.installed);
    if (!m || m.installed || !other) continue;
    const d = m.download;
    const total = d?.total || m.size_bytes;
    if (d?.status === "running") {
      return { kind: "downloading", model: m, other, bytes: d.bytes, total, pct: total ? Math.min(100, Math.round((d.bytes / total) * 100)) : 0 };
    }
    if (d?.status === "failed") return { kind: "failed", model: m, other, error: d.error || "download failed" };
    if (d?.status === "cancelled") return { kind: "cancelled", model: m, other };
    return { kind: "missing", model: m, other };
  }
  return { kind: "none" };
}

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
