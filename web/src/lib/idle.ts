/**
 * MI · S3 (design #64n–p, approved 2026-10-30): the words of the "Unload when idle" block — per worker, per kind
 * of model (Whisper · Text model · Voice model). Pure helpers, unit-tested in test/idle.test.ts.
 * The data is `GET /api/workers/{id}/idle` (docs/API-CONTRACT.md "Idle unload per kind").
 */
import { ApiError } from "../api/client";
import type { IdleKind, IdleKindState, IdleValue, WorkerIdle, WorkerInfo } from "../api/types";

export const IDLE_KINDS: IdleKind[] = ["whisper", "text", "tts"];
/** The contract's list; used when an answer carries none. */
export const IDLE_OPTIONS: IdleValue[] = [1, 2, 5, 10, 15, 30, 60, 120, 480, 1440, "never"];
export const NEVER_LABEL = "Never — keep it loaded";

export const KIND_LABEL: Record<IdleKind, string> = { whisper: "Whisper", text: "Text model", tts: "Voice model" };
/** What loads a model of this kind again (the "not loaded" status line). */
const NEXT_USE: Record<IdleKind, string> = { whisper: "job", text: "clean-up", tts: "spoken reply" };

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** "5 min" · "1 hour" · "24 hours" · "Never — keep it loaded"; a value off the list reads as what it is. */
export function idleLabel(v: IdleValue): string {
  if (v === "never") return NEVER_LABEL;
  if (v === 0) return "Right after each job";
  if (v < 1) return `${Math.round(v * 60)} s`;
  if (v < 60) return `${trim(v)} min`;
  if (Number.isInteger(v / 60)) return plural(v / 60, "hour", "hours");
  return `${Math.floor(v / 60)} h ${trim(v % 60)} min`;
}
/** The short form for sentences: "5 min", "1 hour", "Never". */
export const idleShort = (v: IdleValue) => (v === "never" ? "Never" : idleLabel(v));
const trim = (n: number) => String(Math.round(n * 10) / 10);

/** `<select>` values are strings: "5", "0.5", "never". */
export const encodeIdle = (v: IdleValue) => String(v);
export const decodeIdle = (s: string): IdleValue => (s === "never" ? "never" : Number(s));

export interface IdleChoice {
  value: string;
  label: string;
}
/**
 * The select's options: the answer's `options` (legacy mode drops "never": a legacy worker refuses it), plus the
 * current value when it is not one of them (a legacy 0 / 0.5, or a hand-set 7 min) — shown in its numeric place.
 */
export function idleChoices(options: IdleValue[] | undefined, current: IdleValue | null | undefined, mode: WorkerIdle["mode"]): IdleChoice[] {
  let opts = (options?.length ? options : IDLE_OPTIONS).filter((o) => mode === "worker" || o !== "never");
  if (current != null && !opts.some((o) => o === current) && (current !== "never" || mode === "worker")) {
    const nums = opts.filter((o): o is number => o !== "never");
    const rest = opts.filter((o) => o === "never");
    opts = current === "never" ? [...nums, "never"] : [...[...nums, current].sort((a, b) => a - b), ...rest];
  }
  return opts.map((o) => ({ value: encodeIdle(o), label: idleLabel(o) }));
}

/** Seconds left until the idle unload, counted down locally from the read (`unloads_in_s` is relative). */
export function secondsLeft(st: IdleKindState, readAtMs: number, nowMs: number): number | null {
  if (st.unloads_in_s == null) return null;
  return Math.max(0, st.unloads_in_s - Math.max(0, (nowMs - readAtMs) / 1000));
}

/** "about 4 min" · "about 1 h 20 min" (minutes rounded up, so it never claims less than is left). */
export function aboutTime(sec: number): string {
  const m = Math.max(1, Math.ceil(sec / 60));
  if (m < 60) return `about ${m} min`;
  const h = Math.floor(m / 60);
  const r = m % 60;
  return `about ${h} h${r ? ` ${r} min` : ""}`;
}

