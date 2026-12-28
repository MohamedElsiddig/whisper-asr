/**
 * #72 (owner-approved 9 Nov, option B): the Dictation page's words and rules, kept out of React so every row of the
 * spec's table (design/whisper-ui/mockups/p72-dictation-history.md §2) is unit-tested.
 *
 * Only types are imported from the API, and nothing from the router (the router imports this file).
 */
import type { Dictation, DictationClient, DictationMode, DictationQuery, DictationStatus, ModelKey } from "../api/types";
import type { ChipTone } from "./health";
import { MONTHS, fmtTimeHM, langLabel } from "./format";
import { COHERE, MODELS, isArabicOnly, modelKeyOf } from "./models";
import { toneWords } from "./tones";

// ---------------------------------------------------------------- filters + URL
export type DictationRange = "any" | "today" | "7d" | "30d";
export interface DictationFilters {
  q: string;
  client: "" | Exclude<DictationClient, "other">;
  status: "" | DictationStatus;
  mode: "" | DictationMode;
  range: DictationRange;
}
export const DEFAULT_DICTATION_FILTERS: DictationFilters = { q: "", client: "", status: "", mode: "", range: "any" };

export const DICTATION_CLIENTS: readonly { value: DictationFilters["client"]; label: string }[] = [
  { value: "", label: "All" },
  { value: "mac", label: "Mac" },
  { value: "linux", label: "Linux" },
];
export const DICTATION_RANGES: readonly { value: DictationRange; label: string }[] = [
  { value: "any", label: "Any time" },
  { value: "today", label: "Today" },
  { value: "7d", label: "Last 7 days" },
  { value: "30d", label: "Last 30 days" },
];
export const DICTATION_STATUSES: readonly { value: DictationFilters["status"]; label: string }[] = [
  { value: "", label: "Any status" },
  { value: "ok", label: "Pasted or copied" },
  { value: "partial", label: "Needs a look" },
  { value: "failed", label: "Failed" },
  { value: "running", label: "Running" },
];
/** #74-1 (owner, 10 Nov): "All modes" — "Dictate and translate" was wrong once edits exist. */
export const DICTATION_MODES: readonly { value: DictationFilters["mode"]; label: string }[] = [
  { value: "", label: "All modes" },
  { value: "dictate", label: "Dictate" },
  { value: "translate", label: "Translate" },
  { value: "edit", label: "Edit" },
  // #75-1 (owner, 10 Nov): the questions asked with the assistant key
  { value: "assistant", label: "Assistant" },
];

const oneOf = <T extends string>(v: string | null, list: readonly { value: T }[]): T | undefined =>
  v != null && v !== "" && list.some((x) => x.value === v) ? (v as T) : undefined;

/** `#/dictation?q=…&client=mac&status=failed&mode=translate&range=7d` → the filters it names. */
export function parseDictationFilters(rawQuery: string): Partial<DictationFilters> {
  const p = new URLSearchParams(rawQuery);
  const out: Partial<DictationFilters> = {};
  const q = p.get("q");
  if (q) out.q = q;
  const client = oneOf(p.get("client"), DICTATION_CLIENTS);
  if (client) out.client = client;
  const status = oneOf(p.get("status"), DICTATION_STATUSES);
  if (status) out.status = status;
  const mode = oneOf(p.get("mode"), DICTATION_MODES);
  if (mode) out.mode = mode;
  const range = oneOf(p.get("range"), DICTATION_RANGES);
  if (range && range !== "any") out.range = range;
  return out;
}

/** `#/dictation` plus only the filters that differ from the default. */
export function dictationHref(f: Partial<DictationFilters> = {}): string {
  const p = new URLSearchParams();
  if (f.q?.trim()) p.set("q", f.q.trim());
  if (f.client) p.set("client", f.client);
  if (f.status) p.set("status", f.status);
  if (f.mode) p.set("mode", f.mode);
  if (f.range && f.range !== "any") p.set("range", f.range);
  const s = p.toString();
  return s ? `#/dictation?${s}` : "#/dictation";
}

export const dictationFiltered = (f: DictationFilters) => !!(f.q.trim() || f.client || f.status || f.mode || f.range !== "any");

/** ISO `since` for a range ("today" = local midnight). */
export function dictationSince(range: DictationRange, now = new Date()): string | undefined {
  if (range === "any") return undefined;
  const d = new Date(now);
  if (range === "today") d.setHours(0, 0, 0, 0);
  else d.setDate(d.getDate() - (range === "7d" ? 7 : 30));
  return d.toISOString();
}

export const DICTATION_PAGE = 50;

/**
 * Review S2: a live refetch reads the first page again and **merges** it into what the reader has paged in — new
 * takes on top, changed ones replaced, ones gone from the page's window dropped — and keeps the rows below the
 * window and their cursor, so Show more carries on where it was (it de-duplicates by id).
 */
export function mergeLive(
  cur: Dictation[],
  curCursor: string | null,
  page: Dictation[],
  pageCursor: string | null,
): { items: Dictation[]; cursor: string | null } {
  // the page is the whole (filtered) list, or the reader never paged past it: the page is the truth
  if (!pageCursor || cur.length <= page.length || !page.length) return { items: page, cursor: pageCursor };
  const ids = new Set(page.map((d) => d.id));
  const edge = page[page.length - 1].created_at;
  const rest = cur.filter((d) => !ids.has(d.id) && d.created_at < edge);
  return { items: [...page, ...rest], cursor: curCursor };
}

export function dictationQuery(f: DictationFilters, cursor?: string, now?: Date): DictationQuery {
  return {
    q: f.q.trim() || undefined,
    client: f.client || undefined,
    status: f.status || undefined,
    mode: f.mode || undefined,
    since: dictationSince(f.range, now),
    limit: DICTATION_PAGE,
    ...(cursor ? { cursor } : {}),
  };
}

// ---------------------------------------------------------------- words
/** `13:21` today · `Yesterday 18:13` · `31 Oct 13:25` (spec §2 Time). */
export function whenOf(iso: string, now = new Date()): string {
  const d = new Date(iso);
  if (isNaN(+d)) return "—";
  const day = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const diff = Math.round((day(now) - day(d)) / 864e5);
  const hm = fmtTimeHM(iso);
  if (diff === 0) return hm;
  if (diff === 1) return `Yesterday ${hm}`;
  return `${d.getDate()} ${MONTHS[d.getMonth()]} ${hm}`;
}

export const clientName = (c: DictationClient) => (c === "mac" ? "Mac" : c === "linux" ? "Linux" : "Other");

/** The app the take went to: the Mac's app name, else `Linux desktop` (Wayland gives no app), else `Unknown app`. */
export function appOf(d: Pick<Dictation, "app" | "client">): string {
  const name = d.app?.name?.trim();
  if (name) return name;
  if (d.client === "linux") return "Linux desktop";
  return "Unknown app";
}

export const targetName = (code: string | null | undefined) => (code ? langLabel(code) : "English");

type EditStep = NonNullable<Dictation["steps"]["edit"]>;

const OP_WORD: Record<string, string> = {
  formal: "Formal",
  casual: "Casual",
  shorter: "Shorter",
  longer: "Longer",
  grammar: "Fix grammar",
  bullets: "Bullet points",
  cleanup: "Clean up",
  free: "Your words",
};
/** #74 §3.2: the operation the server picked, in words (`Formal`, `Translate → Arabic`, `Your words`); "" = none yet. */
export function opWord(e: Pick<EditStep, "op" | "target"> | null | undefined): string {
  const op = e?.op;
  if (!op) return "";
  if (op === "translate") return `Translate → ${targetName(e?.target ?? "en")}`;
  return OP_WORD[op] ?? op.replace(/[_-]/g, " ");
}

