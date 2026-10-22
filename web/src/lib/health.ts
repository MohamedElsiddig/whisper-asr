import type { Health } from "../api/types";
import { modelState } from "./modelState";

export interface HealthView {
  tone: "ok" | "warn" | "bad" | "neutral";
  label: string;
  /** Shorter label for the status tile (defaults to label). */
  tile?: string;
  hint: string | null; // e.g. "run: make up"
  detail: string; // KPI sub line
}

export function healthView(h: Health | null, error: string | null): HealthView {
  if (!h) {
    if (error) return { tone: "bad", label: "Unreachable", hint: null, detail: "the app API did not answer" };
    return { tone: "neutral", label: "Connecting…", hint: null, detail: "checking health" };
  }
  const model = h.worker.model_loaded ? "model loaded" : "model unloaded · idle";
  // Distinct messages for each worker error (contract: Health.error).
  if (h.error === "worker_auth")
    return { tone: "bad", label: "Worker auth failed", hint: "check WORKER_TOKEN in .env", detail: "the worker rejected the app's token · jobs wait" };
  if (h.worker.setup === "missing" || h.error === "worker_not_setup")
    return { tone: "warn", label: "Setup needed", hint: null, detail: "worker not set up on this Mac" };
  const ms = modelState(h);
  if (ms.kind === "downloading")
    return { tone: "warn", label: `Downloading model · ${ms.pct}%`, tile: "Downloading", hint: null, detail: `${ms.pct}% · model download` };
  if (ms.kind === "missing")
    return { tone: "warn", label: "Model missing", hint: null, detail: "worker ok · model not downloaded" };
  if (h.error === "worker_offline")
    return { tone: "bad", label: "Worker offline", hint: "run: make up", detail: "worker offline · jobs wait in the queue" };
  switch (h.status) {
    case "healthy":
      return { tone: "ok", label: "Healthy", hint: null, detail: `health ok · ${model}` };
    case "degraded":
      return { tone: "warn", label: "Degraded", hint: null, detail: `degraded · ${model}` };
    case "worker_offline":
    default:
      return { tone: "bad", label: "Worker offline", hint: "run: make up", detail: "worker offline · jobs wait in the queue" };
  }
}
