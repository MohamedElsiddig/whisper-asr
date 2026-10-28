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
  /** The value `PUT /api/textmodel` and the download route take as `model` ("3.5-2b" / "custom-…"). */
  key: string;
  /** The worker's own model id ("text-qwen3.5-2b-q4" / "custom-<slug>-<sha8>"). */
  id: string;
  /** What the select shows ("qwen3.5-2b-instruct"); a custom row's label is the file stem. */
  label: string;
  quant: string | null;
  sizeBytes: number | null;
  /** Bytes actually on disk (the worker's `disk_mb`, real folder size) — what Remove would free. */
  diskMb: number | null;
  /** Loaded cost at the context the worker runs, when the worker publishes it per model. */
  peakMb: number | null;
  needMb: number | null;
  kvMb: number | null;
  /** The measured KV cost of 1 024 more tokens: the slope 47g's `Custom…` estimate extrapolates from. */
  kvMbPer1k: number | null;
  minTotalMb: number | null;
  /** The card total from which this row may be Suggested; 0 or null = never (the 9B / the 3.8 rows). */
  suggestMinTotalMb: number | null;
  /** The worker's own pick for **this** card (only ever true on a row it also allows); the card never scores. */
  suggested: boolean;
  /** A community GGUF build: the card says `Community distill · English only` (#47h). */
  community: boolean;
  /** Usable but not trusted silently: the `experimental` chip (#47h). */
  experimental: boolean;
  /** The worker's honest language coverage, e.g. "English only"; null = as advertised. */
  languages: string | null;
  /** It writes a reasoning block before the answer. */
  thinkingDefault: boolean;
  /** The worker drops that block before the text is used, so the row is usable (#47c). */
  requiresStrip: boolean;
  installed: boolean;
  download: BuiltinDownload;
  /** The backend's own answer for this card when it sends one; `disabledReason` is the sentence beside it. */
  allowed: boolean | null;
  disabledReason: string | null;
  /**
   * An explicitly picked row this card has not been gated for (Q2 = A). It stays **selectable** and the
   * card warns (`Not tested on this card yet — it may be slow or fail.`) instead of greying it out.
   */
  unverifiedOnCard: boolean;
  // ---------------------------------------------------------------- #49: a custom GGUF from Hugging Face
  /** The row is one the owner added (`group: "custom"`): it gets the `Custom` chip and its own group. */
  custom: boolean;
  /** The worker's own word for the list the row belongs to (`custom` / `builtin`). */
  group: string | null;
  /** The repository it came from (`owner/name`) and the commit it was pinned to (49f). */
  repo: string | null;
  revision: string | null;
  /** The Hub's licence id (`apache-2.0`), its display name (`Apache-2.0`) and its page. */
  licence: string | null;
  licenceName: string | null;
  licenceUrl: string | null;
  arch: string | null;
  contextLength: number | null;
  /** The worker's own sentence for a file it would refuse (too big, split, unsupported architecture). */
  blockedReason: string | null;
  /** The peak above is an estimate until a first load measures it (49c). */
  vramEstimated: boolean;
  /** llama.cpp cannot derive a cost for this architecture: there is **no** peak at all, and none is invented. */
  vramUnknown: boolean;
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

/**
 * #49: the worker's custom-model budget and whether it can take a new one at all. Every number is the
 * worker's (the caps are env-overridable there); the card formats them and never re-derives one.
 *
 * A worker from before #49 — and the native Mac worker, which has no download route — publishes no block;
 * the app answers `supported: false` with zeroes, and the card then hides `Add model…` entirely.
 */
