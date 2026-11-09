import type { Health, HostActionRef, HostInfo, Job, Settings, WorkerInfo } from "../api/types";
import { cloudState } from "./cloud";
import { fmtGB } from "./format";
import { missingModel, setupMissing, workerModels } from "./models";
import { modelState } from "./modelState";
import { isLinux, machineNoun, type HostPlatform } from "./platform";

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

// ===================== #71 · one status chip, one worker truth (71-3) =====================

/** The five chip tones (`.schip.<tone>`): ok Ready/Running/On · busy · warn Not set up/Model missing · bad · off. */
export type ChipTone = "ok" | "busy" | "warn" | "bad" | "off";

/** One state, said the same way on the Workers tile, the This machine card and the default worker's row. */
export interface StateView {
  tone: ChipTone;
  /** Capitalised word for the chip: "Ready", "Busy", "Not set up", "Offline", "Off", "Downloading 40 %"… */
  word: string;
  /** Quiet line under/after the chip ("model loaded", the running file, "App-only mode · …"). */
  sub?: string | null;
  /** What fixes it, when there is something to do ("Set up this Mac", "run: make up"). */
  fix?: string | null;
  /** Nothing is known yet: the caller shows a skeleton, not the word. */
  loading?: boolean;
}

export type HostView = "offline" | "detecting" | "busy" | "ready" | "stopped" | "missing" | "apponly" | "linux" | "error";

const RUNNING = (s: string | undefined) => s === "queued" || s === "running";

/** Which state the This machine card shows (pure, unit-tested). `act` is the action this tab is polling, if any. */
export function hostView(h: HostInfo, act: HostActionRef | null): HostView {
  if (!h.helper.online) return "offline";
  if (h.platform === "unknown") return "detecting";
  if ((act && RUNNING(act.status)) || (!act && RUNNING(h.action?.status)) || h.worker.state === "setting_up") return "busy";
  if (h.platform === "linux") return h.worker.state === "error" ? "error" : "linux";
  switch (h.worker.state) {
    case "ready":
      return "ready";
    case "stopped":
      return "stopped";
    case "error":
      return "error";
    default:
      return h.mode === "app-only" ? "apponly" : "missing";
  }
}

/** "macOS 27.2 · Apple M5 Max · 36 GB" / "Linux · RTX 4070 · 32 GB RAM" — what the host helper detected. */
export function systemLine(h: HostInfo): string {
  const mem = h.memory_bytes ? `${fmtGB(h.memory_bytes, 0)} GB${h.platform === "linux" ? " RAM" : ""}` : null;
  if (h.platform === "unknown" && !h.os) return "not detected yet";
  const os = h.os || (h.platform === "darwin" ? "macOS" : "Linux");
  const hw = h.platform === "linux" ? h.gpu?.name ?? h.chip : h.chip;
  return [os, hw, mem].filter(Boolean).join(" · ");
}

const cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) : s);

/** The default worker runs on this machine (the builtin MLX worker, the host's own worker, or the local CUDA one). */
function isLocal(def: WorkerInfo | null, host: HostInfo | null): boolean {
  if (!def) return true;
  if (def.kind === "cloud") return false;
  if (def.builtin || def.kind === "native") return true;
  if (host?.worker?.worker_id && def.id === host.worker.worker_id) return true;
  // The Linux GPU worker is an OpenAI-compatible container that manages its own models (P7).
  return host?.platform === "linux" && !!def.models_capable;
}

/**
 * The default worker's state in the System vocabulary. Priority (first match wins):
 *   0  !h → loading "Checking…"; a running host action on a local default → busy "Setting up…" / "Starting…" /
 *      "Stopping…" / "Removing…" (an action in progress outranks the "Not set up" it is fixing); Mac app-only with a
 *      local default → off "Off"
 *   1  Not set up (warn) — health setup missing / worker_not_setup (Mac), host view "missing" (local default), or
 *      Linux host.worker.state not_set_up without a ready default
 *   2  Auth failed (bad) · Offline (bad) — worker not online (sub "Host helper offline" when the helper is down too),
 *      status/error worker_offline, host stopped/error (local default), the default row offline
 * The host helper describes this machine only: a remote default (another machine's OpenAI-compatible worker) is
 * judged by health and its own row, never by this machine's host view.
 *   3  Busy — "Downloading N %", or "Busy" with the running file as sub
 *   4  Model missing (warn) — modelState on the Mac, missingModel on Linux (needs `settings`), or the row status
 *   5  Ready (ok) — sub "model loaded" / "model unloaded · loads on the next job"
 */
