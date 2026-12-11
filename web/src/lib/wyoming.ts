/**
 * #56 / #60 (MU56): pure helpers for the Home Assistant (Wyoming) card, its form, the network access panel and
 * the Voices group. Every sentence the card shows for a backend state lives here so it can be unit-tested.
 * Contract: docs/API-CONTRACT.md "Home Assistant (Wyoming) listeners", "Network access (MW3)", "Text-to-speech".
 */
import { ApiError } from "../api/client";
import { isTurboAr, TURBO_AR_NAME } from "./turboAr";
import type { TtsEngine, VoiceInfo, VoiceModelRow, WyListener, WyNetAddress, WyOverview, WyRecentStt, WyRecentTts, WySttTest, WyTtsTest } from "../api/types";

export const DEFAULT_RANGE = { from: 10310, to: 10319 };
export const MAX_NAME = 40;
/** The widest WYOMING_PORTS range (wyoming_listeners.MAX_PORT_SPAN; 30 Oct: 100 -> 128 so 10200-10302 fits). */
export const MAX_PORT_SPAN = 128;

export const isLoopback = (bind: string | null | undefined) => !bind || /^127\./.test(bind) || bind === "::1" || bind === "localhost";
/** The listeners are reachable from the network (MW3 `lan`). */
export const isLan = (bind: string | null | undefined) => !isLoopback(bind);

/** The error body's `code` / `field` (Wyoming errors are `{error, detail, code, field?}`). */
export function errInfo(e: unknown): { status: number; code: string | null; field: string | null; text: string; body: any } {
  if (e instanceof ApiError) {
    const b = (e.body ?? {}) as any;
    return { status: e.status, code: typeof b.code === "string" ? b.code : null, field: typeof b.field === "string" ? b.field : null, text: e.message, body: b };
  }
  return { status: 0, code: null, field: null, text: e instanceof Error ? e.message : String(e), body: null };
}

export const langLabel = (code: string | null | undefined) => (code === "ar" ? "Arabic" : code === "en" ? "English" : code === "auto" ? "Auto" : code ?? "–");

/** The text-to-speech engines' names (#65; Supertonic S3: `supertonic` is the Arabic engine; S5: LFM3-Audio retired). */
export const TTS_ENGINE_LABEL: Record<string, string> = { paradee: "Paradee", supertonic: "Supertonic 3" };

/** P11 S3: the Parakeet listener's model key (`parakeet-tdt-0.6b-v2` is what the worker and Home Assistant show). */
export const PARAKEET_MODEL = "parakeet-v2";
const MODEL_LABEL: Record<string, string> = {
  turbo: "Whisper Turbo",
  "large-v3-turbo": "Whisper Turbo",
  "large-v3": "Whisper Large-v3",
  [PARAKEET_MODEL]: "Parakeet v2",
  "parakeet-tdt-0.6b-v2": "Parakeet v2",
  // #68: the Arabic-dialect Turbo (key, worker id); modelShort strips "Whisper " → "Turbo · Arabic dialects".
  "turbo-ar": TURBO_AR_NAME,
  "large-v3-turbo-ar": TURBO_AR_NAME,
  cohere: "Cohere Transcribe 2",
};
export const isParakeetModel = (m: string | null | undefined) => m === PARAKEET_MODEL || m === "parakeet-tdt-0.6b-v2";
export function engineLabel(l: Pick<WyListener, "type" | "engine" | "model">): string {
  if (l.type === "tts") return TTS_ENGINE_LABEL[l.engine] ?? l.engine;
  if (l.engine === "parakeet") return "Parakeet v2";
  if (isTurboAr(l.model)) return TURBO_AR_NAME;
  return MODEL_LABEL[l.model ?? "turbo"] ?? `Whisper ${l.model}`;
}
/** A model's short name in Last requests: "Parakeet v2", "Turbo", "Large-v3". */
export const modelShort = (m: string | null | undefined) => (m ? (MODEL_LABEL[m] ?? (isTurboAr(m) ? TURBO_AR_NAME : m)).replace(/^Whisper /, "") : "–");
/** #64j: a Parakeet listener's fallback model ("turbo" when unset). */
export const listenerFallback = (l: Pick<WyListener, "fallback_model">) => (l.fallback_model === "large-v3" ? "large-v3" : "turbo");

