/**
 * Change 44 (approved 44a–f): the Built-in panel of the Text model card, decided by the card's memory.
 *
 * The **worker owns the bands** (`off < 6.0 GB`, `swap 6.0–11.5 GB`, `room ≥ 11.5 GB`, 7B ≥ 16 GB, plus
 * `total − Whisper < 4.5 GB → off`) and publishes them in `GET /api/textmodel` → `builtin`. This module only
 * normalises that block and formats it; it never recomputes a band and never invents a number.
 *
 * Every GB here is the worker's own figure in MB (mebibytes), formatted with the app's `fmtGB` so the card,
 * the KPI tile and Workers & models can never disagree about the same card.
 */
import { fmtGB, fmtProgressBytes } from "./format";

export type BuiltinBand = "off" | "swap" | "room" | "unknown";
export type BuiltinMemKind = "vram" | "unified" | null;

/** `download` reuses the shape of the Whisper downloader, so the card keeps one progress component. */
export interface BuiltinDownload {
  status: string;
  bytes: number;
  /** The worker's total when it knows it; **null** is "size unknown" (review S7) — never a made-up 0. */
  total: number | null;
  error: string | null;
}

export interface BuiltinModelRow {
  /** The value `PUT /api/textmodel` and the download route take as `model` ("3b" / "7b"). */
  key: string;
  /** The worker's own model id ("text-qwen2.5-3b-q4"). */
  id: string;
  /** What the select shows ("qwen2.5-3b-instruct"). */
  label: string;
  quant: string | null;
  sizeBytes: number | null;
  /** Bytes actually on disk (the worker's `disk_mb`, real folder size) — what Remove would free. */
  diskMb: number | null;
  /** Loaded cost at the default context, when the worker publishes it per model. */
  peakMb: number | null;
  needMb: number | null;
  kvMb: number | null;
  minTotalMb: number | null;
  installed: boolean;
  download: BuiltinDownload;
  /** The backend's own answer for this card when it sends one; `disabledReason` is the sentence beside it. */
  allowed: boolean | null;
  disabledReason: string | null;
}

export interface BuiltinContextOption {
  nCtx: number;
  kvMb: number | null;
  /** Loaded VRAM/RAM for the whole model at this context (weights + KV). */
  totalMb: number | null;
  isDefault: boolean;
  isActive: boolean;
}

export interface BuiltinRuntime {
  name: string | null;
  installed: boolean;
  error: string | null;
  nCtx: number | null;
  nCtxOptions: number[];
  maxInputChars: number | null;
  safeBatchChars: number | null;
}

export interface BuiltinState {
  available: boolean;
  band: BuiltinBand;
  reason: string | null;
  memKind: BuiltinMemKind;
  gpuName: string | null;
  totalMb: number | null;
  freeMb: number | null;
  needMb: number | null;
  whisperMb: number | null;
  whisperWorstMb: number | null;
  headroomMb: number | null;
  runtime: BuiltinRuntime | null;
  nCtx: number | null;
  /** The app's saved context preference (wins over the worker's running value until it reloads). */
  nCtxSaved: number | null;
  /** The saved context is **not** what the worker runs: refused while it was away, or it restarted (W2). */
  contextPending: boolean;
  contextOptions: BuiltinContextOption[];
  models: BuiltinModelRow[];
  /**
   * The app's answer to "can this worker fetch the model?" — `false` on the native Mac worker, which has no
   * `/text/download` route. Absent means "yes": the app forwards `download_supported is not False`, so an
   * older payload that does not carry the key must keep offering Download.
   */
  downloadSupported: boolean;
  /** The backend's own sentence for an impossible download, when it sends one; never inferred by the card. */
  downloadReason: string | null;
  /** The saved choice ("3b" / "7b"). */
  model: string;
  loaded: string | null;
  evictedWhisper: boolean;
  /** The **effective** value (null while the band default decides). */
  unloadWhisper: boolean | null;
  unloadDefault: boolean | null;
  risk: boolean;
  error: string | null;
}

/** The three writes this stage adds to `PUT /api/textmodel`. */
export interface BuiltinPatch {
  builtin_model?: string;
  unload_whisper?: boolean;
  builtin_n_ctx?: number;
}

