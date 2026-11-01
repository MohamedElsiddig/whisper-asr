/**
 * GS-7 (design #58e, approved 2026-10-29): the words and numbers of the GPU sharing block on the Wording card.
 * Pure helpers, so every sentence is table-tested without rendering. The API is `docs/API-CONTRACT.md` →
 * "GPU sharing (shared base)"; nothing here guesses a value the backend did not send.
 */
import type { GpuShareEvent, GpuShareLmModel, GpuShareMemory, GpuSharePolicy, GpuShareRule, GpuShareState, GpuShareWorkerOption } from "../api/types";

export const POLICIES: { id: GpuSharePolicy; label: string; hint: string }[] = [
  { id: "off", label: "Off", hint: "Never frees anything." },
  {
    id: "smart",
    label: "Smart",
    hint: "Frees Whisper only when the text model doesn't fit next to it; the next transcription reloads it (about 4 s).",
  },
  { id: "always", label: "Always swap", hint: "Frees Whisper before every clean-up." },
];

/** The order the approved mockup lists the three hints in (the chosen one in full colour). */
export const HINT_ORDER: GpuSharePolicy[] = ["smart", "always", "off"];

export const FOOTER =
  "One setting for clean-ups, dictation and Home Assistant. Smart never unloads a model LM Studio is answering with; Force unload is the manual override.";

/** Bug batch (Q5, mockup waived 31 Oct): the rule that replaced "Models we may unload". */
export const IDLE_RULE_LINE = "Any idle model may be unloaded, except the ones you protect.";
export const PROTECT_LABEL = "Protected (keep loaded)";
export const PROTECT_WAIT = "A protected model is never unloaded for room — a big recording may wait.";
/** Protected always wins, including a model this app or its LM Studio proxy loaded (`ours` on the instance). */
export const OURS_LINE = "Unprotected idle models, including ones this app loaded, can be freed.";
export const PROTECTED_MAX = 50;
/** The closed Protected dropdown's summary (owner, 1 Nov): "None protected" · the one key · "3 models protected". */
export function protectSummary(keys: readonly string[]): { text: string; mono: boolean } {
  if (keys.length === 0) return { text: "None protected", mono: false };
  if (keys.length === 1) return { text: keys[0], mono: true };
  return { text: `${keys.length} models protected`, mono: false };
}
export const ALLOW_LIST_LEAD = "Older rule: only these models may be unloaded";
export const SWITCH_RULE = "Switch to the idle rule";

export const isRule = (v: unknown): v is GpuShareRule => v === "idle" || v === "allow_list";

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);
const num = (v: unknown): number | null => (typeof v === "number" && Number.isFinite(v) ? v : null);
const str = (v: unknown): string | null => (typeof v === "string" && v.trim() ? v : null);

export const isPolicy = (v: unknown): v is GpuSharePolicy => v === "off" || v === "smart" || v === "always";

/** `GET /api/gpu-share` as a shape the card can read without guessing; null when it is not that API at all. */
export function normaliseShare(raw: unknown): GpuShareState | null {
  if (!isObj(raw) || !isPolicy(raw.policy)) return null;
  const d = isObj(raw.domain) ? raw.domain : null;
  const m = isObj(raw.memory) ? raw.memory : {};
  const kind = m.kind === "vram" || m.kind === "unified" ? m.kind : null;
  const keys = (v: unknown) => (Array.isArray(v) ? v.filter((k): k is string => typeof k === "string" && !!k.trim()) : []);
  const may = keys(raw.may_unload);
  return {
    policy: raw.policy,
    may_unload: may,
    // An older backend without `rule` derives it the way the backend's migration does: exact keys = the list.
    rule: isRule(raw.rule) ? raw.rule : may.length && !may.includes("*") ? "allow_list" : "idle",
    protected: keys(raw.protected),
    worker_options: Array.isArray(raw.worker_options)
      ? raw.worker_options.filter(isObj).flatMap((w): GpuShareWorkerOption[] => {
          const id = str(w.id);
          return id ? [{ id, name: str(w.name) ?? id, default: w.default === true, same_machine: w.same_machine === true }] : [];
        })
      : null,
    worker: str(raw.worker) ?? "auto",
    margin_mb: num(raw.margin_mb) ?? 600,
    min_resident_sec: num(raw.min_resident_sec) ?? 10,
    source: str(raw.source),
    applies: raw.applies !== false,
    domain: d
      ? {
          worker_id: str(d.worker_id),
          worker_name: str(d.worker_name),
          lm_base_url: str(d.lm_base_url),
          lm_host: str(d.lm_host),
          shared: d.shared === true,
          why: str(d.why) ?? "",
        }
      : null,
    memory: { kind, total_mb: num(m.total_mb), free_mb: num(m.free_mb) },
    events: Array.isArray(raw.events)
      ? raw.events.filter(isObj).flatMap((e): GpuShareEvent[] => {
          const at = str(e.at);
          if (!at) return [];
          return [{
            at,
            task: str(e.task) ?? "",
            policy: isPolicy(e.policy) ? e.policy : "smart",
            outcome: str(e.outcome) ?? "",
            line: str(e.line),
            reason: str(e.reason),
          }];
        })
      : [],
  };
}

