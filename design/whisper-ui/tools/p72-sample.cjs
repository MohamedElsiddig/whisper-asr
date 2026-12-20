/**
 * #72 Dictation history — [sample] dictation entries, shaped like docs/plans/P8.1-PLAN.md §3 `Dictation`.
 * Every text, app name and time is invented for the review; nothing comes from the owner's machine.
 * Times are relative to "now" so they sit among the VITE_MOCK preview's own sample recordings.
 */
const MIN = 60_000;
function sample(now = Date.now()) {
  const at = (m) => new Date(now - m * MIN).toISOString();
  const E = (o) => ({ attempts: 1, client_version: "0.1.0", audio_available: true, target: null, translated: null, cleaned: null, ...o });
  return [
    E({ id: "smp-d1", job: "01JSAMPLEDICT0001", created_at: at(4), client: "mac", mode: "dictate", app: "Mail", language: "en", audio_sec: 6.2, model: "turbo",
      spoken: "um hi Sara thanks for the notes I'll send the revised budget by Thursday",
      cleaned: "Hi Sara, thanks for the notes. I'll send the revised budget by Thursday.", delivered: "cleaned",
      steps: { transcribe: { status: "ok", sec: 1.1 }, cleanup: { status: "ok", style: "light", sec: 2.4 }, paste: { status: "pasted", via: "cmd-v" } } }),
    E({ id: "smp-d2", job: "01JSAMPLEDICT0002", created_at: at(11), client: "mac", mode: "dictate", app: "Slack", language: "en", audio_sec: 4.8, model: "turbo",
      spoken: "can we move the stand-up to ten thirty tomorrow, the client call runs over", delivered: "spoken",
      steps: { transcribe: { status: "ok", sec: 0.9 }, cleanup: { status: "client-timeout", style: "light", sec: 15 }, paste: { status: "pasted", via: "cmd-v" } } }),
    E({ id: "smp-d3", job: "01JSAMPLEDICT0003", created_at: at(26), client: "mac", mode: "translate", target: "en", app: "Notes", language: "ar", audio_sec: 5.5, model: "large-v3",
      heard: "ذكّرني أتصل بالبنك بخصوص التحويل يوم الأحد",
      spoken: "Remind me to call the bank about the transfer on Sunday.", delivered: "spoken",
      steps: { transcribe: { status: "ok", sec: 1.6 }, translate: { status: "ok" }, cleanup: { status: "skipped" }, paste: { status: "copied", error: "Accessibility is off" } } }),
    E({ id: "smp-d4", job: null, created_at: at(48), client: "mac", mode: "dictate", app: "Safari", language: null, audio_sec: 9.1, model: null,
      spoken: null, delivered: "none",
      steps: { transcribe: { status: "failed", code: "worker_offline", error: "the worker was offline" }, paste: { status: "not-reported" } } }),
    E({ id: "smp-d5", job: "01JSAMPLEDICT0005", created_at: at(95), client: "linux", mode: "dictate", app: null, language: "en", audio_sec: 3.2, model: "turbo",
      spoken: "docker compose logs app follow", delivered: "spoken",
      steps: { transcribe: { status: "ok", sec: 0.7 }, cleanup: { status: "refused", style: "light", reason: "it changed the meaning" }, paste: { status: "pasted", via: "wtype" } } }),
    E({ id: "smp-d6", job: "01JSAMPLEDICT0006", created_at: at(60 * 19 + 12), client: "mac", mode: "translate", target: "ar", app: "Messages", language: "en", audio_sec: 3.9, model: "turbo",
      spoken: "I'll be ten minutes late, start without me", translated: "سأتأخر عشر دقائق، ابدؤوا بدوني", delivered: "translated",
      steps: { transcribe: { status: "ok", sec: 0.8 }, translate: { status: "ok", sec: 1.9 }, cleanup: { status: "skipped" }, paste: { status: "pasted", via: "cmd-v" } } }),
    E({ id: "smp-d7", job: "01JSAMPLEDICT0007", created_at: at(60 * 21 + 40), client: "mac", mode: "dictate", app: "1Password", language: "en", audio_sec: 2.6, model: "turbo",
      spoken: "Shared vault for the studio team", cleaned: "Shared vault for the studio team.", delivered: "none",
      steps: { transcribe: { status: "ok", sec: 0.6 }, cleanup: { status: "ok", style: "light", sec: 1.8 }, paste: { status: "failed", error: "secure input field" } } }),
    E({ id: "smp-d8", job: "01JSAMPLEDICT0008", created_at: at(60 * 24 * 9), client: "mac", mode: "dictate", app: "Notes", language: "en", audio_sec: 7.4, model: "turbo", audio_available: false,
      spoken: "groceries oat milk eggs coffee beans and the good bread", cleaned: "Groceries: oat milk, eggs, coffee beans and the good bread.", delivered: "cleaned",
      steps: { transcribe: { status: "ok", sec: 1.2 }, cleanup: { status: "ok", style: "light", sec: 2.1 }, paste: { status: "pasted", via: "cmd-v" } } }),
  ];
}

/** What today's History shows for the same takes: anonymous `api` jobs called take.wav / rec.wav (no failed take 4). */
function todaysJobs(entries) {
  return entries.filter((e) => e.job).map((e) => ({
    id: e.job, filename: e.client === "linux" ? "rec.wav" : "take.wav", source: "api", size_bytes: Math.round(e.audio_sec * 32000), audio_sec: e.audio_sec,
    language_req: "auto", language: e.language, language_source: "detected", prompt: "", status: "done", progress: 1, eta_sec: null,
    chunks_done: 1, chunks_total: 1, queue_position: null, error: null, created_at: e.created_at, started_at: e.created_at, finished_at: e.created_at,
    processing_sec: e.steps.transcribe.sec, speed_x: Math.round((e.audio_sec / e.steps.transcribe.sec) * 10) / 10, segment_count: 1,
    audio_available: e.audio_available, documents: { status: "none", error: null, files: [], provider_label: null, model: null },
    worker_id: "wk_mac", worker_label: "This Mac", channels: 1, model: e.model, marks: [], quiet: null,
    task: e.mode === "translate" && e.target === "en" ? "translate" : "transcribe",
  }));
}

function jobDetail(e) {
  const j = todaysJobs([e])[0];
  return { ...j, segments: [{ idx: 0, start: 0, end: e.audio_sec, text: e.spoken }], ...(e.heard ? { source_text: e.heard } : {}) };
}

/** Today's Dictation card state (System → Machines & models → Dictation), a [sample] Mac install. */
const DICTATE = {
  platform: "darwin", helper: { online: true }, installed: true, version: "0.1.0", running: true, autostart: true,
  shortcuts: { dictate: "RightAlt", translate: "Ctrl+Alt+T" }, chords: { dictate: "RightAlt", translate: "Ctrl+Alt+T" },
  kde_ok: false, kde_settings: false, app_url: "http://localhost:9000", translate_target: "en", shortcut_mode: "hold", hold_available: true,
  chords_owned: "app", launch_at_login: true, toolchain: true,
  permissions: { microphone: "granted", accessibility: "granted", input_monitoring: "granted", restart_needed: false },
  cleanup: { mode: "on", style: "light", timeout_sec: 15 }, action: null,
};

module.exports = { sample, todaysJobs, jobDetail, DICTATE };