/** Paradee's voices carry the model card's naturalness score (UTMOS, out of 5) — #60c, shown faint. */
export const UTMOS: Record<string, string> = { af_heart: "4.40", am_puck: "4.32", bm_fable: "4.18", bf_isabella: "4.06" };

/** `af_heart` → "Heart", `ar_female` → "Female" (the short name the card shows; the id is a faint hint). */
export function voiceShort(name: string | null | undefined): string {
  if (!name) return "default";
  const tail = name.includes("_") ? name.slice(name.indexOf("_") + 1) : name;
  return tail.charAt(0).toUpperCase() + tail.slice(1);
}
/** "American English — female" → "American English · female". */
export const voiceAccent = (v: Pick<VoiceInfo, "label" | "description">) => (v.label || v.description || "").replace(/\s+—\s+/, " · ");

/**
 * The engine sub-line: the worker (speech-to-text) or the voice and device (text-to-speech). Paradee and Supertonic 3
 * run on this machine's processor: `voice: Female · CPU` (Supertonic S5: no GPU text-to-speech engine is left).
 */
export function engineSub(l: WyListener, workerName: (id: string | null) => string): string {
  if (l.type === "tts") return `voice: ${voiceShort(l.voice)} · CPU`;
  // #64l / P11 S5 (owner, 1 Nov: no language check): the fallback only answers when Parakeet is slow or unavailable.
  if (l.engine === "parakeet") {
    const fb = modelShort(listenerFallback(l));
    if (l.engine_state && l.engine_state.fallback_ready === false) return `${workerName(l.worker_id)} · no fallback: ${fb} isn't installed`;
    return `${workerName(l.worker_id)} · → ${fb} if Parakeet is slow or unavailable`;
  }
  return workerName(l.worker_id);
}

/**
 * #65a: each language's default text-to-speech engine. Supertonic S3 (owner, 31 Oct): Arabic has exactly one engine,
 * Supertonic 3 on the processor; English has exactly one engine too, Paradee (Supertonic S5: LFM3-Audio retired).
 */
export const TTS_LANG_DEFAULT_ENGINE: Record<string, TtsEngine> = { en: "paradee", ar: "supertonic" };
export const ttsDefaultEngine = (lang: string) => TTS_LANG_DEFAULT_ENGINE[lang] ?? "paradee";
/** The languages each engine speaks (the API's `ENGINE_LANGUAGES`): a row's own `languages` win when it is listed. */
export const TTS_ENGINE_LANGUAGES: Record<string, string[]> = { paradee: ["en"], supertonic: ["ar"] };
/** The engine to use for `lang`: `engine` when it speaks the language, else the language default (a retired engine → the default). */
export function ttsEngineFor(engine: string | null | undefined, lang: string, rowLangs?: string[] | null): string {
  const langs = rowLangs?.length ? rowLangs : engine ? TTS_ENGINE_LANGUAGES[engine] : null;
  return engine && langs?.includes(lang) ? engine : ttsDefaultEngine(lang);
}

/** #65b: an engine's voices that speak `lang` (a voice without its own `languages` speaks the engine's). */
export function voicesFor(row: Pick<VoiceModelRow, "voices" | "languages"> | null | undefined, lang: string): VoiceInfo[] {
  if (!row) return [];
  return row.voices.filter((v) => (v.languages?.length ? v.languages : row.languages).includes(lang));
}

/**
 * #65b: that language's default voice, the API's `language_default` rule: the engine default if it speaks the
 * language, else the language's first voice (`en_female` is not flagged `default` by the API).
 */
export function languageDefault(row: Pick<VoiceModelRow, "voices" | "languages"> | null | undefined, lang: string): string | null {
  const vs = voicesFor(row, lang);
  return (vs.find((v) => v.default) ?? vs[0])?.name ?? null;
}

