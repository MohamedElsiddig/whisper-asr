/**
 * #72: the review's eight [sample] takes (design/whisper-ui/tools/p72-sample.cjs) in the contract's `Dictation`
 * shape. Every text, app name and id is invented — nothing comes from the owner's machine.
 */
import type { Dictation } from "../api/types";

export const NOW = new Date(2026, 10, 9, 13, 25, 0);
const at = (mins: number) => new Date(NOW.getTime() - mins * 60_000).toISOString();

type DictInput = Partial<Omit<Dictation, "text">> & { id: string; mins?: number; text?: Partial<Dictation["text"]> };
export function dict(o: DictInput): Dictation {
  const created = at(o.mins ?? 1);
  const text: Dictation["text"] = { spoken: null, translated: null, cleaned: null, copy: null, delivered: "spoken", truncated: false, ...(o.text ?? {}) };
  const copy = text.copy ?? text.cleaned ?? text.translated ?? text.spoken;
  const { mins: _m, ...rest } = o;
  return {
    job_id: `job-${o.id}`,
    created_at: created,
    updated_at: created,
    client: "mac",
    client_version: "0.1.0",
    mode: "dictate",
    target: null,
    app: { id: null, name: null },
    status: "ok",
    language: "en",
    audio_sec: 4,
    audio_available: true,
    model: "large-v3-turbo",
    worker_label: "This Mac",
    steps: { transcribe: { status: "ok", at: created, sec: 1, model: "turbo" } },
    attempts: 1,
    ...rest,
    text: { ...text, copy },
  } as Dictation;
}

const s = (o: object) => ({ at: at(1), ...o });

export const D1 = dict({
  id: "smp-d1", mins: 4, app: { id: "com.apple.mail", name: "Mail" }, audio_sec: 6.2,
  text: { spoken: "um hi Sara thanks for the notes I'll send the revised budget by Thursday", cleaned: "Hi Sara, thanks for the notes. I'll send the revised budget by Thursday.", delivered: "cleaned" },
  steps: { transcribe: s({ status: "ok", sec: 1.1, model: "turbo" }), cleanup: s({ status: "ok", style: "light", sec: 2.4 }), paste: s({ status: "pasted", via: "cmd-v" }) } as Dictation["steps"],
});
export const D2 = dict({
  id: "smp-d2", mins: 11, app: { id: "com.tinyspeck.slackmacgap", name: "Slack" }, audio_sec: 4.8, status: "partial",
  text: { spoken: "can we move the stand-up to ten thirty tomorrow, the client call runs over" },
  steps: { transcribe: s({ status: "ok", sec: 0.9, model: "turbo" }), cleanup: s({ status: "client-timeout", style: "light", sec: 15 }), paste: s({ status: "pasted", via: "cmd-v" }) } as Dictation["steps"],
});
export const D3 = dict({
  id: "smp-d3", mins: 26, mode: "translate", target: "en", app: { id: "com.apple.Notes", name: "Notes" }, language: "ar", audio_sec: 5.5, model: "large-v3",
  text: { spoken: "ذكّرني أتصل بالبنك بخصوص التحويل يوم الأحد", translated: "Remind me to call the bank about the transfer on Sunday.", delivered: "translated" },
  steps: { transcribe: s({ status: "ok", sec: 1.6, model: "large-v3" }), translate: s({ status: "ok", path: "text_model", sec: 1.2 }), paste: s({ status: "copied", via: "clipboard", error: "Accessibility is off" }) } as Dictation["steps"],
});
export const D4 = dict({
  id: "smp-d4", mins: 48, app: { id: "com.apple.Safari", name: "Safari" }, language: null, audio_sec: 9.1, model: null, status: "failed",
  text: { delivered: "none" },
  steps: { transcribe: s({ status: "failed", code: "worker_offline", error: "the worker was offline" }) } as Dictation["steps"],
});
export const D5 = dict({
  id: "smp-d5", mins: 95, client: "linux", app: null, audio_sec: 3.2,
  text: { spoken: "docker compose logs app follow" },
  steps: { transcribe: s({ status: "ok", sec: 0.7, model: "turbo" }), cleanup: s({ status: "refused", style: "light", reason: "guard:length" }), paste: s({ status: "pasted", via: "typed" }) } as Dictation["steps"],
});
export const D6 = dict({
  id: "smp-d6", mins: 60 * 19 + 12, mode: "translate", target: "ar", app: { id: "com.apple.MobileSMS", name: "Messages" }, audio_sec: 3.9,
  text: { spoken: "I'll be ten minutes late, start without me", translated: "سأتأخر عشر دقائق، ابدؤوا بدوني", delivered: "translated" },
  steps: { transcribe: s({ status: "ok", sec: 0.8, model: "turbo" }), translate: s({ status: "ok", sec: 1.9 }), paste: s({ status: "pasted", via: "cmd-v" }) } as Dictation["steps"],
});
export const D7 = dict({
  id: "smp-d7", mins: 60 * 21 + 40, app: { id: "com.1password.1password", name: "1Password" }, audio_sec: 2.6, status: "partial",
  text: { spoken: "Shared vault for the studio team", cleaned: "Shared vault for the studio team.", delivered: "none" },
  steps: { transcribe: s({ status: "ok", sec: 0.6, model: "turbo" }), cleanup: s({ status: "ok", style: "light", sec: 1.8 }), paste: s({ status: "failed", error: "secure input field" }) } as Dictation["steps"],
});
export const D8 = dict({
  id: "smp-d8", mins: 60 * 24 * 9, app: { id: "com.apple.Notes", name: "Notes" }, audio_sec: 7.4, audio_available: false,
  text: { spoken: "groceries oat milk eggs coffee beans and the good bread", cleaned: "Groceries: oat milk, eggs, coffee beans and the good bread.", delivered: "cleaned" },
  steps: { transcribe: s({ status: "ok", sec: 1.2, model: "turbo" }), cleanup: s({ status: "ok", style: "light", sec: 2.1 }), paste: s({ status: "pasted", via: "cmd-v" }) } as Dictation["steps"],
});

