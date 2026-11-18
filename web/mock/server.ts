/**
 * Dev-only mock of docs/API-CONTRACT.md, mounted into the Vite dev/preview server when VITE_MOCK=1.
 * It runs in Node (vite.config.ts), so nothing here ever reaches the production bundle.
 *
 * Review hooks:
 *   GET /__mock/reset?scenario=running|done|empty&providers=all|none&loaded=1|0&freeze=1
 *   #72: &dict=empty|off|offkept|error|slow (the Dictation page's states)
 *   #84-4: &past=idle|running|done|none|no_model|cloud_off (System → Notes → Past recordings)
 *   #77: &dictate=remote|unreachable|local (the Dictation card's app_url) · &tls=off · &pair=http|loopback|full|slow
 *        (POST /api/dictate/pairings; a waiting code is traded by the [sample] "Studio Mac" after 12 s, slow = never)
 *   #92: &conn=empty (System → Connections → Connectors with none saved). A secret containing "bad" fails Test.
 */
import type { IncomingMessage, ServerResponse } from "node:http";
import type { Plugin } from "vite";

type Status = "queued" | "running" | "done" | "failed" | "cancelled";
interface Seg { idx: number; start: number; end: number; text: string; speaker?: "you" | "others" | null; filtered?: boolean; filter_reason?: "silent" | "filler" | "call_long_span" | null; speaker_key?: string; speaker_name?: string; speaker_manual?: boolean }
interface DocFile { kind: "srs" | "translation"; format: "html" | "pdf"; name: string; url: string; host_path: string; title?: string }
interface Job {
  id: string; filename: string; source: "upload" | "record" | "api" | "mcp" | "meeting"; size_bytes: number; recorded_at?: string | null; audio_sec: number | null;
  language_req: "ar" | "en" | "auto"; language: string | null; language_source: "detected" | "chosen" | null; prompt: string; status: Status; progress: number; eta_sec: number | null; chunks_done: number; chunks_total: number | null;
  queue_position: number | null; error: string | null; created_at: string; started_at: string | null; finished_at: string | null;
  processing_sec: number | null; speed_x: number | null; segment_count: number; audio_available: boolean;
  documents: { status: "none" | "running" | "done" | "failed"; error: string | null; files: DocFile[]; provider_label: string | null; model: string | null; doc_type?: "srs" | "notes" | "mixed" | null; generated_at?: string | null };
  segments: Seg[];
  _speed: number; // simulated speed
  worker_id: string | null; worker_label: string | null;
  channels: 1 | 2;
  marks?: { t: number; note: string }[];
  model: "turbo" | "large-v3";
  mic_note?: "no_speech" | null;
  hidden_count?: { you: number; others: number } | null;
  /** P3.8 · S2: what the quiet-speech boost did (sample data for the console preview). */
  quiet?: { gain_db: number; rms_before: number; rms_after: number; snr_db: number | null; peak: number; reason: "loud" | "noisy" | "none" | "off" | "boost"; mode: "auto" | "off" | "always"; limited?: boolean } | null;
  _hidden?: Seg[];
  /** P4: the speakers post-step, and its speakers (internal; the API sends `speakers_list`). */
  speakers: typeof NO_SPK;
  _spk?: MSpk[];
}
interface Worker {
  id: string; name: string; kind: "native" | "openai_compatible"; url: string; has_token: boolean; token_hint: string | null; model: string | null;
  is_default: boolean; enabled: boolean; builtin: boolean; status: "ready" | "busy" | "offline" | "model_missing" | "auth_failed";
  device: string | null; model_line: string | null; latency_ms: number | null; last_seen_at: string | null;
}
type ModelKey = "turbo" | "large-v3";
interface Variant {
  model: ModelKey; status: "queued" | "running" | "done" | "failed" | "cancelled"; progress: number; eta_sec: number | null;
  processing_sec: number | null; speed_x: number | null; error: string | null; segments?: Seg[];
}
const LV3_ID = "mlx-community/whisper-large-v3-mlx";
const LV3_TOTAL = 3_317_000_000;
interface Provider {
  id: string; kind: "anthropic" | "openai" | "opencode_zen" | "opencode_go" | "openai_compatible"; label: string; base_url: string | null; model: string;
  has_key: boolean; key_hint: string | null; is_default: boolean; enabled: boolean; last_test: { ok: boolean; at: string; error: string | null } | null;
  _key?: string;
}

const GB = 1024 ** 3;
const AR = [
  "لا أقلص بسنة، بسانة، بس إذا وضحت البكتر وبدأنا",
  "الآن مئة بالمئة نشتغل على هاي التاسك بالشكل الواضح،",
  "ويأني لا أعتقد أن تأخذ وقت كثير منك،",
  "يعني ما بدي أقول إنه ما بدي أحطك",
  "بمأزق بس قصدي...",
];
const AR_STARTS = [0, 4, 9, 13, 17];
const AR_LONG = [
  "خلينا نبدأ بالمتطلبات الأساسية للنظام قبل ما ندخل بالتفاصيل،",
  "أول شي لازم يكون في لوحة تحكم بسيطة للمستخدم،",
  "والـ API لازم يكون متوافق مع OpenAI عشان نقدر نستخدمه من أي مكان،",
  "بالنسبة للتخزين، الملفات الصوتية تنحذف بعد سبع أيام،",
  "بس النصوص تضل محفوظة بقاعدة البيانات.",
  "طيب، وبالنسبة للترجمة الإنجليزية، هل نحتاجها لكل اجتماع؟",
  "أيوه، خاصة لما يكون في عملاء من برا.",
  "تمام، رح أكتب الـ SRS وأرسله لك بكرة.",
];
const EN = [
  "Okay, let's get started with the weekly sync.",
  "First item is the deployment timeline for the new console.",
  "We agreed the API stays OpenAI-compatible so existing scripts keep working.",
  "Retention is seven days for audio, transcripts are kept.",
  "Any blockers before we move on?",
  "Nothing from my side, the worker is stable on the GPU.",
];

const iso = (ms: number) => new Date(ms).toISOString();
let seq = 0;
const ulid = () => `01JMOCK${(Date.now() + seq++).toString(36).toUpperCase().padStart(10, "0")}${String(seq).padStart(4, "0")}`;

function makeSegments(lang: string, dur: number): Seg[] {
  if (lang === "ar" && Math.abs(dur - 20) < 0.01) return AR.map((t, i) => ({ idx: i, start: AR_STARTS[i], end: i < 4 ? AR_STARTS[i + 1] : 20, text: t }));
  const src = lang === "en" ? EN : AR_LONG;
  const out: Seg[] = [];
  let t = 0, i = 0;
  while (t < dur - 0.5 && out.length < 6000) {
    const len = 3.5 + ((i * 7) % 5);
    out.push({ idx: i, start: +t.toFixed(2), end: +Math.min(dur, t + len).toFixed(2), text: src[i % src.length] });
    t += len;
    i++;
  }
  return out;
}

/** Two-channel call: alternate turns between You (L) and Others (R), Others talking more. */
function withSpeakers(segs: Seg[]): Seg[] {
  const pattern: ("you" | "others")[] = ["others", "others", "you", "others", "you", "you", "others"];
  return segs.map((x, i) => ({ ...x, speaker: pattern[i % pattern.length] }));
}

function job(p: Partial<Job> & { filename: string; created: number; dur: number | null; lang?: string; status?: Status; speed?: number }): Job {
  const status = p.status ?? "done";
  const lang = p.lang ?? "ar";
  const speed = p.speed ?? 22;
  const proc = p.dur != null ? +(p.dur / speed).toFixed(2) : null;
  const segs = status === "done" && p.dur ? makeSegments(lang, p.dur) : [];
  return {
    id: p.id ?? ulid(),
    filename: p.filename,
    source: p.source ?? "upload",
    size_bytes: p.size_bytes ?? Math.round((p.dur ?? 30) * 16000),
    audio_sec: p.dur,
    language_req: (p.language_req ?? (lang === "en" ? "en" : "ar")) as Job["language_req"],
    language: status === "done" || status === "running" ? lang : null,
    language_source: status === "done" || status === "running" ? ((p.language_req ?? (lang === "en" ? "en" : "ar")) === "auto" ? "detected" : "chosen") : null,
    prompt: p.prompt ?? "",
    status,
    progress: status === "done" ? 1 : 0,
    eta_sec: null,
    chunks_done: status === "done" ? Math.max(1, Math.ceil((p.dur ?? 0) / 900)) : 0,
    chunks_total: p.dur != null ? Math.max(1, Math.ceil(p.dur / 900)) : null,
    queue_position: null,
    error: p.error ?? null,
    created_at: iso(p.created),
    started_at: status === "queued" ? null : iso(p.created + 500),
    finished_at: status === "done" || status === "failed" ? iso(p.created + 500 + (proc ?? 1) * 1000) : null,
    processing_sec: status === "done" ? proc : null,
    speed_x: status === "done" ? +(speed).toFixed(1) : null,
    segment_count: segs.length,
    audio_available: p.audio_available ?? true,
    documents: { status: "none", error: null, files: [], provider_label: null, model: null },
    segments: segs,
    _speed: speed,
    worker_id: p.worker_id ?? "wk_mac",
    worker_label: p.worker_label ?? "This Mac",
    channels: p.channels ?? 1,
    model: "turbo",
    speakers: { ...NO_SPK },
  };
}

// ------------------------------------------------------------------ state
function defaultSettings() {
  return { audio_retention_days: 7 as number | null, transcript_retention_days: null as number | null, document_retention_days: null as number | null, model_idle_unload_min: 5, default_language: "ar" as "ar" | "en" | "auto", filler_filter: true, speakers_auto: true, speakers_min_sec: 60, live_default: false, live_latency: "balanced" as "faster" | "balanced" | "accurate", final_model: "turbo" as ModelKey, live_model: "turbo" as ModelKey, quiet_boost: "auto" as "auto" | "off" | "always", quiet_target_rms: 0.06, quiet_max_gain_db: 18, quiet_min_snr_db: 12, access_password_set: false, dictation_history: true, dictation_live_preview: true, notes_auto_create: true, notes_auto_draft: true, note_templates: TEMPLATES.map((t) => ({ ...t })) };
}
/** #92: the four built-in note templates (app/src/whisper_app/notes.py BUILTIN_TEMPLATES). */
const TEMPLATES = [
  { id: "one-on-one", name: "1:1", body: "## Updates\n\n## Blockers\n\n## My to-dos\n- [ ] " },
  { id: "standup", name: "Standup", body: "## Yesterday\n\n## Today\n\n## Blockers\n" },
  { id: "interview", name: "Interview", body: "## Candidate\n\n## Strengths\n\n## Concerns\n\n## Decision\n" },
  { id: "meeting", name: "Meeting", body: "## Agenda\n\n## Decisions\n\n## My to-dos\n- [ ] " },
];
type RetKey = "audio_retention_days" | "transcript_retention_days" | "document_retention_days";

/** What a retention change would delete right now (and optionally do it). */
function sweep(next: Record<RetKey, number | null>, apply: boolean) {
  const age = (j: Job) => (Date.now() - Date.parse(j.finished_at ?? j.created_at)) / 86400_000;
  const done = (j: Job) => j.status === "done" || j.status === "failed" || j.status === "cancelled";
  const tr = next.transcript_retention_days, au = next.audio_retention_days, dc = next.document_retention_days;
  const goneJobs = tr == null ? [] : S.jobs.filter((j) => done(j) && age(j) > tr);
  const audio = au == null ? [] : S.jobs.filter((j) => done(j) && j.audio_available && !goneJobs.includes(j) && age(j) > au);
  const docs = dc == null ? [] : S.jobs.filter((j) => j.documents.files.length && !goneJobs.includes(j) && age(j) > dc);
  if (apply) {
    audio.forEach((j) => (j.audio_available = false));
    docs.forEach((j) => (j.documents = { status: "none", error: null, files: [], provider_label: null, model: null }));
    S.jobs = S.jobs.filter((j) => !goneJobs.includes(j));
    goneJobs.forEach((j) => (noteJobGone(j.id), emit("job_deleted", { id: j.id })));
  }
  return { audio: audio.length, transcripts: goneJobs.length, documents: docs.length };
}
const S = {
  jobs: [] as Job[],
  /** #72: the dictation takes ([sample]); `?dict=` on /__mock/reset picks a state. */
  dictations: [] as Dict[],
  dictMode: "ok" as "ok" | "error" | "slow",
  /** #73: the Tone per app settings ([sample] rules); `?tones=` on /__mock/reset picks a state. */
  tones: seedTones(),
  tonesMode: "ok" as "ok" | "error" | "slow" | "norecent",
  /** #75: the Assistant settings; `?asst=` on /__mock/reset picks a state (off | error | slow). */
  assistant: seedAssistant(),
  asstMode: "ok" as "ok" | "error" | "slow",
  providers: [] as Provider[],
  settings: defaultSettings(),
  loaded: true,
  freeze: false,
  models: "ok" as "ok" | "error" | "slow",
  healthError: null as null | "worker_offline" | "worker_auth" | "model_not_found" | "worker_not_setup",
  lowDisk: false,
  workers: [] as Worker[],
  routing: { fallback: "next_ready" as "wait" | "next_ready" },
  modelMode: "ok" as "ok" | "missing" | "downloading",
  dlCancelled: false,
  liveU: "ok" as "ok" | "busy" | "offline",
  live: new Map<string, { channels: 1 | 2; language: string | null }>(),
  dl: { bytes: 0, total: 1_717_986_918 },
  // P3.7
  lv3: "missing" as "missing" | "installed" | "downloading",
  lv3Bytes: 0,
  lv3Cancelled: false,
  noLms: false,
  setupMissing: false,
  variants: new Map<string, Variant[]>(),
  prompts: {} as Record<string, { text: string; updated_at: string | null; versions: { n: number; text: string; created_at: string }[] }>,
  bootAt: Date.now() - 3840_000,
  lastUsed: Date.now() - 60_000,
  // P3.8 · S7 (change 41): the local meaning index, so the strip's four states can be previewed.
  index: {
    state: "ready" as "none" | "building" | "ready" | "error",
    recordings: 300,
    paragraphs: 1284,
    bytes: 14 * 1024 ** 2,
    built_at: new Date(Date.now() - 2 * 3600_000).toISOString() as string | null,
    done: 300,
    total: 300,
    model: "local multilingual",
    // Change 41 review: the baked MiniLM cache is ~240 MB in the app image (never downloaded at runtime).
    model_bytes: 240 * 1024 ** 2,
    error: null as string | null,
  },
};
const clients = new Set<ServerResponse>();

// ------------------------------------------------------------------ change 27a: host helper (GET /api/host, actions)
type HostState = "ready" | "not_set_up" | "setting_up" | "stopped" | "error";
interface HostAct { id: string; action: "setup" | "start" | "stop" | "uninstall" | "start_gpu"; status: "queued" | "running" | "done" | "failed" | "cancelled"; steps: { key: string; label: string; status: string }[]; error: string | null; log_tail: string | null; _t: number; _fail: boolean }
const H = {
  online: true,
  platform: "darwin" as "darwin" | "linux",
  mode: "full" as "full" | "app-only",
  state: "ready" as HostState,
  detail: null as string | null,
  env: false,
  fail: false,
  freeze: false,
  acts: new Map<string, HostAct>(),
  cur: null as string | null,
};
const STEPS: Record<HostAct["action"], [string, string][]> = {
  setup: [["python", "Checking Python"], ["env", "Creating environment"], ["install", "Installing mlx-whisper"], ["start", "Starting worker"]],
  start: [["start", "Starting worker"], ["health", "Waiting for the worker"]],
  stop: [["stop", "Stopping worker"]],
  uninstall: [["stop", "Stopping worker"], ["remove", "Removing the environment"], ["unregister", "Removing This Mac from Workers"]],
  start_gpu: [["pull", "Pulling the CUDA image"], ["model", "Preparing the model"], ["start", "Starting GPU worker"]],
};
function seedHost(p: URLSearchParams) {
  const hm = p.get("hm") ?? "ready";
  H.online = hm !== "offline";
  H.platform = hm === "linux" ? "linux" : "darwin";
  H.mode = hm === "apponly" ? "app-only" : "full";
  H.state = hm === "missing" || hm === "apponly" ? "not_set_up" : hm === "linux" ? "stopped" : hm === "error" ? "error" : "ready";
  if (hm === "missing" || hm === "apponly") {
    S.setupMissing = true;
    workerStatus();
  }
  H.detail = hm === "error" ? "The worker exited right after start (see run/worker.log): ModuleNotFoundError: No module named 'mlx_whisper'" : null;
  H.env = p.get("env") === "1";
  H.fail = p.get("hmfail") === "1";
  H.freeze = false;
  H.acts = new Map();
  H.cur = null;
  if (hm === "setting") {
    H.state = "setting_up";
    const a = newAct("setup");
    a.steps[0].status = "done";
    a.steps[1].status = "running";
    a.status = "running";
    H.freeze = true; // stays on step 2 for review screenshots
  }
}
function newAct(action: HostAct["action"]): HostAct {
  const a: HostAct = { id: `act_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 5)}`, action, status: "queued", steps: STEPS[action].map(([key, label]) => ({ key, label, status: "pending" })), error: null, log_tail: null, _t: 0, _fail: H.fail && action === "setup" };
  H.acts.set(a.id, a);
  H.cur = a.id;
  return a;
}
function hostInfo() {
  const a = H.cur ? H.acts.get(H.cur) : null;
  const mac = S.workers.find((w) => w.id === "wk_mac");
  return {
    helper: { online: H.online, last_seen: iso(Date.now() - (H.online ? 2_000 : 3 * 3600_000)) },
    os: H.platform === "darwin" ? "macOS" : "Linux",
    chip: H.platform === "darwin" ? "Apple M5 Max" : "AMD Ryzen 9 7900",
    memory_bytes: H.platform === "darwin" ? 36 * GB : 64 * GB,
    platform: H.platform,
    lmstudio: { found: H.platform === "darwin" && !S.noLms, path: H.platform === "darwin" ? "/Users/you/.lmstudio/models" : null },
    models: H.platform === "darwin" ? health().worker.models : [],
    existing_env: H.env ? { path: "/Users/you/whisper-env", ok: true } : null,
    gpu: H.platform === "linux" ? { vendor: "nvidia", name: "NVIDIA RTX 4070", docker_gpu: true } : null,
    mode: H.mode,
    worker: { state: H.state, detail: H.detail, worker_id: H.state === "ready" || H.state === "stopped" || H.state === "error" ? (mac ? "wk_mac" : null) : null },
    action: a ? { id: a.id, action: a.action, status: a.status } : null,
  };
}
const pubAct = (a: HostAct) => {
  const { _t: _a, _fail: _b, ...rest } = a;
  return rest;
};
function tickHost() {
  if (H.freeze) return;
  for (const a of H.acts.values()) {
    if (a.status !== "queued" && a.status !== "running") continue;
    a.status = "running";
    a._t++;
    const i = a.steps.findIndex((x) => x.status !== "done");
    if (i < 0) continue;
    if (a.steps[i].status === "pending") { a.steps[i].status = "running"; continue; }
    if (a._fail && i === 2) {
      a.steps[i].status = "failed";
      a.status = "failed";
      a.error = "pip install mlx-whisper failed (no network?)";
      a.log_tail = "Collecting mlx-whisper==0.4.3\n  ERROR: Could not find a version that satisfies the requirement mlx-whisper==0.4.3\nERROR: No matching distribution found for mlx-whisper==0.4.3";
      H.state = "not_set_up";
      continue;
    }
    a.steps[i].status = "done";
    if (i + 1 < a.steps.length) { a.steps[i + 1].status = "running"; continue; }
    a.status = "done";
    if (a.action === "uninstall") {
      H.state = "not_set_up";
      S.setupMissing = true;
    } else if (a.action === "stop") H.state = "stopped";
    else {
      H.state = "ready";
      H.detail = null;
      H.mode = "full";
      S.setupMissing = false;
    }
    workerStatus();
    emit("health", health());
    emit("host", hostInfo());
  }
}

function seedProviders(mode: string) {
  const at = iso(Date.now() - 2 * 3600_000);
  S.providers =
    mode === "none"
      ? []
      : [
          { id: "prv_claude", kind: "anthropic", label: "Claude", base_url: null, model: "claude-opus-5-5", has_key: true, key_hint: "••••a1b2", is_default: true, enabled: true, last_test: { ok: true, at, error: null }, _key: "sk-ant-a1b2" },
          { id: "prv_openai", kind: "openai", label: "OpenAI", base_url: null, model: "", has_key: false, key_hint: null, is_default: false, enabled: true, last_test: null },
          { id: "prv_zen", kind: "opencode_zen", label: "OpenCode Zen", base_url: "https://opencode.ai/zen/v1", model: "", has_key: true, key_hint: "••••7c0d", is_default: false, enabled: true, last_test: { ok: false, at, error: "invalid key" }, _key: "bad-7c0d" },
          { id: "prv_go", kind: "opencode_go", label: "OpenCode Go", base_url: "https://opencode.ai/zen/go/v1", model: "glm-5.1", has_key: false, key_hint: null, is_default: false, enabled: true, last_test: null },
        ];
}

let url_detecting = false;
function seed(scenario: string) {
  const now = Date.now();
  const H = 3600_000, D = 24 * H;
  S.jobs = [];
  if (scenario === "empty") return;
  const add = (j: Job) => S.jobs.push(j);
  const clip = job({ id: "01JMOCKCLIP20", filename: "clip20.ogg", created: now - 45_000, dur: 20.0, lang: "ar", speed: 14.5 });
  clip.marks = [{ t: 7, note: "pricing decision" }, { t: 12, note: "" }, { t: 18, note: "follow up with Sara" }];
  // P3.8 · S2: sample quiet-boost results, so every chip state can be seen in the preview.
  clip.quiet = { gain_db: 12, rms_before: -31, rms_after: -19, snr_db: 18, peak: -2.1, reason: "boost", mode: "auto" };
  add(clip);
  const conv = job({ id: "01JMOCKCONV", filename: "conversation.m4a", created: now - 4 * 60_000, dur: 1574.7, lang: "ar", speed: 23.6 });
  conv.documents = {
    status: "done", error: null, provider_label: "Claude", model: "claude-opus-5-5", doc_type: "notes", generated_at: iso(now - 3 * 60_000),
    files: (["srs", "translation"] as const).flatMap((kind) => (["html", "pdf"] as const).map((format) => {
      const name = kind === "srs" ? `Meeting-Notes-2026-10-21-Weekly-Sync.${format}` : `Conversation-2026-10-21-EN.${format}`;
      const title = kind === "srs" ? "Weekly sync · priorities, owners and due dates" : undefined;
      return { kind, format, name, title, url: `/api/jobs/${conv.id}/documents/${encodeURIComponent(name)}`, host_path: `/Users/you/Downloads/whisper-asr/conversation_A1B2C3/${name}` };
    })),
  };
  add(conv);
  add(job({ filename: "voice-note-1432.ogg", created: now - 1.3 * H, dur: 11.4, lang: "ar", speed: 12.7, source: "record", language_req: "auto" }));
  const vn = S.jobs[S.jobs.length - 1];
  vn.quiet = { gain_db: 0, rms_before: -34, rms_after: -34, snr_db: 7, peak: -3.2, reason: "noisy", mode: "auto" };
  const standup = job({ filename: "standup.m4a", created: now - 3 * H, dur: 1084.2, lang: "en", speed: 25.7, source: "api", worker_id: "wk_4070", worker_label: "4070 laptop (gpu-laptop)" });
  standup.quiet = { gain_db: 0, rms_before: -21, rms_after: -21, snr_db: 22, peak: -1.4, reason: "loud", mode: "auto" };
  add(standup);
  add(job({ filename: "board-call-recording-final-v2.m4a", created: now - 1 * D - 2 * H, dur: null, status: "failed", error: "unsupported codec" }));
  add(job({ filename: "lecture-week-3.mp3", created: now - 2 * D, dur: 3130.4, lang: "en", speed: 22.9, source: "mcp" }));
  const lecture = S.jobs[S.jobs.length - 1];
  // peak-limited: the clipping guard capped the gain, so the chip says so (change 34e).
  lecture.quiet = { gain_db: 6, rms_before: -33, rms_after: -27, snr_db: 21, peak: -7.0, reason: "boost", mode: "auto", limited: true };
  add(job({ filename: "meeting-notes.ogg", created: now - 3 * D, dur: 571.0, lang: "ar", speed: 24.2 }));
  // boost off: nothing measured, the chip says why (change 34e).
  S.jobs[S.jobs.length - 1].quiet = { gain_db: 0, rms_before: -35, rms_after: -35, snr_db: null, peak: -2.8, reason: "off", mode: "off" };
  const call = job({ id: "01JMOCKCALL", filename: "call-2026-10-21-153012.webm", created: now - 25 * 60_000, dur: 20.0, lang: "ar", speed: 13.9, source: "record", channels: 2 });
  call.segments = withSpeakers(call.segments);
  add(call);
  // P5 #80 ([sample]): two meeting recordings from the Mac app.
  for (const [id, filename, ago, dur] of [["01JMOCKMEET1", "call-2026-11-10-100204.wav", 22 * H, 2318.4], ["01JMOCKMEET2", "call-2026-11-09-150011.wav", 1 * D + 6 * H, 1874.2]] as const) {
    const mj = job({ id, filename, created: now - ago, dur, lang: "en", speed: 23.6, source: "meeting", channels: 2 });
    mj.recorded_at = iso(now - ago - dur * 1000 - 60_000);
    mj.segments = withSpeakers(mj.segments);
    add(mj);
  }
  add(job({ id: "01JMOCKLONG3H", filename: "board-offsite-full-day.mov", created: now - 5 * H, dur: 3 * 3600 + 12 * 60, lang: "ar", speed: 24.8 }));
  add(job({ filename: "weekly-sync-oct-10.m4a", created: now - 11 * D, dur: 1422.3, lang: "en", speed: 23.1, audio_available: false }));
  if (scenario === "running") {
    const D2 = 2842.8;
    const r = job({ filename: "interview.wav", created: now - 52_000, dur: D2, lang: "ar", status: "running", speed: 23 });
    r.started_at = iso(now - 51_000);
    r.progress = 0.41;
    r.chunks_total = Math.ceil(D2 / 900);
    r.chunks_done = Math.floor(0.41 * r.chunks_total);
    r.segments = makeSegments("ar", D2).filter((s) => s.end <= 0.41 * D2);
    r.segment_count = r.segments.length;
    r.eta_sec = (D2 / 23) * 0.59;
    if (url_detecting) { r.language_req = "auto"; r.language = null; r.language_source = null; r.progress = 0.03; r.chunks_done = 0; r.segments = []; r.segment_count = 0; r.eta_sec = D2 / 23; }
    add(r);
    add(job({ filename: "voice-note-1433.ogg", created: now - 6_000, dur: 31.2, status: "queued", source: "record" }));
    add(job({ filename: "all-hands-recording-2026-10-21-full-session.mkv", created: now - 4_000, dur: 5422.8, status: "queued", lang: "en" }));
  }
  renumberQueue();
}

function seedWorkers() {
  const ago = (ms: number) => iso(Date.now() - ms);
  S.workers = [
    { id: "wk_mac", name: "This Mac", kind: "native", url: "http://127.0.0.1:9001", has_token: true, token_hint: "••••3e9a", model: null, is_default: true, enabled: true, builtin: true, status: "ready", device: "Apple M5 Max", model_line: "Apple M5 Max · large-v3-turbo · MLX fp16", latency_ms: 12, last_seen_at: ago(0) },
    { id: "wk_4070", name: "4070 laptop (gpu-laptop)", kind: "openai_compatible", url: "http://192.168.1.50:9000/v1", has_token: false, token_hint: null, model: "large-v3-turbo", is_default: false, enabled: true, builtin: false, status: "ready", device: "RTX 4070", model_line: "RTX 4070 · large-v3-turbo · cuda float16", latency_ms: 41, last_seen_at: ago(0) },
    { id: "wk_imac", name: "Office iMac", kind: "native", url: "http://192.168.1.31:9001", has_token: true, token_hint: "••••77c1", model: null, is_default: false, enabled: true, builtin: false, status: "offline", device: "Apple M1", model_line: "Apple M1 · large-v3-turbo · MLX fp16", latency_ms: null, last_seen_at: ago(3 * 86400_000) },
  ];
  S.routing = { fallback: "next_ready" };
  workerStatus();
}
function workerStatus() {
  const mac = S.workers.find((w) => w.id === "wk_mac");
  if (!mac) return;
  const running = S.jobs.some((j) => j.status === "running" && j.worker_id === "wk_mac");
  mac.status = S.setupMissing ? ("not_set_up" as Worker["status"]) : S.modelMode !== "ok" ? "model_missing" : running ? "busy" : "ready";
}

function renumberQueue() {
  S.jobs
    .filter((j) => j.status === "queued")
    .sort((a, b) => a.created_at.localeCompare(b.created_at))
    .forEach((j, i) => (j.queue_position = i + 1));
  S.jobs.forEach((j) => j.status !== "queued" && (j.queue_position = null));
}

const pub = (j: Job) => {
  const { segments: _s, _speed: _p, _hidden: _h, _spk: _k, ...rest } = j;
  return { ...rest, note: jobNote(j.id), meeting: meetingSummary(j.id) };
};
const detail = (j: Job, includeFiltered = false) => {
  const { _speed: _p, _hidden: _h, _spk: _k, ...rest } = j;
  const out = { ...rest, note: jobNote(j.id), meeting: meetingSummary(j.id), segments: spkSegs(j, j.segments), speakers_list: spkList(j) };
  if (!includeFiltered) return out;
  const all = [...j.segments.map((x) => ({ ...x, filtered: false, filter_reason: null })), ...(j._hidden ?? [])].sort((a, b) => a.start - b.start);
  return { ...out, segments: spkSegs(j, all) };
};
const pubProv = (p: Provider) => {
  const { _key: _k, ...rest } = p;
  return rest;
};

