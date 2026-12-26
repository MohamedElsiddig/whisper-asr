/**
 * P3.7 (change 26): the two local models (Turbo, Large-v3), derived from Health.
 * Health.worker.models is the planned backend field; older backends only report the one model
 * (model_present / download), so Turbo is derived from that and Large-v3 shows as not downloaded.
 */
import { useRef } from "react";
import { useStore } from "../api/store";
import type { DownloadState, Health, Job, Lang, ModelKey, Settings, WorkerInfo, WorkerModel, WorkerModelRow } from "../api/types";
import { fmtBytes } from "./format";
import { TURBO_AR, TURBO_AR_NAME, TURBO_AR_REPO, TURBO_AR_ROW_NAME, TURBO_AR_SHORT, TURBO_AR_SIZE, TURBO_AR_SPEED, turboArComparable, turboArUsable } from "./turboAr";

export interface ModelMeta {
  key: ModelKey;
  label: string; // "Turbo"
  name: string; // "whisper-large-v3-turbo"
  repo: string; // download id
  size: number; // bytes (fallback when Health doesn't say)
  speed: string;
  /** Job meta / pill text: "turbo", "large-v3" */
  short: string;
  /** P11: the languages it transcribes (null = every language). Parakeet v2: English only. */
  languages: readonly string[] | null;
  /** P11: takes a word list / prompt (the Dictionary). Parakeet v2 can't. */
  promptable: boolean;
  /** P11 (#57a): the credit line under the speed (Parakeet's CC-BY-4.0 asks for attribution). */
  licence?: string;
  /** #68: false = refuses `task: translate` (Turbo · Arabic dialects). Absent = it can. */
  translates?: boolean;
}

export const PARAKEET: ModelKey = "parakeet-v2";
/** The CUDA worker's own id for Parakeet (downloads, unload, remove, `/api/workers` → `models[].id`). */
export const PARAKEET_ID = "parakeet-tdt-0.6b-v2";
/** #93: Cohere Transcribe 2 (per job, Final and Live when the worker lists it); the CUDA worker's id. */
export const COHERE: ModelKey = "cohere";
export const COHERE_ID = "cohere-transcribe-2";

export const MODELS: Record<ModelKey, ModelMeta> = {
  turbo: { key: "turbo", label: "Turbo", name: "whisper-large-v3-turbo", repo: "mlx-community/whisper-large-v3-turbo", size: 1_610_000_000, speed: "fast · ~35–45× realtime", short: "turbo", languages: null, promptable: true },
  "large-v3": { key: "large-v3", label: "Large-v3", name: "whisper-large-v3", repo: "mlx-community/whisper-large-v3-mlx", size: 3_090_000_000, speed: "more accurate, slower · ~10–15×", short: "large-v3", languages: null, promptable: true },
  "parakeet-v2": { key: "parakeet-v2", label: "Parakeet v2", name: PARAKEET_ID, repo: PARAKEET_ID, size: 2_500_000_000, speed: "fastest · English recordings", short: "parakeet-v2", languages: ["en"], promptable: false, licence: "NVIDIA Parakeet TDT 0.6B v2 · CC-BY-4.0" },
  // #68 (owner, 8 Nov): per job and in Compare only — never in ALL_MODEL_KEYS, so the Final / Live radios, the Live
  // switch and the Models rows (TurboArRow draws its own) never list it. Arabic only, no word list, no translate.
  "turbo-ar": { key: "turbo-ar", label: TURBO_AR_NAME, name: TURBO_AR_ROW_NAME, repo: TURBO_AR_REPO, size: TURBO_AR_SIZE, speed: TURBO_AR_SPEED, short: TURBO_AR_SHORT, languages: ["ar"], promptable: false, translates: false, licence: "oddadmix · Apache-2.0" },
  // #93: not in ALL_MODEL_KEYS (it shows only when the worker lists it); the Final / Live radios and the Live switch add it.
  cohere: { key: "cohere", label: "Cohere Transcribe 2", name: COHERE_ID, repo: COHERE_ID, size: 2_300_000_000, speed: "recordings · ~60× realtime", short: "cohere", languages: null, promptable: false, translates: false, licence: "Cohere · Apache-2.0" },
};
/** #68: the console key of Whisper Turbo · Arabic dialects. */
export const TURBO_AR_KEY: ModelKey = TURBO_AR;
/** The two Whisper models (every language). The Mac banner, the missing-model banner and `otherModel` use only these. */
export const MODEL_KEYS: ModelKey[] = ["turbo", "large-v3"];
/** P11: every speech model the console knows, in row order (Parakeet only shows when the worker offers it). */
export const ALL_MODEL_KEYS: ModelKey[] = ["turbo", "large-v3", "parakeet-v2"];
/** P11: the fallback Whisper model for a recording that asked for Parakeet and isn't English. */
export const FALLBACK_KEYS = ["large-v3", "turbo", "cohere"] as const;
export type FallbackKey = (typeof FALLBACK_KEYS)[number];
export const otherModel = (k: ModelKey): ModelKey => (k === "turbo" || k === TURBO_AR ? "large-v3" : "turbo");