/** "3.3 GB" / "600 MB" (decimal, as the design writes it). */
export function memSize(mb: number): string {
  return mb >= 1000 ? `${(Math.round(mb / 100) / 10).toFixed(1)} GB` : `${Math.round(mb)} MB`;
}

export interface IdleStatus {
  /** green dot = loaded */
  on: boolean;
  text: string;
  /** Never on a loaded model: the amber "holds about X GB of GPU memory". */
  amber: string | null;
}

/**
 * The status line of one kind: `loaded now · unloads in about N min` / `not loaded · loads on the next job` /
 * Never → `loaded now · stays loaded` + amber held memory. `mem` names the memory ("GPU memory" on a graphics card).
 */
export function idleStatus(kind: IdleKind, st: IdleKindState, readAtMs: number, nowMs: number, mem = "GPU memory"): IdleStatus {
  const never = st.minutes === "never";
  if (!st.loaded) {
    return { on: false, text: `not loaded · loads on the next ${NEXT_USE[kind]}${never ? ", then stays loaded" : ""}`, amber: null };
  }
  if (st.busy) return { on: true, text: "loaded now · in use", amber: never && st.vram_mb ? `holds about ${memSize(st.vram_mb)} of ${mem}` : null };
  if (never) return { on: true, text: "loaded now · stays loaded", amber: st.vram_mb ? `holds about ${memSize(st.vram_mb)} of ${mem}` : null };
  const left = secondsLeft(st, readAtMs, nowMs);
  if (left == null) {
    // A legacy worker can't say when; the setting is all we know.
    return { on: true, text: st.minutes != null ? `loaded now · unloads after ${idleShort(st.minutes)} idle` : "loaded now", amber: null };
  }
  return { on: true, text: left <= 0 ? "loaded now · unloading now" : `loaded now · unloads in ${aboutTime(left)}`, amber: null };
}

/** Why a kind shows "—" instead of a select. */
export function reasonText(kind: IdleKind, reason: string | null | undefined): string {
  switch (reason) {
    case "worker_update_needed":
      return "update this worker to set it";
    case "not_on_this_worker":
      return kind === "tts" ? "no voice model on this worker" : kind === "text" ? "no built-in text model on this worker" : "not on this worker";
    case "runtime_missing":
      return kind === "tts" ? "the voice runtime isn't installed on this worker" : "the text model's runtime isn't installed on this worker";
    default:
      return "not available on this worker";
  }
}

/** The small line under the kind name: its resident models and the worker's default. */
export function kindSub(st: IdleKindState): string {
  const parts: string[] = [];
  if (st.models?.length) parts.push(st.models.join(", "));
  if (st.default != null) parts.push(`default ${idleShort(st.default)}`);
  return parts.join(" · ");
}

/**
 * #64o, in the owner's wording (30 Oct: "…or LM Studio needs space…"). The voice sentence names the idle voice model
 * and its own timer when this worker has one (generic: no engine is named, LFM3-Audio is being retired from the
 * console); without a voice model the sentence keeps to what it can free.
 */
export function roomHint(idle: WorkerIdle, place: string): string {
  const tts = idle.kinds.tts;
  if (tts?.supported) {
    const m = tts.minutes;
    const before =
      m === "never" ? "even though it is set to Never" : m != null ? `even before its ${idleShort(m)} ${m === 1 || m === 60 ? "is" : "are"} up` : "even before its time is up";
    return `when Whisper, the text model or LM Studio needs space on ${place}, an idle voice model is unloaded first, ${before} — never in the middle of a sentence. Speaking can free an idle text model, never Whisper.`;
  }
  return `when Whisper, the text model or LM Studio needs space on ${place}, an idle model is freed first — never in the middle of a job.`;
}