export const BUILTIN_PATCH_KEYS: (keyof BuiltinPatch)[] = ["builtin_model", "unload_whisper", "builtin_n_ctx"];

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);
const num = (v: unknown): number | null => (typeof v === "number" && isFinite(v) ? v : null);
const bool = (v: unknown): boolean => v === true;

function normaliseDownload(raw: unknown): BuiltinDownload {
  const d = isObj(raw) ? raw : {};
  return {
    status: str(d.status)?.toLowerCase() ?? "",
    bytes: num(d.bytes) ?? 0,
    // `null` survives: the contract allows a stream whose size the worker does not know (review S7).
    total: num(d.total),
    error: str(d.error),
  };
}

/** `qwen2.5-3b-instruct` → "3", `text-qwen2.5-7b-q4` → "7". */
const family = (s: string): string | null => {
  const m = s.match(/(\d+(?:\.\d+)?)\s*b(?![a-z0-9])/i);
  return m ? m[1] : null;
};

/** The card's key for a worker row when the app did not send one: `text-qwen2.5-3b-q4` → "3b". */
const familyKey = (s: string): string | null => {
  const f = family(s);
  return f ? `${f}b` : null;
};

/** `GET /api/textmodel` → `builtin`; `null` when this backend does not publish the block at all. */
export function normaliseBuiltin(raw: unknown): BuiltinState | null {
  if (!isObj(raw)) return null;
  const runtimeRaw = isObj(raw.runtime) ? raw.runtime : null;
  const runtime: BuiltinRuntime | null = runtimeRaw
    ? {
        name: str(runtimeRaw.name),
        installed: runtimeRaw.installed !== false,
        error: str(runtimeRaw.error),
        nCtx: num(runtimeRaw.n_ctx),
        nCtxOptions: Array.isArray(runtimeRaw.n_ctx_options)
          ? runtimeRaw.n_ctx_options.filter((n): n is number => typeof n === "number" && isFinite(n))
          : [],
        maxInputChars: num(runtimeRaw.max_input_chars),
        safeBatchChars: num(runtimeRaw.safe_batch_chars),
      }
    : null;
  const models: BuiltinModelRow[] = Array.isArray(raw.models)
    ? raw.models.filter(isObj).flatMap((m) => {
        const id = str(m.id);
        if (!id) return [];
        const download = normaliseDownload(m.download);
        return [
          {
            // The app adds the card key (`3b`/`7b`); a bare worker block falls back to the id's family.
            key: str(m.key) ?? familyKey(id) ?? familyKey(str(m.label) ?? "") ?? id,
            id,
            label: str(m.label) ?? id,
            quant: str(m.quant),
            sizeBytes: num(m.size_bytes),
            diskMb: num(m.disk_mb),
            peakMb: num(m.peak_mb),
            needMb: num(m.need_mb),
            kvMb: num(m.kv_mb),
            minTotalMb: num(m.min_total_mb),
            // The download's own status is the truth; `installed` covers a model already on disk.
            installed: bool(m.installed) || /^(done|complete|installed)$/.test(download.status),
            download,
            allowed: typeof m.allowed === "boolean" ? m.allowed : null,
            disabledReason: str(m.disabled_reason),
          },
        ];
      })
    : [];
  const contextOptions: BuiltinContextOption[] = Array.isArray(raw.context_options)
    ? raw.context_options.filter(isObj).flatMap((o) => {
        const nCtx = num(o.n_ctx);
        return nCtx == null ? [] : [{ nCtx, kvMb: num(o.kv_mb), totalMb: num(o.total_mb), isDefault: bool(o.default), isActive: bool(o.active) }];
      })
    : [];
  const band: BuiltinBand =
    raw.band === "off" || raw.band === "swap" || raw.band === "room" ? raw.band : "unknown";
  return {
    available: bool(raw.available),
    band,
    reason: str(raw.reason),
    memKind: raw.mem_kind === "unified" ? "unified" : raw.mem_kind === "vram" ? "vram" : null,
    gpuName: str(raw.gpu_name),
    totalMb: num(raw.total_mb),
    freeMb: num(raw.free_mb),
    needMb: num(raw.need_mb),
    whisperMb: num(raw.whisper_mb),
    whisperWorstMb: num(raw.whisper_worst_mb),
    headroomMb: num(raw.headroom_mb),
    runtime,
    nCtx: num(raw.n_ctx) ?? runtime?.nCtx ?? null,
    nCtxSaved: num(raw.n_ctx_saved),
    contextPending: bool(raw.context_pending),
    contextOptions,
    models,
    downloadSupported: raw.download_supported !== false,
    downloadReason: str(raw.download_reason),
    model: str(raw.model) ?? models[0]?.id ?? "",
    loaded: str(raw.loaded),
    evictedWhisper: bool(raw.evicted_whisper),
    unloadWhisper: typeof raw.unload_whisper === "boolean" ? raw.unload_whisper : null,
    unloadDefault: typeof raw.unload_default === "boolean" ? raw.unload_default : null,
    risk: bool(raw.risk),
    error: str(raw.error),
  };
}