export const modeOf = (d: Pick<Dictation, "mode" | "target"> & { steps?: Dictation["steps"] }) => {
  if (d.mode === "assistant") {
    const w = intentWord(d.steps?.assistant?.intent);
    return w ? `Assistant · ${w}` : "Assistant";
  }
  if (d.mode === "edit") {
    const op = opWord(d.steps?.edit);
    return op ? `Edit · ${op}` : "Edit";
  }
  return d.mode === "translate" ? `Translate → ${targetName(d.target ?? "en")}` : "Dictate";
};

/** `6.2 s` (one decimal; whole seconds keep `.0` off). */
export function secOf(s: number | null | undefined): string {
  if (s == null || !isFinite(s)) return "";
  const r = Math.round(s * 10) / 10;
  return `${r} s`;
}

/** The model's short console name (`Turbo`, `Cohere Transcribe 2`, …), or the backend's own string. */
export function modelName(m: string | null | undefined): string {
  if (!m) return "";
  const k = modelKeyOf(m);
  return k ? MODELS[k].label : m;
}

/** Any Arabic letter: the line is drawn right-to-left in Noto Sans Arabic. */
export const isRtl = (t: string | null | undefined) => !!t && /[؀-ۿݐ-ݿࢠ-ࣿ]/.test(t);

const VIA: Record<string, string> = { "cmd-v": "⌘V", typed: "typing", "ctrl-v": "Ctrl+V", portal: "the desktop portal", clipboard: "the clipboard" };

/** The clean-up guards (`guard:<name>`, app/dictation_cleanup.py) in words. */
const GUARD: Record<string, string> = {
  "guard:empty": "the answer was empty",
  "guard:echo": "it repeated the instructions",
  "guard:length": "it changed the length too much",
  "guard:language": "it changed the language",
  "guard:same": "it came back unchanged",
};
export const guardWords = (reason: string | null | undefined) => (reason ? GUARD[reason] ?? reason.replace(/^guard:/, "") : "it changed the meaning");

/** #74 §3.2: an edit's guard (`reason`) in words; `guard:length` depends on what was asked. */
const EDIT_GUARD: Record<string, string> = {
  "guard:language": "the rewrite changed the language",
  "guard:code": "the rewrite changed code",
  "guard:list": "the rewrite wasn't a list",
  "guard:echo": "the model echoed the instruction",
  "guard:empty": "the model answered nothing",
  unchanged: "the model changed nothing",
  "tone:off": "clean-up is Off for this app",
  "tone:plain-unchanged": "there was nothing to clean up",
};

/**
 * #74 §3.2: why an edit did not change the text (a few words, they follow `Not changed`): not an edit, no text
 * model, took too long, a guard — else the step's error code in words.
 */
export function editWhy(e: EditStep | null | undefined): string {
  if (!e) return "not edited";
  if (e.code === "not_an_edit") return "not an edit";
  if (e.code === "no_text_model") return "no text model";
  if (e.status === "timeout" || e.status === "client-timeout" || e.code === "timeout") return `took too long${e.sec ? ` (${Math.round(e.sec)} s)` : ""}`;
  if (e.reason === "guard:length") return e.op === "shorter" ? "the rewrite wasn't shorter" : e.op === "longer" ? "the rewrite wasn't longer" : "the rewrite changed the length too much";
  if (e.reason) return EDIT_GUARD[e.reason] ?? e.reason.replace(/^guard:/, "");
  if (e.code || e.error) return codeWords(e.code, e.error);
  return "not edited";
}

/** An edit step that changed the text (ok), and one that is running (the console's Re-run edit). */
const editOk = (e: EditStep | undefined) => e?.status === "ok";
const editRunning = (e: EditStep | undefined) => e?.status === "running";

/**
 * The edit's result was made after the take's paste: the console re-ran it, so the new text was never pasted
 * (nothing is, on a re-run) — the status must not say Replaced over text that isn't in the document.
 */
function rerunAfterPaste(d: Dictation): boolean {
  const e = d.steps?.edit;
  const p = d.steps?.paste;
  return !!(e?.at && p?.at && e.at > p.at && !e.kept_original);
}

/** #74 §3.2: why an edit was copied and not pasted (`Terminal is copy-only`, `the selection changed`, …). */
function editCopiedWhy(d: Dictation): string {
  const p = d.steps?.paste;
  switch (p?.reason) {
    case "terminal": return `${d.app?.name?.trim() || "Terminal"} is copy-only`;
    case "moved": return "the selection changed";
    case "readonly": return "the text was read-only";
    case "access": return "Accessibility is off";
  }
  return p?.error?.trim() || (d.client === "mac" ? "Accessibility is off" : "copied to the clipboard");
}

const pasteKey = (d: Dictation, mac?: boolean) => (mac === false || d.client === "linux" ? "Ctrl+V" : "⌘V");
const undoKey = (d: Dictation) => (d.client === "linux" ? "Ctrl+Z" : "⌘Z");

/** Step / API error codes in words (≤ a few words: they sit after a status word). */
const CODE: Record<string, string> = {
  worker_offline: "worker offline",
  timeout: "timed out",
  model_failed: "the text model failed",
  no_text_model: "no local text model",
  dictionary_echo: "it read the word list back",
  interrupted: "interrupted by a restart",
  cancelled: "cancelled",
  audio_gone: "the audio was deleted",
  model_not_installed: "the model isn't downloaded",
  english_only: "that model is English only",
  language_unsupported: "that model can't do this language",
  task_unsupported: "that model can't translate",
  failed: "failed",
};
export const codeWords = (code: string | null | undefined, error?: string | null): string =>
  (code && CODE[code]) || (error && error.trim()) || (code ? code.replace(/_/g, " ") : "it failed");

// ---------------------------------------------------------------- status (one word + one reason)
export interface DictationStatusView {
  tone: ChipTone;
  word: string;
  why: string;
}

/**
 * Spec §2 Status: one `.schip` word and one reason line. The backend's derived `status` decides ok / partial /
 * failed; the word says *what happened* to the take, in the prototype's order (a re-run first, then a failure,
 * the paste, the clean-up). Colour is never the only signal — the word carries it.
 */
export function statusOf(d: Dictation, opts: { mac?: boolean } = {}): DictationStatusView {
  const s = d.steps ?? ({} as Dictation["steps"]);
  const rt = s.retranscribe;
  if (rt?.status === "running") {
    return { tone: "busy", word: "Re-transcribing", why: `on ${modelName(rt.model) || "the local model"}${d.worker_label ? ` · ${d.worker_label}` : ""}` };
  }
  const t = s.transcribe;
  if (t?.status === "running" || (d.status === "running" && !d.text?.copy)) {
    return { tone: "busy", word: "Transcribing", why: d.worker_label ? `on ${d.worker_label}` : "" };
  }
  if (d.mode === "edit") return editStatusOf(d, opts);
  if (d.mode === "assistant") return assistantStatusOf(d);
  // A failed client Retry keeps the old text (contract): only a take with no text at all is Failed.
  if (d.status === "failed" || !copyTextOf(d)) {
    const why = t?.status === "failed" ? codeWords(t.code, t.error) : "no speech was heard";
    return { tone: "bad", word: "Failed", why: `${why} · ${d.audio_available ? "audio kept" : "audio deleted"}` };
  }
  const p = s.paste;
  const c = s.cleanup;
  const tr = s.translate;
  if (p?.status === "failed" || p?.status === "denied") {
    const why = p.error?.trim() || (p.status === "denied" ? "paste was denied" : "paste failed");
    return { tone: "warn", word: "Not pasted", why: `${why} · text kept` };
  }
  // what went wrong after the transcript (translation, clean-up), in words; null = nothing
  const problem =
    tr?.status === "failed" ? `translation failed (${codeWords(tr.code, tr.error)})`
    : c?.status === "client-timeout" ? `clean-up timed out${c.sec ? ` (${secOf(c.sec)})` : ""}`
    : c?.status === "failed" ? `clean-up failed (${codeWords(c.code, c.error)})`
    : c?.status === "refused" ? `clean-up refused: ${guardWords(c.reason)}`
    : null;
  if (p?.status === "copied") {
    const how = opts.mac === false || d.client === "linux" ? "paste with Ctrl+V" : "paste with ⌘V";
    const why = `${p.error?.trim() || (d.client === "mac" ? "Accessibility off" : "copied to the clipboard")} · ${how}`;
    // review S1: a copied take whose clean-up/translation failed must not hide it behind an ok Copied
    if (problem) return { tone: "warn", word: "Copied", why: `${problem} · ${why}` };
    return { tone: "ok", word: "Copied", why };
  }
  // what reached the cursor was not the cleaned/translated text
  const asSpoken = (why: string): DictationStatusView =>
    p ? { tone: "warn", word: "Pasted as spoken", why } : { tone: "warn", word: "Not cleaned", why };
  if (tr?.status === "failed") return p ? { tone: "warn", word: "Pasted as spoken", why: problem! } : { tone: "warn", word: "Not translated", why: problem! };
  if (problem) return asSpoken(problem);
  if (c?.status === "as-spoken") return { tone: "ok", word: p ? "Pasted as spoken" : "Transcribed", why: "you chose as spoken" };
  if (!p) return { tone: "ok", word: "Transcribed", why: "" };
  return { tone: "ok", word: "Pasted", why: "" };
}