function health() {
  const running = S.jobs.some((j) => j.status === "running");
  const loaded = (S.loaded || running) && S.modelMode === "ok" && !S.setupMissing;
  const err = S.setupMissing ? ("worker_not_setup" as const) : S.healthError;
  return {
    status: err === "worker_offline" || err === "worker_auth" || err === "worker_not_setup" ? "worker_offline" : err ? "degraded" : "healthy",
    error: err,
    worker: {
      online: err !== "worker_offline" && err !== "worker_auth" && err !== "worker_not_setup", model_loaded: loaded && !err, backend: "mlx", busy: running,
      model_present: err === "worker_offline" ? null : err !== "model_not_found" && S.modelMode === "ok", model_id: "mlx-community/whisper-large-v3-turbo", error: err,
      suggested: { model_id: "mlx-community/whisper-large-v3-turbo", size_bytes: S.dl.total, reason: "Apple M5 Max, 36 GB unified" },
      download: S.modelMode === "downloading" ? { status: "running", bytes: S.dl.bytes, total: S.dl.total, error: null } : S.dlCancelled ? { status: "cancelled", bytes: S.dl.bytes, total: S.dl.total, error: null } : { status: "idle", bytes: 0, total: 0, error: null }, device: "Apple M5 Max", runtime: "metal · mlx", model: "large-v3-turbo",
      model_path: "~/.lmstudio/models/mlx-community/whisper-large-v3-turbo", dtype: "fp16",
      active_mem_bytes: loaded ? Math.round(1.6 * GB) : 0, peak_mem_bytes: Math.round(1.6 * GB), total_mem_bytes: 36 * GB,
      models: [
        { key: "turbo", model_id: "mlx-community/whisper-large-v3-turbo", size_bytes: S.dl.total, installed: S.modelMode === "ok",
          download: S.modelMode === "downloading" ? { status: "running", bytes: S.dl.bytes, total: S.dl.total, error: null, model_id: "mlx-community/whisper-large-v3-turbo" } : null,
          live_delay_sec: S.modelMode === "ok" ? 4.2 : null },
        { key: "large-v3", model_id: LV3_ID, size_bytes: LV3_TOTAL, installed: S.lv3 === "installed",
          download: S.lv3 === "downloading" ? { status: "running", bytes: S.lv3Bytes, total: LV3_TOTAL, error: null, model_id: LV3_ID } : S.lv3Cancelled ? { status: "cancelled", bytes: 0, total: LV3_TOTAL, error: null, model_id: LV3_ID } : null,
          live_delay_sec: S.lv3 === "installed" ? 8.6 : null },
      ],
      models_dir: S.noLms ? "~/Library/Application Support/Whisper ASR/models" : "~/.lmstudio/models/mlx-community/",
      lmstudio: !S.noLms,
      setup: S.setupMissing ? "missing" : "ready",
      idle_unload_min: S.settings.model_idle_unload_min, last_used_at: iso(S.lastUsed), last_restart_at: iso(S.bootAt + 3 * 60_000), uptime_sec: Math.round((Date.now() - S.bootAt) / 1000) - 12,
    },
    app: { uptime_sec: Math.round((Date.now() - S.bootAt) / 1000), version: "0.1.0-mock" },
    queue: { waiting: S.jobs.filter((j) => j.status === "queued").length, running: running ? 1 : 0 },
    limits: { max_upload_mb: 5120 },
    decoding: "greedy decode · anti-loop on",
    workers_ready: S.workers.filter((w) => w.status === "ready" || w.status === "busy").length,
  };
}

function stats() {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const t0 = today.getTime();
  const tj = S.jobs.filter((j) => Date.parse(j.created_at) >= t0);
  const done = S.jobs.filter((j) => j.status === "done").sort((a, b) => (a.finished_at ?? "").localeCompare(b.finished_at ?? ""));
  const win = done.slice(-20).map((j) => j.speed_x!).sort((a, b) => a - b);
  const med = win.length ? (win.length % 2 ? win[(win.length - 1) / 2] : (win[win.length / 2 - 1] + win[win.length / 2]) / 2) : null;
  return {
    today: { audio_sec: tj.filter((j) => j.status === "done").reduce((s, j) => s + (j.audio_sec ?? 0), 0), jobs: tj.length, failed: tj.filter((j) => j.status === "failed").length },
    throughput: { median_speed_x: med, window_jobs: win.length },
    speed_series: done.slice(-30).map((j) => ({ t: j.finished_at!, speed_x: j.speed_x! })),
  };
}

// ------------------------------------------------------------------ events + simulation
function emit(event: string, data: unknown) {
  const msg = `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`;
  clients.forEach((c) => c.write(msg));
}

function variantSegments(j: Job): Seg[] {
  // A plausible "more accurate" rendering: name spellings and a few words differ.
  const swap: [RegExp, string][] = [[/Rhanya/g, "Rania"], [/Omer/g, "Omar"], [/Sarah/g, "Sara"], [/الأون بوردنج/g, "الـ onboarding"], [/يوم الأحد\./g, "يوم الأحد الجاي."]];
  return j.segments.map((sg, i) => {
    let t = sg.text;
    for (const [re, to] of swap) t = t.replace(re, to);
    if (t === sg.text && i % 3 === 1) t = /[\u0600-\u06FF]/.test(t) ? t.replace(/\s*$/, " يعني") : t.replace(/[.,]?\s*$/, ".");
    return { ...sg, text: t };
  });
}
function tickVariants() {
  S.variants.forEach((list, jid) => {
    const j = S.jobs.find((x) => x.id === jid);
    for (const v of list) {
      if (v.status !== "running" && v.status !== "queued") continue;
      v.status = "running";
      const total = Math.max(4, Math.min(12, (j?.audio_sec ?? 30) / 12));
      v.progress = Math.min(1, v.progress + 1 / total);
      v.eta_sec = Math.max(0, (1 - v.progress) * total);
      if (v.progress >= 1 && j) {
        v.status = "done";
        v.segments = variantSegments(j);
        v.processing_sec = +((j.audio_sec ?? 30) / 12.1).toFixed(1);
        v.speed_x = 12.1;
        v.eta_sec = null;
      }
    }
  });
}

function tick() {
  tickHost();
  if (!S.freeze) tickVariants();
  if (S.lv3 === "downloading" && !S.freeze) {
    S.lv3Bytes = Math.min(LV3_TOTAL, S.lv3Bytes + 60_000_000);
    if (S.lv3Bytes >= LV3_TOTAL) S.lv3 = "installed";
    emit("health", health());
  }
  if (S.modelMode === "downloading" && !S.freeze) {
    S.dl.bytes = Math.min(S.dl.total, S.dl.bytes + 42_000_000);
    if (S.dl.bytes >= S.dl.total) S.modelMode = "ok";
    workerStatus();
    emit("health", health());
  }
  if (S.freeze) return;
  let run = S.jobs.find((j) => j.status === "running");
  if (!run) {
    const next = S.jobs.filter((j) => j.status === "queued").sort((a, b) => a.created_at.localeCompare(b.created_at))[0];
    if (!next) return;
    next.status = "running";
    next.started_at = iso(Date.now());
    next.language = next.language_req === "auto" ? null : next.language_req; // auto: "detecting language…" until the first chunk
    next.language_source = next.language_req === "auto" ? null : "chosen";
    if (next.audio_sec == null) next.audio_sec = 24 + Math.round(Math.random() * 30);
    renumberQueue();
    S.jobs.filter((j) => j.status === "queued").forEach((j) => emit("job", pub(j)));
    run = next;
  }
  const dur = run.audio_sec ?? 30;
  const total = Math.max(3, dur / run._speed);
  run.progress = Math.min(1, run.progress + 1 / total);
  if (!run.language && run.progress > 0.08) {
    run.language = "ar";
    run.language_source = "detected";
  }
  run.chunks_total = Math.max(1, Math.ceil(dur / 900));
  run.chunks_done = Math.min(run.chunks_total, Math.floor(run.progress * run.chunks_total));
  run.eta_sec = Math.max(0, (1 - run.progress) * total);
  const all = makeSegments(run.language ?? (run.language_req === "en" ? "en" : "ar"), dur);
  const have = all.filter((s) => s.end <= run.progress * dur);
  if (have.length > run.segments.length) {
    run.segments = have;
    run.segment_count = have.length;
    emit("segments", { job_id: run.id, segments: have, chunks_done: run.chunks_done, chunks_total: run.chunks_total });
  }
  if (run.progress >= 1) {
    run.status = "done";
    run.segments = run.channels === 2 ? withSpeakers(all) : all;
    run.segment_count = all.length;
    run.finished_at = iso(Date.now());
    run.processing_sec = +(Date.now() - Date.parse(run.started_at!)) / 1000;
    run.speed_x = +(dur / run.processing_sec).toFixed(1);
    run.eta_sec = null;
    S.lastUsed = Date.now();
    if (S.settings.audio_retention_days === 0) run.audio_available = false;
    emit("segments", { job_id: run.id, segments: run.segments, chunks_done: run.chunks_total, chunks_total: run.chunks_total });
    emit("health", health());
  }
  emit("job", pub(run));
}

let timers: ReturnType<typeof setInterval>[] = [];
function startLoops() {
  timers.forEach(clearInterval);
  timers = [
    setInterval(tick, 1000),
    setInterval(() => emit("health", health()), 10_000),
    setInterval(() => clients.forEach((c) => c.write(": ping\n\n")), 15_000),
  ];
}

// ------------------------------------------------------------------ files
const wavCache = new Map<string, Buffer>();
function wav(id: string, sec: number): Buffer {
  const hit = wavCache.get(id);
  if (hit) return hit;
  const rate = 8000, n = Math.round(Math.min(sec, 3600) * rate);
  const b = Buffer.alloc(44 + n * 2);
  b.write("RIFF", 0); b.writeUInt32LE(36 + n * 2, 4); b.write("WAVE", 8); b.write("fmt ", 12);
  b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22); b.writeUInt32LE(rate, 24);
  b.writeUInt32LE(rate * 2, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write("data", 36); b.writeUInt32LE(n * 2, 40);
  for (let i = 0; i < n; i++) {
    const t = i / rate;
    const env = Math.max(0, Math.sin(Math.PI * 2 * 0.6 * t)) ** 2; // soft "syllables"
    b.writeInt16LE(Math.round(Math.sin(2 * Math.PI * 220 * t) * env * 2500), 44 + i * 2);
  }
  wavCache.set(id, b);
  return b;
}