/** A response that already carries the card's whole state (`GET`, `PUT`, or a POST that echoes it). */
export function looksLikeTextState(raw: unknown): boolean {
  return isObj(raw) && Array.isArray(raw.sources);
}

/** A response that carries only the Built-in block (a download/unload route), if any. */
export function builtinFromResponse(raw: unknown): BuiltinState | null {
  if (!isObj(raw) || Array.isArray(raw.sources)) return null;
  return normaliseBuiltin(isObj(raw.builtin) ? raw.builtin : raw);
}

// ---------------------------------------------------------------------------------------- formatting

/** `VRAM` on a CUDA card, `unified memory` on a Mac — the owner's wording, never a platform check. */
export function memWord(kind: BuiltinMemKind): string {
  return kind === "unified" ? "unified memory" : "VRAM";
}

/** "8.0" from 8192 MB (the worker's own unit), via the app's one formatter. */
export function fmtMb(mb: number | null | undefined): string {
  return fmtGB(mb == null ? null : mb * 1024 ** 2);
}

/**
 * Whisper's share of the card, as the swap copy needs it (review W4).
 *
 * `whisper_mb` is the **resident** cost and is `null` whenever Whisper is not loaded — a worker between jobs
 * reports `"whisper_mb": null, "whisper_worst_mb": 2944` — so the card falls back to the worker's own worst
 * case instead of printing a dash inside an approved sentence. `resident` is what may change the wording: an
 * unmeasured figure is never presented as memory Whisper holds right now.
 */
export interface WhisperShare {
  mb: number;
  /** `2.9` for 2944 MB, via the app's one formatter. */
  gb: string;
  /** True when the figure is `whisper_mb` (Whisper is loaded), false when it is the worker's worst case. */
  resident: boolean;
}

export function whisperShare(b: BuiltinState): WhisperShare | null {
  const mb = b.whisperMb ?? b.whisperWorstMb;
  if (mb == null) return null;
  return { mb, gb: fmtMb(mb), resident: b.whisperMb != null };
}

/** The four places the approved #44 copy names Whisper's share. */
export type WhisperLine = "unload" | "keep" | "confirm" | "holds";

/**
 * The approved sentences, plus one honest variant for a machine where Whisper is not resident right now
 * (and a figure-free line when the worker reports neither figure). Never a dash: a missing number is a
 * sentence that does not need one.
 */