/** #74 §3.2 Status: Replaced / Copied / Not changed / Failed / Editing, with the reason. */
function editStatusOf(d: Dictation, opts: { mac?: boolean }): DictationStatusView {
  const s = d.steps ?? ({} as Dictation["steps"]);
  const e = s.edit;
  const p = s.paste;
  if (editRunning(e)) return { tone: "busy", word: "Editing", why: `re-running on ${e?.model || "the text model"}` };
  const t = s.transcribe;
  if (t?.status === "failed" || d.status === "failed" || !(d.text?.instruction ?? d.text?.spoken)) {
    const why = t?.status === "failed" && t.code && t.code !== "failed" ? codeWords(t.code, t.error) : "no instruction heard";
    return { tone: "bad", word: "Failed", why: `${why} · text unchanged` };
  }
  if (!editOk(e)) return { tone: "warn", word: "Not changed", why: `${editWhy(e)} · text unchanged` };
  if (rerunAfterPaste(d) || (!p && !e?.kept_original)) return { tone: "ok", word: "Edited", why: rerunAfterPaste(d) ? "re-run here · not pasted, ready to copy" : "" };
  if (e?.kept_original || p?.status === "copied") return { tone: "ok", word: "Copied", why: `${editCopiedWhy(d)} · paste with ${pasteKey(d, opts.mac)}` };
  if (p?.status === "failed" || p?.status === "denied") {
    return { tone: "warn", word: "Not pasted", why: `${p.error?.trim() || (p.status === "denied" ? "paste was denied" : "paste failed")} · result kept` };
  }
  return { tone: "ok", word: "Replaced", why: "" };
}

// ---------------------------------------------------------------- steps (icon + word + detail)
/** `off`: a neutral dash — the owner's own choice (#73: a tone rule set to Off), never a warning. */
export type StepTone = "ok" | "warn" | "bad" | "busy" | "off";
export interface StepView {
  key: string;
  tone: StepTone;
  word: string;
  detail: string;
  /** #75: a cloud Text model answered — the step shows the cloud glyph (amber) instead of the tick. */
  cloud?: boolean;
}

/**
 * Spec §2 Steps: one line per step that ran — skipped steps are not shown. `long` is the details list (model and
 * seconds); the row's strip is the short form.
 */
export function stepsOf(d: Dictation, long = false): StepView[] {
  const list = d.mode === "edit" ? editStepsOf(d, long) : d.mode === "assistant" ? assistantStepsOf(d, long) : takeStepsOf(d, long);
  // #76 (owner, 10 Nov): the live preview shows in the opened entry's Steps only — never on the row's strip
  const pv = long ? previewStepOf(d.steps?.preview) : null;
  // #77-4: the opened entry says which key sent it (`Sent by Whisper Dictate — Studio Mac (paired key)`)
  const dev = long ? deviceOf(d.device) : null;
  const out = pv ? [pv, ...list] : list;
  return dev ? [...out, { key: "device", tone: "ok", word: "Sent by", detail: `${dev.full} (${dev.paired ? "paired key" : "API key"})` }] : out;
}

/** #76: why a take had no preview, in words (contract `reason`); an unknown reason is shown as itself. */
const PREVIEW_REASON: Record<string, string> = {
  cloud: "the default worker is a cloud service",
  english_only: "the model reads English only",
  model: "this model has no preview",
  model_missing: "the model isn't on the worker",
  preview_off: "turned off in the console",
  too_many: "too many previews open",
  vram: "not enough GPU memory",
  no_text: "no words heard",
  worker_offline: "the worker was offline",
};
export const previewReasonWords = (r: string | null | undefined) => (r ? PREVIEW_REASON[r] ?? r.replace(/_/g, " ") : "");

/**
 * #76 Steps line for `steps.preview` (a summary, never text): `Preview · first words 1.3 s · 14 runs · Turbo`,
 * `Preview unavailable · <reason>`, `Preview failed · …`, `Preview paused · the worker was busy`. Neutral (a dash)
 * unless it was shown — the take itself is never affected.
 */
export function previewStepOf(p: Dictation["steps"]["preview"] | null | undefined): StepView | null {
  if (!p || typeof p !== "object") return null;
  const runs = p.runs ? `${p.runs} run${p.runs === 1 ? "" : "s"}` : "";
  const skips = p.busy_skips ? `gave way ${p.busy_skips}×` : "";
  const first = p.first_text_sec != null && isFinite(p.first_text_sec) ? `first words ${secOf(p.first_text_sec)}` : "";
  if (p.status === "shown")
    return { key: "preview", tone: "ok", word: "Preview", detail: [first, runs, skips, modelName(p.model)].filter(Boolean).join(" · ") };
  if (p.status === "paused")
    return { key: "preview", tone: "off", word: "Preview paused", detail: ["the worker was busy with other work", skips].filter(Boolean).join(" · ") };
  if (p.status === "failed")
    return { key: "preview", tone: "off", word: "Preview stopped", detail: [previewReasonWords(p.reason) || "an error", "the take was not affected"].join(" · ") };
  return { key: "preview", tone: "off", word: "Preview unavailable", detail: previewReasonWords(p.reason) };
}

