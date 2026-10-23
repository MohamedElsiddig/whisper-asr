/**
 * P3.8 · S2 (change 34, approved): quiet / whispered speech boost.
 *
 * The backend measures each recording (or the first 5 s of a Live session) and adds one gain to the
 * whole file — never per word. These helpers hold the approved copy and the number formatting, so the
 * settings row, the job chip, the recorder hint and the Live chip all say exactly the same thing.
 */
import type { JobQuiet, QuietMode, QuietReason, Settings } from "../api/types";

/** The approved hints under the System → Storage & access row (change 34a). */
export const QUIET_HINT: Record<QuietMode, string> = {
  auto: "Measures each recording and boosts quiet speech only when the background is clean.",
  off: "No boost — audio is transcribed exactly as recorded.",
  always: "Boosts quiet speech even when the background is noisy (the noise gets louder too).",
};

/** What the backend does when a setting is absent: boost.TARGET_RMS 0.06 (−24.4 dBFS), 18 dB, 12 dB SNR. */
export const QUIET_DEFAULTS = { targetRms: 0.06, maxGainDb: 18, minSnrDb: 12 };

/**
 * A level is dBFS (≤ 0) or a linear RMS (0–1): a positive number can only be linear, so convert it.
 * Absent/zero levels have no dB value (a silent sample is −∞).
 */
export function dbfs(v: number | null | undefined): number | null {
  if (v == null || !isFinite(v) || v === 0) return null;
  return v > 0 ? 20 * Math.log10(v) : v;
}

/** "−31" / "−2.1": the minus is U+2212, as in the mockup. Never "−0". */
export function fmtDb(n: number, digits = 0): string {
  const abs = Math.abs(n).toFixed(digits);
  return Number(abs) === 0 ? abs : `${n < 0 ? "−" : ""}${abs}`;
}

/** "+12" for a gain (always shown with its sign). */
export const fmtGain = (n: number) => `+${Math.round(n)}`;

/** The four numbers in "How this works" (change 34b), from the live settings. */
export function quietNumbers(s: Settings | null): { maxGain: number; target: number; below: number; snr: number } {
  const maxGain = Math.round(s?.quiet_max_gain_db ?? QUIET_DEFAULTS.maxGainDb);
  const target = Math.round(dbfs(s?.quiet_target_rms ?? QUIET_DEFAULTS.targetRms) ?? dbfs(QUIET_DEFAULTS.targetRms)!);
  const snr = Math.round(s?.quiet_min_snr_db ?? QUIET_DEFAULTS.minSnrDb);
  // "Quiet below" is the quietest speech the maximum gain can still bring up to the target.
  return { maxGain, target, below: target - maxGain, snr };
}

/** A recording is "quiet" when its loudest speech stayed under the threshold (change 34f). */
export function isQuietTake(peakDb: number | null | undefined, s: Settings | null): boolean {
  return peakDb != null && peakDb < quietNumbers(s).below;
}

export interface QuietChipView {
  /** Colour of the chip: ok (boosted) · warn (refused) · "" (nothing happened). */
  tone: "ok" | "warn" | "";
  /** The one line shown on the job card. */
  label: string;
  /** The detail: the chip's tooltip (title). */
  detail: string;
}

const speech = (v: number) => {
  const d = dbfs(v);
  return d == null ? "—" : fmtDb(d);
};

/** "background 18 dB quieter" · null (no background to measure) says so instead of "0 dB". */
const background = (snr: number | null | undefined) =>
  snr == null ? "no measurable background" : `background ${fmtDb(snr)} dB quieter`;

/** The finished job's chip (change 34c/34e). null = no chip (absent, or "none" = nothing measured). */
export function quietChip(q: JobQuiet | null | undefined): QuietChipView | null {
  if (!q) return null;
  const gain = fmtGain(q.gain_db);
  switch (q.reason) {
    case "boost":
      // The clipping guard capped the gain: say so, so the number is not read as the target's.
      if (q.limited) {
        return {
          tone: "ok",
          label: `Quiet speech boosted ${gain} dB · peak limit`,
          detail: `Speech ${speech(q.rms_before)} dBFS → ${speech(q.rms_after)} dBFS · ${background(q.snr_db)} · peak ${fmtDb(q.peak, 1)} dBFS — the gain stopped at the −1 dBFS clipping guard`,
        };
      }
      return q.mode === "always"
        ? {
            tone: "ok",
            label: `Quiet speech boosted ${gain} dB · noisy background`,
            detail: `Always mode · ${background(q.snr_db)} · peak ${fmtDb(q.peak, 1)} dBFS`,
          }
        : {
            tone: "ok",
            label: `Quiet speech boosted ${gain} dB`,
            detail: `Speech ${speech(q.rms_before)} dBFS → ${speech(q.rms_after)} dBFS · ${background(q.snr_db)} · peak ${fmtDb(q.peak, 1)} dBFS`,
          };
    case "loud":
      return { tone: "", label: "Loud enough · no boost", detail: `Speech ${speech(q.rms_before)} dBFS · nothing to correct` };
    case "noisy":
      return {
        tone: "warn",
        label: "Noisy background · not boosted",
        detail: `Speech ${speech(q.rms_before)} dBFS but ${
          q.snr_db == null ? "the background is too close to the speech" : `background only ${fmtDb(q.snr_db)} dB quieter`
        } — boosting would raise the hiss`,
      };
    case "off":
      return { tone: "", label: "Quiet speech · boost off", detail: "Settings → Quiet speech is Off" };
    default:
      return null;
  }
}

/**
 * The Live chip (change 34, recorder bar): the gain measured once after 5 s, or why it was skipped.
 * Driven by the record's `reason` (the backend always sends it) and/or the session's `gain_db`.
 */
export function liveQuietChip(
  gainDb: number | null | undefined,
  reason: QuietReason | null | undefined,
  limited?: boolean,
): QuietChipView | null {
  const detail = "Measured once after 5 s · locked for this session";
  if (reason === "noisy") return { tone: "warn", label: "Quiet boost skipped · noisy", detail };
  if (reason === "boost" || (gainDb != null && gainDb > 0)) {
    // No number to show (reason without a gain): still say the boost is on, never invent a level.
    const label = gainDb != null && gainDb > 0 ? `Quiet boost ${fmtGain(gainDb)} dB` : "Quiet boost on";
    return { tone: "ok", label: limited ? `${label} · peak limit` : label, detail };
  }
  return null;
}