export function whisperLine(b: BuiltinState, kind: WhisperLine): string {
  const w = whisperShare(b);
  if (!w) {
    // No figure at all: the same sentences without one (`holds` has nothing to say beside the red block).
    return {
      unload: "Whisper is unloaded while the clean-up runs; the next transcription reloads it (about 4 s).",
      keep: "Whisper stays loaded during the clean-up.",
      confirm: 'With this off, a clean-up can fail with "Not enough VRAM".',
      holds: "",
    }[kind];
  }
  const gb = w.gb;
  const card = b.totalMb != null ? `${fmtMb(b.totalMb)} GB` : null;
  const noRoom = 'With this off, a clean-up can fail with "Not enough VRAM".';
  switch (kind) {
    case "unload":
      return w.resident
        ? `Whisper gives back ${gb} GB while the clean-up runs; the next transcription reloads it (about 4 s).`
        : `Whisper is not loaded right now; it gives back up to ${gb} GB while the clean-up runs.`;
    case "keep":
      if (w.resident) return `Whisper stays loaded — ${gb} GB${card ? ` of this card's ${card}` : ""}.`;
      return `Whisper is not loaded right now; it will hold up to ${gb} GB${card ? ` of this card's ${card}` : ""} when it runs.`;
    case "confirm":
      return w.resident
        ? `Cleaning up needs Whisper's ${gb} GB. ${noRoom}`
        : `Whisper keeps up to ${gb} GB of this card while it is loaded. ${noRoom}`;
    case "holds":
      return w.resident
        ? `Whisper holds ${gb} GB${card ? ` of this card's ${card}` : ""}.`
        : `Whisper can hold up to ${gb} GB${card ? ` of this card's ${card}` : ""}.`;
  }
}

const VERDICT: Record<Exclude<BuiltinBand, "unknown">, string> = {
  swap: "fits if Whisper is unloaded",
  room: "both models fit",
  off: "too small for the clean-up model",
};

/** `8.0 GB VRAM · fits if Whisper is unloaded`; `null` when the worker reports no memory. */
export function verdictLine(b: BuiltinState): string | null {
  if (b.band === "unknown" || b.totalMb == null) return null;
  return `${fmtMb(b.totalMb)} GB ${memWord(b.memKind)} · ${VERDICT[b.band]}`;
}

/** The card's name for itself: the GPU's own name, or `—`. */
export function gpuLabel(b: BuiltinState): string {
  return b.gpuName ?? "—";
}

/** What the card says on a backend that publishes no block and no reason at all (the generic, cause-free line). */
export const UNAVAILABLE_GENERIC =
  "This GPU worker does not report its memory, so the clean-up model can't be sized.";

/**
 * S2: why Built-in is not available, in the backend's own words.
 *
 * `builtin.reason` is the backend's answer and it names the fix — "The worker is not answering…", "This
 * worker does not report a built-in text model — update the worker…", the `off` verdict. The card renders it
 * verbatim and never substitutes a cause of its own; the cause-free memory sentence is only for a response
 * that carried no reason. Two refinements, both about not repeating or inventing:
 * - the `off` reason is the same verdict the **This card** row already shows, so that case keeps the figures
 *   sentence ("needs 4.5 GB of VRAM; this card has 4.0 GB."), which adds the numbers the verdict omits;
 * - any other reason is used even on an `off` card (an app that explains itself always wins).
 */
export function unavailableReason(b: BuiltinState): string {
  const reason = (b.reason ?? "").trim();
  const verdict = verdictLine(b);
  if (reason && reason !== verdict) return reason;
  if (b.band === "off" && b.needMb != null && b.totalMb != null) {
    return `The clean-up model needs ${fmtMb(b.needMb)} GB of ${memWord(b.memKind)}; this card has ${fmtMb(b.totalMb)} GB.`;
  }
  return reason || UNAVAILABLE_GENERIC;
}

/** The model the card acts on: the saved key, else the installed one, else the first listed. */
export function primaryModel(b: BuiltinState): BuiltinModelRow | null {
  const key = b.model.toLowerCase();
  return (
    b.models.find((m) => m.key === b.model) ??
    b.models.find((m) => m.id === b.model) ??
    b.models.find((m) => (family(m.id) ?? m.id.toLowerCase()) === (family(b.model) ?? key)) ??
    b.models.find((m) => family(m.label) === (family(b.model) ?? key)) ??
    b.models.find((m) => m.installed) ??
    b.models[0] ??
    null
  );
}

/**
 * The clean-up model that is **resident right now** (`builtin.loaded`), named for the top bar: the worker's
 * loaded id plus the row's label (never the saved choice — a clean-up may run and stay loaded with another key).
 * `null` when nothing is loaded, which is what lets the pill fall back to "model idle".
 */