function takeStepsOf(d: Dictation, long: boolean): StepView[] {
  const s = d.steps ?? ({} as Dictation["steps"]);
  const out: StepView[] = [];
  const t = s.transcribe;
  if (t) {
    const model = modelName(t.model ?? d.model);
    if (t.status === "ok") {
      const detail = long ? [model, secOf(t.sec), t.worker ?? ""].filter(Boolean).join(" · ") : model;
      out.push({ key: "transcribe", tone: "ok", word: "Transcribed", detail });
    } else if (t.status === "running") out.push({ key: "transcribe", tone: "busy", word: "Transcribing", detail: model });
    else out.push({ key: "transcribe", tone: "bad", word: "Not transcribed", detail: codeWords(t.code, t.error) });
  }
  const tr = s.translate;
  if (tr && tr.status !== "skipped") {
    const to = `Translated → ${targetName(d.target ?? "en")}`;
    if (tr.status === "ok") {
      const via = tr.path === "already_english" ? "already English" : tr.path === "whisper_large_v3" ? "Large-v3" : modelName(tr.model);
      // #73: the tone the server resolved (`Standard · Notes`; why in the opened take). Older takes: unchanged.
      const tw = toneWords(tr, d);
      const rest = [via, secOf(tr.sec)].filter(Boolean).join(" · ");
      const detail = tw ? (long ? `${tw.short} — ${[tw.why, rest].filter(Boolean).join(" · ")}` : tw.short) : long ? rest : "";
      out.push({ key: "translate", tone: "ok", word: to, detail });
    } else out.push({ key: "translate", tone: "warn", word: "Not translated", detail: codeWords(tr.code, tr.error) });
  }
  const c = s.cleanup;
  if (c) {
    // #73: the tone the server resolved — `Formal · Mail` on the strip, `… — built-in: Email · 2.4 s` opened; a
    // resolved Off is a neutral `Not cleaned` (the owner's choice; the status stays Pasted). Older takes: unchanged.
    const tw = toneWords(c, d);
    if (c.status === "ok" && tw) {
      const how = tw.plain ? "rules, no text model" : secOf(c.sec);
      out.push({ key: "cleanup", tone: "ok", word: "Cleaned up", detail: long ? `${tw.short} — ${[tw.why, how].filter(Boolean).join(" · ")}` : tw.short });
    } else if (c.status === "skipped") {
      const short = tw?.short ?? "Off";
      out.push({ key: "cleanup", tone: "off", word: "Not cleaned", detail: long ? `${short} — ${tw ? `${tw.why} — ` : ""}pasted as spoken` : short });
    } else if (c.status === "ok") out.push({ key: "cleanup", tone: "ok", word: "Cleaned up", detail: long ? [c.style, secOf(c.sec)].filter(Boolean).join(" · ") : c.style ?? "" });
    else if (c.status === "client-timeout") out.push({ key: "cleanup", tone: "warn", word: "Clean-up timed out", detail: secOf(c.sec) });
    else if (c.status === "refused") out.push({ key: "cleanup", tone: "warn", word: "Clean-up refused", detail: guardWords(c.reason) });
    else if (c.status === "failed") out.push({ key: "cleanup", tone: "warn", word: "Clean-up failed", detail: codeWords(c.code, c.error) });
    else out.push({ key: "cleanup", tone: "ok", word: "Kept as spoken", detail: long ? "your choice" : "" });
  }
  const p = s.paste;
  if (p) {
    const app = d.app?.name?.trim();
    if (p.status === "pasted") out.push({ key: "paste", tone: "ok", word: "Pasted", detail: app ? `into ${app}` : p.via ? `via ${VIA[p.via] ?? p.via}` : "" });
    else if (p.status === "copied") {
      const why = p.error?.trim() || (d.client === "mac" ? "Accessibility off" : "to the clipboard");
      out.push({ key: "paste", tone: "ok", word: "Copied", detail: long && d.client === "mac" && !p.error ? "Accessibility off — paste with ⌘V" : why });
    } else out.push({ key: "paste", tone: "warn", word: "Not pasted", detail: p.error?.trim() || (p.status === "denied" ? "paste was denied" : "paste failed") });
  }
  const rt = s.retranscribe;
  if (rt) {
    if (rt.status === "running") out.push({ key: "retranscribe", tone: "busy", word: "Re-transcribing", detail: modelName(rt.model) });
    else if (rt.status === "failed") out.push({ key: "retranscribe", tone: "warn", word: "Re-transcribe failed", detail: codeWords(rt.code, rt.error) });
    else if (long) out.push({ key: "retranscribe", tone: "ok", word: "Re-transcribed", detail: modelName(rt.model) });
  }
  return out;
}

/**
 * #74 §3.2 Steps: `✓ Heard Turbo · ✓ Edited Formal · ✓ Replaced in Mail` (strip), and the long form —
 * `Heard “make it formal” — Turbo · 0.6 s`, `Edited Formal — <model> · 2.1 s`, `Replaced in Mail with ⌘V — ⌘Z in
 * Mail brings the original back`.
 */
function editStepsOf(d: Dictation, long: boolean): StepView[] {
  const s = d.steps ?? ({} as Dictation["steps"]);
  const out: StepView[] = [];
  const t = s.transcribe;
  if (t) {
    const model = modelName(t.model ?? d.model);
    const heard = d.text?.spoken;
    if (t.status === "ok") {
      const detail = long ? [heard ? `“${heard}”` : "", [model, secOf(t.sec)].filter(Boolean).join(" · ")].filter(Boolean).join(" — ") : model;
      out.push({ key: "transcribe", tone: "ok", word: "Heard", detail });
    } else if (t.status === "running") out.push({ key: "transcribe", tone: "busy", word: "Transcribing", detail: model });
    else out.push({ key: "transcribe", tone: "bad", word: "Not heard", detail: codeWords(t.code, t.error) });
  }
  const e = s.edit;
  const op = opWord(e);
  if (e) {
    const tail = [e.model ?? "", secOf(e.sec)].filter(Boolean).join(" · ");
    if (e.status === "ok") {
      const how = [tail, e.via === "copy" ? "selection read with ⌘C" : ""].filter(Boolean).join(" · ");
      out.push({ key: "edit", tone: "ok", word: "Edited", detail: long ? [op, how].filter(Boolean).join(" — ") : op });
    } else if (e.status === "running") {
      out.push({ key: "edit", tone: "busy", word: "Editing", detail: long ? [op, e.model ?? ""].filter(Boolean).join(" — ") : op });
    } else {
      const why = editWhy(e);
      const bad = e.status === "failed" || e.code === "no_text_model";
      out.push({ key: "edit", tone: bad ? "bad" : "warn", word: "Not edited", detail: long ? [why, [op, tail].filter(Boolean).join(" · ")].filter(Boolean).join(" — ") : why });
    }
  }
  const p = s.paste;
  const app = d.app?.name?.trim();
  if (e?.kept_original || p?.status === "copied") {
    const why = editCopiedWhy(d);
    out.push({ key: "paste", tone: "ok", word: "Copied", detail: long ? `${why} — the selection was left as it was` : why });
  } else if (p?.status === "pasted") {
    const via = p.via ? VIA[p.via] ?? p.via : "";
    const where = app ? `in ${app}` : "over the selection";
    const detail = long ? `${where}${via ? ` with ${via}` : ""} — ${undoKey(d)}${app ? ` in ${app}` : ""} brings the original back` : where;
    out.push({ key: "paste", tone: "ok", word: "Replaced", detail });
  } else if (p) {
    out.push({ key: "paste", tone: "warn", word: "Not pasted", detail: p.error?.trim() || (p.status === "denied" ? "paste was denied" : "paste failed") });
  }
  const rt = s.retranscribe;
  if (rt) {
    if (rt.status === "running") out.push({ key: "retranscribe", tone: "busy", word: "Re-transcribing", detail: modelName(rt.model) });
    else if (rt.status === "failed") out.push({ key: "retranscribe", tone: "warn", word: "Re-transcribe failed", detail: codeWords(rt.code, rt.error) });
    else if (long) out.push({ key: "retranscribe", tone: "ok", word: "Re-transcribed", detail: `${modelName(rt.model)} · the instruction only` });
  }
  return out;
}

