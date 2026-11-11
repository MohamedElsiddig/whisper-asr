/** A65: the free checks behind `useKeyCheck` (a model list, never a completion). Words are the approved ones. */
import { api } from "../api/client";
import type { ProviderKind, WorkerInput } from "../api/types";
import { cloudTestText } from "./cloud";
import { worksText, type LiveAnswer } from "./keys";

export const OPENCODE_NO_CHECK = "format looks right · checked when you press Test";
const REJECTED: LiveAnswer = { tone: "bad", text: "Key rejected" };
const LATER: LiveAnswer = { tone: "warn", text: "couldn't check right now" };

/** Claude / OpenAI / a custom OpenAI-compatible endpoint: `POST /api/providers/check`. null for OpenCode (no free check). */
export function providerRunner(kind: ProviderKind, key: string, endpoint?: { baseUrl?: string | null; providerId?: string | null }) {
  if (kind === "opencode_zen" || kind === "opencode_go") return null;
  return async (signal: AbortSignal): Promise<LiveAnswer> => {
    const r = await api.checkProviderKey({ kind, api_key: key.trim(), provider_id: endpoint?.providerId ?? null, base_url: endpoint?.providerId ? null : endpoint?.baseUrl ?? null }, signal);
    if (r.ok === true) return { tone: "ok", text: worksText() };
    if (r.ok === false && r.code === "key_rejected") return REJECTED;
    return LATER;
  };
}

/** The LM Studio token: a local, free `GET /models` with the typed token. */
export function lmTokenRunner(token: string) {
  return async (signal: AbortSignal): Promise<LiveAnswer> => {
    const r = await api.checkLmStudioToken(token.trim(), signal);
    if (r.ok) return { tone: "ok", text: "LM Studio accepted this token" };
    if (r.code === "refused") return { tone: "bad", text: "LM Studio refused this token" };
    return LATER;
  };
}

/** Cloud speech-to-text (Groq / OpenAI): the draft worker test, which already lists models for free. */
export function cloudRunner(body: WorkerInput, provider: "groq" | "openai") {
  return async (signal: AbortSignal): Promise<LiveAnswer> => {
    const t = await api.testWorkerDraft(body, signal);
    if (t.ok) return { tone: "ok", text: worksText() };
    const said = cloudTestText(t, provider).text;
    return /rejected/i.test(said) ? REJECTED : LATER;
  };
}