/** "English only" / "Arabic only" for one language, else every language: "Arabic and English" (#65, DR-1). */
export function languagesTag(langs: string[]): string {
  if (langs.length === 1) return `${langLabel(langs[0])} only`;
  const ls = langs.map(langLabel);
  return ls.length > 1 ? `${ls.slice(0, -1).join(", ")} and ${ls[ls.length - 1]}` : "";
}

/** A disk size: `8463946` → "8.46 MB", `401215488` → "401 MB" (whole MB from 100 MB), `2.4e9` → "2.4 GB". */
export const diskSize = (b: number | null | undefined) =>
  b == null ? "–" : b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : b >= 1e8 ? `${Math.round(b / 1e6)} MB` : `${(b / 1e6).toFixed(2)} MB`;


export type Tone = "ok" | "idle" | "bad" | "warn";
export interface StatusView {
  tone: Tone;
  icon: "dot" | "stop" | "warn";
  text: string;
  /** The strip under the row (56f / 56j), when the state needs a way out. */
  strip?: { tone: "red" | "amber"; kind: "refused" | "port" | "engine" | "bind" | "offline" | "loading" | "fallback" | "not_downloaded" };
}

/** 56c / 56j / 60a: the status pill and its strip, from `state` + `reason` + the tts `engine_state`. */
export function listenerStatus(l: WyListener): StatusView {
  if (l.state === "off" || !l.enabled) return { tone: "idle", icon: "dot", text: "Off" };
  if (l.state === "error") {
    if (l.reason === "needs_allowlist") return { tone: "bad", icon: "stop", text: "Not listening", strip: { tone: "red", kind: "refused" } };
    if (l.reason === "port_in_use") return { tone: "bad", icon: "stop", text: "Port in use", strip: { tone: "red", kind: "port" } };
    if (l.reason === "engine_unavailable") return { tone: "bad", icon: "stop", text: "Engine missing", strip: { tone: "red", kind: "engine" } };
    return { tone: "bad", icon: "stop", text: "Not listening", strip: { tone: "red", kind: "bind" } };
  }
  const es = l.engine_state;
  if (l.type === "tts" && es && !es.ready) {
    if (es.reason === "model_missing" || es.reason === "not_supported") return { tone: "bad", icon: "stop", text: "Engine missing", strip: { tone: "red", kind: "engine" } };
    if (es.reason === "offline") return { tone: "warn", icon: "warn", text: "Listening · engine offline", strip: { tone: "amber", kind: "offline" } };
    if (es.reason === "loading") return { tone: "ok", icon: "dot", text: "Listening · loading" };
  }
  // #64m: Parakeet can't answer. With its fallback ready the listener still answers (amber); without one it is red.
  if (l.type === "stt" && l.engine === "parakeet" && es && !es.ready) {
    if (es.reason === "offline") return { tone: "warn", icon: "warn", text: "Listening · worker offline", strip: { tone: "amber", kind: "offline" } };
    if (es.fallback_ready === false) return { tone: "bad", icon: "stop", text: "Engine missing", strip: { tone: "red", kind: "engine" } };
    return { tone: "warn", icon: "warn", text: "Listening · on fallback", strip: { tone: "amber", kind: "fallback" } };
  }
  // #68 (68b4 A): Turbo · Arabic dialects not downloaded yet: the listener keeps listening and Large-v3 answers, so the
  // pill stays green and an amber strip offers the download. Without Large-v3, or on a worker that can't run it: red.
  if (l.type === "stt" && isTurboAr(l.model) && es && !es.ready) {
    if (es.reason === "offline") return { tone: "warn", icon: "warn", text: "Listening · worker offline", strip: { tone: "amber", kind: "offline" } };
    if (es.reason === "not_downloaded" && es.fallback_ready !== false) return { tone: "ok", icon: "dot", text: "Listening", strip: { tone: "amber", kind: "not_downloaded" } };
    return { tone: "bad", icon: "stop", text: "Engine missing", strip: { tone: "red", kind: "engine" } };
  }
  return { tone: "ok", icon: "dot", text: "Listening" };
}

