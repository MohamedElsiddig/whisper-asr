/**
 * #75 (owner-approved 10 Nov; P8.1 item 4): the Assistant section's words and rules, kept out of React so each row
 * of the spec (design/whisper-ui/mockups/p75-assistant.md §5) is unit-tested. Plus the console's reading of an Ask
 * again answer, whose shape the contract has not fixed yet.
 *
 * Only types are imported from the API.
 */
import type { AskAgainResult, AssistantReply, AssistantSettings, AssistantSpeech, AssistantView, Dictation, Provider, TextModelState } from "../api/types";
import type { ChipTone } from "./health";

// ---------------------------------------------------------------- settings
/** Contract defaults (`DEFAULT_SETTINGS` in app/assistant.py). */
export const DEFAULT_ASSISTANT_SETTINGS: AssistantSettings = { enabled: true, speak_answers: false, confirm_long_min: 30, documents: "confirm" };
/** Contract: `confirm_long_min` is a whole number from 5 to 240. */
export const LONG_MIN = 5;
export const LONG_MAX = 240;

const isObj = (v: unknown): v is Record<string, unknown> => !!v && typeof v === "object" && !Array.isArray(v);

/**
 * The four settings, or null when they can't be read. Only the four fields are kept: the PUT is a full replace and
 * refuses any other field (422), so nothing else may ride along.
 */
export function normaliseAssistantSettings(raw: unknown): AssistantSettings | null {
  const o = isObj(raw) && isObj(raw.settings) ? raw.settings : raw;
  if (!isObj(o) || typeof o.enabled !== "boolean") return null;
  const d = DEFAULT_ASSISTANT_SETTINGS;
  const n = typeof o.confirm_long_min === "number" && isFinite(o.confirm_long_min) ? Math.round(o.confirm_long_min) : d.confirm_long_min;
  return {
    enabled: o.enabled,
    speak_answers: typeof o.speak_answers === "boolean" ? o.speak_answers : d.speak_answers,
    confirm_long_min: Math.min(LONG_MAX, Math.max(LONG_MIN, n)),
    documents: o.documents === "off" ? "off" : "confirm",
  };
}

const speechOf = (v: unknown): AssistantSpeech | null =>
  isObj(v) && typeof v.available === "boolean"
    ? { available: v.available, model: typeof v.model === "string" ? v.model : null, voice: typeof v.voice === "string" ? v.voice : null, reason: typeof v.reason === "string" ? v.reason : null }
    : null;

/** `GET/PUT /api/dictation/assistant` → `{settings, model, speech, commands}`; null when the settings can't be read. */
export function normaliseAssistantView(raw: unknown): AssistantView | null {
  const settings = normaliseAssistantSettings(raw);
  if (!settings) return null;
  const r = isObj(raw) ? raw : {};
  const m = isObj(r.model) ? r.model : null;
  const sp = isObj(r.speech) ? r.speech : null;
  const commands = Array.isArray(r.commands)
    ? r.commands.filter((c): c is { intent: string; en: string; ar: string } => isObj(c) && typeof c.intent === "string" && typeof c.en === "string" && typeof c.ar === "string")
    : [];
  return {
    settings,
    model: m
      ? {
          name: typeof m.name === "string" && m.name.trim() ? m.name.trim() : null,
          engine: typeof m.engine === "string" ? m.engine : null,
          cloud: m.cloud === true,
          ready: m.ready !== false,
          reason: typeof m.reason === "string" ? m.reason : null,
        }
      : null,
    speech: sp ? { en: speechOf(sp.en), ar: speechOf(sp.ar) } : null,
    commands,
  };
}

const FIELDS = ["enabled", "speak_answers", "confirm_long_min", "documents"] as const;
export const sameAssistantSettings = (a: AssistantSettings, b: AssistantSettings) => FIELDS.every((k) => a[k] === b[k]);
export const assistantChangeCount = (a: AssistantSettings, b: AssistantSettings) => FIELDS.filter((k) => a[k] !== b[k]).length;