/** `GET /api/gpu-share/lmstudio`, defensively: only rows with a key, only instances with an id. */
export function normaliseLm(raw: unknown): GpuShareLmModel[] {
  if (!Array.isArray(raw)) return [];
  return raw.filter(isObj).flatMap((r): GpuShareLmModel[] => {
    const key = str(r.key);
    if (!key) return [];
    const loaded = Array.isArray(r.loaded)
      ? r.loaded.filter(isObj).flatMap((i) => {
          const id = str(i.instance_id);
          if (!id) return [];
          return [{
            instance_id: id,
            ours: i.ours === true,
            in_flight: num(i.in_flight) ?? 0,
            claimed: i.claimed === true,
            loaded_sec: num(i.loaded_sec),
          }];
        })
      : [];
    return [{ key, display_name: str(r.display_name), type: str(r.type), size_bytes: num(r.size_bytes), loaded }];
  });
}

/** `31 of 48 GB free` — whole GB at or above 10, one decimal below (a 8 GB card's 2.1 GB matters). */
export function gb(mb: number): string {
  const g = mb / 1024;
  return g >= 10 ? String(Math.round(g)) : String(Math.round(g * 10) / 10);
}

export function freeLine(m: GpuShareMemory): string | null {
  if (m.free_mb == null || m.total_mb == null) return null;
  return `${gb(m.free_mb)} of ${gb(m.total_mb)} GB free`;
}

/** `15.6 GB` for a model's file size; null without one (never a made-up size). */
export function sizeLabel(bytes: number | null): string | null {
  if (bytes == null || bytes <= 0) return null;
  return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
}

/** The 8 GB tip (58e): a small CUDA card, where every Arabic take would otherwise swap. */
export function smallCard(m: GpuShareMemory): number | null {
  if (m.kind !== "vram" || m.total_mb == null) return null;
  return m.total_mb <= 8 * 1024 * 1.1 ? Math.round(m.total_mb / 1024) : null;
}

const TASK: Record<string, string> = {
  "clean-up": "clean-up",
  translate: "translate",
  "dictation-cleanup": "dictation",
  transcription: "transcription",
  wyoming: "Home Assistant",
  proxy: "Home Assistant",
  manual: "you",
};
export const taskLabel = (t: string) => TASK[t] ?? (t || "task");

/**
 * The #56i wording for one decision. The backend's own `line` wins; `fit` has none (nothing happened), so it
 * reads `fit — nothing freed`; the kept outcomes fall back to their own words.
 */
export function eventLine(e: GpuShareEvent): string {
  if (e.line) return e.line;
  switch (e.outcome) {
    case "fit":
      return "fit — nothing freed";
    case "kept:answering":
      return "kept: LM Studio was answering";
    case "kept:not-allowed":
      return "kept: not on the may-unload list";
    case "kept:protected":
      return "kept: protected in the settings";
    case "kept:worker-busy":
      return "kept: Whisper was transcribing";
    case "didnt-fit":
      return "didn't fit — ran partly on CPU";
    case "unknown-memory":
      return "free memory unknown — nothing freed";
    default:
      return e.reason ?? e.outcome ?? "";
  }
}

