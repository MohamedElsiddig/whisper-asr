/**
 * P3.8 · S4 (change 36, approved): transcribe from a link.
 *
 * One place for the link rules the dialog and the job card share: what counts as a link, which site it
 * belongs to, the approximate-size format, and the error copy (the table in
 * `design/whisper-ui/mockups/p38-import.md` §5). The backend sends a `code`; the words are ours.
 */
import type { Job, LinkErrorCode, LinkPreview } from "../api/types";

/** Caps drawn in the mockup; `settings.import_max_minutes` / `import_max_mb` override them. */
export const LINK_MAX_MINUTES = 180;
export const LINK_MAX_MB = 1024;

/** "3 h" for the Settings hint, "90 min" when it isn't whole hours. */
export function hoursLabel(minutes: number): string {
  return minutes % 60 === 0 ? `${minutes / 60} h` : `${minutes} min`;
}
/** "1 GB" for the Settings hint, "500 MB" when it isn't whole GB. */
export function sizeLabel(mb: number): string {
  return mb % 1024 === 0 ? `${mb / 1024} GB` : `${mb} MB`;
}
/** The error copy spells the cap out: "3 hours", "90 minutes". */
function limitHours(minutes: number): string {
  return minutes % 60 === 0 ? `${minutes / 60} hours` : `${minutes} minutes`;
}
function limitSize(mb: number): string {
  return mb % 1024 === 0 ? `${mb / 1024} GB` : `${mb} MB`;
}

/** Direct audio files are named as such in the preview, with an exact size. */
const DIRECT_RE = /\.(mp3|m4a|aac|wav|flac|ogg|oga|opus|weba)$/i;

/**
 * The field's own check, made before any request: http(s) and a dotted host — the same schemes the backend
 * fetches. Anything else is not a link, and only then does the copy ask for "https://".
 */
export function looksLikeUrl(raw: string): boolean {
  const s = raw.trim();
  if (!s || /\s/.test(s)) return false;
  let u: URL;
  try {
    u = new URL(s);
  } catch {
    return false;
  }
  return (u.protocol === "https:" || u.protocol === "http:") && u.hostname.includes(".");
}

/** "www.youtube.com" → "youtube.com"; "" for something that isn't a URL. */
export function hostLabel(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./i, "");
  } catch {
    return "";
  }
}

export function isDirectAudio(url: string): boolean {
  try {
    return DIRECT_RE.test(new URL(url).pathname);
  } catch {
    return false;
  }
}

/** "YouTube" · "Vimeo" · "SoundCloud" · "Direct audio" · the host for anything else. */
export function siteLabel(url: string): string {
  const host = hostLabel(url).toLowerCase();
  if (!host) return "";
  if (host === "youtu.be" || host === "youtube.com" || host.endsWith(".youtube.com") || host.endsWith("youtube-nocookie.com")) return "YouTube";
  if (host === "vimeo.com" || host.endsWith(".vimeo.com")) return "Vimeo";
  if (host === "soundcloud.com" || host.endsWith(".soundcloud.com")) return "SoundCloud";
  if (isDirectAudio(url)) return "Direct audio";
  return hostLabel(url);
}

/** "~44 MB", "1.6 GB"; `exact` drops the tilde for a direct file's real size. */
export function fmtApprox(bytes: number | null | undefined, exact = false): string {
  if (bytes == null || !isFinite(bytes) || bytes <= 0) return "";
  const gb = bytes / 1024 ** 3;
  const text = gb >= 1 ? `${+(Math.round(gb * 10) / 10)} GB` : `${Math.max(1, Math.round(bytes / 1024 ** 2))} MB`;
  return exact ? text : `~${text}`;
}

/** "4 h 12 min", "1 h", "52 min" — the "too long" copy names the length it saw. */
export function fmtSpan(sec: number): string {
  const h = Math.floor(sec / 3600);
  const m = Math.round((sec % 3600) / 60);
  if (!h) return `${m} min`;
  return m ? `${h} h ${m} min` : `${h} h`;
}

/** Download progress as a whole percentage, from the fetch fields (falling back to `progress`). */
export function fetchPct(job: Pick<Job, "fetch_progress" | "progress">): number {
  const p = job.fetch_progress ?? job.progress ?? 0;
  return Math.round(Math.min(1, Math.max(0, p)) * 100);
}