export const isEnglishOnly = (k: ModelKey | null | undefined): boolean => !!k && MODELS[k].languages?.length === 1 && MODELS[k].languages![0] === "en";
export const isWhisper = (k: ModelKey | null | undefined): boolean => k === "turbo" || k === "large-v3";

/** "large-v3-turbo", "whisper-large-v3-turbo", "mlx-community/whisper-large-v3-mlx", "large-v3", "parakeet-tdt-0.6b-v2" → key. */
export function modelKeyOf(s: string | null | undefined): ModelKey | null {
  if (!s) return null;
  const v = s.toLowerCase();
  // #68: the Arabic-dialect Turbo (`turbo-ar`, `large-v3-turbo-ar`, the repo id) is its own key, never Turbo.
  if (v === "turbo-ar" || v.endsWith("turbo-ar") || v.includes("arabic-dialectal")) return "turbo-ar";
  if (v.includes("parakeet")) return "parakeet-v2";
  if (v.includes("cohere")) return "cohere";
  if (v.includes("turbo")) return "turbo";
  if (v.includes("large-v3")) return "large-v3";
  return null;
}

/** P11 (#57b/#57d): the model a non-English recording that asked for Parakeet runs on. */
export const fallbackOf = (settings: Settings | null | undefined): FallbackKey => {
  const v = settings?.parakeet_fallback_model;
  return v === "turbo" || v === "cohere" ? v : "large-v3";
};

/** P11 (#57f): Parakeet runs live only when the language is English; anything else puts Live on Turbo. */
export const liveModelFor = (model: ModelKey, language: Lang | string | null | undefined): ModelKey =>
  isEnglishOnly(model) && language !== "en" ? "turbo" : model;

/** Model size in the app's format: 1.6 GB / 3.1 GB (owner decision 31a: one decimal, not 1.61/3.09). */
export const modelGb = (b: number) => (b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : fmtBytes(b));

export interface ModelView extends WorkerModel {
  meta: ModelMeta;
  downloading: boolean;
  pct: number;
  /** Resident on the GPU right now (only the CUDA worker reports it per model). */
  loaded: boolean;
  /**
   * P11: the model worker can run this model at all. Always true for Whisper; Parakeet only when the worker lists
   * it (health `models[]` key `parakeet-v2`, or the model worker's own `/api/workers` row). False = "update the worker".
   */
  offered: boolean;
  /** P11 (#57a / owner Q3): where Parakeet runs, read-only (`auto` = commands on the processor, recordings on the card). */
  provider?: "cuda" | "cpu" | "auto" | "mlx" | null;
  cpu_max_audio_s?: number | null;
}

/** The model worker's own Parakeet row (`/api/workers` → `models[]`), when it lists one. */
function parakeetRow(owner: WorkerInfo | null | undefined): WorkerModelRow | null {
  return owner?.models?.find((r) => r.engine === "parakeet" || modelKeyOf(r.id) === PARAKEET) ?? null;
}

