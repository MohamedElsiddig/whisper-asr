const pad = (n: number, w = 2) => String(Math.floor(n)).padStart(w, "0");

/** Player clock: 0:04, 12:30, 1:02:03 */
export function fmtClock(sec: number | null | undefined): string {
  if (sec == null || !isFinite(sec) || sec < 0) sec = 0;
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = Math.floor(sec % 60);
  return h ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

/** Segment chip: 00:04, 12:30, 1:02:03 */
export function fmtChip(sec: number): string {
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = Math.floor(sec % 60);
  return h ? `${h}:${pad(m)}:${pad(s)}` : `${pad(m)}:${pad(s)}`;
}

/** Audio length in tables: 26:14.7, 00:20.0, 1:02:03.4 */
export function fmtAudio(sec: number | null | undefined): string {
  if (sec == null || !isFinite(sec)) return "—";
  const tenths = Math.round(sec * 10);
  const h = Math.floor(tenths / 36000), m = Math.floor((tenths % 36000) / 600), s = (tenths % 600) / 10;
  const ss = s.toFixed(1).padStart(4, "0");
  return h ? `${h}:${pad(m)}:${ss}` : `${pad(m)}:${ss}`;
}

export function fmtSpeed(x: number | null | undefined): string {
  return x == null || !isFinite(x) ? "—" : `${x.toFixed(1)}×`;
}

export function fmtSec(sec: number | null | undefined, digits = 1): string {
  return sec == null || !isFinite(sec) ? "—" : sec.toFixed(digits);
}

/** 1 h 04 m · 12 m · 2 d 03 h · <1 m */
export function fmtUptime(sec: number | null | undefined): string {
  if (sec == null || !isFinite(sec)) return "—";
  const d = Math.floor(sec / 86400), h = Math.floor((sec % 86400) / 3600), m = Math.floor((sec % 3600) / 60);
  if (d) return `${d} d ${pad(h)} h`;
  if (h) return `${h} h ${pad(m)} m`;
  if (m) return `${m} m`;
  return "<1 m";
}

export function fmtGB(bytes: number | null | undefined, digits = 1): string {
  if (bytes == null || !isFinite(bytes)) return "—";
  return (bytes / 1024 ** 3).toFixed(digits);
}

export function fmtBytes(b: number | null | undefined): string {
  if (b == null || !isFinite(b)) return "—";
  if (b < 1024) return `${b} B`;
  if (b < 1024 ** 2) return `${(b / 1024).toFixed(0)} KB`;
  if (b < 1024 ** 3) return `${(b / 1024 ** 2).toFixed(1)} MB`;
  return `${(b / 1024 ** 3).toFixed(2)} GB`;
}

export function relTime(iso: string | null | undefined, now = Date.now()): string {
  if (!iso) return "—";
  const t = Date.parse(iso);
  if (!isFinite(t)) return "—";
  const s = Math.max(0, Math.round((now - t) / 1000));
  if (s < 5) return "just now";
  if (s < 60) return `${s} s ago`;
  const m = Math.round(s / 60);
  if (m < 60) return `${m} min ago`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h} h ago`;
  return fmtDate(iso);
}

export function fmtTimeHM(iso: string): string {
  const d = new Date(iso);
  return isNaN(+d) ? "—" : `${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
export function fmtDate(iso: string): string {
  const d = new Date(iso);
  return isNaN(+d) ? "—" : `${d.getDate()} ${MONTHS[d.getMonth()]} ${fmtTimeHM(iso)}`;
}

const LANGS: Record<string, string> = { ar: "Arabic", en: "English", auto: "Auto" };
let names: Intl.DisplayNames | null | undefined;
/** Phone pass (2 Nov): a language code as its English name ("nn" → "Norwegian Nynorsk"); unknown → upper-cased. */
export function langLabel(code: string): string {
  if (LANGS[code]) return LANGS[code];
  if (names === undefined) {
    try {
      names = new Intl.DisplayNames(["en"], { type: "language", fallback: "none" });
    } catch {
      names = null;
    }
  }
  try {
    const n = names?.of(code);
    if (n && n.toLowerCase() !== code.toLowerCase()) return n;
  } catch {
    /* not a valid BCP 47 tag */
  }
  return code.toUpperCase();
}
export function langName(code: string | null | undefined): string {
  if (!code) return "—";
  return `${langLabel(code)} (${code})`;
}

export function plural(n: number, one: string, many = one + "s"): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** Engine part of the runtime string: "metal · mlx" → "mlx" */
export function engineOf(runtime: string | undefined): string {
  if (!runtime) return "mlx";
  const parts = runtime.split("·").map((s) => s.trim()).filter(Boolean);
  return parts[parts.length - 1] ?? runtime;
}

/** "Apple M5 Max" → "M5 Max" */
export function shortDevice(device: string | undefined): string {
  return (device || "").replace(/^Apple\s+/i, "") || "this machine";
}

type Spk = "you" | "others" | null | undefined;
export const speakerName = (s: Spk) => (s === "you" ? "You" : s === "others" ? "Others" : "");

type CopySeg = { text: string; speaker?: Spk; speaker_name?: string };
/** P4: a diarized line carries its display name; otherwise the call channel's ("You" / "Others"). */
const whoOf = (s: CopySeg) => s.speaker_name || speakerName(s.speaker);

/** Plain copy; a line with a speaker gets "Sara: " / "You: " at each speaker change (same as the txt export). */
export function transcriptText(segments: CopySeg[]): string {
  let prev = "";
  return segments
    .map((s) => {
      const who = whoOf(s);
      const tag = who && who !== prev ? `${who}: ` : "";
      prev = who;
      return tag + s.text.trim();
    })
    .join("\n");
}

export function transcriptWithTimestamps(segments: (CopySeg & { start: number })[]): string {
  return segments.map((s) => `[${fmtChip(s.start)}] ${whoOf(s) ? `${whoOf(s)}: ` : ""}${s.text.trim()}`).join("\n");
}

/** Upload limit from Health.limits.max_upload_mb: 5120 → "5 GB", 200 → "200 MB". */
export function fmtLimit(mb: number): string {
  if (mb >= 1024) {
    const gb = mb / 1024;
    return `${Number.isInteger(gb) ? gb : gb.toFixed(1)} GB`;
  }
  return `${mb} MB`;
}

/**
 * Pair of sizes in the same unit: "1.2 / 3.4 GB", "382 / 1024 MB". `si`: 1000-based like the Voices rows' sizes (`diskSize`: "401 MB"), so progress and size agree;
 * the default stays 1024-based for the other callers.
 */
export function fmtProgressBytes(done: number, total: number, si = false): string {
  if (si) {
    if (total >= 1e9) return `${(done / 1e9).toFixed(1)} / ${(total / 1e9).toFixed(1)} GB`;
    if (total >= 1e8) return `${Math.round(done / 1e6)} / ${Math.round(total / 1e6)} MB`;
    return `${(done / 1e6).toFixed(2)} / ${(total / 1e6).toFixed(2)} MB`;
  }
  if (total >= 1024 ** 3) return `${(done / 1024 ** 3).toFixed(1)} / ${(total / 1024 ** 3).toFixed(1)} GB`;
  if (total >= 1024 ** 2) return `${Math.round(done / 1024 ** 2)} / ${Math.round(total / 1024 ** 2)} MB`;
  return `${Math.round(done / 1024)} / ${Math.round(total / 1024)} KB`;
}

export function fmtLeft(sec: number | null | undefined): string {
  if (sec == null || !isFinite(sec)) return "";
  if (sec < 60) return `${Math.max(1, Math.round(sec))} s left`;
  if (sec < 3600) return `${Math.round(sec / 60)} min left`;
  return `${(sec / 3600).toFixed(1)} h left`;
}

/** Context window: 1000000 → "1M ctx", 200000 → "200K ctx". */
export function fmtCtx(n: number | null | undefined): string {
  if (!n) return "";
  if (n >= 1_000_000) return `${+(n / 1_000_000).toFixed(1)}M ctx`;
  return `${Math.round(n / 1000)}K ctx`;
}

/** Muted note when the retention sweep removed a job's audio. */
export function audioDeletedNote(retentionDays: number | null | undefined): string {
  if (retentionDays === 0) return "audio deleted after transcription";
  if (retentionDays == null) return "audio deleted";
  return `audio deleted after ${plural(retentionDays, "day")}`;
}

/** "3 audio files and 12 transcripts" */
export function deletionSummary(w: { audio: number; transcripts: number; documents: number }): string {
  const parts = [
    w.audio ? plural(w.audio, "audio file") : "",
    w.transcripts ? plural(w.transcripts, "transcript") : "",
    w.documents ? plural(w.documents, "document") : "",
  ].filter(Boolean);
  return parts.length <= 1 ? parts.join("") : `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}`;
}

/** Language for job meta and History (decision 2a): "Arabic (auto-detected)", "Arabic (ar)", "detecting language…". */
export function jobLanguage(j: { language: string | null; language_source?: "detected" | "chosen" | "model" | null; language_confidence?: "unsure" | null; language_req: string; status: string; segment_count?: number }): string {
  // Phone pass (2 Nov): a finished job with no speech has no language worth naming.
  if (j.status === "done" && j.segment_count === 0) return "No speech";
  // Change 36: a link still downloading shows the language that was requested ("Auto"), not "—".
  if (j.status === "fetching" && !j.language) return j.language_req === "auto" ? "Auto" : langName(j.language_req);
  if (j.language) {
    // Bug batch: the backend marks an Auto vote that fell back (default language / ar-en lean) as "unsure".
    // #68: Auto on Turbo · Arabic dialects is Arabic by the model (nothing was detected).
    if (j.language_source === "model") return `${langLabel(j.language)} (set by the model)`;
    if (j.language_source === "detected") return `${langLabel(j.language)} (auto-detected)${j.language_confidence === "unsure" ? " · unsure" : ""}`;
    return langName(j.language);
  }
  if (j.language_req === "auto") return j.status === "running" ? "detecting language…" : j.status === "queued" ? "auto language" : "—";
  return langName(j.language_req);
}