/** The card header pill: `2 listening`, `1 not listening` when any is red, `Off` with nothing on. */
export function headerPill(ls: WyListener[]): { tone: Tone; icon: "dot" | "stop"; text: string } {
  const bad = ls.filter((l) => listenerStatus(l).tone === "bad").length;
  if (bad) return { tone: "bad", icon: "stop", text: `${bad} not listening` };
  const on = ls.filter((l) => l.state === "listening").length;
  if (on) return { tone: "ok", icon: "dot", text: `${on} listening` };
  return { tone: "idle", icon: "dot", text: "Off" };
}

/** The live bind is every address (0.0.0.0): the card says so in words and never shows 0.0.0.0. */
export const isBindAll = (bind: string | null | undefined) => bind === "0.0.0.0" || bind === "::";

/** The strip copy under a red/amber row (56f / 56j / 60a5). `bindAll`: the app listens on every address (W1). */
export function stripText(l: WyListener, kind: NonNullable<StatusView["strip"]>["kind"], o: { workerName: string; bind: string; bindAll?: boolean; workerNative?: boolean }): { b: string; rest: string } {
  switch (kind) {
    case "refused":
      return { b: "Not listening:", rest: " this port is open to your network and has no allowlist." };
    case "port":
      return { b: `Port ${l.port} is in use by another program on this machine.`, rest: " Stop it, or pick another port." };
    case "bind":
      return {
        b: o.bindAll || isBindAll(o.bind) ? `Couldn't open port ${l.port} on every network address.` : `Couldn't open port ${l.port} on ${o.bind}.`,
        rest: " Check Network access, or pick another port.",
      };
    case "offline":
      if (l.type === "stt") return { b: `${o.workerName} isn't answering.`, rest: " Home Assistant gets an error until it is back." };
      return { b: "The voice engine isn't running.", rest: " Home Assistant gets an error until it is back (run make up)." };
    case "fallback":
      return parakeetWhy(l, o.workerName, true, o.workerNative);
    case "loading":
      return { b: "Loading the voice…", rest: "" };
    case "not_downloaded":
      return { b: `${TURBO_AR_NAME} isn't downloaded yet,`, rest: ` so Large-v3 answers ${l.name}. 3.2 GB download, 1.6 GB on disk.` };
    case "engine":
    default:
      if (l.type === "tts") {
        if (l.engine_state?.reason === "not_supported" || l.reason === "engine_unavailable")
          return { b: `${engineLabel(l)} isn't available here.`, rest: " Update the app." };
        return { b: `${engineLabel(l)} isn't downloaded on this machine.`, rest: " Home Assistant gets an error until you download it." };
      }
      if (l.engine === "parakeet" && l.engine_state && !l.engine_state.ready) return parakeetWhy(l, o.workerName, false, o.workerNative);
      if (isTurboAr(l.model) && l.engine_state && !l.engine_state.ready) return turboArWhy(l, o.workerName, o.workerNative);
      return { b: `${engineLabel(l)} isn't available on ${o.workerName}.`, rest: " Home Assistant gets an error until you install it." };
  }
}

/** #64m: why Parakeet v2 can't answer on this listener, and what happens meanwhile (`fb`: its fallback answers). */
/** P11 S1b: the native Mac worker's Parakeet is a separate add-on (`make setup-parakeet`), not a worker update. */
export const MAC_PARAKEET_SETUP = "make setup-parakeet";

function parakeetWhy(l: WyListener, worker: string, fb: boolean, native = false): { b: string; rest: string } {
  const fbName = engineLabel({ type: "stt", engine: "whisper", model: listenerFallback(l) });
  const b =
    l.engine_state?.reason === "model_missing" ? `Parakeet v2 isn't downloaded on ${worker}.`
    : l.engine_state?.reason === "addon_missing"
      ? native ? `Parakeet v2 isn't set up on ${worker} — run ${MAC_PARAKEET_SETUP}.` : `Parakeet v2 isn't available on ${worker} — update the worker.`
    : `${worker} can't run Parakeet v2.`;
  if (fb) return { b, rest: ` ${fbName} answers meanwhile.` };
  return { b, rest: ` ${fbName}, its fallback, isn't installed either, so Home Assistant gets an error until you download one of them.` };
}

