/**
 * P6 (#67, approved 6 Nov): cloud transcription (Groq / OpenAI) helpers shared by the Workers card, the cloud form,
 * New transcription and the job card. Words follow `design/whisper-ui/mockups/p67-cloud.md`. Prices always come from
 * the backend (`cloud.usd_per_hour` / the catalogue); nothing here hard-codes one.
 */
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { CloudCatalogue, CloudProviderId, Job, WorkerInfo } from "../api/types";

export const PROVIDER_LABEL: Record<CloudProviderId, string> = { groq: "Groq", openai: "OpenAI" };
export const PROVIDER_HOST: Record<CloudProviderId, string> = { groq: "api.groq.com", openai: "api.openai.com" };
export const KEY_HINT: Record<CloudProviderId, string> = { groq: "from console.groq.com → API keys", openai: "from platform.openai.com → API keys" };
export const KEY_PLACEHOLDER: Record<CloudProviderId, string> = { groq: "gsk_…", openai: "sk-…" };
const KEY_WHERE: Record<CloudProviderId, string> = { groq: "console.groq.com → API keys", openai: "platform.openai.com → API keys" };

/** A worker that sends audio to a provider. */
export const isCloud = (w: Pick<WorkerInfo, "kind"> | null | undefined): boolean => w?.kind === "cloud";

export function providerOf(w: Pick<WorkerInfo, "provider" | "url"> | null | undefined): CloudProviderId | null {
  if (!w) return null;
  if (w.provider === "groq" || w.provider === "openai") return w.provider;
  if (/groq\.com/i.test(w.url ?? "")) return "groq";
  if (/openai\.com/i.test(w.url ?? "")) return "openai";
  return null;
}

export const providerLabel = (p: string | null | undefined): string =>
  p === "groq" || p === "openai" ? PROVIDER_LABEL[p] : p ? p : "the cloud service";

/** `~$0.04` (two decimals, the list price per hour of audio). */
export function fmtUsdHour(usd: number | null | undefined): string | null {
  if (usd == null || !isFinite(usd)) return null;
  return `~$${usd.toFixed(2)}`;
}

/** The job's cost chip: `$0.05`, and `< $0.01` for anything that rounds to zero (spec: never `$0.00`). */
export function fmtCost(usd: number | null | undefined): string | null {
  if (usd == null || !isFinite(usd)) return null;
  return usd < 0.005 ? "< $0.01" : `$${usd.toFixed(2)}`;
}

/** Epoch seconds from a number (seconds) or an ISO string; null when it can't be read. */
export function epochSec(v: number | string | null | undefined): number | null {
  if (v == null) return null;
  if (typeof v === "number") return isFinite(v) ? v : null;
  const t = Date.parse(v);
  return isFinite(t) ? t / 1000 : null;
}