export interface CustomModels {
  supported: boolean;
  /** What the custom models on disk use right now, in the worker's MB. */
  usedMb: number;
  /** The **cap** in MB (24 GiB by default), never the volume's free space. */
  totalMb: number;
  models: number;
  maxModels: number;
  maxFileMb: number;
  /** The volume's own free space, when the worker could read it. */
  freeDiskMb: number | null;
  supportedArchitectures: string[];
  /**
   * The sentence the last add answered with — `Wait for the download to finish.` when no progress line
   * appeared. It belongs to that one answer: every later `GET` carries `null`.
   */
  warning: string | null;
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
  /** The typed-context range the worker accepts (#47g): 8 192 / 65 536 / 256 unless it publishes its own. */
  nCtxMin: number | null;
  nCtxMax: number | null;
  nCtxStep: number | null;
  /** The largest context whose peak still fits in this card's free memory; null = the worker can't size it. */
  maxFittingNCtx: number | null;
  models: BuiltinModelRow[];
  /** #49: the custom-model budget and whether this worker can add one. */
  custom: CustomModels;
  /** The retired key the app migrated away from (a 2.5 setting → the 2B); null when nothing moved (#47h). */
  migratedFrom: string | null;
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
  /**
   * #47: the saved key is **not offered by this worker** any more (it stopped listing that row). The card
   * keeps the saved key selected and says so in one line; absent means `false`.
   */
  modelMissing: boolean;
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
/** A non-blank string, trimmed; `""` and whitespace are `null` — never a field that renders an empty line. */
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v.trim() : null);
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

/** `custom-…` keys are the worker's own id and are never re-derived into a family key (#49). */
const isCustomKey = (key: string): boolean => /^custom-/i.test(key);