export const SAMPLES: Dictation[] = [D1, D2, D3, D4, D5, D6, D7, D8];

// ---- #74 edit by voice: [sample] edit entries in the contract's shape ("P8.1 — Edit by voice")
type EditInput = Omit<DictInput, "text" | "mode"> & { instruction?: string | null; original?: string | null; edited?: string | null; delivered?: Dictation["text"]["delivered"] };
/** An edit entry as the backend builds it: `copy` = edited ?? original, `translated`/`cleaned` null. */
export function editDict(o: EditInput): Dictation {
  const { instruction = "make it formal", original = "hey can u send me the file by tmrw thx", edited = null, delivered = edited ? "edited" : "none", ...rest } = o;
  const d = dict({ ...rest, mode: "edit" });
  return {
    ...d,
    text: { spoken: instruction, translated: null, cleaned: null, copy: edited ?? original, delivered, truncated: false, instruction, original, edited },
  };
}
const es = (o: object) => ({ at: at(1), ...o });
const late = (o: object) => ({ at: at(0), ...o });

export const E_REPLACED = editDict({
  id: "smp-e1", mins: 2, app: { id: "com.apple.mail", name: "Mail" }, audio_sec: 1.6,
  edited: "Could you please send me the file by tomorrow? Thank you.",
  steps: { transcribe: es({ status: "ok", sec: 0.6, model: "turbo" }), edit: es({ status: "ok", op: "formal", model: "sample-7b-instruct", engine: "local", sec: 2.1 }), paste: late({ status: "pasted", via: "cmd-v" }) } as Dictation["steps"],
});
export const E_TERMINAL = editDict({
  id: "smp-e2", mins: 9, app: { id: "com.apple.Terminal", name: "Terminal" }, audio_sec: 1.2, instruction: "shorter",
  original: "this commit fixes the bug where the clear button had no styles", edited: "Fix the unstyled Clear button",
  steps: { transcribe: es({ status: "ok", sec: 0.5, model: "turbo" }), edit: es({ status: "ok", op: "shorter", model: "sample-7b-instruct", sec: 1.4, via: "copy" }), paste: late({ status: "copied", via: "clipboard", reason: "terminal" }) } as Dictation["steps"],
});
export const E_GUARD = editDict({
  id: "smp-e3", mins: 18, app: { id: "com.tinyspeck.slackmacgap", name: "Slack" }, audio_sec: 1.1, status: "partial", instruction: "make it shorter", original: "ok thanks",
  steps: { transcribe: es({ status: "ok", sec: 0.4, model: "turbo" }), edit: es({ status: "refused", op: "shorter", reason: "guard:length", model: "sample-7b-instruct", sec: 1.2 }) } as Dictation["steps"],
});
export const E_NOT_EDIT = editDict({
  id: "smp-e4", mins: 37, app: { id: "com.apple.Notes", name: "Notes" }, audio_sec: 2.0, status: "partial", instruction: "what time is it in Tokyo", original: "Flight lands 06:40 local",
  steps: { transcribe: es({ status: "ok", sec: 0.7, model: "turbo" }), edit: es({ status: "refused", code: "not_an_edit", error: "That isn't an edit" }) } as Dictation["steps"],
});
export const E_NO_MODEL = editDict({
  id: "smp-e5", mins: 64, app: { id: "com.apple.mail", name: "Mail" }, audio_sec: 1.4, status: "partial", instruction: "fix the grammar", original: "their going to the meeting tomorow",
  steps: { transcribe: es({ status: "ok", sec: 0.5, model: "turbo" }), edit: es({ status: "failed", code: "no_text_model", error: "no local text model" }) } as Dictation["steps"],
});
export const E_ARABIC = editDict({
  id: "smp-e6", mins: 80, app: { id: "net.whatsapp.WhatsApp", name: "WhatsApp" }, audio_sec: 1.9, instruction: "translate to Arabic",
  original: "See you at the station at six", edited: "نشوفك في المحطة الساعة ستة",
  steps: { transcribe: es({ status: "ok", sec: 0.6, model: "turbo" }), edit: es({ status: "ok", op: "translate", target: "ar", model: "sample-7b-instruct", sec: 1.8 }), paste: late({ status: "pasted", via: "cmd-v" }) } as Dictation["steps"],
});
export const E_NOT_HEARD = editDict({
  id: "smp-e7", mins: 95, app: { id: "com.apple.mail", name: "Mail" }, audio_sec: 0.8, status: "failed", instruction: null, original: "Thanks for the update",
  steps: { transcribe: es({ status: "failed", code: "failed" }) } as Dictation["steps"],
});
export const EDITS = [E_REPLACED, E_TERMINAL, E_GUARD, E_NOT_EDIT, E_NO_MODEL, E_ARABIC, E_NOT_HEARD];

