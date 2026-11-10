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