export function builtinLoaded(b: BuiltinState | null | undefined): { model: string; label: string } | null {
  const id = b?.loaded;
  if (!b || !id) return null;
  const row = b.models.find((m) => m.id === id || m.key === id);
  return { model: id, label: row?.label ?? id };
}

/** What a Remove-from-disk would free, from the worker's own figure: `2.0 GB` (`disk_mb` first, size second). */
export function freedLabel(diskMb: number | null | undefined, sizeBytes: number | null | undefined): string | null {
  if (diskMb != null && diskMb > 0) return `${fmtMb(diskMb)} GB`;
  if (sizeBytes != null && sizeBytes > 0) return `${fmtGB(sizeBytes)} GB`;
  return null;
}

export type DownloadPhase = "idle" | "downloading" | "failed" | "cancelled" | "done";

/** What the one action slot shows for a model's download. */
export function downloadPhase(m: BuiltinModelRow): DownloadPhase {
  const s = m.download.status;
  if (/fail|error/.test(s)) return "failed";
  if (/cancel/.test(s)) return "cancelled";
  if (/down|progress|running|starting/.test(s)) return "downloading";
  if (/done|complete|installed/.test(s)) return "done";
  return m.installed ? "done" : "idle";
}

export function downloadPercent(d: BuiltinDownload): number | null {
  // Unknown size (review S7): the bar is indeterminate, never a fabricated 0 %.
  if (d.total == null || d.total <= 0) return null;
  return Math.max(0, Math.min(100, Math.round((d.bytes / d.total) * 100)));
}

/** `42% · 0.8 / 2.0 GB` — the app's existing download line; `0.8 GB downloaded` while the size is unknown. */
export function downloadLine(d: BuiltinDownload): string {
  const pct = downloadPercent(d);
  if (pct == null) return `${fmtGB(d.bytes)} GB downloaded`;
  const size = d.total != null && d.total > 0 ? fmtProgressBytes(d.bytes, d.total) : `${fmtGB(d.bytes)} GB`;
  return `${pct}% · ${size}`;
}

/** The failure line: the worker's own reason when it sent one, else the plain "stopped" sentence. */
export function downloadFailure(d: BuiltinDownload): string {
  const raw = (d.error ?? "").trim();
  if (!raw) return "Download failed — the download stopped before the file was complete.";
  if (/^download failed/i.test(raw)) return /[.!?]$/.test(raw) ? raw : `${raw}.`;
  return `Download failed — ${raw.replace(/[.!?]$/, "")}.`;
}

/**
 * A worker that cannot fetch the built-in model (the native Mac has no `/text/download`): the card must not
 * offer a Download/Retry that can only 404. The sentence is the backend's own when it sends one — the card
 * never guesses why — and otherwise this neutral line, which names no cause.
 */
export const DOWNLOAD_UNAVAILABLE = "Downloading isn't available on this worker.";

/** `true` only when the backend explicitly said the worker has no download route. */
export function canDownload(b: BuiltinState): boolean {
  return b.downloadSupported !== false;
}

/** The one-line note beside a model that cannot be downloaded here: the backend's reason, else the neutral line. */
export function downloadUnavailableNote(b: BuiltinState): string {
  return (b.downloadReason ?? "").trim() || DOWNLOAD_UNAVAILABLE;
}

/** The worker's refusal (507) or a download error that is really "no room on this card". */
export function isVramShort(error: string | null | undefined): boolean {
  return /not enough vram|out of memory|vram|507|insufficient/i.test(error ?? "");
}

/**
 * The select's model label, disabled with **the backend's own reason** (review W5).
 *
 * The worker/app decides which rows this card can load (`text_models.py::_builtin_from_block` sets
 * `disabled_reason` whenever it disables a row); the browser renders that sentence and never compares
 * `min_total_mb` against `total_mb` itself. A row the backend marked disabled without a sentence still gets
 * a neutral one, and a row it allowed is never disabled client-side, however tight the numbers look.
 */
export function modelDisabledReason(m: BuiltinModelRow): string | null {
  if (m.disabledReason) return m.disabledReason;
  if (m.allowed === false) return "Not available on this card";
  return null;
}