export const isLinkJob = (job: Pick<Job, "source">) => job.source === "link";

/** The site line on a fetching job: the host where a worker name sits, else the backend's label. */
export function linkSite(job: Pick<Job, "site" | "source_url">): string {
  return hostLabel(job.source_url ?? "") || job.site?.trim() || "";
}

/**
 * Bot checks, dropped connections and a busy import queue are worth another try; a removed video, a 4-hour
 * talk or link import switched off in Settings is not.
 */
const RETRYABLE: LinkErrorCode[] = ["bot_check", "network", "too_many"];
export const isRetryable = (code: LinkErrorCode): boolean => RETRYABLE.includes(code);

/** Backend spellings (and a few likely aliases) → one code the copy map knows. */
const ALIASES: Record<string, LinkErrorCode> = {
  invalid_url: "invalid_url",
  invalid: "invalid_url",
  bad_url: "invalid_url",
  unsupported: "unsupported",
  no_audio_at_link: "unsupported",
  removed: "removed",
  private: "removed",
  not_found: "removed",
  signin_required: "signin_required",
  login_required: "signin_required",
  needs_signin: "signin_required",
  bot_check: "bot_check",
  bot: "bot_check",
  captcha: "bot_check",
  too_long: "too_long",
  duration_too_long: "too_long",
  too_large: "too_large",
  file_too_large: "too_large",
  size_too_large: "too_large",
  no_audio: "no_audio",
  no_audio_track: "no_audio",
  network: "network",
  unreachable: "network",
  timeout: "network",
  network_error: "network",
  link_disabled: "link_disabled",
  import_disabled: "link_disabled",
  link_import_disabled: "link_disabled",
  too_many: "too_many",
  too_many_downloads: "too_many",
  no_space: "no_space",
  no_disk_space: "no_space",
  disk_full: "no_space",
  url_too_long: "url_too_long",
  unavailable: "unavailable",
  ytdlp_missing: "unavailable",
};

/**
 * The status is the fallback when the body carries no code: the app's own refusals (403 import off, 429 too
 * many fetches, 507 no space, 503 no yt-dlp) and FastAPI's validation 422 (an over-long URL) all arrive that
 * way. Never show the raw sentence — pick the copy the dialog already has.
 */
const BY_STATUS: Record<number, LinkErrorCode> = {
  403: "link_disabled",
  413: "too_large",
  429: "too_many",
  503: "unavailable",
  507: "no_space",
};

export function codeForStatus(status: number, code: LinkErrorCode, detail = ""): LinkErrorCode {
  if (code !== "unknown") return code;
  // FastAPI's own 422 (Pydantic) on this endpoint is the URL field: over MAX_URL_CHARS, or not a URL at all.
  if (status === 422) return /string_too_long|at most \d+ characters/i.test(detail) ? "url_too_long" : "invalid_url";
  return BY_STATUS[status] ?? "unknown";
}

export function linkCode(raw: string | null | undefined): LinkErrorCode {
  const k = String(raw ?? "").trim().toLowerCase();
  return ALIASES[k] ?? "unknown";
}

export interface LinkErrorCtx {
  /** The length the backend saw (seconds), for "That's 4 h 12 min." */
  durationSec?: number | null;
  /** The same, already worded by the backend ("4 h 12 min") when it only sent prose. */
  durationText?: string;
  /** The size it saw, for "That file is about 1.6 GB." */
  bytes?: number | null;
  /** The same, already worded by the backend ("1.6 GB"). */
  sizeText?: string;
  /** The site label, for "Couldn't reach YouTube." */
  site?: string | null;
  maxMinutes?: number;
  maxMb?: number;
}

/**
 * The backend's error body carries only prose for the two measured refusals ("That's 4 h 12 min. Links are
 * limited to 3 hours…"). Read the measurement out of it so the approved sentence keeps its number instead of
 * falling back to the bare cap. Anything else returns nothing — never invent a number.
 */
