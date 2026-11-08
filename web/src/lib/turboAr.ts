/**
 * #68 (approved 7 Nov): "Whisper Turbo · Arabic dialects" (oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2), served
 * by the CUDA worker only, for Home Assistant's Arabic listeners only for now. Pure helpers: which worker offers it, the
 * Models row's state from the worker's `download` (phase, code, elapsed_s) + its `models[]` row (present, convertible),
 * and the listener sentences. A worker that never lists the row (a native Mac, a plain server, an older CUDA worker)
 * makes every helper here answer "not offered", so nothing about it is shown there.
 * Contract: docs/API-CONTRACT.md "Arabic-dialect Whisper Turbo and fixed listener languages (#68 S2/S3)".
 */
import type { DownloadState, Health, WorkerInfo, WorkerModelRow, WyListener, WyRecentStt } from "../api/types";

/** The listener / app key (`model: "turbo-ar"`). */
export const TURBO_AR = "turbo-ar";
/** The CUDA worker's own id (downloads, convert, unload, remove, `/api/workers` → `models[].id`). */
export const TURBO_AR_ID = "large-v3-turbo-ar";
export const TURBO_AR_REPO = "oddadmix/whisper-large-v3-turbo-arabic-dialectal-v2";
/** Full name (engine card, table, notes) and short name (Models row, Last requests, hints). */
export const TURBO_AR_NAME = "Whisper Turbo · Arabic dialects";
export const TURBO_AR_SHORT = "Turbo · Arabic dialects";
/** The Models row's display id (same pattern as `whisper-large-v3-turbo`). */
export const TURBO_AR_ROW_NAME = "whisper-large-v3-turbo-ar";
/** On disk after the conversion (and on the card); the fp32 download is twice that and is deleted after converting. */
export const TURBO_AR_SIZE = 1_617_884_929;
export const TURBO_AR_DOWNLOAD = 3_235_581_408;
export const TURBO_AR_SPEED = "spoken dialects · ~25× realtime";
export const TURBO_AR_ABOUT = "Turbo fine-tuned on 13 Arabic dialects incl. Sudanese · no word list · oddadmix · Apache-2.0";

/** `turbo-ar`, the worker id or the repo id (the API accepts all three). */
export const isTurboAr = (m: string | null | undefined): boolean => {
  const v = (m ?? "").toLowerCase();
  return v === TURBO_AR || v === TURBO_AR_ID || v === TURBO_AR_REPO;
};

/**
 * The worker's Turbo · Arabic dialects row, only on a model-managing worker that is not the native Mac worker and
 * lists it (downloaded or not). Everything else: null (the row, the card and the strips stay hidden).
 */
export function turboArRow(w: WorkerInfo | null | undefined): WorkerModelRow | null {
  if (!w || w.kind === "native" || w.kind === "cloud" || !w.models_capable) return null;
  return w.models?.find((r) => r.id === TURBO_AR_ID) ?? null;
}

/** The worker a listener runs on: its own `worker_id`, else the default worker. */
export function listenerWorker(workers: WorkerInfo[] | null | undefined, id: string | null | undefined): WorkerInfo | null {
  const ws = workers ?? [];
  return (id ? ws.find((w) => w.id === id) : ws.find((w) => w.is_default)) ?? null;
}

/**
 * This model's download on `w`, freshest first: the health tick's `worker.download` when `w` is the default worker
 * (it refreshes every second after an action), else the worker row's own `download` from its last probe.
 */
export function turboArDownload(w: WorkerInfo | null | undefined, h?: Health | null): DownloadState | null {
  const mine = (d: DownloadState | null | undefined) => (d && d.model_id === TURBO_AR_ID && d.status !== "idle" ? d : null);
  const fromHealth = w?.is_default ? mine(h?.worker?.download) : null;
  return fromHealth ?? mine(w?.download);
}

export type TurboArState =
  | { kind: "absent"; again: boolean }
  | { kind: "downloading"; bytes: number; total: number; pct: number }
  | { kind: "verifying" }
  | { kind: "converting"; elapsed: number | null }
  | { kind: "ready"; loaded: boolean }
  /** A verified download is kept and only needs converting (cancelled while converting): Retry conversion, no red box. */
  | { kind: "convertible" }
  /** `lost`: the conversion failed and no verified download is kept, so only a new download can help. */
  | { kind: "download_failed"; error: string; lost?: boolean }
  | { kind: "conversion_failed"; error: string }
  | { kind: "checksum_mismatch"; error: string };

/** 68a2: the row's state, from the worker's `download` and its `models[]` row. */
export function turboArState(row: WorkerModelRow | null, d: DownloadState | null): TurboArState {
  if (d?.status === "running") {
    if (d.phase === "converting") return { kind: "converting", elapsed: d.elapsed_s ?? null };
    if (d.phase === "verifying") return { kind: "verifying" };
    const total = d.total || TURBO_AR_DOWNLOAD;
    return { kind: "downloading", bytes: d.bytes, total, pct: total ? Math.min(100, Math.round((d.bytes / total) * 100)) : 0 };
  }
  // `done` reaches the health tick before the worker row's `present` (the rows refresh every ~8 s).
  if (row?.present || d?.status === "done") return { kind: "ready", loaded: !!row?.loaded };
  if (d?.status === "failed") {
    const error = d.error || "";
    if (d.code === "checksum_mismatch") return { kind: "checksum_mismatch", error };
    // Retry conversion only while the worker says a verified download is kept (else the convert route 409s no_source).
    if (row?.convertible && d.code !== "download_failed") return { kind: "conversion_failed", error };
    if (d.code === "conversion_failed") return { kind: "download_failed", error, lost: true };
    return { kind: "download_failed", error: error || "download failed" };
  }
  if (row?.convertible) return { kind: "convertible" };
  return { kind: "absent", again: d?.status === "cancelled" };
}

/** `0:24`, `1:07` — the conversion's elapsed time. */
export const fmtClock = (sec: number) => `${Math.floor(sec / 60)}:${String(Math.max(0, Math.floor(sec % 60))).padStart(2, "0")}`;

/** The worker's conversion error without its own prefix: `conversion failed: OOM` → `OOM`. */
export const convertReason = (e: string) => e.replace(/^conversion failed:\s*/i, "").trim();

/** A Home Assistant language hint in words (Last requests, 68c). */
export const hintLang = (c: string | null | undefined) => (c === "ar" ? "Arabic" : c === "en" ? "English" : c ? c.toUpperCase() : "");

/** 68c: the neutral line under Answered, only when Home Assistant's hint differs from the listener's language. */
export function languageHintLine(r: Pick<WyRecentStt, "language_hint" | "language_mismatch" | "outcome">, listenerLang: string): string | null {
  if (!r.language_mismatch || !r.language_hint || r.outcome !== "ok") return null;
  return `Home Assistant asked for ${hintLang(r.language_hint)} · answered in ${hintLang(listenerLang)}`;
}

/** A Turbo · Arabic dialects listener answered by Large-v3 while the model isn't downloaded (68b4 A). */
export const onArFallback = (l: Pick<WyListener, "type" | "model" | "engine_state">) =>
  l.type === "stt" && isTurboAr(l.model) && l.engine_state?.reason === "not_downloaded" && l.engine_state.fallback_ready !== false;