/** The 7B reason the card shows under the facts line, when that option is listed and disabled. */
export function disabledModelReason(b: BuiltinState): string | null {
  for (const m of b.models) {
    const reason = modelDisabledReason(m);
    if (reason) return reason;
  }
  return null;
}

/** The runtime's one word: `llama.cpp`, or `MLX` on the Mac. */
export function runtimeWord(runtime: BuiltinRuntime | null | undefined): string {
  const name = runtime?.name ?? "";
  if (/mlx/i.test(name)) return "MLX";
  if (/llama/i.test(name)) return "llama.cpp";
  return name;
}

export interface RuntimeErrorText {
  /** What the card says: the owner's sentence for a missing runtime, else the worker's own text. */
  message: string;
  /** The worker's text exactly as it arrived — the tooltip, never thrown away. */
  raw: string;
  /** True when the raw text was a Python import failure and `message` is the friendly rewrite. */
  technical: boolean;
}

export const RUNTIME_MISSING =
  "The worker's clean-up runtime isn't installed — rebuild the worker image.";

/**
 * S1: a worker runtime failure, in words the owner can act on.
 *
 * `runtime.error` is a Python exception (`ModuleNotFoundError: No module named 'llama_cpp'`) — a missing
 * package inside the worker image, which the card cannot fix and the owner cannot type away. That one case
 * gets the sentence above; every other failure is shown exactly as the worker sent it, because inventing a
 * cause for an error nobody classified is worse than the raw text. Either way the raw text is the tooltip.
 */
export function runtimeErrorText(error: string | null | undefined): RuntimeErrorText | null {
  const raw = (error ?? "").trim();
  if (!raw) return null;
  const missing = /ModuleNotFoundError|ModuleNotFound|No module named|ImportError|cannot import name/i.test(raw);
  return { message: missing ? RUNTIME_MISSING : raw, raw, technical: missing };
}

/** The measured context choices: the worker's own list, or its bare `n_ctx_options` when costs are missing. */
export function contextChoices(b: BuiltinState): BuiltinContextOption[] {
  if (b.contextOptions.length) return [...b.contextOptions].sort((a, c) => a.nCtx - c.nCtx);
  return (b.runtime?.nCtxOptions ?? [])
    .slice()
    .sort((a, c) => a - c)
    .map((nCtx) => ({ nCtx, kvMb: null, totalMb: null, isDefault: nCtx === (b.runtime?.nCtx ?? b.nCtx), isActive: nCtx === b.nCtx }));
}

/** The context the card shows as selected: the app's saved preference, else the worker's active one. */
export function activeContext(b: BuiltinState): number | null {
  const choices = contextChoices(b);
  return (
    b.nCtxSaved ??
    b.nCtx ??
    choices.find((o) => o.isActive)?.nCtx ??
    choices.find((o) => o.isDefault)?.nCtx ??
    choices[0]?.nCtx ??
    null
  );
}

/**
 * The context the **worker runs** right now (W2): its own `n_ctx`, else the option it marks active.
 *
 * Deliberately does not fall back to `n_ctx_saved`: a saved preference the worker never applied is exactly
 * what `context_pending` reports, so treating it as the running value is the bug this helper fixes.
 */
export function runningContext(b: BuiltinState): number | null {
  return b.nCtx ?? contextChoices(b).find((o) => o.isActive)?.nCtx ?? null;
}

export const CONTEXT_RELOAD_NOTE = "Changing the context reloads the model.";

/**
 * The Context row's sub-line (W2): what the worker runs **now**, and — when the app's saved choice was never
 * applied (it was refused while the worker was away, or the worker restarted without the push) — that the
 * saved choice takes effect on the next load, said as a separate sentence.
 *
 * 27 Oct 2026: the line read "Running 16K now — 32K saved", which reads as if 32K were in force. Saved is a
 * preference, never a running value: it is named as saved, with the reason it is not applied, and it is never
 * folded into the same clause as "Running".
 *
 * And "Running" is a claim about a process (review W1): with nothing resident the worker's `n_ctx` is the window
 * the model **loads at**, so the same figure is said as "Loads at 16K." until `builtin.loaded` is set.
 */
