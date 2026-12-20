/**
 * #75 Assistant key — [sample] dictation entries in the contract's shape (docs/plans/P8.1-PLAN.md Item 4 §4.4 "History: mode
 * `assistant`"): mode `assistant`, `text.command` (= spoken), `text.answer`, `text.copy` = answer ?? command, `links[]`,
 * `steps.assistant {status, at, sec, intent, args_public, source, target_job_id, model, engine, code}`, `delivered: "answered"`.
 * Two fields are design proposals (spec §3.2): `steps.assistant.understood` (the reply's "understood" line, kept) and
 * `steps.assistant.client` (the client's report: copied | opened | spoken | confirmed | declined | dismissed).
 * Mixed with the #74 sample takes (dictate / translate / edit) so the page reads like a real day.
 * Every command, answer, recording title and time is invented for the review; nothing comes from the owner's machine.
 */
const { takes: editTakes } = require("./p74-sample.cjs");

function assistantTakes(now = Date.now(), patch = {}) {
  const at = (m) => new Date(now - m * 60000).toISOString();
  const A = (o) => {
    const created = at(o.mins);
    const a = o.a ? { at: created, source: "pattern", model: "sample-7b-instruct", engine: "local", ...o.a } : null;
    const steps = { transcribe: { at: created, status: o.heard === false ? "failed" : "ok", sec: o.tsec ?? 0.6, model: "turbo", ...(o.heard === false ? { code: "no_speech" } : {}) } };
    if (a) steps.assistant = a;
    const answer = o.answer ?? null;
    const text = { spoken: o.command ?? null, command: o.command ?? null, answer, translated: null, cleaned: null,
      delivered: answer && ["ok"].includes(a?.status) ? "answered" : "none", truncated: false };
    text.copy = answer ?? text.command;
    const ok = a && ["ok", "chosen"].includes(a.status);
    const status = !o.command ? "failed" : a?.status === "running" || a?.status === "confirm" ? "running" : ok ? "ok" : "partial";
    const d = { id: o.id, job_id: `01JSAMPLEASK${o.id.slice(-2).toUpperCase()}`, created_at: created, updated_at: created, client: o.client ?? "mac", client_version: "0.1.0",
      mode: "assistant", target: null, app: o.app ?? null, status, language: o.language ?? "en", audio_sec: o.audio_sec ?? 2.0, audio_available: true,
      model: "large-v3-turbo", worker_label: "This Mac", text, steps, attempts: 1, links: o.links ?? [] };
    return patch[o.id] ? patch[o.id](d) : d;
  };
  const sync = "01JSAMPLEJOBWEEKLY";
  return [
    A({ id: "smp-a1", mins: 1, app: { id: "com.apple.mail", name: "Mail" }, audio_sec: 1.8, command: "summarise my last recording",
      answer: "Weekly sync: the launch moves to 24 Nov; Sara owns the pricing page.\n• Launch date moved from 17 to 24 Nov (QA needs one more week).\n• Sara updates the pricing page by Thursday.\n• Open question: do we keep the free tier for existing teams?",
      links: [{ path: `/#/job/${sync}`, label: "Weekly sync" }],
      a: { status: "ok", intent: "summarise", args_public: { target: "last", length: "short", lang: "en" }, target_job_id: sync, sec: 6.8, client: "copied",
        understood: "Summarise “Weekly sync” (10 Nov, 42 min)" } }),
    A({ id: "smp-a2", mins: 9, app: { id: "com.tinyspeck.slackmacgap", name: "Slack" }, audio_sec: 2.6, command: "what did we say about the budget last week",
      answer: "You agreed to cap the Q1 tools budget at 4 000 and to review it again in January [1]. Ahmed asked for the hosting costs to be split per team [2].",
      links: [{ path: `/#/job/${sync}?t=812`, label: "Weekly sync · 13:32" }, { path: "/#/job/01JSAMPLEJOBBUDGET?t=95", label: "Budget review · 01:35" }],
      a: { status: "ok", intent: "ask", args_public: { scope: "recordings", since: "last_week", lang: "en" }, sec: 4.1, client: "dismissed",
        model: "sample-cloud-model", engine: "cloud", provider: "OpenCode Go", understood: "Search your recordings from last week for “the budget”" } }),
    A({ id: "smp-a3", mins: 27, audio_sec: 2.2, command: "generate the documents for the weekly sync",
      links: [{ path: `/#/job/${sync}`, label: "Weekly sync" }],
      a: { status: "declined", intent: "documents", args_public: { target: "named" }, target_job_id: sync, sec: 0.4, client: "declined", model: null,
        understood: "Generate documents for “Weekly sync” with Claude · Anthropic (cloud, paid)" } }),
    A({ id: "smp-a4", mins: 62, language: "ar", app: { id: "com.apple.Notes", name: "Notes" }, audio_sec: 2.0, command: "لخّص اجتماع أمس",
      answer: "اجتماع التخطيط: تأجيل الإطلاق أسبوعاً واحداً.\n• نُقل موعد الإطلاق إلى ٢٤ نوفمبر.\n• سارة تحدّث صفحة الأسعار قبل الخميس.",
      links: [{ path: "/#/job/01JSAMPLEJOBPLAN", label: "تخطيط الإطلاق" }],
      a: { status: "ok", intent: "summarise", args_public: { target: "date", length: "short", lang: "ar" }, target_job_id: "01JSAMPLEJOBPLAN", sec: 7.9, client: "copied",
        understood: "لخّص «تخطيط الإطلاق» (٩ نوفمبر، ٢٨ دقيقة)" } }),
    A({ id: "smp-a5", mins: 60 * 3, audio_sec: 1.5, command: "what's the weather tomorrow",
      answer: null,
      a: { status: "refused", intent: "none", code: "unsupported", source: "model", sec: 0.9, client: "dismissed",
        understood: "Not something I can do" } }),
    A({ id: "smp-a6", mins: 60 * 5, audio_sec: 1.9, command: "summarise the design review",
      answer: null,
      a: { status: "failed", intent: "summarise", code: "no_choice", args_public: { target: "named" }, sec: 0.5, client: "dismissed", model: null,
        understood: "Summarise “design review” — 3 recordings match" } }),
    A({ id: "smp-a7", mins: 60 * 20, audio_sec: 1.2, command: "open my last recording", answer: "Opening “Weekly sync”.",
      links: [{ path: `/#/job/${sync}`, label: "Weekly sync" }],
      a: { status: "ok", intent: "open", args_public: { what: "last_recording" }, target_job_id: sync, source: "pattern", model: null, engine: null, sec: 0.1, client: "opened",
        understood: "Open “Weekly sync”" } }),
  ];
}

/** The #74 takes + the assistant takes, newest first (the page sorts by created_at). */
function takes(now = Date.now(), patch = {}) {
  return [...assistantTakes(now, patch), ...editTakes(now, patch)].sort((x, y) => (x.created_at < y.created_at ? 1 : -1));
}
module.exports = { takes, assistantTakes };
