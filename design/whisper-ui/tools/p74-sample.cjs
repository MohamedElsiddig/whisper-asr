/**
 * #74 Edit by voice — [sample] dictation entries in the contract's shape (docs/plans/P8.1-PLAN.md §3–§4, "History"):
 * mode `edit`, `text.instruction` / `text.original` / `text.edited`, `steps.edit`, `delivered: "edited"`.
 * Every text, app and time is invented for the review; nothing comes from the owner's machine.
 */
function takes(now = Date.now(), patch = {}) {
  const at = (m) => new Date(now - m * 60000).toISOString();
  const ok = { status: "ok", sec: 0.6, model: "turbo" };
  const D = (o) => {
    const created = at(o.mins);
    const steps = {};
    for (const [k, v] of Object.entries(o.steps)) steps[k] = { at: created, ...v };
    let text;
    if (o.mode === "edit") {
      text = { spoken: o.instruction, instruction: o.instruction, original: o.original, edited: o.edited ?? null, translated: null, cleaned: null,
        delivered: o.edited && ["pasted", "copied"].includes(steps.paste?.status) ? "edited" : "none", truncated: false };
      text.copy = text.edited ?? text.original;
    } else {
      text = { spoken: o.spoken ?? null, translated: o.translated ?? null, cleaned: o.cleaned ?? null, delivered: o.delivered ?? "spoken", truncated: false };
      text.copy = text.cleaned ?? text.translated ?? text.spoken;
    }
    const e = steps.edit;
    const status = o.mode === "edit"
      ? (!text.instruction ? "failed" : e?.status === "ok" && text.delivered === "edited" ? "ok" : e?.status === "running" ? "running" : "partial")
      : "ok";
    const d = { id: o.id, job_id: `01JSAMPLEEDIT${o.id.slice(-2).toUpperCase()}`, created_at: created, updated_at: created, client: "mac", client_version: "0.1.0",
      mode: o.mode ?? "dictate", target: o.target ?? null, app: o.app ?? null, status, language: o.language ?? "en", audio_sec: o.audio_sec ?? 2.1, audio_available: true,
      model: "large-v3-turbo", worker_label: "This Mac", text, steps, attempts: 1 };
    return patch[o.id] ? patch[o.id](d) : d;
  };
  const pasted = { status: "pasted", via: "cmd-v" };
  return [
    D({ id: "smp-e1", mins: 3, mode: "edit", app: { id: "com.apple.mail", name: "Mail" }, audio_sec: 1.6, instruction: "make it formal",
      original: "hey can u send me the file by tmrw thx", edited: "Could you please send me the file by tomorrow? Thank you.",
      steps: { transcribe: ok, edit: { status: "ok", op: "formal", target: null, model: "sample-7b-instruct", engine: "local", sec: 2.1, via: "ax" }, paste: pasted } }),
    D({ id: "smp-e2", mins: 12, mode: "edit", app: { id: "com.google.Chrome", name: "Google Chrome", site: "slack" }, audio_sec: 2.0, instruction: "translate it to Arabic",
      original: "Running ten minutes late, start the stand-up without me.", edited: "متأخر عشر دقائق، ابدؤوا الاجتماع بدوني.",
      steps: { transcribe: ok, edit: { status: "ok", op: "translate", target: "ar", model: "sample-7b-instruct", engine: "local", sec: 1.8, via: "copy" }, paste: pasted } }),
    D({ id: "smp-d1", mins: 20, app: { id: "com.apple.mail", name: "Mail" }, audio_sec: 6.2, spoken: "um hi Sara thanks for the notes I'll send the revised budget by Thursday",
      cleaned: "Hi Sara, thank you for the notes. I will send the revised budget by Thursday.", delivered: "cleaned",
      steps: { transcribe: { ...ok, sec: 1.1 }, cleanup: { status: "ok", style: "formal", sec: 2.4, tone: { source: "category", match: "email" } }, paste: pasted } }),
    D({ id: "smp-e3", mins: 34, mode: "edit", app: { id: "com.apple.Terminal", name: "Terminal" }, audio_sec: 1.4, instruction: "fix the grammar",
      original: "fix bug where the the pill dont hide after paste", edited: "Fix bug where the pill doesn't hide after paste",
      steps: { transcribe: ok, edit: { status: "ok", op: "grammar", target: null, model: "sample-7b-instruct", engine: "local", sec: 1.2, via: "ax" }, paste: { status: "copied", reason: "terminal" } } }),
    D({ id: "smp-e4", mins: 58, mode: "edit", app: { id: "com.apple.Notes", name: "Notes" }, audio_sec: 1.9, instruction: "what's the weather tomorrow",
      original: "Pick up the dry cleaning, call the plumber about the kitchen tap.", edited: null,
      steps: { transcribe: ok, edit: { status: "refused", op: "free", code: "not_an_edit", model: "sample-7b-instruct", engine: "local", sec: 0.9 } } }),
    D({ id: "smp-d4", mins: 75, mode: "translate", target: "en", app: { id: "com.apple.Notes", name: "Notes" }, language: "ar", audio_sec: 5.5,
      spoken: "ذكّرني أتصل بالبنك بخصوص التحويل يوم الأحد", translated: "Remind me to call the bank about the transfer on Sunday.", delivered: "translated",
      steps: { transcribe: { ...ok, model: "large-v3", sec: 1.6 }, translate: { status: "ok", path: "text_model", sec: 1.2, style: "standard", tone: { source: "rule", match: "com.apple.Notes" } }, paste: pasted } }),
    D({ id: "smp-e5", mins: 60 * 19, mode: "edit", app: { id: "com.apple.iWork.Pages", name: "Pages" }, audio_sec: 1.3, instruction: "make it shorter",
      original: "The second-quarter numbers came in better than we expected, mainly because the new pricing started a month early.", edited: null,
      steps: { transcribe: ok, edit: { status: "refused", op: "shorter", reason: "guard:length", model: "sample-7b-instruct", engine: "local", sec: 2.6 } } }),
    D({ id: "smp-e6", mins: 60 * 21, mode: "edit", app: { id: "com.apple.mail", name: "Mail" }, audio_sec: 3.4, instruction: "make it friendlier and add a thank-you at the end",
      original: "The invoice is attached. Payment is due in 14 days.", edited: null,
      steps: { transcribe: ok, edit: { status: "client-timeout", op: "free", model: "sample-7b-instruct", engine: "local", sec: 32 } } }),
    D({ id: "smp-d8", mins: 60 * 24 * 9, app: { id: "com.apple.Notes", name: "Notes" }, audio_sec: 7.4, spoken: "groceries oat milk eggs coffee beans and the good bread",
      cleaned: "Groceries: oat milk, eggs, coffee beans and the good bread.", delivered: "cleaned",
      steps: { transcribe: { ...ok, sec: 1.2 }, cleanup: { status: "ok", style: "light", sec: 2.1 }, paste: pasted } }),
  ];
}
module.exports = { takes };
