import { useRef } from "react";
import { useStore } from "../api/store";
import type { Health } from "../api/types";

export type ModelState =
  | { kind: "ok" }
  | { kind: "missing"; suggested: NonNullable<Health["worker"]["suggested"]> | null; error: string | null; cancelled: boolean }
  | { kind: "downloading"; bytes: number; total: number; pct: number };

/** Change 11: model presence + download progress of the default (native) worker, from Health. */
export function modelState(h: Health | null): ModelState {
  if (!h) return { kind: "ok" };
  const w = h.worker;
  if (w.setup === "missing" || h.error === "worker_not_setup") return { kind: "ok" }; // the setup banner covers it
  // P3.7: a download of another model (e.g. Large-v3 while Turbo is installed) isn't "the model is downloading".
  const dRaw = w.download;
  const own = (id?: string | null) => !id || id === w.model_id || id === w.suggested?.model_id;
  const d = dRaw && own(dRaw.model_id) ? dRaw : null;
  if (d?.status === "running") {
    const total = d.total || w.suggested?.size_bytes || 0;
    return { kind: "downloading", bytes: d.bytes, total, pct: total ? Math.min(100, Math.round((d.bytes / total) * 100)) : 0 };
  }
  if (w.model_present === false || h.error === "model_not_found")
    return { kind: "missing", suggested: w.suggested ?? null, error: d?.status === "failed" ? d.error ?? "download failed" : null, cancelled: d?.status === "cancelled" };
  return { kind: "ok" };
}

/** Seconds left for the running download, from the byte rate between health ticks. */
export function useDownloadLeft(): number | null {
  const s = modelState(useStore((x) => x.health));
  const hist = useRef<{ t: number; b: number }[]>([]);
  if (s.kind !== "downloading") {
    hist.current = [];
    return null;
  }
  const h = hist.current;
  if (!h.length || h[h.length - 1].b !== s.bytes) h.push({ t: Date.now(), b: s.bytes });
  if (h.length > 6) h.shift();
  if (h.length < 2) return null;
  const rate = (h[h.length - 1].b - h[0].b) / ((h[h.length - 1].t - h[0].t) / 1000);
  return rate > 0 ? (s.total - s.bytes) / rate : null;
}

/** "whisper-large-v3-turbo" from "mlx-community/whisper-large-v3-turbo" */
export const shortModelId = (id: string) => id.split("/").pop() || id;