// ---------------------------------------------------------------- the details' texts
export interface TextRow {
  key: "spoken" | "translated" | "cleaned" | "instruction" | "original" | "result" | "question" | "understood" | "answer";
  label: string;
  text: string | null;
  /** This is the text that reached the cursor (the green `pasted` tag). */
  pasted: boolean;
  /** Why there is no text (shown in its place, muted). */
  note: string;
  /** #74: the Result's tag — `replaced` (green, it is in the document) or `copied` (neutral). */
  tag?: "replaced" | "copied";
  /** #74: the operation tag after the Instruction (`Formal`). */
  op?: string;
  /** #74: the row has no Copy (the Instruction). */
  noCopy?: boolean;
  /** #74: the Copy button's accessible name (`Copy the original`). */
  copyLabel?: string;
  /** #75: what Copy copies when it isn't the shown text (the question without its quotes). */
  copyValue?: string;
  /** #75: the intent tag after the question (`Summarise`, teal). */
  intent?: string;
  /** #75: the answer used a cloud Text model — the provider named in the privacy note under it. */
  cloud?: string;
  /** #75: the answer keeps its line breaks and bullets (pre-line). */
  pre?: boolean;
}

/** Spec §2 Details: Spoken (· language) · Translated · <target> · Cleaned up, each with why a missing one is missing. */
export function textRowsOf(d: Dictation): TextRow[] {
  if (d.mode === "edit") return editTextRowsOf(d);
  if (d.mode === "assistant") return assistantTextRowsOf(d);
  const s = d.steps ?? ({} as Dictation["steps"]);
  const t = d.text;
  const rows: TextRow[] = [];
  const failed = s.transcribe?.status === "failed";
  const lang = d.language ? langLabel(d.language) : null;
  rows.push({
    key: "spoken",
    label: d.mode === "translate" && lang ? `Spoken · ${lang}` : "Spoken",
    text: t?.spoken ?? null,
    pasted: t?.delivered === "spoken",
    note: failed ? `nothing — ${codeWords(s.transcribe?.code, s.transcribe?.error)}` : "no speech was heard",
  });
  if (d.mode === "translate") {
    const tr = s.translate;
    rows.push({
      key: "translated",
      label: `Translated · ${targetName(d.target ?? "en")}`,
      text: t?.translated ?? null,
      pasted: t?.delivered === "translated",
      note: tr?.status === "failed" ? `not translated — ${codeWords(tr.code, tr.error)}` : tr?.status === "skipped" ? "already in that language" : "not translated",
    });
  }
  const c = s.cleanup;
  if (!failed && (d.mode === "dictate" || c || t?.cleaned)) {
    const note =
      c?.status === "client-timeout" ? `not cleaned — timed out${c.sec ? ` after ${secOf(c.sec)}` : ""}`
      : c?.status === "refused" ? `not cleaned — refused: ${guardWords(c.reason)}`
      : c?.status === "failed" ? `not cleaned — ${codeWords(c.code, c.error)}`
      : c?.status === "as-spoken" ? "not cleaned — you chose as spoken"
      : c?.status === "skipped" ? `not cleaned — ${toneNote(c, d)}`
      : "clean-up was off";
    rows.push({ key: "cleaned", label: "Cleaned up", text: t?.cleaned ?? null, pasted: t?.delivered === "cleaned", note });
  }
  return rows;
}

/** #74 §3.2 opened: Instruction (+ op tag) · Original + Copy · Result + `replaced`/`copied` + Copy (or why not). */
function editTextRowsOf(d: Dictation): TextRow[] {
  const s = d.steps ?? ({} as Dictation["steps"]);
  const t = d.text;
  const e = s.edit;
  const instr = t?.instruction ?? t?.spoken ?? null;
  const failed = s.transcribe?.status === "failed";
  const rows: TextRow[] = [
    {
      key: "instruction",
      label: "Instruction",
      text: instr ? `“${instr}”` : null,
      pasted: false,
      note: failed ? `nothing heard — ${codeWords(s.transcribe?.code, s.transcribe?.error)}` : "no instruction heard",
      op: opWord(e) || undefined,
      noCopy: true,
    },
    { key: "original", label: "Original", text: t?.original ?? null, pasted: false, note: "the selected text wasn't kept", copyLabel: "Copy the original" },
  ];
  const result = editOk(e) ? t?.edited ?? null : null;
  const after = rerunAfterPaste(d);
  const tag: TextRow["tag"] = !result || after ? undefined : e?.kept_original || s.paste?.status === "copied" ? "copied" : s.paste?.status === "pasted" ? "replaced" : undefined;
  const note =
    editRunning(e) ? "editing…"
    : editOk(e) ? "the result wasn't kept"
    : failed || !instr ? "not changed — no instruction heard"
    : `not changed — ${editWhy(e)}`;
  rows.push({ key: "result", label: "Result", text: result, pasted: false, note, tag, copyLabel: "Copy the result" });
  return rows;
}

function toneNote(c: NonNullable<Dictation["steps"]["cleanup"]>, d: Dictation): string {
  const tw = toneWords(c, d);
  return tw ? `${tw.short} (${tw.why})` : "Off for this app";
}

/**
 * #73 phone: the tone word that joins the meta line after the app (`Mail · Formal · Mac · …`) — the clean-up's tone,
 * else the translation's; "" on an older take or a step that didn't run.
 */
export function toneMetaOf(d: Dictation): string {
  if (d.mode === "edit" || d.mode === "assistant") return "";
  const c = d.steps?.cleanup;
  if (c && (c.status === "ok" || c.status === "skipped")) {
    const tw = toneWords(c, d);
    if (tw) return tw.tone;
  }
  const tr = d.steps?.translate;
  if (tr?.status === "ok") return toneWords(tr, d)?.tone ?? "";
  return "";
}

/** #77: the prefix the server gives a paired key's name (`Whisper Dictate — Studio Mac`). */
export const PAIRED_PREFIX = "Whisper Dictate — ";

/** #77-4: the device word on an entry (`Studio Mac` from `Whisper Dictate — Studio Mac`); null keeps Mac / Linux. */
export function deviceOf(device: string | null | undefined): { short: string; full: string; paired: boolean } | null {
  const full = (device ?? "").trim();
  if (!full) return null;
  const paired = full.startsWith(PAIRED_PREFIX);
  const short = paired ? full.slice(PAIRED_PREFIX.length).trim() || full : full;
  return { short, full, paired };
}

/** The `Take` line: `Slack · Whisper Dictate 0.1.0 on Mac · 4.8 s audio` (+ audio deleted, + tries). */
export function takeLine(d: Dictation, audioNote: string): string {
  // #75: a question is often asked with no app in front — `No app` rather than `Unknown app`
  const app = d.mode === "assistant" && !d.app?.name?.trim() ? "No app" : appOf(d);
  const parts = [app, `Whisper Dictate${d.client_version ? ` ${d.client_version}` : ""} on ${clientName(d.client)}`];
  const audio = d.mode === "edit" ? "instruction audio" : d.mode === "assistant" ? "question audio" : "audio";
  if (d.audio_sec != null) parts.push(`${secOf(d.audio_sec)} ${audio}`);
  if (!d.audio_available) parts.push(audioNote);
  if (d.attempts > 1) parts.push(`${d.attempts} tries`);
  if (d.text?.truncated) parts.push("text cut at 20 000 characters");
  return parts.join(" · ");
}

/**
 * The text a row's Copy copies (cleaned ?? translated ?? spoken), computed when an older answer has no `copy`.
 * #74: an edit copies what the document says now — the result, else the original (never the instruction).
 */
export const copyTextOf = (d: Dictation): string | null =>
  d.mode === "edit"
    ? d.text?.copy ?? d.text?.edited ?? d.text?.original ?? null
    : d.mode === "assistant"
      ? // #75-1 A: the answer is the headline and what Copy copies; no answer → the question
        d.text?.copy ?? d.text?.answer ?? questionOf(d)
      : d.text?.copy ?? d.text?.cleaned ?? d.text?.translated ?? d.text?.spoken ?? null;

/** #74: the edit's instruction for the meta chip and the Re-run edit box (the replacement one after a re-run). */
export const instructionOf = (d: Dictation): string | null => (d.mode === "edit" ? d.text?.instruction ?? d.text?.spoken ?? null : null);