/**
 * Known worker/app error codes in plain words, so a bare code ("worker_unreachable") is never shown. Used for the
 * PUT sentence, for the worker's own reason inside a `worker_refused`, and as a guard on any fallback message.
 */
const CODE_TEXT: Record<string, string> = {
  worker_unreachable: "the worker isn't reachable right now",
  worker_offline: "the worker isn't reachable right now",
  worker_error: "the worker couldn't read its timers",
  worker_refused: "the worker refused",
  idle_not_saved: "the worker couldn't save its timers",
  idle_unsupported: "this server unloads its models itself",
  invalid_idle: "that value isn't allowed",
  never_unsupported: "this worker can't keep a model loaded until it is updated",
  kind_unsupported: "this worker can't set that timer until it is updated",
  not_on_this_worker: "that model isn't on this worker",
  runtime_missing: "that model's runtime isn't installed on this worker",
  worker_update_needed: "update this worker to set it",
  "worker not found": "this worker is gone",
};
/** A string that is a machine code, not a sentence: `snake_case` / `kebab-case`, or one the table knows. */
const looksLikeCode = (s: string) => s in CODE_TEXT || /^[a-z0-9]+(?:[_-][a-z0-9]+)+$/i.test(s.trim());
/** A code → its words; a sentence passes through; an unknown code → `null` (the caller says something generic). */
export function plainCode(s: string | null | undefined): string | null {
  if (!s) return null;
  const t = s.trim();
  if (t in CODE_TEXT) return CODE_TEXT[t];
  return looksLikeCode(t) ? null : t;
}

/** The plain sentence for a failed PUT (the select rolls back). Never a bare code. */
export function idleErrorText(e: unknown, kind: IdleKind): string {
  const generic = "Not saved: something went wrong. Try again.";
  if (!(e instanceof ApiError)) {
    const m = plainCode(e instanceof Error ? e.message : String(e));
    return m ? `Not saved: ${m}` : generic;
  }
  const b = (e.body && typeof e.body === "object" ? e.body : {}) as Record<string, unknown>;
  const code = typeof b.error === "string" ? b.error : null;
  const detail = typeof b.detail === "string" ? b.detail : null;
  switch (code) {
    case "invalid_idle": {
      const d = plainCode(detail);
      return d ? `Not saved: ${d}.` : "Not saved: that value isn't allowed.";
    }
    case "kind_unsupported":
      return `Not saved: this worker can't set the ${KIND_LABEL[(b.kind as IdleKind) ?? kind]?.toLowerCase() ?? "model"} timer — update this worker to set it.`;
    case "never_unsupported":
      return "Not saved: this worker can't keep a model loaded until it is updated.";
    case "idle_unsupported":
      return "Not saved: this server unloads its models itself.";
    case "worker_offline":
    case "worker_unreachable":
      return `Not saved: ${CODE_TEXT.worker_offline}. Try again when it is back.`;
    case "worker_error":
      return `Not saved: ${CODE_TEXT.worker_error}. Try again.`;
    case "worker_refused": {
      const w = (b.worker && typeof b.worker === "object" ? b.worker : {}) as Record<string, unknown>;
      const raw = [w.detail, w.error, detail].filter((x): x is string => typeof x === "string");
      // The first of the worker's detail / its code / our detail that reads as words (a known code is translated).
      const why = raw.map(plainCode).find((x): x is string => !!x && x !== CODE_TEXT.worker_refused) ?? null;
      return `Not saved: the worker refused${why ? ` (${why})` : ""}.`;
    }
    default: {
      // An unknown code: a sentence in `detail` / the message is shown; a bare code never is.
      const m = plainCode(code) ?? plainCode(detail) ?? plainCode(e.message);
      if (m) return `Not saved: ${m}.`.replace(/\.\.$/, ".");
      if (e.status === 502 || e.status === 503 || e.status === 504) return `Not saved: ${CODE_TEXT.worker_offline}. Try again when it is back.`;
      return generic;
    }
  }
}