const chip = (s: number) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
const ts = (s: number, sep: string) => {
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), x = s % 60;
  return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${x.toFixed(3).padStart(6, "0").replace(".", sep)}`;
};
function exportFile(j: Job, fmt: string, timestamps: boolean): [string, string] {
  const who = (x: Seg) => (x.speaker === "you" ? "You: " : x.speaker === "others" ? "Others: " : "");
  if (j.channels === 2 && fmt !== "json") j = { ...j, segments: j.segments.map((x) => ({ ...x, text: who(x) + x.text })) };
  if (fmt === "txt") return ["text/plain", j.segments.map((s) => (timestamps ? `[${chip(s.start)}] ` : "") + s.text).join("\n")];
  if (fmt === "srt") return ["application/x-subrip", j.segments.map((s, i) => `${i + 1}\n${ts(s.start, ",")} --> ${ts(s.end, ",")}\n${s.text}\n`).join("\n")];
  if (fmt === "vtt") return ["text/vtt", "WEBVTT\n\n" + j.segments.map((s) => `${ts(s.start, ".")} --> ${ts(s.end, ".")}\n${s.text}\n`).join("\n")];
  return ["application/json", JSON.stringify({ id: j.id, filename: j.filename, language: j.language, duration: j.audio_sec, segments: j.segments }, null, 2)];
}

// ------------------------------------------------------------------ http helpers
/** P3.8 · S7: the strip's status in the console shape (lib/localIndex.ts reads it). */
function idxStatus() {
  const i = S.index;
  if (i.state === "building" && i.done < i.total) i.done = Math.min(i.total, i.done + 10); // moves while previewing
  return {
    state: i.state,
    enabled: true,
    recordings: i.recordings,
    paragraphs: i.paragraphs,
    bytes: i.bytes,
    built_at: i.built_at,
    progress: i.total ? Math.min(1, i.done / i.total) : 0,
    done: i.done,
    total: i.total,
    model: i.model,
    model_bytes: i.model_bytes,
    error: i.error,
    eta_sec: i.state === "building" ? (i.total - i.done) : null,
  };
}
function send(res: ServerResponse, code: number, body?: unknown, type = "application/json") {
  res.statusCode = code;
  if (body === undefined) return res.end();
  res.setHeader("Content-Type", `${type}; charset=utf-8`);
  res.end(typeof body === "string" || Buffer.isBuffer(body) ? body : JSON.stringify(body));
}
function readBody(req: IncomingMessage): Promise<Buffer> {
  return new Promise((ok, bad) => {
    const parts: Buffer[] = [];
    req.on("data", (c) => parts.push(c));
    req.on("end", () => ok(Buffer.concat(parts)));
    req.on("error", bad);
  });
}
async function readJson(req: IncomingMessage): Promise<any> {
  const b = await readBody(req);
  try {
    return b.length ? JSON.parse(b.toString("utf8")) : {};
  } catch {
    return {};
  }
}
function multipart(buf: Buffer, ctype: string) {
  const m = ctype.match(/boundary=(?:"([^"]+)"|([^;]+))/);
  const out: Record<string, { value: string; filename?: string; size: number }> = {};
  if (!m) return out;
  const boundary = Buffer.from(`--${m[1] ?? m[2]}`);
  let pos = buf.indexOf(boundary);
  while (pos >= 0) {
    const next = buf.indexOf(boundary, pos + boundary.length);
    if (next < 0) break;
    const part = buf.subarray(pos + boundary.length + 2, next - 2);
    const sep = part.indexOf("\r\n\r\n");
    const head = part.subarray(0, sep).toString("utf8");
    const body = part.subarray(sep + 4);
    const name = head.match(/name="([^"]*)"/)?.[1];
    const filename = head.match(/filename="([^"]*)"/)?.[1];
    if (name) out[name] = { value: filename ? "" : body.toString("utf8"), filename, size: body.length };
    pos = next;
  }
  return out;
}

const docName = (j: Job, kind: string, fmt: string) => `${j.filename.replace(/\.[^.]+$/, "")}-${kind}.${fmt}`;
const usable = (p: Provider) => p.enabled && p.has_key;

// ------------------------------------------------------------------ router
async function handle(req: IncomingMessage, res: ServerResponse): Promise<boolean> {
  const url = new URL(req.url ?? "/", "http://mock");
  const path = url.pathname;
  const M = req.method ?? "GET";

  if (path === "/__mock/reset") {
    url_detecting = url.searchParams.get("detecting") === "1";
    seed(url.searchParams.get("scenario") ?? "running");
    spkState.engine = url.searchParams.get("engine") === "1";
    seedSpeakers();
    seedNotes(url.searchParams.get("voice") ?? undefined);
    seedPast(url.searchParams.get("past") ?? "idle");
    seedMeetings(url.searchParams);
    seedProviders(url.searchParams.get("providers") ?? "all");
    seedConnectors(url.searchParams.get("conn") === "empty");
    S.loaded = url.searchParams.get("loaded") !== "0";
    S.freeze = url.searchParams.get("freeze") === "1";
    S.models = (url.searchParams.get("models") as typeof S.models) || "ok";
    S.healthError = (url.searchParams.get("health") as typeof S.healthError) || null;
    S.lowDisk = url.searchParams.get("disk") === "low";
    seedPrompts(url.searchParams.get("prompts") === "modified");
    S.modelMode = (url.searchParams.get("model") as typeof S.modelMode) || "ok";
    S.dl.bytes = S.modelMode === "downloading" ? Math.round(S.dl.total * 0.41) : 0;
    S.dlCancelled = url.searchParams.get("model") === "cancelled";
    S.liveU = (url.searchParams.get("liveu") as typeof S.liveU) || "ok";
    // P3.7: lv3=installed | dl=running (Large-v3 downloading) | nolms=1 | setup=missing | cmp=done|running
    S.lv3 = url.searchParams.get("lv3") === "installed" ? "installed" : url.searchParams.get("dl") === "running" ? "downloading" : "missing";
    S.lv3Bytes = S.lv3 === "downloading" ? Math.round(LV3_TOTAL * 0.41) : 0;
    S.lv3Cancelled = false;
    S.noLms = url.searchParams.get("nolms") === "1";
    S.setupMissing = url.searchParams.get("setup") === "missing";
    S.variants = new Map();
    const cmp = url.searchParams.get("cmp");
    const clip = S.jobs.find((x) => x.id === "01JMOCKCLIP20");
    if (clip && (cmp === "done" || cmp === "running")) {
      S.lv3 = "installed";
      S.variants.set(clip.id, [cmp === "done"
        ? { model: "large-v3", status: "done", progress: 1, eta_sec: null, processing_sec: 4.4, speed_x: 4.5, error: null, segments: variantSegments(clip) }
        : { model: "large-v3", status: "running", progress: 0.41, eta_sec: 3, processing_sec: null, speed_x: null, error: null }]);
    }
    if (S.dlCancelled) S.modelMode = "missing";
    seedWorkers();
    seedHost(url.searchParams);
    // P3.8 · S7 (change 41): ?idx=none|building|error previews the strip's states (default: ready).
    const idx = url.searchParams.get("idx");
    S.index = {
      ...S.index,
      state: idx === "none" || idx === "building" || idx === "error" ? idx : "ready",
      done: idx === "building" ? 120 : S.index.total,
      error: idx === "error" ? "the database is out of space" : null,
      built_at: idx === "none" || idx === "error" ? null : new Date(Date.now() - 2 * 3600_000).toISOString(),
      recordings: idx === "none" ? 0 : 300,
      paragraphs: idx === "none" ? 0 : 1284,
      bytes: idx === "none" ? 0 : 14 * 1024 ** 2,
    };
    // change 27b: nomic=1 → the call job's mic side had no real speech (You lines hidden as filler / not speech)
    const callJ = S.jobs.find((x) => x.id === "01JMOCKCALL");
    if (callJ && url.searchParams.get("nomic") === "1") {
      const you = callJ.segments.filter((x) => x.speaker === "you");
      callJ._hidden = you.map((x, i) => ({ ...x, filtered: true, filter_reason: i % 2 ? "filler" : "silent" }));
      callJ.segments = callJ.segments.filter((x) => x.speaker !== "you");
      callJ.segment_count = callJ.segments.length;
      callJ.mic_note = "no_speech";
      callJ.hidden_count = { you: you.length, others: 0 };
    }
    S.settings = defaultSettings();
    // #72: dict=empty | off (history off, nothing kept) | offkept (off, takes kept) | error (500) | slow (2 s)
    const dict = url.searchParams.get("dict");
    // #77: the remote-server parts (Dictation card, HTTPS row, pairing refusals)
    const dm = url.searchParams.get("dictate");
    R77.dictate = dm === "remote" || dm === "unreachable" ? dm : "local";
    R77.tls = url.searchParams.get("tls") !== "off";
    const pm = url.searchParams.get("pair");
    R77.pair = pm === "http" || pm === "loopback" || pm === "full" || pm === "slow" ? pm : "ok";
    R77.keys = seedKeys();
    R77.pairings.clear();
    S.dictations = dict === "empty" || dict === "off" ? [] : seedDictations();
    S.dictMode = dict === "error" ? "error" : dict === "slow" ? "slow" : "ok";
    // #73: tones=fresh (no rules) | error (502) | slow (2 s) | norecent (no apps in the last 90 days)
    const tn = url.searchParams.get("tones");
    S.tones = seedTones(tn === "fresh");
    S.tonesMode = tn === "error" ? "error" : tn === "slow" ? "slow" : tn === "norecent" ? "norecent" : "ok";
    // #75: asst=off (assistant off) | error (502) | slow (2 s)
    const as = url.searchParams.get("asst");
    S.assistant = seedAssistant(as === "off");
    S.asstMode = as === "error" ? "error" : as === "slow" ? "slow" : "ok";
    asstTokens.clear();
    if (dict === "off" || dict === "offkept") S.settings.dictation_history = false;
    emit("health", health());
    emit("host", hostInfo());
    send(res, 200, { ok: true, jobs: S.jobs.length, providers: S.providers.length });
    return true;
  }
  if (!path.startsWith("/api/") && !path.startsWith("/v1/")) return false;
  // Small latency so loading states are real.
  await new Promise((r) => setTimeout(r, 60));

  if (path === "/api/events") {
    res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache", Connection: "keep-alive" });
    res.write(`retry: 2000\n\n`);
    res.write(`event: health\ndata: ${JSON.stringify(health())}\n\n`);
    clients.add(res);
    req.on("close", () => clients.delete(res));
    return true;
  }
  // P3.8 · S7 (change 41): the meaning index, in the shape lib/localIndex.ts reads.
  if (path === "/api/index/status" && M === "GET") return send(res, 200, idxStatus()), true;
  if (path === "/api/index/build" && M === "POST") {
    S.index = { ...S.index, state: "building", done: 0, error: null };
    return send(res, 202, idxStatus()), true;
  }
  if (path === "/api/search/rebuild" && M === "POST") {
    S.index = { ...S.index, state: "building", done: 0, paragraphs: 0, bytes: 0, error: null };
    return send(res, 202, idxStatus()), true;
  }
  if (path === "/api/index/stop" && M === "POST") {
    S.index = { ...S.index, state: S.index.paragraphs ? "ready" : "none" };
    return send(res, 200, idxStatus()), true;
  }
  if (path === "/api/index" && M === "DELETE") {
    S.index = { ...S.index, state: "none", recordings: 0, paragraphs: 0, bytes: 0, built_at: null, done: 0 };
    return send(res, 204), true;
  }
  if (path === "/api/health") return send(res, 200, health()), true;
  if (path === "/api/host" && M === "GET") return send(res, 200, hostInfo()), true;
  if (path === "/api/host/actions" && M === "POST") {
    if (!H.online) return send(res, 503, { error: "host helper offline" }), true;
    const b = await readJson(req);
    if (!Object.keys(STEPS).includes(b.action)) return send(res, 422, { error: "unknown action" }), true;
    const cur = H.cur ? H.acts.get(H.cur) : null;
    if (cur && (cur.status === "queued" || cur.status === "running")) return send(res, 409, { error: "an action is already running" }), true;
    const a = newAct(b.action);
    if (b.action === "setup") H.state = "setting_up";
    return send(res, 202, { id: a.id }), true;
  }
  const ha = path.match(/^\/api\/host\/actions\/([^/]+)(\/cancel)?$/);
  if (ha) {
    const a = H.acts.get(ha[1]);
    if (!a) return send(res, 404, { error: "no such action" }), true;
    if (ha[2] && M === "POST") {
      if (a.status === "queued" || a.status === "running") {
        a.status = "cancelled";
        a.steps.forEach((x) => x.status === "running" && (x.status = "pending"));
        if (a.action === "setup") H.state = "not_set_up";
        H.freeze = false;
      }
      return send(res, 200, pubAct(a)), true;
    }
    return send(res, 200, pubAct(a)), true;
  }
  if (path === "/api/stats") return send(res, 200, stats()), true;
  if (path === "/api/settings") {
    if (M === "PUT") {
      const b = await readJson(req);
      const next = { ...S.settings };
      for (const k of ["audio_retention_days", "transcript_retention_days", "document_retention_days"] as const)
        if (k in b) {
          if (b[k] !== null && (!Number.isInteger(b[k]) || b[k] < 0)) return send(res, 422, { error: `${k} must be a whole number of days or null` }), true;
          next[k] = b[k];
        }
      if (b.model_idle_unload_min != null) {
        if (!Number.isInteger(b.model_idle_unload_min) || b.model_idle_unload_min < 1) return send(res, 422, { error: "model_idle_unload_min must be ≥ 1" }), true;
        next.model_idle_unload_min = b.model_idle_unload_min;
      }
      if (b.default_language) next.default_language = b.default_language;
      if (typeof b.filler_filter === "boolean") next.filler_filter = b.filler_filter;
      if (typeof b.speakers_auto === "boolean") next.speakers_auto = b.speakers_auto;
      if ("dictation_history" in b) {
        if (typeof b.dictation_history !== "boolean") return send(res, 422, { error: "dictation_history must be a boolean" }), true;
        next.dictation_history = b.dictation_history;
      }
      // #76: the console master Live preview switch (non-boolean/null 422, like the backend)
      if ("dictation_live_preview" in b) {
        if (typeof b.dictation_live_preview !== "boolean") return send(res, 422, { error: "dictation_live_preview must be a boolean" }), true;
        next.dictation_live_preview = b.dictation_live_preview;
      }
      // P9 (79-12): automatic notes
      if ("notes_auto_create" in b) {
        if (typeof b.notes_auto_create !== "boolean") return send(res, 422, { error: "notes_auto_create must be a boolean" }), true;
        next.notes_auto_create = b.notes_auto_create;
      }
      if ("notes_auto_draft" in b) {
        if (typeof b.notes_auto_draft !== "boolean") return send(res, 422, { error: "notes_auto_draft must be a boolean" }), true;
        next.notes_auto_draft = b.notes_auto_draft;
      }
      // #92: templates are replaced as a whole (the backend's limits)
      if ("note_templates" in b) {
        const t = b.note_templates;
        const ok = Array.isArray(t) && t.length <= 20 && new Set(t.map((x: { id?: unknown }) => x?.id)).size === t.length &&
          t.every((x: { id?: unknown; name?: unknown; body?: unknown }) => typeof x?.id === "string" && /^[A-Za-z0-9_-]{1,60}$/.test(x.id) && typeof x.name === "string" && !!x.name.trim() && x.name.length <= 60 && typeof x.body === "string" && x.body.length <= 5000);
        if (!ok) return send(res, 422, { error: "note_templates is invalid", code: "invalid" }), true;
        next.note_templates = t.map((x: { id: string; name: string; body: string }) => ({ id: x.id, name: x.name, body: x.body }));
      }
      if (typeof b.live_default === "boolean") next.live_default = b.live_default;
      if (["faster", "balanced", "accurate"].includes(b.live_latency)) next.live_latency = b.live_latency;
      for (const k of ["final_model", "live_model"] as const)
        if (k in b) {
          if (b[k] !== "turbo" && b[k] !== "large-v3") return send(res, 422, { error: `${k} must be turbo or large-v3` }), true;
          if (b[k] === "large-v3" && S.lv3 !== "installed") return send(res, 409, { error: "Download Large-v3 first." }), true;
          next[k] = b[k];
        }
      // Access password (write-only; mirrors the backend's validation and never echoes the value).
      if ("access_password" in b && "access_password_clear" in b) return send(res, 422, { error: "send access_password or access_password_clear, not both" }), true;
      if ("access_password" in b) {
        const v = b.access_password;
        if (typeof v !== "string") return send(res, 422, { error: "access_password must be a string" }), true;
        if (v !== v.trim()) return send(res, 422, { error: "access_password must not start or end with whitespace" }), true;
        if (v.length < 8 || v.length > 200) return send(res, 422, { error: "access_password must be 8..200 characters" }), true;
        next.access_password_set = true;
      }
      if ("access_password_clear" in b) {
        if (b.access_password_clear !== true) return send(res, 422, { error: "access_password_clear must be true" }), true;
        next.access_password_set = false;
      }
      if (url.searchParams.get("dry_run") === "1") return send(res, 200, { would_delete: sweep(next, false) }), true;
      sweep(next, true);
      S.settings = next;
      emit("health", health());
    }
    return send(res, 200, S.settings), true;
  }

  // live transcription (P3.5)
  if (path === "/api/live/sessions" && M === "POST") {
    if (S.liveU === "busy") return send(res, 409, { reason: "busy", error: "worker busy with a batch job" }), true;
    if (S.liveU === "offline") return send(res, 503, { error: "worker offline" }), true;
    const b = await readJson(req);
    if (b.model === "large-v3" && S.lv3 !== "installed") return send(res, 422, { reason: "invalid", error: "Large-v3 isn't downloaded" }), true;
    const id = `live_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 5)}`;
    S.live.set(id, { channels: b.channels === 2 ? 2 : 1, language: b.language && b.language !== "auto" ? b.language : null });
    // P3.8 · S2: the gain is measured once, after ~5 s; the preview reports it up front so the chip shows.
    // `quiet` is the same record a job carries ({reason, gain_db, ...}), never a bare string.
    return send(res, 201, {
      session_id: id,
      gain_db: S.settings.quiet_boost === "off" ? 0 : 12,
      quiet: S.settings.quiet_boost === "off" ? { reason: "off", gain_db: 0 } : { reason: "boost", gain_db: 12, rms_before: -31, rms_after: -19, snr_db: 18, peak: -2.1, mode: "auto" },
    }), true;
  }
  const lm = path.match(/^\/api\/live\/sessions\/([^/]+)(\/audio)?$/);
  if (lm) {
    const ses = S.live.get(lm[1]);
    if (!ses) return send(res, 404, { error: "live session not found" }), true;
    if (M === "DELETE") {
      S.live.delete(lm[1]);
      return send(res, 204), true;
    }
    if (lm[2] && M === "POST") {
      if (S.liveU === "busy") return send(res, 409, { reason: "busy" }), true;
      if (S.liveU === "offline") return send(res, 503, { error: "worker offline" }), true;
      const buf = await readBody(req);
      const ch = url.searchParams.get("channel") === "R" ? "R" : "L";
      const t0 = Number(url.searchParams.get("t0") || 0);
      const end = t0 + buf.length / 4 / 16000;
      const speaker = ses.channels === 2 ? (ch === "L" ? "you" : "others") : null;
      const pool = ch === "R" ? LIVE_OTHERS : LIVE_YOU;
      if (t0 >= 8) ses.language = ses.language ?? "ar"; // detected on the first ~10 s
      // one line every 3 s of audio (offset per channel); the newest one is still in progress
      const segs = [];
      // a line every 2 s per channel; lines overlapping the window are (re)sent and de-duplicated by start time
      for (let t = Math.floor(t0 / 2) * 2 + (ch === "R" ? 1 : 0); t < end; t += 2) {
        if (t + 1.8 < t0) continue;
        const k = Math.floor(t / 2);
        const fin = t + 2 <= end - 0.3;
        segs.push({ start: +t.toFixed(2), end: +Math.min(t + 1.8, end).toFixed(2), text: pool[k % pool.length], speaker, final: fin });
      }
      return send(res, 200, { segments: segs, language: ses.language }), true;
    }
  }

  // workers (change 11)
  if (path === "/api/workers" && M === "GET") {
    workerStatus();
    return send(res, 200, { workers: S.workers, routing: S.routing }), true;
  }
  if (path === "/api/workers/routing" && M === "PUT") {
    const b = await readJson(req);
    if (b.fallback !== "wait" && b.fallback !== "next_ready") return send(res, 422, { error: "fallback must be wait or next_ready" }), true;
    S.routing = { fallback: b.fallback };
    return send(res, 200, S.routing), true;
  }
  const fakeTest = (url: string, kind: string) => {
    const off = /10\.244\.0\.31|offline|unreachable/.test(url);
    return off
      ? { ok: false, latency_ms: null, error: `connect timeout (${new URL(url).host})` }
      : { ok: true, latency_ms: 38, device: kind === "native" ? "Apple M2 Pro" : "RTX 4090", models: kind === "native" ? undefined : ["large-v3-turbo", "large-v3", "distil-large-v3"] };
  };
  if (path === "/api/workers/test" && M === "POST") {
    const b = await readJson(req);
    await new Promise((r) => setTimeout(r, 500));
    try {
      return send(res, 200, fakeTest(String(b.url), b.kind)), true;
    } catch {
      return send(res, 422, { error: "invalid URL" }), true;
    }
  }
  if (path === "/api/workers" && M === "POST") {
    const b = await readJson(req);
    if (!b.name || !b.url || !b.kind) return send(res, 422, { error: "name, kind and url are required" }), true;
    const t = fakeTest(b.url, b.kind);
    const w: Worker = {
      id: `wk_${Date.now().toString(36)}`, name: b.name, kind: b.kind, url: b.url, has_token: !!b.token, token_hint: b.token ? `••••${String(b.token).slice(-4)}` : null,
      model: b.model ?? null, is_default: !!b.is_default, enabled: true, builtin: false, status: t.ok ? "ready" : "offline", device: t.ok ? t.device ?? null : null,
      model_line: t.ok ? `${t.device} · ${b.model ?? "large-v3-turbo"}` : null, latency_ms: t.latency_ms, last_seen_at: t.ok ? iso(Date.now()) : null,
    };
    if (w.is_default) S.workers.forEach((x) => (x.is_default = false));
    S.workers.push(w);
    return send(res, 201, w), true;
  }
  const wm = path.match(/^\/api\/workers\/([^/]+)(?:\/(test|models|download|download\/cancel|dashboard-ticket))?$/);
  if (wm) {
    const w = S.workers.find((x) => x.id === wm[1]);
    if (!w) return send(res, 404, { error: "worker not found" }), true;
    // 27 Oct 2026: the console's "Open worker dashboard" — a one-time link, never the token (app
    // worker_dashboard.py). Here the ticket is a demo string and the worker is not really opened.
    if (wm[2] === "dashboard-ticket") {
      await new Promise((r) => setTimeout(r, 150));
      if (w.kind !== "openai_compatible") return send(res, 409, { error: "this worker has no dashboard" }), true;
      const local = w.name === "GPU worker (this machine)" || /host\.docker\.internal/.test(w.url);
      if (!w.has_token && !local) {
        return send(res, 409, { error: "this worker has no token, so the app cannot sign a dashboard session" }), true;
      }
      return send(res, 200, {
        dashboard_url: `${w.url.replace(/\/v1\/?$/, "")}/dashboard?ticket=demo.${Date.now().toString(36)}`,
        expires_in: 60,
        worker: { id: w.id, name: w.name },
      }), true;
    }
    if (wm[2] === "test") {
      await new Promise((r) => setTimeout(r, 400));
      const t = w.status === "offline" ? { ok: false, latency_ms: null, error: "connect timeout (192.168.1.31:9001)" } : { ok: true, latency_ms: w.latency_ms ?? 20, device: w.device, models: w.kind === "openai_compatible" ? ["large-v3-turbo", "large-v3", "distil-large-v3"] : undefined };
      if (t.ok) w.last_seen_at = iso(Date.now());
      return send(res, 200, t), true;
    }
    if (wm[2] === "models") return send(res, 200, { models: w.kind === "openai_compatible" ? ["large-v3-turbo", "large-v3", "distil-large-v3"] : [] }), true;
    if (wm[2] === "download/cancel" && S.lv3 === "downloading") {
      S.lv3 = "missing";
      S.lv3Bytes = 0;
      S.lv3Cancelled = true;
      emit("health", health());
      return send(res, 200, { download: { status: "cancelled" } }), true;
    }
    if (wm[2] === "download" && M === "POST") {
      const b = await readJson(req);
      if (b.model_id === LV3_ID) {
        if (S.lv3 === "installed") return send(res, 200, { download: { status: "done" } }), true;
        if (S.lv3 === "downloading" || S.modelMode === "downloading") return send(res, 409, { error: "a download is already running" }), true;
        S.lv3 = "downloading";
        S.lv3Bytes = 0;
        S.lv3Cancelled = false;
        emit("health", health());
        return send(res, 202, { download: { status: "running" } }), true;
      }
    }
    if (wm[2] === "download/cancel") {
      if (S.modelMode !== "downloading") return send(res, 409, { error: "no download running" }), true;
      S.modelMode = "missing";
      S.dlCancelled = true;
      workerStatus();
      emit("health", health());
      return send(res, 200, { status: "cancelled" }), true;
    }
    if (wm[2] === "download") {
      if (S.modelMode === "ok") return send(res, 409, { error: "model already present" }), true;
      S.dlCancelled = false;
      S.modelMode = "downloading";
      S.dl.bytes = 0;
      workerStatus();
      emit("health", health());
      return send(res, 202, { status: "running" }), true;
    }
    if (M === "DELETE") {
      if (w.builtin || w.is_default) return send(res, 409, { error: w.builtin ? "This Mac can't be removed" : "Make another worker the default first" }), true;
      S.workers = S.workers.filter((x) => x !== w);
      return send(res, 204), true;
    }
    if (M === "PATCH") {
      const b = await readJson(req);
      for (const k of ["name", "url", "model", "enabled"] as const) if (k in b) (w as any)[k] = b[k];
      if ("kind" in b && !w.builtin) w.kind = b.kind;
      if ("token" in b) {
        w.has_token = !!b.token;
        w.token_hint = b.token ? `••••${String(b.token).slice(-4)}` : null;
      }
      if (b.is_default) S.workers.forEach((x) => (x.is_default = x === w));
      return send(res, 200, w), true;
    }
    return send(res, 200, w), true;
  }

  // document prompts (10b)
  if (path === "/api/prompts") return send(res, 200, (["srs", "translation"] as const).map(promptOut)), true;
  const pm = path.match(/^\/api\/prompts\/(srs|translation)(?:\/(reset|versions)(?:\/(\d+)\/restore)?)?$/);
  if (pm) {
    const [, kind, sub, n] = pm;
    const st = S.prompts[kind];
    const save = (text: string) => {
      const top = st.versions[0]?.n ?? 0;
      st.text = text;
      st.updated_at = iso(Date.now());
      st.versions.unshift({ n: top + 1, text, created_at: st.updated_at });
      st.versions = st.versions.slice(0, 5);
    };
    if (!sub && M === "PUT") {
      const b = await readJson(req);
      if (typeof b.text !== "string" || !b.text.trim()) return send(res, 422, { error: "text must be non-empty" }), true;
      save(b.text);
      return send(res, 200, promptOut(kind)), true;
    }
    if (sub === "reset") {
      st.text = DEFAULT_PROMPT[kind];
      st.updated_at = null;
      return send(res, 200, promptOut(kind)), true;
    }
    if (sub === "versions" && n) {
      const v = st.versions.find((x) => x.n === Number(n));
      if (!v) return send(res, 404, { error: "version not found" }), true;
      save(v.text);
      return send(res, 200, promptOut(kind)), true;
    }
    if (sub === "versions") return send(res, 200, st.versions.map((v) => ({ ...v, is_current: v.text === st.text }))), true;
    return send(res, 200, promptOut(kind)), true;
  }

  // #92 connectors ([sample] names, hints and results; the secret is never returned)
  if (path === "/api/connectors") {
    if (M === "POST") {
      const b = await readJson(req);
      if (!CONN_KINDS.includes(b.kind)) return send(res, 422, { error: "unknown kind", code: "invalid" }), true;
      if (typeof b.secret !== "string" || !CONN_SECRET[b.kind as MConn["kind"]].test(b.secret)) return send(res, 422, { error: "that does not look like a valid secret", code: "invalid" }), true;
      if (CONN.list.length >= 20) return send(res, 422, { error: "at most 20 connectors", code: "too_many" }), true;
      const config = connConfig(b.kind, b.config);
      if (!config) return send(res, 422, { error: CONN_CFG_ERR, code: "invalid" }), true;
      const c: MConn = { id: `con_${ulid()}`, kind: b.kind, label: String(b.label ?? "").trim().slice(0, 80) || CONN_LABEL[b.kind as MConn["kind"]], config, enabled: true, last_test: null, _secret: b.secret };
      CONN.list.push(c);
      return send(res, 201, pubConn(c)), true;
    }
    return send(res, 200, CONN.list.map(pubConn)), true;
  }
  const cm = path.match(/^\/api\/connectors\/([^/]+)(?:\/(test|targets))?$/);
  if (cm) {
    const c = CONN.list.find((x) => x.id === decodeURIComponent(cm[1]));
    if (!c) return send(res, 404, { error: "connector not found", code: "connector_not_found" }), true;
    if (cm[2] === "test" && M === "POST") {
      await new Promise((r) => setTimeout(r, 600));
      const ok = !c._secret.includes("bad");
      c.last_test = { ok, at: iso(Date.now()), error: ok ? null : "secret_rejected" };
      return send(res, 200, { ok, error: c.last_test.error }), true;
    }
    if (cm[2] === "targets") {
      const t = c.kind === "github" ? (c.config.repos ?? []).map((r) => ({ id: r, name: r }))
        : c.kind === "linear" ? [{ id: "team-eng", name: "ENG Engineering" }, { id: "team-ops", name: "OPS Operations" }] : [];
      return send(res, 200, t), true;
    }
    if (M === "PATCH") {
      const b = await readJson(req);
      if (b.secret) {
        if (!CONN_SECRET[c.kind].test(b.secret)) return send(res, 422, { error: "that does not look like a valid secret", code: "invalid" }), true;
        c._secret = b.secret;
      }
      if (typeof b.label === "string") c.label = b.label.trim().slice(0, 80) || CONN_LABEL[c.kind];
      if (b.config) {
        const config = connConfig(c.kind, b.config);
        if (!config) return send(res, 422, { error: CONN_CFG_ERR, code: "invalid" }), true;
        c.config = config;
      }
      if (typeof b.enabled === "boolean") c.enabled = b.enabled;
      return send(res, 200, pubConn(c)), true;
    }
    if (M === "DELETE") {
      CONN.list = CONN.list.filter((x) => x !== c);
      return send(res, 204), true;
    }
  }

  // providers
  if (path === "/api/providers") {
    if (M === "POST") {
      const b = await readJson(req);
      if (!b.kind) return send(res, 422, { error: "kind is required" }), true;
      const labels: Record<string, string> = { anthropic: "Claude", openai: "OpenAI", opencode_zen: "OpenCode Zen", opencode_go: "OpenCode Go" };
      const key: string = b.api_key ?? "";
      const bases: Record<string, string> = { opencode_zen: "https://opencode.ai/zen/v1", opencode_go: "https://opencode.ai/zen/go/v1" };
      const p: Provider = {
        id: `prv_${Date.now().toString(36)}`, kind: b.kind, label: b.label || labels[b.kind] || "Custom", base_url: b.base_url ?? bases[b.kind] ?? null, model: b.model ?? (b.kind === "anthropic" ? "claude-opus-5-5" : ""),
        has_key: !!key, key_hint: key ? `••••${key.slice(-4)}` : null, is_default: !!b.is_default || !S.providers.some(usable), enabled: true, last_test: null, _key: key,
      };
      if (p.is_default) S.providers.forEach((x) => (x.is_default = false));
      S.providers.push(p);
      return send(res, 201, pubProv(p)), true;
    }
    return send(res, 200, S.providers.map(pubProv)), true;
  }
  let m = path.match(/^\/api\/providers\/([^/]+)(?:\/(test|models))?$/);
  if (m) {
    const pid = decodeURIComponent(m[1]);
    let p = S.providers.find((x) => x.id === pid);
    // Unsaved built-in rows ask for their list as "new:<kind>" (as the backend allows).
    if (!p && pid.startsWith("new:") && m[2] === "models") {
      const kind = pid.slice(4) as Provider["kind"];
      p = { id: pid, kind, label: kind, base_url: null, model: "", has_key: false, key_hint: null, is_default: false, enabled: true, last_test: null };
    }
    if (!p) return send(res, 404, { error: "provider not found" }), true;
    if (m[2] === "models") {
      const open = p.kind === "opencode_zen" || p.kind === "opencode_go";
      // Contract: anthropic without a key → built-in list; OpenAI/custom without a key → 409; a rejected key → 409.
      if (!p.has_key && !open && p.kind !== "anthropic") return send(res, 409, { error: "add a key to load models" }), true;
      if (p.has_key && p._key?.startsWith("bad")) return send(res, 409, { error: "key rejected by the provider (401)" }), true;
      if (S.models === "error") return send(res, 502, { error: "401 from provider, check key" }), true;
      await new Promise((r) => setTimeout(r, S.models === "slow" ? 4000 : 250));
      const M = (id: string, display_name: string, context_tokens: number | null, recommended = false) => ({ id, display_name, context_tokens, recommended });
      const list: Record<string, ReturnType<typeof M>[]> = {
        anthropic: [M("claude-opus-5-5", "Claude Opus 5.5", 1_000_000, true), M("claude-fable-5-1", "Claude Fable 5.1", 1_000_000), M("claude-sonnet-5-5", "Claude Sonnet 5.5", 1_000_000), M("claude-haiku-4-5", "Claude Haiku 4.5", 200_000), M("claude-opus-5", "Claude Opus 5", 1_000_000), M("claude-opus-4-8", "Claude Opus 4.8", 200_000)],
        openai: [M("gpt-5", "GPT-5", 400_000, true), M("gpt-5-mini", "GPT-5 mini", 400_000), M("gpt-oss-120b", "gpt-oss 120B", 128_000)],
        opencode_zen: [M("claude-opus-5-5", "Claude Opus 5.5", 1_000_000), M("gpt-5", "GPT-5", 400_000), M("glm-5.1", "GLM 5.1", 200_000), M("kimi-k2.6", "Kimi K2.6", 256_000), M("qwen3.6-coder", "Qwen 3.6 Coder", 256_000)],
        opencode_go: [M("deepseek-v4.1-flash", "DeepSeek V4.1 Flash", 128_000), M("deepseek-v4-pro", "DeepSeek V4 Pro", 128_000), M("glm-5.1", "GLM 5.1", 200_000, true), M("glm-5.2", "GLM 5.2", 200_000), M("qwen3.6-plus", "Qwen 3.6 Plus", 256_000), M("kimi-k2.6", "Kimi K2.6", 256_000), ...Array.from({ length: 32 }, (_, i) => M(`community-model-${i + 1}`, `Community model ${i + 1}`, null))],
        openai_compatible: [M("local-model", "local-model", null)],
      };
      const refresh = url.searchParams.get("refresh") === "1";
      const source = p.kind === "anthropic" && !p.has_key ? "builtin" : refresh || p.has_key ? "live" : "cache";
      // A key may see fewer models than the public list (e.g. Go keys without glm-5.1): exercises "not available to this key".
      let models = list[p.kind] ?? [];
      if (p.has_key && p.kind === "opencode_go" && p._key?.includes("lite")) models = models.filter((m) => m.id !== "glm-5.1");
      return send(res, 200, { models, fetched_at: iso(refresh ? Date.now() : Date.now() - 120_000), source }), true;
    }
    if (m[2] === "test") {
      await new Promise((r) => setTimeout(r, 700));
      const bad = !p._key || p._key.startsWith("bad");
      p.last_test = { ok: !bad, at: iso(Date.now()), error: bad ? "invalid key" : null };
      return send(res, 200, pubProv(p)), true;
    }
    if (M === "DELETE") {
      S.providers = S.providers.filter((x) => x !== p);
      if (p.is_default) {
        const n = S.providers.find(usable);
        if (n) n.is_default = true;
      }
      return send(res, 204), true;
    }
    if (M === "PATCH") {
      const b = await readJson(req);
      if ("api_key" in b) {
        p._key = b.api_key;
        p.has_key = !!b.api_key;
        p.key_hint = b.api_key ? `••••${String(b.api_key).slice(-4)}` : null;
        p.last_test = null;
      }
      for (const k of ["label", "base_url", "model", "enabled"] as const) if (k in b) (p as any)[k] = b[k];
      if (b.is_default) S.providers.forEach((x) => (x.is_default = x === p));
      return send(res, 200, pubProv(p)), true;
    }
    return send(res, 200, pubProv(p)), true;
  }

  // P3.7 variants: the same audio with the other model
  const vm = path.match(/^\/api\/jobs\/([^/]+)\/variants(?:\/(turbo|large-v3)(\/use)?)?$/);
  if (vm) {
    const j = S.jobs.find((x) => x.id === vm[1]);
    if (!j) return send(res, 404, { error: "job not found" }), true;
    const list = S.variants.get(j.id) ?? [];
    if (!vm[2] && M === "GET") return send(res, 200, { variants: list }), true;
    if (!vm[2] && M === "POST") {
      const b = await readJson(req);
      if (b.model !== "turbo" && b.model !== "large-v3") return send(res, 422, { error: "model must be turbo or large-v3" }), true;
      if (b.model === j.model) return send(res, 409, { error: "the transcript already uses this model" }), true;
      if (b.model === "large-v3" && S.lv3 !== "installed") return send(res, 409, { error: "Large-v3 isn't downloaded yet." }), true;
      if (!j.audio_available) return send(res, 409, { error: "the audio was deleted" }), true;
      const v: Variant = { model: b.model, status: "queued", progress: 0, eta_sec: null, processing_sec: null, speed_x: null, error: null };
      S.variants.set(j.id, [...list.filter((x) => x.model !== b.model), v]);
      return send(res, 202, v), true;
    }
    const v = list.find((x) => x.model === vm[2]);
    if (!v) return send(res, 404, { error: "no variant for this model" }), true;
    if (vm[3] && M === "POST") {
      if (v.status !== "done" || !v.segments) return send(res, 409, { error: "the variant isn't finished" }), true;
      j.segments = v.segments;
      j.segment_count = v.segments.length;
      j.model = v.model;
      j.speed_x = v.speed_x;
      j.processing_sec = v.processing_sec;
      S.variants.set(j.id, list.filter((x) => x !== v));
      emit("segments", { job_id: j.id, segments: j.segments });
      emit("job", pub(j));
      return send(res, 200, pub(j)), true;
    }
    if (M === "DELETE") {
      S.variants.set(j.id, list.filter((x) => x !== v));
      return send(res, 204), true;
    }
  }

  // jobs
  if (path === "/api/jobs" && M === "POST") {
    const buf = await readBody(req);
    if (buf.length > 5120 * 1024 * 1024) return send(res, 413, { error: "File is larger than 5 GB." }), true;
    if (S.lowDisk) return send(res, 507, { error: "insufficient_storage", detail: "need 1.5 × file size free on /data" }), true;
    const f = multipart(buf, String(req.headers["content-type"] ?? ""));
    if (!f.file?.filename) return send(res, 422, { error: "file is required" }), true;
    if (noteTargetError(res, f.note_id?.value)) return true; // #82-2: no job is made

    if (!/\.(ogg|oga|opus|aac|wav|m4a|mp3|flac|webm|mp4|m4v|mov|mkv)$/i.test(f.file.filename)) return send(res, 415, { error: `Unsupported file type: ${f.file.filename}` }), true;
    const lang = (f.language?.value || "ar") as Job["language_req"];
    const j = job({ filename: f.file.filename, created: Date.now(), dur: null, status: "queued", lang: lang === "en" ? "en" : "ar", speed: 20 + Math.random() * 5 });
    j.language_req = lang;
    j.language = null;
    j.prompt = f.prompt?.value ?? "";
    j.source = (f.source?.value as Job["source"]) || "upload";
    const want = S.workers.find((w) => w.id === f.worker_id?.value) ?? S.workers.find((w) => w.is_default);
    const ok = (w?: Worker) => !!w && (w.status === "ready" || w.status === "busy");
    const used = ok(want) ? want : S.routing.fallback === "next_ready" ? S.workers.find(ok) : want;
    j.worker_id = used?.id ?? null;
    j.worker_label = used?.name ?? null;
    j.size_bytes = f.file.size;
    j.channels = f.channels?.value === "2" ? 2 : 1;
    const wantModel = f.model?.value || S.settings.final_model;
    if (wantModel !== "turbo" && wantModel !== "large-v3") return send(res, 422, { error: "model must be turbo or large-v3" }), true;
    if (wantModel === "large-v3" && S.lv3 !== "installed") return send(res, 409, { error: "Large-v3 isn't downloaded yet." }), true;
    j.model = wantModel;
    try {
      if (f.marks?.value) j.marks = JSON.parse(f.marks.value);
    } catch {
      /* ignore bad marks */
    }
    j.audio_sec = j.source === "record" ? Math.max(2, Math.round(f.file.size / 4000)) : 30 + Math.round(Math.random() * 60);
    S.jobs.push(j);
    noteAttach(j.id, f.note_id?.value);
    renumberQueue();
    emit("job", pub(j));
    return send(res, 201, pub(j)), true;
  }
  // P3.8 · S3 (change 35): search every indexed transcript line. Sample data only — hits come from
  // the seeded jobs and follow the real shape (≤3 snippets per recording, `<mark>` snippets, `matched`
  // counts, `idx`, `next_cursor` pages recordings), so the console's grouping and jump can be reviewed.
  if (path === "/api/search" && M === "POST") {
    const b = await readJson(req);
    const q = String(b.q ?? "").trim().toLowerCase();
    const limit = Math.min(50, Number(b.limit ?? 20) || 20);
    const off = Number(b.cursor ?? 0) || 0;
    // "Show N more in this recording": one job, up to `per_recording` (3..50) snippets, no paging.
    const one = typeof b.job_id === "string" && b.job_id ? b.job_id : null;
    const perJob = one ? 0 : 3;
    const perLimit = Math.min(50, Math.max(3, Number(b.per_recording ?? perJob) || perJob));
    const wordAt = (text: string) => {
      const lower = text.toLowerCase();
      for (let i = lower.indexOf(q); i >= 0; i = lower.indexOf(q, i + q.length)) {
        if (i === 0 || !/[\p{L}\p{N}]/u.test(text[i - 1])) return i;
      }
      return -1;
    };
    // P4: `speaker` (a person id, `you`, `unnamed`) keeps only that speaker's lines, all of them; word search only.
    const who = typeof b.speaker === "string" && b.speaker ? b.speaker : null;
    if (who && b.mode === "meaning") return send(res, 422, { error: "the speaker filter works with word search only" }), true;
    const bySpeaker = (j: Job, x: Seg) => {
      const s = (j._spk ?? []).find((k) => k.key === x.speaker_key);
      if (!s) return false;
      return who === "you" ? s.key === "you" : who === "unnamed" ? s.key !== "you" && !s.person_id && !s.label : s.person_id === who;
    };
    const matches = [];
    if (q) {
      // Recordings newest first — the backend's order (no best-match ranking any more).
      for (const j of [...S.jobs].sort((x, y) => y.created_at.localeCompare(x.created_at))) {
        if (j.status !== "done" || (b.language && j.language !== b.language)) continue;
        if (b.since && j.created_at < b.since) continue;
        const segs = b.include_filtered && j._hidden ? [...j.segments, ...j._hidden].sort((x, y) => x.start - y.start) : j.segments;
        const found = segs
          .map((s) => ({ s, i: wordAt(s.text) }))
          .filter((x) => x.i >= 0 && (!who || bySpeaker(j, x.s)));
        if (!found.length || (one && j.id !== one)) continue;
        matches.push({ j, found });
      }
    }
    const total = matches.reduce((n, x) => n + x.found.length, 0);
    const page = one ? matches : matches.slice(off, off + limit);
    const hits = page.flatMap(({ j, found }) =>
      found.slice(0, who ? undefined : perLimit).map(({ s, i }) => {
        const pad = s.start > 0 ? 1 : 0; // the snippet opens with an ellipsis
        const text = s.text.trim();
        const snippet = `${pad ? "…" : ""}${text.slice(0, i)}<mark>${text.slice(i, i + q.length)}</mark>${text.slice(i + q.length)}…`;
        return {
          job_id: j.id,
          filename: j.filename,
          created_at: j.created_at,
          language: j.language,
          model: j.model === "turbo" ? "whisper-large-v3-turbo" : "whisper-large-v3",
          audio_sec: j.audio_sec,
          start: s.start,
          idx: s.idx,
          speaker: spkSegs(j, [s])[0].speaker_name ?? s.speaker ?? null,
          snippet,
          score: -1,
          matched: found.length,
        };
      }),
    );
    // P3.8 · S7: mode "meaning" adds paragraph-window hits (sample data) and says how each line was found.
    const meaningOn = b.mode === "meaning";
    const meaningReady = meaningOn && !one && S.index.state === "ready";
    let out = hits as Record<string, unknown>[];
    let byMeaning = 0;
    if (meaningOn) {
      out = hits.map((h) => ({ ...h, via: "word", chunk: null, score: 0.8 }));
      if (meaningReady) {
        for (const { j, found } of page) {
          const spare = j.segments.filter((s) => !found.some((f) => f.s.idx === s.idx)).slice(0, 2);
          for (const [n, s] of spare.entries()) {
            byMeaning++;
            out.push({
              job_id: j.id,
              filename: j.filename,
              created_at: j.created_at,
              language: j.language,
              model: j.model === "turbo" ? "whisper-large-v3-turbo" : "whisper-large-v3",
              audio_sec: j.audio_sec,
              start: s.start,
              idx: s.idx,
              speaker: spkSegs(j, [s])[0].speaker_name ?? s.speaker ?? null,
              snippet: s.text.trim().slice(0, 200),
              score: 0.42,
              matched: found.length + spare.length,
              via: "meaning",
              chunk: n,
            });
          }
        }
      }
    }
    const semantic = !meaningOn
      ? null
      : meaningReady
        ? { used: true, indexed: S.index.paragraphs }
        : { used: false, reason: S.index.state === "building" ? "building" : S.index.state === "error" ? "error" : "none" };
    return send(res, 200, {
      hits: out,
      total: total + byMeaning,
      recordings: matches.length,
      ...(meaningOn ? { by_meaning: byMeaning, mode: "meaning", semantic } : {}),
      took_ms: 3,
      next_cursor: one ? null : off + limit < matches.length ? String(off + limit) : null,
    }), true;
  }
  // Change 43 + #79-11: what Clear all history would remove (the confirm's notes count). shortcut: no POST, the
  // mock never clears; add one if a preview has to run the delete.
  if (path === "/api/history/summary" && M === "GET")
    return send(res, 200, { jobs: S.jobs.length, recordings: S.jobs.filter((j) => j.audio_available).length, transcripts: S.jobs.length, documents: S.jobs.reduce((n, j) => n + j.documents.files.length, 0), bytes: 0, notes: NOTE.notes.filter((n) => !n.deleted_at).length }), true;
  if (path === "/api/history/clear" && M === "GET")
    return send(res, 200, { state: "idle", done: 0, total: 0, per_kind: { recordings: 0, transcripts: 0, documents: 0 }, bytes_freed: 0, error: null, started_at: null, finished_at: null }), true;
  // P9 (#79 + #82): notes, folders, chats, consent — docs/API-CONTRACT.md "P9 — Notes & Collaboration".
  if (path === "/api/consent" || path.startsWith("/api/notes")) {
    if (await noteRoutes(req, res, url, M)) return true;
  }
  // P4 (#78): a recording's speakers, people and voiceprints.
  if (/^\/api\/(calendars?|action-items)(\/|$)/.test(path) || /^\/api\/jobs\/[^/]+\/(meeting|action-items)(\/|$)/.test(path)) return meetingRoutes(req, res, url, path, M);
  if (path.startsWith("/api/people") || path === "/api/voices/forget" || /^\/api\/jobs\/[^/]+\/(speakers|segments\/\d+\/speaker)/.test(path)) return speakerRoutes(req, res, path, M);
  // #77 (P8.1 item 6): API keys, the Dictation card's state, pairing codes and this machine's certificate.
  if (path === "/api/keys" || path.startsWith("/api/keys/")) return keyRoutes(req, res, url, M);
  if (path === "/api/dictate" && M === "GET") return send(res, 200, dictateInfo77()), true;
  if (path === "/api/dictate/pairings" || path.startsWith("/api/dictate/pairings/")) return pairingRoutes(req, res, path, M);
  if (path === "/api/tls" && M === "GET") return send(res, 200, { tls: R77.tls ? TLS77 : null }), true;
  // #72 (P8.1): dictation history — docs/API-CONTRACT.md "P8.1 — Dictation history".
  if (path === "/api/dictations" || path.startsWith("/api/dictations/")) return dictationRoutes(req, res, url, M);
  // #73 (P8.1 item 2): tone per app — docs/API-CONTRACT.md "P8.1 — Tone per app".
  if (path === "/api/dictation/tones" || path === "/api/dictation/tones/resolve") return toneRoutes(req, res, url, M);
  // #75 (P8.1 item 4): the assistant key — settings, and the console's confirm / cancel of an Ask again.
  if (path === "/api/dictation/assistant") return assistantSettingsRoutes(req, res, M);
  if (/^\/v1\/assistant\/[^/]+\/cancel$/.test(path)) return assistantTaskRoutes(req, res, path, M);
  if (path === "/api/jobs") {
    const q = (url.searchParams.get("q") ?? "").toLowerCase();
    const st = url.searchParams.get("status");
    const lang = url.searchParams.get("language");
    const since = url.searchParams.get("since");
    const limit = Math.min(200, Number(url.searchParams.get("limit") ?? 50) || 50);
    const off = Number(url.searchParams.get("cursor") ?? 0) || 0;
    const all = S.jobs
      .filter((j) => (!q || j.filename.toLowerCase().includes(q)) && (!st || j.status === st) && (!lang || j.language === lang) && (!since || j.created_at >= since))
      .sort((a, b) => b.created_at.localeCompare(a.created_at));
    const items = all.slice(off, off + limit).map(pub);
    return send(res, 200, { items, next_cursor: off + limit < all.length ? String(off + limit) : null }), true;
  }
  m = path.match(/^\/api\/jobs\/([^/]+)(?:\/(.+))?$/);
  if (m) {
    const j = S.jobs.find((x) => x.id === m![1]);
    if (!j) return send(res, 404, { error: "job not found" }), true;
    const sub = m[2];
    if (!sub) {
      if (M === "DELETE") {
        S.jobs = S.jobs.filter((x) => x !== j);
        noteJobGone(j.id);
        renumberQueue();
        emit("job_deleted", { id: j.id });
        return send(res, 204), true;
      }
      return send(res, 200, detail(j, url.searchParams.get("include_filtered") === "1")), true;
    }
    if (sub === "cancel") {
      if (j.status === "queued" || j.status === "running") {
        j.status = "cancelled";
        j.finished_at = iso(Date.now());
        renumberQueue();
        emit("job", pub(j));
        S.jobs.filter((x) => x.status === "queued").forEach((x) => emit("job", pub(x)));
      }
      return send(res, 200, pub(j)), true;
    }
    if (sub === "retry") {
      if (!j.audio_available) return send(res, 409, { error: "audio was deleted by the retention sweep" }), true;
      const n = job({ filename: j.filename, created: Date.now(), dur: j.audio_sec ?? 40, status: "queued", lang: j.language ?? "ar" });
      S.jobs.push(n);
      renumberQueue();
      emit("job", pub(n));
      return send(res, 201, pub(n)), true;
    }
    if (sub === "audio") {
      if (!j.audio_available) return send(res, 410, { error: "audio deleted" }), true;
      const b = wav(j.id, j.audio_sec ?? 20);
      const range = req.headers.range?.match(/bytes=(\d*)-(\d*)/);
      res.setHeader("Accept-Ranges", "bytes");
      res.setHeader("Content-Type", "audio/wav");
      if (range) {
        const start = range[1] ? Number(range[1]) : 0;
        const end = range[2] ? Math.min(Number(range[2]), b.length - 1) : b.length - 1;
        res.statusCode = 206;
        res.setHeader("Content-Range", `bytes ${start}-${end}/${b.length}`);
        res.setHeader("Content-Length", end - start + 1);
        res.end(b.subarray(start, end + 1));
      } else {
        res.setHeader("Content-Length", b.length);
        res.end(b);
      }
      return true;
    }
    const ex = sub.match(/^export\.(txt|srt|vtt|json)$/);
    if (ex) {
      if (j.status !== "done") return send(res, 409, { error: "job is not done" }), true;
      const [type, body] = exportFile(j, ex[1], url.searchParams.get("timestamps") === "1");
      const stem = encodeURIComponent(j.filename.replace(/\.[^.]+$/, ""));
      const ts = ex[1] === "txt" && url.searchParams.get("timestamps") === "1";
      res.setHeader("X-Content-Type-Options", "nosniff");
    res.setHeader("Content-Disposition", `attachment; filename="${stem}_transcript${ts ? "_timestamps" : ""}.${ex[1]}"`);
      return send(res, 200, body, type), true;
    }
    if (sub === "documents" && M === "POST") {
      const b = await readJson(req);
      const p = b.provider_id ? S.providers.find((x) => x.id === b.provider_id) : S.providers.find((x) => x.is_default && usable(x)) ?? S.providers.find(usable);
      if (!p || !usable(p)) return send(res, 409, { error: "No document provider is configured. Add an API key on the System page." }), true;
      if (j.status !== "done") return send(res, 409, { error: "The transcript isn't finished yet." }), true;
      j.documents = { status: "running", error: null, files: [], provider_label: p.label, model: p.model || null };
      emit("job", pub(j));
      setTimeout(() => {
        if (p.last_test && !p.last_test.ok) {
          j.documents = { ...j.documents, status: "failed", error: `${p.label}: 401 invalid API key` };
        } else {
          const files: DocFile[] = (["srs", "translation"] as const).flatMap((kind) =>
            (["html", "pdf"] as const).map((format) => {
              const name = kind === "srs" ? `Meeting-Recording-and-Action-Point-Extraction-Tool-System-Requirements.${format}` : `Conversation-2026-10-21-EN.${format}`;
              return { kind, format, name, url: `/api/jobs/${j.id}/documents/${encodeURIComponent(name)}`, host_path: `/Users/you/Downloads/whisper-asr/${name}` };
            }),
          );
          j.documents = { ...j.documents, status: "done", files, doc_type: "srs", generated_at: iso(Date.now()) };
        }
        emit("job", pub(j));
      }, 3500);
      return send(res, 200, pub(j)), true;
    }
    const dn = sub.match(/^documents\/(.+)$/);
    if (dn) {
      const name = decodeURIComponent(dn[1]);
      return send(res, 200, `<!doctype html><meta charset=utf-8><title>${name}</title><body style="font:16px system-ui;max-width:720px;margin:40px auto"><h1>${name}</h1><p>Mock document for <b>${j.filename}</b>.</p></body>`, "text/html"), true;
    }
  }

  // OpenAI-compatible bits used by the API page
  if (path === "/v1/models") return send(res, 200, { object: "list", data: [{ id: "large-v3-turbo", object: "model", owned_by: "local" }] }), true;

  send(res, 404, { error: `mock: no route for ${M} ${path}` });
  return true;
}

const DEFAULT_PROMPT: Record<string, string> = {
  srs: `You are writing Document A for a recorded meeting. The transcript is Arabic (any dialect) mixed with English.