// ---- #75 the assistant key: [sample] assistant entries in the plan's shape (P8.1 item 4 §4.4 / tools/p75-sample.cjs)
type AskInput = Omit<DictInput, "text" | "mode"> & { command?: string | null; answer?: string | null; a?: Partial<NonNullable<Dictation["steps"]["assistant"]>> | null };
/** An assistant entry as the backend builds it: `command` = spoken, `copy` = answer ?? command. */
export function askDict(o: AskInput): Dictation {
  const { command = "summarise my last recording", answer = null, a, steps, ...rest } = o;
  const d = dict({ ...rest, mode: "assistant" });
  const created = d.created_at;
  const st: Dictation["steps"] = steps ?? {
    transcribe: { status: "ok", at: created, sec: 0.6, model: "turbo" },
    ...(a === null ? {} : { assistant: { status: "ok", at: created, source: "pattern", model: "sample-7b-instruct", engine: "local", ...(a ?? {}) } as NonNullable<Dictation["steps"]["assistant"]> }),
  };
  return {
    ...d,
    steps: st,
    text: { spoken: command, command, answer, translated: null, cleaned: null, copy: answer ?? command, delivered: answer ? "answered" : "none", truncated: false },
  };
}
const SYNC = "job-weekly";
export const A_SUMMARY = askDict({
  id: "smp-a1", mins: 1, app: { id: "com.apple.mail", name: "Mail" }, audio_sec: 1.8,
  answer: "Weekly sync: the launch moves to 24 Nov; Sara owns the pricing page.\n• Launch date moved from 17 to 24 Nov.\n• Sara updates the pricing page by Thursday.",
  links: [{ path: `/#/job/${SYNC}`, label: "Weekly sync" }],
  a: { intent: "summarise", args_public: { target: "last" }, target_job_id: SYNC, sec: 6.8, client: ["copied"], understood: "Summarise “Weekly sync” (10 Nov, 42 min)" },
});
export const A_CLOUD = askDict({
  id: "smp-a2", mins: 9, app: { id: "com.tinyspeck.slackmacgap", name: "Slack" }, audio_sec: 2.6, command: "what did we say about the budget last week",
  answer: "You agreed to cap the Q1 tools budget at 4 000 [1]. Ahmed asked for the hosting costs to be split per team [2].",
  links: [{ path: `/#/job/${SYNC}?t=812`, label: "Weekly sync · 13:32" }, { path: "/#/job/job-budget?t=95", label: "Budget review · 01:35" }],
  a: { intent: "ask", sec: 4.1, client: ["dismissed"], model: "sample-cloud-model", engine: "cloud", cloud: true, understood: "Search your recordings from last week for “the budget”" },
});
export const A_DECLINED = askDict({
  id: "smp-a3", mins: 27, audio_sec: 2.2, status: "partial", command: "generate the documents for the weekly sync",
  links: [{ path: `/#/job/${SYNC}`, label: "Weekly sync" }],
  a: { status: "declined", intent: "documents", target_job_id: SYNC, sec: 0.4, client: ["declined"], model: null, understood: "Generate documents for “Weekly sync” with Claude · Anthropic (cloud, paid)" },
});
export const A_ARABIC = askDict({
  id: "smp-a4", mins: 62, language: "ar", app: { id: "com.apple.Notes", name: "Notes" }, command: "لخّص اجتماع أمس",
  answer: "اجتماع التخطيط: تأجيل الإطلاق أسبوعاً واحداً.\n• نُقل موعد الإطلاق إلى ٢٤ نوفمبر.",
  links: [{ path: "/#/job/job-plan", label: "تخطيط الإطلاق" }],
  a: { intent: "summarise", target_job_id: "job-plan", sec: 7.9, client: ["copied"], understood: "لخّص «تخطيط الإطلاق» (٩ نوفمبر، ٢٨ دقيقة)" },
});
export const A_REFUSED = askDict({
  id: "smp-a5", mins: 180, audio_sec: 1.5, status: "partial", command: "what's the weather tomorrow",
  a: { status: "refused", intent: "none", code: "unsupported", source: "model", sec: 0.9, client: ["dismissed"], understood: "Not something I can do" },
});
export const A_NOCHOICE = askDict({
  id: "smp-a6", mins: 300, audio_sec: 1.9, status: "partial", command: "summarise the design review",
  a: { status: "failed", intent: "summarise", code: "no_choice", sec: 0.5, client: ["dismissed"], model: null, understood: "Summarise “design review” — 3 recordings match" },
});
export const A_OPEN = askDict({
  id: "smp-a7", mins: 1200, audio_sec: 1.2, command: "open my last recording", answer: "Opening “Weekly sync”.",
  links: [{ path: `/#/job/${SYNC}`, label: "Weekly sync" }],
  a: { intent: "open", target_job_id: SYNC, model: null, engine: null, sec: 0.1, client: ["opened"], understood: "Open “Weekly sync”" },
});
export const A_NO_MODEL = askDict({
  id: "smp-a8", mins: 400, audio_sec: 1.4, status: "partial", command: "what did Ahmed say about hosting",
  a: { status: "failed", intent: "ask", code: "no_text_model", model: null, engine: null, sec: 0.2, understood: "Search your recordings for “hosting”" },
});
export const A_RUNNING = askDict({
  id: "smp-a9", mins: 0, audio_sec: 1.7, status: "running", command: "summarise yesterday's meeting",
  a: { status: "running", intent: "summarise", task_id: "task-9", progress: { step: "summarising part 2 of 4", done: 1, total: 4 }, understood: "Summarise “Planning” (9 Nov, 64 min)" },
});
export const A_NOT_HEARD = askDict({
  id: "smp-a10", mins: 500, audio_sec: 0.6, status: "failed", command: null, a: null,
  steps: { transcribe: { status: "failed", at: at(500), code: "no_speech" } } as Dictation["steps"],
});
export const ASKS = [A_SUMMARY, A_CLOUD, A_DECLINED, A_ARABIC, A_REFUSED, A_NOCHOICE, A_OPEN];
