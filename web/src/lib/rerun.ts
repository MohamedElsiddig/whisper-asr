/**
 * BUG-10 (owner Q3 A, mockup waived 31 Oct): "Re-run as Arabic / English" on a finished job. The API copies the
 * audio to a new job with the language fixed (`POST /api/jobs/{id}/retry {language}`), so a wrong Auto detection
 * never needs a re-upload. Pure helpers, so the order and the words are table-tested without rendering.
 */
import type { Job } from "../api/types";

export type RerunLang = "ar" | "en";

export const RERUN_NAME: Record<RerunLang, string> = { ar: "Arabic", en: "English" };

export const rerunLabel = (l: RerunLang) => `Re-run as ${RERUN_NAME[l]}`;

/**
 * The two languages, the one that differs from what the job came out as first. A job in Arabic offers English
 * first and the other way round; any other language (a wrong detection such as `id`) offers the Settings default
 * language first when it is Arabic or English, else Arabic.
 */
export function rerunOrder(job: Pick<Job, "language" | "language_req">, defaultLang?: string | null): [RerunLang, RerunLang] {
  const got = job.language ?? (job.language_req !== "auto" ? job.language_req : null);
  if (got === "ar") return ["en", "ar"];
  if (got === "en") return ["ar", "en"];
  return defaultLang === "en" ? ["en", "ar"] : ["ar", "en"];
}

/** Only a finished job whose audio is still kept can be re-run (the API needs the audio). */
export const canRerun = (job: Pick<Job, "status" | "audio_available">) => job.status === "done" && !!job.audio_available;