/** The Long summaries box: a whole number of minutes within the range, else why not (shown beside it). */
export function longMinError(v: string): string | null {
  const t = v.trim();
  if (!t) return "Enter a number of minutes.";
  if (!/^\d+$/.test(t)) return "Whole minutes only.";
  const n = Number(t);
  if (n < LONG_MIN || n > LONG_MAX) return `Between ${LONG_MIN} and ${LONG_MAX} minutes.`;
  return null;
}

// ---------------------------------------------------------------- the model line (owner A2: the Text model, incl. Cloud)
export interface AssistantModelView {
  kind: "local" | "cloud" | "none" | "unknown";
  /** The pill: `sample-7b-instruct`, `Cloud`, `No text model`. */
  pill: string;
  /** The line after it. */
  line: string;
  /** Who gets the transcript text with a cloud model (the provider's label, else the model). */
  provider?: string;
}

const ENGINE_LABEL: Record<string, string> = { lmstudio: "LM Studio", ollama: "Ollama", builtin: "Built-in", local: "Local", cloud: "Cloud" };

/**
 * #75 §5.2 Model: what the assistant answers with — the configured Text model, read-only here (the contract's
 * `model`). The Text model's own state adds the source and, for Cloud, the provider's label.
 */
export function assistantModelView(
  m: AssistantView["model"] | null | undefined,
  tm?: TextModelState | null,
  providers?: Provider[] | null,
): AssistantModelView {
  if (!m) return { kind: "unknown", pill: "Text model", line: "the Text model" };
  if (!m.name || !m.ready) {
    return { kind: "none", pill: "No text model", line: "open, copy, status and help still work · summaries and questions need one" };
  }
  if (m.cloud) {
    const p = tm?.source === "cloud" ? providers?.find((x) => x.id === tm.provider_id) ?? null : null;
    const provider = p?.label?.trim() || (tm?.source === "cloud" ? tm.provider_id : null) || m.name;
    return { kind: "cloud", pill: "Cloud", line: `${provider === m.name ? "" : `${provider} · `}${m.name} — the Text model`, provider };
  }
  const src = tm && tm.source !== "cloud" ? ENGINE_LABEL[tm.source] ?? tm.source : ENGINE_LABEL[m.engine ?? ""] ?? "Local";
  return { kind: "local", pill: m.name, line: `${src} · the Text model · nothing leaves this machine` };
}

// ---------------------------------------------------------------- Read answers aloud (A9: off until a voice is downloaded)
export interface VoiceView {
  /** A voice is ready: the switch can be turned on. */
  any: boolean;
  /** `English: Paradee · Arabic: no voice — Arabic answers stay text`; with none, why (no voice / companion offline). */
  line: string;
  /** No voice because the speech companion isn't running (a voice may be downloaded). */
  offline: boolean;
}
const VOICE_NAME: Record<string, string> = { paradee: "Paradee", supertonic: "Supertonic 3" };
export function voiceView(speech: AssistantView["speech"] | null | undefined): VoiceView {
  const en = speech?.en?.available ? VOICE_NAME[speech.en.model ?? ""] ?? speech.en.model ?? "a voice" : null;
  const ar = speech?.ar?.available ? VOICE_NAME[speech.ar.model ?? ""] ?? speech.ar.model ?? "a voice" : null;
  const offline = !en && !ar && (speech?.en?.reason === "companion_offline" || speech?.ar?.reason === "companion_offline");
  if (!en && !ar) return { any: false, line: "", offline };
  const tail = !ar ? " — Arabic answers stay text" : !en ? " — English answers stay text" : "";
  return { any: true, line: `English: ${en ?? "no voice"} · Arabic: ${ar ?? "no voice"}${tail}`, offline: false };
}

// ---------------------------------------------------------------- the tile (#75-3 A)
export interface AssistantTile {
  tone: ChipTone;
  word: string;
  value: string;
}
/** `● On · ⌃⌥A · sample-7b-instruct` · `○ Off · ⌃⌥A hidden` · amber `Cloud model` · amber `No text model`. */
export function assistantTile(s: AssistantSettings, m: AssistantModelView, key: string): AssistantTile {
  if (!s.enabled) return { tone: "off", word: "Off", value: `${key} hidden` };
  if (m.kind === "none") return { tone: "warn", word: "No text model", value: "open, copy, status only" };
  if (m.kind === "cloud") return { tone: "warn", word: "Cloud model", value: `${key} · ${m.provider ?? "cloud"}` };
  return { tone: "ok", word: "On", value: m.kind === "local" ? `${key} · ${m.pill}` : key };
}