/** `14:05` (local, 24 h) from epoch seconds. */
export function fmtClockAt(at: number | string): string {
  const d = new Date((epochSec(at) ?? 0) * 1000);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

export type CloudState = "ready" | "untested" | "rate_limited" | "auth_failed" | "no_key" | "offline";

/**
 * The words a cloud row shows (67b3). The server reports `ready` for an untested key too, so "untested" is a ready
 * row that was never tested.
 */
export function cloudState(w: WorkerInfo): CloudState {
  if (!w.has_token || w.status === "no_key") return "no_key";
  if (w.status === "auth_failed") return "auth_failed";
  if (w.status === "rate_limited") return "rate_limited";
  if (w.status === "offline") return "offline";
  // Review W8: a key that worked in a job (`last_ok_at`) is not "untested" even if Test was never pressed.
  return w.cloud?.last_test_at || w.cloud?.last_ok_at ? "ready" : "untested";
}

/** A key that works (or has not been refused yet): the switch and the job picker accept it. */
export const cloudUsable = (w: WorkerInfo): boolean => w.enabled && !["no_key", "auth_failed"].includes(cloudState(w));

/** The reason a cloud option is disabled in the worker select (67c1), or "" when it can be picked. */
export function cloudOptionNote(w: WorkerInfo): string {
  const s = cloudState(w);
  return s === "no_key" ? " (no key)" : s === "auth_failed" ? " (key rejected)" : s === "rate_limited" ? " (rate limited)" : s === "offline" ? " (unreachable)" : "";
}

/** 67b1: the row's device column — the price and the timestamps kind. */
export function cloudPriceLine(w: WorkerInfo): { price: string; sub: string } {
  const p = fmtUsdHour(w.cloud?.usd_per_hour);
  return {
    price: p ? `${p} per hour of audio` : "price unknown",
    sub: w.cloud?.deprecated ? deprecatedText(w.model) : w.cloud?.timestamps === "approx" ? "timestamps approximate" : "line timestamps",
  };
}

/** OpenAI's whisper-1 sunset (CLOUD-PLAN 9A); other deprecated models have no announced date here. */
export const DEPRECATED_ENDS: Record<string, string> = { "whisper-1": "ends 26 Feb 2027" };
export const deprecatedText = (model: string | null | undefined) => `deprecated${model && DEPRECATED_ENDS[model] ? ` · ${DEPRECATED_ENDS[model]}` : ""}`;

/** The local worker a "Run on This Mac" retry goes to: the default (never a cloud row). */
export function localDefault(list: WorkerInfo[] | null | undefined): WorkerInfo | null {
  const local = (list ?? []).filter((w) => !isCloud(w) && w.enabled && w.available !== false);
  return local.find((w) => w.is_default) ?? local[0] ?? null;
}

/** `Run on This Mac` on a Mac (the builtin row), `Run on <name>` elsewhere (spec, behaviour notes). */
export function runLocalLabel(w: WorkerInfo | null): string {
  if (!w || (w.builtin && w.kind === "native")) return "Run on This Mac";
  return `Run on ${w.name}`;
}

export type CloudErrorKind = "auth" | "no_key" | "quota" | "unavailable" | "refused" | "other";

const CODE_KIND: Record<string, CloudErrorKind> = {
  cloud_auth: "auth", cloud_no_key: "no_key", cloud_quota: "quota", cloud_unavailable: "unavailable", cloud_refused: "refused",
};

/**
 * Review W8: the job's `error_code` decides; the text is matched only for a job from before the code existed
 * (`error_code` absent / null). An unknown code is "other", never guessed from the text.
 */
export function cloudErrorKind(error: string | null | undefined, code?: string | null): CloudErrorKind {
  if (code) return CODE_KIND[code] ?? "other";
  const e = (error ?? "").toLowerCase();
  if (/no api key/.test(e)) return "no_key";
  if (/rejected the api key|invalid api key|\b401\b|unauthori[sz]ed/.test(e)) return "auth";
  if (/no credit|quota|billing/.test(e)) return "quota";
  if (/unreachable/.test(e)) return "unavailable";
  return "other";
}

/** 67d3: the bold sentence of a failed cloud job, and whether the key/credit link to Workers belongs with it. */
export function cloudFailure(job: Pick<Job, "error" | "cloud_provider" | "error_code">): { sentence: string; workersLink: boolean } {
  const p = providerLabel(job.cloud_provider);
  switch (cloudErrorKind(job.error, job.error_code)) {
    case "auth":
      return { sentence: `${p} rejected the API key — update it in System → Workers.`, workersLink: true };
    case "no_key":
      return { sentence: `${p} has no API key — add one in System → Workers.`, workersLink: true };
    case "quota":
      return { sentence: `Your ${p} account has no credit left.`, workersLink: true };
    case "unavailable":
      return { sentence: `${p} has been unreachable for over 10 minutes.`, workersLink: false };
    case "refused":
      return { sentence: `${p} refused this recording${job.error ? `: ${job.error.replace(/[.\s]+$/, "")}` : ""}.`, workersLink: false };
    default:
      return { sentence: `${p} couldn't transcribe this recording: ${job.error ?? "unknown error"}`, workersLink: false };
  }
}

/** 67a4: the Test result line of the cloud form. */
export function cloudTestText(t: { ok: boolean; error?: string | null; models?: string[] | null }, p: CloudProviderId): { ok: boolean; text: string } {
  if (t.ok) {
    const n = t.models?.length ?? 0;
    return { ok: true, text: `✓ Key works${n ? ` · ${n} ${n === 1 ? "model" : "models"}` : ""} · free check, no audio sent` };
  }
  const e = (t.error ?? "").toLowerCase();
  const L = PROVIDER_LABEL[p];
  // The status code is named only when the answer carried it (review W8).
  const code = /\b(401|403)\b/.exec(e)?.[1];
  if (code || /rejected|invalid api key|unauthori/.test(e)) return { ok: false, text: `✗ ${L} rejected this key${code ? ` (${code})` : ""}. Check it on ${KEY_WHERE[p]}.` };
  if (/no api key/.test(e)) return { ok: false, text: "✗ Paste an API key first." };
  if (/model_not_found/.test(e)) return { ok: false, text: `✗ This key can't use that model. Pick another one, or check the key on ${KEY_WHERE[p]}.` };
  if (/connect|timeout|timed out|unreach|resolve|network|dns/.test(e) || !e) return { ok: false, text: `✗ Can't reach ${L} — check the internet connection.` };
  return { ok: false, text: `✗ ${t.error}` };
}

// ---- the catalogue: static on the server, read once per page load
let cache: CloudCatalogue | null = null;
let inflight: Promise<CloudCatalogue> | null = null;
export function loadCatalogue(): Promise<CloudCatalogue> {
  if (cache) return Promise.resolve(cache);
  inflight ??= api.cloudCatalogue().then(
    (c) => (cache = { providers: Array.isArray(c?.providers) ? c.providers : [] }),
    (e) => {
      inflight = null;
      throw e;
    },
  );
  return inflight;
}
export function resetCatalogueForTests() {
  cache = null;
  inflight = null;
}

/** `enabled = false` reads nothing (New transcription only needs it once a cloud worker is in play). */
export function useCloudCatalogue(enabled = true): { data: CloudCatalogue | null; error: string | null; retry: () => void } {
  const [data, setData] = useState<CloudCatalogue | null>(cache);
  const [error, setError] = useState<string | null>(null);
  const [n, setN] = useState(0);
  useEffect(() => {
    if (!enabled) return;
    let alive = true;
    loadCatalogue().then(
      (c) => alive && (setData(c), setError(null)),
      (e) => alive && setError(e instanceof Error ? e.message : String(e)),
    );
    return () => {
      alive = false;
    };
  }, [n, enabled]);
  return { data, error, retry: () => setN((x) => x + 1) };
}