1. Classify the meeting first:
   - software (features, systems, requirements) → System Requirements Specification
   - general (status, planning, business) → Meeting Notes
   - mixed → Meeting Notes with a "Software requirements" section
2. Emit <!-- type: srs|notes|mixed --> as the first line.
3. Keep names, numbers and English technical terms exactly as spoken.
4. For action items, include the owner and due date when they were said.`,
  translation: `Translate the transcript into clear, natural English.

- Keep the speaker's meaning; don't summarise.
- Keep English terms that were spoken in English.
- Long transcripts are translated in parts of about 60 minutes and joined.`,
};
const LOCKED: Record<string, string> = {
  srs: `OUTPUT FORMAT (locked)
Return one HTML fragment for the body of the template below. No <script>, no external resources.

<article class="doc"> … </article>   ← inserted into the A4 template with the title, date and machine label.`,
  translation: `OUTPUT FORMAT (locked)
Return one HTML fragment: <article class="doc"><h1>…</h1><p>…</p></article>. No <script>, no external resources.`,
};
function seedPrompts(modified: boolean) {
  S.prompts = {};
  for (const k of ["srs", "translation"]) {
    const t0 = Date.now() - 3 * 86400_000;
    const versions = modified && k === "srs"
      ? [3, 2, 1].map((n) => ({ n, text: DEFAULT_PROMPT[k] + "\n" + "5. Write the summary first.".repeat(n > 1 ? 1 : 0), created_at: iso(t0 + n * 3600_000) }))
      : [];
    S.prompts[k] = { text: versions[0]?.text ?? DEFAULT_PROMPT[k], updated_at: versions[0]?.created_at ?? null, versions };
  }
}
function promptOut(kind: string) {
  const st = S.prompts[kind];
  const isDefault = st.text === DEFAULT_PROMPT[kind];
  // Mock: an edited SRS prompt reports that the shipped default changed since it was saved.
  const changed = !isDefault && kind === "srs";
  const newDefault = DEFAULT_PROMPT[kind].replace("Return one HTML fragment", "Return exactly one HTML fragment") + "\n6. Keep every decision with its owner.";
  return { kind, text: st.text, is_default: isDefault, updated_at: st.updated_at, locked_suffix: LOCKED[kind], default_changed: changed, ...(changed ? { default_text: newDefault } : {}) };
}

const LIVE_YOU = ["طيب، خلينا نبدأ بالـ agenda.", "So the first item is the onboarding flow.", "تمام، بس لازم يكون عندنا checklist واضحة.", "I'll send a proposal by Thursday.", "خلينا نحط موعد مراجعة يوم الأحد.", "تمام، أنا راح أرسل الدعوة."];
const LIVE_OTHERS = ["أيوه واضح، تمام.", "I think Sara can own it, she did the last one.", "Agreed. Let's write it down.", "Launch end of next month if QA goes well.", "Sunday works for me.", "Great. Anything else?"];

// ------------------------------------------------------------------ #72 dictation history ([sample] takes)
type Dict = {
  id: string; job_id: string; created_at: string; updated_at: string; client: "mac" | "linux" | "other"; client_version: string | null;
  mode: "dictate" | "translate" | "edit" | "assistant"; target: string | null; app: { id: string | null; name: string | null; site?: string | null } | null;
  status: "running" | "ok" | "partial" | "failed"; language: string | null; audio_sec: number | null; audio_available: boolean;
  model: string | null; worker_label: string | null;
  text: { spoken: string | null; translated: string | null; cleaned: string | null; copy: string | null; delivered: "cleaned" | "translated" | "spoken" | "edited" | "answered" | "none"; truncated: boolean;
    /** #74 edit entries: the instruction, the selection, the rewrite. */
    instruction?: string | null; original?: string | null; edited?: string | null;
    /** #75 assistant entries: the question and the answer. */
    command?: string | null; answer?: string | null };
  steps: Record<string, any>; attempts: number;
  /** #75: the answer's sources / open target. */
  links?: { path: string; label: string }[];
  /** #77-4: the API key's name when the take came with a key ([sample] "Whisper Dictate — Studio Mac"). */
  device?: string | null;
};
let dictVer = 0;
function bumpDictations() {
  emit("change", { topic: "dictations", v: ++dictVer });
}
/** Derived on read, like the backend (contract: "Derived status"). */
function dictStatus(d: Dict): Dict["status"] {
  const s = d.steps;
  if (s.transcribe?.status === "running" || s.retranscribe?.status === "running") return "running";
  if (d.text.spoken == null && d.text.translated == null) return "failed";
  if (d.mode === "edit" && s.edit?.status !== "ok") return "partial";
  if (d.mode === "assistant") {
    if (["running", "confirm", "choose"].includes(s.assistant?.status)) return "running";
    return ["ok", "chosen"].includes(s.assistant?.status) ? "ok" : "partial";
  }
  if (s.translate?.status === "failed" || ["failed", "client-timeout"].includes(s.cleanup?.status) || ["denied", "failed"].includes(s.paste?.status)) return "partial";
  return "ok";
}
function dictOut(d: Dict): Dict {
  if (d.mode === "assistant") {
    const command = d.text.command ?? d.text.spoken;
    return { ...d, text: { ...d.text, command, translated: null, cleaned: null, copy: d.text.answer ?? command ?? null }, status: dictStatus(d) };
  }
  if (d.mode === "edit") {
    const instruction = d.steps.edit?.instruction ?? d.text.spoken;
    return { ...d, text: { ...d.text, instruction, translated: null, cleaned: null, copy: d.text.edited ?? d.text.original ?? null }, status: dictStatus(d) };
  }
  const copy = d.text.cleaned ?? d.text.translated ?? d.text.spoken;
  return { ...d, text: { ...d.text, copy }, status: dictStatus(d) };
}
/** Eight [sample] takes, the review set of design/whisper-ui/tools/p72-sample.cjs in the contract's shape. */
function seedDictations(now = Date.now()): Dict[] {
  const at = (m: number) => iso(now - m * 60_000);
  const D = (o: Partial<Dict> & { id: string; mins: number; device?: string | null; spoken?: string | null; translated?: string | null; cleaned?: string | null; delivered?: Dict["text"]["delivered"]; original?: string | null; edited?: string | null }): Dict => {
    const created = at(o.mins);
    const t = (k: string, extra: object) => ({ at: created, ...extra });
    const steps: Record<string, any> = {};
    for (const [k, v] of Object.entries(o.steps ?? {})) steps[k] = t(k, v as object);
    return {
      id: o.id, job_id: o.job_id ?? `01JMOCKDICT${o.id.slice(-2).toUpperCase()}`, created_at: created, updated_at: created,
      client: o.client ?? "mac", client_version: "0.1.0", mode: o.mode ?? "dictate", target: o.target ?? null,
      app: o.app === undefined ? { id: null, name: null } : o.app, status: "ok", language: o.language ?? "en", audio_sec: o.audio_sec ?? 4,
      audio_available: o.audio_available ?? true, model: o.model === undefined ? "large-v3-turbo" : o.model, worker_label: "This Mac",
      text: { spoken: o.spoken ?? null, translated: o.translated ?? null, cleaned: o.cleaned ?? null, copy: null, delivered: o.delivered ?? "spoken", truncated: false,
        ...(o.mode === "edit" ? { original: o.original ?? null, edited: o.edited ?? null } : {}) },
      steps, attempts: 1, device: o.device ?? null,
    };
  };
  return [
    D({ id: "smp-d1", mins: 4, device: STUDIO_KEY, app: { id: "com.apple.mail", name: "Mail" }, audio_sec: 6.2,
      spoken: "um hi Sara thanks for the notes I'll send the revised budget by Thursday", cleaned: "Hi Sara, thanks for the notes. I'll send the revised budget by Thursday.", delivered: "cleaned",
      steps: { preview: { status: "shown", model: "large-v3-turbo", language: "en", first_text_sec: 1.3, runs: 14, busy_skips: 0, sec: 6.2 }, transcribe: { status: "ok", sec: 1.1, model: "turbo" }, cleanup: { status: "ok", style: "light", sec: 2.4 }, paste: { status: "pasted", via: "cmd-v" } } }),
    D({ id: "smp-d2", mins: 11, device: STUDIO_KEY, app: { id: "com.tinyspeck.slackmacgap", name: "Slack" }, audio_sec: 4.8,
      spoken: "can we move the stand-up to ten thirty tomorrow, the client call runs over",
      steps: { preview: { status: "paused", model: "large-v3-turbo", language: "en", first_text_sec: 1.1, runs: 4, busy_skips: 3, sec: 4.8 }, transcribe: { status: "ok", sec: 0.9, model: "turbo" }, cleanup: { status: "client-timeout", style: "light", sec: 15 }, paste: { status: "pasted", via: "cmd-v" } } }),
    D({ id: "smp-d3", mins: 26, mode: "translate", target: "en", app: { id: "com.apple.Notes", name: "Notes" }, language: "ar", audio_sec: 5.5, model: "large-v3",
      spoken: "ذكّرني أتصل بالبنك بخصوص التحويل يوم الأحد", translated: "Remind me to call the bank about the transfer on Sunday.", delivered: "translated",
      steps: { preview: { status: "unavailable", reason: "vram", model: "large-v3", language: null, runs: 0, busy_skips: 0 }, transcribe: { status: "ok", sec: 1.6, model: "large-v3" }, translate: { status: "ok", path: "text_model", sec: 1.2 }, paste: { status: "copied", via: "clipboard", error: "Accessibility is off" } } }),
    D({ id: "smp-d4", mins: 48, app: { id: "com.apple.Safari", name: "Safari" }, language: null, audio_sec: 9.1, model: null, delivered: "none",
      steps: { transcribe: { status: "failed", code: "worker_offline", error: "the worker was offline" } } }),
    D({ id: "smp-d5", mins: 95, client: "linux", app: null, audio_sec: 3.2, spoken: "docker compose logs app follow",
      steps: { transcribe: { status: "ok", sec: 0.7, model: "turbo" }, cleanup: { status: "refused", style: "light", reason: "guard:length" }, paste: { status: "pasted", via: "typed" } } }),
    D({ id: "smp-d6", mins: 60 * 19 + 12, mode: "translate", target: "ar", app: { id: "com.apple.MobileSMS", name: "Messages" }, audio_sec: 3.9,
      spoken: "I'll be ten minutes late, start without me", translated: "سأتأخر عشر دقائق، ابدؤوا بدوني", delivered: "translated",
      steps: { transcribe: { status: "ok", sec: 0.8, model: "turbo" }, translate: { status: "ok", sec: 1.9 }, paste: { status: "pasted", via: "cmd-v" } } }),
    D({ id: "smp-d7", mins: 60 * 21 + 40, app: { id: "com.1password.1password", name: "1Password" }, audio_sec: 2.6,
      spoken: "Shared vault for the studio team", cleaned: "Shared vault for the studio team.", delivered: "none",
      steps: { transcribe: { status: "ok", sec: 0.6, model: "turbo" }, cleanup: { status: "ok", style: "light", sec: 1.8 }, paste: { status: "failed", error: "secure input field" } } }),
    D({ id: "smp-d8", mins: 60 * 24 * 9, app: { id: "com.apple.Notes", name: "Notes" }, audio_sec: 7.4, audio_available: false,
      spoken: "groceries oat milk eggs coffee beans and the good bread", cleaned: "Groceries: oat milk, eggs, coffee beans and the good bread.", delivered: "cleaned",
      steps: { transcribe: { status: "ok", sec: 1.2, model: "turbo" }, cleanup: { status: "ok", style: "light", sec: 2.1 }, paste: { status: "pasted", via: "cmd-v" } } }),
    // #73: takes cleaned with Per app — the tone the server resolved is on the clean-up / translate step
    D({ id: "smp-t1", mins: 2, device: STUDIO_KEY, app: { id: "com.apple.mail", name: "Mail" }, audio_sec: 5.1,
      spoken: "please find the updated contract attached let me know if anything needs changing", cleaned: "Please find the updated contract attached. Let me know if anything needs changing.", delivered: "cleaned",
      steps: { transcribe: { status: "ok", sec: 1.0, model: "turbo" }, cleanup: { status: "ok", style: "formal", sec: 2.4, model: "sample-7b-instruct", auto: true, tone: { source: "category", match: "email" } }, paste: { status: "pasted", via: "cmd-v" } } }),
    D({ id: "smp-t2", mins: 7, app: { id: "com.google.Chrome", name: "Google Chrome", site: "slack" } as Dict["app"], audio_sec: 2.9,
      spoken: "yeah sounds good see you at ten", cleaned: "yeah sounds good, see you at 10", delivered: "cleaned",
      steps: { transcribe: { status: "ok", sec: 0.6, model: "turbo" }, cleanup: { status: "ok", style: "casual", sec: 1.9, model: "sample-7b-instruct", auto: true, tone: { source: "site", match: "site:slack" } }, paste: { status: "pasted", via: "cmd-v" } } }),
    D({ id: "smp-t3", mins: 15, app: { id: "com.apple.Terminal", name: "Terminal" }, audio_sec: 2.2,
      spoken: "um git git status", cleaned: "git status", delivered: "cleaned",
      steps: { transcribe: { status: "ok", sec: 0.5, model: "turbo" }, cleanup: { status: "ok", style: "plain", sec: 0.01, model: null, auto: true, tone: { source: "category", match: "code" } }, paste: { status: "pasted", via: "cmd-v" } } }),
    D({ id: "smp-t4", mins: 33, mode: "translate", target: "en", app: { id: "com.apple.Notes", name: "Notes" }, language: "ar", audio_sec: 3.4,
      spoken: "اشتري حليب وخبز", translated: "Buy milk and bread.", delivered: "translated",
      steps: { transcribe: { status: "ok", sec: 0.9, model: "turbo" }, translate: { status: "ok", path: "text_model", sec: 1.2, style: "standard", tone: { source: "rule", match: "com.apple.Notes" } }, paste: { status: "pasted", via: "cmd-v" } } }),
    D({ id: "smp-t5", mins: 41, app: { id: "com.1password.1password", name: "1Password" }, audio_sec: 1.8,
      spoken: "studio wifi notes",  delivered: "spoken",
      steps: { transcribe: { status: "ok", sec: 0.4, model: "turbo" }, cleanup: { status: "skipped", style: "off", reason: "tone:off", auto: true, tone: { source: "rule", match: "com.1password.1password" } }, paste: { status: "pasted", via: "cmd-v" } } }),
    // #74: edit-by-voice takes ([sample]) — replaced, copied (terminal), guard, not an edit, no text model, Arabic
    D({ id: "smp-e1", mins: 1, device: STUDIO_KEY, mode: "edit", app: { id: "com.apple.mail", name: "Mail" }, audio_sec: 1.6, delivered: "edited",
      spoken: "make it formal", original: "hey can u send me the file by tmrw thx", edited: "Could you please send me the file by tomorrow? Thank you.",
      steps: { transcribe: { status: "ok", sec: 0.6, model: "turbo" }, edit: { status: "ok", op: "formal", model: "sample-7b-instruct", engine: "local", sec: 2.1 }, paste: { status: "pasted", via: "cmd-v" } } }),
    D({ id: "smp-e2", mins: 9, mode: "edit", app: { id: "com.apple.Terminal", name: "Terminal" }, audio_sec: 1.2, delivered: "edited",
      spoken: "shorter", original: "this commit fixes the bug where the dictation page did not show the clear button styles", edited: "Fix unstyled Clear button on the Dictation page",
      steps: { transcribe: { status: "ok", sec: 0.5, model: "turbo" }, edit: { status: "ok", op: "shorter", model: "sample-7b-instruct", engine: "local", sec: 1.4 }, paste: { status: "copied", via: "clipboard", reason: "terminal", error: "Terminal is copy-only" } } }),
    D({ id: "smp-e3", mins: 18, mode: "edit", app: { id: "com.tinyspeck.slackmacgap", name: "Slack" }, audio_sec: 1.1,
      spoken: "make it shorter", original: "ok thanks",
      steps: { transcribe: { status: "ok", sec: 0.4, model: "turbo" }, edit: { status: "refused", op: "shorter", reason: "guard:length", model: "sample-7b-instruct", sec: 1.2 } } }),
    D({ id: "smp-e4", mins: 37, mode: "edit", app: { id: "com.apple.Notes", name: "Notes" }, audio_sec: 2.0,
      spoken: "what time is it in Tokyo", original: "Flight lands 06:40 local",
      steps: { transcribe: { status: "ok", sec: 0.7, model: "turbo" }, edit: { status: "refused", code: "not_an_edit", error: "That isn't an edit — try 'make it shorter'" } } }),
    D({ id: "smp-e5", mins: 64, mode: "edit", app: { id: "com.apple.mail", name: "Mail" }, audio_sec: 1.4,
      spoken: "fix the grammar", original: "their going to the meeting tomorow",
      steps: { transcribe: { status: "ok", sec: 0.5, model: "turbo" }, edit: { status: "failed", code: "no_text_model", error: "no local text model" } } }),
    D({ id: "smp-e6", mins: 80, mode: "edit", app: { id: "net.whatsapp.WhatsApp", name: "WhatsApp" }, audio_sec: 1.9, delivered: "edited", language: "en",
      spoken: "translate to Arabic", original: "See you at the station at six", edited: "نشوفك في المحطة الساعة ستة",
      steps: { transcribe: { status: "ok", sec: 0.6, model: "turbo" }, edit: { status: "ok", op: "translate", target: "ar", model: "sample-7b-instruct", engine: "local", sec: 1.8 }, paste: { status: "pasted", via: "cmd-v" } } }),
    D({ id: "smp-t6", mins: 52, app: { id: "com.apple.iWork.Pages", name: "Pages" }, audio_sec: 4.0,
      spoken: "chapter two starts on the train", cleaned: "Chapter two starts on the train.", delivered: "cleaned",
      steps: { transcribe: { status: "ok", sec: 0.8, model: "turbo" }, cleanup: { status: "ok", style: "light", sec: 1.6, model: "sample-7b-instruct", auto: true, tone: { source: "default", match: null } }, paste: { status: "pasted", via: "cmd-v" } } }),
    ...seedAssistantTakes(now),
  ];
}

/** #75: the review's seven [sample] assistant entries (design/whisper-ui/tools/p75-sample.cjs). */
function seedAssistantTakes(now = Date.now()): Dict[] {
  const at = (m: number) => iso(now - m * 60_000);
  const sync = "01JMOCKJOBWEEKLY";
  const A = (o: { id: string; mins: number; command: string; answer?: string | null; app?: Dict["app"]; language?: string; audio_sec?: number; links?: Dict["links"]; a: Record<string, any> }): Dict => {
    const created = at(o.mins);
    return {
      id: o.id, job_id: `01JMOCKASK${o.id.slice(-2).toUpperCase()}`, created_at: created, updated_at: created, client: "mac", client_version: "0.1.0",
      mode: "assistant", target: null, app: o.app ?? { id: null, name: null }, status: "ok", language: o.language ?? "en", audio_sec: o.audio_sec ?? 2,
      audio_available: true, model: "large-v3-turbo", worker_label: "This Mac",
      text: { spoken: o.command, command: o.command, answer: o.answer ?? null, translated: null, cleaned: null, copy: null, delivered: o.answer ? "answered" : "none", truncated: false },
      steps: { transcribe: { at: created, status: "ok", sec: 0.6, model: "turbo" }, assistant: { at: created, source: "pattern", model: "sample-7b-instruct", engine: "local", ...o.a } },
      attempts: 1, links: o.links ?? [],
    };
  };
  return [
    A({ id: "smp-a1", mins: 3, app: { id: "com.apple.mail", name: "Mail" }, audio_sec: 1.8, command: "summarise my last recording",
      answer: "Weekly sync: the launch moves to 24 Nov; Sara owns the pricing page.\n• Launch date moved from 17 to 24 Nov (QA needs one more week).\n• Sara updates the pricing page by Thursday.\n• Open question: do we keep the free tier for existing teams?",
      links: [{ path: `/#/job/${sync}`, label: "Weekly sync" }],
      a: { status: "ok", intent: "summarise", args_public: { target: "last", length: "short", lang: "en" }, target_job_id: sync, sec: 6.8, client: ["copied"], understood: "Summarise “Weekly sync” (10 Nov, 42 min)" } }),
    A({ id: "smp-a2", mins: 10, app: { id: "com.tinyspeck.slackmacgap", name: "Slack" }, audio_sec: 2.6, command: "what did we say about the budget last week",
      answer: "You agreed to cap the Q1 tools budget at 4 000 and to review it again in January [1]. Ahmed asked for the hosting costs to be split per team [2].",
      links: [{ path: `/#/job/${sync}?t=812`, label: "Weekly sync · 13:32" }, { path: "/#/job/01JMOCKJOBBUDGET?t=95", label: "Budget review · 01:35" }],
      a: { status: "ok", intent: "ask", args_public: { scope: "recordings", since: "last_week", lang: "en" }, sec: 4.1, client: ["dismissed"], model: "sample-cloud-model", engine: "cloud", cloud: true, understood: "Search your recordings from last week for “the budget”" } }),
    A({ id: "smp-a3", mins: 28, audio_sec: 2.2, command: "generate the documents for the weekly sync", links: [{ path: `/#/job/${sync}`, label: "Weekly sync" }],
      a: { status: "declined", intent: "documents", args_public: { target: "named" }, target_job_id: sync, sec: 0.4, client: ["declined"], model: null, understood: "Generate documents for “Weekly sync” with Claude · Anthropic (cloud, paid)" } }),
    A({ id: "smp-a4", mins: 63, language: "ar", app: { id: "com.apple.Notes", name: "Notes" }, command: "لخّص اجتماع أمس",
      answer: "اجتماع التخطيط: تأجيل الإطلاق أسبوعاً واحداً.\n• نُقل موعد الإطلاق إلى ٢٤ نوفمبر.\n• سارة تحدّث صفحة الأسعار قبل الخميس.",
      links: [{ path: "/#/job/01JMOCKJOBPLAN", label: "تخطيط الإطلاق" }],
      a: { status: "ok", intent: "summarise", args_public: { target: "date", length: "short", lang: "ar" }, target_job_id: "01JMOCKJOBPLAN", sec: 7.9, client: ["copied"], understood: "لخّص «تخطيط الإطلاق» (٩ نوفمبر، ٢٨ دقيقة)" } }),
    A({ id: "smp-a5", mins: 60 * 3, audio_sec: 1.5, command: "what's the weather tomorrow",
      a: { status: "refused", intent: "none", code: "unsupported", source: "model", sec: 0.9, client: ["dismissed"], understood: "Not something I can do" } }),
    A({ id: "smp-a6", mins: 60 * 5, audio_sec: 1.9, command: "summarise the design review",
      a: { status: "failed", intent: "summarise", code: "no_choice", args_public: { target: "named" }, sec: 0.5, client: ["dismissed"], model: null, understood: "Summarise “design review” — 3 recordings match" } }),
    A({ id: "smp-a7", mins: 60 * 20, audio_sec: 1.2, command: "open my last recording", answer: "Opening “Weekly sync”.", links: [{ path: `/#/job/${sync}`, label: "Weekly sync" }],
      a: { status: "ok", intent: "open", args_public: { what: "last_recording" }, target_job_id: sync, model: null, engine: null, sec: 0.1, client: ["opened"], understood: "Open “Weekly sync”" } }),
  ];
}
const dictErr = (res: ServerResponse, status: number, code: string, error: string) => (send(res, status, { error, detail: error, code }), true);