/** #74: the same take drawn as "Editing" while the console's Re-run edit is out (the old result stays on screen). */
export function withEditing(d: Dictation, model?: string | null): Dictation {
  const e = d.steps?.edit;
  return { ...d, steps: { ...d.steps, edit: { ...(e ?? { at: d.updated_at }), status: "running", model: model ?? e?.model ?? null } } };
}

/** A take is still being worked on: no re-run, re-clean or delete (the backend answers 409 running). */
export const isBusy = (d: Dictation) =>
  d.status === "running" || d.steps?.retranscribe?.status === "running" || d.steps?.transcribe?.status === "running" || assistantPending(d.steps?.assistant);

// ---------------------------------------------------------------- Re-transcribe… (model choice)
export interface RetxChoice {
  key: ModelKey;
  label: string;
  /** Why it can't run this take (the option is disabled and says so); null = it can. */
  why: string | null;
}

const RETX_LABEL: Record<string, string> = {
  cohere: "Cohere Transcribe 2 · most accurate",
  turbo: "Turbo · fast",
  "turbo-ar": "Turbo · Arabic dialects · Arabic only",
};

/**
 * Spec §2 Re-transcribe…: local models only, the same checks as Compare (the backend 409s the rest) — not
 * downloaded, Arabic only on a take that isn't Arabic, a translate take on Turbo · Arabic dialects, Cohere on a
 * take under 4 s. Cohere is listed only when the worker offers it. `installed` / `offered` come from the worker's
 * model list; an unknown list (not read yet) greys nothing out — the backend still checks.
 */
export function retranscribeChoices(
  d: Pick<Dictation, "language" | "mode"> & Partial<Pick<Dictation, "audio_sec">>,
  models: { key: ModelKey; installed?: boolean; offered?: boolean }[],
  turboAr = false,
): RetxChoice[] {
  const known = models.length > 0;
  const row = (k: ModelKey) => models.find((m) => m.key === k);
  const keys: ModelKey[] = row(COHERE)?.offered ? [COHERE, "turbo"] : ["turbo"];
  if (turboAr) keys.push("turbo-ar");
  const lang = d.language ? langLabel(d.language) : null;
  return keys.map((k) => {
    let why: string | null = null;
    // Cohere translates by re-transcribing, then the text model (server-side)
    if (d.mode === "translate" && k !== COHERE && MODELS[k].translates === false) why = "can't translate";
    else if (k === COHERE && d.audio_sec != null && d.audio_sec < 4) why = "too short (under 4 s)";
    else if (isArabicOnly(k) && d.language !== "ar") why = lang ? `Arabic only — this take is ${lang}` : "Arabic only — this take's language isn't known";
    else if (known && k !== "turbo-ar" && !row(k)?.installed) why = "not downloaded";
    return { key: k, label: RETX_LABEL[k] ?? MODELS[k].label, why };
  });
}

/** Owner (28 Dec): Re-transcribe defaults to Cohere (installed, take ≥ 4 s), else Turbo, else the first that can. */
export function defaultRetxModel(choices: RetxChoice[]): ModelKey {
  const ok = choices.filter((c) => !c.why);
  return ok.find((c) => c.key === COHERE)?.key ?? ok.find((c) => c.key === "turbo")?.key ?? ok[0]?.key ?? "turbo";
}

/** The console's words for an `/api/dictations` refusal (`ApiError.body.code`). */
export function dictationErrorText(code: string | null | undefined, fallback: string, audioNote = "the audio was deleted by retention"): string {
  switch (code) {
    case "audio_gone": return `Can't re-transcribe: ${audioNote}.`;
    case "running": return "It's still running — wait for it to finish, then try again.";
    case "english_only": return "That model is English only — pick another one.";
    case "language_unsupported": return "That model can't transcribe this language — pick another one.";
    case "task_unsupported": return "That model can't translate — pick another one.";
    case "model_not_installed": return "That model isn't downloaded on this worker yet.";
    case "no_text_model": return "No local text model is set up for clean-up (System → Text & documents).";
    case "no_text": return "There's no text to clean up.";
    case "dictionary_echo": return "The text model read the word list back — nothing was changed.";
    case "model_failed": return "The text model failed — nothing was changed.";
    case "timeout": return "The clean-up timed out — nothing was changed.";
    case "cloud_not_allowed": return "Dictations only run on local workers.";
    case "unknown_worker": return "That worker is unknown or switched off.";
    case "history_clearing": return "History is being cleared — try again in a moment.";
    case "not_found": return "This dictation was deleted.";
    // #74 Re-run edit
    case "not_an_edit": return "That isn't an edit — try “make it shorter”.";
    case "instruction_required": return "Say or type how to change the text first.";
    case "instruction_too_long": return "That instruction is too long (500 characters at most).";
    case "original_gone": return "The original text wasn't kept, so the edit can't run again.";
    case "mode_unsupported": return "That doesn't work on this kind of dictation.";
    case "bad_target": return "That language isn't one the text model knows — try another.";
    case "text_too_long": return "The original is too long to edit (20 000 characters at most).";
    default: return fallback;
  }
}

export const errorCode = (e: unknown): string | null => {
  const b = (e as { body?: unknown } | null)?.body as { code?: unknown } | null | undefined;
  return b && typeof b.code === "string" ? b.code : null;
};

/** #74: a Re-run edit refusal in words (the clean-up words don't fit: "The clean-up timed out" would be wrong). */
export function editErrorText(code: string | null | undefined, fallback: string): string {
  switch (code) {
    case "timeout": return "The edit took too long — nothing was changed.";
    case "model_failed": return "The text model failed — nothing was changed.";
    case "no_text_model": return "No local text model is set up — set one up in System → Text model.";
    default: return dictationErrorText(code, fallback);
  }
}

// ---------------------------------------------------------------- #75 assistant entries (P8.1 item 4)
type AssistantStepT = NonNullable<Dictation["steps"]["assistant"]>;

/** #75 §3.2: the intent in words (`Summarise`, `Copy transcript`, `Not supported`); "" = not known yet. */
const INTENT_WORD: Record<string, string> = {
  summarise: "Summarise",
  ask: "Ask",
  copy_transcript: "Copy transcript",
  translate_transcript: "Translate",
  documents: "Documents",
  open: "Open",
  record: "Record",
  speak: "Read aloud",
  status: "Status",
  help: "Help",
  none: "Not supported",
};
export const intentWord = (intent: string | null | undefined): string => (intent ? INTENT_WORD[intent] ?? intent.replace(/[_-]/g, " ") : "");

/** The spoken question (the entry's `command`, else its spoken text). */
export const questionOf = (d: Dictation): string | null => (d.mode === "assistant" ? d.text?.command ?? d.text?.spoken ?? null : null);

/** The answer's text, or null when there is none (refused, declined, failed, still asking). */
export const answerOf = (d: Dictation): string | null => (d.mode === "assistant" ? d.text?.answer?.trim() || null : null);

/** The task is still out: running, or waiting for the owner's yes/no or pick in the Mac/Linux app. */
export const assistantPending = (a: AssistantStepT | null | undefined): boolean =>
  a?.status === "running" || a?.status === "confirm" || a?.status === "choose";

/** Owner A2: the Text model may be a cloud one — the answer then carries the cloud tag and the privacy note. */
export const assistantCloud = (a: AssistantStepT | null | undefined): boolean => a?.cloud === true || a?.engine === "cloud";
/** Who answered in the cloud: the provider when the entry names one, else the model (the contract carries only that). */
export const providerOf = (a: AssistantStepT | null | undefined): string => a?.provider?.trim() || a?.model?.trim() || "the cloud provider";