// ---------------------------------------------------------------- What you can ask (v1, EN + AR)
export interface AssistantCommand {
  intent: string;
  command: string;
  en: string;
  ar: string;
  note: string;
}
const CMD_WORD: Record<string, string> = {
  summarise: "Summarise", ask: "Ask", copy_transcript: "Copy", translate_transcript: "Translate", documents: "Documents",
  open: "Open", record: "Record", speak: "Read aloud", status: "Status", help: "Help",
};
const CMD_NOTE: Record<string, string> = {
  summarise: "asks first for a long recording", ask: "answers from your transcripts, with sources", copy_transcript: "no model needed",
  translate_transcript: "", documents: "always asks first · names the provider", open: "no model needed", record: "opens the Record page",
  speak: "needs a voice", status: "no model needed", help: "no model needed",
};
/** The ten commands of v1 with one example each — the plan's own, used until the server's `commands` list is read. */
export const ASSISTANT_COMMANDS: readonly AssistantCommand[] = [
  ["summarise", "summarise my last recording", "لخّص آخر تسجيل"],
  ["ask", "what did we say about the budget?", "ماذا قلت عن الميزانية؟"],
  ["copy_transcript", "copy my last transcript", "انسخ آخر تفريغ"],
  ["translate_transcript", "translate my last transcript to Arabic", "ترجم آخر تفريغ إلى الإنجليزية"],
  ["documents", "make meeting notes for the weekly sync", "اعمل محضر اجتماع"],
  ["open", "open the dictation page", "افتح صفحة الإملاء"],
  ["record", "start recording", "ابدأ التسجيل"],
  ["speak", "read it aloud", "اقرأها بصوت عالٍ"],
  ["status", "is the worker online?", "هل العامل متصل؟"],
  ["help", "what can you do?", "مساعدة"],
].map(([intent, en, ar]) => ({ intent, command: CMD_WORD[intent], en, ar, note: CMD_NOTE[intent] }));

/** The server's `commands` (the shared `assistant.json` list) in the table's words; none → the plan's list. */
export function commandsOf(list: AssistantView["commands"] | null | undefined): readonly AssistantCommand[] {
  const rows = (list ?? []).filter((c) => c.en.trim() && c.ar.trim());
  if (!rows.length) return ASSISTANT_COMMANDS;
  return rows.map((c) => ({ intent: c.intent, command: CMD_WORD[c.intent] ?? c.intent.replace(/[_-]/g, " "), en: c.en.trim(), ar: c.ar.trim(), note: CMD_NOTE[c.intent] ?? "" }));
}

// ---------------------------------------------------------------- Ask again's answer
const isDictation = (v: unknown): v is Dictation => isObj(v) && typeof v.id === "string" && typeof v.mode === "string" && isObj(v.text);
const isReply = (v: unknown): v is AssistantReply => isObj(v) && typeof v.status === "string" && !("mode" in v);

/**
 * `POST /api/dictations/{id}/assistant` → the updated entry and/or the reply. The contract says only that it
 * "reruns the command and stores the new answer"; this reads the entry (`Dictation`), the reply (`AssistantReply`),
 * or `{dictation, reply}` — whichever the backend sends.
 */
export function normaliseAskAgain(raw: unknown): AskAgainResult {
  if (isDictation(raw)) {
    const r = (raw as unknown as { reply?: unknown }).reply;
    return { dictation: raw, reply: isReply(r) ? r : null };
  }
  if (isObj(raw) && ("dictation" in raw || "reply" in raw || "entry" in raw)) {
    const d = raw.dictation ?? raw.entry;
    return { dictation: isDictation(d) ? d : null, reply: isReply(raw.reply) ? raw.reply : null };
  }
  if (isReply(raw)) return { dictation: null, reply: raw };
  return { dictation: null, reply: null };
}

/** The default assistant key per platform (contract: Mac `Ctrl+Alt+A`, Linux `Meta+Alt+A`). */
export const ASSISTANT_DEFAULT = { mac: "Ctrl+Alt+A", linux: "Meta+Alt+A" } as const;