async function dictationRoutes(req: IncomingMessage, res: ServerResponse, url: URL, M: string): Promise<boolean> {
  res.setHeader("Cache-Control", "no-store");
  if (S.dictMode === "error") return dictErr(res, 500, "error", "the database is locked");
  if (S.dictMode === "slow") await new Promise((r) => setTimeout(r, 2000));
  const path = url.pathname;
  if (path === "/api/dictations" && M === "GET") {
    const p = url.searchParams;
    const q = (p.get("q") ?? "").toLowerCase();
    const limit = Math.max(1, Math.min(100, Number(p.get("limit") ?? 50) || 50));
    const off = Number(p.get("cursor") ?? 0) || 0;
    const all = S.dictations.map(dictOut).filter((d) =>
      (!q || [d.text.spoken, d.text.translated, d.text.cleaned, d.text.original, d.text.edited, d.text.command, d.text.answer, d.app?.name, d.app?.site].some((x) => x?.toLowerCase().includes(q))) &&
      (!p.get("status") || d.status === p.get("status")) && (!p.get("client") || d.client === p.get("client")) &&
      (!p.get("mode") || d.mode === p.get("mode")) && (!p.get("since") || d.created_at >= p.get("since")!));
    all.sort((a, b) => b.created_at.localeCompare(a.created_at));
    return send(res, 200, { items: all.slice(off, off + limit), next_cursor: off + limit < all.length ? String(off + limit) : null, keep_history: S.settings.dictation_history !== false, total: S.dictations.length }), true;
  }
  if (path === "/api/dictations/clear" && M === "POST") {
    const b = await readJson(req);
    if (b.confirm !== true) return dictErr(res, 400, "confirm_required", "send {\"confirm\": true}");
    if (S.dictations.some((d) => dictStatus(d) === "running")) return dictErr(res, 409, "running", "a dictation is running");
    const n = S.dictations.length;
    S.dictations = [];
    bumpDictations();
    return send(res, 200, { deleted: n }), true;
  }
  // #75: the console's answer to a confirm / choose (contract: /api/dictations/{id}/ask/confirm)
  const cf = path.match(/^\/api\/dictations\/([^/]+)\/ask\/confirm$/);
  if (cf && M === "POST") return assistantTaskRoutes(req, res, "/confirm", M);
  const m = path.match(/^\/api\/dictations\/([^/]+)(?:\/(retranscribe|cleanup|edit|ask))?$/);
  const d = m ? S.dictations.find((x) => x.id === decodeURIComponent(m[1])) : undefined;
  if (!m || !d) return dictErr(res, 404, "not_found", "dictation not found");
  if (!m[2] && M === "GET") return send(res, 200, dictOut(d)), true;
  if (!m[2] && M === "DELETE") {
    if (dictStatus(d) === "running") return dictErr(res, 409, "running", "it is running");
    S.dictations = S.dictations.filter((x) => x !== d);
    bumpDictations();
    return send(res, 204), true;
  }
  if (m[2] === "retranscribe" && M === "POST") {
    const b = await readJson(req);
    if (dictStatus(d) === "running") return dictErr(res, 409, "running", "it is running");
    if (!d.audio_available) return dictErr(res, 409, "audio_gone", "the audio was deleted by retention");
    if (b.cleanup && d.mode === "edit") return dictErr(res, 409, "mode_unsupported", "an edit entry has nothing to clean up");
    const model = typeof b.model === "string" ? b.model : "large-v3";
    if (!["turbo", "large-v3", "parakeet-v2", "turbo-ar"].includes(model)) return dictErr(res, 422, "bad_model", "unknown model");
    if (model === "parakeet-v2" && d.language !== "en") return dictErr(res, 409, "english_only", "Parakeet v2 is English only");
    if (model === "large-v3" && S.lv3 !== "installed") return dictErr(res, 409, "model_not_installed", "Large-v3 isn't downloaded");
    d.steps.retranscribe = { status: "running", at: iso(Date.now()), model, job_id: ulid() };
    d.updated_at = iso(Date.now());
    bumpDictations();
    setTimeout(() => {
      const spoken = d.text.spoken ?? "Sample text from the re-transcription.";
      d.text = { ...d.text, spoken: spoken.charAt(0).toUpperCase() + spoken.slice(1).replace(/[.]?$/, "."), cleaned: b.cleanup ? d.text.cleaned : null };
      if (!b.cleanup) delete d.steps.cleanup;
      d.steps.transcribe = { status: "ok", at: iso(Date.now()), sec: 2.3, model };
      d.steps.retranscribe = { status: "ok", at: iso(Date.now()), model };
      d.model = model;
      d.language = d.language ?? "en";
      d.updated_at = iso(Date.now());
      bumpDictations();
    }, 3000);
    return send(res, 202, dictOut(d)), true;
  }
  // #74: Re-run edit — on the stored original, nothing is pasted (a sample rewrite after a short wait)
  if (m[2] === "edit" && M === "POST") {
    const b = await readJson(req);
    if (d.mode !== "edit") return dictErr(res, 409, "mode_unsupported", "only an edit entry can be re-run");
    if (dictStatus(d) === "running") return dictErr(res, 409, "running", "it is running");
    if (!d.text.original) return dictErr(res, 409, "original_gone", "the original text was not stored");
    const instruction = typeof b.instruction === "string" ? b.instruction.trim().replace(/\s+/g, " ") : (d.steps.edit?.instruction ?? d.text.spoken ?? "");
    if (!instruction) return dictErr(res, 422, "instruction_required", "this edit has no instruction to run");
    if (/^(what|when|who|why|how|open|run)\b/i.test(instruction)) return dictErr(res, 422, "not_an_edit", "That isn't an edit — try 'make it shorter'");
    await new Promise((r) => setTimeout(r, 1200));
    const op = /formal/i.test(instruction) ? "formal" : /short/i.test(instruction) ? "shorter" : /grammar/i.test(instruction) ? "grammar" : "free";
    const src = d.text.original;
    d.text.edited = op === "shorter" ? src.split(/\s+/).slice(0, 6).join(" ") : src.charAt(0).toUpperCase() + src.slice(1).replace(/[.]?$/, ".");
    d.steps.edit = { status: "ok", at: iso(Date.now()), op, model: "sample-7b-instruct", engine: "local", sec: 1.2, ...(instruction !== d.text.spoken ? { instruction } : {}) };
    d.updated_at = iso(Date.now());
    bumpDictations();
    return send(res, 200, dictOut(d)), true;
  }
  // #75: Ask again — reruns the question here (nothing is pasted). Documents ask first (a confirm token).
  if (m[2] === "ask" && M === "POST") {
    const b = await readJson(req);
    if (d.mode !== "assistant") return dictErr(res, 409, "mode_unsupported", "only an assistant entry can be asked again");
    if (dictStatus(d) === "running") return dictErr(res, 409, "running", "it is running");
    if (!S.assistant.enabled) return dictErr(res, 409, "assistant_off", "the assistant is off");
    const text = typeof b.text === "string" ? b.text.trim().replace(/\s+/g, " ") : d.text.command ?? "";
    if (!text) return dictErr(res, 422, "text_required", "say or type a question");
    if (text.length > 500) return dictErr(res, 413, "text_too_long", "500 characters at most");
    d.text.command = text;
    d.text.spoken = text;
    const reply = askMock(d, text);
    return send(res, reply.status === "running" ? 202 : 200, reply), true;
  }
  if (m[2] === "cleanup" && M === "POST") {
    const b = await readJson(req);
    if (d.mode === "edit" || d.mode === "assistant") return dictErr(res, 409, "mode_unsupported", "this entry has nothing to clean up");
    const src = d.text.translated ?? d.text.spoken;
    if (!src) return dictErr(res, 409, "no_text", "the entry has no text");
    if (dictStatus(d) === "running") return dictErr(res, 409, "running", "it is running");
    const style = typeof b.style === "string" ? b.style : "light";
    d.text.cleaned = src.charAt(0).toUpperCase() + src.slice(1).replace(/[.]?$/, ".");
    d.steps.cleanup = { status: "ok", at: iso(Date.now()), style, sec: 1.4, model: "qwen3-4b" };
    d.updated_at = iso(Date.now());
    bumpDictations();
    return send(res, 200, dictOut(d)), true;
  }
  return dictErr(res, 422, "bad_request", "unsupported request");
}

// ------------------------------------------------------------------ #73 tone per app ([sample] rules and apps)
type ToneV = "light" | "standard" | "formal" | "casual" | "plain" | "off" | "default";
const TONE_VALUES: ToneV[] = ["light", "standard", "formal", "casual", "plain", "off", "default"];
const TONE_SITES: Record<string, [string, string]> = { gmail: ["Gmail", "email"], outlook: ["Outlook", "email"], slack: ["Slack", "chat"], whatsapp: ["WhatsApp", "chat"], teams: ["Teams", "chat"], discord: ["Discord", "chat"] };
const TONE_APPS: { id: string; name: string; category: string; platform: "mac" | "linux"; prefix: boolean }[] = [
  ...([["com.apple.mail", "Mail"], ["com.microsoft.Outlook", "Outlook"], ["com.readdle.smartemail-Mac", "Spark"], ["org.mozilla.thunderbird", "Thunderbird"]] as const).map(([id, name]) => ({ id, name, category: "email", platform: "mac" as const, prefix: false })),
  ...([["org.mozilla.thunderbird", "Thunderbird"], ["org.kde.kmail2", "KMail"]] as const).map(([id, name]) => ({ id, name, category: "email", platform: "linux" as const, prefix: false })),
  ...([["com.tinyspeck.slackmacgap", "Slack"], ["com.apple.MobileSMS", "Messages"], ["net.whatsapp.WhatsApp", "WhatsApp"], ["com.microsoft.teams2", "Teams"], ["ru.keepcoder.Telegram", "Telegram"], ["com.hnc.Discord", "Discord"], ["org.whispersystems.signal-desktop", "Signal"]] as const).map(([id, name]) => ({ id, name, category: "chat", platform: "mac" as const, prefix: false })),
  ...([["slack", "Slack"], ["org.telegram.desktop", "Telegram"]] as const).map(([id, name]) => ({ id, name, category: "chat", platform: "linux" as const, prefix: false })),
  ...([["com.apple.dt.Xcode", "Xcode"], ["com.microsoft.VSCode", "VS Code"], ["com.todesktop.230313mzl4w4u92", "Cursor"], ["dev.zed.Zed", "Zed"], ["com.sublimetext.4", "Sublime Text"], ["com.apple.Terminal", "Terminal"], ["com.googlecode.iterm2", "iTerm2"], ["dev.warp.Warp-Stable", "Warp"], ["com.mitchellh.ghostty", "Ghostty"], ["net.kovidgoyal.kitty", "kitty"], ["org.alacritty", "Alacritty"]] as const).map(([id, name]) => ({ id, name, category: "code", platform: "mac" as const, prefix: false })),
  { id: "com.jetbrains.", name: "JetBrains IDEs", category: "code", platform: "mac", prefix: true },
  ...([["code", "VS Code"], ["org.kde.konsole", "Konsole"]] as const).map(([id, name]) => ({ id, name, category: "code", platform: "linux" as const, prefix: false })),
  ...([["com.apple.Safari", "Safari"], ["com.google.Chrome", "Chrome"], ["org.mozilla.firefox", "Firefox"], ["company.thebrowser.Browser", "Arc"], ["com.microsoft.edgemac", "Edge"], ["com.brave.Browser", "Brave"]] as const).map(([id, name]) => ({ id, name, category: "browser", platform: "mac" as const, prefix: false })),
  ...([["firefox", "Firefox"], ["google-chrome", "Chrome"]] as const).map(([id, name]) => ({ id, name, category: "browser", platform: "linux" as const, prefix: false })),
];
function seedTones(fresh = false) {
  return {
    default: "light" as ToneV,
    categories: { email: "formal", chat: "casual", code: "plain", browser: "default" } as Record<string, ToneV>,
    rules: fresh ? [] : [
      { match: "com.apple.Notes", name: "Notes", tone: "standard" as ToneV },
      { match: "com.1password.1password", name: "1Password", tone: "off" as ToneV },
      { match: "site:whatsapp", name: null, tone: "light" as ToneV },
    ],
  };
}
let tonesVer = 0;
function toneSeen() {
  if (S.tonesMode === "norecent") return [];
  const since = new Date(Date.now() - 90 * 864e5).toISOString();
  const by = new Map<string, { app_id: string | null; name: string | null; site: string | null; count: number; last_at: string }>();
  for (const d of S.dictations) {
    if (d.created_at < since || (!d.app?.id && !d.app?.site)) continue;
    const k = `${d.app.id}|${d.app.site ?? ""}`;
    const cur = by.get(k) ?? { app_id: d.app.id, name: d.app.name, site: d.app.site ?? null, count: 0, last_at: d.created_at };
    cur.count++;
    if (d.created_at > cur.last_at) cur.last_at = d.created_at;
    by.set(k, cur);
  }
  return [...by.values()].sort((a, b) => b.last_at.localeCompare(a.last_at)).slice(0, 50);
}
const toneView = () => ({
  settings: S.tones,
  builtin: { apps: TONE_APPS, sites: Object.entries(TONE_SITES).map(([key, [name, category]]) => ({ key, name, category })) },
  seen: toneSeen(),
});
function toneResolve(appId: string | null, site: string | null): [string, { source: string; match: string | null }] {
  const t = S.tones;
  const pick = (v: ToneV) => (v === "default" ? t.default : v);
  const rules = new Map(t.rules.map((r) => [r.match.toLowerCase(), r]));
  const known = site && TONE_SITES[site] ? site : null;
  if (known && rules.get(`site:${known}`)) return [pick(rules.get(`site:${known}`)!.tone), { source: "rule", match: rules.get(`site:${known}`)!.match }];
  if (appId && rules.get(appId.trim().toLowerCase())) return [pick(rules.get(appId.trim().toLowerCase())!.tone), { source: "rule", match: rules.get(appId.trim().toLowerCase())!.match }];
  if (known) return [pick(t.categories[TONE_SITES[known][1]]), { source: "site", match: `site:${known}` }];
  const key = appId?.trim().toLowerCase();
  const app = key ? TONE_APPS.find((a) => !a.prefix && a.id.toLowerCase() === key) ?? TONE_APPS.find((a) => a.prefix && key.startsWith(a.id.toLowerCase())) : undefined;
  if (app) return [pick(t.categories[app.category]), { source: "category", match: app.category }];
  return [t.default, { source: "default", match: null }];
}
function toneValidate(b: any): string | null {
  if (!b || typeof b !== "object" || Array.isArray(b)) return "the body must be a JSON object";
  const extra = Object.keys(b).filter((k) => !["default", "categories", "rules"].includes(k));
  if (extra.length) return `unknown field: ${extra[0]}`;
  if (!TONE_VALUES.includes(b.default) || b.default === "off" || b.default === "default") return 'default must be one of light, standard, formal, casual, plain ("off" is for a rule)';
  for (const [k, v] of Object.entries(b.categories ?? {})) {
    if (!["email", "chat", "code", "browser"].includes(k)) return "categories must be an object with only: email, chat, code, browser";
    if (!TONE_VALUES.includes(v as ToneV)) return `categories.${k}: not a tone`;
  }
  if (!Array.isArray(b.rules)) return "rules must be a list";
  if (b.rules.length > 200) return "at most 200 rules";
  const seen = new Set<string>();
  for (const [i, r] of (b.rules as any[]).entries()) {
    if (typeof r?.match !== "string" || !r.match.trim() || r.match.trim().length > 200) return `rules[${i}].match: an app id or site:<key>, at most 200 characters`;
    const m = r.match.trim().toLowerCase();
    if (m.startsWith("site:") && !TONE_SITES[m.slice(5).trim()]) return `rules[${i}].match: unknown site (one of ${Object.keys(TONE_SITES).join(", ")})`;
    if (seen.has(m)) return `rules[${i}].match: duplicate`;
    seen.add(m);
    if (!TONE_VALUES.includes(r.tone)) return `rules[${i}].tone: not a tone`;
  }
  return null;
}
async function toneRoutes(req: IncomingMessage, res: ServerResponse, url: URL, M: string): Promise<boolean> {
  res.setHeader("Cache-Control", "no-store");
  if (S.tonesMode === "error") return send(res, 502, { error: "the app didn't answer (502)", detail: "the app didn't answer (502)", code: "bad_gateway" }), true;
  if (S.tonesMode === "slow") await new Promise((r) => setTimeout(r, 2000));
  if (url.pathname === "/api/dictation/tones/resolve" && M === "POST") {
    const b = await readJson(req);
    if (b.site != null && !TONE_SITES[b.site]) return send(res, 422, { error: "bad site", detail: `site must be one of: ${Object.keys(TONE_SITES).join(", ")}`, code: "bad_request" }), true;
    const [style, tone] = toneResolve(typeof b.app_id === "string" ? b.app_id : null, b.site ?? null);
    return send(res, 200, { style, tone }), true;
  }
  if (url.pathname !== "/api/dictation/tones") return false;
  if (M === "GET") return send(res, 200, toneView()), true;
  if (M === "PUT") {
    const b = await readJson(req);
    const bad = toneValidate(b);
    if (bad) return send(res, 422, { error: bad, detail: bad, code: "bad_request" }), true;
    S.tones = {
      default: b.default,
      categories: { email: "formal", chat: "casual", code: "plain", browser: "default", ...(b.categories ?? {}) },
      rules: (b.rules as any[]).map((r) => ({ match: r.match.trim().toLowerCase().startsWith("site:") ? `site:${r.match.trim().slice(5).trim().toLowerCase()}` : r.match.trim(), name: typeof r.name === "string" && r.name.trim() ? r.name.trim() : null, tone: r.tone })),
    };
    emit("change", { topic: "settings", v: ++tonesVer + 10_000 });
    return send(res, 200, toneView()), true;
  }
  return send(res, 405, { error: "method not allowed" }), true;
}

// ------------------------------------------------------------------ P4 Speakers (#78; docs/API-CONTRACT.md "Speakers")
// [sample] people and speakers only — invented names, no voices (a voiceprint is never sent anyway).
// `?engine=1` on /__mock/reset pretends a speaker engine is installed; by default POST …/speakers/run answers
// 409 no_engine, as the real app does until the engine lands.
interface MSpk { key: string; lane: "mono" | "you" | "others"; ordinal: number; label: string | null; person_id: string | null;
  match: "auto" | "manual" | null; match_score: number | null; can_enrol: boolean; suggestion: { name: string; quote: string } | null }
interface MPerson { id: string; name: string; is_me: boolean; recognise: boolean; recognise_ha: boolean; consent_at: string | null;
  voiceprints: { id: string; seconds: number; source: "job" | "sample"; job_id: string | null; created_at: string }[] }
const spkState = { engine: false, people: [] as MPerson[], v: 0 };
const NO_SPK = { status: "none" as string, error: null as string | null, model: null as string | null, at: null as string | null, count: null as number | null, hint: null };

function spkName(j: Job, s: MSpk): string {
  const p = s.person_id ? spkState.people.find((x) => x.id === s.person_id) : null;
  return s.label ?? p?.name ?? (s.key === "you" ? "You" : `Speaker ${s.ordinal}`);
}
function spkList(j: Job) {
  return (j._spk ?? []).map((s) => {
    const lines = j.segments.filter((x) => x.speaker_key === s.key);
    const p = s.person_id ? spkState.people.find((x) => x.id === s.person_id) ?? null : null;
    return { ...s, person_id: undefined, name: spkName(j, s), person: p ? { id: p.id, name: p.name, is_me: p.is_me } : null,
      remembered: !!p?.voiceprints.some((v) => v.job_id === j.id),
      // the mock's `can_enrol` stands for "has a fingerprint" (no talk-time minimum here)
      enrol_block: s.can_enrol ? null : j.audio_available ? "no_fingerprint" : "audio_gone",
      talk_sec: +lines.reduce((a, x) => a + (x.end - x.start), 0).toFixed(1), segments: lines.length };
  }).filter((s) => s.segments > 0 || s.key === "you");
}
/** The segments as the API sends them: a diarized line carries its display name. */
function spkSegs(j: Job, segs: Seg[]): Seg[] {
  const byKey = new Map((j._spk ?? []).map((s) => [s.key, s]));
  return segs.map((x) => (x.speaker_key && byKey.has(x.speaker_key) ? { ...x, speaker_name: spkName(j, byKey.get(x.speaker_key)!), speaker_manual: !!x.speaker_manual } : x));
}
function renumber(j: Job) {
  const order: string[] = [];
  for (const x of j.segments) if (x.speaker_key && x.speaker_key !== "you" && !order.includes(x.speaker_key)) order.push(x.speaker_key);
  for (const s of j._spk ?? []) s.ordinal = s.key === "you" ? 0 : order.indexOf(s.key) + 1;
  j._spk = (j._spk ?? []).filter((s) => s.key === "you" || order.includes(s.key)).sort((a, b) => a.ordinal - b.ordinal);
  j.speakers.count = j._spk.length;
}
/** Diarize a seeded job by a repeating pattern of keys ([sample]). */
function diarize(j: Job, pattern: string[], spk: Partial<MSpk>[]) {
  j.segments = j.segments.map((x, i) => ({ ...x, speaker_key: j.channels === 2 && x.speaker === "you" ? "you" : pattern[i % pattern.length] }));
  j._spk = spk.map((s, i) => ({ key: `s${i + 1}`, lane: j.channels === 2 ? "others" : "mono", ordinal: i + 1, label: null, person_id: null, match: null, match_score: null, can_enrol: true, suggestion: null, ...s }) as MSpk);
  j.speakers = { ...NO_SPK, status: "done", model: "sample-engine", at: j.finished_at, count: 0 };
  renumber(j);
}
function seedSpeakers() {
  const at = iso(Date.now() - 7 * 86400_000);
  spkState.people = [
    { id: "p-you", name: "You", is_me: true, recognise: true, recognise_ha: true, consent_at: at, voiceprints: [{ id: "v-you", seconds: 127, source: "job", job_id: "01JMOCKCONV", created_at: at }] },
    { id: "p-sara", name: "Sara", is_me: false, recognise: true, recognise_ha: true, consent_at: at, voiceprints: [{ id: "v-sara", seconds: 142, source: "job", job_id: "01JMOCKCONV", created_at: at }] },
    { id: "p-omar", name: "Omar", is_me: false, recognise: true, recognise_ha: false, consent_at: at, voiceprints: [{ id: "v-omar", seconds: 58, source: "job", job_id: "01JMOCKCALL", created_at: at }] },
    { id: "p-lina", name: "Lina", is_me: false, recognise: false, recognise_ha: false, consent_at: null, voiceprints: [] },
  ];
  for (const j of S.jobs) j.speakers ??= { ...NO_SPK };
  const conv = S.jobs.find((x) => x.id === "01JMOCKCONV");
  if (conv) diarize(conv, ["s1", "s1", "s2", "s2", "s1", "s3", "s3", "s2", "s1", "s3"], [
    { person_id: "p-sara", match: "auto", match_score: 0.86 },
    { person_id: "p-you", match: "auto", match_score: 0.91 },
    { suggestion: { name: "Nadia", quote: "I'm Nadia, I look after the north beds" } },
  ]);
  const call = S.jobs.find((x) => x.id === "01JMOCKCALL");
  if (call) {
    diarize(call, ["s1", "s2", "s1"], [{ person_id: "p-omar", match: "auto", match_score: 0.82 }, {}]);
    call._spk!.unshift({ key: "you", lane: "you", ordinal: 0, label: null, person_id: "p-you", match: "auto", match_score: 0.93, can_enrol: true, suggestion: null });
    renumber(call);
  }
  // P5 #80-11 ([sample]): the Q4 meeting has P4 speakers 1-3 + You; the other meeting has none (the per-line hints).
  const q4 = S.jobs.find((x) => x.id === "01JMOCKMEET1");
  if (q4) {
    diarize(q4, ["s1", "s1", "s1", "s2", "s2", "s1", "s3"], [{}, {}, {}]);
    q4._spk!.unshift({ key: "you", lane: "you", ordinal: 0, label: null, person_id: null, match: null, match_score: null, can_enrol: true, suggestion: null });
    renumber(q4);
  }
  const old = S.jobs.find((x) => x.filename === "weekly-sync-oct-10.m4a");
  if (old) diarize(old, ["s1", "s2"], [{}, {}]);
  const mn = S.jobs.find((x) => x.filename === "meeting-notes.ogg");
  if (mn) mn.speakers = { ...NO_SPK, status: "failed", error: "RuntimeError" };
  const clip = S.jobs.find((x) => x.id === "01JMOCKCLIP20");
  if (clip) clip.speakers = { ...NO_SPK, status: "skipped", error: "no_engine" };
}
const spkPerson = (p: MPerson) => ({ ...p, recordings: S.jobs.filter((j) => (j._spk ?? []).some((s) => s.person_id === p.id)).length });
const spkChanged = (j?: Job) => {
  emit("change", { topic: "people", v: ++spkState.v });
  if (j) emit("segments", { job_id: j.id, segments: spkSegs(j, j.segments) });
};