/**
 * P11: does a Parakeet row belong in the list? Mirrors the backend's `models.supports`: a model-managing worker that
 * lists the row → listed; one that doesn't → missing ("update the worker"). P11 S1b: the native (MLX) Mac worker
 * runs Parakeet only once `make setup-parakeet` and the LM Studio weights are both there, and then it lists the row
 * → listed; without it the row is hidden (owner: no row without the add-on), never "update the worker".
 */
export function parakeetHome(owner: WorkerInfo | null | undefined): "none" | "missing" | "listed" {
  if (!owner || !owner.models_capable) return "none";
  if (owner.kind === "native") return parakeetRow(owner)?.present ? "listed" : "none"; // native: only an installed row (no Download path)
  return parakeetRow(owner) ? "listed" : "missing";
}

/**
 * The Whisper models with installed/download state, plus Parakeet when `workers` names a model worker that can
 * run it (P11). `workers` is optional so older callers keep the two Whisper rows.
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
  const home = parakeetHome(owner);
  /** P11: the Parakeet row from health (`parakeet-v2`, when the app lists it) or the model worker's own row. */
  const parakeet = (): ModelView[] => {
    const fromHealth = list?.find((x) => x.key === PARAKEET);
    const row = parakeetRow(owner);
    if (!fromHealth && home === "none") return [];
    const dl = w?.download && modelKeyOf(w.download.model_id) === PARAKEET && w.download.status !== "idle" ? w.download : null;
    const base: Partial<WorkerModel> = fromHealth ?? {
      model_id: row?.id ?? PARAKEET_ID,
      size_bytes: row?.size_bytes ?? undefined,
      installed: !!row?.present,
      loaded: !!row?.loaded,
      download: dl,
      ...(row?.disk_mb !== undefined ? { disk_mb: row.disk_mb } : {}),
      ...(row?.can_remove !== undefined ? { can_remove: row.can_remove } : {}),
      ...(row?.remove_reason !== undefined ? { remove_reason: row.remove_reason } : {}),
      ...(row?.remove_blocked_reason !== undefined ? { remove_blocked_reason: row.remove_blocked_reason } : {}),
    };
    const v = make(PARAKEET, { ...base, download: base.download ?? dl }, !!fromHealth || home === "listed");
    return [{ ...v, provider: row?.provider ?? null, cpu_max_audio_s: row?.cpu_max_audio_s ?? null }];
  };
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
      ...parakeet(),
      ...cohere(),
    ];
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
  const workers = useStore((s) => s.workers);
  const ref = useRef<{ h: Health | null; w: WorkerInfo[] | null; v: ModelView[] } | null>(null);
  if (!ref.current || ref.current.h !== h || ref.current.w !== workers) ref.current = { h, w: workers, v: workerModels(h, workers) };
  return ref.current.v;
}

export const isInstalled = (list: ModelView[], k: ModelKey) => !!list.find((m) => m.key === k)?.installed;
/** P11: the worker lists this model (Whisper always; Parakeet only on a worker that offers it). */
export const isOffered = (list: ModelView[], k: ModelKey) => !!list.find((m) => m.key === k)?.offered;

/** Lang code → the word the notes use ("Arabic", "English"; anything else upper-cased). */
export function langName(code: string | null | undefined): string | null {
  if (!code) return null;
  if (code === "ar") return "Arabic";
  if (code === "en") return "English";
  return code.toUpperCase();
}

/**
 * P11 (#57b + owner Q2): the job page's one neutral line when a Parakeet job ran (partly) on Whisper.
 * `Asked for Parakeet v2 · Arabic detected · transcribed with Large-v3` /
 * `Asked for Parakeet v2 · 2 of 3 parts English · the rest transcribed with Large-v3`. null = no strip.
 */