export function workerState(
  h: Health | null,
  host: HostInfo | null,
  workers: WorkerInfo[] | null,
  jobs: Job[] = [],
  settings: Settings | null = null,
): StateView {
  if (!h) return { tone: "off", word: "Checking…", loading: true };
  const platform: HostPlatform = host?.platform ?? "unknown";
  const linux = platform === "linux";
  const noun = machineNoun(platform);
  const def = workers?.find((w) => w.is_default) ?? null;
  const local = isLocal(def, host);
  const view = host ? hostView(host, null) : null;
  const offlineFix = linux ? "start the GPU worker" : "run: make up";

  if (view === "busy" && host && local) {
    const k = host.action && RUNNING(host.action.status) ? host.action.action : "setup";
    const word = k === "uninstall" ? "Removing…" : k === "stop" ? "Stopping…" : k === "setup" ? "Setting up…" : "Starting…";
    return { tone: "busy", word };
  }
  if (view === "apponly" && local) return { tone: "off", word: "Off", sub: `App-only mode · ${noun} isn't transcribing` };

  // 1 · Not set up
  const defReady = !!def && def.kind !== "cloud" && def.status === "ready";
  if ((!linux && setupMissing(h)) || (view === "missing" && local) || (linux && local && host?.worker.state === "not_set_up" && !defReady))
    return { tone: "warn", word: "Not set up", fix: linux ? "Set up this machine as a GPU worker" : `Set up ${noun}` };

  // 2 · Offline
  if (h.error === "worker_auth" || (def && def.kind !== "cloud" && def.status === "auth_failed"))
    return { tone: "bad", word: "Auth failed", fix: "check WORKER_TOKEN in .env" };
  const online = h.worker.online && h.status !== "worker_offline" && h.error !== "worker_offline";
  // #71-3: an unanswering worker is "Offline" (bad) in every place; a down helper is the reason, not another word.
  if (!online && view === "offline" && local) return { tone: "bad", word: "Offline", sub: "Host helper offline", fix: offlineFix };
  if (!online || ((view === "stopped" || view === "error") && local) || (def && def.kind !== "cloud" && def.status === "offline"))
    return { tone: "bad", word: "Offline", fix: local ? offlineFix : null };

  // 3 · Busy
  const ms = modelState(h);
  if (ms.kind === "downloading") return { tone: "busy", word: `Downloading ${ms.pct} %` };
  const need = linux && settings ? missingModel(workerModels(h, workers), settings) : null;
  if (need?.kind === "downloading") return { tone: "busy", word: `Downloading ${need.pct} %` };
  if (h.worker.busy || def?.status === "busy") {
    const run = jobs.find((j) => j.status === "running" && (!j.worker_id || !def || j.worker_id === def.id));
    return { tone: "busy", word: "Busy", sub: run?.filename ?? null };
  }

  // 4 · Model missing
  if ((!linux && ms.kind === "missing") || (need && need.kind !== "none") || def?.status === "model_missing")
    return { tone: "warn", word: "Model missing" };

  // 5 · Ready
  return { tone: "ok", word: "Ready", sub: h.worker.model_loaded ? "model loaded" : "model unloaded · loads on the next job" };
}

/**
 * A worker row that is not the default one (or any row when there is no health): its own status, in the same
 * capitalised words. Cloud rows keep their own vocabulary (#67), capitalised.
 */
export function rowState(w: WorkerInfo, jobs: Job[] = []): StateView {
  if (w.kind === "cloud") {
    switch (cloudState(w)) {
      case "ready":
        return { tone: "ok", word: "Ready" };
      case "untested":
        return { tone: "off", word: "Untested" };
      case "rate_limited":
        return { tone: "warn", word: "Rate limited" };
      case "auth_failed":
        return { tone: "bad", word: "Key rejected" };
      case "no_key":
        return { tone: "warn", word: "No key" };
      default:
        return { tone: "off", word: "Unreachable" };
    }
  }
  switch (w.status) {
    case "ready":
      return { tone: "ok", word: "Ready" };
    case "busy": {
      const run = jobs.find((j) => j.status === "running" && (!j.worker_id || j.worker_id === w.id));
      return { tone: "busy", word: "Busy", sub: run?.filename ?? null };
    }
    case "model_missing":
      return { tone: "warn", word: "Model missing" };
    case "auth_failed":
      return { tone: "bad", word: "Auth failed" };
    case "not_set_up":
      return { tone: "warn", word: "Not set up" };
    case "no_key":
      return { tone: "warn", word: "No key" };
    case "rate_limited":
      return { tone: "warn", word: "Rate limited" };
    default:
      return { tone: "bad", word: "Offline" };
  }
}

/**
 * The worker's Host line, joined from the parts that exist (an offline worker sends `device: ""` and
 * `total_mem_bytes: 0`, which used to print "this Mac · · 0 GB unified"):
 *   "This Mac · Apple M5 Max · 36 GB unified" · "This machine · RTX 4070 · 8 GB VRAM" · "gpu-laptop · cuda".
 * A default worker that is not on this machine is named instead of the machine noun.
 */
export function hostLine(w: Health["worker"] | null | undefined, host: HostInfo | null, platform: HostPlatform, def: WorkerInfo | null = null): string {
  const linux = platform === "linux";
  const first = isLocal(def, host) ? cap(machineNoun(platform)) : def!.name;
  const device = w?.gpu_name || w?.device || (isLocal(def, host) ? (linux ? host?.gpu?.name : host?.chip) : null) || null;
  const total = w?.total_mem_bytes ?? 0;
  let mem: string | null = null;
  if (total > 0) {
    const kind = memoryView(w ?? undefined, platform).kind;
    mem = `${fmtGB(total, 0)} GB${kind === "vram" ? " VRAM" : kind === "unified" ? " unified" : ""}`;
  }
  return [first, device, mem].filter((x) => x && String(x).trim()).join(" · ");
}
