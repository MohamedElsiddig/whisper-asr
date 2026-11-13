import { ApiError } from "../api/client";
import type { JobSpeaker, Segment } from "../api/types";
import { speakerName } from "./format";

/**
 * #78 (approved 11 Nov): who said each line. 78-1 C: chat bubbles, You on the right; an 8-slot palette by the
 * speaker's ordinal (`--s1…--s8` in styles.css), You keeps primary blue; colour is never the only signal (the name is
 * always written).
 */
export const isMe = (sp: Pick<JobSpeaker, "key" | "person"> | undefined) => !!sp && (sp.key === "you" || !!sp.person?.is_me);

/** The colour class of a speaker: `sp-you`, `sp-c1`…`sp-c8` (slot 9+ wraps). */
export const slotClass = (sp: Pick<JobSpeaker, "key" | "person" | "ordinal">) =>
  isMe(sp) ? "sp-you" : `sp-c${((Math.max(1, sp.ordinal) - 1) % 8) + 1}`;

/** The bubble group a line belongs to: its speaker, else its call channel, else one neutral group. */
export const lineKey = (s: Pick<Segment, "speaker_key" | "speaker">) => s.speaker_key ?? s.speaker ?? "";

/** A line's name and colour: diarized → the speaker; a call before speakers → You / Others; else none. */
export function lineWho(s: Segment, byKey: Record<string, JobSpeaker>): { name: string; cls: string; me: boolean; sp?: JobSpeaker } {
  const sp = s.speaker_key ? byKey[s.speaker_key] : undefined;
  if (sp) return { name: s.speaker_name || sp.name, cls: slotClass(sp), me: isMe(sp), sp };
  if (s.speaker_key) return { name: s.speaker_name ?? "", cls: s.speaker_key === "you" ? "sp-you" : "sp-oth", me: s.speaker_key === "you" };
  if (s.speaker) return { name: speakerName(s.speaker), cls: s.speaker === "you" ? "sp-you" : "sp-oth", me: s.speaker === "you" };
  return { name: "", cls: "sp-none", me: false };
}

/** 78-5: the line under a speaker's name in the Speakers tab ("Recognised · 86% match", 78-5 answer 8). */
export function speakerStatus(sp: JobSpeaker): string {
  const pct = sp.match === "auto" && sp.match_score != null ? ` · ${Math.round(sp.match_score * 100)}% match` : "";
  if (isMe(sp)) return `This is you${pct}`;
  if (sp.match === "auto") return `Recognised${pct}`;
  if (sp.match === "manual" || sp.label) return "Named by you";
  return "Not named yet";
}

/** 78-14: a search hit's chip colour from its display name only (a hit carries no ordinal). */
export function hitClass(name: string): string {
  if (name === "You" || name === "you") return "sp-you";
  if (name === "Others" || name === "others") return "sp-oth";
  const n = /^Speaker (\d+)$/.exec(name);
  // shortcut: a named person's colour is a hash of the name, so it can differ from their slot on the transcript;
  // upgrade when SearchHit carries the speaker's ordinal.
  const slot = n ? Number(n[1]) : [...name].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7);
  return `sp-c${((Math.max(1, slot) - 1) % 8) + 1}`;
}

/** 78-14: a search hit's speaker as a name ("you" → "You"), or "" when the line has none. */
export const hitName = (speaker: string | null | undefined) => (speaker === "you" || speaker === "others" ? speakerName(speaker) : speaker ?? "");

/** The sentence for a refused speakers / people request (docs/API-CONTRACT.md "Speakers" error codes). */
export function speakersError(e: unknown): string {
  const code = e instanceof ApiError ? ((e.body as { code?: string } | null)?.code ?? e.detail) : null;
  switch (code) {
    case "no_engine":
      return "Finding speakers isn't available yet — the speaker engine isn't installed on this server. The transcript is fine.";
    case "audio_gone":
      return "The audio was deleted, so speakers can't be found again. You can still rename and merge them.";
    case "running":
      return "Speakers are already being found for this recording.";
    case "not_done":
      return "The transcript isn't finished yet.";
    case "no_consent":
      return "Tick that they agreed to have their voice remembered first.";
    case "no_voice":
      return "There is no voice fingerprint for this speaker (it was forgotten or never measured).";
    case "too_short":
      return "Not enough of this voice — at least 10 seconds of speech are needed.";
    case "forgotten":
      return "All voices were forgotten while this was saving, so it wasn't kept. Record it again.";
    case "already_enrolled":
      return "This voice from this recording is already remembered.";
    case "name_exists":
      return "Someone with that name already exists.";
    case "bad_audio":
      return "That file couldn't be read as audio. Try another recording.";
    case "no_voiceprint":
      return "Remember a voice for this person first.";
    case "no_source":
      return "This voice has no recording to play.";
  }
  return e instanceof Error ? e.message : String(e);
}