/** #68: why a Turbo · Arabic dialects listener can't answer at all (Large-v3 answers only while it isn't downloaded). */
function turboArWhy(l: WyListener, worker: string, native = false): { b: string; rest: string } {
  const r = l.engine_state?.reason;
  if (r === "not_downloaded") return { b: `${TURBO_AR_NAME} isn't downloaded on ${worker}, and Large-v3 isn't installed either,`, rest: " so Home Assistant gets an error until you download one of them." };
  // #68 Mac: an older Mac worker has no row; it needs the worker update, not an add-on.
  if (r === "addon_missing") return { b: native ? `${TURBO_AR_NAME} isn't on ${worker} yet — update this Mac's worker to get it.` : `${TURBO_AR_NAME} isn't available on ${worker} — update the worker.`, rest: " Home Assistant gets an error until then, or Edit → Whisper Large-v3." };
  return { b: `${worker} can't run ${TURBO_AR_NAME}.`, rest: " Home Assistant gets an error until you pick another engine or worker in Edit." };
}

/** #64m: the Parakeet engine card's amber sub-line while editing a listener whose Parakeet can't answer. */
export function parakeetCardWhy(reason: string | null | undefined, worker: string, native = false): string | null {
  switch (reason) {
    case "model_missing":
      return `not downloaded on ${worker} · Workers & models`;
    case "addon_missing":
      return native ? `not set up on ${worker} · run ${MAC_PARAKEET_SETUP}` : `not on ${worker} · update the worker`;
    case "not_supported":
      return `${worker} can't run it · pick another worker`;
    case "offline":
      return `${worker} isn't answering`;
    default:
      return null;
  }
}

/** A plain IPv4/IPv6 address or CIDR range (the server re-checks and normalises). */
export function isIpOrCidr(raw: string): boolean {
  const s = raw.trim();
  const [ip, bits, extra] = s.split("/");
  if (extra !== undefined || !ip) return false;
  const v4 = ip.split(".");
  if (v4.length === 4 && v4.every((p) => /^\d{1,3}$/.test(p) && Number(p) <= 255)) {
    return bits === undefined || (/^\d{1,2}$/.test(bits) && Number(bits) <= 32);
  }
  if (ip.includes(":") && /^[0-9a-f:]+$/i.test(ip) && (ip.match(/::/g) ?? []).length <= 1 && ip.split(":").length <= 8) {
    return bits === undefined || (/^\d{1,3}$/.test(bits) && Number(bits) <= 128);
  }
  return false;
}

const RESERVED_WHY: Record<number, string> = {
  9000: "9000 is this app's port.",
  9001: "9001 is the worker's port.",
  10320: "10320 is the conversation proxy's port.",
  10400: "10400 is used by openWakeWord.",
  1234: "1234 is LM Studio's own port.",
};

export interface PortCtx {
  range: { from: number; to: number };
  reserved: number[];
  listeners: Pick<WyListener, "id" | "name" | "port">[];
  selfId?: string | null;
}
/** The port field's hint: the reserved ports from the overview (10200/10201 are free since 30 Oct). */
export function portHint(reserved: number[]): string {
  const ps = [...new Set(reserved)].sort((a, b) => a - b).map(String);
  if (!ps.length) return "Free.";
  return `Free. Not ${ps.length === 1 ? ps[0] : `${ps.slice(0, -1).join(", ")} or ${ps[ps.length - 1]}`}.`;
}
/** 56d: port rules, client-side (range, reserved, unique — disabled rows count). The server repeats them (422). */
export function portError(raw: string, c: PortCtx): string | null {
  if (!/^\d+$/.test(raw.trim())) return `Use a port from ${c.range.from}–${c.range.to}.`;
  const n = Number(raw);
  if (c.reserved.includes(n) || RESERVED_WHY[n]) return RESERVED_WHY[n] ?? `${n} is reserved on this machine.`;
  if (n < c.range.from || n > c.range.to) return `Use a port from ${c.range.from}–${c.range.to}: only these are published.`;
  const other = c.listeners.find((l) => l.port === n && l.id !== c.selfId);
  if (other) return `Port ${n} is used by ${other.name}.`;
  return null;
}
export function nameError(raw: string, ls: Pick<WyListener, "id" | "name">[], selfId?: string | null): string | null {
  const t = raw.trim();
  if (!t) return "Give it a name: Home Assistant shows it.";
  if (t.length > MAX_NAME) return `Use at most ${MAX_NAME} characters.`;
  if (ls.some((l) => l.id !== selfId && l.name.trim().toLowerCase() === t.toLowerCase())) return `“${t}” is already used. Pick another name.`;
  return null;
}
/** The next free port in the range (a new listener's default). */
export function freePort(c: PortCtx, start?: number): number {
  const used = new Set(c.listeners.map((l) => l.port));
  for (let p = Math.max(start ?? c.range.from, c.range.from); p <= c.range.to; p++) if (!used.has(p) && !c.reserved.includes(p)) return p;
  return c.range.from;
}

