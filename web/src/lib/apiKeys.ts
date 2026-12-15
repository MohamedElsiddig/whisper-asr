/**
 * API keys per client (System → Storage & access → API keys). Pure helpers for the card: scope names, the usage
 * line, the legacy rows' rules and the error codes in plain words. Contract: docs/API-CONTRACT.md "API keys per client".
 */
import { ApiError, AuthRequiredError } from "../api/client";
import type { ApiKey, ApiKeyRequire, ApiKeyScope, ApiKeysState } from "../api/types";
import { fmtDate, relTime } from "./format";

export const SCOPE_ORDER: readonly ApiKeyScope[] = ["v1", "mcp", "lm_proxy"];

/** The chip on a row. */
export const SCOPE_LABEL: Record<ApiKeyScope, string> = {
  v1: "Transcription API",
  mcp: "MCP",
  lm_proxy: "LM Studio proxy",
  upload: "Upload only",
};

/** The checkbox in the create / edit form (names what the scope opens). */
export const SCOPE_CHOICE: Record<ApiKeyScope, { label: string; hint: string }> = {
  v1: { label: "Transcription API", hint: "/v1 and /openai/v1: transcription, translation, speech" },
  mcp: { label: "MCP", hint: "/mcp" },
  lm_proxy: { label: "LM Studio proxy", hint: "the conversation proxy for Home Assistant" },
  // #95: made only by iPhone share (not in SCOPE_ORDER, so never a checkbox).
  upload: { label: "Upload only", hint: "POST /api/jobs" },
};

/** #95: an iPhone share key opens uploads and nothing else. */
export const isUploadKey = (k: Pick<ApiKey, "scopes">) => k.scopes.length === 1 && k.scopes[0] === "upload";

/** #95: "iPhone share", then "iPhone share 2", … — the first name no key (revoked included) has. */
export function iphoneKeyName(names: readonly string[]): string {
  const taken = new Set(names);
  let n = 1;
  while (taken.has(n === 1 ? "iPhone share" : `iPhone share ${n}`)) n++;
  return n === 1 ? "iPhone share" : `iPhone share ${n}`;
}

export const ENV_PREFIX = "legacy-env";
export const PROXY_PREFIX = "legacy-lmproxy";

/** The chip a legacy row carries; null for a key made on the card. */
export function legacyChip(k: Pick<ApiKey, "legacy" | "prefix">): string | null {
  if (!k.legacy) return null;
  if (k.prefix === ENV_PREFIX) return "From .env";
  if (k.prefix === PROXY_PREFIX) return "Original proxy key";
  return "Original key";
}

/** `wak_ab12cd34…` (the lookup prefix only; the secret is never known after it was shown). */
export const maskedPrefix = (prefix: string) => `${prefix}…`;

/** "Last used 3 min ago · 41 today / 212 this week" or "Never used". */
export function usageLine(k: Pick<ApiKey, "last_used_at" | "uses_24h" | "uses_7d">, now = Date.now()): string {
  if (!k.last_used_at && !k.uses_7d && !k.uses_24h) return "Never used";
  const when = k.last_used_at ? `Last used ${relTime(k.last_used_at, now)}` : "Used";
  return `${when} · ${k.uses_24h} today / ${k.uses_7d} this week`;
}

export const revokedLine = (iso: string) => `Revoked ${fmtDate(iso)}`;

/** Sorts active keys first (newest first), revoked ones after them (most recently revoked first). */
export function sortKeys(keys: readonly ApiKey[]): ApiKey[] {
  const t = (s: string | null) => (s ? Date.parse(s) || 0 : 0);
  return [...keys].sort((a, b) => {
    if (!!a.revoked_at !== !!b.revoked_at) return a.revoked_at ? 1 : -1;
    if (a.revoked_at && b.revoked_at) return t(b.revoked_at) - t(a.revoked_at);
    return t(b.created_at) - t(a.created_at);
  });
}

/** Name rules the backend enforces (trimmed, 1–max characters). */
export function nameError(name: string, max: number): string | null {
  const n = name.trim();
  if (!n) return "Give the key a name, such as the app that will use it.";
  if (n.length > max) return `Use at most ${max} characters.`;
  return null;
}

const CODE_WORDS: Record<string, string> = {
  bad_name: "Give the key a name of up to 64 characters.",
  bad_scopes: "Pick at least one place the key opens.",
  too_many_keys: "You have the most keys allowed (50, revoked ones included). Delete revoked keys to make room.",
  legacy_key: "This key came from before API keys, so it can't be rotated, re-scoped or deleted. Create a new key, then revoke this one.",
  revoked: "A revoked key can't be rotated. Create a new key instead.",
  not_revoked: "Revoke the key before deleting it.",
  not_found: "This key no longer exists — it was deleted elsewhere.",
  unknown_field: "The app didn't accept that change. Reload the page and try again.",
  empty_patch: "Nothing changed.",
  bad_value: "The app didn't accept that change. Reload the page and try again.",
  body_too_large: "That request was too large.",
};

/** An error from `/api/keys` in plain words (by the backend's `code`, else by status). Never repeats input. */
export function keyErrorText(e: unknown): string {
  if (e instanceof AuthRequiredError) return "Sign in again: reload the page and enter the access password.";
  if (e instanceof ApiError) {
    const body = e.body as { code?: unknown } | null;
    const code = typeof body?.code === "string" ? body.code : "";
    if (code && CODE_WORDS[code]) return CODE_WORDS[code];
    if (e.status === 403) return "The app refused a change from another site. Open the console at its own address and try again.";
    if (e.status === 404) return NOT_AVAILABLE;
    if (e.status === 422) return CODE_WORDS.bad_value;
    if (e.status >= 500) return "The app hit an error. Try again in a moment.";
    return e.detail ?? e.message;
  }
  if (e instanceof TypeError) return "Couldn't reach the app. Check that it is running and try again.";
  return e instanceof Error ? e.message : String(e);
}

/**
 * The `GET /api/keys` (and `PUT /require`) body made safe to render: null when it is not that shape at all (an older
 * app, a proxy page); missing parts get the contract's defaults.
 */
export function normaliseKeys(raw: unknown): ApiKeysState | null {
  const r = raw as Partial<ApiKeysState> | null;
  if (!r || typeof r !== "object" || !Array.isArray(r.keys)) return null;
  const req = (v: unknown): ApiKeyRequire => {
    const x = v as Partial<ApiKeyRequire> | null;
    return { on: x?.on === true, source: x?.source === "setting" || x?.source === "env" ? x.source : "default" };
  };
  const lim = (r.limits ?? {}) as Partial<ApiKeysState["limits"]>;
  return {
    keys: r.keys.filter((k): k is ApiKey => !!k && typeof k === "object" && typeof (k as ApiKey).id === "string").map((k) => ({
      ...k,
      name: typeof k.name === "string" ? k.name : "",
      scopes: Array.isArray(k.scopes) ? k.scopes : [],
      uses_24h: typeof k.uses_24h === "number" ? k.uses_24h : 0,
      uses_7d: typeof k.uses_7d === "number" ? k.uses_7d : 0,
    })),
    require: { v1: req(r.require?.v1), mcp: req(r.require?.mcp) },
    scopes: Array.isArray(r.scopes) ? r.scopes : [...SCOPE_ORDER],
    limits: { max_keys: typeof lim.max_keys === "number" ? lim.max_keys : 50, max_name: typeof lim.max_name === "number" ? lim.max_name : 64 },
  };
}

export const NOT_AVAILABLE = "API keys need a newer app. Update the app (make up) to use them.";