/** What the user did with the answer: the newest of the contract's `client[]` (a single string is read too). */
export function outcomeOf(a: AssistantStepT | null | undefined): string | null {
  const c = a?.client;
  if (Array.isArray(c)) {
    const last = c.filter((x) => typeof x === "string" && x !== "dismissed").pop();
    return last ?? (c.includes("dismissed") ? "dismissed" : null);
  }
  return typeof c === "string" ? c : null;
}
const hasOutcome = (a: AssistantStepT | undefined, o: string) => (Array.isArray(a?.client) ? a.client.includes(o) : a?.client === o);

const declined = (a: AssistantStepT | undefined) => a?.status === "declined" || hasOutcome(a, "declined");
const answered = (a: AssistantStepT | undefined) => a?.status === "ok" || a?.status === "chosen";
const expired = (a: AssistantStepT | undefined) => a?.status === "expired" || a?.status === "client-timeout" || a?.code === "expired";
const timedOut = (a: AssistantStepT | undefined) => a?.status === "timeout" || a?.code === "timeout";

/** What the client did with an answer, as the status reason (`you copied the answer`). */
const CLIENT_WHY: Record<string, string> = { copied: "you copied the answer", opened: "opened in the browser", spoken: "read aloud", confirmed: "you said yes" };
const CLIENT_STEP: Record<string, [string, string]> = { copied: ["Copied", "you copied the answer"], opened: ["Opened", "opened in the browser"], spoken: ["Read aloud", "read aloud"] };

/** What the server asked before going on (the `Waiting for you` reason). */
function waitingAsk(a: AssistantStepT): string {
  if (a.status === "choose") return "Which recording?";
  if (a.intent === "documents") return "Generate documents?";
  if (a.intent === "summarise") return "Summarise a long recording?";
  return "Go ahead?";
}

/** `summarising part 2 of 4` → [`Summarising`, `part 2 of 4`]. */
function progressWords(a: AssistantStepT): [string, string] {
  const step = a.progress?.step?.trim();
  if (!step) return ["Asking", a.model ?? ""];
  const [first, ...rest] = step.split(/\s+/);
  return [first.charAt(0).toUpperCase() + first.slice(1), rest.join(" ")];
}

/** Why an assistant entry has no answer, a few words (the status reason / the strip's detail). */
function notAnsweredWhy(a: AssistantStepT | undefined): { tone: "warn" | "bad"; word: string; why: string; short: string; long: string } {
  if (!a) return { tone: "warn", word: "Not answered", why: "no answer came back", short: "no answer", long: "no answer came back from the app" };
  if (a.code === "no_text_model") return { tone: "bad", word: "Failed", why: "needs a text model", short: "no text model", long: "needs a text model — set one in Text model" };
  if (timedOut(a)) return { tone: "bad", word: "Failed", why: `took too long${a.sec ? ` (${Math.round(a.sec)} s)` : ""}`, short: "took too long", long: "the answer took too long — nothing changed" };
  if (a.status === "refused" || a.intent === "none") {
    if (a.code === "not_understood") return { tone: "warn", word: "Not answered", why: "didn't understand the question", short: "not understood", long: "the assistant didn't understand the question" };
    if (a.code === "no_match") return { tone: "warn", word: "Not answered", why: "no recording has that name", short: "no match", long: "no recording has that name" };
    return { tone: "warn", word: "Refused", why: "not something the assistant does", short: "not supported", long: "not something the assistant does — it answers about your recordings, dictations and this app" };
  }
  if (a.code === "no_choice") return { tone: "warn", word: "Not answered", why: "several recordings matched · none picked", short: "no recording picked", long: "several recordings matched; the question closed before one was picked" };
  if (expired(a)) return { tone: "warn", word: "Not answered", why: "the question expired", short: "expired", long: "the question expired before it was answered" };
  if (a.status === "cancelled") return { tone: "warn", word: "Not answered", why: "you stopped it", short: "stopped", long: "you stopped it — nothing changed" };
  if (a.code === "no_provider") return { tone: "bad", word: "Failed", why: "no document provider", short: "no provider", long: "no document provider is set up — add one in Documents" };
  const w = codeWords(a.code, a.error);
  return { tone: "bad", word: "Failed", why: w, short: w, long: w };
}

/**
 * #75 §3.2 Status: Answered / Declined / Refused / Not answered / Failed / Asking / Waiting for you, with the reason.
 * Transcribing / Re-transcribing are the shared words (statusOf handles them first).
 */
function assistantStatusOf(d: Dictation): DictationStatusView {
  const a = d.steps?.assistant;
  const t = d.steps?.transcribe;
  if (a?.status === "running") return { tone: "busy", word: "Asking", why: a.progress?.step?.trim() || `on ${a.model || "the text model"}` };
  if (a?.status === "confirm" || a?.status === "choose") {
    return { tone: "busy", word: "Waiting for you", why: `${waitingAsk(a)} — answer in the ${clientName(d.client) === "Other" ? "dictation" : clientName(d.client)} app` };
  }
  if (t?.status === "failed" || d.status === "failed" || !questionOf(d)) {
    const why = t?.status === "failed" && t.code && t.code !== "failed" && t.code !== "no_speech" ? codeWords(t.code, t.error) : "no question heard";
    return { tone: "bad", word: "Failed", why };
  }
  if (declined(a)) return { tone: "warn", word: "Declined", why: "you said no · nothing was sent" };
  if (answered(a)) {
    const o = outcomeOf(a);
    return { tone: "ok", word: "Answered", why: (o && CLIENT_WHY[o]) || "" };
  }
  const n = notAnsweredWhy(a);
  return { tone: n.tone, word: n.word, why: n.why };
}

/** The target named in the understood line (`Summarise “Weekly sync” (10 Nov, 42 min)` → `Weekly sync`). */
export function understoodTarget(understood: string | null | undefined): string {
  const m = understood ? /[“"«]([^”"»]+)[”"»]/.exec(understood) : null;
  return m ? m[1].trim() : "";
}

/**
 * #75 §3.2 Steps: `✓ Heard Turbo · ✓ Understood Summarise · Weekly sync · ✓ Answered sample-7b-instruct · ✓ Copied`
 * (strip), and the long form — `Heard “…” — Turbo · 0.6 s`, `Understood <line> — matched a known command`,
 * `Answered <model> · local · 6.8 s` (cloud: `<provider> · <model> · cloud · 4.1 s`), `Copied you copied the answer —
 * in the Mac app`.
 */