/** A 422 from POST/PATCH → which field it belongs to and the card's sentence for it. */
export function serverFieldError(e: unknown, o: { range: { from: number; to: number }; port?: number; name?: string; listeners: Pick<WyListener, "id" | "name" | "port">[] }): { field: string | null; text: string } {
  const i = errInfo(e);
  switch (i.code) {
    case "name_taken":
      return { field: "name", text: `“${o.name ?? ""}” is already used. Pick another name.` };
    case "bad_name":
      return { field: "name", text: `Use 1–${MAX_NAME} characters.` };
    case "port_out_of_range":
      return { field: "port", text: `Use a port from ${o.range.from}–${o.range.to}: only these are published.` };
    case "port_reserved":
      return { field: "port", text: (o.port != null && RESERVED_WHY[o.port]) || i.text };
    case "port_taken": {
      const who = o.listeners.find((l) => l.port === o.port);
      return { field: "port", text: who ? `Port ${o.port} is used by ${who.name}.` : `Port ${o.port ?? ""} is already used.` };
    }
    case "bad_allow":
      return { field: "allow", text: "One of the addresses is not an IP address or range." };
    case "bad_voice":
      return { field: "voice", text: "Pick one of the voices shown." };
    case "too_many_listeners":
      return { field: null, text: "That's the most listeners this app runs. Remove one first." };
    default:
      return { field: i.field, text: i.text };
  }
}

const S = (sec: number | null | undefined) => (sec == null ? "–" : sec < 10 ? `${sec.toFixed(1)} s` : `${Math.round(sec)} s`);
export const fmtMs = (ms: number | null | undefined) => (ms == null ? "–" : ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);
export const fmtAudioSec = S;
export const clockOf = (iso: string) => {
  const d = new Date(iso);
  return isNaN(d.getTime()) ? "–" : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
};

/** 56i: a speech-to-text request's result, in words (colour is never the only signal). */
export function sttOutcome(r: WyRecentStt): { ok: boolean; text: string; tag?: string } {
  switch (r.outcome) {
    case "ok":
      return { ok: true, text: "Answered", tag: fallbackTag(r) };
    case "silent":
      return { ok: true, text: "Nothing heard" };
    case "busy":
      return { ok: false, text: "Busy · Home Assistant got an error" };
    case "offline":
      return { ok: false, text: "Worker offline · error" };
    case "model_missing":
      return { ok: false, text: "Engine missing · error" };
    case "timeout":
      return { ok: false, text: "Timed out · error" };
    case "bad_format":
      return { ok: false, text: "Audio format not supported · error" };
    default:
      return { ok: false, text: "Error" };
  }
}

/** #64l: the tag when the fallback answered: from `fallback_reason` (Parakeet listeners), else the worker fallback. */
export function fallbackTag(r: Pick<WyRecentStt, "fallback_reason" | "fallback_from">): string | undefined {
  switch (r.fallback_reason) {
    case "timeout":
      return "fallback · Parakeet too slow";
    case "unavailable":
      return "fallback · Parakeet unavailable";
    case "not_english":
      return "fallback · not English";
    case "not_downloaded":
      return "fallback · not downloaded";
    default:
      return r.fallback_reason ? "fallback" : r.fallback_from ? "fallback" : undefined;
  }
}