async function speakerRoutes(req: IncomingMessage, res: ServerResponse, path: string, M: string): Promise<boolean> {
  // S4: voice sample, find in past recordings, clips ([sample]: the mock can't hear, so a clip is a 3 s tone).
  const s4 = path.match(/^\/api\/people\/([^/]+)\/(voiceprints\/sample|match|voiceprints\/([^/]+)\/clip)$/);
  if (s4) {
    const p = spkState.people.find((x) => x.id === s4[1]);
    if (!p) return send(res, 404, { error: "person not found" }), true;
    if (s4[3] && M === "GET") {
      const v = p.voiceprints.find((x) => x.id === s4[3]);
      const j = v?.job_id ? S.jobs.find((x) => x.id === v.job_id) : null;
      if (!v) return send(res, 404, { error: "voiceprint not found" }), true;
      if (!j) return send(res, 404, { error: "this voice has no recording to play", code: "no_source" }), true;
      if (!j.audio_available) return send(res, 404, { error: "the audio was deleted", code: "audio_gone" }), true;
      return send(res, 200, wav("clip", 3), "audio/wav"), true;
    }
    if (M !== "POST") return send(res, 405, { error: "method not allowed" }), true;
    if (!p.consent_at && !p.is_me) return send(res, 409, { error: "this person has not agreed to a voiceprint", code: "no_consent" }), true;
    if (s4[2] === "match") {
      if (!p.voiceprints.length) return send(res, 409, { error: "this person has no voiceprint", code: "no_voiceprint" }), true;
      const matches = S.jobs.flatMap((j) => spkList(j).filter((s) => s.can_enrol && s.person?.id !== p.id && s.match !== "auto")
        .map((s, i) => ({ job_id: j.id, filename: j.filename, key: s.key, name: s.name, talk_sec: s.talk_sec, score: 0.81 - i * 0.04, person: s.person && { id: s.person.id, name: s.person.name } })));
      return send(res, 200, { matches }), true;
    }
    const body = await readBody(req);
    if (!spkState.engine) return send(res, 409, { error: "no speaker engine is installed", code: "no_engine" }), true;
    // shortcut: the mock can't measure speech, so a small upload stands in for "under 10 s of speech".
    if (body.length < 40_000) return send(res, 409, { error: "less than 10 s of speech", code: "too_short" }), true;
    p.voiceprints.push({ id: `v-${ulid()}`, seconds: 30, source: "sample", job_id: null, created_at: iso(Date.now()) });
    spkChanged();
    return send(res, 201, spkPerson(p)), true;
  }
  const clip = path.match(/^\/api\/jobs\/([^/]+)\/speakers\/([^/]+)\/clip$/);
  if (clip && M === "GET") {
    const j = S.jobs.find((x) => x.id === clip[1]);
    if (!j?._spk?.some((s) => s.key === clip[2])) return send(res, 404, { error: "speaker not found" }), true;
    if (!j.audio_available) return send(res, 404, { error: "the audio was deleted", code: "audio_gone" }), true;
    return send(res, 200, wav("clip", 3), "audio/wav"), true;
  }
  const b = M === "GET" ? {} : await readJson(req);
  if (path === "/api/voices/forget" && M === "POST") {
    if (b.confirm !== true) return send(res, 400, { error: 'send {"confirm": true} to forget all voices' }), true;
    const n = spkState.people.reduce((a, p) => a + p.voiceprints.length, 0);
    spkState.people.forEach((p) => (p.voiceprints = []));
    const c = S.jobs.reduce((a, j) => a + (j._spk ?? []).filter((s) => s.can_enrol && !(s.can_enrol = false)).length, 0);
    spkChanged();
    return send(res, 200, { voiceprints: n, centroids: c }), true;
  }
  if (path === "/api/people") {
    if (M === "GET") return send(res, 200, spkState.people.map(spkPerson)), true;
    const name = String(b.name ?? "").trim();
    if (!name) return send(res, 422, { error: "name can't be empty" }), true;
    if (spkState.people.some((p) => p.name.toLowerCase() === name.toLowerCase())) return send(res, 409, { error: "a person with this name already exists", code: "name_exists" }), true;
    const p: MPerson = { id: `p-${ulid()}`, name, is_me: !!b.is_me, recognise: false, recognise_ha: false, consent_at: b.is_me ? iso(Date.now()) : null, voiceprints: [] };
    spkState.people.push(p);
    spkChanged();
    return send(res, 201, spkPerson(p)), true;
  }
  let m = path.match(/^\/api\/people\/([^/]+)(?:\/voiceprints(?:\/([^/]+))?)?$/);
  if (m) {
    const p = spkState.people.find((x) => x.id === m![1]);
    if (!p) return send(res, 404, { error: "person not found" }), true;
    if (path.endsWith("/voiceprints") && M === "POST") {
      const j = S.jobs.find((x) => x.id === b.job_id);
      const s = j?._spk?.find((x) => x.key === b.key);
      if (!j || !s) return send(res, 404, { error: "speaker not found" }), true;
      if (!p.consent_at) return send(res, 409, { error: "this person has not agreed to a voiceprint", code: "no_consent" }), true;
      if (!s.can_enrol) return send(res, 409, { error: "this speaker has no voice data", code: "no_voice" }), true;
      if (p.voiceprints.some((v) => v.job_id === j.id)) return send(res, 409, { error: "this voice is already remembered", code: "already_enrolled" }), true;
      p.voiceprints.push({ id: `v-${ulid()}`, seconds: spkList(j).find((x) => x.key === s.key)!.talk_sec, source: "job", job_id: j.id, created_at: iso(Date.now()) });
      spkChanged();
      return send(res, 201, spkPerson(p)), true;
    }
    if (m[2] && M === "DELETE") {
      p.voiceprints = p.voiceprints.filter((v) => v.id !== m![2]);
      spkChanged();
      return send(res, 204), true;
    }
    if (M === "DELETE") {
      spkState.people = spkState.people.filter((x) => x !== p);
      S.jobs.forEach((j) => j._spk?.forEach((s) => s.person_id === p.id && ((s.person_id = null), (s.match = null))));
      spkChanged();
      return send(res, 204), true;
    }
    if (M === "PATCH") {
      if ("consent" in b) p.consent_at = b.consent ? p.consent_at ?? iso(Date.now()) : null;
      if (b.consent === false) (p.recognise = p.recognise_ha = false), (p.voiceprints = []);
      if ((b.recognise || b.recognise_ha) && !p.consent_at && !p.is_me) return send(res, 409, { error: "this person has not agreed to be recognised", code: "no_consent" }), true;
      if (typeof b.name === "string") p.name = b.name.trim();
      if ("recognise" in b) p.recognise = !!b.recognise;
      if ("recognise_ha" in b) p.recognise_ha = !!b.recognise_ha;
      if (b.is_me) spkState.people.forEach((x) => (x.is_me = x === p)), (p.consent_at ??= iso(Date.now()));
      spkChanged();
      return send(res, 200, spkPerson(p)), true;
    }
  }
  m = path.match(/^\/api\/jobs\/([^/]+)\/(?:speakers(?:\/(run|merge|[^/]+)(?:\/suggestion\/(accept|dismiss))?)?|segments\/(\d+)\/speaker)$/);
  const j = m ? S.jobs.find((x) => x.id === m![1]) : null;
  if (!m || !j) return send(res, 404, { error: "job not found" }), true;
  j.speakers ??= { ...NO_SPK };
  const [, , sub, sug, segIdx] = m;
  if (segIdx != null && M === "PATCH") {
    const x = j.segments.find((s) => s.idx === Number(segIdx));
    if (!x) return send(res, 404, { error: "line not found" }), true;
    let key = b.key as string | null;
    if (key === "new") {
      key = `s${(j._spk ?? []).length + 1}${Date.now() % 1000}`;
      (j._spk ??= []).push({ key, lane: x.speaker === "others" ? "others" : x.speaker === "you" ? "you" : "mono", ordinal: 99, label: null, person_id: null, match: null, match_score: null, can_enrol: false, suggestion: null });
    }
    x.speaker_key = key ?? undefined;
    x.speaker_manual = true;
    renumber(j);
    spkChanged(j);
    return send(res, 200, spkSegs(j, [x])[0]), true;
  }
  if (!sub && M === "GET") return send(res, 200, spkList(j)), true;
  if (sub === "run" && M === "POST") {
    if (j.status !== "done") return send(res, 409, { error: "the transcript is not finished yet", code: "not_done" }), true;
    if (!spkState.engine) return send(res, 409, { error: "no speaker engine is installed", code: "no_engine" }), true;
    if (!j.audio_available) return send(res, 409, { error: "the audio was deleted, so speakers can't be found again", code: "audio_gone" }), true;
    j.speakers = { ...j.speakers, status: "running", error: null };
    emit("job", pub(j));
    setTimeout(() => {
      if (!j._spk?.length) diarize(j, ["s1", "s1", "s2"], [{}, {}]);
      j.speakers = { ...j.speakers, status: "done", at: iso(Date.now()) };
      emit("job", pub(j));
    }, 3000);
    return send(res, 202, pub(j)), true;
  }
  if (sub === "merge" && M === "POST") {
    const from: string[] = Array.isArray(b.from) ? b.from : [];
    if (from.includes("you") || from.includes(b.into) || !(j._spk ?? []).some((s) => s.key === b.into)) return send(res, 422, { error: "from must list other speakers" }), true;
    j.segments.forEach((x) => from.includes(x.speaker_key ?? "") && (x.speaker_key = b.into));
    j._spk = (j._spk ?? []).filter((s) => !from.includes(s.key));
    renumber(j);
    spkChanged(j);
    return send(res, 200, spkList(j)), true;
  }
  const s = (j._spk ?? []).find((x) => x.key === sub);
  if (!s) return send(res, 404, { error: "speaker not found" }), true;
  if (sug && M === "POST") {
    if (!s.suggestion) return send(res, 404, { error: "no suggestion for this speaker", code: "no_suggestion" }), true;
    if (sug === "accept") (s.label = s.suggestion.name), (s.match = "manual");
    s.suggestion = null;
    spkChanged(j);
    return send(res, 200, spkList(j).find((x) => x.key === s.key)), true;
  }
  if (M === "PATCH") {
    if ("person_id" in b) {
      if (b.person_id && !spkState.people.some((p) => p.id === b.person_id)) return send(res, 404, { error: "person not found" }), true;
      s.person_id = b.person_id ?? null;
      s.label = null;
      s.match = b.person_id ? "manual" : null;
    }
    if (typeof b.person_name === "string") {
      const name = b.person_name.trim();
      if (!name) return send(res, 422, { error: "person_name can't be empty" }), true;
      let p = spkState.people.find((x) => x.name.toLowerCase() === name.toLowerCase());
      if (!p) spkState.people.push((p = { id: `p-${ulid()}`, name, is_me: false, recognise: false, recognise_ha: false, consent_at: null, voiceprints: [] }));
      s.person_id = p.id;
      s.label = null;
      s.match = "manual";
    }
    if ("label" in b) (s.label = b.label || null), (s.match = "manual");
    spkChanged(j);
    return send(res, 200, spkList(j).find((x) => x.key === s.key)), true;
  }
  return send(res, 405, { error: "method not allowed" }), true;
}

export function mockApi(): Plugin {
  seedPrompts(true);
  seedWorkers();
  seed("running");
  seedSpeakers();
  seedNotes();
  seedMeetings(new URLSearchParams());
  seedProviders("all");
  seedConnectors(false);
  S.dictations = seedDictations();
  startLoops();
  const mw = (req: IncomingMessage, res: ServerResponse, next: () => void) => {
    handle(req, res)
      .then((done) => !done && next())
      .catch((e) => send(res, 500, { error: String(e) }));
  };
  return {
    name: "whisper-mock-api",
    configureServer(server) {
      server.middlewares.use(mw);
    },
    configurePreviewServer(server) {
      server.middlewares.use(mw);
    },
  };
}

// ------------------------------------------------------------------ #75 the assistant ([sample] answers)
function seedAssistant(off = false) {
  return { enabled: !off, speak_answers: false, confirm_long_min: 30, documents: "confirm" as "confirm" | "off" };
}
/** The contract's GET/PUT answer: the settings, the Text model, the voices and the ten commands ([sample]). */
function assistantView() {
  const none = { available: false, model: null, voice: null, reason: "no_voice" };
  return {
    settings: S.assistant,
    model: { name: "sample-7b-instruct", engine: "local", cloud: false, ready: true, reason: null },
    speech: { en: none, ar: none },
    commands: [
      ["summarise", "Summarise my last recording", "لخّص آخر تسجيل"], ["ask", "What did I say about the budget?", "ماذا قلت عن الميزانية؟"],
      ["copy_transcript", "Copy my last transcript", "انسخ آخر تفريغ"], ["translate_transcript", "Translate my last dictation to Arabic", "ترجم آخر إملاء إلى الإنجليزية"],
      ["documents", "Generate the documents for my last recording", "أنشئ المستندات لآخر تسجيل"], ["open", "Open my last recording", "افتح آخر تسجيل"],
      ["record", "Start recording", "ابدأ التسجيل"], ["speak", "Read it aloud", "اقرأها بصوت عالٍ"],
      ["status", "Is the worker online?", "هل العامل متصل؟"], ["help", "What can you do?", "ماذا تستطيع أن تفعل؟"],
    ].map(([intent, en, ar]) => ({ intent, en, ar })),
  };
}
/** Confirm / choose tokens (single-use, 120 s) and running tasks, by id → the entry they belong to. */
const asstTokens = new Map<string, { id: string; until: number; used: boolean }>();
const asstTasks = new Map<string, { id: string; timer: ReturnType<typeof setTimeout> }>();
let asstVer = 0;
const bumpAssistant = () => {
  emit("change", { topic: "assistant", v: ++asstVer });
  bumpDictations();
};
/** The reply's fields from an entry. */
function replyOf(d: Dict, status: string, extra: Record<string, unknown> = {}) {
  const a = d.steps.assistant ?? {};
  return {
    id: a.task_id ?? ulid(), status, intent: a.intent ?? null, source: a.source ?? "pattern", understood: a.understood ?? null,
    answer: d.text.answer ? { text: d.text.answer, lang: d.language ?? "en", truncated: false } : null, sources: [], actions: [], progress: a.progress ?? null,
    confirm: null, choices: null, speech: { available: false, model: null, voice: null, reason: "no_voice" }, error: a.code ? { code: a.code } : null,
    model: a.model ?? null, engine: a.engine ?? null, sec: a.sec ?? null, ...extra,
  };
}
/** Run a [sample] answer: a documents question asks first; anything else runs for ~2.5 s, then answers. */
function askMock(d: Dict, text: string) {
  const now = iso(Date.now());
  d.updated_at = now;
  delete d.text.answer;
  if (/document|meeting notes/i.test(text)) {
    const token = ulid();
    asstTokens.set(token, { id: d.id, until: Date.now() + 120_000, used: false });
    d.steps.assistant = { status: "confirm", at: now, intent: "documents", source: "pattern", model: null, engine: null, understood: "Generate documents for “Weekly sync” with Claude · Anthropic (cloud, paid)", target_job_id: "01JMOCKJOBWEEKLY" };
    bumpAssistant();
    return replyOf(d, "confirm", { confirm: { token, prompt: "Generate documents for “Weekly sync” with Claude · Anthropic (cloud, paid)?", expires_sec: 120 } });
  }
  if (/weather|delete|send/i.test(text)) {
    d.steps.assistant = { status: "refused", at: now, intent: "none", code: "unsupported", source: "model", sec: 0.4, understood: "Not something I can do" };
    bumpAssistant();
    return replyOf(d, "refused");
  }
  const task = ulid();
  d.steps.assistant = { status: "running", at: now, intent: "summarise", source: "pattern", model: "sample-7b-instruct", engine: "local", task_id: task,
    progress: { step: "summarising part 1 of 2", done: 0, total: 2 }, understood: "Summarise “Weekly sync” (10 Nov, 42 min)", target_job_id: "01JMOCKJOBWEEKLY" };
  d.links = [{ path: "/#/job/01JMOCKJOBWEEKLY", label: "Weekly sync" }];
  bumpAssistant();
  const timer = setTimeout(() => {
    asstTasks.delete(task);
    d.text.answer = "Weekly sync: the launch moves to 24 Nov.\n• Sara updates the pricing page by Thursday.\n• QA needs one more week.";
    d.text.delivered = "answered";
    d.steps.assistant = { ...d.steps.assistant, status: "ok", sec: 2.5, progress: null, task_id: null, client: null };
    d.updated_at = iso(Date.now());
    bumpAssistant();
  }, 2500);
  asstTasks.set(task, { id: d.id, timer });
  return replyOf(d, "running");
}
async function assistantTaskRoutes(req: IncomingMessage, res: ServerResponse, path: string, M: string): Promise<boolean> {
  if (M !== "POST") return dictErr(res, 405, "bad_request", "POST only");
  if (path === "/confirm") {
    const b = await readJson(req);
    const t = typeof b.token === "string" ? asstTokens.get(b.token) : undefined;
    if (!t) return dictErr(res, 404, "unknown_token", "unknown token");
    if (t.used) return dictErr(res, 409, "used", "this token was used");
    if (Date.now() > t.until) return dictErr(res, 410, "expired", "That question expired — ask again");
    t.used = true;
    const d = S.dictations.find((x) => x.id === t.id);
    if (!d) return dictErr(res, 404, "not_found", "dictation not found");
    if (b.accept !== true) {
      d.steps.assistant = { ...d.steps.assistant, status: "declined", client: ["declined"], sec: 0.4 };
      bumpAssistant();
      return send(res, 200, replyOf(d, "cancelled")), true;
    }
    d.text.answer = "Documents ready for “Weekly sync”: Meeting notes · Translation.";
    d.text.delivered = "answered";
    d.steps.assistant = { ...d.steps.assistant, status: "ok", client: ["confirmed"], sec: 9.2, model: "claude (sample)", engine: "cloud", cloud: true };
    bumpAssistant();
    return send(res, 200, replyOf(d, "done")), true;
  }
  const id = decodeURIComponent(path.split("/")[3]);
  const task = asstTasks.get(id);
  if (!task) return dictErr(res, 404, "not_found", "no such task");
  clearTimeout(task.timer);
  asstTasks.delete(id);
  const d = S.dictations.find((x) => x.id === task.id);
  if (d) {
    d.steps.assistant = { ...d.steps.assistant, status: "cancelled", progress: null, task_id: null };
    bumpAssistant();
    return send(res, 200, replyOf(d, "cancelled")), true;
  }
  return dictErr(res, 404, "not_found", "dictation not found");
}
async function assistantSettingsRoutes(req: IncomingMessage, res: ServerResponse, M: string): Promise<boolean> {
  res.setHeader("Cache-Control", "no-store");
  if (S.asstMode === "error") return send(res, 502, { error: "the app didn't answer (502)", detail: "the app didn't answer (502)", code: "bad_gateway" }), true;
  if (S.asstMode === "slow") await new Promise((r) => setTimeout(r, 2000));
  if (M === "GET") return send(res, 200, assistantView()), true;
  if (M === "PUT") {
    const b = await readJson(req);
    const extra = Object.keys(b).find((k) => !["enabled", "speak_answers", "confirm_long_min", "documents"].includes(k));
    if (extra) return dictErr(res, 422, "bad_request", `unknown field: ${extra}`);
    if (typeof b.enabled !== "boolean" || typeof b.speak_answers !== "boolean") return dictErr(res, 422, "bad_request", "enabled and speak_answers must be true or false");
    if (!Number.isInteger(b.confirm_long_min) || b.confirm_long_min < 5 || b.confirm_long_min > 240) return dictErr(res, 422, "bad_request", "confirm_long_min must be a whole number from 5 to 240");
    if (b.documents !== "confirm" && b.documents !== "off") return dictErr(res, 422, "bad_request", "documents must be confirm or off");
    S.assistant = { ...S.assistant, enabled: b.enabled, speak_answers: b.speak_answers, confirm_long_min: b.confirm_long_min, documents: b.documents };
    emit("change", { topic: "settings", v: ++asstVer });
    return send(res, 200, assistantView()), true;
  }
  return dictErr(res, 405, "bad_request", "GET or PUT");
}

// ------------------------------------------------------------------ #77 remote server ([sample] keys, device, certificate)
// Every name, prefix, address and the fingerprint here is a placeholder (gpu-laptop.local, 192.168.1.50, "Studio Mac").
const STUDIO_KEY = "Whisper Dictate — Studio Mac";
const REMOTE77 = "https://gpu-laptop.local:8443";
const TLS77 = { url: REMOTE77, spki_sha256: "sha256/c2FtcGxlLXNwa2ktcGluLW5vdC1yZWFsLXNhbXBsZQ==", short: "AB12 CD34 EF56 7890 1A2B 3C4D 5E6F 7A8B", names: ["gpu-laptop.local", "192.168.1.50"], not_after: "2028-11-10T00:00:00Z" };
interface Key77 {
  id: string; name: string; prefix: string; scopes: string[]; created_at: string; last_used_at: string | null; revoked_at: string | null; legacy: boolean;
  uses_24h: number; uses_7d: number; paired?: { device: string; client: string } | null;
}
interface Pair77 { id: string; code: string; at: number; status: "waiting" | "paired" | "expired" | "cancelled"; device: { name: string; key_id: string } | null }
function seedKeys(now = Date.now()): Key77[] {
  const at = (m: number) => iso(now - m * 60_000);
  const K = (o: Partial<Key77> & { id: string; name: string; prefix: string }): Key77 => ({ scopes: ["v1"], created_at: at(60 * 24 * 6), last_used_at: null, revoked_at: null, legacy: false, uses_24h: 0, uses_7d: 0, paired: null, ...o });
  return [
    K({ id: "k1", name: "Home Assistant", prefix: "wak_h7q2m4xp", last_used_at: at(3), uses_24h: 41, uses_7d: 312 }),
    K({ id: "k3", name: STUDIO_KEY, prefix: "wak_k3x9p2ra", created_at: at(60 * 26), last_used_at: at(2), uses_24h: 18, uses_7d: 18, paired: { device: "Studio Mac", client: "mac/0.2.0" } }),
    K({ id: "k2", name: "Hermes", prefix: "wak_r8t1v6cn", scopes: ["v1", "mcp"], last_used_at: at(55), uses_24h: 6, uses_7d: 48 }),
    K({ id: "k5", name: "Whisper Dictate — Office Linux", prefix: "wak_p4d8z1qs", created_at: at(60 * 24 * 4), last_used_at: at(60 * 24 + 40), uses_7d: 37, paired: { device: "Office Linux", client: "linux/0.2.0" } }),
    K({ id: "k4", name: "laptop script", prefix: "wak_b2n5w9de", revoked_at: at(60 * 24 * 2), last_used_at: at(60 * 24 * 3), uses_7d: 4 }),
  ];
}
const R77 = {
  dictate: "local" as "local" | "remote" | "unreachable",
  tls: true,
  pair: "ok" as "ok" | "http" | "loopback" | "full" | "slow",
  keys: seedKeys(),
  require: { v1: { on: true, source: "setting" }, mcp: { on: true, source: "setting" } } as Record<"v1" | "mcp", { on: boolean; source: string }>,
  pairings: new Map<string, Pair77>(),
};
let keysVer = 0;
const bumpKeys = () => emit("change", { topic: "api_keys", v: ++keysVer });
const keysOut = () => ({ keys: R77.keys, require: R77.require, scopes: ["v1", "mcp", "lm_proxy"], limits: { max_keys: 20, max_name: 64 } });
const secret77 = (id: string) => `wak_${id.padEnd(8, "0").slice(0, 8)}_sampleSAMPLEsampleSAMPLEsampleSAMPLE00`;

