import { ApiError } from "../api/client";
import type { Attendee, CalendarEvent, Job, JobMeeting, Meeting, NameRow, NamesProposal, Platform } from "../api/types";
import { fmtClock, fmtTimeHM, plural } from "./format";

/** P5 (#80-10 B, #80-13 A, #80-14, #80-8): the words the meeting, action item and calendar UI share. */

const SHORT: Record<Platform, string> = { teams: "Teams", meet: "Google Meet", zoom: "Zoom", webex: "Webex", facetime: "FaceTime", other: "Other" };
export const platformLabel = (p: Platform | null | undefined, long = false): string | null =>
  !p ? null : long && p === "teams" ? "Microsoft Teams" : SHORT[p] ?? null;

/** The error body's `code` (`meeting_not_found`, `no_document`, `not_ics`…), or null. */
export const codeOf = (e: unknown): string | null => (e instanceof ApiError ? ((e.body as { code?: unknown } | null)?.code as string) ?? null : null);

export const initials = (name: string, self = false): string =>
  self ? "Me" : name.trim().split(/\s+/).slice(0, 2).map((w) => w[0]?.toUpperCase() ?? "").join("") || "?";
/** A steady avatar hue per name (initials carry the meaning; the colour only tells chips apart). */
export const hueOf = (name: string): number => [...name].reduce((h, c) => (h * 31 + c.charCodeAt(0)) % 360, 7);

/** The chip's small word: talk time, `silent` (there but never spoke) or `declined` (struck through too). */
export function attendeeNote(a: Attendee): { note: string | null; cls: "" | "silent" | "off" } {
  if (a.response === "declined" && !a.attended) return { note: "declined", cls: "off" };
  if (a.talk_sec != null && a.talk_sec > 0) return { note: fmtClock(a.talk_sec), cls: "" };
  if (a.attended || a.talk_sec === 0) return { note: "silent", cls: "silent" };
  return { note: null, cls: "" };
}
export const attendeeName = (a: Attendee) => (a.is_self ? "You" : a.name);

const DAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
/** "Tue 10 Nov" (local time). */
export const dayLabel = (iso: string): string => {
  const d = new Date(iso);
  return isNaN(+d) ? "—" : `${DAYS[d.getDay()]} ${d.getDate()} ${MON[d.getMonth()]}`;
};
export const hmRange = (a: string, b: string | null) => (b ? `${fmtTimeHM(a)}–${fmtTimeHM(b)}` : fmtTimeHM(a));

/** The recording's own span from `recorded_at` + its length; null when the client sent no start time. */
function recSpan(job: Pick<Job, "recorded_at" | "audio_sec">): [number, number] | null {
  const t = job.recorded_at ? Date.parse(job.recorded_at) : NaN;
  if (!isFinite(t) || !job.audio_sec) return null;
  return [t, t + job.audio_sec * 1000];
}

/** "Tue 10 Nov · 10:00–10:45 (recording 10:02–10:41)". */
export function whenLine(m: Pick<Meeting, "starts_at" | "ends_at">, job: Pick<Job, "recorded_at" | "audio_sec">): string | null {
  const span = recSpan(job);
  const rec = span ? ` (recording ${hmRange(new Date(span[0]).toISOString(), new Date(span[1]).toISOString())})` : "";
  if (!m.starts_at) return span ? `${dayLabel(new Date(span[0]).toISOString())}${rec}` : null;
  return `${dayLabel(m.starts_at)} · ${hmRange(m.starts_at, m.ends_at)}${rec}`;
}

/** How much of the recording an event covers, 0–100; null without a recording start. */
export function coverage(ev: Pick<CalendarEvent, "starts_at" | "ends_at">, job: Pick<Job, "recorded_at" | "audio_sec">): number | null {
  const span = recSpan(job);
  if (!span) return null;
  const lo = Math.max(span[0], Date.parse(ev.starts_at)), hi = Math.min(span[1], Date.parse(ev.ends_at));
  return Math.round((Math.max(0, hi - lo) / (span[1] - span[0])) * 100);
}