export function contextNote(b: BuiltinState): string {
  const running = runningContext(b);
  const saved = b.nCtxSaved;
  const now =
    running != null ? (b.loaded ? `Running ${ctxLabel(running)}.` : `Loads at ${ctxLabel(running)}.`) : "";
  if (!b.contextPending || saved == null) return [now, CONTEXT_RELOAD_NOTE].filter(Boolean).join(" ");
  return [now, `${ctxLabel(saved)} is saved and applies when the model next loads.`].filter(Boolean).join(" ");
}

/** `8192 → 8K`, `32768 → 32K`. */
export function ctxLabel(nCtx: number): string {
  return `${Math.round(nCtx / 1024)}K`;
}

/** `+0.6 GB` from 600 MB — the measured KV cost shown per option, LM-Studio style. */
export function ctxCost(kvMb: number | null | undefined): string {
  if (kvMb == null || !isFinite(kvMb)) return "";
  return `+${(kvMb / 1024).toFixed(1)} GB`;
}

/** `8K · +0.6 GB` */
export function ctxOptionLabel(o: BuiltinContextOption): string {
  const cost = ctxCost(o.kvMb);
  return cost ? `${ctxLabel(o.nCtx)} · ${cost}` : ctxLabel(o.nCtx);
}

/**
 * Is **this** row the model the runtime holds right now? `loaded` is the worker's model id (or the card's key
 * for an older payload); anything else — including another built-in being resident — is not this row.
 */
export function isResident(m: BuiltinModelRow, loaded: string | null | undefined): boolean {
  return !!loaded && (loaded === m.id || loaded === m.key);
}

/**
 * The Built-in row's one status word, from the two things the worker actually knows: `installed` (the file is
 * on this card) and `loaded` (the runtime holds it right now).
 *
 * 27 Oct 2026: the row said **Not loaded** for a model that had never been downloaded, under a "2.0 GB on
 * disk" line — two claims that cannot both be true. The word is now derived from the same field the facts line
 * uses, and "Loaded" needs the loaded id (or key) to be *this* row, not merely "something is loaded".
 */
export function modelStatusWord(m: BuiltinModelRow, loaded: string | null | undefined): string {
  if (isResident(m, loaded)) return "Loaded";
  return m.installed ? "Downloaded · not loaded" : "Not downloaded";
}

/**
 * What the row says about the file's size (27 Oct 2026).
 *
 * A size is not a state: `size_bytes` is the download's expected size and is published for a model that is
 * **not** on the card, so calling it "on disk" contradicted "Not downloaded" on the same row. Before it is
 * installed the figure is what Download fetches; once it is installed the figure is the worker's own `disk_mb`
 * (the real folder size), with `size_bytes` only as a fallback for older workers.
 */
export function sizeFact(m: BuiltinModelRow): string {
  if (!m.installed) return m.sizeBytes != null ? `${fmtGB(m.sizeBytes)} GB download` : "";
  if (m.diskMb != null && m.diskMb > 0) return `${fmtMb(m.diskMb)} GB on disk`;
  return m.sizeBytes != null ? `${fmtGB(m.sizeBytes)} GB on disk` : "";
}

/** `2.0 GB download · 3.1 GB when loaded · llama.cpp` — no invented figures: a missing one is left out. */
export function modelFacts(m: BuiltinModelRow, b: BuiltinState): string {
  // `peak_mb` is this model's own figure at the context the worker runs; the top-level context option is
  // only a fallback (the worker costs it for its default model, which is not always the one selected), and
  // it is the **running** context's cost (W2), never a saved preference the worker has not applied.
  const ctx = b.contextOptions.find((o) => o.nCtx === (runningContext(b) ?? activeContext(b)));
  const loadedMb = m.peakMb ?? ctx?.totalMb;
  return [
    sizeFact(m),
    loadedMb != null ? `${fmtMb(loadedMb)} GB when loaded` : "",
    runtimeWord(b.runtime),
  ]
    .filter(Boolean)
    .join(" · ");
}