export function measuredFromMessage(code: LinkErrorCode, message: string): { durationText?: string; sizeText?: string } {
  const text = (message ?? "").trim();
  if (code === "too_long") {
    const m = /^That(?:’|')s (.+?)\. Links are limited/i.exec(text);
    if (m) return { durationText: m[1] };
  }
  if (code === "too_large") {
    const m = /^That file is about (.+?)\. Links are limited/i.exec(text);
    if (m) return { sizeText: m[1] };
  }
  return {};
}

/**
 * The approved copy (mockup §5), verbatim. Numbers are filled in when the backend sends them; without
 * them the sentence keeps the cap and drops the measurement rather than inventing one.
 */
export function errorCopy(code: LinkErrorCode, ctx: LinkErrorCtx = {}): string {
  const maxMinutes = ctx.maxMinutes ?? LINK_MAX_MINUTES;
  const maxMb = ctx.maxMb ?? LINK_MAX_MB;
  switch (code) {
    case "invalid_url":
      return "That doesn’t look like a link. Paste the whole address, starting with https://";
    case "unsupported":
      return "No audio at that link. Try a YouTube, Vimeo or SoundCloud page, or a direct audio file.";
    case "removed":
      return "This video is private or has been removed.";
    case "signin_required":
      return "This one needs a signed-in account, and sign-in isn’t supported. Download the file and upload it instead.";
    case "bot_check":
      return "YouTube is asking this machine to confirm it isn’t a bot. Try again in a few minutes — a newer yt-dlp usually fixes it.";
    case "too_long": {
      const len = ctx.durationText || (ctx.durationSec ? fmtSpan(ctx.durationSec) : "");
      return len
        ? `That’s ${len}. Links are limited to ${limitHours(maxMinutes)} — download the file and upload it instead.`
        : `Links are limited to ${limitHours(maxMinutes)} — download the file and upload it instead.`;
    }
    case "too_large": {
      const size = ctx.sizeText || (ctx.bytes ? fmtApprox(ctx.bytes, true) : "");
      return size
        ? `That file is about ${size}. Links are limited to ${limitSize(maxMb)} — download it and upload it instead.`
        : `Links are limited to ${limitSize(maxMb)} — download it and upload it instead.`;
    }
    case "no_audio":
      return "This video has no audio track.";
    case "network":
      return `Couldn’t reach ${ctx.site || "the site"}. Check this machine’s connection and try again.`;
    case "link_disabled":
      return "Link import is off. Turn it on in Settings → Storage & access, then try again.";
    case "too_many":
      return "Downloads are already running. Wait for one to finish, then try again.";
    case "no_space":
      return "Not enough free disk space for this download. Free some space or delete old jobs, then try again.";
    case "url_too_long":
      return "That link is too long to fetch. Paste the video’s page address instead.";
    case "unavailable":
      return "Link import isn’t available on this machine. Check that the app was set up with yt-dlp, then try again.";
    default:
      return "That link couldn’t be used. Try another one.";
  }
}

const num = (v: unknown): number | null => (typeof v === "number" && isFinite(v) ? v : null);

/**
 * `GET /api/link/resolve` → the preview. Field names are read defensively (the endpoint is landing in
 * parallel), and anything missing falls back to what the URL itself says.
 */
export function normalisePreview(raw: unknown, url: string): LinkPreview {
  const b = (raw ?? {}) as Record<string, unknown>;
  const title = typeof b.title === "string" && b.title.trim() ? b.title.trim() : "";
  return {
    site: (typeof b.site === "string" && b.site.trim()) || siteLabel(url),
    title: title || hostLabel(url),
    duration_sec: num(b.duration_sec ?? b.duration),
    bytes_approx: num(b.bytes_approx ?? b.bytes ?? b.size_bytes ?? b.filesize),
    audio: b.audio !== false,
  };
}

/** The preview's meta line: "48:12 · ~44 MB" (a direct file shows its exact size). */
export function previewMeta(p: LinkPreview, url: string): string {
  const parts: string[] = [];
  if (p.duration_sec != null) parts.push(fmtClock(p.duration_sec));
  const size = fmtApprox(p.bytes_approx, isDirectAudio(url));
  if (size) parts.push(size);
  return parts.join(" · ");
}

/** Local clock without importing lib/format (kept here so the copy map is testable on its own). */
function fmtClock(sec: number): string {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const pad = (n: number) => String(n).padStart(2, "0");
  return h ? `${h}:${pad(m)}:${pad(s % 60)}` : `${m}:${pad(s % 60)}`;
}