/** `14:02` in the viewer's own clock; the raw value when it is not a date. */
export function clock(at: string): string {
  const d = new Date(at);
  if (Number.isNaN(d.getTime())) return at;
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

/** A model LM Studio is answering with: ours in flight, or claimed by a running task. */
export const answering = (i: { in_flight: number; claimed: boolean }) => i.in_flight > 0 || i.claimed;

/** The models the dropdown offers: chat models only (an embedding model is never what a swap frees). */
export const unloadChoices = (rows: GpuShareLmModel[]) => rows.filter((r) => r.type !== "embedding" && r.type !== "embeddings");

// ------------------------------------------------------------------ #63 (approved 2026-10-30): explain "Share memory with"

/** 63b: short labels for the "Share memory with" select — they fit the closed select at 2560 and at 390. */
export const AUTO_OPTION = "Automatic (detect same machine)";
export const NONE_WORKER_OPTION = "None (never unload Whisper)";
/** A worker's name is cut at 24 characters (+ `…`) so the label still fits. */
export const WORKER_NAME_MAX = 24;
const SUFFIX = " (same machine)";
/**
 * BUG-12: `(same machine)` only when the backend **detected** it (`worker_options[].same_machine`), and never twice —
 * a worker already named "GPU worker (this machine)" keeps its own words.
 */
export function workerOption(name: string, sameMachine = false): string {
  const n = name.trim();
  const add = sameMachine && !/\b(same|this) machine\b/i.test(n);
  // Without the suffix the name may use its room (the closed select is as wide as before).
  const max = add ? WORKER_NAME_MAX : WORKER_NAME_MAX + SUFFIX.length;
  const short = n.length > max ? `${n.slice(0, max)}…` : n;
  return add ? `${short}${SUFFIX}` : short;
}

/**
 * BUG-12, for an older backend without `worker_options`: what "Share memory with" may offer from `/api/workers` —
 * enabled, answering workers that apply to this host (never the builtin "This Mac" on Linux, never an offline one).
 * Same-machine is unknown there, so no label claims it.
 */
export function workerChoices(list: { id: string; name: string; is_default?: boolean; enabled?: boolean; status?: string; available?: boolean }[]): GpuShareWorkerOption[] {
  return list
    .filter((w) => w.enabled !== false && w.available !== false && (w.status === "ready" || w.status === "busy"))
    .map((w) => ({ id: w.id, name: w.name, default: !!w.is_default, same_machine: false }));
}

/** 63a: the one-line hint under the select, and 63c's two lines. */
export const WORKER_HINT = "The worker on the same machine as LM Studio. Its Whisper is unloaded for a moment so the text model fits.";
export const GPU_INTRO = "When a clean-up needs LM Studio, the app can unload Whisper for a moment to make room on the graphics card.";

/**
 * 63b: the status line under the select, from `share.worker` + `share.domain` (what `gpu_share.domain_for` decided).
 * `on` is the green dot; the words always say same / another machine, so colour is never the only signal.
 * Null when Automatic has no worker at all (the domain line above already says "No worker is set up").
 */
export type WorkerState = { on: boolean; lead: string; name: string | null; tail: string };
export function workerStateLine(share: Pick<GpuShareState, "worker" | "domain">, names: Record<string, string> = {}): WorkerState | null {
  const d = share.domain;
  if (share.worker === "none") return { on: false, lead: "Whisper is never unloaded for LM Studio.", name: null, tail: "" };
  if (share.worker === "auto") {
    if (d?.shared) return { on: true, lead: "Detected: ", name: d.worker_name ?? "the default worker", tail: " — same machine as LM Studio." };
    if (d?.worker_id) return { on: false, lead: "Detected: ", name: d.worker_name ?? "the default worker", tail: " — another machine, nothing to free." };
    return null;
  }
  // The server falls back to the default worker when the picked one no longer exists: then say so, don't claim it.
  if (d?.worker_id !== share.worker) {
    return { on: false, lead: "", name: names[share.worker] ?? share.worker,
             tail: " isn't set up any more — pick a worker again, or Automatic." };
  }
  const name = names[share.worker] ?? d?.worker_name ?? share.worker;
  return { on: true, lead: "You chose ", name, tail: " — treated as same machine as LM Studio." };
}