/** #49: the worker's budget block; a payload without one is a worker that cannot take a custom model. */
function normaliseCustom(raw: unknown): CustomModels {
  const c = isObj(raw) ? raw : {};
  const arches = Array.isArray(c.supported_architectures) ? c.supported_architectures : [];
  return {
    supported: c.supported === true,
    usedMb: num(c.used_mb) ?? 0,
    totalMb: num(c.total_mb) ?? 0,
    models: num(c.models) ?? 0,
    maxModels: num(c.max_models) ?? 0,
    maxFileMb: num(c.max_file_mb) ?? 0,
    freeDiskMb: num(c.free_disk_mb),
    supportedArchitectures: arches.filter((a): a is string => typeof a === "string" && !!a.trim()),
    warning: str(c.warning),
  };
}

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
        // #49: a custom row's key **is** its id (`custom-<slug>-<sha8>`); the family fallback would turn it
        // into a nonsense `4b` and break the select's value. `custom` is the worker's flag, with `group` as
        // the app's own word for the same row.
        const custom = bool(m.custom) || str(m.group) === "custom";
        const explicitKey = str(m.key);
        return [
          {
            // The app adds the card key (`3b`/`7b`); a bare worker block falls back to the id's family.
            key: explicitKey ?? (custom || isCustomKey(id) ? id : (familyKey(id) ?? familyKey(str(m.label) ?? "") ?? id)),
            id,
            label: str(m.label) ?? id,
            quant: str(m.quant),
            sizeBytes: num(m.size_bytes),
            diskMb: num(m.disk_mb),
            peakMb: num(m.peak_mb),
            needMb: num(m.need_mb),
            kvMb: num(m.kv_mb),
            kvMbPer1k: num(m.kv_mb_per_1k),
            minTotalMb: num(m.min_total_mb),
            suggestMinTotalMb: num(m.suggest_min_total_mb),
            suggested: bool(m.suggested),
            community: bool(m.community),
            experimental: bool(m.experimental),
            languages: str(m.languages),
            thinkingDefault: bool(m.thinking_default),
            requiresStrip: bool(m.requires_strip),
            // The download's own status is the truth; `installed` covers a model already on disk.
            installed: bool(m.installed) || /^(done|complete|installed)$/.test(download.status),
            download,
            allowed: typeof m.allowed === "boolean" ? m.allowed : null,
            disabledReason: str(m.disabled_reason),
            unverifiedOnCard: bool(m.unverified_on_card),
            custom: custom || isCustomKey(id),
            group: str(m.group),
            repo: str(m.repo),
            revision: str(m.revision),
            licence: str(m.licence),
            licenceName: str(m.licence_name),
            licenceUrl: str(m.licence_url),
            arch: str(m.arch),
            contextLength: num(m.context_length),
            blockedReason: str(m.blocked_reason),
            vramEstimated: bool(m.vram_estimated),
            vramUnknown: bool(m.vram_unknown),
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
    nCtxMin: num(raw.n_ctx_min),
    nCtxMax: num(raw.n_ctx_max),
    nCtxStep: num(raw.n_ctx_step),
    maxFittingNCtx: num(raw.max_fitting_n_ctx),
    models,
    custom: normaliseCustom(raw.custom),
    migratedFrom: str(raw.migrated_from),
    downloadSupported: raw.download_supported !== false,
    downloadReason: str(raw.download_reason),
    model: str(raw.model) ?? models[0]?.id ?? "",
    // Absent on every payload older than #47's follow-up: only an explicit `true` means "stopped offering it".
    modelMissing: typeof raw.model_missing === "boolean" ? raw.model_missing : false,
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

/**
 * The registry's short name for a row (#47c/Q4): `key` is what the worker publishes (`3.5-9b`), so the
 * merged sentence can say `3.5-9B and 3.8-9B` without the card knowing a single model name. A row without a
 * key falls back to its label's own family, and a row with neither is its label.
 */
export function shortName(m: BuiltinModelRow): string {
  const key = m.key.trim();
  const src = /\d/.test(key) ? key : m.label;
  const size = src.match(/(\d+(?:\.\d+)?)\s*b(?![a-z0-9])/i);
  if (!size) return m.label;
  const gen = src.match(/(\d+\.\d+)-/);
  return gen ? `${gen[1]}-${size[1]}B` : `${size[1]}B`;
}

export type BuiltinChipTone = "sugg" | "exp";
export interface BuiltinChip {
  text: string;
  tone: BuiltinChipTone;
}

/**
 * The 22 px chip beside the select (#47b): it describes **the selected row** and is never a button.
 *
 * **The worker decides `Suggested`.** The card takes the published flag as it is and never re-scores the list
 * (47a/Q4) — no extra `requires_strip` / `allowed` conditions here. If the worker marks a row it should not
 * have marked, that is a worker bug to fix there; refusing it on the card would hide it.
 *
 * A row the worker calls `experimental` (or one whose reasoning block it has to strip) carries that chip
 * instead — but only while the row is usable: on a row the worker marks `allowed: false` a tag describing
 * how it behaves once it runs is noise, and the card's own reason lines already say why it cannot. Every
 * other row has no chip — there is no `Legacy` tier any more.
 */
export function chipFor(m: BuiltinModelRow): BuiltinChip | null {
  if (m.suggested) return { text: "Suggested", tone: "sugg" };
  if (m.allowed === false) return null;
  if (m.experimental || m.requiresStrip) return { text: "experimental", tone: "exp" };
  return null;
}

/**
 * #47h: a **reasoning distill** — the 3.8 rows. `community: true` is set on every row (they are all community
 * GGUFs), so it can never be the gate for the distill copy: only `experimental` plus a reasoning trait (a
 * block to strip, or a declared language coverage) makes a row one.
 */
export function isReasoningDistill(m: BuiltinModelRow): boolean {
  return m.experimental === true && (m.requiresStrip || !!m.languages?.trim());
}

/** `Community distill · English only` (47h) — only on a reasoning distill, from its own declared coverage. */
export function distillNote(m: BuiltinModelRow): string | null {
  const languages = m.languages?.trim();
  if (!m.community || !isReasoningDistill(m) || !languages) return null;
  return `Community distill · ${languages}`;
}

/** The option text: the worker's label, plus its honest coverage in the list (`· English only`, 47h). */
export function optionLabel(m: BuiltinModelRow): string {
  const languages = m.languages?.trim();
  if (!m.community || !isReasoningDistill(m) || !languages || /english/i.test(m.label)) return m.label;
  return `${m.label} · ${languages}`;
}

/**
 * The row the **saved** choice names, strictly. `null` when the payload does not list that key any more —
 * the card then keeps the owner's choice in the select instead of silently showing another model (47a).
 */
export function savedRow(b: BuiltinState): BuiltinModelRow | null {
  return b.models.find((m) => m.key === b.model) ?? b.models.find((m) => m.id === b.model) ?? null;
}

/** Every row this card cannot run (`allowed: false`), in the worker's order. */
export function blockedRows(b: BuiltinState): BuiltinModelRow[] {
  return b.models.filter((m) => m.allowed === false);
}

/** `3.5-9B needs at least 12 GB VRAM — this card has 8.0 GB.` — from the row's own `min_total_mb`. */
function needSentence(m: BuiltinModelRow, b: BuiltinState): string | null {
  if (m.minTotalMb == null || b.totalMb == null) return null;
  const need = Math.round(m.minTotalMb / 1024);
  return `${shortName(m)} needs at least ${need} GB ${memWord(b.memKind)} — this card has ${fmtMb(b.totalMb)} GB.`;
}

/**
 * One blocked row's sentence.
 *
 * The payload's own `disabled_reason` wins **verbatim** — the app wrote it for this card, and a second,
 * derived sentence beside it would be two claims about one row. Only when the payload blocked the row
 * (`allowed: false`) and sent no sentence does the card derive one from the figures it published.
 */
export function rowReason(m: BuiltinModelRow, b: BuiltinState): string | null {
  const own = m.disabledReason?.trim();
  if (own) return own;
  if (m.allowed === false) return needSentence(m, b) ?? modelDisabledReason(m);
  return null;
}

/** `A, B and C` — the merged sentence's list of short names. */
function nameList(names: string[]): string {
  if (names.length <= 1) return names[0] ?? "";
  return `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/**
 * One line **per cause**, never one per row (#47c/Q4). Rows this card is too small for are merged into a
 * single sentence with their short names; every other blocked row contributes its own sentence, deduplicated
 * so an identical reason is never printed twice. A single blocked row is simply its own sentence.
 */
export function reasonLines(b: BuiltinState): string[] {
  const blocked = blockedRows(b);
  if (!blocked.length) return [];
  const total = b.totalMb;
  const tooBig = total == null ? [] : blocked.filter((m) => m.minTotalMb != null && m.minTotalMb > total);
  const lines: string[] = [];
  if (tooBig.length === 1) {
    const one = rowReason(tooBig[0], b);
    if (one) lines.push(one);
  } else if (tooBig.length > 1) {
    const need = Math.round(Math.max(...tooBig.map((m) => m.minTotalMb!)) / 1024);
    lines.push(
      `Not on this card: ${nameList(tooBig.map(shortName))} need at least ${need} GB ${memWord(b.memKind)} — this card has ${fmtMb(total)} GB.`,
    );
  }
  for (const m of blocked) {
    if (tooBig.includes(m)) continue;
    const line = rowReason(m, b);
    if (line && !lines.includes(line)) lines.push(line);
  }
  return lines;
}

/**
 * 47i: a row that is listed and usable but is **not** what this card recommends — the 4B on an 8 GB card —
 * keeps its place and says what it really costs at a full window. The figures are the row's own `peak_mb`
 * plus its published per-1 024-token slope; nothing is hardcoded.
 */
export function residentCostLine(m: BuiltinModelRow, b: BuiltinState): string | null {
  if (m.suggested || m.requiresStrip || m.allowed === false) return null;
  if (m.peakMb == null || b.totalMb == null) return null;
  if (m.suggestMinTotalMb == null || m.suggestMinTotalMb <= 0 || m.suggestMinTotalMb <= b.totalMb) return null;
  const slope = m.kvMbPer1k;
  const base =
    slope != null ? m.peakMb - slope * ((runningContext(b) ?? 16384) / 1024) : null;
  const at16 = base != null && slope != null ? Math.round(base + slope * 16) : m.peakMb;
  const at32 = base != null && slope != null ? Math.round(base + slope * 32) : null;
  const head = `~${fmtMb(at16)} GB at 16K`;
  const tail = at32 != null ? ` · ~${fmtMb(at32)} GB at 32K` : "";
  return `${head}${tail} — too big to keep Whisper resident.`;
}

/** `qwen3.5-2b` — the model's name without the `-instruct` / `-distill` packaging suffix. */
export function bareName(label: string): string {
  return label.replace(/-(instruct|distill)(?![a-z])/gi, "");
}

/**
 * 47h/47i: what the card says while a migrated choice is not on disk yet. **One** approved sentence, and only
 * while it is true: the target row is not installed **and** its download is running. At every other moment
 * (nothing migrated, already installed, idle, failed) the card says nothing at all — 47d is "no nag", so there
 * is no "switched, download it" line and no call to action.
 *
 * Stage A2: the sentence must be true at **every** moment it shows. Until the target row is installed the app's
 * `run_config` gate refuses **the saved** clean-up model ("Download the built-in model first"), so the old
 * "clean-ups still use <retired model>" claim was false — nothing runs at all.
 *
 * Stage A/W3: it is a claim about the **saved** clean-up model only. While the saved source is LM Studio,
 * Ollama or the cloud, clean-ups run fine and a built-in row downloading in the background says nothing about
 * them — `savedSourceIsBuiltin` is the caller's answer, so this line can never describe a model no run uses.
 */
export function migrationLine(b: BuiltinState, m: BuiltinModelRow, savedSourceIsBuiltin: boolean): string | null {
  if (!savedSourceIsBuiltin) return null;
  if (!b.migratedFrom || m.installed) return null;
  if (downloadPhase(m) !== "downloading") return null;
  return `Downloading ${bareName(m.label)}… clean-ups can't run until it is ready.`;
}

/**
 * #47 follow-up: the saved key is no longer offered by this worker. One line under the select; the select
 * keeps the saved key selected (47a — the choice is never silently moved).
 */
export function modelMissingLine(b: BuiltinState): string | null {
  if (!b.modelMissing) return null;
  const key = b.model.trim() || "the saved model";
  return `The saved clean-up model (${key}) is not offered by this worker — pick another one.`;
}

// ------------------------------------------------------------------ 47g · Context: presets + Custom…

/** The typed-context range, from the worker's own fields (8 192 / 65 536 / 256 when it sends none). */
export interface CtxRange {
  min: number;
  max: number;
  step: number;
}

export function ctxRange(b: BuiltinState): CtxRange {
  return { min: b.nCtxMin ?? 8192, max: b.nCtxMax ?? 65536, step: b.nCtxStep ?? 256 };
}

/** `8K to 64K — the worker's maximum` (47g). */
export function ctxRangeText(b: BuiltinState): string {
  const r = ctxRange(b);
  return `${ctxLabel(r.min)} to ${ctxLabel(r.max)} — the worker's maximum`;
}

/**
 * `n_ctx must be between 8192 and 65536 tokens, in steps of 256` — the app's own 422 sentence, shown exactly
 * as the backend writes it (`text_models.py::BUILTIN_CTX_SENTENCE`, `textmodels.py::N_CTX_SENTENCE`): no
 * trailing full stop, so a 422 and the field error can never differ by punctuation.
 */
export function ctxRangeSentence(b: BuiltinState): string {
  const r = ctxRange(b);
  return `n_ctx must be between ${r.min} and ${r.max} tokens, in steps of ${r.step}`;
}

/** A typed context the worker accepts: inside the range. A value off the 256 grid is sent as typed (47g). */
export function ctxInRange(b: BuiltinState, nCtx: number): boolean {
  const r = ctxRange(b);
  return isFinite(nCtx) && nCtx >= r.min && nCtx <= r.max;
}

/** What a typed context costs, costed from the row's measured slope — `null` when it cannot be costed. */
export function ctxEstimate(m: BuiltinModelRow, b: BuiltinState, nCtx: number): { kvMb: number; totalMb: number } | null {
  if (m.kvMbPer1k == null || m.peakMb == null || !isFinite(nCtx) || nCtx <= 0) return null;
  const runK = (runningContext(b) ?? 16384) / 1024;
  const base = m.peakMb - m.kvMbPer1k * runK;
  const kvMb = (m.kvMbPer1k * nCtx) / 1024;
  return { kvMb, totalMb: Math.round(base + kvMb) };
}

/**
 * The memory this card can really give the clean-up model (review W5), which is what the worker's own 507
 * compares against: the live `free_mb` **plus** what turning Whisper off gives back on the swap band.
 *
 * `free_mb` is preferred whenever the worker publishes it; the card total (minus that same share when the
 * swap applies) only stands in when the live figure could not be read — and that figure is a guess, so it
 * never supports a verdict (see `CtxFit.live`).
 */
export interface CtxBudget {
  availableMb: number;
  /** True when the figure is the worker's live `free_mb` — the only one a verdict may rest on. */
  live: boolean;
}

export function ctxBudget(b: BuiltinState): CtxBudget | null {
  // Only the swap band gives Whisper's share back; a room card keeps both models resident.
  const release = b.band === "swap" ? b.whisperWorstMb ?? 0 : 0;
  if (b.freeMb != null) return { availableMb: b.freeMb + release, live: true };
  if (b.totalMb != null) return { availableMb: b.totalMb - release, live: false };
  return null;
}

/** Every field the `Custom…` panel prints about a typed context, costed from the payload only. */
export interface CtxFit {
  /** The estimate line: `<k>K · +<kv> GB (estimated)`, with the verdict or the honest "cannot read" tail. */
  line: string;
  /** The whole cost of the model at the typed context, in MB (`null` when the row cannot be priced). */
  peakMb: number | null;
  /** The MB this card can give it, and whether that figure is live (a verdict needs `live`). */
  availableMb: number | null;
  live: boolean;
  /** The tail after `(estimated)`: `both models fit` / `fits after Whisper is unloaded` / the shortfall. */
  verdict: string | null;
  /** Known **not** to fit: `Apply` is off and the typed value is never corrected. */
  over: boolean;
  /** The sentence under the line when it is known not to fit (the worker's own 507 shape). */
  message: string | null;
  /** `This card can hold up to 22K.` when the worker published a maximum below the typed value. */
  hint: string | null;
}

const FREE_UNREADABLE = "this card's free memory could not be read";

/** `This card can hold up to 22K.` — the worker's own `max_fitting_n_ctx`, only when the typed value is above it. */
function ctxHint(b: BuiltinState, nCtx: number): string | null {
  const max = b.maxFittingNCtx;
  if (max == null || !Number.isInteger(max)) return null;
  if (!isFinite(nCtx) || nCtx <= max) return null;
  return `This card can hold up to ${ctxLabel(max)}.`;
}

/**
 * 47g + review W5: everything the typed-context panel says about the number in its field.
 *
 * The verdict is a **free-VRAM-with-unload** one (`ctxBudget`), never the card's total: a 24K load that fits
 * 8.0 GB of capacity but not the 7.4 GB this card can actually give it is `over`, and `Apply` is off. With no
 * readable free figure the card prints the estimate plus one honest line and leaves the decision to the
 * worker, because guessing there would either block a load that fits or promise one that 507s.
 *
 * The label always says `(estimated)`: only the worker can call a value measured, and it does that with its
 * own context option.
 */
export function ctxFit(m: BuiltinModelRow, b: BuiltinState, nCtx: number): CtxFit {
  const label = ctxLabel(nCtx);
  const est = ctxEstimate(m, b, nCtx);
  const budget = ctxBudget(b);
  const hint = ctxHint(b, nCtx);
  const peakMb = est?.totalMb ?? null;
  const availableMb = budget ? Math.round(budget.availableMb) : null;
  const live = !!budget?.live;
  const base = { peakMb, availableMb, live, over: false, message: null, hint, verdict: null as string | null };
  if (!est) return { ...base, line: `${label} · can't be sized on this card` };
  const cost = `+${(est.kvMb / 1024).toFixed(1)} GB`;
  if (!budget || !budget.live) {
    // The live figure timed out (or the worker never sent one): say so once, and never disable on a guess.
    return { ...base, line: `${label} · ${cost} (estimated) · ${FREE_UNREADABLE}` };
  }
  if (est.totalMb > budget.availableMb) {
    const verdict = `needs ${fmtMb(est.totalMb)} GB — this card has ${fmtMb(b.totalMb ?? budget.availableMb)} GB`;
    return {
      ...base,
      line: `${label} · ${cost} (estimated) · ${verdict}`,
      verdict,
      over: true,
      message: `Not enough VRAM for a ${label} context: it needs ${Math.round(est.totalMb)} MB and this card has ${availableMb} MB free.`,
    };
  }
  const fits = b.band === "room" ? "both models fit" : b.band === "swap" ? "fits after Whisper is unloaded" : null;
  return { ...base, line: `${label} · ${cost} (estimated)${fits ? ` · ${fits}` : ""}`, verdict: fits };
}

/** The applied value when it is not one of the presets: `40K (custom) · +2.3 GB`. */
export function ctxCustomLabel(m: BuiltinModelRow, b: BuiltinState, nCtx: number): string {
  const est = ctxEstimate(m, b, nCtx);
  const cost = est ? ` · +${(est.kvMb / 1024).toFixed(1)} GB` : "";
  return `${ctxLabel(nCtx)} (custom)${cost}`;
}

/**
 * The 507 sentence for a refused context (47g): the worker's own message when it reads as a sentence,
 * otherwise the same sentence built from the numbers it sent. Never a bare error code.
 */
export function ctxRefusalText(message: string | null, body: Record<string, unknown> | null, b: BuiltinState): string {
  const raw = (message ?? "").trim();
  if (raw && /\s/.test(raw)) return raw;
  const inner = (str(body?.message) ?? str(body?.error) ?? "").trim();
  if (inner && /\s/.test(inner)) return inner;
  const nCtx = num(body?.n_ctx);
  const head = `Not enough VRAM to load the clean-up model${nCtx != null ? ` at ${ctxLabel(nCtx)}` : ""}.`;
  return [head, whisperLine(b, "holds")].filter(Boolean).join(" ");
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

// ------------------------------------------------------------------ #49 · custom GGUF models

/**
 * A worker MB figure as the approved copy writes it: `24` for a whole GiB, `1.3` otherwise.
 *
 * The caps (24 GiB, 12 GiB) are whole numbers and the budget line reads `1.3 GB of 24 GB used`; a single
 * `toFixed(1)` everywhere would print `24.0 GB of 24.0 GB` and break the sentence the owner approved.
 */
export function mbGb(mb: number | null | undefined): string {
  if (mb == null || !isFinite(mb)) return "—";
  const gb = Math.round((mb / 1024) * 10) / 10;
  return Number.isInteger(gb) ? String(gb) : gb.toFixed(1);
}

/** What the Model row's quiet entry says beside `Add model…`: `1.3 GB of 24 GB used` (49g / Q1). */
export function customBudget(custom: CustomModels | null | undefined): { usedMb: number; totalMb: number; line: string } | null {
  if (!custom || !custom.supported || !(custom.totalMb > 0)) return null;
  return { usedMb: custom.usedMb, totalMb: custom.totalMb, line: `${mbGb(custom.usedMb)} GB of ${mbGb(custom.totalMb)} GB used` };
}

/**
 * The `<select>` label and the `Added — …` name for a custom row: the **file stem**, because a custom model
 * has no registry label (`Qwen3.5-4B-Q4_K_M.gguf` → `Qwen3.5-4B-Q4_K_M`).
 */
export function stemLabel(label: string | null | undefined): string {
  const text = (label ?? "").trim();
  return text.replace(/\.gguf$/i, "") || text;
}

/** The rows that belong in the `Custom` `<optgroup>`, in the worker's order. */
export function customGroup(rows: BuiltinModelRow[]): BuiltinModelRow[] {
  return rows.filter((m) => m.custom);
}

/**
 * The licence the card names for a custom row: the Hub's display name when it has one, else the licence **id**
 * the worker forwarded (`licence_name: null` with `licence: "apache-2.0"` is a normal payload — you have to be
 * signed in for the Hub to expand the display name). Shown exactly as the worker gave it, never re-cased: the
 * card does not own that string.
 */
export function licenceText(m: BuiltinModelRow): string | null {
  return m.licenceName ?? m.licence;
}

/**
 * A custom row's facts line (49c): what is on disk, what it costs when loaded **as an estimate** until a
 * first load measures it, the runtime, and the licence. Nothing is invented: a row llama.cpp cannot size
 * says `needs a first load to size` instead of a number, and a row that is not on disk yet says so.
 */
export function customFacts(m: BuiltinModelRow, runtime = "llama.cpp"): string {
  const licence = licenceText(m);
  if (!m.installed) {
    const size = m.sizeBytes != null && m.sizeBytes > 0 ? `${fmtGB(m.sizeBytes)} GB` : "";
    return [size ? `${size} · not on disk yet` : "Not on disk yet", licence].filter(Boolean).join(" · ");
  }
  const disk = freedLabel(m.diskMb, m.sizeBytes);
  const loaded =
    m.peakMb != null ? `${fmtMb(m.peakMb)} GB when loaded (estimated)` : "needs a first load to size";
  return [disk ? `${disk} on disk` : "On disk", loaded, runtime, licence].filter(Boolean).join(" · ");
}

/**
 * The row a just-accepted add created. The worker mints the id (`custom-<slug>-<sha8>`), so the card finds
 * its row by the two things it chose itself: the repository and the file stem. 49/Q3: **nothing is selected**
 * — this row is only named in `Added — … is ready to use.`
 */
export function addedRow(
  rows: BuiltinModelRow[],
  repo: string | null,
  file: string,
): BuiltinModelRow | null {
  const stem = stemLabel(file);
  return (
    rows.find((m) => m.custom && m.repo === repo && stemLabel(m.label) === stem) ??
    rows.find((m) => m.custom && stemLabel(m.label) === stem) ??
    null
  );
}