/** 60d: a text-to-speech request's result, in words. The text itself is never kept. */
export function ttsOutcome(r: WyRecentTts): { ok: boolean; text: string; sub?: string } {
  const parts = r.parts && r.parts > 1 ? `in ${r.parts} parts` : undefined;
  switch (r.outcome) {
    case "ok":
      return { ok: true, text: "Spoken", sub: parts };
    case "empty":
      return { ok: true, text: "Nothing to say" };
    case "partial":
      return { ok: false, text: "Cut short", sub: r.error ? ERR_WORD[r.error] ?? r.error : undefined };
    case "text_too_long":
      return { ok: false, text: "Too long · refused" };
    default:
      return { ok: false, text: `${ERR_WORD[r.outcome] ?? "Error"} · error` };
  }
}
const ERR_WORD: Record<string, string> = {
  offline: "Engine offline",
  busy: "Busy",
  model_missing: "Voice not downloaded",
  timeout: "Timed out",
  no_vram: "No room on the GPU",
  engine_unavailable: "Engine missing",
  error: "Error",
  bad_event: "Bad request",
};

/** 56g: the Test line for a speech-to-text listener (the backend sends one second of silence). */
export function sttTestLine(t: WySttTest, lang: string): { ok: boolean; text: string } {
  if (t.info_ok && t.transcript_ok) return { ok: true, text: `answered as ${langLabel(t.languages?.[0] ?? lang)} · ${fmtMs(t.latency_ms)}` };
  return { ok: false, text: testErr(t.error) };
}
export function ttsTestLine(t: WyTtsTest): { ok: boolean; text: string } {
  if (t.ok) return { ok: true, text: `spoke the sample with ${voiceShort(t.voice)} · ${S(t.audio_sec)} of audio, generated in ${fmtMs(t.gen_ms)}` };
  return { ok: false, text: testErr(t.error) };
}
export function testErr(code: string | null | undefined): string {
  switch (code) {
    case "timeout":
      return "No answer in time. The engine may still be loading — try again in a moment.";
    case "connect_failed":
      return "Couldn't connect to the listener's port.";
    case "not_listening":
      return "The listener isn't on. Turn it on first.";
    case "engine_unavailable":
      return "The engine isn't available on this machine.";
    case "model_missing":
      return "The voice isn't downloaded yet (System → Machines & models → Voices).";
    case "offline":
      return "The engine isn't running.";
    case "no_vram":
      return "Not enough free GPU memory for the voice.";
    case "no_answer":
    case "no_audio":
      return "The listener answered, but sent no audio.";
    case "busy":
      return "The engine is busy — try again in a moment.";
    default:
      return code ? `Failed: ${code}` : "Failed.";
  }
}

// ---------- 56b · network access ----------
const KIND_LABEL: Record<string, string> = { wifi: "Wi-Fi", ethernet: "Ethernet", docker: "Docker", vpn: "VPN", link_local: "Link-local", other: "Other" };
export function addressLine(a: WyNetAddress): { label: string; hint: string } {
  const kind = KIND_LABEL[a.kind] ?? a.kind;
  const label = [kind, a.iface && a.kind !== "docker" ? a.iface : null].filter(Boolean).join(" · ");
  if (!a.usable) {
    const why: Record<string, string> = {
      docker: "Docker's internal network: Home Assistant can't reach it",
      vpn: "VPN address, not your home network",
      link_local: "Link-local address: not your home network",
    };
    return { label, hint: why[a.reason ?? a.kind] ?? "Not usable for Home Assistant" };
  }
  if (a.recommended) return { label, hint: "your home network" };
  return { label, hint: a.kind === "ethernet" ? "cable, same network" : a.kind === "wifi" ? "Wi-Fi, same network" : "another network on this machine" };
}

/** "Assist EN", "Assist EN and Speak EN", "A, B and C". */
const andList = (xs: string[]) => (xs.length <= 1 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);

/**
 * A network-access refusal or helper failure in plain words. `body.names` (the card fills it from `ids`) lets
 * `listeners_outside_range` name the listeners that block the change (W2).
 */
