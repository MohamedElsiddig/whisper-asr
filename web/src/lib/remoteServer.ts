/**
 * P8.1 item 6 (#77, owner-approved 11 Nov): Whisper Dictate against a remote server — pure helpers for the console
 * parts (77-1 pairing panel, 77-2 paired key rows, 77-3 remote Dictation card, 77-4 device on entries, 77-5 HTTPS).
 * Contract: docs/plans/P8.1-PLAN.md "Item 6 — plan" §3. Wording is device-generic ("another computer", "device"): the same
 * code pairs the Mac and the Linux Whisper Dictate (owner, 11 Nov).
 */
import { ApiError, AuthRequiredError } from "../api/client";
import type { ApiKeyPaired } from "../api/types";
export { deviceOf, PAIRED_PREFIX } from "./dictations";

/** The pairing code is valid this long (contract `expires_in_s: 600`); the panel counts down from the answer. */
export const PAIR_TTL_S = 600;
/** GET /api/dictate/pairings/{id} cadence while waiting (#50i), besides the `api_keys` topic. */
export const PAIR_POLL_MS = 1000;

/** `9:41` — minutes and seconds left, never negative. */
export function countdown(sec: number): string {
  const s = Math.max(0, Math.ceil(sec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

/** Each character spoken on its own, a comma at the dash: `K X P T, 7 M 3 Q` (screen readers would read a word). */
export function spellCode(code: string): string {
  return code
    .split(/[-\s]+/)
    .filter(Boolean)
    .map((g) => g.split("").join(" "))
    .join(", ");
}

/** The fingerprint's groups spelled out the same way: `A B 1 2, C D 3 4, …`. */
export const spellFingerprint = (short: string) => spellCode(short);

/** The host of an address (`gpu-laptop.local`), or null when it can't be read. */
export function hostOf(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    return new URL(url).hostname.replace(/^\[|\]$/g, "") || null;
  } catch {
    return null;
  }
}

/** The origin to open (`https://gpu-laptop.local:8443`), or null. */
export function originOf(url: string | null | undefined): string | null {
  if (!url) return null;
  try {
    const u = new URL(url);
    return /^https?:$/.test(u.protocol) ? u.origin : null;
  } catch {
    return null;
  }
}

/**
 * #77-3 trigger (tech lead, 11 Nov): the app itself says it sends elsewhere. The Mac app publishes a `remote` object in
 * dictate.json only while its APP_URL is another server; no `remote` key (an older app) or null = this machine, today's
 * card. Never guessed from the address: this Mac's own app may name this machine by its LAN address or `Mac.local`
 * while the console is open at localhost.
 */
export function isRemoteDictate(info: { remote?: unknown } | null | undefined): boolean {
  return !!info && typeof info.remote === "object" && info.remote !== null;
}

/** `mac/0.2.0` → `0.2.0`; null when the client names no version. */
export function clientVersion(client: string | null | undefined): string | null {
  const v = (client ?? "").split("/")[1]?.trim();
  return v || null;
}

/** #77-2: the usage line's end for a paired key: `Whisper Dictate 0.2.0`. */
export function pairedAppWord(p: ApiKeyPaired): string {
  const v = clientVersion(p.client);
  return v ? `Whisper Dictate ${v}` : "Whisper Dictate";
}


/** The 409 kinds the pairing POST answers (#50 rules + the key limit). */
export type PairRefusal = "loopback" | "full" | "other";

/**
 * Which refusal a failed `POST /api/dictate/pairings` is. 409 `too_many_keys` = full; any other 409 = the page is
 * open by a loopback address / the app only listens on loopback (ASSUMED: the backend's code is not fixed yet).
 */
export function pairRefusal(e: unknown): PairRefusal {
  if (e instanceof ApiError && e.status === 409) {
    const b = e.body as { code?: unknown; detail?: { code?: unknown } | unknown } | null;
    const code = b?.code ?? (b?.detail && typeof b.detail === "object" ? (b.detail as { code?: unknown }).code : undefined);
    return code === "too_many_keys" ? "full" : "loopback";
  }
  return "other";
}

/** Addresses the loopback refusal may name (ASSUMED optional `urls: string[]` on the 409 body). */
export function refusalUrls(e: unknown): string[] {
  if (!(e instanceof ApiError)) return [];
  const u = (e.body as { urls?: unknown } | null)?.urls;
  return Array.isArray(u) ? u.filter((x): x is string => typeof x === "string" && /^https?:\/\//.test(x)).slice(0, 3) : [];
}

/** Any other pairing failure in plain words (never repeats the code). */
export function pairErrorText(e: unknown): string {
  if (e instanceof AuthRequiredError) return "Sign in again: reload the page and enter the access password.";
  if (e instanceof ApiError) {
    if (e.status === 404 || e.status === 405) return "Pairing needs a newer app. Update the app (make up) to use it.";
    if (e.status === 403) return "The app refused a change from another site. Open the console at its own address and try again.";
    if (e.status >= 500) return "The app hit an error. Try again in a moment.";
    return e.detail ?? e.message;
  }
  if (e instanceof TypeError) return "Couldn't reach the app. Check that it is running and try again.";
  return e instanceof Error ? e.message : String(e);
}
