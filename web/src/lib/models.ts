/**
 * P3.7 (change 26): the two local models (Turbo, Large-v3), derived from Health.
 * Health.worker.models is the planned backend field; older backends only report the one model
 * (model_present / download), so Turbo is derived from that and Large-v3 shows as not downloaded.
 */
import { useRef } from "react";
import { useStore } from "../api/store";
import type { DownloadState, Health, ModelKey, WorkerModel } from "../api/types";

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

export interface ModelView extends WorkerModel {
  meta: ModelMeta;
  downloading: boolean;
  pct: number;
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
      download: d,
      live_delay_sec: m.live_delay_sec ?? null,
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
