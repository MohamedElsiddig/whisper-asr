/**
 * #72 (owner-approved 9 Nov, option B): the Dictation page's words and rules, kept out of React so every row of the
 * spec's table (design/whisper-ui/mockups/p72-dictation-history.md §2) is unit-tested.
 *
 * Only types are imported from the API, and nothing from the router (the router imports this file).
 */
import type { Dictation, DictationClient, DictationMode, DictationQuery, DictationStatus, ModelKey } from "../api/types";
import type { ChipTone } from "./health";
import { MONTHS, fmtTimeHM, langLabel } from "./format";
import { MODELS, isArabicOnly, isEnglishOnly, modelKeyOf } from "./models";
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
export const DICTATION_MODES: readonly { value: DictationFilters["mode"]; label: string }[] = [
  { value: "", label: "Dictate and translate" },
  { value: "dictate", label: "Dictate" },
  { value: "translate", label: "Translate" },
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

export const modeOf = (d: Pick<Dictation, "mode" | "target">) => (d.mode === "translate" ? `Translate → ${targetName(d.target ?? "en")}` : "Dictate");

/** `6.2 s` (one decimal; whole seconds keep `.0` off). */
export function secOf(s: number | null | undefined): string {
  if (s == null || !isFinite(s)) return "";
  const r = Math.round(s * 10) / 10;
  return `${r} s`;
}

/** The model's short console name (`Turbo`, `Large-v3`, …), or the backend's own string. */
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

// ---------------------------------------------------------------- steps (icon + word + detail)
/** `off`: a neutral dash — the owner's own choice (#73: a tone rule set to Off), never a warning. */
export type StepTone = "ok" | "warn" | "bad" | "busy" | "off";
export interface StepView {
  key: string;
  tone: StepTone;
  word: string;
  detail: string;
}

/**
 * Spec §2 Steps: one line per step that ran — skipped steps are not shown. `long` is the details list (model and
 * seconds); the row's strip is the short form.
 */
export function stepsOf(d: Dictation, long = false): StepView[] {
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

// ---------------------------------------------------------------- the details' texts
export interface TextRow {
  key: "spoken" | "translated" | "cleaned";
  label: string;
  text: string | null;
  /** This is the text that reached the cursor (the green `pasted` tag). */
  pasted: boolean;
  /** Why there is no text (shown in its place, muted). */
  note: string;
}

/** Spec §2 Details: Spoken (· language) · Translated · <target> · Cleaned up, each with why a missing one is missing. */
export function textRowsOf(d: Dictation): TextRow[] {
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

function toneNote(c: NonNullable<Dictation["steps"]["cleanup"]>, d: Dictation): string {
  const tw = toneWords(c, d);
  return tw ? `${tw.short} (${tw.why})` : "Off for this app";
}

/**
 * #73 phone: the tone word that joins the meta line after the app (`Mail · Formal · Mac · …`) — the clean-up's tone,
 * else the translation's; "" on an older take or a step that didn't run.
 */
export function toneMetaOf(d: Dictation): string {
  const c = d.steps?.cleanup;
  if (c && (c.status === "ok" || c.status === "skipped")) {
    const tw = toneWords(c, d);
    if (tw) return tw.tone;
  }
  const tr = d.steps?.translate;
  if (tr?.status === "ok") return toneWords(tr, d)?.tone ?? "";
  return "";
}

/** The `Take` line: `Slack · Whisper Dictate 0.1.0 on Mac · 4.8 s audio` (+ audio deleted, + tries). */
export function takeLine(d: Dictation, audioNote: string): string {
  const parts = [appOf(d), `Whisper Dictate${d.client_version ? ` ${d.client_version}` : ""} on ${clientName(d.client)}`];
  if (d.audio_sec != null) parts.push(`${secOf(d.audio_sec)} audio`);
  if (!d.audio_available) parts.push(audioNote);
  if (d.attempts > 1) parts.push(`${d.attempts} tries`);
  if (d.text?.truncated) parts.push("text cut at 20 000 characters");
  return parts.join(" · ");
}

/** The text a row's Copy copies (cleaned ?? translated ?? spoken), computed when an older answer has no `copy`. */
export const copyTextOf = (d: Dictation): string | null => d.text?.copy ?? d.text?.cleaned ?? d.text?.translated ?? d.text?.spoken ?? null;

/** A take is still being worked on: no re-run, re-clean or delete (the backend answers 409 running). */
export const isBusy = (d: Dictation) => d.status === "running" || d.steps?.retranscribe?.status === "running" || d.steps?.transcribe?.status === "running";

// ---------------------------------------------------------------- Re-transcribe… (model choice)
export interface RetxChoice {
  key: ModelKey;
  label: string;
  /** Why it can't run this take (the option is disabled and says so); null = it can. */
  why: string | null;
}

const RETX_LABEL: Record<string, string> = {
  "large-v3": "Large-v3 · most accurate",
  turbo: "Turbo · fast",
  "parakeet-v2": "Parakeet v2 · English only",
  "turbo-ar": "Turbo · Arabic dialects · Arabic only",
};

/**
 * Spec §2 Re-transcribe…: local models only, the same checks as Compare (the backend 409s the rest) — not
 * downloaded, English only on a take that isn't English, Arabic only on one that isn't Arabic, a translate take on a
 * model that can't translate. `installed` / `offered` come from the worker's model list; an unknown list (not read
 * yet) greys nothing out — the backend still checks.
 */
export function retranscribeChoices(
  d: Pick<Dictation, "language" | "mode">,
  models: { key: ModelKey; installed?: boolean; offered?: boolean }[],
  turboAr = false,
): RetxChoice[] {
  const known = models.length > 0;
  const row = (k: ModelKey) => models.find((m) => m.key === k);
  const keys: ModelKey[] = ["large-v3", "turbo"];
  if (!known || row("parakeet-v2")?.offered) keys.push("parakeet-v2");
  if (turboAr) keys.push("turbo-ar");
  const lang = d.language ? langLabel(d.language) : null;
  return keys.map((k) => {
    let why: string | null = null;
    if (d.mode === "translate" && MODELS[k].translates === false) why = "can't translate";
    else if (isEnglishOnly(k) && d.language !== "en") why = lang ? `English only — this take is ${lang}` : "English only — this take's language isn't known";
    else if (isArabicOnly(k) && d.language !== "ar") why = lang ? `Arabic only — this take is ${lang}` : "Arabic only — this take's language isn't known";
    else if (known && k !== "turbo-ar" && !row(k)?.installed) why = "not downloaded";
    return { key: k, label: RETX_LABEL[k] ?? MODELS[k].label, why };
  });
}

/** Owner (9 Nov): Re-transcribe defaults to Large-v3; when it can't run this take, the first model that can. */
export function defaultRetxModel(choices: RetxChoice[]): ModelKey {
  const ok = choices.filter((c) => !c.why);
  return ok.find((c) => c.key === "large-v3")?.key ?? ok[0]?.key ?? "large-v3";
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
    default: return fallback;
  }
}

export const errorCode = (e: unknown): string | null => {
  const b = (e as { body?: unknown } | null)?.body as { code?: unknown } | null | undefined;
  return b && typeof b.code === "string" ? b.code : null;
};