function assistantStepsOf(d: Dictation, long: boolean): StepView[] {
  const s = d.steps ?? ({} as Dictation["steps"]);
  const out: StepView[] = [];
  const t = s.transcribe;
  if (t) {
    const model = modelName(t.model ?? d.model);
    const q = questionOf(d);
    if (t.status === "ok") {
      const detail = long ? [q ? `“${q}”` : "", [model, secOf(t.sec)].filter(Boolean).join(" · ")].filter(Boolean).join(" — ") : model;
      out.push({ key: "transcribe", tone: "ok", word: "Heard", detail });
    } else if (t.status === "running") out.push({ key: "transcribe", tone: "busy", word: "Transcribing", detail: model });
    else out.push({ key: "transcribe", tone: "bad", word: "Not heard", detail: t.code === "no_speech" ? "no question heard" : codeWords(t.code, t.error) });
  }
  const a = s.assistant;
  if (a) {
    const iw = intentWord(a.intent);
    if (a.intent && a.intent !== "none") {
      const tgt = a.intent !== "ask" ? understoodTarget(a.understood) : "";
      const how = a.source === "model" ? "picked by the text model" : a.source === "pattern" ? "matched a known command" : "";
      const detail = long ? [a.understood?.trim() || iw, how].filter(Boolean).join(" — ") : [iw, tgt].filter(Boolean).join(" · ");
      out.push({ key: "understood", tone: "ok", word: "Understood", detail });
    }
    const cloud = assistantCloud(a);
    if (a.status === "running") {
      const [w, rest] = progressWords(a);
      out.push({ key: "answer", tone: "busy", word: w, detail: long ? [rest, a.model ?? ""].filter(Boolean).join(" — ") : rest });
    } else if (a.status === "confirm" || a.status === "choose") {
      out.push({
        key: "answer",
        tone: "busy",
        word: "Waiting",
        detail: long ? `${waitingAsk(a)} — answer in the ${clientName(d.client)} app` : a.status === "choose" ? "for your pick" : "for your yes or no",
      });
    } else if (declined(a)) {
      out.push({ key: "answer", tone: "warn", word: "Declined", detail: long ? "you said no — nothing was sent" : "nothing was sent" });
    } else if (answered(a)) {
      if (a.model) {
        const by = cloud && a.provider?.trim() ? `${a.provider.trim()} · ${a.model}` : a.model;
        const detail = long ? [by, cloud ? "cloud" : "local", secOf(a.sec)].filter(Boolean).join(" · ") : cloud ? `${providerOf(a)} (cloud)` : a.model;
        out.push({ key: "answer", tone: "ok", word: "Answered", detail, ...(cloud ? { cloud: true } : {}) });
      } else {
        out.push({ key: "answer", tone: "ok", word: "Answered", detail: long ? ["no model needed", secOf(a.sec)].filter(Boolean).join(" · ") : "no model needed" });
      }
      const o = outcomeOf(a);
      const c = o ? CLIENT_STEP[o] : undefined;
      if (c) out.push({ key: "client", tone: "ok", word: c[0], detail: long ? `${c[1]} — in the ${clientName(d.client)} app` : "" });
    } else {
      const n = notAnsweredWhy(a);
      const word = n.word === "Refused" ? "Refused" : "Not answered";
      out.push({ key: "answer", tone: n.tone, word, detail: long ? n.long : n.short });
    }
  }
  const rt = s.retranscribe;
  if (rt) {
    if (rt.status === "running") out.push({ key: "retranscribe", tone: "busy", word: "Re-transcribing", detail: modelName(rt.model) });
    else if (rt.status === "failed") out.push({ key: "retranscribe", tone: "warn", word: "Re-transcribe failed", detail: codeWords(rt.code, rt.error) });
    else if (long) out.push({ key: "retranscribe", tone: "ok", word: "Re-transcribed", detail: `${modelName(rt.model)} · the question only` });
  }
  return out;
}

/** Why there is no answer, as the muted sentence in the Answer row. */
export function noAnswerText(d: Dictation): string {
  const a = d.steps?.assistant;
  const app = clientName(d.client) === "Other" ? "dictation" : clientName(d.client);
  if (d.steps?.transcribe?.status === "failed" || !questionOf(d)) return "No answer — no question was heard.";
  if (!a) return "No answer came back.";
  if (a.status === "running") return "Asking…";
  if (a.status === "confirm") return `Waiting for your yes or no in the ${app} app.`;
  if (a.status === "choose") return `Waiting for you to pick a recording in the ${app} app.`;
  if (declined(a)) return "No answer — you said no, so nothing was sent.";
  if (answered(a)) return "Done — there was nothing to show.";
  if (a.code === "no_text_model") return "No answer — the assistant needs a text model for that.";
  if (timedOut(a)) return "No answer — it took too long. Nothing changed.";
  if (a.status === "refused" || a.intent === "none") {
    if (a.code === "not_understood") return "No answer — the assistant didn't understand. Try “summarise my last recording”, or say “help”.";
    if (a.code === "no_match") return `No answer — ${understoodTarget(a.understood) ? `no recording is called “${understoodTarget(a.understood)}”` : "no recording has that name"}.`;
    return "I can't do that. Try “summarise my last recording”, or say “help”.";
  }
  if (a.code === "no_choice") return "No answer — several recordings matched and none was picked.";
  if (expired(a)) return "No answer — the question expired before it was answered.";
  if (a.status === "cancelled") return "No answer — you stopped it.";
  return `No answer — ${codeWords(a.code, a.error)}.`;
}

/** #75 §3.2 opened: You asked (+ intent tag + Copy) · Understood · Answer + Copy (+ the cloud note) — or why not. */
function assistantTextRowsOf(d: Dictation): TextRow[] {
  const a = d.steps?.assistant;
  const q = questionOf(d);
  const ans = answerOf(d);
  const failed = d.steps?.transcribe?.status === "failed";
  const iw = intentWord(a?.intent);
  return [
    {
      key: "question",
      label: "You asked",
      text: q ? `“${q}”` : null,
      pasted: false,
      note: failed ? `nothing heard — ${codeWords(d.steps?.transcribe?.code, d.steps?.transcribe?.error)}` : "no question heard",
      intent: iw || undefined,
      copyLabel: "Copy the question",
      copyValue: q ?? undefined,
    },
    { key: "understood", label: "Understood", text: a?.understood?.trim() || (iw ? iw : null), pasted: false, note: assistantPending(a) ? "…" : "not understood", noCopy: true },
    {
      key: "answer",
      label: "Answer",
      text: ans,
      pasted: false,
      note: noAnswerText(d),
      copyLabel: "Copy the answer",
      pre: true,
      ...(ans && assistantCloud(a) ? { cloud: providerOf(a) } : {}),
    },
  ];
}

/** A source / open path the console may follow: only its own `/#/…` routes (never a URL from elsewhere). */
export function safeConsolePath(path: string | null | undefined): string | null {
  if (!path) return null;
  const p = path.trim();
  const hash = p.startsWith("/#/") ? p.slice(1) : p.startsWith("#/") ? p : null;
  return hash && !/[\s<>"']/.test(hash) ? hash : null;
}

/** #75: the entry's links that are safe console paths, in order (Sources and Open “<target>”). */
export function linksOf(d: Dictation): { href: string; label: string }[] {
  const out: { href: string; label: string }[] = [];
  for (const l of d.links?.length ? d.links : d.steps?.assistant?.links ?? []) {
    const href = safeConsolePath(l?.path);
    if (href && l.label?.trim()) out.push({ href, label: l.label.trim() });
  }
  const tgt = d.steps?.assistant?.target_job_id;
  if (!out.length && tgt) out.push({ href: `#/job/${encodeURIComponent(tgt)}`, label: understoodTarget(d.steps?.assistant?.understood) || "the recording" });
  return out;
}

/** The same entry drawn as "Asking" while the console's Ask again is out (the old answer stays on screen). */
export function withAsking(d: Dictation, model?: string | null): Dictation {
  const a = d.steps?.assistant;
  return { ...d, steps: { ...d.steps, assistant: { ...(a ?? { at: d.updated_at }), status: "running", progress: null, model: model ?? a?.model ?? null } } };
}

/** #75: an Ask again / confirm refusal in words. */
export function assistantErrorText(code: string | null | undefined, fallback: string): string {
  switch (code) {
    case "no_text_model": return "The assistant needs a text model for that — set one up in System → Text & documents → Text model.";
    case "assistant_off": return "The assistant is off — turn it on in System → Machines & models → Assistant.";
    case "no_provider": return "No document provider is set up — add one in System → Text & documents → Documents.";
    case "timeout": return "The answer took too long — nothing changed.";
    case "model_failed": return "The text model failed — nothing changed.";
    case "text_required": return "Say or type a question first.";
    case "text_too_long": return "That question is too long (500 characters at most).";
    case "expired":
    case "unknown_token": return "That question expired — ask again.";
    case "used": return "That was already answered — ask again for a new one.";
    case "mode_unsupported": return "That doesn't work on an assistant entry.";
    default: return dictationErrorText(code, fallback);
  }
}