export function fallbackNote(j: Pick<Job, "model" | "model_requested" | "fallback_reason" | "model_parts" | "language" | "language_source">): { asked: string; why: string; ran: string } | null {
  const asked = modelKeyOf(j.model_requested);
  if (!asked || !isEnglishOnly(asked) || !j.fallback_reason) return null;
  const parts = j.model_parts ?? [];
  const pk = parts.filter((p) => modelKeyOf(p.model) === asked);
  const other = parts.find((p) => modelKeyOf(p.model) !== asked);
  const ranKey = modelKeyOf(other?.model) ?? (modelKeyOf(j.model) !== asked ? modelKeyOf(j.model) : null);
  const ranLabel = ranKey ? MODELS[ranKey].label : "Whisper";
  const label = MODELS[asked].label;
  const pkChunks = pk.reduce((n, p) => n + (p.chunks || 0), 0);
  const total = parts.reduce((n, p) => n + (p.chunks || 0), 0);
  if (pkChunks > 0 && total > pkChunks) {
    return { asked: `Asked for ${label}`, why: `${pkChunks} of ${total} parts English`, ran: `the rest transcribed with ${ranLabel}` };
  }
  const lang = langName(j.language);
  const why =
    j.fallback_reason === "not_english"
      ? lang && j.language !== "en"
        ? `${lang} ${j.language_source === "chosen" ? "chosen" : "detected"}`
        : "not clearly English"
      : j.fallback_reason === "timeout"
        ? `${label} took too long`
        : `${label} isn't available on this worker`;
  return { asked: `Asked for ${label}`, why, ran: `transcribed with ${ranLabel}` };
}

/** P11 (#57i + owner Q2): History's Model column — `Parakeet v2 + Large-v3` for a mixed job. */
export function jobModelLabel(j: Pick<Job, "model" | "model_parts">): string | null {
  const parts = (j.model_parts ?? []).map((p) => modelKeyOf(p.model)).filter((k): k is ModelKey => !!k);
  const uniq = [...new Set(parts)];
  if (uniq.length > 1) {
    const order = uniq.sort((a, b) => (isEnglishOnly(a) ? -1 : isEnglishOnly(b) ? 1 : 0));
    return order.map((k) => MODELS[k].label).join(" + ");
  }
  const k = modelKeyOf(j.model);
  return k ? MODELS[k].label : null;
}

/** P11 (#57i): `fallback from Parakeet v2` under the model when NO audio ran on Parakeet. */
export function fallbackFrom(j: Pick<Job, "model_requested" | "fallback_reason" | "model_parts">): string | null {
  const asked = modelKeyOf(j.model_requested);
  if (!asked || !isEnglishOnly(asked) || !j.fallback_reason) return null;
  if ((j.model_parts ?? []).some((p) => modelKeyOf(p.model) === asked && p.chunks > 0)) return null;
  return `fallback from ${MODELS[asked].label}`;
}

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
 * P11 (#57e): every model the recording can be compared with — the offered models except A, each greyed with the
 * reason: not downloaded, or English only on a recording that isn't known to be English (the backend 409s it).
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
  return [...[...ALL_MODEL_KEYS, COHERE].filter((k) => k !== a && isOffered(models, k)).map((k) => {
    if (isEnglishOnly(k) && job.language !== "en") {
      const lang = langName(job.language);
      return { key: k, why: lang ? `English only — this recording is ${lang}` : "English only — this recording's language isn't known" };
    }
    if (!isInstalled(models, k)) return { key: k, why: "not downloaded" };
    return { key: k, why: null };
  }), ...arChoice];
}

/** #57e default pick: Parakeet for an English job when it can run, else the other Whisper model. */
export function defaultCompare(a: ModelKey, choices: CompareChoice[]): ModelKey {
  const ok = choices.filter((c) => !c.why);
  return ok.find((c) => isEnglishOnly(c.key))?.key ?? (choices.some((c) => c.key === otherModel(a)) ? otherModel(a) : ok[0]?.key ?? choices[0]?.key ?? otherModel(a));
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
    const other = models.find((x) => x.key !== k && x.installed && isWhisper(x.key));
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
