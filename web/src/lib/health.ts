import type { Health } from "../api/types";
import { modelState } from "./modelState";
import { isLinux, type HostPlatform } from "./platform";

/** Memory numbers for the KPI tile and the System worker card. */
export interface MemoryView {
  /** null = the worker reports no memory (plain OpenAI-compatible server, or an older backend). */
  kind: "vram" | "unified" | null;
  used: number | null;
  total: number | null;
  /** Used share of total, for the bar; 0 when unknown. */
  pct: number;
}

/**
 * `Health.worker.mem_kind` decides what the numbers mean: real VRAM on the CUDA worker, unified
 * (MLX) memory on the Mac. Older Mac backends do not send `mem_kind`, so a Mac that reports a
 * total stays "unified"; a worker that reports no capacity stays unknown rather than inventing a
 * figure. Never formats bytes: callers use `fmtGB` so both screens read the same.
 */
export function memoryView(w: Health["worker"] | undefined, platform: HostPlatform = "unknown"): MemoryView {
  const used = w?.active_mem_bytes ?? null;
  const total = w?.total_mem_bytes ?? null;
  const kind = w?.mem_kind ?? (!isLinux(platform) && total ? "unified" : null);
  if (!kind || !total) return { kind: null, used, total, pct: 0 };
  return { kind, used, total, pct: Math.min(100, ((used ?? 0) / total) * 100) };
}

export interface HealthView {
  tone: "ok" | "warn" | "bad" | "neutral";
  label: string;
  /** Shorter label for the status tile (defaults to label). */
  tile?: string;
  hint: string | null; // e.g. "run: make up"
  detail: string; // KPI sub line
}

export function healthView(h: Health | null, error: string | null, platform: HostPlatform = "darwin"): HealthView {
  const linux = platform === "linux";
  const noun = linux ? "this machine" : "this Mac";
  const offlineHint = linux ? "start the GPU worker" : "run: make up";
  if (!h) {
    if (error) return { tone: "bad", label: "Unreachable", hint: null, detail: "the app API did not answer" };
    return { tone: "neutral", label: "Connecting…", hint: null, detail: "checking health" };
  }
  const model = h.worker.model_loaded ? "model loaded" : "model unloaded · idle";
  // On Linux the "model" lives in the worker container; there is no local unload state to report.
  const modelLine = linux ? "worker ok" : model;
  // Distinct messages for each worker error (contract: Health.error).
  if (h.error === "worker_auth")
    return { tone: "bad", label: "Worker auth failed", hint: "check WORKER_TOKEN in .env", detail: "the worker rejected the app's token · jobs wait" };
  if (h.worker.setup === "missing" || h.error === "worker_not_setup")
    return { tone: "warn", label: "Setup needed", hint: null, detail: `worker not set up on ${noun}` };
  const ms = modelState(h);
  if (ms.kind === "downloading")
    return { tone: "warn", label: `Downloading model · ${ms.pct}%`, tile: "Downloading", hint: null, detail: `${ms.pct}% · model download` };
  if (ms.kind === "missing" && !linux)
    return { tone: "warn", label: "Model missing", hint: null, detail: "worker ok · model not downloaded" };
  if (h.error === "worker_offline")
    return { tone: "bad", label: "Worker offline", hint: offlineHint, detail: "worker offline · jobs wait in the queue" };
  switch (h.status) {
    case "healthy":
      return { tone: "ok", label: "Healthy", hint: null, detail: `health ok · ${modelLine}` };
    case "degraded":
      return { tone: "warn", label: "Degraded", hint: null, detail: `degraded · ${modelLine}` };
    case "worker_offline":
    default:
      return { tone: "bad", label: "Worker offline", hint: offlineHint, detail: "worker offline · jobs wait in the queue" };
  }
}