/** GET /api/dictate — the Mac app installed and running ([sample]); `app_url` per `?dictate=`. */
function dictateInfo77() {
  const remote = R77.dictate !== "local";
  return {
    platform: "darwin", helper: { online: true }, installed: true, version: "0.2.0", running: true, autostart: true,
    shortcuts: { dictate: "RightAlt", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+E" }, chords: { dictate: "RightAlt", translate: "Ctrl+Alt+T", edit: "Ctrl+Alt+E" },
    kde_ok: false, kde_settings: false, app_url: remote ? REMOTE77 : "http://localhost:9000", translate_target: "en", shortcut_mode: "hold", hold_available: true,
    chords_owned: "app", permissions: { microphone: "granted", accessibility: "granted", input_monitoring: "granted", restart_needed: false },
    cleanup: { mode: "on", style: "light", timeout_sec: 15 }, action: null,
    ...(remote ? { remote: { reachable: R77.dictate === "remote", auth: "key" } } : {}),
  };
}

async function keyRoutes(req: IncomingMessage, res: ServerResponse, url: URL, M: string): Promise<boolean> {
  const path = url.pathname;
  if (path === "/api/keys" && M === "GET") return send(res, 200, keysOut()), true;
  if (path === "/api/keys/require" && M === "PUT") {
    const b = await readJson(req);
    for (const k of ["v1", "mcp"] as const) if (typeof b[k] === "boolean") R77.require[k] = { on: b[k], source: "setting" };
    bumpKeys();
    return send(res, 200, keysOut()), true;
  }
  if (path === "/api/keys" && M === "POST") {
    const b = await readJson(req);
    if (R77.keys.length >= 20) return send(res, 409, { error: "too many keys", detail: "too many keys", code: "too_many_keys" }), true;
    const name = String(b.name ?? "").trim();
    if (!name || name.length > 64) return send(res, 422, { error: "bad name", detail: "bad name", code: "bad_name" }), true;
    const id = `k${Date.now().toString(36)}`;
    const item: Key77 = { id, name, prefix: `wak_${id.slice(-8)}`, scopes: Array.isArray(b.scopes) && b.scopes.length ? b.scopes : ["v1"], created_at: iso(Date.now()), last_used_at: null, revoked_at: null, legacy: false, uses_24h: 0, uses_7d: 0, paired: null };
    R77.keys.push(item);
    bumpKeys();
    return send(res, 201, { key: secret77(id), item }), true;
  }
  const m = path.match(/^\/api\/keys\/([^/]+)(\/rotate)?$/);
  const k = m ? R77.keys.find((x) => x.id === m[1]) : undefined;
  if (!m || !k) return send(res, 404, { error: "not found", detail: "not found", code: "not_found" }), true;
  if (m[2] && M === "POST") return send(res, 200, { key: secret77(k.id + "r"), item: k }), true;
  if (M === "PATCH") {
    const b = await readJson(req);
    if (typeof b.name === "string" && b.name.trim()) k.name = b.name.trim();
    if (Array.isArray(b.scopes) && b.scopes.length) k.scopes = b.scopes;
    bumpKeys();
    return send(res, 200, k), true;
  }
  if (M === "DELETE") {
    if (url.searchParams.get("purge") === "1") {
      R77.keys = R77.keys.filter((x) => x !== k);
      bumpKeys();
      return send(res, 200, { id: k.id, deleted: true }), true;
    }
    k.revoked_at = iso(Date.now());
    bumpKeys();
    return send(res, 200, k), true;
  }
  return send(res, 405, { error: "method not allowed" }), true;
}

let pairSeq = 0;
const PAIR_ABC = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
const pairCode = () => Array.from({ length: 8 }, (_, i) => (i === 4 ? "-" : "") + PAIR_ABC[Math.floor(Math.random() * PAIR_ABC.length)]).join("");
function pairState(p: Pair77): Pair77["status"] {
  if (p.status === "waiting" && Date.now() - p.at > 600_000) p.status = "expired";
  if (p.status === "waiting" && R77.pair !== "slow" && Date.now() - p.at > 12_000) {
    // [sample] the other computer trades the code: a key named after it appears in the list.
    const id = `kp${Date.now().toString(36)}`;
    R77.keys.unshift({ id, name: STUDIO_KEY + " 2", prefix: `wak_${id.slice(-8)}`, scopes: ["v1"], created_at: iso(Date.now()), last_used_at: null, revoked_at: null, legacy: false, uses_24h: 0, uses_7d: 0, paired: { device: "Studio Mac 2", client: "mac/0.2.0" } });
    p.status = "paired";
    p.device = { name: "Studio Mac 2", key_id: id };
    bumpKeys();
  }
  return p.status;
}
function pairingRoutes(_req: IncomingMessage, res: ServerResponse, path: string, M: string): boolean {
  if (path === "/api/dictate/pairings" && M === "POST") {
    if (R77.pair === "loopback") return send(res, 409, { error: "open this page by its network address", detail: "open this page by its network address", code: "loopback", urls: ["http://192.168.1.50:9000", REMOTE77] }), true;
    if (R77.pair === "full" || R77.keys.length >= 20) return send(res, 409, { error: "too many keys", detail: "too many keys", code: "too_many_keys" }), true;
    const id = `pr_${Date.now().toString(36)}${(++pairSeq).toString(36)}`;
    const p: Pair77 = { id, code: pairCode(), at: Date.now(), status: "waiting", device: null };
    R77.pairings.set(id, p);
    const http = R77.pair === "http";
    res.setHeader("Cache-Control", "no-store");
    return send(res, 201, {
      id, code: p.code, expires_at: iso(p.at + 600_000), expires_in_s: 600, app_url: http ? "http://192.168.1.50:9000" : REMOTE77, plain_http: http,
      tls: http ? null : { spki_sha256: TLS77.spki_sha256, short: TLS77.short }, note: "[sample]",
    }), true;
  }
  const m = path.match(/^\/api\/dictate\/pairings\/([^/]+)$/);
  const p = m ? R77.pairings.get(m[1]) : undefined;
  if (!m) return send(res, 404, { error: "not found" }), true;
  if (M === "DELETE") {
    if (p && p.status === "waiting") p.status = "cancelled";
    return send(res, 204), true;
  }
  if (!p) return send(res, 404, { error: "not found", detail: "not found", code: "not_found" }), true;
  const status = pairState(p);
  return send(res, 200, { id: p.id, status, expires_at: iso(p.at + 600_000), device: p.device }), true;
}

// ------------------------------------------------------------------ P9 notes + chat + consent ([sample] data)
// docs/API-CONTRACT.md "P9 — Notes & Collaboration". Every note, summary, answer and email below is [sample].
// Shortcuts: a version is stored on every body change (no 2-minute coalescing); search is substring, not FTS;
// summaries, answers and emails "write" for 2 s and then resolve on the next read; the AI always succeeds
// (no 409 no_text_model / cloud_off / 429 busy here); `/api/jobs/from-url` is not mocked (the mock has no from-url); Live sessions take no `note_id`.
// #84 drafts: `/__mock/reset?voice=no_me|not_diarized|not_matched|too_little|fail` sets the empty Arabic note's owner voice
// (default found); a draft writes for 2 s, into an empty body or as to-dos at the end; no auto-draft after recordings.
interface MSummary { lang: "auto" | "en"; at: number; parts: string[]; body: string; marks: number }
interface MEmail { at: number; tone: "formal" | "casual"; subject: string; body: string; edited: boolean; to: string[] }
interface MNote {
  id: string; title: string; folder_id: string; pinned: boolean; origin: "manual" | "job"; body: string;
  created_at: string; updated_at: string; deleted_at: string | null; lang: "ar" | "en" | null;
  /** Job ids in `note_sources.position` order. */
  parts: string[];
  recording_deleted_at: string | null; part_deleted_at: string | null;
  versions: { n: number; title: string; body: string; created_at: string; label?: "ai_draft" | "ai_todos" }[];
  summaries: { auto?: MSummary; en?: MSummary }; email: MEmail | null;
  /** #84 */
  voice?: string; ai_draft?: boolean; draft?: { at: number; failed: boolean; todos: number; notes: number; finished_at: string | null } | null;
  /** #92 the sent log (newest first, <= 10). */
  sends?: Record<string, unknown>[];
}
interface MChat { id: string; note_id: string | null; folder_id: string | null; title: string; updated_at: string; messages: any[] }
const NOTE = {
  folders: [] as { id: string; name: string; system: "personal" | "meetings" | "videos" | null; position: number }[],
  notes: [] as MNote[],
  chats: [] as MChat[],
  consent: null as string | null,
  v: 0,
};
const NOTE_WRITE_MS = 2000;

// #92 connectors ([sample]; secrets are obvious fakes and never leave the mock)
interface MConn { id: string; kind: "slack_webhook" | "linear" | "github"; label: string; config: { team_id?: string; repos?: string[]; label?: string }; enabled: boolean; last_test: { ok: boolean; at: string; error: string | null } | null; _secret: string }
const CONN_KINDS = ["slack_webhook", "linear", "github"];
const CONN_LABEL = { slack_webhook: "Slack", linear: "Linear", github: "GitHub" };
const CONN_SECRET = { slack_webhook: /^https:\/\/hooks\.slack\.com\/services\/[A-Za-z0-9/_-]{8,200}$/, linear: /^[A-Za-z0-9_-]{10,200}$/, github: /^[A-Za-z0-9_]{10,255}$/ };
const CONN = { list: [] as MConn[], sent: new Map<string, unknown>() };
const CONN_CFG_ERR = "config.label must be 1 to 50 characters, no commas or control characters";
/** The backend's config.label rule (github only; "" = none); null = invalid. */
function connConfig(kind: string, cfg: MConn["config"] | undefined): MConn["config"] | null {
  if (!cfg || cfg.label === undefined) return cfg ?? {};
  const label = typeof cfg.label === "string" ? cfg.label.trim() : null;
  if (kind !== "github" || label === null || !/^[^\x00-\x1f\x7f,]{0,50}$/.test(label)) return null;
  const { label: _, ...rest } = cfg;
  return label ? { ...rest, label } : rest;
}
const pubConn = ({ _secret, ...c }: MConn) => ({ ...c, has_secret: !!_secret, secret_hint: _secret ? `••••${_secret.slice(-4)}` : null });
function seedConnectors(empty: boolean) {
  const at = iso(Date.now() - 3600_000);
  CONN.sent.clear();
  CONN.list = empty ? [] : [
    { id: "con_slack", kind: "slack_webhook", label: "Team updates", config: {}, enabled: true, last_test: { ok: true, at, error: null }, _secret: "https://hooks.slack.com/services/T000/B000/XXXXx7Qa" },
    { id: "con_github", kind: "github", label: "Work repos", config: { repos: ["acme/console", "acme/worker"], label: "from-notes" }, enabled: true, last_test: { ok: true, at, error: null }, _secret: "github_pat_SAMPLE00009fK2" },
    { id: "con_linear", kind: "linear", label: "Linear", config: { team_id: "team-eng" }, enabled: false, last_test: { ok: false, at, error: "secret_rejected" }, _secret: "lin_api_badSAMPLELm4d" },
  ];
}
const bumpNotes = () => emit("change", { topic: "notes", v: ++NOTE.v });
const noteErr = (res: ServerResponse, code: number, c: string, error = c.replace(/_/g, " ")) => send(res, code, { error, code: c, detail: error });
const findNote = (id: string) => NOTE.notes.find((n) => n.id === id);

// #84-4 Past recordings ([sample] counts). shortcut: the run creates no notes; it ticks one recording per second
// and emits `notes` each tick, ending 5 drafted · 3 skipped.
const LAST84 = { drafted: 5, todos_only: 2, skipped_by_reason: { not_matched: 2, not_diarized: 1 } };
const PAST = { count: 5, blocked: null as null | "no_text_model" | "cloud_off", running: null as null | { done: number; total: number }, last: null as null | typeof LAST84, timer: undefined as ReturnType<typeof setInterval> | undefined };
function seedPast(state: string) {
  clearInterval(PAST.timer);
  Object.assign(PAST, { count: state === "idle" ? 5 : 0, blocked: state === "no_model" ? "no_text_model" : state === "cloud_off" ? "cloud_off" : null, running: state === "running" ? { done: 1, total: 5 } : null, last: state === "done" ? LAST84 : null });
}
function startPast() {
  PAST.running = { done: 0, total: PAST.count };
  PAST.count = 0;
  PAST.timer = setInterval(() => {
    const r = PAST.running!;
    if (++r.done >= r.total) {
      clearInterval(PAST.timer);
      Object.assign(PAST, { running: null, last: LAST84 });
    }
    bumpNotes();
  }, 1000);
}

function seedNotes(voice = "found") {
  const now = Date.now(), D = 86400_000;
  NOTE.folders = [
    { id: "personal", name: "Personal", system: "personal", position: 0 },
    { id: "meetings", name: "Meetings", system: "meetings", position: 1 },
    { id: "videos", name: "Videos", system: "videos", position: 2 },
  ];
  const mk = (p: Partial<MNote> & { id: string; title: string; folder_id: string; body: string; ago: number }): MNote => ({
    pinned: false, origin: "manual", deleted_at: null, lang: "en", parts: [], recording_deleted_at: null, part_deleted_at: null, versions: [], summaries: {}, email: null,
    created_at: iso(now - p.ago * D), updated_at: iso(now - p.ago * D + 3600_000), ...p,
  });
  NOTE.notes = [
    // the two-part note of design #82: the two seeded recordings are its parts
    mk({ id: "01JMOCKNOTE0001", title: "Thursday standup [sample]", folder_id: "meetings", origin: "job", pinned: true, ago: 2, parts: ["01JMOCKCONV", "01JMOCKCALL"],
      sends: [
        { connector_label: "Team updates", connector_kind: "slack_webhook", target: "", kind: "message", what: "summary", count: 3, failed: 0, status: "sent", urls: [], at: iso(now - 2 * D + 9000_000) },
        { connector_label: "Work repos", connector_kind: "github", target: "acme/console", kind: "issues", what: "todos", count: 2, failed: 0, status: "sent", urls: ["https://example.com/acme/console/issues/142", "https://example.com/acme/console/issues/143"], at: iso(now - 2 * D + 8000_000) },
        { connector_label: "Linear", connector_kind: "linear", target: "team-eng", kind: "issues", what: "next_steps", count: 2, failed: 1, status: "partial", urls: ["https://example.com/linear/ENG-88"], at: iso(now - 3 * D) },
      ],
      body: "[sample] Agenda\n\n- Deployment timeline\n- API compatibility\n\n**Action:** Sara sends the schedule.", summaries: { auto: { lang: "auto", at: now - 2 * D + 7200_000, parts: ["01JMOCKCONV", "01JMOCKCALL"], body: "[sample] Agenda\n\n- Deployment timeline\n- API compatibility\n\n**Action:** Sara sends the schedule.", marks: 0 } } }),
    // #84: to-dos appended by a draft (the append badge + Undo); the version before them is kept
    mk({ id: "01JMOCKNOTE0002", title: "Site visit [sample]", folder_id: "meetings", origin: "job", ago: 5, parts: ["01JMOCKCLIP20"], body: `[sample] Bring the pricing sheet.${TODOS_EN}`,
      updated_at: iso(now - 5 * D + 3600_000), versions: [{ n: 2, title: "Site visit [sample]", body: `[sample] Bring the pricing sheet.${TODOS_EN}`, created_at: iso(now - 5 * D + 3600_000), label: "ai_todos" },
        { n: 1, title: "Site visit [sample]", body: "[sample] Bring the pricing sheet.", created_at: iso(now - 5 * D + 3000_000) }],
      draft: { at: now - 5 * D, failed: false, notes: 0, todos: 2, finished_at: iso(now - 5 * D + 3600_000) } }),
    mk({ id: "01JMOCKNOTE0003", title: "Errands [sample]", folder_id: "personal", ago: 1, body: "[sample] Pharmacy, post office, call the plumber." }),
    mk({ id: "01JMOCKNOTE0004", title: "ملاحظات المشروع [sample]", folder_id: "personal", lang: "ar", ago: 3, body: "[sample] نقاط للمراجعة قبل يوم الأحد." }),
    mk({ id: "01JMOCKNOTE0005", title: "Talk: onboarding [sample]", folder_id: "videos", ago: 9, body: "" }),
    // #84: an empty recording note: Draft from what I said (84-1)
    ...(S.jobs.some((j) => j.filename === "meeting-notes.ogg") ? [mk({ id: "01JMOCKNOTE0007", title: "meeting-notes [sample]", folder_id: "meetings", origin: "job", lang: "ar", ago: 3, body: "",
      parts: [S.jobs.find((j) => j.filename === "meeting-notes.ogg")!.id], voice: voice === "fail" ? "found" : voice, draft: voice === "fail" ? { at: now - D, failed: true, notes: 0, todos: 0, finished_at: null } : null })] : []),
    mk({ id: "01JMOCKNOTE0006", title: "Old draft [sample]", folder_id: "personal", ago: 12, body: "[sample] Nothing important.", deleted_at: iso(now - 2 * D) }),
  ];
  NOTE.chats = [];
  NOTE.consent = null;
}

const TODOS_EN = "\n\n## My to-dos\n\n- [ ] [sample] Send Omar the pricing sheet [00:12]\n- [ ] [sample] Book the second visit [00:17]";
const DRAFT_BODY = {
  en: "## What I said\n\n- [sample] The API stays OpenAI-compatible [00:09]\n\n## My to-dos\n\n- [ ] [sample] Send the revised schedule by Thursday [00:15]",
  ar: "## ما قلته\n\n- [sample] تبقى الواجهة متوافقة مع OpenAI [00:09]\n\n## مهامي\n\n- [ ] [sample] أرسل الجدول المعدّل يوم الخميس [00:15]",
};
const draftRunning = (n: MNote) => !!n.draft && !n.draft.failed && !n.draft.finished_at;
function noteDraft(n: MNote) {
  const d = n.draft;
  if (!d) return null;
  const running = draftRunning(n);
  return {
    status: running ? "running" : d.failed ? "failed" : "done", error: d.failed ? { code: "bad_draft", detail: "the answer repeated the transcript instead of drafting from it" } : null,
    counts: running || d.failed ? null : { notes: d.notes, todos: d.todos }, progress: running ? { step: "Drafting", done: 0, total: 1 } : null, finished_at: d.finished_at,
    model: "qwen3-8b", engine: "local", cloud: false, provider: null, created_at: iso(d.at), flags: [],
  };
}
const noteJobs = (n: MNote) => n.parts.map((id) => S.jobs.find((j) => j.id === id)).filter((j): j is Job => !!j);
const noteParts = (n: MNote) => noteJobs(n).map((j, i) => ({
  id: j.id, n: i + 1, filename: j.filename, created_at: j.created_at, audio_sec: j.audio_sec, status: j.status, progress: j.progress,
  audio_available: j.audio_available, speakers: j.speakers?.count ?? null,
}));
/** Why a summary is out of date, from what it was written against (never regenerated automatically). */
function staleReasons(n: MNote, s: MSummary): string[] {
  const cur = noteJobs(n).map((j) => j.id);
  const r: string[] = [];
  if (cur.some((id) => !s.parts.includes(id))) r.push("part_added");
  if (s.parts.some((id) => !cur.includes(id))) r.push("part_removed");
  if (n.body !== s.body || (n.parts.length ? noteJobs(n).reduce((a, j) => a + (j.marks?.length ?? 0), 0) : 0) !== s.marks) r.push("notes");
  return r;
}
const sumStatus = (s: MSummary) => (Date.now() - s.at < NOTE_WRITE_MS ? "running" : "done");
function noteSummary(n: MNote, lang: "auto" | "en") {
  const s = n.summaries[lang];
  if (!s) return null;
  const parts = noteJobs(n);
  const running = sumStatus(s) === "running";
  const reasons = running ? [] : staleReasons(n, s);
  const ref = (i: number, t: number) => ({ t: parts[i] ? t : null, job_id: parts[i]?.id ?? null });
  return {
    lang, status: running ? "running" : "done", stale: reasons.length > 0, stale_reasons: reasons,
    inputs: { notes: !!s.body, marks: s.marks, parts: s.parts.length, audio_sec: Math.round(parts.reduce((a, j) => a + (j.audio_sec ?? 0), 0)) },
    progress: running ? { step: "Reading", done: 1, total: 2 } : null, error: null,
    model: "qwen3-8b", engine: "local", cloud: false, provider: null, created_at: iso(s.at), flags: [],
    purpose: lang === "en" && n.lang === "ar" ? "[sample] Review the project points before Sunday." : "[sample] Align on the deployment timeline and the API.",
    subjects: ["[sample] Deployment timeline", "[sample] OpenAI-compatible API", "[sample] Retention"],
    outcomes: ["[sample] The API stays OpenAI-compatible.", "[sample] Audio is kept seven days."],
    next_steps: [{ text: "[sample] Sara sends the schedule", owner: "Sara", ...ref(0, 9) }, { text: "[sample] Omar checks the worker", owner: "Omar", ...ref(1, 15) }],
    discussion: [{ text: "[sample] The timeline was agreed.", ...ref(0, 4) }, { text: "[sample] The worker is stable.", ...ref(1, 15) }],
  };
}
function noteItem(n: MNote) {
  const jobs = noteParts(n);
  const sum = noteSummary(n, "auto");
  return {
    id: n.id, title: n.title, folder_id: n.folder_id, pinned: n.pinned, origin: n.origin,
    preview: n.body.replace(/[#*\-\n]+/g, " ").trim().slice(0, 160), created_at: n.created_at, updated_at: n.updated_at,
    lang: n.lang, jobs, total_sec: jobs.some((j) => j.audio_sec != null) ? Math.round(jobs.reduce((a, j) => a + (j.audio_sec ?? 0), 0)) : null,
    summary: !sum ? "none" : sum.status === "running" ? "running" : sum.stale ? "stale" : "done",
    recording_deleted_at: n.recording_deleted_at, part_deleted_at: n.part_deleted_at, deleted_at: n.deleted_at,
  };
}
function noteEmail(n: MNote) {
  const e = n.email;
  if (!e) return null;
  const enc = encodeURIComponent;
  const mailto = `mailto:${e.to.map(enc).join(",")}?subject=${enc(e.subject)}&body=${enc(e.body)}`;
  return {
    status: Date.now() - e.at < NOTE_WRITE_MS ? "running" : "done", subject: e.subject, body: e.body, tone: e.tone,
    mailto: mailto.length > 1800 ? null : mailto, gmail_url: mailto.length > 1800 ? null : `https://mail.google.com/mail/?view=cm&fs=1&to=${enc(e.to.join(","))}&su=${enc(e.subject)}&body=${enc(e.body)}`,
    model: "qwen3-8b", engine: "local", cloud: false, provider: null, created_at: iso(e.at), flags: [],
  };
}
const noteFull = (n: MNote) => ({
  ...noteItem(n), body: n.body,
  marks: noteJobs(n).flatMap((j) => (j.marks ?? []).map((m) => ({ job_id: j.id, t: m.t, note: m.note }))),
  summary_detail: noteSummary(n, "auto"), email: noteEmail(n), versions: n.versions.length,
  ai_draft: !!n.ai_draft, draft: noteDraft(n), owner_voice: n.voice ?? (n.parts.length ? "found" : "not_diarized"),
  sends: n.sends ?? [],
});
/** The `note` field every Job answer carries (79-10, #82-6). */
const jobNote = (jobId: string) => {
  const n = NOTE.notes.find((x) => x.parts.includes(jobId)); // Trash keeps the parts
  if (!n) return null;
  const ids = noteJobs(n).map((j) => j.id);
  return { id: n.id, title: n.title, part: ids.indexOf(jobId) + 1, parts: ids.length, in_trash: !!n.deleted_at };
};
/** A recording left the app (delete / retention): its part goes, the others renumber (#82-5). */
function noteJobGone(jobId: string) {
  for (const n of NOTE.notes.filter((x) => x.parts.includes(jobId))) {
    n.parts = n.parts.filter((id) => id !== jobId);
    if (n.parts.length) n.part_deleted_at = iso(Date.now());
    else if (n.origin === "job" && !n.body) NOTE.notes = NOTE.notes.filter((x) => x !== n);
    else n.recording_deleted_at = iso(Date.now());
  }
  bumpNotes();
}
/** `note_id` on a job create / live session: null = fine, else the refusal (no job is made). */
function noteTargetError(res: ServerResponse, id: string | undefined): boolean {
  if (!id) return false;
  const n = findNote(id);
  if (!n) return noteErr(res, 404, "note_not_found"), true;
  if (n.deleted_at) return noteErr(res, 409, "note_in_trash"), true;
  return false;
}
function noteAttach(jobId: string, noteId: string | undefined) {
  const n = noteId ? findNote(noteId) : undefined;
  if (!n) return;
  n.parts.push(jobId);
  n.recording_deleted_at = n.part_deleted_at = null;
  n.updated_at = iso(Date.now());
  bumpNotes();
}

const chatScope = (c: MChat) => (c.note_id ? `n:${c.note_id}` : c.folder_id ? `f:${c.folder_id}` : "all");
function chatView(c: MChat, full: boolean) {
  const messages = c.messages.map((m) => (m.role === "assistant" && m.status === "running" && Date.now() >= m._ready ? { ...m, status: "done" } : m)).map(({ _ready, ...m }) => m);
  const item = { id: c.id, note_id: c.note_id, folder_id: c.folder_id, title: c.title, updated_at: c.updated_at, message_count: messages.length };
  return full ? { ...item, messages } : item;
}
function chatAnswer(c: MChat, text: string) {
  const n = c.note_id ? findNote(c.note_id) ?? undefined : NOTE.notes.find((x) => !x.deleted_at && x.parts.length);
  const none = /zzz|nothing|unknown/i.test(text) || !n;
  const j0 = n ? noteJobs(n)[0] : undefined;
  const meta = { model: "qwen3-8b", engine: "local", cloud: false, provider: null, created_at: iso(Date.now()), flags: [] };
  return {
    id: ulid(), role: "assistant", status: "running", _ready: Date.now() + NOTE_WRITE_MS, ...meta, error: null,
    text: none ? "I couldn't find that in your notes." : "[sample] The API stays OpenAI-compatible so existing scripts keep working [1].",
    citations: none ? [] : [{ n: 1, kind: j0 ? "transcript" : "notes", note_id: n!.id, job_id: j0?.id ?? null, t: j0 ? 9 : null, quote: "[sample] We agreed the API stays OpenAI-compatible." }],
  };
}

const CONSENT_EN = "Recording other people? Tell everyone on the call or in the room that you're recording, and get their OK before you start. Recording laws differ by country and state — in some places everyone has to agree. A reminder, not legal advice. Shown once; dictation never asks.";
const CONSENT_AR = "هل تسجّل أشخاصًا آخرين؟ أخبر كل من في المكالمة أو في الغرفة أنك تسجّل، واحصل على موافقتهم قبل البدء. تختلف قوانين التسجيل من بلد لآخر، وفي بعض الأماكن يجب أن يوافق الجميع. هذا تذكير وليس استشارة قانونية. يظهر مرة واحدة، ولا يظهر عند الإملاء.";
const consentView = () => ({ acknowledged_at: NOTE.consent, version: 1, text: { en: CONSENT_EN, ar: CONSENT_AR } });

const esc = (t: string) => t.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const markWords = (text: string, q: string) => esc(text).replace(new RegExp(esc(q).replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), "gi"), (m) => `<mark>${m}</mark>`);
function noteSearch(q: string, folder: string | undefined) {
  const lq = q.toLowerCase();
  const items = [];
  for (const n of NOTE.notes.filter((x) => !x.deleted_at && (!folder || x.folder_id === folder)).sort((a, b) => b.updated_at.localeCompare(a.updated_at))) {
    const hits: { kind: string; snippet: string; job_id: string | null; t: number | null }[] = [];
    if (n.title.toLowerCase().includes(lq)) hits.push({ kind: "title", snippet: markWords(n.title, q), job_id: null, t: null });
    if (n.body.toLowerCase().includes(lq)) hits.push({ kind: "body", snippet: markWords(n.body.slice(0, 160), q), job_id: null, t: null });
    const sp = noteSummary(n, "auto")?.purpose;
    if (sp?.toLowerCase().includes(lq)) hits.push({ kind: "summary", snippet: markWords(sp, q), job_id: null, t: null });
    for (const j of noteJobs(n)) for (const s of j.segments) if (hits.length < 3 && s.text.toLowerCase().includes(lq)) hits.push({ kind: "transcript", snippet: markWords(s.text, q), job_id: j.id, t: s.start });
    if (hits.length) items.push({ note: noteItem(n), hits: hits.slice(0, 3) });
  }
  return items;
}

async function noteRoutes(req: IncomingMessage, res: ServerResponse, url: URL, M: string): Promise<boolean> {
  const path = url.pathname;
  const b = M === "GET" || M === "DELETE" ? {} : await readJson(req);
  const now = () => iso(Date.now());
  if (path === "/api/consent") {
    if (M === "POST") NOTE.consent ??= now();
    if (M === "DELETE") NOTE.consent = null;
    return send(res, 200, consentView()), true;
  }
  if (path === "/api/notes/draft-past") {
    if (M === "GET") return send(res, 200, { ...PAST, timer: undefined }), true;
    if (M !== "POST") return false;
    if (PAST.blocked) return noteErr(res, 409, PAST.blocked), true;
    if (PAST.running) return noteErr(res, 409, "running"), true;
    const queued = PAST.count;
    if (queued) startPast();
    return send(res, 202, { notes_created: 1, matched: queued, queued, skipped_by_reason: LAST84.skipped_by_reason }), true;
  }
  if (path === "/api/notes/folders" && M === "GET") return send(res, 200, NOTE.folders.map((f) => ({ ...f, count: NOTE.notes.filter((n) => n.folder_id === f.id && !n.deleted_at).length }))), true;
  if (path === "/api/notes/folders" && M === "POST") {
    const name = String(b.name ?? "").trim();
    if (!name || name.length > 60) return noteErr(res, 422, "invalid_name"), true;
    if (NOTE.folders.some((f) => f.name.toLowerCase() === name.toLowerCase())) return noteErr(res, 409, "name_taken"), true;
    const f = { id: `fld-${ulid()}`, name, system: null, position: NOTE.folders.length };
    NOTE.folders.push(f);
    bumpNotes();
    return send(res, 201, { ...f, count: 0 }), true;
  }
  let m = path.match(/^\/api\/notes\/folders\/([^/]+)$/);
  if (m) {
    const f = NOTE.folders.find((x) => x.id === m![1]);
    if (!f) return noteErr(res, 404, "folder_not_found"), true;
    if (M === "PATCH") {
      const name = b.name === undefined ? f.name : String(b.name).trim();
      if (!name || name.length > 60) return noteErr(res, 422, "invalid_name"), true;
      if (NOTE.folders.some((x) => x !== f && x.name.toLowerCase() === name.toLowerCase())) return noteErr(res, 409, "name_taken"), true;
      f.name = name;
      if (Number.isInteger(b.position)) {
        // the folder moves to that 0-based place in the order; the others shift (as B1)
        const order = [...NOTE.folders].sort((x, y) => x.position - y.position).filter((x) => x !== f);
        order.splice(Math.max(0, Math.min(b.position, order.length)), 0, f);
        order.forEach((x, i) => (x.position = i));
      }
      bumpNotes();
      return send(res, 200, { ...f, count: NOTE.notes.filter((n) => n.folder_id === f.id && !n.deleted_at).length }), true;
    }
    if (M === "DELETE") {
      if (f.system) return noteErr(res, 409, "system_folder"), true;
      const inside = NOTE.notes.filter((n) => n.folder_id === f.id);
      const to = url.searchParams.get("move_to");
      if (inside.length && !to) return noteErr(res, 409, "folder_not_empty"), true;
      if (to && !NOTE.folders.some((x) => x.id === to && x !== f)) return noteErr(res, 404, "folder_not_found"), true;
      inside.forEach((n) => (n.folder_id = to!));
      NOTE.folders = NOTE.folders.filter((x) => x !== f);
      bumpNotes();
      return send(res, 204), true;
    }
  }
  if (path === "/api/notes/trash/empty" && M === "POST") {
    const gone = NOTE.notes.filter((n) => n.deleted_at);
    NOTE.notes = NOTE.notes.filter((n) => !n.deleted_at);
    bumpNotes();
    return send(res, 200, { deleted: gone.length }), true;
  }
  if (path === "/api/notes/search" && M === "POST") {
    const q = String(b.q ?? "").trim();
    if (!q) return noteErr(res, 422, "empty_query"), true;
    const limit = Math.min(50, Number(b.limit ?? 20) || 20);
    return send(res, 200, { items: noteSearch(q, b.folder).slice(0, limit), next_cursor: null }), true;
  }
  // chats (before /api/notes/{id}, which would read "chats" as an id)
  if (path === "/api/notes/chats" && M === "GET") {
    const nid = url.searchParams.get("note_id"), fid = url.searchParams.get("folder");
    const all = url.searchParams.get("all") === "1"; // every workspace chat: all-notes and folder chats
    const scope = nid ? `n:${nid}` : `f:${fid}`;
    return send(res, 200, NOTE.chats.filter((c) => (all ? !c.note_id : chatScope(c) === scope)).sort((a, b2) => b2.updated_at.localeCompare(a.updated_at)).map((c) => chatView(c, false))), true;
  }
  if (path === "/api/notes/chats" && M === "POST") {
    if (b.note_id && !findNote(b.note_id)) return noteErr(res, 404, "note_not_found"), true;
    if (b.note_id && findNote(b.note_id)!.deleted_at) return noteErr(res, 409, "note_in_trash"), true;
    if (b.folder_id && !NOTE.folders.some((f) => f.id === b.folder_id)) return noteErr(res, 404, "folder_not_found"), true;
    const c: MChat = { id: `chat-${ulid()}`, note_id: b.note_id ?? null, folder_id: b.note_id ? null : b.folder_id ?? null, title: "New chat", updated_at: now(), messages: [] };
    // 50 kept per note and 50 for the workspace (folders count with it); the oldest is dropped
    const same = NOTE.chats.filter((x) => (c.note_id ? x.note_id === c.note_id : !x.note_id)).sort((a, b2) => b2.updated_at.localeCompare(a.updated_at));
    same.slice(49).forEach((x) => (NOTE.chats = NOTE.chats.filter((y) => y !== x)));
    NOTE.chats.push(c);
    bumpNotes();
    return send(res, 201, chatView(c, true)), true;
  }
  m = path.match(/^\/api\/notes\/chats\/([^/]+)(\/messages)?$/);
  if (m) {
    const c = NOTE.chats.find((x) => x.id === m![1]);
    if (!c) return noteErr(res, 404, "chat_not_found"), true;
    if (M === "GET" && !m[2]) return send(res, 200, chatView(c, true)), true;
    if (M === "DELETE" && !m[2]) {
      NOTE.chats = NOTE.chats.filter((x) => x !== c);
      bumpNotes();
      return send(res, 204), true;
    }
    if (M === "POST" && m[2]) {
      const text = String(b.text ?? "").trim();
      if (!text || text.length > 500) return noteErr(res, 422, "too_long"), true;
      if (c.note_id && findNote(c.note_id)?.deleted_at) return noteErr(res, 409, "note_in_trash"), true;
      if (c.messages.some((x) => x.status === "running" && Date.now() < x._ready)) return noteErr(res, 409, "running"), true;
      const meta = { model: null, engine: null, cloud: false, provider: null, created_at: now(), flags: [] };
      c.messages.push({ id: ulid(), role: "user", text, status: "done", citations: [], error: null, ...meta }, chatAnswer(c, text));
      if (c.title === "New chat") c.title = text.slice(0, 40);
      c.updated_at = now();
      bumpNotes();
      return send(res, 202, chatView(c, true)), true;
    }
  }
  if (path === "/api/notes" && M === "GET") {
    const q = (url.searchParams.get("q") ?? "").toLowerCase(), folder = url.searchParams.get("folder");
    const trash = url.searchParams.get("trash") === "1", pinned = url.searchParams.get("pinned") === "1";
    const limit = Math.min(100, Number(url.searchParams.get("limit") ?? 50) || 50), off = Number(url.searchParams.get("cursor") ?? 0) || 0;
    const all = NOTE.notes
      .filter((n) => !!n.deleted_at === trash && (!folder || n.folder_id === folder) && (!pinned || n.pinned) && (!q || (n.title + " " + n.body).toLowerCase().includes(q)))
      .sort((a, b2) => Number(b2.pinned) - Number(a.pinned) || b2.updated_at.localeCompare(a.updated_at));
    return send(res, 200, { items: all.slice(off, off + limit).map(noteItem), next_cursor: off + limit < all.length ? String(off + limit) : null }), true;
  }
  if (path === "/api/notes" && M === "POST") {
    const j = b.job_id ? S.jobs.find((x) => x.id === b.job_id) : undefined;
    if (b.job_id && !j) return noteErr(res, 404, "job_not_found"), true;
    const had = b.job_id ? NOTE.notes.find((n) => n.parts.includes(b.job_id)) : undefined;
    if (had) return send(res, 409, { error: "job has note", code: "job_has_note", detail: "job has note", note_id: had.id, in_trash: !!had.deleted_at }), true;
    if (String(b.title ?? "").length > 200 || String(b.body ?? "").length > 200_000) return noteErr(res, 413, "too_long"), true;
    if (b.folder_id !== undefined && !NOTE.folders.some((f) => f.id === b.folder_id)) return noteErr(res, 404, "folder_not_found"), true;
    const folder = NOTE.folders.some((f) => f.id === b.folder_id) ? b.folder_id : j ? (j.source === "upload" || j.source === "record" ? "meetings" : "videos") : "personal";
    const n: MNote = {
      id: `note-${ulid()}`, title: String(b.title ?? "").trim() || (j ? j.filename.replace(/\.[^.]+$/, "") : "Untitled note"), folder_id: folder, pinned: false,
      origin: j ? "job" : "manual", body: String(b.body ?? ""), created_at: now(), updated_at: now(), deleted_at: null, lang: (j?.language as "ar" | "en") ?? "en",
      parts: j ? [j.id] : [], recording_deleted_at: null, part_deleted_at: null, versions: [], summaries: {}, email: null,
    };
    NOTE.notes.push(n);
    bumpNotes();
    return send(res, 201, noteFull(n)), true;
  }
  m = path.match(/^\/api\/notes\/([^/]+)\/send$/);
  if (m && M === "POST") {
    // #92 a fake send: Slack posts (no link), GitHub creates every issue, Linear makes the first and fails the rest
    const n = findNote(m[1]);
    if (!n) return noteErr(res, 404, "note_not_found"), true;
    if (n.deleted_at) return noteErr(res, 409, "note_in_trash"), true;
    const c = CONN.list.find((x) => x.id === b.connector_id);
    if (!c) return noteErr(res, 404, "connector_not_found"), true;
    if (!c.enabled) return noteErr(res, 409, "connector_off"), true;
    if (CONN.sent.has(b.client_send_id)) return send(res, 200, CONN.sent.get(b.client_send_id)), true;
    const issues: { title: string; body: string }[] | null = Array.isArray(b.issues) ? b.issues : null;
    if (issues ? !issues.length || issues.length > 20 || b.items != null : typeof b.message !== "string" || !b.message.trim() || b.message.length > 4000) return noteErr(res, 422, "invalid"), true;
    await new Promise((r) => setTimeout(r, 900));
    const made = !issues ? 0 : c.kind === "linear" ? 1 : issues.length;
    const urls = Array.from({ length: made }, (_, i) => (c.kind === "linear" ? `https://example.com/linear/ENG-${88 + i}` : `https://example.com/acme/console/issues/${142 + i}`));
    const failed = issues ? issues.slice(made).map((_, i) => ({ index: made + i, code: i ? "not_attempted" : "send_failed" })) : [];
    const out = { status: failed.length ? "partial" : "sent", urls, failed };
    CONN.sent.set(b.client_send_id, out);
    n.sends = [{ connector_label: c.label, connector_kind: c.kind, target: b.target ?? "", kind: issues ? "issues" : "message", what: b.what ?? null, count: issues ? issues.length : b.items ?? 1, failed: failed.length, status: out.status, urls, at: now() }, ...(n.sends ?? [])].slice(0, 10);
    bumpNotes();
    return send(res, 200, out), true;
  }
  m = path.match(/^\/api\/notes\/([^/]+)(?:\/(restore|versions|summary|email|export|jobs|draft)(?:\/([^/]+)(?:\/(restore))?)?)?$/);
  if (!m) return false;
  const n = findNote(m[1]);
  if (!n) return noteErr(res, 404, "note_not_found"), true;
  const [, , sub, arg] = m;
  // Trash keeps the parts and is read-only: only GET, restore and delete are allowed
  if (n.deleted_at && sub !== "restore" && !(M === "GET" && (!sub || sub === "versions" || sub === "summary")) && !(!sub && M === "DELETE")) return noteErr(res, 409, "note_in_trash"), true;
  if (!sub) {
    if (M === "GET") return send(res, 200, noteFull(n)), true;
    if (M === "PATCH") {
      if (b.base_updated_at && b.base_updated_at !== n.updated_at) return send(res, 409, { error: "edited elsewhere", code: "edited_elsewhere", detail: "edited elsewhere", note: noteFull(n) }), true;
      if ("title" in b && (typeof b.title !== "string" || !b.title.trim())) return noteErr(res, 422, "invalid"), true;
      if ("body" in b && typeof b.body !== "string") return noteErr(res, 422, "invalid"), true;
      if ("pinned" in b && typeof b.pinned !== "boolean") return noteErr(res, 422, "invalid"), true;
      if (typeof b.title === "string" && b.title.length > 200) return noteErr(res, 413, "too_long"), true;
      if (b.folder_id !== undefined && !NOTE.folders.some((f) => f.id === b.folder_id)) return noteErr(res, 404, "folder_not_found"), true;
      if (typeof b.title === "string") n.title = b.title;
      if (typeof b.body === "string") {
        if (b.body.length > 200_000) return noteErr(res, 413, "too_long"), true;
        if (b.body !== n.body) n.versions = [{ n: (n.versions[0]?.n ?? 0) + 1, title: n.title, body: n.body, created_at: now() }, ...n.versions].slice(0, 20);
        if (b.body !== n.body) n.ai_draft = false;
        n.body = b.body;
      }
      if (typeof b.folder_id === "string") n.folder_id = b.folder_id;
      if (typeof b.pinned === "boolean") n.pinned = b.pinned;
      n.updated_at = now();
      bumpNotes();
      return send(res, 200, noteFull(n)), true;
    }
    if (M === "DELETE") {
      if (url.searchParams.get("forever") === "1") NOTE.notes = NOTE.notes.filter((x) => x !== n);
      else n.deleted_at = now();
      NOTE.chats = url.searchParams.get("forever") === "1" ? NOTE.chats.filter((c) => c.note_id !== n.id) : NOTE.chats;
      bumpNotes();
      return send(res, 204), true;
    }
  }
  if (sub === "restore" && M === "POST") {
    if (!n.deleted_at) return noteErr(res, 409, "not_in_trash"), true;
    n.deleted_at = null;
    bumpNotes();
    return send(res, 200, noteFull(n)), true;
  }
  if (sub === "versions" && !arg && M === "GET") return send(res, 200, n.versions.map((v) => ({ n: v.n, title: v.title, chars: v.body.length, created_at: v.created_at, label: v.label ?? null }))), true;
  if (sub === "versions" && arg && !m[4] && M === "GET") {
    const v = n.versions.find((x) => x.n === Number(arg));
    return v ? send(res, 200, { n: v.n, title: v.title, body: v.body, created_at: v.created_at }) : noteErr(res, 404, "version_not_found"), true;
  }
  if (sub === "versions" && m[4] === "restore" && M === "POST") {
    const v = n.versions.find((x) => x.n === Number(arg));
    if (!v) return noteErr(res, 404, "version_not_found"), true;
    n.versions = [{ n: (n.versions[0]?.n ?? 0) + 1, title: n.title, body: n.body, created_at: now() }, ...n.versions].slice(0, 20);
    n.title = v.title;
    n.body = v.body;
    n.ai_draft = false;
    n.updated_at = now();
    bumpNotes();
    return send(res, 200, noteFull(n)), true;
  }
  if (sub === "jobs" && arg && M === "DELETE") {
    if (!n.parts.includes(arg)) return noteErr(res, 404, "part_not_found"), true;
    n.parts = n.parts.filter((id) => id !== arg);
    n.updated_at = now();
    bumpNotes();
    if (!n.parts.length) {
      if (n.origin === "job" && !n.body) {
        NOTE.notes = NOTE.notes.filter((x) => x !== n);
        return send(res, 204), true;
      }
      n.recording_deleted_at = now();
    }
    return send(res, 200, noteFull(n)), true;
  }
  if (sub === "summary") {
    const lang = url.searchParams.get("lang") === "en" ? "en" : "auto";
    if (M === "POST") {
      const l = b.lang === "en" ? "en" : "auto";
      if (n.summaries[l] && sumStatus(n.summaries[l]!) === "running") return noteErr(res, 409, "running"), true;
      if (!n.body && !noteJobs(n).length) return noteErr(res, 422, "empty_note"), true;
      n.summaries[l] = { lang: l, at: Date.now(), parts: noteJobs(n).map((j) => j.id), body: n.body, marks: noteJobs(n).reduce((a, j) => a + (j.marks?.length ?? 0), 0) };
      setTimeout(bumpNotes, NOTE_WRITE_MS + 50);
      bumpNotes();
      return send(res, 202, noteSummary(n, l)), true;
    }
    if (M === "DELETE") {
      delete n.summaries[lang];
      bumpNotes();
      return send(res, 204), true;
    }
    const s = noteSummary(n, lang);
    return s ? send(res, 200, s) : noteErr(res, 404, "no_summary"), true;
  }
  if (sub === "email") {
    if (M === "POST") {
      const tone = b.tone === "casual" ? "casual" : "formal";
      const to: unknown[] = Array.isArray(b.to) ? b.to : [];
      if (to.length > 20 || to.some((a) => typeof a !== "string" || a.length > 254 || !/^[^\s<>,;@]+@[^\s<>,;@]+$/.test(a))) return noteErr(res, 422, "bad_recipient"), true;
      n.email = { at: Date.now(), tone, subject: `[sample] Follow-up: ${n.title.replace(" [sample]", "")}`, body: tone === "casual" ? "[sample] Hi, quick recap of what we agreed." : "[sample] Dear all, please find the recap of what we agreed.", edited: false, to: to as string[] };
      setTimeout(bumpNotes, NOTE_WRITE_MS + 50);
      bumpNotes();
      return send(res, 202, noteEmail(n)), true;
    }
    if (M === "PATCH" && n.email) {
      if (typeof b.subject === "string") n.email.subject = b.subject;
      if (typeof b.body === "string") n.email.body = b.body;
      n.email.edited = true;
      bumpNotes();
      return send(res, 200, noteEmail(n)), true;
    }
    return noteErr(res, 404, "no_email"), true;
  }
  if (sub === "draft" && M === "POST") {
    const voice = n.voice ?? (n.parts.length ? "found" : "not_diarized");
    if (voice !== "found") return send(res, 409, { error: "no owner voice", code: "no_owner_voice", detail: { reason: voice } }), true;
    if (draftRunning(n)) return noteErr(res, 409, "running"), true;
    n.draft = { at: Date.now(), failed: false, notes: 0, todos: 0, finished_at: null };
    const d = n.draft;
    setTimeout(() => {
      if (n.draft !== d) return;
      n.versions = [{ n: (n.versions[0]?.n ?? 0) + 1, title: n.title, body: n.body, created_at: now() }, ...n.versions].slice(0, 20);
      const label = n.body ? "ai_todos" as const : "ai_draft" as const;
      if (n.body) Object.assign(d, { todos: 2 }), (n.body += TODOS_EN);
      else Object.assign(d, { notes: 1, todos: 1 }), (n.body = DRAFT_BODY[n.lang === "ar" ? "ar" : "en"]), (n.ai_draft = true);
      n.versions = [{ n: n.versions[0].n + 1, title: n.title, body: n.body, created_at: now(), label }, ...n.versions].slice(0, 20);
      n.updated_at = d.finished_at = now();
      bumpNotes();
    }, NOTE_WRITE_MS);
    bumpNotes();
    return send(res, 202, noteDraft(n)), true;
  }
  if (sub === "export" && M === "POST") {
    const parts: string[] = Array.isArray(b.parts) ? b.parts : [];
    if (!parts.length) return noteErr(res, 422, "no_part"), true;
    const fmt = b.format === "pdf" || b.format === "html" ? b.format : "md";
    const text = `# ${n.title}\n\n${parts.includes("notes") ? n.body : ""}\n`;
    const stem = encodeURIComponent(n.title.replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-|-$/g, "") || "note");
    res.setHeader("Content-Disposition", `attachment; filename*=UTF-8''${stem}.${fmt}`);
    return fmt === "pdf" ? send(res, 200, Buffer.from("%PDF-1.4\n% [sample]\n"), "application/pdf") : send(res, 200, fmt === "html" ? `<!doctype html><meta charset=utf-8><title>${esc(n.title)}</title><pre>${esc(text)}</pre>` : text, fmt === "html" ? "text/html" : "text/markdown"), true;
  }
  return send(res, 405, { error: "method not allowed" }), true;
}

// ------------------------------------------------------------------ P5 #80 meetings, action items, calendars ([sample])
// /__mock/reset?meet=suggested|none (the Q4 job's meeting state) · ai=empty|nodoc (its action items) · cal=empty
// #80-16: /api/calendar/now is empty unless cal=one (in progress) | soon (starts in 4 min) | two (two overlap)
type MAtt = { id: string; name: string; email: string | null; is_self: boolean; is_organizer: boolean; invited: boolean; response: "accepted" | "tentative" | "declined" | "none" | null; attended: boolean | null; attended_sec: number | null; source: "calendar" | "apple" | "platform" | "manual"; speaker_key: string | null; talk_sec: number | null };
type MEv = { account_id: string; uid: string; starts_at: string; ends_at: string; title: string; platform: string | null; has_conference: boolean; all_day: boolean; attendees: { name: string; email: string | null }[] };
type MMeet = { id: string; job_id: string; title: string | null; starts_at: string | null; ends_at: string | null; platform: string | null; detected_app: string | null; match: string | null; event: { account_id: string; uid: string } | null; attendees: MAtt[]; imported: Record<string, string>; candidates?: MEv[] };
type MItem = { id: string; job_id: string; meeting_id: string | null; text: string; assignee_id: string | null; status: "open" | "done"; due: string | null; t_sec: number | null; origin: "manual" | "document" | "notes"; position: number; created_at: string; updated_at: string; done_at: string | null };
type MCal = { id: string; kind: "ics"; network: "internet" | "home"; label: string; account_hint: string; status: "ok" | "syncing" | "error"; last_sync: string | null; last_error: string | null; scopes: string[] };
const MEET = { v: 0, meetings: new Map<string, MMeet>(), items: [] as MItem[], cals: [] as MCal[], events: [] as MEv[], now: [] as MEv[], seq: 0, files: new Map<string, string>() };
const mid = (p: string) => `${p}_${(++MEET.seq).toString(36)}`;
const bumpMeet = () => emit("change", { topic: "meetings", v: ++MEET.v });
const bumpCals = () => emit("change", { topic: "calendars", v: ++MEET.v });
const att = (name: string, o: Partial<MAtt> = {}): MAtt => ({ id: mid("att"), name, email: `${name.split(" ")[0].toLowerCase()}@example.com`, is_self: false, is_organizer: false, invited: true, response: "accepted", attended: true, attended_sec: null, source: "calendar", speaker_key: null, talk_sec: null, ...o });

function seedMeetings(q: URLSearchParams) {
  MEET.meetings.clear();
  MEET.items = [];
  // S7: `?names=1` = both meetings already have an imported transcript file (the review / hints states)
  MEET.files.clear();
  if (q.get("names") === "1") ["01JMOCKMEET1", "01JMOCKMEET2"].forEach((id) => MEET.files.set(id, "Q4-launch-sync.vtt"));
  const now = Date.now(), H = 3600_000;
  const at = (j: Job | undefined, min: number) => iso(Date.parse(j?.recorded_at ?? iso(now)) + min * 60_000);
  MEET.cals = q.get("cal") === "empty" ? [] : [
    { id: "cal_personal", kind: "ics", network: "internet", label: "Personal", account_hint: "https://calendar.example.com/••••/basic.ics", status: "ok", last_sync: iso(now - 12 * 60_000), last_error: null, scopes: [] },
    { id: "cal_family", kind: "ics", network: "home", label: "Family (home server)", account_hint: "http://192.168.1.50:5232/••••/family.ics", status: "ok", last_sync: iso(now - 12 * 60_000), last_error: null, scopes: [] },
  ];
  const q4 = S.jobs.find((j) => j.id === "01JMOCKMEET1"), hp = S.jobs.find((j) => j.id === "01JMOCKMEET2");
  const people = [{ name: "Alex Example", email: "alex@example.com" }, { name: "Sam Sample", email: "sam@example.com" }, { name: "Riley Test", email: "riley@example.com" }, { name: "Jordan Demo", email: "jordan@example.com" }, { name: "Owner", email: "owner@example.com" }];
  MEET.events = [
    { account_id: "cal_personal", uid: "ev-q4", starts_at: at(q4, -2), ends_at: at(q4, 43), title: "Q4 launch sync", platform: "teams", has_conference: true, all_day: false, attendees: people },
    { account_id: "cal_personal", uid: "ev-design", starts_at: at(q4, 28), ends_at: at(q4, 58), title: "Design review", platform: "meet", has_conference: true, all_day: false, attendees: people.slice(0, 3) },
    { account_id: "cal_family", uid: "ev-dinner", starts_at: iso(now + 26 * H), ends_at: iso(now + 28 * H), title: "Family dinner", platform: null, has_conference: false, all_day: false, attendees: [] },
  ];
  const cn = q.get("cal"), MIN = 60_000;
  MEET.now = cn === "one" || cn === "two" ? [{ ...MEET.events[0], starts_at: iso(now - 10 * MIN), ends_at: iso(now + 35 * MIN) }] : cn === "soon" ? [{ ...MEET.events[0], starts_at: iso(now + 4 * MIN - 1000), ends_at: iso(now + 49 * MIN) }] : [];
  if (cn === "two") MEET.now.push({ ...MEET.events[1], starts_at: iso(now - 5 * MIN), ends_at: iso(now + 40 * MIN) });
  if (q4) {
    const st = q.get("meet");
    const m: MMeet = { id: "mtg_q4", job_id: q4.id, title: "Q4 launch sync", starts_at: MEET.events[0].starts_at, ends_at: MEET.events[0].ends_at, platform: "teams", detected_app: "Microsoft Teams", match: "auto", event: { account_id: "cal_personal", uid: "ev-q4" }, imported: {}, attendees: [
      att("Alex Example", { is_organizer: true, talk_sec: 552 }), att("Sam Sample", { talk_sec: 400 }), att("Owner", { is_self: true, email: "owner@example.com", talk_sec: 725 }),
      att("Riley Test", { talk_sec: 0 }), att("Jordan Demo", { response: "declined", attended: false }),
    ] };
    if (st === "suggested") Object.assign(m, { title: null, starts_at: null, ends_at: null, platform: null, match: "suggested", event: null, attendees: [], candidates: MEET.events.slice(0, 2) });
    if (st === "none") Object.assign(m, { title: null, starts_at: null, ends_at: null, platform: null, match: null, event: null, attendees: [] });
    MEET.meetings.set(q4.id, m);
    const ai = q.get("ai");
    q4.documents = ai === "nodoc" ? { status: "none", error: null, files: [], provider_label: null, model: null } : {
      status: "done", error: null, provider_label: "Claude", model: "claude-opus-5-5", doc_type: "notes", generated_at: iso(now - 20 * H),
      files: [{ kind: "srs", format: "html", name: "Meeting-Notes-Q4-launch-sync.html", url: `/api/jobs/${q4.id}/documents/Meeting-Notes-Q4-launch-sync.html`, host_path: "/Users/you/Downloads/whisper-asr/Meeting-Notes-Q4-launch-sync.html", title: "Q4 launch sync" }],
    };
    if (!ai && st !== "suggested" && st !== "none") MEET.items = q4Items(m, q4.id);
  }
  if (hp) MEET.meetings.set(hp.id, { id: "mtg_hp", job_id: hp.id, title: "Hiring panel prep", starts_at: hp.recorded_at ?? null, ends_at: null, platform: "teams", detected_app: "Microsoft Teams", match: "client", event: null, imported: {}, attendees: ["Alex Example", "Sam Sample", "Riley Test"].map((n) => att(n)).concat(att("Owner", { is_self: true })) });
}
/** The Q4 meeting's five [sample] items, as Meeting notes would give them (one said name kept as " (Morgan)"). */
function q4Items(m: MMeet | undefined, jobId: string): MItem[] {
  const now = Date.now(), H = 3600_000;
  const by = (n: string) => m?.attendees.find((a) => a.name === n)?.id ?? null;
  return [
        ["Send the revised launch checklist to the team", by("Alex Example"), "Fri 13 Nov", 1085, "open"],
        ["Book the venue for the customer preview", by("Owner"), "Tue 17 Nov", 366, "open"],
        ["Check the pricing page copy with legal", by("Sam Sample"), "Fri 13 Nov", 542, "open"],
        ["Ask about the beta numbers (Morgan)", null, null, 1452, "open"],
        ["Share the recording with Riley", by("Owner"), null, 1921, "done"],
  ].map(([text, who, due, t, s], i) => ({ id: mid("ai"), job_id: jobId, meeting_id: m?.id ?? null, text: text as string, assignee_id: who as string | null, status: s as "open" | "done", due: due as string | null, t_sec: t as number, origin: "document" as const, position: i, created_at: iso(now - 20 * H), updated_at: iso(now - 20 * H), done_at: s === "done" ? iso(now - 10 * H) : null }));
}
/** S7 ([sample]): the names proposal — fixed votes per P4 speaker, or a likely name per Others line without P4. */
function namesOf(j: Job) {
  const meet = MEET.meetings.get(j.id);
  const att = (n: string) => meet?.attendees.find((a) => a.name === n)?.id ?? null;
  const VOTES: Record<string, [string, number][]> = { s1: [["Alex Example", 0.78], ["Sam Sample", 0.22]], s2: [["Sam Sample", 0.64], ["Alex Example", 0.36]], s3: [["Alex Example", 0.41], ["Sam Sample", 0.33], ["Owner", 0.26]] };
  const mapping = spkList(j).map((sp) => {
    const v = VOTES[sp.key] ?? [];
    const row = { speaker_key: sp.key, label: sp.name, name: null as string | null, attendee_id: null as string | null, confidence: null as "high" | "unsure" | null, share: v[0]?.[1] ?? null, candidates: v.map(([name, share]) => ({ name, share })) };
    if (sp.key === "you") return { ...row, name: "Owner", attendee_id: att("Owner"), confidence: "high" as const, share: null, candidates: [] };
    if (v[0]?.[1] >= 0.6) return { ...row, name: v[0][0], attendee_id: att(v[0][0]), confidence: "high" as const };
    return { ...row, confidence: v.length ? ("unsure" as const) : null };
  });
  const lines = mapping.length ? [] : j.segments.filter((x) => x.speaker !== "you").map((x) => ({ idx: x.idx, name: x.idx % 4 === 3 ? "Sam Sample" : "Alex Example" }));
  const silent = (meet?.attendees ?? []).filter((a) => !a.is_self && a.response !== "declined" && !["Alex Example", "Sam Sample"].includes(a.name)).map((a) => ({ id: a.id, name: a.name }));
  return { entries: 212, names: ["Alex Example", "Owner", "Sam Sample"], offset_sec: -38, aligned: true, mapping, lines, silent };
}
function meetingSummary(jobId: string) {
  const m = MEET.meetings.get(jobId);
  return m ? { id: m.id, title: m.title, platform: m.platform, attendees: m.attendees.length, open_action_items: MEET.items.filter((i) => i.job_id === jobId && i.status === "open").length } : null;
}
const pubItem = (i: MItem) => ({ ...i, assignee_name: MEET.meetings.get(i.job_id)?.attendees.find((a) => a.id === i.assignee_id)?.name ?? null });
const merr = (res: ServerResponse, code: number, c: string, e: string) => (send(res, code, { error: e, detail: e, code: c }), true);

async function meetingRoutes(req: IncomingMessage, res: ServerResponse, url: URL, path: string, M: string): Promise<boolean> {
  if (path === "/api/calendars") {
    if (M === "GET") return send(res, 200, { accounts: MEET.cals }), true;
    const b = await readJson(req);
    const u = String(b.url ?? "").trim();
    if (!/^https?:\/\/[^/\s]+/.test(u)) return merr(res, 422, "invalid_url", "that is not a web address");
    if (!/\.ics(\?|$)/.test(u)) return merr(res, 422, "not_ics", "that address is not a calendar");
    const host = new URL(u).hostname;
    if (/^(127\.|localhost$|169\.254\.)/.test(host)) return merr(res, 422, "private_address", "that address is blocked");
    if (/^(10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(host) && b.network !== "home") return merr(res, 422, "private_address", "a private address needs a home-network link");
    if (/unreachable/.test(host)) return merr(res, 422, "unreachable", "could not reach that address");
    const hint = u.replace(/^(https?:\/\/[^/]+\/).*\/([^/]+)$/, "$1••••/$2");
    if (MEET.cals.some((c) => c.account_hint === hint)) return merr(res, 422, "duplicate", "that link is already added");
    const c: MCal = { id: mid("cal"), kind: "ics", network: b.network === "home" ? "home" : "internet", label: String(b.label ?? "").trim() || host, account_hint: hint, status: "ok", last_sync: iso(Date.now()), last_error: null, scopes: [] };
    MEET.cals.push(c);
    bumpCals();
    return send(res, 201, c), true;
  }
  let m = path.match(/^\/api\/calendars\/([^/]+)(\/sync)?$/);
  if (m) {
    const c = MEET.cals.find((x) => x.id === m![1]);
    if (!c) return merr(res, 404, "not_found", "calendar not found");
    if (m[2]) {
      c.status = "syncing";
      bumpCals();
      setTimeout(() => { c.status = "ok"; c.last_sync = iso(Date.now()); bumpCals(); }, 1500);
      return send(res, 202, { status: "syncing" }), true;
    }
    MEET.cals = MEET.cals.filter((x) => x !== c);
    bumpCals();
    return send(res, 204), true;
  }
  if (path === "/api/calendar/now") return send(res, 200, { items: MEET.now }), true;
  if (path === "/api/calendar/events") return send(res, 200, { items: MEET.cals.length ? MEET.events.filter((e) => MEET.cals.some((c) => c.id === e.account_id)) : [] }), true;
  m = path.match(/^\/api\/action-items\/([^/]+)$/);
  if (m) {
    const it = MEET.items.find((x) => x.id === m![1]);
    if (!it) return merr(res, 404, "action_item_not_found", "action item not found");
    if (M === "DELETE") {
      MEET.items = MEET.items.filter((x) => x !== it);
      bumpMeet();
      return send(res, 204), true;
    }
    const b = await readJson(req);
    for (const k of ["text", "assignee_id", "due"] as const) if (k in b) (it as Record<string, unknown>)[k] = b[k];
    if (b.status === "open" || b.status === "done") Object.assign(it, { status: b.status, done_at: b.status === "done" ? iso(Date.now()) : null });
    it.updated_at = iso(Date.now());
    bumpMeet();
    return send(res, 200, pubItem(it)), true;
  }
  if (path === "/api/action-items") return send(res, 200, { items: MEET.items.map(pubItem), next_cursor: null }), true;
  m = path.match(/^\/api\/jobs\/([^/]+)\/(meeting|action-items)(?:\/(.+))?$/);
  if (!m) return false;
  const j = S.jobs.find((x) => x.id === m![1]);
  if (!j) return merr(res, 404, "job_not_found", "job not found");
  const meet = MEET.meetings.get(j.id);
  const pubMeet = (x: MMeet) => (x.match === "suggested" ? x : { ...x, candidates: undefined });
  if (m[2] === "meeting" && !m[3]) {
    if (M === "GET") return meet ? (send(res, 200, pubMeet(meet)), true) : merr(res, 404, "meeting_not_found", "this recording has no meeting");
    if (M === "DELETE") {
      MEET.meetings.delete(j.id);
      MEET.items.forEach((i) => i.job_id === j.id && (i.assignee_id = null));
      bumpMeet();
      return send(res, 204), true;
    }
    const b = await readJson(req);
    const x: MMeet = meet ?? { id: mid("mtg"), job_id: j.id, title: null, starts_at: null, ends_at: null, platform: null, detected_app: null, match: null, event: null, attendees: [], imported: {} };
    if (b.event) {
      const ev = MEET.events.find((e) => e.account_id === b.event.account_id && e.uid === b.event.uid);
      if (!ev) return merr(res, 404, "event_not_found", "that event is not in the calendar cache");
      Object.assign(x, { title: ev.title, starts_at: ev.starts_at, ends_at: ev.ends_at, platform: ev.platform, match: "manual", event: { account_id: ev.account_id, uid: ev.uid }, candidates: undefined,
        attendees: [...ev.attendees.map((p) => att(p.name, { email: p.email, is_self: p.email === "owner@example.com" })), ...x.attendees.filter((a) => a.source === "manual")] });
    }
    if (typeof b.title === "string") Object.assign(x, { title: b.title, match: "manual" });
    MEET.meetings.set(j.id, x);
    bumpMeet();
    return send(res, 200, pubMeet(x)), true;
  }
  if (m[2] === "meeting" && m[3] === "attendees" && M === "POST") {
    if (!meet) return merr(res, 404, "meeting_not_found", "this recording has no meeting");
    const b = await readJson(req);
    const a = att(String(b.name ?? "").trim(), { email: b.email ?? null, source: "manual", invited: false, response: null, attended: true });
    meet.attendees.push(a);
    bumpMeet();
    return send(res, 201, a), true;
  }
  // S7 #80-12 / #80-11 ([sample]): the mock can't read files; a name with "notes" has no speaker names.
  if (m[2] === "meeting" && m[3] === "transcript-file" && M === "POST") {
    const f = multipart(await readBody(req), String(req.headers["content-type"] ?? "")).file;
    if (!f?.filename) return merr(res, 422, "invalid", "no file part");
    if (f.size > 10 * 1024 * 1024) return merr(res, 413, "upload_refused", "the file is over 10 MB");
    if (!/\.(vtt|docx|txt)$/i.test(f.filename)) return merr(res, 422, "bad_type", "not a .vtt, .docx or .txt file");
    if (/notes/i.test(f.filename)) return merr(res, 422, "no_names", "the file has no speaker names with times");
    if (!meet) MEET.meetings.set(j.id, { id: mid("mtg"), job_id: j.id, title: null, starts_at: null, ends_at: null, platform: null, detected_app: null, match: null, event: null, attendees: [], imported: {} });
    MEET.meetings.get(j.id)!.imported.transcript = iso(Date.now());
    MEET.files.set(j.id, f.filename);
    bumpMeet();
    return send(res, 200, namesOf(j)), true;
  }
  if (m[2] === "meeting" && m[3] === "names" && M === "GET") {
    if (!MEET.files.has(j.id)) return merr(res, 404, "no_transcript", "no transcript file was imported for this recording");
    return send(res, 200, namesOf(j)), true;
  }
  if (m[2] === "meeting" && m[3] === "names/apply" && M === "POST") {
    if (!j._spk?.length) return merr(res, 409, "speakers_missing", "this recording has no speakers");
    const rows: { speaker_key: string; name?: string | null; attendee_id?: string }[] = (await readJson(req)).mapping ?? [];
    if (rows.some((r) => !j._spk!.some((s) => s.key === r.speaker_key))) return merr(res, 404, "speaker_not_found", "speaker not found");
    const applied = rows.map((r) => {
      const s = j._spk!.find((x) => x.key === r.speaker_key)!;
      const prev = s.label;
      s.label = (r.attendee_id ? meet?.attendees.find((a) => a.id === r.attendee_id)?.name : r.name) ?? null;
      return { speaker_key: s.key, name: s.label, previous_label: prev };
    });
    spkChanged(j);
    bumpMeet();
    return send(res, 200, { applied }), true;
  }
  if (m[2] === "action-items" && !m[3]) {
    if (M === "GET") return send(res, 200, { items: MEET.items.filter((i) => i.job_id === j.id).map(pubItem) }), true;
    const b = await readJson(req);
    const now = iso(Date.now());
    const it: MItem = { id: mid("ai"), job_id: j.id, meeting_id: meet?.id ?? null, text: String(b.text ?? "").trim(), assignee_id: b.assignee_id ?? null, status: "open", due: b.due ?? null, t_sec: b.t_sec ?? null, origin: "manual", position: MEET.items.length, created_at: now, updated_at: now, done_at: null };
    MEET.items.push(it);
    bumpMeet();
    return send(res, 201, pubItem(it)), true;
  }
  if (m[2] === "action-items" && m[3] === "extract") {
    if (j.documents.doc_type !== "notes" || j.documents.status !== "done") return merr(res, 409, "no_document", "this recording has no Meeting Notes document");
    const kept = MEET.items.filter((i) => i.job_id === j.id).length;
    if (!kept) MEET.items.push(...q4Items(meet, j.id));
    bumpMeet();
    return send(res, 200, { added: kept ? 0 : 5, kept, items: MEET.items.filter((i) => i.job_id === j.id).map(pubItem) }), true;
  }
  return send(res, 405, { error: "method not allowed" }), true;
}