/** A failed GET: what the block says instead of the rows. `null` = an older app without the route. */
export function idleReadText(e: unknown): string | null {
  if (e instanceof ApiError) {
    const b = (e.body && typeof e.body === "object" ? e.body : {}) as Record<string, unknown>;
    const code = typeof b.error === "string" ? b.error : null;
    if (code === "idle_unsupported") return "this server unloads its models itself";
    if (code === "worker_offline" || code === "worker_unreachable" || e.status === 503) return "the worker is offline · its timers show when it is back";
    if (code === "worker_error" || e.status === 502) return IDLE_UNREADABLE;
    if (code === "worker not found") return "this worker is gone";
    if (e.status === 404 || e.status === 405) return null;
  }
  return "couldn't read the timers";
}

/** 64p: "This Mac: Whisper 5 min, text model 5 min" — the settable kinds of the default worker. */
export function pointerSummary(idle: WorkerIdle): string {
  if (idleUnusable(idle)) return "";
  const parts = IDLE_KINDS.filter((k) => idle.kinds[k]?.supported && idle.kinds[k].minutes != null).map((k) => {
    const name = k === "whisper" ? "Whisper" : KIND_LABEL[k].toLowerCase();
    return `${name} ${idleShort(idle.kinds[k].minutes as IdleValue)}`;
  });
  return parts.length ? `${idle.worker_name}: ${parts.join(", ")}` : "";
}

/**
 * Where the room is, for #64o and the amber Never line: Apple unified memory or a graphics card. The worker's kind
 * says nothing about it (the CUDA worker is native/models-capable too, and the app's own "GPU worker (this machine)"
 * is openai_compatible), so it is read from the hardware. The built-in worker runs on this host: the host platform
 * decides (it is the Mac's MLX worker, so only a known "linux" makes it a graphics card). Any other worker: its
 * `device` decides (Apple / MPS / MLX / Metal = unified memory). Anything else or unknown is a graphics card.
 */
const APPLE_DEVICE = /\b(apple|mps|mlx|metal)\b|^m\d\b/i;
export function idleOnMac(w: Pick<WorkerInfo, "builtin" | "device">, hostPlatform?: string | null): boolean {
  if (w.builtin) return hostPlatform !== "linux";
  return APPLE_DEVICE.test(w.device ?? "");
}
export const idlePlace = (w: Pick<WorkerInfo, "builtin" | "device">, hostPlatform?: string | null) =>
  idleOnMac(w, hostPlatform) ? "the Mac's memory" : "the graphics card";
export const idleMem = (w: Pick<WorkerInfo, "builtin" | "device">, hostPlatform?: string | null) =>
  idleOnMac(w, hostPlatform) ? "memory" : "GPU memory";

/**
 * A worker that owns its timers but answered `idle: null` this time: mode "worker" with no usable kinds (whisper is
 * always there on a real read). The block says so instead of drawing empty selects; PUT would answer 502.
 */
export function idleUnusable(d: WorkerIdle | null | undefined): boolean {
  // Not the GET shape at all (a proxy page, an empty body) is unreadable too.
  if (!d || typeof d !== "object" || !d.kinds || typeof d.kinds !== "object") return true;
  if (d.mode === "legacy") return false;
  const w = d.kinds.whisper;
  return !w || !w.supported;
}
export const IDLE_UNREADABLE = "can't read this worker's timers right now";

/** The row a PUT error belongs on: the 422/409 body's `field`/`kind` when it names a kind, else the one changed. */
export function errorKind(e: unknown, changed: IdleKind): IdleKind {
  if (e instanceof ApiError && e.body && typeof e.body === "object") {
    const b = e.body as Record<string, unknown>;
    const f = typeof b.field === "string" ? b.field : typeof b.kind === "string" ? b.kind : null;
    if (f && (IDLE_KINDS as string[]).includes(f)) return f as IdleKind;
  }
  return changed;
}