export function netErrorText(code: string | null, body: any, fallback: string): string {
  switch (code) {
    case "helper_offline":
      return "The host helper isn't running. Start it from System → Machines & models → This machine.";
    case "platform_unknown":
      return "The host helper hasn't reported this machine yet. Try again in a few seconds.";
    case "listeners_outside_range": {
      const names: string[] = Array.isArray(body?.names) ? body.names.filter((x: unknown) => typeof x === "string" && x) : [];
      if (names.length === 1) return `${names[0]} uses a port outside the new range. Change its port or turn it off first, or keep the range.`;
      if (names.length > 1) return `${andList(names)} use ports outside the new range. Change their ports or turn them off first, or keep the range.`;
      return "Some listeners use ports outside the new range. Change their ports first, or keep the range.";
    }
    case "already_pending":
      return "A change is already waiting for the transcription to finish.";
    case "helper_busy":
      return "The host helper is busy with another task. Try again in a moment.";
    case "bind_not_detected":
    case "bind_not_on_host":
      return "That address isn't on this machine any more. Pick another one.";
    case "bind_not_usable":
      return "That address can't be reached by Home Assistant. Pick another one.";
    case "invalid_ports":
      return "Use two whole port numbers from 1024 to 65535, the lower one first.";
    case "bad_ports":
      return "One of these ports is reserved on this machine. Pick another range.";
    case "invalid_bind":
      return "Pick one of this machine's addresses from the list.";
    case "invalid_mode":
      return "The app didn't understand the change. Reload the page and try again.";
    case "bad_request":
      return "The host helper didn't accept these settings. Reload the page, pick an address from the list and try again.";
    case "env_symlink":
      return "The app's settings file (.env) is a link to another file, so nothing was changed. Replace the link with a normal file, then try again.";
    case "docker_missing":
      return "Docker isn't available on this machine, so nothing was changed. Start Docker, then try again.";
    case "compose_failed":
      return "The new settings couldn't be written, so nothing was changed and the app kept running. Check that the .env file exists, then try again.";
    case "port_span":
      return `Use at most ${MAX_PORT_SPAN} ports.`;
    case "ports_reserved":
      return `The range includes ${Array.isArray(body?.reserved) && body.reserved.length ? body.reserved.join(", ") : "a reserved port"}. Pick another range.`;
    case "port_in_use":
      return fallback || "One of these ports is used by another program on this machine.";
    case "env_differs_from_running":
      return "Saved network settings aren't live yet. Restart the app (make up) to use them.";
    case "dev_mode":
      return "The app runs in development mode (make dev). Stop it and run make up first.";
    case "app_port_would_change":
      return "Applying would move the app off :9000, so nothing was changed.";
    case "rolled_back":
      return fallback || "The app didn't come back with the new settings — the previous settings were restored.";
    case "rollback_failed":
      return fallback || "The app didn't come back and the old settings couldn't be restored — run make up.";
    default:
      return fallback || "The change could not be applied.";
  }
}

export interface NetView {
  /** The endpoint exists (MW3 shipped). False (404, older app) → the panel says "This app version can't change network access". */
  available: boolean;
  lan: boolean;
  bind: string;
  ports: { from: number; to: number };
}
export function netView(o: WyOverview | null, net: { bind: string; ports: { from: number; to: number } } | null, available: boolean): NetView {
  const bind = net?.bind ?? o?.bind ?? "127.0.0.1";
  return { available, lan: isLan(bind), bind, ports: net?.ports ?? o?.ports ?? DEFAULT_RANGE };
}

/** `1:07` — the elapsed time on the apply progress (#50i). */
export const fmtElapsed = (sec: number) => `${Math.floor(sec / 60)}:${String(Math.max(0, Math.floor(sec % 60))).padStart(2, "0")}`;

/** 56i/60d footnote. */
export const requestsHint = (l: WyListener) =>
  l.type === "tts"
    ? "Only the length is kept, never the text. Last 20, in memory only, cleared when the app restarts."
    : `Last 20, kept in memory only and cleared when the app restarts. ${l.keep_in_history ? "Also saved to History." : "Not saved to History."}`;