/**
 * The backend keeps a name it could not match as " (Name)" at the end of an unassigned item's text (meetings.py
 * extract). Split it off so the pill can say `said “Morgan”`.
 * shortcut: a manual item that really ends in "(…)" reads as a said name too; upgrade when the API returns the name.
 */
export function saidName(text: string, assigned: boolean): { text: string; said: string | null } {
  const m = assigned ? null : text.match(/^(.*\S)\s+\(([^()]{1,120})\)$/);
  return m ? { text: m[1], said: m[2] } : { text, said: null };
}

/** History's line under the meeting title (#80-14). */
export function historySub(m: JobMeeting, filename: string): string {
  const parts = [platformLabel(m.platform), plural(m.attendees, "attendee"), m.open_action_items ? plural(m.open_action_items, "open action item") : "no action items", filename];
  return parts.filter(Boolean).join(" · ");
}

/** The add-link form's red line per 422 code (#80-8). `private_address` on a home link = a never-allowed address. */
export function calendarError(code: string | null, message: string): string {
  switch (code) {
    case "invalid_url": return "That isn't a calendar link. Paste the whole address, starting with https://.";
    case "not_ics": return "That address answered, but it isn't a calendar (ICS). Copy the “secret address in iCal format”.";
    case "private_address": return "That address is never fetched: loopback, link-local and cloud-metadata addresses stay blocked.";
    case "unreachable": return "Couldn't reach that address. Check the link and that its server is up.";
    case "duplicate": return "That calendar link is already added.";
    default: return message;
  }
}

/** A due date as the chip shows it: an ISO day as "Fri 13 Nov", anything else (a document's own words) as written. */
export const dueLabel = (due: string): string => (/^\d{4}-\d{2}-\d{2}$/.test(due) ? dayLabel(`${due}T12:00:00`) : due);

/** Does the recording have a Meeting Notes document to read action items from (what extract reads)? */
export const hasMeetingNotes = (j: Pick<Job, "documents">): boolean =>
  j.documents?.status === "done" && (j.documents.doc_type === "notes" || j.documents.doc_type === "mixed") && j.documents.files.some((f) => f.kind === "srs");

/**
 * #80-12: how the imported file lines up. The images count how far the file runs ahead of the recording ("+38 s" =
 * the file starts 38 s earlier), which is `-offset_sec` (the API's offset is added to a file time).
 */
export function lineUp(p: Pick<NamesProposal, "offset_sec" | "aligned">): { short: string; long: string } {
  if (!p.aligned) return { short: "not lined up", long: "Couldn't line it up with this recording, so the file's own times are used. Check the names before you apply them." };
  const lead = Math.round(-p.offset_sec), s = Math.abs(lead);
  if (!lead) return { short: "lined up", long: "Lined up with this recording: both start at the same moment." };
  return lead > 0
    ? { short: `lined up +${s} s`, long: `Lined up with this recording: the file starts ${s} s earlier (you started recording late).` }
    : { short: `lined up −${s} s`, long: `Lined up with this recording: the file starts ${s} s later (you started recording early).` };
}

/** #80-12: the refused file's sentence (after its name) per error code. */
export function importError(code: string | null, message: string): string {
  switch (code) {
    case "no_names": return "has no speaker names, so it can't name anyone.";
    case "bad_type": return "isn't a .vtt, .docx or .txt file.";
    case "unreadable": return "couldn't be read. Save it again as .vtt, .docx or plain text (UTF-8).";
    case "too_many": return "is longer than a meeting transcript can be (over 20 000 lines).";
    case "upload_refused": return "is larger than 10 MB.";
    default: return `couldn't be imported: ${message}`;
  }
}

/** #80-11: the rows Apply writes — a picked name that differs from the speaker's name now; You keeps its mic channel. */
export const namesToApply = (mapping: NameRow[], picks: Record<string, string>) =>
  mapping.filter((r) => r.speaker_key !== "you" && picks[r.speaker_key] && picks[r.speaker_key] !== r.label).map((r) => ({ speaker_key: r.speaker_key, name: picks[r.speaker_key] }));
